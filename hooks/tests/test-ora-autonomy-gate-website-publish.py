"""Tests for ora-autonomy-gate.py -- Gate 2b's write verbs and Gate 2d (website merge/push).

Run: python test-ora-autonomy-gate-website-publish.py
Stdlib only. ASCII-only. Shared helpers: hooks/tests/_autonomy_gate_testlib.py.

Audit 2026-12-21: `sed -i`, `perl -i`, `git restore` and a script heredoc on a site file reached
exit 0, and so did `gh pr merge` / `git push origin main` on the website repo, whose main branch
Netlify publishes. Decisions are checked in-process (fast); the wiring through a real hook
process (exit code, cwd, token use) is checked once per path.
"""
import importlib.util
import io
import json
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
def msys(path):                             # how Git Bash spells a folder under %TEMP%
    return "/tmp/" + os.path.relpath(path, tempfile.gettempdir()).replace("\\", "/")


def drive(path):                            # and any other folder: /c/Users/...
    return "/" + path[0].lower() + path[2:].replace("\\", "/")


MSYS_SITE, MSYS_OTHER = msys(SITE_MAIN), msys(OTHER)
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
    # Merge gate, round 1.
    (OTHER, "cd %s && git push origin main" % drive(SITE_MAIN)),
    (OTHER, "git -C %s push origin main" % drive(SITE_MAIN)),
    (OTHER, "gh api -X PATCH repos/ZeOoba/Website/git/refs/heads/main -f sha=abc"),
    (OTHER, "gh api -X POST repos/ZeOoba/Website/merge-upstream -f branch=main"),
    (SITE_BRANCH, "git push --mirror"), (SITE_BRANCH, "git push --branches origin"),
    (OTHER, "gh pr merge 12 -RZeOoba/Website"),
    (OTHER, "git --git-dir=%s/.git --work-tree=%s push origin main" % (SITE_MAIN, SITE_MAIN)),
    (SITE_BRANCH, "gh pr checkout main && git push"),
    (SITE_MAIN, "bash -euo pipefail <<'EOF'\ngit push origin main\nEOF"),
    (SITE_MAIN, "sh -e <<'EOF'\ngit push origin main\nEOF"),
    (OTHER, "cd %s && git push origin main" % MSYS_SITE),
    (OTHER, "git -C %s push origin main" % MSYS_SITE),
    (SITE_MAIN, "python - <<'EOF'\nimport subprocess\nsubprocess.run(['git', 'push', 'origin', 'main'], check=True)\nEOF"),
    (SITE_MAIN, "python -c \"import subprocess; subprocess.run(['gh','pr','merge','12','--squash'])\""),
    (SITE_MAIN, "python - <<'EOF'\nsubprocess.check_call([\n  'git', 'push',\n  'origin', branch])\nEOF"),
    (OTHER, "python - <<'EOF'\nsubprocess.run(['git', 'push', 'origin', 'main'], cwd='%s')\nEOF" % SITE_MAIN),
    (SITE_MAIN, "node -e \"require('child_process').execFileSync('git', ['push','origin','main'])\""),
    (SITE_MAIN, "Start-Process git -ArgumentList 'push origin main' -Wait"),
    (SITE_MAIN, "Start-Process -FilePath git -ArgumentList 'push','origin','main' -Wait"),
    (OTHER, "Start-Process git -ArgumentList 'push origin main' -WorkingDirectory %s" % SITE_MAIN),
    (OTHER, "gh api repos/ZeOoba/Website/merges -fbase=main -fhead=x"),
    (OTHER, "gh api -X PUT repos/ZeOoba/Website/contents/a.txt -f branch=main -f message=x"),
    (OTHER, "gh api -X PUT repos/ZeOoba/Website/contents/a.txt -f message=x"),
    (OTHER, "gh api -X PUT repos/ZeOoba/Website/contents/a.txt -f 'message=x branch=fix/y'"),
    (OTHER, "gh api -X PUT repos/ZeOoba/Website/contents/a.txt -f branch=fix/y -f branch=main"),
    (OTHER, "gh api -X PUT repos/ZeOoba/Website/contents/a.txt -f branch=$B"),
    (OTHER, "curl --json '{\"base\":\"main\"}' https://api.github.com/repos/ZeOoba/Website/merges"),
    (OTHER, "curl --data-raw '{\"base\":\"main\"}' https://api.github.com/repos/ZeOoba/Website/merges"),
    (OTHER, 'git -C "C:\\Users\\Owner\\website-canonical\\" push origin main; Write-Host "done"'),
    (SITE_MAIN, "git commit -m @'\nDon't show the footer\n'@\ngit push origin main\nWrite-Host 'done'"),
    (SITE_MAIN, "pushd %s; git status; popd; git push origin main" % OTHER),
    (SITE_MAIN, "gh pr merge 12 --subject x --help-me"),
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
    # Merge gate, round 1.
    (SITE_MAIN, "cd %s && git push origin main" % MSYS_OTHER),
    (SITE_MAIN, "cd %s && git push origin main" % drive(OTHER)),
    (SITE_MAIN, "python log.py --note 'Landed with `gh pr merge 12` after review'"),
    (SITE_MAIN, 'python log.py --note "Merged PR 12 (gh pr merge 12 --squash) after review"'),
    (SITE_MAIN, "git commit -m @'\nDon't deploy yet\n\nRun git push origin main later\n'@"),
    (SITE_MAIN, "gh pr merge --help"),
    (SITE_MAIN, "Set-Clipboard 'git push origin main'"),
    (SITE_BRANCH, "gh api -X PUT repos/ZeOoba/Website/contents/a.txt -f branch=fix/footer -f message=x"),
    (OTHER, "pushd %s; git status; popd; git push origin main" % SITE_MAIN),
    (OTHER, "cd %s && git log -1; cd - && git push origin main" % SITE_MAIN),
    (SITE_MAIN, "python - <<'EOF'\nsubprocess.run(['git', 'log', '-1'])\nEOF"),
    (OTHER, "python - <<'EOF'\nsubprocess.run(['git', 'push', 'origin', 'main'])\nEOF"),
    (SITE_MAIN, "timeout 60 gh issue create --title bash --body-file - <<'EOF'\ngit push origin main\nEOF"),
    (SITE_MAIN, "curl -fsSL https://api.github.com/repos/ZeOoba/Website/contents/a.txt"),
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
    "git -C C:/Users/Owner/website-canonical checkout -f",
    "git -C C:/Users/Owner/website-canonical checkout '*.html'",
    "git -C C:/Users/Owner/website-canonical commit -m \"$(sed -i s/a/b/ index.html)\"",
    "git -C C:/Users/Owner/website-canonical apply <<'EOF'\nx\nEOF",
    "bash -c 'git -C C:/Users/Owner/website-canonical restore index.html'",
    "python -c \"open('%s','w',encoding='utf-8').write('x')\"" % F,
    "python -c \"open(os.path.join('%s', 'a.json'), 'w').write('x')\"" % F,
    "python -c \"open(os.path.expanduser('~/website-canonical/a.json'),'a',encoding='utf-8')\"",
    "python -c \"open(os.path.join('%s', f(1)), mode).write('x')\"" % F,
]
W = "C:/Users/Owner/website-canonical"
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
    # Merge gate, round 1: the words of a message, a branch or a search are not verbs.
    'cd %s && git commit -m "Clean up the CSS"' % W, 'git -C %s commit -m "Restore footer links"' % W,
    'cd %s && git add -A && git commit -m "Apply brand colors to the header"' % W,
    "git commit -m 'Explain git restore in website-canonical'",
    "gh pr create --title x --body 'website-canonical: git clean and git apply steps'",
    "git -C %s push -u origin fix/reset-nav" % W, "git -C %s checkout -b fix/clean-footer" % W,
    "git -C %s diff origin/main...fix/restore-nav" % W, "git -C %s log --oneline --grep=revert" % W,
    "git -C %s rebase origin/main" % WT, "git -C %s checkout --detach origin/main" % WT,
    "python -c \"print(open('%s/_headers', encoding='utf-8').read())\"" % W,
    "python -c \"json.load(open(os.path.expanduser('~/website-canonical/a.json'),encoding='utf-8'))\"",
    "python -c \"open(os.path.join('%s', 'a.json'), 'r').read()\"" % W,
    "python - <<'EOF'\nimport json\nwith open('%s/package.json', encoding='utf-8') as f:\n    print(json.load(f))\nEOF" % W,
]


PUBLISHES += [(OTHER, "gh api graphql -f query='mutation{%s(input:{x:1}){clientMutationId}}'" % name)
              for name in ("mergePullRequest", "enablePullRequestAutoMerge", "enqueuePullRequest",
                           "mergeBranch", "createCommitOnBranch", "updateRef")]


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
            (SITE_MAIN, "git restore --staged -W index.html", True),
            (SITE_MAIN, "git checkout gone.html", True), (SITE_MAIN, "git checkout '*.html'", True),
            (SITE_MAIN, "git checkout -f", True), (SITE_MAIN, "git checkout README", False),
            (OTHER, "git restore index.html", False)):
        assert GATE._site_git(cmd, cwd)[1] is expected, (cwd, cmd)
    print("PASS test_git_restores_are_judged_by_folder")


def test_relative_in_place_edits_are_judged_by_folder():
    for cwd, cmd, expected in (
            (SITE_MAIN, "sed -i 's/a/b/' index.html", True),
            (SITE_MAIN, "sed -i 's/a/b/' index.html /tmp/x", True),
            (SITE_MAIN, "perl -pi -e 's/a/b/' index.html", True),
            (SITE_MAIN, "gawk -i inplace '{print}' index.html", True),
            (SITE_MAIN, "grep -rl old src | xargs sed -i 's/old/new/'", True),
            (SITE_MAIN, "find . -name '*.html' -exec sed -i 's/a/b/' {} \\;", True),
            (OTHER, "cd %s && sed -i 's/a/b/' index.html" % SITE_MAIN, True),
            (SITE_MAIN, "cd %s && sed -i 's/a/b/' README.md" % OTHER, False),
            (SITE_MAIN, "sed -i -e 's/a/b/' C:/tmp/x", False),
            (SITE_MAIN, "echo sed -i s/a/b/ index.html", False),
            (SITE_MAIN, "sed -n 1,5p index.html", False),
            (OTHER, "sed -i 's/a/b/' README.md", False)):
        assert GATE._site_git(cmd, cwd)[2] is expected, (cwd, cmd)
    print("PASS test_relative_in_place_edits_are_judged_by_folder")


def test_the_terminal_panel_folder_decides():
    for cmd in ("git push origin main", "gh pr merge 12 --squash", "sed -i s/a/b/ index.html"):
        for own, session, expected in ((SITE_MAIN, OTHER, 2), (OTHER, SITE_MAIN, 0)):
            rc = run_hook({"tool_name": "mcp__terminal__run_in_terminal", "cwd": session,
                           "tool_input": {"command": cmd, "cwd": own}})[0]
            assert rc == expected, (cmd, own, session, rc)
    print("PASS test_the_terminal_panel_folder_decides")


def test_every_shell_tool_is_gated():
    push = "git push origin main"
    for tool, args in (("PowerShell", {"command": push}),
                       ("mcp__local_Windows-MCP__PowerShell", {"command": push}),
                       ("mcp__Desktop_Commander__start_process", {"command": push}),
                       ("mcp__Desktop_Commander__interact_with_process", {"pid": 1, "input": push}),
                       ("mcp__terminal__run_in_terminal", {"command": push})):
        for cwd, expected in ((SITE_MAIN, 2), (OTHER, 0)):
            rc = run_hook({"tool_name": tool, "tool_input": args, "cwd": cwd})[0]
            assert rc == expected, (tool, cwd, rc)
    print("PASS test_every_shell_tool_is_gated")


def test_site_prose_passes_through_the_hook():
    for cmd in ("git commit -F - <<'EOF'\nExplain that git restore in website-canonical drops edits\nEOF",
                "python append.py <<'EOF'\n- git rebase and sed -i of website-canonical finished\nEOF",
                "gh pr create --title x --body-file - <<'EOF'\nwebsite-canonical: git clean steps\nEOF"):
        rc, _, err = run_hook({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": OTHER})
        assert rc == 0, (cmd, err)
    print("PASS test_site_prose_passes_through_the_hook")


def test_push_and_cli_deploy_need_two_commands():
    # Each needs its own approval: one token let the push through and then failed the deploy.
    sessions = fresh_sessions_dir()
    mint(sessions, "allow-website-deploy", "website-deploy")
    both = {"tool_name": "Bash", "cwd": SITE_MAIN,
            "tool_input": {"command": "git push origin main && netlify deploy --build --prod"}}
    rc, _, err = run_hook(both, sessions_dir=sessions)
    assert rc == 2 and "two commands" in err, (rc, err)
    one = {"tool_name": "Bash", "cwd": SITE_MAIN, "tool_input": {"command": "git push origin main"}}
    assert run_hook(one, sessions_dir=sessions)[0] == 0, "the approval was still unused"
    print("PASS test_push_and_cli_deploy_need_two_commands")


def test_approval_is_spent_after_every_other_bash_guard():
    """The gate that spends the single-use approval runs once no later guard can block."""
    spec = importlib.util.spec_from_file_location(
        "_disp", os.path.join(os.path.dirname(HOOK), "pretooluse-dispatcher.py"))
    disp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(disp)
    after = disp.BASH_GUARD_CHAIN[disp.BASH_GUARD_CHAIN.index("ora-autonomy-gate") + 1:]
    assert after == ["pipe-mask-guard"], after        # it rewrites and never blocks
    # End to end: winpath-guard refuses the backslash path, and the retry still has its approval.
    keep = disp.BASH_GUARD_CHAIN
    disp.BASH_GUARD_CHAIN[:] = [g for g in keep if g in ("ora-autonomy-gate", "winpath-guard")]
    sessions = fresh_sessions_dir()
    token = mint(sessions, "allow-website-deploy", "website-deploy")
    saved = os.environ.get("ORA_OVERRIDE_SESSIONS_DIR")
    os.environ["ORA_OVERRIDE_SESSIONS_DIR"] = sessions
    try:
        for cmd, expected in (("cd %s && gh pr merge 12" % SITE_MAIN.replace("/", "\\"), 2),
                              ("cd %s && gh pr merge 12" % SITE_MAIN, 0),
                              ("cd %s && gh pr merge 13" % SITE_MAIN, 2)):
            raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": OTHER,
                              "session_id": SESSION_A}).encode()
            err, sys.stderr = sys.stderr, io.StringIO()
            try:
                rc = disp._dispatch(disp.BASH_GUARD_CHAIN, raw, "test", ("", ""), [])
            finally:
                err, sys.stderr = sys.stderr, err
            assert rc == expected, (cmd, rc, err.getvalue(), token)
    finally:
        if saved is None:
            os.environ.pop("ORA_OVERRIDE_SESSIONS_DIR")
        else:
            os.environ["ORA_OVERRIDE_SESSIONS_DIR"] = saved
    print("PASS test_approval_is_spent_after_every_other_bash_guard")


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
    site_cwd = os.path.join(TMP, "website-canonical", "src")     # known by its name alone
    os.makedirs(site_cwd, exist_ok=True)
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
                  "<#" * 32000, "a" * 64000, "\\\n" * 32000, " #" * 32000, "# `\n" * 16000,
                  "@'\n" * 21000, "run(['git'," * 6000, "\"c:\\a" * 12000, "pushd /x;" * 7000,
                  "sed -i a b\n" * 6000, "git commit -m 'x'\n" * 3500):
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
