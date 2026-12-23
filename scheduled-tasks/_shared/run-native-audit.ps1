# Runs one of Claude Code's native audits headless and saves its output.
# Used by ora-native-skill-doctor-monthly and ora-native-prompt-audit-monthly, started
# from Bash, because the PowerShell tool can be disabled in a scheduled-task session.
# Prints "EXIT <code>" and the output size. Never prints the token.
# Exit: the CLI's own code when it fails; 3 = NO_TOKEN; 4 = NO_CLI; 5 = BAD_OUTDIR or
# NO_REPORT (the CLI did not start, its output could not be saved, or it exited 0
# without the report's marker line).
# 0 only when the report is in the file. For 3, 4 and BAD_OUTDIR no file is written.
param(
    [Parameter(Mandatory)][ValidateSet('skill-doctor', 'prompt-audit')][string]$Audit,
    [Parameter(Mandatory)][ValidatePattern('^\d{4}-\d{2}-\d{2}$')][string]$Date,
    [string]$OutDir = 'C:\Users\Owner\ora-native-audits',
    [string]$ClaudeExe = 'C:\Users\Owner\.local\bin\claude.exe',
    [string]$TokenVariable = 'CLAUDE_CODE_OAUTH_TOKEN'
)
$AuditRoot = 'C:\Users\Owner\.claude'
$ReadOnlyNote = 'This session is read-only and nobody can approve a prompt. Shell commands that ' +
    'use cd, loops, variables or redirects are denied: use Read, Grep and Glob, or one plain ' +
    'read command with absolute paths. Do not retry a denied command.'
$spec = @{
    # Runs no model and no tools, so it keeps the user's settings, which its table describes.
    'skill-doctor' = @{
        Prompt = '/skill-doctor'; Ext = 'txt'; Marker = 'Skills loaded this session'
        Limits = @('--disallowedTools', 'Edit,Write,NotebookEdit')
    }
    # Needs a shell to read. Manual mode denies every shell command that is not a plain read.
    # User settings are left out because their allow-rules (cp, python, git commit) and
    # bypassPermissions default would reopen it, so the model and effort are named here.
    'prompt-audit' = @{
        Prompt = '/doctor prompt-audit'; Ext = 'md'; Marker = '(?m)^## Summary\s*$'
        Limits = @('--tools', 'Bash,Read,Grep,Glob', '--strict-mcp-config',
            '--permission-mode', 'manual', '--setting-sources', 'project',
            '--add-dir', $AuditRoot, '--model', 'sonnet', '--effort', 'high',
            '--append-system-prompt', $ReadOnlyNote)
    }
}[$Audit]

$token = [Environment]::GetEnvironmentVariable($TokenVariable, 'User')
if (-not $token) { 'NO_TOKEN'; exit 3 }
if (-not (Test-Path $ClaudeExe)) { "NO_CLI $ClaudeExe"; exit 4 }

try {
    New-Item -ItemType Directory -Force $OutDir -ErrorAction Stop | Out-Null
    Set-Location $OutDir -ErrorAction Stop
}
catch { "BAD_OUTDIR $OutDir"; exit 5 }
$env:CLAUDE_CODE_OAUTH_TOKEN = $token
# A nested session would otherwise try to use the app's sign-in, which it cannot.
Remove-Item Env:CLAUDE_CODE_CHILD_SESSION, Env:CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH, Env:CLAUDECODE -ErrorAction SilentlyContinue
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$out = Join-Path $OutDir "${Date}_$Audit.$($spec.Ext)"
$limits = $spec.Limits
$global:LASTEXITCODE = $null
try {
    & $ClaudeExe -p $spec.Prompt @limits 2>&1 |
        ForEach-Object { "$_".Replace($token, '[TOKEN]') } | Out-File -Encoding utf8 $out
}
catch { "$_".Replace($token, '[TOKEN]') }
$code = $LASTEXITCODE
if ($null -eq $code) { 'NO_REPORT the CLI did not start or its output could not be saved'; $code = 5 }
elseif ($code -eq 0 -and "$(Get-Content -Raw -Encoding utf8 $out)" -notmatch $spec.Marker) {
    'NO_REPORT the CLI exited 0 without a report'; $code = 5
}
"EXIT $code"
if (Test-Path $out) { (Get-Item $out).Length }
exit $code
