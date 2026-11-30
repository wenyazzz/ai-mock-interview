"""Untrusted model boundaries; all identifiers and references are checked again by rules."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.modules.interviews.domain.dialogue import DialogueAction


class ModelObject(BaseModel):
    model_config = ConfigDict(extra="allow")


class Point(ModelObject):
    id: str = Field(min_length=1, max_length=100)
    dimension: Literal["knowledge", "experience", "logic", "communication", "motivation"]
    required: bool
    goal: str = Field(min_length=1, max_length=500)
    evidence_requirement: str = Field(min_length=1, max_length=1000)


class AssessmentPlan(ModelObject):
    version: str = Field(default="plan_v1", max_length=100)
    rubric_version: str = Field(default="rubric_v2", max_length=100)
    required_dimensions: list[str] = Field(min_length=1, max_length=5)
    min_evidence_topics: dict[str, int]
    points: list[Point] = Field(min_length=1, max_length=30)


class Probe(ModelObject):
    id: str = Field(min_length=1, max_length=100)
    goal: str = Field(min_length=1, max_length=300)
    fallback_question: str = Field(default="", max_length=60)


class SourceRef(ModelObject):
    source_id: str = Field(min_length=1, max_length=200)
    quote: str = Field(min_length=1, max_length=1000)


class Topic(ModelObject):
    id: str = Field(min_length=1, max_length=100)
    type: Literal[
        "project_deep_dive", "knowledge", "scenario", "behavioral", "motivation", "career"
    ]
    target_dimensions: list[str] = Field(min_length=1, max_length=5)
    assessment_point_ids: list[str] = Field(min_length=1, max_length=30)
    seed_question: str = Field(min_length=1, max_length=120)
    probe_points: list[Probe] = Field(min_length=1, max_length=10)
    depth_required: bool
    max_follow_ups: int = Field(ge=1, le=5)
    time_budget_sec: int = Field(ge=15, le=2700)
    priority: str = "must"
    question_goal: str = Field(default="", max_length=300)
    job_refs: list[SourceRef] = Field(default_factory=list, max_length=8)
    candidate_refs: list[SourceRef] = Field(default_factory=list, max_length=8)
    evaluation_focus: list[str] = Field(default_factory=list, max_length=6)


class Outline(ModelObject):
    flow_version: Literal["legacy_v1", "natural_v2"] = "legacy_v1"
    grounding_version: Literal["legacy", "sources_v1"] = "legacy"
    assessment_plan: AssessmentPlan
    topics: list[Topic] = Field(min_length=1, max_length=12)
    extra_topic_budget: int = Field(ge=0, le=3)
    opening_sec: int = Field(default=60, ge=0, le=180)
    closing_sec: int = Field(default=180, ge=0, le=180)
    flexible_sec: int = Field(default=0, ge=0, le=270)


def outline_validation_feedback(error: ValidationError) -> tuple[str, str]:
    """Describe schema failures without copying model output or arbitrary dictionary keys."""
    known_fields = set().union(
        *(model.model_fields for model in (Outline, AssessmentPlan, Point, Topic, Probe, SourceRef))
    )
    issues = error.errors(include_input=False, include_url=False)
    details = []
    for issue in issues[:5]:
        path = ".".join(
            str(part) if isinstance(part, int) or part in known_fields else "*"
            for part in issue["loc"]
        )
        details.append(f"{path}: {issue['msg']} ({issue['type']})")
    first = issues[0]
    label = {
        "seed_question": "主问题",
        "fallback_question": "备用追问",
        "question_goal": "提问目标",
        "quote": "来源引用",
        "evaluation_focus": "判断要点",
        "probe_points": "追问列表",
        "topics": "话题列表",
        "assessment_plan": "考察清单",
    }.get(str(first["loc"][-1]) if first["loc"] else "", "字段")
    if first["type"] == "string_too_long":
        reason = f"{label}超过 {first['ctx']['max_length']} 字"
    elif first["type"] == "missing":
        reason = f"缺少{label}"
    else:
        reason = f"{label}格式不符合要求"
    return (
        f"面试大纲{reason}，自动修正后仍未通过校验，请重新创建面试。",
        "上次大纲的字段校验失败，请按照 output_schema 和 schema_example 重新输出完整 JSON：\n"
        + "\n".join(details),
    )


class JudgedPoint(ModelObject):
    point_id: str = Field(max_length=100)
    evidence_status: Literal["sufficient", "insufficient"]
    quote: str = Field(default="", max_length=1500)
    reason: str = Field(default="", max_length=1000)


class Judgement(ModelObject):
    dialogue_action: DialogueAction = Field(default_factory=DialogueAction)
    technical_correctness: Literal["correct", "incorrect", "unknown"] = "unknown"
    observed_depth: Literal["concept", "application", "tradeoff", "boundary_validation"] = "concept"
    intent: Literal["answer", "skip", "replay", "meta", "end"] = "answer"
    answer_quality: Literal["good", "partial", "weak", "off_topic"] = "partial"
    assessments: list[JudgedPoint] = Field(default_factory=list, max_length=30)
    missing_point_ids: list[str] = Field(default_factory=list, max_length=30)
    suggested_action: Literal["follow_up", "next"] = "next"
    follow_up_focus: str = Field(default="", max_length=300)
    addressed_probe_ids: list[str] = Field(default_factory=list, max_length=10)
    follow_up_probe_id: str = Field(default="", max_length=100)


class ScoredPoint(JudgedPoint):
    revision: int | None = None
    turn_id: str = Field(max_length=100)
    score: float | None = Field(default=None, ge=0, le=100)


class Practice(ModelObject):
    kind: Literal["improvement", "coverage_gap"] = "improvement"
    topic_ids: list[str] = Field(default_factory=list, max_length=5)
    target_dimensions: list[str] = Field(default_factory=list, max_length=5)
    evidence_turn_ids: list[str] = Field(default_factory=list, max_length=10)
    gap: str = Field(min_length=1, max_length=1000)
    exercise: str = Field(min_length=1, max_length=2000)
    success_criteria: list[str] = Field(min_length=1, max_length=8)


class Evaluation(ModelObject):
    assessments: list[ScoredPoint] = Field(default_factory=list, max_length=100)
    highlights: list[str] = Field(default_factory=list, max_length=8)
    issues: list[str] = Field(default_factory=list, max_length=8)
    key_points: list[str] = Field(default_factory=list, max_length=8)
    rewrite_example: str = Field(default="", max_length=6000)
    next_steps: list[Practice] = Field(default_factory=list, max_length=3)
