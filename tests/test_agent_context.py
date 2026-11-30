"""PA3 §4.2: per-decision context budget — measurement, compression, refusal.

Deterministic tests, scripted providers only: no model, no network, no
sleeps. They pin the *mechanism* (what gets compressed, in what order, what
is never touched, and what happens when the budget cannot be met). The
calibration of the token estimate against the real provider's own counts is a
separate real-model demonstration (tools/run_pa3_experiments.py, suite `ctx`)
— these tests deliberately cannot prove the estimate is a good one.

  EstimatorTests             the conservative estimate + calibration math
  ObservationFittingTests    stale tool observations: order, digests, markers
  EvidenceViewFittingTests   the Verifier's view: weakest candidates first
  PromptContractTests        system instructions and the objective are never
                             compressed, whatever the budget
  OrchestratorContextTests   accounting in result.json + trace; both refusal
                             paths (Archivist round closed, Verifier refuses
                             without calling the model)
"""

import json
import tempfile
import unittest
from pathlib import Path

from prototype.agent_context import (ContextBudget, calibrate, estimate_tokens,
                                     fit_evidence_view, fit_observations,
                                     observation_digest)
from prototype.agent_llm import ScriptedModelProvider
from prototype.agent_orchestrator import AgentOrchestrator
from prototype.agent_roles import archivist_prompt, verifier_prompt

from test_agents import ROUTE, OrchestratorTestCase, claim, corpus, search_tool, submit_tool


def record(evidence_id, source_id, excerpt, score):
    return {"evidence_id": evidence_id, "source_type": "recording", "source_id": source_id,
            "excerpt": excerpt, "start": 0.0, "end": 5.0, "retrieved_at": "2026-11-30T00:00:00",
            "recorded_at": "2026-11-30T00:00:00+00:00", "selection": "candidate",
            "retrieval": {"tool": "search_recordings", "score": score, "round": 1}}


def observations(count=5, body_words=40):
    """N observations whose bodies are distinguishable and large enough to
    trigger compression under a small budget."""
    items = []
    for index in range(count):
        items.append({
            "tool": "search_recordings", "ok": True, "error": None, "error_detail": None,
            "result": [{"source_id": "src%02d" % index, "start": float(index),
                        "end": float(index) + 5.0,
                        "score": 9.0 - index,
                        "text": "passage %d " % index + ("filler words here " * body_words)}],
        })
    return items


class UsageProvider(ScriptedModelProvider):
    """Scripted responses that also report token usage, so the estimate can
    be checked against a reported actual inside a deterministic test."""

    def __init__(self, responses, usage=None):
        super().__init__(responses)
        self.usage = usage or {"prompt_tokens": 900, "completion_tokens": 100,
                               "reasoning_tokens": None}
        self.prompts = []

    def complete(self, *, system, user, schema, timeout=60.0, max_tokens=None, stage=None):
        self.prompts.append({"stage": stage, "system": system, "user": user,
                             "max_tokens": max_tokens})
        result = super().complete(system=system, user=user, schema=schema, timeout=timeout,
                                  max_tokens=max_tokens, stage=stage)
        result["usage"] = dict(self.usage)
        return result


def trace_events(directory):
    return [json.loads(line)
            for line in (Path(directory) / "trace.jsonl").read_text(encoding="utf-8").splitlines()]


class EstimatorTests(unittest.TestCase):
    def test_estimate_never_drops_below_one_token_per_word(self):
        # the floor every subword tokenizer respects: a word is at least one
        # token, whatever its length
        for text in ("hello world", "When will Alice send the revised budget?",
                     "hello " * 200, json.dumps(
                         {"selected": [record("a" * 12, "s", "x" * 400, 1.0)]})):
            self.assertGreaterEqual(estimate_tokens(text), len(text.split()))

    def test_json_shaped_prompts_estimate_higher_than_prose_of_the_same_length(self):
        """The recalibration, pinned.

        The old `chars/3` heuristic treated JSON and prose as equally dense and
        under-counted 12 of 25 real prompts by up to 35 % (measured 2026-11-30
        against provider-reported usage). The estimate must therefore rise
        clearly above the word count when the text is JSON-shaped, because
        punctuation groups and ids cost tokens."""
        view = json.dumps([record("a%011d" % i, "src", "the revised budget is due Friday " * 4,
                                  5.0 - i) for i in range(6)])
        words = len(view.split())
        self.assertGreater(estimate_tokens(view), words * 2.5)
        prose = "the revised budget is due friday and the drive stays encrypted " * 30
        self.assertGreater(estimate_tokens(prose), len(prose.split()) * 0.9)
        self.assertLess(estimate_tokens(prose), len(prose.split()) * 1.8)

    def test_estimate_grows_with_content(self):
        short = estimate_tokens("one two three")
        long = estimate_tokens("one two three " * 50)
        self.assertGreater(long, short)

    def test_calibration_reports_ratio_and_conservativeness(self):
        result = calibrate([100, 50], [80, 40])
        self.assertEqual(result["pairs"], 2)
        self.assertEqual(result["ratio_est_to_actual"], 1.25)
        self.assertTrue(result["conservative"])
        self.assertEqual(result["underestimated_cases"], 0)

    def test_calibration_flags_underestimates_and_ignores_missing_actuals(self):
        result = calibrate([10, 50], [40, 40])
        self.assertEqual(result["pairs"], 2)
        self.assertFalse(result["conservative"])
        self.assertEqual(result["underestimated_cases"], 1)
        self.assertEqual(calibrate([10], [None])["pairs"], 0)


class ObservationFittingTests(unittest.TestCase):
    def setUp(self):
        self.system = "You are the Archivist agent. <fixed instructions>"
        self.objective = "Question: When is the budget due?\nRoute: LOCAL"

    def test_no_compression_when_inside_the_target(self):
        budget = ContextBudget({"target_prompt_tokens": 5000, "max_prompt_tokens": 6000})
        text, report = fit_observations(budget, self.system, self.objective, observations(3))
        self.assertEqual(report["actions"], [])
        self.assertIn("passage 2", text)
        self.assertFalse(report["over_budget"])

    def test_stale_observations_compress_before_fresh_ones(self):
        budget = ContextBudget({"target_prompt_tokens": 420, "max_prompt_tokens": 2000})
        text, report = fit_observations(budget, self.system, self.objective, observations(5))
        self.assertTrue(report["actions"], "a small budget must trigger compression")
        self.assertIn("passage 4", text)               # newest keeps its body
        self.assertNotIn("passage 0 filler", text)     # oldest lost its body first
        self.assertLess(report["estimated_tokens"], report["estimated_tokens_before"])

    def test_digest_keeps_the_pointers_needed_to_select(self):
        budget = ContextBudget({"target_prompt_tokens": 120, "max_prompt_tokens": 2000})
        text, report = fit_observations(budget, self.system, self.objective, observations(4))
        self.assertIn("src00@0.0-5.0", text)   # source_id + timestamps survive
        self.assertIn("src01@1.0-6.0", text)
        self.assertNotIn("filler words here", text)
        self.assertGreaterEqual(report["observations_dropped"], 1)

    def test_denied_observations_stay_visible_as_denials(self):
        budget = ContextBudget({"target_prompt_tokens": 120, "max_prompt_tokens": 2000})
        items = observations(4)
        items.insert(0, {"tool": "fetch_web", "ok": False, "error": "host_denied",
                         "error_detail": "host must be en.wikipedia.org", "result": None})
        text, _report = fit_observations(budget, self.system, self.objective, items)
        self.assertIn("DENIED (host_denied", text)
        self.assertIn("en.wikipedia.org", text)

    def test_digest_of_an_external_result_keeps_title_and_url(self):
        line = observation_digest({"tool": "fetch_web", "ok": True, "result": {
            "results": [{"title": "Discount factor",
                         "url": "https://en.wikipedia.org/wiki/Discount_factor"}]}})
        self.assertIn("Discount factor", line)
        self.assertIn("en.wikipedia.org/wiki/Discount_factor", line)

    def test_over_budget_when_the_fixed_parts_alone_exceed_the_ceiling(self):
        budget = ContextBudget({"target_prompt_tokens": 40, "max_prompt_tokens": 60})
        _text, report = fit_observations(budget, self.system, self.objective, observations(3))
        self.assertTrue(report["over_budget"])

    def test_observations_older_than_the_window_start_digested(self):
        budget = ContextBudget({"target_prompt_tokens": 900, "max_prompt_tokens": 4000,
                                "max_observations": 2})
        _text, report = fit_observations(budget, self.system, self.objective, observations(6))
        self.assertGreaterEqual(report["observations_dropped"], 1)


class EvidenceViewFittingTests(unittest.TestCase):
    def view(self):
        return {"selected": [dict(record("s" * 12, "meeting", "selected excerpt " * 60, 0.0),
                                  selection="selected")],
                "candidates": [record("c1" + "0" * 10, "a", "candidate one " * 40, 3.0),
                               record("c2" + "0" * 10, "b", "candidate two " * 40, 2.0),
                               record("c3" + "0" * 10, "c", "candidate three " * 40, 1.0)]}

    def test_no_action_inside_the_target(self):
        budget = ContextBudget({"target_prompt_tokens": 5000, "max_prompt_tokens": 6000})
        view, report = fit_evidence_view(budget, "system", "objective", self.view())
        self.assertEqual(report["actions"], [])
        self.assertEqual(len(view["candidates"]), 3)

    def test_weakest_candidates_are_omitted_first_and_named(self):
        budget = ContextBudget({"target_prompt_tokens": 320, "max_prompt_tokens": 4000})
        view, report = fit_evidence_view(budget, "system", "objective", self.view())
        dropped = report["candidates_dropped"]
        self.assertTrue(dropped)
        self.assertIn("c3" + "0" * 10, dropped)              # lowest score first
        self.assertNotIn("s" * 12, dropped)                  # selected evidence never dropped
        self.assertLessEqual(dropped.index("c3" + "0" * 10), len(dropped) - 1)
        kept = {row["evidence_id"] for row in view["candidates"]}
        self.assertNotIn("c3" + "0" * 10, kept)

    def test_excerpts_shorten_only_after_candidates_are_gone(self):
        budget = ContextBudget({"target_prompt_tokens": 260, "max_prompt_tokens": 4000})
        view, report = fit_evidence_view(budget, "system", "objective", self.view())
        if report["excerpts_truncated"]:
            self.assertEqual(len(view["candidates"]), 0,
                             "excerpt shortening must come after candidate omission")

    def test_over_budget_when_even_selected_evidence_cannot_fit(self):
        budget = ContextBudget({"target_prompt_tokens": 60, "max_prompt_tokens": 90})
        _view, report = fit_evidence_view(budget, "system" * 20, "objective", self.view())
        self.assertTrue(report["over_budget"])

    def test_provenance_fields_survive_excerpt_shortening(self):
        budget = ContextBudget({"target_prompt_tokens": 150, "max_prompt_tokens": 4000})
        view, _report = fit_evidence_view(budget, "system", "objective", self.view())
        for row in view["selected"] + view["candidates"]:
            for field in ("evidence_id", "source_id", "start", "end", "retrieved_at"):
                self.assertIn(field, row)


class PromptContractTests(unittest.TestCase):
    def dispatcher(self):
        orchestrator = AgentOrchestrator(ScriptedModelProvider([]), corpus(),
                                         state_root=tempfile.mkdtemp())
        from prototype.agent_evidence import EvidenceBoard
        from prototype.agent_tools import TaskBudget

        directory = Path(tempfile.mkdtemp())
        registry = orchestrator._registry(None, TaskBudget(), directory,
                                          EvidenceBoard(directory, "a" * 12))
        return registry.dispatcher("archivist", "a" * 12, TaskBudget())

    def test_system_instructions_are_never_compressed_at_any_budget(self):
        dispatcher = self.dispatcher()
        question = "When will Alice send the revised budget?"
        plain = archivist_prompt(question, "LOCAL", dispatcher, observations(6), 3)
        tight = archivist_prompt(question, "LOCAL", dispatcher, observations(6), 3,
                                 context_budget={"target_prompt_tokens": 200,
                                                 "max_prompt_tokens": 900})
        self.assertEqual(tight.system, plain.system)
        self.assertTrue(tight.meta["actions"])

    def test_the_objective_survives_verbatim_whatever_the_budget(self):
        dispatcher = self.dispatcher()
        prompt = archivist_prompt("Which commitment did I make about the grad lab reader?",
                                  "BOTH", dispatcher, observations(8), 3,
                                  context_budget={"target_prompt_tokens": 150,
                                                  "max_prompt_tokens": 900})
        self.assertIn("Which commitment did I make about the grad lab reader?", prompt.user)
        self.assertLessEqual(prompt.meta["estimated_tokens"], 900)

    def test_verifier_prompt_names_omitted_ids_as_not_citable(self):
        view = EvidenceViewFittingTests().view()
        prompt = verifier_prompt("Who owns the import?", view, 1,
                                 context_budget={"target_prompt_tokens": 300,
                                                 "max_prompt_tokens": 4000})
        omitted = prompt.meta["candidates_dropped"]
        self.assertTrue(omitted)
        self.assertIn("do not cite", prompt.user)
        self.assertIn(omitted[0], prompt.user)
        for row in json.loads(prompt.user.split("<evidence>")[1].split("</evidence>")[0]
                              )["candidates"]:
            self.assertNotIn(row["evidence_id"], omitted)


class OrchestratorContextTests(OrchestratorTestCase):
    PLAN = [
        ROUTE,
        search_tool("budget revised", "business"),
        search_tool("encrypted drive zebra", "business"),
        submit_tool([{"source_id": "business", "start": 0.0, "end": 5.0}]),
        {"sufficient": True, "confidence": "HIGH",
         "answer": "Alice promised the revised budget by Friday.",
         "claims": [claim("Alice promised the revised budget by Friday",
                          evidence=None)],
         "citations": []},
    ]

    def plan(self):
        from prototype.agent_corpus import evidence_id
        responses = [dict(row) for row in self.PLAN]
        responses[-1]["citations"] = [evidence_id("business", 0.0, 5.0)]
        responses[-1]["claims"] = [claim("Alice promised the revised budget by Friday",
                                         evidence=[evidence_id("business", 0.0, 5.0)])]
        return responses

    def run_plan(self, context=None, provider=None):
        provider = provider or UsageProvider(self.plan())
        orchestrator = AgentOrchestrator(provider, corpus(), state_root=self.state,
                                         config={"context": context} if context else None,
                                         content_logging=True)
        return orchestrator.run("When will Alice send the revised budget?"), provider

    def test_result_reports_the_budget_and_every_decision(self):
        out, _provider = self.run_plan()
        context = out["result"]["context"]
        self.assertEqual(context["budget"]["max_prompt_tokens"], 12_000)
        stages = [row["stage"] for row in context["decisions"]]
        self.assertIn("archivist_turn", stages)
        self.assertIn("verifier_pass", stages)

    def test_estimate_is_reported_next_to_the_providers_own_count(self):
        # The scripted usage here is synthetic, so this pins the PLUMBING
        # only: every decision contributes its estimate and the provider's
        # own count, and the calibration block summarizes them. Whether the
        # estimate is actually conservative on a real model is measured by
        # the runtime demonstration (suite `ctx`), never claimed here.
        out, _provider = self.run_plan()
        calibration = out["result"]["context"]["calibration"]
        self.assertGreaterEqual(calibration["pairs"], 3)
        self.assertEqual(calibration["estimate_total"],
                         sum(row["estimated_prompt_tokens"]
                             for row in out["result"]["context"]["decisions"]
                             if row["estimated_prompt_tokens"]))
        self.assertGreater(calibration["actual_total"], 0)
        self.assertIn("ratio_est_to_actual", calibration)

    def test_compression_keeps_the_run_working_and_the_evidence_on_the_board(self):
        out, provider = self.run_plan({"target_prompt_tokens": 500, "max_prompt_tokens": 1200})
        result = out["result"]
        self.assertEqual(result["status"], "answered")
        self.assertTrue(result["citations"])
        compressed = [row for row in result["context"]["decisions"] if row["actions"]]
        self.assertTrue(compressed, "a 300-token target must trigger at least one action")
        # the prompt actually sent stayed inside the budget
        for entry in provider.prompts:
            if entry["stage"] == "archivist_turn":
                self.assertLessEqual(
                    estimate_tokens(entry["system"]) + estimate_tokens(entry["user"]), 1200)

    def test_context_events_are_content_free_without_content_logging(self):
        provider = UsageProvider(self.plan())
        orchestrator = AgentOrchestrator(provider, corpus(), state_root=self.state,
                                         config={"context": {"target_prompt_tokens": 500,
                                                             "max_prompt_tokens": 1200}})
        out = orchestrator.run("When will Alice send the zebra budget?")
        events = [event for event in trace_events(out["directory"]) if event["stage"] == "context"]
        self.assertTrue(events)
        blob = json.dumps(events)
        self.assertNotIn("zebra", blob)
        self.assertNotIn("Alice", blob)

    def test_the_archivist_refuses_rather_than_sending_an_oversized_prompt(self):
        provider = UsageProvider(self.plan())
        # a ceiling smaller than the fixed system+objective parts: no Archivist
        # decision can be sent at all, so none may be sent
        orchestrator = AgentOrchestrator(provider, corpus(), state_root=self.state,
                                         config={"context": {"target_prompt_tokens": 30,
                                                             "max_prompt_tokens": 40}},
                                         content_logging=True)
        out = orchestrator.run("When will Alice send the revised budget?")
        self.assertIsNone(provider.stage_calls.get("archivist_turn"),
                          "the model must not be called for a prompt the budget refused")
        self.assertIn("archivist_context_budget_exhausted", out["result"]["issues"])
        self.assertEqual(out["result"]["status"], "abstain")
        self.assertEqual(out["result"]["confidence"], "LOW")
        self.assertIn("archivist", out["result"]["context"]["refused_stages"][0])
        self.assertTrue(any("prompt budget" in line for line in out["result"]["limitations"]))

    def test_the_verifier_refuses_to_judge_a_board_that_cannot_fit(self):
        provider = UsageProvider(self.plan())
        orchestrator = AgentOrchestrator(provider, corpus(), state_root=self.state,
                                         config={"context": {"target_prompt_tokens": 400,
                                                             "max_prompt_tokens": 800}},
                                         content_logging=True)
        out = orchestrator.run("When will Alice send the revised budget?")
        result = out["result"]
        self.assertIn("verifier_context_budget_unsatisfiable", result["issues"])
        self.assertEqual(result["status"], "abstain")
        self.assertEqual(result["confidence"], "LOW")
        self.assertEqual(result["answer"],
                         "I could not ground an answer in the available evidence.")
        self.assertIsNone(provider.stage_calls.get("verifier_pass"),
                          "no verdict may be attempted over a refused evidence view")
        events = trace_events(out["directory"])
        self.assertTrue([event for event in events
                         if event["stage"] == "context" and event["event"] == "refused"])
        self.assertTrue(any("did not fit the model context budget" in line
                            for line in result["limitations"]))
        # evidence survived on disk even though nothing was published from it
        board = json.loads((Path(out["directory"]) / "board.json").read_text(encoding="utf-8"))
        self.assertTrue(board["records"])


if __name__ == "__main__":
    unittest.main()
