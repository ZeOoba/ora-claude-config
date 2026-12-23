"""Tests for hooks/hook-timer.py, the per-PROCESS timing shim (R41 hook item, Phase 1).

The shim is rendered in front of every kind="py" hook command and runs the real hook
IN-PROCESS (runpy). It must be INVISIBLE to the harness: for every target below the
shim run must give byte-identical stdout, stderr and exit code to a direct
`python target.py` run (uncaught-exception tracebacks: identical from the target's own
frame down -- the shim's frames precede it). It must also never let a logging failure
change a result, write nothing under ORA_HOOK_TIMING=0, rotate at the cap, carry no
payload text, and add boot_ms only on sampled runs.

Plain runner (house convention): python hooks/tests/test-hook-timer.py ; exit 0 = pass.
Stdlib only. ASCII-only. Windows (`python`).
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HOOKS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIM = os.path.join(HOOKS_DIR, "hook-timer.py")

_failures = []

_spec = importlib.util.spec_from_file_location("hook_timer_under_test", SHIM)
ht = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ht)


def check(name, cond, detail=""):
    if cond:
        print("PASS " + name)
    else:
        print("FAIL " + name + ("  " + (detail if isinstance(detail, str)
                                        else repr(detail)) if detail else ""))
        _failures.append(name)


TMP = tempfile.mkdtemp(prefix="hook-timer-test-")
LOG = os.path.join(TMP, "log", "hook-timing.jsonl")


def base_env(**extra):
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("ORA_HOOK_TIMING"):
            del env[k]
    env["ORA_HOOK_TIMING_PATH"] = LOG
    env["ORA_HOOK_TIMING_BOOT_EVERY"] = "0"
    env.update(extra)
    return env


def run(cmd, stdin=b"", env=None):
    p = subprocess.run(cmd, input=stdin, capture_output=True, env=env or base_env())
    return p.returncode, p.stdout, p.stderr


def write_target(name, body):
    path = os.path.join(TMP, name)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(body)
    return path


def tail_from(stderr, marker):
    """The traceback text from the line naming the target's own frame downward."""
    text = stderr.decode("utf-8", "replace").replace("\r\n", "\n")
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if marker in ln and ln.lstrip().startswith("File "):
            return "\n".join(lines[i:])
    return "<marker %r not found in %r>" % (marker, text)


def same_as_direct(label, target, stdin=b"", args=(), env=None, tb_marker=None):
    d = run([sys.executable, target] + list(args), stdin, env)
    s = run([sys.executable, SHIM, target] + list(args), stdin, env)
    check(label + ": exit code identical (%s)" % (d[0],), d[0] == s[0], repr((d[0], s[0])))
    check(label + ": stdout byte-identical", d[1] == s[1], repr((d[1][:200], s[1][:200])))
    if tb_marker and d[0] != 0:
        dt, st = tail_from(d[2], tb_marker), tail_from(s[2], tb_marker)
        check(label + ": traceback identical from the target frame down", dt == st,
              repr((dt, st)))
        check(label + ": traceback last line identical",
              d[2].strip().splitlines()[-1] == s[2].strip().splitlines()[-1])
    else:
        check(label + ": stderr byte-identical", d[2] == s[2], repr((d[2][:300], s[2][:300])))
    return d, s


def records(path=LOG):
    out = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for ln in fh:
                if ln.strip():
                    out.append(json.loads(ln))
    except OSError:
        pass
    return out


def reset_log():
    shutil.rmtree(os.path.dirname(LOG), ignore_errors=True)


try:
    PAYLOAD = ('{"hook_event_name":"PreToolUse","tool_name":"Edit","session_id":"abc-123",'
               '"tool_input":{"file_path":"caf\u00e9 \u2014 x"}}\r\nline2\r\n').encode("utf-8")

    JPAYLOAD = ('{"hook_event_name":"PreToolUse","tool_name":"Edit","session_id":"abc-123",\r\n'
                '"tool_input":{"file_path":"caf\u00e9 \u2014 x"}}\r\n').encode("utf-8")

    t_json = write_target("t_json.py",
                          "import json, sys\nd = json.load(sys.stdin)\n"
                          "print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'allow',"
                          " 'echo': d.get('tool_name')}}))\n")
    t_exit2 = write_target("t_exit2.py",
                           "import sys\nsys.stdin.read()\n"
                           "sys.stderr.write('BLOCKED: nope\\n')\nsys.exit(2)\n")
    t_exitmsg = write_target("t_exitmsg.py", "import sys\nsys.exit('boom message')\n")
    t_exit3 = write_target("t_exit3.py", "import sys\nsys.exit(3)\n")
    t_exc = write_target("t_exc.py",
                         "def inner():\n    raise ValueError('oops payload')\n\n"
                         "def outer():\n    inner()\n\nouter()\n")
    t_read = write_target("t_read.py",
                          "import sys\nsys.stdout.write(repr(sys.stdin.read()) + '\\n')\n"
                          "sys.stdout.write(repr(sys.stdin.read()) + '\\n')\n"
                          "sys.stdout.write(repr(sys.stdin.isatty()) + '\\n')\n")
    t_buf = write_target("t_buf.py",
                         "import sys\nsys.stdout.write(repr(sys.stdin.buffer.read()) + '\\n')\n")
    t_loadjson = write_target("t_loadjson.py",
                              "import json, sys\nsys.stdout.write(repr(json.load(sys.stdin)) + '\\n')\n")
    t_lines = write_target("t_lines.py",
                           "import sys\nfor ln in sys.stdin:\n    sys.stdout.write(repr(ln) + '\\n')\n")
    t_meta = write_target("t_meta.py",
                          "import os, sys\nprint(os.path.normcase(__file__))\nprint(__name__)\n"
                          "print([os.path.normcase(a) if i == 0 else a for i, a in enumerate(sys.argv)])\n"
                          "print(os.path.normcase(os.path.abspath(sys.path[0])))\n")

    # ---- A. transparency: shim == direct run ----------------------------------------------
    d, s = same_as_direct("A1 exit 0 + JSON stdout", t_json, JPAYLOAD)
    check("A1b stdout really is the JSON", b"permissionDecision" in d[1] and d[0] == 0)
    d, s = same_as_direct("A2 exit 2 + stderr message (BLOCK)", t_exit2, PAYLOAD)
    check("A2b the block really is exit 2 with the message", d[0] == 2 and b"BLOCKED: nope" in d[2])
    d, s = same_as_direct("A3 sys.exit('msg') -> exit 1 + message", t_exitmsg)
    check("A3b exit 1 and message on stderr", d[0] == 1 and b"boom message" in d[2])
    same_as_direct("A4 sys.exit(3)", t_exit3)
    d, s = same_as_direct("A5 uncaught exception", t_exc, tb_marker="t_exc.py")
    check("A5b exit 1 and the exception line present", d[0] == 1 and b"ValueError: oops payload" in d[2])
    same_as_direct("A6 sys.stdin.read() (non-ASCII UTF-8, CRLF)", t_read, PAYLOAD)
    same_as_direct("A7 json.load(sys.stdin)", t_loadjson,
                   b'{"k": "caf\xc3\xa9 \xe2\x80\x94"}\r\n')
    same_as_direct("A8 sys.stdin.buffer.read() (bytes preserved incl. CRLF)", t_buf, PAYLOAD)
    d, s = same_as_direct("A8b buffer bytes are untouched", t_buf, b"a\r\nb\xc3\xa9\r\n")
    check("A8c the CRLF survives on the buffer path", b"\\r\\n" in s[1])
    same_as_direct("A9 line iteration over sys.stdin", t_lines, PAYLOAD)
    same_as_direct("A10 empty stdin", t_read, b"")
    d, s = same_as_direct("A11 undecodable stdin bytes (error surfaces at the target's read)",
                          t_read, b"\x81\xff\xfe bad", tb_marker="t_read.py")
    check("A11b same outcome as direct python (error or surrogateescape, per host locale)",
          d[0] == s[0], repr((d[0], s[0])))
    d, s = same_as_direct("A12 __file__ / __name__ / sys.argv / sys.path[0]", t_meta,
                          args=("--chain", "bash"))
    check("A12b sys.argv carries the target then its args",
          b"'--chain', 'bash'" in s[1] and s[0] == 0, s[1])

    t_mods = write_target("t_mods.py",
                          "import sys\nprint(sorted(m for m in ('runpy', 'json', 're', 'pkgutil', 'typing', 'enum')"
                          " if m in sys.modules))\nprint(sys.modules['__main__'].__file__ == __file__)\n")
    d, s = same_as_direct("A12c the shim imports nothing extra (no runpy/json/re cost on the hot path)",
                          t_mods, JPAYLOAD)
    t_syn = write_target("t_syn.py", "def broken(:\n    pass\n")
    d = run([sys.executable, t_syn])
    s = run([sys.executable, SHIM, t_syn])
    check("A12d a target with a SyntaxError exits 1 like direct python, nothing on stdout",
          d[0] == 1 and s[0] == 1 and s[1] == b"" and b"SyntaxError" in s[2], repr((d[0], s[0])))
    check("A12e ... and the SyntaxError line is the same",
          d[2].strip().splitlines()[-1] == s[2].strip().splitlines()[-1])

    # missing target: CPython exits 2 (a BLOCK); runpy would raise -> exit 1 (fail-open)
    missing = os.path.join(TMP, "no_such_hook.py")
    d = run([sys.executable, missing])
    s = run([sys.executable, SHIM, missing])
    check("A13 MISSING target exits 2 exactly like direct python", d[0] == 2 and s[0] == 2,
          repr((d[0], s[0])))
    check("A13b missing-target stderr identical to direct python", d[2] == s[2],
          repr((d[2], s[2])))
    check("A13c missing-target stdout empty", s[1] == b"")
    s2 = run([sys.executable, SHIM])
    check("A14 no target at all -> exit 2 (never a silent pass)", s2[0] == 2, repr(s2))

    # ---- B. logging never changes results --------------------------------------------------
    reset_log()
    blocker = os.path.join(TMP, "afile")
    with open(blocker, "w") as fh:
        fh.write("x")
    bad_env = base_env(ORA_HOOK_TIMING_PATH=os.path.join(blocker, "sub", "x.jsonl"))
    for label, tgt, sin in (("exit 2", t_exit2, PAYLOAD), ("exit 0", t_json, JPAYLOAD),
                            ("exception", t_exc, b"")):
        d = run([sys.executable, tgt], sin, bad_env)
        s = run([sys.executable, SHIM, tgt], sin, bad_env)
        check("B1 unwritable log path (%s): exit code + stdout unchanged" % label,
              d[0] == s[0] and d[1] == s[1], repr((d[0], s[0])))
        if tgt != t_exc:
            check("B1b unwritable log path (%s): stderr unchanged" % label, d[2] == s[2],
                  repr((d[2], s[2])))
        else:
            check("B1b unwritable log path (exception): traceback tail unchanged",
                  tail_from(d[2], "t_exc.py") == tail_from(s[2], "t_exc.py"))
    kill_env = base_env(ORA_HOOK_TIMING="0")
    reset_log()
    d = run([sys.executable, t_exit2], PAYLOAD, kill_env)
    s = run([sys.executable, SHIM, t_exit2], PAYLOAD, kill_env)
    check("B2 ORA_HOOK_TIMING=0: target still runs, result identical",
          d == s and s[0] == 2 and b"BLOCKED: nope" in s[2], repr((d, s)))
    check("B2b ORA_HOOK_TIMING=0 writes nothing (no file, no directory)",
          not os.path.exists(LOG) and not os.path.exists(os.path.dirname(LOG)))

    # ---- C. the record --------------------------------------------------------------------
    reset_log()
    run([sys.executable, SHIM, t_json, "--chain", "bash"], JPAYLOAD)
    run([sys.executable, SHIM, t_exit2], JPAYLOAD)
    run([sys.executable, SHIM, t_exc], b"")
    recs = records()
    check("C1 one record per run", len(recs) == 3, repr(recs))
    r0, r1, r2 = (recs + [{}, {}, {}])[:3]
    check("C2 record fields: hook basename, args from argv, event + tool from payload",
          r0.get("hook") == "t_json.py" and r0.get("args") == "--chain bash"
          and r0.get("event") == "PreToolUse" and r0.get("tool_name") == "Edit", repr(r0))
    check("C3 exit codes recorded: 0 / 2 / 1",
          (r0.get("exit"), r1.get("exit"), r2.get("exit")) == (0, 2, 1), repr(recs))
    check("C4 ts and ms are numeric, ms non-negative",
          isinstance(r0.get("ts"), float) and isinstance(r0.get("ms"), (int, float))
          and r0["ms"] >= 0, repr(r0))
    allowed = {"ts", "hook", "args", "event", "tool_name", "ms", "exit", "boot_ms"}
    check("C5 no key outside the confidentiality schema", all(set(r) <= allowed for r in recs),
          repr(recs))
    check("C6 empty stdin -> empty event/tool_name (not invalid)",
          r2.get("event") == "" and r2.get("tool_name") == "", repr(r2))

    reset_log()
    SECRET = "ZZQX-CONFIDENTIAL-DEAL-4417"
    hostile = json.dumps({"hook_event_name": "Pre Tool Use " + SECRET,
                          "tool_name": "Bash rm C:/deals/" + SECRET,
                          "session_id": SECRET,
                          "tool_input": {"command": "echo " + SECRET, "file_path": "C:/" + SECRET}}
                         ).encode("utf-8")
    run([sys.executable, SHIM, t_json], hostile)
    raw_log = open(LOG, "rb").read() if os.path.exists(LOG) else b""
    rec = records()
    check("C7 hostile tool_name / event become <invalid>",
          rec and rec[0].get("tool_name") == "<invalid>" and rec[0].get("event") == "<invalid>",
          repr(rec))
    check("C8 NO payload text anywhere in the log bytes", SECRET.encode() not in raw_log
          and b"deals" not in raw_log and b"echo" not in raw_log, raw_log)
    big = json.dumps({"tool_name": "Write", "hook_event_name": "PreToolUse",
                      "tool_input": {"content": "x" * 400000 + SECRET}}).encode("utf-8")
    reset_log()
    run([sys.executable, SHIM, t_json], big)
    rec = records()
    check("C9 a >256 KB payload still yields the allowlisted ids, no content",
          rec and rec[0].get("tool_name") == "Write" and SECRET.encode() not in open(LOG, "rb").read(),
          repr(rec))
    reset_log()
    run([sys.executable, SHIM, t_json], b"\xff\xfenot json at all")
    rec = records()
    check("C10 unparseable payload -> still one record, empty ids",
          len(rec) == 1 and rec[0].get("tool_name") == "" and rec[0].get("event") == "", repr(rec))

    # ---- D. boot_ms only on sampled runs ---------------------------------------------------
    reset_log()
    run([sys.executable, SHIM, t_json], JPAYLOAD, base_env(ORA_HOOK_TIMING_BOOT_EVERY="0"))
    check("D1 sampling off (every=0): no boot_ms", "boot_ms" not in (records() or [{}])[0],
          repr(records()))
    reset_log()
    run([sys.executable, SHIM, t_json], JPAYLOAD, base_env(ORA_HOOK_TIMING_BOOT_EVERY="1"))
    rec = records()
    if sys.platform == "win32":
        check("D2 every=1 forces a sample: boot_ms is a non-negative number",
              rec and isinstance(rec[0].get("boot_ms"), (int, float)) and rec[0]["boot_ms"] >= 0
              and rec[0]["boot_ms"] < 10000, repr(rec))
    else:
        check("D2 every=1 on a non-Windows host: boot_ms absent or numeric",
              rec and ("boot_ms" not in rec[0] or isinstance(rec[0]["boot_ms"], (int, float))),
              repr(rec))
    check("D3 ms excludes the boot-sample work (ms is the shim->exit span, small)",
          rec and rec[0].get("ms", 1e9) < 5000, repr(rec))
    reset_log()
    for _ in range(12):
        run([sys.executable, SHIM, t_exit3], b"", base_env(ORA_HOOK_TIMING_BOOT_EVERY="1000000000"))
    rec = records()
    check("D4 a huge N samples (almost) never; every run still logged",
          len(rec) == 12 and sum(1 for r in rec if "boot_ms" in r) <= 1, repr(len(rec)))

    # ---- E. rotation (cap floor is 65536; fill the log past it first) ------------------------
    def fill_log(path, nbytes):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rec = b'{"ts":1.0,"hook":"x.py","args":"","event":"","tool_name":"","ms":1.0,"exit":0}\n'
        with open(path, "wb") as fh:
            fh.write(rec * (nbytes // len(rec) + 1))

    reset_log()
    fill_log(LOG, 70000)
    renv = base_env(ORA_HOOK_TIMING_MAX_BYTES="65536")
    run([sys.executable, SHIM, t_exit3], b"", renv)
    rot = LOG + ".1"
    check("E1 log rotated to .1 once it reached the cap", os.path.exists(rot))
    check("E2 live file restarted small after rotation",
          os.path.exists(LOG) and os.path.getsize(LOG) < 1000,
          os.path.getsize(LOG) if os.path.exists(LOG) else -1)
    check("E3 only one rotated generation kept", not os.path.exists(LOG + ".2"))
    check("E4 the new record landed in the fresh file", len(records(LOG)) == 1, len(records(LOG)))
    check("E5 no stale rotate lock left behind", not os.path.exists(LOG + ".rotate.lock"))
    reset_log()
    run([sys.executable, SHIM, t_exit3], b"", base_env(ORA_HOOK_TIMING_MAX_BYTES="not-a-number"))
    check("E6 a bad MAX_BYTES falls back to the default (record still written)",
          len(records()) == 1)
    reset_log()
    fill_log(LOG, 5000)
    run([sys.executable, SHIM, t_exit3], b"", base_env(ORA_HOOK_TIMING_MAX_BYTES="1000"))
    check("E7 MAX_BYTES below 65536 is ignored (no rotation of a 5 KB log at cap=1000)",
          not os.path.exists(LOG + ".1"))

    # ---- S1. the path / cap seams cannot touch another file -------------------------------
    check("S1a path seam: wrong basename -> default path",
          ht._resolve_path({"ORA_HOOK_TIMING_PATH": "C:/x/confidential-terms.json"}) == ht._DEFAULT_PATH)
    check("S1b path seam: hook-timing-*.jsonl accepted",
          ht._resolve_path({"ORA_HOOK_TIMING_PATH": "C:/x/hook-timing-test.jsonl"})
          == "C:/x/hook-timing-test.jsonl")
    for bad in ("hook-timing.jsonl.json", "hook-timing.jsonl.1", "my-hook-timing.jsonl",
                "hook-timing x.jsonl", "hook-timing.JSONL", "hook-timing:s.jsonl", ".jsonl"):
        check("S1c path seam rejects %r" % bad,
              ht._resolve_path({"ORA_HOOK_TIMING_PATH": "C:/x/" + bad}) == ht._DEFAULT_PATH)
    check("S1d cap seam: < 65536 ignored, >= 65536 honoured, junk ignored",
          ht._resolve_cap({"ORA_HOOK_TIMING_MAX_BYTES": "600"}) == ht._MAX_BYTES
          and ht._resolve_cap({"ORA_HOOK_TIMING_MAX_BYTES": "0"}) == ht._MAX_BYTES
          and ht._resolve_cap({"ORA_HOOK_TIMING_MAX_BYTES": "65536"}) == 65536
          and ht._resolve_cap({"ORA_HOOK_TIMING_MAX_BYTES": "zz"}) == ht._MAX_BYTES)
    victim = os.path.join(TMP, "victim-terms.json")
    with open(victim, "wb") as fh:
        fh.write(b"V" * 70000)
    ht._rotate_if_needed(victim, 100)
    check("S1e _rotate_if_needed refuses a non-timing basename (victim not renamed)",
          os.path.exists(victim) and not os.path.exists(victim + ".1")
          and open(victim, "rb").read() == b"V" * 70000)
    # end to end with a private copy of the shim so its default path is under TMP
    priv = os.path.join(TMP, "priv", "hook-timer.py")
    os.makedirs(os.path.dirname(priv))
    shutil.copy(SHIM, priv)
    penv = base_env(ORA_HOOK_TIMING_PATH=victim, ORA_HOOK_TIMING_MAX_BYTES="65536")
    run([sys.executable, priv, t_exit3], b"", penv)
    check("S1f e2e: victim file untouched, no victim.1 created",
          open(victim, "rb").read() == b"V" * 70000 and not os.path.exists(victim + ".1"))
    check("S1g e2e: the record went to the default path instead",
          os.path.exists(os.path.join(TMP, "priv", "state", "hook-timing.jsonl")))

    # ---- S2. only a real top-level key before tool_input/tool_response/prompt counts ----------
    SECRET2 = "ZZLEAK-8812"
    pi = ht._payload_ids
    check("S2a tool_input first, tool_name nested inside it and later: empty tool_name",
          pi(('{"session_id":"s","tool_input":{"note":"x","tool_name":"%s"},"tool_name":"Bash",'
              '"hook_event_name":"PreToolUse"}' % SECRET2).encode()) == ("", ""),
          pi(('{"tool_input":{"tool_name":"%s"},"tool_name":"Bash"}' % SECRET2).encode()))
    check("S2b normal order still works",
          pi(b'{"session_id":"s","hook_event_name":"PreToolUse","tool_name":"Edit",'
             b'"tool_input":{"tool_name":"Nope"}}') == ("PreToolUse", "Edit"))
    check("S2c escaped lookalike key in a string value is skipped, real key found after it",
          pi(b'{"a":"q\\"tool_name\\": \\"Evil\\"","tool_name":"Real","tool_input":{}}')[1] == "Real",
          pi(b'{"a":"q\\"tool_name\\": \\"Evil\\"","tool_name":"Real","tool_input":{}}'))
    check("S2d escaped lookalike with no real key -> empty",
          pi(b'{"a":"q\\"tool_name": "Evil"}')[1] == "")
    check("S2e prompt first (UserPromptSubmit shape): nested key after it ignored",
          pi(b'{"prompt":"hello \\"tool_name\\": x","tool_name":"Late"}') == ("", ""))
    check("S2f tool_response first: ignored",
          pi(b'{"tool_response":{"tool_name":"X"},"tool_name":"Late"}') == ("", ""))
    reset_log()
    leak = ('{"session_id":"s","tool_input":{"tool_name":"%s"},"tool_name":"Bash",'
            '"hook_event_name":"PreToolUse"}' % SECRET2).encode()
    run([sys.executable, SHIM, t_json], leak)
    rl = open(LOG, "rb").read() if os.path.exists(LOG) else b""
    check("S2g e2e: payload text placed before the real key never reaches the log",
          SECRET2.encode() not in rl and len(records()) == 1, rl)

    # ---- S3. internal shim errors fall back to the real hook, never fail open ---------------
    def run_main_inproc(argv, payload, **kw):
        old = (sys.stdin, sys.stdout, sys.stderr, sys.argv, sys.__stdin__)
        old_env = os.environ.get("ORA_HOOK_TIMING")
        os.environ["ORA_HOOK_TIMING"] = "0"
        out, err = io.BytesIO(), io.BytesIO()
        sys.stdin = io.TextIOWrapper(io.BytesIO(payload), encoding="utf-8")
        sys.stdout = io.TextIOWrapper(out, encoding="utf-8", newline="")
        sys.stderr = io.TextIOWrapper(err, encoding="utf-8", newline="")
        exc = None
        rc = None
        try:
            rc = ht.main(argv, **kw)
        except BaseException as e:  # noqa: BLE001
            exc = e
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            sys.stdout.detach()
            sys.stderr.detach()
            sys.stdin, sys.stdout, sys.stderr, sys.argv, sys.__stdin__ = old
            if old_env is None:
                os.environ.pop("ORA_HOOK_TIMING", None)
            else:
                os.environ["ORA_HOOK_TIMING"] = old_env
        return rc, out.getvalue(), err.getvalue(), exc

    def boom(*a, **k):
        raise RuntimeError("injected shim failure")

    t_blk = write_target("t_blk.py",
                         "import sys\nd = sys.stdin.read()\nsys.stdout.write('OUT:' + d + '|' + ' '.join(sys.argv[1:]))\n"
                         "sys.stderr.write('BLOCKED: via child')\nsys.exit(2)\n")
    rc, o, e, exc = run_main_inproc([SHIM, t_blk, "--chain", "bash"], b"PAYLOAD", install_stdin=boom)
    check("S3a stdin-install failure: falls back, child's exit code returned (2, not 1)",
          rc == 2 and exc is None, repr((rc, exc)))
    check("S3b fallback passes stdout/stderr through and replays stdin + args",
          o == b"OUT:PAYLOAD|--chain bash" and e == b"BLOCKED: via child", repr((o, e)))
    rc, o, e, exc = run_main_inproc([SHIM, t_blk], b"P2", compile_target=boom)
    check("S3c compile-machinery failure: same fallback", rc == 2 and o == b"OUT:P2|", repr((rc, o, e, exc)))
    rc, o, e, exc = run_main_inproc([SHIM, t_json], JPAYLOAD, install_stdin=boom)
    check("S3d fallback for an exit-0 hook: output relayed, exit 0",
          rc == 0 and b"permissionDecision" in o, repr((rc, o, e)))
    rc, o, e, exc = run_main_inproc([SHIM, t_syn], b"", install_stdin=None)
    check("S3e the target's own SyntaxError is NOT treated as an internal error (raised as before)",
          isinstance(exc, SyntaxError), repr((rc, exc)))

    # ---- S4. fidelity: module attributes, sys.__stdin__ ---------------------------------------
    t_fid = write_target("t_fid.py",
                         "import sys, types\nprint(isinstance(__builtins__, types.ModuleType))\n"
                         "print(__spec__, __package__)\nprint(sys.__stdin__ is sys.stdin)\n"
                         "print(repr(sys.__stdin__.read()))\n")
    s_ = run([sys.executable, SHIM, t_fid], b"hi\n")
    check("S4a __builtins__ module, __spec__/__package__ None, sys.__stdin__ is the replay",
          s_[1].decode().split() == ["True", "None", "None", "True", "'hi\\n'"], repr(s_))

    wired = set()
    with open(os.path.join(os.path.dirname(HOOKS_DIR), "settings.json"), encoding="utf-8") as fh:
        for m in re.finditer(r'hooks/([A-Za-z0-9_.-]+\.py)', fh.read()):
            wired.add(m.group(1))
    wired.discard("hook-timer.py")
    check("S4b settings.json wires hook scripts to scan", len(wired) >= 10, sorted(wired))
    hits = []
    for name in sorted(wired):
        path = os.path.join(HOOKS_DIR, name)
        if not os.path.isfile(path):
            hits.append("%s: MISSING" % name)
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            src = fh.read()
        for needle in ("fileno", "os.read(0", "__stdin__"):
            if needle in src:
                hits.append("%s: %s" % (name, needle))
    check("S4c no wired hook reads stdin around sys.stdin (fileno / os.read(0 / __stdin__)",
          not hits, hits)
    # ---- R2-6. a failing fallback exits 2 (never 1) and never runs the target twice -----------
    counter = os.path.join(TMP, "runcount.txt")
    t_cnt = write_target("t_cnt.py", "import sys\nsys.stdin.read()\n"
                         "open(%r, 'a').write('x')\nsys.exit(0)\n" % counter)
    import subprocess as _sp

    def boom_spawn(*a, **k):
        raise OSError("spawn failed")

    class NoneOut(object):
        returncode = 0
        stdout = None
        stderr = None

    _orig = _sp.run
    try:
        _sp.run = boom_spawn
        rc, o, e, exc = run_main_inproc([SHIM, t_cnt], b"P", install_stdin=boom)
        check("R6a fallback spawn error -> exit 2 (not 1), one-line stderr, nothing on stdout",
              rc == 2 and exc is None and o == b"" and e.count(b"\n") == 1 and b"hook-timer" in e,
              repr((rc, o, e, exc)))
        _sp.run = lambda *a, **k: NoneOut()
        rc, o, e, exc = run_main_inproc([SHIM, t_cnt], b"P", install_stdin=boom)
        check("R6b fallback child with None stdout/stderr -> exit 2 as well", rc == 2 and exc is None,
              repr((rc, o, e, exc)))
        calls = []
        _sp.run = lambda *a, **k: (calls.append(1), NoneOut())[1]
        run_main_inproc([SHIM, t_cnt], b"P", install_stdin=boom)
        check("R6c the fallback launches the target exactly once", len(calls) == 1, repr(calls))
    finally:
        _sp.run = _orig
    if os.path.exists(counter):
        os.remove(counter)
    rc, o, e, exc = run_main_inproc([SHIM, t_cnt], b"P", install_stdin=boom)
    check("R6d a working fallback runs the target once (marker file has one byte)",
          rc == 0 and open(counter).read() == "x", repr((rc, exc)))

    # ---- R2-7. ids only at JSON depth 1, escaped keys stop the scan ---------------------------
    pi = ht._payload_ids
    check("R7a nested object before the real keys is ignored",
          pi(b'{"meta":{"tool_name":"Nested","hook_event_name":"X"},"hook_event_name":"PreToolUse",'
             b'"tool_name":"Real"}') == ("PreToolUse", "Real"))
    check("R7b array nesting is ignored",
          pi(b'{"a":[{"tool_name":"X"}],"tool_name":"Y"}') == ("", "Y"))
    check("R7c braces and quotes inside string values do not confuse the depth tracking",
          pi(b'{"a":"}{ \\"tool_name\\": 1","tool_name":"Z"}') == ("", "Z"))
    check("R7d an escaped key (tool\\u005finput) stops the scan: empty ids",
          pi(b'{"tool\\u005finput":{"x":1},"tool_name":"Leak"}') == ("", ""))
    check("R7e any depth-1 key containing a backslash stops the scan (ids found earlier dropped)",
          pi(b'{"tool_name":"Bash","pro\\u006dpt":"x"}') == ("", ""))
    check("R7f a deeper tool_name before tool_input is never used",
          pi(b'{"session":{"tool_name":"Deep"},"tool_input":{},"tool_name":"Late"}') == ("", ""))
    check("R7g plain payload still parses", pi(b'{"session_id":"s","hook_event_name":"PreToolUse",'
                                              b'"tool_name":"Edit","tool_input":{"a":1}}') == ("PreToolUse", "Edit"))
    check("R7h truncated / malformed input never raises", pi(b'{"tool_name":"Ed') in (("", ""), ("", "<invalid>"))
          and pi(b'') == ("", "") and pi(b'[1,2]') == ("", ""))

    # ---- R2-8. hard links / symlinks / non-regular logs are never appended to -------------------
    victim = os.path.join(TMP, "victim-data.txt")
    with open(victim, "wb") as fh:
        fh.write(b"PRECIOUS")
    hl = os.path.join(TMP, "hook-timing-hl.jsonl")
    try:
        os.link(victim, hl)
        linked = True
    except OSError:
        linked = False
    if linked:
        run([sys.executable, priv, t_exit3], b"", base_env(ORA_HOOK_TIMING_PATH=hl))
        check("R8a a log that is a hard link (st_nlink > 1) is not written to",
              open(victim, "rb").read() == b"PRECIOUS", open(victim, "rb").read()[:80])
    else:
        check("R8a (skipped: hard links unavailable)", True)
    sl = os.path.join(TMP, "hook-timing-sl.jsonl")
    try:
        os.symlink(victim, sl)
        sym = True
    except (OSError, NotImplementedError):
        sym = False
    if sym:
        run([sys.executable, priv, t_exit3], b"", base_env(ORA_HOOK_TIMING_PATH=sl))
        check("R8b a symlinked log is not written to", open(victim, "rb").read() == b"PRECIOUS")
    else:
        check("R8b (skipped: symlinks unavailable)", True)
    ddir = os.path.join(TMP, "hook-timing-dir.jsonl")
    os.makedirs(ddir)
    rc_, o_, e_ = run([sys.executable, priv, t_exit3], b"", base_env(ORA_HOOK_TIMING_PATH=ddir))
    check("R8c a directory in place of the log never changes the hook result", rc_ == 3)
    okp = os.path.join(TMP, "hook-timing-ok.jsonl")
    run([sys.executable, priv, t_exit3], b"", base_env(ORA_HOOK_TIMING_PATH=okp))
    check("R8d a plain regular file is still logged to", len(records(okp)) == 1, repr(records(okp)))
    st_ok = ht._unsafe_log_stat
    check("R8e _unsafe_log_stat: dir, nlink>1 and reparse attribute are unsafe; regular is safe",
          not st_ok(os.stat(okp)) and st_ok(os.stat(ddir))
          and (not linked or st_ok(os.stat(hl))))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\nhook-timer tests: %d failure(s)" % len(_failures))
sys.exit(1 if _failures else 0)
