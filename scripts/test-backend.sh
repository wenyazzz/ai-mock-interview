#!/usr/bin/env bash
set -euo pipefail
task_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command -v uv >/dev/null || { printf '请先安装 uv。\n' >&2; exit 1; }
command -v python3 >/dev/null || { printf '请先安装 Python 3。\n' >&2; exit 1; }

# 不读取日常 DATABASE_URL、REDIS_URL 或 Compose .env。
if [[ -n "${TEST_DATABASE_URL:-}" || -n "${TEST_REDIS_URL:-}" ]]; then
  if [[ -z "${TEST_DATABASE_URL:-}" || -z "${TEST_REDIS_URL:-}" ]]; then
    printf '使用已有测试服务时，必须同时指定 TEST_DATABASE_URL 和 TEST_REDIS_URL。\n' >&2
    exit 1
  fi
  python3 - <<'PY'
import os
from urllib.parse import unquote, urlsplit

database = urlsplit(os.environ["TEST_DATABASE_URL"])
redis = urlsplit(os.environ["TEST_REDIS_URL"])
if (database.scheme != "postgresql+asyncpg" or not database.hostname
        or not unquote(database.path).removeprefix("/").endswith("_test")
        or database.query or database.fragment):
    raise SystemExit("TEST_DATABASE_URL 必须使用 postgresql+asyncpg 和以 _test 结尾的专用数据库，且不带查询参数。")
if (redis.scheme not in {"redis", "rediss"} or not redis.hostname
        or redis.path != "/15" or redis.query or redis.fragment):
    raise SystemExit("TEST_REDIS_URL 必须指向专用 Redis 的 /15，且不带查询参数。")
PY
fi

task_temp="$(mktemp -d "${TMPDIR:-/tmp}/mock-interview-tests.XXXXXX")"
task_project="interview-test-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
task_services_started=false
task_test_pid=""
task_compose=(docker compose --env-file /dev/null -p "$task_project" -f "$task_root/compose.test.yml")
cleanup() {
  task_status=$?
  trap - EXIT INT TERM
  if [[ -n "$task_test_pid" ]]; then
    kill "$task_test_pid" 2>/dev/null || true
    wait "$task_test_pid" 2>/dev/null || true
  fi
  if [[ "$task_services_started" == true ]]; then
    if ! "${task_compose[@]}" down --volumes --remove-orphans; then
      printf '测试容器清理失败，请检查临时 Compose 项目 %s。\n' "$task_project" >&2
      task_status=1
    fi
  fi
  rm -rf "$task_temp"
  exit "$task_status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ -z "${TEST_DATABASE_URL:-}" ]]; then
  command -v docker >/dev/null || { printf '请先安装并启动 Docker。\n' >&2; exit 1; }
  docker info >/dev/null 2>&1 || { printf 'Docker 尚未启动。\n' >&2; exit 1; }
  export TEST_POSTGRES_PASSWORD
  TEST_POSTGRES_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  task_services_started=true
  "${task_compose[@]}" up -d --wait --wait-timeout 60
  task_pg_address="$("${task_compose[@]}" port postgres 5432)"
  task_redis_address="$("${task_compose[@]}" port redis 6379)"
  export TEST_DATABASE_URL="postgresql+asyncpg://interview:${TEST_POSTGRES_PASSWORD}@${task_pg_address}/interview_test"
  export TEST_REDIS_URL="redis://${task_redis_address}/15"
fi

mkdir -p "$task_temp/work" "$task_temp/data"
cd "$task_temp/work"
export DATABASE_URL="$TEST_DATABASE_URL" REDIS_URL="$TEST_REDIS_URL"
export DATA_DIR="$task_temp/data" ENVIRONMENT=test MOCK_LLM=true TASK_BACKEND=disabled
export APP_SECRET_KEY="" APP_SECRET_KEY_FILE="$task_temp/data/.app-secret"
export LLM_BASE_URL="" LLM_API_KEY="" LLM_MODEL="" DEPTH_CALIBRATION_FILE=""

# 支持从仓库根目录或 backend 目录传入单个测试路径。
task_pytest_args=()
task_has_test_path=false
for task_argument in "$@"; do
  task_path="${task_argument%%::*}"
  if [[ "$task_argument" != -* && -e "$task_root/backend/$task_path" ]]; then
    task_argument="$task_root/backend/$task_argument"
    task_has_test_path=true
  elif [[ "$task_argument" != -* && -e "$task_root/$task_path" ]]; then
    task_argument="$task_root/$task_argument"
    task_has_test_path=true
  elif [[ "$task_path" = /* && -e "$task_path" ]]; then
    task_has_test_path=true
  fi
  task_pytest_args+=("$task_argument")
done
if [[ "$task_has_test_path" == false ]]; then
  if [[ $# -eq 0 ]]; then
    task_pytest_args=("$task_root/backend/tests")
  else
    task_pytest_args=("$task_root/backend/tests" "${task_pytest_args[@]}")
  fi
fi
uv run --project "$task_root/backend" --no-env-file --frozen pytest \
  -c "$task_root/backend/pyproject.toml" "${task_pytest_args[@]}" &
task_test_pid=$!
wait "$task_test_pid"
task_test_pid=""
