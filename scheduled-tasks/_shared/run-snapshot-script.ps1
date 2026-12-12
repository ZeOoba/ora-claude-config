<#
run-snapshot-script.ps1 - the ONE run line for both snapshot tasks
(ora-cc-snapshot-refresh -> -Mode extract, ora-lease-snapshot-refresh -> -Mode drift).

Why this exists (2026-12-11): the specs used to carry an inline one-liner (set an env var; run the
script; exit with the last exit code). It is only correct typed into a PowerShell prompt. Passed
through another shell layer, the outer shell expands the dollar tokens first: on 2026-12-10 the env
var was never set and the exit code was lost (event_log 2026-12-11). Invoke this file with -File
instead; the call line then contains no dollar token for anything to expand.

Invoke (from any shell):
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\run-snapshot-script.ps1" -Mode extract -Log "<path>.log"

Contract:
  - THE LOG'S LAST LINE, `EXIT=<n>`, IS THE EXIT CODE (0/1/2/3 per the task's EXIT-CODE CONTRACT).
    Ignore the process exit code: `powershell.exe -Command "<this line>"` (what Desktop Commander
    does) turns every non-zero code into 1, so a routine 2 arrives as 1.
  - The log (UTF-8) is stamped `RUNNING <time>` before the script starts and rewritten with the full
    stdout+stderr when it ends. No `EXIT=` line = still running or killed: wait for the process to
    end; if it has ended, the outcome is unknown.
  - EXIT=9 = wrapper failure (checkout, npm or npx not reachable). If the log cannot be written, the
    script is NOT started and the process exits 9 with no EXIT= line in the log.
#>
param(
  [Parameter(Mandatory = $true)][ValidateSet('extract', 'drift')][string]$Mode,
  [Parameter(Mandatory = $true)][string]$Log,
  [string]$Checkout = 'C:\Users\Owner\oxford-command-center'
)

$utf8 = New-Object System.Text.UTF8Encoding($false)
# Without this, PowerShell 5.1 decodes the child's UTF-8 as the console code page and garbles symbols.
try { [Console]::OutputEncoding = $utf8 } catch { }

try {
  $Log = [System.IO.Path]::GetFullPath($Log)
  [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($Log))
  [System.IO.File]::WriteAllText($Log, "RUNNING $(Get-Date -Format o)`r`n", $utf8)
} catch {
  Write-Output "WRAPPER ERROR: cannot write the log, script NOT started: $($_.Exception.Message)"
  exit 9
}

$code = 9
$lines = New-Object System.Collections.Generic.List[string]
try {
  Set-Location -LiteralPath $Checkout -ErrorAction Stop
  $env:ORA_NO_SYNTHETIC_SEED = '1'
  $global:LASTEXITCODE = 9
  $sink = {
    # An ErrorRecord with an empty message would print its type name; keep it as a blank line.
    if ($_ -is [System.Management.Automation.ErrorRecord]) { $lines.Add([string]$_.Exception.Message) }
    else { $lines.Add([string]$_) }
  }
  if ($Mode -eq 'extract') { & npm run extract 2>&1 | ForEach-Object $sink }
  # --no-install: if tsx is missing, fail now instead of waiting at npx's install prompt.
  else { & npx --no-install tsx scripts/lease-snapshot-drift-check.ts 2>&1 | ForEach-Object $sink }
  $code = [int]$LASTEXITCODE
} catch {
  $lines.Add("WRAPPER ERROR: $($_.Exception.Message)")
  $code = 9
}

$lines.Add("EXIT=$code")
try { [System.IO.File]::WriteAllLines($Log, $lines.ToArray(), $utf8) }
catch { Write-Output "WRAPPER ERROR: could not write the final log: $($_.Exception.Message)"; $code = 9 }
$lines | ForEach-Object { Write-Output $_ }
exit $code
