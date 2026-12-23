"""Standalone test for hooks/destructive-git-guard.py: `git clean` in all its spellings.

The guard finds what a clean would delete from a dry run. `-q` silences that dry run, so
`git clean -fdq` was never blocked; and with clean.requireForce=false git deletes without
`-f`, which the guard took for a refusal (Gabriel 2026-12-14). Also a trailing Bash
comment, whose words were read as paths and options (`git clean -fd # tidy up`), for clean,
checkout, restore, reset and switch alike. Uses the helpers of test-destructive-git-guard.py.
"""
import importlib.util, os, random, re, shutil, sys, tempfile
import private_temp  # noqa: F401  (removes this run's temp files on exit)

_spec = importlib.util.spec_from_file_location("dgg_base", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "test-destructive-git-guard.py"))
_base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_base)
FAILS, GUARD = _base.FAILS, _base.GUARD
git, check, slow_check, _is = _base.git, _base.check, _base.slow_check, _base._is
dirty = _base.dirty
import time

NOFORCE = "git -c clean.requireForce=false "


def repo(path):
    os.makedirs(os.path.join(path, "sub"))
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    with open(os.path.join(path, ".gitignore"), "w") as f:
        f.write("*.log\n")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "init")
    return path


def write(*parts):
    with open(os.path.join(*parts), "w") as f:
        f.write("only copy\n")


def clean_checks():
    home = tempfile.mkdtemp(prefix="dgg-clean-").replace("\\", "/")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_CONFIG")}
    env.update(HOME=home, USERPROFILE=home)
    try:
        d = repo(home + "/repo")
        empty = repo(home + "/empty")
        write(d, "new.txt")
        write(d, "sub", "n.txt")
        os.rmdir(empty + "/sub")
        write(empty, "build.log")
        loses = ["git clean -fdq", "git clean -qfd", "git clean -fqd", "git clean -fd -q",
                 "git clean -q -fd", "git clean -f -q -d", "git clean --quiet -fd",
                 "git clean -fd --quiet", "git clean --qui -f", "git clean -f --q",
                 "git clean -fdxq", "git clean -fq new.txt", "git clean new.txt -fq",
                 "git clean -fdq -- sub", "git clean -fdq sub", "git clean -fdq --no-quiet",
                 "git clean -fdq -e '*.tmp'", "git clean -fdqe '*.tmp'",
                 "git clean -fdq --exclude=x", "git clean -fdq --exclude x",
                 "git clean -fdq --end-of-options sub", "git clean -fdq -e -f",
                 # -i needs no -f: the answers can be piped in.
                 "echo c | git clean -dqi", "echo c | git clean --interactive -d",
                 "git -c include.path=%s/other.cfg clean -d" % home,
                 "git config include.path %s/other.cfg; git clean -dq" % home,
                 "git clean -fdq -e -- sub", "git clean --forc -dq", "git clean --force -d",
                 "git clean -n -fdq --no-dry-run", "git clean -fden", "git clean -fdq -e -n",
                 NOFORCE + "clean -d", NOFORCE + "clean -dq", NOFORCE + "clean -q",
                 "git -c clean.requireForce=0 clean -d", "git -c clean.requireForce=no clean -d",
                 "git -c CLEAN.requireforce=off clean -d", "git -c clean.requireForce= clean -d",
                 "git -c clean.requireForce=$V clean -d",
                 "git -c clean.requireForce=true -c clean.requireForce=false clean -d",
                 "git config clean.requireForce false && git clean -dq",
                 "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=clean.requireForce "
                 "GIT_CONFIG_VALUE_0=false git clean -d",
                 "export GIT_CONFIG_PARAMETERS=\"'clean.requireForce=false'\"; git clean -d"]
        for c in loses:
            check("loses files: " + c, c, d, True, env=env)
            check("nothing to lose: " + c, c, empty, False, env=env)
        for c in ("git clean", "git clean -d", "git clean -q", "git clean -dq", "git clean -n",
                  "git clean -ndq", "git clean -fdqn", "git clean -nfdq", "git clean --dry-run -fdq",
                  "git clean --dry -fdq", "git clean -fdq --no-force", NOFORCE + "clean -nd",
                  "git -c clean.requireForce=true clean -d", "git -c clean.requireForce clean -d",
                  "git -c clean.requireForce=false -c clean.requireForce=true clean -d",
                  "git -c clean.requireForce=junk clean -d", "git clean -fdq -e", "git clean -fd -e",
                  "git clean -fdq nothing-here", "git clean -fdq -e new.txt -e sub",
                  "git clean -fdq -e '*.txt'", "git clean -h", "git clean -fdq --force=1",
                  "git clean -fdq -5", "git clean -fdq --no-such-option",
                  "git clean -d -n-force --no-dry-run --no-dry-run",
                  "git clean -n-force --no-d --no-d"):
            check("harmless: " + c, c, d, False, env=env)
        check("both paths", "git clean -fdq", d, True, ("script", "dispatcher"), env=env)
        check("git -C", "git -C %s clean -fdq" % d, home, True, env=env)
        for r in ("> /dev/null", "2> /dev/null", "> /dev/null 2>&1"):
            check("redirected " + r, "git clean -fdq " + r, d, True, env=env)
            check("redirected, nothing to lose " + r, "git clean -fdq " + r, empty, False, env=env)
        check("redirected, requireForce off", NOFORCE + "clean -d > /dev/null", d, True, env=env)
        check("the files survived every probe", "git clean -fd", d, True, env=env)
        if not (os.path.exists(d + "/new.txt") and os.path.exists(d + "/sub/n.txt")):
            FAILS.append("a probe DELETED files")
        # The setting saved in the repository's own configuration.
        git(d, "config", "clean.requireForce", "false")
        check("saved requireForce=false: clean -d", "git clean -d", d, True, env=env)
        check("saved requireForce=false: clean -dq", "git clean -dq", d, True, env=env)
        check("saved requireForce=false: clean -nd", "git clean -nd", d, False, env=env)
        check("saved requireForce=false, -c true", "git -c clean.requireForce=true clean -d", d,
              False, env=env)
        check("saved requireForce=false, --no-force", "git clean -d --no-force", d, True, env=env)
        git(d, "config", "--unset", "clean.requireForce")
        # Another config file, switched in by a command that never names the setting.
        with open(home + "/other.cfg", "w") as f:
            f.write("[clean]\n\trequireForce = false\n")
        check("requireForce=false in GIT_CONFIG_GLOBAL",
              "export GIT_CONFIG_GLOBAL=%s/other.cfg; git clean -dq" % home, d, True, env=env)
        # -ff also deletes nested repositories, which one -f leaves alone.
        nested = repo(home + "/outer")
        repo(nested + "/inner")
        os.rmdir(nested + "/sub")  # an empty folder would be removed, and blocked, anyway
        check("nested repository: -fdq leaves it alone", "git clean -fdq", nested, False, env=env)
        check("nested repository: -ffdq", "git clean -ffdq", nested, True, env=env)
        check("nested repository: -ffd", "git clean -ffd", nested, True, env=env)
        check("nested repository: -fdq -f", "git clean -fdq -f", nested, True, env=env)
        # One folder down git says `Would skip repository`, which is not a loss.
        os.makedirs(nested + "/deep")
        os.rename(nested + "/inner", nested + "/deep/inner")
        for c in ("git clean -fdq", "git clean -fd", "git clean -fdxq"):
            check("repository one folder down: " + c, c, nested, False, env=env)
        check("repository one folder down: -ffdq", "git clean -ffdq", nested, True, env=env)
        write(nested, "deep", "n.txt")
        check("a file next to it still counts", "git clean -fdq", nested, True, env=env)
        genv = {"HOME": home, "USERPROFILE": home}
        slow_check("quiet clean, slow dry run", "git clean -fdq", d, "timeout", slow=_is("clean"),
                   env=genv)
        slow_check("quiet clean, PowerShell", "git clean -fdq", d, "block",
                   slow=lambda a: False, tool="PowerShell", env=genv)
        slow_check("plain clean without -f, nothing slow", "git clean -d", d, "allow",
                   slow=lambda a: False, env=genv)
        # A sensitive ignored file still counts when quiet, build output still does not.
        with open(empty + "/.git/info/exclude", "a") as f:
            f.write(".env\n")
        check("quiet: ignored build output", "git clean -fdxq", empty, False, env=env)
        write(empty, ".env")
        check("quiet: ignored .env", "git clean -fdxq", empty, True, env=env)
        # Pathspecs read in a way the guard cannot tell: an ignored folder may hide the .env.
        os.makedirs(empty + "/build")
        with open(empty + "/.git/info/exclude", "a") as f:
            f.write("build/\n")
        write(empty, "build", ".env")
        os.remove(empty + "/.env")
        check("quiet: named .env in an ignored folder, unknown pathspec mode",
              "export GIT_ICASE_PATHSPECS=1; git clean -fxq BUILD/.ENV", empty, True, env=env)
        shutil.rmtree(empty + "/build")
        write(empty, ".env")
        check("quiet: ignored .env without -x", "git clean -fdq", empty, False, env=env)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def comment_checks():
    """Bash drops a comment, so its words are not paths or options of git. Read as paths they
    matched nothing: `git clean -fd # tidy up` was allowed (2026-12-14)."""
    home = tempfile.mkdtemp(prefix="dgg-clean-c-").replace("\\", "/")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_CONFIG")}
    env.update(HOME=home, USERPROFILE=home)
    try:
        d = repo(home + "/repo")
        empty = repo(home + "/empty")
        os.rmdir(empty + "/sub")
        write(d, "new.txt")
        write(d, "sub", "n.txt")
        message = "git commit -m \"$(cat <<'EOF'\nfix: don't \"lose\" it\n\n# Why\nEOF\n)\""
        for c in ("git clean -fd # tidy up", "git clean -fd #tidy", "git clean -fd\t# tidy",
                  "git clean -fd #", "git clean -fdq # tidy up", "git clean -fd sub # tidy up",
                  "git clean -fd 'sub' # don't keep", "git clean -fd # not -n, really delete",
                  "git clean -fd # > log", "git clean -fd > /dev/null # tidy",
                  "git clean -fd # tidy > /dev/null", "git clean -fd # -e new.txt -e sub",
                  "git clean -fd # a; b && c", "git status # look\ngit clean -fd # tidy",
                  "# it's only a note\ngit clean -fd # tidy", "git clean -fd -e \\\\ # tidy",
                  "git clean -fd -e 'a # b' # tidy", "git clean -fd -e \"it's #1\" # tidy",
                  "echo $'it\\'s #1'; git clean -fd # tidy", "git clean -fd -e a#b # tidy",
                  "git clean -fd -e \\#b # tidy", "git clean -fd -e a\\ #b # tidy",
                  "echo 'two\nlines'\ngit clean -fd # tidy", NOFORCE + "clean -d # tidy",
                  "cat <<'EOF'\nit's\nEOF\ngit clean -fd # tidy",
                  message + " ; git clean -fd # tidy up", message + "\ngit clean -fd # tidy up",
                  "git status # see <<EOF\ngit clean -fd # tidy\nEOF"):
            check("comment: " + c, c, d, True, env=env)
            check("comment, nothing to lose: " + c, c, empty, False, env=env)
        check("comment: both paths", "git clean -fd # tidy up", d, True, ("script", "dispatcher"),
              env=env)
        slow_check("comment, PowerShell", "git clean -fd # tidy up", d, "block",
                   slow=lambda a: False, tool="PowerShell", env={"HOME": home})
        slow_check("comment, timeout", "git clean -fd # tidy up", d, "timeout", slow=_is("clean"),
                   env={"HOME": home})
        # Not comments: the words still narrow the clean.
        for c in ("git clean -fd a#b", "git clean -fd '#x' keep", "git clean -fd \"#x\"",
                  "git clean -fd \\#x", "git clean -fd nothing\\ #x", "git clean -fd 'a #x'",
                  "git clean -fd \"a #x\"", "git clean -fd $'a\\' #x'", "git clean -fd ''#x",
                  "git clean -nd # tidy", "git clean -fd -n # tidy", "git status # git clean -fd",
                  "# git clean -fd", "#; git clean -fd", "git status # x; git clean -fd",
                  "git clean -fd nothing-here # tidy", "git clean -d # -f",
                  "git commit -m 'two\n\ngit clean -fd # tidy up\n'",
                  "cat <<'EOF'\ngit clean -fd # tidy up\nEOF",
                  "cat <<'EOF'\nEOF # not the end\ngit clean -fd\nEOF"):
            check("not a loss: " + c, c, d, False, env=env)
        # Files really named like a comment, or holding a `#`, are still probed.
        for name, words in (("#x", ("'#x'", "\"#x\"", "\\#x")), ("a#b", ("a#b", "'a#b'")),
                            ("a #b", ("'a #b'", "a\\ #b"))):
            for w in words:
                check("no such file: " + w, "git clean -f " + w, d, False, env=env)
            write(d, name)
            for w in words:
                check("a real file: " + w, "git clean -f " + w, d, True, env=env)
                check("a real file, then a comment: " + w, "git clean -f " + w + " # tidy", d,
                      True, env=env)
            os.remove(d + "/" + name)
        # The line after a comment is a command of its own.
        for c in ("git status # note\ngit clean -fd", "git status # don't\ngit clean -fd",
                  "git status # note \\\ngit clean -fd", "# note\r\ngit clean -fd"):
            check("next line: " + c, c, d, True, env=env)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def tracked_comment_checks():
    """A trailing Bash comment is not part of the command (2026-12-14): its words must not
    hide a checkout, restore, reset or switch, whether read as paths or as options."""
    home = tempfile.mkdtemp(prefix="dgg-comment-").replace("\\", "/")
    d = home + "/repo"
    os.makedirs(d)
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.email", "t@example.com")
    git(d, "config", "user.name", "t")
    git(d, "config", "core.autocrlf", "false")
    for n in ("a.txt", "b.txt", "#x"):
        with open(os.path.join(d, n), "w") as f:
            f.write("v1\n")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "init")
    env = dict(os.environ, HOME=home, USERPROFILE=home, DGG_REPO=d)
    try:
        dirty(d)
        for note in ("# note", "# don't", "# not -b, --staged or -p", "# > log", "# ../out"):
            for c in ("git checkout -- a.txt ", "git checkout a.txt ", "git checkout . ",
                      "git checkout HEAD -- 'a.txt' ", "git checkout -f ", "git restore a.txt ",
                      "git restore 'a.txt' ", "git reset --hard ", "git switch -f main ",
                      "git checkout -- $DGG_REPO/a.txt "):
                slow_check("comment: " + c + note, c + note, d, "block", slow=lambda a: False,
                           env={"HOME": home, "USERPROFILE": home, "DGG_REPO": d})
        for c in ("git checkout -- b.txt # note", "git restore --staged a.txt # note",
                  "git checkout main # note", "git reset a.txt # note", "git checkout -b x # note"):
            check("comment, harmless: " + c, c, d, False, env=env)
        check("command after a comment line", "git status # note\ngit checkout -- a.txt", d, True,
              env=env)
        git(d, "checkout", "-q", "--", "a.txt")
        dirty(d, "#x")
        for w in ("'#x'", "\"#x\"", "\\#x"):
            check("a file named #x: " + w, "git checkout -- " + w, d, True, env=env)
            check("a file named #x, then a comment: " + w, "git restore " + w + " # note", d, True,
                  env=env)
        check("#x as a comment", "git checkout -- a.txt #x", d, True, env=env)  # as before
        comment_cost(d)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def comment_cost(d):
    """Comments that change no git command add no git calls; dropping them is linear."""
    import importlib.util as iu
    spec = iu.spec_from_file_location("dgg_comment", GUARD)
    m = iu.module_from_spec(spec)
    spec.loader.exec_module(m)
    calls = []
    real = m._run
    m._run = lambda *a, **k: calls.append(1) or real(*a, **k)

    def count(cmd):
        del calls[:]
        m.findings(cmd, d)
        return len(calls)

    one = count("git checkout -- b.txt")
    for cmd in ("# it's a note; see below\ngit checkout -- b.txt\n# done",
                "# don't; x && y | z\ngit checkout -- b.txt", "echo hi # x\ngit checkout -- b.txt",
                "git checkout -- b.txt\necho done # x"):
        if count(cmd) != one:
            FAILS.append("comments away from git add git calls: %r" % cmd)
    if count("git checkout -- b.txt # x") > 2 * one:
        FAILS.append("a comment behind a git command more than doubles the git calls")
    drop = getattr(m, "_drop_comments", None)
    if drop is None:
        FAILS.append("_drop_comments is missing")
        return
    for label, text in (("hashes", "a " + "# " * 50000), ("glued", "a" + "#" * 100000),
                        ("quotes", "' #\" " * 30000), ("lines", "a # b\n" * 30000),
                        ("backslashes", "\\ # " * 30000), ("markers", "cat <<A # x\n" * 1500)):
        start = time.time()
        drop(text)
        if time.time() - start > 5:
            FAILS.append("_drop_comments is slow on %s: %.1f s" % (label, time.time() - start))


def probe_checks():
    """The guard's own `git clean` must never be able to delete (see _clean_args). The
    command it WOULD run is recorded, not run: fixed options only, `-n` first and last."""
    spec = importlib.util.spec_from_file_location("dgg_clean_probe", GUARD)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    seen = []
    m._gitp = lambda repo, mode, *a: seen.append(a) or []
    fixed = re.compile(r"-n|-d|-x|-X|-f|--exclude=.*", re.S)
    pool = ("-n-force", "--no-d", "--no-dry-run", "--no-dry-run=1", "-e", "-fe", "-en", "-ne",
            "-n", "-f", "-ff", "-d", "-x", "-X", "-q", "-i", "-fdq", "-nfd", "--force", "--forc",
            "--no-force", "--exclude", "--exclude=-f", "--exc", "--no-exclude", "--quiet",
            "--no-quiet", "--interactive", "--no-interactive", "-n-no-dry-run", "-d-force",
            "-n--force", "--", "--end-of-options", "-", "", "---force", "--no-no-dry-run", "-5",
            "sub", "new.txt", "--no-", "--no", "-fdqe", "--exclude=", "--force=1", "-fn-",
            "-e--no-dry-run")
    rng = random.Random(14)
    cases = [["-d", "-n-force", "--no-dry-run", "--no-dry-run"],
             ["-n-force", "--no-d", "--no-d"]]
    cases += [[rng.choice(pool) for _ in range(rng.randint(1, 6))] for _ in range(20000)]
    bad, probes = [], 0
    for args in cases:
        for mode in (m._DEFAULT_MODE, None):
            seen.clear()
            m._at_risk("x:/nowhere", "clean", list(args), mode)
            probes += len(seen)
            for a in seen:
                opts = a[1:a.index("--")] if "--" in a else ()
                if not (a[0] == "clean" and len(opts) > 1 and opts[0] == opts[-1] == "-n"
                        and all(fixed.fullmatch(o) for o in opts)):
                    bad.append((args, a))
    if bad or probes < 1000:
        FAILS.append("%d of %d probes could delete, e.g. %r" % (len(bad), probes, bad[:1]))


def main():
    probe_checks()
    clean_checks()
    comment_checks()
    tracked_comment_checks()
    if FAILS:
        print("FAIL (%d):" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("destructive-git-guard clean: all checks passed")


if __name__ == "__main__":
    main()
