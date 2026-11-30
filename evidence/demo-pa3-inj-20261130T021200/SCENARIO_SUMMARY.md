# PA3 submission sweep - suite inj (2026-11-30 02:12Z), tree 234e64d

Model `qwen3.8-flash-next-iq3_s` over Strata (unmodified). Injected failures are labeled; failures are preserved, not retried away.

| scenario | injected | expected-to-fail | status | conf | rounds | wall s | calls | est/actual prompt tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T-1-real-timeout-injection | injected | - | - | - | - | 1 | - | - / - | 3/8 |

## T-1-real-timeout-injection

- intent: force the external tool to time out and verify the full chain: retry classification, jittered backoff, the overall attempt deadline, breaker OPEN, then suppression of the next call
- injected: True - {"category": "Transient Infrastructure", "change": "UrllibTransport response timeout shortened to 0.6 s and the retry deadline to 6 s, against the REAL en.wikipedia.org endpoint over the real transport (no local stub, no mock, allow-list unchanged)", "deliberate": true}
- prechecks: {}
- Q: (no model involved)
- A (None/None): None
- issues: []
- limitations: []
- investigation: {}
- grounding: {}
- context: {}
- checks: {
 "every attempt timed out at the transport": true,
 "three real transport attempts on the first lookup": false,
 "the attempt deadline stopped the retry loop": false,
 "the breaker is OPEN after the failures": false,
 "the second lookup was suppressed without a socket": false,
 "only the real configured destination was contacted": true,
 "backoff was actually slept between attempts": false,
 "backoff delays stayed inside the configured cap": true
}
- note: 
