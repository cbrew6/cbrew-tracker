# Per-user tray registration. Never stop a process based on a script basename alone.
param([switch]$Stop, [switch]$Quiet, [switch]$UnregisterOnly)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "windows-common.ps1")
if (-not $UnregisterOnly) { $Python = Find-Python }
$Data = Join-Path $env:USERPROFILE ".ptcgl-tracker"
$Bin = Join-Path $Data "bin"
$Log = Join-Path $Data "watcher.log"
$Script = Join-Path $Bin "watch.py"
$Startup = [Environment]::GetFolderPath('Startup')
$Shortcut = Join-Path $Startup "cbrew Tracker Watcher.lnk"
$Programs = [Environment]::GetFolderPath('Programs')
$Manual = Join-Path $Programs "cbrew Tracker.lnk"
$Shell = New-Object -ComObject WScript.Shell

function Test-CbrewWatcher([string]$Line) {
    # 1.0.x and 2.x both include our full log path and an absolute script path.
    $pattern = '(?i)"[a-z]:\\[^"]*\\(?:scripts|bin)\\watch\.py"\s+--log\s+"' +
               [regex]::Escape($Log) + '"(?:\s|$)'
    return $Line -match $pattern
}

if ($Stop -or $UnregisterOnly) {
    if (-not $UnregisterOnly) {
        & $Python (Join-Path $PSScriptRoot "deploy.py") --stop
        if ($LASTEXITCODE -ne 0) { throw "Could not request tracker shutdown." }
    }
    $tasks = Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {
        $_.TaskName -eq "CbrewTrackerWatcher" -or $_.TaskName -like "PtcglTracker*Watcher"
    }
    foreach ($task in $tasks) {
        $owned = @($task.Actions | Where-Object { Test-CbrewWatcher $_.Arguments })
        if ($owned.Count -ne 1 -or @($task.Actions).Count -ne 1) { continue }
        try {
            Unregister-ScheduledTask -TaskName $task.TaskName -TaskPath $task.TaskPath -Confirm:$false -ErrorAction Stop
        } catch {
            throw "Could not remove the old tracker login task. Retry once with the rights used for the old install."
        }
    }
    foreach ($file in @($Shortcut, $Manual) + @(Get-ChildItem -LiteralPath $Startup -Filter "*Tracker*Watcher.lnk" -ErrorAction SilentlyContinue |
            ForEach-Object { $_.FullName })) {
        if ((Test-Path -LiteralPath $file) -and (Test-CbrewWatcher ($Shell.CreateShortcut($file).Arguments))) {
            Remove-Item -LiteralPath $file -Force
        }
    }
    if ($UnregisterOnly) { return }
    $live = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" |
        Where-Object { Test-CbrewWatcher $_.CommandLine }
    foreach ($proc in $live) {
        $current = Get-Process -Id $proc.ProcessId -ErrorAction SilentlyContinue
        if ($current -and (Test-CbrewWatcher (Get-CimInstance Win32_Process -Filter "ProcessId=$($proc.ProcessId)").CommandLine)) {
            $current.Kill()
            if (-not $current.WaitForExit(5000)) { throw "The previous tracker is still running." }
        }
    }
    if (-not $Quiet) { Write-Host "Tracker stopped and login entries removed." }
    return
}

$Python = (& $Python -c "import sys;print(sys.executable)" | Select-Object -Last 1)
$PythonW = Join-Path (Split-Path $Python -Parent) "pythonw.exe"
if (-not (Test-Path -LiteralPath $PythonW)) { $PythonW = $Python }
$Relaunch = Join-Path $Bin "relaunch.py"
& $Python $Relaunch --check
if ($LASTEXITCODE -ne 0) { throw "The relauncher did not pass its startup test." }
[IO.File]::WriteAllLines((Join-Path $Data "relauncher.txt"), [string[]]@($PythonW,$Relaunch),
                         (New-Object System.Text.UTF8Encoding $false))
$Arguments = '"{0}" --log "{1}"' -f $Script,$Log
foreach ($file in @($Shortcut, $Manual)) {
    if ((Test-Path -LiteralPath $file) -and -not (Test-CbrewWatcher ($Shell.CreateShortcut($file).Arguments))) {
        throw "An unrelated shortcut already uses $file. Rename it before installing."
    }
    $link = $Shell.CreateShortcut($file)
    $link.TargetPath = $PythonW
    $link.Arguments = if ($file -eq $Shortcut) { "$Arguments --login" } else { "$Arguments --settings" }
    $link.WorkingDirectory = $Bin
    $link.Description = "cbrew Tracker"
    $link.Save()
}
# pythonw has no console. Hiding it also hides the first interactive Qt dialog.
$launch = @{ FilePath = $PythonW; ArgumentList = $Arguments; PassThru = $true }
if ($PythonW -eq $Python) { $launch.WindowStyle = 'Hidden' }
$process = Start-Process @launch
$ready = Join-Path $Data "tray.ready"
for ($i=0; $i -lt 100; $i++) {
    if ($process.HasExited) { break }
    if ((Test-Path -LiteralPath $ready) -and (Get-Content -LiteralPath $ready -Raw) -eq $process.Id) {
        Write-Step "Tracker is running. Open it from the tray or Start menu."
        return
    }
    Start-Sleep -Milliseconds 200
}
throw "Tracker did not confirm startup. Check .ptcgl-tracker\watcher.log and run setup again."
