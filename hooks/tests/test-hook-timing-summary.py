"""Tests for hooks/hook-timing-summary.py: the read-only report over
hooks/state/hook-timing.jsonl (written by hooks/hook-timer.py).

Plain runner (house convention): python hooks/tests/test-hook-timing-summary.py ; exit 0 = pass.
Stdlib only. ASCII-only. Windows (`python`).
"""
import hashlib
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HOOKS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARY = os.path.join(HOOKS_DIR, "hook-timing-summary.py")

_failures = []


def check(name, cond, detail=""):
    if cond:
        print("PASS " + name)
    else:
        print("FAIL " + name + ("  " + (detail if isinstance(detail, str)
                                        else repr(detail)) if detail else ""))
        _failures.append(name)


TMP = tempfile.mkdtemp(prefix="hook-timing-summary-test-")


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def summary(*args):
    p = subprocess.run([sys.executable, SUMMARY] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


try:
    now = time.time()
    log = os.path.join(TMP, "hook-timing.jsonl")
    lines = []

    def rec(hook, tool, ms, exit_=0, event="PreToolUse", args="", boot=None, ts=None):
        r = {"ts": ts if ts is not None else now - 60, "hook": hook, "args": args,
             "event": event, "tool_name": tool, "ms": ms, "exit": exit_}
        if boot is not None:
            r["boot_ms"] = boot
        return json.dumps(r)

    # 10 Edit runs of the dispatcher (ms 1..10), one block; 3 Bash runs of another hook
    for i in range(1, 11):
        lines.append(rec("pretooluse-dispatcher.py", "Edit", float(i), exit_=2 if i == 10 else 0,
                         args="", boot=40.0 if i in (3, 7) else None))
    for ms in (100.0, 200.0, 300.0):
        lines.append(rec("ora-autonomy-gate.py", "Bash", ms, args="--chain bash"))
    lines.append(rec("engineering-router.py", "", 5.0, event="UserPromptSubmit"))
    lines.append(rec("old-hook.py", "Edit", 9.0, ts=now - 10 * 3600))
    lines.append("{not json")
    lines.append("[1, 2]")
    lines.append(json.dumps({"ts": "x"}))
    with open(log, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(log + ".1", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(rec("rotated-hook.py", "Edit", 7.0) + "\n")
    before = sha(log), sha(log + ".1")

    rc, out, err = summary("--path", log, "--json")
    check("A1 --json exits 0", rc == 0, err)
    data = json.loads(out)
    groups = {(g["hook"], g["args"], g["tool_name"]): g for g in data["groups"]}
    g = groups.get(("pretooluse-dispatcher.py", "", "Edit"), {})
    check("A2 count / blocks / p50 / p95 / max (nearest-rank)",
          (g.get("fires"), g.get("blocks"), g.get("p50_ms"), g.get("p95_ms"), g.get("max_ms"))
          == (10, 1, 5.0, 10.0, 10.0), repr(g))
    check("A3 boot samples counted and boot p50 reported",
          g.get("boot_n") == 2 and g.get("boot_p50_ms") == 40.0, repr(g))
    check("A4 est_total = p50 + boot p50", g.get("est_total_ms") == 45.0, repr(g))
    g2 = groups.get(("ora-autonomy-gate.py", "--chain bash", "Bash"), {})
    check("A5 args split the group; p50 of 100/200/300 = 200",
          g2.get("fires") == 3 and g2.get("p50_ms") == 200.0 and g2.get("blocks") == 0, repr(g2))
    check("A6 a group with no boot samples uses the GLOBAL boot p50 for est_total",
          g2.get("boot_n") == 0 and g2.get("est_total_ms") == 240.0, repr(g2))
    check("A7 global boot p50 reported", data.get("boot_p50_ms") == 40.0 and data.get("boot_n") == 2,
          repr({k: data.get(k) for k in ("boot_p50_ms", "boot_n")}))
    check("A8 .1 rotation file is read (older generation)",
          ("rotated-hook.py", "", "Edit") in groups)
    check("A9 malformed / non-object / bad-ts lines counted, never fatal", data.get("malformed") == 3,
          data.get("malformed"))
    ev = {e["event"]: e for e in data["events"]}
    check("A10 per-event rollup present", "PreToolUse" in ev and "UserPromptSubmit" in ev
          and ev["PreToolUse"]["fires"] >= 14 and ev["PreToolUse"]["blocks"] == 1, repr(ev))
    check("A11 empty tool_name groups render as '-' key but stay in JSON as empty",
          ("engineering-router.py", "", "") in groups)

    rc, out, err = summary("--path", log, "--json", "--hours", "1")
    gh = {(x["hook"], x["args"], x["tool_name"]) for x in json.loads(out)["groups"]}
    check("B1 --hours drops older records", ("old-hook.py", "", "Edit") not in gh
          and ("ora-autonomy-gate.py", "--chain bash", "Bash") in gh, repr(gh))
    rc, out, err = summary("--path", log, "--hours", "banana")
    check("B2 bad --hours -> usage error exit 2", rc == 2, out + err)
    rc, out, err = summary("--path")
    check("B3 --path with no value -> exit 2", rc == 2, out + err)

    rc, out, err = summary("--path", log)
    check("C1 text report exits 0 and names the hooks", rc == 0 and "pretooluse-dispatcher.py" in out
          and "ora-autonomy-gate.py" in out and "p50" in out, out + err)
    check("C2 text report shows the malformed count", "malformed" in out, out)
    check("C3 text report carries no stack traces", "Traceback" not in out + err)

    rc, out, err = summary("--path", os.path.join(TMP, "missing.jsonl"))
    check("D1 missing log -> exit 0 and '(no records)'", rc == 0 and "no records" in out, out + err)
    empty = os.path.join(TMP, "empty.jsonl")
    open(empty, "w").close()
    rc, out, err = summary("--path", empty, "--json")
    d = json.loads(out)
    check("D2 empty log -> empty groups, no boot", rc == 0 and d["groups"] == []
          and d.get("boot_p50_ms") is None, out)

    check("E1 READ-ONLY: the log and its .1 are byte-identical after every run",
          before == (sha(log), sha(log + ".1")))
    check("E2 READ-ONLY: nothing created beside the log",
          sorted(os.listdir(TMP)) == ["empty.jsonl", "hook-timing.jsonl", "hook-timing.jsonl.1"],
          sorted(os.listdir(TMP)))
    # ---- F. wired hooks with zero records are named (e.g. os._exit(0) hooks are never timed) ----
    TMP2 = tempfile.mkdtemp(prefix="hook-timing-summary-test2-")
    try:
        cfg = os.path.join(TMP2, "settings.json")
        cmds = []
        for name in ("pretooluse-dispatcher", "agent-model-tier-warn", "ora-autonomy-gate"):
            cmds.append({"matcher": "x", "hooks": [{"type": "command", "command":
                         'python "C:/c/hooks/hook-timer.py" "C:/c/hooks/%s.py" --chain bash' % name}]})
        cmds.append({"matcher": "y", "hooks": [{"type": "command", "command": "bash -c true"}]})
        with open(cfg, "w") as fh:
            json.dump({"hooks": {"PreToolUse": cmds}}, fh)
        rc, out, err = summary("--path", log, "--settings", cfg)
        check("F1 text report names the wired hook with zero records",
              rc == 0 and "agent-model-tier-warn.py" in out and "zero records" in out.lower(), out + err)
        check("F2 hooks that have records are not named in the note",
              "NOTE" in out and "pretooluse-dispatcher.py" not in out.split("NOTE", 1)[1]
              and "ora-autonomy-gate.py" not in out.split("NOTE", 1)[1], out)
        check("F3 hook-timer.py itself is never reported", "hook-timer.py" not in out.split("NOTE", 1)[1])
        rc, out, err = summary("--path", log, "--settings", cfg, "--json")
        check("F4 --json carries zero_record_hooks", json.loads(out).get("zero_record_hooks")
              == ["agent-model-tier-warn.py"], out)
        rc, out, err = summary("--path", log, "--settings", os.path.join(TMP2, "nope.json"))
        check("F5 unreadable settings -> no note, exit 0", rc == 0 and "NOTE" not in out, out + err)
        check("F6 the shim docstring documents the os._exit(0) gap",
              "os._exit(0)" in open(os.path.join(HOOKS_DIR, "hook-timer.py")).read())
    finally:
        shutil.rmtree(TMP2, ignore_errors=True)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\nhook-timing-summary tests: %d failure(s)" % len(_failures))
sys.exit(1 if _failures else 0)
