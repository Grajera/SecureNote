# PA3 submission sweep - suite s3 (2026-11-30 03:48Z), tree 234e64d

Model `qwen3.8-flash-next-iq3_s` over Strata (unmodified). Injected failures are labeled; failures are preserved, not retried away.

| scenario | injected | expected-to-fail | status | conf | rounds | wall s | calls | est/actual prompt tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M-1d-s3-final-tree | - | - | failed_model | LOW | 1 | 928 | 8 | 4819 / 4625 | 3/7 |

## M-1d-s3-final-tree

- intent: the F-3 rerun on the final tree: revised Verdict contract, field-level repair feedback, two-tier evidence and the context budget, with the P2 round cap value (2) kept verbatim
- injected: False
- prechecks: {}
- Q: What did the team decide about the revised budget, and what did the lecture say controls how much future rewards matter?
- A (failed_model/LOW): 
- issues: ["archivist_gap:The retrieved passage does not explicitly state the team's decision about the revised budget.", "archivist_gap:No retrieved passage addresses what the lecture said controls how much future rewards matter.", "claim_1_unsupported", "claim_2_unsupported", "archivist_gap:No lecture passage was retrieved about what controls how much future rewards matter.", "archivist_gap:The retrieved meeting passage only states that Alice will send the revised budget by Friday; it does not explicitly state a team decision about the revised budget.", "model_failure_verifier:deadline"]
- limitations: []
- investigation: {"complete": false, "reason": "not_started"}
- grounding: {"verifier_contract": "ok", "definitive": false, "conflicts": 0, "resolved_conflicts": 0, "confidence_cap": "HIGH", "claim_audit": []}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 12000, "target_prompt_tokens": 8000, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 422, "before_compression": 422, "actual_prompt_tokens": 355, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 573, "before_compression": 573, "actual_prompt_tokens": 527, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 506, "before_compression": 506, "actual_prompt_tokens": 541, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1098, "before_compression": 1097, "actual_prompt_tokens": 966, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 422, "before_compression": 422, "actual_prompt_tokens": 355, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 573, "before_compression": 573, "actual_prompt_tokens": 527, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 1225, "before_compression": 1225, "actual_prompt_tokens": 1354, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}], "refused_stages": [], "calibration": {"pairs": 7, "estimate_total": 4819, "actual_total": 4625, "ratio_est_to_actual": 1.042, "conservative": false, "underestimated_cases": 2}}
- checks: {
 "rounds_used == 2 (a real Verifier-driven feedback round happened)": false,
 "status answered/partial": false,
 "citations >= 2 (both facts grounded)": false,
 "candidates survived the round cap [check error: KeyError]": false,
 "the Verifier contract was met": true,
 "a feedback round event exists": true,
 "verdict sufficient=false in round 1": true
}
- note: P2 baseline: abstain/LOW, rounds_used=1. M-1a/M-1b/M-1c are preserved failures (F-1, F-3). F-3's remaining mechanism was an insufficient Verdict with no `request` that the repair loop could not correct; repair_reason() now names the missing field. This run is preserved either way - nothing here is retried until it passes.
