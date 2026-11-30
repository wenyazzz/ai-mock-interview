"""Replay explicit synthetic inputs on an explicitly selected model, or compare saved results.

Remote requests require --run; importing this module and reading --help never opens the DB.
Only identifiers, labels, timing, usage and error codes enter output, never source answers or keys.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
from collections import defaultdict
from itertools import zip_longest
from pathlib import Path
from time import monotonic
from typing import Any

CORPUS = Path(__file__).with_name("technical_baseline.json")
REPLAY_VERSION = "technical_replay_2026_11_19"
CORRECTNESS_LABELS = ("correct", "incorrect", "unknown")


def select_cases(
    cases: list[dict[str, Any]], limit: int,
    roles: list[str] | None = None, categories: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic round robin across roles, then categories within each role."""
    if limit < 1:
        raise ValueError("LIMIT_MUST_BE_POSITIVE")
    for field, values in (("role", roles), ("category", categories)):
        known = {case.get(field, "unclassified") for case in cases}
        if set(values or []) - known:
            raise ValueError(f"UNKNOWN_{field.upper()}")
    groups: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for case in cases:
        role, category = case.get("role", "unclassified"), case.get("category", "unclassified")
        if (not roles or role in roles) and (not categories or category in categories):
            groups[role][category].append(case)
    if not groups:
        raise ValueError("NO_MATCHING_CASES")
    role_samples = [
        [case for row in zip_longest(*(groups[role][category] for category in sorted(groups[role])))
         for case in row if case is not None]
        for role in sorted(groups)
    ]
    return [case for row in zip_longest(*role_samples) for case in row if case is not None][:limit]


def replay_payload(case: dict[str, Any]) -> dict[str, Any]:
    from app.modules.interviews.domain.capabilities import (
        CAPABILITIES,
        _matches,
        build_capability_snapshot,
    )
    from app.modules.interviews.domain.rules import build_plan

    title = "Agent 开发工程师" if case.get("role") == "agent" else "后端开发工程师"
    snapshot = build_capability_snapshot({"title": title, "recruitment_stage": "campus"})
    current_question = case.get("current_question") or case["question"]
    history = copy.deepcopy(case.get("topic_history") or [])
    text = " ".join([case["question"], current_question, case["answer"],
                     *(turn["content"] for turn in history)]).casefold()
    tags = {
        key
        for key, (_, keywords, _) in CAPABILITIES.items()
        if any(_matches(text, word) for word in keywords)
    }
    plan = build_plan("professional", 15, "standard", title, ["岗位原理"])
    topic = next(topic for topic in plan["topics"] if topic["type"] == "knowledge")
    topic.update(
        seed_question=current_question,
        question_goal="判断当前回答中可核对的原理、依据与不确定性。",
        capability_ids=sorted(tags),
    )
    return {
        "answer": case["answer"],
        "answer_revision": 1,
        "question": current_question,
        "current_question": current_question,
        "topic": topic,
        "topic_history": history,
        "question_basis": {},
        "project_memory": {},
        "points": [
            point
            for point in plan["assessment_plan"]["points"]
            if point["id"] in topic["assessment_point_ids"]
        ],
        "knowledge_cards": [
            card for card in snapshot["knowledge_cards"] if set(card["capability_ids"]) & tags
        ][:4],
        "recruitment_stage": "campus",
        "question_stage": "topic",
    }


async def run_replays(
    model_config_id: str, limit: int, repetitions: int, output: Path,
    *, roles: list[str] | None = None, categories: list[str] | None = None,
) -> list[dict[str, Any]]:
    from app.bootstrap import configure_model_tasks
    from app.core.database import async_session
    from app.core.errors import AppError
    from app.integrations.llm.gateway import Gateway
    from app.modules.interviews.domain.schemas import Judgement
    from app.modules.model_config.service import config_snapshot, get_config

    configure_model_tasks()

    cases = select_cases(json.loads(CORPUS.read_text(encoding="utf-8")), limit, roles, categories)
    if repetitions not in (1, 2, 3):
        raise ValueError("REPETITIONS_MUST_BE_1_TO_3")
    async with async_session() as db:
        model = await get_config(db, model_config_id)
        if model is None:
            raise ValueError("MODEL_CONFIG_NOT_FOUND")
        if model.preset == "mock":
            raise ValueError("REAL_MODEL_REQUIRED")
        config = config_snapshot(model)
    # Refuse to overwrite a prior evaluation before making any billable calls.
    with output.open("x", encoding="utf-8") as handle:
        handle.write("[]\n")
    results = []
    for case in cases:
        payload = replay_payload(case)
        for repetition in range(1, repetitions + 1):
            gateway = Gateway()
            started = monotonic()
            row: dict[str, Any] = {
                "case_id": case["id"],
                "role": case["role"],
                "category": case.get("category", "unclassified"),
                "repetition": repetition,
                "replay_version": REPLAY_VERSION,
                "source_kind": "synthetic",
                "model_config_id": model_config_id,
                "model": config["model"],
                "model_config_version": config["version"],
                "task": "judge",
                "evaluation_scope": "judge_only",
                "topic_history_messages": len(payload["topic_history"]),
                "card_versions": [
                    {"id": card["id"], "version": card["version"]}
                    for card in payload["knowledge_cards"]
                ],
                "technical_correctness": "unknown",
                "status": "failed",
                "error_code": None,
            }
            try:
                result = Judgement.model_validate(
                    await gateway.json(config, "judge", payload, max_attempts=1)
                ).model_dump()
                row.update(
                    status="ok",
                    technical_correctness=result.get("technical_correctness", "unknown"),
                    observed_depth=result.get("observed_depth", "concept"),
                    intent=result["intent"],
                    suggested_action=result["suggested_action"],
                )
            except AppError as exc:
                row["error_code"] = exc.code
            except (ValueError, TypeError, KeyError):
                row["error_code"] = "MODEL_OUTPUT_INVALID"
            row.update(
                duration_ms=max(0, int((monotonic() - started) * 1000)),
                input_tokens=sum(call.get("input_tokens", 0) for call in gateway.calls),
                output_tokens=sum(call.get("output_tokens", 0) for call in gateway.calls),
                usage_estimated=any(call.get("estimated", False) for call in gateway.calls),
                provider_duration_ms=sum(call.get("duration_ms", 0) for call in gateway.calls),
                call_count=len(gateway.calls),
            )
            results.append(row)
            output.write_text(
                json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    return results


def compare(results: list[dict[str, Any]], reviews: list[dict[str, Any]]) -> dict[str, Any]:
    cases = {item["id"]: item for item in json.loads(CORPUS.read_text(encoding="utf-8"))}
    known = set(cases)
    reviewed: dict[str, set[str]] = defaultdict(set)
    for item in reviews:
        if (
            item.get("reviewer")
            and isinstance(item.get("case_id"), str)
            and item.get("case_id") in known
            and item.get("technical_correctness") in CORRECTNESS_LABELS
        ):
            reviewed[item["case_id"]].add(item["technical_correctness"])

    def successful(item: dict[str, Any]) -> bool:
        return item.get("status", "ok") == "ok" and item.get("technical_correctness") in CORRECTNESS_LABELS

    def ratio(numerator: int, denominator: int) -> dict[str, Any]:
        return {"numerator": numerator, "denominator": denominator,
                "ratio": numerator / denominator if denominator else None}

    def summarize(case_ids: set[str]) -> dict[str, Any]:
        rows = [item for item in results if isinstance(item.get("case_id"), str)
                and item["case_id"] in case_ids]
        succeeded = [item for item in rows if successful(item)]
        comparable = [item for item in succeeded if len(reviewed.get(item["case_id"], set())) == 1]
        return {
            "corpus_size": len(case_ids),
            "reviewed_cases": len(case_ids & reviewed.keys()),
            "attempted_coverage": ratio(len({item["case_id"] for item in rows}), len(case_ids)),
            "coverage": ratio(len({item["case_id"] for item in succeeded}), len(case_ids)),
            "comparison_coverage": ratio(len({item["case_id"] for item in comparable}), len(case_ids)),
            "agreement": ratio(sum(item["technical_correctness"] in reviewed[item["case_id"]]
                                   for item in comparable), len(comparable)),
            "request_results": {
                "total": len(rows),
                "failed": sum(item.get("status") == "failed" for item in rows),
                "invalid_labels": sum(item.get("status", "ok") == "ok"
                                      and item.get("technical_correctness") not in CORRECTNESS_LABELS
                                      for item in rows),
            },
        }

    failures = []
    scores: dict[str, list[float]] = defaultdict(list)
    for item in results:
        case = item.get("case_id")
        if not isinstance(case, str) or case not in known:
            continue
        labels = reviewed.get(case, set())
        if len(labels) == 1 and successful(item):
            agrees = item.get("technical_correctness") in labels
            if not agrees:
                failures.append(
                    {
                        "case_id": case,
                        "model": item.get("technical_correctness"),
                        "human": next(iter(labels)),
                    }
                )
        score = item.get("score")
        if successful(item) and isinstance(score, (int, float)) and not isinstance(score, bool) and 0 <= score <= 100:
            scores[case].append(float(score))
    by_role = {}
    for role in sorted({case.get("role", "unclassified") for case in cases.values()}):
        role_ids = {identifier for identifier, case in cases.items()
                    if case.get("role", "unclassified") == role}
        by_role[role] = summarize(role_ids)
        by_role[role]["by_category"] = {
            category: summarize({identifier for identifier in role_ids
                                 if cases[identifier].get("category", "unclassified") == category})
            for category in sorted({cases[identifier].get("category", "unclassified") for identifier in role_ids})
        }
    summary = summarize(known)
    summary["request_results"]["ignored"] = len(results) - summary["request_results"]["total"]
    summary["request_results"]["total"] = len(results)
    return {
        **summary,
        "corpus_kind": "synthetic",
        "evaluation_scope": "judge_only",
        "follow_up_generation_evaluated": False,
        "by_role": by_role,
        "reviewer_disagreements": sorted(
            key for key, values in reviewed.items() if len(values) > 1
        ),
        "failure_examples": failures,
        "repeat_score_ranges": {
            key: {"runs": len(values), "range": max(values) - min(values)}
            for key, values in scores.items()
            if len(values) >= 3
        },
        "human_calibration_complete": False,
        "metric_definitions": {
            "agreement": "仅统计调用成功、标签有效且人工审阅一致的回放次数；重复回放各计一次。",
            "coverage": "至少有一次成功且标签有效的独立案例数 / 该组 corpus 案例总数。",
            "attempted_coverage": "至少尝试回放一次的独立案例数 / 该组 corpus 案例总数。",
            "comparison_coverage": "有成功回放及一致人工标签的独立案例数 / 该组 corpus 案例总数。",
        },
        "note": "当前仅验证 Judge（可携带 topic_history 与 current_question），未验证后续问题生成；合成预期标签不作为人工审阅，未覆盖、失败及审阅分歧不计入一致率。资料审阅、量表锚定与真实模型质量仍需独立确认。",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results",
        type=Path,
        help="JSON list of case_id, technical_correctness and optional score",
    )
    parser.add_argument(
        "--reviews", type=Path, help="JSON list with reviewer, case_id, technical_correctness"
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Explicitly call the selected real Judge model; may incur provider usage",
    )
    parser.add_argument(
        "--model-config-id", help="Saved model configuration ID; required with --run"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=3,
        metavar="N",
        help="Maximum cases, sampled across roles and categories; default 3",
    )
    parser.add_argument("--role", action="append", help="Replay only this role; repeatable")
    parser.add_argument("--category", action="append", help="Replay only this category; repeatable")
    parser.add_argument(
        "--repetitions", type=int, choices=(1, 2, 3), default=1, help="Calls per case, default 1"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="New JSON result file, required with --run; existing files are preserved",
    )
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    if args.run and (not args.model_config_id or not args.output):
        parser.error("--run requires --model-config-id and --output")
    if args.run and args.results:
        parser.error("use --run or --results, not both")
    if not args.run and (args.model_config_id or args.output or args.role or args.category):
        parser.error("--model-config-id, --output, --role and --category require explicit --run")
    results = json.loads(args.results.read_text(encoding="utf-8")) if args.results else []
    if args.run:
        try:
            results = asyncio.run(
                run_replays(args.model_config_id, args.limit, args.repetitions, args.output,
                            roles=args.role, categories=args.category)
            )
        except (OSError, ValueError) as exc:
            parser.error(
                str(exc)
                if isinstance(exc, ValueError)
                else "OUTPUT_FILE_UNAVAILABLE: select a new writable output path"
            )
    reviews = json.loads(args.reviews.read_text(encoding="utf-8")) if args.reviews else []
    print(json.dumps(compare(results, reviews), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
