"""知識の空間 — 対話から実行できる操作の候補（``docs/features/knowledge_space_voice_design.md`` §4・KV2 / KV3）。

候補が条件ごとに出る・出ない / 持ち手の検証 / 語彙の正本が ``schema.py`` の 1 か所 / 画面の束の規則との一致。
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_spec = importlib.util.spec_from_file_location(
    "_knowledge_space_core_fixtures_actions", Path(__file__).with_name("test_knowledge_space_core.py")
)
fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixtures)

from core.knowledge_space import actions, builder, schema  # noqa: E402

from tests.guardrail_helpers import assert_module_tree_does_not_import  # noqa: E402

CORE = BACKEND / "core" / "knowledge_space"
JS = ROOT / "frontend" / "public" / "js" / "knowledge-space.js"
P1 = schema.paper_ref(fixtures.D1)
P2 = schema.paper_ref(fixtures.D2)
P3 = schema.paper_ref(fixtures.D3)


@pytest.fixture()
def index():
    return builder.build_index(fixtures._material())


def _ops(cands):
    return [c["op"] for c in cands]


def _crowded_index():
    many = fixtures._material()
    for i in range(30):
        eid = f"bbbbbbbb-0000-0000-0000-{i:012d}"
        many["entries"].append(fixtures._plain_entry(eid, "theory", f"部品{i}"))
        many["appearances"].append({"entry_id": eid, "document_id": fixtures.D1, "sure": True, "note": ""})
    return builder.build_index(many)


def test_minimal_screen_only_offers_close_and_open(index):
    hood = builder.build_neighborhood(index, P1)
    cands = actions.build_action_candidates(index, P1, hood, trail=[], view=None)
    assert _ops(cands) == [schema.OP_OPEN_TARGET, schema.OP_CLOSE]
    assert [c["handle"] for c in cands] == ["A1", "A2"]
    close = cands[-1]
    assert close["needs_confirm"] is True and close["confirm_text"] and close["target"] is None
    opener = cands[0]
    # 論文のグラフレビューを開くと空間が閉じる（会話が消える）ので、確かめてから（KV3）。
    assert opener["target"] == P1 and opener["needs_confirm"] is True and "グラフレビュー" in opener["confirm_text"]
    assert "論文1" in opener["label"] and "グラフレビュー" in opener["label"]


def test_close_is_always_offered_even_without_dto(index):
    cands = actions.build_action_candidates(index, P1, None)
    assert _ops(cands) == [schema.OP_CLOSE]


def test_back_targets_latest_trail_place(index):
    center = schema.entry_ref(fixtures.E_PART)
    hood = builder.build_neighborhood(index, center)
    trail = [P1, schema.entry_ref(fixtures.E_KIND), center]
    cands = actions.build_action_candidates(index, center, hood, trail=trail)
    back = next(c for c in cands if c["op"] == schema.OP_BACK)
    assert back["target"] == schema.entry_ref(fixtures.E_KIND)
    assert "次数で打ち切る" in back["label"] and back["needs_confirm"] is False
    # 中心が論文でないので比較は出ない
    assert schema.OP_COMPARE not in _ops(cands)


def test_back_ignores_unreadable_or_malformed_trail(index):
    center = schema.entry_ref(fixtures.E_PART)
    cands = actions.build_action_candidates(index, center, builder.build_neighborhood(index, center),
                                            trail=["nonsense", schema.paper_ref(fixtures.HIDDEN), center])
    assert schema.OP_BACK not in _ops(cands)


def test_compare_needs_paper_center_and_other_papers_newest_first_max_three():
    idx = builder.build_index(fixtures._material())
    hood = builder.build_neighborhood(idx, P1)
    trail = [P2, schema.entry_ref(fixtures.E_KIND), P3, P1]
    cands = actions.build_action_candidates(idx, P1, hood, trail=trail)
    compares = [c for c in cands if c["op"] == schema.OP_COMPARE]
    assert [c["target"] for c in compares] == [P3, P2]
    for c in compares:
        assert c["needs_confirm"] is True
        name = "論文3" if c["target"] == P3 else "論文2"
        assert name in c["label"] and name in c["confirm_text"]
    assert len(compares) <= schema.COMPARE_CANDIDATE_LIMIT


def test_spread_only_for_bundled_groups_and_unfocus_only_with_matching_focus():
    idx = _crowded_index()
    hood = builder.build_neighborhood(idx, P1)
    bundled = actions.bundled_group_keys(hood)
    assert "appears:in:part" in bundled
    cands = actions.build_action_candidates(idx, P1, hood)
    spreads = [c for c in cands if c["op"] == schema.OP_SPREAD]
    assert [c["target"] for c in spreads] == bundled
    assert any("この論文に現れるそのほかの部品" in c["label"] for c in spreads)
    assert schema.OP_UNFOCUS not in _ops(cands)

    focused = actions.build_action_candidates(idx, P1, hood, view={"focus_group": "appears:in:part"})
    assert schema.OP_UNFOCUS in _ops(focused)
    assert "appears:in:part" not in [c["target"] for c in focused if c["op"] == schema.OP_SPREAD]
    # 知らない key・文字列でない値は無視する
    for view in ({"focus_group": "nope"}, {"focus_group": 3}, "x", {}):
        assert schema.OP_UNFOCUS not in _ops(actions.build_action_candidates(idx, P1, hood, view=view))


def test_small_groups_are_not_spread(index):
    hood = builder.build_neighborhood(index, P1)
    assert actions.bundled_group_keys(hood) == []
    dto = {"groups": [{"key": "g", "label": "G", "items": [{}] * 3, "truncated": True},
                      {"key": "h", "label": "H", "items": [{}] * 2, "truncated": True}]}
    assert actions.bundled_group_keys(dto) == ["g"]


def test_validate_action(index):
    cands = actions.build_action_candidates(index, P1, builder.build_neighborhood(index, P1))
    assert actions.validate_action(cands, "A1")["op"] == schema.OP_OPEN_TARGET
    assert actions.validate_action(cands, " [a2] ")["op"] == schema.OP_CLOSE
    for bad in (None, "", "A9", "K1", "close", "A", True, 1.5, ["A1"], {"handle": "A1"}):
        assert actions.validate_action(cands, bad) is None
    assert actions.public_action(cands[0]) == {k: cands[0][k] for k in
                                               ("op", "label", "target", "needs_confirm", "confirm_text")}
    assert actions.public_action(None) is None


def test_labels_have_no_refs_or_digits_beyond_names(index):
    idx = _crowded_index()
    hood = builder.build_neighborhood(idx, P1)
    cands = actions.build_action_candidates(idx, P1, hood, trail=[P2, P1], view={"focus_group": "appears:in:part"})
    for c in cands:
        for text in (c["label"], c["confirm_text"]):
            assert "paper:" not in text and "entry:" not in text and "field:" not in text
            assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}", text)


def test_ring_cap_matches_screen():
    """束の規則は画面の ``CAP1`` と同じ値（一致を固定する）。"""
    text = JS.read_text(encoding="utf-8")
    match = re.search(r"\bCAP1\s*=\s*(\d+)", text)
    assert match and int(match.group(1)) == schema.RING_CAP
    assert "Math.max(2, Math.floor(CAP1 / Math.max(1, groups.length)))" in text
    assert "items.length > 2" in text  # 「図で広げる」ボタンの出る下限
    assert schema.SPREAD_BUTTON_MIN_ITEMS == 2


def test_vocabulary_lives_only_in_schema():
    """操作・読み分けの語彙と日本語は ``schema.py`` の 1 か所（actions / talk / route / JS に表を書かない）。"""
    assert set(schema.ACTION_LABELS) | {schema.OP_OPEN_TARGET} == set(schema.ACTION_OPS)
    assert schema.CONFIRM_OPS == {schema.OP_COMPARE, schema.OP_CLOSE}
    assert set(schema.ACTION_CONFIRM_TEXTS) == set(schema.CONFIRM_OPS)
    assert set(schema.TURN_KIND_LABELS) == set(schema.TURN_KINDS)
    assert schema.turn_kind_label(schema.TURN_GUIDE) == ""
    phrases = [v.split("{")[0] or v for v in schema.ACTION_LABELS.values()] + \
        [v.split("{")[0] for v in schema.ACTION_CONFIRM_TEXTS.values()]
    phrases = [p for p in phrases if len(p) >= 4]
    turn_labels = [f'"{v}"' for v in schema.TURN_KIND_LABELS.values() if v]
    for path in (CORE / "actions.py", CORE / "talk.py", BACKEND / "api" / "routes" / "knowledge_space.py"):
        text = path.read_text(encoding="utf-8")
        for phrase in phrases + turn_labels:
            assert phrase not in text, (path.name, phrase)
        for op in ('"open_target"', '"unfocus"', '"compare"', '"think"', '"operate"'):
            assert op not in text, (path.name, op)
    # 画面は確かめの文と読み分けの表示名を DTO から描く（ボタンの文言は画面の操作の文なので対象外）。
    if JS.exists():
        js = JS.read_text(encoding="utf-8")
        for phrase in [v.split("{")[-1].split("}")[-1] for v in schema.ACTION_CONFIRM_TEXTS.values()] + turn_labels:
            assert phrase not in js, phrase


def test_actions_module_is_pure():
    assert_module_tree_does_not_import([CORE], ["fastapi", "core.llm", "openai", "core.llm_worker", "sqlalchemy"],
                                       glob="actions.py")
    text = (CORE / "actions.py").read_text(encoding="utf-8")
    assert "get_session" not in text and ".execute(" not in text


def test_open_graph_review_needs_confirm_and_unopenable_kinds_are_not_offered():
    """グラフレビューを開くと空間が閉じる（会話が消える）ので確かめてから。開けない種類は候補にしない。"""
    from core.knowledge_space import schema as _schema

    assert "graph_review" in _schema.OPEN_TARGET_CONFIRM_KINDS
    assert set(_schema.OPEN_TARGET_LABELS) == {"graph_review", "method_card", "strategy_card"}
    cand = actions._candidate(_schema.OP_OPEN_TARGET, "x", "paper:a",
                              confirm=_schema.OPEN_TARGET_CONFIRM_TEXT.format(name="論文A"))
    assert cand["needs_confirm"] is True and "論文A" in cand["confirm_text"]
    card = actions._candidate(_schema.OP_OPEN_TARGET, "x", "entry:a")
    assert card["needs_confirm"] is False and card["confirm_text"] == ""
