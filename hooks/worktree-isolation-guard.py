"""Worktree-isolation guard -- PreToolUse hook, matcher: Bash.

BLOCKS a `git commit` that lands BLAST-RADIUS paths in the MAIN checkout of a shared ORA
repo. The same commit from a linked worktree is allowed. This is CLAUDE.md's own rule --
"Shared-checkout = SINGLE-WRITER before editing any shared single-instance file/repo under
~/.claude ... isolate via a worktree" -- moved from doctrine into enforcement.

WHY IT EXISTS (OI-252): commit-hygiene-guard.py has WARNED about branch identity since
2026-08-09 and the warning is demonstrably read past -- OI-247 (2026-09-08: a CLAUDE.md
change bypassed its own claimed worktree+PR process), and the live checkout on 2026-09-10
(HEAD parked on a feature branch, 29 ahead / 84 behind origin/main, 77 dirty paths, 6
linked worktrees).

WHY A SEPARATE FILE RATHER THAN A FLAG ON commit-hygiene-guard: that guard's SAFETY
INVARIANT (:42) fixes it as "warn-only, fail-open BY CONSTRUCTION", and :70-73 records that
its detection deliberately OMITS adversarial tearing defence *because* it only prints. A
blocking gate must not rest on detection built for advisories. That invariant is asserted
behaviourally by tests/test-worktree-isolation-guard.py check 14.

DESIGN HISTORY -- REPLACES A SESSION-STATE DESIGN KILLED BY REFUTE (2026-09-10). The first
implementation blocked when the destination branch differed from one recorded on the
session's first commit. An adversarial pass found four HIGH defects, all inherent to that
premise: the record was keyed per session rather than per (session, repo); "established"
was never modelled, so `git checkout -b` and even `git worktree add -b` -- this guard's own
remediation -- false-blocked; and a session whose first commit landed on the parked peer
branch recorded THAT as canonical, inverting on the exact case the guard existed for. The
worktree signal needs NO state, so that whole failure class is structurally gone.

SAFETY INVARIANT -- fail-open BY CONSTRUCTION. Blocks only on THREE affirmative signals:
  (a) the commit candidate set contains a root-anchored blast-radius path, AND
  (b) the repo is a MAIN checkout, not a linked worktree, AND
  (c) the repo root is one of the ORA shared checkouts.
Any missing, unresolvable or unreadable signal yields "no information" -> ALLOW. No lock is
ever held. Every git call is timeout-bounded (a shared checkout with several worktrees can
contend on index.lock; peers cap at 5-8s and so does this).

BLOCKING CONTRACT: main() calls sys.exit(2) directly. It must NEVER merely `return` a
non-zero code -- pretooluse-dispatcher runs guards IN-PROCESS first and reads rc only from
SystemExit, so a returned value is silently discarded and the commit proceeds while
"BLOCKED" sits unread in stderr. That defect shipped in this guard's first draft and was
caught only by refute; test "C1" pins it via the dispatcher path.

WHICH REPO (audit 2026-12-10 #9): the repo is the one each `git commit` lands in, not the
payload cwd. `cd <shared> && git commit` and `git -C <shared> commit` from anywhere else used
to pass, and `cd <worktree> && git commit` from the main checkout -- this guard's own
remediation -- was judged against the wrong repo. commit_sites() follows cd/pushd/popd,
subshells, `-C`, variables assigned in the same command, $(pwd) and
$(git rev-parse --show-toplevel). A directory it cannot resolve is "no information" -> ALLOW.
Known gaps: --git-dir/--work-tree, GIT_DIR, aliases, for-loop variables, a `cd` inside a
pipeline, and a commit inside a script, `bash -c`, `cmd /c` or a `$(...)`.

SIGNAL (a) IS ROOT-ANCHORED, deliberately: eos-review-gate.py:271-276 records reverting a
substring `hooks/` match because it flagged idiomatic `src/hooks/useX.ts`. Same rule here.

OVERRIDE: allow-shared-checkout-commit, 60 min, multi-use -- same shape as
allow-config-write (config-write-guard.py:131).
"""
import functools
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
GUARD_NAME = "worktree-isolation-guard"
OVERRIDE_BASENAME = "allow-shared-checkout-commit"
GIT_TIMEOUT = 8

# ORA's shared single-instance checkouts (CLAUDE.md single-writer rule). The env var is a
# TEST SEAM ONLY -- it must never be set in settings.json or a scheduled-task context.
DEFAULT_SHARED_ROOTS = (
    r"C:\Users\Owner\.claude",
    r"C:\Users\Owner\ora-skills",
    r"C:\Users\Owner\website-canonical",
    r"C:\Users\Owner\oxford-command-center",
)

# Root-anchored blast-radius rules. First path segment, or an exact basename at any depth
# for the named single-instance files.
BLAST_TOP_DIRS = ("hooks",)
BLAST_BASENAMES = (
    "settings.json", "settings.local.json", "claude.md",
    "confidential-terms.json", "confidential-repos.json", "scheduled-tasks.json",
)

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


try:
    from seam_gate import seam_path_list as _seam_path_list
except Exception:  # noqa: BLE001 -- fail CLOSED: a broken lib ignores the seam
    def _seam_path_list(name, environ=None, sep=None):
        return None


def _shared_roots():
    raw = _seam_path_list("WORKTREE_ISOLATION_SHARED_ROOTS")
    roots = raw.split(os.pathsep) if raw else list(DEFAULT_SHARED_ROOTS)
    out = []
    for r in roots:
        r = r.strip()
        if not r:
            continue
        try:
            out.append(os.path.normcase(os.path.abspath(r)))
        except Exception:
            continue
    return out


def _git(repo, *args):
    env = dict(os.environ)
    for v in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
              "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
        env.pop(v, None)
    return subprocess.run(("git",) + args, cwd=repo, capture_output=True, text=True,
                          env=env, timeout=GIT_TIMEOUT)


@functools.lru_cache(maxsize=None)  # one probe per directory per command
def _repo_root(cwd):
    try:
        r = _git(cwd, "rev-parse", "--show-toplevel")
    except Exception:
        return None
    if r.returncode != 0:
        return None
    top = (r.stdout or "").strip()
    return top or None


@functools.lru_cache(maxsize=None)
def _is_linked_worktree(repo):
    """True when this checkout is a LINKED worktree. Unresolvable -> None (no info)."""
    try:
        a = _git(repo, "rev-parse", "--git-dir")
        b = _git(repo, "rev-parse", "--git-common-dir")
    except Exception:
        return None
    if a.returncode != 0 or b.returncode != 0:
        return None
    ga, gb = (a.stdout or "").strip(), (b.stdout or "").strip()
    if not ga or not gb:
        return None
    try:
        ga = os.path.normcase(os.path.abspath(os.path.join(repo, ga)))
        gb = os.path.normcase(os.path.abspath(os.path.join(repo, gb)))
    except Exception:
        return None
    return ga != gb


def _is_blast_radius(rel):
    p = rel.replace("\\", "/").strip("/").lower()
    if not p:
        return False
    parts = p.split("/")
    if parts[0] in BLAST_TOP_DIRS:
        return True
    base = parts[-1]
    if base in BLAST_BASENAMES:
        return True
    # `.env`, `.env.local`, `foo.env` -- but not `x.envelope.json`.
    if base == ".env" or base.startswith(".env.") or base.endswith(".env"):
        return True
    if "credentials" in base:
        return True
    return False


def _relative(repo, abs_path):
    try:
        rel = os.path.relpath(abs_path, repo)
    except Exception:
        return None
    if rel.startswith(".."):
        return None
    return rel


_ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.S)
# PowerShell `[type]$name = value`. The shared scanner drops assignments, so read them from the text.
# An unquoted value is a command (`$old = Get-Location`) unless it is another variable.
_PS_ASSIGN_RE = re.compile(
    r"""(?:^|;)[ \t]*(?:\[[\w.]+\][ \t]*)?\$([A-Za-z_]\w*)[ \t]*=[ \t]*"""
    r"""(?:'([^'\r\n]*)'|"([^"\r\n]*)"|(\$[^\s'"`;|&()]+))[ \t]*(?=[;\r]|$)""", re.M)
_VAR_RE = re.compile(r"\$(?:\{(?:env:)?(\w+)\}|(?:env:)?(\w+))", re.I)
# The two command substitutions whose value is known without running anything.
_TOPLEVEL_RE = re.compile(
    r"\$?\(\s*git rev-parse --show-toplevel\s*(?:2>\s*\S+?)?\s*\)|`git rev-parse --show-toplevel`")
# PowerShell assigns a command's output without parentheses.
_PS_TOPLEVEL_RE = re.compile(
    r"(?<==)[ \t]*git rev-parse --show-toplevel[ \t]*(?:2>[ \t]*\S+?)?[ \t]*(?=[;\r\n]|$)")
_PWD_RE = re.compile(r"\$\(\s*pwd\s*\)|`pwd`")
_TOPLEVEL_VAR = "_WIG_TOPLEVEL"
_REDIRECT_RE = re.compile(r"^(?:\d*|&)(?:>>?|<)(?:&\d|.+)$")
_REDIRECT_OP_RE = re.compile(r"^(?:\d*|&)(?:>>?|<)$")
_CREATES_DIR_RE = re.compile(r"\b(?:mkdir|md|clone|worktree\s+add|New-Item)\b", re.I)
_CD = {"cd", "chdir", "sl", "set-location"}
_PUSH = {"pushd", "push-location"}
_POP = {"popd", "pop-location"}


class _Shell(object):
    """Where a command line is, as far as its text says. `here` None = unknown directory."""

    def __init__(self, cwd, powershell, literal_paths, creates_dir):
        self.here, self.prev = cwd, None
        self.powershell = powershell
        # False for the bash reading of a PowerShell-family command, whose backslash paths
        # arrive mangled: a missing directory there says nothing.
        self.literal_paths = literal_paths
        self.creates_dir = creates_dir
        self.vars = {}

    def set_var(self, name, value):
        self.vars[name.lower() if self.powershell else name] = value

    def expand(self, text):
        """`text` with its variables filled in, or None when any part is unknown."""
        missing = []

        def value(m):
            name = m.group(1) or m.group(2)
            key = name.lower() if self.powershell else name
            if name == _TOPLEVEL_VAR:
                v = _repo_root(self.here) if self.here else None
            elif key in self.vars:
                v = self.vars[key]
            elif name.upper() == "PWD":
                v = self.here
            else:
                v = os.environ.get(name)
                if v is None and name.upper() == "HOME":
                    v = os.path.expanduser("~")
            if v is None:
                missing.append(name)
                return ""
            return v

        out = _VAR_RE.sub(value, text)
        return None if missing or "$(" in out or "`" in out else out

    def resolve(self, target):
        """(directory or None, True when the target is a plain path that does not exist)."""
        path = self.expand(target)
        if not path or path.startswith("("):  # PowerShell `cd (Join-Path ...)`: computed
            return None, False
        path = os.path.expanduser(path)
        if re.match(r"^/[A-Za-z](/|$)", path):  # Git Bash /c/x -> C:/x
            path = path[1].upper() + ":/" + path[3:]
        if os.name == "nt" and path.startswith("/"):
            return None, False  # /tmp and other Git Bash mounts: not visible from here
        if not os.path.isabs(path):
            if self.here is None:
                return None, False
            path = os.path.join(self.here, path)
        if os.path.isdir(path):
            return os.path.normpath(path), False
        return None, self.literal_paths and not self.creates_dir and not set("*?[{") & set(path)

    def cd(self, target):
        if target == "-":
            self.here, self.prev = self.prev, self.here
            return
        where, missing = self.resolve(target)
        if missing:
            return  # the cd fails and the shell stays where it is
        self.here, self.prev = where, self.here


def _plain(token):
    """A token made safe to re-tokenize: newlines and heredoc markers carry no path meaning."""
    return shlex.quote(re.sub(r"[\r\n]+|<<", " ", token))


def _rebased(args, where, repo, after_dashes):
    """`args` with file arguments rewritten relative to the repo root: the shared parser joins
    them to the root, but git reads them relative to the directory it runs in."""
    if os.path.normcase(os.path.abspath(where)) == os.path.normcase(os.path.abspath(repo)):
        return list(args)
    out, paths = [], not after_dashes
    for a in args:
        if a == "--":
            paths = True
        elif paths and a and not a.startswith(("-", ":")):
            rel = _relative(repo, os.path.join(where, a))
            a = a if rel is None else rel.replace("\\", "/")
        out.append(a)
    return out


def _one_line_quotes(cmd):
    """`cmd` with newlines inside quotes turned into spaces: the shared tokenizer reads line by
    line, so a `cd` line inside a quoted message looked like a command. Left alone when there is
    a heredoc (the tokenizer excises its body itself) or the quotes do not balance."""
    if "<<" in cmd:
        return cmd
    out, quote, i = [], None, 0
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and quote != "'" and i + 1 < len(cmd):
            out.append(cmd[i:i + 2])
            i += 2
            continue
        if quote:
            if c == quote:
                quote = None
            elif c in "\r\n":
                c = " "
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or cmd[i - 1].isspace() or cmd[i - 1] in ";&|("):
            end = cmd.find("\n", i)
            end = len(cmd) if end == -1 else end
            out.append(cmd[i:end])
            i = end
            continue
        out.append(c)
        i += 1
    return cmd if quote else "".join(out)


def _open_groups(seg):
    """(segment without leading `(` and shell words, number of subshells it opens)."""
    seg, opened = list(seg), 0
    while seg:
        if seg[0].startswith("("):
            opened += 1
            seg[0] = seg[0][1:]
            if not seg[0]:
                seg = seg[1:]
        elif seg[0] in _parse._LEADING_SHELL_WORDS:
            seg = seg[1:]
        else:
            break
    return seg, opened


def _close_groups(seg, depth):
    """(segment without the `)`s that end subshells, number it closes). Redirects may follow the
    `)`; a `)` that belongs to a `$(...)` or array value is balanced within the segment."""
    if not depth:
        return seg, 0
    body = list(seg)
    while body:
        if _REDIRECT_RE.match(body[-1]) and not body[-1].endswith(")"):
            body = body[:-1]
        elif len(body) > 1 and _REDIRECT_OP_RE.match(body[-2]) and not body[-1].endswith(")"):
            body = body[:-2]
        else:
            break
    if not body:
        return seg, 0
    body[-1] = re.sub(r"\)(?:\d*|&)>.*$", ")", body[-1], flags=re.S)
    extra = sum(w.count(")") - w.count("(") for w in body)
    trailing = len(body[-1]) - len(body[-1].rstrip(")"))
    n = max(0, min(depth, extra, trailing))
    if not n:
        return seg, 0
    body[-1] = body[-1][:-n]
    return (body if body[-1] else body[:-1]), n


def _sites_in(segments, sh):
    """[(directory, [(directory, add args)...], commit args)] per `git commit`, in run order."""
    stack, subshells, adds, sites = [], [], [], []
    for seg in segments:
        seg, opened = _open_groups(seg)
        subshells.extend([(sh.here, sh.prev)] * opened)  # a subshell's cd ends with it
        words, closed = _close_groups(seg, len(subshells))
        assigned = []
        while words and _ASSIGN_RE.match(words[0]):
            assigned.append(words[0])
            words = words[1:]
        for w in assigned if words else ():
            if w.count("(") > w.count(")") or w.count("`") % 2:
                sh.set_var(w.split("=", 1)[0], None)  # an unquoted $(...) that spans words
        head = words[0].lower() if words else ""
        if not words or words[0] in ("export", "local", "declare"):
            for w in assigned + words[1:]:
                m = _ASSIGN_RE.match(w)
                if m:
                    sh.set_var(m.group(1), sh.expand(m.group(2)))
        elif head in _CD or head in _PUSH:
            args = [w for w in words[1:]
                    if (w == "-" or not w.startswith("-")) and w.lower() != "/d"
                    and not _REDIRECT_RE.match(w)]
            if head in _PUSH:
                stack.append(sh.here)
            sh.cd(args[0] if args else "~")
        elif head in _POP:
            sh.here, sh.prev = (stack.pop() if stack else None), sh.here
        else:
            parsed = _parse._segment_git_subcommand_and_args(words)
            if parsed and parsed[0] in ("add", "commit"):
                where = sh.here
                opts = words[1:len(words) - len(parsed[1]) - 1]
                for i, tok in enumerate(opts):
                    if tok == "-C" and i + 1 < len(opts):
                        saved, sh.here = sh.here, where
                        where = sh.resolve(opts[i + 1])[0]
                        sh.here = saved
                if parsed[0] == "add":
                    adds.append((where, parsed[1]))
                else:
                    sites.append((where, list(adds), parsed[1]))
        for _ in range(closed):
            sh.here, sh.prev = subshells.pop()
    return sites


def commit_sites(cmd, cwd, tool_name):
    """Every reading of the command counts: a non-Bash tool is read as PowerShell AND bash."""
    out = []
    creates = bool(_CREATES_DIR_RE.search(cmd))
    cmd = _PWD_RE.sub("$PWD", _TOPLEVEL_RE.sub("$" + _TOPLEVEL_VAR, cmd))
    for dialect in _parse.shell_dialects(tool_name):
        ps = dialect == "powershell"
        sh = _Shell(cwd, ps, ps or tool_name in ("Bash", "Monitor"), creates)
        if ps:
            seen = set()
            text = _PS_TOPLEVEL_RE.sub(lambda m: "$" + _TOPLEVEL_VAR, cmd)
            for name, single, double, bare in _PS_ASSIGN_RE.findall(text):
                # Assigned twice: which value applies is unknown here.
                sh.set_var(name, None if name.lower() in seen
                           else single or sh.expand(double or bare))
                seen.add(name.lower())
        segs = _parse.tokenize_cmd_segments(cmd if ps else _one_line_quotes(cmd), dialect=dialect)
        for site in _sites_in(segs, sh):
            if site not in out:
                out.append(site)
    return out


def _blast_hits(site):
    """(repo, [blast-radius paths]) when this commit lands some in a shared MAIN checkout."""
    where, adds, commit_args = site
    repo = _repo_root(where) if where else None
    if not repo:
        return None
    # SIGNAL (c): only ORA's shared single-instance checkouts are in scope.
    if os.path.normcase(os.path.abspath(repo)) not in _shared_roots():
        return None
    # SIGNAL (b): a linked worktree is exactly what we want people to use.
    linked = _is_linked_worktree(repo)
    if linked is None or linked:
        return None
    # SIGNAL (a): what will this commit actually land? Only this commit and the adds made in
    # the same repo before it are put to the shared parser.
    lines = []
    for add_dir, add_args in adds:
        add_repo = _repo_root(add_dir) if add_dir else None
        if add_repo and os.path.normcase(add_repo) == os.path.normcase(repo):
            lines.append(["git", "add"] + _rebased(add_args, add_dir, repo, False))
    lines.append(["git", "commit"] + _rebased(commit_args, where, repo, True))
    cands = _parse.candidate_paths(repo, "\n".join(" ".join(map(_plain, ln)) for ln in lines))
    hits = []
    for c in cands or ():
        rel = _relative(repo, c)
        if rel and _is_blast_radius(rel):
            hits.append(rel.replace("\\", "/"))
    return (repo, hits) if hits else None


def _safe(text):
    """Strip control characters before putting counterparty-controlled text (branch
    names, paths) into model-visible output. Mirrors commit-hygiene-guard._safe."""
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
    raw = sys.stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    if not _is_shell_tool(payload.get("tool_name")):
        return 0
    cmd = _shell_text(payload.get("tool_name"), payload.get("tool_input") or {}) or ""
    if not cmd or _parse is None:
        return 0

    if "commit" not in cmd:
        return 0
    cwd = payload.get("cwd") or os.getcwd()
    found = None
    for site in commit_sites(cmd, cwd, payload.get("tool_name")):
        try:
            found = _blast_hits(site)
        except Exception:
            found = None  # no information about THIS commit; the others still count
        if found:
            break
    if not found:
        return 0
    repo, hits = found

    session_id = payload.get("session_id") or ""
    if _override_tokens is not None:
        try:
            tier = _override_tokens.Tier(OVERRIDE_BASENAME, "shared-checkout-commit", 3600)
            if _override_tokens.token_grants(session_id, tier) is not None:
                return 0
        except Exception:
            pass

    hits = sorted(set(hits))
    shown = ", ".join(_safe(h) for h in hits[:5])
    more = "" if len(hits) <= 5 else " (+%d more)" % (len(hits) - 5)
    token = os.path.join(
        _override_tokens.sessions_root() if _override_tokens else "<sessions>",
        session_id or "<session>", "overrides", OVERRIDE_BASENAME).replace("\\", "/")
    reason = (
        "this commit lands BLAST-RADIUS paths in the MAIN checkout of a shared repo.\n"
        "  repo:  %s\n  paths: %s%s\n"
        "  CLAUDE.md: shared checkouts are SINGLE-WRITER -- isolate via a worktree.\n"
        "  Other sessions commit here concurrently; landing blast-radius changes in the\n"
        "  main checkout is how OI-247 happened.\n"
        "  Do this instead:\n"
        "    git worktree add .claude/worktrees/<name> -b <branch> origin/main\n"
        "    (make the change there, then open a PR)\n"
        "  If Gabriel has approved committing directly here, write this override and retry:\n"
        "    path: %s\n    valid: 60 min, multi-use\n"
        "    content:\n      scope: shared-checkout-commit\n      session: %s\n"
        "      reason: <why Gabriel approved this>"
        % (_safe(repo), shown, more, token, session_id or "<session>")
    )
    sys.stderr.write("BLOCKED (%s): %s\n" % (GUARD_NAME, reason))
    # MUST exit, not return: the dispatcher's in-process path discards return values.
    sys.exit(2)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        # Fail open on ANY internal error. A bug here must never block a commit.
        sys.exit(0)
