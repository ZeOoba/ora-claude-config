"""task-folder-backup-completeness-probe.py: a `.bak` copy of a git-tracked file is not a gap.

2026-12-14: 197 of the probe's 210 findings were `.bak` copies whose original is tracked,
which buried the one real gap (an engine script with no backup). Runs against a real throwaway git
repo, so check-ignore / ls-files behave as they do live.
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "tfbc", os.path.join(HERE, "..", "task-folder-backup-completeness-probe.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class BakCopies(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = os.path.realpath(self._tmp.name)
        # Inside a git hook GIT_DIR etc. are set and would point every call at the real repo.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        p = mock.patch.dict(os.environ, self.env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self._git("init", "-q")
        self._write(".gitignore", "/scheduled-tasks/*/*\n!/scheduled-tasks/*/SKILL.md\n")
        self._write("scheduled-tasks/t/SKILL.md", "spec")
        self._git("add", ".")

    def _git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, env=self.env)

    def _write(self, rel, body="x"):
        p = os.path.join(self.repo, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(body)

    def _unbacked(self, *names):
        cands = []
        for n in names:
            rel = "scheduled-tasks/t/" + n
            self._write(rel)
            cands.append(("t", os.path.join(self.repo, *rel.split("/")), rel))
        tracked = probe.tracked_paths(self.repo)
        return [r.rsplit("/", 1)[1] for _, r in probe.find_unbacked(cands, set(), self.repo, tracked)]

    def test_bak_of_tracked_original_is_not_a_finding(self):
        self.assertEqual([], self._unbacked(
            "SKILL.md.bak", "SKILL.md.bak-2026-10-06-model-sonnet55", "SKILL.md.bak_2",
            "SKILL.md.bak-2026-10-30-v2.10", "SKILL.md.bak-2026-11-03-v2.13-buybox"))

    def test_bak_of_untracked_original_still_flags(self):
        self.assertEqual(["engine.py", "engine.py.bak-1"], self._unbacked("engine.py", "engine.py.bak-1"))

    def test_bak_with_no_original_still_flags(self):
        self.assertEqual(["gone.ps1.bak-1"], self._unbacked("gone.ps1.bak-1"))

    def test_lookalike_names_still_flag(self):
        names = ["SKILL.md.bak-engine-v2.py", "SKILL.md.bak.ps1", "SKILL.md.baker", "bak-notes.md"]
        self.assertEqual(names, self._unbacked(*names))

    def test_bak_of_tracked_but_deleted_original_still_flags(self):
        os.remove(os.path.join(self.repo, "scheduled-tasks", "t", "SKILL.md"))
        self.assertEqual(["SKILL.md.bak-1"], self._unbacked("SKILL.md.bak-1"))

    def test_unknown_tracked_set_excuses_nothing(self):
        self._write("scheduled-tasks/t/SKILL.md.bak-1")
        rel = "scheduled-tasks/t/SKILL.md.bak-1"
        c = [("t", os.path.join(self.repo, *rel.split("/")), rel)]
        self.assertEqual([("t", rel)], probe.find_unbacked(c, set(), self.repo, None))

    def test_tracked_paths_returns_none_when_git_fails(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(probe.tracked_paths(os.path.join(d, "missing")))
            self.assertIsNone(probe.tracked_paths(d))  # exists, not a repo: git exits 128


if __name__ == "__main__":
    r = unittest.main(verbosity=1, exit=False).result
    sys.exit(0 if r.wasSuccessful() and r.testsRun else 1)
