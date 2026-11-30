#!/usr/bin/env python3
"""Prepare local Docker settings without displaying or replacing existing secrets."""

import argparse
import os
import secrets
from pathlib import Path
from urllib.parse import quote


def configure(root: Path, port: int | None = None) -> int:
    env_path = root / ".env"
    original = env_path.read_text() if env_path.exists() else ""
    values = {}
    for line in original.splitlines():
        key, separator, value = line.partition("=")
        if separator and not key.strip().startswith("#"):
            values[key.strip()] = value.strip().strip("\"'")
    additions = {}
    if not values.get("POSTGRES_PASSWORD"):
        additions["POSTGRES_PASSWORD"] = secrets.token_hex(24)
    if not values.get("POSTGRES_PORT"):
        additions["POSTGRES_PORT"] = "55432"
    if not values.get("POSTGRES_DB"):
        additions["POSTGRES_DB"] = "interview"
    chosen_port = port or int(values.get("PORT", "3000"))
    if not values.get("PORT") or port is not None:
        additions["PORT"] = str(chosen_port)
    effective = values | additions
    if not values.get("DATABASE_URL"):
        additions["DATABASE_URL"] = (
            "postgresql+asyncpg://interview:"
            f"{quote(effective['POSTGRES_PASSWORD'], safe='')}"
            f"@127.0.0.1:{effective['POSTGRES_PORT']}/{effective['POSTGRES_DB']}"
        )
    if not values.get("REDIS_PORT"):
        additions["REDIS_PORT"] = "56379"
    if not values.get("REDIS_URL"):
        additions["REDIS_URL"] = f"redis://127.0.0.1:{(values | additions)['REDIS_PORT']}/0"
    if not values.get("TASK_BACKEND") or values["TASK_BACKEND"] == "local":
        additions["TASK_BACKEND"] = "celery"
    if not values.get("APP_DATA_DIR"):
        additions["APP_DATA_DIR"] = "./backend/data"
    if not values.get("ALLOWED_ORIGINS"):
        additions["ALLOWED_ORIGINS"] = (
            f"http://localhost:{chosen_port},http://127.0.0.1:{chosen_port},"
            "http://localhost:3000,http://127.0.0.1:3000"
        )
    elif port is not None:
        origins = values["ALLOWED_ORIGINS"].split(",")
        for origin in (f"http://localhost:{chosen_port}", f"http://127.0.0.1:{chosen_port}"):
            if origin not in origins:
                origins.append(origin)
        additions["ALLOWED_ORIGINS"] = ",".join(origins)
    lines = original.splitlines()
    for key, value in additions.items():
        found = False
        for index, line in enumerate(lines):
            if line.partition("=")[0].strip() == key:
                lines[index] = f"{key}={value}"
                found = True
                break
        if not found:
            lines.append(f"{key}={value}")
    descriptor = os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as output:
        output.write("\n".join(lines) + "\n")
    env_path.chmod(0o600)
    data_dir = Path((values | additions)["APP_DATA_DIR"])
    if not data_dir.is_absolute():
        data_dir = root / data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    key_file = data_dir / ".app-secret"
    if not key_file.exists():
        descriptor = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            output.write(secrets.token_bytes(32))
    elif key_file.stat().st_size != 32:
        raise ValueError("现有 .app-secret 长度不正确，请恢复原始密钥文件")
    return chosen_port


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    selected = configure(Path(__file__).resolve().parents[1], args.port)
    print(f"Docker 配置已就绪。访问地址：http://localhost:{selected}")
