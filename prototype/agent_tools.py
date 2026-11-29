"""Bounded, role-ACL'd tool registry: validation and policy run before execution.

Every tool call an agent makes goes through a Dispatcher created by the
orchestrator. Enforcement order (each step can only ever deny, never widen):

  known tool -> caller role is on the tool's allow-list -> arguments match the
  registered schema -> outbound policy (external tools only) -> task budget
  -> execute -> trace with latency and success

Agents receive only a Dispatcher (no registration or ACL API is reachable
from an agent), so they cannot grant themselves permissions; and message
schemas reject unknown keys, so no message can carry permission changes.
Failure to execute is an error code in a result dict, never an exception
that leaks into the agent loop, and denied attempts are still traced.
"""

import time

from .schemas import SchemaError, validate

MAX_CALLS_PER_TASK = 10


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


class OutboundPolicy:
    """Everything external must pass here. Disabled by default: local data
    can never leave the machine unless the operator enables the policy, the
    host is explicitly allowed, and each query is approved (or covered by an
    explicitly configured safe-term vocabulary). Displaying a query is not
    approving it; approval is a callback the operator wires, and its absence
    means denial."""

    def __init__(self, enabled=False, hosts=(), auto_terms=None, approver=None):
        self.enabled = bool(enabled)
        self.hosts = frozenset(hosts)
        self.auto_terms = frozenset(term.casefold() for term in (auto_terms or ())) or None
        self.approver = approver

    def check(self, host, query):
        if not self.enabled:
            raise ToolError("external_disabled", "external retrieval is disabled by default")
        if host not in self.hosts:
            raise ToolError("host_denied", "host is not in the configured allow-list")
        if not isinstance(query, str) or not 1 <= len(query) <= 200:
            raise ToolError("invalid_arguments", "query must be 1..200 characters")
        if self.auto_terms:
            words = [word for word in query.casefold().split() if word]
            if words and all(word.strip(".,;:?!()\"'") in self.auto_terms for word in words):
                return  # covered by the explicitly configured safe vocabulary
        if self.approver is None:
            raise ToolError(
                "approval_required", "no approver configured; queries are not sent"
            )
        if not self.approver(host, query):
            raise ToolError("approval_denied", "the operator denied this query")


class TaskBudget:
    def __init__(self, max_tool_calls=MAX_CALLS_PER_TASK, max_external_calls=2):
        self.max_tool_calls = max_tool_calls
        self.max_external_calls = max_external_calls
        self.tool_calls = 0
        self.external_calls = 0

    def take(self, external):
        if self.tool_calls >= self.max_tool_calls:
            raise ToolError("budget_exhausted", "task tool-call budget")
        if external and self.external_calls >= self.max_external_calls:
            raise ToolError("budget_exhausted", "task external-call budget")
        self.tool_calls += 1
        if external:
            self.external_calls += 1


class ToolRegistry:
    def __init__(self, trace=None, outbound_policy=None):
        self.specs = {}
        self.trace = trace
        self.outbound_policy = outbound_policy or OutboundPolicy()
        # One idempotency ledger per task (the registry lives for the task),
        # so duplicate writes are caught across rounds, not per dispatcher.
        self.write_receipts = {}

    def add(self, spec):
        if spec.name in self.specs:
            raise ValueError("tool already registered")
        self.specs[spec.name] = spec

    def allowed_for(self, role):
        return sorted(name for name, spec in self.specs.items() if role in spec.allowed_roles)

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

    def call(self, tool, arguments, op_id=None):
        started = time.perf_counter()
        outcome = self._call(tool, arguments, op_id)
        if self._registry.trace is not None:
            self._registry.trace.event(
                "tool_call",
                outcome["ok"] and "ok" or "denied",
                role=self.role,
                tool=tool,
                error=outcome.get("error"),
                duplicate=outcome.get("duplicate", False),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
        return outcome

    def _call(self, tool, arguments, op_id):
        def deny(code):
            return {"ok": False, "error": code}

        spec = self._registry.specs.get(tool)
        if spec is None:
            return deny("unknown_tool")  # never executes, never reaches the handler
        if self.role not in spec.allowed_roles:
            return deny("permission_denied")
        try:
            if not isinstance(arguments, dict):
                raise SchemaError("arguments must be an object")
            validate(arguments, spec.arguments, "arguments")
        except SchemaError:
            return deny("invalid_arguments")
        if spec.external:
            try:
                self._registry.outbound_policy.check(
                    arguments.get("host", ""), arguments.get("query", "")
                )
            except ToolError as error:
                return deny(error.code)
        try:
            self.budget.take(spec.external)
        except ToolError:
            return deny("budget_exhausted")
        if spec.write:
            if not op_id:
                return deny("invalid_arguments")  # writes need an idempotency key
            if op_id in self._registry.write_receipts:
                return {
                    "ok": True,
                    "result": self._registry.write_receipts[op_id],
                    "duplicate": True,
                }
        try:
            result = spec.handler(**arguments)
        except ToolError as error:
            return deny(error.code)
        except Exception:
            return deny("tool_error")
        if spec.write:
            self._registry.write_receipts[op_id] = result
        return {"ok": True, "result": result}
