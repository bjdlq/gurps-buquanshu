@echo off
setlocal EnableExtensions
rem ============================================================
rem  Phone / LAN launcher for the static site + in-site editor.
rem  MUST stay pure ASCII: cmd.exe reads .cmd using the OEM code
rem  page, so any non-ASCII byte shreds the whole script.
rem  Starts preview_server.py with --lan so phones on the same
rem  WiFi can open the site. A 4-digit edit token is printed.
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

echo Starting LAN preview on port %PORT% ...
echo If Windows Firewall asks, click "Allow access".
echo
"%PY%" "%HERE%tools\preview_server.py" --lan --port %PORT%
goto :eof

:nobuild
echo [ERROR] site\index.htm not found. Run: python tools\build_site.py
pause
goto :eof

:noserver
echo [ERROR] tools\preview_server.py not found.
pause
goto :eof

:nopy
echo [ERROR] Python not found: %PY%
pause
goto :eof
