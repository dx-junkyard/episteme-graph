"""論文の図解 — DTO 投影（担当 A）。

許可したキーだけで組み立てる（confidence・照合の点数・指紋・内部 ID を出さない — PV5・PV7）。
図の仕様は 1 つのキー ``schema.SPEC_KEY``（``plate_spec``）にまとめる。このキーは
``display_projection.VERBATIM_KEYS`` にあり、学習者向けの射影が中の LaTeX と数値を書き換えない。

教員向けは ``core.display_projection.project_for_teacher`` を通す（DP7）。学習者向けは
配信するルート（discuss の開幕 = ``LearnerDisplayRoute``）が射影する。

本モジュールは FastAPI・DB を import しない（純関数）。
"""

from __future__ import annotations

import re
from typing import Any

from core import element_explanations as ee
from core.display_projection import project_for_teacher
from core.label_vocab import (
    PLATE_FINDING_KIND_LABELS,
    PLATE_GENERAL_NOTE_LABEL,
    PLATE_OVERLAY_TAG_LABELS,
    PLATE_SCHEMATIC_NOTICE,
    PLATE_FREEFORM_NOTICE,
    PLATE_SECTION_LABELS,
    VISUAL_PLATE_APPROVED_LABEL,
    VISUAL_PLATE_CANDIDATE_LABEL,
    VISUAL_PLATE_UNREVIEWED_NOTICE,
)
from core.visual_explainer import schema
from core.visual_explainer.store import FLAG_CAPTION_IS_TITLE

# ---------------------------------------------------------------------------
# 事実文（教員の確認画面）
# ---------------------------------------------------------------------------

#: 図の ``source_fingerprint`` が現在の解析結果の指紋と違う（状態は変えない）。
STALE_NOTICE = "この図は前の解析結果から作られています"
#: 数え上げ（「式 8 本」など）は逐語検査に掛からない（§7.1）。
COUNTS_NOTICE = "数え上げを原文で確かめてください"
#: 独立照合の呼び出しが行われなかった・失敗した（§7.3）。
VERIFICATION_NOTICE = "照合は行われていません"
#: いまの原稿に対する音声が無い。
AUDIO_NOTICE = "音声なし"
#: 出所の式が復元由来だけ（V4）。
RECONSTRUCTED_NOTICE = "この図は、AI が文脈から復元した式に拠っています（原文の数式とは未照合）"


def _evidence(row: dict) -> dict:
    evidence = row.get("evidence")
    return evidence if isinstance(evidence, dict) else {}


def _flags(evidence: dict) -> dict:
    flags = evidence.get("flags")
    return flags if isinstance(flags, dict) else {}


def _str(value: Any) -> str:
    return str(value) if isinstance(value, str) else ("" if value is None else str(value))


def _order(evidence: dict) -> int:
    try:
        return int(evidence.get("order"))
    except (TypeError, ValueError):
        return 0


def _caption(row: dict, evidence: dict) -> str:
    """caption が空だった図（``body`` に題を入れて印を立てた行）は空で返す。"""
    body = _str(row.get("body"))
    if _flags(evidence).get(FLAG_CAPTION_IS_TITLE) and body.strip() == _str(evidence.get("title")).strip():
        return ""
    return body


def _sources(evidence: dict) -> list[dict]:
    out: list[dict] = []
    for raw in evidence.get("sources") or []:
        if not isinstance(raw, dict):
            continue
        labels = raw.get("equation_labels")
        out.append(
            {
                "section_title": _str(raw.get("section_title")),
                "equation_labels": [_str(x) for x in labels] if isinstance(labels, list) else [],
                "evidence_quote": _str(raw.get("evidence_quote")),
            }
        )
    return out


_SECTION_LATEX_CMD_RE = re.compile(r"\\([A-Za-z]+)")


def learner_section_title(title: str) -> str:
    """学習者向けの節名: ``$…$`` や ``_`` を含む節名から記号を外した形（教員向けは原文のまま）。

    数式の区切り ``$``・下付き ``_``・上付き ``^``・波括弧を外し、``\alpha`` のような制御綴りは綴りの語だけ残す。
    節の番号や英語の語はそのまま（日本語に直せないので）。
    """
    text = str(title or "")
    if "$" not in text and "_" not in text:
        return text
    text = _SECTION_LATEX_CMD_RE.sub(r"\1", text)
    text = re.sub(r"[$_^{}]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _notes(evidence: dict) -> list[str]:
    notes = evidence.get("notes")
    return [_str(n) for n in notes if isinstance(n, str)] if isinstance(notes, list) else []


def _spec(evidence: dict) -> dict:
    """図の仕様。v4 で足した欄が欠けた旧行には既定を補う（``schema.normalize_spec``）。"""
    spec = evidence.get("spec")
    if not isinstance(spec, dict):
        return {}
    try:
        return dict(schema.normalize_spec(_str(evidence.get("plate_type")), dict(spec)))
    except Exception:  # noqa: BLE001 — 補えなければ保存された仕様のまま
        return dict(spec)


def _overlay(evidence: dict) -> dict | None:
    """絵に重ねる札（v4）。kind が none・旧行（欠落）・絵の型でない図は None（キーごと出さない）。

    許可したキー（kind / items[target, tag, tag_label, label, line]）だけで組み立てる。
    """
    overlay = evidence.get("overlay")
    if not schema.is_picture_type(_str(evidence.get("plate_type"))) or not schema.overlay_is_active(overlay):
        return None
    items = []
    for item in overlay.get("items") or []:
        if not isinstance(item, dict):
            continue
        tag = _str(item.get("tag"))
        if tag not in schema.OVERLAY_TAGS:
            continue
        items.append(
            {
                "target": _str(item.get("target")),
                "tag": tag,
                "tag_label": PLATE_OVERLAY_TAG_LABELS.get(tag, ""),
                "label": _str(item.get("label")),
                "line": _str(item.get("line")),
            }
        )
    if not items:
        return None
    return {"kind": _str(overlay.get("kind")), "items": items}


def _section(evidence: dict) -> str:
    """構成の役割（v1 の行は欠落 → 空文字）。語彙外も空文字。"""
    section = _str(evidence.get("section")).strip()
    return section if section in schema.STORED_PLATE_SECTIONS else ""


def _base_plate(row: dict, *, audio_flags: dict) -> dict:
    evidence = _evidence(row)
    plate_id = _str(row.get("id"))
    plate = _plate_fields(row, evidence, plate_id, audio_flags)
    # v2: 構成の役割・一般的な説明・模式図の注記（サーバが解決済みの日本語を返す。JS にミラーしない）。
    section = _section(evidence)
    plate["section"] = section
    plate["section_label"] = PLATE_SECTION_LABELS.get(section, "")
    general_note = _str(evidence.get("general_note")).strip()
    if general_note:
        plate["general_note"] = general_note
        plate["general_note_label"] = PLATE_GENERAL_NOTE_LABEL
    if schema.is_picture_type(plate["plate_type"]):
        plate["schematic_notice"] = PLATE_SCHEMATIC_NOTICE
    elif schema.is_freeform_type(plate["plate_type"]):
        # AI が自由に描いた図（§21）: 閉じた部品ではないことを図ごとに言う。
        plate["schematic_notice"] = PLATE_FREEFORM_NOTICE
    # v4: 絵に重ねる札。キーは display_projection.VERBATIM_KEYS の 1 語（ラベルの LaTeX を射影で壊さない）。
    overlay = _overlay(evidence)
    if overlay is not None:
        plate[schema.OVERLAY_KEY] = overlay
    return plate


def _plate_fields(row: dict, evidence: dict, plate_id: str, audio_flags: dict) -> dict:
    return {
        "plate_id": plate_id,
        "plate_type": _str(evidence.get("plate_type")),
        "order": _order(evidence),
        "title": _str(evidence.get("title")),
        "caption": _caption(row, evidence),
        "narration": _str(evidence.get("narration")),
        schema.SPEC_KEY: _spec(evidence),
        "sources": _sources(evidence),
        "notes": _notes(evidence),
        "reconstructed": bool(_flags(evidence).get("reconstructed")),
        "has_audio": bool((audio_flags or {}).get(plate_id)),
        # 音声が無い図のタイマー送りが言語で換算を変えるので、学習者にも渡す（値は ja / en）。
        "language": _str(evidence.get("language")) or "ja",
    }


def _status_label(status: str) -> str:
    """図の状態の日本語（説明レビューキューの状態ラベルと同じ語。見送りは「見送り」）。"""
    if status == ee.STATUS_APPROVED:
        return "承認済み"
    if status == ee.STATUS_DISMISSED:
        return "見送り"
    if status == ee.STATUS_CANDIDATE:
        return "候補"
    return ""


def _findings(evidence: dict) -> list[dict]:
    out: list[dict] = []
    for raw in evidence.get("review_findings") or []:
        if not isinstance(raw, dict):
            continue
        kind = _str(raw.get("kind"))
        plate_order = raw.get("plate_order")
        out.append(
            {
                "kind": kind,
                "kind_label": PLATE_FINDING_KIND_LABELS.get(kind, ""),
                "plate_order": plate_order if isinstance(plate_order, int) else None,
                "quoted_text": _str(raw.get("quoted_text")),
                "source_quote": _str(raw.get("source_quote")),
                "suggestion": _str(raw.get("suggestion")),
            }
        )
    return out


def blocks_learner_display(findings: list[dict]) -> bool:
    """承認前の図を学習者に出さない指摘か（論文との食い違いの種類が 1 つ以上ある）。

    PV-O1 の裁定時点の照合は論文との食い違いだけを見ていた。伝わり方の注文（``clarity``）は 2026-11-22 に足した
    もので、学習者への表示の可否には使わない（教員の画面には従来どおり全部見せる・作り直しにも渡す）。
    """
    return any(
        str((f or {}).get("kind") or "") in schema.DISPLAY_BLOCKING_FINDING_KINDS for f in findings or []
    )


def stale_plate_ids(rows: list[dict], current_fingerprint: str | None) -> set[str]:
    """``source_fingerprint`` が現在の指紋と違う行の ID。指紋が無い（判定できない）なら空。"""
    if not current_fingerprint:
        return set()
    out: set[str] = set()
    for row in rows or []:
        stored = _str(_evidence(row).get("source_fingerprint")).strip()
        if stored and stored != current_fingerprint:
            out.add(_str(row.get("id")))
    return out


def needs_fingerprint(rows: list[dict]) -> bool:
    """鮮度の判定に現在の指紋が要るか（指紋を持つ行が 1 つでもあるか）。"""
    return any(_str(_evidence(r).get("source_fingerprint")).strip() for r in rows or [])


def _sorted(rows: list[dict]) -> list[dict]:
    return sorted(
        [r for r in rows or [] if isinstance(r, dict)],
        key=lambda r: (_order(_evidence(r)), _str(r.get("created_at"))),
    )


def project_plates_for_teacher(rows: list[dict], *, audio_flags: dict, stale_ids: set) -> list[dict]:
    """教員の確認画面向け。候補・承認済み・見送りの全行（並びは ``order``）。

    各要素に出所・照合の指摘（``label_vocab.PLATE_FINDING_KIND_LABELS`` の日本語）・状態の
    事実文（前の解析結果から作られている = ``stale_ids`` / 音声なし = ``audio_flags`` /
    復元由来の式に拠る / 数え上げを原文で確かめてください / 照合は行われていません）を載せる。
    事実文のキーは、その事実があるときだけ付ける。最後に ``project_for_teacher`` を通す。
    """
    out: list[dict] = []
    stale_ids = stale_ids or set()
    for row in _sorted(rows):
        evidence = _evidence(row)
        flags = _flags(evidence)
        status = _str(row.get("status"))
        plate = _base_plate(row, audio_flags=audio_flags)
        stale = plate["plate_id"] in stale_ids
        plate.update(
            {
                "status": status,
                "status_label": _status_label(status),
                "label": (
                    VISUAL_PLATE_APPROVED_LABEL
                    if status == ee.STATUS_APPROVED
                    else VISUAL_PLATE_CANDIDATE_LABEL
                ),
                "stale": stale,
                "review_findings": _findings(evidence),
                "flags": {
                    "reconstructed": bool(flags.get("reconstructed")),
                    "counts_need_check": bool(flags.get("counts_need_check")),
                    "verification_ran": bool(flags.get("verification_ran")),
                },
                "created_at": _str(row.get("created_at")),
            }
        )
        if stale:
            plate["stale_notice"] = STALE_NOTICE
        if flags.get("counts_need_check"):
            plate["counts_notice"] = COUNTS_NOTICE
        if not flags.get("verification_ran"):
            plate["verification_notice"] = VERIFICATION_NOTICE
        if not plate["has_audio"]:
            plate["audio_notice"] = AUDIO_NOTICE
        if plate["reconstructed"]:
            plate["reconstructed_notice"] = RECONSTRUCTED_NOTICE
        out.append(plate)
    return project_for_teacher(out)


def project_plates_for_learner(rows: list[dict], *, audio_flags: dict) -> list[dict]:
    """学習者向け（承認済みの図と、出所ラベルを付けた承認前の図 — PV1 / PV-O1）。

    - 承認済み: 出所ラベル ``VISUAL_PLATE_APPROVED_LABEL``。
    - 候補（承認前）: 出所ラベル ``VISUAL_PLATE_CANDIDATE_LABEL`` と事実文 ``unreviewed_notice`` を
      必ず付ける。出すのは**独立照合が行われ、論文との食い違いの指摘が付かなかった候補だけ**（照合していない図と、
      原文とずれている疑いが既に挙がっている図は、教員が確かめる前に見せない）。伝わり方の指摘（``clarity``）だけの
      図は出す（:func:`blocks_learner_display`）。音声は承認済みの図にしか作れないので ``has_audio`` は常に偽。
    - 見送り・superseded・図でない行は落とす。
    照合の指摘・flags・指紋・状態・作成者は出さない。
    """
    out: list[dict] = []
    for row in _sorted(rows):
        if row.get("role") != ee.ROLE_VISUAL_PLATE:
            continue
        status = row.get("status")
        if status == ee.STATUS_APPROVED:
            plate = _base_plate(row, audio_flags=audio_flags)
            plate["label"] = VISUAL_PLATE_APPROVED_LABEL
        elif status == ee.STATUS_CANDIDATE:
            evidence = _evidence(row)
            if not _flags(evidence).get("verification_ran") or blocks_learner_display(_findings(evidence)):
                continue
            plate = _base_plate(row, audio_flags={})
            plate["label"] = VISUAL_PLATE_CANDIDATE_LABEL
            plate["unreviewed_notice"] = VISUAL_PLATE_UNREVIEWED_NOTICE
        else:
            continue
        plate["sources"] = [
            {**src, "section_title": learner_section_title(src.get("section_title") or "")} for src in plate["sources"]
        ]
        # 復元由来の式に拠る図は、学習者にも事実文で伝える（印だけ立てて文を出さない形にしない — PV5）。
        if plate["reconstructed"]:
            plate["reconstructed_notice"] = RECONSTRUCTED_NOTICE
        out.append(plate)
    return out


__all__: list[Any] = [
    "AUDIO_NOTICE",
    "COUNTS_NOTICE",
    "RECONSTRUCTED_NOTICE",
    "STALE_NOTICE",
    "VERIFICATION_NOTICE",
    "blocks_learner_display",
    "needs_fingerprint",
    "project_plates_for_learner",
    "project_plates_for_teacher",
    "stale_plate_ids",
]
