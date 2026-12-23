#!/usr/bin/env python3
"""Tests for git-prepush-hook-tests-gate.py — the pre-push gate that runs the FULL
tracked test suite (every folder in its TEST_ROOTS) and blocks a
push when any test genuinely fails.

Fully isolated: TESTS_DIR_OVERRIDE points discovery at a throwaway fixture directory
(never the real hooks/tests/), and the override-token sessions root is redirected via
ORA_OVERRIDE_SESSIONS_DIR (the same test seam the doctrine gate uses), so this suite
never touches the real hooks/sessions/ or the canonical event_log.md.

WHY THIS GATE EXISTS: commit 7d01eff rewrote shared-checkout-guard.py's attribution
logic but left its own test asserting the PRE-fix contract — a behavior-changing hook
fix landed without its test updated in the same commit, and nothing but a human
manually running the suite would ever have caught it. Run: python
test-git-prepush-hook-tests-gate.py (exit 0 = pass)
"""
import contextlib
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import glob
import importlib.util
import io
import json
import os
import stat
import subprocess
import time
import sys
import tempfile
from datetime import datetime, timedelta

# Token tests need a session kind that may spend one. Without this, a run from a Desktop session
# has no record for the made-up session ids below, and every token is refused (fail closed).
os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
os.environ["ORA_SESSION_STORE_DIRS"] = os.path.join(tempfile.gettempdir(), "ora-no-session-store")

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The gate under test reads ORA_GATE_MAX_PARALLEL; CI sets it for the outer run, and
# this file inherits it. Unset it so the concurrency assertions below see the default
# pool; the override's own tests set it explicitly (2026-11-06 review nit).
os.environ.pop("ORA_GATE_MAX_PARALLEL", None)
# main() queues big runs on the machine-wide heavy-run lock; a hand run of this file must not
# wait for (or block) a real suite. The wiring has its own tests below, on a stub.
os.environ["ORA_HEAVY_LOCK"] = "off"

spec = importlib.util.spec_from_file_location(
    "gt", os.path.join(HOOKS, "git-prepush-hook-tests-gate.py"))
gt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gt)

SESSION = "test-session-0002"
results = []


def expect(label, cond, detail=""):
    results.append((bool(cond), label))
    if not cond:
        print("  FAIL: %s %s" % (label, detail))


def mint(root, session_id, content, name=None):
    name = name or gt.HOOK_TEST_FAILURE.name
    d = os.path.join(root, session_id, "overrides")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


def good_token(session_id=SESSION):
    return ("scope: hook-test-failure\n"
            "session: %s\n"
            "reason: Gabriel approved pushing despite a known-flaky test\n"
            % session_id)


def write_dummy_test(root, basename, body):
    path = os.path.join(root, basename)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    return path


# --- fixture: a throwaway tests/ directory with 3 dummy test files -----------------
fixture_root = tempfile.mkdtemp(prefix="gt-fixture-")
write_dummy_test(fixture_root, "test-good.py", "print('ok')\n")
write_dummy_test(fixture_root, "test-bad.py",
                  "print('boom: assertion failed')\nimport sys; sys.exit(1)\n")
write_dummy_test(fixture_root, "test-envskip.py",
                  "print('CANNOT RUN: fixture terms file unreadable')\n"
                  "import sys; sys.exit(1)\n")
# A non-matching file (no test- prefix) must NOT be discovered.
write_dummy_test(fixture_root, "helper.py", "print('not a test')\n")

# --- discover_test_files(), explicit root -------------------------------------------
found = gt.discover_test_files(fixture_root)
found_names = sorted(os.path.basename(p) for p in found)
expect("discover: finds exactly the 3 test-*.py fixtures",
       found_names == ["test-bad.py", "test-envskip.py", "test-good.py"],
       "got %r" % found_names)

# Both naming styles are honored in any root: hooks/tests/ uses "test-*.py" (hyphen)
# but maintenance/ and maintenance/_tests/ use "test_*.py" (underscore), and
# maintenance/ itself carries BOTH. A single-pattern glob is what left the maintenance
# trees unreachable in the first place.
write_dummy_test(fixture_root, "test_underscore.py", "print('ok')\n")
found_both = sorted(os.path.basename(p) for p in gt.discover_test_files(fixture_root))
expect("discover: picks up test_*.py (underscore) alongside test-*.py",
       found_both == ["test-bad.py", "test-envskip.py", "test-good.py",
                      "test_underscore.py"],
       "got %r" % found_both)
expect("discover: still excludes non-test files (helper.py)",
       "helper.py" not in found_both)
os.remove(os.path.join(fixture_root, "test_underscore.py"))

# --- discover_test_files(), CANONICAL roots (no explicit root) -----------------------
# The gate must sweep every real tree. Asserted by MEMBERSHIP of known-tracked
# files, never by count, so landing or retiring an unrelated test never breaks this.
canonical = gt.discover_test_files()
canonical_rel = {gt.display_name(p) for p in canonical}
for expected in ("hooks/tests/test-secret-patterns.py",          # hyphen style
                 "hooks/tests/test-git-prepush-hook-tests-gate.py",
                 "maintenance/test-append-event-log.py",          # hyphen style
                 "maintenance/test_open_sessions_probe.py",       # underscore style
                 "maintenance/_tests/test_hardening.py",          # nested tree
                 "maintenance/_tests/test_fleet_contract_check.py"):
    expect("discover (canonical): covers %s" % expected,
           expected in canonical_rel,
           "not in discovered set of %d" % len(canonical_rel))

# Audit 2026-12-10 #10: 12 tracked Python suites sat outside every root and never ran.
# Every tracked test must be discovered, or be listed in NOT_RUN with a reason.
for expected in ("maintenance/headless/test-run-check.py",
                 "maintenance/tests/test_snapshot_validate.py",
                 "maintenance/_shared/test-write-doctrine-status.py",
                 "scheduled-tasks/_shared/test-block-sentinel.py",
                 "scheduled-tasks/ora-renewal-hubspot-reconcile/test-read_rent_roll.py"):
    expect("discover (canonical): covers %s" % expected, expected in canonical_rel)

ls = subprocess.run(["git", "-C", gt.CLAUDE_DIR, "ls-files"], capture_output=True, text=True,
                    encoding="utf-8")
tracked = ls.stdout.splitlines()
expect("lint: git lists the tracked files", ls.returncode == 0 and len(tracked) > 100,
       "rc=%r, %d files" % (ls.returncode, len(tracked)))
ci_rel = {gt.display_name(p) for d in gt.default_test_dirs(env={"GITHUB_ACTIONS": "true"})
          for p in gt.discover_test_files(d)}
gaps = gt.undiscovered_tests(tracked, ci_rel)
expect("lint: every tracked test is run by CI or listed in NOT_RUN", gaps == [], "never run: %r" % gaps)
stale = sorted(p for p in gt.NOT_RUN if p not in tracked or p in ci_rel)
expect("lint: NOT_RUN holds only tracked files the gate does not run", stale == [], "stale: %r" % stale)
expect("lint: every NOT_RUN entry gives a reason", all(gt.NOT_RUN.values()))
expect("lint: a new test outside every root is reported, whatever its naming style",
       gt.undiscovered_tests(["new/dir/test_a.py", "x/b-test.py", "x/c_test.py", "y/d.test.mjs",
                              "y/test-e.ps1", "z/test.mjs", "z/Foo.Tests.ps1", "z/a.spec.ts", "y/testing.py", "y/latest.py", "y/task-spec.py", "y/contest.py",
                              "y/_archive/test_old.py", "y/_archive_2026/test_old.py",
                              "hooks/archive/test-old.py"], set())
       == ["new/dir/test_a.py", "x/b-test.py", "x/c_test.py", "y/d.test.mjs", "y/test-e.ps1",
           "z/Foo.Tests.ps1", "z/a.spec.ts", "z/test.mjs"])

integration = "maintenance/_tests/integration/test_safe_push_core.py"
expect("integration suites run in CI", integration in ci_rel)
expect("integration suites stay out of a local run",
       integration not in {gt.display_name(p) for d in gt.default_test_dirs(env={})
                           for p in gt.discover_test_files(d)})

expect("discover (canonical): no duplicate paths across roots/patterns",
       len(canonical) == len(set(canonical)),
       "%d paths, %d unique" % (len(canonical), len(set(canonical))))
# glob is non-recursive, so the maintenance/ sweep must NOT re-collect maintenance/_tests/
# entries under a second path spelling, and must not reach into hooks/tests/ subdirs.
expect("discover (canonical): deterministic ordering (sorted)",
       canonical == sorted(canonical))
# hooks/ ROOT is deliberately NOT a discovery root: hooks/test-ora-autonomy-gate.py is a
# stale duplicate of the hooks/tests/ copy, and the gate must not certify an orphan.
expect("discover (canonical): hooks/ root itself is not swept",
       "hooks/test-ora-autonomy-gate.py" not in canonical_rel)

# --- display_name(): repo-relative inside ~/.claude, bare basename outside ------------
# Two trees can hold same-named files, so FAIL lines must be unambiguous; but fixture
# files in a tempdir have no meaningful repo-relative form, so they fall back to basename.
expect("display_name: repo file -> posix repo-relative path",
       gt.display_name(os.path.join(gt.CLAUDE_DIR, "maintenance", "_tests",
                                    "test_hardening.py"))
       == "maintenance/_tests/test_hardening.py")
expect("display_name: file outside ~/.claude -> bare basename",
       gt.display_name(os.path.join(fixture_root, "test-good.py")) == "test-good.py")

# --- TESTS_DIR_OVERRIDE seam still narrows discovery to exactly one directory ---------
gt.TESTS_DIR_OVERRIDE = fixture_root
try:
    narrowed = {os.path.basename(p) for p in gt.discover_test_files()}
    expect("TESTS_DIR_OVERRIDE: discovery is confined to the override dir",
           narrowed == {"test-bad.py", "test-envskip.py", "test-good.py"},
           "got %r" % sorted(narrowed))
finally:
    gt.TESTS_DIR_OVERRIDE = None

# --- run_test_file() + classify() ---------------------------------------------------
rc_good, out_good, to_good = gt.run_test_file(os.path.join(fixture_root, "test-good.py"))
expect("run: good test exits 0", rc_good == 0, "got %r" % rc_good)
expect("run: good test is not flagged timed_out", to_good is False)
expect("classify: rc 0 -> pass", gt.classify(rc_good, out_good) == "pass")

rc_bad, out_bad, to_bad = gt.run_test_file(os.path.join(fixture_root, "test-bad.py"))
expect("run: bad test exits 1", rc_bad == 1, "got %r" % rc_bad)
expect("run: bad test is not flagged timed_out", to_bad is False)
expect("classify: rc != 0, no CANNOT RUN sentinel -> fail",
       gt.classify(rc_bad, out_bad) == "fail")

rc_skip, out_skip, _ = gt.run_test_file(os.path.join(fixture_root, "test-envskip.py"))
expect("run: env-skip test exits 1", rc_skip == 1, "got %r" % rc_skip)
expect("classify: rc != 0 WITH 'CANNOT RUN:' sentinel -> env-skip",
       gt.classify(rc_skip, out_skip) == "env-skip")

expect("classify: a timeout (no sentinel) is a real failure, not env-skip",
       gt.classify(124, "TIMEOUT after 90s\n") == "fail")

# --- run_test_file(): must not corrupt/drop output on a non-cp1252 byte a test's ------
# UTF-8-reconfigured stdout emits (2026-08-22 regression) -----------------------------
# Root cause: run_test_file()'s subprocess.run(..., text=True) had no explicit encoding,
# so it decoded the child's stdout using locale.getpreferredencoding() (cp1252 on
# Windows). A test file that reconfigures its OWN stdout to UTF-8 (the same pattern
# maintenance/governor-drift-probe.py uses for its scanned-content output) can legitimately
# emit bytes that are invalid cp1252 -- e.g. U+201D (right double quotation mark, "”")
# encodes as UTF-8 bytes E2 80 9D, and 0x9D has NO cp1252 mapping at all. Pre-fix this
# crashes subprocess's internal reader thread (UnicodeDecodeError inside _readerthread,
# printed directly to the real stderr, not raised to the caller) and SILENTLY drops the
# captured stdout to None -- the gate then reports a confusing, contentless "fail" for a
# test that actually ran and printed a real finding.
smartquote_probe_root = tempfile.mkdtemp(prefix="gt-smartquote-probe-")
smartquote_probe = write_dummy_test(
    smartquote_probe_root, "test-smartquote-probe.py",
    "import sys\n"
    "sys.stdout.reconfigure(encoding='utf-8', errors='replace')\n"
    "sys.stdout.write('finding: right double quote \\u201d present\\n')\n"
    "sys.exit(1)\n")
rc_sq, out_sq, to_sq = gt.run_test_file(smartquote_probe)
expect("run_test_file: captures a UTF-8 smart-quote byte from the child's own "
       "reconfigured stdout instead of silently dropping output to None "
       "(0x9D has no cp1252 mapping)",
       out_sq is not None and "finding:" in out_sq,
       "got rc=%r out=%r" % (rc_sq, out_sq))

# --- run_test_file(): a test that does NOT reconfigure its own stdout must still be ----
# able to print non-cp1252 text (2026-09-22 regression) --------------------------------
# The gate decodes child output as UTF-8 but never told the child to WRITE UTF-8: a
# piped child stdout on Windows defaults to cp1252, so test_scheduled_task_run_guard.py's
# `print("  FAIL ...")` of a detail containing U+2192 raised UnicodeEncodeError and the
# push log showed a traceback in place of the real failure. Fix: PYTHONIOENCODING=utf-8
# in the child env, once, for every test file.
arrow_probe_root = tempfile.mkdtemp(prefix="gt-arrow-probe-")
arrow_probe = write_dummy_test(
    arrow_probe_root, "test-arrow-probe.py",
    "import sys\n"
    "print('  FAIL  real finding: a \\u2192 b')\n"
    "sys.exit(1)\n")
# Strip any ambient encoding override, or this passes vacuously (review MED).
_saved_enc = {k: os.environ.pop(k) for k in ("PYTHONIOENCODING", "PYTHONUTF8")
              if k in os.environ}
try:
    rc_ar, out_ar, _ = gt.run_test_file(arrow_probe)
finally:
    os.environ.update(_saved_enc)
expect("run_test_file: a child printing U+2192 without reconfiguring stdout reports its "
       "real failure line, not a UnicodeEncodeError",
       "real finding: a → b" in (out_ar or "") and "UnicodeEncodeError" not in (out_ar or ""),
       "got rc=%r out=%r" % (rc_ar, (out_ar or "")[-300:]))

# --- run_test_file(): must not leak git hook env vars into the test subprocess --------
# Simulates git's own pre-push hook environment: git sets GIT_DIR/GIT_WORK_TREE (and
# friends) in the hook process's env so IT can operate on the outer repo. Bug: this
# gate's run_test_file() spawned each test file via subprocess.run() with no env=
# override, so every discovered test inherited these vars too -- silently redirecting
# any `git -C <tempdir>` call a test makes back onto the outer repo instead of its own
# temp fixture (same bug class fixed per-test-file in commit 337a7af; never fixed here).
leak_probe_root = tempfile.mkdtemp(prefix="gt-leak-probe-")
leak_probe = write_dummy_test(
    leak_probe_root, "test-leak-probe.py",
    "import os, sys\n"
    "leaked = [v for v in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR',\n"
    "                       'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES',\n"
    "                       'GIT_PREFIX') if v in os.environ]\n"
    "if leaked:\n"
    "    print('LEAKED: %r' % leaked)\n"
    "    sys.exit(1)\n"
    "print('clean')\n"
    "sys.exit(0)\n")

_leak_env_vars = {
    "GIT_DIR": r"C:\fake\.git", "GIT_WORK_TREE": r"C:\fake",
    "GIT_INDEX_FILE": r"C:\fake\.git\index", "GIT_COMMON_DIR": r"C:\fake\.git",
    "GIT_OBJECT_DIRECTORY": r"C:\fake\.git\objects",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES": r"C:\fake\.git\alt", "GIT_PREFIX": "",
}
_saved_env = {k: os.environ.get(k) for k in _leak_env_vars}
os.environ.update(_leak_env_vars)
try:
    rc_leak, out_leak, _ = gt.run_test_file(leak_probe)
finally:
    for k, v in _saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

expect("run_test_file: parent's GIT_DIR/GIT_WORK_TREE/etc. do not leak into the "
       "test subprocess", rc_leak == 0, "got rc=%r out=%r" % (rc_leak, out_leak))

# --- run_test_file(): every test subprocess gets a PRIVATE temp dir, removed afterwards --
# Root cause (2026-09-19 census, 124 discovered test files run with an empty private TEMP):
# 64 of them leave entries behind in the shared flat %TEMP% -- ~1,344 per full-suite run --
# and %TEMP% had accumulated ~1.7M top-level entries from exactly these fixtures
# (eos-rg-*, cwg-*, cpg-*, oag-*, ...). Fixing 64 tests one by one rots; the spawn point
# is the one place that covers all of them.
_parent_tmp_before = {k: os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR")}
scratch_parent = tempfile.mkdtemp(prefix="gt-scratch-parent-")
gt.SCRATCH_PARENT_OVERRIDE = scratch_parent
priv_root = tempfile.mkdtemp(prefix="gt-private-tmp-")
priv_probe = write_dummy_test(
    priv_root, "test-private-tmp.py",
    "import os, stat, sys, tempfile\n"
    "d = tempfile.mkdtemp(prefix='leaky-fixture-')\n"
    "f = os.path.join(d, 'ro.bin')\n"
    "open(f, 'w').write('x')\n"
    "os.chmod(f, stat.S_IREAD)  # read-only, like git object files\n"
    "print('TMPDIR=' + tempfile.gettempdir())\n"
    "print('ENV=' + os.environ.get('TEMP', '') + '|' + os.environ.get('TMP', '') + '|' + os.environ.get('TMPDIR', ''))\n"
    "sys.exit(0)\n")
rc_priv, out_priv, _ = gt.run_test_file(priv_probe)
child_tmp = [l[len("TMPDIR="):] for l in out_priv.splitlines() if l.startswith("TMPDIR=")]
child_env = [l[len("ENV="):] for l in out_priv.splitlines() if l.startswith("ENV=")]
expect("private tmp: probe ran ok", rc_priv == 0, "got rc=%r out=%r" % (rc_priv, out_priv))
expect("private tmp: child's temp dir is under the gate scratch parent, not the shared TEMP",
       bool(child_tmp) and os.path.normcase(os.path.abspath(child_tmp[0])).startswith(
           os.path.normcase(os.path.abspath(scratch_parent)) + os.sep),
       "child tmp=%r parent=%r" % (child_tmp, scratch_parent))
expect("private tmp: TEMP, TMP and TMPDIR all point at the same private dir",
       bool(child_env) and len(set(child_env[0].split("|"))) == 1 and child_env[0].split("|")[0] != "",
       "env=%r" % child_env)
expect("private tmp: scratch dir (and the read-only file the child left in it) is removed "
       "once the test finishes", os.listdir(scratch_parent) == [],
       "leftover=%r" % os.listdir(scratch_parent))
expect("private tmp: run_test_file does not mutate the parent's TEMP/TMP/TMPDIR (8 worker "
       "threads share one os.environ)",
       {k: os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR")} == _parent_tmp_before)

# a timed-out child is killed mid-run; its scratch must still be cleaned up
hang_probe = write_dummy_test(
    priv_root, "test-private-tmp-hang.py",
    "import os, tempfile, time\n"
    "os.makedirs(os.path.join(tempfile.gettempdir(), 'half-made'))\n"
    "print('started', flush=True)\n"
    "time.sleep(60)\n")
rc_hang, out_hang, to_hang = gt.run_test_file(hang_probe, timeout=3)
expect("private tmp: a timed-out child is reported as a timeout", to_hang and rc_hang == 124,
       "got rc=%r to=%r" % (rc_hang, to_hang))
expect("private tmp: scratch of a timed-out child is removed too", os.listdir(scratch_parent) == [],
       "leftover=%r" % os.listdir(scratch_parent))

# concurrent runs must not share a scratch dir (the suite runs MAX_PARALLEL_TESTS at once)
import concurrent.futures as _cf
with _cf.ThreadPoolExecutor(4) as _pool:
    _outs = list(_pool.map(lambda _i: gt.run_test_file(priv_probe)[1], range(4)))
_dirs = [l for o in _outs for l in o.splitlines() if l.startswith("TMPDIR=")]
expect("private tmp: 4 concurrent test subprocesses get 4 distinct scratch dirs",
       len(_dirs) == 4 and len(set(_dirs)) == 4, "dirs=%r" % _dirs)
expect("private tmp: nothing left behind after the concurrent runs",
       os.listdir(scratch_parent) == [], "leftover=%r" % os.listdir(scratch_parent))

# fail open: if the scratch dir cannot be made, the test still runs (on the shared TEMP)
_real_make = gt.make_test_scratch
def _boom():
    raise OSError("simulated: TEMP not writable")
gt.make_test_scratch = _boom
try:
    rc_fo, out_fo, _ = gt.run_test_file(priv_probe)
finally:
    gt.make_test_scratch = _real_make
expect("private tmp: scratch-dir creation failure fails OPEN (test still runs, gate is not "
       "the thing that blocks a push)", rc_fo == 0 and "TMPDIR=" in out_fo,
       "got rc=%r out=%r" % (rc_fo, out_fo))

# orphans from a gate run that was itself killed: swept by AGE, scanning only the small
# scratch parent (never the multi-million-entry flat TEMP)
old_dir = os.path.join(scratch_parent, "orphan-old")
new_dir = os.path.join(scratch_parent, "orphan-new")
alien = os.path.join(scratch_parent, "not-ours.txt")
os.makedirs(old_dir); os.makedirs(new_dir)
open(alien, "w").write("x")
_old_ts = time.time() - 3 * 86400
os.utime(old_dir, (_old_ts, _old_ts))
gt.sweep_stale_scratch(max_age_seconds=86400)
expect("sweep_stale_scratch: removes a scratch dir older than the age gate",
       not os.path.exists(old_dir))
expect("sweep_stale_scratch: keeps a fresh scratch dir (may belong to a live gate run)",
       os.path.isdir(new_dir))
expect("sweep_stale_scratch: leaves non-directory entries alone", os.path.exists(alien))
# review finding: a scratch dir replaced by a junction must still be removed, target untouched
if os.name == "nt":
    import subprocess as _sp
    _jt = tempfile.mkdtemp(prefix="gt-junction-target-")
    open(os.path.join(_jt, "keep.txt"), "w").write("keep")
    _jl = os.path.join(scratch_parent, "orphan-junction")
    if _sp.run(["cmd", "/c", "mklink", "/J", _jl, _jt], capture_output=True).returncode == 0:
        gt.remove_test_scratch(_jl)
        expect("private tmp: a junction in place of a scratch dir is unlinked", not os.path.lexists(_jl))
        expect("private tmp: ...and the junction target is never touched",
               os.path.exists(os.path.join(_jt, "keep.txt")))
    gt._force_rmtree(_jt)

# review finding: the retry in remove_test_scratch was untested (mutation survived)
_calls = []
_real_frm = gt._force_rmtree
_stub = os.path.join(scratch_parent, "stubborn")
os.makedirs(_stub)
def _flaky(path):
    _calls.append(path)
    if len(_calls) >= 2:
        _real_frm(path)
gt._force_rmtree = _flaky
try:
    gt.remove_test_scratch(_stub)
finally:
    gt._force_rmtree = _real_frm
expect("private tmp: remove_test_scratch retries once when the first delete leaves the dir "
       "(a killed child's grandchild can still hold a handle)",
       len(_calls) == 2 and not os.path.exists(_stub), "calls=%r" % _calls)

gt.SCRATCH_PARENT_OVERRIDE = None
gt._force_rmtree(scratch_parent)
gt._force_rmtree(priv_root)

# --- run_suite() ---------------------------------------------------------------------
suite = gt.run_suite(fixture_root)
by_file = {r["file"]: r["status"] for r in suite}
expect("run_suite: 3 results, one per fixture", len(suite) == 3, "got %r" % suite)
expect("run_suite: statuses match", by_file == {
    "test-good.py": "pass", "test-bad.py": "fail", "test-envskip.py": "env-skip",
}, "got %r" % by_file)

# --- timeout-retry policy (load-flake evidence, 2026-07-26) ---------------------------
# During a push with three other live sessions, test-eos-review-gate.py (48 subprocess
# spawns, the suite's outlier) blew the flat 90s budget (exit 124) and blocked the push;
# rerun in isolation moments later it passed all 48 quickly. Policy under test: a FIRST
# timeout earns exactly ONE rerun of that file at a doubled budget; the rerun's result
# is authoritative (a second timeout, or a non-timeout failure on the rerun, is a real
# blocking FAIL). A non-timeout failure is NEVER retried — a deterministic assertion
# failure must not get two bites at the gate.
retry_root = tempfile.mkdtemp(prefix="gt-retry-")
retry_marker = os.path.join(retry_root, "flaky-first-run.marker")
fail_retry_marker = os.path.join(retry_root, "flaky-fail-first-run.marker")
envskip_retry_marker = os.path.join(retry_root, "fail-then-envskip.marker")
write_dummy_test(retry_root, "test-flaky-timeout.py",
                 "import os, sys, time\n"
                 "marker = %r\n"
                 "if not os.path.exists(marker):\n"
                 "    open(marker, 'w').close()\n"
                 "    time.sleep(30)\n"
                 "print('ok on rerun')\n"
                 "sys.exit(0)\n" % retry_marker)
write_dummy_test(retry_root, "test-hung.py",
                 "import time\ntime.sleep(30)\nprint('never reached')\n")
write_dummy_test(retry_root, "test-plain-fail.py",
                 "print('boom: deterministic failure')\nimport sys; sys.exit(1)\n")
# A child that EXITS 124 by itself (no hang): rc alone must not trigger the retry —
# the policy keys on run_test_file()'s timed_out flag, not on the exit code (REFUTE
# review finding, 2026-07-26).
write_dummy_test(retry_root, "test-fake-124.py",
                 "print('deterministically exiting 124')\nimport sys; sys.exit(124)\n")
# Fails on the first run, passes on the second -- a LOAD-INDUCED failure, the shape a
# wall-clock-sensitive concurrency test takes when the host is oversubscribed. Before
# 2026-08-10 only TIMEOUTS earned a rerun, so this class blocked the push outright:
# maintenance/_tests/test_allocate_oi_id.py's 12-thread test lost all three of its
# coupled assertions (9/12) on a live push and passed cleanly on retry.
write_dummy_test(retry_root, "test-flaky-fail.py",
                 "import os, sys\n"
                 "marker = %r\n"
                 "if not os.path.exists(marker):\n"
                 "    open(marker, 'w').close()\n"
                 "    print('boom: load-induced failure')\n"
                 "    sys.exit(1)\n"
                 "print('ok on rerun')\n"
                 "sys.exit(0)\n" % fail_retry_marker)
# A control that passes first time: proves the rerun is scoped to FAILURES and does not
# silently double the whole suite's subprocess count on a healthy push.
write_dummy_test(retry_root, "test-passes-first-try.py",
                 "print('green on the first run')\nimport sys; sys.exit(0)\n")
# REGRESSION (independent review, 2026-08-10): run 1 genuinely FAILS, run 2 declares
# CANNOT RUN. The first draft reclassified this as env-skip -- non-blocking AND absent
# from the report, since the flaky disclosure scans passes only. That let a real failure
# through silently, falsifying the policy's own "a real failure fails both runs and still
# blocks" claim. Run 1 proved the file CAN execute here, so this must stay a FAIL.
write_dummy_test(retry_root, "test-fail-then-envskip.py",
                 "import os, sys\n"
                 "marker = %r\n"
                 "if not os.path.exists(marker):\n"
                 "    open(marker, 'w').close()\n"
                 "    print('boom: a real assertion failure')\n"
                 "    sys.exit(1)\n"
                 "print('CANNOT RUN: precondition vanished on the rerun')\n"
                 "sys.exit(1)\n" % envskip_retry_marker)
# An honest ENV-SKIP: must be run exactly ONCE and never retried. Asserted by SPAWN
# COUNT, not just status -- otherwise a future refactor of the elif chain could start
# rerunning env-skips with nothing failing.
write_dummy_test(retry_root, "test-always-envskip.py",
                 "print('CANNOT RUN: no roster in this environment')\n"
                 "import sys; sys.exit(1)\n")

# Record every run_test_file() call (file + timeout arg) while still really running the
# subprocess, so retry COUNT and the retry's enlarged BUDGET are asserted directly
# instead of via wall-clock timing (which would itself be load-flaky).
_rtf_calls = []
_real_rtf = gt.run_test_file
def _recording_rtf(path, timeout=None):
    _rtf_calls.append((os.path.basename(path), timeout))
    return _real_rtf(path, timeout)
gt.run_test_file = _recording_rtf
_real_budget = gt.PER_TEST_TIMEOUT_SECONDS
gt.PER_TEST_TIMEOUT_SECONDS = 3
try:
    retry_suite = gt.run_suite(retry_root)
finally:
    gt.PER_TEST_TIMEOUT_SECONDS = _real_budget
    gt.run_test_file = _real_rtf
retry_by_file = {r["file"]: r for r in retry_suite}

flaky = retry_by_file.get("test-flaky-timeout.py", {})
expect("timeout-retry: first-run timeout + passing rerun -> pass (not blocking)",
       flaky.get("status") == "pass", "got %r" % (flaky,))
expect("timeout-retry: the recovered pass is marked timeout_retried",
       flaky.get("timeout_retried") is True, "got %r" % (flaky,))

hung = retry_by_file.get("test-hung.py", {})
expect("timeout-retry: a second timeout is still a real FAIL (rc 124)",
       hung.get("status") == "fail" and hung.get("rc") == 124, "got %r" % (hung,))
expect("timeout-retry: the twice-timed-out file is marked timeout_retried",
       hung.get("timeout_retried") is True, "got %r" % (hung,))

plain = retry_by_file.get("test-plain-fail.py", {})
expect("timeout-retry: non-timeout failure stays FAIL",
       plain.get("status") == "fail", "got %r" % (plain,))
expect("timeout-retry: non-timeout failure is not marked retried",
       plain.get("timeout_retried") is False, "got %r" % (plain,))

fake124 = retry_by_file.get("test-fake-124.py", {})
expect("timeout-retry: a child that itself EXITS 124 stays FAIL",
       fake124.get("status") == "fail" and fake124.get("rc") == 124,
       "got %r" % (fake124,))
expect("timeout-retry: a deterministic exit-124 is NOT marked retried",
       fake124.get("timeout_retried") is False, "got %r" % (fake124,))

flaky_calls = [c for c in _rtf_calls if c[0] == "test-flaky-timeout.py"]
hung_calls = [c for c in _rtf_calls if c[0] == "test-hung.py"]
plain_calls = [c for c in _rtf_calls if c[0] == "test-plain-fail.py"]
fake124_calls = [c for c in _rtf_calls if c[0] == "test-fake-124.py"]
expect("timeout-retry: a timed-out file is run exactly TWICE, never more",
       len(flaky_calls) == 2 and len(hung_calls) == 2,
       "got flaky=%r hung=%r" % (flaky_calls, hung_calls))
# POLICY CHANGE 2026-08-10: a failing file now earns ONE rerun too, not just a
# timed-out one -- so these are TWICE, where they were ONCE before. The REFUTE finding
# these assertions were written to protect is unchanged and re-asserted just below: the
# TIMEOUT retry still keys on run_test_file()'s timed_out FLAG, never on the exit code,
# so a child that merely exits 124 gets a plain-budget rerun like any other failure and
# never the doubled budget.
expect("fail-retry: a non-timeout failure is run exactly TWICE, never more",
       len(plain_calls) == 2, "got %r" % (plain_calls,))
expect("fail-retry: a deterministic exit-124 is run exactly TWICE, never more",
       len(fake124_calls) == 2, "got %r" % (fake124_calls,))
expect("fail-retry: the failure rerun uses the NORMAL budget, not the doubled one "
       "(flag, not rc, still gates the timeout retry)",
       [c[1] for c in plain_calls] == [None, None]
       and [c[1] for c in fake124_calls] == [None, None],
       "got plain=%r fake124=%r" % (plain_calls, fake124_calls))
expect("timeout-retry: the rerun gets a DOUBLED budget (base 3 -> retry 6)",
       len(flaky_calls) == 2 and flaky_calls[0][1] is None and flaky_calls[1][1] == 6,
       "got %r" % (flaky_calls,))

expect("any_real_failure: a timeout-retried PASS does not block",
       gt.any_real_failure([flaky]) is False)

# --- fail-retry: a load-induced failure earns ONE rerun (2026-08-10) -------------------
flaky_fail = retry_by_file.get("test-flaky-fail.py", {})
expect("fail-retry: fails once, passes on the rerun -> pass (not blocking)",
       flaky_fail.get("status") == "pass", "got %r" % (flaky_fail,))
expect("fail-retry: the recovered pass is marked fail_retried",
       flaky_fail.get("fail_retried") is True, "got %r" % (flaky_fail,))
expect("fail-retry: a recovered flake does not block the push",
       gt.any_real_failure([flaky_fail]) is False)
expect("fail-retry: a file that fails TWICE is still a real FAIL",
       plain.get("status") == "fail" and plain.get("fail_retried") is True,
       "got %r" % (plain,))
flaky_fail_calls = [c for c in _rtf_calls if c[0] == "test-flaky-fail.py"]
expect("fail-retry: the recovered flake is run exactly TWICE, never more",
       len(flaky_fail_calls) == 2, "got %r" % (flaky_fail_calls,))
# Asserted against a REAL passing dummy in this same root -- not a name that happens to
# match nothing, which would pass vacuously no matter what the policy did.
firstpass_calls = [c for c in _rtf_calls if c[0] == "test-passes-first-try.py"]
expect("fail-retry: a first-run PASS is never rerun",
       len(firstpass_calls) == 1, "got %r" % (firstpass_calls,))
expect("fail-retry: a first-run PASS is not marked fail_retried",
       retry_by_file.get("test-passes-first-try.py", {}).get("fail_retried") is False,
       "got %r" % (retry_by_file.get("test-passes-first-try.py"),))
expect("fail-retry: a timed-out file is NOT also fail-retried (one rerun total, so a "
       "push can never pay three budgets for one file)",
       hung.get("fail_retried") is False and len(hung_calls) == 2,
       "got %r calls=%r" % (hung, hung_calls))

# --- fail-retry must not become an ENV-SKIP escape hatch (review finding, 2026-08-10) --
fail_envskip = retry_by_file.get("test-fail-then-envskip.py", {})
expect("fail-retry: run-1 FAIL + run-2 'CANNOT RUN' stays a FAIL, never env-skip",
       fail_envskip.get("status") == "fail", "got %r" % (fail_envskip,))
expect("fail-retry: that FAIL still blocks the push",
       gt.any_real_failure([fail_envskip]) is True, "got %r" % (fail_envskip,))
expect("fail-retry: and it is marked fail_retried so the report can explain itself",
       fail_envskip.get("fail_retried") is True, "got %r" % (fail_envskip,))

always_skip = retry_by_file.get("test-always-envskip.py", {})
always_skip_calls = [c for c in _rtf_calls if c[0] == "test-always-envskip.py"]
expect("fail-retry: an honest ENV-SKIP is still env-skip",
       always_skip.get("status") == "env-skip", "got %r" % (always_skip,))
expect("fail-retry: an ENV-SKIP is run exactly ONCE, never retried",
       len(always_skip_calls) == 1, "got %r" % (always_skip_calls,))
expect("fail-retry: an ENV-SKIP is not marked fail_retried",
       always_skip.get("fail_retried") is False, "got %r" % (always_skip,))

# Visibility: a flake that recovered must be DISCLOSED in the report, not silently
# eaten, and the twice-timed-out FAIL block must still appear with its exit code.
retry_summary = gt.format_summary(retry_suite)
expect("format_summary: discloses the timeout-retried pass by name",
       "timeout-retry" in retry_summary and "test-flaky-timeout.py" in retry_summary,
       "got %r" % retry_summary)
expect("format_summary: twice-timed-out FAIL block survives with exit 124",
       "test-hung.py" in retry_summary and "124" in retry_summary,
       "got %r" % retry_summary)
# Silently swallowing a recovered flake would trade a blocked push for an INVISIBLE
# flake -- the one failure mode the 2026-08-10 fail-retry policy must not introduce.
expect("format_summary: discloses the fail-retried pass by name",
       "test-flaky-fail.py" in retry_summary and "fail-retry" in retry_summary,
       "got %r" % retry_summary)
# --- recovered-flake evidence (2026-08-16, OI-174) ------------------------------
# first_output used to be dropped whenever the rerun PASSED -- i.e. in the one
# case where it is the only evidence that will ever exist. The push proceeds, the
# summary says "FLAKY", and the failing assertion is gone. Naming the file is not
# actionable on its own: the rerun passed, so it cannot be reproduced on demand.
_flake = {"file": "test-load-sensitive.py", "rc": 0, "status": "pass",
          "output": "ok", "timeout_retried": False, "fail_retried": True,
          "first_output": "\n".join(
              ["banner", "", "running", "AssertionError: expected 3 got 4"])}
_fs = gt.format_summary([_flake])
expect("format_summary: recovered flake still named",
       "test-load-sensitive.py" in _fs and "fail-retry" in _fs, "got %r" % _fs)
expect("format_summary: the FIRST attempt's assertion is now printed",
       "AssertionError: expected 3 got 4" in _fs, "got %r" % _fs)
expect("format_summary: excerpt is labelled as the only record",
       "only record" in _fs, "got %r" % _fs)
expect("format_summary: a recovered flake with NO captured output degrades "
       "gracefully rather than printing an empty block",
       "only record" not in gt.format_summary([dict(_flake, first_output=None)]))
expect("_flake_excerpt: bounded, tail-biased, blank lines dropped",
       gt._flake_excerpt("\n".join(["a", ""] + [str(i) for i in range(50)]))
       == [str(i) for i in range(38, 50)])
expect("_flake_excerpt: empty/None yield no lines",
       gt._flake_excerpt(None) == [] and gt._flake_excerpt("") == [])
expect("format_summary: a file that failed TWICE is reported as failing twice, not as "
       "a recovered flake",
       "failed twice" in retry_summary and "test-plain-fail.py" in retry_summary,
       "got %r" % retry_summary)
# REGRESSION (review, 2026-08-10): the divergence check compared an 8-line tail against a
# 5-line one, so two IDENTICAL failures longer than 5 lines rendered "first run failed
# differently" -- telling the reader the file is racy when the evidence says
# deterministic. Compare full outputs; truncate only for display.
_identical = {"file": "f.py", "rc": 1, "status": "fail", "timeout_retried": False,
              "fail_retried": True,
              "output": "l1\nl2\nl3\nl4\nl5\nl6\nl7\n",
              "first_output": "l1\nl2\nl3\nl4\nl5\nl6\nl7\n"}
expect("format_summary: identical double-failures are NOT reported as differing",
       "failed differently" not in gt.format_summary([_identical]),
       "got %r" % gt.format_summary([_identical]))
_diverged = dict(_identical, first_output="l1\nl2\nl3\nl4\nl5\nl6\nDIFFERENT\n")
expect("format_summary: genuinely divergent double-failures ARE reported, with run 1",
       "failed differently" in gt.format_summary([_diverged])
       and "DIFFERENT" in gt.format_summary([_diverged]),
       "got %r" % gt.format_summary([_diverged]))

# --- run_suite(): CONCURRENT execution (2026-07-26, OI-028 root cause) ----------------
# A live push trace showed the pre-push hook-tests gate taking 137s wall-clock for ~54
# sequential subprocess spawns, while the actual network push (send-pack) completed in
# 0.54s -- that 137s reads as a "hung push" from the client and is the confirmed root
# cause of open-items-tracker.md's OI-028. Files are independent subprocesses with no
# shared state, so they should run CONCURRENTLY.
#
# NOT a wall-clock-threshold test (REFUTE review finding, 2026-07-26): this very file is
# itself one of the ~54 tracked files run_suite() discovers on a real push, so on a real
# push THIS test runs as one of up to MAX_PARALLEL_TESTS concurrent workers, sharing the
# host with siblings that themselves spawn subprocesses (one discovered file spawns 48).
# An "elapsed < N seconds" assertion measured under that self-inflicted contention has no
# safe margin and reintroduces exactly the flaky-block risk this diff exists to remove
# (a non-timeout assertion failure here would get no retry -- see _run_one). Instead,
# record each dummy file's own [start, end) wall-clock interval via a thin wrapper around
# gt._run_one and assert STRUCTURAL overlap (>=2 files genuinely in flight at once) --
# true regardless of host load, since ThreadPoolExecutor dispatches queued work to any
# free worker immediately, so overlap is guaranteed by the pool having >1 worker, not by
# how fast any individual subprocess happens to run.
import time as _time

perf_root = tempfile.mkdtemp(prefix="gt-perf-")
for _i in range(6):
    write_dummy_test(perf_root, "test-sleep-%d.py" % _i,
                      "import time; time.sleep(0.5); print('ok')\n")

_intervals = []
_real_run_one = gt._run_one
def _timed_run_one(path):
    start = _time.time()
    result = _real_run_one(path)
    _intervals.append((start, _time.time()))
    return result
gt._run_one = _timed_run_one
try:
    perf_suite = gt.run_suite(perf_root)
finally:
    gt._run_one = _real_run_one

expect("run_suite: all 6 sleep-0.5s fixtures pass",
       all(r["status"] == "pass" for r in perf_suite) and len(perf_suite) == 6,
       "got %r" % perf_suite)
expect("run_suite: recorded one timing interval per fixture",
       len(_intervals) == 6, "got %d intervals" % len(_intervals))


def _max_concurrent(intervals):
    """Classic sweep-line: max number of [start, end) intervals overlapping at any
    instant. >1 proves genuine concurrent execution, independent of absolute speed."""
    events = []
    for s, e in intervals:
        events.append((s, 1))
        events.append((e, -1))
    events.sort()
    cur = peak = 0
    for _, delta in events:
        cur += delta
        peak = max(peak, cur)
    return peak


_peak_concurrency = _max_concurrent(_intervals)
expect("run_suite: at least 2 files were genuinely IN FLIGHT at the same instant "
       "(peak concurrency %d) -- proves real parallelism structurally, not by a "
       "load-sensitive wall-clock threshold" % _peak_concurrency,
       _peak_concurrency >= 2, "peak_concurrency=%d, intervals=%r"
       % (_peak_concurrency, _intervals))

# --- run_suite(): output order is stable (discovery/sorted order), independent of
# which worker happens to finish first ------------------------------------------------
order_root = tempfile.mkdtemp(prefix="gt-order-")
# Deliberately reverse-biased sleep durations so the SLOWEST file is discovered FIRST
# (alphabetically) and the FASTEST is discovered LAST -- if run_suite() just appended
# results in completion order, this would visibly scramble the returned order.
write_dummy_test(order_root, "test-a-slow.py", "import time; time.sleep(0.6); print('ok')\n")
write_dummy_test(order_root, "test-b-mid.py", "import time; time.sleep(0.3); print('ok')\n")
write_dummy_test(order_root, "test-c-fast.py", "print('ok')\n")
order_suite = gt.run_suite(order_root)
expect("run_suite: results preserve discovery (sorted) order regardless of which "
       "file finishes first",
       [r["file"] for r in order_suite] == ["test-a-slow.py", "test-b-mid.py",
                                             "test-c-fast.py"],
       "got %r" % [r["file"] for r in order_suite])

# --- any_real_failure() ---------------------------------------------------------------
expect("any_real_failure: pass+env-skip only -> False",
       gt.any_real_failure([{"status": "pass"}, {"status": "env-skip"}]) is False)
expect("any_real_failure: one fail present -> True",
       gt.any_real_failure([{"status": "pass"}, {"status": "fail"}]) is True)
expect("any_real_failure: empty result set -> False",
       gt.any_real_failure([]) is False)

# --- decide() pure decision table (mirrors git-prepush-doctrine-gate.py's shape) ------
expect("decide: no real failure -> allow, no log", gt.decide(False, False) == (0, False))
expect("decide: no real failure + override present -> allow, no log (ignored)",
       gt.decide(False, True) == (0, False))
expect("decide: real failure, no override -> BLOCK", gt.decide(True, False) == (1, False))
expect("decide: real failure + override -> allow + LOG", gt.decide(True, True) == (0, True))

# --- build_override_entry() -----------------------------------------------------------
entry = gt.build_override_entry(session_id=SESSION)
expect("entry: starts with dated '## ' header (append-event-log contract)",
       entry.startswith("## "))
expect("entry: references the override + hook test failure",
       "override" in entry.lower() and "hook test" in entry.lower())

# --- ROUND-TRIP ENCODING (2026-08-03) -------------------------------------------------
# Defect: seven event_log headings carry a DOUBLE-ENCODED em dash ("â€”"
# instead of "—"), all of them override records from this gate and the doctrine
# gate. The template is fine -- the corruption happened in TRANSIT.
# log_override_use() piped UTF-8 bytes to append-event-log.py's STDIN, and that script's
# stdin branch is a bare sys.stdin.read(), which on Windows decodes as cp1252: the three
# UTF-8 bytes E2 80 94 arrive as three cp1252 characters and get re-encoded as UTF-8.
# (feedback_append_event_log_stdin_encoding.md already prescribed --entry-file.)
# Asserting on the template alone would NOT have caught this, so drive the real script.
expect("entry: template em dash is a real U+2014, not pre-corrupted",
       "—" in entry and "â€" not in entry)

with tempfile.TemporaryDirectory() as _td:
    _log = os.path.join(_td, "event_log.md")
    with io.open(_log, "w", encoding="utf-8") as _f:
        _f.write("---\nname: event_log\n---\n\n# ORA Event Log\n\nintro line\n\n"
                 "## 2026-01-01 - seed entry\n\nbody\n")
    _prev = gt.EVENT_LOG_OVERRIDE
    gt.EVENT_LOG_OVERRIDE = _log          # documented test seam
    # Force the hostile condition deterministically. PYTHONIOENCODING=utf-8 in the
    # ambient environment is inherited by the child and MASKS this defect entirely --
    # with it set, the broken stdin path passes and this test is worthless. A real
    # pre-push runs without it, so strip it for the duration.
    _prev_enc = os.environ.pop("PYTHONIOENCODING", None)
    try:
        gt.log_override_use(session_id=SESSION, reason="encoding round-trip test")
        with io.open(_log, encoding="utf-8") as _f:
            _written = _f.read()
    finally:
        gt.EVENT_LOG_OVERRIDE = _prev
        if _prev_enc is not None:
            os.environ["PYTHONIOENCODING"] = _prev_enc

    expect("log_override_use: entry actually reached the log",
           "Pre-push proceeded DESPITE a hook test failure" in _written,
           _written[:200])
    expect("log_override_use: em dash survives the write as U+2014",
           "— Pre-push proceeded DESPITE" in _written,
           repr([l for l in _written.splitlines() if "Pre-push" in l][:1]))
    expect("log_override_use: NO double-encoded em dash reaches the log",
           "â€”" not in _written and "â€" not in _written,
           repr([l for l in _written.splitlines() if "â" in l][:1]))

# --- failure_signature(): stable id for the CURRENT set of genuinely-failing files ----
sig_a = gt.failure_signature([
    {"file": "test-b.py", "status": "fail"},
    {"file": "test-a.py", "status": "fail"},
])
sig_a_reordered = gt.failure_signature([
    {"file": "test-a.py", "status": "fail"},
    {"file": "test-b.py", "status": "fail"},
])
expect("failure_signature: order-independent (same failing set, reversed input order)",
       sig_a == sig_a_reordered, "%r vs %r" % (sig_a, sig_a_reordered))

sig_diff_output = gt.failure_signature([
    {"file": "test-b.py", "status": "fail", "output": "totally different trace\n"},
    {"file": "test-a.py", "status": "fail", "output": "another trace\n"},
])
expect("failure_signature: ignores output/rc, keys ONLY on the failing file set",
       sig_a == sig_diff_output)

sig_one_file = gt.failure_signature([{"file": "test-a.py", "status": "fail"}])
expect("failure_signature: a different failing SET -> a different signature",
       sig_one_file != sig_a)

sig_no_fail = gt.failure_signature([
    {"file": "test-a.py", "status": "pass"},
    {"file": "test-b.py", "status": "env-skip"},
])
expect("failure_signature: pass/env-skip never contribute -- empty failing set is its "
       "own stable id, same as an empty results list",
       sig_no_fail == gt.failure_signature([]))
expect("failure_signature: returns a short hex id, not the raw file list",
       len(sig_no_fail) == 12 and all(c in "0123456789abcdef" for c in sig_no_fail),
       repr(sig_no_fail))

# --- override_frequency() / record_override_use(): rolling-window JSONL round-trip ----
with tempfile.TemporaryDirectory() as _td:
    _usage_log = os.path.join(_td, "override-usage-log.jsonl")
    _prev_usage = gt.OVERRIDE_USAGE_LOG_OVERRIDE
    gt.OVERRIDE_USAGE_LOG_OVERRIDE = _usage_log
    try:
        expect("override_frequency: missing file -> (0, 0), not an error",
               gt.override_frequency("sig-fresh") == (0, 0))

        base_now = datetime(2026, 8, 12, 12, 0, 0)
        gt.record_override_use("sess-a", "sig-x", now=base_now)
        expect("override_frequency: one record, same signature, in-window -> (1, 1)",
               gt.override_frequency("sig-x", now=base_now) == (1, 1))
        expect("override_frequency: a DIFFERENT signature is isolated -> (0, 0)",
               gt.override_frequency("sig-y", now=base_now) == (0, 0))

        gt.record_override_use("sess-b", "sig-x", now=base_now)
        expect("override_frequency: two uses, two distinct sessions -> (2, 2)",
               gt.override_frequency("sig-x", now=base_now) == (2, 2))

        gt.record_override_use("sess-a", "sig-x", now=base_now)
        expect("override_frequency: the SAME session overriding twice grows the count "
               "but not the distinct-session count -> (3, 2)",
               gt.override_frequency("sig-x", now=base_now) == (3, 2))

        # window_hours: a record outside the DEFAULT window is excluded; the same
        # record is still visible under a wider explicit window, and excluded again
        # under a narrower one -- proves the parameter is actually consulted, not just
        # accepted and ignored.
        gt.record_override_use("sess-e", "sig-w", now=base_now - timedelta(hours=2))
        expect("override_frequency: default 24h window includes a 2h-old record",
               gt.override_frequency("sig-w", now=base_now) == (1, 1))
        expect("override_frequency: an explicit narrower window (1h) excludes it",
               gt.override_frequency("sig-w", now=base_now, window_hours=1) == (0, 0))
        expect("override_frequency: a record OLDER than the default window is excluded",
               gt.override_frequency(
                   "sig-x", now=base_now + timedelta(hours=gt.OVERRIDE_FREQUENCY_WINDOW_HOURS + 1)
               ) == (0, 0))

        # Malformed-line resilience: one corrupt line must not blind the scan to others.
        with open(_usage_log, "a", encoding="utf-8") as f:
            f.write("not json at all\n")
            f.write(json.dumps({"ts": "not-a-timestamp", "session_id": "sess-c",
                                 "signature": "sig-x"}) + "\n")
            f.write(json.dumps({"session_id": "sess-d", "signature": "sig-x"}) + "\n")  # no ts
            # VALID json, NOT a dict -- rec.get(...) on a list/int would raise
            # AttributeError if not guarded, crashing override_frequency() (and with it
            # main()) rather than skipping one bad line. Regression test for the fix
            # found in this session's own adversarial pass.
            f.write("[1, 2, 3]\n")
            f.write("42\n")
        expect("override_frequency: malformed / bad-timestamp / missing-field / "
               "valid-json-but-not-a-dict lines are ALL SKIPPED, not fatal -- the 3 "
               "good prior records for sig-x are still counted, and no exception "
               "escapes the call",
               gt.override_frequency("sig-x", now=base_now) == (3, 2),
               "got %r" % (gt.override_frequency("sig-x", now=base_now),))

        # session_id=None (current_session_id() can return this on a headless push with
        # no CLAUDE_CODE_SESSION_ID) must record and count cleanly, not crash.
        gt.record_override_use(None, "sig-none", now=base_now)
        expect("override_frequency: session_id=None records/counts without crashing",
               gt.override_frequency("sig-none", now=base_now) == (1, 1))
    finally:
        gt.OVERRIDE_USAGE_LOG_OVERRIDE = _prev_usage

# --- override_sessions(): raw session-id set, the shared scan override_frequency() wraps
with tempfile.TemporaryDirectory() as _td:
    _usage_log = os.path.join(_td, "override-usage-log.jsonl")
    _prev_usage = gt.OVERRIDE_USAGE_LOG_OVERRIDE
    gt.OVERRIDE_USAGE_LOG_OVERRIDE = _usage_log
    try:
        expect("override_sessions: missing file -> (0, empty set)",
               gt.override_sessions("sig-fresh") == (0, set()))

        base_now = datetime(2026, 8, 12, 12, 0, 0)
        gt.record_override_use("sess-a", "sig-x", now=base_now)
        gt.record_override_use("sess-b", "sig-x", now=base_now)
        gt.record_override_use("sess-a", "sig-x", now=base_now)
        expect("override_sessions: returns the actual session-id SET, not just its size "
               "-- (3 records, 2 distinct sessions)",
               gt.override_sessions("sig-x", now=base_now) == (3, {"sess-a", "sess-b"}),
               "got %r" % (gt.override_sessions("sig-x", now=base_now),))
        expect("override_frequency: still just (count, len(sessions)) -- unchanged, "
               "backward-compatible contract now built ON TOP of override_sessions()",
               gt.override_frequency("sig-x", now=base_now) == (3, 2))
    finally:
        gt.OVERRIDE_USAGE_LOG_OVERRIDE = _prev_usage

# --- record_override_use(): write-failure resilience -----------------------------------
# Mirrors log_override_use()'s own defensive posture: this is called AFTER the push has
# already been allowed, so a state-file write failure must be visibility-only and must
# NEVER raise back into main() (which would turn a passing push into a crash).
_prev_usage = gt.OVERRIDE_USAGE_LOG_OVERRIDE
gt.OVERRIDE_USAGE_LOG_OVERRIDE = os.path.join(
    "Z:\\definitely\\does\\not\\exist\\on\\this\\machine", "override-usage-log.jsonl")
try:
    gt.record_override_use("sess-a", "sig-unwritable", now=datetime(2026, 8, 12))
    expect("record_override_use: an unwritable path does not raise", True)
except Exception as e:
    expect("record_override_use: an unwritable path does not raise", False, repr(e))
finally:
    gt.OVERRIDE_USAGE_LOG_OVERRIDE = _prev_usage

# --- override_frequency_note(): message formatting, both tenses and both pluralizations
expect("override_frequency_note: singular count/session both read naturally",
       gt.override_frequency_note(1, 1, 24, verb="has now been")
       == "  This exact failure has now been overridden 1 time by 1 distinct session in "
          "the last 24h -- weigh that pattern, not just this instance.\n")
expect("override_frequency_note: plural count/session both read naturally",
       gt.override_frequency_note(3, 2, 24, verb="already has been")
       == "  This exact failure already has been overridden 3 times by 2 distinct "
          "sessions in the last 24h -- weigh that pattern, not just this instance.\n")

# --- multi_session_claim_hint(): actionable nudge, ONLY when evidence of ANOTHER session
# (2026-08-22, OI-136 follow-up): override_frequency_note() alone already told 3+
# sessions "this has been overridden 8 times by 3 distinct sessions" on the identical
# DSCR-changelog false positive, and every one of them overrode again anyway instead of
# checking whether someone was already fixing it -- the note names the pattern but never
# says what to DO about it. This closes that gap. Deliberately silent when the only
# session in the set is THIS session: a session repeating its own override is not
# evidence anyone else is fixing anything, and a hint that fires on every solo repeat
# would be exactly the same "normalised until ignored" failure mode OI-136 already
# documents for the override token itself.
expect("multi_session_claim_hint: only this session in the set -> silent",
       gt.multi_session_claim_hint({"sess-a"}, "sess-a") == "")
expect("multi_session_claim_hint: empty set -> silent",
       gt.multi_session_claim_hint(set(), "sess-a") == "")
expect("multi_session_claim_hint: one OTHER session -> fires, singular grammar",
       gt.multi_session_claim_hint({"sess-a", "sess-b"}, "sess-a")
       == "  1 other session has already overridden this exact failure -- before "
          "building a fix yourself, check for one already in flight: "
          "`python hooks/lib/claim_work.py list` and recent activity in "
          "`list_sessions`/`event_log.md`.\n")
expect("multi_session_claim_hint: multiple other sessions -> fires, plural grammar, "
       "count excludes the caller's own id",
       gt.multi_session_claim_hint({"sess-a", "sess-b", "sess-c"}, "sess-a")
       == "  2 other sessions have already overridden this exact failure -- before "
          "building a fix yourself, check for one already in flight: "
          "`python hooks/lib/claim_work.py list` and recent activity in "
          "`list_sessions`/`event_log.md`.\n")
expect("multi_session_claim_hint: own_session_id=None (headless push) -> nothing to "
       "exclude, every recorded session counts as 'other'",
       gt.multi_session_claim_hint({"sess-a", "sess-b"}, None)
       == "  2 other sessions have already overridden this exact failure -- before "
          "building a fix yourself, check for one already in flight: "
          "`python hooks/lib/claim_work.py list` and recent activity in "
          "`list_sessions`/`event_log.md`.\n")

# --- multi_session_claim_hint(): a None entry (a malformed log line missing the
# session_id field -- override_sessions() adds rec.get("session_id") unconditionally,
# so a line with valid ts/signature but no session_id key puts a literal None in the
# set) must NEVER count as evidence of another session. Qodo PR #146 review finding,
# 2026-08-22: before this PR, a None in the set only nudged the informational
# frequency-note count off by one; this hint turns that same stale data into an
# ACTIONABLE instruction to go check for a claim that doesn't exist, which is worse.
expect("multi_session_claim_hint: sessions={None} (one malformed line, no real other "
       "session) -> silent, not '1 other session'",
       gt.multi_session_claim_hint({None}, "sess-a") == "")
expect("multi_session_claim_hint: sessions={None}, own_session_id=None (headless push, "
       "one malformed line) -> silent -- None must never match itself into an 'other'",
       gt.multi_session_claim_hint({None}, None) == "")
expect("multi_session_claim_hint: a REAL other session plus a malformed None entry -> "
       "fires, but the None entry must not inflate the count ('1 other', not '2 other')",
       gt.multi_session_claim_hint({None, "sess-a", "sess-b"}, "sess-a")
       == "  1 other session has already overridden this exact failure -- before "
          "building a fix yourself, check for one already in flight: "
          "`python hooks/lib/claim_work.py list` and recent activity in "
          "`list_sessions`/`event_log.md`.\n")

# --- main(): end-to-end wiring ---------------------------------------------------------
# The note appears in the right branch with the right tense, records itself on an
# override, and stays SILENT on a clean first block -- "overridden 0 times" would be
# noise, not signal, on the very first encounter of a novel failure.
with tempfile.TemporaryDirectory() as _td:
    _usage_log = os.path.join(_td, "override-usage-log.jsonl")
    _log = os.path.join(_td, "event_log.md")
    with io.open(_log, "w", encoding="utf-8") as _f:
        _f.write("---\nname: event_log\n---\n\n# ORA Event Log\n\nintro\n\n"
                 "## 2026-01-01 - seed\n\nbody\n")
    freq_root = tempfile.mkdtemp(prefix="gt-freqcounter-")
    write_dummy_test(freq_root, "test-always-fails.py", "import sys; sys.exit(1)\n")

    _prev_usage = gt.OVERRIDE_USAGE_LOG_OVERRIDE
    _prev_event = gt.EVENT_LOG_OVERRIDE
    _prev_tests_dir = gt.TESTS_DIR_OVERRIDE
    gt.OVERRIDE_USAGE_LOG_OVERRIDE = _usage_log
    gt.EVENT_LOG_OVERRIDE = _log
    gt.TESTS_DIR_OVERRIDE = freq_root
    os.environ["CLAUDE_CODE_SESSION_ID"] = SESSION

    with tempfile.TemporaryDirectory() as sessions_root:
        os.environ["ORA_OVERRIDE_SESSIONS_DIR"] = sessions_root
        try:
            # First block on a novel failure: nothing to report yet -> no frequency note.
            _err = io.StringIO()
            with contextlib.redirect_stderr(_err):
                rc1 = gt.main()
            expect("main: first block on a novel failure -> BLOCKED, exit 1",
                   rc1 == 1, "got %r" % rc1)
            expect("main: first block -> NO frequency note (nothing to report yet)",
                   "This exact failure" not in _err.getvalue(),
                   repr(_err.getvalue()[-300:]))

            # Mint a token and override once.
            mint(sessions_root, SESSION, good_token())
            _err = io.StringIO()
            with contextlib.redirect_stderr(_err):
                rc2 = gt.main()
            expect("main: overridden -> exit 0 (push allowed)", rc2 == 0, "got %r" % rc2)
            expect("main: overridden -> frequency note present, correct tense/count",
                   "has now been overridden 1 time by 1 distinct session"
                   in _err.getvalue(), repr(_err.getvalue()[-400:]))
            expect("main: overridden, only THIS session has ever hit it -> claim hint "
                   "stays silent (no evidence anyone else is fixing it)",
                   "already overridden this exact failure" not in _err.getvalue(),
                   repr(_err.getvalue()[-400:]))
            with io.open(_usage_log, encoding="utf-8") as _f:
                _usage_written = _f.read()
            expect("main: overridden -> the use was actually appended to the state file",
                   os.path.exists(_usage_log) and SESSION in _usage_written,
                   repr(_usage_written))

            # Second block on the SAME failure, no token this time: BLOCKED again, but
            # now the PRIOR override must be visible before a new token is minted.
            for f in glob.glob(os.path.join(sessions_root, SESSION, "overrides", "*")):
                os.remove(f)
            _err = io.StringIO()
            with contextlib.redirect_stderr(_err):
                rc3 = gt.main()
            expect("main: second block, no token -> BLOCKED again, exit 1",
                   rc3 == 1, "got %r" % rc3)
            expect("main: second block -> shows the PRIOR override before a new one is "
                   "minted, in the 'already has been' tense",
                   "already has been overridden 1 time by 1 distinct session"
                   in _err.getvalue(), repr(_err.getvalue()[-400:]))
            expect("main: second block, still only THIS session in the history -> claim "
                   "hint stays silent",
                   "already overridden this exact failure" not in _err.getvalue(),
                   repr(_err.getvalue()[-400:]))
        finally:
            gt.OVERRIDE_USAGE_LOG_OVERRIDE = _prev_usage
            gt.EVENT_LOG_OVERRIDE = _prev_event
            gt.TESTS_DIR_OVERRIDE = _prev_tests_dir
            os.environ.pop("ORA_OVERRIDE_SESSIONS_DIR", None)
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)

# --- main(): claim-check hint fires end-to-end when a DIFFERENT session already hit the
# identical failure signature -- the actual gap this change closes (2026-08-22, OI-136
# follow-up: the informational-only note above did not stop 3 sessions independently
# re-fixing the same governor-drift-probe.py false positive).
with tempfile.TemporaryDirectory() as _td:
    _usage_log = os.path.join(_td, "override-usage-log.jsonl")
    _log = os.path.join(_td, "event_log.md")
    with io.open(_log, "w", encoding="utf-8") as _f:
        _f.write("---\nname: event_log\n---\n\n# ORA Event Log\n\nintro\n\n"
                 "## 2026-01-01 - seed\n\nbody\n")
    freq_root = tempfile.mkdtemp(prefix="gt-hintcounter-")
    write_dummy_test(freq_root, "test-always-fails.py", "import sys; sys.exit(1)\n")

    _prev_usage = gt.OVERRIDE_USAGE_LOG_OVERRIDE
    _prev_event = gt.EVENT_LOG_OVERRIDE
    _prev_tests_dir = gt.TESTS_DIR_OVERRIDE
    gt.OVERRIDE_USAGE_LOG_OVERRIDE = _usage_log
    gt.EVENT_LOG_OVERRIDE = _log
    gt.TESTS_DIR_OVERRIDE = freq_root
    os.environ["CLAUDE_CODE_SESSION_ID"] = SESSION

    with tempfile.TemporaryDirectory() as sessions_root:
        os.environ["ORA_OVERRIDE_SESSIONS_DIR"] = sessions_root
        try:
            # Pre-seed a DIFFERENT session's override of the SAME failure signature.
            # Derived via failure_signature() the same way main() will, rather than
            # hardcoding a hash that would silently rot if the algorithm ever changes.
            sig = gt.failure_signature(
                [{"file": "test-always-fails.py", "status": "fail"}])
            gt.record_override_use("some-other-session", sig, now=datetime.now())

            # BLOCKED path (no token yet): a different session already overrode this
            # exact signature, so both the frequency note AND the claim hint must fire.
            _err = io.StringIO()
            with contextlib.redirect_stderr(_err):
                gt.main()
            expect("main: blocked with a PRIOR OTHER-session override -> claim hint fires",
                   "1 other session has already overridden this exact failure"
                   in _err.getvalue(), repr(_err.getvalue()[-500:]))

            # OVERRIDDEN path: SESSION's own use is now ALSO recorded, but it must never
            # count as "other" -- the hint should still read "1 other", not "2 other".
            mint(sessions_root, SESSION, good_token())
            _err = io.StringIO()
            with contextlib.redirect_stderr(_err):
                gt.main()
            expect("main: overridden with a PRIOR OTHER-session override -> hint fires, "
                   "still '1 other' -- this session's own just-recorded use is excluded",
                   "1 other session has already overridden this exact failure"
                   in _err.getvalue(), repr(_err.getvalue()[-500:]))
            expect("main: overridden with a PRIOR OTHER-session override -> hint does "
                   "NOT inflate to '2 other' by miscounting the caller's own use",
                   "2 other session" not in _err.getvalue(),
                   repr(_err.getvalue()[-500:]))
        finally:
            gt.OVERRIDE_USAGE_LOG_OVERRIDE = _prev_usage
            gt.EVENT_LOG_OVERRIDE = _prev_event
            gt.TESTS_DIR_OVERRIDE = _prev_tests_dir
            os.environ.pop("ORA_OVERRIDE_SESSIONS_DIR", None)
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)

# --- override_active(): smoke-test the shared contract is wired with the RIGHT tier ---
# (token_grants()/parse_token()'s own exhaustive adversarial matrix — duplicate keys,
# oversized, future-dated, path-traversal session ids, etc — is already covered by
# test-git-prepush-doctrine-gate.py and test-ora-autonomy-gate-core.py against the SAME
# shared hooks/lib/override_tokens.py module. Re-asserting all 13 cases a third time
# here would be redundant padding, not added protection; this section proves only that
# THIS gate's Tier name/scope is wired correctly.)
with tempfile.TemporaryDirectory() as td:
    os.environ["ORA_OVERRIDE_SESSIONS_DIR"] = td

    expect("no token -> False", gt.override_active(SESSION) is False)

    tok = mint(td, SESSION, good_token())
    expect("valid session-scoped token -> True", gt.override_active(SESSION) is True)

    mint(td, SESSION, "scope: doctrine-drift\nsession: %s\n" % SESSION)
    expect("wrong scope (a doctrine-drift token) -> False",
           gt.override_active(SESSION) is False)

    mint(td, SESSION, "scope: hook-test-failure\nsession: some-other-session\n")
    expect("session mismatch inside token -> False", gt.override_active(SESSION) is False)

    import time
    p = mint(td, SESSION, good_token())
    old = time.time() - (gt.HOOK_TEST_FAILURE.ttl + 120)
    os.utime(p, (old, old))
    expect("aged token (> TTL) -> False", gt.override_active(SESSION) is False)

    # --- main() wiring: stub run_suite() at the seam, exercise the full decision path -
    tmp_log = os.path.join(td, "event_log_test.md")
    with open(tmp_log, "w", encoding="utf-8") as f:
        f.write("# test log\n\n## 2000-01-01 — seed\n\n- seed entry\n")
    gt.EVENT_LOG_OVERRIDE = tmp_log
    # Isolates record_override_use()'s state-file write the same way EVENT_LOG_OVERRIDE
    # isolates the event_log append above -- without this, test (d) below (a real
    # override) writes to the CANONICAL hooks/_state/override-usage-log.jsonl. Not reset
    # afterward, matching this block's own EVENT_LOG_OVERRIDE convention: nothing later
    # in this script needs canonical either.
    gt.OVERRIDE_USAGE_LOG_OVERRIDE = os.path.join(td, "override-usage-log-test.jsonl")

    real_run_suite = gt.run_suite

    # (a) pass + env-skip only -> exit 0, nothing logged.
    gt.run_suite = lambda root=None: [
        {"file": "test-good.py", "status": "pass", "rc": 0, "output": "ok\n"},
        {"file": "test-envskip.py", "status": "env-skip", "rc": 1,
         "output": "CANNOT RUN: no live fixture\n"},
    ]
    os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
    rc_clean = gt.main()
    expect("main: pass+env-skip only -> exit 0", rc_clean == 0, "got %r" % rc_clean)

    # (b) real failure, no session id in env -> BLOCK (bare-terminal push).
    gt.run_suite = lambda root=None: [
        {"file": "test-bad.py", "status": "fail", "rc": 1, "output": "boom\n"},
    ]
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        rc_noSession = gt.main()
    expect("main: real failure + no session id -> exit 1 (BLOCK)",
           rc_noSession == 1, "got %r" % rc_noSession)
    # Regression guard: main() must actually WRITE the format_summary() report before
    # blocking -- a prior draft of this gate silently dropped that write while adding the
    # discovery floor below, so a blocked push showed a stderr "(see report above)" with
    # nothing above it. Assert the real report content lands on stdout, not just the exit
    # code, so that class of regression fails this suite instead of surviving it.
    summary_out = captured.getvalue()
    expect("main: failing run actually PRINTS the summary report to stdout",
           "1 fail" in summary_out and "test-bad.py" in summary_out,
           "captured stdout was %r" % summary_out)

    # (c) real failure, session id present, no token -> BLOCK, nothing logged.
    os.environ["CLAUDE_CODE_SESSION_ID"] = SESSION
    before = open(tmp_log, encoding="utf-8").read()
    rc_noToken = gt.main()
    after = open(tmp_log, encoding="utf-8").read()
    expect("main: real failure + no token -> exit 1 (BLOCK)",
           rc_noToken == 1, "got %r" % rc_noToken)
    expect("main: block path writes nothing to the log", before == after)

    # (d) real failure, valid token -> allow + LOG, reason preserved.
    mint(td, SESSION, good_token())
    rc_override = gt.main()
    logged = open(tmp_log, encoding="utf-8").read()
    expect("main: real failure + valid token -> exit 0 (allowed)",
           rc_override == 0, "got %r" % rc_override)
    expect("main: override use appended to event_log (newest-first)",
           "hook test" in logged.lower() and "override" in logged.lower())
    expect("main: new entry inserted ABOVE the seed (newest-first)",
           logged.index("## 20") < logged.rindex("2000-01-01"))
    expect("main: the override record names the session",
           SESSION in logged, "session id absent from the logged entry")
    expect("main: the override record carries the token's reason",
           "known-flaky test" in logged, "reason text absent from the logged entry")

    # (e) a clean run must not even look for a token (mirrors the doctrine gate's
    # single-use-safety short-circuit; HOOK_TEST_FAILURE is multi-use today, so this is
    # latent-safety rather than a live bug, same posture as the doctrine gate's own test).
    probed = []
    real_override_token = gt.override_token
    gt.override_token = lambda sid: (probed.append(sid), real_override_token(sid))[1]
    gt.run_suite = lambda root=None: [
        {"file": "test-good.py", "status": "pass", "rc": 0, "output": "ok\n"},
    ]
    rc_clean2 = gt.main()
    gt.override_token = real_override_token
    expect("main: clean run -> exit 0", rc_clean2 == 0, "got %r" % rc_clean2)
    expect("main: clean run never looks for a token (no speculative consume)",
           probed == [], "override_token consulted on a clean run: %r" % probed)

    # (f) discovery floor: zero discovered tests is a gate failure in its own right,
    # NOT eligible for the hook-test-failure override (wrong scope -- "no tests found"
    # is a broken gate, not a failing test). Must block even with a valid token present
    # and even with no session id at all.
    gt.run_suite = lambda root=None: []
    mint(td, SESSION, good_token())
    os.environ["CLAUDE_CODE_SESSION_ID"] = SESSION
    rc_empty_with_token = gt.main()
    expect("main: zero discovered tests -> BLOCK even with a valid override token",
           rc_empty_with_token == 1, "got %r" % rc_empty_with_token)

    os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
    rc_empty_no_session = gt.main()
    expect("main: zero discovered tests -> BLOCK with no session id too",
           rc_empty_no_session == 1, "got %r" % rc_empty_no_session)

    # (g) per-root discovery floor: the TOTAL-emptiness check above misses the case where
    # SOME roots still yield files but one silently doesn't (e.g. hooks/tests/ itself
    # vanishing -- which also carries this very gate's own sentinel test, so its loss
    # would otherwise be invisible). Fake a non-empty root + a genuinely empty real
    # directory as the discovery roots, but stub run_suite to return non-empty results
    # (bypassing the total-emptiness branch), and confirm the per-root check still blocks.
    real_default_test_dirs = gt.default_test_dirs
    empty_root = tempfile.mkdtemp(prefix="gt-emptyroot-")
    nonempty_root = tempfile.mkdtemp(prefix="gt-nonemptyroot-")
    write_dummy_test(nonempty_root, "test-x.py", "print('ok')\n")
    gt.default_test_dirs = lambda: [nonempty_root, empty_root]
    gt.run_suite = lambda root=None: [
        {"file": "test-x.py", "status": "pass", "rc": 0, "output": "ok\n"},
    ]
    rc_partial_empty = gt.main()
    gt.default_test_dirs = real_default_test_dirs
    expect("main: one silently-empty root -> BLOCK even though overall results non-empty",
           rc_partial_empty == 1, "got %r" % rc_partial_empty)

    os.environ.pop("ORA_OVERRIDE_SESSIONS_DIR", None)
    os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
    # Restore run_suite so nothing after this point in a future edit silently inherits a
    # gate that discovers zero tests (code review finding, 2026-07-25).
    gt.run_suite = real_run_suite

# --- TWO TIERS (2026-11-06): choose_tier / changed_paths_for_refs / main wiring ---------
# Real throwaway git repo; "origin" is simulated with refs/remotes/origin/* update-refs, so
# no network and no real remote are involved.
import subprocess as _sp


def _g(repo, *a):
    env = {k: v for k, v in os.environ.items() if k not in gt.GIT_ENV_LEAK_VARS}
    return _sp.run(["git", "-C", repo] + list(a), capture_output=True, text=True,
                   env=env, check=True).stdout.strip()


def _w(repo, rel, text):
    path = os.path.join(repo, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


tier_repo = tempfile.mkdtemp(prefix="gt-tier-")
_g(tier_repo, "init", "-q", "-b", "main")
_g(tier_repo, "config", "user.email", "t@example.invalid")
_g(tier_repo, "config", "user.name", "tier test")
_g(tier_repo, "config", "commit.gpgsign", "false")
for _a in gt.selection.ALWAYS_RUN:
    _w(tier_repo, _a, "print('always')\n")
_w(tier_repo, "hooks/foo-guard.py", "x = 1\n")
_w(tier_repo, "hooks/tests/test-foo-guard.py", "# loads foo-guard.py\nprint('ok')\n")
_w(tier_repo, "hooks/tests/test-slow-unrelated.py", "print('slow')\n")
_w(tier_repo, "maintenance/_tests/test_placeholder.py", "print('ok')\n")
for _parts in gt.TEST_ROOTS[3:] + gt.CI_TEST_ROOTS:  # the empty-root floor needs a test in every root
    _w(tier_repo, "/".join(_parts) + "/test-filler.py", "print('ok')\n")
_g(tier_repo, "add", "-A")
_g(tier_repo, "commit", "-q", "-m", "base")
base_sha = _g(tier_repo, "rev-parse", "HEAD")
_g(tier_repo, "update-ref", "refs/remotes/origin/main", base_sha)
_g(tier_repo, "checkout", "-q", "-b", "feat")
_w(tier_repo, "hooks/foo-guard.py", "x = 2\n")
_g(tier_repo, "commit", "-q", "-am", "change guard")
feat_sha = _g(tier_repo, "rev-parse", "HEAD")

real_claude_dir, real_repo_override = gt.CLAUDE_DIR, gt.REPO_ROOT_OVERRIDE
gt.REPO_ROOT_OVERRIDE = tier_repo
try:
    Z = gt.ZERO_SHA
    ch, why = gt.changed_paths_for_refs(
        "origin", [("refs/heads/feat", feat_sha, "refs/heads/feat", Z)])
    expect("tier: new branch diff = merge-base with origin/main",
           ch == ["hooks/foo-guard.py"] and why is None, "%r %r" % (ch, why))
    _g(tier_repo, "update-ref", "refs/remotes/origin/feat", feat_sha)
    _w(tier_repo, "docs/note.md", "n\n")
    _g(tier_repo, "add", "-A")
    _g(tier_repo, "commit", "-q", "-m", "doc")
    feat2 = _g(tier_repo, "rev-parse", "HEAD")
    ch, why = gt.changed_paths_for_refs(
        "origin", [("refs/heads/feat", feat2, "refs/heads/feat", feat_sha)])
    expect("tier: update push diffs only the new commits", ch == ["docs/note.md"], repr(ch))
    ch, why = gt.changed_paths_for_refs(
        "origin", [("refs/heads/feat", feat2, "refs/heads/main", base_sha)])
    expect("tier: a push updating refs/heads/main demands FULL",
           ch is None and "refs/heads/main" in (why or ""), repr(why))
    ch, why = gt.changed_paths_for_refs("origin", [("(delete)", Z, "refs/heads/old", feat_sha)])
    expect("tier: branch deletion contributes no paths", ch == [] and why is None, repr(ch))
    ch, why = gt.changed_paths_for_refs("origin", [None])
    expect("tier: malformed ref line -> undeterminable", ch is None and why is None)
    ch, why = gt.changed_paths_for_refs(
        "nosuchremote", [("refs/heads/x", feat2, "refs/heads/x", Z)])
    expect("tier: no merge-base (unknown remote) -> undeterminable", ch is None, repr(ch))
    expect("tier: parse_ref_lines flags malformed lines as None",
           gt.parse_ref_lines("a b c\n\nr1 s1 r2 s2\n") == [None, ("r1", "s1", "r2", "s2")])

    # Shim v1 (stdin /dev/null): the destination is unknowable, so FULL -- even on a
    # feature branch, because `git push origin HEAD:main` from here looks identical
    # (independent review 2026-11-06 reproduced a LIGHT verdict for exactly that).
    t = gt.choose_tier(["gate", "origin", "u"], "")
    expect("tier: no ref lines on stdin (shim v1) -> FULL even on a feature branch",
           t["mode"] == "full" and "shim v1" in (t["why_full"] or ""), repr(t))
    expect("tier: no-stdin FULL holds for a HEAD:main-shaped push too",
           gt.choose_tier(["gate", "origin", "u"], "\n\n")["mode"] == "full")
    expect("tier: single-dash flags are not taken as a remote",
           gt.choose_tier(["gate", "-v"], "refs/heads/feat %s refs/heads/feat %s\n"
                          % (feat2, feat_sha))["why_full"].startswith("not invoked"))

    expect("tier: no remote argument -> FULL",
           gt.choose_tier(["gate"], "")["mode"] == "full")
    expect("tier: --full forces FULL",
           gt.choose_tier(["gate", "origin", "u", "--full"], "")["mode"] == "full")
    os.environ["ORA_PREPUSH_TIER"] = "full"
    expect("tier: ORA_PREPUSH_TIER=full forces FULL",
           gt.choose_tier(["gate", "origin", "u"], "")["mode"] == "full")
    os.environ["ORA_PREPUSH_TIER"] = "light"
    t_l = gt.choose_tier(["gate", "origin", "u"],
                         "refs/heads/feat %s refs/heads/main %s\n" % (feat2, base_sha))
    expect("tier: ORA_PREPUSH_TIER=light is NOT a force-light knob (main push stays FULL)",
           t_l["mode"] == "full", repr(t_l))
    os.environ.pop("ORA_PREPUSH_TIER", None)

    # End-to-end LIGHT: discovery + display names rooted at the fixture repo.
    gt.CLAUDE_DIR = tier_repo
    t = gt.choose_tier(["gate", "origin", "u"],
                       "refs/heads/feat %s refs/heads/feat %s\n" % (feat_sha, Z))
    expect("tier e2e: feature push -> LIGHT", t["mode"] == "light", repr(t.get("why_full")))
    expect("tier e2e: selects the changed guard's test",
           "hooks/tests/test-foo-guard.py" in (t["selected"] or []), repr(t["selected"]))
    expect("tier e2e: does NOT select the unrelated slow test",
           "hooks/tests/test-slow-unrelated.py" not in (t["selected"] or []))
    expect("tier e2e: always-run set included",
           all(a in (t["selected"] or []) for a in gt.selection.ALWAYS_RUN))
    # Non-ASCII lib path: git C-quotes it unless -z/quotePath=false, which would dodge the
    # hooks/lib/ prefix trigger (independent review 2026-11-06).
    _w(tier_repo, "hooks/lib/café_helpers.py", "z = 1\n")
    _g(tier_repo, "add", "-A")
    _g(tier_repo, "commit", "-q", "-m", "nonascii lib")
    na_sha = _g(tier_repo, "rev-parse", "HEAD")
    t = gt.choose_tier(["gate", "origin", "u"],
                       "refs/heads/feat %s refs/heads/feat %s\n" % (na_sha, Z))
    expect("tier e2e: non-ASCII hooks/lib path still escalates to FULL",
           t["mode"] == "full" and "hooks/lib/" in (t["why_full"] or ""), repr(t))
    _w(tier_repo, ".github/workflows/full-test-suite.yml", "on: push\n")
    _g(tier_repo, "add", "-A")
    _g(tier_repo, "commit", "-q", "-m", "ci")
    ci_sha = _g(tier_repo, "rev-parse", "HEAD")
    t = gt.choose_tier(["gate", "origin", "u"],
                       "refs/heads/feat %s refs/heads/feat %s\n" % (ci_sha, na_sha))
    expect("tier e2e: editing the CI workflow escalates to FULL", t["mode"] == "full", repr(t))
    saved_cf = gt._closure_files
    gt._closure_files = lambda: 1 / 0
    t = gt.choose_tier(["gate", "origin", "u"],
                       "refs/heads/feat %s refs/heads/feat %s\n" % (feat_sha, Z))
    gt._closure_files = saved_cf
    expect("tier e2e: a crash OUTSIDE the selector also degrades to FULL (no exit 1)",
           t["mode"] == "full" and "raised" in (t["why_full"] or ""), repr(t))
    _w(tier_repo, "hooks/lib/shared.py", "y = 1\n")
    _g(tier_repo, "add", "-A")
    _g(tier_repo, "commit", "-q", "-m", "lib")
    lib_sha = _g(tier_repo, "rev-parse", "HEAD")
    t = gt.choose_tier(["gate", "origin", "u"],
                       "refs/heads/feat %s refs/heads/feat %s\n" % (lib_sha, Z))
    expect("tier e2e: hooks/lib change escalates to FULL",
           t["mode"] == "full" and "hooks/lib/shared.py" in (t["why_full"] or ""), repr(t))
    real_sel = gt.selection
    gt.selection = None
    t = gt.choose_tier(["gate", "origin", "u"],
                       "refs/heads/feat %s refs/heads/feat %s\n" % (feat_sha, Z))
    gt.selection = real_sel
    expect("tier e2e: selector import failure -> FULL, never 'run nothing'",
           t["mode"] == "full")
    saved_select = real_sel.select_tests
    real_sel.select_tests = lambda *a, **k: 1 / 0
    t = gt.choose_tier(["gate", "origin", "u"],
                       "refs/heads/feat %s refs/heads/feat %s\n" % (feat_sha, Z))
    real_sel.select_tests = saved_select
    expect("tier e2e: selector crash -> FULL", t["mode"] == "full", repr(t))

    # main() wiring: LIGHT passes only= to run_suite; FULL keeps the legacy call shape.
    calls = []
    saved_run_suite = gt.run_suite

    def _rec(root=None, only=None):
        calls.append(only)
        return [{"file": "x", "status": "pass", "rc": 0, "output": ""}]
    gt.run_suite = _rec
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = gt.main(["gate", "origin", "u"],
                     "refs/heads/feat %s refs/heads/feat %s\n" % (feat_sha, Z))
    expect("main: LIGHT run passes the selected subset to run_suite",
           rc == 0 and calls and calls[-1] and "hooks/tests/test-foo-guard.py" in calls[-1],
           repr(calls))
    expect("main: LIGHT banner names CI as the full-suite gate",
           "LIGHT tier" in buf.getvalue() and "full-test-suite.yml" in buf.getvalue())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        gt.main(["gate", "origin", "u"],
                "refs/heads/feat %s refs/heads/main %s\n" % (feat_sha, base_sha))
    expect("main: main-target push runs FULL (run_suite called without only=)",
           calls[-1] is None and "FULL tier" in buf.getvalue(), repr(calls[-1:]))

    # --- backup-only push (2026-12-23): no tests for refs/heads/backup/live-primary ---
    # An off-box backup is never merged, and testing it overran push-live-backup.py's limit.
    B = "refs/heads/backup/live-primary"
    bline = "refs/heads/x %s %s %s\n" % (feat_sha, B, base_sha)

    def _mode(stdin, *flags, remote=("origin", "u")):
        return gt.choose_tier(["gate"] + list(remote) + list(flags), stdin)["mode"]

    expect("backup: a push updating only the live backup ref skips the tests",
           _mode(bline) == "skip", _mode(bline))
    # lib_sha touches hooks/lib/, which forces FULL anywhere else
    expect("backup: skips even when the diff touches gate/library paths",
           _mode("refs/heads/x %s %s %s\n" % (lib_sha, B, Z)) == "skip")
    for label, stdin in (
            ("plus main", bline + "refs/heads/x %s refs/heads/main %s\n" % (feat_sha, base_sha)),
            ("plus a feature branch", bline + "refs/heads/x %s refs/heads/feat %s\n" % (feat_sha, Z)),
            ("plus a malformed line", bline + "junk\n"),
            ("a lookalike ref (suffix)", "refs/heads/x %s %s-2 %s\n" % (feat_sha, B, Z)),
            ("another backup/ ref", "refs/heads/x %s refs/heads/backup/other %s\n" % (feat_sha, Z)),
            ("a tag of the same name", "refs/heads/x %s refs/tags/backup/live-primary %s\n" % (feat_sha, Z)),
            ("the backup name as the LOCAL ref only", "%s %s refs/heads/main %s\n" % (B, feat_sha, base_sha)),
            ("no ref lines", ""),
            # git allows these characters in a ref name; str.split()/splitlines() would eat
            # them and read a DIFFERENT ref as the backup ref (review, 2026-12-23)
            ("a trailing no-break space", "refs/heads/x %s %s\u00a0 %s\n" % (feat_sha, B, Z)),
            ("a trailing ideographic space", "refs/heads/x %s %s\u3000 %s\n" % (feat_sha, B, Z)),
            ("a U+2028 inside the ref", "refs/heads/x %s %s\u2028 %s\n" % (feat_sha, B, Z))):
        expect("backup: %s does not skip" % label, _mode(stdin) != "skip", _mode(stdin))
    expect("backup: --full still runs everything", _mode(bline, "--full") == "full")
    os.environ["ORA_PREPUSH_TIER"] = "full"
    expect("backup: ORA_PREPUSH_TIER=full still runs everything", _mode(bline) == "full")
    os.environ.pop("ORA_PREPUSH_TIER", None)
    expect("backup: a hand run (no remote) is still FULL", _mode(bline, remote=()) == "full")

    calls[:] = []
    gt.run_suite = _rec
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = gt.main(["gate", "origin", "u"], bline)
    expect("backup: main() exits 0 without running any test and says so",
           rc == 0 and calls == [] and "SKIPPED" in buf.getvalue() and B in buf.getvalue(),
           "rc=%r calls=%r %r" % (rc, calls, buf.getvalue()))

    gt.run_suite = saved_run_suite
    expect("build_override_entry: LIGHT tier note is recorded",
           "LIGHT-tier subset" in gt.build_override_entry(
               session_id=SESSION, tier_note="LIGHT-tier subset (3 files)"))
finally:
    gt.CLAUDE_DIR, gt.REPO_ROOT_OVERRIDE = real_claude_dir, real_repo_override
    os.environ.pop("ORA_PREPUSH_TIER", None)
    gt._force_rmtree(tier_repo)

# --- ORA_GATE_MAX_PARALLEL: worker-count override (2026-11-06, CI capacity) ----------
# The 4-vCPU GitHub runner cannot carry 8 subprocess-heavy files at once (480s x2
# timeouts on otherwise-passing files). The override may only LOWER the pool: the
# MAX_PARALLEL_TESTS ceiling protects the interactive dev box from oversubscription.
for raw, want, why in (
        (None, gt.MAX_PARALLEL_TESTS, "unset -> the fixed default"),
        ("3", 3, "a valid lower count is honoured"),
        ("1", 1, "1 = sequential is allowed"),
        (" 2 ", 2, "surrounding whitespace is tolerated"),
        ("99", gt.MAX_PARALLEL_TESTS, "above the ceiling is capped, never raised"),
        ("0", gt.MAX_PARALLEL_TESTS, "0 is invalid -> default"),
        ("-2", gt.MAX_PARALLEL_TESTS, "negative is invalid -> default"),
        ("abc", gt.MAX_PARALLEL_TESTS, "non-integer is invalid -> default"),
        ("", gt.MAX_PARALLEL_TESTS, "empty is invalid -> default"),
        ("2.5", gt.MAX_PARALLEL_TESTS, "non-integer number is invalid -> default")):
    env = {} if raw is None else {"ORA_GATE_MAX_PARALLEL": raw}
    with contextlib.redirect_stderr(io.StringIO()):
        got = gt.max_parallel_tests(env)
    expect("max_parallel_tests: %s (%r)" % (why, raw), got == want, "got %r" % got)

_warn = io.StringIO()
with contextlib.redirect_stderr(_warn):
    gt.max_parallel_tests({"ORA_GATE_MAX_PARALLEL": "abc"})
expect("max_parallel_tests: an invalid value is reported, not silently ignored",
       "ORA_GATE_MAX_PARALLEL" in _warn.getvalue(), _warn.getvalue())

# run_suite() must size its pool from the override (seam: capture max_workers).
_seen_workers = []
_real_tpe = gt.concurrent.futures.ThreadPoolExecutor


class _SpyTPE(_real_tpe):
    def __init__(self, max_workers=None, *a, **kw):
        _seen_workers.append(max_workers)
        super().__init__(max_workers, *a, **kw)


_saved_env = os.environ.get("ORA_GATE_MAX_PARALLEL")
gt.concurrent.futures.ThreadPoolExecutor = _SpyTPE
try:
    os.environ["ORA_GATE_MAX_PARALLEL"] = "2"
    gt.run_suite(fixture_root)
finally:
    gt.concurrent.futures.ThreadPoolExecutor = _real_tpe
    if _saved_env is None:
        os.environ.pop("ORA_GATE_MAX_PARALLEL", None)
    else:
        os.environ["ORA_GATE_MAX_PARALLEL"] = _saved_env
expect("run_suite: pool sized by ORA_GATE_MAX_PARALLEL", _seen_workers == [2],
       "max_workers seen: %r" % _seen_workers)

# --- heavy-run lock wiring (2026-12-19) ----------------------------------------------
class _StubLock:
    def __init__(self):
        self.events = []

    def acquire(self, label):
        self.events.append("acquire")
        return self

    def release(self):
        self.events.append("release")


_real_lock_mod, _real_rs = gt.heavy_lock, gt.run_suite
_many = ["t%d" % i for i in range(gt.HEAVY_RUN_MIN_FILES)]
try:
    expect("heavy lock: the real module is importable from the gate", _real_lock_mod is not None)
    for tier, total, want, why in (
            ({"mode": "full", "selected": None}, 100, ["acquire", "run", "release"],
             "FULL run holds the lock around run_suite"),
            ({"mode": "light", "selected": _many}, 100, ["acquire", "run", "release"],
             "a big LIGHT pick holds it too"),
            ({"mode": "light", "selected": _many[1:]}, 100, ["run"],
             "a small LIGHT pick does not queue")):
        stub = gt.heavy_lock = _StubLock()
        gt.run_suite = lambda root=None, only=None: stub.events.append("run") or ["r"]
        got = gt.run_suite_queued(tier, total)
        expect("heavy lock: " + why, stub.events == want and got == ["r"], repr(stub.events))

    stub = gt.heavy_lock = _StubLock()

    def _raise(root=None, only=None):
        raise RuntimeError("boom")
    gt.run_suite = _raise
    try:
        gt.run_suite_queued({"mode": "full", "selected": None}, 100)
        _raised = False
    except RuntimeError:
        _raised = True
    expect("heavy lock: released when run_suite raises, and the error still surfaces",
           _raised and stub.events == ["acquire", "release"], repr(stub.events))

    gt.heavy_lock = None
    gt.run_suite = lambda root=None, only=None: ["ran"]
    expect("heavy lock: a missing module never stops the tests running",
           gt.run_suite_queued({"mode": "full", "selected": None}, 100) == ["ran"])
    gt.heavy_lock = object()  # imports, but has no acquire()
    with contextlib.redirect_stderr(io.StringIO()):
        expect("heavy lock: a half-broken module never stops the tests running",
               gt.run_suite_queued({"mode": "full", "selected": None}, 100) == ["ran"])

    stub = gt.heavy_lock = _StubLock()
    gt.run_suite = lambda root=None, only=None: stub.events.append("run") or [
        {"file": "x", "status": "pass", "rc": 0, "output": ""}]
    with contextlib.redirect_stdout(io.StringIO()):
        _rc = gt.main(["gate"], "")
    expect("heavy lock: main() itself runs the suite inside the lock",
           _rc == 0 and stub.events == ["acquire", "run", "release"], repr(stub.events))
finally:
    gt.heavy_lock, gt.run_suite = _real_lock_mod, _real_rs

passed = sum(1 for ok, _ in results if ok)
print("\ngit-prepush-hook-tests-gate tests: %d/%d passed" % (passed, len(results)))
sys.exit(0 if passed == len(results) else 1)
