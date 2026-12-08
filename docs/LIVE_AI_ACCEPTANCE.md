# LIVE_AI_ACCEPTANCE — 2026-12-07

Record of the Live AI acceptance pass run on this machine (Windows 11,
Chrome 158 headless, local model serve left running and untouched — every
run recorded `basalt_unchanged: true`). Raw run folders
(`demo-liveai-browser-*`, `demo-liveai-probe-*`,
`demo-liveai-isolation-20261207/`) are gitignored by design and are NOT
bundled with the source; this doc is the tracked register. The
re-runnable drivers — the dependency-free browser harness
(`liveai_browser_check.mjs`, Node >= 21 built-ins only) and the smoke
script (`isolated_smoke.py`) — are tracked in `tools/acceptance/` with
their own README (prerequisites, commands, fixtures, expected output).

## 1. Deterministic gate — 301/301 SEEN

```
.venv/Scripts/python.exe -m unittest discover -s tests
```

(discovery required: the agent tests import each other). 2026-12-07,
exit 0: 300/300 before the fixes, **301/301** after the config-loader
regression test, re-run green after the CSS fixes. Gate logs:
`gate-20261207-accept.log`, `gate-20261207-envfix.log`,
`gate-20261207-final.log` (in the isolation evidence folder). These
tests are deterministic: the model is a scripted stand-in
(`ScriptedChat` in `tests/test_assistant.py`); no network, no GPU.

**Clean source export with a fresh virtual environment — SEEN
2026-12-07, closes the gap the 276-era clone pass left.** The exact
proposed source tree (every tracked
file's working content plus the new untracked files — 563 files,
`.venv`/`models/`/state/evidence folders excluded) was exported to a
fresh directory; a brand-new virtual environment was created there
(CPython 3.12.3) and only the documented dependencies installed
(`requirements.txt` + `requirements-rag.txt`, pinned versions:
faster-whisper 1.2.1, ctranslate2 4.6.0, av 16.0.1, numpy 2.2.6,
onnxruntime 1.23.2, torch 2.8.0 CPU, transformers 4.57.1). Result:
`Ran 301 tests ... OK`, exit 0, **no skips, no failures** — no model
files, no model server, no FFmpeg, no GPU involved (the suite fakes
subprocesses and adapters). Reused, named: only the Windows host and
the system CPython used to create the venv, plus PyPI for wheels. Log:
`clean-gate-20261207.log` (in the candidate directory / archived).

## 2. Browser acceptance — 13/13 PASS on the final tree

Real Chrome (CDP, zero new deps) against `review.py` on **fresh
disposable states**, two synthetic 18.7 s sessions imported via
`/api/example` (`examples/media/business.wav`), answers from the **live
model server**. Final run `demo-liveai-browser-20261207T215500-pass6/`
(checks.json, run.log, console.jsonl, screenshots, chat snapshots,
run-meta.json): **13/13 recorded checks PASS**, zero uncaught JS errors,
zero unexpected console errors, 390 px viewport clean
(`scrollWidth 390 == clientWidth`, no overflowing element).

All 11 brief items SEEN in-browser: stream + `answered` badge;
history-dependent follow-up; click-to-seek citations (real `[sN]` chip
seeked 2.64 s; seeded combined `[HH:MM:SS.00 sN]` chip seeked 6.92 s;
unknown markers stay visible + flagged); Save-as-note survives reload as
a Workspace bookmark matching server state; cancel mid-answer keeps the
question, persists the partial turn `interrupted`, Retry adds exactly
one completed turn with no duplicates; switching recordings mid-answer
leaks nothing (4 samples, 0 turns in the other session; the abandoned
run persists into the recording that asked); a competing request is
rejected before any model call with the plain-language 409 "Another
local model call is running…"; provider-error config (state copy +
`SECURENOTE_ASSISTANT_URL` at a closed local port — the running server
untouched) yields an honest pill "model server unreachable", a
persisted `failed` turn with issue `provider_unavailable`, and Retry;
restart reloads the conversation intact (badge lists match exactly);
Trash → picker-drop → Restore → Trash → Purge on the disposable session
removes inbox, assistant state (`chat.json`, `run.jsonl`), preview,
annotations and results.

Pass history (all preserved): pass 1 `T175233` 6/13 (harness bugs,
attempt logs kept), pass 2 `T181841-pass2` 8/13, pass 3 `T184121-pass3`
10/13, pass 4 `T190500-pass4` 10/13, pass 5 `T204000-pass5` 12/13
(two console lines = the restart test's own server-kill window,
filtered with cause), pass 6 **13/13**.

## 3. Two product defects found and fixed (with tests)

1. **Config-loader env wiring.** `load_assistant_config(environ=None)`
   defaulted to an empty mapping, and `review.py` calls it with no
   arguments — so every documented `SECURENOTE_ASSISTANT_*` environment
   override was silently dead in production (proven by a dead-URL test
   config still reporting the file's live `base_url` server-side). The
   production call path had no direct test. Fixed;
   `AssistantConfigLoadTests` added; gate 300 → 301.
2. **Narrow-window layout.** At a 390 px viewport the page grid track
   measured 399 px: first the recording `<select>`'s intrinsic min
   width, then (found by a hide-and-re-measure bisect preserved in the
   probe run.logs) the composer row's flex min-content once an
   interrupted turn showed Retry. Fixed in `review_static/live.css`
   (`min-width: 0` chain; `flex-wrap` for topbar/composer at ≤ 900 px),
   verified empty AND with a real conversation state
   (`demo-liveai-probe12-*` … final pass 6 check 11).

## 4. Reproducibility from an isolated copy — NOT a clean-install test

The uncommitted tree was copied to a separate folder beside the working
tree (without `.venv`, `models/` or any state folder). From that folder: the full discovery gate
ran green (300, then 301 after syncing the fixes), and
`isolated_smoke.py` walked a **fresh application state** end to end:
launch-key session gate, `/api/assistant/config` reachable, example
import → transcribe → completed (6 segments, 18.7 s), one real chat
turn (`complete`, sources=2 with validated citations, `chat.json`
persisted) — `SMOKE OK`.

**Reused environment, named explicitly:** the project `.venv`
interpreter and its installed packages (invoked from the repo path),
the shared `models/base.en` and `models/flan-t5-small` model folders,
and the already-running local model server. This proves the source tree
works away from the working folder with fresh state; it does **not**
prove a clean install (system Python, no venv, no model server).

## 5. Real-model results vs deterministic checks

- **Real model** (`qwen3.8-flash-next-iq3_s`, live serve untouched):
  the 13/13 browser pass above; the two `run_live_ai_demo.py` evidence
  runs 2026-12-07 (first run incl. its misses; re-run 29/29); the
  citation-form probe `demo-liveai-citationfix` (combined
  `[HH:MM:SS.00 sN]` citations resolved by the real model).
- **Deterministic/scripted** (ScriptedChat stand-in, 301 tests):
  persistence, budgets, cache invalidation, tool-argument validation,
  session scoping, statuses, event shape, busy/slot 409 semantics,
  and the browser page-asset/session-gate routes (`test_live.py`).
- **Hybrid:** browser check 3b's combined-citation rendering uses a
  SEEDED synthetic turn (rendering proof only; the real-model form was
  observed separately, citationfix run). Check 2's "depends on the
  previous answer" was judged from the model quoting its own prior
  answer — soft evidence, recorded as such.

## 6. Remaining limits (as of 2026-12-07)

1. ~~**Clean-install verification**~~ — **CLOSED 2026-12-07** by the
   clean source export with a fresh virtual environment in §1 (export
   of the exact proposed tree, fresh venv, documented deps, 301/301,
   no skips).
2. **Real multi-hour recordings in the browser**: only the synthetic
   3.6-hour fixture via the demo tool (HTTP level) and 18.7 s sessions
   in the browser pass.
3. **Real-model tool execution**: the model-initiated read-tools path
   is proven only deterministically; in real runs the model never had
   a reason to request an action (overview + passages sufficed), and no
   acceptance question was engineered to force one. It stays marked
   unverified until a natural question causes a validated tool action
   that influences an answer.
4. **Mocked unit tests prove mechanics, not answer quality.** The 301
   deterministic tests pin persistence, statuses, budgets, scoping and
   event shape against a scripted stand-in; they establish nothing
   about whether real-model answers are good. Real-model quality
   evidence is the recorded demo/browser runs above — on this machine,
   this model, short fixtures — and answers vary server to server.

## 7. Sanitized tools rerun (2026-12-07)

The tracked `tools/acceptance/` copies were rerun with their documented
commands, closing the "syntax-checked only" caveat. Browser harness:
first rerun 12/13 — check 11 tripped on a 401 console line logged when
the workspace page's poll crossed the restart test's own kill/restart
(same expected-error family as the previously filtered kill-window
connection-refused; harness filter fix, product untouched — the app's
reconnect handling is exactly what check 9 proves). Second rerun
`demo-liveai-browser-20261207T235500-sanitized2/`: **13/13 PASS,
Basalt unchanged**, 390 px layout clean.
`isolated_smoke.py` (documented command, fresh `acceptance-smoke-state`
under the running tree): session gate → config reachable → example
import → 6 segments/18.7 s → real chat turn `complete`, sources=2 with
validated citations, `chat.json` persisted — **SMOKE OK**. The tracked
tools are now SEEN end to end, not just syntax-checked.

## 8. Re-earning on the streaming-styling tree (HEAD `f502532`, 2026-12-07 late)

The Live AI work is now committed (`6d0ba05` chat assistant, `f502532`
streaming caret + markdown-lite rendering); the 13/13 passes in §2/§7
PREDATE that page styling. Re-ran the tracked harness on `f502532` with
the same commands and prerequisites (Node 22.16, live Basalt untouched):

- Gate: **301/301 OK, exit 0, SEEN** on `f502532`
  (`Ran 301 tests in 18.064s`).
- Browser: **11/13 first attempt** —
  `demo-liveai-browser-20261207T223831-f502532/` (gitignored),
  `basalt_unchanged: true`; checks 2, 3a, 3b, 4, 6, 7, 8, 9, 10, 11 all
  PASS. The two failures are model timing/length variance on the
  reasoning serve, not product regressions (the preserved `chat.json`
  and `run.log` agree):
  - Check 1 sampled `early=0, later=0`: the streaming bubble now opens
    with a caret at "writing the answer…" (lead-requested design,
    2026-12-07) and stays text-free through the model's reasoning
    phase — the serve emitted zero content tokens during the check's
    4-second sampling window, which is the bubble's intended
    zero-text state. The answer then landed `answered` (396 chars,
    ~15 s after the ask); every other check-1 assertion passed.
  - Check 5: the cancel scar behaved exactly (question kept, partial
    turn persisted `interrupted` 375 chars, Retry offered), but the
    retry's answer hit the completion cap and came back **`truncated`**
    (8545 chars — honestly badged; the same run's check 9 expected/
    observed badge list contains it and matched). The harness's
    `settled()` waits for an `answered` badge, so it timed out at 300 s.
- Both failing assertions are the HARNESS meeting the new design or the
  model's variance for the first time (earlier green needed six
  attempts). Whether to relax check 1's fixed 4 s sample and check 5's
  `answered`-only settle (accepting an honest `truncated` retry) is a
  lead call; a judge change gets its own dated note here when made.
- Status: **13/13 is NOT yet re-earned on the styled tree.** Re-run is
  planned after the lead's three follow-up Live AI changes (picker
  option contrast, note timestamp choice, richer per-claim answer
  citations) land, so the record is earned once on the current surface.

**Re-run on the polished (uncommitted) tree — SEEN 2026-12-07 late:**
`demo-liveai-browser-20261207T225554-polish/` → **12/13**, Basalt
untouched. Check 4a was updated TOGETHER with the product change and is
now a stronger judge: it opens the save-as-note timestamp picker, clicks
the LAST chip (never the default first), and requires the bookmark's
`start` to equal the chosen time — PASSED (picked `here · 0:02`,
bookmark `start: 2.64`). 3a/3b/4b/5 (retry clean this run) and 6–11 all
PASS. The single remaining FAIL is check 1, now **2/2 runs — systematic,
not bad luck**: the fixed `+4 s` sample lands inside the caret bubble's
intended zero-text reasoning phase on this model. This is the harness
assertion predating the 2026-12-07 streaming design; options are (a)
sample until the bubble closes, or (b) treat caret-present as the
streaming proof and assert progress only once content starts. Either is
a dated judge change by the lead; until made, 13/13 on the current
surface stays owed and the 12/13 stands as the honest record.
