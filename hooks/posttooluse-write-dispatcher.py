#!/usr/bin/env python3
"""Run the PostToolUse Edit/Write-side hooks in ONE process instead of three
(automation audit finding R38-8).

WHAT IT REPLACES (separate settings.json PostToolUse entries):

  matcher Write|Edit|Skill       eos-plan-marker.py
  matcher <WRITES>               commit-provenance-recorder.py
  matcher <WRITES>               memory-nag-correction.py

with ONE synchronous entry whose matcher is the union (DISPATCHER_MATCHER).
Each hook keeps its OWN original matcher (POST_HOOKS) and runs only when that
matcher matches -- e.g. a Skill call runs eos-plan-marker only, never the
provenance recorder. hooks/tests/test-posttooluse-write-dispatcher.py proves
per-tool equivalence against the frozen current block.

NOT FOLDED: fleet-session-hook.py. It is registered `async` (its per-call
state/render work must not delay the tool call). Folding it into a synchronous
dispatcher would put that work on the critical path of every Edit/Write, so it
keeps its own async entry.

SEMANTICS are those of posttooluse-dispatcher.py, whose machinery this file
reuses (not copies): in-process execution with a per-hook subprocess fallback,
every hook runs regardless of the others, a missing/broken hook is skipped
(fail open), outputs merged into ONE JSON object, this process ALWAYS exits 0.
A hook's own exit code / stdout contract is unchanged: all three exit 0 and
only memory-nag-correction writes stdout (hookSpecificOutput.additionalContext).

ORDER: commit-provenance-recorder FIRST. It is half of a security guard
(commit-provenance-guard reads what it records), and hooks here run one after
another in this process with no in-process time limit, so a stall in a later
hook would starve any hook behind it. Before the fold each hook was its own
process. Residual: a hang in a LATER hook still blocks the ones behind it; the
harness timeout is the only bound.

ENCODING NOTE (behavior change, same as the Bash dispatcher's): in-process, a
hook's sys.stdin sees the payload decoded as UTF-8. As separate processes the
hooks that read sys.stdin.read() saw the Windows locale code page (cp1252), so
a non-ASCII path was recorded as mojibake (or dropped, for a byte undefined in
cp1252). The recorder now records the real path, so the commit-provenance guard
matches non-ASCII files it used to miss in the `git commit -- <pathspec>` form. A bare
`git commit` still reads `git diff --cached --name-only` without core.quotepath=false,
so git C-quotes such names and the guard still misses them (not changed here).

BROKEN BASE: if posttooluse-dispatcher.py cannot be imported, lacks a function
this file relies on, or has a PostHook whose constructor signature drifted,
each matching hook is run as its own subprocess (same matchers). The same
fallback runs if the base's main() raises or exits. This process exits 0 on
every path above. RESIDUAL (not detectable): a base that imports cleanly, passes
those checks, and whose main() then SWALLOWS an internal error (its own
`except Exception`) or silently does nothing runs no hooks and reports success.
test-posttooluse-write-dispatcher.py pins the real base's behaviour.
A BaseException that escapes the base's chain mid-run (e.g. KeyboardInterrupt in
one hook) triggers the fallback, which re-runs every matching hook, including
ones that already ran; all three current hooks are idempotent (the recorder
appends and its reader dedupes).

Stdlib only. ASCII-only. Windows (`python`).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_base():
    path = os.path.join(HOOKS_DIR, "posttooluse-dispatcher.py")
    spec = importlib.util.spec_from_file_location("_posttooluse_base", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    # Contract check: a base missing any piece this file relies on is "broken" -> the
    # caller falls back to per-hook subprocesses instead of running a half-working chain
    # (a base whose main() hits a NameError swallows it and runs NO hooks, silently).
    for need in ("PostHook", "matcher_matches", "main", "run_hook", "merge_outputs"):
        if not callable(getattr(mod, need, None)):
            raise ImportError("base dispatcher lacks " + need)
    probe = mod.PostHook("contract-probe", "Edit", "module")
    if (probe.name, probe.matcher, probe.kind) != ("contract-probe", "Edit", "module"):
        raise ImportError("base PostHook positional order drifted")  # silent-no-op guard
    return mod


try:
    _base = _load_base()
except BaseException:  # noqa: BLE001 -- a broken base must not abort this process
    _base = None


class PostHook(object):
    """Fallback shape when the base module is unavailable."""

    def __init__(self, name, matcher, kind, prefilter=None):
        self.name, self.matcher, self.kind, self.prefilter = name, matcher, kind, prefilter


if _base is not None:
    PostHook = getattr(_base, "PostHook", PostHook)

_PLAIN = re.compile(r"^[A-Za-z0-9_\-, |]*$")


def matcher_matches(matcher, tool_name):
    base_mm = getattr(_base, "matcher_matches", None)
    if callable(base_mm):
        return base_mm(matcher, tool_name)
    if not isinstance(tool_name, str):
        return False
    if matcher in ("", "*"):
        return True
    if _PLAIN.match(matcher):
        return tool_name in [p.strip() for p in re.split(r"[|,]", matcher) if p.strip()]
    try:
        return re.search(matcher, tool_name) is not None
    except re.error:
        return False


_DC = ("mcp__Desktop_Commander__write_file|mcp__Desktop_Commander__edit_block|"
       "mcp__plugin_desktop-commander_desktop-commander__write_file|"
       "mcp__plugin_desktop-commander_desktop-commander__edit_block")
_WRITES = "Edit|Write|MultiEdit|" + _DC

# ORDER: see the module docstring (recorder first, deliberately).
POST_HOOKS = (
    PostHook("commit-provenance-recorder", _WRITES, "module"),
    PostHook("memory-nag-correction", _WRITES, "module"),
    PostHook("eos-plan-marker", "Write|Edit|Skill", "module"),
)

# Union of the matchers above (plain name list => exact-name match).
DISPATCHER_MATCHER = "Write|Edit|Skill|MultiEdit|" + _DC


def _fallback_main(raw=None):
    """Base dispatcher unavailable: one subprocess per matching hook. Never raises."""
    try:
        if raw is None:
            raw = sys.stdin.buffer.read()
        tool = json.loads(raw.decode("utf-8", "replace")).get("tool_name")
    except Exception:  # noqa: BLE001
        return 0
    for h in POST_HOOKS:
        if not matcher_matches(h.matcher, tool):
            continue
        try:
            r = subprocess.run([sys.executable, os.path.join(HOOKS_DIR, h.name + ".py")],
                               input=raw, capture_output=True, timeout=60)
            if r.stdout.strip():
                sys.stdout.write(r.stdout.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            pass
    return 0


def main():
    if _base is None or not callable(getattr(_base, "main", None)):
        return _fallback_main()
    try:
        raw = sys.stdin.buffer.read()
    except Exception:  # noqa: BLE001
        return 0
    import io
    real_in = sys.stdin
    try:
        sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace")
        _base.POST_HOOKS = POST_HOOKS
        return _base.main()
    except BaseException:  # noqa: BLE001 -- base main raised/exited: run hooks ourselves
        sys.stdin = real_in
        return _fallback_main(raw)
    finally:
        sys.stdin = real_in


if __name__ == "__main__":
    try:
        main()
    except BaseException:  # noqa: BLE001
        pass
    sys.exit(0)
