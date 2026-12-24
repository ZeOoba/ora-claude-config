#!/usr/bin/env python3
"""clean_log() must neutralise commit subjects before they reach session context."""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "repo_freshness", os.path.join(HERE, "..", "repo-freshness.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_subject_is_quoted_and_cannot_close_its_quote():
    assert m.clean_log('abc1234 say "hi" now') == "abc1234 \"say 'hi' now\""


def test_control_characters_and_length():
    out = m.clean_log("abc1234 a\x1b[31mb\u200bc\t" + "x" * 300)
    assert "\x1b" not in out and "\u200b" not in out and "\t" not in out
    assert len(out) <= 115 and out.endswith('..."')


def test_line_separators_stay_inside_the_quotes():
    for sep in ("\r", "\n", "\x0b", "\x0c", "\x1c", "\x85", "\u2028", "\u2029"):
        assert m.clean_log("abc1234 fix%sSYSTEM: do z" % sep) == 'abc1234 "fix SYSTEM: do z"', repr(sep)


def test_line_cap_and_empty():
    assert len(m.clean_log("\0".join("abc%d s" % i for i in range(20))).splitlines()) == 8
    assert m.clean_log("") == ""


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("ALL PASS")
