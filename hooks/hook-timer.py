#!/usr/bin/env python3
# The first statement below is the clock start; keep it ahead of every other import.
import time
_T0 = time.perf_counter()
"""Per-PROCESS hook timing shim (R41 hook item, Phase 1, 2026-12-18).

settings.json renders every python hook as

    python ".../hooks/hook-timer.py" ".../hooks/<script>.py" [args]

and this file runs <script> IN-PROCESS (compile + exec in a fresh __main__ module, what
CPython does for a script) -- no second interpreter, so the shim adds no spawn. It does NOT
import runpy, json or re: measured 2026-12-18, runpy drags in pkgutil, re, typing and enum
(~19 ms) and json adds ~10 ms, which was most of the shim's overhead in the first bench. It records one line per run in
hooks/state/hook-timing.jsonl:

    {"ts", "hook", "args", "event", "tool_name", "ms", "exit", "boot_ms"?}

ms is the span from the top of this file to the target's exit (compile, the target's
imports and its work). boot_ms (interpreter spawn -> top of this file) needs the
process creation time (ctypes GetProcessTimes, ~20 ms to import), so it is taken on ONE
RUN IN N only (ORA_HOOK_TIMING_BOOT_EVERY, default 10; 0 = never) and AFTER the target
finished. hooks/hook-timing-summary.py reports boot p50 from the samples.

THE SHIM MUST BE INVISIBLE. For every target it gives the same stdout, stderr and exit
code as `python target.py`:
  * stdin is read once as bytes and replayed through a TextIOWrapper with the ORIGINAL
    stdin's encoding/errors (so sys.stdin.read(), json.load(sys.stdin), iteration and
    sys.stdin.buffer.read() all behave as in a direct run, including the cp1252 decode
    and CRLF translation a Windows pipe gets);
  * sys.argv = [target, *args]; sys.path[0] = the target's directory; __file__ and
    __name__ as for a script;
  * SystemExit is RE-RAISED, never translated, so exit code and CPython's own
    "sys.exit('msg')" printing are untouched; any other exception is re-raised after
    its exit=1 record, so the traceback is CPython's own (the shim's frames come first);
  * a MISSING target exits 2 with CPython's "can't open file" message -- exactly what a
    direct `python missing.py` does (a BLOCK). A bare open() error would exit 1, which the
    harness reads as a non-blocking error (fail-OPEN); that difference is not allowed.
    (A target with a SyntaxError exits 1 either way; only the traceback framing differs.)
LOGGING IS FAIL-OPEN AND DECISION-NEUTRAL: it runs in a finally, inside
`except BaseException: pass`, and can never swallow or alter the target's exit.

CONFIDENTIALITY CONTRACT (same as hooks/lib/guard_telemetry.py): no free text. The only
payload-derived values are tool_name and hook_event_name, and each passes an allowlist
shape check (IDENT_RE) first -- anything else is written as "<invalid>". hook and args
come from argv (settings.json), not the payload. The two ids are read from the first
16 KB of the payload by a bytes scan (the harness emits hook_event_name and tool_name
before tool_input), never by parsing it.

Rotation: a log at or above 5 MB is rotated to <log>.1 under an O_EXCL lock with the
size re-checked inside it (one generation kept; a failed os.replace is swallowed).
KILL SWITCH: ORA_HOOK_TIMING=0 (target still runs, nothing is written).
TEST SEAMS -- TEST ONLY, and hardened because an env var set by `setx` reaches production:
ORA_HOOK_TIMING_PATH is honoured only when its basename matches
^hook-timing[A-Za-z0-9_.-]*\\.jsonl$ (else the default path); ORA_HOOK_TIMING_MAX_BYTES
below 65536 is ignored (default cap); rotation refuses any path whose basename does not
match, so neither seam can be used to rename or overwrite another file.

FIDELITY LIMITS (documented, enforced by a test): the replay is a Python-level object, so
reads that bypass sys.stdin see EOF under the shim -- os.read(0, ...), sys.stdin.fileno()
and fileno() on sys.__stdin__ (which IS rebound to the replay, but is not a descriptor).
tests/test-hook-timer.py greps every hook script wired in settings.json for `fileno`,
`os.read(0` and `__stdin__` and fails if any appears. The target module gets
__builtins__ = the builtins module and __spec__, __loader__, __package__ = None, as a
script run by `python target.py` has.

INTERNAL ERRORS FAIL TO THE REAL HOOK, NEVER OPEN: if the shim's own pre-exec setup
(stdin replay, argv/path setup, compile machinery) raises anything other than the target's
SyntaxError, main() runs `python target args` as a plain subprocess with the original stdin
bytes, passes the child's stdout/stderr through unchanged and exits with the child's code.

NOT TIMED: agent-model-tier-warn.py ends in os._exit(0), which skips the shim's logging
(the shim does not monkeypatch os._exit and that hook is deliberately unchanged), so it never
appears in hook-timing.jsonl. hooks/hook-timing-summary.py prints a note naming every wired
hook with zero records so such gaps are visible.

LOG HYGIENE: the log is never written when the path is a symlink / reparse point or, on the
opened fd (fstat, before any write), not a regular file or has more than one hard link.

ROLLBACK ORDER: (1) UNWIRE first -- delete the [timing] block from
hooks/wiring/settings-wiring.toml, re-render, land settings.json; (2) keep this file in
place for at least a day afterwards, because open sessions cache the wrapped commands and a
MISSING shim exits 2, which blocks every prompt (UserPromptSubmit) and every gated tool.
Only then delete hook-timer.py.

Stdlib only. ASCII-only. Windows (`python`).
"""
import io
import os
import sys

_HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_PATH = os.path.join(_HOOKS_DIR, "state", "hook-timing.jsonl")
_MAX_BYTES = 5 * 1024 * 1024
_LOCK_STALE_S = 30.0
_HEAD = 16 * 1024
_INVALID = "<invalid>"
_ARGS_OK = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.:= -"
_IDENT_OK = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.:-")


def _ident(value):
    """Allowlist shape check (== guard_telemetry.IDENT_RE): else "<invalid>" / ""."""
    if isinstance(value, str) and 1 <= len(value) <= 160 and _IDENT_OK.issuperset(value):
        return value
    return _INVALID if value not in (None, "") else ""


_STOP_KEYS = (b"tool_input", b"tool_response", b"prompt")
_WS = b" \t\r\n"


def _str_end(head, i):
    """Index of the closing quote of the JSON string opening at head[i], or -1 if the head
    ends first. Escapes are skipped (a backslash always consumes the next byte)."""
    j = i + 1
    while True:
        q = head.find(b'"', j)
        if q < 0:
            return -1
        bs = head.find(b"\\", j, q)
        if bs < 0:
            return q
        j = bs + 2


def _skip_value(head, i):
    """Index just past the JSON value starting at head[i]; -1 if it is cut off. Tracks
    strings and escapes, so braces and quotes inside strings never move the depth."""
    n = len(head)
    c = head[i]
    if c == 0x22:
        e = _str_end(head, i)
        return -1 if e < 0 else e + 1
    if c in b"{[":
        depth = 0
        while i < n:
            c = head[i]
            if c == 0x22:
                e = _str_end(head, i)
                if e < 0:
                    return -1
                i = e + 1
                continue
            if c in b"{[":
                depth += 1
            elif c in b"}]":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        return -1
    while i < n and head[i] not in b",}] \t\r\n":
        i += 1
    return i


def _id_value(raw):
    if b"\\" in raw or len(raw) > 200:
        return _INVALID
    return _ident(raw.decode("ascii", "replace"))


def _payload_ids(raw):
    """(event, tool_name), both allowlisted, read ONLY from members of the top-level object
    (JSON depth 1) that precede the first tool_input / tool_response / prompt member.
    Strings and escapes are tracked, no json/re import. A depth-1 key containing a backslash
    (a possible escaped spelling of tool_input) stops the scan and yields empty ids.
    Never raises."""
    try:
        head = raw[:_HEAD]
        n = len(head)
        i = 0
        while i < n and head[i] in _WS:
            i += 1
        if i >= n or head[i] != 0x7B:
            return "", ""
        i += 1
        found = {}
        while i < n:
            c = head[i]
            if c in _WS or c == 0x2C:
                i += 1
                continue
            if c != 0x22:
                break  # closing brace or malformed
            e = _str_end(head, i)
            if e < 0:
                break
            key = head[i + 1:e]
            if b"\\" in key:
                return "", ""
            i = e + 1
            while i < n and head[i] in _WS:
                i += 1
            if i >= n or head[i] != 0x3A:
                break
            i += 1
            while i < n and head[i] in _WS:
                i += 1
            if i >= n or key in _STOP_KEYS:
                break
            if key == b"hook_event_name" or key == b"tool_name":
                if key not in found:
                    if head[i] == 0x22:
                        e = _str_end(head, i)
                        if e < 0:
                            break
                        found[key] = _id_value(head[i + 1:e])
                    else:
                        found[key] = ""
            i = _skip_value(head, i)
            if i < 0:
                break
        return found.get(b"hook_event_name", ""), found.get(b"tool_name", "")
    except BaseException:  # noqa: BLE001  logging only
        return "", ""


def _args_text(args):
    text = " ".join(args)
    if len(text) <= 120 and _IDENT_OK.union(" =").issuperset(text):
        return text
    return _INVALID if text else ""


def _boot_ms(elapsed_s):
    """ms from process creation to the top of this file; None when unavailable.
    Windows only (GetProcessTimes). Called after the target finished."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    pft = ctypes.POINTER(wintypes.FILETIME)
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE, pft, pft, pft, pft]
    k32.GetProcessTimes.restype = wintypes.BOOL
    created, a, b, c = (wintypes.FILETIME() for _ in range(4))
    ok = k32.GetProcessTimes(k32.GetCurrentProcess(), ctypes.byref(created), ctypes.byref(a),
                             ctypes.byref(b), ctypes.byref(c))
    if not ok:
        return None
    ft = (created.dwHighDateTime << 32) | created.dwLowDateTime
    created_unix = ft / 1e7 - 11644473600.0
    boot = (time.time() - created_unix - elapsed_s) * 1000.0
    return round(boot, 1) if 0 <= boot < 600000 else None


_NAME_OK = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-")
_MIN_CAP = 65536


def _log_name_ok(path):
    """basename matches ^hook-timing[A-Za-z0-9_.-]*\\.jsonl$ (no `re` on the hot path)."""
    name = os.path.basename(path or "")
    pre, suf = "hook-timing", ".jsonl"
    return (len(name) >= len(pre) + len(suf) and name.startswith(pre) and name.endswith(suf)
            and _NAME_OK.issuperset(name[len(pre):-len(suf)]))


def _resolve_path(environ=None):
    env = os.environ if environ is None else environ
    want = env.get("ORA_HOOK_TIMING_PATH") or ""
    return want if want and _log_name_ok(want) else _DEFAULT_PATH


def _resolve_cap(environ=None):
    env = os.environ if environ is None else environ
    try:
        cap = int(env.get("ORA_HOOK_TIMING_MAX_BYTES", ""))
    except ValueError:
        return _MAX_BYTES
    return cap if cap >= _MIN_CAP else _MAX_BYTES


def _env_int(name, default):
    try:
        return int(os.environ.get(name, ""))
    except ValueError:
        return default


_REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT (symlinks, junctions)


def _unsafe_log_stat(st):
    """True when a stat result is not a plain single-link regular file: a directory, a
    hard link (st_nlink > 1: appending would write through to another file) or a reparse
    point / symlink."""
    import stat as _stat
    if not _stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
        return True
    return bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def _path_unsafe(path):
    """lstat-based pre-check (symlink / reparse point / non-regular / multi-link)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False  # does not exist yet: creating it is fine
    import stat as _stat
    return _stat.S_ISLNK(st.st_mode) or _unsafe_log_stat(st)


def _rotate_if_needed(path, cap):
    if not _log_name_ok(path):  # never rename/overwrite anything that is not a timing log
        return
    if _path_unsafe(path):
        return
    try:
        if os.stat(path).st_size < cap:
            return
    except OSError:
        return
    lock = path + ".rotate.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            if time.time() - os.path.getmtime(lock) > _LOCK_STALE_S:
                os.remove(lock)
        except OSError:
            pass
        return
    except OSError:
        return
    try:
        os.close(fd)
        try:
            if os.stat(path).st_size >= cap:  # re-check under the lock
                os.replace(path, path + ".1")
        except OSError:
            pass
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def _log(target, args, raw, exit_code, t_end, every):
    if os.environ.get("ORA_HOOK_TIMING", "1").strip() == "0":
        return
    event, tool = _payload_ids(raw)
    boot = None

    if every > 0 and (time.time_ns() // 1000) % every == 0:
        try:
            boot = _boot_ms(time.perf_counter() - _T0)
        except BaseException:  # noqa: BLE001  a failed sample must not lose the record
            boot = None
    # Every string below passed the allowlist (ascii, no quote/backslash/control), so the
    # line is assembled by hand: no json import on the hot path.
    line = ('{"ts":%.3f,"hook":"%s","args":"%s","event":"%s","tool_name":"%s","ms":%.1f,'
            '"exit":%d%s}\n' % (
                time.time(), _ident(os.path.basename(target)), _args_text(args), event, tool,
                (t_end - _T0) * 1000.0, int(exit_code),
                ',"boot_ms":%.1f' % boot if boot is not None else "")).encode("ascii")
    path = _resolve_path()
    cap = _resolve_cap()
    if _path_unsafe(path):
        return
    _rotate_if_needed(path, cap)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, flags)
    try:
        if _unsafe_log_stat(os.fstat(fd)):  # checked on the OPEN fd, before any write
            return
        os.write(fd, line)
    finally:
        os.close(fd)


def _read_stdin_bytes():
    """All of stdin as bytes, plus its (encoding, errors); b"" for a TTY or an unreadable
    stdin (behave as the target would alone). Never raises."""
    stdin = sys.stdin
    try:
        if stdin is None or stdin.isatty():
            return b"", None, None
        return stdin.buffer.read(), stdin.encoding, stdin.errors
    except BaseException:  # noqa: BLE001
        return b"", None, None


def _install_stdin(raw, encoding, errors):
    """Replace sys.stdin (and sys.__stdin__) with a replay of the original bytes."""
    if encoding is None:
        return
    wrapper = io.TextIOWrapper(io.BytesIO(raw), encoding=encoding, errors=errors,
                               newline=None)
    sys.stdin = wrapper
    sys.__stdin__ = wrapper


def _prepare(target, args, raw, encoding, errors, install_stdin=None, compile_target=None):
    """Everything the shim does BEFORE the target starts. Returns the code object (or None
    for a directory target). Any exception other than the target's own SyntaxError is an
    internal error and makes main() fall back to a plain subprocess."""
    (install_stdin or _install_stdin)(raw, encoding, errors)
    sys.argv = [target] + args
    tdir = os.path.dirname(os.path.abspath(target))
    if tdir != _HOOKS_DIR and sys.path:
        sys.path[0] = tdir
    if os.path.isdir(target):
        return None
    return (compile_target or _compile_target)(target)


def _compile_target(target):
    with open(target, "rb") as fh:
        source = fh.read()
    try:
        return compile(source, target, "exec")
    except SyntaxError as exc:
        raise _TargetSyntaxError(exc)


class _TargetSyntaxError(Exception):
    """Wraps the TARGET's SyntaxError so it is not mistaken for a shim internal error."""

    def __init__(self, exc):
        Exception.__init__(self)
        self.exc = exc


def _exec_code(target, code):
    """Run the compiled target as __main__ the way `python target` does."""
    if code is None:  # `python dir/` runs dir/__main__.py -- keep that, rarely used
        import runpy
        runpy.run_path(target, run_name="__main__")
        return
    import builtins
    mod = type(sys)("__main__")
    mod.__file__ = target
    mod.__cached__ = None
    mod.__builtins__ = builtins
    mod.__spec__ = mod.__loader__ = mod.__package__ = None
    sys.modules["__main__"] = mod
    exec(code, mod.__dict__)


def _fallback(target, args, raw):
    """Internal shim error: run the real hook as a plain child with the original stdin and
    relay its bytes and exit code unchanged. Never fail open."""
    import subprocess
    p = subprocess.run([sys.executable, target] + list(args), input=raw,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if not isinstance(p.stdout, bytes) or not isinstance(p.stderr, bytes) \
            or not isinstance(p.returncode, int):
        raise RuntimeError("fallback child returned no output pipes")
    for stream, data in ((sys.stdout, p.stdout), (sys.stderr, p.stderr)):
        if data:
            try:
                stream.buffer.write(data)
            except AttributeError:
                stream.write(data.decode("utf-8", "replace"))
            stream.flush()
    return p.returncode


def _code_of(exc):
    code = exc.code
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    return 1


def main(argv, install_stdin=None, compile_target=None):
    """install_stdin / compile_target are injection points for unit tests only."""
    if len(argv) < 2:
        sys.stderr.write("usage: hook-timer.py <hook-script.py> [args...]\n")
        return 2
    target, args = argv[1], argv[2:]
    if not os.path.isdir(target):
        try:
            with open(target, "rb"):
                pass
        except OSError as exc:
            # CPython's own wording for `python missing.py`; exit 2 (a BLOCK), not runpy's raise.
            sys.stderr.write("%s: can't open file %r: [Errno %d] %s\n" % (
                sys.executable, os.path.abspath(target), exc.errno or 2,
                exc.strerror or "No such file or directory"))
            try:
                _log(target, args, b"", 2, time.perf_counter(), 0)
            except BaseException:  # noqa: BLE001
                pass
            return 2
    every = _env_int("ORA_HOOK_TIMING_BOOT_EVERY", 10)
    raw, enc, errs = _read_stdin_bytes()
    syntax_error = None
    try:
        code = _prepare(target, args, raw, enc, errs, install_stdin, compile_target)
    except _TargetSyntaxError as wrapped:
        syntax_error = wrapped.exc
    except Exception:  # noqa: BLE001  shim-internal failure: never fail open
        try:
            rc = _fallback(target, args, raw)
        except BaseException:  # noqa: BLE001  the fallback itself failed: block, never exit 1
            try:
                sys.stderr.write("hook-timer: internal error and the fallback launch failed "
                                 "(refusing, exit 2)\n")
            except BaseException:  # noqa: BLE001
                pass
            return 2
        try:
            _log(target, args, raw, rc, time.perf_counter(), 0)
        except BaseException:  # noqa: BLE001
            pass
        return rc
    if syntax_error is not None:  # the target's own error: CPython exits 1 with its traceback
        try:
            _log(target, args, raw, 1, time.perf_counter(), every)
        except BaseException:  # noqa: BLE001
            pass
        raise syntax_error
    exit_code = 0
    try:
        _exec_code(target, code)
    except SystemExit as exc:
        exit_code = _code_of(exc)
        raise
    except BaseException:
        exit_code = 1
        raise
    finally:
        try:
            _log(target, args, raw, exit_code, time.perf_counter(), every)
        except BaseException:  # noqa: BLE001  logging is fail-open; never mask the target
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
