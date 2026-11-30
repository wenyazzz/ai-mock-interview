"""Constrained prose editing: a rewritten factual clause must match a licensed source clause."""

from __future__ import annotations

import re
from typing import Any

from app.modules.interviews.models import InterviewTurn

REWRITE_VERSION = "grounded_rewrite_v2"
_PUNCTUATION = r"[，,。；;！!？?\n]+"
_FILLER = re.compile(r"^(?:(?:嗯+|呃+|那个|然后呢|就是说|怎么说呢|就这样吧)[，,\s]*)+")
_CONNECTOR = re.compile(r"^(?:首先|其次|随后|接着|最后|此外|另外)[，,\s]*")


def normalize_clause(value: str) -> str:
    """Only equivalent wording/disfluency transformations, never polarity or role changes."""
    text = _FILLER.sub("", value.strip())
    text = _CONNECTOR.sub("", text)
    for original, replacement in (
        ("我这边", "我"),
        ("我们这个项目里面", "在项目中"),
        ("我们这个项目里", "在项目中"),
        ("这个项目里面", "在项目中"),
        ("这个项目中", "在项目中"),
        ("我主要负责的是", "我主要负责"),
        ("我负责的是", "我负责"),
        ("由我来负责", "由我负责"),
        ("还没有做完", "尚未完成"),
        ("还没做完", "尚未完成"),
        ("还没有完成", "尚未完成"),
        ("还没完成", "尚未完成"),
        ("还没有上线", "尚未上线"),
        ("还没上线", "尚未上线"),
        ("使用了", "用了"),
        ("采用了", "用了"),
        ("做了测试", "进行了测试"),
    ):
        text = text.replace(original, replacement)
    text = re.sub(r"^(.+?)(?:这块儿|这块|部分)是我来负责的$", r"我负责\1", text)
    text = re.sub(r"(测试|验证|评估|评测)这块(?:儿)?", r"\1", text)
    return re.sub(r"\s+", "", text).strip("：:、 ")


def clauses(value: str) -> list[str]:
    return [part.strip() for part in re.split(_PUNCTUATION, value) if normalize_clause(part)]


def numeric_entities(value: str) -> set[str]:
    return set(
        re.findall(
            r"\d+(?:\.\d+)?(?:%|毫秒|秒|分钟|小时|天|万|亿|倍)?|[A-Za-z][A-Za-z0-9_+.#/-]*", value
        )
    )


def grounded_rewrite(result: dict[str, Any], answers: list[InterviewTurn]) -> dict[str, Any]:
    """Reject free paraphrases: neither a model's assertion nor lexical overlap is proof."""
    by_id = {answer.id: answer for answer in answers if answer.kind == "answer"}
    segments = result.get("rewrite_segments", [])
    accepted: list[dict[str, Any]] = []
    rejected = 0
    latest_correction = max(
        (answer.seq or 0 for answer in answers if answer.source == "self_correction"), default=-1
    )
    for segment in segments[:8] if isinstance(segments, list) else []:
        if not isinstance(segment, dict) or not isinstance(segment.get("text"), str):
            rejected += 1
            continue
        text = segment["text"].strip()
        refs = segment.get("source_refs")
        if not text or len(text) > 1200 or not isinstance(refs, list) or not 1 <= len(refs) <= 4:
            rejected += 1
            continue
        valid_refs: list[dict[str, Any]] = []
        licensed: set[str] = set()
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            answer = by_id.get(str(ref.get("turn_id", "")))
            quote = ref.get("quote")
            if (
                not answer
                or ref.get("revision") != getattr(answer, "revision", 1)
                or not isinstance(quote, str)
                or not quote.strip()
                or quote not in answer.content
            ):
                continue
            if latest_correction >= 0 and (answer.seq or 0) < latest_correction:
                continue
            # A preceding condition or project scope cannot be clipped at a comma.
            source_sentences = {
                part.strip(" ，,；;")
                for part in re.split(r"[。！？!?\n]+", answer.content)
                if part.strip(" ，,；;")
            }
            quoted_sentences = {
                part.strip(" ，,；;")
                for part in re.split(r"[。！？!?\n]+", quote)
                if part.strip(" ，,；;")
            }
            if not quoted_sentences <= source_sentences:
                continue
            full_clauses = {normalize_clause(part) for part in clauses(answer.content)}
            referenced = {normalize_clause(part) for part in clauses(quote)}
            # A clipped substring cannot remove negation, project scope or personal responsibility.
            if not referenced or not referenced <= full_clauses:
                continue
            licensed.update(referenced)
            valid_refs.append(
                {"turn_id": answer.id, "revision": getattr(answer, "revision", 1), "quote": quote}
            )
        proposed = {normalize_clause(part) for part in clauses(text)}
        source_text = "\n".join(ref["quote"] for ref in valid_refs)
        if (
            len(valid_refs) != len(refs)
            or not proposed
            or not proposed <= licensed
            or not numeric_entities(text) <= numeric_entities(source_text)
        ):
            rejected += 1
            continue
        # Removing a source's limiting statement changes its meaning even if the remaining words match.
        limits = {
            clause
            for clause in licensed
            if re.search(r"不|未|没有|尚未|仅|只|计划|准备|可能|假设|如果|大概|大约|^在.+(?:项目|课程|团队)|^对于|^针对", clause)
        }
        if not limits <= proposed:
            rejected += 1
            continue
        accepted.append({"text": text, "source_refs": valid_refs})
    if accepted:
        return {
            "text": "\n\n".join(dict.fromkeys(segment["text"] for segment in accepted)),
            "segments": accepted,
            "status": "partial_reorganization" if rejected else "verified_reorganization",
            "note": "部分改写缺少完整事实支持，已剔除；可按对应原话继续整理。"
            if rejected
            else "已按逐句来源核对事实、数字、职责和未完成状态。",
            "version": REWRITE_VERSION,
        }
    fallback: list[dict[str, Any]] = []
    remaining = 5000
    for answer in answers[:6]:
        if answer.id not in by_id or not answer.content.strip():
            continue
        # Keep self-correction chronology explicit instead of quietly rewriting prior performance.
        prefix = (
            "观点更正："
            if answer.source == "self_correction"
            else "补充："
            if answer.source == "supplement"
            else ""
        )
        excerpt = answer.content.strip()[:remaining]
        remaining -= len(excerpt)
        if not excerpt:
            break
        fallback.append(
            {
                "text": prefix + excerpt,
                "source_refs": [
                    {
                        "turn_id": answer.id,
                        "revision": getattr(answer, "revision", 1),
                        "quote": excerpt,
                    }
                ],
            }
        )
    missing = "[待补充：用真实信息补足本题仍缺的依据；不补造数据、贡献或验证结果。]"
    return {
        "text": ("\n\n".join(segment["text"] for segment in fallback) + "\n\n" + missing).strip()
        if fallback
        else "",
        "segments": fallback,
        "status": "source_excerpt_fallback",
        "note": "暂未得到可核对的自然改写，以下按问答顺序保留原话。",
        "version": REWRITE_VERSION,
    }
