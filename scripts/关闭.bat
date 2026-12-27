@echo off
chcp 65001 >nul
title BI AI Platform - Stopper
cd /d "%~dp0.."

echo Stopping services on port 8000 (FastAPI) and 7862 (legacy Gradio)...
for %%P in (8000 7862) do (
    for /f "tokens=5" %%I in ('netstat -ano ^| findstr ":%%P" ^| findstr "LISTENING"') do (
        echo Killing PID %%I on port %%P
        taskkill /PID %%I /F >nul 2>&1
    )
)
echo Done.
pause
