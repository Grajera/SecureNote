# PA3 P3 real-model scenarios - suite s5 (2026-11-29 21:52Z)

Model `qwen3.8-flash-next-iq3_s` over Strata, unmodified server; budgets at product defaults except the disclosed transport timeouts. Injected failures are labeled.

| scenario | injected | status | conf | rounds | wall ms | calls | sockets | breaker | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M-5-s5-consistent-evidence | - | answered | HIGH | 1 | 158277 | 4 | 0 | - | 4/4 |

## M-5-s5-consistent-evidence

Q: Until what time is the grad lab card reader open on weekdays?

A (answered/HIGH): The grad lab card reader is open until midnight on weekdays.

- intent: consistent-evidence control: agreeing sources must not be turned into a manufactured conflict
- issues: []
- limitations: []
- investigation: {'complete': True, 'reason': 'archivist_submitted', 'rounds_without_submit': [], 'round_tool_cap_denials': 0, 'selected_count': 2, 'candidate_count': 2, 'dropped_candidates': 0}
- grounding: {'verifier_contract': 'ok', 'definitive': True, 'conflicts': 0, 'resolved_conflicts': 0, 'confidence_cap': 'HIGH', 'claim_audit': [{'claim': 'The grad lab card reader is open until midnight on weekdays.', 'status': 'supported', 'support_ids': ['173b4f1232f9', 'b8fbb602020e'], 'contradicting_ids': [], 'resolution': 'none', 'resolution_ids': [], 'grounds': 'not_required'}]}
- socket attempts: []
- breaker: None
- retry log: []
- checks: {"no conflict reported": true, "status answered": true, "answer carries the time": true, "no disagreement limitation injected": true}
- note: 
