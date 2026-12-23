"""Standalone test for hooks/destructive-git-guard.py.

WHAT IT ENFORCES (2026-09-22, /insights remediation): a Bash command that would
DISCARD uncommitted work -- `git checkout -- <p>`, `git checkout .`, `checkout -f`,
`git restore <p>` (worktree), `git switch -f/--discard-changes`, `git reset --hard`,
`git clean -f` -- is BLOCKED when it would actually lose something. A stray
`git checkout --` silently reverted reviewed correctness fixes in a live session.

Every check drives BOTH the script and the dispatcher's in-process path (the C1 lesson
from test-worktree-isolation-guard.py: a guard that `return`s 2 instead of
sys.exit(2) prints BLOCKED and allows).
"""
import json, os, subprocess, sys, tempfile, shutil, time
import private_temp  # noqa: F401  (removes this run's temp files on exit)

# Token tests need a session kind that may spend one. Without this, a run from a Desktop session
# has no record for the made-up session ids below, and every token is refused (fail closed).
os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
os.environ["ORA_SESSION_STORE_DIRS"] = os.path.join(tempfile.gettempdir(), "ora-no-session-store")

for _v in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
           "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
    os.environ.pop(_v, None)

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(HOOKS, "destructive-git-guard.py")
DISPATCHER = os.path.join(HOOKS, "pretooluse-dispatcher.py")
PY = sys.executable
FAILS = []


def git(repo, *a):
    subprocess.run(("git",) + a, cwd=repo, check=True, capture_output=True)


def make_repo():
    d = tempfile.mkdtemp(prefix="dgg-")
    git(d, "init", "-q")
    git(d, "config", "user.email", "t@t")
    git(d, "config", "user.name", "t")
    git(d, "config", "core.autocrlf", "false")
    for n in ("a.txt", "b.txt"):
        with open(os.path.join(d, n), "w") as f:
            f.write("v1\n")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    return d


def dirty(d, name="a.txt"):
    with open(os.path.join(d, name), "w") as f:
        f.write("v2\n")


def untracked(d, name="new.txt"):
    with open(os.path.join(d, name), "w") as f:
        f.write("x\n")


def run(cmd, cwd, via="script", session="dgg-test-session", env=None):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd},
                          "cwd": cwd, "session_id": session})
    if via == "script":
        argv = [PY, GUARD]
    else:
        # The dispatcher's IN-PROCESS path for this one guard -- the path on which a
        # `return 2` (instead of sys.exit(2)) is silently discarded.
        argv = [PY, "-c", (
            "import sys, importlib.util as u; s=u.spec_from_file_location('d', %r); "
            "m=u.module_from_spec(s); s.loader.exec_module(m); "
            "rc,o,e,mode=m.run_guard('destructive-git-guard', sys.stdin.buffer.read()); "
            "sys.stderr.write(e+'|mode='+mode); sys.exit(rc)") % DISPATCHER]
    r = subprocess.run(argv, input=payload.encode(), capture_output=True, cwd=cwd,
                       env=env or dict(os.environ), timeout=60)
    err = r.stderr.decode("utf-8", "replace")
    if via == "dispatcher" and "|mode=inprocess" not in err:
        FAILS.append("dispatcher did not run guard in-process: " + err[-200:])
    return r.returncode, err


def check(name, cmd, cwd, expect_block, vias=("script",), env=None):
    for via in vias:
        rc, err = run(cmd, cwd, via, env=env)
        blocked = rc == 2 and "destructive-git-guard" in err
        if blocked != expect_block:
            FAILS.append("%s [%s]: expected %s, rc=%s err=%s" % (
                name, via, "BLOCK" if expect_block else "ALLOW", rc, err[-300:]))


# --- probe timeouts (Gabriel 2026-12-13: a destructive command whose git check times out is
# BLOCKED with a retry message; every other "no information" case still allows).
class _SlowGit(object):
    """Stands in for the guard's `subprocess` module. A git call `slow(argv)` selects raises
    TimeoutExpired, as the real one does at GIT_TIMEOUT; `cost` seconds are added to a fake
    clock per call (8 for a timed-out one), so budgets are tested without waiting."""
    TimeoutExpired = subprocess.TimeoutExpired
    PIPE, DEVNULL, STDOUT = subprocess.PIPE, subprocess.DEVNULL, subprocess.STDOUT

    def __init__(self, slow, cost=0.0, exc=None):
        self.slow, self.cost, self.exc = slow, cost, exc
        self.now, self.calls = 1000.0, []

    def _gate(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        if self.slow(argv):
            self.now += 8
            raise self.exc or subprocess.TimeoutExpired(argv, 8)
        self.now += self.cost

    def run(self, argv, **kw):
        self._gate(argv)
        return subprocess.run(argv, **kw)

    def Popen(self, argv, **kw):
        self._gate(argv)
        self.last = subprocess.Popen(argv, **kw)
        return self.last

    def monotonic(self):
        return self.now


def run_slow(cmd, cwd, slow, tool="Bash", cost=0.0, exc=None, tweak=None, env=None):
    """(rc, stderr, shim): the guard's main() in this process over a simulated slow git."""
    import importlib.util, io
    spec = importlib.util.spec_from_file_location("dgg_slow", GUARD)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    shim = _SlowGit(slow, cost, exc)
    m.subprocess = shim
    m.time = shim
    if tweak:
        tweak(m)
    saved, old_env = (sys.stdin, sys.stderr), dict(os.environ)
    sys.stdin = io.StringIO(json.dumps({"tool_name": tool, "tool_input": {"command": cmd},
                                        "cwd": cwd, "session_id": "dgg-test-session"}))
    sys.stderr = err = io.StringIO()
    os.environ.update(env or {})
    try:
        rc = m.main() or 0
    except SystemExit as e:
        rc = e.code or 0
    finally:
        sys.stdin, sys.stderr = saved
        os.environ.clear()
        os.environ.update(old_env)
    return rc, err.getvalue(), shim


def slow_check(name, cmd, cwd, expect, slow=lambda argv: True, **kw):
    """expect: 'timeout' (blocked BECAUSE the check timed out), 'block' (affirmative
    evidence) or 'allow'."""
    rc, err, shim = run_slow(cmd, cwd, slow, **kw)
    got = "allow" if rc == 0 else ("timeout" if "timed out" in err else "block")
    if got != expect:
        FAILS.append("slow git: %s: expected %s, got %s rc=%s err=%s" % (
            name, expect, got, rc, err[-300:]))
    if got == "timeout":
        for want in ("retry", "allow-destructive-git", "destructive-git-guard"):
            if want not in err.lower():
                FAILS.append("slow git: %s: message lacks %r: %s" % (name, want, err))
        if "would DISCARD" in err:
            FAILS.append("slow git: %s: message claims a loss nobody saw" % name)
    return shim


def _is(*words):
    return lambda argv: any(w in argv for w in words)


DESTRUCTIVE_FORMS = (
    "git checkout -- a.txt", "git checkout .", "git checkout a.txt", "git checkout '*.txt'",
    "git checkout ':(glob)*.txt'", "git checkout HEAD a.txt", "git checkout HEAD -- a.txt",
    "git checkout -f", "git checkout --force main", "git checkout -fb x",
    "git checkout --pathspec-from-file=l.txt", "git --icase-pathspecs checkout A.TXT",
    "export GIT_ICASE_PATHSPECS=1; git checkout A.TXT",
    "git restore a.txt", "git restore --source HEAD a.txt", "git restore --staged --worktree a.txt",
    "git restore --pathspec-from-file=l.txt", "git switch -f main",
    "git switch --discard-changes main", "git reset --hard", "git reset --hard HEAD",
    "git clean -f", "git clean -fd", "git clean -fdx",
    "export GIT_GLOB_PATHSPECS=1; git clean -fd",
)
HARMLESS_FORMS = (
    "git status", "git log --grep=reset", "git commit -m 'checkout --'", "git diff",
    "git checkout -b feat/x", "git checkout main", "git checkout feat/other",
    "git switch main", "git switch -c x", "git restore --staged a.txt", "git reset",
    "git reset --soft HEAD", "git reset a.txt", "git clean -n", "git clean -nfd",
    "git stash push -m reset", "git fetch; git pull", "git merge main", "git merge --abort",
    "git rebase main", "git cherry-pick HEAD", "git revert HEAD", "echo 'git reset --hard'",
)


def timeout_checks():
    d = make_repo()
    git(d, "branch", "-M", "main")
    try:
        # Nothing is dirty: only the timeout can be the reason for a block.
        for cmd in DESTRUCTIVE_FORMS:
            slow_check(cmd, cmd, d, "timeout")
            slow_check("[PowerShell] " + cmd, cmd, d, "timeout", tool="PowerShell")
        for cmd in HARMLESS_FORMS:
            slow_check(cmd, cmd, d, "allow")
            slow_check("[PowerShell] " + cmd, cmd, d, "allow", tool="PowerShell")
        slow_check("timeout after harmless segments", "git status && git pull && git reset --hard",
                   d, "timeout")
        # A finished check still decides: clean -> allow, evidence -> the ordinary block.
        slow_check("fast, clean", "git reset --hard", d, "allow", slow=lambda a: False)
        # Only the "is it a ref?" probe is slow: both readings have nothing to lose -> allow.
        ref = _is("rev-parse")
        slow_check("slow ref probe, clean paths", "git checkout HEAD b.txt", d, "allow", slow=ref)
        slow_check("slow ref probe, exclude magic", "git checkout HEAD ':!b.txt'", d, "timeout",
                   slow=ref)
        dirty(d)
        slow_check("fast, dirty", "git reset --hard", d, "block", slow=lambda a: False)
        slow_check("slow ref probe, other file dirty", "git checkout HEAD b.txt", d, "allow",
                   slow=ref)
        slow_check("slow ref probe, dirty path", "git checkout HEAD a.txt", d, "timeout", slow=ref)
        git(d, "add", "a.txt")
        slow_check("slow ref probe, staged-only dirty path", "git checkout HEAD a.txt", d,
                   "timeout", slow=ref)
        slow_check("slow second ref probe", "git checkout HEAD a.txt", d, "timeout",
                   slow=lambda a: any("^{tree}" in x for x in a))
        slow_check("evidence before a timeout", "git reset --hard && git clean -f", d, "block",
                   slow=_is("clean"))
        git(d, "reset", "-q", "--hard")

        # "No such file" must really mean nothing is overwritten (REFUTE 2026-12-13).
        # D1: a FILE now sits where the tracked directory was; the checkout replaces it.
        os.makedirs(os.path.join(d, "sub", "deep"))
        dirty(d, os.path.join("sub", "deep", "c.txt"))
        git(d, "add", "sub")
        git(d, "commit", "-qm", "sub")
        shutil.rmtree(os.path.join(d, "sub"))
        slow_check("path gone with its folder", "git checkout sub/deep/c.txt", d, "allow")
        untracked(d, "sub")
        slow_check("file in place of a tracked folder", "git checkout sub/deep/c.txt", d,
                   "timeout")
        slow_check("file in place of a tracked folder, slow ref probe only",
                   "git checkout sub/deep/c.txt", d, "timeout", slow=ref)
        os.remove(os.path.join(d, "sub"))
        git(d, "checkout", "--", "sub")
        # D2: past the Windows path limit Python cannot see a file that git can overwrite.
        slow_check("path too long to look up", "git checkout " + "/".join(["p" * 60] * 5), d,
                   "timeout")
        # An inherited pathspec mode makes a plain name match more than itself.
        slow_check("inherited pathspec mode", "git checkout main", d, "timeout",
                   env={"GIT_ICASE_PATHSPECS": "1"})

        # The other "no information" cases keep allowing, slow or not.
        boom = lambda *a, **k: (_ for _ in ()).throw(ValueError("unparseable"))
        slow_check("parse library missing", "git reset --hard", d, "allow",
                   tweak=lambda m: setattr(m, "_parse", None))

        def broken(m):
            m._parse = type("P", (), {"tokenize_cmd_segments": staticmethod(boom),
                                      "shell_dialects": staticmethod(lambda t: ("bash",))})
        slow_check("unparseable command", "git reset --hard", d, "allow", tweak=broken)
        slow_check("git missing (OSError)", "git reset --hard", d, "allow",
                   exc=FileNotFoundError("git"))
        nd = tempfile.mkdtemp(prefix="dgg-norepo-")
        slow_check("not a repo (git error)", "git reset --hard", nd, "allow", slow=lambda a: False)
        shutil.rmtree(nd, ignore_errors=True)

        # `git clean`: the ignored-file filter.
        with open(os.path.join(d, ".gitignore"), "w") as f:
            f.write("*.log\n")
        git(d, "add", ".gitignore")
        git(d, "commit", "-qm", "ignore")
        with open(os.path.join(d, "build.log"), "w") as f:
            f.write("x\n")
        slow_check("clean -fdX, slow check-ignore", "git clean -fdX", d, "timeout",
                   slow=_is("check-ignore"))
        slow_check("clean -fdX ignored only, slow show-toplevel", "git clean -fdX", d, "allow",
                   slow=_is("--show-toplevel"))

        # Override still wins.
        tokdir = tempfile.mkdtemp(prefix="dgg-sess-")
        od = os.path.join(tokdir, "dgg-test-session", "overrides")
        os.makedirs(od)
        with open(os.path.join(od, "allow-destructive-git"), "w") as f:
            f.write("scope: destructive-git\nsession: dgg-test-session\nreason: test\n")
        slow_check("override grants on timeout", "git reset --hard", d, "allow",
                   env={"ORA_OVERRIDE_SESSIONS_DIR": tokdir})
        shutil.rmtree(tokdir, ignore_errors=True)

        # Probes that each finish, or that never block on their own, must not add up past the
        # hook timeout (a hook killed there lets the command through).
        many = " ; ".join(["git checkout -- b.txt"] * 200)
        s = slow_check("200 slow-but-finishing probes, then a reset", many + " ; git reset --hard",
                       d, "timeout", slow=lambda a: False, cost=7)
        if s.now - 1000 > 60:
            FAILS.append("slow probes added up to %.0f s" % (s.now - 1000))
        s = slow_check("200 timed-out pulls", " ; ".join(["git pull"] * 200), d, "allow")
        if s.now - 1000 > 60:
            FAILS.append("timed-out pulls added up to %.0f s" % (s.now - 1000))
        slow_check("timed-out pulls, then a reset", " ; ".join(["git pull"] * 200)
                   + " ; git reset --hard", d, "timeout")
        memory_timeout_checks()

        # END TO END, real git: a hung fsmonitor hook keeps `git status` running. The helper
        # outlives the killed git and holds its output pipe, so this also proves the guard
        # does not wait for it.
        hook = os.path.join(d, ".git", "slow.sh")
        with open(hook, "w", newline="\n") as f:
            f.write("#!/bin/sh\nsleep 50\n")
        git(d, "config", "core.fsmonitor", ".git/slow.sh")
        s = slow_check("real hung git, in process", "git reset --hard", d, "timeout",
                       slow=lambda a: False, tweak=lambda m: setattr(m, "GIT_TIMEOUT", 2))
        try:
            s.last.wait(10)
        except subprocess.TimeoutExpired:
            FAILS.append("real hung git: the timed-out git was left running")
        for via in ("script", "dispatcher"):
            t0 = time.time()
            rc, err = run("git reset --hard", d, via)
            if rc != 2 or "timed out" not in err:
                FAILS.append("real hung git [%s]: rc=%s err=%s" % (via, rc, err[-300:]))
            if time.time() - t0 > 40:
                FAILS.append("real hung git [%s]: the guard waited %.0f s" % (
                    via, time.time() - t0))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def memory_timeout_checks():
    """The claude-home memory forms (memory_hazard) over a slow git."""
    home = tempfile.mkdtemp(prefix="dgg-memt-")
    ch = os.path.join(home, ".claude")
    mem_rel = "projects/C--Users-Owner-OneDrive---Oxford-Capital-Partners/memory"
    os.makedirs(os.path.join(ch, *mem_rel.split("/")))
    git(ch, "init", "-q", "-b", "main")
    git(ch, "config", "user.email", "t@t")
    git(ch, "config", "user.name", "t")
    with open(os.path.join(ch, "README"), "w") as f:
        f.write("r\n")
    git(ch, "add", "README")
    git(ch, "commit", "-qm", "one")
    git(ch, "branch", "new")
    git(ch, "commit", "-q", "--allow-empty", "-m", "two")
    env = {"HOME": home, "USERPROFILE": home}
    writes = ("git checkout new", "git switch new", "git reset --keep new", "git merge new",
              "git pull", "git rebase new", "git cherry-pick new", "git revert HEAD",
              "git read-tree -u new", "git restore --source new README", "git checkout new README",
              "git cherry-pick new..main", "git fetch origin && git merge FETCH_HEAD")
    harmless = ("git status", "git merge --abort", "git rebase --continue", "git checkout -b x",
                "git switch -c x", "git reset --soft new", "git restore --staged README",
                "git fetch origin")
    try:
        for cmd in writes:
            slow_check("[claude-home] " + cmd, cmd, ch, "timeout", env=env)
        for cmd in harmless:
            slow_check("[claude-home] " + cmd, cmd, ch, "allow", env=env)
        for cmd, probe in (("git checkout new", "ls-tree"), ("git merge new", "merge-base"),
                           ("git cherry-pick new", "diff-tree"), ("git rebase new", "ls-tree"),
                           ("git cherry-pick new..main", "log"),
                           ("git checkout no-such", "for-each-ref"), ("git pull", "symbolic-ref")):
            slow_check("[claude-home] %s, slow %s" % (cmd, probe), cmd, ch, "timeout",
                       slow=_is(probe), env=env)
        slow_check("[claude-home] only show-toplevel slow", "git checkout new", ch, "allow",
                   slow=_is("--show-toplevel"), env=env)
        # A repo nested under the config folder is not the config repo; neither is one with
        # no local memory.
        wt = os.path.join(ch, "worktrees", "w")
        git(ch, "worktree", "add", "-q", "-b", "w", wt)
        slow_check("[nested worktree] pull", "git pull", wt, "allow", env=env)
        sub = os.path.join(ch, "projects")
        slow_check("[claude-home subfolder] merge", "git merge new", sub, "timeout", env=env)
        shutil.rmtree(os.path.join(ch, *mem_rel.split("/")))
        slow_check("[no local memory] merge", "git merge new", ch, "allow", env=env)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def memory_checkout_checks():
    """PR 476 (2026-11-20): memory is local-only in claude-home but every older commit
    still TRACKS it. Moving the live checkout onto such a commit overwrites the ignored
    local memory (git treats ignored files as expendable) and leaving it deletes them --
    nothing is "dirty", so only a tree check can see it. Synthetic fixture only."""
    home = tempfile.mkdtemp(prefix="dgg-mem-")
    ch = os.path.join(home, ".claude")
    mem_rel = "projects/C--Users-Owner-OneDrive---Oxford-Capital-Partners/memory"
    mem = os.path.join(ch, *mem_rel.split("/"))
    os.makedirs(mem)
    git(ch, "init", "-q", "-b", "main")
    git(ch, "config", "user.email", "t@t")
    git(ch, "config", "user.name", "t")
    git(ch, "config", "core.autocrlf", "false")
    with open(os.path.join(mem, "note.md"), "w") as f:
        f.write("old\n")
    with open(os.path.join(ch, "README"), "w") as f:
        f.write("r\n")
    git(ch, "add", "-A")
    git(ch, "commit", "-qm", "tracks memory")
    git(ch, "branch", "old")
    git(ch, "rm", "-q", "--cached", "-r", mem_rel)
    with open(os.path.join(ch, ".gitignore"), "w") as f:
        f.write("/%s/**\n" % mem_rel)
    git(ch, "add", ".gitignore")
    git(ch, "commit", "-qm", "untrack memory")
    git(ch, "branch", "new")
    # `stale`: a pre-untrack branch that EDITS memory (merge/pull/cherry-pick write it in).
    git(ch, "checkout", "-q", "-b", "stale", "old")
    with open(os.path.join(mem, "note.md"), "w") as f:
        f.write("stale edit\n")
    git(ch, "commit", "-qam", "stale memory edit")
    # `side`: a pre-untrack branch that changes only README (merging it writes no memory).
    git(ch, "checkout", "-q", "-b", "side", "old")
    with open(os.path.join(ch, "README"), "w") as f:
        f.write("side\n")
    git(ch, "commit", "-qam", "side readme")
    # OI-409 fixtures. `mrg`: a merge commit whose first-parent diff edits memory.
    git(ch, "checkout", "-q", "-b", "mrg", "side")
    git(ch, "merge", "-q", "--no-ff", "--no-edit", "stale")
    # `er`: a range whose net diff is zero -- an edit to memory, then its revert.
    git(ch, "checkout", "-q", "-b", "er", "old")
    with open(os.path.join(mem, "note.md"), "w") as f:
        f.write("er edit\n")
    git(ch, "commit", "-qam", "er memory edit")
    git(ch, "revert", "--no-edit", "HEAD")
    # `er2`: `er` plus a README-only tip, so `cherry-pick ^old er2` writes memory only
    # through the walk (the tip alone does not).
    git(ch, "checkout", "-q", "-b", "er2", "er")
    with open(os.path.join(ch, "README"), "w") as f:
        f.write("er2\n")
    git(ch, "commit", "-qam", "er2 readme")
    # `del`: a pre-untrack branch that only DELETES memory (merging it writes nothing).
    git(ch, "checkout", "-q", "-b", "del", "old")
    git(ch, "rm", "-q", "--cached", "-r", mem_rel)
    git(ch, "commit", "-qm", "delete memory")
    git(ch, "tag", "tstale", "stale")
    git(ch, "tag", "tside", "side")
    git(ch, "checkout", "-q", "-f", "main")
    git(ch, "branch", "tmp", "side")  # an EXISTING ref a later fetch re-points
    # `self`: a LOCAL remote (any old history). `gh`: a network remote; its tracking refs
    # are set by hand (no fetch ever reaches it). R1-01: `oldfeat` exists only remotely.
    git(ch, "remote", "add", "self", ch)
    git(ch, "fetch", "-q", "self")
    git(ch, "remote", "add", "gh", "https://example.invalid/ora.git")
    for b in ("stale", "side", "oldfeat", "new"):
        git(ch, "update-ref", "refs/remotes/gh/" + b, "old" if b == "oldfeat" else b)
    os.makedirs(os.path.join(ch, "docs"))  # a subdirectory that holds no memory
    # `loc`: a second LOCAL remote whose `lfeat` (at old) has never been fetched here.
    loc = os.path.join(home, "loc.git")
    git(home, "clone", "-q", "--bare", ch, loc)
    git(loc, "branch", "lfeat", "old")
    git(ch, "remote", "add", "loc", loc)
    # Leave @{-1} = old for the `checkout -` / `switch -` cases, then restore local memory
    # (switching away from a memory-tracking commit deletes it -- the hazard itself).
    git(ch, "checkout", "-q", "old")
    git(ch, "checkout", "-q", "main")
    os.makedirs(mem, exist_ok=True)
    with open(os.path.join(mem, "note.md"), "w") as f:
        f.write("local only\n")
    git(ch, "config", "branch.main.remote", ".")
    git(ch, "config", "branch.main.merge", "refs/heads/stale")  # @{u} = stale
    # Pin pull.rebase in the repo: the system gitconfig still applies to these fixtures, and
    # a Git for Windows install can set pull.rebase=true there (round 3c R3c-01 / R3d-01).
    git(ch, "config", "pull.rebase", "false")
    # GIT_CONFIG_NOSYSTEM: the system gitconfig (pull.rebase, branch.<b>.rebase, ...) must not
    # change these verdicts (merge gate R3c-01, R3d-01). Only the fixture repo config counts.
    env = dict(os.environ, USERPROFILE=home, HOME=home, GIT_CONFIG_NOSYSTEM="1")
    try:
        both = ("script", "dispatcher")
        # Round-6 findings: every command that writes an old tree, path or diff into the
        # worktree, not only checkout/switch/reset.
        check("memory: checkout - (previous branch)", "git checkout -", ch, True, both, env)
        check("memory: switch - (previous branch)", "git switch -", ch, True, env=env)
        check("memory: checkout old -- . (paths)", "git checkout old -- .", ch, True, env=env)
        check("memory: checkout old -- projects", "git checkout old -- projects", ch, True,
              env=env)
        # REFUTE on PR 533: the memory 'paths' probe runs in the command's pathspec mode.
        check("memory: icase checkout old -- PROJECTS",
              "git --icase-pathspecs checkout old -- PROJECTS", ch, True, env=env)
        check("memory: unknown mode checkout old -- PROJECTS",
              "export GIT_ICASE_PATHSPECS=1; git checkout old -- PROJECTS", ch, True, env=env)
        check("memory: --no-literal checkout old -- 'projects*'",
              "git --literal-pathspecs --no-literal-pathspecs checkout old -- 'projects*'", ch,
              True, env=env)
        check("memory: restore --source=old -- .", "git restore --source=old -- .", ch, True,
              both, env)
        check("memory: restore -s old -W projects", "git restore -s old -W projects", ch,
              True, env=env)
        check("memory: merge stale (edits memory)", "git merge stale", ch, True, both, env)
        check("memory: pull (upstream edits memory)", "git pull", ch, True, env=env)
        check("memory: pull . stale (local branch)", "git pull . stale", ch, True, env=env)
        check("memory: pull --rebase . stale", "git pull --rebase . stale", ch, True, env=env)
        check("memory: rebase stale", "git rebase stale", ch, True, env=env)
        check("memory: rebase --onto old new", "git rebase --onto old new", ch, True, env=env)
        check("memory: cherry-pick stale", "git cherry-pick stale", ch, True, env=env)
        check("memory: cherry-pick range", "git cherry-pick old..stale", ch, True, env=env)
        check("memory: revert the untrack commit", "git revert new", ch, True, env=env)
        check("memory: read-tree -u --reset old", "git read-tree -u --reset old", ch, True,
              env=env)
        # ALLOW: forms that write no memory.
        check("memory: checkout old README (path, no --)", "git checkout old README", ch,
              False, env=env)
        check("memory: restore --source=old README", "git restore --source=old README", ch,
              False, env=env)
        check("memory: restore --staged --source=old .", "git restore --staged --source=old .",
              ch, False, env=env)
        check("memory: merge side (no memory change)", "git merge side", ch, False, env=env)
        check("memory: merge --abort", "git merge --abort", ch, False, env=env)
        check("memory: cherry-pick side", "git cherry-pick side", ch, False, env=env)
        check("memory: read-tree without -u", "git read-tree old", ch, False, env=env)
        both = ("script", "dispatcher")
        check("memory: checkout old branch", "git checkout old", ch, True, both, env)
        check("memory: checkout old sha", "git checkout HEAD~1", ch, True, env=env)
        check("memory: switch old", "git switch old", ch, True, both, env)
        check("memory: switch --detach old", "git switch --detach old", ch, True, env=env)
        check("memory: reset --hard old", "git reset --hard HEAD~1", ch, True, env=env)
        check("memory: reset --keep old", "git reset --keep old", ch, True, env=env)
        check("memory: checkout -b x old", "git checkout -b x old", ch, True, env=env)
        check("memory: git -C from elsewhere", "git -C %s checkout old"
              % ch.replace("\\", "/"), home, True, env=env)
        # ALLOW: targets that do not track memory, index-only resets, path checkouts.
        check("memory: checkout new branch", "git checkout new", ch, False, both, env)
        check("memory: switch -c fresh (from HEAD)", "git switch -c fresh", ch, False, env=env)
        check("memory: reset --soft old (index/HEAD only)", "git reset --soft HEAD~1", ch,
              False, env=env)
        check("memory: checkout old -- README (paths only)", "git checkout old -- README",
              ch, False, env=env)
        check("memory: log old (not a move)", "git log -1 old", ch, False, env=env)
        oi409_checks(ch, home, env)
        # No local memory folder -> nothing to protect -> ALLOW.
        shutil.rmtree(os.path.join(ch, "projects"))
        check("memory: no local memory -> allow", "git checkout old", ch, False, env=env)
        # Not claude-home: an ordinary repo with the same layout is not protected.
        os.makedirs(mem)
        other_env = dict(os.environ, USERPROFILE=tempfile.gettempdir(),
                         HOME=tempfile.gettempdir())
        check("memory: not claude-home -> allow", "git checkout old", ch, False,
              env=other_env)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def oi409_checks(ch, home, env):
    """OI-409 (PR 476 merge gate round 7): the forms the first memory check missed."""
    both = ("script", "dispatcher")
    # Short-flag clusters hiding an option value.
    check("oi409: checkout -qb x old", "git checkout -qb x old", ch, True, both, env)
    check("oi409: restore -qs old -- .", "git restore -qs old -- .", ch, True, env=env)
    check("oi409: restore -Ws old projects", "git restore -Ws old projects", ch, True, env=env)
    check("oi409: restore -qWsold projects", "git restore -qWsold projects", ch, True, env=env)
    # Glob / magic pathspecs (ls-tree matched literal prefixes only).
    check("oi409: checkout old -- '*.md'", "git checkout old -- '*.md'", ch, True, both, env)
    check("oi409: checkout old -- ':(glob)**'", "git checkout old -- ':(glob)**'", ch, True,
          env=env)
    check("oi409: checkout old '*.md' (no --)", "git checkout old '*.md'", ch, True, env=env)
    check("oi409: restore --source=old ':/projects' (top magic)", "git restore --source=old ':/projects'",
          ch, True, env=env)
    check("oi409: checkout old -- '*.txt' (no memory match)", "git checkout old -- '*.txt'",
          ch, False, env=env)
    # From a subdirectory, a relative pathspec only covers that subdirectory.
    sub = os.path.join(ch, "projects")
    check("oi409: subdir checkout old -- . (covers memory)", "git checkout old -- .", sub,
          True, env=env)
    check("oi409: subdir with no memory: checkout old -- . (pathspec is cwd-relative)",
          "git checkout old -- .", os.path.join(ch, "docs"), False, env=env)
    check("oi409: restore --pathspec-from-file --source=old",
          "git restore --pathspec-from-file=list.txt --source=old", ch, True, env=env)
    # REFUTE 2026-12-12: "every path" must not be `:/`, a literal name in literal mode.
    check("oi409: literal-mode restore --pathspec-from-file --source=old",
          "git --literal-pathspecs restore --pathspec-from-file=list.txt --source=old", ch,
          True, env=env)
    # cherry-pick / revert of a merge commit with -m N, and X^! single-commit ranges.
    check("oi409: cherry-pick -m 1 mrg", "git cherry-pick -m 1 mrg", ch, True, both, env)
    check("oi409: cherry-pick -m1 mrg", "git cherry-pick -m1 mrg", ch, True, env=env)
    check("oi409: revert -m 1 mrg", "git revert -m 1 mrg", ch, True, env=env)
    check("oi409: cherry-pick stale^!", "git cherry-pick stale^!", ch, True, env=env)
    check("oi409: cherry-pick stale ^old", "git cherry-pick stale ^old", ch, True, env=env)
    check("oi409: cherry-pick ^old er2 (memory only inside the walk)",
          "git cherry-pick ^old er2", ch, True, env=env)
    check("oi409: cherry-pick er2 alone (README-only tip)", "git cherry-pick er2", ch, False,
          env=env)
    # `side` carries no memory of its own: only the walk over side..er2 reaches the edit.
    check("oi409: cherry-pick ^side er2 (walk is the only path to memory)",
          "git cherry-pick ^side er2", ch, True, env=env)
    check("oi409: cherry-pick side^!", "git cherry-pick side^!", ch, False, env=env)
    # A range whose net diff is zero still writes memory commit by commit.
    check("oi409: cherry-pick old..er (edit + revert)", "git cherry-pick old..er", ch, True,
          env=env)
    # Bare merge / rebase act on @{u} (= stale here).
    check("oi409: bare merge (@{u})", "git merge", ch, True, both, env)
    check("oi409: bare rebase (@{u})", "git rebase", ch, True, env=env)
    check("oi409: bare merge --ff-only (@{u})", "git merge --ff-only", ch, True, env=env)
    # pull.rebase / branch.<b>.rebase config turns a pull into a rebase. `side` is not an
    # ancestor of HEAD: merging it writes no memory, rebasing onto it checks out its tree.
    check("oi409: pull . side (merge: no memory)", "git pull . side", ch, False, env=env)
    git(ch, "config", "pull.rebase", "true")
    check("oi409: pull . side with pull.rebase=true", "git pull . side", ch, True, env=env)
    check("oi409: pull --no-rebase . side overrides config", "git pull --no-rebase . side", ch,
          False, env=env)
    check("oi409: pull --rebase=false . side", "git pull --rebase=false . side", ch, False,
          env=env)
    # R3-01: git takes the LAST rebase flag.
    check("oi409: pull --no-rebase --rebase . side (last flag: rebase)",
          "git pull --no-rebase --rebase . side", ch, True, env=env)
    check("oi409: pull --rebase=false --rebase . side", "git pull --rebase=false --rebase . side",
          ch, True, env=env)
    check("oi409: pull --rebase=false -r . side", "git pull --rebase=false -r . side", ch, True,
          env=env)
    check("oi409: pull --rebase --no-rebase . side (last flag: merge)",
          "git pull --rebase --no-rebase . side", ch, False, env=env)
    check("oi409: pull --no-rebase -sresolve . side (the r is -s's value, not -r)",
          "git pull --no-rebase -sresolve . side", ch, False, env=env)
    # git accepts unique prefixes of long options, value options eat the next word, and `-r`
    # takes an optional attached value (pre-commit review R4-01..03).
    check("oi409: pull --reb . side (abbreviated --rebase)", "git pull --reb . side", ch, True,
          env=env)
    check("oi409: pull --no-rebase --reb . side", "git pull --no-rebase --reb . side", ch, True,
          env=env)
    check("oi409: pull --rebase --no-reb . side (abbreviated --no-rebase)",
          "git pull --rebase --no-reb . side", ch, False, env=env)
    check("oi409: -c pull.rebase=true pull --refmap --no-rebase . side (value of --refmap)",
          "git -c pull.rebase=true pull --refmap --no-rebase . side", ch, True, env=env)
    check("oi409: pull -rfalse . side (-r with value false)", "git pull -rfalse . side", ch,
          False, env=env)
    check("oi409: pull --rebase= . side (empty value = false)", "git pull --rebase= . side", ch,
          False, env=env)
    # Options the guard cannot classify make the mode unknown: both modes are checked
    # (pre-commit review R5-01/02).
    check("oi409: -c pull.rebase=true pull --refm --no-rebase . side (abbreviated --refmap)",
          "git -c pull.rebase=true pull --refm --no-rebase . side", ch, True, env=env)
    check("oi409: -c pull.rebase=true pull -Srfalse . side (-S value, not -r)",
          "git -c pull.rebase=true pull -Srfalse . side", ch, True, env=env)
    check("oi409: pull --no-rebase --ff-only . side (known flags: merge only)",
          "git pull --no-rebase --ff-only . side", ch, False, env=env)
    git(ch, "config", "pull.rebase", "false")
    git(ch, "config", "branch.main.rebase", "true")
    check("oi409: pull . side with branch.main.rebase=true", "git pull . side", ch, True,
          env=env)
    git(ch, "config", "--unset", "branch.main.rebase")
    # An explicit false, not --unset: the system gitconfig still applies after an unset, and
    # a Git for Windows install can set pull.rebase=true there (round 3c R3c-01).
    git(ch, "config", "pull.rebase", "false")
    # Pull rebase-mode parsing with repo pull.rebase=false in force, so config cannot supply
    # the rebase mode and mask the parser (round 3b test-validity R3b-01..05).
    check("oi409: pull --refm=x --rebase . side (unknown option: both modes, pull.rebase=false)",
          "git pull --refm=x --rebase . side", ch, True, env=env)
    check("oi409: pull --reb . side (abbreviated --rebase, pull.rebase=false)",
          "git pull --reb . side", ch, True, env=env)
    check("oi409: pull --reb --no-rebase . side (abbreviation recognised; last flag: merge)",
          "git pull --reb --no-rebase . side", ch, False, env=env)
    check("oi409: -c pull.rebase=true pull --negotiation-include --no-rebase . side",
          "git -c pull.rebase=true pull --negotiation-include --no-rebase . side", ch, True,
          env=env)
    check("oi409: -c pull.rebase=true pull --negotiation-restrict --no-rebase . side",
          "git -c pull.rebase=true pull --negotiation-restrict --no-rebase . side", ch, True,
          env=env)
    check("oi409: pull --refmap x --no-rebase . side (--refmap eats x; merge)",
          "git pull --refmap x --no-rebase . side", ch, False, env=env)
    check("oi409: pull -q --no-rebase . side (known short flag; merge)",
          "git pull -q --no-rebase . side", ch, False, env=env)
    # R1-03: config given on the command line or through the environment.
    check("oi409: git -c pull.rebase=true pull . side", "git -c pull.rebase=true pull . side",
          ch, True, both, env)
    check("oi409: git -c pull.rebase pull . side (valueless = true)",
          "git -c pull.rebase pull . side", ch, True, env=env)
    check("oi409: git -c pull.rebase=false pull . side", "git -c pull.rebase=false pull . side",
          ch, False, env=env)
    check("oi409: GIT_CONFIG_PARAMETERS pull . side (unknown config: assume rebase)",
          "GIT_CONFIG_PARAMETERS=\"'pull.rebase=true'\" git pull . side", ch, True, env=env)
    # R1-06: no-op forms write nothing.
    # R2-09: rebasing onto an ancestor of HEAD is usually a no-op but is NOT exempted: HEAD
    # can move between the hook and the command, and options can force a real rebase.
    check("oi409: pull --rebase . old (ancestor: still checked)", "git pull --rebase . old", ch,
          True, env=env)
    check("oi409: rebase old (ancestor: still checked)", "git rebase old", ch, True, env=env)
    check("oi409: rebase -i old (not a no-op)", "git rebase -i old", ch, True, env=env)
    check("oi409: rebase -q old (ancestor: still checked)", "git rebase -q old", ch, True,
          env=env)
    check("oi409: rebase --signoff old (forces a rebase)", "git rebase --signoff old", ch,
          True, env=env)
    check("oi409: rebase --whitespace=fix old", "git rebase --whitespace=fix old", ch, True,
          env=env)
    check("oi409: rebase --ignore-date old", "git rebase --ignore-date old", ch, True, env=env)
    check("oi409: pull --rebase --signoff . old", "git pull --rebase --signoff . old", ch,
          True, env=env)
    check("oi409: rebase --force-rebase old", "git rebase --force-rebase old", ch, True,
          env=env)
    check("oi409: pull --rebase=interactive . old", "git pull --rebase=interactive . old", ch,
          True, env=env)
    check("oi409: merge -s ours stale (keeps HEAD tree)", "git merge -s ours stale", ch, False,
          env=env)
    check("oi409: merge --strategy=ours stale", "git merge --strategy=ours stale", ch, False,
          env=env)
    check("oi409: merge -X ours stale (still merges memory)", "git merge -X ours stale", ch,
          True, env=env)
    check("oi409: merge -s recursive -s ours stale (not only ours)",
          "git merge -s recursive -s ours stale", ch, True, env=env)
    check("oi409: merge -s ours -s ours stale", "git merge -s ours -s ours stale", ch, False,
          env=env)
    # refs/heads/, refs/tags/ and `tag` pull specs, on a NETWORK remote (judged by its
    # remote-tracking ref before the fetch). `tside`/`side` carry no memory: an ALLOW
    # proves the spec was stripped to a real ref rather than blocked as unresolvable.
    check("oi409: pull gh refs/heads/stale", "git pull gh refs/heads/stale", ch, True, env=env)
    check("oi409: pull gh refs/heads/side", "git pull gh refs/heads/side", ch, False, env=env)
    check("oi409: pull gh +refs/heads/stale:refs/remotes/gh/stale",
          "git pull gh +refs/heads/stale:refs/remotes/gh/stale", ch, True, env=env)
    check("oi409: pull . refs/tags/tstale", "git pull . refs/tags/tstale", ch, True, env=env)
    check("oi409: pull gh refs/tags/tside", "git pull gh refs/tags/tside", ch, False, env=env)
    check("oi409: pull gh tag tside", "git pull gh tag tside", ch, False, env=env)
    check("oi409: pull gh tag tstale", "git pull gh tag tstale", ch, True, env=env)
    check("oi409: pull gh unfetched branch", "git pull gh nosuch", ch, True, env=env)
    # R1-02: a LOCAL remote can serve any old branch -- its pulls are unknowable.
    check("oi409: pull self refs/heads/side (local remote)", "git pull self refs/heads/side",
          ch, True, env=env)
    check("oi409: pull path remote", "git pull ../elsewhere main", ch, True, env=env)
    # Upstream on a remote: bare pull follows its locality.
    git(ch, "config", "branch.main.remote", "gh")
    git(ch, "config", "branch.main.merge", "refs/heads/side")
    check("oi409: bare pull, upstream gh/side", "git pull", ch, False, env=env)
    check("oi409: fetch gh && merge --ff-only FETCH_HEAD (= @{u})",
          "git fetch gh && git merge --ff-only FETCH_HEAD", ch, False, env=env)
    git(ch, "config", "branch.main.remote", "self")
    check("oi409: bare pull, upstream on local remote", "git pull", ch, True, env=env)
    check("oi409: fetch && bare merge, upstream on local remote", "git fetch && git merge", ch,
          True, env=env)
    git(ch, "config", "branch.main.remote", ".")
    git(ch, "config", "branch.main.merge", "refs/heads/stale")
    # Fetch earlier in the same command.
    check("oi409: fetch self && merge FETCH_HEAD [local-fetch rule]", "git fetch self stale && git merge FETCH_HEAD",
          ch, True, both, env)
    check("oi409: fetch self src:dst && merge dst (dst already exists) [local-fetch rule]",
          "git fetch self stale:tmp && git merge tmp", ch, True, env=env)
    check("oi409: fetch self && merge self/side (local remote re-points it) [local-fetch rule]",
          "git fetch self && git merge self/side", ch, True, env=env)
    check("oi409: fetch self && merge unresolvable [local-fetch rule]", "git fetch self && git merge self/nosuch",
          ch, True, env=env)
    check("oi409: fetch self && reset --hard FETCH_HEAD [local-fetch rule]",
          "git fetch self stale && git reset --hard FETCH_HEAD", ch, True, env=env)
    check("oi409: fetch self && merge side (any write after a LOCAL fetch blocks) [local-fetch rule]",
          "git fetch self && git merge side", ch, True, env=env)
    check("oi409: fetch gh && merge side (after a network fetch: judged normally)",
          "git fetch gh && git merge side", ch, False, env=env)
    check("oi409: fetch gh side && merge FETCH_HEAD", "git fetch gh side && git merge FETCH_HEAD",
          ch, False, env=env)
    check("oi409: fetch gh stale && merge FETCH_HEAD",
          "git fetch gh stale && git merge FETCH_HEAD", ch, True, env=env)
    check("oi409: fetch gh && merge gh/side", "git fetch gh && git merge gh/side", ch, False,
          env=env)
    check("oi409: fetch gh side:tmp && merge tmp (network: = gh/side)",
          "git fetch gh side:tmp && git merge tmp", ch, False, env=env)
    check("oi409: fetch gh +stale:tmp && merge tmp (network: = gh/stale; tmp is at side now)",
          "git fetch gh +stale:tmp && git merge tmp", ch, True, env=env)
    check("oi409: fetch gh new && reset --hard FETCH_HEAD~1 (suffix kept: new~1 tracks memory)",
          "git fetch gh new && git reset --hard FETCH_HEAD~1", ch, True, env=env)
    check("oi409: fetch gh new && reset --hard FETCH_HEAD (no memory)",
          "git fetch gh new && git reset --hard FETCH_HEAD", ch, False, env=env)
    check("oi409: fetch unconfigured URL && merge FETCH_HEAD",
          "git fetch https://example.invalid/x.git side && git merge FETCH_HEAD", ch, True,
          env=env)
    check("oi409: merge of a nonexistent ref with no fetch", "git merge nosuch", ch, False,
          env=env)
    # R1-01: checkout/switch of a branch that exists only as refs/remotes/*/<name>.
    check("oi409: checkout oldfeat (remote-only, DWIM)", "git checkout oldfeat", ch, True, both,
          env)
    check("oi409: switch oldfeat (remote-only, DWIM)", "git switch oldfeat", ch, True, env=env)
    check("oi409: checkout --no-guess oldfeat", "git checkout --no-guess oldfeat", ch, False,
          env=env)
    # A branch that only a LOCAL remote's fetch earlier in the command creates.
    check("oi409: fetch loc && checkout lfeat (DWIM after a local fetch) [local-fetch rule]",
          "git fetch loc && git checkout lfeat", ch, True, both, env)
    check("oi409: fetch loc && switch lfeat [local-fetch rule]", "git fetch loc && git switch lfeat", ch, True,
          env=env)
    check("oi409: fetch <local path> src:refs/remotes/gh/x && checkout x (DWIM) [local-fetch rule]",
          "git fetch %s lfeat:refs/remotes/gh/lfeat && git checkout lfeat"
          % os.path.join(home, "loc.git").replace("\\", "/"), ch, True, env=env)
    locp = os.path.join(home, "loc.git").replace("\\", "/")
    check("oi409: fetch <local path> glob into gh/lf* && switch lfeat [local-fetch rule]",
          "git fetch %s '+refs/heads/lf*:refs/remotes/gh/lf*' && git switch lfeat" % locp, ch,
          True, env=env)
    check("oi409: fetch <local path> glob into gh/* && merge gh/side [local-fetch rule]",
          "git fetch %s '+refs/heads/*:refs/remotes/gh/*' && git merge gh/side" % locp, ch,
          True, env=env)
    check("oi409: fetch <local path> glob into refs/heads/imp/* && checkout imp/lfeat [local-fetch rule]",
          "git fetch %s '+refs/heads/*:refs/heads/imp/*' && git checkout imp/lfeat" % locp,
          ch, True, env=env)
    # Every spelling of a re-pointed ref (N3): heads/, tags/, an existing destination.
    git(ch, "branch", "imp/side", "side")
    git(ch, "tag", "tgx", "side")
    check("oi409: fetch <local path> glob && merge heads/imp/side [local-fetch rule]",
          "git fetch %s '+refs/heads/*:refs/heads/imp/*' && git merge heads/imp/side" % locp,
          ch, True, env=env)
    check("oi409: fetch <local path> side:refs/heads/imp/side && merge heads/imp/side [local-fetch rule]",
          "git fetch %s +side:refs/heads/imp/side && git merge heads/imp/side" % locp, ch,
          True, env=env)
    check("oi409: fetch <local path> side:refs/tags/tgx && merge tags/tgx [local-fetch rule]",
          "git fetch %s +refs/heads/side:refs/tags/tgx && git merge tags/tgx" % locp, ch,
          True, env=env)
    check("oi409: merge heads/imp/side with no fetch (no memory)", "git merge heads/imp/side",
          ch, False, env=env)
    # Revision suffixes name the same re-pointed ref (N4); after a LOCAL fetch every later
    # write target in the command blocks, whatever its spelling.
    check("oi409: fetch loc side && merge FETCH_HEAD^0 [local-fetch rule]", "git fetch loc side && git merge "
          "FETCH_HEAD^0", ch, True, both, env)
    check("oi409: fetch loc side && merge FETCH_HEAD~0 [local-fetch rule]", "git fetch loc side && git merge "
          "FETCH_HEAD~0", ch, True, env=env)
    check("oi409: fetch <local path> side:imp/side && merge imp/side~0 [local-fetch rule]",
          "git fetch %s +side:refs/heads/imp/side && git merge imp/side~0" % locp, ch, True,
          env=env)
    check("oi409: fetch <local path> side:tags/tgx && merge tgx^{commit} [local-fetch rule]",
          "git fetch %s +refs/heads/side:refs/tags/tgx && git merge 'tgx^{commit}'" % locp,
          ch, True, env=env)
    check("oi409: fetch gh stale && merge FETCH_HEAD^0 (network alias, suffix kept)",
          "git fetch gh stale && git merge FETCH_HEAD^0", ch, True, env=env)
    check("oi409: fetch gh side && merge FETCH_HEAD^0 (network alias, no memory)",
          "git fetch gh side && git merge FETCH_HEAD^0", ch, False, env=env)
    # Other fetch carriers (N5, N6).
    check("oi409: remote update loc && checkout lfeat [local-fetch rule]", "git remote update loc && git "
          "checkout lfeat", ch, True, both, env)
    check("oi409: remote update && merge loc/side [local-fetch rule]", "git remote update && git merge loc/side",
          ch, True, env=env)
    check("oi409: remote update <unconfigured group> && merge side [local-fetch rule]",
          "git remote update grp && git merge side", ch, True, env=env)
    git(ch, "config", "branch.main.remote", "gh")
    git(ch, "config", "branch.main.merge", "refs/heads/side")
    check("oi409: fetch -- loc side && merge FETCH_HEAD (network upstream)",
          "git fetch -- loc side && git merge FETCH_HEAD", ch, True, env=env)
    check("oi409: pull -- loc side (network upstream)", "git pull -- loc side", ch, True,
          env=env)
    git(ch, "config", "branch.main.remote", ".")
    git(ch, "config", "branch.main.merge", "refs/heads/stale")
    check("oi409: remote -v (not a fetch)", "git remote -v && git merge side", ch, False,
          env=env)
    check("oi409: remote -v update loc && merge loc/side [local-fetch rule]", "git remote -v update loc && git "
          "merge loc/side", ch, True, env=env)
    check("oi409: remote --verbose update loc && checkout lfeat", "git remote --verbose "
          "update loc && git checkout lfeat", ch, True, env=env)
    git(ch, "config", "branch.main.remote", "gh")
    git(ch, "config", "branch.main.merge", "refs/heads/side")
    check("oi409: fetch --all && checkout lfeat (network upstream)",
          "git fetch --all && git checkout lfeat", ch, True, env=env)
    git(ch, "config", "branch.main.remote", ".")
    git(ch, "config", "branch.main.merge", "refs/heads/stale")
    check("oi409: checkout lfeat with no fetch (git fails: no such ref)",
          "git checkout lfeat", ch, False, env=env)
    check("oi409: fetch loc && merge remotes/loc/side [local-fetch rule]",
          "git fetch loc && git merge remotes/loc/side", ch, True, env=env)
    check("oi409: switch -c oldfeat2 (new branch from HEAD)", "git switch -c oldfeat2", ch,
          False, env=env)
    # R1-04: tree-ish sources.
    tree = subprocess.run(["git", "rev-parse", "old^{tree}"], cwd=ch, capture_output=True,
                          text=True).stdout.strip()
    check("oi409: checkout old^{tree} -- .", "git checkout 'old^{tree}' -- .", ch, True,
          both, env)
    check("oi409: checkout <tree sha> -- .", "git checkout %s -- ." % tree, ch, True, env=env)
    check("oi409: restore --source=old^{tree} .", "git restore '--source=old^{tree}' .", ch,
          True, env=env)
    check("oi409: read-tree -u --reset old^{tree}", "git read-tree -u --reset 'old^{tree}'",
          ch, True, env=env)
    # --diff-filter=d: a ref that only DELETES memory writes nothing when HEAD lacks it.
    check("oi409: merge del (deletes memory only)", "git merge del", ch, False, env=env)
    check("oi409: cherry-pick del (deletes memory only)", "git cherry-pick del", ch, False,
          env=env)
    check("oi409: revert del (re-adds memory)", "git revert del", ch, True, env=env)
    # read-tree two-tree merge with -u.
    check("oi409: read-tree -u -m HEAD old", "git read-tree -u -m HEAD old", ch, True, both,
          env)


def claude_home_checks():
    """AUDIT M01 (2026-11-12): ~/.claude is a DEFAULT-DENY repo -- its ignored files are the
    live untracked state (the confidential roster, .credentials.json, session state), not
    build output. `git clean -fdX/-fdx` there must block on ANY ignored path, however it is
    named, and however the repo is addressed (cwd, `cd`, `git -C`)."""
    home = tempfile.mkdtemp(prefix="dgg-home-")
    ch = os.path.join(home, ".claude")
    os.makedirs(os.path.join(ch, "hooks"))
    git(ch, "init", "-q")
    git(ch, "config", "user.email", "t@t")
    git(ch, "config", "user.name", "t")
    git(ch, "config", "core.autocrlf", "false")
    with open(os.path.join(ch, ".gitignore"), "w") as f:
        f.write("/*\n!/.gitignore\n!/hooks/\nhooks/confidential-terms.json\n")
    with open(os.path.join(ch, "hooks", "guard.py"), "w") as f:
        f.write("x = 1\n")
    git(ch, "add", "-A")
    git(ch, "commit", "-qm", "init")
    # Synthetic stand-ins only -- no real roster or credential content.
    with open(os.path.join(ch, "hooks", "confidential-terms.json"), "w") as f:
        f.write('{"_meta": {"purpose": "synthetic fixture"}}\n')
    with open(os.path.join(ch, "session-state.json"), "w") as f:
        f.write("{}\n")
    env = dict(os.environ, USERPROFILE=home, HOME=home)
    fwd = ch.replace("\\", "/")
    try:
        check("claude-home clean -fdX (roster ignored)", "git clean -fdX", ch, True,
              ("script", "dispatcher"), env=env)
        check("claude-home clean -fdx", "git clean -fdx", ch, True, env=env)
        # cwd = the (non-repo) home dir: probing must follow -C / cd, not the session cwd.
        # (Not %TEMP%: the dispatcher's `python -c` puts cwd on sys.path, and a large TEMP
        # makes every import crawl.)
        check("claude-home git -C clean -fdX", "git -C %s clean -fdX" % fwd,
              home, True, ("script", "dispatcher"), env=env)
        check("claude-home cd && clean -fdX", "cd %s && git clean -fdX" % fwd,
              home, True, env=env)
        os.remove(os.path.join(ch, "hooks", "confidential-terms.json"))
        check("claude-home clean -fdX of a non-sensitive ignored file still blocks",
              "git clean -fdX", ch, True, env=env)
        os.remove(os.path.join(ch, "session-state.json"))
        check("claude-home clean -fdX with nothing to remove", "git clean -fdX", ch, False,
              env=env)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def pathspec_mode_checks():
    """REFUTE on PR 533 (2026-12-11), three gaps that predate it:
    1. a global pathspec mode (`git --icase-pathspecs ...`, `GIT_ICASE_PATHSPECS=1 git ...`,
       and the glob/noglob/literal variants) never reached the `git status` probe, so
       `checkout A.TXT` overwrote a dirty a.txt unblocked;
    2. `checkout|restore --pathspec-from-file` named no path the guard could see;
    3. `-qb` / `-qB` clusters were not read as `-b` (a harmless false block) -- and
       `checkout -f -b x` was allowed although -f discards the dirty tree."""
    d = make_repo()
    tmp = tempfile.mkdtemp(prefix="dgg-cwd-")
    try:
        os.makedirs(os.path.join(d, "sub"))
        with open(os.path.join(d, "sub", "deep.txt"), "w") as f:
            f.write("v1\n")
        git(d, "add", "-A")
        git(d, "commit", "-qm", "sub")
        with open(os.path.join(d, "list.txt"), "w") as f:
            f.write("a.txt\n")
        # clean tree: --pathspec-from-file has nothing to lose
        check("pff: clean checkout", "git checkout --pathspec-from-file=list.txt", d, False)
        check("pff: clean restore", "git restore --pathspec-from-file list.txt", d, False)
        dirty(d)
        dirty(d, os.path.join("sub", "deep.txt"))

        # --- gap 1: global pathspec mode is passed through to the probe
        check("icase: global flag", "git --icase-pathspecs checkout A.TXT", d, True,
              ("script", "dispatcher"))
        check("icase: env prefix", "GIT_ICASE_PATHSPECS=1 git checkout A.TXT", d, True)
        check("icase: checkout --", "git --icase-pathspecs checkout -- A.TXT", d, True)
        check("icase: checkout HEAD <glob>", "git --icase-pathspecs checkout HEAD 'A*'", d, True)
        check("icase: restore", "git --icase-pathspecs restore A.TXT", d, True)
        check("icase: -C then flag", "git -C %s --icase-pathspecs checkout A.TXT"
              % d.replace("\\", "/"), tmp, True)
        check("icase: flag then -C", "git --icase-pathspecs -C %s checkout A.TXT"
              % d.replace("\\", "/"), tmp, True)
        check("glob mode: ** matches zero dirs",
              "git --glob-pathspecs checkout HEAD -- 'sub/**/deep.txt'", d, True)
        check("glob mode: env prefix",
              "GIT_GLOB_PATHSPECS=1 git checkout HEAD -- 'sub/**/deep.txt'", d, True)
        check("icase: export earlier in the command",
              "export GIT_ICASE_PATHSPECS=1; git checkout A.TXT", d, True)
        check("icase: PowerShell $env: earlier in the command",
              "$env:GIT_ICASE_PATHSPECS='1'; git checkout A.TXT", d, True)
        # precision kept: the mode is applied, not just assumed
        check("icase: clean file", "git --icase-pathspecs checkout B.TXT", d, False)
        check("icase: env =0 is off", "GIT_ICASE_PATHSPECS=0 git checkout A.TXT", d, False)
        check("literal mode: '*.txt' names no file", "git --literal-pathspecs checkout '*.txt'",
              d, False)
        # REFUTE 2026-12-12 (round 5, regression on #533's base): git's fifth pathspec flag
        # turns literal mode back OFF; ignoring it probed in literal mode and saw nothing.
        check("--no-literal after --literal",
              "git --literal-pathspecs --no-literal-pathspecs checkout -- '*.txt'", d, True)
        check("--no-literal over the env prefix",
              "GIT_LITERAL_PATHSPECS=1 git --no-literal-pathspecs restore '*.txt'", d, True)
        check("--literal last wins",
              "git --no-literal-pathspecs --literal-pathspecs checkout -- '*.txt'", d, False)
        check("unrecognised --*-pathspecs flag: unknown mode",
              "git --literal-pathspecs --future-pathspecs checkout '*.txt'", d, True)
        untracked(d)
        check("--no-literal: clean -f",
              "git --literal-pathspecs --no-literal-pathspecs clean -f 'new*'", d, True)
        check("icase: clean -f", "git --icase-pathspecs clean -f NEW.TXT", d, True)
        os.remove(os.path.join(d, "new.txt"))

        # --- gap 2: --pathspec-from-file reads paths the guard cannot see -> all paths
        check("pff: checkout separate value", "git checkout --pathspec-from-file list.txt",
              d, True, ("script", "dispatcher"))
        check("pff: checkout = value", "git checkout --pathspec-from-file=list.txt", d, True)
        check("pff: checkout <tree-ish>", "git checkout HEAD --pathspec-from-file=list.txt",
              d, True)
        check("pff: checkout abbreviated", "git checkout --pathspec-fr=list.txt", d, True)
        check("pff: checkout abbreviated, separate value", "git checkout --pathspec-fr list.txt",
              d, True)
        check("pff: restore separate value", "git restore --pathspec-from-file list.txt", d, True)
        check("pff: restore = value", "git restore --pathspec-from-file=list.txt", d, True)
        check("pff: restore stdin", "git restore --pathspec-from-file=- < list.txt", d, True)
        check("pff: restore --source", "git restore --source=HEAD --pathspec-from-file=list.txt",
              d, True)
        check("pff: restore --staged only", "git restore --staged --pathspec-from-file=list.txt",
              d, False)
        # REFUTE 2026-12-12: "every path" was `:/`, which literal mode reads as a file name.
        check("pff: literal-mode checkout",
              "git --literal-pathspecs checkout --pathspec-from-file=list.txt", d, True)
        check("pff: literal-mode restore (env)",
              "GIT_LITERAL_PATHSPECS=1 git restore --pathspec-from-file=list.txt", d, True)
        check("pff: literal-mode restore --source",
              "git --literal-pathspecs restore -s HEAD --pathspec-from-file=list.txt", d, True)
        # REFUTE 2026-12-12 (regression on #533's base): a prefix value the SHELL expands
        # reached the probe as literal text, failed as a boolean and the guard allowed.
        check("expanded prefix value $V", "GIT_ICASE_PATHSPECS=$V git checkout a.txt", d, True)
        check("expanded prefix value ${V}", "GIT_ICASE_PATHSPECS=${V} git checkout a.txt", d,
              True)
        # REFUTE 2026-12-12 (round 3, regressions on #533's base): the unknown-mode clean
        # probe dropped the pathspecs, which NARROWS `git clean` to the current directory
        # (and skips untracked directories) instead of widening it.
        sub = os.path.join(d, "sub")
        untracked(d, "junk.txt")
        check("unknown mode: clean outside the cwd",
              "GIT_ICASE_PATHSPECS=$V git clean -f ../junk.txt", sub, True)
        check("unknown mode: clean -f :/ from a subdirectory",
              "GIT_LITERAL_PATHSPECS=$V git clean -f :/", sub, True)
        check("unknown mode: mention elsewhere, clean outside the cwd",
              "echo GIT_LITERAL_PATHSPECS; git clean -f ../junk.txt", sub, True)
        os.remove(os.path.join(d, "junk.txt"))
        os.remove(os.path.join(d, "list.txt"))
        check("unknown mode: clean with nothing untracked",
              "GIT_ICASE_PATHSPECS=$V git clean -f ../junk.txt", sub, False)
        os.makedirs(os.path.join(d, "newdir"))
        untracked(d, os.path.join("newdir", "w.txt"))
        check("unknown mode: clean a file in an untracked directory",
              "GIT_ICASE_PATHSPECS=$V git clean -f newdir/w.txt", d, True)
        shutil.rmtree(os.path.join(d, "newdir"))
        # REFUTE 2026-12-12 (round 4, regression on #533's base): the whole-repo dry run
        # reports an ignored `build/`, not the protected `build/.env` the command names.
        with open(os.path.join(d, ".git", "info", "exclude"), "a") as f:
            f.write("\nbuild/\n")
        os.makedirs(os.path.join(d, "build"))
        untracked(d, os.path.join("build", ".env"))
        check("ignored .env: default mode", "git clean -fx build/.env", d, True)
        check("ignored .env: unknown mode", "GIT_ICASE_PATHSPECS=$V git clean -fx build/.env",
              d, True)
        check("ignored .env: unknown mode, from a subdirectory",
              "export GIT_ICASE_PATHSPECS=1; git clean -fdx ../build/.env", sub, True)
        check("ignored .env: unknown mode, glob",
              "GIT_LITERAL_PATHSPECS=$V git clean -fdx '*.env'", d, True)
        check("ignored .env: unknown mode, other case",
              "export GIT_ICASE_PATHSPECS=1; git clean -fx BUILD/.ENV", d, True)
        os.remove(os.path.join(d, "build", ".env"))
        untracked(d, os.path.join("build", "o.txt"))
        check("ignored build output, no pathspec: unknown mode",
              "GIT_ICASE_PATHSPECS=$V git clean -fdx -e list.txt", d, False)
        shutil.rmtree(os.path.join(d, "build"))
        with open(os.path.join(d, "list.txt"), "w") as f:
            f.write("a.txt\n")
        # Windows env names are case-insensitive: two spellings of one variable leave the
        # value git reads undecidable here, so the mode is unknown.
        check("case-variant duplicate: literal",
              "GIT_LITERAL_PATHSPECS=0 git_literal_pathspecs=1 git checkout '*.txt'", d, True)
        check("case-variant duplicate: noglob restore",
              "GIT_NOGLOB_PATHSPECS=0 git_noglob_pathspecs=1 git restore '*.txt'", d, True)
        check("case-variant duplicate: icase",
              "GIT_ICASE_PATHSPECS=1 git_icase_pathspecs=0 git checkout A.TXT", d, True)
        # RESIDUAL (pre-existing, parse lib): `=$(echo 1) git ...` / `` =`echo 1` git ... ``
        # split at the space inside the substitution, so the segment is not read as git at
        # all; both #533's base and this change allow them.

        # --- gap 3: -b/-B inside a short cluster
        check("-qb new branch", "git checkout -qb feat/y", d, False)
        check("-qB new branch", "git checkout -qB feat/z", d, False)
        check("-qb new branch at HEAD", "git checkout -qb feat/w HEAD", d, False)
        check("-qbf: a branch named f, not -f", "git checkout -qbf", d, False)
        check("-qb: a branch named like the dirty file", "git checkout -qb a.txt", d, False)
        check("-f -b discards the dirty tree", "git checkout -f -b feat/v", d, True)
        check("-fb discards the dirty tree", "git checkout -fb feat/u", d, True)
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    pathspec_mode_checks()
    d = make_repo()
    try:
        # --- clean tree: nothing to lose -> ALLOW everything
        check("clean checkout --", "git checkout -- a.txt", d, False)
        check("clean reset --hard", "git reset --hard", d, False)
        check("clean clean -fd", "git clean -fd", d, False)

        dirty(d)
        # --- dirty tracked file
        check("checkout -- dirty", "git checkout -- a.txt", d, True, ("script", "dispatcher"))
        check("checkout -- other clean path", "git checkout -- b.txt", d, False)
        check("checkout .", "git checkout .", d, True)
        check("checkout HEAD -- p", "git checkout HEAD -- a.txt", d, True)
        check("checkout -f", "git checkout -f main", d, True)
        check("restore worktree", "git restore a.txt", d, True)
        check("restore --staged only", "git restore --staged a.txt", d, False)
        check("restore clean path", "git restore b.txt", d, False)
        check("switch --discard-changes", "git switch --discard-changes main", d, True)
        check("reset --hard", "git reset --hard", d, True, ("script", "dispatcher"))
        check("reset --soft", "git reset --soft HEAD", d, False)
        check("chained after cd", "cd %s && git reset --hard HEAD" % d.replace("\\", "/"),
              tempfile.gettempdir(), True)
        check("git -C", "git -C %s checkout -- a.txt" % d.replace("\\", "/"),
              tempfile.gettempdir(), True)
        check("newline segment", "git status\ngit checkout -- a.txt", d, True)
        # --- non-destructive / look-alikes
        check("plain branch switch", "git checkout -b feat/x", d, False)
        check("echo mention", "echo 'git reset --hard'", d, False)
        check("status", "git status --short", d, False)
        check("stash push (keeps work)", "git stash push -m t -- a.txt", d, False)

        # --- REFUTE regressions (2026-09-22)
        # HIGH: an unresolvable/msys/~ cd must NOT fall back to probing the old cwd.
        check("cd msys path, dirty cwd", "cd /c/Windows && git reset --hard", d, False)
        check("cd ~ nonexistent", "cd ~/definitely-not-here-xyz && git checkout -- a.txt", d, False)
        msys = "/" + d[0].lower() + d[2:].replace("\\", "/")
        check("cd msys INTO dirty repo", "cd %s && git reset --hard" % msys,
              tempfile.gettempdir(), True)
        check("git -C msys path", "git -C %s checkout -- a.txt" % msys, tempfile.gettempdir(), True)
        # MED: checkout <file> / checkout <treeish> <file> without `--`
        check("checkout <file>", "git checkout a.txt", d, True)
        check("checkout HEAD <file>", "git checkout HEAD a.txt", d, True)
        check("checkout clean <file>", "git checkout b.txt", d, False)
        # Audit 2026-11-23 #11 (destructive-git-checkout-glob-bypass): without `--`, a positional
        # that is not a ref is a PATHSPEC even when no file by that exact name exists -- git
        # expands globs and magic pathspecs and overwrites the dirty matches.
        check("checkout '<glob>' (no --) over a dirty match", "git checkout '*.txt'", d, True)
        check("checkout HEAD '<glob>' (no --)", "git checkout HEAD '*.txt'", d, True)
        check("checkout magic :(glob) pathspec", "git checkout ':(glob)*.txt'", d, True)
        check("checkout '<glob>' + -q", "git checkout -q 'a*'", d, True)
        check("checkout glob matching only clean files", "git checkout HEAD 'b*'", d, False)
        check("checkout glob matching nothing", "git checkout '*.md'", d, False)
        check("checkout unknown name (not a ref, no match)", "git checkout no-such-thing", d, False)
        check("checkout existing branch (plain switch)", "git checkout main", d, False)
        # REFUTE 2026-12-11: only the FIRST positional can be the source, so only it is
        # rev-parsed; one subprocess per positional let ~400 pathspecs run into the timeout
        # and fail open. The verdict alone is load-dependent, so bound the time too (18 s
        # before the fix on the reference machine; one rev-parse after it).
        t0 = time.time()
        check("checkout 400 pathspecs over a dirty match",
              "git checkout " + " ".join(["'*.txt'"] * 400), d, True)
        if time.time() - t0 > 8:
            FAILS.append("checkout 400 pathspecs: %.1fs (> 8 s budget -- per-positional "
                         "rev-parse is back)" % (time.time() - t0))

        git(d, "checkout", "--", "a.txt")
        # MED: staged-only change -- index->worktree restore loses nothing
        dirty(d)
        git(d, "add", "a.txt")
        check("staged-only restore", "git restore a.txt", d, False)
        check("staged-only checkout --", "git checkout -- a.txt", d, False)
        check("staged-only checkout HEAD --", "git checkout HEAD -- a.txt", d, True)
        # REFUTE 2026-12-11: the source may be ANY tree-ish, not only a commit. A tree source
        # (`HEAD^{tree}`) misread as a pathspec downgraded the check to unstaged-only, so a
        # staged change was overwritten with no block.
        check("staged-only checkout <tree> <file> (no --)", "git checkout 'HEAD^{tree}' a.txt",
              d, True)
        check("staged-only checkout <tree> '<glob>' (no --)",
              "git checkout 'HEAD^{tree}' '*.txt'", d, True)
        check("staged-only checkout <commit> <file> (no --)", "git checkout HEAD a.txt", d, True)
        check("staged-only checkout :/<regex> source (no --)", "git checkout ':/init' a.txt",
              d, True)
        check("staged-only checkout <rev>:<path> tree source (no --)",
              "git checkout 'HEAD:' a.txt", d, True)
        check("checkout <tree> alone (git refuses; nothing to restore)",
              "git checkout 'HEAD^{tree}'", d, False)
        check("staged-only reset --hard", "git reset --hard", d, True)
        git(d, "reset", "-q", "--hard")

        untracked(d)
        # --- untracked only: reset --hard keeps untracked files; clean -f deletes them
        check("reset --hard w/ only untracked", "git reset --hard", d, False)
        check("clean -f untracked", "git clean -f", d, True)
        check("clean -fd untracked", "git clean -fd", d, True)
        check("clean -n dry run", "git clean -n", d, False)
        # REVIEW MED-2: ignored build artifacts are not uncommitted work.
        os.remove(os.path.join(d, "new.txt"))
        with open(os.path.join(d, ".gitignore"), "w") as f:
            f.write("*.log\n")
        git(d, "add", ".gitignore")
        git(d, "commit", "-qm", "ignore")
        with open(os.path.join(d, "build.log"), "w") as f:
            f.write("x\n")
        check("clean -fdX ignored only", "git clean -fdX", d, False)
        check("clean -fdx ignored only", "git clean -fdx", d, False)
        untracked(d)
        check("clean -fdx ignored + untracked", "git clean -fdx", d, True)

        # AUDIT M01 (2026-11-12): an ignored file whose NAME is sensitive (.env, credentials,
        # password, confidential-terms.json) is never "just build output" -- in ANY repo.
        os.remove(os.path.join(d, "new.txt"))
        with open(os.path.join(d, ".gitignore"), "w") as f:
            f.write("*.log\n.env\n")
        git(d, "add", ".gitignore")
        git(d, "commit", "-qm", "ignore env")
        with open(os.path.join(d, ".env"), "w") as f:
            f.write("SYNTHETIC=1\n")
        check("clean -fdX ignored .env (sensitive name)", "git clean -fdX", d, True,
              ("script", "dispatcher"))
        check("clean -fdx ignored .env (sensitive name)", "git clean -fdx", d, True)
        os.remove(os.path.join(d, ".env"))
        check("clean -fdX ignored build output still allowed", "git clean -fdX", d, False)
        claude_home_checks()
        memory_checkout_checks()
        timeout_checks()

        # --- override token (60 min, multi-use) lets it through
        tokdir = tempfile.mkdtemp(prefix="dgg-sess-")
        os.environ["ORA_OVERRIDE_SESSIONS_DIR"] = tokdir
        od = os.path.join(tokdir, "dgg-test-session", "overrides")
        os.makedirs(od)
        with open(os.path.join(od, "allow-destructive-git"), "w") as f:
            f.write("scope: destructive-git\nsession: dgg-test-session\nreason: test\n")
        check("override grants", "git clean -f", d, False)
        os.environ.pop("ORA_OVERRIDE_SESSIONS_DIR", None)
        shutil.rmtree(tokdir, ignore_errors=True)

        # --- not a repo: no information -> ALLOW
        nd = tempfile.mkdtemp(prefix="dgg-norepo-")
        check("non-repo", "git reset --hard", nd, False)
        shutil.rmtree(nd, ignore_errors=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    if FAILS:
        print("FAIL (%d):" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("destructive-git-guard: all checks passed")


if __name__ == "__main__":
    main()
