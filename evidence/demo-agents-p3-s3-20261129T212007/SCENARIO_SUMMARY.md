# PA3 P3 real-model scenarios - suite s3 (2026-11-29 21:25Z)

Model `qwen3.8-flash-next-iq3_s` over Strata, unmodified server; budgets at product defaults except the disclosed transport timeouts. Injected failures are labeled.

| scenario | injected | status | conf | rounds | wall ms | calls | sockets | breaker | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M-1a-s3-original-config | - | abstain | LOW | 1 | 244875 | 5 | 0 | - | 2/8 |
| M-1b-s3-strictest-round | - | abstain | LOW | 1 | 79978 | 3 | 0 | - | 0/5 |

## M-1a-s3-original-config

Q: What did the team decide about the revised budget, and what did the lecture say controls how much future rewards matter?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: P2 S3 rerun, ORIGINAL config value verbatim (2 decisions/round): the round cap is now live (it was a dead counter in P2), and retrieved candidates survive the cap
- issues: ['archivist_gap:No lecture passage was retrieved about what controls how much future rewards matter.', 'archivist_gap:The retrieved meeting passage only states that Alice will send the revised budget by Friday; it does not explicitly state a team decision about the revised budget itself.', 'claim_0_unsupported', 'claim_1_unsupported']
- limitations: ['a claim was left conflicting or unsupported: no single value is presented as settled for it']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 6, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'MED', 'claim_audit': [{'claim': 'The evidence does not state what the team decided about the revised budget.', 'status': 'unsupported', 'support_ids': [], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'claim_not_defensible'}, {'claim': 'The evidence does not state what the lecture said controls how much future rewards matter.', 'status': 'unsupported', 'support_ids': [], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'claim_not_defensible'}]}
- socket attempts: []
- breaker: None
- retry log: []
- checks: {"rounds_used == 2 (a real feedback round happened)": false, "status answered/partial": false, "citations >= 2 (both facts grounded)": false, "candidates survived the round cap": true, "all four evidence tiers recorded": true, "verdict sufficient=false in round 1 then true later": false, "verifier consulted at least twice": false, "a feedback round event exists": false}
- note: P2 observed: abstain/LOW, rounds_used=1, issues=['no_evidence_submitted_round_1']. The config number is NOT raised; the contract change (the cap counts tool decisions, and the wrap-up selection turn is not charged) is disclosed.

## M-1b-s3-strictest-round

Q: What did the team decide about the revised budget, and what did the lecture say controls how much future rewards matter?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: same scenario at ONE tool decision per round: the strictest reading of the P2 constraint (one search, then the round must close)
- issues: ["archivist_gap:No transcript passages were retrieved, so the team's decision about the revised budget cannot be settled.", "archivist_gap:No transcript passages were retrieved, so the lecture's statement about what controls how much future rewards matter cannot be settled."]
- limitations: ['no evidence was retrieved, so there was nothing to judge']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 0, 'candidate_count': 0, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: []
- breaker: None
- retry log: []
- checks: {"rounds_used == 2": false, "round cap actually gated a tool call": false, "status answered/partial": false, "candidates survived": false, "a tool call was denied by round_tool_cap_reached": false}
- note: Deliberately tighter than the P2 value, not looser: it tests whether the candidate tier plus wrap-up selection turn can carry an evidence gap when the Archivist gets exactly one retrieval.
