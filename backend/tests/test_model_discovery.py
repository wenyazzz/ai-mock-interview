"""Model directories use actual configured providers and preserve encrypted credentials."""

import json

import httpx
import pytest

from app.core.config import settings
from app.core.security import decrypt_secret
from app.model_registry import ModelConfig
from app.modules.model_config import service as model_config


@pytest.fixture
def directory_transport(monkeypatch):
    actual_client = httpx.AsyncClient
    requests = []

    def install(handler):
        def wrapped(request):
            requests.append(request)
            return handler(request)

        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda *args, **kwargs: actual_client(
                *args, transport=httpx.MockTransport(wrapped), **kwargs
            ),
        )
        return requests

    return install


@pytest.mark.asyncio
async def test_custom_root_directory_is_fetched_without_model_name_or_key(
    client, admin, directory_transport
):
    def directory(request):
        assert request.method == "GET"
        assert str(request.url) == "http://127.0.0.1:3425/models"
        assert "authorization" not in request.headers
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "model-z", "context_window": 32768},
                    {"id": "model-a", "name": "模型 A", "context_length": 8192},
                    {"id": "model-z"},
                ],
            },
        )

    requests = directory_transport(directory)
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "http://127.0.0.1:3425/"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [
            {"id": "model-a", "name": "模型 A", "context_window": 8192},
            {"id": "model-z", "name": "model-z", "context_window": 32768},
        ],
        "base_url": "http://127.0.0.1:3425",
        "next_cursor": None,
    }
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_root_404_discovers_same_origin_v1_prefix_and_returns_canonical_url(
    client, admin, directory_transport
):
    def directory(request):
        if request.url.path == "/models":
            return httpx.Response(404, text="missing")
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": [{"id": "actual-provider-model"}]})

    requests = directory_transport(directory)
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "http://127.0.0.1:3425"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["base_url"] == "http://127.0.0.1:3425/v1"
    assert [request.url.path for request in requests] == ["/models", "/v1/models"]
    assert response.json()["items"][0]["id"] == "actual-provider-model"


@pytest.mark.asyncio
async def test_existing_provider_path_is_preserved_and_no_v1_is_double_appended(
    client, admin, directory_transport
):
    requests = directory_transport(
        lambda request: httpx.Response(200, json={"data": [{"id": "actual-model"}]})
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "qwen", "base_url": "https://provider.invalid/compatible-mode/v1"},
    )
    assert response.status_code == 200
    assert str(requests[0].url) == "https://provider.invalid/compatible-mode/v1/models"
    assert response.json()["base_url"] == "https://provider.invalid/compatible-mode/v1"


@pytest.mark.asyncio
async def test_saved_provider_key_is_reused_only_backend_side(
    client, admin, db, directory_transport
):
    created = await client.post(
        "/api/v1/model-configs",
        json={
            "name": "个人服务",
            "preset": "custom",
            "base_url": "http://127.0.0.1:3425",
            "model": "actual-model",
            "api_key": "saved-provider-private-key",
        },
    )
    assert created.status_code == 201, created.text
    config = created.json()

    def directory(request):
        assert request.headers["authorization"] == "Bearer saved-provider-private-key"
        return httpx.Response(200, json={"data": [{"id": "actual-model"}]})

    directory_transport(directory)
    response = await client.post(
        "/api/v1/model-configs/discover", json={"id": config["id"], "api_key": ""}
    )
    assert response.status_code == 200, response.text
    assert "saved-provider-private-key" not in response.text
    saved = await db.get(ModelConfig, config["id"])
    assert decrypt_secret(saved.api_key_enc) == "saved-provider-private-key"


@pytest.mark.asyncio
async def test_ollama_can_discover_native_tags_but_uses_compatible_base(
    client, admin, directory_transport
):
    def directory(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(405)
        assert request.url.path == "/api/tags"
        return httpx.Response(
            200, json={"models": [{"name": "qwen-local:8b"}, {"name": "robot-local:7b"}]}
        )

    requests = directory_transport(directory)
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "ollama", "base_url": "http://localhost:11434"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["base_url"] == "http://localhost:11434/v1"
    assert [item["id"] for item in response.json()["items"]] == ["qwen-local:8b", "robot-local:7b"]
    assert [request.url.path for request in requests] == ["/models", "/v1/models", "/api/tags"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 429, 503])
async def test_failed_directory_does_not_guess_another_path_or_echo_credentials(
    client, admin, directory_transport, status
):
    requests = directory_transport(
        lambda request: httpx.Response(status, json={"error": {"message": "super-secret-key"}})
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={
            "preset": "custom",
            "base_url": "https://provider.invalid",
            "api_key": "super-secret-key",
        },
    )
    assert response.status_code == 502, response.text
    assert response.json()["error"]["code"] == "MODEL_API_ERROR"
    assert response.json()["error"]["details"]["provider_status"] == status
    assert "super-secret-key" not in response.text
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_discovery_does_not_follow_redirect_or_switch_host(
    client, admin, directory_transport
):
    requests = directory_transport(
        lambda request: httpx.Response(
            302, headers={"location": "http://other-host.invalid/models"}
        )
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "https://provider.invalid"},
    )
    assert response.status_code == 502
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload", [{"data": "not-a-list"}, {"data": [{"id": 42}]}, {"data": ["model"]}, {"other": []}]
)
async def test_invalid_provider_directory_is_a_clear_error(
    client, admin, directory_transport, payload
):
    directory_transport(lambda request: httpx.Response(200, json=payload))
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "https://provider.invalid"},
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "MODEL_DISCOVERY_INVALID"


@pytest.mark.asyncio
async def test_empty_model_directory_stays_empty_instead_of_guessing_model_names(
    client, admin, directory_transport
):
    directory_transport(lambda request: httpx.Response(200, json={"data": []}))
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "https://provider.invalid"},
    )
    assert response.status_code == 200
    assert response.json()["items"] == []


@pytest.mark.asyncio
async def test_directory_size_and_count_limits_are_enforced(client, admin, directory_transport):
    directory_transport(lambda request: httpx.Response(200, content=b"x" * (1024 * 1024 + 1)))
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "https://provider.invalid"},
    )
    assert response.status_code == 502
    directory_transport(
        lambda request: httpx.Response(
            200, json={"data": [{"id": f"model-{i}"} for i in range(501)]}
        )
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "https://provider.invalid"},
    )
    assert response.status_code == 502


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "https://name:password@provider.invalid",
        "http://provider.invalid?key=secret",
        "http://provider.invalid:99999",
    ],
)
async def test_discovery_invalid_url_is_rejected_before_network(
    client, admin, directory_transport, url
):
    requests = directory_transport(lambda request: httpx.Response(200, json={"data": []}))
    response = await client.post(
        "/api/v1/model-configs/discover", json={"preset": "custom", "base_url": url}
    )
    assert response.status_code == 422
    assert requests == []


@pytest.mark.asyncio
async def test_directory_timeout_is_not_success_and_errors_are_sanitized(
    client, admin, directory_transport
):
    def directory(request):
        raise httpx.ReadTimeout("super-secret-key", request=request)

    directory_transport(directory)
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={
            "preset": "custom",
            "base_url": "https://provider.invalid",
            "api_key": "super-secret-key",
        },
    )
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "MODEL_TIMEOUT"
    assert "super-secret-key" not in response.text


@pytest.mark.asyncio
async def test_mock_discovery_requires_explicit_enabled_preset(
    client, admin, directory_transport, monkeypatch
):
    requests = directory_transport(
        lambda request: httpx.Response(200, json={"data": [{"id": "real-service-model"}]})
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "https://provider.invalid"},
    )
    assert response.status_code == 200
    assert response.json()["items"][0]["id"] == "real-service-model"
    assert len(requests) == 1
    monkeypatch.setattr(settings, "mock_llm", False)
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "mock", "base_url": "http://localhost/mock"},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_new_presets_keep_known_vendor_presets(client, admin):
    items = (await client.get("/api/v1/model-presets")).json()["items"]
    presets = {item["id"]: item for item in items}
    assert {
        "custom",
        "lmstudio",
        "openai",
        "deepseek",
        "qwen",
        "zhipu",
        "moonshot",
        "ollama",
    } <= set(presets)
    assert presets["custom"]["requires_key"] is False
    assert presets["lmstudio"]["base_url"] == "http://localhost:1234/v1"


@pytest.mark.asyncio
async def test_response_format_unsupported_is_negotiated_once_and_json_capability_detected(
    client, admin, directory_transport
):
    def provider(request):
        body = json.loads(request.content)
        if "response_format" in body:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "message": "Unsupported parameter: response_format",
                        "param": "response_format",
                        "code": "unsupported_parameter",
                    }
                },
            )
        output = (
            "data: "
            + json.dumps({"choices": [{"delta": {"content": '{"ok":true}'}}]})
            + "\n\ndata: [DONE]\n\n"
        )
        return httpx.Response(200, text=output)

    requests = directory_transport(provider)
    response = await client.post(
        "/api/v1/model-configs/test",
        json={
            "preset": "custom",
            "name": "个人服务",
            "base_url": "http://127.0.0.1:3425",
            "model": "actual-model",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True
    assert response.json()["supports_json"] is True
    assert len(requests) == 2
    assert "response_format" not in json.loads(requests[-1].content)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,error",
    [
        (400, {"message": "model not found"}),
        (401, {"message": "Unsupported response_format"}),
        (404, {"message": "Unknown route"}),
    ],
)
async def test_non_capability_errors_do_not_trigger_negotiation(
    client, admin, directory_transport, status, error
):
    requests = directory_transport(lambda request: httpx.Response(status, json={"error": error}))
    response = await client.post(
        "/api/v1/model-configs/test",
        json={
            "preset": "custom",
            "name": "个人服务",
            "base_url": "http://127.0.0.1:3425",
            "model": "actual-model",
        },
    )
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_cross_host_discovery_does_not_forward_saved_key(client, admin, directory_transport):
    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "个人服务",
                "preset": "custom",
                "base_url": "https://old-provider.invalid/v1",
                "api_key": "old-private-key",
                "model": "actual-model",
            },
        )
    ).json()
    requests = directory_transport(
        lambda request: httpx.Response(200, json={"data": [{"id": "new-model"}]})
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"id": config["id"], "base_url": "http://new-provider.invalid", "api_key": ""},
    )
    assert response.status_code == 200, response.text
    assert "authorization" not in requests[0].headers
    await client.post(
        "/api/v1/model-configs/discover",
        json={
            "id": config["id"],
            "base_url": "http://new-provider.invalid",
            "api_key": "explicit-new-key",
        },
    )
    assert requests[-1].headers["authorization"] == "Bearer explicit-new-key"


@pytest.mark.asyncio
async def test_same_origin_root_and_v1_discovery_can_reuse_saved_key(
    client, admin, directory_transport
):
    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "个人服务",
                "preset": "custom",
                "base_url": "http://127.0.0.1:3425/v1",
                "api_key": "saved-private-key",
                "model": "actual-model",
            },
        )
    ).json()
    requests = directory_transport(
        lambda request: httpx.Response(200, json={"data": [{"id": "model"}]})
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"id": config["id"], "base_url": "http://127.0.0.1:3425", "api_key": ""},
    )
    assert response.status_code == 200
    assert requests[0].headers["authorization"] == "Bearer saved-private-key"


@pytest.mark.asyncio
async def test_directory_key_reflection_is_removed_from_names_and_rejected_from_ids(
    client, admin, directory_transport
):
    directory_transport(
        lambda request: httpx.Response(
            200, json={"data": [{"id": "real-model", "name": "model with super-private-key"}]}
        )
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={
            "preset": "custom",
            "base_url": "https://provider.invalid",
            "api_key": "super-private-key",
        },
    )
    assert response.status_code == 200
    assert "super-private-key" not in response.text
    directory_transport(
        lambda request: httpx.Response(200, json={"data": [{"id": "super-private-key"}]})
    )
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={
            "preset": "custom",
            "base_url": "https://provider.invalid",
            "api_key": "super-private-key",
        },
    )
    assert response.status_code == 502
    assert "super-private-key" not in response.text


@pytest.mark.asyncio
async def test_saved_speech_key_is_used_for_directory_and_not_returned(
    client, admin, directory_transport
):
    saved = await client.put(
        "/api/v1/speech-settings",
        json={
            "asr": "openai",
            "asr_base_url": "http://speech-provider.invalid/v1",
            "asr_api_key": "speech-private-key",
            "asr_model": "actual-asr-model",
        },
    )
    assert saved.status_code == 200, saved.text
    requests = directory_transport(
        lambda request: httpx.Response(200, json={"data": [{"id": "actual-asr-model"}]})
    )
    response = await client.post("/api/v1/model-configs/discover", json={"speech_kind": "asr"})
    assert response.status_code == 200, response.text
    assert requests[0].headers["authorization"] == "Bearer speech-private-key"
    assert "speech-private-key" not in response.text
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={
            "speech_kind": "asr",
            "base_url": "http://new-speech-provider.invalid",
            "api_key": "",
        },
    )
    assert response.status_code == 200, response.text
    assert "authorization" not in requests[-1].headers


@pytest.mark.asyncio
async def test_discovery_unsupported_has_distinct_error_for_manual_model_entry(
    client, admin, directory_transport
):
    requests = directory_transport(lambda request: httpx.Response(404))
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "http://provider.invalid"},
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "MODEL_DISCOVERY_UNSUPPORTED"
    assert len(requests) == 2


@pytest.mark.asyncio
async def test_discovery_overall_deadline_bounds_continuous_response(
    client, admin, directory_transport, monkeypatch
):
    import asyncio

    from app.integrations.llm import providers

    monkeypatch.setattr(providers, "DISCOVERY_TIMEOUT", 0.03)

    class SlowDirectory(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(20):
                await asyncio.sleep(0.01)
                yield b" "

    directory_transport(lambda request: httpx.Response(200, stream=SlowDirectory()))
    response = await client.post(
        "/api/v1/model-configs/discover",
        json={"preset": "custom", "base_url": "http://provider.invalid"},
    )
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "MODEL_TIMEOUT"


@pytest.mark.asyncio
async def test_negotiated_json_capability_is_saved_for_future_runtime_calls(
    client, admin, db, directory_transport
):
    def provider(request):
        if "response_format" in json.loads(request.content):
            return httpx.Response(
                422,
                json={
                    "detail": [
                        {
                            "loc": ["body", "response_format"],
                            "type": "extra_forbidden",
                            "msg": "Extra inputs are not permitted",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            text="data: "
            + json.dumps({"choices": [{"delta": {"content": '{"ok":true}'}}]})
            + "\n\ndata: [DONE]\n\n",
        )

    directory_transport(provider)
    form = {
        "name": "兼容服务",
        "preset": "custom",
        "base_url": "http://provider.invalid",
        "model": "actual-model",
    }
    tested = await client.post("/api/v1/model-configs/test", json=form)
    assert tested.status_code == 200, tested.text
    assert tested.json()["supports_json"] is True
    assert tested.json()["supports_response_format"] is False
    saved = await client.post(
        "/api/v1/model-configs", json={**form, "test_token": tested.json()["test_token"]}
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["last_test"]["supports_response_format"] is False
    model = await db.get(ModelConfig, saved.json()["id"])
    assert model_config.config_snapshot(model)["supports_response_format"] is False


@pytest.mark.asyncio
async def test_saved_model_test_and_patch_do_not_forward_old_key_to_changed_host(
    client, admin, directory_transport
):
    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "旧服务",
                "preset": "custom",
                "base_url": "http://old-provider.invalid",
                "api_key": "old-private-key",
                "model": "actual-model",
            },
        )
    ).json()
    requests = directory_transport(
        lambda request: httpx.Response(
            200,
            text="data: "
            + json.dumps({"choices": [{"delta": {"content": '{"ok":true}'}}]})
            + "\n\ndata: [DONE]\n\n",
        )
    )
    response = await client.post(
        "/api/v1/model-configs/test",
        json={"id": config["id"], "base_url": "http://new-provider.invalid", "api_key": ""},
    )
    assert response.status_code == 200 and response.json()["ok"] is True
    assert "authorization" not in requests[0].headers
    patched = await client.patch(
        f"/api/v1/model-configs/{config['id']}",
        json={
            "base_url": "http://new-provider.invalid",
            "api_key": "",
            "test_token": response.json()["test_token"],
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["api_key_last4"] == ""
    assert patched.json()["last_test"]["ok"] is True


@pytest.mark.asyncio
async def test_keyless_independent_speech_setup_can_discover_models(
    client, admin, directory_transport
):
    saved = await client.put(
        "/api/v1/speech-settings",
        json={
            "asr": "openai",
            "asr_base_url": "http://local-speech.invalid",
            "asr_api_key": "",
            "asr_model": "local-asr",
        },
    )
    assert saved.status_code == 200, saved.text
    requests = directory_transport(
        lambda request: httpx.Response(200, json={"data": [{"id": "local-asr"}]})
    )
    response = await client.post("/api/v1/model-configs/discover", json={"speech_kind": "asr"})
    assert response.status_code == 200, response.text
    assert "authorization" not in requests[-1].headers


@pytest.mark.asyncio
async def test_saved_model_connection_test_rejects_invalid_url_before_reusing_key(
    client, admin, directory_transport
):
    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "个人服务",
                "preset": "custom",
                "base_url": "http://provider.invalid",
                "model": "actual-model",
                "api_key": "saved-private-key",
            },
        )
    ).json()
    requests = directory_transport(lambda request: httpx.Response(200, json={"data": []}))
    response = await client.post(
        "/api/v1/model-configs/test",
        json={"id": config["id"], "base_url": "file:///etc/passwd", "api_key": ""},
    )
    assert response.status_code == 422, response.text
    assert requests == []


@pytest.mark.asyncio
async def test_saved_config_changed_while_testing_is_not_marked_with_stale_success(
    client, admin, directory_transport, db
):
    import asyncio

    config = (
        await client.post(
            "/api/v1/model-configs",
            json={
                "name": "服务",
                "preset": "custom",
                "base_url": "http://old-provider.invalid",
                "model": "old-model",
            },
        )
    ).json()
    started = asyncio.Event()
    release = asyncio.Event()

    async def provider(request):
        started.set()
        await release.wait()
        return httpx.Response(
            200,
            text="data: "
            + json.dumps({"choices": [{"delta": {"content": '{"ok":true}'}}]})
            + "\n\ndata: [DONE]\n\n",
        )

    directory_transport(provider)
    pending = asyncio.create_task(
        client.post("/api/v1/model-configs/test", json={"id": config["id"]})
    )
    await started.wait()
    changed = await client.patch(
        f"/api/v1/model-configs/{config['id']}",
        json={"base_url": "http://new-provider.invalid", "model": "new-model"},
    )
    assert changed.status_code == 200
    release.set()
    completed = await pending
    assert completed.status_code == 200
    assert completed.json()["ok"] is True
    saved = (await client.get("/api/v1/model-configs")).json()["items"][0]
    assert saved["model"] == "new-model"
    assert saved["last_test"] is None
