"""グラフ全体対話の grounding に「この論文の式」を載せる（IK-1400・設計書 §19）。

所見 B1: 構成図・論文の順に出ている式（a_j=√(j(j+1))・Z_C・LQC の修正フリードマン方程式）を、
グラフ全体の AI 対話が「このグラフには現れていません」と答えた。grounding が主グラフの段の箱
だけで、式の層を渡していなかった。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

_API = str(Path(__file__).resolve().parents[1] / "api")
if _API not in sys.path:
    sys.path.insert(0, _API)

from core.deliberation import graph_dialogue as gd


def _graph():
    return {"nodes": [{"component_id": "theory_op_0001", "graph_layer": "main",
                        "label": "理論の土台", "source_backing_status": "source_backed"}]}


def _paper_layer(extra_equations: int = 0):
    equations = {
        "eq_tex_b99": {
            "equation_id": "eq_tex_b99",
            "display_label": "番号なし: $\\Big(\\frac{\\dot{a}}{a} \\Big)^2 =$…",
            "latex": "\\Big(\\frac{\\dot{a}}{a} \\Big)^2 = \\frac{8\\pi G\\rho}{3}\\left(1-\\frac{\\rho}{\\rho_{\\rm sup}}\\right)",
            "section_id": "sec_9",
            "needs_math_review": False,
            "explanation": {"body": "LQC の有効フリードマン方程式で、右辺に負の補正がつく。ρ=ρ_sup でバウンスする。",
                            "status": "candidate"},
        },
        "eq_Kt": {
            "equation_id": "eq_Kt", "display_label": "式 (Kt)", "latex": "K_t = 1",
            "section_id": "sec_1", "explanation": None,
        },
    }
    for i in range(extra_equations):
        equations[f"eq_extra_{i}"] = {
            "equation_id": f"eq_extra_{i}", "display_label": f"番号なし: $x_{{{i}}}$",
            "latex": f"x_{{{i}}} = " + "y + " * 20 + "z", "section_id": "sec_1",
        }
    return {
        "paper": {"sections": [
            {"section_id": "sec_1", "title": "Introduction"},
            {"section_id": "sec_9", "title": "The big bounce of LQC"},
        ]},
        "equations": equations,
        "coverage": {"unbound_equations": [
            {"equation_id": "eq_tex_b182", "display_label": "番号なし: $a_j=\\sqrt{j(j+1)}$",
             "section_id": "sec_9"},
        ]},
    }


def _text(paper_layer, theory_modules=None):
    grounding = gd.build_graph_grounding(_graph())
    grounding["equations"] = gd.build_equation_digest(paper_layer, theory_modules)
    return gd.graph_grounding_to_text(grounding)


class TestEquationDigest:
    def test_equations_are_in_the_paper_facts_section(self):
        text = _text(_paper_layer())
        assert "[この論文の式" in text
        assert "\\dot{a}" in text
        assert "a_j=\\sqrt{j(j+1)}" in text  # 論文層の被覆（どのノードにも掛からない式）も載る
        assert "式 (Kt)" in text
        assert "章: The big bounce of LQC" in text
        assert "説明（AI・未確認）: LQC の有効フリードマン方程式" in text
        # 論文の事実の区画は処理の記録より前に置く（§18）。
        if "解析・レビューの記録" in text:
            assert text.index("[この論文の式") < text.index("解析・レビューの記録")

    def test_no_internal_ids_or_counts(self):
        text = _text(_paper_layer(extra_equations=80))
        section = text[text.index("[この論文の式"):]
        assert not re.search(r"eq_(tex|extra|Kt)|sec_\d|theory_op", section)
        assert not re.search(r"\d+\s*(本|件|個)", section)

    def test_budget_cut_says_one_line_and_keeps_priority(self):
        modules = {"modules": [{"outputs": [{"equation_id": "eq_tex_b99"}], "member_equations": []}]}
        digest = gd.build_equation_digest(_paper_layer(extra_equations=80), modules)
        assert digest["omitted"] is True
        heads = [i["head"] for i in digest["items"]]
        assert any("\\dot{a}" in h for h in heads)  # 理論モジュールの外へ出す式が先に残る
        assert any("式 (Kt)" in h for h in heads)  # 印字番号のある式
        text = _text(_paper_layer(extra_equations=80), modules)
        assert gd.EQUATIONS_OMITTED_LINE in text
        section = text[text.index("[この論文の式"):]
        assert len(section) <= gd._MAX_EQUATION_BLOCK_CHARS + 400

    def test_no_omitted_line_when_everything_fits(self):
        assert gd.EQUATIONS_OMITTED_LINE not in _text(_paper_layer())

    def test_missing_layers_degrade_to_previous_text(self):
        grounding = gd.build_graph_grounding(_graph())
        before = gd.graph_grounding_to_text(grounding)
        grounding["equations"] = gd.build_equation_digest(None, None)
        assert gd.graph_grounding_to_text(grounding) == before

    def test_meaning_cut_does_not_leave_open_math(self):
        layer = _paper_layer()
        layer["equations"]["eq_tex_b99"]["explanation"]["body"] = "あ" * 80 + "$\\rho_{\\rm sup}$ の補正"
        digest = gd.build_equation_digest(layer)
        for item in digest["items"]:
            assert item["meaning"].count("$") % 2 == 0


class TestPromptContract:
    def test_absent_equations_are_not_called_absent_from_the_paper(self):
        assert "渡された材料には見当たりません" in gd._INSTRUCTION_HEADER
        assert "論文に無いとは言わないでください" in gd._INSTRUCTION_HEADER
        # 既存の契約フレーズは逐語のまま。
        assert "グラフには現れていません" in gd._INSTRUCTION_HEADER
        assert "既定では前者だけを使って答えてください。" in gd._INSTRUCTION_HEADER


class TestRouteWiring:
    def test_paper_layer_is_built_once_and_equations_reach_the_grounding(self, monkeypatch):
        from routes import deliberation as delib_routes
        from routes import theory_components as tc

        calls = {"paper": 0, "modules": []}
        seen = {}

        class _Access:
            found = True
            can_view = True
            can_edit = True
            is_owner = True
            document_id = "11111111-1111-1111-1111-111111111111"

        doc = "11111111-1111-1111-1111-111111111111"

        def _paper(_doc, **kw):
            calls["paper"] += 1
            if "artifacts_sink" in kw:
                kw["artifacts_sink"]["artifacts"] = {"equation_semantics": {}}
            return _paper_layer()

        def _modules(_doc, **kw):
            calls["modules"].append(kw)
            return {"available": True, "modules": [], "sinks": []}

        monkeypatch.setattr(tc, "build_paper_layer_for_document", _paper)
        monkeypatch.setattr(tc, "build_theory_modules_for_document", _modules)
        monkeypatch.setattr(delib_routes, "resolve_document_access", lambda uid, ref: _Access())
        monkeypatch.setattr(delib_routes.delib_store, "get_session_by_id", lambda sid: {
            "id": "s1", "element_type": gd.ELEMENT_DOCUMENT_GRAPH, "element_id": doc,
            "document_id": doc, "created_by": "t1", "messages": [],
        })
        monkeypatch.setattr(gd, "load_latest_graph", lambda d: _graph())
        monkeypatch.setattr(delib_routes.dialogue, "check_and_count_llm_call", lambda sid, uid: True)
        monkeypatch.setattr(delib_routes.delib_store, "append_messages", lambda sid, msgs: None)

        def _run(_doc, **kwargs):
            seen.update(kwargs)
            return gd.GraphTurnResult(reply="ok", degraded=False)

        monkeypatch.setattr(gd, "run_graph_turn", _run)
        try:
            delib_routes.post_graph_dialogue_message(
                doc, "s1", delib_routes.GraphMessageCreateRequest(content="バウンスの式は？"),
                current_user={"id": "t1", "role": "TEACHER"},
            )
        except Exception as exc:  # pragma: no cover - 失敗時に原因を見せる
            pytest.fail(f"route failed: {exc!r}")
        assert calls["paper"] == 1
        assert calls["modules"] and calls["modules"][0].get("artifacts") == {"equation_semantics": {}}
        assert "\\dot{a}" in seen["grounding_text"]
        assert seen["user_content"] == "バウンスの式は？"


class TestQueryBoost:
    """§19.6・IK-1401: 問いの語に当たる式を先に選ぶ（式の多い論文で問われた式が予算の外に落ちない）。"""

    def _layer(self):
        equations = {}
        for i in range(60):
            equations[f"e{i}"] = {
                "equation_id": f"e{i}", "latex": f"x_{{{i}}} = y_{{{i}}} + {i}",
                "display_label": "番号なし: $x$", "section_id": "s1",
                "explanation": {"body": "補助の量を定める式である。", "status": "candidate"},
            }
        equations["area"] = {
            "equation_id": "area", "latex": r"A = 8\pi\gamma\ell_P^2 \sum_l \sqrt{j_l(j_l+1)}",
            "display_label": "番号なし: $A$", "section_id": "s1",
            "explanation": {"body": "面積演算子の固有値を与える式である。", "status": "candidate"},
        }
        return {"paper": {"sections": [{"section_id": "s1", "title": "Setup"}, {"section_id": "s2", "title": "Area"}]},
                "equations": equations, "coverage": {}}

    def test_without_query_area_can_fall_outside_budget(self):
        from core.deliberation import graph_dialogue as gd

        digest = gd.build_equation_digest(self._layer())
        assert digest["omitted"] is True
        assert not any("sqrt" in item["head"] for item in digest["items"])

    def test_query_terms_pull_matching_equation_in(self):
        from core.deliberation import graph_dialogue as gd

        digest = gd.build_equation_digest(self._layer(), query="面積の固有値の式はどこにありますか")
        assert any("sqrt" in item["head"] for item in digest["items"])

    def test_stop_terms_do_not_match_everything(self):
        from core.deliberation import graph_dialogue as gd

        assert gd._query_terms("この論文のグラフはどこ") == []


    def test_head_carries_the_full_latex_not_the_short_label(self):
        """式の本文（右辺まで）が材料に載る — 表示ラベルの短い頭出しに落ちない（12-11 実機の応答）。"""
        from core.deliberation import graph_dialogue as gd

        digest = gd.build_equation_digest(self._layer(), query="面積の固有値")
        heads = " ".join(item["head"] for item in digest["items"])
        assert r"\sqrt{j_l(j_l+1)}" in heads


class TestSourceLabelQuery:
    """原稿のラベル名で問われた式を材料に入れる（IK-1442）。"""

    def _layer(self):
        equations = {
            f"eq_{i}": {"equation_id": f"eq_{i}", "display_label": "番号なし", "latex": f"x_{{{i}}} = y_{{{i}}} + {i}",
                        "section_id": "s1", "source_label": ""}
            for i in range(60)
        }
        equations["eq_simp"] = {
            "equation_id": "eq_simp", "display_label": "番号なし", "latex": r"K^i + \gamma L^i = 0",
            "section_id": "s1", "source_label": "eq:simp",
        }
        return {"available": True, "equations": equations, "paper": {"sections": [{"section_id": "s1", "title": "Dynamics"}]}}

    def test_label_named_equation_is_selected_and_named(self):
        from core.deliberation import graph_dialogue as gd

        digest = gd.build_equation_digest(self._layer(), query="式 (simp) は何を課していますか")
        lines = [gd._equation_line(item) for item in digest["items"]]
        hit = [line for line in lines if "原稿でのラベル: eq:simp" in line]
        assert len(hit) == 1 and "gamma" in hit[0]

    def test_label_is_not_shown_without_a_matching_query(self):
        from core.deliberation import graph_dialogue as gd

        digest = gd.build_equation_digest(self._layer(), query="")
        assert not any("原稿でのラベル" in gd._equation_line(item) for item in digest["items"])

    def test_label_starting_with_a_digit(self):
        from core.deliberation import graph_dialogue as gd

        assert gd._label_named_in_query("4dZBF", "式 (4dzbf) は何を表しますか")
        assert gd._label_named_in_query("eq:simp", "式 (simp) は")
        assert not gd._label_named_in_query("bc", "abc の式は")
        assert not gd._label_named_in_query("S", "s は何ですか")
