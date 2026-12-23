"""Tests for maintenance/renewal-ladder.py: the deterministic half of the renewal-desk
agent. It turns the rent-roll reader's JSON (scheduled-tasks/ora-renewal-hubspot-
reconcile/read_rent_roll.py) and an optional HubSpot deals export into an
18/12/9/6-month renewal ladder. Dates, buckets, deal matching and the rent-gap proxy
(the reconcile task's STEP 6a, Gabriel-approved 2026-09-19) are computed here so the
agent never does arithmetic. stdlib unittest + __main__.
"""
import json
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "renewal-ladder.py")
TODAY = "2026-12-02"


def row(prop, unit, company, end, sf=2000, rent_sf=12.0, start="2024-01-01", status="Active",
        notice=None, lease_type="Term", tenant=None):
    return {"Property": prop, "Tenant Name": tenant or company, "Unit": unit, "Company": company,
            "Sq Ft": sf, "Monthly Rent": round(rent_sf * sf / 12, 2), "Rent / SF": rent_sf,
            "Lease Start": start, "Lease End": end, "Status": status,
            "Notice to Vacate": notice, "Annual Rent": round(rent_sf * sf, 2),
            "Lease Type": lease_type, "Occupancy Class": "Occupied — lease in force"}


def rr(rows, as_of=TODAY, **kw):
    d = {"ok": True, "as_of": as_of, "rows": rows, "no_lease_end": [], "gate_failures": [],
         "header_tenant_count": len(rows), "parsed_count": len(rows)}
    d.update(kw)
    return d


def run(rr_doc, deals=None, extra=(), raw=None):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "rr.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write(raw if raw is not None else json.dumps(rr_doc))
        args = [sys.executable, SCRIPT, p, "--today", TODAY]
        if deals is not None:
            dp = os.path.join(d, "deals.json")
            with open(dp, "w", encoding="utf-8") as f:
                json.dump(deals, f)
            args += ["--deals", dp]
        args += list(extra)
        cp = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        res = None
        for line in cp.stdout.splitlines():
            if line.startswith("RESULT_JSON="):
                res = json.loads(line[len("RESULT_JSON="):])
        return cp.returncode, cp.stdout + cp.stderr, res


def by_key(res):
    return {(r["property"], r["unit"]): r for r in res["ladder"]}


class BucketTests(unittest.TestCase):
    def test_calendar_month_buckets_and_boundaries(self):
        rows = [row("P", "a", "A Co", "2027-06-02"),   # exactly +6 months -> 6
                row("P", "b", "B Co", "2027-06-03"),   # +6m +1d -> 9
                row("P", "c", "C Co", "2027-12-02"),   # +12 -> 12
                row("P", "d", "D Co", "2028-06-02"),   # +18 -> 18
                row("P", "e", "E Co", "2028-06-03"),   # beyond 18 -> not on ladder
                row("P", "f", "F Co", "2026-12-02"),   # today -> 6 (not past)
                row("P", "g", "G Co", "2026-11-30")]   # past end
        rc, out, res = run(rr(rows))
        self.assertEqual(rc, 0, out)
        b = {k[1]: v["bucket"] for k, v in by_key(res).items()}
        self.assertEqual(b, {"a": "6", "b": "9", "c": "12", "d": "18", "f": "6", "g": "past end"})

    def test_month_end_today_does_not_overflow(self):
        # 2026-08-31 + 6 months = 2027-02-28, not March.
        rows = [row("P", "a", "A Co", "2027-02-28"), row("P", "b", "B Co", "2027-03-01")]
        rc, out, res = run(rr(rows, as_of="2026-08-31"), extra=["--today", "2026-08-31"])
        self.assertEqual(rc, 0, out)
        b = {k[1]: v["bucket"] for k, v in by_key(res).items()}
        self.assertEqual(b, {"a": "6", "b": "9"})

    def test_categories(self):
        rows = [row("P", "a", "A Co", "2027-03-01", notice="Yes"),
                row("P", "b", "B Co", "2027-03-01", status="Active — MTM"),
                row("P", "c", "C Co", "2026-10-31", status="Expired"),
                row("P", "d", "D Co", "2027-03-01")]
        rc, out, res = run(rr(rows))
        cat = {k[1]: v["category"] for k, v in by_key(res).items()}
        self.assertEqual(cat, {"a": "VACATING", "b": "MTM", "c": "EXPIRED", "d": "RENEWAL"})

    def test_vacant_and_tenantless_rows_are_not_on_the_ladder(self):
        rows = [row("P", "a", "", "2027-03-01"), row("P", "b", "Vacant", "2027-03-01"),
                row("P", "c", "Real Co", "2027-03-01")]
        rows[0]["Tenant Name"] = ""
        rc, out, res = run(rr(rows))
        self.assertEqual(sorted(k[1] for k in by_key(res)), ["c"])

    def test_totals_per_bucket_from_annual_rent(self):
        rows = [row("P", "a", "A Co", "2027-03-01", sf=1000, rent_sf=12.0),
                row("P", "b", "B Co", "2027-04-01", sf=3000, rent_sf=10.0),
                row("P", "c", "C Co", "2027-03-01", sf=500, rent_sf=10.0, notice="Yes")]
        rc, out, res = run(rr(rows))
        t = res["totals"]["6"]
        self.assertEqual(t["renewals"], 2)
        self.assertEqual(t["renewal_sf"], 4000)
        self.assertAlmostEqual(t["renewal_annual_rent"], 42000.0, places=2)
        self.assertEqual(t["vacating"], 1)

    def test_vacating_is_on_the_ladder_whatever_the_lease_end(self):
        # Review round 1: a noticed tenant with a 2028 Lease End and a move-out date was
        # dropped by the 18-month horizon, hiding rent still billed on a vacated unit.
        r = row("P", "a", "Embody Co", "2028-10-31", notice="Yes")
        r["Move-Out Date (if not Lease End)"] = 46326          # Excel serial = 2026-10-31
        far = row("P", "b", "Far Co", "2029-10-31", notice="Yes")
        rc, out, res = run(rr([r, far]))
        k = by_key(res)
        self.assertEqual(k[("P", "a")]["bucket"], "past end")
        self.assertEqual(k[("P", "a")]["move_out"], "2026-10-31")
        self.assertEqual(k[("P", "b")]["bucket"], "beyond 18")
        self.assertEqual(res["totals"]["beyond 18"]["vacating"], 1)

    def test_actions_never_say_holdover(self):
        rows = [row("P", "a", "A Co", "2026-10-01"), row("P", "b", "B Co", "2026-10-01", status="Expired")]
        rc, out, res = run(rr(rows))
        for x in res["ladder"]:
            self.assertNotIn("holdover", x["action"].lower())

    def test_no_lease_end_rows_are_surfaced(self):
        doc = rr([row("P", "a", "A Co", "2027-03-01")],
                 no_lease_end=[["2207 Northwood", "Sign", "InSite Build"], ["X", "1", "Y"]])
        rc, out, res = run(doc)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(res["no_lease_end"]), 2)


class InputGuardTests(unittest.TestCase):
    def test_reader_not_ok_or_gate_failure_is_exit_2(self):
        rc, out, _ = run(rr([row("P", "a", "A", "2027-03-01")], ok=False))
        self.assertEqual(rc, 2, out)
        rc, out, _ = run(rr([row("P", "a", "A", "2027-03-01")], gate_failures=["stale"]))
        self.assertEqual(rc, 2, out)

    def test_stale_or_future_workbook_is_exit_2(self):
        rc, out, _ = run(rr([row("P", "a", "A", "2027-03-01")], as_of="2026-11-20"))
        self.assertEqual(rc, 2, out)
        rc, out, _ = run(rr([row("P", "a", "A", "2027-03-01")], as_of="2026-12-05"))
        self.assertEqual(rc, 2, out)

    def test_malformed_input_is_exit_2(self):
        rc, out, _ = run(None, raw="{not json")
        self.assertEqual(rc, 2, out)
        rc, out, _ = run({"ok": True, "as_of": TODAY})   # no rows
        self.assertEqual(rc, 2, out)

    def test_bad_date_on_a_row_is_reported_not_dropped(self):
        rows = [row("P", "a", "A Co", "31/12/2027"), row("P", "b", "B Co", "2027-03-01")]
        rc, out, res = run(rr(rows))
        self.assertEqual(rc, 0, out)
        self.assertEqual([r["unit"] for r in res["unparseable"]], ["a"])


class RentGapTests(unittest.TestCase):
    def comps(self, prop="Q", rates=(14.0, 15.0, 16.0), sf=2000, start="2026-06-01"):
        return [row(prop, f"c{i}", f"Comp {i}", "2029-01-01", sf=sf, rent_sf=r, start=start)
                for i, r in enumerate(rates)]

    def test_median_proxy_and_gap(self):
        rows = self.comps() + [row("Q", "t", "Target Co", "2027-03-01", sf=2000, rent_sf=12.0)]
        rc, out, res = run(rr(rows))
        g = by_key(res)[("Q", "t")]["rent_gap"]
        self.assertEqual(g["n"], 3)
        self.assertAlmostEqual(g["proxy_psf"], 15.0, places=4)
        self.assertAlmostEqual(g["adjusted_proxy_psf"], 15.0, places=4)
        self.assertAlmostEqual(g["gap_per_year"], 6000.0, places=2)
        self.assertTrue(g["below_10pct"])
        self.assertEqual(g["basis"], "basis unverified")

    def test_needs_two_recent_comps(self):
        rows = (self.comps(rates=(15.0,)) + self.comps(rates=(20.0, 21.0), start="2025-06-01")
                + [row("Q", "t", "Target Co", "2027-03-01", rent_sf=12.0)])
        rc, out, res = run(rr(rows))
        g = by_key(res)[("Q", "t")]["rent_gap"]
        self.assertIsNone(g["proxy_psf"])
        self.assertEqual(g["n"], 1)

    def test_excludes_noticed_zero_rent_and_other_property_comps(self):
        rows = (self.comps(rates=(14.0, 16.0))
                + [row("Q", "n", "Noticed", "2029-01-01", rent_sf=40.0, start="2026-06-01", notice="Yes"),
                   row("Q", "z", "Zero", "2029-01-01", rent_sf=0.0, start="2026-06-01"),
                   row("R", "o", "Other", "2029-01-01", rent_sf=40.0, start="2026-06-01"),
                   row("Q", "t", "Target Co", "2027-03-01", rent_sf=12.0)])
        rc, out, res = run(rr(rows))
        g = by_key(res)[("Q", "t")]["rent_gap"]
        self.assertEqual(g["n"], 2)
        self.assertAlmostEqual(g["proxy_psf"], 15.0, places=4)

    def test_target_lease_counts_as_a_comp_per_step_6a(self):
        # STEP 6a (ratified 2026-09-19) has no self-exclusion; review round 1 caught a
        # silent divergence. A recent target lease that meets the filter is in its own set.
        rows = self.comps(rates=(14.0, 16.0)) + [
            row("Q", "t", "Target Co", "2027-03-01", rent_sf=30.0, start="2026-06-01")]
        rc, out, res = run(rr(rows))
        g = by_key(res)[("Q", "t")]["rent_gap"]
        self.assertEqual(g["n"], 3)
        self.assertAlmostEqual(g["proxy_psf"], 16.0, places=4)

    def test_trend_down_second_gap_is_size_adjusted(self):
        # Review round 1: the newest-lease gap skipped the size adjustment and came out
        # LARGER than the median gap on big units. It must take the same adjustment.
        rows = [row("Q", "c0", "C0", "2029-01-01", sf=1000, rent_sf=15.0, start="2026-03-01"),
                row("Q", "c1", "C1", "2029-01-01", sf=1000, rent_sf=15.0, start="2026-04-01"),
                row("Q", "c2", "C2", "2029-01-01", sf=1000, rent_sf=13.0, start="2026-09-10"),
                row("Q", "t", "Target Co", "2027-03-01", sf=4000, rent_sf=8.0)]
        rc, out, res = run(rr(rows))
        g = by_key(res)[("Q", "t")]["rent_gap"]
        factor = 0.86  # two doublings
        self.assertAlmostEqual(g["adjusted_proxy_psf"], 15.0 * factor, places=4)
        self.assertAlmostEqual(g["gap_per_year_vs_newest"], round((13.0 * factor - 8.0) * 4000, 2), places=2)
        self.assertLessEqual(g["gap_per_year_vs_newest"], g["gap_per_year"])

    def test_newest_tie_is_order_independent(self):
        a = [row("Q", "c0", "C0", "2029-01-01", rent_sf=15.0, start="2026-03-01"),
             row("Q", "c1", "C1", "2029-01-01", rent_sf=15.5, start="2026-09-10"),
             row("Q", "c2", "C2", "2029-01-01", rent_sf=13.0, start="2026-09-10")]
        t = row("Q", "t", "Target Co", "2027-03-01", rent_sf=12.0, start="2020-01-01")
        r1 = by_key(run(rr(a + [t]))[2])[("Q", "t")]["rent_gap"]
        r2 = by_key(run(rr(list(reversed(a)) + [t]))[2])[("Q", "t")]["rent_gap"]
        self.assertEqual(r1["trend_down"], r2["trend_down"])
        self.assertEqual(r1["newest_psf"], r2["newest_psf"])

    def test_bucket_gap_total_uses_the_newest_gap_on_trend_down_rows(self):
        rows = [row("Q", "c0", "C0", "2029-01-01", rent_sf=15.0, start="2026-03-01"),
                row("Q", "c1", "C1", "2029-01-01", rent_sf=15.0, start="2026-04-01"),
                row("Q", "c2", "C2", "2029-01-01", rent_sf=13.0, start="2026-09-10"),
                row("Q", "t", "Target Co", "2027-03-01", sf=2000, rent_sf=12.0, start="2020-01-01")]
        rc, out, res = run(rr(rows))
        self.assertAlmostEqual(res["totals"]["6"]["renewal_gap_per_year"], 2000.0, places=2)

    def test_size_adjustment_down_only(self):
        rows = self.comps(sf=1000) + [row("Q", "big", "Big Co", "2027-03-01", sf=4000, rent_sf=10.0),
                                      row("Q", "sm", "Small Co", "2027-03-01", sf=500, rent_sf=10.0)]
        rc, out, res = run(rr(rows))
        big = by_key(res)[("Q", "big")]["rent_gap"]
        # 4000/1000 = 2 doublings -> 14% discount
        self.assertAlmostEqual(big["adjusted_proxy_psf"], 15.0 * 0.86, places=4)
        sm = by_key(res)[("Q", "sm")]["rent_gap"]
        self.assertAlmostEqual(sm["adjusted_proxy_psf"], 15.0, places=4)

    def test_size_adjustment_caps_at_30pct(self):
        rows = self.comps(sf=500) + [row("Q", "big", "Big Co", "2027-03-01", sf=500 * 2 ** 6, rent_sf=5.0)]
        rc, out, res = run(rr(rows))
        self.assertAlmostEqual(by_key(res)[("Q", "big")]["rent_gap"]["adjusted_proxy_psf"], 15.0 * 0.70, places=4)

    def test_gap_never_negative(self):
        rows = self.comps() + [row("Q", "t", "Target Co", "2027-03-01", rent_sf=20.0)]
        rc, out, res = run(rr(rows))
        g = by_key(res)[("Q", "t")]["rent_gap"]
        self.assertEqual(g["gap_per_year"], 0.0)
        self.assertFalse(g["below_10pct"])

    def test_trend_down_guard_prints_second_gap(self):
        rows = [row("Q", "c0", "C0", "2029-01-01", rent_sf=15.0, start="2026-03-01"),
                row("Q", "c1", "C1", "2029-01-01", rent_sf=15.0, start="2026-04-01"),
                row("Q", "c2", "C2", "2029-01-01", rent_sf=13.0, start="2026-09-10"),
                row("Q", "t", "Target Co", "2027-03-01", sf=2000, rent_sf=12.0)]
        rc, out, res = run(rr(rows))
        g = by_key(res)[("Q", "t")]["rent_gap"]
        self.assertTrue(g["trend_down"])
        self.assertAlmostEqual(g["newest_psf"], 13.0, places=4)
        self.assertAlmostEqual(g["gap_per_year_vs_newest"], 2000.0, places=2)

    def test_known_lease_basis_labels(self):
        rows = []
        for p in ("9050 Red Branch", "2207 Northwood", "29000 Information Lane", "1100 Rarig", "9620 State 350"):
            rows += self.comps(prop=p) + [row(p, "t", p + " Tenant", "2027-03-01")]
        rc, out, res = run(rr(rows))
        bases = {k[0]: v["rent_gap"]["basis"] for k, v in by_key(res).items() if k[1] == "t"}
        self.assertEqual(bases["9050 Red Branch"], "NNN")
        self.assertEqual(bases["2207 Northwood"], "gross plus utilities")
        self.assertEqual(bases["29000 Information Lane"], "modified gross")
        self.assertEqual(bases["1100 Rarig"], "modified gross")
        self.assertEqual(bases["9620 State 350"], "gross")

    def test_gap_only_on_renewal_rows(self):
        rows = self.comps() + [row("Q", "v", "Leaving Co", "2027-03-01", rent_sf=10.0, notice="Yes")]
        rc, out, res = run(rr(rows))
        self.assertIsNone(by_key(res)[("Q", "v")]["rent_gap"])


class DealMatchTests(unittest.TestCase):
    def deal(self, name, stage="appointmentscheduled", close="2027-03-01", mod="2026-11-20"):
        return {"id": name, "dealname": name, "dealstage": stage, "closedate": close,
                "hs_lastmodifieddate": mod}

    def test_exact_company_match_both_name_formats(self):
        rows = [row("P", "a", "Acme Tool, LLC", "2027-03-01"), row("P", "b", "Beta Corp", "2027-03-01")]
        deals = [self.deal("Acme Tool, LLC — Lease Renewal 2027-03-01"),
                 self.deal("Lease Renewal — Beta Corp", stage="qualifiedtobuy")]
        rc, out, res = run(rr(rows), deals=deals)
        k = by_key(res)
        self.assertEqual(k[("P", "a")]["hubspot"]["status"], "MATCHED")
        self.assertEqual(k[("P", "a")]["hubspot"]["stage"], "appointmentscheduled")
        self.assertEqual(k[("P", "b")]["hubspot"]["stage"], "qualifiedtobuy")

    def test_matches_tenant_name_column_too(self):
        rows = [row("P", "a", "Some LLC", "2027-03-01", tenant="Jane Roe")]
        rc, out, res = run(rr(rows), deals=[self.deal("Jane Roe — Lease Renewal 2027-03-01")])
        self.assertEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "MATCHED")

    def test_alias(self):
        rows = [row("P", "a", "Austin Walter Ventures, LTD (Corsets and Cogs)", "2027-03-01")]
        rc, out, res = run(rr(rows), deals=[self.deal("Corsets and Cogs — Lease Renewal 2027-03-01")])
        self.assertEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "MATCHED")

    def test_ambiguous_when_two_rows_plausible(self):
        rows = [row("P", "a", "Acme Tool", "2027-03-01"), row("P", "b", "Acme Tool", "2027-05-01")]
        rc, out, res = run(rr(rows), deals=[self.deal("Acme Tool — Lease Renewal 2027-03-01")])
        k = by_key(res)
        self.assertEqual(k[("P", "a")]["hubspot"]["status"], "AMBIGUOUS")
        self.assertEqual(k[("P", "b")]["hubspot"]["status"], "AMBIGUOUS")

    def test_common_token_is_ambiguous_not_matched(self):
        rows = [row("P", "a", "J&R Enterprises", "2027-03-01")]
        rc, out, res = run(rr(rows), deals=[self.deal("Enterprises — Lease Renewal 2027-03-01")])
        self.assertNotEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "MATCHED")

    def test_closed_deals_never_cover_the_coming_expiry(self):
        # Live trial 2026-12-02: reconcile writes closedate = the NEW Lease End on a win, so a
        # closedwon deal whose closedate equals the current Lease End is the deal that produced
        # this term. Only OPEN deals count (STEP 3). Closed ones are reported, not attached.
        rows = [row("P", "b", "Beta Corp", "2027-03-01")]
        for close in ("2027-03-01", "2027-06-01"):
            deals = [self.deal("Beta Corp — Lease Renewal 2027-03-01", stage="closedwon", close=close)]
            rc, out, res = run(rr(rows), deals=deals)
            h = by_key(res)[("P", "b")]["hubspot"]
            self.assertEqual(h["status"], "NO DEAL", close)
            self.assertEqual(h["closed_deals"], 1)

    def test_only_lease_renewal_deals_count(self):
        rows = [row("P", "a", "Acme Tool", "2027-03-01")]
        rc, out, res = run(rr(rows), deals=[self.deal("Acme Tool — Acquisition")])
        self.assertEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "NO DEAL")

    def test_prior_cycle_closed_deal_is_not_coverage(self):
        # Review round 1: a closedwon deal from the last cycle (closedate before the current
        # Lease End) was attached as MATCHED and hid the missing deal for this term.
        rows = [row("P", "a", "Acme Tool", "2027-03-31")]
        for stage in ("closedwon", "closedlost"):
            deals = [self.deal("Acme Tool — Lease Renewal 2026-01-31", stage=stage, close="2026-01-31")]
            rc, out, res = run(rr(rows), deals=deals)
            self.assertEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "NO DEAL", stage)
            self.assertEqual(res["totals"]["6"]["no_deal"], 1)

    def test_unmatched_and_common_token_deals_are_listed(self):
        rows = [row("P", "a", "Acme Performance, Inc", "2027-03-01")]
        deals = [self.deal("Performance — Lease Renewal 2027-03-01"),
                 self.deal("Ghost Tenant — Lease Renewal 2027-03-01")]
        rc, out, res = run(rr(rows), deals=deals)
        reasons = {d["dealname"]: d["reason"] for d in res["unmatched_deals"]}
        self.assertEqual(reasons["Performance — Lease Renewal 2027-03-01"], "common token")
        self.assertEqual(reasons["Ghost Tenant — Lease Renewal 2027-03-01"], "no roster row")

    def test_closed_deals_never_flag_stale(self):
        rows = [row("P", "a", "Acme Tool", "2026-10-31", notice="Yes")]
        d = self.deal("Acme Tool — Lease Renewal 2026-10-31", stage="closedlost", mod="2026-05-01")
        rc, out, res = run(rr(rows), deals=[d])
        self.assertFalse(by_key(res)[("P", "a")]["hubspot"].get("stale", False))

    def test_epoch_ms_last_modified(self):
        rows = [row("P", "a", "Acme Tool", "2027-03-01")]
        d = self.deal("Acme Tool — Lease Renewal 2027-03-01")
        d["hs_lastmodifieddate"] = 1794700800000   # 2026-11-15T00:00Z
        rc, out, res = run(rr(rows), deals=[d])
        h = by_key(res)[("P", "a")]["hubspot"]
        self.assertEqual(h["last_modified"], "2026-11-15")
        self.assertFalse(h["stale"])

    def test_open_deal_for_a_term_already_renewed_is_hygiene(self):
        # Live trial: Hermiston/Reddish/CURREN/Ramsey carried open deals whose target was the
        # PRIOR expiry; the roster already shows a later Lease End. Report, never as pipeline.
        rows = [row("P", "a", "Acme Tool", "2027-11-30"),
                row("P", "b", "Far Tool", "2030-01-31")]          # off the ladder
        deals = [self.deal("Acme Tool — Lease Renewal 2026-11-30", close="2026-11-30"),
                 self.deal("Far Tool — Lease Renewal 2026-12-31", close="2026-12-31")]
        rc, out, res = run(rr(rows), deals=deals)
        h = by_key(res)[("P", "a")]["hubspot"]
        self.assertEqual(h["status"], "RENEWED, DEAL OPEN")
        names = {x["dealname"] for x in res["hubspot_hygiene"]}
        self.assertIn("Acme Tool — Lease Renewal 2026-11-30", names)
        self.assertIn("Far Tool — Lease Renewal 2026-12-31", names)

    def test_renewed_deal_open_still_counts_as_no_deal_for_the_coming_expiry(self):
        # Review round 2 (N1): the open deal belongs to the PREVIOUS term, so nothing works
        # the coming expiry; it must count in no_deal, not read as covered.
        rows = [row("P", "a", "Acme Tool", "2027-01-31")]
        deals = [self.deal("Acme Tool — Lease Renewal 2026-01-31", close="2026-01-31")]
        rc, out, res = run(rr(rows), deals=deals)
        self.assertEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "RENEWED, DEAL OPEN")
        self.assertEqual(res["totals"]["6"]["no_deal"], 1)

    def test_noticed_tenant_with_open_deal_is_close_lost_hygiene(self):
        rows = [row("P", "a", "Leaving Co", "2027-06-30", notice="Yes"),
                row("P", "b", "Gone Co", "2027-01-31", notice="Yes")]
        deals = [self.deal("Leaving Co — Lease Renewal 2026-06-30", close="2026-06-30"),
                 self.deal("Gone Co — Lease Renewal 2027-01-31", close="2027-01-31")]
        rc, out, res = run(rr(rows), deals=deals)
        self.assertNotEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "RENEWED, DEAL OPEN")
        reasons = {h["dealname"]: h["reason"] for h in res["hubspot_hygiene"]}
        self.assertIn("close-lost", reasons["Leaving Co — Lease Renewal 2026-06-30"])
        self.assertIn("close-lost", reasons["Gone Co — Lease Renewal 2027-01-31"])

    def test_dotted_initials_alias_matches(self):
        rows = [row("P", "a", "P.U.P.S Dog Obedience Training, LLC", "2027-03-01")]
        rc, out, res = run(rr(rows), deals=[self.deal("P.U.P.S Dog Training — Lease Renewal 2027-03-01")])
        self.assertEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "MATCHED")

    def test_abbreviated_deal_names_match(self):
        rows = [row("P", "a", "Maryland Hospital Association", "2027-05-31")]
        rc, out, res = run(rr(rows), deals=[self.deal("Maryland Hospital Assoc — Lease Renewal 2027-05-31", close="2027-05-31")])
        self.assertEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "MATCHED")

    def test_stale_deal_flag(self):
        rows = [row("P", "a", "Acme Tool", "2027-03-01")]
        rc, out, res = run(rr(rows), deals=[self.deal("Acme Tool — Lease Renewal 2027-03-01", mod="2026-09-01")])
        self.assertTrue(by_key(res)[("P", "a")]["hubspot"]["stale"])

    def test_without_deals_file_hubspot_is_not_checked(self):
        rc, out, res = run(rr([row("P", "a", "Acme Tool", "2027-03-01")]))
        self.assertEqual(by_key(res)[("P", "a")]["hubspot"]["status"], "NOT CHECKED")

    def test_bad_deals_file_is_exit_2(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rr.json"); dp = os.path.join(d, "deals.json")
            open(p, "w", encoding="utf-8").write(json.dumps(rr([row("P", "a", "A", "2027-03-01")])))
            open(dp, "w", encoding="utf-8").write("[{\"dealname\": 5}]")
            cp = subprocess.run([sys.executable, SCRIPT, p, "--today", TODAY, "--deals", dp],
                                capture_output=True, text=True)
            self.assertEqual(cp.returncode, 2, cp.stdout + cp.stderr)


class SignalTests(unittest.TestCase):
    def test_term_years_and_three_year_flag(self):
        rows = [row("P", "a", "Old Co", "2027-03-01", start="2023-12-01"),
                row("P", "b", "New Co", "2027-03-01", start="2023-12-03")]
        rc, out, res = run(rr(rows))
        k = by_key(res)
        self.assertTrue(k[("P", "a")]["term_3y_plus"])
        self.assertFalse(k[("P", "b")]["term_3y_plus"])
        self.assertAlmostEqual(k[("P", "a")]["term_years"], 3.0, places=1)

    def test_escalation_date_in_the_past_is_flagged(self):
        r = row("P", "a", "A Co", "2027-03-01")
        r["Escalation Date"] = "2026-06-01"
        r2 = row("P", "b", "B Co", "2027-03-01")
        r2["Escalation Date"] = "2027-01-01"
        rc, out, res = run(rr([r, r2]))
        k = by_key(res)
        self.assertTrue(k[("P", "a")]["escalation_past"])
        self.assertFalse(k[("P", "b")]["escalation_past"])

    def test_rent_vs_proxy_pct(self):
        rows = [row("Q", f"c{i}", f"C{i}", "2029-01-01", rent_sf=r, start="2026-06-01")
                for i, r in enumerate((14.0, 15.0, 16.0))] + [row("Q", "t", "T Co", "2027-03-01", rent_sf=16.5)]
        rc, out, res = run(rr(rows))
        self.assertAlmostEqual(by_key(res)[("Q", "t")]["rent_gap"]["vs_proxy_pct"], 0.10, places=4)

    def test_top_exposures_are_renewals_by_annual_rent(self):
        rows = [row("P", "a", "Big Co", "2027-12-31", sf=30000, rent_sf=13.0),
                row("P", "b", "Small Co", "2027-03-01", sf=1000, rent_sf=10.0),
                row("P", "c", "Leaving Co", "2027-03-01", sf=50000, rent_sf=20.0, notice="Yes")]
        rc, out, res = run(rr(rows))
        self.assertEqual([x["tenant"] for x in res["top_exposures"]][:2], ["Big Co", "Small Co"])

    def facts_run(self, rows, facts):
        with tempfile.TemporaryDirectory() as d:
            fp = os.path.join(d, "facts.json")
            open(fp, "w", encoding="utf-8").write(json.dumps(facts))
            return run(rr(rows), extra=["--facts", fp])

    def test_option_deadline_dated(self):
        rows = [row("P", "a", "A Co", "2027-02-28"), row("P", "b", "B Co", "2027-04-30")]
        rc, out, res = self.facts_run(rows, [
            {"property": "P", "unit": "a", "notice_by": "2026-11-30", "note": "3-yr option at 3%"},
            {"property": "P", "unit": "b", "notice_by": "2027-01-15", "note": "1-yr option"},
            {"property": "P", "unit": "zz", "notice_by": "2027-01-15", "note": "orphan"}])
        self.assertEqual(rc, 0, out)
        k = by_key(res)
        self.assertTrue(k[("P", "a")]["option"]["passed"])
        self.assertEqual(k[("P", "a")]["option"]["days_to_notice"], -2)
        self.assertFalse(k[("P", "b")]["option"]["passed"])
        self.assertEqual(res["options_passed"], 1)
        self.assertEqual([(o["unit"], o["reason"]) for o in res["unmatched_facts"]], [("zz", "no ladder row")])

    def test_option_deadline_from_notice_days(self):
        # Review round 2 (N3): Notion stores 'Required Notice Period (Days)', not a date.
        rows = [row("P", "a", "A Co", "2027-03-01")]
        rc, out, res = self.facts_run(rows, [{"property": "P", "unit": "a", "notice_days": 90}])
        opt = by_key(res)[("P", "a")]["option"]
        self.assertEqual(opt["notice_by"], "2026-12-01")    # 2027-03-01 minus 90 days
        self.assertTrue(opt["passed"])

    def test_duplicate_unit_needs_a_tenant(self):
        # Review round 2 (N2): 29000 Information Lane 402 has an outgoing and an incoming tenant.
        rows = [row("P", "402", "Outgoing Co", "2026-12-31", notice="Yes"),
                row("P", "402", "Incoming Co", "2027-12-31", start="2027-01-01")]
        rc, out, res = self.facts_run(rows, [{"property": "P", "unit": "402", "notice_by": "2026-11-30"}])
        self.assertTrue(all(x["option"] is None for x in res["ladder"]))
        self.assertEqual(res["unmatched_facts"][0]["reason"], "duplicate unit: add tenant")
        rc, out, res = self.facts_run(rows, [{"property": "P", "unit": "402", "tenant": "Incoming Co",
                                              "notice_by": "2027-09-30"}])
        got = {x["tenant"]: x["option"] for x in res["ladder"]}
        self.assertIsNone(got["Outgoing Co"])
        self.assertEqual(got["Incoming Co"]["notice_by"], "2027-09-30")

    def test_option_deadlines_only_on_renewal_rows(self):
        # Review round 3 (R3-1): an MTM standing exclusion and a VACATING tenant must not
        # produce an option deadline or count in options_passed.
        rows = [row("P", "a", "Month Co", "2024-09-01", status="Active — MTM"),
                row("P", "b", "Leaving Co", "2027-10-31", notice="Yes"),
                row("P", "c", "Renew Co", "2027-03-01")]
        rc, out, res = self.facts_run(rows, [{"property": "P", "unit": u, "tenant": t, "notice_days": 60}
                                             for u, t in (("a", "Month Co"), ("b", "Leaving Co"),
                                                          ("c", "Renew Co"))])
        k = by_key(res)
        self.assertIsNone(k[("P", "a")]["option"])
        self.assertIsNone(k[("P", "b")]["option"])
        self.assertIsNotNone(k[("P", "c")]["option"])
        self.assertEqual(res["options_passed"], 0)

    def test_tenant_mismatch_reason(self):
        rows = [row("P", "a", "The Perez Company", "2027-03-01")]
        rc, out, res = self.facts_run(rows, [{"property": "P", "unit": "a", "tenant": "Perez",
                                              "notice_days": 60}])
        self.assertEqual(res["unmatched_facts"][0]["reason"], "tenant does not match roster Company")

    def test_ar_staleness_is_computed(self):
        # Review round 2 (N4): the agent must not judge 'older than 90 days' itself.
        rows = [row("P", "a", "A Co", "2027-03-01"), row("P", "b", "B Co", "2027-03-01")]
        rc, out, res = self.facts_run(rows, [{"property": "P", "unit": "a", "ar_as_of": "2026-07-15"},
                                             {"property": "P", "unit": "b", "ar_as_of": "2026-11-01"}])
        k = by_key(res)
        self.assertTrue(k[("P", "a")]["ar_stale"])
        self.assertFalse(k[("P", "b")]["ar_stale"])
        self.assertEqual(k[("P", "a")]["ar_as_of"], "2026-07-15")

    def test_bad_facts_file_is_exit_2(self):
        for bad in ([{"property": "P", "unit": "a", "notice_by": "soon"}],
                    [{"property": "P", "unit": "a", "notice_days": "ninety"}],
                    [{"property": "P", "unit": "a"}],
                    {"not": "a list"}):
            rc, out, res = self.facts_run([row("P", "a", "A", "2027-03-01")], bad)
            self.assertEqual(rc, 2, f"{bad}: {out}")


class OutputTests(unittest.TestCase):
    def test_markdown_and_actions(self):
        rows = [row("P", "a", "Acme Tool", "2027-03-01"), row("P", "b", "Beta", "2028-03-01")]
        rc, out, res = run(rr(rows), extra=["--md"])
        self.assertEqual(rc, 0, out)
        self.assertIn("| Bucket |", out)
        k = by_key(res)
        self.assertIn("offer", k[("P", "a")]["action"].lower())
        self.assertIn("plan", k[("P", "b")]["action"].lower())

    def test_ladder_sorted_soonest_first(self):
        rows = [row("P", "a", "A", "2028-03-01"), row("P", "b", "B", "2027-01-01"),
                row("P", "c", "C", "2026-10-01", status="Expired")]
        rc, out, res = run(rr(rows))
        self.assertEqual([r["unit"] for r in res["ladder"]], ["c", "b", "a"])

    def test_numeric_units_print_without_decimal(self):
        r = row("P", 2802.0, "A Co", "2027-03-01")
        rc, out, res = run(rr([r]))
        self.assertEqual(res["ladder"][0]["unit"], "2802")

    def test_non_ascii_names_do_not_crash(self):
        rows = [row("P", "a", "Café Ünïcode — Δ LLC", "2027-03-01")]
        rc, out, res = run(rr(rows), extra=["--md"])
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
