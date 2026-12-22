"""Destructive-git guard -- PreToolUse hook, matcher: Bash (via pretooluse-dispatcher).

BLOCKS a git command that would DISCARD uncommitted work, but only when there is
work to lose:
  * `git checkout -- <p>` / `git checkout <p>` -> unstaged edits in <p>
  * `git checkout <tree-ish> [--] <p>`, `git checkout -f|--force`
                                        -> any dirty tracked file among the targets
  * `git restore <p>` (worktree side; `--staged` alone only touches the index)
  * `checkout|restore --pathspec-from-file <f>` -> every path (the file is not read)
    Pathspec probes run in the command's own pathspec mode (`git --icase-pathspecs ...`,
    `GIT_ICASE_PATHSPECS=1 git ...`, glob/noglob/literal); a variable named literally
    elsewhere in the command makes the mode unknown and the whole repo is probed instead
    (see pathspec_mode, incl. its residual for obfuscated names).
    A Bash comment is not part of the command (see _drop_comments).
    Paths are probed as typed AND as the shell hands them to git: `/c/x` (Git Bash makes it
    `C:/x`), `~`, `$HOME`, `$PWD` and variables this hook can see (see _shell_args, incl.
    its residual).
  * `git switch -f|--force|--discard-changes`
  * `git reset --hard`                  -> any dirty tracked file
  * `git clean` that deletes (not `-n`) -> anything `git clean -n` would remove
    (ignored paths are exempt as build output, EXCEPT in the claude-home config repo and
    for any ignored path whose name is sensitive -- see _protected_ignored, audit M01)
  * `git checkout|switch <commit>` / `git reset --hard|--keep|--merge <commit>` in the
    claude-home repo onto a commit that still TRACKS the local-only memory folder
    -> the local memory files (see memory_hazard, PR 476). OI-409 widened it to every
    form that writes an old tree, path or diff (clustered short flags, glob/magic
    pathspecs, `-m N` and `X^!` picks, bare merge/rebase, config-driven pull rebases,
    refs/heads|tags pull specs) and BLOCKS a pull/fetch-then-merge target that only
    resolves after the fetch -- the one place this guard is not fail-open, because it
    applies only while local memory exists and nothing about the target is knowable.

WHY (2026-09-22, /insights remediation): a stray `git checkout --` reverted reviewed
correctness fixes mid-session and they had to be rewritten. CLAUDE.md invariant 6
("never delete") covers files, not uncommitted edits; this closes that gap in
enforcement rather than prose.

SAFETY INVARIANT -- fail-open BY CONSTRUCTION, except on a TIMEOUT. Blocks on affirmative
evidence: the command parses to one of the forms above AND a timeout-bounded git probe in
the resolved directory shows something that would be lost. Unparseable command, missing
parse lib, not a repo or git error -> "no information" -> ALLOW.

TIMEOUT -> BLOCK (Gabriel 2026-12-13): when the command DOES parse to one of the forms above
and the probe for work to lose does not finish -- one git call past GIT_TIMEOUT, or all of
them together past PROBE_BUDGET -- the command is blocked with a "timed out, retry" message,
because letting it through could discard work exactly when this PC is busiest. A command
that cannot discard work is never blocked by a timeout. The memory forms block this way only
where local memory is at stake (the claude-home repo; found from the file system when git
itself cannot answer). Tradeoff, accepted: a harmless `git restore <clean file>`, or a
`git clean` without -f (which deletes only when clean.requireForce is off), can be blocked
while the machine is slow.
PROBE_BUDGET exists because a hook that outlives the harness's own hook timeout is killed and
the command then RUNS: many slow probes must reach a decision here first. It bounds git time
only: parsing, and the other guards that share the dispatcher's time, are not counted.

BLOCKING CONTRACT: main() calls sys.exit(2) directly -- the dispatcher runs guards
in-process and reads rc only from SystemExit (see worktree-isolation-guard.py C1).

OVERRIDE: allow-destructive-git, 60 min, multi-use.

Stdlib only. ASCII-only. Windows (`python`).
"""
import bisect
import json
import os
import re
import subprocess
import sys
import time

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
GUARD_NAME = "destructive-git-guard"
OVERRIDE_BASENAME = "allow-destructive-git"
GIT_TIMEOUT = 8
# Seconds all git probes of one command may take together. Below 60 s: the dispatcher's
# subprocess fallback (_run_subprocess) and the shortest hook timeout the harness has used.
PROBE_BUDGET = 40
_deadline = None  # time.monotonic() value; set by main()
# AUDIT M01 (2026-11-12). `git clean -fdX/-fdx` used to pass whenever every path it would
# remove was git-ignored ("build output"). In the claude-home repo (~/.claude) the .gitignore is
# DEFAULT-DENY, so the ignored set IS the live untracked state: hooks/confidential-terms.json
# (the fail-closed egress roster), .credentials.json, session state. There, no ignored path is
# exempt. Everywhere else an ignored path whose NAME matches the sensitive-file regex (same as
# sensitive-file-guard.py) or is the roster file is never treated as build output either.
SENSITIVE_IGNORED_RE = re.compile(r"(credentials|\.env|password|confidential-terms)", re.I)

_parse = None
_override_tokens = None
try:
    sys.path.insert(0, os.path.join(HOOKS_DIR, "lib"))
    import git_commit_parse as _parse
except Exception:
    _parse = None
try:
    import override_tokens as _override_tokens
except Exception:
    _override_tokens = None


def _run(argv, repo, env=None, stdin_text=None):
    """(returncode, stdout) of one git call; raises subprocess.TimeoutExpired at GIT_TIMEOUT
    or when PROBE_BUDGET is spent.

    NOT subprocess.run: on Windows, after killing git at the timeout, it waits WITHOUT a limit
    for the output pipe to close, and a child git started (an fsmonitor hook, or the real git
    behind the cmd\\git.exe launcher) keeps that pipe open -- a "timed-out" probe took as long
    as the child did (51 s measured). Here the killed git is abandoned, not waited for."""
    limit = GIT_TIMEOUT
    if _deadline is not None:
        limit = min(limit, _deadline - time.monotonic())
        if limit <= 0:
            raise subprocess.TimeoutExpired(argv, 0)
    p = subprocess.Popen(argv, cwd=repo, env=env, encoding="utf-8", errors="replace",
                         stdin=subprocess.DEVNULL if stdin_text is None else subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        out, _ = p.communicate(stdin_text, timeout=limit)
    except subprocess.TimeoutExpired:
        p.kill()
        raise
    return p.returncode, out or ""


def _git(repo, *args, extra_env=None):
    """`extra_env`: {NAME: value} to set, or {NAME: None} to unset, for this probe only."""
    env = dict(os.environ)
    for v in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
              "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
        env.pop(v, None)
    for k, v in (extra_env or {}).items():
        for e in [e for e in env if e.upper() == k.upper()]:
            env.pop(e)
        if v is not None:
            env[k] = v
    rc, out = _run(("git",) + args, repo, env)
    if rc != 0:
        return None
    return [ln for ln in out.splitlines() if ln.strip()]


# REFUTE on PR 533 (2026-12-11): a GLOBAL pathspec mode changes what every pathspec of the
# command matches -- `git --icase-pathspecs checkout A.TXT` overwrites a dirty a.txt -- but
# the probes below ran without it, so they saw nothing to lose. The mode now reaches every
# pathspec probe: the global flags (in order: the last --[no-]literal wins) and
# `NAME=value git ...` prefixes are passed through exactly. A mode set anywhere else in the
# command (`export`, PowerShell `$env:`, `set`) cannot be read reliably: the mode is then
# UNKNOWN and the probes replace the pathspecs with the whole repo (a deliberate over-block,
# only when the command names one of these variables); `git clean` is probed as written
# first (see at_risk). Running the probe once per possible mode would cost up to 7x per
# segment, and a long command would then run out of PROBE_BUDGET and block needlessly.
# RESIDUAL (REFUTE 2026-12-11, not a regression): only LITERAL spellings of the variable
# names are seen. A name assembled by quoting, escaping or expansion
# (`export GIT_ICASE_PATH''SPECS=1`, `GIT_${V}_PATHSPECS`, `[Environment]::Set...("GIT_" +
# ...)`) or set in an alias reads as the default mode, and `env NAME=1 git ...` is not read
# as git at all (parse lib), both as before. A prefix
# VALUE the shell expands (`=$V`) makes the mode unknown; one whose substitution contains a
# space (`=$(echo 1) git ...`) splits the segment so it is not read as git at all (parse
# lib, pre-existing).
_PATHSPEC_ENV = ("GIT_ICASE_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS",
                 "GIT_LITERAL_PATHSPECS")
_PATHSPEC_FLAGS = ("--icase-pathspecs", "--glob-pathspecs", "--noglob-pathspecs",
                   "--literal-pathspecs", "--no-literal-pathspecs")
_DEFAULT_MODE = ((), {})
_UNSET_MODE = ((), dict.fromkeys(_PATHSPEC_ENV))


def pathspec_mode(seg, cmd):
    """(global flags, env overrides) this segment's pathspecs are read under, or None when
    the command sets the mode somewhere this guard cannot read (UNKNOWN)."""
    lead = getattr(_parse, "_LEADING_SHELL_WORDS", ())
    vopts = getattr(_parse, "GIT_ARG_OPTS_WITH_VALUE",
                    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"})
    env, flags, own = {}, [], 0
    i, n = 0, len(seg)
    while i < n and (_ENV_ASSIGN.match(seg[i]) or seg[i] in lead):
        name, eq, val = seg[i].partition("=")
        if eq and name.upper() in _PATHSPEC_ENV:
            if any(ch in val for ch in "$`(%"):
                # REFUTE 2026-12-12: a value the SHELL expands (`=$V`, `=$(...)`) reached
                # the probe as literal text, git rejected it as a boolean, the probe
                # failed and the guard allowed -- although the real command ran.
                return None
            if name not in _PATHSPEC_ENV:
                # Windows env names are case-insensitive, so `git_icase_pathspecs=0` next to
                # `GIT_ICASE_PATHSPECS=1` (here or inherited) leaves the value git reads
                # undecidable: unknown (REFUTE 2026-12-12, round 3).
                return None
            env[name] = val
            own += 1
        i += 1
    if i < n and seg[i].lstrip("({") == "git":
        j = i + 1
        while j < n and seg[j].startswith("-"):
            if seg[j] in _PATHSPEC_FLAGS:
                flags.append(seg[j])
            elif seg[j].endswith("-pathspecs"):
                return None  # a pathspec flag this list lacks (REFUTE 2026-12-12, round 5)
            j += 2 if seg[j] in vopts else 1
    text = (cmd or "").upper()
    if sum(text.count(v) for v in _PATHSPEC_ENV) > own:
        return None
    return (tuple(flags), env)


def _gitp(repo, mode, *args):
    """`git <args>` under a known pathspec mode. An invalid mode (`--literal` with
    `--icase`, a non-boolean value) fails here exactly as it fails the real command."""
    gflags, env = mode or _DEFAULT_MODE
    return _git(repo, *(tuple(gflags) + tuple(args)), extra_env=env)


_CLEAN_LONG_OPTS = ("dry-run", "exclude", "force", "interactive", "quiet")


def _clean_args(args):
    """`git clean` arguments as git reads them: (options, pathspecs, flags), or None when git
    refuses them (an unknown option, an exclude without a value). Long names may be
    shortened and the last of `--x` / `--no-x` wins; flags["force"] counts (`-ff` differs).

    SAFETY: `options` goes into this hook's OWN `git clean`, so it is rebuilt from fixed
    words and never holds a typed one: only -d, -x, -X, -f and `--exclude=<value>` (one word,
    so the value cannot act as an option). REFUTE 2026-12-14: gluing typed fragments together
    turned `-n-force --no-d --no-d` into a real `--force`, and the probe DELETED files."""
    paths, excludes = [], []
    flags = {"force": 0}
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if a in ("--", "--end-of-options"):
            paths.extend(args[i:])
            break
        if a.startswith("--"):
            name, eq, value = a[2:].partition("=")
            no = name.startswith("no-")
            if no:
                name = name[3:]
            full = next((o for o in _CLEAN_LONG_OPTS if name and o.startswith(name)), None)
            if full is None or (eq and (no or full != "exclude")):
                return None
            if full == "force":
                flags["force"] = 0 if no else flags["force"] + 1
            elif full != "exclude":
                flags[full] = not no
            if full != "exclude" or no:
                continue
            needs_value = not eq
        elif a.startswith("-") and len(a) > 1:
            letters, e, value = a[1:].partition("e")  # everything after an `e` is its value
            if letters.strip("dfinqxX"):
                return None
            flags["force"] += letters.count("f")
            for letter, name in (("n", "dry-run"), ("i", "interactive"), ("d", "-d"),
                                 ("x", "-x"), ("X", "-X")):
                if letter in letters:
                    flags[name] = True
            if not e:
                continue
            needs_value = not value
        else:
            paths.append(a)
            continue
        if needs_value:
            if i >= len(args):
                return None
            value = args[i]
            i += 1
        excludes.append("--exclude=" + value)
    opts = [o for o in ("-d", "-x", "-X") if flags.get(o)] + ["-f"] * min(flags["force"], 2)
    return opts + excludes, paths, flags


def _clean_needs_force(repo, seg, cmd):
    """git refuses this `git clean` without -f. False when clean.requireForce is (or may be)
    off: a value this guard cannot read counts as off, and the dry run then decides."""
    own = segment_config(seg)
    if own is None or re.search(r"GIT_CONFIG|include\.path|includeif", cmd or "", re.I):
        return False  # another config file may turn it off
    key = _norm_key("clean.requireForce")
    if key in own:
        if re.search(r"[$`%]", own[key]):
            return False  # the shell expands it
        pre = ("-c", "clean.requireForce=" + own[key])
    elif re.search(r"requireforce", cmd or "", re.I):
        return False  # set earlier in this command
    else:
        pre = ()
    v = _git(repo, *(pre + ("config", "--type=bool", "--get", "clean.requireForce")))
    return not (v and v[0].strip() == "false")


def _expand_pff(args):
    """git accepts any unique prefix of a long option: `--pathspec-fr[om-file]` (the
    shortest that is not also `--pathspec-file-nul`) -> `--pathspec-from-file`."""
    out = []
    for idx, a in enumerate(args):
        if a == "--":
            out.extend(args[idx:])
            break
        k, eq, v = a.partition("=")
        if len(k) >= len("--pathspec-fr") and "--pathspec-from-file".startswith(k):
            a = "--pathspec-from-file" + eq + v
        out.append(a)
    return out


def _short_flags(args):
    """Letters from short-flag clusters (`-fdx` -> {f,d,x}), stopping at `--`."""
    out = set()
    for a in args:
        if a == "--":
            break
        if a.startswith("-") and not a.startswith("--") and len(a) > 1:
            out.update(a[1:])
    return out


def _split_dashdash(args):
    if "--" in args:
        i = args.index("--")
        return args[:i], args[i + 1:]
    return args, []


def classify(sub, args):
    """(kind, pathspecs) for a destructive invocation, else None.
    kind: 'tracked' (any dirty tracked file in pathspecs is lost), 'worktree' (only
    unstaged edits are lost -- restore from index), 'checkout-pos' (refs/paths resolved
    in at_risk) or 'clean'."""
    if sub in ("checkout", "restore"):
        args = _expand_pff(list(args))
    pre, post = _split_dashdash(args)
    longs = set(a for a in pre if a.startswith("--"))
    shorts = _short_flags(args)
    positional = [a for a in pre if not a.startswith("-")]
    # `--pathspec-from-file <f>`: the paths are in a file (or stdin) this guard does not
    # read, so every path is at stake (REFUTE on PR 533; memory_plans already did this).
    pff = any(a == "--pathspec-from-file" or a.startswith("--pathspec-from-file=")
              for a in pre)
    if sub == "checkout":
        # Walk short-flag clusters letter by letter: `-qb x` is `-b x`, and in `-bf` the
        # `f` is the branch NAME, not --force (REFUTE on PR 533). Values are consumed, so
        # `positional` below holds refs and paths only.
        positional, post, _vals, flags = _parse_args("checkout", list(args))
        if "-f" in flags or "--force" in flags:
            # Before the new-branch exit: `checkout -f -b x` resets the tree to HEAD too.
            return ("tracked", [])
        if flags & {"-b", "-B", "--orphan"}:
            return None
        if pff:
            return ("tracked" if positional else "worktree", _ALL_PATHS)
        if post:
            # `checkout -- p` restores from the INDEX (only worktree edits are lost);
            # `checkout <tree-ish> -- p` overwrites index AND worktree.
            return ("tracked" if positional else "worktree", post)
        if positional:
            # No `--`: each positional is a ref or a path -- resolved against the repo
            # in at_risk (REFUTE MED: `git checkout <file>` was missed).
            return ("checkout-pos", positional)
        return None
    if sub == "restore":
        staged = "--staged" in longs or "S" in shorts
        worktree = "--worktree" in longs or "W" in shorts
        if staged and not worktree:
            return None
        paths = _ALL_PATHS if pff else (post or positional)
        if not paths:
            return None
        has_source = ("--source" in longs or "s" in shorts
                      or any(a.startswith("--source=") for a in pre))
        return ("tracked" if (has_source or staged) else "worktree", paths)
    if sub == "switch":
        if "f" in shorts or longs & {"--force", "--discard-changes"}:
            return ("tracked", [])
        return None
    if sub == "reset":
        if "--hard" in longs:
            return ("tracked", [])
        return None
    if sub == "clean":
        parsed = _clean_args(args)
        if parsed is None or parsed[2].get("dry-run"):
            return None
        # Without -f git refuses, unless clean.requireForce is off (_clean_needs_force) or
        # -i is given, whose answers can be piped in.
        forced = parsed[2]["force"] or parsed[2].get("interactive")
        return ("clean" if forced else "clean-unforced", args)
    return None


def at_risk(repo, kind, spec, mode=_DEFAULT_MODE):
    """Lines describing what would be lost, [] if nothing, None if unknown. `mode`: the
    pathspec mode (pathspec_mode); None = unknown -> the whole repo is probed. A probe that
    FAILS under a non-default mode is re-run as unknown: the mode may be one git rejects
    only in the probe (REFUTE 2026-12-12); an over-block there is the safe side."""
    if mode is None and kind == "clean":
        # The whole-repo dry run is not a superset of the command as written: it reports an
        # ignored `build/` where the command names the protected `build/.env`. Probe the
        # command as written first, so an unknown mode never blocks LESS than no mode
        # handling at all (REFUTE 2026-12-12, round 4).
        lines = _at_risk(repo, kind, spec, _DEFAULT_MODE)
        if lines:
            return lines
    lines = _at_risk(repo, kind, spec, mode)
    if lines is None and mode is not None and mode != _DEFAULT_MODE:
        return _at_risk(repo, kind, spec, None)
    return lines


def _nothing_at(path):
    """True when writing `path` would overwrite nothing: it does not exist and its nearest
    existing parent is a folder (a FILE there is replaced by the folder git recreates).
    False when the path is too long to look up reliably: past the Windows limit Python says
    "no such file" about one that git can overwrite (REFUTE 2026-12-13)."""
    path = os.path.abspath(path)
    if len(path) > 240 or os.path.lexists(path):
        return False
    while True:
        up = os.path.dirname(path)
        if up == path:
            return False
        path = up
        if os.path.lexists(path):
            return os.path.isdir(path)


def _harmless_either_way(repo, spec, mode):
    """`git checkout <spec...>` whose "is the first word a ref?" probe timed out: True when
    it loses nothing under EITHER reading, so a slow ref lookup alone never blocks a branch
    switch. Raises TimeoutExpired when the second probe times out as well."""
    if mode == _DEFAULT_MODE and len(spec) == 1 and not re.search(r"[*?\[\\:]", spec[0]) \
            and not any(os.environ.get(v) for v in _PATHSPEC_ENV) \
            and _nothing_at(os.path.join(repo, spec[0])):
        # A plain name with no such file: a ref (git refuses to clobber on a switch) or a
        # path that is already gone from the worktree -- no content to overwrite.
        return True
    if any(a.startswith(":") for a in spec[1:]):
        return False  # `:!x` means something else once the first word counts as a path
    # With the first word read as a path too, and staged edits counted, this is a superset of
    # both readings.
    return _at_risk(repo, "tracked", list(spec), mode) == []


def _at_risk(repo, kind, spec, mode):
    if kind == "checkout-pos":
        # Git's rule without `--`: a leading argument that resolves as a commit is the source;
        # EVERY other argument is a pathspec -- including a glob ('*.py') or a magic pathspec
        # (':(glob)**') that names no single existing file. Requiring os.path.exists() dropped
        # those, so `git checkout '*.py'` was allowed and overwrote dirty matches (audit
        # 2026-11-23 #11). A pathspec that matches nothing makes `git status -- <spec>` empty,
        # so an unknown name (or a branch git would DWIM-create from a remote) still allows.
        # REFUTE 2026-12-11: the source is any TREE-ish (`HEAD^{tree}`, `HEAD:sub`), not only
        # a commit -- testing `^{commit}` turned a tree source into a "pathspec" and downgraded
        # the check to unstaged-only, losing staged work. And only the FIRST positional can be
        # the source, so only it is rev-parsed: one subprocess per positional let a few
        # hundred pathspecs spend the whole time limit. Resolve to an object id BEFORE
        # peeling: appending `^{tree}` to `HEAD:sub` or `:/msg` makes it part of the path or
        # the search regex, so those sources read as pathspecs (REFUTE round 2).
        refs, paths = [], list(spec)
        try:
            oid = _git(repo, "rev-parse", "--verify", "-q", spec[0])
            if oid and _git(repo, "rev-parse", "--verify", "-q",
                            oid[0] + "^{tree}") is not None:
                refs, paths = [spec[0]], list(spec[1:])
        except subprocess.TimeoutExpired:
            if _harmless_either_way(repo, spec, mode):
                return []
            raise
        if not paths:
            return []  # a plain branch switch -- git itself refuses to clobber
        kind, spec = ("tracked" if refs else "worktree"), paths
    unseen = False  # the command names paths this probe cannot resolve
    if mode is None:
        mode = _UNSET_MODE
        # `git clean` with NO pathspec covers only the current directory and skips untracked
        # directories, so dropping the pathspecs would NARROW it; `:/` is the whole repo
        # (safe here: _UNSET_MODE clears literal mode) (REFUTE 2026-12-12, round 3).
        opts, named, _flags = (kind == "clean" and _clean_args(spec)) or ([], [], {})
        unseen = bool(named)
        spec = opts + ["--", ":/"] if kind == "clean" else []
    if kind in ("tracked", "worktree"):
        cmd = ["status", "--porcelain", "--untracked-files=no"]
        # "Every path" is NO pathspec, not `:/`: under --literal-pathspecs `:/` is a
        # literal name that matches nothing (REFUTE 2026-12-12).
        if spec and spec != _ALL_PATHS:
            cmd += ["--"] + spec
        lines = _gitp(repo, mode, *cmd)
        if lines is None or kind == "tracked":
            return lines
        # Restoring worktree FROM THE INDEX loses only unstaged edits: porcelain
        # column 2 (REFUTE MED: a staged-only change false-blocked).
        return [ln for ln in lines if len(ln) > 1 and ln[1] != " "]
    # clean: the same clean as a dry run, built from fixed words (see _clean_args), with `-n`
    # both first and last. -f stays: `-ff` also removes nested repositories. Quiet is left
    # out, because it silences the list (2026-12-14).
    parsed = _clean_args(spec)
    if parsed is None:
        return []
    lines = _gitp(repo, mode, "clean", "-n", *(parsed[0] + ["-n", "--"] + parsed[1]))
    # git names a nested repository that it will NOT remove; that is no loss.
    lines = lines and [ln for ln in lines if not ln.startswith("Would skip repository ")]
    if not lines:
        return lines
    # Ignored files (build output, node_modules, logs) are not uncommitted work: drop
    # them so routine `clean -fdx/-fdX` passes (review MED-2, 2026-09-22) -- EXCEPT in the
    # default-deny claude-home repo, where every ignored path is live state (audit M01).
    # Nor when the paths named are unseen: an ignored `build/` may hide a named `.env`.
    if unseen or _is_claude_home_repo(repo):
        return lines
    prefix = "Would remove "
    paths = [ln[len(prefix):] for ln in lines if ln.startswith(prefix)]
    try:
        # -z: NUL-separated both ways. Newline-separated stdin gets CRLF-translated on
        # Windows and git then matches "build.log\r" -- nothing is ever ignored.
        rc, out = _run(["git", "check-ignore", "--no-index", "-z", "--stdin"], repo,
                       stdin_text="\0".join(p.rstrip("/") for p in paths) + "\0")
        if rc not in (0, 1):
            return lines
        ignored = set(x for x in out.split("\0") if x)
    except subprocess.TimeoutExpired:
        raise
    except Exception:
        return lines
    return [ln for ln in lines
            if not (ln.startswith(prefix) and ln[len(prefix):].rstrip("/") in ignored
                    and not _protected_ignored(ln[len(prefix):]))]


# PR 476 (2026-11-20): the memory folder is LOCAL-ONLY (gitignored, untracked) in the
# claude-home repo, but every commit before the untrack still TRACKS it. Moving the live
# checkout onto such a commit makes git overwrite the ignored memory files with that old
# snapshot (ignored files are expendable to git), and moving forward again DELETES them
# (tracked there, untracked here). No status probe sees it: nothing is "dirty".
MEMORY_REL = "projects/C--Users-Owner-OneDrive---Oxford-Capital-Partners/memory"


MEMORY_SUBS = ("checkout", "switch", "reset", "restore", "merge", "pull", "rebase",
               "cherry-pick", "revert", "read-tree")
# Options whose VALUE is a separate argument (so it is not mistaken for a ref or path).
_VALUE_OPTS = {
    "checkout": {"-b", "-B", "--orphan", "--conflict", "--pathspec-from-file"},
    "switch": {"-c", "-C", "--create", "--force-create", "--orphan", "--conflict"},
    "restore": {"-s", "--source", "--conflict", "--pathspec-from-file"},
    "fetch": {"--depth", "--deepen", "--shallow-since", "--shallow-exclude", "-o",
              "--server-option", "--upload-pack", "--negotiation-tip", "-j", "--jobs",
              "--refmap", "--recurse-submodules-default", "--submodule-prefix"},
    "merge": {"-m", "-s", "--strategy", "-X", "--strategy-option", "-F", "--file",
              "--into-name", "--cleanup"},
    "pull": {"-s", "--strategy", "-X", "--strategy-option", "--depth", "--deepen",
             "--shallow-since", "--shallow-exclude", "-o", "--server-option", "--upload-pack",
             "--negotiation-tip", "--cleanup", "--refmap", "--negotiation-restrict",
             "--negotiation-include"},
    "rebase": {"--onto", "-s", "--strategy", "-X", "--strategy-option", "-x", "--exec",
               "-C", "--whitespace", "--empty"},
    "cherry-pick": {"-m", "--mainline", "-s", "--strategy", "-X", "--strategy-option",
                    "--cleanup"},
    "revert": {"-m", "--mainline", "-s", "--strategy", "-X", "--strategy-option",
               "--cleanup"},
    "read-tree": {"--prefix", "--index-output"},
}
_STOP_OPS = {"--abort", "--continue", "--quit", "--skip", "--edit-todo", "--show-current-patch"}


def _parse_args(sub, args, every=None):
    """(positionals, post_dashdash, {option: value}, flags) for one invocation. A bare "-"
    is the previous branch (@{-1}); options that take a value consume it. `vals` keeps the
    LAST value of a repeated option; pass a dict as `every` to also collect all of them."""
    vopts = _VALUE_OPTS.get(sub, set())

    def put(k, v):
        vals[k] = v
        if every is not None:
            every.setdefault(k, []).append(v)

    pre, post = _split_dashdash(args)
    pos, vals, flags = [], {}, set()
    i = 0
    while i < len(pre):
        a = pre[i]
        if a == "-":
            pos.append("@{-1}")
        elif a.startswith("--"):
            k, eq, v = a.partition("=")
            flags.add(k)
            if eq:
                put(k, v)
            elif k in vopts and i + 1 < len(pre):
                put(k, pre[i + 1])
                i += 1
        elif a.startswith("-") and len(a) > 1:
            # A short-flag CLUSTER: walk every letter. The first value-taking letter takes
            # the rest of the cluster as its value, or the next argument (OI-409: `-qb x
            # old` and `-qs old` used to hide the option behind the leading `-q`).
            for j in range(1, len(a)):
                k = "-" + a[j]
                flags.add(k)
                if k in vopts:
                    if j + 1 < len(a):
                        put(k, a[j + 1:])
                    elif i + 1 < len(pre):
                        put(k, pre[i + 1])
                        i += 1
                    break
        else:
            pos.append(a)
        i += 1
    return pos, post, vals, flags


_REBASE_TRUE = {"true", "1", "yes", "on", "merges", "m", "interactive", "i", "preserve", "p"}
# A pathspec that names every path in the repo, whatever the command's directory.
_ALL_PATHS = [":/"]
_UNRESOLVED = object()
_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _strip_refspec(name):
    """`refs/heads/X` / `refs/tags/X` -> X, `refs/remotes/R/X` -> R/X (how a ref is named
    for rev-parse)."""
    for p in ("refs/heads/", "refs/tags/", "refs/remotes/"):
        if name.startswith(p):
            return name[len(p):]
    return name


def _is_network_url(url):
    """True for a URL git reaches over the network (https://, ssh://, git@host:path);
    False for a local path, `file://` or `.` -- whose refs can hold ANY old history."""
    u = (url or "").strip()
    if not u or u.startswith("file://"):
        return False
    if "://" in u:
        return True
    return bool(re.match(r"^[^/\\:]+:", u)) and not re.match(r"^[A-Za-z]:", u)


def _norm_key(key):
    """git config key normalization: section and variable are case-insensitive, a
    subsection (branch name) is not."""
    parts = key.split(".")
    if len(parts) >= 3:
        return ".".join([parts[0].lower()] + parts[1:-1] + [parts[-1].lower()])
    return key.lower()


def segment_config(seg):
    """{normalized key: value} from `git -c k=v` options in this segment; None when the
    segment sets git config through the environment (GIT_CONFIG_*, --config-env), which
    this guard does not model -- callers then assume the worst case."""
    out = {}
    i = 0
    while i < len(seg) and _ENV_ASSIGN.match(seg[i]):
        if seg[i].upper().startswith("GIT_CONFIG"):
            return None
        i += 1
    if i >= len(seg) or seg[i] != "git":
        return out
    i += 1
    while i < len(seg) and seg[i].startswith("-"):
        t = seg[i]
        if t.startswith("--config-env"):
            return None
        if t == "-c" and i + 1 < len(seg):
            k, eq, v = seg[i + 1].partition("=")
            out[_norm_key(k)] = v if eq else "true"
            i += 2
        elif t in ("-C", "--git-dir", "--work-tree", "--namespace"):
            i += 2
        else:
            i += 1
    return out


class _Repo(object):
    """Read-only git probes for one claude-home repo, with this segment's `-c` overrides
    (None = config set through the environment: unknown)."""

    def __init__(self, root, overrides):
        self.root = root
        self.overrides = overrides

    def config(self, key):
        if self.overrides and _norm_key(key) in self.overrides:
            return self.overrides[_norm_key(key)]
        v = _git(self.root, "config", "--get", key)
        return v[0] if v else None

    def branch(self):
        b = _git(self.root, "symbolic-ref", "--short", "-q", "HEAD")
        return b[0] if b else None

    def is_commit(self, ref):
        return bool(_git(self.root, "rev-parse", "--verify", "-q", ref + "^{commit}"))

    def is_treeish(self, ref):
        return bool(_git(self.root, "rev-parse", "--verify", "-q", ref + "^{tree}"))

    def upstream_name(self):
        u = _git(self.root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        return u[0] if u else None

    def remote_is_local(self, name):
        """A configured remote (or a URL/path given in its place) that is NOT a network
        remote. Since the 2026-11-20 history purge no network remote (GitHub) carries
        memory, so its remote-tracking refs are judged as they stand before a fetch; a
        LOCAL remote can serve any old branch, so what it fetches is unknowable."""
        if name == ".":
            return True
        url = self.config("remote.%s.url" % name)
        return not _is_network_url(url if url is not None else name)

    def dwim_remote_refs(self, name):
        """`git checkout|switch <name>` with no local <name>: git creates it from
        refs/remotes/<remote>/<name> (--guess, the default)."""
        out = []
        for full in (_git(self.root, "for-each-ref", "--format=%(refname)",
                          "refs/remotes/*/" + name) or []):
            parts = full.split("/")
            if len(parts) >= 4 and full == "refs/remotes/%s/%s" % (parts[2], name):
                out.append(full[len("refs/remotes/"):])
        return out


def _ref_candidates(name):
    """Every full ref name git's revision rules may resolve `name` to (gitrevisions(7):
    <name>, refs/<name>, refs/tags/<name>, refs/heads/<name>, refs/remotes/<name>,
    refs/remotes/<name>/HEAD). Matching fetch state against ALL of them covers every
    spelling of a ref (`imp/x`, `heads/imp/x`, `refs/heads/imp/x`, `remotes/r/x`) at once,
    instead of normalizing spellings one by one (merge gate N1-N3)."""
    if name.startswith("refs/"):
        return [name]
    return [name, "refs/" + name, "refs/tags/" + name, "refs/heads/" + name,
            "refs/remotes/" + name, "refs/remotes/%s/HEAD" % name]


def _full_dst(dst):
    """A fetch refspec destination as full ref name(s). git DWIMs a bare destination to a
    branch or a tag (by the source's type): cover both."""
    if dst.startswith("refs/"):
        return [dst]
    return ["refs/heads/" + dst, "refs/tags/" + dst]


def fetch_effects(repo, sub, args, state):
    """Fold one `git fetch` / `git pull` segment into `state`, the record of what later
    segments of the same command must treat as re-pointed (OI-409):
      unresolved -- FULL ref names (and FETCH_HEAD) whose post-fetch value is unknowable;
      prefixes   -- FULL ref-name prefixes re-pointed wholesale: every remote-tracking ref
                    of a LOCAL remote (`refs/remotes/self/`), or a glob destination;
      aliases    -- FETCH_HEAD and network refspec destinations (full names) -> the
                    remote-tracking ref they will equal, judged pre-fetch."""
    pos, post, _vals, flags = _parse_args(sub, list(args))
    pos = pos + post  # fetch/pull take no pathspecs: words after `--` are remote + refspecs
    state["unresolved"].add("FETCH_HEAD")
    if flags & {"--all", "--multiple"}:
        # --all: every remote. --multiple: each word is a remote OR a remote group; a name
        # that is not a configured remote (a group, a path) cannot be ruled out -- local.
        for r in (_git(repo.root, "remote") or []) if ("--all" in flags or not pos) else []:
            if repo.remote_is_local(r):
                state["prefixes"].add("refs/remotes/%s/" % r)
                state["local"] = True
        for r in pos if "--all" not in flags else []:
            if repo.config("remote.%s.url" % r) is None or repo.remote_is_local(r):
                state["prefixes"].add("refs/remotes/%s/" % r)
                state["local"] = True
        return
    br = repo.branch()
    remote = pos[0] if pos else (repo.config("branch.%s.remote" % br) if br else None)
    remote = remote or "origin"
    specs = pos[1:]

    def mark_dsts():
        for spec in specs:
            if ":" in spec:
                dst = spec.lstrip("+").split(":", 1)[1]
                if "*" in dst:
                    # A glob destination (`refs/remotes/gh/*`) re-points every ref under
                    # its prefix: track the prefix, not the literal pattern.
                    state["prefixes"].update(_full_dst(dst.split("*", 1)[0]))
                elif dst:
                    state["unresolved"].update(_full_dst(dst))

    if remote == "." or repo.remote_is_local(remote):
        # A LOCAL fetch can re-point any ref, under any spelling git accepts (prefixes,
        # globs, `heads/`, `^0`, `~0`, `^{commit}`...): matching names one form at a time
        # never converged (merge gate N1-N4). After one, every later write target in the
        # same command is unknowable; the prefixes/unresolved below are kept as detail.
        state["local"] = True
        if remote != "." and repo.config("remote.%s.url" % remote) is not None:
            state["prefixes"].add("refs/remotes/%s/" % remote)
        mark_dsts()
        return
    if sub == "pull":
        return
    configured = repo.config("remote.%s.url" % remote) is not None

    def tracking(src):
        if src.startswith("refs/tags/"):
            return src[len("refs/tags/"):]
        return "%s/%s" % (remote, _strip_refspec(src)) if configured else _UNRESOLVED

    first = None
    i = 0
    while i < len(specs):
        spec = specs[i]
        i += 1
        if spec == "tag" and i < len(specs):
            src, dst = "refs/tags/" + specs[i], None
            i += 1
        else:
            src, _c, dst = spec.lstrip("+").partition(":")
        t = tracking(src) if src else _UNRESOLVED
        if first is None:
            first = t
        if dst:
            for full in _full_dst(dst):
                state["aliases"][full] = t
    if first is None:
        up = repo.upstream_name()
        bremote = repo.config("branch.%s.remote" % br) if br else None
        first = up if (up and bremote == remote) else _UNRESOLVED
    state["aliases"]["FETCH_HEAD"] = first
    state["unresolved"].discard("FETCH_HEAD")


# Pull options this guard can classify with certainty: flags without a value, and the
# value options it consumes. Anything else on a pull command line (an abbreviation other
# than of --rebase/--no-rebase, -S/-j with attached values, options added by a newer git)
# makes the rebase mode UNKNOWN, and the pull is checked as both merge and rebase. Matching
# more spellings one by one never converged (pre-commit review R4/R5).
_PULL_PLAIN_FLAGS = {"-q", "--quiet", "-v", "--verbose", "-n", "--stat", "--no-stat",
                     "--ff", "--no-ff", "--ff-only", "--commit", "--no-commit", "--edit",
                     "--no-edit", "--squash", "--no-squash", "--autostash", "--no-autostash",
                     "--verify", "--no-verify", "--tags", "--no-tags", "--prune", "-p",
                     "--progress", "--no-progress", "--log", "--no-log", "--signoff",
                     "--no-signoff", "--allow-unrelated-histories", "--set-upstream"}
_PULL_SHORT_PLAIN = {"q", "v", "n", "p"}


def _pull_rebase_flag(args):
    """'tree' (rebase) / 'merge' from the LAST of `--rebase[=v]`, `-r[v]` and `--no-rebase`
    on a pull command line, as git reads them (merge gate R3-01: any `--no-rebase` used to
    win); None when none is given; 'unknown' when any option cannot be classified with
    certainty -- callers then check both modes."""
    vopts = _VALUE_OPTS.get("pull", set())
    pre, _post = _split_dashdash(list(args))
    false_words = ("", "false", "no", "off", "0")

    def is_abbrev(name, full, shortest):
        # git accepts any unique prefix of a long option; `--reb`/`--no-reb` are the
        # shortest unambiguous ones for pull (`--re`/`--no-re` are ambiguous and fail).
        return len(name) >= len(shortest) and full.startswith(name)

    last, i = None, 0
    while i < len(pre):
        a = pre[i]
        name, eq, val = a.partition("=")
        if not a.startswith("-") or a == "-":
            pass  # positional
        elif a.startswith("--") and is_abbrev(name, "--no-rebase", "--no-reb") and not eq:
            last = "merge"
        elif a.startswith("--") and is_abbrev(name, "--rebase", "--reb"):
            # `--rebase` alone = true; `--rebase=` (empty) and false words = merge.
            last = "merge" if (eq and val.strip().lower() in false_words) else "tree"
        elif a.startswith("--"):
            if name in vopts:
                if not eq:
                    i += 1  # its value is the next word
            elif name not in _PULL_PLAIN_FLAGS or eq:
                return "unknown"
        else:
            for j in range(1, len(a)):
                c = a[j]
                if c == "r":
                    # `-r` takes an OPTIONAL attached value: the rest of the cluster.
                    rest = a[j + 1:].strip().lower()
                    last = "merge" if (rest and rest in false_words) else "tree"
                    break
                if "-" + c in vopts:
                    if j + 1 == len(a):
                        i += 1  # value is the next word
                    break  # the rest of the cluster is the value
                if c not in _PULL_SHORT_PLAIN:
                    return "unknown"
        i += 1
    return last


def memory_plans(sub, args, repo, fetched=None):
    """[(mode, ref, paths)] -- what this command would write into the worktree.
    'tree':   the worktree becomes ref's tree;            'paths': ref's content for paths;
    'merge':  ref's changes since the merge-base merge in; 'commit': a commit/range applies
              (paths carries the mainline parent number for `-m N`, else None);
    'unresolved': a target that cannot be known NOW -- it comes from a local remote, or
              from a fetch earlier in this same command -- so nothing can be verified.
    `repo` is a _Repo; `fetched` is the fetch_effects state of earlier segments, or None
    when no fetch precedes this segment."""
    every = {}
    args = _expand_pff(list(args)) if sub in ("checkout", "restore") else list(args)
    pos, post, vals, flags = _parse_args(sub, args, every)
    if flags & _STOP_OPS:
        return []

    def target(ref, mode, paths=None, fetchable=True, tree=False):
        """One plan for `ref`, or None (not a ref: git fails or reads it as a path)."""
        ev = ref
        if fetched is not None:
            if fetched.get("local"):
                return ("unresolved", ref, None)
            # Match on the ref's BASE name: `FETCH_HEAD^0`, `x~2`, `t^{commit}` and `x:path`
            # name the same re-pointed ref (merge gate N4).
            if ref.startswith(("@{u}", "@{upstream}")):
                base = "@{u}"
                suffix = ref[len("@{upstream}" if ref.startswith("@{upstream}") else "@{u}"):]
            else:
                base = re.split(r"[~^:]|@\{", ref, 1)[0] or ref
                suffix = ref[len(base):]
            cands = _ref_candidates(base)
            al = next((fetched["aliases"][c] for c in cands if c in fetched["aliases"]), None)
            if al is _UNRESOLVED:
                return ("unresolved", ref, None)
            if al:
                ev = al + suffix
                base = al
                cands = _ref_candidates(al)
            if base in ("@{u}", "@{upstream}"):
                up = repo.upstream_name()
                cands = _ref_candidates(up) if up else []
            if any(c in fetched["unresolved"]
                   or any(c.startswith(p) for p in fetched["prefixes"]) for c in cands):
                return ("unresolved", ref, None)
        if repo.is_treeish(ev) if tree else repo.is_commit(ev):
            return (mode, ev, paths)
        if fetched is not None and fetchable:
            return ("unresolved", ref, None)
        return None

    def switch_target(ref, guess):
        p = target(ref, "tree", fetchable=False)
        if p or not guess:
            return [p] if p else []
        # --guess (the default): no local <ref>, so git creates it from
        # refs/remotes/*/<ref> and writes that tree.
        guessed = repo.dwim_remote_refs(ref)
        if not guessed and fetched is not None and (
                fetched["prefixes"]
                or any(n.endswith("/" + ref) for n in fetched["unresolved"])):
            # A fetch from a LOCAL remote earlier in this command may create
            # refs/remotes/<remote>/<ref> (its own namespace, or a `src:dst` into another
            # remote's), which DWIM would then check out.
            return [("unresolved", ref, None)]
        return [q for q in (target(r, "tree", fetchable=False) for r in guessed) if q]

    def plans(items):
        return [p for p in items if p]

    if sub == "checkout":
        # A new-branch option's value is a NAME; the start point is the next positional.
        if post or "--pathspec-from-file" in flags:
            if not pos:
                return []
            return plans([target(pos[0], "paths", post or _ALL_PATHS, fetchable=False,
                                 tree=True)])
        if not pos:
            return []
        if len(pos) == 1:
            guess = not (flags & {"--no-guess", "-b", "-B", "--orphan", "--detach"})
            return switch_target(pos[0], guess)
        # `checkout <tree-ish> <paths>`; a non-tree-ish first word means paths from index.
        return plans([target(pos[0], "paths", pos[1:], fetchable=False, tree=True)])
    if sub == "switch":
        guess = len(pos) == 1 and not (flags & {"--no-guess", "-c", "-C", "--create",
                                                "--force-create", "--orphan", "-d",
                                                "--detach"})
        out = []
        for r in pos:
            out.extend(switch_target(r, guess))
        return out
    if sub == "reset":
        if post or not flags & {"--hard", "--keep", "--merge"}:
            return []
        return plans([target(r, "tree") for r in pos])
    if sub == "restore":
        src = vals.get("--source") or vals.get("-s")
        staged_only = bool(flags & {"--staged", "-S"}) and not flags & {"--worktree", "-W"}
        # `--pathspec-from-file`: the paths are in a file this guard does not read -- all.
        paths = _ALL_PATHS if "--pathspec-from-file" in flags else (post or pos)
        if not src or staged_only or not paths:
            return []
        return plans([target(src, "paths", paths, fetchable=False, tree=True)])
    if sub == "merge":
        # `-s ours` keeps HEAD's tree exactly: nothing is written.
        strategies = every.get("-s", []) + every.get("--strategy", [])
        if strategies and all(x == "ours" for x in strategies):
            return []
        # Bare `git merge` merges the upstream (merge.defaultToUpstream, on by default).
        return plans([target(r, "merge") for r in (pos or ["@{u}"])])
    if sub == "pull":
        pos = pos + post  # no pathspecs: words after `--` are remote + refspecs
        br = repo.branch()
        implicit = len(pos) <= 1
        remote = pos[0] if pos else (repo.config("branch.%s.remote" % br) if br else None)
        if remote is None:
            return []  # no upstream: git refuses the pull
        if implicit:
            refs = ["@{u}"]
        else:
            refs, specs, i = [], pos[1:], 0
            while i < len(specs):
                spec = specs[i]
                i += 1
                if spec == "tag" and i < len(specs):
                    refs.append(specs[i])  # `pull <remote> tag <name>`
                    i += 1
                    continue
                src = spec.lstrip("+").split(":", 1)[0]
                if not src:
                    refs.append("@{u}")
                elif src.startswith("refs/tags/"):
                    refs.append(src[len("refs/tags/"):])
                elif remote == ".":
                    refs.append(_strip_refspec(src))  # `pull . <branch>`: a local branch
                else:
                    refs.append("%s/%s" % (remote, _strip_refspec(src)))
        last = _pull_rebase_flag(args)
        if last == "unknown":
            modes = ["merge", "tree"]
        elif last is not None:
            modes = [last]
        elif repo.overrides is None:
            modes = ["merge", "tree"]  # config set through the environment: assume either
        else:
            setting = repo.config("branch.%s.rebase" % br) if br else None
            if setting is None:
                setting = repo.config("pull.rebase")
            modes = ["tree"] if (setting or "").strip().lower() in _REBASE_TRUE else ["merge"]
        # A LOCAL remote can serve any old branch: what the pull fetches is unknowable.
        # A network remote (no memory since the purge) is judged by its remote-tracking
        # ref before the fetch; a target that does not resolve yet is unknowable too.
        local_remote = remote != "." and repo.remote_is_local(remote)
        out = []
        for r in refs:
            if local_remote:
                out.append(("unresolved", "%s %s" % (remote, r), None))
                continue
            if not repo.is_commit(r):
                if not implicit:
                    out.append(("unresolved", r, None))
                continue
            # A rebase onto an ancestor of HEAD is usually a no-op, but NOT skipped: HEAD can
            # move between this probe and the command (another session's switch), and many
            # options force a real rebase (merge gate R2-09). A false block here is safe.
            for mode in modes:
                out.append((mode, r, None))
        return out
    if sub == "rebase":
        refs = ([vals["--onto"]] if "--onto" in vals else []) + pos[:2]
        if not refs and "--root" not in flags:
            refs = ["@{u}"]  # bare `git rebase` rebases onto the upstream (fork-point)
        # No "ancestor of HEAD = no-op" skip: see the pull branch above (R2-09).
        return plans([target(r, "tree") for r in refs])
    if sub in ("cherry-pick", "revert"):
        mainline = vals.get("-m") or vals.get("--mainline")
        mainline = mainline if (mainline or "").isdigit() else None
        if any(r.startswith("^") for r in pos):
            # `A ^B` / `^B A`: one revision walk, like a range.
            return [("commit", " ".join(pos), mainline)]
        out = []
        for r in pos:
            if ".." in r or r.endswith(("^!", "^@")) or "^-" in r:
                out.append(("commit", r, mainline))
            else:
                p = target(r, "commit", mainline)
                if p:
                    out.append(p)
        return out
    if sub == "read-tree":
        if "-u" not in flags or "--prefix" in flags:
            return []
        return plans([target(r, "tree", tree=True) for r in pos])
    return []


_EMPTY_TREE = {"sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
               "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321"}


def memory_hazard(repo, sub, args, fetches=None, overrides=None, pmode=_DEFAULT_MODE):
    """Lines naming what this command would write into the local-only memory folder, when
    `repo` is the claude-home repo and local memory exists. [] otherwise or on any doubt
    that is not affirmative evidence (fail-open, like the rest of this guard) -- except a
    target whose content cannot be known before the command runs (a local remote, or a
    fetch earlier in the same command), which cannot be checked at all while local memory
    is at stake (OI-409). `fetches` lists the (sub, args) of earlier fetch/pull segments;
    `overrides` is this segment's `git -c` config (None = set through the environment);
    `pmode` its pathspec mode (pathspec_mode; None = unknown -> every path).
    Raises TimeoutExpired when a probe timed out AND the command could write memory (it has a
    plan, or planning itself could not finish) -- never for a repo without local memory."""
    if sub not in MEMORY_SUBS:
        return []
    try:
        top = _git(repo, "rev-parse", "--show-toplevel")
    except subprocess.TimeoutExpired:
        top = _fs_toplevel(repo)
    if not top or not _is_claude_home_repo(top[0]):
        return []
    root = top[0]
    if not os.path.isdir(os.path.join(root, *MEMORY_REL.split("/"))):
        return []
    rp = _Repo(root, overrides)
    fetched = None
    late = None  # a timeout whose answer is replaced by the widest one; decided at the end
    for fsub, fargs in (fetches or []):
        fetched = fetched or {"unresolved": set(), "prefixes": set(), "aliases": {},
                              "local": False}
        try:
            fetch_effects(_Repo(root, {}), fsub, fargs, fetched)
        except subprocess.TimeoutExpired as e:
            late, fetched["local"] = e, True

    mem = MEMORY_REL + "/"
    # When HEAD does not track memory, a change that only DELETES memory writes nothing
    # into the worktree (OI-409 LOW: false block). For a revert the direction flips: a
    # reverted ADDITION is the deletion.
    try:
        head_tracks = bool(_git(root, "ls-tree", "--name-only", "HEAD", "--", mem))
    except subprocess.TimeoutExpired as e:
        late, head_tracks = e, True  # no filter: every change counts
    keep = [] if head_tracks else ["--diff-filter=%s" % ("a" if sub == "revert" else "d")]
    out = []
    for mode, ref, paths in memory_plans(sub, args, rp, fetched):
        if mode == "unresolved":
            out.append("%s target %s cannot be known before the command runs (a local "
                       "remote, or a fetch earlier in this command), so it cannot be checked "
                       "for old copies of %s/ -- fetch on its own first, then re-run the %s "
                       "against the fetched ref" % (sub, ref, MEMORY_REL, sub))
            continue
        if mode == "tree":
            hit = _git(root, "ls-tree", "--name-only", ref, "--", mem)
        elif mode == "paths":
            # Full pathspec rules (globs, magic, directory-relative), exactly as git reads
            # them from the command's own directory: everything in `ref` matching them.
            fmt = _git(root, "rev-parse", "--show-object-format") or ["sha1"]
            empty = _EMPTY_TREE.get(fmt[0], _EMPTY_TREE["sha1"])
            # ...and in the command's pathspec mode; unknown -> every path (pathspec_mode).
            # "Every path" (`--pathspec-from-file`, unknown mode) is NO pathspec: `:/` is a
            # literal name under --literal-pathspecs. A probe that fails under a
            # non-default mode is re-run with no pathspec (see at_risk).
            every = pmode is None or paths == _ALL_PATHS
            spec = [] if every else ["--"] + list(paths)
            got = _gitp(repo, pmode or _UNSET_MODE, "-c", "core.quotepath=off", "diff",
                        "--name-only", "--no-renames", empty, ref, *spec)
            if got is None and pmode not in (None, _DEFAULT_MODE):
                got = _gitp(repo, _UNSET_MODE, "-c", "core.quotepath=off", "diff",
                            "--name-only", "--no-renames", empty, ref)
            hit = [x for x in (got or []) if x.startswith(mem)]
        elif mode == "merge":
            base = _git(root, "merge-base", "HEAD", ref)
            hit = (_git(root, "diff", "--name-only", "--no-renames", *(keep + [base[0], ref,
                                                                              "--", mem]))
                   if base else None)
        elif " " in ref or ".." in ref or ref.endswith(("^!", "^@")) or "^-" in ref:
            # A range: every commit in it applies in turn, so an edit later reverted in the
            # same range still writes memory -- per-commit log, never the net diff.
            hit = _git(root, "log", "--format=%H", *(["-m"] if paths else []),
                       *(keep + ref.split() + ["--", mem]))
        elif paths:
            # `-m N` of a merge: the change applied is the diff against parent N.
            hit = _git(root, "diff", "--name-only", "--no-renames",
                       *(keep + ["%s^%s" % (ref, paths), ref, "--", mem]))
        else:
            hit = _git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root",
                       *(keep + [ref, "--", mem]))
        if hit:
            out.append("%s %s would write %d path(s) under %s/ into the worktree -- that "
                       "overwrites the local-only memory with an old copy (and a later move "
                       "or abort deletes them)" % (sub, ref, len(hit), MEMORY_REL))
    if out and late is not None:
        raise late  # only a hit under the widened answer: not evidence, but not cleared
    return out


def _fs_toplevel(repo):
    """[worktree root] of `repo` read from the file system (the nearest parent holding a
    `.git`), or [] -- for when git is too slow to say."""
    d = os.path.realpath(repo)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return [d]
        up = os.path.dirname(d)
        if up == d:
            return []
        d = up


def _norm(p):
    return os.path.normcase(os.path.realpath(p)).rstrip("\\/")


def _is_claude_home_repo(repo):
    """True when `repo`'s worktree root is the claude-home config repo: ~/.claude, or the
    tree this hook layer is installed in. Unknown -> True only if `repo` itself is one of
    them (the cheap, no-git comparison), so a git failure never widens the exemption."""
    homes = set()
    try:
        homes.add(_norm(os.path.join(os.path.expanduser("~"), ".claude")))
    except Exception:
        pass
    try:
        homes.add(_norm(os.path.dirname(HOOKS_DIR)))
    except Exception:
        pass
    try:
        top = _git(repo, "rev-parse", "--show-toplevel")
    except subprocess.TimeoutExpired:
        top = _fs_toplevel(repo)
    cands = [repo] + (top[:1] if top else [])
    for c in cands:
        try:
            if _norm(c) in homes:
                return True
        except Exception:
            continue
    return False


def _protected_ignored(path):
    """An ignored path that `git clean -X/-x` must NOT be allowed to drop silently."""
    return bool(SENSITIVE_IGNORED_RE.search(os.path.basename(path.rstrip("/")) or path))


_PS_ENV_RE = re.compile(r"\$(?:\{env:([A-Za-z_][A-Za-z0-9_()]*)\}|env:([A-Za-z_][A-Za-z0-9_]*))", re.I)
_PS_HOME_RE = re.compile(r"^\$home(?=$|[\\/])", re.I)


def _ps_expand(p):
    """PowerShell `$env:NAME` / `${env:NAME}` / a leading `$HOME` -> their values. An unset
    variable is left as-is, so the path does not resolve (no information)."""
    p = _PS_HOME_RE.sub(lambda m: os.path.expanduser("~").replace("\\", "/"), p)
    return _PS_ENV_RE.sub(lambda m: os.environ.get(m.group(1) or m.group(2), m.group(0)), p)


def _drive_path(p):
    """Git Bash hands `/c/x` to a Windows program as `C:/x`; anything else is unchanged."""
    if len(p) >= 2 and p[0] == "/" and p[1].isalpha() and (len(p) == 2 or p[2] == "/"):
        return p[1].upper() + ":/" + p[3:]
    return p


# Not os.path.expandvars: on Windows it reads `$A-b` as the variable `A-b` and stops at an
# apostrophe (REFUTE 2026-12-13), and it expands `%A%`, which bash does not.
_BASH_VAR_RE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
_PS_PWD_RE = re.compile(r"\$(?:\{pwd\}|pwd(?![A-Za-z0-9_:]))", re.I)


def _shell_args(args, pwd, dialect):
    """`args` as the shell hands them to git when its current folder is `pwd` (None:
    unknown): `~`, `$HOME`, `$PWD`, variables in this hook's environment and (bash) `/c/...`
    paths expanded. Gabriel 2026-12-13: probed as typed, `git checkout -- /c/repo/a.txt`
    matched nothing and was allowed.

    OVER-READING (blocks a command git would reject, or that names another file): quoting is
    not visible here, so a quoted '$HOME' is expanded too; Git Bash leaves a `/c/...` argument
    holding one of `*?[';:` alone, as does MSYS_NO_PATHCONV=1; a variable set only in this
    hook's environment, or in another letter case, is read. Callers probe the typed form first, so
    this only ever adds evidence.
    RESIDUAL (still missed): a variable set in the command itself (`D=/c/x; git checkout --
    $D/a`, a `for` loop), `$(...)`, `${V:-x}` and the other `${...}` operators, `~+`, brace
    expansion and `/tmp/...`."""
    out = []
    for a in args:
        e = _expand_word(a, pwd, dialect)
        if e != a:
            e = e.replace("\\", "/")  # in a pathspec a backslash escapes the next character
        out.append(e if dialect == "powershell" else _drive_path(e))
    return out


def _expand_word(word, pwd, dialect):
    """`word` with `~`, `$HOME`, `$PWD` (the shell's folder `pwd`, never this hook's own
    environment; left alone when `pwd` is None) and environment variables expanded."""
    if dialect == "powershell":
        if pwd is not None:
            word = _PS_PWD_RE.sub(lambda m: pwd, word)
        return os.path.expanduser(_ps_expand(word))
    home = os.environ.get("HOME") or os.path.expanduser("~")  # bash's order

    def bash_var(m):
        name = m.group(1) or m.group(2)
        if name.upper() == "PWD":  # os.environ ignores case on Windows: `$pwd` is not PWD
            val = pwd if name == "PWD" else None
        else:
            val = home if name == "HOME" else os.environ.get(name)
        return m.group(0) if val is None else val

    if word == "~" or word.startswith("~/"):
        word = home + word[1:]
    return _BASH_VAR_RE.sub(bash_var, word)


# A redirection operator inside a word. Longest first.
_REDIR_OP_RE = re.compile(r"&>>|&>|<<<|<<-|<<|<>|>>|>\||>&|<&|>|<")
_SUBST_OPEN_RE = re.compile(r"[$<>]\(|`")
_QUOTED_TAG_RE = re.compile(r"<[^<>&()]+>$")  # `'<name>'`: a quoted placeholder or address
_REDIR_START_RE = re.compile(r"(?:\d+|\*|\{\w+\})?(?:&>|[<>](?!\())")
_BASH_PWD_RE = re.compile(r"\$(?:PWD(?![A-Za-z0-9_])|\{PWD\})")
_REDIR_FD_RE = {"bash": re.compile(r"\d+|\{[A-Za-z_][A-Za-z0-9_]*\}"),
                "powershell": re.compile(r"\d|\*")}


def _after_substitution(text, seg, i):
    """`text` opens a substitution that may run on through seg[i:]. (index of the next word,
    what is glued on after its end), or None when it does not close within 32 words."""
    depth = text.count("(") - text.count(")")
    ticks = text.count("`")
    k = i
    while depth > 0 or ticks % 2:
        if k >= len(seg) or k - i >= 32:
            return None
        text = seg[k]
        k += 1
        depth += text.count("(") - text.count(")")
        ticks += text.count("`")
    return k, text[max(text.rfind(")"), text.rfind("`")) + 1:]


def _strip_redirects(seg, dialect):
    """`seg` without its redirections, which the shell never hands to the command:
    `> f`, `2>f`, `2>&1`, `&> f`, `< f`, `<<< w`, `{fd}> f`, `a.txt>f`, `>x>y`,
    `> >(cmd f)`, `> log-$(date +%F)`.
    OVER-READING: quoting is not visible here, so a quoted `'a > b'` is cut as well; this is
    only ever probed in addition to the words as typed (_findings_one).
    RESIDUAL (still missed): `NAME=1> f git ...`, `<in> out`, a quoted parenthesis inside a
    substitution (`> $(echo '(')`), and a target holding a pipe, `||` or more than 32 words
    (`> o-$(date +%F | tr - _).log`: the tokenizer splits it into two commands).
    COST: linear in the command, by construction: every step below consumes a word or
    shortens `rest`, and no text is joined. No git call is made here, so PROBE_BUDGET could
    not stop a slow one (REFUTE 2026-12-13, round 2)."""
    out = []
    i = 0
    n = len(seg)
    while i < n and _ENV_ASSIGN.match(seg[i]):
        out.append(seg[i])  # `NAME='a>' git ...`: never an argument of git
        i += 1
    while i < n:
        word = seg[i]
        i += 1
        m = _REDIR_OP_RE.search(word)
        if not m or _QUOTED_TAG_RE.search(word):
            out.append(word)
            continue
        kept = len(out)
        before = word[:m.start()]
        is_fd = not before or _REDIR_FD_RE[dialect].fullmatch(before)
        if not is_fd:
            out.append(before)
        rest = word[m.end():]  # the target, and whatever is glued on after it
        bare_operator = is_fd and not rest
        while True:
            if _SUBST_OPEN_RE.search(rest):
                closed = _after_substitution(rest, seg, i)
                if closed is None:
                    if rest.startswith((">(", "<(")):
                        i = n  # process substitution: never an argument
                    break  # otherwise it was quoted: one word
                i, rest = closed
                if not _REDIR_OP_RE.search(rest):
                    break
            for m in _REDIR_OP_RE.finditer(rest):
                pass  # `>x>y`: only the last target can go on in the next word
            if m.string is rest:
                rest = rest[m.end():]
            if rest or i >= n:
                break
            if _REDIR_START_RE.match(seg[i]):
                if bare_operator:
                    i += 1  # `<<< '<x>'`: a quoted target
                else:
                    out[kept:] = [word]  # no target: `word` was a quoted text ending in `>`
                break
            rest = seg[i]
            i += 1
            if not (_SUBST_OPEN_RE.search(rest) or _REDIR_OP_RE.search(rest)):
                break
    return out


# What matters to a Bash comment, per quote state: an escaped character (with any `#` glued to
# it, which is then inside a word), a quote, and a `#` that begins a word.
_COMMENT_SCAN = {None: re.compile(r"""\\.\#*|\$'|['"]|(?<![^ \t;&|(])\#"""),
                 "'": re.compile(r"'"),
                 '"': re.compile(r"""\\.|\""""),
                 "$'": re.compile(r"\\.|'")}


def _drop_comments(cmd):
    """`cmd` without its Bash comments (an unquoted `#` that begins a word, to the end of that
    line). Read from the text, because the tokenizer's words no longer show quoting. The
    blank before the `#` stays, and heredoc bodies are copied as they are: only the first
    heredoc of a line is known, as in git_commit_parse.tokenize_cmd_segments.
    OVER-READING: a `#` after a blank inside `${x/ #/}`, or in quotes nested in a quoted
    `"$(...)"`, is cut as well, and so is a comment-like line in the body of a second heredoc
    on one line (`cat <<A <<B`); this is only ever probed in addition to the command as typed
    (_findings_one), so it can block more, never less.
    RESIDUAL (still missed): a comment inside a quoted `"$(...)"`, or on a line that a wrongly
    read quote (a second heredoc's body, an unclosed quote) seems to run into."""
    lines = cmd.splitlines()
    out = []
    state = None
    index = None
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        opened, pos = state, 0
        while True:
            m = _COMMENT_SCAN[state].search(line, pos)
            if not m:
                break
            pos = m.end()
            if m.group() == "#":
                line = line[:m.start()]
                break
            if not m.group().startswith("\\"):
                state = None if state else m.group()
        out.append(line)
        m = _parse._HEREDOC_MARKER_RE.search(line)
        if not m:
            continue
        before = line[:m.start()]
        if (_parse._scan_quote_state(before, None if opened == "$'" else opened) is not None
                and not _parse._in_open_subshell_or_backtick(before)):
            continue  # `<<WORD` inside quotes is text
        if index is None:  # line -> where it occurs; finding a terminator stays linear
            index = ({}, {})
            for k, text in enumerate(lines):
                index[0].setdefault(text, []).append(k)
                index[1].setdefault(text.lstrip("\t"), []).append(k)
        where = index[1 if m.group(1) else 0].get(m.group(3), [])
        k = bisect.bisect_left(where, i)
        if k < len(where):
            out.extend(lines[i:where[k] + 1])
            i = where[k] + 1
    return "\n".join(out)


def _names_pwd(word, dialect):
    """`word` uses the shell's current folder, `$PWD`."""
    return (_PS_PWD_RE if dialect == "powershell" else _BASH_PWD_RE).search(word) is not None


def _resolve_dir(p, here, dialect="bash"):
    """Real directory for a `cd`/`-C` argument, or None when it cannot be resolved.
    Handles ~, $VARS and Git Bash /c/... paths (PowerShell: $env:NAME, $HOME and $PWD).
    None means NO INFORMATION: callers
    must stop probing rather than fall back to a stale directory (REFUTE HIGH: an
    unresolved `cd /c/...` used to probe the OLD cwd and block on ITS state)."""
    if not p:
        return None
    if dialect == "powershell":
        # PowerShell expands only $env:/$HOME/~ here; it reads `/c/x` as `C:\c\x` and
        # leaves %VAR% alone (REFUTE round 3, M1).
        readings = [_expand_word(p, here, dialect)]
    else:
        # `$PWD` is `here`, never this hook's own PWD (missing or stale, 2026-12-13). The
        # guard's older reading (`~` from USERPROFILE, `%VAR%`) is used only where the first
        # one names no directory.
        readings = [_drive_path(_expand_word(p, here, dialect))]
        if not re.search(r"\$\{?PWD(?![A-Za-z0-9_])", p, re.I):
            readings.append(_drive_path(os.path.expandvars(os.path.expanduser(p))))
    for r in readings:
        if not os.path.isabs(r):
            if here is None:
                continue  # relative to an unknown directory -> no information
            r = os.path.join(here, r)
        # An ABSOLUTE target resolves even when `here` is unknown (REFUTE round 2, N1: after
        # a popd the guard used to skip `git -C <abs dirty> reset --hard` entirely).
        if os.path.isdir(r):
            return r
    return None


def _git_c_dir(seg):
    """Value of `git -C <dir>` in this segment, if any."""
    for i, t in enumerate(seg[:-1]):
        if t == "-C":
            return seg[i + 1]
        if t not in ("git",) and not t.startswith("-") and "=" not in t:
            break
    return None


# PowerShell location changers (names are case-insensitive): Set-Location and its aliases,
# Push-Location and its alias. Pop-Location / popd return to a location this parser does
# not track -> no information.
_PS_CD_NAMES = {"cd", "chdir", "sl", "set-location", "pushd", "push-location"}
_PS_POP_NAMES = {"popd", "pop-location"}
_PS_CD_PATH_PARAMS = {"-path", "-literalpath", "-lp", "-pspath"}
_PS_CD_VALUE_PARAMS = {"-stackname"}
_PS_DASHES = "\u2013\u2014\u2015"  # en dash, em dash, horizontal bar: PowerShell parameter dashes
_BASH_CD_BUILTINS = {"cd", "pushd", "popd"}


# Set-/Push-/Pop-Location parameters: full name -> canonical, and the aliases PowerShell
# matches EXACTLY (an alias is never prefix-matched). Includes the common parameters
# (REFUTE round 3, I3: `Set-Location -ErrorAction Stop <dir>` is a real move).
_PS_PARAM_NAMES = {
    "path": "path", "literalpath": "literalpath", "pspath": "literalpath",
    "passthru": "passthru", "stackname": "stackname",
    "erroraction": "erroraction", "warningaction": "warningaction",
    "informationaction": "informationaction", "progressaction": "progressaction",
    "errorvariable": "errorvariable", "warningvariable": "warningvariable",
    "informationvariable": "informationvariable", "outvariable": "outvariable",
    "outbuffer": "outbuffer", "pipelinevariable": "pipelinevariable",
    "verbose": "verbose", "debug": "debug", "whatif": "whatif", "confirm": "confirm",
}
_PS_PARAM_ALIASES = {
    "lp": "literalpath", "ea": "erroraction", "wa": "warningaction",
    "infa": "informationaction", "proga": "progressaction", "ev": "errorvariable",
    "wv": "warningvariable", "iv": "informationvariable", "ov": "outvariable",
    "ob": "outbuffer", "pv": "pipelinevariable", "vb": "verbose", "db": "debug",
    "wi": "whatif", "cf": "confirm",
}
_PS_PATH_PARAMS = {"path", "literalpath"}
_PS_SWITCH_PARAMS = {"passthru", "verbose", "debug", "whatif", "confirm"}


def _ps_param(token):
    """Canonical parameter for `-Tok` / `-Tok:value` (PowerShell accepts an unambiguous
    prefix of a full name; aliases match exactly), "?" when unknown or ambiguous, None
    when the token is not a parameter at all."""
    if not token.startswith("-") or token in ("-", "+"):
        return None
    name = token[1:].split(":", 1)[0].lower()
    if not name:
        return None
    if name in _PS_PARAM_ALIASES:
        return _PS_PARAM_ALIASES[name]
    if name in _PS_PARAM_NAMES:
        return _PS_PARAM_NAMES[name]
    hits = {canon for full, canon in _PS_PARAM_NAMES.items() if full.startswith(name)}
    return hits.pop() if len(hits) == 1 else "?"


def _cd_target(seg, dialect, mixed=False):
    """Location effect of `seg`: (None, None) when it is not a location command, else:
      ("cd", dir)    -- a move to `dir` (a str)
      ("push", dir)  -- save the current location(s), then move to `dir`
      ("pop", None)  -- return to the last saved location(s)
      ("stay", None) -- a location command with no usable target (bare push, PS7 `cd -`,
                        an unknown/ambiguous parameter ...): nothing to add

    The caller decides what a move MEANS (see _findings_one): only a bash `cd` replaces
    the probed directory; every other move only ADDS one. mixed=True (the tool's shell is
    unknown, the command is also read as PowerShell): the bash reading follows pushd/popd,
    which are real bash builtins, and ignores PowerShell-only names exactly as HEAD did."""
    head = seg[0]
    if dialect != "powershell":
        if head == "cd":
            return "cd", (seg[1] if len(seg) >= 2 else "~")
        if mixed:
            if head == "pushd":
                rest = seg[1:]
                # `pushd -n`, `pushd +N/-N` and a bare `pushd` do not change the directory.
                if not rest or any(x == "-n" or x[:1] in "+-" for x in rest):
                    return "stay", None
                return "push", rest[0]
            if head == "popd":
                return "pop", None
        return None, None
    name = head.lower()
    if name not in _PS_CD_NAMES and name not in _PS_POP_NAMES:
        return None, None
    args = [("-" + x[1:]) if x[:1] in _PS_DASHES else x for x in seg[1:]]
    target = None
    k = 0
    while k < len(args):
        x = args[k]
        if x == "--":  # end of parameters: the next word is positional
            if target is None and k + 1 < len(args):
                target = args[k + 1]
            break
        pname = _ps_param(x)
        if pname is None:
            if x in ("-", "+"):
                return "stay", None  # PS7 location history: not modelled
            if target is None:
                target = x
            k += 1
            continue
        if pname == "?":
            return "stay", None  # unknown/ambiguous parameter
        inline = x.split(":", 1)[1] if ":" in x else None
        if pname in _PS_SWITCH_PARAMS:
            k += 1
            continue
        if pname in _PS_PATH_PARAMS:
            if inline:
                target = inline
                k += 1
            else:  # `-Path <dir>` and `-Path: <dir>`
                if k + 1 < len(args):
                    target = args[k + 1]
                k += 2
            continue
        k += 1 if inline else 2  # a value-taking parameter (-StackName s, -ErrorAction Stop)
    if name in _PS_POP_NAMES:
        return "pop", None
    if target is None:
        return "stay", None  # bare Push-Location stays; bare Set-Location: PS5 stays, PS7 home
    return ("push" if name in ("pushd", "push-location") else "cd"), target


def findings(cmd, cwd, dialects=("bash",)):
    """Hits from reading `cmd` in each dialect, de-duplicated. A non-Bash tool is read both
    ways (git_commit_parse.shell_dialects) and EITHER reading's affirmative evidence counts;
    each reading is still fail-open on its own.

    ORDER (REFUTE rounds 7-9): the union-only location tracking costs (#location changes x
    #git commands) probes; a reading that runs past the HOOK timeout is killed and the
    command runs (PROBE_BUDGET now stops the probes first). So PASS 0 follows locations as the old guard did -- bash rules, mixed=False,
    legacy=True: only `cd` moves, one directory (with a `$PWD` target, bases_for's two), and once that directory is unknown it
    STAYS unknown and the scan stops, as the old guard's did (round 9: resolving later
    absolute targets there let 1500 `-C` probes after a bad `cd` take 70 s) -- so it finds
    the old guard's hits at about the old guard's cost, and a hit there returns at once.
    Every block the old guard made is therefore made in about the old time (an unknown or
    git-rejected pathspec mode costs up to four more probes per segment; arguments the shell
    rewrites, redirections and comments add readings, _shell_args and _findings_one, after the
    typed one). Only when pass 0 finds nothing do the wider readings run (bash with pushd/popd, then PowerShell).
    A timed-out probe of a destructive form is a hit too (TIMED_OUT), and ends the scan.
    RESIDUAL: when pass 0 blocks, hits only a wider reading would add are not listed in
    the block message (the decision is the same; the message is not exhaustive)."""
    out = []
    seen = set()

    def add(hits):
        for hit in hits:
            key = (hit[0], hit[1])
            if key not in seen:
                seen.add(key)
                out.append(hit)

    if "bash" in dialects:
        add(_findings_one(cmd, cwd, "bash", mixed=False, legacy=True))
        if out or len(dialects) == 1:
            return out
    for dialect in sorted(dialects, key=lambda d: d != "bash"):
        if out:
            break
        for hit in _findings_one(cmd, cwd, dialect, mixed=len(dialects) > 1):
            key = (hit[0], hit[1])
            if key not in seen:
                seen.add(key)
                out.append(hit)
    return out


def _union(a, b):
    return a + [x for x in b if x not in a]


TIMED_OUT = ("the check timed out",)  # a hit's `lost`: unknown, not evidence


def _findings_one(cmd, cwd, dialect, mixed=False, legacy=False):
    """The command as typed; if that finds nothing and it holds redirections, once more
    without them; then (bash) both again without its comments.
    2026-12-13: read as arguments, `> /dev/null` made the probe fail (a path outside the repository) or narrowed a `git clean`, and the command was allowed. A whole
    second pass, so it only ever adds evidence.
    2026-12-14: `git clean -fd # tidy up` was allowed in the same way, and the words of a
    comment could also act as options (`git restore a.txt # not --staged`). COST: a comment
    behind a git command or `cd` doubles the probes when nothing is lost, and so does one that
    names a git command or `cd` after `&&`, `||`, `;` or `|` standing as a word of its own
    (`# then cd x && git log`): the parse lib reads that as a command, and the typed reading
    then follows the comment's `cd` too. Other comments add none. A comment that names a
    dirty path still blocks, as before.
    COST: one `<` or `>` in the command doubles the probes of a command that loses
    nothing (PROBE_BUDGET still bounds them). A line of a multi-line quoted message that
    reads as a destructive command blocks with a redirection in it as it does without."""
    readings = [(cmd, None)]
    if dialect == "bash" and "#" in cmd:
        try:
            readings.append((_drop_comments(cmd), cmd))
        except Exception:
            pass  # the command as typed still counts
    for text, typed in readings:
        for bare in (False, True):
            if bare and not re.search(r"[<>]", text):
                continue
            try:
                hits = _findings_one_unguarded(text, cwd, dialect, mixed, legacy, bare, typed)
            except Exception:
                hits = []  # fail open for THIS reading only; the other readings still count
            if hits:
                return hits
    return []


def _reading_hits(where, sub, args, fetches, seg, pmode, cmd=""):
    """What one reading of a git command would lose in `where`: a list of `lost` lists (the
    memory form, the uncommitted-work form). Raises TimeoutExpired; every other failure is
    no information."""
    hits = []
    try:
        mem = memory_hazard(where, sub, list(args), list(fetches), segment_config(seg), pmode)
    except subprocess.TimeoutExpired:
        raise
    except Exception:
        mem = []
    if mem:
        hits.append(mem)
    try:
        c = classify(sub, list(args))
        if c and c[0] == "clean-unforced":
            c = None if _clean_needs_force(where, seg, cmd) else ("clean", c[1])
        lost = at_risk(where, c[0], c[1], pmode) if c else None
    except subprocess.TimeoutExpired:
        if hits:
            return hits
        raise
    except Exception:
        lost = None
    if lost:
        hits.append(lost)
    return hits


def _findings_one_unguarded(cmd, cwd, dialect, mixed, legacy=False, bare=False, commented=None):
    """Location tracking keeps a LIST of candidate directories; a git command is probed in
    every one of them.

    THE RULE (REFUTE round 4, after four rounds in which every case-by-case attempt to
    FOLLOW a PowerShell location change produced new false allows -- conditional moves after
    `&&`/`||`, parameter-binding errors, untracked pushes, `$` and wildcard targets, Win32
    trailing-dot/space normalisation): only a bash `cd` REPLACES the candidates, exactly as
    at HEAD. Every other location change -- every PowerShell one (Set-Location and aliases,
    including `cd` in the PowerShell reading), push, pop, and the bash reading's pushd/popd --
    only ADDS candidates. HEAD ignored all of those, so this reading's candidates are always
    a superset of HEAD's single directory: it cannot probe less than HEAD did, by
    construction rather than by enumeration.

    COST (deliberate): `Set-Location <clean>; git reset --hard` from a DIRTY cwd still blocks,
    exactly as at HEAD. `git -C <dir> ...` resolves to exactly one directory and is the way
    through; the block message already says so.

    legacy=True (findings() pass 0 only): once the candidate list is empty -- the old
    guard's "directory unknown" -- stop, exactly as the old guard did; the absolute-target
    resolution after an unknown directory (round 2, N1) is left to the wider readings. The
    Bash tool runs only pass 0.

    bare=True: redirections are dropped first (_strip_redirects); nothing is probed when
    that changes no segment.

    commented: the command `cmd` was before its comments were dropped (_drop_comments);
    nothing is probed when that changed no git command and no location change."""
    out = []
    if dialect == "powershell":
        segs = _parse.tokenize_cmd_segments(cmd, dialect="powershell")
    else:
        segs = _parse.tokenize_cmd_segments(cmd, dialect=dialect)
    if commented is not None:
        def acted_on(ss):  # what the loop below reads: location changes and git commands
            return [s for s in ss if s and (_cd_target(s, dialect, mixed)[0]
                                            or _parse._segment_git_subcommand_and_args(s))]
        if acted_on(segs) == acted_on(_parse.tokenize_cmd_segments(commented, dialect=dialect)):
            return out
    if bare:
        typed = segs
        segs = [_strip_redirects(seg, dialect) for seg in typed]
        if segs == typed:
            return out
    heres = [cwd]
    stack = []    # candidate lists saved by pushes; a pop adds the saved list back
    fetches = []  # (sub, args) of fetch/pull segments earlier in this command (OI-409)

    def bases_for(target):
        # A `cd` is followed even when it may not have run in this shell (`false && cd x`,
        # `cd x | cat`, `cd x &`), so `$PWD` may still be the session's folder: both count
        # (REFUTE 2026-12-13, B2). COST: `cd clean && git -C "$PWD" reset --hard` blocks
        # when the session's folder is dirty.
        if target and _names_pwd(target, dialect):
            return _union(heres, [cwd])
        return heres

    def resolve_all(target, bases):
        new = []
        for base in bases or [None]:
            r = _resolve_dir(target, base, dialect)
            if r is None:
                continue
            r = os.path.normpath(r).replace("\\", "/")  # one spelling, or `d/x/..` is probed again
            if r not in new:
                new.append(r)
        return new

    for seg in segs:
        if legacy and not heres:
            break  # the old guard's unknown directory is sticky: nothing more is probed
        if not seg:
            continue
        kind, target = _cd_target(seg, dialect, mixed)
        if kind:
            if dialect != "powershell" and seg[0] == "cd":
                heres = resolve_all(target, bases_for(target))  # unresolvable -> nothing
            elif kind in ("cd", "push"):
                if kind == "push":
                    stack.append(list(heres))
                heres = _union(heres, resolve_all(target, heres))
            elif kind == "pop":
                heres = _union(heres, stack.pop() if stack else [])
            continue
        sa = _parse._segment_git_subcommand_and_args(seg)
        if not sa:
            continue
        sub, args = sa
        if sub == "fetch":
            fetches.append((sub, list(args)))
            continue
        words = [a for a in args if not a.startswith("-")] if sub == "remote" else []
        if words and words[0] == "update":
            # `git remote [-v] update [<remote|group>...]` fetches them all (merge gate N5,
            # N7): the subcommand is the first non-option word.
            names = words[1:]
            fetches.append(("fetch", ["--multiple"] + names if names else ["--all"]))
            continue
        cdir = _git_c_dir(seg)
        wheres = []
        pwds = {}  # where -> the shell's own folder(s), which `$PWD` names (not `-C`'s)
        for base in bases_for(cdir) or [None]:
            w = _resolve_dir(cdir, base, dialect) if cdir else base
            if w is None:
                continue  # unresolvable directory -> no information for that base
            if w not in wheres:
                wheres.append(w)
            pwds.setdefault(w, []).append(base)
        pmode = pathspec_mode(seg, cmd)
        shown = " ".join(["git", sub] + list(args))[:200]
        for where in wheres:
            # As typed first, then as the shell expands it (only when that differs).
            readings = [list(args)]
            for pwd in pwds[where]:
                expanded = _shell_args(args, pwd, dialect)
                if expanded not in readings:
                    readings.append(expanded)
            for rargs in readings:
                try:
                    found = _reading_hits(where, sub, rargs, fetches, seg, pmode, cmd)
                except subprocess.TimeoutExpired:
                    # Stop: more probes would only be slower. Evidence already found decides
                    # (and is the better message); otherwise the timeout does.
                    return out or [(shown, where, TIMED_OUT)]
                if found:
                    out.extend((shown, where, lost) for lost in found)
                    break
        # The old guard skipped a segment whose directory did not resolve BEFORE recording
        # its pull; pass 0 must too (REFUTE round 10: recording 600 unresolvable `-C x pull`s
        # made every later claude-home probe replay them all -- 60 s, a fail-open).
        if sub == "pull" and (wheres or not legacy):
            fetches.append((sub, list(args)))
    return out


def _safe(text):
    return "".join(ch for ch in str(text) if ch == " " or ch.isprintable())[:400]


# SHELL-TOOL SCOPE (cross-repo audit 2026-11-23, HIGH): PowerShell, Desktop Commander
# start_process / interact_with_process, the terminal panel's run_in_terminal and Windows-MCP
# PowerShell run git just
# like Bash, so this guard judges all of them (dispatcher chain "shell"). The command line is
# read through tool_call_paths.shell_text (interact_with_process carries it in `input`). If that
# lib cannot load, the scope degrades to the previous Bash-only behaviour, never wider.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
    from tool_call_paths import is_git_shell_tool as _is_shell_tool, shell_text as _shell_text  # noqa: E402
except Exception:  # noqa: BLE001
    sys.stderr.write("WARNING (%s, DEGRADED): tool_call_paths did not load -- this guard is "
                     "judging Bash and Monitor ONLY; PowerShell / Desktop Commander / terminal git is "
                     "UNGUARDED until the lib is fixed.\n" % os.path.basename(__file__))
    def _is_shell_tool(tool_name):
        return tool_name in ("Bash", "Monitor")

    def _shell_text(tool_name, tool_input):
        return tool_input.get("command") if isinstance(tool_input, dict) else None


def main():
    global _deadline
    _deadline = time.monotonic() + PROBE_BUDGET
    raw = sys.stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    if not _is_shell_tool(payload.get("tool_name")):
        return 0
    cmd = _shell_text(payload.get("tool_name"), payload.get("tool_input") or {}) or ""
    if not cmd or _parse is None:
        return 0
    if not any(w in cmd for w in ("checkout", "restore", "switch", "reset", "clean",
                                   "merge", "pull", "rebase", "cherry-pick", "revert",
                                   "read-tree")):
        return 0
    cwd = payload.get("cwd") or os.getcwd()
    try:
        dialects = _parse.shell_dialects(payload.get("tool_name"))
    except Exception:
        dialects = ("bash",)  # an older parse lib: the previous behaviour, never narrower
    hits = findings(cmd, cwd, dialects)
    if not hits:
        return 0

    session_id = payload.get("session_id") or ""
    if _override_tokens is not None:
        try:
            tier = _override_tokens.Tier(OVERRIDE_BASENAME, "destructive-git", 3600)
            if _override_tokens.token_grants(session_id, tier) is not None:
                return 0
        except Exception:
            pass

    token = os.path.join(
        _override_tokens.sessions_root() if _override_tokens else "<sessions>",
        session_id or "<session>", "overrides", OVERRIDE_BASENAME).replace("\\", "/")
    override = (
        "    path: %s\n    valid: 60 min, multi-use\n"
        "    content:\n      scope: destructive-git\n      session: %s\n"
        "      reason: <why Gabriel approved this>" % (token, session_id or "<session>"))
    if hits[0][2] is TIMED_OUT:
        c, where, _lost = hits[0]
        sys.stderr.write(
            "BLOCKED (%s): the check for uncommitted work timed out, so this command was not "
            "run.\n"
            "  cmd:  %s\n  repo: %s\n"
            "  It can discard uncommitted work, and git did not answer in time (%d s per check, "
            "%d s in all).\n"
            "  Nothing is known to be at risk; the machine is probably busy.\n"
            "  Do this: RETRY the same command in a moment. If it keeps timing out, run\n"
            "  `git status` in that repo to see what is uncommitted and why git is slow, or\n"
            "  split a long command into shorter ones.\n"
            "  If Gabriel has approved running it unchecked, write this override and retry:\n%s\n"
            % (GUARD_NAME, _safe(c), _safe(where), GIT_TIMEOUT, PROBE_BUDGET, override))
        sys.exit(2)
    parts = []
    for c, where, lost in hits:
        shown = "; ".join(_safe(x) for x in lost[:6])
        more = "" if len(lost) <= 6 else " (+%d more)" % (len(lost) - 6)
        parts.append("  cmd:  %s\n  repo: %s\n  would discard: %s%s"
                     % (_safe(c), _safe(where), shown, more))
    reason = (
        "this command would DISCARD uncommitted work.\n%s\n"
        "  Uncommitted edits may be another session's or your own reviewed fixes.\n"
        "  NOTE: a bare command is probed in the SESSION cwd, not a directory you `cd`-ed\n"
        "  to in an earlier call. If that repo is wrong, re-run as `git -C <dir> ...` or\n"
        "  `cd <dir> && ...` in the same call.\n"
        "  Do this instead: commit or set aside first (a WIP commit, or\n"
        "  `git stash push -u -m <unique-tag>` then apply by SHA), or narrow the pathspec.\n"
        "  If Gabriel has approved discarding it, write this override and retry:\n%s"
        % ("\n".join(parts), override))
    sys.stderr.write("BLOCKED (%s): %s\n" % (GUARD_NAME, reason))
    sys.exit(2)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)
