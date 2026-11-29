"""Shared EvidenceBoard: versioned, atomic, provenance-gated (PA3 shared state).

The board is the only evidence channel between agents. Recording records are
materialized by the corpus (see agent_corpus); external records are created
only by the tool dispatcher from a successful external fetch — a model can
never type external text into the board. Every accepted record carries
provenance, every add bumps the version, and the state file is published
with atomic_json so readers never see a half-written board.

Two tiers, deliberately separate (PA3 P3, S3 coordination fix):

  records     SELECTED evidence — explicitly referenced by an Archivist
              evidence_submit, or published by the dispatcher for an
              external fetch (the model cannot author or re-word external
              text, so there is no selection step to lose)
  candidates  retrieved-and-validated evidence from authorized retrieval
              tools that the Archivist never selected. It is kept so that a
              productive investigation is not destroyed by running out of
              decision budget, and it can be reviewed by the Verifier —
              always labeled, never silently merged into `records`.

Selection, review and citation stay distinguishable: nothing moves from
candidates into records without an explicit submit, and the orchestrator
reports the four tiers (candidate / selected / reviewed / cited) per task.
"""

from datetime import datetime, timezone

from .schemas import SchemaError, validate
from .transfer import atomic_json

MAX_RECORDS = 12
MAX_CANDIDATES = 24
# The Verifier view is bounded separately: candidate passages cost prompt
# tokens (measured in PA3 P2/P3), so only the best-scoring ones are shown.
MAX_VERIFIER_CANDIDATES = 12

RETRIEVAL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "tool": {"type": "string", "minLength": 1, "maxLength": 60},
        # Only a real numeric score is recorded; this validator supports a
        # single type per field, so a missing score is simply absent.
        "score": {"type": "number", "minimum": 0, "maximum": 1000},
        "round": {"type": "integer", "minimum": 1, "maximum": 5},
    },
}

EVIDENCE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["evidence_id", "source_type", "source_id", "excerpt", "start", "end", "retrieved_at"],
    "properties": {
        "evidence_id": {"type": "string", "pattern": r"[a-f0-9]{12}"},
        "source_type": {"type": "string", "enum": ["recording", "external"]},
        "source_id": {"type": "string", "pattern": r"[a-zA-Z0-9_:./-]{1,120}"},
        "excerpt": {"type": "string", "minLength": 1, "maxLength": 1200},
        "start": {"type": "number", "minimum": 0, "maximum": 7201},
        "end": {"type": "number", "minimum": 0, "maximum": 7201},
        "retrieved_at": {"type": "string", "minLength": 20, "maxLength": 40},
        # Provenance for external records; recordings get corpus timestamps.
        "host": {"type": "string", "pattern": r"[a-z0-9.-]{1,105}"},
        # External provenance stays attached to the evidence: which page,
        # which URL, retrieved when. Only the dispatcher's external path can
        # set these; a model cannot author an external record at all.
        "url": {"type": "string", "pattern": r"https://[a-zA-Z0-9._~:/?#@!$&'*+,;=%-]{1,297}"},
        "title": {"type": "string", "minLength": 1, "maxLength": 200},
        # The source recording's own time when the corpus knows it (capture
        # stamp or result-directory timestamp). Supersession ordering is
        # checked against this instead of trusting "later means truer".
        "recorded_at": {"type": "string", "minLength": 10, "maxLength": 40},
        # Candidate-only: how the passage was retrieved, for auditability.
        "retrieval": RETRIEVAL_SCHEMA,
    },
}


class BoardError(ValueError):
    pass


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class EvidenceBoard:
    def __init__(self, task_directory, task_id):
        self.path = task_directory / "board.json"
        self.task_id = task_id
        self.version = 0
        self.records = []
        self.candidates = []
        self.dropped_candidates = 0
        self._publish()  # an empty board is still an auditable piece of state

    def add_recording(self, record):
        """Accept a corpus-materialized recording record (SELECTED tier)."""
        record = dict(record, retrieved_at=now_iso())
        return self._add(record)

    def add_candidate(self, record, tool=None, score=None, round_number=None):
        """Accept a validated passage returned by an authorized retrieval
        tool that the Archivist did not explicitly select. Never promotes
        itself into `records`; deduped against both tiers."""
        record = dict(record, retrieved_at=now_iso())
        provenance = {}
        if tool:
            provenance["tool"] = str(tool)[:60]
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            provenance["score"] = float(score)
        if round_number:
            provenance["round"] = int(round_number)
        if provenance:
            record = dict(record, retrieval=provenance)
        return self._add(record, candidates=True)

    def add_external(self, record, host):
        """Accept a dispatcher-produced external record (model text never
        enters the board directly)."""
        record = dict(
            record,
            source_type="external",
            host=host,
            start=0.0,
            end=0.0,
            retrieved_at=now_iso(),
        )
        return self._add(record)

    def _add(self, record, candidates=False):
        try:
            validate(record, EVIDENCE_SCHEMA, "evidence")
        except SchemaError as error:
            raise BoardError(str(error)) from error
        if record["source_type"] == "recording":
            if not 0 <= record["start"] <= record["end"]:
                raise BoardError("Recording evidence has reversed timestamps.")
            if "host" in record:
                raise BoardError("Recording evidence must not carry a host.")
            if "url" in record or "title" in record:
                raise BoardError("Recording evidence must not carry external provenance.")
        if record["source_type"] == "external":
            if "host" not in record:
                raise BoardError("External evidence must carry a provenance host.")
            if record.get("retrieval"):
                raise BoardError("External evidence is published, not a candidate.")
        if candidates and record["source_type"] != "recording":
            # The candidate tier is for passages an authorized retrieval tool
            # returned from the corpus. External evidence arrives with its own
            # provenance and is published directly: staging it as a candidate
            # would let a lookup bypass the Archivist's selection entirely.
            raise BoardError("Only recording passages can be candidates; external "
                             "evidence is published, not staged.")
        if candidates and any(existing["evidence_id"] == record["evidence_id"]
                              for existing in self.records):
            return False  # already SELECTED: a candidate copy would be noise
        tier = self.candidates if candidates else self.records
        if any(existing["evidence_id"] == record["evidence_id"] for existing in tier):
            return False  # idempotent: the same evidence counts once
        if not candidates and len(self.records) >= MAX_RECORDS:
            raise BoardError("Evidence board is full.")
        if candidates and len(self.candidates) >= MAX_CANDIDATES:
            # Candidates are an overflow-tolerant tier: a rejected extra
            # never fails the retrieval call that produced it.
            self.dropped_candidates += 1
            return False
        tier.append(record)
        self.version += 1
        self._publish()
        return True

    def _publish(self):
        atomic_json(
            self.path,
            {
                "schema_version": "1.1",
                "task_id": self.task_id,
                "version": self.version,
                "updated_at": now_iso(),
                "records": self.records,
                "candidates": self.candidates,
                "dropped_candidates": self.dropped_candidates,
            },
        )

    def view(self):
        return [dict(record) for record in self.records]

    def candidates_view(self):
        return [dict(record) for record in self.candidates]

    def ranked_candidates(self, limit=MAX_VERIFIER_CANDIDATES):
        """Best-scoring candidates first; score-less candidates keep their
        retrieval order. Bounded so the Verifier prompt stays inside the
        measured operational context budget."""
        ordered = sorted(
            enumerate(self.candidates),
            key=lambda pair: (-(pair[1].get("retrieval") or {}).get("score", 0.0),
                              pair[0]),
        )
        return [dict(record) for _, record in ordered[:max(0, int(limit))]]

    def verifier_view(self):
        """Exactly what the Verifier is allowed to see: selected records plus
        labeled candidates. The label is part of the data, so the Verifier
        can tell what the Archivist vouched for from what it merely found."""
        selected = [dict(record, selection="selected") for record in self.records]
        candidates = [dict(record, selection="candidate")
                      for record in self.ranked_candidates()]
        return {"selected": selected, "candidates": candidates}

    def ids(self):
        return {record["evidence_id"] for record in self.records}

    def candidate_ids(self):
        return {record["evidence_id"] for record in self.candidates}

    def all_ids(self):
        return self.ids() | self.candidate_ids()
