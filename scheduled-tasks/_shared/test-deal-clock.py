#!/usr/bin/env python3
"""Tests for deal-clock.py -- PSA contract-deadline arithmetic for ora-deal-aging-sla STEP 3f.

Built 2026-12-01. Two October LOIs lapsed unsent and no fleet task computed PSA
contract deadlines (feasibility end, EMD, title objection, closing). STEP 3f has
the model EXTRACT deadline rules from the executed PSA; this script does the
date arithmetic so no deadline is ever computed in prose (the 2026-08-03 ruling:
an aging anchor belongs in a computed field or nowhere).

v2 of these tests (same day) encodes the REFUTE pass's findings: executed is
required, every instrument and the deal folder's PSA/amendment set are hashed
(a newly signed PSA or a new amendment forces re-extraction), one bad deal no
longer blinds the file, roll applies to fixed dates, and input errors exit 3 --
never 2, which is what python itself returns when the script file is missing.

All fixtures are synthetic -- this repo is public (Invariant 3).

Run: python test-deal-clock.py
"""
import datetime as dt
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "deal-clock.py")
_spec = importlib.util.spec_from_file_location("deal_clock", SCRIPT)
dc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dc)

D = dt.date
TODAY = D(2026, 12, 1)  # a Tuesday
TMP = None
PSA = None
PSA_MD5 = None


FOLDER = None
FINGERPRINT = None


def setUpModule():
    global TMP, PSA, PSA_MD5, FOLDER, FINGERPRINT
    TMP = tempfile.mkdtemp()
    FOLDER = os.path.join(TMP, "Synthetic Deal A")
    os.makedirs(FOLDER)
    PSA = os.path.join(FOLDER, "PSA Executed.pdf")
    with open(PSA, "wb") as f:
        f.write(b"synthetic executed psa")
    PSA_MD5 = hashlib.md5(b"synthetic executed psa").hexdigest()
    FINGERPRINT = dc.describe_folder(FOLDER)["folder_fingerprint"]


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def deal(deadlines, executed=True, complete=False, **kw):
    """A deal with valid provenance. complete=True supplies every STANDARD_IDS entry
    (effective_date + closing as rows, the rest declared absent)."""
    items = list(deadlines)
    absent = []
    if complete:
        items += [{"id": "effective_date", "date": "2026-10-01"}, {"id": "closing", "date": "2027-06-01"}]
        have = {it["id"] for it in items}
        absent = [i for i in dc.STANDARD_IDS if i not in have]
    d = {"deal": "Synthetic Deal A", "executed": executed,
         "folder": FOLDER, "folder_fingerprint": FINGERPRINT,
         "instruments": [{"file": PSA, "md5": PSA_MD5}] if executed else [],
         "absent": absent, "deadlines": items}
    d.update(kw)
    return d


def rows(result):
    return {x["id"]: x for x in result["deadlines"]}


def one(item, **kw):
    return rows(dc.compute_deal(deal([item], complete=True, **kw), TODAY))[item["id"]]


class Holidays(unittest.TestCase):
    def test_fixed_and_floating_2026(self):
        h = dc.federal_holidays(2026)
        for day in [D(2026, 1, 1), D(2026, 1, 19), D(2026, 2, 16), D(2026, 5, 25),
                    D(2026, 6, 19), D(2026, 9, 7), D(2026, 10, 12),
                    D(2026, 11, 11), D(2026, 11, 26), D(2026, 12, 25)]:
            self.assertIn(day, h, day)

    def test_saturday_holiday_observed_friday(self):
        self.assertIn(D(2026, 7, 3), dc.federal_holidays(2026))

    def test_sunday_holiday_observed_monday(self):
        self.assertIn(D(2022, 12, 26), dc.federal_holidays(2022))

    def test_new_year_on_saturday_observed_prior_dec_31(self):
        self.assertIn(D(2021, 12, 31), dc.federal_holidays(2021))

    def test_business_day(self):
        self.assertFalse(dc.is_business_day(D(2026, 11, 28)))
        self.assertFalse(dc.is_business_day(D(2026, 11, 26)))
        self.assertTrue(dc.is_business_day(D(2026, 11, 30)))


class Arithmetic(unittest.TestCase):
    def compute(self, items):
        return rows(dc.compute_deal(deal(items, complete=True), TODAY))

    def test_fixed_date(self):
        self.assertEqual(self.compute([{"id": "x", "date": "2026-11-02"}])["x"]["due"], "2026-11-02")

    def test_calendar_days_from_anchor(self):
        r = self.compute([{"id": "e", "date": "2026-11-02"}, {"id": "fe", "anchor": "e", "days": 45}])
        self.assertEqual(r["fe"]["due"], "2026-12-17")

    def test_business_days_skip_weekend_and_thanksgiving(self):
        r = self.compute([{"id": "e", "date": "2026-11-25"},
                          {"id": "emd", "anchor": "e", "days": 3, "day_type": "business"}])
        self.assertEqual(r["emd"]["due"], "2026-12-01")

    def test_negative_business_days(self):
        # Mon 2026-12-07 - 3 business days = Wed 12-02
        r = self.compute([{"id": "c", "date": "2026-12-07"},
                          {"id": "x", "anchor": "c", "days": -3, "day_type": "business"}])
        self.assertEqual(r["x"]["due"], "2026-12-02")

    def test_roll_forward_on_anchor_rule(self):
        r = self.compute([{"id": "e", "date": "2026-11-02"},
                          {"id": "x", "anchor": "e", "days": 26, "roll": "next_business_day"}])
        self.assertEqual(r["x"]["due"], "2026-11-30")
        self.assertTrue(r["x"]["rolled"])

    def test_roll_forward_on_fixed_date(self):
        # Sat 2026-12-26 -> Mon 12-28
        r = self.compute([{"id": "x", "date": "2026-12-26", "roll": "next_business_day"}])
        self.assertEqual(r["x"]["due"], "2026-12-28")
        self.assertTrue(r["x"]["rolled"])

    def test_no_roll_by_default(self):
        r = self.compute([{"id": "e", "date": "2026-11-02"}, {"id": "x", "anchor": "e", "days": 26}])
        self.assertEqual(r["x"]["due"], "2026-11-28")

    def test_chained_anchor_declared_out_of_order(self):
        r = self.compute([{"id": "c2", "anchor": "fe", "days": 30},
                          {"id": "fe", "anchor": "e", "days": 45},
                          {"id": "e", "date": "2026-11-02"}])
        self.assertEqual(r["c2"]["due"], "2027-01-16")

    def test_negative_calendar_days(self):
        r = self.compute([{"id": "c", "date": "2027-01-15"}, {"id": "est", "anchor": "c", "days": -30}])
        self.assertEqual(r["est"]["due"], "2026-12-16")


class Unresolved(unittest.TestCase):
    def compute(self, items):
        return rows(dc.compute_deal(deal(items, complete=True), TODAY))

    def test_missing_anchor_is_unresolved_never_guessed(self):
        t = self.compute([{"id": "title", "anchor": "commitment_received", "days": 10}])["title"]
        self.assertEqual(t["status"], "UNRESOLVED")
        self.assertIsNone(t["due"])
        self.assertIn("commitment_received", t["reason"])

    def test_dependent_of_unresolved_is_unresolved(self):
        r = self.compute([{"id": "a", "anchor": "nope", "days": 1}, {"id": "b", "anchor": "a", "days": 1}])
        self.assertEqual(r["b"]["status"], "UNRESOLVED")

    def test_cycle_is_unresolved(self):
        r = self.compute([{"id": "a", "anchor": "b", "days": 1}, {"id": "b", "anchor": "a", "days": 1}])
        self.assertEqual(r["a"]["status"], "UNRESOLVED")
        self.assertIn("cycle", r["a"]["reason"])

    def test_bad_date_is_unresolved(self):
        self.assertEqual(self.compute([{"id": "x", "date": "11/02/2026"}])["x"]["status"], "UNRESOLVED")

    def test_out_of_range_date_is_unresolved_not_a_crash(self):
        r = self.compute([{"id": "e", "date": "9999-12-30"}, {"id": "x", "anchor": "e", "days": 30}])
        self.assertEqual(r["x"]["status"], "UNRESOLVED")


class Status(unittest.TestCase):
    def test_overdue(self):
        s = one({"id": "x", "date": "2026-11-30"})
        self.assertEqual(s["status"], "OVERDUE")
        self.assertEqual(s["days_remaining"], -1)

    def test_due_today_is_due_soon(self):
        self.assertEqual(one({"id": "x", "date": "2026-12-01"})["status"], "DUE_SOON")

    def test_due_soon_boundary_five_business_days(self):
        self.assertEqual(one({"id": "x", "date": "2026-12-08"})["status"], "DUE_SOON")
        self.assertEqual(one({"id": "x", "date": "2026-12-09"})["status"], "UPCOMING")

    def test_upcoming_boundary_thirty_days(self):
        self.assertEqual(one({"id": "x", "date": "2026-12-31"})["status"], "UPCOMING")
        self.assertEqual(one({"id": "x", "date": "2027-01-01"})["status"], "LATER")

    def test_satisfied_needs_evidence(self):
        s = one({"id": "x", "date": "2026-11-30", "satisfied": {"evidence": "escrow wire receipt email 11-30"}})
        self.assertEqual(s["status"], "SATISFIED")

    def test_satisfied_without_evidence_is_flagged_not_trusted(self):
        for bad in [{"evidence": "  "}, True, "yes", 123]:
            s = one({"id": "x", "date": "2026-11-30", "satisfied": bad})
            self.assertEqual(s["status"], "OVERDUE", bad)
            self.assertIn("SATISFIED_WITHOUT_EVIDENCE", s["flags"])

    def test_nonfederal_business_day_basis_flags_business_rows(self):
        r = rows(dc.compute_deal(deal([{"id": "e", "date": "2026-11-02"},
                                       {"id": "x", "anchor": "e", "days": 3, "day_type": "business"}],
                                      complete=True, business_day_basis="federal + Ohio state holidays"), TODAY))
        self.assertIn("VERIFY_BUSINESS_DAY_BASIS", r["x"]["flags"])
        self.assertNotIn("VERIFY_BUSINESS_DAY_BASIS", r["e"]["flags"])


class DealLevel(unittest.TestCase):
    def test_complete_executed_deal_is_ok(self):
        self.assertEqual(dc.compute_deal(deal([], complete=True), TODAY)["deal_status"], "OK")

    def test_executed_without_effective_or_closing_is_incomplete(self):
        r = dc.compute_deal(deal([{"id": "x", "date": "2026-12-20"}]), TODAY)
        self.assertEqual(r["deal_status"], "INCOMPLETE_EXTRACTION")
        self.assertEqual(len(r["deadlines"]), 1)  # rows still reported

    def test_executed_with_zero_deadlines_is_incomplete(self):
        self.assertEqual(dc.compute_deal(deal([]), TODAY)["deal_status"], "INCOMPLETE_EXTRACTION")

    def test_standard_deadline_neither_extracted_nor_declared_absent_is_incomplete(self):
        d = deal([], complete=True)
        d["absent"].remove("feasibility_end")
        r = dc.compute_deal(d, TODAY)
        self.assertEqual(r["deal_status"], "INCOMPLETE_EXTRACTION")
        self.assertIn("feasibility_end", r["reason"])

    def test_required_ids_cannot_be_declared_absent(self):
        d = deal([{"id": "closing", "date": "2027-06-01"}])
        d["absent"] = [i for i in dc.STANDARD_IDS if i != "closing"]
        self.assertEqual(dc.compute_deal(d, TODAY)["deal_status"], "INCOMPLETE_EXTRACTION")

    def test_unreadable_instrument_is_per_deal_not_fatal(self):
        # Simulate a OneDrive/byte-range lock on deal B's PSA only.
        locked = os.path.join(TMP, "locked PSA.pdf")
        with open(locked, "wb") as f:
            f.write(b"x")
        d = deal([], complete=True, deal="Synthetic Deal B")
        d["instruments"] = [{"file": locked, "md5": "0" * 32}]
        good = deal([], complete=True)
        real = dc.md5_file

        def fake(path):
            if path == locked:
                raise PermissionError(13, "locked", path)
            return real(path)
        dc.md5_file = fake
        try:
            out = dc.compute({"deals": [d, good]}, TODAY)
        finally:
            dc.md5_file = real
        self.assertEqual([x["deal_status"] for x in out["deals"]], ["PSA_UNREADABLE", "OK"])

    def test_unreadable_still_reports_incomplete_extraction(self):
        locked = os.path.join(TMP, "locked2 PSA.pdf")
        with open(locked, "wb") as f:
            f.write(b"x")
        d = deal([{"id": "effective_date", "date": "2026-10-01"}, {"id": "closing", "date": "2027-06-01"}])
        d["instruments"] = [{"file": locked, "md5": "0" * 32}]
        real = dc.md5_file

        def fake(path):
            if path == locked:
                raise PermissionError(13, "locked", path)
            return real(path)
        dc.md5_file = fake
        try:
            r = dc.compute_deal(d, TODAY)
        finally:
            dc.md5_file = real
        self.assertEqual(r["deal_status"], "PSA_UNREADABLE")
        self.assertIn("feasibility_end", r["reason"])
        self.assertTrue(all("PROVENANCE_UNVERIFIED" in x["flags"] for x in r["deadlines"]))

    def test_note_is_carried_to_deal_level(self):
        r = dc.compute_deal(deal([], executed=False, note="terminated 10-22 under s4.1"), TODAY)
        self.assertEqual(r["note"], "terminated 10-22 under s4.1")

    def test_unexecuted_psa_has_no_clock(self):
        r = dc.compute_deal(deal([{"id": "x", "date": "2026-11-02"}], executed=False), TODAY)
        self.assertEqual(r["deal_status"], "NO_CLOCK_UNEXECUTED")
        self.assertEqual(r["deadlines"], [])

    def test_instrument_changed(self):
        d = deal([], complete=True)
        d["instruments"][0]["md5"] = "0" * 32
        r = dc.compute_deal(d, TODAY)
        self.assertEqual(r["deal_status"], "PSA_CHANGED")
        self.assertTrue(all("STALE_EXTRACTION" in x["flags"] for x in r["deadlines"]))

    def test_instrument_missing(self):
        d = deal([], complete=True)
        d["instruments"].append({"file": os.path.join(TMP, "gone.pdf"), "md5": "0" * 32})
        self.assertEqual(dc.compute_deal(d, TODAY)["deal_status"], "PSA_MISSING")


class Validation(unittest.TestCase):
    def status(self, d):
        return dc.compute_deal(d, TODAY)

    def test_missing_executed_is_invalid_not_silently_unexecuted(self):
        d = deal([], complete=True)
        del d["executed"]
        r = self.status(d)
        self.assertEqual(r["deal_status"], "INVALID_FACTS")
        self.assertIn("executed", r["reason"])

    def test_executed_must_be_bool(self):
        self.assertEqual(self.status(deal([], complete=True, executed="false"))["deal_status"], "INVALID_FACTS")

    def test_every_deal_requires_folder_and_fingerprint(self):
        for k in ("folder", "folder_fingerprint"):
            for executed in (True, False):
                d = deal([], complete=True, executed=executed)
                del d[k]
                self.assertEqual(self.status(d)["deal_status"], "INVALID_FACTS", (k, executed))

    def test_absent_must_be_list_of_strings(self):
        self.assertEqual(self.status(deal([], complete=True, absent="feasibility_end"))["deal_status"],
                         "INVALID_FACTS")

    def test_executed_requires_instruments(self):
        d = deal([], complete=True)
        d["instruments"] = []
        self.assertEqual(self.status(d)["deal_status"], "INVALID_FACTS")

    def test_instrument_requires_md5(self):
        d = deal([], complete=True)
        d["instruments"] = [{"file": PSA}]
        self.assertEqual(self.status(d)["deal_status"], "INVALID_FACTS")

    def test_duplicate_ids_invalid(self):
        r = self.status(deal([{"id": "a", "date": "2026-11-02"}, {"id": "a", "date": "2026-11-03"}]))
        self.assertEqual(r["deal_status"], "INVALID_FACTS")

    def test_bad_roll_invalid(self):
        self.assertEqual(self.status(deal([{"id": "a", "date": "2026-11-02", "roll": "previous"}]))["deal_status"],
                         "INVALID_FACTS")

    def test_one_bad_deal_does_not_blind_the_others(self):
        good = deal([], complete=True)
        bad = {"deal": "Synthetic Deal B", "deadlines": []}
        out = dc.compute({"deals": [bad, good]}, TODAY)
        self.assertEqual([d["deal_status"] for d in out["deals"]], ["INVALID_FACTS", "OK"])


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        for name, body in [("PSA - Executed.pdf", b"psa"), ("Phase I.pdf", b"env"), ("notes.txt", b"n")]:
            with open(os.path.join(self.dir, name), "wb") as f:
                f.write(body)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_describe_lists_only_contract_instruments(self):
        desc = dc.describe_folder(self.dir)
        names = [os.path.basename(x["file"]) for x in desc["files"]]
        self.assertEqual(names, ["PSA - Executed.pdf"])
        self.assertEqual(desc["files"][0]["md5"], hashlib.md5(b"psa").hexdigest())

    def test_new_amendment_changes_fingerprint(self):
        before = dc.describe_folder(self.dir)["folder_fingerprint"]
        with open(os.path.join(self.dir, "First Amendment to PSA.docx"), "wb") as f:
            f.write(b"amend")
        self.assertNotEqual(before, dc.describe_folder(self.dir)["folder_fingerprint"])

    def test_termination_and_escrow_instruments_change_fingerprint(self):
        # A PSA termination kills the clock; escrow terms carry the EMD -- both must
        # force re-extraction (real-folder probe 2026-12-01 found a termination missed).
        for name in ["Termination Agreement 10.22.2026.pdf", "Escrow Agreement EMD.pdf",
                     "Revival Addendum.docx"]:
            before = dc.describe_folder(self.dir)["folder_fingerprint"]
            with open(os.path.join(self.dir, name), "wb") as f:
                f.write(name.encode())
            self.assertNotEqual(before, dc.describe_folder(self.dir)["folder_fingerprint"], name)

    def test_instrument_in_subfolder_changes_fingerprint(self):
        # Round-2 REFUTE: 1,670 of the real instrument-named files sit in subfolders.
        before = dc.describe_folder(self.dir)["folder_fingerprint"]
        sub = os.path.join(self.dir, "Executed Docs", "2026")
        os.makedirs(sub)
        with open(os.path.join(sub, "First Amendment executed.pdf"), "wb") as f:
            f.write(b"a1")
        after = dc.describe_folder(self.dir)
        self.assertNotEqual(before, after["folder_fingerprint"])
        self.assertTrue(any("First Amendment" in x["file"] for x in after["files"]))

    def test_wider_instrument_names(self):
        for name in ["Agreement of Sale - signed.pdf", "Contract of Sale.docx", "Letter Agreement.pdf",
                     "Waiver of Contingency.pdf"]:
            before = dc.describe_folder(self.dir)["folder_fingerprint"]
            with open(os.path.join(self.dir, name), "wb") as f:
                f.write(name.encode())
            self.assertNotEqual(before, dc.describe_folder(self.dir)["folder_fingerprint"], name)

    def test_unrelated_file_does_not_change_fingerprint(self):
        before = dc.describe_folder(self.dir)["folder_fingerprint"]
        with open(os.path.join(self.dir, "Rent Roll.xlsx"), "wb") as f:
            f.write(b"rr")
        self.assertEqual(before, dc.describe_folder(self.dir)["folder_fingerprint"])

    def test_folder_change_on_executed_deal_is_psa_changed(self):
        fp = dc.describe_folder(self.dir)["folder_fingerprint"]
        d = deal([], complete=True, folder=self.dir, folder_fingerprint=fp)
        self.assertEqual(dc.compute_deal(d, TODAY)["deal_status"], "OK")
        with open(os.path.join(self.dir, "Second Amendment.pdf"), "wb") as f:
            f.write(b"a2")
        self.assertEqual(dc.compute_deal(d, TODAY)["deal_status"], "PSA_CHANGED")

    def test_folder_change_on_unexecuted_deal_forces_reextraction(self):
        fp = dc.describe_folder(self.dir)["folder_fingerprint"]
        d = deal([], executed=False, folder=self.dir, folder_fingerprint=fp)
        self.assertEqual(dc.compute_deal(d, TODAY)["deal_status"], "NO_CLOCK_UNEXECUTED")
        with open(os.path.join(self.dir, "A&R PSA - fully executed.pdf"), "wb") as f:
            f.write(b"signed")
        self.assertEqual(dc.compute_deal(d, TODAY)["deal_status"], "PSA_CHANGED")

    def test_unlistable_subfolder_raises_not_silently_skipped(self):
        real_walk = dc.os.walk

        def walk(top, onerror=None, **kw):
            self.assertIsNotNone(onerror, "os.walk must be given an onerror that raises")
            onerror(PermissionError(13, "denied", os.path.join(top, "sub")))
            return iter(())
        dc.os.walk = walk
        try:
            with self.assertRaises(OSError):
                dc.describe_folder(self.dir)
        finally:
            dc.os.walk = real_walk

    def test_missing_folder_is_psa_missing(self):
        d = deal([], complete=True, folder=os.path.join(self.dir, "nope"), folder_fingerprint="x")
        self.assertEqual(dc.compute_deal(d, TODAY)["deal_status"], "PSA_MISSING")


class Cli(unittest.TestCase):
    def run_cli(self, payload, *args, raw=None):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "in.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write(raw if raw is not None else json.dumps(payload))
            return subprocess.run([sys.executable, SCRIPT, p, "--today", "2026-12-01", *args],
                                  capture_output=True, text=True)

    def test_json_output(self):
        cp = self.run_cli({"deals": [deal([{"id": "x", "date": "2026-11-30"}], complete=True)]})
        self.assertEqual(cp.returncode, 0, cp.stderr)
        out = json.loads(cp.stdout)
        self.assertEqual(out["as_of"], "2026-12-01")
        self.assertEqual(out["summary"]["OVERDUE"], 2)  # x and the 10-01 effective date

    def test_markdown_sorted_overdue_first_and_escaped(self):
        cp = self.run_cli({"deals": [deal([
            {"id": "a", "label": "Later thing", "date": "2027-06-02"},
            {"id": "b", "label": "Late | thing\nsplit", "date": "2026-11-20", "cite": "s4.1"},
        ], complete=True)]}, "--markdown")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        body = [l for l in cp.stdout.splitlines() if l.startswith("| Synthetic")]
        self.assertTrue(body[0].endswith("|"))
        self.assertIn("OVERDUE", body[0])
        self.assertEqual(body[1].count(" | "), body[-1].count(" | "))  # no column shift
        self.assertIn("Late \\| thing split", cp.stdout)

    def test_markdown_lists_invalid_deal(self):
        cp = self.run_cli({"deals": [{"deal": "Synthetic Deal B", "deadlines": []}]}, "--markdown")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("Synthetic Deal B: INVALID_FACTS", cp.stdout)

    def test_top_level_malformed_exits_3(self):
        cp = self.run_cli({"not_deals": []})
        self.assertEqual(cp.returncode, 3)
        self.assertEqual(cp.stdout, "")

    def test_non_json_exits_3(self):
        self.assertEqual(self.run_cli(None, raw="{not json").returncode, 3)

    def test_unreadable_facts_file_exits_4_not_3(self):
        # 3 means "malformed -> rebuild the cache"; a lock/IO failure must never trigger that.
        cp = subprocess.run([sys.executable, SCRIPT, os.path.join(TMP, "no-such-facts.json"),
                             "--today", "2026-12-01"], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 4)

    def test_non_ascii_label_with_redirected_stdout(self):
        # Round-2 REFUTE: an arrow in a label crashed cp1252 stdout with exit 1 for every deal.
        payload = {"deals": [deal([{"id": "x", "label": "Feasibility → closing — §4.1",
                                    "date": "2026-12-20"}], complete=True)]}
        env = dict(os.environ, PYTHONIOENCODING="cp1252")
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "in.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            for extra in ([], ["--markdown"]):
                cp = subprocess.run([sys.executable, SCRIPT, p, "--today", "2026-12-01", *extra],
                                    capture_output=True, env=env)
                self.assertEqual(cp.returncode, 0, cp.stderr)
                self.assertIn("→".encode("utf-8"), cp.stdout)

    def test_describe_folder_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "PSA.pdf"), "wb") as f:
                f.write(b"p")
            cp = subprocess.run([sys.executable, SCRIPT, "--describe-folder", tmp], capture_output=True, text=True)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            self.assertEqual(len(json.loads(cp.stdout)["files"]), 1)


class RelativePaths(unittest.TestCase):
    """Cached facts store "Business/<deal>" paths. They resolve against ROOT, never the
    caller's working directory (2026-12-31: a run from another folder reported both
    executed PSAs as PSA_MISSING)."""

    def setUp(self):
        self.old_cwd, self.old_root = os.getcwd(), getattr(dc, "ROOT", None)
        self.elsewhere = tempfile.mkdtemp()
        os.chdir(self.elsewhere)
        dc.ROOT = TMP

    def tearDown(self):
        os.chdir(self.old_cwd)
        dc.ROOT = self.old_root
        shutil.rmtree(self.elsewhere, ignore_errors=True)

    def relative_deal(self):
        return deal([], complete=True, folder="Synthetic Deal A",
                    instruments=[{"file": "Synthetic Deal A/PSA Executed.pdf", "md5": PSA_MD5}])

    def test_relative_paths_resolve_from_any_cwd(self):
        result = dc.compute_deal(self.relative_deal(), TODAY)
        self.assertEqual(result["deal_status"], "OK", result["reason"])

    def test_same_named_folder_in_cwd_does_not_win(self):
        os.makedirs("Synthetic Deal A")
        with open(os.path.join("Synthetic Deal A", "PSA Executed.pdf"), "wb") as f:
            f.write(b"a different paper")
        result = dc.compute_deal(self.relative_deal(), TODAY)
        self.assertEqual(result["deal_status"], "OK", result["reason"])

    def test_describe_relative_folder_keeps_relative_paths(self):
        desc = dc.describe_folder("Synthetic Deal A")
        self.assertEqual(desc["folder"], "Synthetic Deal A")
        self.assertEqual(desc["folder_fingerprint"], FINGERPRINT)
        self.assertEqual([x["file"] for x in desc["files"]],
                         [os.path.join("Synthetic Deal A", "PSA Executed.pdf")])


class RootDefinition(unittest.TestCase):
    """The tests above overwrite dc.ROOT; these check how ROOT itself is set."""

    def root_seen(self, value):
        env = dict(os.environ)
        env.pop("ORA_ONEDRIVE_ROOT", None)
        if value is not None:
            env["ORA_ONEDRIVE_ROOT"] = value
        code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('d', sys.argv[1]);"
                "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); print(m.ROOT)")
        cp = subprocess.run([sys.executable, "-c", code, dc.__file__], env=env, cwd=TMP,
                            capture_output=True, text=True, check=True)
        return cp.stdout.strip()

    def test_default_root_is_the_onedrive_folder(self):
        self.assertEqual(self.root_seen(None), os.path.join(
            os.path.expanduser("~"), "OneDrive - Oxford Capital Partners"))

    def test_env_override_is_honoured(self):
        self.assertEqual(self.root_seen(TMP), TMP)

    def test_relative_env_override_is_ignored(self):
        self.assertEqual(self.root_seen("some-folder"), self.root_seen(None))


if __name__ == "__main__":
    unittest.main(verbosity=1)
