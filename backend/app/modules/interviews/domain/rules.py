"""The model proposes evidence; these pure rules decide completion and scores."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

LABELS = {
    "knowledge": "专业能力",
    "experience": "项目与经验",
    "logic": "逻辑与结构",
    "communication": "沟通表达",
    "motivation": "岗位匹配",
}
WEIGHTS = {
    "general": {
        "knowledge": 25,
        "experience": 25,
        "logic": 20,
        "communication": 15,
        "motivation": 15,
    },
    "professional": {
        "knowledge": 40,
        "experience": 25,
        "logic": 20,
        "communication": 10,
        "motivation": 5,
    },
    "hr": {"experience": 15, "logic": 25, "communication": 25, "motivation": 35},
}
LIMITS = {
    "project_deep_dive": 4,
    "scenario": 3,
    "knowledge": 2,
    "behavioral": 2,
    "motivation": 2,
    "career": 2,
}
LEGACY_STRUCTURES = {
    "general": {
        15: {"project_deep_dive": 1, "knowledge": 1, "behavioral": 1},
        30: {"project_deep_dive": 2, "knowledge": 2, "behavioral": 1},
        45: {"project_deep_dive": 2, "knowledge": 3, "behavioral": 2},
    },
    "professional": {
        15: {"knowledge": 2, "scenario": 1},
        30: {"knowledge": 3, "scenario": 1},
        45: {"knowledge": 4, "scenario": 2},
    },
    "hr": {
        15: {"motivation": 1, "behavioral": 1, "career": 1},
        30: {"motivation": 1, "behavioral": 2, "career": 1},
        45: {"motivation": 1, "behavioral": 3, "career": 1},
    },
}
STRUCTURES = {
    "general": {
        15: {"project_deep_dive": 1, "knowledge": 1, "scenario": 1, "behavioral": 1},
        30: {"project_deep_dive": 2, "knowledge": 2, "scenario": 1, "behavioral": 1},
        45: {"project_deep_dive": 2, "knowledge": 3, "scenario": 1, "behavioral": 2},
    },
    "professional": {
        15: {"project_deep_dive": 1, "knowledge": 2, "scenario": 1},
        30: {"project_deep_dive": 1, "knowledge": 3, "scenario": 1},
        45: {"project_deep_dive": 1, "knowledge": 4, "scenario": 2},
    },
    "hr": LEGACY_STRUCTURES["hr"],
}
SCENARIOS = {
    "前端": (
        "页面正常打开，但提交表单后没有反馈，你会先查哪里？",
        "页面在电脑上正常，手机上按钮点不到，你会先查哪里？",
    ),
    "后端": (
        "接口在本地正常，换到测试环境后开始间歇报错，你会先查哪里？",
        "最近一次修改后，接口只在部分输入下报错，你会怎样缩小排查范围？",
    ),
    "agent": (
        "同一任务有时能完成，有时停在工具调用这一步，你会先查哪里？",
        "工具接口返回成功，Agent 却把任务判为失败，你会先查哪里？",
    ),
    "算法": (
        "训练集表现正常，但验证集效果明显变差，你会先查哪里？",
        "模型整体准确率不错，但某一类样本错误很多，你会先查哪里？",
    ),
    "具身": (
        "机器人在仿真里能避障，实机偶尔撞到障碍物，你会先查哪里？",
        "机器人在静止时定位正常，运动时开始漂移，你会先查哪里？",
    ),
}
GOALS = {
    "knowledge": "解释岗位知识、推理和适用边界",
    "experience": "辨认个人贡献、方法选择、验证与真实结果",
    "logic": "判断结论、依据、取舍是否连贯且切题",
    "communication": "判断表述是否清晰、必要背景和术语是否解释到位",
    "motivation": "理解目标岗位、兴趣与经历联系及学习规划",
}


def build_plan(
    kind: str, duration: int, persona: str, title: str, skills: list[str]
) -> dict[str, Any]:
    """Valid baseline used by the explicit development mock and as planner schema."""
    dimensions = list(WEIGHTS[kind])
    minimums = {d: 1 for d in dimensions}
    minimums.update(logic=2, communication=2)
    if kind == "professional" or (kind == "general" and duration >= 30):
        minimums["knowledge"] = 2
    counts = STRUCTURES[kind][duration]
    points = [
        {
            "id": f"{d}_core",
            "dimension": d,
            "required": True,
            "goal": GOALS[d],
            "evidence_requirement": "候选人对相关问题提供明确且足以判断的原话；明确错误也能支持有限判断",
        }
        for d in dimensions
    ]
    topics: list[dict[str, Any]] = []
    skill_names = skills or ["岗位核心知识", "方法选择", "验证与问题分析", "适用边界"]
    for topic_type, count in counts.items():
        for index in range(count):
            target = ["logic", "communication"]
            if topic_type == "project_deep_dive":
                target.insert(0, "experience")
                question = (
                    "你刚才介绍的那段项目、课程或研究经历，主要解决什么问题？"
                    if index == 0
                    else "这段经历中，你负责的一个具体模块是做什么的？"
                )
                probes = [
                    ("确认个人职责", "这段经历中，哪部分是你独立完成的？"),
                    ("了解实现细节", "你负责的这部分是怎样实现的？"),
                    ("了解方案选择", "当时还考虑过哪种方案？"),
                    ("确认验证方法", "你做过哪一个具体测试来确认结果？"),
                    ("了解实际困难", "实现过程中，你遇到的一个具体困难是什么？"),
                ]
            elif topic_type == "knowledge":
                target.insert(0, "knowledge")
                skill = skill_names[index % len(skill_names)]
                question = [
                    f"你怎么理解{skill}的核心原理？",
                    f"使用{skill}时，你会怎样检查结果是否可靠？",
                    f"使用{skill}时，你最先关注的一个限制是什么？",
                    f"学习{skill}时，哪一个常见误区需要注意？",
                ][index // len(skill_names)]
                probes = [
                    ("确认基本理解", "能用一个简单例子说明刚才的原理吗？"),
                    ("了解适用条件", "刚才这个方法在什么情况下不适用？"),
                    ("验证推理依据", "你会怎样验证刚才的判断？"),
                ]
            elif topic_type == "scenario":
                target = ["experience", "knowledge", "logic", "communication", "motivation"]
                question = next(
                    (questions for role, questions in SCENARIOS.items() if role in title.casefold()),
                    (
                        "同一功能在本地正常，换到另一台设备后出现错误，你会先查哪里？",
                        "最近一次修改后，原来通过的测试开始失败，你会先查哪里？",
                    ),
                )[index]
                probes = [
                    ("确认定位依据", "你刚才选择先查这里，依据是什么？"),
                    ("确认验证步骤", "找到可疑原因后，你会做什么测试？"),
                    ("联系个人实践", "你自己的实践中，有过类似的问题吗？"),
                    ("了解岗位兴趣", "这个岗位里，哪类技术问题最吸引你？"),
                ]
            elif topic_type == "behavioral":
                target = (
                    ["experience", "logic", "communication", "motivation"]
                    if kind == "hr"
                    else ["logic", "communication", "motivation"]
                )
                question = [
                    "请讲一次合作中出现分歧的具体经历。",
                    "请讲一次任务遇到阻碍的具体经历。",
                    "请讲一次你主动学习新方法来完成任务的经历。",
                ][index]
                probes = [
                    ("确认个人行动", "当时你具体做了什么？"),
                    ("确认实际结果", "你采取行动后，事情有了什么变化？"),
                    ("理解岗位联系", "这段经历与你选择这个岗位有什么联系？"),
                ]
            elif topic_type == "motivation":
                target = ["motivation", "logic", "communication"]
                question = f"你为什么选择{title}这个方向？"
                probes = [
                    ("了解岗位认识", "你了解到这个岗位的日常工作有哪些？"),
                    ("联系已有经历", "哪段学习或实践经历让你对这个方向产生兴趣？"),
                    ("理解选择依据", "选择这个方向时，你最看重什么？"),
                ]
            else:
                target = ["motivation", "logic", "communication"]
                question = "为了准备这个岗位，你接下来最想补哪项能力？"
                probes = [
                    ("了解具体计划", "你准备通过什么具体行动提高这项能力？"),
                    ("了解进展标准", "你会用什么标准判断自己有了进步？"),
                    ("了解调整思路", "如果进展不符合预期，你会怎样调整计划？"),
                ]
            target = [d for d in target if d in dimensions]
            depth = (
                topic_type
                == {"general": "project_deep_dive", "professional": "scenario", "hr": "behavioral"}[
                    kind
                ]
                and index == 0
            )
            modifier = {"gentle": -1, "standard": 0, "pressure": 1}[persona]
            topics.append(
                {
                    "id": f"t{len(topics) + 1}",
                    "phase": "topics",
                    "type": topic_type,
                    "source": "generated",
                    "target_dimensions": target,
                    "assessment_point_ids": [f"{d}_core" for d in target],
                    "seed_question": question,
                    "probe_points": [
                        {"id": f"p{i + 1}", "goal": goal, "fallback_question": fallback}
                        for i, (goal, fallback) in enumerate(probes)
                    ],
                    "depth_required": depth,
                    "max_follow_ups": LIMITS[topic_type] + modifier,
                    "time_budget_sec": 0,
                    "priority": "must",
                }
            )
    opening = 60
    closing = min(180, duration * 6)
    flexible = duration * 6
    each = (duration * 60 - opening - closing - flexible) // len(topics)
    for topic in topics:
        topic["time_budget_sec"] = each
    return {
        "flow_version": "natural_v2",
        "assessment_plan": {
            "version": "plan_v2",
            "rubric_version": "rubric_v2",
            "required_dimensions": dimensions,
            "min_evidence_topics": minimums,
            "points": points,
        },
        "topics": topics,
        "extra_topic_budget": {15: 1, 30: 2, 45: 3}[duration],
        "opening_sec": opening,
        "closing_sec": closing,
        "flexible_sec": flexible,
        "interview_type": kind,
        "duration_min": duration,
        "topic_type_minima": counts,
    }


def validate_plan(plan: dict[str, Any], kind: str, duration: int, persona: str) -> None:
    from app.modules.interviews.domain.capabilities import validate_budget_snapshot

    validate_budget_snapshot(plan, duration)
    assessment = plan.get("assessment_plan", {})
    dimensions = assessment.get("required_dimensions", [])
    if set(dimensions) != set(WEIGHTS[kind]):
        raise ValueError("考察清单缺少适用维度")
    points = assessment.get("points", [])
    ids = [p.get("id") for p in points]
    if len(ids) != len(set(ids)) or not ids:
        raise ValueError("考察点 ID 无效或重复")
    for d in dimensions:
        if not any(p.get("dimension") == d and p.get("required") is True for p in points):
            raise ValueError(f"{LABELS[d]}缺少核心考察点")
    topics = plan.get("topics", [])
    topic_ids = [t.get("id") for t in topics]
    if len(topic_ids) != len(set(topic_ids)) or not topics:
        raise ValueError("话题 ID 无效或重复")
    natural = plan.get("flow_version", "legacy_v1") == "natural_v2"
    counts = (STRUCTURES if natural else LEGACY_STRUCTURES)[kind][duration]
    if len(topics) > sum(counts.values()) + {15: 1, 30: 2, 45: 3}[duration]:
        raise ValueError("大纲安排了过多话题")
    for ttype, minimum in counts.items():
        if sum(t.get("type") == ttype for t in topics) < minimum:
            raise ValueError(f"{ttype}独立话题不足")
    expected_min = build_plan(kind, duration, persona, "", [])["assessment_plan"][
        "min_evidence_topics"
    ]
    for dimension, minimum in expected_min.items():
        if assessment.get("min_evidence_topics", {}).get(dimension, 0) < minimum:
            raise ValueError("独立证据话题要求不足")
        if (
            sum(dimension in t.get("target_dimensions", []) for t in topics)
            < assessment["min_evidence_topics"][dimension]
        ):
            raise ValueError("独立证据话题要求不可达")
    mapped: set[str] = set()
    for topic in topics:
        if topic.get("type") not in LIMITS:
            raise ValueError("话题类型无效")
        target = topic.get("target_dimensions", [])
        if not target or not set(target) <= set(dimensions):
            raise ValueError("话题评分维度无效")
        for point_id in topic.get("assessment_point_ids", []):
            if point_id not in ids:
                raise ValueError("话题映射未知考察点")
            point = next(p for p in points if p["id"] == point_id)
            if point["dimension"] not in target:
                raise ValueError("考察点与话题维度不匹配")
            mapped.add(point_id)
        question = topic.get("seed_question", "")
        if not isinstance(question, str) or not 1 <= len(question) <= 120:
            raise ValueError("问题须为 1~120 字")
        max_limit = LIMITS[topic["type"]] + {"gentle": -1, "standard": 0, "pressure": 1}[persona]
        if not 1 <= topic.get("max_follow_ups", 0) <= max_limit:
            raise ValueError("话题追问上限不合规")
        if not 15 <= topic.get("time_budget_sec", 0) <= duration * 60:
            raise ValueError("话题时间预算不合规")
        if topic.get("depth_point_ids") and not set(topic["depth_point_ids"]) <= set(
            topic["assessment_point_ids"]
        ):
            raise ValueError("深挖点不属于当前话题")
        if not topic.get("probe_points"):
            raise ValueError("缺少追问方向")
        if natural:
            probe_ids = [probe.get("id") for probe in topic["probe_points"]]
            if len(probe_ids) != len(set(probe_ids)):
                raise ValueError("追问方向 ID 不能重复")
            fallback_questions = []
            for probe in topic["probe_points"]:
                fallback = probe.get("fallback_question", "")
                if (
                    not isinstance(fallback, str)
                    or not 1 <= len(fallback.strip()) <= 60
                    or len(re.findall(r"[？?]", fallback)) > 1
                    or fallback == probe.get("goal")
                ):
                    raise ValueError("备用追问须为独立的 1~60 字单问题")
                fallback_questions.append(fallback.strip())
            if len(fallback_questions) != len(set(fallback_questions)):
                raise ValueError("备用追问不能重复")
    if any(p["id"] not in mapped for p in points if p.get("required")):
        raise ValueError("核心点没有主话题负责")
    depth_type = {"general": "project_deep_dive", "professional": "scenario", "hr": "behavioral"}[
        kind
    ]
    if not any(t.get("depth_required") and t.get("type") == depth_type for t in topics):
        raise ValueError("缺少必要深挖链")
    if natural and kind != "hr":
        types = [topic["type"] for topic in topics]
        if types[0] != "project_deep_dive" or types.index("knowledge") > types.index("scenario"):
            raise ValueError("技术面须从项目经历开始，再进入岗位知识和场景")
    if (
        sum(t["time_budget_sec"] for t in topics)
        + plan.get("opening_sec", 60)
        + plan.get("closing_sec", min(180, duration * 6))
        + plan.get("flexible_sec", 0)
        > duration * 60
    ):
        raise ValueError("时间预算超过计划时长")
    if not 0 <= plan.get("extra_topic_budget", 0) <= {15: 1, 30: 2, 45: 3}[duration]:
        raise ValueError("补问预算无效")
    plan["interview_type"] = kind
    plan["duration_min"] = duration
    plan["topic_type_minima"] = counts


def new_progress(plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "points": {
            p["id"]: {"status": "not_asked", "evidence": [], "outcome": None}
            for p in plan["assessment_plan"]["points"]
        },
        "topics": {
            t["id"]: {
                "asked": False,
                "assessable": False,
                "follow_up_count": 0,
                "depth_satisfied": False,
                "outcome": None,
                "started_elapsed_ms": None,
            }
            for t in plan["topics"]
        },
        "extra_used": 0,
        "no_progress_count": 0,
        "difficulty_adjusted": False,
        "returned_topics": [],
    }


def mark_asked(progress: dict[str, Any], plan: dict[str, Any], topic_id: str) -> None:
    topic = next(t for t in plan["topics"] if t["id"] == topic_id)
    progress["topics"][topic_id]["asked"] = True
    for pid in topic["assessment_point_ids"]:
        if progress["points"][pid]["status"] == "not_asked":
            progress["points"][pid]["status"] = "pending"


def record_assessments(
    progress: dict[str, Any],
    plan: dict[str, Any],
    topic_id: str,
    turn_id: str,
    answer: str,
    assessments: list[dict[str, Any]],
    *,
    is_follow_up: bool = False,
    outcome: str = "answered",
    revision: int = 1,
) -> list[dict[str, Any]]:
    topic = next(t for t in plan["topics"] if t["id"] == topic_id)
    mark_asked(progress, plan, topic_id)
    current = progress["topics"][topic_id]
    current["outcome"] = outcome
    valid = []
    valid_point_ids: set[str] = set()
    for entry in assessments:
        quote = entry.get("quote")
        pid = entry.get("point_id")
        reason = entry.get("reason")
        if (
            pid not in topic["assessment_point_ids"]
            or not isinstance(quote, str)
            or not quote.strip()
            or quote not in answer
            or not isinstance(reason, str)
            or not reason.strip()
            or entry.get("evidence_status") != "sufficient"
        ):
            continue
        reference: dict[str, Any] = {
            "turn_id": turn_id,
            "topic_id": topic_id,
            "quote": quote,
            "reason": reason,
        }
        evidence_revision = entry.get("revision")
        if isinstance(evidence_revision, int) and not isinstance(evidence_revision, bool) and evidence_revision >= 1:
            reference["revision"] = evidence_revision
        elif plan.get("evidence_version") == "revisions_v1" or plan.get("strategy_version") == "technical_v3":
            reference["revision"] = revision
        if (
            entry.get("score") is not None
            and isinstance(entry["score"], (int, float))
            and not isinstance(entry["score"], bool)
            and 0 <= entry["score"] <= 100
        ):
            reference["score"] = float(entry["score"])
        point = progress["points"][pid]
        point["status"] = "sufficient"
        point["outcome"] = "answered"
        if reference not in point["evidence"]:
            point["evidence"].append(reference)
        valid.append(reference)
        valid_point_ids.add(str(pid))
    if valid:
        current["assessable"] = True
        depth_dimensions = {
            "general": {"experience"},
            "professional": {"experience", "knowledge"},
            "hr": {"experience"},
        }[plan["interview_type"]]
        depth_point_ids = set(
            topic.get("depth_point_ids")
            or [
                p["id"]
                for p in plan["assessment_plan"]["points"]
                if p["id"] in topic["assessment_point_ids"] and p["dimension"] in depth_dimensions
            ]
        )
        if is_follow_up and valid_point_ids & depth_point_ids:
            current["depth_satisfied"] = True
    for pid in topic["assessment_point_ids"]:
        point = progress["points"][pid]
        if point["status"] != "sufficient":
            point["status"] = (
                "insufficient"
                if outcome in ("skipped", "off_topic", "technical_missing")
                else "pending"
            )
            point["outcome"] = outcome
    return valid


def completion_check(plan: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any]:
    if plan.get("session_kind") == "focused_practice":
        states = [progress["topics"].get(topic["id"], {}) for topic in plan["topics"]]
        answered = any(state.get("answered_count", 0) >= 1 for state in states)
        complete = answered and not any(state.get("clarification_pending", False) for state in states)
        sufficient = sum(point.get("status") == "sufficient" for point in progress["points"].values())
        assessed_topics = sum(bool(state.get("assessable")) for state in states)
        return {
            "complete": complete,
            "required_point_count": sum(bool(point.get("required")) for point in plan["assessment_plan"]["points"]),
            "sufficient_point_count": sufficient,
            "ratio": 1.0 if complete else 0.0,
            "assessable_topic_count": assessed_topics,
            "assessable_topic_counts_by_type": {plan["topics"][0]["type"]: assessed_topics} if plan["topics"] else {},
            "min_topic_count": 1,
            "required_depth_satisfied": complete,
            "unresolved": [] if complete else [{"dimension": "practice", "reason": "clarification_pending" if answered else "insufficient_evidence"}],
            "evidence_topic_counts": {
                dimension: len({
                    ref["topic_id"]
                    for point in plan["assessment_plan"]["points"] if point["dimension"] == dimension
                    for ref in progress["points"].get(point["id"], {}).get("evidence", [])
                })
                for dimension in plan["assessment_plan"]["required_dimensions"]
            },
        }
    assessment = plan["assessment_plan"]
    required = [p for p in assessment["points"] if p.get("required")]
    sufficient = [
        p for p in required if progress["points"].get(p["id"], {}).get("status") == "sufficient"
    ]
    gaps: list[dict[str, Any]] = []
    for point in required:
        status = progress["points"].get(point["id"], {}).get("status", "not_asked")
        if status != "sufficient":
            gaps.append(
                {
                    "dimension": point["dimension"],
                    "point_id": point["id"],
                    "reason": "not_asked" if status == "not_asked" else "insufficient_evidence",
                }
            )
    by_evidence_topic: dict[str, dict[str, Any]] = {}
    aliases = {t["id"]: t.get("replacement_of", t["id"]) for t in plan["topics"]}
    for topic in plan["topics"]:
        if progress["topics"].get(topic["id"], {}).get("assessable"):
            by_evidence_topic.setdefault(aliases[topic["id"]], topic)
    assessable = list(by_evidence_topic.values())
    by_type: dict[str, int] = defaultdict(int)
    for topic in assessable:
        by_type[topic["type"]] += 1
    minima = plan["topic_type_minima"]
    for topic_type, count in minima.items():
        if by_type[topic_type] < count:
            gaps.append(
                {
                    "dimension": topic_type,
                    "reason": "topic_type_missing",
                    "required": count,
                    "actual": by_type[topic_type],
                }
            )
    evidence_topics: dict[str, set[str]] = {d: set() for d in assessment["required_dimensions"]}
    for point in required:
        for ref in progress["points"][point["id"]].get("evidence", []):
            evidence_topics[point["dimension"]].add(aliases.get(ref["topic_id"], ref["topic_id"]))
    for dimension, count in assessment["min_evidence_topics"].items():
        if len(evidence_topics[dimension]) < count:
            gaps.append(
                {
                    "dimension": dimension,
                    "reason": "evidence_topics_missing",
                    "required": count,
                    "actual": len(evidence_topics[dimension]),
                }
            )
    depth = all(
        any(
            progress["topics"].get(candidate["id"], {}).get("depth_satisfied")
            for candidate in plan["topics"]
            if aliases[candidate["id"]] == topic["id"]
        )
        for topic in plan["topics"]
        if topic.get("depth_required") and not topic.get("replacement_of")
    )
    if not depth:
        gaps.append({"dimension": "experience", "reason": "depth_missing"})
    return {
        "complete": not gaps,
        "required_point_count": len(required),
        "sufficient_point_count": len(sufficient),
        "ratio": len(sufficient) / len(required) if required else 0,
        "assessable_topic_count": len(assessable),
        "assessable_topic_counts_by_type": dict(by_type),
        "min_topic_count": sum(minima.values()),
        "required_depth_satisfied": depth,
        "unresolved": gaps,
        "evidence_topic_counts": {d: len(ids) for d, ids in evidence_topics.items()},
    }


def report_scope(check: dict[str, Any], assessed: list[bool]) -> str:
    if check["complete"] and all(assessed) and assessed:
        return "full"
    return "partial" if check["sufficient_point_count"] > 0 else "brief"


def aggregate_dimensions(plan: dict[str, Any], progress: dict[str, Any]) -> list[dict[str, Any]]:
    check = completion_check(plan, progress)
    aliases = {t["id"]: t.get("replacement_of", t["id"]) for t in plan["topics"]}
    dimensions = []
    for dimension, weight in WEIGHTS[plan["interview_type"]].items():
        if plan.get("session_kind") == "focused_practice" and dimension not in plan["assessment_plan"]["required_dimensions"]:
            continue
        points = [
            p
            for p in plan["assessment_plan"]["points"]
            if p["dimension"] == dimension and p.get("required")
        ]
        references = [e for p in points for e in progress["points"][p["id"]]["evidence"]]
        scores: list[float] = []
        for point in points:
            by_topic: dict[str, list[float]] = defaultdict(list)
            for entry in progress["points"][point["id"]]["evidence"]:
                if "score" in entry:
                    by_topic[aliases.get(entry["topic_id"], entry["topic_id"])].append(
                        entry["score"]
                    )
            if by_topic:
                scores.append(sum(sum(s) / len(s) for s in by_topic.values()) / len(by_topic))
        assessed = (
            len(scores) == len(points)
            and check["evidence_topic_counts"].get(dimension, 0)
            >= plan["assessment_plan"]["min_evidence_topics"][dimension]
        )
        asked = any(progress["points"][p["id"]]["status"] != "not_asked" for p in points)
        status = "assessed" if assessed else "insufficient_evidence" if asked else "not_assessed"
        dimensions.append(
            {
                "key": dimension,
                "label": LABELS[dimension],
                "weight": weight,
                "assessment_status": status,
                "score": round(sum(scores) / len(scores), 1) if assessed else None,
                "comment": references[0]["reason"]
                if assessed
                else "本场尚未取得足够的独立证据。"
                if asked
                else "本场未考察。",
                "evidence": references if assessed else [],
            }
        )
    return dimensions


def grade_score(dimensions: list[dict[str, Any]], scope: str) -> tuple[int | None, str | None]:
    if scope != "full" or any(d["score"] is None for d in dimensions):
        return None, None
    score = int(sum(d["score"] * d["weight"] / 100 for d in dimensions) + 0.5)
    grade = "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 60 else "D"
    return score, grade
