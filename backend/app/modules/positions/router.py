from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import admin_user, current_user
from app.core.principals import Actor as User
from app.core.schemas import SuccessOutput
from app.modules.positions import service
from app.modules.positions.schemas import (
    JobInput,
    JobOutput,
    JobPatch,
    PositionInput,
    PositionList,
    PositionOutput,
    PositionPatch,
)

router = APIRouter(tags=["岗位与目标"])


@router.get("/positions", response_model=PositionList)
async def positions(
    category: str | None = None,
    q: str | None = None,
    include_disabled: bool = False,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.positions(
        category=category,
        q=q,
        include_disabled=include_disabled,
        cursor=cursor,
        limit=limit,
        user=user,
        db=db,
    )


@router.post("/positions", status_code=201, response_model=PositionOutput)
async def create_position(
    data: PositionInput, user: User = Depends(admin_user), db: AsyncSession = Depends(get_db)
):
    return await service.create_position(data=data, user=user, db=db)


@router.patch("/positions/{position_id}", response_model=PositionOutput)
async def patch_position(
    position_id: str,
    data: PositionPatch,
    user: User = Depends(admin_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.patch_position(position_id=position_id, data=data, user=user, db=db)


@router.delete("/positions/{position_id}", response_model=SuccessOutput)
async def disable_position(
    position_id: str, user: User = Depends(admin_user), db: AsyncSession = Depends(get_db)
):
    return await service.disable_position(position_id=position_id, user=user, db=db)


@router.post("/job-targets", status_code=201, response_model=JobOutput)
async def create_target(
    data: JobInput, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
):
    return await service.create_target(data=data, user=user, db=db)


@router.patch("/job-targets/{target_id}", response_model=JobOutput)
async def patch_target(
    target_id: str,
    data: JobPatch,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.patch_target(target_id=target_id, data=data, user=user, db=db)
