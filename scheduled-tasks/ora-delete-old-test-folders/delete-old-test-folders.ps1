# Deletes leftover hook-test folders older than 7 days from this user's Temp folder. Nothing else.
# Approved by Gabriel 2026-12-23. -Preview lists counts only. Stops after -MaxSeconds; re-run to continue.
param([switch]$Preview, [int]$MaxSeconds = 480)
$sw = [Diagnostics.Stopwatch]::StartNew()
(Get-Process -Id $PID).PriorityClass = 'BelowNormal'
$root = Join-Path $env:LOCALAPPDATA 'Temp'
$cut = (Get-Date).AddDays(-7)
$families = 'cpg-repo','cpg-sess','cwg-log','cwg-root','cwg-sess','ces-sess'
$rx = '^(' + ($families -join '|') + ')-[A-Za-z0-9_]{6,8}$'
$old = 0; $new = 0; $deleted = 0; $denied = 0; $timedOut = $false
foreach ($f in $families) {
  foreach ($p in [IO.Directory]::GetDirectories($root, "$f-*")) {
    $d = [IO.DirectoryInfo]$p
    if ($d.Name -cnotmatch $rx -or ($d.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
    if ($d.LastWriteTime -ge $cut) { $new++; continue }
    $old++
    if ($Preview) { continue }
    if ($sw.Elapsed.TotalSeconds -gt $MaxSeconds) { $timedOut = $true; continue }
    try {
      foreach ($x in $d.EnumerateFiles('*', 'AllDirectories')) { if ($x.IsReadOnly) { $x.IsReadOnly = $false } }
      $d.Delete($true); $deleted++
    } catch { $denied++ }
  }
}
"preview=$Preview old=$old deleted=$deleted could_not_delete=$denied newer_than_7_days=$new time_limit_reached=$timedOut"
