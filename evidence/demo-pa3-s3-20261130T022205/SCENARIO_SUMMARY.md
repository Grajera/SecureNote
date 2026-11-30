# PA3 submission sweep - suite s3 (2026-11-30 02:28Z), tree 234e64d

Model `qwen3.8-flash-next-iq3_s` over Strata (unmodified). Injected failures are labeled; failures are preserved, not retried away.

| scenario | injected | expected-to-fail | status | conf | rounds | wall s | calls | est/actual prompt tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M-1d-s3-final-tree | - | - | abstain | LOW | 1 | 403 | 4 | 1426 / 1423 | 1/7 |

## M-1d-s3-final-tree

- intent: the F-3 rerun on the final tree: revised Verdict contract, field-level repair feedback, two-tier evidence and the context budget, with the P2 round cap value (2) kept verbatim
- injected: False
- prechecks: {}
- Q: What did the team decide about the revised budget, and what did the lecture say controls how much future rewards matter?
- A (abstain/LOW): I could not ground an answer in the available evidence.
- issues: ["archivist_gap:No retrieved passage explicitly states what the team decided about the revised budget.", "archivist_gap:No retrieved lecture passage states what controls how much future rewards matter.", "verifier_contract_unmet:schema"]
- limitations: ["the Verifier never produced its required claim grounding (schema), so nothing on the board was judged"]
- investigation: {"complete": true, "reason": "archivist_submitted", "rounds_without_submit": [], "round_tool_cap_denials": 0, "selected_count": 1, "candidate_count": 1, "dropped_candidates": 0}
- grounding: {"verifier_contract": "unmet:schema", "definitive": false, "conflicts": 0, "resolved_conflicts": 0, "confidence_cap": "HIGH", "claim_audit": []}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 12000, "target_prompt_tokens": 8000, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 450, "before_compression": 450, "actual_prompt_tokens": 355, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 553, "before_compression": 553, "actual_prompt_tokens": 527, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 423, "before_compression": 423, "actual_prompt_tokens": 541, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1079, "before_compression": 1079, "actual_prompt_tokens": null, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}], "refused_stages": [], "calibration": {"pairs": 3, "estimate_total": 1426, "actual_total": 1423, "ratio_est_to_actual": 1.002, "conservative": false, "underestimated_cases": 1}}
- checks: {
 "rounds_used == 2 (a real Verifier-driven feedback round happened)": false,
 "status answered/partial": false,
 "citations >= 2 (both facts grounded)": false,
 "candidates survived the round cap": true,
 "the Verifier contract was met": false,
 "a feedback round event exists": false,
 "verdict sufficient=false in round 1": false
}
- note: P2 baseline: abstain/LOW, rounds_used=1. M-1a/M-1b/M-1c are preserved failures (F-1, F-3). F-3's remaining mechanism was an insufficient Verdict with no `request` that the repair loop could not correct; repair_reason() now names the missing field. This run is preserved either way - nothing here is retried until it passes.
