"""Resume retries reuse source files and reject stale attempts, PII and cross-user access."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.errors import AppError
from app.core.security import uuid7
from app.integrations.llm.gateway import Gateway
from app.model_registry import BackgroundJob, ModelAssignment, ModelConfig, Resume, User
from app.modules.jobs.service import enqueue, run_job
from app.modules.resumes.service import parse_resume


async def setup_failed_resume(db, admin, *, status="failed"):
    model = ModelConfig(
        id=uuid7(),
        name="解析模型",
        preset="mock",
        base_url="http://localhost/mock",
        api_key_enc="",
        model="mock-model",
        last_test={"ok": True},
        version=1,
        created_by=admin["id"],
    )
    db.add(model)
    await db.flush()
    db.add(ModelAssignment(task="parser", model_config_id=model.id))
    rid = uuid7()
    key = f"resumes/{admin['id']}/{rid}.pdf"
    path = settings.data_dir / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-source-retained")
    row = Resume(
        id=rid,
        user_id=admin["id"],
        file_key=key,
        file_name="resume.pdf",
        mime="application/pdf",
        size=20,
        parse_status=status,
        parsed={"skills": ["stale"]},
        error_message="模型超时",
        version=1,
    )
    db.add(row)
    await db.commit()
    return row, model


@pytest.mark.asyncio
async def test_failed_resume_retry_reuses_file_increments_version_and_preserves_slots(
    client, admin, db
):
    row, config = await setup_failed_resume(db, admin)
    old_job = await enqueue(db, "resume_parse", row.id, resource_version=1)
    await db.commit()
    response = await client.post(f"/api/v1/resumes/{row.id}/retry", json={})
    assert response.status_code == 202, response.text
    data = response.json()
    assert data["id"] == row.id and data["version"] == 2 and data["parse_status"] == "parsing"
    assert data["parsed"] == {} and data["error_message"] is None
    assert (settings.data_dir / row.file_key).read_bytes() == b"%PDF-source-retained"
    assert len((await client.get("/api/v1/resumes")).json()["items"]) == 1
    await db.refresh(old_job)
    assert old_job.status == "cancelled"
    jobs = (
        await db.scalars(
            select(BackgroundJob).where(
                BackgroundJob.resource_id == row.id, BackgroundJob.expected_resource_version == 2
            )
        )
    ).all()
    assert len(jobs) == 1
    assert jobs[0].payload_ref["model_config"]["id"] == config.id
    assert "api_key" not in response.text


@pytest.mark.asyncio
async def test_retry_concurrent_requests_only_start_one_new_attempt(client, admin, db):
    row, _ = await setup_failed_resume(db, admin)
    responses = await asyncio.gather(
        client.post(f"/api/v1/resumes/{row.id}/retry", json={}),
        client.post(f"/api/v1/resumes/{row.id}/retry", json={}),
    )
    assert sorted(r.status_code for r in responses) == [202, 409]
    await db.refresh(row)
    assert row.version == 2
    jobs = (
        await db.scalars(
            select(BackgroundJob).where(
                BackgroundJob.resource_id == row.id, BackgroundJob.expected_resource_version == 2
            )
        )
    ).all()
    assert len(jobs) == 1


@pytest.mark.asyncio
async def test_retry_checks_owner_and_requires_failed_state(client, admin, db):
    row, _ = await setup_failed_resume(db, admin, status="parsed")
    response = await client.post(f"/api/v1/resumes/{row.id}/retry", json={})
    assert response.status_code == 409
    other = User(
        id=uuid7(),
        username="other_user",
        nickname="其他人",
        role="member",
        password_hash="unusable",
    )
    db.add(other)
    await db.flush()
    row.user_id = other.id
    row.parse_status = "failed"
    await db.commit()
    response = await client.post(f"/api/v1/resumes/{row.id}/retry", json={})
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_parse_result_is_strict_and_recursively_redacted(db, admin, monkeypatch):
    row, config = await setup_failed_resume(db, admin, status="parsing")
    monkeypatch.setattr(
        "app.modules.resumes.service.extract_text", lambda *args: "课程项目与学习记录。" * 20
    )

    async def structured(self, *args, **kwargs):
        return {
            "education": [],
            "internships": [],
            "projects": [
                {
                    "type": "project",
                    "name": "课程项目",
                    "description": "联系人 13812345678，邮箱 student@example.test",
                    "phone": "13812345678",
                    "tech_stack": ["Python"],
                }
            ],
            "skills": ["Python"],
            "email": "student@example.test",
        }

    monkeypatch.setattr(Gateway, "json", structured)
    from app.modules.model_config.service import config_snapshot

    await parse_resume(row.id, 1, config_snapshot(config))
    await db.refresh(row)
    assert row.parse_status == "parsed"
    assert "13812345678" not in str(row.parsed)
    assert "student@example.test" not in str(row.parsed)
    assert "email" not in row.parsed and "phone" not in row.parsed["projects"][0]


@pytest.mark.asyncio
async def test_job_records_failed_parse_instead_of_success(db, admin, monkeypatch):
    row, _ = await setup_failed_resume(db, admin, status="parsing")
    job = await enqueue(db, "resume_parse", row.id, resource_version=1)
    await db.commit()
    monkeypatch.setattr("app.modules.resumes.service.extract_text", lambda *args: "课程项目说明。" * 20)

    async def timeout(self, *args, **kwargs):
        raise AppError(504, "MODEL_TIMEOUT", "解析超时，请重试")

    monkeypatch.setattr(Gateway, "json", timeout)
    await run_job(job.id)
    await db.refresh(row)
    await db.refresh(job)
    assert row.parse_status == "failed"
    assert job.status == "failed" and job.error


@pytest.mark.asyncio
async def test_retry_can_explicitly_choose_tested_model_without_reassigning_parser(
    client, admin, db
):
    row, original = await setup_failed_resume(db, admin)
    selected = ModelConfig(
        id=uuid7(),
        name="备用解析模型",
        preset="mock",
        base_url="http://localhost/other-model",
        api_key_enc="",
        model="other-model",
        last_test={"ok": True},
        version=3,
        created_by=admin["id"],
    )
    db.add(selected)
    await db.commit()
    response = await client.post(
        f"/api/v1/resumes/{row.id}/retry", json={"model_config_id": selected.id}
    )
    assert response.status_code == 202
    job = await db.scalar(
        select(BackgroundJob).where(
            BackgroundJob.resource_id == row.id, BackgroundJob.expected_resource_version == 2
        )
    )
    assert job.payload_ref["model_config"]["id"] == selected.id
    assert job.payload_ref["model_config"]["version"] == 3
    assignment = await db.get(ModelAssignment, "parser")
    assert assignment.model_config_id == original.id


@pytest.mark.asyncio
async def test_deleted_resume_drops_late_parse_result_and_cancels_job(
    client, admin, db, monkeypatch
):
    row, _ = await setup_failed_resume(db, admin, status="parsing")
    job = await enqueue(db, "resume_parse", row.id, resource_version=1)
    await db.commit()
    resume_id, job_id, file_key = row.id, job.id, row.file_key
    monkeypatch.setattr("app.modules.resumes.service.extract_text", lambda *args: "课程项目说明。" * 20)

    async def finished_late(self, *args, **kwargs):
        deleted = await client.delete(f"/api/v1/resumes/{row.id}")
        assert deleted.status_code == 200
        return {"education": [], "internships": [], "projects": [], "skills": ["Python"]}

    monkeypatch.setattr(Gateway, "json", finished_late)
    await run_job(job.id)
    db.expire_all()
    assert await db.get(Resume, resume_id) is None
    state = await db.get(BackgroundJob, job_id)
    assert state.status == "cancelled"
    assert not (settings.data_dir / file_key).exists()


@pytest.mark.asyncio
async def test_parse_schema_failure_is_actionable_without_sensitive_validation_text(
    db, admin, monkeypatch
):
    row, config = await setup_failed_resume(db, admin, status="parsing")
    monkeypatch.setattr("app.modules.resumes.service.extract_text", lambda *args: "课程项目说明。" * 20)

    async def wrong(self, *args, **kwargs):
        return {
            "education": "confidential-content-13812345678",
            "internships": [],
            "projects": [],
            "skills": [],
        }

    monkeypatch.setattr(Gateway, "json", wrong)
    from app.modules.model_config.service import config_snapshot

    await parse_resume(row.id, 1, config_snapshot(config))
    await db.refresh(row)
    assert row.parse_status == "failed"
    assert "confidential" not in row.error_message and "13812345678" not in row.error_message
    assert "重新解析" in row.error_message and "无需重复上传" in row.error_message


@pytest.mark.asyncio
async def test_editing_parsed_resume_does_not_reintroduce_contacts(client, admin, db):
    row, _ = await setup_failed_resume(db, admin, status="parsed")
    response = await client.patch(
        f"/api/v1/resumes/{row.id}",
        json={
            "parsed": {
                "education": [],
                "internships": [],
                "projects": [
                    {
                        "type": "project",
                        "name": "课程项目",
                        "description": "手机号 13812345678，邮箱 student@example.test",
                    }
                ],
                "skills": ["Python"],
            }
        },
    )
    assert response.status_code == 200, response.text
    parsed = response.json()["parsed"]
    assert "13812345678" not in str(parsed)
    assert "student@example.test" not in str(parsed)


@pytest.mark.asyncio
async def test_missing_parser_assignment_sets_safe_failure_instead_of_leaving_parsing(db, admin):
    from sqlalchemy import delete

    row, _ = await setup_failed_resume(db, admin, status="parsing")
    await db.execute(delete(ModelAssignment))
    await db.commit()
    await parse_resume(row.id, 1)
    await db.refresh(row)
    assert row.parse_status == "failed"
    assert "模型" in row.error_message
