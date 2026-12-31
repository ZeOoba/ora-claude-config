import private_temp  # noqa: F401  (must come first: keeps temp files in a private folder)
import csv, importlib.util, io, json, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "scheduled-tasks/_shared/deal-sourcing-local-queue.py"
spec = importlib.util.spec_from_file_location("dslq", SRC)
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)
A, M = q.ADDR, q.METRO


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)

    def run_(self, *a, today="2026-12-31"):
        b = io.StringIO()
        with redirect_stdout(b):
            rc = q.main(["--dir", str(self.d), "--today", today, *a])
        return rc, json.loads(b.getvalue())

    def up(self, *rows, **k):
        p = self.d / "in.json"
        p.write_text(json.dumps(rows), encoding="utf-8")
        return self.run_("upsert", "--rows", str(p), **k)

    def row(self, **k):
        return {A: "10 South Test Street \u2014 Town, OH", M: "Columbus OH", q.SF: 10000,
                q.ASK: 1000000, "Verdict": "T2 WATCH", **k}

    def test_new_then_cut_keeps_first_ask(self):
        self.assertEqual(self.up(self.row())[1]["results"][0]["result"], "NEW")
        rc, o = self.up(self.row(**{A: "10 S Test St", q.ASK: 900000, "Verdict": "PASS"}), today="2027-01-05")
        self.assertEqual((rc, o["results"][0]["result"], o["total"]), (0, "PRICE-CUT", 1))
        r = self.run_("list")[1]["rows"][0]
        self.assertEqual((r[q.ASK], r["Ask at First Sighting"], r["Verdict at First Sighting"],
                          r["Verdict"], r["First Sighted"], r["Last Seen"]),
                         ("900000", "1000000", "T2 WATCH", "PASS", "2026-12-31", "2027-01-05"))
        self.assertEqual(r["Ask History"], "2026-12-31 $1,000,000\n2027-01-05 $900,000")

    def test_unpriced_then_priced_is_not_a_cut(self):
        self.up(self.row(**{q.ASK: None}))
        o = self.up(self.row())[1]
        self.assertEqual(o["results"][0]["result"], "UPDATED")
        self.assertEqual(self.run_("list")[1]["rows"][0]["Ask at First Sighting"], "1000000")

    def test_other_sf_or_metro_is_a_separate_row(self):
        o = self.up(self.row(), self.row(**{q.SF: 20000}), self.row(**{M: "Cincinnati OH"}))[1]
        self.assertEqual(len({r["key"] for r in o["results"]}), 3)

    def test_notes_append_and_blank_never_erases(self):
        self.up(self.row(**{"Notes / Flags": "one", "Broker / Contact": "B"}))
        self.up(self.row(**{"Notes / Flags": "two", "Broker / Contact": ""}))
        r = self.run_("list")[1]["rows"][0]
        self.assertEqual((r["Notes / Flags"], r["Broker / Contact"]), ("one\ntwo", "B"))

    def test_bad_batch_writes_nothing(self):
        self.up(self.row())
        before = (self.d / q.QUEUE).read_bytes()
        for bad in ({"Nope": 1, **self.row()}, self.row(**{q.ASK: "call"}), {A: "1 X St"}):
            self.assertEqual(self.up(self.row(**{A: "99 New Rd"}), bad)[0], 2)
        self.assertEqual((self.d / q.QUEUE).read_bytes(), before)
        self.assertFalse((self.d / (q.QUEUE + ".lock")).exists())

    def test_damaged_queue_is_not_overwritten(self):
        (self.d / q.QUEUE).write_text("junk\n1\n")
        self.assertEqual(self.up(self.row())[0], 2)
        self.assertEqual(self.run_("list")[0], 2)
        self.assertEqual((self.d / q.QUEUE).read_text(), "junk\n1\n")

    def test_lock_and_absent_queue(self):
        self.assertEqual(self.run_("list")[1]["queue_exists"], False)
        (self.d / (q.QUEUE + ".lock")).touch()
        self.assertEqual(self.up(self.row())[0], 3)

    def test_mark_loaded(self):
        k = self.up(self.row())[1]["results"][0]["key"]
        self.assertEqual(self.run_("mark-loaded", "--key", "x", "--page-id", "p")[0], 2)
        self.assertEqual(self.run_("mark-loaded", "--key", k, "--page-id", "p1")[1]["pending"], 0)
        o = self.up(self.row(**{q.ASK: 5}))[1]["results"][0]
        self.assertEqual((o["result"], o["page_id"]), ("LOADED-UPDATE-NOTION", "p1"))

    def test_absorb_takes_latest_version_enriches_and_archives(self):
        h = ["Address", "Market", "Test SF", "Ask", "Price/SF", "Year Built", "Floor Result",
             "Clears at ask", "Verdict to write", "Broker / Contact", "Listing URL", "Notes"]
        for name, ask in (("2026-12-29", "1"), ("2026-12-29_v02", "500000.0")):
            with open(self.d / f"deal-sourcing-pending-notion-rows_{name}.csv", "w", newline="") as f:
                csv.writer(f).writerows([h, ["10 S Test St", "Columbus OH", "10000", ask, "50", "", "PASS", "600000.0", "T2 WATCH", "", "", "n"]])
        with open(self.d / "deal-sourcing-notion-import_2026-12-29_v02.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([[A, M, "Buy Box Score (100)"], ["10 S Test St \u2014 Town, OH", "Columbus OH", "77"]])
        rc, o = self.run_("absorb")
        self.assertEqual((rc, o["total"], o["absorbed"][0]["rows"]), (0, 1, 1))
        r = self.run_("list")[1]["rows"][0]
        self.assertEqual((r[A], r[q.ASK], r["Score at First Sighting"], r["First Sighted"]),
                         ("10 S Test St \u2014 Town, OH", "500000.0", "77", "2026-12-29"))
        self.assertEqual(len(list((self.d / "archive").iterdir())), 2)
        self.assertEqual(self.run_("absorb")[1]["absorbed"], [])

    PH = ["Address", "Market", "Test SF", "Ask", "Price/SF", "Year Built", "Floor Result",
          "Clears at ask", "Verdict to write", "Broker / Contact", "Listing URL", "Notes"]

    def pend(self, name, *rows, enc="utf-8"):
        with open(self.d / f"deal-sourcing-pending-notion-rows_{name}.csv", "w", newline="", encoding=enc) as f:
            csv.writer(f).writerows([self.PH] + [[a, m, sf, ask, "", "", "PASS", "", "T2 WATCH", b, "", n]
                                                 for a, m, sf, ask, b, n in rows])

    def one(self):
        rows = self.run_("list")[1]["rows"]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_metro_dash_variants_are_one_market(self):
        self.pend("2026-12-29", ("1 A St", "Chicago-Greater Cook County IL", 100, 5, "", ""))
        self.run_("absorb")
        o = self.up({A: "1 A St", M: "Chicago\u2013Greater Cook County IL", q.SF: 100})[1]
        self.assertEqual((o["results"][0]["result"], o["total"]), ("UPDATED", 1))
        self.assertEqual(self.one()[M], "Chicago\u2013Greater Cook County IL")

    def test_reabsorb_after_failed_archive_never_reverts_a_cut(self):
        self.pend("2026-12-31", ("10 S Test St", "Columbus OH", 10000, 1000000, "", ""))
        keep = (self.d / "deal-sourcing-pending-notion-rows_2026-12-31.csv").read_bytes()
        self.run_("absorb")
        self.up(self.row(**{q.ASK: 900000}))
        (self.d / "deal-sourcing-pending-notion-rows_2026-12-31.csv").write_bytes(keep)
        self.run_("absorb")
        r = self.one()
        self.assertEqual((q.num(r[q.ASK]), r["Ask History"].count("$")), (900000, 2))

    def test_older_sighting_only_fills_blanks(self):
        self.up(self.row(**{"Date Seen": "2027-01-05"}))
        self.up(self.row(**{"Date Seen": "2026-12-01", q.ASK: 7, "Year Built": 1970}))
        r = self.one()
        self.assertEqual((r[q.ASK], r["Year Built"], r["Date Seen"]), ("1000000", "1970", "2027-01-05"))

    def test_ranges_and_units_stay_separate(self):
        a = ["1700 - 1710 Main St", "1700 - 1720 Oak Ave", "100 Main St, Unit A", "100 Main St, Unit B, Town, OH"]
        o = self.up(*[self.row(**{A: x}) for x in a])[1]
        self.assertEqual([r["result"] for r in o["results"]], ["NEW"] * 4)
        self.assertEqual(q.norm("1700 \u2013 1710 Main Street \u2014 Town, OH"), q.norm("1700-1710 Main St"))

    def test_blank_sf_with_several_matches_is_refused(self):
        self.up(self.row(), self.row(**{q.SF: 20000}))
        self.assertEqual(self.up(self.row(**{q.SF: None}))[0], 2)

    def test_sf_match_prefers_the_known_size(self):
        self.up(self.row(**{q.SF: None}))
        self.up(self.row(**{q.SF: 20000, A: "11 S Test St"}))
        self.assertEqual(self.up(self.row())[1]["results"][0]["result"], "UPDATED")

    def test_all_versions_of_a_date_are_taken_newest_wins(self):
        self.pend("2026-12-29", ("1 A St", "Columbus OH", 100, 5, "", "old"), ("2 B St", "Columbus OH", 100, 5, "", ""))
        self.pend("2026-12-29_v02", ("1 A St", "Columbus OH", 100, 6, "", "new"))
        self.assertEqual(self.run_("absorb")[1]["total"], 2)
        r = next(r for r in self.run_("list")[1]["rows"] if r[A] == "1 A St")
        self.assertEqual((r[q.ASK], r["Notes / Flags"]), ("6", "new"))

    def test_flags_union_and_source_fixed(self):
        self.up(self.row(**{"Conflict Flags": ["SF-CONFLICT"], "Source": "Crexi"}))
        self.up(self.row(**{"Conflict Flags": ["PRICE-CONFLICT", "SF-CONFLICT"], "Source": "LoopNet"}))
        r = self.one()
        self.assertEqual((r["Conflict Flags"], r["Source"]), ("SF-CONFLICT, PRICE-CONFLICT", "Crexi"))

    def test_provisional_ask_is_never_the_first_ask(self):
        self.up(self.row(**{"Notes / Flags": "PROVISIONAL index-only"}))
        self.assertEqual(self.one()["Ask at First Sighting"], "")
        o = self.up(self.row(**{q.ASK: 800000, "Notes / Flags": "PROVISIONAL-RESOLVED 2026-12-31"}))[1]
        self.assertEqual((o["results"][0]["result"], self.one()["Ask at First Sighting"]), ("UPDATED", "800000"))

    def test_provisional_confirmed_unchanged_sets_first_ask(self):
        self.up(self.row(**{"Notes / Flags": "PROVISIONAL-UNRESOLVED"}))
        self.up(self.row(**{"Notes / Flags": "PROVISIONAL-RESOLVED 2026-12-31"}))
        self.assertEqual(self.one()["Ask at First Sighting"], "1000000")

    def test_cp1252_is_read_and_a_bad_file_is_skipped_in_place(self):
        self.pend("2026-12-29", ("1 A St", "Columbus OH", 100, 5, "Jos\u00e9", ""), enc="cp1252")
        bad = self.d / "deal-sourcing-pending-notion-rows_2026-12-30.csv"
        bad.write_text("x,y\n1,2\n")
        rc, o = self.run_("absorb")
        self.assertEqual((rc, o["total"], len(o["skipped"]), bad.exists()), (0, 1, 1, True))
        self.assertEqual(self.one()["Broker / Contact"], "Jos\u00e9")

    def test_correct_ask_fixes_both(self):
        k = self.up(self.row())[1]["results"][0]["key"]
        self.assertEqual(self.run_("correct-ask", "--key", k, "--ask", "2000000", "--reason", "misread")[0], 0)
        r = self.one()
        self.assertEqual((r[q.ASK], r["Ask at First Sighting"]), ("2000000", "2000000"))
        self.assertIn("misread", r["Notes / Flags"])

    def test_list_out_file(self):
        self.up(self.row())
        o = self.run_("list", "--out", str(self.d / "o.json"))[1]
        self.assertNotIn("rows", o)
        self.assertEqual(len(json.loads((self.d / "o.json").read_text(encoding="utf-8"))), 1)

    def test_unrelated_provisional_word_does_not_hide_a_cut(self):
        self.up(self.row(**{"Notes / Flags": "RCT benchmark [EST] PROVISIONAL"}))
        self.assertEqual(self.one()["Ask at First Sighting"], "1000000")
        o = self.up(self.row(**{q.ASK: 800000}))[1]
        self.assertEqual(o["results"][0]["result"], "PRICE-CUT")

    def test_absorb_reports_what_it_did_not_apply(self):
        k = self.up(self.row(**{"Notes / Flags": "early"}))[1]["results"][0]["key"]
        self.pend("2026-12-31", ("10 S Test St", "Columbus OH", 10000, 900000, "", "late note"))
        o = self.run_("absorb")[1]
        self.assertEqual(self.one()[q.ASK], "1000000")
        self.assertEqual((o["needs_review"][0]["key"], o["needs_review"][0]["differs"][q.ASK]), (k, ["1000000", "900000"]))
        self.assertIn("Notes / Flags", o["needs_review"][0]["differs"])
        self.run_("mark-loaded", "--key", k, "--page-id", "p1")
        self.pend("2027-01-05", ("10 S Test St", "Columbus OH", 10000, 700000, "", ""))
        r = self.run_("absorb")[1]["needs_review"][0]
        self.assertEqual((r["result"], r["page_id"]), ("LOADED-UPDATE-NOTION", "p1"))

    def test_identical_reabsorb_reports_nothing(self):
        for _ in range(2):
            self.pend("2026-12-31", ("10 S Test St", "Columbus OH", 10000, "1000000.0", "", "n"))
            o = self.run_("absorb")[1]
        self.assertEqual((o["needs_review"], o["unplaced"], o["total"]), ([], [], 1))

    def test_absorb_ambiguous_row_is_reported_not_added(self):
        self.up(self.row(), self.row(**{q.SF: 20000}))
        for _ in range(2):
            self.pend("2026-12-31", ("10 S Test St", "Columbus OH", "", 5, "", ""))
            o = self.run_("absorb")[1]
            self.assertEqual((o["total"], len(o["unplaced"]), o["unplaced"][0][q.ASK]), (2, 1, "5"))

    def test_unit_and_punctuation_spellings(self):
        for a, b in (("1 Main St, Suite 5", "1 Main St #5"), ("1 N.W. Main St.", "1 NW Main Street"),
                     ("1 Main St\u2014Town, OH", "1 Main St"), ("1 Main St Unit 5", "1 Main St, Ste. 5, Town")):
            self.assertEqual(q.norm(a), q.norm(b))
        for a, b in (("1 Main St, Units A-B", "1 Main St, Units C-D"), ("1 Main St, Lot 1", "1 Main St, Lot 2")):
            self.assertNotEqual(q.norm(a), q.norm(b))

    def test_non_finite_ask_is_refused(self):
        k = self.up(self.row())[1]["results"][0]["key"]
        self.assertEqual(self.run_("correct-ask", "--key", k, "--ask", "nan", "--reason", "x")[0], 2)

    def test_archive_failure_keeps_queue_usable(self):
        self.pend("2026-12-31", ("10 S Test St", "Columbus OH", 10000, 5, "", ""))
        real = q.os.replace
        q.os.replace = lambda a, b: (_ for _ in ()).throw(PermissionError("x")) if "archive" in str(b) else real(a, b)
        try:
            rc, o = self.run_("absorb")
        finally:
            q.os.replace = real
        self.assertEqual((rc, o["total"], len(o["archive_failed"])), (0, 1, 1))

    def test_verified_cut_after_a_provisional_resighting_is_reported(self):
        self.up(self.row())
        self.up(self.row(**{q.ASK: 900000, "Notes / Flags": "PROVISIONAL ASK"}))
        o = self.up(self.row(**{q.ASK: 800000, "Notes / Flags": "PROVISIONAL-RESOLVED x"}))[1]["results"][0]
        self.assertEqual((o["result"], o["new_ask"]), ("PRICE-CUT", 800000))
        self.assertEqual(self.one()["Ask at First Sighting"], "1000000")

    def test_absorbed_price_change_is_reported(self):
        self.up(self.row())
        self.pend("2027-01-05", ("10 S Test St", "Columbus OH", 10000, 800000, "", ""))
        c = self.run_("absorb")[1]["price_changes"]
        self.assertEqual([(x["result"], x["old_ask"], x["new_ask"]) for x in c], [("PRICE-CUT", 1000000, 800000)])

    def test_needs_review_carries_dates_and_history(self):
        self.up(self.row())
        self.up(self.row(**{q.ASK: 900000}))
        self.pend("2026-12-31", ("10 S Test St", "Columbus OH", 10000, 1000000, "", ""))
        r = self.run_("absorb")[1]["needs_review"][0]
        self.assertEqual((r["stored_date"], r["file_date"], r["file_ask_already_in_history"]),
                         ("2026-12-31", "2026-12-31", True))

    def test_leading_building_and_trailing_count(self):
        self.assertNotEqual(q.norm("Building 5, 100 Main St"), q.norm("Building 5, 200 Oak St"))
        self.assertEqual(q.norm("Building 5, 100 Main St"), q.norm("100 Main St, Bldg 5"))
        self.assertEqual(q.norm("100 Hwy 61 \u2014 3 Buildings"), q.norm("100 Highway 61"))
        self.assertNotEqual(q.norm("1 Main St, Units 1 - 5"), q.norm("1 Main St, Unit 1"))


if __name__ == "__main__":
    unittest.main()
