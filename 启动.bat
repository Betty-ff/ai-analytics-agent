@echo off
chcp 65001 >nul
title BI AI Platform - Launcher
cd /d "%~dp0"

REM ---------- 0. Bypass system proxy for localhost ----------
REM    When a system proxy (Clash etc.) is enabled, Python 3.13's
REM    urllib.getproxies() ignores the "127.*" bypass list, so Gradio's
REM    local health check (http://127.0.0.1:7862/gradio_api/startup-events)
REM    gets routed through the proxy and fails with a 502. Forcing NO_PROXY
REM    makes httpx/curl hit 127.0.0.1 and localhost directly.
set "NO_PROXY=localhost,127.0.0.1"
set "no_proxy=localhost,127.0.0.1"

echo.
echo ============================================
echo    E-commerce BI AI Platform  -  Launcher
echo ============================================
echo.

REM ---------- 1. Check Ollama ----------
curl -s -m 3 http://localhost:11434/api/tags >nul 2>&1
if errorlevel 1 goto :ollama_warn
echo [1/3] Ollama service is running.
goto :ollama_done

:ollama_warn
echo [1/3] [WARN] Ollama is NOT running.
echo             Chat / Multimodal / Report tabs will fail.
echo             Please start Ollama first, then run this again.
echo.
timeout /t 4 >nul

:ollama_done

REM ---------- 2. Locate a usable Python ----------
echo [2/3] Looking for a Python with gradio installed...
set "PYEXE="

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "import gradio, pandas, sklearn" >nul 2>&1
    if not errorlevel 1 set "PYEXE=%~dp0.venv\Scripts\python.exe"
)

if not defined PYEXE call :probe

if not defined PYEXE goto :no_python

echo       Interpreter: %PYEXE%
"%PYEXE%" -c "import sys;print('       Version   :', sys.version)"
goto :check_port

REM Walk every python on PATH, skipping the Microsoft Store stub.
:probe
for /f "delims=" %%I in ('where python 2^>nul') do call :try_one "%%I"
exit /b 0

:try_one
set "CAND=%~1"
echo %CAND% | find /i "WindowsApps" >nul 2>&1 && exit /b 0
if not defined PYEXE (
    "%CAND%" -c "import gradio, pandas, sklearn" >nul 2>&1
    if not errorlevel 1 set "PYEXE=%CAND%"
)
exit /b 0

:no_python
echo.
echo [ERROR] No Python with gradio found.
echo.
echo         Run this in a terminal, then retry:
echo             pip install -r requirements.txt
echo.
pause
exit /b 1

REM ---------- 3. Free the port if occupied ----------
:check_port
netstat -ano | findstr ":7862" | findstr "LISTENING" >nul 2>&1
if errorlevel 1 goto :launch
echo.
echo [WARN] Port 7862 is busy. Trying to free it...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":7862" ^| findstr "LISTENING"') do taskkill /PID %%P /F >nul 2>&1
timeout /t 2 >nul

REM ---------- 4. Launch ----------
:launch
echo [3/3] Starting web server, first model load takes 30-60s...
echo.
echo ------------------------------------------------------------
echo    After start, open in browser:  http://127.0.0.1:7862
echo    To stop: press Ctrl+C here, or double-click close.bat (关闭.bat)
echo ------------------------------------------------------------
echo.

"%PYEXE%" app.py

echo.
echo ------------------------------------------------------------
echo    Service stopped.
echo ------------------------------------------------------------
pause