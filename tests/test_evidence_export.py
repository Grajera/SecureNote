"""Submission tooling: the evidence exporter's scrubber must not damage evidence.

Why these tests exist (both defects are SEEN, 2026-11-30, and both shipped into
the tracked `evidence/` tree before being caught):

  1. the drive-letter path rule consumed only the FIRST escaped separator in a
     JSON string, turning "D:\\\\Repos\\\\…" into a form with a dangling backslash, so
     `evidence/eval-results/merged-summary.json` was unparseable — a clean clone's
     `tools/build_eval_suite.py` crashed on it;
  2. the same rule matched the `s:` inside `https://`, so 13 exported artifacts
     recorded provenance URLs as `http./en.wikipedia.org/…`. The live tree reads
     the RAW run folders, so only the exported copies — the ones a grader opens —
     were wrong.

A tool that rewrites text with regexes has to prove the rewrite was harmless.
These tests pin that proof, not just the current rule.

  RelativizeTests       path forms scrub correctly and stay parseable
  UrlIntegrityTests     no URL survives a scrub changed, whatever the scrubber does
  ScrubRefusalTests     a broken input is refused and recorded, never written
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import export_submission_evidence as exp  # noqa: E402  (tool module, not a package)


def new_manifest():
    return {"written": [], "skipped": [], "refused": []}


class RelativizeTests(unittest.TestCase):
    def test_windows_drive_path_in_json_stays_valid_and_repo_relative(self):
        # exactly the shape that shipped unparseable once
        original = {"run_a": str(ROOT / "eval-results" / "bench-full" / "results.json")}
        text = json.dumps(original, indent=2)
        scrubbed = exp.relativize(text)
        data = json.loads(scrubbed)                      # would raise: invalid \escape
        self.assertTrue(data["run_a"].startswith("."), data["run_a"])
        self.assertNotIn("Repos", data["run_a"], data["run_a"])

    def test_user_home_path_is_scrubbed(self):
        text = json.dumps({"log": r"C:\Users\someone\AppData\Local\pkg\x.py"})
        data = json.loads(exp.relativize(text))
        self.assertNotIn("Users", data["log"], data["log"])
        self.assertTrue(data["log"].startswith("."), data["log"])

    def test_posix_home_path_is_not_scrubbed_yet__documented_gap(self):
        """Stated so the gap is visible, not so it looks handled.

        Checked 2026-11-30: no `/home/…` or `/Users/…` path appears anywhere in the
        tracked `evidence/` tree (this project's evidence was written on Windows), so
        no posix rule is added on speculation. If a Linux run ever exports evidence,
        this test is the thing that says "the rule is missing here".
        """
        text = json.dumps({"p": "/home/someone/project/eval-results/x.json"})
        data = json.loads(exp.relativize(text))
        self.assertEqual("/home/someone/project/eval-results/x.json", data["p"])

    def test_markdown_and_log_text_are_scrubbed(self):
        text = "wrote %s\\eval-results\\merged-summary.json" % str(ROOT)
        out = exp.relativize(text)
        self.assertNotIn(str(ROOT), out)


class UrlIntegrityTests(unittest.TestCase):
    """The lookbehind in the drive rule is load-bearing; this is what catches a
    regression even if someone rewrites the rule from scratch."""

    URLS = [
        "https://en.wikipedia.org/wiki/Discounting",
        "https://en.wikipedia.org/wiki/Discount_factor#Definitions",
        "http://setuptools.pypa.io/en/latest/pkg_resources.html.",
    ]

    def test_urls_survive_verbatim(self):
        text = json.dumps({"board": [{"url": u} for u in self.URLS]})
        data = json.loads(exp.relativize(text))
        for expected, row in zip(self.URLS, data["board"]):
            self.assertEqual(expected, row["url"], row["url"])

    def test_a_mangling_scrubber_is_refused_not_written(self):
        """Force the guard: replace the scrubber with one that damages a URL."""
        real = exp.relativize
        exp.relativize = lambda text: text.replace("https:/", "http./")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "board.json"
                path.write_text(json.dumps({"url": self.URLS[0]}), encoding="utf-8")
                manifest = new_manifest()
                out = exp.scrub(path, path.read_text(encoding="utf-8"), set(), manifest)
        finally:
            exp.relativize = real
        self.assertIsNone(out, "a URL-damaging scrub must not return content")
        self.assertEqual(1, len(manifest["refused"]), manifest)
        self.assertIn("scrub rewrote", manifest["refused"][0]["reasons"][0])

    def test_urls_survive_inside_log_prose(self):
        text = ("WARNING pkg_resources: C:\\Users\\someone\\x.py; see "
                "http://setuptools.pypa.io/en/latest/pkg_resources.html.")
        out = exp.relativize(text)
        self.assertIn("http://setuptools.pypa.io/en/latest/pkg_resources.html", out, out)
        self.assertNotIn("http./", out, out)


class ScrubRefusalTests(unittest.TestCase):
    def test_unparseable_source_json_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text('{"a": [1, 2, ', encoding="utf-8")
            manifest = new_manifest()
            out = exp.scrub(path, path.read_text(encoding="utf-8"), set(), manifest)
        self.assertIsNone(out)
        self.assertIn("source JSON does not parse", manifest["refused"][0]["reasons"][0],
                      manifest["refused"])

    def test_clean_non_json_text_is_returned_unchanged_in_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.log"
            path.write_text("Ran 267 tests in 41.2s\nOK\n", encoding="utf-8")
            manifest = new_manifest()
            out = exp.scrub(path, path.read_text(encoding="utf-8"), set(), manifest)
        self.assertIn("Ran 267 tests", out)
        self.assertEqual([], manifest["refused"], manifest["refused"])


if __name__ == "__main__":
    unittest.main()
