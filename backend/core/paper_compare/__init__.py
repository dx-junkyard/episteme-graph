"""2 本の論文の部品を並べて比べる（paper_pair_compare_design.md）。

読み時導出・保存なし・LLM 0 回・埋め込み呼び出し 0 回。権限の判定は呼び出し側（route）の責務。
FastAPI・LLM を import しない。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from . import schema
from .compare import Side, compare_sides

logger = logging.getLogger(__name__)

__all__ = ["Side", "build_paper_comparison", "compare_sides", "schema"]


def build_paper_comparison(
    document_a: str,
    document_b: str,
    *,
    session_factory: Optional[Callable[[], Any]] = None,
    artifacts_loader: Optional[Callable[..., dict]] = None,
) -> dict:
    """``document_a`` と ``document_b`` の比較 DTO（§4）。

    両方とも閲覧できることは呼び出し側が保証する。同じ document どうしは ``available: false``。
    """
    if not document_a or not document_b or document_a == document_b:
        return {"available": False, "facts": [schema.FACT_SAME_DOCUMENT]}
    if session_factory is None:
        from core.postgres import get_session as session_factory  # noqa: N813
    if artifacts_loader is None:
        from core.document_pipeline.persistence import document_run_artifacts as artifacts_loader

    from . import loaders

    session = session_factory()
    try:
        documents = loaders.load_documents(session, [document_a, document_b])
        same_paper = False
        if document_a in documents and document_b in documents:
            try:
                from core.library.identity_candidates import same_paper as _same_paper

                same_paper = bool(_same_paper(documents[document_a], documents[document_b]))
            except Exception:  # noqa: BLE001
                same_paper = False
        sides = [
            loaders.load_side(
                session,
                doc_id,
                str((documents.get(doc_id) or {}).get("title") or ""),
                artifacts_loader=artifacts_loader,
            )
            for doc_id in (document_a, document_b)
        ]
        link_rows = loaders.load_link_rows(session, [document_a, document_b])
        labels = loaders.element_labels(session, link_rows, sides)
        placements, atlas = loaders.load_concept_placements(session, [document_a, document_b])
        attacks = _attack_section(
            session, document_a, document_b,
            title_a=str((documents.get(document_a) or {}).get("title") or ""),
            title_b=str((documents.get(document_b) or {}).get("title") or ""),
        )
    finally:
        session.close()
    result = compare_sides(sides[0], sides[1], link_rows=link_rows, element_labels=labels, same_paper=same_paper,
                           placements=placements, atlas=atlas)
    if attacks is not None:
        result["attacks"] = attacks
    return result


def _attack_section(
    session: Any, document_a: str, document_b: str, *, title_a: str = "", title_b: str = "",
) -> Optional[dict]:
    """「攻略」の区画（攻略の型のライブラリ §10）。確定の段と候補（未確認）の段を分けて返す。

    事実文の主語は論文の題（「この論文」と言わない）。読めなければ ``None``（区画を出さない）。
    """
    try:
        from core.attack_patterns.derive import compare_attacks_for_documents

        return compare_attacks_for_documents(session, document_a, document_b, title_a=title_a, title_b=title_b)
    except Exception:  # noqa: BLE001 — 比較の本体を止めない（fail-soft）
        logger.warning("paper_compare: attack section unavailable", exc_info=True)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
