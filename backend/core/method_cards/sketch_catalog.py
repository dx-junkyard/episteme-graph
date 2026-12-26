"""手法のカード — 下絵（30 型）の目録（§24 SK3）。

設計: ``docs/features/method_cards_design.md`` §24。

``build_sketch_catalog()`` は次の 3 つから**導出**する（手書きの二重管理をしない）:

- 契約の正本 ``sketch_contract.json``（名前・描かれるもの・いつ使うか・欄・欄の種類・選択肢）
- 見本の正本 ``sketch_samples.json``（全 30 型・選択肢の値ごとの見本 ``variants``）
- 同梱のカード ``backend/library_common/method_cards*.json``（どのカードがその型を使っているか = 名前の列挙。数は出さない）

目録は ``core.visual_explainer.catalog.build_catalog()`` の ``sketches`` に合流する（下絵は図解の絵の型にしない = SK2）。
描くのは ``window.MCSketch.render``（SK5・``renderer``）。

``core.method_cards.schema`` を import しない（``visual_explainer.catalog`` → ここ → ``sketch_contract`` の向きだけ）。
FastAPI / sqlalchemy / LLM を import しない・DB を読まない純関数。
"""

from __future__ import annotations

import copy
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from core import label_vocab
from core.method_cards import sketch_contract

logger = logging.getLogger(__name__)

SAMPLES_PATH = Path(__file__).with_name("sketch_samples.json")
BUNDLE_DIR = Path(__file__).resolve().parent.parent.parent / "library_common"
BUNDLE_FILES: tuple[str, ...] = ("method_cards.json", "method_cards_named.json")

#: 描画の口（SK5）。
RENDERER = "MCSketch"
#: 目録のまとまり（``visual_explainer.catalog`` の ``groups`` に足す）。
GROUP_SKETCH = "sketch"
GROUP_SKETCH_LABEL = "手法の下絵"


@lru_cache(maxsize=1)
def load_samples() -> dict:
    """見本の正本（``sketch_samples.json``）。"""
    return json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))


def sample_sketches() -> list[dict]:
    """見本の下絵（深いコピー）。各項目は ``{type, labels, options, variants?}``。"""
    return copy.deepcopy(list(load_samples().get("samples") or []))


@lru_cache(maxsize=1)
def _bundled_usage() -> dict[str, tuple[str, ...]]:
    """``{型: (同梱のカードの名前, …)}``（同梱 JSON の並び順）。読めなければ空（fail-soft）。"""
    usage: dict[str, list[str]] = {}
    for name in BUNDLE_FILES:
        try:
            entries = json.loads((BUNDLE_DIR / name).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — 同梱が読めなければ「使っているカード」を空にする
            logger.warning("method_cards: bundled cards unavailable for sketch catalog: %s", name, exc_info=True)
            continue
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, Mapping):
                continue
            body = entry.get("body") if isinstance(entry.get("body"), Mapping) else {}
            card_body = body.get("method_card") if isinstance(body.get("method_card"), Mapping) else {}
            card = card_body.get("card") if isinstance(card_body.get("card"), Mapping) else {}
            sketch = card.get("sketch") if isinstance(card.get("sketch"), Mapping) else None
            card_name = str(entry.get("name") or "").strip()
            if sketch and card_name:
                names = usage.setdefault(str(sketch.get("type") or ""), [])
                if card_name not in names:
                    names.append(card_name)
    return {t: tuple(v) for t, v in usage.items()}


def bundled_usage() -> dict[str, list[str]]:
    """``{型: [同梱のカードの名前, …]}``（写し）。"""
    return {t: list(v) for t, v in _bundled_usage().items()}


def _sketch_of(
    sample: Mapping[str, Any],
    extra_options: Mapping[str, Any] | None = None,
    extra_labels: Mapping[str, Any] | None = None,
) -> dict:
    """見本 → 下絵の DTO。文字の欄は ``[{slot, value}]`` の列（カードの DTO ``projection.sketch_for_dto`` と同じ形）。

    欄の名前（例 ``limit``）が表示投影の禁止キーに当たると値ごと落ちるため、欄の名前をキーに使わない。
    描くときは呼び出し側が列から ``{slot: value}`` を組み直して ``MCSketch.render`` に渡す。
    ``extra_labels`` は見本の variant が持つ欄の上書き（その値で描くのに要る欄）。
    """
    options = dict(sample.get("options") or {})
    options.update(extra_options or {})
    labels = dict(sample.get("labels") if isinstance(sample.get("labels"), Mapping) else {})
    labels.update(extra_labels or {})
    return {
        "type": str(sample.get("type") or ""),
        "labels": [{"slot": str(slot), "value": copy.deepcopy(value)} for slot, value in labels.items()],
        "options": options,
    }


def _variants(sample: Mapping[str, Any]) -> list[dict]:
    """選択肢 1 つ × 値 1 つにつき 1 件（同じ ``(option, value)`` は最初の 1 件だけ）。

    見本の variant は複数の選択肢の組み合わせを持つことがあるので、1 軸ずつにほどく。
    variant が欄（``labels``）を持てば、その欄を見本の欄に重ねる（組み合わせの絵を描くときに使う）。
    """
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for variant in sample.get("variants") or []:
        if not isinstance(variant, Mapping):
            continue
        opts = variant.get("options") if isinstance(variant.get("options"), Mapping) else {}
        vlabels = variant.get("labels") if isinstance(variant.get("labels"), Mapping) else {}
        for option, value in opts.items():
            key = (str(option), json.dumps(value, ensure_ascii=False, sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            out.append({"option": option, "value": value, "sketch": _sketch_of(sample, {option: value}, vlabels)})
    return out


def _marker(option: str) -> re.Pattern[str]:
    return re.compile(r"(?:^|(?<=[\s。/、]))" + re.escape(option) + r"\s*:")


def split_option_note(note: str, options: list[str]) -> dict[str, str]:
    """型 1 つにつき 1 本の説明（``option_note``）を、選択肢ごとの説明にほどく。

    選択肢が 1 つなら全文がその選択肢の説明。2 つ以上なら、2 つ目以降の選択肢の名前 + ``:`` の位置で切る
    （1 つ目の選択肢の名前 + ``:`` は先頭にあれば落とす）。切る位置が見つからなければ、全文を 1 つ目の選択肢に付ける
    （同じ全文を行ごとに繰り返さない）。
    """
    note = str(note or "").strip()
    if not options:
        return {}
    if not note:
        return {o: "" for o in options}
    if len(options) == 1:
        return {options[0]: _strip_head(note, options[0])}
    cuts: list[tuple[int, int, str]] = []
    for option in options[1:]:
        m = _marker(option).search(note)
        if not m:
            return {options[0]: _strip_head(note, options[0]), **{o: "" for o in options[1:]}}
        cuts.append((m.start(), m.end(), option))
    cuts.sort()
    out: dict[str, str] = {}
    out[options[0]] = _clean(note[: cuts[0][0]], options[0])
    for i, (_start, end, option) in enumerate(cuts):
        stop = cuts[i + 1][0] if i + 1 < len(cuts) else len(note)
        out[option] = _clean(note[end:stop], option)
    return out


def _strip_head(text: str, option: str) -> str:
    m = re.match(r"\s*" + re.escape(option) + r"\s*:\s*", text)
    return text[m.end():].strip() if m else text.strip()


def _clean(text: str, option: str) -> str:
    return _strip_head(text, option).strip().rstrip("/。、 ").strip()


def build_sketch_catalog() -> dict:
    """下絵の目録。

    形::

        {renderer: "MCSketch", group, group_label, canvas, schematic_notice,
         label_limits: {text, math},
         types: [{type, label, draws, use_when,
                  slots: [{slot, description, is_list, kind}],
                  options: [{option, values, note}],   # note は選択肢ごとの説明（全文の繰り返しにしない）
                  sample: {type, labels: [{slot, value}], options},
                  variants: [{option, value, sketch}],
                  used_by: [カードの名前…], in_use}]}

    ``used_by`` は同梱のカードの名前の列挙で、数は出さない。使われていない型は ``in_use: false``。
    """
    contract = sketch_contract.load_contract()
    samples = {s.get("type"): s for s in sample_sketches() if isinstance(s, Mapping)}
    usage = _bundled_usage()
    types: list[dict] = []
    for spec in contract.get("types", []):
        sketch_type = str(spec.get("type") or "")
        slots_spec = spec.get("slots") if isinstance(spec.get("slots"), Mapping) else {}
        slots = []
        for slot, description in slots_spec.items():
            kind = sketch_contract.slot_kind(spec, slot)
            slots.append({
                "slot": slot,
                "description": str(description or ""),
                "is_list": kind == sketch_contract.SLOT_KIND_LIST,
                "kind": kind,
            })
        options_spec = spec.get("options") if isinstance(spec.get("options"), Mapping) else {}
        notes = split_option_note(str(spec.get("option_note") or ""), [str(o) for o in options_spec])
        options = []
        for option, values in options_spec.items():
            uniq: list = []
            for value in values or []:
                if value not in uniq:
                    uniq.append(value)
            options.append({"option": option, "values": uniq, "note": notes.get(str(option), "")})
        sample = samples.get(sketch_type) or {"type": sketch_type, "labels": {}, "options": {}}
        used_by = list(usage.get(sketch_type, ()))
        types.append({
            "type": sketch_type,
            "label": str(spec.get("label") or ""),
            "draws": str(spec.get("draws") or ""),
            "use_when": str(spec.get("use_when") or ""),
            "slots": slots,
            "options": options,
            "sample": _sketch_of(sample),
            "variants": _variants(sample),
            "used_by": used_by,
            "in_use": bool(used_by),
        })
    return {
        "renderer": RENDERER,
        "group": GROUP_SKETCH,
        "group_label": GROUP_SKETCH_LABEL,
        "canvas": copy.deepcopy(contract.get("canvas") or {}),
        "schematic_notice": label_vocab.PLATE_SCHEMATIC_NOTICE,
        "label_limits": {
            "text": sketch_contract.SKETCH_LABEL_MAX,
            "math": sketch_contract.SKETCH_LABEL_MATH_MAX,
        },
        "types": types,
    }


def contract_fingerprint_material() -> str:
    """目録の版（``visual_explainer.catalog.catalog_version``）の材料にする契約の正規化文字列。"""
    return json.dumps(sketch_contract.load_contract(), ensure_ascii=False, sort_keys=True)


__all__ = [
    "BUNDLE_FILES",
    "GROUP_SKETCH",
    "GROUP_SKETCH_LABEL",
    "RENDERER",
    "SAMPLES_PATH",
    "build_sketch_catalog",
    "bundled_usage",
    "contract_fingerprint_material",
    "load_samples",
    "sample_sketches",
]
