# tools/acceptance — re-runnable acceptance drivers

These scripts re-run the Live AI acceptance checks. **Recorded results**
(2026-12-07, one Windows machine) are registered in
`docs/LIVE_AI_ACCEPTANCE.md`; the raw evidence folders from those runs
(`demo-liveai-browser-*`, `demo-liveai-probe-*`) are **not bundled** —
they are gitignored development evidence. Re-running the commands below
regenerates equivalent evidence on your machine.

## Prerequisites

- Python venv for the project (`.venv`) with `requirements.txt` and
  `requirements-rag.txt` installed, and FFmpeg on PATH — the same setup
  `python start.py setup` performs.
- A running OpenAI-compatible **local model server** (default
  `http://127.0.0.1:8080`). The browser check and the smoke test each
  perform **real model calls**. If none is running, run the smoke test
  anyway to exercise everything up to the turn — it will report a
  provider error and `SMOKE INCOMPLETE`, which is the honest outcome,
  not a crash.
- Node >= 21 (built-in fetch/WebSocket only; no npm install) and a
  Chrome/Chromium binary for the browser check. Point at it with
  `--chrome <path>` or `$CHROME_PATH` if it is not the OS default.

## Browser acceptance

```bash
node tools/acceptance/liveai_browser_check.mjs --out demo-liveai-browser-<stamp>
```

What it does, all against product routes: spawns `review.py` on a FRESH
state inside `--out` (spawned with that folder as cwd — `review.py`
globs `demo*/laptop` **under the current directory**, so never launch
this from a folder holding other demos' state), imports two disposable
sessions from the tracked fixture `examples/media/business.wav` via
`POST /api/example`, then drives real Chrome over CDP through 11 checks
(13 recorded items): streaming answers, history follow-up, click-to-seek
citations (bracketed + bare-id tiers), save-as-note through its timestamp
picker (the chosen time must reach the bookmark), notes surviving reload,
cancel→interrupted→retry,
mid-answer session isolation, busy 409, provider-error handling via a
second server configured with `SECURENOTE_ASSISTANT_URL` at a **closed
local port** (the shared model server is never reconfigured or stopped),
restart persistence, Trash/Restore/Purge incl. assistant-state cleanup,
console-error + 390 px layout checks. Real answers come from your
configured model server, so exact answer text varies; the checks assert
status/badge/seek/arithmetic behavior, not wording. Check 3b's
combined-citation rendering uses a SEEDED turn (rendering only) because
citation *forms* vary by model. Expected: `SUMMARY 13/13 checks passed;
Basalt unchanged: true` (`basalt_unchanged` just compares the model id
served before/after). Output: `run.log`, `checks.json`, `console.jsonl`,
`screenshots/`, `chat/`, `run-meta.json` inside `--out`; keep `--out`
matching `demo-liveai-*` so it stays gitignored. Extras for debugging:
`probe` mode measures only the 390 px layout, and `--copystate <state>`
reuses a preserved state (no imports; note it does not re-import, and
with one session B falls back to A).

## Isolated smoke (single turn, fresh state)

```bash
python tools/acceptance/isolated_smoke.py --copy <path-to-exported-tree>
```

Runs `review.py` **from the copied tree** with a fresh
`acceptance-smoke-state` (removed at start), walks session gate →
config → example import → transcribe → completed → one real chat turn →
`chat.json` persistence, and prints `SMOKE OK`. It reuses whatever
interpreter runs it and the model folders passed in (`--model-dir`,
`--rag-model-dir`, default `<repo>/models/...`) — say so when reporting;
it is not a clean-install test.

## Historical vs re-runnable

| Recorded (2026-12-07, not bundled) | Re-runnable with the above prerequisites |
| --- | --- |
| Browser passes 1–6 (`13/13` final) | browser check script (needs model server + Chrome) |
| Probe bisect series (layout hunt logs) | `probe` mode (no model call) |
| Gate logs 300/301 + isolation copies | `python -m unittest discover -s tests` in a fresh venv |
| `SMOKE OK` run (real model) | `isolated_smoke.py` (real model call) |
