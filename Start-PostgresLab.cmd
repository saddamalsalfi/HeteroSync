@echo off
setlocal
title HeteroSync - Disposable PostgreSQL lab
cd /d "%~dp0"
set PYTHONUTF8=1
py -3.12 -B scripts\postgres_lab.py --port 55432
if errorlevel 1 pause
endlocal
