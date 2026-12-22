# Runs one of Claude Code's native audits headless and saves its output.
# Used by ora-native-skill-doctor-monthly and ora-native-prompt-audit-monthly, started
# from Bash, because the PowerShell tool can be disabled in a scheduled-task session.
# Prints "EXIT <code>" and the output size. Never prints the token.
# Exit: the CLI's own code; 3 = NO_TOKEN; 4 = NO_CLI. For 3 and 4 no file is written.
param(
    [Parameter(Mandatory)][ValidateSet('skill-doctor', 'prompt-audit')][string]$Audit,
    [Parameter(Mandatory)][ValidatePattern('^\d{4}-\d{2}-\d{2}$')][string]$Date,
    [string]$OutDir = 'C:\Users\Owner\ora-native-audits',
    [string]$ClaudeExe = 'C:\Users\Owner\.local\bin\claude.exe',
    [string]$TokenVariable = 'CLAUDE_CODE_OAUTH_TOKEN'
)
$spec = @{
    'skill-doctor' = @{ Prompt = '/skill-doctor'; Ext = 'txt' }
    'prompt-audit' = @{ Prompt = '/doctor prompt-audit'; Ext = 'md' }
}[$Audit]

$token = [Environment]::GetEnvironmentVariable($TokenVariable, 'User')
if (-not $token) { 'NO_TOKEN'; exit 3 }
if (-not (Test-Path $ClaudeExe)) { "NO_CLI $ClaudeExe"; exit 4 }

New-Item -ItemType Directory -Force $OutDir | Out-Null
Set-Location $OutDir
$env:CLAUDE_CODE_OAUTH_TOKEN = $token
# A nested session would otherwise try to use the app's sign-in, which it cannot.
Remove-Item Env:CLAUDE_CODE_CHILD_SESSION, Env:CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH, Env:CLAUDECODE -ErrorAction SilentlyContinue
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

$out = Join-Path $OutDir "${Date}_$Audit.$($spec.Ext)"
& $ClaudeExe -p $spec.Prompt --disallowedTools 'Edit,Write,NotebookEdit' 2>&1 | Out-File -Encoding utf8 $out
$code = $LASTEXITCODE
"EXIT $code"
(Get-Item $out).Length
exit $code
