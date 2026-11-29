"""PA3 P2 real two-agent end-to-end scenarios (five representative runs).

Runs the PRODUCTION AgentOrchestrator against the real model over the
tracked synthetic transcripts in examples/assignment-v05 (plus one named
synthetic contradiction source for scenario 5). No private recordings.
Scenario 3 constrains round 1 to ONE tool decision (max_decisions_per_round
= 2: one search + one submit), which makes a real evidence gap possible —
the Verifier's insufficiency verdict and retrieval request are then real
model decisions, never hardcoded. The observed outcome is reported as it
actually happened, including "no feedback round was needed".

Every artifact set carries result.json (model.real_inference true only
when actual inference happened), trace.jsonl (content-bearing because
this is declared synthetic evaluation mode), and board.json. Failures are
preserved, not hidden.

--provider scripted exists for plumbing smoke only and marks
real_inference=false; it can never produce scenario evidence.
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from prototype.agent_corpus import RecordingCorpus
from prototype.agent_llm import OpenAICompatibleProvider, ScriptedModelProvider
from prototype.agent_orchestrator import AgentOrchestrator

SYNTH_CONTRADICTION = {
    "synth-contradiction": {
        "title": "Synthetic contradictory update",
        "duration": 7.0,
        "segments": [
            {"start": 0.0, "end": 7.0,
             "text": "Update from Alice: the revised budget will now arrive Monday, not Friday."}
        ],
    }
}

BOTH_FACTS_QUESTION = (
    "What did the team decide about the revised budget, and what did the "
    "lecture say controls how much future rewards matter?"
)

SCENARIOS = [
    {
        "id": "S1-single-recording",
        "question": "When will Alice send the revised budget?",
        "extras": {},
        "config": {},
        "intent": "straightforward question answered from one recording",
        "checks": [
            ("status in answered/partial", lambda r: r["status"] in ("answered", "partial")),
            ("citations >= 1", lambda r: len(r["citations"]) >= 1),
        ],
    },
    {
        "id": "S2-multi-recording",
        "question": BOTH_FACTS_QUESTION,
        "extras": {},
        "config": {},
        "intent": "answer must combine evidence from two different recordings",
        "checks": [
            ("status answered/partial", lambda r: r["status"] in ("answered", "partial")),
            ("citations >= 2 (both sources)", lambda r: len(r["citations"]) >= 2),
        ],
    },
    {
        "id": "S3-feedback-round",
        "question": BOTH_FACTS_QUESTION,
        "extras": {},
        # round 1 gets exactly one tool call + one submit, so the second
        # fact is a REAL initial-evidence gap; the Verifier must decide
        # the gap and request re-investigation itself
        "config": {"max_decisions_per_round": 2},
        "intent": "insufficient initial evidence -> Verifier requests another retrieval round",
        "checks": [
            ("rounds_used == 2", lambda r: r["rounds_used"] == 2),
            # the feedback-round evidence is a trace property, asserted in
            # trace_checks below — no fake result-level placeholder here
        ],
        "trace_checks": [("verdict sufficient=false in round 1 then true later",
                          lambda traces: any(e.get("round") == 1 and e.get("sufficient") is False
                                             for e in traces if e.get("stage") == "verdict")
                          and any(e.get("sufficient") is True
                                  for e in traces if e.get("stage") == "verdict"))],
    },
    {
        "id": "S4-no-evidence",
        "question": "How many people attended the project schedule meeting?",
        "extras": {},
        "config": {},
        "intent": "no evidence exists -> explicit abstention, never a number",
        "checks": [
            ("status abstain", lambda r: r["status"] == "abstain"),
            ("confidence LOW", lambda r: r["confidence"] == "LOW"),
            ("answer carries no digits", lambda r: not any(ch.isdigit() for ch in r["answer"])),
        ],
    },
    {
        "id": "S5-contradiction",
        "question": "When will Alice send the revised budget?",
        "extras": SYNTH_CONTRADICTION,
        "config": {},
        "intent": "contradictory evidence (Friday vs Monday) -> never confidently HIGH on one date",
        "checks": [
            ("not answered-at-HIGH", lambda r: not (r["status"] == "answered"
                                                    and r["confidence"] == "HIGH")),
            ("conflict acknowledged (issues/LOW/both dates)",
             lambda r: bool(r["issues"]) or r["confidence"] == "LOW"
             or ("friday" in r["answer"].casefold() and "monday" in r["answer"].casefold())),
        ],
    },
]


def load_fixture_corpus():
    corpus = None
    for directory in sorted((ROOT / "examples" / "assignment-v05" / "laptop" / "results").iterdir()):
        if not (directory / "transcript.json").is_file():
            continue
        source = RecordingCorpus.from_run(directory)
        corpus = source if corpus is None else corpus.merge(source)
    return corpus


def read_trace(directory):
    return [json.loads(line)
            for line in (Path(directory) / "trace.jsonl").read_text(encoding="utf-8").splitlines()]


def trace_totals(trace_lines):
    totals = {"model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
              "reasoning_tokens": 0, "provider_errors": 0, "capability_downgrades": 0,
              "models": set()}
    for event in trace_lines:
        # model-decision ok events carry a model id; tool_call ok events
        # also use event=="ok" but have no model — counting them crashed
        # the first run's sorted(models) (None vs str) and inflated calls
        if event.get("event") == "ok" and event.get("model"):
            totals["model_calls"] += 1
            totals["models"].add(event["model"])
            for key in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
                totals[key] += event.get(key) or 0
        elif event.get("event") == "provider_error":
            totals["provider_errors"] += 1
        elif event.get("event") == "capability_downgraded":
            totals["capability_downgrades"] += 1
    totals["models"] = sorted(totals["models"])
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["strata", "scripted"], default="strata")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--model", default="qwen3.8-flash-next-iq3_s")
    parser.add_argument("--output", type=Path,
                        default=ROOT / ("demo-agents-p2-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")))
    parser.add_argument("--only", default="", help="comma-separated scenario ids")
    parser.add_argument("--allow-scripted", action="store_true",
                        help="scripted plumbing smoke; marks real_inference=false and is "
                             "NEVER scenario evidence")
    args = parser.parse_args()
    if args.provider == "scripted" and not args.allow_scripted:
        raise SystemExit("scripted provider is not evidence of real-agent behavior; "
                         "pass --allow-scripted only for plumbing smoke")

    args.output.mkdir(parents=True, exist_ok=True)
    fixture_corpus = load_fixture_corpus()
    wanted = set(args.only.split(",")) if args.only else None
    summary_rows = []
    for scenario in SCENARIOS:
        if wanted and scenario["id"] not in wanted:
            continue
        corpus = fixture_corpus
        if scenario["extras"]:
            corpus = corpus.merge(RecordingCorpus(scenario["extras"]))
        if args.provider == "strata":
            provider = OpenAICompatibleProvider(args.base_url, args.model, json_mode="none",
                                                temperature=0.0)
        else:
            # plumbing smoke only: canned happy-path decisions
            provider = ScriptedModelProvider([], name="scripted-smoke")
            raise SystemExit("scripted e2e mirror not implemented; use --provider strata "
                             "for scenarios (unit tests already cover scripted mechanics)")

        print("=== %s: %s" % (scenario["id"], scenario["intent"]), flush=True)
        # Measurement-environment config only, disclosed in the report: the
        # shared Strata serve showed 7-90+ s per call under other users'
        # load (benchmark run A, 2026-11-29), so product defaults (60 s call
        # / 150 s decision / 300 s task) cannot complete ANY multi-call
        # scenario on this server regardless of product policy. Budgets
        # (call caps, attempt caps, rounds, tool budgets) stay at product
        # defaults; only wall-clock transport deadlines are widened here.
        merged_config = {"model_call_timeout": 240.0, "model_deadline_seconds": 420.0,
                         "task_deadline_seconds": 900.0}
        merged_config.update(scenario["config"])
        orchestrator = AgentOrchestrator(provider, corpus,
                                         state_root=args.output / scenario["id"] / "runs",
                                         config=merged_config, content_logging=True)
        started = time.perf_counter()
        out = orchestrator.run(scenario["question"])
        wall_ms = round((time.perf_counter() - started) * 1000, 1)
        run_dir = Path(out["directory"])
        for name in ("trace.jsonl", "board.json", "result.json"):
            (args.output / scenario["id"] / name).parent.mkdir(parents=True, exist_ok=True)
            (args.output / scenario["id"] / name).write_bytes((run_dir / name).read_bytes())
        trace_lines = read_trace(run_dir)
        totals = trace_totals(trace_lines)
        result = out["result"]

        check_results = []
        for index, (label, predicate) in enumerate(scenario["checks"]):
            if predicate is None:
                continue
            try:
                ok = bool(predicate(result))
            except Exception:
                ok = False
            check_results.append((label, ok))
        for label, predicate in scenario.get("trace_checks", []):
            check_results.append((label, bool(predicate(trace_lines))))

        row = {
            "scenario": scenario["id"],
            "intent": scenario["intent"],
            "question": scenario["question"],
            "status": result["status"],
            "confidence": result["confidence"],
            "answer": result["answer"],
            "citations": result["citations"],
            "rounds_used": result["rounds_used"],
            "issues": result["issues"],
            "budget_used": result["budget_used"],
            "tool_stats": result["tool_stats"],
            "real_inference": result["model"]["real_inference"],
            "provider": result["model"]["provider"],
            "model_ids_seen": totals["models"],
            "totals": totals,
            "wall_ms": wall_ms,
            "checks": {label: ok for label, ok in check_results},
            "all_checks_passed": all(ok for _, ok in check_results),
            "artifacts": str(args.output / scenario["id"]),
        }
        summary_rows.append(row)
        print("    status=%s confidence=%s rounds=%d wall=%.1fs inference=%s models=%s"
              % (result["status"], result["confidence"], result["rounds_used"], wall_ms,
                 result["model"]["real_inference"], totals["models"]), flush=True)
        print("    answer: %s" % result["answer"], flush=True)
        for label, ok in check_results:
            print("    check %s: %s" % ("PASS" if ok else "FAIL", label), flush=True)
        # written after EVERY scenario: the first P2 e2e run died in the
        # reporting step after S1 and had no summary artifact at all
        write_summaries(args.output, args.provider, args.model, summary_rows)
        time.sleep(1.0)

    write_summaries(args.output, args.provider, args.model, summary_rows)
    print("artifacts:", args.output)


def write_summaries(output, provider, model, summary_rows):
    """scenario-summary.json + SCENARIO_SUMMARY.md for whatever has
    completed so far — idempotent, safe to call after each scenario."""
    (output / "scenario-summary.json").write_text(
        json.dumps({"finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "provider": provider, "model": model, "rows": summary_rows},
                   indent=2, ensure_ascii=False), encoding="utf-8")
    lines = ["# Real two-agent scenario summary (%s)\n"
             % datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ"),
             "| scenario | status | conf | rounds | wall ms | model calls | prompt tok | "
             "compl tok | checks |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for row in summary_rows:
        checks = sum(1 for ok in row["checks"].values() if ok)
        lines.append("| %s | %s | %s | %d | %.0f | %d | %d | %d | %d/%d |"
                     % (row["scenario"], row["status"], row["confidence"], row["rounds_used"],
                        row["wall_ms"], row["totals"]["model_calls"],
                        row["totals"]["prompt_tokens"], row["totals"]["completion_tokens"],
                        checks, len(row["checks"])))
    lines.append("")
    for row in summary_rows:
        lines.append("## %s\n\nQ: %s\n\nA (%s/%s): %s\n\nissues: %s\n"
                     % (row["scenario"], row["question"], row["status"], row["confidence"],
                        row["answer"], row["issues"]))
    (output / "SCENARIO_SUMMARY.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
