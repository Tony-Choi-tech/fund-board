@echo off
chcp 65001 >nul
title fund-board
cd /d "%~dp0"
set PYTHONUTF8=1
python -m app
if errorlevel 1 pause
