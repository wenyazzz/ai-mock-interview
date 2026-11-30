
"""Four targeted checks for calibrated depth reaching actual interview behavior."""

import copy
import json

from test_interview_flow import client as flow_client
from test_interview_flow import create_ready

from app.core.config import settings
from app.core.database import async_session
from app.integrations.llm.gateway import Gateway
from app.integrations.llm.prompt_versions import PROMPT_VERSIONS
from app.model_registry import Interview
from app.modules.interviews import service as interviews
from app.modules.interviews.domain.capabilities import (
    CONTENT_VERSION,
    build_capability_snapshot,
    enrich_plan,
    observe_capability_depth,
    select_next_topic,
)
from app.modules.interviews.domain.depth import (
    apply_question_depth,
    comparable_depth_profile,
    runtime_depth_plan,
    select_depth_probe,
)
from app.modules.interviews.domain.rules import build_plan, new_progress

client = flow_client


def calibrated(judge=None):
    return {"status": "human_calibrated", "automatic_depth_enabled": True, "calibration_version": "synthetic-fixture-only", "calibrated_capability_ids": ["data_access", "concurrency"], "judge": judge, "judge_prompt_version": PROMPT_VERSIONS["judge"]}


def plan():
    result = enrich_plan(build_plan("professional", 30, "standard", "后端", ["SQL", "异步", "API"]), {"strategy_version": "technical_v3", "title": "后端", "difficulty": "senior"})
    result["capability_snapshot"]["calibration"] = calibrated()
    return result


def test_local_review_record_is_scoped_frozen_and_disabled_on_mismatch(tmp_path, monkeypatch):
    path = tmp_path / "review.json"
    judge = {"id": "fixture-judge", "model": "fixture", "version": 2}
    record = {"schema_version": "depth_calibration_v1", "calibration_version": "synthetic-fixture-only", "content_version": CONTENT_VERSION, "status": "human_calibrated", "automatic_depth_enabled": True, "role": "backend", "recruitment_stages": ["campus"], "judge": judge, "reviewer": "automated-fixture-not-human", "reviewed_at": "2026-11-17T10:00:00+08:00", "sample_set_id": "synthetic-fixture", "reviewed_sample_count": 1, "calibrated_capability_ids": ["data_access"], "reviewed_card_versions": {"transaction_isolation": "2026-11-17.1"}}
    record["judge_prompt_version"] = PROMPT_VERSIONS["judge"]
    path.write_text(json.dumps(record))
    monkeypatch.setattr(settings, "depth_calibration_file", str(path))
    frozen = build_capability_snapshot({"title": "后端", "recruitment_stage": "campus"}, judge)
    assert frozen["calibration"]["automatic_depth_enabled"]
    changed_runtime = runtime_depth_plan({"capability_snapshot": frozen}, {**judge, "version": 3})
    assert not changed_runtime["capability_snapshot"]["calibration"]["automatic_depth_enabled"]
    assert frozen["calibration"]["record_sha256"]
    mismatch = build_capability_snapshot({"title": "后端", "recruitment_stage": "campus"}, {**judge, "version": 3})
    assert not mismatch["calibration"]["automatic_depth_enabled"]
    assert mismatch["calibration"]["reason"] == "judge_version_mismatch"
    record["judge_prompt_version"] = "v5"
    path.write_text(json.dumps(record))
    old_prompt = build_capability_snapshot({"title": "后端", "recruitment_stage": "campus"}, judge)
    assert not old_prompt["calibration"]["automatic_depth_enabled"]
    assert old_prompt["calibration"]["reason"] == "judge_prompt_version_mismatch"
    runtime = runtime_depth_plan({"capability_snapshot": {**frozen, "calibration": {**frozen["calibration"], "judge_prompt_version": "v5"}}}, judge)
    assert not runtime["capability_snapshot"]["calibration"]["automatic_depth_enabled"]
    record["judge_prompt_version"] = PROMPT_VERSIONS["judge"]
    record["reviewer"] = ""
    path.write_text(json.dumps(record))
    invalid = build_capability_snapshot({"title": "后端", "recruitment_stage": "campus"}, judge)
    assert not invalid["calibration"]["automatic_depth_enabled"]
    assert frozen["calibration"]["automatic_depth_enabled"]


def test_observations_update_only_asked_capability_and_never_raise_error_unknown_or_failure():
    topic = {"id": "t1", "capability_ids": ["data_access", "concurrency"]}
    state = {key: {"current_depth": "concept", "observations": []} for key in topic["capability_ids"]}
    question = {"primary_capability_id": "data_access", "actual_depth": "concept", "adapted": True}
    answer = {"intent": "answer", "technical_correctness": "correct", "observed_depth": "boundary_validation"}
    updated = observe_capability_depth(state, topic, answer, "junior", calibrated(), question_record=question, answer_id="a1")
    assert updated["data_access"]["current_depth"] == "application"
    assert updated["concurrency"]["current_depth"] == "concept"
    for override in ({"technical_correctness": "incorrect"}, {"technical_correctness": "unknown"}, {"intent": "skip"}, {"degraded": True}):
        stayed = observe_capability_depth(state, topic, {**answer, **override}, "senior", calibrated(), question_record=question)
        assert stayed["data_access"]["current_depth"] == "concept"
    assert observe_capability_depth(state, topic, answer, "senior", calibrated(), question_record=question, valid_answer=False)["data_access"]["current_depth"] == "concept"
    capped = observe_capability_depth(updated, topic, answer, "junior", calibrated(), question_record={**question, "actual_depth": "application"})
    assert capped["data_access"]["current_depth"] == "application"


def test_selection_and_followup_use_per_capability_depth_without_budget_reset():
    outline = plan()
    progress = new_progress(outline)
    candidates = [topic for topic in outline["topics"] if topic["type"] == "knowledge"][:2]
    candidates[0]["capability_ids"], candidates[1]["capability_ids"] = ["data_access"], ["concurrency"]
    for topic in outline["topics"]:
        progress["topics"][topic["id"]]["asked"] = topic not in candidates
    states = {"data_access": {"current_depth": "application", "observations": [{"question_depth": "application", "technical_correctness": "correct"}]}, "concurrency": {"current_depth": "concept", "observations": []}}
    selected, reason = select_next_topic(outline, progress, "", 1000, states, "senior")
    assert selected["id"] == candidates[1]["id"]
    assert reason["depth_evidence_gap"]
    states["data_access"]["current_depth"] = "tradeoff"
    source = candidates[0]
    before = copy.deepcopy(source)
    probe = select_depth_probe(outline, source, {"used_probe_ids": [], "addressed_probe_ids": []}, states, "senior", source["probe_points"][0])
    assert probe["depth"] == "tradeoff"
    actual, record = apply_question_depth(outline, source, states, "junior")
    assert record["actual_depth"] == "application"
    assert actual["seed_question"] != source["seed_question"]
    assert source == before
    assert actual["time_budget_sec"] == source["time_budget_sec"]
    profile = comparable_depth_profile({"question_depths": {"q2": record, "q1": record}, "capability_depth": states})
    assert profile == {"data_access": ["application"]}


def test_real_generation_payload_and_approved_question_record_use_clamped_depth(client, monkeypatch):
    iid = create_ready(client)
    client.portal.call(interviews.start_session, iid)
    payloads = []

    class CaptureGateway(Gateway):
        async def stream(self, config, task, payload):
            payloads.append(copy.deepcopy(payload))
            async for chunk in super().stream(config, task, payload):
                yield chunk

    monkeypatch.setattr(interviews, "Gateway", CaptureGateway)

    async def prepare_generation():
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            outline = copy.deepcopy(interview.outline)
            topic = next(t for t in outline["topics"] if t["type"] == "knowledge")
            topic["capability_ids"] = ["data_access"]
            judge = {key: interview.model_routes_snapshot["judge"][key] for key in ("id", "model", "version")}
            outline["capability_snapshot"]["calibration"] = calibrated(judge)
            interview.outline = outline
            cp = copy.deepcopy(interview.engine_checkpoint)
            cp.update(phase="topics", pending_action="interviewer", pending_topic_id=topic["id"], capability_depth={"data_access": {"current_depth": "boundary_validation", "observations": []}}, pending_generation={"action": "question", "kind": "question", "topic": topic, "fallback": topic["seed_question"]})
            interview.engine_checkpoint = cp
            await db.commit()
        await interviews.generate_pending(iid)
        async with async_session() as db:
            interview = await db.get(Interview, iid)
            return copy.deepcopy(interview.engine_checkpoint)

    cp = client.portal.call(prepare_generation)
    assert payloads
    assert payloads[-1]["question_depth"]["actual_depth"] == "application"
    assert "应用" in payloads[-1]["depth_instruction"]
    approved = cp["question_depths"][cp["current_turn_id"]]
    assert approved["actual_depth"] == "application"
    assert approved["primary_capability_id"] == "data_access"
    assert cp["question_text"] == payloads[-1]["topic"]["seed_question"]
