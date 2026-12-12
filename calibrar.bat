@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m src.gui.calibrador
if errorlevel 1 pause
