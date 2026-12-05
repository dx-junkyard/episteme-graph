"""管理画面のタブ・操作要素 → 必要な権能（研究者ロール §9）。

設計書: ``docs/features/researcher_role_design.md`` §9.2。

画面は ``GET /api/me/capabilities`` の応答（開けるタブ・押せない操作と理由）だけを見て出し分ける。
**ロール名 → できること の表を画面（JS）に持たない**（RC2）。ここは「画面のどの要素が、どの権能を
要るか」の宣言で、ロールとの対応は ``core/role_policy.py`` の 1 か所から引く。

- 画面の出し分けは補助で、強制はサーバ（各ルートの判定）のまま。
- ここに無いタブは ``teach``、ここに無い操作要素は「開いているタブの中なら押せる」として扱う。
- キーは管理画面の ``data-tab`` の値と ``data-ui-anchor`` の値（アンカー表の正本は
  ``core/help_kb/admin_ui_anchors.py``。実在はガードレールが固定する）。

このモジュールは FastAPI・DB・LLM を import しない純粋な宣言である。
"""

from __future__ import annotations

from core import role_policy as _rp

_R = _rp.CAP_RESEARCH_READ
_T = _rp.CAP_TEACH
_F = _rp.CAP_SHARED_FREEZE
_L = _rp.CAP_LEARNER_INSIGHT
_A = _rp.CAP_ACCOUNTS_STUDENTS
_O = _rp.CAP_OPERATE

#: 管理画面のタブ（``data-tab``）→ 開くのに必要な権能。
TAB_CAPABILITIES: dict[str, str] = {
    "materials": _R,
    "knowledge-library": _R,
    "atlas": _R,
    "groups": _R,
    "course-builder": _T,
    "course-management": _T,
    "lecture-studio": _T,
    "schema-proposals": _T,
    "schema": _T,
    # 検証の台帳のタブはコースを選んで開く画面（研究者はコースを持たない。対象ごとの台帳は
    # グラフレビュー・検証シミュレーションから開く）。
    "doubt-atlas": _T,
    "stumbles": _L,
    "interest-dashboard": _L,
    "students": _A,
    "teachers": _O,
    "system-stats": _O,
    "error-analysis": _O,
    "llm-usage": _O,
    "manual-editor": _O,
    "discuss-observation": _O,
    "llm-models": _O,
}

#: 開いているタブの中で、さらに権能が要る操作要素（``data-ui-anchor``）→ 必要な権能。
UI_ANCHOR_CAPABILITIES: dict[str, str] = {
    # --- 教材管理: 分野の購読による探索は教える面（学習者に見える印を更新するため） -------
    "materials.arxiv-discovery": _T,
    # --- 図解: 学習者に届く素材なので、作る・直す・承認するのは教員 -----------------------
    "visual-explainer.create": _T,
    "visual-explainer.regenerate": _T,
    "visual-explainer.regenerate-with-findings": _T,
    "visual-explainer.approve": _T,
    "visual-explainer.dismiss": _T,
    "visual-explainer.edit-caption": _T,
    "visual-explainer.edit-narration": _T,
    "visual-explainer.audio-generate": _T,
    "visual-explainer.audio-generate-all": _T,
    "visual-explainer.video-generate": _T,
    # --- 深く検討: 学習者向けの説明の確定・共通部品の標準化の判定 --------------------------
    "deliberation.inventory-bulk-review": _T,
    "deliberation.explanation-body-edit": _T,
    "deliberation.standardization-assess": _T,
    # --- ナレッジライブラリ: 読む・候補を出すまで。確定と凍結は教員 ------------------------
    "knowledge-library.detail-freeze": _F,
    "knowledge-library.detail-retire": _F,
    "knowledge-library.detail-restore": _F,
    "knowledge-library.entry-review": _F,
    "knowledge-library.relation-confirm-now": _F,
    "knowledge-library.detail-save": _T,
    "knowledge-library.detail-domain": _T,
    "knowledge-library.relation-decision-reason": _T,
    "knowledge-library.atlas-link-manual": _T,
    "knowledge-library.identity-derive": _T,
    "knowledge-library.symbol-derive": _T,
    "knowledge-library.label-restore": _T,
    # 区画の見出しのアンカー。区画の中の「追加」は data-cap-anchor でこの規則に従う。
    "knowledge-library.labels": _T,
    "knowledge-library.relations": _T,
    # --- 分野の地図: 読むだけ。下書きの編集・候補の判断・凍結は教員 ------------------------
    "atlas.freeze": _F,
    "atlas.add-domain-toggle": _T,
    "atlas.assist-toggle": _T,
    "atlas.binding-course-select": _T,
    "atlas.binding-new-domain": _T,
    "atlas.binding-propose": _T,
    "atlas.binding-save": _T,
    "atlas.discard-draft": _T,
    "atlas.domain-restore": _T,
    "atlas.domain-retire": _T,
    "atlas.edge-draft-from-frozen": _T,
    "atlas.edge-incorporate": _T,
    "atlas.gap-accept": _T,
    "atlas.gap-alias-register": _T,
    "atlas.gap-dismiss": _T,
    "atlas.gap-draft-from-frozen": _T,
    "atlas.gap-incorporate": _T,
    "atlas.gap-restore": _T,
    "atlas.generate": _T,
    "atlas.report-incorporate": _T,
    "atlas.report-resolve": _T,
    "atlas.reports-refresh": _T,
    "atlas.save-draft": _T,
    "atlas.vector-refresh": _T,
    "atlas.freeze-correspondence-manual": _T,
    # --- 学習者の集約 -----------------------------------------------------------------
    "graph-review.method-unclear-insights": _L,
}


def allowed_tabs(role: object) -> list[str]:
    """``role`` が開けるタブ（宣言の順）。"""
    return [tab for tab, cap in TAB_CAPABILITIES.items() if _rp.has_capability(role, cap)]


def denied_anchors(role: object) -> dict[str, str]:
    """``role`` が押せない操作要素 → 理由の事実文。"""
    return {
        anchor: _rp.denied_text(cap)
        for anchor, cap in UI_ANCHOR_CAPABILITIES.items()
        if not _rp.has_capability(role, cap)
    }


__all__ = ["TAB_CAPABILITIES", "UI_ANCHOR_CAPABILITIES", "allowed_tabs", "denied_anchors"]
