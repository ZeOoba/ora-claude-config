"""Regression: every hook's TEST-ONLY env seam is gated through hooks/lib/seam_gate.py.

For each seam, point it at a path OUTSIDE the temp dir (a throwaway dir under the user's
home, removed in a finally) and assert the hook's own bound gate ignores it, so the hook
uses its production default. Also asserts each hook binds the REAL seam_gate (not the
fail-closed fallback) and that no raw os.environ read of the seam name is left in source.
Run: python hooks/tests/test-hook-seam-gates.py
"""
import importlib.util
import io
import os
import re
import shutil
import sys
import tempfile
import uuid

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HOOKS, "lib"))
import seam_gate as ts  # noqa: E402

FAILS, PASSES = [], [0]


def check(name, ok):
    if ok:
        PASSES[0] += 1
    else:
        FAILS.append(name)


# file -> (path seams, list seams, [(value seam, companion)])
TABLE = {
    "lib/override_tokens.py": (["ORA_OVERRIDE_SESSIONS_DIR"], [], []),
    "config-write-guard.py": (["ORA_CONFIG_GUARD_ROOT", "ORA_CHIP_CLAIMS_LOG"], [], []),
    "lint-config-guard.py": (["ORA_LINT_CONFIG_GUARD_ROOT"], [], []),
    "mcp-delete-guard.py": (["ORA_MCP_DELETE_ALLOWLIST", "ORA_MCP_DELETE_LOG"], [], []),
    "eos-evidence-gate.py": (["EOS_SESSIONS_DIR"], [], []),
    "eos-gate-sentinel.py": (["EOS_SESSIONS_DIR"], [], []),
    "eos-plan-gate.py": (["EOS_SESSIONS_DIR"], [], []),
    "eos-plan-marker.py": (["EOS_SESSIONS_DIR"], [], []),
    "eos-review-gate.py": (["EOS_SESSIONS_DIR"], [], []),
    "eos-telemetry.py": (["EOS_SESSIONS_DIR", "EOS_TELEMETRY_DIR"], [], []),
    "engineering-router.py": (["EOS_SESSIONS_DIR"], [], []),
    "eos-claude-md-guard.py": (["EOS_CLAUDE_MD"], [], []),
    "memory-index-guard.py": (["ORA_MEMORY_INDEX"], [], []),
    "memory-nag-correction.py": (["ORA_MEMORY_INDEX"], [], []),
    "memory-orphan-link-guard.py": (["ORA_MEMORY_INDEX"], [], []),
    "rules-md-guard.py": (["ORA_RULES_MD"], [], []),
    "lib/claim_work.py": (["ORA_ACTIVE_WORK_DIR"], [], []),
    "lib/session_liveness.py": (["ORA_FLEET_SESSIONS_DIR", "ORA_FLEET_STATE"], [], []),
    "fleet-session-hook.py": (["ORA_FLEET_SESSIONS_DIR", "ORA_OBSIDIAN_OUT",
                              "ORA_OBSIDIAN_SESSIONS"], [], []),
    "lib/commit_provenance.py": (["COMMIT_PROVENANCE_SESSIONS_DIR"], [],
                                 [("COMMIT_PROVENANCE_TTL_H", "COMMIT_PROVENANCE_SESSIONS_DIR")]),
    "lib/guard_telemetry.py": (["ORA_GUARD_TELEMETRY_PATH"], [],
                               [("ORA_GUARD_TELEMETRY_MAX_BYTES", "ORA_GUARD_TELEMETRY_PATH")]),
    "shared-checkout-guard.py": (["SHARED_CHECKOUT_SESSIONS_DIR"], ["SHARED_CHECKOUT_REPOS"],
                                 [("SHARED_CHECKOUT_RECENT_WINDOW_S", "SHARED_CHECKOUT_SESSIONS_DIR"),
                                  ("CLAIM_RENEW_AFTER_MINUTES", "SHARED_CHECKOUT_SESSIONS_DIR")]),
    "commit-hygiene-guard.py": (["COMMIT_HYGIENE_SESSIONS_DIR"], [], []),
    "lib/session_kind.py": ([], ["ORA_SESSION_STORE_DIRS"], []),
    "pipe-mask-guard.py": ([], ["ORA_PIPEMASK_SETTINGS"], []),
    "worktree-isolation-guard.py": ([], ["WORKTREE_ISOLATION_SHARED_ROOTS"], []),
}
VALUES = {"COMMIT_PROVENANCE_TTL_H": "999", "ORA_GUARD_TELEMETRY_MAX_BYTES": "1",
          "SHARED_CHECKOUT_RECENT_WINDOW_S": "1", "CLAIM_RENEW_AFTER_MINUTES": "1"}

outside = os.path.join(os.path.expanduser("~"), "seamgate-" + uuid.uuid4().hex[:8])
os.makedirs(outside)
saved = dict(os.environ)
err_real = sys.stderr
try:
    assert not ts.under_temp(outside), "fixture must be outside temp"
    names = set()
    for p, l, v in TABLE.values():
        names.update(p, l, (a for a, _ in v))
    for n in names:
        os.environ[n] = VALUES.get(n, outside)
    sys.stderr = io.StringIO()
    mods = {}
    for rel in TABLE:
        path = os.path.join(HOOKS, rel)
        spec = importlib.util.spec_from_file_location("sg_" + re.sub(r"\W", "_", rel), path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        mods[rel] = m
    sys.stderr = err_real
    for rel, (paths, lists, vals) in TABLE.items():
        m, src = mods[rel], open(os.path.join(HOOKS, rel), encoding="utf-8").read()
        for n in paths:
            check(rel + " binds real seam_path", getattr(m._seam_path, "__module__", "") == "seam_gate")
            check(rel + " ignores outside " + n, m._seam_path(n) is None)
        for n in lists:
            check(rel + " binds real seam_path_list",
                  getattr(m._seam_path_list, "__module__", "") == "seam_gate")
            check(rel + " ignores outside " + n, m._seam_path_list(n) is None)
        for n, comp in vals:
            check(rel + " binds real seam_value", getattr(m._seam_value, "__module__", "") == "seam_gate")
            check(rel + " ignores " + n, m._seam_value(n, comp) is None)
        for n in paths + lists + [a for a, _ in vals]:
            check(rel + " no raw read of " + n,
                  not re.search(r'os\.environ\.get\(\s*"%s"' % n, src))
    # behaviour: the production default is used
    M = mods
    check("config root default", M["config-write-guard.py"].guard_root() == M["config-write-guard.py"].DEFAULT_ROOT)
    check("lint root default", M["lint-config-guard.py"].guard_root() == M["lint-config-guard.py"].DEFAULT_ROOT)
    check("override sessions default", M["lib/override_tokens.py"].sessions_root() == M["lib/override_tokens.py"].DEFAULT_SESSIONS_DIR)
    check("memory index default", M["memory-index-guard.py"].target_index() == M["memory-index-guard.py"].DEFAULT_MEMORY_INDEX)
    check("rules md default", M["rules-md-guard.py"].target_rules_md() == M["rules-md-guard.py"].DEFAULT_RULES_MD)
    check("eos sessions default", M["eos-review-gate.py"].sessions_dir() == M["eos-review-gate.py"].DEFAULT_SESSIONS_DIR)
    check("claims dir default", M["lib/claim_work.py"].CLAIMS_DIR.endswith("active-work"))
    check("fleet sessions default", M["fleet-session-hook.py"].SESSIONS_STATE_DIR.endswith("session-state.d"))
    check("obsidian out default", "BrainVault" in M["fleet-session-hook.py"].OUT
          and "BrainVault" in M["fleet-session-hook.py"].SESSIONS_DIR)
    cp = M["lib/commit_provenance.py"]
    check("provenance dir default", cp.sessions_dir() == cp.DEFAULT_SESSIONS_DIR)
    check("provenance ttl default", cp.ttl_h() == cp.DEFAULT_TTL_H)
    gt = M["lib/guard_telemetry.py"]
    check("telemetry path default", gt.log_path() == gt.DEFAULT_PATH)
    check("telemetry max default", gt.max_bytes() == gt.MAX_BYTES)
    sc = M["shared-checkout-guard.py"]
    check("shared repos default", sc.shared_repos() == sc.DEFAULT_REPOS)
    check("recent window default", sc._recent_window_s() == 5400.0)
    check("renew minutes default", sc._claim_renew_after_minutes() == 20.0)
    wi = M["worktree-isolation-guard.py"]
    check("worktree roots default", all(not r.startswith(os.path.normcase(outside)) for r in wi._shared_roots()))
    check("pipemask settings default", M["pipe-mask-guard.py"]._settings_files()[1] is False)
    sk = M["lib/session_kind.py"]
    check("session store dirs not seam", outside not in sk.store_dirs())
    sl = M["lib/session_liveness.py"]
    check("liveness ignores outside seams", sl.other_active_sessions("own") is not None)
    # workbook guard: the seam name is ADDED, never replaces the production names
    os.environ["ORA_WORKBOOK_GUARD_NAME"] = "stand-in-seam.xlsx"
    wb = importlib.util.spec_from_file_location("sg_wb", os.path.join(HOOKS, "workbook-write-guard.py"))
    wm = importlib.util.module_from_spec(wb)
    wb.loader.exec_module(wm)
    got = wm.workbook_names()
    check("workbook seam adds its name", "stand-in-seam.xlsx" in got)
    check("workbook seam keeps production names",
          all(n.lower() in got for n in wm.DEFAULT_WORKBOOK_NAMES))
finally:
    sys.stderr = err_real
    os.environ.clear()
    os.environ.update(saved)
    shutil.rmtree(outside, ignore_errors=True)

if FAILS:
    for f in FAILS:
        print("FAIL", f)
    sys.exit(1)
print("PASS %d checks" % PASSES[0])
