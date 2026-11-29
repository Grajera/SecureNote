"""Measure cross-recording retrieval quality (PA3 P3, task 5).

Three rankers, one labeled dataset, pre-registered criteria:

  per_source_tfidf  the shipped pre-P3 behavior (analysis.search_passages per
                    recording) — the honest baseline, not a re-implementation
  tfidf             the P3 default: one corpus-wide TF-IDF index
  bm25              Okapi BM25 over the same passages

Everything measured here is retrieval: which passages come back and in what
order. No model runs, no network, no downloads. A miss with the right
passage retrieved is a generation problem and is reported elsewhere.

Dataset and criteria are committed BEFORE any number exists
(eval/retrieval/{corpus.json,queries.json,criteria.json,CRITERIA.md});
thresholds live in criteria.json so this script cannot quietly invent them.
Results (including gate failures) are preserved in a fresh
`eval-results/retrieval-<utc>/` folder — nothing is overwritten.

Usage:
  .venv/Scripts/python.exe tools/run_retrieval_eval.py
  .venv/Scripts/python.exe tools/run_retrieval_eval.py --out eval-results/retrieval-manual
"""

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from prototype.analysis import sentence_passages, validate_segments   # noqa: E402
from prototype.retrieval import RANKS, evidence_id, retriever          # noqa: E402

DATASET = ROOT / "eval" / "retrieval"
K_VALUES = (1, 3, 5)
MRR_WINDOW = 10


def utc_stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")


def git_revision():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=10).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def load_dataset():
    corpus = json.loads((DATASET / "corpus.json").read_text(encoding="utf-8"))
    queries = json.loads((DATASET / "queries.json").read_text(encoding="utf-8"))
    criteria = json.loads((DATASET / "criteria.json").read_text(encoding="utf-8"))
    return corpus, queries, criteria


def passage_rows(corpus):
    """Same chunking the product uses: validate_segments + sentence_passages."""
    rows = {}
    for recording in corpus["recordings"]:
        segments = validate_segments(recording["segments"], recording["duration"])
        rows[recording["id"]] = {
            "title": recording["title"],
            "recorded_at": recording.get("recorded_at"),
            "passages": [{"id": passage["id"], "start": passage["start"], "end": passage["end"],
                          "text": passage["text"]}
                         for passage in sentence_passages(segments)],
        }
    return rows


def resolve_labels(query, rows):
    """(source_id, anchor) labels -> stable evidence ids. An anchor that
    matches zero or more than one passage makes the DATASET wrong, and this
    says so loudly instead of guessing."""
    relevant, problems = set(), []
    for label in query.get("relevant", []):
        source_id, anchor = label["source_id"], label["anchor"].casefold()
        if source_id not in rows:
            problems.append("%s: unknown source_id %s" % (query["id"], source_id))
            continue
        matches = [passage for passage in rows[source_id]["passages"]
                   if anchor in passage["text"].casefold()]
        if len(matches) != 1:
            problems.append("%s: anchor %r matched %d passages in %s"
                            % (query["id"], label["anchor"], len(matches), source_id))
            continue
        relevant.add(evidence_id(source_id, matches[0]["start"], matches[0]["end"]))
    return relevant, problems


def dcg(hits):
    return sum(1.0 / math.log2(position + 2) for position, hit in enumerate(hits) if hit)


def metrics_for(ranked, relevant, k_values=K_VALUES):
    """ranked = evidence ids in returned order; relevant = set of ids."""
    out = {}
    hits_in_order = [evidence in relevant for evidence in ranked]
    total = len(relevant)
    # Undefined, not zero: with no labels there is nothing precision can be
    # computed against, and reporting 0.0 for scope queries read as "the
    # ranker returned garbage" when the real question was whether the SCOPE
    # filter held. For unlabeled (no-answer) queries the honest number is
    # false_positive_returns below.
    out["false_positive_returns"] = len(ranked) if not relevant else None
    for k in k_values:
        window = hits_in_order[:k]
        out["precision@%d" % k] = (sum(window) / float(k)) if relevant else None
        out["recall@%d" % k] = (sum(window) / float(total)) if total else None
        out["hit@%d" % k] = 1.0 if any(window) else 0.0
        ideal = [True] * min(total, k) + [False] * max(0, k - min(total, k))
        ideal_dcg = dcg(ideal)
        out["nDCG@%d" % k] = (dcg(window) / ideal_dcg) if ideal_dcg > 0 else None
    first = next((position + 1 for position, hit in enumerate(hits_in_order) if hit), 0)
    out["MRR"] = (1.0 / first) if first and first <= MRR_WINDOW else 0.0
    out["returned"] = len(ranked)
    return out


def run_query(index, query):
    return index.search(query["query"],
                        source_id=query.get("source_id"),
                        since=query.get("since"), until=query.get("until"),
                        limit=MRR_WINDOW)


def scope_ok(query, rows, ranked_rows):
    """Scope queries: every returned passage must come from an in-scope
    recording. This is the check that a filter is a filter, not a hint."""
    if not (query.get("since") or query.get("until") or query.get("source_id")):
        return None
    allowed_sources = set(query.get("relevant_source_ids") or [])
    if query.get("source_id"):
        allowed_sources = {query["source_id"]}
    if not ranked_rows:
        return 1.0
    inside = 0
    for row in ranked_rows:
        date = (row.get("recorded_at") or "")[:10]
        if query.get("source_id"):
            ok = row["source_id"] == query["source_id"]
        else:
            lower, upper = query.get("since"), query.get("until")
            ok = bool(date) and (not lower or date >= lower) and (not upper or date <= upper)
            if allowed_sources:
                ok = ok and row["source_id"] in allowed_sources
        inside += 1 if ok else 0
    return inside / float(len(ranked_rows))


def identity_stability(rows_per_rank):
    """Same passage must yield the same evidence id everywhere it appears.
    Passage identity is (source_id, start, end); if any passage ever carries
    two different ids — across ranks, queries or runs — citations would stop
    surviving re-retrieval, so this is reported as 1.0 / 0.0 plus the count."""
    seen = {}
    for rank in RANKS:
        for entry in rows_per_rank[rank]:
            for row in entry["ranked"]:
                key = (row["source_id"], row["start"], row["end"])
                seen.setdefault(key, set()).add(row["evidence_id"])
    stable = all(len(ids) == 1 for ids in seen.values())
    return 1.0 if (stable and seen) else 0.0


def rank_agreement(rows_per_rank):
    """How much the rankers disagree, for insight only (criteria.json makes
    bm25-vs-tfidf measurement-only): mean Jaccard overlap of their top-5 id
    sets per query."""
    out = {}
    for left in RANKS:
        for right in RANKS:
            if left >= right:
                continue
            scores = []
            for entry_left, entry_right in zip(rows_per_rank[left], rows_per_rank[right]):
                set_left = {row["evidence_id"] for row in entry_left["ranked"][:5]}
                set_right = {row["evidence_id"] for row in entry_right["ranked"][:5]}
                union = set_left | set_right
                if union:
                    scores.append(len(set_left & set_right) / float(len(union)))
            out["%s_vs_%s" % (left, right)] = round(statistics.fmean(scores), 4) if scores else None
    return out


def mean(values):
    present = [value for value in values if value is not None]
    return round(statistics.fmean(present), 4) if present else None


def subset_of(query, name):
    kind = query.get("kind", "")
    if name == "all":
        return True
    if name == "answerable":
        return bool(query.get("relevant")) and not query.get("lexical_unanswerable")
    if name == "answerable_all_labels":
        return bool(query.get("relevant"))
    if name == "cross_recording":
        return any(word in kind for word in ("cross-recording", "conflicting-evidence pair"))
    if name == "lexical_unanswerable":
        return bool(query.get("lexical_unanswerable"))
    if name == "no_answer_control":
        return not query.get("relevant")
    if name == "scope_queries":
        return bool(query.get("since") or query.get("until") or query.get("source_id"))
    return False


RULE = re.compile(r"^\s*(?:(?P<left>\w+)\s+)?(?P<op>>=|==)\s*"
                  r"(?:(?P<factor>\d+(?:\.\d+)?)\s*\*\s*)?(?P<right>[\w.]+)\s*$")


def evaluate_gates(criteria, summary):
    """Thresholds are read from the committed criteria.json, never from this
    script, so changing a number means changing the pre-registration (and
    saying so in PROGRESS.md)."""
    results = []
    for gate in criteria.get("gates", []):
        raw = gate["rule"]
        match = RULE.match(raw)
        if not match:
            results.append({"id": gate["id"], "rule": raw, "result": "UNPARSED-RULE",
                            "passed": False})
            continue
        left_rank = match.group("left")
        right = match.group("right")
        factor = float(match.group("factor") or 1.0)
        subset = gate["subset"]
        metric = gate["metric"]

        def value(rank_name):
            if metric == "scope_check":
                return summary["scope"].get(rank_name)
            if metric == "id_stability":
                return summary["id_stability"]
            return summary["metrics"].get(rank_name, {}).get(subset, {}).get(metric)

        left_value = value(left_rank or "tfidf")
        right_value = float(right) if re.fullmatch(r"[\d.]+", right) else value(right)
        compared = None if left_value is None or right_value is None else (
            left_value >= factor * right_value if match.group("op") == ">="
            else left_value == right_value)
        results.append({"id": gate["id"], "claim": gate["claim"], "rule": raw,
                        "subset": subset, "metric": metric, "rank": left_rank or "tfidf",
                        "left": left_value, "right": right_value, "factor": factor,
                        "result": "PASS" if compared else ("FAIL" if compared is not None
                                                           else "NO-DATA"),
                        "passed": bool(compared)})
    return results


def markdown(criteria, summary, gates, rows_per_rank, config):
    lines = ["# PA3 P3 retrieval quality — measured %s" % config["run_utc"],
             "",
             "Dataset `%s` (%d recordings, %d passages) · %d queries · criteria committed "
             "before measuring (`%s`)." % (config["corpus"], config["recordings"],
                                           config["passages"], config["queries"],
                                           config["criteria"]),
             "Ranks: %s. No model, no network, no downloads; retrieval only — model output "
             "is not part of these numbers." % ", ".join(RANKS),
             "",
             "## Gate results (from the committed criteria)", ""]
    for gate in gates:
        lines.append("- **%s** %s — rule `%s` on %s/%s → **%s** (left=%s right=%s)"
                     % (gate["id"], gate.get("claim", ""), gate["rule"], gate.get("metric"),
                        gate.get("subset"), gate["result"], gate.get("left"), gate.get("right")))
    lines += ["", "## Aggregate metrics", "",
              "| subset | rank | " + " | ".join("P@%d" % k for k in K_VALUES)
              + " | R@3 | R@5 | nDCG@3 | nDCG@5 | hit@5 | MRR |",
              "| --- | --- | " + " | ".join("---" for _ in K_VALUES) + " | --- | --- | --- | --- | --- | --- |"]
    for subset in summary["subsets_reported"]:
        for rank in RANKS:
            values = summary["metrics"][rank].get(subset, {})
            if not values:
                continue
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                subset, rank,
                " | ".join(str(values.get("precision@%d" % k)) for k in K_VALUES),
                values.get("recall@3"), values.get("recall@5"),
                values.get("nDCG@3"), values.get("nDCG@5"),
                values.get("hit@5"), values.get("MRR")))
    lines += ["", "## Scope enforcement (filter, not hint)", ""]
    for rank, value in summary["scope"].items():
        lines.append("- `%s`: %s" % (rank, value))
    lines += ["", "## Ranker agreement (insight only, no gate)", ""]
    for pair, value in summary["top5_agreement"].items():
        lines.append("- `%s`: mean top-5 overlap %s" % (pair, value))
    lines += ["", "## Evidence identity stability across ranks", "",
              "`evidence_id(source_id,start,end)` identical for the same passage across "
              "all three rankers: **%s**" % summary["id_stability"],
              "", "## Per-query detail (nDCG@5)", "",
              "| query | kind | relevant | " + " | ".join(RANKS) + " | first hit (tfidf) |",
              "| --- | --- | --- | " + " | ".join("---" for _ in RANKS) + " | --- |"]
    by_query = {}
    for rank in RANKS:
        for row in rows_per_rank[rank]:
            by_query.setdefault(row["query_id"], {})[rank] = row
    for query_id, per_rank in by_query.items():
        first = per_rank["tfidf"]
        lines.append("| %s | %s | %d | %s | %s |" % (
            query_id, first["kind"], first["relevant_count"],
            " | ".join(str(per_rank[rank]["metrics"].get("nDCG@5")) for rank in RANKS),
            first["first_relevant_rank"]))
    lines += ["", "## Limitations of this measurement", ""]
    for limitation in criteria.get("known_limitations", []):
        lines.append("- %s" % limitation)
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=None, help="output folder (default: new timestamped one)")
    args = parser.parse_args()

    corpus, queries, criteria = load_dataset()
    rows = passage_rows(corpus)
    labels, problems = {}, []
    for query in queries["queries"]:
        relevant, issues = resolve_labels(query, rows)
        labels[query["id"]] = relevant
        problems += issues
    if problems:
        print("DATASET LABEL ERRORS (fix the dataset, do not tune the ranker):")
        for problem in problems:
            print("  " + problem)
        return 2

    out_dir = Path(args.out) if args.out else (ROOT / "eval-results" / ("retrieval-" + utc_stamp()))
    out_dir.mkdir(parents=True, exist_ok=True)

    passage_count = sum(len(record["passages"]) for record in rows.values())
    config = {
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "code_revision": git_revision(),
        "corpus": "eval/retrieval/corpus.json", "queries": "eval/retrieval/queries.json",
        "criteria": "eval/retrieval/criteria.json",
        "recordings": len(rows), "passages": passage_count, "queries": len(queries["queries"]),
        "k_values": list(K_VALUES), "mrr_window": MRR_WINDOW,
        "chunking": "prototype.analysis.sentence_passages over validated segments "
                    "(unchanged product chunking; segment spans ~10 s, sentence-level "
                    "passages, no overlap by design)",
        "ranks": {rank: ("analysis.search_passages per source, merged (shipped pre-P3 "
                         "behavior)" if rank == "per_source_tfidf"
                         else "corpus-wide TF-IDF cosine" if rank == "tfidf"
                         else "Okapi BM25 k1=1.5 b=0.75") for rank in RANKS},
        "model_used": None, "network_used": False, "downloads": 0,
        "note": "retrieval-only measurement; no inference anywhere in this script",
    }

    indices = {rank: retriever({key: dict(value) for key, value in rows.items()}, rank=rank)
               for rank in RANKS}
    subsets = ["all", "answerable", "answerable_all_labels", "cross_recording",
               "lexical_unanswerable", "no_answer_control", "scope_queries"]

    rows_per_rank, id_sets, scope_values = {}, {}, {}
    for rank in RANKS:
        per_query = []
        for query in queries["queries"]:
            hits = run_query(indices[rank], query)
            ranked = [hit["evidence_id"] for hit in hits]
            relevant = labels[query["id"]]
            per_query.append({
                "query_id": query["id"], "query": query["query"], "kind": query.get("kind"),
                "scope": {key: query[key] for key in ("source_id", "since", "until")
                          if key in query},
                "relevant_count": len(relevant),
                "relevant_ids": sorted(relevant),
                "relevant_source_ids": query.get("relevant_source_ids", []),
                "ranked": [{"evidence_id": hit["evidence_id"], "source_id": hit["source_id"],
                            "start": hit["start"], "end": hit["end"], "score": hit["score"],
                            "recorded_at": hit.get("recorded_at")}
                           for hit in hits],
                "metrics": metrics_for(ranked, relevant),
                "first_relevant_rank": next((position + 1 for position, evidence in
                                             enumerate(ranked) if evidence in relevant), None),
                "scope_ok": scope_ok(query, rows, hits),
            })
        rows_per_rank[rank] = per_query
        id_sets[rank] = {row["evidence_id"] for entry in per_query for row in entry["ranked"]}
        scoped = [entry["scope_ok"] for entry in per_query if entry["scope_ok"] is not None]
        scope_values[rank] = round(statistics.fmean(scoped), 4) if scoped else None

    summary = {
        "config": config,
        "subsets_reported": subsets,
        "metrics": {
            rank: {
                subset: {
                    metric: mean([entry["metrics"][metric] for entry in rows_per_rank[rank]
                                  if subset_of(next(q for q in queries["queries"]
                                                    if q["id"] == entry["query_id"]), subset)])
                    for metric in ("precision@1", "precision@3", "precision@5",
                                   "recall@3", "recall@5", "hit@1", "hit@3", "hit@5",
                                   "nDCG@1", "nDCG@3", "nDCG@5", "MRR",
                                   "false_positive_returns")
                }
                for subset in subsets
            } for rank in RANKS
        },
        "scope": scope_values,
        "id_stability": identity_stability(rows_per_rank),
        "id_sets_sizes": {rank: len(values) for rank, values in id_sets.items()},
        "top5_agreement": rank_agreement(rows_per_rank),
    }
    gates = evaluate_gates(criteria, summary)
    summary["gates"] = gates
    summary["gates_passed"] = sum(1 for gate in gates if gate["passed"])
    summary["gates_total"] = len(gates)

    (out_dir / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (out_dir / "per-query.json").write_text(json.dumps(
        {rank: rows_per_rank[rank] for rank in RANKS}, indent=2), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out_dir / "RETRIEVAL_REPORT.md").write_text(
        markdown(criteria, summary, gates, rows_per_rank, config), encoding="utf-8")

    # ASCII only: the Windows console codepage (cp1252) cannot encode a
    # non-breaking arrow and raises UnicodeEncodeError on print.
    print("retrieval eval -> %s" % out_dir)
    for gate in gates:
        print("  %-4s %-22s %-14s %s" % (gate["id"], gate.get("metric"), gate.get("subset"),
                                         gate["result"]))
    for rank in RANKS:
        values = summary["metrics"][rank]["answerable"]
        print("  %-17s nDCG@5(answerable)=%s P@5=%s R@5=%s MRR=%s"
              % (rank, values.get("nDCG@5"), values.get("precision@5"),
                 values.get("recall@5"), values.get("MRR")))
    print("gates: %d/%d passed" % (summary["gates_passed"], summary["gates_total"]))
    return 0 if summary["gates_passed"] == summary["gates_total"] else 1


if __name__ == "__main__":
    sys.exit(main())
