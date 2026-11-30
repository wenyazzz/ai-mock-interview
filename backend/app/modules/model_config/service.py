import hashlib
import json
import secrets
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.core.principals import Actor as User
from app.core.security import decrypt_secret, encrypt_secret
from app.integrations.llm.connection_probe import probe_connection
from app.modules.model_config import repository
from app.modules.model_config.models import ModelConfig
from app.modules.model_config.schemas import (
    AssignmentInput,
    ModelDiscoverInput,
    ModelInput,
    ModelPatch,
    ModelTestInput,
    SpeechSettings,
    SpeechSettingsInput,
)
from app.modules.model_config.schemas import SpeechSynthesisInput as SpeechSynthesisInput
from app.modules.model_config.speech_service import capability_snapshot as capability_snapshot
from app.modules.model_config.speech_service import (
    resolve_speech_provider as resolve_speech_provider,
)
from app.modules.model_config.speech_service import synthesize as synthesize
from app.modules.model_config.speech_service import synthesize_stream as synthesize_stream
from app.modules.model_config.speech_service import transcribe as transcribe
from app.modules.settings.service import get_setting, put_setting

TEST_CACHE: dict[str, dict] = {}
PRESETS = [
    {
        "id": "custom",
        "name": "自定义 OpenAI 兼容服务",
        "base_url": "",
        "model": "",
        "requires_key": False,
    },
    {
        "id": "lmstudio",
        "name": "LM Studio（本地）",
        "base_url": "http://localhost:1234/v1",
        "model": "",
        "requires_key": False,
    },
    {
        "id": "openai",
        "name": "OpenAI 兼容",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "requires_key": True,
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "requires_key": True,
    },
    {
        "id": "qwen",
        "name": "通义千问 / 百炼",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "requires_key": True,
    },
    {
        "id": "zhipu",
        "name": "智谱",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
        "requires_key": True,
    },
    {
        "id": "moonshot",
        "name": "Moonshot",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "requires_key": True,
    },
    {
        "id": "ollama",
        "name": "Ollama（本地）",
        "base_url": "http://localhost:11434/v1",
        "model": "qwen3:8b",
        "requires_key": False,
    },
]


def model_output(config: ModelConfig) -> dict:
    return {
        key: getattr(config, key)
        for key in (
            "id",
            "name",
            "preset",
            "base_url",
            "model",
            "api_key_last4",
            "context_window",
            "version",
            "supports_json",
            "last_test",
            "created_at",
        )
    }


def config_snapshot(config: ModelConfig) -> dict:
    result = {
        key: getattr(config, key)
        for key in (
            "id",
            "name",
            "preset",
            "base_url",
            "model",
            "api_key_enc",
            "context_window",
            "version",
            "supports_json",
        )
    }
    result["supports_response_format"] = (config.last_test or {}).get(
        "supports_response_format", True
    )
    return result


async def resolve_model(db: AsyncSession, task: str) -> ModelConfig:
    visible = {"planner": "interviewer", "resume_parser": "parser", "jd_parser": "parser"}.get(
        task, task
    )
    assignment = await repository.get_assignment(db, visible)
    if not assignment or not assignment.model_config_id:
        assignment = await repository.get_default_assignment(db)
    config = (
        await repository.get_config(db, assignment.model_config_id)
        if assignment and assignment.model_config_id
        else None
    )
    if not config:
        raise AppError(
            409, "MODEL_NOT_CONFIGURED", "还没有可用的模型，请先在设置里添加模型", {"task": visible}
        )
    if config.last_test and (not config.last_test.get("ok")):
        raise AppError(
            409,
            "MODEL_NOT_CONFIGURED",
            f"{config.name} 最近的连接测试未通过，请先检查模型设置",
            {"task": visible},
        )
    return config


async def seed_environment_model(db: AsyncSession, user_id: str):
    if not settings.llm_base_url or not settings.llm_model or await repository.first_config_id(db):
        return
    ModelInput(name="部署预设模型", base_url=settings.llm_base_url, model=settings.llm_model)
    config = ModelConfig(
        name="部署预设模型",
        preset="openai",
        base_url=settings.llm_base_url.rstrip("/"),
        model=settings.llm_model,
        api_key_enc=encrypt_secret(settings.llm_api_key),
        api_key_last4=settings.llm_api_key[-4:],
        created_by=user_id,
    )
    repository.add_config(db, config)
    await db.flush()
    repository.add_default_assignment(db, config.id)


def _fingerprint(value: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            {key: value.get(key) for key in ("base_url", "model", "api_key", "preset")},
            sort_keys=True,
        ).encode()
    ).hexdigest()


def _attach_test(config: ModelConfig, token: str | None, user_id: str):
    if not token:
        return
    cached = TEST_CACHE.get(token)
    value = {**config_snapshot(config), "api_key": decrypt_secret(config.api_key_enc)}
    if (
        not cached
        or cached["expires"] < time.time()
        or cached["user_id"] != user_id
        or (cached["fingerprint"] != _fingerprint(value))
    ):
        raise AppError(409, "TEST_EXPIRED", "连接测试已过期或配置已修改，请重新测试连接")
    config.last_test = cached["result"]
    config.supports_json = cached["result"]["supports_json"]
    TEST_CACHE.pop(token, None)


async def presets(*, user: User):
    items = list(PRESETS)
    if settings.mock_llm:
        items.append(
            {
                "id": "mock",
                "name": "Mock（开发测试）",
                "base_url": "http://localhost/mock",
                "model": "mock-model",
                "requires_key": False,
            }
        )
    return {"items": items, "next_cursor": None}


async def configs(*, user: User, db: AsyncSession):
    return {
        "items": [model_output(row) for row in await repository.list_configs(db)],
        "next_cursor": None,
    }


async def create_config(*, data: ModelInput, user: User, db: AsyncSession):
    if data.preset == "mock" and (not settings.mock_llm):
        raise AppError(422, "VALIDATION_FAILED", "开发测试模型未启用")
    row = ModelConfig(
        **data.model_dump(exclude={"api_key", "test_token"}),
        api_key_enc=encrypt_secret(data.api_key),
        api_key_last4=data.api_key[-4:],
        created_by=user.id,
    )
    repository.add_config(db, row)
    await db.flush()
    _attach_test(row, data.test_token, user.id)
    await db.commit()
    return model_output(row)


async def patch_config(*, config_id: str, data: ModelPatch, user: User, db: AsyncSession):
    row = await repository.get_config(db, config_id)
    if not row:
        raise AppError(404, "NOT_FOUND", "模型配置不存在")
    values = data.model_dump(exclude_unset=True, exclude={"api_key", "test_token"})
    previous_url = row.base_url
    if values.get("preset") == "mock" and (not settings.mock_llm):
        raise AppError(422, "VALIDATION_FAILED", "开发测试模型未启用")
    changed = any((getattr(row, key) != value for key, value in values.items()))
    for key, value in values.items():
        if value is not None or key == "context_window":
            setattr(row, key, value)
    if data.api_key:
        changed |= decrypt_secret(row.api_key_enc) != data.api_key
        row.api_key_enc = encrypt_secret(data.api_key)
        row.api_key_last4 = data.api_key[-4:]
    elif "base_url" in values and values["base_url"]:
        from app.integrations.llm.providers import same_provider_url

        if not same_provider_url(previous_url, row.base_url):
            row.api_key_enc = ""
            row.api_key_last4 = ""
    if changed:
        row.version += 1
        row.last_test = None
        row.supports_json = False
    _attach_test(row, data.test_token, user.id)
    await db.commit()
    return model_output(row)


async def delete_config(*, config_id: str, user: User, db: AsyncSession):
    row = await repository.get_config(db, config_id)
    if not row:
        raise AppError(404, "NOT_FOUND", "模型配置不存在")
    if await repository.find_assignment_using_config(db, config_id):
        raise AppError(409, "MODEL_IN_USE", "先修改使用此模型的任务分配，再删除配置")
    if _config_usage_check is not None and await _config_usage_check(db, config_id):
        raise AppError(409, "MODEL_IN_USE", "此模型仍用于未结束的面试，请先结束或显式更换模型")
    await repository.delete_config(db, row)
    await db.commit()
    return {"ok": True}


async def discover(*, data: ModelDiscoverInput, user: User, db: AsyncSession):
    from app.integrations.llm.providers import discover_models, same_provider_url

    if data.speech_kind and (not data.id):
        from app.modules.model_config.speech_service import resolve_speech_provider

        provider = await resolve_speech_provider(
            db, data.speech_kind, base_url=data.base_url, api_key=data.api_key
        )
        base_url, api_key = (provider["base_url"], provider["api_key"])
        preset = (
            data.preset if "preset" in data.model_fields_set else provider.get("preset", "custom")
        )
    else:
        row = await repository.get_config(db, data.id) if data.id else None
        if data.id and (not row):
            raise AppError(404, "NOT_FOUND", "模型配置不存在")
        base_url = data.base_url or (row.base_url if row else "")
        if data.api_key:
            api_key = data.api_key
        elif row and (not data.base_url or same_provider_url(data.base_url, row.base_url)):
            api_key = decrypt_secret(row.api_key_enc)
        else:
            api_key = ""
        preset = (
            data.preset if "preset" in data.model_fields_set else row.preset if row else "custom"
        )
    return await discover_models(base_url, api_key, preset)


async def _probe(config: dict) -> dict:
    return await probe_connection(config, mock_enabled=settings.mock_llm)


async def test_config(*, data: ModelTestInput, user: User, db: AsyncSession):
    row = await repository.get_config(db, data.id) if data.id else None
    if data.id and (not row):
        raise AppError(404, "NOT_FOUND", "模型配置不存在")
    if row:
        config = {**config_snapshot(row), "api_key": decrypt_secret(row.api_key_enc)}
        for key in ("name", "preset", "base_url", "model", "context_window"):
            if key in data.model_fields_set:
                config[key] = getattr(data, key)
        if data.api_key:
            config["api_key"] = data.api_key
        elif data.base_url:
            from app.integrations.llm.providers import same_provider_url

            if not same_provider_url(row.base_url, data.base_url):
                config["api_key"] = ""
    else:
        config = data.model_dump(exclude={"id"})
    valid = ModelInput.model_validate(
        config | {"name": config.get("name", "连接测试")}
        if not row
        else {
            key: config.get(key)
            for key in ("name", "preset", "base_url", "model", "api_key", "context_window")
        }
    )
    config = valid.model_dump()
    if config["preset"] == "mock" and (not settings.mock_llm):
        raise AppError(422, "VALIDATION_FAILED", "开发测试模型未启用")
    result = await _probe(config)
    token = secrets.token_urlsafe(24)
    TEST_CACHE[token] = {
        "user_id": user.id,
        "expires": time.time() + 600,
        "fingerprint": _fingerprint(config),
        "result": result,
    }
    if row and _fingerprint(
        {**config_snapshot(row), "api_key": decrypt_secret(row.api_key_enc)}
    ) == _fingerprint(config):
        await repository.save_connection_test(db, result, row.id, row.version)
        await db.commit()
    for key in list(TEST_CACHE):
        if TEST_CACHE[key]["expires"] < time.time():
            TEST_CACHE.pop(key, None)
    return {**result, "test_token": token}


async def assignments_output(db: AsyncSession):
    assignments: dict[str, str | None] = {
        task: None for task in ("default", "interviewer", "judge", "reporter", "parser")
    }
    for row in await repository.list_assignments(db):
        assignments[row.task] = row.model_config_id
    resolved: dict[str, dict | None] = {}
    for task in ("interviewer", "judge", "reporter", "parser"):
        config_id = assignments[task] or assignments["default"]
        config = await repository.get_config(db, config_id) if config_id else None
        resolved[task] = model_output(config) if config else None
    return {"assignments": assignments, "resolved": resolved}


async def get_assignments(*, user: User, db: AsyncSession):
    return await assignments_output(db)


async def set_assignments(*, data: AssignmentInput, user: User, db: AsyncSession):
    for task, config_id in data.assignments.items():
        if config_id and (not await repository.get_config(db, config_id)):
            raise AppError(404, "NOT_FOUND", "所选模型不存在")
        row = await repository.get_assignment(db, task)
        if row:
            row.model_config_id = config_id
        else:
            repository.add_assignment(db, config_id, task)
    await db.commit()
    return await assignments_output(db)


def public_speech_settings(stored: dict) -> SpeechSettings:
    public = {key: value for key, value in stored.items() if key in SpeechSettings.model_fields}
    return SpeechSettings.model_validate(public)


async def get_speech(*, user: User, db: AsyncSession):
    return public_speech_settings(
        await get_setting(db, "speech_settings", SpeechSettings().model_dump())
    )


async def set_speech(*, data: SpeechSettingsInput, user: User, db: AsyncSession):
    from app.integrations.llm.providers import same_provider_url

    previous = await get_setting(db, "speech_settings", SpeechSettings().model_dump())
    stored = {
        **previous,
        **data.model_dump(
            exclude_unset=True,
            exclude={"asr_api_key", "tts_api_key", "asr_api_key_last4", "tts_api_key_last4"},
        ),
    }
    for kind in ("asr", "tts"):
        submitted_key = getattr(data, kind + "_api_key")
        if submitted_key:
            stored[kind + "_api_key_enc"] = encrypt_secret(submitted_key)
            stored[kind + "_api_key_last4"] = submitted_key[-4:]
        elif previous.get(kind + "_base_url") != stored.get(kind + "_base_url") and (
            not same_provider_url(
                previous.get(kind + "_base_url") or "", stored.get(kind + "_base_url") or ""
            )
        ):
            stored[kind + "_api_key_enc"] = ""
            stored[kind + "_api_key_last4"] = ""
        else:
            stored.setdefault(kind + "_api_key_enc", "")
            stored.setdefault(kind + "_api_key_last4", "")
        identifier = stored.get(kind + "_config_id")
        if (
            stored.get(kind) == "openai"
            and (not stored.get(kind + "_base_url"))
            and (not identifier or not await repository.get_config(db, identifier))
        ):
            raise AppError(
                422, "VALIDATION_FAILED", "请为语音填写独立服务地址，或选择可复用的模型配置"
            )
    if stored.get("tts") == "edge":
        from app.integrations.speech.neural import validate_voice

        validate_voice(stored.get("edge_voice", "zh-CN-XiaoxiaoNeural"))
    await put_setting(db, "speech_settings", stored)
    await db.commit()
    return public_speech_settings(stored)


async def voices(*, provider: Literal["openai", "edge"] = "openai", user: User):
    if provider == "edge":
        from app.integrations.speech.neural import voices as neural_voices

        return await neural_voices()
    names = {
        "alloy": "Alloy · 中性",
        "ash": "Ash · 平稳",
        "ballad": "Ballad · 柔和",
        "coral": "Coral · 自然",
        "echo": "Echo · 清晰",
        "fable": "Fable · 叙述",
        "nova": "Nova · 明快",
        "onyx": "Onyx · 沉稳",
        "sage": "Sage · 温和",
        "shimmer": "Shimmer · 轻柔",
        "verse": "Verse · 自然",
        "marin": "Marin · 自然",
        "cedar": "Cedar · 平稳",
    }
    return {
        "items": [{"id": identifier, "name": name} for identifier, name in names.items()],
        "next_cursor": None,
    }


async def routes_snapshot(db: AsyncSession) -> dict[str, Any]:
    assignments = {a.task: a.model_config_id for a in (await repository.list_assignments(db)).all()}
    result = {}
    for task, display in [
        ("planner", "interviewer"),
        ("interviewer", "interviewer"),
        ("judge", "judge"),
        ("reporter", "reporter"),
    ]:
        cid = assignments.get(display) or assignments.get("default")
        config = await repository.get_config(db, cid) if cid else None
        if config is None or not config.last_test or (not config.last_test.get("ok")):
            raise AppError(
                409,
                "MODEL_NOT_CONFIGURED",
                f"{dict(interviewer='面试官', judge='单轮评估', reporter='报告')[display]}还没有测试通过的模型，请先去模型设置",
            )
        result[task] = config_snapshot(config)
    return result


async def get_config(db: AsyncSession, identifier: str):
    return await repository.get_config(db, identifier)


_config_usage_check: Callable[[AsyncSession, str], Awaitable[bool]] | None = None


def register_config_usage_check(callback: Callable[[AsyncSession, str], Awaitable[bool]]) -> None:
    global _config_usage_check
    _config_usage_check = callback
