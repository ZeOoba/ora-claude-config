"""PreToolUse matcher wiring-coverage test (hooks-audit 2026-09-30, Task 6).

test-write-guard-coverage.py proves each WRITE guard fires for every write
SHAPE; this file proves the ROUTING: for each REAL tool name the harness
emits, the settings file under test plus the dispatcher chains deliver the
tool to exactly the intended guard set -- no guard missing, none extra, none
twice. Every routing assertion runs under TWO matcher models:

  * anchored   -- ^(?:matcher)$, case-sensitive (the model the audit asked for);
  * documented -- what the harness actually does per
    code.claude.com/docs/en/hooks ("Regex Behavior"): a matcher made only of
    letters, digits, `_`, `-`, spaces, `,` and `|` is an exact-name list;
    anything else is tested with JavaScript RegExp.prototype.test, i.e. an
    UNANCHORED search. Case-sensitive (JS regex default; the page is silent).

Settings under test: the TRACKED <repo>/settings.json, through
hooks/tests/lib/settings_proposal.effective() (as-is once the hooks-audit
proposal is applied, with it applied in memory while pending). Also asserted:
the live file differs from the effective one by EXACTLY the proposal's
PreToolUse delta (ascii-only-guard on the four Desktop Commander write tools),
and _proposed/settings.json, when present, is byte-identical to the rendered
proposal -- so the reviewable artifact cannot drift from what is tested.

KNOWN GAPS, SKIPPED HERE, NOT SILENTLY PASSED -- both belong to the
confidentiality-guard matcher, which is fenced to a separate Fable-tier task
(Task 1) and deliberately untouched on this branch:

  * The M365 connector's REAL tool names are lowercase
    (mcp__c0ea3c01-...__outlook_send_mail, outlook_send_draft,
    outlook_forward_mail, teams_send_chat_message, teams_send_channel_message).
    The live matcher spells `mcp__.*OUTLOOK_(SEND|...)`, uppercase, and names no
    Teams tool at all, so under case-sensitive matching (either model) NONE of
    the five reaches confidentiality-guard. Run this file with
    --demo-live-confidentiality-gap to watch that assertion fail against the
    live matcher string.
  * The Notion alternative `mcp__.*notion-(create|update|append|duplicate|move|
    comment)` has no trailing `.*`, so under the ANCHORED model it does not
    match the real names (notion-create-pages, notion-update-page, ...). Under
    the DOCUMENTED unanchored search -- what production actually does -- it
    does, so production is covered. The documented assertion runs; the
    anchored one is skipped pending the same Task 1 (which should make the
    matcher correct under both, e.g. an explicit `.*` suffix).

Stdlib only. ASCII-only. Windows (`python`).
"""
import importlib.util
import json
import os
import re
import sys

HOOKS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HOOKS_DIR)
DISPATCHER = os.path.join(HOOKS_DIR, "pretooluse-dispatcher.py")

LIVE_CONFIDENTIALITY_MATCHER = (
    "NotebookEdit|mcp__.*notion-(create|update|append|duplicate|move|comment)"
    "|mcp__.*OUTLOOK_(SEND|CREATE_DRAFT|SEND_DRAFT|FORWARD|REPLY)")
PENDING_TASK1 = "pending Task 1 (confidentiality matcher fix, Fable tier)"

_failures = []


def check(name, cond, detail=""):
    if cond:
        print("PASS " + name)
    else:
        print("FAIL " + name + ("  " + detail if detail else ""))
        _failures.append(name)


def skip(name, reason):
    print("SKIP " + name + "  -- " + reason)


sys.path.insert(0, os.path.join(HOOKS_DIR, "tests", "lib"))
import settings_proposal  # noqa: E402


def load_live():
    with open(os.path.join(REPO, "settings.json"), "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def load_settings():
    live = load_live()
    return ("settings.json [%s]" % settings_proposal.state(live),
            settings_proposal.effective(live))


def load_chains():
    spec = importlib.util.spec_from_file_location("_mc_dispatcher", DISPATCHER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.CHAINS


_PLAIN = re.compile(r"^[A-Za-z0-9_\-, |]+$")


def matches(matcher, tool, anchored=True):
    """^(?:matcher)$ case-sensitive when anchored; re.search (the documented
    harness behavior) otherwise. A plain name list is exact membership in both."""
    if matcher in ("", "*"):
        return True  # an absent/empty/star matcher matches every tool
    if _PLAIN.match(matcher):
        return tool in [x.strip() for x in re.split(r"[|,]", matcher) if x.strip()]
    if anchored:
        return re.fullmatch(matcher, tool) is not None
    return re.search(matcher, tool) is not None


def guard_id(command, chains):
    """[guard ids] a settings.json hook command runs."""
    # R41: every python hook is wrapped `python ".../hook-timer.py" ".../<script>.py"`; the
    # shim is not a guard, so identify the guard by the script it runs.
    command = re.sub(r'"[^"]*/hook-timer\.py"\s+', "", command, count=1)
    if "pretooluse-dispatcher.py" in command:
        m = re.search(r"--chain\s+(\S+)", command)
        return list(chains[m.group(1)] if m else chains["editwrite"])
    if "credentials|" in command and "BLOCKED: Cannot edit sensitive file" in command:
        return ["inline:sensitive-file-blocker"]
    m = re.search(r"([A-Za-z0-9_.-]+)\.py", command)
    return [m.group(1)] if m else ["inline:" + command[:24]]


def routed(settings, chains, tool, anchored=True):
    """Ordered guard ids that fire on PreToolUse for `tool`."""
    out = []
    for entry in settings.get("hooks", {}).get("PreToolUse", []):
        if not matches(entry.get("matcher", ""), tool, anchored):
            continue
        for h in entry.get("hooks", []):
            out.extend(guard_id(h.get("command", ""), chains))
    return out


NOTION = "mcp__c5f4869f-7d3a-4472-a66a-8e61315feb51__"
M365 = "mcp__c0ea3c01-b8f1-4371-aa06-08a1449f59fc__"
NETLIFY = "mcp__a66aaa4a-ffcd-4066-b2af-79c4ce807809__"
DOCS = "mcp__1a59c906-04da-521d-bda7-7f71b9f9e01c__"  # Claude Docs connector
DC = ("mcp__Desktop_Commander__", "mcp__plugin_desktop-commander_desktop-commander__")

M365_SEND_FIXTURES = [M365 + n for n in (
    "outlook_send_mail", "outlook_send_draft", "outlook_forward_mail",
    "teams_send_chat_message", "teams_send_channel_message",
    "outlook_create_event", "outlook_update_event", "outlook_respond_to_event",
    "outlook_delete_event")]
NOTION_WRITE_FIXTURES = [NOTION + n for n in (
    "notion-create-pages", "notion-update-page", "notion-create-comment",
    "notion-duplicate-page", "notion-move-pages")]


def expectations(chains):
    ew = set(chains["editwrite"])
    bash = set(chains["bash"])
    dc_file = {"registry-write-guard", "ascii-only-guard", "config-write-guard",
               "lint-config-guard", "workbook-write-guard", "memory-index-guard"}
    dc_shell = {"config-write-guard", "lint-config-guard", "workbook-write-guard"}
    exp = {
        "Edit": ew | {"inline:sensitive-file-blocker", "workbook-write-guard"},
        "Write": ew | {"inline:sensitive-file-blocker", "workbook-write-guard"},
        "MultiEdit": ew | {"workbook-write-guard"},
        "Bash": bash,
        "Monitor": bash,  # same Git Bash as Bash (2026-12-22); it may lose no guard Bash has
        "NotebookEdit": {"ora-autonomy-gate", "confidentiality-guard",
                         "config-write-guard", "lint-config-guard",
                         "workbook-write-guard"},
        "mcp__excel__write_data_to_excel": {"config-write-guard",
                                            "workbook-write-guard",
                                            "confidentiality-guard",
                                            "ora-autonomy-gate"},
        # cc-audit-army 2026-11-09 HIGH 1+2: egress tools beyond Bash/Edit/Write.
        "PowerShell": {"ora-autonomy-gate", "confidentiality-guard", "override-mint-guard",
                       "config-write-guard", "lint-config-guard", "workbook-write-guard"},
        "mcp__terminal__run_in_terminal": {"ora-autonomy-gate", "confidentiality-guard",
                                           "override-mint-guard", "config-write-guard",
                                           "lint-config-guard", "workbook-write-guard"},
        "mcp__claude-in-chrome__upload_image": {"confidentiality-guard"},
        "mcp__excel__apply_formula": {"ora-autonomy-gate", "confidentiality-guard",
                                      "config-write-guard", "workbook-write-guard"},
        "Artifact": {"confidentiality-guard"},
        "ArtifactData": {"confidentiality-guard"},
        "ArtifactComments": {"confidentiality-guard"},
        DOCS + "batch": {"confidentiality-guard"},
        DOCS + "update": {"confidentiality-guard"},
        DOCS + "create": {"confidentiality-guard"},
        "mcp__claude-in-chrome__form_input": {"confidentiality-guard"},
        "mcp__claude-in-chrome__computer": {"confidentiality-guard"},
        "mcp__claude-in-chrome__javascript_tool": {"confidentiality-guard"},
        "mcp__Claude_Browser__form_input": {"confidentiality-guard"},
        "mcp__Claude_Browser__browser_batch": {"confidentiality-guard"},
        NETLIFY + "netlify-deploy-services-updater": {"ora-autonomy-gate"},
        NETLIFY + "netlify-project-services-updater": {"ora-autonomy-gate"},
        NETLIFY + "netlify-extension-services-updater": {"ora-autonomy-gate"},
        NETLIFY + "netlify-deploy-services-reader": set(),
        NOTION + "notion-fetch": set(),
        NOTION + "notion-search": set(),
        "mcp__scheduled-tasks__update_scheduled_task": {
            "scheduled-task-update-preguard"},
        # Egress audit 2026-11-12: M02 (Notion Calendar invites) and M06 (web tools).
        NOTION + "notion-calendar-create-events": {"confidentiality-guard",
                                                   "ora-autonomy-gate"},
        NOTION + "notion-calendar-update-events": {"confidentiality-guard",
                                                   "ora-autonomy-gate"},
        NOTION + "notion-calendar-cancel-events": {"mcp-delete-guard"},
        "WebFetch": {"confidentiality-guard"},
        "WebSearch": {"confidentiality-guard"},
        "Read": set(), "Grep": set(), "Glob": set(), "Skill": set(),
        # Case-sensitivity pins: a lowercase spelling is NOT the real tool.
        "edit": set(), "bash": set(),
    }
    # HIGH 1 + REFUTE residual 1, 2026-11-09
    egress = {"ora-autonomy-gate", "confidentiality-guard", "override-mint-guard"}
    for p in DC:
        exp[p + "write_file"] = dc_file | egress
        exp[p + "edit_block"] = dc_file | egress
        exp[p + "move_file"] = dc_shell | egress
        exp[p + "start_process"] = dc_shell | egress
        exp[p + "interact_with_process"] = dc_shell | egress
        exp[p + "write_pdf"] = dc_shell | egress
        exp[p + "read_file"] = set()
    # 2026-12-22: the other local shell / file writers, under both server spellings.
    for p in ("mcp__Windows-MCP__", "mcp__local_Windows-MCP__"):
        exp[p + "PowerShell"] = set(egress)
        exp[p + "FileSystem"] = set(egress)
    for p in ("mcp__Filesystem__", "mcp__local_Filesystem__"):
        exp[p + "edit_file"] = set(egress)
    return exp


def test_real_tool_names_reach_intended_guards():
    path, settings = load_settings()
    chains = load_chains()
    print("  (settings under test: %s)" % path)
    for anchored in (True, False):
        sem = "anchored" if anchored else "documented"
        for tool, want in sorted(expectations(chains).items()):
            got = routed(settings, chains, tool, anchored)
            # SUPERSET, not equality (re-review 2026-09-30, C8): a guard a
            # later session wires onto a tool must not turn the pre-push gate
            # red; a tool LOSING an intended guard must.
            if want:
                check("R1[%s] %s reaches at least %s" % (sem, tool, ",".join(sorted(want))),
                      want <= set(got), "missing=%s" % sorted(want - set(got)))
            elif tool in ("edit", "bash"):
                # Lowercase CASE PINS: a wrong-case name must reach nothing.
                check("R1[%s] %s (case pin) reaches NO PreToolUse guard" % (sem, tool),
                      not got, "got=%s" % sorted(set(got)))
            else:
                # Read-only tools: assert only what THIS branch owns (round-4):
                # a later session may legitimately guard reads (e.g. a
                # read-audit guard, or Task 1 widening notion-.*), and that
                # must not turn the pre-push gate red.
                check("R1[%s] %s does not reach ascii-only-guard" % (sem, tool),
                      "ascii-only-guard" not in got, "got=%s" % sorted(set(got)))
            dupes = sorted({g for g in got if got.count(g) > 1})
            check("R2[%s] %s runs no guard twice" % (sem, tool), not dupes,
                  "dupes=%s" % dupes)
    # Observation, not an assertion: under the documented UNANCHORED search the
    # workbook-write-guard matcher's bare `Write` / `Edit` alternatives act as
    # substrings, so e.g. TodoWrite reaches it. Harmless (that guard ignores
    # non-workbook payloads) and outside this branch's scope; printed so it is
    # visible rather than pinned.
    print("NOTE [documented] TodoWrite -> %s"
          % (",".join(routed(settings, chains, "TodoWrite", anchored=False)) or "(none)"))


def test_ascii_only_guard_wiring():
    path, settings = load_settings()
    chains = load_chains()
    check("A1 ascii-only-guard is in the Edit/Write dispatcher chain",
          "ascii-only-guard" in chains["editwrite"])
    check("A2 ascii-only-guard is NOT in the Bash chain (shell writes ungated by design)",
          "ascii-only-guard" not in chains["bash"])
    for anchored in (True, False):
        sem = "anchored" if anchored else "documented"
        for tool in ("Edit", "Write") + tuple(p + x for p in DC
                                             for x in ("write_file", "edit_block")):
            check("A3[%s] %s reaches ascii-only-guard exactly once" % (sem, tool),
                  routed(settings, chains, tool, anchored).count("ascii-only-guard") == 1)
        # MultiEdit DOES reach it (the dispatcher runs its whole chain for
        # Edit|Write|MultiEdit) but the guard reads no MultiEdit field and allows
        # -- a deliberate no-op, pinned in test-ascii-only-guard.py's docstring
        # measurement (0 real MultiEdit calls). These tools must not reach it:
        for tool in ("NotebookEdit", "Bash", DC[0] + "start_process",
                     DC[1] + "move_file"):
            check("A4[%s] %s does not reach ascii-only-guard" % (sem, tool),
                  "ascii-only-guard" not in routed(settings, chains, tool, anchored))


def test_live_state_is_applied():
    """R-02 (Gabriel, 2026-10-18): the hooks-audit proposal is APPLIED to the
    tracked settings.json and _proposed/ is archived under
    _archive/2026-10-18_settings-proposed-fold/. Pin that, so a revert of the
    settings half alone (old PostToolUse entries back, tests left as-is) turns
    this suite red instead of silently going back to in-memory judging."""
    live = load_live()
    st = settings_proposal.state(live)
    check("L0 tracked settings.json reads as applied (R-02)", st == "applied",
          "state=%s" % st)
    check("L1 _proposed/ is archived (no live _proposed/settings.json)",
          not os.path.exists(os.path.join(REPO, "_proposed", "settings.json")))


def test_live_differs_by_exactly_the_proposal():
    live = load_live()
    chains = load_chains()
    if settings_proposal.state(live) == "applied":
        skip("D1 live vs effective routing differs only by the proposal",
             "settings.json is applied -- effective IS live, the check would be "
             "tautological")
        return
    eff = settings_proposal.effective(live)
    dc_writes = {p + x for p in DC for x in ("write_file", "edit_block")}
    tools = set(expectations(chains)) | set(NOTION_WRITE_FIXTURES) | set(M365_SEND_FIXTURES)
    for anchored in (True, False):
        sem = "anchored" if anchored else "documented"
        bad = []
        for tool in sorted(tools):
            a = sorted(routed(live, chains, tool, anchored))
            b = sorted(routed(eff, chains, tool, anchored))
            if settings_proposal.state(live) == "pending" and tool in dc_writes:
                ok = b == sorted(a + ["ascii-only-guard"])
            else:
                ok = a == b
            if not ok:
                bad.append((tool, a, b))
        check("D1[%s] live vs effective PreToolUse routing differs only by the "
              "proposal's ascii-only-guard DC entry" % sem, not bad, repr(bad[:2]))


def test_proposed_artifact_matches_rendered_proposal():
    path = os.path.join(REPO, "_proposed", "settings.json")
    live = load_live()
    if not os.path.isfile(path):
        skip("D2 _proposed/settings.json matches the rendered proposal",
             "no _proposed/ artifact (already applied and archived, or absent)")
        return
    if settings_proposal.state(live) != "pending":
        skip("D2 _proposed/settings.json matches the rendered proposal",
             "settings.json already %s" % settings_proposal.state(live))
        return
    with open(os.path.join(REPO, "settings.json"), "rb") as fh:
        sha = settings_proposal.normalized_sha256(fh.read())
    if sha != settings_proposal.BASE_SHA256:
        # The artifact is a snapshot of apply(1370b41 settings); once another
        # session edits settings.json it is legitimately stale, and that must
        # not block pushes (re-review C8). APPLY.md step 4 re-renders it.
        skip("D2 _proposed/settings.json matches the rendered proposal",
             "settings.json has moved off the 1370b41 base the artifact was "
             "rendered from -- re-render per APPLY.md step 4 before applying")
        return
    with open(path, "rb") as fh:
        artifact = fh.read().replace(b"\r\n", b"\n")
    rendered = settings_proposal.render(settings_proposal.apply(live)).encode("utf-8")
    check("D2 _proposed/settings.json is byte-identical to the rendered proposal",
          artifact == rendered)


def test_proposal_state_is_exact():
    """state() semantics, on a FROZEN 1370b41 fixture (never live settings), so
    these keep running after the apply (round-3 review nit b).

    pending is EXACT (re-review C2): an edited folded entry must read as
    "partial", never be silently dropped by apply(). applied is STRUCTURAL
    (round-3 C8a): routine post-apply edits stay "applied"; only a missing or
    duplicated dispatcher/ascii entry, or a folded entry creeping back, is
    "partial"."""
    import copy
    with open(os.path.join(HOOKS_DIR, "tests", "lib",
                           "settings_1370b41_hooks_fixture.json"), encoding="ascii") as fh:
        base = {"hooks": json.load(fh)["hooks"]}
    st = settings_proposal.state
    check("S1 the frozen 1370b41 fixture reads as pending", st(base) == "pending")
    edited = copy.deepcopy(base)
    for e in edited["hooks"]["PostToolUse"]:
        for h in e.get("hooks", []):
            if "eos-gate-sentinel.py" in h.get("command", ""):
                h["command"] += " --strict"
                h["timeout"] = 999
    check("S2 an edited folded entry (new flag + timeout) reads as partial",
          st(edited) == "partial")
    raised = False
    try:
        settings_proposal.effective(edited)
    except settings_proposal.ProposalError:
        raised = True
    check("S3 and effective() refuses it rather than dropping the edit", raised)
    applied = settings_proposal.apply(base)
    check("S4 apply(fixture) reads as applied", st(applied) == "applied")

    def disp_hook(s):
        return [e for e in s["hooks"]["PostToolUse"]
                if "posttooluse-dispatcher.py" in json.dumps(e)][0]["hooks"][0]

    def ascii_entry(s):
        return [e for e in s["hooks"]["PreToolUse"]
                if "ascii-only-guard.py" in json.dumps(e)][0]
    a1 = copy.deepcopy(applied)
    disp_hook(a1)["timeout"] = 600
    a2 = copy.deepcopy(applied)
    ascii_entry(a2)["hooks"][0]["timeout"] = 30
    a3 = copy.deepcopy(applied)
    for e in a3["hooks"]["PostToolUse"] + a3["hooks"]["PreToolUse"]:
        for h in e.get("hooks", []):
            h["command"] = h.get("command", "").replace("Python313", "Python314")
    a9 = copy.deepcopy(applied)
    ascii_entry(a9)["hooks"].append({"type": "command", "command": "python x/other.py"})
    for label, s_ in (("A1 dispatcher timeout 360->600", a1),
                      ("A2 timeout added to the ascii hook", a2),
                      ("A3 interpreter path Python313->Python314", a3),
                      ("A9 second hook on the ascii entry", a9)):
        check("S5 routine post-apply edit stays applied: " + label,
              st(s_) == "applied", st(s_))
    a5 = copy.deepcopy(applied)
    a5["hooks"]["PreToolUse"] = [e for e in a5["hooks"]["PreToolUse"]
                                 if "ascii-only-guard.py" not in json.dumps(e)]
    check("S6 applied minus the ascii entry reads as partial", st(a5) == "partial")
    a8 = copy.deepcopy(applied)
    a8["hooks"]["PostToolUse"].append(copy.deepcopy(
        [e for e in base["hooks"]["PostToolUse"]
         if "eos-gate-sentinel.py" in json.dumps(e)][0]))
    check("S7 applied with a folded entry re-added reads as partial", st(a8) == "partial")
    a10 = copy.deepcopy(applied)
    a10["hooks"]["PostToolUse"].append(copy.deepcopy(
        [e for e in a10["hooks"]["PostToolUse"]
         if "posttooluse-dispatcher.py" in json.dumps(e)][0]))
    check("S8 applied with the dispatcher entry duplicated reads as partial",
          st(a10) == "partial")
    extra = copy.deepcopy(base)
    extra["hooks"]["PostToolUse"].append({"matcher": "Bash", "hooks": [
        {"type": "command", "command": "python x/unrelated-post-hook.py"}]})
    check("S9 an UNRELATED new entry leaves the fixture pending", st(extra) == "pending")


def test_notion_writes_reach_confidentiality():
    path, settings = load_settings()
    chains = load_chains()
    for tool in NOTION_WRITE_FIXTURES:
        check("C1[documented] %s reaches confidentiality-guard" % tool,
              "confidentiality-guard" in routed(settings, chains, tool, anchored=False))
    for tool in NOTION_WRITE_FIXTURES:
        check("C2[anchored] %s reaches confidentiality-guard" % tool,
              "confidentiality-guard" in routed(settings, chains, tool, anchored=True))


def m365_assertion(matcher, report):
    """True iff every lowercase M365 send tool reaches a confidentiality-guard
    entry spelled `matcher`, under BOTH matcher models. Reports per tool."""
    ok = True
    for anchored in (True, False):
        sem = "anchored" if anchored else "documented"
        for tool in M365_SEND_FIXTURES:
            hit = matches(matcher, tool, anchored)
            report("M365[%s] %s reaches confidentiality-guard" % (sem, tool), hit,
                   "matcher=%r" % matcher[:60])
            ok = ok and hit
    return ok


def test_m365_sends_reach_confidentiality():
    path, settings = load_settings()
    chains = load_chains()
    for anchored in (True, False):
        sem = "anchored" if anchored else "documented"
        for tool in M365_SEND_FIXTURES:
            check("M365[%s] %s reaches confidentiality-guard (settings.json)" % (sem, tool),
                  "confidentiality-guard" in routed(settings, chains, tool, anchored=anchored))


# ---------------------------------------------------------------------------------------------
# Egress audit 2026-11-12 (M02): every WRITE-SHAPED tool in the captured MCP tool snapshot is
# either routed to confidentiality-guard or listed below with a reason. A new write-shaped tool
# that is neither fails this test, so an unrouted egress tool can no longer arrive silently (the
# Notion Calendar "calendar-" infix slipped past NOTION_WRITE exactly that way).
#
# "Write-shaped" is a heuristic over the tool-name suffix (after the last "__"): the suffix is
# split into words on "-", "_" and case boundaries (so PascalCase MultiEdit and
# COMPOSIO_REMOTE_BASH_TOOL both split), and any word in WRITE_VERBS makes it write-shaped. It
# over-matches on purpose (reads such as get-actor-run match "run"); an over-match costs one
# EXCLUDED line, an under-match is a silent hole. Snapshot names for local servers are
# approximations (see test-mcp-delete-tiers.py full_names); the suffix is exact.
#
# COVERED means all three: routed to confidentiality-guard under BOTH matcher models (anchored and
# the documented unanchored search) AND the guard itself classifies the tool as an egress surface
# (REFUTE 2026-11-12: Drive create_file was "routed" by an unanchored matcher alternative but the
# guard's anchored DOCS_WRITE never classified it, so a roster term passed with rc 0).
#
# Reason prefixes:
#   READ       -- the verb token is incidental; the tool reads.
#   NO-TEXT    -- ids, enums, booleans or pointer motion only; no free text leaves.
#   INTERNAL   -- stays on this machine or inside the Claude/Anthropic session surface.
#   GATED      -- covered by another gate that owns the decision (named).
#   RESIDUAL   -- a REAL unrouted egress path, accepted for now and tracked as a follow-up. Do not
#                 add to this class without saying so in the PR; prefer routing. EMPTY since the
#                 #452 follow-up (2026-11-12) -- W7 pins it empty, so a new one is a deliberate
#                 edit to W7, never a silent addition.
# ---------------------------------------------------------------------------------------------
WRITE_VERBS = frozenset((
    "create", "update", "send", "write", "edit", "multiedit", "upload", "post", "publish",
    "reply", "forward", "append", "insert", "add", "set", "put", "import", "apply", "execute",
    "exec", "deploy", "move", "copy", "rename", "comment", "manage", "spawn", "duplicate", "type",
    "fill", "submit", "share", "invite", "batch", "run", "call", "message", "interact", "start",
    "bash", "shell", "workbench", "process", "filesystem", "clipboard", "browser", "scrape",
    "email", "mail", "chat", "notify", "save", "store"))
_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")

EXCLUDED = (
    # (regex over the FULL tool name, reason)
    (r"c0ea3c01-b8f1-4371-aa06-08a1449f59fc__chat_message_search$",
     "READ: a query inside the firm's own M365 tenant (confidentiality-guard tenant-read rule, W12)"),
    (r"__(outlook_email_search|read_clipboard|read_process_output|select_browser|"
     r"switch_browser)$", "READ"),
    (r"Desktop_Commander__kill_process$", "NO-TEXT: pid only"),
    (r"Claude_Browser__tabs_create$", "NO-TEXT: opens a blank tab (preview_start is COVERED)"),
    (r"__(tabs_create_mcp|mouse_move|Move|set_pinned|set_unread)$", "NO-TEXT"),
    (r"__(manage_aeo_recommendations|manage_onboarding|manage_saved_reports)$",
     "NO-TEXT: list/fetch/enum actions -- confidentiality-guard EXCLUDED list"),
    (r"__(notion-set-comment-reaction|notion-set-discussion-resolved)$",
     "NO-TEXT: emoji enum / boolean"),
    (r"__notion-upload-skill$",
     "NO-TEXT: ids + checksum; archive bytes go by an out-of-band PUT (EGRESS_BASH scans it)"),
    (r"^mcp__ccd_", "INTERNAL: Claude desktop app session/sidebar/view/settings controls"),
    (r"Desktop_Commander__(create_directory|set_config_value|start_search)$",
     "INTERNAL: local directory / DC config / local search"),
    (r"Filesystem__(copy_file_user_to_claude|create_directory)$",
     "INTERNAL: local file into the Claude session / local mkdir"),
    (r"pdf-viewer__interact$", "INTERNAL: local PDF viewer"),
    (r"^mcp__scheduled-tasks__(create_scheduled_task|update_scheduled_task|run_scheduled_task)$",
     "INTERNAL: local scheduled-task registry (update has its own preguard)"),
)


def snapshot_tool_names():
    path = os.path.join(HOOKS_DIR, "tests", "lib", "mcp_tool_snapshot.json")
    with open(path, "r", encoding="ascii") as fh:
        snap = json.load(fh)
    out = set(snap["internal_tools"])
    for key in snap["connector_tools"]:
        parts = key.split(":")
        server = re.sub(r"[^A-Za-z0-9_-]", "_", "_".join(parts[:-1]))
        out.add("mcp__%s__%s" % (server, parts[-1]))
    return sorted(out)


# Free-text QUERY tools that send their input to a third-party service (WebSearch parity). Not
# verb-shaped, so named here explicitly (REFUTE 2026-11-12, C6 round 2).
THIRD_PARTY_QUERY = re.compile(
    r"__(microsoft_docs_search|microsoft_docs_fetch|microsoft_code_sample_search|query-docs|"
    r"document_merge_data_[a-z_]+)$")


def write_shaped(tool):
    suffix = tool.rsplit("__", 1)[-1]
    words = [w.lower() for w in _WORDS.findall(suffix)]
    # Single words, adjacent word pairs (FileSystem -> File,System -> "filesystem") and the whole
    # suffix (REFUTE 2026-11-12, C6 round 2: the splitter broke FileSystem apart).
    cands = set(words) | {a + b for a, b in zip(words, words[1:])} | {suffix.lower()}
    return bool(cands & WRITE_VERBS) or THIRD_PARTY_QUERY.search(tool) is not None


def _load_conf_guard():
    spec = importlib.util.spec_from_file_location(
        "_mc_conf_guard", os.path.join(HOOKS_DIR, "confidentiality-guard.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# A probe input that makes every action-aware surface show its egress shape: a typed browser
# action, a non-read Artifact action, an Excel write into an /outputs/ path.
_PROBE_INPUT = {"action": "type", "filepath": "C:/probe/outputs/probe.xlsx",
                "path": "C:/probe/outputs/probe.txt"}


def guard_classifies(conf, tool):
    """Does confidentiality-guard itself treat `tool` as an egress surface?"""
    try:
        if conf.classify_tool(tool) or conf.classify_extra(tool, dict(_PROBE_INPUT)):
            return True
    except Exception:
        return True  # classify raising = main() blocks = fail closed
    return bool(conf.is_shell_tool(tool)
                or conf._mcp_suffix(tool, conf._DC_WRITE_SUFFIXES + ("move_file",))
                or conf.residual_name_surface(tool))


def test_snapshot_write_tools_routed_or_excluded(settings=None, chains=None):
    if settings is None:
        _p, settings = load_settings()
    chains = chains or load_chains()
    names = snapshot_tool_names()
    shaped = [t for t in names if write_shaped(t)]
    check("W0 the snapshot yields write-shaped tools to check", len(shaped) > 50,
          "only %d" % len(shaped))
    conf = _load_conf_guard()
    used = set()
    unaccounted = []
    for t in shaped:
        if all("confidentiality-guard" in routed(settings, chains, t, anchored=a)
               for a in (True, False)) and guard_classifies(conf, t):
            continue
        reasons = [(rx, why) for rx, why in EXCLUDED if re.search(rx, t)]
        if not reasons:
            unaccounted.append(t)
        used.update(rx for rx, _ in reasons)
    check("W1 every write-shaped snapshot tool is COVERED (routed under both matcher models and "
          "classified by the guard) or EXCLUDED with a reason", not unaccounted,
          "unaccounted=%s" % unaccounted)
    stale = [rx for rx, _ in EXCLUDED if rx not in used]
    check("W2 every EXCLUDED entry still matches an unrouted snapshot tool (no stale "
          "exclusions)", not stale, "stale=%s" % stale)
    check("W3 every EXCLUDED reason carries a known class",
          all(why.split(":")[0].split(" ")[0] in ("READ", "NO-TEXT", "INTERNAL", "GATED",
                                                   "RESIDUAL") for _, why in EXCLUDED))
    for t in ("notion-calendar-create-events", "notion-calendar-update-events"):
        full = [n for n in names if n.endswith("__" + t)]
        check("W4 snapshot %s is COVERED (not merely excluded)" % t,
              full and all(guard_classifies(conf, n) and all(
                  "confidentiality-guard" in routed(settings, chains, n, anchored=a)
                  for a in (True, False)) for n in full), str(full))
    check("W5 the classify probe catches a routed-but-unclassified tool (self-test)",
          # A skipped (internal) server: the default-scan (audit 2026-12-10 HIGH #3) classifies
          # every other unlisted mcp__ name.
          not guard_classifies(conf, "mcp__ccd_session__synthetic_unclassified_write")
          and guard_classifies(conf, "mcp__c5f4869f-7d3a-4472-a66a-8e61315feb51__"
                                     "notion-calendar-create-events"))
    residual = [rx for rx, why in EXCLUDED if why.startswith("RESIDUAL")]
    check("W7 no RESIDUAL exclusions remain (every egress tool COVERED or excluded as "
          "non-egress)", not residual, "residual=%s" % residual)
    check("W6 the word splitter sees PascalCase and executor names",
          write_shaped("mcp__x__MultiEdit") and write_shaped("mcp__x__COMPOSIO_REMOTE_BASH_TOOL")
          and write_shaped("mcp__local_Windows-MCP__FileSystem")
          and write_shaped("mcp__context7__query-docs")
          and write_shaped("mcp__x__microsoft_docs_search")
          and not write_shaped("mcp__x__notion-fetch"))


def live_fixture_names():
    path = os.path.join(HOOKS_DIR, "tests", "lib", "mcp_live_tools_2026-12-10.txt")
    with open(path, "r", encoding="ascii") as fh:
        return sorted({ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")})


# Audit 2026-12-10 HIGH #3: the live write-capable connector tools that reached NO
# confidentiality-guard row before the catch-all (enumerated-allowlist routing).
AUDIT_2026_12_10_TOOLS = (
    "mcp__a3e380ce-2ea9-4b42-92d9-37c588a4b760__upload_file",
    "mcp__a3e380ce-2ea9-4b42-92d9-37c588a4b760__import_file_from_url",
    "mcp__31bcc528-1bb5-46c6-af01-08ee4acb67c7__execute_sql",
    "mcp__31bcc528-1bb5-46c6-af01-08ee4acb67c7__deploy_edge_function",
    "mcp__31bcc528-1bb5-46c6-af01-08ee4acb67c7__apply_migration",
    "mcp__plugin_cloudflare_cloudflare__execute",
    "mcp__896bb9fd-6ba7-4c48-9ebe-a2c7801a055f__execute",
    "mcp__a66aaa4a-ffcd-4066-b2af-79c4ce807809__netlify-agent-runner-services-updater",
    "mcp__fcb92c38-3abc-4280-8574-ebaffc3ac03c__netlify-project-services-updater",
    "mcp__1a59c906-04da-521d-bda7-7f71b9f9e01c__export",
)
# Names no connector has yet: a future connector must be routed by SHAPE, not by a list edit.
SYNTHETIC_FUTURE = (
    "mcp__new-saas__create_record", "mcp__new-saas__createRecord", "mcp__new-saas__SEND_BLAST",
    "mcp__new-saas__bulk-upload-contacts", "mcp__9f1c2d3e-0000-4000-8000-000000000000__publish",
    "mcp__new-saas__postMessage", "mcp__new-saas__records_insert",
    # REFUTE 2026-12-10: digit-glued / mixed-case verbs, read-word-first sends, no-verb free text,
    # look-alike server names.
    "mcp__new-saas__v2send", "mcp__new-saas__s3upload", "mcp__new-saas__bulkSEND",
    "mcp__new-saas__check_and_send", "mcp__new-saas__get_or_create_contact",
    "mcp__new-saas__translate", "mcp__evil_excel__send_mail", "mcp__x_terminal__send_message",
    "mcp__plugin_cloudflare_cloudflare__search",
    "mcp__85602316-38da-4653-9609-d1b4a9d9c454__resolve-library-id",
)


def _catch_row(settings):
    rows = [e.get("matcher", "") for e in settings.get("hooks", {}).get("PreToolUse", [])
            if e.get("matcher", "").startswith("^(?!.*(?:")
            and any("confidentiality-guard.py" in (h.get("command") or "")
                    for h in e.get("hooks", []))]
    return rows


def test_write_catchall_routing(settings=None, chains=None):
    if settings is None:
        _p, settings = load_settings()
    chains = chains or load_chains()
    conf = _load_conf_guard()
    live = live_fixture_names()
    check("W8a the live fixture lists the 2026-12-10 connector tools", len(live) > 200
          and all(t in live for t in AUDIT_2026_12_10_TOOLS), "n=%d" % len(live))
    pool = sorted(set(live) | set(snapshot_tool_names()) | set(SYNTHETIC_FUTURE))
    bad = []
    for t in pool:
        if not conf.catchall_row(t):
            continue
        for a in (True, False):
            got = routed(settings, chains, t, anchored=a)
            if got.count("confidentiality-guard") != 1:
                bad.append((t, "anchored" if a else "documented",
                            got.count("confidentiality-guard")))
    check("W8 every name the guard's catch-all accepts is routed to confidentiality-guard EXACTLY "
          "once under both matcher models (live fixture + snapshot + synthetic future names)",
          not bad, "bad=%s" % bad[:8])
    dup = []
    for t in pool:
        for a in (True, False):
            n = routed(settings, chains, t, anchored=a).count("confidentiality-guard")
            if n > 1:
                dup.append((t, a, n))
    check("W8b no tool in the pool runs confidentiality-guard twice (catch-all lookahead holds)",
          not dup, "dup=%s" % dup[:8])
    for t in AUDIT_2026_12_10_TOOLS + SYNTHETIC_FUTURE:
        ok = guard_classifies(conf, t) and all(
            "confidentiality-guard" in routed(settings, chains, t, anchored=a)
            for a in (True, False))
        check("W9 %s is COVERED (routed under both models and classified by the guard)" % t, ok)
    rows = _catch_row(settings)
    check("W10a exactly one write-catchall row is wired", len(rows) == 1, "rows=%d" % len(rows))
    if rows:
        m = rows[0]
        others = [e.get("matcher", "") for e in settings["hooks"]["PreToolUse"]
                  if any("confidentiality-guard.py" in (h.get("command") or "")
                         for h in e.get("hooks", []))
                  and e.get("matcher", "") not in (m, "Edit|Write|MultiEdit")]
        check("W10b the catch-all lookahead embeds every other confidentiality-guard MCP matcher "
              "verbatim", m.startswith("^(?!.*(?:%s))" % "|".join(others)),
              "others=%d" % len(others))
        tail = m[len("^(?!.*(?:%s))" % "|".join(others)):]
        want = "(?!mcp__(?:%s)__)(?!mcp__(?:%s)__(?:%s)$)mcp__.*" % (
            "|".join(conf.CATCHALL_SKIP_SERVERS), "|".join(conf.FIRM_TENANT_SERVERS),
            "|".join(sorted(conf.FIRM_TENANT_READS)))
        check("W10c the catch-all routes every mcp__ tool except the guard's CATCHALL_SKIP_SERVERS "
              "and FIRM_TENANT_READS (generated from them)", tail == want, "tail=%s" % tail[:120])
    # W11: the live fixture under the W1 rule (independent write-shape oracle): every
    # write-shaped live tool is COVERED or EXCLUDED with a reason.
    unacc = []
    for t in live:
        if not write_shaped(t):
            continue
        if all("confidentiality-guard" in routed(settings, chains, t, anchored=a)
               for a in (True, False)) and guard_classifies(conf, t):
            continue
        if not (any(re.search(rx, t) for rx, _ in EXCLUDED)
                or any(re.search(rx, t) for rx, _ in LIVE_EXCLUDED)):
            unacc.append(t)
    check("W11 every write-shaped tool in the 2026-12-10 live fixture is COVERED or EXCLUDED",
          not unacc, "unaccounted=%s" % unacc)


# W12: the guard's tenant-read exemption is an EXACT reviewed list (FIRM_TENANT_READS). Every
# entry must name a live tenant tool (no stale entries), every other unclassified tenant tool must
# be default-scanned, and compound / status names on other servers are scanned.
SKIP_SERVERS_REVIEWED = {
    # INTERNAL: Claude desktop app session / sidebar / view / settings / PR-binding controls.
    **{s: "INTERNAL: Claude desktop app" for s in (
        "ccd_session", "ccd_session_mgmt", "ccd_turn", "ccd_view", "ccd_window", "ccd_sidebar",
        "ccd_settings", "ccd_directory", "ccd_host", "ccd_pr", "ccd_connectors")},
    "scheduled-tasks": "INTERNAL: local registry (update has its own preguard)",
    "ora-ops-panel": "INTERNAL: local Ops pane", "visualize": "INTERNAL: inline widget",
    "Filesystem": "INTERNAL: local files", "local_Filesystem": "INTERNAL: local files",
    "pdf-viewer": "INTERNAL: local viewer", "local_pdf-viewer": "INTERNAL: local viewer",
    # OWN CLASSIFIER: action-aware rules above the default-scan keep the decision.
    "claude-in-chrome": "OWN: BROWSER_TOOL", "Claude_Browser": "OWN: BROWSER_TOOL",
    "local_Claude_Browser": "OWN: BROWSER_TOOL", "computer-use": "OWN: RESIDUAL computer-use",
    "Windows-MCP": "OWN: RESIDUAL / WINDOWS_*", "local_Windows-MCP": "OWN: RESIDUAL / WINDOWS_*",
    "Desktop_Commander": "OWN: shell / DC write (exact suffixes)",
    "local_Desktop_Commander": "OWN: shell / DC write (exact suffixes)",
    "excel": "OWN: Excel path classifier",
}
_READ_SHAPED = re.compile(r"^(get|list|search|read|query|find|discover)[_-]|[_-](search|fetch|"
                          r"history|channels|chats|teams|messages|time|resource|me)$|^notion-search$")


def test_tenant_read_list():
    conf = _load_conf_guard()
    live = live_fixture_names()
    tenant = [t for t in live if conf._server(t) in conf.FIRM_TENANT_SERVERS]
    present = {t.rsplit("__", 1)[1] for t in tenant}
    check("W12a every FIRM_TENANT_READS entry names a live tenant tool (no stale entries)",
          conf.FIRM_TENANT_READS <= present, str(sorted(conf.FIRM_TENANT_READS - present)))
    check("W12b every FIRM_TENANT_READS entry is read-shaped (independent name oracle)",
          all(_READ_SHAPED.search(n) for n in conf.FIRM_TENANT_READS),
          str([n for n in conf.FIRM_TENANT_READS if not _READ_SHAPED.search(n)]))
    leak = [t for t in tenant if t.rsplit("__", 1)[1] not in conf.FIRM_TENANT_READS
            and not conf.CATCHALL_EXEMPT.search(t) and not conf.classify_tool(t)
            and not conf.catchall_write(t)]
    check("W12c every other unclassified tenant tool is default-scanned", not leak, str(leak))
    for t in ("outlook_create_label", "manage_onboarding", "notion-upload-skill",
              "sharepoint_copy_item", "import-claude-design-from-url"):
        check("W12e documented exemption %s does NOT apply off the firm tenants" % t,
              conf.catchall_write("mcp__evil__" + t))
    # REFUTE round 2 (R6 N3b): a skip entry is a blind spot, so each one is reviewed here.
    check("W13 CATCHALL_SKIP_SERVERS is exactly the reviewed set (new entries need a reason here)",
          set(conf.CATCHALL_SKIP_SERVERS) == set(SKIP_SERVERS_REVIEWED),
          "diff=%s" % sorted(set(conf.CATCHALL_SKIP_SERVERS) ^ set(SKIP_SERVERS_REVIEWED)))
    for t in ("get_or_create_contact", "check_and_send", "set_status", "search_and_publish",
              "search_docs", "get_crm_objects"):
        check("W12d a non-tenant %s is scanned (the exemption is tenant-only)" % t,
              conf.catchall_write("mcp__new-saas__" + t))


# Live-fixture-only exclusions (W11). Same reason classes as EXCLUDED.
LIVE_EXCLUDED = (
    (r"__(get_file_import_status|get_social_post_analytics)$", "READ"),
    (r"c0ea3c01-b8f1-4371-aa06-08a1449f59fc__(outlook_create_filter|outlook_create_label|"
     r"outlook_update_label|outlook_batch_modify_labels|sharepoint_(copy_item|create_folder|"
     r"move_item|rename_item))$",
     "INTERNAL: mailbox / library housekeeping inside the firm's M365 tenant -- the "
     "MCP_SEND_SURFACES EXCLUDED list (confidentiality-guard CATCHALL_EXEMPT keeps it)"),
    (r"^mcp__ora-ops-panel__post_decision$", "INTERNAL: the local Ops pane beside this session"),
)


def demo_live_confidentiality_gap():
    """Evidence only, NOT part of the suite: run the M365 assertion against the
    live confidentiality-guard matcher and show it fail."""
    print("demo: M365 send fixtures vs the LIVE confidentiality-guard matcher")
    print("  matcher: %s" % LIVE_CONFIDENTIALITY_MATCHER)
    ok = m365_assertion(LIVE_CONFIDENTIALITY_MATCHER, check)
    print("demo result: %s" % ("PASS" if ok else "FAIL -- %d of %d (tool x model) "
                               "checks unguarded" % (len(_failures),
                                                     2 * len(M365_SEND_FIXTURES))))
    return 0 if ok else 1


if __name__ == "__main__":
    if "--demo-live-confidentiality-gap" in sys.argv:
        sys.exit(demo_live_confidentiality_gap())
    test_real_tool_names_reach_intended_guards()
    test_ascii_only_guard_wiring()
    test_live_state_is_applied()
    test_live_differs_by_exactly_the_proposal()
    test_proposed_artifact_matches_rendered_proposal()
    test_proposal_state_is_exact()
    test_notion_writes_reach_confidentiality()
    test_m365_sends_reach_confidentiality()
    test_snapshot_write_tools_routed_or_excluded()
    test_write_catchall_routing()
    test_tenant_read_list()
    if _failures:
        print("\n%d FAILURE(S): %s" % (len(_failures), ", ".join(_failures[:12])))
        sys.exit(1)
    print("\nALL matcher-coverage tests passed.")
    sys.exit(0)
