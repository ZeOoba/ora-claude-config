"""Tests for ora-autonomy-gate.py -- Gate 2b's write verbs and Gate 2d (website merge/push).

Run: python test-ora-autonomy-gate-website-publish.py
Stdlib only. ASCII-only. Shared helpers: hooks/tests/_autonomy_gate_testlib.py.

Audit 2026-12-21: `sed -i`, `perl -i`, `git restore` and a script heredoc on a site file reached
exit 0, and so did `gh pr merge` / `git push origin main` on the website repo, whose main branch
Netlify publishes. Decisions are checked in-process (fast); the wiring through a real hook
process (exit code, cwd, token use) is checked once per path.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _autonomy_gate_testlib import *  # noqa: E402,F401,F403

GATE = _load_hook_module()
TMP = tempfile.mkdtemp(prefix="oag-publish-")


def repo(name, remote, branch):
    d = os.path.join(TMP, name)
    os.makedirs(d)
    for args in (["init", "-q"], ["symbolic-ref", "HEAD", "refs/heads/" + branch],
                 ["remote", "add", "origin", remote]):
        subprocess.run(["git", "-C", d] + args, check=True, capture_output=True)
    return d.replace("\\", "/")


# Neither folder name carries a site marker: the git remote decides.
SITE_MAIN = repo("site-a", "https://github.com/ZeOoba/Website.git", "main")
SITE_BRANCH = repo("site-b", "git@github.com:ZeOoba/Website.git", "fix/footer")
OTHER = repo("other", "https://github.com/ZeOoba/ora-pm.git", "main")
for d in (SITE_MAIN, SITE_BRANCH):         # one commit, a file, a folder and a second branch
    os.makedirs(os.path.join(d, "src"))
    for f in ("index.html", "src/a.js"):
        open(os.path.join(d, f), "w").close()
    for args in (["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                 ["branch", "fix/other"]):
        subprocess.run(["git", "-C", d] + args, check=True, capture_output=True)
SPACED = repo("site c", "https://github.com/ZeOoba/Website.git", "main")

PUBLISHES = [
    (SITE_MAIN, "gh pr merge 12 --squash"),
    (SITE_BRANCH, "gh pr merge --auto --merge"),
    (SITE_MAIN, "gh.exe pr merge 12"),
    (SITE_MAIN, 'bash -c "gh pr merge 12"'),
    (SITE_MAIN, "(cd /tmp && ls); gh pr merge 12"),
    (OTHER, "cd %s && gh pr merge 12" % SITE_MAIN),
    (OTHER, "gh pr merge 12 -R ZeOoba/Website"),
    (OTHER, "gh pr merge 12 --repo=zeooba/website"),
    (OTHER, "gh -R ZeOoba/Website pr merge 12"),
    (OTHER, "gh pr merge https://github.com/ZeOoba/Website/pull/12 --squash"),
    (OTHER, "REPO=ZeOoba/Website; gh pr merge 12 -R $REPO"),
    (OTHER, "gh api -X PUT repos/ZeOoba/Website/pulls/12/merge"),
    (OTHER, "gh api repos/ZeOoba/Website/merges -f base=main -f head=x"),
    (SITE_MAIN, "gh api --method PUT repos/{owner}/{repo}/pulls/12/merge"),
    (OTHER, "curl -X PUT https://api.github.com/repos/ZeOoba/Website/pulls/12/merge"),
    (OTHER, "gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:\"x\"})"
            "{clientMutationId}}'"),
    (SITE_BRANCH, "git push origin main"),
    (SITE_BRANCH, "git push origin HEAD:main"),
    (SITE_BRANCH, "git push origin +fix/footer:refs/heads/main"),
    (SITE_BRANCH, "git push --force origin 'main'"),
    (SITE_BRANCH, "git push origin $BRANCH"),
    (SITE_BRANCH, "git push --all"),
    (SITE_MAIN, "git push"),
    (SITE_MAIN, "git push origin HEAD 2>&1 | tail -3"),
    (OTHER, "git -C %s push" % SITE_MAIN),
    (OTHER, "git -c user.name=x -C %s push origin main" % SITE_BRANCH),
    (OTHER, "git push https://github.com/ZeOoba/Website.git HEAD:main"),
    # Review 2026-12-21: the branch, the folder or the repo is set by an earlier step.
    (OTHER, "cd %s && git checkout main && git merge x && git push" % SITE_BRANCH),
    (SITE_BRANCH, "git switch main && git merge --ff-only fix/footer && git push origin HEAD"),
    (SITE_BRANCH, "git checkout -q main 2>/dev/null; git push"),
    (SITE_BRANCH, "git checkout $B && git push"),
    (OTHER, "gh repo sync ZeOoba/Website -b main"),
    (OTHER, "GH_REPO=ZeOoba/Website gh pr merge 12"),
    (OTHER, "export GH_REPO=ZeOoba/Website; gh pr merge 12"),
    (OTHER, "$env:GH_REPO = 'ZeOoba/Website'; gh pr merge 12"),
    (OTHER, "Set-Location -Path %s; gh pr merge 12" % SITE_MAIN),
    (OTHER, "Set-Location -LiteralPath '%s'; gh pr merge 12" % SITE_MAIN),
    (OTHER, "Push-Location %s; gh pr merge 12" % SITE_MAIN),
    (OTHER, "cd -- %s && gh pr merge 12" % SITE_MAIN),
    (OTHER, "Invoke-RestMethod -Method Put -Uri https://api.github.com/repos/ZeOoba/Website/pulls/12/merge"),
    (TMP, "Invoke-RestMethod -Method Put -Uri https://api.github.com/repos/ZeOoba/Website/pulls/12/merge"),
    (OTHER, "git clone https://github.com/ZeOoba/Website.git site && cd site && git push origin main"),
    (OTHER, 'git -C "%s" push origin main' % SPACED),
    (OTHER, 'cd "%s" && git push' % SPACED),
    (OTHER, "(cd %s && git push)" % SITE_MAIN),
    (SITE_MAIN, "(cd %s && ls) && git push" % OTHER),
    (SITE_MAIN, "for n in 12 13; do gh pr merge $n --squash; done"),
    (SITE_MAIN, "if gh pr checks 12; then gh pr merge 12; fi"),
    (SITE_MAIN, "timeout 60 gh pr merge 12"),
    (SITE_MAIN, "cmd /c gh pr merge 12"),
    (SITE_MAIN, 'powershell -Command "gh pr merge 12"'),
    (SITE_MAIN, 'eval "gh pr merge 12"'),
    (SITE_MAIN, 'echo "gh pr merge 12" | bash'),
    (SITE_MAIN, 'OUT="$(gh pr merge 12 2>&1)"; echo "$OUT"'),
    (SITE_MAIN, "x=$(gh pr merge 12)"),
    (SITE_MAIN, "python - <<'EOF'\nimport os\nos.system('gh pr merge 12')\nEOF"),
    (SITE_MAIN, "git commit -m \"it's done\" && git push"),
    (SITE_MAIN, "# don't wait\ngh pr merge 12\necho 'done'"),
    (None, "gh pr merge 12 -R ZeOoba/Website"),
    # Second review 2026-12-21: any unknown word may run what follows it.
    (SITE_MAIN, "$out = git push origin main 2>&1"),
    (SITE_MAIN, "$r = gh pr merge 12 --squash"),
    (SITE_MAIN, "try { gh pr merge 12 --squash } catch { $_ }"),
    (SITE_MAIN, "1,2 | ForEach-Object { gh pr merge $_ --squash }"),
    (SITE_MAIN, "if ($?) {git push origin main}"),
    (SITE_MAIN, "eval gh pr merge 12"),
    (SITE_MAIN, "retry 3 git push origin main"),
    (SITE_MAIN, "some-new-tool --flag git push origin main"),
    (SITE_MAIN, "function ship { gh pr merge 12 }; ship"),
    (SITE_BRANCH, "git push origin {main,x}"),
    (SITE_MAIN, "git checkout index.html && git push"),
    (SITE_MAIN, "git checkout . && git pull && git push"),
    (SITE_MAIN, "git checkout src/ && git push origin HEAD"),
    (SITE_MAIN, "git checkout fix/other && git checkout - && git push"),
    (OTHER, "git push https://x-access-token:$TOKEN@github.com/ZeOoba/Website.git HEAD:main"),
    (OTHER, "git push https://$TOKEN@github.com/ZeOoba/Website.git HEAD:main"),
    (OTHER, "U=https://github.com/ZeOoba/Website.git; git push $U HEAD:main"),
    (SITE_MAIN, "GH_REPO=ZeOoba/ora-pm gh pr merge 5; gh pr merge 12"),
    (SITE_MAIN, "gh pr merge 12 -R $REPO"),
    (SITE_MAIN, 'echo "$(date) $(gh pr merge 12)"'),
    (SITE_MAIN, "echo 'gh pr merge 12' | xargs -I{} sh -c '{}'"),
    (SITE_MAIN, "git worktree add ../wt2 main && cd ../wt2 && git push"),
    (SITE_MAIN, "gh pr merge \x0299\x03"),
    # Third review.
    (SITE_BRANCH, "git push `\n  origin main"),
    (OTHER, "gh pr merge 12 `\n  --repo ZeOoba/Website"),
    (OTHER, "git remote add site https://github.com/ZeOoba/Website.git && git push site main"),
    (OTHER, "git remote set-url origin https://github.com/ZeOoba/Website.git; git push origin main"),
    (SITE_MAIN, "python log.py --note \"x $(retry 3 git push origin main)\""),
    (SITE_MAIN, "retry 3 bash -c 'retry 2 git push origin main'"),
    (SITE_MAIN, "npm test # it's fine\ngit push origin main\necho 'done'"),
    (SITE_MAIN, "npm test # note \\\ngit push origin main"),
    (SITE_MAIN, "<# ship #> gh pr merge 12"),
    (SITE_BRANCH, "git push\\\n origin main"),
    (SITE_BRANCH, "git push \\\n  origin main"),
    (OTHER, "cd " + SITE_MAIN.replace("/", "\\") + "\\\ngit push origin main"),
    (OTHER, "git checkout -q main; git remote set-url origin https://github.com/ZeOoba/Website.git && git push"),
    (SITE_MAIN, "powershell -NoProfile -Command 'retry 3 git push origin main'"),
]
DOES_NOT_PUBLISH = [
    (OTHER, "gh pr merge 12 --squash"),
    (OTHER, "git push origin main"),
    (OTHER, "git commit -m 'note about website-canonical' && git push origin main"),
    (SITE_MAIN, "gh pr merge 12 -R ZeOoba/ora-pm"),
    (SITE_MAIN, "gh pr view 12 --json mergeable,mergeStateStatus"),
    (SITE_MAIN, "gh pr checks 12"),
    (SITE_MAIN, "gh pr create --title 'merge the footer' --body x"),
    (SITE_MAIN, "gh api repos/ZeOoba/Website/pulls/12"),
    (SITE_MAIN, "gh api -H 'Accept: application/vnd.github.raw' "
                "'repos/ZeOoba/Website/contents/_headers?ref=main'"),
    (SITE_MAIN, "gh api repos/ZeOoba/Website/issues/12/comments -f body=hi"),
    (SITE_MAIN, "git commit -m 'push to main'"),
    (SITE_MAIN, "git fetch origin main"),
    (SITE_MAIN, "git push origin fix/footer"),
    (SITE_MAIN, "git push --dry-run origin main"),
    (SITE_MAIN, "git push -u origin main:preview/x"),
    (SITE_BRANCH, "git push"),
    (SITE_BRANCH, "git push -u origin HEAD"),
    (SITE_MAIN, "git -C %s push" % SITE_BRANCH),
    # Review 2026-12-21: another repo's work from a website session, and plain mentions.
    (SITE_MAIN, "cd %s && git push origin main" % OTHER),
    (SITE_MAIN, "git -C %s push origin main" % OTHER),
    (SITE_MAIN, "cd %s && gh pr merge 5 --squash" % OTHER),
    (SITE_MAIN, "git checkout -b fix/x && git push -u origin HEAD"),
    (SITE_MAIN, 'git switch -c "$B" && git push -u origin HEAD'),
    (SITE_MAIN, "git push --tags"),
    (SITE_MAIN, "git push origin v1.2"),
    (SITE_MAIN, 'git commit -m "Document the gh pr merge step"'),
    (SITE_MAIN, 'grep -rn "gh pr merge" docs/'),
    (SITE_MAIN, 'gh pr create --body "Nothing is live until gh pr merge 12 runs"'),
    (SITE_MAIN, "git commit -F - <<'EOF'\nRun git push origin main later\nEOF"),
    (SITE_MAIN, "git commit -m \"$(cat <<'EOF'\nRun\ngit push origin main\nEOF\n)\""),
    (OTHER, "cat >> notes.md <<'EOF'\ngh pr merge 12 -R ZeOoba/Website\nEOF"),
    (OTHER, "gh pr merge 5 -R ZeOoba/ora-pm --body 'see github.com/ZeOoba/Website/pull/9'"),
    (OTHER, "gh repo sync ZeOoba/ora-pm"),
    (None, "git push origin main"),
    (SITE_MAIN, "GH_REPO=ZeOoba/ora-pm gh pr merge 5"),
    (SITE_MAIN, 'gh pr create --title x --body "Land it with \\`gh pr merge 12\\` after review"'),
    (SITE_MAIN, 'gh pr create --title x --body "$(cat b.md) then gh pr merge 12"'),
    (SITE_MAIN, "grep -rn 'git push origin main' docs | xargs -n1 echo"),
    (SITE_MAIN, "git worktree add ../wt -b fix/z origin/main && cd ../wt && git push -u origin HEAD"),
    (SITE_MAIN, "gh pr checkout 12 && git commit -am x && git push"),
    (SITE_MAIN, "git checkout fix/other && git push"),
    (SITE_MAIN, "# later: git push origin main"),
    (SITE_MAIN, "git push origin ${B}:preview/x"),
    (SITE_MAIN, "npm test  # then git push origin main"),
    (SITE_MAIN, "python event-log.py --note 'ran gh pr merge 12'"),
    (OTHER, "python event-log.py --note 'merged with gh pr merge 12 -R ZeOoba/Website'"),
    (SITE_MAIN, "./send.ps1 -Body 'Next: gh pr merge 12'"),
    (SITE_MAIN, "powershell -NoProfile -ExecutionPolicy Bypass -File C:/x/send.ps1 -Body 'Next: gh pr merge 12'"),
]
F = "C:/Users/Owner/website-canonical/index.html"
SITE_WRITES = [
    "sed -i 's/a/b/' " + F, "sed -E -i.bak 's/a/b/' " + F, "sed --in-place 's/a/b/' " + F,
    "sed -ni p " + F, "perl -pi -e 's/a/b/' " + F, "perl -i.bak -pe 's/a/b/' " + F,
    "ruby -i -pe '$_' " + F, "gawk -i inplace '{print}' " + F, "touch " + F, "dd if=x of=" + F,
    "truncate -s 0 " + F, "rsync -a x/ C:/Users/Owner/website-canonical/", "patch %s x.diff" % F,
    "ln -sf x " + F, "npx prettier --write " + F, "npx eslint --fix " + F,
    "git -C C:/Users/Owner/website-canonical restore index.html",
    "git -C C:/Users/Owner/website-canonical checkout -- index.html",
    "git -C C:/Users/Owner/website-canonical reset --hard",
    "git -C C:/Users/Owner/oxford-site stash",
    "python -c \"open('%s','w').write('x')\"" % F,
    "python - <<'EOF'\nfrom pathlib import Path\nPath('%s').write_text('x')\nEOF" % F,
    "node -e \"require('fs').writeFileSync('%s','x')\"" % F,
    "git -C C:/Users/Owner/website-canonical checkout index.html",
    "git -C C:/Users/Owner/website-canonical checkout -- index.html netlify/edge-functions/knowledge-base.json",
    "cd C:/Users/Owner/website-canonical && patch -p1 x.diff",
    "cd C:/Users/Owner/website-canonical && git checkout src/",
    "git -C C:/Users/Owner/website-canonical restore --staged --worktree index.html",
]
WT = "C:/Users/Owner/website-canonical-wt-loopnet-20261221"
SITE_READS = [
    "sed -n 1,20p " + F, "grep -i foo " + F, "sed -n 1,20p %s | grep -i foo" % F, "cat " + F,
    "git -C C:/Users/Owner/website-canonical log --oneline -5",
    "git -C C:/Users/Owner/website-canonical show origin/main:_headers",
    "git -C C:/Users/Owner/website-canonical merge-base HEAD origin/main",
    "git -C C:/Users/Owner/website-canonical stash list",
    "git -C C:/Users/Owner/website-canonical pull --ff-only",
    "git -C C:/Users/Owner/website-canonical worktree add ../website-canonical-wt -b x origin/main",
    "node C:/Users/Owner/website-canonical/scripts/verify-live-csp.mjs",
    "cd C:/Users/Owner/website-canonical && npm install", "npx eslint " + F,
    "python -c \"print(open('%s').read())\"" % F,
    'cmd //c "mklink /J node_modules ..\\website-canonical\\node_modules"',
    # The LoopNet task's own restore, and ordinary branch work.
    "cd %s && git checkout -- netlify/edge-functions/knowledge-base.json" % WT,
    "git -C %s checkout -- netlify/edge-functions/knowledge-base.json && git status" % WT,
    "git -C %s checkout fix/x" % WT, "git -C %s switch fix/x" % WT,
    "git -C %s pull origin main" % WT, "git -C %s merge origin/main" % WT,
    "git -C %s log --grep 'patch the footer'" % WT,
    "cd %s && git checkout -q main" % WT, "cd %s && git checkout fix/v1.2" % WT,
    "git -C %s restore --staged index.html" % WT,
]


def test_publish_decisions():
    for cwd, cmd in PUBLISHES:
        assert GATE._site_publish(cmd, cwd), "must be gated: %s (in %s)" % (cmd, cwd)
    for cwd, cmd in DOES_NOT_PUBLISH:
        got = GATE._site_publish(cmd, cwd)
        assert not got, "must pass, got %r: %s (in %s)" % (got, cmd, cwd)
    print("PASS test_publish_decisions (%d gated, %d pass)"
          % (len(PUBLISHES), len(DOES_NOT_PUBLISH)))


def test_git_restores_are_judged_by_folder():
    for cwd, cmd, expected in (
            (SITE_MAIN, "git restore index.html", True), (SITE_MAIN, "git checkout -- index.html", True),
            (SITE_MAIN, "git checkout index.html", True), (SITE_MAIN, "git checkout src/", True),
            (SITE_MAIN, "git checkout HEAD src", True), (OTHER, "cd %s && git restore ." % SITE_MAIN, True),
            (SITE_MAIN, "git restore --staged --worktree index.html", True),
            (SITE_MAIN, "git restore --staged index.html", False), (SITE_MAIN, "git checkout main", False),
            (SITE_MAIN, "cd %s && git checkout -- README.md" % OTHER, False),
            (SITE_MAIN, "git checkout -- netlify/edge-functions/knowledge-base.json", False),
            (SITE_MAIN, "git commit -m 'explain git checkout -- usage'", False),
            (OTHER, "git restore index.html", False)):
        assert GATE._site_git(cmd, cwd)[1] is expected, (cwd, cmd)
    print("PASS test_git_restores_are_judged_by_folder")


def test_a_scanner_crash_is_not_a_pass():
    saved, GATE._PublishScan.scan = GATE._PublishScan.scan, lambda *a: 1 / 0
    try:
        assert GATE._site_publish("gh pr merge 1", OTHER)
        assert not GATE._site_publish("ls", OTHER)
    finally:
        GATE._PublishScan.scan = saved
    print("PASS test_a_scanner_crash_is_not_a_pass")


def test_site_write_verbs():
    # A command with no redirect or copy verb depends on the new list alone.
    for cmd in SITE_WRITES:
        assert GATE._site_write_verbs(cmd.lower()), "must read as a write: " + cmd
    for cmd in SITE_READS:
        got = GATE._site_write_verbs(cmd.lower())
        assert not got, "must read as harmless, got %r: %s" % (got, cmd)
    print("PASS test_site_write_verbs (%d writes, %d reads)" % (len(SITE_WRITES), len(SITE_READS)))


def test_hook_blocks_and_token_is_single_use():
    def run(cmd, cwd, sessions=None, tool="Bash"):
        p = {"tool_name": tool, "tool_input": {"command": cmd}, "cwd": cwd}
        return run_hook(p, sessions_dir=sessions)
    rc, _, err = run("gh pr merge 12 --squash", SITE_MAIN)
    assert rc == 2 and "allow-website-deploy" in err, (rc, err)
    rc, _, err = run("git push origin main", SITE_MAIN, tool="PowerShell")
    assert rc == 2, (rc, err)
    assert run("gh pr merge 12 --squash", OTHER)[0] == 0
    assert run("sed -i 's/a/b/' " + F, OTHER)[0] == 2
    assert run("sed -n 1,5p " + F, OTHER)[0] == 0
    # A relative target from inside the site tree.
    site_cwd = "C:/Users/Owner/website-canonical/src"
    assert run("sed -i 's/a/b/' index.html", site_cwd)[0] == 2
    assert run("grep -i x index.html > C:/tmp/out.txt", site_cwd)[0] == 0
    assert run("git restore index.html", site_cwd)[0] == 2
    assert run("git checkout -- index.html", site_cwd)[0] == 2
    for passes in ("sed -i s/a/b/ C:/tmp/x", "git checkout fix/x", "git status -- index.html",
                   "git checkout -- netlify/edge-functions/knowledge-base.json"):
        assert run(passes, site_cwd)[0] == 0, passes
    sessions = fresh_sessions_dir()
    mint(sessions, "allow-website-write", "website-write")
    assert run("gh pr merge 12", SITE_MAIN, sessions)[0] == 2, "a write token must not merge"
    mint(sessions, "allow-website-deploy", "website-deploy")
    assert run("gh pr merge 12", SITE_MAIN, sessions)[0] == 0
    assert run("gh pr merge 13", SITE_MAIN, sessions)[0] == 2, "one approval, one merge"
    # A command another gate refuses must not use up the approval.
    fresh = fresh_sessions_dir()
    mint(fresh, "allow-website-deploy", "website-deploy")
    both = "cd C:/Users/Owner/website-canonical && gh pr merge 12 -R ZeOoba/Website > C:/tmp/o.txt"
    assert run(both, OTHER, fresh)[0] == 2
    assert run("gh pr merge 12", SITE_MAIN, fresh)[0] == 0, "the approval was still unused"
    print("PASS test_hook_blocks_and_token_is_single_use")


def test_missing_shared_battery_keeps_the_gate():
    saved, GATE.shell_may_write = GATE.shell_may_write, lambda c: False
    try:
        assert GATE._site_write_verbs("sed -i s/a/b/ " + F)
        assert GATE._site_publish("gh pr merge 1", SITE_MAIN)
    finally:
        GATE.shell_may_write = saved
    print("PASS test_missing_shared_battery_keeps_the_gate")


def test_time_bound():
    for shape in ("gh -a " * 11000, "git " * 16000, "sed " * 16000, "sed -a " * 9000,
                  "cd a " * 13000, "gh pr -R " * 7000, "prettier " * 7000, " -C x" * 13000,
                  "gh api x\n" * 11000, "git push a b\n" * 5000, '"' * 64000, "'\"" * 32000,
                  "\"$(" * 21000, "a('b')" * 10000, "| " * 32000, "cd /x\n" * 10000,
                  "\n" * 64000, "<<E \\\nE \\\n" * 6000, "{" * 64000, "{a " * 20000, "x " * 32000,
                  "git checkout a\n" * 4000, 'echo "$(' * 12000, "| xargs " * 8000,
                  "git worktree add a\n" * 3000,
                  "<#" * 32000, "a" * 64000, "\\\n" * 32000, " #" * 32000, "# `\n" * 16000):
        start = time.process_time()
        GATE._site_publish(shape, SITE_MAIN)
        GATE._site_write_verbs(shape)
        spent = time.process_time() - start
        assert spent < 3, "%.1fs on %r..." % (spent, shape[:12])
    print("PASS test_time_bound")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    try:
        for t in tests:
            t()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("ALL WEBSITE-PUBLISH GATE TESTS PASS (%d)" % len(tests))
