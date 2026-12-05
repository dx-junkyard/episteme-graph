"""IK-1160: 前の回答の引用チャンクの持ち越し（IK-0475）の 3 つの欠けと言い表しの規則。

1. 上限 3 件は、今回の検索に既出のチャンクを除いた**後**にかける。
2. 持ち越しの本文は、前の回答が示した値を含む窓で切る（無ければ先頭）。
3. 直前の手が出典 0 件なら、引用のある直近の assistant の手（3 手まで）から運ぶ。
4. 前の回答の値が今回の抜粋に無いときは撤回しない規則を文脈に添える。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _p in (str(BACKEND), str(BACKEND / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import routes.learning as L  # noqa: E402


# --------------------------------------------------------------- 窓（純関数）
_ANSWER = (
    "最大質量は $M_{\\max} = 2.062^{+0.065}_{-0.086}\\,M_\\odot$ です[出典4]。"
    "飽和密度での圧力は P(ρ0)=3.03–3.06 MeV/fm^3 です[出典4]。"
)


def _chunk_with_values_at(offset: int) -> str:
    head = ("Method description. " * 200)[:offset]
    values = (
        "c_s^2(2\\rho_0) &= 0.241, M_\\mathrm{max} &= 2.062 "
        "and the saturation pressure $P(\\rho_0)=3.03$–$3.06$ MeV/fm$^3$."
    )
    return head + values + (" Tail sentence." * 40)


def test_value_tokens_skip_citation_numbers_and_find_numbers_and_symbols():
    tokens = L._carry_value_tokens(_ANSWER)
    numbers = [t for k, t in tokens if k == "number"]
    assert "2.062" in numbers and "3.03" in numbers and "3.06" in numbers
    assert "4" not in numbers  # [出典4] の番号は手がかりにしない
    symbols = [t for k, t in tokens if k == "symbol"]
    assert "M_max" in symbols


def test_window_moves_to_value_beyond_head():
    text = _chunk_with_values_at(1500)
    assert "2.062" not in text[:1200]  # 先頭 1200 字では値が落ちる（E-0008 の (b)）
    window, flag, start = L._carry_window(text, _ANSWER, 1200)
    assert flag == "value"
    assert start > 0
    assert "2.062" in window and "3.03" in window and "0.241" in window
    assert window.startswith("…")
    assert len(window) <= 1200 + 2


def test_window_keeps_head_without_matches():
    text = "Method description. " * 200
    window, flag, start = L._carry_window(text, _ANSWER, 1200)
    assert (flag, start) == ("head", 0)
    assert window == text[:1200]


def test_window_keeps_short_text_whole():
    # 上限以内は全文。値が入っていれば flag は value（持ち越しの優先順位に使う）。
    assert L._carry_window("short 2.062", _ANSWER, 1200) == ("short 2.062", "value", 0)
    assert L._carry_window("short text", _ANSWER, 1200) == ("short text", "head", 0)


def test_window_matches_latex_symbol_without_numbers():
    text = ("Intro words here. " * 150) + "the maximum mass M_{\\rm max} is reported." + (" more" * 300)
    window, flag, _ = L._carry_window(text, "最大質量 $M_{\\max}$ の値は前に示しました[出典2]。", 1200)
    assert flag == "value"
    assert "M_{\\rm max}" in window


def test_window_value_at_head_stays_at_start():
    text = "P = 3.03 MeV. " + ("filler text " * 300)
    window, flag, start = L._carry_window(text, _ANSWER, 1200)
    assert flag == "value" and start == 0
    assert window.startswith("P = 3.03")


# --------------------------------------------------------------- 起点の手（遡り）
def _assistant(content: str, sources: list[dict] | None = None) -> dict:
    return {"role": "assistant", "content": content, "sources": sources or []}


def test_recent_cited_turn_skips_uncited_turn():
    history = [
        {"role": "user", "content": "q1"},
        _assistant("値は 2.062 です[出典4]。", [{"index": 4, "chunk_id": "c4"}]),
        {"role": "user", "content": "q2"},
        _assistant("前提の説明です（出典なし）。"),
        {"role": "user", "content": "q3"},
    ]
    turn = L._recent_cited_turn(history)
    assert [r["chunk_id"] for r in turn["refs"]] == ["c4"]
    assert turn["turns_back"] == 2
    assert "2.062" in turn["content"]
    assert [r["chunk_id"] for r in L._previous_turn_cited_refs(history)] == ["c4"]


def test_recent_cited_turn_looks_back_at_most_three_assistant_turns():
    history = [_assistant("値[出典1]。", [{"index": 1, "chunk_id": "c1"}])] + [
        _assistant("出典なし。") for _ in range(3)
    ]
    assert L._recent_cited_turn(history) == {"refs": [], "content": "", "turns_back": None}
    assert L._recent_cited_turn(history[:3])["turns_back"] == 3


def test_recent_cited_turn_prefers_latest_cited_turn():
    history = [
        _assistant("古い[出典1]。", [{"index": 1, "chunk_id": "c1"}]),
        _assistant("新しい[出典2]。", [{"index": 2, "chunk_id": "c2"}]),
    ]
    turn = L._recent_cited_turn(history)
    assert [r["chunk_id"] for r in turn["refs"]] == ["c2"] and turn["turns_back"] == 1


# --------------------------------------------------------------- 上限は重複除去の後
class _Numbers:
    def __init__(self, mapping):
        self._m = mapping

    def mapping(self):
        return dict(self._m)


def test_carry_candidates_unlimited_then_cap_after_dedup(monkeypatch):
    # 手 7 の引用順［7,10,2,5,4］、今回の検索に 7・2 が既出 → 10・5・4 を運ぶ（E-0008 の (a)）。
    order = [7, 10, 2, 5, 4]
    history = [_assistant(
        "".join(f"文{i}[出典{i}]。" for i in order),
        [{"index": i, "chunk_id": f"c{i}"} for i in order],
    )]
    numbers = _Numbers({f"c{i}": i for i in order})
    seen: list = []

    def fake_get(ids, *, allowed_document_ids):
        seen.append(list(ids))
        return [{"id": i, "text": f"text {i}"} for i in ids]

    monkeypatch.setattr(L, "get_chunks_for_prompt", fake_get)
    rows = L._carry_previous_cited_sources(
        history, numbers, exclude_chunk_ids=set(), allowed_document_ids=["d"], limit=None,
    )
    assert seen == [["c7", "c10", "c2", "c5", "c4"]]
    carried = L._select_carried_rows(rows, {"c7", "c2"})
    assert [p["row"]["id"] for p in carried] == ["c10", "c5", "c4"]
    # 旧挙動（先に 3 件に切る）なら c10 しか残らなかった。
    capped_first = L._carry_previous_cited_sources(
        history, numbers, exclude_chunk_ids=set(), allowed_document_ids=["d"],
    )
    assert [p["row"]["id"] for p in L._select_carried_rows(capped_first, {"c7", "c2"})] == ["c10"]


def test_select_carried_rows_caps_at_three():
    rows = [{"id": f"c{i}"} for i in range(6)]
    picks = L._select_carried_rows(rows, {"c0"})
    assert [p["row"]["id"] for p in picks] == ["c1", "c2", "c3"]
    assert {p["rank_reason"] for p in picks} == {"order"}


# --------------------------------------------------------------- 追補: 値を含むチャンクを優先
def test_value_bearing_chunks_ranked_before_citation_order():
    # 前の手が検索に無い 5 件を引用（10,7,3,4,5）。値（2.062・3.03）は 4・5 にだけある（E-0008 追補の手 10）。
    rows = [{"id": f"c{i}", "text": f"Method text {i}. " * 10} for i in (10, 7, 3)]
    rows += [
        {"id": "c4", "text": _chunk_with_values_at(1500)},
        {"id": "c5", "text": "Saturation pressure P(rho_0)=3.03-3.06 MeV/fm^3."},
    ]
    picks = L._select_carried_rows(rows, set(), _ANSWER)
    assert [p["row"]["id"] for p in picks] == ["c4", "c5", "c10"]
    assert [p["rank_reason"] for p in picks] == ["value", "value", "order"]
    assert picks[0]["window"] == "value" and "2.062" in picks[0]["text"]


def test_value_bearing_ranked_by_weight_then_order():
    rows = [
        {"id": "a", "text": "only 3.03 here"},
        {"id": "b", "text": "values 3.03 and 3.06 and 2.062"},
        {"id": "c", "text": "nothing"},
        {"id": "d", "text": "also 3.06"},
    ]
    picks = L._select_carried_rows(rows, {"b"}, _ANSWER)
    assert [p["row"]["id"] for p in picks] == ["a", "d", "c"]
    picks = L._select_carried_rows(rows, set(), _ANSWER, limit=2)
    assert [p["row"]["id"] for p in picks] == ["b", "a"]


def test_carry_log_records_rank_reason():
    src = _core_source()
    i = src.index('"carried": [')
    assert '"rank_reason": p["rank_reason"]' in src[i:i + 300]


# --------------------------------------------------------------- 配線とログ
def _core_source() -> str:
    return Path(L.__file__).read_text(encoding="utf-8")


def test_call_site_reads_candidates_uncapped_and_caps_after_dedup():
    src = _core_source()
    idx = src.index("_carry_previous_cited_sources(\n            body.history")
    assert "limit=None" in src[idx:idx + 500]
    merge = src.index("_carry_picks = _select_carried_rows(_previous_cited_rows, _in_context, _carry_answer_text)")
    assert "[:_CARRIED_CHUNK_MAX_CHARS]" not in src[merge:merge + 3000]


def test_log_entry_records_window():
    entry = L._chat_context_log_entry(
        {"id": "c1", "text": "x" * 2000}, {"index": 3}, "carried", 1200,
        window="value", window_start=800,
    )
    assert entry["window"] == "value" and entry["window_start"] == 800
    assert entry["truncated"] is True
    plain = L._chat_context_log_entry({"id": "c1", "text": "x"}, {"index": 1}, "retrieved")
    assert "window" not in plain


def test_previous_value_rule_wording_and_wiring():
    rule = L._PREVIOUS_VALUE_NOT_IN_EXCERPT_RULE
    assert "撤回" in rule and "確かめられない" in rule and "[出典N]" in rule
    src = _core_source()
    assert "context_block + \"\\n\\n\" + _PREVIOUS_VALUE_NOT_IN_EXCERPT_RULE" in src
    assert '"previous_value_rule": bool(_previous_value_rule)' in src
