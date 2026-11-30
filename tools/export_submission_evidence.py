"""Export a sanitized, tracked copy of the PA3 evidence into `evidence/`.

Why this exists: the assignment requires failure-injection evidence and an
eval suite that a grader can actually open, but every run folder this project
writes (`demo-agents-*`, `demo-pa3-*`, `eval-results/`) is gitignored on
purpose - they accumulate fast and some hold content-bearing traces. Before
this tool, `docs/PA3_EVIDENCE_INDEX.md` cited folders that existed only on this
machine, so the claim "every failure is preserved" was true for the lead and
false for the grader.

What it does:

  * copies the summary artifacts of the named run folders into `evidence/`
    (JSON/MD/JSONL only - audio, model weights and anything binary is refused
    and recorded in the manifest instead of copied),
  * rewrites absolute paths on this machine to repo-relative form,
  * REFUSES to export a file that contains a credential: it loads the live
    device token from the gitignored `laptop-state/` store (never printed) and
    scans for it and for token/secret-shaped key/value pairs. A hit aborts the
    export for that file and says so, rather than shipping it,
  * writes `evidence/INDEX.md` - one row per artifact saying which run folder
    it came from, which code revision produced it, whether the failure was
    OBSERVED in normal operation or DELIBERATELY INJECTED, and whether a real
    model was involved - and `.export-manifest.json` listing everything it
    wrote, everything it skipped and why.

The generated tree is rebuilt from the manifest each run: files this tool
wrote last time are removed first, so a stale row cannot survive a rerun.
Nothing outside `evidence/` is touched.

Usage:
  .venv/Scripts/python.exe tools/export_submission_evidence.py            # all known suites
  .venv/Scripts/python.exe tools/export_submission_evidence.py --only inj sem
  .venv/Scripts/python.exe tools/export_submission_evidence.py --check     # scan, write nothing
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"

# run folders this project writes; all gitignored, all fair game as sources
SOURCE_GLOBS = ["demo-pa3-*", "demo-agents-*", "eval-results/retrieval-*"]
# loose recorded logs (the regression gate runs, the sweep drivers). A log that
# contains no "Ran N tests" line is NOT exported: a 27-byte file named
# "regression-...-final.log" is worse than nothing, because it reads like
# evidence and records nothing.
LOOSE_FILE_GLOBS = ["eval-results/*.log", "eval-results/merged-summary.json"]
TEST_COUNT = re.compile(r"^Ran \d+ tests.*$|^OK$|^FAILED", re.MULTILINE)
# what is worth shipping from a run folder (content-bearing transcripts stay
# in: every fixture is synthetic, declared in tools/run_p3_scenarios.py)
KEEP_NAMES = ("SCENARIO_SUMMARY.md", "scenario-summary.json", "CONFIG_DISCLOSURE.json",
              "SUMMARY.md", "summary.json", "result.json", "board.json", "trace.jsonl",
              "RETRIEVAL_REPORT.md", "per-query.json", "gates.json",
              "adapter-boundary.json", "benchmark-summary.json", "benchmark-summary.md",
              "run-meta.json")
# the orchestrator's own state folder under a run duplicates result/board/trace
SKIP_PARTS = {"runs", "__pycache__"}
MAX_FILE_BYTES = 400_000

SECRET_VALUE_KEYS = re.compile(r"(?i)\b(token|secret|password|passwd|api[_-]?key|authorization)\b")
LONG_HEX = re.compile(r"\b[0-9a-fA-F]{32,128}\b")
# evidence ids and op_ids ARE 12-hex by contract, and run/store ids are 8-hex
# or 32-hex content hashes; a credential is 32+ hex on its own line under a
# secret-shaped key, so the scan pairs the two instead of banning hex.
CREDENTIAL_PATTERNS = [
    (re.compile(r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key block"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{16,}"), "bearer token"),
    (re.compile(r"(?i)device\.token"), "device token filename"),
]


def load_local_secrets():
    """Values that must never reach the tracked tree. Read from disk, used for
    comparison only, never written into any report or printed."""
    secrets = set()
    for candidate in (ROOT / "laptop-state" / "device.token",):
        if candidate.is_file():
            value = candidate.read_text(encoding="utf-8", errors="replace").strip()
            if len(value) >= 8:
                secrets.add(value)
    for settings in (ROOT / "local-settings.json",):
        if settings.is_file():
            try:
                payload = json.loads(settings.read_text(encoding="utf-8"))
            except ValueError:
                continue
            stack = [payload]
            while stack:
                node = stack.pop()
                if isinstance(node, dict):
                    for key, value in node.items():
                        if SECRET_VALUE_KEYS.search(str(key)) and isinstance(value, str) \
                                and len(value) >= 8:
                            secrets.add(value)
                        stack.append(value)
                elif isinstance(node, list):
                    stack.extend(node)
    return secrets


def scan_text(text, secrets):
    """Return the reasons this text may not be published, or [] if it is clean."""
    reasons = []
    for secret in secrets:
        if secret in text:
            reasons.append("contains a local credential value")
    for pattern, label in CREDENTIAL_PATTERNS:
        if pattern.search(text):
            reasons.append("matches %s" % label)
    for line in text.splitlines():
        key = re.search(r'"([A-Za-z0-9_.-]{2,40})"\s*:', line)
        if key and SECRET_VALUE_KEYS.search(key.group(1)) and LONG_HEX.search(line):
            reasons.append("secret-shaped key with a long opaque value: %r" % key.group(1))
    return reasons


def relativize(text):
    text = text.replace(str(ROOT), ".").replace(ROOT.as_posix(), ".")
    # ...and the JSON-escaped spelling of the same root, which is what actually
    # appears inside a JSON artifact ("D:\\Repos\\SecureNotes\\eval-results"). Without
    # this the drive rule below leaves "./Repos\\SecureNotes\\…" behind: valid, but it
    # still names this machine's folder layout in shipped evidence.
    text = text.replace(str(ROOT).replace("\\", "\\\\"), ".")
    # Consume the WHOLE separator run after a drive letter. In a JSON artifact the
    # separators are escaped ("D:\\Repos\\…"), and swallowing only the first
    # backslash left ".\Repos…" behind — an invalid \escape that made the JSON
    # unparseable. Observed 2026-11-30: the tracked copy of
    # eval-results/merged-summary.json could not be read by tools/build_eval_suite.py
    # in a clean clone, i.e. the scrubber had silently corrupted shipped evidence.
    #
    # The lookbehind is load-bearing too: without it [A-Za-z]: also matches the "s:"
    # inside "https://", and 13 exported artifacts shipped with provenance URLs
    # mangled to "http./en.wikipedia.org/…" (seen 2026-11-30 by diffing a clean
    # clone's rebuild against the live tree: the live tree reads the RAW run folders,
    # so only the exported copies were wrong, which is exactly the set a grader
    # reads). A drive letter is preceded by a quote, space or separator - never by
    # another letter.
    text = re.sub(r"(?<![A-Za-z])[A-Za-z]:[\\/]+(?:[Uu]sers[\\/]+\w+[\\/]+)?", "./", text)
    return text


# enough of the RFC 3986 host+path charset to capture a whole URL in prose or JSON
URL_RE = re.compile(r"https?://[A-Za-z0-9._~:/?#@!$&'*+,;=%()-]*")


def scrub(path, text, secrets, manifest):
    """Relativize, then prove the scrub did not break the file's own format.

    A text-level path rewrite is dangerous precisely on JSON, where separators are
    escaped: the drive rule once consumed only the FIRST escaped separator after the
    drive letter, leaving one dangling backslash in front of "Repos", so the tracked
    copy of `eval-results/merged-summary.json` shipped unparseable (observed
    2026-11-30, when `tools/build_eval_suite.py` read it in a clean clone and
    crashed). It also matched a URL scheme and rewrote `https://en.wikipedia.org/…`
    into `http./en.wikipedia.org/…`. Evidence that cannot be read, or that names a
    URL the run never used, is not evidence — so a scrub that invalidates JSON or
    changes any URL is refused here and recorded in the manifest instead of written.
    """
    out = relativize(text)
    try:
        relative = path.relative_to(ROOT).as_posix()
    except ValueError:
        relative = path.as_posix()   # a test may hand us a temp path
    still = set(URL_RE.findall(out))
    gone = sorted({u for u in URL_RE.findall(text) if u not in still})
    if gone:
        manifest["refused"].append({
            "path": relative,
            "reasons": ["scrub rewrote %d URL(s), e.g. %s" % (len(gone), gone[0])]})
        return None
    if path.suffix == ".json":
        try:
            json.loads(text)
        except ValueError as exc:
            manifest["refused"].append({"path": relative,
                                        "reasons": ["source JSON does not parse (%s)" % exc]})
            return None
        try:
            json.loads(out)
        except ValueError as exc:
            manifest["refused"].append({"path": relative,
                                        "reasons": ["scrub broke JSON validity (%s)" % exc]})
            return None
    return out


def is_probably_binary(path):
    with path.open("rb") as handle:
        chunk = handle.read(4096)
    return b"\x00" in chunk


def collect_sources(only):
    folders = []
    for pattern in SOURCE_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if not path.is_dir():
                continue
            # suite-name filter: demo-pa3-inj-<stamp> -> tokens {demo,pa3,inj}
            if only and not (set(path.name.split("-")) & only):
                continue
            folders.append(path)
    return folders


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", default="", help="suite tags to include (e.g. inj sem ctx)")
    parser.add_argument("--check", action="store_true", help="scan and report, write nothing")
    args = parser.parse_args()
    only = {tag.strip().lower() for tag in args.only.split() if tag.strip()}

    secrets = load_local_secrets()
    sources = collect_sources(only)
    if not sources:
        raise SystemExit("no run folders found (looked for %s)" % ", ".join(SOURCE_GLOBS))

    manifest = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "tool": "tools/export_submission_evidence.py",
                "written": [], "refused": [], "skipped": []}
    rows = []
    staged = {}
    for folder in sources:
        for path in sorted(folder.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(ROOT).as_posix()
            if set(path.parts) & SKIP_PARTS:
                continue          # the orchestrator's own duplicate state copies
            name = path.name
            if not any(needle in name for needle in KEEP_NAMES):
                manifest["skipped"].append({"path": relative,
                                            "reason": "not an evidence summary artifact"})
                continue
            if path.stat().st_size > MAX_FILE_BYTES:
                manifest["skipped"].append({"path": relative,
                                            "reason": "larger than %d bytes" % MAX_FILE_BYTES})
                continue
            if is_probably_binary(path):
                manifest["skipped"].append({"path": relative,
                                            "reason": "binary file (never published)"})
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            reasons = scan_text(text, secrets)
            if reasons:
                manifest["refused"].append({"path": path.relative_to(ROOT).as_posix(),
                                            "reasons": sorted(set(reasons))})
                continue
            # repo-RELATIVE target: an absolute one silently survives `ROOT / target`
            # (it just resets), so files landed in the right place while every link
            # in INDEX.md and the manifest recorded this machine path instead
            target = "evidence/" + path.relative_to(ROOT).as_posix()
            clean = scrub(path, text, secrets, manifest)
            if clean is None:
                continue          # refused by scrub(); nothing written for it
            staged[target] = clean
            rows.append((target, path, folder))

    gate_rows = []
    for pattern in LOOSE_FILE_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if not path.is_file():
                continue
            relative = path.relative_to(ROOT).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            counts = TEST_COUNT.findall(text)
            if path.suffix == ".log" and not counts:
                manifest["skipped"].append({
                    "path": relative,
                    "reason": "recorded log has no 'Ran N tests' / OK / FAILED line "
                              "(%d bytes) - exporting it would look like evidence and "
                              "prove nothing" % path.stat().st_size})
                continue
            if path.stat().st_size > MAX_FILE_BYTES:
                manifest["skipped"].append({"path": relative,
                                            "reason": "larger than %d bytes" % MAX_FILE_BYTES})
                continue
            reasons = scan_text(text, secrets)
            if reasons:
                manifest["refused"].append({"path": relative,
                                            "reasons": sorted(set(reasons))})
                continue
            target = "evidence/" + relative
            clean = scrub(path, text, secrets, manifest)
            if clean is None:
                continue          # refused by scrub(); nothing written for it
            staged[target] = clean
            recorded = (" ".join(counts[-2:]) if counts else
                        "%d recorded benchmark rows" % len(
                            json.loads(text).get("rows", [])))
            gate_rows.append((target, relative, recorded))

    if args.check:
        print("scanned %d run folders + loose logs; exportable %d; refused %d; skipped %d"
              % (len(sources), len(staged), len(manifest["refused"]), len(manifest["skipped"])))
        for entry in manifest["refused"]:
            print("REFUSED %s: %s" % (entry["path"], "; ".join(entry["reasons"])))
        return

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    previous = EVIDENCE / ".export-manifest.json"
    if previous.is_file():
        for entry in json.loads(previous.read_text(encoding="utf-8")).get("written", []):
            stale = ROOT / entry.get("target", "")
            if stale.is_file() and EVIDENCE in stale.parents:
                stale.unlink()
    for target, text in sorted(staged.items()):
        out = ROOT / target
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        manifest["written"].append({"target": target})

    index = ["# evidence/ — PA3 failure and behavior evidence (generated)", "",
             "Generated by `tools/export_submission_evidence.py`; do not edit by hand. Every "
             "row is a run that actually happened on this machine. `observed` means the "
             "failure occurred in normal operation; `injected` means it was deliberately "
             "caused for this report, with the exact change recorded in the row. Baseline "
             "folders come from an earlier revision and are never presented as final-tree "
             "results. All recordings referenced here are the synthetic fixtures declared in "
             "`tools/run_p3_scenarios.py`; no private transcript, audio, model weight, "
             "virtual environment or credential is in this tree.", "",
             "| artifact (run folder) | scenario | injected | model | checks | revision |",
             "| --- | --- | --- | --- | --- | --- |"]
    for target, source, folder in rows:
        if not target.endswith("scenario-summary.json"):
            continue
        try:
            payload = json.loads(staged[target])
        except ValueError:
            continue
        for row in payload.get("rows", []):
            checks = row.get("checks") or {}
            # cells assembled as a list, not a format string: a hand-counted
            # %s/%d pattern silently shifts every column after the mistake, and
            # the first run of this tool shipped exactly that (6 headers, 7 specs)
            cells = ["[%s](%s)" % (folder.name, target.replace("evidence/", "")),
                     str(row.get("scenario")),
                     "injected" if row.get("injected_failure") else "observed",
                     "real" if row.get("real_inference") else (
                         "none" if "model_involved" in row and not row["model_involved"]
                         else "n/a"),
                     "%d/%d" % (sum(1 for ok in checks.values() if ok), len(checks)),
                     str(row.get("code_revision") or payload.get("code_revision")
                         or "not recorded in this artifact")]
            assert len(cells) == 6, ("INDEX column count", cells)
            index.append("| " + " | ".join(cells) + " |")
    index += ["", "## Recorded suite logs (raw stdout/exit lines, not summaries)", "",
              "| log | recorded result |", "| --- | --- |"]
    index += ["| [%s](%s) | %s |" % (Path(relative).name, target.replace("evidence/", ""),
                                     recorded.replace("|", "/"))
              for target, relative, recorded in gate_rows] or ["| none | none |"]
    index += ["", "A log with no `Ran N tests` line is not exported at all (see the export "
                  "manifest `skipped` list): several early ones are 27 bytes and record "
                  "nothing, so shipping them would be worse than shipping nothing.", ""]
    index += ["", "## Refused (credential-shaped content found; nothing was copied)", ""]
    index += ["* `%s` — %s" % (entry["path"], "; ".join(entry["reasons"]))
              for entry in manifest["refused"]] or ["* none"]
    (EVIDENCE / "INDEX.md").write_text("\n".join(index) + "\n", encoding="utf-8")
    manifest["written"].append({"target": "evidence/INDEX.md"})
    (EVIDENCE / ".export-manifest.json").write_text(json.dumps(manifest, indent=2),
                                                    encoding="utf-8")
    print("exported %d artifacts into evidence/ (%d refused, %d skipped)"
          % (len(manifest["written"]), len(manifest["refused"]), len(manifest["skipped"])))
    if manifest["refused"]:
        print("REFUSED - fix before committing:")
        for entry in manifest["refused"]:
            print("  %s: %s" % (entry["path"], "; ".join(entry["reasons"])))


if __name__ == "__main__":
    main()
