from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import encrypt_secret
from app.modules.resumes.models import Resume


async def find_owned_resume(db: AsyncSession, identifier: str, user_id: str) -> Resume | None:
    return await db.scalar(
        select(Resume).where(
            Resume.id == identifier, Resume.user_id == user_id, Resume.deleted_at.is_(None)
        )
    )


async def count_user_resumes(db: AsyncSession, user_id: str) -> int | None:
    return await db.scalar(
        select(func.count(Resume.id)).where(Resume.user_id == user_id, Resume.deleted_at.is_(None))
    )


def add_resume(db: AsyncSession, row: Resume):
    return db.add(row)


async def claim_parse_retry(db: AsyncSession, previous_version: int, resume_id: str, user_id: str):
    return await db.execute(
        update(Resume)
        .where(
            Resume.id == resume_id,
            Resume.user_id == user_id,
            Resume.deleted_at.is_(None),
            Resume.parse_status == "failed",
            Resume.version == previous_version,
        )
        .values(
            version=previous_version + 1,
            parse_status="parsing",
            parsed={},
            raw_text_enc="",
            confirmed_at=None,
            error_message=None,
        )
        .execution_options(synchronize_session=False)
    )


async def refresh_resume(db: AsyncSession, row: Resume):
    return await db.refresh(row)


async def unset_user_defaults(db: AsyncSession, user_id: str):
    return await db.execute(
        update(Resume).where(Resume.user_id == user_id).values(is_default=False)
    )


async def delete_resume(db: AsyncSession, row: Resume):
    return await db.delete(row)


async def get_task_resource(db: AsyncSession, identifier: str) -> Resume | None:
    return await db.get(Resume, identifier)


async def save_parsed_resume(
    db: AsyncSession, expected_version: int, identifier: str, parsed: dict[str, Any], redacted: str
):
    return await db.execute(
        update(Resume)
        .where(
            Resume.id == identifier,
            Resume.version == expected_version,
            Resume.parse_status == "parsing",
            Resume.deleted_at.is_(None),
        )
        .values(
            parsed=parsed,
            raw_text_enc=encrypt_secret(redacted),
            parse_status="parsed",
            error_message=None,
        )
    )


async def save_parse_failure(
    db: AsyncSession, expected_version: int, identifier: str, message: str
):
    return await db.execute(
        update(Resume)
        .where(
            Resume.id == identifier,
            Resume.version == expected_version,
            Resume.parse_status == "parsing",
            Resume.deleted_at.is_(None),
        )
        .values(parse_status="failed", error_message=message)
    )


async def list_owned(db: AsyncSession, user_id: str) -> Sequence[Resume]:
    return (
        await db.scalars(
            select(Resume)
            .where(Resume.user_id == user_id, Resume.deleted_at.is_(None))
            .order_by(Resume.created_at.desc(), Resume.id.desc())
        )
    ).all()


async def delete_personal_data(db: AsyncSession, user_id: str):
    await db.execute(delete(Resume).where(Resume.user_id == user_id))


async def fail_task_resource(db: AsyncSession, identifier: str, version: int):
    await db.execute(
        update(Resume)
        .where(
            Resume.id == identifier,
            Resume.parse_status == "parsing",
            Resume.version == version,
            Resume.deleted_at.is_(None),
        )
        .values(
            parse_status="failed",
            error_message="简历解析失败，请检查模型设置后重新解析，无需重复上传",
        )
    )
