"""Standalone test for hooks/worktree-isolation-guard.py.

WHAT THIS GUARD ENFORCES (OI-252): CLAUDE.md's single-writer rule -- "Shared-checkout =
SINGLE-WRITER before editing any shared single-instance file/repo under ~/.claude ...
isolate via a worktree". A blast-radius commit made from the MAIN checkout of a shared ORA
repo is blocked; the same commit from a linked worktree is allowed.

DESIGN HISTORY -- this replaces a session-branch-record design that an adversarial refute
pass killed on 2026-09-10. That design tried to model "a branch this session established"
and produced four HIGH defects: keyed per session rather than per (session, repo); no
notion of "established", so `git checkout -b` and `git worktree add -b` -- the guard's own
remediation -- both false-blocked; and an inversion where a session whose first commit
landed on the parked peer branch recorded THAT as canonical. The worktree signal needs no
state at all, so that entire failure class is gone.

C1 REGRESSION (the critical defect that pass found): the guard must sys.exit(2) INSIDE
main(). pretooluse-dispatcher runs guards IN-PROCESS first and reads rc only from
SystemExit -- a returned value is silently discarded, so a `return 2` guard prints
"BLOCKED" to stderr and ALLOWS the commit. Test "C1" below drives the dispatcher path
rather than spawning the script, because spawning is exactly how that escaped review.
"""
import json, os, subprocess, sys, tempfile, shutil
import private_temp  # noqa: F401  (removes this run's temp files on exit)

# Token tests need a session kind that may spend one. Without this, a run from a Desktop session
# has no record for the made-up session ids below, and every token is refused (fail closed).
os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
os.environ["ORA_SESSION_STORE_DIRS"] = os.path.join(tempfile.gettempdir(), "ora-no-session-store")

_GIT_LEAK_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                  "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX")
for _v in _GIT_LEAK_VARS:
    os.environ.pop(_v, None)


def _clean_env():
    env = dict(os.environ)
    for _v in _GIT_LEAK_VARS:
        env.pop(_v, None)
    return env


HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(HOOKS, "worktree-isolation-guard.py")
HYGIENE = os.path.join(HOOKS, "commit-hygiene-guard.py")
PY = sys.executable

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  [PASS] %s" % name)
    else:
        print("  [FAIL] %s %s" % (name, detail))
        FAILS.append(name)


def git(repo, *a):
    return subprocess.run(("git",) + a, cwd=repo, capture_output=True, text=True,
                          env=_clean_env())


SESS_TMP = tempfile.mkdtemp(prefix="wig-sessions-")


def _env(repo_root, sessions_dir=None):
    env = _clean_env()
    # Test seam: which roots count as ORA shared checkouts (signal c).
    env["WORKTREE_ISOLATION_SHARED_ROOTS"] = repo_root
    env["ORA_OVERRIDE_SESSIONS_DIR"] = sessions_dir or SESS_TMP
    return env


def run_guard(cmd, cwd, repo_root, session="testsess", sessions_dir=None, tool="Bash"):
    payload = {"tool_name": tool, "tool_input": {"command": cmd},
               "cwd": cwd, "session_id": session}
    p = subprocess.run([PY, GUARD], input=json.dumps(payload), capture_output=True,
                       text=True, env=_env(repo_root, sessions_dir))
    return p.returncode, (p.stderr or "")


def make_repo(tmp, name="repo"):
    repo = os.path.join(tmp, name)
    os.makedirs(os.path.join(repo, "hooks"))
    os.makedirs(os.path.join(repo, "src", "hooks"))
    os.makedirs(os.path.join(repo, "docs"))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@t.t")
    git(repo, "config", "user.name", "t")
    for rel in ("hooks/some-guard.py", "src/hooks/useThing.ts", "docs/notes.md",
                "CLAUDE.md", "plain.txt"):
        with open(os.path.join(repo, rel), "w", encoding="utf-8") as fh:
            fh.write("v1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


def edit(repo, rel, body="v2\n"):
    with open(os.path.join(repo, rel), "w", encoding="utf-8") as fh:
        fh.write(body)


def stage(repo, rel, body="v2\n"):
    edit(repo, rel, body)
    git(repo, "add", "--", rel)


print("== signal (b): main checkout vs linked worktree ==")
tmp = tempfile.mkdtemp()
try:
    repo = make_repo(tmp)
    stage(repo, "hooks/some-guard.py")
    rc, err = run_guard("git commit -m x", repo, repo)
    check("1 blocks blast-radius commit from MAIN checkout",
          rc == 2 and "BLOCKED (worktree-isolation-guard)" in err,
          "rc=%s err=%r" % (rc, err[:200]))

    wt = os.path.join(tmp, "wt1")
    git(repo, "worktree", "add", "-q", "-b", "feat/x", wt)
    stage(wt, "hooks/some-guard.py", "v3\n")
    rc, err = run_guard("git commit -m x", wt, repo)
    check("2 ALLOWS the same commit from a linked WORKTREE", rc == 0,
          "rc=%s err=%r" % (rc, err[:300]))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("== signal (a): blast-radius scoping, root-anchored ==")
tmp = tempfile.mkdtemp()
try:
    repo = make_repo(tmp)
    stage(repo, "docs/notes.md")
    rc, err = run_guard("git commit -m x", repo, repo)
    check("3 allows non-blast-radius commit from main checkout", rc == 0,
          "rc=%s err=%r" % (rc, err[:200]))

    git(repo, "reset", "-q", "--hard", "HEAD")
    stage(repo, "src/hooks/useThing.ts")
    rc, err = run_guard("git commit -m x", repo, repo)
    check("4 src/hooks/ is NOT blast radius (root-anchored)", rc == 0,
          "rc=%s err=%r" % (rc, err[:200]))

    git(repo, "reset", "-q", "--hard", "HEAD")
    stage(repo, "CLAUDE.md")
    rc, err = run_guard("git commit -m x", repo, repo)
    check("5 CLAUDE.md IS blast radius (the OI-247 shape)",
          rc == 2 and "BLOCKED" in err, "rc=%s err=%r" % (rc, err[:200]))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("== H4: staging forms the incident actually used ==")
tmp = tempfile.mkdtemp()
try:
    repo = make_repo(tmp)
    edit(repo, "hooks/some-guard.py")
    rc, err = run_guard("git add -A && git commit -m x", repo, repo)
    check("6 catches `git add -A && git commit` (nothing staged yet)",
          rc == 2 and "BLOCKED" in err, "rc=%s err=%r" % (rc, err[:200]))

    git(repo, "reset", "-q", "--hard", "HEAD")
    edit(repo, "hooks/some-guard.py")
    rc, err = run_guard("git add hooks/some-guard.py && git commit -m x", repo, repo)
    check("7 catches `git add <path> && git commit`",
          rc == 2 and "BLOCKED" in err, "rc=%s err=%r" % (rc, err[:200]))

    git(repo, "reset", "-q", "--hard", "HEAD")
    edit(repo, "hooks/some-guard.py")
    rc, err = run_guard("git commit -am x", repo, repo)
    check("8 catches `commit -am`", rc == 2 and "BLOCKED" in err,
          "rc=%s err=%r" % (rc, err[:200]))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("== signal (c): only ORA shared checkouts ==")
tmp = tempfile.mkdtemp()
try:
    repo = make_repo(tmp)
    other = make_repo(tmp, name="unrelated")
    stage(other, "hooks/some-guard.py")
    # shared-roots names only `repo`, so `other` is out of scope entirely.
    rc, err = run_guard("git commit -m x", other, repo)
    check("9 unrelated repo with a hooks/ dir is untouched", rc == 0,
          "rc=%s err=%r" % (rc, err[:200]))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("== audit #9: the repo is the one the COMMIT lands in, not the payload cwd ==")
tmp = tempfile.mkdtemp()
try:
    repo = make_repo(tmp)
    other = make_repo(tmp, name="other")
    wt = os.path.join(tmp, "wt 9")
    git(repo, "worktree", "add", "-q", "-b", "feat/nine", wt)
    stage(repo, "hooks/some-guard.py")       # a peer session's staged change
    stage(wt, "hooks/some-guard.py", "v3\n")
    R, W, O = (x.replace("\\", "/") for x in (repo, wt, other))
    msys = "/" + R[0].lower() + R[2:] if R[1:2] == ":" else R
    ps = repo.replace("/", "\\")

    def case(name, want, cmd, cwd=other, tool="Bash"):
        rc, err = run_guard(cmd, cwd, repo, tool=tool)
        ok = (rc == 2 and "BLOCKED (worktree-isolation-guard)" in err) if want else rc == 0
        check(name, ok, "rc=%s err=%r" % (rc, err[:200]))

    case("9a cd <shared> && git commit", True, "cd %s && git commit -m x" % R)
    case("9b git -C <shared> commit", True, "git -C %s commit -m x" % R)
    case("9c cd; newline and Git Bash path", True, "cd %s\ngit commit -m x" % msys)
    case("9d relative cd", True, "cd ../repo; git commit -m x")
    case("9e relative -C after cd", True, "cd .. && git -C repo commit -m x")
    case("9f variable set in the command", True, 'R=%s; git -C "$R" commit -m x' % R)
    case("9g pushd", True, "pushd %s && git commit -m x" % R)
    case("9h cd with || guard", True, "cd %s || exit 1; git commit -m x" % R)
    case("9i subdirectory of the shared checkout", True, "cd %s/docs && git commit -m x" % R)
    case("9j -c option beside -C", True, "git -c user.name=t -C %s commit -m x" % R)
    case("9k heredoc message", True,
         "cd %s && git commit -m \"$(cat <<'EOF'\nfix: it's (done)\n\ncd /nowhere\nEOF\n)\"" % R)
    case("9l earlier -C elsewhere does not hide a commit here", True,
         "git -C \"%s\" status && git commit -m x" % W, cwd=repo)
    case("9m a subshell cd does not outlive the subshell", True,
         "(cd \"%s\" && git status); git commit -m x" % W, cwd=repo)
    case("9n the shared commit among several", True,
         "git -C %s commit -m x; git -C %s commit -m y" % (R, O))
    case("9o PowerShell Set-Location", True, "Set-Location '%s'; git commit -m x" % ps,
         tool="PowerShell")
    case("9p PowerShell -C with backslashes", True, "git -C %s commit -m x" % ps,
         tool="PowerShell")
    case("9q PowerShell variable", True, "$r = '%s'; git -C $r commit -m x" % ps,
         tool="PowerShell")

    case("9r cd <worktree> from the shared checkout is the remediation", False,
         "cd \"%s\" && git commit -m x" % W, cwd=repo)
    case("9s git -C <worktree> from the shared checkout", False,
         "git -C \"%s\" commit -m x" % W, cwd=repo)
    case("9t variable naming the worktree", False,
         "WT=\"%s\"; cd \"$WT\" && git add -A && git commit -m x" % W, cwd=repo)
    case("9u subshell in the worktree", False,
         "(cd \"%s\" && git commit -m x)" % W, cwd=repo)
    case("9v commit elsewhere after visiting the shared checkout", False,
         "cd %s && git status && cd %s && git commit -m x" % (R, O))
    case("9w unresolvable directory is no information", False,
         "cd \"$NO_SUCH_VAR_9\" && git commit -m x")
    case("9x popd returns", False, "pushd %s && popd && git commit -m x" % R)
    case("9y a message that names the command", False,
         "git commit -m 'cd %s && git commit'" % R)
    case("9z mention without a commit", False, "git -C %s log --grep commit" % R)

    case("9F unresolvable directory does not fall back to the shared cwd", False,
         "cd \"$NO_SUCH_VAR_9\" && git commit -m x", cwd=repo)
    case("9G a $(...) value does not end the subshell", False,
         "(cd \"%s\" && git commit -m \"$(date)\" && git commit -m y)" % W, cwd=repo)
    case("9H pathspec after a multi-line message is kept", False,
         "cd %s && git commit -m \"$(cat <<'EOF'\na\n\nb\nEOF\n)\" -- docs/notes.md" % R)

    # Review round 1: subshells that end in a redirect, both directions.
    for n, tail in enumerate(("2>&1 | tail -3;", "> out.txt;", ">/dev/null &&", "2>/dev/null;")):
        case("9I%d redirected worktree subshell, commit in shared" % n, True,
             "(cd \"%s\" && git status) %s git commit -m x" % (W, tail), cwd=repo)
        case("9J%d redirected shared subshell, commit in worktree" % n, False,
             "(cd %s && git status) %s git commit -m x" % (R, tail), cwd=wt)
    case("9K redirect glued to the subshell", True,
         "(cd \"%s\" && git diff)>/dev/null; git commit -m x" % W, cwd=repo)
    case("9L array literal inside a worktree subshell", False,
         "(cd \"%s\" && a=(x y) && git commit -m x)" % W, cwd=repo)
    case("9M if-wrapped subshell", False,
         "if (cd \"%s\" && git commit -m x); then echo ok; fi" % W, cwd=repo)
    case("9N cd to the repo root", True,
         'cd "$(git rev-parse --show-toplevel)" && git commit -m x', cwd=repo)
    case("9O repo root in a variable", True,
         'R=$(git rev-parse --show-toplevel); git -C "$R" commit -m x', cwd=repo)
    case("9P repo root of the worktree", False,
         'cd "%s" && cd "$(git rev-parse --show-toplevel)" && git commit -m x' % W, cwd=repo)
    case("9Q cd - returns", True, "cd docs && ls && cd - && git commit -m x", cwd=repo)
    case("9R cd - back to a worktree", False, "cd %s && cd - && git commit -m x" % R, cwd=wt)
    case("9S a cd that fails stays put", True,
         "cd no-such-dir 2>/dev/null || true; git commit -m x", cwd=repo)
    case("9T a directory this command creates", False,
         "git worktree add ../new9 -b n9 && cd ../new9 && git commit -m x", cwd=repo)
    case("9U $PWD", True, 'git -C "$PWD" commit -m x', cwd=repo)
    case("9V quoted multi-line text is not commands", False,
         "gh pr create --body \"steps\ncd %s\ngit commit -m x\n\"" % R, cwd=wt)
    case("9W quoted cd line before a real commit", True,
         "echo \"a\ncd %s\n\"; git commit -m x" % W, cwd=repo)
    case("9X comment apostrophe does not swallow the commit", True,
         "# don't\ncd %s\ngit commit -m x" % R)
    tail = os.path.basename(repo)
    parent = os.path.dirname(repo)
    case("9Y PowerShell variable built from another", True,
         "$b = '%s'; [string]$Repo = \"$b\\%s\"; git -C $repo commit -m x" % (parent, tail),
         tool="PowerShell")
    case("9Z PowerShell variable assigned twice is unknown", False,
         "$r = '%s'; $r = '%s'; git -C $r commit -m x" % (ps, other), tool="PowerShell")
    case("9c2 two comment apostrophes do not join the lines between them", True,
         "# don't\ncd %s\n# it's\ngit commit -m x" % R)
    case("9d2 a later PowerShell assignment does not apply to an earlier commit", False,
         "$r = '%s'; git -C $r commit -m x; $r = '%s'" % (other, ps), tool="PowerShell")
    case("9e2 unquoted PowerShell backslash path out of the shared checkout", False,
         "Set-Location %s; git commit -m x" % os.path.relpath(other, repo).replace("/", "\\"),
         cwd=repo, tool="PowerShell")
    # Review round 2.
    for n, sep in enumerate(("; ", "\n")):
        case("9f2%d PowerShell repo root without parentheses" % n, True,
             "$root = git rev-parse --show-toplevel%sSet-Location $root%sgit commit -m x" % (sep, sep),
             cwd=repo, tool="PowerShell")
    case("9g2 PowerShell repo root, git -C, from a subfolder", True,
         "$root = git rev-parse --show-toplevel\ngit -C $root commit -m x",
         cwd=os.path.join(repo, "docs"), tool="PowerShell")
    case("9h2 PowerShell command output is not a path", False,
         "$old = Get-Location; Set-Location '%s'; git pull; Set-Location $old; git commit -m x" % ps,
         cwd=wt, tool="PowerShell")
    case("9i2 PowerShell computed cd target is unknown", False,
         "Set-Location '%s'; Set-Location (Join-Path 'a' 'b'); git commit -m x" % ps,
         cwd=wt, tool="PowerShell")
    case("9j2 an unquoted multi-word $(...) clears the old value", False,
         "R=%s; ls $R; R=$(git -C \"%s\" rev-parse --show-toplevel); cd $R; git commit -m x" % (R, W),
         cwd=wt)
    case("9k2 a Git Bash mount is not a failed cd", False, "cd /no-such-mount/x && git commit -m x", cwd=repo)
    case("9l2 PowerShell variable copied from a variable", True,
         "$b = '%s'; $a = $b; git -C $a commit -m x" % ps, tool="PowerShell")
    case("9a2 PowerShell relative worktree path from the shared checkout", False,
         "Set-Location '..\\wt 9'; git commit -m x", cwd=repo, tool="PowerShell")
    case("9b2 computed directory is no information", False,
         'git -C "$(cat where.txt)" commit -m x', cwd=repo)

    git(repo, "reset", "-q", "--hard", "HEAD")
    edit(repo, "hooks/some-guard.py", "v4\n")
    case("9A add by a path relative to the cd", True,
         "cd %s/hooks && git add some-guard.py && git commit -m x" % R)
    case("9B pathspec relative to the cd", True,
         "cd %s/hooks && git commit -m x -- some-guard.py" % R)
    case("9C add . is limited to the directory it runs in", False,
         "cd %s/docs && git add . && git commit -m x" % R)
    case("9D an add in another repo is not this commit's", False,
         "git -C \"%s\" add -A && git -C %s commit --allow-empty -m x" % (W, R))
    case("9E add and commit both by -C", True,
         "git -C %s add -A && git -C %s commit -m x" % (R, R))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("== fail-open contract ==")
tmp = tempfile.mkdtemp()
try:
    notrepo = os.path.join(tmp, "notarepo")
    os.makedirs(notrepo)
    rc, err = run_guard("git commit -m x", notrepo, notrepo)
    check("10 non-repo fails OPEN", rc == 0, "rc=%s err=%r" % (rc, err[:200]))

    repo = make_repo(tmp)
    stage(repo, "hooks/some-guard.py")
    rc, err = run_guard("git status", repo, repo)
    check("11 non-commit command ignored", rc == 0, "rc=%s" % rc)

    p = subprocess.run([PY, GUARD], input="not json at all", capture_output=True,
                       text=True, env=_env(repo))
    check("12 garbage stdin fails OPEN", p.returncode == 0, "rc=%s" % p.returncode)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("== override ==")
tmp = tempfile.mkdtemp()
try:
    repo = make_repo(tmp)
    sess = tempfile.mkdtemp(prefix="wig-o-")
    stage(repo, "hooks/some-guard.py")
    rc, err = run_guard("git commit -m x", repo, repo, session="ov", sessions_dir=sess)
    check("13a blocked without override",
          rc == 2 and "BLOCKED (worktree-isolation-guard)" in err,
          "rc=%s err=%r" % (rc, err[:200]))

    od = os.path.join(sess, "ov", "overrides")
    os.makedirs(od, exist_ok=True)
    with open(os.path.join(od, "allow-shared-checkout-commit"), "w",
              encoding="utf-8") as fh:
        fh.write("scope: shared-checkout-commit\nsession: ov\nreason: test\n")
    rc, err = run_guard("git commit -m x", repo, repo, session="ov", sessions_dir=sess)
    check("13b override token permits the commit", rc == 0,
          "rc=%s err=%r" % (rc, err[:300]))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("== C1 REGRESSION: must block through the DISPATCHER's in-process path ==")
tmp = tempfile.mkdtemp()
try:
    import importlib.util
    repo = make_repo(tmp)
    stage(repo, "hooks/some-guard.py")
    spec = importlib.util.spec_from_file_location(
        "_disp", os.path.join(HOOKS, "pretooluse-dispatcher.py"))
    disp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(disp)

    payload = {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"},
               "cwd": repo, "session_id": "dispsess"}
    saved = {k: os.environ.get(k) for k in
             ("WORKTREE_ISOLATION_SHARED_ROOTS", "ORA_OVERRIDE_SESSIONS_DIR")}
    os.environ["WORKTREE_ISOLATION_SHARED_ROOTS"] = repo
    os.environ["ORA_OVERRIDE_SESSIONS_DIR"] = SESS_TMP
    try:
        # run_guard(name, raw) takes raw payload BYTES -- the dispatcher reads
        # sys.stdin.buffer.read() and _StdinShim is typed `raw: bytes`. Passing str
        # makes the in-process shim raise TypeError and the subprocess fallback hang
        # with an unclosed stdin until the 60s timeout, which looks exactly like a
        # broken guard. Returns (rc, stdout, stderr, mode).
        rc, _out, gerr, mode = disp.run_guard("worktree-isolation-guard",
                                              json.dumps(payload).encode("utf-8"))
        check("C1 dispatcher in-process path yields rc=2 (not a discarded return)",
              rc == 2, "rc=%r mode=%r err=%r" % (rc, mode, gerr[:200]))
        # The defect was specifically that in-process dispatch discarded a returned
        # value. Assert the block came from THAT path, not a subprocess fallback.
        check("C1b block is produced by the in-process path itself",
              rc == 2 and mode == "inprocess", "rc=%r mode=%r" % (rc, mode))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("== M2 FIX: commit-hygiene-guard warn-only, asserted BEHAVIOURALLY ==")
tmp = tempfile.mkdtemp()
try:
    repo = make_repo(tmp)
    stage(repo, "hooks/some-guard.py")
    hsess = tempfile.mkdtemp(prefix="wig-h-")
    payload = {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"},
               "cwd": repo, "session_id": "hyg"}
    env = _clean_env()
    env["COMMIT_HYGIENE_SESSIONS_DIR"] = hsess
    p = subprocess.run([PY, HYGIENE], input=json.dumps(payload), capture_output=True,
                       text=True, env=env)
    dec = ""
    if p.stdout.strip():
        try:
            dec = (json.loads(p.stdout).get("hookSpecificOutput") or {}).get(
                "permissionDecision") or ""
        except Exception:
            dec = "<unparseable>"
    # Substring inspection of the source is theatre -- a refute pass showed a real
    # sys.exit(2) inserted into hygiene's main() left such assertions green. RUN it.
    check("14 commit-hygiene-guard exits 0 and decides 'allow'",
          p.returncode == 0 and dec == "allow",
          "rc=%s dec=%r" % (p.returncode, dec))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

shutil.rmtree(SESS_TMP, ignore_errors=True)

print("")
if FAILS:
    print("FAILED: %d" % len(FAILS))
    for f in FAILS:
        print("  - %s" % f)
    sys.exit(1)
print("ALL PASS")
