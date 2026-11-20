"""論文の図解（PV層）— 動画の演出（``core/visual_explainer/direction.py``）。

正本: ``docs/features/paper_visual_explainer_design.md`` §17.3。
固定すること: 文分割の往復（連結で元に戻る）・数式と小数点で割らない・表に無いキーを落とす・
emphasis は 1 枚に 1 つ・LLM の失敗は演出なしで degraded・wire モデルが閉じている・
beat の text は AI の文ではなく文分割の結果・FastAPI を import しない。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.visual_explainer import direction, store  # noqa: E402
from tests.guardrail_helpers import assert_source_does_not_import  # noqa: E402

PLATE_A = "550e8400-e29b-41d4-a716-446655440501"
PLATE_B = "550e8400-e29b-41d4-a716-446655440502"


def _row(plate_id, plate_type, spec, narration):
    return {
        "id": plate_id,
        "document_id": "doc",
        "status": "approved",
        "role": "visual_plate",
        "evidence": {"plate_type": plate_type, "spec": spec, "narration": narration, "order": 0, "title": "題"},
    }


def _rows():
    chain = {
        "nodes": [
            {"tag": "1", "name": "定義", "line": "量を定める"},
            {"tag": "2", "name": "近似", "line": "小さい項を落とす"},
            {"tag": "3", "name": "結果", "line": "関係が出る"},
        ]
    }
    glance = {"question": "何を問うか", "approach": "どうやるか", "finding": "何が分かったか"}
    return [
        _row(PLATE_A, "chain", chain, "まず量を定義します。次に小さい項を落とします。最後に関係が出ます。"),
        _row(PLATE_B, "glance", glance, "この論文は重力を問います。答えは整合性の関係です。"),
    ]


class TestSplitNarration:
    @pytest.mark.parametrize(
        "text",
        [
            "まず量を定義します。次に小さい項を落とします。最後に関係が出ます。",
            "値は 0.5 です。次へ進みます！本当でしょうか？",
            "式 $a = 0.5. b$ を使って計算します。その結果が出ます。",
            "First we define it. Then we drop the small term.\nFinally the relation appears!",
            "改行で\n区切られた\n文です。",
            "ええ。そうです。ここが大切なところです。",
            "末尾に句点が無い文",
            "  前後に空白がある文です。  ",
        ],
    )
    def test_round_trip(self, text):
        assert "".join(direction.split_narration(text)) == text

    def test_empty_is_empty(self):
        assert direction.split_narration("") == []
        assert direction.split_narration(None) == []  # type: ignore[arg-type]

    def test_splits_on_terminators(self):
        parts = direction.split_narration("まず量を定義します。次に小さい項を落とします。最後に関係が出ます。")
        assert parts == ["まず量を定義します。", "次に小さい項を落とします。", "最後に関係が出ます。"]

    def test_decimal_point_is_not_a_boundary(self):
        parts = direction.split_narration("値は 0.5 になると考えます。次の段階へ進みます。")
        assert parts[0] == "値は 0.5 になると考えます。"

    def test_math_is_not_split(self):
        parts = direction.split_narration("式 $x. y? z!$ をここで使います。その結果が出ます。")
        assert parts[0] == "式 $x. y? z!$ をここで使います。"
        assert len(parts) == 2

    def test_short_fragments_attach_to_previous(self):
        parts = direction.split_narration("ここが大切なところです。はい。次の話題に移ります。")
        assert parts == ["ここが大切なところです。はい。", "次の話題に移ります。"]


def _fake_llm(response):
    calls = []

    def fn(*, messages, response_format, **kwargs):
        calls.append({"messages": messages, "response_format": response_format, **kwargs})
        if isinstance(response, Exception):
            raise response
        return response

    return fn, calls


class TestBuildDirection:
    def test_valid_choices_become_beats(self):
        fn, calls = _fake_llm(
            {
                "beats": [
                    {"plate": 0, "sentence": 0, "focus": ["nodes/0"], "emphasis": False},
                    {"plate": 0, "sentence": 2, "focus": ["nodes/2", "nodes/1"], "emphasis": True},
                    {"plate": 1, "sentence": 1, "focus": ["finding"], "emphasis": True},
                ]
            }
        )
        rows = _rows()
        out, degraded = direction.build_direction(rows, user_id="u", document_id="d", structured_fn=fn)
        assert degraded is False
        assert len(calls) == 1
        assert calls[0]["response_format"] is direction.DirectionLLMWire
        assert out["version"] == 1
        plate0 = out["plates"][0]
        assert plate0["plate_id"] == PLATE_A
        assert plate0["narration_hash"] == store.narration_hash(rows[0]["evidence"]["narration"])
        assert [b["text"] for b in plate0["beats"]] == direction.split_narration(rows[0]["evidence"]["narration"])
        assert [b["focus"] for b in plate0["beats"]] == [["nodes/0"], [], ["nodes/2"]]
        assert [b["emphasis"] for b in plate0["beats"]] == [False, False, True]
        assert out["plates"][1]["beats"][1] == {
            "text": "答えは整合性の関係です。", "focus": ["finding"], "emphasis": True
        }

    def test_unknown_keys_and_out_of_range_are_dropped(self):
        fn, _ = _fake_llm(
            {
                "beats": [
                    {"plate": 0, "sentence": 0, "focus": ["nodes/9", "rows/0", "nodes/1"], "emphasis": False},
                    {"plate": 0, "sentence": 99, "focus": ["nodes/0"], "emphasis": True},
                    {"plate": 7, "sentence": 0, "focus": ["nodes/0"], "emphasis": True},
                ]
            }
        )
        out, degraded = direction.build_direction(_rows(), user_id="u", document_id="d", structured_fn=fn)
        assert degraded is False
        assert out["plates"][0]["beats"][0]["focus"] == ["nodes/1"]
        assert all(not b["emphasis"] for p in out["plates"] for b in p["beats"])

    def test_emphasis_is_at_most_one_per_plate(self):
        fn, _ = _fake_llm(
            {
                "beats": [
                    {"plate": 0, "sentence": 0, "focus": ["nodes/0"], "emphasis": True},
                    {"plate": 0, "sentence": 1, "focus": ["nodes/1"], "emphasis": True},
                    {"plate": 0, "sentence": 2, "focus": ["nodes/2"], "emphasis": True},
                ]
            }
        )
        out, _ = direction.build_direction(_rows(), user_id="u", document_id="d", structured_fn=fn)
        assert [b["emphasis"] for b in out["plates"][0]["beats"]] == [True, False, False]

    def test_focus_is_capped(self):
        fn, _ = _fake_llm(
            {"beats": [{"plate": 0, "sentence": 0, "focus": ["nodes/0", "nodes/1", "nodes/2"], "emphasis": False}]}
        )
        out, _ = direction.build_direction(_rows(), user_id="u", document_id="d", structured_fn=fn)
        assert len(out["plates"][0]["beats"][0]["focus"]) == direction.MAX_FOCUS_PER_BEAT

    @pytest.mark.parametrize("response", [RuntimeError("boom"), None, {"oops": 1}, "text"])
    def test_failure_is_no_direction_and_degraded(self, response):
        fn, _ = _fake_llm(response)
        rows = _rows()
        out, degraded = direction.build_direction(rows, user_id="u", document_id="d", structured_fn=fn)
        assert degraded is True
        assert all(b["focus"] == [] and b["emphasis"] is False for p in out["plates"] for b in p["beats"])
        assert [b["text"] for b in out["plates"][0]["beats"]] == direction.split_narration(
            rows[0]["evidence"]["narration"]
        )

    def test_ai_text_is_never_used(self):
        fn, _ = _fake_llm(
            {"beats": [{"plate": 0, "sentence": 0, "focus": ["nodes/0"], "emphasis": False, "text": "書き換え"}]}
        )
        out, _ = direction.build_direction(_rows(), user_id="u", document_id="d", structured_fn=fn)
        assert out["plates"][0]["beats"][0]["text"] == "まず量を定義します。"

    def test_no_targets_skips_llm(self):
        fn, calls = _fake_llm({"beats": []})
        rows = [_row(PLATE_A, "unknown_type", {}, "一つ目の文がここにあります。もう一つの文です。")]
        out, degraded = direction.build_direction(rows, user_id="u", document_id="d", structured_fn=fn)
        assert calls == [] and degraded is False
        assert len(out["plates"][0]["beats"]) == 2

    def test_module_attribute_is_the_default_llm(self, monkeypatch):
        fn, calls = _fake_llm({"beats": []})
        monkeypatch.setattr(direction, "generate_text_with_structured_output", fn)
        direction.build_direction(_rows(), user_id="u", document_id="d")
        assert len(calls) == 1

    def test_usage_feature_and_untrusted_notice(self, monkeypatch):
        from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE

        seen = []

        class _Ctx:
            def __init__(self, feature, **kw):
                seen.append(feature)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        monkeypatch.setattr(direction, "usage_context", _Ctx)
        fn, calls = _fake_llm({"beats": []})
        direction.build_direction(_rows(), user_id="u", document_id="d", structured_fn=fn)
        assert seen == ["admin:visual_explainer_direction"]
        content = calls[0]["messages"][0]["content"]
        assert UNTRUSTED_SOURCE_NOTICE in content
        assert all(m.get("role") != "system" for m in calls[0]["messages"])
        assert "temperature" not in calls[0]


class TestWireSchema:
    @staticmethod
    def _walk(node):
        if isinstance(node, dict):
            yield node
            for value in node.values():
                yield from TestWireSchema._walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from TestWireSchema._walk(value)

    def test_wire_is_closed_and_unconstrained(self):
        js = direction.DirectionLLMWire.model_json_schema()
        objects = 0
        for node in self._walk(js):
            if node.get("type") == "object":
                objects += 1
                assert node.get("additionalProperties") is False, node.get("title")
                assert "properties" in node
            for key in ("minLength", "maxLength", "minItems", "maxItems"):
                assert key not in node
        assert objects >= 2


class TestSourceGuardrails:
    def test_does_not_import_fastapi(self):
        for name in ("direction.py", "render_client.py", "video.py"):
            src = (BACKEND / "core" / "visual_explainer" / name).read_text(encoding="utf-8")
            assert_source_does_not_import(src, ["fastapi"], context=name)


def test_every_sentence_gets_its_most_related_part():
    """focus の空いた文は描画側で直前の強調を持ち越すので、空にするのは部品に関係しない文だけ（7 周目の字幕ずれ）。"""
    rule = direction.RULE_EVERY_SENTENCE_PART
    assert rule in direction.DIRECTION_RULES
    assert "いちばん関係する部品を 1 つ入れる" in rule
    assert "用語の定義・言い換えの文は、その用語がラベルになっている部品を入れる" in rule
    assert "前置き・動機・まとめの一言" in rule
    import inspect

    src = inspect.getsource(direction)
    assert "特定の部品を述べていなければ focus は空にする" not in src
    assert "無理に選ばない" not in src

