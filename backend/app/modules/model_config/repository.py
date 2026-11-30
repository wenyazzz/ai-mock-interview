from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.model_config.models import ModelAssignment, ModelConfig


async def get_assignment(db: AsyncSession, visible: str) -> ModelAssignment | None:
    return await db.get(ModelAssignment, visible)


async def get_default_assignment(db: AsyncSession) -> ModelAssignment | None:
    return await db.get(ModelAssignment, "default")


async def get_config(db: AsyncSession, model_config_id: str) -> ModelConfig | None:
    return await db.get(ModelConfig, model_config_id)


async def first_config_id(db: AsyncSession) -> str | None:
    return await db.scalar(select(ModelConfig.id).limit(1))


def add_config(db: AsyncSession, config: ModelConfig):
    return db.add(config)


def add_default_assignment(db: AsyncSession, id: str):
    return db.add(ModelAssignment(task="default", model_config_id=id))


async def list_configs(db: AsyncSession):
    return await db.scalars(select(ModelConfig).order_by(ModelConfig.created_at))


async def find_assignment_using_config(db: AsyncSession, config_id: str) -> str | None:
    return await db.scalar(
        select(ModelAssignment.task).where(ModelAssignment.model_config_id == config_id).limit(1)
    )


async def delete_config(db: AsyncSession, row: ModelConfig):
    return await db.delete(row)


async def save_connection_test(db: AsyncSession, result: dict[str, Any], id: str, version: int):
    return await db.execute(
        update(ModelConfig)
        .where(ModelConfig.id == id, ModelConfig.version == version)
        .values(last_test=result, supports_json=result["supports_json"])
        .execution_options(synchronize_session=False)
    )


async def list_assignments(db: AsyncSession):
    return await db.scalars(select(ModelAssignment))


def add_assignment(db: AsyncSession, config_id: str | None, task: str):
    return db.add(ModelAssignment(task=task, model_config_id=config_id))
