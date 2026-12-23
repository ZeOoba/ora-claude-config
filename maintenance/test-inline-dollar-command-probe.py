"""Tests for inline-dollar-command-probe.py. stdlib unittest + __main__ only (zero-tests rule).

Run: python maintenance/test-inline-dollar-command-probe.py
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "inline_dollar_probe", os.path.join(HERE, "inline-dollar-command-probe.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def kinds(text):
    return [f.kind for f in probe.scan_text(text)]


class ScanText(unittest.TestCase):
    # --- the 2026-12-10 founding shape ---
    def test_env_assign_then_command_inline_span(self):
        t = "3. Run `$env:ORA_NO_SYNTHETIC_SEED='1'; npm run extract; exit $LASTEXITCODE` now.\n"
        self.assertIn("ENV_ASSIGN", kinds(t))
        self.assertIn("EXIT_LASTEXITCODE", kinds(t))

    def test_env_assign_with_spaces(self):
        self.assertEqual(["ENV_ASSIGN"], kinds("x `$env:Path = 'C:\\T;' + $env:Path` y\n"))

    def test_nested_command_double_quoted(self):
        t = "`powershell.exe -NoProfile -Command \"Set-Location x; $c=1\"`\n"
        self.assertIn("NESTED_COMMAND", kinds(t))

    def test_nested_command_single_quoted_is_safe(self):
        # single quotes: no outer-shell expansion in bash or PowerShell
        self.assertEqual([], kinds("`powershell -Command 'Get-Item $HOME'`\n"))

    def test_fenced_block_lines_are_scanned(self):
        t = "```powershell\n$env:FOO='1'\nnpm test\nexit $LASTEXITCODE\n```\n"
        self.assertEqual(["ENV_ASSIGN", "EXIT_LASTEXITCODE"], kinds(t))

    # --- must NOT flag ---
    def test_prose_mentions_are_not_commands(self):
        for t in ["read `$LASTEXITCODE` after", "use `$null`", "`$_` in the loop",
                  "teardown `$wb.Close($success)`", "`$wb.AutoSaveOn = $false`",
                  "`finally { $wb.Close($true) }`"]:
            self.assertEqual([], kinds(t + "\n"), t)

    def test_file_invocation_is_safe(self):
        t = '`powershell.exe -NoProfile -File "C:\\x\\run.ps1" -Mode extract -Log "C:\\l.log"`\n'
        self.assertEqual([], kinds(t))

    def test_bash_command_substitution_not_flagged(self):
        self.assertEqual([], kinds("`ID=$(python x.py --note \"why\")`\n"))

    def test_changelog_section_skipped(self):
        t = ("# Task\nok\n\n## Changelog\n\nv2.2 replaced `$env:X='1'; npm run a; exit $LASTEXITCODE`.\n")
        self.assertEqual([], kinds(t))

    def test_description_history_section_skipped(self):
        t = "## Description history\n`$env:X='1'; a`\n## Steps\n`$env:Y='1'; b`\n"
        f = probe.scan_text(t)
        self.assertEqual(1, len(f))
        self.assertEqual(4, f[0].line)

    def test_frontmatter_skipped(self):
        t = "---\nname: x\ndescription: runs `$env:X='1'; a`\n---\nbody\n"
        self.assertEqual([], kinds(t))

    def test_line_numbers_are_1_based(self):
        f = probe.scan_text("a\nb\n`exit $LASTEXITCODE`\n")
        self.assertEqual(3, f[0].line)

    def test_one_finding_per_kind_per_span(self):
        t = "`$env:A='1'; $env:B='2'; x`\n"
        self.assertEqual(["ENV_ASSIGN"], kinds(t))


class ReviewDefects(unittest.TestCase):
    """2026-12-11 adversarial review: each test below failed against v1."""

    # defect 1: plain indented run lines (17 CC tasks write run lines this way)
    def test_plain_indented_run_line(self):
        t = "STEP 1 — run:\n  $env:X='1'; npm run a; exit $LASTEXITCODE\n"
        self.assertEqual(["ENV_ASSIGN", "EXIT_LASTEXITCODE"], kinds(t))

    def test_plain_line_and_span_not_double_counted(self):
        self.assertEqual(["ENV_ASSIGN"], kinds("run `$env:X='1'; a` then\n"))

    # defect 2: section skip
    def test_description_history_ended_by_step_line(self):
        t = "## Description history\nold `$env:A='1'; a`\nSTEP 1 — run `$env:B='1'; b`\n"
        f = probe.scan_text(t)
        self.assertEqual([3], [x.line for x in f])

    def test_description_history_ended_by_bold_step(self):
        t = "## Description history\nold\n**STEP 2** run `$env:B='1'; b`\n"
        self.assertEqual(["ENV_ASSIGN"], kinds(t))

    def test_description_history_ended_by_rule(self):
        t = "## Description history\nold\n---\nrun `$env:B='1'; b`\n"
        self.assertEqual(["ENV_ASSIGN"], kinds(t))

    def test_heading_merely_mentioning_changelog_not_skipped(self):
        t = "## STEP 4 - write the changelog entry\nrun `$env:B='1'; b`\n"
        self.assertEqual(["ENV_ASSIGN"], kinds(t))

    def test_h1_changelog_ends_at_ordinary_h2(self):
        t = "# Changelog\nv1 `$env:A='1'; a`\n## Steps\nrun `$env:B='1'; b`\n"
        self.assertEqual([4], [x.line for x in probe.scan_text(t)])

    def test_changelog_version_subheadings_stay_skipped(self):
        t = "## Changelog\n### v2.1 2026-12-01\n`$env:A='1'; a`\n### 2026-11-12\n`$env:B='1'; b`\n"
        self.assertEqual([], kinds(t))

    # defect 3: $LASTEXITCODE read in a run line, not only `exit $LASTEXITCODE`
    def test_lastexitcode_read_forms(self):
        for t in ['Write-Output ("DONE_EXITCODE=" + $LASTEXITCODE)',
                  "if ($LASTEXITCODE -ne 0) { throw }",
                  "$c = $LASTEXITCODE",
                  "$host.SetShouldExit($LASTEXITCODE)"]:
            self.assertEqual(["LASTEXITCODE_READ"], kinds("```\n" + t + "\n```\n"), t)

    def test_exit_paren_and_brace_forms(self):
        self.assertEqual(["EXIT_LASTEXITCODE"], kinds("`exit($LASTEXITCODE)`\n"))
        self.assertEqual(["EXIT_LASTEXITCODE"], kinds("`exit ${LASTEXITCODE}`\n"))

    def test_bare_token_span_still_prose(self):
        self.assertEqual([], kinds("read `$LASTEXITCODE` after the run\n"))

    # defect 4: env assignment variants
    def test_env_assign_variants(self):
        for t in ["`$Env:ORA_X='1'; a`", "`$ENV:ORA_X='1'; a`", "`${env:ORA_X}='1'; a`",
                  "`$env:Path += ';C:/x'`", "`$env:Path -= 'x'`"]:
            self.assertEqual(["ENV_ASSIGN"], kinds(t + "\n"), t)

    def test_env_comparison_not_assignment(self):
        self.assertEqual([], kinds("`if ($env:X -eq '1') {}`\n"))

    # defect 5: couldn't-look must never be exit 0
    def test_unclosed_frontmatter_raises(self):
        with self.assertRaises(ValueError):
            probe.scan_text("---\nname: x\nbody `$env:X='1'; a`\n")

    def test_bom_before_frontmatter(self):
        t = "\ufeff---\ndescription: `$env:X='1'; a`\n---\nbody\n"
        self.assertEqual([], kinds(t))

    # defect 7: NESTED_COMMAND bounds
    def test_nested_command_does_not_span_commands(self):
        self.assertEqual([], kinds("`pwsh -File a.ps1; git commit -c \"$msg\"`\n"))

    def test_nested_command_escaped_inner_quotes(self):
        t = '`powershell -Command "Write-Host \\"hi\\" $x"`\n'
        self.assertEqual(["NESTED_COMMAND"], kinds(t))

    # defect 8: 4-backtick fence containing a 3-backtick line
    def test_long_fence(self):
        t = "````md\n```\n$env:X='1'; a\n```\n````\nrun `$env:Y='1'; b`\n"
        self.assertEqual([3, 6], [x.line for x in probe.scan_text(t)])


class FleetScan(unittest.TestCase):
    def _fleet(self, root, tasks):
        for tid, body in tasks.items():
            os.makedirs(os.path.join(root, tid), exist_ok=True)
            with open(os.path.join(root, tid, "SKILL.md"), "w", encoding="utf-8") as fh:
                fh.write(body)

    def test_cc_finding_is_action_lams_is_info_ack_is_ack(self):
        with tempfile.TemporaryDirectory() as cc, tempfile.TemporaryDirectory() as lams, \
                tempfile.TemporaryDirectory() as tmp:
            bad = "Run `$env:X='1'; npm run a; exit $LASTEXITCODE`\n"
            self._fleet(cc, {"t-cc": bad, "t-acked": "`$env:Q='1'; z`\n", "t-clean": "fine\n"})
            self._fleet(cc, {"_archive_old": bad, "_shared": bad})
            self._fleet(lams, {"t-lams": bad})
            ack = os.path.join(tmp, "ack.json")
            with open(ack, "w", encoding="utf-8") as fh:
                json.dump([{"task_id": "t-acked", "kind": "ENV_ASSIGN", "match": "$env:Q='1'; z",
                            "acknowledged": "2026-12-11", "reason": "test"}], fh)
            res = probe.scan_fleets(cc, lams, ack)
            self.assertEqual({("t-cc", "ENV_ASSIGN"), ("t-cc", "EXIT_LASTEXITCODE")},
                             {(f.task, f.kind) for f in res.action})
            self.assertEqual({"t-lams"}, {f.task for f in res.info})
            self.assertEqual({"t-acked"}, {f.task for f in res.acked})
            self.assertNotIn("_archive_old", {f.task for f in res.action + res.info})
            self.assertEqual(1, res.exit_code)

    def test_clean_fleet_exit_0(self):
        with tempfile.TemporaryDirectory() as cc, tempfile.TemporaryDirectory() as lams:
            self._fleet(cc, {"a": "ok\n"})
            res = probe.scan_fleets(cc, lams, os.path.join(cc, "missing-ack.json"))
            self.assertEqual(0, res.exit_code)
            self.assertEqual(1, res.scanned_cc)

    def test_missing_cc_root_is_couldnt_look_exit_2(self):
        with tempfile.TemporaryDirectory() as lams:
            res = probe.scan_fleets(os.path.join(lams, "nope"), lams, "x.json")
            self.assertEqual(2, res.exit_code)

    def test_zero_cc_files_is_couldnt_look_exit_2(self):
        with tempfile.TemporaryDirectory() as cc, tempfile.TemporaryDirectory() as lams:
            self.assertEqual(2, probe.scan_fleets(cc, lams, "x.json").exit_code)

    def test_corrupt_ack_file_is_exit_2(self):
        with tempfile.TemporaryDirectory() as cc, tempfile.TemporaryDirectory() as lams:
            self._fleet(cc, {"a": "ok\n"})
            ack = os.path.join(cc, "ack.json")
            with open(ack, "w") as fh:
                fh.write("{not json")
            self.assertEqual(2, probe.scan_fleets(cc, lams, ack).exit_code)

    def test_non_object_ack_entry_is_exit_2(self):
        with tempfile.TemporaryDirectory() as cc, tempfile.TemporaryDirectory() as lams:
            self._fleet(cc, {"a": "ok\n"})
            ack = os.path.join(cc, "ack.json")
            with open(ack, "w") as fh:
                fh.write('["oops"]')
            self.assertEqual(2, probe.scan_fleets(cc, lams, ack).exit_code)

    def test_bom_ack_file_reads(self):
        with tempfile.TemporaryDirectory() as cc, tempfile.TemporaryDirectory() as lams:
            self._fleet(cc, {"a": "ok\n"})
            ack = os.path.join(cc, "ack.json")
            with open(ack, "w", encoding="utf-8-sig") as fh:
                fh.write("[]")
            self.assertEqual(0, probe.scan_fleets(cc, lams, ack).exit_code)

    def test_unclosed_frontmatter_cc_is_exit_2(self):
        with tempfile.TemporaryDirectory() as cc, tempfile.TemporaryDirectory() as lams:
            self._fleet(cc, {"a": "---\nname: a\n`$env:X='1'; a`\n"})
            self.assertEqual(2, probe.scan_fleets(cc, lams, "x.json").exit_code)

    def test_unreadable_lams_file_is_info_not_error(self):
        with tempfile.TemporaryDirectory() as cc, tempfile.TemporaryDirectory() as lams:
            self._fleet(cc, {"a": "ok\n"})
            os.makedirs(os.path.join(lams, "b"))
            with open(os.path.join(lams, "b", "SKILL.md"), "wb") as fh:
                fh.write(b"\xff\xfe\x00bad \x81\x8d")
            res = probe.scan_fleets(cc, lams, "x.json")
            self.assertEqual(0, res.exit_code)
            self.assertEqual(1, len(res.lams_unverifiable))

    def test_missing_lams_root_is_not_an_error(self):
        # LAMS fleet is deliberately dark (2026-10-30); its folder may be unsynced.
        with tempfile.TemporaryDirectory() as cc:
            self._fleet(cc, {"a": "ok\n"})
            res = probe.scan_fleets(cc, os.path.join(cc, "no-lams"), "x.json")
            self.assertEqual(0, res.exit_code)


if __name__ == "__main__":
    unittest.main(verbosity=1)
