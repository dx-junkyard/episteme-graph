"""共通部品に結ばれた教材の部品の「論文での所在」（章の見出し・印字番号）を引く（読み時・保存しない）。

正本: ``docs/features/shared_library_vision_design.md`` §12.6（goal_loop r1 是正・IK-1210）。

教員が「確定した部品が論文のどこに現れるか」を一覧から辿れなかった（T1-1）。
一覧のために巨大な論文層（paper-layer）を丸ごと組み立てない — 必要な行だけを ``_live`` ビューから
引き、章の解決は論文層と同じ規則（``core.graph_paper_layer.builder._PaperIndex.resolve_section``・
章 → block_id → 未特定）を ``document_structure`` の 1 stage だけで行う（二重実装しない）。

- 推定しない（PL3 と同じ）: 実所在が引けなければ章は空で、所在の文は「章を特定できません」。
- 内部 ID を表示しない（PL7）: 章は見出し、式は印字番号（``式 (12)``）。番号の無い式は
  「番号なしの式」とだけ言い、式本文で代用しない（本文は候補カードが別に描く）。
- 数値（頁番号など）は出さない。
- FastAPI 非 import・fail-soft（引けない行は所在なしで返す）。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Iterable

from sqlalchemy import text as sa_text

logger = logging.getLogger(__name__)

#: 所在の文の型（正本。画面は素通し）。
LOCATION_LINE_SECTION_EQUATION = "章「{section}」の{equation}"
LOCATION_LINE_SECTION = "章「{section}」"
LOCATION_LINE_EQUATION_ONLY = "{equation}（章を特定できません）"
LOCATION_UNKNOWN_LINE = "論文での所在を特定できません。"
UNNUMBERED_EQUATION_LABEL = "番号なしの式"

#: 1 回の解決で読む document の上限（一覧ではなく詳細・候補カード用。重い全件走査をしない）。
MAX_DOCUMENTS_PER_CALL = 40


def _text(value: Any) -> str:
    return str(value or "").strip()


def printed_equation_label(record: Any) -> str:
    """式の印字番号だけ（``式 (12)``）。番号が無ければ ``番号なしの式``（式本文で代用しない）。"""
    from core.graph_paper_layer.schema import equation_display_label

    label = equation_display_label(record if isinstance(record, dict) else {})
    if label.startswith("式 ("):
        return label
    return UNNUMBERED_EQUATION_LABEL


def location_line(section_title: str, equation_label: str) -> str:
    section = _text(section_title)
    equation = _text(equation_label)
    if section and equation:
        return LOCATION_LINE_SECTION_EQUATION.format(section=section, equation=equation)
    if section:
        return LOCATION_LINE_SECTION.format(section=section)
    if equation and equation != UNNUMBERED_EQUATION_LABEL:
        return LOCATION_LINE_EQUATION_ONLY.format(equation=equation)
    return LOCATION_UNKNOWN_LINE


def _default_structure_loader(document_id: str) -> dict:
    from core.document_pipeline.persistence import document_run_artifacts

    artifacts = document_run_artifacts(document_id, stages=["document_structure"])
    return artifacts if isinstance(artifacts, dict) else {}


def _equation_rows(session: Any, pairs: list[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    """``(document_id, agent_equation_id)`` → ``{section_id, block_id, payload}``（1 クエリ）。"""
    if not pairs:
        return {}
    docs = sorted({d for d, _e in pairs})
    eqs = sorted({e for _d, e in pairs})
    rows = session.execute(
        sa_text(
            "SELECT document_id::text, agent_equation_id, COALESCE(section_id, ''), "
            "COALESCE(block_id, ''), agent_payload, COALESCE(label, '') "
            "FROM knowledge_equations_live "
            "WHERE document_id = ANY(CAST(:docs AS uuid[])) AND agent_equation_id = ANY(:eqs)"
        ),
        {"docs": docs, "eqs": eqs},
    ).fetchall()
    out: dict[tuple[str, str], dict] = {}
    for row in rows:
        payload = row[4] if isinstance(row[4], dict) else {}
        if not payload.get("label") and row[5]:
            payload = {**payload, "label": row[5]}
        out.setdefault((str(row[0]), str(row[1])), {
            "section_id": str(row[2] or ""), "block_id": str(row[3] or ""), "payload": payload,
        })
    return out


def _anchor_equations(session: Any, links: list[dict]) -> dict[str, tuple[str, str]]:
    """リンク ID → 所在の手がかりにする式 ``(document_id, agent_equation_id)``。

    式はそのもの / 記号は定義する式の先頭 / 部品は結ばれた式の先頭 / 理論モジュールは
    生む式（外へ出す式 → 生む式）の先頭 / 式の手順は出力の式 → 入力の式の先頭。主張は式を持たないので、ここでは扱わない。
    """
    anchors: dict[str, tuple[str, str]] = {}
    by_type: dict[str, list[dict]] = {}
    for link in links:
        by_type.setdefault(_text(link.get("instance_element_type")), []).append(link)
    for link in by_type.get("equation", []):
        anchors[_text(link.get("id"))] = (_text(link.get("instance_document_id")), _text(link.get("instance_element_id")))

    def _first(value: Any) -> str:
        if isinstance(value, (list, tuple)):
            for v in value:
                if _text(v):
                    return _text(v)
        return ""

    specs = (
        ("symbol", "SELECT document_id::text, agent_symbol_id, defining_equation_ids, used_in_equation_ids "
                   "FROM knowledge_symbols_live WHERE agent_symbol_id = ANY(:ids)"),
        ("theory_component", "SELECT document_id::text, id::text, linked_equation_ids, NULL "
                             "FROM theory_components_live WHERE id = ANY(CAST(:ids AS uuid[]))"),
        ("theory_module", "SELECT document_id::text, id::text, output_equation_ids, produced_equation_ids "
                          "FROM knowledge_theory_modules_live WHERE id = ANY(CAST(:ids AS uuid[]))"),
        # 手法のカード Phase 3（§22.2）: 式の手順は出力の式 → 入力の式の先頭。live の手順だけ。
        ("derivation_step", "SELECT document_id::text, id::text, output_equation_ids, input_equation_ids "
                            "FROM knowledge_derivation_steps "
                            "WHERE id = ANY(CAST(:ids AS uuid[])) AND superseded_at IS NULL"),
    )
    for element_type, sql in specs:
        group = by_type.get(element_type) or []
        ids = sorted({_text(l.get("instance_element_id")) for l in group} - {""})
        if not ids:
            continue
        try:
            rows = session.execute(sa_text(sql), {"ids": ids}).fetchall()
        except Exception:  # noqa: BLE001 — 所在は表示の補助（fail-soft）
            logger.debug("location anchor lookup failed for %s", element_type, exc_info=True)
            session.rollback()
            continue
        found = {(str(r[0]), str(r[1])): _first(r[2]) or _first(r[3]) for r in rows}
        for link in group:
            key = (_text(link.get("instance_document_id")), _text(link.get("instance_element_id")))
            eq = found.get(key, "")
            if eq:
                anchors[_text(link.get("id"))] = (key[0], eq)
    return anchors


def _chunk_anchors(session: Any, links: list[dict], skip: set[str]) -> dict[str, tuple[str, str]]:
    """式を持たない部品だけ、代表チャンク（``primary_chunk_id``）の章 / block → ``(section_id, block_id)``。"""
    group = [
        l for l in links
        if _text(l.get("instance_element_type")) == "theory_component" and _text(l.get("id")) not in skip
    ]
    ids = sorted({_text(l.get("instance_element_id")) for l in group} - {""})
    if not ids:
        return {}
    # 代表チャンク → 無ければ結ばれた主張（同じ論文の agent ID）の先頭のチャンク。
    rows = session.execute(
        sa_text(
            "SELECT c.id::text, COALESCE(ch.section_id, ''), ch.block_ids "
            "FROM theory_components_live c "
            "LEFT JOIN LATERAL ("
            "  SELECT cl.chunk_id FROM theory_claims_live cl "
            "   WHERE cl.document_id = c.document_id AND cl.chunk_id IS NOT NULL "
            "     AND cl.agent_claim_id = ANY(ARRAY(SELECT jsonb_array_elements_text("
            "           CASE WHEN jsonb_typeof(c.linked_claim_ids) = 'array' THEN c.linked_claim_ids ELSE '[]'::jsonb END)))"
            "   ORDER BY cl.agent_claim_id LIMIT 1"
            ") cl ON TRUE "
            "JOIN chunks ch ON ch.id = COALESCE(c.primary_chunk_id, cl.chunk_id) "
            "WHERE c.id = ANY(CAST(:ids AS uuid[]))"
        ),
        {"ids": ids},
    ).fetchall()
    found: dict[str, tuple[str, str]] = {}
    for row in rows:
        blocks = row[2] if isinstance(row[2], (list, tuple)) else []
        first_block = next((_text(b) for b in blocks if _text(b)), "")
        found[str(row[0])] = (str(row[1] or ""), first_block)
    return {
        _text(l.get("id")): found[_text(l.get("instance_element_id"))]
        for l in group
        if _text(l.get("instance_element_id")) in found
    }


def resolve_link_locations(
    session: Any,
    links: Iterable[dict],
    *,
    structure_loader: Callable[[str], dict] | None = None,
) -> dict[str, dict]:
    """同一性リンク ID → ``{document_id, section_title, equation_label, location_line}``。

    ``links`` は同一性リンクの dict（``id`` / ``instance_document_id`` / ``instance_element_type`` /
    ``instance_element_id``）。**可視性は呼び出し側が通してから渡す**（ここでは絞らない）。
    """
    from core.graph_paper_layer.builder import _PaperIndex

    link_list = [l for l in links if isinstance(l, dict) and _text(l.get("id"))]
    if not link_list:
        return {}
    loader = structure_loader or _default_structure_loader
    try:
        anchors = _anchor_equations(session, link_list)
        eq_rows = _equation_rows(session, sorted(set(anchors.values())))
    except Exception:  # noqa: BLE001
        logger.debug("location equation lookup failed", exc_info=True)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        anchors, eq_rows = {}, {}
    try:
        chunk_anchors = _chunk_anchors(session, link_list, set(anchors))
    except Exception:  # noqa: BLE001
        logger.debug("location chunk lookup failed", exc_info=True)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        chunk_anchors = {}

    indexes: dict[str, Any] = {}
    docs = sorted({_text(l.get("instance_document_id")) for l in link_list} - {""})[:MAX_DOCUMENTS_PER_CALL]
    for doc in docs:
        try:
            indexes[doc] = _PaperIndex({"document_structure": loader(doc).get("document_structure") or {}}, [], [])
        except Exception:  # noqa: BLE001 — 章が引けなくても式番号は言う
            logger.debug("document structure unavailable for %s", doc, exc_info=True)

    out: dict[str, dict] = {}
    for link in link_list:
        link_id = _text(link.get("id"))
        doc = _text(link.get("instance_document_id"))
        anchor = anchors.get(link_id)
        row = eq_rows.get(anchor) if anchor else None
        section_title = ""
        equation_label = ""
        section_hint: tuple[str, str] | None = None
        if row is not None:
            equation_label = printed_equation_label(row["payload"])
            section_hint = (row["section_id"], row["block_id"])
        elif link_id in chunk_anchors:
            section_hint = chunk_anchors[link_id]
        index = indexes.get(doc)
        if index is not None and section_hint is not None:
            section_id = index.resolve_section(section_hint[0], section_hint[1])
            if section_id:
                section_title = _text(index.section_entry(section_id).get("title"))
        entry = {
            "document_id": doc,
            "section_title": section_title,
            "equation_label": equation_label,
            "location_line": location_line(section_title, equation_label),
        }
        if row is not None and _text(link.get("instance_element_type")) == "equation":
            # IK-1300: 式そのもののリンクは、行の local_expression に頼らず式本文と表示名を読み時に解決する
            # （人が結んだ行は local_expression が空で、式も名前も出なかった。機械の候補と同じ経路）。
            from core.graph_paper_layer.schema import equation_display_label, equation_display_latex

            entry["equation_latex"] = equation_display_latex(row["payload"], 400)
            entry["equation_name"] = equation_display_label(row["payload"])
        out[link_id] = entry
    return out


def fill_local_expression(local: Any, location: dict | None) -> dict:
    """表示用の local_expression（保存値は変えない）。名前・式が空なら所在の解決結果で埋める。"""
    base = dict(local) if isinstance(local, dict) else {}
    loc = location or {}
    if not _text(base.get("name")) and _text(loc.get("equation_name")):
        base["name"] = _text(loc.get("equation_name"))
    if not _text(base.get("notation")) and _text(loc.get("equation_latex")):
        base["notation"] = _text(loc.get("equation_latex"))
    return base
