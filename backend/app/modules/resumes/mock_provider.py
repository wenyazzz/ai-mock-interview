"""Explicit development test provider; never selected implicitly."""
from typing import Any


def respond(task: str, payload: dict[str, Any]) -> dict[str, Any] | str:
    if task == "resume_parser":
        text = payload.get("text") or payload.get("raw_text", "")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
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
            )
            if s.lower() in text.lower()
        ]
        return {
            "education": [],
            "internships": [],
            "projects": [
                {
                    "type": "project",
                    "name": next(
                        (line for line in lines if "项目" in line or "研究" in line),
                        "待核对经历",
                    ),
                    "role": "",
                    "start": "",
                    "end": "",
                    "description": "\n".join(lines),
                    "tech_stack": skills,
                    "outcomes": "",
                }
            ]
            if lines
            else [],
            "skills": skills,
        }

    return "连接正常。"
