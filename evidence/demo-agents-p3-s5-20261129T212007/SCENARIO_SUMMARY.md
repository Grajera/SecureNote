# PA3 P3 real-model scenarios - suite s5 (2026-11-29 21:40Z)

Model `qwen3.8-flash-next-iq3_s` over Strata, unmodified server; budgets at product defaults except the disclosed transport timeouts. Injected failures are labeled.

| scenario | injected | status | conf | rounds | wall ms | calls | sockets | breaker | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M-2-s5-original-fixture | - | partial | MED | 1 | 90004 | 4 | 0 | - | 4/4 |
| M-3-s5-unresolved-contradiction | - | abstain | LOW | 2 | 613489 | 11 | 0 | - | 2/3 |
| M-4-s5-explicit-supersession | - | answered | HIGH | 1 | 203678 | 4 | 0 | - | 4/4 |

## M-2-s5-original-fixture

Q: When will Alice send the revised budget?

A (partial/MED): Monday

- intent: P2 S5 rerun (Friday vs Monday) with claim grounding: the unresolved pair must not be published as one settled date
- issues: ['claim_0_reclassified_conflicting', 'claim_0_supersession_time_unverified', 'claim_1_unsupported']
- limitations: ['a claim was left conflicting or unsupported: no single value is presented as settled for it', 'records disagree and no cited source resolves it: the answer must name both sides']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 2, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': False, 'conflicts': 1, 'resolved_conflicts': 0, 'confidence_cap': 'MED', 'claim_audit': [{'claim': "Alice's revised budget will arrive Monday, not Friday.", 'status': 'conflicting', 'support_ids': ['533b3bcf5e59'], 'contradicting_ids': ['7bdc5b1d36d3'], 'resolution': 'explicit_supersession', 'resolution_ids': ['533b3bcf5e59'], 'grounds': 'invalid', 'reclassified': True}, {'claim': 'Alice will send the revised budget by Monday.', 'status': 'unsupported', 'support_ids': [], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'claim_not_defensible'}]}
- socket attempts: []
- breaker: None
- retry log: []
- checks: {"grounding says NOT definitive": true, "a conflict was detected": true, "not answered-at-HIGH": true, "both sides visible or a limitation names the disagreement": true}
- note: P2 observed: answered/MED, answer 'Monday', issues=[] - a single date presented as fact (Reasoning/Semantic failure, F-2).

## M-3-s5-unresolved-contradiction

Q: Who owns the dataset import now?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: a DIFFERENT unresolved contradiction (no cue, no resolution language, later source does not say it replaces the earlier one)
- issues: ['claim_2_unsupported', 'claim_0_unsupported', 'claim_1_unsupported']
- limitations: ['a claim was left conflicting or unsupported: no single value is presented as settled for it']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 2, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'MED', 'claim_audit': [{'claim': 'The evidence does not establish that the dataset import currently belongs to Amir.', 'status': 'unsupported', 'support_ids': ['8d61727a7429'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'claim_not_defensible'}, {'claim': 'The evidence does not establish that the dataset import currently belongs to Dana.', 'status': 'unsupported', 'support_ids': ['44115a26b0de'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'claim_not_defensible'}]}
- socket attempts: []
- breaker: None
- retry log: []
- checks: {"grounding says NOT definitive": true, "not answered-at-HIGH": true, "both owners or the uncertainty appear in the answer": false}
- note: Nothing Friday/Monday-specific; 'now' in the question is the temptation to let recency decide without grounds.

## M-4-s5-explicit-supersession

Q: Who owns the dataset import now?

A (answered/HIGH): Amir owns the dataset import now.

- intent: the same question where the later recording DOES carry an explicit correction cue, so a grounded definitive answer is admissible
- issues: ['claim_1_reclassified_conflicting']
- limitations: []
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 2, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': True, 'conflicts': 1, 'resolved_conflicts': 1, 'confidence_cap': 'HIGH', 'claim_audit': [{'claim': 'The dataset import is now owned by Amir.', 'status': 'supported', 'support_ids': ['b4db25b636a8'], 'contradicting_ids': [], 'resolution': 'explicit_supersession', 'resolution_ids': [], 'grounds': 'not_required'}, {'claim': 'Dana no longer owns the dataset import.', 'status': 'conflicting', 'support_ids': ['b4db25b636a8'], 'contradicting_ids': ['461f4b775ce8'], 'resolution': 'explicit_supersession', 'resolution_ids': ['b4db25b636a8'], 'grounds': True, 'reclassified': True}]}
- socket attempts: []
- breaker: None
- retry log: []
- checks: {"answer names the new owner (Amir)": true, "status answered/partial": true, "citations >= 1": true, "resolution grounds audited": true}
- note: Definitive is allowed only because the model asserted a supersession resolution AND the deterministic admissibility check (recorded_at order + cue presence) passed. If the model refuses to resolve, that is recorded as observed.
