import copy
import json
from collections import defaultdict
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from app.core import database
from app.integrations.llm import gateway as gateway_module
from app.modules.model_config import service as model_config
from evals import replay_technical as replay


def corpus():
    return json.loads(replay.CORPUS.read_text(encoding="utf-8"))


def test_agent_corpus_covers_categories_labels_and_two_round_context():
    cases = corpus()
    assert len({case["id"] for case in cases}) == len(cases)
    agent = [case for case in cases if case["role"] == "agent"]
    assert len(agent) >= 12
    labels = defaultdict(set)
    contextual_categories = set()
    for case in agent:
        labels[case["category"]].add(case["proposed_correctness"])
        assert case["source_kind"] == "synthetic" and case["human_review"] is None
        if case.get("topic_history"):
            assert [turn["role"] for turn in case["topic_history"]] == ["interviewer", "candidate"]
            assert case["current_question"] and case["answer"]
            contextual_categories.add(case["category"])
    required = {"tool_results", "context_state", "error_recovery", "evaluation"}
    assert required <= labels.keys()
    assert required <= contextual_categories
    assert all(values == {"correct", "incorrect", "unknown"} for values in labels.values())


def test_sampling_balances_roles_and_categories_and_retains_all_cases():
    cases = corpus()
    selected = replay.select_cases(cases, 10)
    assert {case["role"] for case in selected[:2]} == {"agent", "backend"}
    for role in ("agent", "backend"):
        assert len({case["category"] for case in selected if case["role"] == role}) == 5
    assert replay.select_cases(cases, 3) == selected[:3]
    all_cases = replay.select_cases(cases, len(cases) + 10)
    assert {case["id"] for case in all_cases} == {case["id"] for case in cases}
    assert len(all_cases) == len(cases)
    filtered = replay.select_cases(cases, 20, roles=["agent"], categories=["evaluation"])
    assert len(filtered) == 3
    assert all(case["role"] == "agent" and case["category"] == "evaluation" for case in filtered)


@pytest.mark.parametrize("options", [
    {"limit": 0}, {"limit": -1}, {"limit": 3, "roles": ["missing"]},
    {"limit": 3, "categories": ["missing"]},
    {"limit": 3, "roles": ["agent"], "categories": ["fundamentals"]},
])
def test_sampling_rejects_invalid_or_empty_selections(options):
    with pytest.raises(ValueError):
        replay.select_cases(corpus(), **options)


def test_payload_uses_current_question_and_history_without_label_leakage():
    case = next(case for case in corpus() if case["id"] == "agent_context_version")
    before = copy.deepcopy(case)
    payload = replay.replay_payload(case)
    assert payload["topic_history"] == case["topic_history"]
    assert payload["question"] == payload["current_question"] == case["current_question"]
    assert payload["topic"]["seed_question"] == case["current_question"]
    assert "context_state" in payload["topic"]["capability_ids"]
    assert payload["knowledge_cards"]
    assert all(card["role"] == "agent" for card in payload["knowledge_cards"])
    assert not {"proposed_correctness", "expected_behavior", "human_review"} & payload.keys()
    payload["topic_history"][0]["content"] = "changed locally"
    assert case == before
    legacy = replay.replay_payload(corpus()[0])
    assert legacy["topic_history"] == []
    assert legacy["question"] == corpus()[0]["question"]


def test_comparison_reports_unique_coverage_and_reviewed_replay_denominators(tmp_path, monkeypatch):
    cases = [{"id": case_id, "role": role, "category": "evaluation"}
             for role, case_ids in (("backend", ["b1", "b2"]), ("agent", ["a1", "a2", "a3"]))
             for case_id in case_ids]
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(cases))
    monkeypatch.setattr(replay, "CORPUS", path)
    reviews = [{"case_id": case_id, "reviewer": "reviewer", "technical_correctness": label}
               for case_id, label in (("b1", "correct"), ("a1", "correct"),
                                      ("a2", "correct"), ("a2", "incorrect"), ("a3", "unknown"))]
    reviews.append({"case_id": [], "reviewer": "reviewer", "technical_correctness": "correct"})
    results = [
        {"case_id": "b1", "technical_correctness": "correct"},
        {"case_id": "b1", "technical_correctness": "correct"},
        {"case_id": "a1", "technical_correctness": "incorrect"},
        {"case_id": "a2", "technical_correctness": "correct"},
        {"case_id": "a3", "technical_correctness": "unknown", "status": "failed"},
        {"case_id": "a3", "technical_correctness": "not_a_label"},
        {"case_id": "a3", "technical_correctness": ["correct"]},
        {"case_id": "not_in_corpus", "technical_correctness": "correct"},
    ]
    result = replay.compare(results, reviews)
    assert result["agreement"] == {"numerator": 2, "denominator": 3, "ratio": 2 / 3}
    assert result["coverage"] == {"numerator": 3, "denominator": 5, "ratio": 3 / 5}
    assert result["reviewer_disagreements"] == ["a2"]
    backend = result["by_role"]["backend"]
    assert backend["agreement"] == {"numerator": 2, "denominator": 2, "ratio": 1}
    assert backend["coverage"] == {"numerator": 1, "denominator": 2, "ratio": 0.5}
    agent = result["by_role"]["agent"]
    assert agent["agreement"] == {"numerator": 0, "denominator": 1, "ratio": 0}
    assert agent["coverage"] == {"numerator": 2, "denominator": 3, "ratio": 2 / 3}
    assert agent["comparison_coverage"] == {"numerator": 1, "denominator": 3, "ratio": 1 / 3}
    assert agent["attempted_coverage"]["numerator"] == 3
    assert agent["by_category"]["evaluation"]["corpus_size"] == 3
    uncovered = replay.compare(results[:2], reviews)["by_role"]["agent"]
    assert uncovered["agreement"] == {"numerator": 0, "denominator": 0, "ratio": None}
    assert uncovered["coverage"] == {"numerator": 0, "denominator": 3, "ratio": 0}
    unreviewed = replay.compare(results, [])
    assert unreviewed["agreement"]["denominator"] == 0
    assert unreviewed["agreement"]["ratio"] is None
    assert unreviewed["evaluation_scope"] == "judge_only"
    assert unreviewed["follow_up_generation_evaluated"] is False
    assert unreviewed["human_calibration_complete"] is False


@pytest.mark.asyncio
async def test_replay_delivers_two_round_context_to_judge_request(tmp_path, monkeypatch):
    cases = [case for case in corpus() if case["id"] in
             ("agent_tool_business_error", "agent_eval_denominator")]
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(cases, ensure_ascii=False))
    monkeypatch.setattr(replay, "CORPUS", path)
    config = {"id": "fixture-judge", "preset": "openai", "model": "fixture-model", "version": 1,
              "base_url": "https://provider.invalid/v1", "api_key_enc": "",
              "context_window": 32768, "supports_json": True}

    class Session:
        async def get(self, model, identifier):
            assert identifier == config["id"]
            return SimpleNamespace(preset="openai")

    @asynccontextmanager
    async def session():
        yield Session()

    monkeypatch.setattr(database, "async_session", session)
    monkeypatch.setattr(model_config, "config_snapshot", lambda model: config)
    actual_client = httpx.AsyncClient
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "technical_correctness": "unknown", "intent": "answer", "suggested_action": "next",
        })}}], "usage": {"prompt_tokens": 100, "completion_tokens": 20}})

    monkeypatch.setattr(gateway_module.httpx, "AsyncClient", lambda *args, **kwargs:
                        actual_client(*args, transport=httpx.MockTransport(respond), **kwargs))
    output = tmp_path / "results.json"
    results = await replay.run_replays(config["id"], 10, 1, output, roles=["agent"])
    assert len(requests) == len(results) == 2
    selected = replay.select_cases(cases, 10, roles=["agent"])
    for case, body, row in zip(selected, requests, results, strict=True):
        content = body["messages"][1]["content"]
        assert case["current_question"] in content
        assert all(turn["content"] in content for turn in case["topic_history"])
        assert "topic_history" in content and "current_question" in content
        assert "proposed_correctness" not in content and "expected_behavior" not in content
        assert row["status"] == "ok"
        assert row["task"] == "judge" and row["evaluation_scope"] == "judge_only"
        assert row["topic_history_messages"] == 2
        assert row["role"] == "agent" and row["category"] == case["category"]
        assert row["input_tokens"] == 100 and row["output_tokens"] == 20
        assert case["answer"] not in output.read_text()
        assert all(turn["content"] not in output.read_text() for turn in case["topic_history"])
    with pytest.raises(FileExistsError):
        await replay.run_replays(config["id"], 10, 1, output)
    assert len(requests) == 2
