"""2 本の論文の部品を並べて比べる — 教員向け API（paper_pair_compare_design.md §6）。

- ``GET /api/admin/documents/{document_a}/compare/{document_b}``  教員以上・両方とも閲覧できること

読み取り専用（書き込み・保存・LLM・埋め込み呼び出しなし = PC1）。不可視と不在は同じ 404（PC2）。
ルーター自身が ``/api/admin`` プレフィックスを持ち、``main.py`` から直接 include する（Tier 3-17c）。
教員向けの表示投影は ``TeacherDisplayRoute``（DP7）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from dependencies import _require_teacher
from display_route import TeacherDisplayRoute
from routes.theory_components import _ensure_document_viewable

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["paper-compare"], route_class=TeacherDisplayRoute)


def _canonical_document_id(chunks: list[dict], fallback: str) -> str:
    for chunk in chunks or []:
        if chunk.get("document_id"):
            return str(chunk["document_id"])
    return fallback


def _build(document_a: str, document_b: str) -> dict:
    """core の純関数への薄い間接層（テストはこれを差し替える）。"""
    from core.paper_compare import build_paper_comparison

    return build_paper_comparison(document_a, document_b)


def _unavailable() -> dict:
    from core.paper_compare import schema

    return {
        "available": False,
        "facts": [schema.FACT_CLOSED_WORLD, "比較を組み立てられませんでした。時間をおいて開き直してください。"],
    }


@router.get("/documents/{document_a}/compare/{document_b}", response_model=None)
def get_paper_comparison(
    document_a: str,
    document_b: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """2 本の論文の式・記号・手続きを「両方にある / A だけ / B だけ」に分ける（読み時導出）。"""
    chunks_a = _ensure_document_viewable(document_a, current_user)
    chunks_b = _ensure_document_viewable(document_b, current_user)
    doc_a = _canonical_document_id(chunks_a, document_a)
    doc_b = _canonical_document_id(chunks_b, document_b)
    try:
        return _build(doc_a, doc_b)
    except Exception:  # noqa: BLE001 — 500 にせず事実文で縮退する
        logger.warning("paper_compare: build failed for %s / %s", doc_a, doc_b, exc_info=True)
        return _unavailable()
