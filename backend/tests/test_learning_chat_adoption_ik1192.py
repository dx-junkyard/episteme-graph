"""IK-1192: 学習チャットの本体 RAG の採用を、fast の判定（上位 K 件が答えを含むか）で決める配線。

固定する事実（DB・実 LLM なし。判定は差し替え）:

- 判定の yes の行だけが出典（``sources``）・文脈の ``[出典N]`` になる。類似度が下限 0.30 未満でも yes なら採用、
  0.30 以上でも no なら採用しない（``chat_context`` の chunks には ``retrieved`` として残る）。
- 判定が何も採用しなければ出典は 0 件で、文脈は「直接関連する教材セクションは見つかりませんでした」。
- 判定の失敗は従来の下限 0.30 に落ちる（``rule = floor_fallback``）。
- ``chat_context`` ログに ``adoption``（rule・k・judged・latency_ms・error）を残す。
- 判定の問いは学生の発話（検索語を添える前）。
"""

from __future__ import annotations

import functools
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _p in (str(BACKEND), str(BACKEND / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import routes.learning as learning_mod  # noqa: E402
import core.llm_policy as llm_policy_mod  # noqa: E402
from core import retrieval_adoption  # noqa: E402
from core.llm_worker.cost_gate import CostGate  # noqa: E402
from schemas import LearningChatRequest  # noqa: E402


CURRENT_USER = {
    "id": "11111111-1111-1111-1111-111111111111",
    "username": "student",
    "email": "student@test.local",
    "role": "STUDENT",
}
#: 一次判定が DOMAIN_RAG を決める問い（分類の LLM を呼ばない）。
Q = "この論文の第3段階の定理を教えてください"


def _course_data() -> dict:
    return {
        "id": "course-1", "title": "テストコース", "domain": "テスト分野", "chapters": [],
        "topics": [{"id": "topic-1", "title": "テストトピック", "chapter_index": 0, "prerequisites": []}],
        "concepts": [], "sources": [],
    }


@pytest.fixture
def chat_env(monkeypatch):
    settings = SimpleNamespace(
        learning_chat_max_calls_per_day=300, learning_chat_llm_model="",
        llm_analysis_model="analysis-model-x", llm_fast_model="fast-model-x",
    )
    monkeypatch.setattr(learning_mod, "get_settings", lambda: settings)
    monkeypatch.setattr(llm_policy_mod, "get_settings", lambda: settings)
    monkeypatch.setattr(learning_mod, "_learning_chat_cost_gate", CostGate())
    monkeypatch.setattr(learning_mod, "get_course_data", lambda user_id, course_id: _course_data())
    queries: list[str] = []

    rows: list[dict] = []

    def _search(query, *a, **k):
        queries.append(query)
        return [dict(r) for r in rows]

    monkeypatch.setattr(learning_mod, "search_chunks_with_metadata", _search)
    for name in (
        "log_unanswered_query", "check_prerequisites", "_atlas_topic_attribution",
        "maybe_schedule_tension_mining", "maybe_schedule_anchor_mining",
    ):
        monkeypatch.setattr(learning_mod, name, lambda *a, **k: None)
    monkeypatch.setattr(learning_mod, "check_and_count_confirm_prompt", lambda *a, **k: False)
    monkeypatch.setattr(learning_mod, "list_visible_document_ids", lambda *a, **k: [])
    monkeypatch.setattr(learning_mod, "list_course_source_document_ids", lambda *a, **k: [])
    monkeypatch.setattr(learning_mod, "get_course_live_llm_models", lambda *a, **k: {})
    monkeypatch.setattr(learning_mod, "persist_chat_history", MagicMock(return_value={"user_message_id": "m"}))
    monkeypatch.setattr(learning_mod, "record_interest_trace", MagicMock(return_value="t"))
    monkeypatch.setattr(learning_mod, "detect_and_record_misconception", MagicMock(return_value=None))
    return SimpleNamespace(queries=queries, rows=rows)


def _set_llm(monkeypatch, classification):
    """1 回目（分類のプロンプト）に ``classification``、それ以外は本文を返す。呼び出し回数を数える。"""
    state = {"calls": 0, "classify_calls": 0}

    def _fake(**kwargs):
        state["calls"] += 1
        content = kwargs["messages"][0]["content"] if kwargs.get("messages") else ""
        if "分類ルート" in str(content):
            state["classify_calls"] += 1
            if isinstance(classification, Exception):
                raise classification
            return classification
        return "回答本体"

    monkeypatch.setattr(learning_mod, "generate_text", _fake)
    return state


def _chat_context(caplog) -> dict:
    for rec in caplog.records:
        msg = rec.getMessage()
        if msg.startswith("chat_context "):
            return json.loads(msg[len("chat_context "):])
    raise AssertionError("chat_context ログが無い")


def _ask(message: str, **extra):
    return learning_mod.learning_chat(
        "course-1", "topic-1", LearningChatRequest(message=message, history=[], **extra),
        current_user=CURRENT_USER,
    )



def _rows():
    return [
        {"id": "c-high", "document_id": "d1", "score": 0.52, "matched_by": "summary_ja", "text": "無関係だが近い本文",
         "source_title": "論文A", "tier": "source"},
        {"id": "c-low", "document_id": "d1", "score": 0.24, "matched_by": "text", "text": "第3段階は 3e-3 まで調整する",
         "source_title": "論文A", "tier": "out_of_source"},
        {"id": "c-mid", "document_id": "d2", "score": 0.33, "matched_by": "text", "text": "別の論文の本文",
         "source_title": "論文B", "tier": "source"},
    ]


def _judge(monkeypatch, output):
    seen: dict = {"calls": 0}

    def _gen(messages, timeout):
        seen["calls"] += 1
        seen["prompt"] = messages[1]["content"]
        if isinstance(output, Exception):
            raise output
        return output

    monkeypatch.setattr(
        learning_mod, "select_adopted_chunks",
        functools.partial(retrieval_adoption.select_adopted_chunks, enabled=True, k=5, max_chars=2400, generate=_gen),
    )
    return seen


def _llm(monkeypatch):
    seen: dict = {"messages": None}

    def _fake(**kwargs):
        seen["messages"] = kwargs.get("messages")
        return "回答本体"

    monkeypatch.setattr(learning_mod, "generate_text", _fake)
    return seen


def _cited(ctx) -> list[str]:
    """文脈に番号付き出典として入ったチャンク（応答の sources は回答が引用したものだけに絞られる）。"""
    return sorted(c["chunk_id"] for c in ctx["chunks"] if c.get("cited_number") is not None)


def _all_text(messages) -> str:
    return "\n".join(str(m.get("content")) for m in (messages or []))


class TestAdoptionWiring:
    def test_judge_yes_rows_become_sources(self, chat_env, monkeypatch, caplog):
        chat_env.rows.extend(_rows())
        seen = _judge(monkeypatch, "[1] no\n[2] no\n[3] yes")  # 類似度の順: c-high, c-mid, c-low
        llm = _llm(monkeypatch)
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            res = _ask(Q)
        assert seen["calls"] == 1 and f"質問: {Q}" in seen["prompt"]
        ctx = _chat_context(caplog)
        assert _cited(ctx) == ["c-low"]
        assert ctx["adoption"]["rule"] == "judge" and ctx["adoption"]["k"] == 3
        assert [j["verdict"] for j in ctx["adoption"]["judged"]] == ["no", "no", "yes"]
        assert ctx["adoption"]["adopted"] == ["c-low"]
        by_id = {c["chunk_id"]: c for c in ctx["chunks"]}
        assert set(by_id) == {"c-high", "c-mid", "c-low"}
        assert by_id["c-high"].get("cited_number") is None and by_id["c-low"].get("cited_number") is not None
        text = _all_text(llm["messages"])
        assert "第3段階は 3e-3 まで調整する" in text and "無関係だが近い本文" not in text

    def test_nothing_adopted_gives_no_sources(self, chat_env, monkeypatch, caplog):
        chat_env.rows.extend(_rows())
        _judge(monkeypatch, "[1] no\n[2] no\n[3] no")
        llm = _llm(monkeypatch)
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            res = _ask(Q)
        assert res.sources == []
        assert res.content_grounding == "model_generated"
        assert _cited(_chat_context(caplog)) == []
        text = _all_text(llm["messages"])
        assert "直接関連する教材セクションは見つかりませんでした" in text
        assert "無関係だが近い本文" not in text and "別の論文の本文" not in text and "3e-3" not in text
        # 採用 0 件は未踏（out_of_source）の扱い: 断定回避の順序ゲートが system に入る。
        assert "未踏ガード" in text
        assert _chat_context(caplog)["adoption"]["adopted"] == []

    def test_judge_failure_falls_back_to_floor(self, chat_env, monkeypatch, caplog):
        chat_env.rows.extend(_rows())
        _judge(monkeypatch, RuntimeError("boom"))
        _llm(monkeypatch)
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            res = _ask(Q)
        assert _cited(_chat_context(caplog)) == ["c-high", "c-mid"]
        ad = _chat_context(caplog)["adoption"]
        assert ad["rule"] == "floor_fallback" and ad["error"] == "RuntimeError"

    def test_disabled_setting_keeps_floor_without_judge_call(self, chat_env, monkeypatch, caplog):
        # conftest の既定（CHAT_ADOPTION_JUDGE=false）のまま: 判定を呼ばずに従来の下限。
        chat_env.rows.extend(_rows())
        _llm(monkeypatch)
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            res = _ask(Q)
        assert _cited(_chat_context(caplog)) == ["c-high", "c-mid"]
        assert _chat_context(caplog)["adoption"]["error"] == "disabled"

    def test_no_rows_no_judge_call(self, chat_env, monkeypatch, caplog):
        seen = _judge(monkeypatch, AssertionError("呼ばない"))
        _llm(monkeypatch)
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            res = _ask(Q)
        assert res.sources == [] and seen["calls"] == 0
        assert _chat_context(caplog)["adoption"]["k"] == 0
