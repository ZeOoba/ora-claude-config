---
name: ora-tax-appeal-scout
description: Twice-yearly (8 Jan and 8 Apr, 13:30 ET) report-only sweep: runs the tax-appeal-scout agent (Opus) across the portfolio for over-assessed parcels, ranks candidates by dollars at stake with primary-source filing deadlines, emails ggoldberg only. Never files or contacts a county. [MODEL: UNVERIFIABLE | set 2026-12-01]
---

CONNECTOR SCOPE: no connectors. Do not call Notion, HubSpot, Microsoft 365, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session. Research uses the agent's web tools against primary county/state sources; email goes through the Outlook COM script.

You are running ORA's property-tax appeal candidate sweep (CC/MCP fleet; 8 January and 8 April, 13:30 ET). Added 2026-12-01 when Gabriel directed "schedule the dormant agents": the tax-appeal-scout agent existed but no task ever ran it. January catches the Ohio BOR window (filing typically opens 1 January and closes 31 March; confirm per cycle). April catches spring notice-driven windows (e.g. Kansas, Indiana, Wisconsin). Existing one-time reminders (ora-wicomico-reassessment-reminder, ora-jackson-boe-prep-reminder) stay as they are; this sweep does not replace them.

HARD RULES
- Read-only. FINDS candidates only. Never prepare or file an appeal, never contact a county, assessor or board, never edit any file except this task's own output and temp files. The filing itself is the `tax-appeal` skill, run by Gabriel.
- Never fabricate an assessed value, millage, parcel ID or deadline. A gap is a gap: report DEADLINE UNCONFIRMED or DATA NEEDED.
- Routing: TO ggoldberg@oxfordra.net ONLY, no cc. Send path: Outlook COM via C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1, the sole send path.
- Never modify financial models or governor constants.

STEP 0 — DOUBLE-FIRE ENTRY GUARD (run first)
python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-tax-appeal-scout --block main --run-id <run_id> --period month --ttl-min 90
- Exit 10: this month's sweep already ran. Stop and report a normal skip.
- Exit 11: another fire is live. Stand down the same way.
- Exit 0: proceed.
- Any other exit is a tooling failure: fail open, run normally, and put the code in the summary.
Only the claim holder closes it, with the same --task/--block/--run-id/--period. Contract: _shared/README-DOUBLE-FIRE-GUARD.md.

STEP 1 — RUN DATE
Compute once with `date '+%A %Y-%m-%d'`. Use the date part in every date slot below, verbatim.

STEP 2 — PORTFOLIO PACKET (local files, read-only)
- Properties, parcels, SF and basis: C:\Users\Owner\oxford-command-center\data\snapshots\portfolio.json. Read meta.generatedAt on every run and compute its age against the run date. Never take the age from this text. If the file is more than 7 days old, label it STALE, with that date, in the report's first line.
- Property fact bases: C:\Users\Owner\.claude\data\property-fact-base\*.json. Skip names containing .bak or .pre- and names starting with _. Read each one's parcel IDs, county and tax-bill notes.
- Prior millage lookups, if any exist: outputs of the ora-millage-lookup skill under C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\02_Outputs\.
Build a text packet: one row per property with address, county/state, parcel IDs, building SF, purchase price and date, current assessed value if known (with source), and annual tax if known (with source).

STEP 3 — DISPATCH
Dispatch the tax-appeal-scout agent (subagent_type tax-appeal-scout, pin model opus; this is valuation and legal-deadline work, never below Opus) with:
- the packet and the run date;
- the instruction to verify each candidate's current-cycle filing deadline from a primary county or state source, with the retrieval date;
- the instruction to rank by dollars at stake, and to put any deadline inside 60 days at the top.
If a parcel's county record cannot be reached, the agent reports the gap. Do not guess.

STEP 4 — WRITE
Write C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\02_Outputs\<YYYY-MM-DD>_Tax-Appeal-Candidates_v01.md containing:
- the agent's opening line;
- the ranked candidate table;
- deadlines inside 60 days, as their own section;
- DEADLINE UNCONFIRMED and DATA NEEDED lists;
- the data-freshness line;
- QUESTIONS FOR GABRIEL;
- the hand-off line: "To file, run the tax-appeal skill per parcel."
If a prior *_Tax-Appeal-Candidates_v*.md exists, mark each candidate NEW, CHANGED or UNCHANGED.

STEP 5 — SEND
- Write exactly `ORA tax appeal candidates - <YYYY-MM-DD>` to a temp .txt file.
- Run `powershell -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/outlook-sent-probe.ps1 -SubjectFile <that file>`. Exit 10 = already sent: do not send, but still call complete. Exit 1 = probe failed: fail open and send.
- Send with `powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/send-via-outlook.ps1 -To ggoldberg@oxfordra.net -Subject 'ORA tax appeal candidates - <YYYY-MM-DD>' -BodyFile <summary .txt> -BodyFormat text -Attachment <the .md>`. Lead the body with any deadline inside 60 days.
- On exit 2 or 4, retry once. If it still fails, note the failure at the top of the .md and continue.
- On exit 5 or 6, or any other code, do NOT retry. Flag it loudly, and never resend: exit 6 means the send state is unknown and the message MAY have gone out (rules.md §2).

STEP 6 — CLOSE
Run exactly one of these commands, written literally:
- After a successful send: python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-tax-appeal-scout --block main --run-id <run_id> --period month --email-sent-at <the ISO8601 time of the send>
- After a probe-10 skip, or after a send exit of 5, 6 or any other non-retryable code: the same command WITHOUT --email-sent-at. The message may have gone out, so a later fire must not resend it.
- After a failure before any send attempt, or a send that failed with 2 or 4 twice: python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-tax-appeal-scout --block main --run-id <run_id> --period month --error "<reason>"
Never write Notion or the event log from this task. Never fabricate.