---
name: ora-listing-syndication-audit
description: Weekly (Wed 13:35 ET) report-only audit: runs the listing-syndication-auditor agent to check every vacant suite is advertised consistently on every channel and nothing leased is still listed, and ranks each vacancy by days vacant and $ at stake with its PM or leasing contact (absorbed ora-vacancy-aging-report 2026-12-24); emails ggoldberg only unless a fresh-source quiet week. Never posts or edits listings. [MODEL: UNVERIFIABLE | set 2026-12-01]
---

CONNECTOR SCOPE: Use only the Microsoft 365, Notion and local Excel MCP connectors (read-only: the live rent roll and the freshness-canon page). Do not call HubSpot, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session. Email goes through the Outlook COM script.

You are running ORA's weekly listing-syndication audit (CC/MCP fleet, Wednesdays 13:35 ET). Added 2026-12-01 when Gabriel directed "schedule the dormant agents": the listing-syndication-auditor agent existed but no task ran it. It answers one question: is every vacant suite advertised, consistently, everywhere it should be, and is anything still listed that has already leased? Sibling work stays where it lives:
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

STEP 2B — VACANCY AGING (added 2026-12-24; was ora-vacancy-aging-report)
Purpose: hold third-party property managers and listing brokers accountable for vacant suites. Compute this yourself; do not hand it to the agent.
CONTACT PLACEHOLDERS (2026-11-13): third-party email addresses in this spec read `[contact Cxx: <role>, see contacts.local.md]`, and third-party phone numbers read `[phone: contacts.local.md Cxx]` (2026-11-14; table at the end of that file), because this repo is public. Resolve each Cxx from `~/.claude/projects/C--Users-Owner-OneDrive---Oxford-Capital-Partners/memory/contacts.local.md` (gitignored, local-only; backup copy at `Claude_Workspace/_private-skills/contacts.local.md`) before matching or addressing anyone. If the file is missing or an id is absent, say so in the report and treat that contact as unknown. Never guess an address.

1. Source: `C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Property Financials\Master Excel Company Wide -- Oxford.xlsx` (never the stale `eric spreadsheets\…Template…` copy), tab `Master Tenant Rent Roll`. Row 2 holds "As of <Month D, YYYY>"; row 5 is the header.
   a. PRIMARY: `C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe` with `PYTHONIOENCODING=utf-8`, openpyxl `load_workbook(path, data_only=True, read_only=True)`. Never save.
   b. FALLBACK on PermissionError (open in Excel): attach READ-ONLY through PowerShell `[Runtime.InteropServices.Marshal]::GetActiveObject('Excel.Application')`, find the workbook whose name starts "Master Excel Company Wide", read `Worksheets('Master Tenant Rent Roll').UsedRange.Value2` (dates are Excel serials, epoch 1899-12-30). Never call Save, never set a cell, never open a second Excel. Record `Workbook.Saved` before and after; report if it flips.
   c. GATE: if neither path reads the tab, OR the row-2 "As of" date is more than 7 days before the run date, OR the parsed row count is outside 100-200, compute NO aging figures. Put `VACANCY AGING NOT COMPUTED: <what failed>` as the first line of the email and carry on with the coverage audit. This always sends; it is never a quiet week.
   Temp files only under `C:\Users\Owner\AppData\Local\Temp\ora-vacancy-report\`. Never name the public website's repo folders in a shell command (a site-write guard blocks the command).
2. In scope: (i) `Occupancy Class` contains "Vacant" or "Holdover", or (ii) `Notice to Vacate` = "Yes" whatever the class. Leave out common-area rows (no tenant name, SF 0) unless they carry a notice, and list those separately as "Non-suite items". Standing exclusion (Gabriel, 2026-09-18): Adkins Towing (2207 Northwood A8) is intentionally month-to-month below market; do not list it, and say in one line that it was excluded. Anibal Morales (2207 Northwood C4) IS in scope (month-to-month and under notice).
3. Per row, SF and annualized exposure = monthly rent x 12 (total it). Then by class:
   a. CURRENTLY VACANT = `Occupancy Class` contains "Vacant" and `Lease End` is not in the future: days vacant = run date minus `Lease End` (blank `Lease End` = "start date unknown", do not compute); last rent/SF and last monthly rent, labelled "last collected rate", never current income; $ at stake to date = last monthly rent x days vacant / 30 (total it).
   b. VACATING SOON = every other row in scope: `Notice to Vacate` = "Yes" but still occupied, or a "Vacant" class with a future `Lease End`. Show the lease-end date and days until (already past while still occupied = "past lease end, still occupied"), and the rent labelled "current monthly rent". Never compute days vacant or $ at stake for these.
   c. "Holdover" with no notice is occupied: list it under Vacating soon marked "holdover".
4. Property manager or leasing contact, from exactly this mapping. Never invent a contact:
 - Morrison Rd, 1100 Rarig Ave, 2800/2802/2822 Banwick Rd, 3034 Westerville Rd, 3540/4595/4601 E 5th Ave (Columbus OH — all Kohr Royer Griffith per `oxford-command-center` finance.sqlite `property_master.property_manager`, which also lists "Sepich" as a KRG property not yet identified in ORA's own naming) → Paul Trautman, Kohr Royer Griffith, [contact C13: Kohr Royer Griffith property manager, see contacts.local.md], P [phone: contacts.local.md C13] / D [phone: contacts.local.md C13]
 - 2203-2207 Northwood Dr (Salisbury MD) → Brady Smith, SVN, [contact C08: SVN broker/PM, see contacts.local.md]
 - 3875-3883 E Livingston Ave, 2002/2018/2022 Zettler Rd (Columbus OH) → Matthew Osowski SIOR, NAI Ohio Equities, [contact C17: NAI Ohio Equities leasing broker, see contacts.local.md], [phone: contacts.local.md C17]
 - 29000 Information Lane (Easton MD, aka "Easton Technology Center") → Civita M. Peters, Director of Portfolio Management, Thomas Park Management, [contact C11: Thomas Park Management property manager, see contacts.local.md], (c) [phone: contacts.local.md C11] / (o) [phone: contacts.local.md C11] (cc colleague Tiffanie Dessau, [contact C12: Thomas Park Management staff, see contacts.local.md]). Leasing agent: Trent Spicer-Davis, SVN, [contact C09: SVN leasing agent, see contacts.local.md] — transactional, not the PM.
 - 9050 Red Branch Rd (Columbia MD) → Steve Seh, CRC Commercial / Community Realty Company, [contact C01: CRC Commercial property manager, see contacts.local.md] — operational PM. Leasing/accounting contact at the same firm: Heather Applegarth, [contact C02: CRC Commercial leasing/accounting, see contacts.local.md] (Gabriel-supplied 2026-09-18, Outlook-verified same day — active two-way thread through 2026-09-09; her own signature reads "Director of Lease Administration / Commercial Property Manager," a fuller title than "leasing/accounting" — flag, don't silently relabel her as a second PM). (Separately, George Renehan, Controller, [contact C03: CRC Commercial controller, see contacts.local.md], [phone: contacts.local.md C01], is CRC's cross-portfolio accounting contact — do not present him as the PM.)
 - 9620 State 350 / 350 Hwy (Raytown MO) → Garrett Alejos, Property Manager, Peak Real Estate, [contact C07: Peak Real Estate property manager, see contacts.local.md], [phone: contacts.local.md C07] (superseded number; do not use the earlier [phone: contacts.local.md C07]). Leasing agent: Wyatt Palmer, [contact C06: Peak Real Estate leasing agent, see contacts.local.md], [phone: contacts.local.md C07] (Gabriel-supplied 2026-09-18, Outlook-verified same day — active two-way thread through 2026-09-17, signature confirms title/firm/phone).
 - 1900 North Broadway (Baltimore MD) → CRC Commercial (same firm as Red Branch) — TWO contacts, both correct (Gabriel ruling 2026-09-22): Steve Seh, Property Manager, CRC Commercial, [contact C01: CRC Commercial property manager, see contacts.local.md] — the property-level PM and the escalation line for vacancy; and George Renehan, Controller, CRC Commercial, [contact C03: CRC Commercial controller, see contacts.local.md], [phone: contacts.local.md C01] — ops/finance/operating statements. List both on this row, each with his role; do not collapse Renehan into "the PM" or drop either.
 - 401 Sunburst Hwy (Cambridge MD), 7658 Fishel Dr N → SELF-MANAGED, confirmed by `oxford-command-center` finance.sqlite `property_master.property_manager = null` for both (corroborated for 401 Sunburst by the Rent Manager/FVC/River Rd platform grouping). Contact = "Self-managed by Gabriel — no PM to notify"; still list the vacancy, just without a PM escalation line.
 - Any OTHER property not listed above → contact = "PM NOT ON FILE — confirm with Gabriel"; do not guess, do not reuse a nearby property's contact.
 If a vacant row's property does not exactly match one of the mapped name patterns above (allow for minor punctuation/suite differences, e.g. "2207 Northwood" matches "2203-2207 Northwood Dr"; "Easton Technology Center" matches "29000 Information Lane"), treat it as unmapped rather than force a match.
5. Join to the agent's coverage matrix by property and unit, and report for each vacant suite how many channels it is on. A suite in one list and not the other is a finding: name it under QUESTIONS FOR GABRIEL, never drop it.
6. Report plain facts only: no re-leasing strategy or rent advice, and no drafts to managers or brokers. A row whose class and notice do not fit item 2 goes under "Needs a rule".

STEP 3 — QUIET-WEEK RULE
The week is QUIET only when ALL of these hold:
- the vacancy list was built from a FRESH source (the live workbook, or a snapshot at most 7 days old);
- it shows zero vacancies and zero notices, and STEP 2B found none in scope;
- zero stale listings were found;
- zero leased-but-still-listed suites were found.

On a quiet week, write the run record (STEP 4) and close the guard, but send NO email.

Anything else sends, including: a STALE source, even one showing zero vacancies (a stale "fully leased" picture is never quiet); a vacancy list that could not be built; and any leased-but-still-listed suite, which can only exist when vacancies are zero, so it must never be silenced.

STEP 4 — WRITE
Write C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\02_Outputs\<YYYY-MM-DD>_Listing-Syndication-Audit_v01.md. Include:
- the vacancy-source freshness line;
- the VACANCY AGING tables from STEP 2B: "Currently vacant" (property, unit, SF, days vacant, last rent/SF, last monthly rent, $ at stake to date, annualized exposure, channels live, contact), most days vacant first, unknown starts last; "Vacating soon" (same, with days until), soonest first; and the properties with no contact on file;
- the agent's output;
- a LEASED-BUT-STILL-LISTED section at the top, if any (these must come down);
- QUESTIONS FOR GABRIEL.
If a prior *_Listing-Syndication-Audit_v*.md exists, mark each suite's coverage as NEW, BETTER, WORSE or UNCHANGED.

STEP 5 — SEND (unless STEP 3 says quiet)
- Write exactly `ORA listing syndication audit - <YYYY-MM-DD>` to a temp .txt file.
- Run `powershell -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/outlook-sent-probe.ps1 -SubjectFile <that file>`. Exit 10 = already sent: do not send, but still call complete. Exit 1 = probe failed: fail open and send.
- Send with `powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/Owner/.claude/scheduled-tasks/_shared/send-via-outlook.ps1 -To ggoldberg@oxfordra.net -Subject 'ORA listing syndication audit - <YYYY-MM-DD>' -BodyFile <summary .txt> -BodyFormat text -Attachment <the .md>`. Lead the body with leased-but-still-listed items, then one summary line (units in scope, total SF, $ at stake to date, annualized exposure, count with no contact on file), then the Currently vacant and Vacating soon rows with channels live and contact, then vacancies that have no coverage. If STEP 2B's gate tripped, its NOT COMPUTED line comes first of all.
- On exit 2 or 4, retry once. If it still fails, note the failure at the top of the .md.
- On exit 5 or 6, or any other code, do NOT retry. Flag it loudly, and never resend: exit 6 means the message MAY have gone out (rules.md §2).

STEP 6 — CLOSE
Run exactly one of these commands, written literally:
- Use complete after a successful send, a probe-10 skip, a quiet week, or a send exit of 5, 6 or any other non-retryable code. In the last case the message may have gone out, so a later fire must not resend it:
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-listing-syndication-audit --block main --run-id <run_id> --period week
- Use fail after a failure before any send attempt, or a send that failed with 2 or 4 twice:
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-listing-syndication-audit --block main --run-id <run_id> --period week --error "<reason>"
Never write Notion or the event log from this task. Never fabricate.