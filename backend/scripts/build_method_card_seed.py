"""手法のカードの同梱 JSON を見本から作る（§20.1）。

使い方（リポジトリのルートでも backend/ でもよい）::

    backend/.venv/bin/python backend/scripts/build_method_card_seed.py           # 書き出す
    backend/.venv/bin/python backend/scripts/build_method_card_seed.py --check   # 書き出さず差分だけ見る（差があれば exit 1）

入力: ``docs/features/samples/method_cards/cards_src/family.json`` と ``kinds_*.json``（族 12 + 型 33）。
出力: ``backend/library_common/method_cards.json``（45 件）。**手で二重管理しない** — カードの文言を変えるときは
見本の ``cards_src`` を直してこのスクリプトを流す。

1 件の形::

    {"seed_key": "mc|family|approximates" | "mc|kind|approximates.truncate_order",
     "review_status": "candidate", "entry_type": "method", "name", "summary"(= one_line),
     "body": {"method_card": {"key", "level", "family", "parent", "card", "glossary", "requires", "intent"}}}

- ``examples``（論文での例）は入れない（論文での使われ方は §6.4 の読み時の組み立て）。
- 名前のある手法（``named_*.json``）は入れない（§12.2・O-6 従属）。
- 検査は ``core.method_cards.schema``（字数の上限・内部 ID・絵の部品の検査）と、見本の ``sketch_contract.json``
  （下絵の欄と選択肢）。1 件でも通らなければ書き出さずに exit 1。
- 並び: 族のカード（``ICON_FAMILIES`` の順）→ 型のカード（``METHOD_KINDS`` の順）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import schema, vocab  # noqa: E402
from core.theory_modules.schema import ICON_FAMILIES, icon_group_for_family  # noqa: E402

SAMPLES = ROOT / "docs" / "features" / "samples" / "method_cards"
SOURCE_FILES = ("family.json", "kinds_a.json", "kinds_b.json", "kinds_c.json")
OUTPUT = BACKEND / "library_common" / "method_cards.json"


def _load_sources() -> list[dict]:
    cards: list[dict] = []
    for name in SOURCE_FILES:
        data = json.loads((SAMPLES / "cards_src" / name).read_text(encoding="utf-8"))
        cards.extend(data if isinstance(data, list) else data.get("cards", []))
    return cards


def _sketch_contract() -> dict[str, dict]:
    data = json.loads((SAMPLES / "sketch_contract.json").read_text(encoding="utf-8"))
    return {t["type"]: t for t in data.get("types", [])}


def _check_sketch_contract(key: str, sketch: dict | None, contract: dict[str, dict]) -> list[str]:
    if not sketch:
        return []
    problems: list[str] = []
    spec = contract.get(str(sketch.get("type") or ""))
    if spec is None:
        return [f"{key}: 下絵の型が契約に無い: {sketch.get('type')}"]
    for slot in (sketch.get("labels") or {}):
        if slot not in spec.get("slots", {}):
            problems.append(f"{key}: 下絵 {sketch['type']} に無い欄: {slot}")
    for option, value in (sketch.get("options") or {}).items():
        if value not in (spec.get("options") or {}).get(option, []):
            problems.append(f"{key}: 下絵の選択肢が不正: {option}={value}")
    return problems


def build_entries() -> tuple[list[dict], list[str]]:
    """見本 → 同梱エントリの列。``(entries, problems)``。"""
    contract = _sketch_contract()
    problems: list[str] = []
    by_key: dict[str, dict] = {}
    for src in _load_sources():
        key = str(src.get("key") or "")
        level = str(src.get("level") or "")
        if level not in vocab.LEVELS:
            continue  # 名前のある手法は Phase 1 の同梱に入れない
        if key in by_key:
            problems.append(f"{key}: キーが重複")
            continue
        family = str(src.get("family") or "")
        card = dict(src.get("card") or {})
        card["origin"] = card.get("origin") or schema.ORIGIN_BUNDLED
        if level == vocab.LEVEL_FAMILY:
            parent = "group:" + str(icon_group_for_family(family) or "other")
        else:
            parent = vocab.card_key_for_family(family)
        body = {
            "key": key,
            "level": level,
            "family": family,
            "parent": parent,
            "card": card,
            "glossary": src.get("glossary") or [],
            "requires": src.get("requires") or [],
            "intent": src.get("intent") or {"must": [], "not": []},
        }
        name = str(src.get("name") or "")
        try:
            schema.validate_card_name(level, name)
            normalized = schema.validate_method_card_body(body)
        except ValueError as exc:
            problems.append(f"{key}: {str(exc)[:300]}")
            continue
        problems.extend(_check_sketch_contract(key, card.get("sketch"), contract))
        if level == vocab.LEVEL_KIND:
            row = vocab.kind_row(key.split(":", 1)[1])
            if row is not None and row[2] != name:
                problems.append(f"{key}: 型の名前が語彙と違う（語彙: {row[2]}）")
        by_key[key] = {
            "seed_key": vocab.seed_key_for(key),
            "review_status": "candidate",
            "entry_type": "method",
            "name": name,
            "summary": normalized["card"]["one_line"],
            "body": {"method_card": normalized},
        }

    order = [vocab.card_key_for_family(fam) for fam, _verb in ICON_FAMILIES]
    order += [vocab.card_key_for_kind(k) for k in vocab.kind_keys()]
    missing = [k for k in order if k not in by_key]
    if missing:
        problems.append(f"見本に無いカード: {missing}")
    extra = [k for k in by_key if k not in order]
    if extra:
        problems.append(f"語彙に無いカード: {extra}")
    return [by_key[k] for k in order if k in by_key], problems


def render(entries: list[dict]) -> str:
    return json.dumps(entries, ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str]) -> int:
    entries, problems = build_entries()
    if problems:
        for p in problems:
            print(" -", p, file=sys.stderr)
        return 1
    text = render(entries)
    if "--check" in argv:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != text:
            print("method_cards.json が見本と一致しません（スクリプトを流して書き出してください）", file=sys.stderr)
            return 1
        print(f"ok: {len(entries)} cards")
        return 0
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"wrote {len(entries)} cards -> {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
