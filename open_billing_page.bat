@echo off
rem Double-click this file to open the billing page.
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (python main.py --ui) else (py main.py --ui)
if errorlevel 1 pause
