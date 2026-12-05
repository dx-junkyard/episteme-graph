"""攻略の型のカードの同梱 JSON を原案から作る（§5.1 / §5.2）。

使い方（リポジトリのルートでも backend/ でもよい）::

    backend/.venv/bin/python backend/scripts/build_attack_card_seed.py           # 書き出す
    backend/.venv/bin/python backend/scripts/build_attack_card_seed.py --check   # 書き出さず差分だけ見る（差があれば exit 1）

入力: ``docs/features/samples/attack_patterns/cards/attack_cards_draft.json``（原案 23 枚・§18.9）。
出力: ``backend/library_common/attack_cards.json``。**手で二重管理しない** — 文言を変えるときは原案を直してこのスクリプトを流す。

1 件の形::

    {"seed_key": "ak|{slug}", "review_status": "candidate", "entry_type": "strategy", "name", "summary"(= move_line),
     "body": {"attack_card": {"key": "strategy:{slug}", "obstacles", "concession", "concession_varies",
                              "move_line", "pays_line", "tell_line", "fails_when", "origin", "intent"}}}

- 候補で取り込み、凍結しない（同梱の原案は AI の原案で、人の専門家は見ていない — §18.9）。
- 検査は ``core.attack_patterns.schema``。1 件でも通らなければ書き出さずに exit 1。並びは原案の順。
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

from core.attack_patterns import schema, vocab  # noqa: E402

DRAFT = ROOT / "docs" / "features" / "samples" / "attack_patterns" / "cards" / "attack_cards_draft.json"
OUTPUT = BACKEND / "library_common" / "attack_cards.json"


def build_entries() -> tuple[list[dict], list[str]]:
    """原案 → 同梱エントリの列。``(entries, problems)``。"""
    data = json.loads(DRAFT.read_text(encoding="utf-8"))
    items = data if isinstance(data, list) else data.get("cards", [])
    problems: list[str] = []
    entries: list[dict] = []
    seen: set[str] = set()
    for item in items:
        body = dict(((item.get("body") or {}).get("attack_card")) or {})
        key = str(body.get("key") or "")
        if key in seen:
            problems.append(f"{key}: キーが重複")
            continue
        seen.add(key)
        body["origin"] = body.get("origin") or schema.ORIGIN_BUNDLED
        name = str(item.get("name") or "")
        try:
            schema.validate_card_name(name)
            normalized = schema.validate_attack_card_body(body)
        except ValueError as exc:
            problems.append(f"{key}: {str(exc)[:300]}")
            continue
        seed_key = vocab.seed_key_for(key)
        if str(item.get("seed_key") or seed_key) != seed_key:
            problems.append(f"{key}: seed_key がキーと合いません（期待: {seed_key}）")
        entries.append({
            "seed_key": seed_key,
            "review_status": "candidate",
            "entry_type": vocab.ENTRY_TYPE,
            "name": name,
            "summary": normalized["move_line"],
            "body": {"attack_card": normalized},
        })
    return entries, problems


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
            print(f"{OUTPUT.name} が原案と一致しません（スクリプトを流して書き出してください）", file=sys.stderr)
            return 1
        print(f"ok: {OUTPUT.name} {len(entries)} cards")
        return 0
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"wrote {len(entries)} cards -> {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
