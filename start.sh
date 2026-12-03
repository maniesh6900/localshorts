#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PY="backend/.venv/bin/python"

if [ ! -x "$PY" ]; then
  echo "Creating Python environment..."
  uv venv --python 3.12 backend/.venv
  uv pip install --python "$PY" -r backend/requirements.txt
fi

if [ ! -d frontend/node_modules ]; then
  echo "Installing frontend dependencies..."
  (cd frontend && npm install)
fi

echo "Starting API on http://127.0.0.1:8000"
(cd backend && .venv/bin/python run.py) &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT INT TERM

sleep 2
(cd frontend && npm run dev)
