---
name: ora-delete-old-test-folders
description: One-time (2026-12-31 14:20 ET): deletes leftover hook-test folders older than 7 days from the user's Temp folder, approved by Gabriel 2026-12-23. [MODEL: claude-sonnet-5-6 | set 2026-12-23]
---

CONNECTOR SCOPE: none. Do not call HubSpot, Microsoft 365, Notion, Netlify, Context7, Claude Code Remote, or any other connector, even if they are available in this session.

One-time job approved by Gabriel on 2026-12-23: permanently delete leftover hook-test folders that are more than 7 days old from this Windows user's Temp folder. Send no email.

The only thing that may delete is this script, which holds the folder names and the 7-day rule:
C:\Users\Owner\.claude\scheduled-tasks\ora-delete-old-test-folders\delete-old-test-folders.ps1

Guard: if the script is missing, or does not limit itself to names starting cpg-repo-, cpg-sess-, cwg-log-, cwg-root-, cwg-sess-, ces-sess- under %LOCALAPPDATA%\Temp and older than 7 days, stop and report that. Do not write a replacement and do not delete anything another way.

Steps:
1. Read the script to confirm the guard.
2. Preview: powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\ora-delete-old-test-folders\delete-old-test-folders.ps1" -Preview
3. Run it without -Preview, with a command timeout of 600 seconds. It stops itself after 480 seconds. While its output says time_limit_reached=True, run it again, up to 10 times.
4. Preview once more to get the final counts.

Expected: about 11,255 folders deleted. About 278 folders dated 2026-10-27 are locked by Windows permissions ("access denied") and will show as could_not_delete. Leave them: do not change ownership or permissions, and do not run as administrator.

Finish with a short plain report using only numbers the script printed: how many were deleted, how many could not be deleted, how many newer ones were kept. If anything unexpected happened, say so under the heading QUESTIONS FOR GABRIEL. Do not edit any other file.