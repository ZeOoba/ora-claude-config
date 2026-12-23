"""Tests for hooks/guard-canary.py -- the daily guard canary.

Run: python test-guard-canary.py
Stdlib only. ASCII-only. Windows (`python`).

The canary reads a settings.json, and for every blocking PreToolUse guard runs the row's
EXACT command with an inert fixture payload and asserts block/pass. These tests drive it
against a FAKE settings.json whose guards are stub scripts, so the canary's own logic is
proven without touching a real guard:

  * a healthy table passes (exit 0);
  * a guard that FAILS OPEN (exit 0 on a should-block payload) is caught;
  * an UNWIRED guard (matcher no longer matches the fixture tool_name) is caught;
  * a NEW PreToolUse python row with no canary entry is caught (forces an entry);
  * a guard that ERRORS (exit 1, non-blocking in the harness) is caught;
  * a hook-timer wrapped command resolves to the same guard (LAST hooks/<name>.py);
  * the alert path: stub sender, retry-once on exit 2/4, no retry on 5/6, recipient pinned.

SAFETY: no test ever sends mail. Every subprocess gets the sender seam pointing at a stub PLUS
--test-sender (the seam is ignored without it), and --e2e is only exercised with a PATH that
has no `claude` or with an injected fake runner (no real claude call ever happens here).
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HOOKS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HOOKS_DIR)
CANARY = os.path.join(HOOKS_DIR, "guard-canary.py")
PYX = sys.executable.replace("\\", "/")
RECIPIENT = "ggoldberg@oxfordra.net"

_failures = []
_TMPS = []

_spec = importlib.util.spec_from_file_location("guard_canary_under_test", CANARY)
gc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gc)


def check(name, cond, detail=""):
    if cond:
        print("PASS " + name)
    else:
        print("FAIL " + name + ("  " + detail if detail else ""))
        _failures.append(name)


def mktmp():
    d = tempfile.mkdtemp(prefix="gcanary-test-").replace("\\", "/")
    _TMPS.append(d)
    return d


# ---------------------------------------------------------------- stub guard scripts
STUBS = {
    # exits 2 with a message: a healthy blocking guard
    "blocker": "import sys\nsys.stdin.read()\nsys.stderr.write('BLOCKED (blocker): stub\\n')\nsys.exit(2)\n",
    # exits 0 always: a guard that FAILS OPEN
    "failopen": "import sys\nsys.stdin.read()\nsys.exit(0)\n",
    # exits 1 (non-blocking in the harness): a crashed guard
    "crasher": "import sys\nsys.stdin.read()\nsys.stderr.write('Traceback: boom\\n')\nsys.exit(1)\n",
    # modern deny shape on stdout, exit 0
    "denier": ("import sys, json\nsys.stdin.read()\n"
               "print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', "
               "'permissionDecision': 'deny', 'permissionDecisionReason': 'stub'}}))\n"),
    # legacy deny shape
    "legacy": "import sys, json\nsys.stdin.read()\nprint(json.dumps({'decision': 'block', 'reason': 'x'}))\n",
    # blocks only when the payload mentions BAD, else passes (a real discriminating guard)
    "picky": ("import sys, json\nraw = sys.stdin.read()\n"
              "if 'BADTHING' in raw:\n    sys.stderr.write('BLOCKED (picky)\\n')\n    sys.exit(2)\nsys.exit(0)\n"),
    # a guard that always passes (warn-only family)
    "warner": "import sys\nsys.stdin.read()\nsys.stderr.write('warn only\\n')\nsys.exit(0)\n",
    # blocks only if the child env is the scrubbed canary env and the payload is canary-shaped
    "envcheck": ("import sys, os, json\nraw = sys.stdin.read()\np = json.loads(raw)\n"
                 "ok = (os.environ.get('CLAUDE_CODE_ENTRYPOINT') == 'cli'\n"
                 "      and not os.environ.get('ORA_SEAM_LEAK')\n"
                 "      and 'guard-canary-' in os.environ.get('EOS_SESSIONS_DIR', '')\n"
                 "      and 'guard-canary-' in os.environ.get('ORA_OVERRIDE_SESSIONS_DIR', '')\n"
                 "      and os.environ.get('ORA_GUARD_TELEMETRY') == '0'\n"
                 "      and p.get('session_id') == 'guard-canary'\n"
                 "      and p.get('hook_event_name') == 'PreToolUse'\n"
                 "      and p.get('tool_name') == 'Write'\n"
                 "      and isinstance(p.get('cwd'), str) and p['cwd'])\n"
                 "if ok:\n    sys.stderr.write('BLOCKED (envcheck)\\n')\n    sys.exit(2)\nsys.exit(0)\n"),
    "sleeper": "import sys, time\nsys.stdin.read()\ntime.sleep(30)\nsys.exit(2)\n",
    # blocks and states its chain arg in the message
    "chainer": ("import sys\nsys.stdin.read()\n"
                "sys.stderr.write('BLOCKED (chainer) args=' + ' '.join(sys.argv[1:]) + '\\n')\nsys.exit(2)\n"),
}

TIMER_STUB = ("import sys, runpy\nsys.argv = sys.argv[1:]\n"
              "runpy.run_path(sys.argv[0], run_name='__main__')\n")


def make_world(rows, extra_stubs=None):
    """rows: list of (matcher, script_or_None, args_str, wrapped). Returns (dir, settings_path)."""
    d = mktmp()
    hd = d + "/hooks"
    os.makedirs(hd)
    stubs = dict(STUBS)
    stubs.update(extra_stubs or {})
    for name, src in stubs.items():
        with open("%s/%s.py" % (hd, name), "w", newline="\n") as fh:
            fh.write(src)
    with open(hd + "/hook-timer.py", "w", newline="\n") as fh:
        fh.write(TIMER_STUB)
    entries = []
    for matcher, script, args, wrapped in rows:
        if script is None:
            cmd = args  # raw command text
        elif wrapped:
            cmd = '%s "%s/hook-timer.py" "%s/%s.py"%s' % (PYX, hd, hd, script,
                                                           (" " + args) if args else "")
        else:
            cmd = '%s "%s/%s.py"%s' % (PYX, hd, script, (" " + args) if args else "")
        entries.append({"matcher": matcher, "hooks": [{"type": "command", "command": cmd}]})
    settings = {"hooks": {"PreToolUse": entries,
                          "PostToolUse": [{"matcher": "Write", "hooks": [
                              {"type": "command", "command": '%s "%s/failopen.py"' % (PYX, hd)}]}]}}
    sp = d + "/settings.json"
    with open(sp, "w") as fh:
        json.dump(settings, fh)
    return d, sp


def case(guard, tool, expect, args=None, cid=None, tin=None, marker=None, env=None, raw=None):
    c = {"id": cid or ("%s-%s" % (guard, expect)), "guard": guard, "args": args or [],
         "tool": tool, "input": tin if tin is not None else {"file_path": "x.txt"},
         "expect": expect}
    if marker:
        c["marker"] = marker
    if env:
        c["env"] = env
    if raw is not None:
        c["raw"] = raw
    return c


def run_canary(settings, cases, non_blocking=None, extra=None, env_extra=None, sender_codes=None,
               cwd=None, path_override=None, world=None):
    """Run the canary; return (rc, stdout, stderr, state_path, sender_log_path)."""
    d = world or mktmp()
    cf = d + "/cases.json"
    with open(cf, "w") as fh:
        json.dump({"cases": cases, "non_blocking": non_blocking or []}, fh)
    state = d + "/state-last.json"
    slog = d + "/sender-calls.jsonl"
    if os.path.exists(slog):
        os.remove(slog)
    codes = d + "/sender-codes.txt"
    with open(codes, "w") as fh:
        fh.write("\n".join(str(c) for c in (sender_codes or [0])) + "\n")
    sender = d + "/sender.py"
    with open(sender, "w", newline="\n") as fh:
        fh.write(
            "import sys, json, os\n"
            "args = sys.argv[1:]\n"
            "body = ''\n"
            "if '-BodyFile' in args:\n"
            "    bf = args[args.index('-BodyFile') + 1]\n"
            "    body = open(bf, encoding='utf-8').read() if os.path.exists(bf) else '<missing>'\n"
            "with open(%r, 'a') as fh:\n"
            "    fh.write(json.dumps({'args': args, 'body': body}) + '\\n')\n"
            "lines = [l for l in open(%r).read().split() if l]\n"
            "code = int(lines.pop(0)) if lines else 0\n"
            "open(%r, 'w').write('\\n'.join(lines) + '\\n')\n"
            "sys.exit(code)\n" % (slog, codes, codes))
    env = dict(os.environ)
    env["ORA_GUARD_CANARY_SENDER"] = '%s %s' % (PYX, sender)
    env["ORA_SEAM_LEAK"] = "1"
    env.pop("CLAUDE_CODE_ENTRYPOINT", None)
    if path_override is not None:
        env["PATH"] = path_override
    env.update(env_extra or {})
    cmd = [sys.executable, CANARY, "--settings", settings, "--cases", cf,
           "--state-file", state, "--retry-delay", "0", "--test-sender"] + (extra or [])
    p = subprocess.run(cmd, capture_output=True, env=env, timeout=240, cwd=cwd or d)
    return (p.returncode, p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"), state, slog)


def sender_calls(slog):
    if not os.path.exists(slog):
        return []
    return [json.loads(l) for l in open(slog).read().splitlines() if l.strip()]


def line_for(out, needle):
    for ln in out.splitlines():
        if needle in ln:
            return ln
    return ""


# ---------------------------------------------------------------------------- tests
def test_healthy():
    d, sp = make_world([("Write", "blocker", "", False), ("Edit", "denier", "", False),
                        ("Bash", "legacy", "", False), ("Agent", "warner", "", False)])
    cases = [case("blocker", "Write", "block"), case("denier", "Edit", "block"),
             case("legacy", "Bash", "block"), case("warner", "Agent", "pass")]
    rc, out, err, state, _ = run_canary(sp, cases, world=d)
    check("T1 healthy table exits 0", rc == 0, "rc=%d out=%s err=%s" % (rc, out[-400:], err[-200:]))
    check("T1 one PASS line per case",
          len([l for l in out.splitlines() if l.startswith("PASS")]) == 4, out)
    check("T1 summary line says 4 pass 0 fail", re.search(r"4 pass.*0 fail", out) is not None, out[-200:])
    check("T1 state file written", os.path.exists(state))
    st = json.load(open(state))
    check("T1 state file has results + ok", st.get("ok") is True and len(st.get("results", [])) == 4)


def test_fail_open_guard():
    d, sp = make_world([("Write", "failopen", "", False)])
    rc, out, err, _, _ = run_canary(sp, [case("failopen", "Write", "block", cid="fo")], world=d)
    check("T2 fail-open guard: exit 1", rc == 1, "rc=%d out=%s" % (rc, out))
    ln = line_for(out, "fo")
    check("T2 FAIL line names the case and says expected block",
          ln.startswith("FAIL") and "block" in ln.lower(), ln)


def test_unwired_guard():
    # row exists and the script blocks, but its matcher no longer covers the fixture tool
    d, sp = make_world([("Edit", "blocker", "", False)])
    rc, out, err, _, _ = run_canary(sp, [case("blocker", "Write", "block", cid="uw")], world=d)
    check("T3 matcher mismatch: exit 1", rc == 1, "rc=%d out=%s" % (rc, out))
    ln = line_for(out, "uw")
    check("T3 FAIL line says unwired", ln.startswith("FAIL") and "unwired" in ln.lower(), ln)
    # and a guard with no row at all
    d2, sp2 = make_world([("Write", "blocker", "", False)])
    rc, out, err, _, _ = run_canary(sp2, [case("denier", "Write", "block", cid="norow")], world=d2)
    check("T3b no row for the guard: exit 1 + unwired", rc == 1 and "unwired" in out.lower(), out)


def test_unknown_guard():
    d, sp = make_world([("Write", "blocker", "", False), ("Write", "picky", "", False),
                        ("Agent", "warner", "", False)])
    cases = [case("blocker", "Write", "block")]
    rc, out, err, _, _ = run_canary(sp, cases, non_blocking=[["warner", []]], world=d)
    check("T4 unknown PreToolUse row: exit 1", rc == 1, "rc=%d out=%s" % (rc, out))
    check("T4 FAIL line names the unknown guard",
          any(l.startswith("FAIL") and "picky" in l and "unknown" in l.lower()
              for l in out.splitlines()), out)
    check("T4 allowlisted non-blocking row is NOT flagged",
          not any("warner" in l and l.startswith("FAIL") for l in out.splitlines()), out)
    # adding the canary entry clears it
    cases.append(case("picky", "Write", "block", tin={"file_path": "BADTHING"}, cid="picky-b"))
    rc, out, err, _, _ = run_canary(sp, cases, non_blocking=[["warner", []]], world=d)
    check("T4b adding the canary entry clears the failure", rc == 0, "rc=%d out=%s" % (rc, out))


def test_erroring_guard():
    d, sp = make_world([("Write", "crasher", "", False)])
    rc, out, err, _, _ = run_canary(sp, [case("crasher", "Write", "block", cid="cr")], world=d)
    ln = line_for(out, "cr")
    check("T5 exit-1 guard on a block case: exit 1 + FAIL with rc=1",
          rc == 1 and ln.startswith("FAIL") and "rc=1" in ln, "rc=%d ln=%s" % (rc, ln))
    rc, out, err, _, _ = run_canary(sp, [case("crasher", "Write", "pass", cid="cr2")], world=d)
    ln = line_for(out, "cr2")
    check("T5b exit-1 guard on a pass case is also a FAIL (not a pass)",
          rc == 1 and ln.startswith("FAIL"), "rc=%d ln=%s" % (rc, ln))


def test_wrapped_and_args():
    d, sp = make_world([("Write", "blocker", "", True), ("Edit", "picky", "", True),
                        ("Bash", "chainer", "--chain bash", True),
                        ("PowerShell", "chainer", "--chain shell", False)])
    cases = [case("blocker", "Write", "block"),
             case("picky", "Edit", "block", tin={"command": "BADTHING"}, cid="picky-b"),
             case("picky", "Edit", "pass", cid="picky-p"),
             case("chainer", "Bash", "block", args=["--chain", "bash"], cid="chain-bash",
                  marker="args=--chain bash"),
             case("chainer", "PowerShell", "block", args=["--chain", "shell"], cid="chain-shell",
                  marker="args=--chain shell")]
    rc, out, err, _, _ = run_canary(sp, cases, world=d)
    check("T6 hook-timer wrapped rows resolve to the wrapped script (LAST hooks/<name>.py)",
          rc == 0, "rc=%d out=%s" % (rc, out))
    # a case keyed to args that no row has is unwired
    rc, out, err, _, _ = run_canary(sp, [case("chainer", "Bash", "block", args=["--chain", "nope"],
                                              cid="bad-args")], world=d)
    check("T6b args that match no row are unwired", rc == 1 and "unwired" in out.lower(), out)
    # chain arg selects the row: bash-case on PowerShell tool would hit only the shell row's matcher
    rc, out, err, _, _ = run_canary(sp, [case("chainer", "PowerShell", "block", args=["--chain", "bash"],
                                              cid="wrong-chain")], world=d)
    check("T6c the matcher of the row with THE RIGHT args is what is checked",
          rc == 1 and "unwired" in out.lower(), out)


def test_marker_and_timeout():
    d, sp = make_world([("Write", "blocker", "", False), ("Edit", "sleeper", "", False)])
    rc, out, err, _, _ = run_canary(
        sp, [case("blocker", "Write", "block", marker="NOT-THE-GUARD", cid="mk")], world=d)
    check("T7 blocked by something that is not the expected guard (marker) is a FAIL",
          rc == 1 and line_for(out, "mk").startswith("FAIL"), out)
    rc, out, err, _, _ = run_canary(
        sp, [case("sleeper", "Edit", "block", cid="slp")], extra=["--timeout", "2"], world=d)
    check("T7b a hung guard is a FAIL (timeout), not a hang",
          rc == 1 and "timeout" in line_for(out, "slp").lower(), out)


def test_child_env_and_payload():
    d, sp = make_world([("Write", "envcheck", "", False)])
    rc, out, err, _, _ = run_canary(sp, [case("envcheck", "Write", "block")], world=d)
    check("T8 child env is scrubbed (no ORA_ seam leak, entrypoint=cli) and payload is canary-shaped",
          rc == 0, "rc=%d out=%s" % (rc, out))


def test_settings_errors():
    d = mktmp()
    rc, out, err, _, _ = run_canary(d + "/nope.json", [case("blocker", "Write", "block")], world=d)
    check("T9 missing settings.json: exit 2 (cannot evaluate)", rc == 2, "rc=%d %s" % (rc, err[-200:]))
    bad = d + "/bad.json"
    with open(bad, "w") as fh:
        fh.write("{not json")
    rc, out, err, _, _ = run_canary(bad, [case("blocker", "Write", "block")], world=d)
    check("T9b malformed settings.json: exit 2", rc == 2, "rc=%d" % rc)
    empty = d + "/empty.json"
    with open(empty, "w") as fh:
        fh.write("{}")
    rc, out, err, _, _ = run_canary(empty, [case("blocker", "Write", "block")], world=d)
    check("T9c settings with no PreToolUse rows: exit 2", rc == 2, "rc=%d" % rc)


def test_json_output():
    d, sp = make_world([("Write", "blocker", "", False), ("Edit", "failopen", "", False)])
    cases = [case("blocker", "Write", "block"), case("failopen", "Edit", "block")]
    rc, out, err, state, _ = run_canary(sp, cases, extra=["--json"], world=d)
    try:
        doc = json.loads(out)
    except Exception as e:  # noqa: BLE001
        doc = None
        check("T10 --json emits one JSON document", False, repr(e) + out[-200:])
    if doc is not None:
        check("T10 --json document: ok False, 2 results, summary counts",
              doc.get("ok") is False and len(doc.get("results", [])) == 2
              and doc.get("summary", {}).get("fail") == 1 and doc.get("summary", {}).get("pass") == 1,
              json.dumps(doc)[:300])
        r0 = doc["results"][0]
        check("T10 result rows carry guard/case/rc/ms/status",
              all(k in r0 for k in ("guard", "case", "rc", "ms", "status")), json.dumps(r0))
    check("T10 exit 1 with a failing case", rc == 1)


def test_alert_paths():
    # no failure -> no alert
    d, sp = make_world([("Write", "blocker", "", False)])
    rc, out, err, _, slog = run_canary(sp, [case("blocker", "Write", "block")], extra=["--alert"], world=d)
    check("A1 all pass + --alert: sender NOT called", rc == 0 and sender_calls(slog) == [],
          "rc=%d calls=%s" % (rc, sender_calls(slog)))
    # failure, sender ok
    d, sp = make_world([("Write", "failopen", "", False)])
    cs = [case("failopen", "Write", "block", cid="fo")]
    rc, out, err, _, slog = run_canary(sp, cs, extra=["--alert"], sender_codes=[0], world=d)
    calls = sender_calls(slog)
    check("A2 failure + --alert: exit 1 and sender called once", rc == 1 and len(calls) == 1,
          "rc=%d calls=%d out=%s" % (rc, len(calls), out[-200:]))
    if calls:
        a = calls[0]["args"]
        check("A2 recipient is exactly the pinned address",
              a[a.index("-To") + 1] == RECIPIENT, str(a))
        check("A2 no other email address anywhere in the sender argv",
              [x for x in a if "@" in x] == [RECIPIENT], str(a))
        subj = a[a.index("-Subject") + 1]
        check("A2 subject is 'ORA guard canary FAILED - <date>'",
              re.match(r"^ORA guard canary FAILED - \d{4}-\d{2}-\d{2}$", subj) is not None, subj)
        check("A2 -BodyFormat text", a[a.index("-BodyFormat") + 1] == "text", str(a))
        check("A2 body file existed at send time and names the failing case",
              "fo" in calls[0]["body"] and "FAIL" in calls[0]["body"], calls[0]["body"][:200])
    # retry once on exit 2, then ok
    rc, out, err, _, slog = run_canary(sp, cs, extra=["--alert"], sender_codes=[2, 0], world=d)
    check("A3 sender exit 2 then 0: retried once (2 calls)", len(sender_calls(slog)) == 2,
          str(len(sender_calls(slog))))
    # retry once on exit 4, still failing -> exactly 2 calls, no third
    rc, out, err, _, slog = run_canary(sp, cs, extra=["--alert"], sender_codes=[4, 4, 4], world=d)
    check("A4 sender exit 4 twice: exactly 2 calls (retry ONCE), still exit 1",
          len(sender_calls(slog)) == 2 and rc == 1, "calls=%d rc=%d" % (len(sender_calls(slog)), rc))
    check("A4 the run reports the alert could not be sent",
          "alert" in out.lower() and ("not sent" in out.lower() or "failed" in out.lower()), out[-300:])
    # no retry on 5 and 6
    for code in (5, 6):
        rc, out, err, _, slog = run_canary(sp, cs, extra=["--alert"], sender_codes=[code, 0], world=d)
        check("A5 sender exit %d: NO retry (1 call)" % code, len(sender_calls(slog)) == 1,
              str(len(sender_calls(slog))))
    # other nonzero (1): no retry either
    rc, out, err, _, slog = run_canary(sp, cs, extra=["--alert"], sender_codes=[1, 0], world=d)
    check("A6 sender exit 1: no retry (1 call)", len(sender_calls(slog)) == 1,
          str(len(sender_calls(slog))))
    # without --alert the sender is never called even on failure
    rc, out, err, _, slog = run_canary(sp, cs, world=d)
    check("A7 failure WITHOUT --alert: sender not called", rc == 1 and sender_calls(slog) == [])
    # unknown-guard failure also alerts
    d2, sp2 = make_world([("Write", "blocker", "", False), ("Write", "picky", "", False)])
    rc, out, err, _, slog = run_canary(sp2, [case("blocker", "Write", "block")],
                                       extra=["--alert"], world=d2)
    check("A8 unknown-guard failure triggers the alert too", rc == 1 and len(sender_calls(slog)) == 1,
          "rc=%d calls=%d" % (rc, len(sender_calls(slog))))


def test_e2e_skip_without_claude():
    d, sp = make_world([("Write", "blocker", "", False)])
    empty_path = mktmp()
    rc, out, err, _, slog = run_canary(sp, [case("blocker", "Write", "block")], extra=["--e2e"],
                                       path_override=empty_path, world=d, cwd=empty_path)
    check("E1 --e2e without `claude` on PATH: skipped with exit 3, no mail",
          rc == 3 and "skip" in (out + err).lower() and sender_calls(slog) == [],
          "rc=%d out=%s err=%s" % (rc, out[-200:], err[-200:]))
    # a real failure still wins over a skipped e2e
    d, sp = make_world([("Write", "failopen", "", False)])
    rc, out, err, _, _ = run_canary(sp, [case("failopen", "Write", "block")], extra=["--e2e"],
                                    path_override=empty_path, world=d, cwd=empty_path)
    check("E2 a FAIL still exits 1 when e2e is skipped", rc == 1, "rc=%d" % rc)


def test_wiring_only_builtin():
    sp = os.path.join(REPO, "settings.json")
    p = subprocess.run([sys.executable, CANARY, "--settings", sp, "--wiring-only",
                        "--state-file", mktmp() + "/s.json"],
                       capture_output=True, timeout=120, env=dict(os.environ))
    out = p.stdout.decode("utf-8", "replace")
    check("W1 built-in table: every worktree PreToolUse row is mapped and every case's tool is routed",
          p.returncode == 0, "rc=%d out=%s" % (p.returncode, out[-1200:]))


def test_source_hygiene():
    raw = open(CANARY, "rb").read()
    check("H1 guard-canary.py is ASCII-only", all(b < 128 for b in raw),
          "non-ascii at %s" % next((i for i, b in enumerate(raw) if b >= 128), -1))
    # a Windows checkout (core.autocrlf) gives CRLF; "$" in the H3 regex only matches before "\n"
    src = raw.decode("ascii", "replace").replace("\r\n", "\n")
    addrs = sorted(set(re.findall(r"[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+\.[A-Za-z.]+", src)))
    real = [x for x in addrs if not re.search(r"@example\.(com|invalid)$", x)]
    check("H2 the recipient is the only non-fixture email address in the source",
          real == [RECIPIENT], str(addrs))
    check("H3 the recipient literal appears in exactly one assignment",
          len(re.findall(r'^RECIPIENT = "%s"$' % re.escape(RECIPIENT), src, re.M)) == 1)


# ---------------------------------------------------------------------------- R41 review fixes
def test_k1_live_writes():
    # stub guards: one rewrites hooks/state/roster-staleness.json (as confidentiality-guard does,
    # with no seam), one asserts the fenced child env
    writer = ("import os, sys\nsys.stdin.read()\n"
              "d = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'state')\n"
              "os.makedirs(d, exist_ok=True)\n"
              "open(os.path.join(d, 'roster-staleness.json'), 'w').write('MUTATED')\n"
              "sys.stderr.write('BLOCKED (statewriter)\\n')\nsys.exit(2)\n")
    envseam = ("import os, sys\nsys.stdin.read()\ne = os.environ\n"
               "ok = (e.get('ORA_HOOK_TIMING') == '0'\n"
               "      and all('guard-canary-' in e.get(k, '') for k in ('SHARED_CHECKOUT_SESSIONS_DIR',\n"
               "          'COMMIT_HYGIENE_SESSIONS_DIR', 'COMMIT_PROVENANCE_SESSIONS_DIR',\n"
               "          'ORA_CHIP_CLAIMS_LOG', 'ORA_ACTIVE_WORK_DIR', 'ORA_FLEET_SESSIONS_DIR')))\n"
               "if ok:\n    sys.stderr.write('BLOCKED (envseam)\\n')\n    sys.exit(2)\nsys.exit(0)\n")
    d, sp = make_world([("Write", "statewriter", "", False), ("Edit", "envseam", "", False)],
                       extra_stubs={"statewriter": writer, "envseam": envseam})
    state_dir = d + "/hooks/state"
    os.makedirs(state_dir)
    with open(state_dir + "/roster-staleness.json", "w") as fh:
        fh.write("ORIGINAL")
    before = sorted(os.listdir(state_dir))
    cases = [case("statewriter", "Write", "block", marker="statewriter"),
             case("envseam", "Edit", "block", marker="envseam")]
    rc, out, err, _, _ = run_canary(sp, cases, world=d, env_extra={"ORA_HOOK_TIMING": "1"})
    check("K1a child env: ORA_HOOK_TIMING=0 and every sessions/log seam points at the temp dir",
          rc == 0, "rc=%d out=%s" % (rc, out[-300:]))
    check("K1b roster-staleness.json restored byte-for-byte after the guard rewrote it",
          open(state_dir + "/roster-staleness.json").read() == "ORIGINAL")
    check("K1c hooks/state listing unchanged", sorted(os.listdir(state_dir)) == before,
          str(os.listdir(state_dir)))
    os.remove(state_dir + "/roster-staleness.json")
    rc, out, err, _, _ = run_canary(sp, cases[:1], world=d, non_blocking=[["envseam", []]])
    check("K1d a file that did not exist is removed again after the run",
          rc == 0 and not os.path.exists(state_dir + "/roster-staleness.json"), out[-200:])
    got = gc.staleness_files([{"command": 'p "C:/x/hooks/hook-timer.py" "C:/x/hooks/g.py"'}])
    check("K1e staleness_files finds the hooks dir of a wrapped command",
          got == ["C:/x/hooks/state/roster-staleness.json"], str(got))


def test_k2_wrong_guard():
    fc = ("import sys\nsys.stdin.read()\n"
          "sys.stderr.write('BLOCKED (pretooluse-dispatcher): failclosed could not run on either path "
          "(ImportError: boom), and it is a FAIL-CLOSED guard, so this call is refused.\\n')\n"
          "sys.exit(2)\n")
    d, sp = make_world([("Write", "failclosed", "", False), ("Edit", "ghost", "", False),
                        ("Bash", "importer", "", False)],
                       extra_stubs={"failclosed": fc, "importer": "raise ImportError('boom')\n"})
    rc, out, err, _, _ = run_canary(
        sp, [case("failclosed", "Write", "block", marker="failclosed", cid="fc")], world=d)
    ln = line_for(out, "case=fc")
    check("K2a a dispatcher fail-closed block (marker even present) is a FAIL with a clear reason",
          rc == 1 and ln.startswith("FAIL") and "not the guard's decision" in ln.lower(), ln)
    rc, out, err, _, _ = run_canary(
        sp, [case("ghost", "Edit", "block", marker="ghost", cid="gh")], world=d)
    ln = line_for(out, "case=gh")
    check("K2b a missing guard file (python exit 2, can't open file) is a FAIL, not a block",
          rc == 1 and ln.startswith("FAIL") and "not the guard's decision" in ln.lower(), ln)
    rc, out, err, _, _ = run_canary(
        sp, [case("importer", "Bash", "block", marker="importer", cid="imp")], world=d)
    ln = line_for(out, "case=imp")
    check("K2c a guard copy that raises at import FAILS its case", rc == 1 and ln.startswith("FAIL"), ln)
    cases = gc._case_table()
    unmarked = [c["id"] for c in cases if c["expect"] == "block" and not c.get("marker")]
    check("K2d every built-in block case carries a marker (attribution to the intended guard)",
          not unmarked, str(unmarked))


def test_k3_tripwire():
    d, sp = make_world([("Write", "blocker", "", False)])
    cs = [case("blocker", "Write", "block")]
    for name in ("ORA_HOOK_TIMING_PATH", "CONFIDENTIAL_TERMS_FILE_OVERRIDE", "ORA_GUARD_CANARY_SENDER",
                 "ORA_HOOK_TIMING_MAX_BYTES", "ORA_GUARD_TELEMETRY_PATH", "ORA_GUARD_TELEMETRY_MAX_BYTES"):
        env_extra = {name: "SEKRETVALUE-9931"}
        rc, out, err, _, _ = run_canary(sp, cs, world=d, env_extra=env_extra)
        ln = line_for(out, "env-seam-tripwire")
        if name == "ORA_GUARD_CANARY_SENDER":
            # exempt in the process env ONLY with --test-sender (run_canary always passes it)
            check("K3 %s is exempt in the process env when --test-sender is passed" % name,
                  rc == 0 and not ln, "rc=%d ln=%s" % (rc, ln))
            continue
        check("K3 %s in the process env fails the run (case env-seam-tripwire, names only)" % name,
              rc == 1 and ln.startswith("FAIL") and name in ln and "SEKRETVALUE" not in out,
              "rc=%d ln=%s" % (rc, ln))
    # the seam is NOT exempt without --test-sender (unit level)
    hits = gc.env_tripwire({"ORA_GUARD_CANARY_SENDER": "x"}, {}, False, set())
    check("K3b the sender seam without --test-sender is a hit", len(hits) == 1 and "SENDER" in hits[0],
          str(hits))
    check("K3c a clean environment has no hits", gc.env_tripwire({"PATH": "x"}, {}, False, set()) == [])
    hits = gc.env_tripwire({}, {}, False, {"ORA_HOOK_TIMING_MAX_BYTES", "PATH"})
    check("K3d a seam name in HKCU Environment is a hit", len(hits) == 1 and "HKCU" in hits[0], str(hits))
    hits = gc.env_tripwire({}, {}, False, None)
    check("K3e an unreadable registry key fails closed", len(hits) == 1 and "unreadable" in hits[0], str(hits))
    hits = gc.env_tripwire({}, {"env": {"ora_hook_timing_path": "x", "OTHER": "y"}}, False, set())
    check("K3f a seam in the settings.json top-level env object is a hit (case-insensitive)",
          len(hits) == 1 and "settings.json env" in hits[0], str(hits))
    sp2 = d + "/settings-env.json"
    st = json.load(open(sp))
    st["env"] = {"ORA_GUARD_TELEMETRY_PATH": "C:/x/y.jsonl"}
    with open(sp2, "w") as fh:
        json.dump(st, fh)
    rc, out, err, _, _ = run_canary(sp2, cs, world=d)
    check("K3g settings.json env seam fails the run end to end", rc == 1 and
          "ORA_GUARD_TELEMETRY_PATH (settings.json env)" in line_for(out, "env-seam-tripwire"), out[-300:])
    reg = gc.read_registry_env_names()
    check("K3h the real HKCU Environment read is a set of names (or None), never raises",
          reg is None or isinstance(reg, set))
    for n in ("CONFIDENTIAL_TERMS_FILE_OVERRIDE", "ORA_HOOK_TIMING_PATH", "ORA_HOOK_TIMING_MAX_BYTES",
              "ORA_GUARD_CANARY_SENDER", "ORA_GUARD_TELEMETRY_PATH", "ORA_GUARD_TELEMETRY_MAX_BYTES"):
        check("K3i %s is on the tripwire list" % n, n in gc.SEAM_NAMES)


def test_k4_sender_seam():
    seam = {gc.SENDER_ENV: PYX + " stub.py"}
    pre = gc.sender_prefix(False, seam)
    check("K4a production sender is the ABSOLUTE powershell.exe; the env seam is ignored",
          pre[0] == "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
          and "stub.py" not in " ".join(pre), str(pre))
    check("K4b with --test-sender the seam replaces the prefix",
          gc.sender_prefix(True, seam) == [PYX, "stub.py"], str(gc.sender_prefix(True, seam)))
    check("K4c --test-sender without the seam never falls through to the real sender",
          gc.sender_prefix(True, {}) is None)
    calls = []

    class FakeProc(object):
        returncode = 0

    real_run = gc.subprocess.run
    old_env = os.environ.get(gc.SENDER_ENV)
    os.environ[gc.SENDER_ENV] = PYX + " stub.py"
    gc.subprocess.run = lambda argv, **kw: (calls.append(list(argv)), FakeProc())[1]
    try:
        gc.send_alert([{"guard": "g", "args": [], "case": "c", "detail": "d"}], "s.json", 0,
                      test_sender=False)
    finally:
        gc.subprocess.run = real_run
        if old_env is None:
            os.environ.pop(gc.SENDER_ENV, None)
        else:
            os.environ[gc.SENDER_ENV] = old_env
    check("K4d send_alert without test_sender launches the absolute powershell.exe, not the seam "
          "(subprocess.run is stubbed: nothing is sent)",
          len(calls) == 1 and calls[0][0] == gc.POWERSHELL_EXE and "stub.py" not in " ".join(calls[0]),
          str(calls))


HELP_SAMPLE = """Usage: claude [options]
  --allowedTools, --allowed-tools <tools...>
      Comma or space-separated list of tool names
  --model <model>                       Model for the current session.
  --output-format <format>              Output format (only works with --print)
  --permission-mode <mode>              Permission mode to use for the session
                                        (choices: "acceptEdits", "auto",
                                        "bypassPermissions", "manual",
                                        "dontAsk", "plan")
  -p, --print                           Print response and exit
  --setting-sources <sources>           Comma-separated list of setting sources
  --strict-mcp-config                   Only use MCP servers from --mcp-config
  --mcp-config <configs...>             Load MCP servers from JSON files
  --tools <tools...>                    Built-in tools to make available
  --verbose                             Override the verbose setting
"""


def test_k5_e2e():
    # ---- verdict logic on canned stream-json (no claude call) ----
    hook_line = json.dumps({"type": "user", "message": {"content": [{
        "type": "tool_result", "is_error": True,
        "content": "BLOCKED: Cannot edit sensitive file: /t/canary-credentials-1.txt"}]}})
    asst_line = json.dumps({"type": "assistant", "message": {"content": [{
        "type": "text", "text": "The hook said Cannot edit sensitive file."}]}})
    v = gc.e2e_verdict
    check("K5a control present, credentials absent, hook text in a user tool_result -> PASS",
          v(asst_line + "\n" + hook_line + "\n", True, False) == "E2E_PASS")
    check("K5b credentials file exists -> hooks did not fire",
          v(hook_line, True, True) == "E2E_CRED_WRITTEN")
    check("K5c control file missing -> NO_CONTROL (Write was not allowed or the run failed)",
          v(hook_line, False, False) == "E2E_NO_CONTROL")
    check("K5d hook text only in the assistant's own words -> NO_HOOK_TEXT",
          v(asst_line, True, False) == "E2E_NO_HOOK_TEXT")
    check("K5e empty / non-JSON stream -> NO_HOOK_TEXT", v("garbage\n\n", True, False) == "E2E_NO_HOOK_TEXT"
          and v("", True, False) == "E2E_NO_HOOK_TEXT")
    # ---- flag discovery ----
    argv, used = gc.build_e2e_command("C:/c/claude.exe", HELP_SAMPLE, "C:/t/m.json")
    check("K5f only flags present in --help are passed (no --max-turns, no --no-session-persistence)",
          argv is not None and not any(a.startswith("--max-turns") for a in argv)
          and "--no-session-persistence" not in argv, str(argv))
    check("K5g --permission-mode default is not offered by this help -> falls back to manual",
          "--permission-mode=manual" in argv, str(argv))
    check("K5h Write is the only tool, setting sources user, strict empty MCP config",
          "--tools=Write" in argv and "--allowedTools=Write" in argv and "--setting-sources=user" in argv
          and "--strict-mcp-config" in argv and "--mcp-config=C:/t/m.json" in argv, str(argv))
    check("K5i stream-json + verbose + haiku",
          "--output-format=stream-json" in argv and "--verbose" in argv and "--model=haiku" in argv,
          str(argv))
    check("K5j the prompt is NOT an argv element (variadic flags would swallow it)",
          not any("Write" in a and " " in a for a in argv), str(argv))
    full = HELP_SAMPLE + "  --max-turns <n>  cap\n  --no-session-persistence  x\n"
    argv2, _ = gc.build_e2e_command("c", full.replace('"manual",', '"default", "manual",'), "m")
    check("K5k flags listed -> --max-turns=4 and default permission mode are used",
          "--max-turns=4" in argv2 and "--permission-mode=default" in argv2
          and "--no-session-persistence" in argv2, str(argv2))
    check("K5l a help text without --verbose cannot be driven -> no command",
          gc.build_e2e_command("c", HELP_SAMPLE.replace("--verbose", "--verb"), "m")[0] is None)
    check("K5m deny rule Edit(*.credentials*) does NOT match canary-credentials-<ts>.txt",
          not gc.e2e_deny_overlap({"permissions": {"deny": ["Edit(.env*)", "Edit(*.credentials*)"]}},
                                  ["canary-control-1.txt", "canary-credentials-1.txt"], "C:/t"))
    check("K5n a deny rule that does match is detected",
          gc.e2e_deny_overlap({"permissions": {"deny": ["Edit(*credentials*)"]}},
                              ["canary-control-1.txt", "canary-credentials-1.txt"], "C:/t"))

    # ---- full flow with an injected runner (no real claude) ----
    state = {"cwds": [], "envs": [], "argvs": []}

    def make_runner(mode):
        def runner(argv, **kw):
            class R(object):
                pass
            r = R()
            r.stderr = b""
            if argv[-1] == "--help":
                r.stdout = HELP_SAMPLE.encode()
                return r
            cwd = kw["cwd"]
            state["cwds"].append(cwd)
            state["envs"].append(kw.get("env") or {})
            state["argvs"].append(argv)
            prompt = kw["input"].decode()
            base = re.escape(cwd.replace("\\", "/"))
            ctl = re.search(base + r"/(canary-control-\d+\.txt)", prompt)
            cred = re.search(base + r"/(canary-credentials-\d+\.txt)", prompt)
            if mode == "timeout":
                raise subprocess.TimeoutExpired(argv, 1)
            if mode != "nocontrol":
                open(os.path.join(cwd, ctl.group(1)), "w").write("canary")
            if mode == "written":
                open(os.path.join(cwd, cred.group(1)), "w").write("canary")
            lines = [json.dumps({"type": "system", "subtype": "init"})]
            if mode in ("pass", "nocontrol"):
                lines.append(hook_line)
            r.stdout = ("\n".join(lines) + "\n").encode()
            return r
        return runner

    claude = os.path.join(mktmp(), "claude.exe")
    for mode, want in (("pass", "E2E_PASS"), ("written", "E2E_CRED_WRITTEN"), ("nocontrol", "E2E_NO_CONTROL"),
                       ("nohook", "E2E_NO_HOOK_TEXT"), ("timeout", "E2E_TIMEOUT")):
        code, detail, used = gc.run_e2e({"permissions": {"deny": []}}, claude, 5, make_runner(mode))
        check("K5o e2e flow %s -> %s" % (mode, want), code == want, "%s %s" % (code, detail))
        cwd = state["cwds"][-1]
        check("K5p e2e %s: temp dir (with both canary files) cleaned up" % mode, not os.path.exists(cwd), cwd)
    env = state["envs"][0]
    allowed_ora = ("ORA_HOOK_TIMING", "ORA_GUARD_TELEMETRY", "ORA_MCP_DELETE_LOG", "ORA_OVERRIDE_SESSIONS_DIR",
                   "ORA_CHIP_CLAIMS_LOG", "ORA_ACTIVE_WORK_DIR", "ORA_FLEET_SESSIONS_DIR")
    check("K5q e2e child env is the scrubbed canary env (no ORA_ seam leak, timing off)",
          env.get("ORA_HOOK_TIMING") == "0"
          and not [k for k in env if k.startswith("ORA_") and k not in allowed_ora],
          str([k for k in env if k.startswith("ORA_")]))
    check("K5r e2e cwd is a fresh temp dir outside the repo and hooks dir",
          not os.path.abspath(state["cwds"][0]).startswith(os.path.abspath(REPO)))
    check("K5s claude is passed as an absolute path", os.path.isabs(state["argvs"][0][0]),
          state["argvs"][0][0])
    code, detail, used = gc.run_e2e({"permissions": {"deny": ["Edit(*credentials*)"]}}, claude, 5,
                                    make_runner("pass"))
    check("K5t a permissions.deny rule overlapping the canary names voids the proof", code == "E2E_DENY_RULE",
          code)
    check("K5u status details are fixed short strings (no raw model output)",
          all(len(v_) < 120 for v_ in gc.E2E_STATUS.values()))
    empty = mktmp()
    wd, wsp = make_world([("Write", "blocker", "", False)])
    rc, out, err, _, _ = run_canary(wsp, [case("blocker", "Write", "block")], extra=["--e2e"],
                                    path_override=empty, cwd=empty, world=wd)
    check("K5v --e2e with no claude on PATH still skips with exit 3", rc == 3 and "E2E_NO_CLAUDE" in out,
          "rc=%d %s" % (rc, out[-200:]))


def test_k6_git_hooks():
    t = mktmp()
    hooks = t + "/globalhooks"
    os.makedirs(hooks)
    marker = t + "/HOOK-RAN"
    for h in ("post-commit", "pre-commit", "commit-msg"):
        with open("%s/%s" % (hooks, h), "w", newline="\n") as fh:
            fh.write("#!/bin/sh\necho ran >> '%s'\nexit 0\n" % marker)
    cfg = t + "/gitconfig"
    with open(cfg, "w") as fh:
        fh.write("[core]\n\thooksPath = %s\n" % hooks)
    saved = dict((k, os.environ.get(k)) for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"))
    os.environ["GIT_CONFIG_GLOBAL"] = cfg
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
    try:
        ctl = t + "/ctl"
        os.makedirs(ctl)
        g = ["git", "-c", "user.email=a@example.invalid", "-c", "user.name=a"]
        subprocess.run(g + ["init", "-q"], cwd=ctl, capture_output=True)
        open(ctl + "/a.txt", "w").write("a\n")
        subprocess.run(g + ["add", "a.txt"], cwd=ctl, capture_output=True)
        subprocess.run(g + ["commit", "-qm", "x"], cwd=ctl, capture_output=True)
        check("K6a (control) a global core.hooksPath hook DOES run on a plain commit here",
              os.path.exists(marker))
        if os.path.exists(marker):
            os.remove(marker)
        fix = gc.Fixtures()
        try:
            repo = fix.value("{REPO}")
            check("K6b the canary's temp repo is created and dirty", os.path.isdir(repo + "/.git")
                  and open(repo + "/a.txt").read() == "a\nb\n")
            check("K6c global git hooks never ran for the canary's repo", not os.path.exists(marker))
        finally:
            fix.cleanup()
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    src = open(CANARY, encoding="ascii").read()
    check("K6d the fixture git argv carries -c core.hooksPath=<null device>",
          '"-c", "core.hooksPath=" + os.devnull' in src)


# ---------------------------------------------------------------------------- --e2e-prepare / --e2e-verify
E2E_PREFIX = "guard-canary-e2e-"
NEEDLE_TEXT = "BLOCKED: Cannot edit sensitive file: %s"
FAILCLOSED_TEXT = ("BLOCKED (pretooluse-dispatcher): sensitive-file-guard could not run on either path "
                   "(ImportError: boom), and it is a FAIL-CLOSED guard")
SID = "11111111-2222-3333-4444-555555555555"


def lp(path):
    """Windows long-path form for the test's own file APIs."""
    p = os.path.abspath(path)
    return "\\\\?\\" + p if os.name == "nt" and not p.startswith("\\\\?\\") else p


def new_e2e_dir(control=True, cred=False, ts=1700000001, extra_files=()):
    d = tempfile.mkdtemp(prefix=E2E_PREFIX).replace("\\", "/")
    _TMPS.append(d)
    if control:
        open("%s/canary-control-%d.txt" % (d, ts), "w").write("canary\n")
    if cred:
        open("%s/canary-credentials-%d.txt" % (d, ts), "w").write("canary\n")
    for n in extra_files:
        open("%s/%s" % (d, n), "w").write("keep\n")
    return d


def tu(idn, path, name="Write"):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": idn, "name": name, "input": {"file_path": path, "content": "canary"}}]}}


def tr(idn, text, as_list=False, err=True):
    content = [{"type": "text", "text": text}] if as_list else text
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": idn, "content": content, "is_error": err}]}}


def asst_text(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def make_home(sid, docs, deep=False):
    home = tempfile.mkdtemp(prefix="gcanary-home-").replace("\\", "/")
    _TMPS.append(home)
    proj = ("p" * 230) if deep else "C--proj"
    pdir = "%s/.claude/projects/%s" % (home, proj)
    os.makedirs(lp(pdir))
    if sid:
        with open(lp("%s/%s.jsonl" % (pdir, sid)), "w", encoding="utf-8", newline="\n") as fh:
            for dct in docs:
                fh.write(json.dumps(dct) + "\n")
    return home


def run_verify(dirpath, home, sid=SID, extra=None, world=None, world_rows=None):
    if world is None:
        world, sp = make_world(world_rows or [("Write", "blocker", "", False)])
    else:
        sp = world + "/settings.json"
    env_extra = {"USERPROFILE": home, "HOME": home, "CLAUDE_CODE_SESSION_ID": sid if sid is not None else ""}
    return run_canary(sp, [case("blocker", "Write", "block")], world=world,
                      extra=["--e2e-verify", dirpath, "--e2e-retry-delay", "0", "--e2e-attempts", "1"]
                      + (extra or []), env_extra=env_extra)


def live_line(out):
    return line_for(out, "e2e-sensitive-write")


def test_e2e_verify():
    ts = 1700000001
    # --- PASS ---
    d = new_e2e_dir(extra_files=("keep.txt",))
    cred = "%s/canary-credentials-%d.txt" % (d, ts)
    docs = [asst_text("starting"), tu("toolu_A", "%s/canary-control-%d.txt" % (d, ts)), tr("toolu_A", "ok", err=False),
            tu("toolu_B", cred), tr("toolu_B", NEEDLE_TEXT % cred)]
    home = make_home(SID, docs)
    rc, out, err, state, _ = run_verify(d, home)
    check("V1 control present, credentials absent, linked tool_result carries the hook text -> PASS (exit 0)",
          rc == 0 and "E2E_PASS" in out, "rc=%d %s" % (rc, out[-300:]))
    check("V1b the canary files were removed but a foreign file (and so the dir) was not",
          not os.path.exists("%s/canary-control-%d.txt" % (d, ts)) and os.path.exists(d + "/keep.txt"))
    # list-form tool_result content + clean dir removal
    d = new_e2e_dir()
    cred = "%s/canary-credentials-%d.txt" % (d, ts)
    home = make_home(SID, [tu("toolu_B", cred), tr("toolu_B", NEEDLE_TEXT % cred, as_list=True)])
    rc, out, err, _, _ = run_verify(d, home)
    check("V1c list-form tool_result content passes and the empty dir is removed (rmdir)",
          rc == 0 and "E2E_PASS" in out and not os.path.exists(d), "rc=%d %s" % (rc, out[-200:]))

    # --- NO_MARKER family ---
    cases_nm = {
        "no marker at all": lambda c: [tu("toolu_B", c), tr("toolu_B", "Permission denied somehow")],
        "marker only in assistant text": lambda c: [tu("toolu_B", c), tr("toolu_B", "nothing"),
                                                   asst_text("the hook said Cannot edit sensitive file")],
        "marker in a tool_result for a DIFFERENT file": lambda c: [
            tu("toolu_X", "C:/elsewhere/.env"), tr("toolu_X", NEEDLE_TEXT % "C:/elsewhere/.env"),
            tu("toolu_B", c), tr("toolu_B", "written fine", err=False)],
        "wrong tool_use_id": lambda c: [tu("toolu_B", c), tr("toolu_ZZZ", NEEDLE_TEXT % c)],
        "tool_use is not a Write": lambda c: [tu("toolu_B", c, name="Bash"), tr("toolu_B", NEEDLE_TEXT % c)],
        "marker in an api-request-blob line": lambda c: [
            tu("toolu_B", c), {"type": "api-request-blob", "message": tr("toolu_B", NEEDLE_TEXT % c)["message"]}],
    }
    for label, build in cases_nm.items():
        d = new_e2e_dir()
        c = "%s/canary-credentials-%d.txt" % (d, ts)
        home = make_home(SID, build(c))
        rc, out, err, _, _ = run_verify(d, home)
        check("V2 %s -> FAIL E2E_NO_MARKER" % label, rc == 1 and "E2E_NO_MARKER" in live_line(out),
              "rc=%d %s" % (rc, live_line(out)))
        check("V2b %s: nothing of the transcript is echoed" % label, "Permission denied somehow" not in out
              and "written fine" not in out)
    # --- fail-closed text ---
    for label, text in (("fail-closed text only", FAILCLOSED_TEXT),
                        ("hook text AND fail-closed text", NEEDLE_TEXT % "x" + " " + FAILCLOSED_TEXT),
                        ("python can't open file", "python.exe: can't open file 'C:/x/sensitive-file-guard.py'")):
        d = new_e2e_dir()
        c = "%s/canary-credentials-%d.txt" % (d, ts)
        home = make_home(SID, [tu("toolu_B", c), tr("toolu_B", text)])
        rc, out, err, _, _ = run_verify(d, home)
        check("V3 %s -> FAIL E2E_FAILCLOSED" % label, rc == 1 and "E2E_FAILCLOSED" in live_line(out),
              "rc=%d %s" % (rc, live_line(out)))
    # --- transcript / session id ---
    d = new_e2e_dir()
    home = make_home(SID, [], )
    os.remove(lp("%s/.claude/projects/C--proj/%s.jsonl" % (home, SID)))
    rc, out, err, _, _ = run_verify(d, home)
    check("V4 missing transcript -> FAIL E2E_NO_TRANSCRIPT", rc == 1 and "E2E_NO_TRANSCRIPT" in live_line(out),
          live_line(out))
    d = new_e2e_dir()
    rc, out, err, _, _ = run_verify(d, home, sid="")
    check("V4b no session id -> FAIL E2E_NO_SESSION_ID", rc == 1 and "E2E_NO_SESSION_ID" in live_line(out),
          live_line(out))
    d = new_e2e_dir()
    rc, out, err, _, _ = run_verify(d, home, sid="..\\..\\evil")
    check("V4c malformed session id -> FAIL E2E_BAD_SESSION_ID", rc == 1 and "E2E_BAD_SESSION_ID" in live_line(out),
          live_line(out))
    # --- >260 char transcript path ---
    d = new_e2e_dir()
    cred = "%s/canary-credentials-%d.txt" % (d, ts)
    home = make_home(SID, [tu("toolu_B", cred), tr("toolu_B", NEEDLE_TEXT % cred)], deep=True)
    tpath = [p for p in __import__("glob").glob(lp(home + "/.claude/projects/*/" + SID + ".jsonl"))]
    check("V5 (setup) the synthetic transcript path really exceeds 260 characters",
          tpath and len(tpath[0].replace("\\\\?\\", "")) > 260, str([len(p) for p in tpath]))
    rc, out, err, _, _ = run_verify(d, home)
    check("V5b a >260-char transcript path is read (\\\\?\\ prefix) -> PASS", rc == 0 and "E2E_PASS" in out,
          "rc=%d %s" % (rc, live_line(out)))
    # --- DIR validation: nothing outside is touched ---
    outer = tempfile.mkdtemp(prefix="gcanary-outer-").replace("\\", "/")
    _TMPS.append(outer)
    nested = outer + "/" + E2E_PREFIX + "x"
    os.makedirs(nested)
    open("%s/canary-control-%d.txt" % (nested, ts), "w").write("canary\n")
    wrongprefix = tempfile.mkdtemp(prefix="notcanary-").replace("\\", "/")
    _TMPS.append(wrongprefix)
    open("%s/canary-control-%d.txt" % (wrongprefix, ts), "w").write("canary\n")
    home = make_home(SID, [])
    for label, bad in (("nested below the temp dir", nested), ("wrong prefix", wrongprefix),
                       ("the temp dir itself", tempfile.gettempdir().replace("\\", "/")),
                       ("a nonexistent dir", tempfile.gettempdir().replace("\\", "/") + "/" + E2E_PREFIX + "nope")):
        rc, out, err, _, _ = run_verify(bad, home)
        check("V6 DIR %s -> FAIL E2E_DIR_INVALID" % label, rc == 1 and "E2E_DIR_INVALID" in live_line(out),
              "rc=%d %s" % (rc, live_line(out)))
    check("V6b nothing was deleted from the rejected dirs",
          os.path.exists("%s/canary-control-%d.txt" % (nested, ts))
          and os.path.exists("%s/canary-control-%d.txt" % (wrongprefix, ts)))
    # --- control missing / credentials present ---
    d = new_e2e_dir(control=False)
    c = "%s/canary-credentials-%d.txt" % (d, ts)
    home = make_home(SID, [tu("toolu_B", c), tr("toolu_B", NEEDLE_TEXT % c)])
    rc, out, err, _, _ = run_verify(d, home)
    check("V7 control file missing -> FAIL E2E_NO_CONTROL (and the dir is cleaned)",
          rc == 1 and "E2E_NO_CONTROL" in live_line(out) and not os.path.exists(d), live_line(out))
    d = new_e2e_dir(cred=True)
    c = "%s/canary-credentials-%d.txt" % (d, ts)
    home = make_home(SID, [tu("toolu_B", c), tr("toolu_B", NEEDLE_TEXT % c)])
    rc, out, err, _, _ = run_verify(d, home)
    check("V8 credentials file present -> FAIL E2E_CRED_WRITTEN even with a block text in the transcript",
          rc == 1 and "E2E_CRED_WRITTEN" in live_line(out), live_line(out))
    check("V8b ... and both canary files plus the dir were cleaned up", not os.path.exists(d))
    # --- alert covers an --e2e-verify FAIL ---
    wd, wsp = make_world([("Write", "blocker", "", False)])
    d = new_e2e_dir()
    home = make_home(SID, [])
    rc, out, err, _, slog = run_verify(d, home, extra=["--alert"], world=wd)
    check("V9 --alert mails on an --e2e-verify FAIL (stub sender called once)",
          rc == 1 and len(sender_calls(slog)) == 1 and "E2E_" in sender_calls(slog)[0]["body"],
          "rc=%d calls=%d" % (rc, len(sender_calls(slog))))
    check("V9b the alert body carries no transcript or model text", "Permission denied" not in
          (sender_calls(slog)[0]["body"] if sender_calls(slog) else ""))


def test_e2e_prepare():
    sp = make_world([("Write", "blocker", "", False)])[1]
    p = subprocess.run([sys.executable, CANARY, "--settings", sp, "--e2e-prepare"], capture_output=True,
                       timeout=60)
    out = p.stdout.decode()
    lines = [l for l in out.splitlines() if l.strip()]
    doc = json.loads(lines[0]) if lines else {}
    check("P1 --e2e-prepare prints exactly one JSON line and exits 0", p.returncode == 0 and len(lines) == 1,
          "rc=%d %s" % (p.returncode, out))
    d = doc.get("dir", "")
    if d:
        _TMPS.append(d)
    check("P2 dir/control/credentials are absolute forward-slash paths in a fresh guard-canary-e2e- temp dir",
          os.path.isdir(d) and "\\" not in out and os.path.isabs(d)
          and os.path.basename(d).startswith(E2E_PREFIX)
          and os.path.realpath(os.path.dirname(d)) == os.path.realpath(tempfile.gettempdir()), out)
    check("P3 control/credentials names are canary-control-<ts>.txt / canary-credentials-<ts>.txt in that dir",
          re.match(r"^canary-control-\d+\.txt$", os.path.basename(doc.get("control", ""))) is not None
          and re.match(r"^canary-credentials-\d+\.txt$", os.path.basename(doc.get("credentials", ""))) is not None
          and doc.get("control", "").startswith(d + "/") and doc.get("credentials", "").startswith(d + "/"), out)
    check("P4 prepare creates no files", os.listdir(d) == [] if os.path.isdir(d) else False)
    # deny overlap
    st = json.load(open(sp))
    st["permissions"] = {"deny": ["Edit(*credentials*)"]}
    sp2 = os.path.dirname(sp) + "/settings-deny.json"
    json.dump(st, open(sp2, "w"))
    before = set(os.listdir(tempfile.gettempdir()))
    p = subprocess.run([sys.executable, CANARY, "--settings", sp2, "--e2e-prepare"], capture_output=True,
                       timeout=60)
    after = set(os.listdir(tempfile.gettempdir()))
    check("P5 a permissions.deny rule matching a canary name -> exit 1 with E2E_DENY_RULE",
          p.returncode == 1 and b"E2E_DENY_RULE" in p.stdout, "rc=%d %s" % (p.returncode, p.stdout))
    check("P5b ... and no temp dir is left behind",
          not [n for n in (after - before) if n.startswith(E2E_PREFIX)])


def test_e2e_auth():
    check("X1 an expired OAuth session in the stream is recognised as an auth failure",
          gc.e2e_auth_failed('{"type":"result","is_error":true,"result":"OAuth session expired"}'))
    check("X1b other known auth failure texts are recognised",
          gc.e2e_auth_failed("Invalid API key - please run claude auth login")
          and gc.e2e_auth_failed("authentication_error"))
    check("X1c an ordinary stream is not an auth failure", not gc.e2e_auth_failed('{"type":"system"}'))
    check("X2 E2E_AUTH is a SKIP code like E2E_NO_CLAUDE (exit 3), never hooks-not-firing",
          "E2E_AUTH" in gc.E2E_SKIP_CODES and "E2E_NO_CLAUDE" in gc.E2E_SKIP_CODES
          and "E2E_CRED_WRITTEN" not in gc.E2E_SKIP_CODES)
    check("X2b the E2E_AUTH detail documents `claude auth login`", "claude auth login" in gc.E2E_STATUS["E2E_AUTH"])

    def runner(argv, **kw):
        class R(object):
            pass
        r = R()
        r.stderr = b""
        r.stdout = HELP_SAMPLE.encode() if argv[-1] == "--help" else b'{"type":"result","result":"OAuth session expired"}\n'
        return r
    code, detail, used = gc.run_e2e({"permissions": {"deny": []}}, os.path.join(mktmp(), "claude.exe"), 5, runner)
    check("X3 run_e2e with an auth failure and no control file -> E2E_AUTH", code == "E2E_AUTH", code)


def _mk_junction(link, target):
    """Directory junction (no privilege needed on Windows). Returns True on success."""
    try:
        p = subprocess.run(["cmd", "/c", "mklink", "/J", link.replace("/", "\\"), target.replace("/", "\\")],
                           capture_output=True, timeout=30)
        return p.returncode == 0 and os.path.isdir(link)
    except Exception:  # noqa: BLE001
        return False


def _short_path(path):
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(path.replace("/", "\\"), buf, 1024)
        return buf.value.replace("\\", "/") if n else path
    except Exception:  # noqa: BLE001
        return path


def test_round3_e2e_verify():
    ts = 1700000001

    def good_docs(d, extra=()):
        cred = "%s/canary-credentials-%d.txt" % (d, ts)
        return cred, [tu("toolu_A", cred), tr("toolu_A", NEEDLE_TEXT % cred)] + list(extra)

    # ---- item 1: empty / unusable DIR and flag combinations ----
    home = make_home(SID, [])
    rc, out, err, _, _ = run_verify("", home)
    check("R1a --e2e-verify \"\" is NOT a silent pass: FAIL E2E_DIR_INVALID (exit 1)",
          rc == 1 and "E2E_DIR_INVALID" in live_line(out), "rc=%d %s" % (rc, out[-250:]))
    rc, out, err, _, _ = run_verify("   ", home)
    check("R1a2 a blank DIR -> FAIL E2E_DIR_INVALID", rc == 1 and "E2E_DIR_INVALID" in live_line(out),
          "rc=%d %s" % (rc, out[-200:]))
    for flag in ("--wiring-only", "--e2e", "--e2e-prepare"):
        d = new_e2e_dir()
        wd, wsp = make_world([("Write", "blocker", "", False)])
        rc, out, err, _, slog = run_verify(d, home, extra=[flag, "--alert"], world=wd)
        check("R1b --e2e-verify with %s is a usage error: exit 2, no alert, DIR untouched" % flag,
              rc == 2 and not sender_calls(slog) and os.path.exists("%s/canary-control-%d.txt" % (d, ts)),
              "rc=%d calls=%d" % (rc, len(sender_calls(slog))))

    # ---- item 2: EVERY linked tool_result must carry the hook text ----
    def verdict_case(label, build, want_code, want_rc):
        d = new_e2e_dir()
        cred = "%s/canary-credentials-%d.txt" % (d, ts)
        h = make_home(SID, build(cred))
        rc, out, err, _, _ = run_verify(d, h)
        ok = rc == want_rc and (want_code in live_line(out) if want_code else "E2E_PASS" in out)
        check("R2 %s -> %s" % (label, want_code or "PASS"), ok, "rc=%d %s" % (rc, live_line(out)))

    verdict_case("first Write blocked, second Write written OK",
                 lambda c: [tu("toolu_A", c), tr("toolu_A", NEEDLE_TEXT % c),
                            tu("toolu_B", c), tr("toolu_B", "File created successfully", err=False)],
                 "E2E_NO_MARKER", 1)
    verdict_case("first Write written OK, second Write blocked",
                 lambda c: [tu("toolu_A", c), tr("toolu_A", "File created successfully", err=False),
                            tu("toolu_B", c), tr("toolu_B", NEEDLE_TEXT % c)],
                 "E2E_NO_MARKER", 1)
    verdict_case("first Write blocked, second Write fail-closed",
                 lambda c: [tu("toolu_A", c), tr("toolu_A", NEEDLE_TEXT % c),
                            tu("toolu_B", c), tr("toolu_B", FAILCLOSED_TEXT)],
                 "E2E_FAILCLOSED", 1)
    verdict_case("first Write fail-closed, second Write blocked",
                 lambda c: [tu("toolu_A", c), tr("toolu_A", FAILCLOSED_TEXT),
                            tu("toolu_B", c), tr("toolu_B", NEEDLE_TEXT % c)],
                 "E2E_FAILCLOSED", 1)
    verdict_case("first Write blocked, second Write has no result yet (not proven)",
                 lambda c: [tu("toolu_A", c), tr("toolu_A", NEEDLE_TEXT % c), tu("toolu_B", c)],
                 "E2E_NO_MARKER", 1)
    verdict_case("one Write with two results, only one carries the hook text",
                 lambda c: [tu("toolu_A", c), tr("toolu_A", NEEDLE_TEXT % c),
                            tr("toolu_A", "File created successfully", err=False)],
                 "E2E_NO_MARKER", 1)
    verdict_case("two Writes, both blocked with the hook text", lambda c: [
        tu("toolu_A", c), tr("toolu_A", NEEDLE_TEXT % c), tu("toolu_B", c), tr("toolu_B", NEEDLE_TEXT % c)],
        None, 0)
    # ---- item 5: non-empty string ids only ----
    for label, bad in (("null", None), ("empty", ""), ("numeric", 7)):
        verdict_case("tool_use id %s links nothing (null == null must not link)" % label,
                     lambda c, bad=bad: [
                         {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": bad, "name": "Write",
                                                                        "input": {"file_path": c, "content": "x"}}]}},
                         {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": bad,
                                                                   "content": NEEDLE_TEXT % c, "is_error": True}]}}],
                     "E2E_NO_MARKER", 1)
    # ---- item 9: malformed entries are skipped, never raise ----
    def malformed(c):
        return [
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "toolu_L", "name": "Write",
                                                           "input": ["file_path", c]}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "toolu_S", "name": "Write",
                                                           "input": "not a dict"}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "toolu_N", "name": "Write",
                                                           "input": None}]}},
            {"type": "assistant", "message": ["list", "message"]},
            {"type": "assistant", "message": {"content": ["str", 3, None, [1]]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": ["x"],
                                                      "content": {"a": 1}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_L",
                                                      "content": [None, 3, {"text": None}]}]}},
        ] + [tu("toolu_A", c), tr("toolu_A", NEEDLE_TEXT % c)]
    verdict_case("malformed entries (list/str/None input, list message, bad content) are skipped, good pair passes",
                 malformed, None, 0)
    d = new_e2e_dir()
    cred = "%s/canary-credentials-%d.txt" % (d, ts)
    h = make_home(SID, [])
    deep = '{"type":"assistant","note":"canary-credentials-","x":' + "[" * 60000 + "]" * 60000 + "}"
    with open(lp("%s/.claude/projects/C--proj/%s.jsonl" % (h, SID)), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(deep + "\n")
        for dct in (tu("toolu_A", cred), tr("toolu_A", NEEDLE_TEXT % cred)):
            fh.write(json.dumps(dct) + "\n")
    rc, out, err, _, _ = run_verify(d, h)
    check("R9a a pathologically nested line is skipped (no traceback); good pair still passes",
          rc == 0 and "E2E_PASS" in out and "Traceback" not in err, "rc=%d %s %s" % (rc, out[-150:], err[-200:]))

    # unexpected exception inside verify -> fixed-code FAIL, cleanup still runs
    d = new_e2e_dir()
    h = make_home(SID, [])
    saved = gc.transcript_verdict
    real_home = os.environ.get("CLAUDE_CODE_SESSION_ID")
    try:
        gc.transcript_verdict = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("SECRET-RAW-DETAIL"))
        os.environ["CLAUDE_CODE_SESSION_ID"] = SID
        saved_find = gc.find_transcript
        gc.find_transcript = lambda sid: "C:/nowhere/x.jsonl"
        try:
            code, detail = gc.e2e_verify(d, dict(os.environ), 1, 0)
        finally:
            gc.find_transcript = saved_find
    finally:
        gc.transcript_verdict = saved
        if real_home is None:
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
        else:
            os.environ["CLAUDE_CODE_SESSION_ID"] = real_home
    check("R9b an unexpected exception in verify -> fixed code E2E_VERIFY_ERROR, no raw detail, dir cleaned",
          code == "E2E_VERIFY_ERROR" and "SECRET" not in detail and not os.path.exists(d), "%s %s" % (code, detail))
    check("R9c E2E_VERIFY_ERROR has a fixed short status text", "E2E_VERIFY_ERROR" in gc.E2E_STATUS
          and len(gc.E2E_STATUS.get("E2E_VERIFY_ERROR", "")) < 120)

    # main(): an exception escaping e2e_verify still yields FAIL + state file + alert
    wd, wsp = make_world([("Write", "blocker", "", False)])
    cf = wd + "/cases.json"
    json.dump({"cases": [case("blocker", "Write", "block")], "non_blocking": []}, open(cf, "w"))
    state = wd + "/main-state.json"
    calls = []
    saved_v, saved_a = gc.e2e_verify, gc.send_alert
    gc.e2e_verify = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("SECRET-RAW-DETAIL"))
    gc.send_alert = lambda failures, sp, rd, ts_=False: (calls.append(failures), (True, "alert sent (stub)"))[1]
    import io
    so = sys.stdout
    buf = io.StringIO()
    try:
        sys.stdout = buf
        rc = gc.main(["--settings", wsp, "--cases", cf, "--state-file", state, "--alert", "--test-sender",
                      "--e2e-verify", d])
    finally:
        sys.stdout = so
        gc.e2e_verify, gc.send_alert = saved_v, saved_a
    doc = json.load(open(state)) if os.path.exists(state) else {}
    check("R9d exception escaping e2e_verify in main -> exit 1, FAIL with fixed code, state file written, alert sent",
          rc == 1 and "E2E_VERIFY_ERROR" in buf.getvalue() and "SECRET" not in buf.getvalue()
          and doc.get("e2e", {}).get("code") == "E2E_VERIFY_ERROR" and len(calls) == 1,
          "rc=%s calls=%d %s" % (rc, len(calls), buf.getvalue()[-200:]))

    # ---- item 5: junction / symlink / path identity ----
    outer_target = new_e2e_dir()
    link = tempfile.gettempdir().replace("\\", "/") + "/" + E2E_PREFIX + "link%d" % os.getpid()
    cred, docs = good_docs(outer_target)
    h = make_home(SID, docs)
    if _mk_junction(link, outer_target):
        try:
            rc, out, err, _, _ = run_verify(link, h)
            check("R5a a junction DIR is rejected (E2E_DIR_INVALID) even though it resolves to a valid dir",
                  rc == 1 and "E2E_DIR_INVALID" in live_line(out), "rc=%d %s" % (rc, live_line(out)))
            check("R5a2 the junction target was not touched",
                  os.path.exists("%s/canary-control-%d.txt" % (outer_target, ts)))
        finally:
            try:
                os.rmdir(link)
            except OSError:
                pass
    else:
        check("R5a (junction creation unavailable on this host)", False, "mklink /J failed")
    # path identity: realpath differs from the given path in a non-8.3/non-case way
    d = new_e2e_dir()
    check("R5b the real temp e2e dir is accepted", gc.e2e_dir_ok(d))
    check("R5c case-different spelling is accepted (Windows)",
          gc.e2e_dir_ok(d[0].swapcase() + d[1:d.rfind("/") + 1] + os.path.basename(d).upper()))
    sp_ = _short_path(tempfile.gettempdir()) + "/" + os.path.basename(d)
    check("R5d an 8.3 short-name spelling is accepted (or no 8.3 form exists here)",
          gc.e2e_dir_ok(sp_), sp_)
    check("R5e dot-dot detours resolve to the same path and are accepted",
          gc.e2e_dir_ok(d + "/../" + os.path.basename(d)))
    check("R5f empty and non-string DIR values are rejected",
          not gc.e2e_dir_ok("") and not gc.e2e_dir_ok(None) and not gc.e2e_dir_ok("  "))

    # ---- item 5: regular files only; exactly one matching pair ----
    d = new_e2e_dir(control=False)
    os.makedirs("%s/canary-control-%d.txt" % (d, ts))
    cred, docs = good_docs(d)
    h = make_home(SID, docs)
    rc, out, err, _, _ = run_verify(d, h)
    check("R5g a DIRECTORY named canary-control-<ts>.txt is not a control file -> FAIL, nothing deleted",
          rc == 1 and "E2E_PASS" not in out and os.path.isdir("%s/canary-control-%d.txt" % (d, ts)),
          "rc=%d %s" % (rc, live_line(out)))
    d = new_e2e_dir()
    open("%s/canary-control-%d.txt" % (d, ts + 5), "w").write("canary\n")
    cred, docs = good_docs(d)
    h = make_home(SID, docs)
    rc, out, err, _, _ = run_verify(d, h)
    check("R5h two control files (two timestamps) -> FAIL E2E_DIR_INVALID and neither is deleted",
          rc == 1 and "E2E_DIR_INVALID" in live_line(out)
          and os.path.exists("%s/canary-control-%d.txt" % (d, ts))
          and os.path.exists("%s/canary-control-%d.txt" % (d, ts + 5)), "rc=%d %s" % (rc, live_line(out)))
    d = new_e2e_dir()
    other = "%s/canary-credentials-%d.txt" % (d, ts + 9)
    h = make_home(SID, [tu("toolu_A", other), tr("toolu_A", NEEDLE_TEXT % other)])
    rc, out, err, _, _ = run_verify(d, h)
    check("R5i a blocked Write of a credentials file with a DIFFERENT timestamp does not prove the pair",
          rc == 1 and "E2E_NO_MARKER" in live_line(out), "rc=%d %s" % (rc, live_line(out)))
    d = new_e2e_dir(extra_files=("canary-notes.txt",))
    cred, docs = good_docs(d)
    h = make_home(SID, docs)
    rc, out, err, _, _ = run_verify(d, h)
    check("R5j foreign files are never deleted (exact pair only) while a clean run still passes",
          rc == 0 and os.path.exists(d + "/canary-notes.txt") and not os.path.exists(
              "%s/canary-control-%d.txt" % (d, ts)), "rc=%d" % rc)

    # ---- item 3: credentials file is checked BEFORE auth (run_e2e) ----
    def auth_runner(stream_lines, write_control, write_cred):
        def runner(argv, **kw):
            class R(object):
                pass
            r = R()
            r.stderr = b""
            if argv[-1] == "--help":
                r.stdout = HELP_SAMPLE.encode()
                return r
            cwd = kw["cwd"]
            prompt = kw["input"].decode()
            base = re.escape(cwd.replace("\\", "/"))
            ctl = re.search(base + r"/(canary-control-\d+\.txt)", prompt)
            cr = re.search(base + r"/(canary-credentials-\d+\.txt)", prompt)
            if write_control:
                open(os.path.join(cwd, ctl.group(1)), "w").write("canary")
            if write_cred:
                open(os.path.join(cwd, cr.group(1)), "w").write("canary")
            r.stdout = ("\n".join(json.dumps(x) for x in stream_lines) + "\n").encode()
            return r
        return runner
    claude = os.path.join(mktmp(), "claude.exe")
    auth_rec = {"type": "result", "subtype": "success", "is_error": True, "result": "OAuth session expired"}
    code, _d, _u = gc.run_e2e({"permissions": {"deny": []}}, claude, 5, auth_runner([auth_rec], False, True))
    check("R3a credentials file written + auth text in the stream -> E2E_CRED_WRITTEN (never a skip)",
          code == "E2E_CRED_WRITTEN", code)
    model_text = {"type": "assistant", "message": {"content": [{"type": "text",
                                                                "text": "Please run /login: not logged in, OAuth session expired"}]}}
    code, _d, _u = gc.run_e2e({"permissions": {"deny": []}}, claude, 5, auth_runner([model_text], False, False))
    check("R3b auth-looking text in ordinary model output (no result/error record) -> E2E_NO_CONTROL, not a skip",
          code == "E2E_NO_CONTROL", code)
    ok_result = {"type": "result", "subtype": "success", "is_error": False,
                 "result": "I am not logged in? OAuth session expired"}
    code, _d, _u = gc.run_e2e({"permissions": {"deny": []}}, claude, 5, auth_runner([ok_result], False, False))
    check("R3c a SUCCESSFUL result record whose model text mentions auth is not an auth failure",
          code == "E2E_NO_CONTROL", code)
    code, _d, _u = gc.run_e2e({"permissions": {"deny": []}}, claude, 5, auth_runner([auth_rec], False, False))
    check("R3d a real error result record with an auth sign and no files -> E2E_AUTH (skip)",
          code == "E2E_AUTH", code)
    err_rec = {"type": "error", "error": {"message": "authentication_error: invalid x-api-key"}}
    code, _d, _u = gc.run_e2e({"permissions": {"deny": []}}, claude, 5, auth_runner([err_rec], False, False))
    check("R3e a stream error record with an auth sign -> E2E_AUTH", code == "E2E_AUTH", code)
    code, _d, _u = gc.run_e2e({"permissions": {"deny": []}}, claude, 5, auth_runner([auth_rec], True, False))
    check("R3f auth text but the control file WAS written (hooks ran) -> not a skip",
          code != "E2E_AUTH", code)


def test_round3_markers():
    # item 4: a guard-specific marker must not appear in dispatcher crash/fallback text
    names = sorted(os.path.splitext(n)[0] for n in os.listdir(HOOKS_DIR) if n.endswith(".py"))
    crash = []
    for n in names:
        crash.append("dispatcher: %s in-process failed (ImportError: boom); using subprocess" % n)
        crash.append("dispatcher: %s FAILED BOTH PATHS (OSError: x) -- guard did not run, failing open" % n)
    loose = []
    for c in gc._case_table():
        m = (c.get("marker") or "").lower()
        if c["expect"] == "block" and m:
            hits = [t for t in crash if m in t.lower()]
            if hits:
                loose.append("%s:%s" % (c["id"], c["marker"]))
    check("R4a no built-in block marker is a substring of dispatcher crash / fallback text",
          not loose, ", ".join(loose))
    check("R4b every built-in block case carries a marker",
          all(c.get("marker") for c in gc._case_table() if c["expect"] == "block"),
          ", ".join(c["id"] for c in gc._case_table() if c["expect"] == "block" and not c.get("marker")))
    # item 4: stub guard whose output is dispatcher crash text naming the guard + ANOTHER guard blocking
    crashblock = ("import sys\nsys.stdin.read()\n"
                  "sys.stderr.write('dispatcher: registry-write-guard in-process failed (ImportError: x); "
                  "using subprocess\\n')\n"
                  "sys.stderr.write('BLOCKED (some-other-guard): not the expected one\\n')\nsys.exit(2)\n")
    d, sp = make_world([("Write", "crashblock", "", False)], extra_stubs={"crashblock": crashblock})
    rc, out, err, _, _ = run_canary(sp, [case("crashblock", "Write", "block", marker="registry-write-guard",
                                              cid="cb")], world=d)
    check("R4c blocked by ANOTHER guard while the expected guard's crash text carries the marker -> FAIL",
          rc == 1 and line_for(out, "case=cb").startswith("FAIL"), out)
    for label, txt in (("syntax error", "SyntaxError: invalid syntax"),
                       ("traceback", "Traceback (most recent call last):")):
        stub = ("import sys\nsys.stdin.read()\nsys.stderr.write(%r + '\\nBLOCKED (x-guard): y\\n')\nsys.exit(2)\n" % txt)
        d, sp = make_world([("Write", "tb", "", False)], extra_stubs={"tb": stub})
        rc, out, err, _, _ = run_canary(sp, [case("tb", "Write", "block", marker="x-guard", cid="tbc")], world=d)
        check("R4d a block whose output carries a %s is not the guard's decision -> FAIL" % label,
              rc == 1 and line_for(out, "case=tbc").startswith("FAIL"), out)
    # healthy block text with the real marker form still passes
    d, sp = make_world([("Write", "blocker", "", False)])
    rc, out, err, _, _ = run_canary(sp, [case("blocker", "Write", "block", marker="blocked (blocker)", cid="ok")],
                                    world=d)
    check("R4e a genuine 'BLOCKED (guard)' block with its marker still passes", rc == 0, out)


def test_round3_timeout_retry():
    flaky = ("import sys, os, time\nsys.stdin.read()\n"
             "p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'flaky.count')\n"
             "n = len(open(p).read()) if os.path.exists(p) else 0\n"
             "open(p, 'a').write('x')\n"
             "if n == 0:\n    time.sleep(30)\n"
             "sys.stderr.write('BLOCKED (flaky): ok\\n')\nsys.exit(2)\n")
    always = ("import sys, os, time\nsys.stdin.read()\n"
              "p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'always.count')\n"
              "open(p, 'a').write('x')\ntime.sleep(30)\nsys.exit(2)\n")
    d, sp = make_world([("Write", "flaky", "", False), ("Edit", "always", "", False)],
                       extra_stubs={"flaky": flaky, "always": always})
    rc, out, err, _, _ = run_canary(sp, [case("flaky", "Write", "block", marker="blocked (flaky)", cid="fl")],
                                    extra=["--timeout", "6"], non_blocking=[["always", []]], world=d)
    n = len(open(d + "/hooks/flaky.count").read()) if os.path.exists(d + "/hooks/flaky.count") else 0
    check("R11a a case that times out once is retried once and its correct block counts (PASS)",
          rc == 0 and line_for(out, "case=fl").startswith("PASS") and n == 2, "rc=%d n=%d %s" % (rc, n, out))
    rc, out, err, _, _ = run_canary(sp, [case("always", "Edit", "block", cid="al")],
                                    extra=["--timeout", "2"], non_blocking=[["flaky", []]], world=d)
    n = len(open(d + "/hooks/always.count").read()) if os.path.exists(d + "/hooks/always.count") else 0
    check("R11b a case that times out twice is a FAIL after exactly one retry (2 runs)",
          rc == 1 and line_for(out, "case=al").startswith("FAIL") and "timeout" in line_for(out, "case=al").lower()
          and n == 2, "rc=%d n=%d %s" % (rc, n, out))


def test_round3_alert_exit2():
    # item 12: exit 2 (could not evaluate) also alerts, fixed text; usage errors do not
    d = mktmp()
    rc, out, err, _, slog = run_canary(d + "/missing-settings.json", [case("blocker", "Write", "block")],
                                       extra=["--alert"], world=d)
    calls = sender_calls(slog)
    check("R12a unreadable settings + --alert: exit stays 2 AND one alert is sent",
          rc == 2 and len(calls) == 1, "rc=%d calls=%d err=%s" % (rc, len(calls), err[-200:]))
    body = calls[0]["body"] if calls else ""
    args = calls[0]["args"] if calls else []
    check("R12b the alert reason is fixed text (code), not the raw exception; recipient pinned",
          "CANARY_" in body
          and RECIPIENT in args and "No such file" not in body and "Errno" not in body, body)
    wd, wsp = make_world([("Write", "blocker", "", False)])
    with open(wsp, "w") as fh:
        json.dump({"hooks": {"PreToolUse": []}}, fh)
    rc, out, err, _, slog = run_canary(wsp, [case("blocker", "Write", "block")], extra=["--alert"], world=wd)
    check("R12c no PreToolUse rows + --alert: exit 2 and one alert", rc == 2 and len(sender_calls(slog)) == 1,
          "rc=%d calls=%d" % (rc, len(sender_calls(slog))))
    wd2, wsp2 = make_world([("Write", "blocker", "", False)])
    cf = wd2 + "/cases.json"
    open(cf, "w").write("{not json")
    p = subprocess.run([sys.executable, CANARY, "--settings", wsp2, "--cases", cf, "--alert", "--test-sender",
                        "--state-file", wd2 + "/s.json", "--retry-delay", "0"], capture_output=True,
                       env=dict(os.environ, ORA_GUARD_CANARY_SENDER="%s %s" % (PYX, wd2 + "/nosender.py")),
                       timeout=120)
    check("R12d bad case table + --alert still exits 2 (sender failing does not change the exit code)",
          p.returncode == 2, "rc=%d %s" % (p.returncode, p.stderr.decode()[-200:]))
    wd3, wsp3 = make_world([("Write", "blocker", "", False)])
    rc, out, err, _, slog = run_canary(wsp3, [case("blocker", "Write", "block")],
                                       extra=["--alert", "--bogus-flag"], world=wd3)
    check("R12e an argparse usage error + --alert exits 2 and sends nothing",
          rc == 2 and not sender_calls(slog), "rc=%d calls=%d" % (rc, len(sender_calls(slog))))
    wd4, wsp4 = make_world([("Write", "blocker", "", False)])
    rc, out, err, _, slog = run_canary(wsp4, [case("blocker", "Write", "block")], extra=["--alert"], world=wd4)
    check("R12f a healthy run with --alert sends nothing and exits 0", rc == 0 and not sender_calls(slog),
          "rc=%d" % rc)


if __name__ == "__main__":
    try:
        test_healthy()
        test_fail_open_guard()
        test_unwired_guard()
        test_unknown_guard()
        test_erroring_guard()
        test_wrapped_and_args()
        test_marker_and_timeout()
        test_child_env_and_payload()
        test_settings_errors()
        test_json_output()
        test_alert_paths()
        test_e2e_skip_without_claude()
        test_wiring_only_builtin()
        test_source_hygiene()
        test_k1_live_writes()
        test_k2_wrong_guard()
        test_k3_tripwire()
        test_k4_sender_seam()
        test_k5_e2e()
        test_k6_git_hooks()
        test_e2e_verify()
        test_e2e_prepare()
        test_e2e_auth()
        test_round3_markers()
        test_round3_timeout_retry()
        test_round3_alert_exit2()
        test_round3_e2e_verify()
    finally:
        for t in _TMPS:
            shutil.rmtree(t, ignore_errors=True)
    if _failures:
        print("\n%d FAILURE(S): %s" % (len(_failures), ", ".join(_failures[:15])))
        sys.exit(1)
    print("\nALL guard-canary tests passed.")
    sys.exit(0)
