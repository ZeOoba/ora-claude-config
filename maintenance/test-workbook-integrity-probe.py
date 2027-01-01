#!/usr/bin/env python3
"""workbook-integrity-probe.py: "clean" means targets were checked and all are relative."""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("probe", os.path.join(HERE, "workbook-integrity-probe.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def status(target=None):
    path = os.path.join(tempfile.mkdtemp(), "book.xlsx")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", "<worksheet/>")
        if target:
            z.writestr("xl/worksheets/_rels/sheet1.xml.rels", '<Relationship Id="r1" Target="%s"/>' % target)
    return probe.probe(path)["status"]


class Probe(unittest.TestCase):
    def test_relative_is_clean_and_absolute_is_corrupt(self):
        self.assertEqual(status("../comments1.xml"), "clean")
        self.assertEqual(status("/xl/comments1.xml"), "corrupt")

    def test_nothing_to_check_is_not_clean(self):
        self.assertEqual(status(), "unevaluated")

    def test_only_external_links_is_not_clean(self):
        self.assertEqual(status('https://example.com" TargetMode="External'), "unevaluated")

    def test_unreadable_part_is_not_clean(self):
        path = os.path.join(tempfile.mkdtemp(), "book.xlsx")
        rel = '<Relationship Id="r1" Target="%s"/>'
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("xl/worksheets/_rels/sheet1.xml.rels", rel % "../comments1.xml")
            z.writestr("xl/worksheets/_rels/sheet2.xml.rels", rel % "/xl/BADCRC.xml")
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:  # same length, so only the checksum fails
            f.write(data.replace(b"BADCRC", b"BROKEN"))
        self.assertEqual(probe.probe(path)["status"], "unevaluated")

    def test_missing_file_is_not_clean(self):
        self.assertEqual(probe.probe("no-such-file.xlsx")["status"], "unevaluated")


if __name__ == "__main__":
    unittest.main()
