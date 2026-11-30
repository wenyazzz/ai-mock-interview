import asyncio
import io
import re
import zipfile
from pathlib import Path

from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session
from app.core.errors import AppError
from app.core.principals import Actor as User
from app.core.security import utcnow, uuid7
from app.modules.accounts.service import lock_user
from app.modules.jobs.service import cancel_for_resources, set_payload
from app.modules.model_config.service import config_snapshot, get_config, resolve_model
from app.modules.resumes import repository
from app.modules.resumes.models import Resume
from app.modules.resumes.schemas import ParsedResume, ResumePatch, ResumeRetryInput

MAX_FILE_SIZE = 5 * 1024 * 1024
_upload_lock = asyncio.Lock()
_retry_lock = asyncio.Lock()


def redact_text(text: str, *, redact_heading: bool = True) -> str:
    text = re.sub("[\\w.+-]+@[\\w.-]+\\.[a-zA-Z]{2,}", "[邮箱已移除]", text)
    text = re.sub("(?<!\\d)(?:\\+?86[- ]?)?1[3-9]\\d{9}(?!\\d)", "[手机号已移除]", text)
    text = re.sub("(?<!\\d)\\d{17}[\\dXx](?!\\d)", "[证件号已移除]", text)
    text = re.sub("(?m)^\\s*(姓名|Name)\\s*[:：]\\s*\\S+.*$", "[姓名已移除]", text)
    lines = text.splitlines()
    if redact_heading and lines and re.fullmatch("[\\u4e00-\\u9fff]{2,4}", lines[0].strip()):
        lines[0] = "[姓名已移除]"
    return "\n".join(lines)


def redact_structure(value):
    if isinstance(value, str):
        return redact_text(value, redact_heading=False)
    if isinstance(value, dict):
        return {
            key: redact_structure(item)
            for key, item in value.items()
            if key.lower()
            not in {"phone", "email", "id_number", "contact", "姓名", "电话", "邮箱", "身份证"}
        }
    if isinstance(value, list):
        return [redact_structure(item) for item in value]
    return value


def validate_file(name: str, body: bytes) -> str:
    if len(body) > MAX_FILE_SIZE:
        raise AppError(413, "FILE_TOO_LARGE", "文件不能超过 5 MB")
    extension = Path(name).suffix.lower()
    if extension == ".pdf" and body.startswith(b"%PDF-"):
        return "application/pdf"
    if extension == ".docx" and body.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                members = archive.infolist()
                if (
                    len(members) > 2000
                    or sum(item.file_size for item in members) > 50 * 1024 * 1024
                ):
                    raise AppError(
                        400, "FILE_TYPE_NOT_ALLOWED", "DOCX 解压内容过大，请使用较小的文字版简历"
                    )
                if (
                    "word/document.xml" in archive.namelist()
                    and "[Content_Types].xml" in archive.namelist()
                ):
                    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        except zipfile.BadZipFile:
            pass
    raise AppError(400, "FILE_TYPE_NOT_ALLOWED", "只支持有效的 PDF 或 DOCX 文件")


def extract_text(path: Path, mime: str) -> str:
    if mime == "application/pdf":
        import pymupdf

        with pymupdf.open(path) as document:
            if document.page_count > 50:
                raise AppError(400, "FILE_TOO_MANY_PAGES", "简历最多 50 页，请上传较精简的版本")
            return "\n".join(page.get_text() for page in document)
    from docx import Document

    document = Document(str(path))
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    paragraphs.extend(
        " ".join(cell.text for cell in row.cells) for table in document.tables for row in table.rows
    )
    return "\n".join(paragraphs)


def resume_output(resume: Resume):
    return {
        key: getattr(resume, key)
        for key in (
            "id",
            "file_name",
            "size",
            "mime",
            "parse_status",
            "parsed",
            "is_default",
            "version",
            "confirmed_at",
            "created_at",
            "error_message",
        )
    }


async def owned_resume(db: AsyncSession, identifier: str, user_id: str) -> Resume:
    row = await repository.find_owned_resume(db, identifier, user_id)
    if not row:
        raise AppError(404, "NOT_FOUND", "简历不存在")
    return row


async def upload_resume(*, name: str, body: bytes, user: User, db: AsyncSession):
    name = Path(name or "resume").name[:255]
    mime = validate_file(name, body)
    async with _upload_lock:
        await lock_user(db, user.id)
        count = await repository.count_user_resumes(db, user.id)
        if (count or 0) >= 5:
            raise AppError(409, "RESUME_LIMIT", "最多保存 5 份简历，请先删除不需要的版本")
        config = await resolve_model(db, "resume_parser")
        identifier = uuid7()
        file_key = f"resumes/{user.id}/{identifier}{Path(name).suffix.lower()}"
        path = settings.data_dir / file_key
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, body)
        row = Resume(
            id=identifier,
            user_id=user.id,
            file_key=file_key,
            file_name=name,
            mime=mime,
            size=len(body),
            parsed={},
            parse_status="parsing",
        )
        repository.add_resume(db, row)
        from app.modules.jobs.service import dispatch_pending, enqueue

        job = await enqueue(db, "resume_parse", identifier)
        await set_payload(db, job.id, {"model_config": config_snapshot(config)})
        await db.commit()
        await dispatch_pending()
        return resume_output(row)


async def retry_resume(*, resume_id: str, data: ResumeRetryInput, user: User, db: AsyncSession):
    from app.modules.jobs.service import dispatch_pending, enqueue

    async with _retry_lock:
        row = await owned_resume(db, resume_id, user.id)
        if row.parse_status != "failed":
            raise AppError(409, "INVALID_STATE", "只有解析失败的简历可以重新解析")
        if not (settings.data_dir / row.file_key).is_file():
            raise AppError(404, "RESUME_FILE_MISSING", "原文件已不存在，请重新上传简历")
        config = (
            await get_config(db, data.model_config_id)
            if data.model_config_id
            else await resolve_model(db, "resume_parser")
        )
        if not config:
            raise AppError(404, "NOT_FOUND", "所选解析模型不存在")
        if data.model_config_id and (not config.last_test or not config.last_test.get("ok")):
            raise AppError(409, "MODEL_NOT_CONFIGURED", "请选择测试通过的解析模型")
        previous_version = row.version
        changed = await repository.claim_parse_retry(db, previous_version, resume_id, user.id)
        if not isinstance(changed, CursorResult) or changed.rowcount != 1:
            await db.rollback()
            raise AppError(409, "VERSION_CONFLICT", "这份简历已开始新的解析，请刷新查看状态")
        await cancel_for_resources(db, [resume_id], kind="resume_parse", clear_lease=True)
        job = await enqueue(db, "resume_parse", resume_id, resource_version=previous_version + 1)
        await set_payload(db, job.id, {"model_config": config_snapshot(config)})
        await db.commit()
        await repository.refresh_resume(db, row)
    await dispatch_pending()
    return resume_output(row)


async def list_resumes(*, cursor: str | None = None, limit: int = 50, user: User, db: AsyncSession):
    rows = await repository.list_owned(db, user.id)
    start = (
        next((index + 1 for index, row in enumerate(rows) if row.id == cursor), 0) if cursor else 0
    )
    page = rows[start : start + limit]
    return {
        "items": [resume_output(row) for row in page],
        "next_cursor": page[-1].id if len(rows) > start + limit else None,
    }


async def detail(*, resume_id: str, user: User, db: AsyncSession):
    return resume_output(await owned_resume(db, resume_id, user.id))


async def original_file(*, resume_id: str, user: User, db: AsyncSession):
    row = await owned_resume(db, resume_id, user.id)
    path = settings.data_dir / row.file_key
    if not path.is_file():
        raise AppError(404, "NOT_FOUND", "原文件不存在")
    return (path, row.mime, row.file_name)


async def patch_resume(*, resume_id: str, data: ResumePatch, user: User, db: AsyncSession):
    row = await owned_resume(db, resume_id, user.id)
    if row.parse_status == "parsing":
        raise AppError(409, "INVALID_STATE", "简历还在解析，请稍后核对")
    if data.parsed is not None:
        structured = ParsedResume.model_validate(
            redact_structure(data.parsed.model_dump())
        ).model_dump()
        changed = row.parsed != structured
        row.parsed = structured
        if changed:
            row.version += 1
            row.confirmed_at = None
            row.parse_status = "parsed"
    if data.confirmed:
        ParsedResume.model_validate(row.parsed)
        if not any(
            row.parsed.get(field) for field in ("education", "internships", "projects", "skills")
        ):
            raise AppError(422, "VALIDATION_FAILED", "请至少补充一项教育、经历或技能后确认")
        row.confirmed_at = utcnow()
        row.parse_status = "confirmed"
        row.version += 1
    elif data.confirmed is False:
        row.confirmed_at = None
        row.parse_status = "parsed"
    if data.is_default:
        await repository.unset_user_defaults(db, user.id)
        row.is_default = True
    elif data.is_default is False:
        row.is_default = False
    await db.commit()
    return resume_output(row)


async def delete_resume(*, resume_id: str, user: User, db: AsyncSession):
    row = await owned_resume(db, resume_id, user.id)
    await cancel_for_resources(db, [resume_id])
    path = settings.data_dir / row.file_key
    await repository.delete_resume(db, row)
    await db.commit()
    path.unlink(missing_ok=True)
    return {"ok": True}


async def parse_resume(identifier: str, expected_version: int = 1, config: dict | None = None):
    async with async_session() as db:
        row = await repository.get_task_resource(db, identifier)
        if (
            not row
            or row.deleted_at
            or row.parse_status != "parsing"
            or (row.version != expected_version)
        ):
            return
        path, mime = (settings.data_dir / row.file_key, row.mime)
    try:
        if config is None:
            async with async_session() as configuration_db:
                config = config_snapshot(await resolve_model(configuration_db, "resume_parser"))
        text = await asyncio.wait_for(asyncio.to_thread(extract_text, path, mime), timeout=20)
        if len(re.sub("\\s", "", text)) < 100:
            raise AppError(
                400, "SCANNED_RESUME", "文件文字太少，可能是扫描件，请上传文字版 PDF 或 DOCX"
            )
        redacted = redact_text(text)[:30000]
        from app.integrations.llm.gateway import Gateway

        parsed = await Gateway().json(config, "resume_parser", {"text": redacted})
        parsed = ParsedResume.model_validate(redact_structure(parsed)).model_dump()
        async with async_session() as db:
            await repository.save_parsed_resume(db, expected_version, identifier, parsed, redacted)
            await db.commit()
    except Exception as error:
        message = (
            error.message
            if isinstance(error, AppError)
            else "模型返回的简历结构不符合要求，请重新解析或更换解析模型，无需重复上传"
        )
        async with async_session() as db:
            await repository.save_parse_failure(db, expected_version, identifier, message)
            await db.commit()


async def get_resume(db, identifier, user_id):
    return await repository.find_owned_resume(db, identifier, user_id)


async def clear_personal_data(db, user_id):
    rows = await repository.list_owned(db, user_id)
    await cancel_for_resources(db, [row.id for row in rows])
    paths = [settings.data_dir / row.file_key for row in rows]
    await repository.delete_personal_data(db, user_id)
    return paths


async def export_personal_data(db, user_id, data, files):
    from app.modules.accounts.service import serialize_record

    rows = await repository.list_owned(db, user_id)
    for row in rows:
        data["resumes"].append(
            serialize_record(
                row,
                (
                    "id",
                    "file_name",
                    "parsed",
                    "parse_status",
                    "version",
                    "confirmed_at",
                    "created_at",
                ),
            )
        )
        files.append(
            (settings.data_dir / row.file_key, f"resumes/{row.id}/{Path(row.file_name).name}")
        )


async def validate_job(db, identifier, version):
    row = await repository.get_task_resource(db, identifier)
    return bool(
        row
        and row.deleted_at is None
        and (row.parse_status == "parsing")
        and (row.version == version)
    )


async def execute_job(identifier, version, payload):
    await parse_resume(identifier, version, payload.get("model_config"))


async def fail_job(db, identifier, version):
    await repository.fail_task_resource(db, identifier, version)


async def job_outcome(db, identifier, version):
    row = await repository.get_task_resource(db, identifier)
    if not row or row.deleted_at or row.version != version:
        return ("cancelled", None)
    if row.parse_status == "failed":
        return ("failed", "简历解析失败，已保留原文件，可以重新解析或更换模型")
    if row.parse_status == "parsing":
        return ("failed", "简历解析未完成，请重新解析")
    return ("succeeded", None)
