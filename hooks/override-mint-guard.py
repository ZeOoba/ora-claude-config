#!/usr/bin/env python3
"""Refuse override-token writes from scheduled/headless sessions -- PreToolUse (R-06).

override_tokens.py: a token "may be created ONLY after Gabriel's explicit in-turn
confirmation in a live session. Scheduled/headless sessions must NEVER self-create one."
Until R-06 that rule was prose. In a session lib/session_kind.py classifies as SCHEDULED,
this guard blocks any file-write or shell call (tools: see WIRING) whose path or command text
names hooks/sessions/<id>/overrides/. It covers EVERY tier's tokens, not only
allow-mcp-delete, and every session id (a scheduled session minting into an interactive
session's directory is blocked too).

WIRING: pretooluse-dispatcher.py GUARD_CHAIN (Edit/Write/MultiEdit) and BASH_GUARD_CHAIN
(Bash), plus one settings.json entry (wiring table row pre.override-mint-guard-egress-tools)
for PowerShell, NotebookEdit, the terminal panel, Desktop Commander writes, Filesystem-MCP
edit_file and Windows-MCP PowerShell / FileSystem. A tool missing from that matcher never
reaches this guard, whatever the code below can parse.

FAILS OPEN on every internal error and on unparseable input: it sits on the Edit/Write/
Bash path, where a fail-closed bug would brick sessions (confidentiality-guard already
refuses unparseable payloads on that path). It blocks only on a positive path match in a
positively-SCHEDULED session; UNKNOWN (plain CLI) is not blocked.

PATH MATCHING: text is normalised first (lower-case, slashes collapsed, '/./' removed), and
is matched both as written and with 'name/../' collapsed. A
hit is 'hooks/sessions' followed later by 'overrides' or the 8.3 alias 'overri~', or an
'overrides'/'overri~' token while the payload cwd is under hooks/sessions (covers a
persistent `cd` made in an earlier call).

HONEST LIMITS: a path split across `cd` / Join-Path, or a copy/move of a prepared directory
onto hooks/sessions/<id> (no 'overrides' in the destination), is not matched; nor is a name
broken up by quotes (hooks/'sessions'/...). Shell matching is on pre-expansion text (a
variable holding the path evades it), the limit config-write-guard.py states for its own Bash layer. Directory junction/
symlink aliasing of hooks/sessions or an overrides dir cannot be detected from text and
evades it. The backstop is on the consumption side: override_tokens.token_grants refuses every
tier's token in a session classified as scheduled/headless, whoever wrote it. Its own limits are
in that module (HONEST LIMITS a): git hooks and CLI wrappers take the session id and entrypoint
from the calling shell. Markers that never pass through token_grants (e.g. allow-foreign-commit,
the plan gate's `override`) have no such check, and do not live under overrides/ either.

SCOPE EXTENSION (R-06 Task 3 review). lib/session_kind.py documents residual (c): a
scheduled session with a shell could move/hide/rename its own session record dir, forge
store roots, or edit local_*.json, and so reclassify itself. So in a SCHEDULED session
(same rule as mcp-delete-guard.py: SCHEDULED, or UNKNOWN under a claude-desktop
entrypoint) this guard also exits 2 when (i) a file-write tool's path contains 'claude-code-sessions' (case-insensitive, either slash style), or (ii) a shell
command text contains 'claude-code-sessions', 'ORA_SESSION_STORE_DIRS',
'CLAUDE_CODE_ENTRYPOINT' or 'CLAUDE_CODE_HOST_SESSION_ID'. Interactive sessions are never affected. This is
detective-light: obfuscated names (env-var expansion, string concatenation, globbing)
evade a text match. session_kind's own fail-closed Desktop rule is the backstop.

Stdlib only. ASCII-only. Windows (`python`).
"""
import json
import os
import re
import sys

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HOOKS_DIR, "lib"))


def _norm(text):
    """Lower-case, backslashes to '/', runs of '/' collapsed, '/./' segments removed."""
    t = text.replace("\\", "/").lower()
    t = re.sub(r"/+", "/", t)
    while "/./" in t:
        t = t.replace("/./", "/")
    return t


def _has_overrides_token(t):
    return "overrides" in t or "overri~" in t


def _dotdot_names_override(t):
    """The same match with 'name/../' collapsed, at any depth and for any folder name. Each
    segment is judged when it is added, so a later '..' (even in another command on the same
    line) cannot erase a path already named. Linear."""
    if "/.." not in t:
        return False
    stack = []  # (segment, True once hooks/sessions has been named at or below this level)
    for seg in t.split("/"):
        if seg == ".." and stack and stack[-1][0] not in ("", ".."):
            stack.pop()
            continue
        under = bool(stack) and (stack[-1][1] or (
            stack[-1][0].endswith("hooks") and seg.startswith("sessions")))
        if under and _has_overrides_token(seg):
            return True
        stack.append((seg, under))
    return False


def names_override_path(text, cwd=None):
    """True when normalised text names hooks/sessions/<id>/overrides (or its 8.3 alias),
    directly, or relatively while the payload cwd is under hooks/sessions."""
    if not isinstance(text, str) or not text:
        return False
    t = _norm(text)
    i = t.find("hooks/sessions")
    if i != -1 and _has_overrides_token(t[i:]):
        return True
    if _dotdot_names_override(t):
        return True
    if isinstance(cwd, str) and cwd and "hooks/sessions" in _norm(cwd + "/"):
        return _has_overrides_token(t)
    return False


_SESSION_STORE_MARKERS = ("claude-code-sessions",)
_BASH_ONLY_MARKERS = ("ora_session_store_dirs", "claude_code_entrypoint",
                      "claude_code_host_session_id")


def names_session_store(text, bash=False):
    if not isinstance(text, str) or not text:
        return False
    t = text.replace("\\", "/").lower()
    if any(m in t for m in _SESSION_STORE_MARKERS):
        return True
    return bash and any(m in t for m in _BASH_ONLY_MARKERS)


# Every field a file tool may name a path in: Windows-MCP FileSystem copies and moves onto
# `destination`; the rest are the spellings the other guards also check (decoy defense).
_PATH_FIELDS = ("file_path", "path", "notebook_path", "output_path", "outputPath", "source",
                "src", "destination", "dest", "target", "new_path")


def file_call_hits(tcp, tool_input, cwd):
    """True when a file tool's path fields name a protected path. Raw text is checked for every
    field BEFORE any is resolved: resolving a path on a dead network host takes ~40 s."""
    if not isinstance(tool_input, dict):
        return False
    raws = [r for r in (tool_input.get(f) for f in _PATH_FIELDS) if isinstance(r, str) and r]

    def named(x):
        return names_override_path(x, cwd) or names_session_store(x)
    return any(named(r) for r in raws) or any(named(tcp.resolve_path(r)) for r in raws)


def _desktop_entrypoint():
    ep = os.environ.get("CLAUDE_CODE_ENTRYPOINT") or ""
    return ep.strip().lower().startswith("claude-desktop")


def _main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except Exception:
        sys.exit(0)
    if not isinstance(payload, dict):
        sys.exit(0)
    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    sid = payload.get("session_id")
    sid = sid if isinstance(sid, str) else ""
    cwd = payload.get("cwd")
    import tool_call_paths as tcp  # noqa: E402
    hit = False
    if tcp.is_git_shell_tool(tool_name):  # is_shell_tool plus Windows-MCP PowerShell
        sa = tcp.shell_analysis(tool_name, tool_input)
        texts = [sa.command] if sa else []
        if isinstance(tool_input, dict):
            texts.append(tool_input.get("command"))
        hit = any(names_override_path(x, cwd) or names_session_store(x, bash=True) for x in texts)
    else:
        hit = file_call_hits(tcp, tool_input, cwd)
    if not hit:
        sys.exit(0)
    import session_kind  # noqa: E402
    kind, _task_id, evidence = session_kind.classify(sid)
    if kind == session_kind.UNKNOWN and _desktop_entrypoint():
        kind = session_kind.SCHEDULED
        evidence = "desktop entrypoint, session kind unknown: fail closed (%s)" % evidence
    if kind != session_kind.SCHEDULED:
        sys.exit(0)
    sys.stderr.write(
        "BLOCKED (override-mint-guard): this %s call writes or names an override-token path "
        "(hooks/sessions/<id>/overrides/) or the Desktop session store "
        "(claude-code-sessions, ORA_SESSION_STORE_DIRS, CLAUDE_CODE_ENTRYPOINT, "
        "CLAUDE_CODE_HOST_SESSION_ID) in a "
        "scheduled/headless session (%s). Override "
        "tokens stand in for Gabriel's in-turn yes and may be created only in a live "
        "session. Stop and report what needed approval.\n" % (tool_name, evidence))
    sys.exit(2)


def main():
    try:
        _main()
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 -- dispatcher-chain guard: never brick a session
        sys.exit(0)


if __name__ == "__main__":
    main()
