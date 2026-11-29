"""Bounded, role-ACL'd tool registry: validation and policy run before execution.

Every tool call an agent makes goes through a Dispatcher created by the
orchestrator. Enforcement order (each step can only ever deny, never widen):

  attempt budget -> known tool -> caller role on the tool's allow-list ->
  arguments match the registered schema -> outbound policy (external tools
  only) -> execution budget -> execute -> trace with latency and success

Call accounting vocabulary (reported per task; PA3 §4.4):

  attempted   every dispatcher.call, including unknown tools, denied roles,
              invalid arguments, policy denials and duplicates
  authorized  passed known + ACL + argument-schema + outbound-policy gates
              (an authorized call can still be blocked by the budgets)
  executed    the handler actually ran
  succeeded   the handler returned without error
  retry       a repeat of a (tool, arguments) pair already attempted in this
              task; a write hitting its idempotency receipt is counted as a
              duplicate_receipt

Invalid and unauthorized attempts are NOT free: every attempt consumes the
task attempt budget (default max_tool_calls + 4), so a model cannot hammer
the registry with garbage without exhausting a bounded resource. The
attempt gate runs FIRST, before the unknown-tool check.

Idempotency receipts are scoped to (task_id, op_id): the same op_id in a
different task never reuses another task's receipt, and a repeat that
carries a conflicting payload is rejected (idempotency_conflict) instead
of silently returning the first result.

Agents receive only a Dispatcher (no registration or ACL API is reachable
from an agent), so they cannot grant themselves permissions; and message
schemas reject unknown keys, so no message can carry permission changes.
Failure to execute is an error code in a result dict, never an exception
that leaks into the agent loop, and denied attempts are still traced.
"""

import hashlib
import json
import re
import time

from .schemas import SchemaError, validate

MAX_CALLS_PER_TASK = 10
ATTEMPT_ALLOWANCE = 4  # denied/invalid attempts allowed beyond authorized calls
# Shape an adapter must use for a failure code to be honored as a denial
# code (see ToolDispatcher._call). Content-free and trace-safe by shape:
# lowercase words only, so no exception text can ride into a trace.
_FAILURE_CODE = re.compile(r"[a-z][a-z0-9_]{0,59}")


class ToolError(Exception):
    def __init__(self, code, message=""):
        super().__init__(code + (": " + message if message else ""))
        self.code = code


class ToolSpec:
    def __init__(self, name, handler, arguments, allowed_roles, *, external=False, write=False):
        self.name = name
        self.handler = handler
        self.arguments = arguments
        self.allowed_roles = frozenset(allowed_roles)
        self.external = external
        self.write = write


def _expected_names(schema):
    return sorted((schema or {}).get("properties", {}))


def argument_hint(schema, error):
    """A field-level reason for an argument-schema violation, safe to show the
    model and to put in a trace.

    Added after the B scenario failure (2026-11-29): the model called
    `fetch_web` four times with an invalid shape and every denial said only
    `invalid_arguments`, so it repeated the same guess until the round died.
    The hint names the field and the expectation, never a value: the
    validator's messages already carry only schema-derived names and generic
    words, EXCEPT the unknown-keys list, which is model-authored text and is
    dropped here (a key name could otherwise carry a transcript excerpt into
    a content-free trace).
    """
    message = str(error)
    if "unknown keys" in message:
        return ("unrecognized argument name (not echoed); this tool accepts "
                "only: %s" % (", ".join(_expected_names(schema)) or "(none)"))
    if len(message) > 200:
        message = message[:200]
    return message.replace("arguments ", "argument ").replace("value ", "argument ")


def tool_signature(spec):
    """`name(required: type, optional?: type)` — the argument contract the
    model is actually shown, so it does not have to guess a shape."""
    schema = spec.arguments or {}
    required = set(schema.get("required", ()))
    parts = []
    for name in _expected_names(schema):
        shape = (schema.get("properties") or {}).get(name) or {}
        kind = shape.get("type") or ("array" if "items" in shape else "any")
        if shape.get("enum"):
            kind = "|".join(str(item) for item in shape["enum"][:6])
        parts.append("%s%s: %s" % (name, "" if name in required else "?", kind))
    return "%s(%s)" % (spec.name, ", ".join(parts) if parts else "no arguments")


class OutboundPolicy:
    """Everything external must pass here. Disabled by default: local data
    can never leave the machine unless the operator enables the policy, the
    host is explicitly allowed, and each query is approved (or covered by an
    explicitly configured safe-term vocabulary). Displaying a query is not
    approving it; approval is a callback the operator wires, and its absence
    means denial.

    `max_terms` (default 12) rejects long queries outright as
    `query_not_a_term`: a knowledge lookup is a concept, not a sentence. It
    is a privacy HEURISTIC against transcript-sized queries leaving the
    machine — heuristic, not a guarantee, and it is not what stops a
    motivated model, which is what the approver gate is for.
    """

    def __init__(self, enabled=False, hosts=(), auto_terms=None, approver=None, max_terms=12):
        self.enabled = bool(enabled)
        self.hosts = frozenset(hosts)
        self.auto_terms = frozenset(term.casefold() for term in (auto_terms or ())) or None
        self.approver = approver
        self.max_terms = int(max_terms)

    def check(self, host, query):
        if not self.enabled:
            raise ToolError("external_disabled", "external retrieval is disabled by default")
        if host not in self.hosts:
            raise ToolError("host_denied", "host is not in the configured allow-list")
        if not isinstance(query, str) or not 1 <= len(query) <= 200:
            raise ToolError("invalid_arguments", "query must be 1..200 characters")
        words = [word for word in query.casefold().split() if word]
        if not words:
            raise ToolError("invalid_arguments", "query has no terms")
        if self.max_terms and len(words) > self.max_terms:
            raise ToolError(
                "query_not_a_term",
                "%d terms; an outbound knowledge query must be a short term, not a "
                "sentence (a transcript excerpt never leaves this machine)" % len(words),
            )
        if self.auto_terms:
            stripped = [word.strip(".,;:?!()\"'") for word in words]
            if all(word in self.auto_terms for word in stripped):
                return  # covered by the explicitly configured safe vocabulary
        if self.approver is None:
            raise ToolError(
                "approval_required", "no approver configured; queries are not sent"
            )
        if not self.approver(host, query):
            raise ToolError("approval_denied", "the operator denied this query")


class TaskBudget:
    """Two bounded counters, deliberately distinct:

    max_attempts     consumed by EVERY dispatcher.call (attempt gate)
    max_tool_calls   consumed only by calls that passed every validation
                     gate (execution budget); external calls also have a
                     sub-budget
    """

    def __init__(self, max_tool_calls=MAX_CALLS_PER_TASK, max_external_calls=2,
                 max_attempts=None):
        self.max_tool_calls = max_tool_calls
        self.max_external_calls = max_external_calls
        self.max_attempts = (max_tool_calls + ATTEMPT_ALLOWANCE
                             if max_attempts is None else max_attempts)
        self.tool_calls = 0
        self.external_calls = 0
        self.attempts = 0

    def take_attempt(self):
        if self.attempts >= self.max_attempts:
            raise ToolError("attempt_budget_exhausted", "task attempt budget")
        self.attempts += 1

    def take(self, external):
        if self.tool_calls >= self.max_tool_calls:
            raise ToolError("budget_exhausted", "task tool-call budget")
        if external and self.external_calls >= self.max_external_calls:
            raise ToolError("budget_exhausted", "task external-call budget")
        self.tool_calls += 1
        if external:
            self.external_calls += 1


def _arguments_digest(arguments):
    try:
        canonical = json.dumps(arguments, sort_keys=True, allow_nan=False, default=str)
    except (TypeError, ValueError):
        canonical = repr(arguments)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class ToolRegistry:
    def __init__(self, trace=None, outbound_policy=None):
        self.specs = {}
        self.trace = trace
        self.outbound_policy = outbound_policy or OutboundPolicy()
        # One idempotency ledger per registry, keyed (task_id, op_id):
        # cross-task op_id collisions can never share a receipt, and
        # duplicate writes are caught across rounds within one task.
        self.write_receipts = {}
        # (task_id, call_digest) -> True, for the retry/repeat statistic
        self.seen_calls = set()
        # audit trail of which handlers actually ran (benchmark/enforcement)
        self.executed_tool_names = []
        self.stats = {
            "attempted": 0, "authorized": 0, "executed": 0, "succeeded": 0,
            "duplicate_receipts": 0, "repeat_attempts": 0, "denied": {},
        }

    def add(self, spec):
        if spec.name in self.specs:
            raise ValueError("tool already registered")
        self.specs[spec.name] = spec

    def allowed_for(self, role):
        return sorted(name for name, spec in self.specs.items() if role in spec.allowed_roles)

    def signatures_for(self, role):
        """The same tool list the role may call, with the argument contract
        spelled out. Enforcement is unchanged (the schema is still what is
        validated); this only stops the prompt from hiding the shape."""
        return [tool_signature(spec)
                for name, spec in sorted(self.specs.items())
                if role in spec.allowed_roles]

    def dispatcher(self, role, task_id, budget):
        return ToolDispatcher(self, role, task_id, budget)


class ToolDispatcher:
    """The only tool surface an agent ever receives. No register/ACL methods:
    self-escalation has no reachable path."""

    def __init__(self, registry, role, task_id, budget):
        self._registry = registry
        self.role = role
        self.task_id = task_id
        self.budget = budget

    def allowed(self):
        return self._registry.allowed_for(self.role)

    def signatures(self):
        return self._registry.signatures_for(self.role)

    def call(self, tool, arguments, op_id=None):
        started = time.perf_counter()
        outcome = self._call(tool, arguments, op_id)
        if self._registry.trace is not None:
            fields = {"role": self.role, "tool": tool, "error": outcome.get("error"),
                      "duplicate": outcome.get("duplicate", False),
                      "latency_ms": round((time.perf_counter() - started) * 1000, 2)}
            if outcome.get("detail"):
                # field-level reason only (see argument_hint): never a value
                # the model supplied, so a content-free trace stays free of it
                fields["error_detail"] = outcome["detail"]
            self._registry.trace.event(
                "tool_call", outcome["ok"] and "ok" or "denied", **fields)
        return outcome

    def _call(self, tool, arguments, op_id):
        def deny(code, detail=None):
            denied = self._registry.stats["denied"]
            denied[code] = denied.get(code, 0) + 1
            result = {"ok": False, "error": code}
            if detail:
                result["detail"] = detail
            return result

        # Attempt gate FIRST: invalid and unauthorized attempts consume
        # budget too, so garbage cannot be hurled for free.
        self._registry.stats["attempted"] += 1
        try:
            self.budget.take_attempt()
        except ToolError:
            return deny("attempt_budget_exhausted")
        call_key = (self.task_id, tool, _arguments_digest(arguments))
        if call_key in self._registry.seen_calls:
            self._registry.stats["repeat_attempts"] += 1
        else:
            self._registry.seen_calls.add(call_key)
        spec = self._registry.specs.get(tool)
        if spec is None:
            return deny("unknown_tool")  # never executes, never reaches the handler
        if self.role not in spec.allowed_roles:
            return deny("permission_denied")
        try:
            if not isinstance(arguments, dict):
                raise SchemaError("arguments must be an object")
            validate(arguments, spec.arguments, "arguments")
        except SchemaError as error:
            return deny("invalid_arguments", argument_hint(spec.arguments, error))
        if spec.external:
            try:
                self._registry.outbound_policy.check(
                    arguments.get("host", ""), arguments.get("query", "")
                )
            except ToolError as error:
                return deny(error.code)
        # Past this line the call was authorized; budgets can still block it.
        self._registry.stats["authorized"] += 1
        try:
            self.budget.take(spec.external)
        except ToolError:
            return deny("budget_exhausted")
        if spec.write:
            if not op_id:
                return deny("invalid_arguments")  # writes need an idempotency key
            # Receipts are scoped to (task, operation): another task's
            # op_id can never read or shadow this task's result.
            key = (self.task_id, op_id)
            digest = _arguments_digest(arguments)
            entry = self._registry.write_receipts.get(key)
            if entry is not None:
                if entry["arguments_digest"] != digest:
                    return deny("idempotency_conflict")
                self._registry.stats["duplicate_receipts"] += 1
                return {"ok": True, "result": entry["result"], "duplicate": True}
        self._registry.stats["executed"] += 1
        self._registry.executed_tool_names.append(tool)
        try:
            result = spec.handler(**arguments)
        except ToolError as error:
            return deny(error.code)
        except Exception as error:
            # Adapters carry explicit failure codes (external_knowledge);
            # keeping the code visible in the denial is what makes retry
            # behavior auditable. Anything unshaped stays a generic
            # tool_error so no exception text leaks into a trace.
            code = getattr(error, "code", None)
            if isinstance(code, str) and _FAILURE_CODE.fullmatch(code):
                return deny(code)
            return deny("tool_error")
        if spec.write:
            self._registry.write_receipts[key] = {"arguments_digest": digest, "result": result}
        self._registry.stats["succeeded"] += 1
        return {"ok": True, "result": result}
