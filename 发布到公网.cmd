@echo off
setlocal EnableExtensions

rem  Console -> UTF-8 so the Chinese output of the Python scripts shows correctly.
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"

rem ============================================================
rem  Publish the static site to the public host (Cloudflare Pages).
rem
rem  MUST stay pure ASCII: cmd.exe reads .cmd using the OEM code page,
rem  so any non-ASCII byte shreds the whole script.
rem  (Chinese file name is fine - only the CONTENT must be ASCII.)
rem
rem  Double-click this file after editing content in the local editor.
rem    1) tools\check.py             full-library health check
rem    2) tools\build_site.py        content/ -> site/  (full rebuild)
rem    3) tools\pack_deploy.py       write work\dist\<name>.zip
rem    4) tools\deploy_cloudflare.py publish:
rem         - token found  -> uploads with wrangler (done, nothing else)
rem         - no token     -> prints the 3 manual upload steps
rem  One-time setup: put a Cloudflare API token in
rem      work\.secrets\cloudflare-token.txt
rem
rem  If step [4/4] fails: the FULL wrangler output is saved to
rem      work\reports\deploy-<timestamp>.log
rem  The most common cause is a half-installed npx cache (npx re-installs
rem  wrangler, about 40 MB, whenever wrangler ships a new version). Fix:
rem      Remove-Item "work\.npm-cache\_npx" -Recurse -Force
rem  then double-click this file again. deploy_cloudflare.py also performs
rem  this cleanup + one automatic retry by itself.
rem ============================================================

set "HERE=%~dp0"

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

if not exist "%HERE%tools\deploy_cloudflare.py" goto nosrc

echo.
echo [1/4] health check ...
"%PY%" "%HERE%tools\check.py"

echo.
echo [2/4] rebuild site from content ...
"%PY%" "%HERE%tools\build_site.py"
if errorlevel 1 goto buildfail

echo.
echo [3/4] pack deploy bundle ...
"%PY%" "%HERE%tools\pack_deploy.py"

echo.
echo [4/4] publish to the public host ...
"%PY%" "%HERE%tools\deploy_cloudflare.py"
if errorlevel 1 goto deployfail

echo.
echo Live site: https://gurps-buquanshu.pages.dev/
echo (open it on the phone and pull-to-refresh to get the new build)
goto end

:deployfail
echo.
echo ============================================================
echo [ERROR] step [4/4] FAILED - the site was NOT updated.
echo.
echo   Full wrangler output was saved to:
echo       work\reports\deploy-*.log      (newest file)
echo.
echo   Most common cause: half-installed npx cache.
echo   Fix (copy-paste into PowerShell, then double-click this file again):
echo       Remove-Item "work\.npm-cache\_npx" -Recurse -Force
echo.
echo   Still failing? Check that the token in
echo       work\.secrets\cloudflare-token.txt
echo   is still valid, and that the network can reach registry.npmjs.org.
echo   npm's own debug logs live in work\.npm-cache\_logs\
echo ============================================================
goto end

:buildfail
echo.
echo [ERROR] build_site.py failed - nothing was published.
goto end

:nosrc
echo.
echo [ERROR] tools\deploy_cloudflare.py not found. Run this file from the project root.
goto end

:nopy
echo.
echo [ERROR] Python not found: %PY%
goto end

:end
if /i not "%1"=="/nopause" pause
