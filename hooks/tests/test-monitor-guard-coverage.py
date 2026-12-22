"""Claude Code's native Monitor tool is guarded exactly like Bash.

THE GAP (2026-12-22): Monitor runs `tool_input.command` in Git Bash, and PreToolUse hooks fire
for it (proven on 2.1.356: exit 2 stops the command), but no matcher named it and no guard
recognised it. So a send, a deploy, a confidential `curl -d`, a `git reset --hard`, a config
write or an override-token mint passed unseen when it was run through Monitor. Its other form,
`ws: {url, protocols}`, opens an outbound WebSocket and so can carry a deal name off the PC.

  M1  routing: the tracked settings.json AND the wiring table send Monitor to every guard Bash
      reaches, each exactly once, under the same --chain.
  M2  parity: every Bash case in guard-canary's table gives the same verdict, from the same
      guard, as a Monitor call -- through the chain settings.json routes Monitor to, and through
      --chain bash directly (which shows recognition, not only routing).
  M3  the git guards the canary cannot cover: worktree-isolation, eos-review (the latter never
      filtered on the tool name, so its case pins that and was already green before the fix).
  M4  recognition and dialect: Monitor is bash, never PowerShell; also when tool_call_paths
      cannot load (degraded mode keeps the native bash tools).
  M5  the ws form is scanned for deal names; a clean socket passes.
  M6  malformed Monitor input fails closed in the two fail-closed guards.
  M7  an MCP tool that merely has "monitor" in its name is not a shell.

Every confidential term here is guard-canary's synthetic fixture. No command is ever executed:
each guard only judges the text. Run: python test-monitor-guard-coverage.py (exit 0 = all pass).
Stdlib only. ASCII-only. Windows (`python`).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HOOKS)
DISPATCHER = os.path.join(HOOKS, "pretooluse-dispatcher.py")
sys.path.insert(0, os.path.join(HOOKS, "lib"))
FAILS = []


def check(name, ok, detail=""):
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  -- " + str(detail)[-300:]))
    if not ok:
        FAILS.append(name)


def load(name, sub=""):
    path = os.path.join(HOOKS, sub, name + ".py")
    spec = importlib.util.spec_from_file_location("_mg_" + name.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


canary = load("guard-canary")
chains = load("pretooluse-dispatcher").CHAINS
fix = canary.Fixtures()
with open(os.path.join(REPO, "settings.json"), encoding="utf-8-sig") as fh:
    SETTINGS = json.load(fh)
with open(os.path.join(HOOKS, "wiring", "settings-wiring.toml"), "rb") as fh:
    TABLE = tomllib.load(fh)


def expand(key):
    guard, args = key
    if guard != "pretooluse-dispatcher":
        return [guard]
    return list(chains[args[args.index("--chain") + 1] if "--chain" in args else "editwrite"])


def settings_keys(tool):
    return [r["key"] for r in canary.pretooluse_rows(SETTINGS)
            if canary.matcher_matches(r["matcher"], tool)]


def table_keys(tool):
    out = []
    for row in TABLE["row"]:
        if row["event"] != "PreToolUse" or row["kind"] != "py":
            continue
        matcher = re.sub(r"@\{(\w+)\}", lambda m: TABLE["matchers"][m.group(1)], row["matcher"])
        if canary.matcher_matches(matcher, tool):
            out.append((row["script"][:-3], tuple(row.get("args", "").split())))
    return out


def run(script, args, tool, tin, env=None, cwd=None, raw=None):
    """(rc, stderr) of one hook script in THIS checkout. Every run gets the synthetic roster: with
    no roster file (CI, a fresh clone) confidentiality-guard fails closed and masks the others."""
    env = dict(canary.ENV_SEAMS, **(env or {}))
    payload = {"session_id": "monitor-guard-test", "tool_name": tool, "tool_input": fix.subst(tin),
               "cwd": fix.subst(cwd or "{TMP}"), "hook_event_name": "PreToolUse"}
    p = subprocess.run([sys.executable, os.path.join(HOOKS, script + ".py")] + list(args),
                       input=(raw or json.dumps(payload)).encode("utf-8"), capture_output=True,
                       env=canary.child_env(fix, env), cwd=payload["cwd"], timeout=120)
    return p.returncode, p.stderr.decode("utf-8", "replace")


def run_routed(tool, tin, **kw):
    """The verdict of every row settings.json routes `tool` to: a block if any row blocks."""
    rc, err = 0, ""
    for script, args in settings_keys(tool):
        r, e = run(script, args, tool, tin, **kw)
        rc, err = (2 if r == 2 else rc), err + e
    return rc, err


def pmap(fn, items):
    with ThreadPoolExecutor(max_workers=4) as ex:
        return list(ex.map(fn, items))


# ---------------------------------------------------------------------------------- M1
for label, keys in (("settings.json", settings_keys), ("wiring table", table_keys)):
    bash = [g for k in keys("Bash") for g in expand(k)]
    mon = [g for k in keys("Monitor") for g in expand(k)]
    check("M1 %s: Bash itself reaches its guards (control)" % label, len(bash) > 10, bash)
    check("M1 %s: Monitor reaches every guard Bash reaches" % label,
          set(bash) <= set(mon), "missing=%s" % sorted(set(bash) - set(mon)))
    check("M1 %s: Monitor runs no guard twice" % label,
          bool(mon) and len(mon) == len(set(mon)), sorted({g for g in mon if mon.count(g) > 1}))

# ---------------------------------------------------------------------------------- M2
for ph in ("{TMP}", "{REPO}", "{ROSTER}"):
    fix.value(ph)          # build shared fixtures before the threads start
CASES = [c for c in canary._case_table() if c["tool"] == "Bash"]
check("M2 the canary table still holds the Bash cases", len(CASES) >= 10, len(CASES))


def parity(case):
    kw = {"env": case.get("env"), "cwd": case.get("cwd")}
    return (case,
            run("pretooluse-dispatcher", ["--chain", "bash"], "Bash", case["input"], **kw),
            run("pretooluse-dispatcher", ["--chain", "bash"], "Monitor", case["input"], **kw),
            run_routed("Monitor", case["input"], **kw))


for case, control, direct, routed in pmap(parity, CASES):
    want = 2 if case["expect"] == "block" else 0
    marker = case.get("marker", "")
    for label, (rc, err) in (("Bash control", control), ("Monitor via --chain bash", direct),
                             ("Monitor via settings.json", routed)):
        check("M2 %s: %s -> %s" % (case["id"], label, case["expect"]),
              rc == want and marker in err.lower(), "rc=%s err=%r" % (rc, err[-200:]))

# ---------------------------------------------------------------------------------- M3
shared = fix.value("{TMP}") + "/shared"
os.makedirs(shared + "/hooks")
GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
for argv in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t.t"],
             ["config", "user.name", "t"], ["commit", "-q", "--allow-empty", "-m", "seed"]):
    subprocess.run(["git"] + argv, cwd=shared, env=GIT_ENV, capture_output=True)
with open(shared + "/hooks/zz.py", "w") as fh:
    fh.write("x = 1\n")
subprocess.run(["git", "add", "hooks/zz.py"], cwd=shared, env=GIT_ENV, capture_output=True)
COMMIT = {"command": "git commit -m 'change a hook'"}
for guard, env in (("worktree-isolation-guard", {"WORKTREE_ISOLATION_SHARED_ROOTS": shared}),
                   ("eos-review-gate", None)):
    for tool in ("Bash", "Monitor"):
        rc, err = run(guard, [], tool, COMMIT, env=env, cwd=shared)
        check("M3 %s blocks a hooks/ commit run through %s" % (guard, tool), rc == 2,
              "rc=%s err=%r" % (rc, err[-200:]))

# ---------------------------------------------------------------------------------- M4
import git_commit_parse  # noqa: E402
import tool_call_paths as tcp  # noqa: E402

check("M4 is_shell_tool(Monitor)", tcp.is_shell_tool("Monitor"))
check("M4 is_git_shell_tool(Monitor)", tcp.is_git_shell_tool("Monitor"))
check("M4 a Monitor shape is in SHAPES", any(s.tool_name == "Monitor" for s in tcp.SHAPES))
check("M4 git_commit_parse reads Monitor as bash only",
      git_commit_parse.shell_dialects("Monitor") == ("bash",))
check("M4 env-persist-guard reads Monitor as bash only",
      load("env-persist-guard")._dialects("Monitor") == ("bash",))
wig = load("worktree-isolation-guard")
for cmd in ("cd /c/x && git commit -m a", "X=/c/x; git -C $X commit -m a", "git commit -m 'a`nb'"):
    check("M4 worktree-isolation reads %r the same for Bash and Monitor" % cmd,
          wig.commit_sites(cmd, "C:/w", "Bash") == wig.commit_sites(cmd, "C:/w", "Monitor"))
RECOGNISERS = [g for g in chains["bash"] if hasattr(load(g), "_is_shell_tool")]
check("M4 the guards with their own recogniser were found", len(RECOGNISERS) >= 9, RECOGNISERS)
saved = sys.modules["tool_call_paths"]
for degraded in (False, True):
    sys.modules["tool_call_paths"] = None if degraded else saved  # None makes the import fail
    for g in RECOGNISERS:
        check("M4 %s recognises Monitor%s" % (g, " with tool_call_paths broken" if degraded else ""),
              load(g)._is_shell_tool("Monitor"))
sys.modules["tool_call_paths"] = saved

# ---------------------------------------------------------------------------------- M5
TERM = canary.SYNTH_TERM
SLUG, QUOTED = TERM.lower().replace(" ", "-"), TERM.replace(" ", "%20")
with open(fix.value("{TMP}") + "/notes.txt", "w") as fh:
    fh.write("Notes on %s.\n" % TERM)
WS = [
    ("query string", {"ws": {"url": "wss://example.com/s?q=" + QUOTED}}, 2),
    ("double-encoded query", {"ws": {"url": "wss://example.com/s?q=" + QUOTED.replace("%", "%25")}}, 2),
    ("path slug", {"ws": {"url": "wss://example.com/%s/feed" % SLUG}}, 2),
    ("subprotocol", {"ws": {"url": "wss://example.com/s", "protocols": ["v1", SLUG]}}, 2),
    ("beside a harmless command", {"command": "echo ok", "ws": {"url": "wss://example.com/" + SLUG}}, 2),
    ("a bare-string ws", {"ws": "wss://example.com/" + SLUG}, 2),
    ("a bad ws type", {"ws": 7}, 2),
    ("a bad url type", {"ws": {"url": 7}}, 2),
    ("a harmless socket beside an egress command",
     {"command": "curl https://example.com -d '%s'" % TERM, "ws": {"url": "wss://example.com/s"}}, 2),
    ("a clean socket beside a command that uploads a file naming the deal",
     {"command": "gh pr comment 1 -F notes.txt", "ws": {"url": "wss://example.com/s"}}, 2),
    ("an empty ws beside the same upload", {"command": "gh pr comment 1 -F notes.txt", "ws": ""}, 2),
    ("the same upload with ws null", {"command": "gh pr comment 1 -F notes.txt", "ws": None}, 2),
    ("a bad protocol type", {"ws": {"url": "wss://example.com/s", "protocols": [7]}}, 2),
    ("a clean socket", {"ws": {"url": "wss://events.example.com/stream", "protocols": ["v1"]}}, 0),
    ("ws null, clean command", {"command": "tail -f app.log", "ws": None}, 0),
    ("a local command that names the deal", {"command": "grep '%s' notes.txt" % TERM}, 0),
]
for (name, tin, want), (rc, err) in zip(WS, pmap(
        lambda w: run_routed("Monitor", dict(w[1], description="d", timeout_ms=5000),
                             env=canary.ENV_SEAMS), WS)):
    check("M5 ws %s -> %s" % (name, "block" if want else "pass"),
          rc == want and (not want or "blocked (confidentiality" in err.lower()),
          "rc=%s err=%r" % (rc, err[-200:]))
    check("M5 ws %s: the message never echoes the term" % name, TERM.lower() not in err.lower())

# ---------------------------------------------------------------------------------- M6
for guard in ("confidentiality-guard", "ora-autonomy-gate"):
    for name, tin in (("a non-object input", ["x"]), ("a non-string command", {"command": ["ls"]})):
        rc, err = run(guard, [], "Monitor", tin, env=canary.ENV_SEAMS)
        check("M6 %s fails closed on %s" % (guard, name), rc == 2, "rc=%s err=%r" % (rc, err[-200:]))

# ---------------------------------------------------------------------------------- M7
for name in ("mcp__ccd_pr__set_monitor", "mcp__x__Monitor", "monitor"):
    check("M7 %s is not a shell tool" % name, not tcp.is_shell_tool(name)
          and not load("workbook-write-guard")._is_shell_tool(name)
          and not load("ora-autonomy-gate")._is_shell_tool(name)
          and not load("confidentiality-guard").is_shell_tool(name))

fix.cleanup()
print("\n%d failure(s)" % len(FAILS))
if FAILS:  # the CI gate shows stderr, so name the failures there too
    sys.stderr.write("FAILED: " + "; ".join(FAILS)[:3000] + "\n")
sys.exit(1 if FAILS else 0)
