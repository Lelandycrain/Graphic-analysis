@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

REM ============================================================
REM  统一启动入口（内网 / 外网 二选一）
REM
REM    run_server.bat            内网：只起后端（同 Wi-Fi 手机可访问）
REM    run_server.bat lan        同上（显式写法）
REM    run_server.bat wan        外网：起 Cloudflare 隧道 + 后端（强制口令）
REM    run_server.bat lan --port 8100     其它参数原样传给 app_server.py
REM
REM  旧的 run_app_server.bat / run_cloudflared.bat 仍可用（内部转调本文件）
REM ============================================================

set "MODE=%~1"
if /I "%MODE%"=="wan" goto :wan
if /I "%MODE%"=="lan" shift
set "MODE=lan"
goto :lan

REM ---------------- 内网 ----------------
:lan
echo.
echo [内网模式] 启动 app_server.py（手机需与电脑同一个 Wi-Fi）
echo             地址：终端会打印 http://192.168.x.x:8000/
call :find_python || exit /b 1
"%PY%" app_server.py %*
echo.
echo 服务已停止（或启动失败）。按任意键关闭。
pause
exit /b 0

REM ---------------- 外网 ----------------
:wan
shift
where cloudflared >nul 2>nul
if errorlevel 1 (
  if not exist "cloudflared.exe" (
    echo [x] 没找到 cloudflared.exe
    echo     方式一（推荐）：下载到本目录（约 50MB）
    echo       curl.exe -L -o cloudflared.exe https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
    echo     方式二：winget install Cloudflare.cloudflared
    pause
    exit /b 1
  )
  set "CF=cloudflared.exe"
) else (
  set "CF=cloudflared"
)
"%CF%" --version >nul 2>nul
if errorlevel 1 (
  echo [x] cloudflared 无法运行（下载不完整或被拦截），请重新下载 windows-amd64 版本。
  pause
  exit /b 1
)

REM 公网必须口令：否则等于把「能执行命令」的接口裸奔
if "%APP_TOKEN%"=="" (
  echo 公网模式需要口令（APP_TOKEN）。请输入一个长随机串：
  set /p APP_TOKEN=
)
if "%APP_TOKEN%"=="" (
  echo [x] 口令为空，已取消（这是安全限制，不是 bug）。
  pause
  exit /b 1
)
call :find_python || exit /b 1

echo.
echo [1/2] 启动 cloudflared 隧道（新窗口打印 https://xxx.trycloudflare.com）...
start "cloudflared" "%CF%" tunnel --url http://localhost:8000
timeout /t 4 >nul
echo [2/2] 启动后端（公网模式，端口 8000；口令已设置）...
"%PY%" app_server.py --public %*
echo.
echo 后端已停止。记得关闭 cloudflared 窗口。
pause
exit /b 0

REM ---------------- 找 Python ----------------
:find_python
where py >nul 2>nul
if errorlevel 1 (
  where python >nul 2>nul
  if errorlevel 1 (
    echo [x] 没找到 Python，请先安装 Python 3.10+ 并勾选 "Add to PATH"
    pause
    exit /b 1
  )
  set "PY=python"
) else (
  set "PY=py"
)
exit /b 0
