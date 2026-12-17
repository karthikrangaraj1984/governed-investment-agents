@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m streamlit run lab_app.py --server.port 8502
