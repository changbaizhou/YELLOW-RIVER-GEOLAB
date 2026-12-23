@echo off
cd /d "%~dp0"
if exist runtime\python.exe (
  runtime\python.exe -I -B -X utf8 app.py
) else (
  .venv\Scripts\python.exe -I -B -X utf8 app.py
)
if errorlevel 1 pause
