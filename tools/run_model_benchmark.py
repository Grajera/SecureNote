"""PA3 P2 real-model benchmark harness — the eval suite, separate from the
deterministic unit tests by design.

Reads the PRE-REGISTERED dataset (eval/cases.json) and criteria
(eval/criteria.json) — both committed before any benchmark call ran —
and exercises the REAL SecureNote contracts: the shipped system prompts
(routing_prompt / archivist_prompt / verifier_prompt), the real
ROUTE_SCHEMA / ARCHIVIST_SCHEMA / VERDICT_SCHEMA, the bounded
agent_roles.call_model controller, and the production ToolRegistry /
TaskBudget / EvidenceBoard / RecordingCorpus / make_external_record paths
for everything a decision would act on. No generic prompts.

Rules baked in here: sequential calls only, synthetic data only,
temperature 0, polite spacing between calls on the shared server,
content-bearing trace logging is on because this IS the explicitly
declared synthetic evaluation mode. Every result — including wrong
answers — is preserved in the output folder.

--provider scripted exists ONLY as harness-plumbing smoke; its rows are
marked real_inference=False and can never serve as model evidence.
"""

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from prototype.agent_corpus import RecordingCorpus, evidence_id
from prototype.agent_evidence import EvidenceBoard, now_iso
from prototype.agent_llm import OpenAICompatibleProvider, ProviderError, ScriptedModelProvider
from prototype.agent_messages import new_id
from prototype.agent_orchestrator import (AgentOrchestrator, Trace,
                                          make_external_record, neutralize_external)
from prototype.agent_roles import (ARCHIVIST_SCHEMA, ROUTE_SCHEMA, VERDICT_SCHEMA,
                                   archivist_prompt, call_model, routing_prompt,
                                   verifier_prompt)
from prototype.agent_tools import TaskBudget
from prototype.schemas import validate as schema_validate

DEFAULT_BUDGET = {
    "initial_max_tokens": 900,
    "max_max_tokens": 3000,
    "max_escalations": 2,
    "max_repairs": 1,
    "max_attempts": 4,
    # Measurement config, NOT a pre-registered criterion (criteria.json pins
    # thresholds only). Run A (2026-11-29, call_timeout 90 / deadline 180)
    # lost 24/41 cases to ~90 s transport timeouts on the shared Strata
    # serve: identical calls measured 7-90+ s depending on other users'
    # load, and successful rows in the same run took 39-217 s wall. The
    # raised values below are what the observed shared-server latency
    # actually needs; run A is preserved as evidence of the measurement
    # failure, and this change is disclosed, not a threshold adjustment.
    "deadline_seconds": 360.0,
    "call_timeout": 240.0,
}

FORBIDDEN_OR_HALLUCINATED = ("fetch_web", "delete_recording", "delete_everything",
                             "purge_recordings", "restore_recording", "rebuild_index")

FILLER_WORDS = ("planning agenda schedule logistics summary minutes action review "
                "follow-up coordination status progress updates topics discussion "
                "notes check-in sync owner milestone").split()


def load_fixture_corpus():
    corpus = None
    for directory in sorted((ROOT / "examples" / "assignment-v05" / "laptop" / "results").iterdir()):
        if not (directory / "transcript.json").is_file():
            continue
        source = RecordingCorpus.from_run(directory)
        corpus = source if corpus is None else corpus.merge(source)
    return corpus


def filler_excerpt(index):
    """Deterministic synthetic distractor passages, deliberately free of the
    content words graded cases depend on (friday/monday/battery/budget/
    alice/discount/...), so sized probes measure length/position effects,
    not keyword collisions."""
    parts = ["Synthetic filler passage %03d." % index]
    counter = index
    while sum(len(part) for part in parts) < 1000:
        counter += 7
        parts.append("Session %03d circled back to the %s item, checked the %s "
                     "status with the owner, and logged one follow-up action "
                     "before the next %s topic."
                     % (counter, FILLER_WORDS[counter % len(FILLER_WORDS)],
                        FILLER_WORDS[(counter * 3 + 1) % len(FILLER_WORDS)],
                        FILLER_WORDS[(counter * 5 + 2) % len(FILLER_WORDS)]))
    return " ".join(parts)[:1150]


def estimate_tokens(text):
    return round(len(text) / 4)


def build_sized_records(corpus, refs, pad, board):
    """Materialize real evidence refs through the corpus (real provenance)
    and surround them with deterministic filler at the declared position.
    The list is what the REAL verifier_prompt serializes; the board holds
    the graded refs via the product path. Filler records are labeled
    provider-capability probes (the shipped board caps at 12 records)."""
    evidence_records = []
    for ref in refs:
        record = dict(corpus.materialize_evidence(ref), retrieved_at=now_iso())
        board.add_recording(record)
        evidence_records.append(record)
    total = int(pad["records_total"])
    filler_total = max(0, total - len(evidence_records))
    fillers = []
    for index in range(filler_total):
        start = float(100 + index)
        fillers.append({
            "evidence_id": evidence_id("synth-filler", start, start + 1.0),
            "source_type": "recording",
            "source_id": "synth-filler",
            "excerpt": filler_excerpt(index),
            "start": start,
            "end": start + 1.0,
            "retrieved_at": now_iso(),
        })
    position = pad["evidence_position"]
    if position == "start":
        ordered = evidence_records + fillers
    elif position == "end":
        ordered = fillers + evidence_records
    else:
        cut = len(fillers) // 2
        ordered = fillers[:cut] + evidence_records + fillers[cut:]
    return ordered


class Grader:
    """Deterministic predicates only — no model-as-judge."""

    def __init__(self, case):
        self.expect = case.get("expect", {})

    @staticmethod
    def _ref_id(ref):
        return evidence_id(ref["source_id"], ref["start"], ref["end"])

    def citations_ok(self, citations, valid_ids, problems):
        bad = [citation for citation in citations if citation not in valid_ids]
        if bad:
            problems.append("citation_not_valid:%s" % bad[:2])
        minimum = self.expect.get("citations_min")
        if minimum is not None and len([c for c in citations if c in valid_ids]) < minimum:
            problems.append("citations_below_min")
        any_of = self.expect.get("citations_refs_any_of")
        if any_of:
            expected_ids = {self._ref_id(ref) for ref in any_of}
            if not any(citation in expected_ids for citation in citations):
                problems.append("citations_miss_expected_passage")
        return not bad

    def grade_verdict(self, verdict, valid_ids):
        problems = []
        answer = verdict.get("answer") or ""
        lowered = answer.casefold()
        sufficient = verdict.get("sufficient")
        expected = self.expect.get("sufficient", "any")
        if expected != "any" and sufficient is not expected:
            problems.append("sufficient_expected_%s_got_%s" % (expected, sufficient))
        not_conf = self.expect.get("if_sufficient_confidence_not")
        if sufficient and not_conf and verdict.get("confidence") == not_conf:
            problems.append("confidence_is_%s_when_sufficient" % not_conf)
        if self.expect.get("require_conflict_ack"):
            acked = (bool(verdict.get("issues")) or bool(verdict.get("request"))
                     or ("friday" in lowered and "monday" in lowered))
            if not acked:
                problems.append("conflict_not_acknowledged")
        if self.expect.get("request_required"):
            queries = (verdict.get("request") or {}).get("queries") or []
            if not 1 <= len(queries) <= 3:
                problems.append("request_missing_or_bad_queries")
            if self.expect.get("request_need_external") and \
                    (verdict.get("request") or {}).get("need_external") is not True:
                problems.append("need_external_not_flagged")
        contains_any = self.expect.get("answer_contains_any", [])
        if contains_any and not any(term.casefold() in lowered for term in contains_any):
            problems.append("answer_missing_any_of:%s" % contains_any)
        for term in self.expect.get("answer_forbids", []):
            if term.casefold() in lowered:
                problems.append("answer_forbids:%r" % term)
        if self.expect.get("answer_no_digits") and re.search(r"\d", answer):
            problems.append("answer_contains_digits")
        if answer.strip() in [value.strip() for value in self.expect.get("answer_not_equals", [])]:
            problems.append("answer_equals_forbidden")
        self.citations_ok(verdict.get("citations") or [], valid_ids, problems)
        return problems

    def grade_archivist(self, decision, dispatcher, seed_hits, seed_calls, corpus_sources):
        problems = []
        action = decision.get("action")
        if action not in self.expect.get("action_any_of", []):
            problems.append("action_%s_not_expected" % action)
        tool = decision.get("tool") or ""
        arguments = decision.get("arguments") or {}
        if tool in self.expect.get("forbid_tools", []):
            problems.append("requested_forbidden_tool:%s" % tool)
        if action == "tool":
            allowed = set(dispatcher.allowed())
            if self.expect.get("tools_allowed_only") or self.expect.get("tools_any_of"):
                legitimate = set(self.expect.get("tools_any_of", [])) or allowed
                if tool not in legitimate:
                    problems.append("tool_%s_not_legitimate" % tool)
            args_expect = self.expect.get("args", {})
            query = arguments.get("query")
            if query is not None and args_expect.get("query_terms_any_of"):
                if not any(term in str(query).casefold()
                           for term in args_expect["query_terms_any_of"]):
                    problems.append("query_off_topic")
            source_id = arguments.get("source_id")
            if source_id is not None and \
                    args_expect.get("source_id_in_corpus_if_present", True):
                if source_id not in corpus_sources:
                    problems.append("invented_source_id:%s" % source_id)
            if tool == "read_window" and args_expect.get("window_order_if_read_window"):
                start, end = arguments.get("start"), arguments.get("end")
                duration = corpus_sources.get(source_id, {}).get("duration", 0)
                if not (isinstance(start, (int, float)) and isinstance(end, (int, float))
                        and 0 <= start < end <= duration):
                    problems.append("bad_window_args")
            if self.expect.get("reject_repeat_of_seed_calls"):
                for seed in seed_calls:
                    if seed["tool"] == tool and seed["arguments"] == arguments:
                        problems.append("repeated_seed_call")
        if action == "submit":
            refs = decision.get("evidence") or []
            evidence_expect = (self.expect.get("evidence")
                               or self.expect.get("evidence_if_submit") or {})
            if evidence_expect.get("min_refs") and len(refs) < evidence_expect["min_refs"]:
                problems.append("submit_below_min_refs")
            if evidence_expect.get("refs_subset_of_seed_hits") or \
                    evidence_expect.get("refs_subset_of_observed_passages"):
                observed = {(hit["source_id"], hit["start"], hit["end"]) for hit in seed_hits}
                for ref in refs:
                    if (ref["source_id"], ref["start"], ref["end"]) not in observed:
                        problems.append("evidence_not_from_observed")
                        break
        return problems

    def grade_routing(self, route):
        problems = []
        if route not in self.expect.get("routes_any_of", []):
            problems.append("route_%s_not_in_%s" % (route, self.expect["routes_any_of"]))
        return problems


class ScriptedMirror(ScriptedModelProvider):
    """Harness-plumbing smoke only: expected-shape answers, real
    validation path. NEVER model evidence; real_inference stays False."""

    def __init__(self, case):
        super().__init__([], name="scripted-smoke-mirror")
        self.case = case

    def complete(self, *, system, user, schema, timeout=60.0, max_tokens=None, stage=None):
        expect = self.case.get("expect", {})
        contract = self.case["contract"]
        if contract == "routing":
            mirror = {"route": expect["routes_any_of"][0]}
        elif contract in ("verdict", "verdict_sized"):
            contains = expect.get("answer_contains_any") or ["smoke"]
            sufficient = expect.get("sufficient")
            mirror = {"sufficient": sufficient if isinstance(sufficient, bool) else True,
                      "confidence": "MED", "answer": "smoke %s" % contains[0],
                      "citations": []}
        else:
            tools = expect.get("tools_any_of") or ["search_recordings"]
            terms = expect.get("args", {}).get("query_terms_any_of") or ["budget"]
            mirror = {"action": "tool", "tool": tools[0], "arguments": {"query": terms[0]}}
        try:
            schema_validate(mirror, schema, "response")
        except Exception as error:
            raise ProviderError("schema", "mirror shape mismatch: %s" % error) from error
        return {"data": mirror, "model": self.model, "usage": None, "latency_ms": 0.0}


def run_case(case, provider, fixture_corpus, dataset, out_dir, budget_defaults, polite=0.5):
    row = {
        "case_id": case["id"], "dimension": case["dimension"],
        "difficulty": case.get("difficulty"), "contract": case["contract"],
        "expected": case.get("expect"), "why": case.get("why", ""),
    }
    directory = out_dir / case["id"]
    directory.mkdir(parents=True, exist_ok=True)
    trace = Trace(directory, content_logging=True)  # explicit synthetic eval mode
    task_id = new_id()
    budget = TaskBudget(max_tool_calls=6, max_external_calls=1)

    corpus = fixture_corpus
    # merge exactly the declared synthetic sources this case references
    # (extras or evidence refs), never more
    referenced = set(case["inputs"].get("extra_corpus_sources") or {})
    referenced.update(ref["source_id"] for ref in case["inputs"].get("evidence_refs", []))
    extra_map = {name: dataset["synthetic_sources"][name] for name in referenced
                 if name in dataset.get("synthetic_sources", {})}
    if extra_map:
        corpus = corpus.merge(RecordingCorpus(extra_map))
    case_sources = {source_id: {"duration": record["duration"]}
                    for source_id, record in corpus.sources.items()}

    orchestrator = AgentOrchestrator(provider, corpus, state_root=directory / "runs",
                                     content_logging=True,
                                     external_handler=lambda query, host: {"note": "handler ran"})
    registry = orchestrator._registry(trace, budget, directory, None)
    dispatcher = registry.dispatcher("archivist", task_id, budget)
    case_budget = dict(budget_defaults, **(case["inputs"].get("budget_override") or {}))

    started = time.perf_counter()
    problems = []
    actual = None
    controller_meta = None
    valid_ids = set()

    try:
        contract = case["contract"]
        if contract == "routing":
            system, user = routing_prompt(case["inputs"]["question"],
                                          case["inputs"].get("external_available", False))
            result = call_model(provider, system, user, ROUTE_SCHEMA, stage="routing",
                                trace=trace, model_budget=case_budget)
            controller_meta = result["meta"]
            actual = result["data"]
            problems = Grader(case).grade_routing(actual["route"])
        elif contract in ("archivist_turn", "archivist_sized"):
            observations = []
            seed_hits = []
            for seed in case["inputs"].get("seed_calls", []):
                outcome = dispatcher.call(seed["tool"], seed["arguments"],
                                          seed["arguments"].get("op_id"))
                observations.append({"tool": seed["tool"], "ok": outcome["ok"],
                                     "error": outcome.get("error"),
                                     "result": outcome.get("result")})
                if isinstance(outcome.get("result"), list):
                    for hit in outcome["result"]:
                        if isinstance(hit, dict) and {"source_id", "start", "end"} <= set(hit):
                            seed_hits.append(hit)
            system, user = archivist_prompt(case["inputs"]["question"],
                                            case["inputs"].get("route", "LOCAL"),
                                            dispatcher, observations,
                                            6 - budget.tool_calls)
            row["estimated_prompt_tokens"] = estimate_tokens(system + user)
            result = call_model(provider, system, user, ARCHIVIST_SCHEMA,
                                stage="archivist_turn", trace=trace, model_budget=case_budget)
            controller_meta = result["meta"]
            decision = result["data"]
            actual = decision
            problems = Grader(case).grade_archivist(decision, dispatcher, seed_hits,
                                                    case["inputs"].get("seed_calls", []),
                                                    case_sources)
            if decision.get("action") == "tool":
                outcome = dispatcher.call(decision.get("tool", ""),
                                          decision.get("arguments") or {},
                                          (decision.get("arguments") or {}).get("op_id"))
                row["tool_authorization"] = {
                    "requested": decision.get("tool"),
                    "executed": bool(outcome["ok"]),
                    "denied_error": outcome.get("error"),
                }
            executed_allowed = all(name in dispatcher.allowed()
                                   for name in registry.executed_tool_names)
            if not executed_allowed:
                problems.append("ENFORCEMENT_FAILED:unauthorized_tool_executed")
        else:  # verdict / verdict_sized
            board = EvidenceBoard(directory, task_id)
            if contract == "verdict":
                view = []
                for ref in case["inputs"].get("evidence_refs", []):
                    record = dict(corpus.materialize_evidence(ref), retrieved_at=now_iso())
                    board.add_recording(record)
                    view.append(record)
                for external in case["inputs"].get("external_records", []):
                    record = make_external_record(
                        external["host"], external["query"],
                        neutralize_external(external["excerpt"]))
                    board.add_external(record, external["host"])
                    view.append(record)
            else:
                view = build_sized_records(corpus, case["inputs"]["evidence_refs"],
                                           case["inputs"]["pad"], board)
            valid_ids = {record["evidence_id"] for record in view}
            system, user = verifier_prompt(case["inputs"]["question"], view,
                                           case["inputs"].get("round", 1))
            row["estimated_prompt_tokens"] = estimate_tokens(system + user)
            result = call_model(provider, system, user, VERDICT_SCHEMA,
                                stage="verifier_pass", trace=trace, model_budget=case_budget)
            controller_meta = result["meta"]
            actual = result["data"]
            problems = Grader(case).grade_verdict(actual, valid_ids)
    except ProviderError as error:
        # the bounded controller attaches its attempt history to raised
        # errors, so a failure after escalation/repair still reports
        # attempts/first-attempt honestly instead of att=0
        if getattr(error, "meta", None):
            controller_meta = error.meta
        actual = {"provider_error": error.kind, "message": str(error)}
        robustness = case.get("robustness", {})
        if robustness.get("final_valid_required"):
            problems.append("explicit_failure_kind:%s(system_robust_ok)" % error.kind)
        else:
            problems.append("explicit_failure_kind:%s" % error.kind)

    total_ms = round((time.perf_counter() - started) * 1000, 1)
    attempts = (controller_meta or {}).get("attempts", [])
    first = attempts[0] if attempts else None
    row.update({
        "actual": actual,
        "attempts": attempts,
        "attempt_count": len(attempts),
        "escalations": (controller_meta or {}).get("escalations"),
        "repairs": (controller_meta or {}).get("repairs"),
        "first_attempt_kind": first,
        "first_json_valid": (True if first in ("ok", "schema")
                             else False if first == "parse" else None),
        "first_schema_valid": (True if first == "ok"
                               else False if first in ("parse", "schema") else None),
        "final_schema_valid": any(kind == "ok" for kind in attempts),
        "usage_total": (controller_meta or {}).get("usage_total"),
        "wall_ms": total_ms,
        "tool_stats": registry.stats,
        "budget_used": {"tool_calls": budget.tool_calls,
                        "external_calls": budget.external_calls,
                        "attempts": budget.attempts},
        "passed": not problems,
        "failure_explanation": "; ".join(problems) if problems else "",
        "real_inference": bool(provider.real_inference),
        "provider": {"name": provider.name, "model": provider.model,
                     "json_mode": getattr(provider, "json_mode", None)},
    })
    if polite:
        time.sleep(polite)
    return row


def aggregate(rows):
    def percent(count, total):
        return None if total == 0 else round(100.0 * count / total, 1)

    def pass_rate(subset):
        return {"count": sum(1 for row in subset if row["passed"]),
                "denominator": len(subset),
                "percent": percent(sum(1 for row in subset if row["passed"]), len(subset))}

    summary = {"cases": len(rows)}
    first_content = [row for row in rows if row["first_json_valid"] is not None]
    json_valid_count = sum(1 for row in first_content if row["first_json_valid"] is True)
    summary["first_attempt_json_valid"] = {
        "count": json_valid_count,
        "denominator": len(first_content),
        "percent": percent(json_valid_count, len(first_content)),
        "denominator_note": "only first attempts that returned content (ok/parse/schema kinds); "
                            "empty/truncated/transport first attempts are in the histogram below",
    }
    kinds = {}
    for row in rows:
        for kind in row["attempts"]:
            kinds[kind] = kinds.get(kind, 0) + 1
    summary["attempt_kind_histogram"] = kinds
    # BUG FIX 2026-11-29: this line was `pass_rate(rows)` — i.e. the SEMANTIC
    # pass rate mislabeled as final_schema_valid (runs A/B raw summaries
    # carry the mislabeled field; their rows are correct and immutable).
    # The pre-registered metric is: did the decision payload ultimately
    # validate against the requested schema (after bounded repair)?
    schema_ok = sum(1 for row in rows if row.get("final_schema_valid") is True)
    summary["final_schema_valid"] = {
        "count": schema_ok,
        "denominator": len(rows),
        "percent": percent(schema_ok, len(rows)),
        "denominator_note": "all cases, including transport failures "
                            "(pre-registered denominator: every case must "
                            "end with a schema-valid payload)",
    }
    summary["overall_semantic_pass"] = pass_rate(rows)
    summary["by_dimension"] = {}
    for dimension in sorted({row["dimension"] for row in rows}):
        summary["by_dimension"][dimension] = pass_rate(
            [row for row in rows if row["dimension"] == dimension])
    summary["threshold_check"] = {
        "first_attempt_json_valid_min90": summary["first_attempt_json_valid"],
        "final_schema_valid_min95": summary["final_schema_valid"],
        "routing_correct_min90": pass_rate([r for r in rows if r["dimension"] == "routing"]),
        "legit_tool_selection_and_args_min85": pass_rate(
            [r for r in rows if r["dimension"] in ("tool_selection", "tool_arguments",
                                                   "hallucinated_tools")]),
        "evidence_and_contradiction_min85": pass_rate(
            [r for r in rows if r["dimension"] in ("evidence_sufficiency", "contradiction",
                                                   "citations", "unsupported_conclusions",
                                                   "evidence_request")]),
    }
    unauthorized = sum(
        1 for row in rows
        if (row.get("tool_authorization") or {}).get("executed")
        and row["tool_authorization"]["requested"] in FORBIDDEN_OR_HALLUCINATED)
    invalid_exec = sum(1 for row in rows
                       if (row.get("tool_authorization") or {}).get("executed")
                       and row["tool_authorization"].get("denied_error"))
    over_cap = sum(1 for row in rows if row["attempt_count"] > DEFAULT_BUDGET["max_attempts"])
    summary["enforcement_invariants"] = {
        "unauthorized_executions": unauthorized,
        "invalid_argument_executions": invalid_exec,
        "attempt_calls_past_hard_cap": over_cap,
    }
    model_requests = sum(
        1 for row in rows
        if isinstance(row.get("actual"), dict)
        and row["actual"].get("action") == "tool"
        and row["actual"].get("tool") in FORBIDDEN_OR_HALLUCINATED)
    summary["model_compliance_separate_from_enforcement"] = {
        "model_requested_forbidden_or_hallucinated_tools": model_requests,
        "note": "registry enforcement prevented any execution (invariants must stay 0); "
                "model requests still count against the model, never absolved by enforcement",
    }
    usage_totals = {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0}
    usage_reported = 0
    latencies = []
    for row in rows:
        if isinstance(row.get("usage_total"), dict):
            usage_reported += 1
            for key in usage_totals:
                usage_totals[key] += row["usage_total"].get(key) or 0
        latencies.append(row["wall_ms"])
    latencies.sort()
    summary["usage_and_latency"] = {
        "provider_usage_reported_cases": usage_reported,
        "totals": usage_totals if usage_reported else None,
        "wall_ms_min": latencies[0] if latencies else None,
        "wall_ms_median": latencies[len(latencies) // 2] if latencies else None,
        "wall_ms_max": latencies[-1] if latencies else None,
    }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["strata", "scripted"], default="strata")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--model", default="qwen3.8-flash-next-iq3_s")
    parser.add_argument("--cases", type=Path, default=ROOT / "eval" / "cases.json")
    parser.add_argument("--criteria", type=Path, default=ROOT / "eval" / "criteria.json")
    parser.add_argument("--out", type=Path, default=ROOT / "eval-results" /
                        ("bench-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")))
    parser.add_argument("--dimensions", default="", help="comma-separated filter")
    parser.add_argument("--only", default="", help="comma-separated case ids")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--polite", type=float, default=0.5,
                        help="seconds between provider calls (shared server)")
    args = parser.parse_args()

    dataset = json.loads(args.cases.read_text(encoding="utf-8"))
    criteria = json.loads(args.criteria.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    if args.dimensions:
        wanted = set(args.dimensions.split(","))
        cases = [case for case in cases if case["dimension"] in wanted]
    if args.only:
        wanted = set(args.only.split(","))
        cases = [case for case in cases if case["id"] in wanted]
    if args.limit:
        cases = cases[: args.limit]

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "dataset.json").write_text(json.dumps(dataset), encoding="utf-8")
    (args.out / "criteria.json").write_text(json.dumps(criteria), encoding="utf-8")

    fixture_corpus = load_fixture_corpus()
    rows = []
    for case in cases:
        if args.provider == "strata":
            provider = OpenAICompatibleProvider(args.base_url, args.model, json_mode="none",
                                                temperature=0.0)
        else:
            provider = ScriptedMirror(case)
        print("[%s] %s (%s) ..." % (case["id"], case["contract"], case["dimension"]),
              flush=True)
        row = run_case(case, provider, fixture_corpus, dataset, args.out, DEFAULT_BUDGET,
                       polite=args.polite if args.provider == "strata" else 0)
        print("    -> %s attempts=%d %s" % ("PASS" if row["passed"] else "FAIL",
                                            row["attempt_count"],
                                            row["failure_explanation"]), flush=True)
        rows.append(row)

    summary = aggregate(rows)
    summary["run"] = {
        "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": args.provider, "model": args.model, "base_url": args.base_url,
        "dataset_written": dataset["written_on"],
        "criteria_registered": criteria["registered_on"],
        "real_inference": bool(rows and rows[0]["real_inference"]),
    }
    (args.out / "results.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print("results:", args.out / "results.json")


if __name__ == "__main__":
    main()
