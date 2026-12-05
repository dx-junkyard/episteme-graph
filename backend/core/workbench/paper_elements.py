"""論文の中の式・理論モジュールの一覧（部品の現れ方のピッカー・非 LLM・読み取り専用）。

S2-F6 / S1 所見 6: 「現れ方を結ぶ」が自由記入の欄だけで、式の番号を知らない利用者は結べず、
内部 ID（``eq_tex_b88``）を手で写すとカードにその内部 ID がそのまま出ていた。

- **読める論文だけ（WB3）**: ``allowed_document_ids`` は必須キーワード引数。範囲外は ``None``。
- **軽く読む**: 式は ``knowledge_equations_live``、モジュールは ``knowledge_theory_modules_live`` の
  必要な列だけ。章の題は ``document_structure`` の artifact だけを読む（paper-layer・
  component-graph のような巨大な射影は使わない）。
- **内部 ID を表示しない（PL7）**: 表示は印字番号 → 式の先頭 → 定義する記号の順のラベル
  （``graph_paper_layer.schema.equation_display_label``）と LaTeX。ID は操作の宛先としてだけ返す。
"""

from __future__ import annotations

import logging
from typing import Any, Iterable, Mapping, Sequence

from sqlalchemy import text as sa_text

from core.workbench import store

logger = logging.getLogger(__name__)

#: 1 論文から返す式・モジュールの上限（ピッカーの一覧。越えた分は ``truncated`` で正直に返す）。
MAX_EQUATIONS = 400
MAX_MODULES = 200
MAX_LATEX_CHARS = 600

ELEMENT_EQUATION = "equation"
ELEMENT_THEORY_MODULE = "theory_module"
#: 実在を確かめられる現れ方の種別（それ以外は自由記入のメモとして受け付ける）。
VERIFIABLE_ELEMENT_TYPES: tuple[str, ...] = (ELEMENT_EQUATION, ELEMENT_THEORY_MODULE)


def looks_like_internal_id(value: Any) -> bool:
    """解析の内部 ID の形（``eq_tex_b88`` など）か。画面に出さない判定に使う（PL7）。"""
    from core.display_projection import is_internal_id_token

    return is_internal_id_token(value)


def _json_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip().startswith("["):
        import json

        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def equation_item(row: Mapping[str, Any], section_titles: Mapping[str, str] | None = None) -> dict:
    """``knowledge_equations_live`` の 1 行を表示用の項目に（純関数）。"""
    from core.graph_paper_layer import schema as pl_schema

    latex = str(row.get("latex") or "")
    record = {
        "label": str(row.get("label") or ""),
        "source_extraction": {"latex": latex},
        "defined_symbols": _json_list(row.get("defined_symbols")),
    }
    section_id = str(row.get("section_id") or "")
    return {
        "element_type": ELEMENT_EQUATION,
        "element_id": str(row.get("agent_equation_id") or ""),
        "display_label": pl_schema.equation_display_label(record),
        "latex": pl_schema.equation_display_latex(record, MAX_LATEX_CHARS),
        "section_id": section_id,
        "section_title": (section_titles or {}).get(section_id, ""),
        "page": row.get("page"),
    }


def module_item(row: Mapping[str, Any]) -> dict:
    label = str(row.get("visual_label") or row.get("label") or "").strip()
    return {
        "element_type": ELEMENT_THEORY_MODULE,
        "element_id": str(row.get("agent_module_key") or ""),
        "display_label": label or "（名前のない理論モジュール）",
        "theory_object": str(row.get("theory_object") or ""),
        "level": str(row.get("level") or ""),
    }


def _natural(value: Any) -> tuple:
    """``sec_10`` が ``sec_2`` の前に来ないように、数字の並びを数として比べる鍵。"""
    import re

    return tuple(int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(value or "")))


def _equation_order(row: Mapping[str, Any]) -> tuple:
    page = row.get("page")
    return (page if isinstance(page, int) else 10**9, _natural(row.get("section_id")), _natural(row.get("agent_equation_id")))


def _section_titles(session: Any, document_id: str) -> dict[str, str]:
    """``{section_id: 見出し}``（document_structure だけを読む。読めなければ空 = 章名なしで続ける）。"""
    try:
        from core.document_pipeline.persistence import document_run_artifacts

        artifacts = document_run_artifacts(
            document_id, policy="adopted", session=session, stages=("document_structure",)
        ) or {}
    except TypeError:
        # stages を受けない版の persistence では全段を読むことになるので、章名を諦める。
        return {}
    except Exception:  # noqa: BLE001
        logger.debug("workbench paper elements: structure unavailable", exc_info=True)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {}
    structure = artifacts.get("document_structure") if isinstance(artifacts, Mapping) else None
    sections = (structure or {}).get("sections") if isinstance(structure, Mapping) else None
    out: dict[str, str] = {}
    for section in sections or []:
        if not isinstance(section, Mapping):
            continue
        sid = str(section.get("section_id") or "")
        title = " ".join(str(section.get("title") or "").split())
        number = str(section.get("section_number") or "").strip()
        if sid and title:
            out[sid] = f"{number} {title}".strip() if number else title
    return out


def list_paper_elements(
    session: Any,
    *,
    document_id: str,
    allowed_document_ids: Iterable[Any],
    with_sections: bool = True,
) -> dict | None:
    """論文の式とモジュールの一覧。読めない論文は ``None``（呼び出し側は 404）。"""
    allowed = store.allowed_set(allowed_document_ids)
    doc = store._uuid(document_id)  # noqa: SLF001 — store の UUID 正規化を共有する
    if not doc or doc not in allowed:
        return None
    equations: list[dict] = []
    modules: list[dict] = []
    eq_truncated = False
    mod_truncated = False
    try:
        rows = session.execute(
            sa_text(
                """
                SELECT agent_equation_id, label, latex, section_id, page, defined_symbols
                  FROM knowledge_equations_live
                 WHERE document_id = CAST(:doc AS uuid)
                   AND document_id::text = ANY(CAST(:allowed AS text[]))
                   AND COALESCE(agent_equation_id, '') <> ''
                 ORDER BY page NULLS LAST, section_id, agent_equation_id
                 LIMIT :limit
                """
            ),
            {"doc": doc, "allowed": allowed, "limit": MAX_EQUATIONS + 1},
        ).mappings().fetchall()
        rows = sorted(rows or [], key=_equation_order)
        eq_truncated = len(rows) > MAX_EQUATIONS
        titles = _section_titles(session, doc) if (rows and with_sections) else {}
        equations = [equation_item(r, titles) for r in rows[:MAX_EQUATIONS]]
    except Exception:  # noqa: BLE001 — 表の無い環境でも一覧は空で返す
        logger.debug("workbench paper elements: equations unavailable", exc_info=True)
        session.rollback()
    try:
        rows = session.execute(
            sa_text(
                """
                SELECT agent_module_key, level, label, visual_label, theory_object
                  FROM knowledge_theory_modules_live
                 WHERE document_id = CAST(:doc AS uuid)
                   AND document_id::text = ANY(CAST(:allowed AS text[]))
                   AND COALESCE(agent_module_key, '') <> ''
                 ORDER BY level, agent_module_key
                 LIMIT :limit
                """
            ),
            {"doc": doc, "allowed": allowed, "limit": MAX_MODULES + 1},
        ).mappings().fetchall()
        rows = list(rows or [])
        mod_truncated = len(rows) > MAX_MODULES
        modules = [module_item(r) for r in rows[:MAX_MODULES]]
    except Exception:  # noqa: BLE001
        logger.debug("workbench paper elements: modules unavailable", exc_info=True)
        session.rollback()
    return {
        "document_id": doc,
        "equations": equations,
        "modules": modules,
        "truncated": bool(eq_truncated or mod_truncated),
    }


def resolve_elements(
    session: Any,
    *,
    document_id: str,
    element_refs: Sequence[tuple[str, str]],
    allowed_document_ids: Iterable[Any],
) -> dict[tuple[str, str], dict]:
    """``{(element_type, element_id): 項目}``（実在するものだけ。読めない論文は空）。"""
    wanted = {(t, i) for t, i in element_refs if t in VERIFIABLE_ELEMENT_TYPES and i}
    if not wanted:
        return {}
    listing = list_paper_elements(
        session, document_id=document_id, allowed_document_ids=allowed_document_ids, with_sections=True
    )
    if not listing:
        return {}
    out: dict[tuple[str, str], dict] = {}
    for item in [*listing["equations"], *listing["modules"]]:
        key = (item["element_type"], item["element_id"])
        if key in wanted:
            out[key] = item
    return out


__all__ = [
    "ELEMENT_EQUATION",
    "ELEMENT_THEORY_MODULE",
    "VERIFIABLE_ELEMENT_TYPES",
    "equation_item",
    "list_paper_elements",
    "looks_like_internal_id",
    "module_item",
    "resolve_elements",
]
