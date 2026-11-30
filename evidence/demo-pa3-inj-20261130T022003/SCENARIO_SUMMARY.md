# PA3 submission sweep - suite inj (2026-11-30 02:20Z), tree 234e64d

Model `qwen3.8-flash-next-iq3_s` over Strata (unmodified). Injected failures are labeled; failures are preserved, not retried away.

| scenario | injected | expected-to-fail | status | conf | rounds | wall s | calls | est/actual prompt tok | checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T-1-real-timeout-injection | injected | - | - | - | - | 1 | - | - / - | 11/11 |
| F-1-permanent-host-config-injection | injected | - | - | - | - | 0 | - | - / - | 5/7 |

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
 "the retry loop ended on a stated bound, not silently": true,
 "the breaker is OPEN after the consecutive failures": true,
 "the next lookup was suppressed with no new socket": true,
 "exactly the authorized attempts went out": true,
 "only the configured real destination was contacted": true,
 "backoff was actually slept between attempts": true,
 "backoff delays stayed inside the configured cap": true,
 "the suppression is counted, not just logged": true
}
- note: 

## F-1-permanent-host-config-injection

- intent: a permanently misconfigured destination is not a transient timeout: the call is refused before any socket, with an explicit code, and the failure is not retried
- injected: True - {"category": "Permanent Infrastructure", "change": "the adapter allow-list and the outbound-policy allow-list are configured with non-overlapping hosts, so the reachable destination set is empty", "deliberate": true}
- prechecks: {}
- Q: (no model involved)
- A (None/None): None
- issues: []
- limitations: []
- investigation: {}
- grounding: {}
- context: {}
- checks: {
 "the policy-allowed host is refused by the adapter, permanently": true,
 "the adapter-only host cannot even be named (schema denial)": false,
 "zero sockets were opened": true,
 "no retry was attempted for a permanent code": true,
 "the code is classified permanent, not transient": true,
 "the breaker never tripped (a config fault is not an outage)": true,
 "the destination set shown to the model is one the adapter can serve": false
}
- note: 
