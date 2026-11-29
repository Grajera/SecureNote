"""PA3 milestone 1: coordination skeleton, contracts, ACLs, budgets, feedback loop.

These are deterministic architecture-and-control tests driven by the scripted
provider. They verify plumbing, not model intelligence; the assignment's
real-model evaluation suite is separate (eval/, later phase).
"""

import json
import tempfile
import unittest
from pathlib import Path

from prototype.agent_corpus import RecordingCorpus, evidence_id
from prototype.agent_llm import ProviderError, ScriptedModelProvider
from prototype.agent_messages import make_message, validate_message
from prototype.agent_orchestrator import AgentOrchestrator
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
                               {"sufficient": True, "answer": "x", "confidence": "HIGH"})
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
             "request": {"queries": ["budget revised send friday"], "reasons": ["missing budget evidence"]}},
            search_tool("budget revised send friday"),
            submit_tool([self.ref("business", 0.0, 5.0)]),
            {"sufficient": True, "confidence": "HIGH",
             "answer": "Budget by Friday; the discount factor weights future rewards.",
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
        ])
        self.assertEqual(out["result"]["status"], "abstain")
        self.assertIn("evidence_rejected", out["result"]["issues"])
        board = json.loads((Path(out["directory"]) / "board.json").read_text(encoding="utf-8"))
        self.assertEqual(board["version"], 0)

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


if __name__ == "__main__":
    unittest.main()
