---
name: ora-listing-syndication-audit
description: Weekly (Wed 13:35 ET) report-only audit: runs the listing-syndication-auditor agent to check every vacant suite is advertised consistently on every channel and nothing leased is still listed; emails ggoldberg only unless a fresh-source quiet week. Never posts or edits listings. [MODEL: UNVERIFIABLE | set 2026-12-01]
---

CONNECTOR SCOPE: Use only the Microsoft 365, Notion and local Excel MCP connectors (read-only: the live rent roll and the freshness-canon page). Do not call HubSpot, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session. Email goes through the Outlook COM script.

You are running ORA's weekly listing-syndication audit (CC/MCP fleet, Wednesdays 13:35 ET). Added 2026-12-01 when Gabriel directed "schedule the dormant agents": the listing-syndication-auditor agent existed but no task ran it. It answers one question: is every vacant suite advertised, consistently, everywhere it should be, and is anything still listed that has already leased? Sibling work stays where it lives:
- ora-vacancy-aging-report (paused) ranks vacancies by $ at stake;
- the listing-channel-scout agent finds new channels;
- the vacancy-listing-packager agent writes listing copy;
- the listing-poster agent posts, only with Gabriel's approval.

HARD RULES
- Read-only. Never post, edit or take down a listing. Never create an account. Never contact a broker, platform or prospect.
- Never fabricate a vacancy, rent, SF or listing URL. A suite that cannot be confirmed vacant is reported as UNCONFIRMED, never listed as vacant. The vacancy-status-gate skill's reconciliation rule applies.
- Routing: TO ggoldberg@oxfordra.net ONLY, no cc. Send path: Outlook COM via C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1, the sole send path.

STEP 0 — DOUBLE-FIRE ENTRY GUARD (run first)
python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-listing-syndication-audit --block main --run-id <run_id> --period week --ttl-min 60
- Exit 10: this week's audit already ran. Stop and report a normal skip.
- Exit 11: another fire is live. Stand down the same way.
- Exit 0: proceed.
- Any other exit is a tooling failure: fail open, run normally, and report the code.
Only the claim holder closes it, with the same --task/--block/--run-id/--period. Contract: _shared/README-DOUBLE-FIRE-GUARD.md.

STEP 1 — RUN DATE
Compute once with `date '+%A %Y-%m-%d'`. Use the date part in every date slot verbatim.

STEP 2 — DISPATCH
Dispatch the listing-syndication-auditor agent (subagent_type listing-syndication-auditor, pin model sonnet; read-only marketing-coverage work, no financial or legal decision). The brief carries:
- the run date;
- the instruction to build the vacancy list from the live Master Workbook rent roll first, and to state its freshness against Notion page 3706ecd8-9e59-813a-b4c7-ecbc2c213fa8;
- the fallback: if the workbook is locked or unreachable, use C:\Users\Owner\oxford-command-center\data\snapshots\portfolio.json, cite meta.generatedAt, compute its age against the run date, and label it STALE when it is more than 7 days old;
- the instruction to include suites with a notice to vacate within 90 days;
- the instruction to read the channel list from C:\Users\Owner\.claude\data\listing-channel-registry.json, plus the five channels already in use;
- the instruction to return its full output: coverage matrix, prioritized fix list, and the 15-minute-per-day posting checklist.

STEP 3 — QUIET-WEEK RULE
The week is QUIET only when ALL of these hold:
- the vacancy list was built from a FRESH source (the live workbook, or a snapshot at most 7 days old);
- it shows zero vacancies and zero notices;
- zero stale listings were found;
- zero leased-but-still-listed suites were found.

On a quiet week, write the run record (STEP 4) and close the guard, but send NO email.

Anything else sends, including: a STALE source, even one showing zero vacancies (a stale "fully leased" picture is never quiet); a vacancy list that could not be built; and any leased-but-still-listed suite, which can only exist when vacancies are zero, so it must never be silenced.

STEP 4 — WRITE
Write C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\02_Outputs\<YYYY-MM-DD>_Listing-Syndication-Audit_v01.md. Include:
- the vacancy-source freshness line;
- the agent's output;
- a LEASED-BUT-STILL-LISTED section at the top, if any (these must come down);
- QUESTIONS FOR GABRIEL.
If a prior *_Listing-Syndication-Audit_v*.md exists, mark each suite's coverage as NEW, BETTER, WORSE or UNCHANGED.

STEP 5 — SEND (unless STEP 3 says quiet)
- Write exactly `ORA listing syndication audit - <YYYY-MM-DD>` to a temp .txt file.
- Run `powershell -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/outlook-sent-probe.ps1 -SubjectFile <that file>`. Exit 10 = already sent: do not send, but still call complete. Exit 1 = probe failed: fail open and send.
- Send with `powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/send-via-outlook.ps1 -To ggoldberg@oxfordra.net -Subject 'ORA listing syndication audit - <YYYY-MM-DD>' -BodyFile <summary .txt> -BodyFormat text -Attachment <the .md>`. Lead the body with leased-but-still-listed items, then with vacancies that have no coverage.
- On exit 2 or 4, retry once. If it still fails, note the failure at the top of the .md.
- On exit 5 or 6, or any other code, do NOT retry. Flag it loudly, and never resend: exit 6 means the message MAY have gone out (rules.md §2).

STEP 6 — CLOSE
Run exactly one of these commands, written literally:
- Use complete after a successful send, a probe-10 skip, a quiet week, or a send exit of 5, 6 or any other non-retryable code. In the last case the message may have gone out, so a later fire must not resend it:
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-listing-syndication-audit --block main --run-id <run_id> --period week
- Use fail after a failure before any send attempt, or a send that failed with 2 or 4 twice:
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-listing-syndication-audit --block main --run-id <run_id> --period week --error "<reason>"
Never write Notion or the event log from this task. Never fabricate.