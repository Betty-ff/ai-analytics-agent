@echo off
chcp 65001 >nul
title BI AI Platform - FastAPI Launcher
cd /d "%~dp0.."

set "NO_PROXY=localhost,127.0.0.1"
set "no_proxy=localhost,127.0.0.1"

echo.
echo ============================================
echo    E-commerce BI AI Platform (Phase 3 FastAPI)
echo ============================================
echo.

set "PYEXE="
if exist "%~dp0..\.venv\Scripts\python.exe" (
    "%~dp0..\.venv\Scripts\python.exe" -c "import fastapi, uvicorn, pandas, sklearn" >nul 2>&1
    if not errorlevel 1 set "PYEXE=%~dp0..\.venv\Scripts\python.exe"
)
if not defined PYEXE (
    echo [ERROR] No Python with fastapi/uvicorn found in .venv.
    echo         Run: pip install -r requirements.txt
    pause
    exit /b 1
)

echo Using Python: %PYEXE%
echo Open browser: http://127.0.0.1:8000
echo API Docs    : http://127.0.0.1:8000/docs
echo.

"%PYEXE%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
