"""Tests for check_external_send.py -- the OUTBOUND-ACTION check invoked by
send-via-outlook.ps1 itself, closing the value-indirection gap (OI-007) that
ora-autonomy-gate.py's shell-text detection is structurally blind to.

Run: python test-check-external-send.py
Stdlib only. ASCII-only. Self-contained. Every call isolates
ORA_OVERRIDE_SESSIONS_DIR so the suite never depends on a real live token.
"""
import json
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import subprocess
import sys
import tempfile
import time

# Token tests need a session kind that may spend one. Without this, a run from a Desktop session
# has no record for the made-up session ids below, and every token is refused (fail closed).
os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
os.environ["ORA_SESSION_STORE_DIRS"] = os.path.join(tempfile.gettempdir(), "ora-no-session-store")

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "lib", "check_external_send.py")

SESSION_A = "aaaaaaaa-1111-2222-3333-444444444444"
SESSION_B = "bbbbbbbb-5555-6666-7777-888888888888"


def fresh_sessions_dir():
    return tempfile.mkdtemp(prefix="ces-sess-")


def mint(sessions_dir, session_id=SESSION_A, recipients=None, reason="Gabriel approved in-turn",
         age_seconds=0, raw=None):
    d = os.path.join(sessions_dir, session_id, "overrides")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "allow-external-send")
    if raw is not None:
        body = raw
    else:
        lines = ["scope: external-send", "session: %s" % session_id]
        if recipients is not None:
            lines.append("recipients: %s" % ", ".join(recipients))
        lines.append("reason: %s" % reason)
        body = "\n".join(lines) + "\n"
    with open(path, "w", encoding="ascii") as fh:
        fh.write(body)
    if age_seconds:
        old = time.time() - age_seconds
        os.utime(path, (old, old))
    return path


def run(session, recipients, sessions_dir=None, extra_args=None, stdin_override=None):
    """`recipients` is a comma-separated string (test-call convenience); it is sent to the
    script as one-recipient-per-line on stdin, matching the real interface -- recipients
    are NEVER passed as a CLI argument (adversarial review, 2026-07-17: PowerShell's
    native-argument marshaling can silently mangle a CLI arg, e.g. stripping an embedded
    double-quote, so the checked value could differ from the actual send value)."""
    env = dict(os.environ)
    env["ORA_OVERRIDE_SESSIONS_DIR"] = sessions_dir if sessions_dir is not None else fresh_sessions_dir()
    args = [sys.executable, SCRIPT]
    if extra_args is not None:
        args += extra_args
    else:
        args += ["--session", session]
    if stdin_override is not None:
        stdin_text = stdin_override
    else:
        stdin_text = "\n".join(r.strip() for r in recipients.split(",") if r.strip())
    proc = subprocess.run(args, input=stdin_text, capture_output=True, text=True, env=env)
    return proc.returncode, proc.stdout, proc.stderr


def test_deny_no_token():
    rc, out, err = run(SESSION_A, "broker@example.com", sessions_dir=fresh_sessions_dir())
    assert rc == 1, "no token must deny (exit 1), got %s (%s)" % (rc, err)
    print("PASS test_deny_no_token")


def test_allow_valid_token():
    d = fresh_sessions_dir()
    path = mint(d, recipients=["broker@example.com"])
    rc, out, err = run(SESSION_A, "broker@example.com", sessions_dir=d)
    assert rc == 0, "a valid matching token must allow, got %s (%s)" % (rc, err)
    assert not os.path.exists(path), "single-use token must be consumed on ALLOW"
    print("PASS test_allow_valid_token")


def test_deny_wrong_session():
    d = fresh_sessions_dir()
    mint(d, session_id=SESSION_B, recipients=["broker@example.com"])
    rc, out, err = run(SESSION_A, "broker@example.com", sessions_dir=d)
    assert rc == 1, "a token minted for a different session must deny, got %s (%s)" % (rc, err)
    print("PASS test_deny_wrong_session")


def test_deny_recipient_not_named():
    d = fresh_sessions_dir()
    mint(d, recipients=["broker@example.com"])
    rc, out, err = run(SESSION_A, "lender@example.com", sessions_dir=d)
    assert rc == 1, "an un-named recipient must deny, got %s (%s)" % (rc, err)
    print("PASS test_deny_recipient_not_named")


def test_deny_extra_unnamed_recipient():
    """Token names broker only; caller asks to authorize broker AND lender together --
    must deny (matches the PreToolUse gate's 'no smuggling a second recipient' rule)."""
    d = fresh_sessions_dir()
    mint(d, recipients=["broker@example.com"])
    rc, out, err = run(SESSION_A, "broker@example.com,lender@example.com", sessions_dir=d)
    assert rc == 1, "an extra un-named recipient must deny the whole request, got %s (%s)" % (rc, err)
    print("PASS test_deny_extra_unnamed_recipient")


def test_allow_multiple_recipients_all_named():
    d = fresh_sessions_dir()
    mint(d, recipients=["broker@example.com", "lender@example.com"])
    rc, out, err = run(SESSION_A, "broker@example.com,lender@example.com", sessions_dir=d)
    assert rc == 0, "all-named recipients must allow, got %s (%s)" % (rc, err)
    print("PASS test_allow_multiple_recipients_all_named")


def test_deny_expired_token():
    d = fresh_sessions_dir()
    mint(d, recipients=["broker@example.com"], age_seconds=400)  # TTL is 300s
    rc, out, err = run(SESSION_A, "broker@example.com", sessions_dir=d)
    assert rc == 1, "an expired token must deny, got %s (%s)" % (rc, err)
    print("PASS test_deny_expired_token")


def test_deny_token_with_no_recipients_field():
    d = fresh_sessions_dir()
    mint(d, recipients=None)  # omits the recipients: line entirely
    rc, out, err = run(SESSION_A, "broker@example.com", sessions_dir=d)
    assert rc == 1, "a token with no recipients: field must deny, got %s (%s)" % (rc, err)
    print("PASS test_deny_token_with_no_recipients_field")


def test_single_use_consumption():
    d = fresh_sessions_dir()
    mint(d, recipients=["broker@example.com"])
    rc1, _, err1 = run(SESSION_A, "broker@example.com", sessions_dir=d)
    assert rc1 == 0, "first check must allow, got %s (%s)" % (rc1, err1)
    rc2, _, err2 = run(SESSION_A, "broker@example.com", sessions_dir=d)
    assert rc2 == 1, "second check on a consumed token must deny, got %s (%s)" % (rc2, err2)
    print("PASS test_single_use_consumption")


def test_usage_error_missing_session_arg():
    rc, out, err = run(None, None, extra_args=[], stdin_override="broker@example.com")
    assert rc == 3, "missing --session must be a usage error (exit 3), got %s (%s)" % (rc, err)
    print("PASS test_usage_error_missing_session_arg")


def test_usage_error_empty_recipients():
    d = fresh_sessions_dir()
    mint(d, recipients=["broker@example.com"])
    rc, out, err = run(SESSION_A, "", sessions_dir=d)
    assert rc == 3, "empty stdin must be a usage error (exit 3), got %s (%s)" % (rc, err)
    print("PASS test_usage_error_empty_recipients")


def test_recipient_with_double_quote_survives_stdin_intact():
    """The exact regression that motivated moving recipients off the CLI entirely:
    PowerShell's native-argument marshaling silently stripped an embedded double-quote
    from a --recipients value before python ever saw it, so the checked value could differ
    from what actually reached $Mail.To. Over stdin the byte is never argument-parsed."""
    d = fresh_sessions_dir()
    tricky = 'ev"il@example.com'
    mint(d, recipients=[tricky])
    rc, out, err = run(SESSION_A, None, sessions_dir=d, extra_args=["--session", SESSION_A],
                       stdin_override=tricky)
    assert rc == 0, "a token naming the exact quoted address must allow it, got %s (%s)" % (rc, err)
    assert tricky in err, "the exact quoted address must appear unmangled in the ALLOW log, got: %s" % err
    print("PASS test_recipient_with_double_quote_survives_stdin_intact")


def test_deny_case_insensitive_still_matches():
    """Recipient case must not defeat a legitimately-authorized match."""
    d = fresh_sessions_dir()
    mint(d, recipients=["Broker@Example.COM"])
    rc, out, err = run(SESSION_A, "broker@example.com", sessions_dir=d)
    assert rc == 0, "case-insensitive recipient match must allow, got %s (%s)" % (rc, err)
    print("PASS test_deny_case_insensitive_still_matches")


def _run_bytes(session, stdin_bytes, sessions_dir):
    env = dict(os.environ)
    env["ORA_OVERRIDE_SESSIONS_DIR"] = sessions_dir
    proc = subprocess.run([sys.executable, SCRIPT, "--session", session], input=stdin_bytes,
                          capture_output=True, env=env)
    return proc.returncode, proc.stderr.decode("utf-8", "replace")


def test_allow_survives_a_utf8_bom_on_stdin():
    """send-via-outlook.ps1 writes recipients through Process.StandardInput; on Windows PowerShell 5.1
    that writer uses [Console]::InputEncoding and, when it is UTF-8, emits a BOM first. The first
    recipient then arrived as BOM+address and never matched its token, so EVERY authorized external
    send was denied (review 2026-11-23, PR #492; the CI failure). A leading BOM must be ignored."""
    d = fresh_sessions_dir()
    path = mint(d, recipients=["broker@example.com"])
    rc, err = _run_bytes(SESSION_A, b"\xef\xbb\xbfbroker@example.com\r\n", d)
    assert rc == 0, "a BOM-prefixed recipient with a valid token must allow, got %s (%s)" % (rc, err)
    assert not os.path.exists(path), "single-use token must be consumed on ALLOW"
    print("PASS test_allow_survives_a_utf8_bom_on_stdin")


def test_deny_line_names_the_clean_recipient_after_a_bom():
    d = fresh_sessions_dir()
    rc, err = _run_bytes(SESSION_A, b"\xef\xbb\xbfbroker@example.com\n", d)
    assert rc == 1, "no token must still deny, got %s (%s)" % (rc, err)
    assert "naming recipient(s): broker@example.com" in err, "BOM leaked into the recipient: %r" % err
    print("PASS test_deny_line_names_the_clean_recipient_after_a_bom")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
    print("ALL CHECK-EXTERNAL-SEND TESTS PASS (%d)" % len(tests))
