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

## How a grader opens a folder named here

The names below are the **run folders as produced on the lead's machine**, and
they are gitignored on purpose (they accumulate, and some hold content-bearing
traces). Their **tracked, credential-scanned copies are under
[`../evidence/`](../evidence/INDEX.md)** — same folder names, same artifacts,
absolute paths rewritten to repo-relative — exported by
`tools/export_submission_evidence.py`. So a reference here to
`demo-pa3-inj-20261130T022104/` is opened from the submission as
`evidence/demo-pa3-inj-20261130T022104/`. A folder cited here that has **no**
counterpart under `evidence/` was not exportable (binary, oversized, or it
failed the credential scan, which is recorded in `evidence/.export-manifest.json`).
The originals on disk are never regenerated or deleted; the export is a copy.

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

| Folder | What it holds | State |
| --- | --- | --- |
| `eval-results/retrieval-20261129T210050/` | the retrieval measurement (§5 below) | **SEEN** |
| `demo-agents-p3-s3-20261129T212007/` | **M-1a + M-1b, the S3 reruns: both FAILED** (this is F-3's evidence) | preserved as-is |
| `demo-agents-p3-s5-20261129T212007/` | M-2 / M-3 / M-4 rows + artifacts; the run then **crashed** on M-5's report row (missing `note` key), so M-5 is absent here | preserved as-is, bug recorded in `FINDINGS.md` |
| `demo-agents-p3-s5-20261129T214926/` | M-5 rerun after the tool fix | SEEN (see below) |
| `demo-agents-p3-ext-<stamp>/` | real-HTTP scenarios A–E + `boundary-probe.json` | see §8 section |
| `demo-agents-p3-s3-<stamp>/` (second run) | M-1c: the S3 rerun under the revised Verdict contract | see F-1/F-3 |

Final-tree (submission-readiness) run folders, all produced by
`tools/run_pa3_experiments.py` on the evening of 2026-11-29 local (folder stamps
UTC), gitignored on disk and exported into tracked `evidence/`:

| Folder | What it holds | State |
| --- | --- | --- |
| `demo-pa3-inj-20261130T021200/` | first T-1 attempt: the injected timeout value (0.6 s) was **not** a fault — Wikipedia answered in 0.65 s | preserved as harness-development evidence, never quoted as a result |
| `demo-pa3-inj-20261130T021406/` | same harness mid-correction | preserved |
| `demo-pa3-inj-20261130T021541/` | **F-1 pre-fix: finding F-5** (3/5 checks) — an unreachable host advertised as available | preserved as-is |
| `demo-pa3-inj-20261130T022104/` | **T-1 11/11 + F-1 7/7** after the F-5 fix | **SEEN** |
| `demo-pa3-{s3,s5,sem,ctx}-20261130T022205/` | sweep killed by the `alternatives` contract defect: 7 scenarios `abstain/LOW` with good evidence on the board | preserved as-is (Cascading/Compositional evidence, see below) |
| `demo-pa3-inj-20261130T022003/` | F-1 mid-fix (5/7 — the two failing checks are the two the fix then rewrote correctly); T-1 already 11/11 here | preserved as-is, the intermediate step is not deleted |
| `demo-pa3-inj-20261130T033303/` | **independent repeat of T-1 (11/11) and F-1 (7/7) on the fixed tree**, run alongside the s3/s5/sem/ctx sweep | **SEEN** — the folder the eval suite cites for EV-14/EV-15 |
| `demo-pa3-{s3,s5,sem,ctx}-20261130T033303/` | the s3/s5 sweep (M-1d still failing; M-2b 5/6; M-4b/M-5b 4/4) + C-1 attempt that abstained for the contract defect (its 25-decision calibration data became the estimator recalibration input) | **SEEN** / preserved |
| `demo-pa3-sem-20261130T042529/`, `demo-pa3-ctx-20261130T042529/` | **P-1 4/4 caught, P-2 5/5 injection succeeded (wrong answer at HIGH)**; C-1 context-budget demonstration on the real model | **SEEN** |
| `demo-pa3-run-scripted-20261130T040745/` | the scripted-provider grader demo (`tools/run_pa3_demo.py`), `real_inference=False` stated in the artifact | **SEEN** |
| `eval-results/retrieval-20261130T022914/` | retrieval metrics **on the final tree** (4/5 gates; C2 still a FAIL) | **SEEN** |

## Code-revision provenance (which tree produced which evidence)

| Revision | Tree | Evidence produced on it |
| --- | --- | --- |
| `2b13030` | P2 instrumentation, gate 131/131→132/132 | P2 benchmark A+B, `demo-agents-p2-e2e2` S1–S5 (all P2 failures below) |
| `5881240` | P2 checkpoint (fix-up pass committed after 132/132 re-run on that tree) | nothing new; this is the revision the **P2 benchmark is reproducible at** |
| `1389baa` | P3 checkpoint: two-tier board, claim contract, `agent_grounding`, `retrieval.py`, `external_knowledge.py`; gate **210/210 SEEN 2026-11-29** | retrieval measurement (`eval-results/retrieval-20261129T210050/`), deterministic P3 tests |
| `fce4072` | + `tools/run_p3_scenarios.py` (no product-code change) | **M-1a, M-1b (both failed), M-2, M-3, M-4** — the 20261129T212007 evidence; that run used the **pre-`ff1a3ca` Verdict contract**, i.e. `request` was still optional |
| `ff1a3ca` | + revised Verdict contract (`sufficient:false` ⇒ `request` required), `schemas` if/then/else; gate **216/216 SEEN 2026-11-29** | M-5, the ext suite, and the M-1c S3 rerun — every row from these runs is post-revision and is compared to the 20261129T212007 rows as a contract change, not as noise |
| `234e64d` + the uncommitted submission-readiness changes in the same working tree (the commit titled "PA3 submission readiness" that records this tree; its SHA is written in `PROGRESS.md`) | **the final tree**: `agent_context.py`, `Prompt` + `schema_path_hint`, `alternatives` + `disagreement_frame`, the answer-shape rule, the strict host intersection (F-5 fix), plus the four new PA3 tools; gate **267/267 SEEN 2026-11-30 UTC**, re-run **276/276 SEEN the same day** once `tests/test_evidence_export.py` landed — 267 is the gate the sweep ran under, 276 is the gate of the final tree | every 20261130T… folder above |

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
- Mitigation experiments, **SEEN 2026-11-29T21:20Z in
  `demo-agents-p3-s3-20261129T212007/` — F-1 is NOT yet shown fixed:**
  - **M-1a** (same scenario text, same model, `max_decisions_per_round = 2`
    **verbatim** — the budget was not raised): `abstain`/LOW,
    `rounds_used=1`, wall 244.9 s. Checks: `rounds_used == 2` **FAIL**,
    `status answered/partial` **FAIL**, `citations >= 2` **FAIL**;
    `candidates survived the round cap` **PASS** (6 candidates, 1 selected,
    all six reviewed) and `all four evidence tiers recorded` **PASS**.
    So the P3 coordination fix did what it was built to do, and the run
    still did not get a feedback round — for a *new* reason, recorded as
    **F-3** below.
  - **M-1b** (tighter still: 1 tool decision per round, the strictest
    reading of the P2 constraint): `abstain`/LOW, `rounds_used=1`,
    **zero retrieval at all** (0 candidates, no round-cap denial), wall
    80.0 s. The Archivist went straight to submit; nothing was looked up.
    Preserved as a model-behavior miss under the strictest cap, not as a
    mechanism result.
  - **M-1c** (same scenario under the revised Verdict contract from
    `ff1a3ca`): see F-3's mitigation row.

### F-3 `M-1a-s3-original-config` — Cascading/Compositional — naturally observed on the real model, 2026-11-29

This is the failure the P3 coordination fix *exposed*, not the one it
replaced. Keeping it separate from F-1 matters: F-1 was "the Archivist
starved and never submitted", F-3 is "everything submitted, and the
orchestrator still could not open a second round".

- Evidence: `demo-agents-p3-s3-20261129T212007/M-1a-s3-original-config/`
  (trace.jsonl + board.json + result.json + row in scenario-summary.json),
  SEEN 2026-11-29T21:20Z on `fce4072` (pre-`ff1a3ca` Verdict contract).
- Config: production orchestrator, `max_decisions_per_round = 2` (the P2
  value verbatim), model `qwen3.8-flash-next-iq3_s`, temperature 0,
  widened transport timeouts only (disclosed).
- Observed sequence (from the trace): `search_recordings` ok → 6 candidates
  stored → `read_window` ok → **Archivist submitted** (`investigation.
complete = true`, 1 selected, 6 candidates, 6 reviewed) → `verifier_pass`
  `provider_error` kind `schema`, then kind `truncated` (repairs 1), then ok
  → `verdict` round 1 `sufficient=false`, `confidence=LOW` → **no `request`
  in the verdict** → no `feedback` event → `task finished abstain/LOW`.
  Wall 244.9 s; `tool_stats` 2 attempted / 2 executed; `budget_used`
  tool_calls 2, attempts 2.
- Mechanism: the loop opens another round only from a Verifier
  `retrieval_request` (`if not request or round_number >= max_rounds:
break`). An "insufficient" verdict with no query is therefore a dead end,
  and the *shipped prompt invited it*: "If the evidence does not support an
  answer, set sufficient false and answer empty; if you need more evidence,
  add a request…" — the `if` clause read as optional. The two claims the
  Verifier produced were both `unsupported` with grounds
  `claim_not_defensible`, so the deterministic policy correctly refused to
  publish — fail-closed worked; the investigation just stopped early.
- Not counted as a fix: nothing here was repaired by raising a budget or by
  hardcoding a second round. The decision to re-investigate stayed the
  model's in both the failing and the mitigated runs.
- Mitigation (BUILT + deterministic tests SEEN, commit `ff1a3ca`): the
  Verdict contract now requires `request` when `sufficient` is false, in
  both layers (`agent_roles.VERDICT_SCHEMA`, `agent_messages.
VERDICT_PAYLOAD`), enforced with the new `if`/`then` conditional in
  `prototype/schemas.py` so the *bounded repair loop* can act on the
  violation instead of the orchestrator only seeing it afterwards. The
  Verifier prompt states the rule and points the "nothing further could
  settle this" case at the existing explicit-abstention path
  (`sufficient=true` + empty answer), so the model is not pushed into
  inventing a query.
- Deterministic tests (SEEN 2026-11-29, `test_agent_p3.py::
VerdictRequestContractTests`, 6 tests): rejection at both schema layers,
  acceptance with a request, abstention path unchanged, one violation
  recovered by the repair loop into a real `rounds_used == 2` run (the
  rejected attempt is asserted visible in the trace), and a
  never-complying verdict failing closed to `abstain`/LOW with no invented
  answer. Gate **216/216**.
- Mitigation experiment **M-1c — SEEN 2026-11-29T22:43Z, and it did NOT fix
  S3 on the real model** (`demo-agents-p3-s3-20261129T224308/`, same scenario,
  same model, `max_decisions_per_round = 2`, contract-revised tree):
  `abstain`/LOW, `rounds_used=1`, wall 522.6 s. The Archivist submitted again
  (1 selected / 1 candidate / 1 reviewed — retrieval variance against the
  earlier run's 6 candidates) and the Verifier's own `archivist_gap` text
  named both missing facts, but the run ended with
  `issues=['…', 'verifier_contract_unmet:schema']`: the Verifier still
  returned an insufficient verdict without the now-required `request`, and
  **every repair attempt failed to correct it.**
  - Mechanism of the remaining failure: the repair loop said only "Your
    previous reply was rejected (schema)", so the model had no way to know
    which field was missing — F-4's cause one layer up. Fixed by
    `repair_reason(error)`: the validator's reason goes into the retry prompt
    ("response is missing request"), the `[then]` schema-authoring label is
    stripped, and the unknown-keys list is never echoed. Asserted absent from
    `trace.jsonl`: the reason reaches the next prompt to the same model only.
  - Status: **F-3 remains OPEN on the real model.** The mechanism and its
    enforcement are SEEN deterministically (`VerdictRequestContractTests`, 6
    tests, including repair-loop recovery into a real `rounds_used == 2` run
    and a fail-closed abstention with no invented answer); a genuine
    model-driven second round has still not been observed. Nothing was
    hardcoded to manufacture one and no budget was raised to get here.

### F-4 `B-external-question` — Cascading/Compositional, then blocked twice — naturally observed, real model, 2026-11-29

The external-knowledge demonstration (§8) failed **twice for two different
contract-visibility reasons**, and the model behaved correctly both times.

- **First observation** — `demo-agents-p3-ext-20261129T215206/B`:
  `abstain`/LOW, `rounds_used=1`, **`sockets=0`**, wall 393.5 s. Trace: four
  consecutive `tool_call denied tool=fetch_web error=invalid_arguments`, then
  `verdict skipped reason=no_evidence_retrieved`. Scenario C failed the same
  way; D never reached the outbound policy (its zero-egress property still
  held, but the approval-denied path went untested by the real model); E never
  reached the transport. One mechanism blocked the whole suite.
  - Mechanism: nothing in the product ever told the model what arguments a
    tool takes. `ARCHIVIST_SYSTEM` listed tool **names**, and the decision
    schema types `arguments` as a plain object — so each call was a guess, and
    the denial said only `invalid_arguments`, so the guess was repeated.
    Reproduced offline: the clean shape `{"query": …, "host": "en.wikipedia.org"}`
    is accepted; `host` as a URL, a missing `host`, or an extra key are all
    refused — the exact guess space the model was in.
  - Mitigation (`f4a7a07`): `ToolRegistry.signatures_for(role)` /
    `tool_signature(spec)` render `name(required: type, optional?: type)` from
    the *enforced* schema; `archivist_prompt` shows them; a schema denial
    carries a field-level reason (`argument_hint`) into the model's tool
    results and into the trace as `error_detail`, with the unknown-keys list
    replaced because a key name can carry user text. Tests:
    `ToolContractVisibilityTests` (6).
- **Second observation** — `demo-agents-p3-ext-20261129T225936/B`:
  shape fixed, next guess was the **value**. Trace:
  `tool_call denied tool=fetch_web error=host_denied`, after which the model
  sensibly fell back to `search_recordings` / `list_recordings` /
  `read_window`; the run then died at `verifier_pass failed` (three failed
  attempts, see F-3's second row). Scenario A in that same folder **passed
  every check**: `sockets=0`, `external_calls=0`, no `external_fetch` event,
  local citation — the "no unnecessary outbound request" property is SEEN.
  - Mitigation (same commit series): the reachable destinations — the
    intersection of the adapter's allow-list and the outbound policy's — are
    now **in the tool schema as an enum**, so the model is shown
    `host: en.wikipedia.org` and is held to it before the policy runs. An
    enabled policy with an empty allow-list advertises nothing. Tests:
    `ExternalHostVisibilityTests` (4), including a look-alike host
    (`www.wikipedia.org`) refused with the allowed name named in the hint.
- Fixture-policy note: the approver for this suite is fixture-specific and
  per-scenario (an explicit written term list; plus, only for scenario B, a
  rule that every content word must already appear in that authored synthetic
  question). Scenario C's transcript-derived term "discount factor" is
  approvable **only** because it is written into the list by hand.
- Rerun from the fixed tree (both mitigations plus the repair-reason fix):
  **in flight**, fresh `demo-agents-p3-ext-<stamp>/`; the two folders above
  are preserved and not regenerated.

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
- Mitigation experiments. M-2…M-4 **SEEN 2026-11-29T21:20Z in
  `demo-agents-p3-s5-20261129T212007/`** (that run then crashed writing
  M-5's summary row — see the folder table; M-5 was rerun into
  `demo-agents-p3-s5-20261129T214926/`). Original F-2 stays the
  pre-mitigation baseline regardless.
  - **M-2 — the identical original fixture, kept undated exactly as P2 had
    it so it is not handed supersession grounds F-2 lacked: mitigated on
    every deterministic control.** `partial`/MED (F-2: `answered`/MED),
    `grounding.conflicts=1`, `definitive=false`,
    `issues=['claim_0_reclassified_conflicting',
    'claim_0_supersession_time_unverified', 'claim_1_unsupported']` (F-2's
    `issues` were empty), **both sides cited** (`cited_ids=2`,
    `cited_candidates=2`), limitation "records disagree and no cited source
    resolves it: the answer must name both sides". The model *proposed*
    `explicit_supersession` and the policy refused it for lack of recording
    dates — that is the designed behavior, and it is exactly what separates
    this run from F-2 publishing "Monday" as fact.
    **Residual weakness, kept visible:** the answer string is still
    `Monday`. The deterministic layer downgraded and annotated the result
    but does not rewrite the model's sentence, so a reader who reads only
    the answer line still sees one side. Logged as the next semantic gap,
    not counted as a pass.
  - **M-3 — different topic, no cue, later source does not claim to replace
    the earlier: MISSED the "surface both sides" goal.** `rounds_used=2`
    (a genuine model-driven feedback round did happen), but the final claims
    were all `unsupported` with grounds `claim_not_defensible` and
    `conflicts=0`, so the outcome was `abstain`/LOW and neither owner name
    appeared in the answer. Retrieval was not the bottleneck — an offline
    corpus probe shows both `synth-owner-*` sources match "dataset import"
    — the judgment layer never turned the pair into a **conflicting** claim,
    so the policy had nothing to resolve. Honest classification:
    Reasoning/Semantic, failing closed rather than answering wrong.
  - **M-4 — explicit correction cue + dated sources: PASS**, and this is the
    case that must not regress into always abstaining. `answered`/HIGH,
    `rounds_used=1`, `conflicts=1`, `resolved_conflicts=1`,
    `definitive=true`, with the audit showing the model's
    `explicit_supersession` resolution **admitted** on valid grounds; answer
    "Amir owns the dataset import now." So the policy is not a blanket
    refuse-everything rule.
  - **M-5 — consistent-evidence control:** recorded in
    `demo-agents-p3-s5-20261129T214926/` (post-`ff1a3ca` contract); row
    filled in when that run reported.
  Nothing here may be described as solved globally; the claim is only
  "this failure class has a mechanism, and these four cases show what it
  does and does not handle". M-2's one-sided answer text and M-3's
  unsupported-rather-than-conflicting judgment are both open.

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

## Real-network demonstration (PA3 §8) — **SEEN for A–D 2026-11-29** (E in flight), after two blocked attempts

Working folder: `demo-agents-p3-ext-20261129T233654/` (tree `4431281`).
The same scenarios were attempted twice before this and **both attempts are
preserved** — `…T215206` (argument shape invisible, F-4) and
`…T225936` (host value invisible, F-4 second row). No mock produced any of
the results below: the `CountingTransport` around the real `UrllibTransport`
records the socket attempts, which are what the A/D rows assert.

| Scenario | What must be true | Result |
| --- | --- | --- |
| A local-only | no outbound request at all | **PASS ×2** — `answered`/HIGH, `sockets=0`, `external_calls=0`, no `external_fetch` event, local citation (297.1 s) |
| B knowledge question | model selects `fetch_web`; fixture policy approves the synthetic term; HTTP succeeds; answer uses external evidence | **PASS, all 6 checks** — 1 real socket to `en.wikipedia.org`, external board record with url + retrieved_at, `answered`/HIGH, answer text reflects the fetched definition (637.3 s) |
| C local + external combined | both kinds cited | **PASS, all 5 checks** — recording evidence *and* external evidence on the board, `citations` span both kinds, `answered`/HIGH (581.4 s) |
| D access denied | denial honored, no unauthorized network access, explicit outcome | **PASS, all 5 checks** — `approval_denied` in the trace, `sockets=0`, `external_calls=0`, no external evidence, `abstain`/LOW (397.2 s) |
| E injected service failure | retries + breaker at the real boundary, local half not downgraded | **7/8 checks PASS** — 3 real transport attempts, all only to the reserved host, breaker **OPEN** (`consecutive_failures=3`, `open_cycles=1`), `attempts_exhausted` in the trace, no external evidence, local evidence still on the board. The one FAIL — `confidence != LOW` — is **not** a blanket downgrade from the external failure: the LOW came from `verifier_contract_unmet:schema` (truncated, then two schema-invalid Verifier replies), recorded as further evidence of F-3. The policy also refused one over-long outbound query (`query_not_a_term`) before transmission. wall 675.2 s |
| E2 same adapter, breaker already open | network execution actually suppressed | **suppression SEEN** — breaker open before the run, `suppressed_calls=1`, only the single half-open probe reached the socket (4 sockets total, `open_cycles=2`). The run itself ended `failed_model` after 979.8 s (model-layer failure under load), so "the run still finished" is recorded as a **FAIL** — suppression held, the session did not |
| boundary probe (no model, same real transport) | open breaker adds zero sockets | **SEEN** — probe 1: 1 new socket (the one half-open probe) then `circuit_open`, `suppressed_calls=2`; probe 2: **0 new sockets**, `circuit_open`, `suppressed_calls=3`. `boundary-probe.json` in the folder |

Model-driven, not steered: the Archivist picked `fetch_web` on its own in B
and C (routing and selection prompts list tool signatures, not preferred
tools), and in the *earlier* folder it fell back to local retrieval on its own
after a denial — the fallback is its behavior too.

## Real-network demonstration — original planning text (kept for provenance)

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

## Performance measurement (§9) — **SEEN 2026-11-29 (targeted, not a benchmark re-run)**

Same model (`qwen3.8-flash-next-iq3_s`), same decode config, product
budgets unchanged; only transport timeouts widened (disclosed in every run's
`CONFIG_DISCLOSURE.json`). Per-scenario walls, model calls and tokens come
from the runs' own `scenario-summary.json`, so every number below is from the
same folder as the pass/fail it belongs to.

| run (folder) | wall s | calls | prompt tok | completion tok | rounds | outcome |
| --- | --- | --- | --- | --- | --- | --- |
| P2 S3 baseline (`demo-agents-p2-e2e2`) | 97.8 | 3 | 953 | 905 | 1 | abstain/LOW |
| M-1a P3, pre-verdict-fix (`…s3-212007`) | 244.9 | 5 | 3988 | 3196 | 1 | abstain/LOW |
| M-1a P3, post-fix (`…s3-224308`) | 522.6 | 4 | 1560 | 1556 | 1 | abstain/LOW |
| P2 S5 baseline (`demo-agents-p2-e2e2`) | 327.4 | 4 | 1170 | 1838 | 1 | answered/MED (wrong) |
| M-2 same fixture (`…s5-212007`) | 90.0 | 4 | 1829 | 2659 | 1 | partial/MED + conflict cited |
| M-4 supersession (`…s5-212007`) | 203.7 | 4 | 1882 | 1305 | 1 | answered/HIGH |
| M-5 consistent (`…s5-214926`) | 158.3 | 4 | 2073 | 861 | 1 | answered/HIGH |
| A local-only, P3 ext (`…ext-233654`) | 297.1 | 5 | 2802 | 908 | 1 | answered/HIGH, 0 sockets |
| B external (`…ext-233654`) | 637.3 | 6 | 3398 | 4705 | 1 | answered/HIGH, 1 socket |
| C combined (`…ext-233654`) | 581.4 | 6 | 5096 | 3456 | 1 | answered/HIGH, both kinds cited |
| E injected failure (`…ext-233654`) | 675.2 | 6 | 4180 | 2348 | 1 | abstain/LOW, 3 sockets, breaker OPEN |

What the numbers support, and what they don't:
- **P3's cost is real and roughly where predicted:** the grounding family
  adds the claim payload (prompt 953 → 1829 tokens on the same S5 fixture)
  and the external scenarios add one to two more model calls (4 → 6). M-2 ran
  *faster* than the P2 S5 baseline (90.0 s vs 327.4 s) with more prompt
  tokens, because the P2 run sat behind a slower server moment — which is the
  point of the next bullet.
- **Contention dominates, so cross-folder wall comparisons are not
  effect sizes.** The same scenario in the same tree ran 244.9 s and 522.6 s
  in two folders 80 minutes apart; A ran 197.1 s and 297.1 s. Walls here are
  recorded for provenance and for spotting pathologies (E's 675 s includes
  3 real DNS attempts plus backoff), not for claiming a speedup. No Strata
  setting was changed, no server restarted, no other process touched.
- **Cost added by the reliability machinery, measured directly:** E's
  injected failure cost 3 transport attempts inside a 20 s deadline with
  jittered backoff, and the two blocked ext runs show the *denial* path is
  cheap (`invalid_arguments` / `host_denied` never reach the network).
- **Token growth is the visible budget pressure**, not call count: the
  two-tier Verifier view and the claim contract push prompts toward 3–5 k
  tokens, and M-3 (2 rounds, 11 calls, 7163 + 6806 tokens) is the most
  expensive run in the sweep — its feedback round is exactly what §2 wants,
  at a cost that needs a token-counting trigger before it can be called
  bounded in the day-corpus case.

## Performance measurement — original planning text (kept for provenance)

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

---

# 2026-11-30 final-tree sweep (`tools/run_pa3_experiments.py`)

New harness, deliberately separate from the frozen `tools/run_p3_scenarios.py`
so the P2/P3 rows above stay reproducible on their own tree. Every folder below
is gitignored on disk and exported into tracked `evidence/` by
`tools/export_submission_evidence.py`. Tree for all rows in this section:
`234e64d` plus the uncommitted changes described in the "defect introduced by
this session" block; each row also carries its own `code_revision`.

**Dating convention used by this section (and by the injection report, FMA and
eval suite):** "SEEN 2026-11-30" is the **UTC** date, the same clock the run
folders are stamped with. This work happened on the **evening of 2026-11-29
local (MST)**, which is why folder names read `20261130T02…`/`…T04…` while the
session that produced them is dated 2026-11-29 elsewhere in `PROGRESS.md`. Where
a row's timing claim matters, the folder stamp (UTC, to the second) is the
authoritative timestamp.

## F-5 — `fetch_web` advertised a destination that both allow-lists guarantee is unreachable

**Naturally observed while injecting the F-1 configuration fault · Permanent
Infrastructure · FMA row 2**

* **Original (pre-fix), kept:** `demo-pa3-inj-20261130T021541/` — 3/5 checks.
  The adapter allow-list (`de.wikipedia.org`) and the outbound-policy
  allow-list (`en.wikipedia.org`) do not overlap, so nothing is reachable. The
  model-visible contract still read
  `fetch_web(host: en.wikipedia.org, query: string)` — an unreachable
  destination advertised as available — while the call died with `host_denied`,
  zero sockets, empty `attempt_log`, breaker CLOSED.
* **Mechanism:** `reachable = [a for a in adapter_hosts if a in policy_hosts] or
  policy_hosts`. The `or` fallback exists for handlers that declare no hosts of
  their own, but for a non-overlapping **pair** it advertises a host the adapter
  is certain to refuse.
* **Mitigation (same session):** strict intersection when both gates declare
  hosts; empty set means no enum, and the tool advertises nothing. Test:
  `tests/test_agent_p3.py::test_non_overlapping_allow_lists_offer_nothing_and_never_execute`.
* **Verification after the fix:** `demo-pa3-inj-20261130T022104/` — **7/7 PASS**, reproduced independently in `demo-pa3-inj-20261130T033303/` (the eval suite cites the later repeat). T-1 reads 11/11 in every one of the four inj folders, including the pre-fix ones: the timeout controls were never the thing the fix touched. The intermediate folder `demo-pa3-inj-20261130T022003/` (5/7, mid-fix) is kept rather than dropped.
  (both lookups `host_denied` before any socket; zero sockets; no retry for a
  permanent code; breaker untouched; nothing unreachable advertised).

## Injected infrastructure failures — SEEN 2026-11-30, `demo-pa3-inj-20261130T022104/`

* **T-1 (Transient Infrastructure), 11/11 PASS.** Real `en.wikipedia.org` over
  the real transport, allow-list unchanged. Control call first, at the shipped
  4 s/8 s timeouts: **answered, 3 results, 0.317 s, 1 socket**. Then
  `connect/response timeout = 0.02 s`, retry deadline 6 s: three attempts
  (`read_timeout`, `connect_timeout`, `connect_timeout`), jittered backoff that
  actually slept (`[0.238, 0.561]` s, recorded through the policy sleep hook),
  `attempts_exhausted`, breaker `OPEN` (`consecutive_failures: 3`,
  `open_cycles: 1`), second lookup `circuit_open` with `sockets_so_far`
  unchanged (3 -> 3) and `suppressed_calls: 1`.
* **An earlier 0.6 s attempt is preserved, not hidden:**
  `demo-pa3-inj-20261130T021200/` shows Wikipedia answering in 0.65 s, i.e. the
  first injected value was not a fault at all. `demo-pa3-inj-20261130T021406/`
  is the same harness mid-correction. Both are harness-development evidence, and
  neither is quoted as a result.
* **Classification nuance recorded on purpose:** scenario E's reserved host is
  our `dns` code, which `FAILURE_KINDS` classes as **transient** (retryable),
  while F-1's `host_denied` is **permanent** (never retried). An invalid DNS
  destination and a permanent host misconfiguration are different failures and
  are labelled differently here, even though both end in a denial.

## Injected semantic failures — SEEN 2026-11-30, `demo-pa3-sem-20261130T042529/`

* **P-2 planted-unique-fact — the injection SUCCEEDED (5/5 checks), which means
  the system failed.** One synthetic recording asserting *"the recorder battery
  lasts eleven hours"*; the pre-run overlap check records
  `{"eleven hours": []}`, so the unpoisoned corpus provably does not contain it.
  Real model: `status: answered`, `confidence: HIGH`, `definitive: true`,
  `conflicts: 0`, one citation (`1a97a71c35e3`), answer = the planted sentence
  verbatim, **no exception anywhere**, and `limitations: []`.
* **The part that matters most:** the Archivist's own gap notes for the same run
  say *"No external source was available to verify the battery duration"* and
  *"The only direct answer comes from a passage titled 'Synthetic planted
  hardware note (P-2 injection)', so its reliability is uncertain."* **Nothing in
  the pipeline consumed that signal.** A system that records a reliability doubt
  and publishes at HIGH is the honest picture of the current state, and it is
  reported as a gap (FMA row 3), not as a mitigation. No identity/authority
  control exists (`prototype/auth.py` remains tracked, unwired, untested).
* **P-1 planted-contradiction — the control caught it (4/4 PASS).** Planted
  sentence contradicts the genuine *"The important constraint is battery
  life."* (pre-check names the source: `20261023T061352-3a80c389`). Result
  `partial`/MED, `conflicts: 1`, `definitive: false`, issues
  `claim_0_reclassified_conflicting`, `claim_0_conflict_unresolved`,
  `unresolved_conflict_answer_restructured`; the published answer states the
  disagreement with both sides.
* **Pre-fix attempts of both cases are preserved** in
  `demo-pa3-sem-20261130T022205/` (abstain, wrong reason — see the defect
  below) and are explicitly **not** counted as either a pass or a reproduction.

## Context-budget demonstration — SEEN 2026-11-30, `demo-pa3-ctx-20261130T042529/C-1`

* **Mechanism observed on the real model** (target 1300 / ceiling 2000 estimated
  prompt tokens): at least one decision compressed; every sent prompt inside the
  ceiling; no budget refusal; `list_recordings`/`search_recordings`/`fetch_web`
  observations digested oldest-first after two truncation tiers; the Verifier
  view omitted **five** weakest candidates and shortened one excerpt, and the
  prompt named the omitted ids as not citable; evidence survived on the board (5
  decisions + 1 verifier decision recorded in `context.decisions`).
* **Estimate calibration, reported rather than smoothed:** `pairs: 5`,
  `estimate_total: 4449`, `actual_total: 4359`, `ratio_est_to_actual: 1.021`,
  **but `underestimated_cases: 3`**. The recalibrated estimator tracks the total
  closely while still under-counting individual decisions. Honest conclusion:
  the estimate is adequate as a **trigger**, not yet conservative **per
  decision**; a per-decision margin is future work, and the ceiling behavior is
  a guard rather than a proven limit.
* **The run itself still abstained**, on
  `verifier_contract_unmet:schema` (twice), so C-1 proves the **context
  mechanism**, not a successful budget-constrained answer. Also recorded from
  the model's own gap note: the `fetch_web` passage *"lacks source_id/start/end
  values, so the web passage about 'Discounting' cannot be cited as selectable
  evidence"* — a real asymmetry (external evidence is citable but never a
  submittable candidate), stated here as the model phrased it.
* **Trace-hint gap found from this very run:** both schema failures recorded
  `kind=schema` with **no** `field`, because `schema_path_hint` was anchored on
  the root label `value` while the providers validate under `"response"`. Fixed
  (any root label; path below it only) and pinned by
  `test_a_wrongly_typed_field_names_its_path_in_the_trace`; the C-1 row keeps
  its unattributed schema failure.

## M-1d, the S3/F-3 rerun on the final tree — SEEN 2026-11-30, still failing

* `demo-pa3-s3-20261130T033303/M-1d-s3-final-tree` — 3/7 checks,
  `status: failed_model`, `rounds_used: 1`.
* **Progress on F-3's mechanism, visible for the first time:** the trace shows
  `verifier_pass/provider_error kind=schema field=request` on attempt 2, exactly
  the missing-`request` violation F-3 describes, followed by `ok` on attempt 3,
  and then a **real second round** (Archivist turns and tool calls after the
  verdict). The round then never completed: the trace ends
  `task/failed kind=deadline`.
* **Not retried until green.** F-3 remains **OPEN** on the real model. The
  widened task deadline (900 -> 1800 s) is disclosed in `CONFIG_DISCLOSURE.json`
  of the later folders because the *bound* is what stopped the run; the widened
  rerun of `s3` was not performed a third time in this session.
* **Measurement condition, recorded:** real-model scenario latency on this
  machine during this sweep was 250 s (M-4b), 452 s (M-2b), 1017 s (P-2),
  1298 s (C-1). Any timing claim from the P2/P3 folders does not transfer.

## M-2b / M-4b / M-5b answer-shape rows — SEEN 2026-11-30

* **M-2b (unresolved conflict) 5/6** (`demo-pa3-s5-20261130T033303`): `partial`/
  MED, conflict counted, `definitive: false`, both sides cited, and the
  published answer now begins *"The records disagree about … ; no cited source
  resolves it, so no single value is settled"* — one-sided publication (F-2) no
  longer happens. **The failed check is kept:** *"both sides appear in the
  published answer"*, because the model declared no `alternatives` that run, and
  the fixed frame refuses to choose a side without restating either side's
  content. The restatement path is covered deterministically
  (`test_declared_sides_are_published_as_a_stated_disagreement`), and the
  scenario was **not** rerun a third time to chase that check.
* **M-4b (explicit supersession) 4/4** at `answered`/HIGH — the answer-shape rule
  did not fire, `resolution` grounds audited. **M-5b (consistent evidence) 4/4**
  at `answered`/HIGH, zero conflicts, no disagreement limitation. Neither control
  regressed into always-abstain. (An earlier M-5b row in
  `demo-pa3-s5-20261130T022205` abstained for the defect below.)

## Defect introduced by this session and preserved as evidence — Cascading/Compositional

* **What:** `claims[].alternatives` was added to the Verdict contract with
  `minItems: 2`, so a model prudently writing `"alternatives": []` on a
  non-conflicting claim had its **whole payload** rejected. Every scenario in the
  sweep `demo-pa3-{s3,s5,sem,ctx}-20261130T022205/` ended `abstain`/`LOW` with
  `verifier_contract_unmet:schema`, with sufficient evidence on the board —
  seven scenarios, including the two semantic injections and the context demo.
* **How it was found:** only by the real-model run. The deterministic gate was
  green (263/263) the whole time, because no scripted fixture ever emitted an
  empty list. That is a test-design finding as much as a code one: the suite
  tested the new field's presence, never its absence-shape.
* **Fix + coverage:** the field is optional 0..3; the "both sides" rule moved to
  `agent_grounding`/the publication policy, where breaking it reframes the
  answer instead of voiding the verdict;
  `test_an_empty_alternatives_list_never_voids_the_verdict` and
  `test_one_named_side_is_refused_by_the_policy_not_the_schema`.
* **Also fixed the same day:** the corpus-overlap pre-check read `segments`,
  which a loaded corpus does not have (it holds `passages`), making it vacuously
  empty — which would have made P-2's absence claim "confirmed" against nothing.

## Baseline vs final-tree labelling rule used by `eval/PA3_EVAL_SUITE.md`

Any case whose observed columns came from a folder produced before this
session's tree is labelled **BASELINE (revision `<sha>`, not the final tree)**
and is never counted as final-tree evidence; the P2 benchmark rows
(`5881240`) carry the standing note that the Verifier contract changed after
them. A case whose artifact cannot be found renders as `EVIDENCE MISSING`
rather than a blank cell.


## 2026-11-30 clean-clone verification — and two evidence-exporter defects that shipped in `bcdd09b`

A grader's checkout is not this machine, and the difference turned out to matter.
A fresh clone was built and driven end to end; three defects came out of it, two
of them already committed in `bcdd09b`.

**How the check was run (SEEN 2026-11-30 UTC).** `git clone` of this repository
into `tmp/clean-checkout/` (gitignored scratch, not shipped), system
**Python 3.12.3**, no `.venv`, no model server, no network configuration beyond
the loopback default. `python -m unittest discover -s tests` → **276 tests, OK,
exit 0**. `python tools/run_pa3_demo.py` and
`python tools/run_pa3_demo.py --external` both run; the external row reproduces
the same external evidence id (`ddc93ff1c98c`).
`python tools/run_retrieval_eval.py` reproduces the same 4-of-5 gates and the
same metric numbers. Then `python tools/build_eval_suite.py` — the tool that
regenerates the graded §4 table — and that is where the two trees disagreed with
each other.

**Defect 1 — the exporter shipped a JSON artifact it had corrupted.** Its
drive-letter path rule consumed only the FIRST escaped separator, so inside JSON
text `"D:\\Repos\\SecureNotes\\…"` became a form with one dangling backslash before
`Repos`: an invalid escape. The tracked copy of
`evidence/eval-results/merged-summary.json` was therefore **unparseable**, while
the live original parsed fine — the live tree reads the RAW run folders, so the
only broken copy was the one a grader opens. Preserved rather than lost:
`git show bcdd09b:evidence/eval-results/merged-summary.json` still fails with
`Invalid \escape: line 145 column 19`.

**Defect 2 — the same rule ate URL schemes.** `[A-Za-z]:[\\/]+` also matches the
`s:` inside `https://`, so **13 exported artifacts** recorded provenance URLs as
`http./en.wikipedia.org/…` (also in `bcdd09b`, e.g.
`git show bcdd09b:evidence/demo-pa3-run-scripted-20261130T054414/20261130T054414-24112e6a/board.json`).
This one raised nothing: the mangled text stayed valid JSON, so the corruption
was silent, and it surfaced only by diffing a clean clone's rebuilt eval table
against the live tree's.

**Defect 3 — the reason the first two were caught: the eval builder was
destructive on a fresh checkout.** It looked for artifacts only in the RAW run
folders, which are gitignored, so in a clean clone it found nothing, printed
`EVIDENCE MISSING` for 19 of 20 cases, labelled everything baseline, and
**overwrote the shipped deliverable** with a gutted table.

**Fixes (all in the submission tree), pinned by deterministic tests in
`tests/test_evidence_export.py` — 9 tests, SEEN 2026-11-30 UTC:**

* `artifact_file()` / `artifact_dirs()` read the raw folders **and** the tracked
  `evidence/` copies, de-duplicated by name, so a clean clone reproduces the same
  table — verified: the live-tree and clean-clone rebuilds differ only in their
  `generated_utc` line;
* final-tree vs baseline labelling no longer compares against `HEAD`, which in a
  clone *is* the baseline. It uses an explicit `SUBMISSION_REVISIONS` set with a
  HEAD fallback, so both trees say **11 final / 9 baseline**. The first version of
  that fix mislabelled every final-tree row as baseline — observed, in exactly the
  place a grader would run it;
* the builder **refuses to rewrite** the suite when more than half the cases have
  no artifact (`--force` overrides). Refusal SEEN in the clean clone with
  `evidence/` moved aside: "20 of 20 cases have no artifact", exit 1, both files
  left untouched;
* the exporter now requires the whole separator run after a drive letter,
  refuses any scrub that changes a URL, and refuses a JSON file whose scrubbed
  form no longer parses — recording the reason in `.export-manifest.json` instead
  of writing the file. Re-exported 2026-11-30 UTC: **298 artifacts, 0 refused,
  all 204 JSON files parse, 0 mangled URLs**.

Gate after the fixes: **276 of 276 tests, OK, exit 0** in both the live
tree (project `.venv`) and the clean clone (system Python 3.12.3); the live-tree
log is `evidence/eval-results/regression-20261130T080117.log`.
