"""Standalone test: confidentiality-guard's CONFIDENTIAL_TERMS_FILE_OVERRIDE can no longer
open the guard (security audit 2026-12-18, HIGH).

Before: `setx CONFIDENTIAL_TERMS_FILE_OVERRIDE <file with an empty roster>` made every later
session load that empty roster -> every confidential term sailed through, no warning.

Now, two independent properties (each tested here against a COPY of the guard whose "live"
roster is a fixture, so the real roster is never read or touched):
  A. The override is honoured only under the temp dir (hooks/lib/seam_gate.py). Anywhere else
     it is ignored with a stderr warning and the live roster is used.
  B. Even when honoured, the override can only ADD terms: every ACTIVE deal of the live roster
     is still enforced. An empty override roster therefore blocks exactly what the live one does.
  C. Fail closed: honoured override + a CORRUPT live roster blocks; honoured override + an
     ABSENT live roster (CI, no gitignored roster) uses the override alone.

Run: python hooks/tests/test-confidentiality-seam-gate.py
"""
import datetime
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import shutil
import subprocess
import sys
import tempfile

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []
PASSES = [0]
LIVE_TERM = "Quillfeather Synthetic Plaza"     # fixture "live" roster term -- not a real deal
OVR_TERM = "Marrowind Synthetic Holdings"      # fixture override roster term -- not a real deal
OUTLOOK = "mcp__composio-ora__OUTLOOK_SEND_EMAIL"


def roster(term=None):
    d = {"_meta": {"purpose": "fixture -- no real deal data",
                   "roster_last_verified": datetime.date.today().isoformat()}}
    if term:
        d["fixture_deal"] = {"active": True, "label": "Fixture deal (not real)",
                             "always": [term], "context": [], "context_requires_any": []}
    return d


def make_guard_copy(live):
    """Copy confidentiality-guard.py + lib/ into a fresh dir; write its live roster.
    `live` is a dict, the string 'corrupt', or None (no roster file)."""
    d = tempfile.mkdtemp(prefix="cg-seamgate-")
    shutil.copy2(os.path.join(HOOKS, "confidentiality-guard.py"), d)
    shutil.copytree(os.path.join(HOOKS, "lib"), os.path.join(d, "lib"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    path = os.path.join(d, "confidential-terms.json")
    if live == "corrupt":
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json")
    elif live is not None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(live, f)
    return d


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


def run(guard_dir, override, text, extra=None, driver=None):
    env = dict(os.environ)
    env.update(extra or {})
    env.pop("CONFIDENTIAL_TERMS_FILE_OVERRIDE", None)
    if override is not None:
        env["CONFIDENTIAL_TERMS_FILE_OVERRIDE"] = override
    payload = {"tool_name": OUTLOOK, "session_id": "seamgate-test",
               "tool_input": {"subject": "Update", "body": "FYI: " + text,
                              "toRecipients": "someone@example.invalid"}}
    r = subprocess.run([sys.executable] + ([driver] if driver else []) + [os.path.join(guard_dir, "confidentiality-guard.py")],
                       input=json.dumps(payload).encode("utf-8"), capture_output=True,
                       timeout=120, env=env, cwd=guard_dir)
    return r.returncode, r.stderr.decode("utf-8", "replace")


def expect(label, want_rc, got, need_in_err=None):
    rc, err = got
    ok = rc == want_rc and (need_in_err is None or need_in_err in err)
    if ok:
        PASSES[0] += 1
    else:
        FAILS.append("%s: want rc=%s%s, got rc=%s err=%s" % (
            label, want_rc, (" with %r in stderr" % need_in_err) if need_in_err else "",
            rc, err.strip()[-300:]))


def main():
    tmp = tempfile.mkdtemp(prefix="cg-seamgate-fx-")
    empty_in_temp = write_json(os.path.join(tmp, "empty.json"), roster())
    ovr_in_temp = write_json(os.path.join(tmp, "ovr.json"), roster(OVR_TERM))
    # An override OUTSIDE the temp dir: under the user's home, in a throwaway dir we own.
    outside_dir = os.path.join(os.path.expanduser("~"), ".ora-seamgate-test-%d" % os.getpid())
    empty_outside = write_json(os.path.join(outside_dir, "empty.json"), roster())
    ovr_outside = write_json(os.path.join(outside_dir, "ovr.json"), roster(OVR_TERM))
    try:
        g = make_guard_copy(roster(LIVE_TERM))
        # baseline: no override -> live roster enforced
        expect("baseline live term blocks", 2, run(g, None, LIVE_TERM))
        expect("baseline clean text allowed", 0, run(g, None, "nothing to see"))

        # THE AUDIT ATTACK: empty roster outside temp -> ignored, live still enforced, warned
        expect("A: empty override outside temp is ignored (live term blocks)", 2,
               run(g, empty_outside, LIVE_TERM))
        expect("A: rejection is announced", 2, run(g, empty_outside, LIVE_TERM),
               "CONFIDENTIAL_TERMS_FILE_OVERRIDE")
        expect("A: override outside temp adds nothing", 0, run(g, ovr_outside, OVR_TERM))
        expect("A: relative override ignored", 2, run(g, "empty.json", LIVE_TERM))
        expect("A: empty-string override ignored", 2, run(g, "", LIVE_TERM))

        # B: honoured override only ADDS
        expect("B: empty override in temp still enforces live", 2, run(g, empty_in_temp, LIVE_TERM))
        expect("B: override term enforced", 2, run(g, ovr_in_temp, OVR_TERM))
        expect("B: override + live both enforced", 2, run(g, ovr_in_temp, LIVE_TERM))
        expect("B: clean text still allowed", 0, run(g, ovr_in_temp, "nothing to see"))

        # B': an INACTIVE live deal is not resurrected by the union
        inactive = roster(LIVE_TERM)
        inactive["fixture_deal"]["active"] = False
        g2 = make_guard_copy(inactive)
        expect("B': inactive live deal stays inactive", 0, run(g2, empty_in_temp, LIVE_TERM))

        # C: fail closed on a corrupt live roster, override alone when it is absent
        g3 = make_guard_copy("corrupt")
        expect("C: corrupt live roster + honoured override blocks", 2,
               run(g3, ovr_in_temp, "nothing to see"))
        g4 = make_guard_copy(None)
        expect("C: absent live roster -> override alone enforced", 2, run(g4, ovr_in_temp, OVR_TERM))
        expect("C: absent live roster -> clean text allowed", 0, run(g4, ovr_in_temp, "nothing"))
        # a missing override file still fails closed (unchanged contract)
        expect("C: missing override file blocks", 2,
               run(g, os.path.join(tmp, "nope.json"), "nothing to see"))

        # D: "absent" must be proven (review C5). A linked worktree whose roster exists only in
        # the main checkout; the override is an EMPTY roster inside temp.
        main_co = make_guard_copy(None)
        repo = tempfile.mkdtemp(prefix="cg-seamgate-repo-")
        shutil.move(main_co, os.path.join(repo, "hooks"))
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
               "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + tmp]
        for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
            subprocess.run(git + a, check=True, capture_output=True)
        wt = os.path.join(tempfile.mkdtemp(prefix="cg-seamgate-wt-"), "wt")
        subprocess.run(git + ["worktree", "add", "-q", wt], check=True, capture_output=True)
        wh = os.path.join(wt, "hooks")
        live_main = write_json(os.path.join(repo, "hooks", "confidential-terms.json"),
                               roster(LIVE_TERM))
        expect("D: worktree, roster in main checkout", 2, run(wh, empty_in_temp, LIVE_TERM))
        expect("D: GIT_DIR cannot misdirect the lookup", 2,
               run(wh, empty_in_temp, LIVE_TERM, {"GIT_DIR": os.path.join(tmp, "bogus")}))
        expect("D: git not on PATH fails closed", 2,
               run(wh, empty_in_temp, LIVE_TERM, {"PATH": tmp, "Path": tmp}))
        os.remove(live_main)
        expect("D: proven absent in both -> override alone", 0, run(wh, empty_in_temp, "nothing"))
        with open(os.path.join(wh, "confidential-terms.json"), "w", encoding="utf-8") as f:
            f.write("{not json")
        expect("D: corrupt worktree copy, none in main, fails closed", 2,
               run(wh, empty_in_temp, LIVE_TERM))

        # E: the inline fallback (seam_gate missing) applies the same gate (review C9)
        g5 = make_guard_copy(roster(LIVE_TERM))
        os.remove(os.path.join(g5, "lib", "seam_gate.py"))
        expect("E: fallback ignores an override outside temp", 0, run(g5, ovr_outside, OVR_TERM))
        expect("E: fallback still enforces the live roster", 2, run(g5, empty_outside, LIVE_TERM))
        expect("E: fallback honours an override inside temp", 2, run(g5, ovr_in_temp, OVR_TERM))
        if os.name == "nt":
            # the fallback refuses a seam that is in the registry (simulated; nothing is written)
            drv = os.path.join(tmp, "driver.py")
            with open(drv, "w", encoding="utf-8") as f:
                f.write("import runpy, sys, winreg\nreal = winreg.QueryValueEx\n"
                        "winreg.QueryValueEx = lambda k, n: ('x', 1) if n == "
                        "'CONFIDENTIAL_TERMS_FILE_OVERRIDE' else real(k, n)\n"
                        "sys.argv = [sys.argv[1]]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
            expect("E: fallback refuses a persisted override", 0,
                   run(g5, ovr_in_temp, OVR_TERM, driver=drv), "persisted")
    finally:
        shutil.rmtree(outside_dir, ignore_errors=True)

    print("%d passed, %d failed" % (PASSES[0], len(FAILS)))
    for f in FAILS:
        print("FAIL:", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
