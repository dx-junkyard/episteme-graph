"""知識の空間 — core の純関数（``docs/features/knowledge_space_design.md`` §3 / §4 / §7）。

読み取りは fake の材料で差し替える（DB に接続しない）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import atlas, atlas_correspondence  # noqa: E402
from core.attack_patterns import store as attack_store  # noqa: E402
from core.knowledge_space import builder, schema, search  # noqa: E402
from core.method_cards import store as method_store  # noqa: E402

D1 = "11111111-1111-1111-1111-111111111111"
D2 = "22222222-2222-2222-2222-222222222222"
D3 = "33333333-3333-3333-3333-333333333333"
HIDDEN = "99999999-9999-9999-9999-999999999999"

E_FAMILY = "aaaaaaaa-0000-0000-0000-000000000001"
E_KIND = "aaaaaaaa-0000-0000-0000-000000000002"
E_NAMED = "aaaaaaaa-0000-0000-0000-000000000003"
E_STRATEGY = "aaaaaaaa-0000-0000-0000-000000000004"
E_EQUATION = "aaaaaaaa-0000-0000-0000-000000000005"
E_PART = "aaaaaaaa-0000-0000-0000-000000000006"
E_HIDDEN_CAND = "aaaaaaaa-0000-0000-0000-000000000007"
E_LONELY = "aaaaaaaa-0000-0000-0000-000000000008"


def _method_entry(entry_id, seed_key, name, method_card, review_status="candidate"):
    raw = {
        "id": entry_id, "name": name, "aliases": [], "summary": "", "body": {"method_card": method_card},
        "review_status": review_status, "latest_version_no": 0, "candidate_key": seed_key,
    }
    return {
        "entry_id": entry_id, "entry_type": "method", "name": name, "aliases": [], "summary": "",
        "review_status": review_status, "source_document_ids": [],
        "method_card": method_store.card_row(raw), "attack_card": None,
    }


def _strategy_entry():
    seeds = json.loads((BACKEND / "library_common" / "attack_cards.json").read_text(encoding="utf-8"))
    seed = next(s for s in seeds if s["seed_key"] == "ak|truncate-expansion")
    raw = {
        "id": E_STRATEGY, "name": seed["name"], "summary": seed["summary"], "body": seed["body"],
        "review_status": "candidate", "latest_version_no": 0, "candidate_key": seed["seed_key"],
    }
    row = attack_store.card_row(raw)
    assert row is not None
    return {
        "entry_id": E_STRATEGY, "entry_type": "strategy", "name": seed["name"], "aliases": [],
        "summary": seed["summary"], "review_status": "candidate", "source_document_ids": [],
        "method_card": None, "attack_card": row,
    }


def _plain_entry(entry_id, entry_type, name, *, review_status="confirmed", sources=(), aliases=(), summary=""):
    return {
        "entry_id": entry_id, "entry_type": entry_type, "name": name, "aliases": list(aliases),
        "summary": summary, "review_status": review_status, "source_document_ids": list(sources),
        "method_card": None, "attack_card": None,
    }


def _skeleton(version, regions, migrations=()):
    return atlas.AtlasSkeleton(
        cartridge="demo", status="frozen", version=version,
        regions=tuple(
            atlas.SkeletonRegion(id=rid, label=rlabel, concepts=tuple(
                atlas.SkeletonConcept(id=cid, label=clabel) for cid, clabel in concepts
            ))
            for rid, rlabel, concepts in regions
        ),
        id_migrations=tuple(atlas.IdMigration(from_id=f, to_id=t, version=version) for f, t in migrations),
    )


def _material(visible=(D1, D2, D3)):
    old = _skeleton("1", [("r1", "領域A", [("c_old", "旧概念")])])
    new = _skeleton("2", [("r1", "領域A", [("c1", "概念1"), ("c2", "概念2")])], migrations=[("c_old", "c1")])
    resolver = atlas_correspondence.build_node_resolver([old, new])
    return {
        "visible_document_ids": list(visible),
        "documents": {d: f"論文{d[0]}" for d in visible},
        "entries": [
            _method_entry(E_FAMILY, "mc|family|approximates", "近似",
                          {"key": "family:approximates", "card": {"one_line": "近似する族"}}),
            _method_entry(E_KIND, "mc|kind|approximates.truncate_order", "次数で打ち切る",
                          {"key": "kind:approximates.truncate_order", "serves": ["strategy:truncate-expansion"],
                           "card": {"one_line": "次数で止める"}}),
            _method_entry(E_NAMED, "mc|named|taylor", "テイラー展開",
                          {"key": "named:taylor", "parent": "kind:approximates.truncate_order",
                           "card": {"one_line": "テイラーで展開する"}}),
            _strategy_entry(),
            _plain_entry(E_EQUATION, "equation", "[T1] 計量の式", review_status="candidate"),
            _plain_entry(E_PART, "theory", "密度ゆらぎ", aliases=["density fluctuation"], summary="ゆらぎの理論"),
            _plain_entry(E_HIDDEN_CAND, "theory", "見えない候補", review_status="candidate", sources=[HIDDEN]),
            _plain_entry(E_LONELY, "concept", "孤立した概念"),
        ],
        "appearances": [
            {"entry_id": E_NAMED, "document_id": D1, "sure": True, "note": "テイラー展開を使う"},
            {"entry_id": E_STRATEGY, "document_id": D1, "sure": False, "note": ""},
            {"entry_id": E_EQUATION, "document_id": D1, "sure": True, "note": "式の逐語"},
            {"entry_id": E_EQUATION, "document_id": D2, "sure": True, "note": ""},
            {"entry_id": E_PART, "document_id": D2, "sure": False, "note": ""},
            # 読めない論文への線（材料に紛れても点にも勘定にも入らない）
            {"entry_id": E_PART, "document_id": HIDDEN, "sure": True, "note": ""},
        ],
        "method_appearances": [
            {"card_key": "kind:approximates.truncate_order", "document_id": D3, "sure": False, "note": "次数まで"},
        ],
        "placements": [
            {"domain_key": "demo", "node_id": "c_old", "document_id": D1, "sure": True, "note": "引用"},
            {"domain_key": "demo", "node_id": "c1", "document_id": D2, "sure": False, "note": ""},
            {"domain_key": "demo", "node_id": "gone", "document_id": D3, "sure": True, "note": ""},
        ],
        "maps": [{"domain_key": "demo", "domain_name": "デモ分野", "lifecycle": "active",
                  "skeleton": new, "resolver": resolver}],
    }


@pytest.fixture()
def index():
    return builder.build_index(_material())


def _group(dto, key):
    return next((g for g in dto["groups"] if g["key"] == key), None)


def test_refs_round_trip():
    assert schema.parse_ref(schema.paper_ref(D1)) == ("paper", (D1,))
    assert schema.parse_ref("field:demo:a:b") == ("field", ("demo", "a:b"))
    for bad in ("", "paper:", "paper:not-a-uuid", "entry:x", "field:demo", "other:1", "x" * 500):
        assert schema.parse_ref(bad) is None


def test_paper_center_groups_and_folding(index):
    dto = builder.build_neighborhood(index, schema.paper_ref(D1))
    center = dto["center"]
    assert center["type"] == "paper" and center["level"] == 0 and center["fill"] == 3
    assert center["open"] == {"kind": "graph_review", "document_id": D1, "title": "論文1"}
    keys = [g["key"] for g in dto["groups"]]
    # placed → appears の順。論文から見た「現れる部品」は種類ごとのまとまりに分ける（攻略の型 → 手法 → 式の形 → そのほか）
    assert keys[0] == "placed:in"
    appears_keys = [k for k in keys if k.startswith("appears:in")]
    assert appears_keys and all(k.count(":") == 2 for k in appears_keys)
    order = [k.split(":")[2] for k in appears_keys]
    assert order == [t for t in schema.APPEARS_IN_SPLIT_ORDER if t in order]
    for g in dto["groups"]:
        if g["key"].startswith("appears:in:"):
            split = g["key"].split(":")[2]
            assert g["label"] == schema.APPEARS_IN_SPLIT_LABELS[split]
            assert {i["node"]["type"] for i in g["items"]} == {split}
    placed = _group(dto, "placed:in")
    assert [i["node"]["ref"] for i in placed["items"]] == [schema.field_ref("demo", "c1")]  # 旧版 → 現行版へ読み替え
    assert placed["items"][0]["sure"] is True and placed["items"][0]["status_label"] == "確定"
    appears_items = [i for g in dto["groups"] if g["key"].startswith("appears:in:") for i in g["items"]]
    refs = [i["node"]["ref"] for i in appears_items]
    # 名前のある手法は親の型へ畳む
    assert schema.entry_ref(E_NAMED) not in refs
    methods = _group(dto, "appears:in:method")
    kind_item = next(i for i in methods["items"] if i["node"]["ref"] == schema.entry_ref(E_KIND))
    assert kind_item["folded"] is True and kind_item["sure"] is True
    # まとまりの中は 確定 → 濃い → 名前 の順
    for g in dto["groups"]:
        sures = [i["sure"] for i in g["items"]]
        assert sures == sorted(sures, reverse=True)
    # 段の印を名前から外す
    eq = next(i for i in appears_items if i["node"]["ref"] == schema.entry_ref(E_EQUATION))
    assert eq["node"]["name"] == "計量の式" and eq["note"] == "式の逐語"
    assert "facts" not in eq["node"] and "open" not in eq["node"]


def test_named_center_is_not_folded(index):
    dto = builder.build_neighborhood(index, schema.entry_ref(E_NAMED))
    appears = _group(dto, "appears:out")
    assert [i["node"]["ref"] for i in appears["items"]] == [schema.paper_ref(D1)]
    family = _group(dto, "family:in")
    assert family["items"][0]["node"]["ref"] == schema.entry_ref(E_KIND)
    assert dto["center"]["open"] == {"kind": "method_card", "card_key": "named:taylor"}


def test_kind_center_family_children_and_serves(index):
    dto = builder.build_neighborhood(index, schema.entry_ref(E_KIND))
    assert dto["center"]["has_children"] is True
    children = _group(dto, "family:out")
    assert [i["node"]["ref"] for i in children["items"]] == [schema.entry_ref(E_NAMED)]
    assert children["items"][0]["status_label"] == schema.STATUS_LABEL_DEFINITION
    serves = _group(dto, "serves:in")
    assert serves["items"][0]["node"]["ref"] == schema.entry_ref(E_STRATEGY)
    assert serves["items"][0]["sure"] is False  # 常に点線
    order = [g["rel"] for g in dto["groups"]]
    assert order == sorted(order, key=schema.REL_ORDER.index)


def test_strategy_center_folds_named_and_extra(index):
    dto = builder.build_neighborhood(index, schema.entry_ref(E_STRATEGY))
    assert dto["center"]["open"] == {"kind": "strategy_card", "strategy_key": "strategy:truncate-expansion"}
    assert any(x.startswith("手放すもの") for x in dto["center"]["extra"])
    serves = _group(dto, "serves:out")
    refs = [i["node"]["ref"] for i in serves["items"]]
    assert refs == [schema.entry_ref(E_KIND)]  # 名前のある手法は型へ畳まれ、1 つにまとまる


def test_fill_levels_and_lifting(index):
    nodes = index["nodes"]
    assert nodes[schema.entry_ref(E_EQUATION)]["fill"] == 3  # 確定 2 本
    assert nodes[schema.entry_ref(E_NAMED)]["fill"] == 2  # 確定 1 本
    assert nodes[schema.entry_ref(E_STRATEGY)]["fill"] == 1  # 候補だけ
    assert nodes[schema.entry_ref(E_PART)]["fill"] == 1  # 読めない論文の確定は数えない
    assert nodes[schema.entry_ref(E_LONELY)]["fill"] == 0
    # 型は直接は候補だけだが、下の名前のある手法（確定 1 本）まで上がる。族はさらにその上
    assert nodes[schema.entry_ref(E_KIND)]["fill"] == 2
    assert nodes[schema.entry_ref(E_FAMILY)]["fill"] == 2
    # 分野: 概念 1 は 2 本 → 中、領域は概念まで上がる。読み替えられない配置は入らない
    assert nodes[schema.field_ref("demo", "c1")]["fill"] == 2
    assert nodes[schema.field_ref("demo", "c2")]["fill"] == 0
    assert nodes[schema.field_ref("demo", "r1")]["fill"] == 2


def test_invisible_papers_never_become_points(index):
    assert schema.paper_ref(HIDDEN) not in index["nodes"]
    assert schema.entry_ref(E_HIDDEN_CAND) not in index["nodes"]  # 出どころが読めない候補のエントリ
    assert builder.build_neighborhood(index, schema.paper_ref(HIDDEN)) is None
    empty = builder.build_index(_material(visible=()))
    assert not any(r.startswith("paper:") for r in empty["nodes"])


def test_facts_closed_world(index):
    lonely = builder.build_neighborhood(index, schema.entry_ref(E_LONELY))
    assert lonely["center"]["facts"] == [schema.FACT_ENTRY_NO_EXAMPLE]
    assert lonely["groups"] == []
    empty_field = builder.build_neighborhood(index, schema.field_ref("demo", "c2"))
    assert empty_field["center"]["facts"] == [schema.FACT_FIELD_NO_PAPER]
    assert _group(empty_field, "contains:in")["items"][0]["node"]["ref"] == schema.field_ref("demo", "r1")
    assert builder.build_neighborhood(index, schema.paper_ref(D1))["center"]["facts"] == []


def test_preview_excludes_center_and_ring(index):
    dto = builder.build_neighborhood(index, schema.paper_ref(D1))
    ring = {i["node"]["ref"] for g in dto["groups"] for i in g["items"]} | {dto["center"]["ref"]}
    for g in dto["groups"]:
        for item in g["items"]:
            assert len(item["preview"]) <= schema.PREVIEW_LIMIT
            assert not ({p["ref"] for p in item["preview"]} & ring)


def test_group_limit_truncates():
    material = _material()
    docs = [f"{i:08d}-0000-0000-0000-000000000000" for i in range(45)]
    material["visible_document_ids"] = docs
    material["documents"] = {d: f"論文{i}" for i, d in enumerate(docs)}
    material["appearances"] = [{"entry_id": E_PART, "document_id": d, "sure": True, "note": ""} for d in docs]
    material["method_appearances"] = []
    material["placements"] = []
    idx = builder.build_index(material)
    dto = builder.build_neighborhood(idx, schema.entry_ref(E_PART))
    group = _group(dto, "appears:out")
    assert len(group["items"]) == schema.GROUP_LIMIT and group["truncated"] is True


def _walk_keys(value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(k)
            _walk_keys(v, out)
    elif isinstance(value, list):
        for v in value:
            _walk_keys(v, out)
    return out


NUMERIC_KEYS = {"count", "counts", "total", "confidence", "weight", "score", "cosine", "similarity", "n"}


def test_dto_has_no_numeric_keys_or_private_keys(index):
    for ref in list(index["nodes"]):
        dto = builder.build_neighborhood(index, ref)
        keys = _walk_keys(dto, set())
        assert not (keys & NUMERIC_KEYS), ref
        assert not any(k.startswith("_") for k in keys), ref


def test_legend_vocabulary(index):
    legend = builder.build_neighborhood(index, schema.paper_ref(D1))["legend"]
    assert [t["type"] for t in legend["types"]] == list(schema.TYPES)
    assert len(legend["fills"]) == 4
    assert set(legend["lines"]) == {"sure", "unsure", "stacked", "node", "edge"}
    assert legend["titles"]["types"]


def test_type_label_reflects_sub_and_entry_type(index):
    nodes = index["nodes"]
    assert nodes[schema.entry_ref(E_FAMILY)]["type_label"] == "手法（族）"
    assert nodes[schema.field_ref("demo", "r1")]["type_label"] == "分野（領域）"
    assert nodes[schema.entry_ref(E_PART)]["type_label"] == "理論"


def test_search_order_and_visibility(index):
    assert [r["ref"] for r in search.find_candidates(index, "密度ゆらぎ")][0] == schema.entry_ref(E_PART)
    alias = search.find_candidates(index, "Density Fluctuation")
    assert alias[0]["ref"] == schema.entry_ref(E_PART)  # 別名の正規化の完全一致
    partial = search.find_candidates(index, "テイラー")
    assert partial[0]["ref"] == schema.entry_ref(E_NAMED)
    assert search.find_candidates(index, "見えない候補") == []
    assert search.find_candidates(index, "論文") and all(
        r["ref"] != schema.paper_ref(HIDDEN) for r in search.find_candidates(index, "論文", limit=50)
    )
    assert len(search.find_candidates(index, "概念", limit=50)) >= 2
    none = search.search(index, "zzzz")
    assert none == {"results": [], "fact": schema.FACT_SEARCH_NONE}
    assert "fact" not in search.search(index, "近似")
    assert len(search.search(index, "論")["results"]) <= schema.SEARCH_LIMIT


# ---------------------------------------------------------------------------
# 第 1 周の是正（JUDGE.md §5 担当 A: B2 / B3 / B5 / B6 / B11）
# ---------------------------------------------------------------------------

D_TEX = "44444444-4444-4444-4444-444444444444"
D_PDF = "55555555-5555-5555-5555-555555555555"


def _two_imports_material():
    material = _material(visible=(D1, D_TEX, D_PDF))
    material["documents"] = {D1: "論文1", D_TEX: "同じ論文", D_PDF: "同じ論文"}
    material["document_rows"] = [
        {"id": D1, "title": "論文1", "filename": "a.pdf", "source_url": "", "created_at": "2026-07-01"},
        {"id": D_TEX, "title": "同じ論文", "filename": "arXiv-2401.00001v1.tar.gz",
         "source_url": "https://arxiv.org/abs/2401.00001", "created_at": "2026-07-02T00:00:00"},
        {"id": D_PDF, "title": "同じ論文", "filename": "arXiv-2401.00001v1.pdf",
         "source_url": "https://arxiv.org/pdf/2401.00001", "created_at": "2026-10-02T00:00:00"},
    ]
    material["appearances"] = [
        {"entry_id": E_EQUATION, "document_id": D_TEX, "sure": True, "note": ""},
        {"entry_id": E_EQUATION, "document_id": D_PDF, "sure": True, "note": ""},
    ]
    return material


def test_same_paper_two_imports_named_apart_and_counted_once():
    index = builder.build_index(_two_imports_material())
    tex = index["nodes"][schema.paper_ref(D_TEX)]["name"]
    pdf = index["nodes"][schema.paper_ref(D_PDF)]["name"]
    assert tex != pdf and "取り込み 2026-07-02" in tex and "取り込み 2026-10-02" in pdf
    assert index["nodes"][schema.paper_ref(D1)]["name"] == "論文1"  # 重ならない題はそのまま
    # 別の取り込み 2 本は「論文 1 本に現れる」（別の論文 2 本以上ではない）
    assert index["nodes"][schema.entry_ref(E_EQUATION)]["fill"] == 2


def _item(dto, ref):
    return next(it for g in dto["groups"] for it in g["items"] if it["node"]["ref"] == ref)


def test_note_kind_and_name_repeat_dropped():
    material = _material()
    material["method_appearances"] = [
        {"card_key": "kind:approximates.truncate_order", "document_id": D3, "sure": False,
         "note": "Truncates at second order.", "note_kind": schema.NOTE_KIND_ANALYSIS, "step": "der_1:step_002"},
    ]
    material["appearances"].append({"entry_id": E_PART, "document_id": D3, "sure": False,
                                    "note": "密度ゆらぎ", "note_kind": schema.NOTE_KIND_ANALYSIS})
    index = builder.build_index(material)
    hood = builder.build_neighborhood(index, schema.paper_ref(D3))
    method = _item(hood, schema.entry_ref(E_KIND))
    assert method["note_kind"] == schema.NOTE_KIND_ANALYSIS
    assert method["note_kind_label"] == "解析の要約"
    assert method["notes"][0]["kind_label"] == "解析の要約"
    assert method["open"] == {"kind": "method_card", "card_key": "kind:approximates.truncate_order",
                              "document_id": D3, "step_ref": "der_1:step_002"}
    part = _item(hood, schema.entry_ref(E_PART))
    assert part["note"] == "" and part["note_kind"] == schema.NOTE_KIND_NONE and part["notes"] == []
    # 位置づけの引用は論文の文
    placed = _item(builder.build_neighborhood(index, schema.paper_ref(D1)), schema.field_ref("demo", "c1"))
    assert placed["note_kind"] == schema.NOTE_KIND_PAPER and placed["note"] == "引用"


def test_attack_notes_roles_and_concession_here():
    material = _material()
    material["appearances"] = [{
        "entry_id": E_STRATEGY, "document_id": D1, "sure": False,
        "note": "The expansion diverges.", "note_kind": schema.NOTE_KIND_PAPER,
        "notes": [
            {"role_label": schema.NOTE_ROLE_OBSTACLE, "text": "The expansion diverges.", "kind": schema.NOTE_KIND_PAPER},
            {"role_label": schema.NOTE_ROLE_CONCESSION, "text": "We ignore loops.", "kind": schema.NOTE_KIND_ANALYSIS},
        ],
        "concession_kind": "assurance",
    }]
    index = builder.build_index(material)
    item = _item(builder.build_neighborhood(index, schema.paper_ref(D1)), schema.entry_ref(E_STRATEGY))
    assert [n["role_label"] for n in item["notes"]] == ["何に阻まれたか", "何を手放したか"]
    assert [n["kind"] for n in item["notes"]] == [schema.NOTE_KIND_PAPER, schema.NOTE_KIND_ANALYSIS]
    assert item["note"] == "The expansion diverges." and item["note_kind_label"] == "論文の文"
    assert item["context_facts"] == ["この論文で手放すもの: 確かさの保証を手放す（攻略の型のカードでは: 細部を手放す）"]
    assert item["open"]["kind"] == "strategy_card" and item["open"]["document_id"] == D1
    assert "step_ref" not in item["open"]
    # 中心が攻略の型のとき、論文側の item には「この論文で」を付けない
    back = _item(builder.build_neighborhood(index, schema.entry_ref(E_STRATEGY)), schema.paper_ref(D1))
    assert back["context_facts"] == [] and "open" not in back


def test_perspective_fact_and_preview_sure():
    material = _material()
    for p in material["placements"]:
        p["perspective"] = "application"
    index = builder.build_index(material)
    hood = builder.build_neighborhood(index, schema.paper_ref(D1))
    placed = _item(hood, schema.field_ref("demo", "c1"))
    assert placed["context_facts"] == ["観点: 応用から"]
    for group in hood["groups"]:
        for it in group["items"]:
            for pv in it["preview"]:
                assert isinstance(pv["sure"], bool)
