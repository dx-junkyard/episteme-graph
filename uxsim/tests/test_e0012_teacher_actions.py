"""sim-sandbox E-0012（復路・教員）で足した行為の契約（MockTransport・外部呼び出しなし）。

- ``admin.doubt.evidence_line_record``: 台帳の「根拠の線を追加」（doubt-atlas.js bindEvidenceLineForm）→
  ``POST /api/admin/doubt/ledger/{tt}/{tid}/evidence-lines``。
- ``admin.graph_review.approve_claim`` の ``claim_hint``: 検証シミュレーションの観測系の主張 / 直前に開いた主張の台帳の
  ラベルで、承認する主張を指す。
"""
from __future__ import annotations

import json

import httpx

from uxsim.actions.registry import REGISTRY
from uxsim.runner.actions_exec import _HANDLERS, execute
from uxsim.runner.client import EpistemeClient
from uxsim.runner.doubt_exec import evidence_id_list
from uxsim.runner.state import PersonaSession, project_observation

CLAIM = "0b0e4c9a-1111-4222-8333-944455556666"
LEDGER = {"target_id": CLAIM, "target_type": "claim", "target_label": "DTD には 3 つのサブ母集団がある",
          "verification_status": "untested", "verification_scopes": [], "scope_candidates": [], "challenges": [],
          "evidence_lines": [], "falsification_conditions": [], "falsification_candidates": [], "can_edit": True}


def _client(handler, seen):
    def wrap(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)
    return EpistemeClient("http://sandbox.test", transport=httpx.MockTransport(wrap))


def _body(request: httpx.Request) -> dict:
    return json.loads(request.content.decode("utf-8")) if request.content else {}


def _teacher_with_claim_ledger() -> PersonaSession:
    s = PersonaSession(persona_id="te", role="TEACHER")
    s.scratch["doubt_target"] = {"target_type": "claim", "target_id": CLAIM, "label": LEDGER["target_label"],
                                 "document_id": "doc-bbh"}
    s.scratch["doubt_ledger"] = dict(LEDGER)
    return s


def test_new_actions_registered_and_handled():
    a = REGISTRY["admin.doubt.evidence_line_record"]
    assert a.api == ("POST", "/api/admin/doubt/ledger/{target_type}/{target_id}/evidence-lines")
    assert a.affordance == "doubt-atlas.evidence-line-add" and a.manual.endswith("#evidence-line-add")
    assert "admin.doubt.evidence_line_record" in _HANDLERS
    assert "claim_hint" in REGISTRY["admin.graph_review.approve_claim"].args


def test_evidence_id_list_splits_like_the_form():
    assert evidence_id_list("a, b,,c ") == ["a", "b", "c"]
    assert evidence_id_list(["x", " ", "y"]) == ["x", "y"]
    assert evidence_id_list(None) == []


def test_evidence_line_without_ids_shows_server_422_under_the_form():
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "POST":
            return httpx.Response(422, json={"detail": "根拠（evidence_ids / claim_ids / equation_ids のいずれか）が必要です"})
        return httpx.Response(200, json=LEDGER)

    s = _teacher_with_claim_ledger()
    execute("admin.doubt.evidence_line_record", {"line_kind": "外部文献", "reason": "外部の合成テストで確かめた"},
            s, _client(handler, seen))
    post = seen[-1]
    assert post.method == "POST" and post.url.path == f"/api/admin/doubt/ledger/claim/{CLAIM}/evidence-lines"
    assert post.url.params.get("document_id") == "doc-bbh"
    assert _body(post) == {"line_kind": "external_reference", "reason": "外部の合成テストで確かめた",
                           "evidence_ids": [], "claim_ids": [], "equation_ids": []}
    obs = project_observation("admin.doubt.evidence_line_record", s.last_status, s.last_body)
    assert "フォームの下に表示: 根拠（evidence_ids / claim_ids / equation_ids のいずれか）が必要です" in obs


def test_evidence_line_self_token_copies_target_id_and_notes_it_then_rereads_ledger():
    seen: list[httpx.Request] = []
    line = {"line_id": "l1", "line_kind": "external_reference", "line_kind_label": "外部文献", "reason": "外部の確認",
            "claim_ids": [CLAIM], "evidence_ids": [], "equation_ids": []}

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "POST":
            return httpx.Response(200, json={"ok": True, "evidence_line": line})
        return httpx.Response(200, json={**LEDGER, "evidence_lines": [line]})

    s = _teacher_with_claim_ledger()
    execute("admin.doubt.evidence_line_record",
            {"line_kind": "外部文献", "reason": "外部の確認", "claim_ids": ["この主張"]}, s, _client(handler, seen))
    assert [r.method for r in seen] == ["POST", "GET"]
    assert _body(seen[0])["claim_ids"] == [CLAIM]
    assert any("開いている台帳の対象の ID を写したもの" in n for n in s.scratch.get("observation_notes") or [])
    assert s.scratch["doubt_written"][-1]["what"] == "evidence_line"
    obs = project_observation("admin.doubt.evidence_line_record", s.last_status, s.last_body)
    assert "外部文献 — 外部の確認" in obs and "出所: 教員の記帳" in obs


def test_evidence_line_on_read_only_ledger_is_stopped_by_the_screen():
    seen: list[httpx.Request] = []
    s = _teacher_with_claim_ledger()
    s.scratch["doubt_ledger"]["can_edit"] = False
    execute("admin.doubt.evidence_line_record", {"line_kind": "外部文献", "reason": "r", "claim_ids": "x"},
            s, _client(lambda r: httpx.Response(200, json=LEDGER), seen))
    assert seen == []


def test_approve_claim_by_hint_uses_simulation_observation_target():
    seen: list[httpx.Request] = []
    s = PersonaSession(persona_id="te", role="TEACHER")
    s.remember("claims", "other-claim")
    s.scratch["sim_targets"] = [{"claim_id": "clm-mmax", "label": "The maximum mass is 2.062 solar masses."},
                                {"claim_id": "clm-cs", "label": "speed of sound"}]
    client = _client(lambda r: httpx.Response(200, json={"id": "clm-mmax", "review_status": "teacher_approved"}), seen)
    execute("admin.graph_review.approve_claim", {"claim_hint": "Maximum Mass"}, s, client)
    assert seen[-1].method == "POST" and seen[-1].url.path == "/api/admin/claims/clm-mmax/review"
    assert _body(seen[-1]) == {"review_status": "teacher_approved"}


def test_approve_claim_by_hint_falls_back_to_open_claim_ledger_and_misses_cleanly():
    seen: list[httpx.Request] = []
    s = _teacher_with_claim_ledger()
    client = _client(lambda r: httpx.Response(200, json={}), seen)
    execute("admin.graph_review.approve_claim", {"claim_hint": "サブ母集団"}, s, client)
    assert seen[-1].url.path == f"/api/admin/claims/{CLAIM}/review"
    n = len(seen)
    traces = execute("admin.graph_review.approve_claim", {"claim_hint": "存在しない主張"}, s, client)
    assert len(seen) == n and traces[-1].error == "precondition:claim_hint"


def test_evidence_line_external_verification_sends_external_ref_and_renders_it():
    """第 3 周: 外部検証（コーパスの外で道具を実行した結果）。欄を写して external_ref を送り、
    読み直した台帳では「道具 · 実行の参照」+ 条件 + 結果で外部文献と見分けて描く。"""
    a = REGISTRY["admin.doubt.evidence_line_record"]
    for arg in ("tool", "run_ref", "url", "conditions", "result_summary", "executed_at"):
        assert a.args[arg] == "str?", arg
    assert "外部検証" in a.note
    seen: list[httpx.Request] = []
    ref = {"tool": "probe-agent", "run_ref": "experiment:2", "url": "https://probe.example.test/e/2",
           "conditions": "TOV・SLy", "result_summary": "最大質量 2.05", "executed_at": ""}
    line = {"line_id": "l1", "line_kind": "external_verification", "line_kind_label": "外部検証", "reason": "外部で再計算",
            "claim_ids": [], "evidence_ids": [], "equation_ids": [], "external_ref": ref}

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "POST":
            return httpx.Response(200, json={"ok": True, "evidence_line": line})
        return httpx.Response(200, json={**LEDGER, "evidence_lines": [line]})

    s = _teacher_with_claim_ledger()
    execute("admin.doubt.evidence_line_record",
            {"line_kind": "外部検証", "reason": "外部で再計算", "tool": " probe-agent ", "run_ref": "experiment:2",
             "url": "https://probe.example.test/e/2", "conditions": "TOV・SLy", "result_summary": "最大質量 2.05"},
            s, _client(handler, seen))
    body = _body(seen[0])
    assert body["line_kind"] == "external_verification"
    assert body["external_ref"] == ref
    obs = project_observation("admin.doubt.evidence_line_record", s.last_status, s.last_body)
    assert "外部検証 — 外部で再計算" in obs
    assert "probe-agent · experiment:2（リンク: https://probe.example.test/e/2）" in obs
    assert "条件: TOV・SLy" in obs and "結果: 最大質量 2.05" in obs


def test_evidence_line_other_kinds_send_no_external_ref():
    seen: list[httpx.Request] = []
    s = _teacher_with_claim_ledger()
    execute("admin.doubt.evidence_line_record",
            {"line_kind": "外部文献", "reason": "r", "claim_ids": "x", "tool": "numpy"},
            s, _client(lambda r: httpx.Response(200, json=LEDGER), seen))
    assert "external_ref" not in _body(seen[0])
