from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.security import decrypt_secret, encrypt_secret, utcnow
from app.model_registry import AuthSession, ModelConfig


@pytest.mark.asyncio
async def test_setup_is_once_and_resumable(client):
    assert (await client.get("/api/v1/setup/status")).json() == {
        "account_exists": False,
        "setup_completed": False,
    }
    created = await client.post(
        "/api/v1/setup",
        json={"username": "Admin", "password": "a-long-password", "nickname": "新用户"},
    )
    assert created.status_code == 201
    assert created.json()["role"] == "admin"
    assert created.json()["username"] == "admin"
    assert "password_hash" not in created.json()
    assert (await client.get("/api/v1/setup/status")).json() == {
        "account_exists": True,
        "setup_completed": False,
    }
    assert (await client.get("/api/v1/me")).status_code == 200
    assert (
        await client.post(
            "/api/v1/setup",
            json={"username": "other", "password": "a-long-password", "nickname": "其他"},
        )
    ).status_code == 409
    assert (await client.post("/api/v1/setup/complete")).status_code == 200
    assert (await client.post("/api/v1/setup/complete")).status_code == 200
    assert (await client.get("/api/v1/setup/status")).json()["setup_completed"] is True


@pytest.mark.asyncio
async def test_login_lockout_hides_unknown_accounts_and_uses_http_only(client, admin):
    await client.post("/api/v1/auth/logout")
    assert (await client.get("/api/v1/me")).status_code == 401
    for index in range(5):
        response = await client.post(
            "/api/v1/auth/login", json={"username": "unknown", "password": "wrong-password"}
        )
        assert response.status_code == (423 if index == 4 else 401)
    assert (
        await client.post(
            "/api/v1/auth/login", json={"username": "unknown", "password": "anything"}
        )
    ).status_code == 423
    good = await client.post(
        "/api/v1/auth/login", json={"username": "TEST_ADMIN", "password": "test-password-123"}
    )
    assert good.status_code == 200
    assert all(
        "HttpOnly" in cookie and "SameSite=lax" in cookie
        for cookie in good.headers.get_list("set-cookie")
    )


@pytest.mark.asyncio
async def test_refresh_rotates_and_replay_revokes_all_sessions(client, admin, db):
    old = client.cookies.get("refresh_token")
    refreshed = await client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    assert old != client.cookies.get("refresh_token")
    # Replaying an already consumed token does not create a new session.
    client.cookies.clear()
    client.cookies.set("refresh_token", old)
    replay = await client.post("/api/v1/auth/refresh")
    assert replay.status_code == 401
    sessions = (await db.scalars(select(AuthSession))).all()
    assert sessions and all(session.revoked_at is not None for session in sessions)


@pytest.mark.asyncio
async def test_model_keys_encrypted_not_exposed_and_assignments_explicit(client, admin, db):
    key = "test-private-key-5678"
    created = await client.post(
        "/api/v1/model-configs",
        json={
            "name": "本地测试",
            "preset": "mock",
            "base_url": "http://localhost:11434/v1",
            "model": "mock-model",
            "api_key": key,
        },
    )
    assert created.status_code == 201, created.text
    model = created.json()
    assert model["api_key_last4"] == "5678"
    assert key not in created.text
    stored = await db.get(ModelConfig, model["id"])
    assert stored.api_key_enc != key
    assert decrypt_secret(stored.api_key_enc) == key
    assert (await client.get("/api/v1/model-assignments")).json()["resolved"]["interviewer"] is None
    saved = await client.put(
        "/api/v1/model-assignments", json={"assignments": {"default": model["id"]}}
    )
    assert saved.status_code == 200
    assert saved.json()["resolved"]["reporter"]["id"] == model["id"]
    updated = await client.patch(
        f"/api/v1/model-configs/{model['id']}", json={"api_key": "", "name": "改名"}
    )
    assert updated.json()["version"] == 2
    assert updated.json()["api_key_last4"] == "5678"
    assert (await client.delete(f"/api/v1/model-configs/{model['id']}")).status_code == 409


@pytest.mark.asyncio
async def test_url_upload_and_resume_limits_fail_at_boundaries(client, admin):
    invalid = await client.post(
        "/api/v1/model-configs",
        json={"name": "无效", "base_url": "file:///etc/passwd", "model": "x"},
    )
    assert invalid.status_code == 422
    fake = await client.post(
        "/api/v1/resumes", files={"file": ("fake.pdf", b"not-a-real-pdf", "application/pdf")}
    )
    assert fake.status_code == 400
    assert fake.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
    over = await client.post(
        "/api/v1/resumes",
        files={"file": ("big.pdf", b"%PDF-" + b"a" * (5 * 1024 * 1024), "application/pdf")},
    )
    assert over.status_code == 413


@pytest.mark.asyncio
async def test_last_admin_cannot_be_deleted_but_personal_data_can(client, admin):
    response = await client.request("DELETE", "/api/v1/me", json={"password": "test-password-123"})
    assert response.status_code == 409
    cleared = await client.request(
        "DELETE", "/api/v1/me/data", json={"password": "test-password-123"}
    )
    assert cleared.status_code == 200
    assert (await client.get("/api/v1/me")).status_code == 200


def test_secret_encryption_roundtrip_and_random_nonce():
    first = encrypt_secret("private-value")
    second = encrypt_secret("private-value")
    assert first != second
    assert decrypt_secret(first) == "private-value"


@pytest.mark.asyncio
async def test_test_token_saves_connection_result_and_rejects_changed_form(client, admin):
    form = {
        "name": "已测试模型",
        "preset": "mock",
        "base_url": "http://localhost/mock",
        "model": "mock-model",
        "api_key": "",
    }
    test = await client.post("/api/v1/model-configs/test", json=form)
    assert test.status_code == 200, test.text
    assert test.json()["supports_json"] and test.json()["supports_streaming"]
    saved = await client.post(
        "/api/v1/model-configs", json={**form, "test_token": test.json()["test_token"]}
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["last_test"]["ok"] is True
    test = await client.post(
        "/api/v1/model-configs/test",
        json={"id": saved.json()["id"], "name": "修改后", "model": "different", "api_key": ""},
    )
    assert test.status_code == 200, test.text
    wrong = await client.patch(
        f"/api/v1/model-configs/{saved.json()['id']}",
        json={"model": "not-tested", "test_token": test.json()["test_token"]},
    )
    assert wrong.status_code == 409


@pytest.mark.asyncio
async def test_docx_parse_redaction_confirmation_and_file_ownership(client, admin, db):
    import io

    from docx import Document

    from app.model_registry import Resume
    from app.modules.resumes.service import parse_resume

    form = {
        "name": "本地",
        "preset": "mock",
        "base_url": "http://localhost/mock",
        "model": "mock-model",
    }
    config = (await client.post("/api/v1/model-configs", json=form)).json()
    await client.put("/api/v1/model-assignments", json={"assignments": {"default": config["id"]}})
    document = Document()
    document.add_paragraph("姓名：测试同学")
    document.add_paragraph("{{EMAIL_wyxlt7x1}} 13812345678 110101200001011234")
    document.add_paragraph("项目：课程实验平台")
    document.add_paragraph(
        "我使用 Python 与 React 开发课程实验平台，负责前后端接口与状态管理。通过单元测试验证结果，分析并处理重复请求、缓存一致性和数据校验问题。这个项目来自课程实践，使用 MySQL 保存结构化数据，结合 Redis 进行缓存。通过两组对比实验排查接口超时，并记录真实的测试结果和改进依据。"
    )
    content = io.BytesIO()
    document.save(content)
    response = await client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "test.docx",
                content.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert response.status_code == 202, response.text
    identifier = response.json()["id"]
    await parse_resume(identifier)
    detail = (await client.get(f"/api/v1/resumes/{identifier}")).json()
    assert detail["parse_status"] == "parsed"
    assert "13812345678" not in str(detail["parsed"])
    assert "test@example.com" not in str(detail["parsed"])
    assert "测试同学" not in str(detail["parsed"])
    confirmed = await client.patch(
        f"/api/v1/resumes/{identifier}", json={"confirmed": True, "is_default": True}
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["parse_status"] == "confirmed"
    assert (await client.get(f"/api/v1/resumes/{identifier}/file")).status_code == 200
    parsed = confirmed.json()["parsed"]
    parsed["skills"].append("TypeScript")
    modified = await client.patch(f"/api/v1/resumes/{identifier}", json={"parsed": parsed})
    assert modified.json()["parse_status"] == "parsed"
    assert modified.json()["confirmed_at"] is None
    assert (await client.delete(f"/api/v1/resumes/{identifier}")).status_code == 200
    assert await db.get(Resume, identifier) is None


@pytest.mark.asyncio
async def test_export_contains_personal_data_but_no_credentials(client, admin, db):
    import io
    import json
    import zipfile

    from app.model_registry import Interview
    from app.modules.accounts.service import generate_export

    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "模型",
                "preset": "mock",
                "base_url": "http://localhost/mock",
                "model": "mock-model",
                "api_key": "private-provider-key",
            },
        )
    ).json()
    assert config["api_key_last4"] == "-key"
    interview = Interview(
        user_id=admin["id"],
        status="completed",
        input_snapshot={"resume": {"skills": ["Python"]}, "api_key_enc": "encrypted-private-key"},
        model_routes_snapshot={"interviewer": {"api_key_enc": "encrypted-private-key"}},
    )
    db.add(interview)
    await db.commit()
    response = await client.post("/api/v1/me/export")
    assert response.status_code == 202
    await generate_export(response.json()["id"])
    status = (await client.get("/api/v1/me/export")).json()
    downloaded = await client.get(status["download_url"])
    assert downloaded.status_code == 200
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as archive:
        text = archive.read("data.json").decode()
        value = json.loads(text)
        assert value["profile"]["username"] == "test_admin"
        assert len(value["interviews"]) == 1
        assert "private-provider-key" not in text
        assert "encrypted-private-key" not in text
        assert "password_hash" not in text
        assert "api_key_enc" not in text
    await client.request("DELETE", "/api/v1/me/data", json={"password": "test-password-123"})
    assert (await client.get(status["download_url"])).status_code == 404


@pytest.mark.asyncio
async def test_jd_only_extracts_existing_skills_and_position_edits_persist(client, admin):
    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "模型",
                "preset": "mock",
                "base_url": "http://localhost/mock",
                "model": "mock-model",
            },
        )
    ).json()
    await client.put("/api/v1/model-assignments", json={"assignments": {"default": config["id"]}})
    response = await client.post(
        "/api/v1/job-targets",
        json={
            "jd_text": "前端开发工程师，面向校招同学。使用 JavaScript 和 React 开发界面，理解浏览器和网络基础，能从课程经历说明个人贡献和验证过程。"
        },
    )
    assert response.status_code == 201, response.text
    assert set(response.json()["parsed"]["skills"]) == {"JavaScript", "React"}
    positions = (await client.get("/api/v1/positions")).json()["items"]
    assert {item["category"] for item in positions} == {"前端", "后端", "Agent", "算法", "具身智能"}
    edited = await client.patch(
        f"/api/v1/positions/{positions[0]['id']}", json={"description": "用户自定义描述"}
    )
    assert edited.status_code == 200
    from app.core.database import async_session
    from app.modules.positions.service import seed_positions

    async with async_session() as database:
        await seed_positions(database)
        await database.commit()
    assert (await client.get("/api/v1/positions")).json()["items"][0][
        "description"
    ] == "用户自定义描述"


@pytest.mark.asyncio
async def test_agent_intern_template_grounds_interview_in_default_jd(client, admin, db):
    from app.model_registry import Interview, ModelAssignment
    from app.modules.interviews.service import prepare_interview, start_session

    intern_name = "AI Agent 开发实习生（企业知识库与任务自动化方向）"
    listed = await client.get("/api/v1/positions", params={"category": "Agent"})
    assert listed.status_code == 200, listed.text
    templates = {
        item["name"]: item
        for item in listed.json()["items"]
        if item["builtin"] and item["category"] == "Agent"
    }
    assert {intern_name, "Agent 开发工程师"} <= templates.keys()
    template = templates[intern_name]
    default_jd = template["default_jd"]
    assert "职责" in default_jd
    assert "加分" in default_jd

    response = await client.post("/api/v1/job-targets", json={"position_id": template["id"]})
    assert response.status_code == 201, response.text
    target = response.json()
    assert target["position_id"] == template["id"]
    assert target["jd_text"] == default_jd

    model = ModelConfig(
        name="测试模型",
        preset="mock",
        base_url="http://localhost/mock",
        model="mock-model",
        last_test={"ok": True},
    )
    db.add(model)
    await db.flush()
    await db.merge(ModelAssignment(task="default", model_config_id=model.id))
    await db.commit()
    created = await client.post(
        "/api/v1/interviews",
        json={
            "job_target_id": target["id"],
            "recruitment_stage": "internship",
            "type": "professional",
            "answer_mode": "text",
        },
    )
    assert created.status_code == 201, created.text
    details = created.json()
    assert details["position_name"] == intern_name
    assert details["position_category"] == "Agent"
    await prepare_interview(details["id"])
    await start_session(details["id"])
    interview = await db.get(Interview, details["id"])
    assert interview.status == "in_progress"
    snapshot = interview.outline["capability_snapshot"]
    assert snapshot["role"] == "agent"
    assert any(
        ref["quote"] and ref["quote"] in default_jd
        for capability in snapshot["capabilities"]
        if capability["id"] in {"tool_use", "context_state"} and capability["source_kind"] == "jd"
        for ref in capability["source_refs"]
    )


@pytest.mark.asyncio
async def test_job_expired_lease_recovers_but_cancelled_resource_never_reactivates(
    client, admin, db
):
    from app.model_registry import Interview
    from app.modules.jobs.service import enqueue, run_job

    interview = Interview(user_id=admin["id"], status="cancelled", resource_version=2)
    db.add(interview)
    await db.flush()
    job = await enqueue(db, "outline", interview.id, 1)
    job.status = "running"
    job.lease_until = utcnow() - timedelta(seconds=1)
    await db.commit()
    await run_job(job.id)
    await db.refresh(job)
    await db.refresh(interview)
    assert job.status == "cancelled"
    assert interview.status == "cancelled"


@pytest.mark.asyncio
async def test_untrusted_origin_is_rejected_and_errors_do_not_echo_input(client, admin):
    response = await client.post(
        "/api/v1/model-configs",
        headers={"Origin": "https://evil.invalid"},
        json={"api_key": "sensitive-value"},
    )
    assert response.status_code == 403
    invalid = await client.patch("/api/v1/me", json={"settings": {"silence_seconds": 100}})
    assert invalid.status_code == 422
    assert "input" not in invalid.json()["error"]


@pytest.mark.asyncio
async def test_model_patch_nulls_cannot_corrupt_required_config(client, admin):
    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "模型",
                "preset": "mock",
                "base_url": "http://localhost/mock",
                "model": "mock-model",
                "context_window": 8192,
            },
        )
    ).json()
    changed = await client.patch(
        f"/api/v1/model-configs/{config['id']}",
        json={"base_url": None, "name": None, "context_window": None},
    )
    assert changed.status_code == 200
    assert changed.json()["base_url"] == "http://localhost/mock"
    assert changed.json()["name"] == "模型"
    assert changed.json()["context_window"] is None


@pytest.mark.asyncio
async def test_resume_concurrent_uploads_are_limited_to_five(client, admin):
    import asyncio
    import io

    from docx import Document

    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "模型",
                "preset": "mock",
                "base_url": "http://localhost/mock",
                "model": "mock-model",
            },
        )
    ).json()
    await client.put("/api/v1/model-assignments", json={"assignments": {"default": config["id"]}})
    document = Document()
    document.add_paragraph("项目课程练习。" * 30)
    buffer = io.BytesIO()
    document.save(buffer)
    responses = await asyncio.gather(
        *(
            client.post(
                "/api/v1/resumes",
                files={
                    "file": (
                        f"test{index}.docx",
                        buffer.getvalue(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            for index in range(6)
        )
    )
    assert sorted(response.status_code for response in responses) == [202, 202, 202, 202, 202, 409]
    assert len((await client.get("/api/v1/resumes")).json()["items"]) == 5


@pytest.mark.asyncio
async def test_resources_are_not_accessible_to_another_account(client, admin, db):
    import httpx

    from app.core.security import hash_password
    from app.main import app
    from app.model_registry import JobTarget, Resume, User

    member = User(
        username="member_test", nickname="成员", password_hash=hash_password("member-password")
    )
    db.add(member)
    resume = Resume(
        user_id=admin["id"],
        file_name="private.pdf",
        file_key="not-needed.pdf",
        size=1,
        mime="application/pdf",
        parse_status="parsed",
    )
    target = JobTarget(user_id=admin["id"], title="私人岗位")
    db.add_all([resume, target])
    await db.commit()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as other:
        assert (
            await other.post(
                "/api/v1/auth/login",
                json={"username": "member_test", "password": "member-password"},
            )
        ).status_code == 200
        assert (await other.get(f"/api/v1/resumes/{resume.id}")).status_code == 404
        assert (await other.get(f"/api/v1/resumes/{resume.id}/file")).status_code == 404
        assert (
            await other.patch(f"/api/v1/resumes/{resume.id}", json={"confirmed": True})
        ).status_code == 404
        assert (
            await other.patch(f"/api/v1/job-targets/{target.id}", json={"title": "改动"})
        ).status_code == 404
        assert (await other.post("/api/v1/setup/complete")).status_code == 403
        assert (
            await other.post(
                "/api/v1/model-configs",
                json={
                    "name": "模型",
                    "preset": "mock",
                    "base_url": "http://localhost/mock",
                    "model": "mock-model",
                },
            )
        ).status_code == 403


@pytest.mark.asyncio
async def test_job_target_revision_is_saved_without_reparse(client, admin):
    position = (await client.get("/api/v1/positions")).json()["items"][0]
    target = (await client.post("/api/v1/job-targets", json={"position_id": position["id"]})).json()
    changed = await client.patch(
        f"/api/v1/job-targets/{target['id']}",
        json={
            "title": "前端校招岗位",
            "company": "测试团队",
            "parsed": {"skills": ["React"], "assessment_summary": "状态管理与课程实践"},
        },
    )
    assert changed.status_code == 200
    assert changed.json()["title"] == "前端校招岗位"
    assert changed.json()["parsed"]["skills"] == ["React"]
    assert changed.json()["jd_text"] == target["jd_text"]


@pytest.mark.asyncio
async def test_scanned_pdf_returns_actionable_failure(client, admin, db):
    import pymupdf

    from app.modules.resumes.service import parse_resume

    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "模型",
                "preset": "mock",
                "base_url": "http://localhost/mock",
                "model": "mock-model",
            },
        )
    ).json()
    await client.put("/api/v1/model-assignments", json={"assignments": {"default": config["id"]}})
    document = pymupdf.open()
    document.new_page()
    uploaded = await client.post(
        "/api/v1/resumes", files={"file": ("scan.pdf", document.tobytes(), "application/pdf")}
    )
    assert uploaded.status_code == 202
    await parse_resume(uploaded.json()["id"])
    result = (await client.get(f"/api/v1/resumes/{uploaded.json()['id']}")).json()
    assert result["parse_status"] == "failed"
    assert "扫描件" in result["error_message"]


@pytest.mark.asyncio
async def test_login_ip_abuse_limit_survives_unknown_usernames(client):
    for index in range(30):
        response = await client.post(
            "/api/v1/auth/login", json={"username": f"unknown_{index}", "password": "incorrect"}
        )
        assert response.status_code == 401
    blocked = await client.post(
        "/api/v1/auth/login", json={"username": "another_unknown", "password": "incorrect"}
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"


@pytest.mark.asyncio
async def test_deleted_job_does_not_call_model_or_recreate_resource(client, admin, db):
    from app.modules.jobs.service import enqueue, run_job

    missing_id = "019a7000-0000-7000-8000-000000000099"
    job = await enqueue(db, "outline", missing_id)
    await db.commit()
    await run_job(job.id)
    await db.refresh(job)
    assert job.status == "cancelled"
    assert (await client.get(f"/api/v1/interviews/{missing_id}")).status_code == 404


@pytest.mark.asyncio
async def test_job_claim_can_only_execute_once_under_duplicate_delivery(
    client, admin, db, monkeypatch
):
    import asyncio

    from app.model_registry import DataExport
    from app.modules.accounts import service as users
    from app.modules.jobs.service import enqueue, run_job

    export = DataExport(user_id=admin["id"])
    db.add(export)
    await db.flush()
    job = await enqueue(db, "export", export.id)
    await db.commit()
    executions = []

    async def execute(identifier):
        executions.append(identifier)
        await asyncio.sleep(0.05)

    monkeypatch.setattr(users, "generate_export", execute)
    await asyncio.gather(run_job(job.id), run_job(job.id))
    assert executions == [export.id]
    await db.refresh(job)
    assert job.status == "succeeded"


def test_resume_modified_structure_is_redacted_without_losing_project_names():
    from app.modules.resumes.service import redact_structure

    value = {
        "projects": [
            {
                "name": "课程项目",
                "description": "联系方式 13812345678，邮箱 user@example.test",
                "phone": "13812345678",
            }
        ],
        "skills": ["React"],
    }
    result = redact_structure(value)
    assert result["projects"][0]["name"] == "课程项目"
    assert "13812345678" not in str(result)
    assert "user@example.test" not in str(result)
    assert "phone" not in result["projects"][0]


@pytest.mark.asyncio
async def test_environment_model_is_prefilled_after_first_account_without_key_exposure(
    client, db, monkeypatch
):
    from app.core.config import settings

    monkeypatch.setattr(settings, "llm_base_url", "http://localhost:11434/v1")
    monkeypatch.setattr(settings, "llm_model", "qwen-test")
    monkeypatch.setattr(settings, "llm_api_key", "env-provider-private-key")
    response = await client.post(
        "/api/v1/setup",
        json={"username": "env_admin", "password": "env-password", "nickname": "预填"},
    )
    assert response.status_code == 201
    models = (await client.get("/api/v1/model-configs")).json()["items"]
    assert len(models) == 1
    assert models[0]["model"] == "qwen-test"
    assert "env-provider-private-key" not in str(models)
    assert (await client.get("/api/v1/model-assignments")).json()["resolved"]["interviewer"][
        "id"
    ] == models[0]["id"]


@pytest.mark.asyncio
async def test_unexpected_job_failure_is_final_and_does_not_leak_exception(
    client, admin, db, monkeypatch
):
    from app.model_registry import DataExport
    from app.modules.accounts import service as users
    from app.modules.jobs.service import enqueue, run_job

    export = DataExport(user_id=admin["id"])
    db.add(export)
    await db.flush()
    job = await enqueue(db, "export", export.id)
    await db.commit()

    async def execute(identifier):
        raise RuntimeError("sensitive-provider-secret")

    monkeypatch.setattr(users, "generate_export", execute)
    await run_job(job.id)
    await db.refresh(job)
    await db.refresh(export)
    assert export.status == "failed"
    assert job.status == "failed"
    assert "sensitive-provider-secret" not in job.error


@pytest.mark.asyncio
async def test_datetime_fields_have_explicit_utc_zone(client, admin):
    assert admin["created_at"].endswith("+00:00") or admin["created_at"].endswith("Z")
    positions = (await client.get("/api/v1/positions")).json()["items"]
    assert all(row["updated_at"].endswith(("+00:00", "Z")) for row in positions)
    model = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "模型",
                "preset": "mock",
                "base_url": "http://localhost/mock",
                "model": "mock-model",
            },
        )
    ).json()
    assert model["created_at"].endswith(("+00:00", "Z"))
    reloaded = (await client.get("/api/v1/model-configs")).json()["items"][0]
    assert reloaded["created_at"].endswith(("+00:00", "Z"))
