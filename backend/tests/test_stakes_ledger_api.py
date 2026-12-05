"""SL層（賭け金の台帳, Stakes Ledger）— routes / 投影スコープ（第2波）のテスト。

対象: backend/api/routes/doubt.py（SL-1〜SL-4 の新規/拡張エンドポイント）/
backend/core/doubt/open_assumptions.py（SL-4 投影拡張）/
backend/core/discuss/opening.py（SL-1 結線）。

routes/doubt.py は `from dependencies import ...` の flat import を含むため、
`sys.path` に `backend/` と `backend/api/` の両方を通してから
`from api.routes import doubt` で直接 import する
（test_understanding_cycle_api.py / test_personal_graph_map_ops.py と同型の手法）。
DB / FastAPI TestClient は使わず、ルート関数を直接呼び、`_pg_session` を
フェイクセッションに差し替えて分岐ロジックを検証する。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "api"))

from fastapi import HTTPException  # noqa: E402

from api.routes import doubt  # noqa: E402
from core.doubt import open_assumptions  # noqa: E402
from core.discuss import opening  # noqa: E402


# ===========================================================================
# フェイクセッション（SQL 部分文字列 → 応答 のディスパッチ方式）
# ===========================================================================


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows) if rows is not None else []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _FakeSession:
    """(predicate(sql) -> bool, rows) の列に先勝ちでディスパッチする。

    マッチしない SQL（大半の UPDATE/INSERT）は空の結果を返す（route 側の
    コードはこれらの戻り値を使わないため無害）。
    """

    def __init__(self, handlers=None):
        self._handlers = list(handlers or [])
        self.calls: list[tuple[str, dict]] = []
        self.committed = 0
        self.rolled_back = 0
        self.closed = False

    def execute(self, stmt, params=None):
        sql = str(stmt)
        params = dict(params or {})
        self.calls.append((sql, params))
        for predicate, rows in self._handlers:
            if predicate(sql):
                return _FakeResult(rows)
        return _FakeResult([])

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _open_ledger_gates(request, monkeypatch):
    """IK-0899 / IK-0900 の対象単位ゲートを開ける（このファイルは分岐ロジックの単体）。

    ゲートそのものは ``test_doubt_ledger_gates_round25.py`` と、このファイルの
    ``TestEvidenceLineRequiresDocumentEdit``（``real_ledger_gates = True``）が検査する。
    """
    if getattr(request.cls, "real_ledger_gates", False):
        return
    monkeypatch.setattr(doubt, "_require_editable_ledger_target", lambda *a, **k: "doc-1")
    monkeypatch.setattr(
        doubt, "_ledger_target_access", lambda *a, **k: {"document_id": "doc-1", "can_edit": True}
    )
    monkeypatch.setattr(doubt, "_require_viewable_challenge_target", lambda *a, **k: None)
    monkeypatch.setattr(doubt, "_require_editable_assumption", lambda *a, **k: None)


def _no_session():
    raise AssertionError("this test expects validation to fail before a DB session opens")


# ---------------------------------------------------------------------------
# epistemic_ledger 行のフェイク行ビルダ（_fetch_ledger_row の15列と対応）
# ---------------------------------------------------------------------------

_LEDGER_COLUMNS = (
    "id", "target_id", "target_type", "document_id", "course_id",
    "verification_status", "verification_scopes", "scope_candidates",
    "consensus_explicit", "consensus_behavioral", "load_score",
    "created_at", "updated_at", "falsification_conditions", "falsification_candidates",
    # P4-5（migration 083 / knowledge_transfer_design.md §8）で末尾に追加された列。
    "evidence_lines",
)


def _ledger_row(**overrides) -> tuple:
    defaults = {
        "id": "led-1", "target_id": "target-1", "target_type": "claim",
        "document_id": "doc-1", "course_id": "course-1",
        "verification_status": "untested", "verification_scopes": [],
        "scope_candidates": [], "consensus_explicit": {}, "consensus_behavioral": 0,
        "load_score": None, "created_at": "2024-01-01", "updated_at": "2024-01-01",
        "falsification_conditions": [], "falsification_candidates": [],
        "evidence_lines": [],
    }
    defaults.update(overrides)
    return tuple(defaults[c] for c in _LEDGER_COLUMNS)


def _is_ledger_select(sql: str) -> bool:
    return "SELECT id::text, target_id, target_type" in sql and "FROM epistemic_ledger" in sql


def _capture_audit(monkeypatch):
    """`_record_doubt_event` をキャプチャして副作用の DB 書き込みを避ける。"""
    calls: list[tuple] = []
    monkeypatch.setattr(doubt, "_record_doubt_event", lambda *a, **kw: calls.append((a, kw)))
    return calls


# ===========================================================================
# SL-1: POST .../falsification-conditions（手動記帳）
# ===========================================================================


class TestAddFalsificationCondition:
    def test_empty_statement_is_422_without_opening_session(self, monkeypatch):
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.FalsificationConditionCreateRequest(
            statement="", kind="observation_value", reason="r", evidence_quote="q",
        )
        with pytest.raises(HTTPException) as exc:
            doubt.add_falsification_condition("claim", "c1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_invalid_kind_is_422(self, monkeypatch):
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.FalsificationConditionCreateRequest(
            statement="s", kind="bogus", reason="r", evidence_quote="q",
        )
        with pytest.raises(HTTPException) as exc:
            doubt.add_falsification_condition("claim", "c1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_empty_reason_is_422(self, monkeypatch):
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.FalsificationConditionCreateRequest(
            statement="s", kind="observation_value", reason="", evidence_quote="q",
        )
        with pytest.raises(HTTPException) as exc:
            doubt.add_falsification_condition("claim", "c1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_missing_evidence_for_non_not_formulable_kind_is_422(self, monkeypatch):
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.FalsificationConditionCreateRequest(
            statement="s", kind="observation_value", reason="r",
            evidence_ids=[], evidence_quote="",
        )
        with pytest.raises(HTTPException) as exc:
            doubt.add_falsification_condition("claim", "c1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_not_formulable_kind_does_not_require_evidence(self, monkeypatch):
        session = _FakeSession([(_is_ledger_select, [_ledger_row()])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        _capture_audit(monkeypatch)
        body = doubt.FalsificationConditionCreateRequest(
            statement="定式化できない", kind="not_formulable", reason="r",
            evidence_ids=[], evidence_quote="",
        )
        result = doubt.add_falsification_condition("claim", "c1", body, current_user={"id": "u1"})
        assert result["ok"] is True
        assert result["condition"]["kind"] == "not_formulable"

    def test_invalid_reachability_is_422(self, monkeypatch):
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.FalsificationConditionCreateRequest(
            statement="s", kind="observation_value", reason="r", evidence_quote="q",
            reachability="bogus",
        )
        with pytest.raises(HTTPException) as exc:
            doubt.add_falsification_condition("claim", "c1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_success_attributes_recorded_by_to_current_user(self, monkeypatch):
        session = _FakeSession([(_is_ledger_select, [_ledger_row()])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        audit_calls = _capture_audit(monkeypatch)
        body = doubt.FalsificationConditionCreateRequest(
            statement="測定値が閾値を超えれば覆る", kind="observation_value", reason="出典に明記",
            evidence_quote="原文の引用", reachability="reachable",
        )
        result = doubt.add_falsification_condition("claim", "c1", body, current_user={"id": "teacher-1"})
        assert result["ok"] is True
        condition = result["condition"]
        assert condition["statement"] == "測定値が閾値を超えれば覆る"
        assert condition["recorded_by"] == "teacher-1"
        assert condition["reachability"] == "reachable"
        assert condition["from_candidate_id"] == ""
        assert "confidence" not in condition
        assert len(audit_calls) == 1
        assert audit_calls[0][0][5]["action"] == "falsification_add"


# ===========================================================================
# SL-1: PATCH .../falsification-conditions/{condition_id}
# ===========================================================================


class TestPatchFalsificationCondition:
    def _existing_condition(self, **overrides):
        base = {
            "condition_id": "cond-1", "statement": "s", "kind": "observation_value",
            "reachability": "unassessed", "evidence_ids": [], "evidence_quote": "q",
            "recorded_by": "teacher-0", "reason": "r", "recorded_at": "2024-01-01",
            "from_candidate_id": "",
        }
        base.update(overrides)
        return base

    def test_ledger_not_found_is_404(self, monkeypatch):
        session = _FakeSession([(_is_ledger_select, [])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.FalsificationConditionPatchRequest(reachability="reachable")
        with pytest.raises(HTTPException) as exc:
            doubt.patch_falsification_condition("claim", "c1", "cond-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 404

    def test_condition_not_found_is_404(self, monkeypatch):
        row = _ledger_row(falsification_conditions=[self._existing_condition(condition_id="other")])
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.FalsificationConditionPatchRequest(reachability="reachable")
        with pytest.raises(HTTPException) as exc:
            doubt.patch_falsification_condition("claim", "c1", "cond-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 404

    def test_patch_clearing_evidence_on_non_not_formulable_kind_is_422(self, monkeypatch):
        row = _ledger_row(falsification_conditions=[self._existing_condition()])
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.FalsificationConditionPatchRequest(evidence_quote="")
        with pytest.raises(HTTPException) as exc:
            doubt.patch_falsification_condition("claim", "c1", "cond-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_successful_reachability_patch(self, monkeypatch):
        row = _ledger_row(falsification_conditions=[self._existing_condition()])
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        audit_calls = _capture_audit(monkeypatch)
        body = doubt.FalsificationConditionPatchRequest(reachability="reachable")
        result = doubt.patch_falsification_condition("claim", "c1", "cond-1", body, current_user={"id": "u1"})
        assert result["condition"]["reachability"] == "reachable"
        assert audit_calls[0][0][5]["action"] == "falsification_patch"


# ===========================================================================
# SL-1: 候補の confirm / dismiss
# ===========================================================================


class TestConfirmFalsificationCandidate:
    def _candidate(self, **overrides):
        base = {
            "candidate_id": "cand-1", "statement": "測定値がずれれば覆る",
            "kind": "observation_value", "evidence_quote": "出典の原文",
            "reason": "出典に明記", "confidence": 0.8, "status": "candidate",
            "detector_version": "v1", "created_at": "2024-01-01",
        }
        base.update(overrides)
        return base

    def test_candidate_not_found_is_404(self, monkeypatch):
        session = _FakeSession([(_is_ledger_select, [_ledger_row()])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        with pytest.raises(HTTPException) as exc:
            doubt.confirm_falsification_candidate(
                "claim", "c1", "missing", body=None, current_user={"id": "u1"},
            )
        assert exc.value.status_code == 404

    def test_already_processed_candidate_is_422(self, monkeypatch):
        row = _ledger_row(falsification_candidates=[self._candidate(status="dismissed")])
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        with pytest.raises(HTTPException) as exc:
            doubt.confirm_falsification_candidate(
                "claim", "c1", "cand-1", body=None, current_user={"id": "u1"},
            )
        assert exc.value.status_code == 422

    def test_confirm_defaults_reachability_to_unassessed_and_keeps_candidate_row(self, monkeypatch):
        candidate = self._candidate()
        row = _ledger_row(falsification_candidates=[candidate])
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        audit_calls = _capture_audit(monkeypatch)
        result = doubt.confirm_falsification_candidate(
            "claim", "c1", "cand-1", body=None, current_user={"id": "teacher-9"},
        )
        condition = result["condition"]
        assert condition["reachability"] == "unassessed"
        assert condition["statement"] == candidate["statement"]
        assert condition["recorded_by"] == "teacher-9"
        assert condition["from_candidate_id"] == "cand-1"
        assert "confidence" not in condition
        # 候補行自体は昇格せず confirmed で保持される（in-place mutate。P4）
        assert candidate["status"] == "confirmed"
        assert candidate["confirmed_by"] == "teacher-9"
        assert audit_calls[0][0][5]["action"] == "falsification_candidate_confirm"

    def test_confirm_accepts_reachability_override(self, monkeypatch):
        candidate = self._candidate()
        row = _ledger_row(falsification_candidates=[candidate])
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        _capture_audit(monkeypatch)
        body = doubt.FalsificationCandidateConfirmRequest(reachability="reachable")
        result = doubt.confirm_falsification_candidate(
            "claim", "c1", "cand-1", body=body, current_user={"id": "u1"},
        )
        assert result["condition"]["reachability"] == "reachable"


class TestDismissFalsificationCandidate:
    def test_not_found_is_404(self, monkeypatch):
        session = _FakeSession([(_is_ledger_select, [_ledger_row()])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        with pytest.raises(HTTPException) as exc:
            doubt.dismiss_falsification_candidate("claim", "c1", "missing", current_user={"id": "u1"})
        assert exc.value.status_code == 404

    def test_dismiss_marks_status_and_preserves_row(self, monkeypatch):
        candidate = {"candidate_id": "cand-1", "statement": "s", "status": "candidate"}
        row = _ledger_row(falsification_candidates=[candidate])
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        audit_calls = _capture_audit(monkeypatch)
        result = doubt.dismiss_falsification_candidate("claim", "c1", "cand-1", current_user={"id": "u1"})
        assert result == {"ok": True, "candidate_id": "cand-1", "status": "dismissed"}
        assert candidate["status"] == "dismissed"
        assert audit_calls[0][0][5]["action"] == "falsification_candidate_dismiss"


class TestRefreshFalsificationCandidates:
    def test_schedules_and_reports_ok(self, monkeypatch):
        calls = []
        monkeypatch.setattr(
            doubt, "maybe_schedule_falsification_candidates",
            lambda **kw: calls.append(kw) or True,
        )
        # IK-0852: 範囲はコースの教材から求めた document 集合（ゲートを通した後）。
        monkeypatch.setattr(doubt, "_course_scope_document_ids", lambda _cid, _user: ["doc-1"])
        result = doubt.refresh_falsification_candidates("course-1", current_user={"id": "u1"})
        assert result == {"ok": True, "scheduled": True, "note": doubt.BATCH_SCHEDULED_NOTE}
        assert calls == [{"course_id": "course-1", "document_ids": ["doc-1"]}]

    def test_empty_scope_does_not_schedule_and_says_why(self, monkeypatch):
        """IK-0853: 教材に解析済みの論文が無いなら起動せず、理由を返す（黙って受け付けない）。"""
        calls = []
        monkeypatch.setattr(
            doubt, "maybe_schedule_falsification_candidates",
            lambda **kw: calls.append(kw) or True,
        )
        monkeypatch.setattr(doubt, "_course_scope_document_ids", lambda _cid, _user: [])
        result = doubt.refresh_falsification_candidates("course-1", current_user={"id": "u1"})
        assert result["scheduled"] is False
        assert result["reason"] == "no_documents"
        assert result["note"] == doubt.SCOPE_NO_DOCUMENTS_NOTE
        assert calls == []


# ===========================================================================
# SL-2: 観測ターゲット一覧・反実仮想の拡張
# ===========================================================================


class TestObservationTargetsEndpoint:
    def test_delegates_to_core_function(self, monkeypatch):
        session = _FakeSession([])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        # course_id 直指定の編集権限ゲート（P0）は通過済みとして委譲だけを見る。
        # ゲート自体の検証は tests/test_object_scope_authorization.py。
        monkeypatch.setattr(
            doubt, "_require_editable_course_or_404", lambda _cid, _user: {"title": "c"},
        )
        captured = {}

        monkeypatch.setattr(doubt, "list_course_source_document_ids", lambda _course: {"doc-1"})

        def _fake_targets(_session, *, document_ids, **_kw):
            captured["document_ids"] = document_ids
            return [{"claim_id": "c1", "label": "L", "identified_via": "dsl_measures"}]

        monkeypatch.setattr(doubt, "observation_claim_targets", _fake_targets)
        result = doubt.get_observation_targets("course-1", current_user={"id": "u1"})
        # IK-0852: course_id 列ではなくコースの教材の document 集合で絞る。
        assert captured["document_ids"] == ["doc-1"]
        assert result == {"targets": [{"claim_id": "c1", "label": "L", "identified_via": "dsl_measures"}]}
        assert session.closed is True


class TestObservationClaimIdsHelper:
    def test_invalid_aspect_is_422(self):
        obs = [doubt.ToggledObservation(claim_id="c1", aspect="bogus")]
        with pytest.raises(HTTPException) as exc:
            doubt._observation_claim_ids(obs)
        assert exc.value.status_code == 422

    def test_valid_aspects_pass_through_claim_ids(self):
        obs = [
            doubt.ToggledObservation(claim_id="c1", aspect="value"),
            doubt.ToggledObservation(claim_id="c2", aspect="systematics"),
        ]
        assert doubt._observation_claim_ids(obs) == ["c1", "c2"]

    def test_blank_claim_id_is_dropped(self):
        obs = [doubt.ToggledObservation(claim_id="  ", aspect="value")]
        assert doubt._observation_claim_ids(obs) == []


class TestRequireAtLeastOneToggle:
    def test_both_empty_is_422(self):
        with pytest.raises(HTTPException) as exc:
            doubt._require_at_least_one_toggle([], [])
        assert exc.value.status_code == 422

    def test_assumption_only_is_allowed(self):
        doubt._require_at_least_one_toggle(["a1"], [])

    def test_observation_only_is_allowed(self):
        doubt._require_at_least_one_toggle([], [doubt.ToggledObservation(claim_id="c1")])


class TestComputeCounterfactualRoute:
    def test_combines_assumption_and_observation_ids(self, monkeypatch):
        session = _FakeSession([])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        captured = {}

        def _fake_compute(_session, *, toggled_assumption_ids, document_ids):
            captured["ids"] = list(toggled_assumption_ids)
            captured["document_ids"] = list(document_ids)
            return {"toggled_assumption_ids": toggled_assumption_ids}

        monkeypatch.setattr(doubt, "compute_counterfactual", _fake_compute)
        body = doubt.CounterfactualComputeRequest(
            toggled_assumption_ids=["a1"],
            toggled_observations=[doubt.ToggledObservation(claim_id="c1", aspect="value")],
        )
        out = doubt.compute_counterfactual_route(body, current_user={"id": "u1"})
        # IK-0903: 範囲（開いているグラフの論文）の観測でなければ伝播に渡さず、事実文で残す。
        assert captured["ids"] == ["a1"]
        assert any(w.startswith(doubt.OBSERVATION_OUTSIDE_SCOPE_WARNING_PREFIX) for w in out["warnings"])
        # 範囲の指定が無ければ空（全コーパスへ黙って広げない — IK-0852 / fail-closed）
        assert captured["document_ids"] == []

    def test_observation_in_the_open_graph_is_toggled(self, monkeypatch):
        """IK-0903: 開いている論文の観測系主張なら、前提と結合して伝播に渡す。"""
        session = _FakeSession([])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        monkeypatch.setattr(doubt, "_counterfactual_scope_document_ids", lambda body, user: ["doc-1"])
        monkeypatch.setattr(
            doubt, "observation_claim_targets",
            lambda _s, *, document_ids, **_kw: [{"claim_id": "c1", "label": "観測", "identified_via": "claim_type"}],
        )
        captured = {}

        def _fake_compute(_session, *, toggled_assumption_ids, document_ids):
            captured["ids"] = list(toggled_assumption_ids)
            return {"toggled_assumption_ids": toggled_assumption_ids, "warnings": []}

        monkeypatch.setattr(doubt, "compute_counterfactual", _fake_compute)
        body = doubt.CounterfactualComputeRequest(
            toggled_assumption_ids=["a1"],
            toggled_observations=[doubt.ToggledObservation(claim_id="c1", aspect="value")],
            document_id="doc-1",
        )
        out = doubt.compute_counterfactual_route(body, current_user={"id": "u1"})
        assert captured["ids"] == ["a1", "c1"]
        assert out["warnings"] == []

    def test_document_id_scope_does_not_use_course_id(self, monkeypatch):
        """IK-0852: document_id があればその 1 件（閲覧権限付き）。course_id では絞らない。"""
        session = _FakeSession([])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        captured = {}
        monkeypatch.setattr(
            doubt, "compute_counterfactual",
            lambda _s, *, toggled_assumption_ids, document_ids: captured.update(docs=list(document_ids)) or {},
        )

        class _Access:
            found = True
            can_view = True
            document_id = "doc-uuid"

        monkeypatch.setattr(doubt, "resolve_document_access", lambda _uid, _ref: _Access())
        monkeypatch.setattr(
            doubt, "_course_scope_document_ids",
            lambda *_a: (_ for _ in ()).throw(AssertionError("course scope must not be used")),
        )
        body = doubt.CounterfactualComputeRequest(
            toggled_assumption_ids=["a1"], course_id="course-1", document_id="material-x",
        )
        doubt.compute_counterfactual_route(body, current_user={"id": "u1", "role": "TEACHER"})
        assert captured["docs"] == ["doc-uuid"]

    def test_document_without_view_permission_is_404(self, monkeypatch):
        class _Access:
            found = True
            can_view = False
            document_id = "doc-uuid"

        monkeypatch.setattr(doubt, "resolve_document_access", lambda _uid, _ref: _Access())
        monkeypatch.setattr(doubt, "_pg_session", lambda: _FakeSession([]))
        body = doubt.CounterfactualComputeRequest(toggled_assumption_ids=["a1"], document_id="d")
        with pytest.raises(HTTPException) as exc:
            doubt.compute_counterfactual_route(body, current_user={"id": "u1", "role": "TEACHER"})
        assert exc.value.status_code == 404

    def test_both_empty_is_422_before_compute_call(self, monkeypatch):
        called = []
        monkeypatch.setattr(doubt, "compute_counterfactual", lambda *a, **kw: called.append(1))
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.CounterfactualComputeRequest()
        with pytest.raises(HTTPException) as exc:
            doubt.compute_counterfactual_route(body, current_user={"id": "u1"})
        assert exc.value.status_code == 422
        assert called == []


class TestSaveCounterfactualSession:
    def test_persists_toggled_observations_column(self, monkeypatch):
        insert_calls = []

        def _is_cf_insert(sql):
            return "INSERT INTO counterfactual_sessions" in sql

        def _capture_insert(sql):
            return None

        session = _FakeSession([(_is_cf_insert, [("sess-1",)])])
        orig_execute = session.execute

        def _tracking_execute(stmt, params=None):
            sql = str(stmt)
            if "INSERT INTO counterfactual_sessions" in sql:
                insert_calls.append(dict(params or {}))
            return orig_execute(stmt, params)

        session.execute = _tracking_execute
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        monkeypatch.setattr(
            doubt, "compute_counterfactual",
            lambda *a, **kw: {
                "toggled_assumption_ids": ["a1", "c1"],
                "collapsed_node_ids": ["n1"],
                "surviving_node_ids": [],
                "indeterminate_node_ids": [],
                "node_labels": {"n1": "N1"},
                "warnings": [],
            },
        )
        _capture_audit(monkeypatch)
        body = doubt.CounterfactualSessionCreateRequest(
            toggled_assumption_ids=["a1"],
            toggled_observations=[doubt.ToggledObservation(claim_id="c1", aspect="systematics")],
        )
        result = doubt.save_counterfactual_session(body, current_user={"id": "u1"})
        assert result["session_id"] == "sess-1"
        assert len(insert_calls) == 1
        assert '"claim_id": "c1"' in insert_calls[0]["toggled_obs"]
        assert '"aspect": "systematics"' in insert_calls[0]["toggled_obs"]


# ===========================================================================
# SL-8: challenge → proposal 昇格 + proposal PATCH
# ===========================================================================


class TestCreateVerificationProposal:
    def test_missing_external_check_is_422(self, monkeypatch):
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.ProposalCreateRequest(proposal="実験Xで検証する", external_check="")
        with pytest.raises(HTTPException) as exc:
            doubt.create_verification_proposal("challenge-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422
        assert "コーパス外" in exc.value.detail

    def test_missing_proposal_text_is_422(self, monkeypatch):
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.ProposalCreateRequest(proposal="", external_check="確認済み")
        with pytest.raises(HTTPException) as exc:
            doubt.create_verification_proposal("challenge-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_invalid_reachability_is_422(self, monkeypatch):
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        body = doubt.ProposalCreateRequest(
            proposal="p", external_check="確認済み", reachability="bogus",
        )
        with pytest.raises(HTTPException) as exc:
            doubt.create_verification_proposal("challenge-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_withdrawn_challenge_cannot_be_promoted(self, monkeypatch):
        def _is_challenge_select(sql):
            return "SELECT status, course_id FROM challenges" in sql

        session = _FakeSession([(_is_challenge_select, [("withdrawn", "course-1")])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.ProposalCreateRequest(proposal="p", external_check="確認済み")
        with pytest.raises(HTTPException) as exc:
            doubt.create_verification_proposal("challenge-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_challenge_not_found_is_404(self, monkeypatch):
        def _is_challenge_select(sql):
            return "SELECT status, course_id FROM challenges" in sql

        session = _FakeSession([(_is_challenge_select, [])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.ProposalCreateRequest(proposal="p", external_check="確認済み")
        with pytest.raises(HTTPException) as exc:
            doubt.create_verification_proposal("challenge-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 404

    def test_success_returns_proposal_id(self, monkeypatch):
        def _is_challenge_select(sql):
            return "SELECT status, course_id FROM challenges" in sql

        def _is_proposal_insert(sql):
            return "INSERT INTO verification_proposals" in sql

        session = _FakeSession([
            (_is_challenge_select, [("open", "course-1")]),
            (_is_proposal_insert, [("proposal-1",)]),
        ])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        _capture_audit(monkeypatch)
        body = doubt.ProposalCreateRequest(
            proposal="実験Xで検証する", external_check="外部文献Yを確認した", reachability="reachable",
        )
        result = doubt.create_verification_proposal("challenge-1", body, current_user={"id": "u1"})
        assert result == {
            "ok": True, "proposal_id": "proposal-1", "challenge_status": "led_to_verification",
        }


class TestPatchVerificationProposal:
    @pytest.fixture(autouse=True)
    def _viewable(self, monkeypatch):
        # IK-0999（第 5 波）: 提案の遷移は疑義の対象を閲覧できる教員だけ。ここでは遷移規則だけを見る。
        monkeypatch.setattr(doubt, "_require_viewable_proposal_target", lambda *a, **k: None)

    def _session_with_status(self, status: str) -> _FakeSession:
        def _is_proposal_select(sql):
            return "SELECT status FROM verification_proposals" in sql

        return _FakeSession([(_is_proposal_select, [(status,)])])

    def test_not_found_is_404(self, monkeypatch):
        def _is_proposal_select(sql):
            return "SELECT status FROM verification_proposals" in sql

        session = _FakeSession([(_is_proposal_select, [])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.ProposalPatchRequest(status="in_progress")
        with pytest.raises(HTTPException) as exc:
            doubt.patch_verification_proposal("proposal-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 404

    def test_forward_transition_allowed(self, monkeypatch):
        session = self._session_with_status("proposed")
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        _capture_audit(monkeypatch)
        body = doubt.ProposalPatchRequest(status="in_progress")
        result = doubt.patch_verification_proposal("proposal-1", body, current_user={"id": "u1"})
        assert result == {"ok": True, "proposal_id": "proposal-1", "status": "in_progress"}

    def test_skip_ahead_transition_is_422(self, monkeypatch):
        session = self._session_with_status("proposed")
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.ProposalPatchRequest(status="completed")
        with pytest.raises(HTTPException) as exc:
            doubt.patch_verification_proposal("proposal-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_withdraw_allowed_from_any_open_point(self, monkeypatch):
        session = self._session_with_status("in_progress")
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        _capture_audit(monkeypatch)
        body = doubt.ProposalPatchRequest(status="withdrawn")
        result = doubt.patch_verification_proposal("proposal-1", body, current_user={"id": "u1"})
        assert result["status"] == "withdrawn"

    def test_transition_from_withdrawn_is_422(self, monkeypatch):
        session = self._session_with_status("withdrawn")
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.ProposalPatchRequest(status="in_progress")
        with pytest.raises(HTTPException) as exc:
            doubt.patch_verification_proposal("proposal-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_invalid_status_value_is_422(self, monkeypatch):
        session = self._session_with_status("proposed")
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.ProposalPatchRequest(status="bogus")
        with pytest.raises(HTTPException) as exc:
            doubt.patch_verification_proposal("proposal-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422

    def test_reachability_only_update_does_not_require_status(self, monkeypatch):
        session = self._session_with_status("proposed")
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.ProposalPatchRequest(reachability="reachable")
        result = doubt.patch_verification_proposal("proposal-1", body, current_user={"id": "u1"})
        assert result["status"] == "proposed"

    def test_invalid_reachability_is_422(self, monkeypatch):
        session = self._session_with_status("proposed")
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        body = doubt.ProposalPatchRequest(reachability="bogus")
        with pytest.raises(HTTPException) as exc:
            doubt.patch_verification_proposal("proposal-1", body, current_user={"id": "u1"})
        assert exc.value.status_code == 422


# ===========================================================================
# GET .../ledger/{t}/{id} の拡張（falsification_conditions / candidates / support_lines）
# ===========================================================================


class TestGetLedgerEntryExtension:
    def test_response_includes_projected_conditions_and_candidate_only_status(self, monkeypatch):
        condition = {
            "condition_id": "cond-1", "statement": "s", "kind": "observation_value",
            "reachability": "reachable", "evidence_ids": [], "evidence_quote": "q",
            "recorded_by": "teacher-1", "reason": "r", "recorded_at": "2024-01-01",
            "from_candidate_id": "",
        }
        candidate_pending = {
            "candidate_id": "cand-1", "statement": "s2", "kind": "observation_value",
            "evidence_quote": "q2", "reason": "r2", "confidence": 0.5, "status": "candidate",
        }
        candidate_confirmed = {
            "candidate_id": "cand-2", "statement": "s3", "kind": "observation_value",
            "evidence_quote": "q3", "reason": "r3", "confidence": 0.9, "status": "confirmed",
        }
        row = _ledger_row(
            falsification_conditions=[condition],
            falsification_candidates=[candidate_pending, candidate_confirmed],
        )
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        monkeypatch.setattr(doubt, "compute_support_lines", lambda *a, **kw: None)

        result = doubt.get_ledger_entry("claim", "target-1", current_user={"id": "u1"})

        assert len(result["falsification_conditions"]) == 1
        assert result["falsification_conditions"][0]["statement"] == "s"
        # candidate-only フィルタ（status=='candidate' のみ）+ confidence 非漏洩
        assert len(result["falsification_candidates"]) == 1
        assert result["falsification_candidates"][0]["candidate_id"] == "cand-1"
        assert "confidence" not in result["falsification_candidates"][0]
        # support_lines は None を返す実装なのでキー自体が付かない（fail-soft）
        assert "support_lines" not in result

    def test_support_lines_key_present_when_computable(self, monkeypatch):
        row = _ledger_row()
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        canned = {"level": "single", "fact_line": "f", "cut_members": [], "observation_roots": []}
        monkeypatch.setattr(doubt, "compute_support_lines", lambda *a, **kw: canned)

        result = doubt.get_ledger_entry("claim", "target-1", current_user={"id": "u1"})
        assert result["support_lines"] == canned

    def test_support_lines_exception_is_fail_soft(self, monkeypatch):
        row = _ledger_row()
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)

        def _boom(*a, **kw):
            raise RuntimeError("boom")

        monkeypatch.setattr(doubt, "compute_support_lines", _boom)
        result = doubt.get_ledger_entry("claim", "target-1", current_user={"id": "u1"})
        assert "support_lines" not in result


# ===========================================================================
# 学習者投影: GET /api/learning/courses/{course_id}/ledger/{t}/{id}
# ===========================================================================


class TestLearnerLedgerProjection:
    def test_falsification_conditions_drop_attribution_and_evidence(self, monkeypatch):
        condition = {
            "condition_id": "cond-1", "statement": "測定値がずれれば覆る",
            "kind": "observation_value", "reachability": "reachable",
            "evidence_ids": ["e1"], "evidence_quote": "quote", "recorded_by": "teacher-1",
            "reason": "r", "recorded_at": "2024-01-01", "from_candidate_id": "",
        }
        row = _ledger_row(falsification_conditions=[condition])
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        monkeypatch.setattr(doubt, "get_accessible_course_data", lambda uid, cid: {"id": cid})
        monkeypatch.setattr(doubt, "list_course_source_document_ids", lambda _course: {"doc-1"})
        monkeypatch.setattr(doubt, "compute_support_lines", lambda *a, **kw: None)

        result = doubt.get_learner_ledger_line(
            "course-1", "claim", "target-1", current_user={"id": "student-1"},
        )
        items = result["falsification_conditions"]
        assert items == [{
            "statement": "測定値がずれれば覆る",
            "kind_label": doubt.FALSIFICATION_KIND_LABELS["observation_value"],
            "reachability_label": doubt.REACHABILITY_LABELS["reachable"],
            "source_label": "教員の記帳",
        }]
        assert "support_fact_line" not in result

    def test_support_fact_line_included_when_available(self, monkeypatch):
        row = _ledger_row()
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        monkeypatch.setattr(doubt, "get_accessible_course_data", lambda uid, cid: {"id": cid})
        monkeypatch.setattr(doubt, "list_course_source_document_ids", lambda _course: {"doc-1"})
        monkeypatch.setattr(
            doubt, "compute_support_lines",
            lambda *a, **kw: {"level": "several", "fact_line": "複数の支持線", "cut_members": [], "observation_roots": []},
        )
        result = doubt.get_learner_ledger_line(
            "course-1", "claim", "target-1", current_user={"id": "student-1"},
        )
        assert result["support_fact_line"] == "複数の支持線"

    def test_target_outside_course_materials_is_404(self, monkeypatch):
        """IK-0857: 受講中のコースでも、対象の document がコースの教材に無ければ読ませない。"""
        row = _ledger_row(document_id="doc-other")
        session = _FakeSession([(_is_ledger_select, [row])])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        monkeypatch.setattr(doubt, "get_accessible_course_data", lambda uid, cid: {"id": cid})
        monkeypatch.setattr(doubt, "list_course_source_document_ids", lambda _course: {"doc-1"})
        monkeypatch.setattr(doubt, "compute_support_lines", lambda *a, **kw: None)
        with pytest.raises(HTTPException) as exc:
            doubt.get_learner_ledger_line(
                "course-1", "claim", "target-1", current_user={"id": "student-1"},
            )
        assert exc.value.status_code == 404

    def test_course_not_accessible_is_404(self, monkeypatch):
        monkeypatch.setattr(doubt, "get_accessible_course_data", lambda uid, cid: None)
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        with pytest.raises(HTTPException) as exc:
            doubt.get_learner_ledger_line(
                "course-1", "claim", "target-1", current_user={"id": "student-1"},
            )
        assert exc.value.status_code == 404


# ===========================================================================
# core/doubt/open_assumptions.py — SL-4 投影拡張（3+1キー）
# ===========================================================================


class TestCompileOpenAssumptionsFalsificationKeys:
    def _rows(self, falsification_conditions):
        return [(
            "assumption-1", "assumption", "untested", [], 0, 95.0, falsification_conditions,
        )]

    def _session(self, rows):
        def _is_main_select(sql):
            return "FROM epistemic_ledger" in sql and "falsification_conditions" in sql

        def _is_challenge_select(sql):
            return "FROM challenges c" in sql

        def _is_proposal_count(sql):
            return "FROM verification_proposals vp" in sql

        return _FakeSession([
            (_is_main_select, rows),
            (_is_challenge_select, []),
            (_is_proposal_count, [(0,)]),
        ])

    def _patch_common(self, monkeypatch):
        monkeypatch.setattr(open_assumptions, "load_percentiles", lambda *a, **kw: (10.0, 50.0, 90.0))
        monkeypatch.setattr(open_assumptions, "build_support_context", lambda *a, **kw: None)

    def test_has_falsification_condition_true_when_non_not_formulable_present(self, monkeypatch):
        self._patch_common(monkeypatch)
        conditions = [{"kind": "observation_value", "reachability": "reachable"}]
        session = self._session(self._rows(conditions))
        items = open_assumptions.compile_open_assumptions(session, "course-1", document_ids=["doc-1"])
        assert len(items) == 1
        assert items[0]["has_falsification_condition"] is True
        assert items[0]["falsification_not_formulable"] is False
        assert items[0]["reachability_summary"] == "reachable"
        assert items[0]["support_line_level"] == ""

    def test_not_formulable_only_sets_flag_without_condition(self, monkeypatch):
        self._patch_common(monkeypatch)
        conditions = [{"kind": "not_formulable", "reachability": "unassessed"}]
        session = self._session(self._rows(conditions))
        items = open_assumptions.compile_open_assumptions(session, "course-1", document_ids=["doc-1"])
        assert items[0]["has_falsification_condition"] is False
        assert items[0]["falsification_not_formulable"] is True
        assert items[0]["reachability_summary"] == ""

    def test_no_conditions_at_all(self, monkeypatch):
        self._patch_common(monkeypatch)
        session = self._session(self._rows([]))
        items = open_assumptions.compile_open_assumptions(session, "course-1", document_ids=["doc-1"])
        assert items[0]["has_falsification_condition"] is False
        assert items[0]["falsification_not_formulable"] is False
        assert items[0]["reachability_summary"] == ""

    def test_support_line_level_reflects_context_result(self, monkeypatch):
        monkeypatch.setattr(open_assumptions, "load_percentiles", lambda *a, **kw: (10.0, 50.0, 90.0))
        monkeypatch.setattr(open_assumptions, "build_support_context", lambda *a, **kw: "ctx")
        monkeypatch.setattr(
            open_assumptions, "compute_support_lines_from_context",
            lambda ctx, ttype, tid: {"level": "single", "fact_line": "f", "cut_members": [], "observation_roots": []},
        )
        session = self._session(self._rows([]))
        items = open_assumptions.compile_open_assumptions(session, "course-1", document_ids=["doc-1"])
        assert items[0]["support_line_level"] == "single"

    def test_empty_scope_issues_no_sql(self, monkeypatch):
        """IK-0852: 範囲（コースの教材）が空なら台帳を読まずに空（fail-closed）。"""
        self._patch_common(monkeypatch)
        session = self._session(self._rows([]))
        assert open_assumptions.compile_open_assumptions(session, "course-1", document_ids=[]) == []
        assert not any("FROM epistemic_ledger" in str(c[0]) for c in getattr(session, "calls", []))

    def test_scope_is_document_ids_not_course_column(self, monkeypatch):
        """IK-0852: 台帳は document 集合で絞り、行の course_id 列では絞らない。"""
        self._patch_common(monkeypatch)
        session = self._session(self._rows([]))
        open_assumptions.compile_open_assumptions(session, "course-1", document_ids=["doc-1"])
        sqls = [str(c[0]) for c in getattr(session, "calls", []) if "FROM epistemic_ledger" in str(c[0])]
        assert sqls and all("course_id = :course" not in q for q in sqls)
        assert any("document_id::text = ANY(:doc_ids)" in q for q in sqls)

    def test_reachability_summary_picks_best_value(self):
        conditions = [
            {"reachability": "unreachable"},
            {"reachability": "reachable"},
            {"reachability": "next_generation"},
        ]
        assert open_assumptions._falsification_reachability_summary(conditions) == "reachable"

    def test_reachability_summary_empty_for_no_conditions(self):
        assert open_assumptions._falsification_reachability_summary([]) == ""


# ===========================================================================
# core/discuss/opening.py — SL-1 結線（_assumption_fact_line の3分岐 + 後方互換）
# ===========================================================================


class TestAssumptionFactLineFalsificationBranches:
    def test_has_falsification_condition_appends_fact(self):
        item = {
            "scope_count_is_zero": True,
            "has_falsification_condition": True,
            "falsification_not_formulable": False,
        }
        line = opening._assumption_fact_line(item)
        assert line == (
            "どの範囲で確かめたかが記録されていません。"
            "何が起これば覆るかが記帳されている前提です。"
        )

    def test_not_formulable_appends_fact(self):
        item = {
            "verification_status": "untested",
            "has_falsification_condition": False,
            "falsification_not_formulable": True,
        }
        line = opening._assumption_fact_line(item)
        assert line == (
            "検証の記録がない前提です。反証条件を定式化できないと記帳されている前提です。"
        )

    def test_no_condition_appends_undetermined_fact(self):
        item = {
            "verification_status": "refuted",
            "has_falsification_condition": False,
            "falsification_not_formulable": False,
        }
        line = opening._assumption_fact_line(item)
        assert line == "反証の記録がある前提です。覆る条件はまだ定式化されていません。"

    def test_legacy_item_shape_without_keys_is_unaffected(self):
        """SL 結線前の item 形状（キー無し）は従来の文だけを返す（後方互換）。"""
        item = {"scope_count_is_zero": True}
        assert opening._assumption_fact_line(item) == "どの範囲で確かめたかが記録されていません。"

    def test_join_helper_adds_period_when_missing(self):
        assert opening._join_fact_sentences("base without period", "X") == "base without period。X"

    def test_join_helper_avoids_duplicate_period(self):
        assert opening._join_fact_sentences("base。", "X") == "base。X"

    def test_join_helper_with_empty_base_returns_addition_only(self):
        assert opening._join_fact_sentences("", "X") == "X"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))


# ===========================================================================
# P4-R8: 根拠の線の書き込みは「対象教材の編集権限」を要求する
#
# `_require_teacher` は「TEACHER 以上」しか保証しない。教材の編集権限を持たない
# 教員が、他人の教材の台帳へ根拠の線を記帳・訂正できてはいけない。不在と権限なしは
# 同じ 404（対象の存在を漏らさない = KT6 / doubt.py 冒頭の規律）。
# ===========================================================================


def _evidence_line_body():
    return doubt.EvidenceLineCreateRequest(
        line_kind="observation", reason="観測から支えられる", evidence_ids=["ev-1"],
    )


class TestEvidenceLineRequiresDocumentEdit:
    real_ledger_gates = True

    def test_add_is_404_when_the_target_has_no_document(self, monkeypatch):
        """対象 → document が解決できない = 権限を確かめられない → 書かない。"""
        session = _FakeSession()
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        _capture_audit(monkeypatch)

        with pytest.raises(HTTPException) as exc:
            doubt.add_evidence_line(
                "claim", "c1", _evidence_line_body(), current_user={"id": "u1"},
            )
        assert exc.value.status_code == 404
        assert session.committed == 0

    def test_add_is_404_when_the_document_is_not_editable(self, monkeypatch):
        session = _FakeSession([
            (lambda sql: "FROM theory_claims_live" in sql, [("doc-1",)]),
        ])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        monkeypatch.setattr(
            doubt, "_require_editable_document_or_404",
            lambda document_id, current_user: (_ for _ in ()).throw(
                HTTPException(status_code=404, detail="Document not found")
            ),
        )
        _capture_audit(monkeypatch)

        with pytest.raises(HTTPException) as exc:
            doubt.add_evidence_line(
                "claim", "c1", _evidence_line_body(), current_user={"id": "u1"},
            )
        assert exc.value.status_code == 404
        assert session.committed == 0
        # 台帳行の作成（_get_or_create_ledger_row）まで到達していない。
        assert not any("INSERT INTO epistemic_ledger" in sql for sql, _ in session.calls)

    def test_add_passes_when_the_document_is_editable(self, monkeypatch):
        session = _FakeSession([
            (lambda sql: "FROM theory_claims_live" in sql, [("doc-1",)]),
            (_is_ledger_select, [_ledger_row()]),
        ])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        seen: list[str] = []
        monkeypatch.setattr(
            doubt, "_require_editable_document_or_404",
            lambda document_id, current_user: seen.append(document_id),
        )
        _capture_audit(monkeypatch)

        out = doubt.add_evidence_line(
            "claim", "c1", _evidence_line_body(), current_user={"id": "u1"},
        )
        assert out["ok"] is True
        assert seen == ["doc-1"]

    def test_patch_is_gated_too(self, monkeypatch):
        session = _FakeSession([
            (lambda sql: "FROM theory_claims_live" in sql, [("doc-1",)]),
        ])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        monkeypatch.setattr(
            doubt, "_require_editable_document_or_404",
            lambda document_id, current_user: (_ for _ in ()).throw(
                HTTPException(status_code=404, detail="Document not found")
            ),
        )
        _capture_audit(monkeypatch)

        with pytest.raises(HTTPException) as exc:
            doubt.patch_evidence_line(
                "claim", "c1", "line-1",
                doubt.EvidenceLinePatchRequest(reason="別の理由"),
                current_user={"id": "u1"},
            )
        assert exc.value.status_code == 404
        assert session.committed == 0
        assert not any("UPDATE epistemic_ledger" in sql for sql, _ in session.calls)

    def test_an_invalid_body_is_422_only_after_the_edit_gate(self, monkeypatch):
        """IK-0999（第 5 波）: 権限の検査が形の検証より先。権限を通った要求だけが 422 を受ける。"""
        monkeypatch.setattr(doubt, "_require_editable_ledger_target", lambda *a, **k: "doc-a")
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        with pytest.raises(HTTPException) as exc:
            doubt.add_evidence_line(
                "claim", "c1",
                doubt.EvidenceLineCreateRequest(line_kind="bogus", reason="r"),
                current_user={"id": "u1"},
            )
        assert exc.value.status_code == 422

    def test_an_invalid_body_without_edit_rights_is_404(self, monkeypatch):
        def _deny(*a, **k):
            raise HTTPException(status_code=404, detail="not found")

        monkeypatch.setattr(doubt, "_require_editable_ledger_target", _deny)
        monkeypatch.setattr(doubt, "_pg_session", _no_session)
        with pytest.raises(HTTPException) as exc:
            doubt.add_evidence_line(
                "claim", "c1",
                doubt.EvidenceLineCreateRequest(line_kind="bogus", reason="r"),
                current_user={"id": "u1"},
            )
        assert exc.value.status_code == 404

    def test_assumption_targets_resolve_through_their_documents(self, monkeypatch):
        session = _FakeSession([
            (lambda sql: "FROM assumption_nodes" in sql, [(["doc-a", "doc-b"],)]),
            (_is_ledger_select, [_ledger_row(target_type="assumption")]),
        ])
        monkeypatch.setattr(doubt, "_pg_session", lambda: session)
        tried: list[str] = []

        def _gate(document_id, current_user):
            tried.append(document_id)
            if document_id != "doc-b":
                raise HTTPException(status_code=404, detail="Document not found")

        monkeypatch.setattr(doubt, "_require_editable_document_or_404", _gate)
        _capture_audit(monkeypatch)

        doubt.add_evidence_line(
            "assumption", "a1", _evidence_line_body(), current_user={"id": "u1"},
        )
        # 編集できる document が1つでもあれば通る（全滅なら 404）。
        assert tried == ["doc-a", "doc-b"]
