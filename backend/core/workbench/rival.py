"""作業台の対立する枠（``workbench:rival_frame``・1 回の呼び出し。設計書 §7）。

同じ素材表（``material.py``）と本人の枠のノード名（同じ切り方を避けるためだけに渡す）から、
違う切り方の枠を 1 つ出させ、``origin='ai_rival'`` の枠として保存する。続けて当てはまりを
計算する（``fit.compute_fit``。範囲は元の枠と同じ）。

- **WB4 AI は本人の枠を書かない**: 書き込むのは新しい ``ai_rival`` の枠とそのノードだけ。
  本人の枠へ写す操作・ノードを複製する関数は作らない。対立する枠はノード・置き方を変えられない
  （ルートが 409 で拒む。退く = しまう操作だけ受け付ける）。
- **LLM 関数は呼び出し側から注入する**（``structured_fn``。core はテキスト生成関数を名指ししない）。
- 検査: kind は語彙内・label は空でない・本人の枠と同じ名前（空白と大小を無視）は落とす・
  重複は落とす・parent は自分より前に残ったノードの添字だけ。論文を置けるノード（領域・概念）が
  1 つも残らなければ保存しない（``available: False`` + 事実文）。
- AI の説明（どこで切り方が違うか）は列を足さず、question の後ろに
  ``schema.RIVAL_RATIONALE_SEPARATOR`` で添えて保存する。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Iterable, Mapping

from pydantic import BaseModel, Field

from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.text_hygiene import strip_control_sequences
from core.workbench import fit as wb_fit
from core.workbench import material as wb_material
from core.workbench import prompt as wb_prompt
from core.workbench import schema, store

logger = logging.getLogger(__name__)

FEATURE_RIVAL_FRAME = "workbench:rival_frame"
DEFAULT_RIVAL_TITLE = "AI による対立する枠"


class RivalNode(BaseModel):
    kind: str = ""
    label: str = ""
    description: str = ""
    parent: int | None = None


class RivalOutput(BaseModel):
    title: str = ""
    question: str = ""
    nodes: list[RivalNode] = Field(default_factory=list)
    rationale: str = ""


def _as_dict(response: Any) -> dict | None:
    if response is None:
        return None
    if isinstance(response, BaseModel):
        return response.model_dump()
    if isinstance(response, Mapping):
        return dict(response)
    return None


def _label_key(value: Any) -> str:
    return "".join(str(value or "").split()).casefold()


def validate_rival(raw: Mapping[str, Any], material: Mapping[str, Any]) -> tuple[dict, list[dict]]:
    """``(整えた枠 {title, question, rationale, nodes[{kind,label,description,parent}]}, 落としたノード)``。

    ``parent`` は残したノードの並びでの添字（自分より前）に付け替える。
    """
    own_labels = {_label_key(n.get("label")) for n in (material.get("frame") or {}).get("nodes") or []}
    own_labels.discard("")
    raw_nodes = raw.get("nodes") if isinstance(raw.get("nodes"), list) else []
    kept: list[dict] = []
    dropped: list[dict] = []
    index_map: dict[int, int] = {}
    seen: set[str] = set()
    for index, node in enumerate(raw_nodes):
        if isinstance(node, BaseModel):
            node = node.model_dump()
        if not isinstance(node, Mapping):
            dropped.append({"reason": "malformed", "index": index})
            continue
        kind = str(node.get("kind") or "").strip()
        label = wb_material.clean_text(node.get("label"), schema.MAX_LABEL_CHARS)
        key = _label_key(label)
        reason = None
        if kind not in schema.NODE_KINDS:
            reason = "unknown_kind"
        elif not label:
            reason = "empty_label"
        elif key in own_labels:
            reason = "same_as_own_frame"
        elif key in seen:
            reason = "duplicate"
        elif len(kept) >= schema.MAX_RIVAL_NODES:
            reason = "over_limit"
        if reason:
            dropped.append({"reason": reason, "index": index})
            continue
        parent = node.get("parent")
        parent_new = None
        if isinstance(parent, int) and not isinstance(parent, bool) and parent < index and parent in index_map:
            parent_new = index_map[parent]
        seen.add(key)
        index_map[index] = len(kept)
        kept.append(
            {
                "kind": kind,
                "label": label,
                "description": wb_material.clean_text(node.get("description"), schema.MAX_DESCRIPTION_CHARS),
                "parent": parent_new,
            }
        )
    title = wb_material.clean_text(raw.get("title"), schema.MAX_TITLE_CHARS) or DEFAULT_RIVAL_TITLE
    question = wb_material.clean_text(raw.get("question"), schema.MAX_QUESTION_CHARS)
    rationale = wb_material.clean_text(raw.get("rationale"), schema.MAX_QUESTION_CHARS)
    # プロンプト内の論文の持ち手（D5 など）を題に置き換えてから保存する（S1 所見 7）。
    for node in kept:
        node["label"] = wb_material.replace_handles(node["label"], material)[: schema.MAX_LABEL_CHARS]
        node["description"] = wb_material.replace_handles(node["description"], material)[
            : schema.MAX_DESCRIPTION_CHARS
        ]
    title = wb_material.replace_handles(title, material)[: schema.MAX_TITLE_CHARS]
    question = wb_material.replace_handles(question, material)[: schema.MAX_QUESTION_CHARS]
    rationale = wb_material.replace_handles(rationale, material)[: schema.MAX_QUESTION_CHARS]
    return {"title": title, "question": question, "rationale": rationale, "nodes": kept}, dropped


def compose_question(question: str, rationale: str) -> str:
    """保存する question（本文 + 区切り + AI の説明。上限で切る）。"""
    text = str(question or "")
    if rationale:
        text = f"{text}{schema.RIVAL_RATIONALE_SEPARATOR}{rationale}"
    return strip_control_sequences(text)[: schema.MAX_QUESTION_CHARS]


def run_rival(
    session: Any,
    *,
    owner_id: str,
    frame: Mapping[str, Any],
    material: Mapping[str, Any],
    allowed_document_ids: Iterable[Any],
    structured_fn: Callable[..., Any],
    fit_daily_limit: int,
    compute_fit: Callable[..., dict | None] | None = None,
) -> dict:
    """対立する枠を 1 回作り、保存して当てはまりを計算する（commit は呼び出し側）。

    戻り値: ``{available, facts, rival_frame | None, rationale, fit | None}``。
    """
    allowed = store.allowed_set(allowed_document_ids)
    facts = list(material.get("facts") or [])
    messages = wb_prompt.build_rival_messages(material)
    try:
        with usage_context(FEATURE_RIVAL_FRAME, user_id=str(owner_id) or None):
            response = structured_call(
                messages,
                RivalOutput,
                structured_fn=structured_fn,
                degraded=None,
                log_label="workbench rival frame",
            )
    except Exception:  # noqa: BLE001 — 失敗は事実文で返す
        logger.warning("workbench rival: call failed", exc_info=True)
        response = None
    data = _as_dict(response)
    if data is None:
        return {"available": False, "facts": [schema.FACT_RIVAL_FAILED, *facts], "rival_frame": None,
                "rationale": "", "fit": None}

    shaped, dropped = validate_rival(data, material)
    if not any(n["kind"] in schema.PLACEABLE_NODE_KINDS for n in shaped["nodes"]):
        return {"available": False, "facts": [schema.FACT_RIVAL_NO_NODES, *facts], "rival_frame": None,
                "rationale": shaped["rationale"], "fit": None}
    if dropped:
        facts.insert(0, schema.FACT_RIVAL_SOME_NODES_DROPPED)

    rival = store.create_frame(
        session,
        owner_id=owner_id,
        title=shaped["title"],
        question=compose_question(shaped["question"], shaped["rationale"]),
        scope_mode=frame.get("scope_mode") or schema.SCOPE_ALL_VISIBLE,
        scope_document_ids=frame.get("scope_document_ids") or [],
        origin=schema.FRAME_ORIGIN_AI_RIVAL,
        rival_of_frame_id=str(frame["id"]),
    )
    created_ids: list[str] = []
    for order, node in enumerate(shaped["nodes"]):
        parent_id = created_ids[node["parent"]] if node["parent"] is not None else None
        row = store.create_node(
            session,
            owner_id=owner_id,
            frame_id=rival["id"],
            kind=node["kind"],
            label=node["label"],
            description=node["description"],
            parent_id=parent_id,
            order_index=order,
        )
        created_ids.append(str(row["id"]) if row else "")
    fit_fn = compute_fit or wb_fit.compute_fit
    fit_result = fit_fn(
        session,
        owner_id=owner_id,
        frame_id=rival["id"],
        allowed_document_ids=allowed,
        daily_limit=int(fit_daily_limit),
    )
    if fit_result:
        facts += [f for f in fit_result.get("facts") or [] if f not in facts]
    latest = store.get_frame(session, owner_id=owner_id, frame_id=rival["id"]) or rival
    return {"available": True, "facts": facts, "rival_frame": latest, "rationale": shaped["rationale"],
            "fit": fit_result}


__all__ = [
    "DEFAULT_RIVAL_TITLE",
    "FEATURE_RIVAL_FRAME",
    "RivalNode",
    "RivalOutput",
    "compose_question",
    "run_rival",
    "validate_rival",
]
