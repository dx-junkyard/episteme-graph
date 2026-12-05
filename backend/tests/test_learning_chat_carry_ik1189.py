"""IK-1189: 前の回答の値を次の手で「今回の抜粋では確かめられない」と取り消す型の 3 つの欠け。

1. 窓の手がかり: 科学記法（``3\\times10^{-3}``・``3×10⁻³``・``3e-3``）と 3 桁区切りの数（``1\\,700``）を
   数値の手がかりにし、チャンク本文の表記の違い（TeX 版・PDF 版）を吸収して探す。
2. 起点: 遡り 3 手の引用のあるすべての手から候補を集め、各候補の窓はそれを引用した手の本文で選ぶ。
3. 言い表し: 聞かれていない前の値について、今回の抜粋に無いことを自分から述べない規則。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _p in (str(BACKEND), str(BACKEND / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import routes.learning as L  # noqa: E402

# E-0018 修正後 3 回目 run 1 手 10 のチャンク ab1cecd4 の形（1492 字、値は 1200 字目の直後）。
_PHASE3 = (
    "In Phase 3, $\\mathcal{N}_\\mathrm{EOS}$ is frozen and $\\mathcal{N}_\\mathrm{TOV}$ is re-specialized "
    "on the Phase 2 EOS until the fractional $M_\\mathrm{max}$ error against an external integration drops "
    "below $3\\times10^{-3}$ (early stop, typically $\\sim1\\,700$ epochs). Phase 4 re-trains the EOS network."
)


def _tex_chunk() -> str:
    lead = ("Four-phase training. Phase 1 and Phase 2 description words. " * 40)
    i = _PHASE3.index("$3\\times")
    text = lead[: 1200 - i] + _PHASE3 + " Reproducibility is assessed across $N=15$ random seeds."
    assert text.index("$3\\times10^{-3}$") == 1200
    return text


_PDF = (
    ("Phase 2 words. " * 60)
    + "In Phase 3, N EOS is frozen and N TOV is re-specialized on the Phase 2 EOS until the fractional "
    "M max error against an external integration drops below 3 × 10 -3 (early stop, typically ∼ 1 700 epochs). "
    + ("Tail words. " * 40)
)


# --------------------------------------------------------------- 1. 窓の手がかり
def test_scientific_notation_forms_normalize_to_one_number_token():
    for answer in (
        "基準は $3\\times10^{-3}$ です[出典30]。",
        "基準は $3 \\times 10^{-3}$ です[出典30]。",
        "基準は3×10⁻³です[出典30]。",
        "基準は 3e-3 です[出典30]。",
        "基準は $3\\cdot10^{-3}$ です[出典30]。",
    ):
        numbers = [t for k, t in L._carry_value_tokens(answer) if k == "number"]
        assert numbers == ["3e-3"], answer


def test_grouped_numbers_and_small_integers():
    numbers = [t for k, t in L._carry_value_tokens(
        "通常 $\\sim1\\,700$ エポック（1,700 回）で止まります。15 回の学習の値です[出典30][出典5]。"
    ) if k == "number"]
    assert numbers == ["1700"]  # 1・2 桁の単独整数（15・出典番号）は拾わない、「700」に割らない


def test_number_after_japanese_character_is_found():
    numbers = [t for k, t in L._carry_value_tokens("最大質量は2.062、区間は1.976～2.127です[出典5]。") if k == "number"]
    assert numbers == ["2.062", "1.976", "2.127"]


def test_window_reaches_scientific_value_at_1200_in_tex_chunk():
    text = _tex_chunk()
    assert len(text) > 1200 and "3\\times10" not in text[:1200]
    answer = "第 3 段階は、$M_{\\max}$ の相対誤差が $3\\times10^{-3}$ を下回るまで調整します[出典30]。"
    window, flag, start = L._carry_window(text, answer, 1200)
    assert flag == "value" and start > 0
    assert "$3\\times10^{-3}$" in window


def test_unicode_superscript_answer_matches_tex_and_pdf_chunks():
    for answer in ("基準は3×10⁻³です[出典30]。", "基準は $3 \\times 10^{-3}$ です[出典30]。", "3e-3"):
        for text, needle in ((_tex_chunk(), "3\\times10^{-3}"), (_PDF, "3 × 10 -3")):
            window, flag, _ = L._carry_window(text, answer, 1200)
            assert flag == "value" and needle in window, (answer, needle)


def test_scientific_chunk_variants():
    pattern = L._carry_number_chunk_re("3e-3")
    for chunk in ("$3\\times10^{-3}$", "3 \\times 10^{-3}", "{3}\\times{10}^{-3}", "3\\cdot 10^{-3}",
                  "3 × 10 -3", "3×10⁻³", "3e-3", "3E-03", "3 × 10 −3"):
        assert pattern.search(chunk), chunk
    for chunk in ("3\\times10^{-4}", "3\\times10^{3}", "13\\times10^{-3}", "3\\times10^{-30}", "3e-31"):
        assert not pattern.search(chunk), chunk
    grouped = L._carry_number_chunk_re("1700")
    for chunk in ("1700", "1\\,700", "1,700", "∼ 1 700 epochs"):
        assert grouped.search(chunk), chunk
    assert not grouped.search("11700")


# --------------------------------------------------------------- 2. 起点（遡り 3 手のすべての引用のある手）
def _assistant(content: str, sources: list[dict] | None = None) -> dict:
    return {"role": "assistant", "content": content, "sources": sources or []}


_MASS_ANSWER = "最大質量は $M_{\\max}=2.062^{+0.065}_{-0.086}\\,M_\\odot$ です[出典5]。"
_PHASE_ANSWER = "第 3 段階は相対誤差が $3\\times10^{-3}$ を下回るまで調整します[出典30]。"


def _history() -> list[dict]:
    # 手 7 で出典 5（値）、手 9 で出典 30 だけ（E-0018 修正前 run 2 の型）。
    return [
        {"role": "user", "content": "最大質量は？"},
        _assistant(_MASS_ANSWER, [{"index": 5, "chunk_id": "c5", "tier": "source"}]),
        {"role": "user", "content": "第 3 段階は？"},
        _assistant(_PHASE_ANSWER, [{"index": 30, "chunk_id": "c30"}]),
        {"role": "user", "content": "どこに書いてありましたか？"},
    ]


class _Numbers:
    def __init__(self, mapping):
        self._m = mapping

    def mapping(self):
        return dict(self._m)


def _mass_chunk() -> str:
    return ("Panel text words. " * 70) + "Reproducibility yields $M_\\mathrm{max}=2.062^{+0.065}_{-0.086}$ (68% CI)." + (" more" * 60)


def _fake_get(texts: dict, seen: list | None = None):
    def fake(ids, *, allowed_document_ids):
        if seen is not None:
            seen.append(list(ids))
        return [{"id": i, "text": texts.get(i, f"text {i}"), "document_id": f"d-{i}"} for i in ids]
    return fake


def test_recent_cited_turns_collects_every_cited_turn_newest_first():
    turns = L._recent_cited_turns(_history())
    assert [(t["turns_back"], [r["chunk_id"] for r in t["refs"]]) for t in turns] == [(1, ["c30"]), (2, ["c5"])]
    # from_turns_back は従来どおり引用のある直近の手
    assert L._recent_cited_turn(_history())["turns_back"] == 1


def test_two_turns_back_value_source_is_candidate_with_its_own_window(monkeypatch):
    seen: list = []
    monkeypatch.setattr(L, "get_chunks_for_prompt", _fake_get({"c5": _mass_chunk(), "c30": _tex_chunk()}, seen))
    rows = L._carry_previous_cited_sources(
        _history(), _Numbers({"c5": 5, "c30": 30}), exclude_chunk_ids=set(), allowed_document_ids=["d"], limit=None,
    )
    assert seen == [["c30", "c5"]]  # 新しい手が先
    by_id = {r["id"]: r for r in rows}
    assert by_id["c5"]["carry_turns_back"] == 2 and "2.062" in by_id["c5"]["carry_answer_text"]
    assert by_id["c5"]["tier"] == "source"
    # 窓は各候補を引用した手の本文で選ぶ（呼び出し側の answer_text は直近の手の本文）
    picks = L._select_carried_rows(rows, set(), _PHASE_ANSWER)
    got = {p["row"]["id"]: p for p in picks}
    assert got["c5"]["window"] == "value" and "2.062" in got["c5"]["text"] and got["c5"]["turns_back"] == 2
    assert got["c30"]["window"] == "value" and "3\\times10^{-3}" in got["c30"]["text"]
    # IK-1189 前は手 7 の値で窓を選ばなかった: 直近の手の本文だけでは c5 は先頭窓
    _, flag, _ = L._carry_window(_mass_chunk(), _PHASE_ANSWER, 1200)
    assert flag == "head"


def test_same_chunk_cited_twice_uses_newest_turn():
    history = [
        _assistant("古い説明[出典5]。", [{"index": 5, "chunk_id": "c5"}]),
        _assistant(_MASS_ANSWER, [{"index": 5, "chunk_id": "c5"}]),
    ]
    refs = L._previous_turns_cited_refs(history)
    assert len(refs) == 1 and refs[0]["turns_back"] == 1 and "2.062" in refs[0]["content"]


def test_mapping_mismatch_is_not_carried(monkeypatch):
    monkeypatch.setattr(L, "get_chunks_for_prompt", _fake_get({}))
    rows = L._carry_previous_cited_sources(
        _history(), _Numbers({"c5": 6, "c30": 30}), exclude_chunk_ids=set(), allowed_document_ids=["d"], limit=None,
    )
    assert [r["id"] for r in rows] == ["c30"]


def test_cap_three_and_value_first_across_turns(monkeypatch):
    # 直近の手が値の無い 4 件、2 手前の手が値のある 1 件 → 値のある 2 手前のチャンクが上限 3 件に入る。
    history = [
        _assistant(_MASS_ANSWER, [{"index": 5, "chunk_id": "c5"}]),
        _assistant("".join(f"説明{i}[出典{i}]。" for i in (10, 11, 12, 13)),
                   [{"index": i, "chunk_id": f"c{i}"} for i in (10, 11, 12, 13)]),
    ]
    monkeypatch.setattr(L, "get_chunks_for_prompt", _fake_get({"c5": _mass_chunk()}))
    rows = L._carry_previous_cited_sources(
        history, _Numbers({f"c{i}": i for i in (5, 10, 11, 12, 13)}),
        exclude_chunk_ids=set(), allowed_document_ids=["d"], limit=None,
    )
    assert [r["id"] for r in rows] == ["c10", "c11", "c12", "c13", "c5"]
    picks = L._select_carried_rows(rows, set(), "説明10[出典10]。")
    assert [p["row"]["id"] for p in picks] == ["c5", "c10", "c11"]
    assert [p["rank_reason"] for p in picks] == ["value", "order", "order"]


def test_candidate_ceiling_holds_across_turns(monkeypatch):
    history = [
        _assistant("".join(f"a{i}[出典{i}]。" for i in range(1, 9)), [{"index": i, "chunk_id": f"c{i}"} for i in range(1, 9)]),
        _assistant("".join(f"b{i}[出典{i}]。" for i in range(9, 17)), [{"index": i, "chunk_id": f"c{i}"} for i in range(9, 17)]),
    ]
    seen: list = []
    monkeypatch.setattr(L, "get_chunks_for_prompt", _fake_get({}, seen))
    L._carry_previous_cited_sources(
        history, _Numbers({f"c{i}": i for i in range(1, 17)}), exclude_chunk_ids=set(), allowed_document_ids=["d"], limit=None,
    )
    assert len(seen[0]) == L._CARRIED_CHUNK_CANDIDATES == 12
    assert seen[0][:8] == [f"c{i}" for i in range(9, 17)]


def test_focus_stage_keeps_newest_cited_turn_only():
    rows = [{"id": "c30", "document_id": "dA", "carry_turns_back": 1},
            {"id": "c5", "document_id": "dB", "carry_turns_back": 2}]
    assert [r["id"] for r in L._newest_turn_carry_rows(rows)] == ["c30"]
    assert [r["id"] for r in L._newest_turn_carry_rows([{"id": "x"}])] == ["x"]


# --------------------------------------------------------------- 配線とログ
def _core_source() -> str:
    return Path(L.__file__).read_text(encoding="utf-8")


def test_carry_log_records_turns_and_window_start():
    src = _core_source()
    i = src.index('"from_turns_back": _carry_turn.get("turns_back"),')
    block = src[i:i + 1200]
    assert '"turns": [' in block and '{"turns_back": t["turns_back"], "refs": len(t["refs"])}' in block
    assert '_recent_cited_turns(body.history)' in block
    assert '"window_start": p["window_start"], "turns_back": p["turns_back"]' in block
    assert "previous_cited_document_ids=(\n            # IK-1189" in src
    assert "_newest_turn_carry_rows(_previous_cited_rows)" in src


# --------------------------------------------------------------- 3. 言い表し
def test_previous_value_rule_forbids_volunteering_missing_values():
    rule = L._PREVIOUS_VALUE_NOT_IN_EXCERPT_RULE
    assert "聞かれていない前の回答の値や記述について、今回の抜粋に無いことを自分から述べないでください" in rule
    assert "（尋ねられたときだけ述べる）" in rule
    # IK-1160 の文言は残す
    assert "撤回" in rule and "確かめられない" in rule and "[出典N]" in rule
