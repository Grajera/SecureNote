"""The corpus of completed recordings: authority for text and timestamps.

The Archivist may only reference evidence as (source_id, start, end) triples;
materialize_evidence looks the passage up in the source record and supplies
the text itself. A model therefore cannot invent an excerpt, reword one, or
shift a timestamp — provenance is structural, not checked after the fact.

Retrieval itself moved to `prototype/retrieval.py` (PA3 P3) so it can span
recordings with one comparable ranking, date scope and stable evidence ids;
this class owns source validation and the materialization authority, and
delegates ranking. `rank` selects which ranker the corpus uses:
"per_source_tfidf" is the pre-P3 behavior, "tfidf" (corpus-wide IDF, the
default now) and "bm25" are the measured candidates.
"""

import json
import re
from pathlib import Path

from .analysis import sentence_passages, validate_segments
from .agent_messages import SOURCE_ID
from .retrieval import (MAX_RECORDINGS as MAX_SOURCES, CorpusError, RANKS, evidence_id,
                        recorded_at_from_name, retriever)

RECORDED_AT_PATTERN = r"\d{4}-\d{2}-\d{2}([T ].{0,15})?$"


class RecordingCorpus:
    """In-memory corpus built from completed SecureNote run directories."""

    def __init__(self, sources, rank="tfidf"):
        # sources: {source_id: {"title", "segments", "duration", "recorded_at"?}}
        if rank not in RANKS:
            raise CorpusError("Unknown retrieval rank %r." % (rank,))
        if not isinstance(sources, dict) or not 1 <= len(sources) <= MAX_SOURCES:
            raise CorpusError("Corpus must hold between 1 and %d sources." % MAX_SOURCES)
        self.rank = rank
        self.sources = {}
        for source_id, record in sources.items():
            if not re.fullmatch(SOURCE_ID, str(source_id)):
                raise CorpusError("Invalid corpus source id.")
            duration = record.get("duration")
            if type(duration) not in (int, float) or not 0 < duration <= 7201:
                raise CorpusError("Corpus source has an invalid duration.")
            recorded_at = record.get("recorded_at")
            if recorded_at is not None:
                if not isinstance(recorded_at, str) or not re.fullmatch(
                        RECORDED_AT_PATTERN, recorded_at):
                    raise CorpusError("Corpus source has an invalid recorded_at.")
            segments = validate_segments(record.get("segments"), duration)
            self.sources[source_id] = {
                "title": str(record.get("title", ""))[:200],
                "duration": float(duration),
                "passages": sentence_passages(segments),
                "recorded_at": recorded_at,
            }
        self.index = retriever(self.sources, rank=rank)

    @classmethod
    def from_run(cls, run_directory, source_id=None, rank="tfidf"):
        """Load one completed run (transcript.json + summary.json) as a source.

        The capture time comes from the run-directory name (create_run names
        it from UTC wall time), which is what lets a fixture recording take
        part in date scoping and supersession ordering."""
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
                    "recorded_at": recorded_at_from_name(directory.name),
                }
            },
            rank=rank,
        )

    @classmethod
    def from_store(cls, store, since=None, until=None, limit=40, rank="tfidf",
                   include_statuses=("completed",)):
        """Build a corpus from the workspace's own ReviewStore (PA3 P3).

        Reuse over reinvention: the store's `catalog(trashed=False)` already
        applies the application's exclusion rules, so a trashed recording
        cannot reach the searchable corpus through this path, and a
        still-processing or failed job has no usable transcript. Date scope
        uses the store's own `captured_at`. Nothing is written back to the
        store, and no second recording catalog is created.

        Returns (corpus_or_None, stats) — the stats name every skipped
        recording so an empty result is explainable rather than mysterious.
        """
        sources, skipped = {}, []
        for row in store.catalog(trashed=False):
            if len(sources) >= limit:
                skipped.append({"id": row.get("id"), "reason": "limit"})
                continue
            status = row.get("status")
            if status not in include_statuses:
                skipped.append({"id": row.get("id"), "reason": "status:" + str(status)})
                continue
            identifier = row["id"]
            detail = store.detail(identifier)
            segments = detail.get("segments") or []
            duration = detail.get("duration") or 0
            if not segments or not duration:
                skipped.append({"id": identifier, "reason": "no_transcript"})
                continue
            captured = detail.get("created_at") or row.get("created_at")
            sources[identifier] = {
                "title": detail.get("title") or row.get("title") or identifier,
                "duration": duration,
                "segments": segments,
                "recorded_at": captured if isinstance(captured, str) and captured else None,
            }
        if since or until:
            lower, upper = (since or "")[:10], (until or "")[:10]
            for identifier in list(sources):
                stamp = (sources[identifier].get("recorded_at") or "")[:10]
                if not stamp:
                    skipped.append({"id": identifier, "reason": "undated"})
                    del sources[identifier]
                    continue
                if lower and stamp < lower:
                    del sources[identifier]
                elif upper and stamp > upper:
                    del sources[identifier]
        stats = {"loaded": len(sources), "skipped": skipped, "rank": rank,
                 "since": since, "until": until}
        if not sources:
            return None, stats
        return cls(sources, rank=rank), stats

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
                    "recorded_at": record.get("recorded_at"),
                    "segments": [
                        {"start": p["start"], "end": p["end"], "text": p["text"]}
                        for p in record["passages"]
                    ],
                }
        return RecordingCorpus(sources, rank=self.rank)

    def retrieval_stats(self):
        """What the active ranker is, for the retrieval-quality report and for
        prompt-size accounting (tool output goes into the Archivist prompt)."""
        stats = dict(self.index.stats())
        stats["rank"] = self.rank
        return stats

    def list_sources(self):
        rows = []
        for source_id in sorted(self.sources):
            record = self.sources[source_id]
            row = {
                "source_id": source_id,
                "title": record["title"],
                "duration_seconds": record["duration"],
            }
            if record.get("recorded_at"):
                row["recorded_at"] = record["recorded_at"]
            rows.append(row)
        return rows

    def search(self, query, source_id=None, limit=5, since=None, until=None, context=False):
        """Ranked passage hits across the corpus (or one recording when
        source_id is given), with provenance, scores and stable ids.
        since/until are YYYY-MM-DD filters on each recording's capture date."""
        return self.index.search(query, source_id=source_id, since=since, until=until,
                                 limit=limit, context=context)

    def window(self, source_id, start, end, context=False):
        """Passages overlapping [start, end] from one source (bounded window),
        optionally with one passage of surrounding context on each side."""
        return self.index.window(source_id, start, end, context=context)

    def materialize_evidence(self, ref):
        """Turn a (source_id, start, end) reference into a provenance-checked
        evidence record, or raise CorpusError if no passage matches it."""
        source_id = ref["source_id"]
        if source_id not in self.sources:
            raise CorpusError("Evidence references an unknown source.")
        for passage in self.sources[source_id]["passages"]:
            if passage["start"] == ref["start"] and passage["end"] == ref["end"]:
                record = {
                    "evidence_id": evidence_id(source_id, passage["start"], passage["end"]),
                    "source_type": "recording",
                    "source_id": source_id,
                    "excerpt": passage["text"][:1200],
                    "start": passage["start"],
                    "end": passage["end"],
                }
                if self.sources[source_id].get("recorded_at"):
                    record["recorded_at"] = self.sources[source_id]["recorded_at"]
                return record
        raise CorpusError("Evidence timestamps do not match any passage in that source.")
