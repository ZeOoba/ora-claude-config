"""Gate for TEST-ONLY environment seams read by hooks (security audit 2026-12-18, HIGH).

THE PROBLEM. Hooks let their tests redirect a protected path (the confidential roster, the
override-token store, the config root ...) through an env var. Before this module every such
seam was honoured unconditionally, so ONE persisted `setx CONFIDENTIAL_TERMS_FILE_OVERRIDE
<empty roster>` made every later session's confidentiality-guard fail OPEN, silently.

THE RULE. A path seam is honoured only when BOTH hold:
  1. Its name is NOT persisted: absent from the registry Environment keys (HKCU's
     Environment and Volatile Environment, and the machine's Session Manager key). A test sets its seam in the child process env only; a seam
     that is in the registry is the audit's attack, wherever its value points. A key that cannot
     be read counts as persisted.
  2. Its value is an absolute path that, after os.path.realpath (symlinks and junctions
     resolved), lies STRICTLY INSIDE tempfile.gettempdir(), where every hook test builds its
     fixtures (mkdtemp).
Anything else (unset, empty, relative, the temp root itself, a `..` or link escape, another
drive, a NUL byte) is ignored: the hook uses its production default, and one stderr line per
variable per process says so. A path-list seam is honoured only if it has at least one element
and EVERY element passes. A non-path seam (a number, a name) is honoured only when a companion
path seam of the same hook is honoured -- i.e. only inside a test that redirected that hook.

WHY NOT ALSO A "TEST-SHAPED NAME" RULE: a same-user attacker chooses the file name too, so a
name pattern adds no security, and it would force a rename across ~40 test files. The temp
anchor itself is protected instead: TEMP/TMP/TMPDIR are on env-persist-guard's list.

LAYERS. (1) env-persist-guard blocks persisting any name below; (2) this gate.

RESIDUAL, stated plainly: a seam that is set in the hook process's environment WITHOUT being in
the registry, and that points inside the temp dir, IS honoured, and then it fully redirects that
hook: ORA_OVERRIDE_SESSIONS_DIR moves the override-token store of every gate that uses it;
ORA_CONFIG_GUARD_ROOT, ORA_LINT_CONFIG_GUARD_ROOT, SHARED_CHECKOUT_REPOS and
WORKTREE_ISOLATION_SHARED_ROOTS replace the protected set. Hooks inherit the harness's
environment, not a shell command's, so this needs a harness started with the variable set: from a
launcher script; from a settings.json `env` block (config-write-guard protects the ~/.claude one,
NOT a project's own .claude/settings.json or settings.local.json); or while the value was
persisted, if the registry entry was deleted afterwards. Only two
seams are add-only and safe even then: the confidentiality roster override and
ORA_WORKBOOK_GUARD_NAME.

FAIL CLOSED. Callers import this with a fallback that returns None (seam ignored), never the
raw env value. Stdlib only. ASCII-only.
"""
import os
import sys
import tempfile

PROTECTED_PREFIXES = ("ORA_", "CONFIDENTIAL_", "EOS_")
TEMP_VARS = ("TEMP", "TMP", "TMPDIR")
# Not seams, but values a hook trusts from the environment; persisting them is blocked too.
# (PYTHONPATH/PYTHONHOME can shadow the modules hooks import; GIT_DIR redirects their git calls.)
TRUSTED_OS_VARS = ("COMPUTERNAME", "USERDNSDOMAIN", "PYTHONPATH", "PYTHONHOME", "GIT_DIR",
                   "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_HOST_SESSION_ID")

# Every TEST-ONLY seam a hook in hooks/ or hooks/lib/ reads (inventory 2026-12-18). Adding a
# seam: register it here AND read it through seam_path / seam_path_list / seam_value.
SEAM_NAMES = frozenset((
    # path seams
    "CONFIDENTIAL_TERMS_FILE_OVERRIDE",
    "ORA_OVERRIDE_SESSIONS_DIR",
    "ORA_CONFIG_GUARD_ROOT",
    "ORA_CHIP_CLAIMS_LOG",
    "ORA_LINT_CONFIG_GUARD_ROOT",
    "ORA_MCP_DELETE_ALLOWLIST",
    "ORA_MCP_DELETE_LOG",
    "ORA_MEMORY_INDEX",
    "ORA_RULES_MD",
    "ORA_ACTIVE_WORK_DIR",
    "ORA_FLEET_SESSIONS_DIR",
    "ORA_FLEET_STATE",
    "ORA_GUARD_TELEMETRY_PATH",
    "ORA_OBSIDIAN_OUT",
    "ORA_OBSIDIAN_SESSIONS",
    "EOS_SESSIONS_DIR",
    "EOS_CLAUDE_MD",
    "EOS_TELEMETRY_DIR",
    "COMMIT_PROVENANCE_SESSIONS_DIR",
    "COMMIT_HYGIENE_SESSIONS_DIR",
    "SHARED_CHECKOUT_SESSIONS_DIR",
    # path-list seams
    "ORA_SESSION_STORE_DIRS",
    "ORA_PIPEMASK_SETTINGS",
    "SHARED_CHECKOUT_REPOS",
    "WORKTREE_ISOLATION_SHARED_ROOTS",
    # non-path seams (honoured only beside an honoured companion path seam, or only-strengthen)
    "ORA_WORKBOOK_GUARD_NAME",
    "ORA_GUARD_TELEMETRY_MAX_BYTES",
    "SHARED_CHECKOUT_RECENT_WINDOW_S",
    "COMMIT_PROVENANCE_TTL_H",
    "CLAIM_RENEW_AFTER_MINUTES",
    # read outside hooks/*.py but set by hook tests; listed so env-persist-guard blocks them
    "NETLIFY_GUARD_DRY_RUN",
    "NGG_TEST_PATCHER",
    "NGG_TEST_GUARD",
    "FAKE_CATCHUP_SLEEP",
    "FAKE_CATCHUP_MARKER",
))

_WARNED = set()


def _warn(name, why):
    if name in _WARNED:
        return
    _WARNED.add(name)
    try:
        sys.stderr.write("WARNING (seam_gate): ignoring %s (%s) -- TEST-ONLY seam honoured only "
                         "under the temp dir; using the production default.\n" % (name, why))
    except Exception:  # noqa: BLE001 -- a closed stderr must not turn into a crash
        pass


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def under_temp(path):
    """True if `path` is absolute and lies strictly inside the temp dir after realpath."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        return False
    if not os.path.isabs(path):
        return False
    try:
        root = _norm(tempfile.gettempdir())
        p = _norm(path)
        if p == root:
            return False
        return os.path.commonpath([root, p]) == root
    except (ValueError, OSError, TypeError):
        return False


_ENV_KEYS = (("HKEY_CURRENT_USER", "Environment"),
             ("HKEY_LOCAL_MACHINE",
              r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"))
_VOLATILE = "Volatile Environment"
_PERSISTED = "it is a PERSISTENT user/machine variable; remove it"


def persisted(name):
    """True if `name` is a persistent user or machine env var (Windows registry), or if that
    cannot be established. Only called when the seam is set: a normal hook run pays nothing."""
    if os.name != "nt":
        return False
    try:
        import winreg
        for hive, sub in _ENV_KEYS:
            try:
                with winreg.OpenKey(getattr(winreg, hive), sub) as key:
                    winreg.QueryValueEx(key, name)
                    return True
            except FileNotFoundError:
                continue
        # Volatile Environment: lives until logoff; its per-session subkeys count as well
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _VOLATILE) as key:
                subs = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
        except FileNotFoundError:
            subs = []
        for sub in [_VOLATILE] + [_VOLATILE + "\\" + s for s in subs]:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as key:
                    winreg.QueryValueEx(key, name)
                    return True
            except FileNotFoundError:
                continue
    except Exception:  # noqa: BLE001 -- unknown counts as persisted (fail closed)
        return True
    return False


def seam_path(name, environ=None):
    """The env value of path seam `name` if it is not persisted and is under the temp dir,
    else None."""
    env = os.environ if environ is None else environ
    val = env.get(name)
    if val is None:
        return None
    if persisted(name):
        _warn(name, _PERSISTED)
        return None
    if under_temp(val):
        return val
    _warn(name, "not an absolute path inside the temp dir")
    return None


def seam_path_list(name, environ=None, sep=None):
    """The raw env value of path-list seam `name` if it has >= 1 element and every element is
    under the temp dir, else None. The caller parses the returned string as before."""
    env = os.environ if environ is None else environ
    val = env.get(name)
    if val is None:
        return None
    if persisted(name):
        _warn(name, _PERSISTED)
        return None
    parts = [p.strip() for p in val.split(sep or os.pathsep) if p.strip()]
    if parts and all(under_temp(p) for p in parts):
        return val
    _warn(name, "empty, or an element outside the temp dir")
    return None


def seam_value(name, companion, environ=None):
    """The raw env value of non-path seam `name`, honoured only when path seam `companion`
    is itself honoured (a test redirected this hook); else None."""
    env = os.environ if environ is None else environ
    val = env.get(name)
    if val is None:
        return None
    if persisted(name):
        _warn(name, _PERSISTED)
        return None
    if seam_path(companion, env) is not None:
        return val
    _warn(name, "its companion seam %s is not set under the temp dir" % companion)
    return None
