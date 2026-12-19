@echo off
setlocal
title HeteroSync - Local console
cd /d "%~dp0"
set PYTHONUTF8=1
py -3.12 -m heterosync.desk
if errorlevel 1 pause
endlocal
