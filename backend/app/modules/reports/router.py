from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import current_user
from app.core.principals import Actor as User
from app.modules.reports.schemas import (
    FeedbackInput,
    FeedbackOutput,
    ReportOutput,
    ReportSnapshotList,
    RetryInput,
    TrendOutput,
)

from . import service

Db = Annotated[AsyncSession, Depends(get_db)]
Actor = Annotated[User, Depends(current_user)]
router = APIRouter()


@router.get("/interviews/{iid}/report", response_model=ReportOutput, tags=["reports"])
async def get_report(iid: str, db: Db, user: Actor):
    return await service.get_report(iid=iid, db=db, user=user)


@router.post("/interviews/{iid}/report/retry", response_model=ReportOutput, tags=["reports"])
async def retry_report(iid: str, body: RetryInput, db: Db, user: Actor):
    return await service.retry_report(iid=iid, body=body, db=db, user=user)


@router.post("/interviews/{iid}/report/reevaluate", response_model=ReportOutput, tags=["reports"])
async def reevaluate_report(iid: str, body: RetryInput, db: Db, user: Actor):
    return await service.reevaluate_report(iid=iid, body=body, db=db, user=user)


@router.post("/feedback", status_code=201, response_model=FeedbackOutput, tags=["reports"])
async def feedback(body: FeedbackInput, db: Db, user: Actor):
    return await service.feedback(body=body, db=db, user=user)


@router.get("/stats/trend", response_model=TrendOutput, tags=["reports"])
async def trend(db: Db, user: Actor):
    return await service.trend(db=db, user=user)


@router.get(
    "/interviews/{iid}/report/snapshots", response_model=ReportSnapshotList, tags=["evidence"]
)
async def report_snapshots(
    iid: str,
    db: Db,
    user: Actor,
    limit: int = Query(default=20, ge=1, le=50),
    before: int | None = Query(default=None, ge=1),
):
    return await service.report_snapshots(iid=iid, db=db, user=user, limit=limit, before=before)
