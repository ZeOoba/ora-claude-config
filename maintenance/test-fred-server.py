#!/usr/bin/env python3
"""fred_latest must return a real value: FRED reports "." for a day with none, such as a holiday.
No network and no third-party packages: `mcp` and `httpx` are replaced with stand-ins."""
import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

SERVER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "mcp-servers", "fred", "server.py")


class FakeMCP:
    def __init__(self, name):
        pass

    def tool(self):
        return lambda fn: fn


def load():
    fast = types.ModuleType("mcp.server.fastmcp")
    fast.FastMCP = FakeMCP
    fakes = {"mcp": types.ModuleType("mcp"), "mcp.server": types.ModuleType("mcp.server"),
             "mcp.server.fastmcp": fast, "httpx": types.ModuleType("httpx")}
    spec = importlib.util.spec_from_file_location("fred_server", SERVER)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, fakes):
        spec.loader.exec_module(module)
    return module


class FredLatest(unittest.TestCase):
    def latest(self, observations, info=None):
        server = load()
        replies = {"series/observations": observations,
                   "series": info if info is not None else {"seriess": [{"units": "Percent"}]}}
        server._get = lambda path, params: replies[path]
        return server.fred_latest("DGS10")

    def test_skips_days_with_no_value(self):
        got = self.latest({"observations": [{"date": "2026-12-25", "value": "."},
                                            {"date": "2026-12-24", "value": "4.10"}]})
        self.assertEqual(got, {"series_id": "DGS10", "date": "2026-12-24", "value": "4.10", "units": "Percent"})

    def test_zero_is_a_value(self):
        self.assertEqual(self.latest({"observations": [{"date": "2026-12-24", "value": "0"}]})["value"], "0")

    def test_no_published_value_gives_a_note_not_a_number(self):
        for rows in ([], [{"date": "2026-12-25", "value": "."}]):
            self.assertEqual(list(self.latest({"observations": rows})), ["note"])

    def test_errors_pass_through_and_missing_units_do_not_hide_the_value(self):
        self.assertEqual(self.latest({"error": "x"}), {"error": "x"})
        got = self.latest({"observations": [{"date": "2026-12-24", "value": "4.10"}]}, {"error": "x"})
        self.assertEqual((got["value"], got["units"]), ("4.10", None))


if __name__ == "__main__":
    unittest.main()
