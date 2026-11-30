from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.principals import Actor as User
from app.modules.model_config.service import config_snapshot, resolve_model
from app.modules.positions import repository
from app.modules.positions.models import JobTarget, Position
from app.modules.positions.schemas import (
    JobInput,
    JobPatch,
    ParsedJob,
    PositionInput,
    PositionPatch,
)

BUILTINS = [
    (
        "前端",
        "前端开发工程师",
        "JavaScript、React、性能优化、工程化",
        ["JavaScript", "TypeScript", "React", "HTML", "CSS"],
        "参与 Web 界面开发，理解 JavaScript、HTML 与 CSS 基础，能够使用 React 构建组件，了解浏览器工作原理与前端性能优化。结合课程或项目经历解释个人贡献、状态管理、调试和验证方法。",
    ),
    (
        "后端",
        "后端开发工程师",
        "Java / Go、数据库、缓存、分布式",
        ["Java", "Go", "MySQL", "Redis", "HTTP"],
        "参与后端服务和 API 开发，掌握 Java 或 Go 基础，理解数据库索引与事务、缓存和 HTTP，能对服务故障提出排查思路。结合实习、课程或个人项目解释设计取舍、个人贡献与验证结果。",
    ),
    (
        "Agent",
        "Agent 开发工程师",
        "应用构建、工具调用、效果评测",
        ["Python", "LLM", "RAG", "工具调用", "评测"],
        "参与大模型应用与 Agent 开发，掌握 Python，理解工具调用、检索增强生成、上下文管理和工作流，能设计可靠的效果评测与错误分析。结合应用构建或实验经历解释个人贡献、能力边界和安全处理。",
    ),
    (
        "算法",
        "算法工程师",
        "建模、实验设计、误差分析",
        ["Python", "PyTorch", "机器学习", "实验设计", "误差分析"],
        "参与机器学习算法研究与应用，理解模型基础、数据划分与评估指标，能够使用 Python 和 PyTorch 进行实验。结合研究、竞赛或课程经历解释假设、基线、实验设计、误差分析与个人贡献。",
    ),
    (
        "具身智能",
        "具身智能工程师",
        "感知、规划、控制、数据与实机验证",
        ["Python", "机器人", "感知", "规划", "控制"],
        "参与具身智能或机器人研究与工程，按照项目重点理解感知、规划、控制、数据收集及仿真与实机验证。结合课程、竞赛或研究经历解释个人贡献、实验设计、失败分析与适用边界，不要求商业上线经历。",
    ),
    (
        "Agent",
        "AI Agent 开发实习生（企业知识库与任务自动化方向）",
        "开发企业知识库助手，用 RAG 回答业务问题、调用工具办理任务，并用真实案例评测和改进回答。",
        [
            "RAG",
            "工具调用",
            "效果评测",
            "Agent 工作流",
            "Python",
            "提示词优化",
            "上下文工程",
            "数据处理",
        ],
        "岗位职责\n面向企业员工开发智能助手，让员工可以在一次对话中查阅差旅住宿标准、核对制度原文，再调用业务工具查询报销审批进度。\n搭建和维护企业内部知识库，参与文档解析、切分、索引和检索。根据用户反馈改进 RAG，让回答引用适用的原文。\n将业务任务拆解为 Agent 工作流，设计提示词、管理上下文，处理信息缺失和工具调用失败。\n整理训练与评测数据，独立留出真实业务问题作为测试集，标注参考答案、文档依据或预期工具操作，分析事实错误、要点遗漏、缺乏依据的回答和任务执行失败的原因。\n在同一测试集上比较检索策略、提示词、模型微调和工作流方案，记录回答准确率、任务完成率、响应耗时和典型案例。\n编写脚本自动更新数据、检查重复样本和缺失标注，批量运行评测并验证修改是否引入回归。\n\n任职要求\n熟悉大模型应用开发与 RAG，能使用 Python 等语言和 AI 编程工具调用模型 API、处理数据并调试程序。\n具备工具调用、MCP 工具接入、多 Agent 协作或上下文工程中至少一项开发实践。能结合课程、个人或实习项目说明 Agent 如何完成任务，以及如何定位问题并验证修复效果。\n\n加分项\n有企业知识库或 RAG 应用落地经验，并根据用户反馈改进过检索或问答效果者优先。\n有 PDF 解析、版面分析或 OCR 实践者优先，例如使用过 MinerU 或 PaddleOCR。\n有大模型部署、推理加速、模型蒸馏或量化实践者优先。",
    ),
]


async def seed_positions(db: AsyncSession):
    for index, (category, name, description, skills, jd) in enumerate(BUILTINS):
        identifier = f"019a7000-0000-7000-8000-{index + 1:012d}"
        if not await repository.get_position(db, identifier):
            repository.add_builtin_position(
                db, category, description, identifier, index, jd, name, skills
            )


def position_output(position: Position):
    return {
        key: getattr(position, key)
        for key in (
            "id",
            "category",
            "name",
            "description",
            "skills",
            "default_jd",
            "builtin",
            "enabled",
            "updated_at",
        )
    }


async def positions(
    *,
    category: str | None = None,
    q: str | None = None,
    include_disabled: bool = False,
    cursor: str | None = None,
    limit: int = 50,
    user: User,
    db: AsyncSession,
):
    items = await repository.list_positions(db, category, q, include_disabled)
    start = (
        next((index + 1 for index, item in enumerate(items) if item.id == cursor), 0)
        if cursor
        else 0
    )
    page = items[start : start + limit]
    return {
        "items": [position_output(item) for item in page],
        "next_cursor": page[-1].id if len(items) > start + limit else None,
    }


async def create_position(*, data: PositionInput, user: User, db: AsyncSession):
    row = Position(**data.model_dump())
    repository.add_position(db, row)
    await db.commit()
    return position_output(row)


async def patch_position(*, position_id: str, data: PositionPatch, user: User, db: AsyncSession):
    row = await repository.get_position(db, position_id)
    if not row:
        raise AppError(404, "NOT_FOUND", "岗位不存在")
    values = data.model_dump(exclude_unset=True)
    if "skills" in values and values["skills"] is not None:
        values["skills"] = PositionInput.skill_limits(values["skills"])
    for key, value in values.items():
        if value is not None:
            setattr(row, key, value)
    await db.commit()
    return position_output(row)


async def disable_position(*, position_id: str, user: User, db: AsyncSession):
    row = await repository.get_position(db, position_id)
    if not row:
        raise AppError(404, "NOT_FOUND", "岗位不存在")
    row.enabled = False
    await db.commit()
    return {"ok": True}


def _present_skill(skill: str, jd: str) -> bool:
    import re

    if skill.isascii():
        return bool(
            re.search(
                "(?<![a-zA-Z0-9_])" + re.escape(skill) + "(?![a-zA-Z0-9_])", jd, re.IGNORECASE
            )
        )
    return skill.casefold() in jd.casefold()


async def create_target(*, data: JobInput, user: User, db: AsyncSession):
    position = await repository.get_position(db, data.position_id) if data.position_id else None
    if data.position_id and (not position or not position.enabled):
        raise AppError(404, "NOT_FOUND", "所选岗位不存在或已停用")
    if data.jd_text.strip():
        config = await resolve_model(db, "jd_parser")
        from app.integrations.llm.gateway import Gateway

        parsed = await Gateway().json(
            config_snapshot(config), "jd_parser", {"jd_text": data.jd_text, "company": data.company}
        )
        allowed = {"skills", "responsibilities", "requirements", "bonus", "assessment_summary"}
        parsed = {key: value for key, value in parsed.items() if key in allowed or key == "title"}
        skills = parsed.get("skills", [])
        if not isinstance(skills, list) or not all(
            isinstance(skill, str) and len(skill) <= 100 for skill in skills
        ):
            raise AppError(
                502, "MODEL_API_ERROR", "模型未返回有效的岗位技能，请修改 JD 或使用岗位模板"
            )
        parsed["skills"] = [skill for skill in skills[:100] if _present_skill(skill, data.jd_text)]
        model_title = parsed.pop("title", "")
        title = (
            data.title
            or (model_title if isinstance(model_title, str) and model_title in data.jd_text else "")
            or (position.name if position else "自定义岗位")
        )
    else:
        assert position is not None
        parsed = {
            "skills": position.skills,
            "responsibilities": [position.description],
            "requirements": [],
            "bonus": [],
            "assessment_summary": position.default_jd,
        }
        title = data.title or position.name
    if data.skills is not None:
        parsed["skills"] = PositionInput.skill_limits(data.skills)
    if data.assessment_summary is not None:
        parsed["assessment_summary"] = data.assessment_summary
    parsed = ParsedJob.model_validate(parsed).model_dump()
    row = JobTarget(
        user_id=user.id,
        position_id=position.id if position else None,
        title=title[:100],
        company=data.company,
        jd_text=data.jd_text or (position.default_jd if position else ""),
        parsed=parsed,
    )
    repository.add_target(db, row)
    await db.commit()
    return {
        key: getattr(row, key)
        for key in ("id", "position_id", "title", "company", "jd_text", "parsed")
    }


async def patch_target(*, target_id: str, data: JobPatch, user: User, db: AsyncSession):
    row = await repository.get_target(db, target_id, user.id)
    if not row:
        raise AppError(404, "NOT_FOUND", "目标岗位不存在")
    for field in ("title", "company"):
        value = getattr(data, field)
        if value is not None:
            setattr(row, field, value)
    if data.parsed:
        row.parsed = {**row.parsed, **data.parsed.model_dump(exclude_none=True)}
    await db.commit()
    return {
        key: getattr(row, key)
        for key in ("id", "position_id", "title", "company", "jd_text", "parsed")
    }


async def get_target(db, identifier, user_id):
    return await repository.get_target(db, identifier, user_id)


async def get_position(db, identifier):
    return await repository.get_position(db, identifier)


async def clear_personal_data(db, user_id):
    await repository.delete_targets(db, user_id)
    return []


async def export_personal_data(db, user_id, data, files):
    return None
