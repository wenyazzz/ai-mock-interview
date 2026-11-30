#!/usr/bin/env bash
set -euo pipefail
task_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$task_root"
python3 scripts/configure-docker.py
docker compose up -d --wait postgres redis
cd "$task_root/backend"
uv sync --frozen
export TASK_BACKEND=celery
uv run --frozen alembic upgrade head

# 直接管理实际服务 PID；API 热重载、worker 和 beat 各自处理其子进程退出。
task_api_pid=""
task_worker_pid=""
task_beat_pid=""
task_web_pid=""
task_worker_name="interview-dev-$$@localhost"
task_runtime="$(mktemp -d "${TMPDIR:-/tmp}/mock-interview-dev.XXXXXX")"
cleanup() {
  task_status=$?
  trap - EXIT INT TERM
  for task_pid in "$task_web_pid" "$task_api_pid" "$task_beat_pid" "$task_worker_pid"; do
    if [[ -n "$task_pid" ]]; then
      kill "$task_pid" 2>/dev/null || true
    fi
  done
  wait 2>/dev/null || true
  rm -rf "$task_runtime"
  exit "$task_status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload --no-access-log &
task_api_pid=$!
.venv/bin/celery -A app.workers.celery_app:celery worker --loglevel=INFO --concurrency=2 \
  --hostname "$task_worker_name" &
task_worker_pid=$!
task_worker_ready=false
for task_attempt in {1..15}; do
  kill -0 "$task_worker_pid" "$task_api_pid" 2>/dev/null || break
  if .venv/bin/celery -A app.workers.celery_app:celery inspect ping \
    --destination "$task_worker_name" --timeout 2 >/dev/null 2>&1; then
    task_worker_ready=true
    break
  fi
  sleep 1
done
if [[ "$task_worker_ready" == false ]]; then
  printf 'Celery worker 未能就绪，请检查 PostgreSQL、Redis 和 worker 日志。\n' >&2
  exit 1
fi
.venv/bin/celery -A app.workers.celery_app:celery beat --loglevel=INFO \
  --schedule "$task_runtime/celerybeat-schedule" --pidfile "$task_runtime/celerybeat.pid" &
task_beat_pid=$!
cd "$task_root/frontend"
pnpm install --frozen-lockfile
node node_modules/next/dist/bin/next dev --hostname 0.0.0.0 &
task_web_pid=$!
while kill -0 "$task_api_pid" "$task_worker_pid" "$task_beat_pid" "$task_web_pid" 2>/dev/null; do
  sleep 1
done
printf '开发服务已退出，正在停止本轮启动的其余进程。\n' >&2
exit 1
