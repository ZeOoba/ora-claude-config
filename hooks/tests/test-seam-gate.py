"""Standalone test for hooks/lib/seam_gate.py.

WHAT IT ENFORCES (security audit 2026-12-18, HIGH): a TEST-ONLY env seam is honoured only
when its value resolves under the temp dir (where every hook test puts its fixtures). Any
other value -- a persisted `setx` pointing at an attacker file, a relative path, an empty
string, a list with one non-temp element -- is IGNORED with a one-line stderr warning, so
the hook falls back to its production default.

Run: python hooks/tests/test-seam-gate.py
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import io
import os
import sys
import tempfile

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HOOKS, "lib"))
import seam_gate as ts  # noqa: E402

FAILS = []
PASSES = [0]


def eq(name, got, want):
    if got != want:
        FAILS.append("%s: got %r want %r" % (name, got, want))
    else:
        PASSES[0] += 1


def capture(fn, *a, **k):
    old = sys.stderr
    sys.stderr = io.StringIO()
    try:
        ts._WARNED.clear()
        return fn(*a, **k), sys.stderr.getvalue()
    finally:
        sys.stderr = old


def main():
    tmp = tempfile.mkdtemp(prefix="seam-test-")
    inside = os.path.join(tmp, "roster.json")
    nested_missing = os.path.join(tmp, "a", "b", "missing.json")
    home_path = os.path.join(os.path.expanduser("~"), ".claude", "hooks", "x.json")
    temp_root = tempfile.gettempdir()

    # --- seam_path -------------------------------------------------------------------
    got, err = capture(ts.seam_path, "CONFIDENTIAL_TERMS_FILE_OVERRIDE", {})
    eq("unset -> None", got, None)
    eq("unset -> silent", err, "")
    got, err = capture(ts.seam_path, "X_SEAM", {"X_SEAM": inside})
    eq("under temp -> honoured", got, inside)
    eq("under temp -> silent", err, "")
    eq("missing file under temp honoured", ts.seam_path("X_SEAM", {"X_SEAM": nested_missing}),
       nested_missing)
    got, err = capture(ts.seam_path, "X_SEAM", {"X_SEAM": home_path})
    eq("outside temp -> None", got, None)
    eq("outside temp warns once, names the var", ("X_SEAM" in err and err.count("\n") == 1), True)
    eq("relative -> None", ts.seam_path("X_SEAM", {"X_SEAM": "roster.json"}), None)
    eq("empty -> None", ts.seam_path("X_SEAM", {"X_SEAM": ""}), None)
    eq("whitespace -> None", ts.seam_path("X_SEAM", {"X_SEAM": "   "}), None)
    eq("temp root itself -> None", ts.seam_path("X_SEAM", {"X_SEAM": temp_root}), None)
    eq("dotdot escape -> None", ts.seam_path(
        "X_SEAM", {"X_SEAM": os.path.join(tmp, "..", "..", "evil.json")}), None)
    eq("prefix trick (Temp2) -> None", ts.seam_path(
        "X_SEAM", {"X_SEAM": temp_root.rstrip("\\/") + "2" + os.sep + "x.json"}), None)
    eq("other drive -> None", ts.seam_path(
        "X_SEAM", {"X_SEAM": ("Q:\\x\\y.json" if os.name == "nt" else "/nonexistent-root/x")}), None)
    eq("NUL byte -> None", ts.seam_path("X_SEAM", {"X_SEAM": tmp + "\x00.json"}), None)
    if os.name == "nt":
        eq("case-insensitive temp match", ts.seam_path(
            "X_SEAM", {"X_SEAM": inside.upper()}), inside.upper())
        eq("forward slashes ok", ts.seam_path(
            "X_SEAM", {"X_SEAM": inside.replace("\\", "/")}), inside.replace("\\", "/"))
    # a symlink/junction inside temp that points OUT of temp is rejected (realpath)
    link = os.path.join(tmp, "link")
    target = os.path.join(os.path.expanduser("~"))
    made = False
    try:
        os.symlink(target, link, target_is_directory=True)
        made = True
    except (OSError, NotImplementedError, AttributeError):
        if os.name == "nt":
            import subprocess
            r = subprocess.run(["cmd", "/c", "mklink", "/J", link, target], capture_output=True)
            made = r.returncode == 0
    if made:
        eq("link out of temp -> None", ts.seam_path(
            "X_SEAM", {"X_SEAM": os.path.join(link, "x.json")}), None)
    else:
        print("note: could not create a link; link-escape case skipped")

    # default environ is os.environ
    os.environ["X_SEAM_DEFAULT"] = inside
    try:
        eq("default environ", ts.seam_path("X_SEAM_DEFAULT"), inside)
    finally:
        del os.environ["X_SEAM_DEFAULT"]

    # --- seam_path_list --------------------------------------------------------------
    a = os.path.join(tmp, "r1")
    b = os.path.join(tmp, "r2")
    eq("list all under temp", ts.seam_path_list("L", {"L": a + os.pathsep + b}), a + os.pathsep + b)
    eq("list one outside -> None", ts.seam_path_list("L", {"L": a + os.pathsep + home_path}), None)
    eq("list empty -> None", ts.seam_path_list("L", {"L": ""}), None)
    eq("list only separators -> None", ts.seam_path_list("L", {"L": os.pathsep + os.pathsep}), None)
    eq("list custom sep", ts.seam_path_list("L", {"L": a + "," + b}, sep=","), a + "," + b)
    eq("list custom sep, one outside", ts.seam_path_list("L", {"L": a + "," + home_path}, sep=","), None)

    # --- seam_value (non-path, gated on a companion path seam) ------------------------
    env = {"N": "200", "P": inside}
    eq("value with honoured companion", ts.seam_value("N", "P", env), "200")
    eq("value without companion -> None", ts.seam_value("N", "P", {"N": "200"}), None)
    eq("value with rejected companion -> None",
       ts.seam_value("N", "P", {"N": "200", "P": home_path}), None)
    eq("value unset", ts.seam_value("N", "P", {"P": inside}), None)

    # --- persisted names are never honoured, wherever the value points (review C7) ---------
    real = ts.persisted
    try:
        ts.persisted = lambda name: name in ("P", "N2")
        got, err = capture(ts.seam_path, "P", {"P": inside})
        eq("persisted path seam under temp -> None", got, None)
        eq("persisted is announced", "PERSISTENT" in err, True)
        eq("persisted list seam -> None", ts.seam_path_list("P", {"P": inside}), None)
        eq("persisted value seam -> None",
           ts.seam_value("N2", "OK", {"N2": "1", "OK": inside}), None)
        eq("persisted companion -> None", ts.seam_value("N", "P", env), None)
        eq("not persisted -> honoured", ts.seam_path("OK", {"OK": inside}), inside)
    finally:
        ts.persisted = real
    eq("unknown name is not persisted", ts.persisted("ORA_NO_SUCH_SEAM_%d" % os.getpid()), False)
    if os.name == "nt":
        # read-only check against a name Windows itself persists for the user or the machine
        eq("a real persisted name is detected", ts.persisted("TEMP"), True)
        import winreg
        real_query = winreg.QueryValueEx
        real_key = winreg.OpenKey
        try:
            # a value that lives only under HKCU\Volatile Environment counts as persisted
            last = []
            winreg.OpenKey = lambda hive, sub, *a: (last.append(sub), real_key(hive, sub, *a))[1]

            def only_volatile(key, name):
                if last[-1] == "Volatile Environment":
                    return ("x", 1)
                raise FileNotFoundError()
            winreg.QueryValueEx = only_volatile
            eq("volatile environment counts as persisted", ts.persisted("ANY"), True)
        finally:
            winreg.QueryValueEx, winreg.OpenKey = real_query, real_key
        real_open = winreg.OpenKey
        try:
            def denied(*a, **k):
                raise PermissionError("denied")
            winreg.OpenKey = denied
            eq("unreadable registry counts as persisted", ts.persisted("ANY"), True)
        finally:
            winreg.OpenKey = real_open

    # --- registry -----------------------------------------------------------------------
    for n in ("CONFIDENTIAL_TERMS_FILE_OVERRIDE", "ORA_OVERRIDE_SESSIONS_DIR", "ORA_CONFIG_GUARD_ROOT",
              "ORA_SESSION_STORE_DIRS", "EOS_SESSIONS_DIR", "SHARED_CHECKOUT_REPOS",
              "WORKTREE_ISOLATION_SHARED_ROOTS", "ORA_WORKBOOK_GUARD_NAME"):
        eq("registered " + n, n in ts.SEAM_NAMES, True)
    # the daily canary's tripwire must watch every registered seam, and exercise env-persist-guard
    spec = importlib.util.spec_from_file_location(
        "guard_canary", os.path.join(HOOKS, "guard-canary.py"))
    canary = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(canary)
    eq("canary tripwire covers every seam", sorted(set(ts.SEAM_NAMES) - set(canary.SEAM_NAMES)), [])
    cases = {c["id"]: c for c in canary._case_table()}
    for cid, expect in (("bash-env-persist", "block"), ("bash-env-unrelated", "pass"),
                        ("shell-env-persist", "block"), ("shell-env-unrelated", "pass")):
        eq("canary case " + cid, cases.get(cid, {}).get("expect"), expect)
    eq("TEMP vars", set(ts.TEMP_VARS), {"TEMP", "TMP", "TMPDIR"})
    eq("prefixes", set(ts.PROTECTED_PREFIXES) >= {"ORA_", "CONFIDENTIAL_", "EOS_"}, True)

    print("%d passed, %d failed" % (PASSES[0], len(FAILS)))
    for f in FAILS:
        print("FAIL:", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
