"""Tests for hooks/posttooluse-write-dispatcher.py (audit finding R38-8).

One process runs eos-plan-marker, commit-provenance-recorder and
memory-nag-correction instead of three. fleet-session-hook stays its own
ASYNC entry (folding it would make an async hook block every Edit/Write).

Load-bearing: per-tool equivalence. For every tool name, the set of hooks that
fires under the proposed settings (entry matchers + the dispatcher's internal
matchers) equals the set that fires under the FROZEN current block.
Stdlib only. ASCII-only.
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
DISP = os.path.join(HOOKS_DIR, "posttooluse-write-dispatcher.py")
PY = sys.executable
_failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + detail))
    if not cond:
        _failures.append(name)


def load():
    spec = importlib.util.spec_from_file_location("_wd", DISP)
    m = importlib.util.module_from_spec(spec)
    sys.modules["_wd"] = m
    spec.loader.exec_module(m)
    return m


DC = ("mcp__Desktop_Commander__write_file|mcp__Desktop_Commander__edit_block|"
      "mcp__plugin_desktop-commander_desktop-commander__write_file|"
      "mcp__plugin_desktop-commander_desktop-commander__edit_block")
WRITES = "Edit|Write|MultiEdit|" + DC
# FROZEN: the four separate entries currently in settings.json.
FROZEN = [
    ("Bash|Task|TaskCreate|TaskUpdate|Edit|Write|MultiEdit", "fleet-session-hook"),
    ("Write|Edit|Skill", "eos-plan-marker"),
    (WRITES, "commit-provenance-recorder"),
    (WRITES, "memory-nag-correction"),
]
FOLDED = {"eos-plan-marker", "commit-provenance-recorder", "memory-nag-correction"}
TOOLS = ["Bash", "Task", "TaskCreate", "TaskUpdate", "Edit", "Write", "MultiEdit",
         "Skill", "Read", "Grep", "NotebookEdit", "edit", "write", "WriteX", "XEdit",
         "mcp__Desktop_Commander__write_file", "mcp__Desktop_Commander__edit_block",
         "mcp__plugin_desktop-commander_desktop-commander__write_file",
         "mcp__plugin_desktop-commander_desktop-commander__edit_block",
         "mcp__Desktop_Commander__read_file", "mcp__Desktop_Commander__start_process",
         "mcp__scheduled-tasks__update_scheduled_task"]


def baseline(tool, d):
    return sorted(h for m, h in FROZEN if h in FOLDED and d.matcher_matches(m, tool))


def test_equivalence():
    d = load()
    for tool in TOOLS:
        got = sorted(h.name for h in d.POST_HOOKS if d.matcher_matches(h.matcher, tool))
        check("E1 %s fires the same folded hooks" % tool, got == baseline(tool, d),
              "want=%r got=%r" % (baseline(tool, d), got))
        outer = d.matcher_matches(d.DISPATCHER_MATCHER, tool)
        check("E2 union matcher agrees for %s" % tool, outer == bool(got))


def run(payload, env_extra, raw=None):
    env = dict(os.environ)
    env.update(env_extra)
    r = subprocess.run([PY, DISP], input=raw if raw is not None else json.dumps(payload).encode(),
                       capture_output=True, env=env)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def test_behaviour():
    root = tempfile.mkdtemp(prefix="wdisp-")
    try:
        sess = os.path.join(root, "s")
        env = {"EOS_SESSIONS_DIR": sess, "COMMIT_PROVENANCE_SESSIONS_DIR": sess,
               "ORA_GUARD_TELEMETRY_PATH": os.path.join(root, "t.jsonl")}
        # Edit of an ordinary file: provenance recorded, no marker, no stdout.
        rc, out, err = run({"session_id": "a", "tool_name": "Edit",
                            "tool_input": {"file_path": "C:/x/y.txt"}}, env)
        check("B1 Edit exits 0 silently", rc == 0 and out.strip() == "", repr((rc, out, err)))
        tf = os.path.join(sess, "a", "touched-files.txt")
        check("B2 provenance line written", os.path.isfile(tf) and "y.txt" in open(tf).read())
        check("B3 no plan marker for ordinary file",
              not os.path.exists(os.path.join(sess, "a", "plan-approved")))
        # Plan file Write: marker AND provenance.
        rc, out, _ = run({"session_id": "b", "tool_name": "Write",
                          "tool_input": {"file_path": "C:/r/docs/superpowers/plans/p.md"}}, env)
        check("B4 plan Write drops marker",
              os.path.isfile(os.path.join(sess, "b", "plan-approved")))
        check("B5 plan Write also records provenance",
              os.path.isfile(os.path.join(sess, "b", "touched-files.txt")))
        # Lane Skill: marker only, NO provenance (Skill not in that hook's matcher).
        rc, out, _ = run({"session_id": "c", "tool_name": "Skill",
                          "tool_input": {"skill": "build"}}, env)
        m = os.path.join(sess, "c", "plan-approved")
        check("B6 lane Skill drops lane marker", os.path.isfile(m) and open(m).read() == "lane:build")
        check("B7 Skill does not record provenance",
              not os.path.exists(os.path.join(sess, "c", "touched-files.txt")))
        # DC write_file uses `path`.
        run({"session_id": "d", "tool_name": "mcp__Desktop_Commander__write_file",
             "tool_input": {"path": "C:/x/z.txt"}}, env)
        check("B8 Desktop Commander path recorded",
              "z.txt" in open(os.path.join(sess, "d", "touched-files.txt")).read())
        # Unmatched tool: nothing at all.
        run({"session_id": "e", "tool_name": "Read", "tool_input": {"file_path": "C:/q"}}, env)
        check("B9 Read touches nothing", not os.path.exists(os.path.join(sess, "e")))
        # memory-nag: oversize MEMORY.md write emits additionalContext (single JSON object).
        mem = os.path.join(root, "MEMORY.md")
        with open(mem, "w") as fh:
            fh.write("x" * 30000)
        rc, out, _ = run({"session_id": "f", "tool_name": "Edit",
                          "tool_input": {"file_path": mem}}, dict(env, ORA_MEMORY_INDEX=mem))
        try:
            j = json.loads(out)
            ok = "additionalContext" in j["hookSpecificOutput"]
        except Exception:
            ok = False
        check("B10 memory nag emits valid additionalContext JSON", rc == 0 and ok, out[:200])
        check("B10b provenance still recorded alongside nag",
              os.path.isfile(os.path.join(sess, "f", "touched-files.txt")))
        # Fail-open on garbage.
        for raw in (b"", b"not json", b"[1,2]", b"\xff\xfe"):
            rc, out, _ = run(None, env, raw=raw)
            check("B11 garbage %r exits 0 with no stdout" % raw, rc == 0 and out.strip() == "")
        # Isolation: a broken hook must not stop the others.
        d = load()
        orig = d._base._load
        def boom(name):
            if name == "eos-plan-marker":
                raise RuntimeError("boom")
            return orig(name)
        d._base._load = boom
        d._base._run_subprocess = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
        os.environ["COMMIT_PROVENANCE_SESSIONS_DIR"] = sess
        raw = json.dumps({"session_id": "g", "tool_name": "Edit",
                          "tool_input": {"file_path": "C:/x/g.txt"}}).encode()
        rc, out, err, path = d._base.run_hook(next(h for h in d.POST_HOOKS if h.name == 'eos-plan-marker'), raw, json.loads(raw))
        check("I1 broken hook fails open", rc == 0 and path == "failopen", repr((rc, path)))
        rc, out, err, path = d._base.run_hook(next(h for h in d.POST_HOOKS if h.name == 'commit-provenance-recorder'), raw, json.loads(raw))
        check("I2 sibling hook still runs in-process", path == "inprocess" and rc == 0, path)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_settings():
    d = load()
    p = os.path.join(os.path.dirname(HOOKS_DIR), "settings.json")
    if not os.path.isfile(p):
        print("SKIP S1 no settings.json")
        return
    s = json.load(open(p, encoding="utf-8"))
    post = s["hooks"]["PostToolUse"]
    cmds = [h["command"] for e in post for h in e["hooks"]]
    check("S1 exactly one write-dispatcher entry",
          sum("posttooluse-write-dispatcher.py" in c for c in cmds) == 1)
    for n in FOLDED:
        check("S2 %s no longer registered directly" % n, not any(n + ".py" in c for c in cmds))
    fl = [(e, h) for e in post for h in e["hooks"] if "fleet-session-hook.py" in h["command"]]
    check("S3 fleet-session-hook stays, async", len(fl) == 1 and fl[0][1].get("async") is True)
    e = [e for e in post if any("posttooluse-write-dispatcher.py" in h["command"] for h in e["hooks"])][0]
    check("S4 entry matcher == DISPATCHER_MATCHER", e["matcher"] == d.DISPATCHER_MATCHER)
    check("S5 entry synchronous", not any(h.get("async") for h in e["hooks"]))


def _scratch_hooks(root, skip=()):
    """Copy the dispatcher, its base, the three hooks, lib/ and the probe they read
    into a scratch hooks dir, so a test can break one piece safely."""
    h = os.path.join(root, "hooks")
    os.makedirs(h)
    for n in ("posttooluse-write-dispatcher.py", "posttooluse-dispatcher.py",
              "eos-plan-marker.py", "commit-provenance-recorder.py",
              "memory-nag-correction.py"):
        if n not in skip:
            shutil.copy(os.path.join(HOOKS_DIR, n), os.path.join(h, n))
    shutil.copytree(os.path.join(HOOKS_DIR, "lib"), os.path.join(h, "lib"))
    return h


def _run_scratch(h, payload, sess, raw=None):
    env = dict(os.environ, EOS_SESSIONS_DIR=sess, COMMIT_PROVENANCE_SESSIONS_DIR=sess,
               ORA_GUARD_TELEMETRY="0")
    r = subprocess.run([PY, os.path.join(h, "posttooluse-write-dispatcher.py")], env=env,
                       capture_output=True,
                       input=raw if raw is not None else json.dumps(payload).encode())
    return r.returncode


def test_review_findings():
    d = load()
    check("R1 recorder runs FIRST (security-guard half)",
          d.POST_HOOKS[0].name == "commit-provenance-recorder")
    root = tempfile.mkdtemp(prefix="wdisp2-")
    try:
        pl = {"session_id": "z", "tool_name": "Edit", "tool_input": {"file_path": "C:/x/q.txt"}}
        # C3b: base dispatcher missing -> still exit 0, hooks still run (subprocess).
        h = _scratch_hooks(os.path.join(root, "a"), skip=("posttooluse-dispatcher.py",))
        sess = os.path.join(root, "a", "s")
        rc = _run_scratch(h, pl, sess)
        check("R2 missing base: exit 0", rc == 0, str(rc))
        check("R3 missing base: recorder still ran",
              os.path.isfile(os.path.join(sess, "z", "touched-files.txt")))
        # ... and a SYNTAX-broken base.
        h = _scratch_hooks(os.path.join(root, "b"))
        open(os.path.join(h, "posttooluse-dispatcher.py"), "w").write("def (:\n")
        sess = os.path.join(root, "b", "s")
        check("R4 syntax-broken base: exit 0", _run_scratch(h, pl, sess) == 0)
        check("R5 syntax-broken base: recorder still ran",
              os.path.isfile(os.path.join(sess, "z", "touched-files.txt")))
        # Partially broken base: lacks PostHook / matcher_matches / main.
        for tag, strip in (("noposthook", "PostHook"), ("nomatcher", "matcher_matches"),
                           ("nomain", "main")):
            h = _scratch_hooks(os.path.join(root, tag))
            base = open(os.path.join(h, "posttooluse-dispatcher.py"), encoding="utf-8").read()
            if strip == "PostHook":
                base = base.replace("class PostHook(object):", "class _NotPostHook(object):")
            elif strip == "matcher_matches":
                base = base.replace("def matcher_matches(", "def _nm(")
            else:
                base = base.replace("def main():", "def _nomain():").replace(
                    'if __name__ == "__main__":', "if False:")
            open(os.path.join(h, "posttooluse-dispatcher.py"), "w", encoding="utf-8").write(base)
            sess = os.path.join(root, tag, "s")
            rc = _run_scratch(h, pl, sess)
            check("R9 base without %s: exit 0" % strip, rc == 0, str(rc))
            check("R10 base without %s: recorder still ran" % strip,
                  os.path.isfile(os.path.join(sess, "z", "touched-files.txt")))
        # Base drift: PostHook constructor needs an extra arg; main raises; main sys.exit(2)s.
        for tag in ("ctor", "reorder", "mainraise", "mainexit"):
            h = _scratch_hooks(os.path.join(root, tag))
            bp = os.path.join(h, "posttooluse-dispatcher.py")
            base = open(bp, encoding="utf-8").read()
            if tag == "reorder":
                base = base.replace("def __init__(self, name, matcher, kind, prefilter=None):\n        self.name = name\n        self.matcher = matcher",
                                    "def __init__(self, name, kind, matcher, prefilter=None):\n        self.name = name\n        self.matcher = matcher")
                base = base.replace("PostHook(\"eos-gate-sentinel\", \"Bash\", \"module\")", "PostHook(\"eos-gate-sentinel\", \"module\", \"Bash\")")
                base = base.replace("PostHook(\"catch-up-main\", \"Bash\", \"catchup\"", "PostHook(\"catch-up-main\", \"catchup\", \"Bash\"")
            elif tag == "ctor":
                base = base.replace("def __init__(self, name, matcher, kind, prefilter=None):",
                                    "def __init__(self, name, matcher, kind, prefilter):")
            else:
                inj = ("    raise RuntimeError('x')\n" if tag == "mainraise"
                       else "    sys.exit(2)\n")
                base = base.replace('    """Always returns 0. PostToolUse hooks here never block."""\n',
                                    '    """x"""\n' + inj, 1)
            open(bp, "w", encoding="utf-8").write(base)
            sess = os.path.join(root, tag, "s")
            rc = _run_scratch(h, pl, sess)
            check("R11 base drift %s: exit 0" % tag, rc == 0, str(rc))
            check("R12 base drift %s: recorder still ran" % tag,
                  os.path.isfile(os.path.join(sess, "z", "touched-files.txt")))
        # C2b: a hook that sys.exit()s at import must not starve the others.
        h = _scratch_hooks(os.path.join(root, "c"))
        src = open(os.path.join(h, "memory-nag-correction.py"), encoding="utf-8").read()
        open(os.path.join(h, "memory-nag-correction.py"), "w", encoding="utf-8").write(
            "import sys\nsys.exit(0)\n" + src)
        sess = os.path.join(root, "c", "s")
        rc = _run_scratch(h, {"session_id": "y", "tool_name": "Write",
                              "tool_input": {"file_path": "C:/r/docs/superpowers/plans/p.md"}}, sess)
        check("R6 import-time sys.exit: exit 0", rc == 0)
        check("R7 import-time sys.exit: later hook (plan marker) still ran",
              os.path.isfile(os.path.join(sess, "y", "plan-approved")))
        # C4: non-ASCII path recorded as the REAL path (raw UTF-8 bytes).
        h = _scratch_hooks(os.path.join(root, "d"))
        sess = os.path.join(root, "d", "s")
        raw = json.dumps({"session_id": "u", "tool_name": "Edit",
                          "tool_input": {"file_path": "C:/x/\u00e9t\u00e9.txt"}},
                         ensure_ascii=False).encode("utf-8")
        _run_scratch(h, None, sess, raw=raw)
        got = open(os.path.join(sess, "u", "touched-files.txt"), encoding="utf-8").read()
        check("R8 non-ASCII path recorded intact", "\u00e9t\u00e9" in got, repr(got))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_renderer():
    """The wiring table (hooks/wiring/settings-wiring.toml) is the source of truth for
    settings.json. The proposal must be EXACTLY what the table renders."""
    repo = os.path.dirname(HOOKS_DIR)
    prop = os.path.join(repo, "settings.json")
    if not os.path.isfile(prop):
        print("SKIP Q proposal absent")
        return
    p = subprocess.run([PY, os.path.join(repo, "maintenance", "render-settings-wiring.py"),
                        "--check", "--settings", prop], cwd=repo, capture_output=True)
    check("Q1 table renders the proposal exactly (check mode exit 0)", p.returncode == 0,
          p.stdout.decode("utf-8", "replace")[-300:])
    d = load()
    s = json.load(open(prop, encoding="utf-8-sig"))
    e = [e for e in s["hooks"]["PostToolUse"]
         if any("posttooluse-write-dispatcher" in h["command"] for h in e["hooks"])]
    check("Q2 one entry, matcher == DISPATCHER_MATCHER",
          len(e) == 1 and e[0]["matcher"] == d.DISPATCHER_MATCHER)


if __name__ == "__main__":
    test_equivalence()
    test_behaviour()
    test_settings()
    test_review_findings()
    test_renderer()
    print("\n%s" % ("FAILED: %d" % len(_failures) if _failures else "ALL PASS"))
    sys.exit(1 if _failures else 0)
