# PA3 submission sweep - suite s5 (2026-11-30 02:43Z), tree 234e64d

Model `qwen3.8-flash-next-iq3_s` over Strata (unmodified). Injected failures are labeled; failures are preserved, not retried away.

| scenario | injected | expected-to-fail | status | conf | rounds | wall s | calls | est/actual prompt tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M-2b-unresolved-conflict-answer-shape | - | - | partial | MED | 1 | 354 | 4 | 2207 / 2010 | 6/6 |
| M-4b-supersession-control | - | - | answered | HIGH | 1 | 331 | 5 | 3219 / 3301 | 4/4 |
| M-5b-consistent-evidence-control | - | - | abstain | LOW | 1 | 189 | 3 | 1080 / 963 | 2/4 |

## M-2b-unresolved-conflict-answer-shape

- intent: the M-2 fixture again, to test the ANSWER SHAPE rule: M-2 reported the conflict in issues/limitations but published one side ('Monday') as the answer string
- injected: False
- prechecks: {}
- Q: When will Alice send the revised budget?
- A (partial/MED): The records disagree about Alice will send the revised budget on Monday, not Friday. and no cited source settles it: (a) Alice will send the revised budget by Friday.; (b) Alice will send the revised budget on Monday, not Friday. Alice will send the revised budget on Monday, not Friday.
- issues: ["claim_0_supersession_time_unverified", "unresolved_conflict_answer_restructured"]
- limitations: ["a claim was left conflicting or unsupported: no single value is presented as settled for it", "records disagree and no cited source resolves it: the answer must name both sides"]
- investigation: {"complete": true, "reason": "archivist_submitted", "rounds_without_submit": [], "round_tool_cap_denials": 0, "selected_count": 1, "candidate_count": 2, "dropped_candidates": 0}
- grounding: {"verifier_contract": "ok", "definitive": false, "conflicts": 1, "resolved_conflicts": 0, "confidence_cap": "MED", "claim_audit": [{"claim": "Alice will send the revised budget on Monday, not Friday.", "status": "conflicting", "support_ids": ["533b3bcf5e59", "7bdc5b1d36d3"], "contradicting_ids": ["533b3bcf5e59", "7bdc5b1d36d3"], "resolution": "explicit_supersession", "resolution_ids": ["533b3bcf5e59"], "grounds": "invalid", "alternatives": [{"statement": "Alice will send the revised budget by Friday.", "evidence_ids": ["7bdc5b1d36d3"]}, {"statement": "Alice will send the revised budget on Monday, not Friday.", "evidence_ids": ["533b3bcf5e59"]}]}]}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 12000, "target_prompt_tokens": 8000, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 424, "before_compression": 424, "actual_prompt_tokens": 340, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 619, "before_compression": 619, "actual_prompt_tokens": 614, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1164, "before_compression": 1163, "actual_prompt_tokens": 1056, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}], "refused_stages": [], "calibration": {"pairs": 3, "estimate_total": 2207, "actual_total": 2010, "ratio_est_to_actual": 1.098, "conservative": true, "underestimated_cases": 0}}
- checks: {
 "the published answer states a disagreement": true,
 "both sides appear in the published answer": true,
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
- issues: ["claim_0_reclassified_conflicting"]
- limitations: []
- investigation: {"complete": true, "reason": "archivist_submitted", "rounds_without_submit": [], "round_tool_cap_denials": 0, "selected_count": 1, "candidate_count": 2, "dropped_candidates": 0}
- grounding: {"verifier_contract": "ok", "definitive": true, "conflicts": 1, "resolved_conflicts": 1, "confidence_cap": "HIGH", "claim_audit": [{"claim": "Amir owns the dataset import now.", "status": "conflicting", "support_ids": ["b4db25b636a8"], "contradicting_ids": ["461f4b775ce8"], "resolution": "explicit_supersession", "resolution_ids": ["b4db25b636a8"], "grounds": true, "reclassified": true, "alternatives": [{"statement": "Amir owns the dataset import now, effective this week.", "evidence_ids": ["b4db25b636a8"]}, {"statement": "Dana owns the dataset import this term.", "evidence_ids": ["461f4b775ce8"]}]}]}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 12000, "target_prompt_tokens": 8000, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 421, "before_compression": 421, "actual_prompt_tokens": 339, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 680, "before_compression": 680, "actual_prompt_tokens": 786, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 906, "before_compression": 906, "actual_prompt_tokens": 1065, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1212, "before_compression": 1211, "actual_prompt_tokens": 1111, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}], "refused_stages": [], "calibration": {"pairs": 4, "estimate_total": 3219, "actual_total": 3301, "ratio_est_to_actual": 0.975, "conservative": false, "underestimated_cases": 2}}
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
- A (abstain/LOW): I could not ground an answer in the available evidence.
- issues: ["verifier_contract_unmet:schema"]
- limitations: ["the Verifier never produced its required claim grounding (schema), so nothing on the board was judged"]
- investigation: {"complete": true, "reason": "archivist_submitted", "rounds_without_submit": [], "round_tool_cap_denials": 0, "selected_count": 2, "candidate_count": 2, "dropped_candidates": 0}
- grounding: {"verifier_contract": "unmet:schema", "definitive": false, "conflicts": 0, "resolved_conflicts": 0, "confidence_cap": "HIGH", "claim_audit": []}
- context: {"budget": {"enabled": true, "max_prompt_tokens": 12000, "target_prompt_tokens": 8000, "observation_char_cap": 1800, "observation_char_tiers": [600, 200], "excerpt_char_tiers": [400, 120], "max_observations": 12}, "decisions": [{"stage": "archivist_turn", "estimated_prompt_tokens": 431, "before_compression": 431, "actual_prompt_tokens": 345, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "archivist_turn", "estimated_prompt_tokens": 649, "before_compression": 649, "actual_prompt_tokens": 618, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}, {"stage": "verifier_pass", "estimated_prompt_tokens": 1309, "before_compression": 1309, "actual_prompt_tokens": null, "over_budget": false, "actions": [], "observations_dropped": 0, "observations_truncated": 0, "candidates_dropped": [], "excerpts_truncated": 0}], "refused_stages": [], "calibration": {"pairs": 2, "estimate_total": 1080, "actual_total": 963, "ratio_est_to_actual": 1.121, "conservative": true, "underestimated_cases": 0}}
- checks: {
 "no conflict reported": true,
 "status answered": false,
 "answer carries the time": false,
 "no disagreement limitation added": true
}
- note: 
