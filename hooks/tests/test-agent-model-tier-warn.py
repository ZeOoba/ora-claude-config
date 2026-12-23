"""Tests for hooks/agent-model-tier-warn.py (warn-only PreToolUse on Agent).

Hard-tier subagent types must be dispatched with model >= Opus 5.6 pinned.
The hook WARNS (additionalContext, model-visible) and logs a telemetry hit; it
never blocks (exit 0, no permissionDecision) and fails open on any error.
Stdlib only. ASCII-only.
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import shutil
import subprocess
import sys
import tempfile

HOOKS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(HOOKS_DIR, "agent-model-tier-warn.py")
_failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + detail))
    if not cond:
        _failures.append(name)


def load():
    spec = importlib.util.spec_from_file_location("_amtw", HOOK)
    m = importlib.util.module_from_spec(spec)
    sys.modules["_amtw"] = m
    spec.loader.exec_module(m)
    return m


HARD = ["adversarial-reviewer", "security-auditor", "underwriting-checker",
        "psa-redline-checker", "site-qc-reviewer"]
OK_MODELS = ["opus", "claude-opus-5-6", "claude-opus-5.6", "claude-opus-5-7",
             "claude-opus-5-6[1m]", "claude-opus-6",
             "Opus", " claude-opus-5-6 ", "claude-opus-5-6-20261201"]
LOW_MODELS = ["fable", "Fable", "claude-fable-5-2", "claude-fable", "sonnet", "haiku", "claude-sonnet-5-5", "claude-haiku-5-5",
              "claude-opus-4-5", "claude-opus-4-1", "claude-opus-4-20250514",
              "claude-opus-5", "claude-opus-5-0", "claude-opus-5.4", "claude-opus-5-5", "claude-opus-5.5",
              "claude-sonnet-5-6", "garbage", "claude-opus-"]


def test_classifier():
    m = load()
    for x in OK_MODELS:
        check("C1 ok model %r" % x, m.model_ok(x), "")
    for x in LOW_MODELS:
        check("C2 low model %r" % x, not m.model_ok(x), "")
    for x in (None, "", 5, [], {}):
        check("C3 missing/non-string model %r not ok" % (x,), not m.model_ok(x))


def run(payload, env, raw=None):
    e = dict(os.environ)
    e.update(env)
    r = subprocess.run([sys.executable, HOOK], env=e, capture_output=True,
                       input=raw if raw is not None else json.dumps(payload).encode())
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def tele(path):
    if not os.path.isfile(path):
        return []
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def test_behaviour():
    root = tempfile.mkdtemp(prefix="amtw-")
    try:
        log = os.path.join(root, "t.jsonl")
        env = {"ORA_GUARD_TELEMETRY_PATH": log, "ORA_GUARD_TELEMETRY": "1"}

        def P(sub, model="__none__", tool="Agent"):
            ti = {"description": "d", "prompt": "SECRET deal terms"}
            if sub is not None:
                ti["subagent_type"] = sub
            if model != "__none__":
                ti["model"] = model
            return {"session_id": "s1", "tool_name": tool, "tool_input": ti}

        for sub in HARD:
            rc, out, _ = run(P(sub), env)
            j = json.loads(out) if out.strip() else {}
            hso = j.get("hookSpecificOutput", {})
            check("B1 %s without model warns" % sub,
                  rc == 0 and hso.get("hookEventName") == "PreToolUse"
                  and sub in hso.get("additionalContext", ""), out[:200])
            check("B2 %s warn never carries a permissionDecision" % sub,
                  "permissionDecision" not in hso and "decision" not in j)
        rc, out, _ = run(P("adversarial-reviewer", "sonnet"), env)
        check("B3 low model warns", rc == 0 and "additionalContext" in out)
        rc, out, _ = run(P("adversarial-reviewer", "claude-opus-5-6"), env)
        check("B4 pinned opus 5.6 silent", rc == 0 and out.strip() == "")
        rc, out, _ = run(P("adversarial-reviewer", "opus", tool="Task"), env)
        check("B5 Task alias with opus silent", rc == 0 and out.strip() == "")
        for sub in ("Explore", "general-purpose", "pr-review-toolkit:code-reviewer", None):
            rc, out, _ = run(P(sub), env)
            check("B6 non-hard-tier %r silent even without model" % sub,
                  rc == 0 and out.strip() == "")
        n = len(tele(log))
        check("B7 telemetry hits were logged (%d)" % n, n == 5 + 1, str(n))
        recs = tele(log)
        check("B8 records carry no payload text",
              all("SECRET" not in json.dumps(r) and "prompt" not in r for r in recs))
        check("B9 hit record names guard and exit 0",
              all(r["guard"].startswith("agent-model-tier-warn") and r["exit_code"] == 0
                  and r["chain"] == "pre" for r in recs), repr(recs[:1]))
        # Silent runs must not log.
        before = len(tele(log))
        run(P("adversarial-reviewer", "claude-opus-5-6"), env)
        run(P("Explore"), env)
        check("B10 no telemetry on silent runs", len(tele(log)) == before)
        # Fail open.
        for raw in (b"", b"not json", b"[1]", b"\xff\xfe", b'{"tool_input": 5}',
                    b'{"tool_name":"Agent","tool_input":null}',
                    b'{"tool_name":"Agent","tool_input":{"subagent_type":["x"]}}',
                    b'{"tool_name":"Agent","tool_input":{"subagent_type":"adversarial-reviewer","model":{"a":1}}}'):
            rc, out, _ = run(None, env, raw=raw)
            ok = rc == 0 and "permissionDecision" not in out
            if out.strip():
                json.loads(out)
            check("B11 garbage %r exit 0, never blocks" % raw[:30], ok)
        # Telemetry dir unwritable must not change the outcome.
        rc, out, _ = run(P("adversarial-reviewer"),
                         {"ORA_GUARD_TELEMETRY_PATH": os.path.join(root, "a?b*c", "x")})
        check("B12 telemetry failure still warns, exit 0", rc == 0 and "additionalContext" in out)
        rc, out, _ = run(P("adversarial-reviewer"), {"ORA_GUARD_TELEMETRY": "0",
                                                      "ORA_GUARD_TELEMETRY_PATH": log})
        check("B13 kill switch keeps warning", rc == 0 and "additionalContext" in out)
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    test_classifier()
    test_behaviour()
    print("\n%s" % ("FAILED: %d" % len(_failures) if _failures else "ALL PASS"))
    sys.exit(1 if _failures else 0)
