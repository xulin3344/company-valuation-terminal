@echo off
setlocal
cd /d "%~dp0backend"
if exist "%~dp0backend\venv\Scripts\python.exe" (
    "%~dp0backend\venv\Scripts\python.exe" -m uvicorn app.api.main:app --port 8000 --host 127.0.0.1 --reload
) else if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -m uvicorn app.api.main:app --port 8000 --host 127.0.0.1 --reload
) else (
    python -m uvicorn app.api.main:app --port 8000 --host 127.0.0.1 --reload
)
endlocal
