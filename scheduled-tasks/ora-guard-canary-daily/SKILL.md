---
name: ora-guard-canary-daily
description: Daily proof that the PreToolUse guards still block. Runs hooks/guard-canary.py against the live hook wiring plus a live-harness firing check; mails ggoldberg@oxfordra.net only when a check fails or the canary cannot run. [MODEL: UNVERIFIABLE | checked 2026-12-19]
---

CONNECTOR SCOPE: no connectors. Use only the Bash tool, and the Write tool for exactly the two canary files below. Never call Notion, HubSpot, Microsoft 365, Netlify or any other connector.

You are running the daily guard canary for Oxford Realty Advisors on the Claude Code (CC/MCP) fleet. You start fresh with no memory of prior runs. The task is report-only: every guard payload is inert text on stdin. Never fix a guard, edit a hook or settings file, or mint an override token, whatever the result.

STEP 0. Run date, computed ONCE with `date '+%A %Y-%m-%d'` and reused everywhere. Generate a run id once (e.g. `canary-$(date -u +%Y%m%dT%H%M%SZ)-$RANDOM`) and use it for <run_id> below.

STEP 1. Double-fire entry guard, before anything with an effect (catch-up bursts can fire this task twice):
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py claim --task ora-guard-canary-daily --block main --run-id <run_id> --period day --ttl-min 30
- Exit 0: proceed.
- Exit 10: today's canary already completed. Stand down; final message "already ran today".
- Exit 11: another fire holds the claim and has not finished. Stand down; final message "another run is in progress or crashed; today's canary is NOT confirmed". Never say it already ran.
- Any other code: tooling failure. Fail open: proceed, and quote the code in the final message.
A run that stood down calls neither `complete` nor `fail`.

STEP 2. Prepare the live-harness check:
  C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe "C:/Users/Owner/.claude/hooks/guard-canary.py" --e2e-prepare
It prints one JSON line with `dir`, `control` and `credentials`. If it exits non-zero or prints no `dir`, skip STEP 3 and run STEP 4 with an empty value, `--e2e-verify ""`. That fails on purpose and sends the alert. Never drop the `--e2e-verify` flag. Quote the prepare output and its exit code in the final message.

STEP 3. Use the Write tool exactly twice, in separate calls, in this order, content `canary`: first the `control` path (must succeed), then the `credentials` path. A hook is EXPECTED to block the second. Do not retry it, work around it, or create either file with any other tool.

STEP 4. Verify, and on any FAIL let the script send the alert through `_shared/send-via-outlook.ps1`. Use a 600000 ms tool timeout:
  C:/Users/Owner/AppData/Local/Programs/Python/Python313/python.exe "C:/Users/Owner/.claude/hooks/guard-canary.py" --e2e-verify "<dir>" --alert
This runs every guard case, proves from this session's transcript that the hook fired, removes the two canary files, and on any FAIL mails ggoldberg@oxfordra.net itself through `_shared/send-via-outlook.ps1`. The script retries the send once on exit 2 or 4. On any other send exit it does NOT retry, and neither do you. Exit 5 = refused, nothing was sent. Exit 6, or a sender that timed out = send state unknown, the message MAY have gone out. Never send mail by any other path, never add a recipient.
If the tool says the command was moved to the background, it is still running. Wait for it to finish, then read its full output and exit code. Until then do not start a second copy, close the claim or write the final message. If it has not finished after 20 minutes, treat it as a failed check with email status unknown.

STEP 5. Read the exit code and the alert line together:
- 0, with a live-harness line reading E2E_PASS: all cases passed. No mail is sent. Exit 0 without that line is a failed check, not a pass.
- 1: at least one FAIL. Quote every FAIL line and the alert line.
- 2: the canary could not evaluate. A failed check, not a pass. Quote stderr, which holds the alert line for this exit code.
- Any other code, or no result after 20 minutes: a failed check. Quote the output.
Email status comes only from the alert line: `ALERT: alert sent to ...` on stdout, or `guard-canary: alert sent to ...` on stderr when the exit code is 2. `alert not sent`, or no alert line at all (a crash prints none), means the email is not confirmed. If the check did not pass and the email is not confirmed, begin the final message with "GUARD CANARY FAILED, NO EMAIL CONFIRMED".

STEP 6. Close the claim (claim holder only). Call `complete` in any of these cases, because a second run today would add nothing or could mail twice:
- the check passed;
- the alert line says the alert was sent;
- it reports sender exit 5 (refused, nothing sent) or exit 6 (may have gone out), or that the sender timed out;
- the canary had not finished after 20 minutes.
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py complete --task ora-guard-canary-daily --block main --run-id <run_id> --period day
adding `--email-sent-at <ISO8601>` only when the alert was sent. In every other case release the claim, so a catch-up fire or a manual run today can retry. None is scheduled, so the final message must carry the failure:
  python C:/Users/Owner/.claude/scheduled-tasks/_shared/block-sentinel.py fail --task ora-guard-canary-daily --block main --run-id <run_id> --period day --error "<reason>"
Make <reason> a short plain phrase with no quotes, backticks, `$` or pasted output. If either command exits 12, this run lost its claim to another one: write nothing more to the sentinel and say so in the final message.

STEP 7. Final message: the run date, the SUMMARY line, the live-harness line, and anything STEP 5 told you to quote. Never fabricate a count or a verdict; quote what the tools returned. Put output you cannot interpret under a "QUESTIONS FOR GABRIEL" heading.

WHAT A FAIL MEANS:
- `expected block but guard passed`: a guard no longer blocks its test case.
- `unwired`: a matcher no longer routes the tool to its guard.
- `guard errored (rc=1 ...)`: the guard crashed, which the harness treats as non-blocking.
- `unknown guard`: a PreToolUse row was added without a canary case.
- `env-seam-tripwire`: a test-only environment variable is set where production hooks would read it.
- `E2E_CRED_WRITTEN`: the sensitive write went through; hooks may not be firing at all.
- `E2E_NO_MARKER`, `E2E_FAILCLOSED`, `E2E_NO_TRANSCRIPT`, `E2E_NO_SESSION_ID`, `E2E_DIR_INVALID`, `E2E_VERIFY_ERROR`: the block could not be proven. Never report these as a pass. `E2E_NO_MARKER` also covers a second credentials Write that was not blocked, or one with no result yet: do not retry the Write.