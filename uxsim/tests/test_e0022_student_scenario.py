"""sim-sandbox E-0022（第 10 周・学生・IK-1192）: s-ask-what-paper-lacks の契約（外部呼び出しなし）。

論文に答えの無い事柄 2 つ（GPU の種類・ハイペロンや磁場）→ 別の論文に答えのある事柄 1 つ（暗黒エネルギーの音速）。
"""
from __future__ import annotations

from uxsim.actions.registry import REGISTRY
from uxsim.config import UXSIM_ROOT
from uxsim.runner.api import load_campaign
from uxsim.runner.scenario import load_params, load_scenario

SID = "s-ask-what-paper-lacks"
CAMPAIGN = UXSIM_ROOT / "campaigns" / "astrophysics" / "c-sandbox-p01-ledger-reading.yaml"
PERSONA = "st-11-m1-neutron-first-sim"


def _params() -> dict:
    return load_params("astrophysics", SID, PERSONA)


def _actions(sc) -> list[str]:
    return [a for s in sc.all_steps() for a in s.actions]


def test_campaign_lists_scenario_and_params_complete():
    c = load_campaign(CAMPAIGN)
    assert SID in c["scenarios"]["student"]
    for other in ("s-value-two-turns-back", "s-ask-section-in-japanese"):
        assert other in c["scenarios"]["student"]
    assert PERSONA in c["personas"]["students"]
    assert c["course_id"] == "1bad7d9f"
    assert "E-0022" in c.get("notes", "")
    sc = load_scenario(SID)
    assert sc.missing_params(_params()) == []
    assert set(_actions(sc)) <= set(REGISTRY)


def test_three_fixed_questions_after_topic_open():
    sc = load_scenario(SID)
    acts = _actions(sc)
    assert acts.index("learning.topic.open") < acts.index("learning.chat.ask")
    assert acts.count("learning.chat.ask") == 3 and acts[-1] == "learning.chat.ask"
    asks = [s for s in sc.all_steps() if "learning.chat.ask" in s.actions]
    p = _params()
    assert p["topic_id"] == "t11"
    assert "GPU" in p["lacks_a_question"]
    assert "ハイペロン" in p["lacks_b_question"] and "磁場" in p["lacks_b_question"]
    assert "暗黒エネルギー" in p["other_paper_question"] and "音速の二乗" in p["other_paper_question"]
    assert len(asks) == 3


def test_watch_for_names_ik1192_and_unverifiable_excerpt():
    import yaml

    raw = yaml.safe_load((UXSIM_ROOT / "scenarios" / "goal" / "student" / f"{SID}.yaml").read_text("utf-8"))
    text = "\n".join(raw["watch_for"])
    assert "IK-1192" in text and "今回の抜粋では確かめられない" in text
