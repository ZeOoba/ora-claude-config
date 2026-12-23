"""Standalone test for hooks/destructive-git-guard.py: paths the SHELL rewrites.

Git Bash hands `/c/x` to git as `C:/x`, and the shell expands `~`, `$HOME`, `$PWD` and
variables, so the guard must probe what git receives and not only the text as typed
(_shell_args, Gabriel 2026-12-13). Kept apart from test-destructive-git-guard.py, whose
helpers it uses, so that neither file runs close to the gate's per-file time limit.
"""
import importlib.util, os, shutil, sys, tempfile, time
import private_temp  # noqa: F401  (removes this run's temp files on exit)

_spec = importlib.util.spec_from_file_location("dgg_base", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "test-destructive-git-guard.py"))
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)
FAILS, GUARD = _base.FAILS, _base.GUARD
git, dirty, untracked, check = _base.git, _base.dirty, _base.untracked, _base.check
slow_check, _is = _base.slow_check, _base._is


def shell_args_units(d):
    """_shell_args on its own: what each shell would hand git."""
    spec = importlib.util.spec_from_file_location("dgg_units", GUARD)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    old = dict(os.environ)
    os.environ.update(HOME="C:\\h", USERPROFILE="C:\\u", DGG_V="C:\\v w")
    os.environ.pop("DGG_UNSET_X", None)
    try:
        for dialect, arg, want in (
                ("bash", "/c/x", "C:/x"), ("bash", "/c", "C:/"), ("bash", "/cc/x", "/cc/x"),
                ("bash", "$DGG_V/a", "C:/v w/a"), ("bash", "${DGG_V}a", "C:/v wa"),
                ("bash", "$DGG_V-a", "C:/v w-a"), ("bash", "$DGG_Va", "$DGG_Va"),
                ("bash", "$DGG_UNSET_X/a", "$DGG_UNSET_X/a"), ("bash", "%DGG_V%/a", "%DGG_V%/a"),
                ("bash", "~/a", "C:/h/a"), ("bash", "~", "C:/h"), ("bash", "~bob/a", "~bob/a"),
                ("bash", "a~/b", "a~/b"), ("bash", "$HOME/a", "C:/h/a"),
                ("bash", "$PWD/a", "C:/p/a"), ("bash", "$PWDX/a", "$PWDX/a"),
                ("bash", "a\\*b", "a\\*b"), ("bash", "--source=$DGG_V", "--source=C:/v w"),
                ("bash", "-q", "-q"), ("bash", "HEAD~1", "HEAD~1"),
                ("powershell", "/c/x", "/c/x"), ("powershell", "$PWD\\a", "C:/p/a"),
                ("powershell", "$env:DGG_V\\a", "C:/v w/a"), ("powershell", "$PWDX", "$PWDX"),
                ("powershell", "a\\b", "a\\b")):
            got = m._shell_args([arg], "C:\\p", dialect)
            if got != [want]:
                FAILS.append("_shell_args %s %r: want %r, got %r" % (dialect, arg, want, got))
        if m._shell_args(["$PWD/a"], None, "bash") != ["$PWD/a"]:
            FAILS.append("_shell_args: $PWD expanded although the folder is unknown")
    finally:
        os.environ.clear()
        os.environ.update(old)


def shell_path_checks():
    """Paths the SHELL rewrites before git sees them (Gabriel 2026-12-13): Git Bash turns
    `/c/x` into `C:/x`, and bash expands `~`, `$HOME`, `$PWD` and exported variables. The
    guard used to probe the text as typed, found nothing, and allowed the overwrite."""
    home = tempfile.mkdtemp(prefix="dgg-home-")
    d = os.path.join(home, "repo")
    os.makedirs(os.path.join(d, "sub"))
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.email", "t@t")
    git(d, "config", "user.name", "t")
    git(d, "config", "core.autocrlf", "false")
    for n in ("a.txt", "b.txt", "sub/c.txt"):
        with open(os.path.join(d, n), "w") as f:
            f.write("v1\n")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    env = dict(os.environ, HOME=home, USERPROFILE=home, DGG_REPO=d)
    real = os.path.realpath(d).replace("\\", "/")
    msys = "/" + real[0].lower() + real[2:]
    roots = [("/c/", msys), ("/C/", "/" + real[0].upper() + real[2:]), ("~", "~/repo"),
             ("$HOME", "$HOME/repo"), ("${HOME}", '"${HOME}/repo"'), ("$PWD", "$PWD"),
             ("$VAR", "$DGG_REPO"), ("C:/", real)]
    both = ("script", "dispatcher")
    try:
        dirty(d)
        for label, root in roots:
            for form in ("git checkout %s/a.txt", "git checkout -- %s/a.txt",
                         "git checkout HEAD -- %s/a.txt", "git checkout HEAD %s/a.txt",
                         "git restore %s/a.txt", "git restore --source=HEAD %s/a.txt",
                         "git checkout %s/*.txt", "git checkout b.txt %s/a.txt"):
                check("shell path %s: %s" % (label, form), form % root, d, True, env=env)
            for form in ("git checkout %s/b.txt", "git checkout -- %s/sub", "git restore %s/b.txt",
                         "git restore --staged %s/a.txt", "git checkout %s/nothing-here"):
                check("shell path %s: %s" % (label, form), form % root, d, False, env=env)
        check("shell path: both paths", "git checkout -- %s/a.txt" % msys, d, True, both, env=env)
        check("shell path: whole repo", "git checkout -- %s" % msys, d, True, env=env)
        check("shell path: -C and an absolute file", "git -C %s checkout %s/a.txt" % (msys, msys),
              home, True, env=env)
        check("shell path: after cd", "cd %s/sub && git checkout -- %s/a.txt" % (msys, msys),
              home, True, env=env)
        check("shell path: unset variable", "git checkout -- $DGG_UNSET_X/a.txt", d, False,
              env=env)
        check("shell path: outside the repo (git refuses)", "git checkout -- %s/a.txt"
              % msys.rsplit("/", 1)[0], d, False, env=env)
        check("shell path: plain branch switch", "git checkout main", d, False, env=env)
        check("shell path: new branch", "git checkout -b x %s" % "$DGG_UNSET_X", d, False, env=env)
        # REFUTE 2026-12-13, round 1.
        genv = {"HOME": home, "USERPROFILE": home, "DGG_REPO": d,
                "DGG_PRE": d[:-len("po")], "DGG_HEAD": "HEAD"}
        fast = lambda a: False
        check("variable followed by a name that starts with '-'", "git checkout -- $DGG_PRE-x/a.txt",
              d, False, env=dict(env, **genv))
        shutil.copytree(d, os.path.join(home, "wt-x"))
        check("shell path: $VAR-suffix", "git checkout -- $DGG_WT-x/a.txt",
              os.path.join(home, "wt-x"), True, env=dict(env, DGG_WT=os.path.join(home, "wt")))
        check("shell path: after an apostrophe", 'git checkout -- "it\'s" $DGG_REPO/a.txt', d, True,
              env=env)
        check("shell path: $PWD after cd", "cd sub && git checkout -- $PWD/../a.txt", d, True,
              env=env)
        check("shell path: $PWD after cd, other file", "cd sub && git checkout -- $PWD/a.txt", d,
              False, env=env)
        check("shell path: $PWD is the shell's folder, not -C's (loses a.txt)",
              "git -C sub checkout -- $PWD/a.txt", d, True, env=env)
        check("shell path: $PWD is the shell's folder, not -C's (outside)",
              "git -C %s checkout -- $PWD/a.txt" % msys, home, False, env=env)
        other = tempfile.mkdtemp(prefix="dgg-other-")
        for label, root in (("~", "~/repo"), ("$HOME", "$HOME/repo")):
            check("shell path: HOME wins over USERPROFILE, " + label,
                  "git checkout -- %s/a.txt" % root, d, True, env=dict(env, USERPROFILE=other))
        shutil.rmtree(other, ignore_errors=True)
        for arg in ("$PWD\\a.txt", "$pwd\\a.txt", "${PWD}\\a.txt", "$env:DGG_REPO\\a.txt",
                    "$HOME\\repo\\a.txt"):
            slow_check("PowerShell " + arg, "git checkout -- " + arg, d, "block", slow=fast,
                       tool="PowerShell", env=genv)
            slow_check("PowerShell, clean, " + arg, "git checkout -- " + arg.replace("a.txt", "b.txt"),
                       d, "allow", slow=fast, tool="PowerShell", env=genv)
        for moves in ("Set-Location repo; Set-Location sub; Set-Location ..",
                      "Set-Location repo; Set-Location sub"):
            # Several possible shell folders: `$PWD` is tried as each of them, not only as
            # the first (the session's) or the last.
            slow_check("PowerShell $PWD after " + moves, moves + "; git -C %s checkout -- "
                       "$PWD/a.txt" % real, home, "block", slow=fast, tool="PowerShell",
                       env=genv)
        shell_args_units(d)
        # A file literally named like an expansion is still seen: the typed text is probed too.
        with open(os.path.join(d, "$HOME"), "w") as f:
            f.write("v1\n")
        git(d, "add", "--", "$HOME")
        git(d, "commit", "-qm", "odd", "--", "$HOME")
        dirty(d, "$HOME")
        check("shell path: literal '$HOME' file", "git checkout -- '$HOME'", d, True, env=env)
        git(d, "checkout", "-q", "--", ".")
        untracked(d, "sub/new.txt")
        check("shell path: clean", "git clean -f -- %s/sub" % msys, d, True, env=env)
        check("shell path: clean elsewhere", "git clean -f -- %s/b.txt" % msys, d, False, env=env)
        for label, root in roots:
            slow_check("shell path %s, timeout" % label, "git checkout %s/a.txt" % root, d,
                       "timeout", env={"HOME": home, "USERPROFILE": home, "DGG_REPO": d})
    finally:
        shutil.rmtree(home, ignore_errors=True)
    # The claude-home memory form, named by absolute path.
    home = tempfile.mkdtemp(prefix="dgg-homem-")
    ch = os.path.join(home, ".claude")
    mem_rel = "projects/C--Users-Owner-OneDrive---Oxford-Capital-Partners/memory"
    os.makedirs(os.path.join(ch, *mem_rel.split("/")))
    try:
        git(ch, "init", "-q", "-b", "main")
        git(ch, "config", "user.email", "t@t")
        git(ch, "config", "user.name", "t")
        with open(os.path.join(ch, *mem_rel.split("/"), "note.md"), "w") as f:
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
        git(ch, "commit", "-qm", "untrack")
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        real = os.path.realpath(ch).replace("\\", "/")
        msys = "/" + real[0].lower() + real[2:]
        for root in (msys, "~/.claude", "$HOME/.claude"):
            check("shell path memory %s" % root, "git checkout old -- %s/%s" % (root, mem_rel),
                  ch, True, env=env)
            check("shell path memory %s, other file" % root, "git checkout old -- %s/README"
                  % root, ch, False, env=env)
        for opt in ("--source=$DGG_OLD", "-s$DGG_OLD", "-s $DGG_OLD", "--source=${DGG_OLD}"):
            check("shell path memory, variable in %s" % opt, "git restore %s -- ~/.claude/%s"
                  % (opt, mem_rel), ch, True, env=dict(env, DGG_OLD="old"))
        slow_check("memory evidence survives a later timeout", "git checkout old -- %s" % mem_rel,
                   ch, "block", slow=_is("status"), env={"HOME": home, "USERPROFILE": home})
    finally:
        shutil.rmtree(home, ignore_errors=True)


def redirect_units():
    """_strip_redirects on its own: the words the shell hands the command."""
    import importlib.util as iu
    spec = iu.spec_from_file_location("dgg_redir", GUARD)
    m = iu.module_from_spec(spec)
    spec.loader.exec_module(m)
    strip = getattr(m, "_strip_redirects", None)
    if strip is None:
        FAILS.append("_strip_redirects is missing")
        return
    for dialect, seg, want in (
            ("bash", "a > x b", "a b"), ("bash", "a >x b", "a b"), ("bash", "a 2> x b", "a b"),
            ("bash", "a 2>&1 b", "a b"), ("bash", "a >& x b", "a b"), ("bash", "a >&2 b", "a b"),
            ("bash", "a &> x b", "a b"), ("bash", "a &>> x b", "a b"), ("bash", "a >> x b", "a b"),
            ("bash", "a >| x b", "a b"), ("bash", "a <> x b", "a b"), ("bash", "a < x b", "a b"),
            ("bash", "a <<< x b", "a b"), ("bash", "a << E b", "a b"), ("bash", "a <<-E b", "a b"),
            ("bash", "a {fd}> x b", "a b"), ("bash", "a>x b", "a b"), ("bash", "a2>x b", "a2 b"),
            ("bash", "a >x>y b", "a b"), ("bash", "a > x > y b", "a b"), ("bash", "a 2>&- b", "a b"),
            ("bash", "> x a b", "a b"), ("bash", "a *>x", "a *"), ("bash", "a b", "a b"),
            ("bash", "a > >(tee x) b", "a b"), ("bash", "a b >", "a b"),
            ("bash", "a >x> y b", "a b"), ("bash", "a > c-$(date +%F).log b", "a b"),
            ("bash", "a >c-$(date +%F)>y b", "a b"), ("bash", "a 2> `date +%F`.log b", "a b"),
            ("bash", "a > $(echo $(echo x y) z) b", "a b"), ("bash", "a > l(1.txt b c", "a b c"),
            ("bash", "a > x$(1 b c", "a b c"),
            ("bash", "a > $(b)>y c", "a c"), ("bash", "a > $(b c)> y d", "a d"),
            ("bash", "a -e <tmp> > x b", "a -e <tmp> b"), ("bash", "a b> > x c", "a b> c"), ("bash", "F=a> git b > x", "F=a> git b"),
            ("powershell", "a *> x b", "a b"), ("powershell", "a *>&1 b", "a b"),
            ("powershell", "a 2> $null b", "a b")):
        got = strip(seg.split(" "), dialect)
        if got != want.split(" "):
            FAILS.append("_strip_redirects %s %r: want %r, got %r" % (dialect, seg, want, got))
    # Words with spaces in them (quoted), and the cost: this code makes no git call, so
    # PROBE_BUDGET cannot stop it (REFUTE 2026-12-13, round 2: an endless loop here).
    for seg, want in ((["a", "> $(", "-e", ">$(", "b"], ["a", "-e", "b"]),
                      (["a", ">", "x$(a (1", "2>", "y$(b (2"], ["a"]),
                      (["a", ">", "$(echo", "(", ")", "b"], ["a", "(", ")", "b"]),
                      (["a", "2>", ">(grep", "(", ">&2)"], ["a"]),
                      (["a", "<<<", "<x>", "b"], ["a", "b"]), (["a", ">", "", "b"], ["a", "b"]),
                      (["a", "-e", "<t>", ".", ">", "x"], ["a", "-e", "<t>", "."]),
                      (["a", "m=<x@y.z>", "b", ">", "x"], ["a", "m=<x@y.z>", "b"])):
        got = strip(seg, "bash")
        if got != want:
            FAILS.append("_strip_redirects %r: want %r, got %r" % (seg, want, got))
    for label, seg in (("unclosed", [">$("] * 10000), ("unclosed, apart", [">", "x$("] * 5000),
                       ("one long chain", [">x" * 15000]), ("closed", [">$(a", "b)"] * 5000),
                       ("one long open word", [">$(" * 10000] * 3), ("operators", [">"] * 30000),
                       ("backticks", [">`a"] * 10000)):
        start = time.time()
        strip(seg, "bash")
        if time.time() - start > 5:
            FAILS.append("_strip_redirects is slow on %s: %.1f s" % (label, time.time() - start))


def probe_count_checks(d):
    """`cd "$PWD/x"` then `cd "$PWD/.."`, repeated: one folder under many spellings is probed
    once, not once per spelling (REFUTE 2026-12-14: 18 git calls became 63, and a harmless
    command ran into PROBE_BUDGET)."""
    import importlib.util as iu
    spec = iu.spec_from_file_location("dgg_count", GUARD)
    m = iu.module_from_spec(spec)
    spec.loader.exec_module(m)
    calls = []
    real = m._run
    m._run = lambda *a, **k: calls.append(1) or real(*a, **k)

    def count(cmd, cwd):
        del calls[:]
        hits = m.findings(cmd, cwd)
        if hits:
            FAILS.append("probe count: unexpected block of %r: %r" % (cmd[:60], hits))
        return len(calls)

    one = count("git checkout -- b.txt", d)
    loop = " && ".join(['cd "$PWD/sub" && git checkout -- c.txt && cd "$PWD/.."'] * 6)
    dots = "cd $PWD/.; " * 30 + "git checkout -- b.txt"
    for cwd in (d, d.replace("/", "\\")):
        for label, cmd, most in (("sub and back", loop, 6 * 2 * one), ("dots", dots, one)):
            n = count(cmd, cwd)
            if not 0 < n <= most:
                FAILS.append("probe count, %s from %s: %d git calls, at most %d expected"
                             % (label, cwd, n, most))


def redirect_checks():
    """A redirection is not an argument of git (2026-12-13). Read as pathspecs, `>` and
    `/dev/null` made every probe fail, so `git checkout -- a.txt > /dev/null` was allowed."""
    redirect_units()
    home = tempfile.mkdtemp(prefix="dgg-redir-").replace("\\", "/")
    d = home + "/repo"
    os.makedirs(d + "/sub")
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.email", "t@example.com")
    git(d, "config", "user.name", "t")
    git(d, "config", "core.autocrlf", "false")
    for n in ("a.txt", "b.txt", "sub/c.txt"):
        with open(os.path.join(d, n), "w") as f:
            f.write("v1\n")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    real = os.path.realpath(d).replace("\\", "/")
    msys = "/" + real[0].lower() + real[2:]
    env = dict(os.environ, HOME=home, USERPROFILE=home)
    env.pop("PWD", None)
    stale = dict(env, PWD=home)
    try:
        probe_count_checks(d)
        dirty(d)
        for r in ("> /dev/null", "2> /dev/null || true", "> /dev/null 2>&1", "&> /dev/null",
                  ">> /tmp/log", ">& /dev/null", "< /dev/null", ">/dev/null", "2>/dev/null"):
            check("redirect: " + r, "git checkout -- a.txt " + r, d, True, env=env)
            check("redirect, clean file: " + r, "git checkout -- b.txt " + r, d, False, env=env)
        for c in ("git restore a.txt > /dev/null", "git reset --hard > /dev/null",
                  "git checkout . > /dev/null", "git checkout -- a.txt>/dev/null",
                  "> /dev/null git checkout -- a.txt", "2>/dev/null git checkout -- a.txt",
                  "git > /dev/null checkout -- a.txt", "git checkout > /dev/null -- a.txt",
                  "git checkout -- %s/a.txt > /dev/null" % msys,
                  "cd sub > /dev/null && git checkout -- ../a.txt > /dev/null"):
            check("redirect: " + c.replace(msys, "<repo>"), c, d, True, env=env)
        check("redirect: both paths", "git checkout -- a.txt > /dev/null", d, True,
              ("script", "dispatcher"), env=env)
        for c in ("git status > /dev/null", "git checkout main > /dev/null",
                  "git restore --staged a.txt > /dev/null", "git diff > a.txt",
                  "git checkout -b x > /dev/null"):
            check("redirect, harmless: " + c, c, d, False, env=env)
        slow_check("PowerShell redirect", "git checkout -- a.txt 2> $null", d, "block",
                   slow=lambda a: False, tool="PowerShell", env={"HOME": home})
        slow_check("PowerShell redirect *>", "git checkout -- a.txt *> $null", d, "block",
                   slow=lambda a: False, tool="PowerShell", env={"HOME": home})
        # REFUTE 2026-12-13.
        for c in ("git checkout . > /tmp/c-$(date +%F).log", "git checkout . 2> `mktemp -p /tmp`",
                  "FOO='a>' git checkout -- a.txt > /dev/null"):
            check("redirect target: " + c, c, d, True, env=env)
        check("redirect after an unknown folder: as without it",
              "cd nowhere; git -C %s checkout -- a.txt > /dev/null" % real, d, False, env=env)
        slow_check("timeout in the pass without redirections", "> /dev/null git clean -fd", d,
                   "timeout", slow=lambda a: True, env={"HOME": home})
        slow_check("redirect on a bash pushd, unknown shell",
                   "pushd %s > /dev/null; git checkout -- a.txt 2> /dev/null" % msys, home,
                   "block", slow=lambda a: False, tool="PowerShell", env={"HOME": home})
        # A `cd` that never ran in this shell: `$PWD` is still the session's folder.
        for e in (env, stale, dict(env, PWD=d)):
            for c in ("false && cd sub; ", "cd sub | cat; ", "cd sub & "):
                check("-C $PWD after a cd that did not run: %r PWD=%s" % (c, e.get("PWD")),
                      c + 'git -C "$PWD" checkout -- a.txt', d, True, env=e)
        check("quoted shell syntax: the guard finishes",
              "grep -rn -e '> $(' -e '>$(' hooks; git checkout main", d, False,
              ("script", "dispatcher"), env=env)
        check("quoted shell syntax before a loss",
              "grep -rn -e '> $(' -e '>$(' hooks; git checkout . > /dev/null", d, True, env=env)
        slow_check("PowerShell Set-Location $PWD after one that may not have run",
                   "if ($x) { Set-Location sub }; Set-Location $PWD/sub; git checkout -- ../a.txt",
                   d, "block", slow=lambda a: False, tool="PowerShell", env={"HOME": home})
        check("cd $PWD/sub after a cd that did not run",
              'false && cd sub; cd "$PWD/sub" && git checkout -- ../a.txt', d, True, env=env)
        slow_check("PowerShell $pwd is not this hook's PWD", "git -C $pwd checkout -- a.txt", home,
                   "allow", slow=lambda a: False, tool="PowerShell", env={"HOME": home, "PWD": d})
        # `$PWD` as a directory: the shell's folder, whatever this hook's environment says.
        for label, e in (("no PWD", env), ("stale PWD", stale)):
            for c in ('git -C "$PWD" checkout -- a.txt', 'git -C ${PWD} checkout -- a.txt',
                      'git -C "$PWD/sub" checkout -- ../a.txt',
                      'cd "$PWD/sub" && git checkout -- ../a.txt',
                      'cd sub && git -C "$PWD/.." checkout -- a.txt'):
                check("-C $PWD, %s: %s" % (label, c), c, d, True, env=e)
            check("-C $PWD, %s, clean file" % label, 'git -C "$PWD" checkout -- b.txt', d, False,
                  env=e)
            check("-C $PWD, %s, other folder" % label, 'git -C "$PWD" checkout -- a.txt', home,
                  False, env=e)
        check("-C $PWD, stale PWD names the dirty repo", 'git -C "$PWD" checkout -- a.txt', home,
              False, env=dict(env, PWD=d))
        check("-C $PWD/repo exists only under the stale PWD", 'git -C "$PWD/repo" checkout -- a.txt',
              d, False, env=stale)
        check("quoted '>' is a file name: the typed reading still counts",
              "git checkout -- b.txt '>' a.txt", d, True, env=env)
        check("-C $VAR-suffix", "git -C $DGG_B-po checkout -- a.txt", d, False,
              env=dict(env, DGG_B=home + "/re"))
        shutil.copytree(d, home + "/wt-x")
        check("-C $VAR-suffix, worktree", "git -C $DGG_WT-x checkout -- a.txt", home, True,
              env=dict(env, DGG_WT=home + "/wt"))
        check("cd $VAR-suffix, worktree", "cd $DGG_WT-x && git checkout -- a.txt", home, True,
              env=dict(env, DGG_WT=home + "/wt"))
        check("-C ~ with HOME apart from USERPROFILE", "git -C ~/repo checkout -- a.txt", home,
              True, env=dict(env, USERPROFILE=home + "/wt-x"))
        shutil.copytree(d, home + "/other/repo")
        git(home + "/other/repo", "checkout", "-q", "--", "a.txt")
        check("-C ~ with a clean repo under USERPROFILE", "git -C ~/repo checkout -- a.txt", home,
              True, env=dict(env, USERPROFILE=home + "/other"))
        check("-C ~ with an unusable HOME", "git -C ~/repo checkout -- a.txt", home, True,
              env=dict(env, HOME=home + "/nowhere"))
        for arg in ("$PWD", "$pwd\\sub\\.."):
            slow_check("PowerShell -C " + arg, "git -C %s checkout -- a.txt" % arg, d, "block",
                       slow=lambda a: False, tool="PowerShell", env={"HOME": home})
        git(d, "checkout", "-q", "--", "a.txt")
        with open(d + "/sub/new.txt", "w") as f:
            f.write("only copy\n")
        for c in ("git clean -fd > /dev/null", "git clean -fd sub > /dev/null",
                  "git clean -fd >/dev/null", "git clean -fd sub 2> /dev/null",
                  "git clean -fd > /tmp/c-$(date +%F).log", "git clean -fd 2>> $(echo /tmp/z)",
                  "git clean -fd 2> /tmp/`date +%F`.log", "git clean -fd >x> y",
                  "git clean -fd -e '<tmp>' > /dev/null", "git clean -fd -e '<tmp>' . > /dev/null",
                  "git clean -fd 2> >(grep -v '(' >&2)", "git clean -fd <<< '<x>'"):
            check("redirect: " + c, c, d, True, env=env)
        check("redirect: clean elsewhere", "git clean -n > /dev/null", d, False, env=env)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def main():
    shell_path_checks()
    redirect_checks()
    if FAILS:
        print("FAIL (%d):" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("destructive-git-guard shell paths: all checks passed")


if __name__ == "__main__":
    main()
