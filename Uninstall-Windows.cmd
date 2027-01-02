@echo off
title cbrew Tracker - Uninstall
echo Close Pokemon TCG Live and its updater first.
echo This removes the tracker and keeps your history and preferences.
choice /C YN /M "Uninstall cbrew Tracker"
if errorlevel 2 exit /b 0
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\uninstall-windows.ps1"
set RC=%ERRORLEVEL%
if not "%RC%"=="0" pause
exit /b %RC%
