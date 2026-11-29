"""ナレッジライブラリの是正（goal_loop r1・IK-1210〜1218）。

- IK-1210 論文での所在（章の見出し・印字番号）と入口
- IK-1211 共通部品 × 論文の一望（理論の部品と装置模型を分ける・数を出さない）
- IK-1212 分野: 支持する論文がすべて同じ分野のときだけ / 付け替えの操作
- IK-1213 確定の 1 回化（仮の名前のまま確定させない・decision_context）
- IK-1214 足した関係をその場で確定（理由が「記録なし」にならない）
- IK-1215 装置模型に記号の候補を作らない + 機械による整理
- IK-1217 式・記号の検索（字句区切り・命令は大文字小文字を区別）
- IK-1218 読み込み失敗を「空」に見せない
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

JS_DIR = ROOT / "frontend" / "public" / "js"
ADMIN_HTML = ROOT / "frontend" / "public" / "admin.html"

_TEACHER_ID = "99999999-9999-9999-9999-999999999999"
_ENTRY_ID = "11111111-1111-1111-1111-111111111111"
_DOC_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
_DOC_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


# ---------------------------------------------------------------------------
# IK-1210 所在
# ---------------------------------------------------------------------------


class TestLocations:
    def test_printed_label_never_uses_equation_body(self):
        from core.library.locations import UNNUMBERED_EQUATION_LABEL, printed_equation_label

        assert printed_equation_label({"label": "12"}) == "式 (12)"
        # TeX の \\label キーは印字番号ではない
        assert printed_equation_label({"label": "eq:hs_fr_model"}) == UNNUMBERED_EQUATION_LABEL
        assert printed_equation_label({}) == UNNUMBERED_EQUATION_LABEL

    def test_location_line_does_not_guess(self):
        from core.library.locations import LOCATION_UNKNOWN_LINE, location_line

        assert location_line("Introduction", "式 (3)") == "章「Introduction」の式 (3)"
        assert location_line("Introduction", "") == "章「Introduction」"
        assert location_line("", "式 (3)") == "式 (3)（章を特定できません）"
        assert location_line("", "番号なしの式") == LOCATION_UNKNOWN_LINE

    def test_resolve_uses_structure_sections_via_paper_layer_rules(self):
        from core.library import locations as loc

        class _Result:
            def __init__(self, rows):
                self._rows = rows

            def fetchall(self):
                return self._rows

        class _Session:
            def execute(self, sql, params):
                text = str(sql)
                if "knowledge_equations_live" in text:
                    return _Result([(_DOC_A, "eq_1", "", "blk_7", {"label": "4"}, "4")])
                return _Result([])

            def rollback(self):
                pass

        structure = {
            "document_structure": {
                "sections": [{"section_id": "sec_2", "title": "Theory", "order": 1}],
                "blocks": [{"block_id": "blk_7", "section_id": "sec_2"}],
            }
        }
        out = loc.resolve_link_locations(
            _Session(),
            [{"id": "L1", "instance_document_id": _DOC_A, "instance_element_type": "equation",
              "instance_element_id": "eq_1"}],
            structure_loader=lambda doc: structure,
        )
        assert out["L1"]["location_line"] == "章「Theory」の式 (4)"
        assert "eq_1" not in out["L1"]["location_line"]

    def test_module_uses_light_reads_only(self):
        src = (BACKEND / "core" / "library" / "locations.py").read_text(encoding="utf-8")
        # 論文層を丸ごと組み立てない（build_paper_layer を呼ばない）・stage を絞って読む
        assert "build_paper_layer" not in src
        assert 'stages=["document_structure"]' in src
        assert "from fastapi" not in src


# ---------------------------------------------------------------------------
# IK-1212 分野
# ---------------------------------------------------------------------------


class TestGroupDomain:
    def test_mixed_domains_fall_back_to_unassigned(self, monkeypatch):
        from core.library import identity_candidates as ic

        keys = {_DOC_A: "particle_physics", _DOC_B: "unassigned"}
        monkeypatch.setattr(ic, "_document_domain_key", lambda session, d: keys[d])
        assert ic.group_domain_key(None, [_DOC_A, _DOC_B]) == "unassigned"

    def test_agreeing_domains_are_kept(self, monkeypatch):
        from core.library import identity_candidates as ic

        monkeypatch.setattr(ic, "_document_domain_key", lambda session, d: "astrophysics")
        assert ic.group_domain_key(None, [_DOC_A, _DOC_B]) == "astrophysics"

    def test_rule_no_longer_uses_the_triggering_document_domain_for_groups(self):
        src = (BACKEND / "core" / "library" / "identity_candidates.py").read_text(encoding="utf-8")
        assert "resolved_domain = domain_key" not in src
        assert "group_domain_key(" in src


# ---------------------------------------------------------------------------
# IK-1215 記号の候補
# ---------------------------------------------------------------------------


class TestSymbolRuleExcludesInstrumentParts:
    def test_entry_query_excludes_instrument_types(self):
        from core.library import schema, symbol_concepts as sc

        assert set(sc.SYMBOL_RULE_EXCLUDED_ENTRY_TYPES) == set(schema.INSTRUMENT_ENTRY_TYPES)
        assert "entry_type = ANY(:excluded_types)" in sc._ENTRY_SQL

        seen = {}

        class _Result:
            def fetchall(self):
                return []

        class _Session:
            def execute(self, sql, params):
                seen.update(params)
                return _Result()

        sc.load_entry_surfaces(_Session())
        assert set(seen["excluded_types"]) == set(schema.INSTRUMENT_ENTRY_TYPES)

    def test_retire_marks_machine_not_human(self):
        src = (BACKEND / "core" / "library" / "symbol_concepts.py").read_text(encoding="utf-8")
        block = src[src.index("def retire_instrument_symbol_candidates"):]
        block = block[: block.index("\n\n\n")]
        assert "decided_by IS NULL" in block
        assert "'rejected'" in block
        assert '"rule_retired"' in block
        assert "DELETE" not in block


# ---------------------------------------------------------------------------
# IK-1217 検索
# ---------------------------------------------------------------------------


class TestLatexSearch:
    def test_pattern_ignores_spacing_and_braces(self):
        from core.library.store import latex_search_pattern

        a = latex_search_pattern(r"\mu(a,k)")
        b = latex_search_pattern(r"\mu ( a , k )")
        assert a == b == r"%\mu(a,k)%"
        assert latex_search_pattern(r"(2\pi)^3") == latex_search_pattern(r"( 2 \pi ) ^ { 3 }")

    def test_like_wildcards_are_escaped(self):
        from core.library.store import latex_search_pattern

        assert "!_" in latex_search_pattern("G_5")

    def test_plain_words_do_not_use_the_latex_path(self):
        from core.library.store import latex_search_pattern

        assert latex_search_pattern("パワースペクトル") == ""

    def test_commands_are_case_sensitive(self):
        src = (BACKEND / "core" / "library" / "store.py").read_text(encoding="utf-8")
        assert "LIKE :q_latex ESCAPE '!'" in src
        assert "_has_latex_command(q)" in src


# ---------------------------------------------------------------------------
# route 層（TestClient + monkeypatch。DB に触らない）
# ---------------------------------------------------------------------------


def _entry(**over) -> dict:
    base = {
        "id": _ENTRY_ID, "domain_key": "unassigned", "entry_type": "equation",
        "name": "仮の名前: 部分式 X", "aliases": [], "summary": "", "body": {"name_provisional": True},
        "exemplar_images": [], "source_component_ids": [], "source_document_ids": [],
        "status": "active", "standardization_status": "unknown", "review_status": "candidate",
        "review_note": "", "mapping_justification": "skeleton_match", "candidate_key": "cand|eq|g|x",
        "decided_by": None, "decided_at": None, "revision": 3, "latest_version_no": 0,
        "created_by": None, "updated_by": None, "created_at": "", "updated_at": "",
    }
    base.update(over)
    return base


@pytest.fixture
def client(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from main import app
    from dependencies import ROLE_TEACHER, _create_token
    from routes import library as route_mod

    monkeypatch.setattr(route_mod, "_audit", lambda *a, **k: None)
    token = _create_token(_TEACHER_ID, "tea", "tea@x", ROLE_TEACHER)
    return TestClient(app), {"Authorization": "Bearer " + token}, route_mod


class TestConfirmWithLinks:
    def test_provisional_name_is_required(self, client, monkeypatch):
        tc, headers, route_mod = client
        monkeypatch.setattr(route_mod.library_store, "get_entry", lambda entry_id: _entry())
        r = tc.post(f"/api/admin/library/entries/{_ENTRY_ID}/confirm-with-links", json={"name": ""}, headers=headers)
        assert r.status_code == 422
        r = tc.post(
            f"/api/admin/library/entries/{_ENTRY_ID}/confirm-with-links",
            json={"name": "仮の名前: 部分式 X"}, headers=headers,
        )
        assert r.status_code == 422

    def test_plain_review_refuses_provisional_confirm(self, client, monkeypatch):
        tc, headers, route_mod = client
        monkeypatch.setattr(route_mod.library_store, "get_entry", lambda entry_id: _entry())
        r = tc.post(f"/api/admin/library/entries/{_ENTRY_ID}/review", json={"status": "confirmed"}, headers=headers)
        assert r.status_code == 422

    def test_confirms_entry_and_only_kept_links_with_decision_context(self, client, monkeypatch):
        tc, headers, route_mod = client
        state = {"entry": _entry()}
        monkeypatch.setattr(route_mod.library_store, "get_entry", lambda entry_id: state["entry"])

        def _update(entry_id, *, expected_revision, updated_by=None, **fields):
            assert expected_revision == 3
            assert "name_provisional" not in fields["body"]
            state["entry"] = _entry(name=fields["name"], body=fields["body"])
            return state["entry"]

        monkeypatch.setattr(route_mod.library_store, "update_entry", _update)
        monkeypatch.setattr(
            route_mod.library_registry, "decide_entry_review",
            lambda entry_id, **kw: _entry(name=state["entry"]["name"], review_status="confirmed", body={}),
        )
        links = [
            {"id": "L1", "status": "candidate", "instance_document_id": _DOC_A,
             "instance_element_type": "equation", "instance_element_id": "eq_1"},
            {"id": "L2", "status": "candidate", "instance_document_id": _DOC_B,
             "instance_element_type": "equation", "instance_element_id": "eq_2"},
        ]
        monkeypatch.setattr(route_mod._identity_links, "list_for_shared_part", lambda entry_id: links)
        decided = []
        monkeypatch.setattr(
            route_mod._identity_links, "decide",
            lambda link_id, **kw: decided.append(link_id) or {"id": link_id, "status": "confirmed"},
        )

        class _Access:
            can_edit = True
            can_view = True

        monkeypatch.setattr(route_mod.services, "resolve_document_access", lambda uid, d: _Access())
        events = []
        monkeypatch.setattr(route_mod.services, "record_review_event", lambda *a, **k: events.append(a))
        audits = []
        monkeypatch.setattr(route_mod, "_audit", lambda *a, **k: audits.append(a))
        monkeypatch.setattr(route_mod, "_document_titles", lambda ids: {_DOC_A: "Paper A", _DOC_B: "Paper B"})

        r = tc.post(
            f"/api/admin/library/entries/{_ENTRY_ID}/confirm-with-links",
            json={"name": "パワースペクトルの定義", "link_ids": ["L1"], "presented_link_ids": ["L1", "L2"]},
            headers=headers,
        )
        assert r.status_code == 200, r.text
        assert decided == ["L1"]
        facts = " ".join(r.json()["facts"])
        assert "Paper B" in facts and "候補のまま" in facts
        ctx_audit = [a for a in audits if isinstance(a[5], dict) and "decision_context" in a[5]]
        assert ctx_audit
        ctx = ctx_audit[0][5]["decision_context"]
        assert ctx["basis"] == "knowledge_library.confirm_with_links"
        assert ctx["presented_matches_applied"] is False


class TestRelationConfirmOnAdd:
    def test_own_reason_is_the_decision_reason(self, client, monkeypatch):
        tc, headers, route_mod = client
        rel = {
            "status": "confirmed", "review_note": "", "reason": "f(R) は Horndeski の特殊例",
            "created_by": _TEACHER_ID, "decided_by": _TEACHER_ID, "kind": "broader",
            "subject_entry_id": "a", "object_entry_id": "b",
        }
        rel2 = dict(rel)
        import core.atlas_review_display as ard

        monkeypatch.setattr(ard, "fetch_actor_labels", lambda session, ids: {})

        class _S:
            def close(self):
                pass

        monkeypatch.setattr(route_mod, "get_session", lambda: _S())
        route_mod._describe_relations([rel2], "a")
        assert "f(R) は Horndeski の特殊例" in rel2["decision_reason_line"]
        assert "記録なし" not in rel2["decision_reason_line"]

    def test_create_with_confirm_decides_now(self, client, monkeypatch):
        tc, headers, route_mod = client
        monkeypatch.setattr(route_mod.library_store, "get_entry", lambda entry_id: _entry(review_status="confirmed", body={}))
        monkeypatch.setattr(
            route_mod.library_registry, "create_relation",
            lambda **kw: {"id": "R1", "status": "candidate", "outcome": "created", "reason": kw["reason"]},
        )
        seen = {}

        def _decide(relation_id, **kw):
            seen.update(kw)
            return {"id": relation_id, "status": "confirmed", "review_note": kw["review_note"]}

        monkeypatch.setattr(route_mod.library_registry, "decide_relation", _decide)
        r = tc.post(
            "/api/admin/library/relations",
            json={"subject_entry_id": _ENTRY_ID, "object_entry_id": _ENTRY_ID, "kind": "broader",
                  "reason": "理由", "confirm": True},
            headers=headers,
        )
        assert r.status_code in (200, 201), r.text
        assert seen["status"] == "confirmed" and seen["review_note"] == "理由"
        assert r.json()["relation"]["status"] == "confirmed"


class TestOverview:
    def test_groups_split_instrument_parts_and_hide_numbers(self, client, monkeypatch):
        tc, headers, route_mod = client
        entries = [
            _entry(id="E1", name="FLRW 計量", review_status="confirmed", body={}),
            _entry(id="E2", name="ショット雑音", entry_type="noise_source", review_status="confirmed", body={}),
        ]
        monkeypatch.setattr(route_mod.library_store, "list_entries", lambda **kw: entries)
        monkeypatch.setattr(route_mod, "_display_entries", lambda es: es)
        monkeypatch.setattr(
            route_mod._identity_links, "list_for_shared_parts",
            lambda ids: {"E1": [{"id": "L", "status": "confirmed", "instance_document_id": _DOC_A}], "E2": []},
        )

        class _Access:
            can_view = True

        monkeypatch.setattr(route_mod.services, "resolve_document_access", lambda uid, d: _Access())
        monkeypatch.setattr(route_mod, "_document_titles", lambda ids: {_DOC_A: "Paper A"})
        r = tc.get("/api/admin/library/overview", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        keys = [g["key"] for g in body["groups"]]
        assert keys == ["theory_parts", "instrument_parts"]
        assert body["groups"][0]["rows"][0]["confirmed_papers"] == ["Paper A"]
        text = r.text
        assert "count" not in text and "confidence" not in text


# ---------------------------------------------------------------------------
# 画面（静的）
# ---------------------------------------------------------------------------


class TestUiStatic:
    def test_tools_loaded_before_admin_js(self):
        html = ADMIN_HTML.read_text(encoding="utf-8")
        assert html.index("/js/admin-library-tools.js") < html.index("/js/admin.js?")
        assert 'data-ui-anchor="knowledge-library.overview"' in html

    def test_entries_failure_is_not_shown_as_empty(self):
        src = (JS_DIR / "admin.js").read_text(encoding="utf-8")
        start = src.index("function loadLibraryEntries()")
        block = src[start: src.index("function renderLibraryEntriesList()")]
        assert "res.ok ? res.json() : { entries: [] }" not in block
        assert "library-load-failed" in block
        cand = src[src.index("function loadLibraryIdentityCandidates()"):]
        cand = cand[: cand.index("function _libraryMathHtml")]
        assert "library-load-failed" in cand

    def test_tools_have_no_raw_uuid_or_vocab_tables(self):
        src = (JS_DIR / "admin-library-tools.js").read_text(encoding="utf-8")
        assert "window.LibraryTools" in src
        assert re.search(r"=>|\bconst\b|\blet\b", src) is None  # ES5
        assert "knowledge-library.entry-confirm-dialog" in src
        assert "knowledge-library.part-location-open" in src
        # 公開 API が無いうちは「論文の順で開く」を出さない（正直さ）
        assert "GraphReview.openAt" in src

    def test_detail_does_not_print_uuid_provenance(self):
        src = (JS_DIR / "admin.js").read_text(encoding="utf-8")
        assert "provenance — 由来教材" not in src
        assert "source_document_titles" in src


# ---------------------------------------------------------------------------
# IK-1300 人が結んだ行（local_expression が空）も式本文と名前を読み時に解決する
# ---------------------------------------------------------------------------


class TestHumanLinkedEquationDisplay:
    def test_fill_local_expression_only_fills_blanks(self):
        from core.library.locations import fill_local_expression

        loc = {"equation_name": "式 (3)", "equation_latex": "a=b"}
        assert fill_local_expression({}, loc) == {"name": "式 (3)", "notation": "a=b"}
        assert fill_local_expression({"name": "x", "notation": "y"}, loc) == {"name": "x", "notation": "y"}
        assert fill_local_expression(None, None) == {}

    def test_candidate_item_uses_resolved_equation(self):
        from routes import library as route_mod

        item = route_mod._identity_candidate_item(
            {"id": "L1", "instance_element_type": "equation", "instance_element_id": "eq_1",
             "local_expression": {}, "status": "candidate", "evidence": []},
            entry={"name": "Hartlap", "entry_type": "equation"}, document_id="d", display={"title": "P"},
            component=None, location={"equation_name": "式 (3)", "equation_latex": "a=b", "location_line": "章「X」の式 (3)"},
        )
        assert item["equation_match"]["notation"] == "a=b"
        assert item["location_line"] == "章「X」の式 (3)"
        assert "式 (3)" in item["confirm_question"]
