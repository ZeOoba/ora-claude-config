#!/usr/bin/env python3
"""Tests for hooks/lib/heavy_lock.py -- the machine-wide "one heavy test run at a time" lock.

Every test uses a private lock dir (ORA_HEAVY_LOCK_DIR), so the suite neither waits for nor
blocks a real run on this machine. Cross-process behaviour is tested with real processes:
the point of the lock is what happens BETWEEN processes, including when one is killed."""
import os
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "lib", "heavy_lock.py")
sys.path.insert(0, os.path.dirname(LIB))
import heavy_lock as hl  # noqa: E402

VARS = ("ORA_HEAVY_LOCK", "ORA_HEAVY_LOCK_DIR", "ORA_HEAVY_LOCK_HELD", "ORA_HEAVY_LOCK_WAIT",
        "CI", "GITHUB_ACTIONS")


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = {k: os.environ.pop(k, None) for k in VARS}
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["ORA_HEAVY_LOCK_DIR"] = self.tmp.name
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
            for s in (p.stdin, p.stdout):
                if s:
                    s.close()
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.tmp.cleanup()

    def holder(self, label="other run"):
        """A real process holding the lock through the `hold` command."""
        p = subprocess.Popen([sys.executable, LIB, "hold", "--label", label],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), "READY held")
        return p

    def overflow_holder(self):
        p = subprocess.Popen([sys.executable, LIB, "hold", "--label", "second", "--max-wait", "0"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.procs.append(p)
        self.assertEqual(p.stdout.readline().strip(), "READY overflow")
        return p

    def take(self, wait=0.0, **kw):
        self.msgs = []
        return hl.acquire("me", max_wait=wait, poll=0.05, say=self.msgs.append, **kw)


class Acquire(Base):
    def test_free_lock_is_held_then_released(self):
        a = self.take()
        self.assertEqual(a.state, "held")
        a.release()
        b = self.take()
        self.assertEqual(b.state, "held")
        b.release()

    def test_second_process_is_excluded_and_proceeds_at_the_cap(self):
        self.holder("long suite")
        self.overflow_holder()
        t0 = time.monotonic()
        a = self.take(wait=0.6)
        self.assertEqual(a.state, "timeout")
        self.assertGreaterEqual(time.monotonic() - t0, 0.5)
        self.assertIn("long suite", "\n".join(self.msgs))
        a.release()

    def test_waiter_gets_the_lock_when_the_holder_finishes(self):
        p = self.holder()
        p.stdin.close()
        a = self.take(wait=20)
        self.assertEqual(a.state, "held")
        a.release()

    def test_killed_holder_frees_the_lock(self):
        p = self.holder()
        p.kill()
        p.wait()
        a = self.take(wait=20)
        self.assertEqual(a.state, "held")
        a.release()

    def test_timeout_release_does_not_free_the_real_holder(self):
        self.holder()
        self.overflow_holder()
        self.take().release()
        self.assertEqual(self.take().state, "timeout")

    def test_overflow_opens_only_after_half_the_wait_and_admits_one(self):
        self.holder()
        t0 = time.monotonic()
        a = self.take(wait=2)
        self.assertEqual(a.state, "overflow")
        self.assertGreaterEqual(time.monotonic() - t0, 0.9)
        a.release()
        self.overflow_holder()
        self.assertEqual(self.take().state, "timeout")

    def test_sixteen_full_runs_drain_two_at_a_time_before_the_limit(self):
        """The case this lock exists for (2026-12-19), in minutes of arithmetic, not real waiting."""
        run = 11 * 60
        main_free, over_free = 0.0, hl.overflow_after(hl.DEFAULT_WAIT)
        for _ in range(16):
            if main_free <= over_free:
                start, main_free = main_free, main_free + run
            else:
                start, over_free = over_free, over_free + run
            self.assertLess(start, hl.DEFAULT_WAIT)

    def test_a_run_past_its_limit_still_marks_its_children_as_nested(self):
        self.holder()
        self.overflow_holder()
        a = self.take()
        self.assertEqual(a.state, "timeout")
        self.assertEqual(self.take(wait=30).state, "nested")
        a.release()
        self.assertNotIn("ORA_HEAVY_LOCK_HELD", os.environ)

    def test_surviving_child_does_not_keep_the_lock(self):
        """A test that outlives a killed gate must not block the next run."""
        code = ("import subprocess,sys;sys.path.insert(0,%r);import heavy_lock as h;"
                "h.acquire('p');"
                "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],"
                "close_fds=False,stdout=subprocess.DEVNULL);print(c.pid,flush=True);"
                "import time;time.sleep(60)" % os.path.dirname(LIB))
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        self.procs.append(p)
        child = int(p.stdout.readline())
        try:
            p.kill()
            p.wait()
            a = self.take(wait=10)
            self.assertEqual(a.state, "held")
            a.release()
        finally:
            os.kill(child, 9)

    def test_nested_run_does_not_wait_for_its_own_parent(self):
        a = self.take()
        self.assertEqual(os.environ.get("ORA_HEAVY_LOCK_HELD"), "1")
        b = self.take()
        self.assertEqual(b.state, "nested")
        b.release()
        self.assertEqual(os.environ.get("ORA_HEAVY_LOCK_HELD"), "1")
        a.release()
        self.assertNotIn("ORA_HEAVY_LOCK_HELD", os.environ)

    def test_ci_and_off_switch_skip_the_lock(self):
        self.holder()
        for var, val in (("CI", "true"), ("GITHUB_ACTIONS", "true"), ("ORA_HEAVY_LOCK", "off")):
            os.environ[var] = val
            self.assertEqual(self.take(wait=30).state, "off", var)
            del os.environ[var]

    def test_broken_lock_dir_fails_open(self):
        f = os.path.join(self.tmp.name, "a-file")
        open(f, "w").close()
        os.environ["ORA_HEAVY_LOCK_DIR"] = f
        a = self.take(wait=30)
        self.assertEqual(a.state, "error")
        self.assertIn("running without it", "\n".join(self.msgs))
        a.release()

    def test_wait_env_overrides_and_bad_value_is_ignored(self):
        self.holder()
        self.overflow_holder()
        os.environ["ORA_HEAVY_LOCK_WAIT"] = "0.1"
        t0 = time.monotonic()
        self.assertEqual(self.take(wait=60).state, "timeout")
        self.assertLess(time.monotonic() - t0, 20)
        for bad in ("soon", "nan", "inf", "-5"):
            os.environ["ORA_HEAVY_LOCK_WAIT"] = bad
            self.assertEqual(hl.wait_limit(7), 7, bad)


class Cli(Base):
    def run_cli(self, *args, **kw):
        return subprocess.run([sys.executable, LIB, *args], capture_output=True, text=True,
                              timeout=60, **kw)

    def test_run_passes_exit_code_args_and_nesting_marker(self):
        code = ("import os,sys;print(sys.argv[1:], os.environ.get('ORA_HEAVY_LOCK_HELD'));"
                "sys.exit(7)")
        r = self.run_cli("run", "--label", "x", "--", sys.executable, "-c", code, "a b", "--c")
        self.assertEqual(r.returncode, 7, r.stderr)
        self.assertEqual(r.stdout.strip(), "['a b', '--c'] 1")

    def test_run_still_runs_the_command_at_the_cap(self):
        self.holder()
        self.overflow_holder()
        r = self.run_cli("run", "--label", "x", "--max-wait", "0.2", "--",
                         sys.executable, "-c", "print('ran')")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ran"))
        self.assertIn("running anyway", r.stderr)

    def test_run_reports_a_missing_command(self):
        r = self.run_cli("run", "--label", "x", "--", "no-such-command-zz")
        self.assertEqual(r.returncode, 127)

    def test_hold_exits_while_waiting_if_its_parent_goes_away(self):
        self.holder()
        p = subprocess.Popen([sys.executable, LIB, "hold", "--label", "w", "--max-wait", "60"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True)
        self.procs.append(p)
        time.sleep(0.5)
        p.stdin.close()
        self.assertEqual(p.wait(timeout=20), 0)

    def test_status_names_the_holder(self):
        self.assertIn("free", self.run_cli("status").stdout)
        self.holder("big suite")
        self.assertIn("big suite", self.run_cli("status").stdout)


if __name__ == "__main__":
    unittest.main()
