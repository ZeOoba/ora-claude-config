"""Tests for ora-autonomy-gate.py Gate 2d: merging a PR on the website repo needs an approval.

Run: python test-ora-autonomy-gate-website-publish.py
Stdlib only. ASCII-only. Shared helpers: hooks/tests/_autonomy_gate_testlib.py.

`gh pr merge` on ZeOoba/Website publishes oxfordra.net and reached exit 0 (audit 2026-12-21).
Decisions are checked in-process (fast); the hook process (exit code, cwd, token use) once per path.
"""
import os
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _autonomy_gate_testlib import *  # noqa: E402,F401,F403

GATE = _load_hook_module()
TMP = tempfile.mkdtemp(prefix="oag-publish-")


def repo(name, remote):
    d = os.path.join(TMP, name)
    os.makedirs(d)
    for args in (["init", "-q"], ["remote", "add", "origin", remote]):
        subprocess.run(["git", "-C", d] + args, check=True, capture_output=True)
    return d.replace("\\", "/")


# No folder name carries a site marker: the git remote decides.
SITE = repo("site-a", "https://github.com/ZeOoba/Website.git")
SSH_SITE = repo("site-b", "git@github.com:zeooba/website.git")
SPACED = repo("site c", "https://github.com/ZeOoba/Website")
OTHER = repo("other", "https://github.com/ZeOoba/ora-pm.git")
LOOKALIKE = repo("alike", "https://github.com/ZeOoba/Website-tools.git")
SUB = SITE + "/src"
os.makedirs(SUB)
MSYS_SITE = "/tmp/" + os.path.relpath(SITE, tempfile.gettempdir()).replace("\\", "/")
DRIVE_SITE = "/" + SITE[0].lower() + SITE[2:]
API = "https://api.github.com/repos/ZeOoba/Website/pulls/12/merge"

GQL = "gh api graphql -f query='mutation{%s(input:{x:1}){clientMutationId}}'"
GATED = [
    # Each of these fails if one piece of the check is taken out (round 3 test review).
    (SITE, "gh pr merge 12 --squash && gh pr view 3 -R ZeOoba/ora-pm"),
    (SITE, "gh pr merge 12; gh pr list --repo ZeOoba/ora-pm"),
    (SITE, "gh pr merge 12 --squash\ngh pr view 3 -R ZeOoba/ora-pm"),
    (SITE, "gh pr merge 12 --squash || gh pr view 3 -R ZeOoba/ora-pm"),
    (OTHER, "gh pr merge 5 -R ZeOoba/ora-pm; gh pr merge 12 -R ZeOoba/Website"),
    (SITE, "grep -n footer notes.md | head -5; gh pr merge 12 --squash"),
    (SITE, "grep -n footer notes.md | head -5 && gh pr merge 12 --squash"),
    (OTHER, "gh pr merge 5 -R ZeOoba/ora-pm; " * 60 + "gh pr merge 12 -R ZeOoba/Website"),
    (SITE, "gh pr merge -r fix/footer"),
    (OTHER, "gh pr --repo ZeOoba/Website --squash merge 12"),
    (OTHER, "gh pr merge 12 -R ZeOoba/Website -R ZeOoba/ora-pm"),
    (OTHER, "gh pr merge 12 -R ZeOoba/Website.git"),
    (OTHER, "gh pr merge 12 \\\n  -R ZeOoba/Website"),
    (OTHER, "cd $HOME/website-canonical && gh pr merge 12"),
    ("C:/x/website-canonical/gone", "gh pr merge 12"),
    (OTHER, 'git -C "%s" status; gh pr merge 12' % SPACED),
    (OTHER, "python x.py --cwd '%s' -- gh pr merge 12" % SPACED),
    (OTHER, GQL % "enqueuePullRequest"),
    (OTHER, GQL % "mergeBranch"),
    (OTHER, "gh pr merge 12 -R GitHub.com/ZeOoba/Website"),
    (OTHER, "gh pr merge 12 -R HTTPS://GitHub.com/ZeOoba/Website"),
    # "$(...)" in a message runs, so it is not blanked.
    (SITE, 'gh pr merge 5 --body "one\n$(gh pr merge 12)" -R ZeOoba/ora-pm'),
    (OTHER, "gh pr merge 12; echo " + " ".join("no/f%d" % i for i in range(401))),
    (SITE, "gh pr merge 12 --squash"),
    (SITE, "gh pr merge"),
    (SUB, "gh pr merge 12"),
    (SSH_SITE, "gh pr merge --auto --merge"),
    (SITE, "gh.exe pr merge 12"),
    (SITE, '& "C:/Program Files/GitHub CLI/gh.exe" pr merge 12'),
    (SITE, "GH PR MERGE 12"),
    (SITE, "gh  pr \\\n  merge 12"),
    (SITE, "gh pr `\n merge 12"),
    # Wordings that got past the parser this replaced (merge gate round 2).
    (SITE, "cat > m.txt <<'EOF'\nDon't show it\nEOF\ngh pr comment 12 --body 'Merging PR #12 now' "
           "&& gh pr merge 12 --squash"),
    (SITE, "Start-Process gh -ArgumentList @('pr','merge','12') -Wait"),
    (SITE, "Start-Process gh -ArgumentList 'pr merge 12'"),
    (SITE, "& gh @('pr','merge','12')"),
    (SITE, "python - <<'EOF'\nimport subprocess\nsubprocess.run(['gh', 'pr', 'merge', '12'])\nEOF"),
    (OTHER, "python -c \"import subprocess; subprocess.run('gh pr merge 12', shell=True, cwd=r'%s')\"" % SITE),
    (OTHER, "node -e \"execSync('gh pr merge 12',{cwd:'%s'})\"" % SITE),
    (SITE, 'bash -c "gh pr merge 12"'),
    (SITE, "x=$(gh pr merge 12)"),
    (SITE, "timeout 60 gh pr merge 12 2>&1 | tail -3"),
    (SITE, "(cd /tmp && ls); gh pr merge 12"),
    (SITE, "$r = gh pr merge 12"),
    # The repo is named.
    (OTHER, "gh pr merge 12 -R ZeOoba/Website"),
    (OTHER, "gh pr merge 12 -RZeOoba/Website"),
    (OTHER, "gh pr merge 12 --repo=zeooba/website"),
    (OTHER, 'gh pr merge 12 --repo "ZeOoba/Website"'),
    (OTHER, "gh -R ZeOoba/Website pr merge 12"),
    (OTHER, "gh pr -R ZeOoba/Website merge 12"),
    (OTHER, "gh pr merge 12 -R github.com/ZeOoba/Website"),
    (OTHER, "gh pr merge https://github.com/ZeOoba/Website/pull/12 --squash"),
    (OTHER, "gh pr merge --squash https://github.com/ZeOoba/Website/pull/12"),
    (OTHER, "REPO=ZeOoba/Website; gh pr merge 12 -R $REPO"),
    (OTHER, "GH_REPO=ZeOoba/Website gh pr merge 12"),
    (OTHER, "$env:GH_REPO = 'ZeOoba/Website'; gh pr merge 12"),
    (None, "gh pr merge 12 -R ZeOoba/Website"),
    (SITE, "gh pr merge 12 -R $REPO"),
    # The folder is named.
    (OTHER, "cd %s && gh pr merge 12" % SITE),
    (OTHER, "cd %s && gh pr merge 12" % MSYS_SITE),
    (OTHER, "cd %s && gh pr merge 12" % DRIVE_SITE),
    (OTHER, 'cd "%s" && gh pr merge 12' % SPACED),
    (OTHER, "cd %s && gh pr merge 12" % SITE.replace("/", "\\")),
    (OTHER, "D=%s; cd $D && gh pr merge 12" % SITE),
    (OTHER, "cd ../site-a && gh pr merge 12"),
    (OTHER, "cd .. && cd site-a && gh pr merge 12"),
    (TMP, "cd site-a && gh pr merge 12"),
    (TMP, "cd 'site c'; gh pr merge 12"),
    (OTHER, "Set-Location -Path '%s'; gh pr merge 12" % SPACED),
    (OTHER, "cd ~/website-canonical && gh pr merge 12"),
    # Another repo named elsewhere does not speak for this merge.
    (SITE, "gh pr view 3 -R ZeOoba/ora-pm; gh pr merge 12"),
    (SITE, 'gh pr merge 12 --body "mirrors https://github.com/ZeOoba/ora-pm/pull/5"'),
    (SITE, 'gh pr merge 12 --body "see -R ZeOoba/ora-pm"'),
    (SITE, "gh pr merge 5 -R ZeOoba/ora-pm; gh pr merge 12"),
    (SITE, 'gh pr merge 12 --body "undo the --disable-auto from before"'),
    (SITE, "gh pr merge 12 # not --disable-auto"),
    (SITE, 'gh pr merge 5 --body "$(gh pr merge 12)" -R ZeOoba/ora-pm'),
    (OTHER, "gh pr merge 12 -R ZeOoba/ora-pm -R ZeOoba/Website"),
    # GitHub's API.
    (OTHER, "REPO=ZeOoba/Website; gh api -X PUT repos/$REPO/pulls/12/merge"),
    (OTHER, "gh api -X PUT repos/ZeOoba/Website/pulls/12/merge"),
    (OTHER, "gh api repos/ZeOoba/Website/pulls/12/merge --method=PUT"),
    (OTHER, "gh api -XPUT /repos/zeooba/website/pulls/12/merge"),
    (SITE, "gh api --method PUT repos/{owner}/{repo}/pulls/12/merge"),
    (SITE, "gh api -X PUT repos/:owner/:repo/pulls/12/merge"),
    (OTHER, "gh api repos/ZeOoba/Website/merges -f base=main -f head=x"),
    (OTHER, "curl -X PUT " + API),
    (None, "Invoke-RestMethod -Method Put -Uri " + API),
    (OTHER, "gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:\"x\"}){clientMutationId}}'"),
    (OTHER, "gh api graphql -f query='mutation{enablePullRequestAutoMerge(input:{pullRequestId:\"x\"}){clientMutationId}}'"),
]
ALLOWED = [
    (OTHER, "node -e \"mergePullRequest(12)\""),
    (SITE, "gh pr merge 5 --squash \\\n  -R ZeOoba/ora-pm"),
    (SITE, "my-gh pr merge 12"),
    # A message of several lines, or with a price in it, does not hide the repo after it.
    (SITE, 'gh pr merge 5 --squash --subject "x" --body "one\ntwo; three" --repo ZeOoba/ora-pm'),
    (SITE, "gh pr merge 5 --body 'one\ntwo' -R ZeOoba/ora-pm"),
    (SITE, 'gh pr merge 5 --body "saves $5, don\'t worry" -R ZeOoba/ora-pm'),
    (SITE, 'gh pr merge 5 --body "$(cat <<\'EOF\'\nIt\'s done; see #4\nEOF\n)" -R ZeOoba/ora-pm'),
    (SITE, "gh pr merge-status 12"),
    (OTHER, "gh pr merge 12 --squash"),
    (LOOKALIKE, "gh pr merge 12"),
    (OTHER, "gh pr merge 12 -R ZeOoba/Website-tools"),
    (TMP, "gh pr merge 12"),
    (None, "gh pr merge 12"),
    ("C:/no/such/folder", "gh pr merge 12"),
    (SITE, "gh pr merge 5 -R ZeOoba/ora-pm --squash"),
    (SITE, "gh pr merge 5 --repo=ZeOoba/ora-pm"),
    (SITE, "gh -R ZeOoba/ora-pm pr merge 5"),
    (SITE, "gh pr merge https://github.com/ZeOoba/ora-pm/pull/5 --squash"),
    (SITE, "gh api -X PUT repos/ZeOoba/ora-pm/pulls/5/merge"),
    (SITE, "gh pr merge 12 --disable-auto"),
    (SITE, "gh pr merge --help"),
    (SITE, "gh pr merge 12 --help"),
    # Its own message does not hide the repo it names (review 2026-12-22).
    (SITE, 'gh pr merge 5 --squash --subject "it\'s done" -R ZeOoba/ora-pm'),
    (SITE, 'gh pr merge 5 --subject "Fix a; fix b & c" --body \'x | y\' -R ZeOoba/ora-pm'),
    (SITE, "gh api repos/ZeOoba/Website/pulls/12/merge"),          # GET: was it merged?
    (SITE, "gh api repos/ZeOoba/Website/pulls/12 --jq .merged"),
    (SITE, "gh pr view 12 --json mergeable,mergeStateStatus"),
    (SITE, "gh pr create --title 'fix footer' --body 'ready to merge'"),
    (SITE, "gh pr checks 12 && gh pr diff 12"),
    (SITE, "grep -rn mergePullRequest scripts"),
    # Round 2's false blocks, gone with the push and edit rules (GitHub refuses an unchecked push).
    (SITE, 'git push -u origin "$(git branch --show-current)"'),
    (SITE, "B=fix/new; git checkout -b $B && git push -u origin $B"),
    (SITE, "git push origin main"),
    (SITE, "git merge origin/main && git log --oneline -3"),
    (SITE, "git commit -m 'merge the PR notes, closes #12'"),
    (SITE, "ls && npm test"),
]


def test_decisions():
    for cwd, cmd in GATED:
        got = GATE._site_merges(cmd, cwd)
        assert got and not any("unreadable" in g for g in got), (cwd, cmd, got)
    for cwd, cmd in ALLOWED:
        assert not GATE._site_merges(cmd, cwd), (cwd, cmd, GATE._site_merges(cmd, cwd))
    print("PASS test_decisions (%d gated, %d allowed)" % (len(GATED), len(ALLOWED)))


def fresh_sessions_dir():                         # under TMP, so it is removed with it
    return tempfile.mkdtemp(prefix="sess-", dir=TMP)


def run(cmd, cwd=SITE, sessions=None, tool="Bash", own=None):
    p = {"tool_name": tool, "tool_input": dict({"command": cmd}, **({"cwd": own} if own else {})), "cwd": cwd}
    return run_hook(p, sessions_dir=sessions or fresh_sessions_dir())


def test_reads_of_site_files_still_pass():
    for cmd in ("grep -rn 'git restore' C:/Users/Owner/website-canonical",
                "git -C C:/Users/Owner/website-canonical clean -nd"):
        assert run(cmd, OTHER)[0] == 0, cmd
    print("PASS test_reads_of_site_files_still_pass")


def test_every_shell_tool_is_gated():
    cmd = "gh pr merge 12 --squash"
    for tool in ("Bash", "PowerShell", "mcp__local_Windows-MCP__PowerShell",
                 "mcp__Desktop_Commander__start_process", "mcp__terminal__run_in_terminal"):
        for cwd, expected in ((SITE, 2), (OTHER, 0)):
            assert run(cmd, cwd, tool=tool)[0] == expected, (tool, cwd)
    p = {"tool_name": "mcp__Desktop_Commander__interact_with_process", "cwd": SITE,
         "tool_input": {"pid": 1, "input": cmd}}
    assert run_hook(p)[0] == 2
    # The terminal panel names the folder its tab opens in; that one decides.
    for own, session, expected in ((SITE, OTHER, 2), (OTHER, SITE, 0)):
        assert run(cmd, session, tool="mcp__terminal__run_in_terminal", own=own)[0] == expected
    print("PASS test_every_shell_tool_is_gated")


def test_one_approval_covers_one_merge():
    rc, _, err = run("gh pr merge 12 --squash")
    assert rc == 2 and "allow-website-deploy" in err and "-R owner/repo" in err, (rc, err)
    w = fresh_sessions_dir()
    mint(w, "allow-website-write", "website-write")
    assert run("gh pr merge 12", sessions=w)[0] == 2, "a write approval must not merge"
    s = fresh_sessions_dir()
    mint(s, "allow-website-deploy", "website-deploy")
    # Refused whatever the approval, and without using it up.
    for cmd in ("gh pr merge 12; gh pr merge 13",
                "gh pr merge 12 -R ZeOoba/Website; gh pr merge 13 -R ZeOoba/Website",
                "gh pr merge 5 -R ZeOoba/ora-pm; for n in 12 13; do gh pr merge $n -R ZeOoba/Website; done",
                # A merge that does not name one PR by number could merge several.
                "for n in 12 13; do gh pr merge $n; done",
                'for n in 2 3; do gh pr merge 1"$n"; done',
                'for n in 2 3; do gh pr merge "1"$n --squash; done',
                "for n in 2 3; do gh pr merge '1'${n}; done",
                "gh pr merge 12 --body \"$(cat <<'EOF'\nhi\nEOF\n)\" && git push origin main",
                # Between two messages, and inside one, a command still runs.
                "gh pr merge 12 --body \"$(cat <<'EOF'\nhi\nEOF\ngit push origin main\ncat <<'EOF'\nx\nEOF\n)\"",
                'gh pr merge 12 --body "$(git push origin main)"',
                'bash -c "gh pr merge 12 --body "a\ngit push origin main" "',      # the inner quote closes the outer
                'gh pr merge 12 --body "one\n$(git push origin main)"',
                "12,13 | ForEach-Object { gh pr merge $_ }",
                "12,13 | % { gh pr merge $_ --squash }",
                "for ($i=12; $i -le 13; $i++) { gh pr merge --squash $i }",
                "python - <<'EOF'\nimport subprocess\nfor n in ('12','13'):\n"
                "    subprocess.run(['gh','pr','merge',n,'--squash'])\nEOF",
                "python -c \"import os; [os.system(f'gh pr merge {n}') for n in (12, 13)]\"",
                "m() { gh pr merge $1; }; m 12; m 13",
                "for b in a b; do git switch $b; gh pr merge --squash; done",
                "gh pr merge $(cat n.txt)",
                "gh pr merge --subject 12 $n",
                "gh api -X PUT repos/ZeOoba/Website/pulls/$n/merge",
                "gh api repos/ZeOoba/Website/merges -f base=main -f head=x",
                "gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:\"x\"}){clientMutationId}}'",
                "cat prs.txt | xargs -n1 gh pr merge",
                "gh pr merge 12 && netlify deploy --prod",
                "git commit -m x && gh pr merge 12",
                "git push && gh pr merge 12",
                "cd C:/Users/Owner/website-canonical && gh pr merge 12 > C:/tmp/o.txt"):
        assert run(cmd, sessions=s)[0] == 2, cmd
    assert run("gh pr merge 12 --subject 'wait for checks'", sessions=s)[0] == 0, "approval still unused"
    assert run("gh pr merge 13", sessions=s)[0] == 2, "one approval, one merge"
    # Every ordinary way to write one merge works with an approval.
    for cmd in ("gh pr merge 12 --squash --subject 'Fix git hook on commit'",
                'gh pr merge 12 --squash --body "Line one\nThe git hook runs on push now"',
                "gh pr merge 12 --squash --body \"$(cat <<'EOF'\nThe git hook now runs on commit\nEOF\n)\"",
                'gh pr merge --subject "Fix footer" --body "One\ntwo" --squash 12',
                "gh pr merge '12' --squash",
                'gh pr merge "12" 2>&1', 'bash -c "gh pr merge 12" 2>&1', 'gh pr merge "12" $FLAGS',
                'gh pr merge "https://github.com/ZeOoba/Website/pull/12" 2>&1 | tail -3',
                "gh pr merge -R ZeOoba/Website 12 --squash", 'gh pr merge -t "x" -b "y" 12',
                "gh pr merge --body-file b.md -A a@b.c 12", "gh pr merge -F b.md --author-email a@b.c 12",
                "gh pr merge --squash --match-head-commit $H 12 -R ZeOoba/Website 2>&1 | tail -2",
                "gh pr merge https://github.com/ZeOoba/Website/pull/12 --squash",
                "Start-Process gh -ArgumentList @('pr','merge','12') -Wait",
                "for i in 1 2 3; do gh pr checks 12 && break; sleep 5; done; gh pr merge 12",
                "gh api -X PUT repos/ZeOoba/Website/pulls/12/merge"):
        mint(s, "allow-website-deploy", "website-deploy")
        rc, _, err = run(cmd, sessions=s)
        assert rc == 0, (cmd, err)
    # A refusal says what to do when the words are only quoted.
    assert "only" in run("git commit -m 'docs: gh pr merge needs approval'")[2]
    print("PASS test_one_approval_covers_one_merge")


def test_a_crash_or_a_silent_git_still_gates():
    saved = GATE._SITE_REPO_RE, GATE._git_remotes
    try:
        GATE._SITE_REPO_RE = None
        assert GATE._site_merges("gh pr merge 1", OTHER)
        assert not GATE._site_merges("ls", OTHER)
        GATE._SITE_REPO_RE = saved[0]
        GATE._git_remotes = lambda d: None          # git timed out: unknown, so gated
        assert GATE._site_merges("gh pr merge 1", OTHER)
    finally:
        GATE._SITE_REPO_RE, GATE._git_remotes = saved
    print("PASS test_a_crash_or_a_silent_git_still_gates")


def test_a_git_that_fails_or_hangs_still_gates():
    """Review 2026-12-22: a git error read as "no repo", and a hung child of git.exe (the Git for
    Windows launcher starts one) held the hook far past its time limit."""
    real = GATE.subprocess.Popen
    child = "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import time; time.sleep(16)'])"
    for label, code, gated in (
            ("access denied", "import sys; sys.stderr.write('fatal: unable to access: Permission denied'); sys.exit(128)", True),
            ("no output from a repo", "pass", True),
            ("a hung child", child, True),
            ("not a repo", "import sys; sys.stderr.write('fatal: not a git repository (or any parent)'); sys.exit(128)", False)):
        GATE.subprocess.Popen = lambda args, *a, **k: real([sys.executable, "-c", code] + list(args[1:]), *a, **k)
        start = time.time()
        try:
            got = GATE._site_merges("gh pr merge 1", OTHER)
        finally:
            GATE.subprocess.Popen = real
        assert bool(got) == gated, (label, got)
        assert time.time() - start < 11, (label, time.time() - start)
    print("PASS test_a_git_that_fails_or_hangs_still_gates")


def test_a_git_variable_in_the_environment_does_not_hide_the_repo():
    os.environ["GIT_DIR"] = OTHER + "/.git"
    try:
        assert GATE._site_merges("gh pr merge 1", SITE)
    finally:
        del os.environ["GIT_DIR"]
    print("PASS test_a_git_variable_in_the_environment_does_not_hide_the_repo")


def test_an_unknown_repo_asks_for_its_name_and_keeps_the_approval():
    """Review 2026-12-22: a merge elsewhere spent the website approval when git did not answer, and
    the message offered an approval that could not help."""
    broken = repo("broken", "https://github.com/ZeOoba/ora-pm.git")
    with open(broken + "/.git/config", "w") as f:
        f.write("[core\n")
    many = "ls %s; gh pr merge 12" % " ".join("%s/d%d" % (OTHER, i) for i in range(14))
    for i in range(14):
        os.makedirs("%s/d%d" % (OTHER, i))
    s = fresh_sessions_dir()
    mint(s, "allow-website-deploy", "website-deploy")
    for cwd, cmd, wanted in ((broken, "gh pr merge 12", "-R owner/repo"), (OTHER, many, "-R owner/repo"),
                             (OTHER, GQL % "mergePullRequest", "gh pr merge <number> -R owner/repo"),
                             (SITE, "gh pr merge 12; gh pr merge 13", "gh pr merge <number>")):
        rc, _, err = run(cmd, cwd=cwd, sessions=s)
        assert rc == 2 and wanted in err, (cmd, err)
        assert "override token" not in err, ("no approval helps here", cmd, err)
    assert "Website" not in run(GQL % "mergePullRequest", cwd=OTHER, sessions=s)[2].split("\n")[0]
    assert run("gh pr merge 12 -R ZeOoba/ora-pm", cwd=broken, sessions=s)[0] == 0
    # The advice for a REST merge works too.
    rest = "gh api -X PUT repos/%s/pulls/5/merge"
    rc, _, err = run(rest % "{owner}/{repo}", cwd=broken, sessions=s)
    assert rc == 2 and "API path" in err, err
    assert run(rest % "ZeOoba/ora-pm", cwd=broken, sessions=s)[0] == 0
    # The website folder is known even beside many others.
    assert run(many, cwd=SITE, sessions=s)[0] == 0, "the approval was still unused"
    rc, _, err = run("gh pr merge 12 -R ZeOoba/Website", cwd=broken, sessions=s)
    assert rc == 2 and "override token" in err, err
    print("PASS test_an_unknown_repo_asks_for_its_name_and_keeps_the_approval")


def test_a_search_does_not_use_up_the_approval():
    s = fresh_sessions_dir()
    mint(s, "allow-website-deploy", "website-deploy")
    for cmd in ("grep -rn 'gh pr merge' docs", "grep -rn 'gh pr merge' docs 2>/dev/null | head -5",
                "Select-String -Pattern 'gh pr merge' -Path notes.md"):
        assert run(cmd, sessions=s)[0] == 0, cmd
    assert run("gh pr merge 12", sessions=s)[0] == 0, "the approval was still unused"
    # Only a plain search is let through: anything that could run the words stays gated.
    for cmd in ("grep x notes; gh pr merge 12", "grep x notes && gh pr merge 12", "grep x notes\ngh pr merge 12",
                "grep x $(gh pr merge 12)", "grep x `gh pr merge 12`", "grep x <(gh pr merge 12)",
                "grep -h 'gh pr merge' notes | bash", "grep x notes | xargs gh pr merge", "grep x & gh pr merge 12",
                "grep -h 'gh pr merge 12' notes > run.sh", "Select-String x (gh pr merge 12)",
                "grepx 'gh pr merge 12'"):
        assert run(cmd)[0] == 2, cmd
    print("PASS test_a_search_does_not_use_up_the_approval")


def test_cost_is_bounded():
    calls, saved = [], GATE._git_remotes
    GATE._git_remotes = lambda d: calls.append(d) or ""
    try:
        for i in range(60):
            os.makedirs(os.path.join(TMP, "many", str(i)))
        many = " ".join("%s/many/%d" % (TMP.replace("\\", "/"), i) for i in range(60))
        got = GATE._site_merges("ls %s; gh pr merge 1" % many, OTHER)
        assert len(calls) <= GATE._MAX_FOLDERS and got, (len(calls), "too many folders to check is a gate")
        del calls[:]
        assert not GATE._site_merges("ls %s" % many, SITE) and not calls, "no merge, no git"
        for shape in ("gh pr merge 12" + " --body \"$(cat <<'E'\n" * 4 + "\n" * 16000,
                      "gh pr merge 12" + " --body \"$(cat <<'E'\n" * 1000 + "\n" * 16000,
                      "gh -a " * 11000, "gh pr -R " * 7000, "gh pr -a -b " * 5000, "gh " * 21000,
                      "gh pr merge " * 5000, "cd a " * 13000, "a/b " * 16000, '"' * 64000, "'\"" * 32000,
                      "\\\n" * 32000, "gh" + " " * 64000, "gh pr" + "\\" * 64000, "gh pr merge" + " -a" * 21000,
                      "gh pr merge --body \"$(cat <<'E'\n" * 2000, " -b '" * 12001,
                      "repos/a/b/pulls/1/" * 3500, "x" * 64000, "for " * 16000, "git " * 16000):
            start = time.process_time()
            GATE._site_merges(shape + " gh pr merge 1", OTHER)
            GATE._not_alone(shape)
            spent = time.process_time() - start
            assert spent < 3, "%.1fs on %r..." % (spent, shape[:12])
    finally:
        GATE._git_remotes = saved
    print("PASS test_cost_is_bounded")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    try:
        for t in tests:
            t()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("ALL WEBSITE-PUBLISH GATE TESTS PASS (%d)" % len(tests))
