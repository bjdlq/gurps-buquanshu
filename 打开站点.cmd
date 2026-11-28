@echo off
setlocal EnableExtensions
rem ============================================================
rem  Local preview + in-site editor launcher for the static site.
rem  NOTE: this file MUST stay pure ASCII. cmd.exe reads .cmd files
rem  using the OEM code page, so any non-ASCII byte (even inside a
rem  rem comment) gets mis-decoded and shreds the whole script.
rem  The site path is derived from %~dp0, so no literal path needed.
rem  preview_server.py serves site/ AND exposes the /__edit/* API
rem  that the in-page editor uses to write changes back to content/.
rem ============================================================
set "HERE=%~dp0"
set "PORT=8899"

rem  Python resolution (no hard-coded user name, repo-friendly):
rem    1) per-user install:  %LOCALAPPDATA%\Programs\Python\Python312
rem    2) the `py` launcher   3) `python` on PATH
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%PY%" goto havepy
set "PY=py"
py -3 --version >nul 2>nul && goto havepy
set "PY=python"
python --version >nul 2>nul && goto havepy
goto nopy
:havepy

if not exist "%HERE%site\index.htm" goto nobuild
if not exist "%HERE%tools\preview_server.py" goto noserver

rem  already listening -> just open the browser
netstat -ano | findstr /r /c:"LISTENING.*:%PORT% " >nul 2>&1
if not errorlevel 1 goto open

echo Starting local preview + edit server on http://127.0.0.1:%PORT%/ ...
start "ftbqs-preview" /min "%PY%" "%HERE%tools\preview_server.py" --port %PORT%
rem  ping is a portable sleep (timeout.exe fails when stdin is redirected)
ping -n 3 127.0.0.1 >nul

:open
echo Opening http://127.0.0.1:%PORT%/index.htm
start "" "http://127.0.0.1:%PORT%/index.htm"
echo.
echo   Server window title : ftbqs-preview
echo   Stop the server     : close that minimized window
echo   This window closes by itself in ~8 seconds.
ping -n 9 127.0.0.1 >nul
exit /b 0

:noserver
echo [ERROR] Cannot find "%HERE%tools\preview_server.py"
pause
exit /b 1

:nobuild
echo [ERROR] Cannot find "%HERE%site\index.htm"
echo         Run build_site.py first.
pause
exit /b 1

:nopy
echo [ERROR] Python not found:
echo         %PY%
pause
exit /b 1
