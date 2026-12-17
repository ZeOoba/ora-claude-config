---
name: ora-executed-agreements-filer
description: Daily 18:23 ET: files Adobe Sign / DocuSign "Completed:" signed PDFs (last 14 days, Inbox + subfolders, Outlook COM read-only) into property lease folders via file-executed-agreements.ps1; unmatched to Claude outputs\Executed Agreements Inbox; emails ggoldberg only when something was filed/unmatched/flagged. [MODEL: UNVERIFIABLE | set 2026-12-01]
---

CONNECTOR SCOPE: no connectors. This task works only through the local shell and Outlook COM. Do not call Notion, Microsoft 365, HubSpot, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session. If the shell or Outlook COM is unavailable, stop and report; never reach for a connector instead.

# ora-executed-agreements-filer — daily filing of fully-executed agreements (v1.0, 2026-12-01)

Source spec (this text): `<B>\Claude outputs\skill-assets\executed-agreements-filer\TASK_SPEC_ora-executed-agreements-filer.md`

Files Adobe Acrobat Sign "Completed:" and DocuSign "Completed:" signed PDFs from the last 14 days (Inbox + subfolders) into the property lease folders. The script does all the work; this task runs it, guards double-fires, and emails the summary.

READ-ONLY ON MAIL: never move, delete, flag, mark read or reply to any message. Never create a property folder. Never overwrite or delete a business file. Never edit the routing map from this task (a routing change is a supervised edit). Never fabricate a filing result: report only what the script's JSON line and summary file say. Email goes to ggoldberg@oxfordra.net ONLY (no cc), never to a tenant, PM or counterparty.

Paths: `<B>` = `C:\Users\Owner\OneDrive - Oxford Capital Partners\Business`; script = `<B>\Claude outputs\skill-assets\executed-agreements-filer\file-executed-agreements.ps1`; log = `executed-agreements-log.csv` and run summaries `runs\` in the same folder; unmatched inbox = `<B>\Claude outputs\Executed Agreements Inbox\`.
Python: `C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe` (bare `python` may not be on PATH in scheduled runs). The block-sentinel path is written out in full in steps 2 and 5 (the fleet guard test reads the literal claim line); do not shorten it to a placeholder.

1. Run date, once: `date '+%A %Y-%m-%d'`; reuse that value everywhere (its date part, `<ET date>`, fills every date slot). Run id = `eaf-$(date '+%Y%m%d-%H%M%S')`.
2. DOUBLE-FIRE GUARD (per `_shared/README-DOUBLE-FIRE-GUARD.md`; one claim covers the whole run so a same-day second fire cannot file items whose email is then suppressed):
   `<python> C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-executed-agreements-filer --block run --run-id <run id> --period day --ttl-min 30 --scheduled-et 18:23`
   Exit 10 (already ran today) or 11 (another fire is running) → stop silently: no script run, no email, no event-log line. Exit 0 → continue. Any other exit → stop and report it.
3. Run the filer (default window = last 14 days, live):
   `powershell -NoProfile -ExecutionPolicy Bypass -File "<script>"`
   It prints ONE JSON line `{run_id, mode, report, summary, log, error, counts{messages, filed, unmatched, near_duplicates, no_pdf, skipped, errors, seen_earlier, folder_missing, log_failures}, oldest_cached}`.
   Exit 0 = nothing new (no email; go to step 5). Exit 2 = something was filed, unmatched, had no PDF, errored, or could not be logged → step 4 (REPORT). Exit 1 = the run stopped early (JSON `error`) → step 4 (FAILED). Exit 3 = Outlook COM unavailable → step 4 (FAILED, subject says "Outlook unavailable").
4. Email (Outlook COM is the SOLE send path), contract mode, one send:
   REPORT: `powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1" -To "ggoldberg@oxfordra.net" -Subject "<subject>" -BodyFile "<summary path from the JSON>" -BodyFormat text -DedupTaskId ora-executed-agreements-filer -DedupPeriodKey <ET date>`
   REPORT subject: `Executed agreements <ET date> - <filed> filed, <unmatched> to file by hand, <no_pdf> no PDF` (append `, <errors> errors` when errors > 0; `, <folder_missing> FOLDER MISSING` when > 0; `, LOG LOCKED` when log_failures > 0).
   FAILED: if the JSON has a non-empty `summary`, use it as the body; otherwise write a plain-text body file `runs\<ET date>_ExecutedAgreements_FAILED_<run id>.txt` holding the exit code, the JSON/stderr text and "Nothing was moved or deleted. Fix the cause and run this task again." Subject `Executed agreements <ET date> FAILED` (or `Executed agreements <ET date> FAILED - Outlook unavailable` for exit 3), same send command with that body file and `-DedupPeriodKey <ET date>-failed`.
   The send script dedups and retries exit 2/4 once itself; never retry the send. A non-zero send exit → flag it loudly in the run summary (quote the send-log line for exit 6); do not halt.
5. Close the claim with the SAME block and period: script exit 0, or exit 2 with send exit 0 or 6 → `<python> C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-executed-agreements-filer --block run --run-id <run id> --period day` (add `--email-sent-at <ISO8601>` only when the send exited 0; exit 6 means the email may already have gone out, so never close a script-exit-2 run with `fail` on exit 6, which would let a second fire that day send again); script exit 1/3 whatever the send exit, or script exit 2 with any other non-zero send exit → `<python> C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-executed-agreements-filer --block run --run-id <run id> --period day`. Exactly one of the two.
6. Event log ONLY when the script exited 1 or 3, or a send failed: `<python> C:/Users/Owner/.claude/maintenance/append-event-log.py` with header `## <ET date> — Executed agreements filer`, one line: exit code, counts from the JSON line, summary path, emailed yes/no. Exit 1 (malformed header) → match the newest existing heading; never retry blindly. Normal days write nothing.
7. Sibling pointers (do not duplicate their logic): a newly filed lease or addendum is abstracted by the `lease-abstraction-pipeline` skill and reconciled monthly by `ora-lease-terms-reconciliation`; `ora-rent-roll-snapshot` refreshes the lease-terms table weekly. This task only files.

QUESTIONS FOR GABRIEL (the summary file already lists the items; restate them at the top of the email body only if the send script supports it, otherwise leave the summary as-is): for each UNMATCHED item, the folder it belongs in (a recurring one is a candidate for a new routing-map token, added in a supervised session); for each NEAR_DUPLICATE note, whether the held copy differs from the already-filed one; for each NO PDF item, download the signed copy from the e-sign portal; for any FOLDER MISSING flag, whether the property folder was renamed; for LOG LOCKED, close the log in Excel and merge the runs\*_UNLOGGED-ROWS.csv rows into the log.