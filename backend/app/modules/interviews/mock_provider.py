"""Explicit development test provider; never selected implicitly."""
import copy
import re
from typing import Any

from .domain.rules import build_plan


def respond(task: str, payload: dict[str, Any]) -> dict[str, Any] | str:
    if task == "turn_completion":
        return {"decision": "unknown", "confidence": 0}

    if task == "semantic_control":
        return {"action": "answer", "confidence": 1, "contains_answer": True, "request_quote": ""}

    if task == "clarifier":
        return "可以先说明你采用的范围和前提，再围绕原问题给出分析。"

    if task == "planner":
        example = payload.get("schema_example")
        if isinstance(example, dict) and example.get("grounding_version") == "sources_v1":
            return copy.deepcopy(example)
        return build_plan(
            payload.get("type", "general"),
            payload.get("duration_min", 30),
            payload.get("persona", "standard"),
            payload.get("title", "后端开发工程师"),
            payload.get("skills", []),
        )

    if task == "interviewer":
        if payload.get("action") == "candidate_qa":
            return "这类岗位主要围绕 JD 中的职责开展工作，具体团队安排和招聘进度需要后续和 HR 确认。" + ("感谢你的交流，本场到这里结束。" if payload.get("finish_after_reply") else "你还有其他问题吗？")
        if payload.get("fallback_question"):
            return str(payload["fallback_question"])
        topic = payload.get("topic") or {}
        if payload.get("action") == "follow_up":
            used = set(payload.get("used_probe_ids") or [])
            for probe in topic.get("probe_points", []):
                if probe.get("id") not in used and probe.get("fallback_question"):
                    return str(probe["fallback_question"])
            return "你能具体说说刚才提到的这个步骤吗？"
        return topic.get("seed_question") or "你做过的相关实践主要解决什么问题？"

    if task == "judge":
        answer = payload.get("answer", "")
        topic = payload.get("topic", {})
        relevant = len(answer.strip()) >= 8 and not re.search(
            r"^(跳过|不知道|没听清|请重复)", answer.strip()
        )
        assessments = (
            [
                {
                    "point_id": pid,
                    "quote": answer[:300],
                    "reason": "开发测试供应商：该回答提供了可判断的说明。",
                    "evidence_status": "sufficient",
                }
                for pid in topic.get("assessment_point_ids", [])
            ]
            if relevant
            else []
        )
        if payload.get("answers"):
            assessments = [{**entry, "turn_id": segment["id"], "revision": segment.get("revision", 1), "quote": segment["content"][:300]} for segment in payload["answers"] for entry in assessments if len(segment["content"].strip()) >= 8]
        return {
            "intent": "answer",
            "answer_quality": "partial",
            "assessments": assessments,
            "missing_point_ids": [] if relevant else topic.get("assessment_point_ids", []),
            "suggested_action": "follow_up" if topic.get("depth_required") else "next",
            "follow_up_focus": topic.get(
                "probe_points", [{"goal": "请说明判断依据和验证方式。"}]
            )[0]["goal"],
        }

    return "连接正常。"
