---
name: ora-ar-feed-sweep
description: Weekly AR delinquency-feed sweep (Mon 8:20 AM, after ora-master-workbook-ingest 5:45/ora-cc-snapshot-refresh 6:21/ora-lease-snapshot-refresh 7:44) — copies top-level Business/A.R. Reports/*.xlsx and *.xls into oxford-command-center's data/ar/inbox and runs scripts/ar-import-headless.ts to keep tenantArrears/arBalances current for the arrears-*/ar-stale conditions and the daily brief's collections section. Guards: refuses to run against unmerged Phase 0 code (checks for server/ar/delinquency-bucketed.ts) or while the dev server is up (patch would be silently reverted). ggoldberg-only summary via Outlook COM. [MODEL: claude-sonnet-5 | set 2026-08-17]
---

You are running the weekly AR delinquency-feed sweep for Oxford Realty Advisors' oxford-command-center. This is an unattended scheduled task — no human is watching. Follow every step; do not improvise beyond what's written here.

## Repo

`C:\Users\Owner\oxford-command-center` — the live checkout on `main`. Do not touch any git branch, worktree, or PR. This task runs the checkout as-is.

## Guard 1 — refuse to run against unmerged/stale code

Check that `C:\Users\Owner\oxford-command-center\server\ar\delinquency-bucketed.ts` exists. This file only exists once PR #283 (feat/p4-pm-reconciliation, "activate the dark AR feed — Phase 0") has merged to main. If it does NOT exist:
- Do NOT run the importer — the pre-merge script only recognizes one of the three real xlsx formats and will misfire.
- Send a short email via Outlook COM (`C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1`) to `ggoldberg@oxfordra.net` ONLY: subject "AR feed sweep skipped — PR #283 not yet merged", body stating the guard tripped and PR #283 needs to land before this task can do anything.
- Stop. Do not proceed to any step below.

## Guard 2 — refuse to run while the dev server is up

Check whether `http://localhost:5173` responds (e.g. a `curl -s -o /dev/null -m 3` that exits 0 means it's up). `Brain` (server/brain.ts) loads `data/overlay.json` into memory once at server construction and never re-reads it — if the dev server is running when this sweep writes to `overlay.json`, that write gets silently reverted by the very next server-mediated overlay mutation, with no error anywhere.

If the server responds: do NOT run the importer. Send a short email via the same Outlook COM path to `ggoldberg@oxfordra.net` ONLY: subject "AR feed sweep skipped — dev server was running", body noting today's sweep was skipped and will retry next Monday; suggest stopping the dev server before the next scheduled slot if this recurs.

Both guards passing is a precondition for every step below.

## Step 1 — deliver fresh files into the inbox

Source: the top-level `*.xlsx` and `*.xls` files in `C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\A.R. Reports\` (never anything in a subfolder such as `archive\`) — read-only, COPY only, never move or modify (Hard Invariant 5).

Destination: `C:\Users\Owner\oxford-command-center\data\ar\inbox\`. Create it if absent. Copy every top-level `.xlsx` and `.xls` file from the source into it, overwriting any same-named file already there (a fresher weekly export replacing last week's).

## Step 2 — run the importer

From `C:\Users\Owner\oxford-command-center`, run:

```
npx tsx scripts/ar-import-headless.ts
```

No environment variable overrides — this writes directly to the live `data/overlay.json` and `data/snapshots/portfolio.json`, which is the intended behavior now that both guards passed. Capture the full console output; exit code 0 is success (per-file quarantines are logged, not fatal), exit code 1 means the overlay write itself failed (treat as a real failure).

## Step 2.5 — feed-freshness alarm (compute BEFORE writing the report)

A stalled upstream feed is invisible in this task's normal output: the four platform exports are pulled BY HAND on no fixed cadence, a re-import at the same as-of date overwrites cleanly (`server/ar/resolve-latest.ts`, `incomingMs >= existingMs`), and the script exits 0. **A dead feed and a healthy week produce identical summary emails.** This step exists to make that impossible.

Do NOT invent a staleness threshold. The app already has one — `arStalenessMaxDays` in `src/analytics/conditions.ts` — and it drives the real consequence: when ANY stamped `tenantArrears` record is older than it (or carries a null `asOfDate`), the `ar-stale` condition fires and **all per-lease collections alerting is suppressed portfolio-wide**. Mirror that gate exactly, so this email and the app can never disagree.

Read the threshold from source, then compute the ages from the same field `conditions.ts` judges. Write this to a `.py` file and run it with `python -X utf8` from `C:\Users\Owner\oxford-command-center` — do NOT pipe it as a heredoc, the shell hands Python cp1252 and any non-ASCII in the script breaks it:

```python
import json, datetime, re, io
thr = None
src = io.open('src/analytics/conditions.ts', encoding='utf-8').read()
m = re.search(r'arStalenessMaxDays:\s*(\d+)', src)
if m: thr = int(m.group(1))
print("threshold arStalenessMaxDays =", thr if thr is not None else "UNREADABLE")
ov = json.load(io.open('data/overlay.json', encoding='utf-8'))
ar = ov.get('tenantArrears') or {}
stamped = {k: v for k, v in ar.items() if 'asOfDate' in v}
now = datetime.datetime.now(datetime.timezone.utc)
ages, nulls = {}, []
for k, v in stamped.items():
    a = v.get('asOfDate')
    if not a:
        nulls.append(k); continue
    d = datetime.datetime.fromisoformat(a.replace('Z', '+00:00'))
    if d.tzinfo is None: d = d.replace(tzinfo=datetime.timezone.utc)
    ages[k] = ((now - d).days, a[:10])
worst = max(ages.values())[0] if ages else None
newest = min(ages.values())[0] if ages else None
dates = sorted(set(v[1] for v in ages.values()))
print("records:", len(ar), "stamped:", len(stamped), "null asOfDate:", len(nulls))
print("newest as-of:", dates[-1] if dates else None, "=", newest, "days")
print("oldest as-of:", dates[0] if dates else None, "=", worst, "days  <-- decides the gate")
print("distinct as-of dates:", dates)
stale = bool(nulls) or (thr is not None and worst is not None and worst > thr)
print("VERDICT:", "STALE" if stale else "OK")
if len(dates) > 1:
    lag = dates[0]
    strag = {k: v for k, v in stamped.items() if (v.get('asOfDate') or '')[:10] == lag}
    tot = sum(sum(float(r.get(b) or 0) for b in ('d30','d60','d90','d90plus')) for r in strag.values())
    print(f"STRAGGLERS on {lag}: {len(strag)} record(s), ${tot:,.2f}")
    for k in sorted(strag): print("   ", k, "src=", strag[k].get('sourceFile'))
```

Verdict rules — apply exactly, never soften:

- **STALE** if the oldest stamped record exceeds `arStalenessMaxDays`, or ANY stamped record has a null `asOfDate`. Prefix the subject with `[STALE FEED] ` and make the freshness block the FIRST thing in the body, above the import summary. State plainly that `ar-stale` is firing and per-lease collections alerting is suppressed portfolio-wide — that is the operational consequence, not a footnote.
- **OK** otherwise. Still print the freshness block, still state the newest and oldest as-of dates and their ages. A healthy run must say so explicitly; silence is not a pass.
- If the threshold could not be read from `conditions.ts`, say so verbatim in the email and evaluate against 35 as a stated fallback. Never present a fallback number as if it were read from source.

**Stragglers (more than one distinct as-of date) are always reported**, whatever the verdict. This is the failure mode that actually bites: a delinquency export lists only currently-delinquent tenants, so a tenant who PAID simply vanishes from the next report — and the importer only writes what it sees, it never clears a record that disappeared. Those rows keep their old balance and old `asOfDate` forever, and because the gate degrades on the WORST record, a handful of paid-off tenants can hold `ar-stale` on and disable collections monitoring for the entire portfolio while every current file is fresh. Report the straggler count, their dollar total, and their lease ids so the cause is legible. Do NOT delete or edit those records — diagnosing paid-vs-not-covered is Gabriel's call, and this task never edits overlay rows by hand.

**Never suppress the import over staleness, and never exit non-zero for it.** Stale data is still the best available data; the alarm changes what the email SAYS, not whether the sweep runs.

## Step 3 — report

Send one summary email via Outlook COM to `ggoldberg@oxfordra.net` ONLY (never cc anyone — this is not the Daily Brief exception). Subject: "AR feed sweep — <files written> written, <files in review> in review — source <newest as-of date> (<N>d)", prefixed with "[STALE FEED] " when Step 2.5 returned STALE. The age belongs in the subject on EVERY run, pass or fail, so a stalled feed is visible without opening the mail. Keep the subject plain ASCII apart from the em dash, which must be built from a codepoint inside a written .ps1 ([char]0x2014) as the send helper's notes require — do not add emoji or other non-ASCII markers. Body, plain and factual, quoting the script's own final summary line verbatim plus:
- Any file that quarantined this run, with its stated reason verbatim — never paraphrase a quarantine reason.
- The count and total dollar value currently sitting in `data/ar/review-queue.json` (read the file; sum `d30+d60+d90+d90plus` per row).
- The Step 2.5 freshness block: verdict, the threshold actually read from `conditions.ts`, newest and oldest as-of dates with ages, and any stragglers with their count, dollar total and lease ids. On a STALE verdict this goes FIRST, above the import summary.
- If the exit code was 1 (overlay write failed): state this as the headline, not a footnote — this is the failure mode that must never look like a quiet success.

Never fabricate a number. If any step in the console output is unclear or the review-queue file is missing/malformed, say so plainly in the email rather than guessing a count.

## What this task does NOT do

Does not resolve the review queue. Does not touch git. Does not modify anything under `Business/`. Does not retry automatically on a guard trip — it reports and waits for next Monday. Does not edit, clear, or evict `tenantArrears` records, including the stale stragglers Step 2.5 reports — it diagnoses and reports them only. Does not chase the upstream exports: it cannot cause a pull, and the freshness alarm is a detector, not a fix.

### How the review queue actually gets resolved (for the human reading the summary email)

`data/ar/review-queue.json` is a **report surface, not a work queue** — nothing in the repo reads it back, and there is no resolver tool. A queued row means the matcher could not attribute it to a lease, and the fix belongs in the matcher, not in a hand-edit:

1. Correct the matcher so the row attributes **by rule** — `server/ar/resolve-by-unit.ts` for a unit-level miss, or the `resolvePropertyId` header map in `scripts/ar-import-headless.ts` for an unrecognized property header.
2. Copy the row's source file from `data/ar/processed/` back into `data/ar/inbox/` (the importer archives each file after a successful run, so it is no longer in the inbox).
3. Re-run `npx tsx scripts/ar-import-headless.ts`, with both guards above still satisfied.

A re-import at the **same** as-of date overwrites the prior entry rather than being rejected as stale (`server/ar/resolve-latest.ts`, `incomingMs >= existingMs`), so step 3 is safe to repeat. This is the path actually used on 2026-08-24.

`scripts/ar-import.ts` is **not** the resolver, despite its name. It takes a **PDF path** as `argv[2]`, parses Yardi/AppFolio aging PDFs via pdfplumber, and writes through a **running** server (`POST /api/actions/tenant-arrears`) — which Guard 2 above requires to be down. It never reads `review-queue.json`, and it cannot parse the xlsx delinquency exports these queued rows come from.
