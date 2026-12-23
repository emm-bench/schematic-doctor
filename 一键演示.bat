@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Schematic Doctor - Auto Demo
echo.
echo   Starting auto demo...
echo   You will have 20 seconds to start screen recording.
echo.
"C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe" tools\demo.py
echo.
echo   Demo finished.
pause
