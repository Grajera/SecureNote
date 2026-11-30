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

SCHEMA_VERSION = "1.1"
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

# ---------------------------------------------------------------------------
# Verifier claim contract (PA3 P3, revised after the observed S5 failure).
#
# The P2 Verifier contract asked only for an answer, citations and free-text
# issues, so a model that silently picked one side of a contradiction had no
# shape in which to be wrong about it: nothing recorded that it had seen two
# conflicting sources. This revision makes the grounding state explicit and
# machine-checkable, so the orchestrator can apply a DETERMINISTIC confidence
# policy over the model's own declared claim statuses:
#
#   supported     evidence backs the claim, no competing evidence seen
#   contradicted  the claim is directly refuted by cited evidence
#   conflicting   both a supporting and a refuting source were seen; a
#                 definitive conclusion needs declared resolution grounds
#   unsupported   no evidence in the reviewed set settles the claim
#
# Resolution grounds are enumerated, cited, and checked in code where a
# check is possible (ids on the reviewed set; supersession ordering when
# recording times exist; a supersession cue in the superseding excerpt).
# Which status a claim deserves stays a model judgment - the deterministic
# part is only "no definitive conclusion without valid grounds".
# ---------------------------------------------------------------------------

CLAIM_STATUSES = ("supported", "contradicted", "conflicting", "unsupported")
CLAIM_RESOLUTIONS = (
    "none",
    "explicit_supersession",            # cited evidence says a statement replaces another
    "later_statement_supersedes",       # recency alone is asserted as the ground
    "scope_or_definition_difference",   # the two statements are not about the same thing
    "independent_alternatives",         # both hold as alternatives, no contradiction
    "other",
)

CLAIM_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["claim", "status"],
    "properties": {
        "claim": {"type": "string", "minLength": 1, "maxLength": 200},
        "status": {"type": "string", "enum": list(CLAIM_STATUSES)},
        # Evidence that supports the claim, and evidence that refutes it —
        # kept apart on purpose, so "conflicting" is auditable.
        "evidence_ids": {
            "type": "array", "maxItems": 6,
            "items": {"type": "string", "pattern": HEX12},
        },
        "contradicting_evidence_ids": {
            "type": "array", "maxItems": 6,
            "items": {"type": "string", "pattern": HEX12},
        },
        "resolution": {"type": "string", "enum": list(CLAIM_RESOLUTIONS)},
        # The evidence that carries the resolution grounds. Required by the
        # orchestrator's policy (not by the schema) for a definitive answer
        # on a conflicting claim; absent/invalid grounds downgrade.
        "resolution_evidence_ids": {
            "type": "array", "maxItems": 4,
            "items": {"type": "string", "pattern": HEX12},
        },
        # The sides of an UNRESOLVED conflict, in the model's own words
        # (PA3 P3, added after M-2: the deterministic policy correctly
        # refused to treat the conflict as settled and capped confidence, yet
        # the published answer string was still one-sided, because nothing in
        # the contract made the model hand over both sides in a form the code
        # could publish. This is that form: the words stay the model's, the
        # assembly is deterministic, and a claim declared conflicting with no
        # sides gets the fixed disagreement frame instead of the model's
        # one-sided sentence.)
        # No `minItems` here, deliberately. The first version required 2..3,
        # and on the real model that turned a *prudent* reply - `"alternatives":
        # []` on a claim that is not conflicting - into a contract violation,
        # which burned both repair attempts and produced a total abstain with a
        # perfectly good answer available (observed 2026-11-30 on the final
        # tree: M-5b and M-1d both died as `verifier_contract_unmet:schema`,
        # 2-3 schema rejections each, while the evidence on the board was
        # sufficient). A schema rejection costs the whole Verdict, so a field
        # that only *decorates* a claim must never be able to void it. The
        # "an unresolved conflict needs both sides" rule lives in
        # agent_grounding.evaluate_claims instead, where violating it reframes
        # the answer instead of destroying it.
        "alternatives": {
            "type": "array", "maxItems": 3,
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["statement"],
                "properties": {
                    "statement": {"type": "string", "minLength": 1, "maxLength": 200},
                    "evidence_ids": {
                        "type": "array", "maxItems": 3,
                        "items": {"type": "string", "pattern": HEX12},
                    },
                },
            },
        },
    },
}

VERDICT_PAYLOAD = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sufficient", "confidence", "answer", "claims"],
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
        # Required since the S5 observed failure (2026-11-29): the Verifier
        # must state, per claim, whether evidence supports it, contradicts
        # it, conflicts, or leaves it unsupported. See CLAIM_SCHEMA above.
        "claims": {
            "type": "array",
            "minItems": 1,
            "maxItems": 6,
            "items": CLAIM_SCHEMA,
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
    # Same revised contract as agent_roles.VERDICT_SCHEMA (P3, 2026-11-29):
    # an insufficient verdict must name what the next round should retrieve,
    # otherwise the handoff carries a judgment no round can act on.
    "if": {"properties": {"sufficient": {"enum": [False]}}},
    "then": {"required": ["request"]},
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
            # Explicit communication of what could NOT be settled (PA3 P3):
            # incomplete investigation, unresolved conflicts, unvetted
            # evidence. Written by the orchestrator, never by a model.
            "limitations": {
                "type": "array",
                "maxItems": 8,
                "items": {"type": "string", "minLength": 1, "maxLength": 300},
            },
            "incomplete_investigation": {"type": "boolean"},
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
