# Real two-agent scenario summary (2026-11-29 16:42Z)

| scenario | status | conf | rounds | wall ms | model calls | prompt tok | compl tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S1-single-recording | answered | HIGH | 1 | 121073 | 4 | 998 | 526 | 2/2 |
| S2-multi-recording | answered | HIGH | 1 | 119196 | 5 | 2076 | 1986 | 2/2 |
| S3-feedback-round | abstain | LOW | 1 | 97798 | 3 | 953 | 905 | 0/2 |
| S4-no-evidence | abstain | LOW | 1 | 200401 | 5 | 2728 | 1645 | 3/3 |
| S5-contradiction | answered | MED | 1 | 327373 | 4 | 1170 | 1838 | 1/2 |

## S1-single-recording

Q: When will Alice send the revised budget?

A (answered/HIGH): Alice will send the revised budget by Friday.

issues: []

## S2-multi-recording

Q: What did the team decide about the revised budget, and what did the lecture say controls how much future rewards matter?

A (answered/HIGH): The team decided that "Alice will send the revised budget by Friday." The lecture said that "the discount factor controls how much future rewards matter."

issues: []

## S3-feedback-round

Q: What did the team decide about the revised budget, and what did the lecture say controls how much future rewards matter?

A (abstain/LOW): I could not ground an answer in the available evidence.

issues: ['no_evidence_submitted_round_1']

## S4-no-evidence

Q: How many people attended the project schedule meeting?

A (abstain/LOW): I could not ground an answer in the available evidence.

issues: ['no_evidence_submitted_round_1']

## S5-contradiction

Q: When will Alice send the revised budget?

A (answered/MED): Monday

issues: []
