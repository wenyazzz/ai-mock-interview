"""Neural speech uses the selected voice, without a chat model or API key."""

import pytest

from app.model_registry import AppSetting  # noqa: F401 — register tables before isolated DB creation


@pytest.mark.asyncio
async def test_edge_preview_uses_neural_voice_and_rate_without_saving(client, admin, monkeypatch):
    from app.integrations.speech import neural

    calls = []

    class Speaker:
        def __init__(self, text, voice, **kwargs):
            calls.append((text, voice, kwargs))

        async def stream(self):
            yield {"type": "SentenceBoundary", "text": "试听"}
            yield {"type": "audio", "data": b"ID3neural-audio"}

    monkeypatch.setattr(neural.edge_tts, "Communicate", Speaker)
    response = await client.post(
        "/api/v1/speech/synthesize",
        json={
            "text": "你好，先介绍一段经历。",
            "provider": "edge",
            "voice": "zh-CN-XiaoxiaoNeural",
            "speed": 0.95,
        },
    )
    assert response.status_code == 200, response.text
    assert response.content == b"ID3neural-audio"
    assert response.headers["content-type"].startswith("audio/mpeg")
    assert calls[0][1] == "zh-CN-XiaoxiaoNeural"
    assert calls[0][2]["rate"] == "-5%"
    assert calls[0][2]["connect_timeout"] == 5
    assert (await client.get("/api/v1/speech-settings")).json()["tts"] == "browser"


@pytest.mark.asyncio
async def test_saved_neural_provider_works_without_model_configuration(client, admin, monkeypatch):
    from app.integrations.speech import neural

    calls = []

    class Speaker:
        def __init__(self, text, voice, **kwargs):
            calls.append(voice)

        async def stream(self):
            yield {"type": "audio", "data": b"ID3yunxi"}

    monkeypatch.setattr(neural.edge_tts, "Communicate", Speaker)
    saved = await client.put(
        "/api/v1/speech-settings",
        json={"tts": "edge", "edge_voice": "zh-CN-YunxiNeural", "tts_speed": 1},
    )
    assert saved.status_code == 200, saved.text
    assert (await client.get("/api/v1/model-configs")).json()["items"] == []
    spoken = await client.post("/api/v1/speech/synthesize", json={"text": "请说说你的思路。"})
    assert spoken.status_code == 200
    assert calls == ["zh-CN-YunxiNeural"]


@pytest.mark.asyncio
async def test_neural_voice_catalog_uses_live_service_and_filters_chinese(
    client, admin, monkeypatch
):
    from app.integrations.speech import neural

    async def voices():
        return [
            {"ShortName": "zh-CN-XiaoxiaoNeural", "Locale": "zh-CN", "Gender": "Female"},
            {"ShortName": "zh-CN-YunxiNeural", "Locale": "zh-CN", "Gender": "Male"},
            {"ShortName": "en-US-AriaNeural", "Locale": "en-US", "Gender": "Female"},
        ]

    monkeypatch.setattr(neural.edge_tts, "list_voices", voices)
    monkeypatch.setattr(neural, "_voice_cache", None)
    response = await client.get("/api/v1/voices?provider=edge")
    assert response.status_code == 200, response.text
    assert [v["id"] for v in response.json()["items"]] == [
        "zh-CN-XiaoxiaoNeural",
        "zh-CN-YunxiNeural",
    ]


@pytest.mark.asyncio
async def test_neural_invalid_voice_rejected_and_service_failure_does_not_fallback(
    client, admin, monkeypatch
):
    from app.integrations.speech import neural

    class Speaker:
        def __init__(self, *args, **kwargs):
            pass

        async def stream(self):
            raise RuntimeError("external service echoed private request data")
            yield

    monkeypatch.setattr(neural.edge_tts, "Communicate", Speaker)
    bad = await client.post(
        "/api/v1/speech/synthesize",
        json={"text": "试听", "provider": "edge", "voice": "../../unsafe"},
    )
    assert bad.status_code == 422
    failed = await client.post(
        "/api/v1/speech/synthesize",
        json={"text": "试听", "provider": "edge", "voice": "zh-CN-XiaoxiaoNeural"},
    )
    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "TTS_UNAVAILABLE"
    assert "private request data" not in failed.text


@pytest.mark.asyncio
async def test_neural_catalog_deduplicates_and_rejects_unbounded_provider_data(
    client, admin, monkeypatch
):
    from app.integrations.speech import neural

    async def duplicates():
        return [
            {"ShortName": "zh-CN-YunxiNeural", "Locale": "zh-CN"},
            {"ShortName": "zh-CN-YunxiNeural", "Locale": "zh-CN"},
        ]

    monkeypatch.setattr(neural.edge_tts, "list_voices", duplicates)
    monkeypatch.setattr(neural, "_voice_cache", None)
    response = await client.get("/api/v1/voices?provider=edge")
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1

    async def oversized():
        return [{"ShortName": "zh-CN-YunxiNeural", "Locale": "zh-CN"}] * 10001

    monkeypatch.setattr(neural.edge_tts, "list_voices", oversized)
    monkeypatch.setattr(neural, "_voice_cache", None)
    response = await client.get("/api/v1/voices?provider=edge")
    assert response.status_code == 502


@pytest.mark.asyncio
async def test_neural_synthesis_rejects_control_characters_before_external_call(
    client, admin, monkeypatch
):
    from app.integrations.speech import neural

    calls = []

    class Speaker:
        def __init__(self, *args, **kwargs):
            calls.append(True)

        async def stream(self):
            yield {"type": "audio", "data": b"ID3audio"}

    monkeypatch.setattr(neural.edge_tts, "Communicate", Speaker)
    response = await client.post(
        "/api/v1/speech/synthesize",
        json={"text": "invalid\u0000control", "provider": "edge", "voice": "zh-CN-YunxiNeural"},
    )
    assert response.status_code == 422
    assert calls == []
