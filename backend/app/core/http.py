"""Shared HTTP errors, origin protection, request logging and response headers."""

import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.errors import AppError
from app.core.logging import logger
from app.core.rate_limit import allow_request
from app.core.schemas import ErrorBody, ErrorResponse


def error_response(
    *,
    code: str,
    message: str,
    request_id: str,
    status_code: int,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(code=code, message=message, request_id=request_id, details=details)
    )
    return JSONResponse(
        body.model_dump(exclude_none=True), status_code=status_code, headers=headers
    )


def install_http(app: FastAPI) -> None:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins.split(","),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        request.state.received_at = time.time()
        start = time.perf_counter()
        subject = request.client.host if request.client else "unknown"
        if request.url.path in ("/api/v1/auth/login", "/api/v1/setup"):
            allowed = await allow_request("login-ip", subject, 30, 900)
        elif request.method not in ("GET", "HEAD", "OPTIONS"):
            allowed = await allow_request("mutation-ip", subject, 300, 60)
        else:
            allowed = True
        if not allowed:
            return error_response(
                code="RATE_LIMITED",
                message="请求过于频繁，请稍后重试",
                request_id=request_id,
                status_code=429,
                headers={"Retry-After": "60"},
            )
        origin = request.headers.get("origin")
        trusted = set(settings.allowed_origins.split(","))
        trusted.add(str(request.base_url).rstrip("/"))
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin and (origin not in trusted):
            return error_response(
                code="FORBIDDEN", message="请求来源不允许", request_id=request_id, status_code=403
            )
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store"
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        logger.info(
            "request_complete",
            extra={
                "request_id": request_id,
                "method": request.method,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - start) * 1000),
            },
        )
        return response

    @app.exception_handler(AppError)
    async def app_error(request: Request, exception: AppError):
        return error_response(
            code=exception.code,
            message=exception.message,
            request_id=getattr(request.state, "request_id", str(uuid.uuid4())),
            details=exception.details,
            status_code=exception.status_code,
        )

    @app.exception_handler(ValidationError)
    @app.exception_handler(RequestValidationError)
    async def validation_error(
        request: Request, exception: RequestValidationError | ValidationError
    ):
        details = [
            {"field": ".".join(str(value) for value in error["loc"][1:]), "message": error["msg"]}
            for error in exception.errors()
        ]
        return error_response(
            code="VALIDATION_FAILED",
            message="请检查表单内容",
            request_id=getattr(request.state, "request_id", ""),
            details=details,
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exception: Exception):
        logger.error(
            "unhandled_error", extra={"request_id": getattr(request.state, "request_id", "")}
        )
        return error_response(
            code="INTERNAL_ERROR",
            message="服务暂时出错，请稍后重试",
            request_id=getattr(request.state, "request_id", ""),
            status_code=500,
        )
