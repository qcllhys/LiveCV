#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${LIVECV_PYTHON:-python3}"
PORT="${LIVECV_SMOKE_PORT:-8012}"
DATABASE_PATH="/tmp/livecv-v1.3-smoke-${PORT}.db"
RESPONSIBILITY_PATH="/tmp/livecv-v1.3-responsibility-${PORT}"
LOG_PATH="/tmp/livecv-v1.3-smoke-${PORT}.log"

cd "$ROOT_DIR/backend"
LIVECV_DATABASE_PATH="$DATABASE_PATH" \
  LIVECV_RESPONSIBILITY_DIR="$RESPONSIBILITY_PATH" \
  "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" \
  >"$LOG_PATH" 2>&1 &
SERVER_PID=$!

cleanup() {
  kill "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
    break
  fi
  sleep 0.2
done

HEALTH="$(curl -fsS "http://127.0.0.1:${PORT}/health")"
DRAFT="$(
  curl -fsS -H "Content-Type: application/json" \
    -d '{"name":"对话候选人","target_role":"后端工程师"}' \
    "http://127.0.0.1:${PORT}/api/resume-drafts"
)"
DRAFT_ID="$(printf "%s" "$DRAFT" | jq -r ".id")"
for CONTENT in \
  "我叫对话候选人，目标岗位是后端工程师" \
  "我负责 Python API 开发，把接口延迟降低了 30%" \
  "我用 FastAPI 和 Redis 重构服务，吞吐提升到每秒 1000 请求"; do
  curl -fsS -H "Content-Type: application/json" \
    -d "$(jq -nc --arg content "$CONTENT" '{content:$content}')" \
    "http://127.0.0.1:${PORT}/api/resume-drafts/${DRAFT_ID}/messages" >/dev/null
done
DRAFT_FINAL="$(
  curl -fsS -X POST \
    "http://127.0.0.1:${PORT}/api/resume-drafts/${DRAFT_ID}/finalize"
)"
CANDIDATE="$(
  curl -fsS -H "Content-Type: application/json" \
    -d '{"name":"烟雾测试候选人","target_role":"AI 工程师","resume_text":"烟雾测试候选人\n项目经历\n我负责使用 FastAPI、SQLite FTS5 和 RAG 开发可对话简历，完成流式接口并让响应延迟降低 30%。\n专业技能\nPython、FastAPI、SQLite、Docker、RAG"}' \
    "http://127.0.0.1:${PORT}/api/candidates"
)"
CANDIDATE_ID="$(printf "%s" "$CANDIDATE" | jq -r ".id")"

SEARCH="$(
  curl -fsS -H "Content-Type: application/json" \
    -d '{"query":"FastAPI RAG","limit":3}' \
    "http://127.0.0.1:${PORT}/api/candidates/${CANDIDATE_ID}/knowledge/search"
)"
CHAT="$(
  curl -fsS -H "Content-Type: application/json" \
    -d '{"question":"你在项目中负责什么？"}' \
    "http://127.0.0.1:${PORT}/api/candidates/${CANDIDATE_ID}/chat"
)"
DIAGNOSIS="$(
  curl -fsS -H "Content-Type: application/json" \
    -d "{\"candidate_id\":\"${CANDIDATE_ID}\",\"question\":\"如何优化性能？\",\"answer\":\"我负责分析接口瓶颈，使用缓存和流式响应，最终把延迟降低 30%，并补充压测验证。\"}" \
    "http://127.0.0.1:${PORT}/api/diagnoses"
)"
SESSION="$(
  curl -fsS -H "Content-Type: application/json" \
    -d "{\"candidate_id\":\"${CANDIDATE_ID}\",\"interview_type\":\"job\",\"jd_text\":\"招聘 AI 工程师，要求 Python、FastAPI、RAG 和性能优化经验\",\"difficulty\":\"hard\",\"question_count\":1}" \
    "http://127.0.0.1:${PORT}/api/interviews"
)"
SESSION_ID="$(printf "%s" "$SESSION" | jq -r ".id")"
curl -fsS -H "Content-Type: application/json" \
  -d '{"answer":"我负责核心设计，比较方案后完成实现，最终将延迟降低 30%。"}' \
  "http://127.0.0.1:${PORT}/api/interviews/${SESSION_ID}/answers" >/dev/null
REPORT="$(curl -fsS "http://127.0.0.1:${PORT}/api/interviews/${SESSION_ID}/report")"
AUDIT="$(curl -fsS "http://127.0.0.1:${PORT}/api/responsibility/audit/verify")"

printf "%s" "$HEALTH" | jq -e '.status == "ok"' >/dev/null
printf "%s" "$SEARCH" | jq -e '.items | length > 0' >/dev/null
printf "%s" "$CHAT" | grep -q '"type": "done"'
printf "%s" "$DIAGNOSIS" | jq -e '.score >= 0' >/dev/null
printf "%s" "$REPORT" | jq -e '.answered_count == 1' >/dev/null
printf "%s" "$REPORT" | jq -e '.interview_type == "job" and (.agents | length == 2)' >/dev/null
printf "%s" "$DRAFT_FINAL" | jq -e '.candidate.chunk_count > 0' >/dev/null
printf "%s" "$AUDIT" | jq -e '.valid == true and .event_count > 0' >/dev/null

echo "LiveCV HTTP 烟雾测试通过：草稿 / Agent / RAG / SSE / JD 面试 / 报告 / 责任链"
