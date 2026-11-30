"""Apply calibrated capability depth to actual selection, questions and immutable turn records."""

from __future__ import annotations

import copy
import re
from typing import Any

from app.modules.interviews.domain.depth_calibration import calibration_matches

DEPTHS = ("concept", "application", "tradeoff", "boundary_validation")
DIFFICULTY_CEILING = {"junior": 1, "mid": 2, "senior": 3}
DEPTH_INSTRUCTIONS = {
    "concept": "只确认一个基本概念或因果关系；不要求权衡多个方案或复杂失败边界。",
    "application": "只追问一个具体应用或实现步骤，要求说明它怎样起作用；不升级到架构权衡。",
    "tradeoff": "只追问一个方案取舍或适用约束，要求解释选择依据；不额外要求复杂验证设计。",
    "boundary_validation": "只追问一个失败边界及可检验的判断，允许候选人提出假设；未执行的验证不能说成已执行。",
}
PROBE_LEVELS = {
    "concept": r"基本|理解|背景|职责|个人贡献|目标",
    "application": r"实现|具体|应用|行动|步骤|过程",
    "tradeoff": r"方案|选择|取舍|依据|适用|条件",
    "boundary_validation": r"验证|测试|边界|失败|困难|限制|不适用",
}


def runtime_depth_plan(plan: dict[str, Any], judge_config: dict[str, Any] | None) -> dict[str, Any]:
    calibration = plan.get("capability_snapshot", {}).get("calibration", {})
    if calibration_matches(calibration, judge_config):
        return plan
    return {**plan, "capability_snapshot": {**plan.get("capability_snapshot", {}), "calibration": {**calibration, "automatic_depth_enabled": False}}}


def enabled_for(calibration: dict[str, Any], capability_id: str) -> bool:
    return bool(calibration.get("status") == "human_calibrated" and calibration.get("automatic_depth_enabled") and capability_id in calibration.get("calibrated_capability_ids", []))


def target_depth(state: dict[str, Any], capability_id: str, difficulty: str) -> str:
    desired = state.get(capability_id, {}).get("current_depth", "concept")
    level = DEPTHS.index(desired) if desired in DEPTHS else 0
    return DEPTHS[min(level, DIFFICULTY_CEILING.get(difficulty, 1))]


def question_depth(
    plan: dict[str, Any], topic: dict[str, Any], state: dict[str, Any], difficulty: str,
    kind: str = "question", probe: dict[str, Any] | None = None,
) -> dict[str, Any]:
    calibration = plan.get("capability_snapshot", {}).get("calibration", {})
    capabilities = topic.get("capability_ids", [])
    eligible = [cid for cid in capabilities if enabled_for(calibration, cid)]
    primary: str | None = (probe or {}).get("capability_id") or next(iter(eligible or capabilities), None)
    structural = bool((probe or {}).get("preserve_goal")) or topic.get("type") in ("behavioral", "career", "motivation") or (kind == "question" and (topic.get("type") == "project_deep_dive" or topic.get("task")))
    adapted = bool(primary in eligible and not structural)
    base = topic.get("actual_depth", "application" if topic.get("type") == "scenario" else "concept")
    depth = target_depth(state, primary, difficulty) if adapted and primary else base
    if depth not in DEPTHS:
        depth = "concept"
    if adapted and (probe or {}).get("depth") in DEPTHS:
        depth = (probe or {})["depth"]
    depth = DEPTHS[min(DEPTHS.index(depth), DIFFICULTY_CEILING.get(difficulty, 1))]
    return {
        "capability_ids": capabilities,
        "primary_capability_id": primary,
        "capability_depths": {primary: depth} if primary else {},
        "actual_depth": depth, "difficulty_ceiling": difficulty,
        "calibration_version": calibration.get("calibration_version"),
        "adapted": adapted,
        "reason": "calibrated_capability" if adapted else "structural_question" if structural else "fixed_user_difficulty",
    }


def apply_question_depth(
    plan: dict[str, Any], topic: dict[str, Any], state: dict[str, Any], difficulty: str,
    kind: str = "question", probe: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    topic = copy.deepcopy(topic)
    record = question_depth(plan, topic, state, difficulty, kind, probe)
    topic.update(actual_depth=record["actual_depth"], actual_difficulty=difficulty)
    if not record["adapted"]:
        return topic, record
    capability: dict[str, Any] = next((item for item in plan.get("capability_snapshot", {}).get("capabilities", []) if item["id"] == record["primary_capability_id"]), {})
    subject = capability.get("name", "这项技术")
    topic["depth_base_question"] = topic.get("depth_base_question", topic["seed_question"])
    for keyword in sorted(capability.get("keywords", []), key=len, reverse=True):
        match = re.search(re.escape(keyword), topic["depth_base_question"], re.I)
        if match:
            subject = match.group()
            break
    if kind == "question":
        questions = {
            "concept": f"{subject}的一个基本作用是什么？",
            "application": f"假设在一个小功能中使用{subject}，你会怎样实现？",
            "tradeoff": f"假设要选择{subject}的实现方案，你会优先权衡哪个约束？",
            "boundary_validation": f"假设{subject}的一个依赖失败，你会怎样验证影响？",
        }
        if topic.get("type") == "scenario" and record["actual_depth"] == "concept":
            questions["concept"] = f"假设遇到{subject}的问题，你会先确认哪个基本条件？"
        topic["seed_question"] = questions[record["actual_depth"]]
        topic["question_goal"] = f"在{record['actual_depth']}层次确认{subject}的一个判断。"
    return topic, record


def select_depth_probe(
    plan: dict[str, Any], topic: dict[str, Any], topic_state: dict[str, Any],
    capability_state: dict[str, Any], difficulty: str, fallback: dict[str, Any] | None,
    preserve_goal: bool = False,
) -> dict[str, Any] | None:
    record = question_depth(plan, topic, capability_state, difficulty, "follow_up")
    if not record["adapted"] or preserve_goal:
        return fallback
    used = set(topic_state.get("used_probe_ids", [])) | set(topic_state.get("addressed_probe_ids", []))
    level = record["actual_depth"]
    available = [probe for probe in topic.get("probe_points", []) if probe["id"] not in used]
    matching = [probe for probe in available if re.search(PROBE_LEVELS[level], probe["goal"]) and not (level != "boundary_validation" and re.search(r"验证|测试|边界|失败|不适用", probe["goal"]))]
    if matching:
        selected = copy.deepcopy(matching[0])
    else:
        identifier = f"depth:{record['primary_capability_id']}:{level}"
        if identifier in used:
            return None
        questions = {
            "concept": "你刚才提到的这个概念，主要解决什么问题？",
            "application": "你刚才提出的做法，第一步会怎样实现？",
            "tradeoff": "你选择刚才这个做法时，最看重哪个约束？",
            "boundary_validation": "你会怎样验证刚才这个做法在失败时仍符合预期？",
        }
        selected = {"id": identifier, "goal": DEPTH_INSTRUCTIONS[level], "fallback_question": questions[level]}
    selected.update(depth=level, capability_id=record["primary_capability_id"])
    return selected


def comparable_depth_profile(checkpoint: dict[str, Any]) -> dict[str, list[str]]:
    profile: dict[str, set[str]] = {}
    for record in checkpoint.get("question_depths", {}).values():
        for capability, depth in record.get("capability_depths", {}).items():
            if depth in DEPTHS:
                profile.setdefault(capability, set()).add(depth)
    return {capability: sorted(values, key=DEPTHS.index) for capability, values in sorted(profile.items())}
