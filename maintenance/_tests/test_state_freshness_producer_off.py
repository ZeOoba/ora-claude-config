"""state-freshness-probe.py: output of a task that is switched off is [OFF], not [STALE].

2026-12-14: most of the probe's findings came from tasks Gabriel had deliberately disabled one
by one, which the whole-fleet pause test cannot see. The excuse is narrow: every producer must be
registered AND disabled, and the task's last run must have written the file, so a detector that was
already broken while its task was on still alarms.
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sfp_off", os.path.join(HERE, "..", "state-freshness-probe.py"))
sfp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sfp)

H = 3600.0
NOW = 1_800_000_000.0
NAME = "wake-cause.json"
TASK = "ora-health-guard"


def iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(epoch)) + ".123Z"


def task(tid=TASK, enabled=False, last=NOW - 800 * H):
    return {"id": tid, "cronExpression": "0 5 * * 1", "enabled": enabled,
            "lastRunAt": iso(last) if last else None}


class ProducerOff(unittest.TestCase):
    def off(self, tasks, mtime=NOW - 801 * H, name=NAME):
        return sfp.producer_off(name, mtime, {t["id"]: t for t in tasks} if tasks is not None else None)

    def test_disabled_producer_excuses(self):
        self.assertTrue(self.off([task()]))

    def test_enabled_producer_does_not(self):
        self.assertFalse(self.off([task(enabled=True)]))

    def test_missing_enabled_field_counts_as_enabled(self):
        t = task()
        del t["enabled"]
        self.assertFalse(self.off([t]))

    def test_unregistered_producer_does_not(self):
        self.assertFalse(self.off([task("ora-other")]))

    def test_unreadable_registry_does_not(self):
        self.assertFalse(self.off(None))

    def test_already_stale_when_task_last_ran_does_not(self):
        self.assertFalse(self.off([task(last=NOW - 100 * H)], mtime=NOW - 800 * H))

    def test_last_run_that_wrote_nothing_does_not(self):
        # weekly producer: the file is from the run before (168h), so the final run was broken
        self.assertFalse(self.off([task()], mtime=NOW - 968 * H))

    def test_grace_is_24h_in_utc(self):
        # 22h / 26h bracket also fails if lastRunAt is parsed as local time instead of UTC
        self.assertTrue(self.off([task()], mtime=NOW - 822 * H))
        self.assertFalse(self.off([task()], mtime=NOW - 826 * H))

    def test_every_producer_must_be_off(self):
        saved = dict(sfp.PRODUCER_TASKS)
        sfp.PRODUCER_TASKS[NAME] = (TASK, "ora-second")
        try:
            self.assertTrue(self.off([task(), task("ora-second")]))
            self.assertFalse(self.off([task(), task("ora-second", enabled=True)]))
            self.assertFalse(self.off([task()]))
        finally:
            sfp.PRODUCER_TASKS.clear()
            sfp.PRODUCER_TASKS.update(saved)

    def test_missing_or_bad_last_run_does_not(self):
        self.assertFalse(self.off([task(last=None)]))
        t = task()
        t["lastRunAt"] = "garbage"
        self.assertFalse(self.off([t]))

    def test_unmapped_file_does_not(self):
        self.assertFalse(self.off([task()], name="unknown.log"))

    def test_map_entries_are_not_muted_elsewhere(self):
        for name, producers in sfp.PRODUCER_TASKS.items():
            self.assertTrue(producers, name)
            self.assertNotIn(name, sfp.NOT_PERIODIC)
            self.assertNotIn(name, sfp.PAUSE_INDEPENDENT)


class EndToEnd(unittest.TestCase):
    def run_main(self, enabled):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "_state"))
            f = os.path.join(d, "_state", NAME)
            open(f, "w").close()
            old = time.time() - 800 * H
            os.utime(f, (old, old))
            reg = os.path.join(d, "scheduled-tasks.json")
            with open(reg, "w", encoding="utf-8") as fh:
                json.dump({"scheduledTasks": [task(enabled=enabled, last=old + 60), task("ora-live", True)]}, fh)
            saved = sfp.HERE, sfp.fleet_pause.discover_registry, sfp.WATCH_GLOBS
            sfp.HERE, sfp.fleet_pause.discover_registry = d, lambda store: reg
            sfp.WATCH_GLOBS = ("_state/*.json",)
            try:
                return sfp.main()
            finally:
                sfp.HERE, sfp.fleet_pause.discover_registry, sfp.WATCH_GLOBS = saved

    def test_off_producer_exits_0_and_on_producer_exits_1(self):
        self.assertEqual(0, self.run_main(False))
        self.assertEqual(1, self.run_main(True))


if __name__ == "__main__":
    r = unittest.main(verbosity=1, exit=False).result
    sys.exit(0 if r.wasSuccessful() and r.testsRun else 1)
