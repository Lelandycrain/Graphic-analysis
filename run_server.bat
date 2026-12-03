@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

REM ============================================================
REM  Review backend launcher (double-click shows a menu)
REM
REM    double click              -> menu (lan / wan / check / open)
REM    run_server.bat lan        -> LAN only
REM    run_server.bat wan        -> Cloudflare tunnel + backend (APP_TOKEN required)
REM    run_server.bat check      -> environment self-check
REM    run_server.bat open       -> open http://127.0.0.1:8000/
REM    run_server.bat lan --port 8100   -> extra args passed to app_server.py
REM
REM  Old names still work: run_app_server.bat / run_cloudflared.bat
REM ============================================================

REM ---------------- 解析参数（顺序无关，非关键字都当 app_server 参数） ----------------
set "MODE="
set "ARGS="
:collect
if "%~1"=="" goto :collected
set "A=%~1"
if /I "!A!"=="wan"   (set "MODE=wan"   & shift & goto :collect)
if /I "!A!"=="lan"   (set "MODE=lan"   & shift & goto :collect)
if /I "!A!"=="check" (set "MODE=check" & shift & goto :collect)
if /I "!A!"=="open"  (set "MODE=open"  & shift & goto :collect)
set "ARGS=!ARGS! !A!"
shift
goto :collect

:collected
if not defined MODE goto :menu
if /I "!MODE!"=="wan"   goto :wan
if /I "!MODE!"=="lan"   goto :lan
if /I "!MODE!"=="check" goto :check
if /I "!MODE!"=="open"  goto :open
goto :menu

REM ---------------- 双击菜单 ----------------
:menu
echo.
echo ============================================================
echo   复盘后端 · 启动方式
echo ============================================================
echo    1. 内网   - 只起后端，同 Wi-Fi 的手机/平板可访问（最常用）
echo    2. 外网   - Cloudflare 隧道 + 后端（必须设 APP_TOKEN）
echo    3. 自检   - 只检查 Python / cloudflared / 8000 端口，不启动
echo    4. 打开   - 用本机浏览器打开已运行的服务
echo    0. 退出
echo.
echo    提示：外网模式同时也能被内网访问，只需跑这一个。
echo ------------------------------------------------------------
set "SEL="
set /p "SEL=请输入序号后回车（默认 1 内网）："
if not defined SEL set "SEL=1"
if "!SEL!"=="2" goto :wan
if "!SEL!"=="3" goto :check
if "!SEL!"=="4" goto :open
if "!SEL!"=="0" exit /b 0
goto :lan

REM ---------------- 内网 ----------------
:lan
echo.
echo [内网模式] 启动 app_server.py（手机需与电脑同一个 Wi-Fi）
echo             启动后会打印 http://192.168.x.x:8000/
call :find_python
if errorlevel 1 goto :end_pause
"%PY%" app_server.py!ARGS!
echo.
echo 服务已停止（或启动失败）。
goto :end_pause

REM ---------------- 外网 ----------------
:wan
echo.
echo [外网模式] Cloudflare 隧道 + 后端（--public）
where cloudflared >nul 2>nul
if errorlevel 1 (
  if not exist "cloudflared.exe" (
    echo [x] 没找到 cloudflared.exe（外网模式需要）
    echo     下载到本目录（约 50MB）：
    echo       curl.exe -L -o cloudflared.exe https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
    echo     或：winget install Cloudflare.cloudflared
    goto :end_pause
  )
  set "CF=cloudflared.exe"
) else (
  set "CF=cloudflared"
)
"%CF%" --version >nul 2>nul
if errorlevel 1 (
  echo [x] cloudflared 无法运行（下载不完整或被拦截），请重新下载 windows-amd64 版本。
  goto :end_pause
)

REM 公网必须口令：否则等于把「能执行命令」的接口裸奔
if "%APP_TOKEN%"=="" (
  echo 公网模式需要口令（APP_TOKEN）。请输入一个长随机串（输入时不显示）：
  set /p APP_TOKEN=
)
if "%APP_TOKEN%"=="" (
  echo [x] 口令为空，已取消（这是安全限制，不是 bug）。
  goto :end_pause
)
call :find_python
if errorlevel 1 goto :end_pause

echo.
echo [1/2] 启动 cloudflared 隧道（新窗口会打印 https://xxx.trycloudflare.com）...
start "cloudflared" "%CF%" tunnel --url http://localhost:8000
timeout /t 4 >nul
echo [2/2] 启动后端（公网模式，端口 8000；口令已设置，内网访问也要填同一口令）...
"%PY%" app_server.py --public!ARGS!
echo.
echo 后端已停止。记得关闭 cloudflared 窗口。
goto :end_pause

REM ---------------- 环境自检 ----------------
:check
echo.
echo [自检] 不启动服务，只检查依赖与端口
call :find_python
if errorlevel 1 goto :end_pause
"%PY%" -c "import sys;print('    Python     :', sys.version.split()[0])"
"%PY%" -c "import requests, pandas;print('    deps       : requests/pandas OK')" 2>nul || echo     deps       : 缺（先 pip install -r requirements.txt）
where cloudflared >nul 2>nul
if errorlevel 1 (
  if exist "cloudflared.exe" (echo     cloudflared: 本目录有 cloudflared.exe) else (echo     cloudflared: 未找到 ^(仅外网模式需要^))
) else (
  echo     cloudflared: 已在 PATH
)
netstat -ano | findstr ":8000" | findstr "LISTENING" >nul
if errorlevel 1 (echo     端口 8000  : 空闲) else (echo     端口 8000  : 已被占用 ^(可能已在运行^))
if defined APP_TOKEN (echo     APP_TOKEN  : 已设置) else (echo     APP_TOKEN  : 未设置 ^(外网模式会强制要求^))
where git >nul 2>nul && (echo     git        : 可用) || (echo     git        : 未找到)
echo.
goto :end_pause

REM ---------------- 打开页面 ----------------
:open
netstat -ano | findstr ":8000" | findstr "LISTENING" >nul
if errorlevel 1 (
  echo [x] 8000 端口没有服务在跑，请先选 1（内网）或 2（外网）启动。
  goto :end_pause
)
echo 正在打开 http://127.0.0.1:8000/ ...
start "" http://127.0.0.1:8000/
goto :end_pause

REM ---------------- 找 Python ----------------
:find_python
where py >nul 2>nul
if errorlevel 1 (
  where python >nul 2>nul
  if errorlevel 1 (
    echo [x] 没找到 Python，请先安装 Python 3.10+ 并勾选 "Add to PATH"
    exit /b 1
  )
  set "PY=python"
) else (
  set "PY=py"
)
exit /b 0

:end_pause
echo.
pause
exit /b 0
