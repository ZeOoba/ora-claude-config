# Unit tests for Get-OutlookBlockMessage in send-via-outlook.ps1. No Outlook, no send: the function is
# lifted out of the script by AST and fed fake process objects.
$ErrorActionPreference = "Stop"
$src = Join-Path $PSScriptRoot "send-via-outlook.ps1"
$ast = [System.Management.Automation.Language.Parser]::ParseFile($src, [ref]$null, [ref]$null)
$fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-OutlookBlockMessage' }, $true)
if (-not $fn) { Write-Output "FAIL: Get-OutlookBlockMessage not found"; exit 1 }
Invoke-Expression $fn.Extent.Text

$script:fails = 0
function Check([string]$Name, [bool]$Ok) {
    if ($Ok) { Write-Output "PASS: $Name" } else { Write-Output "FAIL: $Name"; $script:fails++ }
}
function Proc([bool]$Responding, [string]$Title = "Inbox - x - Outlook") {
    [pscustomobject]@{ Id = 1; Responding = $Responding; MainWindowTitle = $Title }
}
$r = Get-OutlookBlockMessage -Proc (Proc $true)
Check "responding Outlook: no verdict" ($null -eq $r)
$r = Get-OutlookBlockMessage -Proc (Proc $false)
Check "not responding: says so, not a wizard" (($r -like "Outlook not responding*") -and ($r -notlike "*wizard*"))
foreach ($t in "Welcome to Microsoft Outlook", "Choose Profile", "New Profile") {
    foreach ($up in $true, $false) {
        $r = Get-OutlookBlockMessage -Proc (Proc $up $t)
        Check "wizard '$t' responding=$up" ($r -like "Outlook stuck on startup wizard*")
    }
}

if ($script:fails) { Write-Output "$($script:fails) FAILED"; exit 1 }
Write-Output "ALL PASSED"
