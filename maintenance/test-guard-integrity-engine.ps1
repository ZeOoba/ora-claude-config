# End-to-end tests for scheduled-tasks/ora-task-integrity-guard/guard.ps1 (TDD, 2026-08-09).
#
# The pure decision core is covered by test-task-integrity-lib.ps1. THIS suite drives the
# REAL engine against synthetic fixtures in a temp dir, because the 2026-08-09 revert was a
# wiring-level failure (which copy gets written over which), not a logic-level one.
#
# Scenario 1 replays the incident exactly: a mirror holding OLDER CONTENT with a NEWER
# MTIME. Under the old newest-wins engine that mirror overwrote canonical. It must not now.
#
# Never touches live paths -- every root is injected via the engine's -*Override params.

$script:failures = @()

# HARDENED 2026-08-09 (second pass, after independent verification of the same day's engine fix).
# $cond was [bool]-typed. PowerShell binds parameters BEFORE the body runs, so an argument it
# cannot coerce threw at BIND time: the body never executed, nothing was appended to
# $script:failures, and the suite still printed "ALL TESTS PASSED" and exited 0. Four of the 53
# assertions were dead that way -- all of them written as `(@($out.restored) -match 'x')`, which
# returns the MATCHING ELEMENTS (an array), not a boolean. The dead four covered git-restore
# attribution, unverified-restore labelling, rollback adoption and -ReportOnly dry-run reporting:
# the newest and least-exercised paths in the engine, silently unverified.
#
# A suite that cannot fail on a malformed assertion is worse than one with fewer assertions -- it
# reports green over checks that never ran. So the type constraint moves INSIDE, where the failure
# path is ours: a condition that is not a single boolean is now a LOUD FAIL, not a skip. Keep it
# that way. If a future assertion needs "did this list contain a match", write `.Count -gt 0`.
function Check($label, $cond) {
    if ($cond -is [bool])      { $ok = $cond }
    elseif ($null -eq $cond)   { $ok = $false }
    elseif ($cond -isnot [string] -and $cond -is [System.Collections.IEnumerable]) {
        Write-Output "FAIL  $label  [HARNESS BUG: condition is a collection, not a boolean -- use (...).Count -gt 0]"
        $script:failures += "$label  <-- malformed assertion, never evaluated"
        return
    }
    else { $ok = [bool]$cond }
    if ($ok) { Write-Output "PASS  $label" }
    else { Write-Output "FAIL  $label"; $script:failures += $label }
}

$guard = Join-Path $PSScriptRoot '..\scheduled-tasks\ora-task-integrity-guard\guard.ps1'
if (-not (Test-Path -LiteralPath $guard)) { Write-Output "FAIL  cannot locate guard.ps1 at $guard"; exit 1 }

# Never read the live ack file: calls without their own fixture ack get a path that does not exist.
$NO_ACK = Join-Path $env:TEMP ('no-such-ack-' + [Guid]::NewGuid().ToString('N') + '.json')

$NEW_CONTENT = "# SKILL v2 -- the 2026-08-05 rewrite that must survive`nlocal-first beacon`n"
$OLD_CONTENT = "# SKILL v1 -- superseded 2026-08-03 text`n"

function New-Fixture {
    param([string]$Root, [string]$CanonContent, [string]$GovContent, [string]$LocalContent)

    $canonDir = Join-Path $Root 'canon\t1'
    $govDir   = Join-Path $Root 'gov'
    $locDir   = Join-Path $Root 'local'
    $storeDir = Join-Path $Root 'store\cc-sessions\aaa\bbb'
    foreach ($d in @($canonDir, (Join-Path $govDir 't1'), (Join-Path $locDir 't1'), $storeDir)) {
        New-Item -ItemType Directory -Force -Path $d | Out-Null
    }
    $canonFile = Join-Path $canonDir 'SKILL.md'

    if ($null -ne $CanonContent) { Set-Content -LiteralPath $canonFile -Value $CanonContent -NoNewline }
    if ($null -ne $GovContent)   { Set-Content -LiteralPath (Join-Path $govDir 't1\SKILL.md')   -Value $GovContent   -NoNewline }
    if ($null -ne $LocalContent) { Set-Content -LiteralPath (Join-Path $locDir 't1\SKILL.md')   -Value $LocalContent -NoNewline }

    $reg = @{ scheduledTasks = @(@{ id = 't1'; filePath = $canonFile }) }
    $reg | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $storeDir 'scheduled-tasks.json')

    return [PSCustomObject]@{
        CanonFile = $canonFile
        Gov       = $govDir
        Local     = $locDir
        Store     = (Join-Path $Root 'store')
        Ledger    = (Join-Path $Root 'ledger.json')
    }
}

function Invoke-Guard($fx) {
    $ack = if ($fx.Ack) { $fx.Ack } else { $NO_ACK }
    return & $guard -GovOverride $fx.Gov -LocalOverride $fx.Local `
                    -LedgerPathOverride $fx.Ledger -StoreRootsOverride @($fx.Store) `
                    -CcRepoOverride (Join-Path $env:TEMP 'no-such-repo') `
                    -IdCollisionAckPathOverride $ack
}

function New-TempRoot {
    $p = Join-Path $env:TEMP ("guard-test-" + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $p | Out-Null
    return $p
}

# ===========================================================================
# 1. THE INCIDENT REPLAY. Canonical holds the NEW content with an OLD mtime;
#    the local backup holds OLD content stamped with a NEWER mtime (exactly the
#    2026-08-09 shape: local mtime 08-05 17:58:04 over pre-08-05 content).
#    The old engine copied the mirror over canonical. This must not happen.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $NEW_CONTENT -GovContent $OLD_CONTENT -LocalContent $OLD_CONTENT

# Make the stale mirrors look NEWER than canonical on the filesystem.
(Get-Item -LiteralPath $fx.CanonFile).LastWriteTime            = Get-Date '2026-08-05T09:00:00'
(Get-Item -LiteralPath "$($fx.Gov)\t1\SKILL.md").LastWriteTime = Get-Date '2026-08-05T17:58:04'
(Get-Item -LiteralPath "$($fx.Local)\t1\SKILL.md").LastWriteTime = Get-Date '2026-08-05T17:58:04'

$out  = Invoke-Guard $fx | ConvertFrom-Json
$after = Get-Content -LiteralPath $fx.CanonFile -Raw

Check "INCIDENT REPLAY: canonical content SURVIVES a newer-mtime stale mirror" ($after -eq $NEW_CONTENT)
Check "INCIDENT REPLAY: nothing reported as restored"                          (@($out.restored).Count -eq 0)
Check "INCIDENT REPLAY: engine reported a non-zero checked count"              ($out.checked -ge 1)

# FIRST-OBSERVATION SAFETY: with no ledger baseline yet, an existing mirror is NOT
# overwritten -- it may be the only surviving copy of the good content, and the guard
# cannot yet tell a good canonical from an already-reverted one.
Check "first run leaves existing mirrors untouched" `
    ((Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw) -eq $OLD_CONTENT)

# SECOND run: a baseline now exists, so the stale mirrors are refreshed FROM canonical.
$out2 = Invoke-Guard $fx | ConvertFrom-Json
Check "second run re-syncs the stale mirrors from canonical" (@($out2.backed_up) -contains 't1')
Check "second run: gov mirror now holds the NEW content" `
    ((Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)
Check "second run: local mirror now holds the NEW content" `
    ((Get-Content -LiteralPath "$($fx.Local)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)
Check "second run: canonical still intact"                   ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $NEW_CONTENT)
Check "second run restores nothing"                          (@($out2.restored).Count -eq 0)

# THIRD run must be a clean no-op -- no oscillation (the 2026-07-24 property).
$out3 = Invoke-Guard $fx | ConvertFrom-Json
Check "third run is a no-op: nothing restored"  (@($out3.restored).Count -eq 0)
Check "third run is a no-op: nothing backed up" (@($out3.backed_up).Count -eq 0)
Check "third run: canonical still intact"       ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $NEW_CONTENT)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 2. LOAD-BEARING: a MISSING canonical is still restored, and the ledger's
#    known-good is preferred over a stale mirror.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $NEW_CONTENT -GovContent $NEW_CONTENT -LocalContent $NEW_CONTENT
Invoke-Guard $fx | Out-Null                                   # run 1: records NEW as known-good

Set-Content -LiteralPath "$($fx.Local)\t1\SKILL.md" -Value $OLD_CONTENT -NoNewline   # poison one mirror
Remove-Item -LiteralPath $fx.CanonFile -Force                                        # canonical disappears

$out = Invoke-Guard $fx | ConvertFrom-Json
Check "MISSING canonical is restored"                    (Test-Path -LiteralPath $fx.CanonFile)
Check "MISSING canonical restored to the KNOWN-GOOD content" `
    ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $NEW_CONTENT)
Check "MISSING canonical restore is reported (alarm path)" (@($out.restored).Count -eq 1)
Check "restore is attributed to the known-good source"     (@($out.restored)[0] -match 'known_good')
Remove-Item -Recurse -Force $root

# ===========================================================================
# 3. A legitimate edit to canonical is ADOPTED and propagated, never reverted.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $OLD_CONTENT -GovContent $OLD_CONTENT -LocalContent $OLD_CONTENT
Invoke-Guard $fx | Out-Null                                   # baseline
Set-Content -LiteralPath $fx.CanonFile -Value $NEW_CONTENT -NoNewline
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "edited canonical is kept"          ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $NEW_CONTENT)
Check "edited canonical propagates to gov" ((Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)
Check "adopting an edit is not an alarm"  (@($out.restored).Count -eq 0 -and @($out.regressed).Count -eq 0)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 4. A DELIBERATE revert of canonical to a recorded ancestor is DETECTED and
#    REPORTED, but not silently undone -- and mirror sync freezes so the last
#    good copy is not overwritten by the regressed content.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $OLD_CONTENT -GovContent $OLD_CONTENT -LocalContent $OLD_CONTENT
Invoke-Guard $fx | Out-Null                                   # ancestor recorded
Set-Content -LiteralPath $fx.CanonFile -Value $NEW_CONTENT -NoNewline
Invoke-Guard $fx | Out-Null                                   # NEW is now known-good, mirrors = NEW
Set-Content -LiteralPath $fx.CanonFile -Value $OLD_CONTENT -NoNewline   # someone reverts canonical
$out = Invoke-Guard $fx | ConvertFrom-Json

Check "regression to a recorded ancestor is REPORTED" (@($out.regressed).Count -eq 1)
Check "regression is NOT silently undone"             ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $OLD_CONTENT)
Check "regression FREEZES mirror sync (gov keeps known-good)" `
    ((Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 5. The checked==0 self-check (2026-07-09) must still fire and exit non-zero.
# ===========================================================================
$root = New-TempRoot
New-Item -ItemType Directory -Force -Path (Join-Path $root 'empty-store') | Out-Null
$o = & $guard -GovOverride (Join-Path $root 'g') -LocalOverride (Join-Path $root 'l') `
              -LedgerPathOverride (Join-Path $root 'led.json') `
              -StoreRootsOverride @((Join-Path $root 'empty-store')) -IdCollisionAckPathOverride $NO_ACK `
              -CcRepoOverride (Join-Path $env:TEMP 'no-such-repo')
$code = $LASTEXITCODE
Check "checked==0 still reported as an engine error" ($o -match 'checked==0')
Check "checked==0 still exits non-zero"              ($code -ne 0)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 6. A registry entry with no filePath must be skipped, not throw. Real registries
#    carry malformed/partial entries, and `if ($t.id -and $t.filePath)` only works
#    while property access on a missing member yields $null.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $NEW_CONTENT -GovContent $NEW_CONTENT -LocalContent $NEW_CONTENT
$storeDir = Join-Path $root 'store\cc-sessions\aaa\bbb'
@{ scheduledTasks = @(
      @{ id = 't1'; filePath = $fx.CanonFile },
      @{ id = 'no-path-task' },
      @{ filePath = 'C:\nowhere\SKILL.md' }
) } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $storeDir 'scheduled-tasks.json')

$ok = $true
try { $out = Invoke-Guard $fx | ConvertFrom-Json } catch { $ok = $false }
Check "malformed registry entries do not throw"        $ok
Check "malformed entries are skipped, valid one kept"  ($ok -and $out.checked -eq 1)
Check "canonical untouched despite malformed siblings" ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $NEW_CONTENT)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 7. GIT RESTORE PATH -- the one place the engine writes bytes it CONSTRUCTED rather
#    than copied, and the path every earlier scenario disabled via -CcRepoOverride to a
#    nonexistent repo. That blind spot hid a corruption bug: `& git show` output is decoded
#    through [Console]::OutputEncoding (IBM437 unattended), mangling every non-ASCII char.
#    ORA SKILL.mds are full of them, so this fixture uses ORA house style deliberately.
# ===========================================================================
$root = New-TempRoot
$repo = Join-Path $root 'repo'
$canonDir = Join-Path $repo 'scheduled-tasks\t1'
New-Item -ItemType Directory -Force -Path $canonDir | Out-Null
$canonFile = Join-Path $canonDir 'SKILL.md'
$UNICODE = "# ORA task`n" + [char]0x2014 + " em-dash, " + [char]0x2192 + " arrow, " +
           [char]0x201C + "curly" + [char]0x201D + ", " + [char]0x2265 + " ge, " + [char]0x00B7 + " mid`n"
[System.IO.File]::WriteAllText($canonFile, $UNICODE, (New-Object System.Text.UTF8Encoding($false)))
$committed = [System.IO.File]::ReadAllBytes($canonFile)

Push-Location $repo
& git init -q . 2>$null
& git add -A 2>$null
& git -c user.email=t@ora -c user.name=t commit -qm fixture 2>$null
Pop-Location

$govD = Join-Path $root 'gov'; $locD = Join-Path $root 'local'
$storeDir = Join-Path $root 'store\cc-sessions\aaa\bbb'
New-Item -ItemType Directory -Force -Path $storeDir | Out-Null
@{ scheduledTasks = @(@{ id = 't1'; filePath = $canonFile }) } | ConvertTo-Json -Depth 5 |
    Set-Content -LiteralPath (Join-Path $storeDir 'scheduled-tasks.json')
$fxg = [PSCustomObject]@{ Gov = $govD; Local = $locD; Store = (Join-Path $root 'store'); Ledger = (Join-Path $root 'l.json') }
function Invoke-GuardRepo($fx, $repoPath) {
    return & $guard -GovOverride $fx.Gov -LocalOverride $fx.Local -LedgerPathOverride $fx.Ledger `
                    -StoreRootsOverride @($fx.Store) -CcRepoOverride $repoPath -IdCollisionAckPathOverride $NO_ACK
}
Invoke-GuardRepo $fxg $repo | Out-Null                      # adopt + create absent mirrors
Remove-Item -LiteralPath $canonFile -Force
Remove-Item -Recurse -Force $govD, $locD -ErrorAction SilentlyContinue   # git is the ONLY source
$out = Invoke-GuardRepo $fxg $repo | ConvertFrom-Json
$restoredBytes = if (Test-Path -LiteralPath $canonFile) { [System.IO.File]::ReadAllBytes($canonFile) } else { @() }

Check "GIT RESTORE: canonical was restored"        (Test-Path -LiteralPath $canonFile)
Check "GIT RESTORE: restored from git"             ((@($out.restored) -match 'from git').Count -gt 0)
Check "GIT RESTORE: byte-identical to the committed blob (no encoding corruption)" `
    ($restoredBytes.Length -eq $committed.Length -and (Compare-Object $restoredBytes $committed -SyncWindow 0) -eq $null)
Check "GIT RESTORE: non-ASCII survived intact" `
    (([System.IO.File]::ReadAllText($canonFile)) -eq $UNICODE)
Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue

# ===========================================================================
# 8. A 0-BYTE canonical is NOT content. It hashes to the SHA of the empty string -- a
#    perfectly valid hash -- so it used to be adopted and pushed over both backups,
#    destroying the definition and both copies while reporting a clean sync.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $NEW_CONTENT -GovContent $NEW_CONTENT -LocalContent $NEW_CONTENT
Invoke-Guard $fx | Out-Null
[System.IO.File]::WriteAllBytes($fx.CanonFile, @())          # truncation
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "0-BYTE canonical is reported unreadable"  (@($out.unreadable) -contains 't1')
Check "0-BYTE canonical is NOT adopted"          (@($out.backed_up).Count -eq 0)
Check "0-BYTE canonical did not reach the mirrors" `
    ((Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 9. An UNVERIFIED restore must not overwrite an existing mirror. Mirror protection is
#    gated on whether the restore was lineage-VERIFIED, not on having any baseline --
#    otherwise a guess overwrites the only surviving good copy.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $OLD_CONTENT -GovContent $OLD_CONTENT -LocalContent $NEW_CONTENT
Remove-Item -LiteralPath $fx.CanonFile -Force                # no ledger yet -> unverified restore
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "UNVERIFIED restore still restores canonical" (Test-Path -LiteralPath $fx.CanonFile)
Check "UNVERIFIED restore is flagged as such"       ((@($out.restored) -match 'unverified').Count -gt 0)
Check "UNVERIFIED restore does NOT overwrite the surviving good mirror" `
    ((Get-Content -LiteralPath "$($fx.Local)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 10. A DELIBERATE rollback that persists across runs is adopted, so the entry cannot
#     stick in regression_detected forever and a later loss of canonical cannot
#     "restore" the operator's rollback away through the permitted absent-canonical door.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $OLD_CONTENT -GovContent $OLD_CONTENT -LocalContent $OLD_CONTENT
Invoke-Guard $fx | Out-Null
Set-Content -LiteralPath $fx.CanonFile -Value $NEW_CONTENT -NoNewline
Invoke-Guard $fx | Out-Null                                   # NEW is known-good
Set-Content -LiteralPath $fx.CanonFile -Value $OLD_CONTENT -NoNewline   # operator rolls back
$o1 = Invoke-Guard $fx | ConvertFrom-Json                     # run A: report, freeze
$o2 = Invoke-Guard $fx | ConvertFrom-Json                     # run B: persisted -> adopt
Check "rollback run A reports a regression"       (@($o1.regressed).Count -eq 1)
Check "rollback run B adopts the deliberate rollback" ((@($o2.regressed) -match 'adopted_deliberate_rollback').Count -gt 0)
Check "rollback run B propagates it to the mirrors" `
    ((Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw) -eq $OLD_CONTENT)
Remove-Item -LiteralPath $fx.CanonFile -Force
$o3 = Invoke-Guard $fx | ConvertFrom-Json
Check "after adoption, a lost canonical restores the ROLLBACK, not the undone version" `
    ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $OLD_CONTENT)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 11. One malformed registry row must not fail the fleet, and the ledger must still be written.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $NEW_CONTENT -GovContent $NEW_CONTENT -LocalContent $NEW_CONTENT
$storeDir = Join-Path $root 'store\cc-sessions\aaa\bbb'
@{ scheduledTasks = @(
      @{ id = 'bad-row'; filePath = 'SKILL.md' },        # no directory component
      @{ id = 't1';      filePath = $fx.CanonFile },
      @{ id = 'T1';      filePath = $fx.CanonFile }      # case-variant of t1
) } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $storeDir 'scheduled-tasks.json')
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "malformed row does not fail the run"        ($null -ne $out.checked)
Check "case-variant ids are counted separately"    ($out.checked -eq 3)
Check "canonical untouched by the malformed row"   ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $NEW_CONTENT)
Check "the ledger was still written"               (Test-Path -LiteralPath $fx.Ledger)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 12. A corrupt ledger must be REPORTED, not silently treated as "no history". Regression
#     detection is off for that run; a zero that could mean "couldn't look" is a failure.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $NEW_CONTENT -GovContent $NEW_CONTENT -LocalContent $NEW_CONTENT
Set-Content -LiteralPath $fx.Ledger -Value '{ this is not json'
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "corrupt ledger is reported via ledger_status" ($out.ledger_status -eq 'unreadable')
Check "corrupt ledger does not crash the run"        ($out.checked -ge 1)
Check "corrupt ledger leaves canonical intact"       ((Get-Content -LiteralPath $fx.CanonFile -Raw) -eq $NEW_CONTENT)
Remove-Item -Recurse -Force $root

# ===========================================================================
# 13. -ReportOnly writes NOTHING. dry-run-task-integrity-guard.ps1 drives the real engine,
#     so without a genuine no-write mode the "dry run" mutated the live ledger and mirrors.
# ===========================================================================
$root = New-TempRoot
$fx = New-Fixture -Root $root -CanonContent $NEW_CONTENT -GovContent $OLD_CONTENT -LocalContent $OLD_CONTENT
Invoke-Guard $fx | Out-Null                                  # baseline so a sync would be due
Set-Content -LiteralPath $fx.CanonFile -Value $NEW_CONTENT -NoNewline
$govBefore = Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw
Remove-Item -LiteralPath $fx.Ledger -Force
$out = & $guard -GovOverride $fx.Gov -LocalOverride $fx.Local -LedgerPathOverride $fx.Ledger `
                -StoreRootsOverride @($fx.Store) -CcRepoOverride (Join-Path $env:TEMP 'no-such-repo') -IdCollisionAckPathOverride $NO_ACK `
                -ReportOnly | ConvertFrom-Json
Check "ReportOnly is flagged in the output"    ($out.report_only -eq $true)
Check "ReportOnly wrote NO ledger"             (-not (Test-Path -LiteralPath $fx.Ledger))
Check "ReportOnly did not touch the mirrors"   ((Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw) -eq $govBefore)

Remove-Item -LiteralPath $fx.CanonFile -Force
$out = & $guard -GovOverride $fx.Gov -LocalOverride $fx.Local -LedgerPathOverride $fx.Ledger `
                -StoreRootsOverride @($fx.Store) -CcRepoOverride (Join-Path $env:TEMP 'no-such-repo') -IdCollisionAckPathOverride $NO_ACK `
                -ReportOnly | ConvertFrom-Json
Check "ReportOnly reports a WOULD-restore"     ((@($out.restored) -match 'WOULD restore').Count -gt 0)
Check "ReportOnly did NOT recreate canonical"  (-not (Test-Path -LiteralPath $fx.CanonFile))
Remove-Item -Recurse -Force $root

# ===========================================================================
# 14. Cross-fleet id collision (2026-12-10). A task migrated LAMS -> CC keeps a retire-pending
#     LAMS twin under the same id. The registry glob reads claude-code-sessions BEFORE
#     local-agent-mode-sessions, and last-write-wins made the disabled LAMS twin the canonical:
#     both mirrors were synced from (and a restore would write to) the retired copy. Live hit:
#     ora-cowork-heartbeat, ora-owner-outreach-queue-refresh. Precedence must be: an ENABLED
#     entry beats a disabled one; on a tie the CC/MCP (claude-code-sessions) entry wins. The
#     collision is still reported either way.
# ===========================================================================
function New-CollisionFixture([string]$Root, [bool]$CcEnabled, [bool]$LamsEnabled) {
    $ccCanon   = Join-Path $Root 'cc-canon\t1\SKILL.md'
    $lamsCanon = Join-Path $Root 'lams-canon\t1\SKILL.md'
    foreach ($f in @($ccCanon, $lamsCanon)) { New-Item -ItemType Directory -Force -Path (Split-Path $f) | Out-Null }
    Set-Content -LiteralPath $ccCanon   -Value $NEW_CONTENT -NoNewline
    Set-Content -LiteralPath $lamsCanon -Value $OLD_CONTENT -NoNewline
    $ccStore   = Join-Path $Root 'store\claude-code-sessions\aaa\bbb'
    $lamsStore = Join-Path $Root 'store\local-agent-mode-sessions\aaa\bbb'
    foreach ($d in @($ccStore, $lamsStore, (Join-Path $Root 'gov'), (Join-Path $Root 'local'))) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
    @{ scheduledTasks = @(@{ id = 't1'; filePath = $ccCanon;   enabled = $CcEnabled   }) } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $ccStore 'scheduled-tasks.json')
    @{ scheduledTasks = @(@{ id = 't1'; filePath = $lamsCanon; enabled = $LamsEnabled }) } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $lamsStore 'scheduled-tasks.json')
    return [PSCustomObject]@{
        CcCanon = $ccCanon; LamsCanon = $lamsCanon
        Gov = (Join-Path $Root 'gov'); Local = (Join-Path $Root 'local')
        Store = (Join-Path $Root 'store'); Ledger = (Join-Path $Root 'ledger.json')
    }
}

# 14a. CC enabled, LAMS twin disabled (ora-cowork-heartbeat shape): mirror the CC copy.
$root = New-TempRoot
$fx = New-CollisionFixture $root $true $false
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "14a collision still reported"                  (@($out.id_collisions).Count -eq 1)
Check "14a local mirror synced from the ENABLED CC copy" ((Get-Content -LiteralPath "$($fx.Local)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)
Check "14a gov mirror synced from the ENABLED CC copy"   ((Get-Content -LiteralPath "$($fx.Gov)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)
Check "14a retired LAMS copy left untouched"          ((Get-Content -LiteralPath $fx.LamsCanon -Raw) -eq $OLD_CONTENT)
Remove-Item -Recurse -Force $root

# 14b. Both disabled (ora-owner-outreach-queue-refresh shape): the CC/MCP entry wins the tie.
$root = New-TempRoot
$fx = New-CollisionFixture $root $false $false
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "14b tie goes to the CC/MCP entry"              ((Get-Content -LiteralPath "$($fx.Local)\t1\SKILL.md" -Raw) -eq $NEW_CONTENT)

# 14c. Only the LAMS entry enabled: the enabled LAMS copy is canonical.
$root2 = New-TempRoot
$fx2 = New-CollisionFixture $root2 $false $true
$out = Invoke-Guard $fx2 | ConvertFrom-Json
Check "14c an enabled LAMS entry beats a disabled CC one" ((Get-Content -LiteralPath "$($fx2.Local)\t1\SKILL.md" -Raw) -eq $OLD_CONTENT)
Check "14c collision still reported"                  (@($out.id_collisions).Count -eq 1)
Remove-Item -Recurse -Force $root, $root2

# ===========================================================================
# 15. Dated acks with TWO OR MORE entries. Windows PowerShell 5.1 emits a JSON array from
#     ConvertFrom-Json as ONE pipeline object, so wrapping the pipeline in @() gave a 1-element
#     array holding the whole file: task_id/paths were member-enumerated across every entry and
#     no acknowledged collision was ever suppressed. A 1-entry file hid the fault.
# ===========================================================================
function Set-AckFixture($fx, [string]$Root, [object[]]$Entries) {
    $path = Join-Path $Root 'ack.json'
    ConvertTo-Json -InputObject @($Entries) -Depth 5 | Set-Content -LiteralPath $path
    $fx | Add-Member -NotePropertyName Ack -NotePropertyValue $path -Force
}
$OTHER_ACK = @{ task_id = 'other'; paths = @('C:\nowhere\a\SKILL.md', 'C:\nowhere\b\SKILL.md') }

$root = New-TempRoot
$fx = New-CollisionFixture $root $true $false
$t1Ack = @{ task_id = 't1'; paths = @($fx.CcCanon, $fx.LamsCanon) }
Set-AckFixture $fx $root @($OTHER_ACK, $t1Ack)
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "15a 2-entry ack file suppresses the acknowledged collision" (@($out.id_collisions).Count -eq 0)
Check "15a suppressed collision is still reported"                 (@($out.id_collisions_suppressed).Count -eq 1)

# Entry order must not matter.
Set-AckFixture $fx $root @($t1Ack, $OTHER_ACK)
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "15b matching entry listed first also suppresses" `
    (@($out.id_collisions).Count -eq 0 -and @($out.id_collisions_suppressed).Count -eq 1)

# A single-entry file (the shape that always worked) must keep working.
Set-AckFixture $fx $root @($t1Ack)
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "15c 1-entry ack file still suppresses" `
    (@($out.id_collisions).Count -eq 0 -and @($out.id_collisions_suppressed).Count -eq 1)

# The fix must not over-suppress: the ack stays pinned to (id, path pair).
Set-AckFixture $fx $root @($OTHER_ACK, @{ task_id = 't1'; paths = @($fx.CcCanon, 'C:\nowhere\c\SKILL.md') })
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "15d right id, different path pair stays live" `
    (@($out.id_collisions).Count -eq 1 -and @($out.id_collisions_suppressed).Count -eq 0)

# Id from one entry and paths from another must never combine into a match.
Set-AckFixture $fx $root @(@{ task_id = 't1'; paths = $OTHER_ACK.paths }, @{ task_id = 'other'; paths = $t1Ack.paths })
$out = Invoke-Guard $fx | ConvertFrom-Json
Check "15e id and paths from different entries do not combine" `
    (@($out.id_collisions).Count -eq 1 -and @($out.id_collisions_suppressed).Count -eq 0)

# Fail-open: an empty or unparseable ack file suppresses nothing.
foreach ($bad in @('[]', '{ not json', '')) {
    Set-Content -LiteralPath $fx.Ack -Value $bad
    $out = Invoke-Guard $fx | ConvertFrom-Json
    Check "15f ack file [$bad] suppresses nothing" `
        (@($out.id_collisions).Count -eq 1 -and @($out.id_collisions_suppressed).Count -eq 0)
}
Remove-Item -Recurse -Force $root

# ===========================================================================
if ($script:failures.Count -eq 0) {
    Write-Output ""; Write-Output "ALL TESTS PASSED"; exit 0
} else {
    Write-Output ""; Write-Output ("FAILURES: " + $script:failures.Count)
    $script:failures | ForEach-Object { Write-Output "  - $_" }
    exit 1
}
