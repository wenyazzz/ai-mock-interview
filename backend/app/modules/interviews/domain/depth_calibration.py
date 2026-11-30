"""Operator-supplied human calibration; no remote or model-generated approval is accepted."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.integrations.llm.prompt_versions import PROMPT_VERSIONS


class JudgeIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)


class CalibrationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["depth_calibration_v1"] = "depth_calibration_v1"
    calibration_version: str = Field(min_length=1, max_length=100)
    content_version: str = Field(min_length=1, max_length=100)
    status: Literal["pending_human_review", "human_calibrated"]
    automatic_depth_enabled: bool = False
    role: Literal["backend", "agent"]
    recruitment_stages: list[Literal["internship", "campus"]] = Field(min_length=1, max_length=2)
    judge: JudgeIdentity | None = None
    judge_prompt_version: str | None = Field(default=None, min_length=1, max_length=100)
    reviewer: str = Field(default="", max_length=200)
    reviewed_at: datetime | None = None
    sample_set_id: str = Field(default="", max_length=200)
    reviewed_sample_count: int = Field(default=0, ge=0)
    calibrated_capability_ids: list[str] = Field(default_factory=list, max_length=20)
    reviewed_card_versions: dict[str, str] = Field(default_factory=dict, max_length=40)

    @model_validator(mode="after")
    def require_review_evidence(self):
        if self.automatic_depth_enabled and (
            self.status != "human_calibrated" or self.judge is None
            or not self.judge_prompt_version
            or not self.reviewer.strip() or self.reviewed_at is None
            or self.reviewed_at.tzinfo is None or not self.sample_set_id.strip()
            or self.reviewed_sample_count < 1 or not self.calibrated_capability_ids
            or not self.reviewed_card_versions
        ):
            raise ValueError("启用自动深度须填写人工审阅、样本集、Judge 身份与提示版本、能力和资料版本")
        return self


def read_record(path: Path) -> tuple[CalibrationRecord, str]:
    if path.stat().st_size > 65536:
        raise ValueError("校准记录不能超过 64 KiB")
    raw = path.read_bytes()
    return CalibrationRecord.model_validate_json(raw), hashlib.sha256(raw).hexdigest()


def load_depth_calibration(
    content_version: str, role: str, stage: str, cards: list[dict[str, Any]],
    judge_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    disabled = {"status": "pending_human_review", "automatic_depth_enabled": False, "calibration_version": None}
    from app.core.config import settings
    configured = settings.depth_calibration_file.strip()
    if not configured:
        return {**disabled, "reason": "not_configured"}
    try:
        record, digest = read_record(Path(configured).expanduser())
    except (OSError, ValueError):
        return {**disabled, "reason": "invalid_local_record"}
    snapshot = {**record.model_dump(mode="json"), "record_sha256": digest}
    reason = None
    expected_judge = record.judge.model_dump() if record.judge else None
    actual_judge = {key: (judge_config or {}).get(key) for key in ("id", "model", "version")}
    if record.content_version != content_version:
        reason = "content_version_mismatch"
    elif record.role != role or stage not in record.recruitment_stages:
        reason = "population_mismatch"
    elif expected_judge != actual_judge:
        reason = "judge_version_mismatch"
    elif record.judge_prompt_version != PROMPT_VERSIONS["judge"]:
        reason = "judge_prompt_version_mismatch"
    elif record.automatic_depth_enabled:
        available = {card["id"]: card for card in cards}
        if any(key not in available or available[key]["version"] != version for key, version in record.reviewed_card_versions.items()):
            reason = "card_version_mismatch"
        elif any(not any(cid in available[key]["capability_ids"] for key in record.reviewed_card_versions) for cid in record.calibrated_capability_ids):
            reason = "capability_without_reviewed_card"
    if reason:
        snapshot.update(automatic_depth_enabled=False, reason=reason)
    return snapshot


def calibration_matches(calibration: dict[str, Any], judge_config: dict[str, Any] | None) -> bool:
    return bool(
        calibration.get("status") == "human_calibrated"
        and calibration.get("automatic_depth_enabled")
        and calibration.get("judge_prompt_version") == PROMPT_VERSIONS["judge"]
        and calibration.get("judge") == {key: (judge_config or {}).get(key) for key in ("id", "model", "version")}
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="校验本地人工审核记录格式；不会代替人工审阅或启用配置。")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        record, digest = read_record(args.path)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({"schema_valid": True, "calibration_version": record.calibration_version, "automatic_depth_enabled": record.automatic_depth_enabled, "record_sha256": digest}, ensure_ascii=False))


if __name__ == "__main__":
    main()
