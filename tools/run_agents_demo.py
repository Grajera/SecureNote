"""Two-agent coordination demo with a feedback round, over synthetic fixtures.

Uses the scripted provider (deterministic; NOT evidence of real model
reasoning) against the tracked synthetic transcripts in
examples/assignment-v05 so no private recordings are touched. Later phases
rerun this same loop with a real provider; the scripted scenario exists to
prove the mechanics and produce a reference trace.

Writes a fresh folder with trace.jsonl, board.json and result.json.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from prototype.agent_corpus import RecordingCorpus, evidence_id
from prototype.agent_llm import ScriptedModelProvider
from prototype.agent_orchestrator import AgentOrchestrator


def load_fixture_corpus():
    """Merge the three tracked PA2 example transcripts into one corpus."""
    corpus = None
    for directory in sorted((ROOT / "examples" / "assignment-v05" / "laptop" / "results").iterdir()):
        if not (directory / "transcript.json").is_file():
            continue
        source = RecordingCorpus.from_run(directory)
        corpus = source if corpus is None else corpus.merge(source)
    return corpus


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("demo-agents-" + str(time.time_ns())))
    args = parser.parse_args()

    corpus = load_fixture_corpus()
    sources = [row["source_id"] for row in corpus.list_sources()]

    # Pre-scan so the scripted responses can reference real fixture spans
    # (the scripted provider stands in for the model that will make these
    # same choices in the real-inference milestone).
    budget_hits = corpus.search("budget revised send", limit=1)
    lecture_hits = corpus.search("discount factor future rewards", limit=1)
    if not budget_hits or not lecture_hits:
        raise SystemExit("fixture transcripts are missing expected content")
    first, second = budget_hits[0], lecture_hits[0]

    question = ("What did the team decide about the revised budget, and what "
                "did the lecture say controls how much future rewards matter?")

    provider = ScriptedModelProvider([
        {"route": "LOCAL", "reason": "two recorded sources should cover both facts"},
        {"action": "tool", "thought": "find the budget sentence",
         "tool": "search_recordings",
         "arguments": {"query": "budget revised send", "source_id": first["source_id"], "limit": 3}},
        {"action": "submit", "evidence": [
            {"source_id": first["source_id"], "start": first["start"], "end": first["end"]}]},
        {"sufficient": False, "confidence": "LOW", "answer": "",
         "issues": ["no evidence for the lecture term"],
         "request": {"queries": ["discount factor future rewards"],
                     "reasons": ["the reward-control term is not covered by the budget evidence"]}},
        {"action": "tool", "thought": "second round: search all recordings for the lecture term",
         "tool": "search_recordings",
         "arguments": {"query": "discount factor future rewards", "limit": 3}},
        {"action": "submit", "evidence": [
            {"source_id": second["source_id"], "start": second["start"], "end": second["end"]}]},
        {"sufficient": True, "confidence": "HIGH",
         "answer": ("The team expects the revised budget from Alice by Friday, and the "
                    "lecture states that the discount factor controls how much future "
                    "rewards matter."),
         "citations": [evidence_id(first["source_id"], first["start"], first["end"]),
                       evidence_id(second["source_id"], second["start"], second["end"])]},
    ])

    orchestrator = AgentOrchestrator(
        provider, corpus, state_root=args.output / "agent-runs", content_logging=True
    )
    out = orchestrator.run(question)
    run_directory = Path(out["directory"])
    for name in ("trace.jsonl", "board.json", "result.json"):
        (args.output / name).write_bytes((run_directory / name).read_bytes())
    (args.output / "scenario.json").write_text(
        json.dumps({"question": question, "sources": sources,
                    "note": "scripted provider; mechanics proof, not model reasoning"}, indent=2),
        encoding="utf-8",
    )

    result = out["result"]
    print("question:", question)
    print("status:", result["status"], "| confidence:", result["confidence"],
          "| rounds_used:", result["rounds_used"],
          "| tool_calls:", result["budget_used"]["tool_calls"])
    print("answer:", result["answer"])
    print("evidence:")
    for record in json.loads((args.output / "board.json").read_text(encoding="utf-8"))["records"]:
        print("  [%s] %s: %s" % (record["evidence_id"], record["source_id"], record["excerpt"]))
    print("provider:", result["model"], "| artifacts:", args.output)
    if result["status"] != "answered" or result["rounds_used"] != 2:
        raise SystemExit("demo did not exercise the feedback round")


if __name__ == "__main__":
    main()
