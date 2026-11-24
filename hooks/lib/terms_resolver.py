"""Where the confidential-terms roster lives, shared by the two Invariant 3 gates.

hooks/confidentiality-guard.py (PreToolUse egress guard) and hooks/git-prepush-confidential-scan.py
(pre-push scan) each resolve hooks/confidential-terms.json, falling back to the MAIN worktree's copy
from a linked worktree (the roster is gitignored, so `git worktree add` never checks it out). The
two used to carry byte-identical copy-pasted bodies of these functions ("mirrors" / "change them
together"), so a one-sided fix would have made the two gates resolve the roster differently
(audit 2026-11-23 #10, dup-confidential-terms-loader-two-gates). They now call this module and keep
only their own policy (raise vs None) in their load_terms().

Both functions return None on ANY failure; callers treat None as "no fallback", which leaves a
missing local roster unreadable -> their fail-closed path. Stdlib only. ASCII-only.
"""
import os
import subprocess


def git_common_dir(start_dir, env=None):
    """Absolute path to the repo's shared .git dir (same for every worktree of
    the same repo), or None on any failure -- not a git repo, git missing, etc.
    `env` is for tests only (a scrubbed environment so a GIT_COMMON_DIR leaked by an outer
    pre-push run cannot redirect it); the gates pass None, i.e. the inherited environment."""
    try:
        p = subprocess.run(
            ["git", "-C", start_dir, "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, timeout=5, env=env,
        )
    except Exception:
        return None
    if p.returncode != 0:
        return None
    out = p.stdout.strip()
    if not out:
        return None
    if not os.path.isabs(out):
        out = os.path.normpath(os.path.join(start_dir, out))
    return out


def main_worktree_terms_file(hook_dir, terms_file, env=None):
    """confidential-terms.json in the MAIN worktree of the repo holding `hook_dir`, or None when it
    cannot be resolved or is the same file as `terms_file` (already tried). Assumes the roster lives
    at <repo-root>/hooks/confidential-terms.json -- the same layout both gates' TERMS_FILE uses.
    `env`: tests only (see git_common_dir)."""
    common_dir = git_common_dir(hook_dir, env)
    if common_dir is None:
        return None
    candidate = os.path.join(os.path.dirname(common_dir), "hooks", "confidential-terms.json")
    if os.path.normcase(os.path.abspath(candidate)) == os.path.normcase(os.path.abspath(terms_file)):
        return None  # already the file we just tried
    return candidate
