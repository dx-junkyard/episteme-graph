"""span_id はシステムが位置から振る（IK-1178・利用者の規則 2026-11-07）。

以前は出力スキーマに ``"span_id": "span_001"`` を置き、LLM が block ごとに ``span_001`` から
振っていた。span_id とそれから作る agent claim_id（``claim_span_007``）は 1 論文の中でも
一意でなく、IK-0930 の解決器・宛先の 3 段・``legacy_ids`` はその穴埋めだった。ここでは
* LLM に span_id を出させない（プロンプトの出力スキーマに無い）、
* LLM の答えに span_id が紛れていても読まず、位置（block_id・char_start・char_end）から振る、
* 同じ本文・同じ範囲なら再実行しても同じ、block をまたいで一意、
* 旧 checkpoint の ``span_001`` も振り直される、
* 下流（claim_qualification・claim_object_builder）は LLM の写しでなくこの ID を使う、
を固定する。
"""
from __future__ import annotations

import json
import types

from episteme_graph.agents.claim_object_builder.builder import ClaimObjectBuilder
from episteme_graph.agents.claim_qualification.repair import _parse_record
from episteme_graph.agents.claim_qualification.schema import QualificationLLMInput
from episteme_graph.agents.rhetorical_role.prompt import RhetoricalRolePromptFactory
from episteme_graph.agents.rhetorical_role.repair import (
    REPAIR_FAILED_REASON,
    _fallback_annotation,
    _parse_block_annotation,
    assign_span_ids,
    system_span_id,
)
from episteme_graph.agents.rhetorical_role.schema import RoleLLMInput

from tests.agents.rhetorical_role.test_windowing import (
    N_BLOCKS,
    FakeLLM,
    _agent,
    _skeleton,
    _structure,
    _text,
)

BLOCK = "We define the order parameter as phi. The gap closes at T_c."
S1 = "We define the order parameter as phi."
S2 = "The gap closes at T_c."


def _input(block_id: str = "tex_b7", text: str = BLOCK) -> RoleLLMInput:
    return RoleLLMInput(
        document_id="doc", cartridge_id=None, block_id=block_id, section_id="sec_2",
        section_title="Model", backbone_block_type="model", headline_claim=None,
        block_text=text, prev_text=None, next_text=None,
    )


def _span(text: str, *, span_id: str | None = "span_001", start: int = 0, end: int = 3) -> dict:
    out = {
        "text": text, "char_start": start, "char_end": end,
        "role_labels": ["definition"], "is_claim_candidate": True,
        "is_reject_candidate": False, "confidence": 0.9, "reason": "r",
    }
    if span_id is not None:
        out["span_id"] = span_id
    return out


def _sid(block_id: str, text: str, block: str = BLOCK) -> str:
    start = block.index(text)
    return system_span_id(block_id, start, start + len(text))


# ---------------------------------------------------------------------------
# プロンプト: span_id を出させない
# ---------------------------------------------------------------------------


def test_prompt_output_schema_has_no_span_id():
    factory = RhetoricalRolePromptFactory()
    single = factory.build_messages(_input())[-1]["content"]
    window = factory.build_window_messages([_input("b1"), _input("b2")])[-1]["content"]
    for content in (single, window):
        schema = content.split("## Output Schema", 1)[1].split("## Allowed Role Labels", 1)[0]
        assert "span_id" not in schema
        assert "span_001" not in schema
        # 位置を当てるための本文・範囲は引き続き返させる。
        assert '"text"' in schema and '"char_start"' in schema


# ---------------------------------------------------------------------------
# 振り方: 位置から・LLM の値は読まない・再実行で同じ・一意
# ---------------------------------------------------------------------------


def test_span_id_is_built_from_block_and_position():
    assert system_span_id("tex_b7", 0, 37) == "span_00000_00037_tex_b7"
    # block_id の ``[A-Za-z0-9_]`` 以外は ``_`` に（``:`` 区切りのキーと衝突させない）。
    assert system_span_id("doc:sec-1/blk 3", 5, 12) == "span_00005_00012_doc_sec_1_blk_3"


def test_llm_span_id_is_ignored_and_overwritten_by_position():
    raw = {
        "block_id": "WRONG_BLOCK",
        "section_id": "WRONG_SECTION",
        "span_annotations": [
            _span(S1, span_id="span_001"),
            # LLM が他の span と同じ ID・claim 風の ID を書いても読まない。
            _span(S2, span_id="span_001"),
            _span(S1 + " ", span_id="claim_span_999", start=0, end=0),
        ],
    }
    annotation = _parse_block_annotation(raw, _input())
    # block_id / section_id も入力の正本。
    assert annotation.block_id == "tex_b7"
    assert annotation.section_id == "sec_2"
    ids = [s.span_id for s in annotation.span_annotations]
    assert ids[0] == _sid("tex_b7", S1)
    assert ids[1] == _sid("tex_b7", S2)
    assert not any(i in {"span_001", "claim_span_999"} for i in ids)
    assert len(set(ids)) == len(ids)


def test_missing_span_id_from_llm_is_fine():
    annotation = _parse_block_annotation(
        {"span_annotations": [_span(S2, span_id=None)]}, _input()
    )
    assert annotation.span_annotations[0].span_id == _sid("tex_b7", S2)


def test_same_text_gives_same_id_across_reruns():
    """再実行で LLM の ID・数え違いの位置が変わっても、同じ本文・同じ範囲なら同じ ID。"""
    first = _parse_block_annotation({"span_annotations": [_span(S2, span_id="span_001", start=0, end=4)]}, _input())
    second = _parse_block_annotation({"span_annotations": [_span(S2, span_id="span_007", start=40, end=41)]}, _input())
    assert first.span_annotations[0].span_id == second.span_annotations[0].span_id


def test_same_span_in_two_blocks_gets_different_ids():
    a = _parse_block_annotation({"span_annotations": [_span(S1)]}, _input("tex_b7"))
    b = _parse_block_annotation({"span_annotations": [_span(S1)]}, _input("tex_b8"))
    assert a.span_annotations[0].span_id != b.span_annotations[0].span_id


def test_duplicate_range_in_one_block_is_kept_with_suffix():
    annotation = _parse_block_annotation({"span_annotations": [_span(S1), _span(S1)]}, _input())
    ids = [s.span_id for s in annotation.span_annotations]
    assert ids == [_sid("tex_b7", S1), _sid("tex_b7", S1) + "_d2"]
    # 冪等: もう一度振っても同じ。
    assign_span_ids([annotation])
    assert [s.span_id for s in annotation.span_annotations] == ids


def test_repair_fallback_whole_block_span_gets_system_id():
    annotation = _fallback_annotation(_input(), REPAIR_FAILED_REASON)
    assert annotation.span_annotations[0].span_id == system_span_id("tex_b7", 0, len(BLOCK))


# ---------------------------------------------------------------------------
# エージェント全体: 文書内で一意・旧 checkpoint の ``span_001`` も振り直す
# ---------------------------------------------------------------------------


def _all_span_ids(result) -> list[str]:
    return [s.span_id for a in result.role_annotations for s in a.span_annotations]


def test_agent_ids_are_unique_in_document_though_llm_says_span_001_everywhere():
    # FakeLLM は全 block に ``span_001`` を返す（旧来の LLM の振り方）。
    result = _agent(FakeLLM()).run(
        _structure(), _skeleton(), config={"blocks_per_call": 6, "window_max_chars": 0}
    )
    ids = _all_span_ids(result)
    assert len(ids) == N_BLOCKS
    assert len(set(ids)) == N_BLOCKS
    assert "span_001" not in ids
    for annotation in result.role_annotations:
        span = annotation.span_annotations[0]
        assert span.span_id == system_span_id(annotation.block_id, span.char_start, span.char_end)


def test_agent_ids_are_stable_across_reruns():
    config = {"blocks_per_call": 6, "window_max_chars": 0}
    first = _agent(FakeLLM()).run(_structure(), _skeleton(), config=config)
    second = _agent(FakeLLM()).run(_structure(), _skeleton(), config={"blocks_per_call": 1})
    assert _all_span_ids(first) == _all_span_ids(second)


def test_old_checkpoint_with_llm_span_ids_is_renumbered_on_restore():
    config = {"blocks_per_call": 6, "window_max_chars": 0}
    states: list[dict] = []
    _agent(FakeLLM()).run(_structure(), _skeleton(), config=config, checkpoint_callback=states.append)
    old = json.loads(json.dumps(states[-1]))
    # 旧版の checkpoint（LLM が振った ``span_001`` がそのまま入っている）を模す。
    for entry in old["blocks"].values():
        for span in entry["annotation"]["span_annotations"]:
            span["span_id"] = "span_001"
    fake = FakeLLM()
    result = _agent(fake).run(_structure(), _skeleton(), config=config, checkpoint=old)
    assert fake.calls == []  # 振り直しのために LLM を呼び直さない
    ids = _all_span_ids(result)
    assert len(set(ids)) == N_BLOCKS and "span_001" not in ids
    assert ids[0] == system_span_id("b0", 0, len(_text(0)))


# ---------------------------------------------------------------------------
# 下流: claim_qualification は LLM の写しを読まない / claim_id が論文内で一意
# ---------------------------------------------------------------------------


def test_claim_qualification_keeps_input_span_id_not_llm_copy():
    span_id = _sid("tex_b7", S1)
    llm_input = QualificationLLMInput(
        document_id="doc", cartridge_id=None, span_id=span_id, block_id="tex_b7",
        section_id="sec_2", section_title=None, backbone_block_type=None,
        headline_claim=None, span_text=S1, role_labels=["definition"],
        is_claim_candidate=True, is_reject_candidate=False, prev_span_text=None,
        next_span_text=None, source_block_text=BLOCK,
    )
    raw = {
        # 長い ID の写し間違い（桁落ち）と別 block。
        "span_id": "span_0000_00037_tex_b7", "block_id": "tex_b9", "section_id": "x",
        "qualification": {"status": "accepted", "claim_type_candidate": "definition"},
        "atomic_claims": [{"text": S1, "source_span_id": "span_001", "atomicity": "atomic",
                           "status": "accepted"}],
    }
    record = _parse_record(raw, llm_input)
    assert (record.span_id, record.block_id, record.section_id) == (span_id, "tex_b7", "sec_2")
    assert record.atomic_claims[0]["source_span_id"] == span_id


def test_agent_claim_ids_built_from_system_span_ids_are_unique_in_document():
    """``claim_{safe(span_id)}``（claim_object_builder）は block をまたいでも衝突しない。"""
    a = types.SimpleNamespace(span_id=_sid("tex_b7", S1))
    b = types.SimpleNamespace(span_id=_sid("tex_b8", S1))
    ida = ClaimObjectBuilder._make_claim_id("doc", 1, a)  # noqa: SLF001
    idb = ClaimObjectBuilder._make_claim_id("doc", 2, b)  # noqa: SLF001
    assert ida != idb
    assert ida == "claim_" + a.span_id  # safe() で形が変わらない
    # 既存の内部 ID の網（``claim_span_<数字>``）にそのまま掛かる。
    assert ida.startswith("claim_span_0")
