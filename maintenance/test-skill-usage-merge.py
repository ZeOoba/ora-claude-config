#!/usr/bin/env python3
"""Unit tests for skill-usage-merge.py. Synthetic reports and telemetry only."""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import io
import json
import pathlib
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

_HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location(
    "skill_usage_merge", _HERE / "skill-usage-merge.py")
sum_ = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sum_)

# "0├ù" is how PowerShell's Out-File stores the report's multiplication sign.
REPORT = """\ufeffSkills loaded this session

  skill                        source             context  7d tokens   uses  last used
  ora-ci-status                userSettings           ~60          -     0├ù  never
  cleardisk-sessions           userSettings          < 20          -     0├ù  never
  pr-review-toolkit:review-pr  pr-review-toolkit      ~30          -     0├ù  never
  package-and-stage-skill      userSettings          ~110      11.1m     3├ù  115 days
  solo                         userSettings          < 20          -    35├ù  1 day
  setup-cowork                 anthropic-skills         -          -     0×  never
  build                        userSettings          < 20      59.9m   111×  today

  context = this skill's one-line listing in the system prompt, included every turn

2 skills loaded but never used. Each one adds to the system prompt every turn.
"""
USAGE = {
    "anthropic-skills:ora-ci-status": {"usageCount": 20, "lastUsedAt": 1794237911503},
    "package-and-stage-skill": {"usageCount": 11, "lastUsedAt": 1},
    "anthropic-skills:package-and-stage-skill": {"usageCount": 34, "lastUsedAt": 2},
    "solo": {"usageCount": 35, "lastUsedAt": 3},
    "build": {"usageCount": 111, "lastUsedAt": 4},
    "other:review-pr-extra": {"usageCount": 9, "lastUsedAt": 5},
    "zero:cleardisk-sessions": {"usageCount": 0, "lastUsedAt": None},
}


class MergeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)

    def run_main(self, report=REPORT, usage=None, raw_usage=None):
        rep, use = self.dir / "r.txt", self.dir / "u.json"
        rep.write_text(report, encoding="utf-8")
        use.write_text(raw_usage if raw_usage is not None else json.dumps(
            {"skillUsage": USAGE if usage is None else usage}), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = sum_.main(["--report", str(rep), "--usage", str(use)])
        return code, out.getvalue(), err.getvalue()

    def section(self, out, title):
        body = out.split(title, 1)[1]
        return body.split("\n\n", 1)[0]

    def test_parses_every_row_including_dash_context_and_bad_encoding(self):
        rows = sum_.parse_report(REPORT)
        self.assertEqual(len(rows), 7)
        self.assertEqual({r["name"]: r["uses"] for r in rows}["build"], 111)

    def test_use_under_another_prefix_is_not_never_used(self):
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertNotIn("ora-ci-status", self.section(out, "NEVER USED"))
        moved = self.section(out, "USED UNDER ANOTHER NAME")
        self.assertIn("ora-ci-status", moved)
        self.assertIn("20", moved)
        self.assertIn("anthropic-skills:ora-ci-status", moved)

    def test_true_zeros_stay_never_used(self):
        never = self.section(self.run_main()[1], "NEVER USED")
        for name in ("cleardisk-sessions", "pr-review-toolkit:review-pr", "setup-cowork"):
            self.assertIn(name, never)

    def test_nonzero_row_reports_the_merged_total(self):
        higher = self.section(self.run_main()[1], "HIGHER TOTAL")
        self.assertIn("package-and-stage-skill", higher)
        self.assertIn("45", higher)
        self.assertNotIn("solo", higher)

    def test_match_is_the_whole_last_segment_never_a_substring(self):
        merged = sum_.merge_usage(USAGE)
        self.assertNotIn("review-pr", merged)

    def test_a_table_it_cannot_read_fails_loudly(self):
        code, out, err = self.run_main(report="Skills loaded this session\n\nnew layout\n")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("MERGE FAILED", err)

    def test_an_unparsed_row_fails_instead_of_vanishing(self):
        bad = REPORT.replace("  solo      ", "  solo  ???   ")
        code, out, err = self.run_main(report=bad)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("solo", err)

    def test_missing_or_empty_telemetry_fails_loudly(self):
        for kw in ({"usage": {}}, {"raw_usage": "{}"}, {"raw_usage": "not json"}):
            code, out, err = self.run_main(**kw)
            self.assertEqual((code, out), (2, ""), kw)
            self.assertIn("MERGE FAILED", err)

    def test_a_table_cut_off_before_its_closing_blank_line_fails(self):
        cut = REPORT.split("\n\n  context =")[0]
        for text in (cut, cut + "\n"):
            code, out, err = self.run_main(report=text)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("cut off", err)

    def test_telemetry_in_an_unexpected_shape_fails_instead_of_counting_zero(self):
        good = {"usageCount": 1}
        for rec in ({"uses": 9}, {"usageCount": "9"}, {"usageCount": None},
                    {"usageCount": True}, {"usageCount": -1}, 9, None, []):
            code, out, err = self.run_main(usage={"solo": good, "build": rec})
            self.assertEqual((code, out), (2, ""), rec)
            self.assertIn("build", err)
        for raw in ("[]", '{"skillUsage": [1]}', '{"skillUsage": "x"}'):
            code, out, err = self.run_main(raw_usage=raw)
            self.assertEqual((code, out), (2, ""), raw)
            self.assertIn("MERGE FAILED", err)


if __name__ == "__main__":
    unittest.main()
