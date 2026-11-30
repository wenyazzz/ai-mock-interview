"""Auditable question sources; matching quotes do not prove semantic correctness."""

from __future__ import annotations

import copy
import re
from typing import Any

GROUNDING_VERSION = "sources_v1"
JOB_KINDS = {"jd", "position", "job"}
CANDIDATE_KINDS = {"resume", "answer"}
STATUS_PATTERNS = {
    "evaluation": r"(?:评测|评估)[^。；，,\n]{0,14}(?:还没|尚未|没有完成|未完成|已完成|完成了|跑完了)",
    "testing": r"测试[^。；，,\n]{0,14}(?:还没|尚未|没有完成|未完成|已完成|完成了|跑完了)",
    "deployment": r"(?:尚未|还没|没有|已经)[^。；，,\n]{0,6}(?:上线|部署)|(?:上线|部署)[^。；，,\n]{0,6}(?:尚未|还没|未完成|已完成|完成了)",
}
QUESTION_GOALS = {
    "project_deep_dive": "确认相关实践主要解决的问题",
    "knowledge": "了解岗位基础技术的一个核心概念",
    "scenario": "观察在具体工作条件下的第一步排查思路",
    "behavioral": "了解一次具体合作经历中的个人行动",
    "motivation": "了解选择目标岗位的具体依据",
    "career": "了解补齐岗位能力的一项具体计划",
}
EVALUATION_FOCUS = {
    "project_deep_dive": ["背景和职责是否清楚", "后续细节是否来自本人实践"],
    "knowledge": ["概念和因果关系是否准确", "允许用不同但正确的例子解释"],
    "scenario": ["排查行动能否检验假设", "允许不同且有依据的排查顺序"],
    "behavioral": ["个人行动和实际结果是否明确"],
    "motivation": ["岗位认识与兴趣是否有具体联系"],
    "career": ["计划是否具体并有检查进展的方法"],
}


def build_source_catalog(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Only allow interview input fields, never credentials or arbitrary snapshot keys."""
    catalog: list[dict[str, Any]] = []

    def add(identifier: str, kind: str, text: Any, entity: str = "") -> None:
        if isinstance(text, list):
            text = "、".join(value for value in text if isinstance(value, str))
        if isinstance(text, str) and text.strip():
            entry: dict[str, Any] = {"id": identifier, "kind": kind, "text": text.strip()}
            if entity:
                entry["entity_id"] = entity
            catalog.append(entry)

    for index, line in enumerate((snapshot.get("jd_text") or "").splitlines()):
        add(f"jd:{index}", "jd", line)
    add("job:title", "job", snapshot.get("title"))
    if not any(source["kind"] == "jd" for source in catalog):
        for field in ("name", "description", "default_jd", "skills"):
            add(f"position:{field}", "position", (snapshot.get("position") or {}).get(field))
    resume = snapshot.get("resume") or {}
    for section, fields in {
        "projects": ("name", "role", "description", "tech_stack", "outcomes"),
        "internships": ("company", "role", "description"),
        "education": ("school", "major", "degree"),
    }.items():
        for index, entry in enumerate(resume.get(section) or []):
            for field in fields:
                add(
                    f"resume:{section}:{index}:{field}",
                    "resume",
                    entry.get(field),
                    f"{section}:{index}",
                )
    add("resume:skills", "resume", resume.get("skills"))
    return catalog


def source_ref(source: dict[str, Any]) -> dict[str, str]:
    return {"source_id": source["id"], "quote": source["text"][:500]}


def grounded_plan_example(plan: dict[str, Any], catalog: list[dict[str, Any]]) -> dict[str, Any]:
    """An executable mock baseline, also demonstrating valid refs to the planner."""
    plan = copy.deepcopy(plan)
    plan["grounding_version"] = GROUNDING_VERSION
    job = next(
        (s for s in catalog if s["kind"] in {"jd", "position"} and len(s["text"]) > 6),
        catalog[0] if catalog else None,
    )
    project = next(
        (
            s
            for s in catalog
            if s["kind"] == "resume" and s.get("entity_id", "").startswith("projects:")
        ),
        None,
    )
    for topic in plan["topics"]:
        if topic["type"] == "scenario" and not re.search(r"假设|假如|如果", topic["seed_question"]):
            topic["seed_question"] = "假设" + topic["seed_question"]
        topic.update(
            question_goal=QUESTION_GOALS[topic["type"]],
            evaluation_focus=EVALUATION_FOCUS[topic["type"]],
            job_refs=[source_ref(job)] if job else [],
            candidate_refs=[source_ref(project)]
            if project and topic["type"] == "project_deep_dive"
            else [],
        )
    return plan


def validate_refs(
    refs: list[dict[str, Any]], catalog: list[dict[str, Any]], kinds: set[str]
) -> None:
    sources = {s["id"]: s for s in catalog}
    entities: set[str] = set()
    for ref in refs:
        source = sources.get(ref.get("source_id"))
        quote = ref.get("quote")
        if not source or source["kind"] not in kinds:
            raise ValueError("题目来源不存在，或岗位要求被用作候选人经历")
        if not isinstance(quote, str) or not quote.strip() or quote not in source["text"]:
            raise ValueError("题目引用必须逐字来自对应来源")
        entity = source.get("entity_id", "")
        if entity.startswith(("projects:", "internships:")):
            entities.add(entity)
    if len(entities) > 1:
        raise ValueError("一个经历话题不能拼接不同项目或实习的事实")


def validate_plan_grounding(plan: dict[str, Any], catalog: list[dict[str, Any]]) -> None:
    if plan.get("grounding_version") != GROUNDING_VERSION:
        return
    for topic in plan["topics"]:
        if not topic.get("question_goal", "").strip() or not topic.get("job_refs"):
            raise ValueError("每个话题必须有具体提问目标和岗位来源")
        focus = topic.get("evaluation_focus")
        if not focus or any(
            not isinstance(item, str) or not 1 <= len(item.strip()) <= 300 for item in focus
        ):
            raise ValueError("每个话题须提供简短的判断要点")
        validate_refs(topic.get("job_refs", []), catalog, JOB_KINDS)
        validate_refs(topic.get("candidate_refs", []), catalog, CANDIDATE_KINDS)
        basis = {**topic, "grounding_version": GROUNDING_VERSION}
        if question_grounding_error(topic["seed_question"], basis, catalog):
            raise ValueError("主问题包含无来源的候选人事实前提")


def question_basis(
    topic: dict[str, Any], catalog: list[dict[str, Any]], answers: list[dict[str, Any]], kind: str
) -> dict[str, Any]:
    """Latest valid statements constrain resume wording without becoming score evidence."""
    refs = copy.deepcopy(topic.get("candidate_refs", []))
    relevant = [s for s in answers if s.get("topic_id") == topic["id"]]
    if not relevant and topic["type"] == "project_deep_dive":
        relevant = [s for s in answers if s.get("topic_id") is None]
    if relevant and (kind == "follow_up" or topic["type"] == "project_deep_dive"):
        latest = relevant[-1]
        # Carry the latest explicit project choice through later short answers. Status
        # clarifications from a different project must not follow it into this one.
        active_entity = next((source.get("entity_id") for source in catalog if any(ref.get("source_id") == source["id"] for ref in refs) and source.get("entity_id")), None)
        project_start = 0
        for index, answer in enumerate(relevant):
            named_projects = [
                source for source in catalog
                if source["id"].startswith("resume:projects:")
                and source["id"].endswith(":name")
                and source["text"] in answer["text"]
            ]
            if len(named_projects) == 1:
                entity = named_projects[0]["entity_id"]
                if active_entity != entity:
                    project_start = index
                active_entity = entity
                refs = [source_ref(source) for source in catalog if source.get("entity_id") == entity][:6]
        relevant = relevant[project_start:]
        # Retain earlier explicit status clarifications when later answers discuss another detail.
        state_sources = {
            source["id"]
            for pattern in STATUS_PATTERNS.values()
            if (
                source := next(
                    (s for s in reversed(relevant) if re.search(pattern, s["text"])), None
                )
            )
            and source["id"] != latest["id"]
        }
        states = [source for source in reversed(relevant) if source["id"] in state_sources]
        refs = [source_ref(latest)] + [source_ref(source) for source in states] + refs
    basis = {
        "grounding_version": GROUNDING_VERSION,
        "question_goal": topic.get("question_goal", ""),
        "job_refs": copy.deepcopy(topic.get("job_refs", [])),
        "candidate_refs": refs,
        "evaluation_focus": copy.deepcopy(topic.get("evaluation_focus", [])),
    }
    validate_refs(basis["job_refs"], catalog, JOB_KINDS)
    validate_refs(refs, catalog + answers, CANDIDATE_KINDS)
    return basis


def question_grounding_error(
    text: str, basis: dict[str, Any], catalog: list[dict[str, Any]]
) -> str:
    """Conservative checks for recognizable invented premises, not an entailment model."""
    if basis.get("grounding_version") != GROUNDING_VERSION:
        return ""
    hypothesis = re.search(r"假设|假如|如果", text)
    # A later hypothetical condition must not excuse an invented factual prefix.
    text = text[: hypothesis.start()] if hypothesis else text
    sources = {s["id"]: s for s in catalog}
    refs = basis.get("candidate_refs", [])
    candidate_text = "\n".join(
        sources[ref["source_id"]]["text"] for ref in refs if ref["source_id"] in sources
    )
    # Project scale must come from candidate material; API versions and list numbers are not scale.
    confirms_scale = bool(
        not re.search(r"[，,。；;]|已支持|支撑了|达到|上线后", text)
        and re.search(r"是否|有没有|过[^？?]*吗[？?]?$", text)
    )
    for scale in re.findall(
        r"(?:\d+(?:\.\d+)?\s*[万亿千百]?|[一二三四五六七八九十百千万亿]+)\s*(?:个?用户|人团队|个?并发|QPS|TPS|条数据|个任务)",
        text,
        re.I,
    ):
        if not confirms_scale and re.sub(r"\s", "", scale) not in re.sub(r"\s", "", candidate_text):
            return "unsupported_scale"
    for source in catalog:
        if source["id"].startswith("resume:projects:") and source["id"].endswith(":name"):
            if source["text"] in text and source["text"] not in candidate_text:
                return "unreferenced_project"
    for title in re.findall(r"(?:你|项目|系统)[^。；？?]{0,20}《([^》]{2,80})》", text):
        if title not in candidate_text:
            return "unsupported_project_title"
    statements = [
        sources[ref["source_id"]]["text"]
        for ref in refs
        if sources.get(ref["source_id"], {}).get("kind") == "answer"
    ]
    latest_evaluation = next(
        (s for s in statements if re.search(STATUS_PATTERNS["evaluation"], s)), candidate_text
    )
    latest_deployment = next(
        (s for s in statements if re.search(STATUS_PATTERNS["deployment"], s)), candidate_text
    )
    if re.search(
        r"(?:评测|评估)[^。；，,\n]{0,14}(?:还没|尚未|没有完成|未完成)", latest_evaluation
    ) and re.search(
        r"(?:最终|完整|完成后|提升|提高|改善|增加|降低|下降)[^。；\n]{0,12}(?:评测|评估|成功率|通过率)|(?:评测|评估)[^。；\n]{0,14}(?:最终结果|提升|提高|改善|增加|降低|下降)",
        text,
    ):
        return "unfinished_evaluation"
    if re.search(
        r"(?:尚未|还没|没有)[^。；\n]{0,6}(?:上线|部署)|(?:上线|部署)[^。；\n]{0,6}(?:尚未|还没|未完成)",
        latest_deployment,
    ) and re.search(r"(?:上线|部署)(?:后|之后|以来)|生产环境(?:中|下|的)", text):
        return "unfinished_deployment"
    return ""
