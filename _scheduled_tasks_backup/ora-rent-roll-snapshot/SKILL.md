---
name: ora-rent-roll-snapshot
description: Weekly export of the latest RentRollCompilation snapshot (owned assets) to one shared copy for disposition-om, rent-roll-qc and tenant skills; flags any asset older than 45 days. [MODEL: UNVERIFIABLE | checked 2026-12-01]
output_contract:
  version: 1
  blocks:
    - id: block-rent-roll-status-file
      artifact:
        type: file
        path: "C:\\Users\\Owner\\OneDrive - Oxford Capital Partners\\Business\\Data Accumulated\\_current\\RentRoll_Latest_STATUS.md"
      freshness_window_hours: 180
      expected_on:
        cron: "41 10 * * 1"
      on_missing_severity: alarm
      is_primary_health_signal: true
      notes: "RentRoll_Latest_STATUS.md is the ONLY every-run artifact: the exit-0 (fresh) path sends no email. The script rewrites it on exit 0 and exit 2; on exit 1 (no source workbook / script error) it leaves _current untouched, so the file goes stale and this contract alarms, which is intended (the FAILED email also goes out). Window 180h = weekly cadence (168h) plus slack. Added by hand 2026-12-01: create_scheduled_task does not carry custom frontmatter and any update_scheduled_task call will drop this block; reapply it."
---

CONNECTOR SCOPE: none (local files plus the Outlook COM send script only).

Source spec: C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Claude outputs\skill-assets\rent-roll-snapshot\TASK_SPEC_ora-rent-roll-snapshot.md

1. Compute the run date once: `date '+%A %Y-%m-%d'`; reuse it everywhere below. Also take the run id once, to the second: `rr-$(date '+%Y%m%d-%H%M%S')`.
2. Refresh the lease-terms overlay first (adds new tenants; never overwrites rows whose source is not a PM roll: only a blank source or one the overlay itself writes — a PM rent-roll filename, "Base Year + Building % Reconciliation", "Single Tenant Lease Abstracts", "TBD: …", "INFERRED: …", "No record; …" — is refreshed, per `PM_SOURCE_PATTERNS` in the script; "Lease -", "Manual -", "Estoppel -", a PM source with any note appended, and any unrecognised source are locked). Run it WITHOUT `--no-workbook`: when the newest RentRollCompilation version lacks the Base Year / Recovery Structure / Deposit columns (a new version was just published), it publishes the next version with the columns and sheet 5b_Lease_Terms; otherwise it leaves the workbook alone:
   `python "C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Claude outputs\skill-assets\rent-roll-snapshot\lease_terms_overlay.py" --business "C:\Users\Owner\OneDrive - Oxford Capital Partners\Business"`
   Then run:
   `python "C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Claude outputs\skill-assets\rent-roll-snapshot\rentroll_snapshot_export.py" --root "C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Data Accumulated" --stale-days 45`
   Guard: if no `RentRollCompilation_AllProperties*.xlsx` exists or the script exits 1, do not touch `_current\`; go to step 4 with the error.
3. Outputs (written by the script; prior copies moved to `_current\archive\`, never deleted):
   `Data Accumulated\_current\RentRoll_Latest.json`, `RentRoll_Latest.csv`, `RentRoll_Latest_STATUS.md` (rows carry base year, recovery structure and security deposit from `LeaseTerms_Overlay.xlsx`).
4. Exit 0 = fresh: no email, no claim; go to step 5. Exit 2 (any owned asset older than 45 days) or exit 1 (error):
   DOUBLE-FIRE GUARD on the email only (fleet standard `_shared/README-DOUBLE-FIRE-GUARD.md`). The export is idempotent; the
   email is the one side effect a catch-up double fire would duplicate. Use the step 1 run id. The block is per email KIND, chosen by the
   export's exit code: `email-stale` for exit 2, `email-failed` for exit 1. Use the same block in claim, complete and fail. Separate blocks
   keep a STALE email from suppressing a later same-day FAILED email (and the reverse). Before sending, run the ONE claim that matches the export's exit code:
   Export exit 2 (STALE):
   ```
   python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-rent-roll-snapshot --block email-stale --run-id <run_id> --period day --ttl-min 60
   ```
   Export exit 1 (FAILED):
   ```
   python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-rent-roll-snapshot --block email-failed --run-id <run_id> --period day --ttl-min 60
   ```
   - Exit 10 → today's email of this kind already went out. Send nothing; report it as a NORMAL skip.
   - Exit 11 → another fire is sending today's email of this kind. Stand down identically.
   - Exit 0 → send. A fresh exit-0 re-run after a STALE email never reaches this claim, so "re-run this task" stays usable.
   Send ONE email, TO ggoldberg@oxfordra.net only (no cc), in contract mode (dedup flags below; the period key is the ET date from PowerShell `Get-Date -Format yyyy-MM-dd`):
   ```
   powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1" -To "ggoldberg@oxfordra.net" -Subject "<subject>" -Body "<body>" -DedupTaskId ora-rent-roll-snapshot -DedupPeriodKey <ET date>
   ```
   Subject `Rent roll snapshot STALE - <run date>` (or `FAILED`), body = the STATUS.md table (or the error) plus:
   "Refresh: update the RentRollCompilation workbook (5_Latest_Snapshot) from the current PM rolls, then re-run this task."
   The script dedups and retries exit 2/4 once itself; the caller never retries any exit code. On a non-zero send exit,
   flag it loudly in the run summary (quote the send-log line for exit 6); do not halt.
   Close the claim with the SAME block you claimed. Send exit 0 → complete; any non-zero send exit, or the run aborts before sending → fail.
   Run exactly ONE of the two lines for your kind, never both.
   STALE (claimed `email-stale`):
   - only if send exit 0: python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-rent-roll-snapshot --block email-stale --run-id <run_id> --period day --email-sent-at <ISO8601>
   - only if send exit non-zero or aborted: python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-rent-roll-snapshot --block email-stale --run-id <run_id> --period day
   FAILED (claimed `email-failed`):
   - only if send exit 0: python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-rent-roll-snapshot --block email-failed --run-id <run_id> --period day --email-sent-at <ISO8601>
   - only if send exit non-zero or aborted: python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-rent-roll-snapshot --block email-failed --run-id <run_id> --period day
5. Never edit the source workbook. Never fabricate a row or an as-of date. If a field is missing, it stays null.
6. Event log only via `python ~/.claude/maintenance/append-event-log.py` with a `## YYYY-MM-DD — Rent roll snapshot` header, one line: source workbook, rows, assets, stale count.

QUESTIONS FOR GABRIEL (put in the email when present): any asset in the snapshot whose ownership changed (new or missing vs prior `_current` run); any NEW suite whose base year is INFERRED or TBD (list suite, tenant, lease start) so it can be confirmed from the lease and recorded as "Manual - <lease ref>" in LeaseTerms_Overlay.xlsx.