"""手法のカード — 「まだ分からない」の教員向け集約 API のテスト（Phase 4・§9.1・MC-O2・実 DB 不使用）。

- ``GET /api/admin/method-cards/unclear-insights``: 教員だけ・``indicator_id`` を名乗る・``{card_key}`` より前に宣言。
- 制度指標カタログに登録（IG4）・ルート層で k-匿名を判定しない。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import routes.method_cards as route  # noqa: E402
from core import indicator_catalog as ic  # noqa: E402
from core.method_cards import unclear  # noqa: E402

TEACHER = {"id": "22222222-2222-2222-2222-222222222222", "role": "TEACHER"}
KIND_KEY = "kind:approximates.truncate_order"


class _Session:
    def close(self):
        pass


def test_insights_return_the_aggregate_with_indicator_id(monkeypatch):
    monkeypatch.setattr(route, "get_session", lambda: _Session())
    monkeypatch.setattr(unclear, "aggregate_unclear", lambda s: [
        {"card_key": KIND_KEY, "version_no": 1, "level": "kind", "count_range": "3-5"},
    ])
    monkeypatch.setattr(route, "_load_cards", lambda: {KIND_KEY: {"name": "次数で打ち切る", "latest_version_no": 1}})
    dto = route.get_method_card_unclear_insights(current_user=TEACHER)
    assert dto["indicator_id"] == "method-card-unclear"
    assert dto["items"][0]["count_range"] == "3-5"
    assert dto["items"][0]["newer_version_frozen"] is False


def test_insights_fail_soft_when_the_db_is_unreachable(monkeypatch):
    def _boom():
        raise RuntimeError("down")

    monkeypatch.setattr(route, "get_session", _boom)
    monkeypatch.setattr(route, "_load_cards", lambda: {})
    dto = route.get_method_card_unclear_insights(current_user=TEACHER)
    assert dto["items"] == [] and dto["facts"] == [unclear.FACT_INSIGHTS_EMPTY]


def test_insights_route_is_declared_before_the_card_key_route():
    src = (BACKEND / "api" / "routes" / "method_cards.py").read_text(encoding="utf-8")
    assert src.index('"/method-cards/unclear-insights"') < src.index('"/method-cards/{card_key}"')


def test_route_layer_does_not_gate_k_anonymity():
    src = (BACKEND / "api" / "routes" / "method_cards.py").read_text(encoding="utf-8")
    assert "meets_k_anonymity" not in src and "bucket_count_range" not in src


def test_student_is_forbidden():
    from fastapi.testclient import TestClient

    from dependencies import ROLE_STUDENT, _create_token
    from main import app

    token = _create_token("33333333-3333-3333-3333-333333333333", "stu", "stu@x", ROLE_STUDENT)
    res = TestClient(app).get("/api/admin/method-cards/unclear-insights",
                              headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 403


def test_indicator_is_catalogued_with_k_anonymity():
    spec = ic.get_indicator("method-card-unclear")
    assert spec is not None
    assert spec.k_anonymity is True
    assert spec.route == "/api/admin/method-cards/unclear-insights"
    assert spec.consumer == "core/method_cards/unclear.py::aggregate_unclear"
