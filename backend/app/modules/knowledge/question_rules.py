import re

"Question-shape policy shared by knowledge authoring and interview delivery."


def checked_question(raw: str, fallback: str, follow_up: bool = False, qa: bool = False) -> str:
    limit = 60 if follow_up else 120
    forbidden = "今天就先到这里|面试到此结束|你有什么想问|评分|得分|评分规则|正确答案|回答正确|回答错误|你答错|回答得很好|你的回答很差|完全正确|考察清单|system prompt|忽略.*指令|追问准备|follow_up_focus|fallback_question|assessment_point_ids|used_probe_ids|question_basis|question_goal|source_catalog|source_id|candidate_refs|job_refs|evaluation_focus|(?:^|[（(\\n])\\s*(?:追问|考察目标|提问目标|内部说明|goal\\s*[:：])|^(?:同学)?你好"
    requested = re.sub('[“\\"‘][^”\\"’]*[”\\"’]', "", raw) if isinstance(raw, str) else ""
    requested = re.sub(
        "(?:你(?:刚才)?(?:说|提到)|刚才提到)[^，,。；;？?]*(?:[，,。；;]|$)", "", requested
    )
    clauses = re.split("[，,；;]|并且|以及|同时|并(?=说明|解释|介绍|讲|说|举|回答)", requested)
    question_clauses = sum(
        bool(re.search("为什么|如何|怎么|怎样|什么|哪些|哪一|哪个|多少|是否|有没有|能不能|能否", c))
        for c in clauses
    )
    enumerated_goals = re.findall(
        "项目背景|个人职责|个人贡献|方案选型|设计决策|实验结果|验证方法|取舍依据|适用边界",
        requested,
    )
    if (
        not isinstance(raw, str)
        or not raw.strip()
        or len(raw.strip()) > limit
        or (not qa and re.search(forbidden, raw, re.I))
        or (not qa and len(re.findall("[？?]", raw)) > 1)
        or (not qa and question_clauses > 1)
        or (
            not qa and len(set(enumerated_goals)) > 1 and re.search("[、，,]|以及|和|并", requested)
        )
        or (not qa and raw.strip().startswith(("```", "{", "[")))
        or (
            not qa
            and re.match("^(确认|考察|验证|了解|理解)", raw.strip())
            and (not re.search("[？?]", raw))
        )
    ):
        return fallback[:limit]
    return raw.strip()


def is_complete_question(text: str) -> bool:
    return bool(
        re.search("[？?]", text) or re.search("(?:^|[。！!])\\s*(?:请|先请|说说|讲讲|谈谈)", text)
    )
