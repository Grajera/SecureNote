"""PA3 §4.2/§5: the answer SHAPE of an unresolved conflict.

The residual M-2 gap (2026-11-29,
demo-agents-p3-s5-20261129T212007/M-2-s5-original-fixture): every
deterministic control fired — status partial, MED cap, conflicts=1,
definitive=false, both sides cited, and a limitation saying the answer must
name both sides — and the published ANSWER STRING was still "Monday", i.e.
one side of a Friday/Monday disagreement. A reader who reads only the answer
line is still misled, and the assignment's Reasoning/Semantic failure class is
exactly "wrong output with no exception".

So the publication step now assembles the answer for an unresolved conflict
from the Verifier's own declared `alternatives`. The words stay the model's;
the code only states the disagreement first — or replaces the sentence when
the model named no sides at all, because that sentence IS the one-sided claim
being refused. Resolved conflicts (the M-4 control) and non-conflicting
answers (the M-5 control) are untouched: this is not a blanket
always-abstain rule.

Deterministic tests only: scripted provider, no model, no network.
"""

import unittest

from prototype.agent_corpus import evidence_id
from prototype.agent_grounding import disagreement_frame, evaluate_claims
from prototype.agent_llm import ScriptedModelProvider
from prototype.agent_messages import VERDICT_PAYLOAD
from prototype.agent_orchestrator import AgentOrchestrator
from prototype.agent_corpus import RecordingCorpus
from prototype.agent_roles import VERDICT_SCHEMA
from prototype.schemas import SchemaError, validate

from test_agents import ROUTE, OrchestratorTestCase, submit_tool


class UnresolvedConflictAnswerTests(OrchestratorTestCase):
    FRIDAY = evidence_id("friday", 0.0, 5.0)
    MONDAY = evidence_id("monday", 0.0, 7.0)

    def corpus_two_sides(self):
        """Two synthetic recordings that disagree about one fact — the same
        shape as the shipped M-2/S5 fixture, kept tiny and obviously
        synthetic."""
        return RecordingCorpus({
            "friday": {
                "title": "Conflict fixture: Friday claim", "duration": 5.0,
                "recorded_at": "2026-11-05T09:00:00+00:00",
                "segments": [{"start": 0.0, "end": 5.0,
                              "text": "Alice will send the revised budget by Friday."}],
            },
            "monday": {
                "title": "Conflict fixture: Monday claim", "duration": 7.0,
                "recorded_at": "2026-11-12T09:00:00+00:00",
                "segments": [{"start": 0.0, "end": 7.0,
                              "text": "Update from Alice: the revised budget arrives Monday."}],
            },
        })

    def run_conflict(self, claims, answer="Alice will send it on Monday.", citations=None,
                     confidence="MED"):
        responses = {
            "routing": dict(ROUTE),
            "archivist_turn": submit_tool([{"source_id": "friday", "start": 0.0, "end": 5.0},
                                           {"source_id": "monday", "start": 0.0, "end": 7.0}]),
            "verifier_pass": {"sufficient": True, "confidence": confidence, "answer": answer,
                              "claims": claims,
                              "citations": citations if citations is not None
                              else [self.FRIDAY, self.MONDAY]},
        }
        orchestrator = AgentOrchestrator(ScriptedModelProvider(responses), self.corpus_two_sides(),
                                         state_root=self.state, content_logging=True)
        return orchestrator.run("When will Alice send the revised budget?")

    def conflicting(self, sides=None, resolution="none"):
        entry = {"claim": "when Alice sends the revised budget", "status": "conflicting",
                 "evidence_ids": [self.FRIDAY], "contradicting_evidence_ids": [self.MONDAY],
                 "resolution": resolution}
        if sides is not None:
            entry["alternatives"] = sides
        return [entry]

    def test_declared_sides_are_published_as_a_stated_disagreement(self):
        sides = [{"statement": "Alice promised Friday", "evidence_ids": [self.FRIDAY]},
                 {"statement": "a later update says Monday", "evidence_ids": [self.MONDAY]}]
        result = self.run_conflict(self.conflicting(sides))["result"]
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["confidence"], "MED")
        self.assertIn("Alice promised Friday", result["answer"])
        self.assertIn("a later update says Monday", result["answer"])
        self.assertIn("disagree", result["answer"].casefold())
        self.assertIn("unresolved_conflict_answer_restructured", result["issues"])
        # the model keeps its sentence, but only after the disagreement is said
        self.assertLess(result["answer"].casefold().index("disagree"),
                        result["answer"].casefold().index("alice will send it"))

    def test_undeclared_sides_replace_the_one_sided_sentence(self):
        result = self.run_conflict(self.conflicting())["result"]
        self.assertIn("The records disagree about", result["answer"])
        self.assertNotIn("Alice will send it on Monday", result["answer"])
        self.assertIn("claim_0_conflict_sides_undeclared", result["issues"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["confidence"], "MED")

    def test_a_resolved_conflict_is_still_published_definitively(self):
        # The M-4 control: an admissible supersession must not be flattened
        # into a disagreement. The corpus carries recorded_at dates and the
        # later record uses a supersession cue ("Update from"), so the
        # declared grounds are admissible and the answer stays the model's.
        claims = [{"claim": "when Alice sends the revised budget", "status": "conflicting",
                   "evidence_ids": [self.FRIDAY], "contradicting_evidence_ids": [self.MONDAY],
                   "resolution": "explicit_supersession", "resolution_evidence_ids": [self.MONDAY],
                   "alternatives": [{"statement": "Friday", "evidence_ids": [self.FRIDAY]},
                                    {"statement": "Monday", "evidence_ids": [self.MONDAY]}]}]
        result = self.run_conflict(claims, answer="Monday, replacing the earlier Friday.")["result"]
        self.assertEqual(result["grounding"]["resolved_conflicts"], 1)
        self.assertNotIn("unresolved_conflict_answer_restructured", result["issues"])
        self.assertEqual(result["answer"], "Monday, replacing the earlier Friday.")

    def test_consistent_evidence_is_never_restructured(self):
        claims = [{"claim": "the budget is due Friday", "status": "supported",
                   "evidence_ids": [self.FRIDAY]}]
        result = self.run_conflict(claims, answer="Friday.", citations=[self.FRIDAY])["result"]
        self.assertEqual(result["answer"], "Friday.")
        self.assertEqual(result["grounding"]["conflicts"], 0)
        self.assertNotIn("unresolved_conflict_answer_restructured", result["issues"])

    def test_sides_citing_unreviewed_evidence_keep_their_words_not_their_ids(self):
        phantom = "f" * 12
        sides = [{"statement": "Alice promised Friday", "evidence_ids": [self.FRIDAY]},
                 {"statement": "a rumor says Thursday", "evidence_ids": [phantom]}]
        result = self.run_conflict(self.conflicting(sides))["result"]
        self.assertIn("a rumor says Thursday", result["answer"])
        audit = [entry for entry in result["grounding"]["claim_audit"] if entry.get("alternatives")]
        self.assertTrue(audit)
        for side in audit[0]["alternatives"]:
            self.assertNotIn(phantom, side["evidence_ids"])

    def test_sides_that_are_not_cited_cap_confidence_and_are_reported(self):
        sides = [{"statement": "Alice promised Friday", "evidence_ids": [self.FRIDAY]},
                 {"statement": "a later update says Monday", "evidence_ids": [self.MONDAY]}]
        result = self.run_conflict(self.conflicting(sides), citations=[self.FRIDAY])["result"]
        self.assertIn("unresolved_conflict_sides_uncited", result["issues"])
        self.assertEqual(result["confidence"], "MED")
        self.assertTrue(any("both sides" in line for line in result["limitations"]))

    def test_restructured_answer_stays_inside_the_handoff_payload_cap(self):
        sides = [{"statement": "side %d %s" % (index, "long" * 30),
                  "evidence_ids": [self.FRIDAY if index % 2 else self.MONDAY]}
                 for index in range(3)]
        # the model answer is near the 1200-char payload cap on its own, so
        # frame + answer together would overflow it: the frame wins
        long_answer = "the reviewed records disagree and " + ("detail " * 150)
        self.assertLessEqual(len(long_answer), 1200)
        result = self.run_conflict(self.conflicting(sides), answer=long_answer)["result"]
        self.assertLessEqual(len(result["answer"]), 1200)
        self.assertIn("disagree", result["answer"].casefold())

    def test_an_empty_alternatives_list_never_voids_the_verdict(self):
        """Regression (2026-11-30, demo-pa3-s5-*/M-5b + demo-pa3-s3-*/M-1d).

        The first version of this contract required `alternatives` to hold
        2..3 items whenever it was present. A model that prudently wrote
        `"alternatives": []` on a claim that is NOT conflicting therefore had
        its whole Verdict rejected - twice - and the run abstained with
        sufficient evidence on the board. A schema rejection costs everything,
        so an optional decorating field must not be able to cause one. The
        "both sides" requirement belongs in the publication policy, where
        breaking it reframes the answer instead of destroying the verdict."""
        claims = [{"claim": "the budget is due Friday", "status": "supported",
                   "evidence_ids": [self.FRIDAY], "alternatives": []}]
        payload = {"sufficient": True, "confidence": "HIGH", "answer": "Friday.",
                   "claims": claims, "citations": [self.FRIDAY]}
        validate(payload, VERDICT_PAYLOAD)          # must not raise
        validate(payload, VERDICT_SCHEMA)
        result = self.run_conflict(claims, answer="Friday.", citations=[self.FRIDAY])["result"]
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["answer"], "Friday.")
        self.assertNotIn("verifier_contract_unmet:schema", result["issues"])

    def test_one_named_side_is_refused_by_the_policy_not_the_schema(self):
        claims = self.conflicting([{"statement": "only one side", "evidence_ids": [self.FRIDAY]}])
        payload = {"sufficient": True, "confidence": "MED", "answer": "x", "claims": claims,
                   "citations": [self.FRIDAY, self.MONDAY]}
        validate(payload, VERDICT_PAYLOAD)          # shape is fine...
        validate(payload, VERDICT_SCHEMA)
        result = self.run_conflict(claims)["result"]  # ...and the policy refuses to publish it
        self.assertIn("claim_0_conflict_sides_undeclared", result["issues"])
        self.assertIn("The records disagree about", result["answer"])
        self.assertNotIn("only one side", result["answer"])

    def test_grounding_policy_returns_the_claims_it_refused_to_settle(self):
        reviewed = [{"evidence_id": self.FRIDAY, "excerpt": "by Friday"},
                    {"evidence_id": self.MONDAY, "excerpt": "arrives Monday"}]
        claims = self.conflicting([{"statement": "Friday", "evidence_ids": [self.FRIDAY]},
                                   {"statement": "Monday", "evidence_ids": [self.MONDAY]}])
        report = evaluate_claims(claims, reviewed)
        self.assertEqual(len(report["unresolved"]), 1)
        self.assertEqual([side["statement"] for side in report["unresolved"][0]["alternatives"]],
                         ["Friday", "Monday"])
        self.assertFalse(report["definitive"])
        frame = disagreement_frame(report["unresolved"])
        self.assertIn("Friday", frame)
        self.assertIn("Monday", frame)
        self.assertEqual(len(disagreement_frame([])), 0)


if __name__ == "__main__":
    unittest.main()
