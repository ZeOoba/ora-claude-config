"""Tests for hooks/lib/terms_resolver.py and its wiring into BOTH Invariant 3 gates.

Audit 2026-11-23 #10 (dup-confidential-terms-loader-two-gates): confidentiality-guard.py and
git-prepush-confidential-scan.py each carried a copy-pasted roster resolver; a one-sided fix would
have made the gates resolve the roster differently. Both now call hooks/lib/terms_resolver.py.

Run: python test-terms-resolver.py   Stdlib only. ASCII-only. Synthetic data only.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

for _v in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
           "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
           "CONFIDENTIAL_TERMS_FILE_OVERRIDE"):  # the guard's test-only override would bypass the fallback
    os.environ.pop(_v, None)

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
results = []


def expect(label, cond, detail=""):
    results.append((bool(cond), label))
    print("  %s %s" % ("PASS" if cond else "FAIL:", label) + ("" if cond else " %s" % detail))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tr = _load("terms_resolver_t", os.path.join(HOOKS, "lib", "terms_resolver.py"))
guard = _load("confidentiality_guard_t", os.path.join(HOOKS, "confidentiality-guard.py"))
pps = _load("prepush_scan_t", os.path.join(HOOKS, "git-prepush-confidential-scan.py"))


def _git(*args, cwd=None):
    subprocess.run(["git"] + list(args), cwd=cwd, check=True, capture_output=True)


def norm(p):
    return os.path.normcase(os.path.abspath(p)) if p else p


tmp = tempfile.mkdtemp(prefix="terms-resolver-test-")
try:
    main = os.path.join(tmp, "main")
    os.makedirs(os.path.join(main, "hooks"))
    _git("init", "-q", main)
    _git("-C", main, "config", "user.email", "t@example.invalid")
    _git("-C", main, "config", "user.name", "t")
    with open(os.path.join(main, "hooks", "placeholder.py"), "w") as fh:
        fh.write("# synthetic\n")
    _git("-C", main, "add", "hooks/placeholder.py")
    _git("-C", main, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "seed")
    linked = os.path.join(tmp, "linked")
    _git("-C", main, "worktree", "add", "-q", linked, "-b", "t-branch")
    main_terms = os.path.join(main, "hooks", "confidential-terms.json")
    linked_hooks = os.path.join(linked, "hooks")
    linked_terms = os.path.join(linked_hooks, "confidential-terms.json")
    outside = os.path.join(tmp, "not-a-repo", "hooks")
    os.makedirs(outside)

    # --- the shared module ------------------------------------------------------------------
    expect("resolver: a linked worktree falls back to the MAIN worktree's roster",
           norm(tr.main_worktree_terms_file(linked_hooks, linked_terms)) == norm(main_terms),
           tr.main_worktree_terms_file(linked_hooks, linked_terms))
    expect("resolver: the main worktree itself has no separate fallback (same file -> None)",
           tr.main_worktree_terms_file(os.path.join(main, "hooks"), main_terms) is None)
    expect("resolver: outside any git repo -> None", tr.main_worktree_terms_file(outside, os.path.join(outside, "c.json")) is None)
    expect("resolver: git_common_dir is absolute and shared by both worktrees",
           norm(tr.git_common_dir(linked_hooks)) == norm(tr.git_common_dir(os.path.join(main, "hooks"))))

    # --- both gates are wired to it and agree -----------------------------------------------
    for mod, label in ((guard, "confidentiality-guard"), (pps, "pre-push scan")):
        saved = (mod.HOOK_DIR, mod.TERMS_FILE)
        try:
            mod.HOOK_DIR, mod.TERMS_FILE = linked_hooks, linked_terms
            got = mod._main_worktree_terms_file()
        finally:
            mod.HOOK_DIR, mod.TERMS_FILE = saved
        expect("%s: resolves the same fallback as the shared module" % label, norm(got) == norm(main_terms), got)
        expect("%s: uses hooks/lib/terms_resolver (no private copy)" % label,
               mod._terms_resolver is not None and not hasattr(mod, "_git_common_dir"))
    for path, label in ((os.path.join(HOOKS, "confidentiality-guard.py"), "confidentiality-guard"),
                        (os.path.join(HOOKS, "git-prepush-confidential-scan.py"), "pre-push scan")):
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        # A code call, not a docstring mention: "--git-common-dir" as a quoted argv element.
        expect("%s: source runs no `rev-parse --git-common-dir` of its own" % label,
               not re.search(r"""["']--git-common-dir["']""", src), label)

    # --- the module unavailable: still fail-closed in both gates -----------------------------
    with open(main_terms, "w", encoding="utf-8") as fh:
        json.dump({"synthetic_deal": {"active": True, "always": ["zephyr corp"]}}, fh)
    for mod, label in ((guard, "confidentiality-guard"), (pps, "pre-push scan")):
        saved = (mod.HOOK_DIR, mod.TERMS_FILE, mod._terms_resolver)
        try:
            mod.HOOK_DIR, mod.TERMS_FILE = linked_hooks, linked_terms
            reached = mod.load_terms()
            mod._terms_resolver = None
            if mod is guard:
                try:
                    mod.load_terms()
                    blocked = False
                except Exception:
                    blocked = True  # main() catches this and fails closed
            else:
                blocked = mod.load_terms() is None  # main() blocks on None
        finally:
            mod.HOOK_DIR, mod.TERMS_FILE, mod._terms_resolver = saved
        expect("%s: with the resolver, a linked worktree reads the main roster" % label, reached)
        expect("%s: without the resolver, an unreadable local roster still fails closed" % label, blocked)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

passed = sum(1 for ok, _ in results if ok)
print("\nterms-resolver tests: %d/%d passed" % (passed, len(results)))
sys.exit(0 if passed == len(results) else 1)
