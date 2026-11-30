from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Float, case, cast, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.modules.knowledge.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeGeneration,
    KnowledgeQuestion,
)


async def find_owned_question(
    db: AsyncSession, question_id: str, user_id: str
) -> KnowledgeQuestion | None:
    return await db.scalar(
        select(KnowledgeQuestion)
        .join(KnowledgeBase)
        .where(KnowledgeQuestion.id == question_id, KnowledgeBase.user_id == user_id)
    )


async def count_documents(db: AsyncSession, id: str) -> int | None:
    return await db.scalar(
        select(func.count())
        .select_from(KnowledgeDocument)
        .where(KnowledgeDocument.knowledge_base_id == id)
    )


async def count_questions(db: AsyncSession, id: str) -> int | None:
    return await db.scalar(
        select(func.count())
        .select_from(KnowledgeQuestion)
        .where(KnowledgeQuestion.knowledge_base_id == id)
    )


async def count_active_questions(db: AsyncSession, id: str) -> int | None:
    return await db.scalar(
        select(func.count())
        .select_from(KnowledgeQuestion)
        .where(KnowledgeQuestion.knowledge_base_id == id, KnowledgeQuestion.status == "active")
    )


async def count_chunks(db: AsyncSession, id: str) -> int | None:
    return await db.scalar(
        select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.document_id == id)
    )


async def find_source_chunks(db: AsyncSession, base_id: str, references: list[dict[str, Any]]):
    return await db.execute(
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument)
        .where(
            KnowledgeChunk.id.in_([r["chunk_id"] for r in references]),
            KnowledgeDocument.knowledge_base_id == base_id,
            KnowledgeDocument.status == "ready",
        )
    )


def add_base(db: AsyncSession, row: KnowledgeBase):
    return db.add(row)


async def find_builtin_base(db: AsyncSession, role: str, user_id: str) -> KnowledgeBase | None:
    return await db.scalar(
        select(KnowledgeBase).where(
            KnowledgeBase.user_id == user_id, KnowledgeBase.builtin_key == role
        )
    )


async def list_generation_ids(db: AsyncSession, base_id: str):
    return await db.scalars(
        select(KnowledgeGeneration.id).where(KnowledgeGeneration.knowledge_base_id == base_id)
    )


async def delete_base(db: AsyncSession, row: KnowledgeBase):
    return await db.delete(row)


async def find_owned_document(
    db: AsyncSession, document_id: str, user_id: str
) -> KnowledgeDocument | None:
    return await db.scalar(
        select(KnowledgeDocument)
        .join(KnowledgeBase)
        .where(KnowledgeDocument.id == document_id, KnowledgeBase.user_id == user_id)
    )


async def list_document_chunks(db: AsyncSession, id: str):
    return await db.scalars(
        select(KnowledgeChunk)
        .where(KnowledgeChunk.document_id == id)
        .order_by(KnowledgeChunk.position)
    )


async def list_chunk_ids(db: AsyncSession, id: str):
    return await db.scalars(select(KnowledgeChunk.id).where(KnowledgeChunk.document_id == id))


async def list_base_questions(db: AsyncSession, knowledge_base_id: str):
    return await db.scalars(
        select(KnowledgeQuestion).where(KnowledgeQuestion.knowledge_base_id == knowledge_base_id)
    )


async def delete_document(db: AsyncSession, row: KnowledgeDocument):
    return await db.delete(row)


def add_question(db: AsyncSession, row: KnowledgeQuestion):
    return db.add(row)


async def refresh_question(db: AsyncSession, row: KnowledgeQuestion):
    return await db.refresh(row)


async def delete_question(db: AsyncSession, row: KnowledgeQuestion):
    return await db.delete(row)


async def find_snapshot_sources(db: AsyncSession, base_ids: list[str], referenced_ids: list[str]):
    return await db.execute(
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument)
        .where(
            KnowledgeChunk.id.in_(referenced_ids), KnowledgeDocument.knowledge_base_id.in_(base_ids)
        )
    )


async def find_document_by_hash(
    db: AsyncSession, base_id: str, content_hash: str
) -> KnowledgeDocument | None:
    return await db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.knowledge_base_id == base_id,
            KnowledgeDocument.content_hash == content_hash,
        )
    )


def add_document(db: AsyncSession, row: KnowledgeDocument):
    return db.add(row)


def add_document_chunks(db: AsyncSession, document_id: str, chunks: list[str]):
    db.add_all(
        [
            KnowledgeChunk(document_id=document_id, position=i, content=text)
            for i, text in enumerate(chunks)
        ]
    )


async def find_owned_generation(
    db: AsyncSession, generation_id: str, user_id: str
) -> KnowledgeGeneration | None:
    return await db.scalar(
        select(KnowledgeGeneration)
        .join(KnowledgeBase)
        .where(KnowledgeGeneration.id == generation_id, KnowledgeBase.user_id == user_id)
    )


async def find_active_generation(db: AsyncSession, base_id: str) -> str | None:
    return await db.scalar(
        select(KnowledgeGeneration.id).where(
            KnowledgeGeneration.knowledge_base_id == base_id,
            KnowledgeGeneration.status.in_(["pending", "running"]),
        )
    )


def add_generation(db: AsyncSession, row: KnowledgeGeneration):
    return db.add(row)


async def refresh_generation(db: AsyncSession, row: KnowledgeGeneration):
    return await db.refresh(row)


async def get_task_resource(db: AsyncSession, identifier: str) -> KnowledgeGeneration | None:
    return await db.get(KnowledgeGeneration, identifier)


async def lock_base(db: AsyncSession, base_id: str) -> KnowledgeBase | None:
    return await db.scalar(
        select(KnowledgeBase).where(KnowledgeBase.id == base_id).with_for_update()
    )


def add_generated_questions(db: AsyncSession, base_id: str, prepared: list[dict[str, Any]]):
    return db.add_all(
        [
            KnowledgeQuestion(knowledge_base_id=base_id, origin="generated", **data)
            for data in prepared
        ]
    )


async def save_generation_failure(
    db: AsyncSession, expected_version: int, identifier: str, message: str
):
    return await db.execute(
        update(KnowledgeGeneration)
        .where(
            KnowledgeGeneration.id == identifier,
            KnowledgeGeneration.version == expected_version,
            KnowledgeGeneration.status == "running",
        )
        .values(status="failed", error=message[:1000])
    )


async def find_document_id_by_hash(db: AsyncSession, base_id: str, content_hash: str) -> str | None:
    return await db.scalar(
        select(KnowledgeDocument.id).where(
            KnowledgeDocument.knowledge_base_id == base_id,
            KnowledgeDocument.content_hash == content_hash,
        )
    )


async def get_question(db: AsyncSession, identifier: str) -> KnowledgeQuestion | None:
    return await db.get(KnowledgeQuestion, identifier)


def add_collected_question(db: AsyncSession, base_id: str, data: dict[str, Any], identifier: str):
    return db.add(
        KnowledgeQuestion(id=identifier, knowledge_base_id=base_id, origin="collected", **data)
    )


async def find_owned_base(
    db: AsyncSession, base_id: str, user_id: str, lock: bool
) -> KnowledgeBase | None:
    statement = select(KnowledgeBase).where(
        KnowledgeBase.id == base_id, KnowledgeBase.user_id == user_id
    )
    if lock:
        statement = statement.with_for_update()
    row = await db.scalar(statement)
    return row


async def list_bases(db: AsyncSession, user_id: str, limit: int, offset: int):
    condition = KnowledgeBase.user_id == user_id
    total = await db.scalar(select(func.count()).select_from(KnowledgeBase).where(condition))
    rows = (
        await db.scalars(
            select(KnowledgeBase)
            .where(condition)
            .order_by(KnowledgeBase.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return (rows, total)


async def list_documents(db: AsyncSession, base_id: str, limit: int, offset: int):
    condition = KnowledgeDocument.knowledge_base_id == base_id
    rows = (
        await db.scalars(
            select(KnowledgeDocument)
            .where(condition)
            .order_by(KnowledgeDocument.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    total = await db.scalar(select(func.count()).select_from(KnowledgeDocument).where(condition))
    return (rows, total)


async def list_questions(
    db: AsyncSession,
    base_id: str,
    q: str,
    status: str | None,
    difficulty: str | None,
    question_type: str | None,
    limit: int,
    offset: int,
):
    conditions = [KnowledgeQuestion.knowledge_base_id == base_id]
    if q:
        conditions.append(
            func.lower(KnowledgeQuestion.question).contains(q.lower(), autoescape=True)
        )
    for key, value in (
        ("status", status),
        ("difficulty", difficulty),
        ("question_type", question_type),
    ):
        if value:
            conditions.append(getattr(KnowledgeQuestion, key) == value)
    total = await db.scalar(select(func.count()).select_from(KnowledgeQuestion).where(*conditions))
    rows = (
        await db.scalars(
            select(KnowledgeQuestion)
            .where(*conditions)
            .order_by(KnowledgeQuestion.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return (rows, total)


async def search_chunks(db: AsyncSession, base_ids: list[str], terms: list[str], limit: int):
    conditions = [
        func.lower(KnowledgeChunk.content).contains(term, autoescape=True) for term in terms
    ]
    title_conditions = [
        func.lower(KnowledgeDocument.title).contains(term, autoescape=True) for term in terms
    ]
    score: ColumnElement[float] = sum(
        (case((condition, 1.0), else_=0.0) for condition in conditions), start=cast(0, Float)
    )
    score += sum(
        (case((condition, 2.0), else_=0.0) for condition in title_conditions), start=cast(0, Float)
    )
    statement = (
        select(KnowledgeChunk, KnowledgeDocument, score.label("score"))
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .where(
            KnowledgeDocument.knowledge_base_id.in_(base_ids), KnowledgeDocument.status == "ready"
        )
    )
    if terms:
        statement = statement.where(or_(*conditions, *title_conditions))
    statement = statement.order_by(
        score.desc(), KnowledgeDocument.created_at, KnowledgeChunk.position
    ).limit(limit)
    rows: Any = (await db.execute(statement)).all()
    return rows


async def list_generations(db: AsyncSession, base_id: str, limit: int):
    condition = KnowledgeGeneration.knowledge_base_id == base_id
    rows = (
        await db.scalars(
            select(KnowledgeGeneration)
            .where(condition)
            .order_by(KnowledgeGeneration.created_at.desc())
            .limit(limit)
        )
    ).all()
    total = await db.scalar(select(func.count()).select_from(KnowledgeGeneration).where(condition))
    return (rows, total)


async def selected_questions(
    db: AsyncSession, base_ids: list[str], question_ids: list[str], difficulty: str | None
) -> Sequence[KnowledgeQuestion]:
    statement = select(KnowledgeQuestion).where(
        KnowledgeQuestion.knowledge_base_id.in_(base_ids),
        KnowledgeQuestion.status == "active",
        KnowledgeQuestion.difficulty == difficulty,
    )
    if question_ids:
        statement = statement.where(KnowledgeQuestion.id.in_(question_ids))
    rows = (
        await db.scalars(statement.order_by(KnowledgeQuestion.updated_at.desc()).limit(30))
    ).all()
    return rows


async def personal_generation_ids(db: AsyncSession, user_id: str):
    return list(
        await db.scalars(
            select(KnowledgeGeneration.id)
            .join(KnowledgeBase)
            .where(KnowledgeBase.user_id == user_id)
        )
    )


async def delete_personal_data(db: AsyncSession, user_id: str):
    await db.execute(delete(KnowledgeBase).where(KnowledgeBase.user_id == user_id))


async def personal_bases(db: AsyncSession, user_id: str) -> Sequence[KnowledgeBase]:
    return (await db.scalars(select(KnowledgeBase).where(KnowledgeBase.user_id == user_id))).all()


async def documents_for_export(db: AsyncSession, base_id: str) -> Sequence[KnowledgeDocument]:
    return (
        await db.scalars(
            select(KnowledgeDocument).where(KnowledgeDocument.knowledge_base_id == base_id)
        )
    ).all()


async def chunks_for_export(db: AsyncSession, document_id: str) -> Sequence[KnowledgeChunk]:
    return (
        await db.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.document_id == document_id)
            .order_by(KnowledgeChunk.position)
        )
    ).all()


async def questions_for_export(db: AsyncSession, base_id: str) -> Sequence[KnowledgeQuestion]:
    return (
        await db.scalars(
            select(KnowledgeQuestion).where(KnowledgeQuestion.knowledge_base_id == base_id)
        )
    ).all()


async def fail_task_resource(db: AsyncSession, identifier: str, version: int):
    await db.execute(
        update(KnowledgeGeneration)
        .where(
            KnowledgeGeneration.id == identifier,
            KnowledgeGeneration.version == version,
            KnowledgeGeneration.status.in_(["pending", "running"]),
        )
        .values(status="failed", error="后台生成任务失败，请检查模型设置后重试")
    )
