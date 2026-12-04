"""ks_loop 第 2 周 担当 Y（2026-12-04・IK-1340〜IK-1346・attack_pattern_library_design.md §19.8）。

- Y1・Y5: 2 本の論文の比較の「攻略」は確定と候補を段で切らず、同じ攻略の型 / 同じ妨げに別の攻略 / 片方だけ に分けて
  行の中で左右それぞれの確かさを言う。
- Y2: 手放すものの言い方は ``vocab.concession_phrase`` の 1 句。
- Y3: 開けない論文の事実文は「あなたが開けない論文にも…（題は出しません）」で段の最後。
- Y4・Y8: 同じ文（大文字小文字・末尾の句点だけ違う）は ``derive.sentence_key`` で 1 つに畳む。妨げと手放したものが同じ文なら
  1 行（役割の名前つき）。「何も手放さない」なのに文があれば食い違いの事実文。
- Y6: 段落の原文は当の文を含む窓で切る。範囲の読めない主張は、同じ文が段落にあれば「その文」にする。
- Y7: 確定の理由は監査の記録から読み、教員の面だけに出す（学習者向けの経路は読まない）。
- Y9: 比較は取り込みの経路を言わない。定義の文が式なら生の TeX を出さない。
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import derive, readings_store, schema, vocab  # noqa: E402
from core.paper_compare import compare as pc_compare  # noqa: E402
from core.paper_compare import schema as pc_schema  # noqa: E402
from tests.test_attack_patterns_resolve import strategy_cards  # noqa: E402

DOC = str(uuid.UUID(int=7))
DOC_B = str(uuid.UUID(int=8))
JS = ROOT / "frontend" / "public" / "js"


def _card_by_key(key: str) -> dict:
    return strategy_cards()[key]


def _row(card_key: str, **over) -> dict:
    row = {"id": str(uuid.uuid4()), "document_id": DOC, "obstacle_kind": "small_ratio",
           "strategy_entry_id": _card_by_key(card_key)["entry_id"], "concession_kind": "",
           "obstacle_claim_keys": [], "concession_claim_keys": [], "step_keys": [], "about_entry_ids": [],
           "status": "confirmed", "origin": "ai_reading", "reading_key": "ar1:x", "basis": {}}
    row.update(over)
    return row


def _keys():
    return sorted(strategy_cards())


# --- Y2 -------------------------------------------------------------------------
def test_concession_phrase_is_one_phrase():
    assert vocab.concession_phrase("nothing") == vocab.concession_name("nothing")
    varied = vocab.concession_phrase("nothing", True)
    assert varied == "論文によって変わります（典型: 何も手放さない）"
    assert vocab.concession_phrase("", True) == vocab.CONCESSION_VARIES_PHRASE
    assert vocab.concession_phrase("nope") == ""


def test_strategy_ref_carries_concession_text():
    from core.attack_patterns import resolve

    for row in strategy_cards().values():
        ref = resolve.strategy_ref(row)
        assert ref["concession_text"] == vocab.concession_phrase(ref["concession"], ref["concession_varies"])


# --- Y3 -------------------------------------------------------------------------
def test_hidden_papers_fact_says_what_it_means():
    assert schema.FACT_HIDDEN_PAPERS == "あなたが開けない論文にも、確定した読み取りがあります（題は出しません）。"
    src = (JS / "method-card.js").read_text(encoding="utf-8")
    block = src[src.index("function renderStrategyCard("):]
    # 開ける論文の行（確定・候補）の後ろに事実文。
    assert block.index("paperTitleList(candPapers)") < block.index("factLines(pps, paperFacts)")


# --- Y4・Y8 ----------------------------------------------------------------------
def test_sentence_key_folds_case_and_trailing_period():
    assert derive.sentence_key("The Wilson coefficients acquire time.") == derive.sentence_key("the wilson  coefficients acquire time")
    assert derive.sentence_key("$k\\leq k_{UV}$.") == "$k\\leq k_{uv}$"


def test_method_card_step_context_dedupes_same_sentence():
    from core.method_cards import projection as mc_projection

    material = {"step": {"source_evidence_ids": ["e1", "e2", "e3"]},
                "evidence": {"e1": "The Wilson coefficients acquire a time dependence.",
                             "e2": "The Wilson coefficients acquire a time dependence",
                             "e3": "Another sentence."}}
    ctx = mc_projection.build_step_context(material)
    assert [q["quote"] for q in ctx["evidence"]] == [
        "The Wilson coefficients acquire a time dependence.", "Another sentence."]
    assert all(set(q) == {"quote"} for q in ctx["evidence"])


def _ref_index(claims: dict) -> dict:
    return {"claims": {k: {"claim_id": k, "text": v} for k, v in claims.items()}, "steps": {}}


def test_reading_dto_merges_same_sentence_and_flags_nothing_with_claims():
    cards = strategy_cards()
    key = _keys()[0]
    row = _row(key, obstacle_claim_keys=["c1", "c2"], concession_claim_keys=["c3"], concession_kind="nothing")
    index = _ref_index({"c1": "Finally, we focused only on real space.", "c2": "Other obstacle.",
                        "c3": "finally, we focused only on real space"})
    dto = derive.reading_dto(row, index, strategy_cards=cards)
    assert [c["claim_id"] for c in dto["obstacle_claims"]] == ["c2"]
    assert dto["concession_claims"] == []
    assert [c["claim_id"] for c in dto["shared_claims"]] == ["c3"]
    assert dto["shared_claims_label"] == schema.SAME_SENTENCE_ROLE_LABEL
    assert dto["concession_conflict_fact"] == schema.FACT_NOTHING_WITH_CLAIMS
    # 同じ文に移しても「妨げを文で述べていない」とは言わない。
    only_shared = derive.reading_dto(_row(_keys()[0], obstacle_claim_keys=["c1"], concession_claim_keys=["c3"]),
                                     index, strategy_cards=cards)
    assert only_shared["obstacle_claims"] == [] and schema.FACT_OBSTACLE_NOT_STATED not in only_shared["facts"]
    assert "手放した" not in schema.FACT_NOTHING_WITH_CLAIMS.split("ですが")[1]
    plain = derive.reading_dto(_row(key, obstacle_claim_keys=["c1"]), index, strategy_cards=cards)
    assert plain["shared_claims"] == [] and plain["shared_claims_label"] == "" and plain["concession_conflict_fact"] == ""


def test_learner_storyline_keeps_shared_sentence_on_both_sides():
    from core.attack_patterns import learner

    src = (BACKEND / "core" / "attack_patterns" / "learner.py").read_text(encoding="utf-8")
    assert src.count('dto.get("shared_claims")') == 2
    assert "load_confirm_reasons" not in src
    assert hasattr(learner, "LEARNER_CARD_KEYS")


# --- Y6 -------------------------------------------------------------------------
def test_pick_source_quote_matches_sentence_when_span_unreadable():
    rows = [
        {"block_id": "b1", "section_id": "s", "span_start": 0, "span_end": 40, "evidence_role": "source_quote",
         "evidence_text": "Head sentence here. If one tries more terms, they add parameters."},
        {"block_id": "b1", "section_id": "s", "span_start": 20, "span_end": 66, "evidence_role": "sentence_quote",
         "evidence_text": "If one tries more terms, they add parameters."},
    ]
    hit = derive.pick_source_quote({"block_id": "b1", "span": None,
                                    "text": "If one tries more terms, they add parameters."}, rows)
    assert hit["scope"] == derive.QUOTE_SCOPE_SENTENCE and hit["text"].startswith("If one tries")


def test_paragraph_is_cut_around_the_target_sentence():
    head = "Filler words go here. " * 60
    target = "If one tries to calculate the kurtosis, they would include more parameters."
    para = head + target + " Tail sentence."
    rows = [{"block_id": "b1", "section_id": "s", "span_start": 0, "span_end": len(para),
             "evidence_role": "source_quote", "evidence_text": para}]
    hit = derive.pick_source_quote({"block_id": "b1", "span": None, "text": target}, rows)
    assert hit["scope"] == derive.QUOTE_SCOPE_PARAGRAPH
    assert target in hit["text"] and hit["text"].startswith(schema.QUOTE_ELLIPSIS)
    assert len(hit["text"]) <= derive.CLAIM_TEXT_CHARS + 2


def test_window_does_not_cut_inside_dollar_math():
    text = ("word $a + b$ " * 80) + "TARGET." + (" word $c+d$" * 80)
    pos = text.index("TARGET")
    out = derive.window_around(text, pos, pos + 7, 100)
    body = out.strip(schema.QUOTE_ELLIPSIS)
    assert body.count("$") % 2 == 0 and "TARGET." in body


# --- Y7 -------------------------------------------------------------------------
class _Rec:
    def __init__(self, rows):
        self.rows = rows
        self.calls: list = []

    def execute(self, stmt, params=None):
        self.calls.append((str(stmt), dict(params or {})))
        rows = self.rows

        class _R:
            def mappings(self):
                return self

            def fetchall(self):
                return rows

        return _R()


def test_load_confirm_reasons_reads_audit_and_skips_empty():
    rid = str(uuid.uuid4())
    rec = _Rec([{"entity_id": rid, "reason": "原文と照合"}, {"entity_id": str(uuid.uuid4()), "reason": ""}])
    out = readings_store.load_confirm_reasons(rec, [rid, "not-a-uuid"])
    assert out == {rid: "原文と照合"}
    sql, params = rec.calls[0]
    assert "theory_review_events" in sql and params["action"] == "attack_reading.approve"
    assert readings_store.load_confirm_reasons(_Rec([]), []) == {}


def test_document_dto_attaches_reason_only_to_confirmed():
    cards = strategy_cards()
    key = _keys()[0]
    confirmed = _row(key)
    candidate = _row(key, status="candidate")
    dto = derive.build_document_dto(
        [confirmed, candidate], {"claims": {}, "steps": {}}, strategy_cards=cards, entry_names={}, method_cards={},
        step_readings={}, step_links={}, reverse=[], reverse_failed=False, has_steps=True, material={},
        confirm_reasons={confirmed["id"]: "照合済み", candidate["id"]: "x"},
    )
    assert dto["readings"][0]["confirm_reason"] == "照合済み"
    assert dto["readings"][0]["confirm_reason_label"] == schema.CONFIRM_REASON_LABEL
    assert "confirm_reason" not in dto["candidates"][0]


def test_learning_route_does_not_read_confirm_reasons():
    src = (BACKEND / "api" / "routes" / "attack_patterns_learning.py").read_text(encoding="utf-8")
    assert "load_confirm_reasons" not in src and "confirm_reason" not in src


# --- Y1・Y5 ----------------------------------------------------------------------
def test_compare_groups_by_strategy_across_obstacles_with_status_in_row():
    cards = strategy_cards()
    keys = _keys()
    k1, k2, k3 = keys[0], keys[1], keys[2]
    a = [_row(k1, obstacle_kind="small_ratio"),
         _row(k2, obstacle_kind="observation_geometry", status="candidate"),
         _row(k3, obstacle_kind="unknown_part", status="candidate")]
    b = [_row(k1, document_id=DOC_B, obstacle_kind="small_ratio", status="candidate"),
         _row(k2, document_id=DOC_B, obstacle_kind="validity_unknown", status="candidate"),
         _row(keys[3], document_id=DOC_B, obstacle_kind="unknown_part")]
    out = derive.compare_attacks(a, b, cards, title_a="A 論文", title_b="B 論文", include_candidates=True)
    same = {g["strategy"]["card_key"]: g for g in out["same_strategy"]}
    assert set(same) == {k1, k2}
    # 妨げの型が違っても同じ攻略の型の行に並ぶ。
    assert [e["obstacle_kind"] for e in same[k2]["a"]] == ["observation_geometry"]
    assert [e["obstacle_kind"] for e in same[k2]["b"]] == ["validity_unknown"]
    # 確定 × 候補の一致は 1 行で、どちらが確定かを行の中で言う。
    assert same[k1]["a"][0]["status_label"] == schema.COMPARE_ENTRY_CONFIRMED_LABEL
    assert same[k1]["b"][0]["status_label"] == schema.COMPARE_ENTRY_CANDIDATE_LABEL
    assert same[k1]["sure"] == "includes_candidate"
    assert [g["obstacle_kind"] for g in out["same_obstacle"]] == ["unknown_part"]
    assert out["a_only"] == [] and out["b_only"] == []
    assert out["group_labels"] == schema.COMPARE_GROUP_LABELS
    assert out["label"] == schema.COMPARE_ATTACKS_LABEL
    # 数を出さない。
    import json

    blob = json.dumps(out, ensure_ascii=False)
    for word in ("count", "confidence", "score"):
        assert word not in blob


def test_compare_confirmed_both_sorted_first_and_concession_text_from_card():
    cards = strategy_cards()
    keys = _keys()
    a = [_row(keys[0]), _row(keys[1], status="candidate")]
    b = [_row(keys[0], document_id=DOC_B), _row(keys[1], document_id=DOC_B)]
    out = derive.compare_attacks(a, b, cards, include_candidates=True)
    assert out["same_strategy"][0]["sure"] == "confirmed"
    assert out["same_strategy"][0]["sure_label"] == schema.COMPARE_SURE_LABELS["confirmed"]
    from core.attack_patterns import resolve

    ref = resolve.strategy_ref(cards[out["same_strategy"][0]["strategy"]["card_key"]])
    assert out["same_strategy"][0]["a"][0]["concession_text"] == ref["concession_text"]


def test_compare_facts_name_papers_and_nothing_shared():
    cards = strategy_cards()
    keys = _keys()
    out = derive.compare_attacks([_row(keys[0])], [_row(keys[1], document_id=DOC_B, obstacle_kind="too_costly")],
                                 cards, title_a="X", title_b="Y", include_candidates=True)
    assert schema.FACT_COMPARE_NOTHING_SHARED in out["facts"]
    empty = derive.compare_attacks([], [], cards, title_a="X", include_candidates=True)
    assert schema.FACT_NO_READINGS_FOR_TEMPLATE.format(title="X") in empty["facts"]
    assert schema.FACT_NO_READINGS_FOR_TEMPLATE.format(title="論文 B") in empty["facts"]


# --- Y9 -------------------------------------------------------------------------
def test_definition_that_is_an_equation_is_not_shown_raw():
    text, note = pc_compare._display_definition(
        r"\begin{aligned} \tilde{\delta}(\bm{k}) =& \sum_{n=1}^{\infty} \int \frac{d^3k_1}{(2\pi)^3} \end{aligned}")
    assert text == "" and note == pc_schema.FACT_DEFINITION_IS_EQUATION
    prose, note2 = pc_compare._display_definition("the linear power spectrum P_L(k) at redshift zero")
    assert note2 == "" and "$" in prose


def test_reconstructed_fact_does_not_name_the_route_and_needs_a_match():
    assert "PDF" not in pc_schema.FACT_RECONSTRUCTED_TEMPLATE
    eq = {"equation_id": "e1", "skeleton": "x", "latex": "a=0", "reconstructed": True}
    side_a = pc_compare.Side(document_id=DOC, title="A", equations=[eq], symbols=[], modules=None)
    side_b = pc_compare.Side(document_id=DOC_B, title="B", equations=[], symbols=[], modules=None)
    out = pc_compare.compare_sides(side_a, side_b)
    assert not any("復元" in f for f in out["facts"])
    ref = pc_compare._equation_ref(eq)
    from core.label_vocab import RECONSTRUCTED_EQUATION_MARK

    assert ref["reconstructed_mark"] == RECONSTRUCTED_EQUATION_MARK
    js = (JS / "admin-paper-compare.js").read_text(encoding="utf-8")
    assert "PDF から復元" not in js and "ref.reconstructed_mark" in js and "definition_note" in js
