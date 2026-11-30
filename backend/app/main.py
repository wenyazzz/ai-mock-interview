"""FastAPI application composition and lifecycle."""

import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config
from fastapi import FastAPI

from alembic import command
from app import model_registry  # noqa: F401
from app.bootstrap import configure_application
from app.core.config import settings
from app.core.database import async_session, check_connection, engine
from app.core.http import install_http
from app.core.rate_limit import check_redis_connection, close_limits
from app.core.schemas import HealthOutput
from app.modules.accounts import router as accounts
from app.modules.interviews import router as interviews
from app.modules.interviews import service as interview_service
from app.modules.interviews import speech_router
from app.modules.jobs import service as jobs
from app.modules.knowledge import router as knowledge
from app.modules.model_config import router as model_config
from app.modules.positions import router as positions
from app.modules.positions import service as position_service
from app.modules.reports import router as reports
from app.modules.resumes import router as resumes

configure_application()


@asynccontextmanager
async def lifespan(app: FastAPI):
    dispatcher = None
    try:
        await check_redis_connection()
        await asyncio.to_thread(
            command.upgrade, Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head"
        )
        async with async_session() as db:
            await position_service.seed_positions(db)
            await db.commit()
        await jobs.dispatch_pending()
        if settings.task_backend != "disabled":
            dispatcher = asyncio.create_task(jobs.periodic_dispatch())
        yield
    finally:
        if dispatcher:
            dispatcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await dispatcher
        await interview_service.stop_interview_tasks()
        try:
            await close_limits()
        finally:
            await engine.dispose()


app = FastAPI(title="AI 模拟面试 API", version="0.1.0", lifespan=lifespan)
install_http(app)


@app.get("/api/v1/health", tags=["健康检查"], response_model=HealthOutput)
async def health():
    await check_connection()
    await check_redis_connection()
    return {"status": "ok", "mock_llm": settings.mock_llm}


for module in (
    accounts,
    model_config,
    positions,
    resumes,
    interviews,
    reports,
    knowledge,
    speech_router,
):
    app.include_router(module.router, prefix="/api/v1")
app.include_router(interviews.ws_router)
app.include_router(speech_router.ws_router)
