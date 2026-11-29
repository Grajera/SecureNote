"""Explicit agent handoff messages, validated at both ends (PA3 handoff schemas).

Enforcement rules that live in code, not in prompts:

- Only the orchestrator builds envelopes. Agents return bare payload dicts;
  the orchestrator stamps sender, recipient, msg_id, task_id and round, so a
  message cannot spoof its identity. validate_message(expected_sender=...)
  re-checks any envelope that reaches the gate anyway.
- Every intent has a strict payload schema with additionalProperties False:
  a message can never carry tool permissions, system policy, or instructions
  that change agent behaviour. Unknown keys are rejected outright.
- Payloads carry evidence REFERENCES (source_id + timestamps), never full
  transcripts: what the handoff explicitly excludes stays excluded.
"""

from datetime import datetime, timezone
from uuid import uuid4

from .schemas import SchemaError, validate

SCHEMA_VERSION = "1.0"
ROLES = ("orchestrator", "archivist", "verifier", "user")
AGENTS = ("archivist", "verifier")
CONFIDENCE = ("HIGH", "MED", "LOW")
ROUTES = ("LOCAL", "EXTERNAL", "BOTH")

HEX12 = r"[a-f0-9]{12}"
SOURCE_ID = r"[a-zA-Z0-9_-]{1,80}"
MAX_ROUNDS = 5

# A model-proposed pointer into the corpus; the RecordingCorpus is the
# authority that turns it into text (see prototype/agent_corpus.py).
EVIDENCE_REF = {
    "type": "object",
    "additionalProperties": False,
    "required": ["source_id", "start", "end"],
    "properties": {
        "source_id": {"type": "string", "pattern": SOURCE_ID},
        "start": {"type": "number", "minimum": 0, "maximum": 7201},
        "end": {"type": "number", "minimum": 0, "maximum": 7201},
    },
}

TASK_PAYLOAD = {
    "type": "object",
    "additionalProperties": False,
    "required": ["question", "route"],
    "properties": {
        "question": {"type": "string", "minLength": 1, "maxLength": 512},
        "route": {"type": "string", "enum": list(ROUTES)},
        # Refined focus from the Verifier's retrieval request (feedback round).
        "focus": {"type": "string", "minLength": 1, "maxLength": 200},
        "round": {"type": "integer", "minimum": 1, "maximum": MAX_ROUNDS},
    },
}

EVIDENCE_SUBMIT_PAYLOAD = {
    "type": "object",
    "additionalProperties": False,
    "required": ["evidence"],
    "properties": {
        "evidence": {"type": "array", "maxItems": 12, "items": EVIDENCE_REF},
        "gaps": {
            "type": "array",
            "maxItems": 6,
            "items": {"type": "string", "minLength": 1, "maxLength": 200},
        },
    },
}

VERDICT_PAYLOAD = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sufficient", "confidence", "answer"],
    "properties": {
        "sufficient": {"type": "boolean"},
        "confidence": {"type": "string", "enum": list(CONFIDENCE)},
        # An empty answer is the explicit abstention contract.
        "answer": {"type": "string", "minLength": 0, "maxLength": 1200},
        "citations": {
            "type": "array",
            "maxItems": 12,
            "items": {"type": "string", "pattern": HEX12},
        },
        "issues": {
            "type": "array",
            "maxItems": 6,
            "items": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        # When sufficient is false the Verifier may request re-investigation;
        # it still cannot call tools itself (enforced by the registry ACL).
        "request": {
            "type": "object",
            "additionalProperties": False,
            "required": ["queries"],
            "properties": {
                "queries": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 3,
                    "items": {"type": "string", "minLength": 1, "maxLength": 200},
                },
                "reasons": {
                    "type": "array",
                    "maxItems": 4,
                    "items": {"type": "string", "minLength": 1, "maxLength": 200},
                },
                "need_external": {"type": "boolean"},
            },
        },
    },
}

RETRIEVAL_REQUEST_PAYLOAD = {
    "type": "object",
    "additionalProperties": False,
    "required": ["queries"],
    "properties": {
        "queries": {
            "type": "array",
            "minItems": 1,
            "maxItems": 3,
            "items": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        "reasons": {
            "type": "array",
            "maxItems": 4,
            "items": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        "need_external": {"type": "boolean"},
    },
}

ERROR_PAYLOAD = {
    "type": "object",
    "additionalProperties": False,
    "required": ["stage", "code"],
    "properties": {
        "stage": {"type": "string", "minLength": 1, "maxLength": 60},
        "code": {"type": "string", "minLength": 1, "maxLength": 60},
    },
}

INTENT_SCHEMAS = {
    "task": TASK_PAYLOAD,
    "evidence_submit": EVIDENCE_SUBMIT_PAYLOAD,
    "verdict": VERDICT_PAYLOAD,
    "retrieval_request": RETRIEVAL_REQUEST_PAYLOAD,
    "final_response": {
        "type": "object",
        "additionalProperties": False,
        "required": ["status", "answer", "confidence"],
        "properties": {
            "status": {
                "type": "string",
                "enum": ["answered", "partial", "abstain", "failed_model"],
            },
            "answer": {"type": "string", "minLength": 0, "maxLength": 1200},
            "confidence": {"type": "string", "enum": list(CONFIDENCE)},
            "citations": {
                "type": "array",
                "maxItems": 12,
                "items": {"type": "string", "pattern": HEX12},
            },
        },
    },
    "error": ERROR_PAYLOAD,
}

ENVELOPE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "schema_version",
        "msg_id",
        "task_id",
        "sender",
        "recipient",
        "intent",
        "round",
        "created_at",
        "payload",
    ],
    "properties": {
        "schema_version": {"type": "string", "enum": [SCHEMA_VERSION]},
        "msg_id": {"type": "string", "pattern": HEX12},
        "task_id": {"type": "string", "pattern": HEX12},
        "sender": {"type": "string", "enum": list(ROLES)},
        "recipient": {"type": "string", "enum": list(ROLES)},
        "intent": {"type": "string", "enum": list(INTENT_SCHEMAS)},
        "round": {"type": "integer", "minimum": 1, "maximum": MAX_ROUNDS},
        "created_at": {"type": "string", "minLength": 20, "maxLength": 40},
        "payload": {"type": "object"},
    },
}


def new_id():
    return uuid4().hex[:12]


def make_message(sender, recipient, intent, task_id, round_number, payload):
    """Build a fully validated envelope; the payload is validated per intent."""
    if intent not in INTENT_SCHEMAS:
        raise SchemaError("unknown intent " + repr(intent))
    validate(payload, INTENT_SCHEMAS[intent], "payload")
    message = {
        "schema_version": SCHEMA_VERSION,
        "msg_id": new_id(),
        "task_id": task_id,
        "sender": sender,
        "recipient": recipient,
        "intent": intent,
        "round": round_number,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "payload": payload,
    }
    return validate(message, ENVELOPE_SCHEMA, "message")


def validate_message(message, expected_sender=None, task_id=None):
    """Gate an incoming envelope. expected_sender pins identity to the agent the
    orchestrator actually dispatched, so a spoofed sender fails here. Returns
    the message on success; raises SchemaError otherwise."""
    validate(message, ENVELOPE_SCHEMA, "message")
    validate(message["payload"], INTENT_SCHEMAS[message["intent"]], "payload")
    if expected_sender is not None and message["sender"] != expected_sender:
        raise SchemaError(
            "sender %r is not the expected %r" % (message["sender"], expected_sender)
        )
    if task_id is not None and message["task_id"] != task_id:
        raise SchemaError("message belongs to another task")
    return message
