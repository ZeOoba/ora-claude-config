#!/usr/bin/env python3
r"""ORA autonomy gate (PreToolUse) — preserves the human gates under defaultMode=bypassPermissions.

With bypassPermissions, permission prompts never fire, so invariants 1 and 2 are enforced
here instead (hooks run in every mode, including scheduled/headless sessions):

  GATE 1 — external email: any send-via-outlook.ps1 invocation naming a recipient outside
           @oxfordra.net anywhere in the command is blocked, regardless of which flag (or
           flag alias/prefix) introduces it. Internal fleet sends (ggoldberg/egoldberg) pass
           untouched.
           Override: allow-external-send  (scope external-send, 5 min, SINGLE-USE,
           and it must NAME every external recipient of the send)
  GATE 2 — website (oxfordra.net): blocked across every reachable path —
             (a) `netlify deploy ... --prod` via the CLI,
             (b) a raw-shell write (cp/mv/redirect/...) into the site tree,
             (c) Edit/Write into a website-canonical or oxford-site tree,
             (d) a merge or push that updates ZeOoba/Website `main`, which Netlify publishes
                 (gh pr merge, gh repo sync, GitHub API/GraphQL merges, git push), and
             (e) any Netlify MCP *-updater tool (prod deploy / project / CSP+headers).
           Reads, feature-branch pushes and preview deploys pass untouched.
           Not seen (text analysis): a verb or path held in a variable or script file, and a
           relative redirect/cp/touch run from inside the site tree (b covers in-place edits,
           `git restore` and `git checkout <path>`/-f there; reset --hard, stash and clean only
           when the command names the site folder). Also not seen: a terminal or REPL already
           sitting in the site folder, a command list built in a Python variable, a branch another
           session checks out between this check and the push, and the desktop app's own
           auto-merge switch (mcp__ccd_pr__set_auto_merge), which no hook entry covers.
           Overrides: allow-website-write   (scope website-write,  60 min, multi-use) -> b, c
                      allow-website-deploy  (scope website-deploy,  5 min, SINGLE-USE) -> a, d, e
  GATE 1b — ms365 MCP email sends (outlook_send_mail / outlook_forward_mail /
           outlook_send_draft): blocked unless EVERY recipient is strictly @oxfordra.net
           (full-string match: lookalike domains, display-name forms, and a list smuggled into
           one string all count as external). outlook_send_draft carries no recipients, so it
           always needs a token, and the token must name `draft:<messageId>`.
           Override: allow-external-send (same tier and binding as GATE 1).
  GATE 1e — ms365 outlook_update_draft: same recipient rule as GATE 1b applied to the
           to/cc/bcc the update SETS. Any entry that is not one plain @oxfordra.net address needs
           an external-send token naming each such address; an update with no recipient, only
           internal ones, or empty arrays passes. Keys outside the verified schema, non-array
           recipient fields, non-string entries and a blank messageId fail closed.
           Override: allow-external-send (same tier and binding as GATE 1).
  GATE 1f — ms365 teams_create_chat: a chat send token names the chat id, not its members, so
           membership is gated at CREATION with the GATE 1b rule. Every `members` entry must be one
           plain @oxfordra.net UPN; anything else (an outside UPN, or an AAD object id, which cannot
           be proven internal) needs an external-send token naming it exactly as written. Keys outside
           the verified schema (members/chatType/topic), a non-array or empty `members`, and
           non-string entries fail closed.
           Override: allow-external-send (same tier and binding as GATE 1).
  GATE 1c — Teams MCP sends (teams_send_chat_message / teams_send_channel_message /
           teams_reply_channel_message): always blocked without a token naming the destination
           (`teams:<chatId>` or `teams:<teamId>/<channelId>`).
           Override: allow-external-send (same tier and binding as GATE 1).
  GATE 3 — HubSpot CMS MCP writes (manage_blog_post / manage_landing_page /
           manage_website_page): an exact-case ALLOWLIST of read actions passes; every other
           action, an unknown action, BATCH, or a malformed input is a write and blocks. A
           website-page PUBLISH/REMOVE/RESTORE/NAV_* with an explicit mode="PREVIEW" writes
           nothing and passes. Override: allow-hubspot-cms-write (scope hubspot-cms-write,
           10 min, multi-use: a page edit is several calls ending in a publish).
  GATE 3b — HubSpot manage_social_posts (public social channels, 2026-11-08): previews
           (confirmed absent/false), a minimal confirmed DRAFT create (no broadcastGuid, no
           publishAt) and a minimal CANCEL pass; anything else confirmed (PUBLISH_NOW,
           SCHEDULE, publishAt, UPDATE, unknown action) needs allow-hubspot-social-publish
           (scope hubspot-social-publish, 5 min, SINGLE-USE). Unknown keys and non-bool
           `confirmed` fail closed.
  GATE 1h — generic remote executors (follow-up to #452, 2026-11-12): Composio / Rube
           MULTI_EXECUTE_TOOL, REMOTE_BASH_TOOL, REMOTE_WORKBENCH, RUBE_EXECUTE_RECIPE and
           RUBE_MANAGE_RECIPE_SCHEDULE (any name in that family) can send
           mail, post messages or run arbitrary code off-machine, and their payload names no
           verifiable recipient. Every call needs an external-send token naming
           `executor:<TOOL>` (e.g. executor:COMPOSIO_MULTI_EXECUTE_TOOL), single-use.
           RUBE_CREATE_UPDATE_RECIPE stores a recipe and is NOT gated here (confidentiality-guard
           still scans it). Override: allow-external-send (same tier and binding as GATE 1).
  GATE 1g — Notion Calendar notion-calendar-create-events / notion-calendar-update-events
           (egress audit 2026-11-12, M02; Gate 1d parity). create: any attendee or resource
           address, or any stray address outside the prose fields, that is not one plain
           @oxfordra.net address needs an external-send token naming it; no external address ->
           pass. update (UPDATE or RSVP): always gated, existing attendees are invisible to the
           hook; the token names `ncal-<update|rsvp>:<eventId>:<sha256[:16] of the whole input>`
           for every update in the call and nothing else (Gate 1d parity), so an approval for one
           call cannot be spent on another or on a subset; outside parties the call names are
           shown in the block message, display-only. An eventId outside printable ASCII, or with
           a space (leading/trailing included), ',' or ';', fails closed. Unknown keys and malformed shapes fail closed.
           cancel-events is ids-only and belongs to mcp-delete-guard. Override: allow-external-send (same tier as GATE 1).
  Gates 1b/1c/1d/1e/1f/1g/3/3b match on the tool-name SUFFIX after the last "__", so a reinstalled
  connector with a new id stays gated. They fail CLOSED on any anomaly once a gated tool is
  named, including a payload too malformed to parse. This gate covers Claude Code sessions
  and the CC/MCP scheduled fleet only; hooks do not run inside Cowork (LAMS) sessions.

  KNOWN RESIDUALS (adversarial review, 2026-09-30 -- accepted, not silently ignored):
   * A draft-send token names the DRAFT, not its contents. GATE 1e closes the recipient re-point
     (outlook_update_draft with an external to/cc/bcc needs its own token), but subject, body and
     any other field of an approved draft can still be rewritten before the send, and
     outlook_create_draft stays deliberately ungated (drafting is the normal Outlook-pane
     workflow). Approve a draft only after reading its final content. The window is the token
     TTL (5 min, single-use).
   * create_reply_draft / create_reply_all_draft are ungated, and the live schemas (read
     2026-10-01) show no recipient parameter: only messageId/body/bodyType/comment, with
     recipients derived from the source message (reply-all expands to every original recipient).
     So a reply draft cannot be pointed at an arbitrary address and the update_draft gate covers
     any later change; the residual is that a draft's derived recipients are not in any payload,
     so read them before approving a send.
   * outlook_create_event with a non-default `calendarId` and NO attendees passes ungated. The live
     schema gives no evidence that creating an event on a shared calendar mails anyone (invitations
     are tied to `attendees`), but it was not exercised -- no write tool can be tested read-only --
     so it is unverified, not proven safe. Gating a non-empty `calendarId` would be the
     conservative fix if a shared or group calendar with outside members ever exists.
   * An existing teams chat's members are not visible to the hook: a teams_send_chat_message
     token names the chat id, so approve a send only into a chat whose members you have read.
     Gate 1f closes the creation path only.
   * TOKEN BINDING IS NARROWER ON PAPER THAN THE NAMES SUGGEST (Opus 5.5 review, 2026-10-01):
       - A token is not bound to a TOOL where it names only addresses: one minted for an
         outlook_send_mail recipient also authorizes teams_create_chat naming that same address.
         (A send into the resulting chat still needs its own `teams:<chatId>` token.) Gate 1d's
         update/delete/respond, vacation and filter tokens ARE bound to the operation and the
         exact input (digest), as are Gate 1g's Notion update/RSVP tokens; create_event, Notion
         create-events, Gate 1b/1e/1f recipient tokens and `draft:` / `teams:` id tokens are not.
       - A `teams:<chatId>` token does not bind the message text.
       - A GUID member token approves an opaque identity, so the id-not-contents caveat moves
         onto the GUID; Gate 1f only forces a human to name it.
   * "@oxfordra.net" is a DOMAIN test, not proof of an employee: a distribution list, mail
     contact or renamed guest at that domain with outside members, or mailbox forwarding, is
     internal to Gates 1b/1e/1f and 1d. Only a tenant audit settles whether any exists.
   * sharepoint_upload_file / update_file / copy_item into a folder that is already shared
     externally are not gated here (confidentiality-guard scans the text; nothing gates the
     destination's audience).
   * HOOKS DO NOT RUN IN COWORK (LAMS) sessions, where the same ms365 tools are exposed
     (as mcp__ms365__*). Every gate in this file, 1e included, protects Claude Code sessions
     and the CC/MCP scheduled fleet only.
   * GATE 1d -- ms365 outlook_create_event / update_event / delete_event / respond_to_event /
     set_vacation / create_filter. create_event: external attendee needs an external-send token
     naming it. update/delete/respond: always (existing attendees are invisible to the hook);
     token names event-<update|delete|respond>:<eventId>:<sha256[:16] of the whole input>, so an
     approval for one action cannot be spent on another. An eventId outside printable ASCII,
     or with a space (leading/trailing included), ',' or ';', fails closed. set_vacation: unless externalAudience is
     exactly "none" (or the call disables auto-replies); token names
     vacation:<audience>:<sha256[:16] of the whole input>; an empty or omitted externalAudience is
     named "unspecified", and any other audience must pass the same rule as an eventId or the call
     fails closed. create_filter: always (standing rule);
     token names filter:<sha256[:16] of the whole input>. Input keys VERIFIED 2026-10-01 against the live
     connector schemas (all additionalProperties:false); unknown keys fail closed. Live-schema
     fixtures are pinned in the test suite (test_live_schema_*).
   * The confidentiality-guard matcher in settings.json names the retired Composio tools
     (OUTLOOK_SEND...), so ms365 sends get no confidential-term scan. Separate fix.
   * Tool names that change (e.g. a renamed "..._v2") are not matched; the tests pin the
     current connector's names.

Exit 2 = block (stderr is shown to the model). Unparseable input (not a JSON object,
including RecursionError/oversized-int/invalid-UTF-8 on direct invocation) fails CLOSED -- see main().

OVERRIDE TOKENS (hardened 2026-07-16, Gabriel-ratified; shared contract since 2026-07-17)
-----------------------------------------------------------------------------------------
A token lives at:  hooks/sessions/<session_id>/overrides/<name>

and its content must be:

    scope: website-deploy
    session: <the session_id it was minted in>
    recipients: a@x.com, b@y.com     # external-send ONLY; every external recipient
    reason: <free text — for the human audit trail>

It may be created ONLY after Gabriel's explicit in-turn confirmation in a live session.

The contract itself -- path resolution and traversal defense, size cap, duplicate-key
refusal, TTL/clock-skew/future-dating, single-use consumption -- lives in
hooks/lib/override_tokens.py, SHARED with git-prepush-doctrine-gate.py. Read that module
for WHY the token has this shape (the four defects of the retired flat mtime-only sentinel,
each confirmed empirically) and for its HONEST LIMITS -- notably that session-scoping is
scoping, NOT authentication. It was inline here until 2026-07-17; two gates enforcing the
same security-critical rules from two copies is a drift hazard.

What stays THIS gate's own, because the shared contract cannot know it:
  - Severity split: a write grant cannot open a deploy, and vice versa (defect 2).
  - The recipient binding: an allow-external-send token must NAME every external recipient,
    so a token approving one counterparty cannot reach another. Rides into token_grants as
    its extra_check, and is evaluated BEFORE a single-use token is consumed.
  - Deploy/send tier: 5-minute TTL, consumed at gate-pass. "Gabriel just said yes" is short.

Everything fails CLOSED. No session_id, no token, wrong scope, wrong session, unparseable,
oversized, duplicate keys, future-dated, un-consumable, or an unnamed recipient -> block. A
false positive costs a retry; a false negative publishes to the live site.

Consequence of the split, by design: a command that trips BOTH a deploy gate and a site-write
gate (e.g. `netlify deploy --prod --dir=oxford-site/dist > deploy.log`) needs BOTH tokens. That
is fail-closed and rare — the ordinary `netlify deploy --build --prod` run from inside the repo
names no site marker and needs only allow-website-deploy.

MATCHER HARDENING (2026-07-17, Gabriel-ratified — five detection gaps, independent of any
override token)
-------------------------------------------------------------------------------------------
Adversarial review of the token hardening above (four parallel lenses + personal spot-checks)
found that the underlying DETECTION matchers -- not the token layer -- had five real,
reproducible bypasses. Each let a real malicious command evade detection so completely that
no override was ever even needed: exit 0, no block, nothing to log.
  1. EMAIL_RE required a dot in the domain (`+` on the trailing group) -- `attacker@evilhost`
     (no TLD) was invisible to it. Fixed: `*` (zero-or-more), so a dotless recipient is still
     email-shaped and still caught.
  2. RECIPIENT_FLAGS gated Gate 1 on the literal substrings -to/-cc/-bcc. send-via-outlook.ps1
     has exactly one parameter starting with T ($To), so PowerShell's unambiguous-prefix
     binder resolved a bare `-T` to `-To` while never containing "-to". Fixed by DROPPING the
     flag precondition entirely: if send-via-outlook.ps1 appears in the command, scan for an
     external-shaped recipient anywhere in it, full stop -- closes this AND every other
     possible flag alias at once, and is strictly no looser (a command with no recipient text
     still finds nothing).
  3/4. NETLIFY_INVOKE_RE anchored "netlify" to a command-boundary position (start, after
     ;/&/|/$() ) specifically so quoting/echoing wouldn't trip it -- but `cmd /c netlify
     deploy --prod` and `powershell -Command "netlify deploy --prod"` both precede "netlify"
     with a space or a quote, never the anchor set, and both reached exit 0. Fixed by
     de-anchoring to a bare word-boundary match, same breadth-over-precision tradeoff Gate 2b's
     site marker already makes deliberately (see check_bash's comment there): closes both
     indirection forms and any future wrapper (bash -c, Invoke-Expression, a doskey macro) at
     once, at the cost of also tripping on a commit message that merely mentions the phrase --
     a false positive costs a retry; a false negative publishes to the live site.
  5. check_file_write matched only the LITERAL file_path substring -- a directory
     junction/symlink pointing INTO the site tree from an innocuous-looking name (whose own
     path text names no site marker) evaded it entirely. Fixed: also check os.path.realpath()
     (follows junctions/symlinks to their real target; works even for a not-yet-existing file,
     the ordinary Write-a-new-file case). Residual, accepted gap: cannot help a relative
     file_path evaluated against a different effective cwd than this hook process's -- but
     Claude Code's Write/Edit/NotebookEdit tools are documented to always pass an absolute
     path, so that shape is a tool-contract violation, not something this gate can close.

All five were personally reproduced against the live gate with a passing control before the
fix (the equivalent already-blocked form) and locked in as regression tests in
hooks/tests/test-ora-autonomy-gate-core.py. Survived a 3-round independent adversarial gauntlet
(each round explicitly tasked with trying to break the PRIOR round's fix) before landing --

HONEST LIMIT (found by Round 1 of that gauntlet, Gabriel-acknowledged, follow-up scoped
separately -- NOT fixed by the five patches above, and cannot be by better regexes on one
command's text): a recipient or executable reference built via VALUE INDIRECTION --
a PowerShell variable, string concatenation, `Get-Content` on a file, an environment
variable set in an EARLIER Bash call -- is invisible to a detector that only scans the
literal text of the CURRENT command. Proven live: `$to = $a + '@' + $b + '.' + $c; ...
-To $to` reaches Gate 1 unblocked; splitting `$env:D = 'net'+'lify'` into one Bash call and
`& $env:D deploy --prod` into a second reaches Gate 2a unblocked -- neither call's text ever
contains all the required literal substrings together, though the two together perform a
real deploy. This is NOT new: the ORIGINAL anchored NETLIFY_INVOKE_RE and the ORIGINAL
flag-gated EMAIL_RE were equally blind to it before 2026-07-17 -- it is a structural ceiling
of "detect by parsing shell text", not a regression these fixes caused or could have
prevented. Closing it for real means enforcing at the actual outbound action (wrapping the
netlify CLI/API call or the Outlook send itself) rather than the invoking shell command --
a different architecture, scoped as separate follow-up work, not a patch to this file. See
hooks/tests/ for the accumulated regression coverage from all three rounds.

ALSO DEFERRED to the same follow-up (Round 2 of the gauntlet, same category: referring to a
sensitive target via an alternate reference rather than its literal canonical form, not
fixable by better regexes on literal text):
  - Hardlinking (or an already-defined shell alias/function/profile wrapper for) another name
    to send-via-outlook.ps1's content, then invoking THAT name -- the substring
    "send-via-outlook.ps1" never appears in the command at all.
  - Single-command string-BUILDING of "netlify" via concatenation evaluated by PowerShell
    within one `-Command "..."` argument (e.g. `& ('net'+'lify') deploy --prod`) -- the literal
    contiguous word never appears in the raw text for the word-boundary regex to match, even
    though it is one Bash tool call, not two.
  - A file-level HARDLINK from an innocuous-looking outside path to an existing file inside the
    site tree: os.path.realpath() (fix #5) resolves symlinks/junctions by following a stored
    target, but a hardlink has no target to resolve -- both names are equally "real" paths to
    the same inode, and check_file_write only ever sees the outside one. Closing this would need
    inode/`st_ino` comparison against the live site tree, not path resolution -- a different,
    heavier mechanism, not a quick patch.

ROUND 3 FIXES (final gauntlet round, 2026-07-17):
  6b. NFKC (fix 6) folds compatibility forms (fullwidth, mathematical-alphanumeric) but does
      NOT strip zero-width/format characters (Cf: ZWSP U+200B, RTL override U+202E, ...) or
      combining marks (Mn: e.g. combining low line U+0332) inserted MID-WORD -- these break
      the contiguous `\bnetlify\b` / EMAIL_RE match without being visible. Proven live: a ZWSP
      inside "netlify" or inside "send-via-outlook.ps1" (breaking the trigger phrase itself)
      or inside a recipient's local-part all reached exit 0. Fixed: strip Cf/Mn category
      characters (after NFKC) before any matching -- legitimate infra command/path text has
      no legitimate reason to contain them.
  7b. check_mcp gated only tools ending in "-updater" (an allow-by-default deny-list of one
      suffix) -- a hypothetical netlify MCP tool with any other mutating-shaped name would
      evade it entirely (not proven against a currently-registered tool, but the matcher
      itself is provably narrow). Fixed: invert to deny-by-default -- gate anything
      containing "netlify" that does NOT end in "-reader", rather than allow anything that
      doesn't end in "-updater". Every real reader tool in the current connector (deploy/
      extension/project/team/user-services-reader) still passes; every current and any
      future mutating tool is now gated regardless of its exact suffix.
  8. FOUNDATIONAL, found while verifying fix 6b: main()'s `json.load(sys.stdin)` decoded
     using sys.stdin's PLATFORM-DEFAULT encoding (cp1252 on this machine), not UTF-8. A real
     multi-byte UTF-8 payload byte does not reliably raise under that decoder -- it SILENTLY
     MOJIBAKES. Proven live: a UTF-8-encoded soft hyphen (2 bytes: 0xC2 0xAD) decoded as
     cp1252 became TWO wrong characters, one of them a spurious VISIBLE character that broke
     a `\bnetlify\b` match which should have blocked -- undermining every Unicode fix in this
     file (6, 6b, 7b) for any invocation whose payload contains literal, non-\uXXXX-escaped
     non-ASCII bytes. Every OTHER test in this suite is blind to this because Python's own
     json.dumps(ensure_ascii=True) default already escapes non-ASCII to plain ASCII \uXXXX --
     but a serializer that does NOT ascii-escape (e.g. JavaScript's JSON.stringify, plausibly
     what the real harness uses) would not. Fixed: `sys.stdin.reconfigure(encoding="utf-8",
     errors="strict")` before reading, same pattern as git-prepush-doctrine-gate.py's
     stdout/stderr reconfigure. `errors="strict"` deliberately, not "replace" -- a genuinely
     malformed (non-UTF-8) byte sequence should raise and hit the unparseable-input path (now
     fail-CLOSED, 2026-09-30), not get silently replaced with U+FFFD (which could
     reintroduce the same class of spurious-character corruption this fix closes).

2026-09-18 -- check_file_write ONLY: Claude-managed slug-directory exemption.
  Claude Code derives a directory name from the project path -- `~/.claude/projects/
  C--Users-Owner-website-canonical/` and `%TEMP%/claude/C--Users-Owner-website-canonical/
  <session>/scratchpad/`. Those SLUGS embed a site marker, so check_file_write blocked
  every Write to this session's own memory directory and to the harness-mandated
  scratchpad -- neither of which is the site tree at all. Confirmed live 2026-09-18:
  exit 2 on both, with the site-tree controls blocking correctly alongside. A session in
  this project therefore could not save a memory without minting a live-site write
  override, which is strictly worse than the write it actually wanted.
  This is NOT a re-litigation of the paragraph below. That paragraph is about Gate 2b's
  BASH matcher, where the undecidable question is "which command consumes this quoted
  token, and does that command write" -- four attempts, four confirmed bypasses (see
  memory/feedback_autonomy_gate_matcher_cannot_be_safely_narrowed.md, incl. the Round 4
  real-tokenizer attempt). Here there is no shell, no quoting and no argv: one absolute
  path, and realpath() answers the only question asked -- where do the bytes land.
  The exemption is keyed on the RESOLVED real path, deliberately not on the literal path
  text: the resolved path is where the write truly goes, so a junction/symlink named to
  look like a memory or scratchpad directory while pointing into the site tree resolves
  back OUT of the exemption and still blocks. Fail-closed on every uncertainty -- if
  realpath() raises, or the path is not a normalization fixed point, or an anchor root
  cannot be resolved, or an anchor root itself sits inside the site tree, no exemption
  exists and the block stands. See _SLUG_DIR_EXEMPTIONS and check_file_write.
  The first draft of this got the central claim WRONG and an adversarial pass caught it:
  it resolved the NORMALIZED path while the tool opens the LITERAL one, so "realpath()
  answers where the bytes land" was false for every path the two disagree on -- three
  proven exit-0 writes into a site checkout. Fixed in check_file_write; the same pass also
  found that this predates the exemption (a junction whose name carries an invisible
  character bypassed the plain marker match on main too, no slug involved), so the raw
  path's realpath is now marker-matched unconditionally, exemption or not.
  ACCEPTED RESIDUAL (TOCTOU, new with this exemption, cannot be closed here): between this
  hook's realpath() and the tool's open(), a concurrent process from the same session could
  swap an exempt directory for a junction into the site tree. Pre-exemption, slug-named
  paths blocked on literal text regardless of filesystem state, so the race had no window;
  now the window is hook-exit to tool-open. A PreToolUse hook structurally cannot close it
  -- only a PostToolUse verifier that re-resolves the path AFTER the write can see that
  state. Logged as a follow-up, not a blocker: winning the race requires an already-
  compromised session, which has cheaper paths to the same outcome.

STILL NOT IN SCOPE (deliberately): Gate 2b's BREADTH itself -- SITE_PATH_MARKERS and
SITE_WRITE_INDICATORS matching ANYWHERE in a command, unrelated occurrences included. See
memory/feedback_autonomy_gate_matcher_cannot_be_safely_narrowed.md — three adversarial review
rounds each found a real bypass in one 2026-07-16 attempt to NARROW that specific matcher
(make it require the marker and indicator to be related); the broad match there is correct
and stays untouched. Today's fixes are the opposite direction (WIDENING detection to close
false negatives elsewhere), which is a different risk profile, not a re-litigation of that
finding.
"""
import hashlib
import inspect
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
sys.path.insert(0, LIB_DIR)
try:
    from site_markers import SITE_PATH_MARKERS  # noqa: E402
except Exception:
    # Fallback matches site_markers.py's current value. This hook's own stated
    # philosophy is fail-open-on-MODULE-malfunction (payload parsing fails closed, see main()), so a missing/broken shared module
    # should not crash it -- but a hardcoded fallback keeps Gate 2 functional
    # rather than silently disabling it entirely.
    SITE_PATH_MARKERS = ("website-canonical", "oxford-site")

try:
    from text_normalization import STRIP_CATEGORIES  # noqa: E402
    # Shape-validate the shared value before trusting it -- the same defensive move the
    # override_tokens `consume`-signature check below makes for the same reason. A module
    # that imports cleanly but exports the wrong TYPE (None, an int, a list of ints) does
    # not fail here; it raises inside _normalize_for_matching on EVERY call, and an
    # uncaught exception exits 1 -- non-blocking, i.e. BOTH gates silently off on every
    # tool call in the session. Confirmed 2026-09-18: `STRIP_CATEGORIES = None` produced
    # exit 1 even for a benign `git status`. Wrong shape routes to the fallback instead.
    if (not isinstance(STRIP_CATEGORIES, tuple) or not STRIP_CATEGORIES
            or not all(isinstance(c, str) for c in STRIP_CATEGORIES)):
        raise TypeError("STRIP_CATEGORIES must be a non-empty tuple of str")
except BaseException:
    # Fallback matches text_normalization.py's current value, and exists for exactly the
    # reason the SITE_PATH_MARKERS one does: an uncaught ImportError here exits 1, which
    # PreToolUse treats as a NON-BLOCKING error -- the tool call PROCEEDS and BOTH gates
    # are silently off. A stale-but-present tuple is strictly better than no gate.
    #
    # BaseException, deliberately wider than the SITE_PATH_MARKERS block above it: a
    # shared module that called sys.exit() at import time raises SystemExit, which
    # `except Exception` does NOT catch -- and sys.exit(0) in particular would take this
    # hook to exit 0, disarming every gate with no error at all. Contrived for a constants
    # module, but the cost of the wider catch is nil and the failure is silent.
    #
    # This copy is pinned to the canonical tuple by
    # test-ora-autonomy-gate-core.py::test_strip_categories_fallback_matches_shared_module,
    # which reads this literal out of the source and compares it to the shared module.
    # A fallback nothing pins is just the pre-2026-09-18 duplicate under another name.
    STRIP_CATEGORIES = ("Cf", "Mn")

# The write-verb battery is SHARED (audit 2026-12-21): this gate's own list below missed `sed -i`,
# touch, dd, rsync, in-place script writes and file-rewriting git. It is a UNION with that list, so
# a missing module costs the extra verbs and never the gate.
try:
    from tool_call_paths import shell_may_write  # noqa: E402
    shell_may_write("probe")
except BaseException:  # SystemExit included, same reason as the import above
    def shell_may_write(command):
        return False
try:
    from tool_call_paths import strip_data_heredoc_bodies  # noqa: E402
    strip_data_heredoc_bodies("probe")
except BaseException:  # searching a data body too only gates more
    def strip_data_heredoc_bodies(text):
        return text, False

# The token contract is SHARED with git-prepush-doctrine-gate.py (hooks/lib/override_tokens.py):
# path resolution + traversal defense, size cap, UTF-8, duplicate-key refusal, TTL with
# clock-skew tolerance and future-dating refusal, single-use consumption, and the
# ORA_OVERRIDE_SESSIONS_DIR test seam. It lived here inline until 2026-07-17; two gates
# enforcing the same security-critical rules from two copies is a drift hazard, and the
# copies had already begun to diverge (this one returned a bool, that one returns the parsed
# fields so `reason:` reaches the audit trail).
#
# The fallback below is NOT a looser local check -- it is the STRICTEST possible one: if the
# validator cannot be loaded, no override is reachable at all, so every gated action blocks.
#
# Getting here wrong is subtle, and an earlier version of this refactor did (adversarial
# review, 2026-07-17). Letting the ImportError propagate looks fail-closed and is NOT: a
# PreToolUse hook that exits 1 is treated as a NON-BLOCKING error and the tool call PROCEEDS
# -- so a broken shared module would have silently disabled Gates 1 and 2 and let a prod
# deploy through, leaving only a traceback the model never sees. Nor can we sys.exit(2) at
# import time: this hook runs on EVERY PreToolUse call, so that bricks the whole session
# (cf. the confidentiality-guard self-deadlock).
#
# So: degrade to "no override exists". Ungated calls still pass (availability preserved);
# every gated call finds no token, falls through to block(), and exits 2. Fail-closed exactly
# where it matters. This coupling is new -- the doctrine gate shares this module, so an edit
# made for its benefit can break this gate -- which is precisely why it must degrade safely.
try:
    from override_tokens import Tier, token_grants, token_path  # noqa: E402
    # SIGNATURE GUARD (2026-08-24, adversarial review of the consume-param fix below): a
    # plain `from ... import token_grants` succeeds even against an OLDER override_tokens.py
    # that predates the `consume` keyword this file now always passes -- the import itself
    # cannot fail on a missing parameter, only a call can. Left unchecked, that call raises
    # TypeError at every gated action, which the PreToolUse dispatcher (pretooluse-
    # dispatcher.py) does NOT treat as a block (only an explicit sys.exit(2) blocks) -- so a
    # version-skewed shared module (this environment routinely runs several concurrent
    # sessions and worktrees against a shared ~/.claude checkout; override_tokens.py is
    # edited for the doctrine gate too) would silently fail OPEN instead of closed, defeating
    # the entire point of the except-Exception fallback below. Forcing the check here, before
    # TOKEN_CONTRACT_LOADED is set True, routes an incompatible module through that same
    # fallback -- every gated action blocks, exactly like any other broken-module case.
    if "consume" not in inspect.signature(token_grants).parameters:
        raise ImportError(
            "override_tokens.token_grants() is missing the 'consume' parameter -- "
            "stale/skewed shared module; degrading to the fail-closed stub"
        )
    # EXTERNAL_SEND is SHARED with check_external_send.py (send-via-outlook.ps1's own
    # outbound-action check, 2026-07-17 -- see email_send_tier.py's module docstring for
    # why: the two enforcement points must never diverge on what "authorized" means).
    # Imported in the SAME try so a broken email_send_tier.py degrades exactly as fail-
    # closed as a broken override_tokens.py -- see the fallback block below.
    from email_send_tier import EXTERNAL_SEND, INTERNAL_DOMAIN, is_external, \
        recipients_authorized as _recipients_authorized  # noqa: E402
    # WEBSITE_DEPLOY is SHARED with check_website_deploy.py (the netlify CLI wrapper's own
    # outbound-action check, website-canonical/scripts/netlify-guard.js, 2026-07-17 -- same
    # rationale as EXTERNAL_SEND/email_send_tier.py above: the two enforcement points must
    # never diverge on what "authorized" means). Imported in the SAME try so a broken
    # website_deploy_tier.py degrades exactly as fail-closed as a broken override_tokens.py.
    from website_deploy_tier import WEBSITE_DEPLOY  # noqa: E402
    TOKEN_CONTRACT_LOADED = True
except Exception:
    TOKEN_CONTRACT_LOADED = False

    class Tier(object):
        """Inert stand-in so the tier table below still builds and block() can still render
        a message. Carries no validation logic -- token_grants is what refuses. If the real
        Tier gains a field this drifts, but only on a path where everything already blocks."""

        def __init__(self, name, scope, ttl, single_use=False, requires_extra_check=False):
            self.name = name
            self.scope = scope
            self.ttl = ttl
            self.single_use = single_use
            self.requires_extra_check = requires_extra_check

    def token_grants(session_id, tier, extra_check=None, consume=True):
        return None  # no validator -> no grant, ever

    def token_path(session_id, name):
        return None

    INTERNAL_DOMAIN = "@oxfordra.net"
    EXTERNAL_SEND = Tier("allow-external-send", "external-send", 300, single_use=True,
                         requires_extra_check=True)
    WEBSITE_DEPLOY = Tier("allow-website-deploy", "website-deploy", 300, single_use=True)

    def is_external(address):
        return not address.lower().endswith(INTERNAL_DOMAIN)

    def _recipients_authorized(fields, external):
        return False  # no validator -> no grant, ever (mirrors token_grants above)

# Display-only (PR #481 follow-up): names a claim left by a gate-pass killed mid-spend, which
# otherwise refuses a valid-looking token on every retry with no explanation. Imported on its
# own so a module without it costs the note, never the gate (it cannot grant anything).
try:
    from override_tokens import stuck_claim_note  # noqa: E402
except Exception:
    def stuck_claim_note(session_id, tier):
        return ""

WEBSITE_WRITE = Tier("allow-website-write", "website-write", 3600)
# HubSpot CMS pages/posts are public-facing content (CLAUDE.md: publishing or modifying public
# content needs explicit permission). Multi-use on purpose: a page edit is several calls that
# end in a publish, and each call would otherwise need its own approval.
HUBSPOT_CMS_WRITE = Tier("allow-hubspot-cms-write", "hubspot-cms-write", 600)
# HubSpot social posts (Gate 3b, 2026-11-08): a broadcast to an external network is ONE call and
# cannot be pulled back, so it gets its own short, single-use tier -- a CMS editing token must not
# carry it (adversarial review C8: one cms-write token authorized unlimited broadcasts).
HUBSPOT_SOCIAL_PUBLISH = Tier("allow-hubspot-social-publish", "hubspot-social-publish", 300,
                              single_use=True)

# Mutating shell ops; if one of these co-occurs with a site-path marker in a Bash
# command, treat it as a write into the oxfordra.net tree (Gate 2). Read-only verbs
# (cat/type/get-content/grep) without a redirect do not appear here -> they pass.
SITE_WRITE_INDICATORS = (
    ">", "cp ", "copy ", "mv ", "move ", "rm ", "del ", "remove-item",
    "set-content", "add-content", "out-file", "tee ", "new-item",
    # PowerShell / Windows copy-and-write idioms (REFUTE 2026-11-09): the PowerShell tool and
    # the terminal panel now reach check_bash, and these reached exit 0 into the site tree.
    "copy-item", "move-item", "rename-item", "[io.file]", "[system.io.file]",
    "robocopy", "xcopy", "expand-archive", "writealltext", "writeallbytes", "writealllines",
)
# Interpreters that edit files in place, which the shared battery does not name (it has `sed -i`).
# `sed` options may be bundled or come later: `sed -E -i`, `sed -ni`, `sed --in-place`.
_INPLACE_EDIT_RE = re.compile(
    r"\b(?:sed|gsed|perl|ruby|awk|gawk)(?:\.exe)?\s(?:[^|;&\n]{0,400}?\s)?"
    r"(?:-[a-z0-9]*i(?:[.~'\"\s=]|$)|-[a-z]*i\.|--in-place)", re.IGNORECASE)
# Writers no shared indicator names. Formatters write only with --write / --fix. Deliberately
# absent: `npm install` (node_modules only) and `mklink` / plain `ln -s` (the site is the source).
_EXTRA_WRITER_RE = re.compile(
    r"(?:^|[;&|\n(`]|\b(?:sudo|then|do|else|xargs|time)\s)[ \t]*"
    r"(?:truncate|patch|unzip|sponge|unlink|shred|rmdir)(?:\.exe)?\s|"
    r"(?<![\w-])(?:ln\s+-[a-z]*f|(?:prettier|eslint)\b[^|;&\n]{0,400}?\s--(?:write|fix)\b)", re.IGNORECASE)
# git subcommands that rewrite working files. Every other one (commit, push, diff, log, fetch,
# merge, pull, switch, rebase ...) authors nothing in the site tree, whatever its arguments say.
_FILE_GIT = frozenset(("checkout", "restore", "reset", "stash", "clean", "apply", "am", "revert",
                       "cherry-pick", "rm", "mv", "checkout-index", "read-tree"))
_GIT_VALUE_FLAGS = frozenset(("-c", "-C", "--git-dir", "--work-tree", "--namespace"))
_SITE_GENERATED = "netlify/edge-functions/knowledge-base.json"   # the LoopNet task restores it
# A dot counts as part of a branch name only before a digit (fix/v1.2, not index.html); a trailing
# slash is a folder and a wildcard is a path.
_PATH_LIKE_RE = re.compile(r"\.(?!\d)|/$|[*?\[]")
_ABSOLUTE_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|/|~|\$)")
# Keyword arguments of open() that say nothing about its mode.
_OPEN_KWARG_RE = re.compile(r",\s*(?:encoding|errors|newline)\s*=\s*(?:\"[^\"\n]*\"|'[^'\n]*'|none)")

# Builds a path and writes nothing; its brackets hide the mode of the open() around it.
_PATH_CALL_RE = re.compile(r"\bos\.path\.\w+\([^()]*\)")


def _mask_quotes(text):
    """(text with each quoted argument replaced by \\x02<n>\\x03 and comments removed, the arguments)."""
    quoted = []

    def mask(m):
        token = m.group(0)
        if token[0] == "#":
            return " "
        if token[0] == "\\":
            return token
        quoted.append(token)
        return "\x02%d\x03" % (len(quoted) - 1)

    return _QUOTED_RE.sub(mask, re.sub(r"[\x01-\x03]", " ", text)), quoted


def _unmask(part, quoted):
    return re.sub(r"\x02(\d+)\x03", lambda m: quoted[int(m.group(1))], part)


def _git_rewrites_files(words):
    """`words`: the arguments after `git`, unquoted."""
    i = 0
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in _GIT_VALUE_FLAGS else 1
    verb, rest = (words[i].lower() if i < len(words) else ""), words[i + 1:]
    if verb not in _FILE_GIT:
        return False
    names = [w for w in rest if not w.startswith("-")]
    if verb == "restore":
        return "--staged" not in rest or "--worktree" in rest or "-w" in rest or "-W" in rest
    if verb == "reset":
        return bool({"--hard", "--merge", "--keep"} & set(rest))
    if verb == "stash":
        return names[:1] not in (["list"], ["show"])
    if verb == "checkout":
        if "--" in rest:
            return rest[rest.index("--") + 1:] != [_SITE_GENERATED]
        if {"-b", "-B", "--detach", "--orphan"} & set(rest):
            return False
        if {"-f", "--force", "-p", "--patch", "--ours", "--theirs"} & set(rest):
            return True
        return len(names) > 1 or any(_PATH_LIKE_RE.search(n) or "$" in n for n in names)
    return True


def _without_harmless_git(text):
    """(text without the git and gh commands that rewrite no files, whether one that does is there).
    Their messages, branch names and search terms are not verbs; a "$(...)" in them still runs."""
    masked, quoted = _mask_quotes(text)
    out, rewrites = [], False
    for part in _PART_RE.findall(masked):
        words = part.split()
        at = next((i for i, w in enumerate(words) if _command_word(w) in ("git", "gh")), None)
        if at is None:
            out.append(_unmask(part, quoted))
            continue
        args = [_unmask(w, quoted).strip("\"'") for w in words[at + 1:]]
        rewrites = rewrites or (_command_word(words[at]) == "git" and _git_rewrites_files(args))
        out.append(" %s " % _unmask(" ".join(words[:at]), quoted))
        for n in re.findall(r"\x02(\d+)\x03", " ".join(words[at + 1:])):
            if quoted[int(n)][0] == '"':
                out.extend("\n%s\n" % s for s in _substitutions(quoted[int(n)][1:-1]))
    return "".join(out), rewrites


def _site_write_verbs(text):
    """Write-shaped things in `text` (lowercased, harmless redirects removed) beyond
    SITE_WRITE_INDICATORS; [] when none."""
    # The placeholder left for a body holds a `>` of its own.
    code = strip_data_heredoc_bodies(text)[0].replace("<heredoc-body>", " ")
    text, rewrites = _without_harmless_git(code)
    if rewrites:
        return ["file-rewriting git"]
    text = _OPEN_KWARG_RE.sub("", _PATH_CALL_RE.sub("path", text))
    if _INPLACE_EDIT_RE.search(text):
        return ["in-place edit"]
    m = _EXTRA_WRITER_RE.search(text)
    if m:
        return [m.group(0).strip(" ;&|(`\n").split()[0]]
    if shell_may_write(text):
        return ["write verb, script write or file-rewriting git"]
    return []


# ---- GATE 2d: a merge or push to ZeOoba/Website `main` IS a production deploy ----
# Netlify builds `main` on every update, so `gh pr merge` and `git push origin main` publish
# oxfordra.net with no netlify command in sight (audit 2026-12-21). Unlike Gate 2a nothing
# downstream checks these, so this layer consumes the single-use token.
SITE_REPO = "zeooba/website"
SITE_REPO_RE = re.compile(r"zeooba/website(?:\.git)?(?![\w.-])", re.IGNORECASE)
_API_MERGE_RE = re.compile(
    r"/pulls/[^/\s]{1,100}/merge\b|/merges\b|/git/refs/heads/main\b|/contents/|/merge-upstream\b",
    re.IGNORECASE)
_API_WRITE_RE = re.compile(
    r"(?:-X|--?method|--request)[\s=:]*(?:PUT|POST|PATCH|DELETE)\b|"
    r"\s(?:-f|-d|--field|--raw-field|--input|--json|--data(?:-[a-z]+)?)[\s=]|"
    r"\s-f[\w.\[\]-]+=|\s-d[@{\[]|\s-body\b", re.IGNORECASE)
_GQL_MERGE_RE = re.compile(
    r"mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch|"
    r"createCommitOnBranch|updateRef", re.IGNORECASE)
_API_REPO_RE = re.compile(r"\brepos/([\w.-]{1,100}/[\w.-]{1,100})", re.IGNORECASE)
_REPO_URL_RE = re.compile(
    r"^(?:https?://|git@|ssh://git@)(?:[^@/\s]+@)?github\.com[:/]([\w.-]+/[\w.-]+)", re.IGNORECASE)
_GH_REPO_VAR_RE = re.compile(r"\bGH_REPO[\"']?\s*=\s*(\S+)", re.IGNORECASE)
_QUOTED_RE = re.compile(r"\\.|\"(?:\\.|[^\"\\])*\"|'[^']*'|(?<!\S)#[^\n]*", re.DOTALL)
_SUBSTITUTION_RE = re.compile(r"(?<!\\)(?:\$\(|`)")
_SUBSTITUTION_TOKEN_RE = re.compile(r"\\.|\"(?:\\.|[^\"\\])*\"|'[^']*'|[()`]", re.DOTALL)
_TO_SHELL_RE = re.compile(
    r"\|\s*(?:\S{0,200}/)?(?:xargs\s[^|;&\n]{0,200}?)?(?:(?:ba|z|da)?sh|iex|invoke-expression)\b",
    re.IGNORECASE)
# Braces separate commands (`try { gh ... }`), except in a word such as ${VAR}, {owner} or {}.
_PART_RE = re.compile(r"[;&|\n()`{}]|(?:\{[^\s{};&|()`]*\}|[^;&|\n()`{}])+")
# Words after which a text command (`echo`, `grep`) is still the command that runs. Any OTHER
# unknown word is assumed to run the `gh`/`git` that follows it: `retry 3 git push`, `$r = gh ...`.
_KEYWORDS = frozenset(("then", "do", "else", "elif", "if", "while", "until", "!", "call"))
_WRAPPERS = frozenset(("env", "sudo", "exec", "command", "time", "nohup", "nice", "timeout",
                       "stdbuf", "winpty", "xargs", "wsl", "cmd", "powershell", "pwsh", "start",
                       "start-process"))
# Commands that run a quoted argument as a script. For any other (`log.py --note '...'`) the
# argument is probably prose, so only a `gh`/`git` that starts a command in it counts.
_SCRIPT_RUNNER_RE = re.compile(
    r"^(?:(?:ba|z|da|k|fi)?sh|pwsh|powershell|cmd|eval|iex|invoke-expression|xargs|ssh|wsl)$")
_INLINE_SCRIPT_RE = re.compile(r"^(?:-[a-z]*[ce]|--eval)$")          # python -c, node -e
_CD_WORDS = frozenset(("cd", "pushd", "chdir", "set-location", "sl", "push-location"))
_HTTP_WORDS = frozenset(("curl", "wget", "invoke-restmethod", "irm", "invoke-webrequest", "iwr"))
_RUNS = _HTTP_WORDS | {"gh", "git"}
_TARGETS = _RUNS | _CD_WORDS | {"popd", "pop-location"}
_EDITORS = frozenset(("sed", "gsed", "perl", "ruby", "awk", "gawk"))
# `subprocess.run(['git', 'push'])`, `execFileSync('git', ['push'])`: a command given as a list.
_LIST_CALL_RE = re.compile(
    r"\b(?:run|call|check_call|check_output|popen|spawn\w{0,20}|exec\w{0,20})\s{0,20}\(\s{0,99}"
    r"(?:\[(?P<list>[^\]]{0,600})|"
    r"\\?['\"](?P<word>git|gh)(?:\.exe)?\\?['\"]\s{0,20},\s{0,99}\[?(?P<rest>[^\])]{0,600}))"
    r"(?P<tail>[^\n;]{0,300})", re.IGNORECASE)
_LIST_ITEM_RE = re.compile(r"^[rbuf]{0,2}\\?(['\"])(.*?)\\?\1$", re.IGNORECASE | re.DOTALL)
_LIST_CWD_RE = re.compile(r"\bcwd\s*[=:]\s*r?\\?['\"]([^'\"\\\n]+)", re.IGNORECASE)
# Commands whose quoted arguments are text, not a script to run.
_TEXT_WORDS = _HTTP_WORDS | {
    "git", "gh", "echo", "printf", "grep", "egrep", "fgrep", "rg", "findstr", "cat", "sed", "awk",
    "select-string", "write-host", "write-output", "jq", "test", "[", "set-content",
    "add-content", "out-file", "export", "set-clipboard", "clip"}
_MAX_GIT_READS = 40


def _command_word(token):
    return re.sub(r"\.(?:exe|cmd)$", "", token.replace("\\", "/").rsplit("/", 1)[-1].lower())


def _substitutions(body):
    """The commands a double-quoted string runs: the text inside each `$(...)` or backtick pair."""
    out, start = [], _SUBSTITUTION_RE.search(body)
    while start:
        depth, end = 1, len(body)
        for m in _SUBSTITUTION_TOKEN_RE.finditer(body, start.end()):
            token = m.group(0)
            if start.group(0) == "`":
                depth -= token == "`"
            elif token in ("(", ")"):
                depth += 1 if token == "(" else -1
            if not depth:
                end = m.start()
                break
        out.append(body[start.end():end])
        start = _SUBSTITUTION_RE.search(body, end + 1)
    return out


def _git_out(directory, *args):
    try:
        proc = subprocess.run(["git", "-C", directory] + list(args), capture_output=True,
                              text=True, timeout=5)
        return proc.stdout.strip() if proc.returncode == 0 else ""
    except Exception:
        return ""


def _list_calls(text):
    """The command lines that argument-list calls in `text` would run; a variable becomes `$x`."""
    out = []
    for m in _LIST_CALL_RE.finditer(text):
        items = [m.group("word")] if m.group("word") else []
        for raw in (m.group("list") or m.group("rest") or "").split(","):
            raw = raw.strip()
            literal = _LIST_ITEM_RE.match(raw)
            if raw:
                items.append(literal.group(2) if literal else "$x")
        if any(re.search(r"\b(?:git|gh)\b", i, re.IGNORECASE) for i in items):
            line = " ".join(i if re.match(r"^[\w@%+=:,./$-]+$", i)
                            else '"%s"' % i.replace('"', " ") for i in items)
            folder = _LIST_CWD_RE.search(m.group("tail"))
            out.append('(cd "%s"; %s)' % (folder.group(1), line) if folder else "(%s)" % line)
    return out


def _here_strings(text):
    """PowerShell here-strings (`@'` ... `'@`) as one quoted argument: an apostrophe inside is text."""
    for quote in ("'", '"'):
        out, copied = [], 0
        opener = re.compile("@%s[ \t]*\r?\n" % quote)
        m = opener.search(text)
        while m:
            end = text.find("\n%s@" % quote, m.end() - 1)
            if end == -1:
                break
            out.append(text[copied:m.start()] + quote + text[m.end():end].replace(quote, " ") + quote)
            copied = end + 3
            m = opener.search(text, copied)
        text = "".join(out) + text[copied:]
    return text


class _PublishScan(object):
    """Walks a command left to right, keeping the folder, branch and GH_REPO each step would see.
    Linear in the text; git is asked each question about a folder once, _MAX_GIT_READS at most."""

    def __init__(self, text, cwd):
        slashed = text.replace("\\", "/").lower()
        self.mentions = bool(SITE_REPO_RE.search(text)) or any(
            m in slashed for m in SITE_PATH_MARKERS)
        self.graphql = bool(_GQL_MERGE_RE.search(text))
        self.to_shell = bool(_TO_SHELL_RE.search(text))
        self.dirs = [cwd] if isinstance(cwd, str) and cwd else []
        self.seen = list(self.dirs)
        self.unknown = not self.dirs       # a folder was named that cannot be resolved here
        self.kind = None                   # the first publish found
        self.restores = False              # rewrites site files from git
        self.edits = False                 # edits a site file in place, by a relative path
        self.previous = None               # where `cd -` returns to
        self.pushed = []                   # where each `popd` returns to
        self.made = {}                     # folder an earlier `git worktree add` creates -> its repo
        self.branch = {}                   # work tree -> branch an earlier step checked out
        self.remotes = {}                  # (work tree, name) -> URL an earlier step gave it
        self.gh_repo = None
        self.cache = {}

    def git(self, directory, *args):
        key = (directory,) + args
        if key not in self.cache:
            self.cache[key] = (_git_out(directory, *args)
                               if len(self.cache) < _MAX_GIT_READS else "")
        return self.cache[key]

    def resolve(self, raw):
        raw = os.path.expandvars(os.path.expanduser(raw.strip().rstrip("\\") or raw))
        drive = re.match(r"^/([A-Za-z])(/.*|)$", raw)          # Git Bash /c/Users/...
        if drive:
            raw = "%s:%s" % (drive.group(1), drive.group(2) or "/")
        # Git Bash mounts /tmp on %TEMP%; to PowerShell it is a folder on the current drive.
        names = [raw]
        if os.name == "nt" and re.match(r"^/tmp(?:/|$)", raw):
            names.insert(0, tempfile.gettempdir() + raw[4:])
        try:
            found = [os.path.normpath(os.path.join(d, n)) for n in names for d in (self.dirs or [""])]
            found = list(dict.fromkeys(found))
            return [d for d in found if d in self.made or os.path.isdir(d)][:4]
        except ValueError:
            return []

    def is_site(self, directory):
        """By its git remotes, whatever the folder is called; by name only when git cannot say."""
        directory = self.made.get(directory, directory)
        remotes = self.git(directory, "remote", "-v")
        if remotes:
            return bool(SITE_REPO_RE.search(remotes))
        lowered = directory.replace("\\", "/").lower()
        return any(marker in lowered for marker in SITE_PATH_MARKERS)

    def targets_site(self, repo, dirs, unknown):
        """`repo` is what the command names, if anything; otherwise its folder decides."""
        if repo and "$" in repo:           # unreadable: the website if anything here points at it
            return self.mentions or any(self.is_site(d) for d in dirs)
        if repo and "{" not in repo:
            return bool(re.search(r"(?:^|/)%s$" % SITE_REPO, re.sub(r"\.git$", "", repo.lower())))
        if any(self.is_site(d) for d in dirs):
            return True
        return self.mentions and (unknown or not any(self.git(d, "remote") for d in dirs))

    def scan(self, text, depth=0, loose=True):
        quoted = []

        def mask(m):                       # a quoted argument is one word, whatever is in it
            token = m.group(0)
            if token[0] == "#":
                return " "
            if token[0] == "\\":
                return "\\\x01" if token[1:] == " " else token
            quoted.append(token)
            return "\x02%d\x03" % (len(quoted) - 1)

        stack = []
        for part in _PART_RE.findall(_QUOTED_RE.sub(mask, FD_DUP_RE.sub(" ", text))):
            if part == "(":
                stack.append((self.dirs, self.unknown))
            elif part == ")":
                if stack:                  # a subshell's `cd` ends with it
                    self.dirs, self.unknown = stack.pop()
            elif part not in ";&|\n`{}":
                self.simple(part, quoted, depth, loose)

    def simple(self, part, quoted, depth, loose):
        """One simple command. `loose`: an unknown word may run the `gh`/`git` that follows it."""
        inner = [quoted[int(i)] for i in re.findall(r"\x02(\d+)\x03", part)]
        plain = re.sub(r"\x02(\d+)\x03",
                       lambda m: re.sub(r"\s", "\x01", quoted[int(m.group(1))][1:-1]), part)
        words, skip = [], False
        for w in plain.split():            # redirects are not arguments
            if skip:
                skip = False
            elif re.match(r"^\d*(?:<<-?|<|>{1,2})$", w):
                skip = True
            elif not re.match(r"^\d*[<>]", w):
                words.append(w.replace("\\\x01", " ").replace("\x01", " "))
        at, wrapped, other = None, False, False
        for i, word in enumerate(words):
            name = _command_word(word)
            if other and not loose:
                break
            if name in (_RUNS if other else _TARGETS | _TEXT_WORDS):
                at = i
                break
            if name in _WRAPPERS:
                wrapped = True
            elif not (wrapped or name in _KEYWORDS or re.match(r"^[\w$:]+=", word)):
                other = True
        name = _command_word(words[at]) if at is not None else ""
        outer_repo = self.gh_repo
        assigned = _GH_REPO_VAR_RE.search(" ".join(words if name in ("", "export") else words[:at]))
        if assigned:
            self.gh_repo = assigned.group(1).strip("\"'")
        args = words[at + 1:] if at is not None else []
        kind = None
        if at is not None and any(_command_word(w) in ("start-process", "saps") for w in words[:at]):
            args, folder = self.start_process(words[at + 1:])
            if folder:
                name, args = ("git", ["-C", folder] + args) if name == "git" else (name, args)
        if loose:
            self.in_place(words, at)
        if name in _CD_WORDS or name in ("popd", "pop-location"):
            self.change_dir(name, args)
        elif name == "gh":
            kind = self.gh(args)
        elif name == "git":
            kind = self.run_git(args)
        elif name in _HTTP_WORDS and "api.github.com" in plain.lower():
            kind = self.api(" " + " ".join(args))
        self.kind = self.kind or kind
        if name not in ("", "export"):     # `GH_REPO=x gh ...` sets it for that command only
            self.gh_repo = outer_repo
        if depth >= 4:
            return
        is_text = (name in _TEXT_WORDS or (at is None and not (wrapped or other))) \
            and not self.to_shell
        script = self.to_shell or any(
            _SCRIPT_RUNNER_RE.match(_command_word(w)) or _INLINE_SCRIPT_RE.match(w) for w in words)
        if not self.to_shell and any(w.lower() == "-file" for w in words):
            script = False                 # `powershell -File send.ps1 -Body '...'`
        for token in inner:
            # A "$(...)" inside it always runs.
            runs = [(t, True) for t in _substitutions(token[1:-1])] if token[0] == '"' else []
            if script and not is_text:
                runs = [(token[1:-1], True)]
            elif not is_text:              # prose: `gh pr merge 12` or (gh pr merge 12) inside it is text
                runs.append((re.sub(r"(?<=\S)([ \t]*)[`(]", r"\1x ", token[1:-1]), False))
            for body, body_loose in runs:
                if "gh" in body.lower() or "git" in body.lower():
                    self.scan(body.replace('\\"', '"'), depth + 1, body_loose)

    @staticmethod
    def start_process(rest):
        """(arguments, working folder) of `Start-Process git -ArgumentList 'push origin main'`."""
        args, folder, i = [], None, 0
        while i < len(rest):
            flag = rest[i].lower()
            if flag == "-workingdirectory":
                folder, i = (rest[i + 1] if i + 1 < len(rest) else None), i + 1
            elif flag not in ("-argumentlist", "-args", "-wait", "-nonewwindow", "-passthru"):
                args.extend(a for a in re.split(r"[\s,]+", rest[i]) if a)
            i += 1
        return args, folder

    def in_place(self, words, at):
        """Notes `sed -i ... index.html` run from a site folder. A full path is judged by its name."""
        start = next((i for i, w in enumerate(words) if _command_word(w) in _EDITORS), None)
        if start is None or not (at is None or at == start):
            return
        editor, rest = _command_word(words[start]), words[start + 1:]
        if not _INPLACE_EDIT_RE.search(" ".join(words[start:])):
            return
        operands, has_script, i = [], False, 0
        while i < len(rest):
            w = rest[i]
            if w.startswith("-"):
                if re.match(r"^-[a-z0-9]*[ef]$", w, 0 if "sed" in editor else re.IGNORECASE):
                    has_script, i = True, i + 1
                elif "awk" in editor and w == "-i":
                    i += 1
                elif w.startswith(("--expression", "--file")):
                    has_script, i = True, i + (0 if "=" in w else 1)
            else:
                operands.append(w)
            i += 1
        files = operands if has_script else operands[1:]
        if (not files or any(not _ABSOLUTE_RE.match(f) for f in files)) and any(
                self.is_site(d) for d in self.dirs):
            self.edits = True

    def change_dir(self, name, args):
        flags = ("/d", "--", "-p", "-l", "-path", "-literalpath")
        target = [a for a in args if a.lower() not in flags]
        here = (self.dirs, self.unknown)
        back = None
        if name in ("popd", "pop-location"):
            back = self.pushed.pop() if self.pushed else (list(self.seen), self.unknown)
        elif not target or target[0] == "-":
            back = (target and self.previous) or (list(self.seen), self.unknown)
        if back:
            (self.dirs, self.unknown), self.previous = back, here
            return
        self.previous = here
        if name in ("pushd", "push-location"):
            self.pushed.append(here)
        found = self.resolve(target[0])
        if found:
            self.dirs, self.unknown = found, False
            self.seen = (self.seen + [d for d in found if d not in self.seen])[:12]
        else:
            self.unknown = True

    def gh(self, args):
        repo, words, i = None, [], 0
        while i < len(args):
            a = args[i]
            if a in ("-R", "--repo", "--hostname"):
                if a != "--hostname" and i + 1 < len(args):
                    repo = args[i + 1]
                i += 1
            elif a.startswith("--repo="):
                repo = a[7:]
            elif re.match(r"^-R.", a):
                repo = a[2:].lstrip("=")
            elif not a.startswith("-"):
                words.append(a)
            i += 1
        head = [w.lower() for w in words[:2]]
        if head[:1] == ["api"]:
            named = [a[7:].lower() for i, a in enumerate(args) if i and a.startswith("branch=")
                     and args[i - 1] in ("-f", "-F", "--field", "--raw-field")]
            return self.api(" " + " ".join(args), named)
        if head == ["repo", "sync"]:
            kind, repo = "gh repo sync", (words[2] if len(words) > 2 else None)
        elif head == ["pr", "checkout"]:
            for d in self.dirs:
                self.branch[self.tree(d)] = "main" if "main" in words[2:] else "new"
            return None
        elif head == ["pr", "merge"]:
            if len(words) == 2 and args[-1] == "--help":
                return None
            kind = "gh pr merge"
            urls = [m.group(1) for m in (_REPO_URL_RE.match(w) for w in words[2:]) if m]
            repo = repo or (urls[0] if urls else None)
        else:
            return None
        return kind if self.targets_site(repo or self.gh_repo, self.dirs, self.unknown) else None

    def api(self, args, branches=()):
        if "graphql" in args.lower():
            return ("GitHub GraphQL merge; it names no repository, so it could be the website"
                    if self.graphql else None)
        if not (_API_MERGE_RE.search(args) and _API_WRITE_RE.search(args)):
            return None
        if "/contents/" in args and branches and not any(
                b in ("", "main", "refs/heads/main") or "$" in b for b in branches):
            return None                    # a file committed to a named feature branch
        repo = _API_REPO_RE.search(args)
        hit = self.targets_site(repo.group(1) if repo else None, self.dirs, self.unknown)
        return "GitHub API merge or branch write" if hit else None

    def run_git(self, args):
        dirs, unknown, i = self.dirs, self.unknown, 0
        while i < len(args) and args[i].startswith("-"):
            flag, _, value = args[i].partition("=")
            if flag in ("-C", "--git-dir", "--work-tree", "-c", "--namespace"):
                if not value:
                    i += 1
                    value = args[i] if i < len(args) else ""
                if flag not in ("-c", "--namespace"):
                    found = self.resolve(value)
                    dirs, unknown = (found, False) if found else (dirs, True)
            i += 1
        verb, rest = (args[i].lower() if i < len(args) else ""), args[i + 1:]
        words = []
        for n, w in enumerate(rest):
            if (w == "-" or not w.startswith("-")) and (n == 0 or rest[n - 1] not in (
                    "-o", "--push-option", "--receive-pack", "--exec")):
                words.append(w)
        if verb in ("checkout", "switch", "restore"):
            for d in dirs:
                self.check_out(verb, rest, words, d)
        elif verb == "remote" and words[:1] in (["add"], ["set-url"]) and len(words) > 2:
            for d in dirs:
                self.remotes[(self.tree(d), words[1])] = words[2]
        elif verb == "worktree" and words[:1] == ["add"]:
            self.add_worktree(rest, dirs)
        if verb != "push":
            return None
        target = words[0] if words else "origin"
        target = next((self.remotes[k] for k in ((self.tree(d), target) for d in dirs)
                       if k in self.remotes), target)
        url = _REPO_URL_RE.match(target)
        unread = "$" in target and self.mentions                        # git push $URL main
        if not (unread or self.targets_site(url.group(1) if url else None, dirs, unknown)):
            return None
        return "git push" if self.pushes_main(rest, words, dirs) else None

    def check_out(self, verb, rest, words, directory):
        """Which branch is checked out afterwards, and whether site files are rewritten."""
        if any(re.match(r"^-[bBcC]$|^--(?:create|orphan)$", a) for a in rest) and words:
            self.branch[self.tree(directory)] = "main" if words[0].lower() == "main" else "new"
            return
        if verb != "restore" and "--" not in rest and len(words) == 1:
            name = words[0]
            if set(rest) & {"-t", "--track"}:
                name = name.partition("/")[2] or name
            if name.lower() == "main" or "$" in name or name == "-" or any(
                    self.git(directory, "rev-parse", "--verify", "-q", ref + name)
                    for ref in ("refs/heads/", "refs/remotes/origin/")):
                self.branch[self.tree(directory)] = "$" if name == "-" else name.lower()
                return
        if verb == "restore":
            touched = "--staged" not in rest or "--worktree" in rest or "-W" in rest
        elif "--" in rest:
            touched = [w.replace("\\", "/") for w in rest[rest.index("--") + 1:]] != [_SITE_GENERATED]
        else:                              # `git checkout index.html`, `git checkout HEAD~1 src`
            # A deleted file no longer exists, so a name that looks like a path counts too.
            touched = bool({"-f", "--force"} & set(rest)) or any(
                _PATH_LIKE_RE.search(w) or os.path.exists(os.path.join(directory, w)) for w in words)
        if touched and self.is_site(directory):
            self.restores = True

    def add_worktree(self, rest, dirs):
        branch, words, i = None, [], 1
        while i < len(rest):
            if rest[i] in ("-b", "-B", "--reason"):
                branch = rest[i + 1] if rest[i] != "--reason" and i + 1 < len(rest) else branch
                i += 1
            elif not rest[i].startswith("-"):
                words.append(rest[i])
            i += 1
        if not words:
            return
        name = (branch or (words[1:] or [os.path.basename(words[0])])[0]).lower()
        for d in dirs:
            path = os.path.normpath(os.path.join(d, words[0]))
            self.made[path] = self.made.get(d, d)
            self.branch[path] = name if name == "main" or "$" in name else "new"

    def tree(self, directory):
        if directory in self.made:
            return directory
        return self.git(directory, "rev-parse", "--show-toplevel") or directory

    def pushes_main(self, args, words, dirs):
        """True when these `git push` arguments update `main`, or when that cannot be ruled out."""
        if any(a in ("--all", "--mirror", "--branches") for a in args):
            return True
        if "--dry-run" in args or "-n" in args or ("--tags" in args and len(words) < 2):
            return False
        current = len(words) < 2                              # words[0] is the remote
        for ref in words[1:]:
            target = re.sub(r"^refs/heads/", "", ref.lstrip("+").rsplit(":", 1)[-1]).lower()
            if target == "main" or not target or re.search(r"[$*{]", target):
                return True
            current = current or target in ("head", "@")
        if not current:
            return False
        # The branch that is checked out by then; unreadable counts as main.
        branches = [self.branch.get(self.tree(d)) or self.git(d, "symbolic-ref", "--short", "HEAD")
                    for d in dirs if self.is_site(d)]
        return not branches or any(b in ("", "main") or "$" in b for b in branches)


def _site_publish(command, cwd):
    return _site_git(command, cwd)[0]


def _site_git(command, cwd):
    """(publish, restores, edits): how `command` would update the website repo's `main` ("gh pr
    merge", ...) or None, whether it rewrites site files from git, and whether it edits one in place.
    `command` is the normalized text. A heredoc body that is data is not searched for commands.
    An alias, a script file or a verb held in a variable is this module's documented ceiling."""
    # \x01-\x03 are the scanner's own placeholders.
    # Comments go first: a backslash at the end of one does not continue it.
    text = re.sub(r"<#[^#]*#>", " ", _here_strings(re.sub(r"[\x01-\x03]", " ", command)))
    # PowerShell: the backslash that ends "C:\\site\\" does not escape the quote.
    text = re.sub(r'(?<![\w"])"([A-Za-z]:\\[^"\n]{0,300})\\"(?=[\s;|&)]|$)', r'"\1"', text)
    text = _QUOTED_RE.sub(lambda m: " " if m.group(0)[0] == "#" else m.group(0), text)
    # A line ending in a backslash, or in PowerShell a space and a backtick, goes on below. After a
    # Windows path (`cd C:\site\`) the backslash is part of the path.
    text = re.sub(r"(?<!\S)(\S*)\\\r?\n",
                  lambda m: m.group(0) if "\\" in m.group(1) else m.group(1) + " ", text)
    text = re.sub(r"(?<=[ \t])`\r?\n", " ", text)
    try:
        scan = _PublishScan(text, cwd)
        code = strip_data_heredoc_bodies(text)[0]
        scan.scan("\n".join([code] + _list_calls(code)))
        return scan.kind, scan.restores, scan.edits
    except Exception as exc:               # a crash must not read as "nothing to gate"
        if re.search(r"\b(?:gh|git)\b", text, re.IGNORECASE):
            return "unreadable gh or git command (%s)" % type(exc).__name__, False, False
        return None, False, False


# Domain group is `*` (zero-or-more dot segments), not `+`: a `+` required at least one
# dot, so a dotless recipient like `attacker@evilhost` was INVISIBLE to this regex --
# findall() returned nothing, `external` was empty, and Gate 1 never fired at all: exit 0,
# zero override needed. Proven live 2026-07-17 (adversarial review): attacker@evilhost ->
# exit 0 unblocked; attacker@evilhost.com -> exit 2 blocked, as a control. `*` matches both.
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*", re.IGNORECASE)
# Matches fd-duplication redirects (2>&1, >&2, &>, &>>) so they don't get mistaken for a
# write redirect by the bare ">" in SITE_WRITE_INDICATORS (2026-07-09 — false-blocked a
# plain `ls ... 2>&1` read-only existence check).
FD_DUP_RE = re.compile(r"\d*>&\d*|&>{1,2}")
# Matches redirects to the null device (2>/dev/null, 2>nul, >/dev/null) — same rationale
# as FD_DUP_RE: discarding stderr/stdout into the void writes nothing, so it must not
# trip the bare ">" write indicator. Anchored immediately after ">" (only whitespace
# allowed between) so a real write whose PATH merely contains "/dev/null" as a substring
# (e.g. `> ".../dev/null.html"`) is not exempted (2026-07-10 — false-blocked a read-only
# grep with `2>/dev/null` against an oxford-site path).
NULL_REDIRECT_RE = re.compile(r"\d*>\s*(?:/dev/null|nul)\b", re.IGNORECASE)
# Matches "netlify" (or netlify-cli/.cmd/.exe) as a whole word ANYWHERE in the command --
# no command-boundary anchor. The prior version anchored to a leading-token position
# (start, after ;/&/|/$() ) specifically so quoting/echoing/logging the phrase wouldn't
# trip the gate -- but that same anchor let `cmd /c netlify deploy --prod` and
# `powershell -Command "netlify deploy --prod"` through completely unblocked (netlify is
# preceded by a space or a quote in both, never by the anchor set). Proven live
# 2026-07-17: both indirection forms reached exit 0 before this fix, against a plain
# `netlify deploy --prod` control at exit 2. De-anchoring closes both AND any future
# subshell/wrapper form (bash -c, sh -c, Invoke-Expression, a doskey macro, ...) without
# having to enumerate each one -- the same breadth-over-precision tradeoff Gate 2b's site
# marker already makes deliberately (see check_bash's own comment on that gate): a false
# positive (a commit message or echo that merely mentions the phrase) costs a retry; a
# false negative here publishes to the live site. Combined, as before, with `deploy` and
# `--prod` also required anywhere in the command.
NETLIFY_INVOKE_RE = re.compile(r"\b(?:netlify(?:-cli)?|ntl)(?:\.cmd|\.exe)?\b", re.IGNORECASE)
# `-p` is the CLI's documented short form of `--prod` (REFUTE 2026-11-09: `netlify deploy -p`
# reached exit 0). Also `--prod=...` / `--prod-if-unlocked` contain "--prod" already.
# The short flag is scoped to the deploy segment so `mkdir -p dist && netlify deploy` (a DRAFT
# deploy) is not mistaken for a prod one. LINEAR by construction (review 2026-11-09: a single
# regex over the whole command was quadratic on padded input, and a hook timeout does not block).
_SEGMENT_SPLIT_RE = re.compile(r"[;&|\n]")
_SHORT_PROD_RE = re.compile(r"\s-p(?:\s|$|=)")


def _has_prod_flag(lowered):
    if "--prod" in lowered:
        return True
    return any("deploy" in seg and _SHORT_PROD_RE.search(seg)
               for seg in _SEGMENT_SPLIT_RE.split(lowered))
# Windows auto-generates an 8.3 short name for every long filename on an 8.3-enabled NTFS
# volume (this one is) with ZERO setup -- confirmed live: send-via-outlook.ps1 -> SEND-V~1.PS1
# (`dir /x`). Referencing the script by that alias reached exit 0 (Round 2 adversarial review,
# 2026-07-17): the "send-via-outlook.ps1" substring check never saw it. Unlike a deliberately
# hardlinked alias (deferred -- see the docstring's "ALSO DEFERRED" section), this is a
# passive, standing alternate name for this ONE known, fixed script, worth naming directly.
# Matches the known short-name family (~1, ~2, ... if a future colliding file bumps the digit).
SEND_SHORTNAME_RE = re.compile(r"\bsend-v~\d\.ps1\b", re.IGNORECASE)
# The stripped-category set (Cf format characters, Mn combining marks) is SHARED with
# tool_call_paths.py via hooks/lib/text_normalization.py (2026-09-18) -- imported at the top
# of this file with a pinned fallback. It was an independent copy of the same tuple here
# until then, and nothing kept the two in sync; read that module for the Round 3 (2026-07-17)
# rationale, for why the two consumers share the CONSTANT but deliberately NOT the matcher,
# and for the path-ordering rule.


def _normalize_for_matching(text):
    """NFKC-fold compatibility Unicode forms, then strip invisible format/combining
    characters, so detection matches what a human reads rather than raw codepoints.

    str-ONLY, deliberately -- see text_normalization.py. main() has already rejected a
    non-str command/file_path with block_shape() (exit 2, fail CLOSED) before any caller
    reaches here, so a "return '' on non-str" guard would not add safety: it would replace
    that fail-closed refusal with an empty string that matches no marker."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in folded if unicodedata.category(ch) not in STRIP_CATEGORIES)


def override_active(session_id, tier, external=None, consume=True):
    """True iff a valid token authorizes `tier` for `session_id`. The generic contract
    (path, freshness, parse, scope, session, single-use consumption) is the shared module's;
    the recipient binding is this gate's and rides along as extra_check.

    consume=False for a PEEK (2026-08-24 dual-layer-consumption fix -- full rationale in
    override_tokens.token_grants' own docstring): pass it at any PreToolUse call site whose
    gated action has its OWN downstream internal check (send-via-outlook.ps1's
    check_external_send.py, netlify-guard.js's check_website_deploy.py) -- that internal
    check is the sole intended consumer for single-use tiers on those paths. A call site
    with no such downstream check (e.g. the Netlify MCP mutating-tool gate below, which has
    no wrapped-binary layer to defer to) must keep the default consume=True: it is the only
    enforcement point for that action, so it must be the one that spends the grant."""
    extra_check = None
    if tier.requires_extra_check:
        extra_check = lambda fields: _recipients_authorized(fields, external or [])  # noqa: E731
    return token_grants(session_id, tier, extra_check=extra_check, consume=consume) is not None


def block(reason, tier, session_id, extra=""):
    where = token_path(session_id, tier.name)
    if not TOKEN_CONTRACT_LOADED:
        # Say so explicitly: otherwise this looks like an ordinary block and someone burns
        # ten minutes writing a token that can never be honored.
        where = ("<hooks/lib/override_tokens.py could not be imported -- the token validator "
                 "is unavailable, so NO override can be honored. This gate is failing closed. "
                 "Fix the module; do not try to mint a token.>")
    elif where is None:
        where = ("<no valid session_id in this hook payload -- an override cannot be "
                 "created or honored here>")
    body = "  scope: %s\n  session: %s\n" % (tier.scope, session_id or "<none>")
    if tier.requires_extra_check:
        body += "  recipients: <every external recipient, comma-separated>\n"
    body += "  reason: <why Gabriel approved this>\n"
    sys.stderr.write(
        "BLOCKED by ORA autonomy gate: %s\n"
        "This action requires Gabriel's explicit in-turn confirmation (hard invariant 1/2).\n"
        "%s"
        "If he has just given it, write this override token and retry:\n"
        "  path: %s\n"
        "  valid: %d min%s\n"
        "  content:\n%s"
        "%s"
        % (reason, extra, where, tier.ttl // 60,
           ", SINGLE-USE (consumed by one gate-pass)" if tier.single_use else ", multi-use",
           body, stuck_claim_note(session_id, tier) if TOKEN_CONTRACT_LOADED else "")
    )
    sys.exit(2)


def block_shape(tool_name, session_id):
    """Fail-closed exit for a gated tool whose input shape we cannot inspect. This is
    NOT an override-gated block (no token could make a malformed payload safe) -- it is a
    refusal to let an un-evaluable gated action proceed."""
    sys.stderr.write(
        "BLOCKED by ORA autonomy gate: %s call with an uninspectable input shape "
        "(tool_input not a dict, or the gated field not a string).\n"
        "This is a gated tool (hard invariant 1/2); its input could not be evaluated, so it "
        "fails closed. Re-issue the call with a well-formed tool_input.\n" % tool_name
    )
    sys.exit(2)


def check_bash(command, session_id, cwd=None):
    # Normalize before any matching: a fullwidth Unicode "@" (U+FF20) is invisible to
    # EMAIL_RE's literal ASCII "@", so `attacker＠evilhost.com` reached exit 0 (Round 2
    # adversarial review, 2026-07-17); a zero-width space or RTL override inserted mid-word
    # (`net<ZWSP>lify`, or inside the Gate 1 trigger phrase itself) breaks a `\bword\b` match
    # invisibly and NFKC alone doesn't remove it (Round 3). _normalize_for_matching does
    # both: NFKC-fold, then strip Cf/Mn characters. `command` (original, un-normalized) is
    # kept for display in block messages; all matching uses `normalized`/`lowered` from here.
    normalized = _normalize_for_matching(command)
    lowered = normalized.lower()
    # GATE 1 — any send-via-outlook.ps1 invocation naming an external recipient anywhere
    # in the command. Previously gated on a RECIPIENT_FLAGS substring check (-to/-cc/-bcc)
    # as a precondition -- but PowerShell resolves an unambiguous parameter-name PREFIX
    # (send-via-outlook.ps1's param block has exactly one parameter starting with T: $To),
    # so `-T attacker@x.com` bound to -To while never containing the substring "-to".
    # Proven live 2026-07-17: reached exit 0 (unblocked) before this fix. Dropping the flag
    # precondition entirely closes this AND every other possible flag spelling/alias at
    # once: if send-via-outlook.ps1 appears in the command, just look for any external-
    # shaped recipient anywhere in it. A command with no recipient text at all still finds
    # nothing via EMAIL_RE and passes, same as before -- this is strictly no looser.
    # ALSO checks the script's standing 8.3 short-name alias (SEND-V~1.PS1) -- see
    # SEND_SHORTNAME_RE's own comment.
    if "send-via-outlook.ps1" in lowered or SEND_SHORTNAME_RE.search(lowered):
        recipients = EMAIL_RE.findall(normalized)
        external = sorted({r for r in recipients if is_external(r)})
        # consume=False (2026-08-24): this is the fast, indirection-blind pre-check (see the
        # module docstring's ALSO DEFERRED section); check_external_send.py inside
        # send-via-outlook.ps1 itself is the indirection-proof backstop and the documented
        # sole consumer of a single-use allow-external-send token. Consuming here as well
        # left that backstop denying an already-authorized send with no token left to find --
        # proven live on the WEBSITE_DEPLOY sibling of this exact pattern, same root cause.
        if external and not override_active(session_id, EXTERNAL_SEND, external, consume=False):
            block("external email recipient(s): %s" % ", ".join(external), EXTERNAL_SEND,
                  session_id,
                  extra="The token must NAME each external recipient: a token approving a\n"
                        "send to one counterparty does not authorize a send to another.\n")
    # GATE 2a — production deploy via the netlify CLI.
    # consume=False (2026-08-24): this text-scan is explicitly documented above as
    # structurally blind to value indirection -- netlify-guard.js's check_website_deploy.py
    # is the indirection-proof backstop and the documented sole consumer of a single-use
    # allow-website-deploy token here. Consuming at this layer too meant a single, correctly
    # authorized `netlify deploy --build --prod` could never pass both layers: this gate
    # burned the token to let the Bash command run, then netlify-guard.js's own check found
    # nothing left and denied it. Proven live 2026-08-24 (the incident that prompted this
    # fix). Gate 2c below (Netlify MCP mutating tools) has no such downstream layer to defer
    # to, so it deliberately keeps the default consume=True -- it is the only checker there.
    cli_deploy = bool(NETLIFY_INVOKE_RE.search(normalized) and "deploy" in lowered
                      and _has_prod_flag(lowered))
    if cli_deploy:
        if not override_active(session_id, WEBSITE_DEPLOY, consume=False):
            block("production deploy to oxfordra.net (netlify --prod)", WEBSITE_DEPLOY,
                  session_id)
    # GATE 2d — a merge or push that updates the website repo's main branch.
    publish, restores, edits = _site_git(normalized, cwd)
    if publish and cli_deploy:
        # Two publishes, and each spends an approval: one would let the first through and then
        # fail the second halfway.
        sys.stderr.write("BLOCKED by ORA autonomy gate: this publishes oxfordra.net twice (%s, then "
                         "netlify --prod).\nRun them as two commands; each needs its own approval "
                         "from Gabriel.\n" % publish)
        sys.exit(2)
    # A peek: the approval is spent below, once nothing else here can block this command. In the
    # Bash chain this gate runs after every other guard that can block. PowerShell and the terminal
    # tools run their guards side by side, so there a block elsewhere can still waste it.
    if publish and not override_active(session_id, WEBSITE_DEPLOY, consume=False):
        block("production deploy to oxfordra.net (%s updates ZeOoba/Website main, which "
              "Netlify publishes)" % publish, WEBSITE_DEPLOY, session_id,
              extra="  Pushing a feature branch, or merging in another repo, is not gated. If this\n"
                    "  command only mentions the website, reword it instead of writing a token.\n")
    # GATE 2b — writing into the site tree via a raw shell op (cp/mv/redirect/etc).
    # The Edit/Write tool path is covered by check_file_write; Bash bypassed it (2026-06-13).
    # Strip fd-duplication redirects (2>&1, &>) before checking the bare ">" write indicator,
    # so a routine read-only command like `ls ... 2>&1` doesn't false-block (2026-07-09).
    write_check_target = FD_DUP_RE.sub(" ", lowered)
    write_check_target = NULL_REDIRECT_RE.sub(" ", write_check_target)
    markers = [m for m in SITE_PATH_MARKERS if m in lowered]
    indicators = [w for w in SITE_WRITE_INDICATORS if w in write_check_target]
    if markers and not indicators:
        indicators = _site_write_verbs(write_check_target)
    # Relative targets: an edit run from inside the site tree names no marker. Only in-place edits
    # and git restores here: a redirect from there usually writes a log somewhere else.
    if (restores or edits) and not (markers and indicators):
        markers = ["the command's folder"]
        indicators = ["git file restore" if restores else "in-place edit"]
    if markers and indicators:
        if not override_active(session_id, WEBSITE_WRITE):
            # Say WHICH marker and WHICH indicator matched. This gate matches both
            # anywhere in the command, with no requirement that they be related -- so a
            # command that merely QUOTES a site path (writing site prose into a memory
            # file, committing a message that names the repo) trips it. That breadth is
            # deliberate and stays: the gate cannot parse shell semantics, so a
            # target-based rule would miss `cd website-canonical; echo x > f.html`, and a
            # false negative here publishes to the live site while a false positive only
            # costs a retry. What was missing was the diagnosis -- the operator had to
            # read this file to find out what matched (2026-07-14).
            block(
                "shell write into oxfordra.net site tree\n"
                "  matched site marker : %s\n"
                "  matched write verb  : %s\n"
                "  command             : %s"
                % (", ".join(markers), ", ".join(repr(i) for i in indicators), command.strip()),
                WEBSITE_WRITE, session_id,
                extra="  NOTE: both are matched ANYWHERE in the command, related or not. If this\n"
                      "  command does not actually write to the site tree (e.g. it only quotes a\n"
                      "  site path inside a string, heredoc, or commit message), do NOT create the\n"
                      "  override -- the override grants live write access to oxfordra.net and is\n"
                      "  strictly worse than the read you wanted.\n"
                      "  IF THIS WAS A READ (2026-08-05, 3 same-session false positives on grep/ls/\n"
                      "  heredocs over the same day): use the Read/Grep/Glob tools instead -- never\n"
                      "  gated by this check -- or drop the site marker text from the shell command\n"
                      "  (e.g. avoid naming 'website-canonical' or 'oxford-site' in the cwd/args).\n"
                      "  IF THIS WAS A GENUINE EDIT (Edit/Write/MultiEdit to a site file): use those\n"
                      "  tools directly rather than a shell redirect -- they carry their own gate.\n")
    if publish and not override_active(session_id, WEBSITE_DEPLOY):
        block("production deploy to oxfordra.net (%s): the approval is no longer valid" % publish,
              WEBSITE_DEPLOY, session_id)


def _exemption_anchor(path):
    """Resolve one Claude-managed root to a lowercased, slash-normalized prefix.

    Returns None -- meaning "no exemption is reachable through this root" -- if the root
    cannot be resolved, or if the root ITSELF sits inside the site tree. That second
    guard is what keeps the exemption from ever widening into a site-write hole: if this
    whole hook layer were somehow relocated under a site checkout (a `.claude/` inside
    the site repo, or `~/.claude` junctioned into one), the anchor is discarded and
    check_file_write falls back to its pre-2026-09-18 unconditional block.
    """
    try:
        resolved = os.path.realpath(path).replace("\\", "/").lower().rstrip("/")
    except (OSError, ValueError):
        return None
    if not resolved or any(marker in resolved for marker in SITE_PATH_MARKERS):
        return None
    return resolved + "/"


# Anchors are resolved ONCE at import: a per-call realpath() of a fixed root buys nothing
# and this hook runs on every file write.
#   - _CLAUDE_HOME is derived from THIS file's own location (hooks/ -> .claude/), never a
#     hardcoded user path, so the exemption follows the installation rather than assuming
#     one. Deliberately no test seam: the anchor must describe the real tree a write lands
#     in, and an env-overridable anchor would itself be the bypass.
#   - The temp roots are EVERY value of TEMP/TMP/TMPDIR (see _temp_dir_names), because the
#     harness and Python disagree about which one wins and a wrong pick fails silently. A
#     root that matches nothing simply never satisfies a prefix, so the write blocks --
#     fail-closed, not open.
# Each shape is matched against the remainder AFTER the anchor prefix, and each requires a
# non-empty final component so a bare directory path cannot satisfy it.
def _temp_dir_names():
    """EVERY plausible temp ROOT name, for prefix comparison only.

    Returns all of them rather than picking one by precedence, because the two ends
    disagree on precedence and a wrong pick fails silently (adversarial review,
    2026-09-18). Node's os.tmpdir() -- which is what the harness derives the scratchpad
    path from -- reads TEMP then TMP and IGNORES TMPDIR; Python's tempfile.gettempdir()
    reads TMPDIR first. So an environment setting TMPDIR to anything other than TEMP would
    make this hook anchor on a directory the scratchpad never lives in: fail-closed, but
    the friction this whole change exists to remove would quietly come back. Accepting
    every candidate costs one extra prefix comparison and removes the ordering question.
    Each candidate still has to clear _exemption_anchor and a full shape match, so a
    hostile TEMP buys nothing.

    Deliberately NOT a bare tempfile.gettempdir() call (adversarial review, 2026-09-18,
    two findings). First: gettempdir() raises FileNotFoundError when no candidate temp dir
    is writable, and at module scope that traceback exits the process 1 -- which this
    harness treats as NON-BLOCKING, so an environment with no writable temp would not just
    lose the exemption, it would silently disable Gates 1/2a/2b/2c entirely. Second:
    gettempdir() probes for writability by CREATING AND DELETING a file, and this hook is a
    fresh process on EVERY PreToolUse call, so that probe would run on every tool use. We
    only need the directory's NAME, never a writable handle, so read the environment
    variables directly and keep the probing call as a guarded last resort. The sequence
    below is a DEDUP order, not a precedence: every value is returned, so which variable
    comes first does not affect the outcome."""
    names = []
    for var in ("TEMP", "TMP", "TMPDIR"):
        value = os.environ.get(var)
        if value and value not in names:
            names.append(value)
    if not names:
        try:
            names.append(tempfile.gettempdir())
        except Exception:
            pass
    return names


try:
    _HOOK_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
except Exception:
    # abspath() can raise on a deleted/unreachable cwd. No anchor simply means no
    # exemption; it must never mean no gate.
    _HOOK_PARENT = None
_CLAUDE_HOME = _exemption_anchor(_HOOK_PARENT) if _HOOK_PARENT else None
_TEMP_ROOTS = tuple(_exemption_anchor(name) for name in _temp_dir_names())
# ~/.claude/projects/<project-slug>/memory/<file>
_PROJECT_MEMORY_SHAPE = re.compile(r"^projects/[^/]+/memory/[^/].*$")
# %TEMP%/claude/<project-slug>/<session-id>/scratchpad/<file>
_SCRATCHPAD_SHAPE = re.compile(r"^claude/[^/]+/[^/]+/scratchpad/[^/].*$")
_SLUG_DIR_EXEMPTIONS = tuple(
    [(_CLAUDE_HOME, _PROJECT_MEMORY_SHAPE)]
    + [(root, _SCRATCHPAD_SHAPE) for root in _TEMP_ROOTS]
)


def _is_multiply_linked(path):
    """True when the write target ALREADY EXISTS with more than one directory entry.

    A hardlink is a second name for the same inode, so a file created inside an exempt
    directory and hardlinked to a site file would be written through the exempt name --
    realpath() cannot see it, because a hardlink is not a reparse point and has no target
    to resolve. This does NOT close the hardlink class generally (that is documented as
    deferred above, and is reachable today through any marker-free path with no exemption
    involved); it only stops the exemption from becoming a second, more convenient spelling
    of it. Adversarial review, 2026-09-18.

    Fail-closed: the ordinary case is creating a NEW file, which does not exist and is not
    multiply linked; any OTHER stat failure counts as multiply linked and forfeits the
    exemption."""
    try:
        stat_result = os.stat(path)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        # ValueError, not just OSError: on Windows os.stat() raises ValueError("stat: path
        # too long for Windows") at >= 32768 characters, while os.path.realpath() at that
        # length does NOT raise -- so resolve_ok stays True, the four prior conditions pass,
        # and an uncaught throw here would escape check_file_write entirely. This hook
        # exiting 1 is NON-BLOCKING, so that would disable Gates 1/2a/2b/2c for the call --
        # the one outcome the doctrine above says must never happen. Same pair the realpath
        # guard already catches; missed here in the first draft (adversarial re-review,
        # 2026-09-18).
        return True
    return getattr(stat_result, "st_nlink", 1) > 1


def _is_claude_slug_dir(resolved):
    """True only for a RESOLVED real path inside a Claude-managed directory whose name
    embeds the project slug. Callers must pass the realpath(), never the literal path --
    see the 2026-09-18 note in the module docstring."""
    for root, shape in _SLUG_DIR_EXEMPTIONS:
        if root and resolved.startswith(root) and shape.match(resolved[len(root):]):
            return True
    return False


def check_file_write(file_path, session_id):
    # Check both the literal path text AND its OS-resolved real path. A directory
    # junction/symlink pointing INTO the site tree from an innocuous-looking name (whose
    # own path text names no site marker) previously evaded this entirely -- the check was
    # pure substring matching on file_path as given. realpath() follows junctions/symlinks
    # to their real target even when the final path component doesn't exist yet (the
    # ordinary case for Write creating a new file), so a junction is now caught via its
    # resolved destination. Proven live 2026-07-17 (adversarial review): a write through a
    # junction into a site-tree target reached exit 0 (unblocked) before this fix.
    # Residual, accepted gap: this cannot help if file_path itself is relative AND the
    # underlying tool's actual cwd differs from this hook process's cwd -- but Claude
    # Code's Write/Edit/NotebookEdit tools are documented to always supply an absolute
    # path, so that shape is a tool-contract violation, not a gap this gate can close.
    # Normalize before matching too, for consistency with check_bash (a fullwidth/
    # compatibility form or an invisible Cf/Mn character in a path component would otherwise
    # evade the plain marker substring check the same way it did for EMAIL_RE/NETLIFY_INVOKE_RE
    # -- not proven exploitable here, but cheap and closes the same class of gap defensively).
    normalized_path = _normalize_for_matching(file_path)
    normalized = normalized_path.replace("\\", "/").lower()
    # THE LITERAL PATH IS WHAT THE TOOL OPENS -- resolve THAT (2026-09-18 adversarial
    # review, CRITICAL). Resolving only normalized_path, as this did until that review,
    # asks the filesystem about a string the tool never passes to open(): any component
    # differing from a real directory only by a character normalization folds or deletes
    # is a DIFFERENT object to Windows and the SAME object to this hook. Proven live: a
    # junction named `scratchpad​` (zero-width space, category Cf) reached exit 0
    # while the bytes landed in a site checkout -- and the junction itself is created by
    # `mklink`, which is not a write indicator, so Gate 2b never saw it either. The
    # fullwidth (NFKC) and combining-mark (Mn) forms are the same bug. resolve the raw
    # path, THEN normalize the result for marker matching.
    resolve_ok = "\x00" not in file_path  # realpath() swallows an embedded NUL silently
    try:
        resolved = os.path.realpath(normalized_path).replace("\\", "/").lower()
        resolved_literal = _normalize_for_matching(
            os.path.realpath(file_path)).replace("\\", "/").lower()
    except (OSError, ValueError):
        # No real path means no trustworthy answer to "where do the bytes land", so the
        # slug-dir exemption below is unavailable and the marker match stands unmodified.
        resolved = normalized
        resolved_literal = normalized
        resolve_ok = False
    if any(marker in normalized for marker in SITE_PATH_MARKERS) or \
            any(marker in resolved for marker in SITE_PATH_MARKERS) or \
            any(marker in resolved_literal for marker in SITE_PATH_MARKERS):
        # The marker may be nothing but a Claude-derived project SLUG -- a memory or
        # scratchpad directory NAMED after this project, not a path into the site tree
        # (2026-09-18; see the module docstring).
        #
        # Three conditions, each load-bearing, all fail-closed:
        #   resolve_ok                      -- we got a real answer from the filesystem.
        #   normalized_path == file_path    -- normalization changed NOTHING, so the path
        #                                      this hook reasoned about and the path the
        #                                      tool opens are the same string. Any
        #                                      normalization-visible character anywhere in
        #                                      the path forfeits the exemption outright,
        #                                      which is the general form of the CRITICAL
        #                                      above rather than a patch of its three
        #                                      known spellings.
        #   both resolved forms exempt      -- redundant while the equality holds (they are
        #                                      then the same string), and deliberately kept
        #                                      so a future refactor that weakens the
        #                                      equality guard cannot silently re-open it.
        #   not multiply linked          -- an existing hardlink is a second name for a
        #                                   file that may live in the site tree, and
        #                                   realpath() cannot see it (see
        #                                   _is_multiply_linked).
        if (resolve_ok
                and normalized_path == file_path
                and _is_claude_slug_dir(resolved_literal)
                and _is_claude_slug_dir(resolved)
                and not _is_multiply_linked(file_path)):
            return
        if not override_active(session_id, WEBSITE_WRITE):
            block("write to oxfordra.net site tree: %s" % file_path, WEBSITE_WRITE, session_id)


def check_mcp(tool_name, session_id, tool_input=None):
    """GATE 2c — Netlify MCP mutating tools. The deploy/project/extension *-updater
    tools push to prod / change live project config + CSP/headers with no Bash and no
    prompt; under bypassPermissions nothing else stops them. This gate stands in for
    the permission prompt they would otherwise raise (2026-06-13). Reader tools pass.

    Deny-by-default, not allow-by-default: gate anything containing "netlify" that does
    NOT end in "-reader", rather than gating only tools that DO end in "-updater". The
    prior form was an allow-by-default deny-list of one exact suffix -- a mutating tool
    with any other name (a future connector, or a differently-spelled write tool) would
    have evaded it silently (Round 3 adversarial review, 2026-07-17). Every real reader
    tool in the current connector (deploy/extension/project/team/user-services-reader)
    still passes; every current AND any future mutating tool is now gated regardless of
    its exact suffix."""
    lowered = tool_name.lower()
    if "netlify" in lowered and not lowered.endswith("-reader"):
        if not override_active(session_id, WEBSITE_DEPLOY):
            block("Netlify MCP mutating call (%s)" % tool_name, WEBSITE_DEPLOY, session_id)
    # Gate 1h: generic remote executors. Name-only decision (the payload cannot prove a recipient
    # internal), so there is no shape to fail on; consume=True -- this is the sole enforcement point.
    executor = tool_name.rsplit("__", 1)[-1].upper()
    if _REMOTE_EXECUTOR.match(executor):
        external = ["executor:" + executor]
        if not override_active(session_id, EXTERNAL_SEND, external):
            block("remote tool executor / sandbox call (%s) -- can send or run code off-machine"
                  % executor, EXTERNAL_SEND, session_id,
                  extra="Name the executor in `recipients:` exactly: %s\n" % external[0])
    # Gates 1b/1c/3. Once a payload names one of these tools, ANY anomaly fails closed, same
    # as Bash/file tools: an exception here would exit 1, which PreToolUse treats as
    # non-blocking, i.e. the send or publish would proceed.
    short = lowered.rsplit("__", 1)[-1]
    if short in _MS365_EMAIL_SENDS or short in _MS365_TEAMS_SENDS or short in _HUBSPOT_CMS_READS:
        try:
            _check_send_and_cms(short, tool_name, tool_input, session_id)
        except SystemExit:
            raise
        except Exception:
            block_shape(tool_name, session_id)
    # Gate 3b: same fail-closed wrapper, its own try.
    if short == _HUBSPOT_SOCIAL:
        try:
            _check_social_post(tool_name, tool_input, session_id)
        except SystemExit:
            raise
        except Exception:
            block_shape(tool_name, session_id)
    # Gate 1d: same fail-closed wrapper, its own try so a bug in one check cannot mask the other.
    if short in _MS365_CALENDAR:
        try:
            _check_calendar(short, tool_name, tool_input, session_id)
        except SystemExit:
            raise
        except Exception:
            block_shape(tool_name, session_id)
    # Gate 1e: same fail-closed wrapper, its own try.
    if short == _MS365_DRAFT_UPDATE:
        try:
            _check_draft_update(tool_name, tool_input, session_id)
        except SystemExit:
            raise
        except Exception:
            block_shape(tool_name, session_id)
    # Gate 1g: same fail-closed wrapper, its own try.
    if short in _NOTION_CALENDAR:
        try:
            _check_notion_calendar(short, tool_name, tool_input, session_id)
        except SystemExit:
            raise
        except Exception:
            block_shape(tool_name, session_id)
    # Gate 1f: same fail-closed wrapper, its own try.
    if short == _MS365_TEAMS_CREATE:
        try:
            _check_teams_create_chat(tool_name, tool_input, session_id)
        except SystemExit:
            raise
        except Exception:
            block_shape(tool_name, session_id)


# Gate 1h (follow-up to #452). Matched against the UPPER-cased tool suffix. A family regex, not
# an exact set, so a future name variant the unanchored matcher routes here (..._V2) is gated
# too (REFUTE round 1, D7); RUBE_MANAGE_RECIPE_SCHEDULE runs a stored recipe off-machine (D4).
# Same shape as confidentiality-guard's executor row in RESIDUAL_SURFACES.
_REMOTE_EXECUTOR = re.compile(r"^(COMPOSIO|RUBE)_\w*(EXECUTE|REMOTE_BASH|REMOTE_WORKBENCH|"
                              r"SCHEDULE)[\w-]*$")
_MS365_EMAIL_SENDS = frozenset(("outlook_send_mail", "outlook_forward_mail", "outlook_send_draft"))
_MS365_TEAMS_SENDS = frozenset(("teams_send_chat_message", "teams_send_channel_message",
                                "teams_reply_channel_message"))
# Full-string match. Anything that is not exactly one plain address at the internal domain
# is external: "a@oxfordra.net.evil.com", "Name <x@evil.com>", "evil@x.com,ceo@oxfordra.net",
# a trailing space/newline/zero-width character, a non-ASCII homoglyph in the domain.
_INTERNAL_ADDRESS = re.compile(r"[A-Za-z0-9._+\-]+@oxfordra\.net", re.IGNORECASE | re.ASCII)
# The only parameters the ms365 send tools document. A recipient-bearing key this gate does not
# know about (replyTo, a differently-cased "To", a field added later) fails closed instead of
# being silently ignored.
_EMAIL_SEND_KEYS = frozenset(("to", "cc", "bcc", "subject", "body", "bodyType", "comment", "messageId"))
_DRAFT_SEND_KEYS = frozenset(("messageId",))
# Gate 1e. Schema verified 2026-10-01 against the live connector (additionalProperties false):
# messageId (required) plus to/cc/bcc as arrays of plain email strings, subject, body, bodyType.
# Any other key, or any other recipient shape, fails closed.
_MS365_DRAFT_UPDATE = "outlook_update_draft"
_DRAFT_UPDATE_KEYS = frozenset(("messageId", "to", "cc", "bcc", "subject", "body", "bodyType"))
# Gate 1f. Schema read 2026-10-01 from the live connector (additionalProperties:false): members
# (required array of AAD object ids or UPNs), chatType oneOnOne|group, topic (group only).
_MS365_TEAMS_CREATE = "teams_create_chat"
_TEAMS_CREATE_KEYS = frozenset(("members", "chatType", "topic"))

# Gate 1d. Key names verified 2026-10-01 against the live connector's input schemas. Safe direction
# regardless: a key outside the allowlist fails closed, so a wrong name over-blocks (the call needs
# a token), it never lets a call through. Allowlists are a superset of the live keys: Graph-style
# extras that the live connector rejects (additionalProperties:false) -- e.g. `enabled`, `isAllDay`,
# `recurrence` -- are harmless surplus, since the server refuses them.
_MS365_CALENDAR = frozenset(("outlook_create_event", "outlook_update_event", "outlook_delete_event",
                             "outlook_respond_to_event", "outlook_set_vacation",
                             "outlook_create_filter"))
_EVENT_ATTENDEE_KEYS = ("attendees", "requiredAttendees", "optionalAttendees")
_EVENT_BODY_KEYS = frozenset((
    "subject", "body", "bodyType", "start", "end", "timeZone", "location", "isAllDay",
    "isOnlineMeeting", "recurrence", "reminderMinutesBeforeStart", "showAs", "importance",
    "sensitivity", "categories", "calendarId", "allowNewTimeProposals", "responseRequested",
) + _EVENT_ATTENDEE_KEYS)
_EVENT_CREATE_KEYS = _EVENT_BODY_KEYS
_EVENT_UPDATE_KEYS = _EVENT_BODY_KEYS | {"eventId"}
_EVENT_DELETE_KEYS = frozenset(("eventId", "calendarId", "comment"))
_EVENT_RESPOND_KEYS = frozenset(("eventId", "calendarId", "response", "comment",
                                 "sendResponse", "proposedNewTime"))
_ATTENDEE_OBJECT_KEYS = frozenset(("email", "address", "emailAddress", "name", "type", "status"))
_ATTENDEE_ADDRESS_KEYS = frozenset(("address", "name"))
_VACATION_KEYS = frozenset((
    "enabled", "status", "externalAudience", "internalReplyMessage", "externalReplyMessage",
    "message", "startDateTime", "endDateTime", "scheduledStartDateTime", "scheduledEndDateTime",
    "timeZone"))

_HUBSPOT_PAGE_READS = frozenset(("MODULES", "MODULE_TYPES", "MODULE_DEF", "MODULE_STYLES",
                                 "MODULE_GUIDE", "REVISIONS", "TEMPLATES", "FORMS", "BRAND_KIT"))
# tool suffix -> (input field holding the action, exact-case set of READ actions). Allowlist
# by design: an action added to the connector later is a write until someone reads it.
_HUBSPOT_CMS_READS = {
    "manage_blog_post": ("action", frozenset(("GET_POST", "GET_AUTHOR", "LIST_BLOGS",
                                              "LIST_BLOG_POSTS", "LIST_TAGS", "GET_BRAND_KIT"))),
    "manage_landing_page": ("action", _HUBSPOT_PAGE_READS),
    "manage_website_page": ("operation", _HUBSPOT_PAGE_READS | frozenset(("NAV_GET_MENU",))),
}
# Operations that take mode="PREVIEW", which the connector documents as writing nothing.
_HUBSPOT_PREVIEWABLE = frozenset(("PUBLISH", "REMOVE", "REMOVE_SECTION", "RESTORE_REVISION",
                                  "NAV_SET_ITEM", "NAV_REPLACE_MENU", "NAV_REMOVE_ITEM"))


# Gate 3b (audit finding confidentiality-guard-misses-hubspot-social-posts, 2026-11-08).
# Schema read 2026-11-08 from the live connector (additionalProperties:false). The connector
# writes nothing unless confirmed=true; a confirmed CREATE in DRAFT mode (the default) and a
# CANCEL (scheduled -> draft) make nothing public. Everything else confirmed -- PUBLISH_NOW,
# SCHEDULE, a publishAt, ANY UPDATE (the target may already be scheduled, so an edit can go
# live), an unknown action -- needs the single-use hubspot-social-publish token (a broadcast
# cannot be recalled; a multi-use CMS editing token must not carry it).
_HUBSPOT_SOCIAL = "manage_social_posts"
_SOCIAL_KEYS = frozenset(("action", "broadcastGuid", "channelId", "confirmed", "content", "fileIds",
                          "mediaUrl", "mode", "publishAt", "title"))


def _check_social_post(tool_name, tool_input, session_id):
    if not isinstance(tool_input, dict) or set(tool_input) - _SOCIAL_KEYS:
        block_shape(tool_name, session_id)
    confirmed = tool_input.get("confirmed")
    if confirmed is not None and not isinstance(confirmed, bool):
        block_shape(tool_name, session_id)
    action, mode = tool_input.get("action"), tool_input.get("mode")
    if not isinstance(action, str) or (mode is not None and not isinstance(mode, str)):
        block_shape(tool_name, session_id)
    if confirmed is not True:
        return  # preview: the connector writes nothing
    # Only the MINIMAL inert shapes pass (review C3a): a CANCEL with nothing but its id, and a new
    # DRAFT that names no existing post and carries no schedule.
    if action == "CANCEL" and set(tool_input) <= {"action", "broadcastGuid", "confirmed"}:
        return
    # DRAFT only when `mode` is ABSENT (the connector's documented default) or exactly "DRAFT".
    # An explicit null is NOT the default (#427 review E4): its connector semantics are
    # unverified, so it is treated as a publish and needs the token like any other mode.
    if action == "CREATE" and ("mode" not in tool_input or mode == "DRAFT") \
            and "publishAt" not in tool_input and "broadcastGuid" not in tool_input:
        return
    if not override_active(session_id, HUBSPOT_SOCIAL_PUBLISH):
        block("HubSpot social post %s%s -- public social channel" % (action[:20],
              (" " + mode[:20]) if mode else ""), HUBSPOT_SOCIAL_PUBLISH, session_id)


def _nonblank(value):
    return isinstance(value, str) and value.strip() != ""


def _email_recipients(tool_input):
    """Every to/cc/bcc entry, UNSTRIPPED (a padded address is not provably internal). None
    when the shape is unusable or there is no recipient at all."""
    if not isinstance(tool_input, dict):
        return None
    found = []
    for key in ("to", "cc", "bcc"):
        value = tool_input.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            return None
        for address in value:
            if not isinstance(address, str):
                return None
            found.append(address)
    return found or None


def _check_draft_update(tool_name, tool_input, session_id):
    """GATE 1e -- outlook_update_draft. A send_draft token names the draft id, not its contents,
    so an ungated update could re-point an approved draft at a new recipient (adversarial review
    of #292). Same rule as Gate 1b: any to/cc/bcc entry that is not one plain @oxfordra.net
    address needs an external-send token naming it. An update that supplies no recipient (or only
    internal ones, or empty arrays that clear the list) passes; the draft's EXISTING recipients
    are not in the payload and stay governed by the send_draft token. create_draft is ungated."""
    if not isinstance(tool_input, dict) or set(tool_input) - _DRAFT_UPDATE_KEYS:
        block_shape(tool_name, session_id)
    if not _nonblank(tool_input.get("messageId")):
        block_shape(tool_name, session_id)
    external = []
    for key in ("to", "cc", "bcc"):
        if key not in tool_input:
            continue
        value = tool_input[key]
        if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
            block_shape(tool_name, session_id)
        external += [a for a in value if not _INTERNAL_ADDRESS.fullmatch(a)]
    if not external:
        return
    external = _dedupe(external)
    if not override_active(session_id, EXTERNAL_SEND, external):
        block("outlook_update_draft sets external recipient(s): %s" % ", ".join(external),
              EXTERNAL_SEND, session_id,
              extra="A draft-send token names the draft, not its recipients, so the update that "
                    "re-points a draft needs its own token naming each external recipient in "
                    "`recipients:`: %s\n" % ", ".join(external))


def _check_teams_create_chat(tool_name, tool_input, session_id):
    """GATE 1f -- teams_create_chat. Creating a chat sends no message, but a teams_send_* token
    names only `teams:<chatId>`, never who is IN the chat (the draft re-point hole again): a chat
    made with an outside member could later be approved for a send by id alone, and the topic and
    the chat itself appear to every member. So membership is gated at creation with the Gate 1b
    rule: every member must be one plain @oxfordra.net UPN. A member given as an AAD object id
    (GUID) cannot be proven internal, so it needs a token naming it, like any outsider; the token
    names each such member exactly as written in `recipients:`."""
    if not isinstance(tool_input, dict) or set(tool_input) - _TEAMS_CREATE_KEYS:
        block_shape(tool_name, session_id)
    members = tool_input.get("members")
    if not isinstance(members, list) or not members or not all(isinstance(m, str) for m in members):
        block_shape(tool_name, session_id)
    for key in ("chatType", "topic"):
        if key in tool_input and not isinstance(tool_input[key], str):
            block_shape(tool_name, session_id)
    external = _dedupe([m for m in members if not _INTERNAL_ADDRESS.fullmatch(m)])
    if not external:
        return
    if not override_active(session_id, EXTERNAL_SEND, external):
        block("teams_create_chat adds member(s) not provably @oxfordra.net: %s" % ", ".join(external),
              EXTERNAL_SEND, session_id,
              extra="A chat-send token names the chat, not its members, so the chat's membership "
                    "is gated when it is created. Name each such member in `recipients:` exactly "
                    "as written: %s\n" % ", ".join(external))


def _teams_destination(short, tool_input):
    if not isinstance(tool_input, dict):
        return None
    if short == "teams_send_chat_message":
        chat = tool_input.get("chatId")
        return "teams:" + chat.strip() if _nonblank(chat) else None
    team, channel = tool_input.get("teamId"), tool_input.get("channelId")
    if _nonblank(team) and _nonblank(channel):
        return "teams:%s/%s" % (team.strip(), channel.strip())
    return None


def _hubspot_cms_is_read(short, tool_input):
    if not isinstance(tool_input, dict):
        return False
    field, reads = _HUBSPOT_CMS_READS[short]
    value = tool_input.get(field)
    if field == "action":
        return isinstance(value, str) and value in reads
    if not isinstance(value, dict):
        return False
    kind = value.get("_type")
    if not isinstance(kind, str):
        return False
    if kind in reads:
        return True
    if kind in _HUBSPOT_PREVIEWABLE:
        # Explicit only: the connector's own default for NAV_* is PREVIEW, but an omitted or
        # odd mode is not something this gate should bet a live site menu on.
        return value.get("mode") == "PREVIEW" and not value.get("confirmNavChange")
    return False


def _check_send_and_cms(short, tool_name, tool_input, session_id):
    if short in _HUBSPOT_CMS_READS:
        if _hubspot_cms_is_read(short, tool_input):
            return
        detail = ""
        if isinstance(tool_input, dict):
            probe = tool_input.get("action") or (tool_input.get("operation") or {})
            probe = probe.get("_type") if isinstance(probe, dict) else probe
            detail = " " + probe[:40] if isinstance(probe, str) else ""
        if not override_active(session_id, HUBSPOT_CMS_WRITE):
            block("HubSpot CMS write (%s%s) -- public-facing content" % (short, detail),
                  HUBSPOT_CMS_WRITE, session_id)
        return
    if short in _MS365_TEAMS_SENDS:
        destination = _teams_destination(short, tool_input)
        if destination is None:
            block_shape(tool_name, session_id)
        external = [destination]
        reason = "Teams message send (%s)" % short
        hint = "Name the destination in `recipients:` exactly: %s\n" % destination
    elif short == "outlook_send_draft":
        message_id = tool_input.get("messageId") if isinstance(tool_input, dict) else None
        if not _nonblank(message_id) or set(tool_input) - _DRAFT_SEND_KEYS:
            block_shape(tool_name, session_id)
        external = ["draft:" + message_id.strip()]
        reason = "Outlook draft send (%s)" % short
        hint = ("outlook_send_draft carries no recipient list, so the token must name the "
                "draft itself in `recipients:`: %s\n" % external[0])
    else:
        recipients = _email_recipients(tool_input)
        if recipients is None or set(tool_input) - _EMAIL_SEND_KEYS:
            block_shape(tool_name, session_id)
        external = [a for a in recipients if not _INTERNAL_ADDRESS.fullmatch(a)]
        if not external:
            return  # internal-only: parity with Gate 1, which also leaves internal sends alone
        reason = "external email recipient(s) via MCP (%s): %s" % (short, ", ".join(external))
        hint = ""
    # consume=True (default): this is the ONLY enforcement point for these tools, so it must
    # be the one that spends the single-use grant (see override_active's docstring).
    if not override_active(session_id, EXTERNAL_SEND, external):
        block("%s: %s" % (reason, ", ".join(external)) if hint else reason,
              EXTERNAL_SEND, session_id, extra=hint)


def _attendee_addresses(tool_input):
    """Every address in attendees / requiredAttendees / optionalAttendees, UNSTRIPPED. Accepts a
    plain string, or an object carrying exactly one of email / address / emailAddress (the last
    either a string or {address, name}). Returns None on ANY other shape -- callers fail closed;
    [] when there are no attendees."""
    found = []
    for key in _EVENT_ATTENDEE_KEYS:
        if key not in tool_input or tool_input[key] is None:
            continue
        entries = tool_input[key]
        if not isinstance(entries, list):
            return None
        for entry in entries:
            if isinstance(entry, dict):
                if set(entry) - _ATTENDEE_OBJECT_KEYS:
                    return None
                holders = [k for k in ("email", "address", "emailAddress") if k in entry]
                if len(holders) != 1:
                    return None
                entry = entry[holders[0]]
                if isinstance(entry, dict):
                    if set(entry) - _ATTENDEE_ADDRESS_KEYS:
                        return None
                    entry = entry.get("address")
            if not isinstance(entry, str):
                return None
            found.append(entry)
    return found


# Prose fields: an address typed into the text of a body or subject is not a recipient.
_EVENT_PROSE_KEYS = frozenset(("body", "subject", "bodyType"))


def _stray_addresses(value, _top=True):
    """Every string anywhere in an event payload outside the prose fields that contains an "@"
    and is not, IN FULL, one plain internal address -- location objects, categories, recurrence,
    attendee `name`/`type`, dict keys, whatever an allowlisted key carries. The attendee scan
    alone let `location.locationEmailAddress` through (adversarial review finding 4), and an
    extractor that pulls address-shaped substrings missed `a@oxfordra.net@evil.com`, a quoted
    local part and an IP-literal domain (re-review finding 1), so the test is "has an @ and is
    not provably internal", after NFKC (folds the fullwidth at-sign). The whole string is the
    token target. Over-blocks text like "Meet @ HQ": the accepted direction."""
    found = []
    if isinstance(value, str):
        folded = unicodedata.normalize("NFKC", value)
        if "@" in folded and not _INTERNAL_ADDRESS.fullmatch(folded):
            found.append(folded)
    elif isinstance(value, dict):
        for k, v in value.items():
            if _top and k in _EVENT_PROSE_KEYS:
                continue
            found += _stray_addresses(k, False) + _stray_addresses(v, False)
    elif isinstance(value, (list, tuple)):
        for v in value:
            found += _stray_addresses(v, False)
    return found


def _dedupe(items):
    seen, out = set(), []
    for item in items:
        if item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out


def _vacation_is_disabled(tool_input):
    """Turning auto-replies OFF sends nothing. Only when the input says so unambiguously: a
    contradictory pair (enabled=True + status=disabled) is treated as enabled. The fast-path also
    requires that NOTHING else is in the call, so a call that still carries an audience, message
    or schedule can never ride it (adversarial review C9). The live schema's disable call is
    exactly {"status": "disabled"} (other fields must be omitted); `enabled` is not a live key."""
    if set(tool_input) - {"enabled", "status"}:
        return False
    enabled, status = tool_input.get("enabled"), tool_input.get("status")
    if enabled is False and status in (None, "disabled"):
        return True
    return status == "disabled" and enabled in (None, False)


_EVENT_TOKEN_OPS = {"outlook_update_event": "event-update", "outlook_delete_event": "event-delete",
                    "outlook_respond_to_event": "event-respond"}
# Any call-supplied value spliced into a token (Gate 1d Outlook eventId and set_vacation
# externalAudience, Gate 1g Notion eventId) is printed in the BLOCKED line and the hint line,
# ahead of the real token: a newline in it could start a forged "exactly: x@evil.com" line, and a
# comma or semicolon would read as a token separator. Printable ASCII without space, ',' or ';'
# only, checked on the RAW id (no strip, so leading/trailing whitespace or control characters
# fail closed too, and the id the approver reads is byte-identical to the id the call targets --
# REFUTE 2026-11-21, C7). Graph ids are base64 (letters, digits, '=', '+', '/', '-', '_'): allowed.
_TOKEN_FIELD_CHARS = re.compile(r"[!-+\--:<-~]+")


def _input_digest(tool_input):
    """16 hex chars of sha256 over the canonical JSON of the WHOLE tool input (sorted keys, no
    padding, ASCII-escaped). A token that names it authorizes this exact call and no other. The
    token matcher (email_send_tier.recipients_authorized) compares case-insensitively; the digest
    is what keeps a case-sensitive Graph eventId exact."""
    blob = json.dumps(tool_input, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("ascii")).hexdigest()[:16]


def _check_calendar(short, tool_name, tool_input, session_id):
    """GATE 1d -- ms365 calendar / vacation / filter tools that email or auto-reply to outside
    parties or install a standing rule. Same token tier as Gate 1b.

    The hook sees only the call, never the stored event, so update/delete/respond are gated on
    every call: an update or cancellation notifies the event's EXISTING attendees, which the
    input does not list. The token is bound to the OPERATION, the event id and a digest of the
    whole input -- `event-<op>:<eventId>:<digest>` and nothing else -- so an approval for one
    action cannot be spent on another (Opus 5.5 review, 2026-10-01, C9): an accept cannot become
    a delete with arbitrary comment text, nor an attendee-list replacement that cancels outside
    attendees; and since no bare address is added, it cannot be spent as a send to an attendee
    either. Vacation tokens are `vacation:<audience>:<digest>`; filter tokens `filter:<digest>`."""
    if short == "outlook_create_filter":
        # A filter is a standing rule (CLAUDE.md: forwarding/auto-reply/filter rules need explicit
        # permission). Its body is irrelevant: gated on every call, whatever the shape.
        # The token names a digest of the WHOLE input, so approving one rule (move to Archive)
        # cannot authorize a different one (forward to an outside address) -- adversarial review
        # C6a. Schema-independent: it binds to whatever the call says, whatever the keys are.
        external = ["filter:" + _input_digest(tool_input)]
        reason = "Outlook filter rule creation (standing rule)"
        hint = "Name this exact rule in `recipients:` exactly: %s\n" % external[0]
    else:
        if not isinstance(tool_input, dict):
            block_shape(tool_name, session_id)
        keys = set(tool_input)
        if short == "outlook_create_event":
            attendees = _attendee_addresses(tool_input) if not keys - _EVENT_CREATE_KEYS else None
            if attendees is None:
                block_shape(tool_name, session_id)
            external = _dedupe([a for a in attendees if not _INTERNAL_ADDRESS.fullmatch(a)]
                               + _stray_addresses(tool_input))
            if not external:
                return  # no attendee, or internal only: no mail leaves the firm
            reason = "calendar invitation to external attendee(s) via MCP (%s)" % short
            hint = ""
        elif short in ("outlook_update_event", "outlook_delete_event", "outlook_respond_to_event"):
            allowed = {"outlook_update_event": _EVENT_UPDATE_KEYS,
                       "outlook_delete_event": _EVENT_DELETE_KEYS,
                       "outlook_respond_to_event": _EVENT_RESPOND_KEYS}[short]
            event_id = tool_input.get("eventId")
            if keys - allowed or not _nonblank(event_id) or not _TOKEN_FIELD_CHARS.fullmatch(event_id):
                block_shape(tool_name, session_id)
            external = ["%s:%s:%s" % (_EVENT_TOKEN_OPS[short], event_id,
                                      _input_digest(tool_input))]
            if short == "outlook_update_event" and _attendee_addresses(tool_input) is None:
                # Shape check only. The attendees and every other field are already named by the
                # digest above, so NO bare address is added to the token list: a bare address is
                # a tool-unbound recipient token that would also authorize a send_mail,
                # create_event or teams_create_chat to that address (Opus 5.5 re-review, C1).
                block_shape(tool_name, session_id)
            reason = ("%s notifies the event's attendees (existing ones are not in the input)"
                      % short)
            hint = "Name the event in `recipients:` exactly: %s\n" % external[0]
            if short == "outlook_update_event":
                # DISPLAY ONLY (REFUTE 2026-11-20, C4): the token is an opaque digest, so say who
                # outside the firm this call names, so the approval is informed. Never added to
                # `external` -- see the shape-check comment above for why. Printed AFTER the hint
                # line, and ascii()-escaped (newlines, control and non-ASCII characters), so text
                # from the call can neither start a forged "exactly: <address>" line nor precede
                # the real token for a reader that takes the first "exactly:" it finds (REFUTE
                # re-checks 2026-11-20).
                outside = _dedupe([a for a in _attendee_addresses(tool_input)
                                   if not _INTERNAL_ADDRESS.fullmatch(a)]
                                  + _stray_addresses(tool_input))
                hint += "[outside parties named in this call: %s]\n" % (
                    ", ".join(ascii(a) for a in outside) if outside else "none")
        else:  # outlook_set_vacation
            if keys - _VACATION_KEYS:
                block_shape(tool_name, session_id)
            if _vacation_is_disabled(tool_input):
                return
            audience = tool_input.get("externalAudience", "")
            if audience == "none":
                return  # exact-case: Graph's own "no external replies" value
            if not isinstance(audience, str):
                block_shape(tool_name, session_id)
            if audience and not _TOKEN_FIELD_CHARS.fullmatch(audience):
                # Raw audience, same rule as an eventId: "all,x@evil.com,z" printed a hint whose
                # verbatim token held a bare x@evil.com recipient token, which then authorized an
                # outlook_send_mail to it; a newline could forge an "exactly:" line (REFUTE
                # 2026-11-21, new finding on main).
                block_shape(tool_name, session_id)
            external = ["vacation:%s:%s" % ((audience or "unspecified"),
                                            _input_digest(tool_input))]
            reason = "Outlook auto-reply to external senders (externalAudience=%r)" % audience
            hint = ("An omitted externalAudience is not \"none\"; name this exact call in "
                    "`recipients:` exactly: %s\n" % external[0])
    if not override_active(session_id, EXTERNAL_SEND, external):
        block("%s: %s" % (reason, ", ".join(external)), EXTERNAL_SEND, session_id, extra=hint)


# Gate 1g (egress audit 2026-11-12, M02). Keys verified 2026-11-12 against the live Notion
# connector schemas (additionalProperties:false at every level). Prose fields are skipped by the
# stray-address scan, as for Outlook (an address typed into a description is not a recipient).
_NOTION_CALENDAR = frozenset(("notion-calendar-create-events", "notion-calendar-update-events"))
_NCAL_TOP_CREATE = frozenset(("timeZone", "events", "instructions_version", "skill"))
_NCAL_TOP_UPDATE = frozenset(("timeZone", "updates", "instructions_version", "skill"))
_NCAL_EVENT_KEYS = frozenset(("summary", "description", "location", "period", "attendees",
                              "resources", "calendar", "disableConferencing", "recurrenceRules"))
_NCAL_UPDATE_FIELDS = frozenset(("summary", "description", "location", "period", "attendees",
                                 "resources", "addConferencing", "recurrenceRules"))
_NCAL_PERSON_KEYS = frozenset(("email", "displayName", "isOptional"))
_NCAL_PROSE = frozenset(("summary", "description", "displayName", "eventSummary", "comment"))
_NCAL_EVENT_ID = _TOKEN_FIELD_CHARS  # same rule as Gate 1d; rationale at _TOKEN_FIELD_CHARS


def _ncal_people(event):
    """Every attendee / resource email in one event or update body; None on a bad shape."""
    found = []
    for key in ("attendees", "resources"):
        entries = event.get(key)
        if entries is None:
            continue
        if not isinstance(entries, list):
            return None
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) - _NCAL_PERSON_KEYS:
                return None
            email = entry.get("email")
            if email is None and key == "resources":
                continue  # a resource may be named without an address (schema: email optional)
            if not isinstance(email, str):
                return None
            found.append(email)
    return found


def _ncal_stray(value):
    """Address-bearing strings outside the prose fields (same rule as _stray_addresses)."""
    found = []
    if isinstance(value, str):
        folded = unicodedata.normalize("NFKC", value)
        if "@" in folded and not _INTERNAL_ADDRESS.fullmatch(folded):
            found.append(folded)
    elif isinstance(value, dict):
        for k, v in value.items():
            if k in _NCAL_PROSE:
                continue
            found += _ncal_stray(k) + _ncal_stray(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            found += _ncal_stray(v)
    return found


def _check_notion_calendar(short, tool_name, tool_input, session_id):
    """GATE 1g -- see the module docstring."""
    if not isinstance(tool_input, dict):
        block_shape(tool_name, session_id)
    external = []
    if short == "notion-calendar-create-events":
        events = tool_input.get("events")
        if set(tool_input) - _NCAL_TOP_CREATE or not isinstance(events, list):
            block_shape(tool_name, session_id)
        for ev in events:
            if not isinstance(ev, dict) or set(ev) - _NCAL_EVENT_KEYS:
                block_shape(tool_name, session_id)
            people = _ncal_people(ev)
            if people is None:
                block_shape(tool_name, session_id)
            external += [a for a in people if not _INTERNAL_ADDRESS.fullmatch(a)]
            external += _ncal_stray(ev)
        external = _dedupe(external)
        if not external:
            return  # no attendee, or internal only: no invite leaves the firm
        reason = "Notion Calendar invitation to external attendee(s) (%s)" % short
        hint = ""
    else:
        updates = tool_input.get("updates")
        if set(tool_input) - _NCAL_TOP_UPDATE or not isinstance(updates, list) or not updates:
            block_shape(tool_name, session_id)
        digest = _input_digest(tool_input)
        outside = []
        for u in updates:
            if not isinstance(u, dict):
                block_shape(tool_name, session_id)
            kind = u.get("updateType")
            ev = u.get("event")
            body = u.get("update") if kind == "UPDATE" else u.get("rsvp")
            allowed = {"updateType", "event", "update" if kind == "UPDATE" else "rsvp"}
            if kind not in ("UPDATE", "RSVP") or set(u) - allowed or not isinstance(ev, dict) \
                    or not isinstance(body, dict) or not _nonblank(ev.get("eventId")) \
                    or set(ev) - {"calendar", "eventId", "eventSummary"} \
                    or not _NCAL_EVENT_ID.fullmatch(ev["eventId"]):
                block_shape(tool_name, session_id)
            if kind == "UPDATE":
                if set(body) - _NCAL_UPDATE_FIELDS:
                    block_shape(tool_name, session_id)
                people = _ncal_people(body)
                if people is None:
                    block_shape(tool_name, session_id)
                outside += [a for a in people if not _INTERNAL_ADDRESS.fullmatch(a)]
            elif set(body) - {"responseStatus", "comment"}:
                block_shape(tool_name, session_id)
            outside += _ncal_stray(body) + _ncal_stray(ev)
            external.append("ncal-%s:%s:%s" % (kind.lower(), ev["eventId"], digest))
        # Bound tokens ONLY (Gate 1d parity, PR #477): each names the update type, the event and
        # a digest of the WHOLE call, so an approval for one call (an accept, a time change)
        # cannot be spent on another (a decline with other comment text, a re-timed update, an
        # attendee-list replacement that cancels an outside attendee, or a subset of a
        # multi-update call). The digest names every attendee, so NO bare address is added: a
        # bare address is a tool-unbound recipient token that would also authorize a send_mail,
        # Notion create or Teams chat to it.
        external = _dedupe(external)
        reason = ("%s notifies the event's attendees or organizer (existing attendees are not in "
                  "the input)" % short)
        hint = "Name every event in `recipients:` exactly: %s\n" % ", ".join(external)
        # DISPLAY ONLY, after the hint line and ascii()-escaped, exactly as Gate 1d: the token is
        # an opaque digest, so say who outside the firm this call names; text from the call can
        # neither start a forged "exactly:" line nor precede the real token.
        outside = _dedupe(outside)
        hint += "[outside parties named in this call: %s]\n" % (
            ", ".join(ascii(a) for a in outside) if outside else "none")
    if not override_active(session_id, EXTERNAL_SEND, external):
        block("%s: %s" % (reason, ", ".join(external)), EXTERNAL_SEND, session_id, extra=hint)


FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
# cc-audit-army HIGH 1 (2026-11-09): shell-capable and file-writing tools beyond Bash and the
# native file tools. Suffix-matched on mcp__ names so every Desktop Commander prefix (and a
# re-registered connector) is covered, the same rule as lib/tool_call_paths._mcp_family.
# Self-contained on purpose: a broken shared lib must not make this gate exit 1 (= allow).
_SHELL_SUFFIXES = ("start_process", "interact_with_process", "run_in_terminal")
_DC_FILE_SUFFIXES = ("write_file", "edit_block", "write_pdf", "move_file")
_DC_PATH_FIELDS = ("file_path", "path", "output_path", "outputPath", "source", "destination")


def _mcp_suffix(tool_name, suffixes):
    return isinstance(tool_name, str) and tool_name.startswith("mcp__") \
        and tool_name.endswith(suffixes)


def _is_shell_tool(tool_name):
    return tool_name in ("Bash", "PowerShell") or _mcp_suffix(tool_name, _SHELL_SUFFIXES)


def _is_dc_file_tool(tool_name):
    return _mcp_suffix(tool_name, _DC_FILE_SUFFIXES)


# Follow-up to #452: Windows-MCP PowerShell runs real command lines (gated like the PowerShell
# tool, without editing _is_shell_tool); Windows-MCP FileSystem and Filesystem-MCP edit_file write
# local files (gated like Desktop Commander: every path field, source included).
_WIN_POWERSHELL = re.compile(r"^mcp__.*Windows-MCP__PowerShell$")
_LOCAL_FILE_OPS = re.compile(r"^mcp__.*(Windows-MCP__FileSystem|__edit_file)$")
_LOCAL_FILE_PATH_FIELDS = _DC_PATH_FIELDS + ("src", "dest", "target", "new_path")


def _is_excel_write(tool_name):
    return isinstance(tool_name, str) and tool_name.startswith("mcp__excel__") \
        and not re.match(r"mcp__excel__(read_|get_|validate_)", tool_name)


def _resolve_against(path, cwd):
    """A relative tool path resolved against the PAYLOAD cwd (where the tool runs), not this
    hook process's cwd (REFUTE 2026-11-09 residual 2)."""
    if path and not os.path.isabs(path) and isinstance(cwd, str) and cwd:
        return os.path.join(cwd, path)
    return path


def main():
    # sys.stdin.encoding defaults to the PLATFORM codepage (cp1252 on this Windows machine),
    # not UTF-8. Reading a real multi-byte UTF-8 payload byte through that decoder does NOT
    # reliably raise -- it SILENTLY MOJIBAKES: proven live 2026-07-17, a UTF-8-encoded soft
    # hyphen (2 bytes: 0xC2 0xAD) decoded under cp1252 became TWO wrong characters (an
    # injected 'Â' plus the soft hyphen), inserting a spurious VISIBLE character that broke a
    # `\bnetlify\b` match which should have blocked. This silently undermines every Unicode
    # fix in this file for any REAL invocation whose payload contains literal (non-\uXXXX-
    # escaped) non-ASCII bytes -- which Python's own json.dumps(ensure_ascii=True) avoids
    # (why the test suite's fullwidth-@/ZWSP/RTL/combining-mark tests all passed despite this
    # bug), but a JSON serializer that does NOT ascii-escape (e.g. JavaScript's
    # JSON.stringify, plausibly what the real harness uses) would not. Reconfigure BEFORE
    # reading, same pattern as git-prepush-doctrine-gate.py's stdout/stderr reconfigure.
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")  # type: ignore[attr-defined]
    except Exception:
        pass
    # Anything that is not a parseable JSON OBJECT fails CLOSED (review finding C8 and its
    # generalization). json.loads raises RecursionError on ~3000-deep nesting and ValueError on
    # a >4300-digit integer -- both inducible by padding an unknown key in tool_input -- and
    # this used to exit 0, disarming every gate below. A raw-text scan for gated names was
    # rejected: the Bash command is model-controlled, so a JSON \uXXXX escape hides the marker
    # from it. The brick risk that earlier argued for fail-open is disproven: this gate is only
    # invoked for its own matchers, and Bash/Edit/Write reach it through pretooluse-dispatcher
    # where confidentiality-guard already refuses every payload json cannot parse (exit 2,
    # verified 2026-09-30 on garbage, padded, big-int and invalid-UTF-8 input). Newly blocked:
    # NotebookEdit and the gated MCP tools on all such input, and on every path empty or
    # non-object stdin (confidentiality-guard passes or crashes on those). The harness always
    # sends a JSON object, so none of this occurs on legitimate traffic.
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw)
    except Exception:  # includes RecursionError, UnicodeDecodeError (strict stdin)
        payload = None
    if not isinstance(payload, dict):
        sys.stderr.write(
            "BLOCKED by ORA autonomy gate: the hook payload could not be parsed into a JSON "
            "object, so it cannot be evaluated for a send / publish / site write. Unparseable "
            "input fails closed (hard invariant 1/2).\n")
        sys.exit(2)

    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {})
    session_id = payload.get("session_id", "")

    # A missing/invalid session_id is NOT fatal: it simply means token_path() can never
    # resolve, so no override is reachable and every gated action blocks. Fail-closed by
    # construction -- including in scheduled/headless contexts, where a prod deploy or an
    # external send should never be self-authorizing anyway.
    if not isinstance(session_id, str):
        session_id = ""

    if _is_shell_tool(tool_name):
        # A gated action whose input we cannot inspect must fail CLOSED, not error through
        # to exit 1 (which a PreToolUse hook treats as non-blocking). A real Bash call
        # always carries a dict tool_input with a string command, so this never over-blocks
        # a legitimate call (adversarial review, 2026-07-16).
        # Every shell-capable tool takes this path (cc-audit-army HIGH 1, 2026-11-09):
        # Desktop Commander start_process / interact_with_process, the terminal panel's
        # run_in_terminal and PowerShell run real command lines exactly like Bash does.
        if not isinstance(tool_input, dict):
            block_shape(tool_name, session_id)
        field = "input" if tool_name.endswith("interact_with_process") else "command"
        command = tool_input.get(field, "")
        command = "" if command is None else command
        if not isinstance(command, str):
            block_shape(tool_name, session_id)
        own = tool_input.get("cwd")        # run_in_terminal names the folder its tab opens in
        check_bash(command, session_id, own if isinstance(own, str) and own else payload.get("cwd"))
    elif _is_dc_file_tool(tool_name):
        # Desktop Commander write_file / edit_block / write_pdf / move_file (HIGH 1). Every
        # candidate path field is gated -- the tool may honor a different field than the one a
        # check reads (decoy defense) -- and a move_file SOURCE counts too: moving a file out
        # of the site tree mutates the site exactly as deleting it would.
        if not isinstance(tool_input, dict):
            block_shape(tool_name, session_id)
        for field in _DC_PATH_FIELDS:
            path = tool_input.get(field)
            if path is None:
                continue
            if not isinstance(path, str):
                block_shape(tool_name, session_id)
            check_file_write(_resolve_against(path, payload.get("cwd")), session_id)
    elif isinstance(tool_name, str) and _WIN_POWERSHELL.search(tool_name):
        if not isinstance(tool_input, dict):
            block_shape(tool_name, session_id)
        command = tool_input.get("command", "")
        command = "" if command is None else command
        if not isinstance(command, str):
            block_shape(tool_name, session_id)
        check_bash(command, session_id, payload.get("cwd"))
    elif isinstance(tool_name, str) and _LOCAL_FILE_OPS.search(tool_name):
        if not isinstance(tool_input, dict):
            block_shape(tool_name, session_id)
        for field in _LOCAL_FILE_PATH_FIELDS:
            path = tool_input.get(field)
            if path is None:
                continue
            if not isinstance(path, str):
                block_shape(tool_name, session_id)
            check_file_write(_resolve_against(path, payload.get("cwd")), session_id)
    elif _is_excel_write(tool_name):
        # Excel MCP writes land in a file like any other write (REFUTE 2026-11-09 residual 4).
        if not isinstance(tool_input, dict):
            block_shape(tool_name, session_id)
        path = tool_input.get("filepath")
        if path is not None:
            if not isinstance(path, str):
                block_shape(tool_name, session_id)
            check_file_write(_resolve_against(path, payload.get("cwd")), session_id)
    elif tool_name in FILE_TOOLS:
        if not isinstance(tool_input, dict):
            block_shape(tool_name, session_id)
        # NotebookEdit's tool param is `notebook_path`, not `file_path`; every other file
        # tool uses `file_path`. Read both so an enrolled tool is actually gated (a
        # notebook write into the site tree was a live invariant-2 bypass before this).
        file_path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        if not isinstance(file_path, str):
            block_shape(tool_name, session_id)
        check_file_write(file_path, session_id)
    elif isinstance(tool_name, str) and tool_name.startswith("mcp__"):
        # The Netlify gate reads only tool_name; Gates 1b/1c/3 also read tool_input and fail
        # closed on any shape they cannot evaluate.
        check_mcp(tool_name, session_id, tool_input)


if __name__ == "__main__":
    main()
    sys.exit(0)
