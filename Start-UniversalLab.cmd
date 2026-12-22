@echo off
setlocal
title HeteroSync - Disposable transfer lab
cd /d "%~dp0"
set PYTHONUTF8=1
py -3.12 -B scripts\postgres_lab.py --transfer --port 55433
if errorlevel 1 pause
endlocal
