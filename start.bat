@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PYW=%~dp0runtime\python\Scripts\pythonw.exe"
if exist "%PYW%" goto run
set "PYW=pythonw"

:run
start "" "%PYW%" -m launcher.main
exit /b 0
