import base64
import fcntl
import hashlib
import os
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


def utcnow() -> datetime:
    return datetime.now(UTC)


def aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def uuid7() -> str:
    milliseconds = int(time.time() * 1000)
    raw = (milliseconds << 80) | (0x7 << 76) | (secrets.randbits(12) << 64)
    raw |= (0b10 << 62) | secrets.randbits(62)
    return str(uuid.UUID(int=raw))


def _secret() -> bytes:
    if settings.app_secret_key:
        return hashlib.sha256(settings.app_secret_key.encode()).digest()
    if settings.environment == "production" and not settings.app_secret_key_file:
        raise RuntimeError("APP_SECRET_KEY or APP_SECRET_KEY_FILE is required in production")
    # The legacy local key is already 32 random bytes. Reusing its file keeps
    # existing encrypted model credentials readable after moving to Docker.
    key_file = (
        Path(settings.app_secret_key_file)
        if settings.app_secret_key_file
        else settings.data_dir / ".app-secret"
    )
    key_file.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(key_file, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, "r+b") as file:
        fcntl.flock(file.fileno(), fcntl.LOCK_EX)
        key = file.read()
        if not key:
            key = secrets.token_bytes(32)
            file.write(key)
            file.flush()
            os.fsync(file.fileno())
        if len(key) != 32:
            raise RuntimeError("The persisted APP_SECRET_KEY is invalid")
        fcntl.flock(file.fileno(), fcntl.LOCK_UN)
        return key


_key = _secret()
_dummy_hash = hasher.hash(secrets.token_urlsafe(32))


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    nonce = secrets.token_bytes(12)
    encrypted = AESGCM(_key).encrypt(nonce, value.encode(), b"mock-interview:v1")
    return base64.urlsafe_b64encode(nonce + encrypted).decode()


def decrypt_secret(value: str | None) -> str:
    if not value:
        return ""
    encrypted = base64.urlsafe_b64decode(value)
    return AESGCM(_key).decrypt(encrypted[:12], encrypted[12:], b"mock-interview:v1").decode()


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        valid = hasher.verify(password_hash or _dummy_hash, password)
        return valid and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def access_token(user_id: str, session_id: str) -> str:
    return jwt.encode(
        {
            "sub": user_id,
            "sid": session_id,
            "exp": utcnow() + timedelta(minutes=15),
            "iat": utcnow(),
            "iss": "mock-interview",
            "aud": "mock-interview-web",
        },
        _key,
        algorithm="HS256",
    )


def decode_access(token: str) -> dict:
    return jwt.decode(
        token, _key, algorithms=["HS256"], audience="mock-interview-web", issuer="mock-interview"
    )
