# ORA Machine Migration Runbook — new computer (week of 2026-06-15)

Written 2026-06-11 (Phase A of the setup-remediation sprint; audit grade 72/100).
Execute on the NEW machine as Phase B, one section at a time, in order. Re-verify every
fact against live state first — this doc is as-of 2026-06-11. Full sprint context:
`Claude_Workspace/00_Governance/outputs/2026-06-11_claude-setup-audit-rev2-grade-72.md`.

> **Corrections (re-verified 2026-10-06 against `origin/main` 11cce1d).** Two facts below
> have drifted and are corrected in place:
> 1. *Hook command count.* `settings.json` now carries **28 hook `command` entries**
>    across 6 events (plus the `statusLine` command), 27 of which hardcode
>    `C:/Users/Owner/...` paths — not "9". The username-pinning rationale is stronger, not weaker.
> 2. *Push-gate scan scope.* `hooks/git-prepush-confidential-scan.py` (header L1-26) scans
>    `git log -p` over the **pushed range only** — `remote_sha..local_sha` for an existing
>    ref, `origin/<default>..local_sha` for a brand-new ref, the full history only for an
>    orphan branch — not `git log -p --all`. The unbounded scan was retired 2026-07-25
>    because it re-flagged commits already public on `origin/main`. The scan is
>    fail-closed and now also checks credential patterns (`hooks/lib/secret_patterns.py`).
>    The `.git/hooks/pre-push` shim runs three gates in order (doctrine gate, hook-tests
>    gate, then this scan); see README §4a.
> For current counts and layout, prefer `README.md` §3 and `maintenance/fleet-status.py --summary`
> (check its "Generated" stamp first).

## B0. Decisions already made (Gabriel, 2026-06-11)
- **Username: pin `Owner`.** Create the Windows profile as a LOCAL account named `Owner`
  at OOBE so the profile dir is exactly `C:\Users\Owner` (Microsoft-account setup
  auto-derives folder names — do it deliberately, attach the MS account after).
  WHY: 15+ load-bearing hardcoded paths — the hook commands in settings.json (9 as of
  2026-06-11; 28 entries, 27 path-bearing, as of 2026-10-06), the
  integrity-guard engine paths, send-via-outlook.ps1's log path, SKILL.md output paths.
  If the profile dir differs, EVERY hook fails at first session.
- **Backup remote: `ZeOoba/ora-claude-config` (PRIVATE).** Created + pushed 2026-06-11;
  history PURGED to the term-free baseline `7ede278` the same evening (the initial push
  had carried pre-scrub history — 48 term occurrences in old diffs; caught by
  doctrine-integrity-probe check 8, remediated via branch swap, Gabriel-approved), then
  belt-and-suspenders FINISHED same evening: repo deleted + recreated PRIVATE + clean
  main re-pushed, so pre-scrub objects are no longer fetchable by exact SHA (GitHub
  answers 422 "No commit found"; on any future object-gone check expect 404 OR 422 —
  404 means the repo itself is missing). State git preconditions structurally ("main
  has `7ede278` as root commit"), never count-based ("single commit") — clean commits
  accumulate on top of the baseline.
  Confidential terms are scrubbed from all tracked files (verified 0 hits across the
  full live terms list). NEVER commit a deal term to it; the guard test suite derives
  its fixtures from the untracked terms file. **STANDING RULE: any pre-push
  confidentiality gate must scan the full diff (`git log -p`) of every commit being
  pushed, not just the tree — a clean HEAD does not mean a clean push.** (As written
  2026-06-11 this said `git log -p --all`, full history; superseded 2026-07-25 by the
  pushed-range scan described in the Corrections note above. The principle — diffs, not
  the tree — is unchanged.) The pre-purge history lives on
  LOCAL-ONLY branch `archive/pre-purge-20260611` — NEVER push it; exclude it from any
  future remote (it does not migrate via clone; if migrating by disk copy, leave it).

## B1. Provision (in order)
1. Windows local account `Owner` → verify `echo %USERPROFILE%` = `C:\Users\Owner`.
2. Sign into OneDrive → WAIT for FULL hydration of
   `OneDrive - Oxford Capital Partners (1)` — verify `Documents\Claude\Scheduled\` and
   `Claude_Workspace\` are real files, not placeholder stubs (right-click → Always keep
   on this device for both).
3. Install: Claude Desktop, Claude Code, Python 3.x (on PATH — hooks require it),
   Node + npm, git, gh CLI, netlify CLI, Outlook desktop (M365 profile for
   ggoldberg@oxfordra.net — the COM send path needs a configured profile).
3a. Restore the local-script Python environment in ONE SHOT — do not let it fail
    forward script-by-script: `pip install -r` both
    `C:\Users\Owner\.claude\scheduled-tasks\_shared\python-requirements.txt` and
    `C:\Users\Owner\OneDrive - Oxford Capital Partners\Investment Candidates -- 2026\
    requirements.txt` (same pinned Python 3.13 interpreter behind both directories'
    scripts — currently one list, kept in two places for proximity to each script
    set). WHY: the 2026-07-05 migration wiped site-packages and packages were
    reinstalled reactively over the following week as each script first hit
    `ModuleNotFoundError` — `python-docx` wasn't caught until 2026-07-12, blocking
    that week's Owner-Outreach letter pack. Verify with
    `pip show python-docx openpyxl pandas reportlab pypdf` before starting B3.
4. `git clone https://github.com/ZeOoba/ora-claude-config.git C:\Users\Owner\.claude`
   (gh auth login as ZeOoba first).
5. Place SECRETS from the out-of-band transfer (USB/local only — NEVER via git,
   OneDrive, or email):
   - `C:\Users\Owner\.claude\.credentials.json` (15,750 B as of 6/11)
   - `C:\Users\Owner\.claude\hooks\confidential-terms.json` (1,428 B)
   - `C:\Users\Owner\.secrets\anthropic-key.dat` (326 B) and
     `C:\Users\Owner\.secrets\netlify-token.dat` (262 B) — RELOCATED 2026-07-29
     (Phase-2 T11) out of `scheduled-tasks\_shared\`; zero live consumers, kept
     pending Gabriel's rotate-vs-keep ruling (tech.md §7).
   - `FRED_API_KEY` user env var (`setx FRED_API_KEY <value>`) — moved out of
     `.claude.json` plaintext 2026-07-29; the fred MCP server reads os.environ.
   (Sweep on 6/11 confirmed: no other .env*/.dat secrets exist under ~/.claude.)
   NOTE: `scheduled-tasks/` is NOT git-tracked — copy the whole
   `C:\Users\Owner\.claude\scheduled-tasks\` tree (SKILL.mds + _shared + engines)
   from the old machine in the same out-of-band transfer.
5b. **Windows-backbone tasks — ONE COMMAND (added 2026-07-29):** after the clone,
    run `powershell -NoProfile -ExecutionPolicy Bypass -File
    C:\Users\Owner\.claude\maintenance\register-windows-backbone.ps1` — restores all
    6 Task Scheduler jobs (dead-man, heartbeat push, watchdog, both mirrors, nightly
    disk) from the git-tracked XML snapshots in `maintenance\windows-task-xml\`.
    WHY: the 2026-07 migration silently lost TWO of these (ClaudeFleetMirror,
    ORA Nightly Disk Clean); restore-path live-proven 2026-07-29. Also reinstall the
    untracked git pre-push shim per each `hooks/git-prepush-*.py` docstring —
    `setup-self-audit.py` now CRITs on both gaps (prepush-shim / windows-tasks checks).
6. Reinstall plugins per `~/.claude/plugins/installed_plugins.json` (firecrawl,
   superpowers, frontend-design, andrej-karpathy-skills; chrome-devtools stays
   disabled). Marketplaces: claude-plugins-official, chrome-devtools-plugins,
   anthropic-agent-skills, karpathy-skills.
7. Re-auth connectors: claude.ai login (Notion, HubSpot, M365, Netlify connectors are
   account-side — verify each in a session), gh CLI, netlify CLI. Verified gotchas:
   QBO MCP stays dead (Desktop-only doctrine); Zapier stays connected, never routed.

## B2. Scheduled fleets (registries are machine-local AppData — they do NOT migrate)
1. FIRST: open the Desktop app, run `list_scheduled_tasks` on BOTH surfaces (a Code
   session sees the CC store only; a Cowork session sees LAMS). If tasks synced with
   the account, VERIFY real fires instead of re-registering.
2. If empty (expected): re-register every live task via `create_scheduled_task` in a
   supervised session ON THE TARGET SURFACE, one approval per task. JSON-splice is
   PROHIBITED (proven registered-but-unscheduled 2026-06-09). The authoritative
   roster (ids + crons) is the GENERATED block in `~/.claude/session-context.md`.
3. Catch-up doctrine: a cron fires at its time ONLY if the app is open then; otherwise
   tasks burst at next app-open (the global-limit "skips" are that burst hitting the
   dispatcher cap). Keep the Desktop app open with Keep Awake ON on the new machine.
   Tasks that MUST hit their clock → Phase C cloud-routine memo, not a desktop cron.
4. Windows Task Scheduler (the third scheduler): re-create via schtasks per the file
   headers — `maintenance/fleet-deadman.ps1` (daily 07:30) and
   `maintenance/ora-nightly-disk.ps1`.

## B3. Burn-in (48h) — all with command-output evidence

> **STATUS 2026-07-17 — CLOSED.** A same-day concurrent session actually ran all 10 boxes below
> with command-output evidence (confidentiality-guard 125/125, git-prepush-scan 14/14,
> registry-membership-probe exit 0 + 41/41 its own suite, doctrine-integrity/governor-drift/
> memory-integrity all exit 0, deps confirmed, heartbeat fresh, ora-am-brief self-recovery
> confirmed, one-time COM test send confirmed) — superseding an earlier "closed as moot" framing
> that assumed de-facto continuous-use burn-in instead. See project_claude-setup-audit-2026-07-09.md
> for the full evidence trail (this file's boxes were not individually re-ticked here — the
> evidence lives in that memory file, not duplicated into checkboxes on this page).
> Guardrail: do NOT re-run B2 (fleet re-registration) — both fleets already live, would duplicate.

- [ ] Heartbeat updates Notion page 35c6ecd8 at 05:50 + 17:50; GitHub
      `ZeOoba/ora-cowork-watchdog` green. The migration gap WILL trip the 16h alarm
      once — treat as a LIVE TEST of the dead-man chain: confirm the alert reaches
      Gabriel, then clear.
- [ ] `python hooks/tests/test-confidentiality-guard.py` → ALL PASS (term-derived; was
      1149 on 6/11 — the count scales with the terms file, assert ALL PASS not a number)
      BEFORE any egress-capable automation runs. (Fail-closed: if confidential-terms
      .json is missing the guard BLOCKS all egress — placing it is step B1.5.)
- [ ] `python hooks/tests/test-git-prepush-scan.py` → all pass, AND re-install the
      native hook after cloning: write .git/hooks/pre-push per the header of
      hooks/git-prepush-confidential-scan.py (clones do NOT carry .git/hooks).
- [ ] `python maintenance/registry-membership-probe.py` → exit 0, roster regenerated.
- [ ] `python maintenance/test-registry-membership-probe.py` → all pass (19 on 6/11).
- [ ] doctrine-integrity / governor-drift / memory-integrity probes → exit 0.
- [ ] One COM test send to ggoldberg@oxfordra.net — ONLY with Gabriel's explicit
      per-send confirmation; verify `_shared/send-log.txt` writes.
- [ ] ora-am-brief produces + publishes end-to-end; lane-telemetry.jsonl appending.
- [ ] `ora-task-integrity-guard` (CC, 12:45) fires and prints GUARD OK cc=N lams=N.
- [ ] Python dependency restore (B1.3a) verified — `pip show` confirms python-docx,
      openpyxl, pandas, reportlab, pypdf all present at the pinned versions, not just
      documented in the requirements.txt files.

## B4. Old machine decommission
ONLY after every B3 box is checked AND on Gabriel's explicit go. Before wipe: export
anything unsynced (check `git -C ~/.claude status`, OneDrive sync state, Obsidian
vault, `C:\Users\Owner\ora-skills`, `website-canonical`, `oxford-command-center`,
`ora-pm`, `ora-financials-work` — push/copy each). The GitHub watchdog survives the
wipe (cloud-side); `fleet-deadman.ps1` does not (local schtasks — recreated in B2.4).

## Known holds & residuals (carry into Phase C)
- RESOLVED 2026-06-11 (Gabriel ratified "don't need them"): ora-annual-budget-kickoff,
  ora-year-end-review, ora-lender-covenant-tracker, ora-cash-position-snapshot archived
  to _archive_2026-06-11_orphans (no registry entries; guard verified no resurrection).
- LAMS registry still holds disabled entries (scheduled-task-integrity-guard,
  ora-lams-fire-test-20260610, ora-heartbeat-chain-verify-20260611) — remove via the
  Cowork UI (prompt issued to Gabriel 2026-06-11); until then their folders cannot be
  archived (the guard restores them — observed live 2026-06-11).
- RESOLVED 2026-06-11: squeezed-identifier guard gap closed via data fix — 14
  squeezed/hyphenated variants added to the `always` arrays (Gabriel-authorized);
  guard suite re-derived, all surfaces re-proven.
- RESOLVED 2026-06-11: county-parcel-screen counterparty names externalized to
  data/pipeline-guard.local.json (UNTRACKED — must travel in the out-of-band
  transfer with the secrets, B1.5); skill code re-tracked in the backup repo.
- county-parcel-screen is git-UNTRACKED (embeds counterparty names in its never-call
  machinery) — local-only; needs a sanitized backup path (externalize the names to an
  untracked data file, then re-track).
- am-brief mirror-fallback references the retired ora-connector-preflight-guard
  producer (absent mirror = expected; no-mirror branch handles it).
