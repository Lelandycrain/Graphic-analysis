@echo off
chcp 65001 >nul
REM ============================================================
REM  兼容壳：保留旧文件名（文档/快捷方式仍可用）
REM  实际逻辑已合并到 run_server.bat（内网模式）
REM  外网请用：run_server.bat wan  或  run_cloudflared.bat
REM ============================================================
call "%~dp0run_server.bat" lan %*

