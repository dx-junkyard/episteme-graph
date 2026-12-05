"""sim-sandbox E-0016（第 4 周・教員）: t-sim-open-ledger-and-record-external の契約（外部呼び出しなし）。

検証シミュレーションの画面の［この主張の台帳を開く］（IK-1182）から結果の文の台帳を開き、外部検証の線を記帳する。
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

SID = "t-sim-open-ledger-and-record-external"
CAMPAIGN = UXSIM_ROOT / "campaigns" / "astrophysics" / "c-sandbox-p01-simlab-teacher-ext.yaml"
PERSONA = "te-03-meticulous-seminar"
CLAIM = "9c458bf5-16c5-4ee2-9940-3979703aa504"
RUN = "30c2f3b2-11c3-4c65-947f-904c381f5d3b"


def _params() -> dict:
    return load_params("astrophysics", SID, PERSONA, archetype_id="teachers/meticulous_reviewer")


def _actions(sc) -> list[str]:
    return [a for s in sc.all_steps() for a in s.actions]


def test_campaign_lists_scenario_and_params_complete():
    c = load_campaign(CAMPAIGN)
    assert SID in c["scenarios"]["teacher"]
    sc = load_scenario(SID)
    p = _params()
    assert sc.missing_params(p) == []
    acts = _actions(sc)
    assert set(acts) <= set(REGISTRY)
    # 台帳はノード・前提の地図ではなく検証シミュレーションの画面から開く（IK-1182 の着地）
    assert acts.index("admin.simulation.open_claim_ledger") < acts.index("admin.doubt.evidence_line_record")
    assert not set(acts) & {"admin.doubt.studio_node_ledger", "admin.doubt.supporting_claim_ledger", "admin.doubt.tab_open"}
    assert p["shared_run_id"] == RUN and p["result_claim_hint"] == "maximum mass"
    assert p["ext_result_summary"].startswith("人の判断: 採用（K235（variant-3））")
    assert "推奨" not in p["ext_result_summary"] and "解釈" not in p["ext_result_summary"]


def test_open_then_record_goes_to_result_claim_ledger():
    """場面の手の with を描いたまま、共有 run を読む → 台帳を開く → 記帳 を流すと、記帳は結果の文の台帳に送られる。"""
    sc = load_scenario(SID)
    p = ScenarioParams(_params())
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        if r.url.path == f"/api/admin/simulation/runs/{RUN}":
            return httpx.Response(200, json={"run": {"id": RUN, "shared": True, "status": "succeeded",
                                                     "observation_claim_ids": [CLAIM]}})
        if r.url.path == f"/api/admin/doubt/ledger/claim/{CLAIM}" and r.method == "GET":
            return httpx.Response(200, json={"exists": True, "target_id": CLAIM, "target_type": "claim",
                                             "target_label": "the inferred neutron star maximum mass is 2.06",
                                             "evidence_lines": [], "can_edit": True})
        if r.method == "POST":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"detail": "nf"})

    client = EpistemeClient("http://sandbox.test", transport=httpx.MockTransport(handler))
    s = PersonaSession(persona_id="te", role="TEACHER")
    s.scratch["sim_document_id"] = _params()["sim_document_id"]
    for aid in ("admin.simulation.review_shared_run", "admin.simulation.open_claim_ledger", "admin.doubt.evidence_line_record"):
        opt = next(o for st in sc.all_steps() for o in st.options if o.action == aid)
        args, _ = p.render_args(opt.with_)
        execute(aid, args, s, client)
    post = next(r for r in seen if r.method == "POST")
    assert post.url.path == f"/api/admin/doubt/ledger/claim/{CLAIM}/evidence-lines"
    body = json.loads(post.content.decode("utf-8"))
    assert body["line_kind"] == "external_verification"
    assert body["external_ref"]["run_ref"] == "experiment:1"
