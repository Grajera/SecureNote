"""Deterministic policy over the Verifier's claim statuses (PA3 P3, S5 fix).

Split of responsibility, stated so it cannot be confused later:

  MODEL judgment (not checkable in code): which claims the answer rests on,
      and whether the reviewed records support / contradict / conflict on a
      given claim. The Verifier decides that.

  DETERMINISTIC policy (this module): given the Verifier's own declared
      claim statuses, what may be published and at what confidence. No
      definitive conclusion on a conflicting claim without valid resolution
      grounds; no HIGH over an unresolved conflict; claims asserted without
      reviewed evidence get downgraded; a resolved conflict must show both
      sides in the citations.

This is deliberately not a contradiction detector. Nothing here reads
transcript text for disagreement — that stayed a model judgment after the
S5 failure, because a keyword-based conflict detector would only ever fire
on the fixture it was written for. What the code does is make the model
state its grounding and then refuse to publish more than it justified.

Two of the checks look at excerpt text, both only to VALIDATE a supersession
the model itself asserted (never to find conflicts): the superseding record
must not predate the record it supersedes, and it must carry a supersession
cue ("updated", "instead", "no longer", ...). Both are documented as
heuristic validity checks; failing one caps confidence, it does not prove
the resolution wrong.
"""

from .agent_messages import CLAIM_RESOLUTIONS, CLAIM_STATUSES

RANK = {"LOW": 0, "MED": 1, "HIGH": 2}
SUPERSESSION_RESOLUTIONS = ("explicit_supersession", "later_statement_supersedes")

# Cues that mark a statement as replacing an earlier one. Deliberately
# generic across domains; used only to check a model-asserted supersession,
# so a miss costs confidence, never a wrong claim being called a conflict.
SUPERSESSION_CUES = (
    "instead", "no longer", "not ", "revised", "correction", "corrected",
    "corrects", "update", "updated", "updates", "changed", "change to",
    "supersede", "supersedes", "superseding", "replace", "replaces",
    "replaced", "moved", "rescheduled", "postponed", "pushed", "extended",
    "switched", "override", "overrides", "overridden", "now ", "actual",
    "reworded", "renamed", "delayed", "brought forward", "contrary",
    "retracted", "withdraw", "withdrawn", "amended",
)


def downgrade(confidence, floor):
    """Downgrade-only confidence merge (the P1 rule, kept intact)."""
    if confidence is None:
        return floor
    return confidence if RANK[confidence] <= RANK[floor] else floor


def _cue_present(excerpt):
    text = " " + str(excerpt).casefold() + " "
    return any(cue in text for cue in SUPERSESSION_CUES)


def _recorded_at(record):
    """Recording time if the corpus knows it; None when it does not."""
    value = record.get("recorded_at")
    return value if isinstance(value, str) and len(value) >= 10 else None


def evaluate_claims(claims, reviewed, round_number=1):
    """Apply the deterministic policy.

    claims     the Verifier's claim list (already schema-validated)
    reviewed   the evidence records the Verifier was actually shown
               (selected + labeled candidates), as dicts

    Returns {"issues": [...], "confidence_cap": "HIGH"|"MED"|"LOW",
             "definitive": bool, "conflicts": n, "resolved_conflicts": n,
             "claim_audit": [...]}
    """
    by_id = {record["evidence_id"]: record for record in reviewed}
    issues = []
    cap = "HIGH"
    definitive = True
    conflicts = resolved = 0
    audit = []

    def lower_to(level):
        nonlocal cap
        if RANK[level] < RANK[cap]:
            cap = level

    for index, claim in enumerate(claims or []):
        status = claim.get("status")
        if status not in CLAIM_STATUSES:
            issues.append("claim_%d_unknown_status" % index)
            lower_to("LOW")
            definitive = False
            continue
        support = [eid for eid in claim.get("evidence_ids", []) if eid in by_id]
        against = [eid for eid in claim.get("contradicting_evidence_ids", []) if eid in by_id]
        # Set difference binds tighter than union: parenthesize, or every
        # valid citation looks "not reviewed" (found by the P3 tests).
        cited_by_claim = (set(claim.get("evidence_ids", []))
                          | set(claim.get("contradicting_evidence_ids", [])))
        stray = cited_by_claim - set(support) - set(against)
        if stray:
            # Citation to evidence the Verifier was never shown: the claim
            # is ungrounded by construction (hallucinated or stale id).
            issues.append("claim_%d_evidence_not_reviewed" % index)
            lower_to("MED")
        entry = {
            "claim": str(claim.get("claim", ""))[:200],
            "status": status,
            "support_ids": support,
            "contradicting_ids": against,
            "resolution": claim.get("resolution"),
            "resolution_ids": [],
            "grounds": "not_required",
        }

        if status == "supported" and against:
            # The model reported refuting evidence while calling the claim
            # supported: trust the cited conflict, not the label.
            status = "conflicting"
            entry["status"] = "conflicting"
            entry["reclassified"] = True
            issues.append("claim_%d_reclassified_conflicting" % index)

        if status == "supported" and not support:
            issues.append("claim_%d_supported_without_evidence" % index)
            lower_to("MED")

        if status in ("contradicted", "unsupported"):
            entry["grounds"] = "claim_not_defensible"
            definitive = False
            lower_to("MED")
            issues.append("claim_%d_%s" % (index, status))

        if status == "conflicting":
            conflicts += 1
            resolution = claim.get("resolution") or "none"
            if resolution not in CLAIM_RESOLUTIONS:
                issues.append("claim_%d_resolution_unknown" % index)
                lower_to("MED")
                definitive = False
                entry["grounds"] = "invalid"
            elif resolution == "none":
                issues.append("claim_%d_conflict_unresolved" % index)
                lower_to("MED")
                definitive = False
                entry["grounds"] = "none_declared"
            else:
                grounds = [eid for eid in claim.get("resolution_evidence_ids", []) if eid in by_id]
                entry["resolution_ids"] = grounds
                missing = set(claim.get("resolution_evidence_ids", [])) - set(grounds)
                if not grounds:
                    issues.append("claim_%d_conflict_resolution_uncited" % index)
                    lower_to("MED")
                    definitive = False
                    entry["grounds"] = "uncited"
                else:
                    valid, why = _grounds_valid(resolution, grounds, support, against, by_id)
                    entry["grounds"] = valid or "invalid"
                    if why:
                        issues.append("claim_%d_%s" % (index, why))
                        lower_to("MED")
                    if not valid:
                        definitive = False
                    if valid and why is None:
                        resolved += 1
                        # A resolved contradiction must still show its sides;
                        # the citation check itself happens in the
                        # orchestrator, which is where citations exist.
                        if not support or not against:
                            issues.append("claim_%d_conflict_sides_uncited" % index)
                            lower_to("MED")
                            definitive = False

        audit.append(entry)

    return {
        "issues": issues,
        "confidence_cap": cap,
        "definitive": definitive,
        "conflicts": conflicts,
        "resolved_conflicts": resolved,
        "claim_audit": audit,
    }


def _grounds_valid(resolution, grounds, support, against, by_id):
    """Is a declared resolution admissible? Returns (valid, issue_or_None)."""
    if resolution not in SUPERSESSION_RESOLUTIONS:
        return True, None  # scope/alternatives/other: no time claim to check
    times = {}
    for eid in list(grounds) + list(support) + list(against):
        record = by_id.get(eid)
        if record is None:
            continue
        stamp = _recorded_at(record)
        if stamp:
            times[eid] = stamp[:10]
    opposed = [times[eid] for eid in support + against if eid in times]
    winning = [times[eid] for eid in grounds if eid in times]
    if not opposed or not winning:
        # No recording dates on this source set: recency cannot be verified.
        return False, "supersession_time_unverified"
    if min(winning) < max(opposed):
        # The superseding record predates the statement it supposedly
        # replaces: recency alone cannot settle the conflict.
        return False, "supersession_predates_conflict"
    if not any(_cue_present(by_id[eid].get("excerpt", "")) for eid in grounds if eid in by_id):
        return False, "supersession_cue_absent"
    return True, None
