#!/usr/bin/env python3
"""Tests for doctrine-integrity-probe.py (TDD).

Run: python test-doctrine-integrity-probe.py
Pure stdlib. ASCII-only output (Windows cp1252 console).
"""
import json
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import re
import shutil
import sys
import subprocess
import tempfile

# This test spins up its own throwaway git repos in temp dirs. When invoked as part of
# the real pre-push hook chain, git sets GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE (etc.) in
# this process's environment so IT can operate on the outer repo -- but those same vars
# leak into every subprocess git call below and silently redirect them at the outer repo
# instead of the temp one, breaking git operations against the temp fixtures.
for _v in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
           "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
    os.environ.pop(_v, None)

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE = os.path.join(HERE, "doctrine-integrity-probe.py")
REAL_CLAUDE_MD = os.path.join(os.path.expanduser("~"), ".claude", "CLAUDE.md")


# The live doctrine references hooks/confidential-terms.json, which is GITIGNORED (live
# deal roster, never committed), so a clean checkout -- CI, 2026-11-06 -- has none, and
# every live-mode probe run reports exactly that one unresolved reference and exits 1.
# Same path the probe checks (its TERMS_JSON, pinned to the live ~/.claude).
LIVE_TERMS_JSON = os.path.join(os.path.expanduser("~"), ".claude", "hooks",
                               "confidential-terms.json")
_ROSTER_ONLY_DRIFT = (
    "DOCTRINE DRIFT: 1 unresolved reference(s)",
    "  - confidential-terms.json (file %s)" % LIVE_TERMS_JSON,
)
LIVE_MEMORY_DIR = os.path.join(os.path.expanduser("~"), ".claude", "projects",
                               "C--Users-Owner-OneDrive---Oxford-Capital-Partners", "memory")
# Live inputs this run could not reach -- (check, reason) pairs, reported by main() as
# ENV-SKIP only after every assertion has passed.
LIVE_INPUT_SKIPS = []


def skip_live(check, reason):
    if (check, reason) not in LIVE_INPUT_SKIPS:
        LIVE_INPUT_SKIPS.append((check, reason))


_HOME = os.path.expanduser("~")
# Machine-local inputs a clean checkout never has. Absence is checked HERE, in the test
# process, never inferred from the probe's own output: the probe is the code under test,
# so a probe bug that merely CLAIMS a source is missing must still fail (adversarial
# review, 2026-11-06 -- a mutated GUARD_CHAIN regex / a typo'd root otherwise skipped).
MACHINE_LOCAL_SKILL_ROOTS = {
    os.path.normcase(os.path.join(_HOME, "OneDrive - Oxford Capital Partners",
                                  "Claude_Workspace")),
    os.path.normcase(os.path.join(_HOME, "ora-skills")),
    os.path.normcase(os.path.join(_HOME, ".claude", "plugins")),
}
PREPUSH_SHIM = os.path.join(_HOME, ".claude", ".git", "hooks", "pre-push")
SESSION_CONTEXT_MD = os.path.join(_HOME, ".claude", "session-context.md")
_ROOT_UNAVAILABLE = "skill-scan root unavailable (offline?): "


def probe_degraded_for(r, kind, token, check):
    """True (and the check recorded as ENV-SKIP) only when the probe downgraded TOKEN
    AND every source it degraded on is a known machine-local input that is genuinely
    absent, verified independently here. Otherwise False, so the caller's assertion
    runs and fails as before.
      skill: >= 1 'skill-scan root unavailable' line, each naming one of
             MACHINE_LOCAL_SKILL_ROOTS that os.path.isdir() confirms absent; no
             skill-scan IO errors; and this token's own degraded WARN.
      guard: this guard's 'liveness source was unavailable' WARN, and the ONLY
             guard-liveness degradation is the untracked pre-push shim, absent here.
             settings.json / scheduled-tasks / dispatcher / GUARD_CHAIN are tracked,
             so any degradation there still fails."""
    warns = [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("[WARN]")]
    if kind == "skill":
        roots = [l.split(_ROOT_UNAVAILABLE, 1)[1].strip()
                 for l in warns if _ROOT_UNAVAILABLE in l]
        hit = (bool(roots)
               and all(os.path.normcase(x) in MACHINE_LOCAL_SKILL_ROOTS
                       and not os.path.isdir(x) for x in roots)
               and not any("IO error(s) during skill scan" in l for l in warns)
               and any(" %s -> unresolved, but skill scan was degraded" % token in l
                       for l in warns))
    elif kind == "guard":
        degradations = [l for l in warns
                        if "guard-liveness:" in l and "not checked this run" in l]
        hit = (len(degradations) == 1
               and "pre-push shim unreadable" in degradations[0]
               and not os.path.exists(PREPUSH_SHIM)
               and any("guard '%s' unresolved, but a liveness source was unavailable"
                       % token in l for l in warns))
    else:
        raise ValueError(kind)
    if hit:
        skip_live(check, "probe ran degraded: machine-local %s source absent" % kind)
    return hit


def _live_tolerated_refs(live_mode=True, tech_md_overridden=False):
    """Unresolved-reference lines (DRIFT list item, [MISSING] line) a clean checkout is
    ALLOWED to report, each keyed to an input whose absence THIS process verifies with
    os.path -- never inferred from the probe's own output (the probe is under test)."""
    out = []
    if live_mode and not os.path.exists(LIVE_TERMS_JSON):
        out.append(("doctrine roster reference resolves",
                    "live %s absent" % LIVE_TERMS_JSON,
                    _ROSTER_ONLY_DRIFT[1],
                    "  [MISSING] confidential-terms.json -> %s" % LIVE_TERMS_JSON))
    # Memory folder is local-only since PR 476 (gitignored, private backup), so a clean
    # checkout has neither event_log.md nor tech.md (check 11's guard-list source).
    if not os.path.isdir(LIVE_MEMORY_DIR):
        ev = os.path.join(LIVE_MEMORY_DIR, "event_log.md")
        out.append(("doctrine memory/event_log.md resolves",
                    "live memory folder %s absent (local-only)" % LIVE_MEMORY_DIR,
                    "  - memory/event_log.md (file %s)" % ev,
                    "  [MISSING] memory/event_log.md -> %s" % ev))
        # Only when check 11 actually consulted the LIVE tech.md: a caller passing
        # --tech-md= is testing fail-closed on its own fixture and must keep exit 1.
        if not tech_md_overridden:
            out.append(("doctrine guard-liveness list resolves",
                        "live memory folder %s absent (local-only)" % LIVE_MEMORY_DIR,
                        "  - guard-liveness guard list (CLAUDE.md Guards: line / tech.md 3f)",
                        "  [MISSING] guard-liveness: no guard list -- CLAUDE.md's EOS "
                        "section has no 'Guards:' line naming a guard and %s has no"
                        % os.path.join(LIVE_MEMORY_DIR, "tech.md")))
    return out


def run_probe(argv=None):
    cmd = [sys.executable, PROBE]
    if argv:
        cmd += argv
    r = subprocess.run(cmd, capture_output=True, text=True)
    # Live mode only (no positional doc path; --memory-index= still audits the live
    # CLAUDE.md). When EVERY unresolved reference the probe lists is one whose machine-
    # local input this process has verified absent (the gitignored roster, the local-only
    # memory folder), treat the run as exit 0 so every OTHER live assertion still runs;
    # main() then reports ENV-SKIP for each check that could not be made. A further
    # unresolved reference, a count mismatch, or a tolerated item missing from the
    # report keeps the real exit code and fails as before.
    # The memory items apply to fixture runs too: check 11 reads the LIVE tech.md for its
    # guard list whenever --tech-md= is not passed, so a fixture with no Guards: line
    # reports it unresolved on any machine without the local-only memory folder.
    live_mode = not any(not a.startswith("--") for a in (argv or []))
    if r.returncode != 1:
        return r
    lines = r.stdout.splitlines()
    m = re.search(r"DOCTRINE DRIFT: (\d+) unresolved reference\(s\)", r.stdout)
    if not m:
        return r
    n = int(m.group(1))
    start = next(i for i, l in enumerate(lines) if l.startswith("DOCTRINE DRIFT:"))
    items = []
    for l in lines[start + 1:]:
        if not l.startswith("  - "):
            break
        items.append(l)
    tolerated = _live_tolerated_refs(
        live_mode, any(a.startswith("--tech-md=") for a in (argv or [])))
    by_item = {t[2]: t for t in tolerated}
    if len(items) != n or not items or not all(i in by_item for i in items):
        return r
    for i in items:
        check, reason, _item, missing_prefix = by_item[i]
        if not any(l.startswith(missing_prefix) for l in lines):
            return r
    for i in items:
        check, reason, _item, missing_prefix = by_item[i]
        skip_live(check, reason)
    r.returncode = 0
    # Drop only the tolerated items' own [MISSING] lines, so "no [MISSING]" assertions
    # keep guarding every other reference.
    drop = tuple(by_item[i][3] for i in items)
    r.stdout = "\n".join(l for l in r.stdout.split("\n") if not l.startswith(drop))
    return r


def test_real_doctrine_valid():
    """The live CLAUDE.md doctrine resolves cleanly -> exit 0."""
    r = run_probe()  # defaults to the real CLAUDE.md
    assert r.returncode == 0, (
        "expected exit 0 against real CLAUDE.md, got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
        % (r.returncode, r.stdout, r.stderr)
    )
    assert "[MISSING]" not in r.stdout, "real doctrine reported a MISSING item:\n%s" % r.stdout
    print("  PASS test_real_doctrine_valid (exit 0, no MISSING)")


def test_missing_command_fails():
    """A fixture referencing /nonexistent-cmd -> exit 1 and reports it MISSING."""
    fd, path = tempfile.mkstemp(suffix="_CLAUDE.md", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            # Genuine commands in the doctrine are written backtick-opened (`/name`),
            # which is the convention the probe keys on.
            fh.write("## Engineering Operating System\n run `/nonexistent-cmd`\n")
        r = run_probe([path])
        assert r.returncode == 1, (
            "expected exit 1 for missing command, got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
            % (r.returncode, r.stdout, r.stderr)
        )
        assert "[MISSING] /nonexistent-cmd" in r.stdout, (
            "expected the specific MISSING line for the command (exit 1 and a "
            "generic [MISSING] can both be supplied by other checks):\n%s" % r.stdout
        )
        print("  PASS test_missing_command_fails (exit 1, reports /nonexistent-cmd)")
    finally:
        os.remove(path)


def test_missing_section_fails():
    """A CLAUDE.md without the EOS section -> exit 1 with a clear message."""
    fd, path = tempfile.mkstemp(suffix="_CLAUDE.md", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("# Some other doc\n## Ranked goals\n nothing here\n")
        r = run_probe([path])
        assert r.returncode == 1, (
            "expected exit 1 when section absent, got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
            % (r.returncode, r.stdout, r.stderr)
        )
        print("  PASS test_missing_section_fails (exit 1, section absent)")
    finally:
        os.remove(path)


def test_real_doctrine_skills_resolve():
    """Every skill in the live 'Skill precedence' block resolves on SOME surface.

    Directly guards against the surface-blind false positive from the 2026-06-06
    review (judging Cowork skills absent because only the Code surface was scanned).
    """
    r = run_probe()
    assert r.returncode == 0, (
        "expected exit 0 against real CLAUDE.md, got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
        % (r.returncode, r.stdout, r.stderr)
    )
    assert "Skills referenced:" in r.stdout, "probe did not run the skill check:\n%s" % r.stdout
    for line in r.stdout.splitlines():
        assert not ("[MISSING]" in line and "skill" in line.lower()), (
            "real doctrine reported a skill MISSING (surface-blind regression?):\n%s" % r.stdout
        )
    # Regression guard (review of c9dcdb9): these have REAL SKILL.md homes under
    # 01_Workspace/outputs/ and MUST resolve as real skill dirs, NOT be masked by
    # the plugin allowlist (an over-broad 'outputs' prune once hid them).
    # v2.1 (2026-06-11) slimmed the tie-breaks section: legal-intelligence,
    # tenant-intelligence and re-operations are no longer referenced there, so
    # only the still-referenced pair is asserted.
    for s in ("communication-intelligence", "deal-comparison"):
        line = next((l for l in r.stdout.splitlines()
                     if l.lstrip().startswith("[OK]") and (" " + s + " ") in l), "")
        # Their real homes live in the OneDrive workspace / ora-skills checkouts, which
        # a clean checkout (CI) does not have. Skip ONLY under probe_degraded_for()'s
        # independent absence check; a token that resolves some other way (e.g. masked
        # by the allowlist) still fails below.
        if not line and probe_degraded_for(r, "skill", s,
                                           "%s resolves via a real skill dir" % s):
            continue
        assert "(Code/Cowork surface)" in line, (
            "%s should resolve via a real skill dir, not the allowlist:\n%s" % (s, r.stdout))
    print("  PASS test_real_doctrine_skills_resolve (real dirs resolve, not allowlist-masked)")


def test_agent_and_workflow_references_resolve():
    """Tokens the doctrine references as AGENTS / WORKFLOWS resolve, not MISSING.

    The 'Skill precedence' block names orchestration primitives that are not SKILL.md
    skills: agents (CLAUDE.md literally says "the bare `deal-recon` agent", "the
    `portfolio-anomaly-scout` agent"; `lease-sweep` was named too until retired) resolve at
    ~/.claude/agents/<name>.md; verified-deal-recon is workflow-backed at
    ~/.claude/workflows/<name>.js. Before this fix they were false MISSING.

    WHICH tier a real token lands in depends on what is installed on the machine: the probe
    resolves skill dir -> plugin allowlist -> agent -> workflow, so a synced skill dir of the
    same name (a Cowork sync put one at ~/.claude/skills/synced/ for verified-deal-recon on
    2026-09-19) legitimately wins over the workflow and used to fail this test on a clean
    checkout. So the real-doctrine assertion is only "resolves [OK] via a real home"; the tier
    ORDER is pinned hermetically in test_resolution_tier_order_hermetic.
    """
    r = run_probe()
    assert r.returncode == 0, (
        "expected exit 0 against real CLAUDE.md, got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
        % (r.returncode, r.stdout, r.stderr))
    ok_tiers = ("agent definition", "skill dir", "workflow")
    # v2.1 (2026-06-11): lease-sweep left the tie-breaks section -> not asserted.
    for tok in ("deal-recon", "portfolio-anomaly-scout", "verified-deal-recon"):
        line = next((l for l in r.stdout.splitlines()
                     if l.lstrip().startswith("[OK]") and (" " + tok + " ") in l), "")
        assert any(t in line for t in ok_tiers), (
            "%s should resolve [OK] as an agent, skill dir or workflow:\n%s" % (tok, r.stdout))
    # The workflow file itself is tracked; a skill dir of the same name must not be able to
    # mask its deletion.
    wf = os.path.join(HERE, "..", "workflows", "verified-deal-recon.js")
    assert os.path.isfile(wf), "workflows/verified-deal-recon.js is missing from the repo"
    print("  PASS test_agent_and_workflow_references_resolve (agents + workflow resolve)")


def test_resolution_tier_order_hermetic():
    """Pin the probe's resolution ORDER against a throwaway root, independent of what is
    installed on this machine: an agent-only token -> 'agent definition', a workflow-only
    token -> 'workflow', and a token that exists as BOTH a skill dir and a workflow -> 'skill
    dir' (the shadowing that made the real-doctrine test fail on a clean checkout)."""
    root = tempfile.mkdtemp(prefix="probe_tier_root_")
    try:
        for d in ("workflows", "agents", os.path.join("skills", "zz-both"), "commands"):
            os.makedirs(os.path.join(root, d))
        with open(os.path.join(root, "CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write("# t\n\n## Engineering OS (Code-only)\n- nothing referenced.\n\n"
                    "## Skill precedence\n"
                    "- `zz-wf-only` workflow, `zz-agent-only` agent, `zz-both` shadowed.\n")
        for name in ("zz-wf-only", "zz-both"):
            with open(os.path.join(root, "workflows", name + ".js"), "w", encoding="utf-8") as f:
                f.write("// workflow\n")
        with open(os.path.join(root, "agents", "zz-agent-only.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: zz-agent-only\ndescription: x\n---\nbody\n")
        with open(os.path.join(root, "skills", "zz-both", "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: zz-both\ndescription: x\n---\nbody\n")
        r = run_probe(["--live-root=" + root])
        out = r.stdout

        def line_for(tok):
            return next((l for l in out.splitlines()
                         if l.lstrip().startswith("[OK]") and (" " + tok + " ") in l), "")

        assert "agent definition" in line_for("zz-agent-only"), out
        assert "workflow" in line_for("zz-wf-only"), out
        assert "skill dir" in line_for("zz-both") and "workflow" not in line_for("zz-both"), out
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("  PASS test_resolution_tier_order_hermetic (agent / workflow / skill-dir-wins-over-workflow)")


def test_legacy_deprecated_references_resolve():
    """The 3 archived legacy duplicates resolve as deprecated, not MISSING.

    CLAUDE.md names deal-screen / cap-rate-snapshot / market-comp-analyzer ONLY to
    say they are "legacy duplicates subsumed by acquisition-underwriting". They
    intentionally resolve to nothing on disk; the reference is the deprecation
    notice, so absence is expected-by-design.
    """
    r = run_probe()
    assert r.returncode == 0, (
        "expected exit 0 against real CLAUDE.md, got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
        % (r.returncode, r.stdout, r.stderr))
    for legacy in ("deal-screen", "cap-rate-snapshot", "market-comp-analyzer"):
        line = next((l for l in r.stdout.splitlines()
                     if l.lstrip().startswith("[OK]") and (" " + legacy + " ") in l), "")
        assert "legacy" in line.lower() or "deprecated" in line.lower(), (
            "%s should resolve as a legacy/deprecated reference:\n%s" % (legacy, r.stdout))
    print("  PASS test_legacy_deprecated_references_resolve (3 archived duplicates OK)")


def test_missing_skill_fails():
    """A 'Skill precedence' section naming an unknown skill -> exit 1, reported."""
    fd, path = tempfile.mkstemp(suffix="_CLAUDE.md", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("## Engineering Operating System\n no commands here\n"
                     "## Skill precedence\n- Deal: `zzz-nonexistent-skill`\n")
        r = run_probe([path])
        assert (r.returncode == 1 or probe_degraded_for(
            r, "skill", "zzz-nonexistent-skill", "unknown skill -> exit 1")), (
            "expected exit 1 for missing skill, got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
            % (r.returncode, r.stdout, r.stderr)
        )
        assert "zzz-nonexistent-skill" in r.stdout, (
            "expected the missing skill to be reported:\n%s" % r.stdout
        )
        print("  PASS test_missing_skill_fails (exit 1, reports unknown skill)")
    finally:
        os.remove(path)


def test_missing_skill_section_fails():
    """EOS present but the 'Skill precedence' section absent -> exit 1 (mirrors EOS).

    A drift probe must treat disappearance of the very section it audits as drift,
    not as a benign no-op (review of c9dcdb9, finding #2).
    """
    fd, path = tempfile.mkstemp(suffix="_CLAUDE.md", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("## Engineering Operating System\n no commands here\n"
                     "## Some other section\n nothing\n")
        r = run_probe([path])
        assert r.returncode == 1, (
            "expected exit 1 when Skill precedence section absent, got %d\n%s"
            % (r.returncode, r.stdout))
        assert "Skill precedence" in r.stdout and "MISSING" in r.stdout, (
            "expected a MISSING report for the absent Skill precedence section:\n%s" % r.stdout)
        print("  PASS test_missing_skill_section_fails (exit 1, absent section flagged)")
    finally:
        os.remove(path)


def test_skill_section_case_insensitive():
    """A recased '## Skill Precedence' header is still parsed (case-insensitive)."""
    fd, path = tempfile.mkstemp(suffix="_CLAUDE.md", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("## Engineering Operating System\n no commands here\n"
                     "## Skill Precedence (Recased)\n- Deal: `zzz-nonexistent-skill`\n")
        r = run_probe([path])
        assert (r.returncode == 1 or probe_degraded_for(
            r, "skill", "zzz-nonexistent-skill",
            "recased section: unknown skill -> exit 1")), (
            "expected exit 1 (recased section parsed, bogus skill found), got %d\n%s"
            % (r.returncode, r.stdout))
        assert "zzz-nonexistent-skill" in r.stdout, (
            "recased 'Skill Precedence' header not parsed (case-sensitivity bug):\n%s" % r.stdout)
        print("  PASS test_skill_section_case_insensitive (recased header parsed)")
    finally:
        os.remove(path)


def _v21_base():
    """Minimal fixture valid under the v2.1 layout (renamed section headers)."""
    return ("## Engineering OS (Claude Code surface ONLY -- omit from ported copies)\n"
            " no commands here\n"
            "## Skill tie-breaks (descriptions route; prefer the narrowest match)\n"
            "- nothing referenced\n")


def _write_fixture(content):
    fd, path = tempfile.mkstemp(suffix="_CLAUDE.md", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


def _guards_fixture(guards_line):
    """A minimal v2.1 fixture with GUARDS_LINE injected into the EOS section (so
    extract_section(EOS) and the check-11 'Guards:' scan both see it)."""
    return _v21_base().replace(
        " no commands here\n", " no commands here\n" + guards_line + "\n", 1)


def test_v21_headers_parse():
    """The renamed v2.1 headers ('Engineering OS', 'Skill tie-breaks') are parsed.

    Guards against the 2026-06-11 regression: the v2.1 CLAUDE.md rewrite renamed
    both sections and the probe hard-failed on 'section not found' instead of
    auditing their contents."""
    path = _write_fixture(_v21_base().replace(
        "- nothing referenced", "- Deal: `zzz-nonexistent-skill`"))
    try:
        r = run_probe([path])
        assert (r.returncode == 1 or probe_degraded_for(
            r, "skill", "zzz-nonexistent-skill",
            "v2.1 tie-breaks: unknown skill -> exit 1")), (
            "expected exit 1 (bogus skill in a parsed tie-breaks section), got %d\n%s"
            % (r.returncode, r.stdout))
        assert "zzz-nonexistent-skill" in r.stdout, (
            "v2.1 'Skill tie-breaks' header not parsed -- bogus skill not reported:\n%s"
            % r.stdout)
        assert "section not found" not in r.stdout, (
            "v2.1 'Engineering OS' header not parsed:\n%s" % r.stdout)
    finally:
        os.remove(path)
    path = _write_fixture(_v21_base())
    try:
        r = run_probe([path])
        assert r.returncode == 0, (
            "expected exit 0 for a clean v2.1 fixture, got %d\n%s" % (r.returncode, r.stdout))
    finally:
        os.remove(path)
    print("  PASS test_v21_headers_parse (both renamed headers parsed)")


def test_size_budget_fail():
    """CLAUDE.md over the word budget (WORD_BUDGET_FAIL, currently 1850) -> exit 1 with
    a size-budget report. Fixture uses 1,900 words to clear the recalibrated ceiling:
    the 1590->1850 budget recalibration left this fixture's former 1,600-word count
    UNDER the new fail line, so it had stopped exercising the fail path (a stale test,
    not a real regression -- the check itself is correct)."""
    path = _write_fixture(_v21_base() + ("word " * 1900) + "\n")
    try:
        r = run_probe([path])
        assert r.returncode == 1, (
            "expected exit 1 for an over-budget file, got %d\n%s" % (r.returncode, r.stdout))
        assert "size budget exceeded" in r.stdout, (
            "expected the specific size-budget failure line:\n%s" % r.stdout)
    finally:
        os.remove(path)
    print("  PASS test_size_budget_fail (1,900-word fixture fails the budget)")


def test_dated_annotation_fails():
    """A bare ISO date in CLAUDE.md violates 'keep this file dateless' -> exit 1.
    Dates embedded in hyphenated slugs (spec filenames) are exempt."""
    path = _write_fixture(_v21_base() + "- ratified 2026-06-10, do not unify\n")
    try:
        r = run_probe([path])
        assert r.returncode == 1, (
            "expected exit 1 for a dated annotation, got %d\n%s" % (r.returncode, r.stdout))
        assert "date" in r.stdout.lower(), "expected a dated-annotation report:\n%s" % r.stdout
    finally:
        os.remove(path)
    path = _write_fixture(_v21_base().replace(
        "omit from ported copies",
        "spec: docs/2026-06-05-engineering-operating-system-design.md"))
    try:
        r = run_probe([path])
        assert r.returncode == 0, (
            "slug-embedded date (spec filename) must be exempt, got exit %d\n%s"
            % (r.returncode, r.stdout))
    finally:
        os.remove(path)
    print("  PASS test_dated_annotation_fails (bare date fails; slug date exempt)")


def test_tombstone_aging_warns():
    """A date older than 30 days in session-context.md -> WARN (never exit 1):
    the volatile layer may reference recent history, but tombstones must age out."""
    import datetime
    old = (datetime.date.today() - datetime.timedelta(days=90)).isoformat()
    doc = _write_fixture(_v21_base())
    fd, sc = tempfile.mkstemp(suffix="_session-context.md", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("- connector REMOVED %s -- never reference it\n" % old)
    try:
        r = run_probe([doc, "--session-context=%s" % sc])
        assert r.returncode == 0, (
            "aging tombstones are WARN-only, got exit %d\n%s" % (r.returncode, r.stdout))
        assert "aging tombstone:" in r.stdout, (
            "expected an aging-tombstone WARN:\n%s" % r.stdout)
    finally:
        os.remove(doc)
        os.remove(sc)
    print("  PASS test_tombstone_aging_warns (90-day-old tombstone -> WARN, exit 0)")


def test_cross_file_duplication_fails():
    """A >=12-word verbatim run shared between CLAUDE.md and session-context.md
    -> hard fail, exit 1 (one fact, one home). FLIPPED 2026-07-14: this was
    WARN-only pending the rules.md consolidation pass (10 dated history-wall
    section headers removed, 3 narrative walls trimmed to event_log.md
    pointers, 2677 -> 2521 words) -- that pass landed, so duplication is now
    enforced, not just advisory."""
    shared = ("alpha bravo charlie delta echo foxtrot golf hotel india "
              "juliet kilo lima mike november oscar")
    doc = _write_fixture(_v21_base() + "- " + shared + "\n")
    fd, sc = tempfile.mkstemp(suffix="_session-context.md", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("unrelated line\n- " + shared + "\n")
    try:
        r = run_probe([doc, "--session-context=%s" % sc])
        assert r.returncode == 1, (
            "duplication must now hard-fail, got exit %d\n%s" % (r.returncode, r.stdout))
        assert "duplicated run (" in r.stdout, (
            "expected a cross-file duplication finding:\n%s" % r.stdout)
    finally:
        os.remove(doc)
        os.remove(sc)
    print("  PASS test_cross_file_duplication_fails (shared 15-word run -> FAIL, exit 1)")


def test_no_duplication_still_ok():
    """Sanity check the flip doesn't false-positive: no shared run -> exit 0."""
    doc = _write_fixture(_v21_base() + "- a unique unshared line here\n")
    fd, sc = tempfile.mkstemp(suffix="_session-context.md", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("completely different content, nothing in common at all\n")
    try:
        r = run_probe([doc, "--session-context=%s" % sc])
        assert r.returncode == 0, (
            "no duplication should stay exit 0, got %d\n%s" % (r.returncode, r.stdout))
    finally:
        os.remove(doc)
        os.remove(sc)
    print("  PASS test_no_duplication_still_ok (no shared run -> OK, exit 0)")


def test_backup_coverage_flags_untracked_dir():
    """--backup-root: a top-level dir with no git-tracked files that is not on
    the transient allowlist -> WARN opt-in review candidate (advisory, exit 0).
    A dir with a tracked file and an allowlisted dir must both stay silent."""
    doc = _write_fixture(_v21_base())
    root = tempfile.mkdtemp(prefix="probe_backup_root_")
    try:
        subprocess.run(["git", "init", "-q", root], check=True, timeout=15)
        os.makedirs(os.path.join(root, "tracked"))
        with open(os.path.join(root, "tracked", "keep.md"), "w") as fh:
            fh.write("kept\n")
        subprocess.run(["git", "-C", root, "add", "tracked/keep.md"],
                       check=True, timeout=15)
        os.makedirs(os.path.join(root, "cache"))       # allowlisted name
        with open(os.path.join(root, "cache", "x.tmp"), "w") as fh:
            fh.write("x\n")
        os.makedirs(os.path.join(root, "newthing"))    # the review candidate
        with open(os.path.join(root, "newthing", "y.md"), "w") as fh:
            fh.write("y\n")
        r = run_probe([doc, "--backup-root=%s" % root])
        assert r.returncode == 0, (
            "backup-coverage is WARN-only, got exit %d\n%s"
            % (r.returncode, r.stdout))
        assert "Backup-coverage sweep:" in r.stdout, (
            "expected the sweep summary line:\n%s" % r.stdout)
        assert re.search(r"\[WARN\].*'newthing/'", r.stdout), (
            "expected a WARN naming 'newthing/':\n%s" % r.stdout)
        for silent in ("'tracked/'", "'cache/'"):
            assert silent not in r.stdout, (
                "%s must not be flagged:\n%s" % (silent, r.stdout))
    finally:
        os.remove(doc)
        shutil.rmtree(root, ignore_errors=True)
    print("  PASS test_backup_coverage_flags_untracked_dir "
          "(candidate WARNs; tracked + allowlisted silent; exit 0)")


def test_backup_coverage_absent_without_root_in_fixture_mode():
    """Fixture runs without --backup-root must skip the sweep entirely
    (live-only check; fixtures opt in via the override)."""
    doc = _write_fixture(_v21_base())
    try:
        r = run_probe([doc])
        assert "Backup-coverage sweep:" not in r.stdout, (
            "sweep must not run on a fixture without --backup-root:\n%s"
            % r.stdout)
    finally:
        os.remove(doc)
    print("  PASS test_backup_coverage_absent_without_root_in_fixture_mode")


def test_declassification_residue_warns():
    """A deal marked active:false whose 'always' term still appears in the
    probed CLAUDE.md or a --ported-copies= file -> WARN (checklist-completeness
    signal), never a hard fail. Exit 0."""
    doc = _write_fixture(_v21_base())
    fd, terms_file = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "old_deal": {"active": False, "always": ["zebraquartz"]},
        }))
    fd2, copy_file = tempfile.mkstemp(suffix="_ported_CLAUDE.md", text=True)
    with os.fdopen(fd2, "w", encoding="utf-8") as fh:
        fh.write("# Ported copy\n\nStill mentions zebraquartz here.\n")
    try:
        r = run_probe([doc, "--terms=%s" % terms_file,
                      "--ported-copies=%s" % copy_file])
        assert r.returncode == 0, (
            "declassification residue is WARN-only, got exit %d\n%s"
            % (r.returncode, r.stdout))
        assert "old_deal" in r.stdout and "zebraquartz" in r.stdout, (
            "expected a WARN naming the deal and the residual term:\n%s" % r.stdout)
    finally:
        os.remove(doc)
        os.remove(terms_file)
        os.remove(copy_file)
    print("  PASS test_declassification_residue_warns "
          "(residual term in a ported copy -> WARN, exit 0)")


def test_declassification_residue_clean_when_scrubbed():
    """The same declassified deal, but the ported copy has been scrubbed ->
    no WARN, prints the clean summary line."""
    doc = _write_fixture(_v21_base())
    fd, terms_file = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "old_deal": {"active": False, "always": ["zebraquartz"]},
        }))
    fd2, copy_file = tempfile.mkstemp(suffix="_ported_CLAUDE.md", text=True)
    with os.fdopen(fd2, "w", encoding="utf-8") as fh:
        fh.write("# Ported copy\n\nNothing relevant here.\n")
    try:
        r = run_probe([doc, "--terms=%s" % terms_file,
                      "--ported-copies=%s" % copy_file])
        assert r.returncode == 0
        assert "Declassification-residue sweep: clean" in r.stdout, (
            "expected the clean summary line:\n%s" % r.stdout)
        assert "zebraquartz" not in r.stdout
    finally:
        os.remove(doc)
        os.remove(terms_file)
        os.remove(copy_file)
    print("  PASS test_declassification_residue_clean_when_scrubbed "
          "(scrubbed copy -> clean, exit 0)")


def test_declassification_residue_ignores_active_deals():
    """A deal that is still ACTIVE (or missing the flag -> default-active) is
    out of scope for this check even if its term appears in a ported copy --
    that is check 8's job (the hard-fail leak scan), not this WARN-only sweep."""
    doc = _write_fixture(_v21_base())
    fd, terms_file = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "live_deal": {"active": True, "always": ["yttriumfalcon"]},
        }))
    fd2, copy_file = tempfile.mkstemp(suffix="_ported_CLAUDE.md", text=True)
    with os.fdopen(fd2, "w", encoding="utf-8") as fh:
        fh.write("# Ported copy\n\nyttriumfalcon appears here too.\n")
    try:
        r = run_probe([doc, "--terms=%s" % terms_file,
                      "--ported-copies=%s" % copy_file])
        assert "yttriumfalcon" not in r.stdout or "declassified deal" not in r.stdout, (
            "an active deal must never be reported by the declassification-"
            "residue sweep:\n%s" % r.stdout)
    finally:
        os.remove(doc)
        os.remove(terms_file)
        os.remove(copy_file)
    print("  PASS test_declassification_residue_ignores_active_deals "
          "(active deal out of scope for this check)")


def test_declassification_residue_absent_without_root_in_fixture_mode():
    """Fixture runs without --ported-copies= (but WITH a declassified deal in
    the terms file) must still just scan CLAUDE.md alone -- no crash, no
    unconditional skip message required, matching check 12's fixture-mode
    contract (opt in via the override; live default only applies with
    live_mode=True, which a fixture run never is)."""
    doc = _write_fixture(_v21_base())
    fd, terms_file = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "old_deal": {"active": False, "always": ["zebraquartz"]},
        }))
    try:
        r = run_probe([doc, "--terms=%s" % terms_file])
        assert r.returncode == 0
        assert "Declassification-residue sweep: clean" in r.stdout
    finally:
        os.remove(doc)
        os.remove(terms_file)
    print("  PASS test_declassification_residue_absent_without_root_in_fixture_mode")


def test_declassification_roster_flags_marker_near_term():
    """A declassified deal's term co-occurring with a leftover confidentiality
    marker ([CONFIDENTIAL], (CONFIDENTIAL, 'must never appear externally')
    within a small line window in a --roster-files= file -> WARN, exit 0."""
    doc = _write_fixture(_v21_base())
    fd, terms_file = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "old_deal": {"active": False, "always": ["zebraquartz"]},
        }))
    fd2, roster_file = tempfile.mkstemp(suffix="_projects.md", text=True)
    with os.fdopen(fd2, "w", encoding="utf-8") as fh:
        fh.write("## Zebraquartz Portfolio\n[CONFIDENTIAL] status: terminated.\n")
    try:
        r = run_probe([doc, "--terms=%s" % terms_file,
                      "--roster-files=%s" % roster_file])
        assert r.returncode == 0, (
            "roster marker residue is WARN-only, got exit %d\n%s"
            % (r.returncode, r.stdout))
        assert "old_deal" in r.stdout and "confidentiality" in r.stdout.lower(), (
            "expected a WARN naming the deal and the marker residue:\n%s" % r.stdout)
    finally:
        os.remove(doc)
        os.remove(terms_file)
        os.remove(roster_file)
    print("  PASS test_declassification_roster_flags_marker_near_term")


def test_declassification_roster_allows_bare_mention_without_marker():
    """A declassified deal's term mentioned in a roster file WITHOUT a
    confidentiality marker nearby must NOT be flagged -- these files are
    SUPPOSED to keep discussing a declassified deal, just without the tags."""
    doc = _write_fixture(_v21_base())
    fd, terms_file = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "old_deal": {"active": False, "always": ["zebraquartz"]},
        }))
    fd2, roster_file = tempfile.mkstemp(suffix="_projects.md", text=True)
    with os.fdopen(fd2, "w", encoding="utf-8") as fh:
        fh.write("## Zebraquartz Portfolio\nStatus: terminated, declassified, "
                 "now a lender note.\n")
    try:
        r = run_probe([doc, "--terms=%s" % terms_file,
                      "--roster-files=%s" % roster_file])
        assert r.returncode == 0
        assert "old_deal" not in r.stdout, (
            "a bare mention with no marker must not be flagged:\n%s" % r.stdout)
        assert "Declassification-residue sweep: clean" in r.stdout
    finally:
        os.remove(doc)
        os.remove(terms_file)
        os.remove(roster_file)
    print("  PASS test_declassification_roster_allows_bare_mention_without_marker")


def test_declassification_roster_ignores_marker_for_unrelated_active_deal():
    """A confidentiality marker elsewhere in a multi-deal roster file, near a
    DIFFERENT (still-active) deal's term, must not falsely tag the
    declassified deal -- the line-window scope must stay per-deal."""
    doc = _write_fixture(_v21_base())
    fd, terms_file = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "old_deal": {"active": False, "always": ["zebraquartz"]},
            "live_deal": {"active": True, "always": ["yttriumfalcon"]},
        }))
    fd2, roster_file = tempfile.mkstemp(suffix="_projects.md", text=True)
    with os.fdopen(fd2, "w", encoding="utf-8") as fh:
        fh.write(
            "## Zebraquartz Portfolio\nStatus: declassified, lender note.\n\n\n\n"
            "## Yttriumfalcon Deal\n[CONFIDENTIAL] active acquisition in progress.\n"
        )
    try:
        r = run_probe([doc, "--terms=%s" % terms_file,
                      "--roster-files=%s" % roster_file])
        assert "old_deal" not in r.stdout, (
            "the marker near the UNRELATED active deal must not tag old_deal:\n%s"
            % r.stdout)
    finally:
        os.remove(doc)
        os.remove(terms_file)
        os.remove(roster_file)
    print("  PASS test_declassification_roster_ignores_marker_for_unrelated_active_deal")


def test_declassification_roster_absent_without_override_in_fixture_mode():
    """Fixture runs without --roster-files= must simply scan zero roster files
    (live-only default), matching check 12/13's established contract."""
    doc = _write_fixture(_v21_base())
    fd, terms_file = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "old_deal": {"active": False, "always": ["zebraquartz"]},
        }))
    try:
        r = run_probe([doc, "--terms=%s" % terms_file])
        assert r.returncode == 0
        assert "roster file(s) checked" in r.stdout
    finally:
        os.remove(doc)
        os.remove(terms_file)
    print("  PASS test_declassification_roster_absent_without_override_in_fixture_mode")


def test_confidential_leak_fails():
    """An ACTIVE confidential term in CLAUDE.md (invariant 3) -> exit 1, and the
    probe report must NOT echo the term itself (the report is emailed weekly)."""
    import json
    terms = {"_meta": {"purpose": "test"},
             "zz_test": {"label": "t", "active": True, "note": "",
                         "always": ["zzz-secret-deal"], "context": [],
                         "context_requires_any": []}}
    fd, tpath = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(terms, fh)
    doc = _write_fixture(_v21_base() + "- we discussed zzz-secret-deal here\n")
    try:
        r = run_probe([doc, "--terms=%s" % tpath])
        assert r.returncode == 1, (
            "expected exit 1 for a confidential-term leak, got %d\n%s"
            % (r.returncode, r.stdout))
        assert "confidential" in r.stdout.lower(), (
            "expected a confidential-leak report:\n%s" % r.stdout)
        assert "zzz-secret-deal" not in r.stdout, (
            "the probe report must never echo the confidential term itself:\n%s" % r.stdout)
    finally:
        os.remove(doc)
        os.remove(tpath)
    # An INACTIVE deal's terms are not a leak (deal closed -> name may appear).
    terms["zz_test"]["active"] = False
    fd, tpath = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(terms, fh)
    doc = _write_fixture(_v21_base() + "- we discussed zzz-secret-deal here\n")
    try:
        r = run_probe([doc, "--terms=%s" % tpath])
        assert r.returncode == 0, (
            "inactive deal terms must not fail, got exit %d\n%s" % (r.returncode, r.stdout))
    finally:
        os.remove(doc)
        os.remove(tpath)
    print("  PASS test_confidential_leak_fails (active term -> exit 1, term not echoed; inactive -> OK)")


def test_terms_shape_failopen():
    """Malformed terms-file SHAPES degrade to WARN (fail-open), never crash:
    (a) valid JSON that is not an object; (b) 'always' null; (c) 'always' a
    string (which would otherwise iterate per character and flood MISSING)."""
    import json
    cases = [
        ("[1, 2, 3]", "not a JSON object"),
        (json.dumps({"zz": {"active": True, "always": None}}), "not a list"),
        (json.dumps({"zz": {"active": True, "always": "zzz-secret-deal"}}), "not a list"),
    ]
    for raw, expect in cases:
        fd, tpath = tempfile.mkstemp(suffix="_terms.json", text=True)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(raw)
        doc = _write_fixture(_v21_base() + "- we discussed zzz-secret-deal here\n")
        try:
            r = run_probe([doc, "--terms=%s" % tpath])
            assert r.returncode == 0, (
                "shape '%s' must fail open (exit 0), got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
                % (expect, r.returncode, r.stdout, r.stderr))
            assert r.stderr.strip() == "", (
                "probe must never crash (stderr non-empty):\n%s" % r.stderr)
            assert expect in r.stdout, (
                "expected a '%s' fail-open WARN:\n%s" % (expect, r.stdout))
            # With 0 usable term sequences the leak check now runs a synthetic matcher
            # self-check instead of going silently inert -- it must announce a PASS.
            assert "self-check: PASS" in r.stdout, (
                "the matcher self-check must run and pass when there is no real "
                "leak target:\n%s" % r.stdout)
        finally:
            os.remove(doc)
            os.remove(tpath)
    print("  PASS test_terms_shape_failopen (3 malformed shapes -> WARN + inert notice, no crash)")


def test_leak_formatting_and_excerpt_withholding():
    """(a) Word-run matching defeats formatting evasion: a term split by
    markdown emphasis still leaks-fails. (b) A duplicated-run excerpt that
    contains an active term is WITHHELD from the printed report -- the
    index-only discipline of the leak check must not be defeated by the
    duplication check sharing the same (emailed) stdout."""
    import json
    terms = {"zz_test": {"label": "t", "active": True,
                         "always": ["delta-echo-foxtrot"], "context": [],
                         "context_requires_any": []}}
    fd, tpath = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(terms, fh)
    # (a) markdown-split term in the doc body
    doc = _write_fixture(_v21_base() + "- we met re delta **echo** foxtrot today\n")
    try:
        r = run_probe([doc, "--terms=%s" % tpath])
        assert r.returncode == 1, (
            "markdown-split term must still leak-fail, got %d\n%s" % (r.returncode, r.stdout))
        assert "delta" not in r.stdout, (
            "report echoed part of the confidential term:\n%s" % r.stdout)
    finally:
        os.remove(doc)
    # (b) duplicated run containing the term -> excerpt withheld
    shared = ("alpha bravo charlie delta echo foxtrot golf hotel india "
              "juliet kilo lima mike november oscar")
    doc = _write_fixture(_v21_base() + "- " + shared + "\n")
    fd, sc = tempfile.mkstemp(suffix="_session-context.md", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("unrelated\n- " + shared + "\n")
    try:
        r = run_probe([doc, "--terms=%s" % tpath, "--session-context=%s" % sc])
        assert "excerpt withheld" in r.stdout, (
            "expected the duplication excerpt to be withheld:\n%s" % r.stdout)
        assert "alpha bravo charlie" not in r.stdout, (
            "the term-bearing excerpt text was printed:\n%s" % r.stdout)
    finally:
        os.remove(doc)
        os.remove(sc)
    print("  PASS test_leak_formatting_and_excerpt_withholding (split term caught; excerpt withheld)")


def test_guard_liveness_real_no_orphans():
    """Check 11 against the LIVE CLAUDE.md / settings.json / scheduled-tasks / pre-push
    shim finds NO orphans: every guard named in the real 'Guards:' line has a live
    invocation point. This is the end-to-end proof the meta-guard closes the exact gap
    that motivated it -- a guard named "active" whose only runner was silently retired.
    A failure here means either an extraction/lookup bug OR a guard genuinely lost its
    runner (e.g. the ora-doctrine-integrity-guard scheduled-task SKILL.md that wires
    governor-drift-probe.py went missing) -- both are real signals, not noise to mute.
    """
    if not os.path.isdir(LIVE_MEMORY_DIR):
        # Guard list comes from memory/tech.md 3f; memory is local-only (PR 476).
        skip_live("guard liveness, real doctrine",
                  "live memory folder %s absent (local-only)" % LIVE_MEMORY_DIR)
        return
    r = run_probe()  # defaults to the real CLAUDE.md (live mode)
    assert r.returncode == 0, (
        "expected exit 0 against real CLAUDE.md, got %d\nSTDOUT:\n%s\nSTDERR:\n%s"
        % (r.returncode, r.stdout, r.stderr))
    assert "Guard liveness:" in r.stdout, (
        "probe did not run the guard-liveness check:\n%s" % r.stdout)
    assert "has no live invocation point found" not in r.stdout, (
        "check 11 found an orphan guard in the live doctrine (a named guard with no "
        "settings.json hook / scheduled-task SKILL.md / pre-push shim runner):\n%s"
        % r.stdout)
    # All 8 named guards, so a guard silently dropped from the list (a wrapped line,
    # a moved bullet) fails here instead of shrinking the checked set unnoticed.
    for guard in ("doctrine-integrity-probe.py", "governor-drift-probe.py",
                  "git-prepush-doctrine-gate.py", "eos-telemetry", "eos-plan-gate",
                  "eos-claude-md-guard", "commit-provenance-guard.py",
                  "commit-provenance-recorder.py"):
        line = next((l for l in r.stdout.splitlines()
                     if l.lstrip().startswith("[OK]") and (" " + guard + " ") in l), "")
        assert "live invocation point found" in line, (
            "%s should resolve to a live invocation point:\n%s" % (guard, r.stdout))
    print("  PASS test_guard_liveness_real_no_orphans (8 guards resolve, 0 orphans)")


def test_guard_liveness_fixture_orphan_and_override_excluded():
    """Check 11 on a fixture 'Guards:' line, proving three properties at once:
    (a) a wired guard (eos-telemetry, resolved against the REAL settings.json) is [OK];
    (b) an unwired guard produces the orphan WARN and, being WARN-only this rollout,
        does NOT flip the exit code (mirrors the checks 9/10 WARN-only precedent);
    (c) the eos-plan-gate-style override recipe `touch hooks/sessions/<id>/override`
        -- a second backtick token inside a parenthetical -- is NOT mis-parsed as a
        guard (exactly 2 guards extracted, and 'touch hooks' never printed)."""
    # Real middle-dot (U+00B7) separator between entries, as the live doctrine uses.
    guards = ("Guards: `eos-telemetry` (compliance) · `zzz-orphan-guard.py` "
              "(4+ edits; override `touch hooks/sessions/<id>/override`); all fail open.")
    path = _write_fixture(_guards_fixture(guards))
    # Isolate from the live tech.md 3f list, which check 11 unions in: a tech.md
    # with no guard-set bullet contributes nothing, so the count stays exactly 2.
    tech = _write_tech_md("## 3f. Engineering OS guards\n- no list here\n")
    try:
        r = run_probe([path, "--tech-md=" + tech])
        assert r.returncode == 0, (
            "guard-liveness is WARN-only; a lone orphan must not flip the exit code, "
            "got %d\nSTDOUT:\n%s\nSTDERR:\n%s" % (r.returncode, r.stdout, r.stderr))
        assert "Guard liveness: 2 guard(s) checked" in r.stdout, (
            "expected exactly 2 guards extracted (override recipe excluded):\n%s" % r.stdout)
        assert (("has no live invocation point found" in r.stdout
                 and "zzz-orphan-guard.py" in r.stdout)
                or probe_degraded_for(r, "guard", "zzz-orphan-guard.py",
                                      "unwired guard flagged as orphan")), (
            "expected the unwired guard to be flagged an orphan:\n%s" % r.stdout)
        ok = next((l for l in r.stdout.splitlines()
                   if l.lstrip().startswith("[OK]") and " eos-telemetry " in l), "")
        assert "live invocation point found" in ok, (
            "wired guard eos-telemetry should resolve against the real settings.json:\n%s"
            % r.stdout)
        assert "touch hooks" not in r.stdout, (
            "the override recipe was mis-parsed as a guard (should be shape-filtered):\n%s"
            % r.stdout)
    finally:
        os.remove(path)
        os.remove(tech)
    print("  PASS test_guard_liveness_fixture_orphan_and_override_excluded "
          "(2 guards; wired OK, orphan WARN, override excluded, exit 0)")


def test_guard_liveness_sees_write_dispatcher_post_hooks():
    """R38-8: eos-plan-marker / commit-provenance-recorder / memory-nag-correction run
    via posttooluse-write-dispatcher.py and have no settings entry of their own. They
    resolve [OK] ONLY when the dispatcher is wired in settings and names them in a
    PostHook(...) call; a dispatcher that is not wired gives no free OK."""
    import shutil
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = os.path.join(here, "hooks", "posttooluse-write-dispatcher.py")
    if not os.path.isfile(src):
        print("  SKIP test_guard_liveness_sees_write_dispatcher_post_hooks (no dispatcher)")
        return
    guards = "Guards: `commit-provenance-recorder.py` \u00b7 `memory-nag-correction.py`; fail open."
    real = open(src, encoding="utf-8").read()
    nag = 'PostHook("memory-nag-correction", _WRITES, "module"),'
    assert nag in real
    # Each mutation DROPS memory-nag-correction from the live chain by some route; it
    # must NOT resolve OK (False). The control (None) keeps all three OK.
    muts = {
        "control": None,
        "commented": real.replace(nag, "# " + nag),
        "emptied_later": real + "\nPOST_HOOKS = ()\n",
        "annotated_later": real + "\nPOST_HOOKS: tuple = ()\n",
        "computed_later": real + "\nPOST_HOOKS = tuple(h for h in POST_HOOKS if h.name != 'x')[:0]\n",
        "string_copy": real.replace(nag, "") + '\n_D = """\nPOST_HOOKS = (\n    PostHook("memory-nag-correction", 1, 2),\n)\n"""\n',
        "in_if": real + "\nif True:\n    POST_HOOKS = ()\n",
        "in_try": real + "\ntry:\n    POST_HOOKS = ()\nexcept Exception:\n    pass\n",
        "augassign": real + "\nPOST_HOOKS *= 0\n",
        "unpack": real + "\n_A, POST_HOOKS = 1, ()\n",
        "starred": real + "\n*POST_HOOKS, = ()\n",
        "globals_str": real + "\nglobals()['POST_HOOKS'] = ()\n",
        "walrus": real + "\n(POST_HOOKS := ())\n",
        "for_target": real + "\nfor POST_HOOKS in [()]:\n    pass\n",
        "del": real + "\ndel POST_HOOKS\n",
        "import_alias": real + "\nfrom os import sep as POST_HOOKS\n",
        "globals_update": real + "\nglobals().update(POST_HOOKS=())\n",
        "def_rebind": real + "\ndef POST_HOOKS():\n    pass\n",
        "class_rebind": real + "\nclass POST_HOOKS(tuple):\n    pass\n",
        "async_def_rebind": real + "\nasync def POST_HOOKS():\n    pass\n",
        "except_as": real + "\ntry:\n    pass\nexcept Exception as POST_HOOKS:\n    pass\n",
        "match_as": real + "\nmatch 1:\n    case POST_HOOKS:\n        pass\n",
        "match_star": real + "\nmatch [1]:\n    case [*POST_HOOKS]:\n        pass\n",
        "match_rest": real + "\nmatch {}:\n    case {**POST_HOOKS}:\n        pass\n",
        "sysmodules_attr": real.replace('if __name__ == "__main__":', 'import sys\nsys.modules[__name__].POST_HOOKS = ()\nif __name__ == "__main__":', 1),
        "main_attr": real.replace('if __name__ == "__main__":', 'import __main__\n__main__.POST_HOOKS = ()\nif __name__ == "__main__":', 1),
        "param_shadow": real.replace("def main():", "def main(POST_HOOKS=()):", 1),
        "list_literal": real.replace("POST_HOOKS = (", "POST_HOOKS = [", 1).replace("\n)\n\n# Union", "\n]\n\n# Union", 1) + "\nPOST_HOOKS[:] = []\n",
        "handoff_emptied": real.replace("_base.POST_HOOKS = POST_HOOKS", "_base.POST_HOOKS = ()", 1),
        "concat_name": real.replace('"memory-nag-correction"', '"memory-nag-correction" + "-off"', 1),
    }
    for label, text in muts.items():
        root = tempfile.mkdtemp(prefix="probe_wdm_root_")
        tech = _write_tech_md("## 3f. Engineering OS guards\n- no list here\n")
        try:
            os.makedirs(os.path.join(root, "hooks"))
            with open(os.path.join(root, "CLAUDE.md"), "w", encoding="utf-8") as f:
                f.write("# t\n\n## Engineering OS (Code-only)\n- " + guards + "\n")
            with open(os.path.join(root, "hooks", "posttooluse-write-dispatcher.py"), "w",
                      encoding="utf-8") as f:
                f.write(real if text is None else text)
            with open(os.path.join(root, "settings.json"), "w", encoding="utf-8") as f:
                json.dump({"hooks": {"PostToolUse": [{"hooks": [{"type": "command",
                           "command": "python C:/x/hooks/posttooluse-write-dispatcher.py"}]}]}}, f)
            r = run_probe(["--tech-md=" + tech, "--live-root=" + root])
            ok = any(l.lstrip().startswith("[OK]") and " memory-nag-correction.py " in l
                     for l in r.stdout.splitlines())
            assert ok == (text is None), "mutation %s: memory-nag resolved=%s\n%s" % (
                label, ok, r.stdout)
        finally:
            shutil.rmtree(root, ignore_errors=True)
            os.remove(tech)
    for wired in (True, False):
        root = tempfile.mkdtemp(prefix="probe_wd_root_")
        tech = _write_tech_md("## 3f. Engineering OS guards\n- no list here\n")
        try:
            os.makedirs(os.path.join(root, "hooks"))
            with open(os.path.join(root, "CLAUDE.md"), "w", encoding="utf-8") as f:
                f.write("# t\n\n## Engineering OS (Code-only)\n- " + guards + "\n")
            shutil.copy(src, os.path.join(root, "hooks", "posttooluse-write-dispatcher.py"))
            cmds = ([{"hooks": [{"type": "command", "command":
                                 "python C:/x/hooks/posttooluse-write-dispatcher.py"}]}]
                    if wired else [])
            with open(os.path.join(root, "settings.json"), "w", encoding="utf-8") as f:
                json.dump({"hooks": {"PostToolUse": cmds}}, f)
            r = run_probe(["--tech-md=" + tech, "--live-root=" + root])
            for g in ("commit-provenance-recorder.py", "memory-nag-correction.py"):
                ok = any(l.lstrip().startswith("[OK]") and (" " + g + " ") in l
                         for l in r.stdout.splitlines())
                assert ok == wired, ("wired=%s: %s resolved=%s\n%s" % (wired, g, ok, r.stdout))
        finally:
            shutil.rmtree(root, ignore_errors=True)
            os.remove(tech)
    print("  PASS test_guard_liveness_sees_write_dispatcher_post_hooks (wired OK, unwired WARN)")


def _write_tech_md(content):
    fd, path = tempfile.mkstemp(suffix="_tech.md", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


# A 3f section shaped like the live tech.md: a detail bullet whose backticks are NOT
# guards (eos-plan-gate's override recipe), then the bold-labelled guard-set bullet.
# A decoy guard-set bullet in 3g proves the parse is scoped to section 3f.
TECH_MD_3F = (
    "## 3e. Other\n- unrelated `not-a-guard-3e`\n\n"
    "## 3f. Engineering OS calibration guards -- bypass/check detail\n"
    "- **`eos-plan-gate`** blocks after 4+ unplanned edits; bypass via "
    "`echo reason: <why> > hooks/sessions/<id>/override`.\n"
    "- **Engineering OS guard set (moved from CLAUDE.md):** `eos-telemetry` \u00b7 "
    "`zzz-orphan-guard.py`; all fail open.\n\n"
    "## 3g. Next\n- **Engineering OS guard set (decoy):** `zzz-decoy-3g.py`\n")


def test_guard_liveness_falls_back_to_tech_md():
    """No 'Guards:' line in CLAUDE.md -> check 11 reads the guard set from tech.md
    section 3f (its home since the CLAUDE.md word-budget trim). Exactly the 2 guards
    on the bold guard-set bullet are checked: the 3f detail bullet's backticks, the
    3e token and the 3g decoy are all excluded; wired guard OK, orphan WARN, exit 0."""
    path = _write_fixture(_v21_base())
    tech = _write_tech_md(TECH_MD_3F)
    try:
        r = run_probe([path, "--tech-md=" + tech])
        assert r.returncode == 0, (
            "fallback list found -> WARN-only orphan must not flip exit, got %d\n"
            "STDOUT:\n%s\nSTDERR:\n%s" % (r.returncode, r.stdout, r.stderr))
        assert "Guard liveness: 2 guard(s) checked (source: tech.md" in r.stdout, (
            "expected 2 guards read from tech.md 3f:\n%s" % r.stdout)
        ok = next((l for l in r.stdout.splitlines()
                   if l.lstrip().startswith("[OK]") and " eos-telemetry " in l), "")
        assert "live invocation point found" in ok, (
            "eos-telemetry should resolve against the real settings.json:\n%s" % r.stdout)
        assert (("has no live invocation point found" in r.stdout
                 and "zzz-orphan-guard.py" in r.stdout)
                or probe_degraded_for(r, "guard", "zzz-orphan-guard.py",
                                      "unwired guard flagged as orphan")), (
            "expected the unwired guard to be flagged an orphan:\n%s" % r.stdout)
        for bad in ("zzz-decoy-3g", "not-a-guard-3e"):
            assert bad not in r.stdout, (
                "'%s' leaked into check 11 output:\n%s" % (bad, r.stdout))
        # "skipped" stays a WHOLE-output check (it also catches fail-open skips on
        # tracked inputs). Exempt only a "... skipped ...: not found: <path>" line whose
        # path is a machine-local file genuinely absent here (2026-11-06, CI).
        local_files = {os.path.normcase(SESSION_CONTEXT_MD), os.path.normcase(LIVE_TERMS_JSON)}
        skipped = [l for l in r.stdout.splitlines() if "skipped" in l]
        unexplained = []
        for l in skipped:
            m = re.search(r"skipped.*not found: (.+)$", l)
            missing_file = m.group(1).strip() if m else ""
            # ...or a file in the local-only memory folder (PR 476) when that folder is
            # genuinely absent here.
            in_absent_memory = (
                missing_file and not os.path.isdir(LIVE_MEMORY_DIR)
                and os.path.normcase(os.path.dirname(missing_file))
                == os.path.normcase(LIVE_MEMORY_DIR))
            if not (missing_file and (os.path.normcase(missing_file) in local_files
                                      or in_absent_memory)
                    and not os.path.exists(missing_file)):
                unexplained.append(l)
        assert not unexplained, (
            "'skipped' leaked into check 11 output:\n%s" % r.stdout)
    finally:
        os.remove(path)
        os.remove(tech)
    print("  PASS test_guard_liveness_falls_back_to_tech_md "
          "(2 guards from 3f only; wired OK, orphan WARN, exit 0)")


def test_guard_liveness_pointer_line_does_not_replace_list():
    """A CLAUDE.md 'Guards:' line that only POINTS at the list (a backticked
    `tech.md`, or plain prose) names no guard, so check 11 must still read tech.md 3f
    rather than 'checking' the pointer token and skipping the real guards."""
    tech = _write_tech_md(TECH_MD_3F)
    paths = []
    try:
        for line in ("Guards (all fail open): see `tech.md` 3f.",
                     "Guards: see tech.md 3f; all fail open."):
            path = _write_fixture(_guards_fixture(line))
            paths.append(path)
            r = run_probe([path, "--tech-md=" + tech])
            assert "Guard liveness: 2 guard(s) checked (source: tech.md" in r.stdout, (
                "pointer line %r must fall back to tech.md 3f:\n%s" % (line, r.stdout))
            assert " tech.md -> " not in r.stdout, (
                "the pointer token was treated as a guard:\n%s" % r.stdout)
    finally:
        os.remove(tech)
        for p in paths:
            os.remove(p)
    print("  PASS test_guard_liveness_pointer_line_does_not_replace_list "
          "(backticked and plain pointers both fall back to tech.md)")


def test_guard_liveness_partial_claude_line_unions_tech_md():
    """A CLAUDE.md 'Guards:' line naming only SOME guards, or a decoy identifier, must
    not shrink the checked set: check 11 unions it with tech.md 3f, so every tech.md
    guard is still checked (round-2 REFUTE finding)."""
    tech = _write_tech_md(TECH_MD_3F)
    paths = []
    try:
        for line, n in (("Guards: `eos-telemetry` (detail) -- full list in tech.md 3f.", 2),
                        ("Guards: listed in `memory` tech.md 3f.", 3)):
            path = _write_fixture(_guards_fixture(line))
            paths.append(path)
            r = run_probe([path, "--tech-md=" + tech])
            assert ("Guard liveness: %d guard(s) checked (source: CLAUDE.md+tech.md)" % n
                    in r.stdout), (
                "line %r: expected %d guards from the union:\n%s" % (line, n, r.stdout))
            assert "zzz-orphan-guard.py" in r.stdout, (
                "line %r: tech.md guard dropped from the checked set:\n%s" % (line, r.stdout))
    finally:
        os.remove(tech)
        for p in paths:
            os.remove(p)
    print("  PASS test_guard_liveness_partial_claude_line_unions_tech_md "
          "(partial and decoy lines still check every tech.md guard)")


def test_guard_liveness_degraded_tech_md_warns():
    """CLAUDE.md names a guard but tech.md's list is gone (bullet removed, or the file
    absent): the CLAUDE.md guard is still checked (exit 0, WARN-only), and the lost
    home is a loud WARN rather than a silent shrink of the checked set."""
    path = _write_fixture(_guards_fixture("Guards: `eos-telemetry`; all fail open."))
    no_list = _write_tech_md("## 3f. Engineering OS guards\n- no list here\n")
    absent = no_list + ".does-not-exist"
    try:
        for tech, needle in ((no_list, "tech.md has no '## 3f.'"),
                             (absent, "tech.md unreadable")):
            r = run_probe([path, "--tech-md=" + tech])
            assert r.returncode == 0, (
                "%s: expected WARN-only exit 0, got %d\n%s" % (needle, r.returncode, r.stdout))
            assert "Guard liveness: 1 guard(s) checked (source: CLAUDE.md)" in r.stdout, (
                "%s: expected the CLAUDE.md guard alone:\n%s" % (needle, r.stdout))
            assert ("[WARN]    guard-liveness: " + needle) in r.stdout, (
                "%s: expected a WARN for the lost tech.md list:\n%s" % (needle, r.stdout))
    finally:
        os.remove(path)
        os.remove(no_list)
    print("  PASS test_guard_liveness_degraded_tech_md_warns "
          "(bullet removed / tech.md absent -> CLAUDE.md guard checked + WARN)")


def test_guard_liveness_fails_closed_without_any_list():
    """No 'Guards:' line in CLAUDE.md AND no guard set in tech.md 3f (bullet removed,
    or tech.md absent) -> hard [MISSING], exit 1. A silently skipped meta-guard is the
    exact failure that let check 11 go dark after the CLAUDE.md trim."""
    path = _write_fixture(_v21_base())
    no_list = _write_tech_md(TECH_MD_3F.replace(
        "- **Engineering OS guard set (moved from CLAUDE.md):**", "- moved:"))
    absent = no_list + ".does-not-exist"
    try:
        for tech, why in ((no_list, "guard-set bullet removed"), (absent, "tech.md absent")):
            r = run_probe([path, "--tech-md=" + tech])
            assert r.returncode == 1, (
                "%s: expected fail-closed exit 1, got %d\n%s" % (why, r.returncode, r.stdout))
            assert "[MISSING] guard-liveness: no guard list" in r.stdout, (
                "%s: expected the guard-list [MISSING] line:\n%s" % (why, r.stdout))
    finally:
        os.remove(path)
        os.remove(no_list)
    print("  PASS test_guard_liveness_fails_closed_without_any_list "
          "(bullet removed / tech.md absent -> exit 1)")


def test_quick_mode_clean_passes():
    """--quick against the real (clean) CLAUDE.md -> exit 0."""
    r = run_probe(["--quick"])
    assert r.returncode == 0, (
        "expected exit 0 for --quick against real CLAUDE.md, got %d\n%s"
        % (r.returncode, r.stdout))
    assert "QUICK-CHECK OK" in r.stdout, "expected the quick-check OK line:\n%s" % r.stdout
    print("  PASS test_quick_mode_clean_passes")


def test_quick_mode_size_budget_fails():
    """--quick on an over-budget fixture -> exit 1, reports size budget only
    (no skills/leak/guard-liveness output -- proves --quick skips those checks)."""
    path = _write_fixture(_v21_base() + ("word " * 1900) + "\n")
    try:
        r = run_probe(["--quick", path])
        assert r.returncode == 1, (
            "expected exit 1 for over-budget --quick fixture, got %d\n%s"
            % (r.returncode, r.stdout))
        assert "size budget exceeded" in r.stdout, (
            "expected size-budget violation:\n%s" % r.stdout)
        assert "Skills referenced" not in r.stdout, (
            "--quick must skip the skills scan:\n%s" % r.stdout)
        assert "Guard liveness" not in r.stdout, (
            "--quick must skip guard-liveness:\n%s" % r.stdout)
    finally:
        os.remove(path)
    print("  PASS test_quick_mode_size_budget_fails (fails, and skips slow checks)")


def test_quick_mode_bare_date_fails():
    """--quick on a fixture with a bare date -> exit 1, reports it; slug dates exempt."""
    path = _write_fixture(_v21_base() + "- ratified 2026-06-10, do not unify\n")
    try:
        r = run_probe(["--quick", path])
        assert r.returncode == 1, (
            "expected exit 1 for bare-date --quick fixture, got %d\n%s"
            % (r.returncode, r.stdout))
        assert "bare date 2026-06-10" in r.stdout, (
            "expected the specific bare-date violation:\n%s" % r.stdout)
    finally:
        os.remove(path)
    print("  PASS test_quick_mode_bare_date_fails")


def test_quick_mode_clean_fixture_passes():
    """--quick on a clean v2.1 fixture -> exit 0."""
    path = _write_fixture(_v21_base())
    try:
        r = run_probe(["--quick", path])
        assert r.returncode == 0, (
            "expected exit 0 for clean --quick fixture, got %d\n%s"
            % (r.returncode, r.stdout))
    finally:
        os.remove(path)
    print("  PASS test_quick_mode_clean_fixture_passes")


def test_memory_index_long_title_short_hook_no_warn():
    """Regression fix: a long title/filename must NOT trip the check when the
    hook (description after the link) is short -- the bug this fix corrects."""
    fd, path = tempfile.mkstemp(suffix="_MEMORY.md", text=True)
    long_title = "A" * 140
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("- [%s](some-very-long-filename-that-eats-the-budget.md) -- ok\n" % long_title)
    try:
        r = run_probe(["--memory-index=%s" % path])
        assert r.returncode == 0, (
            "expected exit 0 (WARN-only check), got %d\n%s" % (r.returncode, r.stdout))
        assert "index entry at line 1" not in r.stdout, (
            "a long title with a short hook must NOT warn (regression):\n%s" % r.stdout)
    finally:
        os.remove(path)
    print("  PASS test_memory_index_long_title_short_hook_no_warn")


def test_memory_index_long_hook_warns():
    """A genuinely long HOOK description (past the link) still warns."""
    fd, path = tempfile.mkstemp(suffix="_MEMORY.md", text=True)
    long_hook = "word " * 40  # well over 150 chars
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("- [Short Title](file.md) -- %s\n" % long_hook)
    try:
        r = run_probe(["--memory-index=%s" % path])
        assert r.returncode == 0, "index check is WARN-only, got %d\n%s" % (r.returncode, r.stdout)
        assert "index entry at line 1" in r.stdout, (
            "a genuinely long hook must still warn:\n%s" % r.stdout)
    finally:
        os.remove(path)
    print("  PASS test_memory_index_long_hook_warns")


def test_memory_index_hookless_entry_no_warn():
    """An entry with no ' -- hook' at all (just a bare link) must not warn or crash."""
    fd, path = tempfile.mkstemp(suffix="_MEMORY.md", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("- [Title](file.md)\n")
    try:
        r = run_probe(["--memory-index=%s" % path])
        assert r.returncode == 0, "hookless entry must not fail, got %d\n%s" % (r.returncode, r.stdout)
        assert "index entry at line 1" not in r.stdout, (
            "a hookless entry must not warn:\n%s" % r.stdout)
    finally:
        os.remove(path)
    print("  PASS test_memory_index_hookless_entry_no_warn")


# --- Check 14: four-site stage-exclusion list sync (2026-08-12) ------------
# Regression origin: ora-health-guard block 4d carried only THREE of the five
# terminal stage values while ora-deal-aging-sla and ora-deal-command-board
# carried all five (ratified 2026-07-27, extended to 4d 2026-08-03). The rule
# that all four sites stay identical is stated only in prose inside the four
# SKILL.mds; nothing mechanical noticed the gap, and a human found it weeks
# later. NOTE the assertion is value-PRESENCE, not byte-identity: the four
# sites legitimately differ in syntax (4d spaces its commas, weekly-hygiene
# states an inclusion list in backticked prose), so a byte comparison would
# fail against correct files on day one.


def test_stage_sync_quiet_when_all_four_carry_all_five():
    mod = _load_probe_module()
    full = " ".join("'%s'" % v for v in mod.STAGE_TERMINAL_VALUES)
    srcs = [(lbl, full) for lbl, _ in mod.STAGE_EXCLUSION_SITES]
    out = mod.check_stage_exclusion_sync(srcs)
    assert out == [], "expected silence when all four carry all five, got %r" % out
    print("  PASS test_stage_sync_quiet_when_all_four_carry_all_five")


def test_stage_sync_flags_the_historical_three_of_five_gap():
    """The actual 2026-08-03 defect: 4d carried three of the five."""
    mod = _load_probe_module()
    full = " ".join("'%s'" % v for v in mod.STAGE_TERMINAL_VALUES)
    partial = " ".join("'%s'" % v for v in mod.STAGE_TERMINAL_VALUES[:3])
    out = mod.check_stage_exclusion_sync(
        [("ora-health-guard", partial), ("ora-deal-aging-sla", full)])
    assert len(out) == 1, "expected exactly one flagged site, got %r" % out
    assert "ora-health-guard" in out[0], out[0]
    assert "Reneg Only" in out[0], "must name WHICH values are missing: %s" % out[0]
    print("  PASS test_stage_sync_flags_the_historical_three_of_five_gap")


def test_stage_sync_catches_hyphen_substituted_for_em_dash():
    """The documented silent-failure trap: a hyphen never matches the value."""
    mod = _load_probe_module()
    hyphenated = " ".join("'%s'" % v.replace("—", "-")
                          for v in mod.STAGE_TERMINAL_VALUES)
    out = mod.check_stage_exclusion_sync([("ora-health-guard", hyphenated)])
    assert out, "a hyphen must NOT satisfy an em-dash value -- that is the trap"
    print("  PASS test_stage_sync_catches_hyphen_substituted_for_em_dash")


def test_stage_sync_reports_every_bad_site_not_just_the_first():
    """Mirrors check_identity_drift's lesson: a first-hit-only report lets the
    rest survive a 'fixed it' claim."""
    mod = _load_probe_module()
    partial = " ".join("'%s'" % v for v in mod.STAGE_TERMINAL_VALUES[:2])
    out = mod.check_stage_exclusion_sync(
        [("a", partial), ("b", partial), ("c", partial)])
    assert len(out) == 3, "expected all three reported, got %d: %r" % (len(out), out)
    print("  PASS test_stage_sync_reports_every_bad_site_not_just_the_first")


def test_stage_sync_accepts_backticked_inclusion_form():
    """ora-weekly-hygiene check C states the same five as an inclusion list in
    backticked prose. That is the sanctioned complement form, not drift."""
    mod = _load_probe_module()
    inclusion = ", ".join("`'%s'`" % v for v in mod.STAGE_TERMINAL_VALUES)
    out = mod.check_stage_exclusion_sync([("ora-weekly-hygiene", inclusion)])
    assert out == [], "backticked inclusion form must not be flagged: %r" % out
    print("  PASS test_stage_sync_accepts_backticked_inclusion_form")


def _load_probe_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("doctrine_integrity_probe", PROBE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- Check 15: skill frontmatter-version vs changelog-version drift (2026-08-22) ---
# Regression origin: reference_skill_description_version_extraction_gotcha.md --
# deal-retirement's frontmatter said v1.1 while its true current version was v1.2
# (visible only via inline [v1.2] tags, no body changelog section to disambiguate at
# the time), caught only by a hand sweep. This closes the "caught by hand, not by
# tooling" gap the 2026-08-22 review flagged.

def test_extract_skill_own_version_prefers_h1_over_description():
    """The documented acquisition-underwriting case: H1 says v4.3, but the
    frontmatter description's FIRST vX.Y( match is the Buy Box sub-schema's v1.1.
    The H1 marker must win."""
    m = _load_probe_module()
    text = (
        "---\n"
        "description: \"...Buy Box & Scorecard v1.1 (Rulings 1-5 ratified 2026-06-09)...\"\n"
        "---\n\n"
        "# Acquisition Underwriting — Oxford Realty Advisors (v4.3 — Buy Box & Scorecard v1.1)\n"
    )
    m2 = _load_probe_module()
    assert m2.extract_skill_own_version(text) == "4.3", m2.extract_skill_own_version(text)
    print("  PASS test_extract_skill_own_version_prefers_h1_over_description")


def test_extract_skill_own_version_falls_back_to_description_without_h1():
    m = _load_probe_module()
    text = (
        "---\n"
        "description: \"Some skill... v2.0 (2026-05-01: initial release)\"\n"
        "---\n\n"
        "# Some Skill (no version marker in this heading)\n"
    )
    assert m.extract_skill_own_version(text) == "2.0"
    print("  PASS test_extract_skill_own_version_falls_back_to_description_without_h1")


def test_extract_skill_own_version_none_when_neither_present():
    m = _load_probe_module()
    text = "---\ndescription: \"No version token anywhere in here\"\n---\n\n# Plain Heading\n"
    assert m.extract_skill_own_version(text) is None
    print("  PASS test_extract_skill_own_version_none_when_neither_present")


def test_extract_changelog_top_version_reads_newest_first_ordering():
    m = _load_probe_module()
    text = (
        "# Some Skill\n\nbody prose\n\n"
        "## Changelog\n"
        "- **v1.2 (2026-07-18):** fixed the thing\n"
        "- v1.1 (2026-07-16): earlier note\n"
    )
    assert m.extract_changelog_top_version(text) == "1.2"
    print("  PASS test_extract_changelog_top_version_reads_newest_first_ordering")


def test_extract_changelog_top_version_reads_oldest_first_ordering():
    """The real communication-intelligence shape: bullets listed ascending
    (v1.1, v1.2, v1.3) -- a first-line read would wrongly return v1.1.
    Version comparison must be numeric, not positional."""
    m = _load_probe_module()
    text = (
        "# Some Skill\n\nbody prose\n\n"
        "## Changelog\n"
        "- v1.1 (2026-07-08): initial\n"
        "- v1.2 (2026-07-11): added a thing\n"
        "- v1.3 (2026-07-24): fixed a thing; also mentions "
        "`other-skill` v9.9 mid-sentence, which must NOT be picked up\n"
    )
    assert m.extract_changelog_top_version(text) == "1.3"
    print("  PASS test_extract_changelog_top_version_reads_oldest_first_ordering")


def test_extract_changelog_top_version_ignores_midsentence_cross_reference():
    """A changelog entry that mentions ANOTHER skill's version number inline
    must not let that number win, even if numerically higher than this
    skill's own top version."""
    m = _load_probe_module()
    text = (
        "# Some Skill\n\nbody prose\n\n"
        "## Changelog\n"
        "- v1.1 (2026-07-24): same fix applied to `other-skill` v9.9, "
        "the higher-volume producer\n"
    )
    assert m.extract_changelog_top_version(text) == "1.1"
    print("  PASS test_extract_changelog_top_version_ignores_midsentence_cross_reference")


def test_extract_changelog_top_version_numeric_not_lexicographic():
    """v1.10 must outrank v1.9 -- a lexicographic string compare would get
    this backwards ('1.10' < '1.9')."""
    m = _load_probe_module()
    text = (
        "# Some Skill\n\n## Changelog\n"
        "- v1.9 (2026-06-01): old\n"
        "- v1.10 (2026-08-01): new\n"
    )
    assert m.extract_changelog_top_version(text) == "1.10"
    print("  PASS test_extract_changelog_top_version_numeric_not_lexicographic")


def test_extract_changelog_top_version_none_without_section():
    m = _load_probe_module()
    assert m.extract_changelog_top_version("# Some Skill\n\nno changelog here\n") is None
    print("  PASS test_extract_changelog_top_version_none_without_section")


def test_skill_version_changelog_drift_flags_real_mismatch():
    """The deal-retirement-shaped regression: frontmatter/H1 says v1.1, changelog
    top entry says v1.2."""
    m = _load_probe_module()
    text = (
        "---\n"
        "description: \"Deal retirement helper v1.1 (2026-07-16: initial)\"\n"
        "---\n\n"
        "# Deal Retirement (v1.1)\n\n"
        "## Changelog\n"
        "- **v1.2 (2026-07-18):** added novation handling\n"
        "- v1.1 (2026-07-16): initial\n"
    )
    finding = m.check_skill_version_changelog_drift("deal-retirement", text)
    assert finding is not None and "v1.1" in finding and "v1.2" in finding, finding
    print("  PASS test_skill_version_changelog_drift_flags_real_mismatch")


def test_skill_version_changelog_drift_quiet_when_aligned():
    m = _load_probe_module()
    text = (
        "---\ndescription: \"A skill v1.2 (2026-07-18: fix)\"\n---\n\n"
        "# A Skill (v1.2)\n\n## Changelog\n- **v1.2 (2026-07-18):** fix\n"
    )
    assert m.check_skill_version_changelog_drift("a-skill", text) is None
    print("  PASS test_skill_version_changelog_drift_quiet_when_aligned")


def test_skill_version_changelog_drift_quiet_when_no_changelog_section():
    """Fail-open: most skills carry no changelog section at all -- that must
    never itself be a finding."""
    m = _load_probe_module()
    text = "---\ndescription: \"A skill v1.0\"\n---\n\n# A Skill (v1.0)\n\nno changelog here\n"
    assert m.check_skill_version_changelog_drift("a-skill", text) is None
    print("  PASS test_skill_version_changelog_drift_quiet_when_no_changelog_section")


def test_live_probe_wires_skill_version_changelog_drift_check():
    """Integration: the live probe run must report the new check ran (a count
    line), and must stay exit 0 -- this check is WARN-only by design, never
    a gate failure."""
    r = run_probe()  # live mode: no argv
    assert r.returncode == 0, "live probe must stay exit 0\n%s" % r.stdout
    assert "Skill version/changelog drift: checked" in r.stdout, (
        "expected the new check's summary line in live output:\n%s" % r.stdout)
    print("  PASS test_live_probe_wires_skill_version_changelog_drift_check")


# --- Check 13: doctrine-vs-deliverable identity drift (2026-08-03) ---------
# Regression origin: CLAUDE.md said "Principal" while 38 .docx deliverables, three
# ora-skills sources and build_t1_letterpack.py's outbound signature block all said
# "VP Acquisitions" -- for nearly two months, across two contradictory ratified
# rulings, with no guard noticing. See event_log.md 2026-08-03.

def test_title_normalisation_folds_renderings():
    """The same title written four ways must fold to one key, and a different
    title must NOT fold into it. Without this the probe would flag
    build_t1_letterpack.py's 'Vice President, Acquisitions' as drift against
    CLAUDE.md's 'VP Acquisitions' -- they are the same title."""
    m = _load_probe_module()
    same = ["VP Acquisitions", "VP of Acquisitions", "Vice President, Acquisitions",
            "Vice President of Acquisitions", "  vice  president,  acquisitions  "]
    keys = {m.normalize_title(s) for s in same}
    assert len(keys) == 1, "renderings must fold to one key; got %r" % keys
    assert m.normalize_title("Principal") not in keys, \
        "Principal must not fold into the VP-Acquisitions key"
    print("  PASS test_title_normalisation_folds_renderings")


def test_canonical_title_extracted_from_identity_line():
    m = _load_probe_module()
    doc = ('# doc\n\n## Identity\n'
           '- Gabriel Goldberg, VP Acquisitions, Oxford Realty Advisors (ORA) '
           '-- private family-office industrial real estate. Founder: Eric '
           'Goldberg (father).\n')
    assert m.canonical_identity_title(doc) == m.normalize_title("VP Acquisitions")
    other = doc.replace("VP Acquisitions", "Principal")
    assert m.canonical_identity_title(other) == m.normalize_title("Principal")
    assert m.canonical_identity_title("no identity line here") is None
    print("  PASS test_canonical_title_extracted_from_identity_line")


def test_scan_finds_signature_block_assertion():
    """The real defect shape: name and title on ADJACENT lines in a generator."""
    m = _load_probe_module()
    src = ('def sig(doc):\n'
           '    add(doc, "Gabriel Goldberg", space_after=0)\n'
           '    add(doc, "Vice President, Acquisitions", space_after=0)\n')
    hits = m.scan_title_assertions(src)
    assert len(hits) == 1, "expected one assertion, got %r" % (hits,)
    lineno, raw, norm = hits[0]
    # Report the TITLE's line (3), not the name's (2) -- the title is the token a
    # fix has to edit, so it is the actionable locator.
    assert lineno == 3 and norm == m.normalize_title("VP Acquisitions"), \
        "wrong line/title: %r" % (hits[0],)
    print("  PASS test_scan_finds_signature_block_assertion")


def test_scan_ignores_principal_in_unrelated_prose():
    """'principal' is an ordinary finance word. It must only count when asserted
    as Gabriel's title, or the probe drowns in false positives on loan text."""
    m = _load_probe_module()
    noise = ("The principal amount outstanding is $2.8M. Repayment of principal\n"
             "begins in June. Principal and interest are escrowed separately.\n"
             "Gabriel Goldberg reviewed the note.\n"
             "The principal balance was later written down.\n")
    assert m.scan_title_assertions(noise) == [], \
        "prose 'principal' must not register: %r" % (m.scan_title_assertions(noise),)
    print("  PASS test_scan_ignores_principal_in_unrelated_prose")


def test_drift_detection_is_symmetric_and_quiet_when_aligned():
    m = _load_probe_module()
    canon_vp = m.normalize_title("VP Acquisitions")
    agree = [("letterpack.py",
              'add("Gabriel Goldberg")\nadd("Vice President, Acquisitions")\n')]
    assert m.check_identity_drift(canon_vp, agree) == [], \
        "an equivalent rendering must not be reported as drift"

    conflict = [("settings_template.md", "**Owner:** Gabriel Goldberg, Principal\n")]
    found = m.check_identity_drift(canon_vp, conflict)
    assert len(found) == 1 and "settings_template.md" in found[0], \
        "expected one drift finding, got %r" % (found,)

    # Symmetry: the historical state (canon Principal, emitters VP) must ALSO fire.
    # A one-directional check would have stayed silent for the entire 2-month window.
    canon_pr = m.normalize_title("Principal")
    back = m.check_identity_drift(canon_pr, agree)
    assert len(back) == 1, "reverse drift must fire too; got %r" % (back,)
    print("  PASS test_drift_detection_is_symmetric_and_quiet_when_aligned")


def test_drift_reports_every_conflicting_source_not_just_the_first():
    """38 deliverables drifted at once. Reporting only the first would understate
    the blast radius and let the rest survive a 'fixed it' claim."""
    m = _load_probe_module()
    canon = m.normalize_title("VP Acquisitions")
    srcs = [("a.md", "Gabriel Goldberg, Principal, Oxford Realty Advisors\n"),
            ("b.md", "Gabriel Goldberg, Principal\n"),
            ("c.md", "Gabriel Goldberg, VP Acquisitions\n")]
    found = m.check_identity_drift(canon, srcs)
    assert len(found) == 2, "expected both conflicting sources, got %r" % (found,)
    assert not any("c.md" in f for f in found), "aligned source must not be reported"
    print("  PASS test_drift_reports_every_conflicting_source_not_just_the_first")


def test_compound_role_states_title_in_the_tail():
    """'Gabriel Goldberg, Member / Principal' is a title assertion. Missing it
    let document-assembly's signing-authority line drift unreported."""
    m = _load_probe_module()
    hits = m.scan_title_assertions(
        '- Signing authority: "Gabriel Goldberg, Member / Principal" unless the\n')
    assert [h[2] for h in hits] == [m.normalize_title("Principal")], \
        "compound role must resolve to its tail title; got %r" % (hits,)
    print("  PASS test_compound_role_states_title_in_the_tail")


def test_title_word_before_the_name_is_not_an_assertion():
    """communication-intelligence:213 says '...never valid for this principal.
    Corrected to Gabriel Goldberg / ...'. The word PRECEDES the name and means
    'this person', not a title. Scanning forward-only is what keeps it quiet."""
    m = _load_probe_module()
    prose = ("signed outbound comms as \"Ze Ooba\", an incorrect/retired identity "
             "never valid for this principal. Corrected to Gabriel Goldberg / "
             "`ggoldberg@oxfordra.net` per current routing canon.\n")
    assert m.scan_title_assertions(prose) == [], \
        "a title word before the name must not register: %r" % (
            m.scan_title_assertions(prose),)
    print("  PASS test_title_word_before_the_name_is_not_an_assertion")


def test_title_followed_by_employer_preposition():
    """'Gabriel Goldberg, Principal at Oxford Realty Advisors' IS an assertion --
    found as a false negative by the REFUTE sweep, because 'at' is lowercase and
    the terminator rule rejected it. The preposition alone cannot decide; what
    follows it can. 'principal of the loan' must still stay quiet."""
    m = _load_probe_module()
    pr = m.normalize_title("Principal")
    for txt in ("Gabriel Goldberg, Principal at Oxford Realty Advisors (ORA).\n",
                "User is Gabriel Goldberg, Principal of Oxford Realty Advisors.\n"):
        assert [h[2] for h in m.scan_title_assertions(txt)] == [pr], \
            "employer preposition must register: %r" % (
                m.scan_title_assertions(txt),)
    for txt in ("Gabriel Goldberg reviewed the principal of the loan today.\n",
                "Gabriel Goldberg, principal at the time, signed for it.\n"):
        assert m.scan_title_assertions(txt) == [], \
            "lowercase continuation must stay quiet: %r" % (
                m.scan_title_assertions(txt),)
    print("  PASS test_title_followed_by_employer_preposition")


def test_changelog_prose_documenting_a_title_fix_stays_quiet():
    """Found live: a v1.2 changelog describing this very fix put "Gabriel
    Goldberg" and "Principal" as adjacent quoted strings on ONE line, and the
    signature-block rule matched it -- the record of the fix tripping the check.
    A signature block spans lines; prose does not."""
    m = _load_probe_module()
    prose = ('description: ... every draft signed as plain "Gabriel Goldberg" with '
             'no lookup ... v1.2 (2026-08-03: signed Gabriel as "Principal" against '
             'the ratified "VP Acquisitions" -- corrected)\n')
    assert m.scan_title_assertions(prose) == [], \
        "one-line changelog prose must not register: %r" % (
            m.scan_title_assertions(prose),)
    # ...but the genuine two-line generator block must still be caught.
    block = ('add(doc, "Gabriel Goldberg", space_after=0)\n'
             'add(doc, "Vice President, Acquisitions", space_after=0)\n')
    assert len(m.scan_title_assertions(block)) == 1, \
        "narrowing must not lose the real signature-block shape"
    print("  PASS test_changelog_prose_documenting_a_title_fix_stays_quiet")


def test_exemption_is_line_scoped_not_file_scoped():
    """document-assembly's signing-authority line is exempt (LLC capacity, not a
    firm title -- Gabriel's 2026-08-03 ruling). The exemption must NOT blind the
    probe to other drift in that same file, or one ruling silently disables the
    check for a whole emitter."""
    m = _load_probe_module()
    canon = m.normalize_title("VP Acquisitions")
    exempt_only = [("document-assembly/SKILL.md",
                    '- Signing authority: "Gabriel Goldberg, Member / Principal" '
                    'unless the operating agreement says otherwise\n')]
    assert m.check_identity_drift(canon, exempt_only) == [], \
        "the ruled-on signing line must not warn"

    also_drifting = [("document-assembly/SKILL.md",
                      '- Signing authority: "Gabriel Goldberg, Member / Principal" ok\n'
                      '- Letterhead: Gabriel Goldberg, Principal\n')]
    found = m.check_identity_drift(canon, also_drifting)
    assert len(found) == 1 and "line 2" in found[0], \
        "other drift in an exempted file must still be reported: %r" % (found,)

    # The exemption is keyed to its emitter; the same text elsewhere still warns.
    elsewhere = [("other-skill/SKILL.md", exempt_only[0][1])]
    assert len(m.check_identity_drift(canon, elsewhere)) == 1, \
        "exemption must not leak to another emitter"
    print("  PASS test_exemption_is_line_scoped_not_file_scoped")


def test_exemption_covers_its_own_explanatory_comment():
    """LIVE BUG, found 2026-08-03 by running the probe against the real,
    already-fixed document-assembly/SKILL.md: the explanatory comment that
    documents the signing-authority exemption (the line directly below it)
    illustrates the SAME ruling with a second worked example -- the 21
    Outlook landlord signatures, 'Gabriel Goldberg, Principal' -- which is
    its own independent title-assertion hit on a DIFFERENT line than the
    exempted 'Signing authority:' line. The line-scoped exemption correctly
    left this second line uncovered, so the comment EXPLAINING a known false
    positive became a second false positive itself -- verified via a live
    `python maintenance/doctrine-integrity-probe.py` run before this fix,
    which printed exactly this WARN."""
    m = _load_probe_module()
    canon = m.normalize_title("VP Acquisitions")
    real_shape = [("document-assembly/SKILL.md",
        '- Signing authority: "Gabriel Goldberg, Member / Principal" unless the '
        'entity\'s operating agreement specifies otherwise; if uncertain, ask '
        'Gabriel\n'
        '  - **DO NOT "correct" this to "VP Acquisitions" (Gabriel ruling, '
        '2026-08-03).** This line is ENTITY-EXECUTION CAPACITY, not a firm '
        'title. Same exemption covers the 21 `Landlord - *` Outlook '
        'signatures, which sign "[LLC], by Oxford Realty Advisors LLC, its '
        'Manager / Gabriel Goldberg, Principal" -- Gabriel\'s capacity within '
        'the Manager entity, not his job title.\n')]
    assert m.check_identity_drift(canon, real_shape) == [], (
        "the comment that explains the known false positive must not become "
        "a second false positive: %r" % (m.check_identity_drift(canon, real_shape),))

    # A genuinely NEW, unrelated title assertion elsewhere in the same file
    # must still be caught -- this fix must not widen into a file-wide pass.
    still_catches_real_drift = [("document-assembly/SKILL.md",
        real_shape[0][1] + '- Cover sheet: Gabriel Goldberg, Principal\n')]
    found = m.check_identity_drift(canon, still_catches_real_drift)
    assert len(found) == 1 and "Cover sheet" not in found[0] and "line 3" in found[0], (
        "an unrelated new drift line in the same file must still be reported: "
        "%r" % (found,))
    print("  PASS test_exemption_covers_its_own_explanatory_comment")


def test_live_probe_wires_identity_sweep_and_is_non_fatal():
    """End-to-end: the sweep must actually run against the real tree and must be
    WARN-only. Deliberately does NOT assert the tree is clean -- pinning that
    would make this test fixture-shaped, and it would start failing the moment a
    real emitter drifts, which is exactly when the probe is doing its job."""
    r = run_probe()
    assert "Doctrine-vs-deliverable identity" in r.stdout, \
        "sweep did not run in live mode:\n%s" % r.stdout
    assert r.returncode == 0, \
        "identity drift must WARN, never fail the probe:\n%s" % r.stdout
    print("  PASS test_live_probe_wires_identity_sweep_and_is_non_fatal")


def test_selfcheck_positive_and_negative_controls():
    """leak_scan_selfcheck: a clean sample (no synthetic terms) -> ok=True; a sample
    that DOES contain a synthetic term (collision) -> ok=False with a finding."""
    m = _load_probe_module()
    ok, findings = m.leak_scan_selfcheck([("clean", "ordinary CLAUDE doctrine text, no fixtures")])
    assert ok and not findings, "clean sample must pass the self-check; got %r" % findings
    bad = "policy note mentioning Project Halcyon Placeholder in prose"
    ok2, findings2 = m.leak_scan_selfcheck([("bad", bad)])
    assert not ok2 and any("collided" in f or "over-match" in f for f in findings2), (
        "a synthetic-term collision must fail the self-check; got %r" % findings2)
    print("  PASS test_selfcheck_positive_and_negative_controls")


def test_selfcheck_detects_broken_matcher():
    """If contains_run regresses (always False), the POSITIVE control must catch it ->
    ok=False with a NON-FUNCTIONAL finding. This is the assurance the check exists to give."""
    m = _load_probe_module()
    orig = m.contains_run
    try:
        m.contains_run = lambda hay, needle: False  # simulate a broken matcher
        ok, findings = m.leak_scan_selfcheck([("clean", "nothing here")])
        assert not ok and any("NON-FUNCTIONAL" in f for f in findings), (
            "a broken matcher must fail the self-check; got %r" % findings)
    finally:
        m.contains_run = orig
    print("  PASS test_selfcheck_detects_broken_matcher")


def test_no_active_deal_runs_selfcheck_and_passes():
    """Integration: with a 0-active-deal terms file, the probe runs the synthetic
    self-check (instead of going inert) and stays exit 0, announcing a PASS."""
    import json
    terms = {"_meta": {"purpose": "test"},
             "closed_deal": {"label": "t", "active": False, "always": ["zzz-closed"]}}
    fd, tpath = tempfile.mkstemp(suffix="_terms.json", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(terms, fh)
    doc = _write_fixture(_v21_base())
    try:
        r = run_probe([doc, "--terms=%s" % tpath])
        assert r.returncode == 0, (
            "0-active-deal self-check must keep exit 0, got %d\n%s" % (r.returncode, r.stdout))
        assert "self-check: PASS" in r.stdout, (
            "the probe must announce the matcher self-check PASS:\n%s" % r.stdout)
        assert "[MISSING]" not in r.stdout, "no MISSING expected on a passing self-check:\n%s" % r.stdout
    finally:
        os.remove(doc)
        os.remove(tpath)
    print("  PASS test_no_active_deal_runs_selfcheck_and_passes")


def test_dated_archive_dirs_pruned_from_skill_scan():
    """FALSE-NEGATIVE gap closed 2026-07-24 (same class as governor-drift-probe's).
    SKILL_PRUNE_DIRS matched a dir named EXACTLY '_archive', but the live convention is
    '_archive_<date>[_suffix]'. Claude_Workspace/00_Governance/Scheduled/ holds four such
    dirs with 11 SKILL.md files, so RETIRED skills resolved as PRESENT -- defeating the
    documented intent ("a deleted skill that lingers only in a backup still reports
    MISSING"). Direction matters: on a resolver, an unpruned archive is a false NEGATIVE."""
    m = _load_probe_module()
    assert m._is_pruned_skill_dir("_archive")
    assert m._is_pruned_skill_dir("_ARCHIVE")                      # walk lowercases; be explicit
    assert m._is_pruned_skill_dir("_archive_2026-06-09_retired")
    assert m._is_pruned_skill_dir("_archive_2026-07-12_orphans")
    assert m._is_pruned_skill_dir("_staging_2026-01-01")
    assert m._is_pruned_skill_dir("backups")
    assert m._is_pruned_skill_dir("node_modules")
    assert m._is_pruned_skill_dir("third_party")
    # TIGHT: requires the separator, so a live skill dir must NOT be pruned. Over-pruning a
    # resolver is ALSO a false negative (skill reads MISSING when it is present), so both
    # directions are unsafe here -- keep the match anchored to the archive convention.
    assert not m._is_pruned_skill_dir("_archives_live")
    assert not m._is_pruned_skill_dir("archive")
    assert not m._is_pruned_skill_dir("acquisition-underwriting")
    assert not m._is_pruned_skill_dir("loi-generation")
    print("  PASS test_dated_archive_dirs_pruned_from_skill_scan")


def test_archived_skill_no_longer_resolves_e2e():
    """A retired skill living ONLY under _archive_<date>/ must not resolve, while an
    identically-named LIVE skill still does. Built as a temp tree so the assertion does not
    depend on the real workspace's archive contents."""
    m = _load_probe_module()
    import pathlib
    root = pathlib.Path(tempfile.mkdtemp())
    for rel in ("live-skill", "_archive_2026-06-09_retired/retired-skill",
                "_archive_2026-07-12_orphans/nested/deep-retired-skill",
                "_staging_wip/wip-skill", "backups/backed-up-skill"):
        d = root / rel
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\n", encoding="utf-8")
    known, errs, absent = m.collect_skill_dirs([root], m.SKILL_PRUNE_DIRS)
    assert not errs and not absent, (errs, absent)
    assert "live-skill" in known, known
    for gone in ("retired-skill", "deep-retired-skill", "wip-skill", "backed-up-skill"):
        assert gone not in known, "%s resolved out of an archive/backup tree: %s" % (gone, known)
    print("  PASS test_archived_skill_no_longer_resolves_e2e")


def test_worktree_baseref_head_is_clean():
    m = _load_probe_module()
    assert m.check_worktree_baseref({"worktree": {"baseRef": "head"}}) is None
    print("  PASS test_worktree_baseref_head_is_clean")


def test_worktree_baseref_unset_warns():
    """No 'worktree' key at all (the pre-2026-08-05 shape) must warn -- this is
    the exact gap that let EnterWorktree silently branch from origin/main and
    drop local-ahead-of-origin commits."""
    m = _load_probe_module()
    msg = m.check_worktree_baseref({})
    assert msg is not None and "unset" in msg and "\"head\"" in msg, msg
    print("  PASS test_worktree_baseref_unset_warns")


def test_worktree_baseref_fresh_warns():
    m = _load_probe_module()
    msg = m.check_worktree_baseref({"worktree": {"baseRef": "fresh"}})
    assert msg is not None and "'fresh'" in msg, msg
    print("  PASS test_worktree_baseref_fresh_warns")


def test_worktree_baseref_non_dict_worktree_key_warns():
    """A malformed 'worktree' value (not an object) must degrade to the same
    unset-style warning, not crash the probe."""
    m = _load_probe_module()
    msg = m.check_worktree_baseref({"worktree": "head"})
    assert msg is not None and "unset" in msg, msg
    print("  PASS test_worktree_baseref_non_dict_worktree_key_warns")


def test_live_probe_reports_worktree_baseref_ok():
    """Integration: the real settings.json (ratified 'head', 2026-08-05) must be
    reported clean, and only via the live-mode CLI path (no argv) -- fixture-mode
    runs must not touch the live settings.json at all."""
    r = run_probe()  # live mode: no argv
    assert r.returncode == 0, "live probe must stay exit 0\n%s" % r.stdout
    assert 'worktree.baseRef: OK ("head")' in r.stdout, (
        "expected the live worktree.baseRef check to report OK:\n%s" % r.stdout)
    fixture = run_probe([REAL_CLAUDE_MD])  # single-file argv mode: NOT live
    assert "worktree.baseRef" not in fixture.stdout, (
        "fixture-mode (argv path given) must skip the live-settings.json check "
        "entirely, same as the other live_mode-gated checks:\n%s" % fixture.stdout)
    print("  PASS test_live_probe_reports_worktree_baseref_ok")


def test_agent_body_tool_mismatch_flags_outlook_without_tool():
    """deal-flow-triage shipped saying 'Use the Outlook search' with tools = Read, Grep,
    Glob -- it could not do its job. The lint WARNS (never hard-fails)."""
    m = _load_probe_module()
    w = m.agent_body_tool_warnings(
        "x.md", "Method: 1. Use the Outlook search for broker mail.", "Read, Grep, Glob")
    assert len(w) == 1 and "outlook" in w[0].lower(), w
    print("  PASS test_agent_body_tool_mismatch_flags_outlook_without_tool")


def test_agent_body_tool_mismatch_quiet_when_tool_granted():
    m = _load_probe_module()
    tools = "Read, mcp__srv__outlook_email_search"
    assert m.agent_body_tool_warnings(
        "x.md", "Use the Outlook search for mail.", tools) == []
    print("  PASS test_agent_body_tool_mismatch_quiet_when_tool_granted")


def test_agent_body_tool_mismatch_flags_web_tools_not_granted():
    m = _load_probe_module()
    w = m.agent_body_tool_warnings("x.md", "Use WebSearch to find comps.", "Read, Grep")
    assert len(w) == 1 and "websearch" in w[0].lower(), w
    assert m.agent_body_tool_warnings(
        "x.md", "Use WebSearch to find comps.", "Read, WebSearch") == []
    print("  PASS test_agent_body_tool_mismatch_flags_web_tools_not_granted")


def test_agent_body_tool_mismatch_flags_named_mcp_tool_not_granted():
    m = _load_probe_module()
    body = "Call mcp__srv__read_thing then mcp__srv__other_thing."
    w = m.agent_body_tool_warnings("x.md", body, "Read, mcp__srv__read_thing")
    assert len(w) == 1 and "mcp__srv__other_thing" in w[0], w
    print("  PASS test_agent_body_tool_mismatch_flags_named_mcp_tool_not_granted")


def test_agent_body_tool_mismatch_quiet_when_tools_inherited_or_negated():
    """No tools: line = the agent inherits everything -> nothing to mismatch. A body that
    says never use WebSearch is not a capability claim."""
    m = _load_probe_module()
    assert m.agent_body_tool_warnings("x.md", "Use the Outlook search.", None) == []
    assert m.agent_body_tool_warnings(
        "x.md", "Never use WebSearch here.", "Read, Grep") == []
    print("  PASS test_agent_body_tool_mismatch_quiet_when_tools_inherited_or_negated")


def test_check_agent_definitions_reports_mismatch_as_warning_not_failure():
    m = _load_probe_module()
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "zz-mismatch.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: zz-mismatch\ndescription: x\ntools: Read, Grep\n---\n"
                    "Use the Outlook search for mail.\n")
        failures, warnings = m.check_agent_definitions(d)
    assert failures == [], failures
    assert any("zz-mismatch.md" in w and "outlook" in w.lower() for w in warnings), warnings
    print("  PASS test_check_agent_definitions_reports_mismatch_as_warning_not_failure")




def test_agent_body_lint_reports_every_missing_web_tool_and_webfetch():
    m = _load_probe_module()
    w = m.agent_body_tool_warnings(
        "x.md", "Use WebSearch to find comps. Then use WebFetch to open each listing.", "Read, Grep")
    assert len(w) == 2, w
    w = m.agent_body_tool_warnings("x.md", "Use WebFetch to pull the OM.", "Read")
    assert len(w) == 1 and "webfetch" in w[0].lower(), w
    print("  PASS test_agent_body_lint_reports_every_missing_web_tool_and_webfetch")


def test_agent_body_lint_star_wildcard_grants_everything():
    m = _load_probe_module()
    assert m.agent_body_tool_warnings("x.md", "Use WebSearch. Use the Outlook search.", "*") == []
    assert m.agent_body_tool_warnings("x.md", "Use WebSearch.", "Read, *") == []
    print("  PASS test_agent_body_lint_star_wildcard_grants_everything")


def test_agent_body_lint_negation_is_word_bounded_and_adjacent():
    """'not' earlier in the sentence, or 'no' inside another word ('casino'), must not
    suppress a real capability claim; a prohibition directly before the verb must."""
    m = _load_probe_module()
    for body in ("If the rent roll is not attached, use WebSearch for comps.",
                 "For the casino use WebSearch."):
        assert len(m.agent_body_tool_warnings("x.md", body, "Read, Grep")) == 1, body
    for body in ("Never use WebSearch here.", "Do not use WebSearch.",
                 "Never use the Outlook search; work only from the pasted text.",
                 "Never call mcp__srv__send_mail."):
        assert m.agent_body_tool_warnings("x.md", body, "Read, Grep") == [], body
    print("  PASS test_agent_body_lint_negation_is_word_bounded_and_adjacent")


def test_agent_body_lint_outlook_needs_a_search_tool_not_any_outlook_tool():
    m = _load_probe_module()
    w = m.agent_body_tool_warnings(
        "x.md", "Use the Outlook search for broker mail.", "Read, mcp__srv__outlook_create_draft")
    assert len(w) == 1, w
    print("  PASS test_agent_body_lint_outlook_needs_a_search_tool_not_any_outlook_tool")



def test_agent_body_lint_round2_edges():
    m = _load_probe_module()
    w = m.agent_body_tool_warnings
    # repeated identical claim -> one warning (dedupe)
    assert len(w("x.md", "Use WebSearch for comps. Later, use WebSearch again.", "Read")) == 1
    # a prohibition on the bare Outlook MCP token is a prohibition, not a claim
    assert w("x.md", "Never call mcp__srv__outlook_email_search.", "Read") == []
    # conditionals without a comma must not look like prohibitions
    assert len(w("x.md", "If not found use WebSearch for comps.", "Read")) == 1
    assert len(w("x.md", "If no OM use WebFetch on the listing.", "Read")) == 1
    # curly apostrophes negate too
    assert w("x.md", "Don’t use WebSearch.", "Read") == []
    # a token glued to a double dash does not swallow the dash text
    assert w("x.md", "Search via mcp__srv__outlook_email_search--then summarize.",
             "Read, mcp__srv__outlook_email_search") == []
    # single-hyphen MCP tool names are still whole tokens
    assert w("x.md", "Call mcp__srv__notion-search.", "Read, mcp__srv__notion-search") == []
    assert len(w("x.md", "Call mcp__srv__notion-search.", "Read")) == 1
    print("  PASS test_agent_body_lint_round2_edges")



def test_agent_body_lint_more_prohibition_forms_and_explicit_opt_out():
    m = _load_probe_module()
    w = m.agent_body_tool_warnings
    for body in ("You must not use WebSearch.", "Do not ever use WebSearch.",
                 "Do NOT directly use WebSearch here.", "You shouldn’t use WebSearch.",
                 "It mustn't use WebFetch.", "We won't use the Outlook search.",
                 "Never ever use WebSearch.", "Please do not also use WebSearch."):
        assert w("x.md", body, "Read") == [], body
    # real claims that merely contain a negator elsewhere still warn
    for body in ("You must use WebSearch.", "Not only read the file but use WebSearch too.",
                 "We cannot proceed without comps, so use WebSearch.",
                 "Don't simply use WebSearch -- cross-check it.",
                 "Not just use WebSearch but also Read the filing."):
        assert len(w("x.md", body, "Read")) == 1, body
    # "do not just use A; also verify with B" still claims both tools
    assert len(w("x.md", "Do not just use WebSearch; also verify with WebFetch.", "Read")) == 2
    # explicit opt-out for a body the heuristic misreads
    marked = "<!-- agent-lint: ignore tools-body -->\nUse WebSearch when the caller grants it."
    assert w("x.md", marked, "Read") == []
    assert len(w("x.md", "Use WebSearch when the caller grants it.", "Read")) == 1
    # near-misses of the marker must NOT opt out
    assert len(w("x.md", "<!-- agent-lint: ignore tools -->\nUse WebSearch.", "Read")) == 1
    assert len(w("x.md", "<!-- agent-lint: allow tools-body -->\nUse WebSearch.", "Read")) == 1
    print("  PASS test_agent_body_lint_more_prohibition_forms_and_explicit_opt_out")



def main():
    assert os.path.isfile(REAL_CLAUDE_MD), "real CLAUDE.md not found: %s" % REAL_CLAUDE_MD
    test_dated_archive_dirs_pruned_from_skill_scan()
    test_archived_skill_no_longer_resolves_e2e()
    test_real_doctrine_valid()
    test_missing_command_fails()
    test_missing_section_fails()
    test_real_doctrine_skills_resolve()
    test_agent_and_workflow_references_resolve()
    test_resolution_tier_order_hermetic()
    test_legacy_deprecated_references_resolve()
    test_missing_skill_fails()
    test_missing_skill_section_fails()
    test_skill_section_case_insensitive()
    test_v21_headers_parse()
    test_size_budget_fail()
    test_dated_annotation_fails()
    test_tombstone_aging_warns()
    test_cross_file_duplication_fails()
    test_no_duplication_still_ok()
    test_backup_coverage_flags_untracked_dir()
    test_backup_coverage_absent_without_root_in_fixture_mode()
    test_declassification_residue_warns()
    test_declassification_residue_clean_when_scrubbed()
    test_declassification_residue_ignores_active_deals()
    test_declassification_residue_absent_without_root_in_fixture_mode()
    test_declassification_roster_flags_marker_near_term()
    test_declassification_roster_allows_bare_mention_without_marker()
    test_declassification_roster_ignores_marker_for_unrelated_active_deal()
    test_declassification_roster_absent_without_override_in_fixture_mode()
    test_confidential_leak_fails()
    test_terms_shape_failopen()
    test_leak_formatting_and_excerpt_withholding()
    test_guard_liveness_real_no_orphans()
    test_guard_liveness_fixture_orphan_and_override_excluded()
    test_guard_liveness_sees_write_dispatcher_post_hooks()
    test_guard_liveness_falls_back_to_tech_md()
    test_guard_liveness_pointer_line_does_not_replace_list()
    test_guard_liveness_partial_claude_line_unions_tech_md()
    test_guard_liveness_degraded_tech_md_warns()
    test_guard_liveness_fails_closed_without_any_list()
    test_quick_mode_clean_passes()
    test_quick_mode_size_budget_fails()
    test_quick_mode_bare_date_fails()
    test_quick_mode_clean_fixture_passes()
    test_memory_index_long_title_short_hook_no_warn()
    test_memory_index_long_hook_warns()
    test_memory_index_hookless_entry_no_warn()
    test_selfcheck_positive_and_negative_controls()
    test_selfcheck_detects_broken_matcher()
    test_no_active_deal_runs_selfcheck_and_passes()
    test_title_normalisation_folds_renderings()
    test_canonical_title_extracted_from_identity_line()
    test_scan_finds_signature_block_assertion()
    test_scan_ignores_principal_in_unrelated_prose()
    test_drift_detection_is_symmetric_and_quiet_when_aligned()
    test_drift_reports_every_conflicting_source_not_just_the_first()
    test_compound_role_states_title_in_the_tail()
    test_title_followed_by_employer_preposition()
    test_title_word_before_the_name_is_not_an_assertion()
    test_changelog_prose_documenting_a_title_fix_stays_quiet()
    test_exemption_is_line_scoped_not_file_scoped()
    test_exemption_covers_its_own_explanatory_comment()
    test_live_probe_wires_identity_sweep_and_is_non_fatal()
    test_worktree_baseref_head_is_clean()
    test_worktree_baseref_unset_warns()
    test_worktree_baseref_fresh_warns()
    test_worktree_baseref_non_dict_worktree_key_warns()
    test_live_probe_reports_worktree_baseref_ok()
    test_stage_sync_quiet_when_all_four_carry_all_five()
    test_stage_sync_flags_the_historical_three_of_five_gap()
    test_stage_sync_catches_hyphen_substituted_for_em_dash()
    test_stage_sync_reports_every_bad_site_not_just_the_first()
    test_stage_sync_accepts_backticked_inclusion_form()
    test_extract_skill_own_version_prefers_h1_over_description()
    test_extract_skill_own_version_falls_back_to_description_without_h1()
    test_extract_skill_own_version_none_when_neither_present()
    test_extract_changelog_top_version_reads_newest_first_ordering()
    test_extract_changelog_top_version_reads_oldest_first_ordering()
    test_extract_changelog_top_version_ignores_midsentence_cross_reference()
    test_extract_changelog_top_version_numeric_not_lexicographic()
    test_extract_changelog_top_version_none_without_section()
    test_skill_version_changelog_drift_flags_real_mismatch()
    test_skill_version_changelog_drift_quiet_when_aligned()
    test_skill_version_changelog_drift_quiet_when_no_changelog_section()
    test_live_probe_wires_skill_version_changelog_drift_check()
    test_agent_body_tool_mismatch_flags_outlook_without_tool()
    test_agent_body_tool_mismatch_quiet_when_tool_granted()
    test_agent_body_tool_mismatch_flags_web_tools_not_granted()
    test_agent_body_tool_mismatch_flags_named_mcp_tool_not_granted()
    test_agent_body_tool_mismatch_quiet_when_tools_inherited_or_negated()
    test_check_agent_definitions_reports_mismatch_as_warning_not_failure()
    test_agent_body_lint_reports_every_missing_web_tool_and_webfetch()
    test_agent_body_lint_star_wildcard_grants_everything()
    test_agent_body_lint_negation_is_word_bounded_and_adjacent()
    test_agent_body_lint_outlook_needs_a_search_tool_not_any_outlook_tool()
    test_agent_body_lint_round2_edges()
    test_agent_body_lint_more_prohibition_forms_and_explicit_opt_out()
    if LIVE_INPUT_SKIPS:
        # Reached only if every assertion above passed (any failure raised first), so
        # this sentinel can never mask a regression -- it names each live check this
        # environment could not make, and why.
        print("CANNOT RUN: %d live check(s) need machine-local inputs absent here; every "
              "other assertion passed. %s" % (len(LIVE_INPUT_SKIPS), "; ".join(
                  "%s (%s)" % cr for cr in LIVE_INPUT_SKIPS)))
        sys.exit(1)
    print("ALL DOCTRINE-PROBE TESTS PASS")


if __name__ == "__main__":
    main()
