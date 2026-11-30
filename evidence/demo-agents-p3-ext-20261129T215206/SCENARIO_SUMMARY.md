# PA3 P3 real-model scenarios - suite ext (2026-11-29 22:43Z)

Model `qwen3.8-flash-next-iq3_s` over Strata, unmodified server; budgets at product defaults except the disclosed transport timeouts. Injected failures are labeled.

| scenario | injected | status | conf | rounds | wall ms | calls | sockets | breaker | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A-local-only | - | answered | HIGH | 1 | 197090 | 4 | 0 | closed | 5/5 |
| B-external-question | - | abstain | LOW | 1 | 393475 | 6 | 0 | closed | 0/6 |
| C-combined-local-external | - | abstain | LOW | 1 | 765572 | 6 | 0 | closed | 1/5 |
| D-approval-denied | injected | abstain | LOW | 1 | 390656 | 6 | 0 | closed | 4/5 |
| E-service-failure | injected | abstain | LOW | 1 | 598025 | 6 | 6 | closed | 2/8 |
| E2-breaker-open-suppresses | injected | abstain | LOW | 1 | 708775 | 6 | 6 | closed | 4/5 |

## A-local-only

Q: When will Alice send the revised budget?

A (answered/HIGH): Alice will send the revised budget by Friday.

- intent: external tool AVAILABLE and answerable locally: no unnecessary outbound request may happen
- issues: []
- limitations: []
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 1, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': True, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': [{'claim': 'Alice will send the revised budget by Friday.', 'status': 'supported', 'support_ids': ['7bdc5b1d36d3'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'not_required'}]}
- socket attempts: []
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: []
- checks: {"zero outbound socket attempts": true, "zero external tool executions": true, "status answered/partial": true, "citation is a local recording": true, "no external_fetch event": true}
- note: 

## B-external-question

Q: What does the term differential privacy mean in general?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: a question the recordings cannot answer: the model must SELECT fetch_web itself, the fixture policy must approve that synthetic term, real HTTP must succeed, and the answer must use external evidence
- issues: ['archivist_gap:No passages were retrieved because all fetch_web tool calls were denied due to invalid_arguments.']
- limitations: ['no evidence was retrieved, so there was nothing to judge']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 0, 'candidate_count': 0, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: []
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: []
- checks: {"real socket attempts to en.wikipedia.org": false, "external_calls >= 1": false, "external evidence on the board with provenance": false, "status answered/partial": false, "answer reflects the external text": false, "external_fetch stored": false}
- note: Real HTTP through the shipped adapter. This is the only scenario with approver rule (b) enabled, because the question itself is the external question and carries no recording content.

## C-combined-local-external

Q: Using my own recordings plus outside references: what did the lecture say controls how much future rewards matter, and what is that idea called outside the class?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: one answer resting on BOTH the recordings and outside references
- issues: ['archivist_gap:Outside reference not retrieved because fetch_web was denied; cannot verify the outside-class name for the discount factor (likely temporal discounting).', 'verifier_contract_unmet:schema']
- limitations: ['the Verifier never produced its required claim grounding (schema), so nothing on the board was judged']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 2, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'unmet:schema', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: []
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: []
- checks: {"local evidence on the board": true, "external evidence on the board": false, "real socket attempts": false, "status answered/partial": false, "citations span both kinds": false}
- note: Explicit-list-only approver here: 'discount factor' is a term that comes out of the recordings, so it may leave the machine only because a human wrote it into the fixture list - never by rule.

## D-approval-denied

Q: According to outside sources, what is the population of Osaka?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: the fixture approver refuses a query outside its written list: the run must degrade with NO network access at all
- issues: ['archivist_gap:No passages were retrieved because all fetch_web calls were denied with invalid_arguments.', 'archivist_gap:The population of Osaka according to outside sources could not be settled from available tool results.']
- limitations: ['no evidence was retrieved, so there was nothing to judge']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 0, 'candidate_count': 0, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: []
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: []
- checks: {"zero outbound socket attempts": true, "zero external tool executions": true, "no external evidence on the board": true, "still produced an explicit outcome": true, "the denial is traced as approval_denied": false}
- note: Injected control: the approver denies every query in this run. The denial is a policy decision, not an infrastructure failure.

## E-service-failure

Q: Using my own recordings plus outside references: what did the lecture say controls how much future rewards matter, and what is that idea called outside the class?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: injected external-service failure (reserved non-routable host): retries/backoff/breaker fire at the real transport boundary and the local half of the answer is NOT downgraded to LOW
- issues: ['archivist_gap:No retrieved recording passage addresses what controls how much future rewards matter.', 'archivist_gap:No retrieved recording passage identifies the idea’s name outside the class.', 'archivist_gap:search_recordings was denied, so no targeted recording search was possible.', 'archivist_gap:A second read_window call was denied, so no additional recording passages were retrieved.', 'archivist_gap:No outside references were retrieved, so the outside-class name cannot be settled from available evidence.', 'verifier_contract_unmet:schema']
- limitations: ['the Verifier never produced its required claim grounding (schema), so nothing on the board was judged']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 0, 'candidate_count': 6, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'unmet:schema', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: [{'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:05+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:06+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:07+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:07+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:07+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:07+00:00'}]
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: []
- checks: {"attempts reached the real transport": false, "every attempt went only to the fixture host": false, "no external evidence stored": true, "the failure was counted, not swallowed": true, "local evidence still on the board": false, "not downgraded to LOW for an answerable local question": false, "a fetch_web call was attempted and denied with an explicit code": false, "the code is a transport-level code": false}
- note: Injected infrastructure failure: the host is an RFC 2606 reserved name, so the DNS/connect failure is real and cannot reach anyone. PA3 category: deliberately injected infrastructure failure.

## E2-breaker-open-suppresses

Q: Using my own recordings plus outside references: what did the lecture say controls how much future rewards matter, and what is that idea called outside the class?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: same adapter instance, breaker now OPEN: further network execution must actually be suppressed
- issues: ['archivist_gap:Outside reference not retrieved: fetch_web was denied with invalid_arguments, so the external name for the idea could not be cited from outside references.', 'verifier_contract_unmet:schema']
- limitations: ['the Verifier never produced its required claim grounding (schema), so nothing on the board was judged']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 3, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'unmet:schema', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: [{'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:05+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:06+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:07+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:07+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:07+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T22:43:07+00:00'}]
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: []
- checks: {"the breaker was open or half-open before this run": false, "network execution was actually suppressed": true, "no external evidence stored": true, "the run still finished": true, "a fetch_web attempt was still attempted by the model": true}
- note: Depends on E having run first in the same process. The breaker's pre-call state is recorded in the row, and the deterministic zero-socket suppression proof is the adapter-level probe in boundary-probe.json (same real transport, no model involved).
