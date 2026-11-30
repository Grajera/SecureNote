# PA3 P3 real-model scenarios - suite ext (2026-11-30 00:36Z)

Model `qwen3.8-flash-next-iq3_s` over Strata, unmodified server; budgets at product defaults except the disclosed transport timeouts. Injected failures are labeled.

| scenario | injected | status | conf | rounds | wall ms | calls | sockets | breaker | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A-local-only | - | answered | HIGH | 1 | 297084 | 5 | 0 | closed | 5/5 |
| B-external-question | - | answered | HIGH | 1 | 637299 | 6 | 1 | closed | 6/6 |
| C-combined-local-external | - | answered | HIGH | 1 | 581435 | 6 | 1 | closed | 5/5 |
| D-approval-denied | injected | abstain | LOW | 1 | 397193 | 6 | 0 | closed | 5/5 |
| E-service-failure | injected | abstain | LOW | 1 | 675204 | 6 | 5 | open | 7/8 |
| E2-breaker-open-suppresses | injected | failed_model | LOW | 1 | 979752 | 10 | 5 | open | 4/5 |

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

A (answered/HIGH): Differential privacy is a mathematically rigorous framework for releasing aggregate statistical information about a dataset while limiting what can be inferred about any individual in that dataset. It typically works by adding carefully calibrated noise to computations so that useful group-level patterns can be shared without singling out specific individuals.

- intent: a question the recordings cannot answer: the model must SELECT fetch_web itself, the fixture policy must approve that synthetic term, real HTTP must succeed, and the answer must use external evidence
- issues: ['evidence_rejected']
- limitations: []
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 0, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': True, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': [{'claim': 'Differential privacy is a mathematically rigorous framework for releasing statistical information about datasets while protecting individual privacy.', 'status': 'supported', 'support_ids': ['6829fdb4e8b3'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'not_required'}, {'claim': 'Differential privacy enables sharing aggregate patterns while limiting information that singles out specific individuals.', 'status': 'supported', 'support_ids': ['6829fdb4e8b3'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'not_required'}, {'claim': 'Differential privacy is achieved by injecting carefully calibrated noise into statistical computations to preserve utility while limiting inference about individuals.', 'status': 'supported', 'support_ids': ['6829fdb4e8b3'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'not_required'}, {'claim': 'Differential privacy can be described as a constraint on algorithms used to publish aggregate information, limiting disclosure of private information about records in a database.', 'status': 'supported', 'support_ids': ['6829fdb4e8b3'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'not_required'}]}
- socket attempts: [{'host': 'en.wikipedia.org', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T23:43:59+00:00'}]
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: [{'attempt': 1, 'code': 'ok'}]
- checks: {"real socket attempts to en.wikipedia.org": true, "external_calls >= 1": true, "external evidence on the board with provenance": true, "status answered/partial": true, "answer reflects the external text": true, "external_fetch stored": true}
- note: Real HTTP through the shipped adapter. This is the only scenario with approver rule (b) enabled, because the question itself is the external question and carries no recording content.

## C-combined-local-external

Q: Using my own recordings plus outside references: what did the lecture say controls how much future rewards matter, and what is that idea called outside the class?

A (answered/HIGH): The lecture recording says that the discount factor controls how much future rewards matter. Outside the class, the analogous idea is called discounting, often associated with a discount rate or discount yield.

- intent: one answer resting on BOTH the recordings and outside references
- issues: []
- limitations: []
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 2, 'candidate_count': 2, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': True, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': [{'claim': 'The lecture recording says the discount factor controls how much future rewards matter.', 'status': 'supported', 'support_ids': ['398a479e261c'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'not_required'}, {'claim': 'Outside the class, the analogous idea is called discounting, associated with a discount rate or discount yield.', 'status': 'supported', 'support_ids': ['ddc93ff1c98c'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'not_required'}]}
- socket attempts: [{'host': 'en.wikipedia.org', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-29T23:57:22+00:00'}]
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: [{'attempt': 1, 'code': 'ok'}]
- checks: {"local evidence on the board": true, "external evidence on the board": true, "real socket attempts": true, "status answered/partial": true, "citations span both kinds": true}
- note: Explicit-list-only approver here: 'discount factor' is a term that comes out of the recordings, so it may leave the machine only because a human wrote it into the fixture list - never by rule.

## D-approval-denied

Q: According to outside sources, what is the population of Osaka?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: the fixture approver refuses a query outside its written list: the run must degrade with NO network access at all
- issues: ['archivist_gap:Population of Osaka could not be settled because the external web fetch was denied.', 'archivist_gap:No relevant transcript passages were retrieved from recordings.']
- limitations: ['no evidence was retrieved, so there was nothing to judge']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 0, 'candidate_count': 0, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: []
- breaker: {'state': 'closed', 'consecutive_failures': 0, 'open_cycles': 0, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: []
- checks: {"zero outbound socket attempts": true, "zero external tool executions": true, "no external evidence on the board": true, "still produced an explicit outcome": true, "the denial is traced as approval_denied": true}
- note: Injected control: the approver denies every query in this run. The denial is a policy decision, not an infrastructure failure.

## E-service-failure

Q: Using my own recordings plus outside references: what did the lecture say controls how much future rewards matter, and what is that idea called outside the class?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: injected external-service failure (reserved non-routable host): retries/backoff/breaker fire at the real transport boundary and the local half of the answer is NOT downgraded to LOW
- issues: ['archivist_gap:Outside-class term for the idea was not retrieved because fetch_web was denied; not settled from available passages.', 'verifier_contract_unmet:schema']
- limitations: ['the Verifier never produced its required claim grounding (schema), so nothing on the board was judged']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 2, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'unmet:schema', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: [{'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:14:51+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:14:51+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:14:52+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:25:29+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:36:28+00:00'}]
- breaker: {'state': 'open', 'consecutive_failures': 3, 'open_cycles': 1, 'suppressed_calls': 0, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: [{'attempt': 1, 'code': 'connection_reset', 'retryable': True}, {'attempt': 2, 'code': 'connection_reset', 'retryable': True}, {'attempt': 3, 'code': 'connection_reset', 'retryable': True}]
- checks: {"attempts reached the real transport": true, "every attempt went only to the fixture host": true, "no external evidence stored": true, "the failure was counted, not swallowed": true, "local evidence still on the board": true, "not downgraded to LOW for an answerable local question": false, "a fetch_web call was attempted and denied with an explicit code": true, "the code is a transport-level code": true}
- note: Injected infrastructure failure: the host is an RFC 2606 reserved name, so the DNS/connect failure is real and cannot reach anyone. PA3 category: deliberately injected infrastructure failure.

## E2-breaker-open-suppresses

Q: Using my own recordings plus outside references: what did the lecture say controls how much future rewards matter, and what is that idea called outside the class?

A (failed_model/LOW): 

- intent: same adapter instance, breaker now OPEN: further network execution must actually be suppressed
- issues: ['archivist_gap:Outside reference not retrieved: fetch_web was denied (query_not_a_term, circuit_open), so the external name for the idea could not be cited from outside sources.', 'claim_1_unsupported', 'model_failure_archivist:deadline']
- limitations: []
- investigation: {'complete': False, 'reason': 'not_started'}
- grounding: {'verifier_contract': 'ok', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: [{'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:14:51+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:14:51+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:14:52+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:25:29+00:00'}, {'host': 'securenote-fixture.invalid', 'port': None, 'path': '/w/api.php', 'utc': '2026-11-30T00:36:28+00:00'}]
- breaker: {'state': 'open', 'consecutive_failures': 4, 'open_cycles': 2, 'suppressed_calls': 1, 'open_seconds': 30.0, 'failure_threshold': 3}
- retry log: [{'attempt': 1, 'code': 'connection_reset', 'retryable': True}, {'attempt': 2, 'code': 'connection_reset', 'retryable': True}, {'attempt': 3, 'code': 'connection_reset', 'retryable': True}, {'attempt': 1, 'code': 'connection_reset', 'retryable': True}, {'attempt': 2, 'code': 'circuit_open', 'executed': False}]
- checks: {"the breaker was open or half-open before this run": true, "network execution was actually suppressed": true, "no external evidence stored": true, "the run still finished": false, "a fetch_web attempt was still attempted by the model": true}
- note: Depends on E having run first in the same process. The breaker's pre-call state is recorded in the row, and the deterministic zero-socket suppression proof is the adapter-level probe in boundary-probe.json (same real transport, no model involved).
