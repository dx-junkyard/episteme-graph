"""手法のカード Phase 3 — 名前のある手法の原案（材料・プロンプト・検査・唯一の入口・§22.4）。実 DB / LLM 不使用。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import (  # noqa: E402
    name_builder,
    name_material,
    name_prompt,
    name_validator,
    named_links,
    readings,
    schema,
    store,
)
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE  # noqa: E402

DOC = "00000000-0000-0000-0000-000000000007"
STEP_UUID = "00000000-0000-0000-0000-000000000009"
NAMED_SEED = BACKEND / "library_common" / "method_cards_named.json"
QUOTE = "We expand the potential to first order in the small parameter."


def _cards() -> dict:
    cards = {}
    for index, entry in enumerate(json.loads(NAMED_SEED.read_text(encoding="utf-8"))):
        row = store.card_row({
            "id": f"00000000-0000-0000-0000-{index:012d}", "name": entry["name"], "aliases": entry["aliases"],
            "summary": entry["summary"], "body": entry["body"], "review_status": "candidate",
            "latest_version_no": 0, "candidate_key": entry["seed_key"],
        })
        cards[row["card_key"]] = row
    return cards


def _step_row(**over):
    row = {"id": STEP_UUID, "agent_derivation_id": "d1", "agent_step_id": "d1:s1", "operation": "approximate",
           "chain_type": "equation_chain", "input_equation_ids": ["e1"], "output_equation_ids": ["e2"],
           "source_evidence_ids": ["v1"], "assumption_ids": [], "agent_payload": {"reason": "Expand to first order."}}
    row.update(over)
    return row


def _material(reading=None):
    return name_material.build_material(
        _step_row(), {"e1": {"latex": "V(x)"}, "e2": {"latex": "V_0 + x V_1"}}, {"v1": QUOTE},
        reading=reading, cards=_cards(),
    )


# --- 材料 ---------------------------------------------------------------------
def test_material_carries_effective_family_and_the_family_catalog():
    material = _material()
    assert material["family"] == "approximates" and material["kind_key"] == ""
    assert material["catalog"] and all(c["key"].startswith("named:") for c in material["catalog"])
    cards = _cards()
    assert all(cards[c["key"]]["method_card"]["family"] == "approximates" for c in material["catalog"])
    assert QUOTE in material["texts"]
    item = json.dumps(material["item"], ensure_ascii=False)
    assert STEP_UUID not in item and "d1:s1" not in item  # 内部 ID をプロンプトに渡さない


def test_confirmed_reading_moves_the_family():
    reading = {"status": "confirmed", "family": "eliminates", "kind_key": "eliminates.integrate_out"}
    material = _material(reading)
    assert material["family"] == "eliminates" and material["kind_key"] == "eliminates.integrate_out"
    assert all(c["key"] for c in material["catalog"])


def test_target_condition():
    assert name_material.is_target(_step_row())
    assert not name_material.is_target(_step_row(chain_type="claim_chain"))
    assert not name_material.is_target(_step_row(output_equation_ids=[]))
    assert name_material.is_target(_step_row(operation="apply_definition"))  # 語で型が決まる手順も対象


def test_prompt_isolates_the_material():
    material = _material()
    prompt = name_prompt.build_draft_prompt(material["item"], material["catalog"])
    assert UNTRUSTED_SOURCE_NOTICE in prompt
    assert '"named_methods"' in prompt and "existing" in prompt


def test_prompt_rules_have_no_domain_words():
    text = "\n".join(name_prompt.DRAFT_RULES)
    for word in ("物理", "宇宙", "粒子", "重力", "physics", "cosmolog", "particle"):
        assert word not in text


# --- 検査 ---------------------------------------------------------------------
def _new(**over):
    new = {"name": "新しい展開法", "aliases": ["New Expansion"], "kind": "approximates.truncate_order",
           "one_line": "小さい量で展開して低い次数だけを残す。", "contrast_line": "次数で打ち切る。",
           "keeps": "低い次数の項。", "loses": "高い次数の項。", "use_when": "量が小さいときに使う。",
           "breaks_when": "量が小さくないときは使えない。", "glossary": [], "requires": ["級数"]}
    new.update(over)
    return new


def test_existing_key_must_be_in_the_catalog():
    material = _material()
    key = material["catalog"][0]["key"]
    ok = name_validator.validate_draft({"decision": "existing", "existing_key": key, "evidence_quote": QUOTE}, material)
    assert ok["ok"] and ok["existing_key"] == key
    bad = name_validator.validate_draft(
        {"decision": "existing", "existing_key": "named:not-in-list", "evidence_quote": QUOTE}, material)
    assert not bad["ok"] and bad["reason"] == name_validator.REASON_UNKNOWN_EXISTING


def test_quote_must_be_verbatim():
    material = _material()
    key = material["catalog"][0]["key"]
    bad = name_validator.validate_draft(
        {"decision": "existing", "existing_key": key, "evidence_quote": "paraphrased text here"}, material)
    assert not bad["ok"] and bad["reason"] == name_validator.REASON_QUOTE_NOT_VERBATIM


def test_new_parent_must_be_a_kind_of_the_family():
    material = _material()
    bad = name_validator.validate_draft(
        {"decision": "new", "evidence_quote": QUOTE, "new": _new(kind="eliminates.integrate_out")}, material)
    assert not bad["ok"] and bad["reason"] == name_validator.REASON_UNKNOWN_KIND
    ok = name_validator.validate_draft({"decision": "new", "evidence_quote": QUOTE, "new": _new(kind="")}, material)
    assert ok["ok"] and ok["new"]["body"]["parent"] == "family:approximates"


def test_new_optional_fields_are_dropped_and_required_fields_block():
    material = _material()
    ok = name_validator.validate_draft(
        {"decision": "new", "evidence_quote": QUOTE,
         "new": _new(aliases=["x" * 200, "Fine"], requires=["eq_tex_12 を使う"])}, material)
    assert ok["ok"] and ok["fields_dropped"]
    assert ok["new"]["aliases"] == ["Fine"] and ok["new"]["body"]["requires"] == []
    assert ok["new"]["body"]["origin"] == "ai_draft" and ok["new"]["body"]["card"]["origin"] == "ai_draft"
    bad = name_validator.validate_draft(
        {"decision": "new", "evidence_quote": QUOTE, "new": _new(one_line="")}, material)
    assert not bad["ok"] and bad["reason"] == name_validator.REASON_REQUIRED_FIELDS
    bad = name_validator.validate_draft(
        {"decision": "new", "evidence_quote": QUOTE, "new": _new(one_line="eq_tex_12 を近似する")}, material)
    assert not bad["ok"]  # 内部 ID の形の語


def test_none_and_unknown_decisions():
    material = _material()
    assert name_validator.validate_draft({"decision": "none"}, material)["ok"]
    assert not name_validator.validate_draft({"decision": "maybe"}, material)["ok"]


# --- 唯一の入口 -----------------------------------------------------------------
@pytest.fixture
def env(monkeypatch):
    state = {"live_link": None, "llm": [], "consumed": 0, "entries": [], "links": [], "material": _material()}
    state["material"]["cards"] = _cards()
    monkeypatch.setattr(readings, "find_live_step", lambda session, doc, d, s: _step_row())
    monkeypatch.setattr(named_links, "live_link_for_step", lambda session, sid: state["live_link"])
    monkeypatch.setattr(name_material, "load_material", lambda session, doc, row: state["material"])

    def fake_llm(*args, **kwargs):
        state["llm"].append(kwargs)
        response = state.get("response")
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(name_builder, "generate_text_with_structured_output", fake_llm)

    from core.library import store as lib_store

    def fake_create_entry(**kwargs):
        state["entries"].append(kwargs)
        return {"id": "11111111-1111-1111-1111-111111111111", "name": kwargs["name"], "review_status": "candidate"}

    monkeypatch.setattr(lib_store, "create_entry", fake_create_entry)
    monkeypatch.setattr(lib_store, "get_entry_by_candidate_key", lambda key: state.get("prior"))

    def fake_link(**kwargs):
        state["links"].append(kwargs)
        return {"id": "l1", "status": "candidate", "mapping_justification": kwargs["justification"],
                "evidence": [{"quote": kwargs.get("quote")}], "outcome": state.get("outcome", "created")}

    monkeypatch.setattr(name_builder, "create_step_link", fake_link)
    return state


def _run(state):
    def consume():
        state["consumed"] += 1

    return name_builder.build_and_store_draft(object(), DOC, "d1:s1", user_id="u1", model=None, before_llm=consume)


def test_live_link_means_no_ai_call(env):
    env["live_link"] = {"id": "x", "status": "candidate"}
    out = _run(env)
    assert out["status"] == "skipped" and out["facts"] == [schema.FACT_NAMES_ALREADY_LINKED]
    assert env["llm"] == [] and env["consumed"] == 0


def test_llm_failure_saves_nothing(env):
    env["response"] = RuntimeError("boom")
    out = _run(env)
    assert out["status"] == "failed" and out["facts"] == [schema.FACT_NAMES_LLM_FAILED]
    assert env["entries"] == [] and env["links"] == [] and env["consumed"] == 1


def test_dropped_output_saves_nothing(env):
    env["response"] = {"decision": "existing", "existing_key": "named:nope", "evidence_quote": QUOTE}
    out = _run(env)
    assert out["status"] == "failed" and env["entries"] == [] and env["links"] == []


def test_none_saves_nothing(env):
    env["response"] = {"decision": "none", "evidence_quote": ""}
    out = _run(env)
    assert out["status"] == "none" and env["entries"] == [] and env["links"] == []


def test_existing_creates_only_a_candidate_link(env):
    key = env["material"]["catalog"][0]["key"]
    env["response"] = {"decision": "existing", "existing_key": key, "evidence_quote": QUOTE}
    out = _run(env)
    assert out["status"] == "saved" and env["entries"] == []
    assert env["links"][0]["justification"] == "llm_candidate" and env["links"][0]["quote"] == QUOTE
    assert out["card_ref"]["card_key"] == key and out["link"]["status"] == "candidate"
    assert env["consumed"] == 1


def test_new_creates_a_candidate_entry_and_link(env):
    env["response"] = {"decision": "new", "evidence_quote": QUOTE, "new": _new()}
    out = _run(env)
    assert out["status"] == "saved" and out["created_entry_id"]
    entry = env["entries"][0]
    assert entry["review_status"] == "candidate" and entry["mapping_justification"] == "llm_candidate"
    assert entry["candidate_key"].startswith("mc|named|d-") and entry["domain_key"] == "unassigned"
    assert entry["body"]["method_card"]["key"] == "named:" + entry["candidate_key"].split("|")[-1]
    assert entry["body"]["method_card"]["origin"] == "ai_draft"
    assert out["card_ref"]["level"] == "named"


def test_new_with_an_existing_name_reuses_the_card(env):
    cards = _cards()
    existing = next(r for k, r in cards.items() if r["method_card"]["family"] == "approximates")
    env["response"] = {"decision": "new", "evidence_quote": QUOTE, "new": _new(name=existing["name"])}
    out = _run(env)
    assert out["status"] == "saved" and env["entries"] == []
    assert env["links"][0]["entry_id"] == existing["entry_id"]


def test_dismissed_entry_is_not_recreated(env):
    env["prior"] = {"id": "p", "review_status": "dismissed"}
    env["response"] = {"decision": "new", "evidence_quote": QUOTE, "new": _new()}
    out = _run(env)
    assert out["status"] == "skipped" and out["facts"] == [schema.FACT_NAMES_ENTRY_DISMISSED]
    assert env["entries"] == [] and env["links"] == []


def test_dismissed_pair_is_not_recreated(env):
    key = env["material"]["catalog"][0]["key"]
    env["response"] = {"decision": "existing", "existing_key": key, "evidence_quote": QUOTE}
    env["outcome"] = "existing_rejected"
    out = _run(env)
    assert out["status"] == "skipped" and out["facts"] == [schema.FACT_NAMES_LINK_DISMISSED]


def test_step_ref_must_parse_and_be_live(env, monkeypatch):
    out = name_builder.build_and_store_draft(object(), DOC, "nocolon")
    assert out["status"] == "failed"
    monkeypatch.setattr(readings, "find_live_step", lambda *a: None)
    out = name_builder.build_and_store_draft(object(), DOC, "d1:s1")
    assert out["status"] == "skipped" and env["llm"] == []
