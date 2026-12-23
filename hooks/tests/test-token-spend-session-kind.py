#!/usr/bin/env python3
"""A scheduled/headless session can never SPEND an override token, whoever wrote it.

Run: python test-token-spend-session-kind.py   (exit 0 = pass)

override-mint-guard.py matches text on the WRITE side and lists what it cannot see (a
prepared directory copied onto hooks/sessions/<id>, a path split across `cd`, ...). These
tests start from "the token is already on disk" and assert the READ side refuses it: in
override_tokens.token_grants itself, and through ten of its consumers run as real processes.
Not run here: mcp-delete-guard (its own suite covers a scheduled session's token), and
ascii-only-guard, eos-review-gate and worktree-isolation-guard, which call token_grants too.

Isolated: tokens (ORA_OVERRIDE_SESSIONS_DIR) and session records (ORA_SESSION_STORE_DIRS)
live in one temp dir; no real token or session record is read or written.
Stdlib only. ASCII-only.
"""
import contextlib
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HOOKS)
LIB = os.path.join(HOOKS, "lib")
LIVE = "aaaaaaaa-1111-2222-3333-444444444444"    # attended Desktop session
SCHED = "cccccccc-1111-2222-3333-444444444444"   # scheduled firing
NOREC = "dddddddd-1111-2222-3333-444444444444"   # no session record
DESKTOP, CLI, SDK = "claude-desktop", "cli", "sdk-cli"
FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:600]))
    if not cond:
        FAILS.append(name)


ROOT = tempfile.mkdtemp(prefix="tsk-")
SESS = os.path.join(ROOT, "sessions")
STORE = os.path.join(ROOT, "store")
os.makedirs(STORE)
for _n, _rec in (("local_a.json", {"cliSessionId": LIVE}),
                 ("local_s.json", {"cliSessionId": SCHED, "scheduledTaskId": "ora-test-task"})):
    with open(os.path.join(STORE, _n), "w", encoding="utf-8") as _fh:
        json.dump(_rec, _fh)


def env_for(entrypoint, sessions=SESS, **extra):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLAUDE_CODE_", "ORA_", "GIT_", "PYTHON"))}
    env.update({"ORA_OVERRIDE_SESSIONS_DIR": sessions, "ORA_SESSION_STORE_DIRS": STORE,
                "ORA_GUARD_TELEMETRY": "0", "CLAUDE_CODE_ENTRYPOINT": entrypoint})
    env.update(extra)
    return env


def mint(name, scope, sid, sessions=SESS, extra=""):
    d = os.path.join(sessions, sid, "overrides")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("scope: %s\nsession: %s\nreason: test\n%s" % (scope, sid, extra))
    return p


def load_lib():
    """A fresh override_tokens (fresh per-process memo)."""
    spec = importlib.util.spec_from_file_location("ot_under_test",
                                                  os.path.join(LIB, "override_tokens.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------------- the library
def grant(sid, entrypoint, single_use=False, classify=None, mod=None, scope="s", **kw):
    """(fields, stderr, token still on disk) for one token_grants call."""
    ot = mod or load_lib()
    tier = ot.Tier("t-kind", "s", 3600, single_use=single_use)
    p = mint(tier.name, scope, sid)
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(env_for(entrypoint))
    sk = sys.modules["session_kind"]
    real, err = sk.classify, io.StringIO()
    if classify is not None:
        sk.classify = classify
    try:
        with contextlib.redirect_stderr(err):
            got = ot.token_grants(sid, tier, **kw)
    finally:
        sk.classify = real
        os.environ.clear()
        os.environ.update(saved)
    return got, err.getvalue(), os.path.isfile(p)


def library_tests():
    sys.path.insert(0, LIB)
    import session_kind as sk  # noqa: F401 -- grant() patches this module

    for label, kw in (("multi-use", {}), ("single-use spend", {"single_use": True}),
                      ("single-use peek", {"single_use": True, "consume": False})):
        got, err, there = grant(SCHED, DESKTOP, **kw)
        check("scheduled record, %s -> refused" % label, got is None, got)
        check("scheduled record, %s -> the token is not burned" % label, there)
        got, err, there = grant(LIVE, DESKTOP, **kw)
        check("attended record, %s -> granted" % label, got is not None, err)
        check("attended record, %s -> consumed only by a spend" % label,
              there == (label != "single-use spend"))
        check("attended record, %s -> silent" % label, err == "", err)

    check("scheduled record wins over a cli entrypoint", grant(SCHED, CLI)[0] is None)
    check("headless sdk entrypoint -> refused", grant(NOREC, SDK)[0] is None)
    check("desktop with no readable record -> refused (fail closed)",
          grant(NOREC, DESKTOP)[0] is None)
    check("plain terminal (cli, no record) -> granted", grant(NOREC, CLI)[0] is not None)
    check("entrypoint unset (git hook at a bare shell) -> granted", grant(NOREC, "")[0] is not None)

    def verdict(kind):
        return lambda sid, *a, **k: (kind, None, "stub evidence")
    check("UNKNOWN under a desktop entrypoint -> refused (mcp-delete-guard's rule)",
          grant(LIVE, DESKTOP, classify=verdict("unknown"))[0] is None)
    check("UNKNOWN under cli -> granted",
          grant(LIVE, CLI, classify=verdict("unknown"))[0] is not None)
    check("an unrecognised verdict -> refused",
          grant(LIVE, CLI, classify=verdict("something-new"))[0] is None)

    def boom(sid, *a, **k):
        raise RuntimeError("broken")
    check("classify raising -> refused, not an exception",
          grant(LIVE, CLI, classify=boom)[0] is None)

    got, err, _ = grant(SCHED, DESKTOP)
    check("the refusal names the token, the reason and what to do",
          "t-kind" in err and "scheduledTaskId" in err and "new session" in err
          and err.count("\n") == 1, repr(err))

    # The scan can take 20 s: only a token that would otherwise grant may pay for it.
    calls = []

    def counting(sid, *a, **k):
        calls.append(sid)
        return "interactive", None, "stub"
    grant(LIVE, DESKTOP, classify=counting, scope="wrong-scope")
    check("an invalid token never starts a session scan", calls == [], calls)
    grant(LIVE, DESKTOP, classify=counting, extra_check=lambda f: False)
    check("a token failing extra_check never starts a session scan", calls == [], calls)
    ot = load_lib()
    grant(LIVE, DESKTOP, classify=counting, mod=ot)
    grant(LIVE, DESKTOP, classify=counting, mod=ot)
    check("one process scans once per session", calls == [LIVE], calls)
    grant(SCHED, DESKTOP, classify=counting, mod=ot)
    check("...and never reuses another session's verdict", calls == [LIVE, SCHED], calls)

    # mcp-delete-guard.py has a 30 s hook timeout and has already classified: it hands its
    # verdict over, so the scan is not paid for twice.
    calls[:] = []
    got = grant(LIVE, DESKTOP, classify=counting, kind="interactive")[0]
    check("a caller's verdict is used instead of a second scan", got is not None and calls == [],
          calls)
    check("a caller's SCHEDULED verdict refuses",
          grant(LIVE, DESKTOP, kind="scheduled")[0] is None)
    check("a caller's UNKNOWN verdict under desktop refuses",
          grant(LIVE, DESKTOP, kind="unknown")[0] is None)

    spec = importlib.util.spec_from_file_location(
        "mdg", os.path.join(HOOKS, "mcp-delete-guard.py"))
    mdg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mdg)
    seen = {}
    mdg.token_grants = lambda *a, **k: seen.update(k)
    mdg._token_ok(LIVE, "t:1", "interactive")
    check("mcp-delete-guard hands its verdict over", seen.get("kind") == "interactive", seen)

    def outlasts_ttl(sid, *a, **k):
        p = os.path.join(SESS, sid, "overrides", "t-kind")
        old = os.path.getmtime(p) - 7200
        os.utime(p, (old, old))
        return "interactive", None, "stub"
    check("a token that expires during the scan -> refused",
          grant(LIVE, DESKTOP, classify=outlasts_ttl)[0] is None)

    # A lib dir without session_kind.py (partial checkout) grants nothing.
    lone = os.path.join(ROOT, "lone")
    os.makedirs(lone)
    for n in ("override_tokens.py", "seam_gate.py"):
        shutil.copy(os.path.join(LIB, n), lone)
    mint("t-lone", "s", LIVE)
    p = subprocess.run([sys.executable, "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); import override_tokens as o; "
                        "print(o.token_grants(sys.argv[2], o.Tier('t-lone', 's', 3600)))",
                        lone, LIVE], capture_output=True, text=True, env=env_for(CLI))
    check("session_kind.py missing -> refused", p.stdout.strip() == "None", p.stdout + p.stderr)


# ----------------------------------------------------------------------- the consumers
def hook(script, tool, tool_input, cwd=None, **extra):
    """run(sid, sessions) -> (allowed, output) for a PreToolUse hook."""
    def run(sid, sessions):
        p = subprocess.run([sys.executable, os.path.join(HOOKS, script)],
                           input=json.dumps({"tool_name": tool, "tool_input": tool_input,
                                             "session_id": sid, "cwd": cwd or ROOT,
                                             "hook_event_name": "PreToolUse"}),
                           capture_output=True, text=True, timeout=90, cwd=cwd or ROOT,
                           env=env_for(DESKTOP, sessions, **extra))
        return p.returncode == 0 and '"deny"' not in p.stdout, p.stdout + p.stderr
    return run


def script(args, stdin=""):
    def run(sid, sessions):
        p = subprocess.run([sys.executable] + [sid if a == "{sid}" else a for a in args],
                           input=stdin, capture_output=True, text=True, timeout=90,
                           env=env_for(DESKTOP, sessions, CLAUDE_CODE_SESSION_ID=sid))
        return p.returncode == 0, p.stdout + p.stderr
    return run


def prepush(filename, func):
    """The pre-push gates read the session id from the environment: no hook payload."""
    return script(["-c",
                   "import importlib.util as u, os, sys\n"
                   "s = u.spec_from_file_location('g', sys.argv[1]); g = u.module_from_spec(s)\n"
                   "s.loader.exec_module(g)\n"
                   "sys.exit(0 if g.%s(os.environ['CLAUDE_CODE_SESSION_ID']) else 1)" % func,
                   os.path.join(HOOKS, filename)])


def consumer_tests():
    gov = os.path.join(ROOT, "gov")
    os.makedirs(os.path.join(gov, "hooks"))
    lint = os.path.join(ROOT, "lint")
    os.makedirs(lint)
    lintrc = os.path.join(lint, "eslint.config.js")
    with open(lintrc, "w") as fh:
        fh.write("module.exports = [];\n")
    repo = os.path.join(ROOT, "repo")
    os.makedirs(repo)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "core.hooksPath=" + os.path.join(ROOT, "nohooks")] + list(a),
                       cwd=repo, check=True, capture_output=True, env=clean)
    git("init", "-q")
    with open(os.path.join(repo, "a.txt"), "w") as fh:
        fh.write("one\n")
    git("add", "a.txt")
    git("commit", "-qm", "one")
    with open(os.path.join(repo, "a.txt"), "w") as fh:
        fh.write("two\n")

    edit = {"old_string": "a", "new_string": "b"}
    cases = [
        ("ora-autonomy-gate (peek)", "allow-website-deploy", "website-deploy", "",
         hook("ora-autonomy-gate.py", "Bash", {"command": "netlify deploy --prod"})),
        ("config-write-guard", "allow-config-write", "config-write", "",
         hook("config-write-guard.py", "Edit",
              dict(edit, file_path=os.path.join(gov, "hooks", "x.py")),
              ORA_CONFIG_GUARD_ROOT=gov)),
        ("lint-config-guard", "allow-lint-config-write", "lint-config-write", "",
         hook("lint-config-guard.py", "Edit", dict(edit, file_path=lintrc),
              ORA_LINT_CONFIG_GUARD_ROOT=lint)),
        ("workbook-write-guard", "allow-workbook-write", "workbook-write", "",
         hook("workbook-write-guard.py", "Write",
              {"file_path": os.path.join(ROOT, "Master Excel Company Wide -- Oxford.xlsx"),
               "content": "x"})),
        ("destructive-git-guard", "allow-destructive-git", "destructive-git", "",
         hook("destructive-git-guard.py", "Bash", {"command": "git reset --hard"}, cwd=repo)),
        ("env-persist-guard", "env-persist-override.txt", "env-persist", "",
         hook("env-persist-guard.py", "Bash",
              {"command": "setx ORA_OVERRIDE_SESSIONS_DIR C:/x"})),
        ("check_website_deploy.py", "allow-website-deploy", "website-deploy", "",
         script([os.path.join(LIB, "check_website_deploy.py"), "--session", "{sid}"])),
        ("check_external_send.py", "allow-external-send", "external-send",
         "recipients: a@example.com\n",
         script([os.path.join(LIB, "check_external_send.py"), "--session", "{sid}"],
                "a@example.com\n")),
        ("git-prepush-doctrine-gate", "allow-doctrine-drift", "doctrine-drift", "",
         prepush("git-prepush-doctrine-gate.py", "override_token")),
        ("git-prepush-hook-tests-gate", "allow-hook-test-failure", "hook-test-failure", "",
         prepush("git-prepush-hook-tests-gate.py", "override_token")),
    ]

    def one(i):
        _label, name, scope, extra, run = cases[i]
        sessions = os.path.join(ROOT, "sess-%d" % i)
        os.makedirs(sessions)
        bare = run(LIVE, sessions)
        for sid in (LIVE, SCHED):
            mint(name, scope, sid, sessions, extra)
        return bare, run(LIVE, sessions), run(SCHED, sessions)

    with ThreadPoolExecutor(4) as ex:
        for case, (bare, live, sched) in zip(cases, ex.map(one, range(len(cases)))):
            check(case[0] + ": no token -> blocked (control)", not bare[0], bare[1])
            check(case[0] + ": attended session + token -> allowed", live[0], live[1])
            check(case[0] + ": SCHEDULED session + token -> blocked", not sched[0], sched[1])


# ------------------------------------------------------------------ the CLI wrappers
def wrapper_tests():
    """Both wrappers run their validator with an environment ALLOWLIST. Without these two
    names a headless session looks like a plain terminal, and an attended one loses the
    fast path to its own session record."""
    need = ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_HOST_SESSION_ID")
    with open(os.path.join(HOOKS, "bin", "netlify-guard-global.js"), encoding="utf-8") as fh:
        js = re.search(r"VALIDATOR_ENV_ALLOWLIST = \[(.*?)\]", fh.read(), re.S).group(1)
    with open(os.path.join(REPO, "scheduled-tasks", "_shared", "send-via-outlook.ps1"),
              encoding="utf-8-sig") as fh:
        ps = re.search(r"\$checkEnvAllow = @\((.*?)\)", fh.read(), re.S).group(1)
    for v in need:
        check("netlify wrapper passes %s to the validator" % v, '"%s"' % v.lower() in js)
        check("send wrapper passes %s to the validator" % v, '"%s"' % v in ps)
    for seam in ("ORA_OVERRIDE_SESSIONS_DIR", "ORA_SESSION_STORE_DIRS"):
        check("neither wrapper passes the %s seam" % seam,
              seam.lower() not in js.lower() and seam not in ps)


def main():
    try:
        library_tests()
        consumer_tests()
        wrapper_tests()
    finally:
        shutil.rmtree(ROOT, ignore_errors=True)
    print("\n%s" % ("ALL PASS" if not FAILS else "%d FAILED: %s" % (len(FAILS), "; ".join(FAILS))))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
