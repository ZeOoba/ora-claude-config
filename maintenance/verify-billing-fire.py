#!/usr/bin/env python3
"""verify-billing-fire.py -- did ora-pm-monthly-billing actually post a given month?

WHY: the registry's lastRunAt and the app's "Confirmed task run" line are not proof a money-moving
run executed. The 2026-11 slot advanced lastRunAt although the session was killed about 4 s in
(event_log 2026-11-05). The first verifier lived in a session notes folder and was lost; this is
its durable replacement.

PASS needs all of:
  1. claim   -- the task's month claim (block-sentinel state, block "main") is COMPLETE for --month.
  2. email   -- an [OK] send-log line in --month whose subject starts "ora-pm monthly billing",
                reports "N charges posted, remaining=0" with N > 0 (or N = 0 and "skipped=K", K > 0:
                another run had already posted the month; once autopay is live (OI-068) its
                leases count as skipped too, so re-check this rule then), and no "[ACTION] ora-pm monthly billing"
                email went out in the same month.
  3. run     -- a run record in the scheduler's Runs list. Only the scheduled-tasks MCP tool can
                read it, so this script prints the call to make; it is not scored here.

send-via-outlook.ps1 trims the send log to roughly its last 500 lines, so a check run long after the
fire can FAIL for want of the email line; that is fail-closed, so read the FAIL reason.

Read-only. Stdlib only. Prints a human summary, then one `RESULT_JSON {...}` line.
Exit 0 = PASS (checks 1 and 2), 1 = FAIL, 2 = bad arguments or unreadable input.

Usage:
  python verify-billing-fire.py --month 2026-12 [--task ora-pm-monthly-billing] [--block main]
        [--state <block-completion.json>] [--send-log <send-log.txt>]
"""
import argparse
import importlib.util
import json
import os
import re
import sys

TASK = "ora-pm-monthly-billing"
HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))
SENTINEL = os.path.join(os.path.dirname(HERE), "scheduled-tasks", "_shared", "block-sentinel.py")
DEFAULT_SEND_LOG = os.path.join(HOME, ".claude", "scheduled-tasks", "_shared", "send-log.txt")
SUBJECT_RE = re.compile(r'subject="([^"]*)"')
COUNT_RE = re.compile(r"(\d+)\s+charges posted,\s*remaining=(\d+)(?:,\s*skipped=(\d+))?")
# Only a real send counts. send-via-outlook.ps1 also writes "[OK] DRY RUN: would send ..." (a -WhatIf
# run) and "[OK] DEDUP-SKIP: ..." to the same log; neither proves this month's summary went out.
SENT_RE = re.compile(r"^\d{4}-\d\d-\d\dT\S+ \[OK\] Sent ")


def _sentinel():
    """The writer's own key/path logic, so the read cannot drift from how claims are stored."""
    try:
        spec = importlib.util.spec_from_file_location("block_sentinel", SENTINEL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def canon_block(block):
    mod = _sentinel()
    return mod.canon_block(block) if mod else str(block).strip().lower()


def default_state_path(task):
    mod = _sentinel()
    if mod:
        return mod.default_state_path(task)
    workspace = os.environ.get("ORA_CLAUDE_WORKSPACE") or os.path.join(
        HOME, "OneDrive - Oxford Capital Partners", "Claude_Workspace")
    return os.path.join(workspace, "_state", "%s-block-completion.json" % task)


def check_claim(state, month, block):
    bucket = state.get(month) if isinstance(state, dict) else None
    rec = bucket.get(canon_block(block)) if isinstance(bucket, dict) else None
    if rec is not None and not isinstance(rec, dict):
        return {"ok": False, "record": None, "reason": "malformed claim record for %s: %r" % (month, rec)}
    status = str((rec or {}).get("status") or "")
    ok = bool(rec) and status.upper() == "COMPLETE"
    return {"ok": ok, "record": rec,
            "reason": None if ok else ("no claim for %s" % month if not rec else "claim status %s" % status)}


def check_email(lines, month):
    ok_hits, action = [], 0
    for line in lines:
        if not line.startswith(month + "-"):
            continue
        m = SUBJECT_RE.search(line)
        if not m:
            continue
        subject = m.group(1)
        if subject.startswith("[ACTION] ora-pm monthly billing") and " DRY RUN: " not in line:
            action += 1  # fail closed: an [ACTION] that was attempted but not sent still means trouble
        elif subject.startswith("ora-pm monthly billing") and SENT_RE.match(line):
            c = COUNT_RE.search(subject)
            ok_hits.append({"ts": line.split(" ", 1)[0], "subject": subject,
                            "charges": int(c.group(1)) if c else None,
                            "remaining": int(c.group(2)) if c else None,
                            "skipped": int(c.group(3)) if c and c.group(3) else None})
    last = ok_hits[-1] if ok_hits else None
    # remaining=0 with nothing posted and nothing already there means no lease was billed (audit 2026-12-21).
    nothing = bool(last) and not last["charges"] and not last["skipped"]
    ok = bool(last) and last["remaining"] == 0 and action == 0 and not nothing
    if not last:
        reason = "no [OK] billing email in %s" % month
    elif last["remaining"] != 0:
        reason = "last billing email reports remaining=%s" % last["remaining"]
    elif nothing:
        reason = "last billing email reports 0 charges posted and does not show any already posted (skipped=)"
    elif action:
        reason = "%d [ACTION] billing email(s) in %s" % (action, month)
    else:
        reason = None
    return {"ok": ok, "reason": reason, "actionEmails": action, "okEmails": len(ok_hits),
            "ts": last and last["ts"], "subject": last and last["subject"],
            "charges": last and last["charges"], "remaining": last and last["remaining"],
            "skipped": last and last["skipped"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--month", required=True, help="YYYY-MM (US/Eastern billing month)")
    ap.add_argument("--task", default=TASK)
    ap.add_argument("--block", default="main")
    ap.add_argument("--state", default=None)
    ap.add_argument("--send-log", default=DEFAULT_SEND_LOG)
    a = ap.parse_args(argv)

    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", a.month):
        print("bad --month %r (want YYYY-MM)" % a.month, file=sys.stderr)
        return 2
    state_path = a.state or default_state_path(a.task)
    try:
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
        with open(a.send_log, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except Exception as exc:
        print("cannot read input: %s" % exc, file=sys.stderr)
        return 2

    claim = check_claim(state, a.month, a.block)
    email = check_email(lines, a.month)
    verdict = "PASS" if claim["ok"] and email["ok"] else "FAIL"
    run_record = ("check manually: list_task_runs(taskId=%r) must show a succeeded run started in %s"
                  % (a.task, a.month))
    print("%s billing %s" % (a.month, verdict))
    print("  claim: %s" % ("COMPLETE (%s)" % claim["record"].get("runId") if claim["ok"] else claim["reason"]))
    print("  email: %s" % ("%s charges posted, remaining=0 at %s" % (email["charges"], email["ts"])
                           if email["ok"] else email["reason"]))
    print("  run record: " + run_record)
    result = {"month": a.month, "task": a.task, "verdict": verdict, "claim": claim, "email": email,
              "runRecord": run_record}
    print("RESULT_JSON " + json.dumps(result, sort_keys=True))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
