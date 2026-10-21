@echo off
chcp 65001 >nul
title BI AI Platform - Stopper
cd /d "%~dp0"

echo.
echo ============================================
echo    Stop Service / Free Port 7862
echo ============================================
echo.

netstat -ano | findstr ":7862" | findstr "LISTENING" >nul 2>&1
if errorlevel 1 (
    echo [1/2] Port 7862 is free. Nothing to stop.
    echo.
    pause
    exit /b 0
)

echo [1/2] Found process listening on 7862:
echo.
netstat -ano | findstr ":7862" | findstr "LISTENING"
echo.
echo       Terminating...
echo.

for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":7862" ^| findstr "LISTENING"') do (
    echo       Killing PID %%P
    taskkill /PID %%P /F
)

timeout /t 2 >nul

echo.
echo [2/2] Verifying port state...
netstat -ano | findstr ":7862" | findstr "LISTENING" >nul 2>&1
if errorlevel 1 (
    echo       Port 7862 released. Service fully stopped.
) else (
    echo       [WARN] Port still in use. Please check manually.
)

echo.
echo ------------------------------------------------------------
echo    Note: Ollama runs as a separate background service.
echo          To exit it, right-click its tray icon and Quit.
echo ------------------------------------------------------------
echo.
pause