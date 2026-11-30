"""Bounded per-decision model context: measure, compress stale parts, fail closed.

PA3 §4.2 asks each agent for a context-management strategy with an explicit
compression trigger. This module is that strategy for both agents. It is
deterministic, dependency-free, and applies to whichever provider is wired
(real or scripted), because the thing it bounds is the *prompt the product
builds*, not anything the provider does.

Why this is needed here (measured, not guessed): PA3 P2 capability probes on
this machine reached 5,338 / 10,013 / 10,015 / 19,818 actual prompt tokens,
and quality plus wall-time degraded past ~12-16K even though the server
advertises 262,144 (docs/PA3_DESIGN.md, P2 section). PA3 P3's most expensive
real run (M-3, two rounds) cost 7,163 + 6,806 prompt tokens. So the real
pressure is prompt growth from accumulated tool observations and the tiered
evidence view, and the honest budget is the operational one.

Design decisions, in order of how much they matter:

1. **The budget is on the prompt side only.** Output size is bounded
   separately (initial_max_tokens / max_max_tokens / escalation caps in
   agent_roles.call_model); the two budgets must not be confused.
2. **Token counting is a documented conservative estimate, not a tokenizer.**
   No tokenizer ships with this prototype (stdlib-only agent path), and the
   serving stack exposes no /tokenize endpoint on this machine (probe
   2026-11-29: POST /tokenize -> {"error": {"message": "not found"}}). So the
   estimate over-counts on purpose; `calibrate()` compares it against the
   provider's own `usage.prompt_tokens` for the same decision, and the
   runtime demonstration records that ratio instead of asserting a number.
3. **What is never compressed:** the system instructions (they define the
   role and the contract), the user objective (the question + route/focus),
   and evidence provenance (source_id + start/end, evidence_id, host/url,
   recorded_at). Compressing any of those would trade a token saving for a
   correctness loss, which is the wrong trade.
4. **What gets compressed first:** the OLDEST tool observations, because the
   newest one is what the next decision is actually reacting to. Each stale
   observation goes down a ladder — full body, shorter body, provenance-only
   digest (the source_id/start/end the Archivist still needs in order to
   *select* what it already found), then omission with a marker. Retrieval
   output itself is safe to compress because the passages it returned are
   already preserved on the EvidenceBoard as candidates; dropping them from
   the prompt cannot lose evidence.
5. **For the Verifier**, lowest-ranked candidates are omitted first (they were
   already a rank-bounded view), then excerpts are shortened. Dropped ids are
   named in the prompt as "not shown to you: do not cite them", AND the
   orchestrator recomputes the reviewed set from the *fitted* view, so the
   grounding policy audits exactly what the model was actually shown.
6. **When the budget cannot be satisfied, the system says so instead of
   sending an oversized prompt or silently judging half the evidence.** A
   Verifier whose selected evidence alone will not fit raises
   ProviderError("context_budget"); the orchestrator turns that into
   abstain/LOW + an explicit limitation. For the Archivist the same error
   closes the round and forces the selection turn.

Not implemented, deliberately: no summarizing model call (that would spend
tokens to save tokens, and needs its own reliability envelope), no
cross-task/long-term memory, no retrieval-index cache. See docs/PA3_DESIGN.md
§4.2 and docs/PA3_SUBMISSION.md.
"""

import json
import re
from collections import namedtuple

# The shipped budget. max_prompt_tokens is the operational ceiling measured
# on this machine (12K conservative estimate, against a 12-16K measured
# operational window); target is where compression starts, so the common case
# sends the full prompt and only oversized prompts get compressed.
DEFAULT_CONTEXT_BUDGET = {
    "enabled": True,
    "max_prompt_tokens": 12_000,
    "target_prompt_tokens": 8_000,
    # tier 0 = the cap this product has always applied to one observation
    "observation_char_cap": 1800,
    "observation_char_tiers": (600, 200),
    "excerpt_char_tiers": (400, 120),
    # observations older than this are digested/dropped before any of the
    # newest ones are touched
    "max_observations": 12,
}

PromptFit = namedtuple("PromptFit", "text report")

# a token-LIKE unit: a run of letters, a run of digits, or one punctuation
# character. Subword tokenizers do not split on whitespace alone.
TOKENISH = re.compile(r"[A-Za-z]+|[0-9]+|[^A-Za-z0-9\s]")


def estimate_tokens(text):
    """A conservative prompt-token estimate, counted in token-LIKE units.

    Recalibrated on 2026-11-30 against the provider's own reported
    `usage.prompt_tokens` for 25 real decisions on this machine. The first
    version of this function (`max(words*1.35, chars/3) + 8`) **under-counted
    12 of those 25 prompts, the worst by 35 %**, because these prompts are
    JSON-shaped: a subword tokenizer spends a token on each punctuation group,
    each digit run and each split of a long word, and a character-count
    heuristic reads all of that as ordinary prose. Under-counting is the
    dangerous direction for a budget that exists to keep a prompt inside a
    measured ceiling.

    So count maximal alphabetic / numeric / punctuation runs, add an allowance
    for how far each long word is likely to be split, and apply a small
    margin. This stays an ESTIMATE, not a count: no tokenizer ships with this
    project (the server exposes no `/tokenize` route — probed, it answers
    `{"error": {"message": "not found"}}`), so every run records the
    provider's reported number next to the estimate under `context.decisions`,
    `calibrate()` summarizes the agreement, and the `ctx` suite re-measures it
    rather than asking anyone to trust this function.
    """
    text = "" if text is None else str(text)
    units = TOKENISH.findall(text)
    splits = sum((len(unit) - 5) // 4 for unit in units if unit.isalpha() and len(unit) > 5)
    return int((len(units) + splits) * 1.12) + 8


def calibrate(estimates, actuals):
    """Compare estimates with provider-reported prompt_tokens for the same
    decisions. Returns {"pairs", "ratio_est_to_actual", "conservative"} —
    ratio > 1 means the estimate over-counted, which is the design intent.
    A ratio well under 1 would mean the budget is letting oversized prompts
    through, which the runtime demonstration is built to detect."""
    pairs = [(float(e), float(a)) for e, a in zip(estimates, actuals)
             if isinstance(e, (int, float)) and isinstance(a, (int, float)) and a]
    if not pairs:
        return {"pairs": 0, "ratio_est_to_actual": None, "conservative": None}
    estimate = sum(e for e, _ in pairs)
    actual = sum(a for _, a in pairs)
    return {"pairs": len(pairs), "estimate_total": int(estimate), "actual_total": int(actual),
            "ratio_est_to_actual": round(estimate / actual, 3),
            "conservative": all(e >= a for e, a in pairs),
            "underestimated_cases": sum(1 for e, a in pairs if e < a)}


class ContextBudget:
    """Read-only view of the context config, with the measurement helpers."""

    def __init__(self, config=None):
        self.cfg = dict(DEFAULT_CONTEXT_BUDGET, **(config or {}))
        self.max = int(self.cfg["max_prompt_tokens"])
        self.target = int(self.cfg["target_prompt_tokens"])
        if self.target > self.max:
            self.target = self.max

    @property
    def enabled(self):
        return bool(self.cfg["enabled"])

    def measure(self, *parts):
        return sum(estimate_tokens(part) for part in parts)

    def fits(self, total):
        return total <= self.target

    def over_ceiling(self, total):
        return total > self.max

    def describe(self):
        return {"enabled": self.enabled, "max_prompt_tokens": self.max,
                "target_prompt_tokens": self.target,
                "observation_char_cap": int(self.cfg["observation_char_cap"]),
                "observation_char_tiers": list(self.cfg["observation_char_tiers"]),
                "excerpt_char_tiers": list(self.cfg["excerpt_char_tiers"]),
                "max_observations": int(self.cfg["max_observations"])}


# ---------------------------------------------------------------------------
# Archivist: tool observations
# ---------------------------------------------------------------------------

def _clip(text, cap):
    text = str(text)
    return text if len(text) <= cap else text[:cap] + "…[truncated]"


def observation_digest(observation):
    """Provenance-only line for a stale observation.

    The body is what costs tokens; the pointers are what the Archivist needs
    in order to still select passages it found earlier (evidence_submit takes
    source_id/start/end). Dropping a passage's text while keeping its
    coordinates is the whole point of the ladder, and the passages themselves
    are already on the board as candidates, so nothing is lost from the
    evidence record — only from the prompt.
    """
    tool = observation.get("tool") or "?"
    if not observation.get("ok"):
        # the field-level denial reason survives even a digest: it is schema
        # text (never a model-supplied value), and it is what lets the next
        # turn correct a shape instead of repeating it
        detail = observation.get("error_detail")
        return "- %s -> DENIED (%s%s)" % (tool, observation.get("error") or "unspecified",
                                          ": " + detail if detail else "")
    result = observation.get("result")
    if isinstance(result, list):
        refs = []
        for passage in result[:8]:
            if isinstance(passage, dict):
                refs.append("%s@%s-%s" % (passage.get("source_id") or "?",
                                          passage.get("start"), passage.get("end")))
        return "- %s -> %d passages, text omitted for the context budget; still " "selectable: %s" % (
            tool, len(result), "; ".join(refs) if refs else "(none)")
    if isinstance(result, dict):
        titles = []
        for item in (result.get("results") or [])[:4]:
            if isinstance(item, dict):
                titles.append("%s|%s" % (str(item.get("title") or "")[:60],
                                         str(item.get("url") or item.get("host") or "")[:120]))
        if titles:
            return "- %s -> external results, text omitted for the context budget; " "sources: %s" % (
                tool, "; ".join(titles))
        keys = sorted(result)[:6]
        return "- %s -> result omitted for the context budget; fields: %s" % (tool, ", ".join(keys))
    return "- %s -> result omitted for the context budget" % tool


def render_observation(observation, char_cap):
    """One observation at a given body cap. char_cap <= 0 means digest only."""
    if char_cap <= 0:
        return observation_digest(observation)
    if observation.get("ok"):
        return "- %s -> %s" % (observation["tool"],
                               _clip(json.dumps(observation.get("result"), ensure_ascii=False),
                                     char_cap))
    detail = observation.get("error_detail")
    return "- %s -> DENIED (%s%s)" % (observation["tool"], observation.get("error"),
                                      ": " + detail if detail else "")


def fit_observations(budget, system, objective, observations):
    """Return (observations_text, report) fitting inside budget.target.

    Compression order: oldest observation first, each one down the ladder
    (shorter body -> shorter body -> provenance digest -> omitted). The
    newest observation is compressed last, because it is the one the next
    decision is reacting to. Nothing here touches `system` or `objective`.
    """
    full_cap = int(budget.cfg["observation_char_cap"])
    ladder = [int(cap) for cap in budget.cfg["observation_char_tiers"]] + [0]
    items = list(observations or [])
    # keep the newest N; older ones start already-digested
    keep = int(budget.cfg["max_observations"])
    states = [full_cap] * len(items)
    stale = max(0, len(items) - keep)
    if stale:
        # outside the recency window: start out already digested
        for index in range(stale):
            states[index] = 0

    def render(caps):
        return "\n".join(render_observation(item, caps[index])
                         for index, item in enumerate(items)) or "(none)"

    text = render(states)
    before = budget.measure(system, objective, text)
    report = {"stage": None, "estimated_tokens_before": before, "actions": [],
              "max_prompt_tokens": budget.max, "target_prompt_tokens": budget.target,
              "observations": len(items), "observations_dropped": stale,
              "observations_digested": 0, "observations_truncated": 0,
              "estimated_tokens_after": before, "over_budget": False}
    if not budget.enabled or budget.fits(before):
        report["estimated_tokens"] = before
        return text, report

    # oldest first: which observations can be degraded, and how far
    order = sorted(range(len(items)), key=lambda index: index)
    for index in order:
        for step, cap in enumerate(ladder):
            if states[index] <= cap:
                continue
            states[index] = cap
            text = render(states)
            total = budget.measure(system, objective, text)
            report["estimated_tokens_after"] = total
            action = {"observation": index, "tool": items[index].get("tool"), "cap": cap}
            if cap == 0:
                report["observations_dropped"] += 1
                report["actions"].append("digest:observation %d (%s)" % (index, action["tool"]))
            else:
                report["observations_truncated"] += 1
                report["actions"].append("truncate:observation %d (%s) to %d chars"
                                         % (index, action["tool"], cap))
            if budget.fits(total):
                report["estimated_tokens"] = total
                report["over_budget"] = budget.over_ceiling(total)
                return text, report
    total = budget.measure(system, objective, text)
    report["estimated_tokens"] = total
    # every observation is a digest and it still does not fit: the fixed
    # parts (system + objective) are simply too large. Fail closed.
    report["over_budget"] = budget.over_ceiling(total)
    return text, report


# ---------------------------------------------------------------------------
# Verifier: tiered evidence view
# ---------------------------------------------------------------------------

def fit_evidence_view(budget, system, objective, view):
    """Return (view, report) fitted inside budget.target.

    Order: drop the lowest-ranked CANDIDATES first (the view is already
    best-first, so the ones that go are the weakest), then shorten long
    excerpts, longest first. Selected evidence is shortened last and never
    dropped: the Archivist vouched for it. If even the selected evidence plus
    the fixed prompt parts exceed the ceiling, over_budget=True and the
    caller must fail closed rather than judge a truncated board.
    """
    selected = list((view or {}).get("selected") or [])
    candidates = list((view or {}).get("candidates") or [])
    ladder = [int(cap) for cap in budget.cfg["excerpt_char_tiers"]]
    view = {"selected": [dict(record) for record in selected],
            "candidates": [dict(record) for record in candidates]}
    excerpt_caps = {id(record): None for row in ("selected", "candidates")
                    for record in view[row]}

    def render():
        return json.dumps(view, ensure_ascii=False)

    def total():
        return budget.measure(system, objective, render())

    text_total = total()
    report = {"stage": None, "estimated_tokens_before": text_total, "actions": [],
              "max_prompt_tokens": budget.max, "target_prompt_tokens": budget.target,
              "selected_kept": len(view["selected"]), "candidates_kept": len(view["candidates"]),
              "candidates_dropped": [], "excerpts_truncated": 0,
              "estimated_tokens_after": text_total, "over_budget": False}
    if not budget.enabled or budget.fits(text_total):
        report["estimated_tokens"] = text_total
        return view, report

    # 1. drop weakest candidates (they stay on the board; citing them would
    #    be flagged, and the prompt says not to)
    while view["candidates"] and not budget.fits(total()):
        record = view["candidates"].pop()
        report["candidates_dropped"].append(record["evidence_id"])
        report["actions"].append("omit:candidate %s" % record["evidence_id"])
        report["candidates_kept"] = len(view["candidates"])
    if budget.fits(total()):
        report["estimated_tokens"] = total()
        return view, report

    # 2. shorten excerpts, longest body first, candidates then selected
    def longest_first(rows):
        return sorted(rows, key=lambda record: -len(str(record.get("excerpt") or "")))

    for rows in (view["candidates"], view["selected"]):
        for record in longest_first(rows):
            for cap in ladder:
                excerpt = str(record.get("excerpt") or "")
                if len(excerpt) <= cap:
                    continue
                record["excerpt"] = _clip(excerpt, cap)
                report["excerpts_truncated"] += 1
                report["actions"].append("truncate:excerpt %s to %d chars"
                                         % (record["evidence_id"], cap))
                if budget.fits(total()):
                    report["estimated_tokens"] = total()
                    return view, report
    # 3. still over: only the fixed parts and one-line provenance remain
    for rows in (view["selected"], view["candidates"]):
        for record in rows:
            if str(record.get("excerpt") or ""):
                record["excerpt"] = "[excerpt omitted for the context budget]"
                report["actions"].append("omit:excerpt %s" % record["evidence_id"])
    final = total()
    report["estimated_tokens"] = final
    report["over_budget"] = budget.over_ceiling(final)
    return view, report
