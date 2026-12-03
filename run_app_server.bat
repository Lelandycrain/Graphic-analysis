@echo off
chcp 65001 >nul
REM ============================================================
REM  Compat shell: old filename kept so docs/shortcuts still work.
REM  Real logic lives in run_server.bat (LAN mode).
REM  For WAN use: run_server.bat wan   or   run_cloudflared.bat
REM ============================================================
call "%~dp0run_server.bat" lan %*


