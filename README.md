# ora-claude-config

[![Full test suite](https://github.com/ZeOoba/ora-claude-config/actions/workflows/full-test-suite.yml/badge.svg)](https://github.com/ZeOoba/ora-claude-config/actions/workflows/full-test-suite.yml)
[![Fleet dead-man](https://github.com/ZeOoba/ora-claude-config/actions/workflows/fleet-deadman.yml/badge.svg)](https://github.com/ZeOoba/ora-claude-config/actions/workflows/fleet-deadman.yml)

Version-controlled backup of the `~/.claude` Claude Code setup that runs Oxford Realty Advisors' (ORA) automation: hook guards, maintenance probes, scheduled-task specs, agents, commands and workflows.

> [!IMPORTANT]
> **This repository is public.** Everything committed here, including history, is world-readable.
> Read [Backup scope](#backup-scope-and-the-opt-in-model) and [Confidentiality](#confidentiality) before tracking a new path.

> [!NOTE]
> **This is a config backup, not an application.** There is no build or deploy. Claude Code, Windows Task Scheduler and GitHub Actions read and run these files directly.

## Contents

- [At a glance](#at-a-glance)
- [Architecture](#architecture)
- [How it works](#how-it-works)
  - [Guard pipeline](#guard-pipeline)
  - [Backup and landing](#backup-and-landing)
  - [Scheduled fleets and dead-man](#scheduled-fleets-and-dead-man)
  - [Pre-push gates](#pre-push-gates)
  - [Detail diagrams](#detail-diagrams)
- [Repository layout](#repository-layout)
- [Hooks and guards reference](#hooks-and-guards-reference)
- [Maintenance scripts](#maintenance-scripts)
- [Backup scope and the opt-in model](#backup-scope-and-the-opt-in-model)
- [Testing and CI](#testing-and-ci)
- [Restoring on a new machine](#restoring-on-a-new-machine)
- [Conventions](#conventions)
- [Confidentiality](#confidentiality)
- [Known caveats](#known-caveats)
- [Further documentation](#further-documentation)

## At a glance

| Question | Answer |
|---|---|
| Where does it run? | One Windows machine. `~/.claude` is both Claude Code's live working folder and a git checkout of this repo. |
| What is tracked? | Only paths named in [`.gitignore`](.gitignore), which ignores everything by default. |
| What stops a bad tool call? | PreToolUse guards, wired in [`settings.json`](settings.json). |
| What stops a bad push? | Three local pre-push gates. Pull requests must also pass `full-test-suite`; direct pushes to `main` run the full suite locally instead. |
| Which scheduled fleet is live? | The Claude Code (CC/MCP) fleet. The Cowork (LAMS) fleet is deliberately dark. |
| Who notices if the machine goes quiet? | A daily GitHub Actions dead-man that reads a heartbeat branch. |
| Where is the memory folder? | On the machine only. It is git-ignored here and copied to a separate private repo. |

## Architecture

```mermaid
flowchart TB
  OWNER(["Owner"]) --> CC["Claude Code<br/>sessions"]
  DESK(["Claude Desktop<br/>scheduler"]) -->|CC fleet tasks| CC
  WIN(["Windows Task<br/>Scheduler"]) --> MAINT
  subgraph HOME["~/.claude"]
    CFG["Instructions<br/>and task specs"]
    MEM[("Memory<br/>local only")]
    GUARD{"Hook<br/>guards"}
    MAINT["Maintenance<br/>scripts"]
  end
  CC -->|loads| CFG
  CC -->|reads, writes| MEM
  CC -->|every tool call| GUARD
  GUARD -->|allowed| TOOLS["Files, shell,<br/>services"]
  MAINT -->|heartbeat, backups| GH[("GitHub<br/>this repo")]
  GH --> ACT["GitHub Actions<br/>tests, dead-man"]

  classDef actor fill:#6e40c9,stroke:#8957e5,color:#ffffff
  classDef code fill:#1f5fa8,stroke:#388bfd,color:#ffffff
  classDef store fill:#1a7f64,stroke:#2ea98a,color:#ffffff
  classDef ext fill:#57606a,stroke:#8b949e,color:#ffffff
  classDef gate fill:#9a5b00,stroke:#d29922,color:#ffffff
  class OWNER,DESK,WIN actor
  class CFG,MAINT code
  class MEM,GH store
  class CC,TOOLS,ACT ext
  class GUARD gate
  style HOME fill:transparent,stroke:#8b949e,stroke-dasharray:4 3
```
<!-- diagram-verified: 2026-12-22 -->

**Colour key:** purple trigger · blue code · green data · grey external · amber check. Later diagrams add red for refused or failed.

Sessions start from the owner or from the Desktop scheduler. Both load the same instructions and pass through the same hook guards before a tool runs. Windows Task Scheduler runs a small set of scripts outside Claude, so monitoring continues when no session is open.

## How it works

### Guard pipeline

```mermaid
flowchart TB
  CALL(["Tool call"]) --> M{"Matchers in<br/>settings.json"}
  M -->|file edits| D["Dispatcher<br/>editwrite chain"]
  M -->|Bash| DB["Dispatcher<br/>bash chain"]
  M -->|other shells| DS["Dispatcher<br/>shell chain"]
  M -->|"MCP, others,<br/>some file edits"| DIR["Direct guard<br/>entries"]
  D --> P
  DB --> P
  DS --> P
  DIR --> P
  subgraph P["Guards by purpose"]
    direction LR
    A["Egress,<br/>autonomy"]
    B["Protected<br/>files"]
    C["Plan, test,<br/>review"]
    E["Git<br/>discipline"]
    F["Shell, text<br/>hygiene"]
  end
  P --> R{"Verdict"}
  R -->|deny| NO["Call refused"]
  R -->|ask| ASK(["Owner confirms"])
  R -->|allow| RUN["Tool runs"]

  classDef actor fill:#6e40c9,stroke:#8957e5,color:#ffffff
  classDef code fill:#1f5fa8,stroke:#388bfd,color:#ffffff
  classDef gate fill:#9a5b00,stroke:#d29922,color:#ffffff
  classDef stop fill:#b62324,stroke:#f85149,color:#ffffff
  class CALL,ASK actor
  class D,DB,DS,DIR,RUN code
  class M,A,B,C,E,F,R gate
  class NO stop
  style P fill:transparent,stroke:#8b949e,stroke-dasharray:4 3
```
<!-- diagram-verified: 2026-12-22 -->

Every settings entry whose matcher fits the tool runs. File edits, Bash and the other shells each go to a dispatcher process that runs an ordered chain of guards. Some guards also have their own direct entries, which cover MCP tools, notebooks and other calls. File edits also reach `workbook-write-guard` and an inline sensitive-file check this way. The `editwrite` and `bash` chains each include guards from all five groups, but not every guard; the `shell` chain covers fewer and relies on direct entries for the rest.

An exit code of 2 refuses the call and stops the chain at once. Decisions returned by several guards in a chain are merged by severity: deny beats ask, and ask beats allow. If a guard file is missing or the chain name is unknown, the dispatcher refuses the call.

**Exact chain order** (from [`hooks/pretooluse-dispatcher.py`](hooks/pretooluse-dispatcher.py)):

| # | `editwrite` | `bash` | `shell` |
|---:|---|---|---|
| | Edit, Write, MultiEdit | Bash | PowerShell, Desktop Commander processes, terminal panel, Windows-MCP |
| 1 | `ora-autonomy-gate` | `ora-autonomy-gate` | `eos-evidence-gate` |
| 2 | `confidentiality-guard` | `confidentiality-guard` | `eos-review-gate` |
| 3 | `eos-plan-gate` | `config-write-guard` | `commit-provenance-guard` |
| 4 | `shared-checkout-guard` | `lint-config-guard` | `worktree-isolation-guard` |
| 5 | `registry-write-guard` | `workbook-write-guard` | `destructive-git-guard` |
| 6 | `config-write-guard` | `eos-evidence-gate` | `memory-orphan-link-guard` |
| 7 | `eos-claude-md-guard` | `eos-review-gate` | `commit-hygiene-guard` |
| 8 | `memory-index-guard` | `commit-provenance-guard` | `env-persist-guard` |
| 9 | `rules-md-guard` | `worktree-isolation-guard` | |
| 10 | `lint-config-guard` | `destructive-git-guard` | |
| 11 | `sensitive-file-guard` | `memory-orphan-link-guard` | |
| 12 | `override-mint-guard` | `commit-hygiene-guard` | |
| 13 | `ascii-only-guard` | `override-mint-guard` | |
| 14 | | `env-persist-guard` | |
| 15 | | `winpath-guard` | |
| 16 | | `rewrite-advisory-guard` | |
| 17 | | `pipe-mask-guard` | |

PowerShell also reaches the autonomy, confidentiality, config, lint-config, workbook and override guards through direct entries. `pipe-mask-guard` stays last in the bash chain because it can rewrite the command, and only a chain that reached the end may do that.

All hook entries are declared in [`hooks/wiring/settings-wiring.toml`](hooks/wiring/settings-wiring.toml). Check both:

```sh
python hooks/pretooluse-dispatcher.py --selfcheck      # every guard file exists; prints the order
python maintenance/render-settings-wiring.py --check   # settings.json matches the wiring table
```

### Backup and landing

```mermaid
flowchart TB
  LIVE[("Live checkout<br/>~/.claude")]
  LIVE -->|config change| WT["Worktree<br/>branch"]
  LIVE -->|daily| OFF["push-live-<br/>backup.py"]
  LIVE -->|memory, every 2 hours| MB["ora-memory-<br/>private-backup"]
  WT --> G{"Pre-push<br/>gates"}
  OFF --> G
  G -->|feature branch| PR["Pull request,<br/>full-test-suite"]
  G -->|live branch| BK[("backup/<br/>live-primary")]
  G -->|gate fails| NO["Push refused"]
  PR --> MAIN[("main")]
  MB --> PRIV["Separate<br/>private repo"]
  MAIN -->|weekly merge-forward| LIVE

  classDef code fill:#1f5fa8,stroke:#388bfd,color:#ffffff
  classDef store fill:#1a7f64,stroke:#2ea98a,color:#ffffff
  classDef ext fill:#57606a,stroke:#8b949e,color:#ffffff
  classDef gate fill:#9a5b00,stroke:#d29922,color:#ffffff
  classDef stop fill:#b62324,stroke:#f85149,color:#ffffff
  class WT,OFF,MB code
  class LIVE,BK,MAIN store
  class PRIV ext
  class G,PR gate
  class NO stop
```
<!-- diagram-verified: 2026-12-22 -->

Changes are made in an isolated git worktree and land through a pull request. The live checkout sits on its own branch, `live/primary-checkout`, so a daily job copies that branch to `backup/live-primary`. A weekly job merges `main` forward into the live checkout. It does not start if local edits overlap, files are staged or another session has a claim, and it backs out of a conflict. The memory folder never enters this repo; its own job copies it to a private one during the day.

The morning heartbeat job also pushes commits waiting in a local `main` checkout, through the same gates. It merges but never rebases or forces.

### Scheduled fleets and dead-man

```mermaid
flowchart TB
  subgraph APP["Claude Desktop, only while it is open"]
    CC["CC/MCP fleet<br/>live"]
    LM["Cowork fleet<br/>dark by ruling"]
  end
  CC --> REG[("Two task<br/>registries")]
  LM --> REG
  subgraph WIN["Windows Task Scheduler"]
    DM["Fleet Dead-Man<br/>daily"]
    HB["Heartbeat Push<br/>daily, 07:30"]
  end
  REG -->|last runs| DM
  REG -->|enabled counts| HB
  DM -->|problem| AL["Alert file on<br/>the desktop"]
  HB -->|GitHub API| BR[("Heartbeat<br/>branch")]
  BR --> GA{"fleet-deadman<br/>14:00 UTC"}
  FL[("Fleet floors")] --> GA
  GA -->|stale, late or low| IS["GitHub issue"]

  classDef code fill:#1f5fa8,stroke:#388bfd,color:#ffffff
  classDef store fill:#1a7f64,stroke:#2ea98a,color:#ffffff
  classDef ext fill:#57606a,stroke:#8b949e,color:#ffffff
  classDef gate fill:#9a5b00,stroke:#d29922,color:#ffffff
  classDef stop fill:#b62324,stroke:#f85149,color:#ffffff
  class CC,HB,DM code
  class REG,BR,FL store
  class LM ext
  class GA gate
  class IS,AL stop
  style APP fill:transparent,stroke:#8b949e,stroke-dasharray:4 3
  style WIN fill:transparent,stroke:#8b949e,stroke-dasharray:4 3
```
<!-- diagram-verified: 2026-12-22 -->

- **CC/MCP fleet (live).** Specs are tracked here as `scheduled-tasks/<id>/SKILL.md`. The live registry, which says what is enabled and when it fires, is not tracked.
- **Cowork (LAMS) fleet (dark).** Its enabled-task floor is 0 by ruling, so the GitHub dead-man accepts silence there and alarms only if its registry disappears. The Windows dead-man does not know about the ruling and still reports this fleet as down, so read the rest of its alert for other problems. The original specs live in OneDrive, but the integrity guard mirrors them into `_scheduled_tasks_backup/`, which is public.
- **Two dead-men.** The Windows task checks from outside Claude. The GitHub Action checks from outside the machine, so it still fires when the machine is off. Its floors come from [`scheduler-stores.json`](maintenance/_shared/scheduler-stores.json).
- **Registration.** Tasks are created or changed only through the supervised scheduled-task tools; `registry-write-guard` refuses hand edits of registry files.
- **Self-healing.** `ora-task-integrity-guard` refreshes two spec mirrors and restores a spec only when the original is missing.
- **Placement.** `CLAUDE.md` sets a cloud-first rule: the desktop fleets are for tasks that need this machine.

Live state is never written into this README. Read it with `python maintenance/fleet-status.py --summary`.

### Pre-push gates

```mermaid
flowchart LR
  P(["git push"]) --> D["1. Doctrine"]
  D --> T["2. Hook tests"]
  T --> S["3. Secret scan"]
  S --> O[("GitHub")]
  D -->|fail| X["Push refused"]
  T -->|fail| X
  S -->|fail| X

  classDef actor fill:#6e40c9,stroke:#8957e5,color:#ffffff
  classDef store fill:#1a7f64,stroke:#2ea98a,color:#ffffff
  classDef gate fill:#9a5b00,stroke:#d29922,color:#ffffff
  classDef stop fill:#b62324,stroke:#f85149,color:#ffffff
  class P actor
  class O store
  class D,T,S gate
  class X stop
```
<!-- diagram-verified: 2026-12-22 -->

A native git `pre-push` shim runs three tracked scripts in order. The shim itself is not version-controlled, so each clone must recreate it.

| Gate | Script | What it checks |
|---|---|---|
| 1. Doctrine | [`git-prepush-doctrine-gate.py`](hooks/git-prepush-doctrine-gate.py) | Checks out the current commit in a scratch worktree and runs `doctrine-integrity-probe.py` on it |
| 2. Hook tests | [`git-prepush-hook-tests-gate.py`](hooks/git-prepush-hook-tests-gate.py) | Light tier for feature branches: tests the diff touches plus a small fixed set. Full tier for `main`, or whenever a light pick cannot be shown to be sound |
| 3. Secret scan | [`git-prepush-confidential-scan.py`](hooks/git-prepush-confidential-scan.py) | Every new commit in the push, including compressed files, for confidential terms and credential patterns. It never prints a confidential term, and refuses the push if it cannot run |

Large test runs queue on a machine-wide lock (`hooks/lib/heavy_lock.py`), so a full-tier push can wait for another session's run.

### Detail diagrams

GitHub renders each file below as a diagram. Its sources are listed in its header.

| File | Shows |
|---|---|
| [`01_hook_lifecycle.mmd`](docs/diagrams/01_hook_lifecycle.mmd) | All six hook events and the markers they leave |
| [`02_prepush_gates.mmd`](docs/diagrams/02_prepush_gates.mmd) | Test-tier choice, then the pull-request check |
| [`03_claim_preflight_flow.mmd`](docs/diagrams/03_claim_preflight_flow.mmd) | Preflight exit codes, claims, worktree and commit |
| [`04_scheduled_fleets.mmd`](docs/diagrams/04_scheduled_fleets.mmd) | Registries, specs, mirrors and the integrity guard |
| [`05_event_log_memory_writers.mmd`](docs/diagrams/05_event_log_memory_writers.mmd) | Writers of the memory folder and its private backup |
| [`06_backup_and_landing.mmd`](docs/diagrams/06_backup_and_landing.mmd) | When the weekly merge-forward runs, blocks or aborts |

## Repository layout

For current file counts, run `git ls-files | cut -d/ -f1 | sort | uniq -c`.

| Path | Purpose |
|---|---|
| [`CLAUDE.md`](CLAUDE.md) | Global operating prompt loaded into every session |
| [`settings.json`](settings.json) | Hook wiring, permissions, model, status line, plugins |
| [`hooks/`](hooks/) | Hook scripts, shared `lib/`, `tests/`, the `wiring/` table and the Netlify CLI shim in `bin/` |
| [`maintenance/`](maintenance/) | Probes, engines and launchers with their tests; `_shared/` config, `_state/` output, `headless/` Task Scheduler twins, `windows-task-xml/` exports, `ora-live/` supervisor backup |
| [`scheduled-tasks/`](scheduled-tasks/) | CC fleet specs, `_shared/` send and double-fire helpers, `_archive_*` folders of retired tasks |
| [`_scheduled_tasks_backup/`](_scheduled_tasks_backup/) | Mirror of task specs, used only to restore a missing one |
| [`agents/`](agents/) | Subagent definitions |
| [`commands/`](commands/) | Slash commands |
| [`skills/`](skills/) | Archived skills and a few helper scripts. Installed skills are ignored here; the source of ORA-built ones is `ZeOoba/ora-skills` |
| [`workflows/`](workflows/) | Multi-agent workflow scripts and prompt-snapshot tests |
| [`mods/`](mods/) | Local plugin marketplace with `ora-ops-panel`, a pane showing fleet health and open decisions |
| [`mcp-servers/`](mcp-servers/) | Two single-file MCP servers: `fred/` and `census/` |
| [`obsidian-fleet-mirror/`](obsidian-fleet-mirror/) | Renders task state into an Obsidian vault |
| [`docs/`](docs/) | Runbook, inventory, authority registry, diagrams, specs and plans |
| [`prompts/`](prompts/) | Standing prompt templates and helpers |
| [`.github/workflows/`](.github/workflows/) | Test suite, dead-man and CI auto-fix |
| [`_archive/`](_archive/) | Superseded config; retired files move here instead of being deleted |

<details>
<summary><strong>Agents, commands and workflows by name</strong></summary>

**Agents, deals and diligence:** `deal-flow-triage`, `deal-recon`, `dd-package-sweep`, `estoppel-reconciler`, `psa-redline-checker`, `underwriting-checker`, `broker-coverage-scout`, `mfg-investment-scout`.

**Agents, leasing and operations:** `renewal-desk`, `lease-abstract-verifier`, `cam-statement-checker`, `listing-channel-scout`, `listing-poster`, `listing-syndication-auditor`, `vacancy-listing-packager`, `noi-opportunity-scout`, `portfolio-anomaly-scout`, `tax-appeal-scout`, `insurance-declaration-checker`.

**Agents, review and verification:** `adversarial-reviewer`, `security-auditor`, `site-qc-reviewer`, `comms-qc-reviewer`, `report-tie-out-checker`, `research-citation-verifier`, `repro-isolator`, `open-items-triage`.

**Commands:** engineering lanes `build`, `debug`, `refactor`, `research`, `ship`, `plan`; session utilities `heavy`, `ram`, `solo`, `handoff`, `open-sessions`, `cleardisk`, `cleardisk-sessions`.

**Workflows:** `cc-audit-army.js`, `cc-eval-plan-premortem.js`, `verified-deal-recon.js`.

</details>

## Hooks and guards reference

Each script's header is the authority on what it does. In the dispatcher chains, `ora-autonomy-gate` and `confidentiality-guard` refuse the call when they cannot run.

| Purpose | Guards |
|---|---|
| Egress and autonomy | `ora-autonomy-gate`, `confidentiality-guard`, `mcp-delete-guard` |
| Protected files | `config-write-guard`, `registry-write-guard`, `lint-config-guard`, `workbook-write-guard`, `sensitive-file-guard`, `override-mint-guard`, `env-persist-guard`, `eos-claude-md-guard`, `rules-md-guard`, `memory-index-guard` |
| Plan, test and review | `eos-plan-gate`, `eos-evidence-gate`, `eos-review-gate` |
| Git discipline | `shared-checkout-guard`, `commit-provenance-guard`, `worktree-isolation-guard`, `destructive-git-guard`, `memory-orphan-link-guard`, `commit-hygiene-guard` |
| Shell and text hygiene | `winpath-guard`, `rewrite-advisory-guard`, `pipe-mask-guard`, `ascii-only-guard` |

<details>
<summary><strong>What each hook does</strong></summary>

| Hook | Role |
|---|---|
| `ora-autonomy-gate` | Keeps a human decision in front of external sends and production site deploys |
| `confidentiality-guard` | Refuses outbound calls that carry confidential deal identifiers |
| `mcp-delete-guard` | Asks or refuses before delete-shaped MCP calls |
| `config-write-guard` | Requires confirmation to change hooks, settings or `CLAUDE.md`; enforces claims on coordination files |
| `registry-write-guard` | Refuses hand edits of scheduled-task registries |
| `lint-config-guard` | Protects existing lint, format and typecheck configs in a sibling repo |
| `workbook-write-guard` | Protects the master workbook |
| `sensitive-file-guard` | Refuses writes to credential and environment files; an inline entry in `settings.json` makes the same check |
| `override-mint-guard` | Stops scheduled or headless sessions from granting themselves an override |
| `env-persist-guard` | Refuses commands that permanently set an environment variable the hooks rely on |
| `eos-claude-md-guard`, `rules-md-guard`, `memory-index-guard` | Enforce size and format rules on `CLAUDE.md`, `rules.md` and the memory index |
| `eos-plan-gate` | Requires a plan before a session makes many code edits |
| `eos-evidence-gate` | Reminds before a commit when no test ran this session |
| `eos-review-gate` | Requires a recorded review before committing high-impact or financial code |
| `shared-checkout-guard` | Warns on edits to a shared checkout that has uncommitted work |
| `commit-provenance-guard` | Stops a commit from sweeping up another live session's files |
| `worktree-isolation-guard` | Requires high-impact commits to come from a worktree |
| `destructive-git-guard` | Refuses git commands that would discard uncommitted work |
| `memory-orphan-link-guard` | Catches a commit whose memory index links a file that is not included |
| `commit-hygiene-guard` | Warns about branch identity and other commit-time slips |
| `winpath-guard` | Refuses Windows paths that Bash would silently corrupt |
| `rewrite-advisory-guard` | Suggests the Edit tool instead of in-place shell rewrites |
| `pipe-mask-guard` | Adds `pipefail` when a pipe would hide a failing test, commit or push |
| `ascii-only-guard` | Keeps files that declare themselves ASCII-only free of other characters |
| `agent-model-tier-warn` | Warns when a high-stakes subagent is dispatched without a suitable model |
| `scheduled-task-update-preguard`, `scheduled-task-update-postguard` | Warn about unsynced spec edits and dropped frontmatter keys |
| `posttooluse-dispatcher` | After Bash: records that a test ran (`eos-gate-sentinel`) and catches up `ora-skills` after a merge |
| `posttooluse-write-dispatcher` | After writes: `commit-provenance-recorder`, `memory-nag-correction`, `eos-plan-marker` |
| `engineering-router` | On each prompt, suggests an engineering lane |
| `repo-freshness`, `active-work-broadcast` | At session start, show how far one sibling repo is behind its `main`, and other sessions' live claims |
| `fleet-session-hook`, `eos-telemetry` | Mirror session activity to Obsidian; record session reliability at the end |
| `hook-timer` | Starts every Python hook in-process and records how long it took |

`guard-canary.py` tests that the guards, as wired, still block. `guard-telemetry-summary.py` summarises guard outcomes and `hook-timing-summary.py` summarises hook latency; neither log stores command text.

`git-precommit-send-lint.py` is a native git pre-commit check on the email rules in task specs, installed from `hooks/precommit-shim.sh`.

</details>

Any exception to a gate needs the owner's confirmation in that session, and is never granted by a scheduled task.

## Maintenance scripts

| Area | Scripts in `maintenance/` |
|---|---|
| Fleet health | `fleet-status.py`, `setup-self-audit.py`, `registry-membership-probe.py`, `task-folder-registration-probe.py`, `spec-liveness-probe.py`, `phantom-dispatch-probe.py`, `state-freshness-probe.py` |
| Doctrine and drift | `doctrine-integrity-probe.py`, `governor-drift-probe.py`, `buybox-drift-probe.py`, `diagram-freshness-probe.py`, `connector-drift-probe.py`, `model-currency-probe.py` |
| Git and landing | `preflight-shared-checkout.py`, `checkout-merge-forward.py`, `safe-push.py`, `verify-push.py`, `live-branch-drift-probe.py`, `cross-repo-wip-scan.py`, `commit-own-edit.py` |
| Backup | `push-live-backup.py`, `scrub-before-optin.py`, `task-folder-backup-completeness-probe.py`, `reference-backup-coverage-probe.py`, `backup-session-context.py` |
| Heartbeat and dead-man | `push-fleet-heartbeat.ps1`, `publish-fleet-heartbeat.py`, `emit-fleet-heartbeat.py`, `fleet-deadman.ps1` |
| Memory | `append-event-log.py`, `rollover-event-log.py`, `allocate-oi-id.py`, `update-memory-index-line.py`, `memory-integrity-probe.py` |
| Windows tasks | `register-windows-backbone.ps1` restores the jobs exported in `windows-task-xml/` |

## Backup scope and the opt-in model

[`.gitignore`](.gitignore) ignores everything at the root, then names each tracked entry with an explicit `!/path` line. Runtime state, credentials, session transcripts, logs, spreadsheets and the memory folder stay out.

`scheduled-tasks/` is tighter still: it tracks each `SKILL.md` plus a per-file list of durable helpers. `scheduled-tasks/_shared/` is never opted in as a folder because it also holds local-only files.

To track a new path:

1. Run `python maintenance/scrub-before-optin.py <path>` and read the report. Continue only on exit 0. Exit 1 means it found something; exit 2 means the confidential-term scan did not run. Check any files listed as not scanned.
2. Add the narrowest `!/...` line that works, with a dated comment saying why.
3. Commit from a worktree. The pre-push scan checks the full diff again.

## Testing and CI

```sh
python hooks/tests/test-<hook>.py                       # one hook test file
python maintenance/test-<script>.py                     # one maintenance test file
python hooks/git-prepush-hook-tests-gate.py --full      # the whole suite, as CI runs it
```

| Workflow | Runs | Does |
|---|---|---|
| [`full-test-suite.yml`](.github/workflows/full-test-suite.yml) | Non-draft pull requests, merged pull requests on `main`, weekly, on demand | Runs the full test gate on Windows. A required check on `main` |
| [`fleet-deadman.yml`](.github/workflows/fleet-deadman.yml) | Daily at 14:00 UTC, on demand | Checks the heartbeat and opens one issue per failure class |
| [`claude-ci-fix.yml`](.github/workflows/claude-ci-fix.yml) | Failed checks, change-requested reviews, certain comments | Asks Claude to push a fix to the pull request |

Direct pushes to `main`, such as the heartbeat job's backup leg, run the full tier locally before they leave the machine. Tests that need a file excluded from git print `CANNOT RUN:` and are skipped in CI and in worktrees.

## Restoring on a new machine

Follow [`docs/MIGRATION_RUNBOOK.md`](docs/MIGRATION_RUNBOOK.md), re-checking each step: it was written for one earlier migration. In outline:

1. **Use the same profile path.** `settings.json` hardcodes the home folder and the Python 3.13 path, so hooks fail under a different profile name.
2. **Clone into `~/.claude`:** `git clone https://github.com/ZeOoba/ora-claude-config.git` into the home directory's `.claude` folder.
3. **Restore what git excludes**, by another route: credentials, `hooks/confidential-terms.json`, `session-context.md`, `statusline-command.py`, the memory folder (from its private repo, which omits files marked local-only), the secret files and environment variables listed in the runbook, and untracked `scheduled-tasks/` helpers. Do not copy the scheduler registries; step 6 rebuilds them.
4. **Recreate the git shims.** Copy the v2 `pre-push` text from the header of `hooks/git-prepush-hook-tests-gate.py`, and copy `hooks/precommit-shim.sh` to `.git/hooks/pre-commit`.
5. **Restore the Windows tasks** with `maintenance/register-windows-backbone.ps1`; run it with `-DryRun` first.
6. **Re-register scheduled tasks** in a supervised session, never by editing registry files.
7. **Verify:**

   ```sh
   python hooks/pretooluse-dispatcher.py --selfcheck
   python maintenance/render-settings-wiring.py --check --live
   python maintenance/fleet-status.py --summary
   python maintenance/setup-self-audit.py
   ```

## Conventions

- **Archive, never delete.** Retired files move to an `_archive` folder.
- **Edit in a worktree.** Before touching a shared checkout, run
  `python maintenance/preflight-shared-checkout.py --repo <checkout> --paths <files> --since <sha>`.
  Exit 0 means go; anything else means stop.
- **Wire guards in two places.** Add a guard to its dispatcher chain and to the wiring table in the same commit.
- **Permissions.** A risky capability needs a `deny` rule or a guard; an `allow` entry alone is not a control.
- **Stamp diagrams.** Update a `diagram-verified` date only after checking that diagram against the code. `maintenance/diagram-freshness-probe.py` reads the stamps here and in `docs/diagrams/`.

## Confidentiality

- The confidential-deal roster belongs only in `hooks/confidential-terms.json` and `session-context.md`. Both are git-ignored.
- `confidential-repos.json` lists repos that need extra care with cloud code review.
- Documentation names the file or mechanism that holds sensitive data, never the data.

## Known caveats

- The live checkout often holds uncommitted work from other sessions. Confirm a file is yours before committing it.
- [`docs/system-inventory.md`](docs/system-inventory.md) is a frozen snapshot from 2026-11-08; the task that refreshed it was retired 2026-12-24.
- A tracked task spec does not mean the task is enabled. Only the live registry shows that.
- Some older documents and file headers still call this repository private. It is public.

## Further documentation

| Document | Covers |
|---|---|
| [`docs/MIGRATION_RUNBOOK.md`](docs/MIGRATION_RUNBOOK.md) | Moving to a new machine |
| [`docs/authority-registry.md`](docs/authority-registry.md) | Which file is authoritative for which fact |
| [`docs/review-lenses.md`](docs/review-lenses.md) | Standing lenses for reviewers |
| [`docs/superpowers/`](docs/superpowers/) | Design specs and plans |
| [`maintenance/headless/CUTOVER.md`](maintenance/headless/CUTOVER.md) | Task Scheduler twins of fleet checks |
| [`scheduled-tasks/_shared/README-DOUBLE-FIRE-GUARD.md`](scheduled-tasks/_shared/README-DOUBLE-FIRE-GUARD.md) | How tasks avoid running twice for one slot |
| [`workflows/README-cc-self-audit.md`](workflows/README-cc-self-audit.md) | Self-audit workflow |
| [`obsidian-fleet-mirror/README.md`](obsidian-fleet-mirror/README.md) | Obsidian mirror |
