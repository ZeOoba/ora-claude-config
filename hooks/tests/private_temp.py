#!/usr/bin/env python3
"""Give a directly-run test script its own temp folder, removed when the script exits.

WHY: hooks/git-prepush-hook-tests-gate.py gives every test it launches a private TEMP. Running
the same file by hand (`python hooks/tests/test-x.py`, what a session does all day) skipped
that, so its fixtures stayed in the shared %TEMP% for good: over 90,000 folders by 2026-12-23.

USE: `import private_temp  # noqa: F401`, directly after the script's first import. Importing it
is enough. test-private-temp.py fails if a test that makes temp files does not import it.

HOW: it makes <TEMP>/ora-gate-tmp/run-XXXX, the gate's own layout, and points TEMP/TMP/TMPDIR at
it, so child processes follow. A folder orphaned by a killed run is therefore removed by the
gate's age-gated sweep of that one parent. A script that already runs inside such a folder
(started by the gate, or by another test) does nothing: whoever made the folder removes it.

Housekeeping only: it never raises and never changes a test's exit code.
"""
import atexit
import os
import shutil
import stat
import sys
import tempfile
import time

PARENT_NAME = "ora-gate-tmp"  # SCRATCH_PARENT_NAME in git-prepush-hook-tests-gate.py
RUN_PREFIX = "run-"
_VARS = ("TEMP", "TMP", "TMPDIR")


def _inside_run_dir(path):
    parent, name = os.path.split(os.path.abspath(path))
    return name.startswith(RUN_PREFIX) and os.path.basename(parent) == PARENT_NAME


def _rmtree(path):
    def _fix(func, p, *_):  # git object files are read-only on Windows
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass
    if os.name == "nt" and not path.startswith("\\\\"):
        path = "\\\\?\\" + os.path.abspath(path)  # some tests build paths over 260 characters
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_fix)
    else:
        shutil.rmtree(path, onerror=_fix)


def _remove(path, owner_pid):
    if os.getpid() != owner_pid or not _inside_run_dir(path):
        return
    try:
        # Windows cannot delete a folder that is some process's working directory.
        os.chdir(os.path.dirname(path))
    except OSError:
        pass
    for wait in (0.2, 0.5, 1.0, 0):  # a child that is still exiting can hold a file briefly
        try:
            _rmtree(path)
        except OSError:
            pass
        if not os.path.lexists(path):
            return
        time.sleep(wait)


def activate():
    """Redirect this process to a new private folder. Returns it, or None if nothing was done."""
    try:
        if _inside_run_dir(tempfile.gettempdir()):
            return None
        parent = os.path.join(tempfile.gettempdir(), PARENT_NAME)
        os.makedirs(parent, exist_ok=True)
        run_dir = tempfile.mkdtemp(prefix=RUN_PREFIX, dir=parent)
    except OSError:
        return None  # the test still runs, on the shared temp folder
    for var in _VARS:
        os.environ[var] = run_dir
    tempfile.tempdir = None  # drop the cached value so gettempdir() re-reads the environment
    atexit.register(_remove, run_dir, os.getpid())
    return run_dir


RUN_DIR = activate()
