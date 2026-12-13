---
name: ora-rent-roll-snapshot
description: Weekly Monday 10:41 ET (fleet clock) — lease-terms overlay refresh, RentRollCompilation export to the shared _current feed, dated history copy and producer beacon for ora-portfolio-delta-brief; no email (failures go to a Notion Ops Hub page). Tracker A16, updated 2026-12-10. [MODEL: UNVERIFIABLE | checked 2026-12-10]
output_contract:
  version: 1
  blocks:
    - id: block-rent-roll-snapshot-beacon
      artifact:
        type: file
        path: "C:\\Users\\Owner\\.claude\\maintenance\\_state\\beacons\\ora-rent-roll-snapshot.json"
      freshness_window_hours: 180
      expected_on:
        cron: "41 10 * * 1"
      on_missing_severity: alarm
      is_primary_health_signal: true
      notes: "Producer beacon written by snapshot_history_beacon.py on EVERY run (status OK / STALE / FAILED). A FAILED status is itself a finding even when the file is fresh. Replaces the 2026-12-01 STATUS.md contract (the task no longer emails, so the beacon is the every-run artifact). Window 180h = weekly cadence plus slack. Re-added by hand 2026-12-10: update_scheduled_task drops custom frontmatter; reapply after any update."
---

CONNECTOR SCOPE: Notion (only to create one Ops Hub failure page on export failure). Everything else is local files.

Weekly rent-roll snapshot (Tracker A16, updated 2026-12-10). Spec folder: C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Claude outputs\skill-assets\rent-roll-snapshot\ (scripts below; consumer rules in the ora-rent-roll-snapshot skill). This task SENDS NO EMAIL. Stale and failed weeks reach Gabriel through ora-portfolio-delta-brief (Mondays one hour later), which reads the beacon written in step 5.

Set once and reuse: B = C:\Users\Owner\OneDrive - Oxford Capital Partners\Business ; S = B\Claude outputs\skill-assets\rent-roll-snapshot ; DA = B\Data Accumulated.

1. Compute the run date once: `date '+%A %Y-%m-%d'`. Reuse the date part (YYYY-MM-DD) everywhere below.
2. Read and record the mtime (UTC, ISO 8601 Z) of DA\LeaseTerms_Overlay.xlsx BEFORE any write: `date -u -r "<DA>\LeaseTerms_Overlay.xlsx" '+%Y-%m-%dT%H:%M:%SZ'`. Call it OVERLAY_MTIME. If the file is missing, skip steps 3-4, run step 5 with --export-exit 1 --error "LeaseTerms_Overlay.xlsx missing", then step 7.
3. Refresh the lease-terms overlay. The script archives the prior overlay to DA\archive\LeaseTerms_Overlay_<stamp>.xlsx before it writes; confirm a new archive file with today's stamp exists afterwards (if none appeared, record it in the run summary as a failure of the archive-before-write rule). Run it WITHOUT --no-workbook (it publishes a new RentRollCompilation version only when the newest one lacks the lease-term columns):
   `python "<S>\lease_terms_overlay.py" --business "<B>"` . Record its exit code as OVERLAY_EXIT. A non-zero OVERLAY_EXIT does not stop the run; carry it into the beacon and the run summary.
4. Export: `python "<S>\rentroll_snapshot_export.py" --root "<DA>" --stale-days 45` . Record EXPORT_EXIT (0 fresh, 2 written but at least one owned asset older than 45 days, 1 error). Never use DA\tools\parse.py or build.py (retired). Never edit the source workbook; never fabricate a row or an as-of date.
5. History copy and producer beacon (always run, whatever EXPORT_EXIT was):
   `python "<S>\snapshot_history_beacon.py" --root "<DA>" --export-exit <EXPORT_EXIT> --overlay-exit <OVERLAY_EXIT> --overlay-mtime-utc <OVERLAY_MTIME> --run-date <YYYY-MM-DD>` (add `--error "<first line of the export error>"` when EXPORT_EXIT is 1).
   It saves DA\_current\history\RentRoll_YYYYMMDD.json on exit 0/2 and writes the beacon C:\Users\Owner\.claude\maintenance\_state\beacons\ora-rent-roll-snapshot.json with status OK / STALE / FAILED. That beacon tells ora-portfolio-delta-brief whether this week's snapshot ran (FAILED or missing = stale week) and is the output_contract artifact automation-health-monitor checks. If this command itself exits non-zero, report it loudly in the run summary.
6. (No email from this task, on any exit code.)
7. On failure only (EXPORT_EXIT 1, step 2 missing file, or beacon status FAILED):
   DOUBLE-FIRE GUARD on the failure page only (fleet standard _shared/README-DOUBLE-FIRE-GUARD.md). Steps 2-5 are deliberately unguarded, so a same-day re-run after a fix still refreshes the feed. Take a run id once, `rr-$(date '+%Y%m%d-%H%M%S')`, then:
   `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-rent-roll-snapshot --block failure-page --run-id <run_id> --period day --ttl-min 60`
   Exit 10 → today's failure page already exists: create nothing, go to step 8. Exit 11 → another fire is creating it: create nothing, go to step 8. Exit 0 → create the page, then close the claim: page id returned (or the page found by the title check below) → `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-rent-roll-snapshot --block failure-page --run-id <run_id> --period day`; page not created → `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-rent-roll-snapshot --block failure-page --run-id <run_id> --period day --error "<one line>"`. Any other claim exit → the guard itself broke: create the page anyway and quote the exit code in the run summary.
   The page: create ONE Notion page under the Ops Hub, parent page id 32b6ecd8-9e59-81f2-b329-df3fd0e25062, titled "⚠️ [FAILED] ora-rent-roll-snapshot — <YYYY-MM-DD>", body: the error, EXPORT_EXIT, OVERLAY_EXIT, OVERLAY_MTIME, and "No email sent by this task; ora-portfolio-delta-brief will send 'snapshot did not run'. Fix: refresh the RentRollCompilation workbook (5_Latest_Snapshot) from the current PM rolls, then re-run this task and then ora-portfolio-delta-brief." If create-pages returns no page id, look for the page first (notion-fetch the Ops Hub parent and check its children for that exact title) before any retry; never blind-retry a create. Send nothing.
8. Event log only via `python ~/.claude/maintenance/append-event-log.py` with a `## YYYY-MM-DD — Rent roll snapshot` header, one line: source workbook, rows, assets, stale count, beacon status, history file.

Rules: never write to DA\_current\ except through rentroll_snapshot_export.py and snapshot_history_beacon.py. Never delete; prior copies are moved to archive folders by the scripts.

QUESTIONS FOR GABRIEL: none are emailed by this task. Ownership changes and new suites with an INFERRED/TBD base year are listed by ora-portfolio-delta-brief under Data conflicts. Put any other question in the run summary.