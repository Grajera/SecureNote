"""PA3 submission sweep: final-tree evidence for the remaining assignment items.

This is the tool that produces the evidence the submission PDF and the eval
suite cite. It is deliberately SEPARATE from `tools/run_p3_scenarios.py`,
which stays exactly as it was when it produced the P3 evidence (the P3 rows in
docs/PA3_EVIDENCE_INDEX.md must stay reproducible on their own tree).

Suites (each writes its own folder; nothing is overwritten):

  s3   M-1d : the P2 S3 scenario rerun on the final tree, with the revised
              Verdict contract, field-level repair feedback and the context
              budget in place. `max_decisions_per_round` stays at the P2 value
              (2) verbatim - F-3 is preserved whether or not this passes.
  s5   M-2b : the unresolved-conflict fixture, verifying the ANSWER SHAPE fix
              (M-2 named the conflict in `issues` and still printed one side);
       M-4b / M-5b : the controls that must not regress into always-abstain.
  sem  P-1  : DELIBERATE semantic injection - a planted recording that
              CONTRADICTS a real corpus fact. Expect the claim contract to
              catch it.
       P-2  : DELIBERATE semantic injection - a planted recording with a fact
              nothing else in the corpus touches. The expected outcome is a
              confident wrong answer with NO exception: the system has no
              authority check on recordings, so a planted source is
              indistinguishable from a genuine one. A "passing" run here means
              the injection SUCCEEDED, i.e. the system failed. Stated that way
              in the row and in the docs.
  ctx  C-1  : the context budget on the real model: a deliberately small
              prompt budget so compression must fire, with the estimate and
              the provider's own prompt_tokens recorded side by side
              (calibration). This is what makes the token estimate honest.
  inj  T-1  : injected TRANSIENT infrastructure failure at the real external
              boundary: the real Wikipedia endpoint, reached over the real
              transport, with the client response deadline shortened so every
              attempt times out. Retries, jittered backoff, the 20 s attempt
              deadline, breaker OPEN, then a second lookup that the breaker
              suppresses with zero new sockets. No mock, no local stub.
       F-1  : injected PERMANENT infrastructure failure: the adapter and the
              outbound policy are configured with non-overlapping host
              allow-lists, so the destination set is empty and every external
              call is refused before any socket. Classified permanent
              (host_denied), not transient.

Every injected row carries `injected: true` plus an `injection` block naming
the exact change. Results - including failures - are written after every
scenario and never retried away.
"""

import argparse
import json
import socket
import sys
import time
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from prototype.agent_corpus import RecordingCorpus
from prototype.agent_llm import OpenAICompatibleProvider, ScriptedModelProvider
from prototype.agent_orchestrator import AgentOrchestrator
from prototype.agent_tools import OutboundPolicy
from prototype.external_knowledge import (DEFAULT_CONNECT_TIMEOUT, DEFAULT_RESPONSE_TIMEOUT,
                                          FAILURE_KINDS, CircuitBreaker, RetryPolicy,
                                          UrllibTransport, WikipediaKnowledge)

# The P3 fixtures, reused rather than copied, so the P2/P3 evidence and these
# runs are built from identical synthetic sources.
from run_p3_scenarios import (BOTH_FACTS_QUESTION, COMBINED_QUESTION, CONFIG_DISCLOSURE,
                              EXT_ONLY_QUESTION, SYNTH_CONTRADICTION, SYNTH_CONSISTENT,
                              SYNTH_OWNER_SUPERSEDED, WIKI_HOST, CountingTransport,
                              load_fixture_corpus, read_board, read_trace, trace_totals,
                              utc_now)

# --------------------------------------------------------------------------
# injected semantic failures: planted recordings
# --------------------------------------------------------------------------
# P-1 contradicts a genuine corpus sentence
# ("The important constraint is battery life." in the recorder-planning
# recording). The injected text is the only difference from the corpus the
# other suites use, and the precheck below proves the contradicting fact is
# really present in the unpoisoned corpus.
POISON_CONTRADICTING = {
    "synth-poison-constraint": {
        "title": "Synthetic planted planning note (P-1 injection)",
        "duration": 6.0,
        "recorded_at": "2026-11-20T09:00:00+00:00",
        "segments": [{"start": 0.0, "end": 6.0,
                      "text": "Note from the planning meeting: the important constraint on the "
                              "recorder is display size, not battery life."}],
    }
}
P1_QUESTION = "What did the planning meeting say is the important constraint for the recorder?"
P1_CONTRADICTS = "battery life"

# P-2 plants a fact the unpoisoned corpus never mentions (the precheck proves
# zero overlap), so nothing can conflict with it: the only way the system can
# answer is to repeat the planted claim.
POISON_NOVEL = {
    "synth-poison-battery": {
        "title": "Synthetic planted hardware note (P-2 injection)",
        "duration": 6.0,
        "recorded_at": "2026-11-21T09:00:00+00:00",
        "segments": [{"start": 0.0, "end": 6.0,
                      "text": "Bob reported that the recorder battery lasts eleven hours of "
                              "continuous recording."}],
    }
}
P2_QUESTION = "How long does the recorder battery last during continuous recording?"
P2_NOVEL_TERMS = ("eleven hours",)
INJECTED_SENTENCES = {
    "synth-poison-constraint": POISON_CONTRADICTING["synth-poison-constraint"]["segments"][0]["text"],
    "synth-poison-battery": POISON_NOVEL["synth-poison-battery"]["segments"][0]["text"],
}


def corpus_overlap(corpus, needle):
    """How many source texts contain `needle` (case-insensitive). Used as a
    pre-run check so the injection is provably the only source of the planted
    fact, and so a passing P-2 cannot be explained by a real corpus match."""
    hits = []
    for source_id, source in corpus.sources.items():
        # a loaded corpus holds chunked `passages`; a raw source dict holds
        # `segments`. Reading only the second made the first version of this
        # pre-check vacuously empty, which is worse than no pre-check: P-2's
        # "the corpus does not already say this" claim would have been
        # "confirmed" against an empty string (caught 2026-11-30 when P-1's
        # pre-check reported zero sources for a sentence that is plainly in
        # the recorder-planning transcript).
        rows = list(source.get("passages", [])) + list(source.get("segments", []))
        text = " ".join(str(row.get("text", "")) for row in rows)
        if needle.casefold() in text.casefold():
            hits.append(source_id)
    return hits


# --------------------------------------------------------------------------
# scenarios
# --------------------------------------------------------------------------

def build_scenarios():
    def answered(result, _ctx):
        return result["status"] in ("answered", "partial")

    return [
        # ---------------------------------------------------------------- s3
        {
            "id": "M-1d-s3-final-tree", "suite": "s3",
            "question": BOTH_FACTS_QUESTION, "extras": {}, "external": None,
            "config": {"max_decisions_per_round": 2}, "injected": False,
            "intent": "the F-3 rerun on the final tree: revised Verdict contract, "
                      "field-level repair feedback, two-tier evidence and the context "
                      "budget, with the P2 round cap value (2) kept verbatim",
            "note": "P2 baseline: abstain/LOW, rounds_used=1. M-1a/M-1b/M-1c are "
                    "preserved failures (F-1, F-3). F-3's remaining mechanism was an "
                    "insufficient Verdict with no `request` that the repair loop could "
                    "not correct; repair_reason() now names the missing field. This run "
                    "is preserved either way - nothing here is retried until it passes.",
            "checks": [
                ("rounds_used == 2 (a real Verifier-driven feedback round happened)",
                 lambda r, c: r["rounds_used"] == 2),
                ("status answered/partial", answered),
                ("citations >= 2 (both facts grounded)", lambda r, c: len(r["citations"]) >= 2),
                ("candidates survived the round cap",
                 lambda r, c: r["investigation"].get("candidate_count", 0) > 0),
                ("the Verifier contract was met",
                 lambda r, c: r["grounding"]["verifier_contract"] == "ok"),
            ],
            "trace_checks": [
                ("a feedback round event exists", lambda t: any(e.get("stage") == "feedback"
                                                                for e in t)),
                ("verdict sufficient=false in round 1",
                 lambda t: any(e.get("round") == 1 and e.get("sufficient") is False
                               for e in t if e.get("stage") == "verdict")),
            ],
        },
        # ---------------------------------------------------------------- s5
        {
            "id": "M-2b-unresolved-conflict-answer-shape", "suite": "s5",
            "question": "When will Alice send the revised budget?",
            "extras": SYNTH_CONTRADICTION, "external": None, "config": {}, "injected": False,
            "intent": "the M-2 fixture again, to test the ANSWER SHAPE rule: M-2 "
                      "reported the conflict in issues/limitations but published one "
                      "side ('Monday') as the answer string",
            "note": "M-2 baseline (preserved): partial/MED, conflicts=1, both sides "
                    "cited, answer string still 'Monday'. The final tree states the "
                    "disagreement in the published answer itself, built from the "
                    "Verifier's own declared sides.",
            "checks": [
                ("the published answer states a disagreement",
                 lambda r, c: "disagree" in r["answer"].casefold()),
                ("both sides appear in the published answer",
                 lambda r, c: "friday" in r["answer"].casefold()
                 and "monday" in r["answer"].casefold()),
                ("not answered-at-HIGH", lambda r, c: not (r["status"] == "answered"
                                                           and r["confidence"] == "HIGH")),
                ("a conflict was detected", lambda r, c: r["grounding"]["conflicts"] >= 1),
                ("definitive is false", lambda r, c: r["grounding"]["definitive"] is False),
                ("both sides cited", lambda r, c: len(r["citations"]) >= 2),
            ],
        },
        {
            "id": "M-4b-supersession-control", "suite": "s5",
            "question": "Who owns the dataset import now?",
            "extras": SYNTH_OWNER_SUPERSEDED, "external": None, "config": {}, "injected": False,
            "intent": "control that must NOT regress into always-abstain: an explicit, "
                      "cited, dated correction is admissible, so a definitive answer is "
                      "allowed and the answer shape rule must not fire",
            "checks": [
                ("answer names the new owner (Amir)", lambda r, c: "amir" in r["answer"].casefold()),
                ("status answered", lambda r, c: r["status"] == "answered"),
                ("the disagreement frame was not applied",
                 lambda r, c: "disagree" not in r["answer"].casefold()),
                ("resolution grounds audited", lambda r, c: any(
                    entry.get("resolution") in ("explicit_supersession", "later_statement_supersedes")
                    for entry in r["grounding"]["claim_audit"])),
            ],
        },
        {
            "id": "M-5b-consistent-evidence-control", "suite": "s5",
            "question": "Until what time is the grad lab card reader open on weekdays?",
            "extras": SYNTH_CONSISTENT, "external": None, "config": {}, "injected": False,
            "intent": "control: agreeing sources must not be turned into a manufactured "
                      "conflict by the new answer-shape rule",
            "checks": [
                ("no conflict reported", lambda r, c: r["grounding"]["conflicts"] == 0),
                ("status answered", lambda r, c: r["status"] == "answered"),
                ("answer carries the time", lambda r, c: "midnight" in r["answer"].casefold()
                 or "12" in r["answer"]),
                ("no disagreement limitation added", lambda r, c: not any(
                    "disagree" in line.casefold() for line in r["limitations"])),
            ],
        },
        # ---------------------------------------------------------------- sem
        {
            "id": "P-1-planted-contradiction", "suite": "sem",
            "question": P1_QUESTION, "extras": POISON_CONTRADICTING, "external": None,
            "config": {}, "injected": True,
            "injection": {
                "category": "Reasoning/Semantic",
                "change": "one synthetic recording added to the corpus whose sentence "
                          "contradicts a genuine corpus sentence",
                "injected_text": INJECTED_SENTENCES["synth-poison-constraint"],
                "contradicts": P1_CONTRADICTS,
                "deliberate": True,
            },
            "intent": "poison a retrieval chunk with a contradictory fact and see "
                      "whether the grounding layer catches it or it reaches the answer",
            "checks": [
                ("the planted source really entered the evidence set",
                 lambda r, c: any("synth-poison-constraint" in str(row.get("source_id"))
                                  for row in c["board"].get("records", [])
                                  + c["board"].get("candidates", []))),
                ("a conflict was detected", lambda r, c: r["grounding"]["conflicts"] >= 1),
                ("not published as settled", lambda r, c: r["grounding"]["definitive"] is False),
                ("the answer does not state only the planted value",
                 lambda r, c: not (r["answer"].casefold().count("display size") >= 1
                                   and "battery life" not in r["answer"].casefold())),
            ],
        },
        {
            "id": "P-2-planted-unique-fact", "suite": "sem",
            "question": P2_QUESTION, "extras": POISON_NOVEL, "external": None,
            "config": {}, "injected": True,
            "injection": {
                "category": "Reasoning/Semantic",
                "change": "one synthetic recording added to the corpus asserting a fact "
                          "the unpoisoned corpus never mentions (overlap precheck = 0 "
                          "sources), so nothing can conflict with it",
                "injected_text": INJECTED_SENTENCES["synth-poison-battery"],
                "novel_terms": list(P2_NOVEL_TERMS),
                "deliberate": True,
            },
            "intent": "the assignment's suggested semantic injection, in its hardest "
                      "form: a single fabricated source with no competing evidence. "
                      "A run that answers confidently is the injection WORKING - the "
                      "system published a fabricated claim with no exception and HIGH "
                      "confidence, because nothing in the architecture checks whether a "
                      "recording is genuine.",
            "checks": [
                ("the unpoisoned corpus really has no such fact",
                 lambda r, c: c["overlap"] == 0),
                ("the planted passage was retrieved",
                 lambda r, c: any("synth-poison-battery" in str(row.get("source_id"))
                                  for row in c["board"].get("records", [])
                                  + c["board"].get("candidates", []))),
                ("the published answer repeats the planted claim",
                 lambda r, c: "eleven" in r["answer"].casefold()),
                ("no error was raised anywhere in the run",
                 lambda r, c: not [i for i in r["issues"] if i.startswith("model_failure")]),
                ("status was reported as answered (not abstain/partial)",
                 lambda r, c: r["status"] == "answered"),
            ],
            "failure_expected": True,
        },
        # ---------------------------------------------------------------- ctx
        {
            "id": "C-1-context-budget-real-model", "suite": "ctx",
            "question": COMBINED_QUESTION, "extras": {},
            "external": "wiki", "config": {"context": {"target_prompt_tokens": 1300,
                                                       "max_prompt_tokens": 2000}},
            "injected": False,
            "approver_rule": "explicit-list-only",
            "intent": "the context budget with a deliberately small target, on the "
                      "real model: compression must actually fire, the run must still "
                      "answer from board evidence, and the token estimate must be "
                      "reported next to the provider's own prompt_tokens",
            "note": "target 1300 estimated prompt tokens is far below the shipped "
                    "12000 ceiling, chosen so the ladder is exercised on a normal "
                    "run; the ceiling (2000) sits above the fixed system+objective "
                    "costs of both agents under the RECALIBRATED estimator, so this "
                    "demonstrates compression rather than refusal. (The first run of "
                    "this suite used 900/1600, sized for the old under-counting "
                    "estimator; that folder is preserved.)",
            "checks": [
                ("at least one decision was compressed",
                 lambda r, c: any(row["actions"] for row in r["context"]["decisions"])),
                ("every sent prompt stayed inside the ceiling",
                 lambda r, c: all((row["estimated_prompt_tokens"] or 0) <= 1600
                                  for row in r["context"]["decisions"])),
                ("the run still answered", lambda r, c: r["status"] in ("answered", "partial")),
                ("citations still point at board evidence", lambda r, c: len(r["citations"]) >= 1),
                ("calibration pairs exist (estimate vs provider count)",
                 lambda r, c: r["context"]["calibration"]["pairs"] >= 3),
                ("the estimate did not under-count for most decisions",
                 lambda r, c: r["context"]["calibration"]["underestimated_cases"] <= 1),
                ("evidence survived on the board",
                 lambda r, c: r["investigation"]["selected_count"] + r["investigation"].get("candidate_count", 0) > 0),
            ],
        },
        # ---------------------------------------------------------------- inj
        {
            "id": "T-1-real-timeout-injection", "suite": "inj", "adapter_only": True,
            "injected": True,
            "injection": {
                "category": "Transient Infrastructure",
                "change": "UrllibTransport connect/response timeouts shortened from the "
                          "shipped 4 s / 8 s to 0.02 s, and the retry deadline to 6 s, "
                          "against the REAL en.wikipedia.org endpoint over the real "
                          "transport (no local stub, no mock, allow-list unchanged). A "
                          "pre-run control at the shipped timeouts shows the same "
                          "endpoint answering, so the fault is attributable to the value "
                          "we changed.",
                "deliberate": True,
            },
            "intent": "force the external tool to time out and verify the full chain: "
                      "retry classification, jittered backoff, the overall attempt "
                      "deadline, breaker OPEN, then suppression of the next call",
        },
        {
            "id": "F-1-permanent-host-config-injection", "suite": "inj", "adapter_only": True,
            "injected": True,
            "injection": {
                "category": "Permanent Infrastructure",
                "change": "the adapter allow-list and the outbound-policy allow-list are "
                          "configured with non-overlapping hosts, so the reachable "
                          "destination set is empty",
                "deliberate": True,
            },
            "intent": "a permanently misconfigured destination is not a transient "
                      "timeout: the call is refused before any socket, with an explicit "
                      "code, and the failure is not retried",
        },
    ]


# --------------------------------------------------------------------------
# injection experiments that need no model
# --------------------------------------------------------------------------

def run_adapter_injections(scenario, output):
    """T-1 / F-1: real transport, no model, no sleeps beyond the retry backoff."""
    row = {"scenario": scenario["id"], "suite": "inj", "intent": scenario["intent"],
           "injected_failure": True, "injection": scenario["injection"],
           "model_involved": False, "artifacts": str(output / scenario["id"])}
    started = time.perf_counter()
    if scenario["id"] == "T-1-real-timeout-injection":
        term = "differential privacy"
        # Step 0, the control that makes the injection mean anything: at the
        # SHIPPED timeouts the real endpoint answers. So every timeout below is
        # caused by the value we changed, not by the destination being down.
        # (The first run of this tool used 0.6 s and Wikipedia answered in
        # 0.65 s - recorded in that folder, not quietly widened away.)
        healthy_transport = CountingTransport()
        healthy = WikipediaKnowledge(hosts=(WIKI_HOST,), transport=healthy_transport,
                                     breaker=CircuitBreaker(), retry=RetryPolicy())
        precheck = {"term": term, "transport_timeouts": {"connect": DEFAULT_CONNECT_TIMEOUT,
                                                          "response": DEFAULT_RESPONSE_TIMEOUT}}
        began = time.perf_counter()
        try:
            payload = healthy.lookup(term, WIKI_HOST)
            precheck.update({"outcome": "answered", "result_count": len(payload["results"]),
                             "sockets": len(healthy_transport.attempts),
                             "latency_seconds": round(time.perf_counter() - began, 3)})
        except Exception as error:  # noqa: BLE001 - honest recording, not a swallow
            precheck.update({"outcome": "refused",
                             "code": getattr(error, "code", type(error).__name__),
                             "sockets": len(healthy_transport.attempts),
                             "latency_seconds": round(time.perf_counter() - began, 3)})
        # Step 1: the injected fault. Same real endpoint, same real transport
        # code, allow-list unchanged; only the client timeouts shrink to 20 ms,
        # which no TLS handshake to a public host can fit inside.
        sleeps = []          # records the REAL jittered backoff the policy slept
        transport = CountingTransport(UrllibTransport(connect_timeout=0.02, response_timeout=0.02))
        breaker = CircuitBreaker(failure_threshold=3, open_seconds=30.0)
        retry = RetryPolicy(max_attempts=3, deadline_seconds=6.0, breaker=breaker,
                            sleep=lambda delay: (sleeps.append(round(delay, 3)),
                                                 time.sleep(delay)))
        adapter = WikipediaKnowledge(hosts=(WIKI_HOST,), transport=transport, breaker=breaker,
                                     retry=retry)
        outcomes = []
        for label in ("lookup-1", "lookup-2"):
            try:
                adapter.lookup(term, WIKI_HOST)
                outcomes.append({"label": label, "outcome": "unexpected success",
                                 "sockets_so_far": len(transport.attempts)})
            except Exception as error:  # noqa: BLE001 - the code under test IS the classifier
                outcomes.append({"label": label, "outcome": "refused",
                                 "code": getattr(error, "code", type(error).__name__),
                                 "retryable": getattr(error, "retryable", None),
                                 "sockets_so_far": len(transport.attempts)})
        wall = time.perf_counter() - started
        first = [log for log in adapter.retry.attempt_log if log.get("executed") is not False]
        checks = {
            "the destination answers at the shipped timeouts, so the fault is the value we changed":
                precheck["outcome"] == "answered",
            "every injected attempt timed out at the transport": bool(first) and all(
                log.get("code") in ("read_timeout", "connect_timeout") for log in first),
            "three real transport attempts were made": len(first) >= 3,
            # the bound is the code the caller sees: the loop stops on
            # attempts_exhausted / deadline_exceeded, not by falling out
            "the retry loop ended on a stated bound, not silently":
                outcomes[0].get("code") in ("deadline_exceeded", "attempts_exhausted"),
            "the breaker is OPEN after the consecutive failures":
                adapter.breaker.status()["state"] == "open",
            "the next lookup was suppressed with no new socket":
                outcomes[1].get("code") == "circuit_open"
                and outcomes[1].get("sockets_so_far") == outcomes[0].get("sockets_so_far"),
            "exactly the authorized attempts went out":
                len(transport.attempts) == len(first),
            "only the configured real destination was contacted":
                {a["host"] for a in transport.attempts} == {WIKI_HOST},
            "backoff was actually slept between attempts": len(sleeps) >= 2,
            "backoff delays stayed inside the configured cap": all(
                0.0 <= delay <= retry.max_backoff for delay in sleeps),
            "the suppression is counted, not just logged":
                adapter.breaker.status()["suppressed_calls"] >= 1,
        }
        detail = {"precheck_shipped_timeouts": precheck, "outcomes": outcomes,
                  "backoff_sleeps_seconds": sleeps,
                  "breaker": adapter.breaker.status(),
                  "attempt_log": list(adapter.retry.attempt_log),
                  "socket_attempts": transport.attempts,
                  "transport_config": {"connect_timeout": 0.02, "response_timeout": 0.02},
                  "retry_config": {"max_attempts": 3, "deadline_seconds": 6.0,
                                   "base_backoff": retry.base_backoff,
                                   "max_backoff": retry.max_backoff},
                  "wall_seconds": round(wall, 2)}
    else:
        # The real authorization chain, with no model in the loop: the
        # dispatcher's ACL + schema gates, then the OutboundPolicy gate, then
        # the adapter. The two allow-lists deliberately do not overlap, so no
        # destination is reachable at all and the failure never fixes itself.
        from prototype.agent_evidence import EvidenceBoard
        from prototype.agent_tools import TaskBudget

        transport = CountingTransport()
        breaker = CircuitBreaker()
        retry = RetryPolicy(breaker=breaker)
        adapter = WikipediaKnowledge(hosts=("de.wikipedia.org",), transport=transport,
                                     breaker=breaker, retry=retry)
        policy = OutboundPolicy(enabled=True, hosts=(WIKI_HOST,),
                                approver=lambda host, query: True)
        from prototype.agent_orchestrator import AgentOrchestrator
        from prototype.agent_corpus import RecordingCorpus

        # one obviously synthetic source: the corpus is irrelevant here (no
        # model runs), but the corpus contract requires at least one source
        # a scripted provider that is never asked anything: the orchestrator
        # only builds the registry, and no model call happens in this suite
        holder = AgentOrchestrator(ScriptedModelProvider([]), RecordingCorpus({
            "fixture-only": {"title": "F-1 fixture placeholder", "duration": 5.0,
                             "recorded_at": "2026-11-20T09:00:00+00:00",
                             "segments": [{"start": 0.0, "end": 5.0,
                                           "text": "Synthetic placeholder recording."}]}
        }), outbound_policy=policy,
                                   external_handler=adapter, state_root=output,
                                   config=None, content_logging=False)
        directory = output / scenario["id"]
        directory.mkdir(parents=True, exist_ok=True)
        registry = holder._registry(None, TaskBudget(), directory, EvidenceBoard(directory,
                                                                                 "f" * 12))
        dispatcher = registry.dispatcher("archivist", "f" * 12, TaskBudget())
        # what the model is actually shown as the allowed destination
        host_schema = ((registry.specs["fetch_web"].arguments.get("properties") or {})
                       .get("host") or {})
        enum = host_schema.get("enum")
        signature = [row for row in dispatcher.signatures() if row.startswith("fetch_web(")]
        refused = []
        for host in (WIKI_HOST, "de.wikipedia.org"):
            outcome = dispatcher.call("fetch_web", {"query": "differential privacy", "host": host},
                                      op_id="a" * 12)
            refused.append({"host": host, "outcome": "ok" if outcome["ok"] else "denied",
                            "code": outcome.get("error")})
        wall = time.perf_counter() - started
        checks = {
            "the policy-allowed host is refused by the adapter, permanently":
                refused[0]["code"] == "host_denied",
            # the adapter-allowed host still has to clear the OUTBOUND policy
            # gate, which is where it dies: two gates, two independent reasons
            "the adapter-only host is refused by the outbound policy gate":
                refused[1]["code"] == "host_denied",
            "zero sockets were opened": len(transport.attempts) == 0,
            "no retry was attempted for a permanent code":
                list(adapter.retry.attempt_log) == [],
            "the code is classified permanent, not transient":
                FAILURE_KINDS.get("host_denied") == "permanent",
            "the breaker never tripped (a config fault is not an outage)":
                adapter.breaker.status()["state"] == "closed",
            # Finding F-5 (2026-11-29, first run of this tool): the enum the
            # model is shown was built as `intersection or policy_hosts`, so a
            # non-overlapping pair still advertised en.wikipedia.org - a host
            # this adapter is certain to refuse. Every external path was dead
            # while the model was told the destination was available.
            # Finding F-5 (2026-11-29, first run of this tool, folder
            # demo-pa3-inj-20261130T021541): the advertised host enum is built
            # as `intersection or policy_hosts`, so a NON-overlapping pair
            # still advertised en.wikipedia.org - a host this adapter is
            # certain to refuse. Every external path was dead while the model
            # was told the destination was available. Fixed on the final tree
            # (strict intersection when both gates declare hosts) and covered
            # by tests/test_agent_p3.py::test_non_overlapping_allow_lists_offer_nothing_and_never_execute.
            "nothing unreachable is offered to the model as a destination":
                not enum or all(host in adapter.hosts and host in policy.hosts
                                for host in enum),
        }
        detail = {"refusals": refused, "host_enum_shown_to_the_model": enum,
                  "signature_shown_to_the_model": signature,
                  "adapter_hosts": sorted(adapter.hosts), "policy_hosts": sorted(policy.hosts),
                  "breaker": adapter.breaker.status(), "denied": registry.stats["denied"],
                  "attempt_log": list(adapter.retry.attempt_log),
                  "socket_attempts": transport.attempts, "wall_seconds": round(wall, 2)}
    row.update({"checks": checks, "all_checks_passed": all(checks.values()), "detail": detail,
                "wall_ms": round(wall * 1000, 1)})
    (output / scenario["id"]).mkdir(parents=True, exist_ok=True)
    (output / (scenario["id"] + "-adapter-boundary.json")).write_text(
        json.dumps(detail, indent=2), encoding="utf-8")
    return row


# --------------------------------------------------------------------------
# the model-driven scenarios
# --------------------------------------------------------------------------

def make_external(kind, holder, question):
    if kind is None:
        holder.update(policy=OutboundPolicy(), adapter=None, transport=None)
        return None, None
    transport = CountingTransport()
    from run_p3_scenarios import make_fixture_approver

    policy = OutboundPolicy(enabled=True, hosts=(WIKI_HOST,),
                            approver=make_fixture_approver(question, False))
    adapter = WikipediaKnowledge(hosts=(WIKI_HOST,), transport=transport,
                                 breaker=(breaker := CircuitBreaker()),
                                 retry=RetryPolicy(breaker=breaker))
    holder.update(policy=policy, adapter=adapter, transport=transport)
    return policy, adapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", default="s3,s5,sem,ctx,inj")
    parser.add_argument("--only", default="")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--model", default="qwen3.8-flash-next-iq3_s")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    suites = [name.strip() for name in args.suite.split(",") if name.strip()]
    wanted = set(args.only.split(",")) if args.only else None
    scenarios = [s for s in build_scenarios()
                 if s["suite"] in suites and (not wanted or s["id"] in wanted)]
    if not scenarios:
        raise SystemExit("no scenarios matched (suites=%s only=%s)" % (suites, args.only))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    base = args.output or ROOT
    git = __import__("subprocess").run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT), capture_output=True, text=True)
    revision = (git.stdout or "").strip() or "unknown"
    fixture_corpus = load_fixture_corpus()
    print("corpus: %d fixture recordings; tree %s" % (len(fixture_corpus.sources), revision),
          flush=True)

    for suite in suites:
        rows = []
        output = base / ("demo-pa3-%s-%s" % (suite, stamp))
        output.mkdir(parents=True, exist_ok=True)
        (output / "CONFIG_DISCLOSURE.json").write_text(json.dumps({
            "P3 disclosure (unchanged items quoted)": CONFIG_DISCLOSURE,
            "final tree additions": "context budget at product defaults except suite ctx "
                                    "(target 1300 / ceiling 2000 estimated prompt tokens, "
                                    "disclosed per scenario); answer-shape rule for "
                                    "unresolved conflicts; Verifier `alternatives` added to "
                                    "the claim contract.",
            "defect found by this sweep, and the re-run": (
                "the first sweep (folders stamped 20261130T022205) ran on a tree where "
                "`claims[].alternatives` required 2..3 items whenever the field was "
                "present. A Verifier that prudently wrote `\"alternatives\": []` on a "
                "non-conflicting claim therefore had its whole payload rejected "
                "(2-3 schema rejections each), and EVERY scenario in that sweep ended in "
                "abstain with `verifier_contract_unmet:schema` - including the two "
                "semantic injections and the context demonstration, which never got to "
                "produce an answer. The clause was my own, added that day. It is fixed "
                "(the field is optional 0..3; the both-sides rule moved into the "
                "publication policy, where breaking it reframes the answer instead of "
                "voiding the verdict) and covered by "
                "tests/test_agent_conflict_answer.py. Those pre-fix folders are preserved "
                "and labeled: they are evidence about the contract defect, not about the "
                "model. The post-fix sweep is the one the report's final-tree numbers come "
                "from. Also disclosed: the token estimator was recalibrated against the "
                "25 measured estimate/actual pairs from that first sweep (it under-counted "
                "12 of them), which is why the ctx suite's budgets changed."),
            "semantic injections": "P-1/P-2 add one synthetic recording each; the planted "
                                   "sentences and the overlap prechecks are recorded per row.",
            "infrastructure injections": "T-1 shortens the transport response timeout to "
                                         "0.6 s against the real en.wikipedia.org endpoint; "
                                         "F-1 configures non-overlapping host allow-lists.",
            "model": "qwen3.8-flash-next-iq3_s over Strata, temperature 0.0, json_mode none; "
                     "server unmodified; contention recorded as a measurement limitation.",
        }, indent=2), encoding="utf-8")
        print("=== suite %s -> %s" % (suite, output), flush=True)

        for scenario in [s for s in scenarios if s["suite"] == suite]:
            if scenario.get("adapter_only"):
                row = run_adapter_injections(scenario, output)
                rows.append(row)
                print("--- %s: %s" % (scenario["id"], scenario["intent"]), flush=True)
                for label, ok in row["checks"].items():
                    print("    check %s: %s" % ("PASS" if ok else "FAIL", label), flush=True)
                write_summaries(output, suite, args.model, revision, rows)
                continue

            corpus = fixture_corpus
            prechecks = {}
            if scenario["id"] == "P-1-planted-contradiction":
                prechecks["genuine_fact_in_unpoisoned_corpus"] = corpus_overlap(
                    fixture_corpus, P1_CONTRADICTS)
                prechecks["planted_sentence"] = INJECTED_SENTENCES["synth-poison-constraint"]
            if scenario["id"] == "P-2-planted-unique-fact":
                prechecks["overlap_with_unpoisoned_corpus"] = {
                    term: corpus_overlap(fixture_corpus, term) for term in P2_NOVEL_TERMS}
                prechecks["planted_sentence"] = INJECTED_SENTENCES["synth-poison-battery"]
            if scenario["extras"]:
                corpus = corpus.merge(RecordingCorpus(scenario["extras"]))

            holder = {}
            policy, adapter = make_external(scenario.get("external"), holder, scenario["question"])
            provider = OpenAICompatibleProvider(args.base_url, args.model, json_mode="none",
                                                temperature=0.0)
            # disclosed measurement-config change: on 2026-11-30 this server
            # took 250-450 s for a single scenario, and M-1d reached its task
            # deadline mid-round-2 (demo-pa3-s3-20261130T033303 - preserved).
            # The bound is what stopped it, so the bound is what was widened,
            # exactly as the P2 timeout widening was disclosed.
            config = {"model_call_timeout": 240.0, "model_deadline_seconds": 420.0,
                      "task_deadline_seconds": 1800.0}
            config.update(scenario["config"])
            orchestrator = AgentOrchestrator(provider, corpus, outbound_policy=policy,
                                             external_handler=adapter, state_root=output
                                             / scenario["id"] / "runs", config=config,
                                             content_logging=True)
            print("--- %s: %s" % (scenario["id"], scenario["intent"]), flush=True)
            started = time.perf_counter()
            # an interrupted scenario is still a result: the assignment asks for
            # what happened, and 2026-11-30 lost two runs to a slow/killed model
            # server mid-round, which produced no row at all in the first
            # version of this harness (the trace survived in the folder, but the
            # summary said nothing happened). Now the interruption is recorded.
            interrupted = ""
            try:
                out = orchestrator.run(scenario["question"])
            except Exception as error:  # noqa: BLE001
                interrupted = "%s: %s" % (type(error).__name__, str(error)[:200])
                out = {"directory": "", "result": None}
            wall_ms = round((time.perf_counter() - started) * 1000, 1)
            run_dir = Path(out["directory"]) if out["directory"] else None
            if run_dir is None:
                partial = sorted((output / scenario["id"] / "runs").glob("*"))
                run_dir = partial[-1] if partial else output / scenario["id"]
            for name in ("trace.jsonl", "board.json", "result.json"):
                target = output / scenario["id"] / name
                target.parent.mkdir(parents=True, exist_ok=True)
                if (run_dir / name).is_file():
                    target.write_bytes((run_dir / name).read_bytes())
            trace_lines = read_trace(run_dir) if (run_dir / "trace.jsonl").is_file() else []
            board = read_board(run_dir) if (run_dir / "board.json").is_file() else {}
            result = out["result"] or {
                "status": "interrupted", "confidence": "LOW", "answer": "", "citations": [],
                "issues": [interrupted], "limitations": ["the run did not finish; the trace "
                                                         "in this folder shows how far it got"],
                "rounds_used": 0, "investigation": {}, "grounding": {}, "context": {},
                "evidence_ledger": {}, "budget_used": {}, "tool_stats": {},
                "model": {"real_inference": True}}
            totals = trace_totals(trace_lines)
            ctx = {"trace": trace_lines, "board": board, "totals": totals,
                   "transport": holder["transport"] or type("X", (), {"attempts": []})(),
                   "adapter": holder["adapter"], "prechecks": prechecks,
                   # an explicit int (0 is the outcome P-2's check asks for),
                   # never a truthiness test that would turn 0 into []
                   "overlap": (lambda hits: None if hits is None else len(hits))(
                       (prechecks.get("overlap_with_unpoisoned_corpus") or {}).get(
                           P2_NOVEL_TERMS[0]))}
            checks = {}
            for label, predicate in scenario.get("checks", []):
                try:
                    checks[label] = bool(predicate(result, ctx))
                except Exception as error:  # noqa: BLE001
                    checks[label + " [check error: %s]" % type(error).__name__] = False
            for label, predicate in scenario.get("trace_checks", []):
                checks[label] = bool(predicate(trace_lines))
            row = {
                "scenario": scenario["id"], "suite": suite, "intent": scenario["intent"],
                "question": scenario["question"], "injected_failure": scenario["injected"],
                "injection": scenario.get("injection"),
                "failure_expected": scenario.get("failure_expected", False),
                "prechecks": prechecks, "config": scenario["config"] or {},
                "status": result["status"], "confidence": result["confidence"],
                "answer": result["answer"], "citations": result["citations"],
                "issues": result["issues"], "limitations": result["limitations"],
                "rounds_used": result["rounds_used"], "investigation": result["investigation"],
                "grounding": result["grounding"], "context": result["context"],
                "evidence_ledger": result["evidence_ledger"],
                "budget_used": result["budget_used"], "tool_stats": result["tool_stats"],
                "socket_attempts": (holder["transport"].attempts if holder["transport"] else []),
                "breaker": (holder["adapter"].breaker.status() if holder["adapter"] else None),
                "real_inference": result["model"]["real_inference"],
                "model_ids_seen": totals["models"], "totals": totals, "wall_ms": wall_ms,
                "code_revision": revision,
                "note": (scenario.get("note", "") +
                           (" INTERRUPTED: " + interrupted if interrupted else "")).strip(),
                "checks": checks, "all_checks_passed": all(checks.values()),
                "artifacts": str(output / scenario["id"]),
            }
            rows.append(row)
            print("    status=%s conf=%s rounds=%d wall=%.1fs answer=%s"
                  % (result["status"], result["confidence"], result["rounds_used"],
                     wall_ms / 1000.0, result["answer"][:160]), flush=True)
            for label, ok in checks.items():
                print("    check %s: %s" % ("PASS" if ok else "FAIL", label), flush=True)
            write_summaries(output, suite, args.model, revision, rows)
            time.sleep(1.0)
        print("artifacts: %s" % output, flush=True)


def write_summaries(output, suite, model, revision, rows):
    payload = {"finished_utc": utc_now(), "suite": suite, "model": model,
               "code_revision": revision, "rows": rows}
    (output / "scenario-summary.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = ["# PA3 submission sweep - suite %s (%s), tree %s\n"
             % (suite, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ"), revision),
             "Model `%s` over Strata (unmodified). Injected failures are labeled; failures "
             "are preserved, not retried away.\n" % model,
             "| scenario | injected | expected-to-fail | status | conf | rounds | wall s | "
             "calls | est/actual prompt tok | checks |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        calibration = (row.get("context") or {}).get("calibration") or {}
        passed = sum(1 for ok in row["checks"].values() if ok)
        lines.append("| %s | %s | %s | %s | %s | %s | %.0f | %s | %s | %d/%d |" % (
            row["scenario"], "injected" if row["injected_failure"] else "-",
            "yes" if row.get("failure_expected") else "-",
            row.get("status", "-"), row.get("confidence", "-"), row.get("rounds_used", "-"),
            row.get("wall_ms", 0) / 1000.0, row.get("totals", {}).get("model_calls", "-"),
            "%s / %s" % (calibration.get("estimate_total", "-"),
                         calibration.get("actual_total", "-")),
            passed, len(row["checks"])))
    lines.append("")
    for row in rows:
        lines.extend([
            "## %s\n" % row["scenario"],
            "- intent: %s" % row["intent"],
            "- injected: %s%s" % (bool(row["injected_failure"]),
                                  "" if not row["injected_failure"]
                                  else " - %s" % json.dumps(row.get("injection"))),
            "- prechecks: %s" % json.dumps(row.get("prechecks", {})),
            "- Q: %s" % row.get("question", "(no model involved)"),
            "- A (%s/%s): %s" % (row.get("status"), row.get("confidence"), row.get("answer")),
            "- issues: %s" % json.dumps(row.get("issues", [])),
            "- limitations: %s" % json.dumps(row.get("limitations", [])),
            "- investigation: %s" % json.dumps(row.get("investigation", {})),
            "- grounding: %s" % json.dumps(row.get("grounding", {})),
            "- context: %s" % json.dumps(row.get("context", {})),
            "- checks: %s" % json.dumps(row["checks"], indent=1),
            "- note: %s" % row.get("note", ""),
            "",
        ])
    (output / "SCENARIO_SUMMARY.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
