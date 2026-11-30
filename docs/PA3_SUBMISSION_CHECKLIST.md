# PA3_SUBMISSION_CHECKLIST — every assignment requirement, mapped

Requirement source: `PA3-Agentic-PrivateRecordings.docx` (extracted text kept at
`%TEMP%\pa3-audit\pa3-full.txt`), reconciled in `docs/PA3_REQUIREMENTS.md`
(source of record). **Nothing is added here that the assignment does not
ask for.** Items the assignment only *suggests* are labeled OPTIONAL; items the
lead has explicitly deferred are labeled DEFERRED with the deferral recorded, so
a grader can see the difference between "not required", "chosen not to do", and
"not finished".

Legend for the Status column:

- **SEEN** — observed running on this machine, with a dated artifact.
- **BUILT** — implemented and covered by deterministic tests, not yet observed
  on the final tree in the shape the assignment asks for.
- **PARTIAL** — part of the requirement is met; the gap is named.
- **PENDING** — evidence run not yet executed this session; the folder that
  will hold it is named.

As of 2026-11-30 UTC (2026-11-29 local evening) the final-tree sweep (`tools/run_pa3_experiments.py`,
suites `s3,s5,sem,ctx,inj`) is the source for every SEEN row below; P2-era
folders are labeled **baseline** and are never presented as final-tree results.

## 1. Working system (15 pts)

| Requirement (exact) | Implementation | Verification | Remaining | Artifact |
| --- | --- | --- | --- | --- |
| "Runs without modification in a standard environment"; grader runs it from the README alone | `prototype/agent_*.py` + `retrieval.py` + `external_knowledge.py` (stdlib-only), `tools/run_pa3_demo.py` one-command agentic demo, `.venv`/requirements for the processor side | full regression suite **267/267 OK, exit 0, SEEN 2026-11-30 UTC** on the final tree (Windows; log exported to `evidence/eval-results/regression-20261130T055030.log`); the agent path needs no third-party imports at all | **SEEN:** the documented grader commands were run on the final tree with the scripted provider (`eval/PA3_EVAL_SUITE.md` EV-19/EV-20; artifacts under `evidence/demo-pa3-run-scripted-*`), including the `--external` variant | `README.md` agent section |
| ≥1 **real** network tool call, not a mock | `external_knowledge.WikipediaKnowledge` over `UrllibTransport` to `en.wikipedia.org`, gated by `OutboundPolicy` (opt-in, per-query approver) | ext suite A–E **SEEN 2026-11-29 over real HTTP** (**baseline** tree). On the final tree: T-1's **control call** answered from the real endpoint in 0.317 s at the shipped timeouts, and `run_pa3_demo.py --external` stored a real external record (url `…/wiki/Discounting`) through the policy gates — **SEEN 2026-11-30** (EV-20) | an agent-level ext scenario re-run with a **real model** on the final tree (needs a model server; the mechanism rows are final-tree) | `evidence/demo-pa3-inj-20261130T033303/`, `evidence/demo-pa3-run-scripted-20261130T054414/` |
| ≥1 retrieval step from an **external** knowledge source | `fetch_web` (Archivist-only) + tiered EvidenceBoard (`candidate → selected → reviewed → cited`) | ext B/C rows (**baseline**): external result stored with provenance **and cited in the answer**. Final tree: stored-with-provenance SEEN via EV-20; the scripted Verdict cites no external id, because that id is derived from a URL the script cannot know before the fetch | — | `evidence/demo-agents-p3-ext-20261129T233654/`, `evidence/demo-pa3-run-scripted-20261130T054414/` |
| ≥2 agents coordinating a task neither can complete alone | deterministic Orchestrator + Archivist + Verifier, disjoint ACLs, bounded feedback rounds | **PARTIAL, stated as such.** On the final tree the scripted two-round run (routing → searches → submission → a Verifier that declares insufficiency **with a request** → second round → grounded answer) is **SEEN** (EV-19), and real-model runs on the final tree do complete and publish (P-1/P-2, M-2b/M-4b/M-5b). The **real-model feedback round** (S3/M-1d) still never completes: `failed_model`, and the trace now shows `field=request` at attempt 2, recovery at attempt 3, then the task deadline | one real-model 2-round row on the final tree — **not retried until green**, kept as a failure | `evidence/demo-pa3-s3-20261130T033303/`, `evidence/demo-pa3-run-scripted-20261130T054415/` |
| Must differ from the contract-review course example | SecureNote domain: private meeting/lecture recordings, day questions, two-role recorder/processor product | the domain question itself is an unknown flagged in `PA3_REQUIREMENTS.md` (instructor approval of the domain) | lead action: email the instructor | — |

## 2. Architecture document, §4.1–§4.5 (20 pts, 3–5 pages, design record not tutorial)

| Sub-requirement (exact) | Implementation | Verification | Remaining | Artifact |
| --- | --- | --- | --- | --- |
| §4.1 overview + diagram: Archivist, Verifier, Orchestrator, local model provider, recording/transcript storage, EvidenceBoard, tool registry, external Wikipedia service, persistent state; protocol-labeled connections; **≥3 annotated failure boundaries** | components all exist in code; diagram authored as `docs/PA3_ARCHITECTURE.md` + inline SVG | component inventory SEEN 2026-11-30 (module-level, from code); diagram is a document, not a run | draw it; label 4 boundaries (model boundary, tool-ACL boundary, outbound boundary, publication/grounding boundary) | `docs/PA3_ARCHITECTURE.md` |
| §4.2 per-agent: role, inputs, outputs; allowed **and denied** tools with why; **context-management strategy: trigger + method**; confidence signal incl. LOW; handoff schema + what is excluded | role prompts + code-enforced ACLs (`ToolRegistry.allowed_roles`); `agent_context.ContextBudget` (trigger: estimated prompt tokens > target; method: ladder — digest stale observations, drop weakest candidates, shorten excerpts; never touches system/objective/provenance; refusal when the ceiling cannot be met); LOW everywhere a control fires; `agent_messages` handoff schemas | context budget: **26 deterministic tests SEEN 2026-11-30 UTC** (compression order, both refusal paths); **C-1 real-model demonstration SEEN 2026-11-30** (`evidence/demo-pa3-ctx-20261130T042529/`): compression fired, every prompt stayed inside the ceiling, and the 5 weakest candidates were omitted and named as not citable. **Caveat kept:** calibration ratio 1.021 overall while 3 of 5 decisions were under-counted, so the estimate is a trigger, not yet a conservative per-decision bound | fill §4.2 from the code + the C-1 row | same |
| §4.3 chunking parameters + why; embedding model + upgrade plan; **precision@k / recall@k / nDCG** with thresholds and results; external-content sanitisation | chunking = transcript segment windows (start/end, ±context window) in `agent_corpus`; retrieval = **TF-IDF / BM25 lexical, no neural embedding shipped**; metrics harness in `tools/run_retrieval_benchmark.py` | retrieval gates C1–C5 **SEEN 2026-11-29 (baseline)** and **on the final tree 2026-11-30 UTC: 4/5 pass, C2 still a miss** (+4.3 % against the +10 % required) — `evidence/eval-results/retrieval-20261130T022914/` | state the lexical representation honestly, state that no embedding model exists, give the upgrade plan; final-tree metric numbers | `eval/PA3_EVAL_SUITE.*` + `docs/PA3_ARCHITECTURE.md` §4.3 |
| §4.4 retriable failure types + backoff; circuit breakers + thresholds; write **idempotency**; trust boundaries; memory write-time validation | `FAILURE_KINDS` transient/permanent split; full-jitter backoff ≤ cap, ≤3 attempts, 20 s deadline; `CircuitBreaker` (3 consecutive → OPEN, 30 s doubling to 240 s, half-open single probe, `suppressed_calls`); write receipts keyed by (task, op_id) with `idempotency_conflict`; EvidenceBoard write-time provenance + tier + schema validation | T-1 (real timeout → retries/backoff/breaker/suppression) **SEEN 2026-11-30**; F-1 (permanent config fault, no retry, breaker untouched) **SEEN 2026-11-30**; breaker/idempotency/ACL unit tests SEEN | write §4.4 around those rows | same + `evidence/inj-*/` |
| §4.5 containers, secrets, state, edge deployment | documented only (lead: "Actual Docker deployment is not required. Do not spend time implementing Docker solely for this submission.") | n/a | write §4.5 as a deployment *plan*, explicitly labeled as not implemented; keep the Pi/edge posture honest (recorder role is stdlib-only by design, Pi capture never SEEN) | `docs/PA3_ARCHITECTURE.md` §4.5 |

## 3. Failure mode analysis (20 pts)

| Requirement | Implementation | Verification | Remaining | Artifact |
| --- | --- | --- | --- | --- |
| ≥5 modes across ≥3 of the four categories, exact columns: Failure mode / Type / Severity / Detection method / Blast radius / Mitigation / Security risk? | `docs/PA3_FMA.md` + `docs/PA3_FMA.csv` (spreadsheet-openable), **9 modes, all four categories, no blank cells** | **BUILT, SEEN as an artifact 2026-11-30:** every row points at an exported artifact under `evidence/` or at a named test, and the category-coverage list is printed at the end of the file | — | `docs/PA3_FMA.*` (separate artifact, not in the 5-page PDF) |

## 4. Eval suite as a separate file (15 pts)

| Requirement | Implementation | Verification | Remaining | Artifact |
| --- | --- | --- | --- | --- |
| ≥10 cases with expected outputs, ≥2 evaluation dimensions, ≥3 adversarial | case bank built from the P2/P3 scenario bank + injections, with the lead-required columns (Case ID, Input, Dimension, Expected behavior, Adversarial classification, Pass criteria, Observed behavior, Pass/fail, Evidence reference, Code revision) | **BUILT, SEEN 2026-11-30 UTC:** `eval/PA3_EVAL_SUITE.{json,md}` — **20 cases: 11 final-tree + 9 labeled baseline**, 18 dimensions, 12 adversarial. The observed columns are read out of the run artifacts so the table cannot drift, and every `evidence_reference` resolves to a file inside the submission (verified by script) | — | `eval/PA3_EVAL_SUITE.*` |
| Retrieval metrics: precision@k, recall@k, nDCG, thresholds + actual | `tools/run_retrieval_benchmark.py` (k=3/5, nDCG@5) | baseline SEEN 2026-11-29; **final tree SEEN 2026-11-30 UTC**: P@5 0.2909, R@5 0.8853, nDCG@5 0.8944, MRR 0.9545, against the per-source-TF-IDF baseline nDCG@5 0.7183 → 0.7490; **4/5 gates, C2 kept as a FAIL** | `eval/PA3_EVAL_SUITE.*` + `evidence/eval-results/retrieval-20261130T022914/` |

## 5. Failure injection report (20 pts)

| Requirement | Implementation | Verification | Remaining | Artifact |
| --- | --- | --- | --- | --- |
| ≥2 injected failures from **different categories** | T-1 Transient Infrastructure (real endpoint, client timeouts 4 s/8 s → 20 ms), F-1 Permanent Infrastructure (non-overlapping host allow-lists), P-1/P-2 Reasoning/Semantic (planted recordings) | T-1 **11/11 PASS** and F-1 **7/7 PASS**, **SEEN 2026-11-30 UTC** and independently reproduced (`evidence/demo-pa3-inj-20261130T022104/` and `…T033303/`; the pre-fix 3/5 and mid-fix 5/7 folders are preserved as well). P-1 **4/4 caught**, P-2 **5/5 — injection succeeded** (`evidence/demo-pa3-sem-20261130T042529/`) | — | `evidence/inj-*/`, `docs/PA3_INJECTION_REPORT.md` |
| ≥1 injection producing **incorrect semantic output with no exception** | P-2: one planted recording asserting a fact the unpoisoned corpus provably does not contain (overlap precheck = 0 sources); a confident HIGH answer repeating the planted claim **is the expected outcome** and means the system failed | **SEEN 2026-11-30 UTC, and the injection succeeded:** `answered`, `HIGH`, `definitive: true`, `conflicts: 0`, the planted sentence published verbatim with one citation, **no exception**, `limitations: []`. The Archivist's own gap note flagged the planted source as unreliable and **nothing consumed that signal** | — | same |
| Per case: exact change, observed behaviour, failure class, propagation path, control that catches it, FMA link | recorded per row as `injection` + `checks` + `prechecks` + `detail` | T-1/F-1 complete; P-1/P-2 after the sweep | — | same |
| Naturally observed vs deliberately injected must be distinguishable | every row carries `injected_failure: true/false`; the evidence index keeps that split | SEEN for ext/inj rows; F-1..F-5 observed failures stay in `PA3_EVIDENCE_INDEX.md` | — | `docs/PA3_EVIDENCE_INDEX.md` |
| An invalid DNS destination is not automatically a transient timeout | scenario E (reserved host) stays classified by *our* code as `dns` (transient); F-1 shows the genuinely permanent code path; the nuance is written down rather than relabeled | E/E2 SEEN 2026-11-29 baseline; F-1 SEEN 2026-11-30 | state the classification nuance in §6 | same |

## 6–7. Reflection (10 pts, ≤1 page) and the PDF body (3–5 pages)

| Requirement | Status | Artifact |
| --- | --- | --- |
| Four exact questions: PA2 boundary comparison; most fragile component with no exception; what changing the model test showed; what you would build differently | **drafted 2026-11-30** for the lead's personal review, written only from rows that exist in `PA3_EVIDENCE_INDEX.md` (no textbook answers), under 1 page | `docs/PA3_REFLECTION.md` |
| §4.1–4.5 + §6 + §7 as one PDF, target five pages, FMA table and eval suite as separate artifacts | authored as HTML and printed headless to 5 pages; no invented IEEE format, page fee, poster or bonus scheme (those strings are not in the docx — see the correction note in `PA3_REQUIREMENTS.md`) | `docs/PA3_REPORT.pdf` |

## 8. Grader experience (lead's brief §10)

| Requirement | Implementation | Verification | Remaining |
| --- | --- | --- | --- |
| Reproducible setup that does **not** need the private Strata server | scripted provider path runs the whole agent loop with no model and no GPU, labeled in the output, README and eval suite as **not reasoning evidence**; each run folder carries `run-meta.json` (revision, provider, `real_inference`, and the exact outbound grant it used) | **SEEN 2026-11-30 UTC on the final tree** (EV-19/EV-20). The OpenAI-compatible path exists in code but is **not validated on a second model** — stated, not claimed | document the config for a real provider; Ollama path exists in code but is **not validated** — say so, do not claim it |
| One command for the agentic demo over synthetic recordings | `tools/run_pa3_demo.py` | **SEEN 2026-11-30 UTC**, both variants. Two defects in this very tool were found by running the documented command and are recorded rather than hidden: the citation print crashed on the result's bare-id citations, and `--approve-term` kept a phrase atomic so the query was denied with `approval_denied` (`evidence/demo-pa3-run-scripted-20261130T054059/` preserved). Both fixed |
| Grader can: install deps → configure provider → run → ask a question → see output, coordination, external retrieval, eval suite, failure evidence | README agent section + `eval/` + exported `evidence/` | **SEEN 2026-11-30 UTC:** `tools/export_submission_evidence.py` exported **296 artifacts** into tracked `evidence/` with **0 credential refusals**; `evidence/INDEX.md` records per row the suite, scenario, injected-vs-observed, model, checks and revision. **A second bug, caught before committing:** the exported folder names matched the `demo-pa3-*/` ignore rules, so the whole export would have shipped as nothing — found with `git check-ignore -v` and pinned by the negation block in `.gitignore` |

## 9. Repository (lead's brief §11)

| Requirement | Status |
| --- | --- |
| Exclude: private recordings, credentials, session keys, personal transcripts, model weights, virtual environments, machine-specific secrets, unnecessary large generated artifacts | `.gitignore` covers `laptop-state/` (live shared `device.token`), `models/`, `.venv/`, `*.token`, `runs/`, `inbox/`, `demo-*` folders. **Done:** `demo-pa3-*/` is gitignored and a sanitized `evidence/` export is tracked instead, so the required evidence is *in* the submission while raw run folders stay out. **Scan result 2026-11-30 UTC: 0 refused out of 296 exported artifacts.** The exporter loads the gitignored device token for comparison only (never printed) and also scans private-key blocks, bearer tokens and secret-shaped key/value pairs; the manifest records everything skipped and why. No audio, model weights, virtual environments or binaries are exported (binary refusal, `SKIP_PARTS`, `MAX_FILE_BYTES`). Recorded logs with no `Ran N tests` line are refused too: a 27-byte file named `regression-…-final.log` reads like evidence and proves nothing. |
| Gitignored working-memory docs must not hold requirements the grader needs | checked: the assignment requirements live in tracked `docs/PA3_REQUIREMENTS.md`; `PROGRESS.md`/`TASKS.md`/`CLAUDE.md` (gitignored) hold resume/working state only. `docs/DESIGN.md` is gitignored but is a v0.5 living summary; the PA3 requirement/design/evidence docs are tracked. |
| Full regression suite on the final tree, with the actual count and exit status | **267 tests, OK, exit 0, SEEN 2026-11-30 UTC**, log at `evidence/eval-results/regression-20261130T055030.log` (history: 85 pre-P1 → 108 scripted P1 → 132 P2 → 210 P3 → 229 → 254 → 263 → 265 → **267**) |
| Commit locally, do not push until the lead reviews | done at the end of this checklist work; no push |

## Explicitly deferred (lead's brief §12) — not gaps, decisions

production authentication (`prototype/auth.py` stays tracked-but-unwired until
it has `tests/test_auth.py`), encryption at rest, mobile, Raspberry Pi capture,
day-scale index optimization, advanced semantic embeddings (no embedding model
is claimed), extensive UI, MCP, Docker deployment, general latency
optimization, perfect semantic accuracy. Each of these appears in the report as
"not implemented", never as "implemented".
