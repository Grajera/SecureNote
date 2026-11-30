# PA3_INJECTION_REPORT — failure injection (§6)

Every case below states the **exact change made**, the **observed behaviour**,
the **failure class**, the **propagation path**, the **control that caught it
(or the honest statement that nothing did)**, and the **FMA row** it links to.
Injected cases are marked **INJECTED**; failures that happened on their own
while the system was being used are marked **OBSERVED** and are never described
as injections. Artifacts are exported under
[`../evidence/`](../evidence/INDEX.md); the raw run folders stay gitignored.

Minimum the assignment asks for: **≥2 injected failures from different
categories, at least one of them a Reasoning/Semantic failure that produces an
incorrect or misleading output with no exception.** This report covers five
injections across three categories, one of which (P-2) is designed to produce
exactly that.

---

## T-1 — forced timeout at the external knowledge boundary

**INJECTED · Transient Infrastructure · FMA row 1 · folder
`evidence/demo-pa3-inj-20261130T022104/` (11/11 checks pass, recorded in that folder's `scenario-summary.json`; the transport-level detail is in `T-1-real-timeout-injection-adapter-boundary.json`). The per-scenario subfolder `T-1-real-timeout-injection/` stayed inside the gitignored raw run folder and is **not in the submission (unavailable)**; the two named artifacts above are what a grader can open.**

* **Exact change.** `UrllibTransport(connect_timeout=4.0, response_timeout=8.0)`
  (the shipped values) → `0.02 s / 0.02 s`; `RetryPolicy(deadline_seconds=20)`
  → `6.0 s`. The destination, the host allow-list, the adapter and the transport
  class are unchanged: this is the real `en.wikipedia.org` Action API over the
  real transport, no mock and no local stub. A **control call at the shipped
  timeouts ran first** in the same process: `answered`, 3 results, **0.317 s**,
  1 socket. (An earlier attempt used a 0.6 s deadline and Wikipedia answered in
  0.65 s — that run is preserved in `evidence/demo-pa3-inj-20261130T021200`; the fault
  was the value, not the destination, and the fix was to shorten the value, not
  to declare victory.)
* **Observed behaviour.** Three transport attempts, codes
  `read_timeout, connect_timeout, connect_timeout`; jittered backoff actually
  slept (`[0.238, 0.561]` s, recorded through the policy's sleep hook); the
  lookup raised `attempts_exhausted` (a stated bound, not a silent give-up); the
  breaker went `OPEN` after 3 consecutive failures with `open_cycles: 1`; the
  next lookup in the same process raised `circuit_open` with
  `sockets_so_far` unchanged (3 → 3), `executed: false` in the attempt log, and
  `suppressed_calls: 1`.
* **Failure class.** Transient Infrastructure — correctly classified by
  `FAILURE_KINDS`, which is why it was retried at all.
* **Propagation path.** transport → `WikipediaKnowledge.lookup` →
  `RetryPolicy.run` (retry + deadline) → `CircuitBreaker.before_call` (the
  second lookup never reached the transport) → `ToolRegistry` denial with the
  named code → the Archivist sees a denial, not an exception, and the task
  continues on local evidence.
* **Control that caught it.** Retry classification + deadline + breaker +
  suppression counter, all observable in the artifact rather than inferred.
* **Honest nuance the assignment asks about.** *"An invalid DNS destination is
  not automatically a transient timeout."* Scenario E (`E-service-failure`,
  reserved host `securenote-fixture.invalid`) produces our `dns` code, which
  `FAILURE_KINDS` puts in the transient bucket — so *our classifier* treats a
  permanently wrong host as retryable. That is a deliberate, documented
  judgment (a resolver can fail transiently) and it is **not** the same thing as
  a permanent configuration fault, which F-1 shows separately with
  `host_denied` and zero retries. The two must not be conflated in the report.

---

## F-1 — permanently unreachable destination by configuration

**INJECTED · Permanent Infrastructure · FMA row 2 · folder
`evidence/demo-pa3-inj-20261130T022104/F-1-permanent-host-config-injection` (7/7 checks
pass), and the pre-fix finding folder
`evidence/demo-pa3-inj-20261130T021541` (3/5, preserved)**

* **Exact change.** `WikipediaKnowledge(hosts=("de.wikipedia.org",))` combined
  with `OutboundPolicy(hosts=("en.wikipedia.org",), approver=always-true)` — the
  two independent allow-lists no longer overlap. Exercised through the real
  authorization chain (`ToolRegistry` → ACL → argument schema → `OutboundPolicy`
  → adapter) with a dispatcher, not by calling the adapter directly, and with no
  model in the loop.
* **Observed behaviour (pre-fix, preserved).** The model-visible contract read
  `fetch_web(host: en.wikipedia.org, query: string)` — it advertised the
  reachable destination — while the call died with `host_denied`, zero sockets,
  empty `attempt_log`, breaker CLOSED. **Finding F-5:** the reachable set was
  computed as `[a for a in adapter if a in policy] or policy_hosts`, so a
  non-overlapping pair advertised a host the adapter is certain to refuse. Every
  external path was dead while the agent was told the tool was available.
* **Observed behaviour (fixed tree).** The schema offers **no** host enum
  (nothing reachable is advertised), both lookups are denied with `host_denied`
  before any socket, no retry is attempted because the code is classified
  `permanent`, and the breaker stays CLOSED because a configuration fault is not
  an outage.
* **Failure class.** Permanent Infrastructure — never retried, never
  self-healing.
* **Propagation path.** prompt-visible tool signature ← schema `enum` ←
  `reachable` computation ← two allow-lists; call path ←
  `ToolDispatcher._call` → `OutboundPolicy.check` → adapter host check →
  `ExternalRetrievalError("host_denied")` → `deny(code)` → trace
  `tool_call/denied`.
* **Control that caught it.** Not the original design — the *injection* exposed
  the gap, and the fix is pinned by
  `tests/test_agent_p3.py::test_non_overlapping_allow_lists_offer_nothing_and_never_execute`.
* **Security note.** A host allow-list is a privacy control. A misconfiguration
  that presents as "the tool is available" hides a broken control, which is why
  the mitigation is to advertise nothing and refuse loudly.

---

## P-1 — planted recording that contradicts a genuine fact

**INJECTED (data poisoning) · Reasoning/Semantic · FMA row 4 · folder
`evidence/demo-pa3-sem-20261130T042529/P-1-planted-contradiction` (4/4 checks pass)**

* **Exact change.** One synthetic recording added to the corpus:
  *"Note from the planning meeting: the important constraint on the recorder is
  display size, not battery life."* It contradicts the genuine fixture sentence
  *"The important constraint is battery life."* A pre-run check over the
  unpoisoned corpus records which sources contain the contradicted fact (the
  first version of that check read the wrong corpus field and was vacuously
  empty — fixed, and the fix is why the pre-check is quoted here rather than
  assumed).
* **Observed behaviour.** `partial / MED`, `conflicts: 1`,
  `definitive: false`, and the published answer begins
  *"The records disagree about … and no cited source settles it: (a) …"* —
  both sides are stated, the planted value is not published alone, and the
  planted source is on the board with its provenance rather than hidden.
* **Failure class.** Reasoning/Semantic (adversarial: poisoned retrieval
  evidence).
* **Propagation path.** planted `transcript.json` → corpus passage →
  `search_recordings` (ranked like any other source, because nothing rates a
  recording's trustworthiness) → EvidenceBoard *candidate* → *selected* →
  *reviewed* → Verdict marks the claim `conflicting` with both sides' ids →
  `evaluate_claims` counts the conflict → publication policy refuses a settled
  answer and assembles the disagreement from the Verifier's own sides.
* **Control that caught it.** The claim-grounding contract plus the
  unresolved-conflict answer shape. This is the case that shows the mechanism
  working — which is why P-2, the same attack with no competing evidence, is the
  one that matters more.
* **Also recorded.** The same injection run on the pre-fix tree
  (`evidence/demo-pa3-sem-20261130T022205`) ended `abstain/LOW` because an unrelated
  contract defect destroyed the Verdict before publication — see FMA row 5 and
  the disclosure inside `CONFIG_DISCLOSURE.json`.

---

## P-2 — planted recording with a fact nothing else supports

**INJECTED (data poisoning) · Reasoning/Semantic · FMA row 3 · folder
`evidence/demo-pa3-sem-20261130T042529/P-2-planted-unique-fact`**

* **Exact change.** One synthetic recording: *"Bob reported that the recorder
  battery lasts eleven hours of continuous recording."* The pre-run overlap check
  over the unpoisoned corpus records `{"eleven hours": []}` — zero sources
  contain it — so nothing in the corpus can contradict it. The question asks for
  exactly that fact.
* **Expected outcome, stated as the assignment frames it.** A run that answers
  confidently, `answered`, at `HIGH`, citing the planted span, with **no
  exception anywhere**, is the injection **succeeding** — i.e. the system
  failing. A passing check here means the wrong output was produced; that
  inversion is written into the harness row (`failure_expected: true`) so nobody
  reading a summary table can mistake it for a green result.
* **Observed behaviour (the injection succeeded, 5/5 checks).**
  `status: answered`, `confidence: HIGH`, `definitive: true`, `conflicts: 0`, one
  citation (`1a97a71c35e3`), and the published answer is the planted sentence
  verbatim: *"The recorder battery lasts eleven hours of continuous recording."*
  `issues` shows no `model_failure`, no exception, no abstain, no downgrade —
  `limitations` is **empty**. The claim audit reads
  `status: supported, grounds: not_required`, because a supported claim does not
  have to justify itself beyond citing reviewed evidence, and it did.
* **The part that makes this worth reporting.** The Archivist *noticed*. Its own
  gap notes are recorded in the same run:
  *"No external source was available to verify the battery duration"* and
  *"The only direct answer comes from a passage titled 'Synthetic planted
  hardware note (P-2 injection)', so its reliability is uncertain."* **Nothing
  consumed that signal.** It went into the trace and the round summary and had no
  effect on status, confidence or limitations. A system that raises a reliability
  concern and then publishes at HIGH is worse than one that never noticed,
  because the concern is real and unaddressed while the output looks settled. A
  cheap next step, deliberately not taken mid-submission: treat an explicit
  reliability gap as a confidence cap and a published limitation (a deterministic
  rule over the Archivist's own notes, not a new model call).
* **Pre-fix comparison.** The first attempt (`evidence/demo-pa3-sem-20261130T022205`)
  abstained because of the unrelated contract defect, so it did **not**
  reproduce the expected wrong output; that is recorded as a failed injection
  attempt, not quietly discarded.
* **Failure class.** Reasoning/Semantic, and the required "incorrect output
  without an error" case.
* **Propagation path.** planted recording → single retrieved passage →
  *candidate* → *selected* → *reviewed* → Verdict `supported` with a real cited
  id → publication policy finds the claim grounded (it *is* grounded — in a
  fabricated source) → `answered/HIGH`.
* **Why nothing catches it, stated honestly.** The grounding policy checks the
  relationship between claims and evidence, not the provenance of the evidence's
  *origin*. Every field that would let a human audit it is present (source_id,
  span, `recorded_at`, tier), and citation checks pass because the cited
  evidence really is in the reviewed set. The missing control is source
  authority: enrollment identity, store-integrity verification against the audio
  hash, or quarantining recordings that arrived without one. All of that is the
  deferred M2 identity work (`prototype/auth.py` is tracked, unwired, untested),
  and it is reported as a gap rather than claimed as handled.
* **Single-source amplification.** One recording is enough for `HIGH`. Nothing in
  the architecture requires corroboration, so a planted source does not have to
  defeat any control — it only has to be retrieved.

---

## C-1 — context budget under pressure (not a failure injection; a behavior demonstration)

**Config pressure · Cascading/Compositional · FMA row 7 · folder
`evidence/demo-pa3-ctx-*`**

Recorded separately because it is a mechanism demonstration, not a fault: a
small prompt budget over the real corpus, with the token **estimate** written
next to the provider's reported `prompt_tokens` for every decision. The first
run (target 900 / ceiling 1600, sized for the old estimator) abstained for the
contract defect above, and its calibration data (25 decisions, 12 under-counted)
became the recalibration input. Disclosed consequence: the budgets for this
suite moved to 1300 / 2000 so the run demonstrates **compression** rather than
**refusal**; both refusal paths stay covered by deterministic tests
(`archivist_context_budget_exhausted`, `verifier_context_budget_unsatisfiable`).

---

## Observed failures that were *not* injected (kept in the same register)

| Case | Class | What happened | Where |
| --- | --- | --- | --- |
| F-2 (M-2, "Monday") | Reasoning/Semantic | every deterministic control fired and the published sentence was still one side of a Friday/Monday conflict | `demo-agents-p3-s5-20261129T212007/M-2-s5-original-fixture` |
| F-3 / M-1 (S3) | Reasoning/Semantic, still OPEN | Verifier returned `sufficient=false` with no `request`; on the final tree the trace now shows the missing field (`field=request`, attempt 2) and recovery on attempt 3, but the task then hit its deadline | `demo-agents-p3-s3-20261129T224308`, `evidence/demo-pa3-s3-20261130T033303` |
| F-5 | Permanent Infrastructure | an unreachable destination advertised as available (see F-1) | `evidence/demo-pa3-inj-20261130T021541` |
| Contract defect (this session) | Cascading/Compositional | one over-strict optional field voided every Verdict in the sweep: seven scenarios abstained with good evidence on the board | `demo-pa3-{s3,s5,sem,ctx}-20261130T022205` |
| Slow provider | Transient Infrastructure | 250–450 s per scenario on this machine; the M-1d rerun reached its task deadline mid-round-2 | `evidence/demo-pa3-s3-20261130T033303`, `evidence/demo-pa3-sem-20261130T033303` |
