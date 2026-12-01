#!/usr/bin/env python3
"""Safe, unattended merge-forward sync for a repo with a declared canonical
branch (open-items-tracker.md#OI-249, candidate (a)).

WHY: the primary `~/.claude` checkout sat on `feat/model-canary-probe-step25`
for weeks, was merged into `main` once (2026-08-23) without its own HEAD ever
moving back, and re-diverged to 40+ commits behind -- found three times by
accident. `cross-repo-wip-scan.py` (candidate (c), landed same day) now
DETECTS that drift on a weekly cadence. This script is the paired CORRECTOR:
it keeps the checkout's current branch merged forward with `origin/main` so
drift never has the chance to compound, WITHOUT ever requiring the checkout
to be clean first (unlike actually switching HEAD to `main`, which is what
"resolved" this twice before without fixing anything).

SAFETY MODEL -- this repo is shared across a dozen+ concurrent sessions, so
every step is designed to either land a clean merge commit or leave the
checkout in EXACTLY the state it was found in. The one deliberate exception: the
M51 commit-tree/CAS failure paths leave the checkout mid-merge (reported ERROR;
later runs report BLOCKED_OP_IN_PROGRESS) rather than abort, because an abort
would destroy another session's staged work -- a human resolves those.

  0a. Refuse if a merge, cherry-pick, revert, rebase, paused cherry-pick/revert
      sequence or bisect is ALREADY in progress (MERGE_HEAD / CHERRY_PICK_HEAD /
      REVERT_HEAD / rebase-merge / rebase-apply / sequencer / BISECT_START). A
      marker that cannot be checked (rev-parse exit other than 0 or 1) counts
      as in progress. Re-checked immediately before step 4's merge, because the
      fetch opens a window for another session to start one.
      BLOCKED_OP_IN_PROGRESS -- and never abort it: it may be another session's
      half-resolved conflict, or this script's own stranded merge from a run
      that died between merge and commit. Before this check (PR #193 review,
      2026-09-12) such a state has staged content, so it fell through to step 1
      and was misreported as a routine, silent BLOCKED_STAGED indefinitely.
  0b. Refuse if a live work claim (hooks/lib/claim_work.py) other than this
      task's own `sched-repo-housekeeping` overlaps this repo, or declares no
      paths and so cannot
      be proven disjoint. BLOCKED_CLAIMED. A merge forward rewrites arbitrary
      tracked paths, so any declared work inside the repo is contended. The
      task's own STEP 0 claim cannot enforce this: cross-slug claims only WARN,
      and claim_work's cross-slug check is one-directional. An unloadable
      claim_work is ERROR -- a safety check that cannot run is not a pass.
  1. Refuse to run at all if the index already has ANYTHING staged
     (`git diff --cached` non-empty). A bare `git commit` after the merge
     would sweep that stranger's staged content into the merge commit --
     the exact hazard documented in feedback_git_index_is_shared_state.md,
     and one this session hit for real (another session's staged
     hooks/eos-review-gate.py) while triaging this very repo. BLOCKED_STAGED,
     never attempted.
  2. `git fetch origin <canonical>` -- read-only against the working tree,
     only updates the remote-tracking ref.
  3. If HEAD is already 0 commits behind `origin/<canonical>`: NOOP_CLEAN,
     nothing to do.
  3b. Compute the overlap READ-ONLY (added 2026-09-21): `git status --porcelain=v2
      -z --untracked-files=all` (tracked + untracked dirty paths) plus
      assume-unchanged / on-disk skip-worktree entries (`ls-files -v`; invisible to
      status, but git still refuses over them), intersected with the paths the
      merge would change (`git merge-tree --write-tree --name-only -z HEAD <sha>`:
      its result tree diffed against HEAD PLUS its conflicted-path list -- a
      modify/delete or binary conflict keeps HEAD's version in the result tree, so
      the diff alone misses it and the merge's --abort then REVERTED the dirty
      edit; fallback `HEAD...<sha>`), matching across directory
      boundaries and case-insensitively. Any overlap -> BLOCKED_DIRTY_OVERLAP with
      those paths, and `git merge` is NEVER invoked. Why: on a branch with its own
      commits, a refused `git merge` (ort, "would be overwritten") rewrites EVERY
      dirty tracked file -- content kept, but new mtime and LF->CRLF under
      core.autocrlf=true -- including files that do not overlap. The live 16:47
      run on 2026-09-21 did this to all 50 modified files in ~/.claude, resetting
      dirty-tree-triage's mtime settlement and breaking live sessions' Read->Edit.
      If the overlap cannot be computed: ERROR, never a blind merge.
  4. Attempt `git merge --no-commit --no-ff origin/<canonical>`.
       - Exit 0 (no conflicts): HEAD is pinned once (head0) and the expected
         merge tree E is precomputed on it with `merge-tree --write-tree`.
         When E is known it is ALWAYS committed directly (`commit-tree` with
         parents head0 + target, `update-ref` CAS on head0, `merge --quit`);
         the index/worktree are NEVER touched, so anything another session
         staged stays staged (foreign_staged_preserved) and is never swept in,
         and a HEAD that moved makes the CAS fail. Any failure there -> ERROR
         with the merge left in progress, no abort/reset. E unavailable
         (merge-tree failed or reported conflicts) -> legacy bare
         `git commit --no-edit`, recheck=unavailable. MERGED, report the new sha and how many
         commits it closed. If the legacy COMMIT fails (routinely: a concurrent
         session's git command holding .git/index.lock at that instant), the
         merge is ABORTED and verified gone before returning ERROR. Before
         this fix it returned ERROR with MERGE_HEAD still present, leaving the
         shared checkout mid-merge -- every other session's pathspec commit
         then failed with "cannot do a partial commit during a merge".
       - Exit != 0 and git REFUSED to start ("have not concluded", "unmerged
         files", "unresolved conflict"), or MERGE_HEAD is unverifiable or names
         anything but the origin/<canonical> sha this run merged: the merge is
         not provably this run's. BLOCKED_OP_IN_PROGRESS, never aborted. The
         adversarial review of the first fix reproduced a session's merge that
         started during the fetch being aborted, destroying its staged resolution.
       - Exit != 0 with THIS run's MERGE_HEAD present: a REAL textual conflict.
         `git merge --abort` immediately, fully restoring the pre-merge
         state (working tree, index, HEAD all untouched) -- this is the one
         shape that genuinely needs a human. BLOCKED_CONFLICT, never left
         mid-merge for someone else to trip over.
       Every abort is retried (a lock holder is usually a short-lived git
       command) and then VERIFIED: `merge_aborted` reports whether MERGE_HEAD
       is actually gone, and a failed abort says "LEFT MID-MERGE" in `detail`
       rather than claiming the tree was restored.
       - Exit != 0 with no MERGE_HEAD: git refused (uncommitted local changes
         overlap the incoming diff in a way 3b did not see, e.g. a file dirtied
         between 3b and the merge). FALLBACK only -- the ordinary overlap case
         is caught by 3b. Nothing to abort, but dirty files may have been
         re-written (see 3b). BLOCKED_DIRTY_OVERLAP. If git named NO overlapping path (e.g. a
         stale .git/index.lock, which blocks every session's commits) it is
         ERROR instead, so it alarms rather than passing as routine.

Never runs `git add -A`, never touches any path outside the merge/commit it
performs, never resets/rebases/force-anything. Detection-only companion:
cross-repo-wip-scan.py (weekly, alarms on drift regardless of whether this
script could act on it).

  python maintenance/checkout-merge-forward.py                # ~/.claude, main
  python maintenance/checkout-merge-forward.py --repo <path> --canonical main
  python maintenance/checkout-merge-forward.py --json
  python maintenance/checkout-merge-forward.py --json --state-file <path>
  python maintenance/checkout-merge-forward.py --report [--json]
    read-only: lists EVERY blocker (in-progress op, live claims, staged paths, dirty overlap)
    in one pass instead of stopping at the first; never merges, never writes the state file.
    Exit 0 = would merge or nothing to merge, 1 = blocked, 2 = error.

BLOCKED DIAGNOSTICS (added 2026-09-12): on BLOCKED_DIRTY_OVERLAP the result
carries `blocked_paths` -- every path git named under its "would be
overwritten by merge" headers (tracked-modified and untracked alike) -- and
`detail` has git's LF->CRLF `warning:` lines stripped. Before this, the
500-char detail cap was consumed entirely by those warnings on the live
checkout, so the run never said WHICH files blocked it.

STATE FILE (added 2026-09-12): `--state-file` makes this script the sole
writer of the corrector's last-run record (previously hand-written by the
scheduled task). Beyond the legacy lastRun/status/commitsMerged/sha keys it
keeps `consecutiveUnsynced` (runs in a row that did not end MERGED or
NOOP_CLEAN -- reset to 0 by either), `unsyncedSince` (first run of the
current streak) and `blockedPaths`. A blocked result is routine for any ONE
day; a long streak means drift is compounding with nothing correcting it.
cross-repo-wip-scan.py reads this file weekly and escalates past its
threshold -- the threshold lives there, not here (one fact, one home).

STREAK ALARM (added 2026-09-12): the weekly check can sit a full week behind
the streak it reports. With --state-file, the JSON also carries
`streak_alarm`, true on the STREAK_ALARM_RUNS-th consecutive unsynced run and
then every STREAK_ALARM_REPEAT_RUNS runs after that. The scheduled task emails
on it, so a two-week pin reaches the inbox. The thresholds express ELAPSED TIME:
14 / 7 runs while the task was daily, and 2 / 1 since it went weekly (Fri) on
2026-09-22. That still means "alarm at two weeks pinned, then weekly". Re-derive
both numbers if the cadence changes again.
Without --state-file the streak is unmeasured and `streak_alarm` is false.

Exit 0 = MERGED or NOOP_CLEAN (nothing needed doing). Exit 1 = BLOCKED_*
(needs a human, or was already blocked before this script touched anything).
Exit 2 = usage/tooling error (bad --repo, git missing, etc).
"""
import argparse
import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys
import time

DEFAULT_REPO = r"C:\Users\Owner\.claude"
DEFAULT_CANONICAL = "main"
# PR 476 / OI-409: the memory folder is LOCAL-ONLY (gitignored, untracked) in this public
# repo; an incoming commit that tracks anything under it must never be merged. Same
# constant as hooks/destructive-git-guard.py MEMORY_REL.
MEMORY_REL = "projects/C--Users-Owner-OneDrive---Oxford-Capital-Partners/memory"
# Names that mark a file as secret or local-only wherever it sits (the destructive guard's
# sensitive-name family plus the `*.local.*` convention used by contacts.local.md etc.).
LOCAL_ONLY_NAME_RE = re.compile(r"(credentials|\.env|password|confidential-terms|\.local\.)",
                                re.I)
SYNCED_STATUSES = ("MERGED", "NOOP_CLEAN")
# Second header: origin turns a tracked directory into a file while local
# untracked files sit inside it.
_OVERLAP_HEADERS = ("would be overwritten by merge:",
                    "would lose untracked files in them:")
STREAK_ALARM_RUNS = 2          # weekly cadence since 2026-09-22: 2 unsynced runs = 14 days since the last successful sync
STREAK_ALARM_REPEAT_RUNS = 1   # then every weekly run (was 7 daily runs = 7 days)

# In-progress operation markers (step 0a): refs, then git-path files/directories.
IN_PROGRESS_REFS = (("MERGE_HEAD", "merge"), ("CHERRY_PICK_HEAD", "cherry-pick"),
                    ("REVERT_HEAD", "revert"))
# Marker files/dirs under the git dir. `sequencer` covers a paused multi-commit
# cherry-pick/revert whose CHERRY_PICK_HEAD is already gone; BISECT_START a bisect.
IN_PROGRESS_PATHS = (("rebase-merge", "rebase"), ("rebase-apply", "rebase-apply"),
                     ("sequencer", "cherry-pick/revert sequence"), ("BISECT_START", "bisect"))

# `git merge` stderr when it REFUSES to start because an operation already exists.
# The merge then created nothing of its own, so there is nothing for this run to abort.
MERGE_REFUSAL_MARKERS = ("have not concluded", "unmerged files", "unresolved conflict")

# Abort retry (step 4): the usual lock holder is a short-lived git command.
ABORT_ATTEMPTS = 5
ABORT_RETRY_SECONDS = 1.0

# Work-claim gate (step 0b). The claims module lives in this same tree; the
# claims DIRECTORY is claim_work.CLAIMS_DIR (the live, machine-wide one) unless
# the test seam overrides it.
CLAIM_WORK_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "hooks", "lib", "claim_work.py")
CLAIMS_DIR_OVERRIDE = None
# Only THIS task's own STEP 0 claim is ignored. Other unattended tasks also claim
# under `sched-<slug>` and may be writing into this repo, so a prefix match would
# wave their work through.
OWN_CLAIM_SLUG = "sched-repo-housekeeping"


def streak_alarm(consecutive_unsynced):
    """True at the STREAK_ALARM_RUNS-th consecutive unsynced run, then every
    STREAK_ALARM_REPEAT_RUNS-th after (two weeks pinned, then weekly)."""
    if not isinstance(consecutive_unsynced, int) or consecutive_unsynced < STREAK_ALARM_RUNS:
        return False
    return (consecutive_unsynced - STREAK_ALARM_RUNS) % STREAK_ALARM_REPEAT_RUNS == 0


def parse_overlap_paths(git_output):
    """Paths git lists under each 'would be overwritten by merge:' header
    (tracked-modified and untracked variants), in order, de-duplicated.
    Listed paths are tab/space-indented; the first unindented line ends a
    block."""
    paths, in_block = [], False
    for line in (git_output or "").splitlines():
        if any(h in line for h in _OVERLAP_HEADERS):
            in_block = True
            continue
        if in_block and line[:1] in ("\t", " ") and line.strip():
            p = line.strip()
            if p not in paths:
                paths.append(p)
            continue
        in_block = False
    return paths


# `git status --porcelain=v2 -z` field count before the path, per entry type. v2, not
# v1: v1's first entry starts with a space (" M path") that _git's strip() would eat.
_V2_PATH_FIELD = {"1": 8, "2": 9, "u": 10, "?": 1}


def parse_porcelain_v2_z(text):
    """Paths from `git status --porcelain=v2 -z`. A rename/copy ("2") entry is followed
    by a second NUL field (its source path); both are returned."""
    fields, paths, i = (text or "").split("\0"), [], 0
    while i < len(fields):
        f = fields[i]
        i += 1
        n = _V2_PATH_FIELD.get(f[:1])
        if n is None:
            continue
        parts = f.split(" ", n)
        if len(parts) > n:
            paths.append(parts[n])
        if f[:1] == "2":
            if i < len(fields) and fields[i]:
                paths.append(fields[i])
            i += 1
    return paths


def overlapping_paths(dirty, changed):
    """Dirty paths that equal a changed path or sit on either side of a directory
    boundary with one (origin turns dir->file, or adds under an untracked dir).
    Case-insensitive: a false block is safe, a missed one rewrites the tree."""
    ch = [c.casefold() for c in changed]
    hits = []
    for d in dirty:
        dc = d.casefold()
        if any(dc == c or dc.startswith(c + "/") or c.startswith(dc + "/") for c in ch):
            if d not in hits:
                hits.append(d)
    return hits


def incoming_paths(repo, target_sha):
    """Paths the merge of target_sha into HEAD would change, computed without touching
    the index or working tree, or None if it cannot be computed. `merge-tree
    --write-tree` (git >= 2.38) gives the real result tree -- exit 1 only means
    conflicts, and the tree is still written. Fallback: merge-base..target, a
    superset (it also lists changes HEAD already has)."""
    rc, out, _ = _git(["merge-tree", "--write-tree", "--name-only", "-z", "HEAD", target_sha], repo)
    fields = out.split("\0") if rc in (0, 1) and out else [""]
    tree, conflicted = fields[0].strip(), []
    # Conflicted paths follow the tree id up to an empty field. They MUST be added: for
    # modify/delete or binary conflicts the result tree keeps HEAD's version, so the diff
    # below omits them -- and the merge's `--abort` then reverts a dirty edit there.
    for f in fields[1:]:
        if not f:
            break
        conflicted.append(f)
    if tree:
        rc, names, _ = _git(["diff", "--name-only", "--no-renames", "-z", "HEAD", tree], repo)
    else:
        rc, names, _ = _git(["diff", "--name-only", "--no-renames", "-z",
                             "HEAD...%s" % target_sha], repo)
    if rc != 0:
        return None
    return [n for n in names.split("\0") if n] + conflicted


def ignored_paths(repo, paths):
    """The subset of `paths` git's ignore rules match (`check-ignore --no-index`, so a path
    is judged by the rules alone, tracked or not), or None when check-ignore fails.
    NUL-separated both ways: newline stdin is CRLF-translated on Windows."""
    if not paths:
        return set()
    try:
        p = subprocess.run(
            ["git", "check-ignore", "--no-index", "-z", "--stdin"], cwd=repo,
            input="\0".join(paths) + "\0", capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
            env=dict(os.environ, LC_ALL="C", LANGUAGE="C"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode not in (0, 1):  # 1 = nothing ignored
        return None
    return set(x for x in (p.stdout or "").split("\0") if x)


def _under_memory(path):
    """Case-insensitively under the memory folder: on Windows (core.ignorecase) git writes
    `PROJECTS/.../Memory/x.md` into the same local folder (merge gate R2-04)."""
    return path.casefold().startswith(MEMORY_REL.casefold() + "/")


def _local_only_location(path):
    """A path that must stay local-only in this public repo: anything under the memory
    folder, or a file whose NAME marks it as secret/local (same family as the destructive
    guard's sensitive-name rule, plus the `*.local.*` convention)."""
    return _under_memory(path) or bool(LOCAL_ONLY_NAME_RE.search(path.rsplit("/", 1)[-1]))


def untracked_incoming(repo, incoming):
    """Incoming paths the merge would write over or newly track without `git status` ever
    showing local work there, de-duplicated, or None when the tracked or ignored set cannot
    be read. Read-only. Blocks on, for each incoming path not tracked here:
      * the path present on disk (untracked, including ignored);
      * the path under the local-only memory folder, even when absent locally -- the merge
        would re-track memory in this public repo -- and a local-only-NAMED path the local
        ignore rules cover, also when absent. For these, judging the path and the rules
        rather than the disk closes the race with a file created between this check and
        the merge, as long as the ignore rules themselves do not change in that window;
      * a parent directory of it present on disk as an untracked FILE -- the incoming
        directory displaces it (OI-409).
    Any OTHER ignored-but-absent incoming path is ordinary history in this default-deny
    repo (a new file plus its `!` rule, a force-added archive): blocking it would pin the
    checkout for good, since the local rules only change when a merge lands."""
    rc, out, _ = _git(["ls-files", "-z", "--full-name"], repo)
    if rc != 0:
        return None
    tracked = set(p for p in out.split("\0") if p)
    candidates = [p for p in incoming if p not in tracked]
    ignored = ignored_paths(repo, [p for p in candidates if _local_only_location(p)])
    if ignored is None:
        return None
    hits = []

    def add(p):
        if p not in hits:
            hits.append(p)

    for p in candidates:
        if (_under_memory(p) or p in ignored
                or os.path.lexists(os.path.join(repo, *p.split("/")))):
            add(p)
        parts = p.split("/")
        for i in range(1, len(parts)):
            parent = "/".join(parts[:i])
            if parent in tracked:
                continue  # a tracked file there is git's own conflict, visible to it
            fp = os.path.join(repo, *parts[:i])
            if os.path.islink(fp) or (os.path.lexists(fp) and not os.path.isdir(fp)):
                add(parent)
                break
    return hits


def expected_merge_tree(repo, head0, target_sha):
    """Tree sha of the CLEAN merge of target_sha into the pinned commit head0 (never the
    symbolic HEAD), computed without touching the index or working tree, or None
    (merge-tree failed, e.g. git < 2.38, or it reported conflicts the real merge may
    still resolve)."""
    rc, out, _ = _git(["merge-tree", "--write-tree", head0, target_sha], repo)
    if rc != 0 or not out:
        return None
    first = out.splitlines()[0].strip()
    if len(first) in (40, 64) and all(c in "0123456789abcdef" for c in first.lower()):
        return first
    return None


def _commit_expected_tree(repo, head0, exp, target_sha, msg):
    """Commit the expected merge tree `exp` as the merge (parents head0 + target_sha)
    WITHOUT touching the index or worktree, CAS-advance HEAD from head0, then forget the
    merge state. Used for every clean merge, so a foreign stage can never be swept in
    and no abort is ever needed. MERGE_HEAD must still be OUR merge both before
    commit-tree and immediately before update-ref: otherwise another session aborted or
    reset it and the index/worktree no longer match `exp`. Returns (foreign staged paths,
    new commit sha, None) or (None, None, error). Never aborts or resets."""
    def ours():
        return ref_state(repo, "MERGE_HEAD") == ("present", target_sha)
    changed = ("merge state changed by another session (MERGE_HEAD no longer ours); HEAD NOT "
               "advanced, nothing aborted or reset")
    if not ours():  # early exit only; the load-bearing checks are the two below
        return None, None, changed
    rc, names, _ = _git(["diff", "--cached", "--name-only", "--no-renames", "-z", exp], repo)
    if rc != 0:
        return None, None, "diff against expected tree failed"
    foreign = sorted(p for p in names.split("\0") if p)
    rc, new, _ = _git(["commit-tree", exp, "-p", head0, "-p", target_sha, "-m", msg], repo)
    if rc != 0 or not new:
        return None, None, "commit-tree failed"
    if not ours():
        return None, None, changed
    rc, _, _ = _git(["update-ref", "-m", "merge-forward", "HEAD", new, head0], repo)
    if rc != 0:
        if ref_state(repo, "MERGE_HEAD")[0] == "present":
            return None, None, ("update-ref failed (HEAD moved off %s or ref locked); HEAD NOT "
                                "advanced" % head0[:12])
        return None, None, ("update-ref failed and another session concluded or aborted this "
                            "merge; verify HEAD/status")
    if not ours():
        return None, None, ("HEAD advanced to %s but MERGE_HEAD vanished (another session "
                            "aborted/reset the merge): index may hold a staged revert of the "
                            "incoming paths -- verify `git status` before any commit" % new[:12])
    rc, _, _ = _git(["merge", "--quit"], repo)
    state, _ = ref_state(repo, "MERGE_HEAD")
    if rc != 0 or state != "absent":
        return None, None, ("HEAD WAS advanced to %s but merge --quit failed: MERGE_HEAD/merge "
                            "state remains" % new[:12])
    return foreign, new, None


def hidden_dirty_paths(repo):
    """Index entries `git status` cannot see as dirty but `git merge` still refuses over:
    assume-unchanged (lowercase `ls-files -v` tag) always, skip-worktree (`S`) only when
    the file is present on disk (absent = ordinary sparse checkout). None on failure."""
    rc, out, _ = _git(["ls-files", "-v", "-z"], repo)
    if rc != 0:
        return None
    hits = []
    for f in out.split("\0"):
        if len(f) < 3 or f[1] != " ":
            continue
        tag, path = f[0], f[2:]
        if tag.islower() or (tag == "S" and os.path.lexists(os.path.join(repo, path))):
            hits.append(path)
    return hits


def _strip_warnings(text):
    return "\n".join(l for l in (text or "").splitlines()
                     if not l.startswith("warning:"))


def _git(args, repo):
    """(rc, stdout, stderr) -- never raises on a non-zero/missing git. Output is
    pinned to English (LC_ALL=C): the overlap headers and MERGE_REFUSAL_MARKERS
    are matched as text, and a translated refusal would read as this run's merge."""
    try:
        p = subprocess.run(
            ["git"] + args, cwd=repo, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
            env=dict(os.environ, LC_ALL="C", LANGUAGE="C"),
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def ref_state(repo, ref):
    """(state, sha) with state "present" / "absent" / "unknown". `rev-parse -q --verify`
    exits 1 ONLY for a missing ref; 127 (timeout/OSError) or 128 (fatal) prove nothing,
    and reading them as "absent" would report a mid-merge checkout as restored."""
    rc, sha, _ = _git(["rev-parse", "-q", "--verify", ref], repo)
    if rc == 0 and sha:
        return "present", sha
    if rc == 1:
        return "absent", None
    return "unknown", None


def in_progress_ops(repo):
    """Names of git operations already in progress in `repo` (step 0a). Fails closed:
    a marker that cannot be checked is reported as in progress ("... (unverifiable)")."""
    ops = []
    for ref, name in IN_PROGRESS_REFS:
        state, _ = ref_state(repo, ref)
        if state == "present":
            ops.append(name)
        elif state == "unknown":
            ops.append("%s (unverifiable)" % name)
    for sub, name in IN_PROGRESS_PATHS:
        rc, path, _ = _git(["rev-parse", "--git-path", sub], repo)
        if rc != 0 or not path:
            ops.append("%s (unverifiable)" % name)
            continue
        full = path if os.path.isabs(path) else os.path.join(repo, path)
        if os.path.exists(full):
            ops.append(name)
    return ops


def abort_merge(repo):
    """`git merge --abort`, retried, then VERIFIED. True only if MERGE_HEAD is
    provably gone afterwards -- never infer success from the abort's exit code,
    and never from a rev-parse that failed for some other reason."""
    for attempt in range(ABORT_ATTEMPTS):
        _git(["merge", "--abort"], repo)
        if ref_state(repo, "MERGE_HEAD")[0] == "absent":
            return True
        if attempt + 1 < ABORT_ATTEMPTS and ABORT_RETRY_SECONDS:
            time.sleep(ABORT_RETRY_SECONDS)
    return False


def _mid_merge_note(repo):
    return ("ABORT FAILED -- checkout LEFT MID-MERGE (MERGE_HEAD present); every "
            "session's pathspec commit will fail until someone runs `git merge --abort` "
            "in %s" % repo)


def blocking_claims(repo):
    """Live work claims (other than this task's own) that overlap `repo` or cannot be proven
    disjoint from it (step 0b). Raises if claim_work cannot be loaded -- the
    caller turns that into ERROR, because a safety gate that cannot run is not
    a pass. Uses claim_work.paths_conflict(), which checks BOTH directions and
    returns None (treated as blocking) for a claim that declares no paths."""
    spec = importlib.util.spec_from_file_location("claim_work_cmf", CLAIM_WORK_PATH)
    if spec is None or spec.loader is None:
        raise ImportError("cannot locate claim_work at %s" % CLAIM_WORK_PATH)
    cw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cw)
    claims_dir = CLAIMS_DIR_OVERRIDE or cw.CLAIMS_DIR
    hits = []
    for c in cw.read_active_claims(base_dir=claims_dir):
        slug = str(c.get("slug") or "")
        if slug == OWN_CLAIM_SLUG:
            continue  # this task's own STEP 0 claim, or a prior run's
        verdict = cw.paths_conflict([os.path.abspath(repo)], c.get("paths") or [])
        if verdict is False:
            continue
        hits.append({"slug": slug, "session_id": c.get("session_id"),
                     "reason": "overlaps repo" if verdict else "declares no paths"})
    return hits


def _op_in_progress(out, ops):
    out["status"] = "BLOCKED_OP_IN_PROGRESS"
    out["in_progress_ops"] = ops
    out["detail"] = ("a %s is already in progress -- left untouched (it may be another "
                     "session's, or a stranded run of this corrector); resolve or abort "
                     "it by hand" % " + ".join(ops))
    return out


def dirty_overlap_readonly(repo, target_sha):
    """(overlap_paths, error_detail). Overlap BEFORE merging, read-only. A refused `git merge`
    on a non-ff branch rewrites every dirty tracked file (new mtime, LF->CRLF under autocrlf)
    even though it keeps their content -- so when overlap is knowable, never invoke it."""
    rc, status_out, _ = _git(["status", "--porcelain=v2", "-z", "--untracked-files=all"], repo)
    hidden = hidden_dirty_paths(repo) if rc == 0 else None
    incoming = incoming_paths(repo, target_sha) if hidden is not None else None
    if incoming is None:
        return None, ("cannot compute the dirty/incoming overlap read-only (%s failed) "
                      "-- not merging" % ("git status" if rc != 0 else
                                          "ls-files" if hidden is None else "merge-tree/diff"))
    overlap = overlapping_paths(parse_porcelain_v2_z(status_out) + hidden, incoming)
    if not overlap:
        # PR 476 merge gate round 6: an incoming path that exists here as an UNTRACKED file
        # -- above all a git-ignored one, like the local-only memory folder -- is invisible to
        # `git status`, yet the merge writes over it (git treats ignored files as
        # expendable) and an abort then deletes it. Never invoke the merge over one.
        untracked = untracked_incoming(repo, incoming)
        if untracked is None:
            return None, ("cannot list tracked or ignored paths (ls-files/check-ignore "
                          "failed) -- not merging")
        overlap = untracked
    return overlap, None


def report(repo=None, canonical=None):
    """Read-only: list EVERY blocker sync() would stop on, in one pass, instead of the first.
    Never merges, never aborts, never writes the state file; the only write is `git fetch`
    (remote-tracking refs), as in sync(). 2026-12-01: three manual runs each surfaced one
    blocker in turn (dirty heartbeat, another session's staged file, a live claim)."""
    repo = repo or DEFAULT_REPO
    canonical = canonical or DEFAULT_CANONICAL
    rep = {"repo": repo, "canonical": canonical, "behind": None, "wouldMerge": False,
           "blockers": [], "errors": []}
    rc, _, err = _git(["rev-parse", "--git-dir"], repo)
    if rc != 0:
        rep["errors"].append("not a git repo: %s" % err)
        return rep
    ops = in_progress_ops(repo)
    if ops:
        rep["blockers"].append({"kind": "BLOCKED_OP_IN_PROGRESS", "detail": ", ".join(ops), "paths": None})
    try:
        claims = blocking_claims(repo)
    except Exception as e:  # noqa: BLE001
        rep["errors"].append("work-claim gate could not run (%s: %s)" % (type(e).__name__, e))
        claims = []
    if claims:
        rep["blockers"].append({"kind": "BLOCKED_CLAIMED", "claims": claims, "paths": None,
                                "detail": ", ".join("%s (%s, session %s)" % (c["slug"], c["reason"],
                                                    c.get("session_id")) for c in claims[:10])})
    rc, staged, _ = _git(["diff", "--cached", "--name-only"], repo)
    if rc != 0:
        rep["errors"].append("cannot read the index")
    elif staged:
        paths = staged.splitlines()
        rep["blockers"].append({"kind": "BLOCKED_STAGED", "paths": paths,
                                "detail": "%d staged path(s)" % len(paths)})
    rc, _, err = _git(["fetch", "origin", canonical], repo)
    if rc != 0:
        rep["errors"].append("fetch failed: %s" % err)
        return rep
    target = "origin/%s" % canonical
    rc, count_out, _ = _git(["rev-list", "--count", "HEAD..%s" % target], repo)
    rc2, target_sha, _ = _git(["rev-parse", "--verify", target], repo)
    if rc != 0 or not count_out.isdigit() or rc2 != 0:
        rep["errors"].append("cannot resolve or count %s" % target)
        return rep
    rep["behind"] = int(count_out)
    if rep["behind"] == 0:
        return rep
    overlap, err_detail = dirty_overlap_readonly(repo, target_sha)
    if err_detail:
        rep["errors"].append(err_detail)
    elif overlap:
        rep["blockers"].append({"kind": "BLOCKED_DIRTY_OVERLAP", "paths": overlap,
                                "detail": "%d local path(s) overlap %s" % (len(overlap), target)})
    rep["wouldMerge"] = not rep["blockers"] and not rep["errors"]
    return rep


def sync(repo=None, canonical=None):
    repo = repo or DEFAULT_REPO
    canonical = canonical or DEFAULT_CANONICAL
    out = {"repo": repo, "canonical": canonical, "status": None, "detail": None,
           "commits_merged": None, "sha": None, "blocked_paths": None,
           "merge_aborted": None, "in_progress_ops": None, "blocking_claims": None}

    rc, _, err = _git(["rev-parse", "--git-dir"], repo)
    if rc != 0:
        out["status"] = "ERROR"
        out["detail"] = "not a git repo: %s" % err
        return out

    ops = in_progress_ops(repo)
    if ops:
        return _op_in_progress(out, ops)

    try:
        claims = blocking_claims(repo)
    except Exception as e:  # noqa: BLE001 -- any load/read failure fails closed
        out["status"] = "ERROR"
        out["detail"] = "work-claim gate could not run (%s: %s) -- not merging" % (
            type(e).__name__, e)
        return out
    if claims:
        out["status"] = "BLOCKED_CLAIMED"
        out["blocking_claims"] = claims
        out["detail"] = "live work claim(s) cover this repo: %s" % ", ".join(
            "%s (%s)" % (c["slug"], c["reason"]) for c in claims[:10])
        return out

    rc, staged, _ = _git(["diff", "--cached", "--name-only"], repo)
    if rc != 0:
        out["status"] = "ERROR"
        out["detail"] = "cannot read the index"
        return out
    if staged:
        out["status"] = "BLOCKED_STAGED"
        out["detail"] = "another session's content is already staged: %s" % (
            ", ".join(staged.splitlines()[:10]))
        return out  # never attempted anything -- tree untouched.

    rc, _, err = _git(["fetch", "origin", canonical], repo)
    if rc != 0:
        out["status"] = "ERROR"
        out["detail"] = "fetch failed: %s" % err
        return out

    target = "origin/%s" % canonical
    rc, count_out, _ = _git(["rev-list", "--count", "HEAD..%s" % target], repo)
    if rc != 0 or not count_out.isdigit():
        out["status"] = "ERROR"
        out["detail"] = "cannot count commits behind %s" % target
        return out
    behind = int(count_out)
    if behind == 0:
        out["status"] = "NOOP_CLEAN"
        out["detail"] = "already up to date with %s" % target
        out["commits_merged"] = 0
        return out

    # Step 0a again, immediately before merging: another session may have started an
    # operation during the fetch. This run may only ever abort a merge it CREATED.
    ops = in_progress_ops(repo)
    if ops:
        return _op_in_progress(out, ops)
    rc, target_sha, _ = _git(["rev-parse", "--verify", target], repo)
    if rc != 0 or not target_sha:
        out["status"] = "ERROR"
        out["detail"] = "cannot resolve %s" % target
        return out

    overlap, err_detail = dirty_overlap_readonly(repo, target_sha)
    if err_detail:
        out["status"] = "ERROR"
        out["detail"] = err_detail
        return out
    if overlap:
        out["status"] = "BLOCKED_DIRTY_OVERLAP"
        out["blocked_paths"] = overlap
        out["detail"] = ("%d local path(s) overlap %s; git merge not attempted, tree "
                         "untouched: %s" % (len(overlap), target, ", ".join(overlap[:20])))[:500]
        return out

    # Merge the resolved SHA, not the ref name: a concurrent fetch moving origin/<canonical>
    # in between would otherwise make this run's own MERGE_HEAD fail the check below,
    # stranding its own conflict as "someone else's".
    merge_msg = "Merge remote-tracking branch '%s'" % target
    # M51: pin HEAD ONCE; E is computed on, and the commit parented to / CAS'd against, this
    # sha -- never a re-read HEAD (a session committing in between would be reverted).
    rch, head0, _ = _git(["rev-parse", "HEAD"], repo)
    exp = expected_merge_tree(repo, head0, target_sha) if rch == 0 and head0 else None
    rc, merge_out, merge_err = _git(
        ["merge", "--no-commit", "--no-ff", "--no-autostash", "-m", merge_msg, target_sha], repo)
    if rc == 0:
        # Another session may have staged work since step 0 or during the merge. The index
        # is NEVER modified and a bare `git commit` is never used when E is known: E is
        # always committed directly; foreign staged content stays staged.
        foreign, new_sha = None, None
        if exp is None:
            out["recheck"] = "unavailable"
            rc2, _, commit_err = _git(["commit", "--no-edit"], repo)
            if rc2 != 0:
                # Never return with the merge still staged: a mid-merge shared
                # checkout blocks every other session's pathspec commits.
                aborted = abort_merge(repo)
                out["status"] = "ERROR"
                out["merge_aborted"] = aborted
                out["detail"] = "merge staged cleanly but commit failed (%s): %s" % (
                    "merge aborted, tree restored" if aborted else _mid_merge_note(repo),
                    commit_err[:400])
                return out
        else:
            foreign, new_sha, err = _commit_expected_tree(repo, head0, exp, target_sha, merge_msg)
            if err:
                out["status"] = "ERROR"
                out["merge_aborted"] = False
                left = ref_state(repo, "MERGE_HEAD")[0] != "absent"
                out["merge_left_in_progress"] = left
                out["detail"] = ("staged-set safe commit failed (%s); nothing aborted or reset by "
                                 "us, foreign staged content untouched; %s" % (
                                     err, "merge LEFT IN PROGRESS -- a human must resolve"
                                     if left else "no merge in progress now -- verify git status"))
                return out
        if exp is None:
            rc3, new_sha, _ = _git(["rev-parse", "HEAD"], repo)
            new_sha = new_sha if rc3 == 0 else None
        out["status"] = "MERGED"
        out["commits_merged"] = behind
        out["sha"] = new_sha
        out["detail"] = "merged %d commit(s) from %s" % (behind, target)
        if foreign:
            out["foreign_staged_preserved"] = foreign
            out["detail"] += "; PRESERVED %d foreign staged path(s) (still staged): %s" % (
                len(foreign), ", ".join(foreign[:10]))
        if out.get("recheck") == "unavailable":
            out["detail"] += ("; expected merge tree unavailable (merge-tree failed or reported "
                              "conflicts), bare commit used")
        return out

    raw = "\n".join(s for s in (merge_err, merge_out) if s)
    head_state, merge_head = ref_state(repo, "MERGE_HEAD")
    # Only git's own fatal:/error: lines -- a conflicted file's PATH can contain a marker.
    diag = [l.lower() for l in raw.splitlines() if l.startswith(("fatal:", "error:"))]
    refused = any(m in l for l in diag for m in MERGE_REFUSAL_MARKERS)
    if head_state != "absent" and (refused or head_state == "unknown" or merge_head != target_sha):
        # Not provably this run's merge: git refused because one already existed, or
        # MERGE_HEAD names something other than what we merged. Never abort it.
        return _op_in_progress(out, in_progress_ops(repo) or ["merge"])
    if head_state == "present":
        aborted = abort_merge(repo)
        out["status"] = "BLOCKED_CONFLICT"
        out["merge_aborted"] = aborted
        out["detail"] = "textual conflict merging %s -- %s: %s" % (
            target, "aborted, tree restored" if aborted else _mid_merge_note(repo),
            (merge_out or merge_err)[:500])
        return out

    paths = parse_overlap_paths(raw)
    if not paths:
        # git refused, but not over overlapping WIP (e.g. a stale index.lock that blocks
        # every session's commits). Routine-silent BLOCKED_DIRTY_OVERLAP would hide it.
        out["status"] = "ERROR"
        out["detail"] = "git refused the merge with no overlapping paths named: %s" % (
            _strip_warnings(raw)[:500])
        return out
    out["status"] = "BLOCKED_DIRTY_OVERLAP"
    out["blocked_paths"] = paths
    out["detail"] = "git refused the merge (%d local path(s) overlap %s): %s" % (
        len(out["blocked_paths"]), target, _strip_warnings(raw)[:500])
    return out


def update_state(result, state_path, now_iso=None):
    """Write the corrector's last-run record, carrying the consecutive-
    unsynced streak forward from the prior file. A missing, corrupt, or
    legacy (pre-counter) prior file restarts the streak from this run.
    Atomic replace; raises OSError on an unwritable path (caller decides)."""
    now_iso = now_iso or datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    prior = {}
    try:
        with open(state_path, encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            prior = loaded
    except (OSError, ValueError):
        pass

    if result["status"] in SYNCED_STATUSES:
        streak, since = 0, None
    else:
        prev = prior.get("consecutiveUnsynced")
        prev = prev if isinstance(prev, int) and prev >= 0 else 0
        streak = prev + 1
        since = (prior.get("unsyncedSince") if prev > 0 else None) or now_iso

    state = {
        "lastRun": now_iso,
        "status": result["status"],
        "commitsMerged": result.get("commits_merged"),
        "sha": result.get("sha"),
        "consecutiveUnsynced": streak,
        "unsyncedSince": since,
        "blockedPaths": result.get("blocked_paths"),
    }
    parent = os.path.dirname(os.path.abspath(state_path))
    os.makedirs(parent, exist_ok=True)
    tmp = state_path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
        os.replace(tmp, state_path)
    except OSError:
        # An orphaned .tmp would itself age into cross-repo-wip-scan's WIP count.
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return state


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--repo", default=None)
    ap.add_argument("--canonical", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--state-file", default=None,
                    help="write/advance the last-run record (consecutiveUnsynced streak)")
    ap.add_argument("--report", action="store_true",
                    help="read-only: list every blocker in one pass; never merges, never writes "
                         "the state file. Exit 0 = would merge (or nothing to merge), 1 = blocked, 2 = error")
    args = ap.parse_args(argv)

    if args.report:
        rep = report(args.repo, args.canonical)
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            print("behind=%s wouldMerge=%s" % (rep["behind"], rep["wouldMerge"]))
            for b in rep["blockers"]:
                print("  %s: %s%s" % (b["kind"], b["detail"],
                                      (" -- " + ", ".join(b["paths"][:20])) if b.get("paths") else ""))
            for e in rep["errors"]:
                print("  ERROR: %s" % e)
        return 2 if rep["errors"] else (1 if rep["blockers"] else 0)

    r = sync(args.repo, args.canonical)
    r["streak_alarm"] = False
    if args.state_file:
        try:
            st = update_state(r, args.state_file)
            r["consecutive_unsynced"] = st["consecutiveUnsynced"]
            r["unsynced_since"] = st["unsyncedSince"]
            r["streak_alarm"] = streak_alarm(st["consecutiveUnsynced"])
        except OSError as e:
            # Best-effort: a state-write failure never changes the sync verdict.
            r["state_error"] = str(e)
    if args.json:
        print(json.dumps(r, indent=2))
    else:
        extra = "".join(" [%s=%s]" % (k, r[k]) for k in ("foreign_staged_preserved", "recheck") if r.get(k))
        print("%s %s (%s): %s%s" % (r["status"], r["repo"], r["canonical"], r["detail"], extra))
    return 0 if r["status"] in ("MERGED", "NOOP_CLEAN") else (2 if r["status"] == "ERROR" else 1)


if __name__ == "__main__":
    sys.exit(main())
