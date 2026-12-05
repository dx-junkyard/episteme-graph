"""部品の短い名前 — 素材表の組み立て（非 LLM・決定論）。

設計: ``docs/features/theory_architecture_diagram_design.md`` §12.4。

理論モジュール DTO（説明つき）と論文層の「問い」「導いたこと」から、AI に見せる素材表を組む。
持ち手は ``P1``…。AI に使わせる唯一の参照で、表に無い持ち手は validator が捨てる。
確定済み（approved）・教員が付けた名前のある部品は素材に入れない（PN4）。
内部 ID は素材に入れない（入っていた欄は空にする）。検査用の索引（``handles`` / ``allowed_text``）は
validator だけが読み、プロンプトにも DTO にも出さない。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

from core.display_projection import INTERNAL_ID_TOKEN_RE
from core.text_hygiene import strip_control_sequences
from core.theory_modules.schema import contains_internal_id, plain_math
from core.theory_part_names import schema

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def _text(value: Any, limit: int) -> str:
    out = " ".join(strip_control_sequences(str(value or "")).split())
    if not out or contains_internal_id(out) or INTERNAL_ID_TOKEN_RE.search(out):
        return ""
    return out[:limit]


def numbers_in(text: Any) -> set[str]:
    """文字列に現れる数（NFKC で全角を半角に寄せる）。"""
    return set(_NUMBER_RE.findall(unicodedata.normalize("NFKC", str(text or ""))))


def _symbols(values: Iterable[Any]) -> list[str]:
    out: list[str] = []
    for value in values or []:
        text = _text(plain_math(str(value or "")), 40)
        if text and text not in out:
            out.append(text)
        if len(out) >= schema.SYMBOLS_MAX:
            break
    return out


def _summaries(equations: Iterable[Mapping[str, Any]]) -> str:
    for eq in equations or []:
        summary = _text((eq or {}).get("summary"), schema.HEADLINE_MAX_CHARS)
        if summary:
            return summary
    return ""


def build_material(
    dto: Mapping[str, Any],
    paper: Mapping[str, Any] | None,
    live_rows: Iterable[Mapping[str, Any]] | None,
    *,
    language: str = "ja",
) -> dict:
    """素材表を組む。``{table, context, handles, allowed_text, skipped_named}``。

    ``table`` は AI に見せる面（持ち手・種別・見出し・工程・記号・要約）。``handles`` は
    ``{持ち手: {part_key, part_kind}}``。部品が 0 件なら ``table`` は空（呼び出し側が AI を呼ばない）。
    """
    approved = {
        str(r.get("part_key") or "")
        for r in (live_rows or [])
        if str(r.get("status") or "") == schema.STATUS_APPROVED
    }
    parts: list[dict] = []

    def _add(key: str, kind: str, row: dict) -> None:
        if not key or key in approved:
            return
        parts.append({"part_key": key, "part_kind": kind, **row})

    for module in (dto or {}).get("modules") or []:
        key = schema.part_key_for_module(module.get("module_key"))
        kind = schema.kind_of_module_level(module.get("level"))
        symbols = _symbols(list(module.get("output_symbols") or []) + list(module.get("input_symbols") or []))
        _add(key, kind, {
            "kind_text": "内側のまとまり" if kind == schema.KIND_INNER else "外枠のまとまり",
            "heading": _text(module.get("headline"), schema.HEADLINE_MAX_CHARS)
            or _text(module.get("visual_theory_object") or plain_math(module.get("theory_object") or ""), 80),
            "process": [_text(v, 20) for v in (module.get("process_verbs") or []) if _text(v, 20)][:6],
            "symbols": symbols,
            "summary": _summaries(module.get("member_equations") or []),
        })
    for bus in (dto or {}).get("foundations") or []:
        key = schema.part_key_for_bus(bus.get("equation_id"))
        _add(key, schema.KIND_BUS, {
            "kind_text": "共通に使う式",
            "heading": _text(bus.get("headline"), schema.HEADLINE_MAX_CHARS)
            or _text(bus.get("visual_label"), 80),
            "process": [],
            "symbols": _symbols(bus.get("defined_symbols") or []),
            "summary": "",
        })
    for sink in (dto or {}).get("sinks") or []:
        ids = [str((o or {}).get("equation_id") or "") for o in sink.get("output_equations") or []]
        key = schema.part_key_for_sink(ids)
        if key == schema.SINK_KEY_PREFIX:
            continue
        _add(key, schema.KIND_SINK, {
            "kind_text": "結果のまとめ",
            "heading": _text(sink.get("headline"), schema.HEADLINE_MAX_CHARS)
            or _text(sink.get("visual_outputs"), 80),
            "process": [t for t in [_text(sink.get("operation_label"), 20)] if t],
            "symbols": [],
            "summary": "",
        })

    parts = parts[: schema.MAX_PARTS_PER_OPERATION]
    table: list[dict] = []
    handles: dict[str, dict] = {}
    allowed: list[str] = []
    for index, part in enumerate(parts, start=1):
        handle = f"P{index}"
        handles[handle] = {"part_key": part["part_key"], "part_kind": part["part_kind"]}
        row = {
            "handle": handle,
            "kind": part["kind_text"],
            "heading": part["heading"],
            "process": part["process"],
            "symbols": part["symbols"],
            "summary": part["summary"],
        }
        table.append(row)
        allowed.extend([row["heading"], row["summary"], *row["process"], *row["symbols"]])

    paper = paper or {}
    thesis = paper.get("central_thesis")
    context = {
        "question": _text(paper.get("central_question"), schema.CONTEXT_MAX_CHARS),
        "conclusion": _text(
            thesis.get("text") if isinstance(thesis, Mapping) else thesis, schema.CONTEXT_MAX_CHARS
        ),
    }
    allowed.extend(context.values())
    return {
        "table": table,
        "context": context,
        "handles": handles,
        "allowed_text": "\n".join(t for t in allowed if t),
        "language": language,
    }
