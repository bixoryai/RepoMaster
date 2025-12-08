@echo off
REM ============================================================================
REM RepoMaster One-Click Launcher for Windows
REM ============================================================================
REM This script launches RepoMaster with proper UTF-8 encoding on Windows
REM Double-click this file or run from command line to start the application
REM ============================================================================

echo.
echo ====================================================================
echo RepoMaster Launcher
echo ====================================================================
echo.

REM Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH
    echo Please install Python 3.11+ from https://www.python.org/
    pause
    exit /b 1
)

REM Check if .env file exists
if not exist "configs\.env" (
    echo [WARNING] Configuration file not found!
    echo.
    echo Please run setup first:
    echo   1. Copy configs\env.example to configs\.env
    echo   2. Edit configs\.env with your API keys
    echo.
    pause
    exit /b 1
)

REM Kill any existing processes on port 8500
echo [INFO] Checking for existing RepoMaster instance on port 8500...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8500 ^| findstr LISTENING') do (
    echo [INFO] Found existing process on port 8500 (PID: %%a), stopping it...
    taskkill /F /PID %%a >nul 2>&1
)

REM Small delay to ensure port is released
timeout /t 2 /nobreak >nul 2>&1

echo [INFO] Starting RepoMaster...
echo [INFO] Port: 8500
echo [INFO] URL: http://localhost:8500
echo.
echo Press Ctrl+C to stop the server
echo ====================================================================
echo.

REM Launch with UTF-8 encoding support
python -X utf8 launcher.py --mode frontend --streamlit-port 8500

REM If the script exits, pause to show any error messages
if errorlevel 1 (
    echo.
    echo [ERROR] RepoMaster failed to start
    echo Check the error messages above
    pause
)
