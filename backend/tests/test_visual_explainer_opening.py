"""論文の図解（PV層）— discuss 開幕への配信（``documents[].visual_plates``）。

正本: ``docs/features/paper_visual_explainer_design.md`` §9.3・§10.2。
- 承認済みの図だけを、1 枚以上あるときだけ載せる（承認済みが無ければキー自体を足さない）。
- コースの開幕と document 直付けの開幕の両方で出る。
- ``_strip_numeric_keys`` と ``LearnerDisplayRoute`` を通ったあとも ``plate_spec`` の中身
  （数値・LaTeX）と ``plate_id``（UUID）が変わらない。
- この経路で AI も音声合成も呼ばない（PV8）。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.discuss import opening  # noqa: E402
from tests.guardrail_helpers import assert_source_forbids, extract_function_source  # noqa: E402
from tests.test_discuss_opening_authoring_guardrails import _patch_opening_reads  # noqa: E402
from tests.test_visual_explainer_store import (  # noqa: E402
    DOC,
    FakePlateSession,
    fixture_plates,
    save_fixture,
)

#: 実装本体（差し替え前に捕まえておく）。
_REAL_LOADER = opening._load_learner_visual_plates  # noqa: SLF001
_OPENING_SRC = (BACKEND / "core" / "discuss" / "opening.py").read_text(encoding="utf-8")
_THESIS = {
    "central_question": "How do skewness and kurtosis test gravity?",
    "central_thesis": {"text": "Consistency relations remove the bias.", "claim_ids": ["c1"]},
}


@pytest.fixture
def plate_db(monkeypatch):
    """開幕のほかの読み出しを差し替え、図の読み出しだけを実装のまま（フェイク DB に）通す。"""
    session = FakePlateSession()
    _patch_opening_reads(monkeypatch, opening, thesis=_THESIS)
    monkeypatch.setattr(opening, "_load_learner_visual_plates", _REAL_LOADER)
    monkeypatch.setattr("core.postgres.get_session", lambda: session)
    return session


def _approve_all(session, *, except_orders=()):
    for row in session.rows:
        if row["role"] == "visual_plate" and row["evidence"]["order"] not in except_orders:
            row["status"] = "approved"


class TestBuildOpening:
    def test_no_key_without_servable_plates(self, monkeypatch, plate_db):
        _patch_opening_reads(monkeypatch, opening, thesis=_THESIS)
        baseline = opening.build_opening("course1", [DOC])
        monkeypatch.setattr(opening, "_load_learner_visual_plates", _REAL_LOADER)
        assert opening.build_opening("course1", [DOC]) == baseline  # 図の行が無い
        save_fixture(plate_db)
        for row in plate_db.rows:  # 見送り済みだけ
            row["status"] = "dismissed"
        served = opening.build_opening("course1", [DOC])
        assert served == baseline
        assert "visual_plates" not in served["documents"][0]

    def test_unreviewed_candidates_are_served_with_label(self, plate_db):
        """PV-O1「見せる」: 承認前の図も、出所ラベルと事実文を付けて届く。"""
        ids = save_fixture(plate_db)
        for row in plate_db.rows:
            row["evidence"]["review_findings"] = []
        plate_db.rows[0]["status"] = "approved"
        plate_db.rows[2]["evidence"]["review_findings"] = [
            {"kind": "overstatement", "plate_order": 2, "quoted_text": "q", "source_quote": "s"}
        ]
        served = opening.build_opening("course1", [DOC])
        plates = served["documents"][0]["visual_plates"]
        assert [p["plate_id"] for p in plates] == [ids[i] for i in (0, 1, 3, 4, 5)]
        assert plates[0]["label"] == "教員確認済みの図解" and "unreviewed_notice" not in plates[0]
        assert all(p["label"] == "AI による図解（未確認）" and p["unreviewed_notice"] for p in plates[1:])
        assert "review_findings" not in repr(served)

    def test_approved_plates_are_served_in_order(self, plate_db):
        ids = save_fixture(plate_db)
        _approve_all(plate_db, except_orders=(3,))
        plate_db.rows[3]["status"] = "dismissed"
        served = opening.build_opening("course1", [DOC])
        plates = served["documents"][0]["visual_plates"]
        assert [p["plate_id"] for p in plates] == [ids[i] for i in (0, 1, 2, 4, 5)]
        assert all(p["label"] == "教員確認済みの図解" for p in plates)
        assert "review_findings" not in repr(served)
        assert "source_fingerprint" not in repr(served)

    def test_document_context_opening_also_serves(self, plate_db):
        save_fixture(plate_db)
        _approve_all(plate_db)
        served = opening.build_opening(f"_doc:{DOC}", [DOC], course_focus="")
        assert len(served["documents"][0]["visual_plates"]) == 6

    def test_spec_survives_strip_and_learner_route(self, plate_db):
        from display_route import project_learner_payload

        save_fixture(plate_db)
        _approve_all(plate_db)
        served = opening.build_opening("course1", [DOC])
        routed = project_learner_payload(served)
        source = fixture_plates()
        for out in (served, routed):
            plates = out["documents"][0]["visual_plates"]
            assert [p["plate_spec"] for p in plates] == [p["spec"] for p in source]
            assert [p["plate_id"] for p in plates] == [
                p["plate_id"] for p in served["documents"][0]["visual_plates"]
            ]

    def test_read_failure_is_soft(self, monkeypatch, plate_db):
        _patch_opening_reads(monkeypatch, opening, thesis=_THESIS)
        baseline = opening.build_opening("course1", [DOC])
        monkeypatch.setattr(opening, "_load_learner_visual_plates", _REAL_LOADER)

        def _boom():
            raise RuntimeError("db down")

        monkeypatch.setattr("core.postgres.get_session", _boom)
        assert opening.build_opening("course1", [DOC]) == baseline

    def test_audio_flags_are_read_and_failures_mean_no_audio(self, monkeypatch, plate_db):
        from core.visual_explainer import audio

        ids = save_fixture(plate_db)
        _approve_all(plate_db)
        monkeypatch.setattr(audio, "audio_flags", lambda session, rows, **kw: {ids[1]: True})
        plates = opening.build_opening("course1", [DOC])["documents"][0]["visual_plates"]
        assert [p["has_audio"] for p in plates] == [False, True, False, False, False, False]

        def _boom(*a, **k):
            raise NotImplementedError

        monkeypatch.setattr(audio, "audio_flags", _boom)
        plates = opening.build_opening("course1", [DOC])["documents"][0]["visual_plates"]
        assert not any(p["has_audio"] for p in plates)

    def test_delivery_never_generates(self, monkeypatch, plate_db):
        from core.visual_explainer import audio

        def _no(*a, **k):
            raise AssertionError("学習者の経路で音声を作らない")

        monkeypatch.setattr(audio, "generate_and_store", _no)
        save_fixture(plate_db)
        _approve_all(plate_db)
        opening.build_opening("course1", [DOC])
        fn = extract_function_source(_OPENING_SRC, "_load_learner_visual_plates")
        assert_source_forbids(
            fn,
            ["generate_and_store", "generate_tts", "build_and_store_plates", "core.llm", "core.tts"],
            context="opening._load_learner_visual_plates",
        )


# ---------------------------------------------------------------------------
# ルート経由（LearnerDisplayRoute）: コースの開幕と document 直付けの開幕
# ---------------------------------------------------------------------------


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from api.main import app

    return TestClient(app)


def _headers():
    import jwt

    payload = {"sub": "55555555-5555-5555-5555-555555555555", "role": "STUDENT",
               "username": "s1", "email": "s1@test.com"}
    return {"Authorization": "Bearer " + jwt.encode(payload, "test-secret-key", algorithm="HS256")}


class TestRoutes:
    def _setup(self, monkeypatch, plate_db):
        import routes.learning as learning_mod

        save_fixture(plate_db)
        _approve_all(plate_db)
        # 内部 ID の形を含む LaTeX でも、射影で書き換わらない
        lanes = next(r for r in plate_db.rows if r["evidence"]["plate_type"] == "lanes")
        lanes["evidence"]["spec"] = copy.deepcopy(lanes["evidence"]["spec"])
        lanes["evidence"]["spec"]["formula"]["latex"] = r"x_{step_1} + \beta_{K^2}"
        monkeypatch.setattr(learning_mod, "get_course_data", lambda uid, cid: {"sources": []})
        monkeypatch.setattr(learning_mod, "list_course_source_document_ids", lambda cd: [DOC])
        monkeypatch.setattr(learning_mod, "fetch_active_carryover", lambda uid, cid: None)
        monkeypatch.setattr(learning_mod, "fetch_intentions", lambda uid, cid: [])
        monkeypatch.setattr(
            learning_mod, "_resolve_discuss_document", lambda uid, ref: (DOC, "paper.pdf", "Paper")
        )
        monkeypatch.setattr(learning_mod, "_record_document_discuss_event", lambda *a, **k: None)
        return {r["id"]: r for r in plate_db.rows}

    @pytest.mark.parametrize(
        "path",
        [
            "/api/learning/courses/course-1/discuss/opening",
            f"/api/learning/documents/{DOC}/discuss/opening",
        ],
    )
    def test_both_openings_serve_plates_verbatim(self, client, monkeypatch, plate_db, path):
        rows = self._setup(monkeypatch, plate_db)
        r = client.get(path, headers=_headers())
        assert r.status_code == 200, r.text
        plates = r.json()["documents"][0]["visual_plates"]
        assert len(plates) == 6
        for plate in plates:
            row = rows[plate["plate_id"]]
            assert plate["plate_spec"] == row["evidence"]["spec"]
        lanes = next(p for p in plates if p["plate_type"] == "lanes")
        assert lanes["plate_spec"]["formula"]["latex"] == r"x_{step_1} + \beta_{K^2}"
        range_plate = next(p for p in plates if p["plate_type"] == "range")
        assert range_plate["plate_spec"]["axes"][0]["low"] == 0.8
        assert "review_findings" not in r.text and "source_fingerprint" not in r.text
