#!/usr/bin/env python3
"""Tests for append-event-log.py — the collision-safe newest-first inserter.

Why this exists: 2026-06-11 saw three stale-anchor collisions in one day from
concurrent sessions Edit-anchoring the same event_log.md header. The helper's
pure function inserts a new '## ' entry immediately BEFORE the first existing
'## ' entry (newest-first), preserving frontmatter and intro prose.

Run: python test-append-event-log.py   (exit 0 = all pass)
"""
import ctypes
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import glob
import importlib.util
import os
import sys
import tempfile

HOOKS_LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", "hooks", "tests", "lib")
sys.path.insert(0, os.path.abspath(HOOKS_LIB))
import gitfixture  # noqa: E402  (shared repo fixture -- open-items-tracker.md#OI-061/#OI-072)

# This test spins up its own throwaway git repos in temp dirs (_make_temp_git_repo
# below). When invoked as part of the real pre-push hook chain, git sets
# GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE (etc.) in this process's environment so IT can
# operate on the outer repo -- but those same vars leak into every subprocess git call
# below and silently redirect them at the outer repo instead of the temp one (proven:
# the outer repo's own core.bare briefly flips to true, and later git operations there
# fail with "must be run in a work tree" -- see hooks/tests/test-eos-review-gate.py's
# identical comment, where this was first diagnosed 2026-07-25). Same fix, same list.
for _v in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
           "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
    os.environ.pop(_v, None)

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "ael", os.path.join(HERE, "append-event-log.py"))
ael = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ael)

results = []


def expect(label, cond, detail=""):
    results.append((bool(cond), label))
    if not cond:
        print("  FAIL: %s %s" % (label, detail))


DOC = ("---\nname: event_log\n---\n\n# ORA Event Log (append-only, newest first)\n\n"
       "Intro prose line.\n\n## 2026-06-10 — older entry\n- detail\n")
ENTRY = "## 2026-06-11 — new entry\n- new detail"

out = ael.insert_newest(DOC, ENTRY)
expect("inserts before first '## '", out.index("## 2026-06-11") < out.index("## 2026-06-10"))
expect("frontmatter preserved", out.startswith("---\nname: event_log\n---"))
expect("intro prose preserved before entry",
       out.index("Intro prose line.") < out.index("## 2026-06-11"))
expect("older entry intact", "## 2026-06-10 — older entry\n- detail" in out)
expect("blank-line separation", "\n\n## 2026-06-11" in out and "new detail\n\n## 2026-06-10" in out)

# no existing entries -> append at end
no_entries = "---\nx: y\n---\n\n# ORA Event Log\n\nIntro.\n"
out2 = ael.insert_newest(no_entries, ENTRY)
expect("no entries -> appended at end", out2.rstrip().endswith("- new detail"))
expect("no entries -> intro intact", "Intro." in out2)

# idempotence of shape: inserting twice keeps both, newest first
out3 = ael.insert_newest(out, "## 2026-06-12 — newest")
expect("second insert lands first",
       out3.index("## 2026-06-12") < out3.index("## 2026-06-11") < out3.index("## 2026-06-10"))

# entry must be a dated '## ' header
try:
    ael.insert_newest(DOC, "not a header")
    expect("rejects non-'## ' entry", False)
except ValueError:
    expect("rejects non-'## ' entry", True)

# '## ' inside frontmatter or intro must not be mistaken for an entry anchor
tricky = "---\ndescription: \"## not an entry\"\n---\n\n# ORA Event Log\n\n## 2026-06-09 — real\n"
out4 = ael.insert_newest(tricky, ENTRY)
expect("frontmatter '## ' not used as anchor",
       out4.index("## 2026-06-11") > out4.index('description'))
expect("real entry still after new one", out4.index("## 2026-06-11") < out4.index("## 2026-06-09"))

# --- in-place fallback (2026-07-16): reproduces the real production failure mode
# (Restart Manager identified Claude.exe holding event_log.md open, which blocks
# os.replace but not direct reads/writes -- memory reference_event_log_app_handle_lock.md)
# by opening our own temp log with a share mode that omits FILE_SHARE_DELETE. Pure
# stdlib (ctypes), Windows-only, matching this machine.

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = -1


class _HoldWithoutDeleteShare:
    """Opens `path` without FILE_SHARE_DELETE for the block's duration -- exactly
    what blocks os.replace/os.rename onto that path while leaves direct
    read/write untouched (proven against this same file in the 2026-07-16
    investigation)."""
    def __init__(self, path):
        self.path = path
        self.handle = None

    def __enter__(self):
        self.handle = _k32.CreateFileW(
            self.path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
            None, OPEN_EXISTING, 0, None)
        if self.handle in (0, INVALID_HANDLE_VALUE):
            raise OSError("CreateFileW failed, GetLastError=%d" % ctypes.get_last_error())
        return self

    def __exit__(self, *exc):
        _k32.CloseHandle(self.handle)


def _make_temp_log(content):
    fd, path = tempfile.mkstemp(suffix="_event_log.md", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def _cleanup(path):
    # ".tmp-append" is now suffixed with pid+nanoseconds per attempt (2026-09-07,
    # closing the shared-tmp-filename race -- see append-event-log.py's module
    # docstring LOCK section), so sweep it by glob rather than an exact name.
    for p in [path, path + ".inplace-backup", path + ".lock"] + \
             glob.glob(path + ".tmp-append.*"):
        if os.path.exists(p):
            os.remove(p)


log_seed = "---\nname: event_log\n---\n\n# Log\n\n## 2026-06-10 — older\n- d\n"
new_entry = "## 2026-07-16 — in-place fallback test\n- detail"

# sanity: os.replace really is blocked while the handle is held (confirms the
# simulation matches the real bug, not a no-op)
path = _make_temp_log(log_seed)
try:
    with _HoldWithoutDeleteShare(path):
        try:
            ael._atomic_insert(path, new_entry)
            expect("sanity: os.replace blocked while handle held", False,
                   "(expected PermissionError, atomic insert unexpectedly succeeded)")
        except ValueError:
            raise
        except Exception:
            expect("sanity: os.replace blocked while handle held", True)
finally:
    _cleanup(path)

# _inplace_insert on its own: writes through, backs up prior content, verifies
path = _make_temp_log(log_seed)
try:
    ael._inplace_insert(path, new_entry)
    with open(path, encoding="utf-8") as f:
        result = f.read()
    expect("_inplace_insert applies the entry", "in-place fallback test" in result)
    # On success the backup has discharged its purpose and is removed (2026-07-16 --
    # it used to strand next to the log). The "backup survives a FAILED write" half of
    # the net is asserted in the residue block below.
    expect("_inplace_insert removes the backup once the write verifies",
           not os.path.exists(path + ".inplace-backup"))
finally:
    _cleanup(path)

# _insert_or_inplace with try_inplace=True succeeds via fallback while the atomic
# path is blocked -- this is the actual production scenario
path = _make_temp_log(log_seed)
try:
    with _HoldWithoutDeleteShare(path):
        ok = ael._insert_or_inplace(path, new_entry, try_inplace=True)
        expect("_insert_or_inplace succeeds via in-place fallback under lock", ok is True)
    with open(path, encoding="utf-8") as f:
        result = f.read()
    expect("fallback result contains the new entry", "in-place fallback test" in result)
    expect("fallback result still has the older entry", "## 2026-06-10 — older" in result)
finally:
    _cleanup(path)

# _insert_or_inplace with try_inplace=False must NOT fall back -- it should
# propagate the atomic failure so callers can control when fallback kicks in
path = _make_temp_log(log_seed)
try:
    with _HoldWithoutDeleteShare(path):
        try:
            ael._insert_or_inplace(path, new_entry, try_inplace=False)
            expect("try_inplace=False propagates the atomic failure", False,
                   "(expected an exception, none raised)")
        except ValueError:
            raise
        except Exception:
            expect("try_inplace=False propagates the atomic failure", True)
    with open(path, encoding="utf-8") as f:
        result = f.read()
    expect("try_inplace=False leaves the log untouched", result == log_seed)
finally:
    _cleanup(path)

# malformed entry must raise ValueError immediately, even under lock, and never
# spool or fall back to in-place (retrying a bad entry can't fix it)
path = _make_temp_log(log_seed)
try:
    with _HoldWithoutDeleteShare(path):
        try:
            ael._insert_or_inplace(path, "not a header", try_inplace=True)
            expect("malformed entry raises ValueError even under lock", False)
        except ValueError:
            expect("malformed entry raises ValueError even under lock", True)
finally:
    _cleanup(path)

# end-to-end: main() must append via the fallback (not spool) when the log is
# locked for its whole run -- reproduces + regression-guards the 2026-07-16 incident
path = _make_temp_log(log_seed)
entry_fd, entry_path = tempfile.mkstemp(suffix=".md", text=True)
with os.fdopen(entry_fd, "w", encoding="utf-8") as f:
    f.write(new_entry)
try:
    with _HoldWithoutDeleteShare(path):
        rc = ael.main(["--entry-file", entry_path, "--log", path])
    expect("main() exits 0 under a full-run lock", rc == 0)
    with open(path, encoding="utf-8") as f:
        result = f.read()
    expect("main() appended the entry despite the lock (no data loss)",
           "in-place fallback test" in result)
    pending_dir = path + ".pending"
    spooled = os.path.isdir(pending_dir) and any(
        n.endswith(".md") for n in os.listdir(pending_dir))
    expect("main() did NOT spool -- the fallback made it unnecessary", not spooled)
finally:
    _cleanup(path)
    if os.path.exists(entry_path):
        os.remove(entry_path)
    pending_dir = path + ".pending"
    if os.path.isdir(pending_dir):
        for n in os.listdir(pending_dir):
            os.remove(os.path.join(pending_dir, n))
        os.rmdir(pending_dir)

# --- scratch-file residue (2026-07-16, same day as the fallback itself): both write
# paths leaked a ~480KB scratch file next to event_log.md. os.replace is the ONLY
# thing that consumes .tmp-append, so a blocked atomic attempt orphaned it -- and the
# in-place fallback that rescued the append writes straight to the log and never
# picked it up. The harm is that an orphan reads as unmerged data and costs a real
# investigation to clear. NOTE (2026-09-07): ".tmp-append" now carries a pid+ns
# suffix per attempt (see append-event-log.py's LOCK section), so this checks by
# glob rather than an exact name -- ".lock" is deliberately excluded: it is a
# permanent sidecar, not residue (same docstring).

def _residue(path):
    """Scratch files still on disk next to `path` (excludes the permanent .lock
    sidecar -- see the comment above)."""
    found = [os.path.basename(p)[len(os.path.basename(path)):]
             for p in glob.glob(path + ".tmp-append.*")]
    found += [".inplace-backup"] if os.path.exists(path + ".inplace-backup") else []
    return sorted(found)


# a blocked atomic insert must not strand its scratch file
path = _make_temp_log(log_seed)
try:
    with _HoldWithoutDeleteShare(path):
        try:
            ael._atomic_insert(path, new_entry)
            expect("sanity: atomic insert blocked (residue test)", False,
                   "(expected PermissionError)")
        except ValueError:
            raise
        except Exception:
            pass
    expect("blocked _atomic_insert leaves no .tmp-append", _residue(path) == [], _residue(path))
finally:
    _cleanup(path)

# a verified in-place write makes its backup redundant -> no residue
path = _make_temp_log(log_seed)
try:
    ael._inplace_insert(path, new_entry)
    expect("verified _inplace_insert removes its .inplace-backup",
           _residue(path) == [], _residue(path))
finally:
    _cleanup(path)

# ...but a FAILED in-place write must KEEP the backup -- recovery is its whole purpose.
# Fails only the log's "w" open, so the backup is written and the log write then dies.
path = _make_temp_log(log_seed)
_real_open = open


def _open_failing_log_write(p, *a, **k):
    if p == path and a and a[0] == "w":
        raise PermissionError("simulated mid-write failure")
    return _real_open(p, *a, **k)


ael.open = _open_failing_log_write
try:
    try:
        ael._inplace_insert(path, new_entry)
        expect("failed _inplace_insert raises", False, "(no exception)")
    except ValueError:
        raise
    except Exception:
        expect("failed _inplace_insert raises", True)
finally:
    del ael.open
try:
    backup_path = path + ".inplace-backup"
    expect("failed _inplace_insert KEEPS its backup (recovery net intact)",
           os.path.exists(backup_path))
    expect("kept backup holds the prior content",
           os.path.exists(backup_path)
           and _real_open(backup_path, encoding="utf-8").read() == log_seed)
finally:
    _cleanup(path)

# the actual production scenario: fallback rescues the append under lock, no residue
path = _make_temp_log(log_seed)
try:
    with _HoldWithoutDeleteShare(path):
        ael._insert_or_inplace(path, new_entry, try_inplace=True)
    expect("in-place fallback under lock leaves no residue", _residue(path) == [], _residue(path))
finally:
    _cleanup(path)

# end-to-end regression for the 2026-07-16 incident: main() under a full-run lock
# appended correctly but stranded a 480KB .tmp-append next to the log
path = _make_temp_log(log_seed)
entry_fd, entry_path = tempfile.mkstemp(suffix=".md", text=True)
with os.fdopen(entry_fd, "w", encoding="utf-8") as f:
    f.write(new_entry)
try:
    with _HoldWithoutDeleteShare(path):
        rc = ael.main(["--entry-file", entry_path, "--log", path])
    expect("main() under lock exits 0 (residue test)", rc == 0)
    with open(path, encoding="utf-8") as f:
        expect("main() under lock still appended the entry", "in-place fallback test" in f.read())
    expect("main() under lock leaves no residue (2026-07-16 regression)",
           _residue(path) == [], _residue(path))
finally:
    _cleanup(path)
    if os.path.exists(entry_path):
        os.remove(entry_path)
    pending_dir = path + ".pending"
    if os.path.isdir(pending_dir):
        for n in os.listdir(pending_dir):
            os.remove(os.path.join(pending_dir, n))
        os.rmdir(pending_dir)

# --- warn_if_uncommitted_backlog(): 2026-07-17, the systematization follow-up
# from a session that hit event_log.md piling up multi-session uncommitted
# entries. Best-effort, never-blocking -- test both the WARN and the silent
# paths, and confirm it never raises regardless of git/repo state. ---
import io
import subprocess


def _run_git(args, cwd):
    subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True)


def _make_temp_git_repo():
    """Shared template-and-copy fixture (open-items-tracker.md#OI-061/#OI-072),
    following the precedent set by maintenance/_tests/test_cross_repo_wip_scan.py
    (45fb073). Same shape as the hand-rolled version this replaces: init + user
    config, no commits -- this file's own _run_git add/commit calls build on top
    of it. `identity` is passed explicitly, matching what the original hand-rolled
    fixture used (per OI-072: always pass the caller's original value, never rely
    on gitfixture's default, even when -- as here -- they happen to be equal).
    No assertion in this file inspects commit author identity; every downstream
    check only reads warn_if_uncommitted_backlog()'s stderr output.
    """
    return gitfixture.blank_repo(prefix="ael-warn-repo-", identity=("t@t.t", "t"))


def _captured_stderr_of(fn, *a, **kw):
    old = sys.stderr
    sys.stderr = io.StringIO()
    try:
        fn(*a, **kw)
        return sys.stderr.getvalue()
    finally:
        sys.stderr = old


repo = _make_temp_git_repo()
log_path = os.path.join(repo, "event_log.md")
with open(log_path, "w", encoding="utf-8") as f:
    f.write(DOC)
_run_git(["add", "event_log.md"], repo)
_run_git(["commit", "-q", "-m", "base"], repo)

# below threshold: append 1 entry (< UNCOMMITTED_BACKLOG_WARN_AT), expect silence
content = open(log_path, encoding="utf-8").read()
open(log_path, "w", encoding="utf-8").write(
    ael.insert_newest(content, "## 2026-07-17 — entry 1\n- x"))
err = _captured_stderr_of(ael.warn_if_uncommitted_backlog, log_path)
expect("below threshold: no WARN", err == "", err)

# at threshold: append enough more entries to reach UNCOMMITTED_BACKLOG_WARN_AT
# total uncommitted headers, expect a WARN naming the count
for i in range(2, ael.UNCOMMITTED_BACKLOG_WARN_AT + 1):
    content = open(log_path, encoding="utf-8").read()
    open(log_path, "w", encoding="utf-8").write(
        ael.insert_newest(content, "## 2026-07-17 — entry %d\n- x" % i))
err = _captured_stderr_of(ael.warn_if_uncommitted_backlog, log_path)
expect("at threshold: WARN fires", "WARN" in err, err)
expect("WARN names the actual count",
       str(ael.UNCOMMITTED_BACKLOG_WARN_AT) in err, err)

# committing clears the backlog -> silence again
_run_git(["add", "event_log.md"], repo)
_run_git(["commit", "-q", "-m", "land the backlog"], repo)
err = _captured_stderr_of(ael.warn_if_uncommitted_backlog, log_path)
expect("after commit: backlog cleared, no WARN", err == "", err)

# mutation check: threshold math is not vacuous -- one entry short of
# threshold must NOT warn, confirming the >= boundary is exercised for real
content = open(log_path, encoding="utf-8").read()
for i in range(1, ael.UNCOMMITTED_BACKLOG_WARN_AT):
    content = ael.insert_newest(content, "## 2026-07-17 — pre-thresh %d\n- x" % i)
open(log_path, "w", encoding="utf-8").write(content)
err = _captured_stderr_of(ael.warn_if_uncommitted_backlog, log_path)
expect("one short of threshold: still silent (boundary is real, not off-by-one)",
       err == "", err)

# never a git repo -> silent, never raises
non_repo = tempfile.mkdtemp(prefix="ael-warn-norepo-")
non_repo_log = os.path.join(non_repo, "event_log.md")
with open(non_repo_log, "w", encoding="utf-8") as f:
    f.write(DOC)
try:
    err = _captured_stderr_of(ael.warn_if_uncommitted_backlog, non_repo_log)
    expect("non-repo path never raises and stays silent", err == "", err)
except Exception as e:
    expect("non-repo path never raises", False, str(e))

# main() still returns 0 and still appends even when the warn path is exercised
entry_fd, entry_path = tempfile.mkstemp(suffix=".md", text=True)
with os.fdopen(entry_fd, "w", encoding="utf-8") as f:
    f.write("## 2026-07-17 — via main()\n- x")
rc = ael.main(["--entry-file", entry_path, "--log", log_path])
expect("main() still exits 0 when the backlog warning also fires", rc == 0)
with open(log_path, encoding="utf-8") as f:
    expect("main() still appended the entry", "via main()" in f.read())
os.remove(entry_path)

# 2026-09-22 (/insights): main() rejects a malformed header UP FRONT with a readable
# message and exit 1 -- no traceback, no write. An undated '## Foo' used to be written
# (insert_newest only checks the '## ' prefix) yet is not an entry to entry_blocks().
for bad in ("## Undated heading\n- x", "2026-09-22 — no hashes\n- x",
            "### 2026-09-22 — wrong level\n- x"):
    with open(log_path, encoding="utf-8") as f:
        before = f.read()
    efd, epath = tempfile.mkstemp(suffix=".md", text=True)
    with os.fdopen(efd, "w", encoding="utf-8") as f:
        f.write(bad)
    try:
        err = _captured_stderr_of(ael.main, ["--entry-file", epath, "--log", log_path])
        rc_bad = ael.main(["--entry-file", epath, "--log", log_path])
        expect("rejects malformed header %r with exit 1" % bad[:20], rc_bad == 1)
        expect("rejection names the expected format", "## YYYY-MM-DD" in err, err)
    except Exception as e:
        expect("malformed header does not raise", False, repr(e))
    with open(log_path, encoding="utf-8") as f:
        expect("malformed header wrote nothing", f.read() == before)
    os.remove(epath)

# 2026-11-08 audit event-log-unicodedecodeerror-is-valueerror: UnicodeDecodeError IS a
# ValueError, so main()'s `except ValueError: raise` turned an undecodable log (a stray
# invalid byte from another writer) into a traceback -- the entry was neither appended nor
# spooled. Only a MALFORMED ENTRY may skip the retry/spool net; an unreadable log must spool.
_bad_dir = tempfile.mkdtemp(prefix="ael-baddecode-")
_bad_log = os.path.join(_bad_dir, "event_log.md")
with open(_bad_log, "wb") as f:
    f.write(b"# Event log\n\n## 2026-11-01 \xe2\x80\x94 older\n- body \xff\xfe bad byte\n")
with open(_bad_log, "rb") as f:
    _bad_before = f.read()
efd, epath = tempfile.mkstemp(suffix=".md", text=True)
with os.fdopen(efd, "w", encoding="utf-8") as f:
    f.write("## 2026-11-08 — zephyr corp decode test\n- body")
_saved_sleep = ael.time.sleep
ael.time.sleep = lambda s: None
try:
    try:
        rc_bad = ael.main(["--entry-file", epath, "--log", _bad_log])
    except Exception as e:
        rc_bad = "raised %r" % (e,)
finally:
    ael.time.sleep = _saved_sleep
expect("undecodable log: main() exits 0 (entry spooled, not lost)", rc_bad == 0, repr(rc_bad))
_spooled = glob.glob(os.path.join(ael.spool_dir_for(_bad_log), "*.md"))
expect("undecodable log: entry landed in the spool",
       len(_spooled) == 1 and "decode test" in open(_spooled[0], encoding="utf-8").read(),
       _spooled)
with open(_bad_log, "rb") as f:
    expect("undecodable log: log bytes untouched", f.read() == _bad_before)
os.remove(epath)
expect("MalformedEntryError is what insert_newest raises (still a ValueError subclass)",
       issubclass(ael.MalformedEntryError, ValueError))
try:
    ael.insert_newest("x", "no header")
    expect("insert_newest raises MalformedEntryError", False)
except ael.MalformedEntryError:
    expect("insert_newest raises MalformedEntryError", True)


# --- auto-commit after a successful append (2026-11-14) -----------------------------
# A throwaway repo with its own empty hooks dir, so no real ORA hook runs here.
import shutil as _sh
import subprocess as _sp


def _g(repo, *args):
    return _sp.run(["git", "-C", repo, *args], capture_output=True, encoding="utf-8",
                   errors="replace")


def _make_repo(branch="live/primary-checkout"):
    repo = tempfile.mkdtemp(prefix="ael_autocommit_")
    hooks = os.path.join(repo, ".nohooks")
    os.makedirs(hooks)
    _g(repo, "init", "-q", "-b", branch)
    for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"),
                 ("core.hooksPath", hooks), ("commit.gpgsign", "false"),
                 ("core.autocrlf", "false")):
        _g(repo, "config", k, v)
    os.makedirs(os.path.join(repo, "memory"))
    log = os.path.join(repo, "memory", "event_log.md")
    with open(log, "w", encoding="utf-8", newline="\n") as f:
        f.write(log_seed)
    with open(os.path.join(repo, "other.md"), "w", encoding="utf-8") as f:
        f.write("x\n")
    _g(repo, "add", "-A")
    _g(repo, "commit", "-q", "-m", "seed")
    return repo, log


def _entry_file(title):
    fd, p = tempfile.mkstemp(suffix="_entry.md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("## 2026-11-14 — %s\n- d\n" % title)
    return p


def _count(repo):
    return int(_g(repo, "rev-list", "--count", "HEAD").stdout.strip())


_saved_env = {k: os.environ.pop(k, None) for k in (ael.AUTOCOMMIT_OFF_ENV,
                                                    ael.AUTOCOMMIT_BRANCHES_ENV)}
try:
    # 1. commits the log only, on the landing branch, leaving other staged work alone
    repo, log = _make_repo()
    with open(os.path.join(repo, "other.md"), "w", encoding="utf-8") as f:
        f.write("another session's staged edit\n")
    _g(repo, "add", "other.md")
    ep = _entry_file("autocommit one")
    rc1 = ael.main(["--entry-file", ep, "--log", log])
    shown = _g(repo, "show", "--name-only", "--format=%s", "HEAD").stdout
    expect("autocommit: append exits 0", rc1 == 0, rc1)
    expect("autocommit: one new commit", _count(repo) == 2, _count(repo))
    expect("autocommit: commit holds only the log",
           shown.strip().splitlines()[-1] == "memory/event_log.md", shown)
    expect("autocommit: subject names the entry",
           shown.startswith("memory(event_log): 2026-11-14 — autocommit one"), shown)
    expect("autocommit: another session's staged file stays staged, uncommitted",
           _g(repo, "diff", "--cached", "--name-only").stdout.strip() == "other.md")
    expect("autocommit: log clean against HEAD afterwards",
           _g(repo, "diff", "--quiet", "HEAD", "--", log).returncode == 0)
    os.remove(ep)
    _sh.rmtree(repo, ignore_errors=True)

    # 2. --no-commit and the env switch both leave it uncommitted
    for label, argv_extra, env in (("--no-commit", ["--no-commit"], None),
                                   ("env off", [], "1")):
        repo, log = _make_repo()
        if env:
            os.environ[ael.AUTOCOMMIT_OFF_ENV] = env
        ep = _entry_file("off " + label)
        rc2 = ael.main(["--entry-file", ep, "--log", log] + argv_extra)
        os.environ.pop(ael.AUTOCOMMIT_OFF_ENV, None)
        expect("autocommit %s: appended, not committed" % label,
               rc2 == 0 and _count(repo) == 1
               and _g(repo, "diff", "--quiet", "HEAD", "--", log).returncode == 1)
        os.remove(ep)
        _sh.rmtree(repo, ignore_errors=True)

    # 3. not a landing branch / detached HEAD: skipped, append still exits 0
    repo, log = _make_repo(branch="feat/something")
    ep = _entry_file("feature branch")
    expect("autocommit: feature branch skipped",
           ael.main(["--entry-file", ep, "--log", log]) == 0 and _count(repo) == 1)
    os.remove(ep)
    _g(repo, "checkout", "-q", "--detach")
    _g(repo, "checkout", "-q", "--", log)
    ep = _entry_file("detached")
    expect("autocommit: detached HEAD skipped",
           ael.main(["--entry-file", ep, "--log", log]) == 0 and _count(repo) == 1)
    os.remove(ep)
    _sh.rmtree(repo, ignore_errors=True)

    # 4. a held index.lock makes the commit fail: append still exits 0, nothing lost,
    #    and the NEXT append's commit lands both entries
    repo, log = _make_repo()
    lock = os.path.join(repo, ".git", "index.lock")
    open(lock, "w").close()
    ep = _entry_file("locked one")
    rc4 = ael.main(["--entry-file", ep, "--log", log])
    expect("autocommit: index.lock held -> append exits 0, no commit",
           rc4 == 0 and _count(repo) == 1, (rc4, _count(repo)))
    os.remove(lock)
    os.remove(ep)
    ep = _entry_file("after the lock")
    ael.main(["--entry-file", ep, "--log", log])
    committed = _g(repo, "show", "HEAD:memory/event_log.md").stdout
    expect("autocommit: next append lands both entries",
           _count(repo) == 2 and "locked one" in committed and "after the lock" in committed)
    os.remove(ep)
    _sh.rmtree(repo, ignore_errors=True)

    # 5. mid-merge: skipped
    repo, log = _make_repo()
    head = _g(repo, "rev-parse", "HEAD").stdout.strip()
    with open(os.path.join(repo, ".git", "MERGE_HEAD"), "w") as f:
        f.write(head + "\n")
    ep = _entry_file("mid merge")
    expect("autocommit: merge in progress skipped",
           ael.main(["--entry-file", ep, "--log", log]) == 0 and _count(repo) == 1)
    os.remove(ep)
    _sh.rmtree(repo, ignore_errors=True)

    # 6. temp log outside any repo: autocommit_log is a silent no-op
    path = _make_temp_log(log_seed)
    expect("autocommit: log outside a repo -> no commit, no raise",
           ael.autocommit_log(path, "## 2026-11-14 — x") is False)
    _cleanup(path)
finally:
    for k, v in _saved_env.items():
        if v is not None:
            os.environ[k] = v


passed = sum(1 for ok, _ in results if ok)
print("\nappend-event-log tests: %d/%d passed" % (passed, len(results)))
sys.exit(0 if passed == len(results) else 1)
