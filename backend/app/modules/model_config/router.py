from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import admin_user, current_user
from app.core.principals import Actor as User
from app.core.schemas import SuccessOutput
from app.modules.model_config import service
from app.modules.model_config.schemas import (
    AssignmentInput,
    AssignmentOutput,
    ModelDiscoverInput,
    ModelDiscoveryOutput,
    ModelInput,
    ModelPatch,
    ModelTestInput,
    PresetList,
    ProviderList,
    ProviderOutput,
    SpeechSettings,
    SpeechSettingsInput,
    TestOutput,
    VoiceList,
)

router = APIRouter(tags=["模型与语音配置"])


@router.get("/model-presets", response_model=PresetList)
async def presets(user: User = Depends(current_user)):
    return await service.presets(user=user)


@router.get("/model-configs", response_model=ProviderList)
async def configs(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await service.configs(user=user, db=db)


@router.post("/model-configs", status_code=201, response_model=ProviderOutput)
async def create_config(
    data: ModelInput, user: User = Depends(admin_user), db: AsyncSession = Depends(get_db)
):
    return await service.create_config(data=data, user=user, db=db)


@router.patch("/model-configs/{config_id}", response_model=ProviderOutput)
async def patch_config(
    config_id: str,
    data: ModelPatch,
    user: User = Depends(admin_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.patch_config(config_id=config_id, data=data, user=user, db=db)


@router.delete("/model-configs/{config_id}", response_model=SuccessOutput)
async def delete_config(
    config_id: str, user: User = Depends(admin_user), db: AsyncSession = Depends(get_db)
):
    return await service.delete_config(config_id=config_id, user=user, db=db)


@router.post("/model-configs/discover", response_model=ModelDiscoveryOutput)
async def discover(
    data: ModelDiscoverInput, user: User = Depends(admin_user), db: AsyncSession = Depends(get_db)
):
    return await service.discover(data=data, user=user, db=db)


@router.post("/model-configs/test", response_model=TestOutput)
async def test_config(
    data: ModelTestInput, user: User = Depends(admin_user), db: AsyncSession = Depends(get_db)
):
    return await service.test_config(data=data, user=user, db=db)


@router.get("/model-assignments", response_model=AssignmentOutput)
async def get_assignments(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await service.get_assignments(user=user, db=db)


@router.put("/model-assignments", response_model=AssignmentOutput)
async def set_assignments(
    data: AssignmentInput, user: User = Depends(admin_user), db: AsyncSession = Depends(get_db)
):
    return await service.set_assignments(data=data, user=user, db=db)


@router.get("/speech-settings", response_model=SpeechSettings)
async def get_speech(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    return await service.get_speech(user=user, db=db)


@router.put("/speech-settings", response_model=SpeechSettings)
async def set_speech(
    data: SpeechSettingsInput, user: User = Depends(admin_user), db: AsyncSession = Depends(get_db)
):
    return await service.set_speech(data=data, user=user, db=db)


@router.get("/voices", response_model=VoiceList)
async def voices(
    provider: Literal["openai", "edge"] = "openai", user: User = Depends(current_user)
):
    return await service.voices(provider=provider, user=user)
