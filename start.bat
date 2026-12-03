@echo off
setlocal
cd /d "%~dp0"

if not exist "backend\.venv\Scripts\python.exe" (
  echo Creating Python environment...
  uv venv --python 3.12 backend\.venv
  uv pip install --python backend\.venv\Scripts\python.exe -r backend\requirements.txt
)

if not exist "frontend\node_modules" (
  echo Installing frontend dependencies...
  pushd frontend
  call npm install
  popd
)

start "LocalShorts API" cmd /k "cd /d %~dp0backend && .venv\Scripts\python.exe run.py"
timeout /t 2 >nul
start "" http://localhost:5173
pushd frontend
call npm run dev
popd
