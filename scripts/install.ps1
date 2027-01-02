<#
.SYNOPSIS
    One-step install (Windows).

.DESCRIPTION
        .\scripts\install.ps1

    Normally reached by double-clicking Install-Windows.cmd; run it directly only to pass
    -GamePath. Opens setup before upgrading the game files. Registers a per-user
    shortcut to the tray app. Settings control recording, sharing and login startup.

    A game update removes the tracker; the watcher puts it back by itself. Re-run this
    if it ever says it could not.

.PARAMETER GamePath
    The game's .exe, its "<Name>_Data" folder, or the folder it's installed into. If
    omitted, the known default install location is tried first.

.PARAMETER Detail
    Show every step on the console. Without it you get four plain lines; the detail is
    written to ~/.ptcgl-tracker/install.log either way.
#>
param(
    [string]$GamePath,
    [switch]$Detail
)
$ErrorActionPreference = "Stop"

# This script lives in scripts\ but works from the repo root, so every path below stays
# relative to the checkout rather than to the script.
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

. (Join-Path $Root "scripts\windows-common.ps1")
Start-PtcglLog -Detail:$Detail

Write-Host "cbrew Tracker - installing"
Write-Host ""

try {
    # --- prerequisites --------------------------------------------------------------
    # -Download is passed here and nowhere else: the installer is the one place where
    # fetching a runtime is what the person asked for. The other scripts use whatever is
    # already there, and say to run this when there is nothing.
    $Python = Find-Python -Download
    Write-Detail "Python: $Python"

    # --- the mod assemblies ---------------------------------------------------------
    # Prefer a local build if the toolchain is present, otherwise use the shipped copy,
    # so installing needs no .NET SDK.
    $Build = Join-Path $Root "mod\build"
    New-Item -ItemType Directory -Force -Path $Build | Out-Null

    $dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
    $gameLibs = Join-Path $Root "mod\libs\game"
    $haveGameLibs = (Test-Path $gameLibs) -and (Get-ChildItem $gameLibs -ErrorAction SilentlyContinue)

    if ($dotnet -and $haveGameLibs) {
        Write-Detail "Building from source"
        Push-Location (Join-Path $Root "mod\CbrewTracker")
        try {
            $out = & dotnet build -c Release -o ..\build 2>&1
            if ($LASTEXITCODE -ne 0) {
                Write-Detail ($out -join "`n")
                throw "The tracker could not be built from source. See the log for what dotnet said."
            }
        } finally {
            Pop-Location
        }
        Write-Detail "built"
    } elseif ((Test-Path (Join-Path $Root "mod\dist\CbrewTracker.dll")) `
            -and (Test-Path (Join-Path $Root "mod\dist\0Harmony.dll"))) {
        Write-Detail "Using the shipped build (no .NET toolchain needed)"
        Copy-Item (Join-Path $Root "mod\dist\CbrewTracker.dll") $Build -Force
        Copy-Item (Join-Path $Root "mod\dist\0Harmony.dll") $Build -Force
    } else {
        throw ("This copy of the tracker is incomplete - mod\dist\ has no assemblies in it." +
               "`nDownload it again from the releases page.")
    }

    & (Join-Path $Root "scripts\install-windows.ps1") -GamePath $GamePath
    & (Join-Path $Root "scripts\install-watcher-windows.ps1")
    Write-Host "Done. Open cbrew Tracker from the notification area next to the clock."
    Write-Log "OK    install finished"
} catch {
    Write-Fail $_.Exception.Message
    exit 1
}
