#!/usr/bin/env python3
"""Tests for maintenance/verify-billing-fire.py (did ora-pm-monthly-billing actually post a month?).

Regression target: the registry's lastRunAt advanced for 2026-11 although the run was killed ~4 s
in (event_log 2026-11-05); the only proof of a billing fire is the month claim COMPLETE plus the
[OK] billing email. The original verifier lived in a session notes folder and was lost.

Run: python _tests/test_verify_billing_fire.py   (exit 0 = pass)
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MAINT = os.path.dirname(HERE)
SCRIPT = os.path.join(MAINT, "verify-billing-fire.py")

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)[:600]))


spec = importlib.util.spec_from_file_location("verify_billing_fire", SCRIPT)
vbf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vbf)

OK_LINE = ('2026-12-01T11:19:01-05:00 [OK] Sent to=ggoldberg@oxfordra.net cc=none '
           'subject="ora-pm monthly billing — 108 charges posted, remaining=0" bytes=2306 format=text shash=x\n')
OTHER = ('2026-11-30T11:22:30-05:00 [OK] Sent to=ggoldberg@oxfordra.net cc=none '
         'subject="⚠️ ORA Automation Alert — ACTIONS-BILLING-BLOCKED" bytes=1 format=html shash=y\n')
REMAINING = ('2026-12-02T11:19:01-05:00 [OK] Sent to=ggoldberg@oxfordra.net cc=none '
             'subject="ora-pm monthly billing — 100 charges posted, remaining=8" bytes=1 format=text shash=z\n')
ACTION = ('2026-12-01T12:30:00-05:00 [OK] Sent to=ggoldberg@oxfordra.net cc=none '
          'subject="[ACTION] ora-pm monthly billing — earlier fire never finished, not retried" bytes=1 format=text shash=w\n')
ERROR_SEND = ('2026-12-01T11:19:01-05:00 [ERROR] Send failed to=ggoldberg@oxfordra.net cc=none '
              'subject="ora-pm monthly billing — 108 charges posted, remaining=0 [OK] " bytes=1 format=text shash=v\n')
DRY_RUN = ('2026-12-01T11:19:01-05:00 [OK] DRY RUN: would send to=ggoldberg@oxfordra.net cc=none '
           'subject="ora-pm monthly billing — 108 charges posted, remaining=0" bytes=1 format=text shash=u\n')
DEDUP = ('2026-12-01T11:19:01-05:00 [OK] DEDUP-SKIP: to=ggoldberg@oxfordra.net cc=none '
         'subject="ora-pm monthly billing — 108 charges posted, remaining=0" bytes=1 format=text shash=t\n')
COMPLETE = {"2026-12": {"main": {"claimedAt": "2026-12-01T16:18:31Z", "completeAt": "2026-12-01T16:19:04Z",
                                 "runId": "billing-20261201T161828Z-6179", "status": "COMPLETE"}}}


def run(tmp, state, log_text, month="2026-12"):
    sp = os.path.join(tmp, "state.json")
    lp = os.path.join(tmp, "send-log.txt")
    with open(sp, "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    with open(lp, "w", encoding="utf-8") as fh:
        fh.write(log_text)
    p = subprocess.run([sys.executable, SCRIPT, "--month", month, "--state", sp, "--send-log", lp],
                       capture_output=True, text=True, encoding="utf-8")
    line = [l for l in p.stdout.splitlines() if l.startswith("RESULT_JSON ")]
    return p.returncode, (json.loads(line[-1][len("RESULT_JSON "):]) if line else None), p


with tempfile.TemporaryDirectory() as tmp:
    rc, r, p = run(tmp, COMPLETE, OTHER + OK_LINE)
    check("complete claim + OK email -> PASS exit 0", rc == 0 and r and r["verdict"] == "PASS", (rc, r, p.stderr))
    check("parses charges posted and remaining", r and r["email"]["charges"] == 108 and r["email"]["remaining"] == 0, r)
    check("names the manual run-record check", r and "list_task_runs" in r["runRecord"], r)

    rc, r, p = run(tmp, {}, OK_LINE)
    check("no claim for the month -> FAIL", rc == 1 and r["verdict"] == "FAIL" and not r["claim"]["ok"], r)

    rc, r, p = run(tmp, {"2026-12": {"main": dict(COMPLETE["2026-12"]["main"], status="CLAIMED")}}, OK_LINE)
    check("claim not COMPLETE -> FAIL", rc == 1 and not r["claim"]["ok"], r)

    rc, r, p = run(tmp, COMPLETE, OTHER)
    check("complete claim but no billing email -> FAIL", rc == 1 and not r["email"]["ok"], r)

    rc, r, p = run(tmp, COMPLETE, OK_LINE, month="2026-11")
    check("email from another month does not count", rc == 1 and not r["email"]["ok"], r)

    rc, r, p = run(tmp, COMPLETE, REMAINING)
    check("remaining > 0 -> FAIL", rc == 1 and not r["email"]["ok"], r)

    rc, r, p = run(tmp, COMPLETE, OK_LINE + ACTION)
    check("an [ACTION] billing email in the month -> FAIL", rc == 1 and r["email"]["actionEmails"] == 1, r)

    # Audit 2026-12-21: a month in which no lease was billed used to PASS.
    zero = OK_LINE.replace("108 charges", "0 charges")
    rc, r, p = run(tmp, COMPLETE, zero)
    check("0 charges posted, nothing already posted -> FAIL", rc == 1 and "0 charges" in (r["email"]["reason"] or ""), r)
    rc, r, p = run(tmp, COMPLETE, zero.replace("remaining=0", "remaining=0, skipped=0"))
    check("0 charges posted, skipped=0 -> FAIL", rc == 1 and not r["email"]["ok"], r)
    rc, r, p = run(tmp, COMPLETE, zero.replace("remaining=0", "remaining=0, skipped=108"))
    check("0 posted because another run already posted them -> PASS", rc == 0 and r["email"]["skipped"] == 108, r)
    rc, r, p = run(tmp, COMPLETE, OK_LINE.replace("remaining=0", "remaining=0, skipped=0"))
    check("the subject with skipped= still parses -> PASS", rc == 0 and r["email"]["charges"] == 108, r)

    # The month's LAST billing email decides.
    rc, r, p = run(tmp, COMPLETE, OK_LINE + zero.replace("T11:19", "T12:19"))
    check("a good email, then one with 0 charges -> FAIL", rc == 1 and not r["email"]["ok"], r)
    rc, r, p = run(tmp, COMPLETE, zero + OK_LINE.replace("T11:19", "T12:19"))
    check("0 charges, then a good email -> PASS", rc == 0 and r["email"]["charges"] == 108, r)

    action_failed = ACTION.replace("[OK] Sent to=", "[ERROR] Send failed to=")
    rc, r, p = run(tmp, COMPLETE, OK_LINE + action_failed)
    check("an [ACTION] billing email that failed to send still -> FAIL", rc == 1 and r["email"]["actionEmails"] == 1, r)

    rc, r, p = run(tmp, COMPLETE, OK_LINE + ACTION.replace("[OK] Sent to=", "[OK] DRY RUN: would send to="))
    check("a DRY RUN [ACTION] does not count", rc == 0, r)

    rc, r, p = run(tmp, COMPLETE, ERROR_SEND)
    check("an [ERROR] send line (even with ' [OK] ' in its subject) is not an OK email",
          rc == 1 and not r["email"]["ok"], r)

    rc, r, p = run(tmp, COMPLETE, DRY_RUN)
    check("a -WhatIf DRY RUN line is not an OK email", rc == 1 and not r["email"]["ok"], r)

    rc, r, p = run(tmp, COMPLETE, DEDUP)
    check("a DEDUP-SKIP line alone is not an OK email", rc == 1 and not r["email"]["ok"], r)

    for bad in ({"2026-12": "x"}, {"2026-12": {"main": "COMPLETE"}}, {"2026-12": None}, []):
        rc, r, p = run(tmp, bad, OK_LINE)
        check("malformed state %r -> FAIL with RESULT_JSON, no traceback" % (bad,),
              rc == 1 and r is not None and not r["claim"]["ok"] and "Traceback" not in p.stderr, (rc, p.stderr))

    rc, r, p = run(tmp, {"2026-12": {"main": dict(COMPLETE["2026-12"]["main"], status="complete")}}, OK_LINE)
    check("status compared case-insensitively", rc == 0, r)

    sp = os.path.join(tmp, "state.json")
    p = subprocess.run([sys.executable, SCRIPT, "--month", "2026-12", "--block", "Main", "--state", sp,
                        "--send-log", os.path.join(tmp, "send-log.txt")], capture_output=True, text=True)
    check("--block is canonicalized like block-sentinel (Main == main)", p.returncode == 0, p.stdout + p.stderr)

    ws = os.path.join(tmp, "ws")
    os.makedirs(os.path.join(ws, "_state"))
    env = dict(os.environ, ORA_CLAUDE_WORKSPACE=ws)
    p = subprocess.run([sys.executable, "-c", "import importlib.util,sys;s=importlib.util.spec_from_file_location('v',sys.argv[1]);"
                        "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);print(m.default_state_path('t'))", SCRIPT],
                       capture_output=True, text=True, env=env)
    check("default state path honors ORA_CLAUDE_WORKSPACE", p.stdout.strip().startswith(ws), p.stdout + p.stderr)

    rc, r, p = run(tmp, COMPLETE, OK_LINE, month="2026-13")
    check("bad --month -> exit 2", rc == 2, (rc, p.stderr))

    sp = os.path.join(tmp, "missing.json")
    p = subprocess.run([sys.executable, SCRIPT, "--month", "2026-12", "--state", sp,
                        "--send-log", os.path.join(tmp, "send-log.txt")], capture_output=True, text=True)
    check("unreadable state file -> exit 2", p.returncode == 2, p.stdout + p.stderr)

n_fail = results.count(False)
print("\nverify-billing-fire: %d pass, %d fail" % (results.count(True), n_fail))
sys.exit(1 if n_fail else 0)
