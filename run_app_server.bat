@echo off
chcp 65001 >nul
cd /d "%~dp0"
REM Compat shell (ASCII only). Real logic: run_server.bat -> scripts\run_server.py
call "%~dp0run_server.bat" lan %*



