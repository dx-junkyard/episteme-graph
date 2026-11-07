"""sim-sandbox E-0020（第 8 周・学生・IK-1191 の修正前）: s-ask-section-in-japanese の契約（外部呼び出しなし）。

結果の節の 2 箇所を、節の英語の語も数字も含まない日本語の言い換えで尋ねる → 自由な追問 1 手。
"""
from __future__ import annotations

import re

from uxsim.actions.registry import REGISTRY
from uxsim.config import UXSIM_ROOT
from uxsim.runner.api import load_campaign
from uxsim.runner.scenario import load_params, load_scenario

SID = "s-ask-section-in-japanese"
CAMPAIGN = UXSIM_ROOT / "campaigns" / "astrophysics" / "c-sandbox-p01-ledger-reading.yaml"
PERSONA = "st-11-m1-neutron-first-sim"


def _params() -> dict:
    return load_params("astrophysics", SID, PERSONA)


def _actions(sc) -> list[str]:
    return [a for s in sc.all_steps() for a in s.actions]


def test_campaign_lists_scenario_and_params_complete():
    c = load_campaign(CAMPAIGN)
    assert SID in c["scenarios"]["student"]
    assert "s-value-two-turns-back" in c["scenarios"]["student"]
    assert PERSONA in c["personas"]["students"]
    assert c["course_id"] == "1bad7d9f"
    assert "E-0020" in c.get("notes", "")
    sc = load_scenario(SID)
    assert sc.missing_params(_params()) == []
    assert set(_actions(sc)) <= set(REGISTRY)


def test_two_fixed_section_questions_then_one_free_follow_up():
    sc = load_scenario(SID)
    acts = _actions(sc)
    assert acts.index("learning.topic.open") < acts.index("learning.chat.ask")
    assert acts.count("learning.chat.ask") == 3 and acts[-1] == "learning.chat.ask"
    p = _params()
    assert p["topic_id"] == "t11"
    assert p["section_a_question"] == "音速が途中の密度で柔らかくなる結果は、学習をやり直してもいつも出たんですか？"
    assert p["section_b_question"] == "学習の損失に入れていない理論の帯と、結果は整合していますか？"


def test_fixed_questions_carry_no_english_words_or_digits():
    p = _params()
    for key in ("section_a_question", "section_b_question"):
        assert not re.search(r"[A-Za-z0-9０-９]", p[key]), key


def test_watch_for_names_unverifiable_excerpt_answer():
    import yaml

    raw = yaml.safe_load((UXSIM_ROOT / "scenarios" / "goal" / "student" / f"{SID}.yaml").read_text("utf-8"))
    text = "\n".join(raw["watch_for"])
    assert "今回の抜粋では確かめられない" in text and "IK-1191" in text
