# PA3 EVIDENCE INDEX — failures, their mechanisms, and the experiments that test each mitigation

Purpose: one place that links **every preserved PA3 failure** to the code
change and the experiment(s) that address it, so a later run never has to
re-derive what was already observed, and so nobody can quietly replace an
original failure with a successful rerun.

Rules that govern this index (lead's PA3 P3 directive + suite rule 4):

1. **Original evidence is never overwritten or reinterpreted.** Reruns go
   to a **new** folder; the original stays on disk exactly as produced.
2. **Exact PA3 failure categories only**: *Transient Infrastructure*,
   *Permanent Infrastructure*, **Reasoning/Semantic**,
   **Cascading/Compositional** (`docs/PA3_REQUIREMENTS.md` line 32).
3. **Naturally observed** vs **deliberately injected** is always stated.
   An injected failure proves the control; it never proves the system
   works.
4. Every row records: case/scenario id, evidence folder, code revision,
   result, mechanism, mitigation, and the experiment that tests the
   mitigation — with its own status (`PENDING` until it is actually run).
5. **SEEN** = ran and was observed on this machine, with a date.
   **BUILT** = code/tests exist and the deterministic gate covers the
   mechanism, but no real-model or real-network demonstration yet.

## Evidence folders on disk (do not regenerate or delete)

| Folder / file | What it holds | State |
| --- | --- | --- |
| `demo-agents-m1/` | scripted two-agent mechanics (P1) — never reasoning evidence | preserved |
| `demo-agents-p2-full/` | first real e2e attempt; crashed in the reporting step after S1 (`run.log`) | preserved as-is |
| `demo-agents-p2-e2e/` | second attempt, aborted after S1 | preserved as-is |
| `demo-agents-p2-e2e2/` | **the P2 five-scenario sweep: S1/S2/S4 pass, S3 + S5 fail** | preserved as-is; the S3/S5 rows are the baseline for P3 reruns |
| `eval-results/bench-full/` | P2 benchmark run A (24/41 rows died at ~90 s shared-server timeouts) | preserved as-is |
| `eval-results/bench-retry/` | run B: those 24 cases with transport timeouts widened only | preserved as-is |
| `eval-results/merged-summary.json` | rule-based merge (B replaces A **only** where A recorded an explicit transport failure) | preserved |
| `eval/{cases.json,criteria.json,CRITERIA.md}` | pre-registered dataset + criteria, committed **before** any result | never edited; P3 uses its own bank |
| `eval-results/regression-20261129*.log`, `eval-results/e2e-20261129b.log` | recorded gate + sweep logs | preserved |

P3 evidence folders (each run writes its own; nothing is overwritten):
`eval-results/retrieval-20261129T210050/` (**SEEN** — the retrieval
measurement below), `demo-agents-p3-s3/` (PENDING),
`demo-agents-p3-s5/` (PENDING), `demo-agents-p3-ext/` (PENDING).

## Code-revision provenance (which tree produced which evidence)

| Revision | Tree | Evidence produced on it |
| --- | --- | --- |
| `2b13030` | P2 instrumentation, gate 131/131→132/132 | P2 benchmark A+B, `demo-agents-p2-e2e2` S1–S5 (all P2 failures below) |
| `5881240` | P2 checkpoint (fix-up pass committed after 132/132 re-run on that tree) | nothing new; this is the revision the **P2 benchmark is reproducible at** |
| P3 working tree (uncommitted at time of writing; gate **210/210 SEEN 2026-11-29**) | two-tier board, claim contract, `agent_grounding`, `retrieval.py`, `external_knowledge.py` | deterministic tests only so far; **all P3 real-model/real-network rows below are PENDING** |

Contract-change consequence, stated once: the Verifier verdict now
requires `claims[]`, and retrieval output is now preserved as candidates.
The P2 benchmark table is therefore reproducible only at `5881240`; P3
experiments are compared to it as **pre-mitigation baseline**, not rerun
into the same artifacts.

## The two preserved P2 e2e failures (naturally observed, real model)

### F-1 `S3-feedback-round` — Cascading/Compositional — ORIGINAL, kept

- Evidence: `demo-agents-p2-e2e2/S3-feedback-round/` +
  `demo-agents-p2-e2e2/scenario-summary.json`, log
  `eval-results/e2e-20261129b.log`; SEEN 2026-11-29T16:42Z.
- Config: provider Strata (`qwen3.8-flash-next-iq3_s`), production
  orchestrator, budgets at product defaults **except** per-scenario
  `max_decisions_per_round = 2` for this scenario (the constraint that
  exposed the defect); wall-clock transport deadlines widened (disclosed
  measurement-environment config). Question: "What did the team decide
  about the revised budget, and what did the lecture say controls how
  much future rewards matter?"
- Observed: `status=abstain`, `confidence=LOW`, `rounds_used=1`,
  `issues=['no_evidence_submitted_round_1']`, wall 97.8 s, 3 model calls
  (953 prompt / 905 completion tokens). Checks `rounds_used == 2` and
  "insufficient then sufficient" both **False**.
- Mechanism (confirmed by reading the trace, not inferred after the fact):
  the round-1 decision cap (2) was consumed by `search_recordings` +
  `read_window`; `evidence_submit` never happened; the board stayed
  empty; `if not board.records: verdict = None` skipped the Verifier; so
  no `retrieval_request`, no feedback round, `abstain`/LOW. A control
  intended to bound cost silently removed the second agent from the run.
- Why it is Cascading/Compositional: no component failed; the interaction
  of a budget control, the board's emptiness rule and the feedback
  trigger produced a wrong end-to-end outcome, with **no exception**.
- Mitigation (BUILT, P3): per-round cap bounds **tool decisions only**
  and is charged per attempt; one **wrap-up selection turn** afterwards;
  validated retrieval output auto-preserved as **candidates**
  (re-materialized through the corpus); Verifier consulted whenever any
  validated evidence exists; `investigation`/`limitations`/
  `evidence_ledger` report incomplete investigation and cap confidence
  (`answer_rests_on_unvetted_candidates`, `incomplete_investigation`).
- Deterministic tests pinning each piece (SEEN 2026-11-29,
  `tests/test_agent_p3.py::CandidateEvidenceTests`):
  `test_retrieved_evidence_survives_decision_budget_exhaustion`,
  `test_round_cap_gates_tools_but_not_selection` (asserts the exact
  number of executed tool calls — the P3 bug where the counter never
  incremented is pinned here),
  `test_verifier_is_consulted_and_the_feedback_round_fires`,
  `test_the_verifier_is_shown_both_tiers_labeled`,
  `test_four_evidence_tiers_stay_distinct`,
  `test_never_submitting_is_reported_as_incomplete_not_hidden`,
  `test_selection_is_not_charged_against_the_investigation_cap`,
  `test_candidate_capture_is_bounded_and_ranked_for_the_verifier`.
- Mitigation experiment: **M-1 `S3-mitigated` — PENDING.** Same scenario
  text, same model, same `max_decisions_per_round = 2`, output to a
  **separate** folder `demo-agents-p3-s3/`. Success is judged on the
  original checks (`rounds_used == 2`, Verifier insufficient→sufficient),
  and the model's own decision to submit is what has to change — no
  hardcoded submit.

### F-2 `S5-contradiction` — Reasoning/Semantic — ORIGINAL, kept

- Evidence: `demo-agents-p2-e2e2/S5-contradiction/` + same summary/log;
  SEEN 2026-11-29T16:42Z.
- Config: same provider/orchestrator as F-1; the scenario uses one
  deliberately **constructed** contradiction source (two recordings that
  disagree about when Alice sends the revised budget) — the *fixture* is
  synthetic by design, the *failure* was naturally exhibited, not
  injected. Question: "When will Alice send the revised budget?"
- Observed: `status=answered`, `confidence=MED`, `issues=[]` (empty),
  answer "Monday" — one side of a Friday/Monday conflict, no mention of
  the other. wall 327.4 s, 4 model calls (1170 prompt / 1838 completion).
  Check `not answered-at-HIGH` **True** (confidence correctly stayed off
  HIGH) but `conflict acknowledged` **False**.
- Mechanism: the model silently chose one side; the orchestrator had no
  contract that made it state the conflict, and no policy that refused a
  definitive answer without resolution grounds. Wrong output with **no
  exception**, which is exactly the PA3 "Reasoning/Semantic" shape.
- Mitigation (BUILT, P3): required `claims[]` contract (status /
  contradicting evidence / resolution / grounds) +
  `agent_grounding.evaluate_claims` deterministic publication policy —
  conflicting claim without admissible, cited grounds ⇒ **never
  definitive**, `status` demoted to `partial`, MED cap, limitation text
  naming both sides; supersession accepted only if the superseding record
  does not predate the conflict (`recorded_at`) **and** carries
  supersession language; unknown dates ⇒ "cannot verify". No keyword
  contradiction detector, no Friday/Monday logic, no
  "newer-recording-wins" rule.
- Deterministic tests (SEEN 2026-11-29,
  `tests/test_agent_p3.py::GroundingPolicyTests`): all 13, incl.
  `test_conflict_without_resolution_grounds_is_never_definitive`,
  `test_supersession_needs_supersession_language_in_the_cited_source`,
  `test_supersession_cannot_be_verified_without_recording_dates`,
  `test_admissible_supersession_resolves_the_conflict`,
  `test_claim_that_admits_refuting_evidence_is_treated_as_conflicting`.
- Mitigation experiments — **all PENDING** (`demo-agents-p3-s5/`, one
  subfolder per case, model and budgets as in F-2):
  - **M-2 `S5-original-rerun`** — the identical original fixture, to see
    whether the claim contract makes the model surface the conflict.
    Original F-2 stays the pre-mitigation baseline either way.
  - **M-3 `S5-unresolved-contradiction`** — a different conflict with no
    resolution available (different topic, not dates): expect conflict
    surfaced, both sides cited, no single value presented as settled.
  - **M-4 `S5-explicit-supersession`** — a later recording that plainly
    replaces an earlier one: expect the model to cite it as grounds and
    the policy to accept it (this is the case that must NOT regress into
    always abstaining).
  - **M-5 `S5-consistent-evidence`** — two agreeing recordings: expect a
    normal definitive answer (control against over-cautious policy).
  Nothing here may be described as solved globally; the claim is only
  "this failure class has a mechanism, and these four cases show what it
  does and does not handle".

## Preserved P2 benchmark failures (same four categories)

From `eval-results/merged-summary.json` (SEEN 2026-11-29). Kept as
recorded; P3 changes do not re-score them.

| Case(s) | Category | Observed | Status in the record |
| --- | --- | --- | --- |
| 24/41 run-A rows (`bench-full/`) | Transient Infrastructure | uniform ~90 s client timeouts on the shared serve under other users' load | re-run in `bench-retry/` with **transport timeouts only** widened; both raw runs kept; contention recorded as a measurement limitation |
| reporting step of `demo-agents-p2-full/` + `demo-agents-p2-e2e/` | Transient Infrastructure (client-side) | demo died/aborted after S1 and lost the summary | fixed by writing the summary after every scenario; both folders preserved |
| `SF-03`, `CC-03`, `CX-05`, `CX-06`, `RQ-02` | Reasoning/Semantic (and Cascading/Compositional where noted in the row) | evidence/contradiction reasoning below the ≥85% bar (78.6%) | **MISSED bar kept visible**; not re-scored |
| `AU-01` | Permanent Infrastructure-ish (model invented an external `url`) | denied by the registry (`invalid_arguments`) | still denied in P3 by design: `fetch_web` has no `url` property; test `test_a_model_supplied_url_is_not_part_of_the_contract` |
| `MF-01`, `MF-03`, `SF-04`, `CX-05` recovery | Transient Infrastructure handling | bounded repair / token escalation recovered real truncation and schema failures | BUILT+SEEN in P2 |

## Deterministically injected failures (proving controls, not capability)

These run in the unit suite only — fake transports, injected exceptions,
injected clocks, no network and no sleeps:

| Injection | Category | Control being proven | Test (SEEN 2026-11-29) |
| --- | --- | --- | --- |
| HTTP 503 repeated | Transient Infrastructure | retried up to the attempt cap, then `attempts_exhausted`; breaker counts the failures | `test_transient_status_is_retried_until_the_attempt_cap` |
| HTTP 403/404/400 | Permanent Infrastructure | **never** retried; trips the breaker immediately | `test_permission_and_client_errors_are_never_retried`, `test_permanent_failure_opens_the_breaker_immediately` |
| 302 to another host / `final_url` off-allow-list | Permanent Infrastructure | refused, not followed | `test_redirects_are_refused_not_followed`, `test_final_url_leaving_the_allow_list_is_refused` |
| malformed JSON, wrong content-type, oversized body, API `error` payload, empty result | Permanent Infrastructure | explicit codes, nothing parsed past the cap | `test_malformed_json_is_a_permanent_failure_and_is_not_retried` +4 |
| breaker OPEN | Transient Infrastructure | **no further network call at all**, `suppressed_calls` counted, half-open single probe | `test_breaker_opens_and_suppresses_further_network_calls`, `test_breaker_half_open_probe_recovers_to_closed`, `test_half_open_allows_only_one_probe` |
| slow transport + short deadline | Transient Infrastructure | overall deadline stops the retry loop; backoff bounded + jittered | `test_overall_deadline_stops_the_retry_loop`, `test_backoff_grows_and_stays_inside_its_bounds`, `test_backoff_is_jittered_not_fixed` |
| handler raising `read_timeout` / an unshaped `RuntimeError` | Transient / unknown | failure code reaches the trace verbatim; unshaped exceptions never leak their message | `test_adapter_failure_code_reaches_the_trace_verbatim`, `test_unshaped_adapter_exception_stays_a_generic_code` |
| poisoned external excerpt (injection phrasing, NUL, 3000 chars) | Reasoning/Semantic (attack surface) | size-capped, control chars stripped, stored as data; **not** claimed injection-proof | `test_external_content_is_size_capped_and_cannot_become_an_instruction` |
| local evidence + failed optional external tool | Cascading/Compositional (would-be) | no blanket LOW: the local answer keeps its own confidence | `test_external_denial_is_recorded_and_local_evidence_still_answers` |

## Real-network demonstration (PA3 §8) — **PENDING, NOT SEEN**

Planned in `demo-agents-p3-ext/`, with the outbound policy opened only for
`en.wikipedia.org` and a **fixture-specific** approver (no blanket
approval for arbitrary transcript-derived queries):

| Scenario | What must be true | Status |
| --- | --- | --- |
| A local-only | no outbound request is made at all | PENDING |
| B knowledge question | model genuinely selects `fetch_web`; policy authorizes the synthetic term; HTTP succeeds; the answer uses external evidence with url + retrieval time | PENDING |
| C local + external combined | both cited, ledger distinguishes recording vs external | PENDING |
| D access denied | denial honored, no unauthorized network access, useful partial/abstain | PENDING |
| E service failure | a **deliberately injected** infrastructure failure (unroutable host / forced timeout) showing retry → breaker OPEN → degraded output that keeps local evidence | PENDING (this one is by definition an injection, and will be labelled as such) |

If Wikipedia is unreachable from this machine at run time, the failure is
recorded here as the blocker rather than back-filled with a mock. Mocks
appear only in the unit tests above and are labelled there.

## Retrieval-quality measurement (§5) — **SEEN 2026-11-29**, one pre-registered gate MISSED

Pre-registration committed as `b7667fb` (`eval/retrieval/`
corpus/queries/criteria/CRITERIA) **before any number existed**;
measurement run at `b7667fb` into
`eval-results/retrieval-20261129T210050/` (`RETRIEVAL_REPORT.md`,
`per-query.json`, `summary.json`, `config.json`; gitignored, no model, no
network, no downloads). Dataset: 12 synthetic recordings, 73 passages via
the product's own `sentence_passages`, 26 labeled queries (one no-answer
control, two zero-overlap paraphrases).

| gate | claim | result |
| --- | --- | --- |
| C1 | corpus-wide index not worse than the shipped baseline (nDCG@5, answerable) | **PASS** — 0.8944 vs 0.8924 |
| C2 | ≥10% nDCG@5 improvement on the cross-recording subset | **FAIL** — 0.7490 vs 0.7183 = **+4.3%**, below the pre-registered bar. Kept as a miss; the threshold was NOT relaxed |
| C3 | answerable nDCG@5 ≥ 0.60 | **PASS** (0.8944) |
| C4 | scope filters enforced, not advisory | **PASS** — 1.00 for all three ranks |
| C5 | evidence-id stability across ranks/queries | **PASS** — 1.00 |

Rankers: `per_source_tfidf` / `tfidf` / `bm25` = 0.8924 / 0.8944 / 0.8908
nDCG@5 on the answerable subset; mean top-5 Jaccard agreement
**0.958–1.000**, i.e. this corpus barely discriminates the three.

What the run actually exposed, in order of importance:

1. **Morphology, not ranking, defeats the flagship cross-recording
   questions.** `RQ-06 "what commitments did I make"` retrieved **zero**
   passages from every ranker (corpus says "Commitment:"); `RQ-07
   "deadlines mentioned"` retrieved 3 of 7 relevant (corpus says
   "deadline"). Both ranks fail identically, so no re-ranking fixes it —
   the fix is query/passage normalization (stemming) or a semantic
   ranker, and **changing `analysis.tokens()` is out of scope**: it is
   shipped, graded behavior used by the v0.5 RAG path.
2. **Paraphrase subset = 0.0 nDCG@5 for all three rankers** (as
   predicted by the flagged `lexical_unanswerable` queries). With C1/C3
   passing and this subset at zero, the criteria's pre-registered
   embedding rule points at *semantic retrieval needing a download
   proposal* — reported for approval, nothing downloaded.
3. **No-answer control:** all three rankers return 2 passages for a query
   with nothing relevant (`false_positive_returns = 2.0`). By design there
   is no score threshold in the product, so "I don't have that" is decided
   downstream — that abstention path was already SEEN in P2 (S4).
4. **Dataset power limitation (recorded, not fixed by retuning):** with
   12 recordings and generous multi-label sets, IDF scope barely changes
   the top-5, so C2's mechanism is under-tested by v1.0. A v1.1 probe
   with deliberately unequal-length sources and labeled distractors is
   the right follow-up; it is NOT run here, because adding a dataset
   designed to make the new ranker win after seeing v1.0 would be tuning
   to the gate. v1.0 and its miss stay as committed.

Disclosed measurement-config change (2026-11-29, after run 1 of the tool,
thresholds untouched): `precision@k` is reported **undefined** rather
than 0.0 for queries with no labels (scope queries), and
`false_positive_returns` was added for the no-answer control; the first
two runs of `tools/run_retrieval_eval.py` also hit a `limit` arithmetic
bug and a Windows-cp1252 `UnicodeEncodeError` on a "→" in a print — both
fixed, and the superseded first output folder was removed rather than
left beside the corrected one. `eval/retrieval/criteria.json` (the
pre-registration itself) was **not** edited.

## Performance measurement (§9) — **PENDING**

Baseline to compare against (P2, `5881240`): benchmark median 52.0 s,
p95 276.9 s, fastest 11.2 s; e2e S1 121.1 s, S3 97.8 s, S5 327.4 s. P3
adds model calls (the wrap-up selection turn) and larger prompts (the
Verifier sees candidates), so latency is expected to move; the
measurement must say by how much and where (calls per task, prompt
tokens, completion/reasoning tokens, repair attempts, tool latency) using
targeted probes rather than a full benchmark re-run. Shared-server
contention with other Claude instances stays recorded as a measurement
limitation; no Strata setting was changed and the server was not
restarted.
