#!/usr/bin/env python3
"""Warn-only PreToolUse hook on the Agent tool (audit finding R38-8 addendum).

Doctrine (CLAUDE.md Dispatch bullet): confidential/financial/governor code and
hard-tier review work never run below Opus 5.6, and `model` is ALWAYS pinned.
This hook WARNS when `subagent_type` is hard-tier and `model` is missing or
below Opus 5.6. It never blocks: exit 0, no permissionDecision, ever. The
warning is hookSpecificOutput.additionalContext (model-visible; systemMessage
is not).

model_ok(): True for the alias `opus` (the Agent tool's schema only accepts
aliases, which resolve to the newest Opus), claude-opus-N with N >= 6,
and claude-opus-5-M / 5.M with M >= 6 (floor raised from 5.5 on 2026-12-21; bare
claude-opus-5 and 5.5 now warn). A trailing [1m] and an -YYYYMMDD date suffix
are ignored. Everything else (fable and claude-fable-* included, sonnet, haiku,
older opus, unparseable, non-string, missing) is NOT ok. Fable was retired from
dispatch 2026-10-05 (Engineering OS spec, Model tier section), so a hard-tier
dispatch on it warns like any other non-Opus value.

TELEMETRY: each warning logs one record via hooks/lib/guard_telemetry.py
(chain "pre", exit_code 0). Its confidentiality contract allows no free text,
so the guard field encodes only constants from this file:
agent-model-tier-warn:<hard-tier type>:<missing|low>. Silent runs log nothing.

SAFETY INVARIANT: every path exits 0; any error prints nothing. Stdlib only.
ASCII-only. Windows (`python`).
"""
import json
import os
import re
import sys
import time

HARD_TIER = frozenset((
    "adversarial-reviewer", "security-auditor", "underwriting-checker",
    "psa-redline-checker", "site-qc-reviewer",
))
AGENT_TOOLS = frozenset(("Agent", "Task"))
GUARD = "agent-model-tier-warn"
_OPUS = re.compile(r"^claude-opus-(\d+)(?:[-.](\d{1,2})(?!\d))?(?:-\d{8})?$")


def model_ok(model):
    if not isinstance(model, str):
        return False
    m = re.sub(r"\[[^\]]*\]$", "", model.strip().lower())
    if m == "opus":
        return True
    g = _OPUS.match(m)
    if not g:
        return False
    major = int(g.group(1))
    if major >= 6:
        return True
    if major == 5:
        return g.group(2) is not None and int(g.group(2)) >= 6
    return False


def evaluate(payload):
    """(subagent_type, 'missing'|'low') when a warning is due, else None."""
    if not isinstance(payload, dict) or payload.get("tool_name") not in AGENT_TOOLS:
        return None
    ti = payload.get("tool_input")
    if not isinstance(ti, dict):
        return None
    sub = ti.get("subagent_type")
    if not isinstance(sub, str) or sub not in HARD_TIER:
        return None
    model = ti.get("model")
    if model_ok(model):
        return None
    missing = not (isinstance(model, str) and model.strip())
    return sub, ("missing" if missing else "low")


def message(sub, why):
    have = ("no `model` was pinned in the call (doctrine requires an explicit pin)"
            if why == "missing"
            else "the passed `model` is below Opus 5.6 or unrecognised")
    return ("MODEL-TIER WARNING (warn-only, call not blocked): `%s` is a hard-tier "
            "subagent and %s. Doctrine: hard-tier review and confidential/financial/"
            "governor work never runs below Opus 5.6 and `model` is always pinned "
            "explicitly. Re-dispatch with model `opus` (or claude-opus-5-6 where the "
            "schema allows it) if this result will be relied on." % (sub, have))


def _log(sub, why, sid, ms):
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
        import guard_telemetry as t
        t.flush([t.make_record("pre", "%s:%s:%s" % (GUARD, sub, why), "Agent", sid, 0,
                               ms, "inprocess")])
    except Exception:
        pass


def main():
    t0 = time.perf_counter()
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    hit = evaluate(payload)
    if hit is None:
        return
    sub, why = hit
    sid = payload.get("session_id") if isinstance(payload.get("session_id"), str) else ""
    sys.stdout.write(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "additionalContext": message(sub, why)}}))
    sys.stdout.flush()
    _log(sub, why, sid, (time.perf_counter() - t0) * 1000.0)


if __name__ == "__main__":
    try:
        main()
    except BaseException:  # noqa: BLE001 -- fail open, never block
        pass
    try:
        sys.stdout.flush()
    except BaseException:  # noqa: BLE001 -- closed stdout must not turn into exit 120
        pass
    os._exit(0)
