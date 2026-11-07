"""IK-1177（sim-sandbox E-0012 / E-0013 / E-0016）: 台帳を開いたまま Copilot に聞くと、画面と同じく
``selection.ledger_target``（種類・対象・論文の参照だけ）を送る。開いていなければ送らない。
"""
from __future__ import annotations

import json

import httpx

from uxsim.runner.actions_exec import copilot_screen_context, execute
from uxsim.runner.client import EpistemeClient
from uxsim.runner.state import PersonaSession

DOC = "ce667c63-6a22-4292-8c21-c85c5930496e"
CLAIM = "9c458bf5-16c5-4ee2-9940-3979703aa504"
Q = "この主張の台帳の外部検証は、学生にはどのような言葉で見えますか。論文の引用とは区別されますか"


def _client(seen: list[httpx.Request]) -> EpistemeClient:
    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        if r.url.path == "/api/admin/assistant/chat":
            return httpx.Response(200, json={"answer": "[学生に見える一行] …", "intent": "guidance"})
        if r.url.path.startswith("/api/admin/doubt/ledger/claim/") and r.method == "GET":
            return httpx.Response(200, json={"exists": True, "target_id": CLAIM, "target_type": "claim",
                                             "document_id": DOC, "verification_status": "untested",
                                             "verification_scopes": [], "evidence_lines": [], "challenges": [],
                                             "can_edit": True})
        return httpx.Response(404, json={"detail": "nf"})

    return EpistemeClient("http://sandbox.test", transport=httpx.MockTransport(handler))


def _chat_body(seen: list[httpx.Request]) -> dict:
    req = next(r for r in reversed(seen) if r.url.path == "/api/admin/assistant/chat")
    return json.loads(req.content.decode("utf-8"))


def test_without_open_ledger_no_selection():
    s = PersonaSession(persona_id="te", role="TEACHER")
    assert copilot_screen_context(s, "materials") == {"tab": "materials"}
    seen: list[httpx.Request] = []
    execute("admin.copilot.chat", {"message": Q, "tab": "materials"}, s, _client(seen))
    assert _chat_body(seen)["screen_context"] == {"tab": "materials"}


def test_open_claim_ledger_is_sent_as_reference_only():
    s = PersonaSession(persona_id="te", role="TEACHER")
    s.scratch["sim_document_id"] = DOC
    s.scratch["sim_targets"] = [{"claim_id": CLAIM, "label": "M_max=2.06", "note": "論文の結果の文"}]
    seen: list[httpx.Request] = []
    client = _client(seen)
    execute("admin.simulation.open_claim_ledger", {"claim_hint": "M_max"}, s, client)
    assert s.scratch["doubt_target"]["target_id"] == CLAIM
    execute("admin.copilot.chat", {"message": Q, "tab": "materials"}, s, client)
    sc = _chat_body(seen)["screen_context"]
    assert sc["tab"] == "materials"
    assert sc["selection"] == {"ledger_target": {"target_type": "claim", "target_id": CLAIM, "document_id": DOC}}
    # 参照だけ（画面の文字列・ラベルは送らない — SA1）
    assert "M_max" not in json.dumps(sc)
