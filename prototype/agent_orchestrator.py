"""The deterministic orchestrator: routing, bounded loops, budgets, publication.

The orchestrator is plain code — that is deliberate. Everything that must be
reliable (round limits, budgets, ACL enforcement, provenance, publication)
is deterministic; only routing, tool choice and the sufficiency verdict are
model decisions. Boundaries enforced here:

- Only the orchestrator builds envelopes and publishes final_response; agent
  functions return payloads. A verdict can never publish itself.
- Confidence is only ever downgraded (invalid citations, missing support).
- Hard limits: rounds, decisions per round, agent model calls, task wall
  clock, per-decision model attempts + token escalations + repairs + wall
  clock, tool attempt budget, tool execution budget, external calls.
  Exhaustion produces an explicit state, not a hang.
- Traces are content-free by default; question text, answers and excerpts
  enter the log only when content_logging=True (synthetic evaluation mode).
"""

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .agent_corpus import CorpusError
from .agent_evidence import BoardError, EvidenceBoard
from .agent_llm import ModelProvider, ProviderError
from .agent_messages import make_message, validate_message
from .agent_roles import (
    VERDICT_SCHEMA,
    archivist_decide,
    choose_route,
    verifier_verdict,
)
from .agent_tools import OutboundPolicy, TaskBudget, ToolRegistry, ToolSpec
from .pipeline import create_run
from .schemas import SchemaError, validate
from .transfer import atomic_json

DEFAULT_CONFIG = {
    "max_rounds": 2,           # initial round + bounded feedback rounds
    "max_decisions_per_round": 4,
    "max_agent_calls": 12,     # total model decision calls across the task
    "max_tool_calls": 6,       # authorized executions per task
    "max_external_calls": 1,
    "max_tool_attempts": None, # every dispatcher call incl. denials; None -> +4 allowance
    "task_deadline_seconds": 300.0,  # wall clock across the whole task
    # per-model-decision bounded controller (see agent_roles.call_model):
    "max_repairs": 1,          # parse/schema repair prompts per decision
    "initial_max_tokens": 900,
    "max_max_tokens": 3000,
    "max_token_escalations": 2,
    "max_model_attempts": 4,
    "model_deadline_seconds": 150.0,
    "model_call_timeout": 60.0,
}

ABSTAIN_ANSWER = "I could not ground an answer in the available evidence."


class Trace:
    def __init__(self, directory, content_logging=False):
        self.path = directory / "trace.jsonl"
        self.content_logging = content_logging

    def event(self, stage, event, **fields):
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "stage": stage,
            "event": event,
            **fields,
        }
        with self.path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")


def make_external_record(host, query, excerpt):
    """Build the board record for a successful external fetch. The identity
    is derived from (host, query); the excerpt is sanitized text. Extracted
    so the eval harness exercises the identical production path."""
    return {
        "evidence_id": hashlib.sha256(("ext:" + host + ":" + query).encode("utf-8")).hexdigest()[:12],
        "source_type": "external",
        "source_id": "ext:" + host + "/" + hashlib.sha256(query.encode("utf-8")).hexdigest()[:8],
        "excerpt": excerpt,
    }


def neutralize_external(text):
    """Defense-in-depth fence for external text: strip control/format chars,
    collapse whitespace, hard cap. Not a prompt-injection guarantee; the
    Verifier prompt additionally treats evidence strictly as data."""
    cleaned = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(text))
    cleaned = " ".join(cleaned.split())
    return cleaned[:1200]


class AgentOrchestrator:
    def __init__(self, provider, corpus, *, outbound_policy=None, external_handler=None,
                 state_root="laptop-state/agent-runs", config=None, content_logging=False):
        if not isinstance(provider, ModelProvider):
            raise ValueError("provider must implement the ModelProvider interface")
        self.provider = provider
        self.corpus = corpus
        self.outbound_policy = outbound_policy or OutboundPolicy()
        self.external_handler = external_handler  # None -> fetch_web configured-off
        self.state_root = state_root
        self.config = dict(DEFAULT_CONFIG, **(config or {}))
        self.content_logging = bool(content_logging)

    def run(self, question, focus=None):
        task_id = uuid4().hex[:12]
        directory = create_run(self.state_root)
        trace = Trace(directory, self.content_logging)
        board = EvidenceBoard(directory, task_id)
        budget = TaskBudget(self.config["max_tool_calls"], self.config["max_external_calls"],
                            self.config["max_tool_attempts"])
        registry = self._registry(trace, budget, directory, board)
        issues = []
        agent_calls = [0]
        task_deadline = time.monotonic() + float(self.config["task_deadline_seconds"])

        def budgeted(function, *args, **kwargs):
            if time.monotonic() >= task_deadline:
                raise ProviderError("deadline", "task execution deadline exceeded")
            if agent_calls[0] >= self.config["max_agent_calls"]:
                raise ProviderError("budget", "agent model-call budget exhausted")
            agent_calls[0] += 1
            return function(*args, **kwargs)

        trace.event("task", "received", task_id=task_id, question_length=len(question),
                    **({"question": question} if self.content_logging else {}),
                    provider=self.provider.name, real_inference=self.provider.real_inference)
        try:
            question = validate(question, {"type": "string", "minLength": 1, "maxLength": 512}, "question")
        except SchemaError as error:
            return self._result(directory, task_id, "abstain", "", "LOW", [], issues + [str(error)],
                                board, budget, trace, tool_stats=registry.stats)

        try:
            route = budgeted(
                choose_route, self.provider, question, self.external_handler is not None, trace,
                self._model_budget(),
            )
        except ProviderError as error:
            # Routing is the one decision with a deterministic fallback:
            # without a model we answer locally at reduced confidence.
            route = "LOCAL"
            issues.append("routing_defaulted:" + error.kind)

        verdict = None
        rounds_used = 0
        for round_number in range(1, self.config["max_rounds"] + 1):
            rounds_used = round_number
            task_message = make_message(
                "orchestrator", "archivist", "task", task_id, round_number,
                {"question": question, "route": route,
                 **({"focus": focus} if focus else {}), "round": round_number},
            )
            self._trace_message(trace, task_message, self.content_logging)

            dispatcher = registry.dispatcher("archivist", task_id, budget)
            observations = []
            submitted = False
            for _ in range(self.config["max_decisions_per_round"]):
                try:
                    decision = budgeted(
                        archivist_decide, self.provider, question, route, dispatcher,
                        observations, budget.max_tool_calls - budget.tool_calls, trace,
                        self._model_budget(),
                    )
                except ProviderError as error:
                    return self._fail(directory, task_id, issues, board, budget, trace,
                                      "archivist", error, tool_stats=registry.stats)
                if decision["action"] == "submit":
                    accepted, rejected = self._materialize(decision.get("evidence", []), board, trace)
                    issues += ["evidence_rejected"] * rejected
                    trace.event("evidence_submit", "result", round=round_number,
                                accepted=accepted, rejected=rejected,
                                evidence_ids=[record["evidence_id"] for record in board.view()])
                    submitted = True
                    for gap in decision.get("gaps", []):
                        issues.append("archivist_gap:" + gap)
                    break
                tool = decision.get("tool", "")
                arguments = decision.get("arguments", {})
                # op_id (idempotency key for write tools) comes from the
                # validated call arguments, never from the agent's identity.
                outcome = dispatcher.call(tool, arguments, arguments.get("op_id"))
                if outcome["ok"] and tool == "fetch_web":
                    # External content enters the board only through this
                    # dispatcher-side path, sanitized and with provenance;
                    # the model can never author an external record.
                    host = decision.get("arguments", {}).get("host", "")
                    query = decision.get("arguments", {}).get("query", "")
                    excerpt = neutralize_external(
                        json.dumps(outcome.get("result"), ensure_ascii=False)
                    )
                    record = make_external_record(host, query, excerpt)
                    try:
                        board.add_external(record, host)
                    except BoardError:
                        issues.append("external_evidence_rejected")
                observations.append({
                    "tool": tool,
                    "ok": outcome["ok"],
                    "error": outcome.get("error"),
                    "result": outcome.get("result"),
                })
            if not submitted:
                issues.append("no_evidence_submitted_round_%d" % round_number)

            if not board.records:
                verdict = None
            else:
                try:
                    verdict = budgeted(
                        verifier_verdict, self.provider, question, board.view(),
                        round_number, trace, self._model_budget(),
                    )
                except ProviderError as error:
                    return self._fail(directory, task_id, issues, board, budget, trace,
                                      "verifier", error, tool_stats=registry.stats)
                validate(verdict, VERDICT_SCHEMA, "verdict")
                trace.event(
                    "verdict", "result", round=round_number,
                    sufficient=verdict["sufficient"], confidence=verdict["confidence"],
                    answer_length=len(verdict["answer"]), citations=len(verdict.get("citations", [])),
                    **({"answer": verdict["answer"]} if self.content_logging else {}),
                )

            if verdict and verdict["sufficient"]:
                break
            request = (verdict or {}).get("request")
            if not request or round_number >= self.config["max_rounds"]:
                break
            # The Verifier's request becomes a validated handoff message; it
            # still cannot call tools itself — only the next Archivist round
            # acts on it, and every external query passes the same gate then.
            request_message = make_message(
                "verifier", "orchestrator", "retrieval_request", task_id, round_number, request
            )
            validate_message(request_message, expected_sender="verifier", task_id=task_id)
            self._trace_message(trace, request_message, self.content_logging)
            focus = request["queries"][0]
            trace.event("feedback", "round", next_round=round_number + 1,
                        query_count=len(request["queries"]))

        # Publication is the orchestrator's alone; the verdict only proposes.
        if verdict is None:
            status, answer, confidence, citations = "abstain", ABSTAIN_ANSWER, "LOW", []
        elif not verdict["sufficient"]:
            status = "abstain" if not verdict["answer"] else "partial"
            answer = verdict["answer"] or ABSTAIN_ANSWER
            confidence = "LOW"
            citations = self._ground_citations(verdict, board, issues)
        else:
            citations = self._ground_citations(verdict, board, issues)
            if not verdict["answer"]:
                status, answer, confidence = "abstain", ABSTAIN_ANSWER, "LOW"
            elif not citations:
                # An answer the orchestrator cannot ground is never published
                # as answered: explicit partial/LOW instead.
                status, answer, confidence = "partial", verdict["answer"], "LOW"
            else:
                status, answer, confidence = "answered", verdict["answer"], verdict["confidence"]
        final_message = make_message(
            "orchestrator", "user", "final_response", task_id, rounds_used,
            {"status": status, "answer": answer, "confidence": confidence, "citations": citations},
        )
        self._trace_message(trace, final_message, self.content_logging)
        return self._result(directory, task_id, status, answer, confidence, citations,
                            issues, board, budget, trace, rounds_used=rounds_used,
                            tool_stats=registry.stats)

    def _model_budget(self):
        cfg = self.config
        return {
            "initial_max_tokens": cfg["initial_max_tokens"],
            "max_max_tokens": cfg["max_max_tokens"],
            "max_escalations": cfg["max_token_escalations"],
            "max_repairs": cfg["max_repairs"],
            "max_attempts": cfg["max_model_attempts"],
            "deadline_seconds": cfg["model_deadline_seconds"],
            "call_timeout": cfg["model_call_timeout"],
        }

    def _registry(self, trace, budget, directory, board):
        registry = ToolRegistry(trace, self.outbound_policy)
        corpus = self.corpus
        registry.add(ToolSpec(
            "list_recordings", lambda: corpus.list_sources(),
            {"type": "object", "additionalProperties": False, "properties": {}},
            ("archivist",),
        ))
        registry.add(ToolSpec(
            "search_recordings",
            lambda query, source_id=None, limit=5: corpus.search(query, source_id, limit),
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["query"],
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 512},
                    "source_id": {"type": "string", "minLength": 1, "maxLength": 80},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                },
            },
            ("archivist",),
        ))
        registry.add(ToolSpec(
            "read_window",
            lambda source_id, start, end: corpus.window(source_id, start, end),
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["source_id", "start", "end"],
                "properties": {
                    "source_id": {"type": "string", "minLength": 1, "maxLength": 80},
                    "start": {"type": "number", "minimum": 0, "maximum": 7201},
                    "end": {"type": "number", "minimum": 0, "maximum": 7201},
                },
            },
            ("archivist",),
        ))
        registry.add(ToolSpec(
            "save_note",
            lambda note, op_id: self._save_note(directory, note, op_id),
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["note", "op_id"],
                "properties": {
                    "note": {"type": "string", "minLength": 1, "maxLength": 500},
                    "op_id": {"type": "string", "pattern": r"[a-f0-9]{12}"},
                },
            },
            ("archivist",),
            write=True,
        ))

        def fetch_web(query, host):
            if self.external_handler is None:
                from .agent_tools import ToolError

                raise ToolError("external_not_configured")
            return self.external_handler(query, host)

        # External tool: archivist-allowed, but the OutboundPolicy gate runs
        # before the handler regardless; the Verifier has no path to it.
        registry.add(ToolSpec(
            "fetch_web", fetch_web,
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["query", "host"],
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 200},
                    "host": {"type": "string", "pattern": r"[a-z0-9.-]{1,105}"},
                },
            },
            ("archivist",),
            external=True,
        ))
        return registry

    def _save_note(self, directory, note, op_id):
        atomic_json(directory / ("note-" + op_id + ".json"), {"note": note})
        return {"stored": op_id}

    def _materialize(self, refs, board, trace):
        accepted = rejected = 0
        for ref in refs:
            try:
                record = self.corpus.materialize_evidence(ref)
            except (CorpusError, KeyError, TypeError):
                rejected += 1
                continue
            try:
                if board.add_recording(record):
                    accepted += 1
            except BoardError:
                rejected += 1
        return accepted, rejected

    def _ground_citations(self, verdict, board, issues):
        citations = [c for c in verdict.get("citations", []) if c in board.ids()]
        if len(citations) != len(verdict.get("citations", [])):
            issues.append("citation_not_on_board")
        if verdict["answer"] and not citations:
            issues.append("unsupported_answer_without_citations")
        return citations

    def _trace_message(self, trace, message, content_logging):
        trace.event(
            "message", message["intent"], sender=message["sender"],
            recipient=message["recipient"], round=message["round"], msg_id=message["msg_id"],
            **({"payload": message["payload"]} if content_logging else {}),
        )

    def _fail(self, directory, task_id, issues, board, budget, trace, stage, error,
              tool_stats=None):
        issues.append("model_failure_" + stage + ":" + error.kind)
        trace.event("task", "failed", failed_stage=stage, kind=error.kind)
        return self._result(directory, task_id, "failed_model", "", "LOW", [], issues,
                            board, budget, trace, tool_stats=tool_stats)

    def _result(self, directory, task_id, status, answer, confidence, citations, issues,
                board, budget, trace, rounds_used=1, tool_stats=None):
        result = {
            "schema_version": "1.0",
            "task_id": task_id,
            "status": status,
            "answer": answer,
            "confidence": confidence,
            "citations": citations,
            "issues": issues,
            "rounds_used": rounds_used,
            "budget_used": {
                "tool_calls": budget.tool_calls,
                "external_calls": budget.external_calls,
                "attempts": budget.attempts,
            },
            "tool_stats": tool_stats or {},
            "model": {"provider": self.provider.name, "real_inference": self.provider.real_inference},
            "evidence_count": len(board.records),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        atomic_json(directory / "result.json", result)
        trace.event("task", "finished", status=status, confidence=confidence)
        return {"directory": str(directory), "result": result}
