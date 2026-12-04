"""手法のカード — DTO の組み立て（§8.1 / §20.2）。

設計: ``docs/features/method_cards_design.md`` §6（中身）/ §6.4（この論文での使われ方）/ §20.2。

- ``build_card_dto(cards, card_key)``: 欄・兄弟（同じ親・同じ段の ``contrast_line`` を読み時に並べる — 対ごとの比較文を
  保存しない）・出所ラベル・``glossary``・``requires``。**``intent`` は DTO に出さない**（画面に出さない欄）。
- ``build_step_context(material)``: §6.4 のうち 入力の式 → 出力の式 と逐語根拠（2 件まで）。材料が無い項目は事実文
  （推定で埋めない = MC4）。解析が書いた前提の要約文は出さない（引用の枠には逐語根拠だけ）。
- ``build_catalog(cards)``: 系統 → 族 → 型 → 名前のある手法の一望（参照は ``resolve.py`` を通す）。
- 名前のある手法のカード（§22.3）: 道筋「系統 › 族 › 型」・親の参照・別名・比較の相手（``compare_with`` があれば
  それ、無ければ同じ親の兄弟）。``method_link_dto``: 手順の結び付けの DTO。
- 数を出さない（MC7）。式の LaTeX は ``step_formulas`` / 一般の形は ``general_form`` / 絵は ``sketch`` ``picture``
  の配下に置き、``display_projection.VERBATIM_KEYS`` で書き換えを止める。

FastAPI / sqlalchemy / LLM を import しない純関数。入力を mutate しない。
"""

from __future__ import annotations

import copy
from typing import Any, Mapping

from core.method_cards import resolve, schema, vocab

#: 画面に出さない欄（DTO から必ず落とす）。
HIDDEN_KEYS: frozenset[str] = frozenset({"intent"})

_CARD_TEXT_FIELDS: tuple[str, ...] = (
    "one_line", "contrast_line", "keeps", "loses", "use_when", "breaks_when",
)


def _group_of(family: str) -> tuple[str, str]:
    from core.theory_modules.schema import ICON_GROUPS

    for group, label, families in ICON_GROUPS:
        if family in families:
            return group, label
    return "", ""


def _family_label(family: str) -> str:
    from core.theory_modules.schema import icon_family_label

    return icon_family_label(family)


def _ref_for_card_key(card_key: str, cards: Mapping[str, dict] | None = None) -> dict | None:
    """カードのキー → 参照。名前のある手法は取り込まれているときだけ（``cards`` から名前を引く）。"""
    parsed = vocab.parse_card_key(card_key)
    if parsed is None:
        return None
    level, rest = parsed
    if level == vocab.LEVEL_FAMILY:
        return resolve.card_ref_for_family(rest)
    if level == vocab.LEVEL_NAMED:
        return resolve.card_ref_for_named((cards or {}).get(card_key))
    return resolve.card_ref_for_kind(rest)


def _family_of_card_key(card_key: str, cards: Mapping[str, dict] | None = None) -> str:
    parsed = vocab.parse_card_key(card_key)
    if parsed is None:
        return ""
    level, rest = parsed
    if level == vocab.LEVEL_FAMILY:
        return rest
    if level == vocab.LEVEL_NAMED:
        row = (cards or {}).get(card_key) or {}
        return str((row.get("method_card") or {}).get("family") or "")
    row = vocab.kind_row(rest)
    return row[1] if row else ""


def unavailable_dto(card_key: str, fact: str | None = None) -> dict:
    ref = _ref_for_card_key(card_key)
    return {
        "available": False,
        "card_key": str(card_key or ""),
        "card_ref": ref,
        "facts": [fact or (schema.FACT_CARD_UNAVAILABLE if ref else schema.FACT_CARD_KEY_UNKNOWN)],
    }


def _siblings(cards: Mapping[str, dict], card_key: str, level: str, family: str) -> list[dict]:
    """同じ親・同じ段のカード（自分を含む・語彙の順）。``contrast_line`` を並べる。"""
    if level == vocab.LEVEL_FAMILY:
        from core.theory_modules.schema import ICON_GROUPS

        keys: list[str] = []
        for _group, _label, families in ICON_GROUPS:
            if family in families:
                keys = [vocab.card_key_for_family(f) for f in families]
                break
    else:
        keys = [vocab.card_key_for_kind(row[0]) for row in vocab.kinds_of_family(family)]
    out: list[dict] = []
    for key in keys:
        row = cards.get(key)
        ref = _ref_for_card_key(key)
        if row is None or ref is None:
            continue
        card = (row.get("method_card") or {}).get("card") or {}
        out.append({
            **ref,
            "contrast_line": str(card.get("contrast_line") or ""),
            "is_self": key == card_key,
        })
    return out


def _children(cards: Mapping[str, dict], family: str) -> list[dict]:
    """族のカードの下の型（取り込まれているものだけ・語彙の順）。"""
    out: list[dict] = []
    for row in vocab.kinds_of_family(family):
        key = vocab.card_key_for_kind(row[0])
        if key in cards:
            ref = resolve.card_ref_for_kind(row[0])
            if ref is not None:
                out.append(ref)
    return out


def sketch_for_dto(sketch: Any) -> dict | None:
    """下絵を DTO の形にする: 文字の欄 ``labels`` を ``[{slot, value}]`` の列（保存の順）にする。

    下絵の欄の名前（例 ``limit``）が表示投影の禁止キー（教員向けの ``limit`` 等）に当たると、投影が値ごと落とすため、
    欄の名前をキーに使わない形で渡す（保存の形 ``{slot: value}`` は変えない）。
    """
    if not isinstance(sketch, dict) or not sketch.get("type"):
        return None
    labels = sketch.get("labels") if isinstance(sketch.get("labels"), dict) else {}
    return {
        "type": str(sketch.get("type") or ""),
        "labels": [{"slot": str(slot), "value": value} for slot, value in labels.items()],
        "options": dict(sketch.get("options") or {}),
    }


def _named_cards_under(cards: Mapping[str, dict], parent_key: str) -> list[dict]:
    """親のキーの下の名前のある手法（名前の順）。各行は参照 + 出所ラベル。"""
    out: list[dict] = []
    for key, row in cards.items():
        if not str(key).startswith(vocab.CARD_KEY_NAMED_PREFIX):
            continue
        method_card = row.get("method_card") or {}
        if str(method_card.get("parent") or "") != parent_key:
            continue
        ref = resolve.card_ref_for_named(row)
        if ref is None:
            continue
        out.append({
            **ref,
            "available": True,
            "status_label": schema.status_label_for(row.get("review_status"), method_card.get("origin")),
        })
    out.sort(key=lambda r: (str(r.get("name") or ""), str(r.get("card_key") or "")))
    return out


def _named_comparisons(cards: Mapping[str, dict], key: str, method_card: Mapping[str, Any]) -> list[dict]:
    """名前のある手法の比較の相手: ``compare_with`` があればそれ、無ければ同じ親の兄弟（§22.3）。"""
    out: list[dict] = []
    compare_with = [c for c in (method_card.get("compare_with") or []) if isinstance(c, dict)]
    if compare_with:
        for item in compare_with:
            target = str(item.get("key") or "")
            ref = _ref_for_card_key(target, cards)
            if ref is None:
                continue
            line = str(item.get("line") or "")
            if not line:
                other = (cards.get(target) or {}).get("method_card") or {}
                line = str((other.get("card") or {}).get("contrast_line") or "")
            out.append({**ref, "contrast_line": line, "is_self": False, "available": target in cards})
        return out
    parent = str(method_card.get("parent") or "")
    for sibling in _named_cards_under(cards, parent):
        other = (cards.get(sibling["card_key"]) or {}).get("method_card") or {}
        out.append({
            **{k: sibling[k] for k in ("card_key", "level", "name", "mark", "parent_card_key")},
            "contrast_line": str((other.get("card") or {}).get("contrast_line") or ""),
            "is_self": sibling["card_key"] == key,
            "available": True,
        })
    return out


def _strategy_fields(cards: Mapping[str, dict], strategy_cards: Mapping[str, dict] | None, key: str) -> dict:
    """攻略の型のライブラリの欄（§6・``concession`` / ``concession_name`` / ``serves_strategies``）。

    解決は ``core.attack_patterns`` の 1 か所（名前のある手法の ``serves`` は親の型から引き継ぐ）。
    """
    from core.attack_patterns import projection as ak_projection

    return ak_projection.method_card_strategy_fields(cards, strategy_cards or {}, key)


def _build_named_card_dto(
    cards: Mapping[str, dict],
    key: str,
    row: Mapping[str, Any],
    ref: dict,
    strategy_cards: Mapping[str, dict] | None = None,
) -> dict:
    """名前のある手法のカードの DTO（§22.3）。``intent`` は出さない。"""
    method_card = copy.deepcopy(row.get("method_card") or {})
    for hidden in HIDDEN_KEYS:
        method_card.pop(hidden, None)
    card = method_card.get("card") or {}
    family = str(method_card.get("family") or "")
    group, group_label = _group_of(family)
    family_label = _family_label(family)
    parent_key = str(method_card.get("parent") or "")
    parent_ref = _ref_for_card_key(parent_key)
    kind_label = parent_ref["name"] if parent_ref and parent_ref.get("level") == vocab.LEVEL_KIND else ""
    path_label = " › ".join(x for x in (group_label, family_label, kind_label) if x)
    dto: dict[str, Any] = {
        "available": True,
        "card_key": key,
        "card_ref": ref,
        "entry_id": row.get("entry_id") or "",
        "level": vocab.LEVEL_NAMED,
        "family": family,
        "family_label": family_label,
        "group": group,
        "group_label": group_label,
        "path_label": path_label,
        "name": row.get("name") or ref["name"],
        "mark": ref["mark"],
        "aliases": [str(a) for a in (row.get("aliases") or []) if str(a).strip()],
        "status_label": schema.status_label_for(row.get("review_status"), method_card.get("origin")),
        "frozen": int(row.get("latest_version_no") or 0) > 0,
        "general_form": card.get("general_form"),
        "sketch": sketch_for_dto(card.get("sketch")),
        "picture": card.get("picture"),
        "glossary": [
            {"term": str(g.get("term") or ""), "gloss": str(g.get("gloss") or "")}
            for g in (method_card.get("glossary") or [])
            if isinstance(g, dict)
        ],
        "requires": [str(x) for x in (method_card.get("requires") or []) if str(x).strip()],
        "siblings": _named_comparisons(cards, key, method_card),
        "parent_ref": parent_ref,
        "children": [],
        "facts": [],
        **_strategy_fields(cards, strategy_cards, key),
    }
    for field in _CARD_TEXT_FIELDS:
        dto[field] = str(card.get(field) or "")
    return dto


def build_card_dto(
    cards: Mapping[str, dict],
    card_key: str,
    strategy_cards: Mapping[str, dict] | None = None,
) -> dict:
    """カードの DTO。取り込まれていなければ ``available:false`` + 事実文。"""
    key = str(card_key or "").strip()
    parsed = vocab.parse_card_key(key)
    if parsed is not None and parsed[0] == vocab.LEVEL_NAMED:
        row = cards.get(key)
        ref = resolve.card_ref_for_named(row)
        if row is None or ref is None:
            return unavailable_dto(key, schema.FACT_CARD_UNAVAILABLE)
        return _build_named_card_dto(cards, key, row, ref, strategy_cards)
    ref = _ref_for_card_key(key)
    if ref is None:
        return unavailable_dto(key, schema.FACT_CARD_KEY_UNKNOWN)
    row = cards.get(key)
    if row is None:
        return unavailable_dto(key, schema.FACT_CARD_UNAVAILABLE)
    method_card = copy.deepcopy(row.get("method_card") or {})
    for hidden in HIDDEN_KEYS:
        method_card.pop(hidden, None)
    card = method_card.get("card") or {}
    level = ref["level"]
    family = _family_of_card_key(key)
    group, group_label = _group_of(family)
    family_label = _family_label(family)
    path_label = group_label if level == vocab.LEVEL_FAMILY else " › ".join(
        x for x in (group_label, family_label) if x
    )
    dto: dict[str, Any] = {
        "available": True,
        "card_key": key,
        "card_ref": ref,
        "entry_id": row.get("entry_id") or "",
        "level": level,
        "family": family,
        "family_label": family_label,
        "group": group,
        "group_label": group_label,
        "path_label": path_label,
        # 見出しは library_entries.name（教員が直せる）。無ければ語彙の名前。
        "name": row.get("name") or ref["name"],
        "mark": ref["mark"],
        "status_label": schema.status_label_for(row.get("review_status")),
        "frozen": int(row.get("latest_version_no") or 0) > 0,
        "general_form": card.get("general_form"),
        "sketch": sketch_for_dto(card.get("sketch")),
        "picture": card.get("picture"),
        "glossary": [
            {"term": str(g.get("term") or ""), "gloss": str(g.get("gloss") or "")}
            for g in (method_card.get("glossary") or [])
            if isinstance(g, dict)
        ],
        "requires": [str(x) for x in (method_card.get("requires") or []) if str(x).strip()],
        "siblings": _siblings(cards, key, level, family),
        "parent_ref": resolve.card_ref_for_family(family) if level == vocab.LEVEL_KIND else None,
        "children": _children(cards, family) if level == vocab.LEVEL_FAMILY else [],
        "facts": [],
        **_strategy_fields(cards, strategy_cards, key),
    }
    for field in _CARD_TEXT_FIELDS:
        dto[field] = str(card.get(field) or "")
    return dto


def _equation_items(ids: list[str], equations: Mapping[str, dict]) -> list[dict]:
    from core.graph_paper_layer.schema import equation_display_label, equation_display_latex
    from core.label_vocab import RECONSTRUCTED_EQUATION_MARK

    out: list[dict] = []
    for eq_id in ids:
        record = equations.get(eq_id)
        if not isinstance(record, dict):
            continue
        latex = equation_display_latex(record) or str(record.get("_latex") or "")
        label = equation_display_label(record)
        # 式そのものを下に描くので、番号の無い式に「番号なし: 式の先頭…」の見出しは付けない。
        if latex and label.startswith("番号なし"):
            label = ""
        item = {"label": label, "latex": latex}
        if record.get("must_not_treat_as_source_extracted"):
            item["reconstructed_mark"] = RECONSTRUCTED_EQUATION_MARK
        out.append(item)
    return out


def build_step_context(material: Mapping[str, Any] | None) -> dict:
    """§6.4 の区画（入力の式 → 出力の式・逐語根拠 2 件まで・事実文）。"""
    from core.text_excerpt import excerpt, looks_like_tex_math
    from core.text_hygiene import strip_control_sequences

    if not material:
        return {"available": False, "step_formulas": {"inputs": [], "outputs": []}, "evidence": [],
                "facts": [schema.FACT_STEP_NOT_FOUND]}
    step = material.get("step") or {}
    equations = material.get("equations") or {}
    evidence_map = material.get("evidence") or {}
    inputs = _equation_items(list(step.get("input_equation_ids") or []), equations)
    outputs = _equation_items(list(step.get("output_equation_ids") or []), equations)
    quotes: list[dict] = []
    formula_evidence = False
    for ev_id in step.get("source_evidence_ids") or []:
        text = strip_control_sequences(str(evidence_map.get(ev_id) or "")).strip()
        if not text:
            continue
        # 式の逐語（生の TeX）は上の式の表示と同じ内容なので、根拠の欄には散文だけを出す。
        if looks_like_tex_math(text):
            formula_evidence = True
            continue
        # 末尾の句点・大文字小文字だけ違う同じ文は 1 つに畳む（ks_loop 第 2 周 Y4・IK-1343。キーの正本は
        # 攻略の読み取りと共有の ``sentence_key``）。
        from core.attack_patterns.derive import sentence_key

        key = sentence_key(text)
        if any(q.get("_key") == key for q in quotes):
            continue
        quotes.append({"quote": excerpt(text, schema.STEP_EVIDENCE_CHARS), "_key": key})
        if len(quotes) >= schema.STEP_EVIDENCE_MAX:
            break
    facts: list[str] = []
    if not inputs and not outputs:
        facts.append(schema.FACT_NO_EQUATIONS)
    if not quotes and not formula_evidence:
        facts.append(schema.FACT_NO_EVIDENCE)
    return {
        "available": True,
        "step_formulas": {"inputs": inputs, "outputs": outputs},
        "evidence": [{"quote": q["quote"]} for q in quotes],
        "facts": facts,
    }


def kind_reading_dto(reading: Mapping[str, Any] | None, analysis_family: Any) -> dict | None:
    """型の読み取り（候補・確定）の DTO（§21.4）。生きていない・語彙外の族は ``None``。

    ``{id, status, status_label, family_label, name, mark, quote, family_differs, analysis_family_label,
    origin_label}``。確信度・件数は載せない（MC7）。
    """
    from core.text_excerpt import excerpt
    from core.text_hygiene import strip_control_sequences

    if not isinstance(reading, Mapping):
        return None
    status = str(reading.get("status") or "").strip()
    if status not in schema.READING_LIVE_STATUSES:
        return None
    family = resolve.reading_family(reading)
    if not family:
        return None
    kind = resolve.reading_kind_key(reading)
    row = vocab.kind_row(kind) if kind else None
    analysis = str(analysis_family or "").strip()
    quote = strip_control_sequences(str(reading.get("evidence_quote") or "")).strip()
    return {
        "id": str(reading.get("id") or ""),
        "status": status,
        "status_label": schema.reading_status_label(status),
        "family_label": _family_label(family),
        "name": row[2] if row else _family_label(family),
        "mark": row[3] if row else None,
        "quote": excerpt(quote, schema.STEP_EVIDENCE_CHARS) if quote else "",
        "family_differs": bool(analysis) and family != analysis,
        "analysis_family_label": _family_label(analysis) if analysis else "",
        "origin_label": schema.reading_origin_label(reading.get("origin")),
    }


def reading_context_dto(reading: Mapping[str, Any] | None, analysis_family: Any) -> dict | None:
    """カードの ``context.reading``（§21.4）: ``{status_label, name, quote, facts}``。読み取りが無ければ ``None``。"""
    dto = kind_reading_dto(reading, analysis_family)
    if dto is None:
        return None
    facts: list[str] = []
    if dto["status"] == schema.READING_CANDIDATE:
        facts.append(schema.FACT_READING_CANDIDATE)
    if dto["family_differs"] and dto["analysis_family_label"]:
        facts.append(schema.FACT_READING_FAMILY_DIFFERS.format(label=dto["analysis_family_label"]))
    return {
        "status_label": dto["status_label"],
        "name": dto["name"],
        "quote": dto["quote"],
        "facts": facts,
    }


def method_link_dto(link: Mapping[str, Any] | None) -> dict | None:
    """名前のある手法の結び付け（候補・確定）の DTO（§22.5）。生きていなければ ``None``。

    ``{id, status, status_label, name, origin_label, quote}``。確信度・件数は載せない（MC7）。
    """
    from core.text_excerpt import excerpt
    from core.text_hygiene import strip_control_sequences

    if not isinstance(link, Mapping):
        return None
    status = str(link.get("status") or "").strip()
    if status not in schema.LINK_STATUS_LABELS:
        return None
    quote = strip_control_sequences(str(link.get("quote") or "")).strip()
    return {
        "id": str(link.get("id") or ""),
        "status": status,
        "status_label": schema.LINK_STATUS_LABELS[status],
        "name": str(link.get("name") or ""),
        "origin_label": schema.LINK_ORIGIN_LABELS.get(str(link.get("mapping_justification") or ""), ""),
        "quote": excerpt(quote, schema.STEP_EVIDENCE_CHARS) if quote else "",
    }


def build_catalog(cards: Mapping[str, dict]) -> dict:
    """系統 → 族 → 型 → 名前のある手法の一望。``available`` はそのカードが取り込まれているか（件数は出さない）。

    名前のある手法は親の型の ``named`` に並べ、族を親にする手法は族の行の ``named`` に並べる（§22.5）。
    """
    from core.theory_modules.schema import ICON_GROUPS

    groups: list[dict] = []
    for group, label, families in ICON_GROUPS:
        fam_rows: list[dict] = []
        for family in families:
            ref = resolve.card_ref_for_family(family)
            if ref is None:
                continue
            kinds = []
            for row in vocab.kinds_of_family(family):
                kind_ref = resolve.card_ref_for_kind(row[0])
                if kind_ref is not None:
                    kinds.append({
                        **kind_ref,
                        "available": kind_ref["card_key"] in cards,
                        "named": _named_cards_under(cards, kind_ref["card_key"]),
                    })
            fam_rows.append({
                "card_ref": {**ref, "available": ref["card_key"] in cards},
                "kinds": kinds,
                "named": _named_cards_under(cards, ref["card_key"]),
            })
        groups.append({"group": group, "label": label, "families": fam_rows})
    return {"groups": groups}


__all__ = [
    "HIDDEN_KEYS",
    "build_card_dto",
    "build_catalog",
    "build_step_context",
    "kind_reading_dto",
    "method_link_dto",
    "reading_context_dto",
    "sketch_for_dto",
    "unavailable_dto",
]
