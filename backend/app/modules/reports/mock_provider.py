"""Explicit development test provider; never selected implicitly."""
from typing import Any


def respond(task: str, payload: dict[str, Any]) -> dict[str, Any] | str:
    if task == "reporter":
        topic = payload["topic"]
        answers = payload["answers"]
        assessments = []
        for answer in answers:
            if len(answer["content"].strip()) < 8 or answer["content"].strip() in (
                "跳过",
                "不知道",
                "没听清",
            ):
                continue
            for pid in topic.get("assessment_point_ids", []):
                assessments.append(
                    {
                        "point_id": pid,
                        "turn_id": answer["id"],
                        "revision": answer.get("revision", 1),
                        "quote": answer["content"][:200],
                        "reason": "开发测试结果：回答提供了相关的过程说明，正式评分需接入真实模型。",
                        "evidence_status": "sufficient",
                        "score": 72,
                    }
                )
        return {
            "assessments": assessments,
            "practice_assessments": [{"criterion": c, "status": "unknown"} for c in (payload.get("practice_target") or {}).get("success_criteria", [])],
            "highlights": ["已描述个人的思考或实践过程。"] if assessments else [],
            "issues": ["可以补充方案比较与验证依据。"] if assessments else [],
            "key_points": ["先说明目标与个人工作，再讲依据、取舍和验证方式。"],
            "rewrite_example": answers[0]["content"] + " [补充真实的比较依据和验证结果]"
            if answers
            else "",
            "next_steps": [
                {
                    "kind": "improvement",
                    "topic_ids": [topic["id"]],
                    "evidence_turn_ids": [answers[0]["id"]],
                    "gap": "补充方案比较及验证依据",
                    "exercise": "列出两种备选方案，用两分钟讲清选择过程。",
                    "success_criteria": [
                        "说明两种方案的适用条件",
                        "说明一个不适用场景",
                        "使用真实的验证结果",
                    ],
                }
            ]
            if assessments
            else [],
        }

    return "连接正常。"
