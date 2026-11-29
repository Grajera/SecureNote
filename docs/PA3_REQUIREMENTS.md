# PA3_REQUIREMENTS — reconciled matrix (source of record)

Source: `C:\Users\micha\Downloads\PA3-Agentic-Prototype.docx` (the only PA3
document on this machine; full text extracted 2026-11-28, extraction kept at
`%TEMP%\pa3-audit\pa3-full.txt`). Lead-confirmed: this matches their copy.

## Correction of the 2026-11-28 investigation report

That report attributed requirements to the docx that the docx does not
contain: a 15/25/25/20/15 grading table, an 8-page report limit with
$15/page fees, a 32k-context orchestrator rule, a LangChain/framework
prohibition, a bonus-criteria table (MCP +5 etc.), a poster session, a
10-minute demo rubric, a Dec 7 deadline, and a late-submission policy.
None of those strings exist in the extracted document (grep-verified).
They must not be treated as requirements or cited further. The matrix
below is what the assignment actually says.

Unknowns not stated in the docx: the calendar deadline ("Two weeks",
"before Week 1" only), and whether SecureNote's domain counts as one of
the suggested domains or needs instructor approval ("Your own proposal
- approved by instructor before Week 1 is complete"). Suggested domains
include research assistant and document intelligence, which is close to
SecureNote's day-question framing; the lead should still email the
instructor.

## Deliverable matrix

| Assignment component | Pts | Exact requirement | SecureNote status now | Plan / evidence |
| --- | --- | --- | --- | --- |
| Working system | 15 | Runs without modification in a standard environment; grader runs it from README only | Existing pipeline SEEN (demo 2026-11-18); agent loop runs scripted-only (M1, SEEN) | P4/P6: real provider path + README agent setup + one-command demo |
| Architecture document (§4.1 overview + diagram w/ protocol-labeled connections and >=3 annotated failure boundaries; §4.2 per-agent: role/inputs/outputs, allowed AND denied tools with why, context-management trigger+method, confidence signal incl LOW, handoff schema + exclusions; §4.3 chunking params+why, embedding model+upgrade plan, precision@k/recall@k/nDCG thresholds, external-content sanitisation; §4.4 retriable types+backoff, circuit breakers+thresholds, write idempotency, trust boundaries, memory write-time validation; §4.5 containers, secrets, state, edge) | 20 | 3-5 pages, design record not tutorial | Partial: agent specs + handoff schemas + ACL + idempotency + trust-boundary gates BUILT in code (M1); context compression NOT yet; embeddings/circuit breaker/backoff not yet | docs/PA3_DESIGN.md is the living record; fills as P2-P5 land |
| Failure mode analysis (§5 template: mode/type/severity/detection/blast radius/mitigation/security) | 20 | >=5 modes across >=3 of: Transient Infrastructure, Permanent Infrastructure, Reasoning/Semantic, Cascading/Compositional | Nothing yet | P5 FMA table using those exact four categories |
| Eval suite (separate file) | 15 | >=10 cases with expected outputs, >=2 dimensions, >=3 adversarial | Nothing yet (M1 tests are architecture tests, kept separate on purpose) | eval/ cases bank; retrieval metrics precision@k/recall@k/nDCG |
| Failure injection report | 20 | >=2 injections from different categories, >=1 reasoning/semantic = wrong output with NO exception; per case: change, observed behaviour, failure class, propagation path, catching control, FMA link | Nothing yet | Semantic: poisoned/contradictory controlled fixture -> observe real propagation (report honestly, including "did not trigger" outcomes). Transient: force external tool timeout -> retry/breaker/LOW |
| Reflection (4 questions: PA2 boundary comparison; most fragile silent component; model-replacement test; what you'd build differently) | 10 | <=1 page, honesty graded | PA1/PA2 reflections existed | Write after evals, from observed data |
| Core constraints in body | — | >=1 REAL network tool call (not a mock); >=1 retrieval step from an EXTERNAL knowledge source; >=2 agents coordinating a task neither can complete alone; must differ from the contract-review course example | Agent roles + coordination BUILT scripted (M1); external network call NOT yet | Loopback transfer does not satisfy "network tool"; P3 adds external retrieval under the outbound policy |
| Submission | — | Accessible GitHub repo + README (grader runs from README alone); PDF 3-5 pages excluding FMA table + eval suite; FMA table embedded or spreadsheet; eval suite as separate file | Repo public; 4 commits unpushed (push withheld per lead) | README agent section + push in P6 |

## Approved architecture (lead, 2026-11-28)

Deterministic custom orchestrator; **Archivist** + **Verifier** with
code-enforced disjoint tool permissions and a shared versioned
EvidenceBoard; model-driven routing, tool choice, and evidence-sufficiency
verdicts; bounded feedback rounds; explicit handoff schemas; confidence and
failure states; observable traces; cross-recording retrieval; external
knowledge retrieval behind an opt-in outbound policy. Model providers are
pluggable (Scripted / OpenAI-compatible HTTP / Ollama); **Ollama is not
mandatory** - the lead runs Strata (D:\Strata) + llama.cpp locally.
Existing recording/transcription/transfer/storage/review behaviour is
preserved; this is a permanent SecureNote extension. Deferred: M2 auth
overhaul, encryption at rest, Pi work, unrelated UI.
