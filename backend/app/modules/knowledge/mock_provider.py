"""Explicit development test provider; never selected implicitly."""
from typing import Any


def respond(task: str, payload: dict[str, Any]) -> dict[str, Any] | str:
    if task == "knowledge_answer":
        source = payload["sources"][0]
        return {"answer": "根据资料：" + source["text"][:500], "citations": [{"chunk_id": source["chunk_id"], "quote": source["text"][:100]}], "has_evidence": True}

    if task == "knowledge_questions":
        sources = payload["sources"]
        return {"questions": [{"question": ("假设需要应用这份资料，" if payload.get("question_type") == "scenario" else "") + f"请说明第{i+1}个练习中这项技术的适用条件？", "question_type": payload.get("question_type", "knowledge"), "reference_answer": sources[i % len(sources)]["text"][:1000], "key_points": ["说明原理和适用条件"], "scoring_rubric": ["原理准确并说明约束，接受合理替代方案"], "follow_ups": ["条件发生变化时，你会怎样验证？"], "difficulty": payload["difficulty"], "status": "draft", "source_refs": [{"chunk_id": sources[i % len(sources)]["chunk_id"], "quote": sources[i % len(sources)]["text"][:100]}]} for i in range(payload["count"])]}

    return "连接正常。"
