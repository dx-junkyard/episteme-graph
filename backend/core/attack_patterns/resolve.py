"""攻略の型のライブラリ — 手法 ⇄ 攻略の型の**唯一の解決器**（§6・route-all-surfaces-through-one-point）。

設計: ``docs/features/attack_pattern_library_design.md`` §6（手法 → 攻略の型）/ §8（手法からの逆引き）。

- 手法 → 攻略の型の対応の正本は、手法のカードの本文の欄 ``serves``（``body.method_card.serves``）の 1 か所。
  攻略の型のカードの側に「実現する手法」を保存しない（読み時に並べる）。
- 名前のある手法に ``serves`` が無ければ、親の型の ``serves`` を読み時に引き継ぐ（保存しない）。族のカードは
  ``serves`` を持たない。
- 手順 → 手法のカードの解決は手法のカードの解決器（``core.method_cards.resolve.card_ref_for_step``）を通す
  （順をここに書き直さない）。
- DB を読まない。入力は呼び出し側が読んだカードの行（``store.load_cards`` / ``core.method_cards.store.load_cards``）。
- 数（本数・割合・確信度）を返さない（AK7）。

FastAPI / sqlalchemy / LLM を import しない純関数。入力を mutate しない。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from core.attack_patterns import schema, vocab


def _attack_card(row: Mapping[str, Any] | None) -> Mapping[str, Any]:
    card = (row or {}).get("attack_card") if isinstance(row, Mapping) else None
    return card if isinstance(card, Mapping) else {}


def strategy_ref(row: Mapping[str, Any] | None) -> dict | None:
    """攻略の型のカードの参照（説明文を載せない）。形が違えば ``None``。

    ``{card_key, name, concession, concession_name, concession_varies, obstacles: [{key, name}], status_label}``。
    """
    if not isinstance(row, Mapping):
        return None
    key = str(row.get("card_key") or "").strip()
    if not vocab.is_strategy_key(key):
        return None
    card = _attack_card(row)
    concession = str(card.get("concession") or "")
    return {
        "card_key": key,
        "name": str(row.get("name") or ""),
        "concession": concession,
        "concession_name": vocab.concession_name(concession),
        "concession_varies": bool(card.get("concession_varies")),
        # 手放すものの言い方の 1 句（論文によって変わる型は「論文によって変わります（典型: 〜）」— Y2）。
        "concession_text": vocab.concession_phrase(concession, card.get("concession_varies")),
        "obstacles": [
            {"key": k, "name": vocab.obstacle_name(k)}
            for k in card.get("obstacles") or []
            if vocab.obstacle_row(k) is not None
        ],
        "status_label": schema.status_label_for(row.get("review_status")),
    }


def strategy_sort_key(row: Mapping[str, Any]) -> tuple:
    """並べる順（手放すものの型の語彙の順 → 名前）。優劣・推奨の順ではない（AK6）。"""
    concession = str(_attack_card(row).get("concession") or "")
    keys = vocab.concession_keys()
    index = keys.index(concession) if concession in keys else len(keys)
    return (index, str(row.get("name") or ""), str(row.get("card_key") or ""))


# ---------------------------------------------------------------------------
# 手法 → 攻略の型
# ---------------------------------------------------------------------------


def _method_card(row: Mapping[str, Any] | None) -> Mapping[str, Any]:
    card = (row or {}).get("method_card") if isinstance(row, Mapping) else None
    return card if isinstance(card, Mapping) else {}


def _own_serves(method_card: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    for item in method_card.get("serves") or []:
        key = str(item or "").strip()
        if vocab.is_strategy_key(key) and key not in out:
            out.append(key)
    return out


def effective_serves(method_cards: Mapping[str, dict], card_key: Any) -> list[str]:
    """手法のカードが仕える攻略の型のキーの列（名前のある手法は親の型から引き継ぐ・族は空）。"""
    from core.method_cards import vocab as mc_vocab

    key = str(card_key or "").strip()
    parsed = mc_vocab.parse_card_key(key)
    if parsed is None or parsed[0] == mc_vocab.LEVEL_FAMILY:
        return []
    method_card = _method_card(method_cards.get(key))
    own = _own_serves(method_card)
    if own or parsed[0] != mc_vocab.LEVEL_NAMED:
        return own
    parent = str(method_card.get("parent") or "").strip()
    parent_parsed = mc_vocab.parse_card_key(parent)
    if parent_parsed is None or parent_parsed[0] != mc_vocab.LEVEL_KIND:
        return []
    return _own_serves(_method_card(method_cards.get(parent)))


def serves_inherited(method_cards: Mapping[str, dict], card_key: Any) -> bool:
    """``effective_serves`` が親の型から引き継いだものか（名前のある手法で自分の ``serves`` が無いとき）。"""
    key = str(card_key or "").strip()
    if not key.startswith("named:"):
        return False
    return not _own_serves(_method_card(method_cards.get(key))) and bool(effective_serves(method_cards, key))


def strategies_for_method(
    card_key: Any,
    method_cards: Mapping[str, dict],
    strategy_cards: Mapping[str, dict],
) -> list[dict]:
    """手法のカード → 仕える攻略の型の参照の列（取り込まれていない攻略の型は落とす・``serves`` の順）。"""
    out: list[dict] = []
    for key in effective_serves(method_cards, card_key):
        ref = strategy_ref(strategy_cards.get(key))
        if ref is not None:
            out.append(ref)
    return out


def method_ref(method_cards: Mapping[str, dict], card_key: str) -> dict | None:
    """手法のカードの参照（手法のカードの解決器を通す）。"""
    from core.method_cards import resolve as mc_resolve
    from core.method_cards import vocab as mc_vocab

    parsed = mc_vocab.parse_card_key(card_key)
    if parsed is None:
        return None
    level, rest = parsed
    if level == mc_vocab.LEVEL_KIND:
        return mc_resolve.card_ref_for_kind(rest)
    if level == mc_vocab.LEVEL_NAMED:
        return mc_resolve.card_ref_for_named(method_cards.get(card_key))
    return None


def methods_for_strategy(strategy_key: Any, method_cards: Mapping[str, dict]) -> list[dict]:
    """攻略の型 → 実現する手法のカードの参照の列（型は語彙の順 → 名前のある手法は名前の順）。

    名前のある手法は自分の ``serves`` か、無ければ親の型の ``serves`` で判定する。各参照に
    ``inherited``（親の型から引き継いだ対応か）を足す。
    """
    from core.method_cards import vocab as mc_vocab

    key = str(strategy_key or "").strip()
    if not vocab.is_strategy_key(key):
        return []
    kinds: list[dict] = []
    for kind_key in mc_vocab.kind_keys():
        card_key = mc_vocab.card_key_for_kind(kind_key)
        if card_key not in method_cards:
            continue
        if key in effective_serves(method_cards, card_key):
            ref = method_ref(method_cards, card_key)
            if ref is not None:
                kinds.append({**ref, "inherited": False})
    named: list[dict] = []
    for card_key in method_cards:
        if not str(card_key).startswith(mc_vocab.CARD_KEY_NAMED_PREFIX):
            continue
        if key in effective_serves(method_cards, card_key):
            ref = method_ref(method_cards, card_key)
            if ref is not None:
                named.append({**ref, "inherited": serves_inherited(method_cards, card_key)})
    named.sort(key=lambda r: (str(r.get("name") or ""), str(r.get("card_key") or "")))
    return kinds + named


def alternatives_for_strategy(strategy_key: Any, strategy_cards: Mapping[str, dict]) -> list[dict]:
    """同じ妨げを主に扱う別の攻略の型（自分を除く・手放すものの型を添える）。妨げが空なら空。"""
    key = str(strategy_key or "").strip()
    own = set(_attack_card(strategy_cards.get(key)).get("obstacles") or [])
    if not own:
        return []
    rows = [
        row for other, row in strategy_cards.items()
        if other != key and own & set(_attack_card(row).get("obstacles") or [])
    ]
    out: list[dict] = []
    for row in sorted(rows, key=strategy_sort_key):
        ref = strategy_ref(row)
        if ref is not None:
            ref["shared_obstacles"] = [
                o for o in ref["obstacles"] if o["key"] in own
            ]
            out.append(ref)
    return out


# ---------------------------------------------------------------------------
# 手法からの逆引き（§6 / §8）
# ---------------------------------------------------------------------------


def _step_ref(step: Mapping[str, Any]) -> str:
    from core.knowledge_objects.stable_key import derivation_step_agent_id

    did = str(step.get("agent_derivation_id") or "").strip()
    sid = str(step.get("agent_step_id") or "").strip()
    if did and sid and not sid.startswith(f"{did}:"):
        return derivation_step_agent_id(did, sid)
    return sid


def reverse_lookup(
    material: Mapping[str, Any] | None,
    method_cards: Mapping[str, dict],
    strategy_cards: Mapping[str, dict],
) -> list[dict]:
    """教材の式の手順 → 手法のカード → ``serves`` → 攻略の型（攻略の型ごとにまとめる・保存しない）。

    戻り値の各項目: ``{strategy: strategy_ref, methods: [{…method_ref, reading, link, inherited}], step_keys: [...]}``。
    手順の解決は手法のカードの解決器（候補の読み取り・結び付けを含む教員の画面の順）を通し、参照の
    ``reading`` / ``link`` で候補由来かを残す。並びは攻略の型の ``strategy_sort_key``。
    """
    from core.method_cards import resolve as mc_resolve
    from core.theory_modules.builder import analysis_family_for_operation

    if not isinstance(material, Mapping):
        return []
    readings = material.get("readings") or {}
    links = material.get("links") or {}
    groups: dict[str, dict] = {}
    for step in material.get("steps") or []:
        if not isinstance(step, Mapping):
            continue
        ref_key = _step_ref(step)
        operation = str(step.get("operation") or "")
        ref = mc_resolve.card_ref_for_step(
            operation,
            analysis_family_for_operation(operation),
            readings.get(ref_key),
            links.get(ref_key),
            include_candidate=True,
        )
        if not ref:
            continue
        card_key = str(ref.get("card_key") or "")
        for strategy in strategies_for_method(card_key, method_cards, strategy_cards):
            group = groups.setdefault(strategy["card_key"], {"strategy": strategy, "methods": [], "step_keys": []})
            if not any(m.get("card_key") == card_key for m in group["methods"]):
                group["methods"].append({
                    "card_key": card_key,
                    "level": ref.get("level"),
                    "name": ref.get("name"),
                    "mark": ref.get("mark"),
                    "reading": ref.get("reading"),
                    "link": ref.get("link"),
                    "inherited": serves_inherited(method_cards, card_key),
                })
            if ref_key and ref_key not in group["step_keys"]:
                group["step_keys"].append(ref_key)
    ordered = sorted(
        groups.values(),
        key=lambda g: strategy_sort_key(strategy_cards.get(g["strategy"]["card_key"]) or {}),
    )
    return ordered


def table_rows(strategy_cards: Mapping[str, dict]) -> tuple[list[dict], list[dict]]:
    """攻略の表（§8）。``(rows, any_obstacle)``。

    ``rows`` は妨げの型ごと（``other`` を除く・語彙の順）に ``{obstacle_key, obstacle_name, obstacle_tell,
    strategies: [strategy_ref]}``。``any_obstacle`` は妨げが空のカードの参照の列。
    """
    cards = sorted(strategy_cards.values(), key=strategy_sort_key)
    rows: list[dict] = []
    for key, name, tell in vocab.OBSTACLE_KINDS:
        if key == vocab.OTHER:
            continue
        refs: list[dict] = []
        for row in cards:
            if key in (_attack_card(row).get("obstacles") or []):
                ref = strategy_ref(row)
                if ref is not None:
                    refs.append(ref)
        rows.append({"obstacle_key": key, "obstacle_name": name, "obstacle_tell": tell, "strategies": refs})
    any_obstacle = [
        ref for ref in (strategy_ref(row) for row in cards if not (_attack_card(row).get("obstacles") or []))
        if ref is not None
    ]
    return rows, any_obstacle


def iter_strategy_keys(strategy_cards: Mapping[str, dict]) -> Iterable[str]:
    return sorted(strategy_cards, key=lambda k: strategy_sort_key(strategy_cards[k]))


__all__ = [
    "alternatives_for_strategy",
    "effective_serves",
    "iter_strategy_keys",
    "method_ref",
    "methods_for_strategy",
    "reverse_lookup",
    "serves_inherited",
    "strategies_for_method",
    "strategy_ref",
    "strategy_sort_key",
    "table_rows",
]
