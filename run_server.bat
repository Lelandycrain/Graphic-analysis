@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM ============================================================
REM  Launcher shell (ASCII only, on purpose).
REM  cmd reads .bat in fixed byte blocks; UTF-8 Chinese that
REM  straddles a block boundary gets split and executed as a
REM  command -> "'xxx' is not recognized". So: no Chinese here.
REM  All text/logic live in scripts\run_server.py
REM
REM    double click         -> menu (lan / wan / check / open)
REM    run_server.bat lan    run_server.bat wan
REM    run_server.bat check  run_server.bat open
REM    run_server.bat lan --port 8100   (extra args -> app_server.py)
REM ============================================================

where py >nul 2>nul
if errorlevel 1 goto :trypython
py "scripts\run_server.py" %*
goto :done

:trypython
where python >nul 2>nul
if errorlevel 1 goto :nopython
python "scripts\run_server.py" %*
goto :done

:nopython
echo [x] Python not found. Install Python 3.10+ and add it to PATH.
pause
exit /b 1

:done
