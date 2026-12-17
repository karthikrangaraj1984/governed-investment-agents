@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m breaks.cli reset
.venv\Scripts\python.exe -m lab.cli reset
