"""Standalone test for hooks/destructive-git-guard.py: paths the SHELL rewrites.

Git Bash hands `/c/x` to git as `C:/x`, and the shell expands `~`, `$HOME`, `$PWD` and
variables, so the guard must probe what git receives and not only the text as typed
(_shell_args, Gabriel 2026-12-13). Kept apart from test-destructive-git-guard.py, whose
helpers it uses, so that neither file runs close to the gate's per-file time limit.
"""
import importlib.util, os, shutil, sys, tempfile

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


def main():
    shell_path_checks()
    if FAILS:
        print("FAIL (%d):" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("destructive-git-guard shell paths: all checks passed")


if __name__ == "__main__":
    main()
