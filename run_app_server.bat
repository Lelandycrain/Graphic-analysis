@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

REM ============================================================
REM  一键启动复盘后端（手机 APP / PWA 用）
REM  双击本文件即可；关闭窗口 = 停止服务
REM  需要口令时：先 set APP_TOKEN=你的口令 再运行本文件
REM ============================================================

echo.
echo [1/2] 检查 Python ...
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

echo [2/2] 启动 app_server.py（手机需与电脑同一个 Wi-Fi）
echo.
"%PY%" app_server.py %*
echo.
echo 服务已停止（或启动失败）。按任意键关闭窗口。
pause
