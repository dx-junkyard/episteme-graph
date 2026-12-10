"""知識の空間 — 対話の拡張（読み分け・操作・壁打ち・読み上げ用の文。``knowledge_space_voice_design.md`` §4〜§6.1）。

1 往復の呼び出しは偽の関数を注入する（実際の LLM を呼ばない）。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_spec = importlib.util.spec_from_file_location(
    "_knowledge_space_core_fixtures_talk_voice", Path(__file__).with_name("test_knowledge_space_core.py")
)
fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixtures)

from core.knowledge_space import actions, builder, schema, talk  # noqa: E402
from core.label_vocab import AI_READING_LABEL  # noqa: E402

P1 = schema.paper_ref(fixtures.D1)
P2 = schema.paper_ref(fixtures.D2)
NEW_KEYS = {"turn_kind", "turn_kind_label", "action", "mirror"}
OLD_KEYS = {"reply", "stance_label", "destinations", "move_to", "degraded"}


@pytest.fixture()
def index():
    return builder.build_index(fixtures._material())


def _turn(output, *, record=None, spoken=None, degraded=False):
    def turn(**kwargs):
        if record is not None:
            record.append(kwargs)
        if degraded:
            return SimpleNamespace(reply=kwargs["degraded_reply"], parsed=None, degraded=True, spoken=None)
        return SimpleNamespace(reply=output.get("reply", ""), parsed=output, degraded=False, spoken=spoken)

    return turn


def _actions(index, center=P1, trail=(), view=None):
    return actions.build_action_candidates(index, center, builder.build_neighborhood(index, center),
                                           trail=trail, view=view)


def _handle(cands, op):
    return next(c["handle"] for c in cands if c["op"] == op)


# ---------------------------------------------------------------------------
# 既存の形は変えない
# ---------------------------------------------------------------------------


def test_default_request_keeps_existing_keys_and_adds_guide(index):
    out = {"reply": "K1 が近いです。", "move_to": "K1", "destinations": [{"handle": "K1", "reason": "近い"}]}
    result = talk.run_talk(index, P1, "近似", prior_messages=[], turn=_turn(out))
    assert set(result) == OLD_KEYS | NEW_KEYS
    assert result["turn_kind"] == "guide" and result["turn_kind_label"] == ""
    assert result["action"] is None and result["mirror"] is None
    assert result["move_to"] is not None and result["stance_label"] == AI_READING_LABEL
    assert "spoken" not in result


def test_prompt_has_action_section_separate_from_destinations(index):
    record: list = []
    talk.run_talk(index, P1, "近似", prior_messages=[], trail=[P2, P1], turn=_turn({"reply": "x"}, record=record))
    grounding = record[0]["grounding_text"]
    dest_at = grounding.index("[行き先の候補")
    act_at = grounding.index("[画面の操作の候補")
    assert dest_at < act_at
    assert "A1 | " in grounding and "paper:" not in grounding
    assert "確かめを受けてから" in grounding  # 会話が消える操作の印
    assert record[0]["spoken"] is False and record[0]["spoken_contract"] == talk.SPOKEN_CONTRACT
    header = record[0]["header"]
    for word in ("turn_kind", "operate", "guide", "think", "〔鏡〕", "一般的には", "問いを 1 つだけ"):
        assert word in header


# ---------------------------------------------------------------------------
# 操作の検証（KV2・KV4）
# ---------------------------------------------------------------------------


def test_operate_returns_validated_action_without_handle(index):
    cands = _actions(index, trail=[P2, P1])
    handle = _handle(cands, schema.OP_COMPARE)
    out = {"reply": f"{handle} を実行します。", "turn_kind": "operate", "action": handle, "move_to": None}
    result = talk.run_talk(index, P1, "さっきの論文と比べて", prior_messages=[], trail=[P2, P1], turn=_turn(out))
    assert result["turn_kind"] == "operate" and result["turn_kind_label"] == "操作"
    action = result["action"]
    assert set(action) == {"op", "label", "target", "needs_confirm", "confirm_text"}
    assert action["op"] == schema.OP_COMPARE and action["target"] == P2 and action["needs_confirm"] is True
    # 確かめてから実行する操作は、返事 = 確かめの文（持ち手は出ない）。
    assert handle not in result["reply"] and result["reply"] == action["confirm_text"]
    assert result["move_to"] is None


def test_unknown_action_handle_falls_back_to_guide(index):
    for bad in ("A99", "K1", "close", None):
        out = {"reply": "どうぞ。", "turn_kind": "operate", "action": bad}
        result = talk.run_talk(index, P1, "閉じて", prior_messages=[], turn=_turn(out))
        assert result["action"] is None and result["turn_kind"] == "guide"


def test_move_to_and_action_are_exclusive(index):
    cands = _actions(index)
    out = {"reply": "移ります。", "turn_kind": "operate", "action": _handle(cands, schema.OP_CLOSE),
           "move_to": "K1", "destinations": [{"handle": "K1", "reason": "r"}]}
    result = talk.run_talk(index, P1, "近似", prior_messages=[], turn=_turn(out))
    assert result["move_to"] is not None and result["action"] is None
    assert result["turn_kind"] == "guide"


def test_guide_with_valid_action_is_shown_as_operate(index):
    cands = _actions(index)
    out = {"reply": "開きます。", "turn_kind": "guide", "action": _handle(cands, schema.OP_OPEN_TARGET)}
    result = talk.run_talk(index, P1, "グラフレビューを開いて", prior_messages=[], turn=_turn(out))
    assert result["turn_kind"] == "operate" and result["action"]["op"] == schema.OP_OPEN_TARGET


def test_turn_kind_out_of_vocabulary_is_guide(index):
    for value in ("", None, "explore", 3, "THINKING", ["think"]):
        out = {"reply": "どうぞ。", "turn_kind": value}
        result = talk.run_talk(index, P1, "近似", prior_messages=[], turn=_turn(out))
        assert result["turn_kind"] == "guide"
    out = {"reply": "どうぞ。", "turn_kind": " Think "}
    assert talk.run_talk(index, P1, "近似", prior_messages=[], turn=_turn(out))["turn_kind"] == "think"


def test_think_never_moves_the_screen(index):
    cands = _actions(index)
    out = {"reply": "考えを受け取りました。どう思いますか。", "turn_kind": "think",
           "move_to": "K1", "action": _handle(cands, schema.OP_CLOSE),
           "destinations": [{"handle": "K1", "reason": "関わる"}]}
    result = talk.run_talk(index, P1, "相殺項に押し込めば済むと思う", prior_messages=[], turn=_turn(out))
    assert result["turn_kind"] == "think" and result["turn_kind_label"] == "壁打ち"
    assert result["move_to"] is None and result["action"] is None
    assert len(result["destinations"]) == 1  # 関わる場所は候補として出すだけ


# ---------------------------------------------------------------------------
# 鏡（壁打ちの言い直し）
# ---------------------------------------------------------------------------


def test_think_mirror_with_verbatim_quote(index):
    message = "紫外の寄与は相殺項に押し込めば済むと思っているんだけど"
    out = {"reply": "〔鏡〕「相殺項に押し込めば済む」という考えですね。〔/鏡〕関わる材料はありません。前提は何ですか。",
           "turn_kind": "think"}
    result = talk.run_talk(index, P1, message, prior_messages=[], turn=_turn(out))
    assert result["mirror"] == {"text": "「相殺項に押し込めば済む」という考えですね。"}
    assert "〔鏡〕" not in result["reply"] and "相殺項に押し込めば済む" not in result["reply"]
    assert result["reply"].endswith("前提は何ですか。")


def test_think_mirror_rejected_when_quote_is_not_verbatim(index):
    out = {"reply": "〔鏡〕「全部消える」という考えですね。〔/鏡〕前提は何ですか。", "turn_kind": "think"}
    result = talk.run_talk(index, P1, "紫外の寄与は相殺項に押し込めば済む", prior_messages=[], turn=_turn(out))
    assert result["mirror"] is None
    assert "〔鏡〕" not in result["reply"] and "全部消える" in result["reply"]


def test_mirror_markers_are_stripped_outside_think(index):
    out = {"reply": "〔鏡〕「近似」〔/鏡〕を見てください。", "turn_kind": "guide"}
    result = talk.run_talk(index, P1, "近似", prior_messages=[], turn=_turn(out))
    assert result["mirror"] is None and "〔" not in result["reply"]


# ---------------------------------------------------------------------------
# 読み上げ用の文（spoken）
# ---------------------------------------------------------------------------


def test_spoken_only_when_requested(index):
    record: list = []
    out = {"reply": "K1 を見てください。", "destinations": [{"handle": "K1", "reason": "r"}]}
    result = talk.run_talk(index, P1, "近似", prior_messages=[], response_mode="spoken",
                           turn=_turn(out, record=record, spoken="K1 が近いです。"))
    assert record[0]["spoken"] is True
    spoken = result["spoken"]
    assert "K1" not in spoken and spoken.endswith(schema.SPOKEN_DESTINATIONS_NOTE)
    text_result = talk.run_talk(index, P1, "近似", prior_messages=[], turn=_turn(out, spoken="x"))
    assert "spoken" not in text_result


def test_spoken_falls_back_to_reply_and_drops_mirror_markers(index):
    out = {"reply": "どうぞ。", "turn_kind": "guide"}
    result = talk.run_talk(index, P1, "近似", prior_messages=[], response_mode="spoken",
                           turn=_turn(out, spoken="  "))
    assert result["spoken"] == "どうぞ。"
    out = {"reply": "前提は何ですか。", "turn_kind": "think"}
    result = talk.run_talk(index, P1, "近似で済む", prior_messages=[], response_mode="spoken",
                           turn=_turn(out, spoken="〔鏡〕「近似で済む」〔/鏡〕前提は何ですか。"))
    assert "〔" not in result["spoken"]


def test_spoken_does_not_duplicate_destinations_note(index):
    out = {"reply": "K1 です。", "destinations": [{"handle": "K1", "reason": "r"}]}
    result = talk.run_talk(index, P1, "近似", prior_messages=[], response_mode="spoken",
                           turn=_turn(out, spoken="近いです。行き先を画面に出しました。"))
    assert result["spoken"].count("行き先を画面に出しました") == 1


def test_degraded_is_guide_with_fixed_spoken(index):
    result = talk.run_talk(index, P1, "近似", prior_messages=[], response_mode="spoken",
                           turn=_turn({}, degraded=True))
    assert result["degraded"] is True and result["turn_kind"] == "guide"
    assert result["action"] is None and result["mirror"] is None
    assert result["spoken"] == result["reply"] == talk.DEGRADED_REPLY
    plain = talk.run_talk(index, P1, "近似", prior_messages=[], turn=_turn({}, degraded=True))
    assert "spoken" not in plain and plain["turn_kind"] == "guide"


def test_exception_is_degraded_with_spoken(index):
    def boom(**_kw):
        raise RuntimeError("down")

    result = talk.run_talk(index, P1, "zzzz", prior_messages=[], turn=boom, response_mode="spoken")
    assert result["degraded"] is True and result["spoken"] == talk.DEGRADED_REPLY_NO_MATCH


# ---------------------------------------------------------------------------
# API（実 app + TestClient。LLM は偽の関数）
# ---------------------------------------------------------------------------

try:
    from fastapi.testclient import TestClient
    _HAS_FASTAPI = True
except ImportError:  # pragma: no cover
    _HAS_FASTAPI = False

TALK = "/api/admin/knowledge-space/talk"
RESEARCHER = {"id": "r1", "role": "RESEARCHER"}


@pytest.fixture
def api(monkeypatch):
    if not _HAS_FASTAPI:  # pragma: no cover
        pytest.skip("FastAPI not installed")
    from api.main import app
    from core import llm_policy
    from core.llm_worker.cost_gate import CostGate
    from dependencies import _get_current_user
    import routes.knowledge_space as ks

    calls: list[dict] = []
    state = {"output": {"reply": "どうぞ。"}, "fail": False}

    def fake_llm(messages, output_model, *, images=None, model=None):
        calls.append({"messages": messages, "output_model": output_model})
        if state["fail"]:
            raise RuntimeError("down")
        data = dict(state["output"])
        if "spoken" not in output_model.model_fields:
            data.pop("spoken", None)
        return output_model(**data)

    monkeypatch.setattr(ks, "list_research_visible_document_ids", lambda _u: {fixtures.D1, fixtures.D2})
    monkeypatch.setattr(ks, "load_index", lambda allowed: builder.build_index(
        fixtures._material(visible=tuple(sorted(allowed)))))
    monkeypatch.setattr(ks, "generate_conversation_turn", fake_llm)
    monkeypatch.setattr(ks, "_talk_gate", CostGate())
    monkeypatch.setattr(ks, "get_settings", lambda: SimpleNamespace(knowledge_space_talk_max_calls_per_day=60))
    monkeypatch.setattr(llm_policy, "resolve_scene_model", lambda feature: SimpleNamespace(model="fake"))
    app.dependency_overrides[_get_current_user] = lambda: RESEARCHER
    try:
        yield {"client": TestClient(app), "calls": calls, "state": state}
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


def _body(**extra):
    body = {"node": P1, "message": "近似を探したい", "history": []}
    body.update(extra)
    return body


def test_api_invalid_response_mode_is_422_and_not_counted(api):
    r = api["client"].post(TALK, json=_body(response_mode="voice"))
    assert r.status_code == 422 and not any(ch.isdigit() for ch in r.json()["detail"])
    assert api["calls"] == []


def test_api_text_mode_uses_plain_schema_and_no_spoken(api):
    r = api["client"].post(TALK, json=_body())
    assert r.status_code == 200, r.text
    body = r.json()
    assert "spoken" not in body and body["turn_kind"] == "guide"
    assert len(api["calls"]) == 1
    assert "spoken" not in api["calls"][0]["output_model"].model_fields
    assert talk.SPOKEN_CONTRACT not in api["calls"][0]["messages"][-1]["content"]


def test_api_spoken_mode_is_one_call_with_spoken(api):
    api["state"]["output"] = {"reply": "どうぞ。", "spoken": "どうぞ、と読みます。"}
    r = api["client"].post(TALK, json=_body(response_mode="spoken"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["spoken"] == "どうぞ、と読みます。"
    assert len(api["calls"]) == 1
    assert "spoken" in api["calls"][0]["output_model"].model_fields
    assert talk.SPOKEN_CONTRACT in api["calls"][0]["messages"][-1]["content"]


def test_api_spoken_degraded_returns_fixed_text(api):
    api["state"]["fail"] = True
    r = api["client"].post(TALK, json=_body(response_mode="spoken"))
    assert r.status_code == 200
    body = r.json()
    assert body["degraded"] is True and body["spoken"] == body["reply"]
    assert body["turn_kind"] == "guide" and body["action"] is None


def test_api_view_focus_group_reaches_action_candidates(api, monkeypatch):
    seen: list = []
    real = actions.build_action_candidates

    def spy(index, center_ref, dto, *, trail=(), view=None):
        seen.append(view)
        return real(index, center_ref, dto, trail=trail, view=view)

    monkeypatch.setattr(actions, "build_action_candidates", spy)
    long_key = "k" * 1000
    r = api["client"].post(TALK, json=_body(view={"focus_group": long_key, "other": "x"}))
    assert r.status_code == 200
    assert seen[-1] == {"focus_group": "k" * 400}
    r = api["client"].post(TALK, json=_body(view={"focus_group": 5}))
    assert r.status_code == 200 and seen[-1] == {}


def test_api_operate_returns_action(api):
    idx = builder.build_index(fixtures._material(visible=(fixtures.D1, fixtures.D2)))
    cands = _actions(idx)
    api["state"]["output"] = {"reply": "閉じます。", "turn_kind": "operate",
                              "action": _handle(cands, schema.OP_CLOSE)}
    r = api["client"].post(TALK, json=_body(message="閉じて"))
    body = r.json()
    assert body["turn_kind"] == "operate" and body["turn_kind_label"] == "操作"
    assert body["action"]["op"] == schema.OP_CLOSE and body["action"]["needs_confirm"] is True
    assert body["action"]["confirm_text"]


class TestReadAsGuide:
    """読み違いの訂正（``read_as="guide"`` — 設計書 §5.1）。"""

    def test_forces_guide_and_drops_action(self, index):
        cands = _actions(index)
        record = []
        out = talk.run_talk(
            index, P1, "閉じて", prior_messages=[],
            turn=_turn({"reply": "はい。", "turn_kind": "operate", "action": _handle(cands, "close")}, record=record),
            read_as="guide",
        )
        assert out["turn_kind"] == schema.TURN_GUIDE
        assert out["turn_kind_label"] == ""
        assert out["action"] is None
        assert talk.READ_AS_GUIDE_NOTE in record[0]["header"]
        # 操作の候補を材料に入れない（選べない）。
        assert "A1" not in record[0]["grounding_text"]

    def test_think_output_is_read_as_guide(self, index):
        out = talk.run_talk(
            index, P1, "相殺項に押し込めば済むと思う", prior_messages=[],
            turn=_turn({"reply": "関わる場所を挙げます。", "turn_kind": "think"}),
            read_as="guide",
        )
        assert out["turn_kind"] == schema.TURN_GUIDE
        assert out["mirror"] is None

    def test_default_header_has_no_note(self, index):
        record = []
        talk.run_talk(index, P1, "どこへ行けばよい", prior_messages=[],
                      turn=_turn({"reply": "はい。"}, record=record))
        assert talk.READ_AS_GUIDE_NOTE not in record[0]["header"]


def test_confirm_action_reply_and_spoken_are_the_confirm_text(index):
    """確かめてから実行する操作は、言い切りではなく確かめの文を返す（KV3）。"""
    cands = _actions(index)
    out = talk.run_talk(
        index, P1, "閉じて", prior_messages=[],
        turn=_turn({"reply": "知識の空間を閉じます。", "turn_kind": "operate",
                    "action": _handle(cands, "close")}, spoken="閉じます。"),
        response_mode="spoken",
    )
    assert out["action"]["needs_confirm"] is True
    assert out["reply"] == out["action"]["confirm_text"]
    assert out["spoken"] == out["action"]["confirm_text"]
