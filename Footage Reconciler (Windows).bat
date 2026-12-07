@echo off
rem Double-click this file in File Explorer to start Footage Reconciler on Windows.
rem A black window opens and stays open while the app runs. Close it to quit.
setlocal
title Footage Reconciler
cd /d "%~dp0"

rem Find programs installed by winget (Windows' built-in installer), even before a restart.
set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%LOCALAPPDATA%\Microsoft\WindowsApps;%PATH%"

echo ==============================================
echo   Footage Reconciler
echo ==============================================

where ffmpeg >nul 2>nul
if errorlevel 1 goto :no_ffmpeg

rem Find Python 3.10 or newer: the "py" launcher first, then "python".
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto :have_python
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY goto :no_python
:have_python

rem One-time setup, redone automatically if missing or broken (e.g. the folder was moved).
".venv\Scripts\python.exe" -c "import sys, numpy, ctranslate2, tokenizers, huggingface_hub; v = sys.version_info; v < (3, 11) or __import__('winrt.windows.media.ocr'); v >= (3, 15) or __import__('rapidocr')" >nul 2>nul
if not errorlevel 1 goto :start
echo.
echo Setting up for first use. This needs an internet connection and takes about a minute...
if exist ".venv" rmdir /s /q ".venv"
%PY% -m venv .venv
if errorlevel 1 goto :setup_failed
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -e .
if errorlevel 1 goto :setup_failed
echo Setup complete.

:start
echo.
echo Starting... a page will open in your web browser.
echo Keep this window open while you use the app. Close it to quit.
echo.
".venv\Scripts\python.exe" -m footage_reconciler.web
echo.
echo The app has stopped.
pause
exit /b 0

:no_ffmpeg
echo.
echo ffmpeg isn't installed, and the app needs it to read audio.
echo Follow step 2 of README-Windows.md, then double-click this file again.
echo If you have just installed it, restart the computer and try again.
goto :fail

:no_python
echo.
echo Python 3.10 or newer isn't installed.
echo Follow step 2 of README-Windows.md, then double-click this file again.
echo If you have just installed it, restart the computer and try again.
goto :fail

:setup_failed
echo.
echo Setup failed. Check your internet connection and try again.
echo If it keeps failing, see "Troubleshooting" in README-Windows.md.
goto :fail

:fail
echo.
pause
exit /b 1
