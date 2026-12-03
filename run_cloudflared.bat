@echo off
chcp 65001 >nul
REM ============================================================
REM  Compat shell: old filename kept so docs/shortcuts still work.
REM  Real logic lives in run_server.bat (WAN mode).
REM  For LAN use: run_server.bat   or   run_app_server.bat
REM ============================================================
call "%~dp0run_server.bat" wan %*

