#!/usr/bin/env python3
"""hook-spawn-bench.py -- one-off benchmark of per-process hook cost (R41 hook item).

Answers: what does a hook SPAWN cost, and what does hooks/hook-timer.py add on top?

  python maintenance/hook-spawn-bench.py [--n 30] [--json]

Measures (wall clock around subprocess.run, p50 / p95 over N runs, interleaved):
  * floors:   `python -c pass`, `python -S -c pass`, `bash -c true`
  * the two kind="shell" rows of the wiring table (SessionStart cat, the Edit|Write
    inline sensitive-file blocker), run exactly as the harness would (outer `bash -c <command string>`)
  * a no-op hook and 2 real guards, DIRECT vs VIA THE SHIM, plus the shim overhead
    (shim p50 - direct p50, shim p95 - direct p95)

The shim runs log to a THROWAWAY temp file (real logging cost included, boot sampling at
the live default of 1 in 10). Writes nothing else; the temp dir is removed. Payloads are
benign Edit calls on a made-up path; the guards only inspect them.

Stdlib only. ASCII-only. Windows (`python`).
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
HOOKS = os.path.join(REPO, "hooks")
sys.path.insert(0, os.path.join(HOOKS, "lib"))
import settings_wiring as sw  # noqa: E402

PAYLOAD = json.dumps({
    "hook_event_name": "PreToolUse", "tool_name": "Edit", "session_id": "hook-spawn-bench",
    "cwd": "C:/bench-nonexistent",
    "tool_input": {"file_path": "C:/bench-nonexistent/notes.txt", "old_string": "a",
                   "new_string": "b"}}).encode("utf-8")


def pct(sorted_values, p):
    rank = max(1, int(math.ceil(p / 100.0 * len(sorted_values))))
    return sorted_values[min(rank, len(sorted_values)) - 1]


def timed(cmd, stdin, env=None, shell=False):
    t = time.perf_counter()
    subprocess.run(cmd, input=stdin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env=env, shell=shell)
    return (time.perf_counter() - t) * 1000.0


def stats(samples):
    s = sorted(samples)
    return {"n": len(s), "p50": round(pct(s, 50), 1), "p95": round(pct(s, 95), 1),
            "min": round(s[0], 1), "max": round(s[-1], 1)}


def bench(cases, n):
    """cases: {label: callable -> ms}. Interleaved so machine drift hits all equally."""
    samples = {k: [] for k in cases}
    for k, fn in cases.items():  # one warm-up each (disk cache), discarded
        fn()
    for _ in range(n):
        for k, fn in cases.items():
            samples[k].append(fn())
    return {k: stats(v) for k, v in samples.items()}


def main(argv):
    n = 30
    if "--n" in argv:
        n = int(argv[argv.index("--n") + 1])
    py = sys.executable
    table = sw.load_table(os.path.join(HOOKS, "wiring", "settings-wiring.toml"))
    shim = os.path.join(HOOKS, "hook-timer.py")
    tmp = tempfile.mkdtemp(prefix="hook-spawn-bench-")
    try:
        noop = os.path.join(tmp, "noop_hook.py")
        with open(noop, "w", encoding="ascii", newline="\n") as fh:
            fh.write("import sys\nsys.stdin.read()\n")
        env = dict(os.environ)
        for k in list(env):
            if k.startswith("ORA_HOOK_TIMING"):
                del env[k]
        env["ORA_HOOK_TIMING_PATH"] = os.path.join(tmp, "hook-timing-bench.jsonl")
        env["ORA_HOOK_TIMING_BOOT_EVERY"] = "10"
        env["ORA_GUARD_TELEMETRY"] = "0"
        bash = shutil.which("bash")
        cases = {
            "floor: python -c pass": lambda: timed([py, "-c", "pass"], b"", env),
            "floor: python -S -c pass": lambda: timed([py, "-S", "-c", "pass"], b"", env),
        }
        if bash:
            cases["floor: bash -c true"] = lambda: timed([bash, "-c", "true"], b"", env)
            for r in table["rows"]:
                if r["kind"] == "shell":
                    cmd = sw.row_command(table, r)
                    cases["shell row: " + r["id"]] = (
                        lambda c=cmd: timed([bash, "-c", c], PAYLOAD, env))
        guards = [("noop hook", noop)]
        for g in ("ascii-only-guard.py", "sensitive-file-guard.py", "winpath-guard.py"):
            if os.path.isfile(os.path.join(HOOKS, g)):
                guards.append((g, os.path.join(HOOKS, g)))
        for label, path in guards[:4]:
            cases["direct: " + label] = lambda p=path: timed([py, p], PAYLOAD, env)
            cases["shim:   " + label] = lambda p=path: timed([py, shim, p], PAYLOAD, env)
        res = bench(cases, n)
        overhead = {}
        for label, _ in guards[:4]:
            d, s = res["direct: " + label], res["shim:   " + label]
            overhead[label] = {"p50": round(s["p50"] - d["p50"], 1),
                               "p95": round(s["p95"] - d["p95"], 1)}
        logged = 0
        try:
            with open(env["ORA_HOOK_TIMING_PATH"], "r", encoding="utf-8") as fh:
                logged = sum(1 for _ in fh)
        except OSError:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if "--json" in argv:
        print(json.dumps({"n": n, "python": py, "results": res, "shim_overhead_ms": overhead,
                          "shim_records_logged": logged}, indent=2, sort_keys=True))
        return 0
    print("hook spawn bench: N=%d, python=%s" % (n, py))
    print("%-48s %8s %8s %8s %8s" % ("case", "p50 ms", "p95 ms", "min", "max"))
    for k, v in res.items():
        print("%-48s %8.1f %8.1f %8.1f %8.1f" % (k[:48], v["p50"], v["p95"], v["min"], v["max"]))
    print("")
    print("shim overhead (shim minus direct), ms:")
    for k, v in overhead.items():
        print("  %-30s p50 %+7.1f   p95 %+7.1f" % (k, v["p50"], v["p95"]))
    print("(%d shim runs logged to the throwaway file, which is now deleted)" % logged)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
