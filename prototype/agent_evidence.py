"""Shared EvidenceBoard: versioned, atomic, provenance-gated (PA3 shared state).

The board is the only evidence channel between agents. Recording records are
materialized by the corpus (see agent_corpus); external records are created
only by the tool dispatcher from a successful external fetch — a model can
never type external text into the board. Every accepted record carries
provenance, every add bumps the version, and the state file is published
with atomic_json so readers never see a half-written board.
"""

from datetime import datetime, timezone

from .schemas import SchemaError, validate
from .transfer import atomic_json

MAX_RECORDS = 12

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
        self._publish()  # an empty board is still an auditable piece of state

    def add_recording(self, record):
        """Accept a corpus-materialized recording record."""
        record = dict(record, retrieved_at=now_iso())
        return self._add(record)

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

    def _add(self, record):
        try:
            validate(record, EVIDENCE_SCHEMA, "evidence")
        except SchemaError as error:
            raise BoardError(str(error)) from error
        if record["source_type"] == "recording":
            if not 0 <= record["start"] <= record["end"]:
                raise BoardError("Recording evidence has reversed timestamps.")
            if "host" in record:
                raise BoardError("Recording evidence must not carry a host.")
        if record["source_type"] == "external" and "host" not in record:
            raise BoardError("External evidence must carry a provenance host.")
        if any(existing["evidence_id"] == record["evidence_id"] for existing in self.records):
            return False  # idempotent: the same evidence counts once
        if len(self.records) >= MAX_RECORDS:
            raise BoardError("Evidence board is full.")
        self.records.append(record)
        self.version += 1
        self._publish()
        return True

    def _publish(self):
        atomic_json(
            self.path,
            {
                "schema_version": "1.0",
                "task_id": self.task_id,
                "version": self.version,
                "updated_at": now_iso(),
                "records": self.records,
            },
        )

    def view(self):
        return [dict(record) for record in self.records]

    def ids(self):
        return {record["evidence_id"] for record in self.records}
