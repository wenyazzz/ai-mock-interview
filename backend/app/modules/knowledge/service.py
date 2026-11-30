from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session
from app.core.errors import AppError
from app.core.principals import Actor as User
from app.modules.accounts.service import lock_user
from app.modules.knowledge import repository
from app.modules.knowledge.models import (
    KnowledgeBase,
    KnowledgeDocument,
    KnowledgeGeneration,
    KnowledgeQuestion,
)
from app.modules.knowledge.question_rules import checked_question as checked_question
from app.modules.knowledge.question_rules import is_complete_question as is_complete_question
from app.modules.knowledge.schemas import (
    AskInput,
    BaseInput,
    BasePatch,
    Difficulty,
    DocumentInput,
    GenerationInput,
    QuestionInput,
    QuestionPatch,
    QuestionStatus,
    QuestionType,
    SearchInput,
)

"Knowledge library and question bank HTTP endpoints with explicit ownership boundaries."


def fields(row: Any, names: str) -> dict[str, Any]:
    return {name: getattr(row, name) for name in names.split()}


def question_output(row: KnowledgeQuestion) -> dict[str, Any]:
    return fields(
        row,
        "id knowledge_base_id question question_type reference_answer key_points scoring_rubric follow_ups source_refs difficulty status origin version created_at updated_at",
    )


def generation_output(row: KnowledgeGeneration) -> dict[str, Any]:
    return fields(
        row,
        "id knowledge_base_id status question_type requested_count generated_count difficulty topic version error created_at updated_at",
    )


async def owned_base(
    db: AsyncSession, base_id: str, user_id: str, *, lock: bool = False
) -> KnowledgeBase:
    row = await repository.find_owned_base(db, base_id, user_id, lock)
    if not row:
        raise AppError(404, "KNOWLEDGE_BASE_NOT_FOUND", "知识库不存在")
    return row


async def owned_question(db: AsyncSession, question_id: str, user_id: str) -> KnowledgeQuestion:
    row = await repository.find_owned_question(db, question_id, user_id)
    if not row:
        raise AppError(404, "QUESTION_NOT_FOUND", "题目不存在")
    return row


async def base_output(db: AsyncSession, row: KnowledgeBase) -> dict[str, Any]:
    documents = await repository.count_documents(db, row.id)
    questions = await repository.count_questions(db, row.id)
    active = await repository.count_active_questions(db, row.id)
    return {
        **fields(row, "id name description role created_at updated_at"),
        "document_count": documents or 0,
        "question_count": questions or 0,
        "active_question_count": active or 0,
    }


async def document_output(db: AsyncSession, row: KnowledgeDocument) -> dict[str, Any]:
    count = await repository.count_chunks(db, row.id)
    return {
        **fields(
            row,
            "id knowledge_base_id title file_name content_hash source_url source_version license status created_at",
        ),
        "chunk_count": count or 0,
    }


async def validate_sources(
    db: AsyncSession, base_id: str, references: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not references:
        return []
    rows = (await repository.find_source_chunks(db, base_id, references)).all()
    by_id = {chunk.id: (chunk, document) for chunk, document in rows}
    result = []
    for ref in references:
        match = by_id.get(ref["chunk_id"])
        if not match or not ref["quote"].strip() or ref["quote"] not in match[0].content:
            raise AppError(
                422,
                "QUESTION_SOURCE_INVALID",
                "来源片段不存在或引用不匹配，请重新选择本知识库中的原文",
            )
        chunk, document = match
        result.append(
            {
                "chunk_id": chunk.id,
                "quote": ref["quote"],
                "document_id": document.id,
                "title": document.title,
                "source_url": document.source_url,
                "source_version": document.source_version,
                "license": document.license,
            }
        )
    return result


async def validate_question(
    db: AsyncSession, base_id: str, data: dict[str, Any], origin: str
) -> None:
    if data["status"] == "archived":
        return
    await validate_sources(db, base_id, data.get("source_refs", []))
    if data["question_type"] == "scenario" and (not re.search("假设|假如|如果", data["question"])):
        raise AppError(
            422, "QUESTION_SCENARIO_REQUIRED", "场景题请用“假设”“假如”或“如果”明确场景条件"
        )
    if data["status"] == "active":
        from app.modules.knowledge.question_rules import checked_question, is_complete_question

        if checked_question(data["question"], "") != data[
            "question"
        ].strip() or not is_complete_question(data["question"]):
            raise AppError(
                422,
                "QUESTION_NOT_READY",
                "题干须是一个完整问题，不能包含评分、内部指令或多个独立问题",
            )
        for follow_up in data["follow_ups"]:
            if checked_question(
                follow_up, "", follow_up=True
            ) != follow_up.strip() or not is_complete_question(follow_up):
                raise AppError(
                    422,
                    "QUESTION_NOT_READY",
                    "每条追问须是一个完整问题，不超过 60 字且不包含评分或内部指令",
                )
        if (
            not data["reference_answer"].strip()
            or not data["key_points"]
            or (not data["scoring_rubric"])
        ):
            raise AppError(422, "QUESTION_NOT_READY", "启用前请补齐参考答案、答题要点和评分标准")
        if origin == "generated" and (not data.get("source_refs")):
            raise AppError(422, "QUESTION_SOURCE_REQUIRED", "生成题启用前必须保留有效资料引用")


async def list_bases(*, limit: int = 100, offset: int = 0, user: User, db: AsyncSession):
    rows, total = await repository.list_bases(db, user.id, limit, offset)
    return {"items": [await base_output(db, row) for row in rows], "total": total or 0}


async def create_base(*, body: BaseInput, user: User, db: AsyncSession):
    row = KnowledgeBase(user_id=user.id, **body.model_dump())
    repository.add_base(db, row)
    await db.commit()
    return await base_output(db, row)


async def import_builtin(*, user: User, db: AsyncSession):
    await lock_user(db, user.id)
    cards = load_builtin_cards()
    imported = []
    for role, name in (("backend", "后端工程基础"), ("agent", "Agent 开发基础")):
        row = await repository.find_builtin_base(db, role, user.id)
        if row is None:
            row = KnowledgeBase(
                user_id=user.id,
                name=name,
                role=role,
                builtin_key=role,
                description="基础知识与练习资料，包含技术原理、应用边界和参考来源。题目使用前需审核。",
            )
            repository.add_base(db, row)
            await db.flush()
        for card in [c for c in cards if c["role"] == role]:
            source = card.get("sources", [{}])[0]
            content = (
                "# "
                + card["title"]
                + "\n\n"
                + json.dumps(
                    {k: v for k, v in card.items() if k not in ("id", "title", "role", "sources")},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            await store_document(
                db,
                row.id,
                DocumentInput(
                    title=card["title"],
                    content=content,
                    source_url=source.get("url", ""),
                    source_version=source.get("applicable_version", "")[:100],
                    license="项目整理草稿；原始文档按来源许可",
                ),
            )
        imported.append(row)
    await db.commit()
    return {"items": [await base_output(db, row) for row in imported], "total": len(imported)}


async def get_base(*, base_id: str, user: User, db: AsyncSession):
    return await base_output(db, await owned_base(db, base_id, user.id))


async def patch_base(*, base_id: str, body: BasePatch, user: User, db: AsyncSession):
    row = await owned_base(db, base_id, user.id, lock=True)
    for key, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(row, key, value)
    await db.commit()
    return await base_output(db, row)


async def delete_base(*, base_id: str, user: User, db: AsyncSession):
    row = await owned_base(db, base_id, user.id, lock=True)
    generation_ids = list(await repository.list_generation_ids(db, base_id))
    from app.modules.jobs.service import cancel_for_resources

    await cancel_for_resources(db, generation_ids, kind="knowledge_generate")
    await repository.delete_base(db, row)
    await db.commit()


async def list_documents(
    *, base_id: str, limit: int = 100, offset: int = 0, user: User, db: AsyncSession
):
    await owned_base(db, base_id, user.id)
    rows, total = await repository.list_documents(db, base_id, limit, offset)
    return {"items": [await document_output(db, row) for row in rows], "total": total or 0}


async def add_text(*, base_id: str, body: DocumentInput, user: User, db: AsyncSession):
    await owned_base(db, base_id, user.id, lock=True)
    row = await store_document(db, base_id, body)
    await db.commit()
    return await document_output(db, row)


async def upload_document(
    *,
    base_id: str,
    name: str,
    raw: bytes,
    title: str = "",
    source_url: str = "",
    source_version: str = "",
    license: str = "",
    user: User,
    db: AsyncSession,
):
    await owned_base(db, base_id, user.id)
    name = Path((name or "document").replace("\\", "/")).name[:255]
    try:
        text = await asyncio.wait_for(asyncio.to_thread(parse_document, name, raw), 20)
    except TimeoutError as exc:
        raise AppError(408, "DOCUMENT_PARSE_TIMEOUT", "文档解析超时，请拆分后重试") from exc
    body = DocumentInput(
        title=title or name[:200],
        content=text,
        source_url=source_url,
        source_version=source_version,
        license=license,
    )
    await owned_base(db, base_id, user.id, lock=True)
    row = await store_document(db, base_id, body, name)
    await db.commit()
    return await document_output(db, row)


async def owned_document(db: AsyncSession, document_id: str, user_id: str) -> KnowledgeDocument:
    row = await repository.find_owned_document(db, document_id, user_id)
    if not row:
        raise AppError(404, "DOCUMENT_NOT_FOUND", "资料不存在")
    return row


async def get_document(*, document_id: str, user: User, db: AsyncSession):
    row = await owned_document(db, document_id, user.id)
    chunks = (await repository.list_document_chunks(db, row.id)).all()
    return {
        **await document_output(db, row),
        "content": row.content,
        "chunks": [fields(chunk, "id position content") for chunk in chunks],
    }


async def delete_document(*, document_id: str, user: User, db: AsyncSession):
    row = await owned_document(db, document_id, user.id)
    await owned_base(db, row.knowledge_base_id, user.id, lock=True)
    chunk_ids = set((await repository.list_chunk_ids(db, row.id)).all())
    questions = (await repository.list_base_questions(db, row.knowledge_base_id)).all()
    for question in questions:
        if any(ref["chunk_id"] in chunk_ids for ref in question.source_refs):
            question.status = "draft"
            question.version += 1
    await repository.delete_document(db, row)
    await db.commit()


async def search(*, base_id: str, body: SearchInput, user: User, db: AsyncSession):
    await owned_base(db, base_id, user.id)
    items = await retrieve(db, [base_id], body.query, body.limit)
    return {"items": items, "total": len(items), "search_mode": "keyword"}


async def ask(*, base_id: str, body: AskInput, user: User, db: AsyncSession):
    from app.integrations.llm.gateway import Gateway
    from app.modules.model_config.service import config_snapshot, resolve_model

    await owned_base(db, base_id, user.id)
    chunks = await retrieve(db, [base_id], body.question, 6)
    if not chunks:
        return {
            "answer": "资料中没有检索到相关依据，请补充资料或换用更具体的关键词。",
            "citations": [],
            "has_evidence": False,
        }
    config = config_snapshot(await resolve_model(db, "reporter"))
    result = await Gateway().json(
        config, "knowledge_answer", {"question": body.question, "sources": chunks}
    )
    answer = result.get("answer")
    refs = result.get("citations")
    if result.get("has_evidence") is False:
        return {
            "answer": "检索到的资料不足以支持回答，请补充更相关的资料。",
            "citations": [],
            "has_evidence": False,
        }
    by_id = {c["chunk_id"]: c for c in chunks}
    if (
        not isinstance(answer, str)
        or not answer.strip()
        or len(answer) > 12000
        or (not isinstance(refs, list))
        or (not refs)
        or (len(refs) > 6)
    ):
        raise AppError(502, "KNOWLEDGE_ANSWER_INVALID", "模型未返回可核对的引用，请重试")
    citations = []
    for ref in refs:
        source = by_id.get(ref.get("chunk_id")) if isinstance(ref, dict) else None
        if (
            not source
            or not isinstance(ref.get("quote"), str)
            or (not ref["quote"].strip())
            or (ref["quote"] not in source["text"])
        ):
            raise AppError(502, "KNOWLEDGE_ANSWER_INVALID", "模型引用未通过原文核验，请重试")
        if source not in citations:
            citations.append(source)
    return {"answer": answer, "citations": citations, "has_evidence": True}


async def list_questions(
    *,
    base_id: str,
    q: str = "",
    status: QuestionStatus | None = None,
    difficulty: Difficulty | None = None,
    question_type: QuestionType | None = None,
    limit: int = 20,
    offset: int = 0,
    user: User,
    db: AsyncSession,
):
    await owned_base(db, base_id, user.id)
    rows, total = await repository.list_questions(
        db, base_id, q, status, difficulty, question_type, limit, offset
    )
    return {"items": [question_output(row) for row in rows], "total": total or 0}


async def create_question(*, base_id: str, body: QuestionInput, user: User, db: AsyncSession):
    await owned_base(db, base_id, user.id, lock=True)
    data = body.model_dump()
    await validate_question(db, base_id, data, "manual")
    row = KnowledgeQuestion(knowledge_base_id=base_id, **data)
    repository.add_question(db, row)
    await db.commit()
    return question_output(row)


async def patch_question(*, question_id: str, body: QuestionPatch, user: User, db: AsyncSession):
    row = await owned_question(db, question_id, user.id)
    await owned_base(db, row.knowledge_base_id, user.id, lock=True)
    await repository.refresh_question(db, row)
    if body.version is not None and row.version != body.version:
        raise AppError(409, "QUESTION_VERSION_CONFLICT", "题目已更新，请刷新后重试")
    changes = body.model_dump(exclude_unset=True, exclude_none=True, exclude={"version"})
    data = QuestionInput.model_validate(
        {
            **{k: v for k, v in question_output(row).items() if k in QuestionInput.model_fields},
            **changes,
        }
    ).model_dump()
    if (
        any(key != "status" and data[key] != getattr(row, key) for key in changes)
        and "status" not in changes
    ):
        data["status"] = "draft"
    await validate_question(db, row.knowledge_base_id, data, row.origin)
    for key, value in data.items():
        setattr(row, key, value)
    row.version += 1
    await db.commit()
    return question_output(row)


async def delete_question(*, question_id: str, user: User, db: AsyncSession):
    row = await owned_question(db, question_id, user.id)
    await owned_base(db, row.knowledge_base_id, user.id, lock=True)
    await repository.delete_question(db, row)
    await db.commit()


async def build_knowledge_snapshot(
    db: AsyncSession,
    user_id: str,
    knowledge_base_ids: list[str],
    question_ids: list[str],
    use_question_bank: bool,
    query: str,
    difficulty: str,
) -> dict[str, Any]:
    base_ids = list(dict.fromkeys(knowledge_base_ids))
    if len(base_ids) > 5 or len(question_ids) > 30:
        raise AppError(422, "KNOWLEDGE_SELECTION_LIMIT", "每场最多选择 5 个知识库和 30 个候选题目")
    bases = [await owned_base(db, identifier, user_id) for identifier in base_ids]
    if (use_question_bank or question_ids) and (not bases):
        raise AppError(422, "KNOWLEDGE_SELECTION_REQUIRED", "请先选择知识库")
    if question_ids and (not use_question_bank):
        raise AppError(422, "QUESTION_BANK_REQUIRED", "指定题目时请启用题库")
    chunks = await retrieve(db, base_ids, query, 10)
    questions = []
    if use_question_bank:
        rows = await repository.selected_questions(db, base_ids, question_ids, difficulty)
        if not rows or (question_ids and {r.id for r in rows} != set(question_ids)):
            raise AppError(
                422,
                "QUESTION_BANK_NOT_READY",
                "所选知识库没有符合当前难度的已启用题目，请先审核启用题目或调整难度",
            )
        for row in rows:
            data = question_output(row)
            await validate_question(db, row.knowledge_base_id, data, row.origin)
            data["source_refs"] = await validate_sources(db, row.knowledge_base_id, row.source_refs)
            questions.append(
                {
                    key: value
                    for key, value in data.items()
                    if key not in ("created_at", "updated_at")
                }
            )
    referenced_ids = list(
        dict.fromkeys(ref["chunk_id"] for question in questions for ref in question["source_refs"])
    )
    if len(referenced_ids) > 100:
        raise AppError(
            422, "KNOWLEDGE_SELECTION_LIMIT", "候选题目引用资料过多，请减少选择的题目或知识库"
        )
    if referenced_ids:
        source_rows = (await repository.find_snapshot_sources(db, base_ids, referenced_ids)).all()
        pinned = [
            {
                "chunk_id": chunk.id,
                "document_id": document.id,
                "title": document.title,
                "text": chunk.content,
                "source_url": document.source_url,
                "source_version": document.source_version,
                "license": document.license,
                "score": 0.0,
            }
            for chunk, document in source_rows
        ]
        pinned_ids = {source["chunk_id"] for source in pinned}
        chunks = pinned + [source for source in chunks if source["chunk_id"] not in pinned_ids]
    return {
        "version": "knowledge_v1",
        "retrieval_mode": "keyword",
        "knowledge_bases": [fields(row, "id name role") for row in bases],
        "chunks": chunks,
        "questions": questions,
    }


MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_TEXT_SIZE = 200000
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 120


def split_content(text: str) -> list[str]:
    """Keep bounded, overlapping passages so citations remain exact substrings."""
    result = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            boundary = max(
                text.rfind("\n", start + CHUNK_SIZE // 2, end),
                text.rfind("。", start + CHUNK_SIZE // 2, end),
            )
            if boundary >= 0:
                end = boundary + 1
        passage = text[start:end].strip()
        if passage:
            result.append(passage)
        if end == len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return result


def parse_document(name: str, body: bytes) -> str:
    if not body or len(body) > MAX_FILE_SIZE:
        raise AppError(413, "FILE_TOO_LARGE", "请上传非空且不超过 5 MB 的文件")
    suffix = Path(name).suffix.lower()
    try:
        if suffix in (".md", ".txt"):
            result = body.decode("utf-8-sig")
        elif suffix == ".pdf" and body.startswith(b"%PDF-"):
            import pymupdf

            with pymupdf.open(stream=body, filetype="pdf") as document:
                if document.page_count > 100:
                    raise AppError(400, "FILE_TOO_MANY_PAGES", "知识资料最多 100 页，请拆分上传")
                texts = []
                size = 0
                for page in document:
                    text = page.get_text()
                    size += len(text)
                    if size > MAX_TEXT_SIZE:
                        raise AppError(413, "DOCUMENT_TOO_LONG", "单份资料最多 20 万字，请拆分上传")
                    texts.append(text)
                result = "\n".join(texts)
        elif suffix == ".docx" and body.startswith(b"PK\x03\x04"):
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                members = archive.infolist()
                if (
                    len(members) > 2000
                    or sum(item.file_size for item in members) > 30 * 1024 * 1024
                ):
                    raise AppError(400, "FILE_TYPE_NOT_ALLOWED", "DOCX 解压内容过大，请拆分资料")
                if "word/document.xml" not in archive.namelist():
                    raise ValueError("missing document")
            from docx import Document

            document = Document(io.BytesIO(body))
            paragraphs = [p.text for p in document.paragraphs]
            paragraphs.extend(
                " ".join(cell.text for cell in row.cells)
                for table in document.tables
                for row in table.rows
            )
            result = "\n".join(paragraphs)
        else:
            raise AppError(
                400, "FILE_TYPE_NOT_ALLOWED", "支持文字版 PDF、DOCX、UTF-8 Markdown 和 TXT 文件"
            )
    except AppError:
        raise
    except Exception as exc:
        raise AppError(
            400, "DOCUMENT_PARSE_FAILED", "无法读取文件，请使用有效的文字版 PDF、DOCX 或 UTF-8 文本"
        ) from exc
    result = result.replace("\x00", "").strip()
    if len(result) < 20:
        raise AppError(400, "DOCUMENT_TEXT_MISSING", "提取到的文字不足，请使用文字版文件或粘贴正文")
    if len(result) > MAX_TEXT_SIZE:
        raise AppError(413, "DOCUMENT_TOO_LONG", "单份资料最多 20 万字，请拆分上传")
    return result


async def store_document(
    db: AsyncSession, base_id: str, body: DocumentInput, file_name: str = ""
) -> KnowledgeDocument:
    content = body.content.replace("\x00", "").strip()
    content_hash = hashlib.sha256(content.encode()).hexdigest()
    existing = await repository.find_document_by_hash(db, base_id, content_hash)
    if existing:
        return existing
    row = KnowledgeDocument(
        **{**body.model_dump(), "content": content},
        knowledge_base_id=base_id,
        file_name=file_name,
        content_hash=content_hash,
    )
    repository.add_document(db, row)
    await db.flush()
    repository.add_document_chunks(db, row.id, split_content(content))
    await db.flush()
    return row


def keywords(query: str) -> list[str]:
    values = re.findall("[a-zA-Z0-9_+.#-]{2,}|[\\u4e00-\\u9fff]+", query.lower())
    terms: list[str] = []
    stop = {
        "什么",
        "如何",
        "怎样",
        "哪些",
        "为什么",
        "请问",
        "可以",
        "一个",
        "是否",
        "说明",
        "介绍",
        "一下",
        "问题",
        "怎么",
        "的",
        "是",
    }
    for value in values:
        if re.fullmatch("[\\u4e00-\\u9fff]+", value) and len(value) > 2:
            terms.extend(
                value[i : i + 2] for i in range(len(value) - 1) if value[i : i + 2] not in stop
            )
        elif value not in stop:
            terms.append(value)
    return list(dict.fromkeys(terms))[:24]


async def retrieve(
    db: AsyncSession, base_ids: list[str], query: str, limit: int = 6, *, allow_browse: bool = False
) -> list[dict[str, Any]]:
    if not base_ids:
        return []
    terms = keywords(query)
    if not terms and (not allow_browse):
        return []
    rows = await repository.search_chunks(db, base_ids, terms, limit)
    return [
        {
            "chunk_id": chunk.id,
            "document_id": document.id,
            "title": document.title,
            "text": chunk.content,
            "source_url": document.source_url,
            "source_version": document.source_version,
            "license": document.license,
            "score": float(rank),
        }
        for chunk, document, rank in rows
    ]


async def sources_for_generation(
    db: AsyncSession, base_id: str, topic: str
) -> list[dict[str, Any]]:
    sources = await retrieve(db, [base_id], topic, 12, allow_browse=not topic)
    if not sources:
        raise AppError(
            422, "KNOWLEDGE_SOURCE_REQUIRED", "没有找到可用于出题的资料，请先上传资料或调整出题主题"
        )
    return sources


async def owned_generation(
    db: AsyncSession, generation_id: str, user_id: str
) -> KnowledgeGeneration:
    row = await repository.find_owned_generation(db, generation_id, user_id)
    if not row:
        raise AppError(404, "GENERATION_NOT_FOUND", "生成任务不存在")
    return row


async def start_generation(*, base_id: str, body: GenerationInput, user: User, db: AsyncSession):
    from app.modules.jobs.service import dispatch_pending, enqueue
    from app.modules.model_config.service import config_snapshot, resolve_model

    await owned_base(db, base_id, user.id, lock=True)
    active = await repository.find_active_generation(db, base_id)
    if active:
        raise AppError(409, "GENERATION_ALREADY_ACTIVE", "该知识库已有生成任务，请等待完成后重试")
    sources = await sources_for_generation(db, base_id, body.topic)
    config = config_snapshot(await resolve_model(db, "reporter"))
    row = KnowledgeGeneration(
        knowledge_base_id=base_id,
        requested_count=body.count,
        difficulty=body.difficulty,
        question_type=body.question_type,
        topic=body.topic,
        source_snapshot=sources,
        model_config=config,
    )
    repository.add_generation(db, row)
    await db.flush()
    await enqueue(db, "knowledge_generate", row.id, row.version)
    await db.commit()
    await dispatch_pending()
    return generation_output(row)


async def list_generations(*, base_id: str, limit: int = 20, user: User, db: AsyncSession):
    await owned_base(db, base_id, user.id)
    rows, total = await repository.list_generations(db, base_id, limit)
    return {"items": [generation_output(row) for row in rows], "total": total or 0}


async def get_generation(*, generation_id: str, user: User, db: AsyncSession):
    return generation_output(await owned_generation(db, generation_id, user.id))


async def retry_generation(*, generation_id: str, user: User, db: AsyncSession):
    from app.modules.jobs.service import dispatch_pending, enqueue
    from app.modules.model_config.service import config_snapshot, resolve_model

    row = await owned_generation(db, generation_id, user.id)
    await owned_base(db, row.knowledge_base_id, user.id, lock=True)
    await repository.refresh_generation(db, row)
    if row.status != "failed":
        raise AppError(409, "GENERATION_NOT_FAILED", "只有失败的任务可以重试")
    other = await repository.find_active_generation(db, row.knowledge_base_id)
    if other:
        raise AppError(409, "GENERATION_ALREADY_ACTIVE", "该知识库已有生成任务")
    row.source_snapshot = await sources_for_generation(db, row.knowledge_base_id, row.topic)
    row.model_config = config_snapshot(await resolve_model(db, "reporter"))
    row.version += 1
    row.status = "pending"
    row.error = None
    row.generated_count = 0
    await enqueue(db, "knowledge_generate", row.id, row.version)
    await db.commit()
    await dispatch_pending()
    return generation_output(row)


async def generate_questions(identifier: str, expected_version: int) -> None:
    from app.integrations.llm.gateway import Gateway

    async with async_session() as db:
        row = await repository.get_task_resource(db, identifier)
        if not row or row.version != expected_version or row.status not in ("pending", "running"):
            return
        row.status = "running"
        config, sources = (dict(row.model_config), list(row.source_snapshot))
        base_id, count, difficulty, question_type = (
            row.knowledge_base_id,
            row.requested_count,
            row.difficulty,
            row.question_type,
        )
        payload = {
            "sources": sources,
            "count": count,
            "difficulty": difficulty,
            "question_type": question_type,
            "topic": row.topic,
            "output_schema": QuestionInput.model_json_schema(),
        }
        await db.commit()
    try:
        result = await Gateway().json(config, "knowledge_questions", payload)
        raw = result.get("questions")
        if not isinstance(raw, list) or not raw or len(raw) > count:
            raise AppError(502, "QUESTION_GENERATION_INVALID", "模型返回的题目数量无效，请重试")
        source_map = {source["chunk_id"]: source["text"] for source in sources}
        prepared = []
        seen = set()
        for entry in raw:
            parsed = QuestionInput.model_validate(entry)
            data = {
                **parsed.model_dump(),
                "status": "draft",
                "difficulty": difficulty,
                "question_type": question_type,
            }
            if (
                not data["source_refs"]
                or not data["reference_answer"]
                or (not data["key_points"])
                or (not data["scoring_rubric"])
            ):
                raise AppError(
                    502, "QUESTION_GENERATION_INVALID", "题目缺少答案、评分标准或来源，请重试"
                )
            for ref in data["source_refs"]:
                if (
                    ref["chunk_id"] not in source_map
                    or ref["quote"] not in source_map[ref["chunk_id"]]
                ):
                    raise AppError(
                        502, "QUESTION_GENERATION_INVALID", "生成题引用没有通过资料快照核验，请重试"
                    )
            if data["question"] in seen:
                continue
            seen.add(data["question"])
            prepared.append(data)
        async with async_session() as db:
            base = await repository.lock_base(db, base_id)
            row = await repository.get_task_resource(db, identifier)
            if not base or not row or row.version != expected_version or (row.status != "running"):
                return
            for data in prepared:
                await validate_sources(db, base_id, data["source_refs"])
                await validate_question(db, base_id, data, "generated")
            repository.add_generated_questions(db, base_id, prepared)
            row.status = "succeeded"
            row.generated_count = len(prepared)
            row.error = (
                None
                if len(prepared) == count
                else f"本次生成 {len(prepared)} 道有效草稿，少于请求的 {count} 道；可补充资料后继续生成。"
            )
            await db.commit()
    except Exception as exc:
        message = (
            exc.message
            if isinstance(exc, AppError)
            else "模型返回的题目格式不符合要求，请重试"
            if isinstance(exc, (ValidationError, ValueError, TypeError))
            else "题目生成失败，请检查模型设置后重试"
        )
        async with async_session() as db:
            await repository.save_generation_failure(db, expected_version, identifier, message)
            await db.commit()


@dataclass
class LibraryPack:
    pack_id: str
    base: BaseInput
    documents: dict[str, DocumentInput]
    questions: list[dict[str, Any]]
    notice: DocumentInput


def load_pack(path: Path) -> LibraryPack:
    """Validate file hashes, licenses and exact citations before opening a transaction."""
    directory = path.resolve()
    manifest = json.loads((directory / "manifest.json").read_text())
    identifier = manifest["pack_id"]
    if not isinstance(identifier, str) or not 1 <= len(identifier) <= 64:
        raise ValueError("资料包标识必须为 1–64 字符")
    base = BaseInput.model_validate({key: manifest[key] for key in ("name", "role", "description")})
    # Renaming a library must not change the source notice hash on repeat import.
    source_notice_name = manifest.get("source_notice_name", base.name)
    if not isinstance(source_notice_name, str) or not 1 <= len(source_notice_name.strip()) <= 100:
        raise ValueError("资料来源说明名称必须为 1–100 字符")
    documents = {}
    source_lines = []
    for entry in manifest["documents"]:
        file = (directory / entry["file"]).resolve()
        if not file.is_relative_to(directory) or not file.is_file():
            raise ValueError("资料文件必须位于本资料包内")
        raw = file.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"资料文件校验失败：{entry['id']}")
        if entry["id"] in documents:
            raise ValueError("资料标识重复")
        body = DocumentInput.model_validate(
            {
                "title": entry["title"],
                "content": raw.decode("utf-8"),
                "source_url": entry["source_url"],
                "source_version": entry["source_version"],
                "license": entry["license"],
            }
        )
        if not body.source_url or not body.source_version or (not body.license):
            raise ValueError("收集资料必须保留出处、固定版本和许可")
        documents[entry["id"]] = body
        source_lines.append(
            f"- {body.title}\n  出处：{body.source_url}\n  版本：{body.source_version}\n  许可：{body.license}\n  SHA-256：{entry['sha256']}"
        )
    if not documents:
        raise ValueError("资料包没有文档")
    licenses = [
        file
        for file in sorted(directory.iterdir())
        if file.is_file() and file.name.upper().startswith(("LICENSE", "NOTICE", "ATTRIBUTION"))
    ]
    if not licenses:
        raise ValueError("资料包必须包含许可与署名文件")
    notice = DocumentInput(
        title="资料来源与许可说明",
        content=f"# {source_notice_name}：资料来源与许可\n\n文档保留固定版本的原文；题目为依据资料整理的学习草稿，未经技术专家审核。资料存在版本和场景边界，允许合理多解。\n\n"
        + "\n".join(source_lines)
        + "\n\n"
        + "\n\n".join(f"## {file.name}\n\n{file.read_text()}" for file in licenses),
        source_url=next(iter(documents.values())).source_url,
        source_version=identifier,
        license="本篇保留各来源许可与署名；请按对应原文许可使用",
    )
    ids = set()
    questions = []
    for entry in manifest["questions"]:
        if not isinstance(entry["id"], str) or not entry["id"] or entry["id"] in ids:
            raise ValueError("题目标识缺失或重复")
        ids.add(entry["id"])
        document = documents.get(entry["document_id"])
        quote = entry["quote"]
        if (
            not document
            or not isinstance(quote, str)
            or (not quote.strip())
            or (len(quote) > 2000)
            or (not any(quote in chunk for chunk in split_content(document.content)))
        ):
            raise ValueError(f"题目引用不属于有效原文片段：{entry['id']}")
        question_body = QuestionInput.model_validate(
            {
                key: value
                for key, value in entry.items()
                if key in QuestionInput.model_fields and key not in ("source_refs", "status")
            }
        )
        if (
            not question_body.reference_answer.strip()
            or not question_body.key_points
            or (not question_body.scoring_rubric)
        ):
            raise ValueError(f"题目缺少参考答案或评分要点：{entry['id']}")
        from app.modules.knowledge.question_rules import checked_question, is_complete_question

        if checked_question(
            question_body.question, ""
        ) != question_body.question or not is_complete_question(question_body.question):
            raise ValueError(f"题干需要是一个完整、明确的问题：{entry['id']}")
        if any(
            checked_question(question, "", follow_up=True) != question
            or not is_complete_question(question)
            for question in question_body.follow_ups
        ):
            raise ValueError(f"追问需要是一个完整、明确的问题：{entry['id']}")
        questions.append(
            {
                "id": entry["id"],
                "document_id": entry["document_id"],
                "quote": quote,
                "body": question_body,
            }
        )
    if not questions:
        raise ValueError("资料包没有配套题目")
    return LibraryPack(identifier, base, documents, questions, notice)


async def import_pack(db: AsyncSession, user_id: str, pack: LibraryPack) -> dict[str, Any]:
    """The caller commits; a stable question ID preserves edits on a repeat import."""
    user = await lock_user(db, user_id)
    if not user or user.status != "active":
        raise ValueError("目标账号不存在或不可用")
    base = await repository.find_builtin_base(db, pack.pack_id, user_id)
    if base is None:
        base = KnowledgeBase(user_id=user_id, builtin_key=pack.pack_id, **pack.base.model_dump())
        repository.add_base(db, base)
        await db.flush()
    saved = {}
    created_documents = 0
    for identifier, body in {**pack.documents, "__license_notice__": pack.notice}.items():
        content_hash = hashlib.sha256(body.content.strip().encode()).hexdigest()
        existing = await repository.find_document_id_by_hash(db, base.id, content_hash)
        document = await store_document(db, base.id, body)
        saved[identifier] = document
        created_documents += existing is None
    created_questions = 0
    preserved_questions = 0
    questions_needing_source_review = []
    for entry in pack.questions:
        identifier = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL, f"mock-interview-library/{user_id}/{pack.pack_id}/{entry['id']}"
            )
        )
        existing_question = await repository.get_question(db, identifier)
        if existing_question:
            if existing_question.knowledge_base_id != base.id:
                raise ValueError("题目标识与其他资料包冲突")
            try:
                await validate_sources(db, base.id, existing_question.source_refs)
            except AppError:
                questions_needing_source_review.append(existing_question.id)
            preserved_questions += 1
            continue
        document = saved[entry["document_id"]]
        chunks = (await repository.list_document_chunks(db, document.id)).all()
        chunk = next((chunk for chunk in chunks if entry["quote"] in chunk.content), None)
        if not chunk:
            raise ValueError("入库后的引用与原始资料不一致")
        data = entry["body"].model_dump()
        data.update(status="draft", source_refs=[{"chunk_id": chunk.id, "quote": entry["quote"]}])
        await validate_question(db, base.id, {**data, "status": "active"}, "collected")
        repository.add_collected_question(db, base.id, data, identifier)
        created_questions += 1
    await db.flush()
    return {
        "pack_id": pack.pack_id,
        "knowledge_base_id": base.id,
        "name": base.name,
        "new_documents": created_documents,
        "new_questions": created_questions,
        "preserved_questions": preserved_questions,
        "questions_needing_source_review": questions_needing_source_review,
    }


async def clear_personal_data(db, user_id):
    from app.modules.jobs.service import cancel_for_resources

    identifiers = await repository.personal_generation_ids(db, user_id)
    await cancel_for_resources(db, identifiers)
    await repository.delete_personal_data(db, user_id)
    return []


async def export_personal_data(db, user_id, data, files):
    from app.modules.accounts.service import serialize_record

    bases = await repository.personal_bases(db, user_id)
    for base in bases:
        library = serialize_record(
            base, ("id", "name", "description", "role", "created_at", "updated_at")
        )
        library["documents"] = []
        for document in await repository.documents_for_export(db, base.id):
            item = serialize_record(
                document,
                (
                    "id",
                    "title",
                    "file_name",
                    "content",
                    "content_hash",
                    "source_url",
                    "source_version",
                    "license",
                    "created_at",
                ),
            )
            item["chunks"] = [
                serialize_record(chunk, ("id", "position", "content"))
                for chunk in await repository.chunks_for_export(db, document.id)
            ]
            library["documents"].append(item)
        library["questions"] = [
            serialize_record(
                question,
                (
                    "id",
                    "question",
                    "question_type",
                    "reference_answer",
                    "key_points",
                    "scoring_rubric",
                    "follow_ups",
                    "source_refs",
                    "difficulty",
                    "status",
                    "origin",
                    "version",
                    "created_at",
                    "updated_at",
                ),
            )
            for question in await repository.questions_for_export(db, base.id)
        ]
        data["knowledge_bases"].append(library)


async def validate_job(db, identifier, version):
    row = await repository.get_task_resource(db, identifier)
    return bool(row and row.status in ("pending", "running") and (row.version == version))


async def execute_job(identifier, version, payload):
    await generate_questions(identifier, version)


async def fail_job(db, identifier, version):
    await repository.fail_task_resource(db, identifier, version)


async def job_outcome(db, identifier, version):
    row = await repository.get_task_resource(db, identifier)
    if not row or row.version != version:
        return ("cancelled", None)
    if row.status != "succeeded":
        return ("failed", row.error or "题目生成未完成，请重试")
    return ("succeeded", None)


def load_builtin_cards() -> list[dict[str, Any]]:
    """Read the knowledge-owned, versioned source cards without shared mutable state."""
    return json.loads(
        (Path(__file__).resolve().parent / "content" / "knowledge_cards.json").read_text()
    )
