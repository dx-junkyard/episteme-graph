"""2 本の論文の部品を並べて比べる — 読み出し（paper_pair_compare_design.md §5.1）。

読むのは ``*_live`` ビュー・``documents``・共通ライブラリのリンク行と、artifact のうち
**必要な stage だけ**（``document_structure`` / ``derivation_chain`` / ``equation_semantics`` /
``claim_object_builder`` / ``component_assembly``）。``component_graph`` の artifact と
``graph_json`` は読まない（PC7: 大きい論文でもメモリの増分を小さく保つ — IK-1197 / IK-1207 の教訓）。

権限の判定はしない（呼び出し側の route が両方の document の閲覧ゲートを通す — PC2）。
書き込みはしない（SELECT のみ・保存なし — PC1）。FastAPI・LLM を import しない。
"""

from __future__ import annotations

import re

import json
import logging
from typing import Any, Callable

from .compare import Side, symbol_entry

logger = logging.getLogger(__name__)

#: artifact のうち読む stage（これ以外は読まない — PC7）。
ARTIFACT_STAGES: tuple[str, ...] = (
    "document_structure",
    "derivation_chain",
    "equation_semantics",
    "claim_object_builder",
    "component_assembly",
)

_EQUATIONS_SQL = """
    SELECT document_id::text, agent_equation_id, latex, plain_text, label,
           defined_symbols, agent_payload, section_id, block_id, used_symbols
      FROM knowledge_equations_live
     WHERE document_id = CAST(:document_id AS uuid)
       AND agent_equation_id IS NOT NULL
       AND btrim(agent_equation_id) <> ''
     ORDER BY created_at, id
"""

_SYMBOLS_SQL = """
    SELECT agent_symbol_id, canonical_symbol, notation_variants, definition_evidence_texts,
           defining_equation_ids
      FROM knowledge_symbols_live
     WHERE document_id = CAST(:document_id AS uuid)
     ORDER BY created_at, id
"""

_DOCUMENTS_SQL = """
    SELECT id::text, title, filename, source_url, source_path
      FROM documents
     WHERE id = ANY(CAST(:document_ids AS uuid[]))
"""

_LINKS_SQL = """
    SELECT l.shared_part_id::text, l.instance_document_id::text, l.instance_element_type,
           l.instance_element_id, l.status, e.name, e.entry_type, e.review_status,
           e.mapping_justification, l.mapping_justification
      FROM element_identity_links l
      JOIN library_entries e ON e.id = l.shared_part_id
     WHERE l.instance_document_id = ANY(CAST(:document_ids AS uuid[]))
       AND l.status IN ('confirmed', 'candidate')
       AND COALESCE(e.review_status, 'confirmed') <> 'dismissed'
       AND COALESCE(e.status, 'active') <> 'retired'
"""

_COMPONENT_NAMES_SQL = """
    SELECT id::text, name FROM theory_components_live
     WHERE id::text = ANY(:ids)
"""

_MODULE_LABELS_SQL = """
    SELECT id::text, stable_key, COALESCE(NULLIF(theory_object, ''), label)
      FROM knowledge_theory_modules_live
     WHERE document_id = ANY(CAST(:document_ids AS uuid[]))
"""


def _text(value: Any) -> str:
    return str(value or "").strip()


def _json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _names(value: Any) -> list[str]:
    out: list[str] = []
    for item in _json(value) or []:
        name = item if isinstance(item, str) else (
            (item or {}).get("symbol") or (item or {}).get("canonical_symbol") or (item or {}).get("name")
            if isinstance(item, dict) else ""
        )
        name = _text(name)
        if name and name not in out:
            out.append(name)
    return out


def load_documents(session: Any, document_ids: list[str]) -> dict[str, dict]:
    from sqlalchemy import text as sa_text

    rows = session.execute(sa_text(_DOCUMENTS_SQL), {"document_ids": document_ids}).fetchall()
    return {
        str(r[0]): {"title": r[1], "filename": r[2], "source_url": r[3], "source_path": r[4]}
        for r in rows
    }


def _section_titles(structure: Any) -> tuple[dict[str, str], dict[str, str]]:
    """``({section_id: 章の見出し}, {block_id: section_id})``（論文層と同じ畳み方 — 見出しらしくない
    節は直前の見出しの章へ畳む）。"""
    from core.graph_paper_layer.builder import is_heading_like_title

    data = structure if isinstance(structure, dict) else {}
    sections = [s for s in data.get("sections") or [] if isinstance(s, dict) and _text(s.get("section_id"))]

    def order(item: tuple[int, dict]) -> tuple:
        idx, sec = item
        try:
            return (int(sec.get("order")), idx)
        except (TypeError, ValueError):
            return (idx, idx)

    titles: dict[str, str] = {}
    host = ""
    for _, sec in sorted(enumerate(sections), key=order):
        title = _text(sec.get("title"))
        if title and is_heading_like_title(title):
            host = title
        titles[_text(sec.get("section_id"))] = host
    block_section = {
        _text(b.get("block_id")): _text(b.get("section_id"))
        for b in data.get("blocks") or []
        if isinstance(b, dict) and _text(b.get("block_id")) and _text(b.get("section_id"))
    }
    return titles, block_section


def _display_label(eq: dict) -> str:
    try:
        from core.graph_paper_layer.schema import equation_display_label

        return equation_display_label({
            "label": eq["label"],
            "source_extraction": {"latex": eq["latex"], "plain_text": eq["plain_text"]},
            "defined_symbols": eq.get("defined_raw") or [],
        })
    except Exception:  # noqa: BLE001
        return ""


def load_equations(session: Any, document_id: str, structure: Any) -> list[dict]:
    from sqlalchemy import text as sa_text

    from core.library.identity_candidates import _equation_is_reconstructed, _equation_row

    titles, block_section = _section_titles(structure)
    rows = session.execute(sa_text(_EQUATIONS_SQL), {"document_id": document_id}).fetchall()
    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        eq = _equation_row(tuple(row[:7]))
        if not eq["equation_id"] or eq["equation_id"] in seen:
            continue
        seen.add(eq["equation_id"])
        section_id = _text(row[7]) or block_section.get(_text(row[8]), "")
        eq["section_title"] = titles.get(section_id, "")
        eq["section_id"] = section_id
        eq["defined_raw"] = _json(row[5]) or []
        eq["display_label"] = _display_label(eq)
        eq.pop("defined_raw", None)
        eq["defined_all"] = _names(row[5])
        eq["used_all"] = _names(row[9])
        eq["reconstructed"] = _equation_is_reconstructed(eq["payload"])
        eq.pop("payload", None)  # 大きい agent_payload を持ち回らない（PC7）
        out.append(eq)
    return out


def load_symbols(session: Any, document_id: str) -> list[dict]:
    from sqlalchemy import text as sa_text

    rows = session.execute(sa_text(_SYMBOLS_SQL), {"document_id": document_id}).fetchall()
    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        sym = symbol_entry(row[1], _json(row[2]) or [], _json(row[3]) or [], _json(row[4]) or [])
        if sym is None or sym["keys"][0] in seen:
            continue
        seen.add(sym["keys"][0])
        sym["agent_symbol_id"] = _text(row[0])
        out.append(sym)
    inherit_family_definitions(out)
    return out


_INDEXED_RE = re.compile(r"^(?P<base>.+?)_\{?(?P<index>[0-9]+|[A-Za-z])\}?$")
#: 族を表す添字（``b_i`` = 「b_0, b_1, b_2, … の係数」）。
_FAMILY_INDICES = frozenset("ijklmnaαμν")


def inherit_family_definitions(symbols: list[dict]) -> None:
    """定義の文の無い添字つき記号（``b_1``）に、同じ論文の族の記号（``b_i``）の定義の文を添える（IK-1291）。

    論文は ``b_i`` を「バイアス係数 {b_0, b_1, b_2, …}」と 1 回だけ定義し、個々の ``b_1`` には
    定義の文を書かないことが多い。記号の行は消さず書き換えず、比較の読みでだけ補う
    （``definition_via`` = 族の記号を必ず添え、補ったことを隠さない）。
    """
    families: dict[str, dict] = {}
    for sym in symbols:
        match = _INDEXED_RE.match(str(sym.get("symbol") or ""))
        if match and match.group("index") in _FAMILY_INDICES and sym.get("definition"):
            families.setdefault(match.group("base"), sym)
    if not families:
        return
    for sym in symbols:
        if sym.get("definition"):
            continue
        match = _INDEXED_RE.match(str(sym.get("symbol") or ""))
        if not match or match.group("index") in _FAMILY_INDICES:
            continue
        family = families.get(match.group("base"))
        if family is None:
            continue
        sym["definition"] = family["definition"]
        sym["definition_via"] = family["symbol"]


def load_modules(document_id: str, artifacts: dict) -> list[dict] | None:
    """外枠の理論モジュール（読み時導出・``graph_json`` なし）。導出できなければ ``None``。"""
    if not (artifacts or {}).get("derivation_chain"):
        return None
    try:
        from core.theory_modules import build_theory_modules

        dto = build_theory_modules(document_id=document_id, artifacts=artifacts, graph_json={})
    except Exception:  # noqa: BLE001 — 手続きの区画だけ縮退する
        logger.debug("paper_compare: theory modules unavailable for %s", document_id, exc_info=True)
        return None
    if not dto.get("available"):
        return None
    return [m for m in dto.get("modules") or [] if (m.get("level") or "outer") == "outer"]


_PLACEMENTS_SQL = """
    SELECT document_id::text, domain_key, node_id, perspective, status
      FROM landscape_placements
     WHERE document_id = ANY(CAST(:document_ids AS uuid[]))
       AND status IN ('confirmed', 'inferred', 'review_required')
"""

_DOMAIN_NAMES_SQL = """
    SELECT domain_key, name FROM atlas_domain_meta WHERE domain_key = ANY(:domain_keys)
"""


def load_concept_placements(session: Any, document_ids: list[str]) -> tuple[list[dict], dict]:
    """論文の位置づけ（live な配置）と、分野ごとの読み替え器・ラベル（§9）。

    戻り値は ``(placements, atlas)``。``placements`` の各行は ``current_node_id`` を持つ（現行版へ読み替え、
    対応が付かなければ ``None``）。``atlas`` は ``{domain_key: {"name", "nodes": {node_id: (label, region_label)}}}``。
    読めなければ ``([], {})``（区画だけ縮退する）。SELECT だけ（PC1）。
    """
    from sqlalchemy import text as sa_text

    try:
        rows = session.execute(sa_text(_PLACEMENTS_SQL), {"document_ids": document_ids}).fetchall()
    except Exception:  # noqa: BLE001
        logger.debug("paper_compare: placements unavailable", exc_info=True)
        session.rollback()
        return [], {}
    placements = [
        {
            "document_id": _text(r[0]),
            "domain_key": _text(r[1]),
            "node_id": _text(r[2]),
            "perspective": _text(r[3]),
            "status": _text(r[4]),
        }
        for r in rows
    ]
    domain_keys = sorted({p["domain_key"] for p in placements if p["domain_key"]})
    atlas: dict[str, dict] = {}
    if not domain_keys:
        return placements, atlas
    try:
        from core import atlas_store
        from core.atlas_correspondence import build_node_resolver

        names = {
            _text(r[0]): _text(r[1])
            for r in session.execute(sa_text(_DOMAIN_NAMES_SQL), {"domain_keys": domain_keys}).fetchall()
        }
        for domain_key in domain_keys:
            history = atlas_store.load_frozen_history(session, domain_key)
            resolver = build_node_resolver(history)
            nodes: dict[str, tuple[str, str]] = {}
            if history:
                for region in getattr(history[-1], "regions", ()) or ():
                    nodes[region.id] = (region.label, "")
                    for concept in getattr(region, "concepts", ()) or ():
                        nodes[concept.id] = (concept.label, region.label)
            atlas[domain_key] = {"name": names.get(domain_key, ""), "nodes": nodes}
            for p in placements:
                if p["domain_key"] != domain_key:
                    continue
                resolved = resolver.resolve(p["node_id"]) if resolver.available else {
                    "current_node_id": p["node_id"] if p["node_id"] in nodes else None
                }
                p["current_node_id"] = resolved.get("current_node_id")
    except Exception:  # noqa: BLE001
        logger.debug("paper_compare: atlas unavailable", exc_info=True)
        session.rollback()
        return [], {}
    return placements, atlas


def load_link_rows(session: Any, document_ids: list[str]) -> list[dict]:
    from sqlalchemy import text as sa_text

    try:
        rows = session.execute(sa_text(_LINKS_SQL), {"document_ids": document_ids}).fetchall()
    except Exception:  # noqa: BLE001 — 共通ライブラリの区画だけ縮退する
        logger.debug("paper_compare: library links unavailable", exc_info=True)
        session.rollback()
        return []
    return [
        {
            "entry_id": str(r[0]),
            "document_id": str(r[1]),
            "element_type": _text(r[2]),
            "element_id": _text(r[3]),
            "link_status": _text(r[4]),
            "name": _text(r[5]),
            "entry_type": _text(r[6]),
            "review_status": _text(r[7]) or "confirmed",
            "mapping_justification": _text(r[8]),
            "link_justification": _text(r[9]),
        }
        for r in rows
    ]


def element_labels(session: Any, link_rows: list[dict], sides: list[Side]) -> dict:
    """``{(要素の型, document_id, 要素の ID): 表示名}``（内部 ID を表示名にしない）。"""
    from sqlalchemy import text as sa_text

    labels: dict = {}
    eqs = {(s.document_id, eq["equation_id"]): eq.get("display_label") or "" for s in sides for eq in s.equations}
    syms: dict = {}
    for s in sides:
        for sym in s.symbols:
            syms[(s.document_id, sym.get("agent_symbol_id"))] = sym["symbol"]
    component_ids = sorted({r["element_id"] for r in link_rows if r["element_type"] == "theory_component"})
    components: dict[str, str] = {}
    if component_ids:
        try:
            components = {
                str(r[0]): _text(r[1])
                for r in session.execute(sa_text(_COMPONENT_NAMES_SQL), {"ids": component_ids}).fetchall()
            }
        except Exception:  # noqa: BLE001
            session.rollback()
    modules: dict[str, str] = {}
    if any(r["element_type"] == "theory_module" for r in link_rows):
        try:
            for r in session.execute(
                sa_text(_MODULE_LABELS_SQL), {"document_ids": [s.document_id for s in sides]}
            ).fetchall():
                modules[str(r[0])] = _text(r[2])
                modules[_text(r[1])] = _text(r[2])
        except Exception:  # noqa: BLE001
            session.rollback()
    for row in link_rows:
        key = (row["element_type"], row["document_id"], row["element_id"])
        if row["element_type"] == "equation":
            labels[key] = eqs.get((row["document_id"], row["element_id"]), "")
        elif row["element_type"] == "symbol":
            labels[key] = syms.get((row["document_id"], row["element_id"]), "")
        elif row["element_type"] == "theory_component":
            labels[key] = components.get(row["element_id"], "")
        elif row["element_type"] == "theory_module":
            labels[key] = modules.get(row["element_id"], "")
    return labels


def load_side(session: Any, document_id: str, title: str, *, artifacts_loader: Callable[..., dict]) -> Side:
    try:
        artifacts = artifacts_loader(document_id, stages=ARTIFACT_STAGES) or {}
    except Exception:  # noqa: BLE001 — artifact が引けなければ章と手続きだけ縮退する
        logger.debug("paper_compare: artifacts unavailable for %s", document_id, exc_info=True)
        artifacts = {}
    side = Side(document_id=document_id, title=title)
    side.equations = load_equations(session, document_id, artifacts.get("document_structure"))
    side.symbols = load_symbols(session, document_id)
    side.modules = load_modules(document_id, artifacts)
    return side
