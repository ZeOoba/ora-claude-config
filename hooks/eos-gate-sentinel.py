"""Engineering OS gate sentinel -- PostToolUse hook for Bash.

When a test/gate command runs, drop a `gate-green` marker in the session dir
so the evidence gate knows a gate was exercised this session.

SAFETY INVARIANT: wrapped in try/except. On ANY error, prints nothing and
exits 0. Fail open.

Stdlib only. ASCII-only. Windows (`python`).
"""

import json
import os
import re
import sys

DEFAULT_SESSIONS_DIR = "C:/Users/Owner/.claude/hooks/sessions"

TEST_RE = re.compile(
    r"pytest|vitest|npm test|npm run gate|go test|cargo test|\btest-",
    re.IGNORECASE,
)


try:
    import os as _os, sys as _sys
    _lib = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "lib")
    if _lib not in _sys.path:
        _sys.path.insert(0, _lib)
    from seam_gate import seam_path as _seam_path
except Exception:  # noqa: BLE001 -- fail CLOSED: a broken lib ignores the seam
    def _seam_path(name, environ=None):
        return None


def main():
    raw = sys.stdin.read()
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return

    session_id = payload.get("session_id")
    tool_input = payload.get("tool_input") or {}
    command = tool_input.get("command")
    if not isinstance(session_id, str) or not session_id:
        return
    if not isinstance(command, str) or not command:
        return

    if not TEST_RE.search(command):
        return

    sessions_dir = _seam_path("EOS_SESSIONS_DIR") or DEFAULT_SESSIONS_DIR
    sess_dir = os.path.join(sessions_dir, session_id)
    os.makedirs(sess_dir, exist_ok=True)
    with open(os.path.join(sess_dir, "gate-green"), "w", encoding="ascii") as fh:
        fh.write("")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
