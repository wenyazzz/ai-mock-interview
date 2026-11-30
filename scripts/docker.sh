#!/usr/bin/env bash
set -euo pipefail
task_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$task_root"
command -v docker >/dev/null || { printf '请先安装并启动 Docker。\n'; exit 1; }
docker info >/dev/null 2>&1 || { printf 'Docker 尚未启动，请启动后重试。\n'; exit 1; }
python3 scripts/configure-docker.py
docker compose up -d --wait postgres redis
docker compose build api worker web
docker compose up -d --wait
printf '\nDocker 服务已就绪。查看状态：docker compose ps\n'
printf '停止服务：docker compose stop（数据会保留）。\n'
