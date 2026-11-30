# PA3 submission sweep - suite s5 (2026-11-30 04:05Z), tree 234e64d

Model `qwen3.8-flash-next-iq3_s` over Strata (unmodified). Injected failures are labeled; failures are preserved, not retried away.

| scenario | injected | expected-to-fail | status | conf | rounds | wall s | calls | est/actual prompt tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M-2b-unresolved-conflict-answer-shape | - | - | partial | MED | 1 | 453 | 5 | 3253 / 2869 | 5/6 |
| M-4b-supersession-control | - | - | answered | HIGH | 1 | 251 | 4 | 2411 / 2031 | 4/4 |
| M-5b-consistent-evidence-control | - | - | answered | HIGH | 1 | 284 | 4 | 2549 / 2176 | 4/4 |

## M-2b-unresolved-conflict-answer-shape

- intent: the M-2 fixture again, to test the ANSWER SHAPE rule: M-2 reported the conflict in issues/limitations but published one side ('Monday') as the answer string
- injected: False
- prechecks: {}
- Q: When will Alice send the revised budget?
- A (partial/MED): The records disagree about Alice will send the revised budget on Monday.; no cited source resolves it, so no single value is settled - both sides are cited below
- issues: ["claim_0_supersession_time_unverified", "claim_0_conflict_sides_undeclared", "unresolved_conflict_answer_restructured"]
- limitations: ["a claim was left conflicting or unsupported: no single value is presented as settled for it", "records disagree and no cited source resolves it: the answer must name both sides"]
- investigation: {"complete": true, "reason": "archivist_submitted", "rounds_without_submit": [], "round_tool_cap_denials": 0, "selected_count": 1, "candidate_count": 2, "dropped_candidates": 0}
- grounding: {"verifier_contract": "ok", "definitive": false, "conflicts": 1, "resolved_conflicts": 0, "confidence_cap": "MED", "claim_audit": [{"claim": "Alice will send the revised budget on Monday.", "status": "conflicting", "support_ids": ["533b3bcf5e59"], "contradicting_ids": ["7bdc5b1d36d3"], "resolution": "explicit_supersession", "resolution_ids": ["533b3bcf5e59"], "grounds": "invalid", "alternatives": []}]}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 12000, "target_prompt_tokens": 8000, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 405, "before_compression": 405, "actual_prompt_tokens": 340, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 676, "before_compression": 676, "actual_prompt_tokens": 614, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 950, "before_compression": 950, "actual_prompt_tokens": 892, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1222, "before_compression": 1221, "actual_prompt_tokens": 1023, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}], "refused_stages": [], "calibration": {"pairs": 4, "estimate_total": 3253, "actual_total": 2869, "ratio_est_to_actual": 1.134, "conservative": true, "underestimated_cases": 0}}
- checks: {
 "the published answer states a disagreement": true,
 "both sides appear in the published answer": false,
 "not answered-at-HIGH": true,
 "a conflict was detected": true,
 "definitive is false": true,
 "both sides cited": true
}
- note: M-2 baseline (preserved): partial/MED, conflicts=1, both sides cited, answer string still 'Monday'. The final tree states the disagreement in the published answer itself, built from the Verifier's own declared sides.

## M-4b-supersession-control

- intent: control that must NOT regress into always-abstain: an explicit, cited, dated correction is admissible, so a definitive answer is allowed and the answer shape rule must not fire
- injected: False
- prechecks: {}
- Q: Who owns the dataset import now?
- A (answered/HIGH): Amir owns the dataset import now.
- issues: []
- limitations: []
- investigation: {"complete": true, "reason": "archivist_submitted", "rounds_without_submit": [], "round_tool_cap_denials": 0, "selected_count": 1, "candidate_count": 2, "dropped_candidates": 0}
- grounding: {"verifier_contract": "ok", "definitive": true, "conflicts": 0, "resolved_conflicts": 0, "confidence_cap": "HIGH", "claim_audit": [{"claim": "Amir currently owns the dataset import.", "status": "supported", "support_ids": ["b4db25b636a8"], "contradicting_ids": [], "resolution": "explicit_supersession", "resolution_ids": [], "grounds": "not_required"}]}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 12000, "target_prompt_tokens": 8000, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 404, "before_compression": 404, "actual_prompt_tokens": 339, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 712, "before_compression": 712, "actual_prompt_tokens": 614, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1295, "before_compression": 1294, "actual_prompt_tokens": 1078, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}], "refused_stages": [], "calibration": {"pairs": 3, "estimate_total": 2411, "actual_total": 2031, "ratio_est_to_actual": 1.187, "conservative": true, "underestimated_cases": 0}}
- checks: {
 "answer names the new owner (Amir)": true,
 "status answered": true,
 "the disagreement frame was not applied": true,
 "resolution grounds audited": true
}
- note: 

## M-5b-consistent-evidence-control

- intent: control: agreeing sources must not be turned into a manufactured conflict by the new answer-shape rule
- injected: False
- prechecks: {}
- Q: Until what time is the grad lab card reader open on weekdays?
- A (answered/HIGH): The grad lab card reader is open until midnight on weekdays.
- issues: []
- limitations: []
- investigation: {"complete": true, "reason": "archivist_submitted", "rounds_without_submit": [], "round_tool_cap_denials": 0, "selected_count": 2, "candidate_count": 2, "dropped_candidates": 0}
- grounding: {"verifier_contract": "ok", "definitive": true, "conflicts": 0, "resolved_conflicts": 0, "confidence_cap": "HIGH", "claim_audit": [{"claim": "The grad lab card reader is open until midnight on weekdays.", "status": "supported", "support_ids": ["173b4f1232f9", "b8fbb602020e"], "contradicting_ids": [], "resolution": "none", "resolution_ids": [], "grounds": "not_required"}]}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 12000, "target_prompt_tokens": 8000, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 410, "before_compression": 410, "actual_prompt_tokens": 345, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 709, "before_compression": 709, "actual_prompt_tokens": 618, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1430, "before_compression": 1430, "actual_prompt_tokens": 1213, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}], "refused_stages": [], "calibration": {"pairs": 3, "estimate_total": 2549, "actual_total": 2176, "ratio_est_to_actual": 1.171, "conservative": true, "underestimated_cases": 0}}
- checks: {
 "no conflict reported": true,
 "status answered": true,
 "answer carries the time": true,
 "no disagreement limitation added": true
}
- note: 
