---
name: ora-portfolio-delta-brief
description: Weekly Monday 11:41 ET (fleet clock), one hour after ora-rent-roll-snapshot — compares this week's rent-roll feed with last week's history file plus the Notion Task Tracker 'Leasing & Rent Roll — Open' view, emails the portfolio change brief to ggoldberg@oxfordra.net only via Outlook COM; sends 'snapshot did not run' if the snapshot beacon is missing. Tracker A16, registered 2026-12-10. [MODEL: UNVERIFIABLE | set 2026-12-10]
output_contract:
  version: 1
  blocks:
    - id: block-portfolio-delta-brief-beacon
      artifact:
        type: file
        path: "C:\\Users\\Owner\\.claude\\maintenance\\_state\\beacons\\ora-portfolio-delta-brief.json"
      freshness_window_hours: 180
      expected_on:
        cron: "41 11 * * 1"
      on_missing_severity: alarm
      is_primary_health_signal: true
      notes: "Producer beacon written by portfolio_delta_brief.py beacon on every run (SENT / SENT_SNAPSHOT_MISSING / SEND_FAILED / BUILD_FAILED). SEND_FAILED or BUILD_FAILED is a finding even when fresh. Cross-check: Sent Items subject 'Portfolio Changes — week of' to ggoldberg@oxfordra.net. Added by hand 2026-12-10: update_scheduled_task drops custom frontmatter; reapply after any update."
---

CONNECTOR SCOPE: Notion only (read the Task Tracker saved view; create an Ops Hub failure page only on a failed send or build). Email goes through the local Outlook COM script, not a connector.

Weekly portfolio change email (Tracker A16, registered 2026-12-10). Runs one hour after ora-rent-roll-snapshot. Script: C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Claude outputs\skill-assets\rent-roll-snapshot\portfolio_delta_brief.py (call it SCRIPT). Work folder: %TEMP%\ora-portfolio-delta-brief\ (W; create it).

1. Compute the run date once: `date '+%A %Y-%m-%d'`; reuse the date part (YYYY-MM-DD) everywhere. Take a run id once: `pdb-$(date '+%Y%m%d-%H%M%S')`. ET date for dedup: PowerShell `Get-Date -Format yyyy-MM-dd`.
2. Read the Notion Task Tracker with a SAVED-VIEW query only: notion-query-data-sources with data = {"mode": "view", "view_url": "view://4326ecd8-9e59-81f6-9448-000cf94d2e11", "page_size": 100} (view "🏢 Leasing & Rent Roll — Open", database 6d65cfd8227b44cca490712688bd8e81). While has_more is true, repeat with start_cursor = next_cursor. NEVER use SQL or rows mode (they share a workspace allowance that runs out). Write the combined result as {"results": [ ...all rows exactly as returned... ]} to W\tracker_<YYYYMMDD>.json with the Write tool. If the query fails, retry at most once in view mode and never switch modes: build without --tracker (the email then marks the Tracker sections [DATA-GAP]).
3. Build:
   `python "SCRIPT" build --current "C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Data Accumulated\_current\RentRoll_Latest.json" --history-dir "C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Data Accumulated\_current\history" --tracker "W\tracker_<YYYYMMDD>.json" --snapshot-beacon "C:\Users\Owner\.claude\maintenance\_state\beacons\ora-rent-roll-snapshot.json" --run-date <YYYY-MM-DD> --out "W\brief_<YYYYMMDD>.txt"`
   Outputs: W\brief_<YYYYMMDD>.txt (body), .txt.subject (one line), .txt.json (baseline, conflicts, status).
   - Exit 0: full brief. Exit 3: this week's snapshot beacon is missing or FAILED; the body is the one-line "Snapshot did not run" notice and the subject says so. Send it exactly as built.
   - Exit 1 (build error): write the one line "Portfolio change brief FAILED to build: <first stderr line>. Check portfolio_delta_brief.py and the feed." to W\brief_<YYYYMMDD>.txt and the subject "Portfolio Changes — week of <MM/DD/YYYY of this Monday> — brief FAILED" to W\brief_<YYYYMMDD>.txt.subject, then send it (step 5) and also create the Ops Hub page in step 6.
   Do not edit the body or subject the script writes. Never add mark-to-market, a portfolio valuation, or any figure not in the body. Never describe a Tracker deal as "signed".
4. DOUBLE-FIRE GUARD (fleet standard _shared/README-DOUBLE-FIRE-GUARD.md):
   `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-portfolio-delta-brief --block email --run-id <run_id> --period day --ttl-min 60`
   Exit 10 → today's email already went out: send nothing, report a NORMAL skip, go to step 7. Exit 11 → another fire is sending: stand down identically. Exit 0 → send.
5. Send ONE email, TO ggoldberg@oxfordra.net ONLY (no cc, no other recipient), via the SOLE send path, in contract mode:
   `powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1" -To "ggoldberg@oxfordra.net" -SubjectFile "W\brief_<YYYYMMDD>.txt.subject" -BodyFile "W\brief_<YYYYMMDD>.txt" -BodyFormat text -DedupTaskId ora-portfolio-delta-brief -DedupPeriodKey <ET date>`
   Contract mode: the script itself retries exit 2/4 once; the caller never retries. Then close the claim: send exit 0 → `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-portfolio-delta-brief --block email --run-id <run_id> --period day --email-sent-at <ISO8601>`; any non-zero send exit → `python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-portfolio-delta-brief --block email --run-id <run_id> --period day`.
6. Loud failure, do not halt: if the script's final send exit is non-zero, or the build exited 1, create ONE Notion page under the Ops Hub, parent page id 32b6ecd8-9e59-81f2-b329-df3fd0e25062, titled "⚠️ [EMAIL FAILED] ora-portfolio-delta-brief — <YYYY-MM-DD>" (or "⚠️ [FAILED] ora-portfolio-delta-brief — <YYYY-MM-DD>" for a build error), body: send exit code, the last 20 lines of C:/Users/Owner/.claude/scheduled-tasks/_shared/send-log.txt, and the brief body. If create-pages returns no page id, look for the page first (notion-fetch the Ops Hub parent, check children for that exact title) before any retry; never blind-retry a create. Continue to step 7.
7. Producer beacon (always): `python "SCRIPT" beacon --status <SENT | SENT_SNAPSHOT_MISSING | SEND_FAILED | BUILD_FAILED> --send-exit <code> --subject "<subject>" --run-date <YYYY-MM-DD>` → C:\Users\Owner\.claude\maintenance\_state\beacons\ora-portfolio-delta-brief.json (a dedup/sentinel skip writes SENT with send exit 0).
8. Event log only via `python ~/.claude/maintenance/append-event-log.py` with a `## YYYY-MM-DD — Portfolio change brief` header, one line: status, baseline file, conflict count, send exit.

Never fabricate a figure, tenant or deal status. QUESTIONS FOR GABRIEL are already in the body's Data conflicts section; put anything else in the run summary.