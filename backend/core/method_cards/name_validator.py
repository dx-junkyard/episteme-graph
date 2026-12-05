"""手法のカード — 名前のある手法の原案の機械検査（非 LLM・§22.4）。

設計: ``docs/features/method_cards_design.md`` §22.4。

- ``existing``: キーが渡した一覧にある / 根拠が材料の逐語。
- ``new``: 親の型がその族の語彙にある（空なら族のカードを親にする）/ 根拠が材料の逐語 / 名前と必須の欄
  （``one_line`` … ``breaks_when``）が ``schema`` を通る。**任意の欄**（別名・用語・前提）は項目ごとに検査し、
  通らない項目は落として残す（落とした事実を返す）。必須の欄が通らなければ原案を保存しない。
- ``none``: 何も保存しない（根拠は検査しない）。
- 内部 ID の形の語は ``schema._check_text`` が落とす。

FastAPI / LLM / DB を import しない純関数。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from core.method_cards import name_prompt, schema, vocab
from core.method_cards.kind_validator import normalize_space, quote_is_verbatim

REASON_UNKNOWN_DECISION = "decision が existing / new / none のどれでもありません。"
REASON_UNKNOWN_EXISTING = "既存のキーが渡した一覧にありません。"
REASON_QUOTE_NOT_VERBATIM = "根拠の引用が材料の逐語ではありません。"
REASON_UNKNOWN_KIND = "親の型がこの手順の族の型の一覧にありません。"
REASON_REQUIRED_FIELDS = "名前かカードの必須の欄が検査を通りませんでした。"
REASON_NO_NEW = "decision が new なのに原案がありません。"


def _parent_for(family: str, kind: Any) -> str | None:
    """親のキー（型のキー → ``kind:…`` / 空 → ``family:…``）。その族の語彙に無ければ ``None``。"""
    text = str(kind or "").strip()
    if not text:
        return vocab.card_key_for_family(family)
    if text.startswith(vocab.CARD_KEY_KIND_PREFIX):
        text = text[len(vocab.CARD_KEY_KIND_PREFIX):]
    candidates = [text] if "." in text else [f"{family}.{text}"]
    for key in candidates:
        row = vocab.kind_row(key)
        if row is not None and row[1] == family:
            return vocab.card_key_for_kind(row[0])
    return None


def _optional_items(items: Iterable[Any], check) -> tuple[list, bool]:
    out: list = []
    dropped = False
    for raw in items or []:
        try:
            value = check(raw)
        except ValueError:
            dropped = True
            continue
        if value and value not in out:
            out.append(value)
    return out, dropped


def validate_draft(raw: Mapping[str, Any] | None, material: Mapping[str, Any]) -> dict:
    """原案の検査。

    戻り値: ``{"ok": bool, "decision", "reason", "existing_key", "evidence_quote", "new": {name, aliases, body},
    "fields_dropped": bool}``。``ok=False`` なら何も保存しない。``new.body`` は ``validate_method_card_body`` を
    通った ``body.method_card``（``key`` は保存側が決めるため仮のキー ``named:d-…`` を入れてある）。
    """
    data = dict(raw or {})
    decision = str(data.get("decision") or "").strip()
    quote = normalize_space(data.get("evidence_quote"))
    result: dict[str, Any] = {
        "ok": False, "decision": decision, "reason": "", "existing_key": "", "evidence_quote": quote,
        "new": None, "fields_dropped": False,
    }
    if decision not in name_prompt.DECISIONS:
        result["reason"] = REASON_UNKNOWN_DECISION
        return result
    if decision == name_prompt.DECISION_NONE:
        result["ok"] = True
        return result
    if not quote_is_verbatim(quote, material.get("texts") or []):
        result["reason"] = REASON_QUOTE_NOT_VERBATIM
        return result
    if decision == name_prompt.DECISION_EXISTING:
        key = str(data.get("existing_key") or "").strip()
        keys = {str(item.get("key") or "") for item in material.get("catalog") or []}
        if key not in keys:
            result["reason"] = REASON_UNKNOWN_EXISTING
            return result
        result.update(ok=True, existing_key=key)
        return result

    new = data.get("new")
    if not isinstance(new, Mapping):
        result["reason"] = REASON_NO_NEW
        return result
    family = str(material.get("family") or "")
    parent = _parent_for(family, new.get("kind"))
    if parent is None:
        result["reason"] = REASON_UNKNOWN_KIND
        return result
    name = str(new.get("name") or "").strip()
    def _alias(item: Any) -> str:
        checked = schema.validate_aliases([item])
        return checked[0] if checked else ""

    aliases, aliases_dropped = _optional_items(new.get("aliases") or [], _alias)
    aliases = aliases[: schema.ALIASES_MAX_ITEMS]

    def _glossary(item: Any) -> dict | None:
        if not isinstance(item, Mapping):
            raise ValueError("glossary の形が違います")
        return schema.GlossaryItem.model_validate(
            {"term": item.get("term") or "", "gloss": item.get("gloss") or ""}
        ).model_dump()

    glossary, glossary_dropped = _optional_items(new.get("glossary") or [], _glossary)
    glossary = glossary[: schema.GLOSSARY_MAX_ITEMS]

    def _require(item: Any) -> str:
        return schema._check_text(str(item or ""), field="requires", limit=schema.REQUIRES_ITEM_MAX)

    requires, requires_dropped = _optional_items(new.get("requires") or [], _require)
    requires = requires[: schema.REQUIRES_MAX_ITEMS]

    card = {field: str(new.get(field) or "") for field in schema.TEXT_LIMITS}
    card["origin"] = schema.ORIGIN_AI_DRAFT
    body = {
        "key": vocab.card_key_for_named(vocab.draft_slug_for_name(name or "draft")),
        "level": vocab.LEVEL_NAMED,
        "family": family,
        "parent": parent,
        "card": card,
        "glossary": glossary,
        "requires": requires,
        "compare_with": [],
        "origin": schema.ORIGIN_AI_DRAFT,
    }
    try:
        schema.validate_card_name(vocab.LEVEL_NAMED, name)
        normalized = schema.validate_method_card_body(body)
    except ValueError:
        result["reason"] = REASON_REQUIRED_FIELDS
        return result
    result.update(
        ok=True,
        new={"name": name, "aliases": aliases, "body": normalized},
        fields_dropped=bool(aliases_dropped or glossary_dropped or requires_dropped),
    )
    return result


__all__ = [
    "REASON_QUOTE_NOT_VERBATIM",
    "REASON_REQUIRED_FIELDS",
    "REASON_UNKNOWN_DECISION",
    "REASON_UNKNOWN_EXISTING",
    "REASON_UNKNOWN_KIND",
    "validate_draft",
]
