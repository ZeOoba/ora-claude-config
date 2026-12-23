# Tests for run-native-audit.ps1. Uses a fake CLI and a fake token variable; never calls Claude.
$ErrorActionPreference = 'Stop'
$sut = Join-Path (Split-Path $PSScriptRoot) 'scheduled-tasks/_shared/run-native-audit.ps1'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('native-audit-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $tmp | Out-Null
$script:fail = 0
function Check($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
function Run($extra) {
    $ErrorActionPreference = 'Continue'  # a refused argument writes to stderr by design
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $sut, '-OutDir', $tmp) + $extra
    $o = & powershell.exe @a 2>&1 | Out-String
    [pscustomobject]@{ Out = $o; Code = $LASTEXITCODE }
}
try {
    $fake = Join-Path $tmp 'fake.cmd'
    Set-Content $fake -Encoding ascii -Value @(
        '@echo off', 'echo ARGS %*', 'echo NESTED[%CLAUDECODE%]', 'if "%CLAUDE_CODE_OAUTH_TOKEN%"=="" (echo TOKEN-MISSING) else (echo TOKEN-SET)',
        'echo LEAK %CLAUDE_CODE_OAUTH_TOKEN%', 'if not "%FAKE_REPORT%"=="no" (echo Skills loaded this session& echo ## Summary)', 'exit /b %FAKE_EXIT%')
    # PATH is always set, so it stands in for a stored token without touching the user's variables.
    $base = @('-ClaudeExe', $fake, '-TokenVariable', 'Path', '-Date', '2026-01-02')
    $env:CLAUDECODE = '1'

    $env:FAKE_EXIT = '0'
    $r = Run ($base + @('-Audit', 'skill-doctor'))
    $f = Join-Path $tmp '2026-01-02_skill-doctor.txt'
    Check 'success exits 0' ($r.Code -eq 0 -and $r.Out -match 'EXIT 0')
    $t = if (Test-Path $f) { Get-Content $f -Raw } else { '' }
    Check 'skill-doctor prompt and tool limits' ($t -match '/skill-doctor' -and $t -match 'Edit,Write,NotebookEdit')
    Check 'token passed, nested marker cleared' ($t -match 'TOKEN-SET' -and $t -match 'NESTED\[\]')
    $path = [Environment]::GetEnvironmentVariable('Path', 'User')
    Check 'a token the CLI echoes is redacted in the file' ($t -match 'LEAK \[TOKEN\]' -and -not $t.Contains($path))
    Check 'token never printed' ($r.Out -notmatch [regex]::Escape([Environment]::GetEnvironmentVariable('Path', 'User')))

    $r = Run ($base + @('-Audit', 'prompt-audit'))
    $f = Join-Path $tmp '2026-01-02_prompt-audit.md'
    Check 'prompt-audit writes its own file' ((Test-Path $f) -and (Get-Content $f -Raw) -match '/doctor prompt-audit')
    $t = if (Test-Path $f) { Get-Content $f -Raw } else { '' }
    Check 'prompt-audit gets read tools only, no connectors, no saved allow-rules' (
        $t -match 'ARGS -p "/doctor prompt-audit" --tools "?Bash,Read,Grep,Glob"? --strict-mcp-config --permission-mode manual --setting-sources project --add-dir \S+ --model sonnet --effort high --append-system-prompt "[^"]+"\s*\r?\n')

    $env:FAKE_EXIT = '7'
    $r = Run ($base + @('-Audit', 'skill-doctor'))
    Check 'CLI failure code is passed through' ($r.Code -eq 7 -and $r.Out -match 'EXIT 7')

    # The CLI can exit 0 without a report: signed out, or a changed command.
    $env:FAKE_EXIT = '0'; $env:FAKE_REPORT = 'no'
    foreach ($audit in 'skill-doctor', 'prompt-audit') {
        $r = Run ($base + @('-Audit', $audit))
        Check "$audit exit 0 without a report is not success" ($r.Code -eq 5 -and $r.Out -match 'NO_REPORT' -and $r.Out -notmatch 'EXIT 0')
    }
    $env:FAKE_REPORT = ''

    $silent = Join-Path $tmp 'silent.cmd'
    Set-Content $silent -Encoding ascii -Value '@exit /b 0'
    $r = Run @('-ClaudeExe', $silent, '-TokenVariable', 'Path', '-Date', '2026-01-05', '-Audit', 'skill-doctor')
    Check 'empty output is not success' ($r.Code -eq 5 -and $r.Out -match 'NO_REPORT')

    # An older good report for the same date must not make a failed launch look fine.
    $broken = Join-Path $tmp 'broken.exe'
    Set-Content $broken -Encoding ascii -Value 'not a program'
    Set-Content (Join-Path $tmp '2026-01-06_skill-doctor.txt') 'Skills loaded this session'
    $r = Run @('-ClaudeExe', $broken, '-TokenVariable', 'Path', '-Date', '2026-01-06', '-Audit', 'skill-doctor')
    Check 'a CLI that cannot start is not success' ($r.Code -eq 5 -and $r.Out -match 'NO_REPORT')

    # A locked file raises an error naming its path. Making the token part of that path
    # proves the error text is redacted as well.
    $locked = Join-Path $tmp '2026-01-07_skill-doctor.txt'
    $h = [IO.File]::Open($locked, 'Create', 'Write', 'None')
    try { $r = Run @('-ClaudeExe', $fake, '-TokenVariable', 'TEMP', '-Date', '2026-01-07', '-Audit', 'skill-doctor') }
    finally { $h.Dispose() }
    Check 'a locked output file is not success' ($r.Code -eq 5 -and $r.Out -match 'NO_REPORT')
    $userTemp = [Environment]::GetEnvironmentVariable('TEMP', 'User')
    if ($userTemp -and $locked.StartsWith($userTemp, 'OrdinalIgnoreCase')) {
        Check 'the token is redacted in error text' ($r.Out -match '\[TOKEN\]')
    }
    else { 'SKIP the token is redacted in error text (user TEMP is not the temp folder)' }

    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $sut, '-OutDir', (Join-Path $fake 'sub')) + $base + @('-Audit', 'skill-doctor')
    $ErrorActionPreference = 'Continue'
    $o = & powershell.exe @a 2>&1 | Out-String; $c = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Check 'an unusable output folder is not success' ($c -eq 5 -and $o -match 'BAD_OUTDIR')

    $r = Run @('-ClaudeExe', $fake, '-TokenVariable', 'ORA_NO_SUCH_VARIABLE', '-Date', '2026-01-03', '-Audit', 'skill-doctor')
    Check 'missing token stops before the CLI' ($r.Code -eq 3 -and $r.Out -match 'NO_TOKEN' -and -not (Test-Path (Join-Path $tmp '2026-01-03_skill-doctor.txt')))

    $r = Run @('-ClaudeExe', (Join-Path $tmp 'gone.exe'), '-TokenVariable', 'Path', '-Date', '2026-01-04', '-Audit', 'skill-doctor')
    Check 'missing CLI is reported' ($r.Code -eq 4 -and $r.Out -match 'NO_CLI')

    $env:FAKE_EXIT = '0'  # so only the date check can cause a failure
    $r = Run ($base[0..3] + @('-Date', '2026-1-4', '-Audit', 'skill-doctor'))
    Check 'bad date is refused' ($r.Code -ne 0)
}
finally {
    Remove-Item Env:FAKE_EXIT, Env:FAKE_REPORT, Env:CLAUDECODE -ErrorAction SilentlyContinue
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
"$script:fail failed"
exit [int]($script:fail -gt 0)
