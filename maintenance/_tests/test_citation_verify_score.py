"""Tests for maintenance/citation-verify-score.py: the deterministic half of the
research-citation-verifier agent. The agent fetches each cited source and records what
the page says; this script classifies the source, checks freshness and numbers, and
assigns every verdict, so no model decides a verdict.
stdlib unittest + __main__.
"""
import copy
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "citation-verify-score.py")

CW = "https://www.cushmanwakefield.com/en/united-states/insights/us-marketbeats/louisville-marketbeats"


def stat_claim(**kw):
    """A quarterly market statistic cited to a brokerage print that supports it."""
    base = {
        "id": "C1", "text": "Louisville industrial vacancy 4.6% (C&W, Q2 2026)",
        "location": "Market Snapshot, Louisville row", "kind": "statistic",
        "frequency": "quarterly",
        "stated": {"value": 0.046, "unit": "pct", "rounded_to": 0.001, "period_end": "2026-06-30"},
        "cited_url": CW, "cited_name": "Cushman & Wakefield MarketBeat",
        "fetch": {"url": CW, "status": "ok", "support": "supports",
                  "quote": "Overall vacancy 4.6%", "found_value": 0.046,
                  "found_rounded_to": 0.001, "found_period_end": "2026-06-30"},
    }
    for k, v in kw.items():
        if k in ("stated", "fetch") and isinstance(v, dict):
            base[k] = {**base[k], **v}
            if k == "fetch" and "found_value" in v and "quote" not in v \
                    and isinstance(v["found_value"], float):
                base[k]["quote"] = "Overall vacancy %s%%" % round(v["found_value"] * 100, 4)
        else:
            base[k] = v
    return base


def page(url=CW, value=0.046, step=0.001, period="2026-06-30", support="supports", **kw):
    p = {"url": url, "status": "ok", "support": support,
         "quote": "Overall vacancy %s%%" % round(value * 100, 4), "found_value": value,
         "found_rounded_to": step, "found_period_end": period}
    p.update(kw)
    return p


def run(claims, as_of="2026-12-02", report="Market brief"):
    doc = {"report": report, "as_of": as_of, "claims": claims}
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "claims.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        r = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True,
                           encoding="utf-8")
    result = None
    for line in r.stdout.splitlines():
        if line.startswith("RESULT_JSON="):
            result = json.loads(line[len("RESULT_JSON="):])
    return r.returncode, result, r.stdout + r.stderr


def verdict(claim, **kw):
    code, res, out = run([claim], **kw)
    assert res is not None, out
    return code, res["claims"][0], res


class Classification(unittest.TestCase):
    def cls(self, url):
        c = stat_claim(cited_url=url, fetch={"url": url})
        return verdict(c)[1]["source_class"]

    def test_hosts(self):
        self.assertEqual(self.cls("https://www.bls.gov/eag/eag.oh.htm"), "primary_gov")
        self.assertEqual(self.cls("https://fred.stlouisfed.org/series/DGS10"), "primary_gov")
        self.assertEqual(self.cls("https://www.cbre.com/insights/figures/x"), "primary_issuer")
        self.assertEqual(self.cls("https://www.bizjournals.com/columbus/news/x"), "press")
        self.assertEqual(self.cls("https://www.loopnet.com/Listing/x"), "aggregator")
        self.assertEqual(self.cls("https://warespace.com/report"), "vendor")
        self.assertEqual(self.cls("https://example-local-news.net/a"), "unclassified")

    def test_lookalike_host_is_not_matched(self):
        # Suffix matching must respect the dot boundary.
        self.assertEqual(self.cls("https://notcbre.com/x"), "unclassified")
        self.assertEqual(self.cls("https://cbre.com.evil.net/x"), "unclassified")

    def test_override_needs_reason(self):
        c = stat_claim(class_override={"class": "primary_gov"})
        code, _, out = run([c])
        self.assertEqual(code, 2, out)
        self.assertIn("BAD INPUT", out)

    def test_override_applies_and_is_reported(self):
        url = "https://www.franklincountyauditor.com/x"
        c = stat_claim(cited_url=url, fetch={"url": url},
                       class_override={"class": "primary_gov", "reason": "county auditor's own site"})
        code, v, _ = verdict(c)
        self.assertEqual(v["source_class"], "primary_gov")
        self.assertEqual(v["verdict"], "VERIFIED")
        self.assertIn("override", v["note"])


class Verdicts(unittest.TestCase):
    def test_verified(self):
        code, v, res = verdict(stat_claim())
        self.assertEqual(v["verdict"], "VERIFIED")
        self.assertEqual(code, 0)
        self.assertEqual(res["summary"]["verified"], 1)

    def test_rounding_tolerance_uses_coarser_precision(self):
        # Report shows 4.6%, page shows 4.62%: ties at the report's precision.
        code, v, _ = verdict(stat_claim(fetch={"found_value": 0.0462, "found_rounded_to": 0.0001}))
        self.assertEqual(v["verdict"], "VERIFIED")

    def test_number_mismatch(self):
        code, v, _ = verdict(stat_claim(fetch={"found_value": 0.040}))
        self.assertEqual(v["verdict"], "MISMATCH")
        self.assertEqual(code, 1)

    def test_contradicts(self):
        c = stat_claim(fetch={"support": "contradicts"})
        code, v, _ = verdict(c)
        self.assertEqual(v["verdict"], "MISMATCH")

    def test_not_in_source(self):
        c = stat_claim(fetch={"support": "absent", "quote": None, "found_value": None})
        code, v, _ = verdict(c)
        self.assertEqual(v["verdict"], "NOT_IN_SOURCE")
        self.assertEqual(code, 1)

    def test_uncited(self):
        c = stat_claim(cited_url=None, cited_name=None)
        code, v, _ = verdict(c)
        self.assertEqual(v["verdict"], "UNCITED")
        self.assertEqual(code, 1)

    def test_unverifiable_is_not_a_defect_but_blocks_clean(self):
        c = stat_claim(fetch={"status": "paywalled", "support": None, "quote": None,
                              "found_value": None})
        code, v, res = verdict(c)
        self.assertEqual(v["verdict"], "UNVERIFIABLE")
        self.assertEqual(code, 0)
        self.assertFalse(res["summary"]["clean"])

    def test_misdated(self):
        c = stat_claim(fetch={"found_period_end": "2026-03-31"})
        code, v, _ = verdict(c)
        self.assertEqual(v["verdict"], "MISDATED")
        self.assertEqual(code, 1)

    def test_stale_by_frequency(self):
        c = stat_claim(stated={"period_end": "2025-12-31"},
                       fetch={"found_period_end": "2025-12-31"})
        code, v, _ = verdict(c)  # 336 days > 200 for quarterly
        self.assertEqual(v["verdict"], "STALE")
        self.assertEqual(code, 1)

    def test_superseded_by_newer_print(self):
        c = stat_claim(newer_print={"period_end": "2026-09-30", "url": CW + "?q3"})
        code, v, _ = verdict(c)
        self.assertEqual(v["verdict"], "STALE")
        self.assertIn("2026-09-30", v["note"])

    def test_max_age_override_needs_reason(self):
        code, _, out = run([stat_claim(max_age_days=400)])
        self.assertEqual(code, 2, out)

    def test_aggregator_statistic_is_weak(self):
        url = "https://www.crexi.com/reports/x"
        c = stat_claim(cited_url=url, fetch={"url": url})
        code, v, _ = verdict(c)
        self.assertEqual(v["verdict"], "WEAK_SOURCE")
        self.assertEqual(code, 1)

    def test_vendor_statistic_is_weak_even_when_supported(self):
        url = "https://warespace.com/state-of-micro-bay"
        c = stat_claim(cited_url=url, fetch={"url": url})
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")

    def test_press_statistic_with_primary_trace_is_still_weak_but_names_primary(self):
        url = "https://www.bizjournals.com/columbus/news/x"
        c = stat_claim(cited_url=url, fetch={"url": url},
                       primary_trace={"url": CW, "status": "ok", "support": "supports",
                                      "quote": "Overall vacancy 4.6%", "found_value": 0.046,
                                      "found_rounded_to": 0.001, "found_period_end": "2026-06-30"})
        code, v, _ = verdict(c)
        self.assertEqual(v["verdict"], "WEAK_SOURCE")
        self.assertIn(CW, v["note"])

    def test_primary_trace_contradicting_aggregator_is_mismatch(self):
        url = "https://www.crexi.com/reports/x"
        c = stat_claim(cited_url=url, fetch={"url": url},
                       primary_trace={"url": CW, "status": "ok", "support": "supports",
                                      "quote": "Overall vacancy 5.1%", "found_value": 0.051,
                                      "found_rounded_to": 0.001, "found_period_end": "2026-06-30"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")

    def test_primary_trace_must_be_primary(self):
        c = stat_claim(cited_url="https://www.loopnet.com/x", fetch={"url": "https://www.loopnet.com/x"},
                       primary_trace={"url": "https://www.crexi.com/y", "status": "ok",
                                      "support": "supports", "quote": "4.6%", "found_value": 0.046})
        code, _, out = run([c])
        self.assertEqual(code, 2, out)

    def test_event_from_press_is_fine(self):
        url = "https://www.bizjournals.com/columbus/news/x"
        c = {"id": "E1", "text": "Acme signed 40K SF at Rickenbacker", "location": "S1",
             "kind": "event", "frequency": "none", "cited_url": url, "cited_name": "Columbus Business First",
             "fetch": {"url": url, "status": "ok", "support": "supports", "quote": "Acme signed",
                       "page_date": "2026-11-30"}}
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")

    def test_event_from_aggregator_is_weak(self):
        url = "https://www.loopnet.com/x"
        c = {"id": "E1", "text": "x", "location": "S1", "kind": "event", "frequency": "none",
             "cited_url": url, "fetch": {"url": url, "status": "ok", "support": "supports",
                                          "quote": "x", "page_date": "2026-11-30"}}
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")

    def test_rule_needs_government_source(self):
        url = "https://www.ballardspahr.com/insights/alerts/x"
        c = {"id": "R1", "text": "Kansas HB 2001 caps valuation increases", "location": "S7",
             "kind": "rule", "frequency": "none", "cited_url": url,
             "fetch": {"url": url, "status": "ok", "support": "supports", "quote": "caps"}}
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")

    def test_unreachable_cite_with_supporting_primary_trace(self):
        url = "https://www.bizjournals.com/x"
        c = stat_claim(cited_url=url, fetch={"url": url, "status": "blocked", "support": None,
                                             "quote": None, "found_value": None},
                       primary_trace={"url": CW, "status": "ok", "support": "supports",
                                      "quote": "Overall vacancy 4.6%", "found_value": 0.046,
                                      "found_rounded_to": 0.001, "found_period_end": "2026-06-30"})
        code, v, _ = verdict(c)
        # The figure is true at the primary; the cite is press, so re-cite.
        self.assertEqual(v["verdict"], "WEAK_SOURCE")


class Input(unittest.TestCase):
    def test_supports_without_found_value_is_bad_input(self):
        code, _, out = run([stat_claim(fetch={"found_value": None})])
        self.assertEqual(code, 2, out)

    def test_supports_without_quote_is_bad_input(self):
        code, _, out = run([stat_claim(fetch={"quote": ""})])
        self.assertEqual(code, 2, out)

    def test_long_quote_is_bad_input(self):
        code, _, out = run([stat_claim(fetch={"quote": " ".join(["w"] * 31)})])
        self.assertEqual(code, 2, out)

    def test_bad_enum(self):
        self.assertEqual(run([stat_claim(kind="opinion")])[0], 2)
        self.assertEqual(run([stat_claim(frequency="hourly")])[0], 2)
        self.assertEqual(run([stat_claim(fetch={"status": "maybe"})])[0], 2)

    def test_missing_as_of(self):
        code, _, out = run([stat_claim()], as_of=None)
        self.assertEqual(code, 2, out)

    def test_duplicate_ids(self):
        self.assertEqual(run([stat_claim(), stat_claim()])[0], 2)

    def test_empty_claims_is_nothing_checked(self):
        code, res, _ = run([])
        self.assertEqual(code, 0)
        self.assertFalse(res["summary"]["clean"])
        self.assertEqual(res["summary"]["total"], 0)

    def test_unparseable_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w") as fh:
                fh.write("{not json")
            r = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class Output(unittest.TestCase):
    def test_defects_listed_first_and_summary(self):
        good = stat_claim(id="G1")
        bad = stat_claim(id="B1", fetch={"found_value": 0.04})
        code, res, out = run([good, bad])
        self.assertEqual(code, 1)
        self.assertLess(out.index("B1"), out.index("G1"))
        s = res["summary"]
        self.assertEqual((s["total"], s["verified"], s["defects"]), (2, 1, 1))
        self.assertFalse(s["clean"])

    def test_clean_only_when_all_verified(self):
        code, res, _ = run([stat_claim(id="A"), stat_claim(id="B")])
        self.assertTrue(res["summary"]["clean"])

    def test_non_ascii_text_prints(self):
        code, res, out = run([stat_claim(text="Vacancy — 4.6% (Δ +60 bps)")])
        self.assertEqual(code, 0, out)


BLS = "https://www.bls.gov/x"
LOOP = "https://www.loopnet.com/Listing/x"


class ReviewRegressions(unittest.TestCase):
    """One test per finding of the 2026-12-02 adversarial review."""

    def test_f1_fetch_must_be_on_the_cited_site(self):
        c = stat_claim(cited_url=LOOP, fetch={"url": "https://www.cbre.com/x"})
        self.assertEqual(run([c])[0], 2)

    def test_f1_name_only_weak_cite_stays_weak(self):
        c = stat_claim(cited_url=None, cited_name="LoopNet", fetch={"url": "https://www.cbre.com/x"})
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")

    def test_f2_override_refused_on_a_known_host(self):
        c = stat_claim(cited_url=LOOP, fetch={"url": LOOP},
                       class_override={"class": "primary_gov", "reason": "x"})
        self.assertEqual(run([c])[0], 2)

    def test_f2_override_reason_must_be_a_string(self):
        url = "https://www.franklincountyauditor.com/x"
        c = stat_claim(cited_url=url, fetch={"url": url},
                       class_override={"class": "primary_gov", "reason": ["x"]})
        self.assertEqual(run([c])[0], 2)

    def test_f3_contradicting_trace_is_mismatch(self):
        c = stat_claim(primary_trace=page(BLS, 0.051, support="contradicts"))
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")

    def test_f3_contradicting_trace_on_unreadable_cite_is_mismatch(self):
        c = stat_claim(fetch={"status": "not_found", "support": None, "quote": None, "found_value": None},
                       primary_trace=page(BLS, 0.051, support="contradicts"))
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")

    def test_f4_rounded_to_must_be_a_display_step(self):
        self.assertEqual(run([stat_claim(stated={"rounded_to": 1.0})])[0], 2)
        self.assertEqual(run([stat_claim(stated={"rounded_to": 0.003})])[0], 2)
        self.assertEqual(run([stat_claim(stated={"rounded_to": 0.1})])[0], 2)

    def test_f4_quote_must_contain_found_value(self):
        c = stat_claim(fetch={"found_value": 0.046, "quote": "Vacancy rose sharply"})
        self.assertEqual(run([c])[0], 2)

    def test_f4_half_step_is_not_a_tie(self):
        # Round-3 L1: a page at exactly half a step (4.65% vs a reported 4.6%) does not tie,
        # whatever the float noise; just inside it does.
        c = stat_claim(fetch={"found_value": 0.0465, "found_rounded_to": 0.0001,
                              "quote": "Overall vacancy 4.65%"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")
        c = stat_claim(fetch={"found_value": 0.0464, "found_rounded_to": 0.0001,
                              "quote": "Overall vacancy 4.64%"})
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")

    def test_f5_statistic_needs_a_value(self):
        self.assertEqual(run([stat_claim(stated={"value": None})])[0], 2)
        self.assertEqual(run([stat_claim(stated={"rounded_to": None})])[0], 2)

    def test_f6_undated_report(self):
        self.assertEqual(verdict(stat_claim(stated={"period_end": None}))[1]["verdict"], "UNDATED")

    def test_f6_undated_page(self):
        self.assertEqual(verdict(stat_claim(fetch={"found_period_end": None}))[1]["verdict"], "UNDATED")

    def test_f6_page_published_before_the_period_ended(self):
        c = stat_claim(fetch={"found_period_end": None, "page_date": "2024-01-15"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISDATED")

    def test_f6_future_dates(self):
        c = stat_claim(stated={"period_end": "2027-03-31"}, fetch={"found_period_end": "2027-03-31"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISDATED")
        self.assertEqual(verdict(stat_claim(fetch={"page_date": "2030-01-01"}))[1]["verdict"], "MISDATED")

    def test_f8_statistic_cannot_use_frequency_none(self):
        self.assertEqual(run([stat_claim(frequency="none")])[0], 2)

    def test_f8_max_age_days_was_removed(self):
        # Round-3 M7: an agent-set age limit could not be pinned; staleness follows frequency.
        self.assertEqual(run([stat_claim(max_age_days=100, max_age_reason="x")])[0], 2)

    def test_f9_wires_operators_and_costar_articles_are_not_primary(self):
        for url, cls in (("https://www.prnewswire.com/x", "unclassified"),
                         ("https://www.prologis.com/x", "unclassified"),
                         ("https://www.costar.com/article/123/x", "press")):
            c = stat_claim(cited_url=url, fetch={"url": url})
            v = verdict(c)[1]
            self.assertEqual((v["source_class"], v["verdict"]), (cls, "WEAK_SOURCE"), url)

    def test_f10_report_more_precise_than_source(self):
        c = stat_claim(fetch={"found_value": 0.05, "found_rounded_to": 0.01, "quote": "Vacancy 5%"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")

    def test_f11_trace_period_checked(self):
        c = stat_claim(primary_trace=page(BLS, period="2025-06-30"))
        self.assertEqual(verdict(c)[1]["verdict"], "MISDATED")

    def test_f11_unreadable_primary_cite_not_verified_by_another_site(self):
        c = stat_claim(fetch={"status": "blocked", "support": None, "quote": None, "found_value": None},
                       primary_trace=page(BLS))
        self.assertEqual(verdict(c)[1]["verdict"], "UNVERIFIABLE")

    def test_f11_unreadable_cite_judged_on_same_site_trace(self):
        c = stat_claim(fetch={"status": "not_found", "support": None, "quote": None, "found_value": None},
                       primary_trace=page("https://assets.cushmanwakefield.com/q2.pdf"))
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")

    def test_f12_hostile_urls_rejected(self):
        for url in ("https://evil.net\\@cbre.com/x", "https://evil.net\\.bls.gov/x",
                    "ftp://bls.gov/x", "javascript://bls.gov/x", "cbre.com/x",
                    "https://cbre.com@evil.net/x"):
            self.assertEqual(run([stat_claim(cited_url=url, fetch={"url": url})])[0], 2, url)

    def test_f13_bad_dates_exit_2_even_when_an_earlier_verdict_fires(self):
        self.assertEqual(run([stat_claim(newer_print={"period_end": "garbage"})])[0], 2)
        self.assertEqual(run([stat_claim(stated={"period_end": "Q2 2026"})])[0], 2)
        c = stat_claim(cited_url=None, cited_name=None, stated={"period_end": "Q2 2026"})
        self.assertEqual(run([c])[0], 2)

    def test_f13_empty_newer_print_and_blank_name(self):
        self.assertEqual(run([stat_claim(newer_print={})])[0], 2)
        c = stat_claim(cited_url=None, cited_name="  ")
        self.assertEqual(verdict(c)[1]["verdict"], "UNCITED")
        self.assertEqual(run([stat_claim(cited_url=5)])[0], 2)


class Mutants(unittest.TestCase):
    """Pins behaviour the first suite let mutants change."""

    def test_mil_and_trailing_dot(self):
        for url in ("https://www.army.mil/x", "https://www.bls.gov./x"):
            c = stat_claim(cited_url=url, fetch={"url": url})
            self.assertEqual(verdict(c)[1]["source_class"], "primary_gov", url)

    def test_age_limit_is_inclusive(self):
        c = stat_claim(stated={"period_end": "2026-05-16"}, fetch={"found_period_end": "2026-05-16"})
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")
        c = stat_claim(stated={"period_end": "2026-05-15"}, fetch={"found_period_end": "2026-05-15"})
        self.assertEqual(verdict(c)[1]["verdict"], "STALE")

    def test_older_newer_print_is_ignored(self):
        c = stat_claim(newer_print={"period_end": "2026-03-31", "url": CW})
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")

    def test_misdated_outranks_weak_source(self):
        c = stat_claim(cited_url=LOOP, fetch={"url": LOOP, "found_period_end": "2026-03-31"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISDATED")

    def test_crash_is_exit_2(self):
        code, _, out = run(["not an object"])
        self.assertEqual(code, 2, out)


class TrialFeedback(unittest.TestCase):
    """Cases from the 2026-12-02 live trial on market-monitor."""

    def test_unreadable_cite_with_newer_print_is_stale(self):
        c = stat_claim(fetch={"status": "superseded", "support": None, "quote": None,
                              "found_value": None},
                       newer_print={"period_end": "2026-09-30", "url": CW})
        self.assertEqual(verdict(c)[1]["verdict"], "STALE")

    def test_not_located_needs_no_url(self):
        c = stat_claim(cited_url=None, cited_name="Colliers West Michigan Q4 2025",
                       fetch={"url": None, "status": "not_located", "support": None,
                              "quote": None, "found_value": None})
        self.assertEqual(verdict(c)[1]["verdict"], "UNVERIFIABLE")

    def test_prior_period_figure_skips_freshness(self):
        cur = stat_claim(id="CUR")
        prior = stat_claim(id="PRI", role="prior_period", compares_to="CUR",
                           stated={"period_end": "2025-12-31"},
                           fetch={"found_period_end": "2025-12-31"})
        code, res, out = run([cur, prior])
        v = {r["id"]: r["verdict"] for r in res["claims"]}
        self.assertEqual(v["PRI"], "VERIFIED", out)

    def test_range(self):
        c = stat_claim(text="Asking NNN $3.90-$5.00/SF (C&W, Q2 2026)",
                       stated={"value": 3.9, "value_high": 5.0, "unit": "usd_psf", "rounded_to": 0.01},
                       fetch={"found_value": 3.9, "found_value_high": 5.0, "found_rounded_to": 0.01,
                              "quote": "$3.90-$5.00 NNN"})
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")
        c["fetch"]["found_value_high"] = 5.5
        c["fetch"]["quote"] = "$3.90-$5.50 NNN"
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")

    def test_bound(self):
        c = stat_claim(text="flex >$10/SF (C&W, Q2 2026)",
                       stated={"value": 10.0, "op": ">", "unit": "usd_psf", "rounded_to": 1.0},
                       fetch={"found_value": 11.5, "found_rounded_to": 0.01, "quote": "flex at $11.50"})
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")
        c["fetch"].update(found_value=9.0, quote="flex at $9.00")
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")

    def test_derived_support_was_removed(self):
        # Round-2 review: sums built from page numbers could not be pinned safely.
        c = stat_claim(fetch={"support": "derived"})
        self.assertEqual(run([c])[0], 2)

    def test_internal_file_cite_is_weak(self):
        url = "file:///C:/Users/Owner/ora-skills/acquisition-underwriting/SKILL.md"
        c = stat_claim(cited_url=url, fetch={"url": url})
        v = verdict(c)[1]
        self.assertEqual((v["source_class"], v["verdict"]), ("internal", "WEAK_SOURCE"))

    def test_disclosed_weak_source(self):
        c = stat_claim(text="vacancy 4.6% [SPECULATIVE — aggregator/LoopNet]", cited_url=LOOP,
                       fetch={"url": LOOP}, disclosure_tag="[SPECULATIVE — aggregator/LoopNet]")
        code, v, res = verdict(c)
        self.assertEqual(v["verdict"], "DISCLOSED")
        self.assertTrue(res["summary"]["clean"])
        c["disclosure_tag"] = "[EST]"
        self.assertEqual(run([c])[0], 2)

    def test_snapshot_frequency(self):
        c = stat_claim(frequency="snapshot", stated={"period_end": "2026-10-01"},
                       fetch={"found_period_end": "2026-10-01"})
        self.assertEqual(verdict(c)[1]["verdict"], "STALE")


class Round2Regressions(unittest.TestCase):
    """One test per finding of the round-2 adversarial review (2026-12-02)."""

    def test_c1_prior_period_needs_a_later_current_claim(self):
        lone = stat_claim(id="P", role="prior_period", stated={"period_end": "2024-03-31"},
                          fetch={"found_period_end": "2024-03-31"})
        self.assertEqual(run([lone])[0], 2)
        cur = stat_claim(id="CUR", stated={"period_end": "2024-01-31"},
                         fetch={"found_period_end": "2024-01-31"})
        later = stat_claim(id="P", role="prior_period", compares_to="CUR",
                           stated={"period_end": "2024-03-31"}, fetch={"found_period_end": "2024-03-31"})
        self.assertEqual(run([cur, later])[0], 2)

    def test_c2_disclosure_tag_must_be_a_real_tag_naming_the_source(self):
        c = stat_claim(text="vacancy 4.6% here", cited_url=LOOP, fetch={"url": LOOP},
                       disclosure_tag="vacancy")
        self.assertEqual(run([c])[0], 2)
        c = stat_claim(text="vacancy 4.6% [SPECULATIVE]", cited_url=LOOP, fetch={"url": LOOP},
                       disclosure_tag="[SPECULATIVE]")
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")

    def test_c2_disclosure_refused_for_internal_and_vendor_statistics(self):
        f = "file:///C:/ORA/sourcing.md"
        c = stat_claim(text="vacancy 4.6% [EST internal]", cited_url=f, fetch={"url": f},
                       disclosure_tag="[EST internal]")
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")
        w = "https://warespace.com/r"
        c = stat_claim(text="vacancy 4.6% [DIRECTIONAL vendor/WareSpace]", cited_url=w,
                       fetch={"url": w}, disclosure_tag="[DIRECTIONAL vendor/WareSpace]")
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")

    def test_c4_report_number_must_be_written_at_its_rounding(self):
        c = stat_claim(text="rent $10/SF (C&W, Q2 2026)",
                       stated={"value": 10.0, "unit": "usd_psf", "rounded_to": 10.0},
                       fetch={"found_value": 10.0, "found_rounded_to": 10.0, "quote": "$6.00/SF"})
        self.assertEqual(run([c])[0], 2)

    def test_c4_page_number_must_be_written_at_its_rounding(self):
        c = stat_claim(fetch={"found_value": 0.05, "found_rounded_to": 0.01, "quote": "Vacancy 4.6%"})
        self.assertEqual(run([c])[0], 2)

    def test_c5_trace_must_be_on_the_cited_site(self):
        c = stat_claim(fetch={"url": "https://www.bls.gov/x", "status": "blocked", "support": None,
                              "quote": None, "found_value": None},
                       primary_trace=page("https://data.bls.gov/x"))
        self.assertEqual(run([c])[0], 2)  # fetch.url off the cited C&W site

    def test_c6_name_only_cite_does_not_borrow_the_found_page_class(self):
        for name in ("Yardi Matrix vendor outlook", "ORA Master Workbook"):
            c = stat_claim(cited_url=None, cited_name=name, fetch={"url": "https://www.cbre.com/x"})
            self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE", name)
        c = stat_claim(cited_url=None, cited_name="Cushman & Wakefield MarketBeat")
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")

    def test_c7_ora_workspaces_are_internal_and_not_overridable(self):
        for url in ("https://oxfordcapitalpartners.sharepoint.com/x/Master.xlsx",
                    "https://www.notion.so/page"):
            c = stat_claim(cited_url=url, fetch={"url": url},
                           class_override={"class": "primary_issuer", "reason": "ORA research"})
            self.assertEqual(run([c])[0], 2, url)
            c = stat_claim(cited_url=url, fetch={"url": url})
            self.assertEqual(verdict(c)[1]["source_class"], "internal", url)

    def test_c8_bounds_are_strict(self):
        c = stat_claim(text="flex >$10/SF (C&W, Q2 2026)",
                       stated={"value": 10.0, "op": ">", "unit": "usd_psf", "rounded_to": 1.0},
                       fetch={"found_value": 9.6, "found_rounded_to": 0.01, "quote": "flex $9.60"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")
        c["fetch"].update(found_value=10.0, quote="flex $10.00")
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")

    def test_c9_sign_and_quarter_labels(self):
        neg = stat_claim(text="net absorption -120,000 SF (C&W, Q2 2026)",
                         stated={"value": -120000.0, "unit": "sf", "rounded_to": 1.0},
                         fetch={"found_value": 120000.0, "found_rounded_to": 1.0,
                                "quote": "net absorption -120,000 SF"})
        self.assertEqual(run([neg])[0], 2)
        neg["fetch"]["found_value"] = -120000.0
        self.assertEqual(verdict(neg)[1]["verdict"], "VERIFIED")
        q3 = stat_claim(fetch={"found_value": 0.03, "found_rounded_to": 0.01,
                               "quote": "Q3 vacancy 4.6%"})
        self.assertEqual(run([q3])[0], 2)

    def test_range_dash_is_not_a_minus(self):
        c = stat_claim(text="Asking NNN $3.90-$5.00/SF (C&W, Q2 2026)",
                       stated={"value": 3.9, "value_high": 5.0, "unit": "usd_psf", "rounded_to": 0.01},
                       fetch={"found_value": 3.9, "found_value_high": 5.0, "found_rounded_to": 0.01,
                              "quote": "$3.90-5.00 NNN"})
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")

    def test_c10_superseded_edition_is_stale(self):
        c = stat_claim(fetch={"status": "superseded", "support": None, "quote": None,
                              "found_value": None},
                       primary_trace=page("https://assets.cushmanwakefield.com/q2.pdf"))
        self.assertEqual(verdict(c)[1]["verdict"], "STALE")

    def test_c11_doi_is_not_a_government_source(self):
        url = "https://doi.org/10.1234/lawreview"
        c = {"id": "R1", "text": "x", "location": "S7", "kind": "rule", "frequency": "none",
             "cited_url": url, "fetch": {"url": url, "status": "ok", "support": "supports", "quote": "x"}}
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")

    def test_c12_annual_statistic_needs_a_reason(self):
        self.assertEqual(run([stat_claim(frequency="annual")])[0], 2)
        c = stat_claim(frequency="annual", frequency_reason="Census publishes annual estimates")
        self.assertEqual(run([c])[0], 0)

    def test_c13_malformed_hosts(self):
        for url in ("http://.gov/x", "https://evil.com%2f.bls.gov/x", "https://localhost/x"):
            self.assertEqual(run([stat_claim(cited_url=url, fetch={"url": url})])[0], 2, url)

    def test_c14_more_malformed_input(self):
        self.assertEqual(run([stat_claim(newer_print={"period_end": "2026-09-30",
                                                      "url": "javascript:alert(1)"})])[0], 2)
        ev = {"id": "E1", "text": "x", "location": "S", "kind": "event", "frequency": "none",
              "stated": {"op": "~~", "unit": "zz"}, "cited_url": CW,
              "fetch": {"url": CW, "status": "ok", "support": "supports", "quote": "x"}}
        self.assertEqual(run([ev])[0], 2)
        self.assertEqual(run([stat_claim()], as_of="2099-01-01")[0], 2)

    def test_c14_nothing_printed_before_a_late_failure(self):
        good = stat_claim(id="A")
        bad = stat_claim(id="B", text="vacancy 4.6% \ud800")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump({"report": "r", "as_of": "2026-12-02", "claims": [good, bad]}, fh)
            r = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("VERIFIED", r.stdout)


class Round3Regressions(unittest.TestCase):
    """One test per finding of the round-3 adversarial review (2026-12-02)."""

    def test_h1_name_only_cite_takes_the_fetched_page_class(self):
        for name, url in (("acquisition-underwriting sourcing pass", "file:///C:/x.md"),
                          ("Q2 sourcing pass", "https://contoso.sharepoint.com/x"),
                          ("Louisville Industrial Market Report Q2 2026", "https://www.loopnet.com/x"),
                          ("Louisville Industrial Market Report Q2 2026", "file:///C:/x.md")):
            c = stat_claim(cited_url=None, cited_name=name, fetch={"url": url},
                           class_override={"class": "primary_issuer", "reason": "r"})
            self.assertEqual(run([c])[0], 2, (name, url))
        c = stat_claim(text="vacancy 4.6% [EST unclassified]", cited_url=None,
                       cited_name="Louisville Industrial Market Report Q2 2026",
                       fetch={"url": "file:///C:/x.md"}, disclosure_tag="[EST unclassified]")
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")

    def test_h2_more_internal_and_self_published_hosts(self):
        for url, cls in (("https://www.notion.com/p", "internal"),
                         ("https://app.hubspot.com/p", "internal"),
                         ("https://docs.google.com/d/x", "self_published"),
                         ("https://ora.netlify.app/x", "self_published"),
                         ("https://github.com/ZeOoba/x", "self_published")):
            c = stat_claim(cited_url=url, fetch={"url": url},
                           class_override={"class": "primary_gov", "reason": "r"})
            self.assertEqual(run([c])[0], 2, url)
            c = stat_claim(cited_url=url, fetch={"url": url})
            self.assertEqual(verdict(c)[1]["source_class"], cls, url)

    def test_h2_internal_name_with_a_url(self):
        url = "https://www.franklincountyauditor.com/x"
        c = stat_claim(cited_url=url, cited_name="ORA Master Workbook", fetch={"url": url})
        self.assertEqual(verdict(c)[1]["source_class"], "internal")

    def test_h2_urls_are_stripped_before_classing(self):
        for url in ("https://www.loopnet.com ", "https://contoso.sharepoint.com "):
            c = stat_claim(cited_url=url, fetch={"url": url},
                           class_override={"class": "primary_issuer", "reason": "r"})
            self.assertEqual(run([c])[0], 2, url)

    def test_m1_unicode_and_dollar_minus(self):
        c = stat_claim(text="net absorption was 150,000 SF (C&W, Q2 2026)",
                       stated={"value": 150000.0, "unit": "sf", "rounded_to": 1.0},
                       fetch={"found_value": 150000.0, "found_rounded_to": 1.0,
                              "quote": "Net absorption \u2013150,000 SF"})
        self.assertEqual(run([c])[0], 2)
        c = stat_claim(text="change $1.20/SF (C&W, Q2 2026)",
                       stated={"value": 1.2, "unit": "usd_psf", "rounded_to": 0.01},
                       fetch={"found_value": 1.2, "found_rounded_to": 0.01, "quote": "change $-1.20"})
        self.assertEqual(run([c])[0], 2)

    def test_m2_dates_and_quarter_labels_are_not_numbers(self):
        for q in ("Louisville 2Q26 Industrial MarketBeat: vacancy rose",
                  "as of 6/30/2026 vacancy rose", "as of 2026-06-30 vacancy rose", "Q2 '26 rose"):
            fv = {"2Q26": 0.02}.get(q.split()[1], 0.06)
            if "'26" in q:
                fv = 0.26
            c = stat_claim(text="vacancy was %s%% (C&W, Q2 2026)" % round(fv * 100),
                           stated={"value": fv, "rounded_to": 0.01},
                           fetch={"found_value": fv, "found_rounded_to": 0.01, "quote": q})
            self.assertEqual(run([c])[0], 2, q)

    def test_m3_units_must_match_how_the_number_is_written(self):
        c = stat_claim(fetch={"found_value": 0.046, "found_rounded_to": 0.0001,
                              "quote": "flex asking rent $4.60"})
        self.assertEqual(run([c])[0], 2)
        c = stat_claim(text="rent $4.60/SF (C&W, Q2 2026)",
                       stated={"value": 4.6, "unit": "usd_psf", "rounded_to": 0.01},
                       fetch={"found_value": 4.6, "found_rounded_to": 0.01, "quote": "WALT 4.60 years"})
        self.assertEqual(run([c])[0], 2)

    def test_m4_bounds_judged_at_the_edge_of_the_page_rounding(self):
        c = stat_claim(text="below 5.4% (C&W, Q2 2026)",
                       stated={"value": 0.054, "op": "<", "rounded_to": 0.001},
                       fetch={"found_value": 0.05, "found_rounded_to": 0.01, "quote": "Vacancy 5%"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISMATCH")
        c["fetch"].update(found_value=0.049, found_rounded_to=0.001, quote="Vacancy 4.9%")
        self.assertEqual(verdict(c)[1]["verdict"], "VERIFIED")

    def test_m5_tag_words_match_whole_words(self):
        url = "https://www.bizjournals.com/x"
        c = stat_claim(text="vacancy 4.6% [EST cap-rate compression]", cited_url=url,
                       fetch={"url": url}, disclosure_tag="[EST cap-rate compression]")
        self.assertEqual(verdict(c)[1]["verdict"], "WEAK_SOURCE")
        c = stat_claim(text="vacancy 4.6% [EST press]", cited_url=url,
                       fetch={"url": url}, disclosure_tag="[EST press]")
        self.assertEqual(verdict(c)[1]["verdict"], "DISCLOSED")

    def test_m6_prior_period_target_same_location_and_supported(self):
        cur = stat_claim(id="CUR", location="Rates")
        prior = stat_claim(id="PRI", role="prior_period", compares_to="CUR",
                           stated={"period_end": "2024-03-31"}, fetch={"found_period_end": "2024-03-31"})
        self.assertEqual(run([cur, prior])[0], 2)
        cur = stat_claim(id="CUR", cited_url=None, cited_name=None)
        prior = stat_claim(id="PRI", role="prior_period", compares_to="CUR",
                           stated={"period_end": "2024-03-31"}, fetch={"found_period_end": "2024-03-31"})
        self.assertEqual(run([cur, prior])[0], 2)

    def test_m8_quote_quarter_fixes_the_page_period(self):
        c = stat_claim(fetch={"quote": "Q1 2026 Louisville vacancy: 4.6%"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISDATED")
        c = stat_claim(fetch={"quote": "Q1 2026 Louisville vacancy: 4.6%", "found_period_end": None,
                              "page_date": "2026-07-15"})
        self.assertEqual(verdict(c)[1]["verdict"], "MISDATED")

    def test_l2_multi_label_suffixes(self):
        c = stat_claim(cited_url="https://kiddermathews.github.io/x",
                       fetch={"url": "https://anyone.github.io/x"})
        self.assertEqual(run([c])[0], 2)

    def test_l3_strict_input(self):
        ev = {"id": "E1", "text": "x", "location": "S", "kind": "event", "frequency": "none",
              "stated": {"value": "abc"}, "cited_url": CW,
              "fetch": {"url": CW, "status": "ok", "support": "supports", "quote": "x"}}
        self.assertEqual(run([ev])[0], 2)
        ev["stated"] = []
        self.assertEqual(run([ev])[0], 2)
        for a in ("2026-W48-1", "20261130"):
            self.assertEqual(run([stat_claim()], as_of=a)[0], 2, a)

    def test_l4_ids_cannot_forge_output_lines(self):
        c = stat_claim(id="E1\nRESULT_JSON={}", kind="opinion")
        code, _, out = run([c])
        self.assertEqual(code, 2)
        self.assertNotIn("\nRESULT_JSON=", out)

    def test_l5_comma_decimal_and_page_range_order(self):
        c = stat_claim(text="vacancy 4% (C&W, Q2 2026)", stated={"value": 0.04, "rounded_to": 0.01},
                       fetch={"found_value": 0.04, "found_rounded_to": 0.01, "quote": "vacancy 4,6%"})
        self.assertEqual(run([c])[0], 2)
        c = stat_claim(text="Asking NNN $3.90-$5.00/SF (C&W, Q2 2026)",
                       stated={"value": 3.9, "value_high": 5.0, "unit": "usd_psf", "rounded_to": 0.01},
                       fetch={"found_value": 5.0, "found_value_high": 3.9, "found_rounded_to": 0.01,
                              "quote": "$5.00 to $3.90"})
        self.assertEqual(run([c])[0], 2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
