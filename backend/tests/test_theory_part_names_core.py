"""部品の短い名前（schema / material / validator / builder）のテスト。

設計: ``docs/features/theory_architecture_diagram_design.md`` §12。LLM・DB は呼ばない（差し替え）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.theory_part_names import builder, material, schema  # noqa: E402
from core.theory_part_names.validator import validate_names  # noqa: E402

DOC = "11111111-1111-1111-1111-111111111111"


def _dto():
    return {
        "available": True,
        "modules": [
            {
                "module_key": "m2:aaa", "level": "outer", "headline": "重力の強さを定める式",
                "process_verbs": ["定義", "導出"], "output_symbols": ["G"], "input_symbols": ["M"],
                "member_equations": [{"summary": "Gravitational coupling", "equation_id": "eq_1"}],
            },
            {
                "module_key": "m2:bbb", "level": "inner", "headline": "内側の手順", "process_verbs": ["代入"],
                "output_symbols": [], "input_symbols": [], "member_equations": [],
            },
        ],
        "foundations": [{"equation_id": "eq_9", "headline": "共通の基本式", "defined_symbols": ["c"]}],
        "sinks": [{
            "headline": "最終結果", "operation_label": "導出",
            "output_equations": [{"equation_id": "eq_b", "display_label": "式 (2)"},
                                  {"equation_id": "eq_a", "display_label": "式 (1)"}],
            "visual_outputs": "式 (1), 式 (2)",
        }],
    }


PAPER = {"central_question": "重力は修正されるか", "central_thesis": {"text": "修正は 3 通りに限られる"}}


# --- schema ----------------------------------------------------------------
def test_part_keys_follow_design():
    assert schema.part_key_for_module("m2:abc") == "m2:abc"
    assert schema.part_key_for_bus("eq_9") == "eq:eq_9"
    assert schema.part_key_for_sink(["eq_b", "eq_a", "eq_a"]) == "sink:eq_a,eq_b"
    assert schema.kind_of_module_level("inner") == schema.KIND_INNER
    assert schema.kind_of_module_level("outer") == schema.KIND_MODULE


# --- material --------------------------------------------------------------
def test_material_assigns_handles_and_keys():
    m = material.build_material(_dto(), PAPER, [])
    assert [r["handle"] for r in m["table"]] == ["P1", "P2", "P3", "P4"]
    assert m["handles"]["P1"] == {"part_key": "m2:aaa", "part_kind": "module"}
    assert m["handles"]["P2"]["part_kind"] == "inner"
    assert m["handles"]["P3"] == {"part_key": "eq:eq_9", "part_kind": "bus"}
    assert m["handles"]["P4"] == {"part_key": "sink:eq_a,eq_b", "part_kind": "sink"}
    assert m["context"]["question"] == "重力は修正されるか"
    assert "修正は 3 通りに限られる" in m["context"]["conclusion"]


def test_material_skips_parts_with_approved_names_but_keeps_candidates():
    live = [
        {"part_key": "m2:aaa", "status": "approved"},
        {"part_key": "eq:eq_9", "status": "candidate"},
    ]
    m = material.build_material(_dto(), PAPER, live)
    keys = {h["part_key"] for h in m["handles"].values()}
    assert "m2:aaa" not in keys
    assert "eq:eq_9" in keys


def test_material_has_no_internal_ids():
    dto = _dto()
    dto["modules"][0]["headline"] = "eq_tex_12 を使う"
    m = material.build_material(dto, PAPER, [])
    assert m["table"][0]["heading"] == ""
    assert "eq_tex" not in str(m["table"])


def test_material_empty_when_nothing():
    assert material.build_material({"available": True}, None, [])["table"] == []


# --- validator -------------------------------------------------------------
def _mat():
    return material.build_material(_dto(), PAPER, [])


def test_validator_accepts_good_names():
    ok, dropped = validate_names([{"handle": "P1", "name": "重力定数を定める式"}], _mat())
    assert dropped == []
    assert ok[0]["part_key"] == "m2:aaa" and ok[0]["name"] == "重力定数を定める式"


@pytest.mark.parametrize("handle,name,reason", [
    ("P99", "良い名前です", schema.REASON_UNKNOWN_HANDLE),
    ("P1", "", schema.REASON_EMPTY),
    ("P1", "あ" * 15, schema.REASON_TOO_LONG.format(limit=schema.NAME_MAX_CHARS)),
    ("P1", "一行目\n二行目", schema.REASON_MULTILINE),
    ("P1", "eq_tex_1 の式", schema.REASON_INTERNAL_ID),
    ("P1", "αβ", schema.REASON_SYMBOL_ONLY),
    ("P1", "42 個の式", schema.REASON_UNSUPPORTED_NUMBER),
])
def test_validator_drops_each_violation(handle, name, reason):
    ok, dropped = validate_names([{"handle": handle, "name": name}], _mat())
    assert ok == []
    assert dropped[0]["reason"] == reason


def test_validator_allows_numbers_present_in_material():
    m = _mat()
    assert "3" in m["allowed_text"]  # 中心命題の「3 通り」
    ok, _ = validate_names([{"handle": "P1", "name": "3 通りの修正"}], m)
    assert ok


def test_validator_duplicates_and_dismissed():
    ok, dropped = validate_names(
        [{"handle": "P1", "name": "同じ名前です"}, {"handle": "P2", "name": "同じ名前です"},
         {"handle": "P3", "name": "見送った名前"}],
        _mat(), dismissed={"eq:eq_9": {"見送った名前".casefold()}},
    )
    assert [o["handle"] for o in ok] == ["P1"]
    assert {d["reason"] for d in dropped} == {schema.REASON_DUPLICATE, schema.REASON_DISMISSED}


# --- builder ---------------------------------------------------------------
class _Store:
    def __init__(self, live=None, dismissed=None):
        self.live = live or []
        self.dismissed = dismissed or {}
        self.inserted = None

    def install(self, monkeypatch):
        monkeypatch.setattr(builder.store, "list_live", lambda s, d: self.live)
        monkeypatch.setattr(builder.store, "dismissed_names", lambda s, d: self.dismissed)

        def _insert(session, *, document_id, items, created_by=None):
            self.inserted = list(items)
            return {"created": [{"id": "n%d" % i, **it} for i, it in enumerate(items)], "skipped": []}

        monkeypatch.setattr(builder.store, "insert_candidates", _insert)


def test_builder_saves_valid_names(monkeypatch):
    st = _Store()
    st.install(monkeypatch)
    calls = []

    def fake_llm(**kwargs):
        calls.append(kwargs)
        return {"names": [{"handle": "P1", "name": "重力の強さの式"}, {"handle": "P2", "name": "x" * 30}]}

    monkeypatch.setattr(builder, "generate_text_with_structured_output", fake_llm)
    quota = []
    out = builder.build_and_store_names(None, DOC, dto=_dto(), paper=PAPER, before_llm=lambda: quota.append(1))
    assert out["status"] == "saved" and len(out["created"]) == 1
    assert len(calls) == 1 and quota == [1]
    assert out["dropped"][0]["handle"] == "P2"
    assert st.inserted[0]["part_key"] == "m2:aaa"
    assert "m2:aaa" not in str(calls[0]["messages"][0]["content"])  # 内部キーは素材に載せない
    assert "資料本文" in calls[0]["messages"][0]["content"]  # UNTRUSTED_SOURCE_NOTICE


def test_builder_repairs_once_when_everything_dropped(monkeypatch):
    _Store().install(monkeypatch)
    answers = iter([
        {"names": [{"handle": "P1", "name": ""}]},
        {"names": [{"handle": "P1", "name": "直した名前の式"}]},
    ])
    n = []
    monkeypatch.setattr(builder, "generate_text_with_structured_output",
                        lambda **kw: n.append(1) or next(answers))
    out = builder.build_and_store_names(None, DOC, dto=_dto(), paper=PAPER)
    assert out["status"] == "saved" and len(out["created"]) == 1
    assert len(n) == 2 == builder.MAX_LLM_CALLS_PER_OPERATION


def test_builder_all_dropped_after_repair_is_failed(monkeypatch):
    st = _Store()
    st.install(monkeypatch)
    monkeypatch.setattr(builder, "generate_text_with_structured_output",
                        lambda **kw: {"names": [{"handle": "P1", "name": ""}]})
    out = builder.build_and_store_names(None, DOC, dto=_dto(), paper=PAPER)
    assert out["status"] == "failed" and out["facts"] == [schema.FACT_ALL_DROPPED]
    assert st.inserted is None


def test_builder_llm_failure_is_fact_not_exception(monkeypatch):
    st = _Store()
    st.install(monkeypatch)

    def boom(**kw):
        raise RuntimeError("down")

    monkeypatch.setattr(builder, "generate_text_with_structured_output", boom)
    out = builder.build_and_store_names(None, DOC, dto=_dto(), paper=PAPER)
    assert out["status"] == "failed" and out["facts"] == [schema.FACT_LLM_FAILED]
    assert st.inserted is None


def test_builder_does_not_call_llm_without_material_or_when_unavailable(monkeypatch):
    _Store().install(monkeypatch)
    monkeypatch.setattr(builder, "generate_text_with_structured_output",
                        lambda **kw: pytest.fail("AI を呼んではならない"))
    quota = []
    out = builder.build_and_store_names(None, DOC, dto={"available": False}, paper=None,
                                        before_llm=lambda: quota.append(1))
    assert out["status"] == "skipped" and quota == []
    out = builder.build_and_store_names(None, DOC, dto={"available": True, "modules": []}, paper=None,
                                        before_llm=lambda: quota.append(1))
    assert out["status"] == "skipped" and out["facts"] == [schema.FACT_NO_PARTS] and quota == []
