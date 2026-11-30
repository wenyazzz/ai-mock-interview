#!/usr/bin/env bash
set -euo pipefail
task_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$task_root"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.docker/bin:$PATH"
if ! command -v docker >/dev/null 2>&1; then
  printf '请先安装 Docker Desktop，再重新双击启动。\n'
  read -r -p '按回车键关闭。' _
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  open -a Docker
  printf '正在等待 Docker 启动…\n'
  for _ in {1..60}; do
    docker info >/dev/null 2>&1 && break
    sleep 1
  done
fi
if ! bash scripts/docker.sh; then
  printf '\n启动失败，请查看上方错误。原始数据已保留。\n'
  read -r -p '按回车键关闭。' _
  exit 1
fi
task_port="$(python3 - <<'PYPORT'
from pathlib import Path
values = dict(line.split('=', 1) for line in Path('.env').read_text().splitlines() if '=' in line and not line.startswith('#'))
print(values.get('PORT', '3000').strip(chr(34) + chr(39)))
PYPORT
)"
if [[ "${SKIP_BROWSER:-0}" != "1" ]]; then
  open "http://localhost:$task_port"
fi
printf '\n项目已在后台运行，关闭此窗口不会停止服务。\n'
