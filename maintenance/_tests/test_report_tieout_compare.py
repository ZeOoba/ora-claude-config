"""Tests for maintenance/report-tieout-compare.py: the deterministic half of the
report-tie-out-checker agent. The agent maps each figure in a report to a source in
the workbook extract; this script does every comparison, so no model does arithmetic.
stdlib unittest + __main__.
"""
import json
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "report-tieout-compare.py")

EXTRACT = {
    "workbook_modified": "2026-12-01T09:00:00",
    "error_cells": [],
    "portfolio": {"value": 58_700_123.45, "noi_scenario_adj": 3_850_000.0},
    "tie_outs": {"T3_ltv": {"gross_external": 0.312, "net_external": 0.251}},
    "rent_roll": {"tenants": 140, "walt_in_force_years": 3.47},
    "exports": {
        "PropertyNOI": [
            {"#": 1, "Property": "55 New Plant Court", "Oxford NOI (scenario-adj)": 400_000.0, "Oxford Value": 5_000_000.0},
            {"#": 2, "Property": "Banwick", "Oxford NOI (scenario-adj)": 250_000.0, "Oxford Value": 3_000_000.0},
            {"#": 3, "Property": "Banwick", "Oxford NOI (scenario-adj)": 50_000.0, "Oxford Value": 1_000_000.0},
            {"#": 4, "Property": "Notes", "Oxford NOI (scenario-adj)": "n/a", "Oxford Value": None},
        ],
        "RentRoll": [
            {"Property": "Banwick", "Tenant Name": "A", "Status": "Active", "Annual Rent": 10.0},
            {"Property": "banwick ", "Tenant Name": "B", "Status": "Expiring Soon", "Annual Rent": 20.0},
            {"Property": "Banwick", "Tenant Name": "", "Status": "Vacant", "Annual Rent": 0},
            {"Property": "Zettler", "Tenant Name": "C", "Status": "Active", "Annual Rent": 30.0},
        ],
    },
}


def claim(**kw):
    base = {"id": "C1", "label": "x", "location": "p1", "unit": "usd"}
    base.update(kw)
    return base


def run(claims, extract=EXTRACT, raw_claims=None):
    with tempfile.TemporaryDirectory() as d:
        cpath = os.path.join(d, "claims.json")
        epath = os.path.join(d, "extract.json")
        with open(cpath, "w", encoding="utf-8") as fh:
            fh.write(raw_claims if raw_claims is not None else json.dumps({"report": "r.md", "claims": claims}))
        with open(epath, "w", encoding="utf-8") as fh:
            json.dump(extract, fh)
        p = subprocess.run([sys.executable, SCRIPT, cpath, epath], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT)
    out = p.stdout.decode("utf-8", "replace")
    res = None
    for line in out.splitlines():
        if line.startswith("RESULT_JSON="):
            res = json.loads(line[len("RESULT_JSON="):])
    return p.returncode, out, res


def verdicts(res):
    return {r["id"]: r["verdict"] for r in res["results"]}


class PathTests(unittest.TestCase):
    def test_exact_path_ties_within_a_dollar(self):
        rc, out, res = run([claim(reported=58_700_123.0, source={"path": "portfolio.value"})])
        self.assertEqual(rc, 0, out)
        self.assertEqual(verdicts(res), {"C1": "TIES"})

    def test_off_by_more_than_tolerance_is_off_with_the_difference(self):
        rc, out, res = run([claim(reported=58_000_000.0, source={"path": "portfolio.value"})])
        self.assertEqual(rc, 1, out)
        r = res["results"][0]
        self.assertEqual(r["verdict"], "OFF")
        self.assertAlmostEqual(r["canonical"], 58_700_123.45)
        self.assertAlmostEqual(r["difference"], 58_000_000.0 - 58_700_123.45, places=2)

    def test_rounded_figure_ties_within_half_its_rounding(self):
        # "$58.7M" -> rounded_to 100,000; 58.7M is within 50,000 of 58,700,123.45
        rc, _, res = run([claim(reported=58_700_000.0, rounded_to=100_000, source={"path": "portfolio.value"})])
        self.assertEqual((rc, verdicts(res)), (0, {"C1": "TIES"}))
        # "$58.6M" is not
        rc, _, res = run([claim(reported=58_600_000.0, rounded_to=100_000, source={"path": "portfolio.value"})])
        self.assertEqual((rc, verdicts(res)), (1, {"C1": "OFF"}))

    def test_pct_default_tolerance_is_five_hundredths_of_a_point(self):
        rc, _, res = run([claim(unit="pct", reported=0.3124, source={"path": "tie_outs.T3_ltv.gross_external"})])
        self.assertEqual(verdicts(res), {"C1": "TIES"})
        rc, _, res = run([claim(unit="pct", reported=0.3130, source={"path": "tie_outs.T3_ltv.gross_external"})])
        self.assertEqual(verdicts(res), {"C1": "OFF"})

    def test_count_must_match_exactly(self):
        rc, _, res = run([claim(unit="count", reported=141, source={"path": "rent_roll.tenants"})])
        self.assertEqual(verdicts(res), {"C1": "OFF"})

    def test_missing_path_is_untraceable_not_zero(self):
        rc, out, res = run([claim(reported=0.0, source={"path": "portfolio.does_not_exist"})])
        self.assertEqual(rc, 0, out)
        r = res["results"][0]
        self.assertEqual(r["verdict"], "UNTRACEABLE")
        self.assertIsNone(r["canonical"])

    def test_null_source_is_untraceable(self):
        rc, _, res = run([claim(reported=5.0, source=None)])
        self.assertEqual(verdicts(res), {"C1": "UNTRACEABLE"})


class AggregateTests(unittest.TestCase):
    def test_sum_with_where_is_case_and_space_insensitive(self):
        src = {"sum": {"table": "RentRoll", "column": "Annual Rent", "where": {"Property": "BANWICK"}}}
        rc, _, res = run([claim(reported=30.0, source=src)])
        self.assertEqual(verdicts(res), {"C1": "TIES"})
        self.assertEqual(res["results"][0]["rows_matched"], 3)

    def test_where_accepts_a_list_of_values(self):
        src = {"sum": {"table": "RentRoll", "column": "Annual Rent",
                       "where": {"Status": ["Active", "Expiring Soon"]}}}
        rc, _, res = run([claim(reported=60.0, source=src)])
        self.assertEqual(verdicts(res), {"C1": "TIES"})

    def test_sum_over_zero_matching_rows_is_untraceable_never_zero(self):
        src = {"sum": {"table": "RentRoll", "column": "Annual Rent", "where": {"Property": "Nowhere"}}}
        rc, _, res = run([claim(reported=0.0, source=src)])
        self.assertEqual(verdicts(res), {"C1": "UNTRACEABLE"})

    def test_sum_skipping_non_numeric_cells_says_so(self):
        src = {"sum": {"table": "PropertyNOI", "column": "Oxford NOI (scenario-adj)"}}
        rc, _, res = run([claim(reported=700_000.0, source=src)])
        r = res["results"][0]
        self.assertEqual(r["verdict"], "TIES")
        self.assertEqual(r["non_numeric_skipped"], 1)

    def test_unknown_table_or_column_is_untraceable(self):
        for src in ({"sum": {"table": "Nope", "column": "Annual Rent"}},
                    {"sum": {"table": "RentRoll", "column": "Nope"}}):
            rc, _, res = run([claim(reported=1.0, source=src)])
            self.assertEqual(verdicts(res), {"C1": "UNTRACEABLE"}, src)

    def test_count_rows(self):
        src = {"count": {"table": "RentRoll", "where": {"Status": "Active"}}}
        rc, _, res = run([claim(unit="count", reported=2, source=src)])
        self.assertEqual(verdicts(res), {"C1": "TIES"})

    def test_ratio_of_two_sources(self):
        src = {"ratio": [{"path": "portfolio.noi_scenario_adj"}, {"path": "portfolio.value"}]}
        rc, _, res = run([claim(unit="pct", reported=0.0656, source=src)])
        self.assertEqual(verdicts(res), {"C1": "TIES"})

    def test_ratio_with_zero_or_untraceable_denominator_is_untraceable(self):
        for den in ({"path": "portfolio.missing"},
                    {"sum": {"table": "RentRoll", "column": "Annual Rent", "where": {"Status": "Vacant"}}}):
            src = {"ratio": [{"path": "portfolio.noi_scenario_adj"}, den]}
            rc, _, res = run([claim(unit="x", reported=1.0, source=src)])
            self.assertEqual(verdicts(res), {"C1": "UNTRACEABLE"}, den)


class ReportAndInputTests(unittest.TestCase):
    def test_definition_note_and_location_are_carried_through(self):
        rc, out, res = run([claim(unit="years", reported=4.1, location="p2 table 1",
                                  definition_note="report WALT is SF-weighted; canonical is ARR-weighted",
                                  source={"path": "rent_roll.walt_in_force_years"})])
        r = res["results"][0]
        self.assertEqual(r["verdict"], "OFF")
        self.assertEqual(r["location"], "p2 table 1")
        self.assertIn("SF-weighted", r["definition_note"])
        self.assertIn("SF-weighted", out)

    def test_summary_counts_and_workbook_stamp(self):
        claims = [claim(id="A", reported=58_700_123.0, source={"path": "portfolio.value"}),
                  claim(id="B", reported=1.0, source={"path": "portfolio.value"}),
                  claim(id="C", reported=1.0, source=None)]
        rc, out, res = run(claims)
        self.assertEqual(rc, 1)
        self.assertEqual(res["summary"], {"ties": 1, "timing": 0, "off": 1, "untraceable": 1, "total": 3})
        self.assertEqual(res["workbook_modified"], "2026-12-01T09:00:00")
        self.assertIn("| B |", out)

    def test_bad_input_exits_2(self):
        rc, out, _ = run(None, raw_claims="{not json")
        self.assertEqual(rc, 2, out)
        rc, out, _ = run([{"id": "C1", "label": "x", "reported": "five", "unit": "usd", "source": None}])
        self.assertEqual(rc, 2, out)
        rc, out, _ = run([claim(unit="furlongs", reported=1.0, source=None)])
        self.assertEqual(rc, 2, out)

    def test_duplicate_claim_ids_rejected(self):
        rc, out, _ = run([claim(reported=1.0, source=None), claim(reported=2.0, source=None)])
        self.assertEqual(rc, 2, out)


class ReviewRound1Tests(unittest.TestCase):
    """adversarial-reviewer round 1 (2026-12-01): C1, C4, C5, C8."""

    def test_wrong_type_input_exits_2_not_1(self):
        # C1: a crash must never read as "a figure is OFF" (exit 1).
        for bad in ([claim(id=[1], reported=1.0, source=None)],
                    [claim(reported=1.0, source={"sum": {"table": ["RentRoll"], "column": "Annual Rent"}})],
                    [claim(reported=1.0, source={"sum": {"table": "RentRoll", "column": ["Annual Rent"]}})]):
            rc, out, _ = run(bad)
            self.assertEqual(rc, 2, out)
        rc, out, _ = run([claim(reported=1.0, source=None)], extract=[1, 2, 3])
        self.assertEqual(rc, 2, out)

    def test_excel_error_cell_makes_the_figure_untraceable(self):
        # C4: "#REF!" beside a real number must not quietly tie on the remaining rows.
        ex = json.loads(json.dumps(EXTRACT))
        ex["exports"]["PropertyNOI"][1]["Oxford Value"] = "#REF!"
        src = {"sum": {"table": "PropertyNOI", "column": "Oxford Value", "where": {"Property": "Banwick"}}}
        rc, _, res = run([claim(reported=1_000_000.0, source=src)], extract=ex)
        r = res["results"][0]
        self.assertEqual(r["verdict"], "UNTRACEABLE")
        self.assertIn("#REF!", r["problem"])

    def test_ratio_carries_the_skipped_count_up(self):
        # C4: a skipped cell inside a ratio must still be visible.
        src = {"ratio": [{"sum": {"table": "PropertyNOI", "column": "Oxford NOI (scenario-adj)"}},
                         {"path": "portfolio.value"}]}
        rc, _, res = run([claim(unit="pct", reported=700_000.0 / 58_700_123.45, source=src)])
        r = res["results"][0]
        self.assertEqual(r["verdict"], "TIES")
        self.assertEqual(r["non_numeric_skipped"], 1)

    def test_rounded_to_zero_means_exact(self):
        # C5: 0 used to fall back to the $1 default.
        rc, _, res = run([claim(reported=58_700_123.0, rounded_to=0, source={"path": "portfolio.value"})])
        self.assertEqual(verdicts(res), {"C1": "OFF"})

    def test_reported_must_be_a_multiple_of_rounded_to(self):
        # C5: "150 shown to the nearest 1,000" is not a real rounding.
        rc, out, _ = run([claim(reported=150.0, rounded_to=1000, source={"path": "portfolio.value"})])
        self.assertEqual(rc, 2, out)
        rc, out, _ = run([claim(reported=58_700_000.0, rounded_to=100_000, source={"path": "portfolio.value"})])
        self.assertEqual(rc, 0, out)

    def test_pct_rounded_to_must_be_a_fraction_not_points(self):
        # C5: rounded_to 0.1 on a pct is a +/-5-point band; reject it.
        rc, out, _ = run([claim(unit="pct", reported=0.3, rounded_to=0.1,
                                source={"path": "tie_outs.T3_ltv.gross_external"})])
        self.assertEqual(rc, 2, out)

    def test_where_on_a_missing_column_never_matches_an_empty_value(self):
        # C8: a filter for "" must not pick up rows that lack the column entirely.
        ex = json.loads(json.dumps(EXTRACT))
        del ex["exports"]["RentRoll"][3]["Tenant Name"]
        ex["exports"]["RentRoll"][2]["Tenant Name"] = None
        src = {"sum": {"table": "RentRoll", "column": "Annual Rent", "where": {"Tenant Name": ""}}}
        rc, _, res = run([claim(reported=30.0, source=src)], extract=ex)
        self.assertEqual(verdicts(res), {"C1": "UNTRACEABLE"})


class ReviewRound2Tests(unittest.TestCase):
    """adversarial-reviewer round 2 (2026-12-01): C4b, C1, C5, C6."""

    def test_path_claims_go_untraceable_when_the_extract_reports_error_cells(self):
        # C4b: the extractor's num() reads "#REF!" as 0, so a computed metric can be wrong
        # with every tie-out passing. Any path claim is then unverifiable.
        ex = json.loads(json.dumps(EXTRACT))
        ex["error_cells"] = [{"table": "PropertyNOI", "row": "Sepich", "column": "Debt Svc (Oxford)", "value": "#REF!"}]
        rc, out, res = run([claim(reported=58_700_123.0, source={"path": "portfolio.value"})], extract=ex)
        r = res["results"][0]
        self.assertEqual(r["verdict"], "UNTRACEABLE")
        self.assertIn("#REF!", r["problem"])

    def test_a_unit_label_starting_with_hash_is_not_an_error_cell(self):
        ex = json.loads(json.dumps(EXTRACT))
        ex["exports"]["RentRoll"][0]["Annual Rent"] = 10.0
        ex["exports"]["RentRoll"][0]["Unit"] = "#105"
        src = {"sum": {"table": "RentRoll", "column": "Unit"}}
        rc, _, res = run([claim(reported=1.0, source=src)], extract=ex)
        self.assertNotIn("spreadsheet error", res["results"][0]["problem"] or "")

    def test_non_cp1252_label_still_produces_a_table_and_exit_code(self):
        # C1: a label with an arrow or >= crashed the table print with exit 1.
        rc, out, res = run([claim(label="Occupancy → ≥ 95%", reported=58_700_123.0,
                                  source={"path": "portfolio.value"})])
        self.assertEqual(rc, 0, out)
        self.assertEqual(verdicts(res), {"C1": "TIES"})

    def test_rounded_to_cannot_be_absurdly_coarse(self):
        # C5: reported 0 rounded to 200M used to tie anything.
        rc, out, _ = run([claim(reported=0.0, rounded_to=200_000_000, source={"path": "portfolio.value"})])
        self.assertEqual(rc, 2, out)
        # A normal headline rounding is still allowed ($59M to the nearest $1M; 19% to a whole point).
        rc, out, _ = run([claim(reported=59_000_000.0, rounded_to=1_000_000, source={"path": "portfolio.value"})])
        self.assertIn(rc, (0, 1), out)
        rc, out, _ = run([claim(unit="pct", reported=0.19, rounded_to=0.01, source={"path": "tie_outs.T3_ltv.gross_external"})])
        self.assertIn(rc, (0, 1), out)

    def test_calendar_drift_gives_a_timing_verdict_computed_by_the_script(self):
        # C6: WALT is measured from the run date; the script, not the agent, applies the allowance.
        import datetime as dt
        as_of = (dt.date.today() - dt.timedelta(days=73)).isoformat()  # 73/365.25 = ~0.2 yr
        doc = {"report": "r.md", "as_of": as_of, "claims": [
            claim(id="W", unit="years", reported=3.62, calendar_drift=True,
                  source={"path": "rent_roll.walt_in_force_years"}),
            claim(id="X", unit="years", reported=3.90, calendar_drift=True,
                  source={"path": "rent_roll.walt_in_force_years"})]}
        rc, out, res = run(None, raw_claims=json.dumps(doc))
        self.assertEqual(verdicts(res), {"W": "TIMING", "X": "OFF"})
        self.assertEqual(rc, 1, out)
        self.assertEqual(res["summary"]["timing"], 1)

    def test_calendar_drift_without_as_of_is_bad_input(self):
        rc, out, _ = run([claim(unit="years", reported=3.5, calendar_drift=True,
                                source={"path": "rent_roll.walt_in_force_years"})])
        self.assertEqual(rc, 2, out)


class ReviewRound3Tests(unittest.TestCase):
    """adversarial-reviewer round 3 (2026-12-02): C6 one-sided/ceiling/type/scope, C5 cap."""

    def doc(self, days_ago, claims):
        import datetime as dt
        return json.dumps({"report": "r.md",
                           "as_of": (dt.date.today() - dt.timedelta(days=days_ago)).isoformat(),
                           "claims": claims})

    def walt(self, reported, **kw):
        c = claim(id="W", unit="years", reported=reported, calendar_drift=True,
                  source={"path": "rent_roll.walt_in_force_years"})
        c.update(kw)
        return c

    def test_exports_without_error_cells_is_rejected(self):
        ex = json.loads(json.dumps(EXTRACT))
        del ex["error_cells"]
        rc, out, _ = run([claim(reported=58_700_123.0, source={"path": "portfolio.value"})], extract=ex)
        self.assertEqual(rc, 2, out)

    def test_timing_only_when_the_report_is_higher_than_today(self):
        # Time only lowers WALT, so a report BELOW today's figure cannot be calendar drift.
        rc, _, res = run(None, raw_claims=self.doc(300, [self.walt(3.2)]))  # canonical 3.47
        self.assertEqual(verdicts(res), {"W": "OFF"})
        rc, _, res = run(None, raw_claims=self.doc(300, [self.walt(3.7)]))
        self.assertEqual(verdicts(res), {"W": "TIMING"})

    def test_drift_over_a_year_or_a_future_as_of_is_bad_input(self):
        rc, out, _ = run(None, raw_claims=self.doc(400, [self.walt(3.7)]))
        self.assertEqual(rc, 2, out)
        rc, out, _ = run(None, raw_claims=self.doc(-5, [self.walt(3.47)]))
        self.assertEqual(rc, 2, out)

    def test_calendar_drift_must_be_a_real_true(self):
        rc, out, _ = run(None, raw_claims=self.doc(30, [self.walt(3.5, calendar_drift="false")]))
        self.assertEqual(rc, 2, out)

    def test_calendar_drift_only_on_the_walt_path(self):
        c = claim(id="S", unit="years", reported=60.0, calendar_drift=True,
                  source={"sum": {"table": "RentRoll", "column": "Annual Rent"}})
        rc, out, _ = run(None, raw_claims=self.doc(30, [c]))
        self.assertEqual(rc, 2, out)

    def test_cap_allows_a_two_significant_figure_rounding(self):
        # "DSCR 1.4x", "~140 tenants", "WALT 3 yrs" are honest roundings and must be accepted.
        ok = [claim(id="A", unit="x", reported=1.4, rounded_to=0.1, source=None),
              claim(id="B", unit="count", reported=140, rounded_to=10, source=None),
              claim(id="C", unit="years", reported=3.5, rounded_to=0.1, source=None)]
        rc, out, _ = run(ok)
        self.assertEqual(rc, 0, out)
        # Review round 4: one significant figure is a +/-50% band when the digit is 1. A DSCR
        # shown as "1x" must not be able to tie 1.45x across the 1.25x governor.
        for bad in (claim(id="D", unit="years", reported=3, rounded_to=1, source=None),
                    claim(id="E", unit="x", reported=1.0, rounded_to=1, source=None),
                    claim(id="F", unit="usd", reported=10_000_000.0, rounded_to=10_000_000, source=None)):
            rc, out, _ = run([bad])
            self.assertEqual(rc, 2, (bad, out))

    def test_calendar_drift_rejects_one_and_zero(self):
        rc, out, _ = run(None, raw_claims=self.doc(30, [self.walt(3.5, calendar_drift=1)]))
        self.assertEqual(rc, 2, out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
