import hashlib
import json

import pytest
from sqlalchemy import delete, func, select

from app.model_registry import KnowledgeChunk, KnowledgeDocument, KnowledgeQuestion
from app.modules.knowledge.service import import_pack, load_pack


def write_pack(directory):
    directory.mkdir()
    content = "# 事务与重试\n\n请求超时不代表服务端没有执行。业务幂等需要结合请求标识和结果查询设计。"
    (directory / "document.md").write_text(content)
    (directory / "LICENSE.txt").write_text("原创测试资料，仅用于验证导入器及引用归属。")
    manifest = {
        "pack_id": "test_pack", "name": "事务资料", "description": "测试资料包", "role": "backend",
        "documents": [{"id": "doc", "title": "事务与重试", "file": "document.md", "source_url": "https://example.org/source/commit", "source_version": "test-version", "license": "原创测试材料", "sha256": hashlib.sha256(content.encode()).hexdigest()}],
        "questions": [{"id": "retry", "document_id": "doc", "quote": "请求超时不代表服务端没有执行。", "question": "请求超时后直接重试有什么风险？", "reference_answer": "原请求可能已提交，重复请求可能产生重复副作用。", "key_points": ["区分超时与业务执行结果"], "scoring_rubric": ["指出重复副作用的风险"], "follow_ups": ["你会怎样查询原请求的结果？"], "difficulty": "junior", "question_type": "knowledge"}],
    }
    (directory / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
    return manifest


@pytest.mark.asyncio
async def test_import_preserves_user_edits_and_links_exact_source(db, admin, tmp_path):
    directory = tmp_path / "pack"
    write_pack(directory)
    pack = load_pack(directory)
    first = await import_pack(db, admin["id"], pack)
    await db.commit()
    assert first["new_documents"] == 2 and first["new_questions"] == 1
    question = await db.scalar(select(KnowledgeQuestion))
    assert question.status == "draft" and question.origin == "collected"
    reference = question.source_refs[0]
    chunk = await db.get(KnowledgeChunk, reference["chunk_id"])
    assert reference["quote"] in chunk.content
    question.reference_answer = "用户核对后的答案，不应被重复导入覆盖。"
    await db.commit()
    second = await import_pack(db, admin["id"], pack)
    await db.commit()
    assert second["new_documents"] == 0 and second["new_questions"] == 0
    assert second["preserved_questions"] == 1
    await db.refresh(question)
    assert question.reference_answer == "用户核对后的答案，不应被重复导入覆盖。"
    assert await db.scalar(select(func.count()).select_from(KnowledgeDocument)) == 2
    await db.execute(delete(KnowledgeDocument).where(KnowledgeDocument.id == chunk.document_id))
    await db.commit()
    restored = await import_pack(db, admin["id"], pack)
    await db.commit()
    assert restored["new_documents"] == 1
    assert restored["questions_needing_source_review"] == [question.id]
    assert question.reference_answer == "用户核对后的答案，不应被重复导入覆盖。"


def test_tampered_file_or_fabricated_quote_cannot_enter_import(tmp_path):
    directory = tmp_path / "pack"
    manifest = write_pack(directory)
    (directory / "document.md").write_text("资料已被改写，不再匹配固定文件哈希。")
    with pytest.raises(ValueError, match="校验失败"):
        load_pack(directory)
    manifest = write_pack(tmp_path / "fresh")
    manifest["questions"][0]["quote"] = "原文没有这句话。"
    (tmp_path / "fresh/manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
    with pytest.raises(ValueError, match="引用不属于"):
        load_pack(tmp_path / "fresh")
