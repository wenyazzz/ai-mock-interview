"""Natural editing must preserve each source clause's facts and uncertainty."""

from app.model_registry import InterviewTurn
from app.modules.interviews.domain.rewrites import grounded_rewrite


def answer(identifier, content, revision=1):
    turn = InterviewTurn(id=identifier, seq=1, kind="answer", content=content)
    turn.revision = revision
    return turn


def segment(text, source, quote=None):
    return {
        "text": text,
        "source_refs": [
            {"turn_id": source.id, "revision": source.revision, "quote": quote or source.content}
        ],
    }


def test_reorganizes_and_compresses_actual_chain_with_sentence_sources():
    implementation = answer("a", "嗯，我这边负责的是接口，使用了 PostgreSQL。")
    status = answer("b", "测试这块还没做完。", 2)
    result = grounded_rewrite(
        {
            "rewrite_segments": [
                segment("我负责接口，采用了 PostgreSQL。", implementation),
                segment("测试尚未完成。", status),
            ]
        },
        [implementation, status],
    )
    assert result["status"] == "verified_reorganization"
    assert result["text"] == "我负责接口，采用了 PostgreSQL。\n\n测试尚未完成。"
    assert result["segments"][1]["source_refs"][0]["revision"] == 2


def test_rejects_clipped_negation_invented_metric_and_personal_contribution():
    source = answer("a", "团队负责缓存，我只负责接口，目前尚未上线。", 2)
    bad = [
        segment("我负责缓存。", source),
        segment("响应时间降低 30%。", source),
        segment("已上线。", source, "上线"),
        {
            "text": "团队负责缓存。",
            "source_refs": [{"turn_id": "a", "revision": 1, "quote": source.content}],
        },
    ]
    result = grounded_rewrite({"rewrite_segments": bad}, [source])
    assert result["status"] == "source_excerpt_fallback"
    assert "[待补充：" in result["text"] and "尚未上线" in result["text"]
    assert "30%" not in result["text"]
