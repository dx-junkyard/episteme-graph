"""IK-1192: 学習チャットの根拠の採用を、上位 K 件が問いの答えを含むかの fast の判定で決める。

固定する事実:

- 判定の出力 ``[番号] yes/no`` を読む（欠け・矛盾・範囲外は形式の誤り）。
- 判定にかけるのは類似度の上位 K 件だけ。yes の行だけ採用し、no・判定外の行は採用しない。
- 本文は 1 件 ``max_chars``（既定 2400）字まで。各抜粋に論文の題、焦点の論文の題と「この研究」の指す先を書く。
- 失敗・時間切れ・形式の誤り・設定で無効 → 従来の下限 ``score >= 0.30``（``rule="floor_fallback"``）。
- 候補が無ければ LLM を呼ばない。``prefer_focus(adopted_ids=...)`` は採用の集合で並べ替え・除外する。
- feature ``learning:chat_adoption_judge`` は fast tier に解決し、learning_chat の場面の行に引きずられない。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core import retrieval_adoption as ra  # noqa: E402
from core import llm_policy  # noqa: E402
from core.focus_document import prefer_focus  # noqa: E402
from core.llm_usage.context import current_usage_context  # noqa: E402
from core.llm_usage.schema import KNOWN_FEATURES  # noqa: E402

FOCUS = "doc-focus"
OTHER = "doc-other"


def _row(i: str, score: float, doc: str = FOCUS, text: str | None = None, by: str = "summary_ja") -> dict:
    return {
        "id": i, "document_id": doc, "score": score, "matched_by": by,
        "text": text if text is not None else f"本文 {i}",
        "source_title": "焦点の論文の題" if doc == FOCUS else "別の論文の題",
    }


def _gen(output, seen: dict | None = None):
    def _fake(messages, timeout):
        if seen is not None:
            seen["messages"] = messages
            seen["timeout"] = timeout
            seen["feature"] = current_usage_context().feature
            seen["calls"] = seen.get("calls", 0) + 1
        if isinstance(output, Exception):
            raise output
        return output
    return _fake


def _select(rows, output, **kw):
    seen: dict = {}
    kw.setdefault("enabled", True)
    kw.setdefault("k", 5)
    kw.setdefault("max_chars", 2400)
    res = ra.select_adopted_chunks("この研究の第3段階は？", rows, focus_doc_ids=[FOCUS], generate=_gen(output, seen), **kw)
    return res, seen


class TestParse:
    def test_strict_lines(self):
        assert ra.parse_verdicts("[1] yes\n[2] no\n[3] YES", 3) == ["yes", "no", "yes"]

    def test_tolerant_spacing_colon_and_japanese(self):
        assert ra.parse_verdicts("[ 1 ]: yes\n[2]：いいえ\n[3] はい", 3) == ["yes", "no", "yes"]

    def test_missing_index_is_format_error(self):
        assert ra.parse_verdicts("[1] yes\n[3] no", 3) is None

    def test_out_of_range_is_format_error(self):
        assert ra.parse_verdicts("[1] yes\n[2] no\n[4] yes", 2) is None

    def test_contradiction_is_format_error(self):
        assert ra.parse_verdicts("[1] yes\n[1] no", 1) is None

    def test_empty_or_prose(self):
        assert ra.parse_verdicts("", 1) is None
        assert ra.parse_verdicts("どれも答えを含みません", 2) is None

    def test_duplicate_same_verdict_ok(self):
        assert ra.parse_verdicts("[1] yes\n[1] yes\n[2] no", 2) == ["yes", "no"]


class TestSelect:
    def test_yes_rows_adopted_regardless_of_score(self):
        rows = [_row("a", 0.25, by="text"), _row("b", 0.55), _row("c", 0.20)]
        res, seen = _select(rows, "[1] no\n[2] no\n[3] yes")
        # 判定は類似度の順（b, a, c）に番号を振る
        assert [j["id"] for j in res.judged] == ["b", "a", "c"]
        assert res.adopted_ids == ["c"]
        assert res.rule == "judge" and res.error is None and res.k == 3
        assert res.judged[2] == {"id": "c", "score": 0.2, "matched_by": "summary_ja", "verdict": "yes"}
        assert seen["calls"] == 1

    def test_all_no_adopts_nothing(self):
        rows = [_row("a", 0.56), _row("b", 0.55)]
        res, _ = _select(rows, "[1] no\n[2] no")
        assert res.adopted_ids == [] and res.rule == "judge"

    def test_only_top_k_are_judged(self):
        rows = [_row(str(i), 0.5 - i * 0.01) for i in range(8)]
        res, seen = _select(rows, "\n".join(f"[{i}] yes" for i in range(1, 4)), k=3)
        assert res.k == 3 and res.adopted_ids == ["0", "1", "2"]
        assert "[4]" not in seen["messages"][1]["content"]

    def test_text_trimmed_to_max_chars(self):
        long = "あ" * 2400 + "ここは切れる"
        res, seen = _select([_row("a", 0.4, text=long)], "[1] yes")
        user = seen["messages"][1]["content"]
        assert "あ" * 2400 in user and "ここは切れる" not in user
        _, seen2 = _select([_row("a", 0.4, text=long)], "[1] yes", max_chars=1200)
        assert "あ" * 1201 not in seen2["messages"][1]["content"]

    def test_default_max_chars_is_2400(self):
        assert ra.DEFAULT_MAX_CHARS == 2400 and ra.DEFAULT_K == 5

    def test_titles_and_focus_in_prompt(self):
        rows = [_row("a", 0.4), _row("b", 0.35, doc=OTHER)]
        _, seen = _select(rows, "[1] yes\n[2] no")
        user = seen["messages"][1]["content"]
        assert "[1] 論文『焦点の論文の題』（焦点の論文）" in user
        assert "[2] 論文『別の論文の題』\n" in user
        assert "焦点の論文）は『焦点の論文の題』" in user and "「この研究」" in user
        assert "質問: この研究の第3段階は？" in user
        assert "`[番号] yes` または `[番号] no`" in user

    def test_explicit_focus_title(self):
        _, seen = _select([_row("a", 0.4, doc=OTHER)], "[1] no", focus_title="明示の題")
        assert "『明示の題』" in seen["messages"][1]["content"]

    def test_no_focus_title_line_without_focus_rows(self):
        res = ra.select_adopted_chunks(
            "q", [_row("a", 0.4, doc=OTHER)], focus_doc_ids=[], enabled=True, k=5, max_chars=100,
            generate=_gen("[1] yes"),
        )
        assert res.adopted_ids == ["a"]

    def test_usage_is_attributed_to_judge_feature(self):
        _, seen = _select([_row("a", 0.4)], "[1] yes")
        assert seen["feature"] == "learning:chat_adoption_judge"

    def test_no_candidates_no_call(self):
        res, seen = _select([], AssertionError("呼ばない"))
        assert res.adopted_ids == [] and res.rule == "judge" and res.k == 0 and "calls" not in seen


class TestFallback:
    ROWS = [_row("a", 0.31), _row("b", 0.29), _row("c", 0.45, doc=OTHER)]

    def test_exception_falls_back_to_floor(self):
        res, _ = _select(self.ROWS, RuntimeError("boom"))
        assert res.rule == "floor_fallback" and res.error == "RuntimeError"
        assert res.adopted_ids == ["a", "c"]

    def test_format_error_falls_back(self):
        res, _ = _select(self.ROWS, "[1] yes")
        assert res.rule == "floor_fallback" and res.error == "format" and res.adopted_ids == ["a", "c"]

    def test_timeout_falls_back(self):
        def _slow(messages, timeout):
            time.sleep(0.5)
            return "[1] yes\n[2] yes\n[3] yes"
        res = ra.select_adopted_chunks(
            "q", self.ROWS, focus_doc_ids=[FOCUS], enabled=True, k=5, max_chars=100, generate=_slow, timeout_s=0.05,
        )
        assert res.rule == "floor_fallback" and res.error == "timeout" and res.adopted_ids == ["a", "c"]

    def test_disabled_returns_floor_without_call(self):
        res, seen = _select(self.ROWS, AssertionError("呼ばない"), enabled=False)
        assert res.rule == "floor_fallback" and res.error == "disabled" and res.adopted_ids == ["a", "c"]
        assert "calls" not in seen

    def test_disabled_by_setting(self, monkeypatch):
        # conftest のテスト既定は CHAT_ADOPTION_JUDGE=false
        res = ra.select_adopted_chunks("q", self.ROWS, focus_doc_ids=[FOCUS], generate=_gen(AssertionError("x")))
        assert res.rule == "floor_fallback" and res.error == "disabled"

    def test_setting_k_and_chars(self, monkeypatch):
        from core.config import get_settings
        s = get_settings()
        monkeypatch.setattr(s, "chat_adoption_judge", True)
        monkeypatch.setattr(s, "chat_adoption_judge_k", 2)
        monkeypatch.setattr(s, "chat_adoption_judge_max_chars", 10)
        seen: dict = {}
        res = ra.select_adopted_chunks(
            "q", [_row("a", 0.5, text="x" * 50), _row("b", 0.4), _row("c", 0.3)],
            focus_doc_ids=[FOCUS], generate=_gen("[1] yes\n[2] no", seen),
        )
        assert res.k == 2 and res.adopted_ids == ["a"]
        assert "x" * 11 not in seen["messages"][1]["content"]

    def test_log_shape(self):
        res, _ = _select([_row("a", 0.4)], "[1] yes")
        log = res.as_log()
        assert set(log) == {"rule", "k", "judged", "adopted", "latency_ms", "error"}
        assert log["rule"] == "judge" and log["adopted"] == ["a"] and isinstance(log["latency_ms"], int)


class TestPreferFocusWithAdoptedIds:
    def test_adopted_set_replaces_floor(self):
        rows = [_row("off", 0.60, doc=OTHER), _row("f1", 0.25), _row("f2", 0.50)]
        # 判定で f1 だけ採用 → 類似度が低くても f1 が先頭（不採用の行は焦点を先に）。
        # 焦点の採用行の最良（0.25）より類似度の高い焦点外の行は残る（FD3）。
        out = prefer_focus(rows, [FOCUS], adopted_ids=["f1"])
        assert [r["id"] for r in out] == ["f1", "f2", "off"]

    def test_off_focus_dropped_when_not_higher(self):
        rows = [_row("off", 0.30, doc=OTHER), _row("f1", 0.50)]
        out = prefer_focus(rows, [FOCUS], adopted_ids=["f1"])
        assert [r["id"] for r in out] == ["f1"]

    def test_nothing_adopted_keeps_all(self):
        rows = [_row("off", 0.60, doc=OTHER), _row("f1", 0.50)]
        out = prefer_focus(rows, [FOCUS], adopted_ids=[])
        assert [r["id"] for r in out] == ["f1", "off"]

    def test_default_still_uses_floor(self):
        rows = [_row("off", 0.31, doc=OTHER), _row("f1", 0.29)]
        out = prefer_focus(rows, [FOCUS])
        assert [r["id"] for r in out] == ["off", "f1"]


class TestPolicy:
    def test_feature_registered_and_fast(self):
        assert "learning:chat_adoption_judge" in KNOWN_FEATURES
        assert llm_policy.scene_for_feature("learning:chat_adoption_judge") == "learning_chat"
        resolved = llm_policy.resolve_scene_model("learning:chat_adoption_judge")
        from core.config import get_settings
        assert resolved.model == get_settings().llm_fast_model
        assert resolved.source == llm_policy.SOURCE_TIER_DEFAULT
