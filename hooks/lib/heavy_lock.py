#!/usr/bin/env python3
"""heavy_lock -- one heavy test run at a time on this PC, across every Claude session and repo.

WHY (2026-12-19): about 16 sessions ran full suites and pre-push gates at once. All 16 cores sat
at 100%, single tests ran many times slower and timed out, and the desktop app's MCP servers missed
their 60 s start limit. Queueing by messages between sessions did not hold: a session that pushed
never knew there was a queue.

CONTRACT: this lock only ever DELAYS a run. It never skips, fails or shortens one. If the wait
limit passes, or the lock itself breaks, the caller is told and runs anyway.

  * After OVERFLOW_AFTER (or half the limit, if sooner) a waiter may also take the one overflow
    slot, so a long queue drains two at a time. The default limit is sized so that 16 full runs
    of 11 min, queued together, all get a slot before it; a longer queue does start together
    at the limit.
  * The lock is an OS byte-range lock on an open file, so the OS frees it when the holder exits,
    crashes or is killed. There is no stale-lock rule, and nothing to clean up by hand.
  * The file lives under the real ~/.claude, never relative to this script: worktree copies of
    this module must all meet at the same lock.
  * From acquire to release ORA_HEAVY_LOCK_HELD=1 is in the environment, so a run started BY
    this one (gate -> test -> suite) does not queue again, even if this one hit the limit.
  * CI is never queued (CI / GITHUB_ACTIONS set).
  * No ordering promise: whichever waiter polls first after a release goes next.

KNOWN LIMIT: if only the `run` wrapper is killed and its command survives, the lock is freed while
that command is still working. The result is two runs at once, i.e. the behaviour without a lock.

Use from Python:   lock = acquire("label", max_wait=600); try: ... finally: lock.release()
From a shell:      python heavy_lock.py run --label L [--max-wait S] -- command args...
From a process that can hold a pipe (vitest): `hold` prints "READY <state>" and keeps the lock
until its stdin closes, which also happens when the parent dies.
Who has it:        python heavy_lock.py status

Environment: ORA_HEAVY_LOCK=off disables it; ORA_HEAVY_LOCK_WAIT=<seconds> overrides the limit;
ORA_HEAVY_LOCK_DIR moves it (tests only)."""
import argparse
import errno
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time

DEFAULT_WAIT = 5400.0
OVERFLOW_AFTER = 900.0
POLL = 2.0
REMIND_EVERY = 60.0
HELD_VAR = "ORA_HEAVY_LOCK_HELD"
_BUSY = {errno.EACCES, errno.EAGAIN, getattr(errno, "EDEADLK", -1), getattr(errno, "EDEADLOCK", -1)}


def lock_dir():
    return os.environ.get("ORA_HEAVY_LOCK_DIR") or os.path.join(
        os.path.expanduser("~"), ".claude", "hooks", "state", "heavy-lock")


def wait_limit(default):
    """ORA_HEAVY_LOCK_WAIT when it is a finite number >= 0, else `default`."""
    try:
        v = float(os.environ.get("ORA_HEAVY_LOCK_WAIT", ""))
    except ValueError:
        return default
    return v if math.isfinite(v) and v >= 0 else default


def overflow_after(limit):
    return min(limit / 2, OVERFLOW_AFTER)


def _try_lock(fd):
    """True when locked, False when another process has it. Any other error propagates."""
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno in _BUSY:
            return False
        raise


def _info_path():
    return os.path.join(lock_dir(), "holder.json")


def _describe_holder():
    """Display only, best effort: it can lag the real holder by a moment."""
    try:
        with open(_info_path(), encoding="utf-8") as f:
            d = json.load(f)
        return "%s (pid %s, since %s, in %s)" % (d["label"], d["pid"], d["since"], d["cwd"])
    except Exception:
        return "another run"


def _write_info(label):
    try:
        with open(_info_path(), "w", encoding="utf-8") as f:
            json.dump({"label": label, "pid": os.getpid(), "cwd": os.getcwd(),
                       "since": time.strftime("%H:%M:%S"),
                       "session": os.environ.get("CLAUDE_CODE_SESSION_ID")}, f)
    except Exception:
        pass


class Lock:
    """state: held | overflow | nested | off | timeout | error. release() is safe in every state."""

    def __init__(self, state, fd=None):
        self.state = state
        self._fd = fd
        self._marked = state not in ("nested", "off")
        if self._marked:
            os.environ[HELD_VAR] = "1"

    @property
    def holding(self):
        return self._fd is not None

    def release(self):
        if self._marked:
            self._marked = False
            os.environ.pop(HELD_VAR, None)
        fd, self._fd = self._fd, None
        if fd is None:
            return
        if self.state == "held":
            try:
                os.unlink(_info_path())
            except OSError:
                pass
        try:
            os.close(fd)  # closing the only handle drops the OS lock
        except OSError:
            pass


def _say(msg):
    try:
        sys.stderr.write("heavy-lock: %s\n" % msg)
        sys.stderr.flush()
    except Exception:
        pass


def acquire(label, max_wait=DEFAULT_WAIT, poll=POLL, say=_say):
    """Wait up to max_wait seconds for the machine-wide lock. Never raises."""
    if os.environ.get(HELD_VAR) == "1":
        return Lock("nested")
    if (os.environ.get("ORA_HEAVY_LOCK", "").lower() == "off"
            or os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS")):
        return Lock("off")
    fds = []
    try:
        limit = wait_limit(max_wait)
        os.makedirs(lock_dir(), exist_ok=True)
        for name in ("heavy.lock", "overflow.lock"):
            fds.append(os.open(os.path.join(lock_dir(), name), os.O_RDWR | os.O_CREAT))
        start = time.monotonic()
        next_note = 0.0
        while True:
            waited = time.monotonic() - start
            state = None
            if _try_lock(fds[0]):
                state, keep = "held", fds.pop(0)
            elif waited >= overflow_after(limit) and _try_lock(fds[1]):
                state, keep = "overflow", fds.pop(1)
            if state:
                for fd in fds:
                    os.close(fd)
                fds = [keep]
                if next_note:
                    say("got %s after %d s." % (
                        "the lock" if state == "held" else "the overflow slot", waited))
                if state == "held":
                    _write_info(label)
                return Lock(state, keep)
            if waited >= limit:
                say("waited %d s for %s; running anyway." % (waited, _describe_holder()))
                for fd in fds:
                    os.close(fd)
                return Lock("timeout")
            if waited >= next_note:
                say("waiting for %s. Runs anyway after %d s; %d s so far. If your shell stops "
                    "commands sooner than that, rerun this in the background."
                    % (_describe_holder(), limit, waited))
                next_note = waited + REMIND_EVERY
            time.sleep(min(poll, max(0.01, limit - waited)))
    except Exception as e:
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass
        say("lock unavailable (%s: %s); running without it." % (type(e).__name__, e))
        return Lock("error")


def _cmd_run(a):
    cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not cmd:
        _say("run: no command given")
        return 2
    # Resolve through PATH ourselves: CreateProcess looks in System32 first, where `bash` is WSL.
    exe = shutil.which(cmd[0])
    if not exe:
        _say("run: command not found: %s" % cmd[0])
        return 127
    lock = acquire(a.label, a.max_wait)
    try:
        p = subprocess.Popen([exe] + cmd[1:])
        while True:
            try:
                return p.wait()
            except KeyboardInterrupt:
                continue  # the child got Ctrl-C too; keep the lock until it has really ended
    finally:
        lock.release()


def _cmd_hold(a):
    def parent_gone():
        try:
            while sys.stdin.buffer.raw.read(4096):
                pass
        except Exception:
            pass
        os._exit(0)  # ends a wait too; the OS frees the lock

    threading.Thread(target=parent_gone, daemon=True).start()
    lock = acquire(a.label, a.max_wait)
    print("READY %s" % lock.state, flush=True)
    if lock.holding:
        threading.Event().wait()
    return 0


def _cmd_status(_a):
    try:
        fd = os.open(os.path.join(lock_dir(), "heavy.lock"), os.O_RDWR)
    except FileNotFoundError:
        print("free")
        return 0
    try:
        print("free" if _try_lock(fd) else "held by " + _describe_holder())
    finally:
        os.close(fd)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="One heavy test run at a time on this PC.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("run", _cmd_run), ("hold", _cmd_hold)):
        p = sub.add_parser(name)
        p.add_argument("--label", required=True)
        p.add_argument("--max-wait", type=float, default=DEFAULT_WAIT)
        p.set_defaults(fn=fn)
        if name == "run":
            p.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("status").set_defaults(fn=_cmd_status)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
