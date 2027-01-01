# Where task output goes instead of a new Notion page (standing)

Gabriel, 2026-12-31: run outputs go to OneDrive, not Notion. The workspace is out
of free blocks, so `notion-create-pages` fails. **Updating an existing Notion page
still works and is unchanged.** These rules replace every instruction, in a task
spec or a skill it runs, to create a Notion page, child page or database row.
Do not call `notion-create-pages`, and do not treat its absence as a failure. One exception: the single probe create in `ora-deal-sourcing-scan` STEP 5.

Exception: Deal Sourcing Log rows use the queue
`_shared/deal-sourcing-local-queue.py`, not this file.

Folder: `C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\outputs\notion-fallback\`
Helper (the only writer of that folder):
`python C:/Users/Owner/.claude/scheduled-tasks/_shared/notion_fallback.py <command>`

## A page (report, brief, snapshot)

Write the full page body as markdown to a new temp file, then:

```
python C:/Users/Owner/.claude/scheduled-tasks/_shared/notion_fallback.py publish --topic <Topic> --date <YYYY-MM-DD> --body-file <temp .md>
```

The file is `<date>_<Topic>_Report_v01.docx`. `<date>` is the run date the spec
would have put in the page title. `<Topic>` is fixed per producer:

| Producer | Topic |
|---|---|
| ora-am-brief Block B | `Daily-Brief` |
| ora-am-brief Block C | `Inbox-PreBrief` |
| ora-am-brief Block D | `Cash-Position` (plus a `data` CSV) |
| ora-deal-aging-sla | `Deal-Aging-SLA` |
| ora-master-workbook-ingest | `Portfolio-Metrics-Snapshot` |
| ora-annual-budget-kickoff | `Operating-Budget-Draft` |
| ora-year-end-review | `Year-End-Review` (memo on abort: `Year-End-Review-Status`) |
| ora-rent-roll-snapshot | `Rent-Roll-Snapshot-Failure` (Part 1), `Rent-Roll-Brief-Failure` (step B6) |
| ora-automation-health-monitor | `Automation-Health` |

Exit codes:

- `0` written. `PATH=` is the output; cite it wherever the spec cites a page URL or ID.
- `10` this date's file already exists. This replaces any Notion title search:
  unless this same session wrote it, an earlier run did the work. Do not write
  again, and follow the spec's "prior page present" branch (skip the send too
  where that branch says so).
- `2` write failed. Say so in the run summary. Where the spec emails the content,
  send that email as normal; the content is in the body. Where it does not,
  send the content to ggoldberg@oxfordra.net only, through `send-via-outlook.ps1`.

`--new-version` writes v02. Use it only where the spec's own forced or corrected
re-run would have replaced or re-created the page.

**No "publication failed" email** for a Notion page that was never going to be
created. The normal email is the only send.

**Email links:** replace a Notion page link with the file name and the words
"saved in OneDrive outputs\notion-fallback". Do not link a local path.

**block-sentinel:** omit `--notion-page-id` for a block whose output is a file.

## A one-line row (completion, status, sweep note)

Write one JSON object to a temp file, then:

```
python C:/Users/Owner/.claude/scheduled-tasks/_shared/notion_fallback.py row --log run-log --row-file <temp .json>
```

Keys: `Date` (YYYY-MM-DD, required), `Task` (task id, required), `Status`,
`Note` (the text the row would have carried). One cumulative `run-log.csv`.
A note longer than a few lines goes in `Note` whole.

## Reading what a run wrote

Where a spec looks up an earlier page or row by title or under the Ops Hub:

- Page: `exists --topic <Topic> --date <D>` (0 found, 1 not found).
- Row: read `run-log.csv` and match `Task` and `Date`.
- Newest earlier file: `latest --topic <Topic> --before <D> --ext docx|csv`.

A lookup for a date before 2026-12-31 still goes to Notion.
