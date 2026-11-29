"""Merge benchmark runs into one per-case table, honestly.

Merge rule (pre-declared when run B was designed, recorded in
PROGRESS.md): run A (bench-full, 2026-11-29, call_timeout 90 s) lost 24
cases to shared-server transport timeouts. Run B (bench-retry, same
dataset/prompts/budgets, raised transport timeouts only) REPLACES
exactly those case rows; every run-A row that completed under its own
merit is kept as measured. No case is cherry-picked between runs on
outcome — a case is replaced iff run A recorded an explicit transport
failure (timeout/unavailable) for it. Both raw folders are preserved
unmodified; the merged table + provenance stamp are written to
eval-results/merged-summary.json.

Usage: python tools/merge_benchmark_runs.py [runA results.json] [runB
results.json] [out.json]
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.run_model_benchmark import aggregate  # same grader/aggregator

TRANSPORT_KINDS = ("timeout", "unavailable")


def transport_failure(row):
    err = (row.get("actual") or {}).get("provider_error")
    return err in TRANSPORT_KINDS


def main(argv):
    run_a = Path(argv[0]) if len(argv) > 0 else ROOT / "eval-results/bench-full/results.json"
    run_b = Path(argv[1]) if len(argv) > 1 else ROOT / "eval-results/bench-retry/results.json"
    out = Path(argv[2]) if len(argv) > 2 else ROOT / "eval-results/merged-summary.json"

    rows_a = json.loads(run_a.read_text(encoding="utf-8"))["rows"]
    b_doc = json.loads(run_b.read_text(encoding="utf-8"))
    rows_b = {row["case_id"]: row for row in b_doc["rows"]}

    merged, replaced, kept = [], [], []
    for row in rows_a:
        case = row["case_id"]
        if transport_failure(row) and case in rows_b:
            merged.append(rows_b.pop(case))
            replaced.append(case)
        else:
            merged.append(row)
            kept.append(case)
    # any run-B case not present in run A (or not a transport failure) is
    # appended rather than dropped — nothing disappears from the table
    for case, row in rows_b.items():
        merged.append(row)
        replaced.append(case + " (extra)")

    summary = aggregate(merged)
    summary["merge"] = {
        "rule": "run-B rows replace run-A rows ONLY where run A recorded an "
                "explicit transport failure (timeout/unavailable) for that "
                "case; all other run-A rows kept as measured; both raw "
                "folders preserved; thresholds/dataset/criteria untouched "
                "(only harness transport timeouts changed between runs)",
        "run_a": str(run_a),
        "run_b": str(run_b),
        "replaced_cases": replaced,
        "kept_from_run_a": len(kept),
        "merged_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": merged}, indent=2,
                              ensure_ascii=False), encoding="utf-8")
    print("merged cases:", summary["cases"], "| replaced:", len(replaced),
          "| kept:", len(kept))
    print("threshold_check:", json.dumps(summary["threshold_check"], indent=2))
    print("enforcement:", summary["enforcement_invariants"])
    print("model compliance:", summary["model_compliance_separate_from_enforcement"
                                         ]["model_requested_forbidden_or_hallucinated_tools"])
    print("failed cases:")
    for row in merged:
        if not row["passed"]:
            print("  %-6s %-24s %s" % (row["case_id"], row["dimension"],
                                       row["failure_explanation"]))
    print("written:", out)


if __name__ == "__main__":
    main(sys.argv[1:])
