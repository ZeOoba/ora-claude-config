"""Which local files does a shell command upload? Used by confidentiality-guard (2026-12-22).

`curl -d @notes.txt` sends the CONTENT of notes.txt, which is not in the command text the guard
scans. upload_file_refs() lists the files a curl / wget / PowerShell web-cmdlet command sends, so
the guard can read and scan them:

  curl        -d/--data[-ascii|-binary] @f, --data-urlencode [name]@f, --json @f, --url-query @f,
              -F/--form x=@f | x=<f (lists, headers=@f), -T/--upload-file f, -H/--proxy-header @f,
              --variable n@f, -b f, -K/--config f (its text, and the files it names)
  wget        --post-file f, --body-file f
  PowerShell  -InFile f (also splatted)
  either      files that reach the upload through stdin, `$(...)`, a variable or an expanding
              heredoc: `< f`, and what cat, Get-Content, ReadAllText, jq, tar ... read

It RAISES ValueError when the command cannot be parsed, a reference cannot be pinned to a file (an
unresolved $VARIABLE), or the uploaded content comes from a program whose output is not in the
command (`python gen.py | curl -d @-`). The caller fails closed. File contents are never read here.

Linear-time single-pass lexer rather than shlex: PowerShell quoting, `$(...)` nesting, and quoted
operators (`-d ';' -T f` is one command) all need more than shlex gives. `tick` is called from
every loop so the caller's deadline also covers parsing. Stdlib only. ASCII-only.
"""
import bisect
import os
import re
from collections import Counter, namedtuple

# path: as written, variables expanded. required: False = scan it if it exists (an argument of a
# reader that may or may not be a file). config: a curl config file. bases: directories a relative
# path may be relative to (None = one the parser could not follow). written: this command writes it
# first, from text or files that are scanned. required may also be "tree": it must exist, and a
# directory is read as a tree (what an archive is made from), or "part": the same, less some files.
Ref = namedtuple("Ref", "path required config bases written")


class LexError(ValueError):
    """The text cannot be split into words in this dialect."""


def _names(text):
    return frozenset(text.split())


MENTION = re.compile(r"(?<![\w-])(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)(?![\w-])", re.I)
_WEB_CMDLETS = _names("iwr irm invoke-webrequest invoke-restmethod")
_TOOLS = _WEB_CMDLETS | {"curl", "wget"}
_POSIX_RUNNERS = _names("bash sh zsh dash ksh eval trap watch")
_SHELLS = _names("bash sh zsh dash ksh")
_PS_RUNNERS = _names("pwsh powershell cmd invoke-expression iex")
_RUNNERS = _POSIX_RUNNERS | _PS_RUNNERS
_RUNNER = re.compile(r"\b(?:%s)\b" % "|".join(sorted(_RUNNERS)), re.I)
# Commands whose arguments only NAME an upload tool, or run it on another machine / in a container.
_NOT_RUN = _names("echo printf write-host write-output ssh man which grep rg docker podman kubectl git gh")
_PREFIXES = _names("sudo env command nohup time exec { } ! then do else elif if while until & [ [[ nice stdbuf")
_OPENERS = _names("{ while until for if case")
_CLOSERS = _names("} done fi esac")
_CAT = {"posix": _names("cat"), "ps": _names("cat type gc get-content gi get-item")}
_READERS = _names("head tail base64 jq sed awk grep rg tr sort uniq cut xxd od gzip zip tar tee openssl "
                  "iconv paste tac nl wc fold strings import-csv select-string")
# Output that is not a local file's content (or is in the command text already).
_SAFE_OUTPUT = _names(
    "echo printf write-output true [ [[ : test date uname hostname whoami id uuidgen new-guid get-date "
    "sleep cd pushd popd pwd get-location basename dirname realpath cygpath mktemp seq export set "
    "local declare read for in case gh join-path split-path resolve-path test-path out-string "
    "out-null select-object select where-object where foreach-object foreach sort-object "
    "measure-object convertto-csv convertto-json convertfrom-json join-string new-object convert-path ? % "
    "tee out-file set-content add-content tee-object get-random get-filehash group-object")
_SAFE_GIT = _names("rev-parse config describe branch remote symbolic-ref")
_PS_VALUE_FLAGS = _names("-encoding -totalcount -tail -readcount -head -first -last -delimiter -stream "
                         "-filter -include -exclude -credential")
_CONTENT_WRITERS = _names("tee out-file set-content add-content tee-object")
_READ_CALL = re.compile(r"(?:ReadAll(?:Text|Bytes|Lines)(?:Async)?|ReadLines|OpenRead|OpenText|\bFile\]?::Open|"
                        r"(?:StreamReader|FileStream|FileInfo)\]?(?:::new)?)$", re.I)
_WRITE_CALL = re.compile(r"(?:Write|Append)All(?:Text|Bytes|Lines)(?:Async)?$", re.I)
_FILE_TYPE = re.compile(r"(?:StreamReader|FileStream|FileInfo)$", re.I)
_FILE_CAST = re.compile(r"(?:^|(?<==))\[(?:System\.)?IO\.FileInfo\](?=.)(?!::)", re.I)
_OPEN_CALL = re.compile(r"::Open$", re.I)
_CREATES_FILE = re.compile(r"\b(?:Create|CreateNew|OpenOrCreate|Append|Truncate)\b", re.I)
# Commands whose whole effect on a directory the walk records: see _Walk.note_run.
_PLAIN_RUNS = _names("echo printf write-host write-output cd pwd set export true out-null test [ [[ touch rm rmdir "
                     "remove-item mktemp date } done fi esac")
_PLAIN_COPIES = _names("cp copy mv move copy-item move-item cat")
_PLAIN_PATH = re.compile(r"(?:[A-Za-z]:)?[\w ./\\@+=*?-]*$")
_PLAIN_PACK = {"tar": re.compile(r"-?[cvzjJf]+$|-C$"), "zip": re.compile(r"-[rqj0-9]+$"),
               "compress-archive": re.compile(r"-(?:path|destinationpath|force)$", re.I)}
_PLAIN_FLAG = re.compile(r"-(?:[raRpfv]+|recurse|force|literalpath|path)$", re.I)
_REMOTE_STDIN = re.compile(r"@-(?![\w.-])|(?:-T|--upload-file)[ =]*[-.](?=[\s'\"]|$)")   # curl on an ssh host
_COPIERS = _names("cp copy mv move install copy-item move-item")
# Options of a reader whose value is not an input file.
_VALUE_FLAGS = {"head": "-n -c", "tail": "-n -c", "sort": "-k -t", "base64": "-w", "xxd": "-l -s -c",
                "fold": "-w", "tar": "--exclude -X -T", "cut": "-d -f -c -b", "grep": "-e -m -A -B -C", "rg": "-e -m -A -B -C",
                "sed": "-e", "awk": "-F -v", "jq": "--indent -L", "tr": "", "iconv": "-f -t", "nl": "-w -s",
                "select-string": "-pattern", "zip": "-b", "compress-archive": "-compressionlevel"}
_ARCHIVERS = _names("tar zip compress-archive")
_PS_KEYWORDS = _names("if elseif else try catch finally foreach for while do switch function filter")
_PROGRAM_FIRST = _names("jq awk sed grep rg select-string")   # first operand is program text
_OUTPUT_FLAGS = _names("-o --output --out --outfile --output-file -outfile -outputpath")

_MAX_DEPTH = 30
_MAX_BASES = 64
_MAX_GROWTH = 1 << 20     # characters variable expansion may add: `A=$A$A` doubles each time

# Markers the lexer leaves in a word. NUL cannot occur in a real path, so none ever resolves.
_UNKNOWN = "$\x00?\x00"   # output of a program the guard cannot see into
_OPAQUE = "$\x00-\x00"    # other substitution output: what it read is scanned separately
_PIPE = "$\x00<\x00"     # `<(...)`: a file whose content is scanned separately
_LIST = "$\x00@\x00"      # an argument list that could not be resolved
_ITEM = re.compile(r"\$\x00-([^\x00]+)\x00(?:\.(?:FullName|Path))?$", re.I)   # (Get-Item f): opaque, path known
_EACH = re.compile(r"\$\x00\*(\d+)\x00")   # a loop variable over a literal list
_HERE = re.compile(r"\$\x00h(\d+)\x00")   # an expanding here-string
_SUBST = re.compile(r"\$\x00(\d+)\x00")
_SPLIT = "\x01"           # an unquoted POSIX $VAR follows: the shell splits its value into words
_DOC = re.compile(r"\x03(\d+)\x03")

# curl short options that take a value; every other short option is a boolean and can be bundled.
_SHORT_ARGS = set("AbcCdDeEFHKmoPQrtTuUwxXyYz")
_SHORT_KINDS = {"d": "data", "F": "form", "T": "upload", "H": "header", "K": "config", "b": "cookie",
                "o": "output"}
_LONG_KINDS = {"--data": "data", "--data-ascii": "data", "--data-binary": "data", "--json": "data",
               "--data-urlencode": "named", "--url-query": "query", "--form": "form",
               "--upload-file": "upload", "--header": "header", "--proxy-header": "header",
               "--variable": "variable", "--config": "config", "--cookie": "cookie",
               "--output": "output", "--data-raw": "literal", "--form-string": "literal"}
_LONG_KINDS.update({k.replace("--", "--expand-", 1): v for k, v in list(_LONG_KINDS.items())
                    if v in ("data", "named", "query", "form", "upload", "header")})
# Real curl options that are also a prefix of one above: exact names, never abbreviations.
_LONG_OTHER = ("--url", "--head", "--form-escape", "--proxy", "--cookie-jar", "--output-dir")
_BODY_KINDS = ("data", "named", "query", "form", "literal")
_PS_T_PARAMS = ("-timeoutsec", "-token", "-transferencoding")
_STDIN = ("-", ".", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0")
_NO_CONTENT = ("/dev/null", "nul", "$null")


# --- lexer ---------------------------------------------------------------------------------------
class _Seg:
    """One simple command: words, redirections, substitutions, and the operator that ends it."""

    def __init__(self):
        self.words, self.ins, self.outs, self.docs, self.strings = [], [], [], [], []
        self.quoted = []        # per word: does it hold a quote or a bracket (so it is a value)?
        self.bodies, self.calls, self.arrays, self.funcs = [], {}, [], []
        self.openers = []       # per body: the bracket that opened it
        self.parts = {}         # PowerShell: word number -> the word split at its unquoted commas
        self.op = self.head = ""
        self.target = None      # what a PowerShell assignment sets
        self.also = []          # the other targets of `$a = $b = value`
        self.several = []       # the targets of `$a, $b = value`
        self.equals = []        # the words that hold a PowerShell `=` outside quotes
        self.raw = []           # the words before their substitutions were filled in
        self.inner = []         # the segments of each substitution
        self.called = False     # run with `&`, so a leading string or variable is a program
        self.seen = True        # is all of its output visible to the guard?
        self.literal = False    # the first word is quoted, a variable or an expression: a value

    def subst(self, body, opener="$("):
        """Keep a substitution's body; returns the marker that stands for its output."""
        self.bodies.append(body)
        self.openers.append(opener)
        return "$\x00%d\x00" % (len(self.bodies) - 1)


def _comment_end(text, i, ps):
    """Index past the comment that starts at i, else i."""
    if text[i] == "#":
        j = text.find("\n", i)
        return len(text) if j < 0 else j
    if ps and text.startswith("<#", i):
        j = text.find("#>", i)
        return len(text) if j < 0 else j + 2
    return i


def _close(text, i, ps):
    """Index just past the bracket that closes the one opened before `i`. RAISES if none does."""
    depth, quote, esc = 1, None, "`" if ps else "\\"
    opened = text[i - 1]
    shut = {"(": ")", "{": "}"}[opened]
    n = len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = None
        elif c == esc:
            i += 1
        elif c == '"':
            quote = None if quote else '"'
        elif not quote:
            if c == "'":
                quote = "'"
            elif c == opened:
                depth += 1
            elif c == shut:
                depth -= 1
                if not depth:
                    return i + 1
            elif c in "#<" and text[i - 1] in " \t\r\n;()}|&":
                j = _comment_end(text, i, ps)
                if j > i:
                    i = j
                    continue
        i += 1
    raise LexError("unbalanced %s" % opened)


def _dollar_paren(seg, body, ps):
    """The word text for `$(body)`: a substitution, or a number for POSIX `$((...))`."""
    if not ps and body.startswith("(") and body.endswith(")"):
        for sub in _embedded(body, ps):
            seg.subst(sub)
        return "0"
    return seg.subst(body)


def _backtick(text, i):
    """(body, index past the closing backtick) for a POSIX backtick substitution opened before i."""
    j = i
    while j < len(text) and text[j] != "`":
        j += 2 if text[j] == "\\" else 1
    if j >= len(text):
        raise LexError("unbalanced backtick")
    return text[i:j].replace("\\`", "`"), j + 1


_REDIR = re.compile(r"\d*(<<<|<<-?|<>|>>|>\||[<>]&|<|>)|(&>>?)")
_CTRL = re.compile(r";;|\|\||&&|\|&|[;|&()\n]")
_FUNC_OPEN = re.compile(r"\(\s*\)\s*\{")
_PS_GLUED = re.compile(r"^(?:(?:\[[\w.\[\]]+\])?\$[\w:.\[\]{}]+|\w[\w-]*)\+?=(.)", re.S)
_PS_CHAINED = re.compile(r"^((?:\[[\w.\[\]]+\])?\$[\w:.\[\]{}]+)=(?=((?:\[[\w.\[\]]+\])?\$[\w:.\[\]{}]+\+?=))")
_PS_TARGET = re.compile(r"^(?:\[[\w.\[\]]+\])?\$[\w:.\[\]{}]+(=)?")
_PS_BEFORE_VALUE = re.compile(r"(?:.*=|return|in)$", re.I | re.S)
# A number, and not a command whose name starts with a digit (7z).
_NUMBER = re.compile(r"(?:0x[0-9a-f]+|\d[\d.]*(?:e[+-]?\d+)?)[ldu]{0,2}(?:[kmgtp]b)?(?![\w\\]|-[a-z]|\.\w)", re.I)
_CAST = re.compile(r"(?:^|=)\[[\w.\[\]]+\]$")
_ARRAY_HEAD = re.compile(r"^\w+\+?=$")


def _lex(text, dialect, tick):
    """[_Seg] in order. RAISES LexError on an unterminated quote or bracket."""
    ps = dialect == "ps"
    esc = "`" if ps else "\\"
    segs, seg, word, pending, quoted, commas = [], _Seg(), None, None, False, []
    i, n, begun = 0, len(text), 0

    def unchain(w):
        """`$a = $b = value` is `$b = value`, with $a noted in seg.also. Returns the word to add. The
        text itself must show the `=`: in `$a = "$b=5"` it is part of a string."""
        at = begun
        if seg.words[1:2] == ["="]:
            m = _PS_TARGET.match(w if len(seg.words) == 2 else seg.words[2])
            if m and (m.group(1) and text.startswith(m.group(0), at) if len(seg.words) == 2 else
                      w == "=" and text[at] == "=" and m.end() == len(seg.words[2])):
                seg.also.append(seg.words[0])
                del seg.words[:2], seg.quoted[:2]
                seg.equals = [k - 2 for k in seg.equals if k >= 2]
        while not seg.words:
            m = _PS_CHAINED.match(w)
            if not m or not text.startswith(m.group(0) + m.group(2), at):
                break
            seg.also.append(m.group(1))
            if len(seg.also) > _MAX_BASES:
                raise ValueError("too many chained assignments")
            at += m.end()
            w = w[m.end():]
            if 0 in seg.parts:
                seg.parts[0][0] = seg.parts[0][0][m.end():]
        return w

    def end_word():
        nonlocal word, pending, quoted, commas
        if word is None:
            return
        if pending is None:
            seg.quoted.append(quoted)
            if commas:
                edges = [-1] + commas + [len(word)]
                seg.parts[len(seg.words)] = ["".join(word[a + 1:b]) for a, b in zip(edges, edges[1:])]
        w, word = "".join(word), None
        if ps and pending is None and len(seg.words) < 4 and text[begun] in "$[=":
            w = unchain(w)
        glued = ps and pending is None and not seg.words and _PS_GLUED.match(w)
        if glued:   # `$b=value`: what matters is whether the value is a literal
            seg.literal = quoted or glued.group(1) in "$[+-!" or _NUMBER.match(w, glued.start(1)) is not None
        quoted, commas = False, []
        tick()
        if pending == "doc":
            m = _DOC.search(w)
            if m:
                seg.docs.append(int(m.group(1)))
        else:
            {"in": seg.ins, "out": seg.outs, "string": seg.strings, None: seg.words}.get(pending, []).append(w)
        pending = None

    while i < n:
        c = text[i]
        if ps and c in "\\^" and word is None and re.match(r"[ \t]*\r?\n", text[i + 1:i + 80]):
            if c == "\\":
                raise LexError("a POSIX line continuation")
            i = text.index("\n", i) + 1  # cmd.exe line continuation
            continue
        if ps and c in " \t" and word and text[i - 1] == "]" and (not seg.words or seg.words[-1] in ("=", "+=")):
            gap = re.compile(r"[ \t]+(?=\$)").match(text, i)
            if gap and _CAST.search("".join(word)):     # `[string] $b` is `[string]$b`
                text = text[:i] + text[gap.end():]
                n = len(text)
                continue
        if c == esc and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "\n" or text.startswith("\r\n", i + 1):
                if ps:
                    end_word()
                i += 2 if nxt == "\n" else 3
                continue
            word = [] if word is None else word
            word.append(nxt)
            i += 2
            continue
        if c in " \t\r":
            end_word()
            i += 1
            continue
        if word is None and c in "#<":
            j = _comment_end(text, i, ps)
            if j > i:
                i = j
                continue
        m = _REDIR.match(text, i) if word is None or c in "<>&" else None
        if m and (ps or not text.startswith(("<(", ">("), i)):
            end_word()
            op = m.group(1) or m.group(2)
            if op == "<<<":
                pending = "string"
            elif op.startswith("<<"):
                pending = "doc"
            elif op in ("<&", ">&"):
                pending = "skip"  # a file descriptor
            else:
                pending = "in" if op == "<" else "out"
            i = m.end()
            continue
        if word is None:
            word, begun = [], i
            if ps and c in "=+" and len(seg.words) == 1 and re.match(r"\+?=\S", text[i:i + 3]) and seg.words[0][0] in "$[":
                word = ["=" if c == "=" else "+="]      # `$b =value`
                i += len(word[0])
                seg.equals.append(1)
                end_word()
                continue
            if not seg.words or ps and len(seg.words) < 3 and _PS_BEFORE_VALUE.match(seg.words[-1]):
                seg.literal = c in "'\"$([{+-!" or text.startswith(("@(", "@{"), i) or (
                    _NUMBER.match(text, i) is not None)
        quoted = quoted or c in "'\"({"
        if c == "'":
            j = text.find("'", i + 1)
            while ps and j >= 0 and text.startswith("''", j):
                j = text.find("'", j + 2)
            if j < 0:
                raise LexError("unterminated quote")
            body = text[i + 1:j]
            word.append(body.replace("''", "'") if ps else body)
            i = j + 1
        elif c == '"':
            i += 1
            while True:
                if i >= n:
                    raise LexError("unterminated quote")
                c = text[i]
                if c == '"':
                    if ps and text.startswith('""', i):
                        word.append('"')
                        i += 2
                        continue
                    i += 1
                    break
                if c == esc and i + 1 < n:
                    if ps or text[i + 1] in '"\\$`\n':
                        word.append("" if text[i + 1] == "\n" else text[i + 1])
                    else:
                        word.append(text[i:i + 2])
                    i += 2
                elif text.startswith("$(", i):
                    j = _close(text, i + 2, ps)
                    word.append(_dollar_paren(seg, text[i + 2:j - 1], ps))
                    i = j
                elif c == "`" and not ps:
                    body, i = _backtick(text, i + 1)
                    word.append(seg.subst(body))
                else:
                    word.append(c)
                    i += 1
        elif not ps and text.startswith("$'", i):
            j = i + 2
            while j < n and text[j] != "'":
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                raise LexError("unterminated quote")
            body = text[i + 2:j]
            if "\\" in body:
                body = body.encode("latin-1", "backslashreplace").decode("unicode_escape", "replace")
            word.append(body)
            i = j + 1
        elif text.startswith("${", i):
            j = text.find("}", i)
            if j < 0:
                raise LexError("unbalanced ${")
            if not ps and "$(" in text[i:j]:    # ${DIR:-$(pwd)}: what the substitutions print
                j = _close(text, i + 2, ps)
                word.extend(seg.subst(sub) for sub in _embedded(text[i + 2:j - 1], ps))
                i = j
                continue
            word.append(("" if ps else _SPLIT) + text[i:j + 1])
            i = j + 1
        elif not ps and c == "(" and (word or seg.words[:1] == ["function"]) and _FUNC_OPEN.match(text, i):
            i = _FUNC_OPEN.match(text, i).end()
            j = _close(text, i, ps)
            seg.funcs.append(("".join(word) or seg.words[-1], text[i:j - 1]))
            seg.words, word, i = [], None, j
        elif not ps and c == "{" and not word and len(seg.words) == 2 and seg.words[0] == "function":
            j = _close(text, i + 1, ps)
            seg.funcs.append((seg.words[1], text[i + 1:j - 1]))
            seg.words, word, i = [], None, j
        elif not ps and c == "(" and word and _ARRAY_HEAD.match("".join(word)):
            j = _close(text, i + 1, ps)
            seg.arrays.append(("".join(word), text[i + 1:j - 1]))
            word, i = None, j
        elif text.startswith(("$(", "@(", "@{") if ps else ("$(", "<(", ">("), i) or (ps and c in "({"):
            start = i + (1 if c in "({" else 2)
            j = _close(text, start, ps)
            body = text[start:j - 1]
            if c == "$":
                word.append(_dollar_paren(seg, body, ps))
            else:
                called = "".join(word[-200:]) if c == "(" else ""
                if not called and c == "(" and seg.words[:1] and seg.words[0].lower() == "new-object":
                    called = seg.words[-1]
                mark = seg.subst(body, text[i:start])
                if _READ_CALL.search(called) or _WRITE_CALL.search(called):
                    seg.calls[len(seg.bodies) - 1] = (
                        "open" if _OPEN_CALL.search(called) else "read" if _READ_CALL.search(called) else "")
                word.append(mark)
            i = j
        elif c == "`" and not ps:
            body, i = _backtick(text, i + 1)
            word.append(seg.subst(body))
        elif c == "$" and not ps:
            word.append(_SPLIT + "$")
            i += 1
        else:
            m = _CTRL.match(text, i)
            if m:
                word = word or None
                end_word()
                seg.op = m.group(0)
                segs.append(seg)
                seg, pending = _Seg(), None
                i = m.end()
                tick()
            else:
                if ps and c == ",":
                    commas.append(len(word))
                if ps and c == "=" and not quoted:
                    seg.equals.append(len(seg.words))
                word.append(c)
                i += 1
    end_word()
    segs.append(seg)
    return segs


# --- heredocs ------------------------------------------------------------------------------------
_HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(?:'([^'\n]{1,200})'|\"([^\"\n]{1,200})\"|(\\?)([A-Za-z_][\w.-]*))")
_HERESTR = re.compile(r"@(['\"])[ \t]*\r?\n")


def _split_heredocs(text, dialect, docs):
    """`text` with every heredoc / here-string body moved to `docs` as (body, expands). Bodies are
    free text that would break the lexer, and the caller already scans them as command text. A
    POSIX delimiter becomes a marker, so the command that receives the body is known."""
    out, i = [], 0
    if dialect == "ps":
        closers = {"'": 0, '"': 0}
        while True:
            m = _HERESTR.search(text, i)
            if not m:
                return "".join(out) + text[i:]
            q = m.group(1)
            if closers[q] >= 0:  # -1: no closer is left, so no later opener has one either
                closers[q] = text.find("\n%s@" % q, m.end() - 1)
            if closers[q] < 0:
                out.append(text[i:m.end()])
                i = m.end()
                continue
            docs.append((text[m.end():closers[q]], q == '"'))
            live = q == '"' and "$" in docs[-1][0]
            out.append(text[i:m.start()] + ("'$\x00h%d\x00'" % (len(docs) - 1) if live else "'herestring'"))
            i = closers[q] + 3
    if "<<" not in text:
        return text
    lines = text.splitlines()
    at = {}  # stripped line -> its line numbers, so an unclosed heredoc costs no re-scan
    for n, line in enumerate(lines):
        at.setdefault(line.strip(), []).append(n)
    while i < len(lines):
        line, done = lines[i], 0
        i += 1
        pieces = []
        for m in _HEREDOC.finditer(line):
            ends = at.get((m.group(2) or m.group(3) or m.group(5)).strip(), ())
            k = bisect.bisect_left(ends, i)
            if k < len(ends):
                pieces.append("%s<<\x03%d\x03 " % (line[done:m.start()], len(docs)))
                done = m.end()
                docs.append(("\n".join(lines[i:ends[k]]), m.group(5) is not None and not m.group(4)))
                i = ends[k] + 1
        out.append("".join(pieces) + line[done:])
    return "\n".join(out)


def _embedded(body, ps):
    """Bodies of the substitutions in free text (no quoting: an apostrophe opens nothing)."""
    out, i = [], 0
    while i < len(body):
        if body[i] == "\\" and not ps:
            i += 2
        elif body.startswith("$(", i):
            j = _close(body, i + 2, ps)
            out.append(body[i + 2:j - 1])
            i = j
        elif body[i] == "`" and not ps:
            sub, i = _backtick(body, i + 1)
            out.append(sub)
        else:
            i += 1
    return out


# --- curl arguments --------------------------------------------------------------------------------
def _form_items(v):
    """[(separator before it, item)] of a -F value: split on `;` and `,` outside double quotes."""
    items, sep, cur, quoted, i = [], "", [], False, 0
    while i < len(v):
        c = v[i]
        if quoted and c == "\\" and i + 1 < len(v):
            cur.append(v[i:i + 2])
            i += 2
            continue
        if c == '"':
            quoted = not quoted
        if c in ";," and not quoted:
            items.append((sep, "".join(cur).strip()))
            sep, cur = c, []
        else:
            cur.append(c)
        i += 1
    return items + [(sep, "".join(cur).strip())]


def _form_files(value):
    """Files a curl -F value sends: `n=@f1,"f 2";type=x`, `n=<f`, `;headers=@f`."""
    v = value.partition("=")[2]
    is_file, files = v[:1] in ("@", "<"), []
    for n, (sep, item) in enumerate(_form_items(v)):
        if n == 0:
            item = item[1:] if is_file else ""
        elif sep == ";":
            key, _eq, val = item.partition("=")
            val = val.strip()
            item = val[1:] if key.strip().lower() == "headers" and val[:1] in ("@", "<") else ""
        elif not is_file:
            item = ""
        item = item.strip()
        if len(item) > 1 and item[0] == item[-1] == '"':
            item = re.sub(r"\\(.)", r"\1", item[1:-1])
        if item:
            files.append(item)
    return files


def _kind_files(kind, v):
    """[(path, required, is_config)] for one curl option value."""
    if kind in ("data", "header"):
        return [(v[1:], True, False)] if v.startswith("@") else []
    if kind in ("named", "query"):
        if kind == "query" and v.startswith("+"):
            return []
        return [(v.partition("@")[2], True, False)] if "=" not in v and "@" in v else []
    if kind == "variable":
        return [(v.partition("@")[2], True, False)] if "@" in v.partition("=")[0] else []
    if kind == "form":
        return [(f, True, False) for f in _form_files(v)]
    if kind == "upload":
        return [(v, True, False)] if v else []
    if kind == "config":
        return [(v, True, True)]
    if kind == "cookie":
        return [(v, False, False)] if v and "=" not in v else []
    return []


def _curl_options(args, ps=False):
    """(kind, value) for every curl option that matters here."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        i += 1
        if a.startswith("--"):
            name, eq, value = a.partition("=")
            if name in _LONG_KINDS:
                kinds = {_LONG_KINDS[name]}
            elif len(name) > 3 and name not in _LONG_OTHER:
                kinds = {k for full, k in _LONG_KINDS.items() if full.startswith(name)}
            else:
                kinds = set()
            if not kinds:
                continue
            if not eq:
                if i >= len(args):
                    if kinds & {"upload", "config"}:
                        raise ValueError("an upload option names no file")
                    continue
                value = args[i]
                i += 1
            out.extend((k, value) for k in kinds)
        elif a.startswith("-") and len(a) > 1:
            if ps and a.lower().split(":")[0] in _PS_T_PARAMS:
                continue
            for n, c in enumerate(a[1:], 1):
                if c not in _SHORT_ARGS:
                    continue
                value = a[n + 1:]
                if not value:
                    if i >= len(args):
                        if c in "TK":
                            raise ValueError("an upload option names no file")
                        break
                    value = args[i]
                    i += 1
                if c in _SHORT_KINDS:
                    out.append((_SHORT_KINDS[c], value))
                break
    return out


def config_file_refs(text, bases):
    """Refs for the files a curl config file names. RAISES on a config that loads another."""
    args = []
    for line in text.splitlines():
        m = re.match(r"\s*(-{0,2})([A-Za-z][\w-]*)(.*)$", line)
        if not m:
            continue
        dash, name, value = m.groups()
        value = value.lstrip(" \t:=")
        if value.startswith('"'):
            q = re.match(r'"((?:\\.|[^"\\])*)', value)
            value = re.sub(r"\\(.)", r"\1", q.group(1))
        elif value:
            value = value.split()[0]
        args.append(("-" if dash == "-" or len(name) == 1 else "--") + name)
        if value:
            args.append(value)
    refs = []
    for kind, value in _curl_options(args):
        if kind == "config":
            raise ValueError("a curl config file loads another one")
        for path, required, _config in _kind_files(kind, value):
            if path in _STDIN:
                raise ValueError("a curl config file uploads stdin")
            refs.append(Ref(path, required, False, bases, False))
    return refs


# --- walk ------------------------------------------------------------------------------------------
# PowerShell text the POSIX fallback would misread rather than reject.
_PS_ONLY = re.compile(r"infile|get-content|get-item|\bg[ci]\b|readall|invoke-|\birm\b|\biwr\b", re.I)
_VAR = re.compile(r"\$(?:\{(?:env:)?(\w+)\}|(?:env:)?(\w+))", re.I)
_SCOPE = r"(?:(?:script|global|local|private|using):)?"
_PS_VAR = re.compile(r"\$(?:\{(?:env:|%s)(\w+)\}|(?:env:|%s)(\w+))" % (_SCOPE, _SCOPE), re.I)
_PS_WHOLE_VAR = re.compile(r"^\$%s(\w+)$" % _SCOPE, re.I)
_PS_SPLAT = re.compile(r"^@%s(\w+)$" % _SCOPE, re.I)
_PS_MEMBER_OF = re.compile(r"\$\x00\d+\x00\.\w+$")     # `(Get-Item f).IsReadOnly = ...` sets no variable
_PS_PARAM_LIST = re.compile(r"(?<![\w-])param\s*\$\x00(\d+)\x00", re.I)
_PS_ASSIGN = re.compile(r"^(?:\[[\w.\[\]]+\])?\$\{?(?:env:|script:|global:|local:|private:)?(\w+)\}?$", re.I)
_PS_INFILE_KEY = re.compile(r"^(?:\$\w+(?:\.|\[))?infile\]?$", re.I)
_ARRAY_USE = re.compile(r"^\x01?\$\{(\w+)\[[@*]\]\}$")
_ALL_ARGS = re.compile(r"^\x01?\$(?:[@*]|\{[@*](?::(\d+)(?::(\d+))?)?\})$")
# Bounded: an unclosed `${` must not cost a scan to the end of the text each time.
_POSITIONAL = re.compile(r"\$(?:([0-9@*])|\{([0-9]{1,3}|[@*])([^}]{0,400})\})")
_OPERATED = re.compile(r"\$\{[!#]?(\w{1,100})([^\w}][^}]{0,400})\}")      # ${B//x/y}, ${B:0:9}, ${L[0]}
_ASSIGNMENT = re.compile(r"^([A-Za-z_]\w*)(?:\[([^\]]{0,200})\])?(\+?)=")
_PS_NOT_BODY = re.compile(r"(?:\$\w+(?:\.|\[))?(?:headers|uri|token|credential|certificate\w*|useragent)(?:[],=]|$)", re.I)
_PS_ADD = re.compile(r"^\$(\w+)\.(?:Add|AddRange|Append|AppendLine)\$", re.I)
_PS_SPLIT = re.compile(r"^(.*)\.Split\$\x00\d+\x00$", re.I | re.S)
_PS_METHOD = re.compile(r"[\w\]]\$\x00\d+\x00")     # .Method(...) or ::Method(...)
# Text that can set a variable without naming it plainly.
_PS_INDIRECT = re.compile(
    r"(?:get|clear|remove)-variable|variable:|psvariable|\bgv\b|\[ref\]|executioncontext|\biex\b|invoke-expression"
    r"|get-command|\bgcm\b|alias|\bsal\b|\bnal\b|scriptblock|\.invoke|import-|\bipmo\b|(?<![&>])&[ \t]*[$(]"
    r"|(?:^|[\n;{}(|=&])[ \t]*\.[ \t{$('\"&]", re.I)
_PS_REFERENCE = re.compile(r"\[ref\]\$(\w+)|variable:(?:\w+:)?(\w+)", re.I)
_PS_FUNCTION = re.compile(r"\b(?:function|filter)\s+([\w-]+)", re.I)


def _base(word):
    b = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return b[:-4] if b.endswith(".exe") else b


def _norm(path):
    return os.path.normcase(os.path.normpath(path)) if path else path


def _worst(text):
    """The marker for a value built from `text`: unknown beats opaque beats plain text."""
    return _UNKNOWN if _UNKNOWN in text or _LIST in text else _OPAQUE if "$" in text else ""


def _before(words, at):
    return [_base(w) for w in words[:at]]


class _Frame:
    """Stdin and output of a group (`{ }`, `( )`, a loop, a function body): is all of it seen?"""

    def __init__(self, kind, piped, stdin_known, start):
        self.kind, self.piped, self.stdin_known, self.all_known = kind, piped, stdin_known, True
        self.start = start      # the number of events recorded before it


class _Walk:
    def __init__(self, cwd, resolve, tick):
        self.vars, self.arrays, self.docs = {}, {}, []
        self.lists = []         # the values a loop variable, or one set in a branch, can have
        self.piped = None       # the literal values piped into the segment being walked
        self.maybe = False      # inside a branch or a loop: an assignment may not happen
        self.env = {k.lower(): v for k, v in os.environ.items()}
        self.env.setdefault("home", os.path.expanduser("~"))
        self.cwd = cwd
        self.bases = [cwd]
        self.resolve, self.tick = resolve, tick
        self.grown = self.temps = 0
        self.funcs = {}         # POSIX functions: a call walks the body with its arguments
        self.unseen = False     # did the last walk() print anything the guard cannot see?
        self.args = None        # the arguments of the function being walked
        self.zero = None        # $0, when a `bash -c text name` gives it
        self.keyed = set()      # POSIX arrays set by element: which value an index has is not known
        self.sourced = []       # files a `source` read: they may set any variable
        self.unordered = False  # a loop or a PowerShell function: commands may run in another order
        self.ps_functions = {}  # PowerShell function -> is all it prints seen?
        self.ps_bodies = {}     # PowerShell function -> its body
        self.indirect = False   # does the command match _PS_INDIRECT?
        self.in_params = False  # is a parameter list being walked?
        self.tables = set()     # arrays that are PowerShell parameter tables
        self.scripts = {}       # files this command writes from a heredoc: key -> body
        self.events = []        # ("read" | "write" | "upload" | "late", ...) in execution order

    # -- words --
    def expand(self, word, ps=False):
        """`word` with every variable this command (or the environment) sets replaced."""
        self.tick()
        word = word.replace(_SPLIT, "")
        if "$" not in word:
            return word

        def sub(m):
            name = m.group(1) or m.group(2)
            if name.lower() == "pwd" and self.bases[-1]:
                return self.bases[-1]
            key = name.lower() if ps else name
            if key in self.vars:
                return self.vars[key]
            return self.env.get(name.lower(), m.group(0)) if ps or name.isupper() else m.group(0)

        def operated(m):
            name, op = m.groups()
            if op.startswith("[") and name in self.arrays:
                items = self.arrays[name]
                if name in self.keyed:
                    return _worst("".join(items)) or _OPAQUE
                if op[1:-1].isdigit():
                    return items[int(op[1:-1])] if int(op[1:-1]) < len(items) else ""
                return " ".join(items)
            if op.startswith((":-", "-", ":=", "=")):
                value = self.vars.get(name, self.env.get(name.lower(), "") if name.isupper() else "")
                return value or op[2 if op[0] == ":" else 1:]
            if name not in self.vars:
                return m.group(0)
            return _worst(self.vars[name]) or _OPAQUE

        def positional(m):
            which, op = m.group(1) or m.group(2), m.group(3) or ""
            if which in "@*":
                return " ".join(self.args)
            given = [self.zero or ""] + self.args
            value = given[int(which)] if int(which) < len(given) else ""
            default = re.match(r":?[-=]", op)
            if default:     # ${1:-notes.txt}
                return value or op[default.end():]
            return value if not op or op[0] in ":?" and "?" in op[:2] else _worst(value) or _OPAQUE
        out = word
        if not ps:
            out = _OPERATED.sub(operated, out)
            if self.args is not None:
                out = _POSITIONAL.sub(positional, out)
        out = (_PS_VAR if ps else _VAR).sub(sub, out)
        self.grown += max(0, len(out) - len(word))
        if self.grown > _MAX_GROWTH:
            raise ValueError("variables expand to too much text")
        return out

    def expand_words(self, words, ps):
        """The argument list the shell builds: arrays, splats and "$@" spliced in, unquoted POSIX
        variables split on whitespace."""
        out = []
        for w in words:
            m = _PS_SPLAT.match(w) if ps else _ARRAY_USE.match(w)
            if ps and not m:    # a native command also unrolls an array given as $a
                m = _PS_WHOLE_VAR.match(w)
                m = m if m and m.group(1).lower() in self.arrays.keys() - self.tables else None
            name = m and (m.group(1).lower() if ps else m.group(1))
            every = None if ps else _ALL_ARGS.match(w)
            if m and name in self.arrays and (ps or name not in self.keyed):
                out.extend(self.arrays[name])
            elif every and self.args is not None:
                first = max(int(every.group(1) or 1) - 1, 0)
                out.extend(self.args[first:first + int(every.group(2))] if every.group(2) else self.args[first:])
            elif every:
                out.append(_LIST)
            elif m and not ps:
                out.append(_worst(self.vars.get(name, "") + "".join(self.arrays.get(name, []))) or _LIST)
            elif _SPLIT in w:
                out.extend(self.expand(w).split())
            else:
                out.append(self.expand(w, ps))
        self.grown += sum(map(len, out)) - sum(map(len, words)) if len(out) > len(words) else 0
        if self.grown > _MAX_GROWTH:
            raise ValueError("variables expand to too much text")
        return out

    def bind(self, name, value):
        """Set a variable. In a branch the old value may survive, so both are kept."""
        old = self.vars.get(name)
        if self.maybe and old is not None and old != value:
            both = old + value
            if _UNKNOWN in both or _LIST in both:
                value = _UNKNOWN
            elif all("\x00" not in _EACH.sub("", v) or _ITEM.match(v) for v in (old, value)):
                kept = [w for v in (old, value) for w in ([v] if _ITEM.match(v) else self.paths(v))]
                if len(kept) > _MAX_BASES:
                    raise ValueError("a variable has too many possible values")
                value = self.each(list(dict.fromkeys(kept)))
            else:
                value = _OPAQUE
        self.vars[name] = value

    def dynamic(self, word, ps):
        """Can `word` carry content this command read from somewhere?"""
        return "$" in word and (ps or "\x00" in word or "${" in word or _POSITIONAL.search(word) is not None)

    def paths(self, path):
        """The path(s) a word names: one per item when it uses a loop variable over a literal list."""
        item = _ITEM.match(path)
        if item:
            return [item.group(1)]
        m = _EACH.search(path)
        if not m:
            return [path]
        self.tick()
        token = m.group(0)
        out = [q for v in self.lists[int(m.group(1))] for q in self.paths(path.replace(token, v))]
        if len(out) > 1000:
            raise ValueError("too many files")
        return out

    def refs(self, path, required=True, config=False):
        return [Ref(p, required, config, tuple(self.bases), False) for p in self.paths(path)]

    def read(self, path, required=True, late=False):
        if path == _PIPE:
            return      # what `<(...)` reads is recorded already
        self.events.append(("late" if late else "read", self.refs(path, required)))

    def write(self, path, seen, source=None):
        """`source`: the file it is a copy of, so it is seen only if that file is."""
        sources = [k for p in self.paths(source) for k in self.keys(p, self.bases)] if source else []
        self.events.extend(("write", self.keys(p, self.bases), seen, sources) for p in self.paths(path))

    def made(self, path):
        """This command makes the directory `path` (and, for `a/b`, a)."""
        if "$" in path or "\x00" in path:
            return
        parts = path.replace("\\", "/").rstrip("/").split("/")
        if len(parts) > _MAX_BASES:
            raise ValueError("a directory is nested too deeply")
        for k in range(1, len(parts) + 1):
            if "/".join(parts[:k]):
                self.events.append(("made", self.keys("/".join(parts[:k]), self.bases)))

    def keys(self, path, bases):
        """The absolute paths `path` may name, to match a file written here with a later upload."""
        if "\x00" in path:
            return (path,)
        return tuple({_norm(self.resolve(path, b)) for b in bases if b} or {_norm(path)})

    def variants(self, words, ps):
        """`words`, and for each word a branch may have set to other option or command text, `words`
        with that text."""
        if words and _EACH.search(words[0]):    # the command itself: $CURL
            for v in self.paths(words[0]):
                yield from self.variants(([v] if ps else v.split()) + words[1:], ps)
            return
        yield words
        for n, a in enumerate(words):
            for v in self.paths(a) if _EACH.search(a) else ():
                self.tick()
                if "@" in v or v.startswith("-") or MENTION.search(v):
                    yield words[:n] + [v] + words[n + 1:]
                    if " " in v:
                        yield words[:n] + v.split() + words[n + 1:]

    def each(self, items):
        """The value of a variable that takes each of `items` in turn."""
        text = "".join("" if _ITEM.match(v) else _EACH.sub("", v) for v in items)
        if "\x00" in text:
            return _worst(text)
        self.lists.append(list(items))
        return "$\x00*%d\x00" % (len(self.lists) - 1)

    # -- structure --
    def walk(self, text, dialect, depth=0, stdin=(False, True)):
        """Record the events of `text`; returns its segments. stdin: (is piped in, is seen)."""
        if depth > _MAX_DEPTH:
            raise ValueError("commands nested too deeply")
        ps = dialect == "ps"
        first_doc = len(self.docs)
        text = _split_heredocs(text, dialect, self.docs)
        for n in range(first_doc, len(self.docs)):
            body, expands = self.docs[n]
            for sub in _embedded(body, ps) if expands else ():
                if _UNKNOWN in self.output(self.walk(sub, dialect, depth + 1), sub, dialect):
                    body = body + _UNKNOWN
            self.docs[n] = (body, expands)
        if not depth and not MENTION.search(text) and not _RUNNER.search(text):
            return []  # the tool is only named in a heredoc body
        if ps:
            for name in _PS_FUNCTION.findall(text):
                self.ps_functions.setdefault(name.lower(), True)
        segs = _lex(text, dialect, self.tick)
        frames = [_Frame("", *stdin, len(self.events))]
        out_known, group_known, target, also, several = True, None, None, [], []
        for n, seg in enumerate(segs):
            self.tick()
            piped = n > 0 and segs[n - 1].op in ("|", "|&")
            source = (piped or frames[-1].piped, out_known if piped else frames[-1].stdin_known)
            if not seg.words and piped and seg.op == "(":
                frames.append(_Frame("(", *source, len(self.events)))
                out_known = True
                continue
            before = len(frames)
            if ps and n:
                prev = segs[n - 1].words
                seg.called = segs[n - 1].op == "&" and (not prev or _PS_BEFORE_VALUE.match(prev[-1]) is not None)
                self.piped = self.ps_values(segs[n - 1]) if piped and (n < 2 or segs[n - 2].op not in ("|", "|&")) else None
            own = self.segment(segs, n, dialect, depth, source, frames)
            if seg.head in _CLOSERS and len(frames) > 1 and before == len(frames):
                own = frames.pop().all_known and own
                self.redirects(seg, own, ps)
            elif not seg.words and group_known is not None:
                own = group_known
                self.redirects(seg, own, ps)
            out_known = own and (source[1] or not source[0] or seg.head in _TOOLS)
            frames[-1].all_known = frames[-1].all_known and out_known
            group_known = None
            if seg.op == "(":
                frames.append(_Frame("(", *source, len(self.events)))
            elif seg.op == ")" and frames[-1].kind == "(":
                group_known = frames.pop().all_known
                frames[-1].all_known = frames[-1].all_known and group_known
            # `$b = first | second`: the variable holds the output of the whole pipeline.
            seg.seen = out_known
            also = seg.also if seg.target or seg.also else also if piped or seg.called else []
            target = seg.target or (target if piped or seg.called else None)    # `$b = & prog`
            if target and (not out_known or not seg.target):
                kind, name = target
                value = _OPAQUE if out_known and _worst(self.vars.get(name, "")) != _UNKNOWN else _UNKNOWN
                self.vars[name] = value
                if kind == "table":
                    self.set_ps(target, value)
                elif name in self.arrays and name not in self.tables:
                    self.arrays[name] = [_LIST if value == _UNKNOWN else value]
            if target and also:
                name = target[1]
                self.vars[name] = self.guess(self.vars.get(name, _OPAQUE))
                if name in self.arrays:
                    self.arrays[name] = list(map(self.guess, self.arrays[name]))
                self.copy_ps(target[1], also)
            several = seg.several or (several if piped or seg.called else [])
            # A later stage of the pipeline gives the variables its own output.
            for name in several if not out_known or not seg.several else ():
                value = _OPAQUE if out_known and _worst(self.vars.get(name, "")) != _UNKNOWN else _UNKNOWN
                self.vars[name] = value
                if name in self.arrays and name not in self.tables:
                    self.arrays[name] = [_LIST if value == _UNKNOWN else value]
        self.unseen = not frames[0].all_known
        return segs

    def substitute(self, seg, dialect, depth, stdin):
        """Walk the segment's substitutions and put what is known of their output in its words."""
        ps, values = dialect == "ps", []
        seg.inner, seg.raw = [], list(seg.words)
        first = seg.words[0].lower() if ps and seg.words else ""
        function = first in ("function", "filter") and len(seg.words) > 1
        if first in ("for", "foreach", "foreach-object", "%", "while", "do") or function:
            self.unordered = True
        outer, self.maybe = self.maybe, True    # a subshell or a script block
        items, self.piped = self.piped, None
        item = self.each(items) if items else _OPAQUE if stdin[1] else _UNKNOWN
        outer_params = self.in_params
        lists = {int(k) for k in _PS_PARAM_LIST.findall(" ".join(seg.raw))} if ps else ()
        for n, body in enumerate(seg.bodies):
            self.in_params = seg.openers[n] == "(" and (function or n in lists)
            if ps and stdin[0]:  # `... | % { irm -Body $_ }`
                self.vars["_"] = self.vars["input"] = self.vars["psitem"] = item
            segs = self.walk(body, dialect, depth + 1, (False, True) if ps else stdin)
            seg.inner.append(segs)
            value = self.output(segs, body, dialect)
            if seg.openers[n] == "<(":
                plain = not (seg.docs or seg.strings or seg.ins) and self.plain_pipe(segs)
                value = _UNKNOWN if _UNKNOWN in value else _PIPE if plain else _OPAQUE
            if n in seg.calls:
                value = self.file_call(body, segs, seg.calls[n])
            values.append(value)
        self.maybe, self.in_params = outer, outer_params

        def fill(word):
            if "\x00" not in word:
                return word
            word = _SUBST.sub(lambda m: values[int(m.group(1))], word)
            return _HERE.sub(lambda m: _worst(self.expand(self.docs[int(m.group(1))][0], ps)) or _OPAQUE, word)
        seg.words, seg.ins, seg.outs = [[fill(w) for w in ws] for ws in (seg.words, seg.ins, seg.outs)]
        seg.strings = [fill(w) for w in seg.strings]
        seg.parts = {k: [fill(w) for w in ws] for k, ws in seg.parts.items()}

    @staticmethod
    def plain_pipe(segs):
        """Is `<(...)` only echo, printf, cat or `jq -n` over words, so all of it is in the text or in a
        file recorded as read?"""
        for s in segs:
            if s.bodies or s.docs or s.strings or s.ins:
                return False
            if s.words and s.head not in ("echo", "printf") and not (
                    s.head == "cat" and not any("{" in w for w in s.words) or
                    s.head == "jq" and len(s.words) == 3 and s.words[1] == "-n"):
                return False
        return True

    def file_call(self, body, segs, reads):
        """`ReadAllText(f)` / `WriteAllText(f, text)`: record the file; returns the call's value."""
        words = [w for s in segs[:1] for w in s.words]
        simple = words and "\x00" not in words[0] and (len(words) == 1 or words[0].endswith(","))
        path = self.expand(words[0].split(",")[0], True) if simple else _UNKNOWN
        if reads:
            self.read(path, not (reads == "open" and _CREATES_FILE.search(body.partition(",")[2])))
        else:
            self.write(path, not any(_UNKNOWN in self.expand(w, True) for w in words))
        return _OPAQUE

    def output(self, segs, body, dialect):
        """Stand-in for a substitution's output: its value when it is a simple path or text,
        _OPAQUE when all it can hold is scanned, _UNKNOWN otherwise."""
        unseen = self.unseen if segs else False
        live = [s for s in segs if s.words or s.ins or s.docs]
        if len(live) == 1 and not live[0].target:
            seg, ps = live[0], dialect == "ps"
            words = self.expand_words(seg.words, ps)
            pos = [w for w in words[1:] if not w.startswith("-")]
            if seg.head == "join-path":
                return "/".join(pos)
            if seg.head in ("resolve-path", "convert-path") and len(pos) == 1:
                return pos[0]
            if seg.head in ("get-item", "gi") and len(pos) == 1 and "\x00" not in pos[0]:
                return "$\x00-%s\x00" % pos[0]
            if seg.head in ("pwd", "get-location") and self.bases[-1]:
                return self.bases[-1]
            if seg.head == "mktemp":
                self.temps += 1
                path = "/upload-refs-mktemp-%d-%d" % (os.getpid(), self.temps)
                if any(re.match(r"-[a-z]*d|--directory$", w) for w in words[1:]):
                    self.events.append(("made", self.keys(path, self.bases)))
                return path
            if words[:3] == ["git", "rev-parse", "--show-toplevel"] and self.bases[-1]:
                here = self.bases[-1]
                while not os.path.exists(os.path.join(here, ".git")):
                    if os.path.dirname(here) == here:
                        return _OPAQUE
                    here = os.path.dirname(here)
                return here
            if ps and len(words) == 1 and re.match(r"""\s*(?:'[^']*'|"[^"]*"|\$\w+)\s*$""", body):
                return words[0]
        return _UNKNOWN if unseen else _OPAQUE

    def known(self, seg, words, ps):
        """Is everything this command prints either in the command text or in a file recorded as
        read? False for a program whose output the guard cannot see."""
        h = seg.head
        if h in _TOOLS:
            return True
        if not h:  # an assignment, or a value in a PowerShell table
            return not ps or not any(_UNKNOWN in self.expand(w, ps) for w in seg.words)
        if _worst("".join(words)) == _UNKNOWN or self.unseen_string(seg, ps):
            return False
        if h == "git":
            return any(w in _SAFE_GIT for w in words[1:3])
        if h in _SAFE_OUTPUT or h in _READERS or h in _CLOSERS or h in _CAT["ps" if ps else "posix"]:
            return True
        if ps and h in self.ps_functions:
            return self.ps_functions[h]
        if ps and h in _PS_KEYWORDS:
            return True
        # PowerShell: a literal, a variable or an expression is a value; `& $x` runs something.
        return ps and seg.literal and not seg.called

    def unseen_string(self, seg, ps):
        """Does a here-string or heredoc hold the output of another program?"""
        return any(_UNKNOWN in self.expand(w, ps) for w in seg.strings) or any(
            _UNKNOWN in (self.expand(body, ps) if expands else body)
            for body, expands in (self.docs[d] for d in seg.docs))

    def segment(self, segs, n, dialect, depth, stdin, frames):
        """Record one simple command; returns known() for it."""
        seg, ps = segs[n], dialect == "ps"
        table = None
        if ps and len(seg.words) == 3 and seg.words[1] in ("=", "+="):
            table = re.match(r"^(?:\[[\w.]+\])?\$\x00(\d+)\x00$", seg.words[2])
        # `< <(prog)`: the program's output is the stdin, not a file
        procs = [n for n, w in enumerate(seg.ins) for m in [_SUBST.fullmatch(w)]
                 if m and seg.openers[int(m.group(1))] == "<("]
        first_event, outer_maybe = len(self.events), self.maybe
        self.maybe = self.maybe or n > 0 and segs[n - 1].op in ("&&", "||") or any(
            f.kind not in ("", "{") for f in frames)
        self.substitute(seg, dialect, depth, stdin)
        unseen_in = any(_UNKNOWN in seg.ins[k] for k in procs)
        seg.ins = [w for k, w in enumerate(seg.ins) if k not in procs]
        for name, body in seg.funcs:
            self.funcs[name] = body
        for name, body in seg.arrays:
            items = []
            for part in _lex(body, dialect, self.tick):
                self.substitute(part, dialect, depth + 1, stdin)
                items.extend(self.expand_words(part.words, ps))
            self.set_array(name.rstrip("+="), items, name.endswith("+="))
        for k, w in enumerate(seg.words) if ps else ():
            if _FILE_CAST.search(w):  # [IO.FileInfo]'f': the file, like (Get-Item f)
                path = self.expand(_FILE_CAST.sub("", w), True)
                self.read(path or _UNKNOWN)
                seg.words[k] = w[:_FILE_CAST.search(w).start()] + "$\x00-%s\x00" % path.replace("\x00", "")
        if ps:
            words = self.ps_assignment(seg, table)
            returned = [w.lower() for w in words[:1]] == ["return"]
            words = words[returned:]
            if seg.literal and not seg.called and (returned or words != seg.words):
                words = []  # `$x = 'text'`, or a key of a parameter table: a value, not a command
        else:
            words = self.posix_prefixes(seg.words, stdin, frames)
        words = self.expand_words(words, ps)
        start, direct = 0, True
        while start < len(words) and not (ps and words[start].lower() in _PS_KEYWORDS):
            w = words[start]
            if w in ("for", "case") and not ps:
                break
            elif w == "timeout":
                start += 1
                while start < len(words) and words[start].startswith("-"):
                    start += 1
            elif w == "command":
                direct = False
            elif w in ("}", "[", "[[") or not (w.lower() in _PREFIXES or not ps and re.match(r"^\w+=", w)):
                break
            start += 1
        words = words[start:]
        head = seg.head = _base(words[0]) if words else ""
        if head == "start-process":
            words = [p for w in words[1:] for p in w.split(",")]
        unseen_in = unseen_in or self.unseen_string(seg, ps)
        if procs or seg.strings or seg.docs:
            stdin = (True, not unseen_in)
            if head in _CLOSERS or not words:   # feeds the loop whose commands are already behind us
                self.events[first_event:] = [("late",) + e[1:] if e[0] == "read" else e
                                             for e in self.events[first_event:]]
                if unseen_in:
                    self.events.append(("unseen", frames[-1].start if head in _CLOSERS else 0))
        self.loop_variables(head, words, stdin)
        if head == "read" and not ps and not stdin[0]:
            self.loop_lines(segs, n, words)
        if head == "shift" and self.args is not None:
            self.args = self.args[int(words[1]) if words[1:] and words[1].isdigit() else 1:]
        if ps and head in ("function", "filter") and len(words) > 1:
            name = re.match(r"[\w-]*", (seg.raw if len(seg.raw) > 1 else words)[1]).group(0).lower()
            self.ps_functions[name] = _UNKNOWN not in "".join(words[2:])
            self.ps_bodies[name] = next((b for b, o in zip(seg.bodies, seg.openers) if o == "{"), "")
        elif ps and head in self.ps_functions:
            self.ps_call(seg, words, stdin, depth)
        if not (head in _CLOSERS or not words and seg.ins):
            for w in seg.ins:
                self.read(self.expand(w, ps))
        else:
            for w in seg.ins:  # feeds the loop or group whose commands are already behind us
                self.read(self.expand(w, ps), late=True)
        known = self.known(seg, words, ps) and not (unseen_in and head not in _TOOLS)
        if head == "get-filehash" and (stdin[0] or any(c in w for w in words for c in "*?[$")):
            known = False       # it prints file names that are not in the command
        self.note_run(seg, words, ps)
        if ps:
            self.references(seg, head)
        if ps and words:
            self.named_variables(head, words, known, stdin[1] or not stdin[0])
        for words in self.variants(words, ps):
            head = seg.head = _base(words[0]) if words else ""
            known = self.dispatch(segs, n, words, known, direct, stdin, dialect, depth)
        if head not in _CLOSERS and words:
            self.redirects(seg, known and (stdin[1] or not stdin[0]), ps)
        self.writes(seg, words, known and (stdin[1] or not stdin[0]), known)
        self.maybe = outer_maybe
        return known

    def dispatch(self, segs, n, words, known, direct, stdin, dialect, depth):
        """What the command does: call a function, change directory, upload, read or run. Returns
        `known`, updated for a function."""
        seg, ps, head = segs[n], dialect == "ps", _base(words[0]) if words else ""
        tool_at = None
        if head not in _NOT_RUN:
            tool_at = next((k for k, w in enumerate(words)
                            if _base(w) in _TOOLS and (not k or " " not in w)), None)
        if head in self.funcs and direct and not ps:
            self.walk_with(words[1:], self.funcs[head], dialect, depth, stdin)
            return not self.unseen
        if head in self.ps_functions and _worst("".join(words)) == _UNKNOWN:
            raise ValueError("a function is given the output of another program")
        if head == "ssh" and (stdin[0] or seg.ins):     # its stdin is what the remote curl sends
            text = " ".join(words[1:])
            if MENTION.search(text) and _REMOTE_STDIN.search(text):
                if stdin[0] and not stdin[1]:
                    raise ValueError("uploaded stdin is the output of another program")
                self.events.append(("upload", [], True, True))
        if head in ("cd", "pushd", "chdir", "set-location", "sl", "push-location"):
            self.change_dir(words[1:])
        elif tool_at is not None:
            self.upload(seg, words, tool_at, stdin, ps)
        else:
            self.reads(seg, words, stdin, ps)
            self.runs(segs, n, words, stdin, dialect, depth)
        return known

    def loop_variables(self, head, words, stdin):
        if head == "for" and words[2:3] == ["in"]:
            items = words[3:]
            self.vars[words[1]] = self.each(items)
        elif head in ("read", "mapfile", "readarray"):
            for w in words[1:]:
                self.vars[w] = _UNKNOWN if stdin[0] and not stdin[1] else _OPAQUE
        elif head == "printf" and words[1:2] == ["-v"] and len(words) > 2:
            self.vars[words[2]] = _worst("".join(words[3:])) or " ".join(words[4:])

    def loop_lines(self, segs, n, words):
        """`while read -r f; do ...; done <<EOF`: the variable takes each line of the literal text."""
        names = [w for w in words[1:] if w != "-r"]
        level, end = 0, None
        for seg in segs[n:]:
            self.tick()
            for w in seg.words:
                if w in ("while", "until", "for"):
                    level += 1
                elif w == "done":
                    level -= 1
                if w == "for" or w not in _PREFIXES:
                    break
            if level <= 0:
                end = seg
                break
        if "while" not in segs[n].words or end is None or end is segs[n] or len(names) != 1 or names[0][:1] == "-":
            return
        if len(end.docs) != 1 or end.ins or end.strings:
            return
        body, expands = self.docs[end.docs[0]]
        lines = [line for line in body.split("\n") if line]
        if not lines or len(lines) > 200 or any(line != line.strip() for line in lines) or "\x00" in body or (
                "\\" in body or expands and ("$" in body or "`" in body)):
            return
        self.vars[names[0]] = self.each(lines)

    def posix_prefixes(self, words, stdin, frames):
        """Apply leading assignments and open the groups that leading keywords start (`then`, `do`,
        `{` and `if` can all come before an assignment); returns the rest."""
        k = 0
        while k < len(words):
            w = words[k]
            if _ASSIGNMENT.match(w):
                self.assign(w)
            elif w in _OPENERS:
                frames.append(_Frame(w, *stdin, len(self.events)))
                self.maybe = self.maybe or w != "{"
                self.unordered = self.unordered or w in ("while", "until", "for")
                if w in ("for", "case"):
                    break
            elif w not in _PREFIXES or w in ("}", "[", "[[", "command"):
                break
            k += 1
        if k < len(words) and words[k] in ("export", "local", "declare", "readonly", "typeset"):
            for w in words[k + 1:]:
                if "=" in w:
                    self.assign(w)
        return words[k:]

    def assign(self, word):
        m = _ASSIGNMENT.match(word)
        if m and m.group(2) is not None:    # M[key]=value
            name, key, value = m.group(1), m.group(2), self.expand(word[m.end():])
            items = self.arrays.get(name, [])
            if name in self.arrays and name not in self.keyed and not self.maybe and not m.group(3) and (
                    key.isdigit() and len(key) < 9 and int(key) <= len(items)):
                self.arrays[name] = items[:int(key)] + [value] + items[int(key) + 1:]
                return
            self.keyed.add(name)
            self.arrays[name] = items + [value]
            return
        name, _eq, value = word.partition("=")
        value = self.expand(value)
        if name.endswith("+"):
            name = name[:-1]
            value = self.vars.get(name, "") + value
        self.bind(name, value)

    def set_array(self, name, items, add=False):
        """Set (or extend) an array. In a branch the old items may survive, so both are kept."""
        if not (add or self.maybe):
            self.keyed.discard(name)
        if add or self.maybe:
            items = self.arrays.get(name, [self.vars[name]] if self.vars.get(name) else []) + items
        self.arrays[name] = items

    def set_ps(self, target, value, add=False):
        """Set a PowerShell variable, or add what a parameter table's new value carries."""
        kind, name = target
        if kind == "var":
            if name in self.arrays and name not in self.tables and (add or self.maybe):
                self.arrays[name] = self.arrays[name] + [value]
            elif not add:
                self.arrays.pop(name, None)
                self.tables.discard(name)
            self.bind(name, self.vars.get(name, "") + value if add else value)
        else:
            self.tables.add(name)
            self.arrays.setdefault(name, []).extend(
                [_LIST if _UNKNOWN in value else _OPAQUE] if _worst(value) else [])

    def copy_ps(self, name, others):
        """`$a = $b = value`: give each of `others` the value of $name."""
        value = self.guess(self.vars.get(name, _OPAQUE))
        for w in others:
            m, member = _PS_ASSIGN.match(w), re.match(r"^\$(\w+)[.\[]", w)
            if _PS_INFILE_KEY.match(w):
                self.events.append(("upload", self.refs(value), False, False))
            if m:
                other = m.group(1).lower()
                self.set_ps(("var", other), value)
                if name in self.arrays and other != name:
                    self.arrays[other] = list(map(self.guess, self.arrays[name]))
                    (self.tables.add if name in self.tables else self.tables.discard)(other)
            elif member and not _PS_NOT_BODY.match(w):
                self.set_ps(("table", member.group(1).lower()), value)

    def references(self, seg, head):
        """`[ref]$x` and `variable:x` can change $x without an assignment."""
        for k, w in enumerate(seg.raw):
            m = _PS_REFERENCE.search(w + (seg.raw[k + 1] if w.lower() == "[ref]" and k + 1 < len(seg.raw) else ""))
            if m and m.group(1):
                self.set_ps(("var", m.group(1).lower()), _worst(self.vars.get(m.group(1).lower(), "")) or _OPAQUE)
            elif m and not head.startswith("get-") and head not in ("gi", "gci", "test-path"):
                self.set_ps(("var", m.group(2).lower()), _UNKNOWN)

    def targets(self, seg):
        """`$a, $b = value`: set each variable and return the words of the value. None for any other
        command; if that is an assignment to several variables in a less plain form, each of them
        may then hold anything. No old value is dropped."""
        if self.in_params:      # `param($a = 1, $b = 2)`
            return None
        counts, cur, before, names, plain, k = Counter(seg.equals), "", "", set(), None, 0
        scanned = False
        for n, word in enumerate(seg.raw[:seg.equals[-1] + 1]):
            self.tick()
            parts = word.split("=") if counts[n] > 1 else word.split("=", 1) if counts[n] else [word]
            for part in parts[:-1]:
                self.tick()
                left, cur = (cur + part).rstrip("+?-*/%"), ""
                before += left
                if left[:1] in ("$", "[") and ("," in left or "(" in seg.openers and "\x00" in left
                                               and not _PS_MEMBER_OF.match(left)):
                    plain, k = self.target_names(seg, left) if len(seg.equals) == 1 else None, n
                    for body in [before] + (seg.bodies if not scanned else []):
                        names.update(v.lower() for v in re.findall(r"\$(?:\w+:)?(\w+)", body))
                    before, scanned = "", True
            cur += parts[-1]
        if not names:
            return None
        if plain is None:
            value = "".join(self.expand(w, True) for w in seg.words)
            for name in names:
                self.keep(name, _UNKNOWN if _UNKNOWN in value else _OPAQUE)
            seg.several = sorted(names)
            return None
        names = plain
        right = seg.words[k].partition("=")[2]
        rest = ([right] if right else []) + seg.words[k + 1:]
        at = k if right else k + 1
        seg.literal = bool(rest) and (seg.quoted[at] or rest[0][:1] in "$[" or _NUMBER.match(rest[0]) is not None)
        items = None if right else self.ps_items(seg, k + 1)
        value = _worst("".join(self.expand(w, True) for w in rest)) or _OPAQUE
        for n, name in enumerate(names):
            self.keep(name, items[n] if items and len(items) == len(names) else value)
        seg.several = names
        return rest

    @staticmethod
    def target_names(seg, left):
        """The names in `$a,$b` or `($a,$b)`, None if it is anything else."""
        paren = _SUBST.fullmatch(left)
        if paren and seg.openers[int(paren.group(1))] == "(":
            left = re.sub(r"\s+", "", seg.bodies[int(paren.group(1))])
        parts = [_PS_ASSIGN.match(p) for p in left.split(",")]
        return [m.group(1).lower() for m in parts] if all(parts) else None

    def keep(self, name, value):
        """Set $name to `value`, or to what it held before."""
        outer, self.maybe = self.maybe, True
        self.set_ps(("var", name), self.guess(value))
        self.maybe = outer

    def guess(self, value):
        """`value`, or "anything" if the command may change a variable in a way the walk cannot see."""
        return _OPAQUE if self.indirect and _worst(value) != _UNKNOWN else value

    def named_variables(self, head, words, known, seen_in):
        """Variables a cmdlet sets by name: -OutVariable, Tee-Object -Variable, Set-Variable. Each may
        fail or append, so the old value is kept too."""
        outer, self.maybe = self.maybe, True
        self.set_named(head, words, known, seen_in)
        self.maybe = outer

    def set_named(self, head, words, known, seen_in):
        low = [w.lower().partition(":") for w in words]
        for k, (flag, colon, _v) in enumerate(low):
            if flag in ("-outvariable", "-ov", "-pipelinevariable", "-pv", "-informationvariable", "-iv",
                        "-warningvariable", "-wv", "-errorvariable", "-ev") or head in ("tee", "tee-object") and (
                    len(flag) > 1 and "-variable".startswith(flag)):
                name = words[k].partition(":")[2] if colon else words[k + 1] if k + 1 < len(words) else ""
                self.set_ps(("var", name.lstrip("+").lower()), _OPAQUE if known and seen_in else _UNKNOWN)
        if head in ("set-variable", "sv", "new-variable", "nv"):
            named, pos, k = {}, [], 1
            while k < len(words):
                flag, colon, value = words[k].partition(":")
                key = next((f for f in ("-name", "-value", "-scope", "-option", "-description", "-visibility")
                            if len(flag) > 1 and f.startswith(flag.lower())), None)
                if key and not colon:
                    k += 1
                    value = words[k] if k < len(words) else ""
                if key:
                    named[key] = value
                elif not flag.startswith("-"):
                    pos.append(words[k])
                k += 1
            name = named.get("-name") or (pos.pop(0) if pos else "")
            given = [named["-value"]] if "-value" in named else pos
            value = given[0] if len(given) == 1 else _worst("".join(given)) or (
                _OPAQUE if given or seen_in else _UNKNOWN)
            self.set_ps(("var", name.lower()), _UNKNOWN if _worst(value) == _UNKNOWN else self.guess(value))

    def ps_call(self, seg, words, stdin, depth):
        """Record what a call of a PowerShell function gives its body."""
        body = self.ps_bodies.get(seg.head, "")
        if stdin[0] and not stdin[1] and re.search(r"\$(?:input|_|psitem)\b", body, re.I):
            outer = {k: self.vars.get(k) for k in ("_", "input", "psitem")}
            self.vars.update(dict.fromkeys(outer, _UNKNOWN))
            self.walk(body, "ps", depth + 1, stdin)
            self.vars.update({k: v for k, v in outer.items() if v is not None})
        # A file named in a call may be what the body uploads. It is scanned if it exists; a directory
        # or a path that cannot be a local file here is not an upload.
        if MENTION.search(body):
            named = [p for a in words[1:] for p in re.sub(r"^-\w+:", "", a).split(",") if p and p[0] not in "-@"]
            refs = [r for p in named for r in self.refs(p, False) if "$" not in r.path]
            refs = [r for r in map(self.local, refs) if r.bases]
            self.events.append(("upload", refs, False, False))

    def local(self, ref):
        """`ref` with only the base folders where it could name a local file."""
        self.tick()
        rooted, bases = re.match(r"[/\\~]|[A-Za-z]:", ref.path), []
        for b in ref.bases:
            full = self.resolve(ref.path, b or self.cwd) if b or rooted else "//"
            if not re.match(r"[/\\]{2}", full) and not os.path.isdir(full):
                bases.append(b)
        return ref._replace(bases=tuple(bases))

    def ps_assignment(self, seg, table):
        several = self.targets(seg) if seg.equals else None
        if several:
            return several
        words, glued = seg.words, 0
        if words and re.match(r"^(?:(?:\[[\w.\[\]]+\])?\$[\w:.\[\]]+|[\w-]+)\+?=", words[0]):
            left, _eq, right = words[0].partition("=")
            glued = 1 if right else 0
            words = [left.rstrip("+"), "+=" if left.endswith("+") else "="] + ([right] if right else []) + words[1:]
        for w in words:  # a parameter table: @{ InFile='f' } or $p.Add('InFile','f')
            if re.match(r"^infile[=,]", w, re.I):
                self.events.append(("upload", self.refs(self.expand(w[7:], True)), False, False))
        added = next((m for m in map(_PS_ADD.match, seg.raw) if m), None)
        items = self.added_items(seg) if added else None
        if items is not None:       # $list.Add('-d')
            self.arrays.setdefault(added.group(1).lower(), []).extend(items)
        elif added and seg.inner:
            text = "".join(self.expand(w, True) for s in seg.inner[0] for w in s.words)
            if text.lower().startswith("infile,"):
                self.events.append(("upload", self.refs(text[7:]), False, False))
            name = added.group(1).lower()
            if not _PS_NOT_BODY.match(text):
                self.set_ps(("table", name), text)
                if _worst(text) == _UNKNOWN:
                    self.vars[name] = _UNKNOWN
        loop = len(words) > 2 and words[1].lower() == "in" and words[0][:1] == "$"   # foreach ($x in ...)
        if len(words) < 2 or words[1] not in ("=", "+=") and not loop:
            return words
        if _PS_INFILE_KEY.match(words[0]):
            value = self.expand(words[2], True) if len(words) == 3 else _UNKNOWN
            self.events.append(("upload", self.refs(value), False, False))
        m, member = _PS_ASSIGN.match(words[0]), re.match(r"^\$(\w+)[.\[]", words[0])
        if not m and not member or _PS_NOT_BODY.match(words[0]) and member:
            return words[2:]
        if loop:
            items = self.ps_values(seg)
            value = self.each(items) if items else _OPAQUE
            self.vars[m.group(1).lower()] = self.guess(value) if any("\x00" in w for w in seg.raw) else value
            self.arrays.pop(m.group(1).lower(), None)
            seg.target = ("var", m.group(1).lower())
            return words[2:]
        seg.target = ("var", m.group(1).lower()) if m else ("table", member.group(1).lower())
        value, first = _OPAQUE, words[2].lower() if len(words) > 2 else ""
        if len(words) == 4 and first in ("get-item", "gi") and "$" not in self.expand(words[3], True):
            value = "$\x00-%s\x00" % self.expand(words[3], True)
        elif len(words) == 3 and seg.literal:
            value = self.expand(words[2], True)
        elif words[2:3] and words[2].lower() == "join-path":
            value = "/".join(self.expand(w, True) for w in words[3:] if not w.startswith("-"))
        elif words[2:3] and words[2].lower() in ("resolve-path", "convert-path") and len(words) == 4:
            value = self.expand(words[3], True)
        elif _UNKNOWN in self.expand("".join(words[2:]), True):
            value = _UNKNOWN
        add = words[1] == "+="
        name, opener = seg.target[1], seg.openers[int(table.group(1))] if table else ""
        if opener == "@{" and m:
            marks = _worst("".join(self.ps_mark(s) for s in seg.inner[int(table.group(1))]
                                   if s.words and not _PS_NOT_BODY.match(s.words[0])))
            if not (add or self.maybe):
                self.arrays[name] = []
            self.vars[name] = value
            self.set_ps(("table", name), marks)
            return words[2:]
        items = self.ps_items(seg, 0 if glued else len(seg.words) - len(words) + 2)
        if items is None:
            items = self.split_items(seg, glued)
            items = items and list(map(self.guess, items))
        if items is None and opener in ("@(", "("):
            inner = seg.inner[int(table.group(1))]
            lists = [self.ps_items(s, 0) or [self.expand(w, True) for w in s.words] for s in inner if s.words]
            if all(s.literal for s in inner if s.words) and (opener == "@(" or len(lists[0:1] and lists[0]) > 1):
                items = [a for part in lists for a in part]
            elif opener == "@(":
                items = [value]
        if items is not None and m:
            self.set_array(name, items, add)
            self.tables.discard(name)
            self.vars[name] = _worst("".join(items)) or ",".join(items)
        else:
            self.set_ps(seg.target, value, add)
        return words[2:]

    def added_items(self, seg):
        """The literal items `$list.Add('a')` or `.AddRange(@('a','b'))` adds; None for a key and its
        value, or anything that is not a literal."""
        live = [s for s in seg.inner[0] if s.words] if seg.inner else []
        if len(live) != 1 or live[0].parts:
            return None
        items = self.ps_values(live[0])
        return items if items and not any("$" in v for v in items) else None

    def split_items(self, seg, glued):
        """The items of `'-d @f'.Split(' ')` or `'-d @f' -split ' '`, else None. Any separator is
        taken to split on spaces and punctuation, so no item is overlooked."""
        raw = [seg.raw[0].partition("=")[2]] + seg.raw[1:] if glued else seg.raw[2:]
        m = _PS_SPLIT.match(raw[0]) if len(raw) == 1 else None
        if len(raw) > 1 and re.match(r"-[ci]?split$", raw[1], re.I):
            text = raw[0]
        elif len(raw) == 2 and raw[0].lower() == "-split":
            text = raw[1]
        elif m:
            text = m.group(1)
        else:
            return None
        text = self.expand(text, True)
        return re.split(r"[\s,;|]+", text) if "$" not in text else None

    def ps_mark(self, seg):
        """What a walked entry `key = value` of a table holds: text only when it is a literal."""
        if seg.literal and not seg.called:
            return _worst("".join(self.expand(w, True) for w in seg.words))
        return _OPAQUE if seg.seen else _UNKNOWN

    def ps_values(self, seg):
        """The values a segment yields when it is `'a','b'`, `$list` or an assignment of one of
        those; None when it is anything else."""
        words = seg.words
        if seg.head in ("get-item", "gi") and not seg.called and not seg.target and words:
            return self.item_values(seg)
        if not seg.literal or seg.called or not words:
            return None
        glued = _PS_GLUED.match(words[0])
        first = 0 if glued else 2 if len(words) > 2 and words[1].lower() in ("=", "+=", "in") else 0
        items = self.ps_items(seg, first)
        if items is None and len(words) == first + 1:
            word = words[first].partition("=")[2] if glued else words[first]
            whole = None if glued else _SUBST.fullmatch(seg.raw[first])
            if whole and seg.openers[int(whole.group(1))] in ("@(", "("):
                items = self.list_values(seg.inner[int(whole.group(1))])
                if items is not None:
                    return items
            m = _PS_WHOLE_VAR.match(word)
            name = m.group(1).lower() if m else None
            items = self.arrays[name] if name in self.arrays.keys() - self.tables else [self.expand(word, True)]
        return items

    def list_values(self, segs):
        """The values of `@(...)` when all of it is literal, else None."""
        out = []
        for seg in segs:
            items = self.ps_values(seg) if seg.words and not seg.target else None if seg.words else []
            if items is None:
                return None
            out.extend(items)
        return out or None

    def item_values(self, seg):
        """The files `Get-Item a,b` yields, else None."""
        out = []
        for k, w in enumerate(seg.words[1:], 1):
            if w.startswith("-") and w.lower() not in ("-path", "-literalpath"):
                return None
            if not w.startswith("-"):
                out.extend(self.expand(v, True) for v in seg.parts.get(k, [w]) if v)
        if not out or any("$" in v or "\x00" in v for v in out):
            return None
        return ["$\x00-%s\x00" % v for v in out]

    def ps_items(self, seg, first):
        """The items when the words from `first` on are a comma list of literals, else None."""
        rest = range(first, len(seg.words))
        if not seg.literal or not any(k in seg.parts for k in rest) or any(
                seg.words[k].startswith("-") and not seg.quoted[k] for k in rest):
            return None
        out = [w for k in rest for w in seg.parts.get(k, [seg.words[k]])]
        if not first and _PS_GLUED.match(out[0]):
            out[0] = out[0].partition("=")[2]
        return [self.expand(w, True) for w in out if w]

    def change_dir(self, args):
        target = next((a for a in args if not a.startswith("-")), None)
        if target is None:
            return
        if "$" in target or "`" in target:
            self.bases.append(None)
            return
        fixed = re.match(r"[/\\~]|[A-Za-z]:", target)
        for b in list(self.bases):
            new = os.path.normpath(self.resolve(target, b)) if b or fixed else None
            if new in self.bases:
                self.bases.remove(new)
            self.bases.append(new)
        if len(self.bases) > _MAX_BASES:
            raise ValueError("too many directory changes")

    # -- commands --
    def note_run(self, seg, words, ps):
        """Record a directory the command makes, or that it may have put files in one in a way the walk
        does not record. An archive of a directory made here is judged by the files copied into it,
        so only the plainest commands may have run before it."""
        head, args = seg.head, [w for w in words[1:] if not w.startswith("-")]
        flags = [w.lower() for w in words[1:] if w.startswith("-")]
        if head in ("mkdir", "md") and all(_PLAIN_FLAG.match(f) or f == "--parents" for f in flags):
            for a in args:
                self.made(a)
            return
        if head == "new-item" and flags == ["-itemtype"] and len(args) == 2 and args[0].lower() == "directory":
            self.made(args[1])
            return
        if head in _PLAIN_COPIES:
            plain = all(map(_PLAIN_FLAG.match, flags)) and not (
                any(not _PLAIN_PATH.match(a) or ps and ("*" in a or "?" in a) for a in args))
        elif head in ("tar", "zip", "compress-archive"):
            flag = _PLAIN_PACK[head]
            plain = all(flag.match(w) for w in words[1:] if w.startswith("-") and w != "-") and (
                head != "tar" or self.creates(words[1:]) and flag.match(words[1]) is not None)
        else:
            plain = head in _PLAIN_RUNS or not head and len(seg.equals) < 2 or (
                ps and seg.literal and not seg.called and not seg.equals)
        if not plain or ps and any(_PS_METHOD.search(w) for w in seg.raw):
            self.events.append(("ran",))

    @staticmethod
    def xargs(words, at, stdin):
        """(what xargs puts in the command's arguments, the -I placeholder it replaces or None)."""
        slot = next((w[2:] or (words[k + 1] if k + 1 < at else "") for k, w in enumerate(words[:at])
                     if w.startswith("-I")), None)
        return _UNKNOWN if stdin[0] and not stdin[1] else _OPAQUE, slot

    def upload(self, seg, words, at, stdin, ps):
        tool, args = _base(words[at]), words[at + 1:]
        if "xargs" in _before(words, at):   # stdin becomes arguments
            marker, slot = self.xargs(words, at, stdin)
            args = [a.replace(slot, marker) for a in args] if slot else args + [marker]
        if _LIST in args or tool in _WEB_CMDLETS and any(re.match(r"^@\w+$", a) for a in args):
            raise ValueError("upload arguments come from a list that cannot be resolved")
        refs, reads_stdin, piped = [], tool in _WEB_CMDLETS and stdin[0], False
        if "xargs" in _before(words, at) and "-a" in words[:at - 1]:
            self.read(words[words.index("-a") + 1])
        carries, body = any(self.dynamic(a, ps) for a in args), False
        if tool == "curl":
            for kind, value in _curl_options(args, ps):
                if kind == "output":
                    self.write(value, False)
                body = body or kind in _BODY_KINDS and self.dynamic(value, ps)
                if kind in _BODY_KINDS and _UNKNOWN in value:
                    raise ValueError("uploaded text is the output of another program")
                for path, required, config in _kind_files(kind, value):
                    if path == _PIPE and not config:
                        piped = True
                        continue
                    if path not in _STDIN:
                        refs.extend(self.refs(path, required, config))
                        continue
                    reads_stdin = True
                    if config:
                        if not seg.docs:
                            raise ValueError("a curl config is read from stdin")
                        for doc in seg.docs:
                            refs.extend(config_file_refs(self.docs[doc][0], tuple(self.bases)))
        if tool == "wget":
            for n, a in enumerate(args):
                name, eq, value = a.partition("=")
                if len(name) > 7 and any(f.startswith(name) for f in ("--post-file", "--body-file")):
                    if not eq:
                        value = args[n + 1] if n + 1 < len(args) else _UNKNOWN
                    if value == _PIPE:
                        piped = True
                    elif value in _STDIN:
                        reads_stdin = True
                    else:
                        refs.extend(self.refs(value))
                elif name in ("--post-data", "--body-data"):
                    body = body or self.dynamic(a + "".join(args[n + 1:n + 2]), ps)
                    if _UNKNOWN in a + "".join(args[n + 1:n + 2]):
                        raise ValueError("uploaded text is the output of another program")
        for n, a in enumerate(args):  # curl and wget are aliases of Invoke-WebRequest in PowerShell
            name, colon, value = a.partition(":")
            low = name.lower()
            if len(low) >= 5 and "-infile".startswith(low):
                if not colon or not value:
                    value = args[n + 1] if n + 1 < len(args) else _UNKNOWN
                refs.extend(self.refs(value))
            elif ps and low in ("-body", "-form"):  # an array given as $a is spread over several words
                end = next((k for k in range(n + 2, len(args)) if args[k].startswith("-")), len(args))
                if _worst(a + "".join(args[n + 1:end])) == _UNKNOWN:
                    raise ValueError("uploaded text is the output of another program")
        unseen_doc = self.unseen_string(seg, ps) or any(_UNKNOWN in self.expand(self.docs[d][0], ps) for d in seg.docs)
        if reads_stdin and (stdin[0] and not stdin[1] and not seg.docs and not seg.ins or unseen_doc):
            raise ValueError("uploaded stdin is the output of another program")
        if self.sourced and (reads_stdin or any("$" in a for a in args)):
            refs.extend(self.sourced)
        reads_stdin = reads_stdin or piped
        self.events.append(("upload", refs, carries or reads_stdin, body or reads_stdin))

    def reads(self, seg, words, stdin, ps):
        head, args = seg.head, words[1:]
        if ps and head != "new-object":
            args = [p for a in args for p in a.split(",") if p]     # -Path a,b
        if ps and head == "new-object" and len(args) > 1 and _FILE_TYPE.search(args[0]):
            self.read(args[1].split(",")[0])
        elif head in _CAT["ps" if ps else "posix"]:
            skip = False
            for a in args:
                if skip:
                    skip = False
                elif a.startswith("-") and len(a) > 1:
                    skip = ps and a.lower() in _PS_VALUE_FLAGS
                    if ps and re.match(r"-(?:path|literalpath):.", a, re.I):
                        self.read(a.partition(":")[2])
                elif a != "-":
                    self.read(a)
        elif head in _READERS or head == "compress-archive":
            self.reader_operands(head, args, not stdin[0] or stdin[1])

    def reader_operands(self, head, args, stdin_seen):
        """What a filter reads. An operand that must be a file but cannot be resolved is required
        (so it fails closed); anything else is scanned if it names an existing file."""
        flags, program = _VALUE_FLAGS.get(head, "").split(), head in _PROGRAM_FIRST
        tree = head in _ARCHIVERS or head in ("grep", "rg")
        outer = args
        archive, args = self.archive(head, args)
        if head == "zip":
            args = args[:next((k for k, a in enumerate(args) if a in ("-x", "-i")), len(args))]
        some = head == "zip" and ("-x" in outer or "-i" in outer) or any(a.startswith("--exclude") for a in outer)
        packs = archive or head == "zip" or head == "tar" and self.creates(args)
        bases, n = self.bases, 0
        moves = 0
        while n < len(args):
            self.tick()
            a = args[n]
            n += 1
            operand = True
            if head == "jq" and a in ("--arg", "--argjson"):
                n += 2
                continue
            if head == "jq" and a in ("--rawfile", "--slurpfile"):
                a = args[n + 1] if n + 1 < len(args) else ""
                n += 2
            elif head == "openssl":
                operand = n > 1 and args[n - 2] == "-in"
            elif head == "tar" and (a in ("-C", "--directory") or a.startswith("--directory=")):
                where = a.partition("=")[2] if "=" in a else args[n] if n < len(args) else ""
                n += "=" not in a
                moves += 1
                if moves > _MAX_BASES:
                    raise ValueError("too many directory changes")
                self.bases = [None] if "$" in where else [self.resolve(where, b) if b else None for b in self.bases]
                continue
            elif a.lower() in flags or a in flags:
                n += 1
                program = program and a not in ("-e", "-pattern")
                continue
            elif a.startswith("-"):
                continue
            elif head == "tar" and n == 1 and re.match(r"^[A-Za-z]+$", a):
                continue    # `tar czf`: the option bundle
            elif program:
                program = operand = False
            elif head == "tr":
                operand = False
            if a and (tree or a.strip("./")):
                unresolved = operand and "$" in a and not _EACH.search(a) and not _ITEM.match(a)
                self.read(a, required=("part" if some else "tree") if packs else unresolved)
        self.bases = bases
        if archive:
            self.write(archive, stdin_seen)
        if head in ("gzip", "bzip2", "xz"):
            for a in args:
                if not a.startswith("-"):
                    self.write(a + ".gz", True)

    @staticmethod
    def creates(args):
        """Does this tar command create an archive?"""
        return "--create" in args or any(
            re.match(r"^-?[A-Za-z]*c", a) for k, a in enumerate(args) if not k or a[:1] == "-" and a[:2] != "--")

    @staticmethod
    def archive(head, args):
        """(archive this command creates or None, the other arguments)."""
        if head == "zip":
            k = next((k for k, a in enumerate(args) if a == "-" or not a.startswith("-")), None)
        elif head == "compress-archive":
            low = [a.lower() for a in args]
            named = next((k + 1 for k, a in enumerate(low) if len(a) > 2 and "-destinationpath".startswith(a)), None)
            pos = [k for k, a in enumerate(args) if not a.startswith("-")]
            k = named if named is not None else pos[-1] if len(pos) > 1 else None
        elif head == "tar":
            bundle = [k for k, a in enumerate(args) if (not k or a.startswith("-")) and not a.startswith("--")
                      and (a.endswith("f") or not k and a[:1] != "-" and "f" in a)]
            k = bundle[0] + 1 if bundle and _Walk.creates(args) else None
        else:
            return None, args
        if k is None or k >= len(args) or args[k] == "-":
            return None, args
        return args[k], args[:k] + args[k + 1:]

    def runs(self, segs, n, words, stdin, dialect, depth):
        """Follow a command handed to another shell: an argument, a heredoc, a pipe, a script this
        same command wrote."""
        seg = segs[n]
        at = next((k for k, w in enumerate(words) if _base(w) in _RUNNERS), None)
        if seg.head in _NOT_RUN:
            return
        if at is None:      # ./script.sh, source script.sh
            k = 1 if seg.head in ("source", ".") or words[:1] == ["."] else 0
            if k < len(words) and not self.run_script(words, k, dialect, depth, stdin) and k:
                self.sourced.extend(r for r in self.refs(words[k], False) if r not in self.sourced)
                if len(self.sourced) > _MAX_BASES:
                    raise ValueError("too many sourced files")
            return
        runner = _base(words[at])
        inner = "ps" if runner in _PS_RUNNERS or (runner == "eval" and dialect == "ps") else "posix"
        if runner in _SHELLS and "-n" in words[at + 1:at + 2]:
            return          # a syntax check
        def uploads(text):      # it names a tool, or a function that was exported
            return MENTION.search(text) or inner == "posix" and self.funcs and any(
                w in self.funcs for w in re.findall(r"[\w-]+", text))
        extra = []
        if "xargs" in _before(words, at):       # stdin becomes arguments, or replaces the -I text
            marker, slot = self.xargs(words, at, stdin)
            if slot:
                words = words[:at + 1] + [w.replace(slot, marker) for w in words[at + 1:]]
            else:
                extra = [marker] * 10
        for k in range(at + 1, len(words)):
            if self.run_script(words, k, inner, depth, stdin):
                break
            if uploads(words[k]):
                given = words[k + 1:] + extra
                self.walk_with(given[1:], words[k], inner, depth, stdin, given[0] if given else None)
        if at:
            return
        texts = [self.docs[d][0] for d in seg.docs] + [self.expand(w) for w in seg.strings]
        if n and segs[n - 1].op == "|":      # echo '...' | bash
            texts += [" ".join(segs[n - 1].words[1:])] + [self.docs[d][0] for d in segs[n - 1].docs]
        s = next((k for k, w in enumerate(words) if k and re.match(r"-[a-z]*s$", w)), None)
        given = words[s + 1:] if s and runner in _SHELLS else []       # bash -s -- args
        for x in texts:
            if uploads(x):
                self.walk_with(given[given[:1] == ["--"]:], x, inner, depth, (False, True))

    def walk_with(self, args, text, dialect, depth, stdin, zero=None):
        """walk() with the positional parameters a new shell or a function sees."""
        outer, self.args, self.zero = (self.args, self.zero), args, zero
        self.walk(text, dialect, depth + 1, stdin)
        self.args, self.zero = outer

    def key(self, path):
        return _norm(self.resolve(path, self.bases[-1] or self.bases[0]))

    def run_script(self, words, k, dialect, depth, stdin):
        """Walk words[k] if it is a script this same command wrote."""
        if not self.scripts or "\x00" in words[k] or self.key(words[k]) not in self.scripts:
            return False
        self.walk_with(words[k + 1:], self.scripts[self.key(words[k])], dialect, depth, stdin)
        return True

    def redirects(self, seg, seen, ps):
        for w in seg.outs:
            path = self.expand(w, ps)
            self.write(path, seen)
            self.save_script(seg, path)

    def save_script(self, seg, path):
        if seg.docs and "\x00" not in path:
            self.scripts[self.key(path)] = "\n".join(self.docs[d][0] for d in seg.docs)

    def writes(self, seg, words, seen, known):
        """What the command writes besides its redirects. `seen`: the content is command text or
        comes from files recorded as read, so a later upload of it is judged by those."""
        head, args = seg.head, words[1:]
        pos = [w for w in args if not w.startswith("-")]
        if head in _COPIERS and pos:
            named = any(w.startswith("-") and len(w) > 3 for w in args)
            for w in pos[:-1]:
                self.read(w, required="$" in w)
                self.events.append(("copied", self.refs(w, "part")))
                self.write(pos[-1].rstrip("/\\") + "/" + re.split(r"[/\\]", w.rstrip("/\\"))[-1], not named, w)
                self.write(pos[-1], not named, w)
            for w in pos if named else pos[-1:]:
                self.write(w, not named)
        elif head in _CONTENT_WRITERS:
            for w in pos:
                self.write(w, seen)
                if head == "tee":
                    self.save_script(seg, w)
        elif head in ("7z", "7za", "7zz") and args[:1] in (["a"], ["u"]):
            for w in pos[1:2]:
                self.write(w, False)
                self.write(w + ".7z", False)
        elif head == "openssl" and "-out" in args[:-1]:
            self.write(args[args.index("-out") + 1], False)
        elif head == "dd":
            for w in args:
                if w.startswith("of="):
                    self.write(w[3:], False)
        elif not known:
            for k, w in enumerate(args):
                flag, eq, value = w.partition("=")
                if flag.lower() in _OUTPUT_FLAGS and (eq or k + 1 < len(args)):
                    self.write(value if eq else args[k + 1], False)


def upload_file_refs(cmd, cwd, powershell, resolve, tick=lambda: None):
    """[Ref] for every file `cmd` uploads. `resolve(path, base)` gives an absolute path; `tick()`
    may raise to stop a parse that runs too long. RAISES ValueError when the files cannot be
    determined."""
    if not MENTION.search(cmd):
        return []
    if any(c in cmd for c in "\x00\x01\x03"):
        raise ValueError("control characters in the command")
    # A shell tool that is not Bash runs PowerShell or cmd here, unless it was handed POSIX text.
    walk = error = None
    for dialect in (("ps", "posix") if powershell else ("posix",)):
        walk = _Walk(cwd, resolve, tick)
        walk.indirect = _PS_INDIRECT.search(cmd.replace("`", "")) is not None
        try:
            walk.walk(cmd, dialect)
            error = None
            break
        except LexError as e:
            error = e
            if _PS_ONLY.search(cmd):
                break
    if error:
        raise error
    return _uploaded(walk)


def _uploaded(walk):
    """The refs to scan: every file an upload names, and every file read where the content can
    still reach an upload (stdin, a variable, a file written from it)."""
    events, written = walk.events, {}
    def record(event):
        seen = event[2] and not any(written.get(k) is False for k in event[3])
        for key in event[1]:
            written[key] = seen and written.get(key, True)
            if not written[key]:
                unseen.add(key)

    def writer(ref):
        """None: not written by this command. False: from content the guard cannot see."""
        found = [written[k] for k in walk.keys(ref.path, ref.bases) if k in written] if written else []
        return all(found) if found else None
    unseen = set()          # the keys of `written` whose content the guard cannot see
    # Uploads after this event may send what a loop read from a program the guard cannot see.
    unseen_from = min([e[1] for e in events if e[0] == "unseen"] or [len(events)])
    last = -1               # the last upload that can carry content read earlier
    for n, event in enumerate(events):
        walk.tick()
        if event[0] == "write":
            record(event)
        elif event[0] == "upload" and (event[2] or any(writer(r) is not None for r in event[1])):
            last = n
    if last >= 0 and walk.ps_functions:
        last = len(events)  # a function body runs when it is called, not where it is written
    refs, made, ran, copied = [], set(), walk.unordered, []
    written.clear()
    unseen.clear()
    for n, event in enumerate(events):
        walk.tick()
        if event[0] == "write":
            record(event)
            continue
        if event[0] == "made":
            made.update(event[1])
        ran = ran or event[0] == "ran"
        if event[0] == "copied":
            copied.extend(ref._replace(written=writer(ref) is not None or any(
                k in made for k in walk.keys(ref.path, ref.bases))) for ref in event[1])
        if event[0] in ("unseen", "made", "ran", "copied"):
            continue
        if event[0] == "upload" and n >= unseen_from and (event[3] or any(writer(r) is not None for r in event[1])):
            raise ValueError("uploaded text is the output of another program")
        if event[0] == "read" and n > last or event[0] == "late" and last < 0:
            continue
        for ref in event[1]:
            if not ref.path or ref.path.lower() in _NO_CONTENT or ref.path in _STDIN[2:]:
                continue
            if "$" in ref.path or "\x00" in ref.path:
                if ref.required:
                    raise ValueError("a file reference is a shell expansion")
                continue
            from_text = writer(ref)
            if from_text is False and ref.required:
                raise ValueError("an uploaded file is written by the same command")
            if ref.required == "tree":
                walk.tick()
                keys = walk.keys(ref.path, ref.bases)
                if unseen and any(u.startswith(k.rstrip(os.sep) + os.sep) for k in keys for u in unseen):
                    raise ValueError("an archived directory holds a file written by the same command")
                if not from_text and not ran and any(k in made for k in keys):
                    from_text = True    # it holds what was copied into it, so all of that must be found
                    refs.extend(copied)
                    copied = []
            refs.append(ref._replace(written=bool(from_text)))
    return refs
