@echo off
title Mic Locator
cd /d "%~dp0"

:: Python 3.12 is the working installation (3.11 has corrupted stdlib)
set PYTHON=C:\Users\steve\AppData\Local\Programs\Python\Python312\python.exe

if not exist "%PYTHON%" (
    echo Python 3.12 not found at %PYTHON%
    echo Trying default python...
    set PYTHON=python
)

echo Installing dependencies...
"%PYTHON%" -m pip install pyaudio numpy customtkinter --quiet 2>nul

echo.
echo Starting Mic Locator...
"%PYTHON%" main.py
pause
