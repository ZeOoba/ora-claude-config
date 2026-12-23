#!/usr/bin/env python3
"""Tests for private_temp.py: a directly-run test leaves nothing in the shared temp folder.

Run: python test-private-temp.py
Stdlib only. ASCII-only.
"""
import ast
import glob
import os
import re
import subprocess
import sys
import tempfile

import private_temp  # noqa: F401

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
# Every folder holding a private_temp.py -- the real one or a loader for it.
TREES = ("hooks/tests", "maintenance", "maintenance/_tests", "maintenance/_tests/integration",
         "scheduled-tasks/_shared")
# Makes temp files itself, or through a shared fixture module that does.
MAKES_TEMP = re.compile(r"\bmkdtemp\b|\bmkstemp\b|\bgettempdir\b|NamedTemporaryFile|TemporaryDirectory|\bgitfixture\b|"
                        r"_autonomy_gate_testlib|_wipscan_fixtures|_safe_push_fixture|\bmutation\b")
# Makes temp files only through the programs it starts, so its own source does not show it.
ALSO = {"maintenance/test-powershell-suites.py"}
# Must NOT import it: hooks/git-precommit-send-lint.py copies this file alone into a temp folder and runs
# it with `python -I`, where the import would crash and the pre-commit send check would stop blocking.
# It uses only a self-deleting TemporaryDirectory.
EXEMPT = {"maintenance/_tests/test_send_contract_spec_lint.py"}
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " -- %s" % (detail,)))


def run(body, tree="hooks/tests", temp=None):
    """Run `body` as a script that can import `tree`'s private_temp. Returns (proc, leftovers)."""
    with tempfile.TemporaryDirectory(prefix="pt-shared-") as shared:
        with tempfile.TemporaryDirectory(prefix="pt-src-") as src:
            script = os.path.join(src, "t.py")
            with open(script, "w", encoding="ascii") as fh:
                fh.write("import sys\nsys.path.insert(0, %r)\n" % os.path.join(ROOT, *tree.split("/")))
                fh.write("import os, stat, subprocess, tempfile\nimport private_temp\n" + body)
            where = os.path.join(shared, temp) if temp else shared
            os.makedirs(where, exist_ok=True)
            env = dict(os.environ, TEMP=where, TMP=where, TMPDIR=where)
            p = subprocess.run([sys.executable, script], capture_output=True, text=True, env=env, timeout=120)
            left = sorted(os.path.relpath(os.path.join(d, n), shared).replace(os.sep, "/")
                          for d, dirs, files in os.walk(shared) for n in dirs + files)
            return p, [x for x in left if x != "ora-gate-tmp"]


LEAK = ("d = tempfile.mkdtemp(prefix='x-')\nf = os.path.join(d, 'ro.txt')\nopen(f, 'w').close()\n"
        "os.chmod(f, stat.S_IREAD)\n")

for t in TREES:
    p, left = run(LEAK, tree=t)
    check("a leaked folder with a read-only file is removed (%s)" % t, p.returncode == 0 and not left,
          (p.returncode, left, p.stderr[-300:]))

p, left = run(LEAK + "sys.exit(3)\n")
check("sys.exit code is kept and the folder removed", p.returncode == 3 and not left, (p.returncode, left))

p, left = run(LEAK + "raise RuntimeError('boom')\n")
check("a crashing test still cleans up and still fails",
      p.returncode == 1 and "boom" in p.stderr and not left, (p.returncode, left))

p, left = run("subprocess.run([sys.executable, '-c', 'import tempfile; tempfile.mkdtemp()'], check=True)\n")
check("folders made by child processes are removed", p.returncode == 0 and not left, (left, p.stderr[-300:]))

p, left = run("d = tempfile.mkdtemp()\nif os.name == 'nt':\n    d = '\\\\\\\\?\\\\' + d\n"
              "d = os.path.join(d, 'p' * 200, 'q' * 200)\nos.makedirs(d)\nopen(os.path.join(d, 'f'), 'w').close()\n")
check("a path over Windows' 260-character limit is removed", p.returncode == 0 and not left,
      (len(left), p.stderr[-300:]))

p, left = run("os.chdir(tempfile.mkdtemp())\n")
check("a test that ends inside its temp folder still cleans up", p.returncode == 0 and not left, left)

p, left = run("print(private_temp.RUN_DIR)\nopen(os.path.join(tempfile.gettempdir(), 'mine'), 'w').close()\n",
              temp="ora-gate-tmp/run-outer")
check("inside a folder the gate made, it changes and deletes nothing",
      p.stdout.strip() == "None" and left == ["ora-gate-tmp/run-outer", "ora-gate-tmp/run-outer/mine"],
      (p.stdout, left))

p, left = run("k = os.path.join(os.path.dirname(os.path.dirname(private_temp.RUN_DIR)), 'keep')\n"
              "os.mkdir(k)\nprivate_temp._remove(k, os.getpid())\n")
check("it refuses to delete a folder it did not name", p.returncode == 0 and left == ["keep"], (left, p.stderr[-300:]))

with open(os.path.join(ROOT, "hooks", "git-prepush-hook-tests-gate.py"), encoding="utf-8") as fh:
    gate = fh.read()
m = re.search(r'^SCRATCH_PARENT_NAME = "([^"]+)"', gate, re.M)
check("the folder name matches the push gate's, whose sweep removes orphans",
      m and m.group(1) == private_temp.PARENT_NAME and 'prefix="%s"' % private_temp.RUN_PREFIX in gate,
      m and m.group(1))


def imports_it(tree):
    """True when `import private_temp` runs at module level, with only standard-library imports before it."""
    for node in tree.body:
        if isinstance(node, ast.Import) and any(a.name == "private_temp" for a in node.names):
            return True
        docstring = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                 else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
        if not docstring and not (names and all(n.split(".")[0] in sys.stdlib_module_names for n in names)):
            return False
    return False


# Tracked files only: a private, uncommitted test in the live checkout is not this repo's business.
ls = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--"] + list(TREES), capture_output=True, text=True)
tracked = set(ls.stdout.split("\0")) - {""}
check("git can list the tracked tests", ls.returncode == 0 and tracked, ls.stderr[:200])
check("each folder's private_temp.py is tracked (.gitignore allow-lists some folders)",
      all("%s/private_temp.py" % t in tracked for t in TREES),
      [t for t in TREES if "%s/private_temp.py" % t not in tracked])
for label, body, want in (
        ("first import", "import os\nimport private_temp\n", True),
        ("absent", "import tempfile\n", False),
        ("after another repo module", "import gitfixture\nimport private_temp\n", False),
        ("after other code", "import os\nX = 1\nimport private_temp\n", False),
        ("inside a function", "def f():\n    import private_temp\n", False)):
    check("import position rule: %s" % label, imports_it(ast.parse(body)) is want)

missing, wrong, seen = [], [], 0
for t in TREES:
    for path in sorted(set(glob.glob(os.path.join(ROOT, t, "test-*.py")) + glob.glob(os.path.join(ROOT, t, "test_*.py")))):
        rel = "%s/%s" % (t, os.path.basename(path))
        if rel not in tracked:
            continue
        with open(path, encoding="utf-8-sig") as fh:
            src = fh.read()
        if rel in EXEMPT:
            wrong += [rel] if "private_temp" in src else []
        elif MAKES_TEMP.search(src) or rel in ALSO:
            seen += 1
            if not imports_it(ast.parse(src)):
                missing.append(rel)
check("exempt files do not import it", not wrong, wrong)
check("every test that makes temp files imports private_temp first (%d checked)" % seen,
      seen > 100 and not missing, "add `import private_temp  # noqa: F401` after the first import of: %s" % missing)

print("%d/%d passed" % (sum(results), len(results)))
sys.exit(0 if all(results) else 1)
