"""Publish durable job identifiers without importing worker/application modules."""

import asyncio

from celery import Celery

from app.core.config import settings

client = Celery("mock_interview_sender", broker=settings.redis_url, backend=settings.redis_url)


async def dispatch_job(identifier: str) -> None:
    await asyncio.to_thread(client.send_task, "execute_job", args=[identifier])
