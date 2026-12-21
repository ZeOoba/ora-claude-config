---
name: ora-routine-pause-resume-12-20
description: One-time 2026-12-20 19:00 ET ATTENDED resume of the 2026-12-14 fleet pause (Gabriel-directed; widened same day to every enabled task): re-enables exactly 44 CC/MCP tasks (the 42 paused plus ora-guard-canary-daily and ora-acquisition-underwriting-eval-harness, both added 2026-12-19) and 1 cloud task. Needs Gabriel in the Desktop app to approve each update call.
---

CONNECTOR SCOPE: no connectors. Do not call Notion, Microsoft 365, HubSpot, Netlify or any other connector. Use only the scheduled-tasks tools, the RemoteTrigger tool, and local shell commands.

PURPOSE: End the bounded pause Gabriel Goldberg directed on 2026-12-14. First pass ("pause all scheduled tasks for the week") paused 12 tasks; second pass the same evening ("pause all scheduled tasks", Gabriel chose "Pause all through 12-20") paused the remaining 30, including the backups and detectors. Re-enable exactly the tasks below. One more id, ora-guard-canary-daily, was registered switched off on 2026-12-19 and added to this list at Gabriel's direction. A second, ora-acquisition-underwriting-eval-harness, was off before the pause and was added on 2026-12-19 at Gabriel's direction, reversing the 2026-11-05 decision to keep it off. This is an ATTENDED run: update_scheduled_task is never auto-approved in a scheduled run, so each call waits for Gabriel's approval in the Desktop app. Issue all of them together in one turn so he can approve them quickly.

STEP 1. Call list_scheduled_tasks. Use only entries whose path is under C:\Users\Owner\.claude\scheduled-tasks\ (CC/MCP fleet). Read C:\Users\Owner\.claude\maintenance\_state\retire-pending.json. If any id below is now listed there with fleet "cc", or no longer exists, skip it and report it. Skip any that is already enabled. For a one-time task (it has fireAt, no cron) whose fireAt is already in the past, skip it and report it.

STEP 2. For each id below, call update_scheduled_task with taskId and enabled: true, and nothing else (no prompt, description, cron or fireAt change). Detectors and backups first:
- ora-cowork-heartbeat
- ora-live-branch-offbox-backup
- ora-memory-private-backup
- ora-automation-health-monitor
- ora-task-integrity-guard
Then the first-pass 12:
- ora-owner-outreach-queue-refresh
- ora-portfolio-delta-brief
- ora-executed-agreements-filer
- ora-full-gate-weekly
- ora-am-brief
- ora-passed-deal-tracker
- ora-deal-aging-sla
- ora-deal-sourcing-scan
- ora-entry-market-scan
- ora-appsec-sweep
- ora-listing-syndication-audit
- ora-checkout-merge-forward
Then the rest of the second pass:
- ora-annual-budget-kickoff
- ora-billing-fire-verify
- ora-broker-coverage-monthly
- ora-broker-touch-cadence
- ora-cc-snapshot-refresh
- ora-cc-weekly-data-refresh
- ora-chat-health-check
- ora-county-sales-monitor
- ora-doc-index-rebuild-monthly
- ora-jackson-boe-prep-reminder
- ora-lease-snapshot-refresh
- ora-lease-terms-reconciliation
- ora-loan-balance-check
- ora-master-workbook-ingest
- ora-noi-opportunity-digest
- ora-pm-daily-crons
- ora-pm-monthly-billing
- ora-quarterly-estimate-check
- ora-recovery-billing-monthly
- ora-renewal-hubspot-reconcile
- ora-rent-roll-snapshot
- ora-rep-hours-monthly
- ora-tax-appeal-scout
- ora-wicomico-reassessment-reminder
- ora-year-end-review
Then the two added 2026-12-19:
- ora-guard-canary-daily
- ora-acquisition-underwriting-eval-harness
That is 44 ids. Do NOT enable any other disabled task: every other disabled task was already off before this pause and stays off. Do not touch [MODEL:] tags.
Then run: C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe C:/Users/Owner/.claude/maintenance/task-progress-marker.py write --fleet cc --task-id ora-routine-pause-resume-12-20 --step 1 --of 3 --note "44 CC tasks re-enabled"

STEP 3. Re-enable the cloud task "ORA Portfolio Monitor weekly refresh": load RemoteTrigger with ToolSearch if needed, then call action "update", trigger_id "trig_01LuNrRaN5HvBBzhQPnFprGy", body {"enabled": true}. Change nothing else. If the tool is not available, say loudly that this one must be switched on by hand before Monday 2026-12-21 13:23 ET. Then run the same marker command with --step 2 --of 3 --note "cloud task handled".

STEP 4. Verify: call list_scheduled_tasks again and confirm all 44 ids are enabled: true with a next run time. Confirm the cloud task with RemoteTrigger action "get". Never report success from the update calls alone. Then run the marker command with --step 3 --of 3 --note "verified".

STEP 5. Report in chat: how many of 44 are on, the cloud task's state, and any id that is still off, with the reason. Note the slots missed during the pause: ora-passed-deal-tracker (monthly 2026-12-15), ora-county-sales-monitor (monthly 2026-12-15), ora-portfolio-delta-brief, ora-owner-outreach-queue-refresh and the cloud task (Monday 2026-12-14), and a week of daily ora-cowork-heartbeat, ora-live-branch-offbox-backup and ora-chat-health-check runs. Ask Gabriel whether to run ora-passed-deal-tracker, ora-county-sales-monitor and ora-live-branch-offbox-backup once now. Do not run any task yourself and send no email.