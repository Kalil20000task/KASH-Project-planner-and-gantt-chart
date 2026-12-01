@echo off
REM Double-click to start KASH: the website (Streamlit) and the Outlook/Teams service (API), each in its own window.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Virtual environment not found in %~dp0.venv
  pause
  exit /b 1
)
start "KASH website (keep open)" cmd /k ".venv\Scripts\python.exe -m streamlit run app.py"
start "KASH Outlook-Teams service (keep open)" cmd /k ".venv\Scripts\python.exe run_api.py"
echo Started. Website: http://localhost:8501   Service: https://localhost:3000
timeout /t 5 >nul
