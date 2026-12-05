"""手法のカードの同梱 JSON を見本から作る（§20.1）。

使い方（リポジトリのルートでも backend/ でもよい）::

    backend/.venv/bin/python backend/scripts/build_method_card_seed.py           # 書き出す
    backend/.venv/bin/python backend/scripts/build_method_card_seed.py --check   # 書き出さず差分だけ見る（差があれば exit 1）

入力: ``docs/features/samples/method_cards/cards_src/family.json`` と ``kinds_*.json``（族 12 + 型 33）、
``named_*.json``（名前のある手法の原案 60・Phase 3 = §22.1）。
出力: ``backend/library_common/method_cards.json``（45 件）と ``backend/library_common/method_cards_named.json``（60 件）。
**手で二重管理しない** — カードの文言を変えるときは見本の ``cards_src`` を直してこのスクリプトを流す。

1 件の形::

    {"seed_key": "mc|family|approximates" | "mc|kind|approximates.truncate_order",
     "review_status": "candidate", "entry_type": "method", "name", "summary"(= one_line),
     "body": {"method_card": {"key", "level", "family", "parent", "card", "glossary", "requires", "intent"}}}

- ``examples``（論文での例）は入れない（論文での使われ方は §6.4 の読み時の組み立て）。
- 名前のある手法（``named_*.json``）は別のファイル ``method_cards_named.json`` に書く（§22.1）。``seed_key`` は
  ``mc|named|{slug}``・候補で入る（凍結しない）。``aliases`` は ``library_entries.aliases``、``compare_with`` は
  ``body.method_card`` に ``[{key, line}]`` の形で入れる。``examples`` は入れない。
- 検査は ``core.method_cards.schema``（字数の上限・内部 ID・絵の部品の検査）と、見本の ``sketch_contract.json``
  （下絵の欄と選択肢）。1 件でも通らなければ書き出さずに exit 1。
- 並び: 族のカード（``ICON_FAMILIES`` の順）→ 型のカード（``METHOD_KINDS`` の順）。
- 攻略の型のライブラリの欄（``attack_pattern_library_design.md`` §6）: ``docs/features/samples/attack_patterns/cards/
  method_tags.json``（``{"<card_key>": {"concession": "<key>", "serves": ["strategy:<slug>", ...]}}``・card_key は
  ``kind:…`` / ``named:…``）があれば ``body.method_card`` の ``concession`` / ``serves`` に合流する。無ければ欄なしで作る。
  ``concession == "nothing"`` のカードの ``loses`` が「何も失われない」で始まらないもの・同梱の攻略の型に無い ``serves``・
  どのカードにも当たらないタグのキーは**警告**として列挙する（書き出しは止めない。固定は同梱 JSON のテスト）。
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
NAMED_SOURCE_FILES = ("named_1.json", "named_2.json", "named_3.json", "named_4.json")
TAGS = ROOT / "docs" / "features" / "samples" / "attack_patterns" / "cards" / "method_tags.json"
ATTACK_SEED = BACKEND / "library_common" / "attack_cards.json"
#: ``concession == "nothing"`` の手法のカードの ``loses`` の書き出し（§6）。
NOTHING_LOSES_PREFIX = "何も失われない"
OUTPUT = BACKEND / "library_common" / "method_cards.json"
NAMED_OUTPUT = BACKEND / "library_common" / "method_cards_named.json"


def _load_sources(files: tuple[str, ...] = SOURCE_FILES) -> list[dict]:
    cards: list[dict] = []
    for name in files:
        data = json.loads((SAMPLES / "cards_src" / name).read_text(encoding="utf-8"))
        cards.extend(data if isinstance(data, list) else data.get("cards", []))
    return cards


def _load_tags(path: Path | None = None) -> dict[str, dict]:
    """手法のカードのタグ（``concession`` / ``serves``）。ファイルが無ければ空。"""
    target = path or TAGS
    if not target.exists():
        return {}
    data = json.loads(target.read_text(encoding="utf-8"))
    return {str(k): v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _apply_tags(key: str, body: dict, tags: dict[str, dict]) -> None:
    tag = tags.get(key)
    if not tag:
        return
    if tag.get("concession"):
        body["concession"] = str(tag["concession"])
    if tag.get("serves"):
        body["serves"] = [str(x) for x in tag["serves"]]


def tag_warnings(entries: list[dict], tags: dict[str, dict]) -> list[str]:
    """タグの警告（書き出しは止めない）: nothing と loses の食い違い・同梱に無い攻略の型・当たらないキー。"""
    warnings: list[str] = []
    strategy_keys: set[str] = set()
    if ATTACK_SEED.exists():
        for item in json.loads(ATTACK_SEED.read_text(encoding="utf-8")):
            strategy_keys.add(str(((item.get("body") or {}).get("attack_card") or {}).get("key") or ""))
    card_keys: set[str] = set()
    for entry in entries:
        method_card = (entry.get("body") or {}).get("method_card") or {}
        key = str(method_card.get("key") or "")
        card_keys.add(key)
        loses = str((method_card.get("card") or {}).get("loses") or "")
        if method_card.get("concession") == "nothing" and not loses.startswith(NOTHING_LOSES_PREFIX):
            warnings.append(f"{key}: concession が nothing だが loses が「{NOTHING_LOSES_PREFIX}」で始まらない")
        for target in method_card.get("serves") or []:
            if strategy_keys and target not in strategy_keys:
                warnings.append(f"{key}: serves の攻略の型が同梱に無い: {target}")
    for key in tags:
        if key not in card_keys:
            warnings.append(f"{key}: タグのキーに当たるカードが無い")
    return warnings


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


def build_entries(tags: dict[str, dict] | None = None) -> tuple[list[dict], list[str]]:
    """見本 → 同梱エントリの列。``(entries, problems)``。``tags`` 省略時は ``method_tags.json`` を読む。"""
    tags = _load_tags() if tags is None else tags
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
        _apply_tags(key, body, tags)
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


def _compare_with(raw: object) -> list[dict]:
    """``compare_with`` を ``[{key, line}]`` にそろえる（文字列だけの項目は ``line=""``）。"""
    out: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str):
            out.append({"key": item, "line": ""})
        elif isinstance(item, dict):
            out.append({"key": str(item.get("key") or ""), "line": str(item.get("line") or "")})
    return out


def build_named_entries(tags: dict[str, dict] | None = None) -> tuple[list[dict], list[str]]:
    """見本の名前のある手法 → 同梱エントリの列（§22.1）。``(entries, problems)``。"""
    tags = _load_tags() if tags is None else tags
    contract = _sketch_contract()
    problems: list[str] = []
    entries: list[dict] = []
    seen: set[str] = set()
    sources = _load_sources(NAMED_SOURCE_FILES)
    named_keys = {str(src.get("key") or "") for src in sources}
    for src in sources:
        key = str(src.get("key") or "")
        if str(src.get("level") or "") != vocab.LEVEL_NAMED:
            problems.append(f"{key}: level が named ではない")
            continue
        if key in seen:
            problems.append(f"{key}: キーが重複")
            continue
        seen.add(key)
        card = dict(src.get("card") or {})
        card["origin"] = card.get("origin") or schema.ORIGIN_BUNDLED
        compare_with = _compare_with(src.get("compare_with"))
        for item in compare_with:
            target = item["key"]
            if target.startswith(vocab.CARD_KEY_NAMED_PREFIX) and target not in named_keys:
                problems.append(f"{key}: compare_with の相手が見本に無い: {target}")
        body = {
            "key": key,
            "level": vocab.LEVEL_NAMED,
            "family": str(src.get("family") or ""),
            "parent": str(src.get("parent") or ""),
            "card": card,
            "glossary": src.get("glossary") or [],
            "requires": src.get("requires") or [],
            "compare_with": compare_with,
            "intent": src.get("intent") or {"must": [], "not": []},
        }
        _apply_tags(key, body, tags)
        name = str(src.get("name") or "")
        try:
            schema.validate_card_name(vocab.LEVEL_NAMED, name)
            aliases = schema.validate_aliases(src.get("aliases") or [])
            normalized = schema.validate_method_card_body(body)
        except ValueError as exc:
            problems.append(f"{key}: {str(exc)[:300]}")
            continue
        problems.extend(_check_sketch_contract(key, card.get("sketch"), contract))
        entries.append({
            "seed_key": vocab.seed_key_for(key),
            "review_status": "candidate",
            "entry_type": "method",
            "name": name,
            "aliases": aliases,
            "summary": normalized["card"]["one_line"],
            "body": {"method_card": normalized},
        })
    return entries, problems


def render(entries: list[dict]) -> str:
    return json.dumps(entries, ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str]) -> int:
    tags = _load_tags()
    entries, problems = build_entries(tags)
    named, named_problems = build_named_entries(tags)
    problems = problems + named_problems
    for warning in tag_warnings(entries + named, tags):
        print(" ! 警告:", warning, file=sys.stderr)
    if problems:
        for p in problems:
            print(" -", p, file=sys.stderr)
        return 1
    outputs = ((OUTPUT, render(entries), len(entries)), (NAMED_OUTPUT, render(named), len(named)))
    if "--check" in argv:
        ok = True
        for path, text, count in outputs:
            current = path.read_text(encoding="utf-8") if path.exists() else ""
            if current != text:
                print(f"{path.name} が見本と一致しません（スクリプトを流して書き出してください）", file=sys.stderr)
                ok = False
            else:
                print(f"ok: {path.name} {count} cards")
        return 0 if ok else 1
    for path, text, count in outputs:
        path.write_text(text, encoding="utf-8")
        print(f"wrote {count} cards -> {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
