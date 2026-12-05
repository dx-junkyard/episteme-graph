"""IK-1182 / IK-1172（sim-sandbox E-0012〜E-0014）: 検証シミュレーションの画面から主張の台帳を開く行為。

``admin.simulation.open_claim_ledger`` は画面の［この主張の台帳を開く］（区画 4 の共有された実行の候補）/
［台帳を開く］（区画 3 の観測系の主張）と同じ GET を送り、前提の地図と同じ台帳の区画を観察にする。開いた台帳は
``doubt_target`` として残り、続く ``admin.doubt.*``（根拠の線の記帳など）がこの主張に対して送られる。
"""
from __future__ import annotations

import json

import httpx

from uxsim.actions.registry import REGISTRY
from uxsim.runner.actions_exec import execute
from uxsim.runner.client import EpistemeClient
from uxsim.runner.simlab_exec import claim_ledger_rows, project
from uxsim.runner.state import PersonaSession

ACTION = "admin.simulation.open_claim_ledger"
DOC = "ce667c63-6a22-4292-8c21-c85c5930496e"
RESULT_CLAIM = "9c458bf5"
OBS_CLAIM = "ea819881"
RUN = "30c2f3b2"
RESULT_LABEL = "the inferred neutron star maximum mass is M_max=2.06"


def _session() -> PersonaSession:
    s = PersonaSession(persona_id="te", role="TEACHER")
    s.scratch["sim_document_id"] = DOC
    s.scratch["sim_targets"] = [
        {"claim_id": OBS_CLAIM, "label": "χEFT self-consistency"},
        {"claim_id": RESULT_CLAIM, "label": RESULT_LABEL, "note": "論文の結果の文"},
    ]
    return s


def _client(seen: list[httpx.Request]) -> EpistemeClient:
    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        if r.url.path == f"/api/admin/simulation/runs/{RUN}":
            return httpx.Response(200, json={"run": {"id": RUN, "shared": True, "status": "succeeded",
                                                     "observation_claim_ids": [RESULT_CLAIM]}})
        if r.url.path.startswith("/api/admin/doubt/ledger/claim/") and r.method == "GET":
            cid = r.url.path.rsplit("/", 1)[1]
            return httpx.Response(200, json={
                "exists": True, "target_id": cid, "target_type": "claim", "document_id": DOC,
                "target_label": RESULT_LABEL if cid == RESULT_CLAIM else "χEFT self-consistency",
                "document_title": "NS EOS", "verification_status": "untested", "verification_scopes": [],
                "evidence_lines": [], "challenges": [], "can_edit": True,
                "simulation_candidates": [{"candidate_id": "cand-7", "run_id": RUN, "status": "candidate"}]})
        if r.url.path.endswith("/evidence-lines") and r.method == "POST":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"detail": "nf"})

    return EpistemeClient("http://sandbox.test", transport=httpx.MockTransport(handler))


def test_action_registered_against_ui_anchor_and_manual():
    a = REGISTRY[ACTION]
    assert a.affordance == "simulation.open-claim-ledger"
    assert a.api == ("GET", "/api/admin/doubt/ledger/{target_type}/{target_id}")
    assert set(a.args) == {"claim_hint"}
    assert a.manual.endswith("27-admin-simulation-bridge.md#simulation-open-claim-ledger")


def test_open_result_claim_from_targets_then_record_external_verification_on_it():
    seen: list[httpx.Request] = []
    s, client = _session(), _client(seen)
    execute(ACTION, {"claim_hint": "maximum mass"}, s, client)
    get = seen[-1]
    assert get.method == "GET" and get.url.path == f"/api/admin/doubt/ledger/claim/{RESULT_CLAIM}"
    assert get.url.params.get("document_id") == DOC  # 画面は開いている教材を添える（doubt-atlas.js ledgerPath）
    assert s.scratch["doubt_target"]["target_id"] == RESULT_CLAIM
    shown = project(ACTION, s.last_status, s.last_body)
    assert "maximum mass" in shown and RESULT_CLAIM not in shown

    # 続く admin.doubt.* はこの主張の台帳に送られる（precondition「台帳の詳細を開いている」）
    execute("admin.doubt.evidence_line_record",
            {"line_kind": "外部検証", "reason": "probe-agent で再計算した", "tool": "probe-agent",
             "run_ref": "experiment:1", "conditions": "K235", "result_summary": "人の判断: 採用"}, s, client)
    post = next(r for r in seen if r.method == "POST")
    assert post.url.path == f"/api/admin/doubt/ledger/claim/{RESULT_CLAIM}/evidence-lines"
    assert json.loads(post.content.decode("utf-8"))["line_kind"] == "external_verification"


def test_index_hint_counts_shared_run_claims_first_then_targets():
    seen: list[httpx.Request] = []
    s, client = _session(), _client(seen)
    execute("admin.simulation.review_shared_run", {"run_id": RUN}, s, client)
    rows = claim_ledger_rows(s)
    assert [r["claim_id"] for r in rows] == [RESULT_CLAIM, OBS_CLAIM]  # 重複は 1 回だけ
    execute(ACTION, {"claim_hint": "2"}, s, client)
    assert seen[-1].url.path == f"/api/admin/doubt/ledger/claim/{OBS_CLAIM}"
    # 区画 4 の候補の行に［この主張の台帳を開く］が出る
    shown_review = project("admin.simulation.review_shared_run", 200, {
        "run": {"id": RUN, "status": "succeeded"}, "_claims_checked": True,
        "_ledger_candidates": [{"claim_id": RESULT_CLAIM, "_claim_label": RESULT_LABEL, "statement": "一致"}]})
    assert "［この主張の台帳を開く］" in shown_review


def test_miss_is_a_screen_fact_without_internal_names():
    seen: list[httpx.Request] = []
    s, client = _session(), _client(seen)
    execute(ACTION, {"claim_hint": "radius of 1.4 solar mass"}, s, client)
    assert not seen
    shown = project(ACTION, s.last_status, s.last_body)
    assert "検証シミュレーションの画面に無い" in shown and "sim_claim_ledger" not in shown
    assert "doubt_target" not in s.scratch


def test_overview_projection_lists_targets_with_open_button():
    shown = project("admin.simulation.open", 200, {
        "document_title": "NS EOS", "runs": [],
        "observation_targets": [{"claim_id": RESULT_CLAIM, "label": RESULT_LABEL, "note": "論文の結果の文"}]})
    assert f"{RESULT_LABEL}（論文の結果の文） ［台帳を開く］" in shown


def test_miss_lists_rows_with_numbers_and_note_matches():
    """E-0016 run 1 手 6: ペルソナが英語のラベルを「最大質量」と日本語で指して外した。外したときは番号つきで並べ、
    行の注記（この論文の結果の文（M_max））でも当てる。"""
    seen: list[httpx.Request] = []
    s, client = _session(), _client(seen)
    execute(ACTION, {"claim_hint": "最大質量"}, s, client)
    shown = project(ACTION, s.last_status, s.last_body)
    assert not seen and "1. χEFT self-consistency" in shown and f"2. {RESULT_LABEL}（論文の結果の文）" in shown
    execute(ACTION, {"claim_hint": "結果の文"}, s, client)
    assert seen[-1].url.path == f"/api/admin/doubt/ledger/claim/{RESULT_CLAIM}"


def test_hint_without_tex_dollars_matches_label_with_dollars():
    """E-0016 run 2 手 6: 「Across N=15 …」と $ を落として写した hint を「Across $N=15$ …」に当てる。"""
    seen: list[httpx.Request] = []
    s, client = _session(), _client(seen)
    s.scratch["sim_targets"].append({"claim_id": "c-tex", "label": "Across $N=15$ independent training runs, the radius"})
    execute(ACTION, {"claim_hint": "Across N=15 independent training runs, the radius"}, s, client)
    assert seen[-1].url.path == "/api/admin/doubt/ledger/claim/c-tex"
