"""Exercise actual HTTP parsing with a local transport, without external providers."""

import json

import httpx
import pytest

from app.integrations.llm import connection_probe


@pytest.fixture
def provider_transport(monkeypatch):
    real_client = httpx.AsyncClient

    def install(handler):
        transport = httpx.MockTransport(handler)

        def client_factory(*args, **kwargs):
            return real_client(*args, transport=transport, **kwargs)

        monkeypatch.setattr(connection_probe.httpx, "AsyncClient", client_factory)

    return install


async def send_form(client):
    return await client.post(
        "/api/v1/model-configs/test",
        json={
            "name": "外部连接测试",
            "preset": "openai",
            "base_url": "https://provider.invalid/v1",
            "model": "local-fixture",
            "api_key": "external-fixture-private-key",
        },
    )


def event(content):
    return "data: " + json.dumps({"choices": [{"delta": {"content": content}}]}) + "\n\n"


@pytest.mark.asyncio
async def test_provider_5xx_is_a_failed_test_without_echoing_private_body(
    client, admin, provider_transport
):
    requests = []

    def provider(request):
        requests.append(request)
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer external-fixture-private-key"
        return httpx.Response(
            503, json={"error": "external-fixture-private-key private request data"}
        )

    provider_transport(provider)
    response = await send_form(client)
    assert response.status_code == 200
    result = response.json()
    assert result["ok"] is False
    assert result["supports_json"] is False
    assert "503" in result["message"]
    assert "external-fixture-private-key" not in response.text
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_reflected_provider_key_is_removed_before_public_result(
    client, admin, provider_transport
):
    def provider(request):
        output = json.dumps({"ok": True, "echo": "external-fixture-private-key"})
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=event(output) + "data: [DONE]\n\n",
        )

    provider_transport(provider)
    response = await send_form(client)
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["supports_json"] is True
    assert response.json()["supports_streaming"] is True
    assert "external-fixture-private-key" not in response.text


@pytest.mark.asyncio
async def test_non_json_provider_is_connected_but_has_no_structured_capability(
    client, admin, provider_transport
):
    provider_transport(
        lambda request: httpx.Response(
            200, text=event("连接成功，但这不是 JSON") + "data: [DONE]\n\n"
        )
    )
    response = await send_form(client)
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["supports_json"] is False
    assert "JSON" in response.json()["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data",
    [
        {"choices": None},
        {"choices": 23},
        {"choices": [{"delta": []}]},
        ["invalid"],
        {"choices": [{"delta": {"content": 123}}]},
    ],
)
async def test_malformed_stream_is_a_failed_test_instead_of_server_error(
    client, admin, provider_transport, data
):
    provider_transport(
        lambda request: httpx.Response(
            200, text="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n"
        )
    )
    response = await send_form(client)
    assert response.status_code == 200
    assert response.json()["ok"] is False


@pytest.mark.asyncio
async def test_provider_timeout_has_actionable_failure(client, admin, provider_transport):
    def provider(request):
        raise httpx.ReadTimeout("external-fixture-private-key", request=request)

    provider_transport(provider)
    response = await send_form(client)
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "超时" in response.json()["message"]
    assert "external-fixture-private-key" not in response.text


@pytest.mark.asyncio
async def test_redirect_is_not_followed(client, admin, provider_transport):
    calls = []

    def provider(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://unexpected-internal-host/"})

    provider_transport(provider)
    response = await send_form(client)
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert calls == ["https://provider.invalid/v1/chat/completions"]


@pytest.mark.asyncio
async def test_oversized_model_test_output_is_rejected(client, admin, provider_transport):
    provider_transport(
        lambda request: httpx.Response(200, text=event("x" * 5000) + "data: [DONE]\n\n")
    )
    response = await send_form(client)
    assert response.status_code == 200
    assert response.json()["ok"] is False


@pytest.mark.asyncio
async def test_provider_stream_has_overall_deadline_even_with_incremental_output(
    client, admin, provider_transport, monkeypatch
):
    import asyncio
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def short_timeout(delay):
        async with asyncio.timeout(0.03):
            yield

    class ContinuousStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(20):
                await asyncio.sleep(0.01)
                yield event("x").encode()

    monkeypatch.setattr(connection_probe, "probe_deadline", short_timeout)
    provider_transport(lambda request: httpx.Response(200, stream=ContinuousStream()))
    response = await send_form(client)
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert "超时" in response.json()["message"]


@pytest.mark.asyncio
async def test_overlapping_refreshes_return_the_same_rotated_cookie_without_revocation(
    client, admin, db, monkeypatch
):
    import asyncio

    from sqlalchemy import select

    from app.model_registry import AuthSession
    from app.modules.accounts import service as auth

    old = client.cookies.get("refresh_token")
    blocked = asyncio.Event()
    release = asyncio.Event()
    create_session = auth.create_session

    async def delayed_session(*args, **kwargs):
        blocked.set()
        await release.wait()
        return await create_session(*args, **kwargs)

    monkeypatch.setattr(auth, "create_session", delayed_session)

    async def rotate():
        return await client.post("/api/v1/auth/refresh", headers={"Cookie": f"refresh_token={old}"})

    first = asyncio.create_task(rotate())
    await blocked.wait()
    second = asyncio.create_task(rotate())
    await asyncio.sleep(0.03)
    release.set()
    responses = await asyncio.gather(first, second)
    assert [response.status_code for response in responses] == [200, 200]
    cookies = [response.headers.get_list("set-cookie") for response in responses]
    assert cookies[0] == cookies[1]
    sessions = (await db.scalars(select(AuthSession))).all()
    assert sum(session.revoked_at is None for session in sessions) == 1


@pytest.mark.asyncio
async def test_long_running_job_renews_lease_and_duplicate_delivery_does_not_execute(
    client, admin, db, monkeypatch
):
    import asyncio

    from app.core.config import settings
    from app.model_registry import DataExport
    from app.modules.accounts import service as users
    from app.modules.jobs.service import enqueue, run_job

    monkeypatch.setattr(settings, "job_lease_seconds", 0.08)
    export = DataExport(user_id=admin["id"])
    db.add(export)
    await db.flush()
    job = await enqueue(db, "export", export.id)
    await db.commit()
    started = asyncio.Event()
    release = asyncio.Event()
    executions = []

    async def long_export(identifier):
        executions.append(identifier)
        started.set()
        await release.wait()

    monkeypatch.setattr(users, "generate_export", long_export)
    original = asyncio.create_task(run_job(job.id))
    await started.wait()
    await asyncio.sleep(0.2)
    duplicate = asyncio.create_task(run_job(job.id))
    await asyncio.sleep(0.05)
    release.set()
    await asyncio.gather(original, duplicate)
    assert executions == [export.id]


@pytest.mark.asyncio
async def test_graceful_cancel_requeues_claimed_job_for_next_start(client, admin, db, monkeypatch):
    import asyncio

    from app.model_registry import DataExport
    from app.modules.accounts import service as users
    from app.modules.jobs.service import enqueue, run_job

    export = DataExport(user_id=admin["id"])
    db.add(export)
    await db.flush()
    job = await enqueue(db, "export", export.id)
    await db.commit()
    started = asyncio.Event()
    release = asyncio.Event()

    async def long_export(identifier):
        started.set()
        await release.wait()

    monkeypatch.setattr(users, "generate_export", long_export)
    task = asyncio.create_task(run_job(job.id))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await db.refresh(job)
    assert job.status == "pending"
    assert job.lease_until is None
