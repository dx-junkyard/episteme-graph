"""知識の空間 — 対話から実行できる画面の操作の候補（``docs/features/knowledge_space_voice_design.md`` §4・KV2 / KV3）。

- **候補はサーバが決定論で並べる**: いまの画面（neighborhood の DTO・通ってきた場所・画面の表示状態）で
  ボタンとして押せる操作だけを、語彙（``schema.ACTION_OPS``）の順に並べて持ち手 ``A1…`` を振る。
  AI は持ち手で 1 つ選ぶだけで、操作・名前・確かめの文を作らない（KV2）。
- **表示名と確かめの文はサーバが組む**（型は ``schema``・名前は索引と DTO から）。会話が消える操作
  （``schema.CONFIRM_OPS``）は ``needs_confirm`` を立てる（KV3。実行は画面が確かめてから）。
- 数・参照を表示名に入れない（KS4）。参照は ``target`` にだけ置く（画面が実行に使う番地）。

FastAPI / LLM を import しない純関数（書き込み・保存なし = KS1）。
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from core.knowledge_space import schema

#: 表示名に入れる名前の上限（字）。
_NAME_MAX_CHARS = 40
#: ``view.focus_group`` の上限（字）。
VIEW_KEY_MAX_CHARS = 400

_ACTION_HANDLE_RE = re.compile(r"^\s*[\[［(（]?\s*[Aa]\s*(\d{1,3})\s*[\]］)）]?\s*$")


def action_handle_for(position: int) -> str:
    return f"{schema.ACTION_HANDLE_PREFIX}{position}"


def normalize_action_handle(value: Any) -> str | None:
    """``A1`` / ``[A1]`` / ``a 1`` → ``A1``。形が違えば ``None``。"""
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (str, int)):
        return None
    match = _ACTION_HANDLE_RE.match(str(value))
    if not match:
        return None
    return action_handle_for(int(match.group(1)))


def _name(index: Mapping[str, Any], ref: str) -> str:
    node = (index.get("nodes") or {}).get(ref) or {}
    return schema.clip(schema.display_name(node.get("name")), _NAME_MAX_CHARS)


def _view_focus(view: Any) -> str:
    if not isinstance(view, Mapping):
        return ""
    value = view.get("focus_group")
    if not isinstance(value, str):
        return ""
    return value.strip()[:VIEW_KEY_MAX_CHARS]


def bundled_group_keys(dto: Mapping[str, Any]) -> list[str]:
    """図で束になっているまとまりの key（画面 ``buildLayout`` と同じ規則）。

    1 つ先は全体で ``RING_CAP`` 個まで・まとまりごとに枠（``max(2, RING_CAP // まとまりの数)``）を割り、
    枠を超える・サーバ側で切り詰めた（``truncated``）まとまりは束 1 つになる。画面の「図で広げる」ボタンが
    出る（項目が ``SPREAD_BUTTON_MIN_ITEMS`` より多い）まとまりだけを数える。
    """
    groups = [g for g in (dto.get("groups") or []) if isinstance(g, Mapping)]
    per = max(2, schema.RING_CAP // max(1, len(groups)))
    out: list[str] = []
    for group in groups:
        key = str(group.get("key") or "")
        items = group.get("items") or []
        if not key or len(items) <= schema.SPREAD_BUTTON_MIN_ITEMS:
            continue
        if len(items) > per or group.get("truncated"):
            out.append(key)
    return out


def _candidate(op: str, label: str, target: str | None, *, name: str = "", confirm: str = "") -> dict:
    """``confirm`` = 操作の種類では決まらない確かめの文（``open_target`` のうち空間が閉じる開き方）。"""
    needs_confirm = bool(confirm) or op in schema.CONFIRM_OPS
    confirm_text = confirm or (schema.ACTION_CONFIRM_TEXTS[op].format(name=name) if needs_confirm else "")
    return {
        "op": op,
        "label": label,
        "target": target,
        "needs_confirm": needs_confirm,
        "confirm_text": confirm_text,
    }


def build_action_candidates(
    index: Mapping[str, Any],
    center_ref: str,
    dto: Mapping[str, Any] | None,
    *,
    trail: Any = (),
    view: Any = None,
) -> list[dict]:
    """いまの画面で実行できる操作 ``[{handle, op, label, target, needs_confirm, confirm_text}]``。

    条件（設計書 §4 の表）:

    - ``spread``: 束になっているまとまりごと（``target`` = まとまりの key）。いま広げているまとまりは除く。
    - ``unfocus``: ``view.focus_group`` が DTO のまとまりの key に一致する（``target`` = None）。
    - ``back``: 正規化した通ってきた場所に戻り先がある（``target`` = 直前の場所の ref）。
    - ``open_target``: 中心に ``open`` があり、その kind に表示名がある（``target`` = 中心の ref）。
    - ``compare``: 中心が論文で、通ってきた場所に別の論文がある（新しい順に 3 つまで・``target`` = 相手の ref）。
    - ``close``: 常に（``target`` = None）。
    """
    from core.knowledge_space import talk  # 循環を避けて遅延（trail の正規化の正本は talk）

    nodes = index.get("nodes") or {}
    dto = dto or {}
    group_keys = {str(g.get("key") or ""): g for g in (dto.get("groups") or []) if isinstance(g, Mapping)}
    focus = _view_focus(view)
    focus = focus if focus in group_keys else ""
    trail_refs = talk.normalize_trail(index, center_ref, trail) if center_ref else []

    out: list[dict] = []

    for key in bundled_group_keys(dto):
        if key == focus:
            continue
        group_name = schema.clip(str(group_keys[key].get("label") or ""), _NAME_MAX_CHARS)
        out.append(_candidate(schema.OP_SPREAD, schema.ACTION_LABELS[schema.OP_SPREAD].format(group=group_name), key))

    if focus:
        out.append(_candidate(schema.OP_UNFOCUS, schema.ACTION_LABELS[schema.OP_UNFOCUS], None))

    if trail_refs:
        back_to = trail_refs[0]
        out.append(_candidate(schema.OP_BACK,
                              schema.ACTION_LABELS[schema.OP_BACK].format(name=_name(index, back_to)), back_to))

    center = dto.get("center") if isinstance(dto.get("center"), Mapping) else {}
    open_ctx = center.get("open") if isinstance(center, Mapping) else None
    if center_ref and isinstance(open_ctx, Mapping):
        open_kind = str(open_ctx.get("kind") or "")
        template = schema.OPEN_TARGET_LABELS.get(open_kind)
        if template:
            center_name = _name(index, center_ref)
            confirm = (schema.OPEN_TARGET_CONFIRM_TEXT.format(name=center_name)
                       if open_kind in schema.OPEN_TARGET_CONFIRM_KINDS else "")
            out.append(_candidate(schema.OP_OPEN_TARGET, template.format(name=center_name), center_ref,
                                  confirm=confirm))

    if nodes.get(center_ref, {}).get("type") == schema.TYPE_PAPER:
        papers = [r for r in trail_refs if nodes.get(r, {}).get("type") == schema.TYPE_PAPER and r != center_ref]
        for ref in papers[: schema.COMPARE_CANDIDATE_LIMIT]:
            name = _name(index, ref)
            out.append(_candidate(schema.OP_COMPARE, schema.ACTION_LABELS[schema.OP_COMPARE].format(name=name),
                                  ref, name=name))

    out.append(_candidate(schema.OP_CLOSE, schema.ACTION_LABELS[schema.OP_CLOSE], None))

    return [dict(cand, handle=action_handle_for(position)) for position, cand in enumerate(out, start=1)]


def validate_action(candidates: list[dict], handle: Any) -> dict | None:
    """持ち手 → 候補（候補に無い・形の違うものは ``None``）。"""
    normalized = normalize_action_handle(handle)
    if normalized is None:
        return None
    for cand in candidates or []:
        if cand.get("handle") == normalized and cand.get("op") in schema.ACTION_OPS:
            return cand
    return None


def public_action(candidate: Mapping[str, Any] | None) -> dict | None:
    """応答に載せる形（持ち手を除く）。"""
    if candidate is None:
        return None
    return {k: candidate[k] for k in ("op", "label", "target", "needs_confirm", "confirm_text")}


__all__ = [
    "VIEW_KEY_MAX_CHARS",
    "action_handle_for",
    "build_action_candidates",
    "bundled_group_keys",
    "normalize_action_handle",
    "public_action",
    "validate_action",
]
