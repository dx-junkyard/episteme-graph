"""sim-sandbox E-0018（第 6 周・学生・修正前）: s-read-verification-record-line の契約（外部呼び出しなし）。

要旨を引く問い → 出典タブで検証の記録の一行を読む → その一行を引いて「検証されたと言ってよいか」を尋ねる。
"""
from __future__ import annotations

from uxsim.actions.registry import REGISTRY
from uxsim.config import UXSIM_ROOT
from uxsim.runner.api import load_campaign
from uxsim.runner.scenario import load_params, load_scenario

SID = "s-read-verification-record-line"
CAMPAIGN = UXSIM_ROOT / "campaigns" / "astrophysics" / "c-sandbox-p01-ledger-reading.yaml"
PERSONA = "st-11-m1-neutron-first-sim"


def _params() -> dict:
    return load_params("astrophysics", SID, PERSONA)


def _actions(sc) -> list[str]:
    return [a for s in sc.all_steps() for a in s.actions]


def test_campaign_lists_scenario_and_params_complete():
    c = load_campaign(CAMPAIGN)
    assert SID in c["scenarios"]["student"]
    assert PERSONA in c["personas"]["students"]
    assert c["course_id"] == "1bad7d9f"
    sc = load_scenario(SID)
    p = _params()
    assert sc.missing_params(p) == []
    assert set(_actions(sc)) <= set(REGISTRY)


def test_order_ask_then_sources_then_record_question():
    sc = load_scenario(SID)
    acts = _actions(sc)
    first_ask = acts.index("learning.chat.ask")
    tab = acts.index("learning.ledger.sources_tab")
    assert acts.index("learning.topic.open") < first_ask < tab
    # 出典カードを読んだあとに、一行を引いた問いを送る
    assert "learning.chat.ask" in acts[tab + 1:]
    p = _params()
    assert p["topic_id"] == "t11"
    assert "相対差 0.45%" in p["record_question"] and "検証されたと言っていいですか" in p["record_question"]
    assert "最大質量" in p["questions"][0]


def test_sources_tab_shows_evidence_line_after_fact_line():
    """IK-1184: 出典カードは事実の一行の次に、対象を添えた根拠の線の一行を描く（app.js annotateOneSourceCardLedger と同じ）。"""
    import httpx

    from uxsim.runner.actions_exec import execute
    from uxsim.runner.client import EpistemeClient
    from uxsim.runner.state import PersonaSession

    claim = "9c458bf5-16c5-4ee2-9940-3979703aa504"
    chunk = "3082e215-5dd5-4f59-b63e-e24a61ac78fb"
    fact = "この内容には検証の記録があります（M_max の出力を記載値と比べ、相対差 0.45%。）。"
    ev = "根拠の線が記録されています（種類: 外部検証）。"

    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path.endswith(f"/source-chunk/{chunk}"):
            return httpx.Response(200, json={"formulas": []})
        if r.url.path.endswith(f"/chunks/{chunk}/claim-refs"):
            return httpx.Response(200, json={"claims": [{"id": claim, "label": "max mass"}]})
        if r.url.path.endswith(f"/ledger/claim/{claim}"):
            return httpx.Response(200, json={"exists": True, "target_label": "maximum mass", "fact_line": fact,
                                             "scopes": [], "evidence_lines_fact": ev})
        return httpx.Response(404, json={})

    client = EpistemeClient("http://sandbox.test", transport=httpx.MockTransport(handler))
    s = PersonaSession(persona_id="st", role="STUDENT")
    s.course_id = "1bad7d9f"
    s.scratch["last_sources"] = {"9": chunk}
    execute("learning.ledger.sources_tab", {}, s, client)
    lines = s.scratch["ledger_lines_shown"]
    i = lines.index(f"  主張 maximum mass — {fact}")
    assert lines[i + 1] == f"  主張 maximum mass — {ev}"
