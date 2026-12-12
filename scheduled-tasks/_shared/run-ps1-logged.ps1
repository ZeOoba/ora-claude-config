<#
run-ps1-logged.ps1 - run a PowerShell engine script with its output and outcome logged to a file,
from ANY shell, with no dollar token on the call line. General form of run-snapshot-script.ps1.

Why: an inline "run the engine, tee to a file, print the last exit code" line is only correct typed
into an interactive PowerShell prompt. Passed through the Bash tool or `powershell.exe -Command`, the
outer shell expands the dollar tokens first and the outcome is lost (ora-cc-snapshot-refresh,
2026-12-10). Flagged by maintenance/inline-dollar-command-probe.py.

Invoke (from any shell):
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\run-ps1-logged.ps1" -Script "<engine>.ps1" -Log "<out>.txt" [-Switch DryRun]

Contract:
  - THE LOG'S LAST LINE, `EXIT=<n>`, IS THE EXIT CODE. Ignore the process exit code: a
    `powershell.exe -Command "<this line>"` layer turns every non-zero code into 1.
      0  the engine finished with no terminating error
      1  the engine threw a terminating error (logged as `TERMINATING ERROR: ...`), or exited 1
      k  the engine called `exit k`, or the last native command it ran returned k
      9  wrapper failure: engine file not found, so it never ran
  - The line above it is `ERRORS=<n>`: error records the engine emitted without stopping.
  - The log (UTF-8) is stamped `RUNNING <time>` before the engine starts, so it can never show an
    earlier run's result, and is rewritten with every output stream when the engine ends. No `EXIT=`
    line = still running or killed. If the log cannot be written, the engine is NOT started and the
    process exits 9.
  - -Switch passes one named switch parameter to the engine (-Switch DryRun -> -DryRun).
#>
param(
  [Parameter(Mandatory = $true)][string]$Script,
  [Parameter(Mandatory = $true)][string]$Log,
  [string]$Switch = ''
)

$utf8 = New-Object System.Text.UTF8Encoding($false)
try { [Console]::OutputEncoding = $utf8 } catch { }

try {
  $Log = [System.IO.Path]::GetFullPath($Log)
  [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($Log))
  [System.IO.File]::WriteAllText($Log, "RUNNING $(Get-Date -Format o)`r`n", $utf8)
} catch {
  Write-Output "WRAPPER ERROR: cannot write the log, engine NOT started: $($_.Exception.Message)"
  exit 9
}

$code = 9
$lines = New-Object System.Collections.Generic.List[string]
$stats = @{ errors = 0 }
if (-not (Test-Path -LiteralPath $Script -PathType Leaf)) {
  $lines.Add("WRAPPER ERROR: engine not found: $Script")
} else {
  $splat = @{}
  if ($Switch) { $splat[$Switch] = $true }
  $global:LASTEXITCODE = 0
  try {
    & $Script @splat *>&1 | ForEach-Object {
      if ($_ -is [System.Management.Automation.ErrorRecord]) {
        $stats.errors++
        $lines.Add([string]$_.Exception.Message)
      } else { $lines.Add([string]$_) }
    }
    $code = [int]$LASTEXITCODE
  } catch {
    $lines.Add("TERMINATING ERROR: $($_.Exception.Message)")
    $code = 1
  }
}
$lines.Add("ERRORS=$($stats.errors)")
$lines.Add("EXIT=$code")
try { [System.IO.File]::WriteAllLines($Log, $lines.ToArray(), $utf8) }
catch { Write-Output "WRAPPER ERROR: could not write the final log: $($_.Exception.Message)"; $code = 9 }
$lines | ForEach-Object { Write-Output $_ }
exit $code
