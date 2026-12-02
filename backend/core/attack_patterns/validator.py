"""攻略の型のライブラリ — 攻略の読み取りの機械検査（項目単位・非 LLM・§7.4）。

設計: ``docs/features/attack_pattern_library_design.md`` §7.4。

- 語彙外の妨げの型 → ``other`` に倒して保存する（AK1・捨てない）。
- 材料に無い持ち手 → その持ち手だけ捨てる（候補に無い持ち手は捨てる）。種別違い（P の欄に L など）も捨てる。
- 妨げの文・手放した文・手順のどれも 0 個 → その項目を落とす（根拠の無い読み取りを保存しない）。
- 攻略の型の「主に効く妨げ」と項目の妨げの型の食い違いでは落とさない（§18 の実測）。
- 同じ ``reading_key`` の 2 つ目は落とす。
- 手放すものの型は語彙外なら空（= カードの手放すもの）。

1 件の不備で全体を落とさない。FastAPI / LLM / DB を import しない純関数。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from core.attack_patterns import readings_store, vocab
from core.attack_patterns.material import (
    HANDLE_CONCESSION,
    HANDLE_OBSTACLE,
    HANDLE_STEP,
    HANDLE_STRATEGY,
)

REASON_NO_GROUNDS = "妨げの文・手放した文・手順のどれにも、材料の持ち手がありません。"
REASON_DUPLICATE = "同じ妨げの文と攻略の型の読み取りが 2 つ目です。"
REASON_NOT_AN_OBJECT = "読み取りの形が違います。"

DROPPED_HANDLE_UNKNOWN = "材料に無い持ち手です。"
DROPPED_HANDLE_WRONG_KIND = "その欄の種別の持ち手ではありません。"
DROPPED_OVER_LIMIT = "欄の上限を超えた持ち手です。"


def _handle_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _pick(
    raw_handles: list[str],
    handles: Mapping[str, Mapping[str, Any]],
    prefix: str,
    limit: int,
    dropped: list[dict],
) -> list[dict]:
    picked: list[dict] = []
    for handle in raw_handles:
        info = handles.get(handle)
        if info is None:
            dropped.append({"handle": handle, "reason": DROPPED_HANDLE_UNKNOWN})
            continue
        if not handle.startswith(prefix):
            dropped.append({"handle": handle, "reason": DROPPED_HANDLE_WRONG_KIND})
            continue
        if len(picked) >= limit:
            dropped.append({"handle": handle, "reason": DROPPED_OVER_LIMIT})
            continue
        picked.append(info)
    return picked


def validate_readings(
    items: Iterable[Any],
    material: Mapping[str, Any],
    *,
    document_id: Any,
) -> tuple[list[dict], list[dict], list[dict]]:
    """``(通った項目, 落ちた項目, 捨てた持ち手)``。

    通った項目 = ``{obstacle_kind, obstacle_kind_coerced, obstacle_claim_keys, concession_claim_keys, step_keys,
    strategy_key, strategy_entry_id, concession_kind, about_entry_ids, reading_key}``。
    落ちた項目 = ``{index, reason}``。捨てた持ち手 = ``{index, handle, reason}``。
    """
    handles: Mapping[str, Mapping[str, Any]] = material.get("handles") or {}
    accepted: list[dict] = []
    dropped_items: list[dict] = []
    dropped_handles: list[dict] = []
    seen: set[str] = set()
    for index, raw in enumerate(items or []):
        if not isinstance(raw, Mapping):
            dropped_items.append({"index": index, "reason": REASON_NOT_AN_OBJECT})
            continue
        local: list[dict] = []
        kind_raw = str(raw.get("obstacle_kind") or "").strip()
        obstacle_kind = readings_store.normalize_obstacle_kind(kind_raw)
        obstacle = _pick(_handle_list(raw.get("obstacle")), handles, HANDLE_OBSTACLE,
                         readings_store.OBSTACLE_CLAIMS_MAX, local)
        concessions = _pick(_handle_list(raw.get("concessions")), handles, HANDLE_CONCESSION,
                            readings_store.CONCESSION_CLAIMS_MAX, local)
        steps = _pick(_handle_list(raw.get("steps")), handles, HANDLE_STEP, readings_store.STEPS_MAX, local)
        strategy_handles = _handle_list(raw.get("strategy"))[:1]
        strategy = _pick(strategy_handles, handles, HANDLE_STRATEGY, 1, local)
        dropped_handles.extend({"index": index, **d} for d in local)
        if not (obstacle or concessions or steps):
            dropped_items.append({"index": index, "reason": REASON_NO_GROUNDS})
            continue
        strategy_key = str(strategy[0].get("card_key") or "") if strategy else ""
        obstacle_keys = [str(o["stable_key"]) for o in obstacle]
        key = readings_store.reading_key(document_id, obstacle_kind, obstacle_keys, strategy_key)
        if key in seen:
            dropped_items.append({"index": index, "reason": REASON_DUPLICATE})
            continue
        seen.add(key)
        about: list[str] = []
        for o in obstacle:
            for entry_id in o.get("about_entry_ids") or []:
                if entry_id not in about and len(about) < readings_store.ABOUT_MAX:
                    about.append(entry_id)
        accepted.append({
            "obstacle_kind": obstacle_kind,
            "obstacle_kind_coerced": kind_raw != obstacle_kind,
            "obstacle_claim_keys": obstacle_keys,
            "concession_claim_keys": [str(c["stable_key"]) for c in concessions],
            "step_keys": [str(s["stable_key"]) for s in steps],
            "strategy_key": strategy_key,
            "strategy_entry_id": (str(strategy[0].get("entry_id") or "") or None) if strategy else None,
            "concession_kind": readings_store.normalize_concession_kind(raw.get("concession_kind")),
            "about_entry_ids": about,
            "reading_key": key,
        })
    return accepted, dropped_items, dropped_handles


def is_vocab_obstacle(key: Any) -> bool:
    return vocab.obstacle_row(key) is not None


__all__ = [
    "DROPPED_HANDLE_UNKNOWN",
    "DROPPED_HANDLE_WRONG_KIND",
    "DROPPED_OVER_LIMIT",
    "REASON_DUPLICATE",
    "REASON_NOT_AN_OBJECT",
    "REASON_NO_GROUNDS",
    "is_vocab_obstacle",
    "validate_readings",
]
