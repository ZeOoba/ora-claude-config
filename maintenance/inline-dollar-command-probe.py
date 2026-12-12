#!/usr/bin/env python3
"""inline-dollar-command-probe.py — flag scheduled-task SKILL.md run lines that break at a shell boundary.

Founding incident (2026-12-10, event_log 2026-12-11): ora-cc-snapshot-refresh's spec said to run a
PowerShell one-liner that set an env var, ran `npm run extract`, then exited with $LASTEXITCODE.
That line is only correct typed straight into a PowerShell prompt. The session passed it through
Desktop Commander's `powershell.exe -Command "..."`; the OUTER shell expanded every dollar token
first, so the env var was never set and the exit code was lost. The same line run through the Bash
tool breaks the same way. Fix pattern: put the commands in a .ps1 and invoke it with -File
(see scheduled-tasks/_shared/run-snapshot-script.ps1).

Scans code spans, fenced blocks AND plain lines (17 CC tasks write run lines as plain indented text)
of every task SKILL.md for:
  ENV_ASSIGN         $env:NAME = / += / -= (any case, ${env:NAME} too)
  EXIT_LASTEXITCODE  exit $LASTEXITCODE, exit($LASTEXITCODE), exit ${LASTEXITCODE}
  LASTEXITCODE_READ  $LASTEXITCODE used as a value in code: after ( + = , or a -ne/-eq-style
                     operator, or before ) or such an operator. A bare `$LASTEXITCODE` mention is prose.
  NESTED_COMMAND     powershell/pwsh ... -Command|-c "...$..." within ONE command (stops at ; | &)
Deliberately NOT flagged: prose mentions, script-body fragments like $wb.Close($success), bash $(...),
single-quoted -Command, -File calls, $env:X -eq comparisons.
Skipped: YAML frontmatter; a section whose heading STARTS with "Changelog" or "Description history"
(it ends at the first heading that is not a version/date/changelog heading, a STEP-N line, or a ---
rule — the doctrine guard has a Description-history heading above its whole STEP body).

Fleets: CC/MCP (~/.claude/scheduled-tasks) -> [ACTION]; LAMS/Cowork (OneDrive .../Claude/Scheduled)
-> [info] only, including LAMS files it could not read, because that fleet is deliberately dark
(Gabriel ruling 2026-10-30). Folders starting with `_` are skipped. Reviewed findings can be
acknowledged in maintenance/_shared/inline-dollar-command-acknowledged.json (Gabriel adds entries,
each an object {task_id, kind, match, acknowledged, reason}).

Exit: 0 clean · 1 at least one [ACTION] · 2 could not look (CC root missing, zero CC files read, an
unreadable or unclosed-frontmatter CC SKILL.md, a bad ack file, or any unexpected error).
Report-only: never edits a task.
"""
import datetime
import json
import os
import re
import sys
from dataclasses import dataclass, field

HOME = os.path.expanduser("~")
CC_ROOT = os.path.join(HOME, ".claude", "scheduled-tasks")
LAMS_ROOT = os.path.join(HOME, "OneDrive - Oxford Capital Partners", "Documents", "Claude", "Scheduled")
ACK_PATH = os.path.join(HOME, ".claude", "maintenance", "_shared", "inline-dollar-command-acknowledged.json")
LOG_PATH = os.path.join(HOME, ".claude", "maintenance", "_state", "inline-dollar-command.log")

_OP = r"-(?:ne|eq|gt|lt|ge|le)\b"
_LEC = r"\$\{?LASTEXITCODE\}?"
RX_ENV = re.compile(r"\$\{?env:[A-Za-z_][A-Za-z0-9_]*\}?\s*[+\-]?=(?!=)", re.I)
RX_EXIT = re.compile(r"\bexit\s*\(?\s*\$\{?LASTEXITCODE\b", re.I)
RX_READ = re.compile(r"(?:[(+=,]|" + _OP + r")\s*" + _LEC + r"|" + _LEC + r"\s*(?:\)|" + _OP + r")", re.I)
RX_NESTED = re.compile(
    r"\b(?:powershell|pwsh)(?:\.exe)?\b[^;|&\n]*?\s-(?:Command|c)\s+\"(?:\\.|`.|\"\"|[^\"\\`])*?\$", re.I)

SPAN_RE = re.compile(r"`([^`\n]+)`")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s*(.*)$")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
SKIP_HEAD_RE = re.compile(r"^(?:changelog|description history)\b", re.I)
KEEP_SKIP_HEAD_RE = re.compile(r"^(?:v\d|\d{4}-\d{2}|changelog|description history)", re.I)
STEP_LINE_RE = re.compile(r"^\s*(?:\*\*)?STEP\s+\d")
RULE_RE = re.compile(r"^\s*-{3,}\s*$")


@dataclass
class Finding:
    line: int
    kind: str
    match: str
    task: str = ""
    fleet: str = ""


@dataclass
class FleetResult:
    action: list = field(default_factory=list)
    info: list = field(default_factory=list)
    acked: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    lams_unverifiable: list = field(default_factory=list)
    scanned_cc: int = 0
    scanned_lams: int = 0

    @property
    def exit_code(self):
        if self.errors:
            return 2
        return 1 if self.action else 0


def _kinds(text):
    out = []
    if RX_ENV.search(text):
        out.append("ENV_ASSIGN")
    if RX_EXIT.search(text):
        out.append("EXIT_LASTEXITCODE")
    elif RX_READ.search(text):
        out.append("LASTEXITCODE_READ")
    if RX_NESTED.search(text):
        out.append("NESTED_COMMAND")
    return out


def scan_text(text):
    """Return findings. Raises ValueError if the frontmatter never closes (could not parse)."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        close = next((j for j in range(1, len(lines)) if lines[j].strip() == "---"), None)
        if close is None:
            raise ValueError("frontmatter opened with --- but never closed")
        start = close + 1

    findings = []
    fence = None  # (char, length) while inside a fence
    skipping = False
    for idx in range(start, len(lines)):
        raw = lines[idx]
        lineno = idx + 1
        fm = FENCE_RE.match(raw)
        if fence is None and fm:
            fence = (fm.group(1)[0], len(fm.group(1)))
            continue
        if fence is not None and fm and fm.group(1)[0] == fence[0] and len(fm.group(1)) >= fence[1] \
                and raw.strip() == raw.strip()[0] * len(raw.strip()):
            fence = None
            continue
        if fence is None:
            h = HEADING_RE.match(raw)
            if h and h.group(2).strip():
                title = h.group(2).strip()
                if SKIP_HEAD_RE.match(title):
                    skipping = True
                elif skipping and not KEEP_SKIP_HEAD_RE.match(title):
                    skipping = False
                continue
            if skipping and (STEP_LINE_RE.match(raw) or RULE_RE.match(raw)):
                skipping = False
        if skipping:
            continue
        if fence is not None:
            candidates = [raw]
        else:
            candidates = SPAN_RE.findall(raw) + [SPAN_RE.sub(" ", raw)]
        seen = set()
        for cand in candidates:
            for kind in _kinds(cand):
                key = (kind, cand.strip())
                if key in seen:
                    continue
                seen.add(key)
                findings.append(Finding(line=lineno, kind=kind, match=cand.strip()))
    return findings


def _load_ack(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if not isinstance(data, list) or not all(isinstance(a, dict) for a in data):
        raise ValueError("ack file must be a JSON list of objects")
    return data


def _task_dirs(root):
    for name in sorted(os.listdir(root)):
        if name.startswith("_"):
            continue
        p = os.path.join(root, name, "SKILL.md")
        if os.path.exists(p):
            yield name, p


def scan_fleets(cc_root, lams_root, ack_path):
    res = FleetResult()
    try:
        ack = _load_ack(ack_path)
    except Exception as e:  # a bad ack file means we cannot decide what is acknowledged
        res.errors.append(f"ack file unreadable: {ack_path}: {e}")
        return res
    ack_keys = {(a.get("task_id"), a.get("kind"), a.get("match")) for a in ack}

    if not os.path.isdir(cc_root):
        res.errors.append(f"CC root missing: {cc_root}")
        return res
    fleets = [("cc", cc_root)]
    if os.path.isdir(lams_root):
        fleets.append(("lams", lams_root))

    for fleet, root in fleets:
        for task, path in _task_dirs(root):
            try:
                with open(path, encoding="utf-8-sig") as fh:
                    found = scan_text(fh.read())
            except Exception as e:
                msg = f"{path}: {type(e).__name__}: {e}"
                (res.errors if fleet == "cc" else res.lams_unverifiable).append(msg)
                continue
            if fleet == "cc":
                res.scanned_cc += 1
            else:
                res.scanned_lams += 1
            for f in found:
                f.task, f.fleet = task, fleet
                if (task, f.kind, f.match) in ack_keys:
                    res.acked.append(f)
                elif fleet == "cc":
                    res.action.append(f)
                else:
                    res.info.append(f)
    if res.scanned_cc == 0:
        res.errors.append(f"zero CC task files read under {cc_root}")
    return res


def _run():
    res = scan_fleets(CC_ROOT, LAMS_ROOT, ACK_PATH)
    for f in res.action:
        print(f"[ACTION] INLINE_DOLLAR {f.task} L{f.line} {f.kind}: {f.match}")
    for f in res.info:
        print(f"[info] INLINE_DOLLAR (lams, fleet dark) {f.task} L{f.line} {f.kind}: {f.match}")
    for m in res.lams_unverifiable:
        print(f"[info] could not read (lams, fleet dark): {m}")
    for f in res.acked:
        print(f"[ack] {f.task} L{f.line} {f.kind}")
    for e in res.errors:
        print(f"[unverifiable] {e}")
    if res.action:
        print("FIX: move the commands into a .ps1 and invoke it with -File (pattern: "
              "scheduled-tasks/_shared/run-snapshot-script.ps1), or acknowledge in "
              "maintenance/_shared/inline-dollar-command-acknowledged.json with a dated reason.")
    summary = (f"cc_scanned={res.scanned_cc} lams_scanned={res.scanned_lams} action={len(res.action)} "
               f"info={len(res.info)} lams_unreadable={len(res.lams_unverifiable)} acked={len(res.acked)} "
               f"errors={len(res.errors)} exit={res.exit_code}")
    print(summary)
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write(f"{datetime.datetime.now().isoformat(timespec='seconds')} {summary}\n")
    return res.exit_code


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        return _run()
    except Exception as e:  # never let a crash read as exit 1 (ACTION) or 0 (clean)
        print(f"[unverifiable] probe crashed: {type(e).__name__}: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
