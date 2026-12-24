#!/usr/bin/env python3
"""Tests for git-prepush-confidential-scan.py (pure functions only, synthetic terms).

The scanner is the 2026-06-11 incident lesson made executable: a pre-push gate must
scan the FULL HISTORY being pushed (git log -p over each pushed range), not the tree.
Run: python test-git-prepush-scan.py   (exit 0 = all pass)
"""
import atexit
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
import gitfixture  # noqa: E402  (shared repo fixture -- open-items-tracker.md#OI-061)

# This test spins up its own throwaway git repos in temp dirs. When invoked as part of
# the real pre-push hook chain, git sets GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE (etc.) in
# this process's environment so IT can operate on the outer repo -- but those same vars
# leak into every subprocess git call below and silently redirect them at the outer repo
# instead of the temp one, breaking `git -C <tempdir> add/commit` with pathspec/128 errors.
_GIT_LEAK_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                   "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX")
for _v in _GIT_LEAK_VARS:
    os.environ.pop(_v, None)


def _clean_env():
    """A fresh env dict with the leak vars stripped, built PER CALL rather than relying
    on the one-time os.environ mutation above -- so a git call stays hermetic even if
    something re-populates one of these vars in this process later."""
    env = dict(os.environ)
    for _v in _GIT_LEAK_VARS:
        env.pop(_v, None)
    return env


def _unique_branch_name(prefix="wt-branch"):
    """A hardcoded branch name is a real repo-level collision risk: `git worktree add -b
    <name>` registers the branch + worktree admin entry in the repo's SHARED common dir,
    not scoped to the throwaway tempdir. If GIT_DIR/GIT_COMMON_DIR ever leaks into this
    process, the branch lands in the shared real repo and PERSISTS there across runs --
    live-verified 2026-07-25: a leaked run left a real `wt-branch` ref sitting in
    ~/.claude's own .git for hours, colliding with later unrelated test runs. A unique
    suffix per call means even a leaked run can never collide with another."""
    return "%s-%s" % (prefix, uuid.uuid4().hex[:12])


# --- Whole-directory-pair template cache (2026-08-12) ------------------------------
# This file measured at 179 git spawns / 189 total (94% of wall time), the worst
# offender not already covered by shared lib/gitfixture.py, because it hand-rolls
# (bare-origin, local-clone) repo PAIRS and rebuilds each from scratch on every use.
# Two of the three such shapes are genuinely REPEATED with the same content -- the ones
# templated here: _mk_bare_origin_with_seed's origin (x3 via _mk_repo) and
# _mk_repo_with_history's pair (x5, the single biggest cost -- ~50 of the 179 spawns).
# _mk_origin_and_clone_state's pair is called only twice, once per trunk_name ("main",
# "master") -- two DIFFERENT cache keys, never a repeat -- so it is deliberately left
# hand-rolled; caching it would add indirection for zero measured savings.
#
# gitfixture.py's public API (blank_repo/repo_with_commit) only templates a SINGLE
# repo, not an origin+local PAIR with the local already fetched from the origin -- so
# this is a locally-scoped extension of the same technique (build once, `shutil.
# copytree` per call), not a change to the shared module. Kept local deliberately:
# gitfixture is depended on by 13+ files, and this shape is specific to a scanner test
# that needs a REACHABLE-history origin, not a general-purpose fixture.
#
# SAFETY ARGUMENT for why copying the pair together is correct despite `origin`'s
# absolute path going stale after the copy (a fresh local repo's .git/config still
# names the OLD origin.git location): every call site using this cache fetches from
# origin during INITIAL SETUP ONLY, then works purely against already-fetched refs
# (refs/remotes/origin/main, local objects) for the rest of that test case -- verified
# by reading every call site AND git-prepush-confidential-scan.py's own baseline-
# resolution code before writing this cache, not assumed. If a future test needs to
# push/fetch AGAIN after setup, it must NOT use this cache; build fresh instead.
_PAIR_TEMPLATES = {}


def _build_pair_template(key, builder):
    """Build directory-pair shape `key` once via `builder(root) -> None` (writes into
    a fresh `root`), cache the resulting root, return it. `builder` does the real git
    spawns; every LATER call for the same key costs zero spawns."""
    root = _PAIR_TEMPLATES.get(key)
    if root is not None:
        return root
    root = tempfile.mkdtemp(prefix="pps-tpl-")
    builder(root)
    _PAIR_TEMPLATES[key] = root
    return root


def _clone_pair(key, builder):
    """Materialise a fresh, independent copy of directory-pair shape `key` (building
    the template on first use) and return its root. Every file under the template is
    duplicated -- the caller owns a real, mutable directory tree, indistinguishable
    from one built fresh, at zero subprocess cost after the first call."""
    template = _build_pair_template(key, builder)
    dest = tempfile.mkdtemp(prefix="pps-repo-")
    shutil.copytree(template, dest, dirs_exist_ok=True)  # matches gitfixture._clone_template
    return dest


HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "pps", os.path.join(HOOKS, "git-prepush-confidential-scan.py"))
pps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pps)

results = []


def expect(label, cond, detail=""):
    results.append((bool(cond), label))
    if not cond:
        print("  FAIL: %s %s" % (label, detail))


# END-TO-END cases spawn the real git-prepush-confidential-scan.py, which reads
# confidential-terms.json from its OWN directory (TERMS_FILE = HOOK_DIR/...) and fails CLOSED
# when it is unreadable. They used to run the script in place, against the LIVE gitignored
# roster, so in a clean CI checkout (no roster, by design -- PR #423) all of them SKIPPED and
# CI went green with the Invariant 3 e2e path unverified (audit 2026-11-23 #9,
# prepush-scan-e2e-skipped-ci). They now run a byte-identical COPY of the script (plus lib/)
# from a temp hooks directory holding a SYNTHETIC roster -- no override seam is added to the
# production gate (an env/path override on a confidentiality gate would itself be a bypass).
# The default synthetic roster mirrors today's live state: one deal, inactive. Never a real
# deal term here.
SYNTH_ROSTER_INACTIVE = {
    "_comment": "synthetic test roster -- never real deal data",
    "synthetic_deal": {"active": False, "always": ["zephyr corp"]},
}
SYNTH_ROSTER_ACTIVE = {
    "_comment": "synthetic test roster -- never real deal data",
    "synthetic_deal": {"active": True, "always": ["zephyr corp"]},
}
_e2e_dirs = []


def _cleanup_e2e_dirs():
    for _d in _e2e_dirs:
        shutil.rmtree(_d, ignore_errors=True)


atexit.register(_cleanup_e2e_dirs)  # also on an exception or sys.exit mid-run


def _build_e2e_hooks(roster):
    """A temp hooks dir: a copy of the real scan script and lib/, plus `roster` as
    confidential-terms.json beside it -- exactly where the script's TERMS_FILE resolves."""
    d = tempfile.mkdtemp(prefix="prepush-e2e-hooks-")
    _e2e_dirs.append(d)
    shutil.copy2(os.path.join(HOOKS, "git-prepush-confidential-scan.py"), d)
    shutil.copytree(os.path.join(HOOKS, "lib"), os.path.join(d, "lib"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    with open(os.path.join(d, "confidential-terms.json"), "w", encoding="utf-8") as fh:
        json.dump(roster, fh)
    return d


E2E_HOOKS = _build_e2e_hooks(SYNTH_ROSTER_INACTIVE)
E2E_HOOKS_ACTIVE = _build_e2e_hooks(SYNTH_ROSTER_ACTIVE)
LIVE_ROSTER = True  # the e2e roster is synthetic now, so it is always readable
gate_skipped = []


def expect_gate(label, cond, detail=""):
    """expect() for an end-to-end assertion (kept as a seam; never skips now -- see above)."""
    if not LIVE_ROSTER:
        gate_skipped.append(label)
        return
    expect(label, cond, detail)


ZERO = "0" * 40
SHA_A = "a" * 40
SHA_B = "b" * 40
TERMS = ["zephyr corp", "9999 example ave"]  # synthetic — never real deal terms here

# --- parse_pushrefs ---------------------------------------------------------------
_LINE = "refs/heads/main %s refs/heads/main %s" % (SHA_A, SHA_B)
refs = pps.parse_pushrefs(_LINE + "\n\n")
expect("parse: one valid line", refs == [("refs/heads/main", SHA_A, "refs/heads/main", SHA_B)])
expect("parse: empty input", pps.parse_pushrefs("") == [])
expect("parse: CRLF from a text-mode caller", pps.parse_pushrefs(_LINE + "\r\n") == pps.parse_pushrefs(_LINE + "\n"))
# git writes the SOURCE EXPRESSION as the first field, so it may hold spaces.
refs = pps.parse_pushrefs("HEAD^{/two  words here} %s refs/heads/x %s\n" % (SHA_A, SHA_B))
expect("parse: first field may hold spaces", refs == [("HEAD^{/two  words here}", SHA_A, "refs/heads/x", SHA_B)])
# A Unicode line separator is legal inside a ref name; only LF ends a ref line.
refs = pps.parse_pushrefs("refs/heads/a %s refs/heads/a\u2028b %s\n" % (SHA_A, SHA_B))
expect("parse: only LF splits lines", len(refs) == 1 and refs[0][2] == "refs/heads/a\u2028b")


def _parse_rejects(text):
    try:
        pps.parse_pushrefs(text)
    except pps.PushRefError:
        return True
    return False


for _label, _bad in (("free text", "not a ref line"), ("whitespace only", "   "),
                     ("three fields", "refs/heads/a %s %s" % (SHA_A, SHA_B)),
                     ("empty first field", " %s refs/heads/a %s" % (SHA_A, SHA_B)),
                     ("short sha", "refs/heads/a abc123 refs/heads/a %s" % SHA_B),
                     ("two trailing CRs", _LINE + "\r\r"),("trailing space", _LINE + " ")):
    expect("parse: %s -> rejected, alone" % _label, _parse_rejects(_bad + "\n"))
    expect("parse: %s -> rejected beside a good line" % _label, _parse_rejects(_LINE + "\n" + _bad + "\n"))

# --- rev_range ----------------------------------------------------------------------
# 2026-07-25 false-positive fix: a brand-new remote ref (remote_sha all-zero) must be
# bounded to baseline..local_sha -- NOT local_sha alone, which made `git log -p` dump the
# entire history reachable from local_sha and re-flag commits already public on
# origin/main on every first push of any new branch (repro: a6f0689).
expect("range: existing remote -> delta range (unchanged, baseline irrelevant)",
       pps.rev_range(SHA_A, SHA_B, "origin/main") == "%s..%s" % (SHA_B, SHA_A))
expect("range: new remote ref + resolvable baseline -> bounded to baseline..local",
       pps.rev_range(SHA_A, ZERO, "origin/main") == "origin/main..%s" % SHA_A)
expect("range: new remote ref + NO resolvable baseline -> None (fail-closed signal, "
       "not a silent full-history rescan)",
       pps.rev_range(SHA_A, ZERO, None) is None)

# --- _resolve_default_baseline -------------------------------------------------------
def _git(*args, cwd, check=True):
    return subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, check=check)


def _mk_origin_and_clone_state(trunk_name):
    """A local repo with an `origin` remote (a real bare repo) that has fetched a
    `trunk_name` branch -- mirrors a real clone/fetch. Returns (local_dir, origin_dir).

    DELIBERATELY NOT templated via _clone_pair, unlike the two shapes below: this is
    called exactly twice, once each for "main" and "master" -- two DIFFERENT cache
    keys, so a template cache would build fresh both times and save nothing while
    adding indirection to a security-gate test file for no measured benefit. Left as
    the plain hand-rolled form on purpose."""
    root = tempfile.mkdtemp()
    origin_dir = os.path.join(root, "origin.git")
    local_dir = os.path.join(root, "local")
    subprocess.run(["git", "init", "-q", "--bare", origin_dir], check=True)
    subprocess.run(["git", "init", "-q", local_dir], check=True)
    _git("config", "user.email", "t@example.invalid", cwd=local_dir)
    _git("config", "user.name", "t", cwd=local_dir)
    with open(os.path.join(local_dir, "f.txt"), "w", encoding="utf-8") as f:
        f.write("seed\n")
    _git("add", "-A", cwd=local_dir)
    _git("commit", "-q", "-m", "seed", cwd=local_dir)
    _git("branch", "-M", trunk_name, cwd=local_dir)
    _git("remote", "add", "origin", origin_dir, cwd=local_dir)
    _git("push", "-q", "origin", trunk_name, cwd=local_dir)
    _git("fetch", "-q", "origin", cwd=local_dir)
    return local_dir, origin_dir


_local, _origin = _mk_origin_and_clone_state("main")
try:
    expect("_resolve_default_baseline: falls back to origin/main when the HEAD symref "
           "was never set (a plain `git fetch` doesn't set it) -- fully-qualified, "
           "never the shadowable short name",
           pps._resolve_default_baseline(_local) == "refs/remotes/origin/main")
    _git("remote", "set-head", "origin", "main", cwd=_local)
    expect("_resolve_default_baseline: prefers the tracked origin/HEAD symref once set",
           pps._resolve_default_baseline(_local) == "refs/remotes/origin/main")
finally:
    shutil.rmtree(os.path.dirname(_local), ignore_errors=True)

_local2, _origin2 = _mk_origin_and_clone_state("master")
try:
    expect("_resolve_default_baseline: falls back to origin/master when origin/main "
           "doesn't exist",
           pps._resolve_default_baseline(_local2) == "refs/remotes/origin/master")
finally:
    shutil.rmtree(os.path.dirname(_local2), ignore_errors=True)

with tempfile.TemporaryDirectory() as td:
    subprocess.run(["git", "init", "-q", td], check=True)
    expect("_resolve_default_baseline: no `origin` remote at all -> None "
           "(fail-closed signal)",
           pps._resolve_default_baseline(td) is None)

with tempfile.TemporaryDirectory() as td:
    expect("_resolve_default_baseline: not a git repo at all -> None",
           pps._resolve_default_baseline(td) is None)

# --- scan_text --------------------------------------------------------------------
expect("scan: clean text", pps.scan_text("quarterly portfolio summary", TERMS) == [])
expect("scan: hit, case-insensitive", pps.scan_text("re: ZePHyR CoRp teaser", TERMS) == [0])
expect("scan: multiple hits, indices not strings",
       pps.scan_text("zephyr corp at 9999 example ave", TERMS) == [0, 1])
expect("scan: term never echoed", all(
    t not in repr(pps.scan_text("zephyr corp", TERMS)) for t in TERMS))

# --- load_terms shape -------------------------------------------------------------
expect("load_terms: returns list or None (fail-closed contract)",
       pps.load_terms() is None or isinstance(pps.load_terms(), list))

# --- load_terms(): linked-worktree fallback to the main checkout's terms file -----
# 2026-07-12 incident: hooks/confidential-terms.json is gitignored, so `git worktree
# add` never materializes it in a fresh linked worktree -- load_terms() must fall
# back to the MAIN worktree's copy (resolved via `git rev-parse --git-common-dir`,
# which always points at the shared .git dir regardless of which worktree asks).
with tempfile.TemporaryDirectory() as td:
    main_repo = os.path.join(td, "main-repo")
    os.makedirs(os.path.join(main_repo, "hooks"))
    subprocess.run(["git", "init", "-q", main_repo], check=True, env=_clean_env())
    subprocess.run(["git", "-C", main_repo, "config", "user.email", "t@example.com"],
                    check=True, env=_clean_env())
    subprocess.run(["git", "-C", main_repo, "config", "user.name", "t"], check=True, env=_clean_env())
    with open(os.path.join(main_repo, "README.md"), "w") as f:
        f.write("seed\n")
    # A tracked file under hooks/ so the directory itself is materialized into a
    # linked worktree's checkout -- mirrors the real repo, where hooks/ holds many
    # tracked files and only confidential-terms.json is gitignored out of it.
    with open(os.path.join(main_repo, "hooks", "placeholder.py"), "w") as f:
        f.write("# tracked placeholder\n")
    subprocess.run(["git", "-C", main_repo, "add", "README.md", "hooks/placeholder.py"],
                    check=True, env=_clean_env())
    subprocess.run(["git", "-C", main_repo, "commit", "-q", "-m", "seed"], check=True, env=_clean_env())

    # Never committed -- mirrors the real file being gitignored (present in the
    # main checkout's working tree, absent from anything `git worktree add` creates).
    terms_path = os.path.join(main_repo, "hooks", "confidential-terms.json")
    with open(terms_path, "w", encoding="utf-8") as f:
        json.dump({"synthetic_deal": {"active": True, "always": ["zephyr corp"]}}, f)

    linked_wt = os.path.join(td, "linked-wt")
    subprocess.run(["git", "-C", main_repo, "worktree", "add", linked_wt, "-b", _unique_branch_name()],
                    check=True, capture_output=True, env=_clean_env())

    expect("setup: linked worktree genuinely lacks a local terms file (proves the repro)",
           not os.path.isfile(os.path.join(linked_wt, "hooks", "confidential-terms.json")))

    saved_hook_dir, saved_terms_file = pps.HOOK_DIR, pps.TERMS_FILE

    def _point_at(worktree):
        pps.HOOK_DIR = os.path.join(worktree, "hooks")
        pps.TERMS_FILE = os.path.join(pps.HOOK_DIR, "confidential-terms.json")

    try:
        _point_at(linked_wt)
        expect("load_terms: falls back to main worktree's terms file",
               pps.load_terms() == ["zephyr corp"])

        # Local copy present but malformed must ALSO fall back, not just an absent one.
        local_terms = os.path.join(linked_wt, "hooks", "confidential-terms.json")
        with open(local_terms, "w", encoding="utf-8") as f:
            f.write("{not valid json")
        _point_at(linked_wt)
        expect("load_terms: falls back on a corrupt local file, not just a missing one",
               pps.load_terms() == ["zephyr corp"])
        os.remove(local_terms)

        # Truly missing everywhere (main copy removed too) must still fail closed.
        os.remove(terms_path)
        _point_at(linked_wt)
        expect("load_terms: missing everywhere -> None (fail-closed preserved)",
               pps.load_terms() is None)
    finally:
        pps.HOOK_DIR, pps.TERMS_FILE = saved_hook_dir, saved_terms_file

# --- load_terms(): no git repo at all (git rev-parse fails) -> still fail-closed --
# Covers _git_common_dir's own failure path (not a repo / git unavailable), distinct
# from the "resolves fine but file absent" case above.
with tempfile.TemporaryDirectory() as td:
    orphan_hooks = os.path.join(td, "not-a-repo", "hooks")
    os.makedirs(orphan_hooks)
    saved_hook_dir, saved_terms_file = pps.HOOK_DIR, pps.TERMS_FILE
    pps.HOOK_DIR = orphan_hooks
    pps.TERMS_FILE = os.path.join(orphan_hooks, "confidential-terms.json")
    try:
        expect("load_terms: HOOK_DIR outside any git repo -> None (fail-closed preserved)",
               pps.load_terms() is None)
    finally:
        pps.HOOK_DIR, pps.TERMS_FILE = saved_hook_dir, saved_terms_file

# --- credential scan (Gabriel ruling, 2026-07-24) ----------------------------------
# The gate previously carried ZERO credential patterns: it blocked confidential deal terms
# only, so nothing stopped an API key reaching ZeOoba/ora-claude-config.
expect("credential module is wired in", pps._sp is not None)

LEAK_DIFF = ("diff --git a/memory/notes.md b/memory/notes.md\n"
             "+++ b/memory/notes.md\n"
             "+the key is sk-ant-api03-" + "z" * 20 + "\n")
FIXTURE_DIFF = ("diff --git a/maintenance/test-scrub-before-optin.py "
                "b/maintenance/test-scrub-before-optin.py\n"
                "+++ b/maintenance/test-scrub-before-optin.py\n"
                "+    (\"AWS\", \"AKIAIOSFODNN7EXAMPLE\"),\n")

expect("a real credential in the pushed history is detected",
       [p for p, _ in pps._sp.scan_diff(LEAK_DIFF)] == ["memory/notes.md"],
       pps._sp.scan_diff(LEAK_DIFF))
expect("the scanner's OWN test fixture does not trip the gate (else every push blocks)",
       pps._sp.scan_diff(FIXTURE_DIFF) == [], pps._sp.scan_diff(FIXTURE_DIFF))

# BEHAVIOURAL REGRESSION GUARD -- the one that matters most, and it must be behavioural:
# main() used to `return 0` immediately when no deal was active, which is the state TODAY,
# so a credential scan placed after that early exit would have been DEAD ON ARRIVAL. Prove
# the gate actually blocks against a real repo rather than asserting on source text.
def _run_gate_on(repo, stdin_text, hooks_dir=None):
    return subprocess.run(
        [sys.executable, os.path.join(hooks_dir or E2E_HOOKS, "git-prepush-confidential-scan.py"),
         "origin", "https://example.invalid/x.git"],
        input=stdin_text, capture_output=True, text=True, cwd=repo)


def _mk_bare_origin_with_seed():
    """A bare repo with one commit on `main`, unrelated to anything a caller later
    commits -- used as an `origin` remote so the fixed gate's default-branch baseline
    resolves (mirrors a real clone having fetched), the same way it always must for a
    genuine push. Callers built on top of this share no history with it, so their
    own commits have no merge-base with origin/main -- the orphan-branch case -- and
    are scanned in FULL, preserving this file's original "one commit, fully scanned"
    fixture semantics under the new bounded-range logic.

    TEMPLATED (2026-08-12): the seed content is fixed, so origin.git is byte-identical
    on every call -- 3 callers via _mk_repo. The scratch "seed" working tree that
    builds it is discarded immediately after the push (never returned, never reused),
    so it lives OUTSIDE the cached template and is not copied on later calls."""
    def _build(root):
        origin_dir = os.path.join(root, "origin.git")
        seed = tempfile.mkdtemp(prefix="pps-seed-scratch-")
        try:
            subprocess.run(["git", "init", "-q", "--bare", origin_dir], check=True)
            subprocess.run(["git", "init", "-q", seed], check=True)
            _git("config", "user.email", "t@example.invalid", cwd=seed)
            _git("config", "user.name", "t", cwd=seed)
            with open(os.path.join(seed, "SEED.md"), "w", encoding="utf-8") as f:
                f.write("unrelated origin seed\n")
            _git("add", "-A", cwd=seed)
            _git("commit", "-q", "-m", "seed", cwd=seed)
            _git("branch", "-M", "main", cwd=seed)
            _git("remote", "add", "origin", origin_dir, cwd=seed)
            _git("push", "-q", "origin", "main", cwd=seed)
        finally:
            shutil.rmtree(seed, ignore_errors=True)

    root = _clone_pair(("bare_origin_with_seed",), _build)
    return os.path.join(root, "origin.git")


def _mk_repo(filename, content):
    origin_dir = _mk_bare_origin_with_seed()
    # The local half's init+config is a fixed shape (same identity every call) --
    # gitfixture already templates exactly this, so use it directly rather than
    # duplicating the technique. remote add + fetch stay live: they need this call's
    # actual origin_dir path and genuinely talk to it, so they cannot be cached.
    repo = gitfixture.blank_repo(prefix="pps-repo-", identity=("t@example.invalid", "t"))
    for cmd in (["git", "-C", repo, "remote", "add", "origin", origin_dir],
                ["git", "-C", repo, "fetch", "-q", "origin"]):
        subprocess.run(cmd, capture_output=True)
    with open(os.path.join(repo, filename), "w", encoding="utf-8") as fh:
        fh.write(content)
    subprocess.run(["git", "add", "-A"], cwd=repo, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "x"], cwd=repo, capture_output=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo,
                         capture_output=True, text=True).stdout.strip()
    return repo, "refs/heads/main %s refs/heads/main %s\n" % (sha, ZERO)


# Real credential, no active deal terms -> MUST block (the dead-on-arrival case).
repo, stdin_text = _mk_repo("notes.md", "the key is sk-ant-api03-" + "z" * 20 + "\n")
r = _run_gate_on(repo, stdin_text)
expect_gate("credential blocks the push even with NO active deal terms", r.returncode == 1,
       "exit=%s err=%s" % (r.returncode, r.stderr[:200]))
expect_gate("the block message names the file", "notes.md" in r.stderr, r.stderr[:200])
expect_gate("the block message never echoes the value", "sk-ant-api03" not in r.stderr,
       r.stderr[:200])

# Clean repo -> allow.
repo2, stdin2 = _mk_repo("notes.md", "DSCR 1.25x, LTV 40%, nothing secret here\n")
r2 = _run_gate_on(repo2, stdin2)
expect_gate("a clean push is still allowed", r2.returncode == 0,
       "exit=%s err=%s" % (r2.returncode, r2.stderr[:200]))

# A test fixture carrying fake keys -> allow (else every push blocks forever).
repo3, stdin3 = _mk_repo("test-thing.py", '("AWS", "AKIAIOSFODNN7EXAMPLE")\n')
r3 = _run_gate_on(repo3, stdin3)
expect_gate("a test fixture with fake keys does NOT block the push", r3.returncode == 0,
       "exit=%s err=%s" % (r3.returncode, r3.stderr[:200]))

# Deal-term path, end to end (audit 2026-11-23 #9: never exercised in CI before). The same text
# blocks under an ACTIVE synthetic deal and passes under the inactive one; the term is never echoed.
repo4, stdin4 = _mk_repo("memo.md", "Call with Zephyr Corp about the offer.\n")
r4 = _run_gate_on(repo4, stdin4, E2E_HOOKS_ACTIVE)
expect("e2e: an ACTIVE deal term in the pushed text blocks the push", r4.returncode == 1,
       "exit=%s err=%s" % (r4.returncode, r4.stderr[:200]))
# A deal-term block reports term INDICES and the range, by design (never the term, nor a file
# listing that could hint at it).
expect("e2e: the block is a confidential-term block", "confidential term" in r4.stderr, r4.stderr[:200])
expect("e2e: the block never echoes the deal term", "zephyr" not in r4.stderr.lower(), r4.stderr[:200])
r5 = _run_gate_on(repo4, stdin4)
expect("e2e: the same text passes when the deal is inactive", r5.returncode == 0,
       "exit=%s err=%s" % (r5.returncode, r5.stderr[:200]))
_broken = _build_e2e_hooks({})
os.remove(os.path.join(_broken, "confidential-terms.json"))
with open(os.path.join(_broken, "confidential-terms.json"), "w", encoding="utf-8") as _fh:
    _fh.write("{not json")
repo6, stdin6 = _mk_repo("notes.md", "nothing secret\n")
r6 = _run_gate_on(repo6, stdin6, _broken)
expect("e2e: an unreadable roster fails CLOSED (blocks, for that reason -- not a crash)",
       r6.returncode != 0 and "fail-closed" in r6.stderr and "confidential-terms.json" in r6.stderr,
       "exit=%s err=%s" % (r6.returncode, r6.stderr[:200]))

# Values must never be echoed -- a gate that prints the secret has leaked it into the
# terminal transcript and any CI log capturing stderr.
expect("scan_diff returns labels, never the matched value",
       all("sk-ant" not in lab
           for _, labels in pps._sp.scan_diff(LEAK_DIFF) for lab in labels))

# --- End-to-end: new branch, clean commits on top of already-public history --------
# The core repro this fix addresses: a base branch has an OLD commit with a
# placeholder-shaped credential string, already pushed/fetched as origin/main. A NEW
# branch built on top adds only clean commits. The fixed gate must NOT re-flag the old,
# already-public commit -- only genuinely new history should ever be scanned.
def _mk_repo_with_history():
    """(local_dir, origin_dir) -- origin/main has one commit with a placeholder-shaped
    credential string (mirrors the real a6f0689/secrets.env.example repro), already
    fetched into the local clone.

    TEMPLATED (2026-08-12): this is the file's single biggest spawn cost -- 5 call
    sites (cases 1/2/3/5/6 below), each rebuilding a byte-identical origin+local pair
    from scratch before adding its OWN further commits on top. Verified every caller
    before converting this: none re-fetches or re-pushes against origin_dir after this
    function returns (see the safety-argument comment above _PAIR_TEMPLATES), and
    _resolve_default_baseline / the scan itself both operate on local refs and objects
    only -- confirmed by reading git-prepush-confidential-scan.py directly, not
    assumed.

    After copying, this repoints `local`'s origin remote at its OWN copy's origin.git,
    not the shared template's (caught in independent review). Without this the copied
    local repo's config still names the template's path -- harmless for every current
    caller since none touches origin again, but only by convention, and a future test
    that DID push/fetch post-setup would silently mutate the shared template and poison
    every later copy in the same run, with no error to signal it. One extra spawn per
    call turns that from a documentation-enforced invariant into a structural one."""
    def _build(root):
        origin_dir = os.path.join(root, "origin.git")
        local_dir = os.path.join(root, "local")
        subprocess.run(["git", "init", "-q", "--bare", origin_dir], check=True)
        subprocess.run(["git", "init", "-q", local_dir], check=True)
        _git("config", "user.email", "t@example.invalid", cwd=local_dir)
        _git("config", "user.name", "t", cwd=local_dir)
        with open(os.path.join(local_dir, "secrets.env.example"), "w", encoding="utf-8") as f:
            f.write('# ANTHROPIC_API_KEY="sk-ant-REPLACE_ME"\n')
        _git("add", "-A", cwd=local_dir)
        _git("commit", "-q", "-m", "old placeholder commit (already public)", cwd=local_dir)
        _git("branch", "-M", "main", cwd=local_dir)
        _git("remote", "add", "origin", origin_dir, cwd=local_dir)
        _git("push", "-q", "origin", "main", cwd=local_dir)
        _git("fetch", "-q", "origin", cwd=local_dir)

    root = _clone_pair(("repo_with_history",), _build)
    local_dir = os.path.join(root, "local")
    origin_dir = os.path.join(root, "origin.git")
    _git("remote", "set-url", "origin", origin_dir, cwd=local_dir)
    return local_dir, origin_dir


# 1) New branch, only clean new commits -> ALLOWED (must not re-flag the old commit).
_local3, _origin3 = _mk_repo_with_history()
try:
    _git("checkout", "-q", "-b", "feature-clean", cwd=_local3)
    with open(os.path.join(_local3, "clean.py"), "w", encoding="utf-8") as f:
        f.write("DSCR 1.25x, LTV 40 pct -- nothing secret\n")
    _git("add", "-A", cwd=_local3)
    _git("commit", "-q", "-m", "clean new commit", cwd=_local3)
    _feature_sha = _git("rev-parse", "HEAD", cwd=_local3).stdout.strip()
    _stdin = "refs/heads/feature-clean %s refs/heads/feature-clean %s\n" % (_feature_sha, ZERO)
    _r = _run_gate_on(_local3, _stdin)
    expect_gate("new branch with only clean commits on old placeholder history -> ALLOWED "
           "(the 2026-07-25 false positive this fix addresses)",
           _r.returncode == 0, "exit=%s err=%s" % (_r.returncode, _r.stderr[:300]))
finally:
    shutil.rmtree(os.path.dirname(_local3), ignore_errors=True)

# 2) New branch whose OWN new commit carries a genuine leak -> still BLOCKED (the fix
#    must not weaken detection of genuinely new secrets, only stop re-flagging old ones).
_local4, _origin4 = _mk_repo_with_history()
try:
    _git("checkout", "-q", "-b", "feature-leak", cwd=_local4)
    with open(os.path.join(_local4, "oops.py"), "w", encoding="utf-8") as f:
        f.write("REAL_KEY = \"sk-ant-api03-" + "z" * 20 + "\"\n")
    _git("add", "-A", cwd=_local4)
    _git("commit", "-q", "-m", "oops, real key", cwd=_local4)
    _leak_sha = _git("rev-parse", "HEAD", cwd=_local4).stdout.strip()
    _stdin = "refs/heads/feature-leak %s refs/heads/feature-leak %s\n" % (_leak_sha, ZERO)
    _r = _run_gate_on(_local4, _stdin)
    expect_gate("new branch whose OWN new commit leaks a real key -> still BLOCKED "
           "(bounded range does not weaken detection of genuinely new secrets)",
           _r.returncode == 1, "exit=%s err=%s" % (_r.returncode, _r.stderr[:300]))
    expect_gate("the block names the NEW file, not the old already-public commit's file",
           "oops.py" in _r.stderr and "secrets.env.example" not in _r.stderr,
           _r.stderr[:300])
finally:
    shutil.rmtree(os.path.dirname(_local4), ignore_errors=True)

# 3) Orphan branch (no merge-base with the default branch at all) -> scanned in FULL.
#    Decision, documented in rev_range()'s docstring: an orphan branch's history was
#    never reachable from the trunk, so none of it is "already public" -- it must all
#    be scanned, same as the (pre-fix) behavior for this specific case.
_local5, _origin5 = _mk_repo_with_history()
try:
    _git("checkout", "-q", "--orphan", "orphan-branch", cwd=_local5)
    subprocess.run(["git", "-C", _local5, "rm", "-rf", "-q", "."], capture_output=True)
    with open(os.path.join(_local5, "orphan-secret.py"), "w", encoding="utf-8") as f:
        f.write("REAL_KEY = \"sk-ant-api03-" + "y" * 20 + "\"\n")
    _git("add", "-A", cwd=_local5)
    _git("commit", "-q", "-m", "orphan history, never public", cwd=_local5)
    _orphan_sha = _git("rev-parse", "HEAD", cwd=_local5).stdout.strip()
    _stdin = "refs/heads/orphan-branch %s refs/heads/orphan-branch %s\n" % (_orphan_sha, ZERO)
    _r = _run_gate_on(_local5, _stdin)
    expect_gate("orphan branch (no merge-base with origin/main) is scanned in FULL -> BLOCKED",
           _r.returncode == 1, "exit=%s err=%s" % (_r.returncode, _r.stderr[:300]))
finally:
    shutil.rmtree(os.path.dirname(_local5), ignore_errors=True)

# 4) No resolvable default-branch baseline (no `origin` remote at all) -> fail closed
#    with a clear message, not a silent full-history rescan and not a silent allow.
with tempfile.TemporaryDirectory() as td:
    for cmd in (["git", "init", "-q", td],
                ["git", "-C", td, "config", "user.email", "t@example.invalid"],
                ["git", "-C", td, "config", "user.name", "t"]):
        subprocess.run(cmd, capture_output=True, check=True)
    with open(os.path.join(td, "notes.md"), "w", encoding="utf-8") as f:
        f.write("clean\n")
    subprocess.run(["git", "-C", td, "add", "-A"], check=True)
    subprocess.run(["git", "-C", td, "commit", "-q", "-m", "x"], check=True)
    _sha = _git("rev-parse", "HEAD", cwd=td).stdout.strip()
    _stdin = "refs/heads/main %s refs/heads/main %s\n" % (_sha, ZERO)
    _r = _run_gate_on(td, _stdin)
    # Assert the DISTINCTIVE "baseline could not be resolved" message, not just
    # "fetch" + exit 1 -- a `git log -p` failure for an unrelated reason (e.g. a
    # dangling/foreign sha) also says "run `git fetch` first" and exits 1, which
    # would make this pass for the wrong reason (caught in review).
    expect_gate("brand-new ref + no `origin` remote at all -> fail closed, not silently "
           "rescanned or silently allowed",
           _r.returncode == 1
           and "could not be resolved to bound the history scan" in _r.stderr,
           "exit=%s err=%s" % (_r.returncode, _r.stderr[:300]))

# 5) A LOCAL branch literally named "origin/main" must NOT shadow the real
#    refs/remotes/origin/main baseline. git's ref-disambiguation checks refs/heads/
#    before refs/remotes/, so an unqualified short name ("origin/main") could resolve
#    to this local branch instead of the real remote-tracking ref, silently EXCLUDING
#    a genuine secret from the scan -- a demonstrated false negative caught in review.
_local7, _origin7 = _mk_repo_with_history()
try:
    _git("checkout", "-q", "-b", "origin/main", cwd=_local7)  # legal branch name, never pushed
    with open(os.path.join(_local7, "shadow-secret.py"), "w", encoding="utf-8") as f:
        f.write("REAL_KEY = \"sk-ant-api03-" + "w" * 20 + "\"\n")
    _git("add", "-A", cwd=_local7)
    _git("commit", "-q", "-m", "secret sitting on a branch named origin/main", cwd=_local7)
    _shadow_sha = _git("rev-parse", "HEAD", cwd=_local7).stdout.strip()
    _stdin = "refs/heads/feature-x %s refs/heads/feature-x %s\n" % (_shadow_sha, ZERO)
    _r = _run_gate_on(_local7, _stdin)
    expect_gate("a local branch literally named 'origin/main' cannot shadow the real "
           "baseline -- the secret it carries is still BLOCKED",
           _r.returncode == 1, "exit=%s err=%s" % (_r.returncode, _r.stderr[:300]))
finally:
    shutil.rmtree(os.path.dirname(_local7), ignore_errors=True)

# 6) A poisoned refs/remotes/origin/HEAD symref pointing at a refs/heads/... branch
#    (reachable only via the low-level plumbing `git symbolic-ref`, not the normal
#    `git remote set-head`, which rejects a refs/heads/ target) must NOT be trusted --
#    caught in the second review round for the same reason as case 5: only a
#    refs/remotes/... target may ever become the baseline.
_local8, _origin8 = _mk_repo_with_history()
try:
    _git("checkout", "-q", "-b", "poison", cwd=_local8)
    with open(os.path.join(_local8, "poisoned-secret.py"), "w", encoding="utf-8") as f:
        f.write("REAL_KEY = \"sk-ant-api03-" + "v" * 20 + "\"\n")
    _git("add", "-A", cwd=_local8)
    _git("commit", "-q", "-m", "secret on the branch the poisoned symref points at", cwd=_local8)
    # Low-level plumbing: points refs/remotes/origin/HEAD at a refs/heads/ branch.
    # `git remote set-head` refuses this; `git symbolic-ref` does not enforce it.
    _git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/heads/poison", cwd=_local8)
    _poison_sha = _git("rev-parse", "HEAD", cwd=_local8).stdout.strip()
    _stdin = "refs/heads/feature-y %s refs/heads/feature-y %s\n" % (_poison_sha, ZERO)
    _r = _run_gate_on(_local8, _stdin)
    expect_gate("a refs/remotes/origin/HEAD symref poisoned to point at a refs/heads/ "
           "branch is ignored -- the secret it carries is still BLOCKED",
           _r.returncode == 1, "exit=%s err=%s" % (_r.returncode, _r.stderr[:300]))
finally:
    shutil.rmtree(os.path.dirname(_local8), ignore_errors=True)

# --- Meta: the gate's own source stays scan-clean ----------------------------------
# A credential-shaped literal anywhere in this file's own source (e.g. a placeholder
# spelled out verbatim in a docstring, as this fix itself did before review caught it)
# would block every future push that touches this file -- since it's the one path
# secret_patterns.is_exempt_path() cannot mark exempt without also exempting the
# thing it's supposed to guard.
with open(os.path.join(HOOKS, "git-prepush-confidential-scan.py"), encoding="utf-8") as _f:
    _own_source = _f.read()
expect("the gate's own source contains no credential-shaped strings",
       pps._sp.scan_text(_own_source) == [], pps._sp.scan_text(_own_source))

# --- Real-repo regression test (2026-07-25 false positive) -------------------------
# This repo's OWN history genuinely reproduces the bug: a6f0689 is an already-public
# ancestor of origin/main whose diff carries a documented placeholder
# ("sk-ant-REPLACE_ME" in server/secrets.env.example) that the OLD, unbounded
# rev_range(local_sha, ZERO) == local_sha behavior would re-scan (and block on) on
# every first push of ANY new branch. Skips gracefully (not a failure) if this
# checkout can't resolve origin/main or if a6f0689 is no longer part of its history --
# the assertion needs real repo state, not a synthetic fixture.
REPO_ROOT = os.path.dirname(HOOKS)
A6F0689 = "a6f0689abd55f98fda916bb7f09a64a92b42a5b9"
_om = subprocess.run(["git", "-C", REPO_ROOT, "rev-parse", "-q", "--verify", "origin/main"],
                     capture_output=True, text=True)
if _om.returncode != 0:
    print("SKIP: real-repo regression test -- origin/main not resolvable in this checkout")
else:
    _anc = subprocess.run(["git", "-C", REPO_ROOT, "merge-base", "--is-ancestor", A6F0689, "origin/main"])
    if _anc.returncode != 0:
        print("SKIP: real-repo regression test -- %s is no longer an ancestor of "
              "origin/main (history rewritten?)" % A6F0689)
    else:
        # Prove the bug was real: the OLD unbounded `git log -p local_sha` behavior
        # (no range at all) genuinely trips the credential scan on a6f0689's own diff.
        _old_log = subprocess.run(["git", "-C", REPO_ROOT, "log", "-p", "--no-color", A6F0689],
                                  capture_output=True)
        _old_body = _old_log.stdout.decode("utf-8", "ignore")
        _old_labels = [lab for _, labs in pps._sp.scan_diff(_old_body) for lab in labs]
        expect("real repo: the OLD unbounded range genuinely reproduces the false "
               "positive (a6f0689's own diff trips the credential scan)",
               "Anthropic API key" in _old_labels, _old_labels)

        # NEW behavior: pushing a6f0689 as a brand-new ref, with origin/main resolvable
        # as baseline, bounds the range to origin/main..a6f0689 -- empty, since a6f0689
        # is already an ancestor of origin/main -- so nothing is scanned and it's allowed.
        _stdin = "refs/heads/x %s refs/heads/x %s\n" % (A6F0689, ZERO)
        _r = subprocess.run(
            [sys.executable, os.path.join(E2E_HOOKS, "git-prepush-confidential-scan.py"),
             "origin", "https://example.invalid/x.git"],
            input=_stdin, capture_output=True, text=True, cwd=REPO_ROOT)
        expect_gate("real repo: fixed gate allows a brand-new ref pointing at an "
               "already-public commit (2026-07-25 false positive, resolved)",
               _r.returncode == 0, "exit=%s err=%s" % (_r.returncode, _r.stderr[:500]))

# --- Compressed blobs (audit finding prepush-scan-blind-to-compressed-transcripts, 2026-11-08) ---
# `git log -p` prints "Binary files differ" for a .gz/.tgz/.zip, so a roster term or a credential
# inside one reached the remote unscanned. The gate now decompresses every compressed blob the
# pushed range adds or modifies and scans its text; a compressed blob it cannot read BLOCKS while a
# roster is active. Driven IN-PROCESS with a synthetic roster (no env override exists on purpose:
# the pre-push gate runs in a model-controlled shell, so an override would be a bypass).
import gzip as _gzip
import io as _io
import tarfile as _tarfile
import zipfile as _zipfile


def _gz(text):
    return _gzip.compress(text.encode("utf-8"))


def _tgz(members):
    buf = _io.BytesIO()
    with _tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, text in members.items():
            data = text.encode("utf-8")
            info = _tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, _io.BytesIO(data))
    return buf.getvalue()


def _zip(members):
    buf = _io.BytesIO()
    with _zipfile.ZipFile(buf, "w", _zipfile.ZIP_DEFLATED) as zf:
        for name, text in members.items():
            zf.writestr(name, text)
    return buf.getvalue()


def _mk_repo_bytes(files):
    """Like _mk_repo, but writes raw bytes for each {relpath: bytes}."""
    origin_dir = _mk_bare_origin_with_seed()
    repo = gitfixture.blank_repo(prefix="pps-gz-", identity=("t@example.invalid", "t"))
    for cmd in (["git", "-C", repo, "remote", "add", "origin", origin_dir],
                ["git", "-C", repo, "fetch", "-q", "origin"]):
        subprocess.run(cmd, capture_output=True)
    for rel, data in files.items():
        full = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fh:
            fh.write(data)
    subprocess.run(["git", "add", "-A"], cwd=repo, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "x"], cwd=repo, capture_output=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo,
                         capture_output=True, text=True).stdout.strip()
    return repo, "refs/heads/main %s refs/heads/main %s\n" % (sha, ZERO)


def _main_inproc(repo, stdin_text, terms):
    saved = (pps.load_terms, sys.stdin, sys.stderr, os.getcwd())
    err = _io.StringIO()
    try:
        pps.load_terms = lambda: list(terms)
        sys.stdin, sys.stderr = _io.StringIO(stdin_text), err
        os.chdir(repo)
        rc = pps.main()
    finally:
        pps.load_terms, sys.stdin, sys.stderr = saved[0], saved[1], saved[2]
        os.chdir(saved[3])
    return rc, err.getvalue()


_GZ_CASES = [
    ("term inside a .gz transcript", {"logs/a/audit.jsonl.gz": _gz('{"m": "Zephyr Corp teaser"}\n')}, 1),
    ("term inside a .tgz snapshot member",
     {"snap/memory.tgz": _tgz({"m/notes.md": "met 9999 Example Ave owner"})}, 1),
    ("term inside a .zip member", {"out/pack.zip": _zip({"a.txt": "zephyr corp"})}, 1),
    ("term inside a gzip blob with a misleading extension",
     {"data/blob.bin": _gz("ZEPHYR CORP portfolio")}, 1),
    ("corrupt .gz (unreadable) fails closed while a roster is active",
     {"logs/b/audit.jsonl.gz": b"\x1f\x8b\x08\x00" + b"\x00" * 20}, 1),
    ("clean .gz is allowed", {"logs/c/audit.jsonl.gz": _gz('{"m": "quarterly summary"}\n')}, 0),
    ("clean .tgz is allowed", {"snap/clean.tgz": _tgz({"m/x.md": "nothing here"})}, 0),
]
for _lbl, _files, _want in _GZ_CASES:
    _repo, _stdin = _mk_repo_bytes(_files)
    _rc, _err = _main_inproc(_repo, _stdin, TERMS)
    expect("compressed: %s -> exit %d" % (_lbl, _want), _rc == _want, "rc=%s err=%s" % (_rc, _err[:300]))
    expect("compressed: %s -> never echoes a term" % _lbl,
           not any(t in _err.lower() for t in TERMS), _err[:300])

# A credential inside a .gz blocks even with NO active roster (the credential scan is independent).
_repo, _stdin = _mk_repo_bytes({"logs/d/audit.jsonl.gz": _gz("key sk-ant-api03-" + "z" * 20 + "\n")})
_rc, _err = _main_inproc(_repo, _stdin, [])
expect("compressed: credential inside a .gz blocks with no active roster", _rc == 1, _err[:300])
expect("compressed: credential block names the archive path", "audit.jsonl.gz" in _err, _err[:300])
# An unreadable compressed blob blocks even with NO active roster: its credential scan is
# unproven (review 2026-11-08, D2 -- same rule as an unimportable pattern module).
_repo, _stdin = _mk_repo_bytes({"logs/e/audit.jsonl.gz": b"\x1f\x8b\x08\x00" + b"\x00" * 20})
_rc, _err = _main_inproc(_repo, _stdin, [])
expect("compressed: corrupt .gz with NO active roster still blocks", _rc == 1, "rc=%s err=%s" % (_rc, _err[:300]))

# Adversarial review of this fix (2026-11-08): each repro pinned.
_tar_with_inner_gz = _io.BytesIO()
with _tarfile.open(fileobj=_tar_with_inner_gz, mode="w:gz") as _tf:
    _inner = _gz("zephyr corp")  # only the tar path + nested gzip finds this
    _ti = _tarfile.TarInfo("m/inner.gz")
    _ti.size = len(_inner)
    _tf.addfile(_ti, _io.BytesIO(_inner))
_REVIEW_CASES = [
    ("D1/D3 term only in a zip member NAME", {"out/a.zip": _zip({"zephyr corp loi.txt": "clean"})}),
    ("D3 term only in a tar member NAME", {"snap/b.tgz": _tgz({"zephyr corp/x.md": "clean"})}),
    ("D4 zip with a 64-byte prefix (self-extracting shape)",
     {"out/sfx.bin": b"\x00" * 64 + _zip({"a.txt": "zephyr corp"})}),
    ("D5 plaintext after a zip end-of-central-directory",
     {"out/tail.zip": _zip({"a.txt": "clean"}) + b"zephyr corp"}),
    ("D7 gzip nested inside a tar.gz member", {"snap/nested.tgz": _tar_with_inner_gz.getvalue()}),
]
for _lbl, _files in _REVIEW_CASES:
    _repo, _stdin = _mk_repo_bytes(_files)
    _rc, _err = _main_inproc(_repo, _stdin, TERMS)
    expect("compressed review: %s -> blocks" % _lbl, _rc == 1, "rc=%s err=%s" % (_rc, _err[:300]))
    expect("compressed review: %s -> never echoes a term" % _lbl,
           not any(t in _err.lower() for t in TERMS), _err[:300])
# D2: the size cap is PER BLOB -- an oversize archive must not switch off the scan of another.
_saved_cap = pps.COMPRESSED_MAX_BYTES
try:
    pps.COMPRESSED_MAX_BYTES = 4096
    _repo, _stdin = _mk_repo_bytes({"a/cred.gz": _gz("key sk-ant-api03-" + "z" * 20 + "\n"),
                                    "b/bomb.gz": _gzip.compress(b"\x00" * 100000)})
    _rc, _err = _main_inproc(_repo, _stdin, [])
    expect("compressed review: D2 per-blob cap -- the readable credential .gz is still reported",
           _rc == 1 and "a/cred.gz" in _err and "credential" in _err, _err[:400])
    expect("compressed review: D2 the oversize blob is reported as unscannable (blocks)",
           "b/bomb.gz" in _err and "fail-closed" in _err, _err[:400])
finally:
    pps.COMPRESSED_MAX_BYTES = _saved_cap
# Round-2 review (2026-11-08): classification is BY CONTENT, so git attributes or a NUL-free
# prefix cannot hide an archive; a path carrying a term is withheld from the report.
_R2 = [
    ("R1 committed .gitattributes `*.gz diff`",
     {".gitattributes": b"*.gz diff\n", "logs/f/audit.jsonl.gz": _gz("zephyr corp")}),
    ("R2 9 KB NUL-free prefix before a zip", {"inst.sh": b"#!/bin/sh\n" + b"echo x\n" * 1300
                                              + _zip({"a.txt": "zephyr corp"})}),
    ("R4 archive path itself carries the term", {"zephyr corp/x.gz": _gz("zephyr corp")}),
]
for _lbl, _files in _R2:
    _repo, _stdin = _mk_repo_bytes(_files)
    _rc, _err = _main_inproc(_repo, _stdin, TERMS)
    expect("compressed review: %s -> blocks" % _lbl, _rc == 1, "rc=%s err=%s" % (_rc, _err[:300]))
    expect("compressed review: %s -> never echoes a term" % _lbl,
           not any(t in _err.lower() for t in TERMS), _err[:300])
# R1 via an UNCOMMITTED .git/info/attributes (invisible in the pushed range).
_repo, _stdin = _mk_repo_bytes({"logs/g/audit.jsonl.gz": _gz("zephyr corp")})
os.makedirs(os.path.join(_repo, ".git", "info"), exist_ok=True)
with open(os.path.join(_repo, ".git", "info", "attributes"), "w", encoding="utf-8") as _fh:
    _fh.write("*.gz diff\n")
_rc, _err = _main_inproc(_repo, _stdin, TERMS)
expect("compressed review: R1 .git/info/attributes `*.gz diff` -> blocks", _rc == 1, _err[:300])

# --- UTF-16 text inside archives (audit E6, 2026-11-08) ------------------------------
# A UTF-16 member decoded as utf-8 with errors="ignore" keeps only the ASCII bytes
# interleaved with NULs, so "zephyr corp" became "z\0e\0p..." and never matched.


def _zip_bytes(members):
    buf = _io.BytesIO()
    with _zipfile.ZipFile(buf, "w", _zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


_U16 = [
    ("UTF-16LE member WITH BOM in a .zip",
     {"out/u16.zip": _zip_bytes({"a.txt": "notes: zephyr corp".encode("utf-16")})}),
    ("UTF-16LE member WITHOUT BOM in a .zip",
     {"out/u16le.zip": _zip_bytes({"a.txt": "notes: zephyr corp".encode("utf-16-le")})}),
    ("UTF-16BE member WITHOUT BOM in a .zip",
     {"out/u16be.zip": _zip_bytes({"a.txt": "notes: zephyr corp".encode("utf-16-be")})}),
    ("UTF-16LE text inside a .gz",
     {"logs/u16.gz": _gzip.compress("zephyr corp".encode("utf-16"))}),
]
for _lbl, _files in _U16:
    _repo, _stdin = _mk_repo_bytes(_files)
    _rc, _err = _main_inproc(_repo, _stdin, TERMS)
    expect("utf-16: %s -> blocks" % _lbl, _rc == 1, "rc=%s err=%s" % (_rc, _err[:300]))
    expect("utf-16: %s -> never echoes a term" % _lbl,
           not any(t in _err.lower() for t in TERMS), _err[:300])
_repo, _stdin = _mk_repo_bytes({"out/u16c.zip": _zip_bytes(
    {"a.txt": ("key sk-ant-api03-" + "z" * 20).encode("utf-16")})})
_rc, _err = _main_inproc(_repo, _stdin, [])
expect("utf-16: credential in a UTF-16 zip member blocks with no roster", _rc == 1, _err[:300])
_repo, _stdin = _mk_repo_bytes({"out/u16ok.zip": _zip_bytes(
    {"a.txt": "quarterly summary".encode("utf-16")})})
_rc, _err = _main_inproc(_repo, _stdin, TERMS)
expect("utf-16: clean UTF-16 zip member is allowed", _rc == 0, "rc=%s err=%s" % (_rc, _err[:300]))
# REFUTE 2026-11-08: a BARE UTF-16 file (no archive) is "Binary files differ" to `git log -p`;
# Windows PowerShell 5.1's `>` / Out-File write exactly this.
_repo, _stdin = _mk_repo_bytes({"notes/ps.txt": "met with zephyr corp\r\n".encode("utf-16")})
_rc, _err = _main_inproc(_repo, _stdin, TERMS)
expect("utf-16: bare UTF-16 file (not archived) with a term blocks", _rc == 1,
       "rc=%s err=%s" % (_rc, _err[:300]))
expect("utf-16: bare UTF-16 block never echoes a term",
       not any(t in _err.lower() for t in TERMS), _err[:300])
_repo, _stdin = _mk_repo_bytes({"notes/ps2.txt": ("key sk-ant-api03-" + "z" * 20).encode("utf-16-le")})
_rc, _err = _main_inproc(_repo, _stdin, [])
expect("utf-16: bare BOM-less UTF-16LE credential blocks with no roster", _rc == 1, _err[:300])
_repo, _stdin = _mk_repo_bytes({"notes/ok.txt": "quarterly summary\r\n".encode("utf-16"),
                                "img/blank.bin": b"\x89PNG\r\n" + b"\x00" * 4000})
_rc, _err = _main_inproc(_repo, _stdin, TERMS)
expect("utf-16: clean bare UTF-16 file and a NUL-heavy binary are allowed", _rc == 0,
       "rc=%s err=%s" % (_rc, _err[:300]))
# REFUTE round 2: NUL code units must terminate a value. sc.exe-shaped UTF-16LE output with an
# EMPTY password field followed by NUL padding must not read as a password; a real one must.
_sc = ("[SC] ChangeServiceConfig SUCCESS\r\npassword=".encode("utf-16-le") + b"\x00\x00" * 8
       + "DisplayName=Zephyr Service\r\n".encode("utf-16-le"))
_repo, _stdin = _mk_repo_bytes({"logs/sc-out.txt": _sc})
_rc, _err = _main_inproc(_repo, _stdin, [])
expect("utf-16: sc.exe shape (password= + NULs + DisplayName=) is allowed", _rc == 0,
       "rc=%s err=%s" % (_rc, _err[:300]))
for _lbl, _data in (("plain", "password=Hunter2Secret9\r\n".encode("utf-16")),
                    ("NUL-terminated", "password=Hunter2Secret9".encode("utf-16-le")
                     + b"\x00\x00" * 8 + "DisplayName=x".encode("utf-16-le"))):
    _repo, _stdin = _mk_repo_bytes({"logs/real-%s.txt" % _lbl.replace(" ", ""): _data})
    _rc, _err = _main_inproc(_repo, _stdin, [])
    expect("utf-16: real UTF-16 password (%s) is still caught" % _lbl,
           _rc == 1 and "password" in _err.lower(), "rc=%s err=%s" % (_rc, _err[:300]))
expect("utf-16: _text_views decodes a BOM-less UTF-16LE buffer",
       any("zephyr corp" in v for v in pps._text_views("xx zephyr corp".encode("utf-16-le"))))
expect("utf-16: _text_views leaves plain utf-8 as a single view",
       pps._text_views(b"plain ascii text") == ["plain ascii text"])

# --- Merge commits (audit prepush-scan-skips-merge-commit-diffs + E6 merge half) -----
# `git log -p` prints NO diff for a merge commit, so content introduced only by a merge's own
# conflict resolution (an "evil merge") reached the remote unscanned.


def _evil_merge_repo(evil_text, evil_rel="base.txt", archive=None):
    """main: base -> (side branch edits side.txt) + (main edits main.txt) -> merge whose
    resolution ALSO writes `evil_text` into `evil_rel` (and optionally adds `archive`
    bytes as evil.zip) -- content that exists in NEITHER parent."""
    repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
    g = lambda *a: subprocess.run(["git"] + list(a), cwd=repo, capture_output=True, text=True)
    g("checkout", "-q", "-b", "side")
    with open(os.path.join(repo, "side.txt"), "w", encoding="utf-8") as fh:
        fh.write("side work\n")
    g("add", "-A"); g("commit", "-qm", "side")
    g("checkout", "-q", "-")
    with open(os.path.join(repo, "main.txt"), "w", encoding="utf-8") as fh:
        fh.write("main work\n")
    g("add", "-A"); g("commit", "-qm", "main")
    g("merge", "--no-ff", "--no-commit", "side")
    if evil_text is not None:
        with open(os.path.join(repo, evil_rel), "a", encoding="utf-8") as fh:
            fh.write(evil_text)
    if archive is not None:
        with open(os.path.join(repo, "evil.zip"), "wb") as fh:
            fh.write(archive)
    g("add", "-A"); g("commit", "-qm", "merge side")
    sha = g("rev-parse", "HEAD").stdout.strip()
    parents = g("rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    assert len(parents) == 3, "fixture must be a real two-parent merge"
    return repo, "refs/heads/main %s refs/heads/main %s\n" % (sha, ZERO)


_repo, _stdin = _evil_merge_repo("resolution note: zephyr corp\n")
_rc, _err = _main_inproc(_repo, _stdin, TERMS)
expect("merge: roster term added ONLY in a merge resolution blocks", _rc == 1,
       "rc=%s err=%s" % (_rc, _err[:300]))
expect("merge: never echoes the term", not any(t in _err.lower() for t in TERMS), _err[:300])
_repo, _stdin = _evil_merge_repo("token sk-ant-api03-" + "q" * 20 + "\n", evil_rel="notes.md")
_rc, _err = _main_inproc(_repo, _stdin, [])
expect("merge: credential added ONLY in a merge resolution blocks", _rc == 1,
       "rc=%s err=%s" % (_rc, _err[:300]))
_repo, _stdin = _evil_merge_repo(None, archive=_zip({"a.txt": "zephyr corp"}))
_rc, _err = _main_inproc(_repo, _stdin, TERMS)
expect("merge: compressed blob added ONLY in a merge resolution is decompressed + blocks",
       _rc == 1, "rc=%s err=%s" % (_rc, _err[:300]))
_repo, _stdin = _evil_merge_repo(None)
_rc, _err = _main_inproc(_repo, _stdin, TERMS)
expect("merge: a clean merge is allowed", _rc == 0, "rc=%s err=%s" % (_rc, _err[:300]))
# A combined-diff (`diff --cc`) section must start its own file attribution, or it is folded
# into the PREVIOUS section -- and silently dropped when that section is an exempt test path.
_body = ("diff --git a/hooks/tests/test-x.py b/hooks/tests/test-x.py\n+fixture only\n"
         "diff --cc notes.md\n++token sk-ant-api03-" + "q" * 20 + "\n")
_leaks = pps._sp.scan_diff(_body)
expect("merge: scan_diff attributes a `diff --cc` section to its own path (not the exempt one)",
       any(p == "notes.md" for p, _ in _leaks), repr(_leaks))


# --- ORA_PREPUSH_REQUIRE_REFS (2026-11-09, push-live-backup REFUTE round 3). A stray \r or
# Unicode space in a shim can starve this scan's stdin, so it sees ZERO ref lines and allows
# an unscanned push. git itself DOES run pre-push with empty stdin on an up-to-date push
# (verified, git 2.55.0.windows.2), so zero refs cannot fail closed unconditionally. A caller
# that guarantees >=1 ref (push-live-backup.py never invokes push when up to date) opts in.
_repo, _stdin = _mk_repo_bytes({"plain.txt": b"nothing secret\n"})


def _with_env(val, fn):
    saved = os.environ.get("ORA_PREPUSH_REQUIRE_REFS")
    try:
        if val is None:
            os.environ.pop("ORA_PREPUSH_REQUIRE_REFS", None)
        else:
            os.environ["ORA_PREPUSH_REQUIRE_REFS"] = val
        return fn()
    finally:
        if saved is None:
            os.environ.pop("ORA_PREPUSH_REQUIRE_REFS", None)
        else:
            os.environ["ORA_PREPUSH_REQUIRE_REFS"] = saved


_rc, _err = _with_env("1", lambda: _main_inproc(_repo, "", []))
expect("require-refs: empty stdin -> fail closed", _rc == 1 and "zero ref lines" in _err, _err[:200])
_rc, _err = _with_env("1", lambda: _main_inproc(_repo, "\n\n", []))
expect("require-refs: blank lines only -> fail closed", _rc == 1 and "zero ref lines" in _err, _err[:200])

# --- A non-empty line that does not parse BLOCKS, with or without the opt-in ---------
for _env in (None, "1"):
    for _label, _text in (("only noise lines", "garbage\r\n\n  \n"),
                          ("truncated ref line", _stdin[:20]),
                          ("noise beside a good line", _stdin + "garbage zephyr\n")):
        _rc, _err = _with_env(_env, lambda: _main_inproc(_repo, _text, []))
        expect("unparsed (require-refs=%s): %s -> fail closed" % (_env, _label),
               _rc == 1 and "could not be parsed" in _err, _err[:200])
        expect("unparsed (require-refs=%s): %s -> line not echoed" % (_env, _label),
               "garbage" not in _err and "zephyr" not in _err, _err[:200])

# The first field is git's source expression; a spaced one must still be scanned.
_repo_t, _stdin_t = _mk_repo_bytes({"notes.md": b"zephyr corp teaser\n"})
_spaced = "HEAD^{/some words} " + _stdin_t.split(" ", 1)[1]
_rc, _err = _with_env(None, lambda: _main_inproc(_repo_t, _spaced, TERMS))
expect("spaced first field: history is still scanned and blocks",
       _rc == 1 and "found in the HISTORY" in _err, _err[:300])
_rc, _err = _with_env(None, lambda: _main_inproc(_repo, "", []))
expect("require-refs unset: empty stdin (git's own up-to-date push) still allowed", _rc == 0, _err[:200])
_rc, _err = _with_env("1", lambda: _main_inproc(_repo, _stdin, []))
expect("require-refs: a real clean ref line still passes", _rc == 0, _err[:200])
_rc, _err = _with_env("0", lambda: _main_inproc(_repo, "", []))
expect("require-refs=0 is off (only the exact value 1 opts in)", _rc == 0, _err[:200])

# --- Pinned log pass (audit 2026-11-23, HIGH #2) ------------------------------------
# The terms + credential scans read an unpinned `git log -p`. git renders a text file with
# one NUL byte, or a path marked `-diff`, as "Binary files differ"; a local textconv rewrites
# what it shows; log.showRoot=false hides a root commit's diff. Each hid a term or a key.
_KEY = "sk-ant-api03-" + "z" * 20


def _cfg(repo, *kv):
    subprocess.run(["git", "-C", repo, "config"] + list(kv), check=True, capture_output=True)
    return repo


_PIN_CASES = [
    ("term in a text file carrying one NUL byte", {"notes.md": b"zephyr corp teaser\x00\n"}, None, TERMS, 1),
    ("credential in a text file carrying one NUL byte", {"notes.md": ("k " + _KEY + "\x00\n").encode()}, None, [], 1),
    ("term in a path marked -diff by .gitattributes",
     {".gitattributes": b"*.md -diff\n", "notes.md": b"zephyr corp teaser\n"}, None, TERMS, 1),
    ("credential in a path marked -diff by .gitattributes",
     {".gitattributes": b"*.md -diff\n", "notes.md": ("k " + _KEY + "\n").encode()}, None, [], 1),
    ("term hidden by a local textconv driver",
     {".gitattributes": b"*.md diff=hide\n", "notes.md": b"zephyr corp teaser\n"},
     ("diff.hide.textconv", "git hash-object"), TERMS, 1),
    ("term in a root commit with log.showRoot=false",
     {"notes.md": b"zephyr corp teaser\n"}, ("log.showRoot", "false"), TERMS, 1),
    ("clean binary blob with NUL bytes is still allowed", {"img/x.bin": b"\x89PNG\x00\x01\x02 plain"}, None, TERMS, 0),
    ("clean -diff text is still allowed",
     {".gitattributes": b"*.md -diff\n", "notes.md": b"quarterly summary\n"}, None, TERMS, 0),
]
for _lbl, _files, _conf, _terms, _want in _PIN_CASES:
    _repo, _stdin = _mk_repo_bytes(_files)
    if _conf:
        _cfg(_repo, *_conf)
    _rc, _err = _main_inproc(_repo, _stdin, _terms)
    expect("pinned log: %s -> exit %d" % (_lbl, _want), _rc == _want, "rc=%s err=%s" % (_rc, _err[:300]))
    expect("pinned log: %s -> never echoes a term or key" % _lbl,
           "sk-ant-api03" not in _err and not any(t in _err.lower() for t in TERMS), _err[:300])

# --- Objects as SENT: replace refs, and credentials outside `git log` -----------------
# A push sends original objects whatever refs/replace/ says, so the scan must read them too.
# Tag messages and directly pushed blobs / trees get the credential scan as well as the terms
# scan. Real script copy in a subprocess: the script has to arrange this for itself, so the
# variable an earlier in-process main() may have set is removed from the child's environment.
def _gate_clean_env(repo, stdin_text, hooks_dir):
    env = _clean_env()
    env.pop("GIT_NO_REPLACE_OBJECTS", None)
    return subprocess.run(
        [sys.executable, os.path.join(hooks_dir, "git-prepush-confidential-scan.py"),
         "origin", "https://example.invalid/x.git"],
        input=stdin_text, capture_output=True, text=True, cwd=repo, env=env)


def _rgit(repo, *args, data=None):
    env = _clean_env()
    env.pop("GIT_NO_REPLACE_OBJECTS", None)
    return subprocess.run(["git", "-C", repo] + list(args), input=data, check=True,
                          capture_output=True, env=env).stdout.decode("utf-8", "replace").strip()


def _expect_blocked(label, r, marker):
    expect("%s -> blocked" % label, r.returncode == 1 and marker in r.stderr,
           "rc=%s err=%s" % (r.returncode, r.stderr[:300]))
    expect("%s -> never echoes a term or key" % label,
           "sk-ant-api03" not in r.stderr and "zephyr" not in r.stderr.lower(), r.stderr[:300])


_KEYB = ("k " + _KEY + "\n").encode()
for _lbl, _files, _marker in [
    ("replaced commit: term", {"notes.md": b"zephyr corp teaser\n"}, "found in the HISTORY"),
    ("replaced commit: credential", {"notes.md": _KEYB}, "credential-shaped"),
    ("replaced commit: credential in a compressed file",
     {"a.gz": _gz("k " + _KEY + "\n")}, "COMPRESSED"),
    ("replaced commit: pipeline-snapshot shape",
     {"s.json": b'{"deal": "x",\n "stage": "y"}\n'}, "pipeline-shape"),
]:
    _repo, _ = _mk_repo_bytes(_files)
    _orig = _rgit(_repo, "rev-parse", "HEAD")
    _rgit(_repo, "checkout", "-q", "--orphan", "cover")
    _rgit(_repo, "rm", "-rqf", ".")
    with open(os.path.join(_repo, "ok.md"), "w", encoding="utf-8") as _fh:
        _fh.write("quarterly summary\n")
    _rgit(_repo, "add", "-A")
    _rgit(_repo, "commit", "-qm", "clean")
    _rgit(_repo, "replace", _orig, _rgit(_repo, "rev-parse", "HEAD"))
    _r = _gate_clean_env(_repo, "refs/heads/main %s refs/heads/main %s\n" % (_orig, ZERO),
                         E2E_HOOKS_ACTIVE)
    _expect_blocked(_lbl, _r, _marker)

# Replaced BLOB (no replaced commit): same rule for a tag or blob read through cat-file.
_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_bad_blob = _rgit(_repo, "hash-object", "-w", "--stdin", data=_KEYB)
_ok_blob = _rgit(_repo, "hash-object", "-w", "--stdin", data=b"fine\n")
_rgit(_repo, "replace", _bad_blob, _ok_blob)
_expect_blocked("replaced blob pushed directly: credential",
                _gate_clean_env(_repo, "refs/tags/b %s refs/tags/b %s\n" % (_bad_blob, ZERO),
                                E2E_HOOKS), "credential-shaped")


def _objects_with(repo, text):
    """{label: sha} of one annotated tag, one blob and one tree that each carry `text`."""
    blob = _rgit(repo, "hash-object", "-w", "--stdin", data=text.encode())
    tree = _rgit(repo, "mktree", data=("100644 blob %s\tnotes.md\n" % blob).encode())
    _rgit(repo, "tag", "-a", "v1", "-m", text, "HEAD")
    nested = _rgit(repo, "hash-object", "-w", "--stdin", data=b"clean\n")
    _rgit(repo, "tag", "-a", "v2", "-m", text, nested)
    return {"annotated tag message": _rgit(repo, "rev-parse", "refs/tags/v1"),
            "annotated tag message on a blob": _rgit(repo, "rev-parse", "refs/tags/v2"),
            "directly pushed blob": blob,
            "directly pushed tree": tree}


# Active roster and no active roster: the credential scan does not depend on either.
for _hooks, _state in ((E2E_HOOKS, "no active deal"), (E2E_HOOKS_ACTIVE, "active deal")):
    _repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
    for _lbl, _sha in _objects_with(_repo, "k " + _KEY + "\n").items():
        _r = _gate_clean_env(_repo, "refs/tags/x %s refs/tags/x %s\n" % (_sha, ZERO), _hooks)
        _expect_blocked("%s: credential (%s)" % (_lbl, _state), _r, "credential-shaped")

_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
for _lbl, _sha in _objects_with(_repo, "quarterly summary\n").items():
    _r = _gate_clean_env(_repo, "refs/tags/x %s refs/tags/x %s\n" % (_sha, ZERO), E2E_HOOKS_ACTIVE)
    expect("%s: clean content is still allowed" % _lbl, _r.returncode == 0,
           "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))

# --- Raw commit objects, ref names, and local settings that hide pushed content --------
# `git log` does not print everything a commit object holds, and a few local settings change
# what it prints. Every case runs the real script in a subprocess with a synthetic roster.
def _push_line(sha, ref="refs/heads/main", remote=ZERO):
    return "%s %s %s %s\n" % (ref, sha, ref, remote)


def _raw_commit(repo, extra=(), message="clean", committer="t <t@example.invalid>",
                parents=None):
    """A commit object written byte for byte, so it can carry headers `git log` omits."""
    lines = ["tree %s" % _rgit(repo, "rev-parse", "HEAD^{tree}")]
    lines += ["parent %s" % p for p in (parents or [_rgit(repo, "rev-parse", "HEAD")])]
    lines += ["author t <t@example.invalid> 1700000000 +0000",
              "committer %s 1700000000 +0000" % committer]
    lines += list(extra)
    sha = _rgit(repo, "hash-object", "-w", "-t", "commit", "--stdin",
                data=("\n".join(lines) + "\n\n" + message + "\n").encode())
    _rgit(repo, "update-ref", "HEAD", sha)
    return sha


def _mergetag(text):
    obj = ("object %s\ntype commit\ntag side\ntagger t <t@example.invalid> 1700000000 +0000\n"
           "\n%s\n" % ("1" * 40, text))
    return "mergetag " + obj.replace("\n", "\n ").rstrip(" ")[:-1]


for _lbl, _kw, _marker in [
    ("mergetag header: term", {"extra": [_mergetag("zephyr corp")]}, "found in the HISTORY"),
    ("mergetag header: credential", {"extra": [_mergetag("k " + _KEY)]}, "credential-shaped"),
    ("committer name: term", {"committer": "zephyr corp <t@example.invalid>"},
     "found in the HISTORY"),
    ("extra commit header: term", {"extra": ["x-note zephyr corp"]}, "found in the HISTORY"),
    ("extra commit header: credential", {"extra": ["x-note " + _KEY]}, "credential-shaped"),
    ("false encoding header: term",
     {"extra": ["encoding UTF-16"], "message": "zephyr corp"}, "found in the HISTORY"),
]:
    _repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
    _r = _gate_clean_env(_repo, _push_line(_raw_commit(_repo, **_kw)), E2E_HOOKS_ACTIVE)
    _expect_blocked(_lbl, _r, _marker)

_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_sha = _raw_commit(_repo, extra=[_mergetag("release notes"), "x-note nothing"])
_r = _gate_clean_env(_repo, _push_line(_sha), E2E_HOOKS_ACTIVE)
expect("raw commit: clean extra headers are still allowed", _r.returncode == 0,
       "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))

# A context term in a header no diff shows, with its anchor in the same commit's patch.
_repo, _ = _mk_repo_bytes({"base.txt": b"rent roll attached\n"})
_rgit(_repo, "commit", "-q", "--amend", "-m", "x")
_body = _rgit(_repo, "log", "-p", "--root", "-1") + "\n"
expect("raw commit: context term in a header + anchor in the patch is one window",
       pps.scan_log(_body, [("zephyr corp", ("rent roll",))],
                    {_rgit(_repo, "rev-parse", "HEAD"): "x-note zephyr corp"}) == [0])

# Ref names are published: credentials as well as terms.
for _hooks, _state in ((E2E_HOOKS, "no active deal"), (E2E_HOOKS_ACTIVE, "active deal")):
    _repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
    _head = _rgit(_repo, "rev-parse", "HEAD")
    for _ref in ("refs/tags/" + _KEY, "refs/heads/" + _KEY):
        _r = _gate_clean_env(_repo, _push_line(_head, _ref), _hooks)
        _expect_blocked("credential as a ref name %s (%s)" % (_ref[:10], _state), _r,
                        "REF NAME")


def _log_config_case(label, files, setup, marker, hooks=None):
    repo, _ = _mk_repo_bytes(files)
    sha = setup(repo) or _rgit(repo, "rev-parse", "HEAD")
    _expect_blocked(label, _gate_clean_env(repo, _push_line(sha), hooks or E2E_HOOKS_ACTIVE),
                    marker)


def _set_output_encoding(repo):
    _rgit(repo, "commit", "-q", "--amend", "-m", "zephyr corp")
    _rgit(repo, "config", "i18n.logOutputEncoding", "UTF-16")


def _set_mailmap(repo):
    _rgit(repo, "commit", "-q", "--amend", "-m", "x",
          "--author", "zephyr corp <z@example.invalid>")
    with open(os.path.join(repo, ".git", "mm"), "w", encoding="utf-8") as fh:
        fh.write("Other <o@example.invalid> <z@example.invalid>\n")
    _rgit(repo, "config", "mailmap.file", os.path.join(repo, ".git", "mm"))


def _orphan_root(repo):
    _rgit(repo, "checkout", "-q", "--orphan", "orph")
    _rgit(repo, "commit", "-qm", "x")
    _rgit(repo, "config", "log.showRoot", "false")


def _graft_away(repo):
    """One commit adds the term, the next removes it; a graft hides the first from local git."""
    bad = _rgit(repo, "rev-parse", "HEAD")
    _rgit(repo, "rm", "-q", "notes.md")
    with open(os.path.join(repo, "ok.md"), "w", encoding="utf-8") as fh:
        fh.write("quarterly summary\n")
    _rgit(repo, "add", "-A")
    _rgit(repo, "commit", "-qm", "clean")
    tip = _rgit(repo, "rev-parse", "HEAD")
    with open(os.path.join(repo, ".git", "info", "grafts"), "w", encoding="utf-8") as fh:
        fh.write("%s %s\n" % (tip, _rgit(repo, "rev-parse", "refs/remotes/origin/main")))
    assert bad != tip


_log_config_case("log output encoding setting", {"ok.md": b"fine\n"}, _set_output_encoding,
                 "found in the HISTORY")
_log_config_case("mailmap.file setting", {"ok.md": b"fine\n"}, _set_mailmap, "found in the HISTORY")
_log_config_case("showRoot=false, .gz in an orphan root", {"a.gz": _gz("zephyr corp")},
                 _orphan_root, "COMPRESSED")
_log_config_case("grafts file", {"notes.md": b"zephyr corp teaser\n"}, _graft_away,
                 "found in the HISTORY")

# The private-figure rules reach tag messages, tagged blobs and commit headers too.
_figdir = tempfile.mkdtemp(prefix="pps-fig-")
_e2e_dirs.append(_figdir)
_fig_env = {}
for _name, _var, _doc in (
        ("rct.json", "ORA_RCT_LEAK_DENYLIST", {"values": [], "strings": ["SYNTH-RCT-FIGURE"]}),
        ("exp.json", "ORA_EXPOSURE_DENYLIST", {"strings": ["SYNTH-DEBT-FIGURE"]})):
    with open(os.path.join(_figdir, _name), "w", encoding="utf-8") as _fh:
        json.dump(_doc, _fh)
    _fig_env[_var] = os.path.join(_figdir, _name)
_saved_env = {k: os.environ.get(k) for k in _fig_env}
os.environ.update(_fig_env)
for _fig, _marker in (("SYNTH-RCT-FIGURE", "RCT replacement-cost figure"), ("SYNTH-DEBT-FIGURE", "debt")):
    _repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
    for _lbl, _sha in _objects_with(_repo, "n %s\n" % _fig).items():
        _r = _gate_clean_env(_repo, _push_line(_sha, "refs/tags/x"), E2E_HOOKS)
        expect("%s: %s figure -> blocked, not echoed" % (_lbl, _marker),
               _r.returncode == 1 and _marker in _r.stderr and _fig not in _r.stderr,
               "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))
    _r = _gate_clean_env(_repo, _push_line(_raw_commit(_repo, extra=[_mergetag(_fig)])),
                         E2E_HOOKS)
    expect("mergetag header: %s figure -> blocked, not echoed" % _marker,
           _r.returncode == 1 and _marker in _r.stderr and _fig not in _r.stderr,
           "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))
for _k, _v in _saved_env.items():
    if _v is None:
        os.environ.pop(_k, None)
    else:
        os.environ[_k] = _v

# --- Review round: encodings, machine-written lines, ordinary ref names ----------------
def _literal_commit(repo, message_bytes, extra=()):
    head = _rgit(repo, "rev-parse", "HEAD")
    lines = ["tree %s" % _rgit(repo, "rev-parse", "HEAD^{tree}"), "parent %s" % head,
             "author t <t@example.invalid> 1700000000 +0000",
             "committer t <t@example.invalid> 1700000000 +0000"] + list(extra)
    sha = _rgit(repo, "hash-object", "--literally", "-w", "-t", "commit", "--stdin",
                data=("\n".join(lines) + "\n\n").encode() + message_bytes)
    _rgit(repo, "update-ref", "HEAD", sha)
    return sha


for _enc in ("utf-16-le", "utf-16-be", "utf-16"):
    _repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
    _sha = _literal_commit(_repo, "zephyr corp teaser\n".encode(_enc))
    _expect_blocked("short %s commit message" % _enc,
                    _gate_clean_env(_repo, _push_line(_sha), E2E_HOOKS_ACTIVE),
                    "found in the HISTORY")

_accent_hooks = _build_e2e_hooks({"synthetic_deal": {"active": True, "always": ["caf\u00e9 zephyr"]}})
_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_sha = _literal_commit(_repo, "caf\u00e9 zephyr\n".encode("latin-1"), ["encoding ISO-8859-1"])
_rgit(_repo, "config", "i18n.logOutputEncoding", "ISO-8859-1")
_expect_blocked("latin-1 message with a latin-1 output setting",
                _gate_clean_env(_repo, _push_line(_sha), _accent_hooks), "found in the HISTORY")

# Signature base64 and object ids are machine-written: they are not a term, anchor or figure.
_sig = ["gpgsig -----BEGIN PGP SIGNATURE-----", " ",
        " iQIzBAABCAAdFiEEqzvAbCdEfGhIjKlMnOpQrStUvWxYz0123456789AbCdEfGh",
        " =AbCd", " -----END PGP SIGNATURE-----"]
_anchored_hooks = _build_e2e_hooks({"synthetic_deal": {
    "active": True, "context": ["zephyr corp"], "context_requires_any": ["qzv"]}})
_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_r = _gate_clean_env(_repo, _push_line(_raw_commit(_repo, extra=_sig, message="zephyr corp")),
                     _anchored_hooks)
expect("signature base64 is not an anchor", _r.returncode == 0,
       "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))

_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_head = _rgit(_repo, "rev-parse", "HEAD")
_hex_env = os.path.join(_figdir, "hex.json")
with open(_hex_env, "w", encoding="utf-8") as _fh:
    json.dump({"strings": [_head]}, _fh)
_saved = os.environ.get("ORA_EXPOSURE_DENYLIST")
os.environ["ORA_EXPOSURE_DENYLIST"] = _hex_env
_r = _gate_clean_env(_repo, _push_line(_raw_commit(_repo)), E2E_HOOKS)
expect("an object id in a commit header is not a figure", _r.returncode == 0,
       "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))
if _saved is None:
    os.environ.pop("ORA_EXPOSURE_DENYLIST", None)
else:
    os.environ["ORA_EXPOSURE_DENYLIST"] = _saved

_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_head = _rgit(_repo, "rev-parse", "HEAD")
for _ref in ("refs/heads/fix/sk-ant-pattern-gap", "refs/heads/docs/rotate-sk-ant-key-notes"):
    _r = _gate_clean_env(_repo, _push_line(_head, _ref), E2E_HOOKS)
    expect("ordinary ref name %s is allowed" % _ref, _r.returncode == 0,
           "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))
for _ref in ("refs/heads/feature_" + _KEY, "refs/tags/v1_AKIA" + "Q" * 16):
    _r = _gate_clean_env(_repo, _push_line(_head, _ref), E2E_HOOKS)
    expect("key after an underscore in %s is blocked, not echoed" % _ref[:14],
           _r.returncode == 1 and "REF NAME" in _r.stderr and _ref not in _r.stderr,
           "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))

# Armor lines alone hide nothing: only full-width signature lines in a commit header are skipped.
_BEGIN, _END = "-----BEGIN PGP SIGNATURE-----", "-----END PGP SIGNATURE-----"
_saved = os.environ.get("ORA_EXPOSURE_DENYLIST")
os.environ["ORA_EXPOSURE_DENYLIST"] = os.path.join(_figdir, "num.json")
with open(os.environ["ORA_EXPOSURE_DENYLIST"], "w", encoding="utf-8") as _fh:
    json.dump({"strings": ["7654321"]}, _fh)
_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_armored = "%s\nloan\n7654321\n%s\n" % (_BEGIN, _END)
for _lbl, _sha in _objects_with(_repo, _armored).items():
    _r = _gate_clean_env(_repo, _push_line(_sha, "refs/tags/x"), E2E_HOOKS)
    _expect_blocked_figure = _r.returncode == 1 and "debt figure" in _r.stderr
    expect("%s: figure between armor lines -> blocked" % _lbl, _expect_blocked_figure,
           "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))
if _saved is None:
    os.environ.pop("ORA_EXPOSURE_DENYLIST", None)
else:
    os.environ["ORA_EXPOSURE_DENYLIST"] = _saved

_word_hooks = _build_e2e_hooks({"synthetic_deal": {"active": True, "always": ["zephyr"]}})
for _lbl, _inner in (("armor lines only", [" zephyr"]),
                     ("a real signature line then a word", [" " + "A" * 64, " x zephyr"])):
    _repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
    _extra = ["x-note " + _BEGIN] + _inner + [" " + _END]
    _r = _gate_clean_env(_repo, _push_line(_raw_commit(_repo, extra=_extra)), _word_hooks)
    _expect_blocked("one-word term in a header, %s" % _lbl, _r, "found in the HISTORY")

_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_x509 = ["gpgsig -----BEGIN SIGNED MESSAGE-----", " " + "MIIqzv" + "A" * 58, " AbCd",
         " -----END SIGNED MESSAGE-----"]
_r = _gate_clean_env(_repo, _push_line(_raw_commit(_repo, extra=_x509, message="zephyr corp")),
                     _anchored_hooks)
expect("X.509 signature base64 is not an anchor", _r.returncode == 0,
       "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))

_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_sha = _literal_commit(_repo, "zephyr corp\n".encode("utf-16-le")
                       + b"\nSigned-off-by: t <t@example.invalid>\n" * 3)
_expect_blocked("short UTF-16 message with ASCII trailers",
                _gate_clean_env(_repo, _push_line(_sha), E2E_HOOKS_ACTIVE), "found in the HISTORY")

_repo, _ = _mk_repo_bytes({"base.txt": b"clean base\n"})
_head = _rgit(_repo, "rev-parse", "HEAD")
for _key in ("github_pat_" + "a1" * 20, "ntn_" + "a1" * 24, "sbp_" + "a1" * 20,
             "pat-" + "na1-1a2b3c4d-1a2b-3c4d-5e6f-" + "1a2b3c4d5e6f"):
    if not pps._sp.scan_text(_key):
        expect("fixture %s is a recognised key shape" % _key[:6], False)
        continue
    _r = _gate_clean_env(_repo, _push_line(_head, "refs/heads/x_" + _key), E2E_HOOKS)
    expect("%s after an underscore in a ref name -> blocked, not echoed" % _key[:6],
           _r.returncode == 1 and "REF NAME" in _r.stderr and _key not in _r.stderr,
           "rc=%s err=%s" % (_r.returncode, _r.stderr[:300]))

passed = sum(1 for ok, _ in results if ok)
print("\ngit-prepush-scan tests: %d/%d passed" % (passed, len(results)))
if passed != len(results):
    # A real failure is a FAIL even when end-to-end cases were also skipped: the
    # ENV-SKIP sentinel below must never mask a fixture regression.
    sys.exit(1)
if gate_skipped:
    print("CANNOT RUN: %d end-to-end case(s) need the live hooks/confidential-terms.json "
          "(unreadable here and in the main worktree); all %d other assertions passed. "
          "Skipped: %s" % (len(gate_skipped), len(results), "; ".join(gate_skipped)))
    sys.exit(1)
sys.exit(0)
