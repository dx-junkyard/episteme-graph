"""作業台の部品「攻略の読み」（攻略の型のライブラリ Phase 3・§11・migration 110・実 DB 不使用）。

- 読める論文の中だけ（WB3）・本人のみ（WB1）・共有の対象外。
- 語彙外の妨げは ``other``・凍結版の無い攻略の型のキーは落とす（自由記述の名前は残る — AK-O1）。
- 並置: 本人の読みと教員が確定した読み取りを並べるだけ（採点・一致の欄なし・数なし）。
- 選択肢: 妨げ・手放すものの語彙 + 凍結版のある攻略の型だけ。
"""

from __future__ import annotations

import re
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core.attack_patterns import learner as attack_learner  # noqa: E402
from core.attack_patterns import vocab as attack_vocab  # noqa: E402
from core.workbench import schema  # noqa: E402
from core.workbench import share as wb_share  # noqa: E402
from routes import workbench as wb  # noqa: E402
from tests.test_attack_patterns_learner_core import ALL, KEY_A, KEY_B  # noqa: E402
from tests.workbench_fakes import FakeSession, FakeStore, doc_id  # noqa: E402

STUDENT = {"id": str(uuid.UUID(int=10)), "role": "STUDENT"}
OTHER = {"id": str(uuid.UUID(int=11)), "role": "STUDENT"}
D1, D2, HIDDEN = doc_id(1), doc_id(2), doc_id(9)
VISIBLE = {STUDENT["id"]: [D1, D2], OTHER["id"]: [D1]}
TITLES = {D1: "論文一", D2: "論文二", HIDDEN: "見えない論文"}
SQL_102 = (BACKEND / "db" / "102_workbench.sql").read_text(encoding="utf-8")
SQL_110 = (BACKEND / "db" / "110_workbench_attack_reading_part.sql").read_text(encoding="utf-8")


@pytest.fixture
def env(monkeypatch):
    from api.main import app
    from dependencies import _get_current_user

    fake = FakeStore()
    for module in (wb, wb_share):
        monkeypatch.setattr(module, "store", fake)
    monkeypatch.setattr(wb, "_session", FakeSession)
    monkeypatch.setattr(wb, "_visible", lambda uid: list(VISIBLE.get(uid, [])))
    monkeypatch.setattr(
        wb, "_document_titles", lambda session, ids, visible: {d: TITLES[d] for d in ids if d in visible}
    )
    state = {"frozen": {KEY_A: ALL[KEY_A]}, "storyline_calls": []}
    monkeypatch.setattr(attack_learner, "load_frozen_strategy_cards", lambda s: state["frozen"])

    def _storyline(session, document_id, *, allowed_document_ids, with_predict=True):
        state["storyline_calls"].append((document_id, sorted(allowed_document_ids), with_predict))
        return {"available": True, "document_id": document_id, "storyline": [
            {"ordered": True, "stage_label": "s", "obstacle_kind": "small_ratio", "obstacle_name": "n",
             "obstacle_tell": "", "obstacle_claims": [{"text": "t"}], "concession_kind": "",
             "concession_name": "", "concession_claims": [], "methods": [], "facts": []},
        ], "facts": [], "label": attack_learner.STORYLINE_LABEL}

    monkeypatch.setattr(attack_learner, "learner_storyline", _storyline)
    user = {"current": STUDENT}
    app.dependency_overrides[_get_current_user] = lambda: user["current"]
    client = TestClient(app)
    try:
        yield {"client": client, "fake": fake, "user": user, "state": state}
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


def _create(client, **reading):
    body = {"layer": "attack_reading", "name": "論文一の攻め方",
            "attack_reading": {"document_id": D1, "obstacle_kind": "small_ratio", **reading}}
    return client.post("/api/me/workbench/parts", json=body)


class TestSchema:
    def test_layers(self):
        assert schema.PART_LAYER_ATTACK_READING in schema.PART_LAYERS_ALL
        assert schema.PART_LAYER_ATTACK_READING not in schema.PART_LAYERS
        assert schema.PART_LAYER_ATTACK_READING not in schema.PART_LAYER_TO_ENTRY_TYPE
        assert schema.WORKBENCH_PART_LAYER_LABELS[schema.PART_LAYER_ATTACK_READING] == "攻略の読み"

    def test_migration_110_check_equals_all_layers(self):
        m = re.search(r"CHECK \(layer IN \(([^)]*)\)\)", SQL_110)
        assert m is not None
        values = {v.strip().strip("'") for v in m.group(1).split(",")}
        assert values == set(schema.PART_LAYERS_ALL)
        assert "ADD COLUMN IF NOT EXISTS attack_reading JSONB" in SQL_110
        assert "DELETE" not in SQL_110.upper().replace("DELETE 文", "")

    def test_normalize(self):
        got = schema.normalize_attack_reading({
            "document_id": D1.upper(), "obstacle_kind": "not-a-kind", "strategy_key": "自分の名前",
            "concession_kind": "nope", "note": "x" * 5000,
        })
        assert got["document_id"] == D1
        assert got["obstacle_kind"] == attack_vocab.OTHER
        assert got["strategy_key"] == "" and got["strategy_name"] == "自分の名前"
        assert got["concession_kind"] == ""
        assert len(got["note"]) == schema.MAX_ATTACK_NOTE_CHARS
        assert schema.normalize_attack_reading({"document_id": "bad"})["document_id"] == ""


class TestCreate:
    def test_create_with_frozen_strategy(self, env):
        r = _create(env["client"], strategy_key=KEY_A, concession_kind="detail")
        assert r.status_code == 201, r.text
        reading = r.json()["part"]["attack_reading"]
        assert reading["document_title"] == "論文一"
        assert reading["strategy_key"] == KEY_A and reading["strategy_name"] == ALL[KEY_A]["name"]
        assert reading["obstacle_name"] == attack_vocab.obstacle_name("small_ratio")
        assert reading["concession_name"] == attack_vocab.concession_name("detail")
        assert r.json()["part"]["layer_label"] == "攻略の読み"

    def test_unfrozen_strategy_key_is_dropped_but_free_name_kept(self, env):
        r = _create(env["client"], strategy_key=KEY_B, strategy_name="分からない分を係数に")
        reading = r.json()["part"]["attack_reading"]
        assert reading["strategy_key"] == "" and reading["strategy_name"] == "分からない分を係数に"

    def test_unreadable_document_is_422(self, env):
        r = env["client"].post("/api/me/workbench/parts", json={
            "layer": "attack_reading", "name": "x", "attack_reading": {"document_id": HIDDEN}})
        assert r.status_code == 422
        assert r.json()["detail"] == schema.FACT_ATTACK_READING_DOCUMENT

    def test_missing_body_is_422(self, env):
        r = env["client"].post("/api/me/workbench/parts", json={"layer": "attack_reading", "name": "x"})
        assert r.status_code == 422

    def test_other_layers_have_no_attack_reading(self, env):
        r = env["client"].post("/api/me/workbench/parts", json={"layer": "term", "name": "語"})
        assert r.status_code == 201
        assert "attack_reading" not in r.json()["part"]


class TestUpdateAndShare:
    def test_layer_cannot_switch(self, env):
        part = _create(env["client"]).json()["part"]
        r = env["client"].patch(f"/api/me/workbench/parts/{part['id']}", json={"layer": "term"})
        assert r.status_code == 422
        assert r.json()["detail"] == schema.FACT_ATTACK_READING_LAYER_FIXED

    def test_update_reading_checks_visibility(self, env):
        part = _create(env["client"]).json()["part"]
        ok = env["client"].patch(f"/api/me/workbench/parts/{part['id']}",
                                 json={"attack_reading": {"document_id": D2, "obstacle_kind": "too_costly"}})
        assert ok.status_code == 200, ok.text
        assert ok.json()["part"]["attack_reading"]["document_id"] == D2
        bad = env["client"].patch(f"/api/me/workbench/parts/{part['id']}",
                                  json={"attack_reading": {"document_id": HIDDEN}})
        assert bad.status_code == 422

    def test_not_shareable(self, env):
        part = _create(env["client"]).json()["part"]
        r = env["client"].post(f"/api/me/workbench/parts/{part['id']}/share")
        assert r.status_code == 409
        assert r.json()["detail"] == schema.FACT_ATTACK_READING_NOT_SHAREABLE

    def test_other_user_gets_404(self, env):
        part = _create(env["client"]).json()["part"]
        env["user"]["current"] = OTHER
        assert env["client"].get(f"/api/me/workbench/parts/{part['id']}/attack-compare").status_code == 404


class TestCompare:
    def test_side_by_side_without_scoring(self, env):
        part = _create(env["client"], strategy_key=KEY_A).json()["part"]
        r = env["client"].get(f"/api/me/workbench/parts/{part['id']}/attack-compare")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["label"] == schema.ATTACK_COMPARE_LABEL
        assert body["mine"]["strategy_key"] == KEY_A
        assert body["teacher"]["available"] is True
        assert env["state"]["storyline_calls"] == [(D1, sorted([D1, D2]), False)]
        flat = repr(body)
        for banned in ("match", "score", "correct", "agree", "count"):
            assert f"'{banned}" not in flat

    def test_unreadable_document_hides_the_teacher_side(self, env, monkeypatch):
        part = _create(env["client"]).json()["part"]
        monkeypatch.setattr(wb, "_visible", lambda uid: [D2])
        r = env["client"].get(f"/api/me/workbench/parts/{part['id']}/attack-compare")
        body = r.json()
        assert body["teacher"]["available"] is False
        assert body["teacher"]["facts"] == [schema.FACT_ATTACK_READING_TEACHER_HIDDEN]
        assert body["mine"]["document_title"] == ""
        assert env["state"]["storyline_calls"] == []

    def test_non_attack_part_is_422(self, env):
        part = env["client"].post("/api/me/workbench/parts", json={"layer": "term", "name": "語"}).json()["part"]
        assert env["client"].get(f"/api/me/workbench/parts/{part['id']}/attack-compare").status_code == 422


class TestVocab:
    def test_vocab_and_frozen_strategies_only(self, env):
        body = env["client"].get("/api/me/workbench/attack-vocab").json()
        assert [o["key"] for o in body["obstacle_kinds"]] == attack_vocab.obstacle_keys()
        assert [o["key"] for o in body["concession_kinds"]] == attack_vocab.concession_keys()
        assert [s["card_key"] for s in body["strategies"]] == [KEY_A]
        assert body["facts"] == []

    def test_no_frozen_strategies_fact(self, env):
        env["state"]["frozen"] = {}
        body = env["client"].get("/api/me/workbench/attack-vocab").json()
        assert body["strategies"] == [] and body["facts"] == [schema.FACT_ATTACK_NO_FROZEN_STRATEGIES]


def test_migration_102_check_is_kept_for_the_five_library_layers():
    m = re.search(r"layer\s+TEXT NOT NULL\s+CHECK \(layer IN \(([^)]*)\)\)", SQL_102)
    assert m is not None
    assert {v.strip().strip("'") for v in m.group(1).split(",")} == set(schema.PART_LAYERS)
