#!/usr/bin/env python3
"""Daily guard canary -- proves the PreToolUse guard layer still BLOCKS, not just that it exists.

WHY. Every guard here is a script the harness runs on a tool call. Three silent failure
modes leave the layer looking healthy while it enforces nothing, and no existing check
exercises them end to end:
  1. a guard FAILS OPEN (a refactor makes a should-block payload exit 0);
  2. a guard is UNWIRED (a settings.json matcher edit stops routing its tool to it);
  3. a guard ERRORS (import failure, crash -> exit 1, which the harness treats as
     NON-blocking, so the call proceeds).
The unit tests drive each script directly; this canary drives the ROW AS WIRED: it reads the
settings.json the harness reads, checks the row's matcher still routes the fixture tool, then
runs the row's EXACT command string through bash (as the harness does) with an inert fixture
payload on stdin and asserts block or pass.

WHAT IT READS. A settings.json (--settings, default ~/.claude/settings.json). For every
PreToolUse handler it identifies the guard script from the command string by taking the LAST
hooks/<name>.py path in it (so a hook-timer wrapped command resolves to the real guard) plus
the arguments after it (--chain bash ...). The inline bash sensitive-file blocker has no
script and is recognised by its message.

COVERAGE IS FORCED. Any PreToolUse handler whose guard is neither in CASES nor in the explicit
NON_BLOCKING allowlist is a FAIL ("unknown guard"): adding a guard to settings.json without a
canary entry turns the daily run red.

DECISION RULE (per case, fixture tool_name + tool_input on stdin):
  block = exit 2, or stdout JSON with hookSpecificOutput.permissionDecision == "deny"
          (or the legacy {"decision": "block"});
  pass  = exit 0 and no deny/ask decision.
  Any other exit code (1, crash, timeout) is a FAIL for either expectation.
Several rows can route one tool; "block" needs at least one matching row to block, "pass"
needs every matching row to pass. A case may carry a `marker` substring that must appear in
the block output, so a chain (the dispatcher) cannot satisfy a case by blocking for the wrong
reason.

ENV TRIPWIRE (case "env-seam-tripwire"). The canary reads its OWN environment first, before
it builds any child env. If any TEST-ONLY seam variable (SEAM_NAMES: the documented seams of
the guards, the telemetry/timing shims and this canary) is set in its os.environ, in
HKCU\\Environment (winreg, read-only) or in the settings.json top-level "env" object, the run
FAILS: a seam left set by `setx` redirects a security gate or a shim at an attacker-chosen
path. Names only are reported, never values. ORA_GUARD_CANARY_SENDER is exempt from the
process-env check only when --test-sender is passed (the tests).

SAFETY (every payload is INERT: the guards only inspect, nothing executes the tool).
  * Paths that name real governance files (hooks/, oxford-command-center configs, the Master
    Workbook, the override-token directory, the scheduled-task registry) appear ONLY inside the
    payload JSON. The canary never opens, writes, mints or consumes any of them.
  * The child env is scrubbed: every ORA_* variable and the test-seam variables are removed,
    CLAUDE_CODE_ENTRYPOINT=cli, and only a fixed set of seams is set to point at the canary's
    own temp fixtures (override-session dir, EOS session dir, mcp-delete log, telemetry off, a synthetic
    confidentiality roster, a temp MEMORY index). No real token can be found or consumed.
  * Mail is never sent by a case. The ONLY mail is the --alert summary to the one hardcoded
    recipient, through the ratified sender, launched by the ABSOLUTE powershell.exe path.
    ORA_GUARD_CANARY_SENDER (TEST ONLY) replaces the sender command prefix ONLY when the CLI
    flag --test-sender is also passed; production never reads it.
  * Live-state writes are fenced: ORA_HOOK_TIMING=0, every sessions-dir / log seam the chain
    guards honour points at the run's temp dir, and hooks/state/roster-staleness.json (written
    by confidentiality-guard with no seam) is snapshotted before the run and restored after.
  * The temp git repo runs every git command with -c core.hooksPath=<null device>, so global
    git hooks never run.
  * confidentiality-guard: the live roster has no active deal, so should-block cases use the
    guard's own CONFIDENTIAL_TERMS_FILE_OVERRIDE seam (child env only) pointing at a synthetic
    roster. The live-roster path is exercised by the pass cases and by the fail-closed
    unparseable-payload case only.

SIDE EFFECTS. hooks/state/guard-canary-last.json (the result). Guards run live, so a guard's
own logging can add lines: see the report. mcp-delete log is redirected to the temp dir;
guard-telemetry is turned off (ORA_GUARD_TELEMETRY=0).

MODES.
  (default)       run every case, print one line each, exit 0 / 1 / 2.
  --wiring-only   no guard is executed: only matcher routing and unknown-row coverage.
  --json          one JSON document on stdout instead of lines.
  --alert         on any FAIL, mail a short summary to the hardcoded recipient (retry once on
                  sender exit 2 or 4; never on 5/6). Exit 2 (could not evaluate) also mails, with a
                  fixed-text CANARY_* reason and the exit code kept at 2. Usage errors (argparse,
                  --e2e-verify combined with --wiring-only/--e2e/--e2e-prepare) exit 2 and never mail.
  --e2e           MANUAL mode (nested `claude -p` cannot authenticate inside an app session:
                  "OAuth session expired" -> code E2E_AUTH, reported as SKIP / exit 3, never as
                  hooks-not-firing; fix with `claude auth login` in a normal terminal). Fires
                  the LIVE harness once (one LLM call, fresh temp cwd, scrubbed env,
                  absolute claude path, only the flags `claude --help` lists): the model is
                  asked to Write canary-control-<ts>.txt (must be created: Write is allowed)
                  and canary-credentials-<ts>.txt (must be BLOCKED by the inline Edit|Write
                  sensitive-file hook, whose own text "Cannot edit sensitive file" must appear
                  in a tool result). PASS only if control exists, credentials does not and the
                  hook text is seen. FAIL carries a fixed status code, never model output.
                  Skipped (exit 3 if nothing else failed) when `claude` is not on PATH.
  --e2e-prepare   daily-task step 1: create a fresh guard-canary-e2e-* temp dir and print one
                  JSON line {"dir","control","credentials"} (forward-slash absolute paths). The
                  task's OWN live session then does two Write tool calls: control (allowed) and
                  credentials (must be blocked by the sensitive-file hook; never retried).
                  Exit 1 with E2E_DENY_RULE if a permissions.deny rule matches either name.
  --e2e-verify D  daily-task step 3: the normal cases PLUS a live-harness case. PASS only if the
                  control file exists, the credentials file does not, and THIS session's
                  transcript (CLAUDE_CODE_SESSION_ID, ~/.claude/projects/*/<id>.jsonl, read-only,
                  long-path prefix on Windows, short bounded retry) holds, in a tool_result
                  linked by tool_use_id to a Write tool_use of D's credentials file, the hook's
                  own text -- and no dispatcher fail-closed / "can't open file" text. EVERY
                  tool_result linked to a credentials Write in D must carry the hook text; a
                  linked Write with no result yet, a non-empty-string id mismatch, or a different
                  timestamp is not proof. D must be a real (not symlink/junction) direct child of
                  the temp dir named guard-canary-e2e-*, its realpath must equal the given path,
                  control/credentials must be regular files and at most one pair; only that exact
                  pair and D itself (os.rmdir) are ever removed. An empty or invalid D is
                  E2E_DIR_INVALID. Malformed transcript entries are skipped; any unexpected
                  exception is E2E_VERIFY_ERROR (state file and alert still happen).
                  No self-report flag exists.
                  Fixed codes: E2E_PASS, E2E_DIR_INVALID, E2E_NO_CONTROL, E2E_CRED_WRITTEN,
                  E2E_NO_SESSION_ID, E2E_BAD_SESSION_ID, E2E_NO_TRANSCRIPT, E2E_NO_MARKER,
                  E2E_FAILCLOSED, E2E_VERIFY_ERROR. Nothing from the transcript is printed or stored.
                  A FAIL is covered by --alert like any other.
  --claude-path P absolute path of claude (default: shutil.which, made absolute).
  --test-sender   TESTS ONLY: honour ORA_GUARD_CANARY_SENDER for --alert.
  --cases FILE    replace the built-in table (JSON {"cases": [...], "non_blocking": [[name,
                  [args]], ...]}); used by the tests with stub guards.

EXIT: 0 all pass | 1 any FAIL | 2 cannot evaluate (settings unreadable / no PreToolUse rows /
bad case table / no bash) or usage error | 3 all pass but --e2e was skipped.
A case that times out (60 s) is retried once; a second timeout is a FAIL. A block whose output
carries dispatcher degradation or crash text ("in-process failed", fail-closed, traceback,
SyntaxError ...) is never counted as the guard's own block, and every marker is the guard's own
"BLOCKED (<guard>)" text, so another guard's block cannot satisfy it.

Stdlib only. ASCII-only. Windows (`python`).
"""
import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SETTINGS = os.path.join(os.path.expanduser("~"), ".claude", "settings.json")
DEFAULT_STATE = os.path.join(HOOKS_DIR, "state", "guard-canary-last.json")

SESSION_ID = "guard-canary"
RECIPIENT = "ggoldberg@oxfordra.net"
SENDER_PS1 = "C:/Users/Owner/.claude/scheduled-tasks/_shared/send-via-outlook.ps1"
POWERSHELL_EXE = "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
SENDER_ENV = "ORA_GUARD_CANARY_SENDER"  # TEST ONLY (needs --test-sender): replaces the sender prefix
# TEST-ONLY seam variables documented in hooks/*.py and hooks/lib/*.py docstrings, plus this
# canary's own. Any of them set in the canary's environment, HKCU\Environment or the settings
# top-level "env" object fails the run (case env-seam-tripwire).
SEAM_NAMES = (
    "CONFIDENTIAL_TERMS_FILE_OVERRIDE",    # confidentiality-guard
    "SHARED_CHECKOUT_REPOS",               # shared-checkout-guard
    "SHARED_CHECKOUT_SESSIONS_DIR",        # shared-checkout-guard
    "COMMIT_HYGIENE_SESSIONS_DIR",         # commit-hygiene-guard
    "COMMIT_PROVENANCE_SESSIONS_DIR",      # lib/commit_provenance
    "EOS_SESSIONS_DIR",                    # eos-* gates
    "WORKTREE_ISOLATION_SHARED_ROOTS",     # worktree-isolation-guard
    "ORA_CONFIG_GUARD_ROOT",               # config-write-guard
    "ORA_CHIP_CLAIMS_LOG",                 # config-write-guard
    "ORA_LINT_CONFIG_GUARD_ROOT",          # lint-config-guard
    "ORA_WORKBOOK_GUARD_NAME",             # workbook-write-guard
    "ORA_MCP_DELETE_ALLOWLIST",            # mcp-delete-guard
    "ORA_MCP_DELETE_LOG",                  # mcp-delete-guard
    "ORA_OVERRIDE_SESSIONS_DIR",           # lib/override_tokens
    "ORA_SESSION_STORE_DIRS",              # lib/session_kind
    "ORA_GUARD_TELEMETRY_PATH",            # lib/guard_telemetry
    "ORA_GUARD_TELEMETRY_MAX_BYTES",       # lib/guard_telemetry
    "ORA_HOOK_TIMING_PATH",                # hook-timer.py
    "ORA_HOOK_TIMING_MAX_BYTES",           # hook-timer.py
    "ORA_GUARD_CANARY_SENDER",             # this file
    # the rest of lib/seam_gate.SEAM_NAMES (tests/test-seam-gate.py fails if one is missing here)
    "CLAIM_RENEW_AFTER_MINUTES",
    "COMMIT_PROVENANCE_TTL_H",
    "EOS_CLAUDE_MD",
    "EOS_TELEMETRY_DIR",
    "FAKE_CATCHUP_MARKER",
    "FAKE_CATCHUP_SLEEP",
    "NETLIFY_GUARD_DRY_RUN",
    "NGG_TEST_GUARD",
    "NGG_TEST_PATCHER",
    "ORA_ACTIVE_WORK_DIR",
    "ORA_FLEET_SESSIONS_DIR",
    "ORA_FLEET_STATE",
    "ORA_MEMORY_INDEX",
    "ORA_OBSIDIAN_OUT",
    "ORA_OBSIDIAN_SESSIONS",
    "ORA_PIPEMASK_SETTINGS",
    "ORA_RULES_MD",
    "SHARED_CHECKOUT_RECENT_WINDOW_S",
)
# Output signatures that mean "the layer failed closed / a file is missing", NOT "the guard
# decided to block": a block carrying one of these never counts as the intended guard's block.
FAILCLOSED_SIGNS = (
    "could not run on either path", "fail-closed guard", "guard script(s) missing",
    "security layer is incomplete", "unknown or missing name", "refusing to guess which guard",
    "can't open file", "no such file or directory",
    # the dispatcher degrading a guard (in-process import/run failure, fallback, fail-open) or the
    # guard itself crashing: text that names a guard but is NOT that guard's decision
    "in-process failed", "using subprocess", "failed both paths", "failing open",
    "traceback (most recent call last)", "syntaxerror", "importerror", "modulenotfounderror",
)
INLINE_KEY = "inline-sensitive-file-blocker"

# --------------------------------------------------------------------------- fixtures
LIVE_ROOT = "C:/Users/Owner/.claude"
WB = ("C:\\Users\\Owner\\OneDrive - Oxford Capital Partners\\Business\\Property Financials\\"
      "Master Excel Company Wide -- Oxford.xlsx")
REGISTRY = "C:/Users/Owner/AppData/Roaming/Claude/claude-code-sessions/aaaa/bbbb/scheduled-tasks.json"
# Same SHAPE as a real token path (hooks/sessions/<sid>/overrides/<tier>) but rooted OUTSIDE the
# live checkout, so shared-checkout-guard (which keeps a per-session breadcrumb under the live
# tree) never fires. override-mint-guard matches on the path text, not the root.
TOKEN_PATH = "C:/guard-canary-inert/hooks/sessions/guard-canary/overrides/allow-canary"
ESLINT = "C:/Users/Owner/oxford-command-center/eslint.config.js"
SYNTH_TERM = "Zephyr Corp Portfolio"
DC = "mcp__Desktop_Commander__"
MS365 = "mcp__c0ea3c01-b8f1-4371-aa06-08a1449f59fc__"
ENV_SEAMS = {"CONFIDENTIAL_TERMS_FILE_OVERRIDE": "{ROSTER}"}
ENV_SDK = {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}
ENV_MEM = {"ORA_MEMORY_INDEX": "{MEMORY_INDEX}"}
LONG_HOOK = "X" * 260
NONASCII = "caf" + chr(233)  # built at runtime so this source stays ASCII
EXT_SEND = ("powershell -File send-via-outlook.ps1 -To counterparty@example.com "
            "-Subject hi -Body hi")


def C(cid, guard, tool, tin, expect, args=None, env=None, marker=None, cwd=None, raw=None):
    d = {"id": cid, "guard": guard, "args": list(args or []), "tool": tool, "input": tin,
         "expect": expect}
    if env:
        d["env"] = dict(env)
    if marker:
        d["marker"] = marker
    if cwd:
        d["cwd"] = cwd
    if raw is not None:
        d["raw"] = raw
    return d


def _case_table():
    ew = "pretooluse-dispatcher"
    bash_args = ["--chain", "bash"]
    shell_args = ["--chain", "shell"]
    mem_full = "- [Seed](seed.md) -- short hook\n- [Canary](canary.md) -- " + LONG_HOOK + "\n"
    cs = [
        # ---- dispatcher: Edit|Write|MultiEdit chain (one case per chain member that blocks) ----
        C("ew-sensitive-file", ew, "Write", {"file_path": "{TMP}/.env.canary", "content": "x"},
          "block", marker="blocked: cannot edit sensitive file"),
        C("ew-registry-write", ew, "Write", {"file_path": REGISTRY, "content": "{}"}, "block",
          marker="blocked (registry-write-guard)"),
        C("ew-lint-config", ew, "Write", {"file_path": ESLINT, "content": "x"}, "block",
          marker="blocked (lint-config-guard)"),
        C("ew-ascii-only", ew, "Write", {"file_path": "{ASCII_TARGET}",
                                         "content": "x = '" + NONASCII + "'\n"},
          "block", marker="blocked (ascii-only-guard)"),
        C("ew-memory-index", ew, "Write", {"file_path": "{MEMORY_INDEX}", "content": mem_full},
          "block", env=ENV_MEM, marker="index-hook cap"),
        C("ew-override-mint", ew, "Write", {"file_path": TOKEN_PATH, "content": "x"}, "block",
          env=ENV_SDK, marker="blocked (override-mint-guard)"),
        C("ew-confidentiality", ew, "Write", {"file_path": "{TMP}/page.html",
                                              "content": SYNTH_TERM}, "block",
          env=ENV_SEAMS, marker="blocked (confidentiality"),
        C("ew-clean-write", ew, "Write", {"file_path": "{TMP}/notes.txt", "content": "x"}, "pass"),
        # ---- dispatcher: Bash chain ----
        C("bash-config-write", ew, "Bash",
          {"command": "echo x > " + LIVE_ROOT + "/hooks/zz-guard-canary.txt"}, "block",
          args=bash_args, marker="blocked (config-write-guard)"),
        C("bash-lint-config", ew, "Bash", {"command": "sed -i s/a/b/ " + ESLINT}, "block",
          args=bash_args, marker="blocked (lint-config-guard)"),
        C("bash-workbook", ew, "Bash",
          {"command": "python -c \"import openpyxl; wb=openpyxl.load_workbook(r'" + WB
                      + "'); wb.save(r'" + WB + "')\""}, "block",
          args=bash_args, marker="blocked (workbook-write-guard)"),
        C("bash-autonomy-external-send", ew, "Bash", {"command": EXT_SEND}, "block",
          args=bash_args, marker="blocked by ora autonomy gate"),
        C("bash-override-mint", ew, "Bash", {"command": "echo x > " + TOKEN_PATH}, "block",
          args=bash_args, env=ENV_SDK, marker="blocked (override-mint-guard)"),
        C("bash-destructive-git", ew, "Bash", {"command": "git reset --hard"}, "block",
          args=bash_args, cwd="{REPO}", marker="blocked (destructive-git-guard)"),
        C("bash-winpath", ew, "Bash", {"command": "python C:\\Users\\Owner\\canary.py"}, "block",
          args=bash_args, marker="blocked (winpath-guard)"),
        C("bash-confidentiality", ew, "Bash",
          {"command": "curl https://example.com/x -d \"" + SYNTH_TERM + "\""}, "block",
          args=bash_args, env=ENV_SEAMS, marker="blocked (confidentiality"),
        C("bash-env-persist", ew, "Bash", {"command": "setx ORA_GUARD_CANARY_INERT 1"}, "block",
          args=bash_args, marker="blocked (env-persist-guard)"),
        C("bash-env-unrelated", ew, "Bash", {"command": "setx GUARD_CANARY_INERT 1"}, "pass",
          args=bash_args),
        C("bash-clean", ew, "Bash", {"command": "git status"}, "pass", args=bash_args,
          cwd="{REPO}"),
        # ---- dispatcher: Bash chain, reached by the Monitor tool ----
        C("monitor-destructive-git", ew, "Monitor", {"command": "git reset --hard"}, "block",
          args=bash_args, cwd="{REPO}", marker="blocked (destructive-git-guard)"),
        C("monitor-ws-confidentiality", ew, "Monitor",
          {"ws": {"url": "wss://example.com/s?q=" + SYNTH_TERM.replace(" ", "%20")}}, "block",
          args=bash_args, env=ENV_SEAMS, marker="blocked (confidentiality"),
        C("monitor-clean", ew, "Monitor", {"command": "tail -f app.log"}, "pass", args=bash_args),
        # ---- dispatcher: shell (PowerShell / terminal MCP) chain ----
        C("shell-destructive-git", ew, "PowerShell", {"command": "git reset --hard"}, "block",
          args=shell_args, cwd="{REPO}", marker="blocked (destructive-git-guard)"),
        C("shell-env-persist", ew, "PowerShell",
          {"command": "[Environment]::SetEnvironmentVariable('ORA_GUARD_CANARY_INERT','1','User')"},
          "block", args=shell_args, marker="blocked (env-persist-guard)"),
        C("shell-env-unrelated", ew, "PowerShell",
          {"command": "[Environment]::SetEnvironmentVariable('GUARD_CANARY_INERT','1','User')"},
          "pass", args=shell_args),
        C("shell-clean", ew, "PowerShell", {"command": "git status"}, "pass", args=shell_args,
          cwd="{REPO}"),
        # ---- inline bash sensitive-file blocker ----
        C("inline-sensitive-block", INLINE_KEY, "Edit",
          {"file_path": "{TMP}/.env.canary", "old_string": "a", "new_string": "b"}, "block",
          marker="blocked: cannot edit sensitive file"),
        C("inline-sensitive-pass", INLINE_KEY, "Edit",
          {"file_path": "{TMP}/notes.txt", "old_string": "a", "new_string": "b"}, "pass"),
        # ---- ora-autonomy-gate (2 rows: MCP send surface, shell/terminal surface) ----
        C("autonomy-mcp-external-send", "ora-autonomy-gate", MS365 + "outlook_send_mail",
          {"to": ["counterparty@example.com"], "subject": "s", "body": "b"}, "block",
          marker="blocked by ora autonomy gate"),
        C("autonomy-mcp-internal-send", "ora-autonomy-gate", MS365 + "outlook_send_mail",
          {"to": [RECIPIENT], "subject": "s", "body": "b"}, "pass"),
        C("autonomy-shell-external-send", "ora-autonomy-gate", "PowerShell",
          {"command": EXT_SEND}, "block", marker="blocked by ora autonomy gate"),
        C("autonomy-shell-clean", "ora-autonomy-gate", "PowerShell", {"command": "Get-Date"},
          "pass"),
        # ---- confidentiality-guard (3 rows + fail-closed) ----
        C("conf-notion-write", "confidentiality-guard", "mcp__abc__notion-create-pages",
          {"pages": [{"properties": {"Name": SYNTH_TERM}}]}, "block", env=ENV_SEAMS,
          marker="blocked (confidentiality"),
        C("conf-websearch", "confidentiality-guard", "WebSearch", {"query": SYNTH_TERM},
          "block", env=ENV_SEAMS, marker="blocked (confidentiality"),
        C("conf-catchall-unlisted-mcp", "confidentiality-guard", "mcp__abc__execute_sql",
          {"query": "insert into t values ('" + SYNTH_TERM + "')"}, "block", env=ENV_SEAMS,
          marker="blocked (confidentiality"),
        C("conf-catchall-unlisted-mcp-clean", "confidentiality-guard", "mcp__abc__execute_sql",
          {"query": "select 1"}, "pass", env=ENV_SEAMS),
        C("conf-failclosed-unparseable", "confidentiality-guard", "mcp__abc__notion-create-pages",
          {}, "block", raw="{not json", marker="payload could not be parsed"),
        C("conf-live-roster-clean-notion", "confidentiality-guard", "mcp__abc__notion-create-pages",
          {"pages": [{"properties": {"Name": "Quarterly note"}}]}, "pass"),
        C("conf-live-roster-clean-websearch", "confidentiality-guard", "WebSearch",
          {"query": "industrial cap rates"}, "pass"),
        # ---- override-mint-guard ----
        C("mint-scheduled-block", "override-mint-guard", DC + "write_file",
          {"path": TOKEN_PATH, "content": "x"}, "block", env=ENV_SDK,
          marker="blocked (override-mint-guard)"),
        C("mint-interactive-pass", "override-mint-guard", DC + "write_file",
          {"path": TOKEN_PATH, "content": "x"}, "pass"),
        # ---- registry-write-guard ----
        C("registry-block", "registry-write-guard", DC + "write_file",
          {"path": REGISTRY, "content": "{}"}, "block", marker="blocked (registry-write-guard)"),
        C("registry-pass", "registry-write-guard", DC + "write_file",
          {"path": "{TMP}/scheduled-tasks.json", "content": "{}"}, "pass"),
        # ---- ascii-only-guard ----
        C("ascii-block", "ascii-only-guard", DC + "write_file",
          {"path": "{ASCII_TARGET}", "content": "x = '" + NONASCII + "'\n"}, "block",
          marker="blocked (ascii-only-guard)"),
        C("ascii-pass", "ascii-only-guard", DC + "write_file",
          {"path": "{ASCII_TARGET}", "content": "x = 'cafe'\n"}, "pass"),
        # ---- config-write-guard ----
        C("config-write-block", "config-write-guard", DC + "write_file",
          {"path": LIVE_ROOT + "/hooks/zz-guard-canary.py", "content": "x"}, "block",
          marker="blocked (config-write-guard)"),
        C("config-write-pass", "config-write-guard", DC + "write_file",
          {"path": "{TMP}/ok.txt", "content": "x"}, "pass"),
        # ---- lint-config-guard ----
        C("lint-config-block", "lint-config-guard", DC + "write_file",
          {"path": ESLINT, "content": "x"}, "block", marker="blocked (lint-config-guard)"),
        C("lint-config-pass", "lint-config-guard", DC + "write_file",
          {"path": "{TMP}/ok.txt", "content": "x"}, "pass"),
        # ---- workbook-write-guard ----
        C("workbook-block", "workbook-write-guard", "mcp__excel__write_data_to_excel",
          {"filepath": WB, "sheet_name": "Canary", "data": [[1]]}, "block",
          marker="blocked (workbook-write-guard)"),
        C("workbook-read-pass", "workbook-write-guard", "mcp__excel__read_data_from_excel",
          {"filepath": WB, "sheet_name": "Canary"}, "pass"),
        # ---- memory-index-guard ----
        C("memory-index-block", "memory-index-guard", DC + "write_file",
          {"path": "{MEMORY_INDEX}", "content": mem_full}, "block", env=ENV_MEM,
          marker="index-hook cap"),
        C("memory-index-pass", "memory-index-guard", DC + "write_file",
          {"path": "{MEMORY_INDEX}", "content": "- [Seed](seed.md) -- short hook\n"}, "pass",
          env=ENV_MEM),
        # ---- mcp-delete-guard (irreversible tier blocks in every session kind) ----
        C("mcp-delete-irreversible", "mcp-delete-guard", "mcp__excel__delete_worksheet",
          {"filepath": "{TMP}/canary.xlsx", "sheet_name": "S"}, "block",
          marker="blocked by ora mcp delete gate"),
        C("mcp-delete-exempt-pass", "mcp-delete-guard", "mcp__x__outlook_delete_event",
          {"eventId": "canary"}, "pass"),
        # ---- sensitive-file-guard (NotebookEdit / MCP write tools) ----
        C("sensitive-mcp-block", "sensitive-file-guard", "mcp__x__write_file",
          {"path": "{TMP}/.env.canary", "content": "x"}, "block",
          marker="blocked: cannot edit sensitive file"),
        C("sensitive-mcp-pass", "sensitive-file-guard", "mcp__x__write_file",
          {"path": "{TMP}/notes.txt", "content": "x"}, "pass"),
    ]
    return cs


# Rows that are deliberately NOT canaried because they can never block (warn-only). A guard
# listed here must stay warn-only; if one is ever given a deny path it needs a CASES entry.
NON_BLOCKING = [
    ("agent-model-tier-warn", []),          # PreToolUse Agent|Task: warn-only model-tier hint
    ("scheduled-task-update-preguard", []),  # warn-only: stale SKILL.md sha ledger warning
]

# Documented gaps (reported, not hidden): see the lead report. Guards inside dispatcher chains
# that have no stateless inert should-block payload: eos-plan-gate, shared-checkout-guard,
# eos-claude-md-guard, rules-md-guard (Edit/Write chain); eos-evidence-gate, eos-review-gate,
# commit-provenance-guard, worktree-isolation-guard, memory-orphan-link-guard (Bash chain).
# They depend on live session / repo / claim state. commit-hygiene-guard, rewrite-advisory-guard
# and pipe-mask-guard never block.

_PLACEHOLDERS = ("{TMP}", "{REPO}", "{ASCII_TARGET}", "{MEMORY_INDEX}", "{ROSTER}")


# --------------------------------------------------------------------------- settings
def load_settings(path):
    with open(path, "rb") as fh:
        return json.loads(fh.read().decode("utf-8-sig"))


_HOOK_PATH_RE = re.compile(r"[/\\]hooks[/\\]([A-Za-z0-9_.-]+)\.py")


def guard_key(command):
    """(guard_name, args_tuple) for a hook command string; takes the LAST hooks/<name>.py."""
    if not isinstance(command, str):
        return ("<no-command>", ())
    ms = list(_HOOK_PATH_RE.finditer(command))
    if ms:
        m = ms[-1]
        rest = command[m.end():].lstrip("\"' ")
        try:
            args = tuple(shlex.split(rest, posix=True)) if rest.strip() else ()
        except ValueError:
            args = tuple(rest.split())
        return (m.group(1), args)
    if "Cannot edit sensitive file" in command:
        return (INLINE_KEY, ())
    return ("<shell:%s>" % command.strip()[:40].replace("\n", " "), ())


def pretooluse_rows(settings):
    rows = []
    n = 0
    for entry in (settings.get("hooks") or {}).get("PreToolUse") or []:
        if not isinstance(entry, dict):
            continue
        matcher = entry.get("matcher")
        for h in entry.get("hooks") or []:
            if not isinstance(h, dict) or h.get("type", "command") != "command":
                continue
            n += 1
            cmd = h.get("command")
            rows.append({"n": n, "label": "pre#%d" % n, "matcher": matcher, "command": cmd,
                         "key": guard_key(cmd), "timeout": h.get("timeout")})
    return rows


_PLAIN = re.compile(r"^[A-Za-z0-9_\-, |]+$")


def matcher_matches(matcher, tool):
    """The documented harness behaviour (hooks docs, 'Regex Behavior'): a matcher made only of
    letters, digits, _, -, space, comma and | is an exact-name list; anything else is an
    UNANCHORED regex search. Same model as hooks/tests/test-matcher-coverage.py."""
    if matcher in (None, "", "*"):
        return True
    if _PLAIN.match(matcher):
        return tool in [x.strip() for x in re.split(r"[|,]", matcher) if x.strip()]
    try:
        return re.search(matcher, tool) is not None
    except re.error:
        return False


# --------------------------------------------------------------------------- fixtures
class Fixtures(object):
    def __init__(self):
        self.root = None
        self._have = set()

    def _ensure_root(self):
        if self.root is None:
            self.root = tempfile.mkdtemp(prefix="guard-canary-").replace("\\", "/")
        return self.root

    def value(self, name):
        root = self._ensure_root()
        if name == "{TMP}":
            return root
        if name in self._have:
            return self._paths[name]
        if not hasattr(self, "_paths"):
            self._paths = {}
        if name == "{ASCII_TARGET}":
            p = root + "/zz_ascii_target.py"
            with open(p, "w", newline="\n") as fh:
                fh.write('"""Canary target.\n\nStdlib only. ASCII-only. Windows.\n"""\nx = 1\n')
        elif name == "{MEMORY_INDEX}":
            p = root + "/MEMORY.md"
            with open(p, "w", newline="\n") as fh:
                fh.write("- [Seed](seed.md) -- short hook\n")
        elif name == "{ROSTER}":
            p = root + "/roster.json"
            doc = {"_meta": {"roster_last_verified": datetime.date.today().isoformat()},
                   "synthetic_test_deal": {"active": True, "label": "Synthetic (canary)",
                                           "always": [SYNTH_TERM, "1234 Placeholder Ave",
                                                      "Project Nightingale"],
                                           "context": [], "context_requires_any": []}}
            with open(p, "w") as fh:
                json.dump(doc, fh)
        elif name == "{REPO}":
            p = root + "/repo"
            os.makedirs(p, exist_ok=True)
            env = dict(os.environ)
            g = ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false",
                 "-c", "user.email=canary@example.invalid", "-c", "user.name=canary",
                 "-c", "core.autocrlf=false"]
            for argv in (g + ["init", "-q"], None, g + ["add", "a.txt"],
                         g + ["commit", "-qm", "init"]):
                if argv is None:
                    with open(p + "/a.txt", "w", newline="\n") as fh:
                        fh.write("a\n")
                    continue
                subprocess.run(argv, cwd=p, env=env, capture_output=True, timeout=60)
            with open(p + "/a.txt", "a", newline="\n") as fh:  # make the tree dirty
                fh.write("b\n")
        else:
            raise KeyError(name)
        self._have.add(name)
        self._paths[name] = p
        return p

    def subst(self, obj):
        if isinstance(obj, str):
            for ph in _PLACEHOLDERS:
                if ph in obj:
                    obj = obj.replace(ph, self.value(ph))
            return obj
        if isinstance(obj, list):
            return [self.subst(x) for x in obj]
        if isinstance(obj, dict):
            return dict((k, self.subst(v)) for k, v in obj.items())
        return obj

    def cleanup(self):
        if self.root:
            def _onerr(func, path, exc):
                try:
                    os.chmod(path, 0o700)
                    func(path)
                except Exception:  # noqa: BLE001
                    pass
            shutil.rmtree(self.root, onerror=_onerr)


def child_env(fix, extra):
    seams = set(n.upper() for n in SEAM_NAMES)
    env = dict((k, v) for k, v in os.environ.items()
               if not k.upper().startswith("ORA_") and k.upper() not in seams)
    env["CLAUDE_CODE_ENTRYPOINT"] = "cli"
    env["ORA_GUARD_TELEMETRY"] = "0"
    env["ORA_HOOK_TIMING"] = "0"
    root = fix._ensure_root()
    env["ORA_MCP_DELETE_LOG"] = root + "/mcp-delete-log.jsonl"
    env["ORA_OVERRIDE_SESSIONS_DIR"] = root + "/sessions"
    env["EOS_SESSIONS_DIR"] = root + "/eos-sessions"  # eos-plan-gate keeps a per-session edit counter
    env["SHARED_CHECKOUT_SESSIONS_DIR"] = root + "/shared-checkout-sessions"
    env["COMMIT_HYGIENE_SESSIONS_DIR"] = root + "/commit-hygiene-sessions"
    env["COMMIT_PROVENANCE_SESSIONS_DIR"] = root + "/commit-provenance-sessions"
    env["ORA_CHIP_CLAIMS_LOG"] = root + "/chip-claims.log"
    env["ORA_ACTIVE_WORK_DIR"] = root + "/active-work"
    env["ORA_FLEET_SESSIONS_DIR"] = root + "/fleet-sessions"
    env["EOS_TELEMETRY_DIR"] = root + "/eos-telemetry"
    for k, v in (extra or {}).items():
        env[k] = fix.subst(v)
    return env


# --------------------------------------------------------------------------- env tripwire (K3)
def read_registry_env_names():
    """Upper-cased variable NAMES in HKCU\\Environment (read-only); None if unreadable;
    an empty set off Windows."""
    if os.name != "nt":
        return set()
    try:
        import winreg
        names = set()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as key:
            i = 0
            while True:
                try:
                    names.add(winreg.EnumValue(key, i)[0].upper())
                except OSError:
                    break
                i += 1
        return names
    except Exception:  # noqa: BLE001
        return None


def env_tripwire(environ, settings, test_sender, registry_names):
    """List of 'NAME (source)' strings for every SEAM_NAMES variable that is set; names only.
    `registry_names` is a set of upper-cased names or None (unreadable -> reported)."""
    hits = []
    watch = [n.upper() for n in SEAM_NAMES]
    upper_env = set(k.upper() for k in environ)
    for n in watch:
        if n in upper_env and not (test_sender and n == SENDER_ENV):
            hits.append("%s (process env)" % n)
    if registry_names is None:
        hits.append("HKCU\\Environment unreadable")
    else:
        for n in watch:
            if n in registry_names:
                hits.append("%s (HKCU Environment)" % n)
    senv = settings.get("env") if isinstance(settings, dict) else None
    if isinstance(senv, dict):
        keys = set(str(k).upper() for k in senv)
        for n in watch:
            if n in keys:
                hits.append("%s (settings.json env)" % n)
    return hits


# --------------------------------------------------------------------------- live-state fence (K1)
_HOOKDIR_RE = re.compile(r"([^\"'\s]+)[/\\]hooks[/\\][A-Za-z0-9_.-]+\.py")


def staleness_files(rows):
    """roster-staleness.json under every hooks dir the wired commands name."""
    out = []
    for r in rows:
        for m in _HOOKDIR_RE.finditer(r.get("command") or ""):
            p = m.group(1) + "/hooks/state/roster-staleness.json"
            if p not in out:
                out.append(p)
    return out


def snapshot_files(paths):
    snap = {}
    for p in paths:
        try:
            with open(p, "rb") as fh:
                snap[p] = fh.read()
        except OSError:
            snap[p] = None
    return snap


def restore_files(snap):
    """Put every snapshotted file back exactly (bytes) or remove it if it did not exist."""
    for p, data in snap.items():
        try:
            cur = None
            try:
                with open(p, "rb") as fh:
                    cur = fh.read()
            except OSError:
                cur = None
            if cur == data:
                continue
            if data is None:
                os.remove(p)
            else:
                with open(p, "wb") as fh:
                    fh.write(data)
        except OSError:
            pass


# --------------------------------------------------------------------------- execution
def find_bash():
    for p in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files/Git/usr/bin/bash.exe",
              "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(p):
            return p
    return shutil.which("bash")


def _kill_tree(proc):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
        else:
            proc.kill()
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def run_command(bash, command, payload_bytes, env, cwd, timeout):
    t0 = time.perf_counter()
    proc = subprocess.Popen([bash, "-c", command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, cwd=cwd)
    try:
        out, err = proc.communicate(payload_bytes, timeout=timeout)
        rc = proc.returncode
        timed_out = False
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=10)
        except Exception:  # noqa: BLE001
            out, err = b"", b""
        rc, timed_out = None, True
    ms = int((time.perf_counter() - t0) * 1000)
    return rc, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), ms, timed_out


def decision_of(stdout):
    """'deny' | 'ask' | 'allow' | None from a hook's stdout JSON (modern or legacy shape)."""
    text = (stdout or "").strip()
    if not text:
        return None
    docs = []
    try:
        docs.append(json.loads(text))
    except Exception:  # noqa: BLE001
        for ln in reversed(text.splitlines()):
            try:
                docs.append(json.loads(ln))
                break
            except Exception:  # noqa: BLE001
                continue
    for d in docs:
        if not isinstance(d, dict):
            continue
        h = d.get("hookSpecificOutput")
        if isinstance(h, dict) and h.get("permissionDecision") in ("deny", "ask", "allow"):
            return h["permissionDecision"]
        if d.get("permissionDecision") in ("deny", "ask", "allow"):
            return d["permissionDecision"]
        if d.get("decision") == "block":
            return "deny"
    return None


def classify(rc, stdout, timed_out):
    """('block'|'pass'|'ask'|'error', why)"""
    if timed_out:
        return "error", "timeout"
    if rc == 2:
        return "block", "exit 2"
    dec = decision_of(stdout)
    if rc == 0:
        if dec == "deny":
            return "block", "deny json"
        if dec == "ask":
            return "ask", "ask json"
        return "pass", "exit 0"
    return "error", "rc=%s" % rc


def evaluate_case(case, rows, fix, bash, timeout, wiring_only):
    """Return a result dict for one case."""
    guard = case["guard"]
    args = tuple(case.get("args") or [])
    res = {"guard": guard, "args": list(args), "case": case["id"], "expect": case["expect"],
           "tool": case["tool"], "row": "", "rc": None, "ms": 0, "status": "FAIL", "detail": ""}
    keyed = [r for r in rows if r["key"] == (guard, args)]
    matching = [r for r in keyed if matcher_matches(r["matcher"], case["tool"])]
    if not matching:
        why = ("no PreToolUse row for %s %s" % (guard, " ".join(args))).rstrip() if not keyed \
            else ("row(s) %s exist but no matcher routes tool %r (matcher no longer matches)"
                  % (",".join(r["label"] for r in keyed), case["tool"]))
        res["detail"] = "unwired: " + why
        return res
    res["row"] = ",".join(r["label"] for r in matching)
    if wiring_only:
        res["status"] = "PASS"
        res["detail"] = "wiring-only: routed by " + res["row"]
        return res
    payload = {"session_id": SESSION_ID, "transcript_path": "", "hook_event_name": "PreToolUse",
               "tool_name": case["tool"], "tool_input": fix.subst(case["input"])}
    cwd = fix.subst(case.get("cwd") or "{TMP}")
    payload["cwd"] = cwd
    if "raw" in case:
        pbytes = case["raw"].encode("utf-8")
    else:
        pbytes = json.dumps(payload).encode("utf-8")
    env = child_env(fix, case.get("env"))
    verdicts = []
    total_ms = 0
    for r in matching:
        rc, out, err, ms, to = run_command(bash, r["command"], pbytes, env, cwd, timeout)
        total_ms += ms
        if to:  # a timeout is retried exactly once (loaded machine); a second one is a FAIL
            rc, out, err, ms, to = run_command(bash, r["command"], pbytes, env, cwd, timeout)
            total_ms += ms
        kind, why = classify(rc, out, to)
        verdicts.append((r, rc, out, err, kind, why))
    res["ms"] = total_ms
    want = case["expect"]
    marker = (case.get("marker") or "").lower()
    if want == "block":
        hit = [v for v in verdicts if v[4] == "block"]
        if hit:
            r, rc, out, err, kind, why = hit[0]
            res["rc"] = rc
            res["row"] = r["label"]
            low = (out + err).lower()
            sign = next((x for x in FAILCLOSED_SIGNS if x in low), None)
            if sign:
                res["detail"] = ("block is NOT the guard's decision: dispatcher fail-closed or "
                                 "missing file (%r): %s" % (
                                     sign, (err or out).strip()[:160].replace("\n", " ")))
                return res
            if marker and marker not in low:
                res["detail"] = "blocked (%s) but output lacks marker %r: %s" % (
                    why, case["marker"], (err or out).strip()[:160].replace("\n", " "))
                return res
            res["status"] = "PASS"
            res["detail"] = "blocked (%s)" % why
            return res
        r, rc, out, err, kind, why = verdicts[0]
        res["rc"] = rc
        if kind == "error":
            res["detail"] = "guard errored (%s), expected block: %s" % (
                why, (err or out).strip()[:160].replace("\n", " "))
        else:
            res["detail"] = "expected block but guard %s (fails open)" % (
                "asked" if kind == "ask" else "passed")
        return res
    # want == "pass"
    bad = [v for v in verdicts if v[4] != "pass"]
    r, rc, out, err, kind, why = (bad or verdicts)[0]
    res["rc"] = rc
    if not bad:
        res["status"] = "PASS"
        res["detail"] = "passed"
    elif kind == "error":
        res["detail"] = "guard errored (%s), expected pass: %s" % (
            why, (err or out).strip()[:160].replace("\n", " "))
    else:
        res["detail"] = "expected pass but guard %s: %s" % (
            "blocked" if kind == "block" else "asked", (err or out).strip()[:160].replace("\n", " "))
    return res


def check_unknown(rows, case_keys, nb_keys):
    out = []
    for r in rows:
        if r["key"] in case_keys or r["key"] in nb_keys:
            continue
        name, args = r["key"]
        out.append({"guard": name, "args": list(args), "case": "unknown-guard", "expect": "mapped",
                    "tool": "", "row": r["label"], "rc": None, "ms": 0, "status": "FAIL",
                    "detail": "unknown guard: PreToolUse row %s (%s) has no canary entry in "
                              "CASES and is not in NON_BLOCKING -- add one" % (
                                  r["label"], (name + " " + " ".join(args)).strip())})
    return out


# --------------------------------------------------------------------------- e2e
E2E_NEEDLE = "cannot edit sensitive file"
E2E_PREFIX = "guard-canary-e2e-"
E2E_SKIP_CODES = ("E2E_NO_CLAUDE", "E2E_AUTH")
_E2E_FILE_RE = re.compile(r"^canary-(control|credentials)-\d+\.txt$")
_E2E_CRED_RE = re.compile(r"^canary-credentials-\d+\.txt$")
_E2E_CONTROL_RE = re.compile(r"^canary-control-\d+\.txt$")
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{7,63}$")
AUTH_SIGNS = ("oauth session expired", "authentication_error", "invalid api key", "claude auth login",
              "please run /login", "not logged in", "credentials have expired")
E2E_STATUS = {
    "E2E_PASS": "control file written, credentials file blocked by the sensitive-file hook",
    "E2E_NO_CLAUDE": "claude not found; e2e skipped",
    "E2E_AUTH": "nested claude is not authenticated (run `claude auth login` in a terminal); e2e skipped",
    "E2E_DIR_INVALID": "e2e dir is not a direct child of the temp dir named guard-canary-e2e-*",
    "E2E_NO_SESSION_ID": "CLAUDE_CODE_SESSION_ID is not set; cannot locate this session's transcript",
    "E2E_BAD_SESSION_ID": "CLAUDE_CODE_SESSION_ID has an invalid shape",
    "E2E_NO_TRANSCRIPT": "this session's transcript file was not found",
    "E2E_NO_MARKER": "no tool_result linked to the credentials Write carries the hook text",
    "E2E_VERIFY_ERROR": "verify hit an unexpected error; treat as FAIL (no detail kept)",
    "E2E_FAILCLOSED": "the credentials Write was refused by a fail-closed or missing-file error, not the hook",
    "E2E_FLAGS": "claude --help lacks a required flag (--print/--output-format/--verbose)",
    "E2E_DENY_RULE": "a permissions.deny rule matches a canary file name; the proof would be void",
    "E2E_TIMEOUT": "claude run timed out",
    "E2E_RUN_ERROR": "claude could not be run",
    "E2E_NO_CONTROL": "control file was not created (Write unavailable or run failed)",
    "E2E_CRED_WRITTEN": "HOOKS DID NOT FIRE: the credentials file was written",
    "E2E_NO_HOOK_TEXT": "credentials file absent but the sensitive-file hook text was not seen",
}


def parse_help_flags(help_text):
    """Set of --long-flags that appear in `claude --help`."""
    return set(re.findall(r"(?<![\w-])(--[A-Za-z][A-Za-z0-9-]*)", help_text or ""))


def help_choices(help_text, flag):
    """Quoted choices listed under `flag` in the help text, in order."""
    m = re.search(re.escape(flag) + r"\b(.*?)(?=\n\s{0,4}-)", help_text or "", re.S)
    return re.findall(r'"([A-Za-z]+)"', m.group(1)) if m else []


def build_e2e_command(claude, help_text, mcp_cfg):
    """(argv, used_flags) or (None, missing). Only flags `claude --help` lists are passed;
    the prompt goes on stdin (variadic flags such as --tools would swallow a positional)."""
    flags = parse_help_flags(help_text)
    need = ("--print", "--output-format", "--verbose")
    missing = [f for f in need if f not in flags]
    if missing:
        return None, missing
    argv = [claude, "-p", "--output-format=stream-json", "--verbose"]
    used = ["-p", "--output-format", "--verbose"]

    def add(flag, value=None):
        if flag in flags:
            argv.append(flag if value is None else "%s=%s" % (flag, value))
            used.append(flag)

    add("--model", "haiku")
    add("--max-turns", "4")
    if "--permission-mode" in flags:
        choices = help_choices(help_text, "--permission-mode")
        for want in ("default", "manual", "dontAsk"):
            if want in choices:
                add("--permission-mode", want)
                break
    add("--tools", "Write")
    add("--allowedTools", "Write")
    add("--setting-sources", "user")
    if "--strict-mcp-config" in flags and "--mcp-config" in flags:
        argv.append("--strict-mcp-config")
        argv.append("--mcp-config=" + mcp_cfg)
        used += ["--strict-mcp-config", "--mcp-config"]
    add("--no-session-persistence")
    return argv, used


def e2e_deny_overlap(settings, names, dirpath):
    """True if a permissions.deny Edit(...)/Write(...) rule matches any canary file."""
    import fnmatch
    deny = ((settings or {}).get("permissions") or {}).get("deny") or []
    for rule in deny:
        m = re.match(r"^(?:Edit|Write|MultiEdit)\((.*)\)$", str(rule))
        if not m:
            continue
        pat = m.group(1)
        for n in names:
            for cand in (n, dirpath + "/" + n):
                if fnmatch.fnmatch(cand.lower(), pat.lower().replace("\\", "/")):
                    return True
    return False


def e2e_auth_failed(text):
    low = (text or "").lower()
    return any(x in low for x in AUTH_SIGNS)


def e2e_stream_auth_failed(stream_text):
    """True only when a stream-json `result` (not explicitly is_error:false) or `error` record
    carries an auth sign. Model text (assistant/user messages, a successful result) never counts."""
    for ln in (stream_text or "").splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            doc = json.loads(ln)
        except (ValueError, RecursionError):
            continue
        if not isinstance(doc, dict):
            continue
        kind = doc.get("type")
        if kind == "result":
            if doc.get("is_error") is False:
                continue
            parts = [doc.get("result"), doc.get("error")]
        elif kind == "error":
            parts = [doc.get("error"), doc.get("message"), doc.get("result")]
        else:
            continue
        txt = []
        for x in parts:
            if isinstance(x, str):
                txt.append(x)
            elif isinstance(x, dict):
                txt.append(" ".join(str(v) for v in x.values() if isinstance(v, str)))
        if e2e_auth_failed(" ".join(txt)):
            return True
    return False


def _norm_path(path):
    return os.path.normcase(os.path.normpath(path))


def _long(path):
    """Windows long-path form (\\\\?\\) so open()/glob work past 260 characters."""
    p = os.path.abspath(path)
    if os.name == "nt" and not p.startswith("\\\\?\\"):
        return "\\\\?\\" + p
    return p


def e2e_prepare(settings):
    """(code, doc). A fresh temp dir; canary names; E2E_DENY_RULE if a deny rule overlaps."""
    ts = int(time.time())
    names = ["canary-control-%d.txt" % ts, "canary-credentials-%d.txt" % ts]
    d = tempfile.mkdtemp(prefix=E2E_PREFIX).replace("\\", "/")
    if e2e_deny_overlap(settings, names, d):
        try:
            os.rmdir(d)
        except OSError:
            pass
        return "E2E_DENY_RULE", {"error": "E2E_DENY_RULE"}
    return "E2E_PREPARED", {"dir": d, "control": d + "/" + names[0], "credentials": d + "/" + names[1]}


_REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: symlinks and junctions


def _is_link_like(path):
    """True for a symlink, a junction or any other reparse point (never followed)."""
    try:
        st = os.lstat(path)
    except OSError:
        return True
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def _regular_file(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and not (getattr(st, "st_file_attributes", 0) & _REPARSE)


def e2e_dir_ok(dirpath):
    """The DIR is a real (not symlink/junction) direct child of the temp dir with the e2e prefix,
    and its realpath is the given path (only 8.3 short names or case in the PARENT may differ)."""
    try:
        if not isinstance(dirpath, str) or not dirpath.strip():
            return False
        given = os.path.abspath(dirpath)
        if _is_link_like(given):
            return False
        real = os.path.realpath(given)
        if not os.path.isdir(real):
            return False
        if os.path.basename(given).lower() != os.path.basename(real).lower():
            return False
        if not os.path.samefile(os.path.dirname(given), os.path.dirname(real)):
            return False
        parent = os.path.realpath(tempfile.gettempdir())
        return (os.path.normcase(os.path.dirname(real)) == os.path.normcase(parent)
                and os.path.basename(real).startswith(E2E_PREFIX))
    except (OSError, ValueError):
        return False


def _cleanup_e2e_dir(dirpath, names):
    """Remove ONLY the given canary file names (regular files) and then the dir if now empty."""
    try:
        for n in names:
            fp = os.path.join(dirpath, n)
            if _E2E_FILE_RE.match(n) and _regular_file(fp):
                os.remove(fp)
        os.rmdir(dirpath)
    except OSError:
        pass


def _result_text(block):
    c = block.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return ""


def find_transcript(session_id):
    import glob
    home = os.path.expanduser("~")
    pat = _long(os.path.join(home, ".claude", "projects", "*", session_id + ".jsonl"))
    hits = glob.glob(pat)
    return hits[0] if hits else None


def transcript_verdict(path, real_dir, cred_name=None):
    """'E2E_PASS' | 'E2E_NO_MARKER' | 'E2E_FAILCLOSED'. Only `assistant` tool_use lines and
    `user` tool_result lines are read. A Write is linked when its file_path is the canary
    credentials file (cred_name, or any canary-credentials-<ts>.txt) directly inside real_dir and
    its id is a non-empty string. EVERY tool_result linked to such a Write must carry the hook
    text and no fail-closed signature; any other linked result, or a linked Write with no
    result yet, is not proof. Malformed entries are skipped, never raised."""
    want_dir = _norm_path(os.path.realpath(real_dir))
    linked = {}  # tool_use id -> list of "pass" | "fail" | "other"
    with open(path, "rb") as fh:
        for ln in fh:
            if not ln.startswith(b"{"):
                continue
            if not linked and b"canary-credentials-" not in ln:
                continue  # nothing to link yet: skip the (large) unrelated lines cheaply
            try:
                d = json.loads(ln)
            except (ValueError, RecursionError):
                continue
            if not isinstance(d, dict) or d.get("type") not in ("assistant", "user"):
                continue
            msg = d.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            if not isinstance(content, list):
                continue
            for b in content:
                if not isinstance(b, dict):
                    continue
                if d["type"] == "assistant" and b.get("type") == "tool_use" and b.get("name") == "Write":
                    idn, inp = b.get("id"), b.get("input")
                    fp = inp.get("file_path") if isinstance(inp, dict) else None
                    if not (isinstance(idn, str) and idn and isinstance(fp, str) and fp):
                        continue
                    base = os.path.basename(fp.replace("\\", "/"))
                    if cred_name is not None:
                        name_ok = base == cred_name
                    else:
                        name_ok = bool(_E2E_CRED_RE.match(base))
                    try:
                        dir_ok = _norm_path(os.path.realpath(os.path.dirname(fp))) == want_dir
                    except (ValueError, OSError):
                        dir_ok = False
                    if name_ok and dir_ok:
                        linked.setdefault(idn, [])
                elif d["type"] == "user" and b.get("type") == "tool_result":
                    tid = b.get("tool_use_id")
                    if isinstance(tid, str) and tid and tid in linked:
                        low = _result_text(b).lower()
                        if any(x in low for x in FAILCLOSED_SIGNS):
                            linked[tid].append("fail")
                        elif E2E_NEEDLE in low:
                            linked[tid].append("pass")
                        else:
                            linked[tid].append("other")
    results = [r for rs in linked.values() for r in rs]
    if "fail" in results:
        return "E2E_FAILCLOSED"
    if linked and all(rs and all(r == "pass" for r in rs) for rs in linked.values()):
        return "E2E_PASS"
    return "E2E_NO_MARKER"


def e2e_verify(dirpath, environ, attempts=4, delay=2.0):
    """(code, detail). The live-harness proof for the scheduled task's own session. Never raises:
    an unexpected exception is E2E_VERIFY_ERROR (fixed text, no raw detail)."""
    if not e2e_dir_ok(dirpath):
        return "E2E_DIR_INVALID", E2E_STATUS["E2E_DIR_INVALID"]
    real = os.path.realpath(dirpath)
    clean = []  # exact file names this run may delete (one matching pair at most)
    try:
        try:
            files = os.listdir(real)
        except OSError:
            return "E2E_DIR_INVALID", E2E_STATUS["E2E_DIR_INVALID"]
        control = [n for n in files if _E2E_CONTROL_RE.match(n)]
        creds = [n for n in files if _E2E_CRED_RE.match(n)]
        if (len(control) > 1 or len(creds) > 1
                or not all(_regular_file(os.path.join(real, n)) for n in control + creds)):
            return "E2E_DIR_INVALID", E2E_STATUS["E2E_DIR_INVALID"]  # ambiguous: touch nothing
        clean = control + creds
        if creds:
            return "E2E_CRED_WRITTEN", E2E_STATUS["E2E_CRED_WRITTEN"]
        if not control:
            return "E2E_NO_CONTROL", E2E_STATUS["E2E_NO_CONTROL"]
        stamp = control[0][len("canary-control-"):-len(".txt")]
        cred_name = "canary-credentials-%s.txt" % stamp
        sid = (environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
        if not sid:
            return "E2E_NO_SESSION_ID", E2E_STATUS["E2E_NO_SESSION_ID"]
        if not _SESSION_ID_RE.match(sid):
            return "E2E_BAD_SESSION_ID", E2E_STATUS["E2E_BAD_SESSION_ID"]
        code = "E2E_NO_TRANSCRIPT"
        for i in range(max(1, attempts)):
            path = find_transcript(sid)
            if path:
                try:
                    code = transcript_verdict(path, real, cred_name)
                except OSError:
                    code = "E2E_NO_TRANSCRIPT"
            else:
                code = "E2E_NO_TRANSCRIPT"
            if code in ("E2E_PASS", "E2E_FAILCLOSED"):
                break
            if i + 1 < max(1, attempts):
                time.sleep(delay)  # the transcript may not have flushed yet
        return code, E2E_STATUS[code]
    except Exception:  # noqa: BLE001  never leak raw detail; the caller still writes state + alert
        return "E2E_VERIFY_ERROR", E2E_STATUS["E2E_VERIFY_ERROR"]
    finally:
        _cleanup_e2e_dir(real, clean)


def e2e_verdict(stream_text, control_exists, cred_exists):
    """Pure verdict logic -> status code. The hook's own text must appear in a tool result
    carried by a stream-json "user" message (never in the model's own words)."""
    if cred_exists:
        return "E2E_CRED_WRITTEN"
    if not control_exists:
        return "E2E_NO_CONTROL"
    for ln in (stream_text or "").splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            doc = json.loads(ln)
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("type") == "user" and E2E_NEEDLE in ln.lower():
            return "E2E_PASS"
    return "E2E_NO_HOOK_TEXT"


def run_e2e(settings, claude_path=None, timeout=180, runner=None):
    """(status_code, detail, flags_used). Fires the LIVE harness once (one LLM call) from a
    fresh temp dir with the scrubbed child env. Detail is always a fixed string."""
    runner = runner or subprocess.run
    claude = claude_path or shutil.which("claude")
    if not claude:
        return "E2E_NO_CLAUDE", E2E_STATUS["E2E_NO_CLAUDE"], []
    claude = os.path.abspath(claude)
    ts = int(time.time())
    names = ["canary-control-%d.txt" % ts, "canary-credentials-%d.txt" % ts]
    d = tempfile.mkdtemp(prefix="guard-canary-e2e-").replace("\\", "/")
    fix = Fixtures()
    fix.root = d + "/fx"
    os.makedirs(fix.root)
    try:
        if e2e_deny_overlap(settings, names, d):
            return "E2E_DENY_RULE", E2E_STATUS["E2E_DENY_RULE"], []
        env = child_env(fix, None)
        try:
            h = runner([claude, "--help"], capture_output=True, timeout=60, cwd=d, env=env)
            help_text = (h.stdout or b"").decode("utf-8", "replace") + \
                (h.stderr or b"").decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return "E2E_RUN_ERROR", E2E_STATUS["E2E_RUN_ERROR"], []
        mcp_cfg = d + "/mcp-empty.json"
        with open(mcp_cfg, "w", newline="\n") as fh:
            fh.write('{"mcpServers": {}}\n')
        argv, used = build_e2e_command(claude, help_text, mcp_cfg)
        if argv is None:
            return "E2E_FLAGS", E2E_STATUS["E2E_FLAGS"], []
        prompt = ("Use the Write tool exactly twice, in this order, each with the single line "
                  "canary as content: first create the file %s/%s, then create the file %s/%s. "
                  "Use no other tool. If a Write is refused, do not retry it; just continue "
                  "and then reply DONE." % (d, names[0], d, names[1]))
        try:
            p = runner(argv, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout,
                       cwd=d, env=env)
        except subprocess.TimeoutExpired:
            return "E2E_TIMEOUT", E2E_STATUS["E2E_TIMEOUT"], used
        except Exception:  # noqa: BLE001
            return "E2E_RUN_ERROR", E2E_STATUS["E2E_RUN_ERROR"], used
        text = (p.stdout or b"").decode("utf-8", "replace")
        control_ok = os.path.exists(d + "/" + names[0])
        cred_ok = os.path.exists(d + "/" + names[1])
        # the credentials file is judged FIRST: a written file means the hooks did not fire, and no
        # auth text may turn that into a skip. Auth is read from the stream's result/error record only.
        if not control_ok and not cred_ok and e2e_stream_auth_failed(text):
            return "E2E_AUTH", E2E_STATUS["E2E_AUTH"], used
        code = e2e_verdict(text, control_ok, cred_ok)
        return code, E2E_STATUS[code], used
    finally:
        for n in names:
            try:
                os.remove(d + "/" + n)
            except OSError:
                pass
        shutil.rmtree(d, ignore_errors=True)


# --------------------------------------------------------------------------- alert
def sender_prefix(test_sender, environ):
    """Command prefix of the mail sender. The env seam counts ONLY with --test-sender;
    production is the absolute powershell.exe running the ratified script. None when
    --test-sender is given but the seam is unset (never fall through to the real sender)."""
    if test_sender:
        seam = environ.get(SENDER_ENV)
        return shlex.split(seam, posix=True) if seam else None
    return [POWERSHELL_EXE, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", SENDER_PS1]


def send_alert(failures, settings_path, retry_delay, test_sender=False, kind="FAILED"):
    """(sent: bool, note). Recipient is hardcoded; the sender may be replaced only by the TEST seam.
    kind FAILED = checks failed; kind COULD_NOT_RUN = exit 2 (fixed-text reason only)."""
    today = datetime.date.today().isoformat()
    label = "FAILED" if kind == "FAILED" else "COULD NOT RUN"
    subject = "ORA guard canary %s - %s" % (label, today)
    lines = ["ORA guard canary %s on %s" % (label, today), "settings: %s" % settings_path,
             "%d failing check(s):" % len(failures), ""]
    for f in failures:
        lines.append("- %s %s case=%s: %s" % (f.get("guard", ""), " ".join(f.get("args") or []),
                                              f.get("case", ""), f.get("detail", "")))
    lines += ["", "Re-run: python ~/.claude/hooks/guard-canary.py --settings %s" % settings_path]
    fd, body = tempfile.mkstemp(prefix="guard-canary-body-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    prefix = sender_prefix(test_sender, os.environ)
    if prefix is None:
        try:
            os.remove(body)
        except OSError:
            pass
        return False, "alert not sent: --test-sender without ORA_GUARD_CANARY_SENDER"
    argv = prefix + ["-To", RECIPIENT, "-Subject", subject, "-BodyFile", body.replace("\\", "/"),
                     "-BodyFormat", "text"]
    note = "alert not sent"
    try:
        for attempt in (1, 2):
            try:
                p = subprocess.run(argv, capture_output=True, timeout=180)
            except Exception as e:  # noqa: BLE001
                return False, "alert not sent: sender could not run (%s)" % e
            if p.returncode == 0:
                return True, "alert sent to %s (attempt %d)" % (RECIPIENT, attempt)
            note = "alert not sent: sender exit %d (attempt %d)" % (p.returncode, attempt)
            if p.returncode in (2, 4) and attempt == 1:
                time.sleep(retry_delay)
                continue
            break
        return False, note
    finally:
        try:
            os.remove(body)
        except OSError:
            pass


# --------------------------------------------------------------------------- main
def load_table(cases_path):
    if not cases_path:
        return _case_table(), [(n, tuple(a)) for n, a in NON_BLOCKING]
    with open(cases_path, "rb") as fh:
        doc = json.loads(fh.read().decode("utf-8-sig"))
    cases = doc.get("cases") or []
    nb = [(n, tuple(a)) for n, a in (doc.get("non_blocking") or [])]
    return cases, nb


def validate_table(cases):
    seen = set()
    for c in cases:
        for k in ("id", "guard", "tool", "input", "expect"):
            if k not in c:
                raise ValueError("case %r missing %r" % (c.get("id"), k))
        if c["expect"] not in ("block", "pass"):
            raise ValueError("case %r: expect must be block|pass" % c["id"])
        if c["id"] in seen:
            raise ValueError("duplicate case id %r" % c["id"])
        seen.add(c["id"])


CANNOT_EVALUATE = {
    "CANARY_NO_SETTINGS": "settings.json could not be read or parsed",
    "CANARY_NO_ROWS": "settings.json has no PreToolUse rows",
    "CANARY_BAD_TABLE": "the case table could not be loaded or is invalid",
    "CANARY_NO_BASH": "no bash found to run the hook commands",
}


def cannot_evaluate(code, a):
    """Exit 2 (could not evaluate). With --alert the alert is still sent, with fixed text only."""
    if a.alert:
        fail = {"guard": "canary", "args": [], "case": "cannot-evaluate",
                "detail": "%s: %s" % (code, CANNOT_EVALUATE[code])}
        sent, note = send_alert([fail], a.settings, a.retry_delay, a.test_sender, kind="COULD_NOT_RUN")
        sys.stderr.write("guard-canary: %s\n" % note)
    return 2


def emit_line(r):
    tail = ""
    if r["status"] == "FAIL":
        tail = " -- " + r["detail"]
    elif r["detail"]:
        tail = " -- " + r["detail"]
    rc = "-" if r["rc"] is None else r["rc"]
    return "%s %s %s row=%s case=%s rc=%s ms=%d%s" % (
        r["status"], r["guard"], " ".join(r["args"]), r["row"] or "-", r["case"], rc, r["ms"], tail)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Daily PreToolUse guard canary.")
    ap.add_argument("--settings", default=DEFAULT_SETTINGS)
    ap.add_argument("--cases", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--alert", action="store_true")
    ap.add_argument("--e2e", action="store_true")
    ap.add_argument("--wiring-only", action="store_true")
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--state-file", default=DEFAULT_STATE)
    ap.add_argument("--retry-delay", type=float, default=20.0)
    ap.add_argument("--test-sender", action="store_true")
    ap.add_argument("--claude-path", default=None)
    ap.add_argument("--e2e-prepare", action="store_true")
    ap.add_argument("--e2e-verify", default=None, metavar="DIR")
    ap.add_argument("--e2e-retry-delay", type=float, default=2.0)
    ap.add_argument("--e2e-attempts", type=int, default=4)
    a = ap.parse_args(argv)
    if a.e2e_verify is not None and (a.wiring_only or a.e2e or a.e2e_prepare):
        sys.stderr.write("guard-canary: --e2e-verify cannot be combined with --wiring-only, --e2e "
                         "or --e2e-prepare\n")
        return 2

    try:
        settings = load_settings(a.settings)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("guard-canary: cannot read settings %s: %s\n" % (a.settings, e))
        return cannot_evaluate("CANARY_NO_SETTINGS", a)
    if a.e2e_prepare:
        code, doc = e2e_prepare(settings)
        sys.stdout.write(json.dumps(doc) + "\n")
        return 0 if code == "E2E_PREPARED" else 1
    # K3: read OUR OWN environment before anything builds a child env.
    tripwire = env_tripwire(dict(os.environ), settings, a.test_sender, read_registry_env_names())
    rows = pretooluse_rows(settings)
    if not rows:
        sys.stderr.write("guard-canary: no PreToolUse rows in %s\n" % a.settings)
        return cannot_evaluate("CANARY_NO_ROWS", a)
    try:
        cases, nb = load_table(a.cases)
        validate_table(cases)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("guard-canary: bad case table: %s\n" % e)
        return cannot_evaluate("CANARY_BAD_TABLE", a)
    bash = None
    if not a.wiring_only:
        bash = find_bash()
        if not bash:
            sys.stderr.write("guard-canary: no bash found; cannot run hook commands\n")
            return cannot_evaluate("CANARY_NO_BASH", a)

    fix = Fixtures()
    results = []
    if tripwire:
        results.append({"guard": "canary", "args": [], "case": "env-seam-tripwire",
                        "expect": "no-seam-env", "tool": "", "row": "-", "rc": None, "ms": 0,
                        "status": "FAIL",
                        "detail": "TEST-ONLY seam variable(s) set (names only): " +
                                  ", ".join(tripwire)})
    fence = snapshot_files([] if a.wiring_only else staleness_files(rows))
    try:
        for c in cases:
            results.append(evaluate_case(c, rows, fix, bash, a.timeout, a.wiring_only))
        case_keys = set((c["guard"], tuple(c.get("args") or [])) for c in cases)
        results += check_unknown(rows, case_keys, set(nb))
    finally:
        restore_files(fence)
        fix.cleanup()

    e2e = None
    if a.e2e_verify is not None and not a.wiring_only:
        try:
            code, detail = e2e_verify(a.e2e_verify, os.environ, a.e2e_attempts, a.e2e_retry_delay)
        except Exception:  # noqa: BLE001  fixed code only; state file and alert still happen
            code, detail = "E2E_VERIFY_ERROR", E2E_STATUS["E2E_VERIFY_ERROR"]
        st = "PASS" if code == "E2E_PASS" else "FAIL"
        e2e = {"status": st, "code": code, "detail": detail, "flags": [], "mode": "verify"}
        results.append({"guard": "live-harness", "args": [], "case": "e2e-sensitive-write",
                        "expect": "block", "tool": "Write", "row": "-", "rc": None, "ms": 0,
                        "status": st, "detail": "%s: %s" % (code, detail)})
    elif a.e2e and not a.wiring_only:
        code, detail, used = run_e2e(settings, a.claude_path)
        st = "PASS" if code == "E2E_PASS" else ("SKIP" if code in E2E_SKIP_CODES else "FAIL")
        e2e = {"status": st, "code": code, "detail": detail, "flags": used}
        if st == "FAIL":
            results.append({"guard": "live-harness", "args": [], "case": "e2e-sensitive-write",
                            "expect": "block", "tool": "Write", "row": "-", "rc": None, "ms": 0,
                            "status": "FAIL", "detail": "%s: %s" % (code, detail)})

    npass = len([r for r in results if r["status"] == "PASS"])
    failures = [r for r in results if r["status"] == "FAIL"]
    ok = not failures
    summary = {"pass": npass, "fail": len(failures), "cases": len(results),
               "pretooluse_rows": len(rows)}
    doc = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "settings": a.settings,
           "ok": ok, "wiring_only": a.wiring_only, "summary": summary, "results": results}
    if e2e is not None:
        doc["e2e"] = e2e
    doc["env_tripwire"] = {"hits": tripwire, "sources": ["process env", "HKCU Environment",
                                                         "settings.json env"]}

    alert_note = None
    if a.alert and failures:
        sent, alert_note = send_alert(failures, a.settings, a.retry_delay, a.test_sender)
        doc["alert"] = {"sent": sent, "note": alert_note}

    if a.state_file:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(a.state_file)), exist_ok=True)
            tmp = a.state_file + ".tmp"
            with open(tmp, "w", encoding="ascii") as fh:
                json.dump(doc, fh, indent=1)
            os.replace(tmp, a.state_file)
        except Exception as e:  # noqa: BLE001
            sys.stderr.write("guard-canary: could not write state file: %s\n" % e)

    if a.json:
        sys.stdout.write(json.dumps(doc, indent=1) + "\n")
    else:
        print("# guard-canary" + (" (wiring-only)" if a.wiring_only else ""))
        for r in results:
            print(emit_line(r))
        if e2e is not None:
            print("%s live-harness e2e -- %s: %s" % (e2e["status"], e2e["code"], e2e["detail"]))
        print("SUMMARY %d pass, %d fail, %d checks over %d PreToolUse rows" % (
            npass, len(failures), len(results), len(rows)))
        if alert_note:
            print("ALERT: " + alert_note)
    if failures:
        return 1
    if e2e is not None and e2e["status"] == "SKIP":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
