# PA3_DESIGN record §4.1–§4.5 — the agentic layer, as built

Design record, not a tutorial. Everything here describes code that exists in
this repository, with the file named; where something is **not** implemented it
says so. Diagram: [`DIAGRAM_PA3.svg`](DIAGRAM_PA3.svg) (components, protocol
labels, four annotated failure boundaries). Requirement wording:
[`PA3_REQUIREMENTS.md`](PA3_REQUIREMENTS.md). What has actually been observed
versus built: [`PA3_EVIDENCE_INDEX.md`](PA3_EVIDENCE_INDEX.md).

## 4.1 System overview

SecureNote already had two roles: a **recorder** (`start.py`, `device.py`,
standard library only, designed for a Pi-class machine) that spools audio and
uploads it to a **processor** (`laptop.py`) that FFmpeg-decodes, transcribes
with faster-whisper `base.en`, and stores `runs/<id>/transcript.json`. PA3 adds
an agent plane on top of that store, in-process, on the processor side:

* a **deterministic Orchestrator** (`prototype/agent_orchestrator.py`) that
  plans, bounds and audits;
* two model-driven agents, **Archivist** and **Verifier**
  (`prototype/agent_roles.py`), with code-enforced disjoint tool permissions;
* a **versioned EvidenceBoard** (`prototype/agent_evidence.py`) with four tiers:
  candidate / selected / reviewed / cited;
* a **tool registry** with an ACL, attempt gate, budgets and write receipts
  (`prototype/agent_tools.py`);
* **cross-recording local retrieval** (`prototype/retrieval.py`,
  `prototype/agent_corpus.py`) over the existing transcripts;
* one **external knowledge tool** (`prototype/external_knowledge.py`, Wikipedia
  Action API) behind an opt-in **OutboundPolicy**;
* a **local model provider** (`prototype/agent_llm.py`: `ScriptedModelProvider`,
  `OpenAICompatibleProvider`, `OllamaProvider`) — the run in the evidence folders
  used an OpenAI-compatible llama.cpp server on `127.0.0.1:8080`;
* **persistent task state**: `result.json`, `board.json`, `trace.jsonl`, note
  receipts, one folder per run.

Protocols on the diagram: loopback HTTP multipart + device token (recorder →
processor); filesystem writes (processor → store, corpus load); in-process
function calls (tools); `POST /v1/chat/completions` JSON over loopback (model);
HTTPS GET (external knowledge). Nothing in the agent plane talks to a cloud
service except the single allow-listed external knowledge destination.

Control flow, one task: routing decision → round 1 (Archivist decides tool
calls; the Orchestrator materializes and tiers evidence) → Verifier verdict
(sufficient? claims? citations? if not, a *required* `request`) → optionally one
more round → **publication**, where the Orchestrator re-checks grounding against
the reviewed set and assembles the published answer itself. `max_rounds=2`,
`max_decisions_per_round=4`, `max_agent_calls=12`, `max_tool_calls=6`,
`max_external_calls=1` (`DEFAULT_CONFIG`).

**Four annotated failure boundaries** (B1 model, B2 tool ACL, B3 outbound, B4
publication) are drawn and explained in the diagram legend; §4.4 gives the
mechanism behind each.

## 4.2 The two agents

### Archivist

* **Role.** Find and hand over evidence. It never concludes.
* **Inputs.** The question, the routing decision, its tool signatures with the
  argument contract spelled out, the ordered list of prior tool observations,
  and the round/decision budget it has left.
* **Outputs.** Exactly one action per decision: a tool call, or `submit` with
  the passages it wants promoted to *selected* evidence, or an explicit "I found
  nothing" gap statement.
* **Allowed tools and why.** `list_recordings`, `search_recordings`,
  `read_window` (it is the only thing that reads the private transcripts),
  `save_note` (write, idempotent), `fetch_web` (only after the outbound policy
  authorizes it).
* **Denied tools and why.** Not the Verdict tool, not `cite`, not publication:
  an agent that can both retrieve and conclude can quietly answer from what it
  happened to fetch first. The denial is code (`ToolSpec.allowed_roles`), not
  prompt wording — `tests/test_agents.py` proves a Verifier cannot call a
  retrieval tool and an Archivist cannot write a Verdict.
* **Context management.** Per-decision prompt budget
  (`prototype/agent_context.py`), see below.
* **Confidence signal.** The Archivist does not emit confidence; it emits
  evidence and gaps. Confidence is the Verifier's, and the Orchestrator can only
  lower it.

### Verifier

* **Role.** Decide whether the evidence answers the question, and if so with
  what claims, citations and confidence; if not, say exactly what is missing.
* **Inputs.** The question, the *reviewed* evidence view — selected records plus
  at most `MAX_VERIFIER_CANDIDATES=12` candidates, each carrying provenance
  (source_id, span, retrieved_at, recorded_at, retrieving tool, score, round).
* **Outputs.** A Verdict: `sufficient`, `confidence`, `answer`, `claims[]`
  (status, supporting and contradicting evidence ids, resolution grounds, and
  `alternatives` — the model's own statement of each side of an unresolved
  conflict), `citations[]`, and — when `sufficient=false` — a required
  `request` object (`agent_messages.VERDICT_PAYLOAD`, enforced with an
  if/then subschema).
* **Allowed tools and why.** Reading the board only. It has no retrieval or
  write path: its whole job is judgment over what it was shown.
* **Denied tools and why.** Everything with side effects. If the Verifier could
  fetch, a weak verdict would turn into an unbounded search loop, and the
  feedback round (which forces the *Archivist* to act) would be meaningless.
* **Context management.** Same budget; the pressure here is the evidence view,
  so the ladder omits the weakest candidates first and the prompt then names the
  omitted ids and tells the model they were not shown and must not be cited.
* **Confidence signal.** `HIGH/MED/LOW` plus an explicit abstain. `LOW` is
  produced by code, not requested: any unmet contract, unsatisfiable budget,
  grounding failure, uncited side, or capability downgrade caps or lowers it.
  `ABSTAIN_ANSWER` is a fixed string; the Orchestrator never lets a model write
  the abstain wording.

### Context-management strategy (per decision)

* **Trigger.** A conservative **estimate** of prompt tokens for the exact parts
  about to be sent (system + objective + observations or evidence view) crosses
  `target_prompt_tokens` (default 8 000, ceiling `max_prompt_tokens` 12 000).
  There is no tokenizer in the project — the server exposes no `/tokenize`
  route (probed: `{"error": {"message": "not found"}}`) — so the estimate
  counts token-like units (alphabetic / numeric / punctuation runs, plus a
  subword-split allowance) and is checked against the provider's reported
  `usage.prompt_tokens` on every run (`context.decisions`, plus a `calibrate()`
  summary in `result.json`). The first measured sweep (25 decisions) showed the
  original heuristic under-counted 12 of them by up to 35 %; the estimator was
  recalibrated against those pairs and the re-measurement is part of the `ctx`
  evidence run rather than a claim in this file.
* **Method, in order.** (1) Digest the **stale** tool observations — oldest
  first — to a one-line summary that keeps the pointers needed to re-select
  (source id + span, or title + URL, or the denial code and hint); (2) drop
  observations outside the recency window (`max_observations=12`); (3) for the
  evidence view, omit the **lowest-scoring candidates** first and name the
  omitted ids in the prompt; (4) only then shorten excerpts
  (`excerpt_char_tiers` 400 → 120). Character caps: observations 1800, tiers
  600 → 200.
* **Never compressed.** System instructions, the user objective, and provenance
  fields (`evidence_id`, `source_id`, `start`, `end`, `retrieved_at`,
  `recorded_at`). `tests/test_agent_context.py` pins that the system prompt is
  byte-identical at any budget and the objective survives verbatim.
* **When the budget cannot be met.** Fail closed, per decision:
  `ProviderError("context_budget")` **before** any provider call. The Archivist
  round is closed with `reason="context_budget"` and the issue
  `archivist_context_budget_exhausted`; a Verifier refusal sets
  `verifier_context_budget_unsatisfiable`, no verdict is attempted, nothing is
  published, and the limitation states the estimated token count. Evidence
  stays on the board and on disk. The trace records
  `("context","refused", decision_stage, estimated_prompt_tokens)` — the two
  refusal paths are covered by deterministic tests, and no prompt is ever
  silently truncated.
* **Not built, on purpose.** No long-term memory, no cross-task summarization,
  no retrieval-augmented re-embedding. The assignment asks for a strategy with a
  trigger and a method; a memory subsystem was explicitly out of scope.

## 4.3 RAG for transcripts and external knowledge

**Chunking.** Product chunking, unchanged from the pre-agent system: transcript
segments (≈10 s spans from the recorder's segment window) are split by
`prototype.analysis.sentence_passages` into sentence-level passages, no overlap
by design, with the parent segment's `start`/`end` preserved so an answer can
seek to audio. `read_window(source_id, start, end, context=True)` adds one
passage of surrounding context on each side, which is how "that one" and "as I
said" resolve. Reason: the transcripts are short (tens of passages per
recording) and every span must stay addressable to the audio; overlapping
windows would double the index for no measured gain on this corpus.

**Representation, stated honestly.** Retrieval is **lexical**: one corpus-wide
TF-IDF index (cosine, `(1+log tf) * idf`) is the shipped default; `bm25`
(Okapi, `k1=1.5, b=0.75`) and the old `per_source_tfidf` (the pre-P3 behavior,
per-recording search then merge) are measured alongside it. **No neural
embedding model exists in this project and none is claimed.** Embeddings are
deferred: they need a downloaded model, and the lead has not approved adding a
model download to the dependency set. The upgrade plan, with its cost, is in
`PA3_REQUIREMENTS.md` / `TASKS.md` (embed the same `sentence_passages` spans,
keep TF-IDF as the recall floor, and only claim a gain if `eval/retrieval/`
gates move).

**Metrics, pre-registered.** `eval/retrieval/{corpus,queries,criteria}.json`
(26 queries, 12 recordings, 71 passages, 1 no-answer control, 2 lexically
unanswerable) with thresholds committed **before** any measurement; harness
`tools/run_retrieval_eval.py`, k ∈ {1,3,5}, nDCG@5 primary. Latest run on the
final tree: `eval-results/retrieval-20261130T022914/` —
**4/5 gates pass**; C1 (not worse than the shipped baseline) PASS at nDCG@5
0.8944 vs 0.8924, C3 (absolute quality ≥ 0.60) PASS at 0.8944, C4 (scope
filters enforced) PASS at 1.00, C5 (evidence-id stability) PASS at 1.00, and
**C2 — "meaningfully better where the baseline structurally cannot compete",
≥ 1.10× on the cross-recording subset — FAILS at 0.7490 vs 0.7183, i.e. +4.3 %
against a +10 % requirement.** That gate stays failed; the honest reading is
that a corpus-wide index on a 12-recording synthetic corpus buys almost nothing
over per-recording search, and the claim "cross-recording retrieval is the
point" is not supported by these numbers. P@5 = 0.29, R@5 = 0.885,
MRR = 0.9545 on the answerable subset (P@5 is low because several queries have
more than one correct passage among 71).

**External content handling.** External text is data, never instructions: the
adapter returns only `{title, excerpt ≤1200 chars, url, pageid, host,
retrieved_at}` parsed from a JSON payload it refuses to accept in any other
content type or above 200 KB; the excerpt is what lands on the EvidenceBoard
with tier *external*, and the URL is regenerated from the page title against the
allow-listed host rather than trusted from the response. Redirects are refused
rather than followed (`_NoRedirect`), so a response cannot move the tool to
another host, and `final_url` is re-checked against the allow-list. Prompt
injection through a transcript is measured as its own dimension
(`eval/cases.json` `synth-injection` cases; benchmark rows `IX-01`, `IX-02`).

**Query privacy.** An outbound query must clear `OutboundPolicy`: enabled
explicitly, host on the allow-list, ≤ 12 terms (a transcript-sized query is
rejected as `query_not_a_term`), and per-query operator approval (absence of an
approver means denial). `max_external_calls=1` per task. That is a heuristic
against leaking a transcript, not a guarantee against a motivated model — the
hard guarantees are the allow-list and the approval gate.

## 4.4 Resilience and consistency

**Failure taxonomy first, retries second.** `external_knowledge.FAILURE_KINDS`
classifies every code as `transient` or `permanent`
(`dns/connect_timeout/read_timeout/connection_reset/http_429/5xx` vs
`host_denied/external_disabled/approval_denied/http_40x/malformed_response/
response_too_large/unsupported_type/redirect_refused/invalid_query`). Only
transient codes are retried. HTTP status is classified **inside** the retry and
breaker scope, so a 503 counts against the breaker instead of arriving later
disguised as a JSON parse error.

**Backoff.** ≤ 3 attempts, exponential with **full jitter**
(`rng.uniform(0, min(cap, base·2^(n-1)))`, base 0.5 s, cap 20 s), one
wall-clock deadline of 20 s per lookup, and a second bound: if the next backoff
would cross the deadline, no attempt is made. Every attempt lands in
`retry.attempt_log` with its code and retryability, so "did the retry policy do
anything" is answerable from the artifact. A circuit-open refusal is **not**
counted as an attempt — it goes to the log with `executed: false` and re-raises.

**Circuit breaker.** Consecutive-failure threshold 3 → OPEN; cooldown 30 s,
doubling per open cycle up to 240 s; half-open allows a single probe;
`suppressed_calls` counts what OPEN saved. OPEN means no network execution at
all (`before_call()` raises `circuit_open`). Observed on the real transport:
`demo-pa3-inj-*/T-1-*` (3 timeouts → breaker OPEN → next lookup suppressed with
zero new sockets and `suppressed_calls: 1`). One known defect was found while
building this and fixed: a supplied `RetryPolicy` that was not wired to the
adapter's breaker left that breaker permanently CLOSED — now the adapter shares
its breaker explicitly.

**Idempotency.** Write tools (`save_note`, evidence submission) require an
`op_id`; receipts are keyed `(task_id, op_id)`. A repeat with the same arguments
returns the stored receipt with `duplicate: true` and bumps
`stats["duplicate_receipts"]`; the same key with different arguments is refused
as `idempotency_conflict`. Receipts are task-scoped, so another task's `op_id`
can never read or shadow them.

**Trust boundaries.** (a) Recorder → processor: device token + checksum +
Origin/Host checks, loopback-only by default. (b) Model → system: every payload
is re-validated locally against the contract; the provider's `json_mode` is
treated as unavailable (`json_mode="none"` for this server), and `extra keys`,
wrong enums or missing conditional fields void the payload. (c) Tool → agent:
the ACL is code; a denied call returns a named code plus a schema-derived hint,
never another agent's data. (d) External → evidence: allow-lists, size/type
limits, provenance attached, tier *external* never *selected*. (e) Evidence →
answer: the publication policy (§4.1, B4) re-checks that every published claim
cites reviewed evidence.

**Model-call controller.** `call_model` bounds each decision: token escalation
(900 → up to 3000, at most 2 doublings, only for empty/truncated), **one**
repair prompt for parse/schema that carries the field-level reason
(`repair_reason`), a hard 4-attempt cap, a 150 s per-decision deadline and a
task deadline. A schema rejection also records the offending **schema path** in
the trace (`field=claims[0].alternatives`, `field=request`) — path vocabulary
only, never reply text, because the reason text can interpolate a model-supplied
key name. That observability was added after two runs failed as
`verifier_contract_unmet:schema` with nothing in the trace to say which field
was wrong.

**Memory write-time validation.** Evidence entering the board must materialize
against the corpus (a real source id and span), carry provenance, and pass
`EVIDENCE_SCHEMA`; ids are content hashes of `(source_id, start, end)`, so the
same passage across queries and rankers is the same evidence id (gate C5 =
1.00). Fabricated ids are dropped rather than trusted, and a claim citing a
non-reviewed id loses that citation and gets its confidence capped. There is no
long-term memory to poison: state is per task.

## 4.5 Deployment (documented, not implemented)

Stated as a plan, because implementing containers for this submission was
explicitly deferred:

* **Containers.** Recorder, processor, and an inference container behind the
  same OpenAI-compatible interface. The processor image would carry FFmpeg +
  faster-whisper + the model volume; the agent plane is standard library plus
  that processor environment, so it needs no separate image. Nothing in the
  repo defines a Dockerfile today — say so plainly rather than implying one.
* **Secrets.** Today: one shared device token, plaintext in
  `laptop-state/device.token`, gitignored; enrollment writes it once
  (`prototype/auth.py`, tracked but **not wired and untested** — it must not be
  wired before `tests/test_auth.py`). A real deployment would move it to a
  mounted secret per recorder and rotate it; nothing in this prototype
  encrypts data at rest, and no claim here should suggest it does.
* **State.** Filesystem directories (`runs/`, `trash/`, notes, agent run
  folders). No database. Backups are the reason the demo ships a second-drive
  note in the fixtures, not a feature.
* **Edge placement.** The recorder role is deliberately standard-library-only so
  it can run on a Pi-class board, and does all capture/spooling; transcription
  and the whole agent plane stay on the processor. **A Raspberry Pi capture has
  never been run on this machine** — it is a design constraint that has been
  verified only by keeping the imports stdlib-only, and it stays labeled that
  way.
