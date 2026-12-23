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
        '@echo off', 'echo ARGS %*', 'echo NESTED[%CLAUDECODE%]', 'if "%CLAUDE_CODE_OAUTH_TOKEN%"=="" (echo TOKEN-MISSING) else (echo TOKEN-SET)', 'exit /b %FAKE_EXIT%')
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
    Check 'token never printed' ($r.Out -notmatch [regex]::Escape([Environment]::GetEnvironmentVariable('Path', 'User')))

    $r = Run ($base + @('-Audit', 'prompt-audit'))
    $f = Join-Path $tmp '2026-01-02_prompt-audit.md'
    Check 'prompt-audit writes its own file' ((Test-Path $f) -and (Get-Content $f -Raw) -match '/doctor prompt-audit')

    $env:FAKE_EXIT = '7'
    $r = Run ($base + @('-Audit', 'skill-doctor'))
    Check 'CLI failure code is passed through' ($r.Code -eq 7 -and $r.Out -match 'EXIT 7')

    $r = Run @('-ClaudeExe', $fake, '-TokenVariable', 'ORA_NO_SUCH_VARIABLE', '-Date', '2026-01-03', '-Audit', 'skill-doctor')
    Check 'missing token stops before the CLI' ($r.Code -eq 3 -and $r.Out -match 'NO_TOKEN' -and -not (Test-Path (Join-Path $tmp '2026-01-03_skill-doctor.txt')))

    $r = Run @('-ClaudeExe', (Join-Path $tmp 'gone.exe'), '-TokenVariable', 'Path', '-Date', '2026-01-04', '-Audit', 'skill-doctor')
    Check 'missing CLI is reported' ($r.Code -eq 4 -and $r.Out -match 'NO_CLI')

    $env:FAKE_EXIT = '0'  # so only the date check can cause a failure
    $r = Run ($base[0..3] + @('-Date', '2026-1-4', '-Audit', 'skill-doctor'))
    Check 'bad date is refused' ($r.Code -ne 0)
}
finally {
    Remove-Item Env:FAKE_EXIT, Env:CLAUDECODE -ErrorAction SilentlyContinue
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
"$script:fail failed"
exit [int]($script:fail -gt 0)
