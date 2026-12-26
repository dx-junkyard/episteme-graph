"""手法のカード — 下絵の契約の読み口と、契約による検査（§24 SK1 / SK4）。

設計: ``docs/features/method_cards_design.md`` §24。

- 契約の正本は同じディレクトリの ``sketch_contract.json``（型ごとの 名前 ``label``・描かれるもの ``draws``・
  いつ使うか ``use_when``・欄 ``slots``・欄の種類 ``slot_kinds``・配列の要素の語 ``slot_values``・選択肢 ``options``）。
  見本フォルダに写しを置かない（SK1）。
- ``schema.SKETCH_TYPES`` はここの :func:`sketch_type_names` から導く。
- :func:`sketch_problems` が契約による検査の 1 箇所（SK4）。``schema.Sketch`` がこれを呼び、同梱の組み立て
  （``backend/scripts/build_method_card_seed.py``）・教員の編集・AI の原案の保存が同じ検査を通る。読み時には呼ばない。
- 下絵の文字の欄の字数の上限もここが正本（``schema`` は再エクスポート・目録 ``sketch_catalog`` も読む）。

``core.method_cards.schema`` を import しない（``sketch_catalog`` → ここ、``schema`` → ここ、の向きだけにして循環を作らない）。
FastAPI / sqlalchemy / pydantic / LLM を import しない。
"""

from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

CONTRACT_PATH = Path(__file__).with_name("sketch_contract.json")

#: 欄の種類（``slot_kinds`` に書かれない欄は文字の欄）。
SLOT_KIND_TEXT = "text"
SLOT_KIND_LIST = "list"
SLOT_KIND_INTEGER = "integer"
SLOT_KINDS: tuple[str, ...] = (SLOT_KIND_TEXT, SLOT_KIND_LIST, SLOT_KIND_INTEGER)

#: 下絵の文字の欄の上限の字数（数式 ``$…$`` を含むときは長めを許す）。
SKETCH_LABEL_MAX = 18
SKETCH_LABEL_MATH_MAX = 40


@lru_cache(maxsize=1)
def _load() -> dict:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def load_contract() -> dict:
    """契約の全体（深いコピー。呼び出し側が書き換えてもキャッシュは変わらない）。"""
    return copy.deepcopy(_load())


def contract_types() -> dict[str, dict]:
    """``{type: 型の契約}``（契約の並び順・深いコピー）。"""
    return {t["type"]: t for t in load_contract().get("types", []) if isinstance(t, dict) and t.get("type")}


def sketch_type_names() -> tuple[str, ...]:
    """下絵の型の名前（契約の並び順）。"""
    return tuple(str(t["type"]) for t in _load().get("types", []) if isinstance(t, dict) and t.get("type"))


def slot_kind(spec: Mapping[str, Any], slot: str) -> str:
    """欄の種類（``text`` / ``list`` / ``integer``）。``slot_kinds`` に無ければ ``text``。"""
    kinds = spec.get("slot_kinds") if isinstance(spec.get("slot_kinds"), Mapping) else {}
    return str(kinds.get(slot) or SLOT_KIND_TEXT)


def sketch_problems(sketch_type: Any, labels: Any, options: Any) -> list[str]:
    """契約による検査。問題の文の列（空なら通る）。

    - 型が契約に無い / 型に無い欄 / 欄の種類が違う（文字の欄に配列・配列の欄に文字・整数の欄に整数でない値）/
      配列の要素が語彙外（``slot_values``）/ 配列の個数が範囲外（``slot_counts``）/ 整数が範囲外（``slot_ranges``）/
      型に無い選択肢 / 選択肢の値が語彙外。
    - 字数・内部 ID の形の検査は ``schema.Sketch`` 側（文字の中身の規則）。
    """
    spec = _load_type(sketch_type)
    if spec is None:
        return [f"下絵の型が契約に無い: {sketch_type}"]
    problems: list[str] = []
    slots = spec.get("slots") if isinstance(spec.get("slots"), Mapping) else {}
    values = spec.get("slot_values") if isinstance(spec.get("slot_values"), Mapping) else {}
    if labels is not None and not isinstance(labels, Mapping):
        problems.append("下絵の labels は欄の名前 → 値の形にしてください")
        labels = {}
    for slot, value in (labels or {}).items():
        if slot not in slots:
            problems.append(f"下絵 {sketch_type} に無い欄: {slot}")
            continue
        kind = slot_kind(spec, slot)
        if kind == SLOT_KIND_LIST:
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                problems.append(f"下絵 {sketch_type} の欄 {slot} は文字の配列にしてください")
                continue
            allowed = values.get(slot)
            if isinstance(allowed, list):
                for item in value:
                    if item not in allowed:
                        problems.append(f"下絵 {sketch_type} の欄 {slot} の語が語彙に無い: {item}")
            bounds = _bounds(spec.get("slot_counts"), slot, labels)
            if bounds is not None and not (bounds[0] <= len(value) <= bounds[1]):
                problems.append(f"下絵 {sketch_type} の欄 {slot} の個数は {bounds[0]}〜{bounds[1]} にしてください")
        elif kind == SLOT_KIND_INTEGER:
            if isinstance(value, bool) or not isinstance(value, int):
                problems.append(f"下絵 {sketch_type} の欄 {slot} は整数にしてください")
                continue
            bounds = _bounds(spec.get("slot_ranges"), slot, labels)
            if bounds is not None and not (bounds[0] <= value <= bounds[1]):
                problems.append(f"下絵 {sketch_type} の欄 {slot} は {bounds[0]}〜{bounds[1]} にしてください")
        elif not isinstance(value, str):
            problems.append(f"下絵 {sketch_type} の欄 {slot} は文字にしてください")
    contract_options = spec.get("options") if isinstance(spec.get("options"), Mapping) else {}
    if options is not None and not isinstance(options, Mapping):
        problems.append("下絵の options は選択肢の名前 → 値の形にしてください")
        options = {}
    for option, value in (options or {}).items():
        if option not in contract_options:
            problems.append(f"下絵 {sketch_type} に無い選択肢: {option}")
            continue
        if value not in (contract_options.get(option) or []):
            problems.append(f"下絵の選択肢が不正: {option}={value}")
    return problems


def _bound_value(raw: Any, labels: Mapping[str, Any]) -> int | None:
    """範囲の端の値。整数 / 「欄の名前」/「欄の名前-1」（その配列の個数）/ 「整数-文字の欄の名前」（その欄が埋まれば整数 − 1）/
    名前の配列（個数の小さいほう）。

    参照先の配列が無いときは ``None``（その端は検査しない）。"""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, list):
        found = [v for v in (_bound_value(r, labels) for r in raw) if v is not None]
        return min(found) if found else None
    if isinstance(raw, str):
        # 「整数-欄の名前」: その文字の欄が埋まっていれば整数 − 1（右辺の札など、同じ列に並ぶ別の札が 1 つ増えるとき）
        m = re.fullmatch(r"(\d+)-([A-Za-z_]+)", raw)
        if m:
            other = labels.get(m.group(2))
            filled = isinstance(other, str) and other.strip() != ""
            return int(m.group(1)) - (1 if filled else 0)
        name, offset = raw, 0
        if "-" in raw:
            name, _, tail = raw.partition("-")
            offset = -int(tail) if tail.isdigit() else 0
        ref = labels.get(name)
        return len(ref) + offset if isinstance(ref, list) else None
    return None


def _bounds(table: Any, slot: str, labels: Mapping[str, Any]) -> tuple[int, int] | None:
    """``slot_counts`` / ``slot_ranges`` の 1 欄の ``(最小, 最大)``。宣言が無ければ ``None``。"""
    if not isinstance(table, Mapping) or slot not in table:
        return None
    pair = table.get(slot)
    if not isinstance(pair, list) or len(pair) != 2:
        return None
    lo = _bound_value(pair[0], labels)
    hi = _bound_value(pair[1], labels)
    lo = 0 if lo is None else lo
    hi = 10**6 if hi is None else hi
    return lo, hi


def _load_type(sketch_type: Any) -> dict | None:
    for t in _load().get("types", []):
        if isinstance(t, dict) and t.get("type") == sketch_type:
            return t
    return None


__all__ = [
    "CONTRACT_PATH",
    "SKETCH_LABEL_MATH_MAX",
    "SKETCH_LABEL_MAX",
    "SLOT_KINDS",
    "SLOT_KIND_INTEGER",
    "SLOT_KIND_LIST",
    "SLOT_KIND_TEXT",
    "contract_types",
    "load_contract",
    "sketch_problems",
    "sketch_type_names",
    "slot_kind",
]
