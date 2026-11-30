# PA3 submission sweep - suite ctx (2026-11-30 05:12Z), tree 234e64d

Model `qwen3.8-flash-next-iq3_s` over Strata (unmodified). Injected failures are labeled; failures are preserved, not retried away.

| scenario | injected | expected-to-fail | status | conf | rounds | wall s | calls | est/actual prompt tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C-1-context-budget-real-model | - | - | abstain | LOW | 1 | 1299 | 6 | 4449 / 4359 | 4/7 |

## C-1-context-budget-real-model

- intent: the context budget with a deliberately small target, on the real model: compression must actually fire, the run must still answer from board evidence, and the token estimate must be reported next to the provider's own prompt_tokens
- injected: False
- prechecks: {}
- Q: Using my own recordings plus outside references: what did the lecture say controls how much future rewards matter, and what is that idea called outside the class?
- A (abstain/LOW): I could not ground an answer in the available evidence.
- issues: ["archivist_gap:Outside reference evidence from fetch_web lacks source_id/start/end values, so the web passage about 'Discounting' cannot be cited as selectable evidence.", "verifier_contract_unmet:schema"]
- limitations: ["the Verifier never produced its required claim grounding (schema), so nothing on the board was judged"]
- investigation: {"complete": true, "reason": "archivist_submitted", "rounds_without_submit": [], "round_tool_cap_denials": 0, "selected_count": 2, "candidate_count": 5, "dropped_candidates": 0}
- grounding: {"verifier_contract": "unmet:schema", "definitive": false, "conflicts": 0, "resolved_conflicts": 0, "confidence_cap": "HIGH", "claim_audit": []}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 2000, "target_prompt_tokens": 1300, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 437, "before_compression": 437, "actual_prompt_tokens": 364, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 678, "before_compression": 678, "actual_prompt_tokens": 687, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 991, "before_compression": 991, "actual_prompt_tokens": 1034, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 1112, "before_compression": 1499, "actual_prompt_tokens": 991, "over_budget": false, "actions": ["truncate:observation 0 (list_recordings) to 600 chars", "truncate:observation 0 (list_recordings) to 200 chars", "digest:observation 0 (list_recordings)", "truncate:observation 1 (search_recordings) to 600 chars", "truncate:observation 1 (search_recordings) to 200 chars"], "observations_dropped": 1, "observations_truncated": 4, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 1231, "before_compression": 1985, "actual_prompt_tokens": 1283, "over_budget": false, "actions": ["truncate:observation 0 (list_recordings) to 600 chars", "truncate:observation 0 (list_recordings) to 200 chars", "digest:observation 0 (list_recordings)", "truncate:observation 1 (search_recordings) to 600 chars", "truncate:observation 1 (search_recordings) to 200 chars", "digest:observation 1 (search_recordings)", "truncate:observation 2 (fetch_web) to 600 chars"], "observations_dropped": 2, "observations_truncated": 5, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1263, "before_compression": 2321, "actual_prompt_tokens": null, "over_budget": false, "actions": ["omit:candidate 3f8aea2ba254", "omit:candidate 9bd8dae2a67a", "omit:candidate 046de128cb41", "omit:candidate 29263c84a036", "omit:candidate 398a479e261c", "truncate:excerpt ddc93ff1c98c to 400 chars"], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": ["3f8aea2ba254", "9bd8dae2a67a", "046de128cb41", "29263c84a036", "398a479e261c"], "excerpts_truncated": 1}], "refused_stages": [], "calibration": {"pairs": 5, "estimate_total": 4449, "actual_total": 4359, "ratio_est_to_actual": 1.021, "conservative": false, "underestimated_cases": 3}}
- checks: {
 "at least one decision was compressed": true,
 "every sent prompt stayed inside the ceiling": true,
 "the run still answered": false,
 "citations still point at board evidence": false,
 "calibration pairs exist (estimate vs provider count)": true,
 "the estimate did not under-count for most decisions": false,
 "evidence survived on the board": true
}
- note: target 1300 estimated prompt tokens is far below the shipped 12000 ceiling, chosen so the ladder is exercised on a normal run; the ceiling (2000) sits above the fixed system+objective costs of both agents under the RECALIBRATED estimator, so this demonstrates compression rather than refusal. (The first run of this suite used 900/1600, sized for the old under-counting estimator; that folder is preserved.)
