---
name: ora-broker-coverage-monthly
description: Monthly (1st, 14:15 ET) report-only WS2 broker coverage check: runs the broker-coverage-scout agent across the 9 focus markets (A/B/C per market vs 5-broker target, cited add-candidates, re-engage list), compares to last month, emails ggoldberg only. Never writes Notion or contacts brokers. [MODEL: UNVERIFIABLE | set 2026-12-01]
---

CONNECTOR SCOPE: Use only the Notion and Microsoft 365 connectors (read-only, through the broker-coverage-scout agent). Do not call HubSpot, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session. Email goes through the Outlook COM script; the report is a local file.

You are running ORA's monthly broker-coverage check (CC/MCP fleet, the 1st of each month at 14:15 ET). Added 2026-12-01 on Gabriel's direction "Schedule the broker coverage scout monthly". It measures Deal Sourcing Expansion Plan WS2 (Notion 4096ecd8-9e59-8150-8417-c1d9a30130e4): 5 A/B-class brokers per focus market, and who would close each gap. It runs the day before ora-broker-touch-cadence (the 2nd) so the re-engage list is current when check-ins are drafted.

HARD RULES
- Report-only. Never create or edit a Notion row (Gabriel adds brokers and changes tiers himself), never draft or send mail to a broker, never contact anyone, never log in or create an account.
- Never fabricate a broker, listing, contact or class. Every add-candidate and every A/B call carries a citation; a gap is reported as a gap.
- Routing: TO ggoldberg@oxfordra.net ONLY, no cc. Send path: Outlook COM via C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1, the sole send path.

STEP 0 — DOUBLE-FIRE ENTRY GUARD (run first, before anything else)
```
python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-broker-coverage-monthly --block main --run-id <run_id> --period month --ttl-min 90
```
- Exit 10: this month's check already ran. Stop and report a normal skip.
- Exit 11: another fire is live. Stand down the same way.
- Exit 0: proceed.
- Any other exit is a tooling failure: fail open, run normally, and put the code in the summary.

STEP 1 — RUN DATE
Compute once with `date '+%A %Y-%m-%d'`. Use the date part in every date slot verbatim.

STEP 2 — DISPATCH
Dispatch the broker-coverage-scout agent (subagent_type broker-coverage-scout, pin model sonnet; read-only research, with no financial, governor or legal decision). The brief carries:
- the run date;
- all nine focus markets from its definition;
- discovery enabled for markets below target.

Ask for its full standard output. If the agent type is unavailable, report the run as FAILED (STEP 6 `fail`). Never improvise its method inline.

STEP 3 — MONTH-OVER-MONTH
If a prior `*_Broker-Coverage_v*.md` exists in the outputs folder below, compare against the newest one: per market, A, B and gap as NEW / BETTER / WORSE / UNCHANGED, and add-candidates already listed last month marked "repeat" (name them, so Gabriel sees who is still not on the roster).

STEP 4 — WRITE
Write C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\02_Outputs\<YYYY-MM-DD>_Broker-Coverage_v01.md with the agent's output and the STEP 3 comparison. Lead with the markets below target and their candidate count.

STEP 5 — SEND
- Write exactly `ORA broker coverage - <YYYY-MM-DD>` to a temp .txt file.
- Run the sent-items probe:
```
powershell -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/outlook-sent-probe.ps1 -SubjectFile <that file>
```
  Exit 10 = already sent: do not send, but still close as complete. Exit 1 = probe failed: fail open and send.
- Send:
```
powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/send-via-outlook.ps1 -To ggoldberg@oxfordra.net -Subject 'ORA broker coverage - <YYYY-MM-DD>' -BodyFile <summary .txt> -BodyFormat text -Attachment <the .md>
```
  The summary leads with markets below target, then the re-engage count.
- On exit 2 or 4, retry once. If it still fails, note the failure at the top of the .md.
- On exit 5 or 6, or any other code, do NOT retry. Flag it loudly, and never resend: exit 6 means the message MAY have gone out (rules.md §2).

STEP 6 — CLOSE (exactly one, written literally)
- After a successful send, a probe-10 skip, or a send exit of 5, 6 or any other non-retryable code (the message may have gone out, so a later fire must not resend):
```
python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-broker-coverage-monthly --block main --run-id <run_id> --period month
```
- After a failure before any send attempt, or a send that failed with 2 or 4 twice:
```
python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-broker-coverage-monthly --block main --run-id <run_id> --period month --error "<reason>"
```
Never write Notion or the event log from this task. Never fabricate.