# PA3 submission sweep - suite inj (2026-11-30 02:14Z), tree 234e64d

Model `qwen3.8-flash-next-iq3_s` over Strata (unmodified). Injected failures are labeled; failures are preserved, not retried away.

| scenario | injected | expected-to-fail | status | conf | rounds | wall s | calls | est/actual prompt tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T-1-real-timeout-injection | injected | - | - | - | - | 1 | - | - / - | 10/11 |

## T-1-real-timeout-injection

- intent: force the external tool to time out and verify the full chain: retry classification, jittered backoff, the overall attempt deadline, breaker OPEN, then suppression of the next call
- injected: True - {"category": "Transient Infrastructure", "change": "UrllibTransport connect/response timeouts shortened from the shipped 4 s / 8 s to 0.02 s, and the retry deadline to 6 s, against the REAL en.wikipedia.org endpoint over the real transport (no local stub, no mock, allow-list unchanged). A pre-run control at the shipped timeouts shows the same endpoint answering, so the fault is attributable to the value we changed.", "deliberate": true}
- prechecks: {}
- Q: (no model involved)
- A (None/None): None
- issues: []
- limitations: []
- investigation: {}
- grounding: {}
- context: {}
- checks: {
 "the destination answers at the shipped timeouts, so the fault is the value we changed": true,
 "every injected attempt timed out at the transport": true,
 "three real transport attempts were made": true,
 "the retry loop ended on a stated bound, not silently": false,
 "the breaker is OPEN after the consecutive failures": true,
 "the next lookup was suppressed with no new socket": true,
 "exactly the authorized attempts went out": true,
 "only the configured real destination was contacted": true,
 "backoff was actually slept between attempts": true,
 "backoff delays stayed inside the configured cap": true,
 "the suppression is counted, not just logged": true
}
- note: 
