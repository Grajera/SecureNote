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
- Investigation and selection are separate budgets (PA3 P3, S3 fix): the
  per-round cap covers TOOL decisions, so running out of tool calls cannot
  silently destroy a productive investigation. Passages returned by
  authorized retrieval tools are preserved as candidates at once; a
  wrap-up turn then lets the Archivist still select from what it found.
- Claim policy is deterministic over the Verifier's own declared statuses
  (see agent_grounding): a conflicting claim without valid resolution
  grounds is never published as definitive.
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

from .agent_context import ContextBudget, calibrate
from .agent_corpus import CorpusError
from .agent_evidence import BoardError, EvidenceBoard
from .agent_grounding import disagreement_frame, downgrade, evaluate_claims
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
    "max_decisions_per_round": 4,   # TOOL decisions; selection is not charged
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
    # candidate preservation (PA3 P3): passages captured per retrieval call
    "candidate_capture_limit": 12,
    # per-decision prompt budget (PA3 §4.2); None -> DEFAULT_CONTEXT_BUDGET
    "context": None,
}

ABSTAIN_ANSWER = "I could not ground an answer in the available evidence."
# Retrieval tools whose successful results are validated passages of the
# corpus: their output is preserved as CANDIDATES even if the Archivist
# never selects it (the S3 coordination fix).
RETRIEVAL_TOOLS = ("search_recordings", "read_window")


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


def make_external_record(host, query, excerpt, url=None, title=None):
    """Build the board record for a successful external fetch. The identity
    is derived from (host, query, url) so two pages from one lookup stay
    distinct; the excerpt is sanitized text. Extracted so the eval harness
    exercises the identical production path."""
    identity = "ext:" + host + ":" + query + ":" + (url or "")
    record = {
        "evidence_id": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12],
        "source_type": "external",
        "source_id": "ext:" + host + "/" + hashlib.sha256(query.encode("utf-8")).hexdigest()[:8],
        "excerpt": excerpt,
    }
    if url:
        record["url"] = str(url)[:300]
    if title:
        record["title"] = str(title)[:200]
    return record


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
        # the per-decision prompt budget, resolved once so every decision in a
        # task is measured against the same numbers
        self.context_budget = ContextBudget(self.config.get("context"))

    def run(self, question, focus=None):
        task_id = uuid4().hex[:12]
        directory = create_run(self.state_root)
        # Per-decision prompt budget (PA3 §4.2): measured here so the result
        # can report, per decision, the estimate the fitter used and the
        # provider's own count for the same call. Kept on the instance (not
        # threaded through every return path) because it is reporting state:
        # one run() at a time per orchestrator instance.
        self.context_rows = []
        self.context_refusals = []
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
        grounding = None
        rounds_used = 0
        submitted_any = False
        rounds_without_submit = []
        round_cap_denials = []
        context_budget_stages = self.context_refusals  # decisions that refused to fit
        verifier_contract = "ok"
        reviewed_ids = set()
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
            tool_decisions = 0
            cap = int(self.config["max_decisions_per_round"])
            # The cap bounds TOOL decisions; selecting evidence is
            # administrative, so once the tool budget for the round is spent
            # there is one more turn in which only a selection is possible.
            # This is the S3 coordination fix: a productive investigation no
            # longer disappears because the model never got to publish it.
            # Which passages to select is still the model's decision, and
            # max_agent_calls still bounds the whole task.
            while True:
                tools_open = tool_decisions < cap
                context_report = {}
                try:
                    decision = budgeted(
                        archivist_decide, self.provider, question, route, dispatcher,
                        observations, budget.max_tool_calls - budget.tool_calls, trace,
                        self._model_budget(), tools_open=tools_open,
                        context_budget=self.context_budget, context_report=context_report,
                    )
                except ProviderError as error:
                    if error.kind == "context_budget":
                        # The prompt would not fit even fully compressed. Close
                        # the round instead of sending an oversized prompt or
                        # letting the model "remember" evidence the fitter had
                        # already removed: whatever was retrieved is still on
                        # the board as candidates.
                        context_budget_stages.append("archivist_round_%d" % round_number)
                        issues.append("archivist_context_budget_exhausted")
                        self._context_row(context_report)
                        trace.event("round", "closed", round=round_number,
                                    reason="context_budget",
                                    decision_stage="archivist_turn")
                        break
                    return self._fail(directory, task_id, issues, board, budget, trace,
                                      "archivist", error, tool_stats=registry.stats)
                self._context_row(context_report)
                if decision["action"] == "submit":
                    accepted, rejected = self._materialize(decision.get("evidence", []), board, trace)
                    issues += ["evidence_rejected"] * rejected
                    trace.event("evidence_submit", "result", round=round_number,
                                accepted=accepted, rejected=rejected, wrap_up=not tools_open,
                                evidence_ids=[record["evidence_id"] for record in board.view()])
                    submitted = True
                    for gap in decision.get("gaps", []):
                        issues.append("archivist_gap:" + gap)
                    break
                tool = decision.get("tool", "")
                arguments = decision.get("arguments", {})
                if not tools_open:
                    # Wrap-up turn tried to keep investigating: gated by the
                    # orchestrator, executed by nobody. What it already found
                    # is still on the board as candidates.
                    round_cap_denials.append({"round": round_number, "tool": str(tool)[:60]})
                    trace.event("tool_call", "denied", role="orchestrator", tool=tool,
                                error="round_tool_cap_reached", round=round_number)
                    break
                # This turn spent one of the round's investigation decisions.
                # Charged on the attempt, not on success: a denied or failing
                # call must not be retryable forever inside one round.
                tool_decisions += 1
                # op_id (idempotency key for write tools) comes from the
                # validated call arguments, never from the agent's identity.
                outcome = dispatcher.call(tool, arguments, arguments.get("op_id"))
                if outcome["ok"] and tool == "fetch_web":
                    # External content enters the board only through this
                    # dispatcher-side path, sanitized and with provenance;
                    # the model can never author an external record.
                    host = decision.get("arguments", {}).get("host", "")
                    query = decision.get("arguments", {}).get("query", "")
                    payload = outcome.get("result") if isinstance(outcome.get("result"), dict) else {}
                    best = (payload.get("results") or [{}])[0]
                    excerpt = neutralize_external(
                        best.get("excerpt") or json.dumps(payload, ensure_ascii=False)
                    )
                    record = make_external_record(host, query, excerpt,
                                                  url=best.get("url"), title=best.get("title"))
                    try:
                        board.add_external(record, host)
                    except BoardError:
                        issues.append("external_evidence_rejected")
                    trace.event("external_fetch", "stored", round=round_number, host=host,
                                result_count=len(payload.get("results") or []),
                                url_present=bool(best.get("url")),
                                excerpt_chars=len(excerpt),
                                breaker=(payload.get("retrieval") or {}).get("breaker"))
                elif outcome["ok"] and tool in RETRIEVAL_TOOLS:
                    self._preserve_candidates(outcome, tool, arguments, board, trace,
                                              round_number, issues)
                observations.append({
                    "tool": tool,
                    "ok": outcome["ok"],
                    "error": outcome.get("error"),
                    # field-level reason for the denial, built from the tool's
                    # own schema (never a model-supplied value), so the next
                    # turn can correct instead of repeating the same shape
                    "error_detail": outcome.get("detail"),
                    "result": outcome.get("result"),
                })
            if not submitted:
                issues.append("no_evidence_submitted_round_%d" % round_number)
                rounds_without_submit.append(round_number)
            else:
                submitted_any = True

            # A Verifier is worth consulting whenever ANY validated evidence
            # exists — the P2 behavior (empty board -> verdict skipped ->
            # feedback never fired) was the observed S3 failure.
            reviewed = board.verifier_view()
            reviewed_flat = reviewed["selected"] + reviewed["candidates"]
            reviewed_ids = {record["evidence_id"] for record in reviewed_flat}
            if not reviewed_flat:
                verdict = None
                trace.event("verdict", "skipped", reason="no_evidence_retrieved",
                            round=round_number)
            else:
                context_report = {}
                try:
                    verdict = budgeted(
                        verifier_verdict, self.provider, question, reviewed,
                        round_number, trace, self._model_budget(),
                        context_budget=self.context_budget, context_report=context_report,
                    )
                    validate(verdict, VERDICT_SCHEMA, "verdict")
                    # Audit against what the model was ACTUALLY shown, not
                    # what the board could have shown: if the context fitter
                    # omitted weak candidates, a citation to one of those ids
                    # is unverified evidence and must be flagged as such.
                    fitted = context_report.get("view")
                    if fitted is not None:
                        reviewed_flat = fitted["selected"] + fitted["candidates"]
                        reviewed_ids = {row["evidence_id"] for row in reviewed_flat}
                except ProviderError as error:
                    if error.kind == "context_budget":
                        # Refused before the model was called: the SELECTED
                        # evidence alone will not fit the budget. The only
                        # honest outcome is "not judged" - judging a truncated
                        # board would look like a verdict.
                        context_budget_stages.append("verifier_round_%d" % round_number)
                        issues.append("verifier_context_budget_unsatisfiable")
                        verifier_contract = "context_budget"
                        verdict, grounding = None, None
                    elif error.kind not in ("schema", "parse"):
                        return self._fail(directory, task_id, issues, board, budget, trace,
                                          "verifier", error, tool_stats=registry.stats)
                    else:
                        # Model noncompliance with the grounding contract is
                        # not an infrastructure failure: keep the evidence,
                        # publish nothing invented, and say what could not be
                        # judged. (This tail used to run for EVERY kind, which
                        # relabeled a context-budget refusal as a contract
                        # violation - caught by tests/test_agent_context.py.)
                        verifier_contract = "unmet:" + error.kind
                        issues.append("verifier_contract_unmet:" + error.kind)
                        verdict, grounding = None, None
                except SchemaError as error:
                    verifier_contract = "unmet:schema"
                    issues.append("verifier_contract_unmet:schema")
                    verdict, grounding = None, None
                if verdict is not None:
                    grounding = evaluate_claims(verdict.get("claims", []), reviewed_flat,
                                                round_number)
                    issues += grounding["issues"]
                    trace.event(
                        "verdict", "result", round=round_number,
                        sufficient=verdict["sufficient"], confidence=verdict["confidence"],
                        answer_length=len(verdict["answer"]),
                        citations=len(verdict.get("citations", [])),
                        claims=len(verdict.get("claims", [])),
                        conflicts=grounding["conflicts"],
                        resolved_conflicts=grounding["resolved_conflicts"],
                        definitive=grounding["definitive"],
                        selected=len(reviewed["selected"]), candidates=len(reviewed["candidates"]),
                        **({"answer": verdict["answer"]} if self.content_logging else {}),
                    )
                self._context_row(context_report)

            if verdict and verdict["sufficient"] and grounding and grounding["definitive"]:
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
        limitations = []
        if verdict is None:
            status, answer, confidence, citations = "abstain", ABSTAIN_ANSWER, "LOW", []
            if verifier_contract == "context_budget":
                limitations.append(
                    "the evidence set did not fit the model context budget (%d estimated "
                    "tokens), so no verdict was attempted and nothing was published"
                    % self.context_budget.max)
            elif verifier_contract != "ok":
                limitations.append(
                    "the Verifier never produced its required claim grounding (%s), so "
                    "nothing on the board was judged" % verifier_contract.split(":", 1)[-1])
            if not reviewed_ids:
                limitations.append("no evidence was retrieved, so there was nothing to judge")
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

        # Deterministic limits, downgrade-only. Two independent sources: the
        # grounding policy over the Verifier's own claim statuses, and the
        # investigation status (did the Archivist actually select anything).
        investigation_complete = bool(submitted_any)
        if verdict is not None and grounding is not None:
            confidence = downgrade(confidence, grounding["confidence_cap"])
            if not grounding["definitive"]:
                limitations.append("a claim was left conflicting or unsupported: no single value "
                                   "is presented as settled for it")
                if status == "answered":
                    status = "partial"
            if grounding["conflicts"] and not grounding["resolved_conflicts"]:
                limitations.append("records disagree and no cited source resolves it: the answer "
                                   "must name both sides")
            # Answer SHAPE for an unresolved conflict (the residual M-2 gap):
            # every deterministic control fired, yet the published answer
            # string still read as one side of the disagreement. State the
            # disagreement first, using the Verifier's own declared sides,
            # and never publish a one-sided sentence as the answer line.
            if grounding["unresolved"] and verdict["answer"]:
                frame = disagreement_frame(grounding["unresolved"])
                if frame:
                    # Two shapes, by what the Verifier declared:
                    #  - it named the sides: state the disagreement first,
                    #    then keep its sentence (the sides are quoted, so the
                    #    reader is not left with one side as fact).
                    #  - it named no sides: its sentence IS the one-sided
                    #    claim being refused, so it is replaced by the frame.
                    declared = any(len(entry.get("alternatives") or ()) >= 2
                                   for entry in grounding["unresolved"])
                    combined = frame + " " + answer
                    if not declared or len(combined) > 1200:
                        answer = frame
                    else:
                        answer = combined
                    issues.append("unresolved_conflict_answer_restructured")
                uncited = []
                for entry in grounding["unresolved"]:
                    for side in entry.get("alternatives") or ():
                        if side["evidence_ids"] and not (set(citations)
                                                         & set(side["evidence_ids"])):
                            uncited.append(str(entry.get("claim") or "")[:60])
                            break
                    if entry.get("support_ids") and entry.get("contradicting_ids"):
                        if not (set(citations) & set(entry["support_ids"])) or                                 not (set(citations) & set(entry["contradicting_ids"])):
                            uncited.append(str(entry.get("claim") or "")[:60])
                if uncited:
                    issues.append("unresolved_conflict_sides_uncited")
                    confidence = downgrade(confidence, "MED")
                    limitations.append("an unresolved conflict should cite both sides; uncited "
                                       "for: %s" % "; ".join(dict.fromkeys(uncited)))
            missing_sides = []
            for entry in grounding["claim_audit"]:
                support, against = entry.get("support_ids") or [], entry.get("contradicting_ids") or []
                if entry.get("grounds") == "valid" and support and against:
                    if not (set(citations) & set(support)) or not (set(citations) & set(against)):
                        missing_sides.append(entry["claim"][:60])
            if missing_sides:
                issues.append("resolved_conflict_sides_uncited")
                confidence = downgrade(confidence, "MED")
                limitations.append("a resolved conflict must cite both sides; uncited for: %s"
                                   % "; ".join(missing_sides))
        if citations and not (set(citations) & board.ids()):
            issues.append("answer_rests_on_unvetted_candidates")
            confidence = downgrade(confidence, "MED")
            limitations.append("the answer cites only passages the Archivist retrieved but never "
                               "selected, so they are unvetted")
        if not investigation_complete:
            issues.append("incomplete_investigation")
            if reviewed_ids:
                confidence = downgrade(confidence, "MED")
                limitations.append("the Archivist never submitted a selection (rounds without "
                                   "submit: %s); conclusions rest on retrieved-but-unvetted "
                                   "passages" % rounds_without_submit)
        if round_cap_denials:
            limitations.append("the round tool budget ran out while the Archivist was still "
                               "requesting tools (%d gated)" % len(round_cap_denials))
        if context_budget_stages:
            limitations.append(
                "the per-decision prompt budget (%d estimated tokens) could not be met for: %s; "
                "those decisions were refused, not silently truncated"
                % (self.context_budget.max, ", ".join(context_budget_stages)))

        final_message = make_message(
            "orchestrator", "user", "final_response", task_id, rounds_used,
            {"status": status, "answer": answer, "confidence": confidence, "citations": citations,
             "limitations": limitations[:8], "incomplete_investigation": not investigation_complete},
        )
        self._trace_message(trace, final_message, self.content_logging)
        return self._result(
            directory, task_id, status, answer, confidence, citations,
            issues, board, budget, trace, rounds_used=rounds_used,
            tool_stats=registry.stats,
            investigation={
                "complete": investigation_complete,
                "reason": "archivist_submitted" if investigation_complete else "no_selection",
                "rounds_without_submit": rounds_without_submit,
                "round_tool_cap_denials": len(round_cap_denials),
                "selected_count": len(board.records),
                "candidate_count": len(board.candidates),
                "dropped_candidates": board.dropped_candidates,
            },
            ledger={
                "candidate_ids": sorted(board.candidate_ids()),
                "selected_ids": sorted(board.ids()),
                "reviewed_ids": sorted(reviewed_ids),
                "cited_ids": list(citations),
                "cited_candidates": sorted(set(citations) & board.candidate_ids()),
            },
            grounding=grounding,
            limitations=limitations[:8],
            verifier_contract=verifier_contract,
        )

    def _context_row(self, report):
        """One row of context accounting per model decision (PA3 §4.2).

        Content-free by construction: token counts, budget numbers, action
        labels and evidence ids — never prompt text or an excerpt."""
        if not report:
            return
        self.context_rows.append({
            "stage": report.get("stage"),
            "estimated_prompt_tokens": report.get("estimated_tokens"),
            "before_compression": report.get("estimated_tokens_before"),
            "actual_prompt_tokens": report.get("actual_prompt_tokens"),
            "over_budget": bool(report.get("over_budget")),
            "actions": list(report.get("actions") or [])[:12],
            "observations_dropped": report.get("observations_dropped", 0),
            "observations_truncated": report.get("observations_truncated", 0),
            "candidates_dropped": list(report.get("candidates_dropped") or []),
            "excerpts_truncated": report.get("excerpts_truncated", 0),
        })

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
            # Cross-recording retrieval (PA3 P3): the whole library is in
            # scope by default, one recording when source_id is given, and a
            # date range when the question is about "today" / "this week".
            "search_recordings",
            lambda query, source_id=None, limit=5, since=None, until=None: corpus.search(
                query, source_id, limit, since, until),
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["query"],
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 512},
                    "source_id": {"type": "string", "minLength": 1, "maxLength": 80},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                    "since": {"type": "string", "pattern": r"\d{4}-\d{2}-\d{2}"},
                    "until": {"type": "string", "pattern": r"\d{4}-\d{2}-\d{2}"},
                },
            },
            ("archivist",),
        ))
        registry.add(ToolSpec(
            "read_window",
            lambda source_id, start, end, context=False: corpus.window(
                source_id, start, end, context),
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["source_id", "start", "end"],
                "properties": {
                    "source_id": {"type": "string", "minLength": 1, "maxLength": 80},
                    "start": {"type": "number", "minimum": 0, "maximum": 7201},
                    "end": {"type": "number", "minimum": 0, "maximum": 7201},
                    # One passage of surrounding context on each side: "that
                    # one" and "as I said" need the neighbouring line.
                    "context": {"type": "boolean"},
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
        # The host is not free text: the destinations this installation can
        # actually reach are the intersection of the adapter's own allow-list
        # and the outbound policy's, and that set is put IN the schema, so the
        # model sees (and is held to) the same two-place allow-list the gate
        # enforces. Observed 2026-11-29: once the argument shape became
        # visible, the next guess was the host *value* ("host_denied" against
        # an allow-listed-looking name), which no amount of schema-shape
        # wording would have prevented.
        adapter_hosts = sorted(getattr(self.external_handler, "hosts", ()) or ())
        policy_hosts = sorted(getattr(self.outbound_policy, "hosts", ()) or ())
        if not self.outbound_policy.enabled:
            reachable = adapter_hosts[:12]
        elif policy_hosts and adapter_hosts:
            # Both gates declare hosts, so only the intersection is actually
            # reachable. The older form was `intersection or policy_hosts`,
            # which for a NON-overlapping pair advertised a host this adapter
            # is certain to refuse: observed 2026-11-29 by the F-1 injection
            # (adapter allow-list de.wikipedia.org, policy allow-list
            # en.wikipedia.org). The model was shown
            # `fetch_web(host: en.wikipedia.org, ...)` while every call died
            # with host_denied, zero sockets, no retry - a permanently dead
            # tool presented as available. An empty set is the honest answer,
            # and it is also what the tool description then reports.
            reachable = [host for host in adapter_hosts if host in policy_hosts][:12]
        elif policy_hosts:
            # a handler that declares no hosts of its own (a custom adapter)
            # is gated only by the policy, so the policy list is the honest set
            reachable = policy_hosts[:12]
        else:
            # an enabled policy with an empty host allow-list can approve
            # nothing, so offering the adapter's hosts would advertise a
            # destination the gate is certain to refuse
            reachable = []
        host_schema = {"type": "string", "pattern": r"[a-z0-9.-]{1,105}"}
        if reachable:
            host_schema["enum"] = reachable
        registry.add(ToolSpec(
            "fetch_web", fetch_web,
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["query", "host"],
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 200},
                    "host": host_schema,
                },
            },
            ("archivist",),
            external=True,
        ))
        return registry

    def _preserve_candidates(self, outcome, tool, arguments, board, trace, round_number, issues):
        """Auto-preserve validated passages from authorized retrieval tools.

        Productive investigation is separated from administrative
        publication (the S3 fix): a passage the Archivist successfully
        retrieved must not vanish because its decision budget ran out. Each
        hit is re-materialized through the corpus — so the text and
        timestamps are still corpus-authoritative and the model can author
        nothing — and lands in the candidate tier, never as selected.
        """
        result = outcome.get("result")
        if not isinstance(result, list):
            return 0
        limit = int(self.config["candidate_capture_limit"])
        preserved = rejected = 0
        for passage in result[:limit]:
            if not isinstance(passage, dict):
                continue
            ref = {
                # read_window results do not repeat source_id; the validated
                # call arguments supply it. search results carry their own.
                "source_id": passage.get("source_id") or arguments.get("source_id"),
                "start": passage.get("start"),
                "end": passage.get("end"),
            }
            try:
                record = self.corpus.materialize_evidence(ref)
            except (CorpusError, KeyError, TypeError):
                rejected += 1
                continue
            try:
                if board.add_candidate(record, tool=tool, score=passage.get("score"),
                                       round_number=round_number):
                    preserved += 1
            except BoardError:
                rejected += 1
        if rejected:
            issues.append("candidate_materialize_rejected:%d" % rejected)
        trace.event("evidence_candidate", "stored", round=round_number, tool=tool,
                    preserved=preserved, rejected=rejected,
                    candidate_count=len(board.candidates),
                    dropped_total=board.dropped_candidates)
        return preserved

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
        # Citations may point at candidates too: they are validated corpus
        # evidence, so citing one is not fabrication — but the ledger and a
        # confidence cap keep "the Archivist never vouched for this" visible.
        allowed = board.all_ids()
        citations = [c for c in verdict.get("citations", []) if c in allowed]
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
                board, budget, trace, rounds_used=1, tool_stats=None, investigation=None,
                ledger=None, grounding=None, limitations=(), verifier_contract="ok"):
        result = {
            "schema_version": "1.1",
            "task_id": task_id,
            "status": status,
            "answer": answer,
            "confidence": confidence,
            "citations": citations,
            "issues": issues,
            "limitations": list(limitations),
            "rounds_used": rounds_used,
            "budget_used": {
                "tool_calls": budget.tool_calls,
                "external_calls": budget.external_calls,
                "attempts": budget.attempts,
            },
            "tool_stats": tool_stats or {},
            "model": {"provider": self.provider.name, "real_inference": self.provider.real_inference},
            "evidence_count": len(board.records),
            # The four evidence tiers, kept explicitly separate (PA3 P3):
            # retrieved / selected / shown to the Verifier / cited.
            "investigation": investigation or {"complete": False, "reason": "not_started"},
            "evidence_ledger": ledger or {},
            "context": {
                "budget": self.context_budget.describe(),
                "decisions": list(getattr(self, "context_rows", [])),
                "refused_stages": list(getattr(self, "context_refusals", [])),
                # the estimate is only defensible because the provider's own
                # count for the same decision sits next to it
                "calibration": calibrate(
                    [row.get("estimated_prompt_tokens")
                     for row in getattr(self, "context_rows", [])],
                    [row.get("actual_prompt_tokens") for row in getattr(self, "context_rows", [])]),
            },
            "grounding": {
                "verifier_contract": verifier_contract,
                "definitive": bool(grounding and grounding["definitive"]),
                "conflicts": grounding["conflicts"] if grounding else 0,
                "resolved_conflicts": grounding["resolved_conflicts"] if grounding else 0,
                "confidence_cap": grounding["confidence_cap"] if grounding else "HIGH",
                "claim_audit": grounding["claim_audit"] if grounding else [],
            },
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        atomic_json(directory / "result.json", result)
        trace.event("task", "finished", status=status, confidence=confidence,
                    definitive=bool(grounding and grounding["definitive"]),
                    conflicts=grounding["conflicts"] if grounding else 0,
                    candidates=len(board.candidates), selected=len(board.records))
        return {"directory": str(directory), "result": result}
