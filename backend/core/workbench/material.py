"""作業台の AI に渡す素材表（非 LLM・決定論。設計書 §7）。

枠の範囲の論文ごとに、題・中心の問い・中心命題（``thesis_reconstruction`` / ``paper_skeleton`` の
adopted artifact）と、いまの置き方（どのノードか / はみ出し / まだ置かれていない）を、持ち手
（``D1``, ``D2`` …）つきの表にする。反例役（``challenger.py``）と対立する枠（``rival.py``）が
同じ表を使う。

- **WB3 読める論文の中でだけ働く**: ``allowed_document_ids`` は**必須キーワード引数**。範囲は
  ``fit.scope_documents``（枠の scope と読める論文の積）で決め、題が解決できた論文だけを載せる。
- **上限**: :data:`schema.MAX_MATERIAL_DOCUMENTS`。超えたら先頭で切らず、はみ出し → まだ
  置かれていない → 置けた、の順に残し、省いた事実を ``coverage`` と事実文で返す。
- **出所の区別**: 「いまの置き方」は作業台の自動計算・本人の操作の記録で、論文の内容ではない。
  逐語の根拠として受け付ける文（:func:`source_texts_for`）には入れない。
- 論文由来の文は ``strip_control_sequences`` を通し、上限で切る（プロンプトの untrusted 区画は
  ``prompt.py`` が組む）。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Iterable, Mapping, Sequence

from core.text_hygiene import strip_control_sequences
from core.workbench import schema
from core.workbench import fit as wb_fit
from core.workbench import store

logger = logging.getLogger(__name__)

STATE_OVERFLOW = "overflow"
STATE_UNPLACED = "unplaced"
STATE_PLACED = "placed"
#: 上限を超えたときに残す順（先に来るものを優先して残す）。
STATE_PRIORITY: tuple[str, ...] = (STATE_OVERFLOW, STATE_UNPLACED, STATE_PLACED)

TRUNCATION_REASON = "max_material_documents"


def normalize_ws(value: Any) -> str:
    return " ".join(str(value or "").split())


def clean_text(value: Any, limit: int = schema.MAX_MATERIAL_TEXT_CHARS) -> str:
    """論文由来・本人由来の文を、制御文字を除き空白を詰めて上限で切る。"""
    return normalize_ws(strip_control_sequences(str(value or "")))[:limit]


def _text_of(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        return str(value.get("text") or "")
    return ""


def thesis_from_artifacts(artifacts: Mapping[str, Any] | None) -> dict[str, str]:
    """adopted artifact から中心の問いと中心命題を取り出す（無ければ空文字）。

    中心命題は ``thesis_reconstruction.central_thesis.text``、無ければ
    ``paper_skeleton.headline_claim.text``。中心の問いは thesis → skeleton の順。
    """
    arts = artifacts if isinstance(artifacts, Mapping) else {}
    thesis = arts.get("thesis_reconstruction") if isinstance(arts.get("thesis_reconstruction"), Mapping) else {}
    skeleton = arts.get("paper_skeleton") if isinstance(arts.get("paper_skeleton"), Mapping) else {}
    question = _text_of(thesis.get("central_question")) or _text_of(skeleton.get("central_question"))
    central = _text_of(thesis.get("central_thesis")) or _text_of(skeleton.get("headline_claim"))
    return {"central_question": clean_text(question), "central_thesis": clean_text(central)}


def default_thesis_loader(session: Any, document_ids: Sequence[str]) -> dict[str, dict[str, str]]:
    """論文ごとの中心の問い・中心命題（``document_run_artifacts(policy="adopted")`` だけを読む）。"""
    from core.document_pipeline.persistence import document_run_artifacts

    out: dict[str, dict[str, str]] = {}
    for doc in document_ids:
        try:
            # 中心命題に要る 2 段だけを読む（全段の artifact を 30 本ぶん読むとメモリを食う）。
            try:
                artifacts = document_run_artifacts(
                    str(doc),
                    policy="adopted",
                    session=session,
                    stages=("thesis_reconstruction", "paper_skeleton"),
                ) or {}
            except TypeError:  # stages を受けない版の persistence（読み込み範囲の絞り込みなし）
                artifacts = document_run_artifacts(str(doc), policy="adopted", session=session) or {}
        except Exception:  # noqa: BLE001 — その論文だけ題のみに縮退する
            logger.debug("workbench material: artifacts unavailable for %s", doc, exc_info=True)
            try:
                session.rollback()
            except Exception:  # noqa: BLE001
                pass
            artifacts = {}
        out[str(doc)] = thesis_from_artifacts(artifacts)
    return out


def placement_states(placements: Iterable[Mapping[str, Any]]) -> dict[str, dict]:
    """置き方の行から論文ごとの ``{state, node_id, node_ids, source}``（行が無い論文は含めない）。

    2 軸の枠では論文 × 軸で行が並ぶ（migration 104）。1 つでもノードに置かれていれば ``placed``
    で、置かれたノードをすべて ``node_ids`` に持つ（``node_id`` は先頭）。
    """
    from core.workbench import fit as _fit  # fit は material を import しない（循環なし）

    out: dict[str, dict] = {}
    for row in _fit.effective_placements(list(placements or ())):
        doc = str(row.get("document_id") or "")
        if not doc:
            continue
        node_id = row.get("node_id")
        if row.get("status") == schema.PLACEMENT_STATUS_REJECTED:
            node_id = None
        entry = out.setdefault(doc, {"state": STATE_OVERFLOW, "node_id": None, "node_ids": [], "source": row.get("source")})
        if node_id:
            entry["node_ids"].append(str(node_id))
            entry["state"] = STATE_PLACED
            entry["node_id"] = entry["node_ids"][0]
            entry["source"] = row.get("source")
    return out


def _state_line(entry: Mapping[str, Any], node_labels: Mapping[str, str]) -> str:
    state = entry.get("state")
    if state == STATE_OVERFLOW:
        return "はみ出し（どのノードにも置かれていない）"
    if state == STATE_PLACED:
        ids = list(entry.get("node_ids") or ([entry.get("node_id")] if entry.get("node_id") else []))
        names = [node_labels.get(i or "", "") for i in ids]
        names = [n for n in names if n]
        who = "本人が置いた" if entry.get("source") == schema.PLACEMENT_SOURCE_SELF else "自動の配置"
        if names:
            return "".join(f"「{n}」" for n in names) + f"に置かれている（{who}）"
        return f"置かれている（{who}）"
    return "まだ置かれていない（当てはまりを計算していない）"


_HANDLE_RE = re.compile(r"(?<![0-9A-Za-z_])D([0-9]{1,3})(?![0-9A-Za-z_])")


def replace_handles(text: Any, material: Mapping[str, Any]) -> str:
    """AI の文に出たプロンプト内の論文の持ち手（``D5`` など）を、論文の題「…」に置き換える。

    持ち手はプロンプトの中だけの番号で、利用者には意味が無い（S1 所見 7・S2-F8）。反例役と
    対立する枠の**保存の前**にここを通す（表示経路ごとに直さない）。素材表に無い持ち手は残す。
    """
    value = str(text or "")
    if not value:
        return value
    titles = {
        str(doc.get("handle")): clean_text(doc.get("title"), 80)
        for doc in material.get("documents") or []
        if doc.get("handle") and doc.get("title")
    }
    if not titles:
        return value

    def _sub(match: "re.Match[str]") -> str:
        handle = "D" + match.group(1)
        title = titles.get(handle)
        return f"「{title}」" if title else match.group(0)

    return _HANDLE_RE.sub(_sub, value)


def frame_section(frame: Mapping[str, Any], nodes: Sequence[Mapping[str, Any]]) -> dict:
    """本人が書いた枠（問い・生きたノード）を素材の形にする。"""
    live = [n for n in nodes if n.get("status", schema.NODE_STATUS_ACTIVE) == schema.NODE_STATUS_ACTIVE]
    live = live[: schema.MAX_MATERIAL_NODES]
    labels = {str(n.get("id")): clean_text(n.get("label"), schema.MAX_LABEL_CHARS) for n in live}
    out_nodes = []
    for n in live:
        out_nodes.append(
            {
                "id": str(n.get("id")),
                "kind": n.get("kind"),
                "kind_label": schema.WORKBENCH_NODE_KIND_LABELS.get(n.get("kind"), ""),
                "label": labels[str(n.get("id"))],
                "description": clean_text(n.get("description")),
                "parent_label": labels.get(str(n.get("parent_id") or ""), ""),
            }
        )
    return {
        "title": clean_text(frame.get("title"), schema.MAX_TITLE_CHARS),
        "question": clean_text(frame.get("question")),
        "nodes": out_nodes,
    }


def select_documents(
    scope_docs: Sequence[str],
    states: Mapping[str, Mapping[str, Any]],
    *,
    limit: int = schema.MAX_MATERIAL_DOCUMENTS,
) -> tuple[list[str], list[str]]:
    """上限まで残す論文と省いた論文（はみ出しを優先して残す。同じ状態の中は元の順）。"""
    ranked = sorted(
        enumerate(scope_docs),
        key=lambda pair: (
            STATE_PRIORITY.index((states.get(pair[1]) or {}).get("state", STATE_UNPLACED)),
            pair[0],
        ),
    )
    kept = [doc for _i, doc in ranked[: max(0, int(limit))]]
    kept_set = set(kept)
    omitted = [doc for doc in scope_docs if doc not in kept_set]
    # 渡す順は元の範囲の順（持ち手 D1… が状態で並び替わらないように）。
    return [doc for doc in scope_docs if doc in kept_set], omitted


def build_material_from_parts(
    *,
    frame: Mapping[str, Any],
    nodes: Sequence[Mapping[str, Any]],
    scope_docs: Sequence[str],
    placements: Sequence[Mapping[str, Any]],
    titles: Mapping[str, str],
    theses: Mapping[str, Mapping[str, str]] | None = None,
    allowed_document_ids: Iterable[Any],
    limit: int = schema.MAX_MATERIAL_DOCUMENTS,
) -> dict:
    """素材表（純関数）。題の無い論文・読めない論文は載せない。"""
    allowed = set(store.allowed_set(allowed_document_ids))
    candidates = [d for d in scope_docs if d in allowed and clean_text(titles.get(d), schema.MAX_TITLE_CHARS)]
    states = placement_states(p for p in placements if str(p.get("document_id") or "") in allowed)
    kept, omitted = select_documents(candidates, states, limit=limit)
    frame_part = frame_section(frame, nodes)
    node_labels = {n["id"]: n["label"] for n in frame_part["nodes"]}
    theses = theses or {}
    documents: list[dict] = []
    handles: dict[str, str] = {}
    title_only = False
    for index, doc in enumerate(kept, start=1):
        handle = f"D{index}"
        thesis = theses.get(doc) or {}
        entry = states.get(doc) or {"state": STATE_UNPLACED, "node_id": None, "source": None}
        question = clean_text(thesis.get("central_question"))
        central = clean_text(thesis.get("central_thesis"))
        if not question and not central:
            title_only = True
        documents.append(
            {
                "handle": handle,
                "document_id": doc,
                "title": clean_text(titles.get(doc), schema.MAX_TITLE_CHARS),
                "central_question": question,
                "central_thesis": central,
                "state": entry["state"],
                "state_line": _state_line(entry, node_labels),
            }
        )
        handles[handle] = doc
    facts: list[str] = []
    if omitted:
        facts.append(schema.FACT_MATERIAL_TRUNCATED)
    if title_only:
        facts.append(schema.FACT_MATERIAL_TITLE_ONLY)
    population = len(candidates)
    coverage = {
        "population": population,
        "processed": len(kept),
        "truncated": population - len(kept),
        "reasons": [TRUNCATION_REASON] if omitted else [],
        "unit": "document",
    }
    return {
        "frame": frame_part,
        "documents": documents,
        "handles": handles,
        "omitted_document_ids": omitted,
        "coverage": coverage,
        "facts": facts,
    }


def build_material(
    session: Any,
    *,
    frame: Mapping[str, Any],
    nodes: Sequence[Mapping[str, Any]],
    placements: Sequence[Mapping[str, Any]],
    titles: Mapping[str, str],
    allowed_document_ids: Iterable[Any],
    thesis_loader: Callable[[Any, Sequence[str]], Mapping[str, Mapping[str, str]]] | None = None,
    limit: int = schema.MAX_MATERIAL_DOCUMENTS,
) -> dict:
    """範囲を決め、上限で選んだ論文だけ中心命題を読み、素材表を返す。"""
    allowed = store.allowed_set(allowed_document_ids)
    scope_docs = wb_fit.scope_documents(frame, allowed)
    allowed_set_ = set(allowed)
    candidates = [d for d in scope_docs if d in allowed_set_ and clean_text(titles.get(d), schema.MAX_TITLE_CHARS)]
    states = placement_states(p for p in placements if str(p.get("document_id") or "") in allowed_set_)
    kept, _omitted = select_documents(candidates, states, limit=limit)
    loader = thesis_loader or default_thesis_loader
    try:
        theses = loader(session, kept) if kept else {}
    except Exception:  # noqa: BLE001 — 中心命題が読めなければ題だけで続ける
        logger.debug("workbench material: thesis loader failed", exc_info=True)
        theses = {}
    return build_material_from_parts(
        frame=frame,
        nodes=nodes,
        scope_docs=scope_docs,
        placements=placements,
        titles=titles,
        theses=theses,
        allowed_document_ids=allowed,
        limit=limit,
    )


def source_texts_for(material: Mapping[str, Any], handle: str | None) -> list[str]:
    """逐語の根拠として受け付ける文（空白を詰めた形）。

    論文を指す項目はその論文の題・中心の問い・中心命題と枠の文、論文を指さない項目は
    枠の文とすべての論文の文。「いまの置き方」は含めない（論文の内容ではないため）。
    """
    frame = material.get("frame") or {}
    frame_texts = [frame.get("title"), frame.get("question")]
    for node in frame.get("nodes") or []:
        frame_texts += [node.get("label"), node.get("description")]
    doc_texts: list[Any] = []
    for doc in material.get("documents") or []:
        if handle and doc.get("handle") != handle:
            continue
        doc_texts += [doc.get("title"), doc.get("central_question"), doc.get("central_thesis")]
    return [normalize_ws(t) for t in [*doc_texts, *frame_texts] if normalize_ws(t)]


def quote_is_verbatim(quote: Any, texts: Sequence[str]) -> bool:
    q = normalize_ws(strip_control_sequences(str(quote or "")))
    if len(q) < schema.MIN_EVIDENCE_QUOTE_CHARS:
        return False
    return any(q in text for text in texts)


__all__ = [
    "STATE_OVERFLOW",
    "STATE_PLACED",
    "STATE_UNPLACED",
    "build_material",
    "build_material_from_parts",
    "clean_text",
    "default_thesis_loader",
    "frame_section",
    "normalize_ws",
    "placement_states",
    "quote_is_verbatim",
    "replace_handles",
    "select_documents",
    "source_texts_for",
    "thesis_from_artifacts",
]
