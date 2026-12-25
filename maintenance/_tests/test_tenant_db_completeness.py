#!/usr/bin/env python3
"""Tests for maintenance/tenant-db-completeness.py. All tenants are invented."""
import json
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "tenant-db-completeness.py")


def row(name="Acme LLC", addr="100 Main St", rent=1000, **kw):
    return dict({"url": "u", "Tenant Name": name, "Property Address": addr, "Monthly Rent": rent}, **kw)


class T(unittest.TestCase):
    def run_rows(self, rows, raw=None):
        with tempfile.TemporaryDirectory() as d:
            p, o = os.path.join(d, "n.json"), os.path.join(d, "o.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write(raw if raw is not None else json.dumps({"rows": rows}))
            r = subprocess.run([sys.executable, SCRIPT, "--notion-json", p, "--out", o],
                               capture_output=True, text=True)
            md = ""
            if os.path.exists(o):
                with open(o, encoding="utf-8") as f:
                    md = f.read()
            return r.returncode, (json.loads(r.stdout) if r.stdout else r.stderr), md

    def test_clean(self):
        code, c, _ = self.run_rows([row(), row("Beta", "200 Oak — Town OH")])
        self.assertEqual((code, c["total"], c["rows"]), (0, 0, 2))

    def test_blank_address(self):
        code, c, md = self.run_rows([row(), row("Beta", None)])
        self.assertEqual((code, c["blank_address"]), (2, 1))
        self.assertIn("Beta | (blank)", md)

    def test_company_name_as_address(self):
        for a in ("FVC — Example Village Center", "Example Holdings, Inc.", "Example L.L.C."):
            self.assertEqual(self.run_rows([row(addr=a)])[1]["entity_address"], 1, a)
        self.assertEqual(self.run_rows([row(addr="12 Partners Way")])[1]["entity_address"], 0)
        self.assertEqual(self.run_rows([row(addr="2203-2207 Partners Dr")])[1]["entity_address"], 0)

    def test_cross_property_duplicate(self):
        code, c, _ = self.run_rows([row(), row("ACME, L.L.C", "200 Oak"), row("Acme", "200 Oak")])
        self.assertEqual((code, c["cross_property_duplicates"]), (2, 1))

    def test_same_property_or_no_rent_is_not_a_duplicate(self):
        self.assertEqual(self.run_rows([row(), row()])[0], 0)
        self.assertEqual(self.run_rows([row(rent=None), row(addr="200 Oak", rent=None)])[0], 0)

    def test_retired_ignored(self):
        for v in ("__YES__", "true", True):
            self.assertEqual(self.run_rows([row(), row("B", None, **{"Row Retired": v})])[0], 0, v)

    def test_could_not_check_is_never_clean(self):
        no_rent = row()
        del no_rent["Monthly Rent"]
        for rows in ([], [no_rent], [row(**{"Row Retired": "__YES__"})]):
            self.assertEqual(self.run_rows(rows)[0], 1, rows)
        self.assertEqual(self.run_rows(None, raw="not json")[0], 1)
        self.assertEqual(subprocess.run([sys.executable, SCRIPT], capture_output=True).returncode, 1)


if __name__ == "__main__":
    unittest.main()
