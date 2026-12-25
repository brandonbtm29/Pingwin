@echo off
rem Runs Pingwin. Before each start it grabs updates from GitHub, and it
rem restarts Pingwin if it crashes. Close the window to stop it.
rem scripts\start_hidden.vbs runs this with no window (PINGWIN_HIDDEN=1).
title Pingwin
setlocal
cd /d "%~dp0.."
rem UTF-8 so emoji in role names and logs display correctly
chcp 65001 >nul
set PYTHONUTF8=1

:loop
call :update
".venv\Scripts\python.exe" -m pingwin
set CODE=%ERRORLEVEL%
if "%CODE%"=="2" goto settings_problem
if "%CODE%"=="4" goto already_running
if "%CODE%"=="5" (
    echo Pingwin was stopped.
    exit /b 0
)
if "%CODE%"=="3" (
    echo Restarting to install an update...
    timeout /t 2 /nobreak >nul
    goto loop
)
echo Pingwin stopped ^(exit code %CODE%^). Restarting in 15 seconds...
timeout /t 15 /nobreak >nul
goto loop

:already_running
if defined PINGWIN_HIDDEN exit /b 4
echo.
echo Pingwin is already running on this PC in another window, so this one won't start.
pause
exit /b 4

:settings_problem
if defined PINGWIN_HIDDEN (
    rem Nobody can see this window, so open a visible one that shows the problem.
    set PINGWIN_HIDDEN=
    start "Pingwin" "%~f0"
    exit /b 2
)
echo.
echo Pingwin stopped because of a settings problem ^(see the message above^).
echo Fix .env, config.toml or secrets.env, then run this again.
pause
exit /b 2

:update
if not exist ".git" exit /b 0
where git >nul 2>nul || exit /b 0
set BEFORE=
set AFTER=
for /f %%h in ('git rev-parse HEAD 2^>nul') do set BEFORE=%%h
git fetch --quiet 2>nul || goto update_offline
rem Get the newest signed release tag.
set TARGET=
for /f %%t in ('.venv\Scripts\python.exe -m pingwin.updater --target') do set TARGET=%%t
if not defined TARGET exit /b 0
git merge --ff-only --quiet %TARGET% 2>nul || call :rewritten
for /f %%h in ('git rev-parse HEAD 2^>nul') do set AFTER=%%h
if not "%BEFORE%"=="%AFTER%" (
    echo Updated to %AFTER:~0,7%. Installing...
    ".venv\Scripts\python.exe" -m pip install -e . -c constraints.txt --quiet --disable-pip-version-check
)
exit /b 0

:update_offline
echo Couldn't fetch updates from GitHub; starting the current version.
exit /b 0

:rewritten
rem GitHub's history was rewritten (for example to remove names). Follow it only if this PC's
rem version is on GitHub's list of replaced commits and nothing was changed here.
git show %TARGET%:.github/rewritten-commits.txt 2>nul | findstr /x /c:"%BEFORE%" >nul || goto rewritten_no
git diff --quiet HEAD 2>nul || goto rewritten_no
echo GitHub's history was tidied up; switching to it.
git reset --hard --quiet %TARGET%
exit /b 0
:rewritten_no
echo This PC's code differs from GitHub's, so it can't update by itself; starting the current version.
exit /b 0

rem Changing this file: an update replaces it while Windows is running it, and Windows carries on from the
rem same byte position. So the "call :update" and "git merge" lines must keep ending at the same position
rem in every version (tests/test_updater.py checks it). Lines after "git merge" can change freely.
