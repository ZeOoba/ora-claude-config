---
name: ora-recorded-sales-import-weekly
description: Weekly (Mon 10:25 AM ET) pull of the county-sales monitor's Notion Comps + Coverage (Weekly) into the Command Center warehouse, display-only; writes the recorded-sales feed-status file. Read-only against Notion; emails ggoldberg only on failure. [MODEL: claude-sonnet-5-6 | set 2026-12-22]
---

CONNECTOR SCOPE: no connectors. Do not call Notion, Microsoft 365, HubSpot, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session. This task works only through local shell commands and the Outlook COM send script; if the shell is unavailable, stop and report rather than reach for a connector.

PURPOSE: Keep the Command Center's recorded county sales current. The GitHub Actions job in ZeOoba/ora-county-sales-monitor writes two Notion databases every Monday about 5:30 AM ET. This task copies them into the local warehouse (tables recorded_sales and recorded_sales_coverage), which the comps panel reads. The data is DISPLAY-ONLY: it feeds no score. The importer also writes C:\Users\Owner\.ora-private\status\recorded-sales.json, which the daily brief and automation-health-monitor read. This is an unattended run: follow the steps and do not improvise.

GUARD (double-fire): one run per calendar week, so a catch-up burst after the app reopens cannot run it twice.

STEPS:
0. Compute RUN_ID once with `date +%s`, then claim (one line, as written):
   ```
   python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-recorded-sales-import-weekly --block main --run-id <run_id> --period week --ttl-min 20
   ```
   - Exit 0: proceed.
   - Exit 10 (already completed this week) or exit 11 (another run is live): stand down silently. No import, no email. This is a normal skip.
   - Any other exit code: fail open. Run the steps without a claim, call neither complete nor fail, and quote the code in the run summary.
   Only the run that got exit 0 calls complete or fail. ALWAYS pass --period week.
1. Run date: PowerShell `Get-Date -Format yyyy-MM-dd` (ET on this machine; Git Bash `date` can return UTC). Compute once and reuse it everywhere below.
2. From C:/Users/Owner/oxford-command-center, run exactly this in Bash with a 300000 ms timeout, capturing all output and the exit code:
   ```
   NOTION_COUNTY_COMPS_DB=4366ecd8-9e59-8186-a59a-c4c9f68a74fc NOTION_COUNTY_COVERAGE_DB=4366ecd8-9e59-816d-80db-c7350e92a19a npx tsx scripts/import-recorded-sales.ts --notion
   ```
   The script reads its own Notion token; never read, print or edit .env. It writes nothing unless the whole pull succeeds, and it is safe to run again. Do not run any git command, do not run migrations, and do not edit any file or database yourself.
3. Exit 0: go to step 6.
4. Exit 2 (Notion quota or rate limit): do NOT retry. Go to step 7.
5. Any other non-zero exit, a timeout, or no exit code: wait 60 seconds and run step 2 ONCE more. Exit 0 goes to step 6. Anything else goes to step 7.
6. Verify, do not assume. Read C:\Users\Owner\.ora-private\status\recorded-sales.json. All of these must hold: `last_success` is dated the run date; `rows` is greater than 0; `errors` is empty; `as_of` is no more than 8 days before the run date. If all hold, call
   ```
   python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-recorded-sales-import-weekly --block main --run-id <run_id> --period week
   ```
   then print one summary line with the importer's counts, `as_of` and `rows`. No email. Stop.
   If any does not hold, go to step 7 and name the check that failed. An `as_of` older than 8 days means the GitHub job has stopped, not this importer: say so.
7. Failure. Send ONE email through the Outlook COM script, the SOLE send path, TO ggoldberg@oxfordra.net ONLY (no cc):
   ```
   powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/send-via-outlook.ps1 -To ggoldberg@oxfordra.net -Subject "[ORA] Recorded sales import FAILED YYYY-MM-DD" -Body "<exit code or failed check; the importer's error lines with no token or key; then: The warehouse keeps last week's sales. Nothing was partly written.>" -BodyFormat text -DedupTaskId ora-recorded-sales-import-weekly -DedupPeriodKey YYYY-MM-DD
   ```
   On any non-zero send exit: never run the send again (the script handles transient failures itself; exit 6 = send state unknown, the message MAY have gone out); flag it loudly in the run summary. On exit 7 nothing was sent, and this task uses no connectors, so create no draft and write `EMAIL DELIVERY FAILED (COM; NO draft)` there.
   Then call block-sentinel.py fail with the same --task, --block, --run-id and --period week, plus --error "<what broke>".
   If the failure is a check in step 6, do not say nothing was written: the import itself succeeded.

RULES: Never fabricate a count or a status. No Notion writes and no event-log entry. If something needs a decision, put it under QUESTIONS FOR GABRIEL in the failure email. Sibling tasks, not to be duplicated here: ora-county-sales-monitor (monthly email digest) and ora-automation-health-monitor (feed freshness).
