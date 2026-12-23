#!/usr/bin/env python3
"""Tests for dq-warn-gate.py (stdlib unittest; synthetic flags only)."""
import json
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dq-warn-gate.py')


def flag(entity='suite-1', field='annualRent', issue='zero rent', raw='', severity='warn'):
    return {'entity': entity, 'field': field, 'issue': issue, 'rawValue': raw, 'severity': severity}


class Gate(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.snap = os.path.join(self.dir.name, 'snap.json')
        self.base = os.path.join(self.dir.name, 'state', 'base.json')

    def write(self, flags):
        with open(self.snap, 'w', encoding='utf-8') as f:
            json.dump({'dataQuality': flags}, f)

    def run_gate(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding='utf-8')

    def check(self, flags):
        self.write(flags)
        r = self.run_gate('check', self.snap, self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def commit(self, out):
        return self.run_gate('commit', self.snap, self.base, re.search(r'DIGEST: (\w+)', out).group(1))

    def seed(self, flags):
        self.assertEqual(self.commit(self.check(flags)).returncode, 0)

    def test_first_run_emails_then_same_list_is_quiet(self):
        out = self.check([flag()])
        self.assertIn('BASELINE: missing', out)
        self.assertIn('VERDICT: email', out)
        self.assertEqual(self.commit(out).returncode, 0)
        out = self.check([flag()])
        self.assertIn('COUNTS: new=0 changed=0 known=1 resolved=0', out)
        self.assertIn('VERDICT: quiet', out)

    def test_check_alone_never_marks_a_warning_as_seen(self):
        self.check([flag()])
        self.assertIn('VERDICT: email', self.check([flag()]))

    def test_new_warning_emails(self):
        self.seed([flag()])
        out = self.check([flag(), flag(entity='suite-2')])
        self.assertIn('new=1 changed=0 known=1', out)
        self.assertIn('VERDICT: email', out)

    def test_second_warning_on_the_same_field_is_new(self):
        self.seed([flag()])
        out = self.check([flag(), flag(issue='rent is negative')])
        self.assertIn('new=1 changed=0 known=1', out)
        self.assertIn('VERDICT: email', out)

    def test_changed_number_raw_value_or_severity_emails(self):
        self.seed([flag(issue='gap $100', raw='5')])
        for f in (flag(issue='gap $101', raw='5'), flag(issue='gap $100', raw='6'),
                  flag(issue='gap $100', raw='5', severity='error')):
            self.seed([flag(issue='gap $100', raw='5')])
            out = self.check([f])
            self.assertIn('new=0 changed=1 known=0 resolved=0', out)
            self.assertIn('VERDICT: email', out)

    def test_elapsed_days_alone_do_not_email_but_the_date_does(self):
        self.seed([flag(issue='ended 2020-01-01 (12d ago)')])
        self.assertIn('VERDICT: quiet', self.check([flag(issue='ended 2020-01-01 (19d ago)')]))
        self.assertIn('VERDICT: email', self.check([flag(issue='ended 2020-01-02 (12d ago)')]))

    def test_resolved_is_quiet_and_a_recurrence_emails(self):
        self.seed([flag(), flag(entity='suite-2')])
        out = self.check([flag()])
        self.assertIn('known=1 resolved=1', out)
        self.assertIn('VERDICT: quiet', out)
        self.assertEqual(self.commit(out).returncode, 0)
        self.assertIn('VERDICT: email', self.check([flag(), flag(entity='suite-2')]))

    def test_a_return_after_a_failed_send_emails(self):
        a, b = flag(), flag(entity='suite-2')
        self.seed([a])
        self.assertIn('VERDICT: email', self.check([b]))  # send fails: no commit
        out = self.check([a])
        self.assertIn('new=1', out)
        self.assertIn('VERDICT: email', out)

    def test_a_second_identical_warning_emails(self):
        self.seed([flag()])
        out = self.check([flag(), flag()])
        self.assertIn('new=1 changed=0 known=1', out)
        self.assertIn('VERDICT: email', out)
        self.assertEqual(self.commit(out).returncode, 0)
        self.assertIn('VERDICT: quiet', self.check([flag(), flag()]))
        self.assertIn('known=1 resolved=1', self.check([flag()]))

    def test_a_failed_write_leaves_no_temp_file(self):
        out = self.check([flag()])
        os.makedirs(self.base)  # the final rename cannot replace a folder
        self.assertEqual(self.commit(out).returncode, 2)
        self.assertEqual(os.listdir(os.path.dirname(self.base)), ['base.json'])

    def test_info_is_ignored_and_any_other_severity_counts(self):
        self.assertIn('VERDICT: quiet', self.check([flag(severity='info')]))
        for sev in ('warn', 'error', 'WARN', None):
            self.assertIn('VERDICT: email', self.check([flag(severity=sev)]))

    def test_order_does_not_matter(self):
        a, b = flag(), flag(entity='suite-2')
        self.seed([a, b])
        self.assertIn('VERDICT: quiet', self.check([b, a]))

    def test_unreadable_baseline_emails(self):
        self.seed([flag()])
        for bad in ('{', '[]', '{}', '{"warnings": 3}', '{"warnings": [1]}'):
            with open(self.base, 'w', encoding='utf-8') as f:
                f.write(bad)
            out = self.check([flag()])
            self.assertIn('BASELINE: unreadable', out)
            self.assertIn('VERDICT: email', out)

    def test_malformed_snapshot_gives_no_verdict(self):
        for doc in ('{', '[]', '{}', '{"dataQuality": null}', '{"dataQuality": ["x"]}'):
            with open(self.snap, 'w', encoding='utf-8') as f:
                f.write(doc)
            r = self.run_gate('check', self.snap, self.base)
            self.assertEqual(r.returncode, 2)
            self.assertNotIn('VERDICT', r.stdout)

    def test_commit_refuses_when_the_snapshot_moved(self):
        self.seed([flag()])
        out = self.check([flag(), flag(entity='suite-2')])
        self.write([flag(), flag(entity='suite-2'), flag(entity='suite-3')])
        self.assertEqual(self.commit(out).returncode, 2)
        self.assertIn('new=2', self.check([flag(), flag(entity='suite-2'), flag(entity='suite-3')]))

    def test_commit_refuses_when_a_warning_was_duplicated_after_check(self):
        out = self.check([flag()])
        self.write([flag(), flag()])
        self.assertEqual(self.commit(out).returncode, 2)

    def test_non_ascii_text_survives(self):
        f = flag(issue='vacant — confirm')
        self.assertIn('vacant — confirm', self.check([f]))
        self.seed([f])
        self.assertIn('VERDICT: quiet', self.check([f]))


if __name__ == '__main__':
    unittest.main()
