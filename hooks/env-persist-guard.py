"""Env-persist guard -- PreToolUse hook (pretooluse-dispatcher chains "bash" and "shell").

BLOCKS a command that PERSISTS a user or machine environment variable whose name a hook
reads, so that no command can change the environment of every later hook process.

WHY (security audit 2026-12-18, HIGH): hooks honour TEST-ONLY env seams. Before this guard,
`setx CONFIDENTIAL_TERMS_FILE_OVERRIDE <file with an empty roster>` made every later
session's confidentiality-guard load an empty roster and fail OPEN with no warning. The seams
themselves are now gated (hooks/lib/seam_gate.py); this guard closes the write path.

HOW IT READS A COMMAND: the line is tokenized (bash: _Bash below; PowerShell: the shared
git_commit_parse tokenizer), so only a word in COMMAND position counts. Text that merely mentions
setx -- a search pattern, a commit message, a heredoc written to a file -- is data. Nested
commands are followed: $(...), `...`, bash -c, cmd /c, powershell -Command / -EncodedCommand,
iex, eval, trap, find -exec, Start-Process, a heredoc fed to a shell or python, and wrappers (env,
time, timeout, winpty, xargs, VAR=1 ...). Run time must stay near-linear in the command length (the
tests pin it): a slow hook would itself be a bypass.

WHAT COUNTS AS A PERSISTENT WRITE:
  * setx <name>                          (flags /s /u /p take a value and are skipped)
  * reg add <...\\Environment> /v <name>; reg copy/restore/load onto an Environment key
  * reg import / regedit <file>           (file content is not readable here -> always blocked;
                                          regedit /e only exports and is allowed)
  * Set-/New-/Rename-/Copy-/Move-ItemProperty on an ...\\Environment key, or on an unreadable or
    relative path when the name is a protected literal or the command mentions Environment
  * [Environment]::SetEnvironmentVariable(name, value, User|Machine|<non-literal>)
  * [Registry]::SetValue / OpenSubKey(...).SetValue on an Environment key
  * Win32_Environment through New-/Set-CimInstance, Set-WmiInstance or wmic
  * python/node/perl/ruby -c/-e code, or python code on stdin: a string or list naming setx, reg,
    powershell or cmd in code that also launches processes, and winreg SetValueEx
"Environment key" includes HKCU\\Volatile Environment.
A PROTECTED name: ORA_*, CONFIDENTIAL_*, EOS_*, every name in seam_gate.SEAM_NAMES, TEMP/TMP/TMPDIR
(the seam gate is anchored on the temp dir), and variables hooks, git or the interpreter trust
(seam_gate.TRUSTED_OS_VARS). Matching is case-insensitive (Windows env names are). A name that is
not a plain literal (a $variable, %VAR%, a subexpression) is treated as protected.

NOT blocked: process-only writes (export, $env:X=, set, SetEnvironmentVariable without a target or
with 'Process'), reads, unrelated names.

RESIDUAL (not seen; static text ceiling, as for every shell guard here): a script FILE that is then
run (powershell -File, bash x.sh, python x.py), text piped into a shell (echo ... | bash),
a $(...) inside an unquoted heredoc body, an executable or a splatted parameter set built in
variables (a splat is blocked only when the command also mentions Environment), reflection or
[wmiclass], an interpreter or launcher not listed here (npx, uv run ...), a name=... decoy placed
ahead of a CIM write; interpreter code whose command is not at the start of its string
('echo hi && setx ...'), or in syntax not read here (node -p, backtick strings, // comments with an
apostrophe); \\n inside $'...'; trap -- ..., cmd /q/c, an unpaired apostrophe in a cmd line, a leading
redirection, cmd `for ... do @setx`; an interpreter option with a separate value that is not in
INTERPRETER_VALUE_FLAGS (perl/ruby -I lib, node --title x), and perl -C (a bare switch there);
through Start-Process: a .NET call inside cmd /c powershell, python -c code, an argument in
parentheses, and launchers not listed here (wt ...); anything past the first MAX_CALLS calls;
nesting deeper than MAX_DEPTH shells or _Bash.MAX_NEST substitutions, and a GUI edit. FALSE POSITIVE accepted: interpreter code that launches processes AND holds a string that
starts with `setx <protected name>` as mere text, or a list starting
('regedit', ...); a function NAMED setx; `setx <protected name>` after a ; or & in text quoted inside
cmd /c; a heredoc inside ((cat <<EOF ...)); Set-ItemProperty with a
variable path when the command mentions Environment.
For a SEAM name the second layer is hooks/lib/seam_gate.py: it ignores a seam that is present in the
registry Environment keys, or whose value is outside the temp dir. TEMP/TMP/TMPDIR and the
TRUSTED_OS_VARS have no second layer: this guard is the only one.

OVERRIDE: a Gabriel-approved persistent write uses the standard override token
(scope env-persist, 60 min) -- see the block message.

Fail-OPEN by construction on a malformed payload or an internal error (exit 0): this is a
defence-in-depth layer, not the confidentiality doctrine itself, and a crash here must not
brick every shell call. BLOCKING CONTRACT: main() calls sys.exit(2).
"""
import base64
import binascii
import functools
import json
import os
import re
import sys

GUARD_NAME = "env-persist-guard"
OVERRIDE_BASENAME = "env-persist-override.txt"

_LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

try:
    from tool_call_paths import is_git_shell_tool as _is_shell_tool, shell_text as _shell_text  # noqa: E402
except Exception:  # noqa: BLE001
    sys.stderr.write("WARNING (%s, DEGRADED): tool_call_paths did not load -- judging Bash, "
                     "PowerShell and Desktop Commander by name only.\n" % GUARD_NAME)

    def _is_shell_tool(tool_name):
        return isinstance(tool_name, str) and (
            tool_name in ("Bash", "Monitor", "PowerShell") or tool_name.endswith(
                ("__start_process", "__interact_with_process", "__run_in_terminal",
                 "Windows-MCP__PowerShell")))

    def _shell_text(tool_name, tool_input):
        if not isinstance(tool_input, dict):
            return None
        return tool_input.get("command") or tool_input.get("input")

try:
    import override_tokens as _override_tokens  # noqa: E402
except Exception:  # noqa: BLE001
    _override_tokens = None

try:
    import git_commit_parse as _parse_lib  # noqa: E402  (its PowerShell tokenizer)
except Exception:  # noqa: BLE001
    _parse_lib = None

# Fallback copy of the registry. A broken seam_gate import must never NARROW this guard.
_FALLBACK_PREFIXES = ("ORA_", "CONFIDENTIAL_", "EOS_")
_FALLBACK_NAMES = frozenset((
    "TEMP", "TMP", "TMPDIR", "COMPUTERNAME", "USERDNSDOMAIN", "NETLIFY_GUARD_DRY_RUN",
    "PYTHONPATH", "PYTHONHOME", "GIT_DIR", "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_HOST_SESSION_ID",
    "SHARED_CHECKOUT_REPOS", "SHARED_CHECKOUT_SESSIONS_DIR", "SHARED_CHECKOUT_RECENT_WINDOW_S",
    "WORKTREE_ISOLATION_SHARED_ROOTS", "COMMIT_PROVENANCE_SESSIONS_DIR", "COMMIT_PROVENANCE_TTL_H",
    "COMMIT_HYGIENE_SESSIONS_DIR", "NGG_TEST_PATCHER", "NGG_TEST_GUARD",
    "FAKE_CATCHUP_SLEEP", "FAKE_CATCHUP_MARKER", "CLAIM_RENEW_AFTER_MINUTES",
))
try:
    import seam_gate as _ts  # noqa: E402
    PROTECTED_PREFIXES = tuple(sorted(set(_FALLBACK_PREFIXES) | set(_ts.PROTECTED_PREFIXES)))
    PROTECTED_NAMES = _FALLBACK_NAMES | frozenset(n.upper() for n in _ts.SEAM_NAMES) \
        | frozenset(_ts.TEMP_VARS) | frozenset(_ts.TRUSTED_OS_VARS)
except Exception:  # noqa: BLE001
    PROTECTED_PREFIXES = _FALLBACK_PREFIXES
    PROTECTED_NAMES = _FALLBACK_NAMES

_LITERAL_NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")
MAX_DEPTH = 6           # nested shells examined
MAX_CALL_CHARS = 20000  # longest argument list read for one .NET / winreg call
MAX_CALLS = 200

SETX = ("setx",)
REG = ("reg",)
REGEDIT = ("regedit", "regedt32")
PS_SHELLS = ("powershell", "pwsh")
SH_SHELLS = ("bash", "sh", "dash", "zsh")
INTERPRETERS = ("python", "py", "pythonw", "node", "ruby", "perl")
EVALS = ("eval", "iex", "invoke-expression")
START = ("start-process", "saps", "start")
# Words that may stand in front of the real command. The command is the first later word that
# this guard knows; a data command (below) met first ends the search.
WRAPPERS = frozenset((
    "env", "time", "timeout", "winpty", "nohup", "nice", "sudo", "gsudo", "exec", "command",
    "builtin", "call", "xargs", "stdbuf", "setsid", "wsl", "runas", "busybox", "if", "elif",
    "while", "until", "then", "do", "else", "!", "{", "}", "&", ".", "function",
    "return")) | frozenset(START)
DATA_COMMANDS = frozenset((
    "git", "gh", "grep", "egrep", "fgrep", "rg", "ag", "findstr", "select-string", "sls", "echo",
    "printf", "write-host", "write-output", "cat", "ls", "find", "sed", "awk", "head", "tail",
    "which", "where", "man", "type", "get-command", "gcm", "get-help"))
ITEM_PROPERTY = frozenset((
    "set-itemproperty", "sp", "new-itemproperty", "rename-itemproperty", "rnp",
    "copy-itemproperty", "cpp", "move-itemproperty", "mp"))
ITEM_SWITCHES = frozenset(("force", "f", "fo", "passthru", "confirm", "whatif", "wi", "cf",
                           "verbose", "vb", "debug", "db", "usetransaction"))
SP_SWITCHES = ("wait", "nonewwindow", "nnw", "passthru", "usenewenvironment", "loaduserprofile",
               "lup", "whatif", "confirm")
# Interpreter options whose value is the next word (python -X/-W, node -r, ruby -C).
INTERPRETER_VALUE_FLAGS = frozenset(("-X", "-W", "-r", "-C", "--require", "--import",
                                     "--check-hash-based-pycs"))
CIM_WRITERS = frozenset(("new-ciminstance", "ncim", "set-ciminstance", "scim",
                         "set-wmiinstance", "swmi"))
KNOWN = frozenset(SETX + REG + REGEDIT + PS_SHELLS + SH_SHELLS + EVALS + ("cmd", "wmic")) \
    | ITEM_PROPERTY
# powershell.exe switches that take a value (so the value is not read as the command).
PS_VALUE_FLAGS = ("ex", "ep", "v", "w", "o", "in", "if", "config", "ps", "settings")

_PREFILTER = re.compile(
    r"setx|reg|environment|itemproperty|powershell|pwsh|setvalue|\b(?:sp|rnp|cpp|mp)\b", re.I)
_ASSIGN = re.compile(r"^[A-Za-z_]\w*\+?=")
_SET_ENV_VAR = re.compile(r"\bsetenvironmentvariable\s*\(", re.I)
_REG_STATIC = re.compile(r"\bregistry\s*\]\s*::\s*setvalue\s*\(", re.I)
_SET_VALUE = re.compile(r"\.\s*setvalue\s*\(", re.I)
_PY_SET_VALUE = re.compile(r"\bsetvalue(?:ex)?\s*\(", re.I)
# Code that launches processes, and a string in it that is (or starts with) a command we judge.
_CODE_EXEC = re.compile(r"\b(?:system|popen|run|call|check_call|check_output|getoutput|"
                        r"getstatusoutput|exec\w*|spawn\w*|qx)\b", re.I)
_CODE_CMD = re.compile(r"^\s*(?:[^\s'\"]*[\\/])?(?:setx|reg|regedit|cmd|powershell|pwsh|wmic)"
                       r"(?:\.exe)?(?P<args>\s+\S)?", re.I)
_STR_PREFIX = re.compile(r"^[rRbBuUfF]{1,2}(?=['\"])")
_PS_COMMAND = re.compile(r"(?:^|[\s,])-c(?:o(?:m(?:m(?:a(?:nd?)?)?)?)?)?[\s,]+", re.I)
_SP_WORD = re.compile(r"\"([^\"]*)\"|'([^']*)'|([^\s,()@\"']+)")
_NAME_EQ = re.compile(r"\bname\s*=\s*[\"']{0,2}([^\"';,}\s]{1,200})", re.I)
_REDIRECT = re.compile(r"^(?:\d*|&)(?:>>|>\||>&|>|<>|<&|<)(.*)$", re.S)
_HEREDOC = re.compile(r"(-?)[ \t]*(\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|<>()]+)")


def _protected(name):
    """True if `name` (already unquoted) is protected or cannot be judged."""
    if not name or not _LITERAL_NAME.match(name):
        return True
    up = name.upper()
    return up in PROTECTED_NAMES or up.startswith(PROTECTED_PREFIXES)


def _any_protected(names):
    """First protected name in a possibly comma-joined PowerShell value, else None."""
    for n in (names or "").split(","):
        n = n.strip().strip("\"'")
        if _protected(n):
            return n or "<no name>"
    return None


def _base(word):
    """Lower-cased program name: no directory, module prefix or .exe/.com suffix."""
    w = re.split(r"[\\/]", word.strip("\"'"))[-1].lower()
    return w[:-4] if w.endswith((".exe", ".com")) else w


def _is_interpreter(base):
    return re.sub(r"[\d.]+$", "", base) in INTERPRETERS


def _env_key(key):
    """True: the registry path's last component is Environment. None: unreadable or relative."""
    k = key.strip().strip("\"'").rstrip("\\/")
    if not k or k.startswith(".") or any(c in k for c in "$%(`@"):
        return None
    parts = [p.lower() for p in re.split(r"[\\/:]+", k)]
    return parts[-1] == "environment" or "volatile environment" in parts


@functools.lru_cache(maxsize=8)
def _mentions(whole, word):
    return word in whole


@functools.lru_cache(maxsize=8)
def _cim_name(whole):
    """The Name= value of a CIM/WMI command line ('' when there is none)."""
    m = _NAME_EQ.search(whole)
    return m.group(1) if m else ""


# --- bash reading -----------------------------------------------------------------------------
class _Bash(object):
    """One linear pass over a bash command line -> self.segs: [(words, heredoc bodies)].

    Quoted text stays inside its word (so a commit message is one argument, whatever lines it
    has); $(...), `...`, <(...) and (...) are read as commands of their own, also inside double
    quotes; comments are dropped; a heredoc body is attached to the command it feeds."""

    MAX_NEST = 40

    def __init__(self, text):
        self.t = text.replace("\r\n", "\n")
        self.n = len(self.t)
        self.segs = []
        self.pending = []
        self.arith = 0  # > 0 inside $((...)) or ((...)), where << is a shift, not a heredoc
        self._parse(0, None, 0)

    def _nested(self, i, closer, depth):
        """Read a nested command from i. Past the depth limit only the opener is skipped
        (RESIDUAL: what follows is then read as part of the current word)."""
        if depth >= self.MAX_NEST:
            return i
        arith = closer == ")" and self.t.startswith("(", i)
        self.arith += arith
        i = self._parse(i, closer, depth + 1)
        self.arith -= arith
        return i

    def _parse(self, i, closer, depth):
        t, n = self.t, self.n
        words, buf, bodies = [], [], []
        in_word = False
        while i < n:
            c = t[i]
            if c in " \t\n;&|()" or c == closer:
                if c == "&" and (t[i + 1:i + 2] == ">" or (i and t[i - 1] in "<>")):
                    buf.append(c)  # &> and 2>&1 are redirections, not separators
                    in_word = True
                    i += 1
                    continue
                if in_word:
                    words.append("".join(buf))
                    buf, in_word = [], False
                if c in " \t":
                    i += 1
                    continue
                if words:
                    self.segs.append((words, bodies))
                words, bodies = [], []
                i += 1
                if c == closer:
                    return i
                if c == "\n":
                    i = self._read_bodies(i)
                elif c == "(":
                    i = self._nested(i, ")", depth)
            elif c == "\\":
                if i + 1 < n and t[i + 1] != "\n":
                    buf.append(t[i + 1])
                    in_word = True
                i += 2
            elif c == "$" and t.startswith("'", i + 1):  # $'...': backslash escapes a quote
                j = i + 2
                while j < n and t[j] != "'":
                    if t[j] == "\\" and j + 1 < n:
                        j += 1
                    buf.append(t[j])
                    j += 1
                in_word = True
                i = j + 1
            elif c == "'":
                j = t.find("'", i + 1)
                j = n if j < 0 else j
                buf.append(t[i + 1:j])
                in_word = True
                i = j + 1
            elif c == '"':
                in_word = True
                i = self._dquote(i + 1, buf, depth)
            elif c == "`":
                buf.append("$()")
                in_word = True
                i = self._nested(i + 1, "`", depth)
            elif c in "$<>" and t[i + 1:i + 2] == "(":
                buf.append("$()")
                in_word = True
                i = self._nested(i + 2, ")", depth)
            elif c == "#" and not in_word:
                j = t.find("\n", i)
                i = n if j < 0 else j
            elif c == "<" and not self.arith and t.startswith("<<", i):
                if in_word:
                    words.append("".join(buf))
                    buf, in_word = [], False
                if t.startswith("<<<", i):
                    words.append("<<<")
                    i += 3
                else:
                    i = self._heredoc_open(i + 2, bodies)
            else:
                buf.append(c)
                in_word = True
                i += 1
        if in_word:
            words.append("".join(buf))
        if words:
            self.segs.append((words, bodies))
        return i

    def _dquote(self, i, buf, depth):
        t, n = self.t, self.n
        while i < n:
            c = t[i]
            if c == '"':
                return i + 1
            if c == "\\" and i + 1 < n and t[i + 1] in "$`\"\\\n":
                if t[i + 1] != "\n":
                    buf.append(t[i + 1])
                i += 2
            elif c == "`":
                buf.append("$()")
                i = self._nested(i + 1, "`", depth)
            elif c == "$" and t[i + 1:i + 2] == "(":
                buf.append("$()")
                i = self._nested(i + 2, ")", depth)
            else:
                buf.append(c)
                i += 1
        return i

    def _heredoc_open(self, i, bodies):
        m = _HEREDOC.match(self.t, i)
        if not m:
            return i
        delim = re.sub(r"[\"'\\]", "", m.group(2))
        self.pending.append((delim, bool(m.group(1)), bodies))
        return m.end()

    def _read_bodies(self, i):
        pending, self.pending = self.pending, []
        for delim, dash, bodies in pending:
            lines = []
            while i < self.n:
                j = self.t.find("\n", i)
                j = self.n if j < 0 else j
                line = self.t[i:j]
                i = min(j + 1, self.n)
                if (line.lstrip("\t") if dash else line) == delim:
                    break
                lines.append(line)
            bodies.append("\n".join(lines))
        return i


def _ps_segments(text):
    if _parse_lib is None:
        return _Bash(text.replace("`", "").replace("\\", "/")).segs
    return [(list(seg), []) for seg in _parse_lib.tokenize_cmd_segments(text, "powershell")]


# --- expression reading (.NET calls, python code) -----------------------------------------------
def _mask(text, ps, spans=None):
    """`text` with every comment and the CONTENT of every quoted string blanked by NULs, same
    length, so calls and commas are only matched in code. `spans` collects (start, end) of each
    string content."""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if ps and c == "@" and text[i + 1:i + 2] in ("'", '"') and text[i + 2:i + 3] in ("\r", "\n"):
            j = text.find("\n" + text[i + 1] + "@", i + 2)
            j = n if j < 0 else j + 3
            out.append("\0" * (j - i))
            i = j
        elif ps and c == "<" and text.startswith("<#", i):
            j = text.find("#>", i + 2)
            j = n if j < 0 else j + 2
            out.append("\0" * (j - i))
            i = j
        elif not ps and c in "'\"" and text.startswith(c * 3, i):
            j = text.find(c * 3, i + 3)
            j = n if j < 0 else j + 3
            if spans is not None:
                spans.append((i + 3, max(i + 3, j - 3)))
            out.append("\0" * (j - i))
            i = j
        elif c == "#" and (not ps or i == 0 or text[i - 1] in " \t\r\n;{("):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append("\0" * (j - i))
            i = j
        elif c in "'\"":
            esc = ("`" if c == '"' else None) if ps else "\\"
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == esc else 1
            j = min(j, n)
            if spans is not None:
                spans.append((i + 1, j))
            out.append(c + "\0" * (j - i - 1) + (c if j < n else ""))
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _call_args(text, mask, i):
    """Raw top-level arguments of the call whose '(' ends just before index i."""
    args, depth, start = [], 0, i
    end = min(len(mask), i + MAX_CALL_CHARS)
    while i < end:
        c = mask[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif c == "," and depth == 0:
            args.append(text[start:i].strip())
            start = i + 1
        i += 1
    args.append(text[start:i].strip())
    return args


def _literal(arg):
    """The string a quoted argument holds; anything else comes back marked as not a literal."""
    arg = _STR_PREFIX.sub("", arg)
    if len(arg) >= 2 and arg[0] == arg[-1] and arg[0] in "'\"":
        return arg[1:-1]
    return "$" + arg


def _calls(regex, text, mask):
    for k, m in enumerate(regex.finditer(mask)):
        if k >= MAX_CALLS:
            return
        yield _call_args(text, mask, m.end())


def _ps_expressions(text):
    hits = []
    low = text.lower()
    if "setenvironmentvariable" not in low and "setvalue" not in low:
        return hits
    mask = _mask(text, True)
    for args in _calls(_SET_ENV_VAR, text, mask):
        if len(args) < 3:
            continue  # the two-argument form is process-scoped
        target = args[2].strip("\"' )").lower()
        if "$" not in target and (target.endswith("process") or target == "0"):
            continue
        if _protected(_literal(args[0])):
            hits.append(("SetEnvironmentVariable", _literal(args[0])))
    if "environment" in low:
        for args in _calls(_REG_STATIC, text, mask):
            if len(args) > 1 and _env_key(_literal(args[0])) is not False \
                    and _protected(_literal(args[1])):
                hits.append(("Registry.SetValue", _literal(args[1])))
        if "subkey" in low:
            for args in _calls(_SET_VALUE, text, mask):
                if _protected(_literal(args[0])):
                    hits.append(("RegistryKey.SetValue", _literal(args[0])))
    return hits


def _code(text, depth=0):
    """Interpreter code (python -c, python on stdin ...): commands it launches, winreg writes."""
    spans = []
    mask = _mask(text, False, spans)
    if _CODE_EXEC.search(mask):
        done = 0
        for a, b in spans:
            m = _CODE_CMD.match(text[a:min(b, a + 400)])
            if not m:
                continue
            done += 1
            if done > MAX_CALLS:
                break
            if m.group("args"):  # 'setx NAME 1': a command line
                hits = findings(text[a:b], ("powershell",), depth + 1)
            elif re.match(r"\s*,", mask[b + 1:b + 20]):  # ['setx', 'NAME', '1']: an argument list
                words = [_literal(x) for x in _call_args(text, mask, a - 1)]
                hits = _judge(words, [], text.lower(), depth + 1)
            else:
                continue
            if hits:
                return hits
    if "environment" in text.lower():
        for args in _calls(_PY_SET_VALUE, text, mask):
            if len(args) > 1 and _protected(_literal(args[1])):
                return [("winreg.SetValueEx", _literal(args[1]))]
    return []


def _without_redirections(args):
    out, i = [], 0
    while i < len(args):
        m = _REDIRECT.match(args[i])
        if m is None:
            out.append(args[i])
        elif not m.group(1):
            i += 1  # the target is the next word
        i += 1
    return out


def _interpreter(args, bodies, depth):
    """Only code is read: the -c / -e argument, or stdin when no script is named. A script's own
    arguments, and a heredoc that is a script's input, are data."""
    args = _without_redirections(args)
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if re.match(r"^-[A-Za-z]*[ce]$|^--eval$", a):
            return _code(" ".join(args[i:i + 1]), depth)
        if a in INTERPRETER_VALUE_FLAGS:
            i += 1  # -X utf8, -W ignore: the next word is a value, not a script
        elif a == "-" or a[:1] != "-":
            if a != "-":
                return []
            break
    for b in bodies:
        hits = _code(b, depth)
        if hits:
            return hits
    return []


def _start_process(args, bodies, whole, depth):
    """Start-Process <exe> [-ArgumentList] <args>, with its other parameters in any order."""
    exe, positional, given = None, [], []
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if not re.match(r"^-[A-Za-z]\w*(?::.*)?$", a, re.S):
            positional.append(a)
            continue
        flag, colon, val = a[1:].partition(":")
        flag = flag.lower()
        if not colon and any(s.startswith(flag) for s in SP_SWITCHES):
            continue
        if not colon:
            val = args[i] if i < len(args) else ""
            i += 1
        is_args = "argumentlist".startswith(flag) or flag == "args"
        while i < len(args) and (val.rstrip().endswith(",") or args[i].startswith(",")):
            val += " " + args[i]  # 'A', 'B' written with spaces
            i += 1
        if is_args:
            given.append(val)
        elif "filepath".startswith(flag):
            exe = val
    if exe is None and positional:
        exe, positional = positional[0], positional[1:]
    if not exe:
        return []
    text = " ".join(given + positional)
    words = ["".join(m.groups("")) for m in _SP_WORD.finditer(text)]
    hits = _judge([exe] + words, bodies, whole, depth + 1)
    if not hits and _base(exe) in PS_SHELLS:
        # the split above loses the quotes and parentheses the inner command needs: read it raw too
        m = _PS_COMMAND.search(text)
        hits = findings(text[m.end():] if m else text, ("powershell",), depth + 1)
    return hits


def _nested_words(args, depth):
    """A nested command line handed over as separate words. It is read joined as written and, when
    a word holds a space (a quoted key such as ...\\Session Manager\\Environment), re-quoted too."""
    plain = " ".join(args)
    hits = findings(plain, ("powershell",), depth + 1)
    if not hits and len(args) > 1:
        quoted = " ".join("'%s'" % a.replace("'", "''") if re.search(r"\s", a) else a for a in args)
        if quoted != plain:
            hits = findings(quoted, ("powershell",), depth + 1)
    return hits


# --- one command --------------------------------------------------------------------------------
def _setx(args, piped):
    i = 0
    while i < len(args):
        a = args[i]
        flag = a.lstrip("/-").lower()
        if a[:1] in ("/", "-") and flag in ("s", "u", "p"):
            i += 2
        elif a[:1] in ("/", "-") and len(flag) <= 2:
            i += 1
        else:
            return [("setx", a)] if _protected(a) else []
    return [("setx", "<name from stdin>")] if piped else []  # bare `setx` / `setx /?`: help


def _reg(args):
    if not args:
        return []
    verb, rest = args[0].lower(), args[1:]
    if verb == "import":
        return [("reg import", "<registry file: not inspectable>")]
    if verb in ("copy", "restore", "load"):
        keys = [a for a in rest if a[:1] not in ("/", "-")]
        key = keys[1] if verb == "copy" and len(keys) > 1 else (keys[0] if keys else "")
        return [("reg " + verb, "<whole key>")] if _env_key(key) else []
    if verb != "add" or not rest:
        return []
    name = None
    for i, a in enumerate(rest[:-1]):
        if a.lower() in ("/v", "//v", "-v"):
            name = rest[i + 1]
    if name is None or _env_key(rest[0]) is False or not _protected(name):
        return []
    return [("reg add", name)]


def _item_property(cmd, args, whole):
    named, positional = {}, []
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("-") and len(a) > 1 and not a[1].isdigit():
            flag, colon, val = a[1:].partition(":")
            flag = flag.lower()
            if not colon and flag not in ITEM_SWITCHES:
                i += 1
                val = args[i] if i < len(args) else ""
            named[flag] = val
        else:
            positional.append(a)
        i += 1

    def pick(full, short):
        for k, v in named.items():
            if len(k) >= short and full.startswith(k):
                return v
        return None

    path = pick("path", 2) or pick("literalpath", 1) or named.get("pspath") or named.get("lp")
    if path is None and positional:
        path = positional.pop(0)
    name = pick("name", 1)
    if name is None and positional:
        name = positional.pop(0)
    new_name, dest = pick("newname", 3), pick("destination", 1)
    verdicts = [_env_key(p) for p in (path or "", dest) if p is not None]
    if all(v is False for v in verdicts):
        return []  # a readable path that is not an Environment key
    if not any(verdicts) and not _mentions(whole, "environment"):
        # unreadable path, nothing says it is the registry: only a literal protected name counts
        lits = [n for n in (name, new_name) if n and _LITERAL_NAME.match(n) and _protected(n)]
        return [(cmd, lits[0])] if lits else []
    bad = _any_protected(name) or (_any_protected(new_name) if new_name else None)
    return [(cmd, bad)] if bad else []


def _powershell(args, bodies, depth):
    i = 0
    while i < len(args):
        a = args[i]
        if a[:1] not in ("-", "/") or a == "-":
            break
        flag = a.lstrip("-/").lower()
        nxt = args[i + 1] if i + 1 < len(args) else ""
        if flag and "file".startswith(flag):
            return []  # a script file: not inspectable (RESIDUAL)
        if flag and "command".startswith(flag):
            i += 1
            break
        if flag == "ec" or (flag and "encodedcommand".startswith(flag)):
            try:
                text = base64.b64decode(nxt + "=" * (-len(nxt) % 4)).decode("utf-16-le")
            except (binascii.Error, ValueError):
                text = ""
            return findings(text, ("powershell",), depth + 1)
        i += 2 if flag.startswith(PS_VALUE_FLAGS) else 1
    hits = _nested_words(args[i:], depth) if args[i:] != ["-"] else []
    for text in bodies:
        hits += findings(text, ("powershell",), depth + 1)
    return hits


def _judge(words, bodies, whole, depth, piped=False):
    """Findings for one simple command."""
    while words and _ASSIGN.match(words[0]):
        words = words[1:]
    if not words:
        return []
    cmd, args = _base(words[0]), words[1:]
    if "<<<" in args:
        k = args.index("<<<")
        bodies = bodies + args[k + 1:k + 2]
        args = args[:k]
    if cmd in SETX:
        return _setx(args, piped)
    if cmd in REG:
        return _reg(args)
    if cmd in REGEDIT:
        if not args or re.match(r"^[-/]+e", args[0], re.I):
            return []  # the editor itself, or an export
        return [("regedit", "<registry file: not inspectable>")]
    if cmd in ITEM_PROPERTY:
        return _item_property(cmd, args, whole)
    if cmd in CIM_WRITERS and _mentions(whole, "win32_environment"):
        name = _cim_name(whole)
        return [("Win32_Environment", name or "<no name>")] if _protected(name) else []
    if cmd == "wmic":
        low = " ".join(args).lower()
        if "environment" in low and re.search(r"\b(?:create|set|call)\b", low):
            m = _NAME_EQ.search(low)
            if m is None or _protected(m.group(1)):
                return [("wmic environment", m.group(1) if m else "<no name>")]
        return []
    if depth >= MAX_DEPTH:
        return []
    if cmd in PS_SHELLS:
        return _powershell(args, bodies, depth)
    if cmd == "cmd":
        for i, a in enumerate(args):
            if a.startswith("/") and a.lstrip("/")[:1].lower() in ("c", "k"):
                rest = [w.replace("^", "") for w in [a.lstrip("/")[1:]] + args[i + 1:]]
                rest = [w for w in rest if w]
                return _nested_words([w.lstrip("@") for w in rest[:1]] + rest[1:], depth)
        return []
    if cmd in SH_SHELLS:
        for i, a in enumerate(args):
            if re.match(r"^-[a-z]*c$", a):
                return findings(" ".join(args[i + 1:i + 2]), ("bash",), depth + 1)
        hits = []
        for b in bodies:
            hits += findings(b, ("bash",), depth + 1)
        return hits
    if cmd in EVALS:
        text = " ".join(a for a in args if a.lower() not in ("-command", "-c"))
        return findings(text, ("bash",) if cmd == "eval" else ("powershell",), depth + 1)
    if cmd == "trap":
        return findings(" ".join(args[:1]), ("bash",), depth + 1)
    if cmd == "find":
        i = 0
        while i < len(args):  # each -exec command ends at ';' or '+'; no word is judged twice
            i += 1
            if args[i - 1] in ("-exec", "-execdir", "-ok", "-okdir"):
                start = i
                while i < len(args) and args[i] not in (";", "+"):
                    i += 1
                hits = _judge(args[start:i], [], whole, depth + 1)
                if hits:
                    return hits
        return []
    if _is_interpreter(cmd):
        return _interpreter(args, bodies, depth)
    if cmd in START:
        hits = _start_process(args, bodies, whole, depth)
        if hits or cmd != "start":
            return hits  # cmd's own `start "title" /wait prog args` is read as a wrapper below
    if cmd in WRAPPERS:
        for i, a in enumerate(args):
            b = _base(a)
            if b in DATA_COMMANDS:
                return []
            if b in KNOWN or _is_interpreter(b):
                return _judge(args[i:], bodies, whole, depth + 1, piped or cmd == "xargs")
    return []


def findings(text, dialects, depth=0):
    """List of (what, name) for every persistent env write in `text`, read in each dialect."""
    if depth > MAX_DEPTH or not text:
        return []
    whole = text.lower()
    for d in dialects:
        if d == "powershell":
            hits = _ps_expressions(text)
            if hits:
                return hits
            segs = _ps_segments(text)
        else:
            segs = _Bash(text).segs
        for words, bodies in segs:
            hits = _judge(words, bodies, whole, depth)
            if hits:
                return hits
    return []


def _dialects(tool):
    """Bash and Monitor -> bash. The Desktop Commander process tools can start any shell -> both. The other
    tools always run PowerShell."""
    if tool in ("Bash", "Monitor"):
        return ("bash",)
    if tool.endswith(("__start_process", "__interact_with_process")):
        return ("powershell", "bash")
    return ("powershell",)


def _safe(s):
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in str(s))[:200]


def main():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return 0
    if not isinstance(payload, dict):
        return 0
    tool = payload.get("tool_name")
    if not _is_shell_tool(tool):
        return 0
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0
    cmd = _shell_text(tool, tool_input)
    if not isinstance(cmd, str) or not cmd:
        return 0
    # escapes and quotes can split a word (s^etx, se`tx, s"e"tx): drop them for the prefilter only
    if not _PREFILTER.search(cmd) and not _PREFILTER.search(re.sub(r"[\^`\"'\\]", "", cmd)):
        return 0
    hits = findings(cmd, _dialects(tool))
    if not hits and tool.endswith("__interact_with_process"):
        hits = _code(cmd)  # the process may be a python REPL
    if not hits:
        return 0

    session_id = payload.get("session_id") or ""
    if _override_tokens is not None:
        try:
            tier = _override_tokens.Tier(OVERRIDE_BASENAME, "env-persist", 3600)
            if _override_tokens.token_grants(session_id, tier) is not None:
                return 0
        except Exception:  # noqa: BLE001
            pass
    token = os.path.join(
        _override_tokens.sessions_root() if _override_tokens else "<sessions>",
        session_id or "<session>", "overrides", OVERRIDE_BASENAME).replace("\\", "/")
    shown = "; ".join("%s %s" % (_safe(w), _safe(n)) for w, n in hits[:6])
    sys.stderr.write(
        "BLOCKED (%s): this command would PERSIST an environment variable that hooks read:\n"
        "  %s\n"
        "  A persisted ORA_* / CONFIDENTIAL_* / EOS_* / test-seam / TEMP name changes the\n"
        "  environment of EVERY later hook process -- a test seam set this way can silently\n"
        "  disable a guard (security audit 2026-12-18). A name the guard cannot read\n"
        "  literally (a variable) is treated the same way.\n"
        "  Do this instead: set it for this process only (export X=..., $env:X = ...).\n"
        "  If Gabriel has approved a persistent write, write this override and retry:\n"
        "    path: %s\n    valid: 60 min, multi-use\n"
        "    content:\n      scope: env-persist\n      session: %s\n"
        "      reason: <why Gabriel approved this>\n"
        % (GUARD_NAME, shown, token, session_id or "<session>"))
    sys.exit(2)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        sys.exit(0)
