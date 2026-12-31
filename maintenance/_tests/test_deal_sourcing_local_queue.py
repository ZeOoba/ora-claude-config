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


if __name__ == "__main__":
    unittest.main()
