"""Shared override-token contract for the ORA human-authorization gates.

One token format, one validator, for every gate that can be overridden by Gabriel's
explicit in-turn confirmation. Both gates use it:
  - git-prepush-doctrine-gate.py -- allow-doctrine-drift
  - ora-autonomy-gate.py         -- allow-website-write / allow-website-deploy /
                                    allow-external-send (adopted 2026-07-17)

A gate keeps only what this module cannot know: its own tiers and TTLs, and any binding
specific to its domain (Gate 1's recipient naming rides in as token_grants' extra_check).

A token lives at:  hooks/sessions/<session_id>/overrides/<name>

and its content must be:

    scope: doctrine-drift
    session: <the session_id it was minted in>
    reason: <free text -- for the human audit trail, not enforced>

It may be created ONLY after Gabriel's explicit in-turn confirmation in a live session.
Scheduled/headless sessions must NEVER self-create one -- flag and stop instead. Since
2026-12-22 token_grants also never HONORS one there (session_refusal below).

WHY THIS SHAPE (2026-07-16). The previous scheme was a flat `hooks/overrides/<name>`
sentinel validated by mtime alone. Four defects compounded:

  1. Content-blind -- any bytes, or none, authorized the action. Justification text was
     theatre: a token reading "DO NOT DEPLOY ANYTHING" authorized a production deploy.
  2. Session-blind and global -- any concurrent session inherited any live token. With
     4+ sessions routinely running here, that is a real cross-session grant leak.
  3. One name keyed several gates, so approving a trivial act silently opened a severe one.
  4. GIT-TRACKED. git stamps a checked-out file with CHECKOUT time, and the gate trusted
     mtime alone -- so a plain `git clone` of ~/.claude materialized the token at age ~0 and
     SELF-GRANTED a live override with no human involved. Proven empirically: a fresh clone
     made ora-autonomy-gate.py return exit 0 for `netlify deploy --prod`, against an
     empty-dir control at exit 2. `hooks/overrides/allow-website-change` really was tracked
     (swept in by 668f9d4, a broad `git add -A` that caught a live token).

Session-scoping addresses 2 and 4 together: `hooks/sessions/` is gitignored, so the broad
`git add -A` sweep that caused defect 4 (668f9d4, and again in 8afad84) cannot pick a token
up. (b23a025 additionally untracked the sentinel and ignored the retired flat dir, as a
second line of defense.)

HONEST LIMITS -- read these before trusting this module further than it goes:

  a. It cannot defend against the session that WRITES the token: that session could write
     any scope it likes. The gate cannot tell an approved token from a self-granted one.
     The one case it does refuse is a session lib/session_kind.py classifies as scheduled or
     headless: no human is there to have approved anything, so no token counts, whoever
     wrote it. In a PreToolUse hook the id comes from the payload and the environment from
     the app. In a git hook or a CLI wrapper BOTH come from the calling shell, so limit b
     applies: another session's id still gets a grant there, and so does a headless
     `claude -p` run (it has no session record) whose CLAUDE_CODE_ENTRYPOINT is forged or
     stripped. A scheduled Desktop firing is caught by its record whatever the entrypoint
     says, if the scan completes. Known caller that strips it (2026-12-22): the website
     repo's own scripts/netlify-guard.js, which has a separate env allowlist.
  b. Session identity is SELF-ASSERTED. A git hook has no payload, so the pushing process
     supplies CLAUDE_CODE_SESSION_ID itself and nothing authenticates it. This is SCOPING,
     NOT AUTHENTICATION: it stops a concurrent session from ACCIDENTALLY inheriting a live
     token, but a session that deliberately exports another session's id replays that
     session's token -- and the event_log then blames the id that was exported. Verified by
     adversarial review, 2026-07-16. Closing this needs a channel the pusher cannot forge;
     there isn't one at this layer.
  c. "Cannot be committed" is about the SWEEP, not about git in general. A deliberate
     `git add -f` still tracks a token, and any ref that tracks one re-mints it on checkout
     at age ~0 -- .gitignore does not protect ALREADY-TRACKED files. That is exactly how a
     token survived on a side branch after main was cleaned. The durable guard is
     hooks/tests/test-override-token-hygiene.py, which fails if ANY overrides/ path is
     tracked; run it across refs, not just the working tree.

What it does buy, against the retired sentinel: clone/checkout-minting via the ordinary
`add -A` path, `touch`-minting, accidental cross-session inheritance, mis-scoped reuse --
and an audit trail that records who overrode and why.

Everything fails CLOSED. No session_id, no token, unreadable, oversized, non-UTF-8,
duplicate keys, wrong scope, wrong session, future-dated, aged out, un-consumable -> no
grant. A false positive costs a retry; a false negative bypasses a human gate.

Adoption history: ora-autonomy-gate.py carried an equivalent inline implementation (927f6d0)
while this module was written for the doctrine gate (a64f2e5) -- two gates enforcing the same
security-critical rules from two copies. They were written hours apart by two sessions and
had already begun to diverge: one returned a bool, the other the parsed fields so `reason:`
could reach the audit trail. The gate adopted this module on 2026-07-17, deleting ~88 lines
of duplicate validation. If a third gate ever needs an override, it imports from here.
"""
import os
import re
import sys
import time

DEFAULT_SESSIONS_DIR = r"C:\Users\Owner\.claude\hooks\sessions"
OVERRIDE_SUBDIR = "overrides"
# Per-session dir holding the O_EXCL claim files that serialize single-use consumption.
# Deliberately NOT under overrides/ (see _claim_path).
CLAIM_SUBDIR = "override-claims"
# A claim older than this is reported as stuck in block messages (see stuck_claim_note). A
# live spend holds its claim for milliseconds; this only gates a DISPLAY note, never a grant.
STUCK_CLAIM_MIN_AGE_SECONDS = 5

# A token may not be older than its TTL. Small negative ages (filesystem timestamp
# granularity / clock skew) are tolerated; a genuinely future-dated token is refused, since
# a naive `age < ttl` check would otherwise honor it ~forever.
CLOCK_SKEW_TOLERANCE_SECONDS = 5
MAX_TOKEN_BYTES = 8192
# Only a filename-safe, traversal-free session_id may address a token directory. Rejects
# "..", "../overrides", "a/../../overrides", "\\..\\overrides" -- anything that could escape
# the sessions root and reach the retired flat overrides dir (or anywhere else).
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class Tier(object):
    """One override name == one severity tier. No name may key two tiers.

    requires_extra_check marks a tier whose token carries a binding this module cannot
    evaluate on its own -- today only allow-external-send, whose token must name every
    external recipient of the send. That check is EMAIL domain logic and belongs to the
    gate, not to a generic token contract; the tier flag exists so token_grants can REFUSE
    to grant when a caller omits it, rather than silently skipping the binding.
    """

    def __init__(self, name, scope, ttl, single_use=False, requires_extra_check=False):
        self.name = name
        self.scope = scope
        self.ttl = ttl
        self.single_use = single_use
        self.requires_extra_check = requires_extra_check


try:
    import os as _os, sys as _sys
    _d = _os.path.dirname(_os.path.abspath(__file__))
    if _d not in _sys.path:
        _sys.path.append(_d)
    from seam_gate import seam_path as _seam_path
except Exception:  # noqa: BLE001 -- fail CLOSED: a broken lib ignores the seam
    def _seam_path(name, environ=None):
        return None


def sessions_root():
    """ORA_OVERRIDE_SESSIONS_DIR is a TEST SEAM ONLY -- it must never be set in
    settings.json's env block or any production scheduled-task context. Setting it there
    would let a process redirect a security gate's override lookup to an attacker-writable
    directory. It exists purely so the gate tests can isolate themselves from whatever is
    live in the real sessions folder."""
    return _seam_path("ORA_OVERRIDE_SESSIONS_DIR") or DEFAULT_SESSIONS_DIR


def token_path(session_id, name):
    """Resolve a token path, or None if the session_id cannot safely address one."""
    if not isinstance(session_id, str) or not SESSION_ID_RE.match(session_id):
        return None
    root = sessions_root()
    path = os.path.join(root, session_id, OVERRIDE_SUBDIR, name)
    # Defense in depth: SESSION_ID_RE already forbids separators, but re-assert that the
    # resolved path really sits under the sessions root before trusting it.
    try:
        root_abs = os.path.abspath(root)
        if os.path.commonpath([os.path.abspath(path), root_abs]) != root_abs:
            return None
    except (ValueError, OSError):
        return None
    return path


def parse_token(path):
    """Return the token's key/value fields, or None if it is unusable.

    Fails closed on: unreadable, oversized, non-UTF-8, or DUPLICATE keys (a token with two
    `scope:` lines is ambiguous, and ambiguity must never resolve in the grant's favor).

    Uses utf-8-sig, not utf-8: PowerShell's default `Out-File`/`Set-Content`/`>` redirection
    on Windows writes a UTF-8 BOM by default, and every block() message on every gate tells
    the operator to "write this override token" with no encoding caveat -- the natural tool
    for a Windows session to reach for is exactly the one that adds a BOM. Plain "utf-8"
    leaves that BOM attached to the first line, corrupting the leading key (`scope` becomes
    `﻿scope`, a distinct dict key) so a genuinely Gabriel-approved token silently fails
    closed with no diagnostic (adversarial review, 2026-07-17). utf-8-sig strips a BOM if
    present and decodes identically to utf-8 if not -- availability fix, not a security
    change: a token that already worked still works.
    """
    try:
        if os.path.getsize(path) > MAX_TOKEN_BYTES:
            return None
        with open(path, "r", encoding="utf-8-sig") as fh:
            raw = fh.read()
    except (OSError, UnicodeDecodeError):
        return None
    fields = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        if not key:
            continue
        if key in fields:
            return None  # duplicate key -> ambiguous -> refuse
        fields[key] = value.strip()
    return fields


def fresh(path, ttl):
    try:
        age = time.time() - os.path.getmtime(path)
    except OSError:
        return False
    return -CLOCK_SKEW_TOLERANCE_SECONDS <= age < ttl


def consume_token(path):
    """Burn a single-use token. If it cannot be removed we cannot promise single-use, so
    the caller must treat failure as 'no override'.

    Named consume_token, not consume: token_grants() takes a `consume` BOOL parameter
    (2026-08-24, dual-layer-consumption fix -- see its own docstring) and a same-named
    local would shadow this function inside that scope."""
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def _token_identity(st):
    """One token INSTANCE: file id + mtime (ns) + size. A re-minted token (new file, or an
    overwrite) gets a new identity, so a claim left behind by a dead caller blocks only the
    exact instance it was claiming, never Gabriel's next approval.

    Limit (adversarial review, 2026-11-21): a same-size IN-PLACE overwrite within one
    timestamp tick keeps the identity (measured 128/200 on NTFS); delete+recreate and
    temp-file-replace did not collide (0/200). A collision can only REFUSE (a leftover claim
    keeps blocking the rewritten token until it is rewritten again) -- it can never let two
    callers hold claims on one instance, so it fails closed."""
    return "%d-%d-%d" % (st.st_ino, st.st_mtime_ns, st.st_size)


def _claim_path(token_file, name, identity):
    """Sibling of the token's overrides/ dir, NOT inside it: tools that enumerate overrides/
    (maintenance/override-token-frequency-probe.py, the sweep) must never see a claim file
    as a token."""
    session_dir = os.path.dirname(os.path.dirname(token_file))
    return os.path.join(session_dir, CLAIM_SUBDIR, "%s.%s.lock" % (name, identity))


def _acquire_claim(claim):
    """Atomic exclusive claim: O_CREAT|O_EXCL (CreateFile CREATE_NEW on Windows) lets exactly
    one creator win. Any failure -- already held, delete-pending, unwritable -- is a refusal."""
    try:
        os.makedirs(os.path.dirname(claim), exist_ok=True)
        os.close(os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return True
    except OSError:
        return False


def _release_claim(claim):
    try:
        os.remove(claim)
    except OSError:
        pass  # a leftover claim only blocks this (already consumed or still-valid) instance


def _validate(path, session_id, tier, extra_check):
    if not os.path.isfile(path):
        return None
    if not fresh(path, tier.ttl):
        return None
    fields = parse_token(path)
    if not fields:
        return None
    if fields.get("scope") != tier.scope:
        return None
    if fields.get("session") != session_id:
        return None
    # BEFORE consuming: a token that fails the caller's binding must not be burned -- it may
    # be a legitimate token being tested against the wrong action.
    if extra_check is not None and not extra_check(fields):
        return None
    return fields


_KIND_MEMO = {}  # session_id -> (kind, evidence); a hook process lives for one call


def session_refusal(session_id, kind=None):
    """Why no token may be honored for `session_id`: a reason string, or "" when one may.

    Same rule as mcp-delete-guard.py: refuse when lib/session_kind.py says SCHEDULED, or
    UNKNOWN under a claude-desktop entrypoint. UNKNOWN elsewhere (a plain terminal or IDE has
    no session record) is allowed. Anything else -- an unrecognised verdict, a missing or
    broken session_kind -- refuses.

    kind: the verdict of a caller that has ALREADY run session_kind.classify for this
    session. A scan can take 20 s and mcp-delete-guard.py has a 30 s hook timeout, so it must
    not be paid for twice. Omit it everywhere else.
    """
    try:
        import session_kind  # lazy: only a token that would otherwise grant needs it
        evidence = "the caller classified this session as %s" % (kind,)
        if kind is None:
            if session_id not in _KIND_MEMO:
                verdict, _task_id, why = session_kind.classify(session_id)
                _KIND_MEMO[session_id] = (verdict, why)
            kind, evidence = _KIND_MEMO[session_id]
        if kind == session_kind.INTERACTIVE:
            return ""
        if kind == session_kind.UNKNOWN:
            entrypoint = os.environ.get(session_kind.ENV_ENTRYPOINT) or ""
            if not entrypoint.strip().lower().startswith(session_kind.DESKTOP_ENTRYPOINT):
                return ""
        return evidence or "scheduled/headless session"
    except Exception as exc:  # noqa: BLE001 -- fail CLOSED
        return "the session kind could not be determined (%s)" % type(exc).__name__


def _note_refusal(tier, why):
    """Callers' block messages say "write this token"; without this line a refused token looks
    like a missing one. One stderr line, never raises."""
    try:
        sys.stderr.write(
            "override_tokens: a valid %s token is present but NOT honored, and was not consumed: "
            "%s. Tokens stand in for Gabriel's in-turn yes and are refused in a "
            "scheduled/headless session. Do not write another: stop and report. If Gabriel is "
            "here, retry once (a slow session scan also refuses); a session a scheduled task "
            "started stays refused after he joins it, so do the approved step in a new session "
            "he starts.\n" % (tier.name, why))
    except Exception:  # noqa: BLE001
        pass


def token_grants(session_id, tier, extra_check=None, consume=True, kind=None):
    """The validated token's fields when a valid, fresh, correctly-scoped, session-matched
    token authorizes `tier` for `session_id` -- otherwise None. Consumes the token first
    when the tier is single-use AND `consume` is True (see the `consume` param below).

    Returns the FIELDS rather than a bool so callers can put `reason:` into the audit trail.
    A granting token always carries scope+session, so the dict is always truthy; callers
    wanting a bool should compare `is not None` explicitly.

    extra_check, when given, is called with the parsed fields and must return truthy for the
    grant to stand. It is for a binding this module cannot evaluate itself -- e.g. Gate 1's
    rule that an allow-external-send token must name every external recipient of the send.
    It runs BEFORE consumption, so a token that fails it is refused WITHOUT being burned.
    A tier declaring requires_extra_check REFUSES to grant when no extra_check is supplied,
    so forgetting one fails closed instead of silently dropping the binding.

    consume (2026-08-24, dual-layer-consumption bug fix): pass False for a PEEK -- validate
    the token exactly as normal but do NOT burn it, even if the tier is single_use. Exists
    because WEBSITE_DEPLOY and EXTERNAL_SEND each have TWO independent enforcement layers
    sharing the ONE token: a fast PreToolUse text-scan (ora-autonomy-gate.py's Gate 1/Gate 2a,
    explicitly documented as bypassable-by-indirection, so it is not the authoritative check)
    and a slower, indirection-proof internal check the wrapped binary itself runs right
    before the real action (check_external_send.py inside send-via-outlook.ps1,
    check_website_deploy.py inside netlify-guard.js -- both of THEIR docstrings already say
    "consumed as a side effect of this check", i.e. they were always meant to be the sole
    consumer). Before this fix, both layers called token_grants() with default consume=True,
    so the PreToolUse layer burned the token to let the command through, and the internal
    check -- the one enforcement point immune to the indirection tricks the PreToolUse layer
    cannot catch -- then found no token at all and denied a correctly-authorized action.
    Proven live 2026-08-24: a single `netlify deploy --build --prod` run, with a freshly
    minted, correctly-scoped, session-matched token, reached exit 5 (DENY) at netlify-guard.js
    even though ora-autonomy-gate.py had just granted passage using that same token seconds
    earlier. The PreToolUse callers now pass consume=False (peek only, defense-in-depth
    speed bump); the internal checks keep the default consume=True and remain the one place
    a single-use grant is actually spent. A caller with NO downstream internal check (e.g.
    Gate 2c's Netlify MCP mutating-tool check, which has no wrapped-binary layer to defer to)
    must keep consume=True -- it is the only enforcement point for that path, exactly like
    doctrine-drift's git-prepush-doctrine-gate.py, which never had this bug because it too is
    the sole checker for its action (also why that tier is multi-use, sidestepping consumption
    order entirely; see its own module for that latent-vs-live distinction).

    SESSION KIND (2026-12-22): a token that would otherwise grant is refused, unburned, in a
    scheduled/headless session -- see session_refusal, which also documents `kind`. This is
    the control for a token override-mint-guard.py's text match did not see being written.
    extra_check may therefore run twice for a single-use spend; it must have no side effects.

    CONSUMES on validation (when consume=True), so call it ONLY when a grant would actually
    be used. Evaluating it speculatively (e.g. before checking whether there is anything to
    override) would burn a single-use token on an action that never needed one.
    """
    if tier.requires_extra_check and extra_check is None:
        return None
    path = token_path(session_id, tier.name)
    if not path:
        return None
    fields = _validate(path, session_id, tier, extra_check)
    if fields is None:
        return None
    # Only now, with a token that would grant: the scan can be slow. And before the claim
    # below, which a live spend holds for milliseconds.
    refusal = session_refusal(session_id, kind)
    if refusal:
        _note_refusal(tier, refusal)
        return None
    if not (consume and tier.single_use):
        # Peek, or a multi-use tier: nothing is spent, so no claim is needed. Validated again
        # because the scan may have outlasted the token's TTL.
        return _validate(path, session_id, tier, extra_check)

    # SINGLE-USE SPEND (2026-11-21, concurrent double-spend fix). The old check-then-consume
    # trusted os.remove() succeeding as proof this caller won -- but on Windows overlapping
    # DeleteFile calls on one file ALL return success (measured: 8 processes racing os.remove
    # -> >1 success in 40/40 trials; os.rename the same; O_CREAT|O_EXCL 0/40). One session
    # firing N identical gated calls in parallel therefore spent one token up to N times.
    # Now: take an O_EXCL claim on this token INSTANCE first; only the holder validates and
    # consumes. Losers refuse (fail closed -- a false refusal costs a retry). Everything is
    # re-validated UNDER the claim, so a caller that stat'ed before the winner finished sees
    # the token gone and refuses.
    try:
        st = os.stat(path)
    except OSError:
        return None
    identity = _token_identity(st)
    claim = _claim_path(path, tier.name, identity)
    if not _acquire_claim(claim):
        return None
    try:
        fields = _validate(path, session_id, tier, extra_check)
        if fields is None:
            return None
        # The token validated must be the instance claimed: an overwrite/re-mint between the
        # stat and here changes the identity -> refuse rather than spend the wrong instance.
        try:
            if _token_identity(os.stat(path)) != identity:
                return None
        except OSError:
            return None
        # Consume BEFORE granting: if we granted first and the delete then failed, the token
        # would silently become multi-use.
        if not consume_token(path):
            return None
        return fields
    finally:
        # Safe to release: the token is gone (or was refused unburned). A later caller that
        # wins this same claim re-validates and finds no token, or a new instance whose
        # identity differs.
        _release_claim(claim)


def stuck_claim_note(session_id, tier):
    """A block-message note when the CURRENT single-use token is held by a stuck claim, else "".

    A caller killed between taking its claim and releasing it (token_grants' finally) leaves
    the claim file behind, and that token instance is then refused on every retry while
    looking perfectly valid. A live spend holds its claim for milliseconds, so only a claim
    older than STUCK_CLAIM_MIN_AGE_SECONDS is reported; a fresher one is a concurrent spend in
    progress, not a fault. Rewriting the token gives it a new identity, which the stale claim
    no longer matches -- that is the fix the note tells the operator to apply (the claim file
    itself is left alone). Display only: never grants, never raises.
    """
    try:
        if not tier.single_use:
            return ""
        path = token_path(session_id, tier.name)
        if not path:
            return ""
        st = os.stat(path)
        claim = _claim_path(path, tier.name, _token_identity(st))
        age = time.time() - os.path.getmtime(claim)
        if age < STUCK_CLAIM_MIN_AGE_SECONDS:
            return ""
        return ("\n  STUCK CLAIM: the token at that path exists but is held by a claim left by an "
                "interrupted gate-pass (%s, %ds old), so it is refused on every retry. "
                "Rewrite the token file (same content is fine) and retry.\n"
                % (claim, int(age)))
    except Exception:
        return ""


def describe_token(session_id, tier):
    """The exact token an operator must write to grant `tier`, for a block message."""
    path = token_path(session_id, tier.name)
    where = path or ("<no usable session id -- an override cannot be created or honored "
                     "in this context>")
    return (
        "  path: %s\n"
        "  valid: %d min%s\n"
        "  content:\n"
        "    scope: %s\n"
        "    session: %s\n"
        "    reason: <why Gabriel approved this>\n"
        % (where, tier.ttl // 60,
           ", SINGLE-USE (consumed by one gate-pass)" if tier.single_use else ", multi-use",
           tier.scope, session_id or "<none>")
    ) + stuck_claim_note(session_id, tier)
