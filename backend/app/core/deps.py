"""HTTP dependencies composed with an account authenticator at application setup."""

from collections.abc import Awaitable, Callable

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from .database import get_db
from .errors import AppError
from .principals import Actor

Authenticator = Callable[[AsyncSession, str], Awaitable[tuple[Actor, str]]]
_authenticator: Authenticator | None = None


def register_authenticator(authenticator: Authenticator) -> None:
    global _authenticator
    _authenticator = authenticator


async def current_user(request: Request, db: AsyncSession = Depends(get_db)) -> Actor:
    token = request.cookies.get("access_token")
    if not token:
        raise AppError(401, "UNAUTHENTICATED", "请先登录")
    if _authenticator is None:
        raise RuntimeError("Account authenticator has not been configured")
    user, session_id = await _authenticator(db, token)
    request.state.user_id = user.id
    request.state.session_id = session_id
    return user


async def admin_user(user: Actor = Depends(current_user)) -> Actor:
    if user.role != "admin":
        raise AppError(403, "FORBIDDEN", "只有管理员可以修改此配置")
    return user
