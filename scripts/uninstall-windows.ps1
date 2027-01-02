<#
.SYNOPSIS
    Remove the tracker from the game and stop the watcher (Windows).

.DESCRIPTION
    Your match data in ~/.ptcgl-tracker is untouched. Only the tracker itself is removed.
    Reinstalling the game also takes it out of the game - nothing the tracker records lives
    inside the install folder.

.PARAMETER GamePath
    The game's .exe, its "<Name>_Data" folder, or the folder it's installed into. If
    omitted, the install receipt and then the known default install location are tried.
#>
param(
    [string]$GamePath
)
$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "windows-common.ps1")

$Python = Find-Python
$Modinstall = Join-Path $PSScriptRoot "modinstall.py"
$DataDir = Join-Path $env:USERPROFILE ".ptcgl-tracker"

$Data = $null
if (-not $GamePath) {
    $Receipt = Join-Path $DataDir "install.json"
    if (Test-Path $Receipt) {
        try {
            $Data = (Get-Content $Receipt -Raw | ConvertFrom-Json).game_data
        } catch { }
    }
    if ($Data -and -not (Test-Path $Data)) { $Data = $null }
}
if (-not $Data) { $Data = Find-GameData -Hint $GamePath }

if ($Data) {
    & $Python $Modinstall --preflight $Data
    if ($LASTEXITCODE -ne 0) { throw "Close the game and updater, then retry removal." }
}
& (Join-Path $PSScriptRoot "install-watcher-windows.ps1") -Stop
if (-not $Data) {
    Write-Output "    the game was not found - nothing to remove from it"
    Write-Output "    if it is installed somewhere unusual, pass -GamePath 'C:\path\to\game'"
} else {
    # Surgical removal through the same code the installer uses: delete our assemblies and
    # exactly the manifest entries the install appended, leaving everything else as it was.
    # Any other build of this tracker found in the game goes with it.
    $removed = Invoke-Tool { & $Python $Modinstall --remove $Data }
    Write-Output $removed.Output
    if ($removed.ExitCode -ne 0) {
        throw ("Could not remove the tracker from the game. Is Pokemon TCG Live running?" +
               " Quit it and run this again.")
    }
}

& $Python (Join-Path $PSScriptRoot "deploy.py") --clean
if ($LASTEXITCODE -ne 0) { throw "Tracker removal incomplete. Retry the uninstaller." }
Write-Output "Done. Your history, preferences and desktop runtime remain in $DataDir."
