from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import current_user
from app.core.schemas import SuccessOutput
from app.core.security import access_token, utcnow
from app.modules.accounts import service
from app.modules.accounts.models import AuthSession, User
from app.modules.accounts.schemas import (
    ExportOutput,
    LoginInput,
    PasswordChange,
    PasswordConfirm,
    SetupCompleteOutput,
    SetupInput,
    SetupStatusOutput,
    UserOutput,
    UserPatch,
)

router = APIRouter()


@router.get("/setup/status", response_model=SetupStatusOutput, tags=["账号与初始化"])
async def setup_status(db: AsyncSession = Depends(get_db)):
    return await service.setup_status(db=db)


@router.post("/setup", status_code=201, response_model=UserOutput, tags=["账号与初始化"])
async def setup(
    data: SetupInput, request: Request, response: Response, db: AsyncSession = Depends(get_db)
):
    user, session, refresh = await service.setup(data=data, context=client_context(request), db=db)
    set_cookies(response, user.id, session, refresh)
    return user


@router.post("/setup/complete", response_model=SetupCompleteOutput, tags=["账号与初始化"])
async def complete_setup(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await service.complete_setup(user=user, db=db)


@router.post("/auth/login", response_model=UserOutput, tags=["账号与初始化"])
async def login(
    data: LoginInput, request: Request, response: Response, db: AsyncSession = Depends(get_db)
):
    user, session, refresh = await service.login(data=data, context=client_context(request), db=db)
    set_cookies(response, user.id, session, refresh)
    return user


@router.post("/auth/register", status_code=403, tags=["账号与初始化"])
async def register():
    return await service.register()


@router.post("/auth/refresh", response_model=SuccessOutput, tags=["账号与初始化"])
async def refresh_login(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    user_id, session, refresh = await service.refresh_login(context=client_context(request), db=db)
    set_cookies(response, user_id, session, refresh)
    return {"ok": True}


@router.post("/auth/logout", response_model=SuccessOutput, tags=["账号与初始化"])
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    result = await service.logout(context=client_context(request), db=db)
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/")
    return result


def set_cookies(response: Response, user_id: str, session: AuthSession, refresh: str):
    response.set_cookie(
        "access_token",
        access_token(user_id, session.id),
        max_age=900,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    response.set_cookie(
        "refresh_token",
        refresh,
        max_age=30 * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def client_context(request: Request) -> service.ClientContext:
    return service.ClientContext(
        request.headers.get("user-agent", ""),
        request.client.host if request.client else "",
        getattr(request.state, "received_at", utcnow().timestamp()),
        request.cookies.get("refresh_token"),
    )


@router.get("/me", response_model=UserOutput, tags=["个人资料与数据"])
async def me(user: User = Depends(current_user)):
    return await service.me(user=user)


@router.patch("/me", response_model=UserOutput, tags=["个人资料与数据"])
async def patch_me(
    data: UserPatch, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.patch_me(data=data, user=user, db=db)


@router.post("/me/password", response_model=SuccessOutput, tags=["个人资料与数据"])
async def change_password(
    data: PasswordChange,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.change_password(
        data=data, user=user, db=db, session_id=request.state.session_id
    )


@router.delete("/me/data", response_model=SuccessOutput, tags=["个人资料与数据"])
async def clear_personal_data(
    data: PasswordConfirm, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.clear_personal_data(data=data, user=user, db=db)


@router.delete("/me", response_model=SuccessOutput, tags=["个人资料与数据"])
async def delete_account(
    data: PasswordConfirm, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.delete_account(data=data, user=user, db=db)


@router.post("/me/export", status_code=202, response_model=ExportOutput, tags=["个人资料与数据"])
async def create_export(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await service.create_export(user=user, db=db)


@router.get("/me/export", response_model=ExportOutput, tags=["个人资料与数据"])
async def get_export(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await service.get_export(user=user, db=db)


@router.get("/me/export/{export_id}/download", response_class=FileResponse, tags=["个人资料与数据"])
async def download_export(
    export_id: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    path = await service.download_export(export_id=export_id, user=user, db=db)
    return FileResponse(path, media_type="application/zip", filename="mock-interview-data.zip")
