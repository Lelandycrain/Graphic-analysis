@echo off
chcp 65001 >nul
REM ============================================================
REM  兼容壳：保留旧文件名（文档/快捷方式仍可用）
REM  实际逻辑已合并到 run_server.bat（外网模式）
REM  内网请用：run_server.bat  或  run_app_server.bat
REM ============================================================
call "%~dp0run_server.bat" wan %*


REM ============================================================
REM  公网模式：本机跑后端 + Cloudflare 隧道出 HTTPS
REM  前置：
REM    1) cloudflared.exe 放在本目录或 PATH（winget install Cloudflare.cloudflared）
REM    2) 必须设置 APP_TOKEN（公网无鉴权 = 开放远程命令执行）
REM  用法：双击本文件 → 记下隧道窗口里的 https://xxx.trycloudflare.com
REM        → 填到网页/APP 的「服务器地址」
REM ============================================================

where cloudflared >nul 2>nul
if errorlevel 1 (
  if not exist "cloudflared.exe" (
    echo [x] 没找到 cloudflared.exe
    echo.
    echo     方式一（推荐，本仓库已自带请跳过）：
    echo       仓库根目录应有 cloudflared.exe；若没有，用下面命令下载：
    echo       curl.exe -L -o cloudflared.exe https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
    echo     方式二：winget install Cloudflare.cloudflared
    echo     方式三：手动从 https://github.com/cloudflare/cloudflared/releases 下载 windows-amd64.exe
    echo           重命名为 cloudflared.exe 放到本目录（注意：必须下载完整，约 50MB）
    pause
    exit /b 1
  )
  set "CF=cloudflared.exe"
) else (
  set "CF=cloudflared"
)

REM 完整性自检：下载不完整/被杀软拦截时，这里会给出明确提示（而不是隧道一闪而过）
"%CF%" --version >nul 2>nul
if errorlevel 1 (
  echo [x] cloudflared 无法运行（文件可能下载不完整或被拦截）
  echo     请重新下载 windows-amd64 版本（约 50MB）到本目录，或改用 winget 安装。
  pause
  exit /b 1
)

if "%APP_TOKEN%"=="" (
  echo 公网模式需要口令（APP_TOKEN）。请输入一个长随机串：
  set /p APP_TOKEN=
)
if "%APP_TOKEN%"=="" (
  echo [x] 口令为空，已取消（这是安全限制，不是 bug）。
  pause
  exit /b 1
)

where py >nul 2>nul
if errorlevel 1 (
  where python >nul 2>nul
  if errorlevel 1 (
    echo [x] 没找到 Python
    pause
    exit /b 1
  )
  set "PYEXE=python"
) else (
  set "PYEXE=py"
)

echo.
echo [1/2] 启动 cloudflared 隧道（新窗口会打印公网地址）...
start "cloudflared" "%CF%" tunnel --url http://localhost:8000
timeout /t 4 >nul

echo [2/2] 启动后端（公网模式，端口 8000；口令已设置）...
"%PYEXE%" app_server.py --public

echo.
echo 后端已停止。记得关闭 cloudflared 窗口。
pause
