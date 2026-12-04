"""知識の空間 — 対話の core（``docs/features/knowledge_space_design.md`` §4.3・KS8）。

候補の決定論・持ち手の検証・縮退・プロンプトの材料（数と内部 ID が入らない・信頼境界の固定文）。
1 往復の呼び出しは偽の ``turn`` を注入する（実際の LLM を呼ばない）。
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_spec = importlib.util.spec_from_file_location(
    "_knowledge_space_core_fixtures_talk", Path(__file__).with_name("test_knowledge_space_core.py")
)
fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixtures)

from core.knowledge_space import builder, schema, search, talk  # noqa: E402
from core.label_vocab import AI_READING_LABEL  # noqa: E402
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE  # noqa: E402

UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-")


@pytest.fixture()
def index():
    return builder.build_index(fixtures._material())


def _fake_turn(output, *, record=None, degraded=False):
    def turn(**kwargs):
        if record is not None:
            record.append(kwargs)
        if degraded:
            return SimpleNamespace(reply=kwargs["degraded_reply"], parsed=None, degraded=True)
        return SimpleNamespace(reply=output.get("reply", ""), parsed=output, degraded=False)

    return turn


def test_candidates_are_deterministic_and_exclude_center(index):
    center = schema.paper_ref(fixtures.D1)
    first = talk.build_candidates(index, center, "近似")
    second = talk.build_candidates(index, center, "近似")
    assert first == second
    refs = [c["ref"] for c in first]
    assert center not in refs
    assert len(refs) == len(set(refs))
    assert [c["handle"] for c in first] == [f"K{i}" for i in range(1, len(first) + 1)]
    assert len(first) <= talk.CANDIDATE_LIMIT
    # 検索の結果が先に並び、そのあと 1 つ先
    hits = [n["ref"] for n in search.find_candidates(index, "近似") if n["ref"] != center]
    assert refs[: len(hits)] == hits
    hood = builder.build_neighborhood(index, center)
    neighbors = {i["node"]["ref"] for g in hood["groups"] for i in g["items"]}
    assert neighbors <= set(refs) | {center}
    # 1 つ先の点には関係の名前が付く
    labels = {g["label"] for g in hood["groups"]}
    assert any(c["relation"] in labels for c in first if c["ref"] in neighbors)


def test_candidates_capped():
    many = fixtures._material()
    for i in range(30):
        eid = f"bbbbbbbb-0000-0000-0000-{i:012d}"
        many["entries"].append(fixtures._plain_entry(eid, "theory", f"近似の部品{i}"))
        many["appearances"].append({"entry_id": eid, "document_id": fixtures.D1, "sure": True, "note": ""})
    idx = builder.build_index(many)
    cands = talk.build_candidates(idx, schema.paper_ref(fixtures.D1), "近似")
    assert len(cands) == talk.CANDIDATE_LIMIT


def test_prompt_has_no_numbers_or_ids_and_has_untrusted_notice(index):
    center = schema.paper_ref(fixtures.D1)
    cands = talk.build_candidates(index, center, "近似")
    header, grounding = talk.prompt_parts(index, center, cands)
    assert UNTRUSTED_SOURCE_NOTICE in header
    assert UNTRUSTED_SOURCE_NOTICE not in grounding
    assert not UUID_RE.search(grounding)
    for c in cands:
        assert c["ref"] not in grounding
        assert c["handle"] in grounding
    for bad in ("fill", "level", "paper:", "entry:", "field:", "濃さ"):
        assert bad not in grounding
    # 候補の行に数字の欄（濃さ・段）を持ち込まない（名前に含まれる数字は名前のまま）
    for line in grounding.splitlines():
        assert "fill" not in line and "level" not in line


def test_prompt_strips_control_sequences():
    material = fixtures._material()
    material["entries"].append(fixtures._plain_entry(
        "cccccccc-0000-0000-0000-000000000001", "theory", "制御\x1b[31m文字の部品", summary="説明\x07です",
    ))
    idx = builder.build_index(material)
    cands = talk.build_candidates(idx, schema.paper_ref(fixtures.D1), "制御")
    _header, grounding = talk.prompt_parts(idx, schema.paper_ref(fixtures.D1), cands)
    assert "\x1b" not in grounding and "\x07" not in grounding


def test_validate_drops_unknown_and_duplicate_handles(index):
    center = schema.paper_ref(fixtures.D1)
    cands = talk.build_candidates(index, center, "近似")
    assert len(cands) >= 2
    parsed = {
        "reply": "K1 を見るとよいでしょう。",
        "move_to": "K99",
        "destinations": [
            {"handle": "K1", "reason": "近い"},
            {"handle": "K1", "reason": "重複"},
            {"handle": "K99", "reason": "候補外"},
            {"handle": "entry:x", "reason": "候補外"},
            {"handle": "[K2]", "reason": "囲みも受ける"},
        ],
    }
    move_to, dests = talk.validate_choice(parsed, cands)
    assert move_to is None
    assert [d["candidate"]["handle"] for d in dests] == ["K1", "K2"]


def test_destinations_capped(index):
    center = schema.paper_ref(fixtures.D1)
    cands = talk.build_candidates(index, center, "論文")
    parsed = {"destinations": [{"handle": c["handle"], "reason": "r"} for c in cands]}
    _move, dests = talk.validate_choice(parsed, cands)
    assert len(dests) <= talk.DESTINATION_LIMIT


def test_run_talk_success_shape_and_handles_replaced(index):
    center = schema.paper_ref(fixtures.D1)
    record: list = []
    out = {
        "reply": "まず K1 を見てください。",
        "move_to": "K1",
        "destinations": [{"handle": "K1", "reason": "K1 は近い"}, {"handle": "K42", "reason": "x"}],
    }
    result = talk.run_talk(index, center, "近似", prior_messages=[], turn=_fake_turn(out, record=record))
    cands = talk.build_candidates(index, center, "近似")
    assert result["degraded"] is False
    assert result["stance_label"] == AI_READING_LABEL
    assert result["move_to"]["ref"] == cands[0]["ref"]
    assert [d["node"]["ref"] for d in result["destinations"]] == [cands[0]["ref"]]
    assert "K1" not in result["reply"] and cands[0]["node"]["name"] in result["reply"]
    assert "K1" not in result["destinations"][0]["reason"]
    assert len(record) == 1  # 1 往復 = 1 呼び出し
    assert record[0]["output_model"] is talk.TalkOutput
    assert record[0]["stance_label"] == AI_READING_LABEL


def test_run_talk_invalid_move_to_is_null(index):
    center = schema.paper_ref(fixtures.D1)
    out = {"reply": "どうぞ。", "move_to": "どこか", "destinations": []}
    result = talk.run_talk(index, center, "近似", prior_messages=[], turn=_fake_turn(out))
    assert result["move_to"] is None and result["destinations"] == []


def test_run_talk_degraded_uses_search(index):
    center = schema.paper_ref(fixtures.D1)
    result = talk.run_talk(index, center, "近似", prior_messages=[], turn=_fake_turn({}, degraded=True))
    assert result["degraded"] is True
    assert result["move_to"] is None
    assert result["reply"] == talk.DEGRADED_REPLY
    expected = [n["ref"] for n in search.find_candidates(index, "近似") if n["ref"] != center][: talk.DESTINATION_LIMIT]
    assert [d["node"]["ref"] for d in result["destinations"]] == expected
    assert all(d["reason"] == talk.DEGRADED_REASON for d in result["destinations"])


def test_run_talk_exception_is_degraded(index):
    def boom(**_kw):
        raise RuntimeError("down")

    result = talk.run_talk(index, schema.paper_ref(fixtures.D1), "zzzz", prior_messages=[], turn=boom)
    assert result["degraded"] is True
    assert result["destinations"] == []
    assert result["reply"] == talk.DEGRADED_REPLY_NO_MATCH


def test_prior_messages_are_passed_through(index):
    record: list = []
    prior = [{"role": "user", "content": "前の問い"}, {"role": "assistant", "content": "前の返事"}]
    talk.run_talk(index, schema.paper_ref(fixtures.D1), "近似", prior_messages=prior,
                  turn=_fake_turn({"reply": "x"}, record=record))
    assert record[0]["prior_messages"] == prior
    assert record[0]["message"] == "近似"


# ---------------------------------------------------------------------------
# 第 1 周の是正 B4（通ってきた場所・1 つ先の文・語に割った検索）
# ---------------------------------------------------------------------------


def test_trail_is_validated_and_kept_as_candidates(index):
    center = schema.entry_ref(fixtures.E_PART)
    trail = [schema.paper_ref(fixtures.D1), "paper:not-a-uuid", schema.paper_ref(fixtures.HIDDEN),
             schema.entry_ref(fixtures.E_KIND), center]
    cands = talk.build_candidates(index, center, "関係ない話", trail=trail)
    refs = [c["ref"] for c in cands]
    assert schema.paper_ref(fixtures.D1) in refs and schema.entry_ref(fixtures.E_KIND) in refs
    assert schema.paper_ref(fixtures.HIDDEN) not in refs and center not in refs
    rel = {c["ref"]: c["relation"] for c in cands}
    assert rel[schema.entry_ref(fixtures.E_KIND)] == schema.TRAIL_RELATION
    # 上限は 8・新しい方から
    many = [schema.paper_ref(fixtures.D1)] * 3 + [schema.entry_ref(e) for e in (
        fixtures.E_FAMILY, fixtures.E_KIND, fixtures.E_NAMED, fixtures.E_STRATEGY, fixtures.E_EQUATION,
        fixtures.E_LONELY)] + [schema.paper_ref(fixtures.D2), schema.paper_ref(fixtures.D3)]
    kept = talk.normalize_trail(index, center, many)
    assert len(kept) == schema.TRAIL_LIMIT and kept[0] == schema.paper_ref(fixtures.D3)


def test_grounding_carries_notes_with_their_kind(index):
    center = schema.paper_ref(fixtures.D1)
    cands = talk.build_candidates(index, center, "何か")
    text = talk.grounding_text(index, center, cands)
    assert "論文の文: 「引用」" in text  # 位置づけの引用（論文の文）は「」つき
    assert not UUID_RE.search(text)


def test_long_message_is_split_into_terms(index):
    assert search.message_terms("ループの補正について有効場理論とEFTofLSSを知りたい") == [
        "ループ", "補正", "有効場理論", "eftoflss"]
    hits = search.find_candidates_for_message(index, "テイラー展開について密度ゆらぎとの関係を知りたいです")
    names = [h["name"] for h in hits]
    assert "テイラー展開" in names and "密度ゆらぎ" in names


def test_run_talk_passes_trail(index):
    record: list = []
    center = schema.entry_ref(fixtures.E_PART)
    talk.run_talk(index, center, "x", prior_messages=[], trail=[schema.paper_ref(fixtures.D1)],
                  turn=_fake_turn({"reply": "ok", "destinations": []}, record=record))
    assert schema.TRAIL_RELATION in record[0]["grounding_text"]
