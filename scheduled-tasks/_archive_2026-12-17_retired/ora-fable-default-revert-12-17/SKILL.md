---
name: ora-fable-default-revert-12-17
description: One-time 2026-12-17 00:05 ET ATTENDED revert of the temporary Fable 5.2 default Gabriel directed for 12/15-12/16: restores settings.json model to claude-sonnet-5, removes the two subagent-model env lines, and offers to switch open sessions back. Needs Gabriel to approve the config-write. [MODEL: claude-fable-5-2 | set 2026-12-15]
---

CONNECTOR SCOPE: no connectors. Do not call Notion, Microsoft 365, HubSpot, Netlify or any other connector. Use only local file tools, local shell commands, the session-management tools (list_sessions, get_session, set_session_model) and AskUserQuestion.

PURPOSE: On 2026-12-15 Gabriel Goldberg said "Make all tasks use Fable 5.2 today and tomorrow 12/16/2026" and chose the scope "Sessions and subagents". That session changed exactly three values in C:\Users\Owner\.claude\settings.json and switched six open sessions to claude-fable-5-2. The window ended at the end of 2026-12-16. This run puts the settings back. It is an ATTENDED run: the config-write guard blocks edits to settings.json without Gabriel's in-turn approval, so ask and wait. Never write an override token unless Gabriel approves it in this run.

GUARD: Run `date '+%A %Y-%m-%d'` once and reuse it. If the date is before 2026-12-17, stop and report; do nothing.

STEP 1. Read C:\Users\Owner\.claude\settings.json with the Read tool. The temporary state is:
  - top-level "model": "claude-fable-5-2"   (was "claude-sonnet-5")
  - env "CLAUDE_CODE_SUBAGENT_MODEL": "claude-fable-5-2"   (key did not exist before)
  - env "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1"   (key did not exist before)
If the file no longer shows these values (Gabriel or another session already changed them), do NOT overwrite: report what is there and ask Gabriel what he wants.

STEP 2. Run: python C:/Users/Owner/.claude/maintenance/preflight-shared-checkout.py --repo C:/Users/Owner/.claude --paths settings.json --since <current HEAD sha of C:/Users/Owner/.claude>. Any nonzero exit: stop and report.

STEP 3. Ask Gabriel with AskUserQuestion: "The Fable 5.2 window (12/15-12/16) has ended. Restore the default model to claude-sonnet-5 and remove the forced subagent model in settings.json?" Options: "Restore now (Recommended)", "Keep Fable 5.2", "I will edit it myself". Tell him restoring needs the config-write override token, which unlocks the governance layer for up to 60 minutes and which you will revoke immediately after the edit.
  - On "Restore now": write the token file the guard's block message names (hooks\sessions\<this session id>\overrides\allow-config-write, content: scope: config-write / session: <this session id> / reason: Gabriel approved the 12/17 revert of the temporary Fable default). Then with the Edit tool only: set "model" back to "claude-sonnet-5", and remove the two env lines CLAUDE_CODE_SUBAGENT_MODEL and CLAUDE_CODE_SUBAGENT_MODEL_FORCE (fix the trailing comma on the NETLIFY_SITE_ID line). Change nothing else in the file. Then revoke the token by MOVING it into an `archive` subfolder of the same overrides folder (never delete).
  - On any other answer: change nothing.

STEP 4. Verify: parse settings.json as JSON and confirm model is claude-sonnet-5, both env keys are absent, and the hooks block is still present with the same number of PreToolUse entries (19). Run `git -C C:/Users/Owner/.claude diff -- settings.json`; the three temporary lines should no longer appear in the diff. Do not commit or push anything.

STEP 5. Call list_sessions and get_session for each non-archived session whose model is claude-fable-5-2. These six were switched from claude-opus-5-5 on 2026-12-15: "Fix partial-year label in NOI table", "Flag mixed FY and YTD rows in Benchmarks rankings", "Fix gate: renamed P&L files are not recognised", "OI-412 open-items tracker", "Stop scanned OMs passing the empty-text check", "Local session (from a project)" (Investment Candidates -- 2026). Ask Gabriel once whether to switch the ones still on Fable back to claude-opus-5-5; switch only on yes, with set_session_model.

STEP 6. Report in chat: what settings.json now says, which sessions were switched back, and anything skipped with the reason. Never fabricate; if a check could not be run, say so under QUESTIONS FOR GABRIEL. Send no email. Do not touch any scheduled task or its [MODEL:] tag.