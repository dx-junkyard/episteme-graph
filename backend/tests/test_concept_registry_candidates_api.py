"""概念レジストリの候補 API（§9.1）— 導出と同一性候補のレビューキュー。

対象は ``backend/api/routes/library.py`` に足した 2 本:

- ``POST /api/admin/library/atlas-links/derive``（retired は 409 / 骨格なしは 422）
- ``GET  /api/admin/library/identity-candidates``（閲覧不可 document は除外し
  ``hidden_count`` を正直に返す = KR10 / W-β 同型）

流儀は ``tests/test_concept_registry_api.py``（実 app + TestClient + core の monkeypatch）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

try:
    import fastapi  # noqa: F401
    _HAS_FASTAPI = True
except ImportError:  # pragma: no cover
    _HAS_FASTAPI = False

pytestmark = pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI not installed")

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

_TEACHER_ID = "99999999-9999-9999-9999-999999999999"
_STUDENT_ID = "88888888-8888-8888-8888-888888888888"
_ENTRY_ID = "11111111-1111-1111-1111-111111111111"
_DOC_OK = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
_DOC_HIDDEN = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

_DERIVE = "/api/admin/library/atlas-links/derive"
_CANDIDATES = "/api/admin/library/identity-candidates"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def client_and_tokens():
    from fastapi.testclient import TestClient
    from main import app
    from dependencies import ROLE_STUDENT, ROLE_TEACHER, _create_token

    client = TestClient(app)
    student = _create_token(_STUDENT_ID, "stu", "stu@x", ROLE_STUDENT)
    teacher = _create_token(_TEACHER_ID, "tea", "tea@x", ROLE_TEACHER)
    return client, student, teacher


class _FakeSession:
    def execute(self, *args, **kwargs):
        raise AssertionError("unexpected SQL in this test")

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.fixture
def routes(monkeypatch):
    from routes import library as route_mod

    monkeypatch.setattr(route_mod, "_audit", lambda *a, **k: None)
    monkeypatch.setattr(route_mod, "get_session", lambda: _FakeSession())
    monkeypatch.setattr(
        route_mod.atlas_store, "domain_lifecycle", lambda session, domain: "active"
    )
    return route_mod


# ---------------------------------------------------------------------------
# 1. 導出（POST /atlas-links/derive）
# ---------------------------------------------------------------------------


class TestDerive:
    def test_requires_teacher(self, client_and_tokens, routes):
        client, student, _teacher = client_and_tokens
        response = client.post(
            _DERIVE, json={"domain_key": "astro"}, headers=_auth(student)
        )
        assert response.status_code == 403

    def test_retired_domain_is_409(self, client_and_tokens, routes, monkeypatch):
        monkeypatch.setattr(
            routes.atlas_store, "domain_lifecycle", lambda session, domain: "retired"
        )
        client, _student, teacher = client_and_tokens
        response = client.post(
            _DERIVE, json={"domain_key": "astro"}, headers=_auth(teacher)
        )
        assert response.status_code == 409
        assert not any(ch.isdigit() for ch in response.json()["detail"])

    def test_missing_skeleton_is_422_with_a_factual_message(
        self, client_and_tokens, routes, monkeypatch
    ):
        def _raise(session, *, domain_key):
            raise routes.library_atlas_links.SkeletonUnavailableError(
                "この分野には、凍結された地図がまだありません。"
            )

        monkeypatch.setattr(
            routes.library_atlas_links, "derive_node_link_candidates", _raise
        )
        client, _student, teacher = client_and_tokens
        response = client.post(
            _DERIVE, json={"domain_key": "astro"}, headers=_auth(teacher)
        )
        assert response.status_code == 422
        assert "凍結された地図" in response.json()["detail"]

    def test_blank_domain_key_is_422(self, client_and_tokens, routes):
        client, _student, teacher = client_and_tokens
        response = client.post(_DERIVE, json={"domain_key": "  "}, headers=_auth(teacher))
        assert response.status_code == 422

    def test_returns_the_dto_contract_without_counts(
        self, client_and_tokens, routes, monkeypatch
    ):
        monkeypatch.setattr(
            routes.library_atlas_links, "derive_node_link_candidates",
            lambda session, *, domain_key: {
                "candidates": [
                    {
                        "id": "l1",
                        "entry_id": _ENTRY_ID,
                        "domain_key": domain_key,
                        "node_id": "c1",
                        "node_label": "Cosmic web",
                        "kind": "exact_match",
                        "status": "candidate",
                        "mapping_justification": "lexical_match",
                        "node_in_current_version": True,
                        "nearness_label": "かなり近い",
                    }
                ],
                "skeleton_version": "2026.1",
                "facts": ["この分野の地図の概念と、確定済みの概念を照合しました。"],
                "coverage": {"population": 7, "processed": 7, "truncated": 0, "reasons": []},
            },
        )
        client, _student, teacher = client_and_tokens
        response = client.post(
            _DERIVE, json={"domain_key": "astro"}, headers=_auth(teacher)
        )
        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"candidates", "skeleton_version", "facts"}
        # KR6: 件数報告（coverage）は教員に返さない。
        assert "coverage" not in body
        assert body["candidates"][0]["nearness_label"] == "かなり近い"
        assert "confidence" not in body["candidates"][0]


# ---------------------------------------------------------------------------
# 2. 同一性候補のレビューキュー（GET /identity-candidates）
# ---------------------------------------------------------------------------


def _entry(review_status="candidate", name="Zero recoil limit") -> dict:
    return {
        "id": _ENTRY_ID,
        "domain_key": "flavour",
        "entry_type": "concept",
        "name": name,
        "review_status": review_status,
        "review_note": "",
        "mapping_justification": "lexical_match",
        "candidate_key": "cand|flavour|zero recoil limit",
        "status": "active",
    }


def _link(link_id: str, document_id: str, status: str = "candidate") -> dict:
    return {
        "id": link_id,
        "instance_element_type": "theory_component",
        "instance_element_id": "comp-1",
        "instance_document_id": document_id,
        "shared_part_id": _ENTRY_ID,
        "status": status,
        "local_expression": {"name": "zero recoil"},
        "evidence": [],
        "reason": "",
        "confidence": 0.91,
        "mapping_justification": "lexical_match",
    }


@pytest.fixture
def candidates_env(monkeypatch, routes):
    route_mod = routes

    class _Access:
        def __init__(self, can_view):
            self.can_view = can_view

    monkeypatch.setattr(
        route_mod.services, "resolve_document_access",
        lambda uid, document_id: _Access(document_id == _DOC_OK),
    )
    monkeypatch.setattr(
        route_mod, "_document_titles",
        lambda ids: {_DOC_OK: "A paper on zero recoil"},
    )
    # 既定は「参照先の component はすべて live」（P3-R9 の絞り込みは専用テストで見る）。
    monkeypatch.setattr(
        route_mod, "_live_component_ids",
        lambda links_by_entry: {
            str(link.get("instance_element_id") or "")
            for links in links_by_entry.values()
            for link in links
        },
    )
    return route_mod


class TestIdentityCandidates:
    def test_requires_teacher(self, client_and_tokens, candidates_env):
        client, student, _teacher = client_and_tokens
        assert client.get(_CANDIDATES, headers=_auth(student)).status_code == 403

    def test_invisible_documents_are_hidden_and_counted(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries", lambda **kwargs: [_entry()]
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [_link("l1", _DOC_OK), _link("l2", _DOC_HIDDEN)]},
        )
        client, _student, teacher = client_and_tokens
        response = client.get(_CANDIDATES, headers=_auth(teacher))
        assert response.status_code == 200
        candidate = response.json()["candidates"][0]
        assert [item["link_id"] for item in candidate["links"]] == ["l1"]
        assert candidate["hidden_count"] == 1
        assert candidate["supporting_titles"] == ["A paper on zero recoil"]

    def test_link_dto_does_not_leak_confidence(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries", lambda **kwargs: [_entry()]
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [_link("l1", _DOC_OK)]},
        )
        client, _student, teacher = client_and_tokens
        body = client.get(_CANDIDATES, headers=_auth(teacher)).json()
        item = body["candidates"][0]["links"][0]
        assert "confidence" not in item
        # 第 5 波: 根拠の事実文（IK-0981）と確定の問い（IK-0917）を足した。数値キーは無い。
        assert set(item) == {
            "link_id", "instance", "document_title", "local_expression",
            "status", "mapping_justification", "reason", "confirm_question",
            # 第 7 波（IK-1050）: 札の訳語（rejected / revoked まで覆う）。
            "status_label",
            # goal_loop r1（IK-1210）: 論文での所在（章の見出し・印字番号の一文。数値なし）。
            "location_line",
        }

    def test_confirmed_entries_without_undecided_links_are_not_listed(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries",
            lambda **kwargs: [_entry(review_status="confirmed")],
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [_link("l1", _DOC_OK, status="confirmed")]},
        )
        client, _student, teacher = client_and_tokens
        body = client.get(_CANDIDATES, headers=_auth(teacher)).json()
        assert body["candidates"] == []
        assert body["facts"]

    def test_confirmed_entry_with_undecided_link_stays_in_the_queue(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        """IK-0982: エントリを確定しても、未決のリンクを決める置き場を閉じない。"""
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries",
            lambda **kwargs: [_entry(review_status="confirmed")],
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [
                _link("l1", _DOC_OK), _link("l2", _DOC_OK, status="confirmed"),
            ]},
        )
        client, _student, teacher = client_and_tokens
        body = client.get(_CANDIDATES, headers=_auth(teacher)).json()
        [candidate] = body["candidates"]
        assert [item["link_id"] for item in candidate["links"]] == ["l1"]  # 未決だけ
        assert candidate["entry"]["links_pending_note"] == candidates_env.ENTRY_LINKS_PENDING_NOTE
        assert "confirm_question" not in candidate["entry"]

    def test_candidate_entry_carries_the_entry_confirm_question(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        """IK-0917 / IK-0982: エントリの確定の前の問い（結び付きは別の判断）。"""
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries", lambda **kwargs: [_entry()]
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [_link("l1", _DOC_OK)]},
        )
        client, _student, teacher = client_and_tokens
        body = client.get(_CANDIDATES, headers=_auth(teacher)).json()
        entry = body["candidates"][0]["entry"]
        assert "結び付き" in entry["confirm_question"]
        assert "links_pending_note" not in entry

    def test_same_paper_basis_is_not_called_lexical(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        """IK-0981: 版の規則の対は「同じ論文の別の版での一致」と呼び、何が一致したかを返す。"""
        from core.library import identity_candidates as ic

        link = _link("l1", _DOC_OK)
        link["evidence"] = [{"basis": ic.SAME_PAPER_BASIS, "matched": ["式 (12)"]}]
        link["reason"] = ic.SAME_PAPER_REASON_EQUATION + ic.SAME_PAPER_MATCHED_PREFIX + "式 (12)。"
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries", lambda **kwargs: [_entry()]
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [link]},
        )
        client, _student, teacher = client_and_tokens
        body = client.get(_CANDIDATES, headers=_auth(teacher)).json()
        item = body["candidates"][0]["links"][0]
        assert item["basis_label"] == ic.SAME_PAPER_BASIS_LABEL
        assert "式 (12)" in item["reason"]

    def test_include_dismissed_is_opt_in(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries",
            lambda **kwargs: [_entry(review_status="dismissed")],
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [_link("l1", _DOC_OK)]},
        )
        client, _student, teacher = client_and_tokens
        assert client.get(_CANDIDATES, headers=_auth(teacher)).json()["candidates"] == []
        opted_in = client.get(
            _CANDIDATES + "?include_dismissed=true", headers=_auth(teacher)
        ).json()
        assert len(opted_in["candidates"]) == 1

    def test_entry_without_visible_links_is_dropped(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        """リンクが 1 本も無い候補は判断材料が無いので出さない（件数は 0 のまま）。"""
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries", lambda **kwargs: [_entry()]
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts", lambda entry_ids: {}
        )
        client, _student, teacher = client_and_tokens
        assert client.get(_CANDIDATES, headers=_auth(teacher)).json()["candidates"] == []

    def test_entry_with_only_invisible_links_is_dropped(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        """見える行が 1 本も無く、残りがすべて閲覧できない論文の行である候補は出さない。

        候補の名前と一致した形は論文の中身から出来ているので、どの論文も読めない人に
        見せると読めない論文の中身が漏れる（2026-11-22・実 DB の式の候補で確認）。
        include_dismissed でも出さない。
        """
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries", lambda **kwargs: [_entry()]
        )
        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [_link("l1", _DOC_HIDDEN), _link("l2", _DOC_HIDDEN)]},
        )
        client, _student, teacher = client_and_tokens
        assert client.get(_CANDIDATES, headers=_auth(teacher)).json()["candidates"] == []
        opted_in = client.get(
            _CANDIDATES + "?include_dismissed=true", headers=_auth(teacher)
        ).json()
        assert opted_in["candidates"] == []

    def test_links_are_fetched_in_one_query(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        """P3-R11: エントリ数ぶんクエリを投げない（N+1 の解消）。

        ``list_for_shared_parts`` が **1 回**だけ、全エントリの id をまとめて受ける。
        """
        second = "99999999-9999-4999-8999-999999999999"
        monkeypatch.setattr(
            candidates_env.library_store,
            "list_entries",
            lambda **kwargs: [_entry(), {**_entry(), "id": second}],
        )
        calls: list[list[str]] = []

        def _batched(entry_ids):
            calls.append(list(entry_ids))
            return {_ENTRY_ID: [_link("l1", _DOC_OK)], second: [_link("l2", _DOC_OK)]}

        monkeypatch.setattr(
            candidates_env._identity_links, "list_for_shared_parts", _batched
        )
        client, _student, teacher = client_and_tokens
        body = client.get(_CANDIDATES, headers=_auth(teacher)).json()
        assert len(calls) == 1
        assert sorted(calls[0]) == sorted([_ENTRY_ID, second])
        assert len(body["candidates"]) == 2

    def test_links_to_superseded_theory_modules_are_dropped_with_a_fact(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        """理論モジュール層 §13.8: superseded になったモジュール行へのリンクも P3-R9 と同じく落とす。

        live の行へのリンクは表示名（``local_expression.name`` = 行の ``visual_label``）付きで残る。
        """
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries", lambda **kwargs: [_entry()]
        )
        alive = {
            **_link("l1", _DOC_OK),
            "instance_element_type": "theory_module",
            "instance_element_id": "mod-live",
            "local_expression": {"name": "定義・代入で組む対象"},
            "mapping_justification": "structural_match",
        }
        dead = {
            **_link("l2", _DOC_OK),
            "instance_element_type": "theory_module",
            "instance_element_id": "mod-superseded",
            "mapping_justification": "structural_match",
        }
        monkeypatch.setattr(
            candidates_env._identity_links,
            "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [alive, dead]},
        )
        monkeypatch.setattr(
            candidates_env, "_live_module_ids", lambda links_by_entry: {"mod-live"}
        )
        client, _student, teacher = client_and_tokens
        body = client.get(_CANDIDATES, headers=_auth(teacher)).json()
        candidate = body["candidates"][0]
        assert [item["link_id"] for item in candidate["links"]] == ["l1"]
        item = candidate["links"][0]
        assert item["instance"]["element_type"] == "theory_module"
        assert item["local_expression"] == {"name": "定義・代入で組む対象"}
        assert item["mapping_justification"] == "structural_match"
        assert candidate["hidden_unresolved"] is True
        assert any("参照できない要素" in f for f in body["facts"])

    def test_links_to_dead_components_are_dropped_with_a_fact(
        self, client_and_tokens, candidates_env, monkeypatch
    ):
        """P3-R9: live に解決できない component へのリンクは出さない（件数は書かない）。"""
        monkeypatch.setattr(
            candidates_env.library_store, "list_entries", lambda **kwargs: [_entry()]
        )
        alive = _link("l1", _DOC_OK)
        dead = {**_link("l2", _DOC_OK), "instance_element_id": "comp-gone"}
        monkeypatch.setattr(
            candidates_env._identity_links,
            "list_for_shared_parts",
            lambda entry_ids: {_ENTRY_ID: [alive, dead]},
        )
        monkeypatch.setattr(
            candidates_env, "_live_component_ids", lambda links_by_entry: {"comp-1"}
        )
        client, _student, teacher = client_and_tokens
        body = client.get(_CANDIDATES, headers=_auth(teacher)).json()
        candidate = body["candidates"][0]
        assert [item["link_id"] for item in candidate["links"]] == ["l1"]
        assert candidate["hidden_unresolved"] is True
        fact = [f for f in body["facts"] if "参照できない要素" in f]
        assert fact, body["facts"]
        # KR6: 件数を書かない。
        assert not any(char.isdigit() for char in fact[0])
