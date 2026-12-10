@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Prefer a bundled runtime if present, otherwise use the system Python.
set "PYW=%~dp0runtime\python\Scripts\pythonw.exe"
if exist "%PYW%" goto run

set "PYW=pythonw"
where pythonw >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.10+ and make sure "pythonw" is on PATH.
    echo Or put a portable runtime at runtime\python\ under this folder.
    pause
    exit /b 1
)

:run
start "" "%PYW%" -m launcher.main
exit /b 0
