import asyncio

from celery import Celery

from app.core.config import settings

celery = Celery("mock_interview", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    beat_schedule={"recover-jobs": {"task": "recover_jobs", "schedule": 30.0}},
)
_loop = None


def run(coroutine):
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
    return _loop.run_until_complete(coroutine)


@celery.task(name="execute_job")
def execute_job(identifier: str):
    from app.bootstrap import configure_application
    from app.modules.jobs.service import run_job

    configure_application()

    run(run_job(identifier))


@celery.task(name="recover_jobs")
def recover_jobs():
    from app.bootstrap import configure_application
    from app.modules.jobs.service import dispatch_pending, run_periodic

    configure_application()

    run(dispatch_pending())
    run(run_periodic("cleanup"))
