"""Resolve host-local providers from Docker without rewriting saved settings."""

import re
from urllib.parse import urlsplit, urlunsplit

from app.core.config import settings
from app.core.errors import AppError


def runtime_provider_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise AppError(422, "VALIDATION_FAILED", "模型服务地址无效") from None
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or any(character.isspace() or ord(character) < 32 for character in url)
        or "\\" in url
    ):
        raise AppError(422, "VALIDATION_FAILED", "模型服务地址需要 HTTP 或 HTTPS，且不能包含凭据")
    gateway = settings.docker_host_gateway
    if not gateway or parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        return url
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", gateway):
        raise AppError(500, "INVALID_HOST_GATEWAY", "宿主机网关配置无效")
    netloc = gateway + (f":{port}" if port is not None else "")
    return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))
