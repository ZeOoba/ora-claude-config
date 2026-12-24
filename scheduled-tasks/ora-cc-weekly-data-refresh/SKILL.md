---
name: ora-cc-weekly-data-refresh
description: Weekly (Mon 10:25 ET) Oxford Command Center data refresh, chained in dependency order in the shared checkout: lease events -> AR import (A.R. Reports copy + ar-import-headless) -> HubSpot/Notion acq sync -> lease market ingest+compute only when a newer CoStar file exists -> recorded county sales import (Notion county-sales databases) -> encrypted warehouse backup (skips only if BACKUP_KEY_HEX/BACKUP_DIR are in neither the process env nor REPO .env) -> live server restart -> /api/health feed read. Absorbed ora-ar-feed-sweep, ora-cc-acq-sync-weekly and (2026-12-24) ora-recorded-sales-import-weekly, all retired. Emails ggoldberg only on a failed step or a feed still stale. Approved by Gabriel 2026-12-02. [MODEL: UNVERIFIABLE | set 2026-12-02]
---

CONNECTOR SCOPE: no connectors. Do not call Notion, Microsoft 365, HubSpot, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session. HubSpot and Notion are reached only by the repo scripts in Steps 3 and 4b using tokens in the checkout's .env; email goes only through the Outlook COM script.

# ora-cc-weekly-data-refresh: Oxford Command Center weekly data refresh

You are refreshing the data the Oxford Command Center serves. Unattended: no human is watching. Follow every step; do not improvise beyond what is written. Approved by Gabriel Goldberg 2026-12-02. Plan of record: the artifact "Command Center Data Refresh" (https://claude.ai/artifact/Jp1ToVbS5yuVKL337Lm8gM).

## Fixed facts
- REPO = `C:\Users\Owner\oxford-command-center` (the shared checkout on `main`; its gitignored `data/` and `.env` are the real data the live server reads). Run every command below FROM REPO with `npx tsx ...` exactly as written.
- LIVE server = `http://127.0.0.1:8911` (Windows tasks ORA-LiveCC-server/web, supervised by `C:\Users\Owner\ora-live\run-live.ps1`, which points OVERLAY_PATH and PROPERTY_FINANCIALS_DIR at REPO\data).
- SEND = `powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1"` (the SOLE send path). TO `ggoldberg@oxfordra.net` ONLY, never cc anyone.

## Hard limits
- Never run git commands that change state (no pull, checkout, stash, add, commit, reset). Never edit a tracked file. Never print, echo or copy `.env` contents or any token; check a key's presence only with `grep -q '^KEY=.' .env` or, for a process env var, `[ -n "$KEY" ]` (never echo its value).
- OneDrive: READ-only from `Business\A.R. Reports\` and the CoStar intake folder; the only OneDrive write allowed is the backup into BACKUP_DIR (Step 5).
- Never fabricate a count or a status. Quote script output lines verbatim. If output is missing or in an unexpected format, say so and add it to QUESTIONS FOR GABRIEL.
- A step's failure does not stop the later steps unless a step says so. Record each step as OK / SKIPPED (reason) / FAILED (exit code + the error lines verbatim).

## Step 0: run date, double-fire guard and data claim
1. Compute the run date ONCE: `date '+%A %Y-%m-%d'`. Reuse that exact value everywhere; its date part (YYYY-MM-DD) fills every date slot. Run id = `ccwr-$(date '+%Y%m%d-%H%M%S')`, also computed once.
2. DOUBLE-FIRE GUARD (per `_shared/README-DOUBLE-FIRE-GUARD.md`; before any other command, one claim for the whole run):
   `C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-cc-weekly-data-refresh --block main --run-id <run id> --period day --ttl-min 180 --scheduled-et 10:25`
   Exit 0 = this run owns the claim and MUST close it in Step 9. Exit 10 (already ran today) or 11 (another fire is running) = stop here: run no step, take no data claim, send no email, do not call complete or fail, and report a NORMAL skip. Any other exit = the guard itself broke: continue with the run and quote the exit code and output in the summary. Never pass --force from a scheduled fire.
3. Claim the shared data surface (Steps 1-2 write `data/overlay.json` and `data/snapshots/portfolio.json`):
   `python C:/Users/Owner/.claude/hooks/lib/claim_work.py claim sched-oxford-command-center-data "ora-cc-weekly-data-refresh <date>: lease events + AR import" --paths C:/Users/Owner/oxford-command-center/data/overlay.json C:/Users/Owner/oxford-command-center/data/snapshots/portfolio.json`
   Exit 3 = another live claim exists: do NOT force it. Mark Steps 1-2 SKIPPED ("data surface claimed by another session: <the holder line it printed>") and continue with Step 3.
4. Script check: if `REPO\scripts\ar-import-headless.ts` or `REPO\scripts\import-lease-events.ts` is missing, mark that step FAILED ("script missing") rather than improvising.

## Step 1: lease events
`npx tsx scripts/import-lease-events.ts` - record the exit code and its summary lines.

## Step 2: AR aging
1. Copy every top-level `*.xlsx` and `*.xls` (never anything in a subfolder such as `archive\`) from `C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\A.R. Reports\` into `REPO\data\ar\inbox\` (create it if absent; COPY only, overwrite same-named files; never move or modify the source). Record how many files of each type and the newest file's modified date. Name every other top-level file as NOT COPIED (ignore `desktop.ini` and `~$*`).
2. `npx tsx scripts/ar-import-headless.ts` - exit 0 = success (per-file quarantines are logged, not fatal; quote verbatim each quarantine reason and every line containing `NOT READ`, `HELD`, `matched no lease`, `NOT updated`, `SKIPPED` or `LEFT IN THE INBOX`); exit 1 = the overlay write failed: that is a FAILED headline, never a quiet line.
3. Release the claim: `python C:/Users/Owner/.claude/hooks/lib/claim_work.py release sched-oxford-command-center-data` (only if Step 0.3 acquired it).
Note: the importer sets a paid-off tenant to $0 when a newer report of the same series proves it. A HELD lease keeps its old balance and date because no report proves it paid. If Step 7 shows the `ar` feed stale while Step 2.1's newest file is recent, name the HELD leases as the likely cause. Do not edit or clear any tenantArrears record.

## Step 3: acquisition pipeline sync
`npx tsx scripts/acq-sync.ts` (no flags). Quote its per-source lines (`acq-sync <HubSpot|Notion>: ...` or a line naming a skipped/failed source) and the exit code. Known meanings to pass on when they apply, nothing beyond: "migration(s) behind this code" = the live warehouse needs migrating (Gabriel's call); "TOKEN not configured" = REPO .env lacks that token.

## Step 4: lease market (only when a new CoStar file exists)
1. Intake folder: `C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\lease-market-intake\costar\` (files *.xlsx / *.csv).
2. Read the current `leaseMarket` feed's `lastAt` from `curl -s -m 60 http://127.0.0.1:8911/api/health` (`feeds[]` entry with id `leaseMarket`).
3. If no intake file is modified AFTER that `lastAt` date (or the folder is empty/missing): mark SKIPPED ("no CoStar export newer than <lastAt>"). Do NOT run ingest or compute: re-ingesting the same file can mark listings missing, and a compute alone would make stale data read fresh.
4. Otherwise run `npm run lease-market:ingest` and, only if it exits 0, `npm run lease-market:compute`. Quote the per-file lines and the final summary line of each.

## Step 4b: recorded county sales (added 2026-12-24; was ora-recorded-sales-import-weekly)
The GitHub Actions job in ZeOoba/ora-county-sales-monitor writes two Notion databases every Monday about 5:30 AM ET. This step copies them into the warehouse (tables recorded_sales and recorded_sales_coverage) before Step 5 backs it up. Display-only data: it feeds no score. The importer also writes `C:\Users\Owner\.ora-private\status\recorded-sales.json`, which the daily brief and automation-health-monitor read.
1. Run in Bash with a 300000 ms timeout, exactly:
   `NOTION_COUNTY_COMPS_DB=4366ecd8-9e59-8186-a59a-c4c9f68a74fc NOTION_COUNTY_COVERAGE_DB=4366ecd8-9e59-816d-80db-c7350e92a19a npx tsx scripts/import-recorded-sales.ts --notion`
   It writes nothing unless the whole pull succeeds, and it is safe to run again. Run no migrations.
2. Exit 2 (Notion quota or rate limit): do NOT retry; mark FAILED. Any other non-zero exit, a timeout, or no exit code: wait 60 seconds and run it ONCE more; if that also fails, mark FAILED. A FAILED import leaves last week's sales in place: say so.
3. On exit 0, verify by reading `recorded-sales.json`. All must hold: `last_success` is dated the run date; `rows` is greater than 0; `errors` is empty; `as_of` is no more than 8 days before the run date. If one does not hold, mark FAILED and name the check; the import itself succeeded, so do not say nothing was written. An `as_of` older than 8 days means the GitHub job has stopped, not this importer: say so.
4. Quote the importer's counts, `as_of` and `rows` on the step's summary line.

## Step 5: warehouse backup
1. The backup settings live in Windows User environment variables (set 2026-09-17), not in REPO .env; the backup script reads the process env first and .env only fills a missing var. So check BOTH sources, never .env alone (a .env-only check falsely skipped this step on 2026-12-10):
   `{ [ -n "$BACKUP_KEY_HEX" ] || grep -q '^BACKUP_KEY_HEX=.' .env; } && { [ -n "$BACKUP_DIR" ] || grep -q '^BACKUP_DIR=.' .env; }`
   If that fails: mark SKIPPED ("BACKUP_KEY_HEX/BACKUP_DIR set in neither the process env nor REPO .env; Gabriel must restore the Windows User env vars") and continue. Never generate a key, never write .env, and never add a second key to .env (it would be ignored while the User var exists, and become a silent key switch if that var were removed).
2. Otherwise `npm run backup`; exit 0 only when the snapshot passed integrity_check and row counts matched. Quote its final lines.

## Step 6: restart the live server (so it serves the new overlay)
The live server loads overlay.json into memory only at startup, so new AR/lease data is not served until it restarts. Only if Step 1 or Step 2 ran (OK): run `pwsh -NoProfile -File C:/Users/Owner/ora-live/restart-task.ps1 -Role server`. Do NOT run rebuild-live.ps1 (that deploys new code, which is Gabriel's call). Then poll `C:/Windows/System32/curl.exe -s -o NUL -w "%{http_code}" --max-time 8 http://127.0.0.1:8911/api/snapshot` every 20 s for up to 15 minutes until it returns 200. If it never does: FAILED ("live server not healthy after restart") and quote the last 10 lines of `C:\Users\Owner\ora-live\server.log`. If Steps 1-2 were both skipped, mark SKIPPED.

## Step 7: freshness read
`curl -s -m 60 http://127.0.0.1:8911/api/health` and read `feeds[]`. For every feed whose status is `stale` or `missing`, record: label, ageDays / maxAgeDays, and its `fix` text verbatim. No feed is exempt: report `dailyBrief` like any other (Gabriel 2026-12-14).

## Step 8: report
- Send NOTHING when every step is OK or an expected SKIPPED (no new CoStar file) AND Step 7 found no stale/missing feed AND Step 2 had no NOT COPIED file, quarantine, or `NOT READ`, `matched no lease`, `NOT updated`, `SKIPPED` or `LEFT IN THE INBOX` line. A `HELD` line alone does not trigger an email; include it when one is sent.
- Otherwise send ONE email: write the subject and body to .txt files in a temp folder, then
  `<SEND> -To "ggoldberg@oxfordra.net" -SubjectFile "<subject.txt>" -BodyFile "<body.txt>" -BodyFormat text -DedupTaskId ora-cc-weekly-data-refresh -DedupPeriodKey <YYYY-MM-DD>`
  Subject: `ORA CC data refresh <YYYY-MM-DD> - <F> step(s) failed, <S> feed(s) stale` (plain ASCII).
  Body, plain text, in this order: (1) any FAILED step as the headline with its verbatim error lines; (2) one line per step 1-7 (4b included) with OK / SKIPPED (reason) / FAILED, and under Step 2 the quoted AR lines and any NOT COPIED file; (3) each stale or missing feed with ageDays/maxAgeDays and its fix text verbatim - these are the inputs waiting on Gabriel (P&L exports, CoStar download, AR reports, assessor values); (4) QUESTIONS FOR GABRIEL, if any.
- The send script dedups and retries exit 2/4 once itself; never retry the send, whatever the exit code. If SEND exits non-zero, state SEND FAILED with the exit code loudly in the run summary; for exit 6 (the email may have gone out) quote the send-log line so Gabriel can check Sent Items. Do not halt.
- End the run with the same step-by-step summary in the session output.

## Step 9: close the double-fire guard
Only if Step 0.2 exited 0. Exactly one of the two, with the same block and period:
- Step 8 finished (nothing to send, or SEND exited 0 or 6), even if a step was FAILED and reported: `C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-cc-weekly-data-refresh --block main --run-id <run id> --period day` (add `--email-sent-at <ISO8601>` only when SEND exited 0; exit 6 means the email may already have gone out, so never close it with `fail`, which would let a second fire send again).
- SEND exited non-zero other than 6, or the run stopped before Step 8 finished: `C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-cc-weekly-data-refresh --block main --run-id <run id> --period day --error "<one line>"`.

## Not this task's job
Monthly P&L exports and the Property Financials rebuild/promote, the QuickBooks export, the document index (its own task, ora-doc-index-rebuild-monthly), tax/insurance/PCA imports, deploying code. It never resolves the AR review queue and never edits overlay rows by hand.

QUESTIONS FOR GABRIEL: list anything ambiguous here (unexpected output, a missing folder, a script that refuses to run) instead of acting on it.