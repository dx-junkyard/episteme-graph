"""攻略の型のライブラリ — DTO の組み立て（§5.3 / §8 / §9・Phase 1）。

設計: ``docs/features/attack_pattern_library_design.md`` §5.3（表示）/ §8（読み時に導くもの）/ §9（API）。

- ``build_table``: 攻略の表（妨げの型ごとの攻略の型の列 + どの妨げにも使われる段 + 語彙）。2 軸の升には置かない（§18.3）。
- ``build_card_dto``: カード 1 枚（妨げの名前と見分け方・欄・実現する手法・同じ妨げへの別の攻略）。
  **``intent`` は DTO に出さない**。現れる論文は Phase 2 の読み取りから出すので、Phase 1 は ``papers: []``。
- ``build_readings_dto``: 教材の攻略（``{storyline, readings, reverse_lookup, reverse_lookup_label, facts}``）。
  Phase 1 は筋と読み取りが空で、逆引きだけ（出所ラベルを必ず添える — completion-defined-by-proxy）。
- 数（本数・割合・確信度）を出さない（AK7）。良し悪し・推奨を付けない（AK6）。

FastAPI / sqlalchemy / LLM を import しない純関数。入力を mutate しない。
"""

from __future__ import annotations

import copy
from typing import Any, Mapping

from core.attack_patterns import resolve, schema, vocab

#: 画面に出さない欄（DTO から必ず落とす）。
HIDDEN_KEYS: frozenset[str] = frozenset({"intent"})

_TEXT_FIELDS: tuple[str, ...] = ("move_line", "pays_line", "tell_line", "fails_when")


def vocab_dto() -> dict:
    return {"obstacle_kinds": vocab.obstacle_vocab_dto(), "concession_kinds": vocab.concession_vocab_dto()}


def build_table(
    strategy_cards: Mapping[str, dict],
    usage: Mapping[str, Mapping[str, Any]] | None = None,
    *,
    papers_hidden: bool = False,
) -> dict:
    """攻略の表（§8）。妨げの型ごとの行 + どの妨げにも使われる段 + 語彙。

    ``usage``（Phase 2・``derive.table_usage``）を渡すと、各行に確定した読み取りで使われた攻略の型
    （``used_strategies``）と現れる論文（``papers``・閲覧できる教材の題だけ）を足す。例の無い行は閉世界の事実文（AK5）。
    """
    rows, any_obstacle = resolve.table_rows(strategy_cards)
    for row in rows:
        row["facts"] = [] if row["strategies"] else [schema.FACT_NO_CARD_FOR_OBSTACLE]
        used = (usage or {}).get(row["obstacle_key"]) or {}
        row["used_strategies"] = list(used.get("used_strategies") or [])
        row["papers"] = list(used.get("papers") or [])
        # 候補（未確認）の段（教員・研究者の面だけ。usage に無ければキーを足さない）。
        if "candidate_papers" in used or "candidate_strategies" in used:
            row["candidate_strategies"] = list(used.get("candidate_strategies") or [])
            row["candidate_papers"] = list(used.get("candidate_papers") or [])
        # 読み取りが読めなかったとき（usage が None）は「例が無い」と言わない。
        if usage is not None and not row["papers"]:
            row["facts"].append(schema.FACT_NO_CONFIRMED_EXAMPLE_FOR_OBSTACLE if row.get("candidate_papers")
                                else schema.FACT_NO_EXAMPLE_FOR_OBSTACLE)
    facts = [] if strategy_cards else [schema.FACT_NO_CARDS]
    if papers_hidden:
        facts.append(schema.FACT_HIDDEN_PAPERS)
    return {
        "rows": rows,
        "confirmed_label": schema.CONFIRMED_SECTION_LABEL,
        "candidate_label": schema.CANDIDATE_SECTION_LABEL,
        "any_obstacle": {"name": vocab.ANY_OBSTACLE_NAME, "strategies": any_obstacle},
        "vocab": vocab_dto(),
        "facts": facts,
    }


def unavailable_dto(card_key: str, fact: str) -> dict:
    return {"available": False, "card_key": str(card_key or ""), "facts": [fact]}


def build_card_dto(
    strategy_cards: Mapping[str, dict],
    method_cards: Mapping[str, dict],
    card_key: Any,
    papers: Mapping[str, Any] | None = None,
) -> dict:
    """カード 1 枚の DTO（§5.3）。取り込まれていなければ ``available:false`` + 事実文。

    ``papers``（Phase 2・``derive.papers_dto``）= ``{papers, papers_hidden, papers_facts}``。
    """
    key = str(card_key or "").strip()
    if not vocab.is_strategy_key(key):
        return unavailable_dto(key, schema.FACT_CARD_KEY_UNKNOWN)
    row = strategy_cards.get(key)
    if row is None:
        return unavailable_dto(key, schema.FACT_CARD_UNAVAILABLE)
    card = copy.deepcopy(row.get("attack_card") or {})
    for hidden in HIDDEN_KEYS:
        card.pop(hidden, None)
    concession = str(card.get("concession") or "")
    concession_row = vocab.concession_row(concession)
    obstacles = [
        {"key": k, "name": vocab.obstacle_name(k), "tell": (vocab.obstacle_row(k) or ("", "", ""))[2]}
        for k in card.get("obstacles") or []
        if vocab.obstacle_row(k) is not None
    ]
    methods = resolve.methods_for_strategy(key, method_cards)
    alternatives = resolve.alternatives_for_strategy(key, strategy_cards)
    facts: list[str] = []
    if not obstacles:
        facts.append(schema.FACT_ANY_OBSTACLE)
    dto: dict[str, Any] = {
        "available": True,
        "card_key": key,
        "card_ref": resolve.strategy_ref(row),
        "entry_id": str(row.get("entry_id") or ""),
        "name": str(row.get("name") or ""),
        "status_label": schema.status_label_for(row.get("review_status")),
        "frozen": int(row.get("latest_version_no") or 0) > 0,
        "obstacles": obstacles,
        "any_obstacle": not obstacles,
        # 妨げが空のときの段の名前（攻略の表 DTO の ``any_obstacle.name`` と同じ文字列）。妨げがあれば空。
        "any_obstacle_name": "" if obstacles else vocab.ANY_OBSTACLE_NAME,
        "concession": concession,
        "concession_name": concession_row[1] if concession_row else "",
        "concession_meaning": concession_row[2] if concession_row else "",
        "concession_varies": bool(card.get("concession_varies")),
        "concession_text": vocab.concession_phrase(concession, card.get("concession_varies")),
        "general_form": card.get("general_form"),
        "origin": str(card.get("origin") or ""),
        "methods": methods,
        "methods_facts": [] if methods else [schema.FACT_NO_METHODS],
        "alternatives": alternatives,
        "alternatives_facts": [] if (alternatives or not obstacles) else [schema.FACT_NO_ALTERNATIVES],
        # 現れる論文は攻略の読み取り（確定・閲覧できる教材の題だけ）から並べる（§8）。
        "papers": list((papers or {}).get("papers") or []),
        "papers_hidden": bool((papers or {}).get("papers_hidden")),
        "papers_facts": list((papers or {}).get("papers_facts") or []) or (
            [schema.FACT_NO_CONFIRMED_PAPERS_WITH_CANDIDATES if (papers or {}).get("candidate_papers")
             else schema.FACT_NO_PAPERS]
            if papers is not None and not (papers or {}).get("papers") else []
        ),
        "facts": facts,
    }
    # 候補（未確認）の段（教員・研究者の面だけ・確定の段に出ていない論文）。papers に無ければキーを足さない。
    if papers is not None and "candidate_papers" in papers:
        dto["candidate_papers"] = list(papers.get("candidate_papers") or [])
        dto["candidate_papers_label"] = str(papers.get("candidate_papers_label") or schema.CANDIDATE_SECTION_LABEL)
    for field in _TEXT_FIELDS:
        dto[field] = str(card.get(field) or "")
    return dto


def build_readings_dto(reverse: list[dict] | None, *, reverse_failed: bool = False, has_steps: bool = True) -> dict:
    """教材の攻略の DTO（§9・Phase 1）。

    ``{storyline: [], readings: [], reverse_lookup: [...], reverse_lookup_label, facts}``。
    筋と読み取りは Phase 2（攻略の読み取りの表）で埋める。
    """
    facts: list[str] = [schema.FACT_READINGS_NOT_YET]
    items = list(reverse or [])
    if reverse_failed:
        facts.append(schema.FACT_REVERSE_UNAVAILABLE)
    elif not has_steps:
        facts.append(schema.FACT_REVERSE_NO_STEPS)
    elif not items:
        facts.append(schema.FACT_REVERSE_EMPTY)
    return {
        "storyline": [],
        "readings": [],
        "reverse_lookup": items,
        "reverse_lookup_label": schema.REVERSE_LOOKUP_LABEL,
        "facts": facts,
    }


def method_card_strategy_fields(
    method_cards: Mapping[str, dict],
    strategy_cards: Mapping[str, dict],
    card_key: Any,
) -> dict:
    """手法のカードの DTO に足す欄（§6・§10）: ``concession`` / ``concession_name`` / ``serves_strategies``。

    ``serves_strategies`` は ``[{card_key, name, concession_name}]``（取り込まれている攻略の型だけ・
    名前のある手法は親の型から引き継ぐ）。``concession`` は手法のカード自身の欄だけ（引き継がない）。
    """
    key = str(card_key or "").strip()
    row = method_cards.get(key) or {}
    method_card = row.get("method_card") if isinstance(row.get("method_card"), Mapping) else {}
    concession = str((method_card or {}).get("concession") or "")
    if vocab.concession_row(concession) is None:
        concession = ""
    return {
        "concession": concession,
        "concession_name": vocab.concession_name(concession) if concession else "",
        "serves_strategies": [
            {"card_key": ref["card_key"], "name": ref["name"], "concession_name": ref["concession_name"],
             "concession_varies": ref["concession_varies"], "concession_text": ref["concession_text"]}
            for ref in resolve.strategies_for_method(key, method_cards, strategy_cards)
        ],
    }


__all__ = [
    "HIDDEN_KEYS",
    "build_card_dto",
    "build_readings_dto",
    "build_table",
    "method_card_strategy_fields",
    "unavailable_dto",
    "vocab_dto",
]
