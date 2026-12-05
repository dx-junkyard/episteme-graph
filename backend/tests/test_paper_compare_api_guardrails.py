"""2 本の論文を並べて比べる — API とガードレール（paper_pair_compare_design.md §6・§8）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import routes.paper_compare as pc  # noqa: E402

_TEACHER = {"id": "t1", "role": "TEACHER"}
CORE = BACKEND / "core" / "paper_compare"
JS = ROOT / "frontend" / "public" / "js" / "admin-paper-compare.js"
HTML = ROOT / "frontend" / "public" / "admin.html"


def test_both_documents_gated_and_404_same(monkeypatch):
    seen = []

    def gate(doc, user):
        seen.append(doc)
        if doc == "hidden":
            raise HTTPException(status_code=404, detail="Document not found")
        return [{"document_id": doc + "-uuid"}]

    monkeypatch.setattr(pc, "_ensure_document_viewable", gate)
    monkeypatch.setattr(pc, "_build", lambda a, b: {"available": True, "pair": [a, b]})
    assert pc.get_paper_comparison("a", "b", _TEACHER)["pair"] == ["a-uuid", "b-uuid"]
    with pytest.raises(HTTPException) as exc:
        pc.get_paper_comparison("a", "hidden", _TEACHER)
    assert exc.value.status_code == 404
    assert seen[-2:] == ["a", "hidden"]


def test_build_failure_degrades(monkeypatch):
    monkeypatch.setattr(pc, "_ensure_document_viewable", lambda d, u: [])

    def boom(a, b):
        raise RuntimeError("x")

    monkeypatch.setattr(pc, "_build", boom)
    dto = pc.get_paper_comparison("a", "b", _TEACHER)
    assert dto["available"] is False and dto["facts"]


def test_router_is_get_only_teacher_projection():
    from display_route import TeacherDisplayRoute

    assert pc.router.route_class is TeacherDisplayRoute
    methods = {m for r in pc.router.routes for m in r.methods}
    assert methods == {"GET"}
    src = (BACKEND / "api" / "main.py").read_text(encoding="utf-8")
    assert "app.include_router(paper_compare_routes.router)" in src


def test_core_purity_and_read_only():
    text = "\n".join(p.read_text(encoding="utf-8") for p in CORE.glob("*.py"))
    for banned in ("import fastapi", "from fastapi", "core.llm", "openai", "generate_embeddings"):
        assert banned not in text
    assert not re.search(r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b", text, re.I)
    # PC7: component_graph の artifact と graph_json を読まない
    loaders = (CORE / "loaders.py").read_text(encoding="utf-8")
    assert '"component_graph"' not in loaders
    assert "graph_json={}" in loaders


def test_ui_static_contract():
    js = JS.read_text(encoding="utf-8")
    assert "window.PaperCompare" in js and "EGMath" in js
    assert "katex.render" not in js and "setInterval" not in js
    for anchor in ("paper-compare.modal", "paper-compare.partner-select", "paper-compare.open-graph",
                   "paper-compare.library-propose"):
        assert anchor in js
    # 新しい書き込み経路を作らない（既存 API を呼ぶだけ）
    assert "/api/admin/library/entries" in js and "/api/admin/deliberation/identity-links" in js
    assert "/api/admin/materials" not in js
    html = HTML.read_text(encoding="utf-8")
    assert "/js/admin-paper-compare.js?v=" in html and "/css/admin-paper-compare.css?v=" in html
    assert html.index("admin-paper-compare.js") < html.index('/js/admin.js?v=')
    # N1: apiFetch は /api を前置する。/api/admin/... を渡さない（IK-1270）
    assert 'apiFetch("/api/' not in js and "apiFetch('/api/" not in js
    # N2: ⋯ メニューのパネルが伝播を止めるので、admin.js が項目に直接付ける（IK-1271）
    admin = (ROOT / "frontend" / "public" / "js" / "admin.js").read_text(encoding="utf-8")
    assert 'querySelectorAll(".admin-paper-compare-btn")' in admin and "PaperCompare.openPicker" in admin
    assert "document.addEventListener(\"click\"" not in js
    # 項目から論文の順へ（IK-1273）
    assert "GraphReview.openAt" in js and 'view: "paper"' in js
