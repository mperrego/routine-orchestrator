@echo off
REM Sets PY to the first of these that is there and runs on this computer (used by play.cmd and stop.cmd):
REM   1. this computer's own venv (since 2026-12-25)
REM   2. the old venv in the project folder, until it is removed: it runs only on the computer that built it
REM   3. python on PATH, enough for bootstrap.py to build number 1
set "PY="
call :try "%LOCALAPPDATA%\routine-orchestrator\venv\Scripts\python.exe"
call :try "%~dp0..\venv\Scripts\python.exe"
if not defined PY set "PY=python.exe"
exit /b 0

:try
if defined PY exit /b 0
if not exist "%~1" exit /b 0
"%~1" --version >nul 2>&1
if not "%ERRORLEVEL%"=="0" exit /b 0
set "PY=%~1"
exit /b 0
