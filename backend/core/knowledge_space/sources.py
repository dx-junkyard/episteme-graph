"""知識の空間 — 読み取り（SELECT のみ・``docs/features/knowledge_space_design.md`` §5 / §9）。

- 論文に触れる関数は ``allowed_document_ids`` を**必須のキーワード引数**に持ち、SQL の内側で
  ``= ANY(...)`` に絞る。空集合なら SQL を出さない（KS3・fail-closed）。
- 既存の読み手を呼ぶ: カードの行の解釈は ``core.method_cards.store.card_row`` /
  ``core.attack_patterns.store.card_row``、地図は ``core.atlas_store``（凍結版の一覧と履歴）と
  ``core.atlas_correspondence.build_node_resolver``（現行版への読み替え）。
- 論文をまたぐ「候補を含む現れ方」の読み口は既存に無い（既存は 1 論文ずつか確定だけ）ので、
  ここで 1 表 1 文の SELECT を持つ（N+1 にしない）。
- セッションは呼び出し側が管理する。書き込みの SQL を書かない（KS1）。

FastAPI / LLM を import しない。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Iterable

from sqlalchemy import text as sa_text

logger = logging.getLogger(__name__)

_LINK_STATUSES = ["candidate", "confirmed"]

# 文の出所の語（正本は ``schema``。ここは参照だけ）。
from core.knowledge_space.schema import (  # noqa: E402
    NOTE_KIND_ANALYSIS as _NOTE_ANALYSIS,
    NOTE_KIND_NONE as _NOTE_NONE,
    NOTE_KIND_PAPER as _NOTE_PAPER,
    NOTE_ROLE_CONCESSION as _ROLE_CONCESSION,
    NOTE_ROLE_OBSTACLE as _ROLE_OBSTACLE,
)
_PLACEMENT_STATUSES = ["confirmed", "inferred"]


def _uuid_list(values: Iterable[Any] | None) -> list[str]:
    out: set[str] = set()
    for value in values or ():
        try:
            out.add(str(uuid.UUID(str(value).strip())))
        except (ValueError, AttributeError, TypeError):
            continue
    return sorted(out)


def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


# ---------------------------------------------------------------------------
# ライブラリのエントリ（論文に触れない）
# ---------------------------------------------------------------------------

_ENTRY_SQL = """
    SELECT id::text AS id, entry_type, name, aliases, summary, body, review_status, status,
           latest_version_no, candidate_key, source_document_ids
      FROM library_entries
     WHERE status = 'active'
       AND review_status <> 'dismissed'
"""


def load_entries(session: Any) -> list[dict]:
    """active・見送りでないエントリ。手法・攻略の型のカードは既存の ``card_row`` で解釈して添える。"""
    from core.attack_patterns import store as attack_store
    from core.method_cards import store as method_store

    rows = session.execute(sa_text(_ENTRY_SQL)).mappings().fetchall()
    out: list[dict] = []
    for raw in rows:
        data = dict(raw)
        method_row = method_store.card_row(data) if str(data.get("candidate_key") or "").startswith("mc|") else None
        attack_row = attack_store.card_row(data) if data.get("entry_type") == "strategy" else None
        out.append({
            "entry_id": str(data.get("id") or "").lower(),
            "entry_type": str(data.get("entry_type") or ""),
            "name": str(data.get("name") or ""),
            "aliases": [str(a) for a in _as_list(data.get("aliases")) if str(a or "").strip()],
            "summary": str(data.get("summary") or ""),
            "review_status": str(data.get("review_status") or ""),
            "source_document_ids": [str(d).lower() for d in _as_list(data.get("source_document_ids")) if d],
            "method_card": method_row,
            "attack_card": attack_row,
        })
    return out


# ---------------------------------------------------------------------------
# 論文に触れる読み取り（allowed_document_ids 必須）
# ---------------------------------------------------------------------------


def load_document_titles(session: Any, *, allowed_document_ids: Iterable[Any]) -> dict[str, str]:
    """``{document_id: 題}``（読める論文だけ）。"""
    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return {}
    rows = session.execute(
        sa_text(
            "SELECT id::text AS id, COALESCE(NULLIF(title, ''), NULLIF(filename, ''), '') AS title "
            "FROM documents WHERE id = ANY(CAST(:docs AS uuid[]))"
        ),
        {"docs": docs},
    ).mappings().fetchall()
    return {str(r.get("id") or "").lower(): str(r.get("title") or "") for r in rows if r.get("id")}


def load_document_rows(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """読める論文の行 ``[{id, title, filename, source_url, created_at, arxiv_id, arxiv_title}]``。

    題の見分け（``core.workbench.titles.display_titles``）と、同じ論文の別の取り込みの判定
    （``core.document_refs.representative_document_ids``）の材料。題がファイル名のままの行は
    arXiv のメタデータの写しの題を ``arxiv_title`` に添える（読めなければ空）。
    """
    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    rows = session.execute(
        sa_text(
            "SELECT id::text AS id, COALESCE(title, '') AS title, COALESCE(filename, '') AS filename, "
            "COALESCE(source_url, '') AS source_url, created_at "
            "FROM documents WHERE id = ANY(CAST(:docs AS uuid[]))"
        ),
        {"docs": docs},
    ).mappings().fetchall()
    from core.paper_discovery.schema import arxiv_id_from_filename, normalize_arxiv_id
    from core.workbench.titles import looks_like_filename

    out: list[dict] = []
    for raw in rows:
        row = dict(raw)
        row["id"] = str(row.get("id") or "").lower()
        row["arxiv_id"] = (
            normalize_arxiv_id(row.get("source_url")) or arxiv_id_from_filename(str(row.get("filename") or "")) or ""
        )
        row["arxiv_title"] = ""
        out.append(row)
    wanted = sorted({r["arxiv_id"] for r in out if r["arxiv_id"] and looks_like_filename(r["title"], r["filename"])})
    if wanted:
        try:
            cached = session.execute(
                sa_text(
                    "SELECT arxiv_id, title FROM paper_discovery_arxiv_metadata_cache "
                    "WHERE arxiv_id = ANY(CAST(:ids AS text[]))"
                ),
                {"ids": wanted},
            ).fetchall()
            titles = {str(a): str(t or "") for a, t in cached or []}
        except Exception:  # noqa: BLE001 — 写しが読めなければファイル名のまま
            logger.debug("knowledge_space: arxiv metadata cache unavailable", exc_info=True)
            try:
                session.rollback()
            except Exception:  # noqa: BLE001
                pass
            titles = {}
        for row in out:
            row["arxiv_title"] = titles.get(row["arxiv_id"], "")
    return out


def load_identity_appearances(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """同一性リンク（候補・確定）→ ``[{entry_id, document_id, sure, note}]``。"""
    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    rows = session.execute(
        sa_text(
            "SELECT instance_document_id::text AS document_id, shared_part_id::text AS entry_id, "
            "status FROM element_identity_links "
            "WHERE status = ANY(:statuses) AND instance_document_id = ANY(CAST(:docs AS uuid[])) "
            "ORDER BY created_at, id"
        ),
        {"statuses": _LINK_STATUSES, "docs": docs},
    ).mappings().fetchall()
    out: list[dict] = []
    for raw in rows:
        # ``local_expression`` は部品の論文の中での呼び名（label / name）で、文ではない。名前を「」で
        # 線に添えると論文の文と見分けがつかない（第 1 周 B3）ので、線には文を添えない。
        out.append({
            "entry_id": str(raw.get("entry_id") or "").lower(),
            "document_id": str(raw.get("document_id") or "").lower(),
            "sure": str(raw.get("status") or "") == "confirmed",
            "note": "",
            "note_kind": _NOTE_NONE,
        })
    return out


def load_method_kind_appearances(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """手法の型の読み取り（候補・確定）→ ``[{card_key, document_id, sure, note}]``。

    行 → カードのキーは手法のカードの解決器（``reading_kind_key`` / ``reading_family``）を通す。
    """
    from core.method_cards import resolve as mc_resolve
    from core.method_cards import vocab as mc_vocab

    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    from core.attack_patterns.material import step_ref_of

    # 引用が論文の本文（チャンク・逐語の根拠）に逐語で含まれるときだけ「論文の文」（第 1 周 B3）。
    # 型の読み取りの材料には解析の要約も入るため、引用そのものは論文の文とは限らない。
    rows = session.execute(
        sa_text(
            "SELECT m.document_id::text AS document_id, m.family, m.kind_key, m.status, m.evidence_quote, "
            "s.agent_derivation_id, s.agent_step_id, "
            "(COALESCE(m.evidence_quote, '') <> '' AND ("
            " EXISTS (SELECT 1 FROM chunks c WHERE c.document_id = m.document_id "
            "         AND strpos(c.text, m.evidence_quote) > 0)"
            " OR EXISTS (SELECT 1 FROM knowledge_evidence e WHERE e.document_id = m.document_id "
            "         AND e.superseded_at IS NULL AND strpos(e.evidence_text, m.evidence_quote) > 0)"
            ")) AS quote_in_paper "
            "FROM method_step_kinds m "
            "LEFT JOIN knowledge_derivation_steps s ON s.id = m.step_id AND s.superseded_at IS NULL "
            "WHERE m.status = ANY(:statuses) "
            "AND m.document_id = ANY(CAST(:docs AS uuid[])) ORDER BY m.created_at, m.id"
        ),
        {"statuses": _LINK_STATUSES, "docs": docs},
    ).mappings().fetchall()
    out: list[dict] = []
    for raw in rows:
        reading = {"family": raw.get("family"), "kind_key": raw.get("kind_key")}
        kind = mc_resolve.reading_kind_key(reading)
        family = mc_resolve.reading_family(reading)
        card_key = mc_vocab.card_key_for_kind(kind) if kind else (
            mc_vocab.card_key_for_family(family) if family else ""
        )
        if not card_key:
            continue
        out.append({
            "card_key": card_key,
            "document_id": str(raw.get("document_id") or "").lower(),
            "sure": str(raw.get("status") or "") == "confirmed",
            "note": str(raw.get("evidence_quote") or ""),
            "note_kind": _NOTE_PAPER if raw.get("quote_in_paper") else _NOTE_ANALYSIS,
            "step": step_ref_of(raw) if raw.get("agent_step_id") else "",
        })
    return out


def load_attack_appearances(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """攻略の読み取り（候補・確定）→ ``[{entry_id, document_id, sure, note, note_kind, notes, concession_kind}]``。

    ``notes`` = 何に阻まれたか・何を手放したかの文。参照（``obstacle_claim_keys`` /
    ``concession_claim_keys``）の解決と、論文の逐語の選び方は**攻略の型の層の読み手をそのまま呼ぶ**
    （``core.attack_patterns.derive.load_ref_index`` = live の主張 + ``pick_source_quote`` で
    ``knowledge_evidence`` の sentence_quote / source_quote）。SQL と選び方を書き直さない（第 2 周 X1）。

    - 逐語が取れたら、その逐語を「論文の文」で出す。
    - 取れなければ主張の文を「解析の要約」で出す（由来 ``origin`` だけで「論文の文」にしない — 由来が span でも
      解析が書き直した文がある）。
    - 妨げと手放したものが同じ文なら 1 行にまとめる（``NOTE_ROLE_BOTH``）。手放すものの型が「何も手放さない」なら、
      手放した文の役を「何を手放したか」と言わない（``NOTE_ROLE_CONCESSION_UNDER_NOTHING``）。

    読み手は論文ごとに呼ぶ（読み取りのある論文の数だけ。読み取りの無い論文には SQL を出さない）。
    AI は読み取りの文を書かない（AK2）ので、ここに AI の文は入らない。
    """
    from core.attack_patterns import derive as ak_derive
    from core.attack_patterns.readings_store import row_from_raw
    from core.attack_patterns.vocab import CONCESSION_NOTHING

    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    rows = session.execute(
        sa_text(
            "SELECT document_id::text AS document_id, strategy_entry_id::text AS entry_id, status, "
            "concession_kind, obstacle_claim_keys, concession_claim_keys "
            "FROM paper_attack_readings WHERE status = ANY(:statuses) "
            "AND document_id = ANY(CAST(:docs AS uuid[])) ORDER BY created_at, id"
        ),
        {"statuses": _LINK_STATUSES, "docs": docs},
    ).mappings().fetchall()
    parsed: list[tuple[str, dict, dict]] = []
    by_doc: dict[str, list[dict]] = {}
    for raw in rows:
        if not raw.get("entry_id"):
            continue
        row = row_from_raw(dict(raw))
        doc = str(raw.get("document_id") or "").lower()
        parsed.append((doc, dict(raw), row))
        # 手順の参照は渡さない（主張の解決だけを使う）。
        by_doc.setdefault(doc, []).append({
            "obstacle_claim_keys": list(row.get("obstacle_claim_keys") or []),
            "concession_claim_keys": list(row.get("concession_claim_keys") or []),
        })
    claims: dict[str, dict] = {}
    for doc, key_rows in by_doc.items():
        try:
            claims[doc] = ak_derive.load_ref_index(session, doc, key_rows).get("claims") or {}
        except Exception:  # noqa: BLE001 — 読めない論文の文は添えない（線は出す）
            logger.warning("knowledge_space: attack claim lookup failed for %s", doc, exc_info=True)
            try:
                session.rollback()
            except Exception:  # noqa: BLE001
                pass
            claims[doc] = {}
    out: list[dict] = []
    for doc, raw, row in parsed:
        concession_kind = str(row.get("concession_kind") or "")
        found: dict[str, dict] = {}
        for role, field in (("obstacle", "obstacle_claim_keys"), ("concession", "concession_claim_keys")):
            for key in row.get(field) or []:
                note = attack_claim_note(claims.get(doc, {}).get(key))
                if note is not None:
                    found[role] = note
                    break
        notes = merge_attack_notes(found.get("obstacle"), found.get("concession"),
                                   nothing_given_up=concession_kind == CONCESSION_NOTHING)
        out.append({
            "entry_id": str(raw.get("entry_id") or "").lower(),
            "document_id": doc,
            "sure": str(raw.get("status") or "") == "confirmed",
            "note": notes[0]["text"] if notes else "",
            "note_kind": notes[0]["kind"] if notes else _NOTE_NONE,
            "notes": notes,
            "concession_kind": concession_kind,
        })
    return out


def attack_claim_note(claim: Any) -> dict | None:
    """攻略の読み取りの主張 1 つ → ``{text, kind}``（純関数・第 2 周 X1）。

    ``derive.load_ref_index`` の主張（``text`` と、逐語が取れたときだけ ``source_quote``）を受ける。
    逐語があれば逐語を「論文の文」、無ければ主張の文を「解析の要約」。
    """
    if not isinstance(claim, dict):
        return None
    quote = claim.get("source_quote")
    if isinstance(quote, dict) and str(quote.get("text") or "").strip():
        # 段落しか取れなかったときも、段落の中に当の文が見つかっていれば、その文（逐語の切り出し）を出す。
        # 行の欄は短いので、段落の頭から切ると当の文が欄の外に落ち、別の文が根拠に見える（第 3 周 B）。
        sentence = str(quote.get("sentence") or "").strip()
        if sentence:
            return {"text": sentence, "kind": _NOTE_PAPER, "scope": ""}
        return {"text": str(quote["text"]), "kind": _NOTE_PAPER, "scope": str(quote.get("scope") or "")}
    text = str(claim.get("text") or "").strip()
    if text:
        return {"text": text, "kind": _NOTE_ANALYSIS}
    return None


def merge_attack_notes(obstacle: dict | None, concession: dict | None, *, nothing_given_up: bool = False) -> list[dict]:
    """妨げと手放したものの文 → 線に添える文の列（純関数・第 2 周 X2）。

    同じ文（空白・大文字小文字・末尾の句点だけ違うものを含む）なら 1 行にまとめ、役の名前で「同じ文」と分かるようにする。
    手放すものの型が「何も手放さない」なら、手放した文の役を「何を手放したか」と言わない。
    """
    from core.knowledge_space.schema import (
        NOTE_ROLE_BOTH,
        NOTE_ROLE_BOTH_PARAGRAPH,
        NOTE_ROLE_BOTH_UNDER_NOTHING,
        NOTE_SCOPE_PARAGRAPH,
        NOTE_ROLE_CONCESSION_UNDER_NOTHING,
        note_identity,
    )

    concession_role = NOTE_ROLE_CONCESSION_UNDER_NOTHING if nothing_given_up else _ROLE_CONCESSION
    if obstacle and concession and note_identity(obstacle["text"]) == note_identity(concession["text"]):
        # 論文の文を先に（片方だけ逐語なら逐語の方を残す）。
        keep = obstacle if obstacle["kind"] == _NOTE_PAPER or concession["kind"] != _NOTE_PAPER else concession
        if nothing_given_up:
            role = NOTE_ROLE_BOTH_UNDER_NOTHING
        elif keep.get("scope") == NOTE_SCOPE_PARAGRAPH:
            role = NOTE_ROLE_BOTH_PARAGRAPH
        else:
            role = NOTE_ROLE_BOTH
        return [_with_scope({"role_label": role, "text": keep["text"], "kind": keep["kind"]}, keep)]
    notes: list[dict] = []
    if obstacle:
        notes.append(_with_scope({"role_label": _ROLE_OBSTACLE, "text": obstacle["text"], "kind": obstacle["kind"]},
                                 obstacle))
    if concession:
        notes.append(_with_scope({"role_label": concession_role, "text": concession["text"],
                                  "kind": concession["kind"]}, concession))
    return notes


def _with_scope(note: dict, source: dict) -> dict:
    if source.get("scope"):
        note["scope"] = str(source["scope"])
    return note


def load_placements(session: Any, *, allowed_document_ids: Iterable[Any]) -> list[dict]:
    """論文の位置づけ（confirmed / inferred）→ ``[{domain_key, node_id, document_id, sure, note}]``。

    ``node_id`` は保存されたまま（現行版への読み替えは builder が地図の解決器で行う）。
    """
    docs = _uuid_list(allowed_document_ids)
    if not docs:
        return []
    rows = session.execute(
        sa_text(
            "SELECT document_id::text AS document_id, domain_key, node_id, status, evidence, "
            "COALESCE(perspective, '') AS perspective "
            "FROM landscape_placements WHERE status = ANY(:statuses) "
            "AND document_id = ANY(CAST(:docs AS uuid[])) ORDER BY created_at, id"
        ),
        {"statuses": _PLACEMENT_STATUSES, "docs": docs},
    ).mappings().fetchall()
    from core.landscape import schema as landscape_schema

    out: list[dict] = []
    for raw in rows:
        quote = ""
        label = ""
        for item in _as_list(raw.get("evidence")):
            if isinstance(item, dict) and str(item.get("quote") or "").strip():
                quote = str(item["quote"])
                label = landscape_schema.evidence_source_label(item)
                break
        out.append({
            "domain_key": str(raw.get("domain_key") or ""),
            "node_id": str(raw.get("node_id") or ""),
            "document_id": str(raw.get("document_id") or "").lower(),
            "sure": str(raw.get("status") or "") == "confirmed",
            "note": quote,
            # 位置づけの根拠の引用は、解析がまとめた主張か、論文全体の再構成文からの引用（verbatim の検査は
            # その材料に対してで、論文の原文に対してではない）。「論文の文」とは言わず、知識ランドスケープの
            # 出所の印（``landscape.schema.evidence_source_label``）をそのまま札にする（第 3 周 A）。
            "note_kind": _NOTE_ANALYSIS if quote else _NOTE_NONE,
            "note_kind_label": label,
            "perspective": str(raw.get("perspective") or ""),
        })
    return out


# ---------------------------------------------------------------------------
# 凍結済みの地図（論文に触れない）
# ---------------------------------------------------------------------------


def load_frozen_maps(session: Any) -> list[dict]:
    """凍結版のある分野すべて → ``[{domain_key, domain_name, lifecycle, skeleton, resolver}]``。

    現行の骨格は凍結版の履歴の最新（無ければ ``load_learner_skeleton`` の同梱へ縮退）。
    読み替えは ``build_node_resolver``（履歴が読めなければ現行骨格だけで組む）。
    """
    from core import atlas_correspondence, atlas_store

    out: list[dict] = []
    for domain in atlas_store.list_domains(session) or []:
        domain_key = str(domain.get("domain_key") or "")
        if not domain_key or not str(domain.get("frozen_version") or ""):
            continue
        try:
            history = atlas_store.load_frozen_history(session, domain_key)
        except Exception:  # noqa: BLE001 — 読み取り専用。巻き戻して続ける
            logger.warning("knowledge_space: frozen history unavailable for %s", domain_key, exc_info=True)
            try:
                session.rollback()
            except Exception:  # noqa: BLE001
                pass
            history = []
        skeleton = history[-1] if history else atlas_store.load_learner_skeleton(domain_key, session)
        if skeleton is None:
            continue
        resolver = atlas_correspondence.build_node_resolver(history or [skeleton])
        out.append({
            "domain_key": domain_key,
            "domain_name": str(domain.get("domain_name") or ""),
            "lifecycle": str(domain.get("lifecycle") or "active"),
            "skeleton": skeleton,
            "resolver": resolver,
        })
    return out


# ---------------------------------------------------------------------------
# まとめ
# ---------------------------------------------------------------------------


def load_space_material(session: Any, *, allowed_document_ids: Iterable[Any]) -> dict:
    """builder の材料（固定の本数の SELECT・N+1 にしない）。

    戻り値: ``{visible_document_ids, documents, document_rows, entries, appearances, method_appearances, placements, maps}``。
    """
    visible = _uuid_list(allowed_document_ids)
    rows = load_document_rows(session, allowed_document_ids=visible)
    return {
        "visible_document_ids": visible,
        "documents": {r["id"]: str(r.get("title") or r.get("filename") or "") for r in rows},
        "document_rows": rows,
        "entries": load_entries(session),
        "appearances": (
            load_identity_appearances(session, allowed_document_ids=visible)
            + load_attack_appearances(session, allowed_document_ids=visible)
        ),
        "method_appearances": load_method_kind_appearances(session, allowed_document_ids=visible),
        "placements": load_placements(session, allowed_document_ids=visible),
        "maps": load_frozen_maps(session),
    }


__all__ = [
    "attack_claim_note",
    "load_attack_appearances",
    "load_document_rows",
    "load_document_titles",
    "load_entries",
    "load_frozen_maps",
    "load_identity_appearances",
    "load_method_kind_appearances",
    "load_placements",
    "load_space_material",
    "merge_attack_notes",
]
