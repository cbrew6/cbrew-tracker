<#
.SYNOPSIS
    Install the PTCGL tracker into the game (Windows).

.DESCRIPTION
    The tracker loads as one of the game's own managed assemblies, registered in Unity's
    RuntimeInitializeOnLoads manifest - the same mechanism scripts/install-macos.sh uses,
    ported to the Windows layout (<game>\<Name>_Data\ instead of a signed .app bundle).
    No BepInEx, no Doorstop: nothing here touches the executable, so there is no
    re-signing step and no antivirus-triggering proxy DLL.

    Idempotent - safe to re-run. After a game update the watcher normally puts the tracker
    back on its own; re-running this is the answer when it cannot.

.PARAMETER GamePath
    The game's .exe, its "<Name>_Data" folder, or the folder it's installed into. If
    omitted, the known default install location is tried first.
#>
param(
    [string]$GamePath
)
$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "windows-common.ps1")

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Build = Join-Path $Root "mod\build"


$Python = Find-Python

$TrackerDir = Join-Path $env:USERPROFILE ".ptcgl-tracker"
if (-not $GamePath) {
    try { $GamePath = (Get-Content -LiteralPath (Join-Path $TrackerDir "install.json") -Raw -Encoding UTF8 | ConvertFrom-Json).game_data } catch {}
}
$Data = Find-GameData -Hint $GamePath
if (-not $Data) { $Data = "-" }
if (-not (Test-Path (Join-Path $Build "CbrewTracker.dll"))) {
    throw "The tracker was not built. Run Install-Windows.cmd rather than this script directly."
}

$Deploy = Join-Path $PSScriptRoot "deploy.py"
& $Python $Deploy --verify
if ($LASTEXITCODE -ne 0) { throw "Incomplete tracker build. Download the release again." }
& $Python (Join-Path $PSScriptRoot "gui_runtime.py")
if ($LASTEXITCODE -ne 0) { throw "The desktop interface could not start. Check your connection and Python installation." }
Write-Step "Review your tracker settings. Setup will wait for the game and its updater to close."
& $Python (Join-Path $PSScriptRoot "desktop.py") --setup $Data
if ($LASTEXITCODE -eq 2) { throw "Setup cancelled. Your previous installation is unchanged." }
if ($LASTEXITCODE -ne 0) { throw "Could not open tracker settings." }
$Data = (Get-Content -LiteralPath (Join-Path $TrackerDir "setup-pending.json") -Raw -Encoding UTF8 | ConvertFrom-Json).game_data
Write-Detail "Game data: $Data"
& $Python (Join-Path $PSScriptRoot "modinstall.py") --preflight $Data
if ($LASTEXITCODE -ne 0) { throw "Check that the game and updater are closed and the game files are intact." }
& (Join-Path $PSScriptRoot "install-watcher-windows.ps1") -Stop -Quiet
& $Python $Deploy --install $Data
if ($LASTEXITCODE -ne 0) { throw "The tracker upgrade failed. Close the game and retry setup." }
Write-Step "Tracker files installed. Verifying startup."
