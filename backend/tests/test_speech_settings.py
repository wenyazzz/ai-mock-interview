"""Speech providers are independent, secret-safe, and previews honor the current draft."""

from __future__ import annotations

import io
import json
import wave

import httpx
import pytest
from sqlalchemy import select

from app.core.security import decrypt_secret
from app.model_registry import AppSetting, ModelConfig


def wav_audio() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0\0" * 1600)
    return output.getvalue()


@pytest.mark.asyncio
async def test_independent_credentials_save_encrypted_and_blank_preserves(client, admin, db):
    key = "{{SECRET_tts3jtfq}}"
    saved = await client.put(
        "/api/v1/speech-settings",
        json={
            "asr": "browser",
            "tts": "openai",
            "tts_base_url": "http://127.0.0.1:8880/v1",
            "tts_api_key": key,
            "tts_model": "kokoro",
            "tts_voice": "zf_xiaobei",
            "tts_speed": 1.1,
            "browser_voice": "zh-CN-test-natural",
        },
    )
    assert saved.status_code == 200, saved.text
    assert key not in saved.text
    assert saved.json()["tts_api_key_last4"] == key[-4:]
    assert "tts_api_key_enc" not in saved.json()
    stored = await db.get(AppSetting, "speech_settings")
    assert stored is not None
    assert stored.value["tts_api_key_enc"] != key
    assert decrypt_secret(stored.value["tts_api_key_enc"]) == key
    assert (await db.scalars(select(ModelConfig))).all() == []
    changed = await client.put(
        "/api/v1/speech-settings",
        json={**saved.json(), "tts_api_key": "", "tts_voice": "zf_xiaoxiao"},
    )
    assert changed.status_code == 200, changed.text
    await db.refresh(stored)
    assert decrypt_secret(stored.value["tts_api_key_enc"]) == key
    public = await client.get("/api/v1/speech-settings")
    assert public.json()["tts_voice"] == "zf_xiaoxiao"
    assert key not in public.text and "api_key_enc" not in public.text


@pytest.mark.asyncio
async def test_tts_preview_overrides_are_used_without_saving(client, admin, monkeypatch):
    observations = []
    actual_client = httpx.AsyncClient

    def provider(request):
        observations.append((str(request.url), dict(request.headers), json.loads(request.content)))
        return httpx.Response(
            200, content=b"ID3preview-audio", headers={"content-type": "audio/mpeg"}
        )

    monkeypatch.setattr(
        "app.integrations.speech.provider.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    response = await client.post(
        "/api/v1/speech/synthesize",
        json={
            "text": "请介绍一段相关经历。",
            "base_url": "http://localhost:8880/v1/audio/speech",
            "api_key": "{{SECRET_previewhd42}}",
            "model": "custom-voice-model",
            "voice": "zf_xiaobei",
            "speed": 0.9,
        },
    )
    assert response.status_code == 200, response.text
    assert response.content == b"ID3preview-audio"
    url, headers, body = observations[0]
    assert url == "http://localhost:8880/v1/audio/speech"
    assert (
        body["model"] == "custom-voice-model"
        and body["voice"] == "zf_xiaobei"
        and body["speed"] == 0.9
    )
    assert headers["authorization"] == "Bearer {{SECRET_previewhd42}}"
    current = (await client.get("/api/v1/speech-settings")).json()
    assert current["tts"] == "browser" and not current.get("tts_base_url")


@pytest.mark.asyncio
async def test_asr_draft_provider_receives_selected_model(client, admin, monkeypatch):
    observations = []
    actual_client = httpx.AsyncClient

    def provider(request):
        observations.append(
            (str(request.url), request.headers.get("authorization"), request.content)
        )
        return httpx.Response(200, json={"text": "我负责设计与验证。"})

    monkeypatch.setattr(
        "app.integrations.speech.provider.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    response = await client.post(
        "/api/v1/speech/transcribe",
        data={
            "base_url": "http://localhost:9000/v1",
            "api_key": "{{SECRET_asr8gyf2}}",
            "model": "local-whisper-medium",
        },
        files={"file": ("test.wav", wav_audio(), "audio/wav")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["text"] == "我负责设计与验证。"
    url, authorization, multipart = observations[0]
    assert url == "http://localhost:9000/v1/audio/transcriptions"
    assert authorization == "Bearer {{SECRET_asr8gyf2}}"
    assert b"local-whisper-medium" in multipart


@pytest.mark.asyncio
async def test_bad_speech_url_and_speed_rejected_before_network(client, admin, monkeypatch):
    def forbidden(**kwargs):
        raise AssertionError("validation must run before network")

    monkeypatch.setattr("app.integrations.speech.provider.httpx.AsyncClient", forbidden)
    for field in ("asr_base_url", "tts_base_url"):
        response = await client.put("/api/v1/speech-settings", json={field: "file:///etc/passwd"})
        assert response.status_code == 422
    response = await client.post(
        "/api/v1/speech/synthesize", json={"text": "试音", "base_url": "https://host/v1?token=x"}
    )
    assert response.status_code == 422
    response = await client.post(
        "/api/v1/speech/synthesize",
        json={"text": "试音", "base_url": "http://localhost:8880", "speed": 4.1},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_saved_independent_provider_wins_over_chat_config_and_draft_blank_key_reuses_saved(
    client, admin, db, monkeypatch
):
    from app.core.security import encrypt_secret, uuid7

    legacy = ModelConfig(
        id=uuid7(),
        name="聊天模型",
        preset="mock",
        base_url="http://chat.local/v1",
        api_key_enc=encrypt_secret("{{SECRET_legacy6g83}}"),
        api_key_last4="6g83",
        model="chat-model",
        created_by=admin["id"],
    )
    db.add(legacy)
    await db.commit()
    saved = await client.put(
        "/api/v1/speech-settings",
        json={
            "tts": "openai",
            "tts_config_id": legacy.id,
            "tts_base_url": "http://voice.local/v1",
            "tts_api_key": "{{SECRET_speechsaved11}}",
            "tts_model": "voice-model",
            "tts_voice": "zf_xiaobei",
        },
    )
    assert saved.status_code == 200, saved.text
    actual_client = httpx.AsyncClient
    requests = []

    def provider(request):
        requests.append(
            (str(request.url), request.headers.get("authorization"), json.loads(request.content))
        )
        return httpx.Response(
            200, content=b"ID3selected-voice", headers={"content-type": "audio/mpeg"}
        )

    monkeypatch.setattr(
        "app.integrations.speech.provider.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    spoken = await client.post("/api/v1/speech/synthesize", json={"text": "试音"})
    assert spoken.status_code == 200, spoken.text
    assert requests[0][0] == "http://voice.local/v1/audio/speech"
    assert requests[0][1] == "Bearer {{SECRET_speechsaved11}}"
    preview = await client.post(
        "/api/v1/speech/synthesize",
        json={
            "text": "试音",
            "base_url": "http://voice.local/v1",
            "api_key": "",
            "voice": "zf_xiaoxiao",
        },
    )
    assert preview.status_code == 200
    assert requests[1][1] == "Bearer {{SECRET_speechsaved11}}"
    assert requests[1][2]["voice"] == "zf_xiaoxiao"


@pytest.mark.asyncio
async def test_legacy_speech_configuration_remains_usable(client, admin, db):
    from app.core.security import uuid7

    legacy = ModelConfig(
        id=uuid7(),
        name="本地测试模型",
        preset="mock",
        base_url="http://mock.local/v1",
        api_key_enc="",
        api_key_last4="",
        model="mock-model",
        created_by=admin["id"],
    )
    db.add(legacy)
    await db.commit()
    saved = await client.put(
        "/api/v1/speech-settings", json={"tts": "openai", "tts_config_id": legacy.id}
    )
    assert saved.status_code == 200, saved.text
    spoken = await client.post("/api/v1/speech/synthesize", json={"text": "面试官试音"})
    assert spoken.status_code == 200
    assert spoken.headers["content-type"].startswith("audio/wav")


@pytest.mark.asyncio
async def test_speech_provider_failure_does_not_fallback_or_expose_key(client, admin, monkeypatch):
    key = "{{SECRET_failuredq73}}"
    actual_client = httpx.AsyncClient
    calls = []

    def provider(request):
        calls.append(str(request.url))
        return httpx.Response(401, json={"error": {"message": "bad token " + key}})

    monkeypatch.setattr(
        "app.integrations.speech.provider.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    response = await client.post(
        "/api/v1/speech/synthesize",
        json={
            "text": "试音",
            "base_url": "http://voice.local/v1",
            "api_key": key,
            "model": "invalid-model",
            "voice": "custom-voice",
        },
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "TTS_UNAVAILABLE"
    assert key not in response.text
    assert calls == ["http://voice.local/v1/audio/speech"]
    assert (await client.get("/api/v1/speech-settings")).json()["tts"] == "browser"


@pytest.mark.asyncio
async def test_saved_asr_uses_own_model_and_key_without_chat_configuration(
    client, admin, monkeypatch
):
    key = "{{SECRET_savedasr5cx8}}"
    saved = await client.put(
        "/api/v1/speech-settings",
        json={
            "asr": "openai",
            "asr_base_url": "http://asr.local/v1",
            "asr_api_key": key,
            "asr_model": "faster-whisper-large-v3",
        },
    )
    assert saved.status_code == 200, saved.text
    actual_client = httpx.AsyncClient
    observed = []

    def provider(request):
        observed.append((str(request.url), request.headers.get("authorization"), request.content))
        return httpx.Response(200, json={"text": "这是所选识别模型返回的内容。"})

    monkeypatch.setattr(
        "app.integrations.speech.provider.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    response = await client.post(
        "/api/v1/speech/transcribe", files={"file": ("answer.wav", wav_audio(), "audio/wav")}
    )
    assert response.status_code == 200, response.text
    url, authorization, content = observed[0]
    assert url == "http://asr.local/v1/audio/transcriptions"
    assert authorization == "Bearer " + key
    assert b"faster-whisper-large-v3" in content


@pytest.mark.asyncio
async def test_changing_draft_host_does_not_forward_saved_key(client, admin, monkeypatch):
    key = "{{SECRET_keepold8ts4}}"
    saved = await client.put(
        "/api/v1/speech-settings",
        json={"tts": "openai", "tts_base_url": "http://voice.old/v1", "tts_api_key": key},
    )
    assert saved.status_code == 200
    actual_client = httpx.AsyncClient
    auth_headers = []

    def provider(request):
        auth_headers.append(request.headers.get("authorization"))
        return httpx.Response(200, content=b"ID3local", headers={"content-type": "audio/mpeg"})

    monkeypatch.setattr(
        "app.integrations.speech.provider.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    response = await client.post(
        "/api/v1/speech/synthesize",
        json={"text": "试音", "base_url": "http://voice.new/v1", "api_key": ""},
    )
    assert response.status_code == 200
    assert auth_headers == [None]


@pytest.mark.asyncio
async def test_saved_url_change_clears_old_key_but_local_keyless_service_is_allowed(
    client, admin, db
):
    key = "{{SECRET_oldprovider82}}"
    saved = await client.put(
        "/api/v1/speech-settings",
        json={"tts": "openai", "tts_base_url": "https://cloud.old/v1", "tts_api_key": key},
    )
    assert saved.status_code == 200
    changed = await client.put(
        "/api/v1/speech-settings",
        json={"tts": "openai", "tts_base_url": "http://127.0.0.1:8880/v1", "tts_api_key": ""},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["tts_api_key_last4"] == ""
    stored = await db.get(AppSetting, "speech_settings")
    await db.refresh(stored)
    assert stored.value.get("tts_api_key_enc", "") == ""


@pytest.mark.asyncio
async def test_same_provider_root_to_v1_keeps_key_after_discovery(client, admin, db):
    key = "{{SECRET_rootkey84zb}}"
    saved = await client.put(
        "/api/v1/speech-settings",
        json={"tts": "openai", "tts_base_url": "http://localhost:8880", "tts_api_key": key},
    )
    assert saved.status_code == 200
    changed = await client.put(
        "/api/v1/speech-settings",
        json={"tts_base_url": "http://localhost:8880/v1", "tts_api_key": ""},
    )
    assert changed.status_code == 200
    assert changed.json()["tts_api_key_last4"] == key[-4:]
    stored = await db.get(AppSetting, "speech_settings")
    await db.refresh(stored)
    assert decrypt_secret(stored.value["tts_api_key_enc"]) == key


@pytest.mark.asyncio
async def test_saved_tts_directory_is_available_with_speech_kind_only(client, admin, monkeypatch):
    key = "{{SECRET_savedttsdir26}}"
    saved = await client.put(
        "/api/v1/speech-settings",
        json={
            "tts": "openai",
            "tts_base_url": "http://tts-directory.local/v1",
            "tts_api_key": key,
            "tts_model": "tts-model",
        },
    )
    assert saved.status_code == 200
    actual_client = httpx.AsyncClient
    observed = []

    def provider(request):
        observed.append(request)
        return httpx.Response(200, json={"data": [{"id": "tts-model"}]})

    monkeypatch.setattr(
        "app.integrations.llm.providers.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    response = await client.post("/api/v1/model-configs/discover", json={"speech_kind": "tts"})
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["id"] == "tts-model"
    assert str(observed[0].url) == "http://tts-directory.local/v1/models"
    assert observed[0].headers["authorization"] == "Bearer " + key
    assert key not in response.text


@pytest.mark.asyncio
async def test_temporary_legacy_preview_overrides_saved_independent_and_does_not_save(
    client, admin, db, monkeypatch
):
    from app.core.security import encrypt_secret, uuid7

    legacy = ModelConfig(
        id=uuid7(),
        name="所选连接",
        preset="custom",
        base_url="http://selected-chat.local/v1",
        api_key_enc=encrypt_secret("{{SECRET_selectedchat18}}"),
        api_key_last4="at18",
        model="chat-model",
        created_by=admin["id"],
    )
    db.add(legacy)
    await db.commit()
    saved = await client.put(
        "/api/v1/speech-settings",
        json={
            "tts": "openai",
            "tts_base_url": "http://saved-tts.local/v1",
            "tts_api_key": "{{SECRET_savedtts83d5}}",
            "tts_model": "audio-model",
        },
    )
    assert saved.status_code == 200
    actual_client = httpx.AsyncClient
    observed = []

    def provider(request):
        observed.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(200, content=b"ID3voice", headers={"content-type": "audio/mpeg"})

    monkeypatch.setattr(
        "app.integrations.speech.provider.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    preview = await client.post(
        "/api/v1/speech/synthesize",
        json={"text": "当前连接试听", "config_id": legacy.id, "model": "custom-tts"},
    )
    assert preview.status_code == 200
    assert observed[0] == (
        "http://selected-chat.local/v1/audio/speech",
        "Bearer {{SECRET_selectedchat18}}",
    )
    normal = await client.post("/api/v1/speech/synthesize", json={"text": "正式面试播报"})
    assert normal.status_code == 200
    assert observed[1] == (
        "http://saved-tts.local/v1/audio/speech",
        "Bearer {{SECRET_savedtts83d5}}",
    )
    explicit = await client.post(
        "/api/v1/speech/synthesize",
        json={
            "text": "独立服务试听",
            "config_id": legacy.id,
            "base_url": "http://saved-tts.local/v1",
        },
    )
    assert explicit.status_code == 200
    assert observed[2] == observed[1]
    current = (await client.get("/api/v1/speech-settings")).json()
    assert (
        current["tts_base_url"] == "http://saved-tts.local/v1" and current["tts_config_id"] is None
    )
