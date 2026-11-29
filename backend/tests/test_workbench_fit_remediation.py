"""作業台の 2026-11-26 是正（設計書 §11.10）のテスト（実 DB・実 embedding・実 LLM 不使用）。

- 当てはまりの相対の判定（どのノードにも特に近くない論文ははみ出す・大きいノードの吸い込みが止まる）
- 2 軸の枠で論文を軸ごとに置く（論文 × 軸）
- 前回との差に「ノードを移った論文」
- 2 つの枠の比較の対応表（同じ論文がそれぞれどこに入ったか）
- AI の文のプロンプト内の持ち手（D5）を題に置き換える
- 論文の中の式の一覧（内部 ID を表示に使わない）・共通ライブラリの決定論の照合
- 共有: 層「式」は equation、結んだ実在の式だけを同一性リンクの候補にする
- API: 式の実在検査（422）・読めない論文の式の一覧（404）・置き方の軸の指定
"""

from __future__ import annotations

import math
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.workbench import compare, fit, library_lookup, material, paper_elements, schema, share  # noqa: E402
from tests.workbench_fakes import FakeSession, FakeStore, doc_id, vec  # noqa: E402


def unit(angle_deg: float) -> list[float]:
    a = math.radians(angle_deg)
    return [math.cos(a), math.sin(a)]


# ---------------------------------------------------------------------------
# 相対の判定
# ---------------------------------------------------------------------------


class TestRelativeAssignment:
    def _corpus(self):
        # どの論文も 2 つのノードの両方に cosine 0.8 前後で近い（同じ分野のコーパス）。
        # 絶対の閾値（0.36 / 0.30）では全部「かなり近い」になる状況を作る。
        nodes = {"hub": unit(0), "niche": unit(30)}
        docs = {f"d{i}": unit(10 + i) for i in range(8)}
        docs["niche_paper"] = unit(32)  # niche に特に近い
        docs["outsider"] = unit(-35)    # どちらにも、範囲の平均より近くない
        return docs, nodes

    def test_relative_mode_is_used_with_enough_documents(self):
        docs, nodes = self._corpus()
        result = fit.assign_placements(docs, nodes)
        assert result["method"] == schema.FIT_METHOD_RELATIVE

    def test_absolute_thresholds_alone_would_place_everything(self):
        docs, nodes = self._corpus()
        result = fit.assign_placements(docs, nodes, relative_min_documents=10_000)
        assert result["method"] == schema.FIT_METHOD_ABSOLUTE
        assert all(v[schema.NO_AXIS_KEY]["node_id"] for v in result["assignments"].values())

    def test_outsider_overflows_and_niche_is_not_absorbed_by_hub(self):
        docs, nodes = self._corpus()
        out = fit.assign_placements(docs, nodes)["assignments"]
        assert out["outsider"][schema.NO_AXIS_KEY] == {"node_id": None, "nearness": None}
        assert out["niche_paper"][schema.NO_AXIS_KEY]["node_id"] == "niche"

    def test_absolute_floor_is_kept(self):
        # 範囲の中で相対的に近くても、cosine が絶対の下限に届かなければ置かない。
        nodes = {"n": [1.0, 0.0]}
        docs = {f"d{i}": unit(85 + i) for i in range(6)}  # cosine は 0.09〜-0.0
        out = fit.assign_placements(docs, nodes)["assignments"]
        assert all(v[schema.NO_AXIS_KEY]["node_id"] is None for v in out.values())

    def test_each_axis_gets_its_own_placement(self):
        nodes = {"a1": unit(0), "a2": unit(90), "b1": unit(45), "b2": unit(-45)}
        groups = {"AX": ["a1", "a2"], "BX": ["b1", "b2"]}
        docs = {f"d{i}": unit(i * 30 - 60) for i in range(8)}
        out = fit.assign_placements(docs, nodes, groups=groups)["assignments"]
        for per_axis in out.values():
            assert set(per_axis) == {"AX", "BX"}
            for axis, v in per_axis.items():
                assert v["node_id"] is None or v["node_id"] in groups[axis]


class TestAxisGroups:
    def test_nearest_axis_ancestor(self):
        nodes = [
            {"id": "ax", "kind": "axis", "parent_id": None, "status": "active"},
            {"id": "r", "kind": "region", "parent_id": "ax", "status": "active"},
            {"id": "c", "kind": "concept", "parent_id": "r", "status": "active"},
            {"id": "free", "kind": "region", "parent_id": None, "status": "active"},
        ]
        assert fit.node_axis_keys(nodes) == {"r": "ax", "c": "ax", "free": schema.NO_AXIS_KEY}
        assert fit.axis_groups(nodes) == {"ax": ["c", "r"], schema.NO_AXIS_KEY: ["free"]}

    def test_retired_axis_does_not_group(self):
        nodes = [
            {"id": "ax", "kind": "axis", "parent_id": None, "status": "retired"},
            {"id": "r", "kind": "region", "parent_id": "ax", "status": "active"},
        ]
        assert fit.node_axis_keys(nodes) == {"r": schema.NO_AXIS_KEY}

    def test_summary_counts_a_document_once_per_axis(self):
        d = doc_id(1)
        rows = [
            {"document_id": d, "source": "vector", "status": "proposed", "node_id": "r1", "axis_key": "AX"},
            {"document_id": d, "source": "vector", "status": "proposed", "node_id": None, "axis_key": "BX"},
        ]
        s = fit.summarize_placements(rows, [d], include_vector=True, node_axis={"r1": "AX"}, groups=["AX", "BX"])
        assert s["nodes"] == {"r1": [d]}
        assert s["overflow"] == []  # 1 つの軸で置ければ「置けた」
        assert s["axes"]["BX"]["overflow"] == [d]

    def test_newest_row_wins_per_axis(self):
        d = doc_id(1)
        rows = [
            {"document_id": d, "source": "vector", "status": "proposed", "node_id": "r1",
             "axis_key": schema.NO_AXIS_KEY, "updated_at": "2026-11-20T00:00:00"},
            {"document_id": d, "source": "vector", "status": "proposed", "node_id": None,
             "axis_key": "AX", "updated_at": "2026-11-26T00:00:00"},
        ]
        eff = fit.effective_placements(rows, {"r1": "AX"})
        assert len(eff) == 1 and eff[0]["node_id"] is None


class TestDiffMoved:
    def test_moved_documents_are_reported(self):
        a, b = doc_id(1), doc_id(2)
        prev = {"nodes": {"n1": [a, b]}, "overflow": []}
        cur = {"nodes": {"n1": [a], "n2": [b]}, "overflow": []}
        d = fit.diff_fits(prev, cur)
        assert d["newly_placed"] == [] and d["newly_overflow"] == []
        assert d["moved"] == [{"document_id": b, "from_node_ids": ["n1"], "to_node_ids": ["n2"]}]


class TestCompareCross:
    def test_cross_shows_where_each_document_went(self):
        a, b = doc_id(1), doc_id(2)
        pa = [{"document_id": a, "node_id": "x"}, {"document_id": b, "node_id": "x"}]
        pb = [{"document_id": a, "node_id": "p"}, {"document_id": b, "node_id": "q"}]
        out = compare.compare_frames(scope_a=[a, b], scope_b=[a, b], placements_a=pa, placements_b=pb)
        assert out["only_a_placed"] == [] and out["only_b_placed"] == []
        assert {(c["a_node_id"], c["b_node_id"]) for c in out["cross"]} == {("x", "p"), ("x", "q")}
        assert {p["document_id"]: p["b_node_ids"] for p in out["pairs"]} == {a: ["p"], b: ["q"]}


# ---------------------------------------------------------------------------
# AI の文の持ち手
# ---------------------------------------------------------------------------


class TestReplaceHandles:
    MATERIAL = {"documents": [{"handle": "D5", "title": "Can Fingers of God be Resummed?"}, {"handle": "D7", "title": "論文七"}]}

    def test_handles_become_titles(self):
        text = "D5 は FoG を扱い、D7 と D23 はまたがる。"
        out = material.replace_handles(text, self.MATERIAL)
        assert "「Can Fingers of God be Resummed?」" in out and "「論文七」" in out
        assert "D5" not in out and "D7" not in out
        assert "D23" in out  # 素材表に無い持ち手は推測しない

    def test_does_not_touch_other_tokens(self):
        assert material.replace_handles("3D5 と CD7 と D5x", self.MATERIAL) == "3D5 と CD7 と D5x"

    def test_challenger_and_rival_apply_it(self):
        from core.workbench import challenger, rival

        assert "replace_handles(" in Path(challenger.__file__).read_text(encoding="utf-8")
        assert "replace_handles(" in Path(rival.__file__).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 論文の中の式・共通ライブラリ
# ---------------------------------------------------------------------------


class TestPaperElements:
    def test_equation_item_hides_internal_ids(self):
        item = paper_elements.equation_item(
            {"agent_equation_id": "eq_tex_b88", "label": "eq:Pi-ij", "latex": r"\Pi^{[1]}_{ij} = \partial_i\partial_j\Phi",
             "section_id": "sec_3", "page": 4, "defined_symbols": []},
            {"sec_3": "3 Bias expansion"},
        )
        assert item["element_id"] == "eq_tex_b88"  # 操作の宛先としてだけ
        assert "eq_tex_b88" not in item["display_label"] and "eq:Pi-ij" not in item["display_label"]
        assert item["latex"] and item["section_title"] == "3 Bias expansion"

    def test_internal_id_detector(self):
        assert paper_elements.looks_like_internal_id("eq_tex_b88")
        assert not paper_elements.looks_like_internal_id("木レベルの Kaiser 項")

    def test_unreadable_document_is_none(self):
        assert paper_elements.list_paper_elements(
            FakeSession(), document_id=doc_id(1), allowed_document_ids=[doc_id(2)]
        ) is None


class TestLibraryLookup:
    ENTRIES = [
        {"id": "e1", "name": "Kaiser 公式", "entry_type_label": "式", "summary": "", "labels": ["Kaiser formula"], "form_latex": ""},
        {"id": "e2", "name": "ガウス雑音", "entry_type_label": "雑音源", "summary": "", "labels": [], "form_latex": ""},
        {"id": "e3", "name": "パワースペクトルの定義", "entry_type_label": "式", "summary": "",
         "labels": [], "form_latex": r"\langle \delta(k) \delta(k') \rangle = (2\pi)^3 \delta_D(k+k') P(k)"},
    ]

    def test_same_name_via_alternate_label(self):
        out = library_lookup.match_entries(self.ENTRIES, name="[S1] Kaiser formula")
        assert [m["entry_id"] for m in out] == ["e1"] and out[0]["reasons"] == ["same_name"]

    def test_no_substring_match(self):
        # 「雑音」を含むだけの別物には当てない（部分文字列一致を使わない）。
        assert library_lookup.match_entries(self.ENTRIES, name="雑音") == []

    def test_same_form(self):
        out = library_lookup.match_entries(
            self.ENTRIES, name="2 点相関", statement=r"$\langle \delta(q) \delta(q') \rangle = (2\pi)^3 \delta_D(q+q') P(q)$"
        )
        assert out and out[0]["entry_id"] == "e3" and "same_form" in out[0]["reasons"]

    def test_returns_no_numbers_and_no_sources(self):
        out = library_lookup.match_entries(self.ENTRIES, name="Kaiser 公式")
        assert set(out[0]) == {"entry_id", "name", "entry_type_label", "summary", "reasons", "reason_labels"}


# ---------------------------------------------------------------------------
# 共有
# ---------------------------------------------------------------------------


class TestShareEquation:
    def test_equation_layer_is_equation_entry(self):
        assert share.entry_type_for_layer(schema.PART_LAYER_EQUATION) == "equation"

    def test_only_existing_equations_become_link_candidates(self):
        made = []

        def fake_create(ref, entry_id, **kwargs):
            made.append((ref.element_type, ref.element_id, ref.document_id, entry_id, kwargs["mapping_justification"]))
            return {"id": "link", "outcome": "created"}

        def fake_resolve(session, *, document_id, element_refs, allowed_document_ids):
            return {("equation", "eq_ok"): {"latex": "x", "display_label": "式 (1)"}}

        d = doc_id(1)
        instances = [
            {"id": "i1", "document_id": d, "element_type": "equation", "element_id": "eq_ok"},
            {"id": "i2", "document_id": d, "element_type": "equation", "element_id": "木レベルの Kaiser 項"},
            {"id": "i3", "document_id": d, "element_type": "passage", "element_id": ""},
        ]
        out = share.link_instances(
            FakeSession(), owner_id=str(uuid.UUID(int=10)), entry_id="entry", instances=instances,
            allowed_document_ids=[d], create_link_candidate=fake_create, resolve_elements=fake_resolve,
        )
        assert made == [("equation", "eq_ok", d, "entry", "manual_curation")]
        assert [o["instance_id"] for o in out] == ["i1"]


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from api.main import app
    from dependencies import _get_current_user
    from routes import workbench as wb

    student = {"id": str(uuid.UUID(int=10)), "role": "STUDENT"}
    d1, d2 = doc_id(1), doc_id(2)
    fake = FakeStore()
    for module in (wb, fit, share):
        monkeypatch.setattr(module, "store", fake)
    monkeypatch.setattr(wb, "_session", FakeSession)
    monkeypatch.setattr(wb, "_visible", lambda uid: [d1])
    monkeypatch.setattr(wb, "_document_titles", lambda session, ids, visible: {d: "論文" for d in ids if d in visible})
    monkeypatch.setattr(fit, "_default_embed", lambda texts, *, owner_id: [vec(1, 0) for _ in texts])
    monkeypatch.setattr(fit, "_default_centroid", lambda session, doc: vec(1, 0))
    monkeypatch.setattr(
        wb.wb_elements, "resolve_elements",
        lambda session, *, document_id, element_refs, allowed_document_ids: (
            {("equation", "eq_ok"): {"display_label": "式 (3)", "latex": "x=1", "section_title": "2 方法"}}
            if document_id in allowed_document_ids else {}
        ),
    )
    fit.reset_daily_counter()
    app.dependency_overrides[_get_current_user] = lambda: student
    try:
        yield {"client": TestClient(app), "fake": fake, "d1": d1, "d2": d2}
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


class TestApi:
    def _part(self, c):
        r = c.post("/api/me/workbench/parts", json={"layer": "equation", "name": "Kaiser の式"})
        assert r.status_code == 201, r.text
        return r.json()["part"]

    def test_unknown_equation_is_422(self, env):
        c = env["client"]
        part = self._part(c)
        r = c.post(f"/api/me/workbench/parts/{part['id']}/instances",
                   json={"document_id": env["d1"], "element_type": "equation", "element_id": "eq_nope"})
        assert r.status_code == 422 and r.json()["detail"] == schema.FACT_ELEMENT_NOT_FOUND

    def test_known_equation_is_shown_without_internal_id(self, env):
        c = env["client"]
        part = self._part(c)
        r = c.post(f"/api/me/workbench/parts/{part['id']}/instances",
                   json={"document_id": env["d1"], "element_type": "equation", "element_id": "eq_ok"})
        assert r.status_code == 201, r.text
        inst = r.json()["part"]["instances"][0]
        assert inst["element_resolved"] is True and inst["element_label"] == "式 (3)" and inst["element_latex"] == "x=1"

    def test_elements_of_unreadable_paper_is_404(self, env):
        r = env["client"].get(f"/api/me/workbench/papers/{env['d2']}/elements")
        assert r.status_code == 404

    def test_placement_with_axis(self, env):
        c = env["client"]
        frame = c.post("/api/me/workbench/frames", json={"title": "2 軸"}).json()["frame"]
        fid = frame["id"]
        ax1 = c.post(f"/api/me/workbench/frames/{fid}/nodes", json={"kind": "axis", "label": "軸1"}).json()["node"]
        ax2 = c.post(f"/api/me/workbench/frames/{fid}/nodes", json={"kind": "axis", "label": "軸2"}).json()["node"]
        r1 = c.post(f"/api/me/workbench/frames/{fid}/nodes",
                    json={"kind": "region", "label": "A", "parent_id": ax1["id"]}).json()["node"]
        r2 = c.post(f"/api/me/workbench/frames/{fid}/nodes",
                    json={"kind": "region", "label": "B", "parent_id": ax2["id"]}).json()["node"]
        assert c.put(f"/api/me/workbench/frames/{fid}/placements/{env['d1']}",
                     json={"action": "place", "node_id": r1["id"]}).status_code == 200
        assert c.put(f"/api/me/workbench/frames/{fid}/placements/{env['d1']}",
                     json={"action": "place", "node_id": r2["id"]}).status_code == 200
        detail = c.get(f"/api/me/workbench/frames/{fid}").json()
        placed = {p["node_id"] for p in detail["placements"] if p["document_id"] == env["d1"]}
        assert placed == {r1["id"], r2["id"]}  # 軸ごとに 1 つずつ置ける
        assert {a["axis_id"] for a in detail["axes"]} == {ax1["id"], ax2["id"]}
        # 片方の軸だけはみ出しにする。
        r = c.put(f"/api/me/workbench/frames/{fid}/placements/{env['d1']}",
                  json={"action": "overflow", "axis_id": ax2["id"]})
        assert r.status_code == 200 and r.json()["placement"]["node_id"] is None
        detail = c.get(f"/api/me/workbench/frames/{fid}").json()
        placed = {p["node_id"] for p in detail["placements"] if p["document_id"] == env["d1"]}
        assert placed == {r1["id"], None}

    def test_library_lookup_and_hints(self, env, monkeypatch):
        from routes import workbench as wb

        monkeypatch.setattr(wb.wb_library, "load_confirmed_entries", lambda session: TestLibraryLookup.ENTRIES)
        c = env["client"]
        r = c.post("/api/me/workbench/library/lookup", json={"name": "Kaiser 公式"})
        assert r.status_code == 200 and r.json()["matches"][0]["name"] == "Kaiser 公式"
        r = c.post("/api/me/workbench/library/lookup", json={"name": "まったく無いもの"})
        assert r.json()["matches"] == [] and r.json()["facts"] == [library_lookup.FACT_NO_MATCH]
        hints = c.get("/api/me/workbench/hints").json()
        assert {"papers", "parts", "library", "facts"} <= set(hints)
        assert all(set(e) == {"name", "entry_type_label"} for e in hints["library"])


class TestUiStatic:
    JS = ROOT / "frontend" / "public" / "js" / "workbench.js"
    HTML = ROOT / "frontend" / "public" / "workbench.html"

    def test_math_goes_through_shared_entry(self):
        code = self.JS.read_text(encoding="utf-8")
        assert "window.EGMath.renderToString(" in code
        assert ".katex.render(" not in code  # innerHTML の不在は test_workbench_ui_static が見る
        html = self.HTML.read_text(encoding="utf-8")
        assert html.find("/js/math-macros.js") < html.find("/js/workbench.js")

    def test_failure_is_not_shown_as_empty(self):
        code = self.JS.read_text(encoding="utf-8")
        assert "state.framesFailed" in code and "枠の一覧を読み込めませんでした" in code
        assert "state.partsFailed" in code and "退いた部品（" in code

    def test_new_routes_and_axis_are_used(self):
        code = self.JS.read_text(encoding="utf-8")
        for fragment in ('"/elements"', '"/summary"', '"/library/lookup"', '"/hints"', "axis_id", "renderAxisGrid", "moved"):
            assert fragment in code, fragment
        assert "式の番号など（任意）" not in code  # 番号を手で入れる欄は作らない


# ---------------------------------------------------------------------------
# 第 2 周（§11.11）
# ---------------------------------------------------------------------------


class TestRound2:
    def test_ambiguous_best_node_is_not_forced(self):
        # 2 つのノードにほぼ同じだけ近い論文は、その軸で「決めきれない」としてはみ出す。
        nodes = {"a": unit(0), "b": unit(60)}
        # ノード a・b の真ん中（30°）を挟んで対称に論文を置く → 両ノードの平均・標準偏差が等しい。
        docs = {f"d{i}": unit(30 + s * k) for i, (s, k) in enumerate((s, k) for k in (20, 40, 60, 80) for s in (1, -1))}
        docs["tie"] = unit(30)
        out = fit.assign_placements(docs, nodes, place_z=-10)["assignments"]
        assert out["tie"][schema.NO_AXIS_KEY]["node_id"] is None
        assert fit.assign_placements(docs, nodes, place_z=-10, margin_z=0.0)["assignments"]["tie"][
            schema.NO_AXIS_KEY]["node_id"] is not None

    def test_shared_terms(self):
        assert fit.shared_terms("EFTofLSS のカウンター項 EFT counterterm", "We compute EFT counterterm at two loops") == [
            "EFT", "counterterm"]
        assert fit.shared_terms("ガウス雑音", "Gaussian noise") == []

    def test_titles_from_arxiv_cache_and_duplicate_hint(self):
        from core.workbench.titles import display_titles

        rows = [
            {"id": "a", "title": "arXiv-2508.06322v2", "filename": "arXiv-2508.06322v2.tar.gz", "arxiv_id": "2508.06322"},
            {"id": "b", "title": "K", "filename": "x.tar.gz", "source_url": "https://arxiv.org/src/1", "created_at": "2026-10-02T00:00"},
            {"id": "c", "title": "K", "filename": "y.pdf", "source_url": "", "created_at": "2026-07-02T00:00"},
        ]
        t = display_titles(rows, {"2508.06322": "b to c sum rule"})
        assert t["a"] == "b to c sum rule"
        assert t["b"] != t["c"] and "取り込み 2026-10-02" in t["b"] and "PDF 版" in t["c"]

    def test_ui_round2(self):
        code = TestUiStatic.JS.read_text(encoding="utf-8")
        assert "result.status === 504" in code and "時間がかかっています" in code
        assert "未定" in code and "空き（自動の配置では）" in code
        assert "reason_terms" in code

    def test_nginx_workbench_location_waits_longer(self):
        conf = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
        block = conf.split("location /api/me/workbench/ {", 1)[1].split("}", 1)[0]
        assert "proxy_pass http://api-server:8001/api/me/workbench/;" in block
        assert "proxy_read_timeout 300s;" in block
        assert conf.index("location /api/me/workbench/") < conf.index("location /api/me/ {")


class TestRound3:
    def test_term_tiebreak_picks_the_only_node_named_in_the_paper(self):
        nodes = {"a": unit(0), "b": unit(60)}
        docs = {f"d{i}": unit(30 + s * k) for i, (s, k) in enumerate((s, k) for k in (20, 40, 60, 80) for s in (1, -1))}
        docs["tie"] = unit(31)
        texts = {"tie": "A Horndeski paper"}
        out = fit.assign_placements(docs, nodes, place_z=-10, paper_texts=texts,
                                    node_texts={"a": "f(R) 重力", "b": "Horndeski・スカラー・テンソル"})["assignments"]
        assert out["tie"][schema.NO_AXIS_KEY]["node_id"] == "b"

    def test_japanese_phrase_terms(self):
        assert fit.shared_terms("Horndeski・スカラー・テンソル", "未遮蔽のスカラー・テンソル重力") == ["スカラー", "テンソル"]

    def test_same_input_same_result(self):
        nodes = {"a": unit(0), "b": unit(50), "c": unit(100)}
        docs = {f"d{i}": unit(i * 13) for i in range(9)}
        assert fit.assign_placements(docs, nodes) == fit.assign_placements(dict(reversed(list(docs.items()))), nodes)

    def test_diff_explains_rule_and_scope_changes(self):
        a, b = doc_id(1), doc_id(2)
        prev = {"nodes": {"n": [a]}, "overflow": [], "rule_version": "old", "scope_document_ids": [a]}
        cur = {"nodes": {"n": [a, b]}, "overflow": [], "rule_version": schema.FIT_RULE_VERSION, "scope_document_ids": [a, b]}
        facts = fit.diff_fits(prev, cur)["facts"]
        assert schema.FACT_DIFF_RULE_CHANGED in facts and schema.FACT_DIFF_SCOPE_CHANGED in facts
        same = dict(cur)
        assert fit.diff_fits(same, cur)["facts"] == []

    def test_lookup_uses_words_in_statement(self):
        out = library_lookup.match_entries(
            [{"id": "e", "name": "Horndeski ラグランジアン", "entry_type_label": "式", "summary": "", "labels": [], "form_latex": ""}],
            name="成長率の定義", statement="Horndeski では源項が G_4 で割られる",
        )
        assert [m["entry_id"] for m in out] == ["e"]

    def test_ui_round3(self):
        code = TestUiStatic.JS.read_text(encoding="utf-8")
        assert "scope_additions" in code and "範囲に足す" in code
        assert "置き直す" in code and "jumpToPlacement" in code and "part_id" in code
