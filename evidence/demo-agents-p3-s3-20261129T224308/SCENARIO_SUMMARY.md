# PA3 P3 real-model scenarios - suite s3 (2026-11-29 22:56Z)

Model `qwen3.8-flash-next-iq3_s` over Strata, unmodified server; budgets at product defaults except the disclosed transport timeouts. Injected failures are labeled.

| scenario | injected | status | conf | rounds | wall ms | calls | sockets | breaker | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M-1a-s3-original-config | - | abstain | LOW | 1 | 522616 | 4 | 0 | - | 2/8 |
| M-1b-s3-strictest-round | - | abstain | LOW | 1 | 303010 | 3 | 0 | - | 1/5 |

## M-1a-s3-original-config

Q: What did the team decide about the revised budget, and what did the lecture say controls how much future rewards matter?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: P2 S3 rerun, ORIGINAL config value verbatim (2 decisions/round): the round cap is now live (it was a dead counter in P2), and retrieved candidates survive the cap
- issues: ['archivist_gap:The retrieved passage only says Alice will send the revised budget by Friday; it does not state what the team decided about the revised budget.', "archivist_gap:No retrieved passage addresses the lecture's statement about what controls how much future rewards matter.", 'verifier_contract_unmet:schema']
- limitations: ['the Verifier never produced its required claim grounding (schema), so nothing on the board was judged']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 1, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'unmet:schema', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: []
- breaker: None
- retry log: []
- checks: {"rounds_used == 2 (a real feedback round happened)": false, "status answered/partial": false, "citations >= 2 (both facts grounded)": false, "candidates survived the round cap": true, "all four evidence tiers recorded": true, "verdict sufficient=false in round 1 then true later": false, "verifier consulted at least twice": false, "a feedback round event exists": false}
- note: P2 observed: abstain/LOW, rounds_used=1, issues=['no_evidence_submitted_round_1']. The config number is NOT raised; the contract change (the cap counts tool decisions, and the wrap-up selection turn is not charged) is disclosed.

## M-1b-s3-strictest-round

Q: What did the team decide about the revised budget, and what did the lecture say controls how much future rewards matter?

A (abstain/LOW): I could not ground an answer in the available evidence.

- intent: same scenario at ONE tool decision per round: the strictest reading of the P2 constraint (one search, then the round must close)
- issues: ["archivist_gap:The retrieved passage only says Alice will send the revised budget by Friday; it does not clearly state the team's decision about the revised budget.", 'archivist_gap:No retrieved lecture passage was found to support what controls how much future rewards matter.', 'verifier_contract_unmet:schema']
- limitations: ['the Verifier never produced its required claim grounding (schema), so nothing on the board was judged']
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 1, 'candidate_count': 1, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'unmet:schema', 'definitive': False, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': []}
- socket attempts: []
- breaker: None
- retry log: []
- checks: {"rounds_used == 2": false, "round cap actually gated a tool call": false, "status answered/partial": false, "candidates survived": true, "a tool call was denied by round_tool_cap_reached": false}
- note: Deliberately tighter than the P2 value, not looser: it tests whether the candidate tier plus wrap-up selection turn can carry an evidence gap when the Archivist gets exactly one retrieval.
