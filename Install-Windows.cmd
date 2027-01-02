@echo off
REM Double-click this to install (or repair) the tracker. Nothing to type.
REM
REM A Pokemon TCG Live update removes the tracker, and the tracker puts itself back. Run
REM this again only if it ever tells you it could not.
REM
REM -ExecutionPolicy Bypass applies to this one process only; it does not change any
REM machine setting. It is needed because the default policy blocks local .ps1 files.

title cbrew Tracker - Install

REM Double-clicked consoles exit automatically. Keep failures visible for diagnosis.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" %*
set RC=%ERRORLEVEL%
if not "%RC%"=="0" pause
exit /b %RC%
