"""Tests for notion_fallback.py. Run: python scheduled-tasks/_shared/test_notion_fallback.py"""
import csv
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).with_name("notion_fallback.py")


def module():
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import notion_fallback
    finally:
        sys.path.pop(0)
    return notion_fallback


class NotionFallbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.out = self.work / "outputs" / "notion-fallback"
        (self.work / "outputs").mkdir()

    def run_cli(self, *args):
        env = dict(os.environ, NOTION_FALLBACK_DIR=str(self.out), PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), *args], env=env,
                              capture_output=True, text=True, encoding="utf-8")

    def body(self, text="# Title\n\nLine with **bold**.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n- item\n"):
        p = self.work / "body.md"
        p.write_text(text, encoding="utf-8")
        return str(p)

    def publish(self, *extra, topic="Daily-Brief", date="2027-01-04", body=None):
        return self.run_cli("publish", "--topic", topic, "--date", date,
                            "--body-file", body or self.body(), *extra)

    def test_publish_writes_named_docx_with_content(self):
        r = self.publish()
        self.assertEqual(r.returncode, 0, r.stderr)
        path = self.out / "2027-01-04_Daily-Brief_Report_v01.docx"
        self.assertIn(str(path), r.stdout)
        import docx
        doc = docx.Document(str(path))
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("Line with bold.", text)
        self.assertEqual(doc.tables[0].rows[1].cells[1].text, "2")

    def test_dash_only_data_row_is_kept(self):
        r = self.publish(body=self.body("| A | B |\n|:--|--:|\n| - | - |\n| 1 | 2 |\n"))
        self.assertEqual(r.returncode, 0, r.stderr)
        import docx
        table = docx.Document(str(self.out / "2027-01-04_Daily-Brief_Report_v01.docx")).tables[0]
        self.assertEqual([[c.text for c in row.cells] for row in table.rows],
                         [["A", "B"], ["-", "-"], ["1", "2"]])

    def add(self, row):
        p = self.work / "row.json"
        p.write_text(json.dumps(row), encoding="utf-8")
        return self.run_cli("row", "--log", "run-log", "--row-file", str(p))

    def test_oversized_note_does_not_break_the_log(self):
        self.assertEqual(self.add({"Date": "2027-01-04", "Task": "a", "Note": "x" * 200_000}).returncode, 0)
        self.assertEqual(self.add({"Date": "2027-01-04", "Task": "b"}).returncode, 0)

    def test_reserved_column_name_is_refused(self):
        self.assertEqual(self.add({"Date": "2027-01-04", "Task": "a", "_extra": "1"}).returncode, 2)

    def test_latest_ignores_a_stray_file_name(self):
        self.publish(date="2027-01-04")
        (self.out / "(Copy of X.docx").write_text("x", encoding="utf-8")
        r = self.run_cli("latest", "--topic", "Daily-Brief", "--before", "2027-01-11")
        self.assertEqual(r.returncode, 0, r.stderr)

    def in_process(self, payload=b"new", new_version=False):
        with mock.patch.dict(os.environ, NOTION_FALLBACK_DIR=str(self.out)):
            return module().write_new("T", "2027-01-04", "csv", payload, new_version)

    def test_locked_temp_file_does_not_report_failure(self):
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("held")):
            self.assertEqual(self.in_process(), 0)

    def test_race_never_clobbers_and_new_version_takes_the_next_number(self):
        self.in_process(b"first")
        first = self.out / "2027-01-04_T_Data_v01.csv"
        real = module().versions
        with mock.patch.object(module(), "versions", return_value=[]):
            self.assertEqual(self.in_process(b"second"), 10)
        with mock.patch.object(module(), "versions", side_effect=[[], real(self.out, "T", "2027-01-04", "csv")]):
            self.assertEqual(self.in_process(b"second", new_version=True), 0)
        self.assertEqual(first.read_bytes(), b"first")
        self.assertEqual((self.out / "2027-01-04_T_Data_v02.csv").read_bytes(), b"second")

    def test_impossible_or_non_iso_date_is_refused(self):
        self.assertEqual(self.publish(date="2027-13-45").returncode, 2)
        row = self.work / "row.json"
        for value in ("1/4/2027", "2027-02-30"):
            row.write_text(json.dumps({"Snapshot Date": value}), encoding="utf-8")
            r = self.run_cli("row", "--log", "rate-history", "--row-file", str(row))
            self.assertEqual(r.returncode, 2, value)

    def test_padded_date_is_the_same_row(self):
        row = self.work / "row.json"
        codes = []
        for value in ("2027-01-04", " 2027-01-04 "):
            row.write_text(json.dumps({"Snapshot Date": value}), encoding="utf-8")
            codes.append(self.run_cli("row", "--log", "rate-history", "--row-file", str(row)).returncode)
        self.assertEqual(codes, [0, 10])

    def test_lock_release_leaves_a_lock_another_writer_took_over(self):
        lock = self.work / "a.lock"
        with module().Lock(lock):
            lock.write_text("someone-else", encoding="ascii")
        self.assertEqual(lock.read_text(encoding="ascii"), "someone-else")

    def test_lock_release_failure_does_not_raise(self):
        lock = self.work / "a.lock"
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("held")):
            with module().Lock(lock):
                pass

    def test_stale_lock_is_taken_over_and_released(self):
        lock = self.work / "a.lock"
        lock.write_text("dead", encoding="ascii")
        os.utime(lock, (1, 1))
        with module().Lock(lock, wait=2):
            pass
        self.assertEqual(list(self.work.glob("a.lock*")), [])

    def test_second_publish_is_refused_and_first_file_untouched(self):
        self.publish()
        path = self.out / "2027-01-04_Daily-Brief_Report_v01.docx"
        before = path.read_bytes()
        r = self.publish(body=self.body("other"))
        self.assertEqual(r.returncode, 10)
        self.assertIn(str(path), r.stdout)
        self.assertEqual(path.read_bytes(), before)

    def test_new_version_writes_v02(self):
        self.publish()
        r = self.publish("--new-version")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.out / "2027-01-04_Daily-Brief_Report_v02.docx").exists())

    def test_empty_body_is_an_error_and_writes_nothing(self):
        r = self.publish(body=self.body("  \n"))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(list(self.out.glob("*.docx")), [])

    def test_bad_topic_and_date_are_rejected(self):
        self.assertEqual(self.publish(topic="../x").returncode, 2)
        self.assertEqual(self.publish(date="12/31/2026").returncode, 2)

    def test_missing_outputs_parent_is_an_error_not_a_new_tree(self):
        self.out = self.work / "nope" / "outputs" / "notion-fallback"
        r = self.publish()
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.work / "nope").exists())

    def test_exists(self):
        q = ("exists", "--topic", "Daily-Brief", "--date", "2027-01-04")
        self.assertEqual(self.run_cli(*q).returncode, 1)
        self.publish()
        r = self.run_cli(*q)
        self.assertEqual(r.returncode, 0)
        self.assertIn("v01.docx", r.stdout)

    def test_data_and_latest_before(self):
        src = self.work / "c.csv"
        src.write_text("Entity,Cash\nA,1\n", encoding="utf-8")
        for d in ("2026-12-21", "2026-12-28", "2027-01-04"):
            r = self.run_cli("data", "--topic", "Cash-Position", "--date", d, "--csv-file", str(src))
            self.assertEqual(r.returncode, 0, r.stderr)
        r = self.run_cli("latest", "--topic", "Cash-Position", "--before", "2027-01-04", "--ext", "csv")
        self.assertEqual(r.returncode, 0)
        self.assertIn("2026-12-28_Cash-Position_Data_v01.csv", r.stdout)
        r = self.run_cli("latest", "--topic", "Cash-Position", "--before", "2026-12-21", "--ext", "csv")
        self.assertEqual(r.returncode, 1)

    def rows(self, name):
        with open(self.out / name, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def row(self, log, data, *extra):
        p = self.work / "row.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return self.run_cli("row", "--log", log, "--row-file", str(p), *extra)

    def test_run_log_appends_and_widens_header(self):
        self.assertEqual(self.row("run-log", {"Date": "2027-01-04", "Task": "a"}).returncode, 0)
        self.assertEqual(self.row("run-log", {"Date": "2027-01-04", "Task": "a", "Note": "x, y"}).returncode, 0)
        got = self.rows("run-log.csv")
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["Note"], "")
        self.assertEqual(got[1]["Note"], "x, y")

    def test_rate_history_skips_a_duplicate_snapshot_date(self):
        self.assertEqual(self.row("rate-history", {"Snapshot Date": "2027-01-04", "UST 10Y": 5.0}).returncode, 0)
        self.assertEqual(self.row("rate-history", {"Snapshot Date": "2027-01-04", "UST 10Y": 9.9}).returncode, 10)
        self.assertEqual([r["UST 10Y"] for r in self.rows("rate-history.csv")], ["5.0"])

    def test_rate_history_requires_snapshot_date(self):
        self.assertEqual(self.row("rate-history", {"UST 10Y": 5}).returncode, 2)

    def test_concurrent_appends_lose_nothing(self):
        env = dict(os.environ, NOTION_FALLBACK_DIR=str(self.out))
        procs = []
        for i in range(8):
            p = self.work / f"r{i}.json"
            p.write_text(json.dumps({"Date": "2027-01-04", "Task": f"t{i}"}), encoding="utf-8")
            procs.append(subprocess.Popen([sys.executable, str(SCRIPT), "row", "--log", "run-log",
                                           "--row-file", str(p)], env=env,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
        for pr in procs:
            _, err = pr.communicate(timeout=60)
            self.assertEqual(pr.returncode, 0, err)
        self.assertEqual(len(self.rows("run-log.csv")), 8)


if __name__ == "__main__":
    unittest.main()
