@echo off
setlocal EnableExtensions

rem  Console -> UTF-8 so the Chinese output of the Python scripts shows correctly.
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"

rem ============================================================
rem  Pull reader feedback from the public site into work\feedback\.
rem
rem  MUST stay pure ASCII: cmd.exe reads .cmd using the OEM code page,
rem  so any non-ASCII byte shreds the whole script.
rem  (Chinese file name is fine - only the CONTENT must be ASCII.)
rem
rem  What it does (tools\fetch_feedback.py):
rem    1) reads the endpoint from content\_meta\site.yml   (base_url)
rem    2) reads the read key from work\.secrets\feedback-key.txt
rem    3) pulls ALL reports from the server (state=all) and saves the
rem       ones not yet on disk as work\feedback\inbox\<time>-<page>.md
rem
rem  No server-side marking: handled/not-handled is decided ONLY by the
rem  local folders (inbox = open, done = archived). De-dup is by report id,
rem  so pulling never duplicates and never loses a report.
rem
rem  One-time setup: tools\setup_feedback_cloud.py
rem  (creates the KV inbox and the read key; needs a Cloudflare API token)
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

if not exist "%HERE%tools\fetch_feedback.py" goto nosrc

echo.
echo [1/1] fetch reader feedback ...
"%PY%" "%HERE%tools\fetch_feedback.py"

echo.
echo Reports: %HERE%work\feedback\inbox\
echo (fix the text in the report, then move the .md into work\feedback\done\)
goto end

:nosrc
echo.
echo [ERROR] tools\fetch_feedback.py not found. Run this file from the project root.
goto end

:nopy
echo.
echo [ERROR] Python not found: %PY%
goto end

:end
if /i not "%1"=="/nopause" pause
