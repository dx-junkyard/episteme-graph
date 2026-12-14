"""論文の図解 — 図の行の読み書き（担当 A）。

図は ``element_explanations`` に ``element_type='document'`` / ``kind='contextual'`` /
``role='visual_plate'`` で置く（PV4）。保存形は ``core/visual_explainer/schema.py`` の docstring。
書き込みは状態遷移のみで行削除を書かない（PV6）。候補の作り直しは既存の
``core.element_explanations.insert_candidates``（候補だけを superseded に倒す）を通す。
承認・見送り・一括は既存の説明レビュー API（``core.element_explanations``）に乗る。

行の dict は ``core.element_explanations._row_to_dict`` と同じ形
（``id`` / ``document_id`` / ``element_type`` / ``element_id`` / ``kind`` / ``body`` / ``evidence`` /
``status`` / ``created_by`` / ``reviewed_by`` / ``reviewed_at`` / ``created_at`` / ``role``）。

本モジュールは FastAPI を import しない（core の規律）。セッションは呼び出し側が持ち、
コミット・ロールバック・クローズは呼び出し側（route 層）が行う。
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

from sqlalchemy import text as sa_text

from core import element_explanations as ee
from core.visual_explainer import schema

logger = logging.getLogger(__name__)

#: 既定で返す状態（superseded は履歴であって図ではないので返さない）。
DEFAULT_LIST_STATUSES: tuple[str, ...] = (
    ee.STATUS_CANDIDATE,
    ee.STATUS_APPROVED,
    ee.STATUS_DISMISSED,
)

#: ``evidence.flags`` の内部印: caption が空の図で、``body`` 列に題を入れたこと
#: （``insert_candidates`` は空の body を拒むため）。投影はこの印を見て caption を空で返す。
FLAG_CAPTION_IS_TITLE = "caption_is_title"

_WHITESPACE_RE = re.compile(r"\s+")


# ---------------------------------------------------------------------------
# 純関数
# ---------------------------------------------------------------------------


def narration_hash(text: str) -> str:
    """読み上げ原稿のハッシュ（音声キャッシュの ``text_hash`` と突き合わせる）。

    ``core.tts.strip_text_for_speech`` を通す前の原稿そのものに掛ける決定論の sha256（hex）。
    正規化はしない（1 文字でも違えば別の原稿）。音声側（``audio.py``）もこの関数だけを使う。
    """
    return hashlib.sha256(str(text if text is not None else "").encode("utf-8")).hexdigest()


def normalize_title(title: Any) -> str:
    """題の比較キー（空白をすべて除いたもの）。見送り済みの図との突き合わせに使う。"""
    return _WHITESPACE_RE.sub("", str(title or ""))


def _evidence(row: dict) -> dict:
    evidence = row.get("evidence")
    return evidence if isinstance(evidence, dict) else {}


def plate_order(row: dict) -> int:
    """行の ``evidence.order``（読めなければ大きな値 = 末尾）。"""
    try:
        return int(_evidence(row).get("order"))
    except (TypeError, ValueError):
        return 10**6


def _sort_rows(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (plate_order(r), str(r.get("created_at") or "")))


def _is_plate_row(row: dict | None) -> bool:
    return bool(row) and row.get("role") == ee.ROLE_VISUAL_PLATE


# ---------------------------------------------------------------------------
# 読み出し
# ---------------------------------------------------------------------------


def list_plates(session: Any, document_id: str, *, statuses: list[str] | None = None) -> list[dict]:
    """document の図の行を ``evidence.order`` 順に返す。

    ``statuses`` が None なら candidate / approved / dismissed（superseded は返さない）。
    """
    wanted = tuple(statuses) if statuses is not None else DEFAULT_LIST_STATUSES
    if not wanted:
        return []
    rows = ee.list_for_document(
        session,
        str(document_id),
        element_type=ee.ELEMENT_TYPE_DOCUMENT,
        status=wanted[0] if len(wanted) == 1 else None,
        role=ee.ROLE_VISUAL_PLATE,
    )
    return _sort_rows([r for r in rows if _is_plate_row(r) and r.get("status") in wanted])


def get_plate(session: Any, plate_id: str) -> dict | None:
    """図の行 1 件（``role='visual_plate'`` でなければ None）。"""
    row = ee.get_by_id(session, plate_id)
    return row if _is_plate_row(row) else None


def approved_plates_for_document(session: Any, document_id: str) -> list[dict]:
    """承認済みの図だけを ``order`` 順に返す（discuss 開幕の配信・学習者の音声配信が読む）。"""
    return list_plates(session, document_id, statuses=[ee.STATUS_APPROVED])


def learner_plates_for_document(session: Any, document_id: str) -> list[dict]:
    """学習者に見せうる図（承認済み + 候補）を ``order`` 順に返す（discuss 開幕の配信が読む）。

    見送り・superseded は返さない。候補のうちどれを出すかは ``projection.project_plates_for_learner``
    が決める（オーナー裁定 PV-O1「見せる」）。
    """
    return list_plates(session, document_id, statuses=[ee.STATUS_APPROVED, ee.STATUS_CANDIDATE])


def dismissed_plate_keys(session: Any, document_id: str) -> set[tuple[str, str]]:
    """見送り済みの図の ``(plate_type, 空白を除いた題)`` の集合。"""
    keys: set[tuple[str, str]] = set()
    for row in list_plates(session, document_id, statuses=[ee.STATUS_DISMISSED]):
        evidence = _evidence(row)
        keys.add((str(evidence.get("plate_type") or ""), normalize_title(evidence.get("title"))))
    return keys


# ---------------------------------------------------------------------------
# 鮮度（素材の指紋。議論のきっかけと同じ関数）
# ---------------------------------------------------------------------------


def document_material_state(document_id: str) -> dict:
    """採用 run の成果から ``{"has_material": bool, "fingerprint": str | None}`` を返す。

    ``fingerprint`` は ``core.discuss.authoring.compute_source_fingerprint``（議論のきっかけと
    同じ値）。指紋の素材が無いとき・読めないときは None（鮮度を判定しない — 「判定できない」を
    「古い」と同じ形にしない）。``has_material`` は図解の素材（論文の骨格か中心命題）が在るか。
    読み出しの失敗は ``has_material=False`` / ``fingerprint=None`` に倒す（fail-soft）。
    """
    try:
        from core.discuss.authoring import compute_source_fingerprint, has_fingerprint_source
        from core.document_pipeline import persistence

        artifacts = persistence.document_run_artifacts(str(document_id), policy="adopted")
        artifacts = artifacts if isinstance(artifacts, dict) else {}
    except Exception:  # noqa: BLE001
        logger.warning("visual explainer: artifact read failed for %s", document_id, exc_info=True)
        return {"has_material": False, "fingerprint": None}

    has_material = bool(artifacts.get("paper_skeleton")) or bool(artifacts.get("thesis_reconstruction"))
    fingerprint: str | None = None
    try:
        if has_fingerprint_source(artifacts):
            fingerprint = compute_source_fingerprint(artifacts)
    except Exception:  # noqa: BLE001
        logger.warning("visual explainer: fingerprint failed for %s", document_id, exc_info=True)
        fingerprint = None
    return {"has_material": has_material, "fingerprint": fingerprint}


# ---------------------------------------------------------------------------
# 書き込み（状態遷移のみ）
# ---------------------------------------------------------------------------


def _normalize_findings(review_findings: list[dict] | None) -> list[dict]:
    out: list[dict] = []
    for raw in review_findings or []:
        try:
            finding = schema.ReviewFinding.model_validate(raw)
        except Exception:  # noqa: BLE001 — 形の崩れた指摘はその 1 件だけ捨てる
            continue
        out.append(finding.model_dump())
    return out


def _draft_from(plate: dict) -> schema.PlateDraft:
    if not isinstance(plate, dict):
        raise ValueError("plate must be an object")
    fields = {k: plate[k] for k in schema.PlateDraft.model_fields if k in plate}
    draft = schema.PlateDraft.model_validate(fields)
    schema.validate_spec(draft.plate_type, draft.spec)
    return draft


def save_candidates(
    session: Any,
    document_id: str,
    plates: list[dict],
    *,
    created_by: str,
    source_fingerprint: str,
    language: str,
    review_findings: list[dict],
    verification_ran: bool,
) -> list[str]:
    """検査を通した図（``schema.PlateDraft`` の dict の列）を candidate として保存し、行 ID を返す。

    - 既存の候補だけを superseded に倒す（承認済み・見送り済み・議論のきっかけは動かさない
      — PV6。倒す範囲のキーは ``insert_candidates`` の（要素の種別・要素・kind・role））。
    - 見送り済みの図と ``plate_type`` が同じで題（空白を除いて比較）が同じ候補は外す
      （作り直しで復活させない）。
    - 保存する図が 0 枚なら SQL を発行せず（既存の候補を倒さず）空リストを返す。
    - 各図の dict は ``PlateDraft`` のキーに加えて任意の ``order``（無ければ並び順）と
      ``flags``（``reconstructed`` / ``counts_need_check``）を持てる。
    - ``flags.verified_separately``（真偽）を持つ図は、引数の ``verification_ran`` ではなくその値を使う
      （特有の概念の図は本体とは別の呼び出しで照合する）。
    - ``review_findings`` は ``plate_order`` が一致する図の行に、``plate_order`` が None の
      指摘は order が最小の行に入れる（同じ指摘を全行に重複させない）。保存しない図
      （見送り済みと重なって外した図など）を指す指摘はどの行にも入らない。
    - 仕様（``validate_spec``）を通らない図があれば ``ValueError``（何も書かない）。
    """
    if not plates:
        return []

    prepared: list[dict] = []
    for idx, plate in enumerate(plates):
        draft = _draft_from(plate)
        raw_order = plate.get("order") if isinstance(plate, dict) else None
        try:
            order = int(raw_order) if raw_order is not None else idx
        except (TypeError, ValueError):
            order = idx
        raw_flags = plate.get("flags") if isinstance(plate.get("flags"), dict) else {}
        prepared.append({"draft": draft, "order": order, "flags": raw_flags})

    if not prepared:
        return []

    dismissed = dismissed_plate_keys(session, document_id)
    prepared = [
        p
        for p in prepared
        if (p["draft"].plate_type, normalize_title(p["draft"].title)) not in dismissed
    ]
    if not prepared:
        return []

    findings = _normalize_findings(review_findings)
    orders = {p["order"] for p in prepared}
    min_order = min(orders)
    findings_by_order: dict[int, list[dict]] = {}
    for finding in findings:
        target = finding.get("plate_order")
        if target is None:
            findings_by_order.setdefault(min_order, []).append(finding)
        elif target in orders:
            findings_by_order.setdefault(int(target), []).append(finding)

    items: list[dict] = []
    for p in prepared:
        draft: schema.PlateDraft = p["draft"]
        caption = draft.caption.strip()
        caption_is_title = not caption
        evidence = {
            "plate_type": draft.plate_type,
            "order": p["order"],
            "title": draft.title,
            "spec": draft.spec,
            "narration": draft.narration,
            "section": draft.section if draft.section in schema.STORED_PLATE_SECTIONS else "",
            "general_note": draft.general_note.strip()[: schema.GENERAL_NOTE_MAX_CHARS],
            "overlay": draft.overlay.model_dump(),
            "sources": [s.model_dump() for s in draft.sources],
            "notes": list(draft.notes),
            "flags": {
                "reconstructed": bool(p["flags"].get("reconstructed")),
                "counts_need_check": bool(p["flags"].get("counts_need_check")),
                # 図ごとの値があればそれを使う（特有の概念の図は本体とは別に照合する）。
                "verification_ran": bool(
                    p["flags"]["verified_separately"]
                    if p["flags"].get("verified_separately") is not None
                    else verification_ran
                ),
                FLAG_CAPTION_IS_TITLE: caption_is_title,
            },
            "review_findings": findings_by_order.get(p["order"], []),
            "source_fingerprint": str(source_fingerprint or ""),
            "language": str(language or "ja"),
        }
        items.append(
            {
                "element_type": ee.ELEMENT_TYPE_DOCUMENT,
                "element_id": str(document_id),
                "kind": ee.KIND_CONTEXTUAL,
                "role": ee.ROLE_VISUAL_PLATE,
                "body": draft.title if caption_is_title else caption,
                "evidence": evidence,
                "created_by": str(created_by or "") or ee.PIPELINE_CREATED_BY,
            }
        )

    created = ee.insert_candidates(session, str(document_id), items)
    return [row["id"] for row in created]


def update_plate_text(
    session: Any,
    plate_id: str,
    *,
    body: str | None = None,
    narration: str | None = None,
    user_id: str | None = None,
) -> dict | None:
    """説明文（body）・読み上げ原稿（evidence.narration）の編集。

    既存の ``update_body`` と同じ「新しい行を作って旧行を倒す」。evidence は原稿（と
    caption の印）だけを差し替えて写す。仕様（spec）は v1 では直さない。新しい行の dict を
    返す（``id`` は新しい行の ID — 音声は行の ID に結び付くので、編集で古い音声が切れる）。

    - 対象が無ければ None。role が ``visual_plate`` でない行・どちらも渡されない・上限超過は
      ``ValueError``。candidate / approved 以外の行は ``ElementExplanationError``（conflict）。
    - ``body`` に空文字を渡すと caption なし（``body`` 列には題を入れて印を立てる）。
    - 新しい行の status・承認者・承認日時は旧行のまま（承認済みの図の言い回しだけ直せる）。
    """
    if not str(user_id or "").strip():
        raise ValueError("user_id is required")
    if body is None and narration is None:
        raise ValueError("body or narration is required")

    existing = ee.get_by_id(session, plate_id)
    if existing is None:
        return None
    if existing.get("role") != ee.ROLE_VISUAL_PLATE:
        raise ValueError("not a visual plate")
    if existing["status"] not in (ee.STATUS_CANDIDATE, ee.STATUS_APPROVED):
        raise ee.ElementExplanationError(
            f"cannot edit visual plate with status={existing['status']!r}",
            kind="conflict",
        )

    evidence = dict(_evidence(existing))
    flags = dict(evidence.get("flags") if isinstance(evidence.get("flags"), dict) else {})
    new_body = str(existing.get("body") or "")

    if narration is not None:
        narration_text = str(narration).strip()
        if len(narration_text) > schema.NARRATION_MAX_CHARS:
            raise ValueError("narration is too long")
        evidence["narration"] = narration_text

    if body is not None:
        body_text = str(body).strip()
        if len(body_text) > schema.CAPTION_MAX_CHARS:
            raise ValueError("body is too long")
        if body_text:
            new_body = body_text
            flags[FLAG_CAPTION_IS_TITLE] = False
        else:
            new_body = str(evidence.get("title") or "").strip() or new_body
            flags[FLAG_CAPTION_IS_TITLE] = True
    evidence["flags"] = flags

    if not new_body.strip():
        raise ValueError("body is required")

    superseded = session.execute(
        sa_text(
            """
            UPDATE element_explanations
            SET status = :superseded
            WHERE id = CAST(:id AS uuid) AND status = :current_status
            RETURNING id
            """
        ),
        {
            "id": plate_id,
            "superseded": ee.STATUS_SUPERSEDED,
            "current_status": existing["status"],
        },
    ).fetchone()
    if superseded is None:
        raise ee.ElementExplanationError(
            "concurrent update detected on visual plate; reload and retry",
            kind="conflict",
        )

    return ee._insert_row(  # noqa: SLF001 — update_body と同じ「新しい行」の書き方を共有する
        session,
        document_id=existing["document_id"],
        element_type=existing["element_type"],
        element_id=existing["element_id"],
        kind=existing["kind"],
        body=new_body,
        evidence=evidence,
        status=existing["status"],
        created_by=str(user_id),
        reviewed_by=existing.get("reviewed_by"),
        reviewed_at=existing.get("reviewed_at"),
        role=ee.ROLE_VISUAL_PLATE,
    )


__all__ = [
    "DEFAULT_LIST_STATUSES",
    "FLAG_CAPTION_IS_TITLE",
    "approved_plates_for_document",
    "learner_plates_for_document",
    "dismissed_plate_keys",
    "document_material_state",
    "get_plate",
    "list_plates",
    "narration_hash",
    "normalize_title",
    "plate_order",
    "save_candidates",
    "update_plate_text",
]
