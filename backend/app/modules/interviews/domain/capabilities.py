"""Versioned technical plans: deterministic choices, fixed sources, conservative observations."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.modules.interviews.domain.depth import (
    DEPTHS,
    DIFFICULTY_CEILING,
    enabled_for,
    question_depth,
)
from app.modules.interviews.domain.depth_calibration import load_depth_calibration

STRATEGY_VERSION = "technical_v3"
CONTENT_VERSION = "technical_cards_2026_11_17"
CONTENT_ROOT = Path(__file__).resolve().parent.parent / "content"
_builtin_card_loader: Callable[[], list[dict[str, Any]]] | None = None


def register_builtin_card_loader(loader: Callable[[], list[dict[str, Any]]]) -> None:
    global _builtin_card_loader
    _builtin_card_loader = loader


def builtin_cards() -> list[dict[str, Any]]:
    if _builtin_card_loader is None:
        raise RuntimeError("Built-in card loader was not configured by the application")
    return copy.deepcopy(_builtin_card_loader())


# Minutes from the approved plan; flexible time is carved out of these blocks.
BUDGETS = {
    "professional": {
        15: (1, 5, 4, 3, 0, 2),
        30: (2, 10, 7, 8, 0, 3),
        45: (2, 15, 10, 15, 0, 3),
    },
    "general": {
        15: (1, 5, 3, 2, 2, 2),
        30: (2, 9, 5, 7, 4, 3),
        45: (2, 13, 8, 12, 7, 3),
    },
}
CAPABILITIES = {
    "language": (
        "语言与运行机制",
        ["python", "java", "go", "javascript", "typescript", "语言", "内存", "异常"],
        ["knowledge"],
    ),
    "data_access": (
        "数据访问与一致性",
        ["sql", "mysql", "postgresql", "数据库", "事务", "索引", "redis", "缓存", "一致性"],
        ["knowledge", "experience"],
    ),
    "concurrency": (
        "并发与异步",
        ["并发", "异步", "线程", "协程", "锁", "async", "asyncio", "队列"],
        ["knowledge", "logic"],
    ),
    "api_design": (
        "接口与协议设计",
        ["接口", "api", "http", "协议", "幂等", "鉴权"],
        ["knowledge", "logic"],
    ),
    "debugging": (
        "故障定位与恢复",
        ["排障", "排查", "故障", "调试", "日志", "监控", "恢复", "异常"],
        ["experience", "logic"],
    ),
    "validation": (
        "验证方法与边界",
        ["测试", "验证", "评估", "评测", "质量", "边界", "可靠"],
        ["knowledge", "logic"],
    ),
    "collaboration": (
        "技术协作与需求理解",
        ["沟通", "协作", "需求", "团队", "澄清"],
        ["communication", "motivation"],
    ),
    "tool_use": (
        "工具调用与契约",
        ["工具", "tool", "function calling", "mcp", "agent", "智能体"],
        ["knowledge", "experience"],
    ),
    "context_state": (
        "状态与上下文",
        ["上下文", "状态", "记忆", "检索", "rag", "知识库", "checkpoint", "langgraph"],
        ["knowledge", "logic"],
    ),
}


def _content(name: str) -> list[dict[str, Any]]:
    return json.loads((CONTENT_ROOT / name).read_text(encoding="utf-8"))


def _matches(text: str, keyword: str) -> bool:
    if keyword.isascii():
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", text, re.I))
    return keyword in text


def _role(snapshot: dict[str, Any], jd_sources: list[dict[str, Any]]) -> str:
    position = snapshot.get("position") or {}
    for category in (snapshot.get("category"), position.get("category")):
        category = str(category or "").strip().casefold()
        if category and category not in ("其他", "other"):
            return {
                "agent": "agent",
                "智能体": "agent",
                "后端": "backend",
                "backend": "backend",
            }.get(category, "general")
    fields = [snapshot.get("title", ""), snapshot.get("jd_text", ""), snapshot.get("skills", [])]
    fields.extend(position.get(key, "") for key in ("name", "description", "default_jd", "skills"))
    fields.append((snapshot.get("job_parsed") or {}).get("skills", []))
    fields.extend(source.get("text", "") for source in jd_sources)
    text = " ".join(str(value) for value in fields).casefold()
    if any(
        _matches(text, keyword)
        for keyword in (
            "agent",
            "智能体",
            "rag",
            "mcp",
            "工具调用",
            "function calling",
            "上下文工程",
            "context engineering",
            "知识库",
            "检索增强生成",
        )
    ):
        return "agent"
    title = str(snapshot.get("title", "")).casefold()
    return "backend" if "后端" in title or "backend" in title else "general"


def _explicit_importance(text: str) -> str | None:
    if re.search(r"加分|优先|更佳|bonus|preferred|nice.to.have", text, re.I):
        return "preferred"
    if re.search(r"必须|要求|熟悉|掌握|熟练|具备|需要|必备|required|must", text, re.I):
        return "required"
    return None


def _requirement_clauses(statement: str) -> list[str]:
    clauses = []
    start = 0
    boundaries = list(re.finditer(r"[，,]", statement))
    for index, boundary in enumerate(boundaries):
        end = boundaries[index + 1].start() if index + 1 < len(boundaries) else len(statement)
        following = statement[boundary.end() : end].strip()
        if (
            _explicit_importance(statement[start : boundary.start()])
            and _explicit_importance(following)
            and not re.match(r"并|且|及|或|同时|例如|比如", following)
            and any(
                _matches(following.casefold(), keyword)
                for _, keywords, _ in CAPABILITIES.values()
                for keyword in keywords
            )
        ):
            clauses.append(statement[start : boundary.start()].strip())
            start = boundary.end()
    clauses.append(statement[start:].strip())
    return clauses


def _jd_requirements(jd_sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Selection importance applies once to its group, not to every matching capability."""
    section = "unclassified"
    sections = {
        "preferred": r"加分项|加分条件|优先条件|优先项|bonus|preferred qualifications|nice.to.have",
        "required": r"任职要求|岗位要求|必备条件|基本要求|required qualifications|requirements",
        "unclassified": r"岗位职责|工作职责|工作内容|职责|responsibilities",
    }
    requirements = []
    for source in jd_sources:
        for index, statement in enumerate(re.split(r"[。；;\n]", source.get("text", ""))):
            statement = re.sub(r"^\s*(?:#{1,6}\s*|[-*•]\s*|\d+[.、)）]\s*)", "", statement).strip()
            if not statement:
                continue
            for importance, headings in sections.items():
                heading = re.match(rf"^(?:{headings})(?:\s*[:：]\s*|\s*$)", statement, re.I)
                if heading:
                    section = importance
                    statement = statement[heading.end() :].strip()
                    break
            if not statement:
                continue
            alternative = bool(
                re.search(
                    r"至少\s*[一1](?:项|种|个)|任[一意](?:项|种)|任选其一|其中之一|at least one|one of",
                    statement,
                    re.I,
                )
            )
            clauses = [statement] if alternative else _requirement_clauses(statement)
            for clause in clauses:
                importance = _explicit_importance(clause) or section
                if section == "preferred":
                    importance = "preferred"
                requirement: dict[str, Any] = {
                    "source_id": source["id"],
                    "quote": clause[:1000],
                    "importance": importance,
                }
                if alternative:
                    requirement.update(
                        importance="unclassified" if importance == "required" else importance,
                        requirement_group=f"{source['id']}:group:{index}",
                        selection={"mode": "any", "min_count": 1, "importance": importance},
                    )
                requirements.append(requirement)
    return requirements


def _capability_matches(key: str, text: str, keywords: list[str]) -> bool:
    if key == "collaboration":
        text = re.sub(
            r"(?:多(?:个)?\s*|multi[-\s]*)?(?:agents?|智能体)\s*(?:之间|间)?\s*(?:的)?\s*"
            r"(?:团队\s*)?(?:协作|协同|合作|通信|沟通)",
            "",
            text,
            flags=re.I,
        )
    return any(_matches(text.casefold(), keyword) for keyword in keywords)


def build_capability_snapshot(
    snapshot: dict[str, Any], judge_config: dict[str, Any] | None = None
) -> dict[str, Any]:
    """A JD requirement is job evidence, never proof of candidate experience."""
    catalog = snapshot.get("source_catalog", [])
    jd_sources = [source for source in catalog if source.get("kind") == "jd"]
    if not jd_sources and snapshot.get("jd_text"):
        jd_sources = [
            {"id": f"jd:{index}", "kind": "jd", "text": line.strip()}
            for index, line in enumerate(str(snapshot["jd_text"]).splitlines())
            if line.strip()
        ]
    role = _role(snapshot, jd_sources)
    agent_role = role == "agent"
    defaults = ["language", "data_access", "concurrency", "api_design", "debugging", "validation"]
    if agent_role:
        defaults = [
            "language",
            "tool_use",
            "context_state",
            "debugging",
            "validation",
            "api_design",
        ]
    jd_requirements = _jd_requirements(jd_sources)
    capabilities = []
    for key, (label, keywords, dimensions) in CAPABILITIES.items():
        requirements = [
            copy.deepcopy(item)
            for item in jd_requirements
            if _capability_matches(key, item["quote"], keywords)
        ]
        refs = [{"source_id": item["source_id"], "quote": item["quote"]} for item in requirements]
        levels = [item["importance"] for item in requirements]
        if not refs and key not in defaults:
            continue
        importance = next(
            (level for level in ("required", "unclassified", "preferred") if level in levels),
            "unclassified",
        )
        capabilities.append(
            {
                "id": key,
                "name": label,
                "dimensions": dimensions,
                "keywords": keywords,
                "importance": importance,
                "source_refs": refs[:8],
                "requirements": requirements[:8],
                "source_kind": "jd" if refs else "template_default",
                "priority": {"required": 3, "unclassified": 2, "preferred": 1}[importance],
                "recruitment_stage": snapshot.get("recruitment_stage", "campus"),
                "content_version": CONTENT_VERSION,
                "topic_ids": [],
            }
        )
    capabilities.sort(
        key=lambda item: (
            -item["priority"],
            not bool(item["source_refs"]),
            list(CAPABILITIES).index(item["id"]),
        )
    )
    capabilities = capabilities[:8]
    cards = builtin_cards()
    selected_ids = {item["id"] for item in capabilities}
    cards = [
        card
        for card in cards
        if card["role"] == ("agent" if agent_role else "backend")
        and set(card["capability_ids"]) & selected_ids
    ]
    cards = cards if role != "general" else []
    calibration = load_depth_calibration(
        CONTENT_VERSION, role, snapshot.get("recruitment_stage", "campus"), cards, judge_config
    )
    if calibration.get("automatic_depth_enabled"):
        for card in cards:
            if calibration.get("reviewed_card_versions", {}).get(card["id"]) == card["version"]:
                card.update(
                    review_status="human_reviewed",
                    reviewed_by=calibration["reviewer"],
                    reviewed_at=calibration["reviewed_at"],
                )
    return {
        "strategy_version": STRATEGY_VERSION,
        "content_version": CONTENT_VERSION,
        "role": role,
        "capabilities": capabilities,
        "knowledge_cards": cards,
        "calibration": calibration,
    }


def _allocate(total: int, topics: list[dict[str, Any]]) -> None:
    each, remainder = divmod(total, len(topics))
    for index, topic in enumerate(topics):
        topic["time_budget_sec"] = each + (index < remainder)


def enrich_plan(plan: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    """Freeze the same budget and content in planner, runtime, and report context."""
    plan = copy.deepcopy(plan)
    if snapshot.get("strategy_version") != STRATEGY_VERSION:
        return plan
    capabilities = copy.deepcopy(
        snapshot.get("capability_snapshot") or build_capability_snapshot(snapshot)
    )
    kind = snapshot.get("type", plan.get("interview_type", "general"))
    duration = snapshot.get("duration_min", plan.get("duration_min", 30))
    if duration not in (15, 30, 45):
        return plan
    plan.update(strategy_version=STRATEGY_VERSION, capability_snapshot=capabilities)
    plan["assessment_plan"]["version"] = "plan_v3"
    topics = plan["topics"]
    if kind in BUDGETS:
        opening, project, knowledge, scenario, collaboration, closing = BUDGETS[kind][duration]
        blocks = dict(
            project_deep_dive=project * 60,
            knowledge=knowledge * 60,
            scenario=scenario * 60,
            behavioral=collaboration * 60,
        )
        allocations = {key: seconds - seconds // 10 for key, seconds in blocks.items()}
        flexible = sum(seconds // 10 for seconds in blocks.values())
        for topic_type, total in allocations.items():
            matching = [topic for topic in topics if topic["type"] == topic_type]
            if matching:
                _allocate(total, matching)
            elif total:
                raise ValueError(f"预算中的 {topic_type} 缺少对应话题")
        other = [topic for topic in topics if topic["type"] not in blocks]
        if other:
            raise ValueError("技术计划包含没有分配预算的话题类型")
        plan.update(opening_sec=opening * 60, closing_sec=closing * 60, flexible_sec=flexible)
    else:
        # HR retains its existing distribution, including integer-rounding remainder.
        plan["flexible_sec"] += (
            duration * 60
            - sum(topic["time_budget_sec"] for topic in topics)
            - plan["opening_sec"]
            - plan["closing_sec"]
            - plan["flexible_sec"]
        )
    difficulty = snapshot.get("difficulty", "junior")
    core_count = 3 if duration == 15 else min(5, len(capabilities["capabilities"]))
    core_ids = [
        item["id"] for item in capabilities["capabilities"] if item["id"] != "collaboration"
    ][:core_count]
    plan["core_capability_ids"] = core_ids
    for index, topic in enumerate(topics):
        topic.pop("task", None)
        text = " ".join(
            [
                topic.get("seed_question", ""),
                topic.get("question_goal", ""),
                *topic.get("evaluation_focus", []),
            ]
        ).casefold()
        matching = [
            item
            for item in capabilities["capabilities"]
            if any(_matches(text, word) for word in item["keywords"])
        ]
        if topic["type"] == "behavioral":
            ids = ["collaboration"]
        elif matching:
            ids = [item["id"] for item in matching[:3]]
        elif topic["type"] == "scenario":
            ids = ["debugging", "validation"]
        elif topic["type"] == "project_deep_dive":
            ids = core_ids[:2]
        else:
            ids = [core_ids[index % len(core_ids)]] if core_ids else ["language"]
        topic["capability_ids"] = ids
        topic["actual_difficulty"] = difficulty
        topic["actual_depth"] = "application" if topic["type"] == "scenario" else "concept"
        topic["observed_depth"] = "concept"
        topic["knowledge_card_ids"] = [
            card["id"]
            for card in capabilities["knowledge_cards"]
            if set(card["capability_ids"]) & set(ids)
        ][:4]
        for capability in capabilities["capabilities"]:
            if capability["id"] in ids:
                capability["topic_ids"].append(topic["id"])
    if capabilities["role"] in ("backend", "agent") and duration >= 30 and kind in BUDGETS:
        scenario_topic = next(
            (
                topic
                for topic in topics
                if topic["type"] == "scenario" and topic["time_budget_sec"] >= 360
            ),
            None,
        )
        cases = [
            item
            for item in _content("technical_tasks.json")
            if item.get("role", "backend") == capabilities["role"]
        ]
        if scenario_topic and cases:
            task = max(cases, key=lambda item: len(set(item["capability_ids"]) & set(core_ids)))
            scenario_topic["task"] = copy.deepcopy(task)
            # Reading/editing leaves one minute inside this same topic for discussion.
            scenario_topic["task"]["budget_sec"] = min(480, scenario_topic["time_budget_sec"] - 60)
            scenario_topic["task"]["state"] = "presented"
            scenario_topic["seed_question"] = task["question"]
            scenario_topic["question_goal"] = task["goal"]
            scenario_topic["capability_ids"] = task["capability_ids"]
            scenario_topic["knowledge_card_ids"] = [
                card["id"]
                for card in capabilities["knowledge_cards"]
                if set(card["capability_ids"]) & set(task["capability_ids"])
            ][:4]
    # A task may have replaced a scenario's labels; derive mappings from final topics only.
    for capability in capabilities["capabilities"]:
        capability["topic_ids"] = [
            topic["id"] for topic in topics if capability["id"] in topic["capability_ids"]
        ]
    plan["budget_snapshot"] = {
        "version": "budget_v3",
        "duration_sec": duration * 60,
        "opening_sec": plan["opening_sec"],
        "closing_sec": plan["closing_sec"],
        "flexible_sec": plan["flexible_sec"],
        "topics": {topic["id"]: topic["time_budget_sec"] for topic in topics},
    }
    return plan


def validate_budget_snapshot(plan: dict[str, Any], duration: int) -> None:
    if plan.get("strategy_version") != STRATEGY_VERSION:
        return
    budget = plan.get("budget_snapshot", {})
    fields = ("opening_sec", "closing_sec", "flexible_sec")
    if any(budget.get(key) != plan.get(key) for key in fields):
        raise ValueError("准备与运行预算不一致")
    if budget.get("topics") != {topic["id"]: topic["time_budget_sec"] for topic in plan["topics"]}:
        raise ValueError("话题预算与快照不一致")
    if (
        sum(budget[key] for key in fields) + sum(budget["topics"].values()) != duration * 60
        or budget.get("duration_sec") != duration * 60
    ):
        raise ValueError("开场、话题、弹性及收尾预算之和须等于本场时长")
    for topic in plan["topics"]:
        if topic.get("task") and (
            duration == 15
            or topic["type"] != "scenario"
            or not 300 <= topic["task"].get("budget_sec", 0) <= min(480, topic["time_budget_sec"])
        ):
            raise ValueError("现场任务须占用一个可容纳 5–8 分钟的场景话题")


def select_next_topic(
    plan: dict[str, Any],
    progress: dict[str, Any],
    latest_answer: str,
    remaining_sec: float,
    capability_state: dict[str, Any] | None = None,
    difficulty: str = "junior",
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Apply feasibility constraints before stable, evidence-aware prioritization."""
    unasked = [
        topic
        for topic in plan["topics"]
        if not progress["topics"].get(topic["id"], {}).get("asked")
    ]
    if plan.get("strategy_version") != STRATEGY_VERSION:
        return next(iter(unasked), None), {"strategy": "outline_order"}
    capability_by_id = {item["id"]: item for item in plan["capability_snapshot"]["capabilities"]}
    asked = [
        topic for topic in plan["topics"] if progress["topics"].get(topic["id"], {}).get("asked")
    ]
    must_start_project = plan["interview_type"] != "hr" and not asked
    by_type = {
        key: sum(topic["type"] == key for topic in asked) for key in plan["topic_type_minima"]
    }
    text = latest_answer.casefold()
    candidates = []
    for index, topic in enumerate(unasked):
        if must_start_project and topic["type"] != "project_deep_dive":
            continue
        expected = topic.get("task", {}).get("budget_sec") or min(
            topic["time_budget_sec"], 60 if topic["type"] == "project_deep_dive" else 45
        )
        if expected > remaining_sec:
            continue
        if topic.get("actual_difficulty", "junior") not in DIFFICULTY_CEILING:
            continue
        ids = topic.get("capability_ids", [])
        capabilities = [capability_by_id[cid] for cid in ids if cid in capability_by_id]
        priority = max((item["priority"] for item in capabilities), default=1)
        related = [
            word for item in capabilities for word in item["keywords"] if _matches(text, word)
        ]
        point_gaps = [
            pid
            for pid in topic["assessment_point_ids"]
            if progress["points"].get(pid, {}).get("status") != "sufficient"
        ]
        type_gap = by_type.get(topic["type"], 0) < plan["topic_type_minima"].get(topic["type"], 0)
        # Reserve a minimum useful interval for each remaining required independent topic.
        other_minimum = sum(
            other.get("task", {}).get("budget_sec")
            or min(other["time_budget_sec"], 60 if other["type"] == "project_deep_dive" else 45)
            for other in unasked
            if other["id"] != topic["id"]
            and by_type.get(other["type"], 0) < plan["topic_type_minima"].get(other["type"], 0)
        )
        feasible_coverage = expected + other_minimum <= remaining_sec
        depth = question_depth(plan, topic, capability_state or {}, difficulty)
        # Within structural and JD constraints, obtain fresh evidence at the intended
        # depth before repeating a level already explored for this capability.
        primary = str(depth.get("primary_capability_id") or "")
        observations = (capability_state or {}).get(primary, {}).get("observations", [])
        depth_gap = bool(
            depth["adapted"]
            and not any(
                item.get("question_depth") == depth["actual_depth"]
                and item.get("technical_correctness") == "correct"
                for item in observations
            )
        )
        score = (
            feasible_coverage,
            type_gap,
            bool(point_gaps),
            priority,
            len(set(related)),
            depth_gap,
            bool(topic.get("depth_required")),
            -expected,
            -index,
        )
        reason = {
            "strategy": STRATEGY_VERSION,
            "topic_id": topic["id"],
            "capability_ids": ids,
            "jd_priority": priority,
            "evidence_gaps": point_gaps,
            "required_type_gap": type_gap,
            "related_terms": sorted(set(related)),
            "expected_sec": expected,
            "remaining_sec": max(0, int(remaining_sec)),
            "coverage_still_feasible": feasible_coverage,
            "tie_break": "outline_order",
            "target_depth": depth["actual_depth"],
            "depth_evidence_gap": depth_gap,
        }
        candidates.append((score, topic, reason))
    if not candidates:
        return None, {
            "strategy": STRATEGY_VERSION,
            "reason": "no_feasible_unasked_topic",
            "remaining_sec": max(0, int(remaining_sec)),
        }
    _, topic, reason = max(candidates, key=lambda item: item[0])
    return topic, reason


def required_reserve_sec(plan: dict[str, Any], progress: dict[str, Any]) -> int:
    """Minimum remaining main-topic time; callers reserve this before a follow-up."""
    return sum(
        topic.get("task", {}).get("budget_sec")
        or min(topic["time_budget_sec"], 60 if topic["type"] == "project_deep_dive" else 45)
        for topic in plan["topics"]
        if not progress["topics"].get(topic["id"], {}).get("asked")
    )


def project_memory(
    turns: list[dict[str, Any]],
    topic: dict[str, Any],
    source_catalog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Keep candidate statements attributable; never assert that a claim was verified."""
    source_by_id = {source["id"]: source for source in source_catalog or []}
    entities = {
        str(source_by_id[ref["source_id"]]["entity_id"])
        for ref in topic.get("candidate_refs", [])
        if ref.get("source_id") in source_by_id and source_by_id[ref["source_id"]].get("entity_id")
    }
    entity = next(iter(entities)) if len(entities) == 1 else f"topic:{topic['id']}"
    named_projects = {
        str(source["text"]): str(source["entity_id"])
        for source in source_catalog or []
        if source.get("entity_id") and source["id"].endswith(":name")
    }
    facts_by_project: dict[str, list[dict[str, Any]]] = {}
    goals_by_project: dict[str, set[str]] = {}
    patterns = {
        "responsibility": r"我(?:主要|独立|具体)?(?:负责|实现|完成|设计)|我的(?:职责|工作|贡献)",
        "implementation": r"通过.{1,35}(?:实现|处理|完成)|(?:代码|流程|实现方式|具体实现)",
        "tradeoff": r"(?:选择|采用).{1,40}(?:因为|考虑)|(?:没有选|相比|权衡)",
        "validation": r"(?:测试|验证|测量).{1,45}(?:结果|发现|通过|失败|覆盖)",
    }
    for turn in turns:
        if turn.get("role") != "candidate" or turn.get("kind") in ("meta", "no_input", "control"):
            continue
        content = turn.get("content", "")
        mentioned = {project for name, project in named_projects.items() if name in content}
        if len(mentioned) > 1 or not content.strip():
            # Ambiguous multi-project statements must be clarified, never merged.
            continue
        if turn.get("topic_id") == topic["id"]:
            if mentioned:
                entity = next(iter(mentioned))
            turn_entity = entity
        elif turn.get("topic_id") is None and mentioned:
            turn_entity = next(iter(mentioned))
        else:
            continue
        facts = facts_by_project.setdefault(turn_entity, [])
        explained = goals_by_project.setdefault(turn_entity, set())
        for clause in re.split(r"[。；;\n]", content):
            if not clause.strip():
                continue
            facts.append(
                {
                    "turn_id": turn["id"],
                    "revision": turn.get("revision", 1),
                    "quote": clause.strip(),
                    "source": "candidate_statement",
                    "verified": False,
                    "project_id": turn_entity,
                }
            )
            for goal, pattern in patterns.items():
                if re.search(pattern, clause):
                    explained.add(goal)
    return {
        "project_id": entity,
        "facts": facts_by_project.get(entity, [])[-24:],
        "explained_goals": sorted(goals_by_project.get(entity, set())),
        "needs_confirmation": entity.startswith("topic:"),
        "warning": "候选人陈述未经外部验证；未上线与未完成状态应保留，不能索要不存在的线上结果。",
    }


def project_question_error(text: str, memory: dict[str, Any]) -> str:
    """Reject obvious repetition while allowing a new implementation-specific question."""
    if (
        "responsibility" in memory.get("explained_goals", [])
        and re.search(
            r"(?:你|个人).{0,8}(?:负责|职责|贡献|独立完成)|(?:哪部分|哪一部分|哪项).{0,10}(?:你|独立完成)",
            text,
        )
        and not re.search(r"怎样|如何|原理|机制|为什么|验证|困难|取舍", text)
    ):
        return "already_explained_responsibility"
    return ""


def observe_capability_depth(
    state: dict[str, Any],
    topic: dict[str, Any],
    judgement: dict[str, Any],
    difficulty: str,
    calibration: dict[str, Any] | None = None,
    *,
    question_record: dict[str, Any] | None = None,
    answer_id: str | None = None,
    answer_revision: int = 1,
    valid_answer: bool = True,
) -> dict[str, Any]:
    state = copy.deepcopy(state)
    correct = judgement.get("technical_correctness", "unknown")
    observed = judgement.get("observed_depth", "concept")
    if observed not in DEPTHS:
        observed = "concept"
    primary = (question_record or {}).get("primary_capability_id")
    capabilities: list[str] = (
        [primary] if isinstance(primary, str) and primary in topic.get("capability_ids", []) else []
    )
    # Old callers may record observations, but cannot adapt without a known question.
    if question_record is None:
        capabilities = topic.get("capability_ids", [])
    for capability in capabilities:
        calibrated = enabled_for(calibration or {}, capability)
        entry = state.setdefault(capability, {"current_depth": "concept", "observations": []})
        attempted_depth = (question_record or {}).get("actual_depth", "concept")
        attempted_level = DEPTHS.index(attempted_depth) if attempted_depth in DEPTHS else 0
        current_level = (
            DEPTHS.index(entry["current_depth"]) if entry["current_depth"] in DEPTHS else 0
        )
        eligible = bool(
            calibrated
            and question_record
            and question_record.get("adapted")
            and valid_answer
            and not judgement.get("degraded")
            and not judgement.get("error")
            and judgement.get("intent", "answer") == "answer"
            and judgement.get("answer_quality") != "off_topic"
        )
        entry["observations"] = [
            *entry.get("observations", []),
            {
                "topic_id": topic["id"],
                "technical_correctness": correct,
                "observed_depth": observed,
                "calibrated": calibrated,
                "question_depth": attempted_depth,
                "answer_id": answer_id,
                "answer_revision": answer_revision,
                "eligible_for_adaptation": eligible,
            },
        ][-12:]
        if eligible and correct == "correct":
            # A Judge cannot jump levels by claiming depth beyond the actual question.
            achieved = min(DEPTHS.index(observed), attempted_level)
            level = min(achieved + 1, current_level + 1, DIFFICULTY_CEILING.get(difficulty, 1))
            entry["current_depth"] = DEPTHS[max(current_level, level)]
    return state
