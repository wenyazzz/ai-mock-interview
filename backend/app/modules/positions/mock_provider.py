"""Explicit development test provider; never selected implicitly."""
from typing import Any


def respond(task: str, payload: dict[str, Any]) -> dict[str, Any] | str:
    if task == "jd_parser":
        text = payload.get("jd_text") or payload.get("text", "")
        skills = [
            s
            for s in (
                "Python",
                "Java",
                "Go",
                "JavaScript",
                "TypeScript",
                "React",
                "MySQL",
                "Redis",
                "PyTorch",
                "ROS",
                "Agent",
                "Kafka",
            )
            if s.lower() in text.lower()
        ]
        lines = [s.strip() for s in text.splitlines() if s.strip()]
        title = payload.get("title") or next(
            (s for s in lines if "工程师" in s and len(s) <= 100), "目标岗位"
        )
        return {
            "title": title,
            "skills": skills,
            "responsibilities": lines[:3],
            "requirements": lines[3:],
            "bonus": [],
            "assessment_summary": "专业知识、个人实践和岗位动机；重点技能："
            + "、".join(skills),
        }

    return "连接正常。"
