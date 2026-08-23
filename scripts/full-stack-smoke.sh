#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${LIVECV_PYTHON:-python3}"
API_PORT="${LIVECV_STACK_API_PORT:-8000}"
WEB_PORT="${LIVECV_STACK_WEB_PORT:-3135}"
RUN_DIR="$(mktemp -d /tmp/livecv-v1.3-stack-XXXXXX)"
API_LOG="$RUN_DIR/backend.log"
WEB_LOG="$RUN_DIR/web.log"

# Next.js rewrites are compiled by `npm run build`. The checked production
# artifact uses the local-development default 127.0.0.1:8000; Docker builds
# explicitly compile http://backend:8000 instead.
if [[ "$API_PORT" != "8000" ]]; then
  echo "全栈测试要求 API 端口为 8000；其他端口需先用相同地址重新构建 Next.js。" >&2
  exit 2
fi

LIVECV_DATABASE_PATH="$RUN_DIR/livecv.db" \
  LIVECV_RESPONSIBILITY_DIR="$RUN_DIR/responsibility" \
  "$PYTHON_BIN" -m uvicorn app.main:app \
  --app-dir "$ROOT_DIR/backend" --host 127.0.0.1 --port "$API_PORT" \
  >"$API_LOG" 2>&1 &
API_PID=$!

(
  cd "$ROOT_DIR/web"
  LIVECV_BACKEND_INTERNAL_URL="http://127.0.0.1:${API_PORT}" \
    npm start -- -p "$WEB_PORT" >"$WEB_LOG" 2>&1
) &
WEB_PID=$!

cleanup() {
  kill "$WEB_PID" "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

wait_for_url() {
  local url="$1"
  local log_path="$2"
  for _ in $(seq 1 60); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep .25
  done
  echo "服务未就绪：$url" >&2
  sed -n '1,200p' "$log_path" >&2
  return 1
}

wait_for_url "http://127.0.0.1:${API_PORT}/health" "$API_LOG"
wait_for_url "http://127.0.0.1:${WEB_PORT}" "$WEB_LOG"

HTML="$(curl -fsS "http://127.0.0.1:${WEB_PORT}")"
HEALTH="$(curl -fsS "http://127.0.0.1:${WEB_PORT}/backend-api/health")"
CANDIDATES="$(curl -fsS "http://127.0.0.1:${WEB_PORT}/backend-api/api/candidates")"

printf "%s" "$HTML" | grep -q '<html lang="zh-CN"'
printf "%s" "$HEALTH" | jq -e '.status == "ok" and .version == "1.3.0"' >/dev/null
printf "%s" "$CANDIDATES" | jq -e '.items | type == "array"' >/dev/null

echo "LiveCV 全栈烟雾测试通过：Next.js 页面 / 同源代理 / FastAPI v1.3"
echo "临时测试产物：$RUN_DIR"
