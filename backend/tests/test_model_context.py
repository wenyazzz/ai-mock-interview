"""Bound interviewer requests while retaining attributable, current conversation context."""

import copy
import json

from app.modules.interviews.domain.context import compact_interviewer_payload


def turn(identifier, content, revision=1, **values):
    return {"id": identifier, "turn_id": identifier, "content": content, "revision": revision, **values}


def test_long_session_omits_full_memory_and_duplicate_recent_turns_without_losing_evidence():
    history = [turn(f"a{index}", f"回答 {index}：" + "我负责接口实现并验证失败恢复。" * 20)
               for index in range(50)]
    payload = {
        "memory_history": history,
        "topic_history": history[-8:],
        "recent_history": history[-12:],
        "asked_questions": ["你如何验证失败恢复？"],
        "answer": history[-1]["content"],
        "project_memory": {"facts": [{"turn_id": "a1", "revision": 1, "quote": "尚未上线"}]},
        "candidate_sources": [{"id": "answer:a49", "revision": 1, "text": history[-1]["content"]}],
        "question_basis": {"candidate_refs": [{"source_id": "answer:a49", "quote": "我负责接口实现"}]},
        "source_catalog": [{"id": "job:title", "kind": "job", "text": "后端开发工程师"}],
        "resume": {"projects": [{"name": "课程项目"}]},
        "jd_text": "熟悉接口设计与测试",
    }
    original = copy.deepcopy(payload)

    compacted = compact_interviewer_payload(payload)

    assert payload == original
    assert "memory_history" not in compacted
    assert compacted["topic_history"] == history[-8:]
    assert compacted["recent_history"] == history[-12:-8]
    for key in ("asked_questions", "answer", "project_memory", "candidate_sources", "question_basis",
                "source_catalog", "resume", "jd_text"):
        assert compacted[key] == original[key]
    assert len(json.dumps(compacted, ensure_ascii=False)) < len(json.dumps(payload, ensure_ascii=False)) * 0.5


def test_duplicate_turns_keep_latest_revision_and_distinct_turns_with_same_words():
    original = turn("a1", "已经上线", revision=1)
    corrected = turn("a1", "尚未上线", revision=2)
    independent = turn("a2", "尚未上线", revision=1)
    payload = {
        "topic_history": [original, original],
        "recent_history": [corrected, independent],
        "history": [original, independent],
    }

    compacted = compact_interviewer_payload(payload)

    assert compacted["topic_history"] == [corrected]
    assert compacted["recent_history"] == [independent]
    assert compacted["history"] == []
    assert payload["topic_history"][0]["revision"] == 1


def test_internal_task_reference_is_omitted_but_candidate_work_and_materials_are_preserved():
    payload = {
        "topic": {"id": "task-topic", "task": {
            "code": "def run(): pass", "question": "你会先检查哪里？",
            "reference_analysis": "内部参考分析，不应交给出题模型复述",
            "constraints": ["仅使用给定材料"],
        }},
        "task_submission": {"revision": 3, "content": "我的分析和修改"},
    }

    compacted = compact_interviewer_payload(payload)

    assert "reference_analysis" not in compacted["topic"]["task"]
    assert compacted["topic"]["task"]["code"] == payload["topic"]["task"]["code"]
    assert compacted["topic"]["task"]["constraints"] == ["仅使用给定材料"]
    assert compacted["task_submission"] == payload["task_submission"]
    assert "reference_analysis" in payload["topic"]["task"]
