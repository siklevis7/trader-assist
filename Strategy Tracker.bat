@echo off
title Strategy Tracker
cd /d "%~dp0"
echo Strategy Tracker - no input needed. Uses free public market data (internet connection required).
echo The dashboard opens in your browser when the run finishes.
echo.
".venv\Scripts\python.exe" -W ignore -m traderassist.tracker.run %*
echo.
echo This window closes in 30 seconds.
timeout /t 30 >nul
