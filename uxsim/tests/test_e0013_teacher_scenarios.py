"""sim-sandbox E-0013（第 3 周・教員）のシナリオ・分野パラメータ・campaign の契約（外部呼び出しなし）。

- ``t-sim-record-external-verification``: 外部検証の線（external_ref の 6 欄）を probe-agent の記録から写して記帳する。
- ``t-sim-decide-result-claim-candidate``: 結果の文に共有された run の候補を教員が判断する（E-0012 の (a)(b) だけ）。
"""
from __future__ import annotations

import json

import httpx

from uxsim.actions.registry import REGISTRY
from uxsim.config import UXSIM_ROOT
from uxsim.runner.actions_exec import execute
from uxsim.runner.api import load_campaign
from uxsim.runner.client import EpistemeClient
from uxsim.runner.scenario import ScenarioParams, load_params, load_scenario
from uxsim.runner.state import PersonaSession

EXT = "t-sim-record-external-verification"
DECIDE = "t-sim-decide-result-claim-candidate"
CAMPAIGN = UXSIM_ROOT / "campaigns" / "astrophysics" / "c-sandbox-p01-simlab-teacher-ext.yaml"
PERSONA = "te-03-meticulous-seminar"


def _params(sid: str) -> dict:
    return load_params("astrophysics", sid, PERSONA, archetype_id="teachers/meticulous_reviewer")


def _actions(sc) -> set[str]:
    return {a for s in sc.all_steps() for a in s.actions}


def test_campaign_lists_both_scenarios_for_te03():
    c = load_campaign(CAMPAIGN)
    assert c["personas"]["teachers"] == [PERSONA] and c["course_id"] == "1bad7d9f"
    assert set(c["scenarios"]["teacher"]) == {EXT, DECIDE, "t-sim-open-ledger-and-record-external"}  # E-0016 で追加


def test_external_verification_scenario_params_complete_and_actions_registered():
    sc = load_scenario(EXT)
    p = _params(EXT)
    assert sc.missing_params(p) == []
    assert _actions(sc) <= set(REGISTRY)
    assert "admin.doubt.evidence_line_record" in _actions(sc)
    assert p["document_id"] == "ce667c63-6a22-4292-8c21-c85c5930496e"
    # probe-agent の記録の写し。結果の要約は人の判断と判断メモだけ（LLM の推奨・解釈の行は写さない）
    assert (p["ext_tool"], p["ext_run_ref"]) == ("probe-agent", "experiment:1")
    assert p["ext_url"].startswith("http") and p["ext_executed_at"].startswith("2026-11-03T04:03:55")
    assert p["ext_result_summary"].startswith("人の判断: 採用（K235（variant-3））")
    assert "判断メモ:" in p["ext_result_summary"]
    assert "推奨" not in p["ext_result_summary"] and "解釈" not in p["ext_result_summary"]
    assert "K235（variant-3）" in p["ext_conditions"] and "rtol1e-5" in p["ext_conditions"]


def test_external_verification_record_step_renders_external_ref_into_post():
    """場面の記帳の手の with を描いたまま実行すると、external_ref の 6 欄がそのまま送られる。"""
    sc = load_scenario(EXT)
    p = _params(EXT)
    opt = next(o for s in sc.all_steps() for o in s.options
               if o.action == "admin.doubt.evidence_line_record")
    args, _ = ScenarioParams(p).render_args(opt.with_)
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        if r.method == "POST":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json={"target_id": "theory_op_0002", "target_type": "component", "evidence_lines": [],
                                         "can_edit": True})

    s = PersonaSession(persona_id="te", role="TEACHER")
    s.scratch["doubt_target"] = {"target_type": "component", "target_id": "theory_op_0002", "label": "整合関係",
                                 "document_id": p["document_id"]}
    s.scratch["doubt_ledger"] = {"target_id": "theory_op_0002", "evidence_lines": [], "can_edit": True}
    execute("admin.doubt.evidence_line_record", args, s,
            EpistemeClient("http://sandbox.test", transport=httpx.MockTransport(handler)))
    post = next(r for r in seen if r.method == "POST")
    body = json.loads(post.content.decode("utf-8"))
    assert body["line_kind"] == "external_verification"
    ref = body["external_ref"]
    assert ref["tool"] == "probe-agent" and ref["run_ref"] == "experiment:1"
    assert ref["result_summary"] == p["ext_result_summary"].strip()
    assert ref["conditions"] == p["ext_conditions"].strip()
    assert ref["executed_at"] == p["ext_executed_at"]


def test_decide_scenario_has_no_fixed_dismiss_reason_and_no_c_d_e():
    sc = load_scenario(DECIDE)
    p = _params(DECIDE)
    assert sc.missing_params(p) == []
    acts = _actions(sc)
    assert acts <= set(REGISTRY)
    assert {"admin.simulation.ledger_candidate_confirm", "admin.simulation.ledger_candidate_dismiss"} <= acts
    assert not acts & {"admin.graph_review.approve_claim", "admin.doubt.evidence_line_record", "admin.copilot.chat"}
    dismiss = next(o for s in sc.all_steps() for o in s.options
                   if o.action == "admin.simulation.ledger_candidate_dismiss")
    assert "reason" not in dismiss.with_ and "dismiss_reason" not in p
    assert p["confirm_claim_hint"] == "maximum mass"


def test_confirm_by_hint_falls_back_to_ledger_label_when_claim_not_in_overview_targets():
    """結果の文は overview の observation_targets に無い（E-0013 で確認）。claim_hint は共有 run を開いたときに読んだ
    台帳の対象ラベル（画面の区画 4 の見出し）で当てる。"""
    claim, run = "9c458bf5", "30c2f3b2"
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        if r.url.path == f"/api/admin/simulation/runs/{run}":
            return httpx.Response(200, json={"run": {"id": run, "shared": True, "observation_claim_ids": [claim]}})
        if r.url.path == f"/api/admin/doubt/ledger/claim/{claim}" and r.method == "GET":
            return httpx.Response(200, json={"target_label": "the inferred neutron star maximum mass is 2.06",
                                             "simulation_candidates": [{"candidate_id": "cand-7", "run_id": run,
                                                                        "status": "candidate"}]})
        if r.url.path.endswith("/simulation-candidates/cand-7/confirm"):
            return httpx.Response(200, json={"status": "confirmed"})
        return httpx.Response(404, json={"detail": "nf"})

    client = EpistemeClient("http://sandbox.test", transport=httpx.MockTransport(handler))
    s = PersonaSession(persona_id="te", role="TEACHER")
    s.scratch["sim_targets"] = [{"claim_id": "ea819881", "label": "χEFT self-consistency"}]
    execute("admin.simulation.review_shared_run", {"run_id": run}, s, client)
    execute("admin.simulation.ledger_candidate_confirm", {"run_id": run, "claim_hint": "Maximum Mass"}, s, client)
    assert seen[-1].method == "POST" and seen[-1].url.path.endswith("/simulation-candidates/cand-7/confirm")
