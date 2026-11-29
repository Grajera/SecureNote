"""The corpus of completed recordings: authority for text and timestamps.

The Archivist may only reference evidence as (source_id, start, end) triples;
materialize_evidence looks the passage up in the source record and supplies
the text itself. A model therefore cannot invent an excerpt, reword one, or
shift a timestamp — provenance is structural, not checked after the fact.
"""

import hashlib
import json
import re
from pathlib import Path

from .analysis import search_passages, sentence_passages, validate_segments
from .agent_messages import SOURCE_ID

MAX_SOURCES = 200


class CorpusError(ValueError):
    pass


def evidence_id(source_id, start, end):
    seed = "%s:%r:%r" % (source_id, start, end)
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]


class RecordingCorpus:
    """In-memory corpus built from completed SecureNote run directories."""

    def __init__(self, sources):
        # sources: {source_id: {"title": str, "segments": [...], "duration": float}}
        if not isinstance(sources, dict) or not 1 <= len(sources) <= MAX_SOURCES:
            raise CorpusError("Corpus must hold between 1 and %d sources." % MAX_SOURCES)
        self.sources = {}
        for source_id, record in sources.items():
            if not re.fullmatch(SOURCE_ID, str(source_id)):
                raise CorpusError("Invalid corpus source id.")
            duration = record.get("duration")
            if type(duration) not in (int, float) or not 0 < duration <= 7201:
                raise CorpusError("Corpus source has an invalid duration.")
            segments = validate_segments(record.get("segments"), duration)
            self.sources[source_id] = {
                "title": str(record.get("title", ""))[:200],
                "duration": float(duration),
                "passages": sentence_passages(segments),
            }

    @classmethod
    def from_run(cls, run_directory, source_id=None):
        """Load one completed run (transcript.json + summary.json) as a source."""
        directory = Path(run_directory)
        transcript = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
        summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
        identifier = source_id or re.sub(
            r"[^a-zA-Z0-9_-]", "", directory.name
        )[:80]
        return cls(
            {
                identifier: {
                    "title": identifier,
                    "duration": summary["decoded_audio"]["duration_seconds"],
                    "segments": transcript["segments"],
                }
            }
        )

    def merge(self, other):
        """Combine two corpora into one (fixture transcripts stack up this way).

        Passages survive the round trip because sentence_passages over
        single-sentence segments reproduces the same spans and text."""
        sources = {}
        for corpus in (self, other):
            for source_id, record in corpus.sources.items():
                sources[source_id] = {
                    "title": record["title"],
                    "duration": record["duration"],
                    "segments": [
                        {"start": p["start"], "end": p["end"], "text": p["text"]}
                        for p in record["passages"]
                    ],
                }
        return RecordingCorpus(sources)

    def list_sources(self):
        return sorted(
            (
                {
                    "source_id": source_id,
                    "title": record["title"],
                    "duration_seconds": record["duration"],
                }
                for source_id, record in self.sources.items()
            ),
            key=lambda row: row["source_id"],
        )

    def search(self, query, source_id=None, limit=5):
        """TF-IDF sentence-passage search; hits are tagged with their source."""
        if source_id is not None:
            if source_id not in self.sources:
                raise CorpusError("Unknown corpus source id.")
            scopes = [source_id]
        else:
            scopes = sorted(self.sources)
        hits = []
        for scoped_id in scopes:
            for hit in search_passages(self.sources[scoped_id]["passages"], query, limit):
                hits.append({**hit, "source_id": scoped_id})
        hits.sort(key=lambda hit: (-hit["score"], hit["source_id"], hit["id"]))
        return hits[: max(1, min(limit, 20))]

    def window(self, source_id, start, end):
        """Passages overlapping [start, end] from one source (bounded window)."""
        if source_id not in self.sources:
            raise CorpusError("Unknown corpus source id.")
        if not 0 <= start <= end <= 7201 or end - start > 900:
            raise CorpusError("Evidence window must span at most 15 minutes.")
        return [
            {"id": p["id"], "start": p["start"], "end": p["end"], "text": p["text"]}
            for p in self.sources[source_id]["passages"]
            if p["end"] > start and p["start"] < end
        ][:50]

    def materialize_evidence(self, ref):
        """Turn a (source_id, start, end) reference into a provenance-checked
        evidence record, or raise CorpusError if no passage matches it."""
        source_id = ref["source_id"]
        if source_id not in self.sources:
            raise CorpusError("Evidence references an unknown source.")
        for passage in self.sources[source_id]["passages"]:
            if passage["start"] == ref["start"] and passage["end"] == ref["end"]:
                return {
                    "evidence_id": evidence_id(source_id, passage["start"], passage["end"]),
                    "source_type": "recording",
                    "source_id": source_id,
                    "excerpt": passage["text"][:1200],
                    "start": passage["start"],
                    "end": passage["end"],
                }
        raise CorpusError("Evidence timestamps do not match any passage in that source.")
