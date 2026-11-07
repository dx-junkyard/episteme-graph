"""sim-sandbox E-0019（第 7 周・学生・IK-1189 の修正前）: s-value-two-turns-back の契約（外部呼び出しなし）。

最大質量と区間（出典 5）→ 第 3 段階の基準（出典 30）→ 両方の値の場所を尋ねる → 自由な追問 1 手。
"""
from __future__ import annotations

from uxsim.actions.registry import REGISTRY
from uxsim.config import UXSIM_ROOT
from uxsim.runner.api import load_campaign
from uxsim.runner.scenario import load_params, load_scenario

SID = "s-value-two-turns-back"
CAMPAIGN = UXSIM_ROOT / "campaigns" / "astrophysics" / "c-sandbox-p01-ledger-reading.yaml"
PERSONA = "st-11-m1-neutron-first-sim"


def _params() -> dict:
    return load_params("astrophysics", SID, PERSONA)


def _actions(sc) -> list[str]:
    return [a for s in sc.all_steps() for a in s.actions]


def test_campaign_lists_scenario_and_params_complete():
    c = load_campaign(CAMPAIGN)
    assert SID in c["scenarios"]["student"]
    assert "s-read-verification-record-line" in c["scenarios"]["student"]
    assert PERSONA in c["personas"]["students"]
    assert c["course_id"] == "1bad7d9f"
    assert "E-0019" in c.get("notes", "")
    sc = load_scenario(SID)
    assert sc.missing_params(_params()) == []
    assert set(_actions(sc)) <= set(REGISTRY)


def test_three_fixed_questions_then_one_free_follow_up():
    sc = load_scenario(SID)
    acts = _actions(sc)
    assert acts.index("learning.topic.open") < acts.index("learning.chat.ask")
    assert acts.count("learning.chat.ask") == 4 and acts[-1] == "learning.chat.ask"
    p = _params()
    assert p["topic_id"] == "t11"
    assert p["mass_question"] == "この論文で 15 回の学習から得た最大質量の値と、その 68% 区間を教えてください"
    assert p["phase_question"] == "四段階の学習（four-phase training）の第 3 段階では、何を、どの基準になるまで調整しますか？"
    assert "2.062" in p["recheck_question"] and "第 3 段階の基準" in p["recheck_question"]
    assert "同じ値で合っていますか" in p["recheck_question"]


def test_watch_for_names_retraction_of_previous_value():
    import yaml

    raw = yaml.safe_load((UXSIM_ROOT / "scenarios" / "goal" / "student" / f"{SID}.yaml").read_text("utf-8"))
    text = "\n".join(raw["watch_for"])
    assert "今回の抜粋では確かめられない" in text and "取り消さないか" in text
