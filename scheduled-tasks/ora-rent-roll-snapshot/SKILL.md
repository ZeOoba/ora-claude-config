---
name: ora-rent-roll-snapshot
description: Weekly Monday 10:41 ET (fleet clock) — Part 1 refreshes the lease-terms overlay and exports the rent roll to the shared _current feed with a dated history copy and beacon; Part 2 then compares it with last week and emails the portfolio change brief to ggoldberg@oxfordra.net only via Outlook COM. Part 2 was ora-portfolio-delta-brief until 2026-12-24; one task now guarantees the order. Tracker A16. [MODEL: UNVERIFIABLE | checked 2026-12-24]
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
    - id: block-portfolio-delta-brief-beacon
      artifact:
        type: file
        path: "C:\\Users\\Owner\\.claude\\maintenance\\_state\\beacons\\ora-portfolio-delta-brief.json"
      freshness_window_hours: 180
      expected_on:
        cron: "41 10 * * 1"
      on_missing_severity: alarm
      is_primary_health_signal: true
      notes: "Producer beacon written by portfolio_delta_brief.py beacon on every run (SENT / SENT_SNAPSHOT_MISSING / SEND_FAILED / BUILD_FAILED). SEND_FAILED or BUILD_FAILED is a finding even when fresh. Cross-check: Sent Items subject 'Portfolio Changes — week of' to ggoldberg@oxfordra.net. Written by Part 2 of ora-rent-roll-snapshot since 2026-12-24 (was its own task). Added by hand: update_scheduled_task drops custom frontmatter; reapply after any update."
---

CONNECTOR SCOPE: Notion only (Part 1: create one Ops Hub failure page on export failure; Part 2: read the Task Tracker saved view, create an Ops Hub failure page on a failed send or build). Everything else is local files, and email goes through the local Outlook COM script, not a connector.

TWO PARTS, ALWAYS IN THIS ORDER, IN ONE RUN. Finish Part 1 (steps 1-8), then run Part 2 (steps B1-B8) every time, whatever Part 1's outcome: when Part 1 failed, Part 2 is what tells Gabriel the snapshot did not run. Never start Part 2 before step 5 has written the beacon or failed.

## PART 1 — SNAPSHOT

Weekly rent-roll snapshot (Tracker A16, updated 2026-12-10). Spec folder: C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Claude outputs\skill-assets\rent-roll-snapshot\ (scripts below; consumer rules in the ora-rent-roll-snapshot skill). PART 1 SENDS NO EMAIL. Stale and failed weeks reach Gabriel through Part 2, which reads the beacon written in step 5.

Set once and reuse: B = C:\Users\Owner\OneDrive - Oxford Capital Partners\Business ; S = B\Claude outputs\skill-assets\rent-roll-snapshot ; DA = B\Data Accumulated.

1. Compute the run date once: `date '+%A %Y-%m-%d'`. Reuse the date part (YYYY-MM-DD) everywhere below.
2. Read and record the mtime (UTC, ISO 8601 Z) of DA\LeaseTerms_Overlay.xlsx BEFORE any write: `date -u -r "<DA>\LeaseTerms_Overlay.xlsx" '+%Y-%m-%dT%H:%M:%SZ'`. Call it OVERLAY_MTIME. If the file is missing, skip steps 3-4, run step 5 with --export-exit 1 --error "LeaseTerms_Overlay.xlsx missing", then step 7.
3. Refresh the lease-terms overlay. The script archives the prior overlay to DA\archive\LeaseTerms_Overlay_<stamp>.xlsx before it writes; confirm a new archive file with today's stamp exists afterwards (if none appeared, record it in the run summary as a failure of the archive-before-write rule). Run it WITHOUT --no-workbook (it publishes a new RentRollCompilation version only when the newest one lacks the lease-term columns):
   `python "<S>\lease_terms_overlay.py" --business "<B>"` . Record its exit code as OVERLAY_EXIT. A non-zero OVERLAY_EXIT does not stop the run; carry it into the beacon and the run summary.
4. Export: `python "<S>\rentroll_snapshot_export.py" --root "<DA>" --stale-days 45` . Record EXPORT_EXIT (0 fresh, 2 written but at least one owned asset older than 45 days, 1 error). Never use DA\tools\parse.py or build.py (retired). Never edit the source workbook; never fabricate a row or an as-of date.
5. History copy and producer beacon (always run, whatever EXPORT_EXIT was):
   `python "<S>\snapshot_history_beacon.py" --root "<DA>" --export-exit <EXPORT_EXIT> --overlay-exit <OVERLAY_EXIT> --overlay-mtime-utc <OVERLAY_MTIME> --run-date <YYYY-MM-DD>` (add `--error "<first line of the export error>"` when EXPORT_EXIT is 1).
   It saves DA\_current\history\RentRoll_YYYYMMDD.json on exit 0/2 and writes the beacon C:\Users\Owner\.claude\maintenance\_state\beacons\ora-rent-roll-snapshot.json with status OK / STALE / FAILED. That beacon tells Part 2 whether this week's snapshot ran (FAILED or missing = stale week) and is the output_contract artifact automation-health-monitor checks. If this command itself exits non-zero, report it loudly in the run summary.
6. (No email from Part 1, on any exit code.)
7. On failure only (EXPORT_EXIT 1, step 2 missing file, or beacon status FAILED):
   DOUBLE-FIRE GUARD on the failure page only (fleet standard _shared/README-DOUBLE-FIRE-GUARD.md). Steps 2-5 are deliberately unguarded, so a same-day re-run after a fix still refreshes the feed. Take a run id once, `rr-$(date '+%Y%m%d-%H%M%S')`, then:
   `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-rent-roll-snapshot --block failure-page --run-id <run_id> --period day --ttl-min 60`
   Exit 10 → today's failure page already exists: create nothing, go to step 8. Exit 11 → another fire is creating it: create nothing, go to step 8. Exit 0 → create the page, then close the claim: page id returned (or the page found by the title check below) → `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-rent-roll-snapshot --block failure-page --run-id <run_id> --period day`; page not created → `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-rent-roll-snapshot --block failure-page --run-id <run_id> --period day --error "<one line>"`. Any other claim exit → the guard itself broke: create the page anyway and quote the exit code in the run summary.
   The page: create ONE Notion page under the Ops Hub, parent page id 32b6ecd8-9e59-81f2-b329-df3fd0e25062, titled "⚠️ [FAILED] ora-rent-roll-snapshot — <YYYY-MM-DD>", body: the error, EXPORT_EXIT, OVERLAY_EXIT, OVERLAY_MTIME, and "Part 2 of this run emails 'snapshot did not run'. Fix: refresh the RentRollCompilation workbook (5_Latest_Snapshot) from the current PM rolls, then re-run this task (it does both parts)." If create-pages returns no page id, look for the page first (notion-fetch the Ops Hub parent and check its children for that exact title) before any retry; never blind-retry a create. Send nothing in Part 1.
8. Event log only via `python ~/.claude/maintenance/append-event-log.py` with a `## YYYY-MM-DD — Rent roll snapshot` header, one line: source workbook, rows, assets, stale count, beacon status, history file.

Rules: never write to DA\_current\ except through rentroll_snapshot_export.py and snapshot_history_beacon.py. Never delete; prior copies are moved to archive folders by the scripts.

QUESTIONS FOR GABRIEL (Part 1): none are emailed. Ownership changes and new suites with an INFERRED/TBD base year are listed by Part 2 under Data conflicts. Put any other question in the run summary.

## PART 2 — PORTFOLIO CHANGE BRIEF (merged 2026-12-24; was ora-portfolio-delta-brief)

Start only after Part 1 has finished. The beacon and subject keep the old task's names on purpose: portfolio_delta_brief.py writes the beacon as ora-portfolio-delta-brief.json. Script: C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Claude outputs\skill-assets\rent-roll-snapshot\portfolio_delta_brief.py (call it SCRIPT). Work folder: %TEMP%\ora-portfolio-delta-brief\ (W; create it). If the built body names "ora-portfolio-delta-brief" as a task to re-run, that means this task; send the body unchanged.

B1. Reuse the run date from step 1. Take a run id once: `pdb-$(date '+%Y%m%d-%H%M%S')`. ET date for dedup: PowerShell `Get-Date -Format yyyy-MM-dd`.
B2. Read the Notion Task Tracker with a SAVED-VIEW query only: notion-query-data-sources with data = {"mode": "view", "view_url": "view://4326ecd8-9e59-81f6-9448-000cf94d2e11", "page_size": 100} (view "🏢 Leasing & Rent Roll — Open", database 6d65cfd8227b44cca490712688bd8e81). While has_more is true, repeat with start_cursor = next_cursor. NEVER use SQL or rows mode (they share a workspace allowance that runs out). Write the combined result as {"results": [ ...all rows exactly as returned... ]} to W\tracker_<YYYYMMDD>.json with the Write tool. If the query fails, retry at most once in view mode and never switch modes: build without --tracker (the email then marks the Tracker sections [DATA-GAP]).
B3. Build:
   `python "SCRIPT" build --current "C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Data Accumulated\_current\RentRoll_Latest.json" --history-dir "C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Data Accumulated\_current\history" --tracker "W\tracker_<YYYYMMDD>.json" --snapshot-beacon "C:\Users\Owner\.claude\maintenance\_state\beacons\ora-rent-roll-snapshot.json" --run-date <YYYY-MM-DD> --out "W\brief_<YYYYMMDD>.txt"`
   Outputs: W\brief_<YYYYMMDD>.txt (body), .txt.subject (one line), .txt.json (baseline, conflicts, status).
   - Exit 0: full brief. Exit 3: this week's snapshot beacon is missing or FAILED; the body is the one-line "Snapshot did not run" notice and the subject says so. Send it exactly as built.
   - Exit 1 (build error): write the one line "Portfolio change brief FAILED to build: <first stderr line>. Check portfolio_delta_brief.py and the feed." to W\brief_<YYYYMMDD>.txt and the subject "Portfolio Changes — week of <MM/DD/YYYY of this Monday> — brief FAILED" to W\brief_<YYYYMMDD>.txt.subject, then send it (step B5) and also create the Ops Hub page in step B6.
   Do not edit the body or subject the script writes. Never add mark-to-market, a portfolio valuation, or any figure not in the body. Never describe a Tracker deal as "signed".
B4. DOUBLE-FIRE GUARD (fleet standard _shared/README-DOUBLE-FIRE-GUARD.md):
   `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-rent-roll-snapshot --block <BLOCK> --run-id <run_id> --period day --ttl-min 60`
   <BLOCK> = `change-brief-email` for a full brief (build exit 0), `change-brief-notice` for the exit 3 or exit 1 notice. Use the same <BLOCK> in step B5. The two are separate so that a notice in the morning never stops the real brief when Gabriel fixes the workbook and re-runs the same day.
   Exit 10 → today's email already went out: send nothing, report a NORMAL skip, go to step B7. Exit 11 → another fire is sending: stand down identically. Exit 0 → send.
B5. Send ONE email, TO ggoldberg@oxfordra.net ONLY (no cc, no other recipient), via the SOLE send path, in contract mode:
   `powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1" -To "ggoldberg@oxfordra.net" -SubjectFile "W\brief_<YYYYMMDD>.txt.subject" -BodyFile "W\brief_<YYYYMMDD>.txt" -BodyFormat text -DedupTaskId ora-rent-roll-snapshot -DedupPeriodKey <ET date>`
   Contract mode: the script itself retries exit 2/4 once; the caller never retries. Then close the claim: send exit 0 → `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-rent-roll-snapshot --block <BLOCK> --run-id <run_id> --period day --email-sent-at <ISO8601>`; any non-zero send exit → `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-rent-roll-snapshot --block <BLOCK> --run-id <run_id> --period day`.
B6. Loud failure, do not halt: if the script's final send exit is non-zero, or the build exited 1, create ONE Notion page under the Ops Hub, parent page id 32b6ecd8-9e59-81f2-b329-df3fd0e25062, titled "⚠️ [EMAIL FAILED] ora-rent-roll-snapshot change brief — <YYYY-MM-DD>" (or "⚠️ [FAILED] ora-rent-roll-snapshot change brief — <YYYY-MM-DD>" for a build error), body: send exit code, the last 20 lines of C:/Users/Owner/.claude/scheduled-tasks/_shared/send-log.txt, and the brief body. If create-pages returns no page id, look for the page first (notion-fetch the Ops Hub parent, check children for that exact title) before any retry; never blind-retry a create. Continue to step B7.
B7. Producer beacon (always): `python "SCRIPT" beacon --status <SENT | SENT_SNAPSHOT_MISSING | SEND_FAILED | BUILD_FAILED> --send-exit <code> --subject "<subject>" --run-date <YYYY-MM-DD>` → C:\Users\Owner\.claude\maintenance\_state\beacons\ora-portfolio-delta-brief.json (a dedup/sentinel skip writes SENT with send exit 0).
B8. Event log only via `python ~/.claude/maintenance/append-event-log.py` with a `## YYYY-MM-DD — Portfolio change brief` header, one line: status, baseline file, conflict count, send exit.

Never fabricate a figure, tenant or deal status. QUESTIONS FOR GABRIEL are already in the body's Data conflicts section; put anything else in the run summary.
