"""W層（要素検討ワークスペース）API（実パス ``/api/admin/deliberation/...``）。

設計書 `docs/features/element_deliberation_workspace_design.md` §8。全経路 ``_require_teacher``。
document-scoped 要素は ``_ensure_document_viewable``/``_ensure_document_editable`` で
fail-closed（W5）。

Phase 0（overview）: 面①「内訳」+ 面②「位置づけ」（§4.1/4.3/4.4）の集約 overview。

Phase 1（本増分）: 面②に §4.2 コーパス横断レンズ（chunk-proxy 方式）を追加。
`core.deliberation.positioning.build()` が embedding 検索で近傍 chunk を引き、
その material_id から他 document の候補（各 item に `document_id` 付き）を返す。
core は per-user 権限を判定できないため、閲覧不可 document 由来の候補は本ルータの
`_apply_cross_corpus_gate` が最終フィルタする（W5・fail-closed）。

Phase W-β: 同一性リンク（`element_identity_links`、migration 048）の
作成・確定・却下・一覧。設計は `docs/features/knowledge_network_vision.md`
（§3 修正② / §4 KN-2・KN-3）と本設計書 §5.5。LLM 呼び出しはゼロ（人間操作のみ）。
確定・却下は常に候補（`status='candidate'`）からの人間の判断（KN-3）で、
行削除 API は作らない（W4）。

Phase 2（本増分、migration 049）: 対話的検討 + 候補注釈 + コミットルーティング（§5）。
`deliberation_sessions` / `element_annotations` の CRUD は `core.deliberation.store`
（生SQL・FastAPI 非import）、grounding 構築 + LLM 1ターン実行は
`core.deliberation.dialogue`（`core.llm.generate_conversation_turn` 経由。会話は
教員起動の同期だが 1 応答=1 LLM コール・コスト上限あり、W6/§11）、候補注釈の検証
（W3: evidence/reason 必須）・status 遷移・コミットルーティング（§5 表・3経路のみ）は
`core.deliberation.annotations` が担う。生成された候補注釈は常に `status='candidate'`
（W2）。commit は `_ensure_document_editable`（domain-scoped は `_require_teacher`
のみ）。positioning_note / standardization の commit は v1 未対応（422、dismiss のみ可）。

Phase S（本増分、migration 050）: 標準化判定 worker（知識ネットワークビジョン §3 修正③・
§6・§7）の手動バッチ起動 API。三角測量（①LLM 事前知識 ②L層凍結版類似 ③コーパス内反復）は
`core.deliberation.standardization`（llm_worker 6系統目アダプタ）が非同期 daemon thread
（`core/tension/worker.py` と同型）で実行し、常に `status='candidate'` の
`element_annotations`（`kind='standardization'`）を書く。本ルータはトリガーのみで
LLM 呼び出しを含む実処理は行わない（W6 同様に同期パスを重くしない）。確定（commit）は
既存の `POST /annotations/{id}/commit` がそのまま扱う（§5 表に `standardization` →
`library_entries.standardization_status` 経路を追加済み）。

要素インベントリ（本増分、`docs/features/element_inventory_design.md`）: 教材（document）
単位で `theory_component` / `theory_claim` / `equation` / `figure` の全検出要素を統一カード
一覧で返す `GET /documents/{document_id}/elements`。W層「深く検討」の文脈的導線
（figure/equation/theory_component/theory_claim がそれぞれ別画面に埋め込まれている）を
補う俯瞰・探索用の第5導線で、新しい層ではない。全要素が同一 document に属するため
per-element ゲートは不要（`services.resolve_document_access` で正規化 + 閲覧判定を1回だけ
行う。fail-closed=404）。組み立ては非LLM・DB 書き込みゼロの `core.deliberation.inventory.build()`
に一任し、本ルータは権限ゲートと整形のみを担う。

軽量コンテキスト取得（本増分）: `GET /elements/{element_type}/{element_id}/context` は
overview の面③（`core.deliberation.context_lens`）だけを返す読み取り専用の派生経路。
overview は面②のコーパス横断ベクトル検索まで走るため、原稿スタジオ「根拠リンク」ペインの
ように上位/下位コンテキストだけが要る呼び出しには重い。theory_claim / theory_component は
agent 側 ID（`comp_001` 等）でも呼べるよう `refs.resolve_with_agent_id` を通す（agent 側 ID は
必ず `document_id` スコープ内で解決される）。権限ゲート・fail-soft の作法は overview と同型。

evidence / derivation の第一級要素化（本増分、設計書 §16、migration 064）: 既に文脈レンズの
ITEM 語彙には居た `evidence` / `derivation` を `refs.py` の解決対象に加え、overview /
context / sessions / annotations の各経路で「中心にできる」ようにした。両型は equation と
同じく独立テーブルを持たないため **`document_id` が必須**（無ければ 404）。共通部品化
（identity-links / standardization）の対象にはしない（`_require_identity_linkable` が 422。
語彙の正本は `core.deliberation.schema.IDENTITY_LINKABLE_ELEMENT_TYPES`）。面②位置づけは
両型に対応するレンズを持たないため空レーン + 事実文へ縮退する（v1・§16）。

agent 側 ID の受け口（2026-09 是正、`graph_dialogue_review_design.md` §11）: theory_claim /
theory_component は `overview` / `annotations`（一覧）/ `sessions`（作成）でも agent 側 ID
（`comp_001` 等）を受け付ける（`refs.resolve_with_agent_id`。**`document_id` スコープ必須の
fail-closed**）。理論操作グラフの main / equation_detail ノードは graph-native ID
（`theory_op_0001` / `eq_op_0001`）で theory_components の行を持たないため、グラフレビューの
「深く検討」はノードの `representative_component_id`（agent 側 ID）を渡す。永続化される
`ref.element_id` は常に DB UUID なので、`POST .../sessions/{id}/messages` は厳格な
`refs.resolve` のままで解決できる。

core 側（`core.deliberation`）は FastAPI を import しない。
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field

from core.role_policy import CAP_TEACH, denied_text
from dependencies import ROLE_SYSTEM_ADMIN, _has_capability, _require_teacher
import voice_io
from core.config import get_settings
from core.label_vocab import AI_READING_LABEL
from core.llm import transcribe_audio
from core.tts import generate_tts_audio
from core.deliberation import (
    annotations as delib_annotations,
    context_lens,
    decomposition,
    dialogue,
    graph_dialogue,
    identity_links,
    inventory,
    positioning,
    refs,
    store as delib_store,
)
from core.library import search as library_search
from core.library import store as library_store
from core.deliberation.standardization import worker as standardization_worker
from core import llm_policy
from core.llm_worker.history import window_history
from core.deliberation.schema import (
    ELEMENT_FIGURE,
    ELEMENT_SHARED_PART,
    DIALOGUE_SESSION_ELEMENT_TYPES,
    IDENTITY_LINKABLE_ELEMENT_TYPES,
    IDENTITY_LINK_STATUS_CANDIDATE,
    IDENTITY_LINK_STATUS_CONFIRMED,
    IDENTITY_LINK_STATUS_REJECTED,
    IDENTITY_LINK_STATUS_REVOKED,
    SCOPE_DOCUMENT,
    ElementResolutionError,
)
from core.assistant_context import (
    normalize_screen_context,
    render_block,
    resolve as resolve_screen_context,
)
# 画面文脈の受け口（Phase 1 = W層 / Phase 4 = 学習チャット）は schemas.py が正本。
# ここでは後方互換のために再エクスポートするだけで、定義を二重化しない
# （上限は core 側の定数が正本 = SA7）。
from schemas import ScreenContextPayload
from core.schema import AUDIT_ENTITY_DELIBERATION
from core.library.schema import (
    JUSTIFICATION_MANUAL as MAPPING_JUSTIFICATION_MANUAL,
)
from routes.theory_components import _ensure_document_editable, _ensure_document_viewable
from services import record_review_event, resolve_document_access

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/deliberation", tags=["deliberation"])

#: 確定が学習者向けの説明（C層）・共通の構造（標準化の判定）になる注釈の種別（RC5）。
_TEACH_ONLY_COMMIT_KINDS = frozenset({"interpretation", "standardization"})


# 要素解決の失敗をユーザーに伝える事実文（W3: 断定・煽りを足さない / 内部 ID・英語の
# 例外メッセージ・内部語彙を教員 UI に出さない）。原因の詳細は logger 側に残す。
_RESOLUTION_ERROR_DETAILS = {
    # 例: agent 側 ID でも DB UUID でもない graph-native ID（theory_op_0001 等）、未知の要素型。
    "invalid": "この要素は指定の形式が正しくないため開けません。",
    # 例: 行が無い / この教材の解析結果に含まれない / document_id が必要な要素型で未指定。
    "not_found": "この要素は見つかりませんでした。",
}


#: 主グラフの集約ノード（graph-native ID）。theory_components の行を持たない。
_AGGREGATED_MAIN_NODE_RE = re.compile(r"^theory_op_\d+$")
FACT_AGGREGATED_MAIN_NODE = (
    "主グラフのノードは複数の手順をまとめたもので、単独の部品ではないため、このノードのまま対話は開けません。"
    "ノードの代表の部品か、「式の詳細」層の手順を選んで開いてください。"
    "論文全体について尋ねるときは「グラフ全体」の対話をご利用ください。"
)


def _http_from_resolution_error(exc: ElementResolutionError) -> HTTPException:
    kind = str(getattr(exc, "kind", "not_found") or "not_found")
    status = 422 if kind == "invalid" else 404
    logger.info("deliberation element resolution failed (%s): %s", kind, exc)
    return HTTPException(
        status_code=status,
        detail=_RESOLUTION_ERROR_DETAILS.get(kind, _RESOLUTION_ERROR_DETAILS["not_found"]),
    )


def _require_identity_linkable(element_type: str) -> None:
    """共通部品（shared_part）との同一性リンク対象になり得る要素型か（fail-closed・§16）。

    evidence（原文の引用そのもの）と derivation（この論文の導出手順）は「深く検討」の
    対象にはなるが共通部品化の単位ではないため、同一性リンク系の経路では 422 を返す
    （migration 048 の CHECK に到達させて 500 にしない。語彙の正本は
    ``core.deliberation.schema.IDENTITY_LINKABLE_ELEMENT_TYPES``）。
    """
    if element_type not in IDENTITY_LINKABLE_ELEMENT_TYPES:
        raise HTTPException(
            status_code=422,
            detail="この要素型は共通部品（shared_part）と結びつけられません",
        )


def _identity_link_response(link: dict[str, Any]) -> dict[str, Any]:
    """同一性リンク行を API 応答用に整形する（W8: confidence は生値を返さずラベルのみ）。

    脱UUID（`hierarchical_context_explanation_design.md` §6）: ``shared_part_id`` が
    指す L層エントリの name・summary 冒頭を同梱し、UI が生 UUID の代わりに読める
    名前を表示できるようにする（deliberation.js の `_identityLinkRowHtml`）。
    エントリが見つからない・読み取りに失敗した場合はキー自体を省略する
    （fail-soft。UUID 自体は既存どおり ``shared_part_id`` に残るため情報は失われない）。
    """
    response = dict(link)
    raw_confidence = response.pop("confidence", None)
    response.pop("outcome", None)  # 作成の結果は create のレスポンス本体で別に返す（IK-0918）
    # IK-0916: 確信度の段階は AI・照合由来の未確定の行だけ。手で作った行・人が判断した
    # 行には段階を付けず、出所（教員が作成 / 教員が確定）を別の語で返す。
    response["confidence_label"] = (
        identity_links.confidence_label(raw_confidence)
        if identity_links.shows_confidence(link)
        else None
    )
    response["provenance_label"] = identity_links.provenance_label(link)
    # IK-0916 / IK-0917: 結んだ相手（部品側）を名前・要約・入出力・論文の題名で読めるようにする。
    try:
        response.update(identity_links.describe_instance(link))
    except Exception:  # noqa: BLE001 — 表示の補助（fail-soft）
        logger.warning("deliberation: instance describe failed", exc_info=True)
    component_type = response.pop("_component_type", "")
    # IK-0953: 誰が作り・確定し・取り消したかを表示名で（UUID は値として残る）。
    try:
        response.update(identity_links.describe_actors(link))
    except Exception:  # noqa: BLE001 — 表示の補助（fail-soft）
        logger.warning("deliberation: identity link actors failed", exc_info=True)
    status = str(link.get("status") or "")
    if status == IDENTITY_LINK_STATUS_CANDIDATE:
        response["confirm_note"] = identity_links.CONFIRM_NOTE
    elif status == IDENTITY_LINK_STATUS_CONFIRMED:
        response["revoke_note"] = identity_links.REVOKE_NOTE
    shared_part_id = str(link.get("shared_part_id") or "").strip()
    entry = None
    if shared_part_id:
        try:
            entry = library_store.get_entry(shared_part_id)
        except Exception:  # noqa: BLE001
            logger.warning(
                "deliberation: library entry lookup failed for shared_part_id=%s",
                shared_part_id, exc_info=True,
            )
            entry = None
        if entry:
            response["shared_part_name"] = entry.get("name") or ""
            response["shared_part_summary"] = str(entry.get("summary") or "")[:160]
            if status == IDENTITY_LINK_STATUS_CANDIDATE:
                # IK-0917: 両側の種別が違うときは一段強い確認の事実文を添える。
                note = identity_links.granularity_note(component_type, entry.get("entry_type"))
                if note:
                    response["granularity_note"] = note
    # IK-1076: 判断の対象にできるか（置き換わった部品の記録・見送った概念の行は判断しない）。
    # 述語は一覧（library の候補）と同じ — 画面ごとに別の規則で決めない。
    undecidable = identity_links.link_undecidable_note(
        response, entry_review_status=(entry or {}).get("review_status") if shared_part_id else None
    )
    if undecidable:  # 判断できる行にはキーを足さない（既存の DTO の形を保つ・JS は ``!== false``）
        response["decidable"] = False
        response["undecidable_note"] = undecidable
        response.pop("confirm_note", None)
        response.pop("granularity_note", None)
        return response
    if status == IDENTITY_LINK_STATUS_CANDIDATE:
        # IK-0917: 流し読みでも止まるよう、両側を名指しして「同じものか」を問う 1 文。
        response["confirm_question"] = identity_links.confirm_question(
            str(response.get("instance_type_label") or ""),
            str(response.get("instance_label") or ""),
            str(response.get("shared_part_name") or ""),
        )
    return response


def _element_explanation_response(row: dict[str, Any]) -> dict[str, Any]:
    """element_explanations の1行を overview 応答用に整形する（E6: confidence は
    生値を返さずラベルのみ。承認 API（``routes/element_explanations.py`` の
    ``_public_row``）と同じ変換方針を overview 応答でも独立に適用する）。
    """
    evidence = dict(row.get("evidence") or {})
    raw_confidence = evidence.pop("confidence", None)
    evidence["confidence_label"] = identity_links.confidence_label(raw_confidence)
    return {
        "id": row.get("id"),
        "kind": row.get("kind"),
        "body": row.get("body"),
        "evidence": evidence,
        "status": row.get("status"),
        "created_by": row.get("created_by"),
        "reviewed_by": row.get("reviewed_by"),
        "reviewed_at": row.get("reviewed_at"),
        "created_at": row.get("created_at"),
    }


# ---------------------------------------------------------------------------
# shared_part（domain-scoped）の document 保護フィールドのフィルタ（W5 / レビュー指摘）
# ---------------------------------------------------------------------------
#
# L層方針（設計書 W5）: library_entry の本文（テキスト）は教員全体に開示するが、
# 例示画像（exemplar_images）は由来 document の権限を継承し、非閲覧者には見せない。
# フィルタ判定自体は per-document の権限解決（`services.resolve_document_access`）が
# 要るため、FastAPI/services を import できない core/deliberation 側ではなくこの
# route 層で行う（開発ルール2）。純粋なフィルタ関数（`_filter_by_document_view`）は
# `can_view(document_id) -> bool` を注入で受け取るだけにして DB 非依存でテストできる
# ようにし、実際の DB 判定はここでの呼び出し側だけが持つ。


def _filter_by_document_view(
    items: list[dict[str, Any]],
    document_id_key: str,
    can_view: Callable[[str], bool],
) -> tuple[list[dict[str, Any]], int]:
    """``items`` を ``item[document_id_key]`` の閲覧権限でフィルタする。

    戻り値は ``(閲覧可能な要素のみのリスト, 隠した件数)``。P4「情報を落とさない」・
    「出所の正直さ」に沿い、隠したことを黙って欠落させず件数として呼び出し側に返す。
    """
    visible: list[dict[str, Any]] = []
    hidden = 0
    for item in items:
        doc_id = str((item or {}).get(document_id_key) or "")
        if doc_id and can_view(doc_id):
            visible.append(item)
        else:
            hidden += 1
    return visible, hidden


def _make_document_view_checker(current_user: dict) -> Callable[[str], bool]:
    """``resolve_document_access`` をユニーク document_id ごとに1回だけ呼ぶ
    ``can_view(document_id) -> bool`` を返す（N+1 回避）。"""
    uid = current_user.get("id") or current_user.get("user_id")
    cache: dict[str, bool] = {}

    def can_view(document_id: str) -> bool:
        if document_id not in cache:
            cache[document_id] = resolve_document_access(uid, document_id).can_view
        return cache[document_id]

    return can_view


def _apply_exemplar_image_gate(breakdown: dict[str, Any], current_user: dict) -> None:
    """shared_part の面①内訳（``frozen_content.exemplar_images``）を、各画像の由来
    document の閲覧権限でフィルタする（W5: 画像は由来 document の権限を継承。
    本文テキストである他のフィールドはそのまま教員全体に開示する）。

    隠した件数は ``fields.exemplar_images_hidden_count`` として正直に返す
    （黙って欠落させない）。
    """
    fields = breakdown.get("fields")
    if not isinstance(fields, dict):
        return
    frozen_content = fields.get("frozen_content")
    if not isinstance(frozen_content, dict):
        return
    images = frozen_content.get("exemplar_images")
    if not isinstance(images, list) or not images:
        return
    visible, hidden = _filter_by_document_view(
        images, "source_document_id", _make_document_view_checker(current_user)
    )
    frozen_content["exemplar_images"] = visible
    fields["exemplar_images_hidden_count"] = hidden


def _apply_linked_instances_gate(breakdown: dict[str, Any], current_user: dict) -> None:
    """shared_part の面①内訳（``fields.linked_instances``、設計書 §6 逆方向）を、
    各インスタンスの由来 document の閲覧権限でフィルタする（W5: fail-closed）。

    ``core.deliberation.decomposition._decompose_shared_part`` は per-user 権限を
    判定できないため、confirmed な同一性リンクを持つインスタンス全件を返す
    （``_confirmed_linked_instances``）。ここで閲覧不可 document 由来のインスタンスを
    除外し、隠した件数を ``fields.linked_instances_hidden_count`` として正直に返す
    （``_apply_exemplar_image_gate`` と同型のパターン。P4・出所の正直さ）。
    """
    fields = breakdown.get("fields")
    if not isinstance(fields, dict):
        return
    instances = fields.get("linked_instances")
    if not isinstance(instances, list) or not instances:
        return
    visible, hidden = _filter_by_document_view(
        instances, "document_id", _make_document_view_checker(current_user)
    )
    fields["linked_instances"] = visible
    fields["linked_instances_hidden_count"] = hidden


def _apply_cross_corpus_gate(positioning_payload: dict[str, Any], current_user: dict) -> None:
    """面② cross_corpus レンズ（設計書 §4.2、Phase 1）の items を、各 item の由来
    document 閲覧権限でフィルタする（fail-closed・W5）。

    ``core.deliberation.positioning`` は per-user 権限を判定できない（core は
    services/routes を import しない）ため、``_build_cross_corpus`` が返す items
    （各 item に ``document_id`` フィールドを持つ）をこの route 層で最終フィルタする。
    隠した件数は ``hidden_count`` として正直に返す（P4・出所の正直さ。ただし UI は
    描画しない）。フィルタ後 items が空ならレンズ自体を None に落とす
    （``_apply_exemplar_image_gate`` と同型のパターン）。
    """
    lenses = positioning_payload.get("lenses")
    if not isinstance(lenses, dict):
        return
    lens = lenses.get("cross_corpus")
    if not isinstance(lens, dict):
        return
    items = lens.get("items")
    if not isinstance(items, list) or not items:
        return
    visible, hidden = _filter_by_document_view(
        items, "document_id", _make_document_view_checker(current_user)
    )
    if not visible:
        lenses["cross_corpus"] = None
        return
    lens["items"] = visible
    lens["hidden_count"] = hidden


def _teacher_view(document_id: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    """教員向けの名指しの面（要素の内訳・文脈・グラフ全体対話）の表示投影（DP7）。

    deliberation ルーター全体には掛けない（要素インベントリの ``counts`` など件数を正当に
    返す API が同居する）。エンドポイントの戻り値に ``project_for_teacher`` を明示的に通す。
    """
    from routes.theory_components import project_teacher_dto

    if not document_id:
        from core.display_projection import project_for_teacher

        try:
            return project_for_teacher(payload)
        except Exception:  # noqa: BLE001 — DP6
            logger.warning("teacher display projection failed", exc_info=True)
            return payload
    return project_teacher_dto(document_id, payload)


@router.get("/elements/{element_type}/{element_id}/overview")
def get_element_overview(
    element_type: str,
    element_id: str,
    document_id: str | None = Query(
        default=None,
        description="equation / evidence / derivation 要素で必須（独立テーブルを持たないため document で一意化）。"
        "theory_claim / theory_component は agent 側 ID（comp_001 等）の解決スコープにも使う。",
    ),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """要素の面①内訳を集約して返す（非LLM・DB 非変更・設計書 §8）。

    - document-scoped（figure/theory_component/theory_claim/equation）は
      ``_ensure_document_viewable`` を通す（fail-closed・W5）。
    - domain-scoped（shared_part）は L層方針で本文テキストを教員全体に開示するため
      ``_require_teacher`` のみ（画像含有等の狭い開示は本エンドポイントの対象外）。
    - theory_claim / theory_component は agent 側 ID（``comp_001`` 等）でも呼べる
      （``refs.resolve_with_agent_id``。context ルートと同じ規約で、agent 側 ID は必ず
      ``document_id`` スコープ内で解決され、スコープ外の同名要素には一致しない）。
      グラフ対話レビューの「深く検討」は理論操作グラフのノードから
      ``representative_component_id``（component_assembly の agent 側 ID）を渡すため、
      この経路が無いと集約ノード由来の要素が一切開けなかった。
    - 数値（confidence 等）は返さない（W8）。
    - 面②の cross_corpus レンズ（§4.2、Phase 1）は他 document の候補を返しうるため、
      閲覧不可 document 由来の候補をこの route 層でフィルタする（``_apply_cross_corpus_gate``）。
    """
    try:
        ref = refs.resolve_with_agent_id(element_type, element_id, document_id=document_id)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc

    if ref.scope == SCOPE_DOCUMENT:
        # 権限ゲート（fail-closed）。閲覧不可・不存在は 404。
        _ensure_document_viewable(ref.document_id or "", current_user)

    try:
        breakdown = decomposition.build(ref)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc

    if ref.element_type == ELEMENT_SHARED_PART:
        # L層方針（W5）: 本文は教員全体に開示するが、例示画像は由来 document の権限を
        # 継承する。凍結版スナップショット（frozen_content）に紛れ込む exemplar_images を
        # ここでフィルタする（レビュー指摘: 従来は無条件で返していた）。
        _apply_exemplar_image_gate(breakdown, current_user)
        # 設計書 §6 shared_part 逆方向: confirmed な同一性リンクを持つインスタンス一覧
        # （fields.linked_instances）も同じ理由で由来 document の閲覧権限を継承する。
        _apply_linked_instances_gate(breakdown, current_user)

    # 面② 位置づけ（§4.1 論文内 / §4.3 分野の地図 / §4.4 承認・疑義）。positioning 全体が
    # 失敗しても overview 自体は面①内訳だけで返す（レンズ単位の fail-soft は positioning.py 側）。
    try:
        positioning_payload: dict[str, Any] = {
            "available": True,
            "lenses": positioning.build(ref),
        }
    except Exception:  # noqa: BLE001
        logger.warning(
            "deliberation positioning failed for %s:%s", ref.element_type, ref.element_id, exc_info=True
        )
        positioning_payload = {
            "available": False,
            "note": "位置づけレンズの取得に失敗したため内訳のみ返す",
        }

    if positioning_payload.get("available"):
        # cross_corpus は他 document の候補を返しうるため、閲覧不可 document 由来の
        # 候補をここでフィルタする（W5・fail-closed。§4.2「閲覧不可のものは除外」）。
        _apply_cross_corpus_gate(positioning_payload, current_user)

    # 面③ 要素中心コンテキストビュー（Issue #498、`context_lens.py`）。document-scoped
    # 4要素型のみ投影を持ち、shared_part（scope='domain'）は対象外（None）。positioning と
    # 同様に独立した try/except にし、この面の失敗が decomposition/positioning の結果を
    # 握りつぶさない（fail-soft・W6）。既存 overview 経路の権限ゲート（上の
    # ``_ensure_document_viewable``）がそのまま効くため、追加のゲートは要らない
    # （論文内に閉じた投影のため cross_corpus のような他 document 由来の候補も持たない）。
    try:
        context_result = context_lens.build(ref)
        if context_result is None:
            context_payload: dict[str, Any] = {
                "available": False,
                "note": "この要素型にはコンテキスト投影がありません",
            }
        else:
            context_payload = {"available": True, **context_result}
    except Exception:  # noqa: BLE001
        logger.warning(
            "deliberation context lens failed for %s:%s", ref.element_type, ref.element_id, exc_info=True
        )
        context_payload = {
            "available": False,
            "note": "コンテキスト投影の取得に失敗しました",
        }

    # 説明（Phase 2, migration 056。`hierarchical_context_explanation_design.md` §5.2/§5.3）。
    # focus 要素の element_explanations（candidate + approved のみ。dismissed/superseded は
    # 除外）を同梱する。document スコープ要素のみ対象（element_explanations.element_type の
    # 語彙に shared_part は無い）。context/positioning と同様、独立した try/except にする
    # （fail-soft・この面の失敗が他の面の結果を握りつぶさない）。
    try:
        if ref.scope == SCOPE_DOCUMENT:
            explanation_rows = decomposition.explanations_for_element(ref)
            explanations_payload: dict[str, Any] = {
                "available": True,
                "items": [_element_explanation_response(r) for r in explanation_rows],
            }
        else:
            explanations_payload = {
                "available": False,
                "note": "この要素型には説明がありません",
            }
    except Exception:  # noqa: BLE001
        logger.warning(
            "deliberation element explanations failed for %s:%s", ref.element_type, ref.element_id, exc_info=True
        )
        explanations_payload = {
            "available": False,
            "note": "説明の取得に失敗しました",
        }

    return _teacher_view(
        ref.document_id,
        {
            "ref": ref.to_dict(),
            "decomposition": breakdown,
            "positioning": positioning_payload,
            "context": context_payload,
            "explanations": explanations_payload,
        },
    )


@router.get("/elements/{element_type}/{element_id}/context")
def get_element_context(
    element_type: str,
    element_id: str,
    document_id: str | None = Query(
        default=None,
        description="equation / evidence / derivation 要素で必須（独立テーブルを持たないため document で一意化）。"
        "theory_claim / theory_component は agent 側 ID（comp_001 等）の解決スコープにも使う。",
    ),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """要素中心コンテキスト（面③）だけを軽量に返す（非LLM・DB 非変更）。

    overview（``get_element_overview``）は面①内訳・面②位置づけ（コーパス横断のベクトル
    検索を含む）・説明まで一括で組み立てるため、原稿スタジオ「根拠リンク」ペインのような
    上位/下位コンテキストだけが要る呼び出しには重い。本エンドポイントは
    ``context_lens.build()`` のみを実行する。

    - document-scoped（figure/theory_component/theory_claim/equation）は解決後に
      ``_ensure_document_viewable`` を通す（fail-closed・W5）。ゲートは DB 行由来の
      ``ref.document_id`` に対して行い、クエリで渡された hint は信用しない。
    - domain-scoped（shared_part）はコンテキスト投影を持たないため
      ``available: false`` + 事実文を返す（``context_lens.build()`` が None）。
    - theory_claim / theory_component は agent 側 ID（``comp_001`` 等）でも呼べる
      （``refs.resolve_with_agent_id``。agent 側 ID は必ず ``document_id`` スコープ内で
      解決され、スコープ外の同名要素には一致しない）。
    - 数値（confidence 等）は返さない（W8。``context_lens.build()`` の出力は既に
      段階ラベルのみ）。
    """
    try:
        ref = refs.resolve_with_agent_id(element_type, element_id, document_id=document_id)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc

    if ref.scope == SCOPE_DOCUMENT:
        # 権限ゲート（fail-closed）。閲覧不可・不存在は 404。
        _ensure_document_viewable(ref.document_id or "", current_user)

    try:
        context_result = context_lens.build(ref)
    except Exception:  # noqa: BLE001
        logger.warning(
            "deliberation context lens failed for %s:%s", ref.element_type, ref.element_id, exc_info=True
        )
        return {"available": False, "note": "コンテキスト投影の取得に失敗しました"}

    if context_result is None:
        return {"available": False, "note": "この要素型にはコンテキスト投影がありません"}
    return _teacher_view(ref.document_id, {"available": True, **context_result})


# ---------------------------------------------------------------------------
# Phase W-β: 同一性リンク（element_identity_links）
# ---------------------------------------------------------------------------


class IdentityLinkCreateRequest(BaseModel):
    """同一性リンク候補の作成リクエスト（設計書 §8）。confidence は受け取らない
    （本エンドポイントは人間操作起点。LLM 候補の confidence 付き作成は Phase W-2 の
    対話ループが `core.deliberation.identity_links.create_candidate` を直接呼ぶ想定）。
    """

    instance_element_type: str
    instance_element_id: str
    document_id: str | None = Field(
        default=None,
        description="equation / evidence / derivation 要素で必須（refs.resolve の一意化に使う）。他型では無視される。",
    )
    shared_part_id: str
    local_expression: dict[str, Any] = Field(default_factory=dict)
    evidence: list[Any] = Field(default_factory=list)
    reason: str = ""


@router.post("/identity-links")
def create_identity_link(
    body: IdentityLinkCreateRequest,
    response: Response,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """インスタンス要素 ↔ 共通部品（shared_part）の同一性リンク候補を1件作成する。

    常に ``status='candidate'``（KN-3）。インスタンス側の表記は書き換えない（KN-2）。
    解釈の付与は editor 以上（W5）— ``_ensure_document_editable`` を通す。
    """
    try:
        instance_ref = refs.resolve(
            body.instance_element_type, body.instance_element_id, document_id=body.document_id
        )
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc
    if instance_ref.scope != SCOPE_DOCUMENT:
        raise HTTPException(
            status_code=422,
            detail="identity link source must be a document-scoped instance element",
        )
    _require_identity_linkable(instance_ref.element_type)
    _ensure_document_editable(instance_ref.document_id or "", current_user)

    try:
        shared_part_ref = refs.resolve(ELEMENT_SHARED_PART, body.shared_part_id)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc

    link = identity_links.create_candidate(
        instance_ref,
        shared_part_ref.element_id,
        local_expression=body.local_expression,
        evidence=body.evidence,
        reason=body.reason,
        created_by=current_user.get("id"),
        # KR4（概念レジストリ §4.6）: W層 UI からの手動作成は教員の判断そのもの。
        mapping_justification=MAPPING_JUSTIFICATION_MANUAL,
    )
    outcome = str(link.get("outcome") or identity_links.LINK_OUTCOME_CREATED)
    if outcome == identity_links.LINK_OUTCOME_CREATED:
        # 監査は状態が変わったときだけ（既存行を返しただけなら記帳しない）。
        record_review_event(
            AUDIT_ENTITY_DELIBERATION,
            link["id"],
            "",
            link["status"],
            current_user.get("id"),
            {
                "action": "identity_link.create",
                "instance_element_type": instance_ref.element_type,
                "instance_element_id": instance_ref.element_id,
                "instance_document_id": instance_ref.document_id,
                "shared_part_id": shared_part_ref.element_id,
            },
        )
        response.status_code = 201
    # IK-0918: 新規・既存（候補のまま / 確定済み / 却下済み）を事実文で言い分ける。
    # 既存のキー集合は保ったまま outcome / facts を足す（追加のみ）。
    payload = _identity_link_response(link)
    payload["outcome"] = outcome
    payload["facts"] = [identity_links.LINK_OUTCOME_FACTS.get(outcome, "")]
    return payload


def _ensure_identity_link_decidable(existing: dict[str, Any]) -> None:
    """IK-1076: 判断の対象でない行への確定・候補に戻すを 409（日本語の事実文）で断る。"""
    try:
        decidable = _identity_link_response(existing).get("decidable", True)
    except Exception:  # noqa: BLE001 — 判定できないときは止めない（fail-open・従来どおり）
        logger.debug("identity link decidable check failed", exc_info=True)
        return
    if decidable is False:
        raise HTTPException(status_code=409, detail=identity_links.LINK_UNDECIDABLE_CONFLICT)


def _decide_identity_link(
    link_id: str, status: str, current_user: dict, *, reason: str = ""
) -> dict[str, Any]:
    existing = identity_links.get_by_id(link_id)
    if not existing:
        raise HTTPException(status_code=404, detail="identity link not found")
    _ensure_document_editable(existing["instance_document_id"], current_user)
    if status == IDENTITY_LINK_STATUS_CONFIRMED:
        # IK-1076: 判断の対象でない行（置き換わった部品・見送った概念）は確定しない。
        _ensure_identity_link_decidable(existing)

    result = identity_links.decide(
        link_id, status=status, decided_by=current_user.get("id"), reason=reason
    )
    if result is None:
        raise HTTPException(status_code=409, detail="identity link already decided")

    metadata: dict[str, Any] = {"action": f"identity_link.{status}"}
    if reason:
        metadata["reason"] = reason[:500]
    record_review_event(
        AUDIT_ENTITY_DELIBERATION,
        link_id,
        existing["status"],
        status,
        current_user.get("id"),
        metadata,
    )
    response = _identity_link_response(result)
    # IK-0953: 判断の直後の知らせ（印・判断した人・日付と、学生に出る条件）。
    fact = identity_links.decision_outcome_fact(
        status,
        str(response.get("decision_line") or ""),
        instance_element_type=existing.get("instance_element_type"),
    )
    if fact:
        response["outcome_fact"] = fact
    return response


def _reword_same_paper_reasons(responses: list[dict[str, Any]]) -> None:
    """IK-0980: 組の相手が同じ論文の別の版なのに「別の論文の記述と…」と言う根拠の文を言い換える。

    表示だけ（保存値は ``recorded_reason`` に残す）。判定は ``identity_candidates.same_paper``
    （arXiv ID → 題名の決定論）。DB に届かなければ何もしない（fail-soft）。
    """
    targets = [
        r for r in responses
        if str(r.get("reason") or "").startswith(identity_links.OTHER_PAPER_REASON_PREFIX)
    ]
    if not targets:
        return
    doc_ids = sorted({str(r.get("instance_document_id") or "") for r in responses} - {""})
    if len(doc_ids) < 2:
        return
    try:
        from core.library.identity_candidates import resolve_same_paper_documents
        from core.postgres import get_session as _get_session

        session = _get_session()
        try:
            same_by_doc = {
                d: resolve_same_paper_documents(session, document_id=d, candidate_document_ids=doc_ids)
                for d in {str(r.get("instance_document_id") or "") for r in targets} - {""}
            }
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 表示の補助（fail-soft）
        logger.debug("same paper lookup failed", exc_info=True)
        return
    for r in targets:
        part = str(r.get("shared_part_id") or "")
        doc = str(r.get("instance_document_id") or "")
        partner_docs = {
            str(o.get("instance_document_id") or "")
            for o in responses
            if o is not r and str(o.get("shared_part_id") or "") == part
        } - {"", doc}
        same = bool(partner_docs) and partner_docs <= same_by_doc.get(doc, set())
        reworded = identity_links.reworded_same_paper_reason(r.get("reason"), partner_is_same_paper=same)
        if reworded:
            r["recorded_reason"] = str(r.get("reason") or "")
            r["reason"] = reworded


def _attach_pair_confirm_questions(responses: list[dict[str, Any]]) -> None:
    """同じ共通部品に結び付いた行どうしを対として問い直す（IK-1026 / IK-1020・表示だけ）。

    候補の行の ``confirm_question`` を、比べる相手（版・論文題名・部品名）を名指しした問いに
    差し替える。相手の行の部品が live に無い（再解析で置き換わった）ときは、その事実を先に言う
    問いと根拠の文にする。
    """
    by_part: dict[str, list[dict[str, Any]]] = {}
    for item in responses:
        by_part.setdefault(str(item.get("shared_part_id") or ""), []).append(item)
    for items in by_part.values():
        for item in items:
            if item.get("decidable") is False:
                # IK-1076: 判断の対象でない行には問いを作らない（名前の引けない部品を名指ししない）。
                item.pop("confirm_question", None)
                continue
            if str(item.get("status") or "") != IDENTITY_LINK_STATUS_CANDIDATE:
                # IK-1050（第 7 波）: 判断した行でも、組の相手が全部置き換わっていれば保存値の根拠
                # （「別の論文の記述と…」）より先に置き換わりの事実を言う（元の文は recorded_reason）。
                peers = [
                    o for o in items
                    if o is not item
                    and str(o.get("instance_element_type") or "") == str(item.get("instance_element_type") or "")
                ]
                if peers and not any(str(o.get("instance_label") or "").strip() for o in peers):
                    item["recorded_reason"] = str(item.get("reason") or "")
                    item["reason"] = identity_links.PARTNER_REPLACED_REASON
                continue
            others = [
                o for o in items
                if o is not item
                and str(o.get("status") or "") in (IDENTITY_LINK_STATUS_CANDIDATE, IDENTITY_LINK_STATUS_CONFIRMED)
                and str(o.get("instance_element_type") or "") == str(item.get("instance_element_type") or "")
            ]
            live = [o for o in others if str(o.get("instance_label") or "").strip()]
            side = identity_links.instance_side_label(
                item.get("instance_document_format_label"), item.get("instance_document_title")
            )
            if live:
                item["confirm_question"] = identity_links.pair_confirm_question(
                    instance_type_label=str(item.get("instance_type_label") or ""),
                    instance_label=str(item.get("instance_label") or ""),
                    instance_side=side,
                    partners=[
                        (
                            str(o.get("instance_type_label") or ""),
                            str(o.get("instance_label") or ""),
                            identity_links.instance_side_label(
                                o.get("instance_document_format_label"), o.get("instance_document_title")
                            ),
                        )
                        for o in live
                    ],
                    shared_part_name=str(item.get("shared_part_name") or ""),
                )
            elif others:
                item["confirm_question"] = identity_links.partner_replaced_question(
                    str(item.get("instance_type_label") or ""),
                    str(item.get("instance_label") or ""),
                    side,
                    str(item.get("shared_part_name") or ""),
                )
                item["reason"] = identity_links.PARTNER_REPLACED_REASON


@router.post("/identity-links/{link_id}/confirm")
def confirm_identity_link(
    link_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """同一性リンク候補を確定する（KN-3: 人間のみ。行削除はしない・W4）。"""
    return _decide_identity_link(link_id, IDENTITY_LINK_STATUS_CONFIRMED, current_user)


class IdentityLinkRejectRequest(BaseModel):
    reason: str = ""


#: IK-1050: 見送りの理由が空のときの文（エントリの見送り・確定の取り消しと同じ作法）。
IDENTITY_LINK_REJECT_REASON_REQUIRED = "見送りの理由を書いてください（記録に残ります）。"


@router.post("/identity-links/{link_id}/reject")
def reject_identity_link(
    link_id: str,
    body: IdentityLinkRejectRequest | None = None,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """同一性リンク候補を見送る（status 遷移で保持・P4。行削除はしない）。

    IK-1050（第 7 波）: 理由必須（KR7）。body ``{"reason": "…"}`` が無い・空は 422。
    理由は行（``revoke_reason`` 列 = 否定の判断の理由）と監査の両方に残る。
    """
    reason = str((body.reason if body is not None else "") or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail=IDENTITY_LINK_REJECT_REASON_REQUIRED)
    return _decide_identity_link(
        link_id, IDENTITY_LINK_STATUS_REJECTED, current_user, reason=reason
    )


class IdentityLinkRevokeRequest(BaseModel):
    reason: str = ""


@router.post("/identity-links/{link_id}/revoke")
def revoke_identity_link(
    link_id: str,
    body: IdentityLinkRevokeRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """確定した同一性リンクを取り消す（IK-0953。confirmed → revoked・理由必須・行は残す）。

    権限は確定と同じ（インスタンス側の論文の編集権限）。確定でない行は 409、理由が空は 422。
    確定者の記録は上書きせず、取り消した人・理由・日時を別に残し、監査
    ``identity_link.revoked`` を記帳する。学生側は確定（confirmed）だけを読むので、
    取り消した結び付きは学生の「共通部品」から消える。
    """
    reason = str(body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="取り消しの理由を書いてください。")
    existing = identity_links.get_by_id(link_id)
    if not existing:
        raise HTTPException(status_code=404, detail="identity link not found")
    _ensure_document_editable(existing["instance_document_id"], current_user)
    if str(existing.get("status") or "") != IDENTITY_LINK_STATUS_CONFIRMED:
        raise HTTPException(status_code=409, detail="確定した結び付きだけを取り消せます。")
    result = identity_links.revoke(link_id, revoked_by=current_user.get("id"), reason=reason)
    if result is None:
        raise HTTPException(status_code=409, detail="確定した結び付きだけを取り消せます。")
    record_review_event(
        AUDIT_ENTITY_DELIBERATION,
        link_id,
        IDENTITY_LINK_STATUS_CONFIRMED,
        IDENTITY_LINK_STATUS_REVOKED,
        current_user.get("id"),
        {
            "action": "identity_link.revoked",
            "reason": reason[:500],
            "confirmed_by": existing.get("decided_by"),
            "shared_part_id": existing.get("shared_part_id"),
        },
    )
    return _identity_link_response(result)


class IdentityLinkRestoreRequest(BaseModel):
    reason: str = ""


#: IK-1062: 候補に戻す理由が空のときの文。
IDENTITY_LINK_RESTORE_REASON_REQUIRED = "候補に戻す理由を書いてください（記録に残ります）。"
IDENTITY_LINK_RESTORE_CONFLICT = "見送った結び付きか、確定を取り消した結び付きだけを候補に戻せます。"


@router.post("/identity-links/{link_id}/restore")
def restore_identity_link(
    link_id: str,
    body: IdentityLinkRestoreRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """見送った・確定を取り消した同一性リンクを候補に戻す（IK-1062。人間のみ・理由必須・行は残す）。

    権限は確定と同じ（インスタンス側の論文の編集権限）。否定の状態（rejected / revoked）でない行は
    409、理由が空は 422。前の判断の記録は上書きせず、戻した人・日時・理由・前の状態を残し、監査
    ``identity_link.restored`` を記帳する。戻すのは教員の操作だけで、パイプラインは戻さない（KR2）。
    学生の画面は confirmed だけを読むので、改めて確定するまで変わらない。
    """
    reason = str(body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail=IDENTITY_LINK_RESTORE_REASON_REQUIRED)
    existing = identity_links.get_by_id(link_id)
    if not existing:
        raise HTTPException(status_code=404, detail="identity link not found")
    _ensure_document_editable(existing["instance_document_id"], current_user)
    if str(existing.get("status") or "") not in identity_links.RESTORE_VOCABULARIES:
        raise HTTPException(status_code=409, detail=IDENTITY_LINK_RESTORE_CONFLICT)
    _ensure_identity_link_decidable(existing)  # IK-1076
    result = identity_links.restore(
        link_id,
        restored_by=current_user.get("id"),
        reason=reason,
        audit_entity_type=AUDIT_ENTITY_DELIBERATION,
        record_audit=record_review_event,
    )
    if result is None:
        raise HTTPException(status_code=409, detail=IDENTITY_LINK_RESTORE_CONFLICT)
    response = _identity_link_response(result)
    fact = identity_links.decision_outcome_fact(
        IDENTITY_LINK_STATUS_CANDIDATE, str(response.get("restore_line") or "")
    )
    if fact:
        response["outcome_fact"] = fact
    return response


@router.get("/elements/{element_type}/{element_id}/identity-links")
def list_identity_links_for_element(
    element_type: str,
    element_id: str,
    document_id: str | None = Query(
        default=None,
        description="equation / evidence / derivation 要素で必須。他型では無視される。",
    ),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """インスタンス要素に付いた同一性リンク一覧（候補・確定・却下すべて。P4）。

    shared_part（domain-scoped）は別エンドポイント（``GET /shared-parts/{id}/identity-links``）
    を使う（L層の開示方針が異なるため。§5 W5）。
    """
    try:
        ref = refs.resolve(element_type, element_id, document_id=document_id)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc
    if ref.scope != SCOPE_DOCUMENT:
        raise HTTPException(
            status_code=422,
            detail="use GET /shared-parts/{shared_part_id}/identity-links for shared_part elements",
        )
    _require_identity_linkable(ref.element_type)
    _ensure_document_viewable(ref.document_id or "", current_user)

    links = identity_links.list_for_instance(ref.element_type, ref.element_id, ref.document_id or "")
    return {
        "ref": ref.to_dict(),
        "identity_links": [_identity_link_response(link) for link in links],
    }


@router.get("/elements/{element_type}/{element_id}/shared-part-candidates")
def list_shared_part_candidates_for_element(
    element_type: str,
    element_id: str,
    document_id: str | None = Query(
        default=None,
        description="equation / evidence / derivation 要素で必須。他型では無視される。",
    ),
    q: str = Query(
        default="",
        description="検索テキスト。空なら対象要素の内訳（label・text 等）から自動で組み立てる。",
    ),
    domain_key: str = Query(
        default="",
        description="教員が選んだ分野（IK-0890）。指定があればサーバの推定より優先する。",
    ),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """手動の同一性リンク作成用: 同分野の類似 library_entries 候補を返す（N2）。

    - 非LLM・DB 非変更（読み取りのみ）。検索は L層の既存 ``find_similar_entries``
      （embedding + ILIKE マージ。draft のみの active エントリも ILIKE 側で拾える —
      同一性リンクは ``library_entries.id`` を参照するため凍結の有無を問わない）の再利用。
    - ``domain_key`` は対象要素の document → 最新解析 run の cartridge_id からサーバ側で
      決定論的に解決する（``dialogue.document_domain_key``。フロントに domain 知識を
      持たせない）。解決できない場合は 0 件 + 事実文 note で縮退する（fail-soft）。
    - 対象は document-scoped インスタンスのみ（identity link の source 制約と同じ）。
      閲覧ゲートは ``_ensure_document_viewable``（検索は読み取り・作成時は
      ``POST /identity-links`` 側の ``_ensure_document_editable`` が別途ゲートする）。
    - 数値（distance 等）は返さない（W8）。
    """
    try:
        ref = refs.resolve(element_type, element_id, document_id=document_id)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc
    if ref.scope != SCOPE_DOCUMENT:
        raise HTTPException(
            status_code=422,
            detail="identity link source must be a document-scoped instance element",
        )
    _require_identity_linkable(ref.element_type)
    _ensure_document_viewable(ref.document_id or "", current_user)

    # IK-0890: 分野は「教員の選択 > 解析 run > コース > 配置」の段順で決める。
    # 複数・ゼロのときはサーバが黙って決めず、分野の選択肢（表示名付き）を返す。
    resolved_keys, domain_source = dialogue.resolve_document_domains(ref.document_id or "")
    selected = str(domain_key or "").strip()
    domain_choices = _shared_part_domain_choices(resolved_keys)
    if selected:
        if selected not in {c["domain_key"] for c in domain_choices}:
            raise HTTPException(status_code=422, detail="選んだ分野が見つかりません。")
        domain_key = selected
        domain_source = SHARED_PART_DOMAIN_SOURCE_SELECTED
    elif len(resolved_keys) == 1:
        domain_key = resolved_keys[0]
    else:
        return {
            "domain_key": "",
            "domain_label": "",
            "domain_source": domain_source,
            "domains": domain_choices,
            "entries": [],
            "note": (
                SHARED_PART_DOMAIN_NOTE_MULTIPLE if resolved_keys else SHARED_PART_DOMAIN_NOTE_UNDECIDED
            ),
        }
    domain_label = next(
        (c["domain_label"] for c in domain_choices if c["domain_key"] == domain_key), ""
    )
    base: dict[str, Any] = {
        "domain_key": domain_key,
        "domain_label": domain_label,
        "domain_source": domain_source,
        "domains": domain_choices,
    }

    query_text = (q or "").strip()
    if not query_text:
        try:
            query_text = dialogue.identity_query_text(decomposition.build(ref))
        except ElementResolutionError as exc:
            raise _http_from_resolution_error(exc) from exc
    if not query_text:
        return {**base, "entries": [], "note": "検索テキストを入力してください。"}

    settings = get_settings()
    top_k = int(getattr(settings, "deliberation_identity_candidates_top_k", 5))
    hits = library_search.find_similar_entries(
        domain_key=domain_key,
        text=query_text,
        entry_type=dialogue.identity_entry_type_for_element(ref.element_type),
        top_k=top_k,
        # IK-0928: 教員の検索の埋め込みを U層の機能に帰属させる。
        feature=library_search.FEATURE_SHARED_PART_SEARCH,
        user_id=current_user.get("id"),
    )
    entries = [
        {
            "shared_part_id": str(hit.get("entry_id") or ""),
            "name": str(hit.get("name") or ""),
            "aliases": [str(a) for a in (hit.get("aliases") or []) if str(a or "").strip()],
            "summary": str(hit.get("summary") or ""),
        }
        for hit in hits
        if hit.get("entry_id")
    ]
    response: dict[str, Any] = {**base, "entries": entries}
    if not entries:
        response["note"] = "同分野の共通部品が見つかりません。"
    return response


#: 分野の出所: 教員が選んだ（IK-0890。``dialogue.DOMAIN_SOURCE_*`` と並ぶ）。
SHARED_PART_DOMAIN_SOURCE_SELECTED = "selected"
#: 分野が決まっていない教材（解析・コース・配置のどれにも分野が無い）の事実文。
SHARED_PART_DOMAIN_NOTE_UNDECIDED = "この教材は分野が決まっていません。分野を選ぶと共通部品を探せます。"
#: 複数の分野に関わる教材の事実文。
SHARED_PART_DOMAIN_NOTE_MULTIPLE = "この教材は複数の分野に関わっています。分野を選ぶと共通部品を探せます。"


def _shared_part_domain_choices(resolved_keys: list[str]) -> list[dict[str, str]]:
    """共通部品を探せる分野の選択肢（表示名付き・ライブラリの分野一覧と同じ表示名）。

    並びは「この教材に当たった分野 → ライブラリにエントリがある分野」。fail-soft。
    """
    keys: list[str] = [k for k in resolved_keys if k]
    try:
        for d in library_store.domain_summary():
            key = str(d.get("domain_key") or "").strip()
            if key and key not in keys:
                keys.append(key)
    except Exception:  # noqa: BLE001 — 一覧が引けなくても当たった分野は出す
        logger.debug("library domain summary unavailable", exc_info=True)
    choices: list[dict[str, str]] = []
    try:
        from core.atlas_state import domain_display_name
        from core.library import schema as _lib_schema
        from core.postgres import get_session as _get_session

        session = _get_session()
        try:
            for key in keys:
                label = (
                    _lib_schema.DOMAIN_UNASSIGNED_LABEL
                    if key == _lib_schema.DOMAIN_KEY_UNASSIGNED
                    else domain_display_name(session, key)
                )
                choices.append({"domain_key": key, "domain_label": label})
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.debug("domain labels unavailable", exc_info=True)
        choices = [{"domain_key": k, "domain_label": ""} for k in keys]
    return choices


@router.get("/shared-parts/{shared_part_id}/identity-links")
def list_identity_links_for_shared_part(
    shared_part_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """共通部品（library_entry）に紐づく同一性リンク一覧。

    L層の開示方針（本文テキストは教員全体に開示）を踏襲し ``_require_teacher`` のみ
    だが、各リンクは由来論文（``instance_document_id``）の情報を含む（どの論文の
    どの表現かという由来 document 由来の情報）ため、各インスタンス document の
    閲覧権限が無いリクエスト者には見せない（レビュー指摘: 従来は無条件で返していた）。
    隠した件数は ``hidden_count`` として正直に返す（黙って欠落させない・P4/出所の正直さ）。
    """
    try:
        ref = refs.resolve(ELEMENT_SHARED_PART, shared_part_id)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc

    links = identity_links.list_for_shared_part(ref.element_id)
    visible, hidden = _filter_by_document_view(
        links, "instance_document_id", _make_document_view_checker(current_user)
    )
    responses = [_identity_link_response(link) for link in visible]
    # IK-1026 / IK-1020: 対の相手を名指しした確認の問い（相手が置き換わった行はその事実を言う）。
    _attach_pair_confirm_questions(responses)
    _reword_same_paper_reasons(responses)
    return {
        "ref": ref.to_dict(),
        "identity_links": responses,
        "hidden_count": hidden,
    }


# ---------------------------------------------------------------------------
# Phase 2: 対話的検討 + 候補注釈 + コミットルーティング
# ---------------------------------------------------------------------------


class SessionCreateRequest(BaseModel):
    """対話セッション開始リクエスト（設計書 §8）。"""

    scope: str
    element_type: str
    element_id: str
    document_id: str | None = Field(
        default=None,
        description="equation / evidence / derivation 要素で必須（refs.resolve の一意化に使う）。他型では無視される。",
    )
    title: str = ""


class SelectedFigureContext(BaseModel):
    """Bounded UI focus hint; never treated as evidence or hidden authority."""

    kind: Literal["part", "observation", "subject"]
    id: str = Field(min_length=1, max_length=160)
    label: str = Field(min_length=1, max_length=300)


class MessageCreateRequest(BaseModel):
    content: str
    selected_context: SelectedFigureContext | None = None
    # 応答文体の改訂（§15）: 音声モードは読み上げ用の spoken を**同じ1コールで**
    # 受け取る（新エンドポイント・追加コールを作らない）。既定は従来どおり text。
    response_mode: Literal["text", "spoken"] = "text"
    # 画面文脈アダプター（§4.2）: 参照だけの optional フィールド。未指定は従来動作。
    screen_context: ScreenContextPayload | None = None
    # M層 Phase 3（llm_model_selection_design.md §6.5）: この実行だけのモデル上書き
    # （scene "deliberation"。figure 要素は "deliberation:vision" として vision
    # capability を必須検証する）。未指定は従来どおり resolve_model()。
    model: str | None = None


def _screen_method_card_for_teacher(ctx: Any) -> dict[str, Any]:
    """``selection.method_card_key`` が指す手法のカードの教員向け DTO（候補を含む・無ければ ``{}``）。"""
    from core.assistant_context.schema import selected_method_card_key

    key = selected_method_card_key(getattr(ctx, "selection", None))
    if not key:
        return {}
    try:
        from core.method_cards import projection as method_card_projection
        from core.method_cards import store as method_card_store
        from core.postgres import get_session as _get_session

        session = _get_session()
        try:
            cards = method_card_store.load_cards(session)
        finally:
            session.close()
        dto = method_card_projection.build_card_dto(cards, key)
    except Exception:  # noqa: BLE001 - 読めないなら載せないだけ（SA2）
        logger.debug("screen_context: method card unavailable", exc_info=True)
        return {}
    return dto if dto.get("available") else {}


def _screen_context_block(body: Any, document_id: str, *, paper_layer: dict | None = None) -> str:
    """``body.screen_context`` を事実文ブロックへ解決する（§4.4・両対話経路の共通経路）。

    - セッションの document と ``selection.document_id`` が一致するときだけ解決する
      （不一致は無視 = 他文書の参照で越境させない）。
    - sources の取得は ``GET .../paper-layer`` と同じ ``build_paper_layer_for_document``
      （二重実装しない）。import は遅延させて route 間の循環 import を避ける。
    - どこで失敗しても空文字を返す（SA2 fail-soft: 対話は止めない・「見えないものが
      ある」と言わない）。**保存する message content には決して混ぜない**（SA6）。
    """
    payload = getattr(body, "screen_context", None)
    if payload is None:
        return ""
    doc_id = str(document_id or "").strip()
    if not doc_id:
        return ""
    try:
        ctx = normalize_screen_context(payload.model_dump())
    except Exception:  # pragma: no cover - 防御的（正規化は例外を出さない契約）
        return ""
    if ctx is None:
        return ""
    if str(ctx.selection.get("document_id") or "") != doc_id:
        return ""

    sources: dict[str, Any] = {}
    try:
        from routes.theory_components import build_paper_layer_for_document

        # グラフ全体対話はこのターンで組んだ論文層を渡す（二度組まない・IK-1400）。
        sources = {"paper_layer": paper_layer if paper_layer is not None else build_paper_layer_for_document(doc_id)}
    except Exception:
        logger.debug("screen_context: paper layer unavailable for %s", doc_id, exc_info=True)
        sources = {}
    # 手法のカード Phase 4（method_cards_design.md §8.2）: 教員がカードを開いたまま尋ねると、カードの
    # 一般の説明が渡る（教員は下書き・候補のカードも可）。読めなければ載せないだけ（SA2）。
    method_card = _screen_method_card_for_teacher(ctx)
    if method_card:
        sources["method_card"] = method_card

    try:
        return render_block(resolve_screen_context(ctx, sources))
    except Exception:  # pragma: no cover - 防御的（resolve/render は例外を出さない契約）
        logger.debug("screen_context: resolution failed for %s", doc_id, exc_info=True)
        return ""


def _graph_paper_layer_for_turn(document_id: str) -> tuple[dict | None, dict]:
    """グラフ全体対話の1ターンで使う論文層と、その組み立てで読んだ artifact（閲覧ゲートは
    呼び出し側で通過済み）。失敗は ``(None, {})``。artifact は理論モジュールに渡し、読み直さない。"""
    try:
        from routes.theory_components import build_paper_layer_for_document

        sink: dict[str, Any] = {}
        dto = build_paper_layer_for_document(document_id, artifacts_sink=sink)
    except Exception:
        logger.debug("graph dialogue: paper layer unavailable for %s", document_id, exc_info=True)
        return None, {}
    if not isinstance(dto, dict):
        return None, {}
    return dto, (sink.get("artifacts") or {})


def _graph_theory_modules_for_turn(document_id: str, artifacts: dict) -> dict | None:
    """理論モジュール DTO（外へ出す式・結果の式の優先に使う）。artifact が無ければ組まない。失敗は None。"""
    if not artifacts:
        return None
    try:
        from routes.theory_components import build_theory_modules_for_document

        dto = build_theory_modules_for_document(document_id, artifacts=artifacts)
    except Exception:
        logger.debug("graph dialogue: theory modules unavailable for %s", document_id, exc_info=True)
        return None
    return dto if isinstance(dto, dict) and dto.get("available", True) else None


def _session_response(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": session["id"],
        "scope": session["scope"],
        "element_type": session["element_type"],
        "element_id": session["element_id"],
        "document_id": session.get("document_id"),
        "domain_key": session.get("domain_key"),
        "title": session.get("title", ""),
        "messages": session.get("messages") or [],
        "created_at": session.get("created_at", ""),
    }


def _annotation_response(annotation: dict[str, Any]) -> dict[str, Any]:
    """候補/確定/却下注釈を API 応答用に整形する（W8: confidence は生値を返さずラベルのみ。
    ``identity_links.confidence_label`` を再利用し、W層内で閾値の定義を二重化しない）。
    """
    commit_supported, commit_note = delib_annotations.commit_capability(annotation)
    return {
        "id": annotation["id"],
        "kind": annotation["kind"],
        "body": annotation.get("body") or {},
        "evidence": annotation.get("evidence") or [],
        "reason": annotation.get("reason", ""),
        "confidence_label": identity_links.confidence_label(annotation.get("confidence")),
        "status": annotation["status"],
        "committed_target": annotation.get("committed_target") or {},
        "created_at": annotation.get("created_at", ""),
        "commit_supported": commit_supported,
        "commit_note": commit_note,
    }


def _http_from_commit_error(exc: delib_annotations.CommitRoutingError) -> HTTPException:
    status = {"not_found": 404, "conflict": 409}.get(exc.kind, 422)
    return HTTPException(status_code=status, detail=str(exc))


def _ensure_session_owner(session: dict[str, Any] | None, current_user: dict) -> dict[str, Any]:
    """セッションの作成者本人のみアクセスできる（他人のセッションは404。設計書 §8）。"""
    if not session or session.get("created_by") != current_user.get("id"):
        raise HTTPException(status_code=404, detail="deliberation session not found")
    return session


@router.post("/sessions")
def create_deliberation_session(
    body: SessionCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """対話セッションを開始する（設計書 §8）。

    ゲート: document-scoped 要素は ``_ensure_document_viewable``（fail-closed・W5）。
    domain-scoped（shared_part）は L層方針により ``_require_teacher`` のみ。

    ID 解決は overview と同じ規約（``refs.resolve_with_agent_id``。agent 側 ID は
    ``document_id`` スコープ必須の fail-closed）。永続化するのは解決後の
    ``ref.element_id``（常に DB UUID）なので、以降の ``POST .../messages`` は
    厳格な ``refs.resolve`` のままで解決できる。
    """
    try:
        ref = refs.resolve_with_agent_id(
            body.element_type, body.element_id, document_id=body.document_id
        )
    except ElementResolutionError as exc:
        if _AGGREGATED_MAIN_NODE_RE.match(str(body.element_id or "")):
            # 主グラフの集約ノードは部品の行を持たない（設計どおり）。何をすれば開けるかを
            # 事実で返す（第 14 周 brain-te03 seq16: 理由の無い「見つかりませんでした」）。
            raise HTTPException(status_code=404, detail=FACT_AGGREGATED_MAIN_NODE) from exc
        raise _http_from_resolution_error(exc) from exc
    if ref.scope != body.scope:
        raise HTTPException(
            status_code=422,
            detail=f"scope {body.scope!r} does not match the resolved element (scope={ref.scope!r})",
        )
    if ref.element_type not in DIALOGUE_SESSION_ELEMENT_TYPES:
        # deliberation_sessions.element_type の CHECK（migration 049 / 064 / 075）と同じ
        # 集合をコード側でも fail-closed に強制する。概念レジストリが同一性リンクの
        # source として足した ``symbol`` は W層モーダルの対象ではない（§4.7 の非スコープ）
        # ので、DB エラーで 500 になる前に事実文の 422 へ倒す。
        raise HTTPException(
            status_code=422,
            detail="この要素では対話セッションを開始できません",
        )
    if ref.scope == SCOPE_DOCUMENT:
        _ensure_document_viewable(ref.document_id or "", current_user)

    session = delib_store.create_session(ref, title=body.title, created_by=current_user.get("id"))
    record_review_event(
        AUDIT_ENTITY_DELIBERATION,
        session["id"],
        "",
        "session_started",
        current_user.get("id"),
        {"action": "session.create", "element_type": ref.element_type, "element_id": ref.element_id},
    )
    return {"session": _session_response(session)}


@router.get("/sessions/{session_id}")
def get_deliberation_session(
    session_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """セッション取得（messages 込み）。作成者本人のみ（他人のセッションは404）。"""
    session = _ensure_session_owner(delib_store.get_session_by_id(session_id), current_user)
    return {"session": _session_response(session)}


@router.post("/sessions/{session_id}/messages")
def post_deliberation_message(
    session_id: str,
    body: MessageCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """1ターン送信 → 応答 + 候補注釈（1 LLM コール・W6）。

    grounding（面①内訳 + 面②レンズ要約）は最初の user メッセージにのみ注入する
    （設計書 §5）。cross_corpus / exemplar_images の権限フィルタは overview と同じ
    route 層ゲートを適用してから grounding テキスト化する（W5）。figure 要素は
    vision（画像添付）で対話する。生成された候補注釈は常に ``status='candidate'``
    で永続化する（W2）。
    """
    session = _ensure_session_owner(delib_store.get_session_by_id(session_id), current_user)

    try:
        ref = refs.resolve(
            session["element_type"], session["element_id"], document_id=session.get("document_id")
        )
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc
    if ref.scope == SCOPE_DOCUMENT:
        _ensure_document_viewable(ref.document_id or "", current_user)

    user_content = (body.content or "").strip()
    if not user_content:
        raise HTTPException(status_code=422, detail="content is required")

    if not dialogue.check_and_count_llm_call(session_id, current_user.get("id")):
        raise HTTPException(
            status_code=429,
            detail="本日またはこのセッションでの対話回数の上限に達しました。しばらくしてから再度お試しください。",
        )

    # M層 Phase 3（§6.5）: この実行だけのモデル上書き。figure 要素は画像添付（vision）
    # 経路になるため "deliberation:vision" として capability=vision を必須検証する
    # （非 vision モデルへ落とす回帰を防ぐ、M5）。
    requested_model = (body.model or "").strip() or None
    if requested_model:
        _validation_scene = (
            "deliberation:vision" if ref.element_type == ELEMENT_FIGURE else llm_policy.SCENE_DELIBERATION
        )
        reason = llm_policy.validate_model_for_scene(_validation_scene, requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)

    grounding = dialogue.build_grounding(ref)
    if grounding.get("positioning", {}).get("available"):
        _apply_cross_corpus_gate(grounding["positioning"], current_user)
    if ref.element_type == ELEMENT_SHARED_PART:
        _apply_exemplar_image_gate(grounding["breakdown"], current_user)
    grounding_text = dialogue.grounding_to_text(grounding)
    llm_user_content = user_content
    if body.selected_context is not None:
        context = body.selected_context
        # This text is an explicit focus hint selected from the visible UI.
        # It is not persisted in the message and must not be mistaken for
        # source evidence or a teacher-confirmed statement.
        llm_user_content = (
            "[User-selected UI focus; use only to scope the question, not as evidence] "
            f"kind={context.kind}; id={context.id}; label={context.label}\n\n"
            + user_content
        )
    # 画面文脈（§4.4）: 独立ブロックとして当該ターンの入力の先頭にだけ足す。
    # document scope の要素だけが対象（domain scope の共通部品は論文層を持たない）。
    if ref.scope == SCOPE_DOCUMENT:
        screen_block = _screen_context_block(body, ref.document_id or "")
        if screen_block:
            llm_user_content = screen_block + "\n\n" + llm_user_content

    images: list[bytes] | None = None
    if ref.element_type == ELEMENT_FIGURE:
        image_bytes = dialogue.figure_image_bytes(ref.element_id)
        images = [image_bytes] if image_bytes else None

    prior_messages = [
        {"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")}
        for m in (session.get("messages") or [])
        if isinstance(m, dict)
    ]
    # 会話履歴のウィンドウ化（設計書 §2-2）。grounding は dialogue.build_llm_messages が
    # prior_messages + 今回発話のうち「最初に見つかった user メッセージ」に注入する
    # （dialogue.py:548-568）。prior_messages[0] は常にセッション最初のユーザー発話
    # （grounding が乗る場所）なので head_keep=1 でそれを保護する。セッション8コール
    # 上限下では実質 no-op（安全網）。
    prior_messages = window_history(prior_messages, max_messages=16, max_chars=4000, head_keep=1)

    result = dialogue.run_turn(
        ref,
        prior_messages=prior_messages,
        user_content=llm_user_content,
        grounding_text=grounding_text,
        images=images,
        model=requested_model,
        user_id=current_user.get("id"),
        response_mode=body.response_mode,
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    delib_store.append_messages(
        session_id,
        [
            {"role": "user", "content": user_content, "created_at": now_iso},
            {"role": "assistant", "content": result.reply, "created_at": now_iso},
        ],
    )

    created_annotations = delib_annotations.create_candidates_from_dialogue(
        ref,
        session_id=session_id,
        raw_items=result.annotations,
        created_by=current_user.get("id"),
    )
    for annotation in created_annotations:
        record_review_event(
            AUDIT_ENTITY_DELIBERATION,
            annotation["id"],
            "",
            annotation["status"],
            current_user.get("id"),
            {"action": "annotation.candidate_generated", "kind": annotation["kind"], "session_id": session_id},
        )

    # spoken / stance_label は**保存しない**（永続化するのは reply のみ = SA6 と同型）。
    # ラベルは対話結果（共通骨格 chat_turn.TurnResult 由来）から素通しする。
    return {
        "reply": result.reply,
        "annotations": [_annotation_response(a) for a in created_annotations],
        "degraded": result.degraded,
        "spoken": result.spoken,
        "stance_label": result.stance_label or AI_READING_LABEL,
    }


# ---------------------------------------------------------------------------
# グラフ対話レビュー: グラフ全体対話（graph_dialogue_review_design.md §5）
# ---------------------------------------------------------------------------
#
# 疑似要素型 ``document_graph`` のセッション（migration 075）。要素単位の対話と違い
# ElementRef を経由せず（refs.py 非改変）、grounding は最新の theory_component_graphs
# から core/deliberation/graph_dialogue.py が決定論的に組み立てる。**候補注釈は生成
# しない**（GR — 確定につながる操作は要素単位に降りてから）。コスト上限は要素対話と
# 同じ CostGate に相乗り（GR5）。閲覧できれば対話できる（W5 と同水準・GR6）。


class GraphMessageCreateRequest(BaseModel):
    content: str
    # 応答文体の改訂（§15）: 要素対話と同じ読み上げモード（既定は text）。
    response_mode: Literal["text", "spoken"] = "text"
    # 画面文脈アダプター（§4.2）: 要素対話と同じ optional フィールド・同じ解決経路。
    screen_context: ScreenContextPayload | None = None
    # M層: この実行だけのモデル上書き（scene "deliberation" として検証。vision なし）。
    model: str | None = None


def _resolve_graph_document(document_id: str, current_user: dict) -> str:
    """document_id / material_id を正規化し閲覧ゲートを通す（inventory と同じ fail-closed）。

    SYSTEM_ADMIN は存在すれば閲覧可（承認・却下側の ``_ensure_document_editable`` の
    ロール分岐と対称にする — 2026-08-29 レビュー是正。存在しない document は誰でも 404）。
    """
    access = resolve_document_access(current_user.get("id"), document_id)
    if not access.found:
        raise HTTPException(status_code=404, detail="Document not found")
    if not access.can_view and current_user.get("role") != ROLE_SYSTEM_ADMIN:
        raise HTTPException(status_code=404, detail="Document not found")
    return access.document_id


@router.post("/documents/{document_id}/graph-sessions")
def open_graph_dialogue_session(
    document_id: str,
    force_new: bool = Query(
        default=False,
        description="既存セッションを再開せず常に新しいセッションを作る（セッション上限到達後の再開手段）。",
    ),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """グラフ全体対話セッションの get-or-create（本人 × document で最新を再開）。

    グラフ未構築（ノード0）はセッションを作らず 422 の事実文（GR5 — 根拠の無い
    対話を開始しない）。``force_new=true`` は再開せず新規作成する — CostGate の
    セッション上限（in-memory・セッションID単位）に達した対話をやり直す唯一の口
    （2026-08-29 レビュー是正。履歴は旧セッションに残る = GR7）。
    """
    doc_id = _resolve_graph_document(document_id, current_user)
    graph = graph_dialogue.load_latest_graph(doc_id)
    try:
        graph_dialogue.build_graph_grounding(graph)
    except graph_dialogue.GraphNotAvailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session = None if force_new else graph_dialogue.find_latest_graph_session(doc_id, current_user.get("id"))
    created = False
    if not session:
        session = graph_dialogue.create_graph_session(doc_id, created_by=current_user.get("id"))
        created = True
        record_review_event(
            AUDIT_ENTITY_DELIBERATION,
            session["id"],
            "",
            "session_started",
            current_user.get("id"),
            {
                "action": "graph_session.create",
                "element_type": graph_dialogue.ELEMENT_DOCUMENT_GRAPH,
                "element_id": doc_id,
            },
        )
    return _teacher_view(doc_id, {"session": _session_response(session), "created": created})


@router.post("/documents/{document_id}/graph-sessions/{session_id}/messages")
def post_graph_dialogue_message(
    document_id: str,
    session_id: str,
    body: GraphMessageCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """グラフ全体対話の1ターン（1 LLM コール・W6。候補注釈なし）。"""
    doc_id = _resolve_graph_document(document_id, current_user)
    session = _ensure_session_owner(delib_store.get_session_by_id(session_id), current_user)
    if (
        session.get("element_type") != graph_dialogue.ELEMENT_DOCUMENT_GRAPH
        or session.get("element_id") != doc_id
    ):
        raise HTTPException(status_code=404, detail="deliberation session not found")

    user_content = (body.content or "").strip()
    if not user_content:
        raise HTTPException(status_code=422, detail="content is required")

    requested_model = (body.model or "").strip() or None
    if requested_model:
        reason = llm_policy.validate_model_for_scene(llm_policy.SCENE_DELIBERATION, requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)

    graph = graph_dialogue.load_latest_graph(doc_id)
    try:
        grounding = graph_dialogue.build_graph_grounding(graph)
    except graph_dialogue.GraphNotAvailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # CostGate の消費は全 422 経路（モデル検証・グラフ不在）の**後**に置く —
    # 失敗するリクエストで上限を焼かない（2026-08-29 レビュー是正）。
    if not dialogue.check_and_count_llm_call(session_id, current_user.get("id")):
        raise HTTPException(
            status_code=429,
            detail="本日またはこのセッションでの対話回数の上限に達しました。しばらくしてから再度お試しください。",
        )

    prior_messages = [
        {"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")}
        for m in (session.get("messages") or [])
        if isinstance(m, dict)
    ]
    # 要素対話と同じウィンドウ規約（16/4000/head_keep=1 — 先頭 user に grounding が乗る）。
    prior_messages = window_history(prior_messages, max_messages=16, max_chars=4000, head_keep=1)

    # この論文の式（graph_dialogue_review_design.md §19・IK-1400）: 構成図・論文の順に出ている
    # 式を grounding に載せる。論文層はこのターンで1回だけ組み、画面文脈の解決と共有する。
    paper_layer, turn_artifacts = _graph_paper_layer_for_turn(doc_id)
    if isinstance(grounding, dict):
        grounding["equations"] = graph_dialogue.build_equation_digest(
            paper_layer, _graph_theory_modules_for_turn(doc_id, turn_artifacts), query=user_content
        )
    grounding_text = graph_dialogue.graph_grounding_to_text(grounding)

    # 画面文脈（§4.4）: 当該ターンの LLM 入力にだけ足す。保存する content は
    # 生の user_content のまま（SA6）。
    llm_user_content = user_content
    screen_block = _screen_context_block(body, doc_id, paper_layer=paper_layer)
    if screen_block:
        llm_user_content = screen_block + "\n\n" + llm_user_content

    result = graph_dialogue.run_graph_turn(
        doc_id,
        prior_messages=prior_messages,
        user_content=llm_user_content,
        grounding_text=grounding_text,
        model=requested_model,
        user_id=current_user.get("id"),
        response_mode=body.response_mode,
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    delib_store.append_messages(
        session_id,
        [
            {"role": "user", "content": user_content, "created_at": now_iso},
            {"role": "assistant", "content": result.reply, "created_at": now_iso},
        ],
    )

    # spoken / stance_label は保存しない（append_messages は reply のみ）。
    # ラベルは対話結果（共通骨格 chat_turn.TurnResult 由来）から素通しする。
    return _teacher_view(
        doc_id,
        {
            "reply": result.reply,
            "degraded": result.degraded,
            "spoken": result.spoken,
            "stance_label": result.stance_label or AI_READING_LABEL,
        },
    )


@router.get("/elements/{element_type}/{element_id}/annotations")
def list_element_annotations(
    element_type: str,
    element_id: str,
    document_id: str | None = Query(
        default=None,
        description="equation / evidence / derivation 要素で必須（独立テーブルを持たないため document で一意化)。"
        "theory_claim / theory_component は agent 側 ID（comp_001 等）の解決スコープにも使う。",
    ),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """要素に付いた候補/確定/却下注釈の一覧（confidence はラベル・W8）。

    overview と同じ解決規約（``refs.resolve_with_agent_id``）を使う — モーダルは
    overview より先にこの一覧を取るため、agent 側 ID で開いたときに既存注釈だけが
    復元されない非対称が生じないようにする（W4）。
    """
    try:
        ref = refs.resolve_with_agent_id(element_type, element_id, document_id=document_id)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc
    if ref.scope == SCOPE_DOCUMENT:
        _ensure_document_viewable(ref.document_id or "", current_user)
    # domain-scoped（shared_part）は L層方針で _require_teacher のみ（overview と同型）。

    items = delib_store.list_annotations_for_element(
        ref.element_type, ref.element_id, document_id=ref.document_id, domain_key=ref.domain_key,
    )
    return {"annotations": [_annotation_response(a) for a in items]}


@router.post("/annotations/{annotation_id}/commit")
def commit_element_annotation(
    annotation_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """候補注釈を確定し、既存構造へルーティングする（``_ensure_document_editable``）。

    theory_component の meaning/decomposition、figure の構造化 decomposition、
    interpretation、identity、standardization を各保存先へ反映する。UI は
    ``commit_capability`` が false の候補には確定操作を提示しない。
    """
    existing = delib_store.get_annotation(annotation_id)
    if not existing:
        raise HTTPException(status_code=404, detail="annotation not found")
    if existing["scope"] == SCOPE_DOCUMENT:
        _ensure_document_editable(existing.get("document_id") or "", current_user)
    # domain-scoped（shared_part）は L層方針で _require_teacher のみ。
    # RC5: 学習者向けの説明になる種別・共通の構造を書き換える種別は、教える権能を持つ人だけが確定する。
    if (
        existing.get("kind") in _TEACH_ONLY_COMMIT_KINDS or existing["scope"] != SCOPE_DOCUMENT
    ) and not _has_capability(current_user, CAP_TEACH):
        raise HTTPException(status_code=403, detail=denied_text(CAP_TEACH))

    try:
        updated = delib_annotations.commit(annotation_id, current_user_id=current_user.get("id"))
    except delib_annotations.CommitRoutingError as exc:
        raise _http_from_commit_error(exc) from exc

    record_review_event(
        AUDIT_ENTITY_DELIBERATION,
        annotation_id,
        existing["status"],
        updated["status"],
        current_user.get("id"),
        {"action": "annotation.commit", "kind": existing["kind"]},
    )
    return {
        "annotation": _annotation_response(updated),
        "committed_target": updated.get("committed_target") or {},
    }


@router.post("/annotations/{annotation_id}/dismiss")
def dismiss_element_annotation(
    annotation_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """候補注釈を却下する（status 遷移で保持・W4。``_ensure_document_editable``）。"""
    existing = delib_store.get_annotation(annotation_id)
    if not existing:
        raise HTTPException(status_code=404, detail="annotation not found")
    if existing["scope"] == SCOPE_DOCUMENT:
        _ensure_document_editable(existing.get("document_id") or "", current_user)

    updated = delib_annotations.dismiss(annotation_id, updated_by=current_user.get("id"))
    if updated is None:
        raise HTTPException(status_code=409, detail="annotation is not a candidate (already decided)")

    record_review_event(
        AUDIT_ENTITY_DELIBERATION,
        annotation_id,
        existing["status"],
        updated["status"],
        current_user.get("id"),
        {"action": "annotation.dismiss", "kind": existing["kind"]},
    )
    return {"annotation": _annotation_response(updated)}


# ---------------------------------------------------------------------------
# Phase S: 標準化判定 worker の手動バッチ起動（知識ネットワークビジョン §6・§7）
# ---------------------------------------------------------------------------
#
# domain-scoped（shared_part）なので L層方針で ``_require_teacher`` のみ（overview /
# identity-links の shared_part 系エンドポイントと同型）。LLM 呼び出し・retrieval を
# 含む実処理は同期処理せず、既存の tension/doubt.scope_candidates と同型の daemon
# thread へ委譲する（結果は element_annotations の candidate として非同期に書かれ、
# 教員は GET .../annotations で後から確認する）。冪等性チェック（既に candidate/committed
# の standardization 注釈があるか）だけは軽い DB 読み取りのため同期で行い、件数の生数字を
# 出さない事実文で応答する（W8）。


@router.post("/shared-parts/{shared_part_id}/standardization/assess")
def assess_shared_part_standardization(
    shared_part_id: str,
    force: bool = Query(
        default=False,
        description="既に candidate/committed の standardization 注釈があっても再評価する。",
    ),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """1つの共通部品（shared_part）について標準化判定（三角測量）の評価を開始する。"""
    try:
        ref = refs.resolve(ELEMENT_SHARED_PART, shared_part_id)
    except ElementResolutionError as exc:
        raise _http_from_resolution_error(exc) from exc

    if not force and standardization_worker.has_pending_or_committed_assessment(
        ref.element_id, ref.domain_key or ""
    ):
        return {
            "queued": False,
            "note": "既に標準化判定の候補または確定があるため、評価をスキップしました"
            "（force で再評価できます）。",
        }

    standardization_worker.schedule_assess_shared_part(ref.element_id, force=force)
    record_review_event(
        AUDIT_ENTITY_DELIBERATION,
        ref.element_id,
        "",
        "standardization_assess_requested",
        current_user.get("id"),
        {"action": "standardization.assess_requested", "scope": "shared_part"},
    )
    return {"queued": True, "note": "標準化判定の評価をバックグラウンドで開始しました。"}


@router.post("/domains/{domain_key}/standardization/assess")
def assess_domain_standardization(
    domain_key: str,
    force: bool = Query(
        default=False,
        description="既に candidate/committed の standardization 注釈があるエントリも再評価する。",
    ),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """domain 内の active な共通部品すべてについて標準化判定の評価を開始する。

    件数の生数字は返さない（W8）——対象がいくつあるかは
    ``GET /elements/shared_part/{id}/annotations`` を個別に確認する。
    """
    standardization_worker.schedule_assess_domain(domain_key, force=force)
    record_review_event(
        AUDIT_ENTITY_DELIBERATION,
        domain_key,
        "",
        "standardization_assess_requested",
        current_user.get("id"),
        {"action": "standardization.assess_requested", "scope": "domain"},
    )
    return {
        "queued": True,
        "note": "この分野の標準化判定の評価をバックグラウンドで開始しました"
        "（既に候補・確定があるエントリはスキップされます）。",
    }


# ---------------------------------------------------------------------------
# 要素インベントリ（`docs/features/element_inventory_design.md` §5）
# ---------------------------------------------------------------------------
#
# 教材（document）単位で theory_component / theory_claim / equation / figure の
# 全検出要素を統一カード一覧で返す、教材管理から開く俯瞰・探索用の第5導線（§1/§2）。
# フィルタは全面クライアントサイド（§6）なのでクエリパラメータは無い。
# 全要素が同一 document に属するため per-element ゲートは不要で、
# `services.resolve_document_access` による document 単位の正規化 + 閲覧判定を1回だけ
# 行う（§5/I2）。不在・非閲覧は 404（既存 `_ensure_document_viewable` と同じ fail-closed
# の挙動に合わせる — 403 は使わない）。組み立て自体は `core.deliberation.inventory.build()`
# に一任し（非LLM・DB 書き込みゼロ・I1）、本ルータは権限ゲートと正規化済み document_id の
# 受け渡しだけを行う。


@router.get("/documents/{document_id}/elements")
def get_document_element_inventory(
    document_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """document 1件分の検出要素インベントリを返す（設計書 §5）。

    ``document_id`` は ``documents.id``(UUID) と ``source_path``(material_id) の
    どちらでも受け付ける（原稿スタジオはコースの sources の material_id をそのまま渡す）。
    ``resolve_document_access`` で正規化した ``access.document_id`` を
    ``inventory.build()`` に渡す（正規化前の値のまま渡すと各テーブルの document_id
    照合が空振りする）。
    """
    access = resolve_document_access(current_user.get("id"), document_id)
    if not access.found or not access.can_view:
        raise HTTPException(status_code=404, detail="Document not found")
    return inventory.build(access.document_id)


# ---------------------------------------------------------------------------
# 音声対話（グラフレビュー画面のハンズフリー入出力）
# ---------------------------------------------------------------------------
#
# グラフ対話レビュー（`docs/features/graph_dialogue_review_design.md`）のチャットを
# 音声で進めるための入出力2本。学習側の `/api/learning/voice/{transcribe,speak}`
# （`routes/learning.py`）と同型だが、教員専用（`_require_teacher`・fail-closed）で
# コスト上限を持つ点が異なる。
#
# 音声は**チャットの入出力手段**であって判断の経路ではない（GR1）— ここから承認・
# 却下 API を呼ぶ経路は作らない。文字起こし結果は既存の graph-sessions / sessions の
# messages 経路にフロントが渡すだけで、本エンドポイントは DB を変更しない。
#
# 共通規約（`docs/features/assistant_common_infra_design.md`）に従い、同期・単発の
# AI 呼び出しにも CostGate(day-only) を置く（STT/TTS 共通の日次カウンタ。正本は
# `core.deliberation.dialogue.check_and_count_voice_call`）。上限到達は 429 +
# 数値を含まない日本語事実文。

# アップロード音声の上限（無音区切りの1発話分。正本は `api/voice_io.py`）
_VOICE_MAX_AUDIO_BYTES = voice_io.VOICE_MAX_AUDIO_BYTES

_VOICE_LIMIT_DETAIL = "本日の音声対話の利用上限に達しました。しばらくしてから再度お試しください。"


class DeliberationVoiceSpeakRequest(BaseModel):
    text: str


@router.post("/voice/transcribe")
async def deliberation_voice_transcribe_route(
    audio: UploadFile = File(...),
    language: str = "ja",
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """音声（1発話分）を文字起こしする（管理画面の音声対話用）。

    フロントの無音検知が区切った短い音声チャンクを受ける。本体は `api/voice_io.py`
    （空 400 / 大きすぎ 413 / 上限 429 / 未対応 503 / 失敗 500）。
    """
    data = await audio.read()
    user_id = current_user.get("id")
    text = voice_io.transcribe_voice(
        data,
        audio.filename,
        language=language,
        user_id=user_id,
        feature="deliberation:voice_stt",
        consume=lambda: dialogue.check_and_count_voice_call(user_id),
        limit_detail=_VOICE_LIMIT_DETAIL,
        transcribe_fn=transcribe_audio,
        max_bytes=_VOICE_MAX_AUDIO_BYTES,
    )
    return {"text": text}


@router.post("/voice/speak")
def deliberation_voice_speak_route(
    body: DeliberationVoiceSpeakRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """応答テキストを TTS で MP3(base64) に変換する（読み上げ用）。

    読み上げ前に LaTeX・markdown 記号・出典マーカーを除去する
    （`core.tts.strip_text_for_speech`。本体は `api/voice_io.py`）。
    除去後に読み上げる文が残らなければ 400。
    """
    user_id = current_user.get("id")
    return voice_io.speak_voice(
        body.text,
        user_id=user_id,
        feature="deliberation:voice_tts",
        consume=lambda: dialogue.check_and_count_voice_call(user_id),
        limit_detail=_VOICE_LIMIT_DETAIL,
        tts_fn=generate_tts_audio,
    )
