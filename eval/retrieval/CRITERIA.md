# PA3 P3 retrieval: design of the measurement, and of the retrieval itself

Pre-registered **before any rank was measured** (2026-11-29). The machine-readable
gates are in `criteria.json`; this file is the prose that PA3 asks for —
chunking, chunk size and overlap, ranking, embedding strategy, score
interpretation, index updates, scope/filters, and the limits of what is claimed.

## What is being ranked, and how text becomes passages

| property | value | why |
| --- | --- | --- |
| chunker | `prototype.analysis.sentence_passages(validated segments)` | the **product's own** chunking — measuring a ranker, not a second chunker |
| passage size | sentence-level spans, ≤600 chars carried into a hit, ≤1200 chars when materialized as evidence | unchanged from v0.5 RAG; small spans keep timestamps quotable |
| overlap | **none** | sentence boundaries already provide the granularity; `read_window(..., context=True)` adds one neighbouring passage on each side *on request*, which is how an under-scoped hit gets context without duplicating the index |
| tokenization | `analysis.tokens()` (lowercase word tokens, project stop-word list) | reused, not reimplemented |
| weighting | `(1 + log tf) × idf`, cosine for `tfidf`; Okapi BM25 with `k1=1.5`, `b=0.75` | the shipped family, plus one length-normalized alternative for comparison |

## Ranks compared, and why the baseline is honest

- `per_source_tfidf` — **the shipped pre-P3 behavior**: `analysis.search_passages`
  called once per recording, results concatenated and sorted by
  `(-score, source_id, id)`. It is literally that function, not a lookalike,
  so "the baseline" cannot be a strawman. To keep it from being *under*-served,
  it gets a per-source limit of `k` before merging — more of its candidates
  survive than the corpus-wide index gets per recording. That asymmetry favors
  the baseline and is recorded in `criteria.json`.
- `tfidf` — the P3 default: one index, **corpus-wide document frequencies**.
  This is the actual change: per-source IDF made scores from different
  recordings incomparable, which is fatal for questions that span recordings.
- `bm25` — same passages, length-normalized scoring. Reported; **no claim**
  either way (criteria marks it measurement-only).

Scores are never compared across rankers. Only rank order enters precision,
recall, nDCG, hit and MRR.

## Metrics

For k ∈ {1, 3, 5}: `precision@k`, `recall@k`, `hit@k`, `nDCG@k` (binary gains,
`1/log2(rank+1)` discount, IDCG over `min(|relevant|, k)`), plus `MRR` over a
10-wide window. Aggregated over subsets: `answerable`, `cross_recording`
(the question shapes PA3 names), `lexical_unanswerable`, `no_answer_control`,
`scope_queries`.

Two non-metric checks ride along:

- **scope enforcement** — every returned passage of a `since`/`until`/`source_id`
  query must come from an in-scope recording (gate C4). A filter that only
  *suggests* is a bug with a nicer error message.
- **evidence identity stability** — the same passage must carry the same
  `evidence_id(source_id, start, end)` across rankers and queries (gate C5),
  because citations and the evidence ledger are keyed on that id.

## Dataset

`corpus.json`: 12 synthetic recordings, 73 passages, dates spread across
2026-10-05 → 2026-11-02 so date scoping is testable. All text is invented —
no transcript, no personal information, nothing from `laptop-state/`.

`queries.json`: 26 queries covering single facts, cross-recording aggregation
("what commitments did I make"), conflicting-evidence pairs (the S5 family —
if retrieval can't surface both sides, no grounding policy can), topic
explanations, date/recording scope, one **no-answer control** (nothing relevant
exists; retrieving anything is a false positive), and two
**`lexical_unanswerable`** paraphrases with deliberately zero term overlap
(e.g. "shrink a network by copying its behaviour into another one" → the
knowledge-distillation passage). Relevance labels are `(source_id, anchor)`
pairs: the anchor must match exactly one passage in that source, or the tool
refuses to run and blames the dataset. Judgment calls (is "nobody mentioned
the attendance count" relevant to an attendance question? yes — answering
honestly needs it) are recorded in each query's `note`, not hidden.

## Embedding strategy — decision and rule

**No embedding model is used, and none has been downloaded.** PA3 P3's scope
rule says a model download needs the lead's approval with size and
justification reported first, so the seam is `retriever(sources, rank)`: a
semantic ranker can be added without touching hit shape, evidence ids,
provenance, or the ACL/scope gates.

The pre-registered decision rule (in `criteria.json`): if the lexical ranks
clear the answerable-subset bar (nDCG@5 ≥ 0.60) while the
`lexical_unanswerable` subset scores ≈0, the next retrieval gain is semantic
and a download proposal gets written with the measured failure list as its
justification. If the lexical bar is *not* cleared, the lexical ranker is
fixed first and nothing is downloaded. Either way the numbers pick the next
step instead of taste.

## Score interpretation (what a score does and does not mean)

A score is a **within-query, within-ranker ordering signal only**. TF-IDF
cosine and BM25 are not probabilities, are not comparable across rankers, and
for `per_source_tfidf` were not even comparable across recordings (that is the
defect being measured). `OutboundPolicy`, the evidence board and the grounding
policy never consume scores; they are recorded in the candidate tier
(`retrieval.score`) so an auditor can see why the Verifier was shown what it
was shown, and `ranked_candidates()` uses them for the ≤12-candidate window.
No threshold is applied to a score anywhere: retrieval returns ranked
passages, and the *model* decides sufficiency.

## Index construction and updates

The index is built **per corpus load**, in memory, from the recordings the
application already owns: `RecordingCorpus.from_store(store, since, until)`
enumerates `ReviewStore.catalog(trashed=False)` and `detail()`, so

- a trashed recording, a still-processing job and a job with no transcript are
  out of the searchable corpus **by the application's own rules** — no second
  exclusion rule is written here, and every exclusion is named in `stats`;
- nothing is written back to the store, and no second recording catalog exists;
- edits made in the review workspace appear on the next load (the store is the
  source of truth); there is no incremental index to invalidate yet.

Cost, measured here: building a 73-passage index is sub-millisecond; the
`run_retrieval_eval.py` run as a whole is a fraction of a second. Persistence
(a cached index across runs) stays unbuilt and is listed as an open item in
`TASKS.md` — it is a performance idea, not a correctness need, at this volume.

## Scope and filters

`source_id` restricts to one recording; `since`/`until` (YYYY-MM-DD) restrict
by each recording's own capture date (`recorded_at` from the store's
`captured_at` or from the result-directory name). An unparseable bound raises
`CorpusError` rather than silently widening the search — a silently dropped
"last tuesday" filter would return the whole library. Undated recordings are
skipped by a date filter **and reported** in `sources()`' skip list. Limits:
≤200 recordings, ≤40000 passages, ≤20 per query, window span ≤15 minutes.

## What is deliberately not claimed

- Not a claim that retrieval is "good" in general: the corpus is synthetic,
  single-grader-labeled, clean of ASR noise, and one day's volume.
- Not a claim that BM25 beats TF-IDF or the reverse.
- Retrieval failure and generation failure are kept separate: these numbers
  contain no model output. A case where the right passage was retrieved and
  the final answer was still wrong is a **reasoning** failure and belongs to
  the S5-family scenarios, not to this table.
- The `no_answer_control` has no gate: it measures the rankers' tendency to
  return something anyway. Deciding to say "I don't have that" is the
  orchestrator's job (and P2 already SEEN that abstention path).
