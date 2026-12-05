"""成立済みの部品に新しい論文の「現れ方」の候補を足す（shared_library_vision_design.md §12.9・IK-1290）。

併せて、同じ是正の波（IK-1293〜1297）の小さい是正を固定する:
- 制約の工程に出力の式が無い 1 ノードでグラフ全体が保存されない（IK-1293）
- start_stage の再実行が前段の AI の段を黙って補う（IK-1294）
- 頁を持たない TeX の論文で全章が p.1 と出る（IK-1296）
- ``ΛCDM`` の ``CDM`` がレーダーのキーフレーズに入る（IK-1297）

DB・LLM に触らない。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.library import equation_groups as eg  # noqa: E402
from core.library import equation_skeleton as es  # noqa: E402
from core.library import identity_candidates as ic  # noqa: E402

A, B, C, C2 = "d-a", "d-b", "d-c", "d-c-v2"
DOCS = {
    A: {"title": "Paper A"},
    B: {"title": "Paper B"},
    C: {"title": "Paper C", "source_url": "https://arxiv.org/abs/2601.00001"},
    C2: {"title": "Paper C", "source_url": "https://arxiv.org/src/2601.00001"},
}
CPL_A = r"w(a) = w_0 + w_a(1-a)"
CPL_B = r"w_\phi(a) = w_0+w_a(1-a)\,."
CPL_C = r"w(a) = w_0 + w_a (1 - a)"
OTHER = r"H^2 = \frac{8\pi G}{3}\rho"


def _eq(doc, eid, latex):
    return ic._equation_row((doc, eid, latex, "", "", [], {}))


def _subs(eq):
    if "subs" not in eq:
        eq["subs"] = es.subexpressions(eq["latex"], eq["plain_text"])
    return eq["subs"]


def _link(entry, eq, status="confirmed", tier="skeleton", decided_by="u1", evidence=None):
    return {
        "entry_id": entry,
        "document_id": eq["document_id"],
        "equation_id": eq["equation_id"],
        "status": status,
        "decided_by": decided_by,
        "evidence": evidence if evidence is not None else [{"match_tier": tier}],
    }


def _attach(equations, links):
    paper_of = eg.paper_keys(DOCS, ic.same_paper)
    by_key = {eg.equation_key(e): e for e in equations}
    forms = eg.entry_forms(links, equations=by_key, subexpressions_of=_subs, is_substantial=es.is_substantial)
    entry_links: dict = {}
    eq_links: dict = {}
    for link in links:
        entry_links.setdefault(link["entry_id"], []).append(link)
        eq_links.setdefault(f"{link['document_id']}|{link['equation_id']}", []).append(link)
    return eg.derive_entry_attachments(
        equations, forms=forms, paper_of=paper_of, entry_links=entry_links,
        equation_links=eq_links, subexpressions_of=_subs, is_substantial=es.is_substantial,
    )


class TestAttachments:
    def test_new_paper_equation_becomes_a_candidate_of_the_confirmed_entry(self):
        a, b, c = _eq(A, "a1", CPL_A), _eq(B, "b1", CPL_B), _eq(C, "c1", CPL_C)
        out = _attach([a, b, c], [_link("E", a), _link("E", b)])
        assert [(x.entry_id, x.eq["document_id"]) for x in out] == [("E", C)]

    def test_unrelated_equation_is_not_attached(self):
        a, b = _eq(A, "a1", CPL_A), _eq(B, "b1", CPL_B)
        assert _attach([a, b, _eq(C, "c1", OTHER)], [_link("E", a), _link("E", b)]) == []

    def test_one_equation_per_paper_including_other_versions(self):
        a, b = _eq(A, "a1", CPL_A), _eq(B, "b1", CPL_B)
        c, c2 = _eq(C, "c1", CPL_C), _eq(C2, "c1", CPL_C)
        out = _attach([a, b, c, c2], [_link("E", a), _link("E", b)])
        assert len(out) == 1

    def test_human_rejected_link_from_the_paper_is_not_reproposed(self):
        a, b, c = _eq(A, "a1", CPL_A), _eq(B, "b1", CPL_B), _eq(C, "c1", CPL_C)
        links = [_link("E", a), _link("E", b), _link("E", c, status="rejected")]
        assert _attach([a, b, c], links) == []

    def test_equation_confirmed_elsewhere_is_not_attached(self):
        a, b, c = _eq(A, "a1", CPL_A), _eq(B, "b1", CPL_B), _eq(C, "c1", CPL_C)
        links = [_link("E", a), _link("E", b), _link("F", c)]
        assert [x.entry_id for x in _attach([a, b, c], links)] == []

    def test_attachment_candidates_do_not_become_forms(self):
        a, c = _eq(A, "a1", CPL_A), _eq(C, "c1", CPL_C)
        mark = [{"match_tier": "skeleton", eg.ATTACHED_TO_ENTRY_KEY: True}]
        links = [_link("E", c, status="candidate", decided_by=None, evidence=mark)]
        # a 側は c の現れ方の候補（未確定）からは結ばれない（候補が候補を呼ばない）。
        assert _attach([a, c], links) == []

    def test_retire_keeps_attachment_links(self):
        class Rec:
            def __init__(self):
                self.updates = []

            def execute(self, statement, params=None):
                sql = str(statement)
                if sql.lstrip().upper().startswith("UPDATE"):
                    self.updates.append(dict(params or {}))
                    return _Rows([])
                if "FROM library_entries" in sql:
                    return _Rows([])
                return _Rows([("l-att", "", C, "c1", "E"), ("l-old", "", C, "c9", "E")])

        session = Rec()
        eg.retire_unproduced(session, [], attached={("E", C, "c1")})
        assert session.updates and session.updates[0]["ids"] == ["l-old"]


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return list(self._rows)


class TestConstraintDemotion:
    def test_constraint_without_outputs_is_demotable(self):
        from core.document_pipeline import graph_demotion as gd

        assert "constraint_component_missing_output_equations" in gd.DEMOTABLE_RULE_IDS


class TestLlmBackfillGate:
    def test_missing_llm_stages_before_start_are_listed(self):
        from core.document_pipeline import orchestrator as o

        start = "persist_claims_components_graph"
        before = o.PIPELINE_STAGES[: o.PIPELINE_STAGES.index(start)]
        have = {s: {} for s in before if s != "source_summary_ja"}
        missing = o.llm_stages_to_backfill(start, have)
        assert missing == (["source_summary_ja"] if "source_summary_ja" in before else [])
        assert o.llm_stages_to_backfill(start, {s: {} for s in before}) == []
        assert o.llm_stages_to_backfill(None, {}) == []

    def test_route_returns_409_without_consent(self, monkeypatch):
        from fastapi import HTTPException

        from api.routes.lecture_studio import pipeline as route
        from core.document_pipeline import orchestrator

        monkeypatch.setattr(
            orchestrator, "llm_stages_to_backfill_for_document",
            lambda document_id, start_stage: ["paper_skeleton"],
        )
        with pytest.raises(HTTPException) as info:
            route._ensure_no_silent_llm_backfill(
                {"document_id": "d", "material_id": "m"}, "theory_modules"
            )
        assert info.value.status_code == 409
        assert info.value.detail["code"] == route.LLM_BACKFILL_REQUIRED_CODE
        assert "費用" in info.value.detail["message"]

    def test_frontend_asks_before_backfilling(self):
        js = (ROOT / "frontend" / "public" / "js" / "admin.js").read_text(encoding="utf-8")
        assert "llm_backfill_required" in js and "allow_llm_backfill" in js


class TestPaperLayerPages:
    def test_tex_document_without_pages_shows_no_page(self):
        from core.graph_paper_layer.builder import _PaperIndex

        structure = {
            "metadata": {"pages": 0},
            "sections": [{"section_id": "s1", "title": "Intro", "page_start": 1, "page_end": 1}],
        }
        index = _PaperIndex({"document_structure": structure}, [], [])
        assert index.sections[0]["page_start"] is None and index.pages_known is False
        structure["metadata"]["pages"] = 12
        assert _PaperIndex({"document_structure": structure}, [], []).sections[0]["page_start"] == 1


class TestRadarGluedFragment:
    def test_lambda_cdm_fragment_is_not_a_keyphrase(self):
        from core.paper_discovery import radar as r

        thesis = "ΛCDM や CPL より良く合うか。ΛCDM に対して。DESI の BAO を使う。DESI"
        phrases = [p for p, _s in r.title_thesis_keyphrases("A Genetic Algorithm Approach", thesis)]
        assert "CDM" not in phrases and "DESI" in phrases


class TestFamilyDefinitions:
    def test_indexed_symbol_inherits_family_definition(self):
        from core.paper_compare.loaders import inherit_family_definitions

        syms = [
            {"symbol": "b_i", "definition": "bias coefficients {b_0, b_1, b_2}"},
            {"symbol": "b_1", "definition": ""},
            {"symbol": "b", "definition": ""},
            {"symbol": "c_1", "definition": ""},
        ]
        inherit_family_definitions(syms)
        assert syms[1]["definition"].startswith("bias") and syms[1]["definition_via"] == "b_i"
        assert syms[2]["definition"] == "" and syms[3]["definition"] == ""


class TestSynthesizedEnglishLabels:
    def test_unquoted_symbol_is_extracted(self):
        from core.theory_modules.builder import _symbol_of_synthesized

        assert _symbol_of_synthesized("An equation of this paper defines FoM.") == "FoM"

    def test_saved_english_label_is_read_as_symbol(self):
        from core.theory_modules.related import _display_label

        assert _display_label({"label": "定義: An equation of this paper defines FoM."}) == "定義: FoM"


class TestGenericCandidates:
    """IK-1298 / IK-1299: 偶然の形の一致と数値の宣言を候補にしない（確定済みの形は残す）。"""

    def test_function_value_product_is_generic(self):
        from core.library import equation_skeleton as es

        for latex in (
            r"\mathbf{v}_{\rm Zel} = H(\mathbf{r}-\mathbf{q})\,f(\Omega_m)\,,",
            r"X = P^{(0)}(p)\mathscr R_\Lambda(P_{4,K}+P_{4,\partial}).",
        ):
            subs = es.subexpressions(latex)
            assert all("( V2 ) V3 ( V4 + V5 )" not in s.result.skeleton for s in subs)

    def test_confirmed_shapes_are_not_generic(self):
        from core.library import equation_skeleton as es

        kin = r"\alpha_K = 2X(K_X + 2X K_{XX} - 2G_{3\phi} - 2X G_{3\phi X})"
        assert es.subexpressions(kin)
        assert not es.is_generic_equation(r"w(a) = w_0 + w_a(1-a)")

    def test_value_declaration_is_generic(self):
        from core.library import equation_skeleton as es

        assert es.is_generic_equation(r"m_{\rm p}=3.2\times10^9\,h^{-1}\mathrm{M}_\odot")
        assert not es.is_generic_equation(r"\Omega_{i0} = 8\pi G_{\rm N}\rho_{i0}/(3H_0^2)")

    def test_compare_definition_is_delimited_for_display(self):
        from core.paper_compare.compare import _symbol_out

        out = _symbol_out({"symbol": "H", "definition": r"H \equiv d\ln a/dt is the Hubble rate"})
        assert "$" in out["definition"]
