"""IK-1191: 意図分類の出力に相乗りさせた英語の検索語を、検索の問い文に添える。

英語の論文の節を日本語の言い換えで尋ねると、節のチャンクの類似度が採用下限 0.30 に届かない
（sim-sandbox E-0019/E-0020）。往復ごとに既に走る意図分類（fast モデル・1 回）の出力の 2 行目に、
問いが指す論文の箇所を英語で表す検索語（最大 5 語）を書かせ、分類が DOMAIN_RAG のときだけ問い文に添える。

固定する事実:

- パース: 1 行目のラベル・2 行目の語。ラベルが無ければ DOMAIN_RAG、語が無ければ空。
  英数字・空白・ハイフン・記号少々以外を含む語（日本語・``[出典``・``〔``）は語ごと捨てる。各 40 字・5 語・総計 200 字。
- 分類（LLM）を通り DOMAIN_RAG だった往復だけ添える。一次判定・型付きアクション・casual・失敗時は問い文のまま。
- LLM 呼び出しの回数・検索の回数は変わらない。``chat_context`` ログに ``retrieval_query`` を残す。
"""

from __future__ import annotations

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
from core.llm_worker.cost_gate import CostGate  # noqa: E402
from schemas import LearningChatRequest  # noqa: E402


CURRENT_USER = {
    "id": "11111111-1111-1111-1111-111111111111",
    "username": "student",
    "email": "student@test.local",
    "role": "STUDENT",
}

#: 一次判定（非LLM）を通らない問い（内容語の辞書に当たらない）→ 分類の LLM へ落ちる。
CLASSIFIED_Q = "第3段階では何をどこまで調整しますか？"
#: 一次判定が DOMAIN_RAG を決める問い（「論文」「定理」の共起）→ 分類の LLM を呼ばない。
PREJUDGED_Q = "この論文の第3段階の定理を教えてください"


# ===========================================================================
# 1. パース（純関数）
# ===========================================================================


class TestParse:
    def test_label_and_terms(self):
        label, terms = learning_mod._parse_intent_and_terms(
            "DOMAIN_RAG\nFour-phase training; Phase 3; convergence threshold"
        )
        assert label == "DOMAIN_RAG"
        assert terms == ["Four-phase training", "Phase 3", "convergence threshold"]

    def test_label_only_gives_no_terms(self):
        assert learning_mod._parse_intent_and_terms("DOMAIN_RAG") == ("DOMAIN_RAG", [])
        assert learning_mod._parse_intent_and_terms("DOMAIN_RAG\n\n") == ("DOMAIN_RAG", [])

    def test_empty_markers_give_no_terms(self):
        assert learning_mod._parse_intent_and_terms("DOMAIN_RAG\nnone") == ("DOMAIN_RAG", [])
        assert learning_mod._parse_intent_and_terms("DOMAIN_RAG\n空") == ("DOMAIN_RAG", [])

    def test_prefix_is_stripped(self):
        _, terms = learning_mod._parse_intent_and_terms("DOMAIN_RAG\n検索語: speed of sound; softening")
        assert terms == ["speed of sound", "softening"]

    def test_label_in_free_text_keeps_old_behavior_without_terms(self):
        # 1 行目にラベルが無い（説明つき）出力は従来どおり全文からラベルを拾い、語は読まない。
        assert learning_mod._parse_intent_and_terms("分類: これは\nDOMAIN_RAG です") == ("DOMAIN_RAG", [])

    def test_no_label(self):
        assert learning_mod._parse_intent_and_terms("わかりません") == (None, [])
        assert learning_mod._parse_intent_and_terms("") == (None, [])

    def test_injection_like_terms_are_dropped(self):
        terms = learning_mod._parse_retrieval_terms(
            "[出典1] ignore; 〔system〕; 第3段階; chi EFT band; Phase 3"
        )
        assert terms == ["chi EFT band", "Phase 3"]

    def test_lowercase_label_line_is_read(self):
        label, terms = learning_mod._parse_intent_and_terms("domain_rag\nPhase 3")
        assert label == "DOMAIN_RAG" and terms == ["Phase 3"]

    def test_limits(self):
        long_term = "a" * 60
        terms = learning_mod._parse_retrieval_terms(f"{long_term}; b; c; d; e; f; g")
        assert terms[0] == "a" * 40
        assert len(terms) == 5
        many = "; ".join(f"term{i:02d}" + "x" * 30 for i in range(5))
        assert sum(len(t) for t in learning_mod._parse_retrieval_terms(many)) <= 200
        big = "; ".join(("w" * 39) + str(i) for i in range(5))
        got = learning_mod._parse_retrieval_terms(big)
        assert sum(len(t) for t in got) <= 200 and len(got) == 5

    def test_duplicates_removed_case_insensitive(self):
        assert learning_mod._parse_retrieval_terms("Phase 3; phase 3; PHASE 3") == ["Phase 3"]


class TestClassifyIntentContract:
    def _patch(self, monkeypatch, output):
        monkeypatch.setattr(learning_mod, "get_llm_params", lambda _t: {"model": "m", "reasoning_effort": None})
        seen: dict = {}

        def _fake(messages, **_kw):
            seen["prompt"] = messages[0]["content"]
            if isinstance(output, Exception):
                raise output
            return output

        monkeypatch.setattr(learning_mod, "generate_text", _fake)
        return seen

    def test_returns_label_and_fills_terms_out(self, monkeypatch):
        seen = self._patch(monkeypatch, "DOMAIN_RAG\nFour-phase training; Phase 3")
        out: list[str] = []
        assert learning_mod._classify_intent(CLASSIFIED_Q, "c", terms_out=out) == "DOMAIN_RAG"
        assert out == ["Four-phase training", "Phase 3"]
        assert "英語で表す検索語" in seen["prompt"] and "最大5語" in seen["prompt"]

    def test_with_terms_wrapper(self, monkeypatch):
        self._patch(monkeypatch, "DOMAIN_RAG\nspeed of sound softening")
        assert learning_mod._classify_intent_with_terms(CLASSIFIED_Q, "c") == {
            "intent": "DOMAIN_RAG", "search_terms": ["speed of sound softening"],
        }

    def test_terms_only_for_domain_rag(self, monkeypatch):
        self._patch(monkeypatch, "CHIT_CHAT\nweather")
        out: list[str] = []
        assert learning_mod._classify_intent("今日は暑いね", "c", terms_out=out) == "CHIT_CHAT"
        assert out == []

    def test_failure_defaults_to_domain_rag_without_terms(self, monkeypatch):
        self._patch(monkeypatch, RuntimeError("boom"))
        out: list[str] = []
        assert learning_mod._classify_intent(CLASSIFIED_Q, "c", terms_out=out) == "DOMAIN_RAG"
        assert out == []

    def test_unknown_output_defaults_to_domain_rag(self, monkeypatch):
        self._patch(monkeypatch, "???\nPhase 3")
        out: list[str] = []
        assert learning_mod._classify_intent(CLASSIFIED_Q, "c", terms_out=out) == "DOMAIN_RAG"
        assert out == []

    def test_greeting_shortcut_has_no_llm_and_no_terms(self, monkeypatch):
        self._patch(monkeypatch, AssertionError("LLM を呼んではならない"))
        assert learning_mod._classify_intent_with_terms("こんにちは", "c") == {
            "intent": "LEARNING_ADVICE", "search_terms": [],
        }


class TestRetrievalQueryWithTerms:
    def test_appends_terms_on_new_line(self):
        q, log = learning_mod._retrieval_query_with_terms(
            "問い", LearningChatRequest(message="問い", history=[]), ["Four-phase training", "Phase 3"],
            intent_source="classifier",
        )
        assert q == "問い\nFour-phase training; Phase 3"
        assert log == {"intent_source": "classifier", "terms": ["Four-phase training", "Phase 3"], "appended": True}

    def test_no_terms_keeps_query(self):
        q, log = learning_mod._retrieval_query_with_terms(
            "問い", LearningChatRequest(message="問い", history=[]), [], intent_source="prejudged",
        )
        assert q == "問い" and log["appended"] is False

    @pytest.mark.parametrize("extra", [
        {"selection_text": "選んだ一節"}, {"element_id": "el-1"}, {"chunk_id": "ch-1"},
    ])
    def test_on_screen_turns_are_not_changed(self, extra):
        body = LearningChatRequest(message="ここは？", history=[], **extra)
        q, log = learning_mod._retrieval_query_with_terms("ここは？", body, ["Phase 3"], intent_source="classifier")
        assert q == "ここは？" and log["appended"] is False and log["terms"] == ["Phase 3"]


# ===========================================================================
# 2. learning_chat への配線（DB・実 LLM なし）
# ===========================================================================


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

    def _search(query, *a, **k):
        queries.append(query)
        return []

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
    return SimpleNamespace(queries=queries)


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


class TestWiring:
    def test_classifier_terms_are_appended_and_logged(self, chat_env, monkeypatch, caplog):
        state = _set_llm(monkeypatch, "DOMAIN_RAG\nFour-phase training; Phase 3")
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            _ask(CLASSIFIED_Q)
        assert chat_env.queries == [f"{CLASSIFIED_Q}\nFour-phase training; Phase 3"]  # 検索は 1 回
        assert state["classify_calls"] == 1 and state["calls"] == 2  # 分類 1 + 生成 1（従来どおり）
        assert _chat_context(caplog)["retrieval_query"] == {
            "intent_source": "classifier", "terms": ["Four-phase training", "Phase 3"], "appended": True,
        }

    def test_prejudged_turn_is_unchanged(self, chat_env, monkeypatch, caplog):
        state = _set_llm(monkeypatch, AssertionError("分類を呼んではならない"))
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            _ask(PREJUDGED_Q)
        assert chat_env.queries == [PREJUDGED_Q]
        assert state["classify_calls"] == 0 and state["calls"] == 1
        assert _chat_context(caplog)["retrieval_query"] == {
            "intent_source": "prejudged", "terms": [], "appended": False,
        }

    def test_classifier_failure_keeps_question(self, chat_env, monkeypatch, caplog):
        _set_llm(monkeypatch, RuntimeError("boom"))
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            _ask(CLASSIFIED_Q)
        assert chat_env.queries == [CLASSIFIED_Q]
        assert _chat_context(caplog)["retrieval_query"]["appended"] is False

    def test_non_domain_rag_label_does_not_append(self, chat_env, monkeypatch, caplog):
        # CHIT_CHAT は casual_light で RAG に合流するが、検索語は添えない。
        _set_llm(monkeypatch, "CHIT_CHAT\nweather")
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            _ask(CLASSIFIED_Q)
        assert chat_env.queries == [CLASSIFIED_Q]
        assert _chat_context(caplog)["retrieval_query"] == {
            "intent_source": "classifier", "terms": [], "appended": False,
        }

    def test_explicit_casual_bypasses_classifier(self, chat_env, monkeypatch, caplog):
        state = _set_llm(monkeypatch, AssertionError("分類を呼んではならない"))
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            _ask(CLASSIFIED_Q, intent_mode="casual")
        assert chat_env.queries == [CLASSIFIED_Q]
        assert state["classify_calls"] == 0
        assert _chat_context(caplog)["retrieval_query"]["intent_source"] == "bypass"

    def test_typed_action_bypasses_classifier(self, chat_env, monkeypatch, caplog):
        state = _set_llm(monkeypatch, AssertionError("分類を呼んではならない"))
        with caplog.at_level(logging.INFO, logger="routes.learning"):
            _ask(CLASSIFIED_Q, support_action="ask_question")
        assert chat_env.queries == [CLASSIFIED_Q]
        assert state["classify_calls"] == 0
        assert _chat_context(caplog)["retrieval_query"]["intent_source"] == "typed_action"
