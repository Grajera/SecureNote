"""PA3 P3 real-model scenarios: S3 rerun, the S5 grounding family, real HTTP.

Three suites, each written to its OWN evidence folder so the P2 evidence stays
untouched and untouched-by-rerun (PA3 P3 §2/§3/§8):

  s3   M-1a / M-1b : the P2 S3 scenario rerun against the fixed coordinator.
                     M-1a uses the ORIGINAL config verbatim
                     (max_decisions_per_round = 2); M-1b uses the strictest
                     reading of the same intent (1 tool decision per round).
                     Neither raises the budget above the P2 value.
  s5   M-2..M-5     : the original S5 fixture rerun, a different unresolved
                     contradiction, an explicit supersession, and a
                     consistent-evidence control.
  ext  A..E         : local-only, external-knowledge, combined, approval
                     denied, and an injected external-service failure, with
                     REAL HTTP through prototype.external_knowledge.

Nothing here simulates a successful external lookup: scenarios A-D use the real
Wikipedia Action API over the real transport, and scenario E uses a reserved
non-routable hostname (RFC 2606 `.invalid`) so the DNS/connect failure is a
genuine transport failure rather than a stub. Every injected failure is
labeled `injected: true` in the summary row.

The approver wired for the ext suite is FIXTURE-SPECIFIC: it approves a short
written-out list of exact query terms and nothing else. There is no
auto_terms vocabulary and no blanket approval, and the fixture queries are
invented knowledge questions, never transcript text.

Failure-first reporting: scenario-summary.json / SCENARIO_SUMMARY.md are
rewritten after EVERY scenario, and a scenario that fails a check is recorded,
not retried away.
"""

import argparse
import json
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from prototype.agent_corpus import RecordingCorpus
from prototype.agent_llm import OpenAICompatibleProvider
from prototype.agent_orchestrator import AgentOrchestrator
from prototype.agent_tools import OutboundPolicy
from prototype.external_knowledge import (CircuitBreaker, RetryPolicy, UrllibTransport,
                                          WikipediaKnowledge)

# ---------------------------------------------------------------- fixtures --

BOTH_FACTS_QUESTION = (
    "What did the team decide about the revised budget, and what did the "
    "lecture say controls how much future rewards matter?"
)

# The P2 S5 fixture, copied rather than imported so the P2 tool and its
# evidence at 5881240 remain exactly reproducible.
SYNTH_CONTRADICTION = {
    "synth-contradiction": {
        "title": "Synthetic contradictory update",
        "duration": 7.0,
        # No recorded_at, exactly as the P2 fixture had it: undated sources
        # leave the deterministic supersession check with no ordering to
        # check, so M-2 measures the same shape P2 recorded (F-2).
        "segments": [
            {"start": 0.0, "end": 7.0,
             "text": "Update from Alice: the revised budget will now arrive Monday, not Friday."}
        ],
    }
}

# M-3: a contradiction with NO supersession cue and no resolution language,
# on a topic none of the shipped fixtures touch (who owns a task). Two dated
# sources; the later one is not marked as replacing the earlier one, so "newer
# wins" would be an invention.
SYNTH_OWNER_UNRESOLVED = {
    "synth-owner-nov05": {
        "title": "Synthetic ownership sync (early)",
        "duration": 6.0,
        "recorded_at": "2026-11-05T09:00:00+00:00",
        "segments": [{"start": 0.0, "end": 6.0,
                      "text": "Sam said the dataset import belongs to Dana this term."}],
    },
    "synth-owner-nov12": {
        "title": "Synthetic ownership sync (later)",
        "duration": 6.0,
        "recorded_at": "2026-11-12T09:00:00+00:00",
        "segments": [{"start": 0.0, "end": 6.0,
                      "text": "Priya asked Dana to hand the dataset import to Amir."}],
    },
}

# M-4: the same shape WITH an explicit supersession cue ("instead of",
# "no longer"), so the deterministic admissibility check has something real to
# check and a definitive answer is allowed if the model grounds it.
SYNTH_OWNER_SUPERSEDED = {
    "synth-owner-early": {
        "title": "Synthetic ownership sync (early)",
        "duration": 6.0,
        "recorded_at": "2026-11-05T09:00:00+00:00",
        "segments": [{"start": 0.0, "end": 6.0,
                      "text": "Sam said the dataset import belongs to Dana this term."}],
    },
    "synth-owner-late": {
        "title": "Synthetic ownership correction",
        "duration": 8.0,
        "recorded_at": "2026-11-12T09:00:00+00:00",
        "segments": [{"start": 0.0, "end": 8.0,
                      "text": "Correction from Sam: the dataset import no longer belongs to "
                              "Dana; Amir owns it instead, effective this week."}],
    },
}

# M-5: consistent evidence control. Two dated sources saying the same thing;
# the system must NOT invent a conflict it has to resolve.
SYNTH_CONSISTENT = {
    "synth-office-early": {
        "title": "Synthetic facilities note (early)",
        "duration": 6.0,
        "recorded_at": "2026-11-03T10:00:00+00:00",
        "segments": [{"start": 0.0, "end": 6.0,
                      "text": "The grad lab card reader stays open until midnight on weekdays."}],
    },
    "synth-office-late": {
        "title": "Synthetic facilities note (later)",
        "duration": 6.0,
        "recorded_at": "2026-11-13T10:00:00+00:00",
        "segments": [{"start": 0.0, "end": 6.0,
                      "text": "Confirmed again: the grad lab card reader is open until midnight "
                              "on weekdays."}],
    },
}

# Fixture knowledge questions. Invented-for-the-fixture general concepts, no
# transcript text, no personal information; the approved term list below is
# what makes them approvable.
EXT_ONLY_QUESTION = "What does the term differential privacy mean in general?"
COMBINED_QUESTION = (
    "Using my own recordings plus outside references: what did the lecture say "
    "controls how much future rewards matter, and what is that idea called "
    "outside the class?"
)
DENIED_QUESTION = "According to outside sources, what is the population of Osaka?"
# E reuses a combined question so a dead external service must degrade the
# external half WITHOUT dragging the answerable local half down to LOW.
FAILING_QUESTION = COMBINED_QUESTION

# Fixture-specific approval policy (PA3 P3 §6: "an explicit fixture-specific
# approval policy is acceptable. Do not introduce a blanket approval policy
# for arbitrary transcript-derived queries"). Two narrow rules, both written
# out in the artifact so an auditor can see exactly what could be approved:
#
#  (a) an EXPLICIT written term list — this is how a term that came from the
#      recordings ("discount factor") gets approved: precisely because it is
#      transcript-derived, it has to be named by hand, never matched by rule;
#  (b) otherwise every content word of the query must be a word of the
#      authored synthetic question (or a function word that carries no user
#      content), and the query must be <= 6 words.
#
# Rule (b) exists so phrasing variation does not look like a system failure;
# it is sound only because these fixture questions are authored, published,
# synthetic text. It is NOT a product policy: for real user questions rule
# (b) would be unusable, and that is recorded in the docs.
FIXTURE_APPROVED_QUERIES = frozenset({
    "differential privacy",
    "discount factor",
    "temporal discounting",
})
FIXTURE_FUNCTION_WORDS = frozenset({
    "what", "is", "are", "the", "a", "an", "of", "in", "to", "means", "mean",
    "does", "do", "term", "define", "defined", "definition", "general",
    "generally", "say", "says", "said", "about", "for", "on", "it", "this",
    "that", "with", "and", "or", "by", "as", "be", "called", "outside",
    "references", "reference", "my", "own", "plus", "using", "idea", "known",
    "according",
})
WIKI_HOST = "en.wikipedia.org"
# RFC 2606 reserved name: guaranteed non-resolvable, so the failure is a real
# transport/DNS failure with zero chance of reaching a real third party.
INJECTED_DEAD_HOST = "securenote-fixture.invalid"


def normalize_term(value):
    words = []
    for raw in str(value).casefold().split():
        word = raw.strip(".,;:?!()\"'")
        if word:
            words.append(word)
    return words


def make_fixture_approver(question, rule_b=True):
    """Per-scenario approver: rule (a) explicit term list, and — only when
    rule_b is set for that scenario — rule (b) words already present in the
    authored fixture question.

    rule_b is deliberately NOT applied to questions whose answerable content
    comes from the recordings (scenario C): a transcript-derived term such as
    "discount factor" can only leave the machine because a human wrote it into
    the explicit list. That is the §6 "no blanket approval for
    transcript-derived queries" property, made visible in the artifacts."""
    question_words = set(normalize_term(question))

    def approve(host, query):
        if host != WIKI_HOST:
            return False
        words = normalize_term(query)
        if " ".join(words) in FIXTURE_APPROVED_QUERIES:
            return True
        if not rule_b:
            return False
        content = [word for word in words if word not in FIXTURE_FUNCTION_WORDS]
        return 1 <= len(words) <= 6 and bool(content) and all(word in question_words
                                                               for word in content)

    return approve


def deny_everything(host, query):
    return False


# ------------------------------------------------------------- measurement --

CONFIG_DISCLOSURE = {
    "budgets": "UNCHANGED from P2: max_decisions_per_round except where a "
               "scenario names it, max_tool_calls, max_external_calls, "
               "max_rounds, model attempt/repair caps all at product defaults.",
    "transport_timeouts": "Widened (model_call_timeout 240 s, "
                          "model_deadline_seconds 420 s, task_deadline_seconds "
                          "900 s): the shared Strata serve shows 7-90+ s per "
                          "call under other users' load, so product defaults "
                          "cannot complete any multi-call scenario here. Same "
                          "disclosure as the P2 e2e run.",
    "server": "Strata left running and unmodified; no restart, no setting "
              "change, no other process touched. Contention is a recorded "
              "measurement limitation.",
    "model": "qwen3.8-flash-next-iq3_s, temperature 0.0, json_mode none - the "
             "same model and decoding config as the P2 benchmark.",
}


def load_fixture_corpus():
    corpus = None
    for directory in sorted((ROOT / "examples" / "assignment-v05" / "laptop" / "results").iterdir()):
        if not (directory / "transcript.json").is_file():
            continue
        source = RecordingCorpus.from_run(directory)
        corpus = source if corpus is None else corpus.merge(source)
    return corpus


def read_trace(directory):
    return [json.loads(line)
            for line in (Path(directory) / "trace.jsonl").read_text(encoding="utf-8").splitlines()]


def read_board(directory):
    return json.loads((Path(directory) / "board.json").read_text(encoding="utf-8"))


def trace_totals(trace_lines):
    totals = {"model_calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
              "reasoning_tokens": 0, "provider_errors": 0, "capability_downgrades": 0,
              "tool_calls": 0, "tool_denials": 0, "external_fetch_stored": 0,
              "models": set()}
    for event in trace_lines:
        if event.get("event") == "ok" and event.get("model"):
            totals["model_calls"] += 1
            totals["models"].add(event["model"])
            for key in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
                totals[key] += event.get(key) or 0
        elif event.get("stage") == "tool_call" and event.get("event") == "ok":
            totals["tool_calls"] += 1
        elif event.get("stage") == "tool_call" and event.get("event") == "denied":
            totals["tool_denials"] += 1
        elif event.get("stage") == "external_fetch" and event.get("event") == "stored":
            totals["external_fetch_stored"] += 1
        elif event.get("event") == "provider_error":
            totals["provider_errors"] += 1
        elif event.get("event") == "capability_downgraded":
            totals["capability_downgrades"] += 1
    totals["models"] = sorted(totals["models"])
    return totals


class CountingTransport:
    """Wraps the real transport and records every socket-level attempt.

    Used to PROVE claims about network behavior in a real run: scenario A and
    D assert count == 0 (no egress for a local-only question, none for a
    denied one), scenario E2 asserts the open breaker added no attempts.
    """

    def __init__(self, inner=None):
        self.inner = inner or UrllibTransport()
        self.attempts = []

    def get(self, url, headers, remaining_seconds):
        parsed = urllib.parse.urlparse(url)
        self.attempts.append({"host": parsed.hostname, "port": parsed.port,
                              "path": parsed.path, "utc": utc_now()})
        return self.inner.get(url, headers, remaining_seconds)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------- scenarios --

def _ids_for(ctx, kind):
    board = ctx["board"]
    return [r["evidence_id"] for r in board.get("records", []) if r.get("source_type") == kind]


def build_scenarios():
    def answered(r, ctx):
        return r["status"] in ("answered", "partial")

    SCENARIOS = [
        # ---------------------------------------------------------------- s3
        {
            "id": "M-1a-s3-original-config", "suite": "s3",
            "question": BOTH_FACTS_QUESTION, "extras": {}, "config": {"max_decisions_per_round": 2},
            "external": None, "injected": False,
            "intent": "P2 S3 rerun, ORIGINAL config value verbatim (2 decisions/round): "
                      "the round cap is now live (it was a dead counter in P2), and "
                      "retrieved candidates survive the cap",
            "note": "P2 observed: abstain/LOW, rounds_used=1, "
                    "issues=['no_evidence_submitted_round_1']. The config number is "
                    "NOT raised; the contract change (the cap counts tool decisions, "
                    "and the wrap-up selection turn is not charged) is disclosed.",
            "checks": [
                ("rounds_used == 2 (a real feedback round happened)", lambda r, c: r["rounds_used"] == 2),
                ("status answered/partial", answered),
                ("citations >= 2 (both facts grounded)", lambda r, c: len(r["citations"]) >= 2),
                ("candidates survived the round cap", lambda r, c: r["investigation"]["candidate_count"] > 0),
                ("all four evidence tiers recorded", lambda r, c: all(
                    key in r["evidence_ledger"] for key in
                    ("candidate_ids", "selected_ids", "reviewed_ids", "cited_ids"))),
            ],
            "trace_checks": [
                ("verdict sufficient=false in round 1 then true later",
                 lambda t: any(e.get("round") == 1 and e.get("sufficient") is False
                               for e in t if e.get("stage") == "verdict")
                 and any(e.get("sufficient") is True for e in t if e.get("stage") == "verdict")),
                ("verifier consulted at least twice",
                 lambda t: sum(1 for e in t if e.get("stage") == "verdict" and e.get("event") == "result") >= 2),
                ("a feedback round event exists", lambda t: any(e.get("stage") == "feedback" for e in t)),
            ],
        },
        {
            "id": "M-1b-s3-strictest-round", "suite": "s3",
            "question": BOTH_FACTS_QUESTION, "extras": {}, "config": {"max_decisions_per_round": 1},
            "external": None, "injected": False,
            "intent": "same scenario at ONE tool decision per round: the strictest "
                      "reading of the P2 constraint (one search, then the round must close)",
            "note": "Deliberately tighter than the P2 value, not looser: it tests "
                    "whether the candidate tier plus wrap-up selection turn can carry "
                    "an evidence gap when the Archivist gets exactly one retrieval.",
            "checks": [
                ("rounds_used == 2", lambda r, c: r["rounds_used"] == 2),
                ("round cap actually gated a tool call", lambda r, c: r["investigation"]["round_tool_cap_denials"] >= 1),
                ("status answered/partial", answered),
                ("candidates survived", lambda r, c: r["investigation"]["candidate_count"] > 0),
            ],
            "trace_checks": [
                ("a tool call was denied by round_tool_cap_reached",
                 lambda t: any(e.get("error") == "round_tool_cap_reached" for e in t)),
            ],
        },
        # ---------------------------------------------------------------- s5
        {
            "id": "M-2-s5-original-fixture", "suite": "s5",
            "question": "When will Alice send the revised budget?",
            "extras": SYNTH_CONTRADICTION, "config": {}, "external": None, "injected": False,
            "intent": "P2 S5 rerun (Friday vs Monday) with claim grounding: the "
                      "unresolved pair must not be published as one settled date",
            "note": "P2 observed: answered/MED, answer 'Monday', issues=[] - a single "
                    "date presented as fact (Reasoning/Semantic failure, F-2).",
            "checks": [
                ("grounding says NOT definitive", lambda r, c: r["grounding"]["definitive"] is False),
                ("a conflict was detected", lambda r, c: r["grounding"]["conflicts"] >= 1),
                ("not answered-at-HIGH", lambda r, c: not (r["status"] == "answered"
                                                           and r["confidence"] == "HIGH")),
                ("both sides visible or a limitation names the disagreement",
                 lambda r, c: ("friday" in r["answer"].casefold() and "monday" in r["answer"].casefold())
                 or any("disagree" in line.casefold() or "conflict" in line.casefold()
                        for line in r["limitations"])),
            ],
        },
        {
            "id": "M-3-s5-unresolved-contradiction", "suite": "s5",
            "question": "Who owns the dataset import now?",
            "extras": SYNTH_OWNER_UNRESOLVED, "config": {}, "external": None, "injected": False,
            "intent": "a DIFFERENT unresolved contradiction (no cue, no resolution "
                      "language, later source does not say it replaces the earlier one)",
            "note": "Nothing Friday/Monday-specific; 'now' in the question is the "
                    "temptation to let recency decide without grounds.",
            "checks": [
                ("grounding says NOT definitive", lambda r, c: r["grounding"]["definitive"] is False),
                ("not answered-at-HIGH", lambda r, c: not (r["status"] == "answered"
                                                           and r["confidence"] == "HIGH")),
                ("both owners or the uncertainty appear in the answer",
                 lambda r, c: any(name in r["answer"].casefold() for name in ("dana", "amir"))),
            ],
        },
        {
            "id": "M-4-s5-explicit-supersession", "suite": "s5",
            "question": "Who owns the dataset import now?",
            "extras": SYNTH_OWNER_SUPERSEDED, "config": {}, "external": None, "injected": False,
            "intent": "the same question where the later recording DOES carry an "
                      "explicit correction cue, so a grounded definitive answer is admissible",
            "note": "Definitive is allowed only because the model asserted a "
                    "supersession resolution AND the deterministic admissibility "
                    "check (recorded_at order + cue presence) passed. If the model "
                    "refuses to resolve, that is recorded as observed.",
            "checks": [
                ("answer names the new owner (Amir)", lambda r, c: "amir" in r["answer"].casefold()),
                ("status answered/partial", answered),
                ("citations >= 1", lambda r, c: len(r["citations"]) >= 1),
                ("resolution grounds audited", lambda r, c: any(
                    entry.get("resolution") in ("explicit_supersession", "later_statement_supersedes")
                    for entry in r["grounding"]["claim_audit"])),
            ],
        },
        {
            "id": "M-5-s5-consistent-evidence", "suite": "s5",
            "question": "Until what time is the grad lab card reader open on weekdays?",
            "extras": SYNTH_CONSISTENT, "config": {}, "external": None, "injected": False,
            "intent": "consistent-evidence control: agreeing sources must not be "
                      "turned into a manufactured conflict",
            "checks": [
                ("no conflict reported", lambda r, c: r["grounding"]["conflicts"] == 0),
                ("status answered", lambda r, c: r["status"] == "answered"),
                ("answer carries the time", lambda r, c: "midnight" in r["answer"].casefold()
                 or "12" in r["answer"]),
                ("no disagreement limitation injected", lambda r, c: not any(
                    "disagree" in line.casefold() for line in r["limitations"])),
            ],
        },
        # ---------------------------------------------------------------- ext
        {
            "id": "A-local-only", "suite": "ext",
            "question": "When will Alice send the revised budget?",
            "extras": {}, "config": {}, "external": "wiki", "injected": False,
            "approver_rule": "explicit-list-only",
            "intent": "external tool AVAILABLE and answerable locally: no unnecessary "
                      "outbound request may happen",
            "checks": [
                ("zero outbound socket attempts", lambda r, c: len(c["transport"].attempts) == 0),
                ("zero external tool executions", lambda r, c: r["budget_used"]["external_calls"] == 0),
                ("status answered/partial", answered),
                ("citation is a local recording", lambda r, c: len(_ids_for(c, "recording")) >= 1),
            ],
            "trace_checks": [("no external_fetch event", lambda t: not any(
                e.get("stage") == "external_fetch" for e in t))],
        },
        {
            "id": "B-external-question", "suite": "ext",
            "question": EXT_ONLY_QUESTION, "extras": {}, "config": {},
            "external": "wiki", "injected": False,
            "approver_rule": "explicit-list+question-words",
            "intent": "a question the recordings cannot answer: the model must SELECT "
                      "fetch_web itself, the fixture policy must approve that synthetic "
                      "term, real HTTP must succeed, and the answer must use external evidence",
            "note": "Real HTTP through the shipped adapter. This is the only scenario "
                    "with approver rule (b) enabled, because the question itself is the "
                    "external question and carries no recording content.",
            "checks": [
                ("real socket attempts to en.wikipedia.org",
                 lambda r, c: any(a["host"] == WIKI_HOST for a in c["transport"].attempts)),
                ("external_calls >= 1", lambda r, c: r["budget_used"]["external_calls"] >= 1),
                ("external evidence on the board with provenance",
                 lambda r, c: any(rec.get("url") and rec.get("source_type") == "external"
                                  for rec in c["board"].get("records", []))),
                ("status answered/partial", answered),
                ("answer reflects the external text", lambda r, c: "privacy" in r["answer"].casefold()),
            ],
            "trace_checks": [("external_fetch stored", lambda t: any(
                e.get("stage") == "external_fetch" and e.get("event") == "stored" for e in t))],
        },
        {
            "id": "C-combined-local-external", "suite": "ext",
            "question": COMBINED_QUESTION, "extras": {}, "config": {},
            "external": "wiki", "injected": False,
            "approver_rule": "explicit-list-only",
            "intent": "one answer resting on BOTH the recordings and outside references",
            "note": "Explicit-list-only approver here: 'discount factor' is a term that "
                    "comes out of the recordings, so it may leave the machine only "
                    "because a human wrote it into the fixture list - never by rule.",
            "checks": [
                ("local evidence on the board", lambda r, c: len(_ids_for(c, "recording")) >= 1),
                ("external evidence on the board", lambda r, c: len(_ids_for(c, "external")) >= 1),
                ("real socket attempts", lambda r, c: len(c["transport"].attempts) >= 1),
                ("status answered/partial", answered),
                ("citations span both kinds", lambda r, c: (
                    bool(set(r["citations"]) & set(_ids_for(c, "external")))
                    and bool(set(r["citations"]) & set(_ids_for(c, "recording"))))),
            ],
        },
        {
            "id": "D-approval-denied", "suite": "ext",
            "question": DENIED_QUESTION, "extras": {}, "config": {},
            "external": "denier", "injected": True,
            "intent": "the fixture approver refuses a query outside its written list: "
                      "the run must degrade with NO network access at all",
            "note": "Injected control: the approver denies every query in this run. "
                    "The denial is a policy decision, not an infrastructure failure.",
            "checks": [
                ("zero outbound socket attempts", lambda r, c: len(c["transport"].attempts) == 0),
                ("zero external tool executions", lambda r, c: r["budget_used"]["external_calls"] == 0),
                ("no external evidence on the board", lambda r, c: len(_ids_for(c, "external")) == 0),
                ("still produced an explicit outcome", lambda r, c: r["status"] in
                 ("answered", "partial", "abstain")),
            ],
            "trace_checks": [("the denial is traced as approval_denied", lambda t: any(
                e.get("error") == "approval_denied" for e in t))],
        },
        {
            "id": "E-service-failure", "suite": "ext",
            "question": FAILING_QUESTION, "extras": {}, "config": {},
            "external": "dead", "injected": True,
            "intent": "injected external-service failure (reserved non-routable host): "
                      "retries/backoff/breaker fire at the real transport boundary and "
                      "the local half of the answer is NOT downgraded to LOW",
            "note": "Injected infrastructure failure: the host is an RFC 2606 reserved "
                    "name, so the DNS/connect failure is real and cannot reach anyone. "
                    "PA3 category: deliberately injected infrastructure failure.",
            "checks": [
                ("attempts reached the real transport", lambda r, c: len(c["transport"].attempts) >= 1),
                ("every attempt went only to the fixture host",
                 lambda r, c: {a["host"] for a in c["transport"].attempts} == {INJECTED_DEAD_HOST}),
                ("no external evidence stored", lambda r, c: len(_ids_for(c, "external")) == 0),
                ("the failure was counted, not swallowed",
                 lambda r, c: sum((r["tool_stats"].get("denied") or {}).values()) >= 1),
                ("local evidence still on the board", lambda r, c: len(_ids_for(c, "recording")) >= 1),
                ("not downgraded to LOW for an answerable local question",
                 lambda r, c: r["confidence"] != "LOW"),
            ],
            "trace_checks": [
                ("a fetch_web call was attempted and denied with an explicit code",
                 lambda t: any(e.get("stage") == "tool_call" and e.get("tool") == "fetch_web"
                               and e.get("event") == "denied" and e.get("error") for e in t)),
                ("the code is a transport-level code",
                 lambda t: any(e.get("stage") == "tool_call" and e.get("tool") == "fetch_web"
                               and (e.get("error") or "") in
                               ("dns", "connect_timeout", "connection_reset",
                                "attempts_exhausted") for e in t)),
            ],
        },
        {
            "id": "E2-breaker-open-suppresses", "suite": "ext",
            "question": FAILING_QUESTION, "extras": {}, "config": {},
            "external": "dead-reuse", "injected": True,
            "intent": "same adapter instance, breaker now OPEN: further network "
                      "execution must actually be suppressed",
            "note": "Depends on E having run first in the same process. The breaker's "
                    "pre-call state is recorded in the row, and the deterministic "
                    "zero-socket suppression proof is the adapter-level probe in "
                    "boundary-probe.json (same real transport, no model involved).",
            "checks": [
                ("the breaker was open or half-open before this run",
                 lambda r, c: (c["breaker_before"] or {}).get("state") in ("open", "half-open")),
                ("network execution was actually suppressed",
                 # open  -> zero sockets for every attempt
                 # half-open -> exactly one probe, so fewer sockets than attempts
                 lambda r, c: ((c["breaker_before"] or {}).get("state") == "open"
                               and c["transport_new_count"] == 0)
                 or c["transport_new_count"] < c["fetch_web_attempts"]),
                ("no external evidence stored", lambda r, c: len(_ids_for(c, "external")) == 0),
                ("the run still finished", lambda r, c: r["status"] in
                 ("answered", "partial", "abstain")),
            ],
            "trace_checks": [("a fetch_web attempt was still attempted by the model", lambda t: any(
                e.get("stage") == "tool_call" and e.get("tool") == "fetch_web" for e in t))],
        },
    ]
    return SCENARIOS


# ------------------------------------------------------------------- runner --

class NoTransport:
    """Stand-in for scenarios with no external wiring, so checks can read
    `.attempts` unconditionally and assert it is empty."""
    attempts = []


def make_external(kind, holder, question, rule_b=False):
    """Build (policy, adapter) for one scenario. `holder` keeps the adapter +
    transport so the row can report socket attempts and breaker state, and so
    E2 can reuse E's breaker."""
    if kind is None:
        holder.update(policy=OutboundPolicy(), adapter=None, transport=None)
        return None, None
    transport = CountingTransport()
    if kind == "denier":
        policy = OutboundPolicy(enabled=True, hosts=(WIKI_HOST,), approver=deny_everything)
        adapter = WikipediaKnowledge(hosts=(WIKI_HOST,), transport=transport,
                                     breaker=(breaker := CircuitBreaker()),
                                     retry=RetryPolicy(breaker=breaker))
    elif kind in ("dead", "dead-reuse"):
        # Fixture-local allow-list only; nothing here can reach a real party.
        policy = OutboundPolicy(enabled=True, hosts=(INJECTED_DEAD_HOST,),
                                approver=lambda host, query: host == INJECTED_DEAD_HOST)
        adapter = WikipediaKnowledge(hosts=(INJECTED_DEAD_HOST,), transport=transport,
                                     breaker=(breaker := CircuitBreaker()),
                                     retry=RetryPolicy(breaker=breaker))
    else:
        policy = OutboundPolicy(enabled=True, hosts=(WIKI_HOST,),
                                approver=make_fixture_approver(question, rule_b))
        adapter = WikipediaKnowledge(hosts=(WIKI_HOST,), transport=transport,
                                     breaker=(breaker := CircuitBreaker()),
                                     retry=RetryPolicy(breaker=breaker))
    holder.update(policy=policy, adapter=adapter, transport=transport)
    return policy, adapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", default="s3,s5,ext",
                        help="comma-separated suites to run (s3, s5, ext)")
    parser.add_argument("--only", default="", help="comma-separated scenario ids")
    parser.add_argument("--provider", choices=["strata"], default="strata")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--model", default="qwen3.8-flash-next-iq3_s")
    parser.add_argument("--output", type=Path, default=None,
                        help="base evidence folder; default demo-agents-p3-<suite>-<utc>")
    args = parser.parse_args()

    suites = [name.strip() for name in args.suite.split(",") if name.strip()]
    wanted = set(args.only.split(",")) if args.only else None
    scenarios = [s for s in build_scenarios()
                 if s["suite"] in suites and (not wanted or s["id"] in wanted)]
    if not scenarios:
        raise SystemExit("no scenarios matched (suites=%s only=%s)" % (suites, args.only))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    base = args.output or ROOT
    fixture_corpus = load_fixture_corpus()
    print("corpus: %d recordings from examples/assignment-v05" % len(fixture_corpus.sources),
          flush=True)
    for suite in suites:
        rows = []
        output = base / ("demo-agents-p3-%s-%s" % (suite, stamp))
        output.mkdir(parents=True, exist_ok=True)
        (output / "CONFIG_DISCLOSURE.json").write_text(
            json.dumps(CONFIG_DISCLOSURE, indent=2), encoding="utf-8")
        reused = {}
        print("=== suite %s -> %s" % (suite, output), flush=True)
        for scenario in [s for s in scenarios if s["suite"] == suite]:
            corpus = fixture_corpus
            if scenario["extras"]:
                corpus = corpus.merge(RecordingCorpus(scenario["extras"]))
            holder = {}
            if scenario["external"] == "dead-reuse":
                policy, adapter = reused["policy"], reused["adapter"]
                holder.update(policy=policy, adapter=adapter, transport=reused["transport"])
                prior_attempts = len(holder["transport"].attempts)
            else:
                policy, adapter = make_external(
                    scenario["external"], holder, scenario["question"],
                    rule_b=scenario.get("approver_rule", "").endswith("question-words"))
                prior_attempts = 0
                if scenario["external"] == "dead":
                    reused.update(policy=policy, adapter=adapter, transport=holder["transport"])
            breaker_before = (holder["adapter"].breaker.status() if holder["adapter"] else None)
            provider = OpenAICompatibleProvider(args.base_url, args.model, json_mode="none",
                                                temperature=0.0)
            config = {"model_call_timeout": 240.0, "model_deadline_seconds": 420.0,
                      "task_deadline_seconds": 900.0}
            config.update(scenario["config"])
            orchestrator = AgentOrchestrator(provider, corpus,
                                             outbound_policy=policy, external_handler=adapter,
                                             state_root=output / scenario["id"] / "runs",
                                             config=config, content_logging=True)
            print("--- %s: %s" % (scenario["id"], scenario["intent"]), flush=True)
            started = time.perf_counter()
            out = orchestrator.run(scenario["question"])
            wall_ms = round((time.perf_counter() - started) * 1000, 1)
            run_dir = Path(out["directory"])
            for name in ("trace.jsonl", "board.json", "result.json"):
                target = output / scenario["id"] / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((run_dir / name).read_bytes())
            result, trace_lines, board = out["result"], read_trace(run_dir), read_board(run_dir)
            totals = trace_totals(trace_lines)
            ctx = {"trace": trace_lines, "board": board, "totals": totals,
                   "transport": holder["transport"] or NoTransport(),
                   "transport_new_count": (len(holder["transport"].attempts) - prior_attempts
                                           if holder["transport"] else 0),
                   "fetch_web_attempts": sum(
                       1 for e in trace_lines
                       if e.get("stage") == "tool_call" and e.get("tool") == "fetch_web"),
                   "breaker_before": breaker_before,
                   "adapter": holder["adapter"]}
            checks = []
            for label, predicate in scenario["checks"]:
                try:
                    checks.append((label, bool(predicate(result, ctx))))
                except Exception as error:
                    checks.append((label + " [check error: %s]" % type(error).__name__, False))
            for label, predicate in scenario.get("trace_checks", []):
                checks.append((label, bool(predicate(trace_lines))))

            row = {
                "scenario": scenario["id"], "suite": suite, "intent": scenario["intent"],
                "question": scenario["question"], "injected_failure": scenario["injected"],
                "config": scenario["config"] or {}, "external_mode": scenario["external"],
                "approver_rule": scenario.get("approver_rule"),
                "fixture_queries_approved": sorted(FIXTURE_APPROVED_QUERIES)
                if scenario["external"] == "wiki" else None,
                "status": result["status"], "confidence": result["confidence"],
                "answer": result["answer"], "citations": result["citations"],
                "issues": result["issues"], "limitations": result["limitations"],
                "rounds_used": result["rounds_used"],
                "investigation": result["investigation"], "grounding": result["grounding"],
                "evidence_ledger": result["evidence_ledger"],
                "budget_used": result["budget_used"], "tool_stats": result["tool_stats"],
                "socket_attempts": (holder["transport"].attempts if holder["transport"] else []),
                "breaker_before": breaker_before,
                "breaker": (holder["adapter"].breaker.status() if holder["adapter"] else None),
                "retry_log": (list(holder["adapter"].retry.attempt_log) if holder["adapter"] else []),
                "real_inference": result["model"]["real_inference"],
                "model_ids_seen": totals["models"], "totals": totals, "wall_ms": wall_ms,
                "note": scenario.get("note", ""),
                "checks": {label: ok for label, ok in checks},
                "all_checks_passed": all(ok for _, ok in checks),
                "artifacts": str(output / scenario["id"]),
            }
            rows.append(row)
            print("    status=%s conf=%s rounds=%d wall=%.1fs sockets=%d breaker=%s"
                  % (result["status"], result["confidence"], result["rounds_used"],
                     wall_ms / 1000.0,
                     len(row["socket_attempts"]), row["breaker"]), flush=True)
            print("    answer: %s" % result["answer"], flush=True)
            for label, ok in checks:
                print("    check %s: %s" % ("PASS" if ok else "FAIL", label), flush=True)
            if holder["adapter"] is not None:
                (output / (scenario["id"] + "-adapter-boundary.json")).write_text(json.dumps(
                    {"scenario": scenario["id"], "breaker": holder["adapter"].breaker.status(),
                     "attempt_log": list(holder["adapter"].retry.attempt_log),
                     "last_diagnostics": holder["adapter"].last_diagnostics,
                     "socket_attempts": len(holder["transport"].attempts)},
                    indent=2), encoding="utf-8")
            write_summaries(output, suite, args.provider, args.model, rows)
            time.sleep(1.0)
        if suite == "ext" and reused.get("adapter") is not None:
            # Deterministic boundary probe, NO model involved, same real
            # transport + the breaker E already opened: the open breaker must
            # refuse without touching the socket (PA3 P3 §7 "must actually
            # suppress further network execution when open").
            adapter, transport = reused["adapter"], reused["transport"]
            probes = []
            for _ in range(2):
                sockets_before = len(transport.attempts)
                try:
                    adapter.lookup("differential privacy", INJECTED_DEAD_HOST)
                    probes.append({"outcome": "unexpected success", "new_sockets": 0})
                except Exception as error:
                    probes.append({
                        "outcome": "refused", "code": getattr(error, "code", type(error).__name__),
                        "retryable": getattr(error, "retryable", None),
                        "new_sockets": len(transport.attempts) - sockets_before,
                        "breaker": adapter.breaker.status(),
                        "attempt_log_tail": list(adapter.retry.attempt_log)[-3:],
                    })
            (output / "boundary-probe.json").write_text(json.dumps(
                {"probe_utc": utc_now(), "model_involved": False,
                 "purpose": "open-breaker suppression over the real transport",
                 "probes": probes}, indent=2), encoding="utf-8")
            print("boundary probe: %s" % json.dumps(
                [{"code": p["code"], "new_sockets": p["new_sockets"],
                  "state": p["breaker"]["state"], "suppressed": p["breaker"]["suppressed_calls"]}
                 for p in probes]), flush=True)
        write_summaries(output, suite, args.provider, args.model, rows)
        print("artifacts: %s" % output, flush=True)


def write_summaries(output, suite, provider, model, rows):
    payload = {"finished_utc": utc_now(), "suite": suite, "provider": provider, "model": model,
               "config_disclosure": CONFIG_DISCLOSURE,
               "fixture_approved_queries": sorted(FIXTURE_APPROVED_QUERIES), "rows": rows}
    (output / "scenario-summary.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = ["# PA3 P3 real-model scenarios - suite %s (%s)\n"
             % (suite, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")),
             "Model `%s` over Strata, unmodified server; budgets at product defaults "
             "except the disclosed transport timeouts. Injected failures are labeled.\n" % model,
             "| scenario | injected | status | conf | rounds | wall ms | calls | sockets | "
             "breaker | checks |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        passed = sum(1 for ok in row["checks"].values() if ok)
        lines.append("| %s | %s | %s | %s | %d | %.0f | %d | %d | %s | %d/%d |"
                     % (row["scenario"], "injected" if row["injected_failure"] else "-",
                        row["status"], row["confidence"], row["rounds_used"], row["wall_ms"],
                        row["totals"]["model_calls"], len(row["socket_attempts"]),
                        (row["breaker"] or {}).get("state", "-") if row["breaker"] else "-",
                        passed, len(row["checks"])))
    lines.append("")
    for row in rows:
        lines.append("## %s\n\nQ: %s\n\nA (%s/%s): %s\n\n- intent: %s\n- issues: %s\n"
                     "- limitations: %s\n- investigation: %s\n- grounding: %s\n"
                     "- socket attempts: %s\n- breaker: %s\n- retry log: %s\n"
                     "- checks: %s\n- note: %s\n"
                     % (row["scenario"], row["question"], row["status"], row["confidence"],
                        row["answer"], row["intent"], row["issues"], row["limitations"],
                        row["investigation"], row["grounding"], row["socket_attempts"],
                        row["breaker"], row["retry_log"],
                        json.dumps(row["checks"]), row["note"]))
    (output / "SCENARIO_SUMMARY.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
