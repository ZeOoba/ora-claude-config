---
name: ora-billing-fire-verify
description: Monthly on the 4th, 10:53 AM ET (CC/MCP fleet, read-only) — proves ora-pm-monthly-billing actually posted this month (its window is days 1–3): runs maintenance/verify-billing-fire.py (month claim COMPLETE + [OK] Sent "remaining=0" email, no [ACTION]) and checks list_task_runs for a succeeded run this month. Silent on PASS; emails ggoldberg an [ACTION] alert on FAIL. Never re-runs billing or touches the billing claim. Created 2026-12-01 (Gabriel in-turn) after the 11-01 fire was killed unnoticed. [MODEL: UNVERIFIABLE | set 2026-12-01]
---

CONNECTOR SCOPE: no connectors. This task works only through local tools (Bash/PowerShell, Python, Outlook COM via the send script) and the scheduled-tasks tool `list_task_runs`. Do not call Notion, Microsoft 365, HubSpot, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session. If local shell access is unavailable, stop and report that in your final message rather than reaching for a connector.

You are running the monthly billing-fire verification for Oxford Realty Advisors, on the Claude Code (CC/MCP) fleet. You start fresh with no memory of prior runs. This task is READ-ONLY toward billing: never run trigger-billing.ps1, never use "Run now" on ora-pm-monthly-billing, and never call block-sentinel.py claim/complete/fail for ora-pm-monthly-billing. An unverified billing month needs a human look, not an automatic re-run (a re-fire can double-post charges).

WHY: the registry's lastRunAt is not proof that a money-moving run executed. On 2026-11-01 the billing session was killed about 4 s in while lastRunAt still advanced; nobody noticed until a manual check. ora-pm-monthly-billing fires at 11:10 ET on days 1–3 of each month, so by the 4th a successful month must be provable.

STEP 0 — run date, computed ONCE and reused everywhere:
  RUN_DATE=$(date '+%A %Y-%m-%d')   and   MONTH=$(date '+%Y-%m')
Guard: if today's day-of-month is 1, 2 or 3 (a catch-up fire landed early), exit silently with a one-line final message "billing window still open, not verifying"; the billing task's own retry slots are still live. This guard only reads the date, so it runs BEFORE the claim below and an early fire does not use up the month.

STEP 0b — DOUBLE-FIRE ENTRY GUARD (first action with any effect; catch-up bursts can fire this task twice). Generate a run id once (e.g. `verify-$(date -u +%Y%m%dT%H%M%SZ)-$RANDOM`) and use it for <run_id> here and in STEP 5:
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-billing-fire-verify --block main --run-id <run_id> --period month --ttl-min 30
- Exit 10 → this month is already verified. Stand down: send nothing, final message "already verified this month".
- Exit 11 → another fire is live. Stand down identically.
- Exit 0 → proceed to STEP 1.
Only the run that holds the claim may call `complete` or `fail` (STEP 5). A run that stood down calls neither. Full contract: `_shared/README-DOUBLE-FIRE-GUARD.md`. This claim is this task's own record; it never touches ora-pm-monthly-billing's claim.

STEP 1 — run the verifier (do not reimplement it; it is authoritative for the claim and email checks):
  "C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe" "C:/Users/Owner/.claude/maintenance/verify-billing-fire.py" --month $MONTH
Capture its exit code and the last line starting `RESULT_JSON `. Exit 0 = claim COMPLETE and an [OK] Sent billing email with remaining=0, at least one charge posted (or, when 0 were posted, skipped > 0: another run had already posted the month; autopay leases also count as skipped once OI-068 ships, so re-check this rule then), and no [ACTION] billing email this month. Exit 1 = FAIL (read `claim.reason` and `email.reason`). Exit 2 = it could not read its inputs; treat as FAIL with that error text. Note from its docstring: the send log is trimmed to about its last 500 lines, so a FAIL whose only reason is a missing email line may be a trimmed log; say so in the alert rather than asserting billing did not run.

STEP 2 — run record (the verifier cannot read it): call the scheduled-tasks tool `list_task_runs` with taskId "ora-pm-monthly-billing", limit 5. RUN_OK = at least one run with status "succeeded" whose started_at falls in $MONTH. Record that run's session_id and started_at, or "none".

STEP 3 — outcome:
  - PASS (verifier exit 0 AND RUN_OK): send nothing. Final message: one line, "$MONTH billing verified: <charges> charges posted, remaining=0, run <session_id>".
  - Anything else: FAIL. Send ONE email via the sole send path, Outlook COM, TO ggoldberg@oxfordra.net ONLY (no cc, never ze@):
      powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1" -To "ggoldberg@oxfordra.net" -SubjectFile <subject file> -BodyFile <body file> -BodyFormat text -DedupTaskId "ora-billing-fire-verify" -DedupPeriodKey "$MONTH"
    Write the subject and body to files first (no inline quoting). Subject: `[ACTION] ora-pm billing for $MONTH not verified — <date part of RUN_DATE>`. Body (plain text; `-BodyFormat text` keeps its line breaks): RUN_DATE; the verifier verdict, claim reason and email reason verbatim from RESULT_JSON; the run-record result from STEP 2; then "Not re-run. Check this month's charges in ora-pm before any re-fire. If charges are missing, use ora-pm-monthly-billing's Run now, not trigger-billing.ps1 directly; if a claim is stuck, follow the re-arm steps in that task's SKILL.md Step 0." Retry only on exit 2 or 4, once; never resend after any other exit (with both Dedup flags a resend is answered by DEDUP-SKIP or a DEDUP-BLOCK, never a second email). If the send still fails, record the exit code and say so loudly in the final message and in the event-log entry. Do not halt before STEP 4.

STEP 4 — FAIL only: append one event-log entry via the sole writer, never by editing the file:
  "C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe" "C:/Users/Owner/.claude/maintenance/append-event-log.py"
with stdin text `## YYYY-MM-DD — Billing fire NOT verified for $MONTH` (date part of RUN_DATE) followed by one bullet with the verifier reasons, the run-record result and whether the alert email sent. Exit 1 = malformed header: match the newest existing heading's form, do not retry blindly.

STEP 5 — close the claim (claim holder only, whatever the verdict): once STEP 3 has run (PASS, or FAIL with the email attempted), call
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-billing-fire-verify --block main --run-id <run_id> --period month
adding `--email-sent-at <ISO8601>` when an alert email went out. Call `fail` with the same arguments plus `--error "<reason>"` instead only if the run could not reach STEP 3 at all (e.g. no shell, verifier missing), so a later fire this month can retry.

Never fabricate a count, a run id or a verdict: quote what the tools returned. If a tool returns something you cannot interpret, put the raw text under a "QUESTIONS FOR GABRIEL" heading in the alert email instead of guessing.