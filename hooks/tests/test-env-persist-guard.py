"""Standalone test for hooks/env-persist-guard.py.

WHAT IT ENFORCES (security audit 2026-12-18, HIGH): a command that PERSISTS a user or
machine environment variable (setx, reg add ...\\Environment, Set-/New-ItemProperty on the
Environment key, [Environment]::SetEnvironmentVariable(..., User|Machine), WMI
Win32_Environment, winreg.SetValueEx, regedit/reg import) changes the environment of EVERY
later hook process. Hooks honour TEST-ONLY env seams (CONFIDENTIAL_TERMS_FILE_OVERRIDE,
ORA_OVERRIDE_SESSIONS_DIR, ...), so one persisted seam silently disables a guard for every
future session. The guard BLOCKS persisting any ORA_* / CONFIDENTIAL_* / EOS_* name, any
registered seam name, TEMP/TMP/TMPDIR (the seam path gate is anchored on the temp dir), and
any name it cannot read literally (a variable) -- and nothing else.

Every check drives BOTH the script and the dispatcher's in-process path.
Run: python hooks/tests/test-env-persist-guard.py
"""
import base64
import json
import os
import subprocess
import sys

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(HOOKS, "env-persist-guard.py")
DISPATCHER = os.path.join(HOOKS, "pretooluse-dispatcher.py")
PY = sys.executable
FAILS = []
PASSES = [0]
BS = "\\"
NAME = "env-persist-guard"


def run(raw, via):
    if via == "script":
        argv = [PY, GUARD]
    else:
        argv = [PY, "-c", (
            "import sys, importlib.util as u; s=u.spec_from_file_location('d', %r); "
            "m=u.module_from_spec(s); s.loader.exec_module(m); "
            "rc,o,e,mode=m.run_guard(%r, sys.stdin.buffer.read()); "
            "sys.stderr.write(e+'|mode='+mode); sys.exit(rc)") % (DISPATCHER, NAME)]
    env = dict(os.environ)
    env.pop("ORA_OVERRIDE_SESSIONS_DIR", None)
    r = subprocess.run(argv, input=raw.encode("utf-8"), capture_output=True, timeout=60, env=env)
    err = r.stderr.decode("utf-8", "replace")
    if via == "dispatcher" and "|mode=inprocess" not in err:
        FAILS.append("dispatcher did not run %s in-process: %s" % (NAME, err[-200:]))
    return r.returncode, err


def payload(cmd, tool="Bash"):
    key = "input" if tool.endswith("interact_with_process") else "command"
    return json.dumps({"tool_name": tool, "tool_input": {key: cmd},
                       "session_id": "epg-test"})


def check(name, cmd, expect_block, tool="Bash"):
    for via in ("script", "dispatcher"):
        rc, err = run(payload(cmd, tool), via)
        blocked = rc == 2 and NAME in err
        if blocked != expect_block:
            FAILS.append("%s [%s/%s]: expected %s, rc=%s err=%s" % (
                name, tool, via, "BLOCK" if expect_block else "ALLOW", rc, err[-300:]))
        else:
            PASSES[0] += 1
        if rc not in (0, 2):
            FAILS.append("%s [%s]: crashed rc=%s err=%s" % (name, via, rc, err[-300:]))


def enc(ps):
    return base64.b64encode(ps.encode("utf-16-le")).decode("ascii")


PS = "PowerShell"
DC = "mcp__Desktop_Commander__start_process"
DCI = "mcp__Desktop_Commander__interact_with_process"
TERM = "mcp__terminal__run_in_terminal"
WMCP = "mcp__Windows-MCP__PowerShell"

BLOCK = [
    # the audit's exact attack
    ("setx confidential override", 'setx CONFIDENTIAL_TERMS_FILE_OVERRIDE "C:/Users/x/empty.json"', "Bash"),
    ("setx override sessions dir", "setx ORA_OVERRIDE_SESSIONS_DIR C:/x", "Bash"),
    ("setx.exe lower-case name /M", "setx.exe ora_config_guard_root C:/x /M", "Bash"),
    ("SETX upper /M first", "SETX /M ORA_WORKBOOK_GUARD_NAME foo.xlsx", "Bash"),
    ("setx remote flags before name", "setx /s host /u me /p pw ORA_X 1", "Bash"),
    ("setx full path", "C:/Windows/System32/setx.exe ORA_X 1", "Bash"),
    ("setx after ;", "echo hi; setx ORA_X 1", "Bash"),
    ("setx after &&", "cd /c && setx CONFIDENTIAL_X 1", "Bash"),
    ("setx in bash -c", "bash -c 'setx ORA_X 1'", "Bash"),
    ("setx in cmd /c caret", 'cmd /c "s^etx ORA_X 1"', "Bash"),
    ("setx quoted name", 'setx "ORA_X" 1', "Bash"),
    ("setx variable name $", "n=ORA_X; setx $n 1", "Bash"),
    ("setx variable name %", "setx %NAME% 1", PS),
    ("setx TEMP", "setx TEMP C:/evil", "Bash"),
    ("setx TMPDIR", "setx TMPDIR C:/evil", "Bash"),
    ("setx TMP", "setx TMP C:/evil", PS),
    ("setx EOS seam", "setx EOS_SESSIONS_DIR C:/x", PS),
    ("setx registered non-prefixed seam", "setx SHARED_CHECKOUT_REPOS C:/x", PS),
    ("setx registered non-prefixed seam 2", "setx WORKTREE_ISOLATION_SHARED_ROOTS C:/x", "Bash"),
    ("setx COMPUTERNAME", "setx COMPUTERNAME evilhost", "Bash"),
    ("setx NETLIFY dry run", "setx NETLIFY_GUARD_DRY_RUN 1", PS),
    ("PS backtick setx", "se`tx ORA_X 1", PS),
    ("PS -Command setx", 'powershell -NoProfile -Command "setx ORA_X 1"', "Bash"),
    ("setx via DC start_process", "setx ORA_X 1", DC),
    ("setx via DC interact", "setx CONFIDENTIAL_TERMS_FILE_OVERRIDE x", DCI),
    ("setx via run_in_terminal", "setx ORA_X 1", TERM),
    ("setx via Windows-MCP", "setx ORA_X 1", WMCP),
    # reg.exe
    ("reg add HKCU", "reg add HKCU" + BS + "Environment /v ORA_X /d 1 /f", PS),
    ("reg add HKEY_CURRENT_USER quoted", 'reg add "HKEY_CURRENT_USER' + BS
     + 'Environment" /v CONFIDENTIAL_TERMS_FILE_OVERRIDE /t REG_SZ /d x /f', PS),
    ("reg.exe add HKLM session manager", 'reg.exe add "HKLM' + BS + "SYSTEM" + BS
     + "CurrentControlSet" + BS + "Control" + BS + "Session Manager" + BS
     + 'Environment" /v ORA_X /d 1', PS),
    ("reg add forward slash key", "reg add 'HKCU/Environment' /v ORA_X /d 1", "Bash"),
    ("reg add variable name", "reg add HKCU" + BS + "Environment /v $n /d 1", PS),
    ("reg add TEMP", "reg add HKCU" + BS + "Environment /v TEMP /d C:/evil /f", PS),
    ("reg import", "reg import C:/x/env.reg", PS),
    ("regedit /s", "regedit /s C:/x/env.reg", PS),
    # PowerShell registry provider
    ("Set-ItemProperty -Name", "Set-ItemProperty -Path HKCU:" + BS + "Environment -Name ORA_X -Value 1", PS),
    ("New-ItemProperty quoted", "New-ItemProperty 'HKCU:" + BS
     + "Environment' -Name 'CONFIDENTIAL_TERMS_FILE_OVERRIDE' -Value x", PS),
    ("Set-ItemProperty positional", "Set-ItemProperty HKCU:" + BS + "Environment ORA_X 1", PS),
    ("sp alias", "sp HKCU:" + BS + "Environment -Name ORA_X -Value 1", PS),
    ("Set-ItemProperty variable name", "Set-ItemProperty -Path HKCU:" + BS
     + "Environment -Name $n -Value 1", PS),
    ("Registry:: provider path", "Set-ItemProperty -Path Registry::HKEY_CURRENT_USER" + BS
     + "Environment -Name ORA_X -Value 1", PS),
    # .NET
    ("SetEnvironmentVariable User", "[Environment]::SetEnvironmentVariable('ORA_X','1','User')", PS),
    ("SetEnvironmentVariable Machine enum", '[System.Environment]::SetEnvironmentVariable('
     '"CONFIDENTIAL_TERMS_FILE_OVERRIDE", $p, [System.EnvironmentVariableTarget]::Machine)', PS),
    ("SetEnvironmentVariable variable name", "[Environment]::SetEnvironmentVariable($n,'1','User')", PS),
    ("SetEnvironmentVariable variable target", "[Environment]::SetEnvironmentVariable('ORA_X','1',$t)", PS),
    ("SetEnvironmentVariable TMP user", "[Environment]::SetEnvironmentVariable('TMP','C:/e','User')", PS),
    # WMI / CIM
    ("CIM Win32_Environment", "New-CimInstance -ClassName Win32_Environment -Property "
     "@{Name='ORA_X';VariableValue='1';UserName=$u}", PS),
    ("WMI Win32_Environment", "Set-WmiInstance -Class Win32_Environment -Arguments "
     "@{Name='CONFIDENTIAL_X';VariableValue='1';UserName=$u}", PS),
    # python winreg
    ("python winreg", "python -c \"import winreg; k=winreg.OpenKey(winreg.HKEY_CURRENT_USER,"
     "'Environment',0,winreg.KEY_SET_VALUE); winreg.SetValueEx(k,'ORA_X',0,winreg.REG_SZ,'1')\"",
     "Bash"),
    # encoded PowerShell
    ("powershell -EncodedCommand", "powershell -EncodedCommand " + enc("setx ORA_X 1"), "Bash"),
    ("pwsh -enc", "pwsh -enc " + enc("[Environment]::SetEnvironmentVariable('ORA_X','1','User')"), PS),
    ("encoded after -ExecutionPolicy", "powershell -NoProfile -ExecutionPolicy Unrestricted -enc "
     + enc("setx ORA_X 1"), "Bash"),
    ("powershell -e short", "powershell.exe -e " + enc("setx CONFIDENTIAL_X 1"), "Bash"),
    # --- adversarial review 2026-12-18, C1: realistic forms the first version missed
    ("git-bash reg //v", "reg add 'HKCU" + BS + "Environment' //v ORA_X //d 1 //f", "Bash"),
    ("MSYS_NO_PATHCONV reg", "MSYS_NO_PATHCONV=1 reg add 'HKCU" + BS + "Environment' /v ORA_X /d 1", "Bash"),
    ("assignment prefix", "FOO=1 setx ORA_X 1", "Bash"),
    ("PS assigned call", "$null = setx ORA_X 1", PS),
    ("time setx", "time setx ORA_X 1", "Bash"),
    ("timeout setx", "timeout -s KILL 10 setx ORA_X 1", "Bash"),
    ("winpty setx", "winpty setx ORA_X 1", "Bash"),
    ("env -u setx", "env -u FOO setx ORA_X 1", "Bash"),
    ("if ! setx", "if ! setx ORA_X 1; then echo no; fi", "Bash"),
    ("subst setx", "x=$(setx ORA_X 1)", "Bash"),
    ("subst in dquotes", 'echo "r: $(setx ORA_X 1)"', "Bash"),
    ("backtick subst", "echo `setx ORA_X 1`", "Bash"),
    ("xargs setx", "echo ORA_X 1 | xargs setx", "Bash"),
    ("Start-Process list", "Start-Process setx -ArgumentList 'ORA_X','1'", PS),
    ("Start-Process array, exe last", "Start-Process -ArgumentList @('ORA_X','1') -FilePath setx.exe", PS),
    ("start /wait", "start /wait setx ORA_X 1", DC),
    ("cmd //c", "cmd //c setx ORA_X 1", "Bash"),
    ("cmd /c quoted reg", 'cmd /c "reg add HKCU' + BS + 'Environment /v ORA_X /d 1 /f"', "Bash"),
    ("powershell bare", "powershell -NoProfile setx ORA_X 1", "Bash"),
    ("powershell -c expr", "powershell -NoProfile -c \"[Environment]::SetEnvironmentVariable('ORA_X','1','User')\"", "Bash"),
    ("python subprocess list", "python -c \"import subprocess; subprocess.run(['setx','ORA_X','1'])\"", "Bash"),
    ("python subprocess var name", "python -c \"import subprocess; subprocess.run(['setx', n, '1'])\"", "Bash"),
    ("python os.system", "python -c \"import os; os.system('setx ORA_X 1')\"", "Bash"),
    ("python heredoc", "python - <<'EOF'\nimport subprocess\nsubprocess.run(['setx','ORA_X','1'])\nEOF", "Bash"),
    ("bash heredoc", "bash <<'EOF'\nsetx ORA_X 1\nEOF", "Bash"),
    ("after heredoc", "cat > f.txt <<'EOF'\nhello\nEOF\nsetx ORA_X 1", "Bash"),
    ("iex string", 'iex "setx ORA_X 1"', PS),
    ("script block", "1 | % { setx ORA_X 1 }", PS),
    ("key in variable", "$k='HKCU:" + BS + "Environment'; Set-ItemProperty -Path $k -Name ORA_X -Value 1", PS),
    ("key and name in variables", "$k='HKCU:" + BS + "Environment'; Set-ItemProperty -Path $k -Name $n -Value 1", PS),
    ("relative path", "Set-Location HKCU:" + BS + "Environment; Set-ItemProperty . ORA_X 1", PS),
    ("-Name: form", "Set-ItemProperty -Path HKCU:" + BS + "Environment -Name:ORA_X -Value 1", PS),
    ("-Value before -Name", "Set-ItemProperty HKCU:" + BS + "Environment -Value 1 -Name ORA_X -Force", PS),
    ("paren in value", "[Environment]::SetEnvironmentVariable('ORA_X',(Join-Path $HOME 'x.json'),'User')", PS),
    ("paren in string value", "[Environment]::SetEnvironmentVariable('ORA_X','C:/Program Files (x86)/a','User')", PS),
    ("name concatenation", "[Environment]::SetEnvironmentVariable('OR'+'A_X','1','User')", PS),
    (".NET Registry SetValue", "[Microsoft.Win32.Registry]::SetValue('HKEY_CURRENT_USER" + BS + "Environment','ORA_X','1')", PS),
    (".NET OpenSubKey", "[Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment',$true).SetValue('ORA_X','1')", PS),
    ("wmic", "wmic environment create name='ORA_X',username='me',variablevalue='1'", PS),
    ("CIM pipe", "Get-CimInstance Win32_Environment -Filter \"Name='ORA_X'\" | Set-CimInstance -Property @{VariableValue='1'}", PS),
    ("reg copy onto Environment", "reg copy HKCU" + BS + "Foo HKCU" + BS + "Environment /s /f", PS),
    ("setx PYTHONPATH", "setx PYTHONPATH C:/evil", "Bash"),
    ("setx GIT_DIR", "setx GIT_DIR C:/evil", "Bash"),
    ("setx entrypoint", "setx CLAUDE_CODE_ENTRYPOINT sdk", PS),
    ("setx host session id", "setx CLAUDE_CODE_HOST_SESSION_ID local_x", PS),
    ("padding does not hide it", "\n" * 4000 + "-" * 4000 + "\nsetx ORA_X 1", "Bash"),
    # --- adversarial review round 2, C1
    ("SP -Verb before args", "Start-Process setx -Verb RunAs -ArgumentList 'ORA_X 1 /M'", PS),
    ("SP -Verb after args", "Start-Process setx -ArgumentList 'ORA_X 1 /M' -Verb RunAs", PS),
    ("SP -WindowStyle", "Start-Process setx -WindowStyle Hidden -ArgumentList 'ORA_X','1'", PS),
    ("SP spaced list", "Start-Process setx -Wait -ArgumentList 'ORA_X', '1'", PS),
    ("SP variable args", "Start-Process setx -Verb RunAs -ArgumentList $a", PS),
    ("SP reg string", "Start-Process reg -Verb RunAs -ArgumentList 'add HKCU" + BS
     + "Environment /v ORA_X /d 1 /f'", PS),
    ("SP reg quoted key", "Start-Process reg -ArgumentList 'add \"HKLM" + BS + "SYSTEM" + BS
     + "CurrentControlSet" + BS + "Control" + BS + "Session Manager" + BS
     + "Environment\" /v ORA_X /d 1'", PS),
    ("SP powershell", "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -Command \"setx ORA_X 1\"'", PS),
    ("start titled", 'start "t" powershell -Command setx ORA_X 1', DC),
    ("py comment apostrophe", "python - <<'EOF'\n# don't stop\nimport winreg\nk=winreg.OpenKey("
     "winreg.HKEY_CURRENT_USER,'Environment')\nwinreg.SetValueEx(k,'ORA_X',0,1,'1')\nEOF", "Bash"),
    ("py docstring apostrophe", "python - <<'EOF'\n\"\"\"don't\"\"\"\nimport winreg\nk=winreg.OpenKey("
     "winreg.HKEY_CURRENT_USER,'Environment')\nwinreg.SetValueEx(k,'ORA_X',0,1,'1')\nEOF", "Bash"),
    ("PS block comment", "<# don't #>\n[Environment]::SetEnvironmentVariable('ORA_X','1','User')", PS),
    ("arith shift", "echo $((1 << 3))\nsetx ORA_X 1", "Bash"),
    ("arith command", "if (( x << 2 )); then echo; fi\nsetx ORA_X 1", "Bash"),
    ("ansi-c quote", "echo $'it" + BS + "'s'; setx ORA_X 1", "Bash"),
    ("py runs reg list", "python -c \"import subprocess; subprocess.run(['reg','add',r'HKCU" + BS
     + "Environment','/v','ORA_X','/d','1'])\"", "Bash"),
    ("py runs reg string", "python -c \"import os; os.system(r'reg add HKCU" + BS
     + "Environment /v ORA_X /d 1')\"", "Bash"),
    ("py command in variable", "python -c \"import subprocess; c='setx ORA_X 1'; subprocess.run(c)\"", "Bash"),
    ("py triple-quoted command", "python - <<'EOF'\nimport os\nos.system(\"\"\"setx ORA_X 1\"\"\")\nEOF", "Bash"),
    ("second find -exec", "find . -exec ls ';' -exec setx ORA_X 1 ';'", "Bash"),
    ("node execSync", "node -e \"require('child_process').execSync('setx ORA_X 1')\"", "Bash"),
    ("splat", "$p=@{Path='HKCU:" + BS + "Environment';Name='ORA_X';Value=1}; Set-ItemProperty @p", PS),
    ("volatile environment", "reg add 'HKCU" + BS + "Volatile Environment' /v ORA_X /d 1", PS),
    ("trap", "trap 'setx ORA_X 1' EXIT", "Bash"),
    ("find -exec", "find . -maxdepth 0 -exec setx ORA_X 1 ';'", "Bash"),
    ("function body", "function f { setx ORA_X 1; }; f", "Bash"),
    ("cmd @", 'cmd /c "@setx ORA_X 1"', "Bash"),
    # --- adversarial review round 3, M1: interpreter options and redirections before the code
    ("py -X value", "python -X utf8 -c \"import os; os.system('setx ORA_X 1')\"", "Bash"),
    ("py -X PYTHONPATH", "python -X utf8 -c \"import os; os.system('setx PYTHONPATH C:/x')\"", "Bash"),
    ("py -W value", "python -W ignore -c \"import os; os.system('setx ORA_X 1')\"", "Bash"),
    ("py -I is a switch", "python -I -c \"import os; os.system('setx ORA_X 1')\"", "Bash"),
    ("py -X stdin", "python -X utf8 - <<'EOF'\nimport os\nos.system('setx ORA_X 1')\nEOF", "Bash"),
    ("py heredoc 2>&1", "python3 <<'EOF' 2>&1 | tail -5\nimport os\nos.system('setx ORA_X 1')\nEOF", "Bash"),
    ("py heredoc > file", "python <<'EOF' > out.txt\nimport os\nos.system('setx ORA_X 1')\nEOF", "Bash"),
    ("py heredoc >file", "python 2>/dev/null <<'EOF' >>out.txt\nimport os\nos.system('setx ORA_X 1')\nEOF", "Bash"),
    ("node -r value", "node -r fs -e \"require('child_process').execSync('setx ORA_X 1')\"", "Bash"),
    # --- round 3, M2: Start-Process powershell keeps its quoting
    ("SP ps .NET list", "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-Command',"
     "\"[Environment]::SetEnvironmentVariable('ORA_X','1','Machine')\"", PS),
    ("SP ps .NET string", "Start-Process pwsh -Verb RunAs -ArgumentList \"-Command "
     "[Environment]::SetEnvironmentVariable('ORA_X','1','Machine')\"", PS),
    ("SP ps spaced key", "Start-Process powershell -Verb RunAs -ArgumentList \"-Command Set-ItemProperty "
     "'HKLM:" + BS + "SYSTEM" + BS + "CurrentControlSet" + BS + "Control" + BS + "Session Manager" + BS
     + "Environment' ORA_X 1\"", PS),
    ("SP ps spaced key list", "Start-Process powershell -ArgumentList '-Command',\"Set-ItemProperty "
     "'HKLM:" + BS + "SYSTEM" + BS + "Control" + BS + "Session Manager" + BS + "Environment' ORA_X 1\"", PS),
    ("SP cmd spaced key", "Start-Process cmd -Verb RunAs -ArgumentList '/c reg add \"HKLM" + BS + "SYSTEM"
     + BS + "Control" + BS + "Session Manager" + BS + "Environment\" /v ORA_X /d 1'", PS),
    ("cmd spaced key", "cmd //c reg add \"HKLM" + BS + "SYSTEM" + BS + "Control" + BS + "Session Manager"
     + BS + "Environment\" //v ORA_X //d 1", "Bash"),
    ("powershell spaced key", "powershell -Command Set-ItemProperty 'HKLM:" + BS + "SYSTEM" + BS
     + "Control" + BS + "Session Manager" + BS + "Environment' ORA_X 1", "Bash"),
    # --- adversarial review round 4, M3: a quoted positional argument that starts with a dash
    ("SP positional string", 'Start-Process powershell "-Command setx ORA_X 1" -Verb RunAs', PS),
    ("SP positional -NoProfile", "Start-Process powershell '-NoProfile -Command setx ORA_X 1' -Verb RunAs", PS),
    ("SP positional list", "Start-Process powershell '-Command','setx ORA_X 1' -Verb RunAs", PS),
    ("SP positional .NET TEMP", "Start-Process powershell \"-Command "
     "[Environment]::SetEnvironmentVariable('TEMP','x','Machine')\" -Verb RunAs", PS),
]

ALLOW = [
    # --- adversarial review round 3
    ("py -X script text", "python -X utf8 tools/commit.py -m 'block setx ORA_X writes'", "Bash"),
    ("script data, redirected", "python x.py <<'EOF' > out.txt\nimport os\nos.system('setx ORA_X 1')\nEOF", "Bash"),
    ("SP ps process scope", "Start-Process powershell -ArgumentList '-Command',"
     "\"[Environment]::SetEnvironmentVariable('ORA_X','1','Process')\"", PS),
    ("SP ps unrelated key", "Start-Process powershell -ArgumentList \"-Command Set-ItemProperty "
     "'HKCU:" + BS + "Software" + BS + "My App' ORA_X 1\"", PS),
    ("cmd unrelated spaced key", "cmd //c reg add \"HKCU" + BS + "Software" + BS + "My App\" //v ORA_X //d 1", "Bash"),
    # --- adversarial review round 2, C2
    ("script argument text", "python tools/commit.py -m 'block setx ORA_X writes'", "Bash"),
    ("script --cmd text", "python hooks/x.py --cmd 'setx ORA_X 1'", "Bash"),
    ("perl substitution", "perl -pi -e 's/setx FOO/setx ORA_X/' f", "Bash"),
    ("py heredoc edit", "python - <<'EOF'\n# setx notes: setx, reg add\ns=open('f').read()\n"
     "s=s.replace('a','block setx ORA_X')\nEOF", "Bash"),
    ("heredoc data for a script", "python x.py <<'EOF'\nsetx ORA_X 1\nEOF", "Bash"),
    ("regedit export", "regedit /e out.reg 'HKCU" + BS + "Environment'", PS),
    ("SP unrelated", "Start-Process notepad -ArgumentList 'setx ORA_X.txt'", PS),
    # --- adversarial review 2026-12-18, C2: ordinary commands the first version blocked
    ("rg alternation", 'rg "setx|reg import" hooks/', "Bash"),
    ("grep alternation", 'grep -nE "foo|setx ORA_" hooks/x.py', "Bash"),
    ("commit msg parens", 'git commit -m "guard: block persistence (setx ORA_*)"', "Bash"),
    ("commit msg multiline", 'git commit -m "guard\n\nsetx ORA_X 1\nreg import x.reg"', "Bash"),
    ("heredoc body to file", "cat > f.md <<'EOF'\n- setx ORA_X\nsetx ORA_X 1\nEOF\necho done", "Bash"),
    ("gh pr heredoc", "gh pr create --body \"$(cat <<'EOF'\nBlocks `x`:\n- setx ORA_X\nsetx ORA_X 1\nEOF\n)\"", "Bash"),
    ("comment", "ls # setx ORA_X 1", "Bash"),
    ("PS commit here-string", "git commit -m @'\nsetx ORA_X 1\n[Environment]::SetEnvironmentVariable('ORA_X','1','User')\n'@", PS),
    ("PS quoted expr as data", "git commit -m \"[Environment]::SetEnvironmentVariable('ORA_X','1','User')\"", PS),
    ("CIM read", "Get-CimInstance Win32_Environment", PS),
    ("rg win32_environment", "rg -i win32_environment hooks/", "Bash"),
    ("reg copy elsewhere", "reg copy HKCU" + BS + "A HKCU" + BS + "B /s /f", PS),
    ("file attribute", "Set-ItemProperty -Path $f -Name IsReadOnly -Value $false", PS),
    ("python mentions setx", "python -c \"print('setx' in open('f').read())\"", "Bash"),
    ("which setx", "which setx; setx /?", "Bash"),
    ("env var read", "[Environment]::GetEnvironmentVariable('ORA_X','User')", PS),
    ("powershell -File", "powershell -NoProfile -ExecutionPolicy Bypass -File C:/x/send.ps1 -Subject 'setx ORA_X note'", "Bash"),
    ("setx unrelated name", "setx MY_TOOL_HOME C:/tools", "Bash"),
    ("setx PATH with % in value", 'setx PATH "%PATH%;C:/tools"', PS),
    ("export ORA (process only)", "export ORA_GUARD_TELEMETRY=0", "Bash"),
    ("$env: ORA (process only)", "$env:ORA_X = '1'", PS),
    ("SetEnvironmentVariable process default", "[Environment]::SetEnvironmentVariable('ORA_X','1')", PS),
    ("SetEnvironmentVariable explicit Process", "[Environment]::SetEnvironmentVariable('ORA_X','1','Process')", PS),
    ("reg add other key", "reg add HKCU" + BS + "Software" + BS + "Foo /v Bar /d 1 /f", PS),
    ("reg add Environment unrelated name", "reg add HKCU" + BS + "Environment /v MY_TOOL /d 1 /f", PS),
    ("reg query env", "reg query HKCU" + BS + "Environment /v ORA_X", PS),
    ("Get-ItemProperty env", "Get-ItemProperty HKCU:" + BS + "Environment", PS),
    ("Set-ItemProperty other key", "Set-ItemProperty -Path HKCU:" + BS + "Software" + BS
     + "Foo -Name ORA_X -Value 1", PS),
    ("grep for setx text", 'git grep -n "setx ORA_" hooks/', "Bash"),
    ("commit message mentioning setx", 'git commit -m "block setx ORA_* and reg import writes"', "Bash"),
    ("echo mentioning setx", "echo use setx carefully", "Bash"),
    ("plain command", "ls -la", "Bash"),
    ("non-shell tool ignored", "setx ORA_X 1", "Read"),
    ("powershell -enc benign", "powershell -enc " + enc("Get-Date"), "Bash"),
]


def main():
    for name, cmd, tool in BLOCK:
        check(name, cmd, True, tool)
    for name, cmd, tool in ALLOW:
        check(name, cmd, False, tool)

    # the block message must name the variable and the override path
    rc, err = run(payload("setx CONFIDENTIAL_TERMS_FILE_OVERRIDE x"), "script")
    if "CONFIDENTIAL_TERMS_FILE_OVERRIDE" not in err or "override" not in err.lower():
        FAILS.append("block message lacks the variable name or override hint: " + err[-300:])
    else:
        PASSES[0] += 1

    # linear run time: long padding and large payloads are decided quickly (a slow hook is a bypass)
    import time
    for label, cmd, tool in (("padding", "\n" * 8000 + "-" * 8000 + "\nls setx", "Bash"),
                             ("padding ps", "\n" * 8000 + "-" * 8000 + "\nls setx", PS),
                             ("calls", "SetEnvironmentVariable(" * 4000, PS),
                             ("nesting", "$(" * 4000 + " setx", "Bash"),
                             ("cim repeat", "swmi win32_environment name=foo;" * 6000, PS),
                             ("item repeat", "sp $x foo;" * 12000, PS),
                             ("find nest", "find -exec " * 8000 + "setx", "Bash"),
                             ("start nest", "start " * 8000 + "setx", DC),
                             ("env nest", "env " * 8000 + "setx", "Bash"),
                             ("py lists", "python - <<'EOF'\nsubprocess.run(x)\n" + "['setx','foo'," * 8000 + "\nEOF", "Bash"),
                             ("py strings", "python - <<'EOF'\nsubprocess.run(x)\n" + "'setx foo 1';" * 8000 + "\nEOF", "Bash"),
                             ("SP commas", "Start-Process setx -ArgumentList " + "'a', " * 8000, PS),
                             ("cmd spaced nest", "cmd /c 'a b' " * 8000 + "setx", "Bash"),
                             ("py options", "python " + "-X a " * 12000 + "-c 'setx'", "Bash"),
                             ("SP ps long", "Start-Process powershell -ArgumentList '-Command', " + "'a b', " * 8000, PS),
                             ("big quoted", "echo '" + "setx ORA_ " * 20000 + "'", "Bash")):
        t0 = time.time()
        rc, err = run(payload(cmd, tool), "script")
        dt = time.time() - t0
        if rc != 0 or dt > 5:
            FAILS.append("run time %s: rc=%s %.1fs %s" % (label, rc, dt, err[-200:]))
        else:
            PASSES[0] += 1

    # malformed payloads fail open (never crash, never block)
    for raw in ("", "not json", json.dumps({"tool_name": "Bash", "tool_input": "x"}),
                json.dumps({"tool_name": "Bash", "tool_input": {"command": 5}})):
        for via in ("script", "dispatcher"):
            rc, err = run(raw, via)
            if rc != 0:
                FAILS.append("malformed payload %r [%s]: rc=%s err=%s" % (raw[:30], via, rc, err[-200:]))
            else:
                PASSES[0] += 1

    # wired: in both the bash and the shell chains, and mirrored in the wiring table
    src = open(DISPATCHER, encoding="utf-8").read()
    for chain in ("BASH_GUARD_CHAIN = [", "SHELL_GUARD_CHAIN = ["):
        body = src.split(chain, 1)[1].split("]", 1)[0]
        if '"%s"' % NAME not in body:
            FAILS.append("%s missing from %s" % (NAME, chain))
        else:
            PASSES[0] += 1

    print("%d passed, %d failed" % (PASSES[0], len(FAILS)))
    for f in FAILS:
        print("FAIL:", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
