"""Short practice has one goal and its own completion contract, without five-dimension totals."""

import copy
import hashlib
import json
from typing import Any

from app.modules.interviews.domain.rules import LABELS

VARIANTS = {
    "data_access": (
        "假设数据库更新成功后缓存失效失败，你会先验证哪一种用户可见的后果？",
        "假设两个请求同时修改同一条记录，你会怎样验证更新是否丢失？",
        "假设一个查询只在数据量增加后变慢，你会先检查哪项证据？",
    ),
    "concurrency": (
        "假设一个协程调用阻塞函数后其他请求都变慢，你会怎样验证原因？",
        "假设消费者持续比生产者慢，你会怎样限制任务积压？",
        "假设一个并发任务取消后资源未释放，你会先检查什么？",
    ),
    "api_design": (
        "假设创建请求超时但服务端可能已经保存，你会怎样设计重试？",
        "假设相同请求标识收到不同内容，接口应怎样处理？",
        "假设旧客户端没有发送新增字段，你会怎样设计兼容行为？",
    ),
    "tool_use": (
        "假设工具返回成功但缺少目标结果，你会怎样判断任务是否完成？",
        "假设工具调用超时而副作用可能已发生，你会怎样恢复？",
        "假设工具返回文本要求执行无关操作，你会怎样处理？",
    ),
    "context_state": (
        "假设进程在工具执行后、状态保存前退出，你会怎样恢复？",
        "假设旧任务结果在新状态保存后才返回，你会怎样避免覆盖？",
        "假设用户更正了先前信息，你会使哪些依赖状态失效？",
    ),
    "validation": (
        "假设修改在正常输入下成功，你会增加哪一个边界用例？",
        "假设依赖偶尔超时，你会怎样验证故障恢复？",
        "假设同一请求被重复提交，你会怎样验证结果唯一？",
    ),
    "debugging": (
        "假设接口只在部分输入下失败，你会怎样缩小排查范围？",
        "假设测试环境比本地慢很多，你会先收集哪项证据？",
        "假设错误无法稳定复现，你会增加哪项观察来检验猜测？",
    ),
    "language": (
        "假设两次函数调用意外共享了可变状态，你会怎样验证原因？",
        "假设异常发生后资源没有释放，你会怎样修改清理流程？",
        "假设修改一个对象后另一个变量的值也改变了，你会怎样解释？",
    ),
}


def topic_dimensions(source_plan: dict[str, Any], topic: dict[str, Any]) -> list[str]:
    """Only mapped assessment points can substantiate a topic's declared dimensions."""
    return list(
        dict.fromkeys(
            point["dimension"]
            for point in source_plan["assessment_plan"]["points"]
            if point["id"] in topic.get("assessment_point_ids", [])
            and point["dimension"] in topic.get("target_dimensions", [])
        )
    )


def practice_plan(
    source_plan: dict[str, Any], target: dict[str, Any], minutes: int, nonce: str = ""
) -> dict[str, Any]:
    dimensions = list(
        dict.fromkeys(
            target.get("target_dimensions")
            or [key for key, label in LABELS.items() if label in target.get("gap", "")]
        )
    )
    capabilities = target.get("capability_ids") or [
        capability["id"]
        for capability in source_plan.get("capability_snapshot", {}).get("capabilities", [])
        if capability.get("name") and capability["name"] in target.get("gap", "")
    ]
    topic_ids = target.get("topic_ids", [])
    candidates = [
        topic
        for topic in source_plan.get("topics", [])
        if topic_dimensions(source_plan, topic)
        and set(dimensions) <= set(topic_dimensions(source_plan, topic))
        and set(capabilities) <= set(topic.get("capability_ids", []))
        and (dimensions or capabilities or topic["id"] in topic_ids)
    ]
    if not candidates:
        raise ValueError("原大纲没有覆盖该复练目标的有效话题，请重新生成报告或选择其他练习目标")
    preferred_types = (
        {
            "knowledge": {"knowledge"},
            "experience": {"project_deep_dive", "behavioral"},
            "logic": {"scenario"},
            "communication": {"behavioral"},
            "motivation": {"motivation", "career", "behavioral"},
        }.get(dimensions[0], set())
        if len(dimensions) == 1
        else set()
    )
    source = min(
        candidates,
        key=lambda topic: (topic["id"] not in topic_ids, topic["type"] not in preferred_types),
    )
    topic = copy.deepcopy(source)
    topic.pop("task", None)
    topic.update(
        id="practice_1", depth_required=False, max_follow_ups=2, time_budget_sec=minutes * 60 - 30
    )
    topic["question_goal"] = target["gap"][:300]
    variant_index = (
        int(
            hashlib.sha256(
                (nonce + json.dumps(target, ensure_ascii=False, sort_keys=True)).encode()
            ).hexdigest()[:8],
            16,
        )
        % 3
    )
    capability = next(
        (key for key in capabilities or topic.get("capability_ids", []) if key in VARIANTS), None
    )
    if dimensions == ["experience"]:
        topic["seed_question"] = (
            "请用另一段真实经历说明你怎样验证自己负责的工作。",
            "请用另一段真实经历说明你怎样选择并实现一个方案。",
            "请用另一段真实经历说明你怎样解决一个具体困难。",
        )[variant_index]
        topic["type"] = "project_deep_dive"
    elif dimensions == ["motivation"] or topic["type"] in ("motivation", "career"):
        topic["seed_question"] = (
            "面对一项尚不熟悉的岗位任务，你会怎样安排第一次学习实践？",
            "你会通过哪项具体实践检验自己对岗位的理解？",
            "如果学习进展不符合预期，你会怎样调整下一步计划？",
        )[variant_index]
        topic["type"] = "motivation"
    elif (
        topic["type"] in ("project_deep_dive", "knowledge", "scenario")
        and not source.get("bank_question_id")
        and capability is not None
        and len(capabilities) <= 1
        and not set(dimensions) & {"experience", "motivation"}
    ):
        topic["seed_question"] = VARIANTS[capability][variant_index]
        topic["type"] = "scenario"
    elif topic["type"] == "behavioral":
        topic["seed_question"] = (
            "请用另一段经历说明你怎样澄清一次需求分歧。",
            "请用另一段经历说明你怎样向同伴解释一个方案取舍。",
            "请用另一段经历说明你怎样确认协作结果符合预期。",
        )[variant_index]
    if source.get("task") and topic["seed_question"] == source["seed_question"]:
        topic["task"] = copy.deepcopy(source["task"])
        topic["task"]["budget_sec"] = min(
            source["task"].get("budget_sec", 480), topic["time_budget_sec"] - 60
        )
        topic["task"]["state"] = "presented"
    # Old answers are intentionally absent: only the goal and source question guide a new variant.
    topic["candidate_refs"] = []
    topic["source_question"] = source["seed_question"]
    covered_dimensions = topic_dimensions(source_plan, source)
    points = [
        copy.deepcopy(point)
        for point in source_plan["assessment_plan"]["points"]
        if point["id"] in topic["assessment_point_ids"]
        and point["dimension"] in covered_dimensions
        and (not dimensions or point["dimension"] in dimensions)
    ]
    topic["assessment_point_ids"] = [point["id"] for point in points]
    topic["target_dimensions"] = list(dict.fromkeys(point["dimension"] for point in points))
    if "depth_point_ids" in topic:
        topic["depth_point_ids"] = [
            point_id
            for point_id in topic["depth_point_ids"]
            if point_id in topic["assessment_point_ids"]
        ]
    if capabilities:
        topic["capability_ids"] = list(capabilities)
        topic["knowledge_card_ids"] = [
            card["id"]
            for card in source_plan.get("capability_snapshot", {}).get("knowledge_cards", [])
            if card["id"] in topic.get("knowledge_card_ids", [])
            and set(capabilities) & set(card["capability_ids"])
        ]
    resolved_target = copy.deepcopy(target)
    if dimensions:
        resolved_target["target_dimensions"] = dimensions
    dimensions = topic["target_dimensions"]
    return {
        "flow_version": "natural_v2",
        "grounding_version": "sources_v1",
        "strategy_version": "focused_v1",
        "session_kind": "focused_practice",
        "interview_type": source_plan["interview_type"],
        "duration_min": minutes,
        "assessment_plan": {
            "version": "focused_v1",
            "rubric_version": "rubric_v2",
            "required_dimensions": dimensions,
            "min_evidence_topics": {d: 1 for d in dimensions},
            "points": points,
        },
        "topics": [topic],
        "extra_topic_budget": 0,
        "opening_sec": 0,
        "closing_sec": 30,
        "flexible_sec": 0,
        "topic_type_minima": {topic["type"]: 1},
        "practice_target": resolved_target,
        "capability_snapshot": copy.deepcopy(source_plan.get("capability_snapshot", {})),
        "budget_snapshot": {
            "version": "focused_v1",
            "duration_sec": minutes * 60,
            "opening_sec": 0,
            "closing_sec": 30,
            "flexible_sec": 0,
            "topics": {topic["id"]: minutes * 60 - 30},
        },
    }
