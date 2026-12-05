"""知識の空間 — API（``docs/features/knowledge_space_design.md`` §4 / §7）。

実 app + ``TestClient``。``_get_current_user`` と可視性・索引の読み込みを差し替える（DB に接続しない）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

try:
    from fastapi.testclient import TestClient
    _HAS_FASTAPI = True
except ImportError:  # pragma: no cover
    _HAS_FASTAPI = False

pytestmark = pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI not installed")

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "_knowledge_space_core_fixtures", Path(__file__).with_name("test_knowledge_space_core.py")
)
fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixtures)

from core.knowledge_space import builder, schema  # noqa: E402

STUDENT = {"id": "s1", "role": "STUDENT"}
RESEARCHER = {"id": "r1", "role": "RESEARCHER"}
TEACHER = {"id": "t1", "role": "TEACHER"}
VISIBLE = {"r1": {fixtures.D1, fixtures.D2}, "t1": {fixtures.D1, fixtures.D2, fixtures.D3}}

NEIGHBORHOOD = "/api/admin/knowledge-space/neighborhood"
SEARCH = "/api/admin/knowledge-space/search"


@pytest.fixture
def env(monkeypatch):
    from api.main import app
    from dependencies import _get_current_user
    import routes.knowledge_space as ks

    loads: list[set] = []

    def fake_visible(user_id):
        return set(VISIBLE.get(str(user_id), set()))

    def fake_load(allowed):
        loads.append(set(allowed))
        material = fixtures._material(visible=tuple(sorted(allowed)))
        return builder.build_index(material)

    monkeypatch.setattr(ks, "list_research_visible_document_ids", fake_visible)
    monkeypatch.setattr(ks, "load_index", fake_load)
    user = {"current": RESEARCHER}
    app.dependency_overrides[_get_current_user] = lambda: user["current"]
    try:
        yield {"client": TestClient(app), "user": user, "loads": loads, "ks": ks}
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


def test_capability_declared_research_read():
    from core.role_policy import CAP_RESEARCH_READ
    from core.route_capabilities import ROUTE_CAPABILITIES

    assert ROUTE_CAPABILITIES["knowledge_space.get_knowledge_space_neighborhood"] == CAP_RESEARCH_READ
    assert ROUTE_CAPABILITIES["knowledge_space.search_knowledge_space"] == CAP_RESEARCH_READ


def test_student_forbidden_researcher_and_teacher_allowed(env):
    client, user = env["client"], env["user"]
    ref = schema.paper_ref(fixtures.D1)
    user["current"] = STUDENT
    assert client.get(NEIGHBORHOOD, params={"node": ref}).status_code == 403
    assert client.get(SEARCH, params={"q": "近似"}).status_code == 403
    for who in (RESEARCHER, TEACHER):
        user["current"] = who
        r = client.get(NEIGHBORHOOD, params={"node": ref})
        assert r.status_code == 200, r.text
        assert r.json()["center"]["ref"] == ref
        assert client.get(SEARCH, params={"q": "近似"}).status_code == 200


def test_404_is_uniform(env):
    client = env["client"]
    bad = [
        "nonsense",
        "paper:not-a-uuid",
        schema.paper_ref(fixtures.D3),  # 研究者には読めない論文
        schema.paper_ref(fixtures.HIDDEN),
        schema.entry_ref("aaaaaaaa-0000-0000-0000-0000000000ff"),  # 無い点
        schema.field_ref("demo", "nowhere"),
    ]
    details = set()
    for ref in bad:
        r = client.get(NEIGHBORHOOD, params={"node": ref})
        assert r.status_code == 404, ref
        details.add(r.json()["detail"])
    assert len(details) == 1


def test_node_is_required(env):
    assert env["client"].get(NEIGHBORHOOD).status_code == 422


def test_search_422(env):
    client = env["client"]
    assert client.get(SEARCH).status_code == 422
    assert client.get(SEARCH, params={"q": "   "}).status_code == 422
    assert client.get(SEARCH, params={"q": "あ" * 201}).status_code == 422
    assert client.get(SEARCH, params={"q": "あ" * 200}).status_code == 200
    assert env["loads"] == [VISIBLE["r1"]]  # 422 の検査は読み込みの前


def test_unreadable_papers_excluded(env):
    client = env["client"]
    r = client.get(NEIGHBORHOOD, params={"node": schema.entry_ref(fixtures.E_KIND)})
    assert r.status_code == 200
    body = r.json()
    refs = {i["node"]["ref"] for g in body["groups"] for i in g["items"]}
    refs |= {p["ref"] for g in body["groups"] for i in g["items"] for p in i["preview"]}
    assert schema.paper_ref(fixtures.D3) not in refs  # 研究者は D3 を読めない
    assert env["loads"][-1] == VISIBLE["r1"]
    results = client.get(SEARCH, params={"q": "論文"}).json()["results"]
    assert all(res["ref"] != schema.paper_ref(fixtures.D3) for res in results)


def test_projection_keeps_addresses(env):
    """``TeacherDisplayRoute`` の射影で番地（ref・open の中の ID）が書き換わらない。"""
    client = env["client"]
    r = client.get(NEIGHBORHOOD, params={"node": schema.paper_ref(fixtures.D1)})
    body = r.json()
    assert body["center"]["open"]["document_id"] == fixtures.D1
    for group in body["groups"]:
        for item in group["items"]:
            assert schema.parse_ref(item["node"]["ref"]) is not None
    raw = builder.build_neighborhood(
        builder.build_index(fixtures._material(visible=tuple(sorted(VISIBLE["r1"])))),
        schema.paper_ref(fixtures.D1),
    )
    assert body == raw


def test_load_failure_is_503(env, monkeypatch):
    def boom(allowed):
        raise RuntimeError("db down")

    monkeypatch.setattr(env["ks"], "load_index", boom)
    r = env["client"].get(NEIGHBORHOOD, params={"node": schema.paper_ref(fixtures.D1)})
    assert r.status_code == 503 and "読み込めません" in r.json()["detail"]


def test_router_get_only_and_registered():
    import routes.knowledge_space as ks
    from display_route import TeacherDisplayRoute

    assert ks.router.route_class is TeacherDisplayRoute
    # 読み取りは GET。POST は本文で受ける対話（talk・保存しない）の 1 本だけ。
    assert {m for r in ks.router.routes for m in r.methods} == {"GET", "POST"}
    assert [r.path for r in ks.router.routes if "POST" in r.methods] == ["/api/admin/knowledge-space/talk"]
    src = (BACKEND / "api" / "main.py").read_text(encoding="utf-8")
    assert "app.include_router(knowledge_space_routes.router)" in src


# ---------------------------------------------------------------------------
# 第 1 周の是正 B1（読める論文 = 論文単位で開ける論文。コース経由を含めない）
# ---------------------------------------------------------------------------


def test_course_only_visible_paper_is_absent_everywhere(env, monkeypatch):
    """コース経由だけで見える論文（list_visible_document_ids には在る）は点・濃さ・検索のどこにも出ない。"""
    ks = env["ks"]
    # 旧来の可視集合はコース経由の D3 を含むが、空間はそれを使わない
    monkeypatch.setattr("services.list_visible_document_ids",
                        lambda uid: {fixtures.D1, fixtures.D2, fixtures.D3}, raising=False)
    client = env["client"]
    r = client.get(NEIGHBORHOOD, params={"node": schema.paper_ref(fixtures.D3)})
    assert r.status_code == 404
    assert all(fixtures.D3 not in allowed for allowed in env["loads"])
    r = client.get(SEARCH, params={"q": "論文3"})
    assert r.status_code == 200
    assert not any(fixtures.D3 in res["ref"] for res in r.json()["results"])
    assert ks.visible_document_ids(RESEARCHER) == {fixtures.D1, fixtures.D2}


def test_route_uses_research_visibility_only():
    src = (BACKEND / "api" / "routes" / "knowledge_space.py").read_text(encoding="utf-8")
    assert "list_research_visible_document_ids" in src
    assert "import list_visible_document_ids" not in src and "list_visible_document_ids(" not in src


def test_research_visibility_sql_excludes_course_sources():
    import services

    sql = services._RESEARCH_VISIBLE_DOCUMENTS_SQL
    for course_word in ("learning_courses", "learning_states", "sources", "is_template", "material_id"):
        assert course_word not in sql
    for direct in ("uploaded_by", "visibility = 'public'", "group_members", "object_group_permissions"):
        assert direct in sql


def test_research_visibility_fails_closed(monkeypatch):
    import services

    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(services, "_pg_session", boom)
    assert services.list_research_visible_document_ids("u1") == set()


class TestHiddenPapersFact:
    """Q1 の裁定: 開けない論文は点にせず、攻略の型の点に事実の 1 行だけ（題・数なし）。"""

    def test_route_uses_the_attack_layer_check_and_sentence(self):
        import inspect
        from api.routes import knowledge_space as route

        src = inspect.getsource(route._add_hidden_papers_fact)
        assert "confirmed_outside_exists" in src and "FACT_HIDDEN_PAPERS" in src
        assert "TYPE_STRATEGY" in src

    def test_non_strategy_center_gets_no_fact(self):
        from api.routes import knowledge_space as route

        dto = {"center": {"type": "paper", "facts": []}}
        route._add_hidden_papers_fact(dto, "paper:00000000-0000-0000-0000-000000000001", {"id": "u"})
        assert dto["center"]["facts"] == []
