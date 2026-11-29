"""PA3 milestone 1: coordination skeleton, contracts, ACLs, budgets, feedback loop.

These are deterministic architecture-and-control tests driven by the scripted
provider. They verify plumbing, not model intelligence; the assignment's
real-model evaluation suite is separate (eval/, later phase).
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prototype import agent_llm
from prototype.agent_corpus import RecordingCorpus, evidence_id
from prototype.agent_llm import (OpenAICompatibleProvider, ProviderError,
                                 ScriptedModelProvider)
from prototype.agent_messages import make_message, validate_message
from prototype.agent_orchestrator import AgentOrchestrator
from prototype.agent_roles import call_model
from prototype.agent_tools import OutboundPolicy, TaskBudget, ToolRegistry, ToolSpec
from prototype.schemas import SchemaError


def corpus():
    return RecordingCorpus(
        {
            "business": {
                "title": "Business meeting fixture",
                "duration": 10.0,
                "segments": [
                    {"start": 0.0, "end": 5.0, "text": "Alice will send the revised budget by Friday."},
                    {"start": 5.0, "end": 10.0, "text": "The original stays on the zebra-marked encrypted drive."},
                ],
            },
            "lecture": {
                "title": "Lecture fixture",
                "duration": 8.0,
                "segments": [
                    {"start": 0.0, "end": 8.0, "text": "The discount factor controls how much future rewards matter."},
                ],
            },
        }
    )


ROUTE = {"route": "LOCAL"}


def search_tool(query, source_id=None, limit=5):
    return {"action": "tool", "tool": "search_recordings",
            "arguments": {"query": query, **({"source_id": source_id} if source_id else {})}}


def submit_tool(refs):
    return {"action": "submit", "evidence": list(refs)}


def claim(text, status="supported", evidence=(), against=(), resolution=None, grounds=()):
    """One claim-grounding entry (the P3 Verifier contract).

    Scripted providers drive architecture mechanics; claim semantics have
    their own tests (GroundingPolicyTests). Scripted verdicts still have to
    satisfy the shipped contract, so each one states the actual claim its own
    citations support."""
    entry = {"claim": text, "status": status}
    if evidence:
        entry["evidence_ids"] = list(evidence)
    if against:
        entry["contradicting_evidence_ids"] = list(against)
    if resolution:
        entry["resolution"] = resolution
        entry["resolution_evidence_ids"] = list(grounds)
    return entry


class EnvelopeTests(unittest.TestCase):
    def valid(self):
        return make_message("orchestrator", "archivist", "task", "a" * 12, 1,
                            {"question": "When is the budget due?", "route": "LOCAL"})

    # 1. valid handoff
    def test_valid_handoff_round_trip(self):
        message = self.valid()
        validated = validate_message(message, expected_sender="orchestrator", task_id="a" * 12)
        self.assertEqual(validated["intent"], "task")

    # 2. missing required field
    def test_missing_required_field_rejected(self):
        message = self.valid()
        del message["msg_id"]
        with self.assertRaises(SchemaError):
            validate_message(message)
        payload = make_message("verifier", "orchestrator", "verdict", "a" * 12, 1,
                               {"sufficient": True, "answer": "x", "confidence": "HIGH",
                                "claims": [{"claim": "x", "status": "supported"}]})
        del payload["payload"]["sufficient"]
        with self.assertRaises(SchemaError):
            validate_message(payload)

    # 3. invalid field types
    def test_invalid_types_rejected(self):
        message = self.valid()
        message["round"] = "1"
        with self.assertRaises(SchemaError):
            validate_message(message)
        with self.assertRaises(SchemaError):
            make_message("orchestrator", "archivist", "task", "a" * 12, 1,
                         {"question": "x", "route": "SIDEWAYS"})

    # 4. spoofed identity / smuggled keys
    def test_spoofed_identity_and_smuggled_keys_rejected(self):
        message = self.valid()
        message["sender"] = "user"  # an agent claiming someone else's identity
        with self.assertRaises(SchemaError):
            validate_message(message, expected_sender="orchestrator")
        verdict = {"sufficient": True, "answer": "x", "confidence": "HIGH",
                   "permissions": ["fetch_web"]}  # messages cannot carry policy
        with self.assertRaises(SchemaError):
            make_message("verifier", "orchestrator", "verdict", "a" * 12, 1, verdict)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.registry = ToolRegistry()
        self.registry.add(ToolSpec("ping", lambda n: self.calls.append(n) or {"pong": n},
                                   {"type": "object", "additionalProperties": False,
                                    "required": ["n"],
                                    "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 5}}},
                                   ("archivist",)))
        self.budget = TaskBudget(max_tool_calls=3, max_external_calls=1)

    # 5. unknown tool rejected before execution
    def test_unknown_tool_never_executes(self):
        result = self.registry.dispatcher("archivist", "t", self.budget).call("delete_everything", {"n": 1})
        self.assertEqual(result["error"], "unknown_tool")
        self.assertEqual(self.calls, [])

    # 6. valid tool denied to an unauthorized agent
    def test_acl_denies_verifier(self):
        result = self.registry.dispatcher("verifier", "t", self.budget).call("ping", {"n": 2})
        self.assertEqual(result["error"], "permission_denied")
        self.assertEqual(self.calls, [])

    # 7. invalid arguments rejected before execution
    def test_invalid_arguments_rejected(self):
        dispatcher = self.registry.dispatcher("archivist", "t", self.budget)
        for arguments in ({"n": 0}, {"n": 99}, {}, {"n": "1"}, {"n": 1, "extra": 2}):
            self.assertEqual(dispatcher.call("ping", arguments).get("error"), "invalid_arguments")
        self.assertEqual(self.calls, [])

    def test_budget_stops_after_limit(self):
        dispatcher = self.registry.dispatcher("archivist", "t", self.budget)
        for _ in range(3):
            self.assertTrue(dispatcher.call("ping", {"n": 1})["ok"])
        self.assertEqual(dispatcher.call("ping", {"n": 1}).get("error"), "budget_exhausted")
        self.assertEqual(len(self.calls), 3)

    # 15b. external denied by ACL even with policy on
    def test_external_denied_to_verifier_even_with_policy(self):
        policy = OutboundPolicy(enabled=True, hosts={"en.wikipedia.org"}, approver=lambda h, q: True)
        registry = ToolRegistry(outbound_policy=policy)
        registry.add(ToolSpec("fetch_web", lambda query, host: {"snippets": []},
                              {"type": "object", "additionalProperties": False,
                               "required": ["query", "host"],
                               "properties": {"query": {"type": "string"}, "host": {"type": "string"}}},
                              ("archivist",), external=True))
        result = registry.dispatcher("verifier", "t", TaskBudget()).call(
            "fetch_web", {"query": "anything", "host": "en.wikipedia.org"})
        self.assertEqual(result["error"], "permission_denied")


class OrchestratorTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / "runs"

    def run_scenario(self, responses, *, config=None, fail_at=None, content_logging=False,
                     policy=None, external_handler=None):
        provider = ScriptedModelProvider(responses, fail_at=fail_at)
        orchestrator = AgentOrchestrator(
            provider, corpus(), state_root=self.state, config=config,
            content_logging=content_logging, outbound_policy=policy,
            external_handler=external_handler,
        )
        return orchestrator.run("What did the zebra-quest team decide about the budget?")

    def read_trace(self, directory):
        return (Path(directory) / "trace.jsonl").read_text(encoding="utf-8")

    def ref(self, source_id, start, end):
        return {"source_id": source_id, "start": start, "end": end}


class FeedbackLoopTests(OrchestratorTestCase):
    # 8. successful Archivist -> Verifier handoff (single round)
    def test_single_round_success(self):
        out = self.run_scenario([
            ROUTE,
            search_tool("budget revised friday", "business"),
            submit_tool([self.ref("business", 0.0, 5.0)]),
            {"sufficient": True, "confidence": "HIGH", "answer": "The revised budget was promised for Friday.",
             "claims": [claim("Alice promised to send the revised budget by Friday",
                              evidence=[evidence_id("business", 0.0, 5.0)])],
             "citations": [evidence_id("business", 0.0, 5.0)]},
        ])
        result = out["result"]
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["confidence"], "HIGH")
        self.assertEqual(result["citations"], [evidence_id("business", 0.0, 5.0)])
        self.assertEqual(result["rounds_used"], 1)
        board = json.loads((Path(out["directory"]) / "board.json").read_text(encoding="utf-8"))
        self.assertEqual(board["records"][0]["excerpt"], "Alice will send the revised budget by Friday.")
        trace = self.read_trace(out["directory"])
        final = [json.loads(line) for line in trace.splitlines()
                 if json.loads(line).get("event") == "final_response"]
        self.assertEqual(final[-1]["sender"], "orchestrator")  # only the orchestrator publishes

    # 9 + 10. verifier requests more evidence; second round succeeds
    def test_feedback_round(self):
        out = self.run_scenario([
            ROUTE,
            search_tool("discount factor rewards", "lecture"),
            submit_tool([self.ref("lecture", 0.0, 8.0)]),
            {"sufficient": False, "confidence": "LOW", "answer": "",
             "claims": [claim("the budget decision asked about", status="unsupported")],
             "request": {"queries": ["budget revised send friday"],
                         "reasons": ["missing budget evidence"]}},
            search_tool("budget revised send friday"),
            submit_tool([self.ref("business", 0.0, 5.0)]),
            {"sufficient": True, "confidence": "HIGH",
             "answer": "Budget by Friday; the discount factor weights future rewards.",
             "claims": [claim("the discount factor weights future rewards", evidence=[evidence_id("lecture", 0.0, 8.0)]),
                        claim("the revised budget is due Friday", evidence=[evidence_id("business", 0.0, 5.0)])],
             "citations": [evidence_id("lecture", 0.0, 8.0), evidence_id("business", 0.0, 5.0)]},
        ])
        result = out["result"]
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["rounds_used"], 2)
        self.assertEqual(len(result["citations"]), 2)
        trace_events = [json.loads(line) for line in self.read_trace(out["directory"]).splitlines()]
        requests = [event for event in trace_events if event.get("event") == "retrieval_request"]
        self.assertEqual(requests[0]["sender"], "verifier")
        self.assertIn("feedback", [event["stage"] for event in trace_events])

    # 11. feedback-loop exhaustion -> explicit LOW/abstain, never a hang
    def test_feedback_exhaustion(self):
        insufficient = {"sufficient": False, "confidence": "LOW", "answer": "",
                        "claims": [claim("the budget decision asked about", status="unsupported")],
                        "request": {"queries": ["more evidence"]}}
        out = self.run_scenario([
            ROUTE,
            search_tool("budget", "lecture"),
            submit_tool([self.ref("lecture", 0.0, 8.0)]),
            insufficient,
            search_tool("budget", "lecture"),
            submit_tool([self.ref("lecture", 0.0, 8.0)]),
            insufficient,
        ])
        result = out["result"]
        self.assertEqual(result["status"], "abstain")
        self.assertEqual(result["confidence"], "LOW")
        self.assertEqual(result["rounds_used"], 2)
        self.assertEqual(out["result"]["answer"],
                         "I could not ground an answer in the available evidence.")

    # 12. tool-call budget: denials are observed and traced, loop still converges
    def test_tool_budget_exhaustion(self):
        out = self.run_scenario(
            [
                ROUTE,
                search_tool("budget", "business"),
                search_tool("budget", "business"),
                search_tool("budget", "business"),  # third exceeds the budget
                submit_tool([self.ref("business", 0.0, 5.0)]),
                {"sufficient": True, "confidence": "MED", "answer": "Budget for Friday.",
                 "claims": [claim("the budget is due Friday", evidence=[evidence_id("business", 0.0, 5.0)])],
                 "citations": [evidence_id("business", 0.0, 5.0)]},
            ],
            config={"max_tool_calls": 2},
        )
        self.assertEqual(out["result"]["status"], "answered")
        self.assertEqual(out["result"]["budget_used"]["tool_calls"], 2)
        trace_events = [json.loads(line) for line in self.read_trace(out["directory"]).splitlines()]
        self.assertIn("budget_exhausted", [event.get("error") for event in trace_events])

    # 13. duplicate write protection via idempotency keys
    def test_duplicate_write_prevented(self):
        op_id = "ab" * 6
        out = self.run_scenario([
            ROUTE,
            {"action": "tool", "tool": "save_note",
             "arguments": {"note": "Budget promised Friday.", "op_id": op_id}},
            {"action": "tool", "tool": "save_note",
             "arguments": {"note": "Budget promised Friday.", "op_id": op_id}},
            submit_tool([self.ref("business", 0.0, 5.0)]),
            {"sufficient": True, "confidence": "HIGH", "answer": "Friday.",
             "claims": [claim("the budget is due Friday", evidence=[evidence_id("business", 0.0, 5.0)])],
             "citations": [evidence_id("business", 0.0, 5.0)]},
        ])
        notes = list(Path(out["directory"]).glob("note-*.json"))
        self.assertEqual(len(notes), 1)
        trace_events = [json.loads(line) for line in self.read_trace(out["directory"]).splitlines()]
        self.assertTrue(any(event.get("duplicate") for event in trace_events))

    # 14. invalid provenance rejected: model cannot cite a nonexistent passage
    def test_invalid_provenance_rejected(self):
        out = self.run_scenario([
            ROUTE,
            search_tool("budget", "business"),
            submit_tool([self.ref("business", 0.0, 4.9)]),  # no such passage span
            # and the Verifier is still consulted, on the candidate it found.
            # Revised P3 Verdict contract: "nothing further could settle this"
            # is now expressed as sufficient=true with an empty answer (the
            # explicit-abstention path); sufficient=false requires a request,
            # which test_agent_p3.VerdictRequestContractTests pins directly.
            {"sufficient": True, "confidence": "LOW", "answer": "",
             "claims": [claim("the budget decision asked about", status="unsupported")]},
        ])
        self.assertEqual(out["result"]["status"], "abstain")
        self.assertIn("evidence_rejected", out["result"]["issues"])
        board = json.loads((Path(out["directory"]) / "board.json").read_text(encoding="utf-8"))
        # P3 behavior change, deliberate: the SELECTED tier stays empty (the
        # model's span was invalid), but the passage it actually retrieved
        # survives as a candidate. Pre-P3 this board was empty (version 0),
        # which is the mechanism that let the Verifier be skipped entirely —
        # the observed S3 failure. See test_agent_p3.CandidateEvidenceTests.
        self.assertEqual(board["records"], [])
        self.assertTrue(board["candidates"])
        self.assertEqual(board["candidates"][0]["retrieval"]["tool"], "search_recordings")

    # 15a. external retrieval is denied by the default policy; local-only answer still works
    def test_external_disabled_by_default(self):
        out = self.run_scenario([
            {"route": "BOTH"},
            {"action": "tool", "tool": "fetch_web",
             "arguments": {"query": "discount factor reinforcement learning", "host": "en.wikipedia.org"}},
            search_tool("discount factor", "lecture"),
            submit_tool([self.ref("lecture", 0.0, 8.0)]),
            {"sufficient": True, "confidence": "MED",
             "answer": "The discount factor controls how much future rewards matter (local evidence only).",
             "claims": [claim("the discount factor controls how much future rewards matter",
                              evidence=[evidence_id("lecture", 0.0, 8.0)])],
             "citations": [evidence_id("lecture", 0.0, 8.0)]},
        ])
        self.assertEqual(out["result"]["status"], "answered")
        trace_events = [json.loads(line) for line in self.read_trace(out["directory"]).splitlines()]
        denials = [event for event in trace_events if event.get("error") == "external_disabled"]
        self.assertTrue(denials)

    # approval is separate from display: policy with host but no approver still denies
    def test_query_requires_approval_not_just_allowlisted_host(self):
        policy = OutboundPolicy(enabled=True, hosts={"en.wikipedia.org"})  # approver=None
        out = self.run_scenario([
            {"route": "EXTERNAL"},
            {"action": "tool", "tool": "fetch_web",
             "arguments": {"query": "discount factor", "host": "en.wikipedia.org"}},
            submit_tool([self.ref("lecture", 0.0, 8.0)]),
            {"sufficient": True, "confidence": "MED", "answer": "Local-only answer.",
             "claims": [claim("the lecture defined the discount factor", evidence=[evidence_id("lecture", 0.0, 8.0)])],
             "citations": [evidence_id("lecture", 0.0, 8.0)]},
        ], policy=policy)
        trace_events = [json.loads(line) for line in self.read_trace(out["directory"]).splitlines()]
        self.assertIn("approval_required", [event.get("error") for event in trace_events])

    # 16. model-provider failure is explicit, not an exception leaking out
    def test_provider_failure_is_explicit(self):
        out = self.run_scenario([
            ROUTE,
            search_tool("budget", "business"),  # never consumed (failure injected here)
        ], fail_at=1, config={"max_repairs": 0})
        self.assertEqual(out["result"]["status"], "failed_model")
        self.assertTrue(any(issue.startswith("model_failure_archivist") for issue in out["result"]["issues"]))
        self.assertEqual(out["result"]["answer"], "")

    # routing failure keeps a deterministic local fallback
    def test_routing_failure_defaults_local(self):
        out = self.run_scenario(
            [
                {"route": "LOCAL"},  # consumed by the injected failure
                search_tool("budget friday", "business"),
                submit_tool([self.ref("business", 0.0, 5.0)]),
                {"sufficient": True, "confidence": "MED", "answer": "Friday.",
                 "claims": [claim("the budget is due Friday", evidence=[evidence_id("business", 0.0, 5.0)])],
                 "citations": [evidence_id("business", 0.0, 5.0)]},
            ],
            fail_at=0,
            config={"max_repairs": 0},
        )
        self.assertIn("routing_defaulted", "".join(out["result"]["issues"]))
        self.assertEqual(out["result"]["status"], "answered")

    # 17. unsupported answer -> LOW confidence, partial status
    def test_unsupported_answer_downgraded(self):
        out = self.run_scenario([
            ROUTE,
            search_tool("budget", "business"),
            submit_tool([self.ref("business", 0.0, 5.0)]),
            {"sufficient": True, "confidence": "HIGH",
             "answer": "The budget was tripled to a million dollars.",  # not supported by the citation
             "claims": [claim("the budget was tripled to a million dollars", status="unsupported")],
             "citations": ["dead" * 3]},  # not on the board
        ])
        self.assertEqual(out["result"]["status"], "partial")
        self.assertEqual(out["result"]["confidence"], "LOW")
        self.assertEqual(out["result"]["citations"], [])
        self.assertIn("citation_not_on_board", out["result"]["issues"])

    # 18. content-free default logs; content only in explicit evaluation mode
    def test_default_logs_are_content_free(self):
        responses = [
            ROUTE,
            search_tool("budget revised friday", "business"),
            submit_tool([self.ref("business", 0.0, 5.0)]),
            {"sufficient": True, "confidence": "HIGH", "answer": "Budget promised for Friday.",
             "claims": [claim("the budget was promised for Friday", evidence=[evidence_id("business", 0.0, 5.0)])],
             "citations": [evidence_id("business", 0.0, 5.0)]},
        ]
        quiet = self.run_scenario(list(responses))
        trace = self.read_trace(quiet["directory"])
        self.assertNotIn("zebra-quest", trace)     # question text not logged
        self.assertNotIn("zebra-marked", trace)    # excerpt text not logged
        loud = self.run_scenario(list(responses), content_logging=True)
        loud_trace = self.read_trace(loud["directory"])
        self.assertIn("zebra-quest", loud_trace)   # explicit evaluation mode records content
        self.assertIn("promised for Friday", loud_trace)


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / "runs"

    # scripted fixture with an invalid response exercises the repair path
    def test_invalid_model_shape_repaired_once(self):
        provider = ScriptedModelProvider([
            ROUTE,
            {"action": "tool"},  # invalid: no tool name -> schema error -> repair
            search_tool("budget", "business"),
            submit_tool([{"source_id": "business", "start": 0.0, "end": 5.0}]),
            {"sufficient": True, "confidence": "MED", "answer": "Friday.",
             "claims": [claim("the budget is due Friday", evidence=[evidence_id("business", 0.0, 5.0)])],
             "citations": [evidence_id("business", 0.0, 5.0)]},
        ])
        orchestrator = AgentOrchestrator(provider, corpus(), state_root=self.state)
        out = orchestrator.run("budget?")
        self.assertEqual(out["result"]["status"], "answered")

    def test_scripted_provider_reports_no_real_inference(self):
        provider = ScriptedModelProvider([])
        self.assertFalse(provider.real_inference)
        with self.assertRaises(ProviderError):
            provider.complete(system="s", user="u", schema={"type": "object"})


class ModelBudgetTests(OrchestratorTestCase):
    """P2 infrastructure: bounded token escalation, kind-specific bounded
    retries, hard attempt caps, wall-clock deadlines, attempt budgets."""

    def orch(self, provider, config=None):
        return AgentOrchestrator(provider, corpus(), state_root=self.state, config=config)

    def answerable_scripted(self, **kwargs):
        return ScriptedModelProvider({
            "routing": ROUTE,
            "archivist_turn": [search_tool("budget friday", "business"),
                               submit_tool([self.ref("business", 0.0, 5.0)])],
            "verifier_pass": {"sufficient": True, "confidence": "HIGH", "answer": "Friday.",
                              "claims": [claim("the budget is due Friday", evidence=[evidence_id("business", 0.0, 5.0)])],
                              "citations": [evidence_id("business", 0.0, 5.0)]},
        }, **kwargs)

    # empty visible content escalates the token budget instead of repeating
    def test_empty_response_escalates_token_budget(self):
        provider = self.answerable_scripted(fail_on={"routing": 0}, fail_kind="empty")
        out = self.orch(provider).run("budget?")
        self.assertEqual(out["result"]["status"], "answered")
        self.assertEqual(provider.stage_calls["routing"], 2)  # injected empty + escalated retry
        trace = self.read_trace(out["directory"])
        self.assertIn('"kind": "empty"', trace)
        self.assertIn('"max_tokens": 1800', trace)  # 900 -> 1800 escalation visible

    # truncation escalates too (reasoning model spent the whole budget)
    def test_truncated_response_escalates_token_budget(self):
        provider = self.answerable_scripted(fail_on={"routing": 0}, fail_kind="truncated")
        out = self.orch(provider).run("budget?")
        self.assertEqual(out["result"]["status"], "answered")
        self.assertIn('"kind": "truncated"', self.read_trace(out["directory"]))

    # transport kinds are NOT escalated or repaired: explicit failure, one shot
    def test_transport_failure_is_not_escalated(self):
        provider = ScriptedModelProvider([ROUTE, search_tool("budget", "business")],
                                         fail_at=1, fail_kind="timeout")
        out = self.orch(provider).run("budget?")
        self.assertEqual(out["result"]["status"], "failed_model")
        self.assertTrue(any(issue.endswith(":timeout") for issue in out["result"]["issues"]))
        self.assertEqual(provider.calls, 2)  # routing ok + the one failed call

    # parse/schema repairs are bounded; the attempt cap is hard
    def test_repairs_bounded_and_attempt_cap_hard(self):
        invalid = {"action": "teleport"}  # not in the action enum: schema-invalid
        provider = ScriptedModelProvider({
            "routing": ROUTE,
            "archivist_turn": [dict(invalid), dict(invalid), dict(invalid), dict(invalid)],
        })
        out = self.orch(provider, config={"max_repairs": 1}).run("budget?")
        self.assertEqual(out["result"]["status"], "failed_model")
        self.assertTrue(any(issue.endswith(":schema") for issue in out["result"]["issues"]))
        # 1 routing + (1 attempt + 1 repair = 2 attempts) then cap logic stops
        self.assertEqual(provider.stage_calls["archivist_turn"], 2)
        self.assertEqual(provider.calls, 3)

    # wall-clock deadline per decision: exhausted budget -> explicit kinds
    def test_wall_clock_deadline_is_explicit(self):
        provider = self.answerable_scripted()
        out = self.orch(provider, config={"model_deadline_seconds": 0}).run("budget?")
        self.assertEqual(out["result"]["status"], "failed_model")
        self.assertIn("routing_defaulted:deadline", out["result"]["issues"])
        self.assertTrue(any(issue.endswith(":deadline") for issue in out["result"]["issues"]))

    def test_agent_call_budget_exhaustion_is_explicit(self):
        provider = self.answerable_scripted()
        out = self.orch(provider, config={"max_agent_calls": 1}).run("budget?")
        self.assertEqual(out["result"]["status"], "failed_model")
        self.assertTrue(any(issue.endswith(":budget") for issue in out["result"]["issues"]))

    def test_result_carries_attempt_stats(self):
        out = self.orch(self.answerable_scripted()).run("budget?")
        self.assertEqual(out["result"]["status"], "answered")
        used = out["result"]["budget_used"]
        self.assertGreaterEqual(used["attempts"], 1)
        stats = out["result"]["tool_stats"]
        self.assertGreaterEqual(stats["attempted"], 1)
        self.assertGreaterEqual(stats["executed"], 1)
        self.assertGreaterEqual(stats["succeeded"], 1)

    # invalid/denied attempts are not free: they consume the attempt budget
    def test_hammering_invalid_tools_exhausts_attempt_budget(self):
        bad = {"action": "tool", "tool": "no_such_tool", "arguments": {}}
        provider = ScriptedModelProvider({
            "routing": ROUTE,
            "archivist_turn": [dict(bad), dict(bad), dict(bad), dict(bad), dict(bad), dict(bad),
                               submit_tool([self.ref("business", 0.0, 5.0)])],
            "verifier_pass": {"sufficient": True, "confidence": "MED", "answer": "Friday.",
                              "claims": [claim("the budget is due Friday", evidence=[evidence_id("business", 0.0, 5.0)])],
                              "citations": [evidence_id("business", 0.0, 5.0)]},
        })
        out = self.orch(provider, config={"max_decisions_per_round": 6, "max_tool_calls": 1}).run("budget?")
        self.assertIn("attempt_budget_exhausted", out["result"]["tool_stats"]["denied"])
        self.assertEqual(out["result"]["tool_stats"]["denied"]["unknown_tool"], 5)
        # 5 attempts max (1 authorized allowance + 4); further calls denied
        self.assertEqual(out["result"]["budget_used"]["attempts"], 5)


class ProviderClassificationTests(unittest.TestCase):
    """Error taxonomy on the OpenAI-compatible provider, offline via canned
    server bodies (no network in unit tests)."""

    ROUTE_SCHEMA_LOCAL = {"type": "object", "required": ["route"],
                          "properties": {"route": {"enum": ["LOCAL"]}}}

    def provider(self, **kwargs):
        return OpenAICompatibleProvider("http://127.0.0.1:9", "test-model", **kwargs)

    def canned(self, body):
        return mock.patch.object(agent_llm, "http_json", return_value=body)

    def body(self, content, finish="stop", reasoning=None, usage=None):
        message = {"content": content}
        if reasoning is not None:
            message["reasoning_content"] = reasoning
        return {"choices": [{"message": message, "finish_reason": finish}],
                "model": "test-model-1", "usage": usage}

    def test_truncation_is_its_own_kind(self):
        with self.canned(self.body('{"route":', finish="length")):
            with self.assertRaises(ProviderError) as caught:
                self.provider().complete(system="s", user="u", schema=self.ROUTE_SCHEMA_LOCAL)
        self.assertEqual(caught.exception.kind, "truncated")

    def test_empty_content_is_its_own_kind(self):
        with self.canned(self.body("   ")):
            with self.assertRaises(ProviderError) as caught:
                self.provider().complete(system="s", user="u", schema=self.ROUTE_SCHEMA_LOCAL)
        self.assertEqual(caught.exception.kind, "empty")

    def test_invalid_json_and_schema_invalid_are_distinct(self):
        with self.canned(self.body("definitely not json")):
            with self.assertRaises(ProviderError) as caught:
                self.provider().complete(system="s", user="u", schema=self.ROUTE_SCHEMA_LOCAL)
        self.assertEqual(caught.exception.kind, "parse")
        with self.canned(self.body('{"route": "SIDEWAYS"}')):
            with self.assertRaises(ProviderError) as caught:
                self.provider().complete(system="s", user="u", schema=self.ROUTE_SCHEMA_LOCAL)
        self.assertEqual(caught.exception.kind, "schema")

    def test_explicit_null_model_falls_back_to_configured(self):
        # defensive pin: a server replying with "model": null must never
        # put a null model id into results/traces
        body = self.body('{"route": "LOCAL"}')
        body["model"] = None
        with self.canned(body):
            result = self.provider().complete(system="s", user="u",
                                              schema=self.ROUTE_SCHEMA_LOCAL)
        self.assertEqual(result["model"], "test-model")

    def test_reasoning_content_never_surfaces_and_tokens_tracked_separately(self):
        body = self.body('{"route": "LOCAL"}',
                         reasoning="PRIVATE-THOUGHT-KEEP-OUT chain of thought",
                         usage={"prompt_tokens": 10, "completion_tokens": 25,
                                "completion_tokens_details": {"reasoning_tokens": 15}})
        with self.canned(body):
            result = self.provider().complete(system="s", user="u", schema=self.ROUTE_SCHEMA_LOCAL)
        self.assertEqual(result["data"], {"route": "LOCAL"})
        self.assertEqual(result["usage"]["reasoning_tokens"], 15)
        self.assertEqual(result["usage"]["completion_tokens"], 25)
        # the returned result must contain no trace of reasoning text
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_unsupported_response_format_downgrades_once(self):
        def fake_http(url, payload, timeout, headers=None):
            if "response_format" in payload:
                raise ProviderError("http", "server returned HTTP 502")
            return self.body('{"route": "LOCAL"}')

        provider = self.provider(json_mode="object")
        with mock.patch.object(agent_llm, "http_json", side_effect=fake_http):
            result = provider.complete(system="s", user="u", schema=self.ROUTE_SCHEMA_LOCAL)
        self.assertEqual(result["data"], {"route": "LOCAL"})
        self.assertTrue(result["capability_downgraded"])
        self.assertEqual(provider.json_mode, "none")  # negotiated, persistent
        self.assertFalse(provider.capabilities["json_object"])

    def test_dead_server_stays_a_transport_error(self):
        def fake_http(url, payload, timeout, headers=None):
            raise ProviderError("http", "server returned HTTP 502")

        provider = self.provider(json_mode="object")
        with mock.patch.object(agent_llm, "http_json", side_effect=fake_http):
            with self.assertRaises(ProviderError) as caught:
                provider.complete(system="s", user="u", schema=self.ROUTE_SCHEMA_LOCAL)
        self.assertEqual(caught.exception.kind, "http")


class ControllerTests(unittest.TestCase):
    """call_model bounded-controller semantics."""

    SCHEMA = {"type": "object", "required": ["route"], "properties": {"route": {"enum": ["LOCAL"]}}}

    def test_controller_meta_reports_first_attempt_and_escalation(self):
        provider = ScriptedModelProvider({"routing": self.ROUTE_FIXTURE()},
                                         fail_on={"routing": 0}, fail_kind="truncated")
        result = call_model(provider, "s", "u", self.SCHEMA, stage="routing")
        self.assertEqual(result["meta"]["attempts"], ["truncated", "ok"])
        self.assertEqual(result["meta"]["first_attempt"], "truncated")
        self.assertEqual(result["meta"]["escalations"], 1)

    def test_repairs_carry_kind_not_content(self):
        class Flaky(ScriptedModelProvider):
            seen = []

            def complete(self, **kwargs):
                Flaky.seen.append(kwargs["user"])
                return super().complete(**kwargs)

        provider = Flaky({"routing": [{"bad": 1}, {"route": "LOCAL"}]})
        result = call_model(provider, "s", "plain user prompt", self.SCHEMA, stage="routing",
                           model_budget={"max_repairs": 1})
        self.assertEqual(result["meta"]["repairs"], 1)
        self.assertIn("rejected (schema: response is missing route)", Flaky.seen[1])
        self.assertNotIn("bad", Flaky.seen[1])  # repair note never echoes content

    def test_final_failure_carries_full_attempt_meta(self):
        # benchmark run A lost the attempt history whenever the controller
        # raised: rows showed att=0 even after escalations. The raised error
        # must carry the same bookkeeping as a successful result's meta.
        class AlwaysTruncated(ScriptedModelProvider):
            def complete(self, **kwargs):
                raise ProviderError("truncated", "always truncated")

        with self.assertRaises(ProviderError) as ctx:
            call_model(AlwaysTruncated({"routing": self.ROUTE_FIXTURE()}), "s", "u",
                       self.SCHEMA, stage="routing")
        meta = ctx.exception.meta
        self.assertEqual(meta["attempts"], ["truncated", "truncated", "truncated"])
        self.assertEqual(meta["first_attempt"], "truncated")
        self.assertEqual(meta["escalations"], 2)  # 900->1800->3000, cap stops it
        self.assertEqual(meta["final_max_tokens"], 3000)
        self.assertIsNone(meta["usage_total"])

    def test_deadline_failure_carries_meta(self):
        with self.assertRaises(ProviderError) as ctx:
            call_model(ScriptedModelProvider({"routing": self.ROUTE_FIXTURE()}), "s", "u",
                       self.SCHEMA, stage="routing",
                       model_budget={"deadline_seconds": 0.0})
        self.assertEqual(ctx.exception.kind, "deadline")
        self.assertEqual(ctx.exception.meta["attempts"], [])
        self.assertIsNone(ctx.exception.meta["first_attempt"])

    @staticmethod
    def ROUTE_FIXTURE():
        return {"route": "LOCAL"}


class IdempotencyTests(unittest.TestCase):
    """Write receipts scoped to (task, operation): no cross-task leakage,
    conflicting payloads rejected, repeats return the original receipt."""

    def setUp(self):
        self.writes = []
        self.registry = ToolRegistry()
        self.registry.add(ToolSpec(
            "save", lambda note, op_id: (self.writes.append(note) or {"stored": op_id, "echo": note}),
            {"type": "object", "additionalProperties": False, "required": ["note", "op_id"],
             "properties": {"note": {"type": "string"}, "op_id": {"type": "string"}}},
            ("archivist",), write=True))
        self.budget = TaskBudget(max_tool_calls=10)

    def call(self, task_id, note, op_id):
        return self.registry.dispatcher("archivist", task_id, self.budget).call(
            "save", {"note": note, "op_id": op_id}, op_id)

    def test_repeat_same_operation_returns_receipt_without_rewriting(self):
        first = self.call("task-a", "Budget due Friday.", "ab" * 6)
        second = self.call("task-a", "Budget due Friday.", "ab" * 6)
        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"] and second.get("duplicate"))
        self.assertEqual(second["result"], first["result"])
        self.assertEqual(self.writes, ["Budget due Friday."])
        self.assertEqual(self.registry.stats["duplicate_receipts"], 1)

    def test_same_op_id_in_different_tasks_does_not_share_receipts(self):
        op_id = "cd" * 6
        first = self.call("task-a", "Note A", op_id)
        second = self.call("task-b", "Note B", op_id)
        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"] and not second.get("duplicate"))
        self.assertEqual(self.writes, ["Note A", "Note B"])
        # task-b never sees task-a's receipt, and vice versa
        self.assertNotEqual(first["result"], second["result"])

    def test_conflicting_payload_on_same_key_is_rejected(self):
        op_id = "ef" * 6
        self.call("task-a", "First payload", op_id)
        conflict = self.call("task-a", "DIFFERENT payload", op_id)
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["error"], "idempotency_conflict")
        self.assertEqual(self.writes, ["First payload"])  # original stands
        self.assertEqual(self.registry.stats["denied"]["idempotency_conflict"], 1)


class CallAccountingTests(unittest.TestCase):
    def setUp(self):
        self.hits = []
        self.registry = ToolRegistry()
        self.registry.add(ToolSpec("ping", lambda n: (self.hits.append(n) or {"pong": n}),
                                   {"type": "object", "additionalProperties": False,
                                    "required": ["n"], "properties": {"n": {"type": "integer"}}},
                                   ("archivist",)))
        self.dispatcher = self.registry.dispatcher("archivist", "task-x", TaskBudget(max_tool_calls=2))

    def test_attempt_authorized_executed_succeeded_vocabulary(self):
        self.assertTrue(self.dispatcher.call("ping", {"n": 1})["ok"])
        self.assertFalse(self.dispatcher.call("mystery", {"n": 1})["ok"])       # unknown
        self.assertFalse(self.dispatcher.call("ping", {"n": "x"})["ok"])        # bad args
        self.assertTrue(self.dispatcher.call("ping", {"n": 1})["ok"])           # authorized, over exec budget? no: max=2 -> executed
        self.assertFalse(self.dispatcher.call("ping", {"n": 1})["ok"])          # 3rd: budget_exhausted
        stats = self.registry.stats
        self.assertEqual(stats["attempted"], 5)
        self.assertEqual(stats["authorized"], 3)   # the 3 known+allowed+valid-arg calls (incl. the over-budget one)
        self.assertEqual(stats["executed"], 2)
        self.assertEqual(stats["succeeded"], 2)
        self.assertEqual(stats["repeat_attempts"], 2)  # same (tool,args) twice more
        self.assertEqual(self.hits, [1, 1])

    def test_denied_attempts_consume_budget_first(self):
        dispatcher = self.registry.dispatcher("archivist", "task-y",
                                              TaskBudget(max_tool_calls=1, max_attempts=3))
        dispatcher.call("mystery", {})          # attempt 1
        dispatcher.call("mystery", {})          # attempt 2
        late = dispatcher.call("ping", {"n": 1})  # attempt 3 consumed; valid call blocked? no: 3rd attempt passes gate, but exec budget 1 -> executes
        self.assertTrue(late["ok"])
        exhausted = dispatcher.call("ping", {"n": 2})
        self.assertEqual(exhausted["error"], "attempt_budget_exhausted")


if __name__ == "__main__":
    unittest.main()
