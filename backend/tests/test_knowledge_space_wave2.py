"""知識の空間 — 第 2 周の是正（``docs/features/knowledge_space_design.md`` §13）。

X1 札「論文の文」は逐語にだけ / X2 同じ文を畳む / X4 対話の材料 / X5 検索の雑音 / X6 注記の無い行 /
X7 来た元の論文との重なり / X9 凡例の点と線。読み取りは fake で差し替える（DB に接続しない）。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "_knowledge_space_core_fixtures_w2", Path(__file__).with_name("test_knowledge_space_core.py")
)
_fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fx)

from core.knowledge_space import builder, schema, search, sources, talk  # noqa: E402

D1, D2, D3 = _fx.D1, _fx.D2, _fx.D3
E_EQUATION, E_KIND, E_PART, E_STRATEGY = _fx.E_EQUATION, _fx.E_KIND, _fx.E_PART, _fx.E_STRATEGY
_item, _material, _plain_entry = _fx._item, _fx._material, _fx._plain_entry

E_LOOP = "aaaaaaaa-0000-0000-0000-0000000000a1"
E_AVG = "aaaaaaaa-0000-0000-0000-0000000000a2"
E_DESC = "aaaaaaaa-0000-0000-0000-0000000000a3"
E_NAME = "aaaaaaaa-0000-0000-0000-0000000000a4"


# ---------------------------------------------------------------------------
# X1 / X2 — 攻略の読み取りの文
# ---------------------------------------------------------------------------


def test_claim_note_paper_text_only_when_verbatim_quote():
    with_quote = {"text": "Counterterms are nuisance parameters.",
                  "source_quote": {"text": "This comes at the cost of nuisance parameters.", "scope": "sentence"}}
    assert sources.attack_claim_note(with_quote) == {
        "text": "This comes at the cost of nuisance parameters.", "kind": schema.NOTE_KIND_PAPER, "scope": "sentence"}
    # 由来が span でも、逐語が取れなければ「解析の要約」
    without = {"text": "Counterterms are nuisance parameters.", "origin": "span"}
    assert sources.attack_claim_note(without) == {
        "text": "Counterterms are nuisance parameters.", "kind": schema.NOTE_KIND_ANALYSIS}
    assert sources.attack_claim_note(None) is None
    assert sources.attack_claim_note({"text": " "}) is None


def test_same_obstacle_and_concession_merged_into_one_row():
    a = {"text": "We focus on real space.", "kind": schema.NOTE_KIND_ANALYSIS}
    b = {"text": "we focus on real space", "kind": schema.NOTE_KIND_PAPER}
    notes = sources.merge_attack_notes(a, b)
    assert notes == [{"role_label": schema.NOTE_ROLE_BOTH, "text": "we focus on real space",
                      "kind": schema.NOTE_KIND_PAPER}]
    assert schema.NOTE_ROLE_BOTH == "何に阻まれたか・何を手放したか（同じ文）"
    different = sources.merge_attack_notes(a, {"text": "We drop loops.", "kind": schema.NOTE_KIND_ANALYSIS})
    assert [n["role_label"] for n in different] == [schema.NOTE_ROLE_OBSTACLE, schema.NOTE_ROLE_CONCESSION]


def test_nothing_given_up_is_not_called_what_was_given_up():
    a = {"text": "A.", "kind": schema.NOTE_KIND_PAPER}
    b = {"text": "B.", "kind": schema.NOTE_KIND_PAPER}
    roles = [n["role_label"] for n in sources.merge_attack_notes(a, b, nothing_given_up=True)]
    assert roles == [schema.NOTE_ROLE_OBSTACLE, schema.NOTE_ROLE_CONCESSION_UNDER_NOTHING]
    assert all(r != schema.NOTE_ROLE_CONCESSION for r in roles)
    same = sources.merge_attack_notes(a, dict(a), nothing_given_up=True)
    assert [n["role_label"] for n in same] == [schema.NOTE_ROLE_BOTH_UNDER_NOTHING]


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def fetchall(self):
        return self._rows


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.sql = []

    def execute(self, stmt, params=None):
        self.sql.append(str(stmt))
        return _Rows(self.rows)

    def rollback(self):
        pass


def test_load_attack_appearances_uses_attack_reader(monkeypatch):
    from core.attack_patterns import derive

    seen = {}

    def fake_ref_index(session, document_id, rows):
        seen[document_id] = list(rows)
        return {"claims": {
            "k1": {"text": "Rewritten obstacle.", "source_quote": {"text": "Original obstacle.", "scope": "sentence"}},
            "k2": {"text": "Rewritten concession."},
        }}

    monkeypatch.setattr(derive, "load_ref_index", fake_ref_index)
    session = _Session([{
        "document_id": D1, "entry_id": E_STRATEGY, "status": "confirmed", "concession_kind": "detail",
        "obstacle_claim_keys": ["k1"], "concession_claim_keys": ["k2"],
    }])
    out = sources.load_attack_appearances(session, allowed_document_ids=[D1])
    assert seen and list(seen) == [D1]
    assert out[0]["notes"] == [
        {"role_label": schema.NOTE_ROLE_OBSTACLE, "text": "Original obstacle.", "kind": schema.NOTE_KIND_PAPER,
         "scope": "sentence"},
        {"role_label": schema.NOTE_ROLE_CONCESSION, "text": "Rewritten concession.", "kind": schema.NOTE_KIND_ANALYSIS},
    ]
    # 主張の由来を読まない（SQL に theory_claims_live を自前で書かない）
    assert not any("theory_claims_live" in sql for sql in session.sql)


def test_case_and_period_duplicates_folded_on_one_line():
    material = _material()
    material["method_appearances"] = [
        {"card_key": "kind:approximates.truncate_order", "document_id": D3, "sure": False,
         "note": "Leading order in the lensing potential spectrum.", "note_kind": schema.NOTE_KIND_ANALYSIS},
        {"card_key": "kind:approximates.truncate_order", "document_id": D3, "sure": False,
         "note": "leading order in the lensing potential spectrum", "note_kind": schema.NOTE_KIND_PAPER},
    ]
    index = builder.build_index(material)
    item = _item(builder.build_neighborhood(index, schema.paper_ref(D3)), schema.entry_ref(E_KIND))
    assert len(item["notes"]) == 1
    assert item["notes"][0]["kind"] == schema.NOTE_KIND_PAPER


def test_math_spacing_kept_in_notes():
    text = r"at $k\leq k_{\rm UV}$."
    assert schema.clip(text, 160) == text


# ---------------------------------------------------------------------------
# X5 — 検索
# ---------------------------------------------------------------------------


def _search_index():
    material = _material()
    material["entries"] += [
        _plain_entry(E_LOOP, "method", "リープフロッグ法"),
        _plain_entry(E_AVG, "method", "平均化（N 回）", summary="繰り返して平均する"),
        _plain_entry(E_DESC, "concept", "別の名前", summary="ループの補正を扱う"),
        _plain_entry(E_NAME, "concept", "ループ補正"),
    ]
    return builder.build_index(material)


def test_bigram_tier_needs_majority_overlap():
    index = _search_index()
    names = [r["name"] for r in search.find_candidates(index, "ループ")]
    assert "リープフロッグ法" not in names
    assert "平均化（N 回）" not in [r["name"] for r in search.find_candidates(index, "繰り込み")]


def test_name_match_before_description_match():
    index = _search_index()
    names = [r["name"] for r in search.find_candidates(index, "ループ")]
    assert names.index("ループ補正") < names.index("別の名前")


def test_field_result_says_which_map():
    index = builder.build_index(_material())
    hit = next(r for r in search.find_candidates(index, "概念1"))
    assert hit["where"] == "分野: デモ分野 ／ 領域: 領域A"
    region = next(r for r in search.find_candidates(index, "領域A") if r["sub"] == "region")
    assert region["where"] == "分野: デモ分野"


# ---------------------------------------------------------------------------
# X6 / X7 / X9
# ---------------------------------------------------------------------------


def test_row_without_note_says_so_when_center_is_part():
    index = builder.build_index(_material())
    item = _item(builder.build_neighborhood(index, schema.entry_ref(E_EQUATION)), schema.paper_ref(D2))
    assert item["note_kind"] == schema.NOTE_KIND_NONE
    assert item["note_fact"] == schema.FACT_ROW_NO_PAPER_TEXT
    # 中心が論文のときは付けない
    back = _item(builder.build_neighborhood(index, schema.paper_ref(D2)), schema.entry_ref(E_PART))
    assert "note_fact" not in back


def test_shared_with_origin_lists_names_without_numbers():
    index = builder.build_index(_material())
    hood = builder.build_neighborhood(index, schema.paper_ref(D2), origin=schema.paper_ref(D1))
    shared = hood["shared_with_origin"]
    names = [i["name"] for i in shared["items"]]
    assert "計量の式" in names and "概念1" in names
    assert shared["fact"].startswith("来た元の論文『")
    assert "候補を含む" in shared["fact"]  # 概念1 は D2 では推定
    for item in shared["items"]:
        assert set(item) == {"ref", "name", "type_label", "sure"}
    assert builder.shared_with_origin(index, schema.paper_ref(D2), schema.paper_ref(D2)) is None
    assert builder.shared_with_origin(index, schema.paper_ref(D2), schema.entry_ref(E_PART)) is None
    assert "shared_with_origin" not in builder.build_neighborhood(index, schema.paper_ref(D2))


def test_shared_none_fact():
    index = builder.build_index(_material())
    shared = builder.shared_with_origin(index, schema.paper_ref(D3), schema.paper_ref(D2))
    assert shared["items"] == [] and shared["fact"] == schema.SHARED_FACT_NONE.format(origin="論文2")


def test_legend_separates_node_border_and_edge():
    lines = schema.legend()["lines"]
    assert "点の縁" in lines["node"] and "線" in lines["edge"]


# ---------------------------------------------------------------------------
# X4 — 対話の材料
# ---------------------------------------------------------------------------


def test_talk_material_keeps_long_notes_and_status():
    material = _material()
    long_text = "Sigma the response of the Weyl potential to matter perturbations " * 5
    material["appearances"].append({"entry_id": E_PART, "document_id": D1, "sure": False,
                                    "note": long_text, "note_kind": schema.NOTE_KIND_ANALYSIS})
    index = builder.build_index(material)
    cands = talk.build_candidates(index, schema.paper_ref(D1), "Weyl")
    part = next(c for c in cands if c["ref"] == schema.entry_ref(E_PART))
    assert len(part["notes"][0]["text"]) > schema.NOTE_MAX_CHARS
    assert part["status"] == schema.STATUS_LABEL_CANDIDATE
    _header, grounding = talk.prompt_parts(index, schema.paper_ref(D1), cands)
    assert "状態: 候補（未確認）" in grounding
    assert "perturbations Sigma the response" in grounding
    assert talk.ORIGINAL_TEXT_PLACES in talk.PROMPT_HEADER
    assert "名前が一致しているだけ" in talk.PROMPT_HEADER


def test_talk_candidates_include_same_field_papers_and_trail_word():
    index = builder.build_index(_material())
    # 中心が論文 D1 → 同じ分野（概念1）に位置づく D2 が候補に入る
    cands = talk.build_candidates(index, schema.paper_ref(D1), "先に読む論文")
    d2 = next(c for c in cands if c["ref"] == schema.paper_ref(D2))
    assert "同じ分野" in d2["relation"]
    # 中心が部品・通ってきた論文が D1 → 「現れる / 現れない」
    cands = talk.build_candidates(index, schema.entry_ref(E_STRATEGY), "誤差",
                                  trail=[schema.paper_ref(D1)])
    lines = {c["ref"]: c["trail_paper"] for c in cands}
    # 名前のある手法（D1 に確定で現れる）は親の型へ畳んで数える
    assert lines[schema.entry_ref(E_KIND)] == "通ってきた論文『論文1』に現れる"
    # 出発点が論文なら、中心が部品でもその論文と同じ分野の論文が入る
    assert any(c["ref"] == schema.paper_ref(D2) for c in cands)
    _h, grounding = talk.prompt_parts(index, schema.entry_ref(E_STRATEGY), cands, trail=[schema.paper_ref(D1)])
    assert "通ってきた論文: 通ってきた論文『論文1』に現れる" in grounding


def test_trail_paper_line_states():
    index = builder.build_index(_material())
    p1 = schema.paper_ref(D1)
    assert talk.trail_paper_line(index, schema.entry_ref(E_EQUATION), p1) == "通ってきた論文『論文1』に現れる"
    assert talk.trail_paper_line(index, schema.entry_ref(E_STRATEGY), p1).endswith("（候補を含む）")
    assert talk.trail_paper_line(index, schema.entry_ref(E_PART), p1) == "通ってきた論文『論文1』には現れない"
    assert talk.trail_paper_line(index, schema.paper_ref(D2), p1) == ""


# ---------------------------------------------------------------------------
# X7 — API の from
# ---------------------------------------------------------------------------


def test_neighborhood_from_param(monkeypatch):
    import pytest

    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    if str(BACKEND / "api") not in sys.path:
        sys.path.insert(0, str(BACKEND / "api"))
    from api.main import app
    from dependencies import _get_current_user
    import routes.knowledge_space as ks

    monkeypatch.setattr(ks, "list_research_visible_document_ids", lambda uid: {D1, D2})
    monkeypatch.setattr(ks, "load_index", lambda allowed: builder.build_index(_material(visible=tuple(sorted(allowed)))))
    app.dependency_overrides[_get_current_user] = lambda: {"id": "r1", "role": "RESEARCHER"}
    try:
        client = TestClient(app)
        url = "/api/admin/knowledge-space/neighborhood"
        r = client.get(url, params={"node": schema.paper_ref(D2), "from": schema.paper_ref(D1)})
        assert r.status_code == 200, r.text
        shared = r.json()["shared_with_origin"]
        assert shared["origin_ref"] == schema.paper_ref(D1) and shared["items"]
        # 読めない論文・論文でない・形が違う from は node と同じ 404
        for bad in (schema.paper_ref(D3), schema.entry_ref(E_PART), "nonsense"):
            rr = client.get(url, params={"node": schema.paper_ref(D2), "from": bad})
            assert rr.status_code == 404
        # from が無ければキーも無い
        assert "shared_with_origin" not in client.get(url, params={"node": schema.paper_ref(D2)}).json()
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


def test_paragraph_quote_is_labelled_as_paragraph():
    para = {"text": "P.", "source_quote": {"text": "Whole paragraph text.", "scope": "paragraph"}}
    note = sources.attack_claim_note(para)
    assert note["kind"] == schema.NOTE_KIND_PAPER and note["scope"] == "paragraph"
    merged = sources.merge_attack_notes(note, dict(note))
    assert merged[0]["role_label"] == schema.NOTE_ROLE_BOTH_PARAGRAPH
    material = _material()
    material["appearances"] = [{"entry_id": E_STRATEGY, "document_id": D1, "sure": True,
                                "notes": merged, "note": "", "note_kind": schema.NOTE_KIND_PAPER}]
    item = _item(builder.build_neighborhood(builder.build_index(material), schema.paper_ref(D1)),
                 schema.entry_ref(E_STRATEGY))
    assert item["notes"][0]["kind_label"] == schema.NOTE_KIND_PAPER_PARAGRAPH_LABEL
    assert item["note_kind_label"] == schema.NOTE_KIND_PAPER_PARAGRAPH_LABEL


class TestRound3LabelHonesty:
    """第 3 周: 段落しか取れない行は当の文を出す・位置づけの引用を「論文の文」と言わない。"""

    def test_paragraph_quote_with_found_sentence_shows_the_sentence(self):
        claim = {"text": "we focused only on real space",
                 "source_quote": {"text": "… long paragraph head … Finally, we focused only on real space. …",
                                  "scope": "paragraph", "sentence": "we focused only on real space"}}
        note = sources.attack_claim_note(claim)
        assert note == {"text": "we focused only on real space", "kind": schema.NOTE_KIND_PAPER, "scope": ""}

    def test_paragraph_quote_without_sentence_stays_paragraph(self):
        claim = {"text": "rewritten claim", "source_quote": {"text": "Some paragraph.", "scope": "paragraph"}}
        note = sources.attack_claim_note(claim)
        assert note["scope"] == "paragraph" and note["kind"] == schema.NOTE_KIND_PAPER

    def test_pick_source_quote_returns_the_sentence_cut_from_the_paragraph(self):
        from core.attack_patterns import derive

        paragraph = "Third, we assumed the lowest order. " * 30 + "Finally, We Focused only on real space."
        rows = [{"block_id": "b1", "evidence_role": "source_quote", "evidence_text": paragraph,
                 "span_start": 0, "span_end": len(paragraph), "section_id": "s1"}]
        quote = derive.pick_source_quote({"block_id": "b1", "text": "finally, we focused only on real space."}, rows)
        assert quote["scope"] == "paragraph"
        # 逐語の切り出し（大文字小文字は段落のまま）。
        assert quote["sentence"] == "Finally, We Focused only on real space."

    def test_placement_note_uses_the_landscape_source_label(self):
        item = builder._note_item("A claim-like sentence.", schema.NOTE_KIND_ANALYSIS,
                                  kind_label="論文の主張からの引用")
        dto = builder._note_dto(item)
        assert dto["kind"] == schema.NOTE_KIND_ANALYSIS
        assert dto["kind_label"] == "論文の主張からの引用"

    def test_load_placements_never_labels_quotes_as_paper_text(self):
        import inspect

        src = inspect.getsource(sources.load_placements)
        assert "_NOTE_PAPER" not in src
        assert "evidence_source_label" in src
