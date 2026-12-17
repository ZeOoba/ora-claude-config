---
name: ora-lease-terms-reconciliation
description: Monthly, 1st business day 09:47 ET (cron days 1-4 + in-task gate): read-only reconciliation of LeaseTerms_Overlay vs PM-roll deposits/recovery, rent roll vs Notion Tenant DB, and table gaps; dated report in Claude outputs\Lease Terms Reconciliation\YYYY-MM; emails ggoldberg only when a section is non-empty. [MODEL: UNVERIFIABLE | set 2026-12-01]
---

CONNECTOR SCOPE: Use only the Notion connector (read-only queries). Do not call HubSpot, Microsoft 365, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session.

# ora-lease-terms-reconciliation — monthly lease-terms vs PM rolls vs Notion (v1.0, 2026-12-01)

Source spec: C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Claude outputs\skill-assets\rent-roll-snapshot\TASK_SPEC_ora-lease-terms-reconciliation.md

READ-ONLY. Never write Notion, `Data Accumulated\LeaseTerms_Overlay.xlsx`, any RentRollCompilation workbook or any PM roll. Never fabricate a row, a value or an as-of date. Email goes to ggoldberg@oxfordra.net ONLY (no cc), never to a tenant or PM.

Paths: `<B>` = `C:\Users\Owner\OneDrive - Oxford Capital Partners\Business`; script = `<B>\Claude outputs\skill-assets\rent-roll-snapshot\lease_terms_reconcile.py`; month folder = `<B>\Claude outputs\Lease Terms Reconciliation\<YYYY-MM>\`.
Python: `C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe` (bare `python` may not be on PATH in scheduled runs).

1. Run date, once: `date '+%A %Y-%m-%d'`; reuse that value everywhere (its date part fills every date slot). Month key = its `YYYY-MM`. Run id = `ltr-$(date '+%Y%m%d-%H%M%S')`.
2. GUARD (cron fires days 1-4 at 09:47 ET; the report must run once per month, on or after the first business day):
   `<python> "<script>" --business "<B>" --today <run date> --check-due`
   Exit 3 = not due (before the first business day, or this month's report already exists) → stop silently: no Notion call, no email, no event-log line. Exit 0 = due → continue. A catch-up fire later in the month still runs if no report exists yet.
3. Notion pull (read-only), data source `collection://b12f4cfd-a995-4755-8341-6435ae8173b4` (Tenant Database), SQL mode, Row Retired excluded:
   `SELECT url, "Tenant Name", "Tenant Legal Entity Name", "Property Address", "Suite / Unit", "Lease Status", "Security Deposit", "CAM Recovery Type", "Row Retired" FROM "collection://b12f4cfd-a995-4755-8341-6435ae8173b4" WHERE ("Row Retired" IS NULL OR "Row Retired" = '__NO__') AND url > ? ORDER BY url` with params `[""]`; while `has_more` is true, repeat with the last row's url as the param. Never `SELECT *`.
   Write every row, unchanged, with the Write tool to `<month folder>\work\notion_tenants_<YYYYMMDD>.json` as `{"pulled": "<run date>", "rows": [...]}`.
   If the query fails on quota/usage limits, follow the `notion-quota-fallback` skill. If Notion is still unavailable, run step 4 with `--no-notion` instead of `--notion-json` (section 2 is then reported NOT RUN and the email says so). Never guess Notion rows.
4. Run: `<python> "<script>" --business "<B>" --notion-json "<json from step 3>" --today <run date>`
   It writes `<month folder>\<run date>_LeaseTerms_Reconciliation_Report_v01.md` plus a `.json` summary (never overwrites; bumps the version), prints one JSON line `{"report", "counts", "email"}`.
   Exit 0 = every section empty → no email; go to step 6. Exit 2 = at least one section non-empty → step 5 (REPORT email). Exit 1 = error → step 5 (FAILED email; the report may not exist; quote stderr).
   Sections: 1 deposit and recovery-structure differences, table vs each PM roll (1c rows whose table source is `Manual -` are audit-only and do not by themselves trigger the email); 2 rent-roll tenants with no Notion row, Notion active rows (Active / Notice Given / Month-to-Month) with no rent-roll tenant, and matches whose Notion suite is blank or different; 3 rent-roll tenants missing from the table or whose base-year / deposit source is a PM roll or TBD (rule: `lease_terms_overlay.is_pm_source`, shared with the weekly overlay refresh).
5. Email (Outlook COM is the SOLE send path). DOUBLE-FIRE GUARD per `_shared/README-DOUBLE-FIRE-GUARD.md`, one block per email kind: `email-report` for exit 2, `email-failed` for exit 1:
   `<python> C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-lease-terms-reconciliation --block <block> --run-id <run id> --period month --ttl-min 60`
   Claim exit 10 (already sent this month) or 11 (another fire is sending) → send nothing; normal skip. Claim exit 0 → send ONE email in contract mode:
   `powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1" -To "ggoldberg@oxfordra.net" -Subject "<subject>" -BodyFile "<report .md>" -BodyFormat text -Attachment "<report .md>" -DedupTaskId ora-lease-terms-reconciliation -DedupPeriodKey <YYYY-MM>`
   REPORT subject: `Lease terms reconciliation <YYYY-MM> - <n1> deposit/recovery, <n2> Notion, <n3> table gaps` (counts from the JSON line; n2 = missing + orphans + flagged, or `Notion NOT RUN`).
   FAILED subject: `Lease terms reconciliation <YYYY-MM> FAILED` with a plain-text body file in the month folder holding the error and "Re-run: delete nothing; fix the cause and run this task again." (FAILED uses `-DedupPeriodKey <run date>` so a fixed re-run on a later day can still alert.)
   The script dedups and retries exit 2/4 once itself; the caller never retries. Non-zero send exit → flag it loudly in the run summary (quote the send-log line for exit 6); do not halt.
   Close the claim with the SAME block: send exit 0 → `block-sentinel.py complete --task ora-lease-terms-reconciliation --block <block> --run-id <run id> --period month --email-sent-at <ISO8601>`; send exit 6 on block `email-report` → the same `complete` without `--email-sent-at` (the email may already have gone out, so never `fail`); any other non-zero send exit, exit 6 on block `email-failed`, or aborted → `block-sentinel.py fail ... --period month`. Exactly one of the two. (`email-failed` is released on exit 6 on purpose: the send script itself refuses a same-day repeat, and a `complete` would silence a new failure alert for the rest of the month.)
6. Event log only via `<python> C:/Users/Owner/.claude/maintenance/append-event-log.py` with header `## <run date> — Lease terms reconciliation`, one line: report path, section counts, emailed yes/no. Exit 1 (malformed header) → match the newest existing heading; never retry blindly.
7. Sibling pointers (do not duplicate their logic): weekly `ora-rent-roll-snapshot` refreshes the table (`lease_terms_overlay.py`); `rent-roll-reconciliation` skill Step 4-7 governs any Notion fix; `lease-abstraction-pipeline` abstracts a lease for a section-3 gap. This task only reports.

QUESTIONS FOR GABRIEL (include in the email when present): for each section 1a row, which side is right (lease/estoppel vs PM roll) before anyone asks the PM to correct its roll; for each section 2b row, retire / keep / re-suite (decided by Gabriel, never by this task); any CONFIG GAP line (a new rent-roll asset with no Notion property mapping in the script's NOTION_PROPS).