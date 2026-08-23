#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${LIVECV_PYTHON:-python3}"

echo "启动 LiveCV 后端：http://localhost:8000"
(
  cd "$ROOT_DIR/backend"
  "$PYTHON_BIN" -m uvicorn app.main:app --reload --port 8000
) &
BACKEND_PID=$!

echo "启动 LiveCV 前端：http://localhost:3000"
(
  cd "$ROOT_DIR/web"
  npm run dev
) &
WEB_PID=$!

cleanup() {
  kill "$BACKEND_PID" "$WEB_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
wait
