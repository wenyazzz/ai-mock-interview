"""A prompt upgrade invalidates report caches without rewriting historical snapshots."""

import copy
import json

import httpx
from sqlalchemy import select
from test_evidence_versions import saved_interview

from app.integrations.llm.prompt_versions import PROMPT_VERSIONS
from app.model_registry import ReportSnapshot
from app.modules.reports.service import generate_report


async def test_old_report_uses_current_prompt_without_reusing_or_rewriting_v5_snapshot(
    client, db, admin, monkeypatch
):
    interview, _, report = await saved_interview(db, admin)
    reporter = {
        "id": "same-reporter",
        "version": 1,
        "preset": "custom",
        "model": "synthetic-model",
        "base_url": "https://provider.invalid/v1",
        "api_key_enc": "",
        "supports_json": True,
    }
    interview.model_routes_snapshot = {
        **interview.model_routes_snapshot,
        "reporter": reporter,
    }
    interview.prompt_versions = {"reporter": "v5", "judge": "v5"}
    await db.commit()
    calls = []

    def provider(request):
        body = json.loads(request.content)
        raw = body["messages"][1]["content"]
        payload = json.loads(raw.split("<candidate_data>\n", 1)[1].rsplit("\n</candidate_data>", 1)[0])
        calls.append(payload["topic"]["id"])
        answer = payload["answers"][0]
        result = {"assessments": [{
            "point_id": payload["points"][0]["id"],
            "turn_id": answer["id"],
            "revision": answer["revision"],
            "evidence_status": "sufficient",
            "quote": answer["content"],
            "reason": "有具体行动和验证依据。",
            "score": 70,
        }]}
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(result)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        })

    actual_client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.integrations.llm.gateway.httpx.AsyncClient",
        lambda **kwargs: actual_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    current_version = PROMPT_VERSIONS["reporter"]
    # Generate the old fingerprint through the production path, without duplicating
    # its hashing algorithm. Only the prior runtime prompt version is simulated.
    with monkeypatch.context() as old_runtime:
        old_runtime.setitem(PROMPT_VERSIONS, "reporter", "v5")
        await generate_report(interview.id)

    await db.refresh(report)
    old_snapshot = await db.scalar(select(ReportSnapshot).where(
        ReportSnapshot.report_id == report.id, ReportSnapshot.revision == 1,
    ))
    assert report.status == "ready", report.error
    assert len(calls) == 2
    assert old_snapshot.config_snapshot["prompt_versions"]["reporter"] == "v5"
    assert old_snapshot.payload["evaluator_version"].endswith("/reporter:v5")
    old_payload = copy.deepcopy(old_snapshot.payload)
    old_config = copy.deepcopy(old_snapshot.config_snapshot)
    old_evidence_versions = copy.deepcopy(old_snapshot.evidence_versions)

    response = await client.post(f"/api/v1/interviews/{interview.id}/report/reevaluate", json={})
    assert response.status_code == 200, response.text
    await generate_report(interview.id, expected_revision=2)

    await db.refresh(interview)
    await db.refresh(report)
    await db.refresh(old_snapshot)
    new_snapshot = await db.scalar(select(ReportSnapshot).where(
        ReportSnapshot.report_id == report.id, ReportSnapshot.revision == 2,
    ))
    assert report.status == "ready", report.error
    assert len(calls) == 4, "The v5 cache must be reevaluated after the prompt upgrade"
    assert calls[:2] == calls[2:]
    assert interview.model_routes_snapshot["reporter"] == reporter
    assert interview.prompt_versions == {"reporter": current_version, "judge": "v5"}
    expected_evaluator = f"same-reporter:v1/reporter:{current_version}"
    assert report.evaluator_version == expected_evaluator
    assert new_snapshot.payload["evaluator_version"] == expected_evaluator
    assert new_snapshot.config_snapshot["prompt_versions"]["reporter"] == current_version
    assert old_snapshot.payload == old_payload
    assert old_snapshot.config_snapshot == old_config
    assert old_snapshot.evidence_versions == old_evidence_versions
