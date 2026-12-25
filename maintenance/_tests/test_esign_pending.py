#!/usr/bin/env python3
"""Tests for maintenance/esign-pending.py. All titles are invented."""
import datetime as dt
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "esign-pending.py")
spec = importlib.util.spec_from_file_location("esign_pending", SCRIPT)
ep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ep)
A, D = "adobesign@adobesign.com", "dse_NA3@docusign.net"
TODAY = dt.date(2026, 12, 24)


def m(subject, received, sender=A):
    return {"subject": subject, "received": received, "sender": sender}


def run(*mail):
    return ep.analyze(list(mail), TODAY, 5)


class Pairing(unittest.TestCase):
    def test_unsigned_request_is_pending(self):
        out = run(m('Signature requested on "Auth letter"', "2026-12-15T20:45:05.000Z"))
        self.assertEqual(out["pending"][0]["business_days"], 7)
        self.assertEqual(out["pending"][0]["waiting_on"], "us")
        self.assertEqual(out["pending"][0]["title"], "Auth letter")

    def test_every_completion_wording_closes(self):
        for s in ('Completed: "Lease 1"', 'You signed: "Lease 1"', 'Completed: You\'re copied on "Lease 1"',
                  "Completed: Lease 1"):
            out = run(m('Signature requested on "Lease 1"', "2026-12-01T12:00:00Z"),
                      m(s, "2026-12-02T12:00:00Z"))
            self.assertEqual((out["pending"], out["closed"]), ([], 1), s)

    def test_docusign_pair_and_unsigned(self):
        r = m("Complete with Docusign: Second Amendment.pdf", "2026-12-01T12:00:00Z", D)
        self.assertEqual(len(run(r)["pending"]), 1)
        self.assertEqual(run(r, m("Completed: Complete with Docusign: Second Amendment.pdf",
                                  "2026-12-01T13:00:00Z", D))["pending"], [])

    def test_reused_title_older_completion_does_not_close_newer_request(self):
        out = run(m('Signature requested on "misc"', "2026-11-20T12:00:00Z"),
                  m('Completed: "misc"', "2026-11-21T12:00:00Z"),
                  m('Signature requested on "misc"', "2026-12-10T12:00:00Z"))
        self.assertEqual([p["requested"] for p in out["pending"]], ["2026-12-10"])

    def test_reminder_does_not_reset_the_clock(self):
        out = run(m('Signature requested on "X"', "2026-12-01T12:00:00Z"),
                  m('Reminder: Signature requested on "X"', "2026-12-23T12:00:00Z"))
        self.assertEqual(out["pending"][0]["requested"], "2026-12-01")

    def test_copied_waits_on_another_signer(self):
        out = run(m("Pat Doe has copied you on PSA 1.", "2026-12-01T12:00:00Z"))
        self.assertEqual(out["pending"][0]["waiting_on"], "another signer")
        self.assertEqual(run(m("Pat Doe has copied you on PSA 1.", "2026-12-01T12:00:00Z"),
                             m('Completed: You\'re copied on "PSA 1"', "2026-12-01T13:00:00Z"))["pending"], [])

    def test_young_request_not_pending(self):
        out = run(m('Signature requested on "X"', "2026-12-21T18:00:00Z"))
        self.assertEqual((out["pending"], len(out["young"])), ([], 1))

    def test_two_requests_one_completion_is_reported(self):
        out = run(m('Signature requested on "Amendment"', "2026-12-01T12:00:00Z"),
                  m('Signature requested on "Amendment"', "2026-12-03T12:00:00Z"),
                  m('Completed: "Amendment"', "2026-12-04T12:00:00Z"))
        self.assertIn("check", out["pending"][0])

    def test_signed_and_completed_notices_count_as_one_signing(self):
        reqs = [m('Signature requested on "A"', "2026-12-01T12:00:00Z"),
                m('Signature requested on "A"', "2026-12-02T12:00:00Z")]
        both = [m('You signed: "A"', "2026-12-03T12:00:00Z"), m('Completed: "A"', "2026-12-03T13:00:00Z")]
        self.assertEqual(len(run(*reqs, *both)["pending"]), 1)
        self.assertEqual(run(reqs[0], *both)["pending"], [])

    def test_completion_from_before_the_window_settles_nothing_later(self):
        out = run(m('Completed: "A"', "2026-11-20T12:00:00Z"),
                  m('Signature requested on "A"', "2026-12-01T12:00:00Z"),
                  m('Signature requested on "A"', "2026-12-02T12:00:00Z"),
                  m('Completed: "A"', "2026-12-03T12:00:00Z"))
        self.assertEqual(len(out["pending"]), 1)

    def test_newer_request_does_not_hide_an_older_open_one(self):
        out = run(m('Signature requested on "A"', "2026-12-01T12:00:00Z"),
                  m('Signature requested on "A"', "2026-12-02T12:00:00Z"),
                  m('Completed: "A"', "2026-12-03T12:00:00Z"),
                  m('Signature requested on "A"', "2026-12-22T12:00:00Z"))
        self.assertEqual((len(out["pending"]), len(out["young"])), (1, 1))
        self.assertIn("check", out["pending"][0])

    def test_signed_then_completed_weeks_later_is_one_signing(self):
        out = run(m('Signature requested on "A"', "2026-11-20T12:00:00Z"),
                  m('You signed: "A"', "2026-11-21T12:00:00Z"),
                  m('Signature requested on "A"', "2026-12-01T12:00:00Z"),
                  m('Completed: "A"', "2026-12-10T12:00:00Z"))
        self.assertEqual([p["requested"] for p in out["pending"]], ["2026-12-01"])

    def test_completion_repeating_the_whole_request_subject_closes_it(self):
        for s in ("Please DocuSign Doc.pdf", "Please sign: Doc", "Signature requested: Doc",
                  "Action Required: Please DocuSign: Doc", 'Signature requested on "Doc"'):
            for how in ("Completed: ", "Voided: "):
                out = run(m(s, "2026-12-01T12:00:00Z"), m(how + s, "2026-12-02T12:00:00Z"))
                self.assertEqual((out["pending"], out["young"]), ([], []), how + s)

    def test_expiry_without_its_request_and_unlisted_sender_are_reported(self):
        self.assertEqual(len(run(m('Expired: "Old"', "2026-12-20T12:00:00Z"))["ended"]), 1)
        out = run(m('Signature requested on "X"', "2026-12-01T12:00:00Z", "sign@example.com"),
                  m("Review and approve: Lease.pdf", "2026-12-01T12:00:00Z"))
        self.assertEqual(len(out["check_unclassified"]), 2)

    def test_signed_by_us_then_declined_is_reported(self):
        base = [m('Signature requested on "A"', "2026-12-01T12:00:00Z"), m('You signed: "A"', "2026-12-02T12:00:00Z")]
        end = m('Declined: "A"', "2026-12-15T12:00:00Z")
        self.assertEqual(len(run(*base, end)["ended"]), 1)
        self.assertEqual(run(*base, m('Completed: "A"', "2026-12-03T12:00:00Z"), end)["ended"], [])

    def test_reminder_is_not_a_second_request(self):
        out = run(m('Signature requested on "A"', "2026-12-01T12:00:00Z"),
                  m('Reminder: Signature requested on "A"', "2026-12-02T12:00:00Z"),
                  m('Completed: "A"', "2026-12-03T12:00:00Z"))
        self.assertEqual((out["pending"], out["closed"]), ([], 1))

    def test_expired_or_declined_is_reported_for_two_weeks_only(self):
        for s in ('Expired: "A"', 'Declined: "A"', '"A" has been canceled', '"A" has expired',
                  "Voided: Complete with Docusign: A"):
            r = m('Signature requested on "A"', "2026-11-20T12:00:00Z")
            new, old = run(r, m(s, "2026-12-15T12:00:00Z")), run(r, m(s, "2026-12-01T12:00:00Z"))
            self.assertEqual((new["pending"], [e["title"] for e in new["ended"]]), ([], ["A"]), s)
            self.assertEqual((old["pending"], old["ended"]), ([], []), s)

    def test_other_request_wordings(self):
        for s in ("Please sign: Doc", "Signature requested: Doc", "Please DocuSign Doc",
                  'Action Required: Signature requested on "Doc"', "Please DocuSign: Doc"):
            self.assertEqual([p["title"] for p in run(m(s, "2026-12-01T12:00:00Z"))["pending"]], ["Doc"], s)

    def test_unknown_signing_subject_is_flagged(self):
        out = run(m("Your document awaits signing", "2026-12-23T12:00:00Z"))
        self.assertEqual(out["check_unclassified"], ["Your document awaits signing"])

    def test_display_name_sender_is_an_error_not_a_silent_drop(self):
        with self.assertRaises(ValueError):
            run(m('Signature requested on "X"', "2026-12-01T12:00:00Z", "Adobe Acrobat Sign"))

    def test_other_senders_ignored_and_unknown_subject_reported(self):
        out = run(m('Signature requested on "X"', "2026-12-01T12:00:00Z", "a@notadobesign.com"),
                  m("Your weekly digest", "2026-12-01T12:00:00Z"))
        self.assertEqual((out["pending"], out["unclassified"], out["ignored"], out["check_unclassified"]),
                         ([], ["Your weekly digest"], 1, ['Signature requested on "X"']))


class Cli(unittest.TestCase):
    def cli(self, *a):
        return subprocess.run([sys.executable, SCRIPT, *a], capture_output=True, text=True)

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "m.json")
            for mail, code in (([], 0), ([m('Signature requested on "X"', "2026-12-01T12:00:00Z")], 2),
                               ({"not": "a list"}, 1), ([{"subject": "x"}], 1)):
                with open(p, "w") as f:
                    json.dump(mail, f)
                self.assertEqual(self.cli("--mail", p, "--today", "2026-12-24").returncode, code, mail)
        self.assertEqual(self.cli("--mail", "nope.json", "--today", "2026-12-24").returncode, 1)
        self.assertEqual(self.cli("--today", "2026-12-24").returncode, 1)
        self.assertEqual(self.cli("--mail", "x").returncode, 1)

    def test_age(self):
        self.assertEqual(self.cli("--age", "2026-12-18", "--today", "2026-12-21").stdout.strip(), "1")
        self.assertEqual(self.cli("--age", "2026-12-24", "--today", "2026-12-24").stdout.strip(), "0")
        # 01:30 UTC Tuesday is Monday evening in New York.
        self.assertEqual(self.cli("--age", "2026-12-22T01:30:00Z", "--today", "2026-12-24").stdout.strip(), "3")


if __name__ == "__main__":
    unittest.main()
