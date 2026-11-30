# PA3 P3 retrieval quality — measured 2026-11-30T02:29:14+00:00

Dataset `eval/retrieval/corpus.json` (12 recordings, 71 passages) · 26 queries · criteria committed before measuring (`eval/retrieval/criteria.json`).
Ranks: per_source_tfidf, tfidf, bm25. No model, no network, no downloads; retrieval only — model output is not part of these numbers.

## Gate results (from the committed criteria)

- **C1** the corpus-wide index is not worse than the shipped baseline on the answerable subset — rule `tfidf >= per_source_tfidf` on nDCG@5/answerable → **PASS** (left=0.8944 right=0.8924)
- **C2** the corpus-wide index is meaningfully better where the baseline structurally cannot compete — rule `tfidf >= 1.10 * per_source_tfidf` on nDCG@5/cross_recording → **FAIL** (left=0.749 right=0.7183)
- **C3** absolute retrieval quality is good enough that generation-side failures can be attributed to generation — rule `tfidf >= 0.60` on nDCG@5/answerable → **PASS** (left=0.8944 right=0.6)
- **C4** scope filters are enforced, not advisory — rule `== 1.00` on scope_check/scope_queries → **PASS** (left=1.0 right=1.0)
- **C5** evidence identity is stable enough to cite across queries and ranks — rule `== 1.00` on id_stability/all → **PASS** (left=1.0 right=1.0)

## Aggregate metrics

| subset | rank | P@1 | P@3 | P@5 | R@3 | R@5 | nDCG@3 | nDCG@5 | hit@5 | MRR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all | per_source_tfidf | 0.875 | 0.4028 | 0.275 | 0.756 | 0.8254 | 0.7846 | 0.8181 | 0.8077 | 0.8077 |
| all | tfidf | 0.875 | 0.4306 | 0.2667 | 0.7976 | 0.8115 | 0.8169 | 0.8199 | 0.8077 | 0.8077 |
| all | bm25 | 0.875 | 0.4306 | 0.2667 | 0.7976 | 0.8115 | 0.8135 | 0.8165 | 0.8077 | 0.8077 |
| answerable | per_source_tfidf | 0.9545 | 0.4394 | 0.3 | 0.8247 | 0.9004 | 0.856 | 0.8924 | 0.9545 | 0.9545 |
| answerable | tfidf | 0.9545 | 0.4697 | 0.2909 | 0.8701 | 0.8853 | 0.8911 | 0.8944 | 0.9545 | 0.9545 |
| answerable | bm25 | 0.9545 | 0.4697 | 0.2909 | 0.8701 | 0.8853 | 0.8875 | 0.8908 | 0.9545 | 0.9545 |
| answerable_all_labels | per_source_tfidf | 0.875 | 0.4028 | 0.275 | 0.756 | 0.8254 | 0.7846 | 0.8181 | 0.875 | 0.875 |
| answerable_all_labels | tfidf | 0.875 | 0.4306 | 0.2667 | 0.7976 | 0.8115 | 0.8169 | 0.8199 | 0.875 | 0.875 |
| answerable_all_labels | bm25 | 0.875 | 0.4306 | 0.2667 | 0.7976 | 0.8115 | 0.8135 | 0.8165 | 0.875 | 0.875 |
| cross_recording | per_source_tfidf | 0.875 | 0.4583 | 0.35 | 0.5595 | 0.7262 | 0.6433 | 0.7183 | 0.875 | 0.875 |
| cross_recording | tfidf | 0.875 | 0.5417 | 0.35 | 0.6845 | 0.7262 | 0.74 | 0.749 | 0.875 | 0.875 |
| cross_recording | bm25 | 0.875 | 0.5417 | 0.35 | 0.6845 | 0.7262 | 0.7299 | 0.7389 | 0.875 | 0.875 |
| lexical_unanswerable | per_source_tfidf | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| lexical_unanswerable | tfidf | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| lexical_unanswerable | bm25 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| no_answer_control | per_source_tfidf | None | None | None | None | None | None | None | 0.0 | 0.0 |
| no_answer_control | tfidf | None | None | None | None | None | None | None | 0.0 | 0.0 |
| no_answer_control | bm25 | None | None | None | None | None | None | None | 0.0 | 0.0 |
| scope_queries | per_source_tfidf | 1.0 | 0.3333 | 0.2 | 1.0 | 1.0 | 1.0 | 1.0 | 0.5 | 0.5 |
| scope_queries | tfidf | 1.0 | 0.3333 | 0.2 | 1.0 | 1.0 | 1.0 | 1.0 | 0.5 | 0.5 |
| scope_queries | bm25 | 1.0 | 0.3333 | 0.2 | 1.0 | 1.0 | 1.0 | 1.0 | 0.5 | 0.5 |

## Scope enforcement (filter, not hint)

- `per_source_tfidf`: 1.0
- `tfidf`: 1.0
- `bm25`: 1.0

## Ranker agreement (insight only, no gate)

- `per_source_tfidf_vs_tfidf`: mean top-5 overlap 0.9583
- `bm25_vs_per_source_tfidf`: mean top-5 overlap 0.9583
- `bm25_vs_tfidf`: mean top-5 overlap 1.0

## Evidence identity stability across ranks

`evidence_id(source_id,start,end)` identical for the same passage across all three rankers: **1.0**

## Per-query detail (nDCG@5)

| query | kind | relevant | per_source_tfidf | tfidf | bm25 | first hit (tfidf) |
| --- | --- | --- | --- | --- | --- | --- |
| RQ-01 | cross-recording fact | 3 | 0.9674679834891693 | 0.9674679834891693 | 0.9674679834891693 | 1 |
| RQ-02 | cross-recording fact | 2 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-03 | cross-recording fact | 2 | 0.9197207891481876 | 0.9197207891481876 | 0.9197207891481876 | 1 |
| RQ-04 | conflicting-evidence pair (S5 family) | 2 | 0.8772153153380493 | 1.0 | 1.0 | 1 |
| RQ-05 | conflicting-evidence pair (S5 family) | 2 | 0.8772153153380493 | 1.0 | 0.9197207891481876 | 1 |
| RQ-06 | cross-recording aggregation | 4 | 0.0 | 0.0 | 0.0 | None |
| RQ-07 | cross-recording aggregation | 7 | 0.3391602052736161 | 0.3391602052736161 | 0.3391602052736161 | 1 |
| RQ-08 | single fact + honest-negative | 2 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-09 | topic explanation | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-10 | topic explanation | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-11 | topic explanation | 2 | 0.9197207891481876 | 0.9197207891481876 | 0.9197207891481876 | 1 |
| RQ-12 | single fact | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-13 | single fact | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-14 | single fact | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-15 | single fact | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-16 | topic explanation | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-17 | paraphrase, zero lexical overlap | 1 | 0.0 | 0.0 | 0.0 | None |
| RQ-18 | paraphrase, zero lexical overlap | 1 | 0.0 | 0.0 | 0.0 | None |
| RQ-19 | paraphrase, partial overlap | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-20 | date scope | 0 | None | None | None | None |
| RQ-21 | recording scope | 1 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-22 | no-answer control | 0 | None | None | None | None |
| RQ-23 | single fact + honest-negative | 2 | 1.0 | 1.0 | 1.0 | 1 |
| RQ-24 | policy / local-only | 3 | 0.9674679834891693 | 0.7653606369886217 | 0.7653606369886217 | 1 |
| RQ-25 | cross-recording fact | 3 | 0.7653606369886217 | 0.7653606369886217 | 0.7653606369886217 | 1 |
| RQ-26 | single fact | 1 | 1.0 | 1.0 | 1.0 | 1 |

## Limitations of this measurement

- synthetic corpus: no ASR noise, no disfluencies, no code-switching, no proper-noun storms — real transcripts will be harder than these numbers
- labels are single-grader and judgment calls are recorded in each query's note field rather than hidden
- one day's worth of volume (12 recordings, 73 passages): IDF behavior at hundreds of recordings is not measured here
- query set is invented from the question shapes PA3 asks for; it is not a user study
