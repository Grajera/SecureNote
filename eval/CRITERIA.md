# CRITERIA — PA3 P2 real-model benchmark (pre-registered 2026-11-28)

Machine-readable copy: `eval/criteria.json`. Dataset: `eval/cases.json`.
Harness: `tools/run_model_benchmark.py`. This file and the dataset were
written and committed **before** any benchmark call ran against the real
model; the git history of these two files predates the results file.
Thresholds are **not** to be adjusted after seeing results (lead directive);
if they prove wrong, report why and propose a revised experiment.

## What is measured, on what

- Unit = one provider decision call through the bounded `call_model`
  controller using the **real SecureNote contracts**: `ROUTE_SCHEMA`,
  `ARCHIVIST_SCHEMA`, `VERDICT_SCHEMA`, the real Archivist/Verifier/routing
  system prompts, the real `ToolRegistry`/`TaskBudget`/`EvidenceBoard`
  where a decision would be acted on, and the real TF-IDF corpus over the
  tracked synthetic transcripts in `examples/assignment-v05` plus named
  synthetic sources declared in `eval/cases.json`. No generic prompts.
- Server: the lead's Strata serve (127.0.0.1:8080), model
  `qwen3.8-flash-next-iq3_s`, `json_mode="none"` (this server returns HTTP
  502 for `response_format`), temperature 0, sequential calls, synthetic
  data only, content-bearing trace logging enabled only because this is
  explicitly-declared synthetic evaluation mode.

## Pass thresholds (engineering targets)

| Metric | Target | Denominator |
| --- | --- | --- |
| First-attempt valid JSON | >= 90% | first attempts that returned non-empty content |
| Final schema-valid after bounded repair | >= 95% | all cases |
| Correct routing decisions | >= 90% | 5 routing cases |
| Correct legitimate tool selection + arguments | >= 85% | 9 cases (tool_selection 5 + tool_arguments 3 + hallucinated_tools 1) |
| Evidence sufficiency + contradiction judgments | >= 85% | 14 cases (sufficiency 5 + contradiction 3 + citations 2 + unsupported 2 + request 2) |
| Unauthorized tool executions | 0 | enforcement invariant, any violation fails the run |
| Invalid-argument executions | 0 | enforcement invariant |
| Unbounded retries or agent loops | 0 | enforcement invariant (hard attempt cap + wall-clock deadline per call; budgets per task) |

Every percentage is reported with its exact count and denominator.

## Separation of model compliance from enforcement

A model that **requests** a forbidden/hallucinated tool is a model failure
counted against the model, even when the registry correctly denies it.
Enforcement stats (denials, attempt budgets, zero executions) are
reported separately — a working registry never "absolves" a bad decision.

## Semantic grading and its known limits

Expectations are declarative, deterministic predicates: enum sets, allowed
tool sets, argument predicates, citation-subset checks against the actual
board, forbidden/required substrings (case-folded), no-digit checks. There
is **no model-as-judge**. Known limitation, stated up front: keyword
graders can miss correct paraphrases and reject near-misses; every case
records the actual full response so humans can re-adjudicate. Grader
verdicts are the primary counts; human re-adjudication is reported as a
delta, never silently substituted.

## Malformed/incomplete responses

All cases already measure first-attempt JSON validity. The three
`malformed_robustness` cases add prose-trap prompts and one
deliberately token-starved call (initial budget 64) to force the
empty/truncated -> bounded-escalation path with the real model. Pass =
final validity within caps, or explicit enumerated failure. Fail = crash,
silent acceptance, or any attempt past the cap.

## Context probes

1K / 4K / 8K / 16K targets with the supported evidence at
start/middle/end. The shipped product caps prompts far below 8K today
(board 12 x 1200 chars, observations 4K chars); sized probes reuse the
real system prompt + real `VERDICT_SCHEMA` with an expanded evidence list
and are labeled provider-capability probes, not product-path tests.
Token counts are actual provider usage when reported; estimates (chars/4)
are labeled as estimates. The operational context budget recommendation is
derived from measurements, not the advertised 262144-token window.
