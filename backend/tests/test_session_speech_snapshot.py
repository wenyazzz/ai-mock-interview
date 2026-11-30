"""One API check for frozen speech routes, preview independence and ownership."""

import pytest

from app.core.deps import current_user
from app.core.security import decrypt_secret, encrypt_secret, uuid7
from app.main import app
from app.model_registry import AppSetting, Interview, JobTarget, ModelAssignment, ModelConfig, User
from app.modules.model_config.schemas import SpeechSettings


@pytest.mark.asyncio
async def test_session_speech_uses_frozen_provider_and_hides_credentials(
    client, db, admin, monkeypatch
):
    old_key = "frozen-session-test-key"
    encrypted = encrypt_secret(old_key)
    speech = SpeechSettings(
        asr="openai",
        tts="openai",
        asr_model="old-asr",
        tts_model="old-tts",
        tts_voice="old-voice",
        asr_base_url="https://original-audio.example/v1",
        tts_base_url="https://original-audio.example/v1",
    ).model_dump()
    old_config = {
        "base_url": "https://original-audio.example/v1",
        "model": "old-tts",
        "preset": "custom",
        "voice": "old-voice",
        "speed": 1.2,
        "api_key_enc": encrypted,
    }
    model = ModelConfig(
        id=uuid7(),
        name="本地测试",
        preset="mock",
        base_url="http://localhost:9999/v1",
        model="mock",
        last_test={"ok": True},
    )
    target = JobTarget(id=uuid7(), user_id=admin["id"], title="后端开发", jd_text="掌握 SQL 基础")
    db.add_all([model, target])
    await db.flush()
    db.add(ModelAssignment(task="default", model_config_id=model.id))
    global_setting = await db.get(AppSetting, "speech_settings")
    original = {**speech, "tts_api_key_enc": encrypted, "asr_api_key_enc": encrypted}
    if global_setting:
        global_setting.value = original
    else:
        global_setting = AppSetting(key="speech_settings", value=original)
        db.add(global_setting)
    await db.commit()
    created = await client.post(
        "/api/v1/interviews",
        json={"job_target_id": target.id, "recruitment_stage": "campus", "duration_min": 15},
    )
    assert created.status_code == 201, created.text
    interview = await db.get(Interview, created.json()["id"])
    assert interview is not None
    assert decrypt_secret(interview.model_routes_snapshot["tts"]["api_key_enc"]) == old_key
    changed = {
        **speech,
        "tts_base_url": "https://new-audio.example/v1",
        "tts_model": "new-tts",
        "tts_api_key_enc": encrypt_secret("new-session-test-key"),
    }
    global_setting.value = changed
    await db.commit()
    observations = []

    async def synthesize(_db, text, *args, **options):
        observations.append(("tts", options))
        return b"ID3test", "audio/mpeg"

    async def stream(_db, text, *args, **options):
        observations.append(("stream", options))

        async def audio():
            yield b"ID3stream"

        return audio(), "audio/mpeg"

    async def transcribe(_db, file, *args, **options):
        observations.append(("asr", options))
        return {"text": "已识别"}

    monkeypatch.setattr("app.modules.model_config.service.synthesize", synthesize)
    monkeypatch.setattr("app.modules.model_config.service.synthesize_stream", stream)
    monkeypatch.setattr("app.modules.model_config.service.transcribe", transcribe)
    public = await client.get(f"/api/v1/interviews/{interview.id}/speech-settings")
    assert public.status_code == 200, public.text
    assert public.json()["tts_model"] == "old-tts"
    assert (
        old_key not in public.text
        and encrypted not in public.text
        and "api_key_enc" not in public.text
    )
    body = {
        "text": "请介绍你的项目",
        "interview_id": interview.id,
        "base_url": "https://override.example/v1",
        "model": "override-model",
    }
    assert (await client.post("/api/v1/speech/synthesize", json=body)).status_code == 200
    assert (await client.post("/api/v1/speech/synthesize/stream", json=body)).status_code == 200
    assert (
        await client.post(
            "/api/v1/speech/transcribe",
            data={"interview_id": interview.id, "base_url": "https://override.example/v1"},
            files={"file": ("answer.webm", b"test", "audio/webm")},
        )
    ).status_code == 200
    for kind, options in observations:
        config = options["resolved_config"]
        assert config["base_url"] == old_config["base_url"]
        assert config["model"] == ("old-asr" if kind == "asr" else "old-tts")
        assert config["api_key"] == old_key and "api_key_enc" not in config
    preview = await client.post(
        "/api/v1/speech/synthesize", json={"text": "试听", "model": "preview-model"}
    )
    assert preview.status_code == 200 and observations[-1][1]["model"] == "preview-model"
    assert "resolved_config" not in observations[-1][1]
    other = User(
        id=uuid7(), username="other_speech_owner", password_hash="unused", nickname="另一位"
    )
    db.add(other)
    await db.commit()
    app.dependency_overrides[current_user] = lambda: other
    count = len(observations)
    try:
        assert (
            await client.get(f"/api/v1/interviews/{interview.id}/speech-settings")
        ).status_code == 404
        assert (await client.post("/api/v1/speech/synthesize", json=body)).status_code == 404
        assert len(observations) == count
    finally:
        app.dependency_overrides.pop(current_user, None)
