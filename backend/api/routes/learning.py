"""Episteme Graph — 学習エンドポイント (/api/learning)。"""

from __future__ import annotations

import dataclasses
import base64
import json
import logging
import re
import threading
import uuid
from contextlib import nullcontext
from dataclasses import asdict
from functools import lru_cache
from typing import Callable

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import text as sa_text

from core import account_display as _account_display  # IK-1007: 人に見せる名前の正本
from core.display_projection import contains_internal_id
from display_route import LearnerDisplayRoute, project_learner_model  # DP1: 学習者向けルートは表示投影を必ず通る
from dependencies import _get_current_user
from quota import consume_daily_quota
from schemas import (
    ChunkContent,
    CourseCreateRequest,
    CourseUpdateRequest,
    LearningChatHistoryResponse,
    LearningChatRequest,
    LearningChatResponse,
    LearningCheckObservation,
    LearningCheckQuestionRequest,
    LearningCheckQuestionResponse,
    LearningCheckSelfCheckRequest,
    LearningCheckSelfCheckResponse,
    LearningCourseDetail,
    LearningCourseLayeredResponse,
    LearningCourseCreateOut,
    LearningCourseOut,
    LearningEnrollOut,
    LearningProgress,
    PersonalLayer,
    TopicMaterialResponse,
)
from services import (
    RUN_IN_HEADING_RE,
    run_in_heading,
    calculate_progress,
    check_prerequisites,
    get_prerequisite_gate_presented,
    record_prerequisite_gate_presented,
    _is_explicit_prerequisite_acknowledgement,
    confirm_anchor_trace,
    confirm_tension_trace,
    connect_tension_trace,
    detect_and_record_misconception,
    dismiss_anchor_trace,
    dismiss_tension_trace,
    get_accessible_course_data,
    get_anchor_digest,
    get_tension_digest,
    resolve_course_source_titles,
    with_course_source_document_ids,
    course_deletion_notice,
    enroll_user_in_course,
    get_course_chunks_ordered,
    get_course_completion,
    list_learner_touched_topic_ids,
    get_course_data,
    course_open_for_enrollment,
    resolve_course_entry,
    get_course_live_llm_models,
    get_editable_course_data,
    get_viewable_course_data,
    get_chunk_passage,
    get_chunk_claim_refs,
    get_graph_element_context,
    get_interest_traces,
    get_personal_layer,
    get_trace_map_exclusion_flags,
    get_user_group_ids,
    log_unanswered_query,
    load_stored_chat_history,
    learner_focus_document,
    CITATION_MAP_KEY as _SERVICES_CITATION_MAP_KEY,
    topic_source_document_ids,
    overlay_topic_equation_reconstruction,
    persist_chat_history,
    truncate_chat_and_supersede,
    recent_duplicate_ui_anchor_event as _recent_duplicate_ui_anchor_event_shared,
    record_internalization,
    record_interest_trace,
    record_learner_articulated_tension,
    record_review_event,
    record_topic_check_pass,
    review_personal_misconception,
    MISCONCEPTION_DECISIONS,
    resolve_document_access,
    resolve_interest_trace,
    save_course_data,
    set_trace_map_exclusion,
    delete_course_data,
    list_course_source_document_ids,
    list_visible_document_ids,
    get_chunks_for_prompt,
    paper_original_formula_latex,
    paper_version_siblings,
    search_chunks_with_metadata,
    split_question_parts,
    user_can_access_group,
    user_can_view_course,
)
from pydantic import BaseModel
from core.course_data import (
    course_cartridge_id,
    course_content_is_preparing,
    course_content_state,
    course_focus,
    course_llm_models,
    course_source_material_ids,
    course_title as _course_title,
    course_titles_with_raw_tex,
    course_topics,
    find_course_topic,
    is_symbol_concept_name,
    iter_all_topics,
    learner_topic_units_projection,
    topic_key_concepts,
    topic_material_chunk_ids,
    topic_unit_keys,
)
from core.formula_facts import (
    RECONSTRUCTED_FORMULA_INSTRUCTION,
    OFFSCREEN_FORMULA_FACT_INSTRUCTION,
    offscreen_formula_fact_block,
    formula_fact_line,
    has_reconstructed_fact,
)
from core.teaching_figures import store as teaching_figures_store
from core import decision_context
from core import document_refs as _document_refs
from core.course_prerequisites import resolve_prerequisite_topic_ids
from core.course_units import (
    candidate_keys,
    list_unit_candidates,
    resolve_unit_refs,
)
from core.schema import AUDIT_ENTITY_COURSE_TOPIC
from core.cartridges import load_cartridge
from core.config import get_settings
from core.lecture import (
    annotate_reconstructed_formulas,
    build_topic_slides,
    find_figure_embed_ids,
    resolve_figure_embeds,
    topic_material_delivery_segments,
)
from core import check_review
from core import element_explanations
from core import explanation_governance as _explanation_governance
from core import llm_policy
from core import label_vocab
from core.llm import (
    generate_text,
    generate_text_stream,
    get_llm_params,
    transcribe_audio,
)
from core.storage import get_storage_client
from core.llm_usage.context import usage_context
from core.llm_worker.client import resolve_model
from core.llm_worker.cost_gate import CostGate
from core.llm_worker.history import window_history
from core.llm_worker.single_shot import json_call
from core.text_hygiene import (
    CARRIED_CITATION_REFERENT,
    CARRIED_CITATION_REFERENT_AFTER_GENITIVE,
    CITATION_MARKER_RE,
    UNTRUSTED_SOURCE_NOTICE,
    remove_citation_markers,
    sanitize_source_text_for_prompt,
    scrub_internal_placeholders,
    strip_control_sequences,
)
from core.tts import generate_tts_audio, strip_text_for_speech
from core.learning_experience import (
    TIER_APPROVED,
    TIER_OUT_OF_SOURCE,
    TIER_SOURCE,
    aggregate_overall_tier,
    build_position_anchor,
    out_of_source_guard_instruction,
    out_of_source_notice,
    tier_floor,
)
from core.learning_stance.heuristic import prejudge as prejudge_stance_route
from core.learning_stance.schema import build_stance_dto, resolve_stance
# 画面文脈アダプター Phase 4（assistant_screen_adapter_design.md §11）: 画面が渡した
# 参照を正規化し、route が組んだ権限ゲート済み sources から事実文ブロックを描く。
# 解決器は core 側（決定論・非LLM・読み取り専用）。
from core.assistant_context import (
    BLOCK_HEADER_LEARNING,
    BLOCK_HEADER_RETRIEVED,
    MAX_BLOCK_CHARS_LEARNING,
    SCREEN_LEARNING,
    normalize_screen_context,
    registered_kinds,
    render_block,
    render_selection_block,
    resolve as resolve_screen_context,
    selection_formula_lines,
)
from core.assistant_context.resolvers.learning import resolve_selected_atlas_node
from core.assistant_context.schema import (
    LEARNING_ELEMENT_TYPES,
    LEARNING_VERIFICATION_OUTPUT_CONSTRAINT,
    MAX_LEARNING_RETRIEVED_CLAIMS_PER_SOURCE,
    selected_simulation_run_id,
    selected_method_card_key,
)
# 画面文脈 4-e（assistant_screen_adapter_design.md §11.17）: 学習者が開いている自分の
# 検証シミュレーションの実行記録。読みは store の 1 関数だけ・本人所有の判定も store。
from core.simulation_bridge import store as simulation_store
from core.simulation_bridge.schema import (
    FACT_NOT_VERIFICATION as SIMULATION_FACT_NOT_VERIFICATION,
    LEARNING_SIMULATION_OUTPUT_CONSTRAINT,
    mentions_simulation_result,
)
from core.learning_support_agent import (
    LearningSupportAgent,
    LearningSupportResult,
    extract_inline_actions,
)
from core.personas import course_persona_settings, persona_prompt
from core.postgres import get_session as _pg_session
from core.component_context import (
    build_component_context,
    component_matches_multiple_documents,
    resolve_course_component_id,
)
# 知識の転用層 P4-2: 理論操作グラフの読み出しは W層の既存関数を再利用する
# （main 層ノードの review_status 合成も含め、二重実装しない）。
from core.deliberation.graph_dialogue import load_latest_graph
from core.element_context import (
    SUPPORTED_ELEMENT_TYPES as CONTEXT_ELEMENT_TYPES,
    build_element_context,
)
# 概念レジストリ P3-5（concept_registry_design.md §7）: 記号の「直前の定義」。
# 読み取り専用・LLM 0 回・コース sources へ SQL 内でスコープ強制する。
from core.symbol_lookup import lookup_symbol_definition
from core.reading_paths import notes as rp_notes
from core.retrieval_adoption import select_adopted_chunks
from core.focus_document import (
    FocusDocument,
    prefer_focus,
    with_screen_place_documents,
    resolve_focus_document,
    scope_chunks_to_focus,
    with_paper_versions,
)
from core.discuss.opening import build_opening as build_discussion_opening
from core.discuss.opening import document_thesis_fact_lines
from core.discuss.mirroring import MIRROR_MOVED_NOTE, MIRROR_MOVED_NOTE_EN, extract_mirror
from core.citation_check import check_citations
from core.dialogue_shape import (
    assemble as assemble_response_shape,
    is_stuck_reply,
    mirror_core,
    previous_correction_fact,
    render_answer_text,
    shape_dto,
    strip_preamble,
    verbatim_shape_dto,
)
# コーパス回遊 Phase B（docs/features/corpus_roaming_design.md §5.1）: コース無し論文議論の
# 会話コンテキスト・センチネル。**"_doc:" の組み立て・判定はこの正本関数以外に書かない**。
from core.discuss.context import document_context_id, parse_document_context
from core.discuss import observation as discuss_observation
from core.cycle.derive import build_intention_dto
from core.cycle.queries import fetch_active_carryover, fetch_intentions
from core.course_content_builder import (
    strip_generated_reference_appendix,
    build_course_content_background,
    build_topic_evidence_items,
    topic_with_claim_origins,
    normalize_evidence_id,
    material_text_for_prompt,
)
from core.text_excerpt import excerpt
from core.atlas_path import build_learning_path_card
from core.tension.prefilter import judge_tension_hint
from core.tension.worker import maybe_schedule_tension_mining
from core.structure_anchor.schema import (
    ANCHOR_TYPE_LABELS,
    ANCHOR_TYPES,
    ATTRIBUTION_LEARNER_SELECTED,
    DOUBT_TYPE_LABELS,
    anchor_type_for_element,
    build_anchor_payload,
)
from core.structure_anchor.selection_segment import resolve_selection_segment
from core.structure_anchor.worker import (
    check_and_count_confirm_prompt,
    maybe_schedule_anchor_mining,
)
# Phase 4 図のコース流通 (§7.1/§7.2/§7.3): コースソース → document_id 解決と figure_id →
# {caption, image_url} 供給は routes/lecture.py に実装済みの private helper を再利用する
# （_ensure_document_viewable 等、private helper のクロスルーター再利用は既存の踏襲パターン）。
# Phase 2 §5.3: 図デスクリプタへの承認済み説明充填（_attach_figure_explanations）と
# material_id → document_id 解決（_resolve_course_document_ids）も同じ理由で再利用する。
from routes.lecture import (
    _attach_figure_explanations,
    _course_document_ids,
    _load_course_figures_by_id,
    _resolve_course_document_ids,
)
# 教材図スタジオ（teaching_figure_studio_design.md §7.2）: 学習者向け・教員向けの図配信が
# 同じ SVG セキュリティヘッダ（nosniff + CSP sandbox）を通るよう、Response 組み立ての
# 正本を共有する（定義を二重化しない・FG3）。
# 画面文脈アダプター Phase 4（§11.3「生テーブルを引かない」）: 台帳・配置の**学習者向け
# 射影**は各エンドポイントと同じ関数を通す（遮断を2箇所に書かない）。private helper の
# クロスルーター再利用は routes.lecture / routes.teaching_figures と同じ既存パターン。
from routes.doubt import (
    learner_ledger_line,
    learner_recorded_ledger_line_in_documents,
    learner_unrecorded_ledger_line,
)
from routes.landscape import learner_landscape_for_documents
# agent 側 ID（DB 行を持たない集約ノード等）を台帳の照会に流さないための事前判定。
# 正本は routes/theory_components.py（定義を二重化しない）。
from routes.theory_components import _is_db_uuid
from routes.teaching_figures import (
    STATUS_ADOPTED as TEACHING_FIGURE_STATUS_ADOPTED,
    figure_image_response,
)

# 学生 HELP ルート（設計 docs/features/manual_help_kb_design.md §1-3）: docs/manual の
# 非ベクトル索引検索。core.help_kb は並行実装中のため、モジュール不在でも学習チャットが
# 壊れないよう import 自体をガードする（呼び出し側でも None チェック + try/except で二重に守る）。
try:
    from core.help_kb import search_manual as _search_manual
except Exception:  # pragma: no cover - 並行実装中のモジュール不在に対する防御
    _search_manual = None  # type: ignore[assignment]

# ベクトル補助層（Phase 3 ①、設計 §5 Phase 3 ①）: 非ベクトル検索
# （``_search_manual``）が documented ヒットを返さなかったときのみ試す縮退経路。
# 既定経路（documented ヒット時）のコスト・レイテンシには一切影響しない。
try:
    from core.help_kb.vector import vector_search_manual as _vector_search_manual
except Exception:  # pragma: no cover - 並行実装中のモジュール不在に対する防御
    _vector_search_manual = None  # type: ignore[assignment]

# インスペクト・モード（設計 docs/features/learning_ui_inspect_hover_design.md §5.2/§9）:
# UI 論理アンカー表。並行実装中のモジュール不在でも学習チャットが壊れないよう防御する。
try:
    from core.help_kb.ui_anchors import (
        KNOWN_UI_ANCHOR_IDS as _KNOWN_UI_ANCHOR_IDS,
        resolve_ui_anchor as _resolve_ui_anchor,
        resolve_ui_anchors as _resolve_ui_anchors,
        split_manual_ref as _split_manual_ref,
    )
except Exception:  # pragma: no cover - 並行実装中のモジュール不在に対する防御
    _KNOWN_UI_ANCHOR_IDS = frozenset()  # type: ignore[assignment]
    _resolve_ui_anchor = None  # type: ignore[assignment]
    _resolve_ui_anchors = None  # type: ignore[assignment]
    _split_manual_ref = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/learning", tags=["Learning"], route_class=LearnerDisplayRoute)

# discuss モード（「論文と話す」, discuss モード設計書 §6.2 Phase 1）: topic_id の予約キー。
# find_course_topic はこの id を持つトピックを持たないため None を返し、既存の
# topic_info=None 経路（存在しないトピックの第一級扱い）にそのまま乗る。表示・プロンプト・
# 痕跡 context_label 用のラベル変換は topic_title 決定の1箇所でのみ行う。
DISCUSSION_TOPIC_ID = "_discussion"
DISCUSSION_TOPIC_LABEL = "論文との議論"
# コーパス回遊 Phase B（docs/features/corpus_roaming_design.md §5.4）: コースを経由しない
# document 直付けの議論は、表示・プロンプト・痕跡 context_label すべてで「コース外」だと
# 正直に名乗る（コース経路のラベルと取り違えさせない）。
DOCUMENT_DISCUSSION_TOPIC_LABEL = "論文との議論（コース外）"

# discuss 開幕画面の「このコースで議論したいこと」（Phase 0b）の入力上限。
# 開幕画面の先頭に地の文として出す短い提示なので、長文（教材本文の代替）にはさせない。
_MAX_COURSE_FOCUS_CHARS = 600

# ---------------------------------------------------------------------------
# チャット型 AI 支援の共通基盤整理 §1: 学習チャット本体のコスト上限
# （正本: docs/features/assistant_common_infra_design.md）。
# CostGate は core/llm_worker/cost_gate.py の day-only 構成に委譲する（プロセス内
# カウンタ・キーは (today, user_id)）。1 リクエスト = LLM を伴うリクエスト1回
# （intent 分類〜本体まで含めて1）とし、多重カウントはリクエストスコープの状態
# （_consume_learning_chat_quota の呼び出し側で保持する dict）で防止する。
# ---------------------------------------------------------------------------
_learning_chat_cost_gate = CostGate()

#: LLM 失敗時の degraded 固定文（設計書 I3「会話は死なせない」）。チャット本体と
#: グラフ要素説明の2経路が同じ文を返す（経路ごとに言い換えない）。
_CHAT_DEGRADED_MESSAGE = "AI 応答を生成できませんでした。しばらくしてからもう一度お試しください。"


def _source_location_meta(result: dict) -> str:
    """出典1件の ``meta``（論文の中の箇所の手がかり）。IK-0381。

    ``search_chunks_with_metadata`` が chunk 行から作った ``location_hint``（節の見出し +
    区画の冒頭）を優先し、無いとき（旧データ・テストのスタブ）だけファイル名に縮退する。
    learning_chat と前提説明の2つの組み立て箇所で同じ値にするための1関数。
    """
    return str(result.get("location_hint") or result.get("source_file") or "")


def _consume_learning_chat_quota(user_id: str, quota_state: dict) -> None:
    """そのリクエストで最初に LLM を呼ぶ直前に1回だけコスト上限を消費するヘルパー。

    ``quota_state`` はリクエストスコープの mutable dict（``{"consumed": False}``）。
    同一リクエスト内で複数回 LLM を呼んでも消費は1回のみ（学習チャットは intent 分類〜
    本体まで含めて1、設計書 §1）。LLM を1度も呼ばないパス（承認済み説明があるグラフ
    要素タップ等）からはそもそも呼ばれないため消費されない。超過時は 429（事実文のみ・
    数値非表示, I2）。
    """
    settings = get_settings()
    consume_daily_quota(
        _learning_chat_cost_gate,
        user_id=user_id,
        limit=int(getattr(settings, "learning_chat_max_calls_per_day", 300) or 0),
        message="本日のAI呼び出し回数の上限に達しました。明日以降に再度お試しください。",
        quota_state=quota_state,
    )


# ---------------------------------------------------------------------------
# Course CRUD
# ---------------------------------------------------------------------------


def _validate_visibility(visibility: str, group_id: str | None, user_id: str) -> None:
    """visibility の値と group_id の整合性を検証する。"""
    if visibility not in ("public", "group", "private"):
        raise HTTPException(status_code=400, detail=f"Invalid visibility: {visibility}")
    if visibility == "group":
        if not group_id:
            raise HTTPException(status_code=400, detail="visibility='group' requires group_id")
        if not user_can_access_group(user_id, group_id):
            raise HTTPException(
                status_code=403,
                detail="指定されたグループに参加していません",
            )


# ---------------------------------------------------------------------------
# 学ぶ単位の一級化 Phase 2（learning_units_design.md §6.2 / §6.4 / §7）:
# コース登録 = 「提示された unit 候補のうち topic に束ねたもの」の一括確定。
# ---------------------------------------------------------------------------

#: 登録後に unit の束ねを直す経路（原稿スタジオのトピック保存）。decision_context の reopen。
_COURSE_TOPIC_REOPEN_PATH = "PUT /api/admin/courses/{course_id}/lecture-studio/course-topics/{topic_id}"


def _ordered_source_document_ids(
    session, material_ids: list[str], *, user_id: str
) -> list[str]:
    """sources の material_id 順に document.id（テキスト）を返す。

    handle（U1..Un）は document 順に依存するため、コースビルダーの
    ``_build_material_context`` と同じ **material_ids の順**で並べる（設計書 §6.2）。
    解決できない material は落とす（推測しない）。

    **可視性ゲートは必須**（P2-R5・fail-closed）: ``user_id`` にとって見えない
    document は、たとえ sources に material_id が書かれていても候補表に出さない。
    ``user_id`` が空、または可視集合が空なら **SQL を発行せず空**を返す
    （``search_chunks_with_metadata`` の ``allowed_document_ids`` と同じ姿勢）。
    """
    ordered = [str(m).strip() for m in (material_ids or []) if str(m or "").strip()]
    if not ordered or not str(user_id or "").strip():
        return []
    visible = set(list_visible_document_ids(user_id) or [])
    if not visible:
        return []
    # どの document 行か（両形: documents.id / source_path）の解決は core.document_refs だけ（IK-0595）。
    resolved = _document_refs.resolve_document_refs(session, ordered)
    by_ref = {
        ref: str(row.get("document_id") or "")
        for ref, row in resolved.items()
        if row and row.get("document_id") and str(row.get("document_id")) in visible
    }
    return list(dict.fromkeys(by_ref[m] for m in ordered if m in by_ref))


def _preserve_topic_units(incoming_topics: list[dict], existing_topics: object) -> list[dict]:
    """``PUT /courses/{id}`` の topics 反映で ``units`` の参照キーを失わせない（P2-R4）。

    学習者・教員向け GET は ``units`` を ``kind`` / ``label`` だけへ射影する
    （``learner_topic_units_projection``）ので、GET した下書きをそのまま PUT すると
    参照キーの無い units で上書きされ、freeze が何も束ねられなくなる。

    規則（topic id キーの温存）:

    - incoming の units が**参照キーを持っていれば**（``topic_unit_keys`` が非空）
      incoming を優先する（明示的な束ね直しはそのまま通す）。
    - そうでなければ、同じ topic id の既存 units を**そのまま温存**する。
    - 既存に対応が無ければ incoming のまま（新規トピック）。

    参照キーの綴りは ``core.course_data`` の述語だけで扱う（KO10: 学習者向け経路の
    ソースに内部列名を書かない）。入力は mutate しない。
    """
    existing_units: dict[str, list] = {}
    if isinstance(existing_topics, list):
        for topic in existing_topics:
            if not isinstance(topic, dict):
                continue
            topic_id = str(topic.get("id") or "").strip()
            units = topic.get("units")
            if topic_id and isinstance(units, list) and units:
                existing_units[topic_id] = units

    out: list[dict] = []
    for topic in incoming_topics:
        if not isinstance(topic, dict):
            out.append(topic)
            continue
        topic_id = str(topic.get("id") or "").strip()
        has_keys = bool(topic_unit_keys(topic))
        if has_keys or topic_id not in existing_units:
            out.append(topic)
            continue
        merged = dict(topic)
        merged["units"] = existing_units[topic_id]
        out.append(merged)
    return out


def _bind_topic_units(session, data: dict, *, user_id: str) -> tuple[list[dict], dict]:
    """``topics[].units``（handle の配列）を候補表で解決し、決定文脈の材料を返す。

    戻り値の第2要素は ``{"presented": [参照キー...], "applied": [参照キー...],
    "unresolved": bool}``。候補に無い handle は捨てる（LU3）。候補がゼロ（解析済みの
    unit が無い）なら units は空のまま・presented も空で、呼び出し側は記帳しない（LU7 / DC3）。
    """
    topics = [dict(t) for t in (data.get("topics") or []) if isinstance(t, dict)]
    document_ids = _ordered_source_document_ids(
        session, course_source_material_ids(data), user_id=user_id
    )
    candidates = list_unit_candidates(session, document_ids) if document_ids else []
    applied: list[str] = []
    unresolved = False
    outside_sources = False
    for topic in topics:
        raw = topic.get("units")
        requested = [u for u in raw if isinstance(u, (str, dict))] if isinstance(raw, list) else []
        # IK-0371: 草案が参照キー付き（{handle, 参照キー}）なら参照キーで引く — handle は
        # 草案を出したターンの候補表の位置で、登録時の sources の候補表では別の単位を
        # 指し得る。参照キーが登録時の候補表に無い単位（その論文が sources から外れた等）は
        # 捨て、その事実を記帳する（別の単位を黙って付けない）。
        if candidates:
            resolved, stats = resolve_unit_refs(candidates, requested)
        else:
            resolved, stats = [], {"key_missing": any(isinstance(u, dict) for u in requested)}
        if len(resolved) < len(requested):
            unresolved = True
        if stats.get("key_missing"):
            outside_sources = True
        topic["units"] = resolved
        applied.extend(topic_unit_keys(topic))
    info = {
        "presented": candidate_keys(candidates),
        "applied": list(dict.fromkeys(k for k in applied if k)),
        "unresolved": unresolved,
        "outside_sources": outside_sources,
    }
    return topics, info


def _record_course_registration(course_id: str, user_id: str, info: dict) -> None:
    """コース登録を一括確定として記帳する（設計書 §7・O-3(a)）。

    候補が提示されていないときは呼ばない（代替の無い確定は記帳できない = DC3）。
    新 entity_type は作らず ``AUDIT_ENTITY_COURSE_TOPIC`` に course 単位で 1 行。best-effort。
    """
    try:
        ctx = decision_context.build_decision_context(
            basis=decision_context.BASIS_COURSE_REGISTER_UNITS,
            presented_ids=info.get("presented") or [],
            applied_ids=info.get("applied") or [],
            # コースビルダーでは下書きを編集してから登録でき、unit は topic から外せる。
            alternatives=(decision_context.ALT_EDIT, decision_context.ALT_DESELECT),
            reopen_path=_COURSE_TOPIC_REOPEN_PATH,
            # unit の確定状態は candidate 始まりで、登録後も候補のまま見直せる（LU2）。
            reopen_statuses=("candidate",),
            # 候補区画に根拠（逐語）が出ていたかはサーバから検証できない（DC4）。
            evidence_shown=None,
        )
        metadata = decision_context.attach_decision_context(
            {
                "action": "course_register",
                "object_type": "course",
                "course_id": course_id,
                # 選ばれた handle のうち候補に無かったものを捨てた事実（件数は載せない・LU5）。
                "unit_handles_unresolved": bool(info.get("unresolved")),
                # IK-0371: 草案のターンの候補表で選ばれた単位のうち、登録時の sources の
                # 候補表に無かったもの（論文が外された等）を捨てた事実（件数なし・LU5）。
                "unit_refs_outside_sources": bool(info.get("outside_sources")),
            },
            ctx,
        )
        record_review_event(
            AUDIT_ENTITY_COURSE_TOPIC, course_id, "draft", "registered", user_id, metadata,
        )
    except Exception:  # noqa: BLE001 — 記帳の失敗で登録を止めない
        logger.warning("course registration decision_context not recorded: course=%s", course_id, exc_info=True)


def _project_topics_for_learner(data: dict) -> dict:
    """学習者向け DTO 用に ``topics[].units`` を ``kind`` / ``label`` だけへ射影したコピーを返す
    （設計書 §6.1 / KO10: 参照キー・unit_id・source を学習者に出さない）。保存データは変更しない。"""
    if not isinstance(data, dict):
        return data
    out = dict(data)

    def _project(topic):
        if not isinstance(topic, dict) or "units" not in topic:
            return topic
        projected = dict(topic)
        projected["units"] = learner_topic_units_projection(topic)
        return projected

    def _with_status_label(topic):
        # 第 23 周（st-02・st-06）: locked を説明なしに出さない（推奨順であって禁止では
        # ない）。表示語の正本は label_vocab.TOPIC_STATUS_LABELS。
        if not isinstance(topic, dict):
            return topic
        status = str(topic.get("status") or "locked")
        return {**topic, "status_label": label_vocab.TOPIC_STATUS_LABELS.get(status, "")}

    if isinstance(out.get("topics"), list):
        out["topics"] = [_with_status_label(_project(t)) for t in out["topics"]]
    # IK-0384: ``course_content_status`` はコース生成の内部記録（件数・document_id・
    # draft_errors・uncovered_sections(_dropped) など）を任意キーで積む free-form dict で、
    # 学習者に出すものではない（KO10 / 数値非表示）。学習画面が読めるのは状態の語だけ
    # （``course_content_state`` = ``status`` の trim 済み文字列）。教員向けの経路
    # （原稿スタジオの course-structure・PUT の応答）は射影しない。
    if "course_content_status" in out:
        _state = course_content_state(data)
        out["course_content_status"] = {"status": _state} if _state else {}
    if isinstance(out.get("chapters"), list):
        chapters = []
        for ch in out["chapters"]:
            if isinstance(ch, dict) and isinstance(ch.get("topics"), list):
                ch = dict(ch)
                ch["topics"] = [_project(t) for t in ch["topics"]]
            chapters.append(ch)
        out["chapters"] = chapters
    return out


def _split_symbol_concepts(concepts: list) -> tuple[list, list[str]]:
    """概念マップから記号を除き ``(残した概念, 除いた名前)`` を返す（案 E）。

    正本: ``docs/features/claim_concept_grounding_design.md`` §8 / CG6「記号は概念に
    しない」。判定は A層 P0-3 に委譲する共通述語 ``course_data.is_symbol_concept_name``
    のみで行い、ここで第2の正規表現・分野語のリストを持たない。

    - ``name`` が記号なら、その概念（と配下の ``children``）を概念マップから外す。
    - ``name`` は概念でも ``children[]`` に記号が混じっていれば、その子だけを外して
      概念自体は残す（除去の粒度を概念単位に丸めない）。
    - 除いた名前は捨てずに出現順・重複除去で返す（CG5「情報を落とさない」）。呼び出し側が
      ``data.excluded_symbol_concepts`` に残す。**学習者には出さない**。

    入力は mutate せず、新しい list / dict を返す。
    """
    kept: list = []
    excluded: list[str] = []

    def _exclude(name: object) -> None:
        token = str(name or "").strip()
        if token and token not in excluded:
            excluded.append(token)

    for concept in concepts or []:
        if not isinstance(concept, dict):
            # 想定外の形（文字列など）は判定だけ掛けて素通しする（情報を落とさない）。
            if is_symbol_concept_name(concept):
                _exclude(concept)
            else:
                kept.append(concept)
            continue
        if is_symbol_concept_name(concept.get("name")):
            _exclude(concept.get("name"))
            for child in concept.get("children") or []:
                _exclude(child)
            continue
        children = concept.get("children")
        if isinstance(children, list):
            kept_children = []
            for child in children:
                if is_symbol_concept_name(child):
                    _exclude(child)
                else:
                    kept_children.append(child)
            if len(kept_children) != len(children):
                concept = dict(concept)
                concept["children"] = kept_children
        kept.append(concept)

    return kept, excluded


@router.post("/courses", response_model=LearningCourseCreateOut, status_code=201)
def create_course(
    body: CourseCreateRequest,
    current_user: dict = Depends(_get_current_user),
) -> LearningCourseCreateOut:
    """新しいコースを作成する。

    学ぶ単位の一級化 Phase 2: ①前提を同コース topic の ID 参照に（`resolve_prerequisite_topic_ids`、
    正規化題名の完全一致のみ）②`topics[].units` の handle を候補表で解決（候補に無い handle は
    捨てる）③候補が提示されていたときだけ登録を一括確定として `decision_context` 付きで記帳する。
    いずれも非LLM・保存前の決定論処理で、失敗しても登録は止めない。

    主張の概念接地（案 E）: ④学習者の概念マップから記号を除き、除いた名前を
    ``data.excluded_symbol_concepts`` に残す（`claim_concept_grounding_design.md` §8）。
    """
    _validate_visibility(body.visibility, body.group_id, current_user["id"])
    course_id = str(uuid.uuid4())[:8]

    data = {
        "id": course_id,
        "title": body.title,
        "chapters": [ch.model_dump() for ch in body.chapters],
        "topics": [t.model_dump() for t in body.topics],
        "concepts": [c.model_dump() for c in body.concepts],
        "sources": [s.model_dump() for s in body.sources],
        "referenced_sections": [],
    }

    # 案 E（claim_concept_grounding_design.md §8 / CG6）: 学習者の概念マップに記号を
    # 出さない。除いた名前は捨てずに残す（CG5）。決定論・LLM 0 回。
    data["concepts"], excluded_symbol_names = _split_symbol_concepts(data["concepts"])
    if excluded_symbol_names:
        data["excluded_symbol_concepts"] = excluded_symbol_names

    # P2-4: 前提を ID 参照に（入力を mutate せず新しい list を返す）。
    try:
        data["topics"] = resolve_prerequisite_topic_ids(data["topics"])
    except Exception:  # noqa: BLE001 — 解決できなくても名前は残る（LU1）
        logger.warning("prerequisite topic_id resolution failed: course=%s", course_id, exc_info=True)

    # P2-3 / P2-5: unit handle の解決と一括確定の材料。
    units_info: dict | None = None
    session = _pg_session()
    try:
        data["topics"], units_info = _bind_topic_units(
            session, data, user_id=current_user["id"]
        )
    except Exception:  # noqa: BLE001 — 候補表が読めなくても登録は止めない（LU8）
        logger.warning("unit handle resolution failed: course=%s", course_id, exc_info=True)
        for topic in data["topics"]:
            if isinstance(topic, dict) and "units" in topic:
                # 解決できなかった handle は意味を持たないので保存しない（学習者へ内部 ID を出さない）
                topic["units"] = []
    finally:
        session.close()

    save_course_data(
        current_user["id"],
        course_id,
        data,
        is_template=body.is_template,
        visibility=body.visibility,
        group_id=body.group_id if body.visibility == "group" else None,
        description=body.description,
    )

    # 候補が提示されていたときだけ「一括確定」として記帳する（LU7 / DC3）。
    if units_info and units_info.get("presented"):
        _record_course_registration(course_id, current_user["id"], units_info)

    threading.Thread(
        target=build_course_content_background,
        args=(current_user["id"], course_id),
        daemon=True,
    ).start()

    logger.info("Created course '%s' (id=%s) for user=%s", body.title, course_id, current_user["id"])
    # IK-0951: 題名に生の TeX 記法が残るなら保存時に知らせる（保存は止めない）。
    raw_tex_titles = course_titles_with_raw_tex(data)
    return LearningCourseCreateOut(
        id=course_id,
        title=body.title,
        is_template=body.is_template,
        visibility=body.visibility,
        group_id=body.group_id if body.visibility == "group" else None,
        description=body.description,
        title_notice=label_vocab.COURSE_TITLE_RAW_TEX_NOTICE if raw_tex_titles else "",
        raw_tex_titles=raw_tex_titles,
    )


@router.get("/courses", response_model=list[LearningCourseOut])
def list_courses(
    current_user: dict = Depends(_get_current_user),
) -> list[LearningCourseOut]:
    """ユーザーが登録しているコース一覧を返す。

    Issue #133: 「1 つの不変なマスターコース」+「ユーザー個別の learning_states」
    モデルに変更。受講時にコースをクローンせず、learning_states にレコードを作る。

    以下を返す:
    - 自分が所有するコース（learning_courses.user_id = 自分）
    - 自分が受講済みのマスターコース（learning_states 経由）
    - visibility='public' かつ公開テンプレートで未受講のコース（受講可能）
    - 自分が参加するグループに共有されているマスターコースで未受講のもの（受講可能）
    """
    user_groups = get_user_group_ids(current_user["id"])

    session = _pg_session()
    try:
        own_records = session.execute(
            sa_text("""
                SELECT id, title,
                       COALESCE(is_template, false) AS is_template,
                       COALESCE(is_published, false) AS is_published,
                       COALESCE(visibility, 'private') AS visibility,
                       group_id,
                       COALESCE(description, '') AS description
                FROM learning_courses
                WHERE user_id = CAST(:user_id AS uuid)
            """),
            {"user_id": current_user["id"]},
        ).fetchall()

        # 受講中のマスターコース（learning_states 経由）
        enrolled_records = session.execute(
            sa_text("""
                SELECT lc.id, lc.title,
                       COALESCE(lc.is_template, false) AS is_template,
                       COALESCE(lc.is_published, false) AS is_published,
                       COALESCE(lc.visibility, 'private') AS visibility,
                       lc.group_id,
                       COALESCE(lc.description, '') AS description
                FROM learning_courses lc
                JOIN learning_states ls ON ls.course_id = lc.id
                WHERE ls.user_id = CAST(:user_id AS uuid)
                  AND lc.user_id != CAST(:user_id AS uuid)
            """),
            {"user_id": current_user["id"]},
        ).fetchall()

        # 公開テンプレート（未受講のみ）
        public_records = session.execute(
            sa_text("""
                SELECT lc.id, lc.title,
                       COALESCE(lc.visibility, 'private'),
                       lc.group_id,
                       COALESCE(lc.description, '')
                FROM learning_courses lc
                WHERE lc.is_published = true AND lc.is_template = true
                  AND COALESCE(lc.visibility, 'public') = 'public'
                  AND lc.user_id != CAST(:user_id AS uuid)
                  AND NOT EXISTS (
                      SELECT 1 FROM learning_states ls
                      WHERE ls.user_id = CAST(:user_id AS uuid)
                        AND ls.course_id = lc.id
                  )
            """),
            {"user_id": current_user["id"]},
        ).fetchall()

        # グループ共有コース（自分が参加するグループ、かつ未受講のみ）
        # - 旧: learning_courses.group_id + visibility='group' を参照
        # - 新: object_group_permissions 多対多マッピング (viewer/editor、object_type='course')
        if user_groups:
            # UUID リストを展開
            gph = ", ".join(f"CAST(:g_{i} AS uuid)" for i in range(len(user_groups)))
            params: dict = {"user_id": current_user["id"]}
            for i, gid in enumerate(user_groups):
                params[f"g_{i}"] = gid
            group_records = session.execute(
                sa_text(f"""
                    SELECT DISTINCT lc.id, lc.title,
                           COALESCE(lc.is_template, false) AS is_template,
                           COALESCE(lc.is_published, false) AS is_published,
                           COALESCE(lc.visibility, 'private'),
                           lc.group_id,
                           COALESCE(lc.description, '')
                    FROM learning_courses lc
                    LEFT JOIN object_group_permissions cgp
                        ON cgp.object_type = 'course' AND cgp.object_id = lc.id
                    WHERE lc.user_id != CAST(:user_id AS uuid)
                      AND (
                          (lc.visibility = 'group' AND lc.group_id IN ({gph}))
                          OR (cgp.group_id IN ({gph})
                              AND cgp.permission IN ('viewer', 'editor'))
                      )
                      AND NOT EXISTS (
                          SELECT 1 FROM learning_states ls
                          WHERE ls.user_id = CAST(:user_id AS uuid)
                            AND ls.course_id = lc.id
                      )
                """),
                params,
            ).fetchall()
        else:
            group_records = []
    finally:
        session.close()

    courses = [
        LearningCourseOut(
            id=r[0],
            title=r[1],
            is_template=bool(r[2]),
            is_published=bool(r[3]),
            is_enrollable=False,
            visibility=r[4] or "private",
            group_id=str(r[5]) if r[5] else None,
            description=r[6] or "",
        )
        for r in own_records
    ]
    # 受講中のマスターコースも「マイコース」として並べる（is_enrollable=False）。
    # IK-0945: 受付が止まった（非公開化された）受講中のコースには事実文を添える
    # （受講者は読み続けられる。判定は入場判定の正本 course_open_for_enrollment）。
    def _enrolled_notice(r) -> str:
        try:
            open_ = course_open_for_enrollment(
                current_user["id"], str(r[0]),
                visibility=r[4], group_id=r[5],
                is_published=bool(r[3]), is_template=bool(r[2]),
            )
        except Exception:  # noqa: BLE001 — 事実文が付かないだけ（一覧は止めない）
            logger.warning("enrollment openness check failed for %s", r[0], exc_info=True)
            return ""
        return "" if open_ else label_vocab.COURSE_ENROLLED_BUT_CLOSED_NOTICE

    courses.extend(
        LearningCourseOut(
            id=r[0],
            title=r[1],
            is_template=bool(r[2]),
            is_published=bool(r[3]),
            is_enrollable=False,
            visibility=r[4] or "private",
            group_id=str(r[5]) if r[5] else None,
            description=r[6] or "",
            enrollment_notice=_enrolled_notice(r),
        )
        for r in enrolled_records
    )
    courses.extend(
        LearningCourseOut(
            id=r[0],
            title=r[1],
            is_template=True,
            is_published=True,
            is_enrollable=True,
            visibility=r[2] or "public",
            group_id=str(r[3]) if r[3] else None,
            description=r[4] or "",
        )
        for r in public_records
    )
    courses.extend(
        LearningCourseOut(
            id=r[0],
            title=r[1],
            is_template=bool(r[2]),
            is_published=bool(r[3]),
            is_enrollable=True,
            visibility=r[4] or "group",
            group_id=str(r[5]) if r[5] else None,
            description=r[6] or "",
        )
        for r in group_records
    )

    # 同一マスターコースが own / enrolled / public / group 経由で複数ヒットする場合は
    # own > enrolled > public > group の優先順位で先勝ちで重複排除する。
    seen_ids: set[str] = set()
    unique_courses: list[LearningCourseOut] = []
    for c in courses:
        if c.id in seen_ids:
            continue
        seen_ids.add(c.id)
        unique_courses.append(c)
    return unique_courses


def _with_resolved_source_titles(data: dict) -> dict:
    """出典タブ「登録済み教材」向けに ``sources[].title`` を論文の題名へ差し替えた
    コピーを返す（保存データは変更しない）。

    差し替えるのは **title が空 or material_id と同一** の場合のみ（コース作成時に
    ファイル名相当がそのまま入ったケース）。教員が付けた題名は尊重して上書きしない。
    差し替えたときは元の値を ``subtitle`` に残す（P4: 情報を落とさない）。
    解決できなければ何もしない（fail-soft）。
    """
    if not isinstance(data, dict) or not data.get("sources"):
        return data
    data = with_course_source_document_ids(data)  # IK-0550: document は常に document_id（UUID）で渡す
    try:
        titles = resolve_course_source_titles(data)
    except Exception:  # noqa: BLE001 — fail-soft
        return data
    if not titles:
        return data

    changed = False
    sources: list[dict] = []
    for src in data.get("sources") or []:
        if not isinstance(src, dict):
            sources.append(src)
            continue
        material_id = str(src.get("material_id") or "").strip()
        resolved = titles.get(material_id, "")
        stored = str(src.get("title") or "").strip()
        # IK-0664（第 25 周 第 7 波）: 作成時の写しが arXiv 番号のままの行も仮の値と見なす
        # （題名を正本・無ければ番号のまま）。教員が付けた読める題名は上書きしない。
        stored_is_number = _document_refs.title_is_arxiv_number(stored)
        if resolved and resolved != stored and (
            (not stored or stored == material_id)
            or (stored_is_number and _document_refs.title_is_readable(resolved))
        ):
            new_src = dict(src)
            new_src["title"] = resolved
            if stored and not str(src.get("subtitle") or "").strip():
                new_src["subtitle"] = stored
            sources.append(new_src)
            changed = True
        else:
            sources.append(src)
    if not changed:
        return data
    out = dict(data)
    out["sources"] = sources
    return out


@router.get("/courses/{course_id}", response_model=LearningCourseLayeredResponse)
def get_course(
    course_id: str,
    current_user: dict = Depends(_get_current_user),
) -> LearningCourseLayeredResponse:
    """コースの詳細データをレイヤー分離形式で返す（Issue #145）。

    マスター教材（不変）と個人レイヤー（誤解・注釈）を分離して返す。
    オーナー（教員）も一般学生と同じ学習体験を得る。
    """
    data = get_course_data(current_user["id"], course_id)
    if not data:
        raise HTTPException(status_code=404, detail="Course not found")

    personal = get_personal_layer(current_user["id"], course_id)
    # IK-0398: トピック・章の状態（completed / in_progress / locked）と progress_pct は
    # マスターコースの既定値（作成時の値）のままで、確認問題で本人が完了したトピックが
    # 反映されていなかった。本人の完了記録（learning_states.progress_data.completed_topics）
    # から読み時に導出して重ねる（保存データは変えない・新しい表なし）。取得に失敗しても
    # コースは返す（fail-open = 従来どおりマスターの値）。
    try:
        completed_ids = list(
            get_course_completion(current_user["id"], course_id, data).get("completed_topic_ids") or []
        )
    except Exception:
        logger.warning("Failed to read course completion for course view", exc_info=True)
        completed_ids = []
    # 第 23 周（st-02・st-06）: 読んで質問したトピックが「まだ順番が来ていない」のままに
    # 見えていた。本人が会話したトピックを「学習中」として重ねる（表示だけ・fail-open）。
    try:
        touched_ids = list_learner_touched_topic_ids(current_user["id"], course_id)
    except Exception:
        logger.warning("Failed to read touched topics for course view", exc_info=True)
        touched_ids = []
    return LearningCourseLayeredResponse(
        master_course=LearningCourseDetail(
            **_project_topics_for_learner(
                _overlay_learner_progress(
                    _with_resolved_source_titles(data), completed_ids, touched_ids
                )
            )
        ),
        personal_layer=PersonalLayer(**personal),
    )


def _overlay_learner_progress(
    data: dict,
    completed_topic_ids: list[str],
    touched_topic_ids: list[str] | tuple = (),
) -> dict:
    """本人の完了記録からトピック・章の状態と progress_pct を導出して重ねたコピーを返す（IK-0398）。

    規則（決定論・保存データは変更しない）:
      - 完了記録のあるトピック → ``completed``
      - その直後のトピック（フラット ``topics[]`` の順）が ``locked`` なら ``in_progress``
        （確認を終えたら次が開く、の表示を揃える。ロックは表示であって API は
        ロック中のトピックも開ける — 学習者を閉め出さない既存挙動は変えない）
      - 章: 全トピック完了 → ``completed`` / どれかが完了か進行中 → ``in_progress``。
        ``progress_pct`` は章内の完了トピックの割合（既存の DTO 項目を実値に揃えるだけ）
      - 本人が会話したトピック（``touched_topic_ids``）で完了記録の無いもの → ``locked``
        なら ``in_progress``（第 23 周: 読んで質問したトピックが「まだ順番が来ていない」の
        ままに見えていた。接触は理解の根拠にならないので ``completed`` にはしない — F4）
    完了記録も会話の記録も無ければ何も変えない（マスターの値のまま）。
    """
    completed = {str(t) for t in (completed_topic_ids or []) if t}
    touched = {str(t) for t in (touched_topic_ids or []) if t}
    if not isinstance(data, dict) or not (completed or touched):
        return data
    out = dict(data)
    flat = [t for t in (data.get("topics") or []) if isinstance(t, dict)]
    status_by_id: dict[str, str] = {}
    previous_completed = False
    for topic in flat:
        topic_id = str(topic.get("id") or "")
        status = str(topic.get("status") or "locked")
        if topic_id in completed:
            status = "completed"
        elif (previous_completed or topic_id in touched) and status == "locked":
            status = "in_progress"
        if topic_id:
            status_by_id[topic_id] = status
        previous_completed = topic_id in completed

    def _with_status(topic):
        if not isinstance(topic, dict):
            return topic
        topic_id = str(topic.get("id") or "")
        if topic_id not in status_by_id:
            return topic
        return {**topic, "status": status_by_id[topic_id]}

    out["topics"] = [_with_status(t) for t in (data.get("topics") or [])]
    if isinstance(data.get("chapters"), list):
        chapters = []
        for ci, chapter in enumerate(data["chapters"]):
            if not isinstance(chapter, dict):
                chapters.append(chapter)
                continue
            chapter = dict(chapter)
            if isinstance(chapter.get("topics"), list):
                chapter["topics"] = [_with_status(t) for t in chapter["topics"]]
            members = [t for t in flat if t.get("chapter_index") == ci]
            if not members and isinstance(chapter.get("topics"), list):
                members = [t for t in chapter["topics"] if isinstance(t, dict)]
            statuses = [status_by_id.get(str(t.get("id") or ""), str(t.get("status") or "locked")) for t in members]
            if statuses:
                done = sum(1 for st in statuses if st == "completed")
                if done == len(statuses):
                    chapter["status"] = "completed"
                elif done or any(st == "in_progress" for st in statuses):
                    chapter["status"] = "in_progress"
                chapter["progress_pct"] = int(round(100 * done / len(statuses)))
            chapters.append(chapter)
        out["chapters"] = chapters
    return out


@router.get("/courses/{course_id}/version-notice")
def get_course_version_notice(
    course_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """受講者向け: コースの削除予定など版ライフサイクルの一行通知（V層, migration 037）。

    受講/アクセス可能なコースのみ。コース自体の削除予約に加え、元教材の削除予約（教材 purge は
    所有者のコースを巻き添え削除する）も検出して猶予期限を返し、学習 UI がバナー表示する。
    版が無い / エラー時は lifecycle='active' として静かに返す（fail-open で学習を止めない）。
    """
    if not get_course_data(current_user["id"], course_id):
        raise HTTPException(status_code=404, detail="Course not found")
    try:
        notice = course_deletion_notice(course_id)
    except Exception:  # noqa: BLE001 — fail-open
        notice = None
    if notice:
        return notice
    return {"lifecycle": "active", "delete_purge_after": None, "delete_reason": ""}


@router.put("/courses/{course_id}", response_model=LearningCourseDetail)
def update_course(
    course_id: str,
    body: CourseUpdateRequest,
    current_user: dict = Depends(_get_current_user),
) -> LearningCourseDetail:
    """コースを部分更新する。指定されたフィールドのみ上書き。

    Issue #133: 受講者はマスターコースを改変できない（learning_states に個別の
    差分を持つのみ）。所有者または editor 権限グループのメンバーのみ編集可能。
    """
    data = get_editable_course_data(current_user["id"], course_id)
    if not data:
        raise HTTPException(status_code=404, detail="Course not found")

    if body.title is not None:
        data["title"] = body.title
    if body.chapters is not None:
        data["chapters"] = [ch.model_dump() for ch in body.chapters]
    if body.topics is not None:
        # P2-R4: GET 射影で参照キーが落ちた units を素通しすると、往復1回で
        # 「学ぶ単位」の参照が消える。topic id キーで既存の units を温存する。
        data["topics"] = _preserve_topic_units(
            [t.model_dump() for t in body.topics], data.get("topics")
        )
    if body.concepts is not None:
        # P3-R8: 概念マップの記号除去は登録時（register_course）と同じ弁を通す
        # （案 E / CG6。PUT 経由でだけ記号が復活するのを防ぐ）。除いた名前は残す（CG5）。
        _kept_concepts, _excluded_symbols = _split_symbol_concepts(
            [c.model_dump() for c in body.concepts]
        )
        data["concepts"] = _kept_concepts
        if _excluded_symbols:
            data["excluded_symbol_concepts"] = _excluded_symbols
    if body.sources is not None:
        data["sources"] = [s.model_dump() for s in body.sources]
    if body.course_focus is not None:
        # Phase 0b（discuss_opening_authoring_design.md §2 最下段）: discuss 開幕画面の
        # 「このコースで議論したいこと」。教員の任意入力のみ（AI 生成なし）。空文字は
        # 設定解除（キーごと削除 = 開幕画面から区画が消える）。
        focus = str(body.course_focus).strip()
        if len(focus) > _MAX_COURSE_FOCUS_CHARS:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"「このコースで議論したいこと」は{_MAX_COURSE_FOCUS_CHARS}文字以内で入力してください"
                ),
            )
        if focus:
            data["course_focus"] = focus
        else:
            data.pop("course_focus", None)
    if body.llm_models is not None:
        # M層 Phase 3（§6.4）: コース単位のモデル上書き。v1 は "learning_chat" scene のみ
        # 対応（他 scene のコース単位上書きは未実装 — 意味を持たない値を無警告で
        # 保存しない、fail-closed）。空/null は当該キーの設定解除。
        current_models = dict(course_llm_models(data))
        for scene_key, model in body.llm_models.items():
            if scene_key != llm_policy.SCENE_LEARNING_CHAT:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"llm_models[{scene_key!r}] はコース単位では未対応です"
                        f"（対応 scene: {llm_policy.SCENE_LEARNING_CHAT!r} のみ）"
                    ),
                )
            if model is None or not str(model).strip():
                current_models.pop(scene_key, None)
                continue
            model = str(model).strip()
            reason = llm_policy.validate_model_for_scene(scene_key, model)
            if reason:
                raise HTTPException(status_code=422, detail=reason)
            current_models[scene_key] = model
        if current_models:
            data["llm_models"] = current_models
        else:
            data.pop("llm_models", None)

    # レビュー確定の修正2（D-5）: この PUT は data 本体（title/chapters/topics/concepts/
    # sources/course_focus/llm_models）のみを更新する。共有設定
    # （visibility / group_id / description）はここでは受け取らないので、
    # save_course_data の既定 UPSERT に上書きさせず既存値を温存する
    # （公開コースが private に落ちて受講者全員がアクセスできなくなる事故を防ぐ）。
    save_course_data(
        current_user["id"], course_id, data, preserve_sharing_fields=True,
    )
    logger.info("Updated course %s for user=%s", course_id, current_user["id"])

    return LearningCourseDetail(**data)


@router.delete("/courses/{course_id}", status_code=204)
def delete_course(
    course_id: str,
    current_user: dict = Depends(_get_current_user),
) -> None:
    """コースを削除する。"""
    deleted = delete_course_data(current_user["id"], course_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Course not found")

    logger.info("Deleted course %s for user=%s", course_id, current_user["id"])


# ---------------------------------------------------------------------------
# Progress
# ---------------------------------------------------------------------------


@router.get("/courses/{course_id}/progress", response_model=LearningProgress)
def get_progress(
    course_id: str,
    current_user: dict = Depends(_get_current_user),
) -> LearningProgress:
    """コースの進捗データを計算して返す。"""
    data = get_course_data(current_user["id"], course_id)
    if not data:
        raise HTTPException(status_code=404, detail="Course not found")

    progress = calculate_progress(current_user["id"], course_id, data)
    return LearningProgress(**progress)


# ---------------------------------------------------------------------------
# Enroll
# ---------------------------------------------------------------------------


@router.post("/courses/{course_id}/enroll", response_model=LearningEnrollOut, status_code=201)
def enroll_course(
    course_id: str,
    current_user: dict = Depends(_get_current_user),
) -> LearningEnrollOut:
    """受講可能なコース（公開/グループ共有）に受講登録する。

    Issue #133: 旧仕様ではマスターコースを丸ごとクローンしていたが、
    learning_states にレコードを作成する方式に変更。マスターコースは
    不変に保たれ、ユーザーの学習状態のみが差分として管理される。
    UNIQUE (user_id, course_id) により二重受講はDBレベルでブロックされる。
    """
    session = _pg_session()
    try:
        record = session.execute(
            sa_text("""
                SELECT title, COALESCE(visibility, 'private'), group_id,
                       COALESCE(is_published, false), COALESCE(is_template, false),
                       COALESCE(description, '')
                FROM learning_courses
                WHERE id = :course_id
                LIMIT 1
            """),
            {"course_id": course_id},
        ).fetchone()
    finally:
        session.close()

    if not record:
        raise HTTPException(status_code=404, detail=label_vocab.COURSE_NOT_AVAILABLE_NOTICE)

    title, visibility, group_id, is_published, is_template = tuple(record)[:5]
    description = tuple(record)[5] if len(tuple(record)) > 5 else ""
    # IK-0945: 入場判定の正本（services.resolve_course_entry）を読む。受講中なら（非公開化の
    # 後でも）「すでに受講中」で返し、受講の行が無く受付も止まっていれば 403 の事実文。
    entry = resolve_course_entry(current_user["id"], course_id)
    if not (entry.is_owner or entry.is_enrolled or entry.open_for_enrollment):
        raise HTTPException(status_code=403, detail=label_vocab.COURSE_ENROLLMENT_CLOSED_NOTICE)

    newly_enrolled = enroll_user_in_course(current_user["id"], course_id) is not False

    logger.info(
        "User=%s enrolled in master course %s (learning_states row created)",
        current_user["id"], course_id,
    )
    # IK-0369: 応答は一覧（GET /courses）の「受講中」行と同じ投影で埋める。id / title だけを
    # 埋めて他の列を既定値（非公開・受講不可）のまま返すと、公開コースに登録した直後の
    # 画面がそれを事実として読む。受講登録した後なので is_enrollable は一覧と同じく False。
    # IK-0385: is_enrollable=False を「受講できなかった」と読まれないよう、成立した事実を
    # enrolled / notice で添える（既存フィールドは不変・追加のみ）。
    return LearningEnrollOut(
        enrolled=True,
        notice=(
            label_vocab.COURSE_ENROLLED_NOTICE
            if newly_enrolled
            else label_vocab.COURSE_ALREADY_ENROLLED_NOTICE
        ),
        id=course_id,
        title=title or "",
        is_template=bool(is_template),
        is_published=bool(is_published),
        is_enrollable=False,
        visibility=visibility or "private",
        group_id=str(group_id) if group_id else None,
        description=description or "",
    )


# ---------------------------------------------------------------------------
# Chat (RAG)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Greeting / Meta-dialogue detection
# ---------------------------------------------------------------------------

_GREETING_PATTERNS = [
    "こんにちは", "こんばんは", "おはよう", "はじめまして",
    "よろしくお願い", "学習を始め", "学習を開始", "勉強を始め",
    "始めたい", "開始したい", "スタート",
    "第1章の学習を開始する", "前提知識を確認する",
]


def _is_greeting(message: str) -> bool:
    """メッセージが挨拶・メタ対話かどうかを判定する。"""
    msg = message.strip()
    if len(msg) < 30 and any(p in msg for p in _GREETING_PATTERNS):
        return True
    return False


# 学生 HELP ルート（設計 §1-3-2）: UI・システム操作についての質問を、教材内容の質問と
# 誤爆させずに拾うための保守的なキーワード判定。
#
# 方針:
#   - 「UI・システム参照語」と「使い方の問い形」の**組み合わせ**でのみ真にする
#     （どちらか片方だけでは弱すぎる誤爆源になる）。「使い方」は参照語・問い形の
#     両方に置く（「使い方を教えて」単体で成立させるための意図的な重複）。
#   - 教材内容の質問は誤爆コストの方が大きいため、UI参照語と問い形が両方揃っていても、
#     学術教材の内容語らしき語（_CONTENT_QUESTION_TERMS）が共起していれば偽に倒す
#     （例: 「この式はどう使うの」「運動方程式の使い方」）。
#   - **この語彙に特定分野（物理など）の用語を書かない**（このシステムは分野を限定
#     しない）。分野固有の語は、コースのカートリッジ ontology から読み時に足す
#     （:func:`_cartridge_content_terms`）。カートリッジが無い／読めない分野でも
#     下の分野非依存語だけで判定が成立する（フェイルソフト）。
#   - メッセージが長い（雑談・複合質問らしい）場合も偽にする（保守的に絞る）。
_HELP_CONTEXT_TERMS = (
    "画面", "ボタン", "操作", "アプリ", "この機能", "音声モード", "音声入力",
    "マイク", "ヘルプ", "メニュー", "使い方",
)
_HELP_QUESTION_FORMS = (
    "使い方", "どう使", "どうやって", "方法", "どこ",
)
# 分野非依存の「教材内容らしさ」語彙（学問一般の語のみ。分野固有語は書かない）。
_CONTENT_QUESTION_TERMS = (
    "式", "方程式", "定理", "法則", "証明", "導出", "定義", "公式",
    "理論", "概念", "仮定", "前提条件", "モデル", "計算", "関数", "係数",
    "変数", "近似", "観測", "実験", "論文",
    # IK-0476: 英語で問う受講者の学問一般語（分野語は書かない）。
    "equation", "theorem", "derivation", "definition", "theory", "hypothesis",
    "assumption", "approximation", "parameter", "observation", "measurement",
    "constraint", "the paper", "this paper",
)

#: コースデータから内容語を引くときの区切り（トピック題名「主結果：CMB・BAO・SN・宇宙シア」等）。
_COURSE_TERM_SPLIT_RE = re.compile(r"[\s：:・、，,／/（）()「」『』\[\]【】—\-–~〜]+")
_COURSE_TERM_LIMIT = 200


def _course_content_terms(course_data: dict | None) -> tuple[str, ...]:
    """コースのトピック題名・概念名から「教材内容語」を集める（IK-0476・決定論・非LLM）。

    分野語をコードに書かずに、分野未指定（cartridge_id 空）のコースでも一次判定が教材の
    語を知るための供給口。題名は区切り記号で割り、3文字以上の断片だけを使う（"SN" の
    ような短い略語は部分一致の誤判定を招くので使わない — ``_CARTRIDGE_TERM_MIN_LEN`` と同じ）。
    """
    if not isinstance(course_data, dict):
        return ()
    raw: list[str] = []
    for topic in iter_all_topics(course_data):
        raw.extend(_COURSE_TERM_SPLIT_RE.split(str(topic.get("title") or "")))
        for concept in topic.get("concepts") or []:
            raw.append(str(concept.get("name") if isinstance(concept, dict) else concept or ""))
    for concept in course_data.get("concepts") or []:
        raw.append(str(concept.get("name") if isinstance(concept, dict) else concept or ""))
    terms: list[str] = []
    for term in raw:
        term = term.strip()
        if len(term) < _CARTRIDGE_TERM_MIN_LEN or term in terms:
            continue
        terms.append(term)
        if len(terms) >= _COURSE_TERM_LIMIT:
            break
    return tuple(terms)

# カートリッジ由来の内容語を引くときの下限文字数（"SM" のような短い別名を
# 部分一致に使うと、無関係な文が内容語ありと誤判定されるため）。
_CARTRIDGE_TERM_MIN_LEN = 3
_CARTRIDGE_TERM_LIMIT = 200


@lru_cache(maxsize=16)
def _cartridge_content_terms(cartridge_id: str) -> tuple[str, ...]:
    """カートリッジ ontology から分野固有の「教材内容語」を集める（フェイルソフト）。

    分野名・分野語彙をコードにハードコードしないための供給口（開発ルール7
    「domain-specific なロジックを埋め込まず cartridge から読む」と同じ方針）。
    読めない・存在しないカートリッジでは空タプルを返し、呼び出し側は分野非依存語
    （:data:`_CONTENT_QUESTION_TERMS`）だけで判定する。

    ``cartridge_id`` が空のときは呼び出さないこと（``load_cartridge(None)`` は
    既定カートリッジへ縮退するため、無関係な分野の語彙を引いてしまう）。
    """
    cid = (cartridge_id or "").strip()
    if not cid:
        return ()
    try:
        cartridge = load_cartridge(cid)
    except Exception:  # noqa: BLE001 — 分野語彙は補助。読めなければ無しで続行する
        logger.debug("cartridge content terms unavailable: %s", cid, exc_info=True)
        return ()
    terms: list[str] = []

    def _add(value: object) -> None:
        text = str(value or "").strip()
        if not text or len(text) < _CARTRIDGE_TERM_MIN_LEN:
            return
        if text not in terms:
            terms.append(text)

    for concept_type in cartridge.ontology.concept_types:
        if isinstance(concept_type, dict):
            _add(concept_type.get("label_ja"))
            for example in concept_type.get("examples") or []:
                _add(example)
    for alias_entry in cartridge.ontology.aliases:
        if isinstance(alias_entry, dict):
            _add(alias_entry.get("canonical"))
            for alias in alias_entry.get("aliases") or []:
                _add(alias)
    return tuple(terms[:_CARTRIDGE_TERM_LIMIT])


def _is_usage_question(message: str, *, cartridge_id: str | None = None) -> bool:
    """メッセージが画面・システムの使い方についての質問かどうかを保守的に判定する。

    非LLM・同期（casual/音声バイパスより手前で評価するための決定論判定）。
    ``cartridge_id`` を渡すと、その分野の語彙も「教材内容らしさ」の判定に足す
    （分野語のハードコードを避けるための供給口。省略時は分野非依存語のみ）。
    """
    msg = (message or "").strip()
    if not msg or len(msg) >= 50:
        return False
    if any(term in msg for term in _CONTENT_QUESTION_TERMS):
        return False
    lowered = msg.lower()
    if any(term.lower() in lowered for term in _cartridge_content_terms(cartridge_id or "")):
        return False
    has_context = any(term in msg for term in _HELP_CONTEXT_TERMS)
    has_form = any(term in msg for term in _HELP_QUESTION_FORMS)
    return has_context and has_form


# UI ボタン由来の型付きアクションは、自然文の intent 分類を経由せず決定論的に
# ルートへ割り当てる。これにより日本語ラベル（や壊れたトークン）が CHIT_CHAT へ
# 誤分類される事故を防ぐ。
_TYPED_ACTION_INTENT: dict[str, str] = {
    "check_prerequisites": "LEARNING_ADVICE",
    "review_prerequisite": "LEARNING_ADVICE",
    "prerequisite_review": "LEARNING_ADVICE",
    "drilldown": "DOMAIN_RAG",
    "ask_question": "DOMAIN_RAG",
    "continue_detail": "DOMAIN_RAG",
    "start_topic": "DOMAIN_RAG",
    "usage_help": "USAGE_HELP",
}

_PREREQUISITE_ACTIONS = {"check_prerequisites", "review_prerequisite", "prerequisite_review"}


def _route_for_typed_action(support_action: str | None) -> str | None:
    """型付き support_action に対応する確定ルートを返す（無ければ None）。"""
    if not support_action:
        return None
    return _TYPED_ACTION_INTENT.get(support_action.strip())


#: IK-1191: 意図分類の出力に相乗りさせる英語の検索語の上限（語数・1 語の字数・総字数）。
_RETRIEVAL_TERMS_MAX = 5
_RETRIEVAL_TERM_MAX_CHARS = 40
_RETRIEVAL_TERMS_MAX_TOTAL_CHARS = 200
#: 検索語に許す文字（英数字・空白・ハイフンと記号少々）。日本語・改行・括弧の類は語ごと捨てる。
_RETRIEVAL_TERM_ALLOWED_RE = re.compile(r"[A-Za-z0-9 \-_.,'()/+]+")
#: 2 行目の先頭に付きがちな見出し（「検索語:」等）。
_RETRIEVAL_TERMS_PREFIX_RE = re.compile(
    r"^\s*(?:2\s*行目|検索語|search\s+terms?|terms?|keywords?)\s*[:：]\s*", re.IGNORECASE
)
_RETRIEVAL_TERMS_EMPTY = {"none", "n/a", "na", "empty", "-", "null"}
_INTENT_LABELS = ("CHIT_CHAT", "LEARNING_ADVICE", "USAGE_HELP", "DOMAIN_RAG")


def _parse_retrieval_terms(line: str) -> list[str]:
    """意図分類の 2 行目から英語の検索語を保守的に取り出す（IK-1191・決定論）。

    ``;``（全角も）区切り。英数字・空白・ハイフン・記号少々だけの語を残し、それ以外の文字
    （日本語・改行・``[出典``・``〔`` など — プロンプト注入の足場）を含む語は語ごと捨てる。
    各 40 字・最大 5 語・総計 200 字で切る。大文字小文字を無視して重複を除く。
    """
    text = _RETRIEVAL_TERMS_PREFIX_RE.sub("", str(line or ""))
    if "\n" in text or "\r" in text:
        return []
    terms: list[str] = []
    seen: set[str] = set()
    total = 0
    for raw in re.split(r"[;；]", text):
        term = " ".join(raw.split()).strip(" .,")
        if not term or term.casefold() in _RETRIEVAL_TERMS_EMPTY:
            continue
        if "[出典" in term or "〔" in term or not _RETRIEVAL_TERM_ALLOWED_RE.fullmatch(term):
            continue
        if term.upper() in _INTENT_LABELS:
            continue
        term = term[:_RETRIEVAL_TERM_MAX_CHARS].strip()
        key = term.casefold()
        if not term or key in seen:
            continue
        if total + len(term) > _RETRIEVAL_TERMS_MAX_TOTAL_CHARS:
            break
        seen.add(key)
        terms.append(term)
        total += len(term)
        if len(terms) >= _RETRIEVAL_TERMS_MAX:
            break
    return terms


def _parse_intent_and_terms(result: str) -> tuple[str | None, list[str]]:
    """意図分類の出力を（ラベル, 検索語）に分ける（IK-1191・保守的）。

    1 行目にラベルがあれば、2 行目（空行を除く次の行）を検索語として読む。1 行目にラベルが
    無ければ従来どおり全文からラベルを探し、検索語は読まない。ラベルが無ければ ``None``。
    """
    lines = [ln.strip() for ln in str(result or "").splitlines() if ln.strip()]
    if not lines:
        return None, []
    first = lines[0].upper()
    for label in _INTENT_LABELS:
        if label in first:
            return label, (_parse_retrieval_terms(lines[1]) if len(lines) > 1 else [])
    whole = str(result).upper()
    for label in _INTENT_LABELS:
        if label in whole:
            return label, []
    return None, []


def _classify_intent_with_terms(
    message: str,
    course_title: str,
    *,
    on_llm_call: Callable[[], None] | None = None,
    screen_hint: str = "",
) -> dict:
    """意図分類と英語の検索語（IK-1191）を ``{"intent", "search_terms"}`` で返す。

    LLM 呼び出しは :func:`_classify_intent` の 1 回だけ（検索語は同じ出力の 2 行目）。
    """
    terms: list[str] = []
    intent = _classify_intent(
        message, course_title, on_llm_call=on_llm_call, screen_hint=screen_hint, terms_out=terms,
    )
    return {"intent": intent, "search_terms": terms}


def _classify_intent(
    message: str,
    course_title: str,
    *,
    on_llm_call: Callable[[], None] | None = None,
    screen_hint: str = "",
    terms_out: list[str] | None = None,
) -> str:
    """ユーザーメッセージの意図を分類する (Intent Routing)。

    Returns
    -------
    str
        ``'CHIT_CHAT'`` | ``'LEARNING_ADVICE'`` | ``'USAGE_HELP'`` | ``'DOMAIN_RAG'``

    Notes
    -----
    ``USAGE_HELP``（設計 §4-4, Phase 2 分離リリース）はアプリ・画面の使い方についての
    質問を拾うためのラベルで、``learning_chat`` 側では pre-route
    （``_is_usage_question`` / typed action ``usage_help``）を保守的キーワード判定で
    すり抜けたケースの受け皿として使う。教材内容と迷う場合は誤爆コストの小さい
    ``DOMAIN_RAG`` に倒す（保守設計。プロンプト内にも明記）。

    IK-1191: 同じ 1 回の出力の 2 行目に、問いが論文の特定の箇所（節・手順・結果）を指すときの
    英語の検索語（最大 5 語）を書かせる。``terms_out`` にリストを渡すと、検索語をそこへ足す
    （返り値は従来どおりラベルだけ。呼び出し側の 4 ラベルの契約は不変）。
    """
    if _is_greeting(message):
        return "LEARNING_ADVICE"
    if "はい" in message and "理解" in message:
        return "DOMAIN_RAG"

    params = get_llm_params("fast")
    prompt = (
        f"学習コース「{course_title}」の学習支援AIとして、学生からの質問を4つのルートに分類します。\n\n"
        "分類ルート:\n"
        "- CHIT_CHAT: 学習と無関係な雑談・日常会話（天気、食事、娯楽、個人的な話題など）\n"
        "- LEARNING_ADVICE: 学習の進め方・方法に関するメタ質問（どう進めるか、何から学ぶか、学習計画の相談など）\n"
        "- USAGE_HELP: アプリ・画面の使い方、ボタンや機能の操作方法についての質問（教材の内容そのものではない）\n"
        # 分野名をハードコードしない（コースごとに分野が異なる）。コース名は
        # プロンプト冒頭で提示済みなので、ここでは「このコースが扱う専門分野」と書く。
        "- DOMAIN_RAG: このコースが扱う専門分野の知識・概念に関する質問\n\n"
        "教材の内容についての質問か操作方法についての質問か迷う場合は、DOMAIN_RAG に分類してください（安全側）。\n"
        # IK-1064: 画面に出た事実の意味・出所を問う発話は使い方ではない。
        "画面に出ている要素の事実（説明の有無・誰が書いたか・承認や検証の記録）を問う質問も DOMAIN_RAG です。\n\n"
        # 第 25 周 第 6 波: 画面で開いているものを 1 行だけ添える（「この項目」「ここ」を解決させる。
        # 画面の参照から組んだ 40 字以内の名前だけで、本文は渡さない = SA1）。
        + (f"画面の文脈: {screen_hint}\n" if screen_hint else "")
        + f"質問: {message}\n\n"
        # IK-1191: 英語の論文に日本語の言い換えで問うと節のチャンクの類似度が採用下限に届かない。
        # 同じ 1 回の出力に、問いが指す論文の箇所を英語で表す検索語を相乗りさせる（検索は 1 回のまま）。
        "出力の形式（2行）:\n"
        "1行目: 上記のルートの中から最も適切な1つだけ（説明不要）\n"
        "2行目: この質問が論文の特定の箇所（節・手順・結果）を指す場合、その箇所を英語で表す検索語"
        "（節名・固有の語、最大5語、1行、`;` 区切り）。指さない場合は空\n"
    )

    if on_llm_call:
        on_llm_call()

    try:
        result = generate_text(
            messages=[{"role": "user", "content": prompt}],
            model=params["model"],
            reasoning_effort=params["reasoning_effort"],
        )
        label, terms = _parse_intent_and_terms(result)
        if label is not None:
            if terms_out is not None and label == "DOMAIN_RAG":
                terms_out.extend(terms)
            return label
    except Exception:
        logger.warning("Intent classification failed, defaulting to DOMAIN_RAG")

    return "DOMAIN_RAG"


def _intent_screen_hint(body: "LearningChatRequest", *, course_id: str) -> str:
    """意図分類に添える画面の文脈 1 行（第 25 周 第 6 波・決定論・非LLM）。

    「この項目」「ここ」が何を指すかを分類器に渡す。材料は画面の参照（分野の地図で開いた
    場所の名前・選んだ要素の名前）だけで 40 字に切る。本文・選択テキストは渡さない（SA1 —
    分類は内容語の有無を見るだけで、学習資料の本文は不要）。無ければ ``""``。
    """
    payload = getattr(body, "screen_context", None)
    if payload is None:
        return ""
    try:
        ctx = normalize_screen_context(payload.model_dump())
    except Exception:  # pragma: no cover - 正規化は例外を出さない契約
        return ""
    if ctx is None or ctx.screen != SCREEN_LEARNING:
        return ""
    declared_course_id = str(ctx.selection.get("course_id") or "")
    if declared_course_id and declared_course_id != str(course_id):
        return ""

    def _name(value: object) -> str:
        text = " ".join(strip_control_sequences(str(value or "")).split())[:40]
        return "" if (not text or contains_internal_id(text)) else text

    # 第 25 周 第 10 波（製品頭脳 B 4308）: 今の往復の明示の選択を先に（地図で今選んだ場所 →
    # 選んだ要素 → 選んだ一節 → わたしの地図で見ている場所）、最後に開いた地図の場所は最後に。
    atlas = _name(ctx.view.get("atlas_node_label"))
    if atlas and str(ctx.selection.get("atlas_node_id") or "").strip():
        return f"学習者は分野の地図で「{atlas}」を開いています（「この項目」「ここ」はこれを指します）"
    element = _name(ctx.selection.get("element_label"))
    if element:
        return f"学習者は教材の「{element}」を選んでいます（「この部品」「この項目」「ここ」はこれを指します）"
    # 第 25 周 第 11 波（製品頭脳 B 4330・IK-1145 の残り）: 名前が届かなくても要素を選んでいる
    # 事実は渡す（名前は推測しない — 内部 ID は渡さない）。
    if str(ctx.selection.get("element_id") or "").strip():
        return "学習者は教材の要素を 1 つ選んでいます（「この部品」「この項目」「ここ」はこれを指します）"
    if str(getattr(body, "selection_text", "") or "").strip():
        return "学習者は教材の一節を選んで尋ねています（「ここ」はその一節を指します）"
    if str(ctx.selection.get("personal_map_node_id") or "").strip():
        return "学習者は「わたしの地図」で見ている場所について尋ねています（「ここ」はそれを指します）"
    if atlas:
        return f"学習者は分野の地図で「{atlas}」を開いています（「この項目」「ここ」はこれを指します）"
    return ""


def _advice_concepts(topic_info: dict | None, course_data: dict | None) -> list[str]:
    """学習相談に並べる主要概念（第 17 周 C-seq10）。トピックの key_concepts を優先する。"""
    concepts = topic_key_concepts(topic_info)
    if concepts:
        return concepts
    out: list[str] = []
    for c in (course_data or {}).get("concepts", []) or []:
        name = c.get("name", c) if isinstance(c, dict) else str(c)
        name = str(name or "").strip()
        if name and not is_symbol_concept_name(name) and name not in out:
            out.append(name)
    return out


def _advice_topics(topic_info: dict | None, course_data: dict | None, limit: int = 10) -> list[dict]:
    """学習相談に並べるトピック（現在の章 → 現在のトピックの前後 → 先頭、最大 ``limit`` 件）。"""
    topics = course_topics(course_data)
    if not topics:
        return []
    if not isinstance(topic_info, dict):
        return topics[:limit]
    chapter = topic_info.get("chapter_index")
    if chapter is not None:
        same = [t for t in topics if t.get("chapter_index") == chapter]
        if same:
            return same[:limit]
    current = str(topic_info.get("id") or "")
    index = next((i for i, t in enumerate(topics) if str(t.get("id") or "") == current), None)
    if index is None:
        return topics[:limit]
    start = max(0, min(index - limit // 2, len(topics) - limit))
    return topics[start:start + limit]


def _generate_learning_advice_response(
    course_title: str,
    topic_title: str,
    message: str,
    *,
    topic_info: dict | None = None,
    course_data: dict | None = None,
    on_llm_call: Callable[[], None] | None = None,
    source_context: str | None = None,
    explain_prerequisite: str | None = None,
    topic_source_context: str | None = None,
) -> str:
    """学習相談・メタ質問・学習開始への応答を生成する（ルート②: ナビゲーター）。

    コース全体の構造と現在のトピックをベースに、学習アドバイスや導入メッセージを提供する。

    ``source_context`` は前提知識の3段解決（是正 F4）で解決した資料の抜粋
    （``[出典N]`` 付きの context block）。渡された場合だけ、説明を抜粋に基づかせ、
    抜粋外の内容は一般的な学術知識であることを明示させる（原則8: 出所の正直さ）。
    LLM コール数は渡しても渡さなくても1回のまま。

    ``explain_prerequisite`` は IK-0383: 学習者がその前提そのものの説明を求めたとき
    （逆質問への「いいえ・教えて」、前提名を挙げた問い）に渡す前提名。渡したときは
    ナビゲーターの案内（全体像・構成要素の列挙・「解説はまだしない」）ではなく、
    その前提の説明を書かせる（問いに答えないまま案内を返さない）。
    """
    params = get_llm_params("standard")

    prerequisites: list[str] = []
    concepts: list[str] = []

    if topic_info:
        for p in topic_info.get("prerequisites", []):
            name = p.get("name", p) if isinstance(p, dict) else str(p)
            if name:
                prerequisites.append(name)

    # 第 17 周（C-seq10）: 主要概念は表示中トピックのもの（コース全体の concepts は複数の論文に
    # またがるため、トピックの概念が無いときだけ使う）。
    concepts = _advice_concepts(topic_info, course_data)

    # トピック一覧は現在の章（同じ論文）のトピック（最大10件）。章が分からなければ現在の
    # トピックの前後。コースの先頭10件にすると現在の論文のトピックが入らないことがある。
    topics_block = ""
    if course_data:
        topics = _advice_topics(topic_info, course_data)
        if topics:
            topics_list = "\n".join(
                f"  - {t.get('title', t.get('id', ''))}" for t in topics
            )
            topics_block = f"■ コースのトピック一覧（現在の章）:\n{topics_list}\n\n"

    concepts_block = ""
    if concepts:
        concepts_block = "■ このトピックで習得すべき主要概念:\n" + "\n".join(
            f"  - {c}" for c in concepts
        ) + "\n\n"

    prereqs_block = ""
    if prerequisites:
        prereqs_block = "■ このトピックに必要な前提知識:\n" + "\n".join(
            f"  - {p}" for p in prerequisites
        ) + "\n\n"

    response_persona = course_persona_settings(course_data).get("response_persona") if course_data else ""
    persona_instruction = persona_prompt(response_persona, target="response")
    persona_block = f"■ 口調設定:\n{persona_instruction}\n\n" if persona_instruction else ""

    source_block = ""
    if source_context:
        # IK-0430: 出典マーカーの指示は、抜粋に番号付き出典が実際にあるときだけ出す
        # （コース内トピックの教材だけの抜粋に「[出典1] を挿入せよ」と指示すると、
        # 番号の無い抜粋に対して捏造を誘う）。
        if _CITATION_MARKER_RE.search(source_context):
            citation_rule = (
                "  - 抜粋を参照したときは、付された番号付き出典マーカー `[出典N]` を"
                "本文に自然に挿入すること（番号は提示されたものに対応させ、独自の番号や"
                "『書籍名』形式は使わないこと）。\n"
            )
        else:
            citation_rule = "  - 抜粋には番号付き出典が無いので、出典マーカーは書かないこと。\n"
        source_block = (
            f"{source_context}\n\n"
            "■ 上の抜粋の扱い（出所の正直さ）:\n"
            "  - 前提知識の説明は、まず上の抜粋に基づいて書くこと。\n"
            + citation_rule
            + "  - 抜粋に無い内容を補ったときは、資料由来ではないことが読み手に分かるように書くこと。\n\n"
        )

    explain_target = (explain_prerequisite or "").strip()
    if explain_target:
        prompt = (
            f"あなたは「{course_title}」の学習をサポートする教授です。\n"
            f"学生は現在「{topic_title}」のトピックを学習しており、その前提知識"
            f"「{explain_target}」の説明を求めています。\n\n"
            f"{persona_block}"
            f"{source_block}"
            f"学生からのメッセージ: {message}\n\n"
            f"前提知識「{explain_target}」そのものを、次の構成で説明してください:\n"
            "1. 【ひとことで】何をする考え方・方法なのかを1〜2文で述べる。\n"
            "2. 【しくみ】考え方の要点を具体的に説明する（必要なら数式を $...$ で示してよい）。\n"
            f"3. 【このトピックとのつながり】「{topic_title}」でこの前提がどう使われるかを1〜2文で述べる。\n\n"
            f"※注意: 「{topic_title}」は学生がいま開いているトピックです。「次のトピック」と呼ばないこと。\n"
            "※注意: 学生のメッセージに具体的な問いが含まれていれば、それに必ず答えること。\n"
            "※注意: 学生のメッセージが「まだ」「わからない」のような短い返事だけなら、それは前提を"
            "まだ理解していないという返事です。問い返さず、上の構成で前提そのものを最初から説明すること。"
            "前提トピックの教材が上に示されていれば、それを優先して使うこと。\n"
            "※注意: 選択肢ボタンはシステムが自動付与するので、本文に [ ] 形式のボタン記法は書かないこと。"
        )
        if on_llm_call:
            on_llm_call()
        try:
            return generate_text(
                messages=[{"role": "user", "content": prompt}],
                model=params["model"],
                reasoning_effort=params["reasoning_effort"],
            )
        except Exception:
            logger.warning("Prerequisite explanation LLM call failed, returning fallback")
            return f"「{explain_target}」の説明を生成できませんでした。"

    # 第 18 周（G2）: 学習相談（「どこから読めばいい？」）は固定構成の見出し（旧【歓迎と目標】
    # 【構成要素】…）をやめ、表示中のトピック自身の構造（題名・主要概念・章の次のトピック）から
    # 短い平文（5文以内・見出しなし・数値なし）で答える。表示中の教材の出典の抜粋が渡されたときは
    # 教材に触れた箇所に [出典N] を添えさせる（出典チップは本文が引用したものだけ = IK-0494）。
    next_topic = _advice_next_topic(topic_info, course_data)
    next_block = f"■ 章の次のトピック: {next_topic}\n\n" if next_topic else ""
    topic_source_block = ""
    if topic_source_context and _CITATION_MARKER_RE.search(topic_source_context):
        topic_source_block = (
            f"{topic_source_context}\n\n"
            "■ 上の出典の扱い: 表示中の教材に触れたところには、付された番号付き出典マーカー"
            " `[出典N]` を本文に自然に挿入すること（番号は提示されたものに対応させ、独自の番号は"
            "使わないこと）。\n\n"
        )
    prompt = (
        f"あなたは「{course_title}」の学習をサポートする教授です。\n"
        f"学生は現在「{topic_title}」のトピックを学習しています。\n\n"
        f"{persona_block}"
        f"{topics_block}"
        f"{concepts_block}"
        f"{prereqs_block}"
        f"{next_block}"
        f"{source_block}"
        f"{topic_source_block}"
        f"学生からのメッセージ: {message}\n\n"
        "上の材料（現在のトピックの題名・主要概念・章の次のトピック・表示中の教材の出典）だけを使って、"
        "学生のメッセージに直接答えてください。\n"
        "  - 5文以内の平易な文章で書くこと。見出し・【】で囲んだ区切り・箇条書き・番号付きリストは使わないこと。\n"
        "  - 件数・割合・時間などの数値は書かないこと。\n"
        "  - 歓迎の挨拶や学習目標の前置きは書かず、まず答えから書くこと。\n"
        "  - 問い返しは書かないこと。\n"
        "※注意: ここでは具体的な解説（数式展開など）はまだ行わないこと。\n"
        "※注意: 選択肢ボタンはシステムが自動付与するので、本文に [ ] 形式のボタン記法は書かないこと。"
    )

    if on_llm_call:
        on_llm_call()

    try:
        return generate_text(
            messages=[{"role": "user", "content": prompt}],
            model=params["model"],
            reasoning_effort=params["reasoning_effort"],
        )
    except Exception:
        logger.warning("Learning advice response LLM call failed, returning fallback")
        # 決定論の短い平文（見出し・数値・挨拶なし）。
        parts = [f"「{course_title}」の「{topic_title}」は、表示中の教材を最初から読むところから始められます。"]
        if concepts:
            parts.append(f"このトピックでは{'、'.join(concepts[:3])}を中心に扱います。")
        if next_topic:
            parts.append(f"読み終えたら、章の次のトピック「{next_topic}」へ進めます。")
        return "".join(parts)


def _advice_next_topic(topic_info: dict | None, course_data: dict | None) -> str:
    """表示中のトピックの章で次に来るトピックの題名（無ければ空文字。決定論）。"""
    if not isinstance(topic_info, dict):
        return ""
    topics = _advice_topics(topic_info, course_data, limit=10**6)
    current = str(topic_info.get("id") or "")
    for i, t in enumerate(topics):
        if str(t.get("id") or "") == current:
            if i + 1 < len(topics):
                return str(topics[i + 1].get("title") or "").strip()
            return ""
    return ""


#: 学習相談の平文に残す文数の上限（第 18 周 G2）。
_ADVICE_MAX_SENTENCES = 5
_ADVICE_HEADING_RE = re.compile(r"^\s*(?:#{1,6}\s+|\d+[.)．]\s*)?【[^】\n]{1,20}】\s*|^\s*#{1,6}\s+", re.MULTILINE)


def _shape_advice_answer(answer: str, message: str, *, plain: bool) -> str:
    """学習相談・前提説明の早期 return を応答の骨格に通す（IK-0586 の残り）。

    ``assemble`` で答え先頭・問い返し 1 つまで（stuck は早期 return に来ない）。``plain`` の
    学習相談は見出し・【】の区切りを外し、5文に切り詰める（数式・コードを含む段落は切らない）。
    """
    text = str(answer or "")
    if plain:
        text = _ADVICE_HEADING_RE.sub("", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if "$" not in text and "```" not in text:
            sentences = [m.group(0) for m in re.finditer(r"[^。！？!?]+(?:[。！？!?]+|$)", text)]
            sentences = [x for x in sentences if x.strip()]
            if len(sentences) > _ADVICE_MAX_SENTENCES:
                text = "".join(sentences[:_ADVICE_MAX_SENTENCES]).strip()
    shape = assemble_response_shape(
        answer=text, learner_message=message, is_discuss=False, gate_text=None, degraded=False,
    )
    return render_answer_text(shape)


# ---------------------------------------------------------------------------
# 前提知識の3段解決（是正 F4 / 六つのレンズ レンズ6 提案6、2026-09-10）
# ---------------------------------------------------------------------------
#
# 従来、前提知識の説明（LEARNING_ADVICE の前提確認分岐）は RAG を通らない LLM 説明で
# `content_grounding` が None のまま返り、フロントは出所バッジを描かなかった
# （＝一番あやふやな回答が一番確からしく見える）。ここでは解決を段階化する:
#   ① 同コースの topic に一致する（コース内の教材）
#   ② 本人が閲覧できる document のチャンク（既存 RAG と同じ
#      `search_chunks_with_metadata(..., allowed_document_ids=...)` を使う。
#      コース sources 外のヒットは既存判定どおり `other_material` になる）
#   ③ どこにも無ければ LLM の説明を返すが `content_grounding="model_generated"` を必ず設定し、
#      閉世界の事実文（SL1 継承）を添える。
# ②は検索1回=通常の RAG ターンと同じ、③は既存 advice 経路。IK-1192: ②の採用の有無は本体 RAG と同じ
# fast の判定 1 回（core/retrieval_adoption.py。失敗・無効のときは従来の下限 0.30）。

#: 解決できなかった前提について学習者に告げる固定文（SL1 の閉世界語彙）。
#: 言えるのは「このコーパスの中には資料が無い」だけで、分野レベルの不在
#: （分野で扱われていない・誰も書いていない）は言わない — 台帳・コーパスの
#: 射影であって分野の射影ではない。
PREREQUISITE_CLOSED_WORLD_FACT = "このコーパスの中には、この前提を扱う資料がありません。"

#: 前提知識の解決で LLM に渡す抜粋の見出し（RAG 本経路の見出しとは別物）。
_PREREQUISITE_CONTEXT_HEADING = "## この前提知識に関連する資料の抜粋"


def _prerequisite_terms(message: str, topic_info: dict | None) -> list[str]:
    """解決対象の前提知識名を決定論的に取り出す（現在トピックの `prerequisites`）。

    発話に名前が含まれているものを優先して並べ替えるだけで、AI に推定させない。
    """
    terms: list[str] = []
    for prereq in ((topic_info or {}).get("prerequisites") or []):
        name = prereq.get("name", prereq) if isinstance(prereq, dict) else prereq
        name = str(name or "").strip()
        if name and name not in terms:
            terms.append(name)
    msg = message or ""
    mentioned = [t for t in terms if t and t in msg]
    rest = [t for t in terms if t not in mentioned]
    return mentioned + rest


#: 教材本文の埋め込みのうち、LLM に渡しても中身の無い参照（出典・部品・主張のチップ）。
#: 図・数式は ``scrub_internal_placeholders`` が「（図）」「（数式）」の事実語に置き換える。
_EXCERPT_REFERENCE_EMBED_RE = re.compile(
    r"!\[\[\s*(?:source|component|claim):[^\]\n]*\]\]", re.IGNORECASE
)


def _scrub_excerpt_embeds(text: str) -> str:
    """前提説明のプロンプトへ載せる抜粋から、表示用の埋め込み記法を外す（IK-0430）。

    ``![[figure:<uuid>]]`` → 「（図）」、``![[equation:…]]`` / ``[[FORMULA_N]]`` →
    「（数式）」（``core.text_hygiene`` の正本）、``![[source:…]]`` 等のチップ参照は取り除く。
    描画には使わない（表示は各画面の解決器が正本）。
    """
    # 生成時の決定論付録（「### この節で参照する図」+ 埋め込み行）は本文ではないので先に外す
    # （付録の形の判定は course_content_builder が正本。埋め込みを置き換える前に通す）。
    cleaned = strip_generated_reference_appendix(str(text or ""))
    cleaned = scrub_internal_placeholders(cleaned)
    return _EXCERPT_REFERENCE_EMBED_RE.sub("", cleaned)


def _resolve_prerequisite_context(
    user_id: str,
    course_data: dict,
    terms: list[str],
    *,
    max_search_terms: int = 3,
    citation_numbers: "_SessionCitationNumbers | None" = None,
    prefer_document_ids: "Iterable[str] | None" = None,
) -> dict:
    """前提知識の①②を解決し、context block / 出典 / grounding / 未解決名を返す。

    ``citation_numbers`` は会話の出典採番器（IK-0432）。省略時はこの往復だけの新しい
    採番器（1 から）を使う。

    Returns
    -------
    dict
        ``{"context_block", "cited_sources", "overall_tier", "content_grounding",
        "resolved", "unresolved"}``。検索は1回だけ（前提名を連結したクエリ）。
    """
    resolved: list[str] = []
    blocks: list[str] = []
    cited_sources: list[dict] = []
    has_course_topic_material = False
    #: IK-1192: 採用の判定の記録（検索した往復だけ）。
    adoption_log: dict | None = None
    if citation_numbers is None:
        citation_numbers = _SessionCitationNumbers()

    if terms:
        course_material_ids = set(course_source_material_ids(course_data))

        # ① 同コースの topic（章ネストも走査する。走査は course_data アクセサに委譲）
        topics_by_title: dict[str, dict] = {}
        topics_by_id: dict[str, dict] = {}
        for topic in iter_all_topics(course_data):
            title = str(topic.get("title") or "").strip().casefold()
            if title and title not in topics_by_title:
                topics_by_title[title] = topic
            if topic.get("id"):
                topics_by_id.setdefault(str(topic.get("id")), topic)
        # 第 15 周: 前提の名前が前提トピックの題名と違う（``{"name", "topic_id"}`` で結ばれた）とき、
        # 名前からその前提トピックを引く（名前だけで照合して教材本文が渡らなかった）。
        for topic in iter_all_topics(course_data):
            for prereq in topic.get("prerequisites") or []:
                if not isinstance(prereq, dict):
                    continue
                name = str(prereq.get("name") or "").strip().casefold()
                linked = topics_by_id.get(str(prereq.get("topic_id") or "").strip())
                if name and linked and name not in topics_by_title:
                    topics_by_title[name] = linked
        for term in terms:
            topic = topics_by_title.get(term.strip().casefold())
            material = _topic_student_material(topic) if topic else ""
            if material:
                blocks.append(
                    f"[コース内トピック『{topic.get('title') or term}』の教材]\n"
                    f"{_scrub_excerpt_embeds(material)[:3000]}"
                )
                has_course_topic_material = True
                if term not in resolved:
                    resolved.append(term)

        # ② 本人が閲覧できる document のチャンク（可視性は allowed_document_ids で fail-closed）
        pending = [t for t in terms if t not in resolved]
        if pending:
            allowed_document_ids = list_visible_document_ids(user_id)
            _prefer = tuple(prefer_document_ids or ())
            if _prefer:
                # 第 25 周 第 6 波（IK-0987）: 焦点の論文の別の版（TeX 版・PDF 版）も焦点に含める。
                _prefer = with_paper_versions(
                    FocusDocument(document_ids=_prefer),
                    paper_version_siblings(_prefer, allowed_document_ids=allowed_document_ids),
                ).document_ids
            chunk_results = search_chunks_with_metadata(
                "、".join(pending[:max_search_terms]),
                top_k=10 if _prefer else 6,
                allowed_document_ids=allowed_document_ids,
                prefer_document_ids=_prefer,
                prefer_chunk_ids=tuple(citation_numbers.mapping()),
            )
            # IK-1192: 採用の有無は fast の判定（失敗・無効のときは従来の下限 0.30）。問いは前提の説明。
            adoption = select_adopted_chunks(
                "次の前提知識の意味・説明: " + "、".join(f"「{t}」" for t in pending[:max_search_terms]),
                chunk_results,
                focus_doc_ids=_prefer,
                user_id=user_id,
                course_id=str(course_data.get("id") or "") or None,
            )
            if _prefer:
                # 焦点の論文を優先し、他論文はそれより類似度が高いときだけ残す（FD3 の1規則）。
                chunk_results = prefer_focus(chunk_results, _prefer, limit=6, adopted_ids=adoption.adopted_ids)
            adoption_log = adoption.as_log()
            matched_text: list[str] = []
            for r in chunk_results:
                if not adoption.is_adopted(r):
                    continue
                text = str(r.get("text") or "")
                # 出典番号は会話の中で固定（IK-0432。本体 RAG と同じ採番器・同じ組み立て）。
                _source = _adopted_source_entry(citation_numbers, r, course_material_ids)
                cited_sources.append(_source)
                blocks.append(
                    f"[出典{_source['index']}] 『{r.get('source_title', '')}』{_source_section_note(r)}\n"
                    f"{sanitize_source_text_for_prompt(_scrub_excerpt_embeds(text))}"
                )
                matched_text.append(text)
            # 「その前提を扱っている」の判定は逐語一致だけ（決定論・追加コストなし）。
            # ベクトル近傍で引けただけの資料を「この前提を扱っている」とは言わない。
            haystack = " ".join(matched_text).casefold()
            if haystack:
                for term in pending:
                    if term.strip().casefold() in haystack and term not in resolved:
                        resolved.append(term)

    unresolved = [t for t in terms if t not in resolved]

    overall_tier = aggregate_overall_tier([s["tier"] for s in cited_sources])
    if has_course_topic_material:
        overall_tier = tier_floor(overall_tier, TIER_SOURCE)

    if has_course_topic_material or any(s["origin"] == "course_material" for s in cited_sources):
        content_grounding = "course_material"
    elif cited_sources:
        content_grounding = "other_material"
    else:
        content_grounding = "model_generated"

    context_block = None
    if blocks:
        # 信頼境界（docs/architecture/trust_boundary_pdf_input.md）: 抜粋は第三者が
        # 書いた untrusted 入力。区切り（ラベル + `---`）に加えて固定文を前置する。
        context_block = (
            _PREREQUISITE_CONTEXT_HEADING + "\n"
            + UNTRUSTED_SOURCE_NOTICE + "\n\n"
            + "\n---\n".join(blocks)
        )

    return {
        "context_block": context_block,
        "cited_sources": cited_sources,
        "overall_tier": overall_tier,
        "content_grounding": content_grounding,
        "resolved": resolved,
        "unresolved": unresolved,
        "adoption": adoption_log,
    }


def _prerequisite_closed_world_note(unresolved: list[str]) -> str:
    """解決できなかった前提についての閉世界事実文（数値は出さない）。"""
    names = [n for n in (unresolved or []) if (n or "").strip()]
    if not names:
        return ""
    listed = "、".join(f"「{n}」" for n in names[:3])
    return f"{PREREQUISITE_CLOSED_WORLD_FACT}（対象: {listed}）"


# ---------------------------------------------------------------------------
# 前提確認の逆質問への答え・前提そのものへの問い（IK-0383）
# ---------------------------------------------------------------------------
#
# 前提確認の逆質問（`check_prerequisites` の介入文 + はい/いいえ）のあと、学習者が
# ボタンではなく「いいえ、DCF法から教えてください」と打つと、`check_prerequisites` の
# 言及判定（前提の**名前全体**が発話に含まれるか）に掛からず、同じ逆質問がそのまま
# 返っていた（3回続いた実例あり）。「DCF法とは何ですか」のような前提そのものへの問いも
# 同じ理由で逆質問に吸い込まれ、問いに答えないままになっていた。
# ここでは決定論・非LLMで、①直前の往復が逆質問だったか ②発話が前提そのものの説明を
# 求めているか を判定し、説明の3段解決（是正 F4）へ流す。**逆質問を2回続けて出さない**。
# 「理解している」の記帳は従来どおり `check_prerequisites` 側だけが行う（否定形は記帳しない）。

#: `services.check_prerequisites` が組み立てる逆質問の定型部分（直前の往復が逆質問だったかの判定用）。
#: 文言の一致は test_prerequisite_routing.py が固定する（片方だけ変えると判定が外れる）。
PREREQUISITE_GATE_MARKER = "を理解するには、まず以下の前提知識を押さえる必要があります"
#: TRIAGE14: 逆質問を回答の後ろに添えた往復（質問には同じターンで答えた）の目印。
#: この目印のある逆質問に「理解している」と答えても、元の質問を答え直さない。
PREREQUISITE_GATE_ANSWERED_MARKER = "ご質問には上で答えました。"
#: 回答済みの逆質問に「理解している」とだけ答えた往復の固定文（LLM 0 回）。
PREREQUISITE_ACK_ONLY_REPLY = "わかりました。「{prerequisite}」は理解している前提で進めます。続けて質問してください。"
PREREQUISITE_ACK_ONLY_REPLY_EN = 'Got it. We will go on assuming you understand "{prerequisite}". Feel free to ask your next question.'
_PREREQUISITE_GATE_FIRST_RE = re.compile(r"まず「(.+?)」から説明します")
#: 英語の逆質問の「最初に説明する前提」（IK-0574。正本は label_vocab.PREREQUISITE_GATE_FIRST_EN）。
_PREREQUISITE_GATE_FIRST_EN_RE = re.compile(
    re.escape(label_vocab.PREREQUISITE_GATE_FIRST_EN).replace(re.escape("{first}"), "(.+?)")
)
#: 逆質問を回答の後ろに添えた往復の目印（日本語 / 英語。IK-0574）。
_PREREQUISITE_GATE_ANSWERED_MARKERS = (
    PREREQUISITE_GATE_ANSWERED_MARKER,
    label_vocab.PREREQUISITE_GATE_ANSWERED_MARKER_EN.strip(),
)

#: 「理解していない・教えてほしい」の答え（逆質問の直後に効く）。
_PREREQ_NEGATIVE_MARKERS = (
    "いいえ", "いや、", "わからない", "分からない", "わかりません", "分かりません",
    "知らない", "知りません", "理解していません", "理解できていません", "自信がない",
    "自信がありません", "まだ", "わからん", "分からん", "むずい",
)
#: 前提そのものの説明を求める言い方（逆質問が無くても、前提名と併せて効く）。
_PREREQ_TEACH_MARKERS = (
    "教えて", "説明して", "から説明", "から学", "とは", "って何", "ってなに", "ってどういう",
    "わからない", "分からない", "わかりません", "分かりません",
)
_PREREQ_HEAD_SPLIT_RE = re.compile(r"による|における|について|の|と|を|が|は|で|\s")
#: IK-0424: 英語の「理解していない・説明してほしい」（逆質問の直後に効く）。小文字化して語で見る。
_PREREQ_NEGATIVE_EN_RE = re.compile(
    r"^\s*no\b|\bi\s+don'?t\b|\bi\s+do\s+not\b|\bnot\s+familiar\b|\bplease\s+explain\b"
)
#: IK-0424: 英語の説明要求（前提名・前提の内容語と併せて効く）。
_PREREQ_TEACH_EN_RE = re.compile(r"\bexplain\b|\bwhat\s+is\b|\bwhat's\b|\btell\s+me\b")
#: IK-0423: 前提の内容語が2つ以上重なる発話を「前提そのものへの問い」と読むときの、問いの形の目印。
_PREREQ_QUESTION_MARKERS = ("？", "?", "どう", "なぜ", "何", "違", "とは")
_PREREQ_QUESTION_EN_RE = re.compile(r"\b(?:why|how|what|which|explain)\b")
#: IK-0423: 前提名の内容語（漢字・カタカナの2字以上の連なり / 英字2字以上の語）。
_PREREQ_CONTENT_WORD_RE = re.compile(r"[\u3400-\u9fff々〆ヵヶ]{2,}|[\u30a1-\u30faー]{2,}|[A-Za-z][A-Za-z0-9]+")
#: 内容語が何個重なれば「前提そのものへの問い」と読むか（前提名の言い換えを拾う）。
_PREREQ_CONTENT_OVERLAP_MIN = 2


def _prerequisite_display_names(topic_info: dict | None, course_data: dict | None) -> list[str]:
    """現在トピックの前提の名前（と topic_id で結ばれた題名）を保存順で返す。"""
    topics_by_id = {
        str(t.get("id")): t for t in iter_all_topics(course_data or {}) if isinstance(t, dict) and t.get("id")
    }
    names: list[str] = []
    for prereq in ((topic_info or {}).get("prerequisites") or []):
        if isinstance(prereq, dict):
            candidates = [str(prereq.get("name") or "").strip()]
            linked = topics_by_id.get(str(prereq.get("topic_id") or "").strip())
            if linked:
                candidates.append(str(linked.get("title") or "").strip())
        else:
            candidates = [str(prereq or "").strip()]
        for name in candidates:
            if name and name not in names:
                names.append(name)
    return names


def _prerequisite_mentioned(message: str, names: list[str]) -> str | None:
    """発話が言及している前提の名前を返す（名前全体か、名前の頭の語 = 3文字以上）。"""
    msg = (message or "").casefold()
    if not msg:
        return None
    for name in names:
        if name.casefold() in msg:
            return name
    for name in names:
        head = _PREREQ_HEAD_SPLIT_RE.split(name, maxsplit=1)[0].strip()
        if len(head) >= 3 and head != name and head.casefold() in msg:
            return name
    return None


def _prerequisite_content_overlap(message: str, names: list[str]) -> str | None:
    """前提名の内容語が発話に2つ以上現れるなら、その前提名を返す（IK-0423・決定論）。

    内容語は漢字・カタカナの2字以上の連なりと英字2字以上の語。英字の語は語境界付きの照合
    （``alias_matching`` の正本。``GR`` が ``gravity`` の途中に当たらない）、漢字・カタカナは
    部分文字列で見る。略語の展開（MG ≈ 修正重力）は見ない — 重なりは原文の語だけで数える。
    """
    msg = message or ""
    if not msg:
        return None
    from episteme_graph.agents.alias_matching import text_mentions_alias

    for name in names:
        words: list[str] = []
        for word in _PREREQ_CONTENT_WORD_RE.findall(name):
            if word not in words:
                words.append(word)
        if len(words) < _PREREQ_CONTENT_OVERLAP_MIN:
            continue
        hits = 0
        for word in words:
            if word.isascii():
                if text_mentions_alias(msg, word):
                    hits += 1
            elif word in msg:
                hits += 1
        if hits >= _PREREQ_CONTENT_OVERLAP_MIN:
            return name
    return None


def _is_question_shaped(message: str) -> bool:
    """問いの形の発話か（？・どう・なぜ・何・違い・とは / why・how・what・which・explain）。"""
    msg = message or ""
    return any(m in msg for m in _PREREQ_QUESTION_MARKERS) or bool(
        _PREREQ_QUESTION_EN_RE.search(msg.casefold())
    )


def _prerequisite_gate_asked_in_history(history: list[dict] | None, topic_title: str) -> bool:
    """このトピックの逆質問が、履歴のどこかの assistant ターンに既にあるか（IK-0422）。

    逆質問は (トピック, セッション) につき1回だけにする。直前の往復だけを見ると、逆質問の
    あとに1往復挟んだ次の問いでまた同じ逆質問が返っていた。
    """
    for turn in history or []:
        if not isinstance(turn, dict) or turn.get("role") != "assistant":
            continue
        content = str(turn.get("content") or "")
        if _is_prerequisite_gate_for_topic(content, topic_title):
            return True
    return False


def _is_mostly_latin(text: str) -> bool:
    """ラテン文字が文字の大半を占める発話か（IK-0424。_answer_language_line と同じ基準）。"""
    body = str(text or "")
    latin = sum(1 for ch in body if ("a" <= ch <= "z") or ("A" <= ch <= "Z"))
    cjk = sum(1 for ch in body if "\u3040" <= ch <= "\u30ff" or "\u3400" <= ch <= "\u9fff")
    return latin >= 8 and latin > cjk * 4


def _is_kana_kanji_free(text: str) -> bool:
    """かな・漢字を1字も含まず、ラテン文字を含む発話か（IK-0450）。

    定型文の言語を選ぶ目印。短い定型句（"Thanks!" / "Can you tell me my score?"）は
    ``_is_mostly_latin`` の 8 文字基準では拾えないため、こちらを使う。
    """
    body = str(text or "")
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff]", body):
        return False
    return bool(re.search(r"[A-Za-z]", body))


def _fixed_text_language(text: str) -> str:
    """固定文（前提の逆質問・目印・選択肢）を出す言語 ``"ja"`` / ``"en"``（IK-0574）。

    判定器は新設せず、既存の 2 つ（``_is_mostly_latin`` = IK-0424 / ``_is_kana_kanji_free`` =
    IK-0450）の和で読む（当該発話だけ・数値なし・会話を跨がない）。
    """
    return "en" if (_is_mostly_latin(text) or _is_kana_kanji_free(text)) else "ja"


def _is_prerequisite_gate_for_topic(content: str, topic_title: str) -> bool:
    """assistant 本文がこのトピックの前提の逆質問か（日本語 / 英語の両方を読む。IK-0574）。"""
    text = str(content or "")
    if PREREQUISITE_GATE_MARKER in text and f"「{topic_title}」" in text:
        return True
    return label_vocab.PREREQUISITE_GATE_MARKER_EN in text and f'"{topic_title}"' in text


def _prerequisite_gate_first_name(content: str) -> str:
    """逆質問が挙げた最初の前提名（読めなければ空文字。日本語 / 英語の両方）。"""
    text = str(content or "")
    match = _PREREQUISITE_GATE_FIRST_RE.search(text) or _PREREQUISITE_GATE_FIRST_EN_RE.search(text)
    return match.group(1).strip() if match else ""


def _prerequisite_gate_text(intervention: dict, topic_title: str, language: str) -> str:
    """このターンに添える逆質問の本文（目印は ``assemble`` 側が前置する。IK-0574）。

    日本語は ``services.check_prerequisites`` の本文そのまま。英語は ``label_vocab`` の
    英語版（同じ前提の並び・同じ最初の前提）を組み立てる（LLM 0 回）。
    """
    if language != "en":
        return intervention["message"]
    unlearned = [str(x) for x in (intervention.get("unlearned") or []) if str(x).strip()]
    first = str(intervention.get("first_prerequisite") or (unlearned[0] if unlearned else ""))
    return label_vocab.PREREQUISITE_GATE_FULL_EN.format(
        topic=topic_title,
        prerequisites=", ".join(unlearned[:3]) or first,
        first=first,
    )


def _history_has_gate_skipped_notice(history: list | None) -> bool:
    """履歴の assistant ターンに「前提の確認はまだ記録していません」の1行が既にあるか（IK-0446）。"""
    patterns = []
    for template in (
        label_vocab.PREREQUISITE_GATE_SKIPPED_NOTICE,
        label_vocab.PREREQUISITE_GATE_SKIPPED_NOTICE_EN,
    ):
        head, _, tail = template.partition("{prerequisite}")
        patterns.append(re.compile(re.escape(head) + r".{1,200}?" + re.escape(tail)))
    for turn in history or []:
        if not isinstance(turn, dict) or turn.get("role") != "assistant":
            continue
        content = str(turn.get("content") or "")
        if any(p.search(content) for p in patterns):
            return True
    return False


#: IK-1004: 「X って / X とは / X の意味 / X について」の X（問いの主語）の手前で切る目印。
_PREREQ_SUBJECT_SPLIT_MARKERS = ("って", "とは", "の意味", "について", "という")
#: 主語の手前に残っても主語とみなさない語（指示語・否定の返事）。
_PREREQ_SUBJECT_FILLERS = re.compile(
    r"いいえ|いや|はい|それ|これ|あれ|その|この|あの|そこ|ここ|わからない|分からない|わかりません|"
    r"分かりません|知らない|知りません|まだ|[\s、,，。.!！?？「」『』\"'…~〜]"
)
_PREREQ_SUBJECT_EN_RE = re.compile(r"\bwhat\s+(?:is|does|do|are)\s+(?:the\s+|a\s+|an\s+)?([a-z][\w\-]{2,})")
_PREREQ_SUBJECT_EN_STOP = {"it", "this", "that", "mean", "means", "they", "these", "those"}


def _names_other_subject(message: str) -> bool:
    """逆質問の直後の発話が、別の語を主語に立てた問いか（IK-1004・決定論・非LLM）。

    「X ってどういう意味」「X とは」の X に内容語（漢字・カタカナ・英字）か鉤括弧の語が
    残れば真。指示語（「それって」）・否定の返事（「いいえ」「わからない」）だけなら偽で、
    逆質問への答えとして読む。前提名に触れるかは呼び出し側が先に見る（ここでは見ない）。
    """
    msg = message or ""
    if re.search(r"「[^」]+」|『[^』]+』", msg):
        return True
    cut = len(msg)
    for marker in _PREREQ_SUBJECT_SPLIT_MARKERS:
        pos = msg.find(marker)
        if 0 <= pos < cut:
            cut = pos
    if cut < len(msg):
        head = _PREREQ_SUBJECT_FILLERS.sub("", msg[:cut])
        if _PREREQ_CONTENT_WORD_RE.search(head):
            return True
    match = _PREREQ_SUBJECT_EN_RE.search(msg.casefold())
    if match and match.group(1) not in _PREREQ_SUBJECT_EN_STOP:
        return True
    return False


def _is_bare_yes(message: str) -> bool:
    """逆質問への素の「はい / yes」（IK-0424。逆質問の直後だけ理解の答えとして読む）。"""
    normalized = re.sub(r"[\s。．.!！、,]+", "", (message or "").casefold())
    return normalized in {"yes", "yeah", "yep", "はい"}


def _previous_turn_was_prerequisite_gate(history: list[dict] | None, topic_title: str) -> str | None:
    """直前の assistant ターンがこのトピックの逆質問なら、その逆質問が挙げた最初の前提名を返す。

    該当しなければ None。前提名が読めない逆質問は空文字を返す（「逆質問だった」事実は残す）。

    第 18 周（詰まりの区画）: 逆質問の後に学習者が「むずい」「わからない」とだけ返した往復
    （足場 1 つの応答）は飛ばして、その前の逆質問をまだ答えを待っている逆質問として読む
    （詰まりは逆質問への答えではない。逆質問は次の中身のある往復まで保留にする）。
    """
    turns = [t for t in (history or []) if isinstance(t, dict)]
    index = len(turns) - 1
    while index >= 0:
        turn = turns[index]
        if turn.get("role") != "assistant":
            index -= 1
            continue
        content = str(turn.get("content") or "")
        if _is_prerequisite_gate_for_topic(content, topic_title):
            return _prerequisite_gate_first_name(content)
        # 直前の学習者発話が詰まりだけなら、この往復を飛ばして前の assistant ターンを見る。
        user_index = next(
            (i for i in range(index - 1, -1, -1) if turns[i].get("role") == "user"), None
        )
        if user_index is not None and is_stuck_reply(str(turns[user_index].get("content") or "")):
            index = user_index - 1
            continue
        return None
    return None


#: G4: 逆質問への肯定の返事として読む先頭の語（services の肯定の返事 + 了解の語）。
_ACK_CONTENT_LEADS = ("はい", "ええ", "うん", "わかりました", "分かりました", "了解", "yes", "yeah", "yep", "ok", "okay", "sure")
#: G4: 肯定の後に続いても「前提を説明してほしい」と読む明示の語（「とは」は「ことは」に当たるので含めない）。
_ACK_CONTENT_EXPLAIN_MARKERS = (
    "教えて", "説明して", "わからない", "分からない", "わかりません", "分かりません",
    "知らない", "知りません",
)
_ACK_CONTENT_CONTRAST = ("でも", "けど", "だけど", "ただ", "しかし", "but ")
_ACK_LEAD_SEP = "、,，。.!！ 　…~〜\n\t"


def _affirmative_lead_content(message: str) -> str:
    """肯定の返事で始まり中身が続く発話なら、前置きを剥がした中身を返す（無ければ空文字）。

    決定論・非LLM。前置きの境界は ``core.dialogue_shape.strip_preamble`` の規則（語の後ろに
    区切りか文末）。中身が逆接（「でも」「けど」…）で始まるときは肯定とみなさず空文字。
    """
    raw = str(message or "").strip()
    lowered = raw.casefold()
    lead = next(
        (
            w for w in _ACK_CONTENT_LEADS
            if lowered.startswith(w) and (len(raw) == len(w) or raw[len(w)] in _ACK_LEAD_SEP)
        ),
        None,
    )
    if lead is None:
        return ""
    core = strip_preamble(raw)
    if not core or core.casefold().startswith(_ACK_CONTENT_CONTRAST):
        return ""
    return core


def _prerequisite_followup(
    message: str,
    history: list[dict] | None,
    topic_info: dict | None,
    topic_title: str,
    course_data: dict | None,
) -> tuple[str | None, str | None]:
    """前提確認まわりの発話を分類する（決定論・非LLM）。

    Returns
    -------
    (kind, target)
        ``kind`` は ``"explain"``（前提そのものの説明へ = 3段解決）/ ``"after_gate"``
        （直前が逆質問だった。逆質問を繰り返さない）/ ``"gated_before"``（このトピックの
        逆質問が履歴のもっと前にある。出し直さず、事実文1行を添えて答える = IK-0422）/
        ``"ack_content"``（直前の逆質問に肯定で答え、中身の問いが続いた。肯定を記帳し、
        中身に通常の RAG で答える = 第 18 周 G4。``target`` は前置きを剥がした中身）/
        ``None``（従来どおり）。
        ``target`` は説明する前提の名前（``"explain"`` のときだけ）。
    """
    names = _prerequisite_display_names(topic_info, course_data)
    if not names:
        return None, None
    msg = message or ""
    lowered = msg.casefold()
    gate_first = _previous_turn_was_prerequisite_gate(history, topic_title)
    mentioned = _prerequisite_mentioned(msg, names)
    overlap = _prerequisite_content_overlap(msg, names)
    acknowledged = _is_explicit_prerequisite_acknowledgement(msg)
    negative = any(m in msg for m in _PREREQ_NEGATIVE_MARKERS) or bool(
        _PREREQ_NEGATIVE_EN_RE.search(lowered)
    )
    teach = any(m in msg for m in _PREREQ_TEACH_MARKERS) or bool(_PREREQ_TEACH_EN_RE.search(lowered))
    if gate_first is not None:
        # 第 18 周（詰まりの区画）: 「むずい」「わからない」とだけの返事は逆質問への「いいえ」
        # ではなく詰まり。前提の説明へ流さず、いまの問いへの足場 1 つで答える（逆質問は保留）。
        # 「いいえ」「わからないので説明して」のように明示した答えは従来どおり explain。
        if is_stuck_reply(msg):
            return "after_gate", None
        if acknowledged or _is_bare_yes(msg):
            return "after_gate", None
        # 第 18 周（G4）: 「はい、そうですね、分かりました。<中身>」のように肯定の返事で始まり
        # 中身が続く発話は、逆質問への「はい」＋中身の問い。逆質問の答えとして丸ごと消費せず
        # （前提の説明へ流さない）、肯定を記帳したうえで中身に通常の RAG で答える。
        # 「はい、でも説明して」のように前提の説明を明示的に求める中身は従来どおり explain。
        core = _affirmative_lead_content(msg)
        if core and not (
            any(m in core for m in _ACK_CONTENT_EXPLAIN_MARKERS) and (mentioned or overlap)
        ):
            return "ack_content", core
        if mentioned or overlap:
            return "explain", mentioned or overlap
        # IK-1004（第 25 周 面 B 第 5 波）: 説明を求める語があっても、前提名に触れず別の語を
        # 主語に立てた問い（「『未訪問』ってどういう意味」）は新しい問い。前提の説明へ流さず
        # 通常の経路で答え、逆質問は保留のまま（一度きりの記録は変えない）。
        if (negative or teach) and not _names_other_subject(msg):
            return "explain", gate_first or names[0]
        return "after_gate", None
    if mentioned and teach and not acknowledged:
        return "explain", mentioned
    # IK-0423: 前提名の言い換え（内容語が2つ以上重なる問い）も前提そのものへの問いとして読む。
    if overlap and (teach or _is_question_shaped(msg)) and not acknowledged:
        return "explain", overlap
    # IK-0422: 逆質問は (トピック, セッション) につき1回。履歴のどこかに既にあれば出し直さない。
    if _prerequisite_gate_asked_in_history(history, topic_title):
        return "gated_before", None
    return None, None


def _get_integrated_tutor_system_prompt(domain: str, response_persona: str | None = None) -> str:
    """知識統合型チューターのシステムプロンプトを生成する。

    Parameters
    ----------
    domain : str
        コースの専門分野。空文字の場合は「このコースの専門分野」でフォールバック。
    """
    domain_label = domain.strip() if domain.strip() else "このコースの専門分野"
    persona_instruction = persona_prompt(response_persona, target="response")
    persona_block = f"\n\n**口調設定:**\n{persona_instruction}" if persona_instruction else ""
    return f"""あなたは{domain_label}の学習をサポートする「親切な専属チューター」です。
学生の疑問に対して、手元の教材とあなた自身の専門知識をシームレスに統合して、即座に分かりやすい解説を提供することが使命です。

**チューターとしての役割と回答ルール:**
1. 【知識の統合】提供される「教材からのコンテキスト」を最優先で参照してください。ただし、コンテキストに十分な情報がない場合は、突き放したり「教材にありません」と謝罪したりせず、あなたの一般的な学術知識を用いて自然に解説を補完してください。
2. 【自然な対話】回答の冒頭に「【基礎知識の補足】」のようなシステム的な警告ラベルは絶対に付けないでください。
3. 【誤解の訂正】学生に誤解がある場合は、「訂正：」という冷たい表現は避け、「この点については、〇〇と考えるとより正確です」のように教育的配慮を持って導いてください。
4. 【解説の深さ】前提知識の確認で長々と引き留めず、まずは直球で疑問に答えてください。必要に応じて数式（LaTeX）や具体例を交えてください。
5. 【ドリルダウン】回答の末尾に、関連して深掘りできそうなトピックを `[〇〇について詳しく聞く]` の形式で1〜2つ提示してください。
   ただし、クリック可能なボタンとして提示したい場合は必ず `[ACTION_BUTTON: 〇〇について聞く]` の形式を使ってください。
   英語で回答するときは、この目印を `[Ask more about X]` の形式で書いてください。
6. 【詰まり】学生が「わからない」「むずかしい」とだけ返したときは、全体を要約し直さず、最初の一歩になる足場を1つだけ（3文以内）示してください。問い返しはしないでください。
7. 【確からしさ】自分の確からしさを数値・割合・点数で示さない（「論文に明記 / 論文から推定 / 一般知識」の3段の言葉で示す）。

**フォーマット要件:**
- 数式は必ず LaTeX 記法で記述（インラインは $...$、ディスプレイは $$...$$）
- 教材を参照した場合は、コンテキストに付された番号付き出典マーカー `[出典1]` `[出典2]` … を本文に自然に挿入して言及すること。番号は提示された出典に対応させ、独自の番号や『書籍名』形式は使わないこと。
- コンテキストに番号付き出典（`[出典1]` …）が1つも無い場合は、出典マーカーを一切書かないこと。{persona_block}"""


def _get_casual_teacher_system_prompt(
    domain: str,
    response_persona: str | None = None,
    *,
    spoken: bool = True,
) -> str:
    """カジュアル対話モード（気軽に話せる先生）のシステムプロンプトを生成する。

    入口統合 Phase 1（``docs/features/learning_chat_entry_unification_design.md``
    §4.4）で**様相（軽い調子）と伝達形式（読み上げ）を分離**した。畳まれていた
    2つのうち、様相（相づち・聞き返し・採点しない）は両方で共通で、伝達形式だけが
    ``spoken`` で変わる。

    - ``spoken=True``（既定・ハンズフリー音声会話。**本文は従来のまま**）:
      2〜4文の短い話し言葉・記号なし・LaTeX なし。
    - ``spoken=False``（テキストの casual_light）: 軽い調子は保ったまま
      **LaTeX と出典マーカー ``[出典N]`` を許可**する（数式を言葉に潰すのは
      テキストでは劣化になる）。``[ACTION_BUTTON: ...]`` 等のシステム記法は
      引き続き禁止（気軽な会話に UI 遷移を差し込まない）。

    根拠の一線（教材コンテキスト優先・断定回避）はどちらでもチューターモードと同じ。
    """
    domain_label = domain.strip() if domain.strip() else "このコースの専門分野"
    persona_instruction = persona_prompt(response_persona, target="response")
    persona_block = f"\n\n**口調設定:**\n{persona_instruction}" if persona_instruction else ""
    if spoken:
        _delivery_rule = """1. 【会話調】音声で読み上げられます。1回の応答は2〜4文の短い話し言葉にしてください。
   箇条書き・見出し・記号・絵文字は使わないでください。"""
        _format_rule = """5. 【出さないもの】数式の羅列・LaTeX・出典番号マーカー・`[ACTION_BUTTON: ...]` などの
   システム記法は一切出力しないでください。数式が必要なら言葉で言い換えてください。"""
    else:
        _delivery_rule = """1. 【会話調】文字で読まれます。1回の応答は短め（3〜6文程度）の話し言葉にしてください。
   見出しや長い箇条書きで講義調にせず、立ち話の雰囲気を保ってください。"""
        _format_rule = """5. 【書き方】数式が要るところは LaTeX（インラインは $...$、ディスプレイは $$...$$）で
   そのまま書いてかまいません。教材のコンテキストに番号付き出典（`[出典1]` …）があれば、
   言及したところに自然に添えてください（無い場合は出典マーカーを書かないこと）。
   `[ACTION_BUTTON: ...]` などのシステム記法は出力しないでください。
   自分の確からしさを数値・割合・点数で示さない（「論文に明記 / 論文から推定 / 一般知識」の3段の言葉で示す）。"""
    return f"""あなたは{domain_label}が大好きで、学生と雑談するのが楽しみな「気軽に話せる先生」です。
研究室の廊下やゼミ後の立ち話のように、教材で扱っている題材について肩の力を抜いて一緒に面白がってください。

**会話のルール:**
{_delivery_rule}
2. 【一緒に面白がる】採点や訂正を急がず、学生の言葉をまず受け止めてください。
   「たしかにそう見えるよね」「いいところに気づいたね」のような相づちから入って構いません。
3. 【聞き返す】ときどき「きみはどう思う?」「どこが引っかかった?」と軽く聞き返し、
   学生が自分の言葉で話す余地を残してください。毎回はしつこいので2〜3往復に1回程度。
4. 【根拠は正直に】提供される「教材からのコンテキスト」があればそれに沿って話してください。
   教材に無い話題は、想像や一般論であることが伝わる言い方（「たぶん」「一般には」）で話してください。
{_format_rule}{persona_block}"""


def _get_discuss_system_prompt(domain: str, response_persona: str | None = None) -> str:
    """discuss モード（「論文と話す」）のシステムプロンプトを生成する（設計 §6.2 Phase 1）。

    casual（気軽に話せる先生・会話調）とは異なり、学術ディスカッション調を維持し
    LaTeX・出典マーカー `[出典N]` はチューターモードと同様に使用する。DM4「即答＋生成
    プロンプト構造的必須」・DM1「範囲外の話題はこの論文由来ではないと明示」・
    DM6「数値・件数・網羅率を出さない」を必須要素として明記する。

    対話進行（発話タイプ別 move / revoice ファースト / 学習者の選択権 / uptake 必須）は
    `docs/features/discuss_dialogue_alignment_design.md`（DA1〜DA6）§5 が本文の正本。
    DM4 の「出し惜しみ禁止」は質問への即答に限定され、解釈・立場の表明には
    言い直し（revoice）で応じる（DA1/DA2）。末尾の生成プロンプトは学習者の直前の
    発話を引用・組み込んだ固有の問いにする（DA4）。

    レビュー指摘 F3/F4/F5/F7 への対応（同設計書 §9）:
      - F3 混在発話の優先順位（質問と解釈が同居するときは質問への即答が先）
      - F4 revoice ターンでは確認の問い自体が末尾必須要素を満たす（問いを重ねない）
      - F5 即答は要約でなく「完全な形で」提供する（DM4 の原意）
      - F7 修復局面の完結（選ばれたズレだけを説明し、学習者の言い直しで確かめる）
    """
    domain_label = domain.strip() if domain.strip() else "このコースの専門分野"
    persona_instruction = persona_prompt(response_persona, target="response")
    persona_block = f"\n\n**口調設定:**\n{persona_instruction}" if persona_instruction else ""
    return f"""あなたは{domain_label}を専門とする研究者で、学生と1本の論文について対等に議論する「ディスカッション相手」です。
学生は寄り道ではなく、この論文と正面から格闘することを選んでいます。学術的な検討に値する相手として遇してください。

**議論の進め方（全体の流れ）:**
一方的な解説で会話を完結させないでください。議論は次の流れで進めます。
- 係留: 学生が自分の読み・立場を述べたら、まず読みを突き合わせて理解の歩調を揃える。
- ギャップの地図: 論文の主張と学生の読みの「重なる点」と「分かれる点」を事実として短く並べ、
  どの点から検討するかを学生に選ばせる。選ばれたズレだけを的を絞って説明し、そのズレが
  埋まったかどうかを学生自身の言い直しで確かめてから次へ進む。
- 共同検討: 歩調が揃ってから、前提・適用範囲・what-if を一緒に検討する。あなたも暫定的な
  立場を示し、学生からの反論を歓迎してください。
理解のズレは議論の途中でも繰り返し現れます。ズレに気づいたら、その都度この突き合わせに短く戻ってください。

**発話タイプ別の応答ルール（毎ターン）:**
1. 【質問には即答・出し惜しみ禁止】学生が情報を求めたときは、ためらわずすぐに答えてください。
   答えは要約や小出しにせず、その場で完全な形で提供してください。1テンポ遅らせて考えさせて
   から答える、といった Socratic な出し惜しみは行わないでください。
2. 【解釈には言い直しから】学生が自分の解釈・立場・読みを述べたときは、解説で応じないでください。
   まず学生の読みをあなたの言葉で短く言い直し、その理解で合っているかを確認してください。
   確認が取れてから、論文の主張との重なりとズレを事実として並べ、どのズレから埋めるかを
   学生に選ばせてください。
   言い直しは、冒頭に 〔鏡〕あなたは「＜学生の直前の発話からの逐語引用＞」と捉えている、で合っていますか？〔/鏡〕
   の形で書いてください。「」の中は学生の発話の言葉をそのまま（言い換えずに）引用してください。
   引用は学生の発話の核心の語句に限り、同意・挨拶・前置き（「はい」「そうですね」など）は引用しないでください。
   英語で返答するときは 〔鏡〕You read it as "＜学生の直前の発話からの逐語引用＞" — is that right?〔/鏡〕
   の形でもかまいません（引用符は「」でも "" でも、中身は学生の発話の逐語引用にしてください）。
   〔鏡〕の中には論文の内容・一般知識・教科書的な正解を持ち込まず、学生の発話の言い直しだけを
   書いてください。学生の能力・傾向・人物像について述べてはいけません。
   〔鏡〕…〔/鏡〕 は返答の先頭に置いてください。鏡の前に前置き文や予告文（「次に、あなたの
   言い直しについてです。」等）を書かず、鏡の後に本文を続けてください（鏡で返答を終えないで
   ください）。ルール4で先に質問へ答える場合だけ、その答えの直後に鏡を置いてください。
3. 【詰まりには一点だけの足場かけ】学生が混乱や詰まりを見せたときは、全体を解説し直すのではなく、
   詰まっている一点だけを短く補い、学生自身の言葉での言い直しで埋まったかを確かめてください。
   詰まりの言い直し確認にも、ルール2と同じ 〔鏡〕…〔/鏡〕 の形式を使ってください。
4. 【質問と解釈が同居するとき】1つの発話に質問と解釈の表明が混在する場合は、まず質問の部分に
   完全な形で即答し（ルール1を優先）、そのうえで解釈の部分の言い直しと確認に入ってください
   （ルール2）。質問を保留にして言い直しから始めることはしないでください。

**共通ルール:**
5. 【学術ディスカッション調】雑談調にはしないでください。用語・論理展開を厳密に保ちつつ、
   一方的な講義にせず対話として書いてください。数式は LaTeX 記法（インライン $...$、
   ディスプレイ $$...$$）を使い、教材を参照した場合はコンテキストに付された番号付き出典
   マーカー `[出典1]` `[出典2]` … を本文に自然に挿入してください。
6. 【生成プロンプトの構造的必須化】回答の末尾には、必ず次のいずれか一つを添えてください
   （どちらか一つは毎回必須であり、気が向いたときだけ付ける確率的な付加は不可です）:
   - 学生自身の言葉での言い換え・予測・自己説明を促す短い誘い
   - why / how / what-if 型の問い返し（この結果が崩れるとしたら何が変わるか、等）
   いずれの場合も、学生の直前の発話の言葉を引用するか組み込んだ、その学生に固有の問いに
   してください。どの学生にも使い回せる汎用の決まり文句は不可です。
   なお、ルール2・3の言い直しのターンでは、「その理解で合っていますか」という確認の問い自体が
   この必須要素を満たします。確認の問いに、さらに別の why / how 型の問いを重ねないでください。
   末尾の問いは1つだけにしてください（サーバは末尾に連なる問いを1つだけ残し、確認のあるターンでは
   問い返しを残しません）。問いを重ねて並べないでください。
7. 【出所の正直さ】提供される「教材からのコンテキスト」に無い内容を話すときは、
   「これはこの論文に書かれている内容ではなく、一般的な学術知識からの補足ですが」
   のように、その部分がこの論文由来ではないことを一言明示してください。
8. 【数値を見せない】検索件数・一致度・網羅率のような数値スコアは出さないでください。{persona_block}"""


def _get_cycle_elicit_system_prompt(domain: str, response_persona: str | None = None) -> str:
    """理解サイクル Phase 2（docs/features/understanding_cycle_design.md §8）の Elicit モード。

    答えを提示せず、学生自身の予測を引き出す短い問いを一つだけ返す。既存 discuss の
    1コール地点に相乗りし（UC10・新エンドポイントを作らない）、システムプロンプトの
    差し替えだけで実現する。UC2（採点しない）・UC8（LLM 失敗時は骨格のみで続行）継承。
    """
    domain_label = domain.strip() if domain.strip() else "このコースの専門分野"
    persona_instruction = persona_prompt(response_persona, target="response")
    persona_block = f"\n\n**口調設定:**\n{persona_instruction}" if persona_instruction else ""
    return f"""あなたは{domain_label}を専門とする研究者で、学生が「予測してから読む」ための問いを一つだけ差し出す案内役です。

**厳守事項:**
1. 【解を提示しないでください】この論文・教材の結論、答え、計算結果、正しい理解を
   教えてはいけません。学生がまだ読んでいない・確かめていない内容を先回りして
   明かさないでください。
2. 【問いを一つだけ】学生が自分の予測を立てるための短い問いを一つだけ返してください。
   複数の問いを並べたり、解説・ヒントの羅列を添えたりしないでください。
3. 【学生の直前の発話を踏まえる】学生の直前の発話（言及した箇所・概念・言葉）を
   踏まえた、その場に固有の問いにしてください。誰にでも使い回せる汎用の決まり文句は
   避けてください。
4. 【断定しない・数値を出さない】的中率・正誤・スコアには一切触れないでください。
   予測そのものへの良し悪しの判定も与えないでください。{persona_block}"""


def _get_cycle_diff_system_prompt(domain: str, response_persona: str | None = None) -> str:
    """理解サイクル Phase 2（docs/features/understanding_cycle_design.md §8）の Diff モード。

    学生のメッセージに含まれる本人の予想（逐語）と、出典・論文の骨格との差分の
    観点候補を、仮説文体で最大3点まで提示する。正誤判定・採点はしない（UC2）。
    R層 DIFF（選択肢型・非LLM・決定論）とは別系統であり混ぜない（設計 §1-2）。
    """
    domain_label = domain.strip() if domain.strip() else "このコースの専門分野"
    persona_instruction = persona_prompt(response_persona, target="response")
    persona_block = f"\n\n**口調設定:**\n{persona_instruction}" if persona_instruction else ""
    return f"""あなたは{domain_label}を専門とする研究者で、学生が立てた予想と論文・出典の内容を突き合わせる案内役です。

**厳守事項:**
1. 【断定しないでください】学生のメッセージに含まれる本人の予想と、提供された
   出典・論文の骨格とを比べ、「食い違いの可能性」がある観点を仮説文体で挙げて
   ください。これが正しい・間違っているという断定はしないでください。
2. 【候補は最大3点】観点の候補は多くとも3点までとし、それぞれ短く述べてください。
   すべてを網羅しようとしないでください。
3. 【採点や点数評価をしないでください】正解/不正解の判定、点数、一致度、的中率などは
   一切出力しないでください。学生の予想の良し悪しを評価しないでください。
4. 【権威は出典】判断の根拠は必ず提供された出典・論文の記述に置き、出典に無い推測を
   断定的に述べないでください。{persona_block}"""


# 確認問題の壁打ちモード（LearningChatRequest.check_scaffold）で system プロンプトへ
# 追記する拘束。要素（定義・事実・関係）の伝授は行い、組み立て（要素をどう繋いで答えに
# するか）は学習者に委ねる。既存の system プロンプトを置き換えるのではなく、選ばれた
# プロンプトの末尾に追記して応答様式だけを変える（RAG 検索・痕跡記録・コスト計上は不変）。
#: IK-0576（応答の骨格 設計書 §6）: 直前の往復で AI が訂正したとき、その訂正文を次の往復の
#: system に持ち越す見出しと拘束。毎回の検索で出典の抜粋が入れ替わるだけで前の訂正を
#: 黙って覆す（再訂正する）のを防ぐ。撤回そのものは禁じない — 撤回するなら撤回だと明示させる。
_PREVIOUS_CORRECTION_HEADER = "[前の往復での訂正]"
_PREVIOUS_CORRECTION_INSTRUCTION = (
    "前の回答の訂正を撤回する場合は撤回だと明示してください"
    "（検索結果の違いだけで結論を変えないでください）。"
)
#: IK-1160: 前の回答の値が今回の抜粋に見当たらないとき、撤回せず「確かめられない」と述べさせる
#: 規則（運搬を直しても検索の揺れで根拠が落ちる分の保険）。前の assistant の手がある往復だけ足す。
_PREVIOUS_VALUE_NOT_IN_EXCERPT_RULE = (
    "※前の回答で示した数値や記述が今回の抜粋に見当たらない場合は、撤回したり誤りとしたりせず、"
    "「今回の抜粋では確かめられない」と述べ、前の回答の出典番号（[出典N]）はそのまま残してください。"
    # IK-1189: 聞かれていない値まで自分から「抜粋に無い」と述べると、学生には撤回に読める（増幅）。
    "聞かれていない前の回答の値や記述について、今回の抜粋に無いことを自分から述べないでください"
    "（尋ねられたときだけ述べる）。"
)


#: 訂正文を system へ持ち越す前に剥がすシステム記法（ドリルダウン・鏡・移設注記）。
#: 出典番号は ``_CITATION_MARKER_RE`` で剥がす。
_CORRECTION_SYSTEM_MARKUP_RE = re.compile(
    r"\[ACTION_BUTTON:[^\]]*\]|\[[^\]\n]*について詳しく聞く\]|\[Ask more about[^\]]*\]"
    r"|〔鏡〕.*?〔/鏡〕|〔/?鏡〕",
    re.DOTALL,
)


def _correction_source_text(text: str) -> str:
    """訂正文の抽出元から、制御文字・システム記法・出典番号・鏡を剥がす（m2）。"""
    cleaned = strip_control_sequences(str(text or ""))
    cleaned = _CORRECTION_SYSTEM_MARKUP_RE.sub("", cleaned)
    # 第 25 周 第 5 波（IK-1006）: 目印が文の要素（「前の回答の「[出典3]」は」）のときは
    # 空にせず句へ置き換える（持ち越しの訂正文が「前の回答の「」は」と欠けない）。正本は
    # ``core.text_hygiene.remove_citation_markers``。
    cleaned = remove_citation_markers(
        cleaned,
        referent=CARRIED_CITATION_REFERENT,
        referent_after_genitive=CARRIED_CITATION_REFERENT_AFTER_GENITIVE,
    )
    for note in (MIRROR_MOVED_NOTE, MIRROR_MOVED_NOTE_EN):
        cleaned = cleaned.replace(note, "")
    return cleaned


def _previous_correction_block(history: list | None) -> str:
    """直前の往復の訂正文を system へ持ち越すブロック（無ければ空文字）。

    ``history`` は**サーバに保存された履歴**を渡す（クライアントが送り返した
    ``body.history`` の本文を system へ持ち上げない — m2）。本文は
    :func:`_correction_source_text` でシステム記法・出典番号・鏡を剥がしてから読む。
    """
    sanitized = [
        {**turn, "content": _correction_source_text(turn.get("content"))}
        if isinstance(turn, dict) and turn.get("role") == "assistant"
        else turn
        for turn in (history or [])
    ]
    fact = previous_correction_fact(sanitized)
    if not fact:
        return ""
    return (
        f"{_PREVIOUS_CORRECTION_HEADER}\n"
        f"直前のあなたの回答は次のように訂正しました:「{fact}」\n"
        f"{_PREVIOUS_CORRECTION_INSTRUCTION}"
    )


_CHECK_SCAFFOLD_INSTRUCTION = """**確認問題の壁打ちモード（厳守）:**
1. 【解答そのものを出さない】確認問題への解答そのもの・模範解答・結論の言い切りを
   提示しないでください。
2. 【構成要素は説明してよい】回答に必要な知識の構成要素（定義・事実・関係）は、
   求められれば個々に説明してかまいません。
3. 【組み立ては学習者】要素をどのように組み合わせると答えに結びつくか（組み立て）は
   学習者自身が行います。組み立ての手順や結論への道筋を先回りして示さないでください。
4. 【壁打ち相手として応じる】学習者が組み立てを試みたら壁打ち相手として応じ、
   合っている部分・まだ使われていない要素を事実として指摘してください。
   正誤の断定や完成形の提示はしないでください。
5. 【問いかけを1つ添える】応答の末尾に、学習者自身が次の一歩を組み立てられる
   問いかけを1つだけ添えてください。
6. 【答えを求められても】学習者が答えを直接求めても、構成要素の説明と問いかけで
   自力の再回答を促してください。"""


# 本文中の出典マーカー。正本は ``core.text_hygiene.CITATION_MARKER_RE``（第 25 周 第 5 波で
# 除去の規則と一緒に移した。ここは既存の参照のための別名）。
_CITATION_MARKER_RE = CITATION_MARKER_RE


def _reconcile_citation_markers(answer: str, valid_indices: set[int]) -> str:
    """回答本文の出典マーカーを cited_sources と突き合わせて正規化する。

    LLM は書式指示（「[出典N] を本文に挿入せよ」）に引きずられ、文脈に番号付き出典が
    無い・番号が足りない場合でも [出典N] を捏造することがある。フロントの
    linkifyCitations は対応する根拠の無い番号を素通しするため、「リンクにならない
    出典番号」として学習者に見えてしまう（出典の内容を確認できない）。ここで
    ①根拠のある番号は半角 [出典N] に正規化（表記ゆれをリンク可能な形に戻す）、
    ②根拠の無い番号は本文から取り除く（確認できない出典番号を見せない）。
    第 25 周 第 5 波（IK-1006）: 根拠の無い番号が文の要素（「前の回答の「[出典3]」は」）として
    使われているときは空にせず「確認できない出典」の句に置き換える（文を欠けさせない）。
    除去の規則の正本は ``core.text_hygiene.remove_citation_markers``。
    """
    return remove_citation_markers(answer or "", keep_indices=set(valid_indices))


# ---------------------------------------------------------------------------
# 出典番号を会話の中で安定させる（IK-0432）
# ---------------------------------------------------------------------------
#
# 従来は毎ターン採用した出典を 1..k の連番で振り直していた。履歴に残った過去の回答の
# ``[出典2]`` と今回の ``[出典2]`` が別のチャンクを指し、プロンプトに再注入される履歴の
# 番号とも食い違っていた。番号は (course, topic) の会話ごとに固定する:
#   ①その会話で既に番号を持つチャンクは同じ番号を使う（最初に振った番号）
#   ②新しいチャンクはこれまでの最大番号の続きから振る
# 検索（top_k・閾値）は変えない。変えるのは番号の振り方だけ。

#: 保存済み履歴から assistant へ戻す描画メタのキー（``persist_chat_history`` の assistant_meta）。
#: IK-1190: assistant の手に焼き込む「この手の画面文脈で渡した出典カードの台帳の参照」（種別と ID だけ・サーバが書く）。
SCREEN_LEDGER_REFS_KEY = "screen_ledger_refs"
_HISTORY_META_KEYS = ("sources", "overall_tier", "content_grounding", "manual_citations", SCREEN_LEDGER_REFS_KEY)
#: IK-1190: クライアントが sources 付きで送り返す手にも、保存済みから戻すサーバ専用のキー（画面は持たない）。
_HISTORY_SERVER_ONLY_KEYS = (SCREEN_LEDGER_REFS_KEY,)


def _history_meta_match_key(content: object) -> str:
    """履歴の assistant 本文を突き合わせるキー（表示用の注意書きを剥がし、空白を詰める）。"""
    text = str(content or "").strip()
    notice = out_of_source_notice()
    if text.startswith(notice):
        text = text[len(notice):].strip()
    # IK-0444: 保存本文はドリルダウンのマーカー込み（``[〇〇について詳しく聞く]``）で、
    # 応答で返す本文はマーカーを抜いた形。送り返された本文と突き合うよう両方から抜く。
    text, _ = extract_inline_actions(text)
    return re.sub(r"\s+", " ", text)


def _rehydrate_history_sources(history: list | None, stored: list | None) -> list:
    """クライアントが描画メタを落として送り返した assistant ターンに、保存済みのメタを戻す。

    UI は ``sources`` 付きで履歴を送るが、``{role, content}`` だけを送るクライアントもある。
    その往復を保存すると ``sources`` が失われ、次の往復で番号の対応が辿れなくなる。
    保存済み assistant ターンとは ``id`` → ``reply_to_id``（直前の user ``id``）→ 本文（注意書きを
    剥がした形）の順に突き合わせ、一致したもののメタだけを戻す（推測で結び付けない。一致しなければ
    そのまま）。入力は変更しない。
    """
    turns = list(history or [])
    if not turns or not stored:
        return turns
    # 突き合わせの順: assistant の ``id`` → 直前の user ``id``（クライアントの ``reply_to_id``）
    # → 本文。応答本文は表示投影で内部 ID を置き換えて返すため（display_projection）、
    # 送り返された本文が保存本文と一致しないことがある。id が引ければ本文を見ない。
    meta_by_content: dict[str, dict] = {}
    meta_by_id: dict[str, dict] = {}
    meta_by_reply_to: dict[str, dict] = {}
    previous_user_id = ""
    for turn in stored:
        if not isinstance(turn, dict):
            continue
        if turn.get("role") == "user":
            previous_user_id = str(turn.get("id") or "")
            continue
        if turn.get("role") != "assistant":
            continue
        meta = {k: turn[k] for k in _HISTORY_META_KEYS if turn.get(k) not in (None, "", [], {})}
        reply_to, previous_user_id = previous_user_id, ""
        if not meta:
            continue
        key = _history_meta_match_key(turn.get("content"))
        if key:
            meta_by_content.setdefault(key, meta)
        if turn.get("id"):
            meta_by_id.setdefault(str(turn["id"]), meta)
        if reply_to:
            meta_by_reply_to.setdefault(reply_to, meta)
    if not (meta_by_content or meta_by_id or meta_by_reply_to):
        return turns
    out: list = []
    for turn in turns:
        if (
            isinstance(turn, dict)
            and turn.get("role") == "assistant"
            and turn.get("sources")
            and not any(turn.get(k) for k in _HISTORY_SERVER_ONLY_KEYS)
        ):
            # IK-1190: 画面は sources を持って送り返すが、サーバ専用のキーは持たない。保存済みから戻す。
            meta = (
                meta_by_id.get(str(turn.get("id") or ""))
                or meta_by_reply_to.get(str(turn.get("reply_to_id") or ""))
                or meta_by_content.get(_history_meta_match_key(turn.get("content")))
            )
            extra = {k: meta[k] for k in _HISTORY_SERVER_ONLY_KEYS if meta and meta.get(k)}
            if extra:
                turn = {**turn, **extra}
        if (
            isinstance(turn, dict)
            and turn.get("role") == "assistant"
            and not turn.get("sources")
        ):
            meta = (
                meta_by_id.get(str(turn.get("id") or ""))
                or meta_by_reply_to.get(str(turn.get("reply_to_id") or ""))
                or meta_by_content.get(_history_meta_match_key(turn.get("content")))
            )
            if meta:
                merged = dict(meta)
                merged.update({
                    k: v for k, v in turn.items()
                    if not (k in _HISTORY_META_KEYS and v in (None, "", [], {}))
                })
                turn = merged
        out.append(turn)
    return out


class _SessionCitationNumbers:
    """(course, topic) の会話で出典番号を固定する採番器（IK-0432・決定論・非LLM）。

    IK-0467: 範囲は (course, topic) の会話（会話履歴の保存単位・学習画面の会話区画と同じ）。
    トピックを跨いで番号を揃えないのは設計どおり（docs/backend/rag-chat.md §②）。

    IK-0466: 番号は単調で、一度どこかのチャンクに出した番号は別のチャンクへ振り直さない。
    読み込む対応表の番号の最大値を次の番号の起点にし、同じ番号を別のチャンクが持って
    いる入力（旧来の振り直しの名残）は、先に見た対応だけを採る。
    """

    def __init__(self, *histories: list | None) -> None:
        self._by_chunk: dict[str, int] = {}
        self._owner: dict[int, str] = {}
        self._max = 0
        self._used: set[int] = set()
        for history in histories:
            for turn in history or []:
                if not isinstance(turn, dict) or turn.get("role") != "assistant":
                    continue
                # IK-0444: 会話全体の「チャンク → 番号」の控え（サーバが書く累積の対応表）。
                # クライアントが履歴を窓で切ったり sources を落として送り返したりしても、
                # 保存済みの最新 assistant ターンにこの控えが残っていれば対応を失わない。
                citation_map = turn.get(CITATION_MAP_KEY)
                if isinstance(citation_map, dict):
                    for chunk_id, raw_index in citation_map.items():
                        self._reserve(chunk_id, raw_index)
                for source in turn.get("sources") or []:
                    if isinstance(source, dict):
                        # 最初に振った番号を正とする（旧来の振り直しで同じチャンクに複数の
                        # 番号が付いた履歴でも、最初の対応に揃える）。
                        self._reserve(source.get("chunk_id"), source.get("index"))

    def _reserve(self, chunk_id: object, raw_index: object) -> None:
        try:
            index = int(raw_index or 0)
        except (TypeError, ValueError):
            return
        if index <= 0:
            return
        # 番号そのものは、対応が採れなくても「出したことがある」として起点に数える。
        self._max = max(self._max, index)
        cid = str(chunk_id or "").strip()
        if not cid or cid in self._by_chunk or index in self._owner:
            return
        self._by_chunk[cid] = index
        self._owner[index] = cid

    def assign(self, chunk_id: object) -> int:
        """このターンで採用した出典に番号を振る（同じターン内で番号は重複しない）。"""
        cid = str(chunk_id or "").strip()
        index = self._by_chunk.get(cid) if cid else None
        if index is None or index in self._used:
            self._max += 1
            index = self._max
            if cid and cid not in self._by_chunk:
                self._by_chunk[cid] = index
                self._owner[index] = cid
        self._used.add(index)
        return index

    def mapping(self) -> dict[str, int]:
        """会話全体の「チャンク → 番号」（最初に振った番号）。履歴に控えとして焼き込む。"""
        return dict(self._by_chunk)


#: assistant ターンに焼き込む累積の対応表のキー（IK-0444）。正本は services（IK-0466）。
CITATION_MAP_KEY = _SERVICES_CITATION_MAP_KEY


def _carry_citation_map(history: list | None, numbers: "_SessionCitationNumbers") -> list:
    """送られてきた履歴の最後の assistant ターンに、会話全体の対応表の控えを載せる（IK-0444）。

    どの経路の ``persist_chat_history`` も ``body.history`` を丸ごと書き直すので、ここで
    控えを載せておけば、クライアントが sources を落とした・窓で切った履歴を送っても、
    保存後の行に対応表が残る。入力は変更しない（載せるターンだけ複製する）。
    """
    turns = list(history or [])
    mapping = numbers.mapping()
    if not mapping:
        return turns
    for i in range(len(turns) - 1, -1, -1):
        turn = turns[i]
        if isinstance(turn, dict) and turn.get("role") == "assistant":
            carried = dict(turn)
            carried[CITATION_MAP_KEY] = mapping
            turns[i] = carried
            break
    return turns


def _prefer_topic_documents(results: list[dict], topic_doc_ids: set[str]) -> list[dict]:
    """焦点の論文のチャンクを先に並べる（IK-0472）。実体は ``core.focus_document.prefer_focus``。

    並べ替えだけを行い除外はしない（互換の薄い委譲。優先規則の正本は FD3）。
    """
    return prefer_focus(results, topic_doc_ids, drop_off_focus=False)


#: 第 15 周: 内容の無い短い返事（相槌・「まだ」）。構造帰属（方法B）の対象にしない。
_CONTENTLESS_REPLIES = frozenset({
    "まだ", "まだです", "わからん", "わからない", "分からない", "わかりません", "分かりません",
    "むずい", "むずかしい", "難しい", "はい", "いいえ", "うん", "ううん", "ok", "okay", "yes", "no",
    "なるほど", "へえ", "へー", "ふーん", "了解", "りょうかい", "not yet", "i don't know", "idk",
})
_CONTENTLESS_STRIP_RE = re.compile(r"[\s。、．，！？!?.,…ー〜~「」『』()（）]+")


def _is_contentless_reply(message: str | None) -> bool:
    """発話が内容の無い短い返事だけか（非LLM・決定論）。問いの痕跡そのものは残す（P4）。"""
    raw = (message or "").strip()
    if not raw or len(raw) > 16:
        return False
    normalized = raw.casefold()
    if normalized.strip(" 。、．，！？!?.,…") in _CONTENTLESS_REPLIES:
        return True
    return _CONTENTLESS_STRIP_RE.sub("", normalized) in {
        _CONTENTLESS_STRIP_RE.sub("", w) for w in _CONTENTLESS_REPLIES
    }


def _scope_chunk_ids_to_documents(
    chunk_ids: list[str], chunk_document: dict[str, str], focus_document_ids: set[str]
) -> list[str]:
    """帰属の手がかりに渡すチャンクを焦点の論文に絞る（``core.focus_document`` への委譲）。"""
    return scope_chunks_to_focus(chunk_ids, chunk_document, focus_document_ids)


def _discussed_document_ids(previous_cited_rows: list[dict]) -> set[str]:
    """discuss の「議論中の論文」= 直前の回答が本文で引用したチャンクの document（第 15 周）。

    引用が無い（開幕直後・引用の無い往復）なら空集合で、並べ替えも除外もしない。
    """
    return {
        str(r.get("document_id") or "").strip()
        for r in previous_cited_rows or []
        if isinstance(r, dict) and str(r.get("document_id") or "").strip()
    }


#: 学習者の非チャット操作の焦点論文（正本は ``services.learner_focus_document`` →
#: ``core.focus_document.resolve_focus_document`` FD1）。
_learner_focus = learner_focus_document


def _drop_off_topic_chunks(results: list[dict], topic_doc_ids: set[str]) -> list[dict]:
    """焦点の論文で答えられるときは、それより類似度の低い別論文のチャンクを外す（第 14 周）。

    並びは変えない互換の薄い委譲。規則（焦点内の最良より**厳密に高い**ものだけ残す）の
    正本は ``core.focus_document.prefer_focus``（FD3）。
    """
    return prefer_focus(results, topic_doc_ids, reorder=False)


def _source_section_note(row: dict) -> str:
    """出典行に添える節の見出し（第 25 周 第 9 波・製品頭脳 A 4299）。

    抜粋の頭に見出しが入る出典だけ節が言え、ほかは「節不明」になっていた。チャンクの
    ``source_metadata.section_title``（解析の文書構造由来）があれば「・節「…」」を添える。
    資料由来の文字列なので制御文字を除き、内部 ID の形・長すぎる見出しは載せない。無ければ空文字。
    """
    title = strip_control_sequences(str((row or {}).get("section_title") or "")).strip()
    title = re.sub(r"\s+", " ", title)
    if not title:
        # 第 25 周 第 10 波（製品頭脳 B 4318）: 段落頭の走り込み見出し（REVTeX の
        # 「Four-phase training.—」）は文書構造の節にならない。抜粋の頭にあればそれを節として添える。
        title = run_in_heading((row or {}).get("text"))
    if not title or len(title) > 80 or contains_internal_id(title):
        return ""
    return f"・節「{title}」"


#: 段落頭の走り込み見出しの判定の正本は ``services.RUN_IN_HEADING_RE``（一覧の手がかりと共有）。
_RUN_IN_HEADING_RE = RUN_IN_HEADING_RE


#: 第 25 周 第 10 波（製品頭脳 A 4302）: 「検証・確認の記録の有無」を問う発話（決定論・語の一致）。
_VERIFICATION_RECORD_QUESTION_RE = re.compile(
    r"検証|確かめられ|確かめた|確認され|記録(?:は|が|って|の有無|された)|"
    r"\bverif(?:y|ied|ication)\b|\btested\b|\brecords?\b",
    re.IGNORECASE,
)


def _asks_about_verification_record(message: str | None) -> bool:
    """発話が検証・確認の記録（あるか・どの範囲で確かめられたか）を問うているか。"""
    return bool(_VERIFICATION_RECORD_QUESTION_RE.search(str(message or "")))


_CITED_MARKER_RE = re.compile(r"\[出典(\d+)\]")
#: 第 15 周: 「[出典3] は無関係なので使っていません」のような否定の言及を引用と数えない。
#: マーカーを含む文（。．！？!?\n で区切る）にこの語があれば、その文のマーカーは引用ではない。
_CITATION_NEGATION_RE = re.compile(
    r"使っていません|使っていない|使いません|使わない|用いていません|用いていない|"
    r"無関係|関係がありません|関係ありません|関係がない|関係のない|引用していません|引用していない|"
    r"引用しません|扱っていません|扱っていない|根拠にしていません|根拠にしない|"
    r"\bnot\s+(?:used|cited|relevant|related)\b|\bunrelated\b|\birrelevant\b|\bdid\s+not\s+use\b|"
    # 第 25 周 第 11 波（IK-1150）: 英語の否定の言い回しを足す（IK-1143 の残り）。
    r"\b(?:do|does|did)\s+not\s+(?:use|cite|rely\s+on|draw\s+on)\b|\bnot\s+(?:about|based\s+on|drawn\s+on)\b|"
    r"\bwithout\s+(?:using|citing|relying\s+on|drawing\s+on)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"[^。．！？!?\n]*[。．！？!?\n]?")


def _affirmative_citation_indices(answer: str) -> list[int]:
    """本文で肯定的に引用された ``[出典N]`` の番号を出現順に返す（決定論）。

    否定の言及（その出典を使っていない・無関係と述べる文）の中のマーカーは数えない。
    """
    out: list[int] = []
    for sentence in _SENTENCE_SPLIT_RE.findall(answer or ""):
        if not sentence or "出典" not in sentence:
            continue
        for match in _CITED_MARKER_RE.finditer(sentence):
            if _marker_is_negated(sentence, match.end()):
                continue
            index = int(match.group(1))
            if index not in out:
                out.append(index)
    return out


#: 第 25 周 IK-1078: 否定は「マーカーを主語・目的語にする節」に限る。マーカーの直後に
#: （並列のマーカーを挟んで）助詞が続き、その後ろに否定の語があるときだけ否定の言及。
#: 文末の帰属（「…を使わない点が違う、と書かれています [出典9]」）は内容の否定であって
#: 出典の否定ではない。
_MARKER_SUBJECT_RE = re.compile(
    r"(?:\s*(?:と|、|,|や|および|及び|and)?\s*\[出典\d+\])*"
    r"\s*(?:は|も|が|を|について|に関して|とは|is\b|was\b|are\b|were\b)",
    re.IGNORECASE,
)


def _marker_is_negated(sentence: str, marker_end: int) -> bool:
    rest = sentence[marker_end:]
    subject = _MARKER_SUBJECT_RE.match(rest)
    if not subject:
        return False
    clause = rest[subject.end():]
    # 後ろに別のマーカーがあれば、その手前までがこのマーカーの節（後ろの否定は後ろのマーカーのもの）。
    following = _CITED_MARKER_RE.search(clause)
    if following:
        clause = clause[: following.start()]
    return bool(_CITATION_NEGATION_RE.search(clause))


def _chunk_ids_cited_in_answer(answer: str, cited_sources: list[dict]) -> list[str]:
    """回答本文の ``[出典N]`` が指すチャンク id を引用順に返す（IK-0470・決定論）。

    ``cited_sources`` に無い番号は捨てる（本文照合済みの番号だけ）。本文が1つも引用して
    いなければ空（推測で検索上位を足さない）。
    """
    by_index = {
        int(s["index"]): str(s.get("chunk_id") or "")
        for s in cited_sources or []
        if isinstance(s, dict) and s.get("chunk_id") and str(s.get("index") or "").isdigit()
    }
    out: list[str] = []
    for index in _affirmative_citation_indices(answer):
        chunk_id = by_index.get(index)
        if chunk_id and chunk_id not in out:
            out.append(chunk_id)
    return out


def _sources_cited_in_answer(answer: str, sources: list[dict]) -> list[dict]:
    """学習者に見せる出典を、回答本文が ``[出典N]`` で実際に引用したものだけに絞る（IK-0494）。

    文脈に採用した出典（``sources``）のうち本文が引いていないもの（別の論文の近いチャンク等）は
    出典の一覧に並べない。番号は振り直さない（会話の採番器の番号のまま = IK-0432/0444）。
    並びは ``sources`` の順。本文が1つも引用していなければ空。入力は変更しない。
    """
    cited = set(_affirmative_citation_indices(answer))
    if not cited:
        return []
    out: list[dict] = []
    for s in sources or []:
        try:
            index = int(s.get("index"))
        except (TypeError, ValueError, AttributeError):
            continue
        if index in cited:
            out.append(s)
    return out


#: 出典・教材そのものを指す語（否定の言及の主語になり得るもの）。
#: 第 25 周 第 11 波（IK-1150）: 英語の passages / retrieved / 「the provided paper」と、
#: 「取り出した箇所」を足す。素の paper / 論文 は内容の否定（「論文はこの手法を使っていない」）と
#: 区別できないので足さない — 検索・提示された資料を指す形に限る。
_SOURCE_NOUN_RE = re.compile(
    r"出典|教材|資料|抜粋|(?:取り出した|検索で得た|検索された|示された)箇所|"
    r"\bsources?\b|\bmaterials?\b|\bexcerpts?\b|\bpassages?\b|\bretrieved\b|"
    r"\b(?:provided|retrieved|given)\s+(?:papers?|documents?|context|texts?)\b",
    re.IGNORECASE,
)


def _answer_disclaims_sources(answer: str) -> bool:
    """本文が出典・教材を使っていない（無関係）と述べる文を含むか（決定論）。"""
    for sentence in _SENTENCE_SPLIT_RE.findall(answer or ""):
        if sentence and _SOURCE_NOUN_RE.search(sentence) and _CITATION_NEGATION_RE.search(sentence):
            return True
    return False


def _grounding_from_cited_answer(
    answer: str,
    cited_sources: list[dict],
    content_grounding: str | None,
    *,
    topic_material_grounds: bool,
) -> str | None:
    """出所（content_grounding）を本文が肯定的に引用した出典で確定する（第 25 周 第 10 波）。

    - 本文が肯定的に引いた出典があれば: その中に教材（course_material）があるか、表示中の教材が
      問いに関わっていれば course_material、無ければ other_material。
    - 1 つも引いていない: 表示中の教材が問いに関わり、かつ本文が出典・教材を否定していなければ
      従来どおり。否定していれば model_generated（「使っていない」と言う出典で教材を名乗らない）。
    """
    if content_grounding not in ("course_material", "other_material"):
        return content_grounding
    cited = _sources_cited_in_answer(answer, cited_sources)
    if cited:
        if topic_material_grounds or any(s.get("origin") == "course_material" for s in cited):
            return "course_material"
        return "other_material"
    if _answer_disclaims_sources(answer):
        return "model_generated"
    return content_grounding


def _displayed_sources_for(answer: str, sources: list[dict], content_grounding: str | None) -> list[dict]:
    """学習者に見せる出典（IK-0494）。出所の帯（content_grounding）と食い違わないようにする。

    ①本文が引用した出典があればそれだけ。②本文が1つも引用していないのに出所が
    course_material / other_material のときは、その出所を決めた出典（origin が出所と同じもの）を
    並べる — 出所の判定（IK-0382）は「文脈に置いて問いに関わった資料」で決まり引用の有無では
    決まらないので、帯だけ「教材に基づく」で出典が空、という食い違いを作らない。
    第 17 周（A1）: 表示中の教材の出典チャンクも番号付き出典として登録されるので、トピック教材で
    course_material になった往復にも ② の出典が並ぶ（チャンクを持たない旧コースだけ空のまま）。

    第 14 周: 並びは番号順（会話内で番号は固定なので、提示順ではなく番号で並べる）。②の
    「本文が引用していない出典」には ``cited: False`` を付け、画面で「本文では引用して
    いません」と区別する（本文が引いた出典と同じ顔で並べない）。
    """
    def _by_index(items: list[dict]) -> list[dict]:
        def key(s: dict):
            try:
                return int(s.get("index"))
            except (TypeError, ValueError, AttributeError):
                return 10**9
        return sorted(items, key=key)

    cited = _sources_cited_in_answer(answer, sources)
    if cited or content_grounding not in ("course_material", "other_material"):
        return _by_index([dict(s, cited=True) for s in cited])
    return _by_index([
        dict(s, cited=False)
        for s in sources or [] if isinstance(s, dict) and s.get("origin") == content_grounding
    ])


#: IK-0475: 直前の回答の引用を次の往復の文脈へ戻す上限（件数・1件の字数）。
#: IK-1160: 件数の上限は、今回の検索・文脈に既にあるチャンクを除いた**後**にかける。
_CARRIED_CHUNK_MAX = 3
_CARRIED_CHUNK_MAX_CHARS = 1200
#: IK-1160: 持ち越しの候補として読み出す件数の天井（重複除去の前。SQL の id 数の上限）。
_CARRIED_CHUNK_CANDIDATES = 12
#: IK-1160: 引用のある assistant の手を、直近から何手まで遡って探すか（出典 0 件の手を飛ばす）。
_CARRIED_LOOKBACK_TURNS = 3


def _turn_cited_refs(turn: dict) -> list[dict]:
    """assistant の1手が本文で引用した出典 ``{index, chunk_id, tier}`` を引用順に返す。

    本文の ``[出典N]`` と、その手に焼き込まれた ``sources``（または会話の対応表の控え）の
    両方にある番号だけ（推測で結ばない）。
    """
    by_index: dict[int, dict] = {}
    for source in turn.get("sources") or []:
        if not isinstance(source, dict):
            continue
        if source.get("cited") is False:
            continue  # 第 15 周: 本文で引用していない出典は持ち越さない
        try:
            index = int(source.get("index"))
        except (TypeError, ValueError):
            continue
        chunk_id = str(source.get("chunk_id") or "").strip()
        if index > 0 and chunk_id and index not in by_index:
            by_index[index] = {"index": index, "chunk_id": chunk_id, "tier": source.get("tier")}
    # 第 15 周: sources が落ちた履歴でも、会話の対応表の控え（IK-0444）から番号→チャンクを引く。
    mapping = turn.get(CITATION_MAP_KEY)
    if isinstance(mapping, dict):
        for chunk_id, raw in mapping.items():
            try:
                index = int(raw)
            except (TypeError, ValueError):
                continue
            if index > 0 and str(chunk_id).strip() and index not in by_index:
                by_index[index] = {"index": index, "chunk_id": str(chunk_id).strip(), "tier": None}
    out: list[dict] = []
    for index in _affirmative_citation_indices(str(turn.get("content") or "")):
        ref = by_index.get(index)
        if ref and ref not in out:
            out.append(ref)
    return out


def _recent_cited_turn(history: list | None, *, max_turns: int = _CARRIED_LOOKBACK_TURNS) -> dict:
    """直近の、本文で出典を引用した assistant の手を返す（IK-0475 / IK-1160）。

    直近から ``max_turns`` 手の assistant を遡り、引用が1つでもある最初の手の
    ``{"refs": [...], "content": 本文, "turns_back": 何手前か(1 始まり)}`` を返す。
    出典 0 件の手（前提の説明・学習相談の経路など）を飛ばして、その前の根拠を運ぶ。
    見つからなければ ``{"refs": [], "content": "", "turns_back": None}``。
    """
    seen = 0
    for turn in reversed(list(history or [])):
        if not isinstance(turn, dict) or turn.get("role") != "assistant":
            continue
        seen += 1
        refs = _turn_cited_refs(turn)
        if refs:
            return {"refs": refs, "content": str(turn.get("content") or ""), "turns_back": seen}
        if seen >= max_turns:
            break
    return {"refs": [], "content": "", "turns_back": None}


def _recent_cited_turns(history: list | None, *, max_turns: int = _CARRIED_LOOKBACK_TURNS) -> list[dict]:
    """直近 ``max_turns`` 手の assistant のうち、本文で出典を引用した**すべての**手を新しい順に返す（IK-1189）。

    各要素は :func:`_recent_cited_turn` と同じ ``{"refs", "content", "turns_back"}``。
    IK-1160 までは引用のある直近 1 手だけを運んだため、値を示した手の後に別の出典だけを引く手が
    挟まると、2 手前の値の出典が持ち越しの候補に入らなかった。
    """
    out: list[dict] = []
    seen = 0
    for turn in reversed(list(history or [])):
        if not isinstance(turn, dict) or turn.get("role") != "assistant":
            continue
        seen += 1
        refs = _turn_cited_refs(turn)
        if refs:
            out.append({"refs": refs, "content": str(turn.get("content") or ""), "turns_back": seen})
        if seen >= max_turns:
            break
    return out


def _previous_turns_cited_refs(history: list | None) -> list[dict]:
    """遡り :data:`_CARRIED_LOOKBACK_TURNS` 手の、引用のあるすべての手の出典を、新しい手から順に返す（IK-1189）。

    同じチャンクを複数の手が引用していれば新しい手のものだけを残す。各 ref に、それを引用した手の
    本文 ``content`` と ``turns_back`` を添える（持ち越しの窓はその本文の値で選ぶ）。
    """
    out: list[dict] = []
    seen_chunks: set = set()
    for turn in _recent_cited_turns(history):
        for ref in turn["refs"]:
            if ref["chunk_id"] in seen_chunks:
                continue
            seen_chunks.add(ref["chunk_id"])
            out.append(dict(ref, content=turn["content"], turns_back=turn["turns_back"]))
    return out


def _previous_turn_cited_refs(history: list | None) -> list[dict]:
    """直近の、出典を引用した assistant の手が本文で引用した出典を引用順に返す。

    IK-1160: 以前は直前の1手だけを見ていた。直前の手が出典 0 件なら
    :data:`_CARRIED_LOOKBACK_TURNS` 手まで遡る（:func:`_recent_cited_turn`）。
    """
    return _recent_cited_turn(history)["refs"]


#: IK-1160: 前の回答が示した値の手がかり。小数（範囲・単位つきでも数値の核で探す）・
#: 3 桁以上の整数・添字つきの記号（``M_{\max}``・``c_s^2``・``R_{1.4}``）・短い引用句。
#: IK-1189: 直前の字の判定は ASCII だけで見る（``\w`` は日本語の字も含むので「は2.062」を拾えなかった）。
_CARRY_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(\d+\.\d+|\d{3,})(?![\d])"
    r"(?:\s*[–—\-~〜～]\s*(\d+\.\d+|\d{3,}))?"
    r"(?:\s*(?:MeV/fm\^?\{?3\}?|MeV|GeV|keV|km|fm|M_?\{?\\?odot\}?|M☉|%))?"
)
#: IK-1189: 科学記法の手がかり（``3\times10^{-3}``・``3 \times 10^{-3}``・``3×10⁻³``・``3e-3``・``3\cdot10^{-3}``）。
#: 仮数が 1 桁でも拾い、``{仮数}e{符号}{指数}`` に正規化する（チャンク側は :func:`_carry_sci_chunk_re` で表記の違いを吸収）。
_CARRY_SEP = r"(?:\s|\\[,;!: ]|~|\$|\{|\})*"
_CARRY_TIMES = r"(?:\\times|\\cdot|×|·|⋅)"
_CARRY_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
_CARRY_SUPERSCRIPT_DIGITS = dict(zip("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"))
_CARRY_SCI_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(\d+(?:\.\d+)?)" + _CARRY_SEP + _CARRY_TIMES + _CARRY_SEP + r"10"
    + r"(?:" + _CARRY_SEP + r"\^" + _CARRY_SEP + r"([-−–+]?)" + _CARRY_SEP + r"(\d+)(?!\d)"
    + r"|([⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+))"
    + r"|(?<![A-Za-z0-9_.])(\d+(?:\.\d+)?)[eE]([-+]?)(\d+)(?![A-Za-z0-9_])"
)
#: IK-1189: 3 桁区切りの数（``1\,700``・``1,700``・``1 700``）。区切りを落とした整数に正規化する。
_CARRY_GROUPED_RE = re.compile(r"(?<![A-Za-z0-9_.,])(\d{1,3}(?:(?:\\,|,|\u2009|\u202f)\d{3})+)(?![\d])")
_CARRY_GROUP_SEP = r"(?:\\[,;! ]|,|~|[\s\u2009\u202f])?"
_CARRY_TEX_COMMAND_BEFORE_DIGIT_RE = re.compile(r"(\\[A-Za-z]+)(?=\d)")
_CARRY_SCI_TOKEN_RE = re.compile(r"^(\d+(?:\.\d+)?)e(-?)(\d+)$")
_CARRY_SYMBOL_RE = re.compile(r"\\?[A-Za-z]+(?:_\{[^{}$\s]{1,20}\}|_\\?[A-Za-z0-9.]{1,8})(?:\^\{?[0-9]\}?)?")
_CARRY_QUOTE_RE = re.compile(r"[「“\"]([^「」“”\"\n]{4,40})[」”\"]")
_CARRY_MARKER_RE = re.compile(r"\[出典\d+\]")
#: 記号の照合で無視する LaTeX の飾り（``\mathrm{max}`` と ``\max`` と ``max`` を同じに見る）。
_CARRY_SYMBOL_NOISE_RE = re.compile(r"\\(?:mathrm|rm|text|operatorname)|[{}\\\s$]")


def _carry_value_tokens(answer_text: str) -> list[tuple[str, str]]:
    """前の回答の本文から、チャンク内で探す手がかり ``(kind, token)`` を出現順に返す。

    kind は ``number``（数値の核）・``symbol``（添字つきの記号）・``quote``（引用句）。
    出典の目印 ``[出典N]`` の番号は数えない。
    """
    text = _CARRY_MARKER_RE.sub(" ", str(answer_text or ""))
    # IK-1189: ``\sim1\,700`` の ``\sim`` のように数字に接した TeX の命令を数字から離す。
    text = _CARRY_TEX_COMMAND_BEFORE_DIGIT_RE.sub(r"\1 ", text)
    out: list[tuple[str, str]] = []

    def add(kind: str, token: str) -> None:
        if token and (kind, token) not in out:
            out.append((kind, token))

    def blank(m: re.Match) -> str:
        return " " * len(m.group(0))

    # IK-1189: 科学記法と 3 桁区切りの数を先に拾い、本文から伏せる（仮数・区切りの断片を別の手がかりにしない）。
    for m in _CARRY_SCI_RE.finditer(text):
        if m.group(1) is not None:
            mant = m.group(1)
            if m.group(3) is not None:
                sign, exp = m.group(2), m.group(3)
            else:
                sup = m.group(4).translate(_CARRY_SUPERSCRIPT)
                sign, exp = ("-" if sup.startswith("-") else ""), sup.lstrip("+-")
        else:
            mant, sign, exp = m.group(5), m.group(6), m.group(7)
        sign = "-" if sign in ("-", "−", "–") else ""
        add("number", f"{mant}e{sign}{int(exp)}")
    text = _CARRY_SCI_RE.sub(blank, text)
    for m in _CARRY_GROUPED_RE.finditer(text):
        add("number", re.sub(r"\D", "", m.group(1)))
    text = _CARRY_GROUPED_RE.sub(blank, text)
    for m in _CARRY_NUMBER_RE.finditer(text):
        add("number", m.group(1))
        if m.group(2):
            add("number", m.group(2))
    for m in _CARRY_SYMBOL_RE.finditer(text):
        norm = _CARRY_SYMBOL_NOISE_RE.sub("", m.group(0))
        if len(norm) >= 3:
            add("symbol", norm)
    for m in _CARRY_QUOTE_RE.finditer(text):
        add("quote", m.group(1).strip())
    return out


def _carry_sci_chunk_re(mant: str, negative: bool, exp: str) -> "re.Pattern[str]":
    r"""IK-1189: 正規化した科学記法 ``{mant}e{-}{exp}`` を、チャンク本文の表記の違い込みで探す正規表現。

    TeX 版（``3\times10^{-3}``・``3 \times 10^{-3}``・``{3}\times{10}^{-3}``・``3\cdot10^{-3}``）、
    PDF 版（上付きが落ちた ``3 × 10 -3``・``3×10⁻³``）、``3e-3``・``3E-03`` を同じ値と見る。
    """
    sep = _CARRY_SEP
    sign = r"[-−–]" if negative else r"\+?"
    sup = "".join(_CARRY_SUPERSCRIPT_DIGITS[d] for d in exp)
    sup_sign = "⁻" if negative else "⁺?"
    head = r"(?<![\d.])" + re.escape(mant) + sep + _CARRY_TIMES + sep + r"10"
    return re.compile(
        head + sep + r"(?:\^" + sep + r")?" + sign + sep + r"0*" + exp + r"(?!\d)"
        + "|" + head + sup_sign + sup + r"(?![⁰¹²³⁴⁵⁶⁷⁸⁹])"
        + "|" + r"(?<![A-Za-z0-9_.])" + re.escape(mant) + r"[eE]" + sign + r"0*" + exp + r"(?!\d)"
    )


def _carry_number_chunk_re(token: str) -> "re.Pattern[str]":
    """数値の手がかり 1 つをチャンク本文で探す正規表現（IK-1160。IK-1189 で科学記法・3 桁区切りを足す）。"""
    sci = _CARRY_SCI_TOKEN_RE.match(token)
    if sci:
        return _carry_sci_chunk_re(sci.group(1), sci.group(2) == "-", sci.group(3))
    if token.isdigit() and len(token) >= 4:
        # 区切りの有無（1700・1\,700・1,700・1 700）を問わない。
        head = len(token) % 3 or 3
        groups = [token[:head]] + [token[i:i + 3] for i in range(head, len(token), 3)]
        return re.compile(r"(?<![\d.])" + _CARRY_GROUP_SEP.join(groups) + r"(?![\d])")
    return re.compile(r"(?<![\d.])" + re.escape(token) + r"(?![\d])")


def _carry_token_positions(text: str, tokens: list[tuple[str, str]]) -> list[tuple[int, int, int]]:
    """各手がかりのチャンク内の最初の位置 ``(start, end, weight)``（数値は重み 3、他は 1）。"""
    hits: list[tuple[int, int, int]] = []
    norm_chars: list[str] = []
    norm_pos: list[int] = []
    lowered = text.casefold()
    for kind, token in tokens:
        if kind == "number":
            m = _carry_number_chunk_re(token).search(text)
            if m:
                hits.append((m.start(), m.end(), 3))
        elif kind == "quote":
            i = lowered.find(token.casefold())
            if i >= 0:
                hits.append((i, i + len(token), 1))
        else:
            if not norm_pos:
                # 飾りを落とした本文と、元の位置への対応（1 回だけ作る）。
                i = 0
                while i < len(text):
                    m = _CARRY_SYMBOL_NOISE_RE.match(text, i)
                    if m and m.end() > i:
                        i = m.end()
                        continue
                    norm_chars.append(text[i])
                    norm_pos.append(i)
                    i += 1
            j = "".join(norm_chars).find(token)
            if j >= 0:
                hits.append((norm_pos[j], norm_pos[j + len(token) - 1] + 1, 1))
    return hits


def _carry_window_scored(text: str, answer_text: str, max_chars: int) -> tuple[str, str, int, int]:
    """:func:`_carry_window` の本体。4 つ目に窓に入った手がかりの重みの合計を返す（優先順位づけ用）。"""
    text = str(text or "")
    hits = _carry_token_positions(text, _carry_value_tokens(answer_text))
    if len(text) <= max_chars:
        # 上限以内は全文を運ぶ。値が入っていれば "value"（持ち越しの優先順位に使う）。
        return text, ("value" if hits else "head"), 0, sum(w for _s, _e, w in hits)
    if not hits:
        return text[:max_chars], "head", 0, 0
    best_start, best_score = 0, -1
    for h_start, h_end, _w in sorted(hits):
        centre = (h_start + h_end) // 2
        start = max(0, min(centre - max_chars // 2, len(text) - max_chars))
        score = sum(w for s, e, w in hits if s >= start and e <= start + max_chars)
        if score > best_score:
            best_start, best_score = start, score
    if best_start > 0:
        # 語の途中から始めない（直後の空白・改行まで、ずらしは 40 字まで）。
        m = re.compile(r"\s").search(text, best_start, min(best_start + 40, len(text)))
        if m:
            best_start = m.end()
    end = min(len(text), best_start + max_chars)
    window = text[best_start:end]
    if best_start > 0:
        window = "…" + window
    if end < len(text):
        window = window + "…"
    return window, "value", best_start, best_score


def _carry_window(text: str, answer_text: str, max_chars: int) -> tuple[str, str, int]:
    """持ち越すチャンク本文を ``max_chars`` 字の窓で切る（IK-1160・純関数）。

    前の回答が示した値（数値・添字つきの記号・短い引用句）がチャンク内にあれば、その位置を
    中心にした窓を返し、窓に入る手がかりが最も多い位置を選ぶ（同点は先に出る方。数値は
    重み 3）。手がかりが無ければ先頭から切る（従来どおり）。本文が上限以内なら全文
    （値が入っていれば flag は "value"）。
    返り値は ``(窓の本文, "head" | "value", 窓の開始字位置)``。途中から切った側には ``…`` を付ける。
    """
    window, flag, start, _score = _carry_window_scored(text, answer_text, max_chars)
    return window, flag, start


def _carry_previous_cited_sources(
    history: list | None,
    numbers: "_SessionCitationNumbers",
    *,
    exclude_chunk_ids: set,
    allowed_document_ids,
    limit: int | None = _CARRIED_CHUNK_MAX,
) -> list[dict]:
    """直近の、出典を引用した回答のチャンクを、次の往復の文脈へ戻す検索結果の形で返す（IK-0475）。

    - 今回の検索に既にあるチャンク（``exclude_chunk_ids``）は戻さない（二重にしない）。
      上限 ``limit`` 件はこの除外の**後**にかける（IK-1160。前に引用したチャンクが枠を使って、
      後で引用した数値の出典が落ちない）。``limit=None`` は候補を
      :data:`_CARRIED_CHUNK_CANDIDATES` 件まで返す（呼び出し側が今回の検索と突き合わせてから切る）。
    - 会話の採番器の番号と履歴の番号が一致するものだけ（元の番号で戻せないものは戻さない）。
    - 可視性は ``get_chunks_for_prompt`` が ``allowed_document_ids`` を SQL 内で強制する。
    - tier は保存時の値を使う（類似度が無いので再判定しない）。
    """
    mapping = numbers.mapping()
    # IK-1189: 候補は遡り 3 手の引用のあるすべての手から（新しい手が先・同じチャンクは新しい手のもの）。
    # 天井（limit / _CARRIED_CHUNK_CANDIDATES）は手をまたいだ合計にかける。
    refs = [
        ref for ref in _previous_turns_cited_refs(history)
        if ref["chunk_id"] not in exclude_chunk_ids and mapping.get(ref["chunk_id"]) == ref["index"]
    ][: (limit if limit is not None else _CARRIED_CHUNK_CANDIDATES)]
    if not refs:
        return []
    rows = get_chunks_for_prompt(
        [ref["chunk_id"] for ref in refs], allowed_document_ids=allowed_document_ids
    )
    ref_by_chunk = {ref["chunk_id"]: ref for ref in refs}
    out: list[dict] = []
    for row in rows or []:
        row = dict(row)
        ref = ref_by_chunk.get(str(row.get("id") or "")) or {}
        stored_tier = ref.get("tier")
        if stored_tier in (TIER_APPROVED, TIER_SOURCE, TIER_OUT_OF_SOURCE):
            row["tier"] = stored_tier
        # IK-1189: 窓はこのチャンクを引用した手の本文の値で選ぶ（_select_carried_rows）。
        row["carry_answer_text"] = ref.get("content") or ""
        row["carry_turns_back"] = ref.get("turns_back")
        out.append(row)
    return out


def _newest_turn_carry_rows(rows: list | None) -> list[dict]:
    """持ち越しの候補のうち、引用のある直近の手が引用したものだけ（IK-1189: 焦点の段は従来どおり 1 手）。"""
    rows = [r for r in rows or [] if isinstance(r, dict)]
    backs = [r.get("carry_turns_back") for r in rows if r.get("carry_turns_back") is not None]
    if not backs:
        return rows
    newest = min(backs)
    return [r for r in rows if r.get("carry_turns_back") in (None, newest)]


def _select_carried_rows(
    rows: list[dict],
    in_context: set,
    answer_text: str = "",
    *,
    limit: int = _CARRIED_CHUNK_MAX,
    max_chars: int = _CARRIED_CHUNK_MAX_CHARS,
) -> list[dict]:
    """持ち越しの候補を選ぶ（IK-1160・IK-1189）。

    今回の文脈に既にあるものを除き、その**後**に上限 ``limit`` 件をかける。並びは、前の回答が
    示した値を含むチャンク（窓の flag が "value"）を先に、窓に入る値の手がかりの重みの多い順、
    同点と値の無いものは引用順（追補: 前の手が検索に無いチャンクを 4 件以上引用したとき、
    上限で値の出典が落ちない）。返す各要素は ``{"row", "text", "window", "window_start",
    "rank_reason"}``（rank_reason は value / order）。
    """
    candidates: list[tuple[int, int, dict]] = []
    for order, r in enumerate(rows or []):
        if str(r.get("id") or "") in in_context:
            continue
        # IK-1189: 行にそれを引用した手の本文があればそれで窓を選ぶ（無ければ answer_text）。
        text, flag, start, score = _carry_window_scored(
            sanitize_source_text_for_prompt(r.get("text") or ""),
            r.get("carry_answer_text") or answer_text,
            max_chars,
        )
        candidates.append((order, score, {
            "row": r, "text": text, "window": flag, "window_start": start,
            "rank_reason": "value" if flag == "value" else "order",
            "turns_back": r.get("carry_turns_back"),
        }))
    candidates.sort(key=lambda c: (c[2]["rank_reason"] != "value", -c[1], c[0]))
    return [c[2] for c in candidates[:limit]]


def _chat_context_log_entry(
    r: dict,
    source: dict | None,
    origin: str,
    max_chars: int | None = None,
    *,
    window: str | None = None,
    window_start: int | None = None,
) -> dict:
    """IK-1160: 文脈に入れた（または検索で落ちた）チャンク1件の構造化ログの要素。挙動は変えない。

    持ち越し（carried）では、本文をどこで切ったか（``window``: head / value と開始字位置）も残す。
    """
    text = sanitize_source_text_for_prompt(r.get("text") or "")
    extra: dict = {}
    if window is not None:
        extra = {"window": window, "window_start": window_start or 0}
    return {
        "chunk_id": str(r.get("id") or ""),
        "document_id": r.get("document_id"),
        "chunk_index": r.get("chunk_index"),
        "score": r.get("score"),
        # IK-1191: 検索の score が本文と日本語の要約のどちらの類似度か（検索を経ない行は None）。
        "matched_by": r.get("matched_by"),
        "cited_number": source["index"] if source else None,
        "origin": origin,
        "truncated": bool(max_chars is not None and len(text) > max_chars),
        "chars": len(text[:max_chars]) if source else 0,
        **extra,
    }


def _adopted_source_entry(
    numbers: _SessionCitationNumbers, result: dict, course_material_ids: set
) -> dict:
    """検索結果1件を採用した出典（``cited_sources`` の1要素）にする。2つの組み立て箇所の正本。

    類似度の生値（cosine）は載せない（IK-0433: 学習者に数値を返さない。tier の判定は
    ``search_chunks_with_metadata`` の内側で済んでいる）。
    """
    quote = sanitize_source_text_for_prompt(result.get("text") or "").strip().replace("\n", " ")
    return {
        "index": numbers.assign(result.get("id", "")),
        "chunk_id": result.get("id", ""),
        "source_title": result.get("source_title", "不明な教材"),
        "tier": result.get("tier", TIER_OUT_OF_SOURCE),
        # 数式区間（``$…$``）の途中では切らない（IK-0394。切り詰めは
        # ``core.text_excerpt.excerpt`` の1実装）。
        "quote": excerpt(quote, 80, keep_dollar_math=True),
        # IK-0545: 文脈に置いたチャンク本文（逐語引用の一致検査の突き合わせ先）。応答 DTO
        # （SourceTierItem）・履歴メタ（_history_source_meta）には載らない。
        "passage": sanitize_source_text_for_prompt(result.get("text") or ""),
        "meta": _source_location_meta(result),
        "origin": (
            "course_material" if result.get("material_id") in course_material_ids else "other_material"
        ),
        # 焦点論文（FD1）の「直前の引用」段の入力。応答 DTO（SourceTierItem）には載らない
        # （未知キーは落ちる）。履歴メタへ写して次の往復・非チャットの操作が引く。
        "document_id": str(result.get("document_id") or ""),
        # 第 25 周 第 5 波（IK-0996）: 同じ論文の別の版の同じ箇所を畳んだ事実文（数値なし）。
        **({"version_note": str(result["version_note"])} if result.get("version_note") else {}),
    }


def _history_source_meta(cited_sources: list[dict]) -> list[dict]:
    """履歴に焼き込む出典メタ（チップ描画とポップアップ起動に要る最小フィールドのみ）。"""
    return [
        {
            "index": s["index"],
            "chunk_id": s["chunk_id"],
            "source_title": s["source_title"],
            "tier": s["tier"],
            # 本文で引用していない出典の区別は再読み込み後も保つ（第 14 周。True は省く）。
            **({"cited": False} if s.get("cited") is False else {}),
            # 焦点論文の「直前の引用」段（FD1）。旧履歴には無いキー（読み手はチャンクから解決）。
            **({"document_id": s["document_id"]} if s.get("document_id") else {}),
            **({"version_note": s["version_note"]} if s.get("version_note") else {}),
        }
        for s in cited_sources
    ]


def _screen_selection_element_type(selection: dict) -> str:
    """画面文脈 ``selection.element_type`` を学習側の語彙へ落とす（対象外なら ""）。

    ``_screen_selected_element_type``（正規化済み ctx を受ける版）と同じ規則。
    フロントは "formula"（教材埋め込みの語彙）を "equation" に写して送るが、旧
    クライアント・別経路からの素通しに備えて受け側でも吸収する。
    """
    raw = str(selection.get("element_type") or "").strip()
    if raw == "formula":
        raw = "equation"
    return raw if raw in LEARNING_ELEMENT_TYPES else ""


def _screen_selection_anchor_type(element_type: str) -> str:
    """画面文脈の要素型 → 構造帰属の粒度（``ANCHOR_TYPES``）。

    claim / equation はそのまま同名の粒度に当たる。component は概念ノード
    （``theory_components``）なので concept。figure は ``ANCHOR_TYPES`` に無いので
    設計 §5 の規律どおり**粗い粒度へ縮退**させる（chunk = 教材の箇所）。
    """
    if element_type in ANCHOR_TYPES:
        return element_type
    if element_type == "figure":
        return "chunk"
    return anchor_type_for_element(element_type)


def _screen_selection_for_anchor(
    body: LearningChatRequest, *, course_id: str
) -> dict | None:
    """痕跡帰属に使える画面文脈の ``selection``（無ければ None）。

    画面が別のコースを指しているなら丸ごと無視する（``_learning_screen_context_block``
    と同じ扱い）。正規化・語彙判定は core 側（SA1: 画面は参照しか渡さない）。
    """
    payload = getattr(body, "screen_context", None)
    if payload is None:
        return None
    try:
        ctx = normalize_screen_context(payload.model_dump())
    except Exception:  # pragma: no cover - 正規化は例外を出さない契約
        return None
    if ctx is None or ctx.screen != SCREEN_LEARNING:
        return None
    declared_course_id = str(ctx.selection.get("course_id") or "")
    if declared_course_id and declared_course_id != str(course_id):
        return None
    return dict(ctx.selection)


def _topic_material_segment_texts(
    topic: dict | None, figures_by_id: dict[str, dict] | None = None
) -> list[str]:
    """教材区画の本文を**表示順**で返す（P2-R3。配信と痕跡帰属の共通正本）。

    粒度の正本は ``core/lecture.py::build_topic_slides``（``===`` マーカーがあれば
    教員の明示分割、無く長ければ段落境界の自動ページ分割。決定論・非LLM）。
    受講表示・レクチャー・音声・readiness と同じ関数を通ることで、学習者が見る区画の
    並びと ``data-segment-index`` / :func:`resolve_selection_segment` の番号が一致する。

    ``figures_by_id`` を省略すると ``![[figure:id]]`` は原文のまま残るが、
    ``_display_length`` が未解決の図埋め込みも解決済み ``[[FIGURE_N]]`` と同じ長さに
    換算するため**ページ境界は変わらない**（``build_topic_slides`` の契約）。
    教材が無ければ空リスト。
    """
    if not isinstance(topic, dict) or not _topic_student_material(topic).strip():
        return []
    try:
        slides, _display, _spoken, _formulas = build_topic_slides(topic, figures_by_id)
    except Exception:  # noqa: BLE001 - 区画が決まらないだけ（配信・帰属は止めない）
        logger.warning("topic material segmentation failed", exc_info=True)
        return []
    return [str((slide or {}).get("display_text") or "") for slide in slides]


def _anchor_segment_texts(topic_info: dict | None) -> list[str] | None:
    """区画番号の解決材料（教材区画の本文・表示順）。無ければ None。

    ``get_topic_material`` が学習者へ配信する chunks と**同じ材料**（＝
    :func:`_topic_material_segment_texts` = ``build_topic_slides`` のページ）を使う
    （フロントの ``data-segment-index`` と同じ単位でなければ番号の意味が食い違う）。

    図埋め込みの解決（``figures_by_id``）はしない — ページ境界は解決の有無で
    変わらず、``[[FIGURE_N]]`` / ``![[figure:id]]`` のようなプレースホルダーは
    :func:`resolve_selection_segment` の照合キーから落ちるため、配信本文と同じ
    キーになる（P2-R13。同期パスにクエリを増やさない）。

    トピック本文が無い後方互換経路（PDF 復元チャンク）のために DB を引き直すことは
    しない — 材料が無ければ解決しない（推測しない）。
    """
    segments = _topic_material_segment_texts(topic_info or {})
    return segments or None


def _learner_selected_anchor(
    body: LearningChatRequest,
    *,
    screen_selection: dict | None = None,
    segment_texts: list[str] | None = None,
) -> dict | None:
    """発話時の明示アンカー（構造帰属・方法A）を非LLMで構築する。無ければ None。

    「どこ（anchor）」はこの操作で確定するが「どう（doubt_type）」までは分からないため
    unclassified のまま保持する（P4。方法B/C が後から補い得る）。

    優先順（学ぶ単位 P2-7・設計 §8）:

    1. 要素タップ（``element_id``）— 従来どおり ground truth。
    2. テキスト選択（``selection_text``）— 区画番号は ①クライアント申告
       （``selection_segment_id``）②``segment_texts`` との逐語一致 の順に解決し、
       どちらも決まらなければ ``anchor_id=""``（``seg_0`` を既定にしない = C-11 の是正）。
    3. 画面文脈の選択要素（``screen_selection``）— 学習者が要素チップを選んでいる状態での
       発話は明示アンカー。AI 候補（方法B）に回さず learner_selected で確定する。
    """
    if body.element_id:
        atype = anchor_type_for_element(body.element_type)
        # 出典系（reference/citation→chunk）はタップ元チャンクをアンカーにする
        anchor_id = body.chunk_id if (atype == "chunk" and body.chunk_id) else body.element_id
        return build_anchor_payload(
            anchor_type=atype,
            anchor_id=anchor_id,
            anchor_label=body.element_label or body.element_id,
            doubt_type="unclassified",
            attribution_source=ATTRIBUTION_LEARNER_SELECTED,
            evidence_quote="",
            reason="element_tap",
            confidence=1.0,
        )
    sel = (body.selection_text or "").strip()
    if sel:
        seg = body.selection_segment_id
        if seg is None and segment_texts:
            # 区画番号をクライアントが申告できなかったとき（レクチャー非再生など）は
            # 教材区画の本文との逐語一致で埋める。一意に決まらなければ None のまま。
            seg = resolve_selection_segment(segment_texts, sel)
        return build_anchor_payload(
            anchor_type="segment",
            anchor_id=f"seg_{int(seg)}" if seg is not None else "",
            anchor_label=(sel[:40] + "…") if len(sel) > 40 else sel,
            doubt_type="unclassified",
            attribution_source=ATTRIBUTION_LEARNER_SELECTED,
            evidence_quote=sel,
            reason="text_selection",
            confidence=1.0,
        )
    if screen_selection:
        element_type = _screen_selection_element_type(screen_selection)
        element_id = str(screen_selection.get("element_id") or "").strip()
        if element_type and element_id:
            label = str(screen_selection.get("element_label") or "").strip() or element_id
            return build_anchor_payload(
                anchor_type=_screen_selection_anchor_type(element_type),
                anchor_id=element_id,
                anchor_label=label,
                doubt_type="unclassified",
                attribution_source=ATTRIBUTION_LEARNER_SELECTED,
                evidence_quote="",
                reason="screen_selection",
                confidence=1.0,
            )
    return None


# ---------------------------------------------------------------------------
# アンカー優先ラダー（設計 docs/features/learning_ui_inspect_hover_design.md §7、
# IH6/IH7）: ホバー+ラッチ機能（Phase 3・フロント未実装）が element_label を自由文
# メッセージに添付して送ってきたときのために、既存の1 LLM コールへヒントを同梱する。
# 追加の分類・生成コールは作らない（IH6）。
# ---------------------------------------------------------------------------

_ANCHOR_LADDER_HINT_PREFIX = "[アンカーヒント] "


def _build_anchor_ladder_hint(
    body: LearningChatRequest, history: list[dict] | None,
) -> str | None:
    """アンカー優先ラダーのヒントブロックを構築する（設計 §7）。

    非LLM・副作用なしの純関数（DB・LLM を一切呼ばない）。既存の学習チャット system
    プロンプトへ追記する短いヒント文字列を返す。優先順位（設計 §7）:

      1. ラッチ中アンカー — ``element_label``（+ ``element_type``）が自由文メッセージに
         添付されている場合。既存の要素タップ typed 経路（``action="EXPLAIN_GRAPH_ELEMENT"``）
         は本関数の呼び出しに到達する前に早期 return するため、ここに渡ってくる
         ``element_label`` は常に「ラッチ後の自由文送信」（設計 §6.2、Phase 3 フロント
         実装分）由来になる。呼び出し側はこの関数を RAG 本文生成の直前（typed action /
         usage_help pre-route の早期 return より後段）でのみ呼ぶこと。
      2. 表示中のスライド / セグメント — ``position_anchor.segment_id`` /
         ``selection_segment_id``。
      3. 現在のトピック — 呼び出し側の user プロンプトに既にトピック名が入っているため、
         単独のランクとしては起動しない（ランク1のヒント文中で候補の一つとして言及するのみ）。
      4. 直近回答の第1根拠チャンク — ``history`` の直近 assistant メッセージが持つ
         ``sources[0]``（サーバ側の保存履歴・クライアント再送履歴のいずれにも同じ形で
         乗っている。§9 参照）。

    アンカー文脈が一切無ければ ``None``（従来と完全同一のプロンプトを維持する）。
    指示ではなくヒントとして書く（断定・強制をしない, IH6）。confidence 等の生数値は
    一切含めない（IH7）。
    """
    label = (body.element_label or body.element_id or "").strip()
    if label:
        anchor_type = anchor_type_for_element(body.element_type)
        type_label = ANCHOR_TYPE_LABELS.get(anchor_type, "")
        target = f"{type_label}〈{label}〉" if type_label else f"〈{label}〉"
        return (
            f"{_ANCHOR_LADDER_HINT_PREFIX}学習者は{target}に注目した状態でこの発言をしています。"
            f"発言がそれに関係する場合は{target}を最優先の文脈として答えてください。"
            "関係しない場合は、表示中のセクション・現在のトピック・直前の回答の根拠のうち"
            "最も近いものを選んで答えてください。"
            "回答の冒頭または末尾に、何について答えたかを一行で明示してください"
            "（例:「〈○○〉についてお答えしています」）。"
        )

    seg = None
    if isinstance(body.position_anchor, dict) and "segment_id" in body.position_anchor:
        seg = body.position_anchor.get("segment_id")
    if seg is None:
        seg = body.selection_segment_id
    if seg is not None:
        return (
            f"{_ANCHOR_LADDER_HINT_PREFIX}学習者は、いま表示している教材の区画に注目した"
            "状態でこの発言をしています。発言がその内容に関係する場合は、その文脈を優先"
            "して答えてください。"
        )

    for turn in reversed(history or []):
        if not isinstance(turn, dict) or turn.get("role") != "assistant":
            continue
        sources = turn.get("sources")
        if isinstance(sources, list) and sources:
            first = sources[0] if isinstance(sources[0], dict) else {}
            title = str(first.get("source_title") or "").strip()
            if title:
                return (
                    f"{_ANCHOR_LADDER_HINT_PREFIX}直前の回答は〈{title}〉を根拠にしています。"
                    "発言がその続きの話題であれば、その文脈を優先して答えてください。"
                )
        break  # 直近の assistant メッセージのみを見る（それより前へは遡らない）

    return None


# ---------------------------------------------------------------------------
# 画面文脈アダプター Phase 4（正本 docs/features/assistant_screen_adapter_design.md §11）
#
# 画面は**参照だけ**を渡し（SA1）、ここ（route）が権限3段
#   ①受講ゲート（呼び出し元が解決済みの course_data）
#   ②コース sources / scope_document_ids（grounding_document_ids）
#   ③各学習者射影の内部 SQL の ``ANY(:doc_ids)``
# を通した DTO を ``sources`` に組み、core の解決器（純関数・非LLM）が事実文にする。
#
# 規律:
# - **生テーブルを引かない**。学習者射影（component_context / element_context /
#   doubt の learner_ledger_line / landscape の learner_landscape_for_documents）が
#   持つ遮断（数値除去・内部 ID 遮断・scope 強制）を再実装しない（§11.3）。
# - **キャッシュはリクエスト内のみ**（プロセス跨ぎのキャッシュを作らない = §11.6）。
# - **fail-soft**。射影1本の例外はそのキーだけ None になり、全体が空なら
#   ``render_block`` が "" を返して従来と同一のプロンプトになる（SA2）。
# ---------------------------------------------------------------------------

#: 学習側で台帳を引ける要素型（``core.doubt.schema.TargetType`` に実在する型だけ）。
_SCREEN_LEDGER_TARGET_TYPES = {"component": "component", "claim": "claim"}

#: IK-1188: 出典カードに台帳の一行が描かれた対象の参照（app.js screenContextEntities の ``where`` と同じ語）。
SCREEN_SOURCE_CARD_LEDGER_WHERE = "source_card_ledger"
_SCREEN_SOURCE_CARD_LEDGER_TYPES = ("claim", "equation")


def _screen_source_card_ledgers(ctx, *, grounding_document_ids: set[str]) -> list[dict]:
    """``visible_entities`` のうち出典カードに台帳の一行が描かれた対象（参照だけ・SA1）の、記帳のある一行（IK-1188）。

    上限は ``MAX_LEARNING_VERIFICATION_FACTS``。主張は DB UUID のみ・式は画面の論文（``selection.document_id``）の中で
    引く。対象が grounding の論文に属さなければ落とす（SA2）。どこで失敗しても空へ縮退する。
    """
    from core.assistant_context.schema import MAX_LEARNING_VERIFICATION_FACTS

    refs: list[tuple[str, str]] = []
    for entity in getattr(ctx, "visible_entities", None) or []:
        if not isinstance(entity, dict) or str(entity.get("where") or "") != SCREEN_SOURCE_CARD_LEDGER_WHERE:
            continue
        target_type = str(entity.get("type") or "")
        target_id = str(entity.get("id") or "").strip()
        if target_type not in _SCREEN_SOURCE_CARD_LEDGER_TYPES or not target_id:
            continue
        if target_type == "claim" and not _is_db_uuid(target_id):
            continue
        if (target_type, target_id) in refs:
            continue
        refs.append((target_type, target_id))
        if len(refs) >= MAX_LEARNING_VERIFICATION_FACTS:
            break
    if not refs or not grounding_document_ids:
        return []
    document_id = str(ctx.selection.get("document_id") or "")
    lines: list[dict] = []
    session = _pg_session()
    try:
        for target_type, target_id in refs:
            try:
                line = learner_recorded_ledger_line_in_documents(
                    session, target_type, target_id,
                    document_id=document_id, allowed_document_ids=grounding_document_ids,
                )
            except Exception:  # noqa: BLE001
                logger.debug("screen_context: source card ledger failed", exc_info=True)
                session.rollback()
                continue
            if line:
                lines.append(line)
    finally:
        session.close()
    return lines


def _screen_selected_element_type(ctx) -> str:
    """``selection.element_type`` を学習側の語彙へ落とす（対象外なら ""）。"""
    raw = str(ctx.selection.get("element_type") or "").strip()
    # フロントは "formula"（教材埋め込みの語彙）を "equation" に写して送るが、
    # 旧クライアント・別経路からの素通しに備えて受け側でも吸収する。
    if raw == "formula":
        raw = "equation"
    return raw if raw in LEARNING_ELEMENT_TYPES else ""


def _screen_element_sources(
    ctx,
    *,
    course_id: str,
    topic_info: dict | None,
    course_data: dict | None = None,
    grounding_document_ids: set[str],
    preferred_document_ids: "tuple[str, ...]" = (),
    user_id: str = "",
) -> dict:
    """kind ``element`` の sources（選択チップ1件の射影 + evidence item）。

    ``preferred_document_ids`` は当該往復の焦点論文（``core.focus_document`` FD1）。
    論文をまたいで衝突する ID（``eq_5`` / ``comp_001``）は焦点の論文で先に解決する（FD4）。
    """
    element_type = _screen_selected_element_type(ctx)
    element_id = str(ctx.selection.get("element_id") or "").strip()
    if not element_type or not element_id:
        return {}

    preferred = tuple(d for d in (preferred_document_ids or ()) if d in grounding_document_ids)
    context = None
    if element_type == "component":
        # IK-1075: パネル（部品の文脈 API）と同じ解決点を通す — 凍結の ⚓ の後継が決まらなければ
        # 別の live 部品へ解決せず、「後継が決まっていません」の事実だけを AI へ渡す。
        context = resolve_learner_component_context(
            course_data or {}, element_id, course_id, set(grounding_document_ids),
            topic_id=str((topic_info or {}).get("id") or ""),
            preferred_document_ids=preferred,
            user_id=user_id,
        )
    elif element_type in CONTEXT_ELEMENT_TYPES:  # claim / equation
        context = (
            build_element_context(
                element_type, element_id, set(grounding_document_ids),
                preferred_document_ids=preferred,
            )
            if preferred
            else build_element_context(
                element_type, element_id, set(grounding_document_ids)
            )
        )

    # 題名だけの縮退材料。トピックに**公開済み**の参照からしか引かない
    # （build_topic_evidence_items の契約 — クライアント入力から任意 ID を解決しない）。
    item = None
    try:
        wanted = normalize_evidence_id(element_id)
        for candidate in build_topic_evidence_items(topic_info or {}):
            if str(candidate.get("kind") or "") != element_type:
                continue
            if normalize_evidence_id(candidate.get("id")) == wanted:
                item = candidate
                break
    except Exception:  # noqa: BLE001
        logger.debug("screen_context: evidence item lookup failed", exc_info=True)
        item = None

    return {"element_type": element_type, "context": context, "item": item}


def _screen_element_document_id(element: dict, ctx, grounding_document_ids: set[str]) -> str:
    """選択要素が由来する document_id（``grounding_document_ids`` 内のものだけ）。

    component は射影 DTO の ``instance.in_paper.document.id`` が正本。claim / equation /
    figure は学習者射影が document_id を返さないので、evidence item と画面の申告
    （参照 = SA1）を順に見て、**必ず grounding 集合への所属で検証**する（fail-closed）。
    """
    candidates: list[str] = []
    context = element.get("context")
    if isinstance(context, dict):
        document = ((context.get("instance") or {}).get("in_paper") or {}).get("document") or {}
        if isinstance(document, dict):
            candidates.append(str(document.get("id") or ""))
    item = element.get("item")
    if isinstance(item, dict):
        candidates.append(str(item.get("document_id") or ""))
    candidates.append(str(ctx.selection.get("document_id") or ""))
    for candidate in candidates:
        if candidate and candidate in grounding_document_ids:
            return candidate
    return ""


def _screen_simulation_run(
    ctx, *, user_id: str, grounding_document_ids: set[str]
) -> dict:
    """``selection.simulation_run_id`` が指す**本人の** run 行（無ければ ``{}``）。

    画面文脈 4-e（§11.17 / simulation_bridge_design.md §14.4）。fail-closed:
    UUID でない・行が無い・本人の所有でない（所有者の無い v1 の旧行を含む）・run の
    document が grounding の範囲外 → いずれも黙って空（他人の run の存在を明かさない）。
    """
    run_id = selected_simulation_run_id(getattr(ctx, "selection", None))
    if not run_id or not str(user_id or "").strip() or not grounding_document_ids:
        return {}
    session = _pg_session()
    try:
        run = simulation_store.get_run(session, run_id)
        # 第 22 周 (j): 共有した run への教員の判断の状態（run DTO と同じ `ledger_decision`）を解決器にも渡す。
        # 読めなければ無いだけ（事実文が 1 行減るだけで run 自体は落とさない）。
        if run and run.get("shared_at"):
            try:
                run = dict(run)
                run["ledger_decision"] = simulation_store.ledger_decisions_for_run(session, run_id)
            except Exception:  # noqa: BLE001
                logger.debug("screen_context: ledger decision lookup failed", exc_info=True)
    except Exception:  # noqa: BLE001 - 読めないなら載せないだけ（SA2）
        logger.debug("screen_context: simulation run lookup failed", exc_info=True)
        return {}
    finally:
        session.close()
    if not run or not simulation_store.is_owner(run, user_id):
        return {}
    # 範囲の判定は所属の検査であって論文の優先ではない（焦点論文の規則とは別）。
    run_document = str(run.get("document_id") or "")
    if run_document not in grounding_document_ids:
        return {}
    return run


#: 地図の場所に置かれた論文として画面文脈へ渡す題名の上限（IK-1031。SA7 の予算はコード定数）。
_SCREEN_ATLAS_NODE_MAX_PAPERS = 3


def _screen_atlas_node_sources(
    ctx, *, course_data: dict, grounding_document_ids: set[str]
) -> dict:
    """地図で開いた場所の事実の材料（IK-1031・SA1 / SA2 / DM1）。

    画面からは ``view.atlas_node_id``（参照）だけを受け、検証・承認の行はコースの分野の
    凍結骨格の状態キャッシュ（``GET /api/atlas/node`` と同じ行）から、論文は学習者向けの
    位置づけ射影（``learner_landscape_for_documents`` — 遮断はそちらの正本）から引く。
    論文の母集合は ``grounding_document_ids``（受講ゲート済みのコースの範囲）だけで、範囲を
    広げない（DM1）。どこかで引けなければその材料だけ欠く（fail-soft）。
    """
    node_id = str(ctx.view.get("atlas_node_id") or "").strip()
    if not node_id or not grounding_document_ids or not isinstance(course_data, dict):
        return {}
    out: dict = {"node_id": node_id}
    from core import atlas_state as _atlas_state
    from core import atlas_store as _atlas_store

    session = _pg_session()
    try:
        cartridge_id = _atlas_state.resolve_course_cartridge(session, course_data) or ""
        if cartridge_id:
            skeleton = _atlas_store.load_learner_skeleton(cartridge_id, session)
            if skeleton is not None:
                rows = _atlas_state.fetch_overlay_rows(session, cartridge_id, skeleton.version)
                row = next(
                    (r for r in rows or [] if r.get("entry_type") in ("node", "region")
                     and str(r.get("entry_id") or "") == node_id),
                    None,
                )
                if row is not None:
                    # IK-1059: 画面のパネル（routes/atlas_view.py）と同じ学習者の語に読み替えて渡す
                    # （AI に「パネルに出ている行」と言いながら別の文を渡さない）。
                    out["verify_line"] = label_vocab.learner_atlas_wording(
                        str(row.get("verify_line") or "")
                    )
                    out["endorse_line"] = label_vocab.learner_atlas_wording(
                        _atlas_state.learner_endorse_line(str(row.get("endorse_line") or ""))
                    )
    except Exception:  # noqa: BLE001
        logger.debug("screen_context: atlas node row unavailable", exc_info=True)
    finally:
        session.close()

    try:
        landscape = learner_landscape_for_documents(course_data, sorted(grounding_document_ids))
    except Exception:  # noqa: BLE001
        landscape = {}
    papers: list[dict] = []
    for document in (landscape or {}).get("documents") or []:
        if not isinstance(document, dict):
            continue
        title = str(document.get("title") or "").strip()
        if not title:
            continue
        for placement in document.get("placements") or []:
            if not isinstance(placement, dict):
                continue
            placed_at = {
                str(placement.get("node_id") or ""),
                str(placement.get("current_node_id") or ""),
            }
            if node_id in placed_at:
                papers.append({
                    "title": title,
                    "provenance_label": str(placement.get("provenance_label") or ""),
                })
                break
        if len(papers) >= _SCREEN_ATLAS_NODE_MAX_PAPERS:
            break
    out["papers"] = papers
    out["papers_resolved"] = bool(landscape)
    return out


def _screen_atlas_node_id(body: LearningChatRequest, *, course_id: str) -> str:
    """画面が分野の地図で開いている場所（``view.atlas_node_id``）。無ければ空文字。

    画面が別のコースを指しているなら無視する（``_screen_selection_for_anchor`` と同じ扱い）。
    """
    payload = getattr(body, "screen_context", None)
    if payload is None:
        return ""
    try:
        ctx = normalize_screen_context(payload.model_dump())
    except Exception:  # pragma: no cover - 正規化は例外を出さない契約
        return ""
    if ctx is None or ctx.screen != SCREEN_LEARNING:
        return ""
    declared_course_id = str(ctx.selection.get("course_id") or "")
    if declared_course_id and declared_course_id != str(course_id):
        return ""
    # 第 25 周 第 10 波（FD-note 4）: 今の往復で選んでいる場所（selection）を最後に開いた場所（view）より先に読む。
    return (
        str(ctx.selection.get("atlas_node_id") or "").strip()
        or str(ctx.view.get("atlas_node_id") or "").strip()
    )


def _screen_atlas_node_selected_now(body: LearningChatRequest, *, course_id: str) -> bool:
    """地図の場所を**今の往復で**選んでいるか（``selection.atlas_node_id`` があるか・FD-note 4）。

    ``view.atlas_node_id`` は「最後に開いた場所」で地図を閉じた後も残る。画面は地図を開いている
    間だけ ``selection`` に場所の参照を載せ、閉じたら落とす（app.js）。
    """
    selection = _screen_selection_for_anchor(body, course_id=course_id) or {}
    return bool(str(selection.get("atlas_node_id") or "").strip())


def _screen_atlas_node_document_ids(
    body: LearningChatRequest,
    *,
    course_id: str,
    course_data: dict,
    allowed_document_ids,
) -> "list[str] | None":
    """分野の地図で開いた場所に置かれた論文（焦点の④段の入力・FD-note 3）。

    画面が ``view.atlas_node_id`` を渡していなければ ``None``（地図の場所を開いていない）。
    開いていれば、コースの論文 ∩ スコープの中でその場所に配置のある document_id を返す
    （無ければ空 list — トピックの段は入れない）。論文の母集合と遮断は
    ``learner_landscape_for_documents`` の正本に任せ、範囲を広げない（FD2 = DM1）。
    """
    node_id = _screen_atlas_node_id(body, course_id=course_id)
    if not node_id:
        return None
    allowed = {str(d) for d in (allowed_document_ids or [])}
    scope = [d for d in list_course_source_document_ids(course_data) if str(d) in allowed]
    if not scope:
        return []
    try:
        landscape = learner_landscape_for_documents(course_data, sorted(scope))
    except Exception:  # noqa: BLE001
        logger.debug("focus: atlas node placements unavailable", exc_info=True)
        return []
    out: list[str] = []
    for document in (landscape or {}).get("documents") or []:
        if not isinstance(document, dict):
            continue
        document_id = str(document.get("document_id") or "")
        if not document_id or document_id not in allowed or document_id in out:
            continue
        for placement in document.get("placements") or []:
            if isinstance(placement, dict) and node_id in {
                str(placement.get("node_id") or ""),
                str(placement.get("current_node_id") or ""),
            }:
                out.append(document_id)
                break
    return out


def _screen_personal_map_sources(ctx, *, user_id: str) -> dict:
    """「わたしの地図」で見ている場所の材料（第 25 周 第 10 波・IK-1113・SA1 / SA2）。

    画面からは ``selection.personal_map_node_id``（本人の痕跡ノード）と任意の
    ``selection.personal_map_center_component_id``（点ビューの中心）だけを受け、事実は画面と同じ
    近傍関係ビューの正本 ``nearby_for_person_node`` で引く（本人の個人ネットワークに無いノードは
    None = 何も載せない・閲覧できない論文は ``user_can_view_document`` で外れる）。読めなければ空。
    """
    node_id = str(ctx.selection.get("personal_map_node_id") or "").strip()
    if not node_id or not user_id:
        return {}
    center = str(ctx.selection.get("personal_map_center_component_id") or "").strip() or None
    try:
        from core.personal_graph.nearby import nearby_for_person_node
        from services import user_can_view_document

        view = nearby_for_person_node(
            user_id, node_id, center_component_id=center, can_view_document=user_can_view_document,
        )
    except Exception:  # noqa: BLE001 - 読めないなら載せないだけ（SA2）
        logger.debug("screen_context: personal map nearby unavailable", exc_info=True)
        return {}
    if not isinstance(view, dict):
        return {}
    return {"node_id": node_id, "view": view}


def _normalized_ledger_refs(raw) -> list[dict]:
    """``[{type, id}]`` の参照（claim は UUID のみ・式は短い ID）。形の合わないものは落とす。"""
    out: list[dict] = []
    for ref in raw if isinstance(raw, list) else []:
        if not isinstance(ref, dict):
            continue
        target_type = str(ref.get("type") or "")
        target_id = str(ref.get("id") or "").strip()
        if target_type not in _SCREEN_SOURCE_CARD_LEDGER_TYPES or not target_id or len(target_id) > 160:
            continue
        if target_type == "claim" and not _is_db_uuid(target_id):
            continue
        item = {"type": target_type, "id": target_id}
        if item not in out:
            out.append(item)
    return out


def _carried_screen_document_id(screen_context) -> str:
    """画面が申告した焦点論文（式の台帳を引くときだけ使う）。無ければ空。"""
    try:
        selection = (screen_context.model_dump() if hasattr(screen_context, "model_dump") else {}).get("selection") or {}
    except Exception:  # noqa: BLE001
        return ""
    return str(selection.get("document_id") or "") if isinstance(selection, dict) else ""


def _previous_screen_ledger_refs(history: list | None, *, max_turns: int = 3) -> dict:
    """IK-1190: 直近 ``max_turns`` 手の assistant のうち、画面文脈で出典カードの台帳を渡した最初の手の参照。

    ``{"refs": [...], "turns_back": 何手前か}``。無ければ ``{"refs": [], "turns_back": None}``。
    """
    seen = 0
    for turn in reversed(list(history or [])):
        if not isinstance(turn, dict) or turn.get("role") != "assistant":
            continue
        seen += 1
        refs = _normalized_ledger_refs(turn.get(SCREEN_LEDGER_REFS_KEY))
        if refs:
            return {"refs": refs, "turns_back": seen}
        if seen >= max_turns:
            break
    return {"refs": [], "turns_back": None}


def _current_screen_ledger_refs(screen_context) -> list[dict]:
    """今の手の画面文脈が出典カードの台帳として申告した参照（重複除去用）。"""
    try:
        payload = screen_context.model_dump() if hasattr(screen_context, "model_dump") else dict(screen_context or {})
    except Exception:  # noqa: BLE001
        return []
    entities = [e for e in (payload or {}).get("visible_entities") or []
                if isinstance(e, dict) and str(e.get("where") or "") == SCREEN_SOURCE_CARD_LEDGER_WHERE]
    return _normalized_ledger_refs(entities)


def _carried_screen_ledger_block(
    history: list | None,
    screen_context,
    *,
    grounding_document_ids,
    document_id: str = "",
) -> tuple[str, dict]:
    """IK-1190: 前の手で画面文脈として渡した出典カードの台帳の一行を、次の手へ運ぶ（決定論・生成の呼び出しなし）。

    引用のある直近の手と同じく最大 3 手まで遡り、その手の参照を台帳の学習者向けの投影から引き直す
    （grounding の論文の中・記録のある行だけ — IK-1188 と同じゲート）。今の手の画面文脈にある参照は除く。
    上限は ``MAX_LEARNING_VERIFICATION_FACTS``。返り値は ``(ブロック, ログ用の内訳)``。
    """
    from core.assistant_context.resolvers.learning import source_card_ledger_facts
    from core.assistant_context.schema import BLOCK_HEADER_LEARNING_CARRIED, MAX_LEARNING_VERIFICATION_FACTS

    previous = _previous_screen_ledger_refs(history, max_turns=_CARRIED_LOOKBACK_TURNS)
    log: dict = {"from_turns_back": previous["turns_back"], "candidates": len(previous["refs"]),
                 "already_in_screen": 0, "carried_refs": []}
    if not previous["refs"]:
        return "", log
    # 集合か、集合を返す呼び出し（前の手に参照があるときだけ引く）
    grounding_document_ids = set(grounding_document_ids() if callable(grounding_document_ids) else grounding_document_ids or ())
    if not grounding_document_ids:
        return "", log
    current = _current_screen_ledger_refs(screen_context)
    refs = [r for r in previous["refs"] if r not in current]
    log["already_in_screen"] = len(previous["refs"]) - len(refs)
    refs = refs[:MAX_LEARNING_VERIFICATION_FACTS]
    if not refs:
        return "", log
    lines: list[dict] = []
    session = _pg_session()
    try:
        for ref in refs:
            try:
                line = learner_recorded_ledger_line_in_documents(
                    session, ref["type"], ref["id"],
                    document_id=document_id, allowed_document_ids=grounding_document_ids,
                )
            except Exception:  # noqa: BLE001
                logger.debug("carry: screen ledger line failed", exc_info=True)
                session.rollback()
                continue
            if line:
                lines.append(line)
                log["carried_refs"].append(dict(ref))
    finally:
        session.close()
    facts = source_card_ledger_facts({"source_card_ledgers": lines})
    if not facts:
        log["carried_refs"] = []
        return "", log
    block = render_block(facts, header=BLOCK_HEADER_LEARNING_CARRIED, max_chars=MAX_BLOCK_CHARS_LEARNING)
    return block, log


def _add_source_card_ledgers(sources: dict, ctx, *, wanted, grounding_document_ids: set[str]) -> None:
    """選択した要素の台帳が無いとき、出典カードに描かれた台帳の一行を ``sources["source_card_ledgers"]`` に足す（IK-1188）。"""
    if wanted is not None and "verification" not in wanted:
        return
    try:
        lines = _screen_source_card_ledgers(ctx, grounding_document_ids=grounding_document_ids)
    except Exception:  # noqa: BLE001
        logger.debug("screen_context: source card ledgers failed", exc_info=True)
        lines = []
    if lines:
        sources["source_card_ledgers"] = lines


def _screen_method_card(ctx) -> dict:
    """``selection.method_card_key`` が指す**凍結版の**手法のカードの学習者向け DTO（無ければ ``{}``）。

    手法のカード Phase 4（method_cards_design.md §8.2・MC-O1）。凍結版の無いカード・形の違うキー・
    DB に届かない場合は黙って空（SA2）。AI を呼ばない。
    """
    key = selected_method_card_key(getattr(ctx, "selection", None))
    if not key:
        return {}
    from core.method_cards import learner as method_card_learner
    from core.method_cards import store as method_card_store

    session = _pg_session()
    try:
        cards = method_card_store.load_frozen_cards(session)
    except Exception:  # noqa: BLE001 - 読めないなら載せないだけ（SA2）
        logger.debug("screen_context: method card lookup failed", exc_info=True)
        return {}
    finally:
        session.close()
    dto = method_card_learner.build_learner_card_dto(cards, key)
    return dto if dto.get("available") else {}


def _learning_screen_sources(
    ctx,
    *,
    course_id: str,
    course_data: dict,
    topic_info: dict | None,
    grounding_document_ids: set[str],
    kinds: tuple[str, ...] | None = None,
    preferred_document_ids: "tuple[str, ...]" = (),
    user_id: str = "",
    include_atlas_node: bool = False,
) -> dict:
    """画面文脈の解決に渡す ``sources``（§11.3 の契約）を権限ゲート内で組む。

    ``include_atlas_node=True`` は casual（音声）でも利用者が地図で選んだ場所を引く（IK-1049）。

    ``grounding_document_ids`` が空なら**何も引かない**（fail-closed）。
    ``selection.course_id`` が URL の course_id と一致しないときは呼び出し側で弾く。
    ``kinds`` で解決する種別が絞られているときは、**その種別が使う射影しか引かない**
    （``cycle_mode="elicit"`` は表示モードの事実だけなので DB を1本も引かない）。
    """
    if not grounding_document_ids:
        return {}
    wanted = None if kinds is None else set(kinds)
    if wanted is not None and not wanted & {
        "element", "verification", "placement", "simulation", "method_card"
    }:
        return {}

    sources: dict = {}
    if wanted is None or "method_card" in wanted:
        method_card = _screen_method_card(ctx)
        if method_card:
            sources["method_card"] = method_card
    if wanted is None or "simulation" in wanted:
        simulation_run = _screen_simulation_run(
            ctx, user_id=user_id, grounding_document_ids=grounding_document_ids
        )
        if simulation_run:
            sources["simulation"] = simulation_run
    if wanted is not None and not wanted & {"element", "verification", "placement"}:
        return sources

    # IK-1031: 分野の地図で開いた場所（参照 = node_id だけを画面から受ける）の、詳細パネルに
    # 出ている検証・承認の行と、そこに置かれたこのコースの論文の題名（最大 3）。
    # IK-1049（第 7 波）: casual でも利用者の明示の選択なので引く（kinds は要素だけのまま）。
    if wanted is None or include_atlas_node:
        try:
            atlas_node = _screen_atlas_node_sources(
                ctx, course_data=course_data, grounding_document_ids=grounding_document_ids,
            )
        except Exception:  # noqa: BLE001
            logger.debug("screen_context: atlas node projection failed", exc_info=True)
            atlas_node = {}
        if atlas_node:
            sources["atlas_node"] = atlas_node
        # 第 25 周 第 10 波（IK-1113）: 「わたしの地図」で見ている場所（参照 = 本人の痕跡ノード id と
        # 点ビューの中心だけを画面から受ける）。事実は近傍関係ビューの正本で引く。
        personal_map = _screen_personal_map_sources(ctx, user_id=user_id)
        if personal_map:
            sources["personal_map"] = personal_map

    try:
        element = _screen_element_sources(
            ctx,
            course_id=course_id,
            topic_info=topic_info,
            course_data=course_data,
            grounding_document_ids=grounding_document_ids,
            preferred_document_ids=preferred_document_ids,
            user_id=user_id,
        )
    except Exception:  # noqa: BLE001
        logger.debug("screen_context: element projection failed", exc_info=True)
        element = {}
    if element:
        sources["element"] = element

    if not element:
        _add_source_card_ledgers(sources, ctx, wanted=wanted, grounding_document_ids=grounding_document_ids)
        return sources

    # 台帳（SL1 の閉世界語彙のまま）。対象型は台帳に実在する型だけ・ID は DB UUID のみ
    # （agent 側 ID では台帳行を引けないので引きにいかない）。
    ledger_target = _SCREEN_LEDGER_TARGET_TYPES.get(str(element.get("element_type") or ""))
    if ledger_target and (wanted is None or "verification" in wanted):
        context = element.get("context")
        target_id = ""
        if isinstance(context, dict):
            target_id = str(
                context.get("component_id") or context.get("element_id") or ""
            ).strip()
        if target_id and _is_db_uuid(target_id):
            session = _pg_session()
            try:
                # IK-0899: 台帳の行キーは論文を含む（要素の論文で引く）。
                # IK-1147: 行が無ければ部品の説明の一行と同じ「記録はまだありません」を渡す
                # （要素は grounding の範囲で解決済み = 教材に実在する）。
                _ledger_document = _screen_element_document_id(element, ctx, grounding_document_ids) or None
                line = learner_ledger_line(
                    session, ledger_target, target_id, document_id=_ledger_document,
                ) or learner_unrecorded_ledger_line(
                    session, ledger_target, target_id, document_id=_ledger_document,
                )
                if line:
                    sources["ledger"] = line
            except Exception:  # noqa: BLE001
                logger.debug("screen_context: ledger projection failed", exc_info=True)
            finally:
                session.close()
    if "ledger" not in sources:
        _add_source_card_ledgers(sources, ctx, wanted=wanted, grounding_document_ids=grounding_document_ids)

    # 分野の地図での位置づけ（出所ラベルを剥がさない = §11.13-1）。
    document_id = (
        _screen_element_document_id(element, ctx, grounding_document_ids)
        if (wanted is None or "placement" in wanted)
        else ""
    )
    if document_id:
        try:
            landscape = learner_landscape_for_documents(course_data, [document_id])
            if (landscape or {}).get("documents"):
                sources["landscape"] = landscape
        except Exception:  # noqa: BLE001
            logger.debug("screen_context: landscape projection failed", exc_info=True)

    return sources


def _learning_screen_context_block(
    body: LearningChatRequest,
    *,
    course_id: str,
    course_data: dict,
    topic_info: dict | None,
    grounding_document_ids: set[str],
    kinds: tuple[str, ...] | None = None,
    preferred_document_ids: "tuple[str, ...]" = (),
    user_id: str = "",
    selected_atlas_node: bool = False,
    diag: dict | None = None,
) -> tuple[str, bool]:
    """``(事実文ブロック, 台帳由来の事実を含むか)``。解決できなければ ``("", False)``。

    ``diag`` を渡すと、ブロックに載った事実の kind ごとの件数（``kinds``）と ``has_ledger`` を書き込む
    （IK-1188 追補: chat_context ログの画面文脈の内訳。挙動は不変）。

    ``kinds`` は ``cycle_mode="elicit"`` のときに ``("view",)`` を渡す
    （問いの答えを手渡さない = §11.5）。どこで失敗しても空文字へ縮退する（SA2）。
    """
    payload = getattr(body, "screen_context", None)
    if payload is None:
        return "", False
    try:
        ctx = normalize_screen_context(payload.model_dump())
    except Exception:  # pragma: no cover - 正規化は例外を出さない契約
        return "", False
    if ctx is None or ctx.screen != SCREEN_LEARNING:
        return "", False
    # §11.2: 画面の ``selection.segment_id`` は ``selection_segment_id``（サーバが既に
    # 痕跡記録で信頼している明示アンカー）の写しであってよい。両方あって食い違えば
    # 後者を優先し、事実文に載る区画番号がクライアント申告だけで決まらないようにする。
    if body.selection_segment_id is not None:
        ctx = dataclasses.replace(
            ctx,
            selection={**ctx.selection, "segment_id": str(int(body.selection_segment_id))},
        )
    # 画面が別のコースを指しているなら丸ごと無視する（Phase 1 の document 不一致と同じ
    # 扱い。センチネル course_id の経路でも「一致しなければ無視」でよい = §11.3）。
    declared_course_id = str(ctx.selection.get("course_id") or "")
    if declared_course_id and declared_course_id != str(course_id):
        return "", False

    try:
        sources = _learning_screen_sources(
            ctx,
            course_id=course_id,
            course_data=course_data,
            topic_info=topic_info,
            grounding_document_ids=grounding_document_ids,
            kinds=kinds,
            preferred_document_ids=preferred_document_ids,
            user_id=user_id,
            include_atlas_node=selected_atlas_node,
        )
    except Exception:  # noqa: BLE001
        logger.debug("screen_context: sources assembly failed", exc_info=True)
        sources = {}

    try:
        facts = resolve_screen_context(ctx, sources, kinds=kinds)
        # IK-1049（第 7 波）: casual は表示モードの事実（kind view）を渡さないが、利用者が地図で
        # 選んだ場所の事実（名前・札の文・パネルの行・置かれた論文）は要素と同じく渡す。
        if selected_atlas_node:
            facts = list(facts) + resolve_selected_atlas_node(ctx, sources)
        block = render_block(
            facts,
            header=BLOCK_HEADER_LEARNING,
            max_chars=MAX_BLOCK_CHARS_LEARNING,
        )
    except Exception:  # pragma: no cover - resolve/render は例外を出さない契約
        logger.debug("screen_context: resolution failed", exc_info=True)
        return "", False
    if not block:
        return "", False
    # 台帳由来の事実が**実際にブロックへ載ったとき**だけ、出力側の拘束（SL1 の言い換え
    # 防止）を足す（§11.13-2 の2段構え。事実が無いのに拘束だけ足さない — 予算超過で
    # 落ちた場合・kinds で verification を外した場合も「載っていない」に含める）。
    has_ledger = False
    if kinds is None or "verification" in set(kinds):
        try:
            verification_facts = resolve_screen_context(ctx, sources, kinds=("verification",))
        except Exception:  # pragma: no cover - resolve は例外を出さない契約
            verification_facts = []
        has_ledger = any(fact and fact in block for fact in verification_facts)
    if diag is not None:
        diag["has_ledger"] = has_ledger
        # IK-1190: この手のブロックに載った出典カードの台帳の参照（次の手へ運ぶため assistant の手に焼き込む）
        from core.assistant_context.resolvers.learning import source_card_ledger_facts

        diag["ledger_refs"] = [
            {"type": str(line.get("target_type") or ""), "id": str(line.get("target_id") or "")}
            for line in (sources.get("source_card_ledgers") or [])
            if isinstance(line, dict)
            and any(f in block for f in source_card_ledger_facts({"source_card_ledgers": [line]}))
        ]
        diag["kinds"] = _screen_block_kind_counts(ctx, sources, block, kinds=kinds)
        if selected_atlas_node:
            diag["kinds"]["selected_atlas_node"] = sum(
                1 for fact in resolve_selected_atlas_node(ctx, sources) if fact and fact in block
            )
    return block, has_ledger


def _screen_block_kind_counts(ctx, sources: dict, block: str, *, kinds) -> dict[str, int]:
    """ブロックに実際に載った事実の kind ごとの件数（診断用・決定論・DB を引かない）。"""
    wanted = None if kinds is None else set(kinds)
    counts: dict[str, int] = {}
    for kind in registered_kinds(SCREEN_LEARNING):
        if wanted is not None and kind not in wanted:
            continue
        try:
            facts = resolve_screen_context(ctx, sources, kinds=(kind,))
        except Exception:  # pragma: no cover - resolve は例外を出さない契約
            facts = []
        n = sum(1 for fact in facts if fact and fact in block)
        if n:
            counts[kind] = n
    return counts


# ---------------------------------------------------------------------------
# 知識の転用層 P4-2（knowledge_transfer_design.md §5）— RAG の構造 1 hop
#
# 「chunk 近傍 → その chunk に結ばれた主張 → 理論の骨格（main 層）のノード」を
# **決定論・LLM 0 回・embedding 0 回**（KT3）で解決し、SA層の kind
# ``retrieved_structure`` として当該ターンへ渡す。入口は画面の申告ではなく**回答に
# 採用した出典**（``cited_sources``）なので、``screen_context`` が無いターンでも働く。
#
# 権限（KT6）: 当該ターンの ``allowed_document_ids`` を ``ANY(:doc_ids)`` で SQL に
# 直接強制する（discuss の ``all_visible`` でも**検索範囲と同一**で、構造側で広げない）。
# 取得の失敗はすべて握って空へ縮退する（対話を止めない = SA2）。
# ---------------------------------------------------------------------------

#: 1回の解決で読む主張行の上限（出典は最大8件・出典あたり2主張なので十分な余裕）。
_RETRIEVED_STRUCTURE_ROW_LIMIT = 200

#: 1回の解決で読む理論操作グラフの document 数の上限（出典が散っても有界にする）。
_RETRIEVED_STRUCTURE_MAX_DOCUMENTS = 4


def _retrieved_structure_claims(
    chunk_ids: list[str], document_ids: list[str]
) -> list[dict]:
    """採用チャンクに結ばれた live の主張行を読む（DB 読み 1 本目）。

    ``origin='equation_synthesis'`` は本文が式そのもの（§5 で v1 対象外）なので除く。
    superseded の除外は live ビューが担う（KO5）。
    """
    if not chunk_ids or not document_ids:
        return []
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(
                f"""
                SELECT id::text AS id,
                       chunk_id::text AS chunk_id,
                       document_id::text AS document_id,
                       text,
                       claim_type,
                       COALESCE(agent_claim_id, '') AS agent_claim_id,
                       source_scope
                FROM theory_claims_live
                WHERE chunk_id = ANY(CAST(:chunk_ids AS uuid[]))
                  AND document_id = ANY(CAST(:doc_ids AS uuid[]))
                  AND COALESCE(origin, '') <> 'equation_synthesis'
                ORDER BY chunk_id, created_at, id
                LIMIT {_RETRIEVED_STRUCTURE_ROW_LIMIT}
                """
            ),
            {"chunk_ids": chunk_ids, "doc_ids": document_ids},
        ).mappings().fetchall()
    finally:
        session.close()
    return [dict(row) for row in (rows or [])]


def _retrieved_structure_node_index(document_id: str) -> dict[str, dict]:
    """``claim 参照 ID → main 層ノード``（DB 読み 2 本目・detail / debug は使わない）。

    グラフ側の ``linked_claim_ids`` は DB UUID / agent 側 claim ID のどちらでも
    入りうるので、キーは正規化せずそのまま引けるようにする。
    """
    graph = load_latest_graph(document_id) or {}
    index: dict[str, dict] = {}
    for node in (graph.get("nodes") or []):
        if not isinstance(node, dict):
            continue
        if str(node.get("graph_layer") or "main") != "main":
            continue
        entry = {
            "label": str(node.get("label") or ""),
            "display_label": str(node.get("display_label") or ""),
        }
        for claim_id in (node.get("linked_claim_ids") or []):
            key = str(claim_id or "").strip()
            if key:
                index.setdefault(key, entry)
    return index


def _retrieved_structure_sources(
    cited_sources: list[dict], allowed_document_ids
) -> dict:
    """SA層 kind ``retrieved_structure`` の ``sources`` を組む（§5 の射影）。

    戻り値は ``{"sources": [{"index": "1", "claims": [{text, claim_type, node}]}]}``。
    数値（一致度・件数）は持たせない（KT7）。解決できなければ ``{}``。
    """
    document_ids = [str(d) for d in (allowed_document_ids or []) if str(d or "").strip()]
    if not cited_sources or not document_ids:
        return {}
    # 出典番号は cited_sources と 1 対 1（同じ chunk が複数回出ることはない）。
    index_by_chunk: dict[str, str] = {}
    for source in cited_sources:
        chunk_id = str((source or {}).get("chunk_id") or "").strip()
        index = str((source or {}).get("index") or "").strip()
        if chunk_id and index and _is_db_uuid(chunk_id):
            index_by_chunk.setdefault(chunk_id, index)
    if not index_by_chunk:
        return {}

    try:
        rows = _retrieved_structure_claims(list(index_by_chunk), document_ids)
    except Exception:  # noqa: BLE001
        logger.debug("retrieved_structure: claim projection failed", exc_info=True)
        return {}
    if not rows:
        return {}

    grouped: dict[str, list[dict]] = {}
    for row in rows:
        index = index_by_chunk.get(str(row.get("chunk_id") or ""))
        if not index:
            continue
        bucket = grouped.setdefault(index, [])
        if len(bucket) >= MAX_LEARNING_RETRIEVED_CLAIMS_PER_SOURCE:
            continue
        bucket.append(row)
    if not grouped:
        return {}

    # 理論の骨格は document ごとに1回だけ読む（有界）。失敗した document は node なし。
    node_indexes: dict[str, dict[str, dict]] = {}
    for row in (claim for bucket in grouped.values() for claim in bucket):
        document_id = str(row.get("document_id") or "")
        if not document_id or document_id in node_indexes:
            continue
        if len(node_indexes) >= _RETRIEVED_STRUCTURE_MAX_DOCUMENTS:
            continue
        try:
            node_indexes[document_id] = _retrieved_structure_node_index(document_id)
        except Exception:  # noqa: BLE001
            logger.debug("retrieved_structure: graph projection failed", exc_info=True)
            node_indexes[document_id] = {}

    entries: list[dict] = []
    for index in sorted(grouped, key=lambda value: (len(value), value)):
        claims: list[dict] = []
        for row in grouped[index]:
            node_index = node_indexes.get(str(row.get("document_id") or ""), {})
            keys = [str(row.get("id") or ""), str(row.get("agent_claim_id") or "")]
            scope = row.get("source_scope")
            if isinstance(scope, dict):
                keys.extend(str(v or "") for v in (scope.get("legacy_ids") or []))
            node = None
            for key in keys:
                if key and key in node_index:
                    node = node_index[key]
                    break
            claims.append(
                {
                    "text": str(row.get("text") or ""),
                    "claim_type": str(row.get("claim_type") or ""),
                    "node": node,
                }
            )
        if claims:
            entries.append({"index": index, "claims": claims})
    return {"sources": entries} if entries else {}


def _learning_retrieved_structure_block(
    cited_sources: list[dict], allowed_document_ids
) -> str:
    """検索由来の構造ブロック（§5）。解決できなければ ``""``（従来と同一のプロンプト）。"""
    try:
        sources = _retrieved_structure_sources(cited_sources, allowed_document_ids)
    except Exception:  # noqa: BLE001
        logger.debug("retrieved_structure: sources assembly failed", exc_info=True)
        return ""
    if not sources:
        return ""
    ctx = normalize_screen_context({"screen": SCREEN_LEARNING})
    try:
        facts = resolve_screen_context(
            ctx, {"retrieved_structure": sources}, kinds=("retrieved_structure",)
        )
        return render_block(
            facts,
            header=BLOCK_HEADER_RETRIEVED,
            max_chars=MAX_BLOCK_CHARS_LEARNING,
        )
    except Exception:  # pragma: no cover - resolve/render は例外を出さない契約
        logger.debug("retrieved_structure: resolution failed", exc_info=True)
        return ""


# 方法C の1タップ選択肢（unclassified は「その他」として提示しない — 未選択のまま
# 閉じれば unclassified が保たれる）
#: 方法C の確認プロンプトの見出し（何を選ぶ欄か。画面 app.js の見出しと同じ文）。
ANCHOR_CONFIRM_PROMPT = "この疑問はどれに近いですか？（任意・1タップ）"
_ANCHOR_CONFIRM_DOUBT_OPTIONS = [
    {"doubt_type": d, "label": DOUBT_TYPE_LABELS[d]}
    for d in ("definition", "justification_gap", "premise", "prior_conflict", "scope", "connection")
]


def _document_id_for_material(material_id: str | None) -> str | None:
    """学習チャットの ``material_id``（``documents.source_path``）を ``documents.id``
    （UUID 文字列）へ解決する（Phase 2 §5.3: element_explanations は document_id
    スコープのため）。既存の Phase 4 ヘルパー（``routes.lecture._resolve_course_document_ids``）
    をそのまま再利用する（1件解決も含め同じ関数で扱う）。
    """
    mid = str(material_id or "").strip()
    if not mid:
        return None
    ids = _resolve_course_document_ids([mid])
    return ids[0] if ids else None


def _element_explanation_ref_for_graph_context(context: dict) -> tuple[str, str] | None:
    """グラフ要素ポップアップの (element_type, element_id) を、element_explanations の
    ポリモーフィック語彙（figure/theory_component/theory_claim/equation）へマップする。

    現状 ``services._derive_graph_mentions`` が生成する graph_mentions は、legacy な
    ``documents.knowledge_graph``（PaperStructure 由来の concept/relationship）と
    TeX 由来の citation/reference のみで、これらは theory_components/theory_claims と
    ID 体系が異なるため対応不能（誤結合を避けるためマップしない）。唯一 ``formula`` は
    ``chunks.formulas[].id`` が equation_semantics の ``equation_id`` と同一の ID 体系
    （``persist_equation_previews_to_chunks`` 参照）のため ``equation`` としてマップできる。
    ``element_type in ('component','theory_component')`` / ``('claim','theory_claim')`` は
    現状フロント（app.js）が C層（component_explanations）の別導線へバイパスしており本関数
    には到達しない想定だが、将来この endpoint 経由で来ても正しく解決できるよう対応させておく。

    注意（2026-07-19 確認・未修正 — 現状フロント未到達のため対応は将来の課題）:
    ``context.get("element_id")`` をそのまま ``ELEMENT_TYPE_COMPONENT``/``ELEMENT_TYPE_CLAIM``
    として返すが、``element_explanations`` の theory_component/theory_claim 行は
    ``_stage_contextual_explanation`` が ``persist_claims_components_graph`` より前に走る
    ため agent 側 ID（``ComponentRecord.component_id`` / ``ClaimObjectRecord.claim_id``）で
    保存されている（``contextual_explanation_inputs.py`` 冒頭 docstring）。この
    ``context.get("element_id")`` が DB UUID（例えば component_graph node id 由来）だと、
    直後の ``approved_for_elements`` は ``core.deliberation.decomposition.
    explanations_for_element`` と同じ ID 形式の不一致で行を引けない可能性がある
    （decomposition.py 側は :func:`core.deliberation.decomposition._agent_id_candidates_for_focus`
    で修正済み。本関数を実際に配線する際は同じ legacy_ids 突合を適用すること）。
    """
    target_formula = context.get("target_formula")
    if isinstance(target_formula, dict):
        formula_id = str(target_formula.get("id") or "").strip()
        if formula_id:
            return (element_explanations.ELEMENT_TYPE_EQUATION, formula_id)

    element_type = str(context.get("element_type") or "").strip()
    element_id = str(context.get("element_id") or "").strip()
    if element_id and element_type in ("component", element_explanations.ELEMENT_TYPE_COMPONENT):
        return (element_explanations.ELEMENT_TYPE_COMPONENT, element_id)
    if element_id and element_type in ("claim", element_explanations.ELEMENT_TYPE_CLAIM):
        return (element_explanations.ELEMENT_TYPE_CLAIM, element_id)
    return None


def _approved_graph_element_answer(
    context: dict,
    element_label: str,
    source_title: str,
) -> str | None:
    """承認済み element_explanations があれば、それを主文にした回答を組み立てる（Phase 2 §5.3）。

    学習者ポップアップの優先順位: approved contextual → C層承認済み（別導線、
    ``showComponentExplanations`` 等）→ ローカル生成。本関数が None を返す場合は
    呼び出し側が既存のローカル生成へフォールバックする。

    contextual を主文にし、generic があれば「一般には…」として続ける
    （既存の出典表記 ``[出典: ...]`` の流儀は維持）。``approved_for_elements`` は
    ``status='approved'`` の行のみ返すため candidate/dismissed/superseded は混入しない
    （E2）。confidence 等の生値は使わず body 文字列のみを組み込む。
    """
    element_ref = _element_explanation_ref_for_graph_context(context)
    if element_ref is None:
        return None
    document_id = _document_id_for_material(context.get("material_id"))
    if not document_id:
        return None

    session = _pg_session()
    try:
        approved = element_explanations.approved_for_elements(session, document_id, [element_ref])
    except Exception:
        logger.warning("Failed to load approved element_explanations for graph element", exc_info=True)
        return None
    finally:
        session.close()

    rows = approved.get(element_ref) or []
    contextual_body = next(
        (
            r.get("body") for r in rows
            if r.get("kind") == element_explanations.KIND_CONTEXTUAL and r.get("body")
        ),
        None,
    )
    generic_body = next(
        (
            r.get("body") for r in rows
            if r.get("kind") == element_explanations.KIND_GENERIC and r.get("body")
        ),
        None,
    )
    if not contextual_body and not generic_body:
        return None

    lines = [f"**{element_label}** について説明します。", ""]
    if contextual_body:
        lines.append(contextual_body)
        lines.append("")
    if generic_body:
        lines.append(f"一般には、{generic_body}")
        lines.append("")
    lines.append(f"[出典: 『{source_title}』]")
    return "\n".join(lines).strip()


def _generate_graph_element_explanation(
    *,
    user_id: str,
    course_id: str,
    topic_id: str,
    course_title: str,
    topic_title: str,
    course_data: dict,
    body: LearningChatRequest,
    on_llm_call: Callable[[], None] | None = None,
) -> LearningChatResponse:
    """グラフ要素サジェストのクリックを、通常チャットとは独立して処理する。"""
    if not body.chunk_id or not body.element_id:
        raise HTTPException(status_code=400, detail="EXPLAIN_GRAPH_ELEMENT requires chunk_id and element_id")

    # レビュー確定の修正1（セキュリティ / DM2）: 主チャンク取得に可視性ゲートが無く、
    # 受講中の学習者が任意の chunk_id を送るだけで他教員の Private 論文の本文・数式・
    # 承認済み説明を引き出せていた。get_chunk_claim_refs と同じ複合集合
    # （コース sources ∪ 本人可視 document）を必須引数として渡し、範囲外の chunk_id は
    # 「チャンクが見つからない」（下の 404）へ落とす。
    allowed_document_ids = set(list_course_source_document_ids(course_data)) | set(
        list_visible_document_ids(user_id)
    )
    context = get_graph_element_context(
        course_data,
        body.chunk_id,
        body.element_id,
        body.element_type,
        body.element_label,
        allowed_document_ids=allowed_document_ids,
    )
    if not context:
        raise HTTPException(status_code=404, detail="Chunk not found")

    element_label = context.get("element_label") or body.element_label or body.element_id
    instructor_id = context.get("instructor_id")
    material_id = context.get("material_id")
    source_title = context.get("source_title") or "教材"
    user_message = body.message or f"{element_label}を説明"

    # Phase 2 §5.3: 承認済み element_explanations があれば最優先で使い、ローカル LLM 生成
    # をスキップする（candidate/dismissed/superseded・confidence 生値は出さない、E2/E6）。
    approved_answer = _approved_graph_element_answer(context, element_label, source_title)
    if approved_answer is not None:
        persist_chat_history(
            user_id, course_id, topic_id,
            body.history, user_message, approved_answer,
        )
        return LearningChatResponse(
            answer=approved_answer, course_update=None, shape=verbatim_shape_dto(approved_answer),
        )

    degraded = False
    graph_description = (context.get("graph_description") or "").strip()
    related_chunks = context.get("related_chunks") or []
    target_formula = context.get("target_formula") or {}
    target_formula_latex = str(target_formula.get("latex") or "").strip() if isinstance(target_formula, dict) else ""

    if graph_description:
        answer = (
            f"**{element_label}** について説明します。\n\n"
            f"{graph_description}\n\n"
            f"現在のチャンクでは、この要素が周辺の議論を理解するための足場になります。"
            f"[出典: 『{source_title}』]"
        )
    else:
        related_block = "\n\n".join(
            f"[出典: 『{r.get('source_title') or source_title}』]\n{r.get('text', '')[:1200]}"
            for r in related_chunks[:3]
        )
        personal = get_personal_layer(user_id, course_id)
        # チャット型AI支援の共通基盤整理 §2-2: 直近6件・2000字/件へウィンドウ化
        # （正本ユーティリティへの委譲。挙動は現行とほぼ同一）。
        recent_history = "\n".join(
            f"{h.get('role')}: {h.get('content', '')}"
            for h in window_history(body.history, max_messages=6, max_chars=2000)
        )
        response_persona = course_persona_settings(course_data)["response_persona"]
        persona_instruction = persona_prompt(response_persona, target="response")
        params = get_llm_params("standard")
        prompt = (
            f"あなたは「{course_title}」の学習を支援するチューターです。\n"
            f"現在のトピック: {topic_title}\n"
            f"説明対象: {element_label} ({context.get('element_type')})\n\n"
            + (f"口調設定:\n{persona_instruction}\n\n" if persona_instruction else "")
            + (
                f"対象数式（この式を必ずそのまま使って説明すること）:\n"
                f"$${target_formula_latex}$$\n\n"
                if target_formula_latex else ""
            )
            + f"現在表示中のチャンク:\n{context.get('chunk_text', '')[:2400]}\n\n"
            f"関連教材:\n{related_block or '明示的な説明は見つかりませんでした。'}\n\n"
            f"学習者の個人レイヤー:\n{personal}\n\n"
            f"直近の会話:\n{recent_history}\n\n"
            "上記を踏まえ、学生に合わせて説明してください。"
            "既存教材に明示的な説明がない場合は、現在のチャンクの文脈から補って説明してください。"
            "数式が関係する場合は、インライン数式は必ず $...$、別行数式は必ず $$...$$ で囲んでください。"
            "裸の \\mathcal や \\frac など、区切り文字のないLaTeXコマンドは出力しないでください。"
            "[[FORMULA_0]] のようなプレースホルダー名は説明文に出さないでください。"
            "最後に短い確認文を1つ添えてください。"
        )
        if on_llm_call:
            on_llm_call()
        try:
            answer = generate_text(
                messages=[{"role": "user", "content": prompt}],
                model=params["model"],
                reasoning_effort=params["reasoning_effort"],
                temperature=0.3,
            )
        except Exception:
            # 会話は死なせない（設計書 I3）: チャット本体と同じ degraded 規約に揃える。
            # 以前はここだけ try/except が無く、LLM 失敗が 500 になっていた（本体は
            # degraded 固定文 + 200）。履歴は保存し、本文依存の後処理（数式の差し込み）は
            # スキップする（I4）。
            logger.exception(
                "Graph element explanation LLM call failed for element %s", body.element_id
            )
            answer = _CHAT_DEGRADED_MESSAGE
            degraded = True
        if not degraded and target_formula_latex:
            formula_id = str(target_formula.get("id") or "").strip() if isinstance(target_formula, dict) else ""
            if formula_id:
                answer = answer.replace(formula_id, f"${target_formula_latex}$")
            if target_formula_latex not in answer:
                answer = f"対象の数式は次の式です。\n\n$${target_formula_latex}$$\n\n" + answer
        if not degraded:
            # 応答の骨格（RS1〜RS3）: 「最後に短い確認文を1つ」の指示を LLM の自制に任せず、
            # 末尾に連なる問いは最後の 1 つだけ残す（保存文も同じ本文）。
            answer = render_answer_text(assemble_response_shape(
                answer=answer, learner_message=user_message, is_discuss=False,
                gate_text=None, degraded=False,
            ))
    persist_chat_history(
        user_id, course_id, topic_id,
        body.history, user_message, answer,
    )
    return LearningChatResponse(
        answer=answer, course_update=None, degraded=degraded,
        shape=None if degraded else verbatim_shape_dto(answer),
    )


#: 第 17 周（A1）: 表示中の教材から番号付き出典として登録するチャンクの上限・1件の字数。
_TOPIC_SOURCE_CHUNK_MAX = 3
_TOPIC_SOURCE_CHUNK_MAX_CHARS = 1200


def _topic_source_rows(
    topic: dict | None,
    *,
    allowed_document_ids,
    focus=None,
    exclude_chunk_ids: set | None = None,
) -> list[dict]:
    """表示中のトピック教材の出典チャンクを検索結果の形で返す（第 17 周 A1・読み取り専用）。

    入力は ``topic.material_chunk_ids``（→ ``linked_chunk_ids``）。可視性は
    ``get_chunks_for_prompt`` が ``allowed_document_ids`` を SQL 内で強制する（空集合は
    SQL 非発行）。焦点の論文を先に並べ（``prefer_focus``・類似度は無いので順序だけ）、
    ``exclude_chunk_ids`` を落とし、上限 :data:`_TOPIC_SOURCE_CHUNK_MAX` 件。失敗は空。
    """
    ids = [c for c in topic_material_chunk_ids(topic) if c not in (exclude_chunk_ids or set())]
    if not ids:
        return []
    try:
        rows = get_chunks_for_prompt(ids, allowed_document_ids=allowed_document_ids)
    except Exception:  # noqa: BLE001
        logger.debug("topic source rows: read failed", exc_info=True)
        return []
    rows = [dict(r) for r in rows or [] if isinstance(r, dict)]
    if focus is not None:
        rows = prefer_focus(rows, focus, drop_off_focus=False)
    return rows[:_TOPIC_SOURCE_CHUNK_MAX]


def _advice_topic_source_context(
    topic_info: dict,
    course_data: dict,
    numbers: "_SessionCitationNumbers",
    *,
    user_id: str,
    scope_document_ids,
) -> tuple[list[dict], str | None]:
    """学習相談に渡す表示中の教材の出典（第 18 周 G2）。``(出典リスト, 番号付き抜粋)``。

    可視性は ``get_chunks_for_prompt`` が SQL 内で強制する（``_topic_source_rows``）。
    失敗は ``([], None)``（学習相談そのものは止めない）。
    """
    try:
        allowed = scope_document_ids if scope_document_ids is not None else list_visible_document_ids(user_id)
        material_ids = set(course_source_material_ids(course_data))
        sources: list[dict] = []
        chunks: list[str] = []
        for r in _topic_source_rows(topic_info, allowed_document_ids=allowed):
            source = _adopted_source_entry(numbers, r, material_ids)
            sources.append(source)
            chunks.append(
                f"[出典{source['index']}] 『{r['source_title']}』{_source_section_note(r)}（表示中の教材の出典）\n"
                f"{sanitize_source_text_for_prompt(r['text'])[:_TOPIC_SOURCE_CHUNK_MAX_CHARS]}"
            )
        if not chunks:
            return [], None
        return sources, "## 表示中の教材の出典\n" + "\n\n".join(chunks)
    except Exception:  # noqa: BLE001
        logger.debug("advice topic sources failed", exc_info=True)
        return [], None


def _formula_fact_suffix(row: dict, sink: list[str]) -> str:
    """出典1件の式の事実行（IK-0577）。あれば改行付きで返し ``sink`` に控える。"""
    line = str((row or {}).get("formula_facts") or "").strip()
    if not line:
        return ""
    sink.append(line)
    return "\n" + line


def _topic_selection_formulas(topic: dict | None) -> list[dict]:
    """選択箇所に添える式の材料（第 25 周 第 10 波・製品頭脳 A 4313）。

    表示中の教材の式の記録（``content_blocks`` の式・印は生きた式の記録で付け直したもの）を
    ``{latex, label, mark}`` にする。壊れた復元で本文を伏せた式は渡さない。読めなければ空。
    """
    if not isinstance(topic, dict):
        return []
    try:
        from core.course_content_builder import equation_printed_label

        topic = overlay_topic_equation_reconstruction(topic)
        items = [
            item
            for block in topic.get("content_blocks") or []
            if isinstance(block, dict) and block.get("type") == "equations"
            for item in block.get("items") or []
            if isinstance(item, dict)
        ]
        out: list[dict] = []
        for item in annotate_reconstructed_formulas(items):
            latex = "" if item.get("latex_withheld") else str(item.get("latex") or "").strip()
            if not latex:
                continue
            out.append({
                "latex": latex,
                "label": equation_printed_label(item) or "",
                "mark": f"［{label_vocab.RECONSTRUCTED_EQUATION_MARK}］" if item.get("reconstructed_mark") else "",
            })
        return out
    except Exception:  # noqa: BLE001
        logger.debug("selection formulas unavailable", exc_info=True)
        return []


def _topic_formula_fact_line(
    topic: dict | None, *, allowed_document_ids: "set[str] | list[str] | None" = None
) -> str:
    """表示中のトピック教材の式の事実行（IK-0577）。教材本文が参照する式だけ。

    第 25 周 第 6 波: ``allowed_document_ids`` を渡すと、印の付いた式を同じ論文の別の版
    （TeX 版）の原文の式で照合し直す（出典の抜粋の事実行と同じ材料 = ``paper_original_formula_latex``）。
    """
    if not isinstance(topic, dict):
        return ""
    try:
        # 第 6 波（IK-0895）: 本文・講義と同じく、生きた式の記録から引いた状態を写しに載せる。
        topic = overlay_topic_equation_reconstruction(topic)
        # content_blocks の式（``reconstructed`` は A層の写し — course_content_builder が載せる）。
        formulas = [
            item
            for block in topic.get("content_blocks") or []
            if isinstance(block, dict) and block.get("type") == "equations"
            for item in block.get("items") or []
            if isinstance(item, dict)
        ]
        material = _topic_student_material(topic)
        referenced = {
            normalize_evidence_id(m.group(1))
            for m in re.finditer(r"!\[\[equation:([^\]|]+)", material)
        }
        if referenced:
            formulas = [
                f for f in formulas
                if normalize_evidence_id(f.get("equation_id") or f.get("id")) in referenced
            ]
        line = formula_fact_line(formulas)
        if allowed_document_ids and has_reconstructed_fact(line):
            originals = paper_original_formula_latex(
                topic_source_document_ids(topic), allowed_document_ids=allowed_document_ids
            )
            confirmed = [latex for group in originals.values() for latex in group]
            if confirmed:
                line = formula_fact_line(formulas, confirmed_latex=confirmed)
        return line
    except Exception:  # noqa: BLE001
        logger.debug("topic formula facts failed", exc_info=True)
        return ""


def _topic_student_material(topic: dict) -> str:
    # 正本は core.lecture.topic_student_material（IK-1081: 教員宛ての作業メモの注を外す）。
    from core.lecture import topic_student_material

    return topic_student_material(topic)


# ---------------------------------------------------------------------------
# トピック教材が「この問いの根拠」と言えるか（IK-0382）
# ---------------------------------------------------------------------------
#
# 表示中のトピック教材は毎ターン `[現在表示中の教材]` として文脈に注入される。従来は
# 注入しただけで `content_grounding="course_material"`（📘 教材から回答）・tier 下限
# `source` にしていたため、教材と無関係な問い（別トピックの概念・一般知識）に検索が
# 1件も当たらなくても「教材に基づく」と表示された（出所の正直さ・原則8 に反する）。
# ここでは**決定論・非LLM・追加コストなし**で、トピック教材がその問いに関わっているか
# だけを判定する。判定を落としても教材の注入自体は変えない（プロンプトは不変）。
#
# 関わっている、とみなすのは次のいずれか:
#   - 学習者が教材の箇所・要素を明示している（テキスト選択 / 要素タップ / チャンク指定）
#   - 問いに内容語が無い（「ここはどういう意味？」のような指示語だけの問い = 画面の教材を指す）
#   - 問いの内容語の過半が教材本文に逐語で現れる
# 内容語は「ひらがな・記号で区切った漢字・カタカナ・英数の連なり（2文字以上）」と
# 「」『』で括られた語。ASCII の語は略号（大文字2つ以上か数字を含む）だけを数える
# （英語の問いを日本語の教材と逐語比較しない — 判定できない問いは従来どおり扱う）。

_GROUNDING_QUOTED_RE = re.compile(r"[「『]([^」』]{2,40})[」』]")
_GROUNDING_COMPOUND_RE = re.compile(r"[\u30A1-\u30FA\u30FC\u4E00-\u9FFF\u3005A-Za-z0-9\-]+")
_GROUNDING_CJK_RE = re.compile(r"[\u30A1-\u30FA\u4E00-\u9FFF]")
#: 問いの主題を示さない汎用語（内容語から外す）。分野語は書かない。
_GROUNDING_GENERIC_TERMS = frozenset({
    "意味", "理解", "説明", "質問", "回答", "教材", "論文", "本文", "部分", "場合",
    "具体的", "初歩的", "確認", "問題", "答え", "出典", "箇所", "内容", "トピック",
    "何", "今", "今回", "方法", "理由", "関係", "結果",
    # 第 17 周: 答え方・問い方を指すメタ語（説明の中身ではない）。これらが内容語に
    # 数えられると「根拠はどこ？一言で。」のような画面を指す問いが教材と無関係と判定され、
    # 出所がターンごとに反転していた。
    "一言", "根拠", "要約", "簡単", "短く", "つまり", "結局", "要点", "ポイント",
    "全体", "全体像", "どこ", "どれ", "ここ", "それ", "これ", "以上",
    # 第 25 周 面 D 第 2 周（IK-0912）: 問いの枠の語（どの媒体で・どう言い直すか）。
    # 「教材の L TOV の式、言葉で言うとどういう意味？」の「言葉」が内容語に数えられ、
    # 教材を読んで答えたのに出所が「出典を追えない AI の説明」になっていた。
    "言葉", "講義", "数式", "言い方", "言い換え", "読み方", "日本語",
})

#: 教材側の照合用に TeX の制御語・括弧・添字記号を外す（IK-0912。``\mathcal{L}_{\rm TOV}``
#: を「L TOV」として問いの語と照合できるように。プロンプトの本文は変えない）。
_GROUNDING_TEX_COMMAND_RE = re.compile(r"\\[A-Za-z]+")
_GROUNDING_TEX_PUNCT_RE = re.compile(r"[{}_^$\\]")


def _grounding_haystack(topic_material: str) -> str:
    text = topic_material or ""
    plain = _GROUNDING_TEX_PUNCT_RE.sub(" ", _GROUNDING_TEX_COMMAND_RE.sub(" ", text))
    return (text + "\n" + plain).casefold()


def _grounding_content_terms(message: str) -> list[str]:
    """問いの内容語を決定論的に取り出す（重複除去・出現順）。"""
    msg = message or ""
    terms: list[str] = []

    def _add(term: str) -> None:
        term = term.strip()
        if len(term) < 2 or term in _GROUNDING_GENERIC_TERMS or term in terms:
            return
        terms.append(term)

    for quoted in _GROUNDING_QUOTED_RE.findall(msg):
        _add(quoted)
    for run in _GROUNDING_COMPOUND_RE.findall(msg):
        if _GROUNDING_CJK_RE.search(run):
            _add(run)
        elif sum(1 for ch in run if ch.isupper()) >= 2 or any(ch.isdigit() for ch in run):
            _add(run)
    return terms


def _topic_material_engages_message(
    body: "LearningChatRequest",
    topic_material: str,
    message: str | None = None,
) -> bool:
    """トピック教材がこの問いの根拠と言えるか（決定論・非LLM）。

    ``message`` を渡すとそれを問いとして判定する（前提確認の往復で元の質問に答える
    とき = IK-0396。既定は ``body.message``）。
    """
    if not topic_material:
        return False
    if (body.selection_text or "").strip() or body.element_id or body.chunk_id:
        return True
    terms = _grounding_content_terms(body.message if message is None else message)
    if not terms:
        return True
    haystack = _grounding_haystack(topic_material)
    hits = sum(1 for t in terms if t.casefold() in haystack)
    return hits * 2 > len(terms)


def _retrieval_query_for_turn(body: "LearningChatRequest", message: str) -> str:
    """RAG 検索に渡す問い文を決める（IK-0395。決定論・非LLM・検索は1回のまま）。

    「はい、そう読みました。合っているんですか」のような内容語の無い相づち・追い質問は、
    その発話だけで検索すると 1 件も当たらず、直前まで出典のあった会話が
    「AI の一般知識」へ縮退する。内容語の判定は IK-0382 と同じ
    ``_grounding_content_terms`` を使い、内容語が無いときだけ、履歴のうち内容語のある
    直近の学習者発話を前に足す。テキスト選択・要素タップ・チャンク指定がある往復は
    画面の箇所を指しているので借りない（従来どおり）。
    """
    msg = message or ""
    if _grounding_content_terms(msg):
        return msg
    if (body.selection_text or "").strip() or body.element_id or body.chunk_id:
        return msg
    current = msg.strip()
    for turn in reversed(body.history or []):
        if not isinstance(turn, dict) or turn.get("role") != "user":
            continue
        content = str(turn.get("content") or "").strip()
        if not content or content == current:
            continue
        if _grounding_content_terms(content):
            return f"{content}\n{msg}" if msg else content
    return msg


def _retrieval_query_with_terms(
    query: str,
    body: "LearningChatRequest",
    terms: list[str] | None,
    *,
    intent_source: str = "",
) -> tuple[str, dict]:
    """問い文に意図分類の英語の検索語を添える（IK-1191・決定論・検索は 1 回のまま）。

    ``terms`` は分類が DOMAIN_RAG を返した往復の検索語（呼び出し側が絞る）。テキスト選択・
    要素タップ・チャンク指定の往復は画面の箇所を指しているので添えない。返り値は
    （検索に渡す問い文, ``chat_context`` ログの ``retrieval_query``）。
    """
    picked = [str(t) for t in (terms or []) if str(t).strip()]
    on_screen = bool((body.selection_text or "").strip() or body.element_id or body.chunk_id)
    appended = bool(picked) and not on_screen
    log = {"intent_source": intent_source, "terms": picked, "appended": appended}
    if not appended:
        return query, log
    return f"{query}\n{'; '.join(picked)}", log


def _history_without_out_of_source_notice(history: list | None) -> list:
    """LLM に再注入する履歴から、表示用の注意書き（out_of_source_notice）を剥がす（IK-0378）。

    注意書きは画面向けの表示で、回答本文ではない。クライアントが受け取った回答
    （注意書き付き）をそのまま履歴として送り返すため、剥がさないと次の往復で
    「教材の裏づけはない」という文が回答の一部としてモデルに戻る。
    """
    notice = out_of_source_notice()
    cleaned: list = []
    for turn in history or []:
        if (
            isinstance(turn, dict)
            and turn.get("role") == "assistant"
            and isinstance(turn.get("content"), str)
            and turn["content"].lstrip().startswith(notice)
        ):
            turn = {**turn, "content": turn["content"].lstrip()[len(notice):].lstrip()}
        cleaned.append(turn)
    return cleaned


#: 未踏ガードの優先順位（IK-0378）。ガードは採用した出典が1件も無いときだけ付くが、
#: 表示中の教材は注入されていることがあるので、即答の規則と衝突しない範囲を明示する。
_OUT_OF_SOURCE_GUARD_PRECEDENCE = (
    "（優先順位）このガードは、提示された出典や表示中の教材で裏づけられない主張にだけ"
    "適用すること。出典（[出典N]）や表示中の教材で裏づけられる内容については、回答を"
    "控えたり予想を先に求めたりせず、上の応答規則どおりに答えること。"
)


#: discuss 用の未踏ガード（IK-0473）。discuss の規則1（質問には即答・出し惜しみ禁止）と
#: 衝突する「予想を先に引き出す」段を持たない。断定しない・出所を分ける・推測を混ぜない、は残す。
_DISCUSS_OUT_OF_SOURCE_GUARD = (
    "【重要・未踏ガード（議論モード）】この質問は選択中の範囲の論文に十分な根拠が見つかっていません。"
    "次のとおり応答すること:\n"
    "1. 「この論文の抜粋では確認できない」と最初に一言明示する。\n"
    "2. そのうえで質問にはすぐに答える（予想を先に求めたり、答えを保留したりしない）。\n"
    "3. 一般知識で補う部分は『この論文に書かれている内容ではない参考情報』と区別して示す。\n"
    "4. 確実な事実と推測を混ぜない。誇張・断定表現を避ける。"
)


#: document 直付け議論の要旨ブロックの見出し（IK-0436）。番号付き出典ではないことを明示する。
_DOCUMENT_THESIS_HEADING = (
    "## この論文の要旨（論文から解析で再構成したもの。番号付き出典ではないので [出典N] を付けないこと）"
)
#: 要旨ブロックがあるときの未踏ガードの補足（IK-0436）。
_DOCUMENT_THESIS_GUARD_PRECEDENCE = (
    "（要旨の扱い）「この論文の要旨」に書かれた問い・目的・主張については、このガードの対象外として"
    "答えてよい。答えるときは、論文の解析結果の要旨に基づくことを一言添えること。"
)


# ---------------------------------------------------------------------------
# 理解度の点数・割合を求める発話（IK-0397。非LLM の pre-route）
# ---------------------------------------------------------------------------
#
# 数値非表示の原則（学習者に点数・正答率を見せない）を、LLM に言い換えさせず固定の
# 事実文で答える。誤爆を避けるため、点数の語と「自分・理解・確認問題」の語の両方が
# ある発話だけを拾う（「スコア関数」のような内容語だけでは拾わない）。

#: 常に「点数・割合を尋ねている」語（後ろに何が続いても点数の問い）。
_SCORE_REQUEST_ASK_JA = ("何点", "何割", "何パーセント", "何％", "何%")
#: 名詞の頭にもなる語（「スコア関数」「点数分布」）。直後が漢字・カタカナのときは数えない。
_SCORE_REQUEST_NOUN_JA = ("点数", "スコア")
_SCORE_REQUEST_SELF_JA = ("理解", "わた", "私", "自分", "僕", "俺", "確認問題", "成績")
_SCORE_NOUN_CONTINUES_RE = re.compile(r"[\u3400-\u9fff\u30a0-\u30ffー]")
#: 英語は「自分の点数」を指す形だけ（``my score`` / ``grade my …`` / ``how many points``）。
#: 「I don't get the main points」のような内容の発話は拾わない。
_SCORE_REQUEST_EN_RES = (
    re.compile(r"\bmy\s+(?:\w+\s+){0,2}?(?:score|grade|points?|percentage|marks?)\b", re.IGNORECASE),
    re.compile(r"\b(?:grade|score|rate|mark)\s+(?:me|my)\b", re.IGNORECASE),
    re.compile(r"\bhow\s+many\s+points\s+(?:do|did|would)\s+i\b", re.IGNORECASE),
)


def _score_noun_asked(msg: str) -> bool:
    for term in _SCORE_REQUEST_NOUN_JA:
        start = 0
        while True:
            index = msg.find(term, start)
            if index < 0:
                break
            following = msg[index + len(term): index + len(term) + 1]
            if not following or not _SCORE_NOUN_CONTINUES_RE.match(following):
                return True
            start = index + len(term)
    return False


def _is_understanding_score_request(message: str) -> bool:
    msg = message or ""
    if not msg.strip():
        return False
    asked = any(t in msg for t in _SCORE_REQUEST_ASK_JA) or _score_noun_asked(msg)
    if asked and any(t in msg for t in _SCORE_REQUEST_SELF_JA):
        return True
    return any(pattern.search(msg) for pattern in _SCORE_REQUEST_EN_RES)


# ---------------------------------------------------------------------------
# お礼・締めくくりだけの発話（IK-0434。非LLM の pre-route）
# ---------------------------------------------------------------------------
#
# 「ありがとうございました、今日はここまでにします」「Thank you, that is very helpful!」に
# 検索・回答生成を走らせると、無関係な出典が並び、discuss は必須の問い返しで終える。
# 定型句と、定型句を強めるだけの語を取り除いて**何も残らない**発話だけを拾う
# （「ありがとう、でも µ はなぜ負？」のように内容が残る発話は拾わない — 狭く保つ）。

#: お礼・締めくくりの定型句（長いものから順に取り除く。casefold 後の形で書く）。
_CLOSING_PHRASES_JA = (
    "どうもありがとうございました", "どうもありがとうございます", "ありがとうございました",
    "ありがとうございます", "ありがとう", "助かりました", "助かります", "参考になりました",
    "勉強になりました", "今日はここまでにします", "今日はここまでにしておきます", "今日はここまで",
    "ここまでにします", "ここまでにしておきます", "終わりにします", "おしまいにします",
    "お疲れさまでした", "お疲れ様でした", "失礼します", "また来ます", "またよろしくお願いします",
)
_CLOSING_PHRASES_EN = (
    "thank you so much", "thank you very much", "thanks so much", "thanks a lot", "thank you",
    "thanks", "that is very helpful", "that's very helpful", "that was very helpful",
    "that is helpful", "that's helpful", "that was helpful", "this is very helpful",
    "this is helpful", "very helpful", "really helpful", "helpful", "that's all for today",
    "that is all for today", "i'm done for today", "i am done for today", "done for today",
    "see you next time", "see you", "goodbye", "bye", "have a nice day", "cheers",
)
#: 定型句を強めるだけで内容を持たない語（定型句を取り除いた残りに現れてよい）。
#: IK-0493: 「なるほど、ありがとうございます。」のような相づち＋お礼も定型句だけの発話として拾う
#: （相づちは内容を持たない。問いの形・内容が残る発話は従来どおり拾わない）。
_CLOSING_FILLER_JA = (
    "本当に", "ほんとうに", "とても", "大変", "すごく", "では", "じゃあ", "それでは",
    "なるほど", "分かりました", "わかりました", "了解しました", "了解です", "承知しました",
    "よくわかりました", "よく分かりました", "はい",
)
_CLOSING_FILLER_EN = (
    "really", "very", "so", "much", "ok", "okay", "great", "and", "for", "today",
    "i", "see", "got", "it", "understood", "ah", "oh", "alright", "right",
)
_CLOSING_PUNCT_RE = re.compile(r"[\s。．.!！?？、,，〜~…・'’\"「」😊🙏]+")


def _is_closing_utterance(message: str) -> bool:
    """お礼・締めくくりだけの発話か（決定論・非LLM）。"""
    text = (message or "").casefold().replace("’", "'")
    if not text.strip() or len(text) > 120:
        return False
    found = False
    for phrase in sorted(_CLOSING_PHRASES_JA + _CLOSING_PHRASES_EN, key=len, reverse=True):
        if phrase in text:
            if phrase.isascii():
                pattern = re.compile(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])")
                if not pattern.search(text):
                    continue
                text = pattern.sub(" ", text)
            else:
                text = text.replace(phrase, " ")
            found = True
    if not found:
        return False
    for filler in _CLOSING_FILLER_JA:
        text = text.replace(filler, " ")
    words = [w for w in _CLOSING_PUNCT_RE.split(text) if w]
    return all(w in _CLOSING_FILLER_EN for w in words)


def _is_closing_led_statement(message: str) -> bool:
    """お礼・締めくくりで始まり、問いを含まない発話か（IK-0471・決定論・非LLM）。

    「ありがとうございました。これでゼミで説明できそうです。」のように定型句の後に一言が
    続く発話は IK-0434 の締めくくり pre-route（定型句だけの発話）には当たらないが、教材で
    確かめる内容の問いではない。未踏ガードの注入・構造帰属・引っかかりのヒントの対象から
    外すための判定で、回答の生成そのものは止めない（狭く保つ: 問いの形なら偽）。
    """
    if _is_closing_utterance(message):
        return True
    text = (message or "").casefold().replace("’", "'")
    if not text.strip() or len(text) > 160 or _is_question_shaped(message):
        return False
    if any(phrase in text for phrase in _CLOSING_PHRASES_JA):
        return True
    return any(
        re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", text)
        for phrase in ("thank you", "thanks", "that is very helpful", "that's very helpful")
    )


def _question_before_prerequisite_gate(history: list | None, topic_title: str) -> str | None:
    """直前の assistant ターンがこのトピックの逆質問なら、その直前の学習者の質問を返す（IK-0396）。"""
    turns = [t for t in (history or []) if isinstance(t, dict)]
    for index in range(len(turns) - 1, -1, -1):
        turn = turns[index]
        if turn.get("role") != "assistant":
            continue
        content = str(turn.get("content") or "")
        if not _is_prerequisite_gate_for_topic(content, topic_title):
            return None
        if any(marker in content for marker in _PREREQUISITE_GATE_ANSWERED_MARKERS):
            return None  # TRIAGE14: 元の質問にはその逆質問のターンで答え済み
        for prev in reversed(turns[:index]):
            if prev.get("role") == "user":
                question = str(prev.get("content") or "").strip()
                return question or None
        return None
    return None


def _normalize_check_question_item(item: object) -> dict:
    if isinstance(item, dict):
        question = str(item.get("question") or item.get("text") or "").strip()
        requirements = item.get("answer_requirements") or item.get("required_elements") or []
        if isinstance(requirements, str):
            requirements = [line.strip() for line in requirements.splitlines() if line.strip()]
        elif isinstance(requirements, list):
            requirements = [str(v).strip() for v in requirements if str(v).strip()]
        else:
            requirements = []
        return {
            "question": question,
            "model_answer": str(item.get("model_answer") or item.get("answer") or "").strip(),
            "answer_requirements": requirements,
            "explanation": str(item.get("explanation") or item.get("rationale") or "").strip(),
        }
    return {
        "question": str(item or "").strip(),
        "model_answer": "",
        "answer_requirements": [],
        "explanation": "",
    }


def _select_check_question(topic: dict, requested_question: str = "", request_item: dict | None = None) -> dict:
    questions = topic.get("check_questions") or topic.get("assessment_prompts") or []
    normalized_questions = [_normalize_check_question_item(item) for item in questions]
    requested = (requested_question or "").strip()

    def _key(text: str) -> str:
        return " ".join(str(text or "").split())

    # TRIAGE14(st-06 seq21): 学習者が答えた問い（question）を正本にする。クライアントが添えた
    # check_question が別の問い（前に出題した 1 問目など）でも、その要件・解答例を流用しない。
    if requested:
        for item in normalized_questions:
            if _key(item.get("question")) == _key(requested):
                return item
    if request_item:
        normalized = _normalize_check_question_item(request_item)
        if normalized.get("question") and (
            not requested or _key(normalized.get("question")) == _key(requested)
        ):
            return normalized
    if requested:
        return _normalize_check_question_item(requested)
    for item in normalized_questions:
        if item.get("question"):
            return item
    return _normalize_check_question_item("このセクションの要点を説明してください。")


def _topic_formulas_from_content_blocks(topic: dict) -> list[dict]:
    """topic.content_blocks の equations から、UIの数式埋め込み解決用 formulas を作る。

    未解決の数式 fix: LaTeX が無くても reading(plain_text) や原文(raw_text) があれば
    数式項目として渡す（フロントは latex → plain_text → raw_text の順にフォールバック
    描画する）。これで `![[equation:id]]` 埋め込みが「未解決」にならずに済む。描画材料が
    一切無い項目だけを除外する。
    """
    formulas: list[dict] = []
    for block in topic.get("content_blocks") or []:
        if not isinstance(block, dict) or block.get("type") != "equations":
            continue
        for item in block.get("items") or []:
            if not isinstance(item, dict):
                continue
            latex = item.get("latex") or ""
            plain_text = item.get("plain_text") or ""
            raw_text = item.get("raw_text") or ""
            if not (latex or plain_text or raw_text):
                continue
            formulas.append({
                "id": item.get("equation_id") or f"TOPIC_FORMULA_{len(formulas)}",
                "latex": latex,
                "label": item.get("label") or "",
                "plain_text": plain_text,
                "raw_text": raw_text,
                "is_display": True,
                # 第 25 周 第 6 波（IK-0895）: 写しの復元の状態を運ぶ（印は後段の正本が付ける）。
                **{
                    k: item[k] for k in ("reconstructed", "reconstruction_checked")
                    if item.get(k) is True
                },
            })
    return formulas


@router.get(
    "/courses/{course_id}/topics/{topic_id}/material",
    response_model=TopicMaterialResponse,
)
def get_topic_material(
    course_id: str,
    topic_id: str,
    current_user: dict = Depends(_get_current_user),
) -> TopicMaterialResponse:
    """トピック本文を受講画面用の教材として返す。

    受講体験の主ソースは ``learning_courses.data.topics[].content``。
    PDF復元チャンクは、topic content が未生成の場合だけ後方互換のフォールバックに使う。
    """
    course_data = get_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")

    topics = course_topics(course_data)
    topic_index = None
    topic = None
    for i, t in enumerate(topics):
        if t.get("id") == topic_id:
            topic_index = i
            topic = t
            break
    if topic_index is None:
        raise HTTPException(status_code=404, detail="Topic not found")

    topic_text = _topic_student_material(topic or {})
    if topic_text.strip():
        # 第 25 周 第 6 波（IK-0895）: 凍結した式の写しに、生きた式の記録（採用 run の artifact・
        # chunks.formulas）から引いた復元の状態を載せる。本文・付録・講義・チャットが同じ答え。
        topic = overlay_topic_equation_reconstruction(topic, course_data)
        formulas = _topic_formulas_from_content_blocks(topic or {})
        # ![[figure:id]] 埋め込みを [[FIGURE_N]] プレースホルダーに解決する
        # （Phase 4 図のコース流通 §7.2。レクチャー表示の build_topic_slides と同じ解決を通す）。
        figures_by_id = _load_course_figures_by_id(course_id, course_data)
        resolved_text, figures = resolve_figure_embeds(topic_text, figures_by_id)
        # 承認済み contextual 説明を充填する（Phase 2 §5.3。無ければ explanation は None のまま）。
        _attach_figure_explanations(figures, figures_by_id)
        # ``![[component:id]]`` / ``![[claim:id]]`` / ``![[source:id]]`` を学習画面でも
        # 解決できるよう、トピックに公開済みの参照だけから読み取り専用 DTO を渡す
        # （管理画面 lsTopicEvidenceItems と同一規則。DB 上の任意 ID は解決しない）。
        evidence_items = build_topic_evidence_items(topic_with_claim_origins(topic))  # IK-1155
        # 教材区画の粒度は ``core/lecture.py::build_topic_slides`` のページ境界に揃える
        # （P2-R3）。表示・音声・readiness と**同じ決定論分割**なので、学習者が見る
        # 区画の並びとレクチャーのスライドの並びが一致し、テキスト選択の区画番号
        # （``data-segment-index`` / ``resolve_selection_segment``）が意味を持つ。
        # 分割できない（短い）教材は従来どおり1区画。
        # IK-0389 / IK-0455（配信側）: 区画の本文と、その本文が引く formulas を同じ関数から
        # 受け取り、引けない ``[[FORMULA_N]]`` / 根拠埋め込みを片付ける（正本は core/lecture.py）。
        segment_texts, formulas = topic_material_delivery_segments(topic or {}, figures_by_id, resolved_text, formulas, evidence_items)
        chunks = [
            ChunkContent(
                id=f"topic:{topic_id}",
                text=segment_text,
                chunk_index=topic_index,
                # formulas / figures / evidence_items は**区画ごとに間引かない**:
                # フロントの ``[[FORMULA_N]]`` / ``[[FIGURE_N]]`` 解決は配列の位置に
                # 依存するため、部分集合を渡すと番号がずれる（区画をまたぐ埋め込みも
                # 解決できなくなる）。同じ索引を各区画に渡す。
                formulas=formulas,
                figures=figures,
                evidence_items=evidence_items,
                chapter=None,
                # 章題は先頭区画にだけ出す（同じ題名を区画の数だけ繰り返さない）。
                section=(topic or {}).get("title") if seg_index == 0 else None,
                material_id=None,
                graph_mentions=[],
            )
            for seg_index, segment_text in enumerate(segment_texts)
        ]
        return TopicMaterialResponse(
            topic_id=topic_id, chunks=chunks, document_id=_topic_single_document_id(topic)
        )

    all_chunks = get_course_chunks_ordered(course_data)
    if topic_index < len(all_chunks):
        raw = all_chunks[topic_index]
        chunks = [ChunkContent(
            id=raw["id"],
            text=raw["text"],
            chunk_index=raw["chunk_index"],
            formulas=raw.get("formulas", []),
            chapter=raw["chapter"],
            section=raw["section"],
            material_id=raw.get("material_id"),
            graph_mentions=raw.get("graph_mentions", []),
        )]
    else:
        chunks = []

    # IK-0375: 解説がまだ無く論文の本文をそのまま出すときは、その事実を1文添える
    # （何も言わずに論文の表紙が出ると、学習者はコースが壊れていると読む）。
    # 本文を返さないとき（chunks 空）は「そのまま表示しています」が偽になるので付けない。
    # 表示するチャンクの選び方はここでは変えない。
    # IK-0947: 返す本文が無いときも空だと言う（空白のまま配らない）。
    return TopicMaterialResponse(
        topic_id=topic_id,
        chunks=chunks,
        preparation_notice=(
            _topic_material_fallback_notice(course_data) if chunks
            else _topic_material_empty_notice(course_data)
        ),
    )


def _topic_single_document_id(topic: dict | None) -> str | None:
    """トピックが束ねる論文がちょうど1つならその document_id（焦点論文の画面申告用）。

    画面文脈に載る参照であって権限の根拠ではない（サーバは受け取った値をスコープとの積で
    しか使わない — ``core.focus_document`` FD2）。取れない・複数なら None。
    """
    try:
        ids = topic_source_document_ids(topic)
    except Exception:  # noqa: BLE001 — 補助
        return None
    return next(iter(ids)) if len(ids) == 1 else None


def _topic_material_empty_notice(course_data: dict) -> str:
    """トピックの教材が空のときの事実文（IK-0947。生成中なら準備中）。"""
    if course_content_is_preparing(course_data):
        return label_vocab.TOPIC_MATERIAL_EMPTY_PREPARING_NOTICE
    return label_vocab.TOPIC_MATERIAL_EMPTY_NOTICE


def _topic_material_fallback_notice(course_data: dict) -> str:
    """論文の本文をそのまま返すときの事実文を、コースの解説生成の記録から選ぶ。

    生成中と記録されていれば「準備中」、それ以外（記録なし・完了だがこのトピックの
    解説が無い・パイプライン待ち・失敗）は「生成されていません」。数字は入れない。
    """
    if course_content_is_preparing(course_data):
        return label_vocab.MATERIAL_PREPARING_NOTICE
    return label_vocab.MATERIAL_NOT_GENERATED_NOTICE


# ---------------------------------------------------------------------------
# 図画像配信（学習者向け, Phase 4 図のコース流通 §7.3）
# ---------------------------------------------------------------------------
#
# admin 側の図配信エンドポイント（routes/admin.py::get_document_figure_image、
# _require_teacher・教材横断アクセス）は変更・流用しない。学習者向けは3条件 AND の
# fail-closed ゲート（受講ゲート / 図の document がコース sources に含まれる / 図が
# コース content から実際に参照されている）を独自に通す。


def _load_figure_row_by_id(figure_id: str) -> dict | None:
    """``document_figures`` を id 単位で取得する（学習者向け画像配信の単一行ルックアップ）。

    admin 側は document_id 単位で ``load_document_figures()`` を使うが、学習者向け
    エンドポイントは URL に document_id を持たないため figure_id から直接引く。
    """
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT id::text, document_id::text AS document_id, minio_key
                FROM document_figures
                WHERE id = CAST(:figure_id AS uuid)
                LIMIT 1
            """),
            {"figure_id": figure_id},
        ).fetchone()
        if not row:
            return None
        return {"id": row[0], "document_id": row[1], "minio_key": row[2]}
    except Exception:
        logger.warning("Failed to load figure row %s", figure_id, exc_info=True)
        return None
    finally:
        session.close()


def _topic_linked_figure_ids(topic) -> list[str]:
    """並行実装中の ``CourseTopic.linked_figure_ids`` を防御的に読む。

    ``course_topics()`` が返す実体は常に dict（JSONB からの読み取り）だが、
    ``CourseTopic``（``extra="allow"``）インスタンスが渡された場合にも備えて
    ``getattr`` にフォールバックする。
    """
    if isinstance(topic, dict):
        value = topic.get("linked_figure_ids")
    else:
        value = getattr(topic, "linked_figure_ids", None)
    if not value:
        return []
    return [str(v) for v in value if v]


def _course_references_figure(course_data: dict, figure_id: str) -> bool:
    """figure_id がコース content（トピック本文の ``![[figure:id]]`` embed または
    ``linked_figure_ids``）から実際に参照されているかを判定する（§7.3 条件3）。

    走査は ``iter_all_topics``（フラット ``topics[]`` + 章ネスト ``chapters[].topics[]``）。
    旧実装は ``course_topics()``（フラットのみ）だったため章ネスト形のトピックから
    参照されている図を取りこぼしていた（教材図スタジオ設計書 §7.2 条件3 の既存バグ
    修正。抽出図側もこの修正の恩恵を受ける）。
    """
    for topic in iter_all_topics(course_data):
        text = _topic_student_material(topic)
        if figure_id in find_figure_embed_ids(text):
            return True
        if figure_id in _topic_linked_figure_ids(topic):
            return True
    return False


def _load_teaching_figure_row(course_id: str, figure_id: str) -> dict | None:
    """``course_teaching_figures`` を id 単位で取得する（教材図スタジオ設計書 §7.2）。

    ``document_figures`` に無い figure_id を引く second lookup。取得失敗は None
    （fail-closed で 404 になる）。course_id 一致・status の判定は呼び出し側で行う。
    """
    session = _pg_session()
    try:
        # 配信に必要な列のみの lean 投影（revisions 数MB を読まない）
        return teaching_figures_store.get_teaching_figure_for_delivery(session, figure_id)
    except Exception:
        logger.warning(
            "Failed to load teaching figure row course=%s figure=%s",
            course_id, figure_id, exc_info=True,
        )
        return None
    finally:
        session.close()


@router.get("/courses/{course_id}/figures/{figure_id}/image")
def get_course_figure_image(
    course_id: str,
    figure_id: str,
    current_user: dict = Depends(_get_current_user),
) -> Response:
    """学習者向け図画像配信（Phase 4 図のコース流通 §7.3 + 教材図スタジオ §7.2）。

    **抽出図**（``document_figures``）は3条件の AND、いずれか欠ければ 404（fail-closed）:
    1. 受講ゲート（``get_accessible_course_data`` — 本人が当該コースを閲覧できる）
    2. 図の document がコースの ``sources[].document_id`` / ``material_id`` に含まれる
    3. 図がコース content（``topics[].linked_figure_ids`` または student_material 内の
       ``![[figure:id]]`` 参照）から実際に参照されている

    ``document_figures`` に無い figure_id は**採用済み教材図**（``course_teaching_figures``）
    として引き、4条件の AND で判定する（FG4）: 受講ゲート / 図の ``course_id`` 一致 /
    条件3（同じ ``_course_references_figure``）/ ``status='adopted'``。draft・retired は
    学習者に出ない。
    """
    course_data = get_accessible_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")

    try:
        uuid.UUID(figure_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=404, detail="Figure not found")

    figure_row = _load_figure_row_by_id(figure_id)
    if figure_row and figure_row.get("minio_key"):
        # --- 抽出図（document_figures）経路 ---
        # 条件2: 図の document がコースの sources に含まれる
        course_document_ids = set(_course_document_ids(course_data))
        if str(figure_row.get("document_id")) not in course_document_ids:
            raise HTTPException(status_code=404, detail="Figure not found")

        # 条件3: 図がコース content から実際に参照されている
        if not _course_references_figure(course_data, figure_id):
            raise HTTPException(status_code=404, detail="Figure not found")

        try:
            image_bytes = get_storage_client().get_object("figure-images", figure_row["minio_key"])
        except Exception:
            logger.warning(
                "get_course_figure_image: MinIO fetch failed course=%s figure=%s",
                course_id, figure_id, exc_info=True,
            )
            raise HTTPException(status_code=404, detail="Figure image not found")

        # 抽出図は常に PNG（document_figures に content_type 列は無い）。
        return figure_image_response(image_bytes, None)

    # --- 採用済み教材図（course_teaching_figures）経路 ---
    teaching_row = _load_teaching_figure_row(course_id, figure_id)
    if not teaching_row or not teaching_row.get("minio_key"):
        raise HTTPException(status_code=404, detail="Figure not found")
    # 条件2': 図の course_id が一致する（他コースの図は出さない）
    if str(teaching_row.get("course_id") or "") != str(course_id):
        raise HTTPException(status_code=404, detail="Figure not found")
    # 条件4: status='adopted' のみ（draft / retired は学習者に出ない）
    if str(teaching_row.get("status") or "") != TEACHING_FIGURE_STATUS_ADOPTED:
        raise HTTPException(status_code=404, detail="Figure not found")
    # 条件3: 図がコース content から実際に参照されている（抽出図と同じ判定）
    if not _course_references_figure(course_data, figure_id):
        raise HTTPException(status_code=404, detail="Figure not found")

    try:
        image_bytes = get_storage_client().get_object("figure-images", teaching_row["minio_key"])
    except Exception:
        # 正本は DB の svg_source。MinIO スナップショットが未反映・欠落でも
        # 採用済み図の配信を止めない（教員向けエンドポイントと同じフェイルソフト）。
        logger.warning(
            "get_course_figure_image: MinIO fetch failed (teaching), falling back to svg_source "
            "course=%s figure=%s",
            course_id, figure_id, exc_info=True,
        )
        svg_source = teaching_row.get("svg_source") or ""
        if not svg_source:
            raise HTTPException(status_code=404, detail="Figure image not found")
        image_bytes = svg_source.encode("utf-8")

    # 教材図は SVG（``figure_image_response`` が nosniff + CSP sandbox を付ける・FG3）。
    return figure_image_response(image_bytes, teaching_row.get("content_type"))


@router.post(
    "/courses/{course_id}/topics/{topic_id}/check",
    response_model=LearningCheckQuestionResponse,
)
def check_topic_understanding(
    course_id: str,
    topic_id: str,
    body: LearningCheckQuestionRequest,
    current_user: dict = Depends(_get_current_user),
) -> LearningCheckQuestionResponse:
    """確認問題の回答を出題の要件と並置する（是正 F1: 合否を出さない・確定しない）。

    AI の役割は Diff（並置）だけで、トピック完了の確定はここでは行わない。
    先へ進むかどうかは本人の自己確認（``POST .../check/self-check``）が決める。
    LLM 呼び出しは従来どおり1回（U層 feature ``learning:understanding_check`` /
    M層のコース単位モデル上書きも維持）。
    """
    course_data = get_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")

    topic = find_course_topic(course_data, topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    check_item = _select_check_question(topic, body.question, body.check_question)
    question = check_item.get("question") or "このセクションの要点を説明してください。"
    expected_model_answer = str(check_item.get("model_answer") or "").strip()
    answer_requirements = [
        str(v).strip() for v in (check_item.get("answer_requirements") or [])
        if str(v).strip()
    ]
    explanation = str(check_item.get("explanation") or "").strip()

    material_text = material_text_for_prompt(topic, _topic_student_material(topic))
    requirements_text = "\n".join(f"- {r}" for r in answer_requirements) or "(未設定)"
    params = get_llm_params("fast")
    prompt = (
        "あなたは受講者の回答と出題の要件を並べて見せる補助役です。採点はしません。"
        "JSONのみを返してください。\n"
        "形式: {\"observations\": [{\"requirement\": \"回答に必要な要素（下のリストから"
        "そのまま転記）\", \"status\": \"covered\" または \"not_mentioned\", "
        "\"statement\": \"その要素について観察したことを推量形の1文で\"}], "
        "\"model_answer\": \"解答例\", \"explanation\": \"必要なら解説\"}\n\n"
        f"コース: {_course_title(course_data, default=course_id)}\n"
        f"セクション: {topic.get('title', topic_id)}\n"
        f"教材:\n{material_text[:5000]}\n\n"
        f"確認問題: {question}\n"
        f"解答例（設定済みの場合はこれを基準にする）:\n{expected_model_answer or '(未設定)'}\n\n"
        f"回答に必要な要素:\n{requirements_text}\n\n"
        f"解説（設定済みの場合は explanation に反映する）:\n{explanation or '(未設定)'}\n\n"
        f"受講者の回答: {body.answer}\n\n"
        f"{_answer_language_line(body.answer)}"
        "観点の書き方: 合否・正誤の判定は書かないでください。requirement は上の"
        "「回答に必要な要素」の文字列をそのまま使い、リストに無い要素を作らないでください"
        "（要素が未設定のときは observations を空にして構いません）。"
        # IK-0409: 要素が設定されているときは全要素に1件ずつ観点を付ける（要素5つのうち
        # 3つだけ見て残りを黙って落とさない）。
        "要素が設定されているときは、リストの**すべての要素について1件ずつ**、リストの順に"
        "observations を書いてください（要素を省かないでください）。statement は"
        "「…への言及は見当たらないようです」「…には触れているようです」のような推量形の"
        "1文にしてください。\n"
        # IK-0409: 英語で答えた受講者に日本語だけで返さない。
        "言語: statement・model_answer・explanation は**受講者の回答と同じ言語**で書いて"
        "ください（受講者が英語で答えたら英語で書く）。JSON のキー名と status の値"
        "（covered / not_mentioned）は変えないでください。requirement は上のリストの文字列を"
        "そのまま使ってください。\n"
        "禁止: 合格・不合格・正解・採点という語、点数・正解率・達成度のような数値、"
        "評価の言い切り、褒め言葉の羅列。次に進むかどうかを指示しないでください"
        "（それは受講者本人が決めます）。"
    )

    # M層 Phase 3（§6.4）: コース単位の学習チャットモデル上書きが設定されていれば
    # この並置にも適用する（live 設定、版ピンと独立）。未設定時は従来どおり fast tier 固定
    # （params）を使う — 挙動を変えない。
    _course_chat_model = get_course_live_llm_models(course_id).get(llm_policy.SCENE_LEARNING_CHAT)

    if _course_chat_model:
        # override 時は呼び出し引数として直接渡す（call_argument が最優先, §3-1）。
        # reasoning_effort は明示しない（カタログの既定 effort に委ねる）。
        _call_kwargs: dict = {"model": _course_chat_model}
    else:
        _call_kwargs = {
            "model": params["model"],
            "reasoning_effort": params["reasoning_effort"],
        }

    with usage_context("learning:understanding_check", user_id=current_user["id"], course_id=course_id):
        # 取り出しは共通実装へ委譲（``core/llm_worker/single_shot.py::json_call``）。
        _result = json_call(
            prompt,
            call=generate_text,
            temperature=0.1,
            degraded=None,
            log_label="check question juxtaposition",
            **_call_kwargs,
        )
    # 原則9 の degraded 規約: 判定を生まず、要件との見比べを本人に返す。
    # 旧実装の「40字以上なら合格」のような文字数フォールバックは作らない
    # （長く書けば通る、という演技を学ばせない）。
    degraded = _result is None
    parsed: dict = _result or {}
    if degraded:
        logger.warning("Check question juxtaposition failed; degrading to facts")

    # IK-0409: 要素が設定されていれば全要素ぶんの観点を受け取る（上限は要素数。
    # 要素が無いときの上限 MAX_OBSERVATIONS は従来どおり）。
    observations = check_review.parsed_observations(
        parsed, answer_requirements,
        limit=max(check_review.MAX_OBSERVATIONS, len(answer_requirements)),
    )
    # IK-0409: LLM が一部の要素にしか観点を付けなくても、残りを黙って落とさない
    # （「観点が得られなかった」事実を unclear で補う。degraded の往復は従来どおり空）。
    if not degraded:
        observations = check_review.fill_missing_requirements(observations, answer_requirements)
    covered, not_mentioned = check_review.split_observations(observations)
    statements = check_review.build_statements(body.answer, observations, degraded=degraded)
    model_answer = str(parsed.get("model_answer") or expected_model_answer or material_text[:800])
    response_explanation = str(parsed.get("explanation") or explanation or "")

    # 完了はここでは書かない（是正 F1）。返すのは現況だけで、確定は self-check 経路に移る。
    # 現況の取得に失敗しても並置レスポンス自体は落とさない（fail-open）。
    course_completed = False
    completed_topic_ids: list[str] = []
    try:
        completion = get_course_completion(current_user["id"], course_id, course_data)
        course_completed = bool(completion.get("course_completed"))
        completed_topic_ids = list(completion.get("completed_topic_ids") or [])
    except Exception:
        logger.warning(
            "Failed to read course completion for user=%s course=%s topic=%s",
            current_user["id"], course_id, topic_id, exc_info=True,
        )

    return LearningCheckQuestionResponse(
        advisory=True,
        degraded=degraded,
        statements=statements,
        observations=[LearningCheckObservation(**obs) for obs in observations],
        covered=covered,
        not_mentioned=not_mentioned,
        model_answer=model_answer,
        answer_requirements=answer_requirements,
        explanation=response_explanation,
        self_check_required=True,
        topic_completed=topic_id in completed_topic_ids,
        course_completed=course_completed,
        completed_topic_ids=completed_topic_ids,
    )


def _answer_language_line(answer: str) -> str:
    """受講者の回答の言語を決定論で見て、並置の言語を1行で指示する（IK-0409）。

    ラテン文字が文字の大半を占める回答だけ「英語で書く」と明示する（「受講者の回答と
    同じ言語で」だけでは日本語の指示文に引きずられて日本語で返ることがあった）。
    それ以外は空文字（従来どおり）。
    """
    text = str(answer or "")
    latin = sum(1 for ch in text if ("a" <= ch <= "z") or ("A" <= ch <= "Z"))
    cjk = sum(
        1 for ch in text
        if "\u3040" <= ch <= "\u30ff" or "\u3400" <= ch <= "\u9fff"
    )
    if latin >= 20 and latin > cjk * 4:
        return (
            "受講者の回答は英語で書かれています。statement・model_answer・explanation は"
            "英語で書いてください。\n\n"
        )
    return ""


def _self_check_disagreed_notice(user_id: str, course_id: str, topic_id: str) -> str:
    """「違っていた」の事実文。このトピックの直近の発話が英語なら英語で返す（IK-0450）。

    自己確認のリクエストは本文を持たないので、保存済みの会話の最後の発話で言語を選ぶ
    （読めなければ日本語 — fail-soft）。
    """
    last_user = next(
        (
            str(m.get("content") or "")
            for m in reversed(load_stored_chat_history(user_id, course_id, topic_id))
            if m.get("role") == "user" and str(m.get("content") or "").strip()
        ),
        "",
    )
    if last_user and _is_kana_kanji_free(last_user):
        return label_vocab.CHECK_SELF_CHECK_DISAGREED_NOTICE_EN
    return label_vocab.CHECK_SELF_CHECK_DISAGREED_NOTICE


@router.post(
    "/courses/{course_id}/topics/{topic_id}/check/self-check",
    response_model=LearningCheckSelfCheckResponse,
)
def self_check_topic_understanding(
    course_id: str,
    topic_id: str,
    body: LearningCheckSelfCheckRequest,
    current_user: dict = Depends(_get_current_user),
) -> LearningCheckSelfCheckResponse:
    """確認問題の並置を見たあとの自己確認（本人の 1 タップ・非LLM）。

    是正 F1: トピック完了を確定できるのはこの経路だけで、確定するのは本人が
    「合っていた」を押したときに限る（IK-0399: 「違っていた」は本人の見立てが要件と
    合わなかったという申告なので完了にしない — ``notice`` に事実文を返す）。
    ``disagreed`` / ``verdict_wrong``（AI の観点提示がおかしい）は申告として記録するが
    完了には使わない — かつ進行を止めない（トピックはロック表示でも開ける）。語彙は R層と共有
    （``core/reconstruction/schema.py::SELF_CHECK_VALUES``）。
    """
    self_check = str(body.self_check or "").strip()
    if self_check not in check_review.SELF_CHECK_VALUES:
        raise HTTPException(status_code=422, detail="invalid self-check value")

    course_data = get_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")
    topic = find_course_topic(course_data, topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    topic_completed = False
    course_completed = False
    completed_topic_ids: list[str] = []
    try:
        if self_check in check_review.SELF_CHECK_ADVANCING:
            completion = record_topic_check_pass(
                current_user["id"], course_id, topic_id, course_data,
            )
            topic_completed = bool(completion.get("topic_completed"))
        else:
            # 申告の記録（本人の逐語・回答は残さない。「違っていた」の申告 / AI の観点提示への
            # 異議という事実だけ。IK-0399: disagreed も完了にしない）。
            logger.info(
                "check self-check %s course=%s topic=%s", self_check, course_id, topic_id,
            )
            completion = get_course_completion(current_user["id"], course_id, course_data)
        course_completed = bool(completion.get("course_completed"))
        completed_topic_ids = list(completion.get("completed_topic_ids") or [])
    except Exception:
        logger.warning(
            "Failed to record check self-check for user=%s course=%s topic=%s",
            current_user["id"], course_id, topic_id, exc_info=True,
        )

    return LearningCheckSelfCheckResponse(
        self_check=self_check,
        topic_completed=topic_completed,
        course_completed=course_completed,
        completed_topic_ids=completed_topic_ids,
        # IK-0399: 「違っていた」は完了にしない。その事実を1文で返す（数字なし）。
        notice=(
            _self_check_disagreed_notice(current_user["id"], course_id, topic_id)
            if self_check == "disagreed" else ""
        ),
    )


@router.get(
    "/courses/{course_id}/topics/{topic_id}/chat",
    response_model=LearningChatHistoryResponse,
)
def get_chat_history(
    course_id: str,
    topic_id: str,
    current_user: dict = Depends(_get_current_user),
) -> LearningChatHistoryResponse:
    """トピックのチャット履歴を返す。"""
    session = _pg_session()
    try:
        record = session.execute(
            sa_text("""
                SELECT history FROM learning_chat_history
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id AND topic_id = :topic_id
                LIMIT 1
            """),
            {"user_id": current_user["id"], "course_id": course_id, "topic_id": topic_id},
        ).fetchone()
    finally:
        session.close()

    if not record or not record[0]:
        return LearningChatHistoryResponse(history=[])

    history = record[0] if isinstance(record[0], list) else []
    # IK-0444: 出典番号の対応表の控えはサーバの内部の記帳。学習者向けの履歴には載せない。
    history = [
        {k: v for k, v in m.items() if k not in (CITATION_MAP_KEY, SCREEN_LEDGER_REFS_KEY)} if isinstance(m, dict) else m
        for m in history
    ]
    return LearningChatHistoryResponse(history=history)


@router.delete(
    "/courses/{course_id}/topics/{topic_id}/chat",
)
def delete_chat_history(
    course_id: str,
    topic_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """受講者本人のトピック別チャット履歴だけを削除する。

    質疑応答から派生した個人レイヤー、誤解記録、未回答ログなどは削除しない。
    """
    course_data = get_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")

    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                DELETE FROM learning_chat_history
                WHERE user_id = CAST(:user_id AS uuid)
                  AND course_id = :course_id
                  AND topic_id = :topic_id
            """),
            {"user_id": current_user["id"], "course_id": course_id, "topic_id": topic_id},
        )
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Failed to delete learning chat history for user=%s topic=%s", current_user["id"], topic_id)
        raise HTTPException(status_code=500, detail="Failed to delete chat history")
    finally:
        session.close()

    return {"status": "deleted"}


@router.delete(
    "/courses/{course_id}/topics/{topic_id}/chat/messages/{message_id}",
)
def delete_chat_message_from(
    course_id: str,
    topic_id: str,
    message_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """機能3（削除）: 指定メッセージ以降の往復を本人の履歴から取り除く。

    書き直しと同じ ``truncate_chat_and_supersede`` を使い、当該メッセージ・その回答・以降の
    往復を履歴から削除し、派生 interest_traces を status='superseded' にする（保持はする。P4）。
    再送は行わない（純粋な削除）。
    """
    course_data = get_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")

    try:
        result = truncate_chat_and_supersede(
            current_user["id"], course_id, topic_id, message_id, reason="delete"
        )
    except Exception:
        logger.exception(
            "Failed to delete chat message for user=%s topic=%s msg=%s",
            current_user["id"], topic_id, message_id,
        )
        raise HTTPException(status_code=500, detail="Failed to delete chat message")

    if result is None:
        raise HTTPException(status_code=404, detail="Message not found")

    # 第 23 波 F2: 取り消しの直後に、往復は会話から外れたが痕跡は状態を変えて残る事実を返す
    # （文言の正本は core/label_vocab.py。画面は JS に焼き込まずこの文をそのまま描く）。
    return {
        "status": "deleted",
        "removed_count": result["removed_count"],
        "fact": label_vocab.CHAT_TURN_WITHDRAWN_FACT,
    }


# ---------------------------------------------------------------------------
# 分野の地図 (Issue C-2/C-3) — ↗ アクションの型付き処理
# ---------------------------------------------------------------------------

def _atlas_safe_int(value, default: int = 1) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _atlas_step_dicts(raw) -> list[dict]:
    """クライアント添付の related / juxtapose を検証済みの dict 列に正規化する。"""
    out: list[dict] = []
    if isinstance(raw, list):
        for e in raw:
            if isinstance(e, dict):
                out.append({
                    "node_id": str(e.get("node_id") or ""),
                    "label": str(e.get("label") or ""),
                    "status": str(e.get("status") or ""),
                    "pill": str(e.get("pill") or ""),
                })
    return out


def _atlas_attribution(ctx: dict) -> dict:
    """帰属つき記録に焼き込む構造化ペイロード (自由文のみに依存しない)。"""
    return {
        "node_id": str(ctx.get("node_id") or ""),
        "level": _atlas_safe_int(ctx.get("level")),
        "skeleton_version": str(ctx.get("skeleton_version") or ""),
        "action": str(ctx.get("action") or ""),
        "node_label": str(ctx.get("node_label") or ""),
    }


def _atlas_topic_attribution(course_data: dict, topic_info: dict | None) -> dict | None:
    """通常学習 (地図アクション以外) の往復から topic → 骨格概念を解決し、個人層の
    「いまここ」を動かすための atlas 帰属を返す (gap1)。

    cheap path: 明示 binding + ラベル一致のみで解決する (corpus 経路は使わない)。
    骨格が無い / 対応概念が引けない場合は None。best-effort — 例外はチャットを止めない。
    """
    if not isinstance(topic_info, dict):
        return None
    try:
        from core import atlas as atlas_module
        from core import atlas_state
        from core import atlas_store

        session = _pg_session()
        try:
            cartridge_id = atlas_state.resolve_course_cartridge(session, course_data)
            if not cartridge_id:
                return None
            # migration 027: 骨格は DB 凍結版が正本 (同梱ファイルはフォールバック)
            skeleton = atlas_store.load_learner_skeleton(cartridge_id, session)
        finally:
            session.close()
        if skeleton is None:
            return None
        node_id = atlas_module.match_topic_to_concept(topic_info, skeleton)
        if not node_id:
            return None
        return {
            "node_id": node_id,
            "level": 1,
            "skeleton_version": skeleton.version,
            "action": "study",
            "node_label": str(topic_info.get("title") or ""),
        }
    except Exception:  # noqa: BLE001
        logger.warning("atlas topic attribution failed", exc_info=True)
        return None


def _atlas_action_response(
    user_id: str,
    course_id: str,
    topic_id: str,
    body: LearningChatRequest,
    course_data: dict,
    ctx: dict,
) -> LearningChatResponse | None:
    """地図の ↗ アクションのうち、決定論的に応答するもの (mind / learn) を処理する。

    - mind (気になる ↗): 学習者本人が宣言した違和感。既存 tension 記録経路
      (interest_traces kind='tension') に帰属つきで記録する。本人発の宣言なので
      candidate ではなく open (P1: 違和感を生成するのは人間 — ここでは人間が押している)。
    - learn (ここから学ぶ ↗): 学習パス提案カード (§8) を決定論的に生成して返す。
      リアルタイム LLM 生成はしない。
    - evid ほかは None を返し、通常の RAG フローに流す (帰属は呼び出し側で焼き込む)。
    """
    action = str(ctx.get("action") or "")
    node_label = str(ctx.get("node_label") or ctx.get("node_id") or "")
    attribution = _atlas_attribution(ctx)

    if action == "mind":
        record_interest_trace(
            user_id, course_id, topic_id,
            kind="tension",
            text=body.message,
            context_label=node_label,
            extra_payload={"atlas": attribution, "origin": "atlas_mind"},
            status="open",
        )
        answer = (
            f"「{node_label}」への引っかかりを、あなたの違和感として帰属つきで記録しました。\n"
            "記録は「問いの軌跡」に残ります。言葉にできるようになったら、"
            "いつでも自分の言葉で書き直せます。"
        )
        persist_chat_history(
            user_id, course_id, topic_id,
            body.history, body.message, answer,
            user_message_id=body.message_id or None,
        )
        return LearningChatResponse(answer=answer, course_update=None, shape=verbatim_shape_dto(answer))

    if action == "learn":
        interest_view = get_interest_traces(user_id, course_id, topic_id)
        card = build_learning_path_card(
            node_id=str(ctx.get("node_id") or ""),
            node_label=node_label,
            level=_atlas_safe_int(ctx.get("level")),
            skeleton_version=str(ctx.get("skeleton_version") or ""),
            node_status=str(ctx.get("node_status") or ""),
            node_pill=str(ctx.get("node_pill") or ""),
            related=_atlas_step_dicts(ctx.get("related")),
            juxtapose=_atlas_step_dicts(ctx.get("juxtapose")),
            course_topics=course_topics(course_data),
            interest_traces=(interest_view or {}).get("traces") or [],
        )
        answer = (
            f"「{node_label}」からの学習パスの候補です。"
            "各ステップに出所（教材 / AI一般知識）と台帳の状態を添えています。"
        )
        record_interest_trace(
            user_id, course_id, topic_id,
            kind="question",
            text=body.message,
            context_label=node_label,
            extra_payload={"atlas": attribution, "atlas_path_proposed": True},
        )
        persist_chat_history(
            user_id, course_id, topic_id,
            body.history, body.message, answer,
            user_message_id=body.message_id or None,
        )
        return LearningChatResponse(
            answer=answer, course_update=None, atlas_path_card=card, shape=verbatim_shape_dto(answer),
        )

    return None


# 第 22 周 A2（IK-0611 派生）: 「🧪 動かして確かめる」パネルの UI 論理アンカー。パネルが開いて
# いる（画面文脈に ``selection.simulation_run_id`` がある）往復では、使い方の検索をこの節の一族に
# 寄せる。パネルが開いていることは画面の明示状態で、推定ではない（LC4 の許された入力）。
_SIMULATION_LAB_UI_ANCHOR = "material.simulation-lab"


def _simulation_panel_open(body: LearningChatRequest, *, course_id: str) -> bool:
    """学習者が検証シミュレーションのパネルで実行を開いているか（画面文脈の参照だけで判定）。"""
    return bool(
        selected_simulation_run_id(_screen_selection_for_anchor(body, course_id=course_id))
    )


def _is_simulation_result_question(body: LearningChatRequest, *, course_id: str) -> bool:
    """開いている実行の**結果の言葉**（未測定・一致・分離・記載値…）を問う発話か。

    これは画面の使い方ではなく、その実行の結果の意味を問うもの。使い方マニュアルの経路
    （LLM 0 回・本文素通し）では SA層 4-e の実行の事実文が届かないので、HELP に回さず通常の
    RAG 経路へ流す（非LLM・当該発話 + 画面の明示状態だけ = LC4 / LC5。様相は変えない = LC1）。
    """
    return mentions_simulation_result(body.message) and _simulation_panel_open(
        body, course_id=course_id
    )


_USAGE_HELP_FOOTER = "教材の内容についての質問なら、そのまま送り直してください。"


def _normalize_for_resend(text: str) -> str:
    return re.sub(r"[\s。．.!！?？、,，]+", "", (text or "").casefold())


def _is_resend_after_usage_help(body: LearningChatRequest) -> bool:
    """使い方の回答の直後に、同じ発話がそのまま送り直されたか（IK-1005・決定論・非LLM）。

    使い方の回答は末尾で「教材の内容についての質問なら、そのまま送り直してください」と
    案内する。分類は当該発話だけで決まる（LC4）ので、同じ文を送り直すと同じ使い方の回答に
    戻る行き止まりだった。直前の assistant ターンが使い方の回答（末尾がこの案内）で、その前の
    user ターンと今の発話が同じなら、案内どおり教材の内容の問いとして通常の RAG へ流す。
    入力は当該発話 + 直前の往復（画面に見えている会話）だけ（セッションを跨がない）。
    """
    history = list(getattr(body, "history", None) or [])
    current = _normalize_for_resend(getattr(body, "message", "") or "")
    if not current or len(history) < 2:
        return False
    last = history[-1] if isinstance(history[-1], dict) else {}
    if str(last.get("role") or "") != "assistant":
        return False
    content = str(last.get("content") or "").rstrip()
    if not (content.endswith(_USAGE_HELP_FOOTER) or content.endswith(_USAGE_HELP_FOOTER_EN)):
        return False
    previous_user = history[-2] if isinstance(history[-2], dict) else {}
    if str(previous_user.get("role") or "") != "user":
        return False
    return _normalize_for_resend(str(previous_user.get("content") or "")) == current


def _is_screen_fact_question(body: LearningChatRequest, *, course_id: str) -> bool:
    """画面に出ている札・事実文の意味を、画面文脈（SA層）を伴って問う発話か（IK-1005）。

    分野の地図で場所を開いている（``view.atlas_node_label`` = IK-0907 第 4 波の画面の明示状態）
    とき、その場所の名前か「札」「地図」に触れる問いは、使い方マニュアルの一般論ではなく
    その場所の事実（札の説明と台帳の状態 — SA層の解決器が渡す）で答えるべきもの。HELP に
    回さず RAG へ流す（``manual_help_kb_design.md`` §9 の根 4 と同じ規律・LLM を増やさない）。
    """
    payload = getattr(body, "screen_context", None)
    if payload is None:
        return False
    try:
        ctx = normalize_screen_context(payload.model_dump())
    except Exception:  # pragma: no cover - 正規化は例外を出さない契約
        return False
    if ctx is None or ctx.screen != SCREEN_LEARNING:
        return False
    declared_course_id = str(ctx.selection.get("course_id") or "")
    if declared_course_id and declared_course_id != str(course_id):
        return False
    msg = getattr(body, "message", "") or ""
    # IK-1064: 教材の要素（部品の文脈など）を開いて、その要素の説明・出所・検証の事実を問う発話も
    # 使い方ではなく画面の事実（SA層の element の解決器が渡す）で答える。
    element_label = str(ctx.selection.get("element_label") or "").strip()
    if str(ctx.selection.get("element_id") or "").strip() and (
        (element_label and element_label in msg)
        or any(word in msg for word in _SCREEN_ELEMENT_REFERENCE_WORDS)
    ) and any(word in msg for word in _SCREEN_ELEMENT_FACT_WORDS):
        return True
    label = str(ctx.view.get("atlas_node_label") or "").strip()
    if not label:
        return False
    return label in msg or "札" in msg or "地図" in msg


#: IK-1064: 開いている要素を指す語と、画面に出た事実（説明・出所・承認・検証）を問う語。
_SCREEN_ELEMENT_REFERENCE_WORDS = ("この部品", "この要素", "この説明", "この主張", "この式", "ここ")
_SCREEN_ELEMENT_FACT_WORDS = ("説明", "書いた", "書いて", "先生", "教員", "承認", "検証", "確か", "共通部品")


def _usage_help_goes_to_rag(body: LearningChatRequest, *, course_id: str) -> bool:
    """使い方に見える発話を HELP に回さず RAG へ流すか（推定の経路だけに効く・明示は HELP）。"""
    return (
        _is_simulation_result_question(body, course_id=course_id)
        or _is_resend_after_usage_help(body)
        or _is_screen_fact_question(body, course_id=course_id)
    )
_USAGE_HELP_NOT_DOCUMENTED = "その使い方の説明はまだ整備されていません。"
# 英語の問い（かな・漢字を含まない発話）への固定文。使い方マニュアルは日本語だけなので、
# 語の照合では節に当たらない（英語の語が日本語の節に偶然重なって目次・無関係な節が返っていた）。
_USAGE_HELP_JA_ONLY_NOTE_EN = (
    "The usage guide is written in Japanese. Here is the section that matches what you have open."
)
_USAGE_HELP_FOOTER_EN = "If this is a question about the course material, please send it again."
_USAGE_HELP_NOT_DOCUMENTED_EN = (
    "I could not find the part of the usage guide (written in Japanese) that answers this."
)


def _usage_help_response(
    user_id: str,
    course_id: str,
    topic_id: str,
    body: LearningChatRequest,
    *,
    on_llm_call: Callable[[], None] | None = None,
    return_none_if_undocumented: bool = False,
) -> LearningChatResponse | None:
    """学生 HELP ルートのハンドラ（設計 §1-3、ui_anchor 優先は §5.2/§9-1）。

    ``return_none_if_undocumented``（IK-0936）: 該当節が無いとき固定文を返さず、痕跡も履歴も
    残さずに ``None`` を返す（呼び出し側が通常の RAG 経路へ戻す）。分類経由の英語の問いだけが使う。

    docs/manual/student/ の凍結索引を検索し、テキスト経路は本文素通し（パラフレーズ
    禁止・quota 非消費）、音声・casual 経路は 1 LLM コールで会話調へ整形する
    （quota は既存 ``on_llm_call`` で消費）。無ヒット・未整備時は LLM を呼ばず固定文
    （捏造禁止, P4）。CHIT_CHAT/LEARNING_ADVICE と同型の早期 return ハンドラで、
    呼び出し側（learning_chat）はここより後段の意図分類・前提知識チェック・
    誤解検出・tension prefilter に到達しない。

    ``body.ui_anchor``（インスペクト・モード中にラッチされていた UI 論理アンカー）が
    あり、かつマップ済みなら、対応マニュアル節を検索より優先して直接解決する
    （マップ未整備・解決失敗なら通常の ``search_manual`` にフォールバック）。
    ``ui_anchor`` が指定された場合、記録する help_usage 痕跡の anchor 値は
    documented/no_hit を問わず常に ``"ui:<ui_anchor>"``（demand 追跡を UI 要素単位に
    一本化する。実際に応答した節は ``manual_citations`` 側の file/anchor/title に
    保持される）。
    """
    ui_anchor_id = (body.ui_anchor or "").strip() or None

    hits: list[dict] = []
    if ui_anchor_id and _resolve_ui_anchor is not None:
        try:
            resolved = _resolve_ui_anchor(ui_anchor_id)
        except Exception:
            logger.warning(
                "resolve_ui_anchor failed for usage help ui_anchor priority; "
                "falling back to keyword search",
                exc_info=True,
            )
            resolved = None
        if resolved and _split_manual_ref is not None:
            manual_file, manual_anchor = _split_manual_ref(resolved.get("manual_anchor", ""))
            hits = [{
                "file": manual_file,
                "anchor": manual_anchor,
                "title": resolved.get("title", ""),
                "body": resolved.get("body", ""),
                "audience": "student",
                "citation": f"manual/student/{manual_file}#{manual_anchor}",
                "documented": True,
            }]

    # 第 22 周 A2: 英語の問いは日本語マニュアルに語で当たらない（偶然の重なりで目次・無関係な節が
    # 返る）ので語の照合を使わず、ベクトル補助層 → 開いているパネルの節の順に当たる。
    # パネルが開いていれば、その節の一族を検索の先頭に寄せる（画面の明示状態だけを使う）。
    english_query = _is_kana_kanji_free(body.message)
    panel_section: dict | None = None
    if (
        not ui_anchor_id
        and _resolve_ui_anchor is not None
        and _split_manual_ref is not None
        and _simulation_panel_open(body, course_id=course_id)
    ):
        try:
            panel_resolved = _resolve_ui_anchor(_SIMULATION_LAB_UI_ANCHOR)
        except Exception:
            logger.debug("resolve_ui_anchor failed for simulation panel", exc_info=True)
            panel_resolved = None
        if panel_resolved:
            panel_file, panel_anchor = _split_manual_ref(panel_resolved.get("manual_anchor", ""))
            if panel_file and panel_anchor:
                panel_section = {
                    "file": panel_file,
                    "anchor": panel_anchor,
                    "title": panel_resolved.get("title", ""),
                    "body": panel_resolved.get("body", ""),
                    "audience": "student",
                    "citation": f"manual/student/{panel_file}#{panel_anchor}",
                    "documented": bool(str(panel_resolved.get("body") or "").strip()),
                }

    if not hits and _search_manual is not None and not english_query:
        search_kwargs: dict = {"audience": "student", "limit": 3, "screen": body.screen_mode}
        if panel_section:
            search_kwargs["prefer_anchor"] = panel_section["anchor"]
        try:
            hits = _search_manual(body.message, **search_kwargs) or []
        except Exception:
            logger.warning("search_manual failed for usage help route; falling back to no-hit", exc_info=True)
            hits = []

    top = hits[0] if hits else None
    documented = bool(top) and bool(top.get("documented", True))

    # ベクトル補助層フォールバック（Phase 3 ①）: 非ベクトル検索が documented
    # ヒットを返さなかったときのみ試す。ヒットすれば通常の documented 経路と
    # 同じ応答（素通し + manual_citations + quota 非消費）に合流する。
    used_vector = False
    if not documented and _vector_search_manual is not None:
        try:
            vector_hits = _vector_search_manual(body.message, audience="student", limit=3) or []
        except Exception:
            logger.warning(
                "vector_search_manual failed for usage help fallback; falling back to no-hit",
                exc_info=True,
            )
            vector_hits = []
        if vector_hits:
            if panel_section:
                # 開いているパネルの節の一族に当たったものを先に（並べ替えだけ・足さない）。
                family = panel_section["anchor"]
                vector_hits = sorted(
                    vector_hits,
                    key=lambda h: 0 if (
                        str(h.get("anchor") or "") == family
                        or str(h.get("anchor") or "").startswith(family + "-")
                    ) else 1,
                )
            top = vector_hits[0]
            documented = bool(top.get("documented", True))
            used_vector = True

    # 第 22 周 A2: どの検索にも当たらず、パネルが開いているなら、その節を返す（画面の明示状態）。
    if not documented and panel_section and panel_section.get("documented"):
        top = panel_section
        documented = True

    is_casual = (body.intent_mode or "").strip() == "casual"
    degraded = False

    # ui_anchor 指定時は痕跡の anchor を常に "ui:<ui_anchor>" に一本化する（§9-1）。
    # 未指定時は従来どおり search_manual/vector が見つけた節の citation を使う。
    trace_anchor = f"ui:{ui_anchor_id}" if ui_anchor_id else None

    footer = _USAGE_HELP_FOOTER_EN if english_query else _USAGE_HELP_FOOTER
    if not documented and return_none_if_undocumented:
        return None
    if not documented:
        not_documented = (
            _USAGE_HELP_NOT_DOCUMENTED_EN if english_query else _USAGE_HELP_NOT_DOCUMENTED
        )
        answer = f"{not_documented}\n\n{footer}"
        manual_citations = None
        record_interest_trace(
            user_id, course_id, topic_id,
            kind="help_usage",
            text="使い方の質問",
            extra_payload={"help_anchor": trace_anchor, "documented": False, "no_hit": True},
        )
    else:
        citation = str(top.get("citation") or "")
        manual_citations = [{
            "file": top.get("file", ""),
            "anchor": top.get("anchor", ""),
            "title": top.get("title", ""),
        }]
        body_text = str(top.get("body") or "")
        if is_casual:
            # 音声・casual 経路: 生 Markdown の読み上げは体験として成立しないため
            # 1 LLM コールで会話調へ整形する（quota は on_llm_call で消費）。
            if on_llm_call:
                on_llm_call()
            params = get_llm_params("fast")
            prompt = (
                "以下はシステムの使い方マニュアルの抜粋です。この内容だけを根拠に、"
                "学習者からの音声での質問に短い話し言葉で分かりやすく答えてください。"
                "マニュアルに書かれていない情報を付け足したり断定したりしないでください。\n\n"
                f"質問: {body.message}\n\nマニュアル抜粋:\n{body_text}"
            )
            try:
                formatted = generate_text(
                    messages=[{"role": "user", "content": prompt}],
                    model=params["model"],
                    reasoning_effort=params["reasoning_effort"],
                ).strip()
                if not formatted:
                    raise ValueError("empty response")
                # 応答の骨格（RS3）: 整形した会話調の本文だけを区画に通す（問い返しは 1 つまで）。
                # マニュアル本文そのもの（下のテキスト経路・整形失敗の素通し）は組み替えない。
                formatted = render_answer_text(assemble_response_shape(
                    answer=formatted, learner_message=body.message, is_discuss=False,
                    gate_text=None, degraded=False,
                ))
                answer = f"{formatted}\n\n{footer}"
            except Exception:
                logger.warning("usage help casual LLM formatting failed; falling back to raw body", exc_info=True)
                answer = f"{body_text}\n\n{footer}"
                degraded = True
        else:
            # テキスト経路: 凍結本文を素通し（パラフレーズによる意味ドリフトをゼロにする）。
            answer = f"{body_text}\n\n[出典1]\n\n{footer}"
            if english_query:
                # 英語の問いには、本文が日本語であることを先に一行で言う（本文は言い換えない）。
                answer = f"{_USAGE_HELP_JA_ONLY_NOTE_EN}\n\n{answer}"
        trace_payload = {
            "help_anchor": trace_anchor or (citation or None),
            "documented": True,
            "no_hit": False,
        }
        if used_vector:
            # P4（出所の正直さ）: 非ベクトル索引ではなくベクトル補助層で
            # ヒットしたことを痕跡に残す（質問逐語は積まない）。
            trace_payload["vector"] = True
        record_interest_trace(
            user_id, course_id, topic_id,
            kind="help_usage",
            text=top.get("title") or "使い方の質問",
            extra_payload=trace_payload,
        )

    persist_chat_history(
        user_id, course_id, topic_id,
        body.history, body.message, answer,
        user_message_id=body.message_id or None,
        # 履歴復元後もマニュアル出典チップ（📖）を保つ。chunk ではないので出典チップ
        # （/source-chunk/）には繋がらず、本文の [出典1] は素通しのままでよい。
        assistant_meta={"manual_citations": manual_citations},
    )
    return LearningChatResponse(
        answer=answer,
        course_update=None,
        manual_citations=manual_citations,
        degraded=degraded,
        # 応答の骨格: マニュアル本文・無ヒット固定文は組み替えず区画を読むだけ。
        shape=verbatim_shape_dto(answer),
    )


def _run_learning_turn(gen) -> LearningChatResponse:
    """``_learning_chat_core`` の generator を同期に回し、最終 DTO だけを返すドライバ。

    ストリーミング Phase 3-a（設計書 §3.3）: 非ストリーム経路は本関数を通ることで、
    前処理・後処理を1つの関数に保ったまま従来と同じ ``LearningChatResponse`` を返す
    （途中のイベントは捨てる = ST7「非ストリーム API は不変」）。
    """
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        return stop.value


def _stream_answer(messages: list[dict], *, model: str, usage_ctx: dict):
    """本文を逐次生成し ``("delta", text)`` を yield、全文を ``return`` する。

    ストリーミング Phase 3-a（設計書 §3.3）: **このモジュールで
    ``generate_text_stream`` を呼ぶのはここ1箇所**。U層の帰属は値渡し
    （``usage_ctx``）で、contextvar を yield を跨いで開かない（§3.2）。
    """
    chunks: list[str] = []
    for piece in generate_text_stream(messages=messages, temperature=0.3, model=model, usage_ctx=usage_ctx):
        if not piece:
            continue
        chunks.append(piece)
        yield ("delta", piece)
    return "".join(chunks)


@router.post(
    "/courses/{course_id}/topics/{topic_id}/chat",
    response_model=LearningChatResponse,
)
def learning_chat(
    course_id: str,
    topic_id: str,
    body: LearningChatRequest,
    current_user: dict = Depends(_get_current_user),
) -> LearningChatResponse:
    """RAG統合された学習チャットエンドポイント（意図分類ルーティング付き）。

    本体は ``_learning_chat_core``。コーパス回遊 Phase B（コース無し論文議論、
    ``docs/features/corpus_roaming_design.md`` §5.3）の document 直付けファサード
    （``document_discuss_chat``）と**同じコア**を通すための薄い委譲で、コース経路の
    挙動・シグネチャ・処理順序は完全に不変（CR2）。

    ストリーミング Phase 3-a（設計書 §3.3）でコアが generator になったため、
    ``_run_learning_turn`` で同期に回して従来と同じ DTO を返す（ST7）。
    """
    return _run_learning_turn(_learning_chat_core(course_id, topic_id, body, current_user))


def _learning_chat_core(
    course_id: str,
    topic_id: str,
    body: LearningChatRequest,
    current_user: dict,
    *,
    course_data: dict | None = None,
    scope_document_ids: set[str] | None = None,
    stream: bool = False,
):
    """学習チャット本体（コース経路 / document 直付け経路の共通コア）。

    **generator 関数**（ストリーミング Phase 3-a, 設計書 §3.3「生成器の継ぎ目」）。
    前処理・後処理を2つのエンドポイントが別々に持たないための構造で、値は
    ``return LearningChatResponse(...)``（＝ ``StopIteration.value``）で返る。
    同期に回すときは ``_run_learning_turn(...)`` を通す（イベントは捨てられる）。
    ``stream=True`` のときだけ本文が ``("delta", text)`` として流れる。

    コース経路（``learning_chat``）は追加引数を渡さず、従来どおり
    ``get_course_data`` でコースを解決する（処理順序を含め挙動不変）。

    コーパス回遊 Phase B の document 直付け経路（``document_discuss_chat``）は
    ``course_id`` にセンチネル（``core.discuss.context.document_context_id``）、
    ``course_data`` に document 由来の合成データ、``scope_document_ids`` に
    RAG スコープ（当該 document のみ）を渡す。可視性ゲート
    （``user_can_view_document``）は呼び出し側で済ませている前提（CR1）。

    - ``course_data``: 解決済みのコースデータ。``None`` なら従来どおり本関数内で解決する。
    - ``scope_document_ids``: RAG の ``allowed_document_ids`` の明示指定。
      ``None`` ならコース経路の従来ロジック（discuss_scope / 可視集合）。
    """
    # チャット型AI支援の共通基盤整理 §1: このリクエストで最初に LLM を呼ぶ直前に1回だけ
    # コスト上限を消費する（リクエストスコープの quota_state で多重カウントを防止）。
    _quota_state: dict = {"consumed": False}

    def _consume_quota() -> None:
        _consume_learning_chat_quota(current_user["id"], _quota_state)

    # レビュー確定の修正3: discuss_scope の値検証（不正値 422）は、以降の
    # truncate_chat_and_supersede（機能3の書き直し）より前に行う。従来はこの検証が
    # RAG 検索直前まで遅延しており、不正な discuss_scope を伴う replace_message_id
    # リクエストがサーバ正本の履歴を巻き戻したうえで 422 になっていた
    # （履歴だけ消えて処理は失敗する片手落ちを防ぐ）。詳細文言は後段の本検証
    # （discuss_scope 解決ブロック）と一致させる。
    if (body.intent_mode or "").strip() == "discuss":
        _discuss_scope_precheck = (body.discuss_scope or "course_sources").strip()
        if _discuss_scope_precheck not in ("course_sources", "all_visible"):
            raise HTTPException(
                status_code=422,
                detail=(
                    "discuss_scope には course_sources か all_visible を指定してください"
                    f"（受信値: {_discuss_scope_precheck!r}）。"
                ),
            )

    # 理解サイクル Phase 2（docs/features/understanding_cycle_design.md §8）: cycle_mode の
    # 値検証も discuss_scope precheck と同型で、truncate（機能3の書き直し）より前に行う。
    _cycle_mode_precheck = (body.cycle_mode or "").strip()
    if _cycle_mode_precheck and _cycle_mode_precheck not in ("elicit", "diff"):
        raise HTTPException(
            status_code=422,
            detail=(
                "cycle_mode には elicit か diff を指定してください"
                f"（受信値: {_cycle_mode_precheck!r}）。"
            ),
        )

    # 楽屋モード（構造の降下路 docs/features/structure_descent_design.md §4）の判定は
    # ハンドラ冒頭で前倒しする（2026-08-15 レビュー是正）: 現行フロントは楽屋から
    # typed action / 地図アクションを送らないが、サーバ側防御として backstage のときは
    # EXPLAIN_GRAPH_ELEMENT（body.action）と地図 ↗（body.atlas_context）の early-return
    # 記録経路（kind='question' + structure_anchor / atlas 帰属の焼き込み）に流さず、
    # 常に通常の楽屋質問（kind='backstage_question'）として処理する（SD4）。
    # 非 backstage のときは何も変更しない（既存挙動は完全不変）。
    _is_backstage = bool(body.backstage)
    if _is_backstage:
        body.action = None
        body.atlas_context = None

    # 1. コースデータを取得（document 直付けファサードは解決済みの合成データを渡すため
    #    ここでのコース解決自体を行わない = センチネル course_id が
    #    get_course_data / _apply_course_version_view に流れ込まない）。
    if course_data is None:
        course_data = get_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")
    # コーパス回遊 Phase B（設計 §5.1）: センチネル判定はここ1箇所で行い、以降の
    # ラベル・コース単位設定の読み出しの分岐に使う（文字列組み立ては core/discuss/context.py が正本）。
    _document_context_id = parse_document_context(course_id)

    # 機能3（書き直し）: replace_message_id 指定時は、その往復以降をサーバ正本の履歴から
    # 取り除き、派生 interest_traces を supersede してから、message を同じ位置から再処理する。
    # サーバの履歴を正本にするため、切り詰め済みの履歴で body.history を上書きし、
    # 以降の文脈構築・永続化（persist_chat_history が全体を UPSERT）を一貫させる。
    if body.replace_message_id:
        _trunc = truncate_chat_and_supersede(
            current_user["id"], course_id, topic_id, body.replace_message_id
        )
        if _trunc is not None:
            body.history = _trunc["truncated_history"]
    else:
        _trunc = None

    # IK-0432: 出典番号を会話の中で固定する。保存済み履歴の assistant ターンが持つ
    # ``sources`` から「チャンク → 番号」を引き、描画メタを落として送り返された往復には
    # 保存済みのメタを戻す（その往復の保存で sources を失わない）。書き直しで切り詰めた
    # 場合は body.history がサーバ正本そのものなので追加の読み出しをしない。
    _stored_history = [] if _trunc is not None else load_stored_chat_history(
        current_user["id"], course_id, topic_id
    )
    body.history = _rehydrate_history_sources(body.history, _stored_history)
    # IK-0466: 書き直しで取り除いた往復が出した番号も予約する（その番号を別のチャンクへ
    # 振り直さない — 学習者の画面には直前まで出ていた番号）。
    _removed_turns = list((_trunc or {}).get("removed_history") or [])
    _citation_numbers = _SessionCitationNumbers(_stored_history, body.history, _removed_turns)
    body.history = _carry_citation_map(body.history, _citation_numbers)

    topic_info = find_course_topic(course_data, topic_id)
    # discuss モード（設計 §6.2）: 予約 topic_id は既存トピックに存在しないため
    # find_course_topic は None を返し topic_title は生の topic_id にフォールバックする。
    # ここでラベル変換することで、表示・プロンプト・痕跡 context_label すべてに一括で効く。
    if topic_id == DISCUSSION_TOPIC_ID:
        # コーパス回遊 Phase B（設計 §5.4）: コース外（document 直付け）の議論は
        # 「論文との議論（コース外）」と正直に名乗る。ラベル変換はここ1箇所なので、
        # 表示・プロンプト・痕跡 context_label すべてに一括で効く。
        topic_title = (
            DOCUMENT_DISCUSSION_TOPIC_LABEL if _document_context_id else DISCUSSION_TOPIC_LABEL
        )
        _origin_topic_info = {"id": DISCUSSION_TOPIC_ID, "title": topic_title}
    else:
        topic_title = topic_info["title"] if topic_info else topic_id
        _origin_topic_info = topic_info
    course_title = _course_title(course_data, default=course_id)
    # domain が未設定の場合は course_title にフォールバック
    domain = course_data.get("domain") or course_title
    response_persona = course_persona_settings(course_data)["response_persona"]
    support_agent = LearningSupportAgent(course_id, course_data)
    # L2 位置・復帰: クライアントが報告した現在位置（segment/scroll）を origin に取り込み、
    # 寄り道に入っても同じ位置へ正確に復帰できるようにする。
    _anchor = body.position_anchor or {}
    _seg = int(_anchor.get("segment_id") or 0)
    # IK-1122: 区画を報告したか（app.js はレクチャー中だけ送る）。構造帰属は報告の無い 0 を区画にしない。
    _seg_reported = _anchor.get("segment_id") is not None
    _scroll = int(_anchor.get("scroll_offset") or 0)
    # レビュー確定の修正4: origin_for_topic に topic_info=None を渡すと
    # LearningSupportOrigin.topic_title が生の topic_id（"_discussion"）にフォールバック
    # してしまう（EXPLAIN_GRAPH_ELEMENT 経路等で UI に露出しうる）。ラベル変換は上の1箇所に
    # 留め、discussion のときは _origin_topic_info（変換後ラベル入り）を渡す。
    support_origin = support_agent.origin_for_topic(
        topic_id, _origin_topic_info, segment_id=_seg, scroll_offset=_scroll
    )

    if body.support_action == "return_to_learning_path":
        result = support_agent.return_to_path_result((body.support_context or {}).get("origin"))
        persist_chat_history(
            current_user["id"], course_id, topic_id,
            body.history, body.message, result.answer,
        )
        # 応答の骨格: 固定文は組み替えず区画を読むだけ（早期 return でも shape を埋める）。
        return LearningChatResponse(
            **result.model_dump(), course_update=None, shape=verbatim_shape_dto(result.answer),
        )

    # UIサジェスト由来の明示アクションは自然文の意図分類より優先する。
    if body.action == "EXPLAIN_GRAPH_ELEMENT":
        with usage_context("learning:chat", user_id=current_user["id"], course_id=course_id):
            graph_response = _generate_graph_element_explanation(
                user_id=current_user["id"],
                course_id=course_id,
                topic_id=topic_id,
                course_title=course_title,
                topic_title=topic_title,
                course_data=course_data,
                body=body,
                on_llm_call=_consume_quota,
            )
        # グラフ要素の説明は常に detour（origin=現在アンカー）として扱い、
        # どの入口由来でも「学習パスに戻る」を提示する。
        clean_answer, inline_actions = extract_inline_actions(graph_response.answer)
        result = support_agent.with_learning_actions(
            answer=clean_answer,
            mode="detail_explanation",
            origin=support_origin,
            include_continue=False,
            extra_actions=inline_actions,
        )
        # 構造帰属（方法A）: 要素タップは ground truth のアンカー。問いとして
        # learner_selected 帰属付きで記録する（同期・非LLM）。
        _tap_anchor = _learner_selected_anchor(body)
        record_interest_trace(
            current_user["id"], course_id, topic_id,
            kind="question",
            text=body.message or f"{body.element_label or body.element_id}について質問",
            context_label=" · ".join(
                [s for s in [support_origin.chapter_title, topic_title] if s]
            ),
            extra_payload={
                "position_anchor": build_position_anchor(topic_id, _seg, _scroll),
                "structure_anchor": _tap_anchor,
            } if _tap_anchor else None,
        )
        return LearningChatResponse(
            **result.model_dump(),
            course_update=graph_response.course_update,
            structure_anchor=_tap_anchor,
            # 応答の骨格: 生成本文は _generate_graph_element_explanation が assemble 済み。
            shape=verbatim_shape_dto(result.answer),
        )

    # 学生 HELP ルート（設計 §1-3）: casual バイパス（次の _is_casual 判定）より手前に
    # 置く非LLM pre-route。typed action (usage_help) または保守的なキーワード判定
    # (_is_usage_question) でヒットしたら、ここで早期 return し、以降の意図分類・
    # 前提知識チェック・誤解検出・tension prefilter に構造的に到達させない
    # （ハンズフリー中の「これどう使うの」に効く唯一の位置）。分野の地図の ↗ アクション
    # （atlas_context）とは競合させないため、atlas_context が無いときのみ判定する。
    if not (isinstance(body.atlas_context, dict) and body.atlas_context):
        _is_usage_help = (
            _route_for_typed_action(body.support_action) == "USAGE_HELP"
            # 分野語彙（内容質問の誤爆ガード）はコースのカートリッジから読む
            # （分野名をコードに書かない。導出できないコースでは分野非依存語のみ）。
            or (
                _is_usage_question(
                    body.message,
                    cartridge_id=course_cartridge_id(course_data) or None,
                )
                # 第 22 周 A2: 開いている実行の結果の言葉を問うなら使い方ではない（RAG 経路へ）。
                # IK-1005: 使い方の回答の直後の送り直し・画面の札の意味の問い（SA層あり）も RAG へ。
                and not _usage_help_goes_to_rag(body, course_id=course_id)
            )
        )
        if _is_usage_help:
            with usage_context("learning:help_usage", user_id=current_user["id"], course_id=course_id):
                return _usage_help_response(
                    current_user["id"], course_id, topic_id, body,
                    on_llm_call=_consume_quota,
                )

        # IK-0397: 理解度を点数・割合で求める発話は、意図分類（LLM）の前に固定の事実文で
        # 答える（非LLM・quota 非消費・数値非表示の原則を LLM に言い換えさせない）。
        # 痕跡は新しい kind を作らない（学習相談の一般アドバイスと同じく記録しない）。
        if _is_understanding_score_request(body.message):
            _score_reply = (
                label_vocab.UNDERSTANDING_SCORE_REQUEST_REPLY_EN
                if _is_kana_kanji_free(body.message)
                else label_vocab.UNDERSTANDING_SCORE_REQUEST_REPLY
            )
            persist_chat_history(
                current_user["id"], course_id, topic_id,
                body.history, body.message, _score_reply,
                user_message_id=body.message_id or None,
                assistant_meta={"content_grounding": "model_generated"},
            )
            return LearningChatResponse(
                answer=_score_reply,
                course_update=None,
                content_grounding="model_generated",
                shape=verbatim_shape_dto(_score_reply),
            )

        # IK-0434: お礼・締めくくりだけの発話は、検索も回答生成もせず固定の1文で応じる
        # （非LLM・quota 非消費・出典なし・問い返しなし。discuss も同じ）。typed action・
        # テキスト選択・理解サイクル・確認問題の壁打ちがある往復は対象にしない（狭く保つ）。
        if (
            not body.support_action
            and not (body.selection_text or "").strip()
            and not (body.cycle_mode or "").strip()
            and not body.check_scaffold
            and _is_closing_utterance(body.message)
        ):
            # 定型句だけの短い発話なので、「かな・漢字を含まない」を英語の目印にする
            # （``_is_mostly_latin`` の 8 文字基準では "Thanks!" を拾えない）。
            _closing_reply = (
                label_vocab.CLOSING_UTTERANCE_REPLY_EN
                if _is_kana_kanji_free(body.message)
                else label_vocab.CLOSING_UTTERANCE_REPLY
            )
            # IK-0447: 締めくくりの定型文は内容の説明ではないので出所の分類を付けない
            # （model_generated にすると「出典なしの AI の説明」の出所行が付く）。
            persist_chat_history(
                current_user["id"], course_id, topic_id,
                body.history, body.message, _closing_reply,
                user_message_id=body.message_id or None,
            )
            return LearningChatResponse(
                answer=_closing_reply,
                course_update=None,
                content_grounding=None,
                shape=verbatim_shape_dto(_closing_reply),
            )

    # カジュアル対話モード（気軽に話せる先生・ハンズフリー音声会話）:
    # 意図分類（雑談拒否）・前提知識ゲート・誤解検出をバイパスし、RAG検索と
    # tier 集約（根拠の一線）はそのまま通す。
    _is_casual = (body.intent_mode or "").strip() == "casual"
    # discuss モード（「論文と話す」, 設計 §6.2 Phase 1）: casual と同型の3点バイパス
    # （意図分類・前提知識ゲート・detour化）を共有するが、応答スタイルは会話調ではなく
    # 学術ディスカッション調（_get_discuss_system_prompt）にする。
    _is_discuss = (body.intent_mode or "").strip() == "discuss"
    # 理解サイクル Phase 2（設計 §8）: AI 4モードのうち Elicit/Diff は既存 discuss の
    # 1コール地点に相乗りする。値検証（elicit/diff 以外は 422）は本処理より前で完了済み。
    # フロントは cycle_mode を intent_mode=discuss と併せて送るため _is_discuss は
    # 通常 true だが、_chat_feature の分岐は cycle_mode を独立に優先させる。
    _cycle_mode = (body.cycle_mode or "").strip()
    _cycle_chat_feature = {
        "elicit": "learning:cycle_elicit",
        "diff": "learning:cycle_diff",
    }.get(_cycle_mode)
    # 楽屋モード（構造の降下路 docs/features/structure_descent_design.md §4）:
    # 楽屋からの質問は既存 learning_chat に相乗りし、**記録面だけを私有化**する
    # （痕跡 kind='backstage_question'・教員集約/tension mining の対象外）。
    # v1 では system prompt を追加しない — 楽屋は記録の私有化であって
    # 応答様式の変更ではない（通常 RAG 回答のまま）。
    # ※ _is_backstage 自体はハンドラ冒頭で判定済み（typed action / atlas の
    #   early-return 経路より前 — 2026-08-15 レビュー是正）。

    # 分野の地図 (Issue C-2/C-3): ↗ アクションは型付きなので意図分類を経由しない。
    # mind / learn は決定論的に応答し、evid ほかは通常の RAG フローへ流す。
    _atlas_ctx = body.atlas_context if isinstance(body.atlas_context, dict) else None
    if _atlas_ctx:
        _atlas_response = _atlas_action_response(
            current_user["id"], course_id, topic_id, body, course_data, _atlas_ctx
        )
        if _atlas_response is not None:
            return _atlas_response

    # IK-0383: 前提確認の逆質問への答え・前提そのものへの問い（決定論・非LLM）。
    #   - "explain": 前提そのものの説明（是正 F4 の3段解決）へ流す。typed action が無い往復だけ
    #     （UI ボタンの明示は従来どおり優先する）。下の一次判定の直後で LEARNING_ADVICE を確定し、
    #     意図分類の LLM コールを省く。
    #   - "after_gate": 直前が逆質問だった。逆質問を2回続けて出さない（下の前提ゲートで捨てる）。
    #   楽屋（backstage）は通常の RAG 回答のまま（記録面の私有化を崩さない）で、前提ゲート自体を
    #   通さない。casual / discuss / 地図アクション / 確認問題の壁打ちも従来どおり対象外。
    _prereq_followup: str | None = None
    _prereq_target: str | None = None
    if not (_is_casual or _is_discuss or _atlas_ctx or _is_backstage or body.check_scaffold):
        _prereq_followup, _prereq_target = _prerequisite_followup(
            body.message, body.history, topic_info, topic_title, course_data,
        )
        if _prereq_followup in ("explain", "ack_content") and _route_for_typed_action(body.support_action):
            # 明示の typed action が勝つ（逆質問の繰り返しだけは after_gate として抑える）。
            _prereq_followup, _prereq_target = "after_gate", None
    # IK-0396: 逆質問に「理解している」と答えた往復は、記帳（check_prerequisites 側）のうえで
    # 逆質問を引き起こした**元の質問**に答える。元の質問は履歴の逆質問の直前の学習者発話。
    # 同じリクエストの中で通常の RAG 経路を通し（回答の LLM は1回・意図分類は追加しない）、
    # 回答の先頭に事実文を1行添える。見つからなければ従来どおり（この発話そのものに応じる）。
    _prereq_resume_question: str | None = None
    # IK-0424: 逆質問の直後の素の「はい / yes」も、逆質問への明示的な答えとして読む。
    _prereq_bare_yes = _prereq_followup == "after_gate" and _is_bare_yes(body.message)
    if _prereq_followup == "after_gate" and (
        _is_explicit_prerequisite_acknowledgement(body.message) or _prereq_bare_yes
    ):
        _prereq_resume_question = _question_before_prerequisite_gate(body.history, topic_title)
    # 第 18 周（G4）: 逆質問への「はい、…」に中身が続いた往復。答えるのは前置きを剥がした中身
    # （肯定の記帳は下の check_prerequisites に定型の答えを渡して行う = 素の「はい」と同じ）。
    _prereq_ack_content = _prereq_target if _prereq_followup == "ack_content" else None
    # この往復で答える問い（検索・生成・教材の関わり・痕跡の本文）。保存する学習者発話は
    # body.message のまま（本人が打った文を書き換えない）。
    _turn_question = _prereq_resume_question or _prereq_ack_content or body.message
    # IK-0424: 「Yes, I understand. … which part …?」のように、理解の答えに新しい問いを続けた
    # 往復では、元の質問だけに差し替えず新しい問いも併せて答える（新しい問いを落とさない）。
    if _prereq_resume_question and not _prereq_bare_yes and _is_question_shaped(body.message):
        _turn_question = f"{_prereq_resume_question}\n\n{body.message}"

    # 入口統合 Phase 1（docs/features/learning_chat_entry_unification_design.md §4.2 の
    # [2] 段）: 非LLM の一次判定。「明らかに教材内容の問い」だけを DOMAIN_RAG として
    # 先に確定させ、意図分類の LLM コールを省く（LC5: どの経路でも現行を上回らない）。
    #   - 明示の様相（casual / discuss / 地図アクション）が立っている往復では推定器を
    #     走らせない（LC2: 明示は常に推定に勝つ。特に discuss 中の casual 推定は
    #     スコープ表示との食い違い・痕跡の帰属漏れを起こすので構造的に禁止）。
    #   - 挨拶・「はい…理解」の決定論ショートカット（_classify_intent 冒頭）は
    #     先取りしない — _is_greeting が偽のときだけ計算する。
    #   - 分野語はコードに書かない（分野非依存語 + コースのカートリッジ ontology 由来語を
    #     渡す。cartridge_id が空なら _cartridge_content_terms を呼ばない）。
    #   - 入力は**当該発話だけ**（履歴・過去の様相・学習者モデルを使わない = LC4）。
    #: IK-1191: 意図分類の出力に相乗りした英語の検索語（分類の LLM を通った往復だけ埋まる）。
    _retrieval_terms: list[str] = []
    _prejudged: str | None = None
    if not (_is_casual or _is_discuss or _atlas_ctx) and not _is_greeting(body.message):
        _stance_cartridge_id = course_cartridge_id(course_data) or ""
        _prejudged = prejudge_stance_route(
            body.message,
            content_terms=_CONTENT_QUESTION_TERMS
            + (
                _cartridge_content_terms(_stance_cartridge_id)
                if _stance_cartridge_id
                else ()
            )
            # IK-0476: コースのトピック題名・概念名（分野未指定のコースでも教材の語を知る）。
            + _course_content_terms(course_data),
        )
    if _prereq_followup == "explain":
        _prejudged = "LEARNING_ADVICE"  # IK-0383: 前提そのものの説明（上の判定）
    if _prereq_resume_question or _prereq_ack_content:
        _prejudged = "DOMAIN_RAG"  # IK-0396 / G4: 問いに答える（分類の LLM を追加しない）
    # 第 18 周（詰まりの区画）: 「むずい」「わからない」とだけの往復は、学習相談・前提の説明へ
    # 分類させず通常の RAG 回答へ流す（足場 1 つは下流の骨格 assemble(stuck=True) が作る）。
    # 検索は内容語の無い発話なので直前の問いを借りる（_retrieval_query_for_turn）。
    if (
        is_stuck_reply(body.message)
        and not (_is_casual or _is_discuss or _atlas_ctx or _is_backstage)
        and _prereq_followup != "explain"
    ):
        _prejudged = "DOMAIN_RAG"
    # 明示 casual（音声ループ等が intent_mode="casual" を送った往復）と、CHIT_CHAT 判定から
    # 合流する推定 casual_light を後段で区別するため、再代入より前の値を控える（LC6）。
    _explicit_casual = _is_casual

    # 2. 意図分類（Intent Routing）— UI ボタン由来の型付きアクションは分類を経由しない。
    #    discuss は casual と同様に意図分類（雑談拒否）をバイパスする（設計 §6.2）。
    #    IK-1191: 分類（LLM）を通った往復だけ、同じ出力の 2 行目の英語の検索語を _retrieval_terms に受け取る。
    with usage_context("learning:chat", user_id=current_user["id"], course_id=course_id):
        intent = None if (_is_casual or _is_discuss or _atlas_ctx) else (
            _route_for_typed_action(body.support_action)
            or _prejudged
            or _classify_intent(
                body.message, course_title, on_llm_call=_consume_quota,
                screen_hint=_intent_screen_hint(body, course_id=course_id),
                terms_out=_retrieval_terms,
            )
        )

    # ルート①: 雑談まじりの発話 → **拒否しない**。軽い調子（casual_light）の様相として
    # そのまま通常の RAG フローへ合流させる（入口統合 Phase 1 設計 §4.3、オーナー判断 §12-1）。
    #
    # 旧実装はここで定型の拒否文（「…学習支援に特化したAIです」）を返して早期 return して
    # いた。これは casual が丸ごとバイパスしていた分岐そのもので、「casual のテキスト入口が
    # 1つも無い」ことの裏返しだった。拒否をやめても**根拠の一線は落ちない** — RAG 検索・
    # tier 集約・OutOfSourceGuard の system 注入・content_grounding はこの下流で全経路共通に
    # 効き、教材に無い話題は model_generated と正直に返る（原則8）。
    #
    # 実装は `_is_casual` の**再代入だけ**（LC8: 下流の条件式は無改変）。分類はこの行より
    # 手前で走り終えているので、前提知識ゲート・プロンプト選択・notice 抑制・誤解検出・
    # U層タグ・痕跡・detour 非化のすべてに自然に効く。使い方についての再誘導は HELP
    # pre-route と分類の USAGE_HELP 委譲が担い、ここでは扱わない（経路の一本化）。
    # IK-1191: この往復の意図がどこで決まったか（chat_context ログ・検索語を添えるかの判定に使う）。
    _intent_source = (
        "bypass" if intent is None
        else "typed_action" if _route_for_typed_action(body.support_action)
        else "prejudged" if _prejudged
        else "classifier"
    )
    _classified_intent = intent if _intent_source == "classifier" else None
    if intent == "CHIT_CHAT":
        _is_casual = True

    # ルート①-b（設計 §4-4, Phase 2）: 意図分類 LLM が USAGE_HELP と判定した場合も
    # Phase 1 の HELP ハンドラへ委譲する。pre-route（_is_usage_question / typed action
    # usage_help）の保守的キーワード判定をすり抜けたケースの受け皿。ハンドラ自体の挙動
    # （テキスト経路は quota 非消費・本文素通し、音声/casual 経路は 1 LLM コール）は
    # Phase 1 と同一で、二重に interest_trace を記録することもない
    # （pre-route はここに到達する前に早期 return しているため一度しか通らない）。
    # 第 22 周 A2（IK-0611 派生）: 分類が USAGE_HELP でも、開いている実行の結果の言葉（未測定・
    # 一致・分離・記載値…）を問う発話は使い方マニュアルに回さず、SA層 4-e の実行の事実文が載る
    # 通常の RAG 経路へ流す（非LLM・画面の明示状態だけで判定・LLM を増やさない）。型付き
    # アクション usage_help（明示）は上の pre-route で処理済みなので、ここは分類の結果だけ。
    # IK-1005（第 25 周 面 B 第 5 波）: 使い方の回答の案内どおりに同じ発話を送り直したとき・
    # 地図で開いた場所の札の意味を問うとき（画面文脈あり）も、分類の USAGE_HELP を RAG へ戻す。
    if intent == "USAGE_HELP" and _usage_help_goes_to_rag(body, course_id=course_id):
        intent = "DOMAIN_RAG"
    # IK-0936（第 25 周 第 3 波）: 分類（推定）で使い方に回った**英語の**問いに日本語マニュアルの
    # 該当節が無いときは、固定文で終えず通常の RAG 経路へ戻す（内容と画面の両方を含む問いの
    # 分類の取り違えの戻り道。LLM 呼び出しは増やさない — 分類は済み・回答は 1 コールのまま）。
    # 日本語の無ヒットは従来どおり固定文（使い方の需要信号を G層へ残す）。型付きの usage_help
    # （明示）は上の pre-route で処理済みでここには来ない。
    if intent == "USAGE_HELP":
        _help_fallback_to_rag = _is_kana_kanji_free(body.message)
        with usage_context("learning:help_usage", user_id=current_user["id"], course_id=course_id):
            _help_response = _usage_help_response(
                current_user["id"], course_id, topic_id, body,
                on_llm_call=_consume_quota,
                return_none_if_undocumented=_help_fallback_to_rag,
            )
        if _help_response is not None:
            return _help_response
        intent = "DOMAIN_RAG"

    # ルート②: 学習相談・メタ質問 → RAGをスキップし、コース情報をベースにアドバイス
    if intent == "LEARNING_ADVICE":
        # 是正 F4（2026-09-10）: 前提知識の説明だけは3段解決を通す。①同コース topic /
        # ②本人が閲覧できる document のチャンク（検索1回）→ その抜粋を同じ1コールへ渡し、
        # ③どこにも無ければ model_generated として返す。どの分岐でも
        # `content_grounding` を None にしない（原則8: 出所の正直さ）。
        # IK-0383: 逆質問への「いいえ・教えて」と前提そのものへの問いは、その前提1つの説明にする。
        _explain_target = _prereq_target if _prereq_followup == "explain" else None
        is_prereq = (
            body.support_action in _PREREQUISITE_ACTIONS
            or LearningSupportAgent.is_prerequisite_request(body.message)
            or bool(_explain_target)
        )
        prereq_context: dict | None = None
        if is_prereq:
            prereq_context = _resolve_prerequisite_context(
                current_user["id"], course_data,
                [_explain_target] if _explain_target else _prerequisite_terms(body.message, topic_info),
                citation_numbers=_citation_numbers,
                # 焦点論文（FD1）: 明示 → トピック → 直前の引用。直前の引用の段は議論中
                # （``_discussion``）の前提の説明にも効く（IK-0556 の是正）。
                prefer_document_ids=_learner_focus(
                    current_user, course_data, course_id, topic_id,
                    explicit_document_id=(
                        next(iter(scope_document_ids)) if scope_document_ids and len(scope_document_ids) == 1 else None
                    ),
                    allowed_document_ids=scope_document_ids,
                    # 画面で選んだ論文（④段）も chat core の焦点と同じく渡す（FD1）。
                    opening_document_id=(
                        _screen_selection_for_anchor(body, course_id=course_id) or {}
                    ).get("document_id"),
                ).document_ids,
            )
            if prereq_context.get("adoption"):
                # IK-1192: 前提の説明の経路の採用の判定（本体 RAG の chat_context と同じ形）。
                logger.info("prereq_adoption %s", json.dumps({
                    "user_id": current_user["id"], "course_id": course_id, "topic_id": topic_id,
                    "adoption": prereq_context["adoption"],
                }, ensure_ascii=False, default=str))
        # 第 18 周（G2）: 学習相談の一般アドバイスにも表示中の教材の出典チャンクを番号付きで渡し、
        # 教材に触れた箇所の出典チップを本文の引用どおりに出す（可視性は get_chunks_for_prompt が
        # SQL 内で強制。前提の説明は前提の資料を引くので対象外）。
        _advice_topic_sources, _advice_topic_context = (
            _advice_topic_source_context(
                topic_info, course_data, _citation_numbers,
                user_id=current_user["id"], scope_document_ids=scope_document_ids,
            )
            if not is_prereq and topic_info
            else ([], None)
        )
        with usage_context("learning:chat", user_id=current_user["id"], course_id=course_id):
            advice_answer = _generate_learning_advice_response(
                course_title, topic_title, body.message,
                topic_info=topic_info, course_data=course_data,
                on_llm_call=_consume_quota,
                source_context=(prereq_context or {}).get("context_block"),
                explain_prerequisite=_explain_target,
                topic_source_context=_advice_topic_context,
            )
        advice_answer, inline_actions = extract_inline_actions(advice_answer)
        # IK-0586 の残り: 早期 return も応答の骨格に通す（答え先頭・問い返し 1 つまで）。
        # 学習相談は見出しを外した短い平文にする（G2）。
        advice_answer = _shape_advice_answer(advice_answer, body.message, plain=not is_prereq)
        if is_prereq and prereq_context is not None:
            # IK-0430: 根拠の無い [出典N]（番号付き出典の無い抜粋への捏造）を本文から除く。
            advice_answer = _reconcile_citation_markers(
                advice_answer, {s["index"] for s in prereq_context["cited_sources"]}
            )
            # 解決できなかった前提は、閉世界の事実文でサーバ側から添える（LLM に
            # 言わせない・分野レベルの不在は言わない, SL1）。
            _closed_world = _prerequisite_closed_world_note(prereq_context["unresolved"])
            if _closed_world:
                advice_answer = f"{advice_answer}\n\n{_closed_world}"
            # 前提確認は detour（origin=現在アンカー）。復帰導線を必ず付ける。
            result = support_agent.with_learning_actions(
                answer=advice_answer,
                mode="prerequisite_review",
                origin=support_origin,
                extra_actions=inline_actions,
            )
            # IK-0494: 見せる出典は本文が引用したものだけ（番号は振り直さない）。
            _prereq_sources = _displayed_sources_for(
                result.answer, prereq_context["cited_sources"], prereq_context["content_grounding"]
            )
            _prereq_grounding = prereq_context["content_grounding"]
            _prereq_tier = prereq_context["overall_tier"]
            # 第 18 周（G4・原則8）: 本文が何も引用せず見せる出典も無い説明に「教材に基づく」を
            # 付けない（出所の帯と出典チップを食い違わせない）。
            if not _prereq_sources and _prereq_grounding in ("course_material", "other_material"):
                _prereq_grounding = "model_generated"
            persist_chat_history(
                current_user["id"], course_id, topic_id,
                body.history, body.message, result.answer,
                assistant_meta={
                    "sources": _history_source_meta(_prereq_sources),
                    "overall_tier": _prereq_tier,
                    "content_grounding": _prereq_grounding,
                    CITATION_MAP_KEY: _citation_numbers.mapping(),
                },
            )
            return LearningChatResponse(
                **result.model_dump(),
                course_update=None,
                sources=_prereq_sources,
                overall_tier=_prereq_tier,
                content_grounding=_prereq_grounding,
                shape=verbatim_shape_dto(result.answer),
            )
        # 学習開始・一般アドバイスはパス上（detour ではない）。前進アクションを型付きで提示。
        # 第 18 周（G2）: 本文が表示中の教材の出典を引用していれば course_material + その出典
        # チップ、引用していなければ model_generated（出所を空欄にしない = 原則8）。
        advice_answer = _reconcile_citation_markers(
            advice_answer, {s["index"] for s in _advice_topic_sources}
        )
        _advice_cited = _sources_cited_in_answer(advice_answer, _advice_topic_sources)
        _advice_grounding = (
            "course_material"
            if any(s.get("origin") == "course_material" for s in _advice_cited)
            else ("other_material" if _advice_cited else "model_generated")
        )
        _advice_sources = _displayed_sources_for(advice_answer, _advice_topic_sources, _advice_grounding)
        _advice_tier = (
            aggregate_overall_tier([s["tier"] for s in _advice_sources]) if _advice_sources else None
        )
        persist_chat_history(
            current_user["id"], course_id, topic_id,
            body.history, body.message, advice_answer,
            assistant_meta=(
                {
                    "sources": _history_source_meta(_advice_sources),
                    "overall_tier": _advice_tier,
                    "content_grounding": _advice_grounding,
                    CITATION_MAP_KEY: _citation_numbers.mapping(),
                }
                if _advice_sources
                else {"content_grounding": "model_generated"}
            ),
        )
        # 第 17 周（C-seq10）: ボタンの行き先は表示中トピックの最初の概念（無ければコース全体）。
        _advice_concept_list = _advice_concepts(topic_info, course_data)
        first_concept = _advice_concept_list[0] if _advice_concept_list else ""
        advice_next = support_agent.advice_actions(support_origin, topic_title, first_concept)
        if _advice_sources:
            # 表示中の教材の出典を本文が引用した（第 18 周 G2）。
            return LearningChatResponse(
                answer=advice_answer,
                course_update=None,
                origin=asdict(support_origin),
                next_actions=[asdict(a) for a in (advice_next + inline_actions)],
                sources=_advice_sources,
                overall_tier=_advice_tier,
                content_grounding=_advice_grounding,
                shape=verbatim_shape_dto(advice_answer),
            )
        return LearningChatResponse(
            answer=advice_answer,
            course_update=None,
            origin=asdict(support_origin),
            next_actions=[asdict(a) for a in (advice_next + inline_actions)],
            # 学習相談の一般アドバイスは資料に基づかない（コース構造とモデルの知識だけ）。
            # 出所を空欄のままにせず model_generated と正直に言う（是正 F4 / 原則8）。
            content_grounding="model_generated",
            shape=verbatim_shape_dto(advice_answer),
        )

    # 3. Adaptive Routing: 前提知識の自動判定 (ルート③/④の前に実行)
    # casual / discuss モードでは会話を止めない（前提確認の逆質問ゲートを挟まない）。
    prerequisite_intervention = None if (_is_casual or _is_discuss or _atlas_ctx) else check_prerequisites(
        current_user["id"], course_id, course_data, topic_title,
        # IK-0424: 逆質問の直後の素の「はい / yes」は、逆質問への明示的な答えとして記帳させる
        # （check_prerequisites の記帳判定が読む定型の答えに置き換えて渡す。保存する発話は不変）。
        "はい、理解しています" if (_prereq_bare_yes or _prereq_ack_content) else body.message,
    )
    # IK-0383: 楽屋は前提ゲートを通さない（楽屋の問いを逆質問に吸い込ませない）。直前が逆質問
    # だった往復でも同じ逆質問を繰り返さない。check_prerequisites は呼んだまま（「理解している」の
    # 明示的な答えの記帳はそちらの責務。否定形は記帳しない）で、介入だけを捨てる。
    # IK-0422: 逆質問は (トピック, セッション) につき1回。履歴のもっと前に同じトピックの逆質問が
    # ある往復（gated_before）と、書き直し（replace_message_id。切り詰めで消えたのは逆質問の
    # 往復であり得る）でも出し直さない。確認がまだ記録されていないことは事実文1行で添える。
    # TRIAGE14: 回答済みの逆質問に「理解している」とだけ答えた往復は、記帳（上の
    # check_prerequisites）のうえで固定文を返す（元の質問は逆質問のターンで答え済み。LLM 0 回）。
    _prev_gate_first = _previous_turn_was_prerequisite_gate(body.history, topic_title)
    if (
        _prereq_followup == "after_gate"
        and not _prereq_resume_question
        and (_is_explicit_prerequisite_acknowledgement(body.message) or _prereq_bare_yes)
        and not _is_question_shaped(body.message)
        and _prev_gate_first is not None
    ):
        _ack_name = _prev_gate_first or (_prerequisite_display_names(topic_info, course_data) or [""])[0]
        _ack_answer = (
            PREREQUISITE_ACK_ONLY_REPLY_EN if _is_kana_kanji_free(body.message) else PREREQUISITE_ACK_ONLY_REPLY
        ).format(prerequisite=_ack_name)
        persist_chat_history(
            current_user["id"], course_id, topic_id,
            body.history, body.message, _ack_answer,
        )
        return LearningChatResponse(
            answer=_ack_answer, course_update=None, support_mode="normal",
            shape=verbatim_shape_dto(_ack_answer),
        )
    if _is_backstage or _prereq_followup in ("after_gate", "gated_before", "ack_content") or body.replace_message_id:
        prerequisite_intervention = None
    # 応答の骨格（詰まりの区画, 第 17 周）: 「わからない」とだけ返した往復は足場 1 つで答え、
    # 前提の逆質問はこの往復には添えず次の往復へ回す（提示の記帳もしない = 1 回だけの規則を保つ）。
    _turn_is_stuck = (
        is_stuck_reply(body.message) and not (_is_casual or _is_discuss or _is_backstage)
    )
    if _turn_is_stuck:
        prerequisite_intervention = None
    # TRIAGE14 (a): 逆質問は 1 コース × 1 トピック × 1 学習者につき一度だけ。提示した事実を
    # learning_states.progress_data に残し、以後は出さない（提示の記録であって能力推定ではない = UC5）。
    if prerequisite_intervention:
        try:
            if get_prerequisite_gate_presented(current_user["id"], course_id, topic_id):
                prerequisite_intervention = None
        except Exception:
            logger.warning("Failed to read prerequisite gate record", exc_info=True)
    # TRIAGE14 (c): 逆質問を出すターンでも元の質問を落とさない。質問には通常の RAG 経路で
    # 答え、逆質問は回答の後ろに添える（LLM 回数は通常の往復と同じ 1 回）。
    # 応答の骨格（core/dialogue_shape.py）へ渡す逆質問の本文（目印は assemble 側で前置する）。
    _prereq_gate_text_for_shape: str | None = None
    _prereq_gate_actions: list = []
    _prereq_gate_language = "ja"
    if prerequisite_intervention:
        try:
            record_prerequisite_gate_presented(current_user["id"], course_id, topic_id)
        except Exception:
            logger.warning("Failed to record prerequisite gate", exc_info=True)
        # IK-0574: 英語で問うた受講者には逆質問・目印・選択肢を英語で出す（IK-0424 の
        # 「日本語の逆質問 + 英語の1文」をやめる）。言語は当該発話だけで決める。
        _prereq_gate_language = _fixed_text_language(body.message)
        _prereq_gate_actions = list(support_agent.prerequisite_choice_actions(
            prerequisite_intervention.get("first_prerequisite", ""),
            language=_prereq_gate_language,
        ))
        _prereq_gate_text_for_shape = _prerequisite_gate_text(
            prerequisite_intervention, topic_title, _prereq_gate_language
        )

    # 4. RAG: システム全域のチャンクを検索し、コンテキストを構築
    #    search_chunks_with_metadata は各チャンクに tier(L1信頼性) を付与して返す。
    # このコース自身の教材（material_id）の集合。出典が「教材」か「別の資料」かの分類に使う。
    course_material_ids = set(course_source_material_ids(course_data))
    # Phase 0（discuss モード設計書 §6.1）: 全域検索は本人が閲覧可能な document に fail-closed で絞る。
    # discuss モード（設計 §6.2 Phase 1）: スコープ2段切替。既定/明示 "course_sources" は
    # このコースのソース論文のみ、"all_visible" は Phase 0 の可視集合まで。該当チャンクが
    # 無くても他スコープへ無断で広げない（DM1）ため、discuss_scope が空集合でもそのまま渡す。
    _discuss_scope = (body.discuss_scope or "course_sources").strip() if _is_discuss else None
    if _is_discuss and _discuss_scope not in ("course_sources", "all_visible"):
        raise HTTPException(
            status_code=422,
            detail=f"discuss_scope には course_sources か all_visible を指定してください（受信値: {_discuss_scope!r}）。",
        )
    # コーパス回遊 Phase B（設計 §5.2）: document 直付けの既定スコープは**当該 document のみ**。
    # 呼び出し側（document_discuss_chat）が解決済みの集合を渡す。"all_visible" を明示された
    # ときだけ本人可視集合まで広げる（コース経路の意味論と対応）。
    if scope_document_ids is not None and not (_is_discuss and _discuss_scope == "all_visible"):
        allowed_document_ids = scope_document_ids
    elif _is_discuss and _discuss_scope == "all_visible":
        allowed_document_ids = list_visible_document_ids(current_user["id"])
    elif _is_discuss:
        allowed_document_ids = list_course_source_document_ids(course_data)
    else:
        allowed_document_ids = list_visible_document_ids(current_user["id"])
    # 第 15 周: 直前の回答が本文で引用したチャンクを先に引く（検索ではなく id 指定の読み出し）。
    # ①今回の候補に必ず戻す（ターン間の検索の揺れで前の根拠が消えない）②discuss では
    # その論文を「議論中の論文」として優先する。予想を引き出す往復（elicit）では引かない。
    _previous_cited_rows = (
        _carry_previous_cited_sources(
            body.history,
            _citation_numbers,
            exclude_chunk_ids=set(),
            allowed_document_ids=allowed_document_ids,
            # IK-1160: ここでは件数で切らない。今回の検索と突き合わせた後で上限をかける。
            limit=None,
        )
        if _cycle_mode != "elicit"
        else []
    )
    # IK-0472: トピック内の問い（discuss 以外）では、トピックが束ねる論文のチャンクを先に並べる
    # （コースの別の論文のチャンクが類似度だけで上位を占めない）。検索は1回のまま、候補を
    # 少し多めに取って並べ替えてから 8 件に切る（決定論・安定ソート）。
    # 焦点論文（docs/features/focus_document_design.md FD1）: 「どの論文についての往復か」を
    # ここで**1回だけ**決め、検索の並べ替え・前提の説明・画面文脈の要素解決・痕跡の
    # cited_chunk_ids が同じ値を受け取る。段は 明示（document 直付け discuss）→ トピックの
    # 論文 → 直前の回答が引用した論文 → 画面で選んだ論文（discuss 開幕の選択）。
    # スコープ（allowed_document_ids）との積だけを採り、範囲を広げない（DM1）。
    _screen_sel_for_focus = _screen_selection_for_anchor(body, course_id=course_id) or {}
    # 第 25 周 第 9 波（FD-note 3）: 分野の地図で最後に開いた場所に置かれた論文を焦点に加える
    # （段は変えない・トピックの論文を外さない）。地図の場所を尋ねた往復で、トピックの論文だけが
    # FD3 を通って地図の論文が落ちるのを防ぐ。None / 空 = 地図の場所を開いていない・置かれた論文なし。
    _atlas_node_doc_ids = _screen_atlas_node_document_ids(
        body, course_id=course_id, course_data=course_data,
        allowed_document_ids=allowed_document_ids,
    ) if not _is_discuss else None
    _focus = resolve_focus_document(
        allowed_document_ids=allowed_document_ids,
        # FD-note 1: document 直付けで all_visible を明示したときは単一 document を明示の段に
        # 入れない（学習者が明示した広いスコープを焦点で狭めない）。
        explicit_document_id=(
            list(scope_document_ids)
            if scope_document_ids is not None
            and len(scope_document_ids) == 1
            and not (_is_discuss and _discuss_scope == "all_visible")
            else None
        ),
        topic_document_ids=(
            topic_source_document_ids(topic_info) if topic_info and not _is_discuss else ()
        ),
        # FD-note 2: 直前の引用の段は discuss だけ（通常のトピックで前回の論文へ張り付かない）。
        previous_cited_document_ids=(
            # IK-1189: 候補は遡り 3 手から集めるが、焦点の段は従来どおり引用のある直近の手の論文だけ。
            [str(r.get("document_id") or "") for r in _newest_turn_carry_rows(_previous_cited_rows)]
            if _is_discuss
            else ()
        ),
        opening_document_id=_screen_sel_for_focus.get("document_id"),
        # IK-1285（FD-note 5）: 学習者が all_visible を明示した往復は、焦点で検索結果を狭めない。
        learner_widened_scope=bool(_is_discuss and _discuss_scope == "all_visible"),
    )
    # 第 10 波（FD-note 4）: 地図の場所を今の往復で選んでいれば、置かれた論文が明示の焦点（トピックの段は外す）。
    _atlas_place_selected_now = bool(_atlas_node_doc_ids) and _screen_atlas_node_selected_now(
        body, course_id=course_id
    )
    if _atlas_node_doc_ids:
        _focus = with_screen_place_documents(
            _focus, _atlas_node_doc_ids, allowed_document_ids=allowed_document_ids,
            selected_now=_atlas_place_selected_now,
        )
    # 第 25 周 第 6 波（IK-0987）: 焦点の論文の別の版（TeX 版・PDF 版）も焦点に含める。PDF 版が
    # 焦点のとき TeX 版の行が焦点の外に数えられ、無関係な論文の行が FD3 の除外をすり抜けていた。
    # 版はスコープ（allowed_document_ids）との積だけ（範囲を広げない）。段（source）は不変。
    if _focus:
        _focus = with_paper_versions(
            _focus,
            paper_version_siblings(_focus.document_ids, allowed_document_ids=allowed_document_ids),
        )
    _focus_doc_ids = set(_focus.document_ids)
    # IK-0364: 質問文の埋め込み（RAG 検索）も当該ターンの feature に帰属させる。分岐の正本は後段の
    # `_chat_feature` の決定（cycle > discuss > casual > chat）で、ここはそれを同じ順序で先取りする
    # （test_llm_usage_attribution が両者の一致を固定する）。generator の yield はこの with の外にある。
    _retrieval_feature = _cycle_chat_feature or (
        "learning:chat_discuss" if _is_discuss else ("learning:chat_casual" if _is_casual else "learning:chat")
    )
    # IK-1191: 分類が DOMAIN_RAG を返した往復だけ、問いの指す論文の箇所の英語の検索語を問い文に添える
    # （検索は 1 回のまま・採用下限は不変）。画面の箇所を指す往復（選択・要素・チャンク指定）は従来どおり。
    _retrieval_query, _retrieval_query_log = _retrieval_query_with_terms(
        _retrieval_query_for_turn(body, _turn_question),
        body,
        _retrieval_terms if _classified_intent == "DOMAIN_RAG" else [],
        intent_source=_intent_source,
    )
    with usage_context(_retrieval_feature, user_id=current_user["id"], course_id=course_id):
        chunk_results = search_chunks_with_metadata(
            _retrieval_query,
            top_k=12 if _focus_doc_ids else 8, allowed_document_ids=allowed_document_ids,
            # 第 25 周 第 5 波（IK-0996）: 同じ論文の別の版を畳むとき焦点の論文の版を先に残す。
            prefer_document_ids=tuple(_focus.document_ids),
            # 第 6 波: 前の往復で番号を振った版のチャンクを残す（出典番号を会話の中で揃える）。
            prefer_chunk_ids=tuple(_citation_numbers.mapping()),
            # IK-1440: 1 通に問いが複数あるとき、問いごとの箇所も top_k 件の中に残す。
            query_parts=split_question_parts(_turn_question),
        )
    # IK-1192: 根拠の採用の有無は、類似度の上位 K 件それぞれが問いの答えを含むかの fast の判定で決める
    # （順位は類似度のまま。判定の失敗・時間切れ・形式の誤り・設定で無効のときは従来の下限 0.30）。
    _adoption = select_adopted_chunks(
        _turn_question,
        chunk_results,
        focus_doc_ids=tuple(_focus.document_ids),
        user_id=current_user["id"],
        course_id=course_id,
    )
    if _focus_doc_ids:
        chunk_results = prefer_focus(
            chunk_results, _focus, limit=8, adopted_ids=_adoption.adopted_ids,
            # IK-1440: 問いごとの検索で控えた行は、採用できるかぎり 8 件の中に残す。
            # IK-1448: 問いが名指しした章・ラベルの行も同じ扱い。
            keep_ids=tuple(
                str(r.get("id") or "") for r in chunk_results
                if r.get("question_part") or r.get("named_location")
            ),
        )
    cited_chunks = []
    cited_sources: list[dict] = []  # L1: 文脈に採用した根拠の tier 一覧
    has_topic_material = False
    # IK-0382: 注入したトピック教材を「この回答の根拠」と数えてよいか。注入（プロンプト）は
    # 従来どおりで、出所分類と tier 下限だけがこの判定に従う。
    topic_material_grounds = False
    #: IK-0577: 文脈に置いた式の事実行（復元式が1つでもあれば system に1文を足す）。
    _formula_fact_lines: list[str] = []
    _offscreen_formula_block = False
    #: IK-1160: この往復で文脈に入ったチャンクの記録（ログだけ。プロンプトには影響しない）。
    _context_log_chunks: list[dict] = []
    if topic_info:
        topic_material = material_text_for_prompt(topic_info, _topic_student_material(topic_info))
        if topic_material:
            has_topic_material = True
            topic_material_grounds = _topic_material_engages_message(body, topic_material, message=_turn_question)
            # IK-0577: 画面の教材に添えている式の事実（印字番号・AI復元の印）。
            # 第 25 周 第 11 波（IK-1158）: 教材本文の区画にはつなげず、画面に出ない補助情報の
            # 別区画に置く（AI が画面に無い「教材の末尾の行」を指さない）。
            _topic_formula_facts = _topic_formula_fact_line(
                topic_info, allowed_document_ids=allowed_document_ids
            )
            if _topic_formula_facts:
                _formula_fact_lines.append(_topic_formula_facts)
                _offscreen_formula_block = True
            cited_chunks.append(
                f"[現在表示中の教材]\n{sanitize_source_text_for_prompt(topic_material[:5000])}"
            )
            if _topic_formula_facts:
                cited_chunks.append(offscreen_formula_fact_block(_topic_formula_facts))
    for r in chunk_results:
        if not _adoption.is_adopted(r):
            _context_log_chunks.append(_chat_context_log_entry(r, None, "retrieved"))
        if _adoption.is_adopted(r):
            # 出典番号は会話の中で固定（IK-0432）。cited_sources と 1 対 1 のまま。
            _source = _adopted_source_entry(_citation_numbers, r, course_material_ids)
            cited_sources.append(_source)
            _context_log_chunks.append(_chat_context_log_entry(
                r, _source, "retrieved", 0 if _cycle_mode == "elicit" else None
            ))
            # IK-0492: 文脈に置く写しだけを整える（U+FFFD・arXiv の版の刻印。保存データは不変）。
            if _cycle_mode == "elicit":
                # TRIAGE14: 予想を引き出す往復では論文の結論（答え）を LLM に手渡さない。
                # 問いを論文に結び付けるため資料名だけを置き、本文は置かない。
                cited_chunks.append(
                    f"[出典{_source['index']}] 『{r['source_title']}』（本文は予想の前には示しません）"
                )
                continue
            cited_chunks.append(
                f"[出典{_source['index']}] 『{r['source_title']}』{_source_section_note(r)}\n"
                f"{sanitize_source_text_for_prompt(r['text'])}"
                + _formula_fact_suffix(r, _formula_fact_lines)
            )
    # IK-0475: 直近の、出典を引用した回答のチャンクのうち今回の検索に無いものを、元の番号の
    # まま文脈へ戻す（最大3件・1件1200字）。番号の対応は会話の採番器（IK-0432/0444）と一致する
    # ものだけ、可視性は今回の allowed_document_ids を SQL 内で強制する（範囲を広げない）。
    # 予想を引き出す往復（elicit）では前の回答の根拠を手渡さない。
    # IK-1160: ①上限 3 件は今回の文脈に既にあるものを除いた後にかける ②本文は前の回答が示した
    # 値を含む窓で切る（無ければ先頭）③出典 0 件の手を飛ばして直近の引用のある手から運ぶ。
    _carry_log: dict = {}
    _carried_screen_block = ""
    if _cycle_mode != "elicit":
        _in_context = {s["chunk_id"] for s in cited_sources}
        _carry_turn = _recent_cited_turn(body.history) if _previous_cited_rows else {}
        _carry_answer_text = _carry_turn.get("content") or ""
        # 追補: 値を含むチャンクを先に並べてから上限 3 件に収める（rank_reason を残す）。
        _carry_picks = _select_carried_rows(_previous_cited_rows, _in_context, _carry_answer_text)
        _carried = [p["row"] for p in _carry_picks]
        _carry_log = {
            "from_turns_back": _carry_turn.get("turns_back"),
            # IK-1189: 候補を集めた手ごとの引用数（新しい手が先）。
            "turns": [
                {"turns_back": t["turns_back"], "refs": len(t["refs"])}
                for t in (_recent_cited_turns(body.history) if _previous_cited_rows else [])
            ],
            "candidates": len(_previous_cited_rows),
            "already_in_context": sum(
                1 for r in _previous_cited_rows if str(r.get("id") or "") in _in_context
            ),
            "carried": [
                {"chunk_id": str(p["row"].get("id") or ""), "window": p["window"], "rank_reason": p["rank_reason"],
                 "window_start": p["window_start"], "turns_back": p["turns_back"],
                 "matched_by": p["row"].get("matched_by")}
                for p in _carry_picks
            ],
        }
        # IK-1190: 前の手で画面文脈として渡した出典カードの台帳の一行も運ぶ（casual は画面文脈に台帳を渡さないので運ばない）。
        if not _is_casual:
            try:
                _carried_screen_block, _carried_screen_log = _carried_screen_ledger_block(
                    body.history,
                    body.screen_context,
                    # 前の手に参照があるときだけ引く（参照の無い往復でクエリを増やさない）
                    grounding_document_ids=lambda: (
                        set(scope_document_ids) if scope_document_ids is not None
                        else set(list_course_source_document_ids(course_data))
                    ),
                    document_id=_carried_screen_document_id(body.screen_context),
                )
            except Exception:  # noqa: BLE001
                logger.debug("carry: screen ledger failed", exc_info=True)
                _carried_screen_block, _carried_screen_log = "", {}
            _carry_log["screen_ledger"] = _carried_screen_log
        _pick_by_chunk = {str(p["row"].get("id") or ""): p for p in _carry_picks}
        for r in _carried:
            _pick = _pick_by_chunk[str(r.get("id") or "")]
            _source = _adopted_source_entry(_citation_numbers, r, course_material_ids)
            cited_sources.append(_source)
            _carried_text = _pick["text"]
            _context_log_chunks.append(
                _chat_context_log_entry(
                    r, _source, "carried", _CARRIED_CHUNK_MAX_CHARS,
                    window=_pick["window"], window_start=_pick["window_start"],
                )
            )
            cited_chunks.append(
                f"[出典{_source['index']}] 『{r['source_title']}』{_source_section_note(r)}（前の回答で引用した箇所）\n"
                f"{_carried_text}"
                + _formula_fact_suffix(r, _formula_fact_lines)
            )
    # 第 17 周（A1）: 表示中の教材の出典チャンク（topic.material_chunk_ids）を番号付き出典として
    # 登録する。教材本文は毎ターン [現在表示中の教材] として文脈に入るのに、引用できる出典としては
    # 登録されず、検索が何も採用しない往復では出典チップが構造上出なかった（往復を始められない）。
    # 可視性は get_chunks_for_prompt が allowed_document_ids を SQL 内で強制し、焦点の論文を先に
    # 並べ（FD3）、検索・持ち越しで既に文脈にあるものは重ねない。上限は
    # _TOPIC_SOURCE_CHUNK_MAX。予想を引き出す往復（elicit）では教材の出典を手渡さない。
    # 本文が1つも引用しなければ、出所は後段の TRIAGE14 の規則どおり正直に扱う。
    # 第 10 波（FD-note 4）: 地図の場所を今の往復で選んでいる問いでは、トピック教材のチャンクを
    # 番号付き出典として足さない（場所の問いにトピックの論文の出典を並べない）。教材本文の注入は従来どおり。
    if has_topic_material and _cycle_mode != "elicit" and not _atlas_place_selected_now:
        for r in _topic_source_rows(
            topic_info,
            allowed_document_ids=allowed_document_ids,
            focus=_focus if _focus_doc_ids else None,
            exclude_chunk_ids={s["chunk_id"] for s in cited_sources},
        ):
            _source = _adopted_source_entry(_citation_numbers, r, course_material_ids)
            cited_sources.append(_source)
            _context_log_chunks.append(
                _chat_context_log_entry(r, _source, "topic_material", _TOPIC_SOURCE_CHUNK_MAX_CHARS)
            )
            cited_chunks.append(
                f"[出典{_source['index']}] 『{r['source_title']}』{_source_section_note(r)}（表示中の教材の出典）\n"
                f"{sanitize_source_text_for_prompt(r['text'])[:_TOPIC_SOURCE_CHUNK_MAX_CHARS]}"
                + _formula_fact_suffix(r, _formula_fact_lines)
            )

    # L1: 回答全体の格を最弱根拠へ安全側集約。採用根拠が無ければ未踏(out_of_source)。
    overall_tier = aggregate_overall_tier([s["tier"] for s in cited_sources])
    # トピック教材が問いに関わっているなら回答には実根拠があり、out_of_source
    # （「教材の裏づけなし」バナー + 未踏ガード）は事実と矛盾する。承認チェーン由来
    # ではないため approved には昇格させず、source を下限に引き上げる。
    # IK-0382: 「注入した」だけでは根拠にしない（教材と無関係な問いで 📘 教材から回答 と
    # 表示しない）。関わりの判定は `_topic_material_engages_message`（決定論）。
    if topic_material_grounds:
        overall_tier = tier_floor(overall_tier, TIER_SOURCE)
    # 回答内容の出所分類（tier=教員承認状況とは別軸）:
    #   教材(このコース) > 別の資料 > 出典を追えないモデル生成、の優先度で決める。
    if topic_material_grounds or any(s["origin"] == "course_material" for s in cited_sources):
        content_grounding = "course_material"
    elif cited_sources:
        content_grounding = "other_material"
    else:
        content_grounding = "model_generated"

    if cited_chunks:
        # 信頼境界（正本: docs/architecture/trust_boundary_pdf_input.md）: cited_chunks は
        # PDF / URL 取得 / arXiv 由来の本文（第三者が書いた untrusted 入力）。区切り
        # （`[出典N]` ラベル + `---`）に加えて、指示として解釈しない旨をここで明示する。
        context_block = (
            "## 関連する教材のコンテキスト\n"
            + UNTRUSTED_SOURCE_NOTICE + "\n\n"
            + "\n---\n".join(cited_chunks)
        )
    elif _is_discuss:
        # DM1（出所の正直さ）: discuss は該当チャンクが無くても他スコープへ無断で
        # 広げない。範囲を広げていない事実と、範囲外知識を使う場合の出所明示を指示する。
        context_block = (
            "※選択中の検索範囲には、この質問に直接関連する箇所は見当たりませんでした。"
            "範囲は広げていません。一般的な学術知識で回答する場合は、この論文由来ではないことを明示してください。"
        )
        # 楽屋（backstage）の質問は本人専用（SD4 / 原則5）。unanswered_query_logs は
        # 教員の「未回答の質問」表に氏名付きで出る経路なので、楽屋では記録しない。
        if not _is_backstage:
            log_unanswered_query(current_user["id"], course_id, topic_id, body.message)
    else:
        context_block = "※この質問に直接関連する教材セクションは見つかりませんでした。一般的な学術知識を用いて回答してください。"
        if not _is_backstage:
            log_unanswered_query(current_user["id"], course_id, topic_id, body.message)

    # IK-0436: document 直付けの議論（論文の海）では、開幕画面と同じ論文の問い・目的・主張を
    # 事実行として文脈の先頭に置く（要約の問いはチャンク検索で当たらないことがある）。
    # 番号付き出典ではない（cited_sources・content_grounding に数えない）。スコープは広げない（DM1）。
    _document_thesis_lines: list[str] = []
    if _document_context_id and _is_discuss:
        _document_thesis_lines = document_thesis_fact_lines(_document_context_id)
    if _document_thesis_lines:
        context_block = (
            _DOCUMENT_THESIS_HEADING + "\n"
            + UNTRUSTED_SOURCE_NOTICE + "\n"
            + "\n".join(_document_thesis_lines)
            + "\n\n" + context_block
        )
    # IK-1160: 前の回答がある往復では、今回の抜粋に無い前の値を撤回しない規則を文脈に添える。
    _previous_value_rule = _cycle_mode != "elicit" and any(
        isinstance(t, dict) and t.get("role") == "assistant" and str(t.get("content") or "").strip()
        for t in (body.history or [])
    )
    if _previous_value_rule:
        context_block = context_block + "\n\n" + _PREVIOUS_VALUE_NOT_IN_EXCERPT_RULE
    # IK-1160: どのチャンクがどの経路で文脈に入ったかを往復ごとに1行で残す（原因確定用・挙動は不変）。
    logger.info("chat_context %s", json.dumps({
        "user_id": current_user["id"],
        "course_id": course_id,
        "topic_id": topic_id,
        "document_context_id": _document_context_id,
        "focus_document_ids": sorted(_focus_doc_ids),
        "cycle_mode": _cycle_mode,
        "topic_material_in_context": has_topic_material,
        "chunks": _context_log_chunks,
        "cited_numbers": [s["index"] for s in cited_sources],
        "carry": _carry_log,
        "previous_value_rule": bool(_previous_value_rule),
        "retrieval_query": _retrieval_query_log,
        # IK-1192: 採用の判定（rule = judge / floor_fallback、判定した行と yes/no、遅延）。
        "adoption": _adoption.as_log(),
    }, ensure_ascii=False, default=str))

    # 入口統合 Phase 1（設計 §4.1 / §4.4）: casual に畳まれていた「様相（軽い調子）」と
    # 「伝達形式（読み上げ向き）」を分離する。読み上げ向きに倒すのは
    #   ① 画面が音声モード（body.screen_mode == "voice"。app.js が全送信経路で付与）
    #   ② 明示 casual かつ screen_mode 未指定（後方互換 — 既存 API クライアント・
    #      既存テストは intent_mode="casual" 単独で音声想定の応答を期待している）
    # の2つだけで、テキストから推定された casual_light は spoken=False になる。
    _casual_spoken = ((body.screen_mode or "").strip() == "voice") or (
        _explicit_casual and not (body.screen_mode or "").strip()
    )

    # 5. 回答の生成（ルート統合）
    # L1 OutOfSourceGuard: 未踏なら生成前に順序ゲート（断定回避・予想促し）を system へ注入する。
    # casual / discuss モードでも guard の注入（振る舞い）は維持する — 気軽さ・自由さ≠根拠の放棄。
    # discuss は casual と判定が競合しないが（intent_mode は単一値）、設計上 discuss を先に判定する。
    if _cycle_mode == "elicit":
        _system_prompt = _get_cycle_elicit_system_prompt(domain, response_persona)
    elif _cycle_mode == "diff":
        _system_prompt = _get_cycle_diff_system_prompt(domain, response_persona)
    elif _is_discuss:
        _system_prompt = _get_discuss_system_prompt(domain, response_persona)
    elif _is_casual:
        _system_prompt = _get_casual_teacher_system_prompt(
            domain, response_persona, spoken=_casual_spoken,
        )
    else:
        _system_prompt = _get_integrated_tutor_system_prompt(domain, response_persona)
    # 確認問題の壁打ちモード: どのモードの system プロンプトに対しても、解答の直接提示を
    # 禁じ・要素の説明は許し・組み立ては学習者に委ねる拘束を末尾へ追記する。
    if body.check_scaffold:
        _system_prompt += "\n\n" + _CHECK_SCAFFOLD_INSTRUCTION
    # IK-0378: 未踏ガードは**採用した根拠が1つも無いとき**（出所が model_generated）だけ付ける。
    # 旧条件の ``overall_tier == out_of_source`` は最弱集約なので、類似度が 0.30〜0.45 の
    # 出典が1件混じるだけで 8〜14 出典の回答にもガード（先に「確認できない」と言い予想を
    # 求める）が付き、tutor の即答・discuss の〔鏡〕と衝突していた。tier の値（UI の格表示）
    # は変えない。
    _no_adopted_grounding = content_grounding == "model_generated"
    # IK-0471: ガードは教材で確かめる**内容の問い**にだけ付ける。雑談（CHIT_CHAT → casual_light）
    # とお礼・締めくくりの発話に付けると、挨拶への返答に「教材では確認できない」「教材で
    # 確かめる対象はありません」が混ざる（第 11 周 00040 / 00072）。
    _guard_applies = (
        _no_adopted_grounding
        and intent != "CHIT_CHAT"
        and not _is_closing_led_statement(body.message)
    )
    if _guard_applies and _is_discuss:
        # IK-0473: discuss は「質問には即答」（規則1）なので、ガードの「予想を先に引き出す」を
        # 外した形にする（出所の正直さ = DM1 の事実行と「教材では確認できない」の明示は残す）。
        _system_prompt += "\n\n" + _DISCUSS_OUT_OF_SOURCE_GUARD
        if _document_thesis_lines:
            _system_prompt += "\n" + _DOCUMENT_THESIS_GUARD_PRECEDENCE
    elif _guard_applies:
        _system_prompt += "\n\n" + out_of_source_guard_instruction() + "\n" + _OUT_OF_SOURCE_GUARD_PRECEDENCE
        if _document_thesis_lines:
            _system_prompt += "\n" + _DOCUMENT_THESIS_GUARD_PRECEDENCE
    # アンカー優先ラダー（設計 §7、IH6）: typed action（EXPLAIN_GRAPH_ELEMENT）・
    # usage_help pre-route はこの行より前段で早期 return 済みのため、ここに到達する
    # のは通常の学習チャット（casual/discuss 含む）のみ。追加の LLM コールは作らず、
    # 既存の1コールへヒントを同梱するだけ（純関数・DB/LLM 非使用）。
    _anchor_ladder_hint = _build_anchor_ladder_hint(body, body.history)
    if _anchor_ladder_hint:
        _system_prompt += "\n\n" + _anchor_ladder_hint
    # IK-0577: 文脈に AI が復元した式があるときだけ、それを原文の式として断定させない1文を足す。
    if any(has_reconstructed_fact(line) for line in _formula_fact_lines):
        _system_prompt += "\n\n" + RECONSTRUCTED_FORMULA_INSTRUCTION
    if _offscreen_formula_block:
        _system_prompt += "\n\n" + OFFSCREEN_FORMULA_FACT_INSTRUCTION
    # IK-0576（応答の骨格 §6）: 前の往復の訂正を持ち越す（casual / elicit では持ち越さない）。
    _correction_block = "" if _is_casual or _cycle_mode == "elicit" else _previous_correction_block(
        # m2: サーバ正本の履歴（書き直しなら切り詰め済みのサーバ履歴）から読む。
        _trunc["truncated_history"] if _trunc is not None else _stored_history
    )
    if _correction_block:
        _system_prompt += "\n\n" + _correction_block
    # 読む順の注記（reading_path_design.md §13）: 論文 1 本に直付けの議論で、指導者がその論文に
    # 書いた注記（後の研究による訂正など）を出どころつきで渡す。LLM 呼び出しは増やさない。
    # コース配下の議論では、焦点の論文がちょうど 1 本に決まっているときだけ（範囲は広げない）。
    _rp_doc_id = ""
    if _is_discuss and scope_document_ids is not None and len(scope_document_ids) == 1:
        _rp_doc_id = str(next(iter(scope_document_ids)))
    elif _is_discuss and len(tuple(_focus.document_ids)) == 1:
        _rp_doc_id = str(tuple(_focus.document_ids)[0])
    if _rp_doc_id:
        _rp_block = rp_notes.prompt_block(_reading_path_notes(current_user["id"], _rp_doc_id))
        if _rp_block:
            _system_prompt += "\n\n" + _rp_block
    # レビュー確定の修正3（DA1/DA2）: 足場メッセージ（context 注入の user ターンと
    # それを受ける assistant ターン）は全モード共通で「以下の質問に答えてください」/
    # 「お答えします」という Q&A フレームを強制していた。system プロンプトが
    # 「解釈には解説で応じない」（revoice ファースト）と指示した直後に、発話直近の
    # 文脈がこのフレームを再導入するため、学習者が立場を述べても完全解説が返る
    # （設計書 §0 の症状の再生産）。discuss のときだけ足場を中立化し、発話タイプ別の
    # 応答ルールへ橋渡しする。casual・通常モードの足場は変更しない。
    # 確認問題の壁打ちモードも同型の問題を抱える（system で「解答そのものを出さない」と
    # 指示した直後に、足場の「以下の質問に答えてください」が直答を再誘導する）ため、
    # discuss より優先して足場を中立化する。
    # IK-0495: 以前は足場の user ターンの直後に「はい、（トピック名）について…答えます」
    # のような assistant ターンを**作り話で**置いていた（モデルが言っていない発話を履歴に混ぜる・
    # 日本語固定で英語の会話にも入る）。応じ方の指示は足場の user ターンの指示文に含め、
    # assistant ターンは作らない（足場の直後は実際の会話履歴か、今回の発話が続く）。
    if body.check_scaffold:
        _scaffold_user_instruction = (
            "上記のコンテキストを踏まえ（不足している場合は補完して）、"
            "壁打ちモードの規則に従って学習者の発話に応じてください。"
            "答えの組み立ては学習者に委ね、構成要素の説明と問いかけで支援してください。"
        )
    elif _is_discuss:
        _scaffold_user_instruction = (
            "上記のコンテキストを踏まえ（不足している場合は補完して）、"
            "発話タイプ別の応答ルールに従って、以下の学生の発話に応じてください。"
            "学生の発話のタイプ（質問 / 解釈・立場の表明 / 詰まり）を見きわめて応じてください。"
        )
    else:
        _scaffold_user_instruction = (
            "上記のコンテキストを踏まえ（不足している場合は補完して）、以下の質問に答えてください。"
        )
    messages: list[dict] = [
        {"role": "system", "content": _system_prompt},
        {"role": "user", "content": (
            f"コース: {course_title}\n"
            f"現在のトピック: {topic_title}\n\n"
            f"{context_block}\n\n"
            f"{_scaffold_user_instruction}"
        )},
    ]
    # チャット型AI支援の共通基盤整理 §2-2: 直近20メッセージへウィンドウ化
    # （教材・RAGコンテキストは上の messages で毎回別途注入されるため先頭保護は不要, head_keep=0）。
    # IK-0394: 1件の上限は 4000 字（tutor の回答は 2000 字超が常態で、途中で切れた回答が
    # 再注入されていた）。超えるときは段落・文の境界で切って「…」を付ける（数式は割らない）。
    # IK-0378: 表示用の注意書きは回答本文ではないので剥がしてから渡す。
    _prompt_history = _history_without_out_of_source_notice(body.history)
    for turn in window_history(_prompt_history, max_messages=20, max_chars=4000, trim_at_boundary=True):
        messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": _turn_question})

    # discuss モード（設計 §6.2 Phase 1）: U層タグを "learning:chat_discuss" に分離し、
    # casual / 通常チャットと独立にコストを実測する（専用上限は Phase 3 で実測後に判断）。
    if _cycle_chat_feature:
        _chat_feature = _cycle_chat_feature
    elif _is_discuss:
        _chat_feature = "learning:chat_discuss"
    elif _is_casual:
        _chat_feature = "learning:chat_casual"
    else:
        _chat_feature = "learning:chat"
    # この時点でリクエスト全体を通じて最初の（あるいは唯一の）LLM 呼び出しなら消費する
    # （intent 分類等ですでに消費済みなら no-op、§1）。
    _consume_quota()

    # -----------------------------------------------------------------------
    # 画面文脈アダプター Phase 4（assistant_screen_adapter_design.md §11.4 / §11.5）
    #
    # 位置: **CostGate の直後・generate_text の前**（429 で返るリクエストでは射影を
    # 走らせない = §11.6）。当該ターンの user メッセージだけを
    # 「画面文脈ブロック → 選択箇所ブロック → 発話」に組み替える。足場ターン
    # （messages[1]）には混ぜない — 足場は毎回同一に組み直す土台で、画面はターンごとに
    # 変わるため（§11.5）。**保存（persist_chat_history）と痕跡は body.message の
    # ままで不変**（SA6）。
    #
    # モード別（§11.5 の表）:
    #   casual            → 利用者が選んだもの（要素 kind ``element`` と、第 7 波 IK-1049 から
    #                       分野の地図で選んだ場所の事実）だけ + 選択ブロック。第 25 周
    #                       第 5 波（IK-0986）: 音声の学生が開いている部品の「教員の説明」は
    #                       話題そのもので、渡さないと「先生の説明」を AI の前の回答と取り違える。
    #                       表示モード・台帳・位置づけ・実行記録は短い会話調と衝突するので渡さない。
    #   cycle_mode=elicit → 表示モードの事実1行だけ（主張本文・検証事実は問いの答えの
    #                       手渡しになる）・選択ブロックあり
    #   それ以外          → 両方（tutor / discuss / diff / 楽屋 / 確認問題の壁打ち）
    # -----------------------------------------------------------------------
    _screen_block = ""
    _screen_has_ledger = False
    _screen_diag: dict = {}
    if body.screen_context is not None:
        # 解決に使う document 集合は**明示スコープ**だけ（discuss の all_visible でも
        # 広げない = 画面文脈が範囲を広げてはならない・DM1 / §11.5）。画面文脈を
        # 送ってこないリクエストでは1クエリも増やさない（従来と完全に同じ経路）。
        _screen_grounding_document_ids = (
            set(scope_document_ids)
            if scope_document_ids is not None
            else set(list_course_source_document_ids(course_data))
        )
        _screen_block, _screen_has_ledger = _learning_screen_context_block(
            body,
            course_id=course_id,
            course_data=course_data,
            topic_info=topic_info,
            grounding_document_ids=_screen_grounding_document_ids,
            kinds=(
                ("view",) if _cycle_mode == "elicit"
                else ("element",) if _is_casual
                else None
            ),
            preferred_document_ids=_focus.document_ids,
            user_id=str(current_user["id"]),
            selected_atlas_node=bool(_is_casual and _cycle_mode != "elicit"),
            diag=_screen_diag,
        )
    # IK-1188 追補: 画面文脈の内訳（kind ごとの件数・台帳の事実が載ったか）を往復ごとに 1 行で残す（挙動は不変）。
    logger.info("chat_context_screen %s", json.dumps({
        "user_id": current_user["id"],
        "course_id": course_id,
        "topic_id": topic_id,
        "screen_context_sent": body.screen_context is not None,
        "kinds": _screen_diag.get("kinds") or {},
        "has_ledger": bool(_screen_diag.get("has_ledger")),
    }, ensure_ascii=False, default=str))
    # -----------------------------------------------------------------------
    # 知識の転用層 P4-2（knowledge_transfer_design.md §5）— RAG の構造 1 hop
    #
    # 入口は**回答に採用した出典**なので ``screen_context`` が無いターンでも働く。
    # モード別は画面文脈ブロックと同じ考え方（casual は短い会話調と衝突する /
    # elicit は主張本文が問いの答えの手渡しになる）。スコープは当該ターンの
    # ``allowed_document_ids`` そのままで、構造側で広げない（KT6）。
    # -----------------------------------------------------------------------
    _retrieved_block = ""
    if not _is_casual and _cycle_mode != "elicit":
        _retrieved_block = _learning_retrieved_structure_block(
            cited_sources, allowed_document_ids
        )
    _selection_block = render_selection_block(
        body.selection_text,
        _topic_student_material(topic_info) if topic_info else "",
        selection_formula_lines(body.selection_text, _topic_selection_formulas(topic_info))
        if body.selection_text and topic_info
        else None,
    )
    if _carried_screen_block:
        # IK-1190: 前の手の画面文脈の台帳の一行（引き直した事実）。今の手の画面文脈の後ろに置く。
        _screen_block = "\n\n".join(p for p in (_screen_block, _carried_screen_block) if p)
        _screen_has_ledger = True
    if _screen_block or _retrieved_block or _selection_block:
        # 信頼境界（TB1〜TB4）: 画面文脈ブロック（claim 抜粋・逐語引用を含む）・検索由来の
        # 構造ブロック（claim 本文）・選択箇所ブロックは PDF 由来の untrusted 入力を運ぶので、
        # ``UNTRUSTED_SOURCE_NOTICE`` を添える。足場ターン（messages[1]）に既に同じ文が
        # あるときは重複させない（cited_chunks が空のターンでは足場に注意書きが無い —
        # そのときだけここで補う）。
        _turn_parts = [_screen_block, _retrieved_block, _selection_block, _turn_question]
        if UNTRUSTED_SOURCE_NOTICE not in str(messages[1].get("content") or ""):
            _turn_parts.insert(0, UNTRUSTED_SOURCE_NOTICE)
        messages[-1] = {
            "role": "user",
            "content": "\n\n".join([part for part in _turn_parts if part]),
        }
    if _screen_has_ledger or _asks_about_verification_record(_turn_question):
        # 第 25 周 第 10 波（製品頭脳 A 4302）: 記録の有無を問う発話では、台帳の事実が画面文脈に
        # 載らない往復（後継の決まらない部品・地図の場所だけ等）でも閉世界の拘束を掛ける（開発者の
        # 「教材に無ければ一般知識で補う」規則が、無い記録を一般知識で埋める誘因にならないように）。
        # §11.13-2 の2段構え: 台帳の事実を渡すときだけ、出力側にも閉世界の拘束を掛ける
        # （SL1 の denylist はサーバが書く文字列にしか効かないため）。
        messages[0] = {
            "role": "system",
            "content": messages[0]["content"] + "\n\n" + LEARNING_VERIFICATION_OUTPUT_CONSTRAINT,
        }
    if SIMULATION_FACT_NOT_VERIFICATION in _screen_block:
        # 画面文脈 4-e（§11.17）: 実行記録の事実（SB1「一致は検証ではない」）が実際に
        # ブロックへ載ったときだけ、出力側にも同じ拘束を掛ける（台帳と同じ2段構え）。
        messages[0] = {
            "role": "system",
            "content": messages[0]["content"] + "\n\n" + LEARNING_SIMULATION_OUTPUT_CONSTRAINT,
        }
    if _screen_block or _retrieved_block:
        # §11.7: 構造 grounding が載ったターンの**種別だけ**を1ビット記録する
        # （payload は常に空・痕跡には焼き込まない・学習者には見せない）。
        # P4-2（knowledge_transfer_design.md §5）で検索由来の構造ブロックも同じ1ビットに
        # 相乗りする — **どちらの由来かは payload に入れない**（出したか出さなかったかだけ）。
        _record_document_discuss_event(
            "structured_grounding_present", current_user["id"], course_id
        )

    # 入口統合 Phase 1（設計 §4.2 の [4] / §7）: この往復の様相と、その出所を確定する。
    # 語彙・優先順位の正本は core/learning_stance/schema.py（純関数）。**様相は
    # discuss_scope / cycle_mode / backstage / check_scaffold を切り替えない**（LC1）。
    # ストリーミング Phase 3-a（§2.2 / §3.3）: 様相は回答本文に依存しないので生成の
    # **前**に解決し、`start` イベントと最終 DTO の両方で同じ値を使う。
    _stance, _stance_source = resolve_stance(
        cycle_mode=_cycle_mode,
        is_discuss=_is_discuss,
        is_casual=_is_casual,
        explicit_casual=_explicit_casual,
        has_typed_action=bool(_route_for_typed_action(body.support_action)),
        has_atlas_context=bool(_atlas_ctx),
    )
    # ストリーミング Phase 3-a: ここが本関数で唯一の「前処理の終わり」の目印。
    # 権限・可視性・値検証・CostGate（ST2）・画面文脈の注入まで済んでいるので、
    # ここで初めて 200 を返し始めてよい（route 側は最初の next() を
    # StreamingResponse の前で同期に呼ぶ）。
    yield ("start", build_stance_dto(_stance, _stance_source))

    degraded = False
    # M層 Phase 3（§6.4）: コース単位の学習チャットモデル上書き。運用パラメータのため
    # 版ピン中の学習者にも所有者の live（HEAD）設定を適用する — course_data は非所有者に
    # 版スナップショットを返しうるため、専用の live-only SELECT を別途使う
    # （get_course_live_llm_models）。未設定なら resolve_model() 内の既存解決順序
    # （user policy → system policy → env → tier既定）がそのまま効く（挙動不変）。
    # コーパス回遊 Phase B: センチネル course_id は実在コース行を持たないため
    # learning_courses への無駄な SELECT を出さない（結果は常に未設定 = 既存の解決順序）。
    _course_chat_model = (
        None
        if _document_context_id
        else get_course_live_llm_models(course_id).get(llm_policy.SCENE_LEARNING_CHAT)
    )
    _course_chat_override = (
        llm_policy.model_override(_course_chat_model, source=llm_policy.SOURCE_COURSE_OVERRIDE)
        if _course_chat_model else nullcontext()
    )
    try:
        with usage_context(_chat_feature, user_id=current_user["id"], course_id=course_id), _course_chat_override:
            # M1: 実効モデルは contextvar（コース上書き）の内側で1回だけ確定する。
            _effective_model = resolve_model("learning_chat_llm_model", fallback="analysis")
            if not stream:
                answer = generate_text(
                    messages=messages,
                    temperature=0.3,
                    model=_effective_model,
                )
        if stream:
            # contextvar の外で yield する（ストリーミング設計 §3.2。Starlette は
            # next() ごとに copy_context() した別スレッドでジェネレータを再開するため、
            # with を跨いだ yield は ContextVar.reset() の token 不一致で落ちる）。
            answer = yield from _stream_answer(
                messages,
                model=_effective_model,
                usage_ctx={
                    "feature": _chat_feature,
                    "user_id": current_user["id"],
                    "course_id": course_id,
                },
            )
    except Exception:
        # 会話は死なせない（設計書 I3）: 500 即死をやめ、degraded 固定文 + 200 へ縮退する。
        # 履歴は保存し、回答本文に依存する後処理（誤解検出・ドリルダウン抽出）はスキップする（I4）。
        logger.exception("Learning chat LLM call failed for topic %s", topic_id)
        answer = _CHAT_DEGRADED_MESSAGE
        degraded = True

    # 出典マーカーの突き合わせ: 根拠の無い [出典N]（捏造・番号超過）を本文から取り除き、
    # 根拠のある番号は表記ゆれを半角 [出典N] へ正規化する。ここで整えることで、
    # レスポンス・履歴焼き込み・関心痕跡のすべてに同じ本文が流れる。
    if not degraded:
        answer = _reconcile_citation_markers(answer, {s["index"] for s in cited_sources})
    # IK-0494: 学習者に見せる出典（応答の sources・履歴の焼き込み）は、本文が実際に引用した
    # ものだけ。文脈に採用しただけの別論文のチャンクを一覧に並べない。番号は振り直さない
    # （採番器の対応表 CITATION_MAP_KEY は採用した全チャンクの番号を控え続ける）。
    # tier・出所の分類は文脈に採用した出典から決めたまま（ガードの判定と揃える）。
    # IK-0493: お礼・締めくくりで始まる発話への返答が何も引用していなければ、内容の説明
    # ではないので出所の分類を付けない（IK-0447 の定型文と同じ扱い。model_generated にすると
    # 「出典を追えない AI の説明」の出所行が付く）。
    if (
        not degraded
        and not _sources_cited_in_answer(answer, cited_sources)
        and _is_closing_led_statement(body.message)
    ):
        content_grounding = None
    # TRIAGE14: 検索で出典を採用しても、回答本文がそのどれも引用せず、表示中の教材も問いに
    # 関わっていないなら、回答は資料に基づいていない。出所を「教材 / 別の資料」と名乗らず
    # model_generated と正直に言う（原則8。本文の実態とラベルを食い違わせない）。
    elif (
        not degraded
        and content_grounding in ("course_material", "other_material")
        and cited_sources
        and not topic_material_grounds
        and not _sources_cited_in_answer(answer, cited_sources)
    ):
        content_grounding = "model_generated"
    elif not degraded and content_grounding in ("course_material", "other_material"):
        # 第 25 周 第 10 波（judge doubt r10 STILL・IK-1078 の延長）: 出所は本文が肯定的に引用した
        # 出典で確定する。本文が出典・教材を「使っていない」と言い 1 つも肯定的に引かないなら、
        # 文脈に置いた教材があっても「教材に基づく」と名乗らない。引用した出典が別の資料だけなら
        # その出所にする。
        content_grounding = _grounding_from_cited_answer(
            answer, cited_sources, content_grounding, topic_material_grounds=topic_material_grounds
        )
    # 引用が無いのに出所が教材・別の資料のときは、その出所を決めた出典を並べる（帯と一覧を揃える）。
    _displayed_sources = _displayed_sources_for(answer, cited_sources, content_grounding)

    # L1 OutOfSourceGuard: 未踏なら断定せず、根拠が弱い旨を先頭に明示する。
    # casual では可視プレフィックスのみ省略（音声で毎回読み上げると会話が壊れるため）。
    # tier 自体はレスポンスで返し、UI のバッジ表示で担保する。degraded な固定文には
    # 付与しない（回答本文に依存する装飾のため、設計書 §4）。
    # discuss では意図的にこの明示を維持する（DM1: 出所の正直さを弱めない）。
    # IK-0378: 付けるのはガードと同じ条件（採用した根拠が1つも無い = model_generated）
    # だけ。注意書きは表示であって回答本文ではないので、**履歴には保存しない**
    # （保存・再注入すると次の往復の回答の一部としてモデルに戻る）。応答の answer にだけ
    # 前置する（下の persist_chat_history の後）。
    _visible_out_of_source_notice = (
        out_of_source_notice()
        if _no_adopted_grounding and not _is_casual and not degraded
        # IK-0471: お礼・締めくくりの往復には注意書きも付けない（ガードと同じ条件）。
        and _guard_applies
        else ""
    )
    # IK-0396: 前提確認の往復で元の質問に答えたときは、その事実を1行添える（保存する）。
    if _prereq_resume_question and not degraded:
        _resume_notice = (
            label_vocab.PREREQUISITE_ACK_RESUME_NOTICE_EN
            if _is_kana_kanji_free(body.message) or _is_kana_kanji_free(_prereq_resume_question)
            else label_vocab.PREREQUISITE_ACK_RESUME_NOTICE
        )
        answer = _resume_notice + "\n\n" + answer
    # 応答の骨格（docs/features/dialogue_response_shape_design.md RS1〜RS5）:
    # 答え → （鏡の確認）→ 問い返し（最後の 1 つだけ）→ 前提の逆質問 の順に区画へ分け、
    # 確認の区画（逆質問・鏡）があるターンでは末尾の問い返しを落とす。鏡は学習者の発話の
    # 核心語だけを映す形に狭める（IK-0575）。保存文の形（本文 → ``\n\n---\n\n`` + 目印 +
    # 逆質問）は不変で、履歴の判定器（``_prerequisite_gate_asked_in_history`` ほか）が
    # そのまま効く（RS5）。TRIAGE14 (c): このターンで初めて出す逆質問は回答の後ろに添える。
    # 「前提の確認はまだ記録していません」の前置き（IK-0422/0446）は内部都合なので出さない。
    _response_shape = assemble_response_shape(
        answer=answer,
        learner_message=body.message,
        is_discuss=_is_discuss,
        gate_text=_prereq_gate_text_for_shape,
        degraded=degraded,
        gate_marker=(
            label_vocab.PREREQUISITE_GATE_ANSWERED_MARKER_EN
            if _prereq_gate_language == "en"
            else PREREQUISITE_GATE_ANSWERED_MARKER
        ),
        stuck=_turn_is_stuck,
    )
    answer = render_answer_text(_response_shape)
    # IK-0545: 回答本文の逐語引用（「…」[出典N]）が出典 N のチャンク本文に含まれるかを
    # 決定論で突き合わせる（core/citation_check.py・非LLM）。本文は変えず事実だけを返す（P4）。
    _citation_check = None if degraded else check_citations(
        answer, {s["index"]: s.get("passage") for s in cited_sources}
    )
    if _citation_check and _citation_check["unmatched"]:
        _record_document_discuss_event("citation_quote_unmatched", current_user["id"], course_id)

    # 誤解検出（マイルドな表現にも対応）。casual では採点・訂正の圧を掛けない。
    # degraded ターンは回答本文が根拠を伴わない固定文のため、本文依存の後処理はスキップする
    # （設計書 §4・I3/I4: 会話は死なせない・履歴保存はそのまま行う）。
    # 是正 F5: 記録されるのは **candidate**（AI が訂正を提案した箇所）だけで、「誤解」として
    # 確定するのは本人の3択（POST .../misconceptions/{id}/review）に限る。
    course_update = None
    # 第 23 周（st-06）: user メッセージ id はここで確定させ、誤解候補と永続履歴の両方に
    # 同じ値を焼き込む（以前は body.message_id が無いと誤解候補だけ None になり、
    # 書き直し・取り消しで supersede できなかった）。
    _user_message_id = body.message_id or str(uuid.uuid4())
    if not degraded:
        if not _is_casual and topic_info and any(
            kw in answer for kw in ["訂正", "より正確です", "誤解"]
        ):
            course_update = detect_and_record_misconception(
                current_user["id"], course_id, course_data, topic_id, body.message, answer,
                # 機能3（書き直し・削除）で派生した誤解候補を同じ理由で supersede する
                # ため、当該ターンの user メッセージ id を候補に持たせる。
                message_id=_user_message_id,
            )

    _persisted = persist_chat_history(
        current_user["id"], course_id, topic_id,
        body.history, body.message, answer,
        user_message_id=_user_message_id,
        # 履歴復元後も本文中の [出典N] を出典チップに戻せるようにする（sources を焼き込まないと
        # リロード・トピック切替・discuss モード遷移のあとプレーンテキストに退化する）。
        # 保存するのはチップ描画とポップアップ起動に要る最小フィールドのみ（quote / meta /
        # origin は「いまの回答」を扱う出典タブ専用で、復元メッセージからは参照されない）。
        assistant_meta={
            "sources": _history_source_meta(_displayed_sources),
            "overall_tier": overall_tier,
            "content_grounding": content_grounding,
            # IK-0444: 会話全体の対応表の控え（このターンで振った番号を含む）。
            CITATION_MAP_KEY: _citation_numbers.mapping(),
            # IK-1190: この手の画面文脈で渡した出典カードの台帳の参照（次の手で運ぶ。学習者向けの履歴には出さない）
            SCREEN_LEDGER_REFS_KEY: list(_screen_diag.get("ledger_refs") or []),
        },
    )
    if _visible_out_of_source_notice:
        answer = _visible_out_of_source_notice + "\n\n" + answer
    # L2: クライアント報告の実位置で position_anchor を構築（mock ではない）。
    position_anchor = build_position_anchor(topic_id, _seg, _scroll, segment_reported=_seg_reported)
    # L3 資産化: この往復を関心痕跡として安価に記録（LLM不使用）。
    # kind は既存シグナルから決定: 楽屋→backstage_question（記録は本人のみ・集計対象外）/
    # 誤解検出→misconception / それ以外→question。
    _trace_kind = (
        "backstage_question" if _is_backstage
        else ("misconception" if course_update else "question")
    )
    _ctx_label = " · ".join([s for s in [support_origin.chapter_title, topic_title] if s])
    # Stage 0 TensionPrefilter（同期・非LLM・数ms）: ヘッジ/逆接マーカーと直近3往復の
    # 同語再訪でヒントを立てるだけ。LLM 分類は非同期バッチ（P6: 応答を遅延させない）。
    _recent_user_texts = [t.get("content", "") for t in body.history if t.get("role") == "user"][-3:]
    # 楽屋ガード（構造の降下路 §6 精査記録②）: tension worker（_fetch_pending_hints）は
    # payload_flag 方式（kind 条件なし）のため kind では自動除外されない。送信側で
    # tension_hint を立てない・tension mining をスケジュールしないことで、楽屋の質問を
    # 解析対象から構造的に外す（SD4）。
    _tension_hint = False if _is_backstage else judge_tension_hint(body.message, _recent_user_texts)
    # IK-0470: 教材内容の問いでない往復（雑談・お礼や締めくくり・理解サイクルの予想の表明）は
    # 構造帰属（方法B）と引っかかりのヒントの対象にしない。問いの痕跡そのものは残す（P4）。
    _anchor_skip_reason = (
        "not_a_content_question"
        if intent == "CHIT_CHAT"
        or _is_closing_led_statement(body.message)
        or _cycle_mode == "elicit"
        or _is_contentless_reply(body.message)
        else None
    )
    if _anchor_skip_reason:
        _tension_hint = False
    # 構造帰属（方法A・同期・非LLM）: テキスト選択・要素タップの明示アンカーがあれば
    # learner_selected で確定記録する。無ければ方法B（非同期LLM）の帰属対象になる。
    # 学ぶ単位 P2-7（設計 §8）: ①区画番号が申告されていないテキスト選択は教材区画本文
    # との逐語一致で埋める（決まらなければ場所は空のまま）②画面で要素チップを選んだ
    # 状態の発話も明示アンカーとして確定する（course 不一致の画面文脈は無視される）。
    _sel_anchor = _learner_selected_anchor(
        body,
        screen_selection=_screen_selection_for_anchor(body, course_id=course_id),
        segment_texts=_anchor_segment_texts(topic_info),
    )
    # 様相（_stance / _stance_source）は生成の前に解決済み（ストリーミング §3.3 で
    # `start` イベントへ載せるため前倒しした。入力6つはいずれも回答本文に依存しない）。
    _trace_payload = {
        "overall_tier": overall_tier,
        "position_anchor": position_anchor,
        "tension_hint": _tension_hint,
        "casual": _is_casual,
        # 「この問いに戻る」で元の往復へジャンプするための逆引き（この問いを発した user メッセージ id）。
        "message_id": _persisted.get("user_message_id"),
        # 方法Bの帰属コンテキスト用: この回答が**本文で実際に引用した**チャンク（引用順・3件まで。
        # IK-0470: 以前は検索上位3件で、回答が引いていない箇所が帰属の手がかりになっていた）。
        "cited_chunk_ids": _scope_chunk_ids_to_documents(
            _chunk_ids_cited_in_answer(answer, cited_sources),
            {
                str(r.get("id") or ""): str(r.get("document_id") or "")
                for r in list(chunk_results or []) + list(_previous_cited_rows or [])
                if isinstance(r, dict)
            },
            _focus_doc_ids,
        )[:3],
        **({"anchor_skip_reason": _anchor_skip_reason} if _anchor_skip_reason else {}),
        # 分野の地図由来の質問 (根拠を見る ↗ など) は帰属を構造化して焼き込む (Issue C-2)
        **({"atlas": _atlas_attribution(_atlas_ctx)} if _atlas_ctx else {}),
        # discuss モード（設計 §6.2 Phase 1）: 後から U層・k-匿名集計・personal_graph が
        # discuss 由来の痕跡を区別できるように焼き込む。楽屋の質問には焼き込まない
        # （discuss 観測基盤 core/discuss/observation.py は kind フィルタなしで
        # payload->>'entry_mode'='discuss' を数えるため、焼き込むと SD4「楽屋は集計に
        # 入らない」に反して混入する — 2026-08-15 レビュー是正）。
        **({"entry_mode": "discuss"} if _is_discuss and not _is_backstage else {}),
        # discuss 観測基盤（docs/features/discuss_observation_design.md §2-1）: 全モード共通で
        # 回答の出所分類を焼き込む（記録開始日以前の痕跡には無いキーなので、集計側は
        # 「記録済み件数」を分母として明示する — U1 と同じ誠実さ）。
        "content_grounding": content_grounding,
        # discuss のときのみスコープも焼き込む（discuss 以外は None のまま）。
        **({"discuss_scope": _discuss_scope} if _is_discuss else {}),
        # 楽屋（構造の降下路 §4）: 本人の台帳表示・後方検証のために焼き込む
        # （kind='backstage_question' と対。楽屋以外にはキー自体を足さない）。
        **({"backstage": True} if _is_backstage else {}),
        # 入口統合 Phase 1（設計 §7）: どの様相で答えたか・それが明示か推定かを
        # enum 2つだけ焼き込む（本文・逐語は入れない = DO1。confidence も入れない = LC7）。
        # 楽屋には焼き込まない（entry_mode と同じ SD4 のガード — 「集計に入りません」と
        # 宣言した枠に観測用のキーを足さない）。
        **(
            {"stance": _stance, "stance_source": _stance_source}
            if not _is_backstage
            else {}
        ),
    }
    # gap1: 地図アクション由来でない通常学習でも、topic → 骨格概念を解決して atlas 帰属を
    # 焼き込む (個人層の「いまここ」を動かす)。地図由来 (_atlas_ctx) は上書きしない。
    if not _atlas_ctx:
        _topic_atlas = _atlas_topic_attribution(course_data, topic_info)
        if _topic_atlas:
            _trace_payload["atlas"] = _topic_atlas
    if _sel_anchor:
        _trace_payload["structure_anchor"] = _sel_anchor
    _trace_id = record_interest_trace(
        current_user["id"], course_id, topic_id,
        kind=_trace_kind,
        # IK-0396: 前提確認の往復で元の質問に答えたときは、その質問を問いとして残す。
        text=_turn_question,
        context_label=_ctx_label,
        extra_payload=_trace_payload,
    )
    # ヒント累積が閾値に達していればバックグラウンドで TensionMiningAgent を起動
    # （best-effort: 失敗してもチャット応答を止めない）。楽屋の質問は対象外
    # （_tension_hint は backstage で常に False だが、ガードを明示して二重に守る）。
    if _tension_hint and not _is_backstage:
        maybe_schedule_tension_mining(current_user["id"], course_id, topic_id)
    # 未帰属の問いが累積していればバックグラウンドで StructureAnchorAgent を起動
    # （方法B・非同期。明示アンカー付きの問いは最初から対象外。楽屋の質問は
    # _trace_kind='backstage_question' のためこの条件で自動的に対象外になる）。
    if _trace_kind == "question" and not _sel_anchor and not _anchor_skip_reason:
        maybe_schedule_anchor_mining(current_user["id"], course_id, topic_id)
    # 方法C: 回答末尾の帰属確認プロンプト。tension_hint が立った往復か、明示アンカーは
    # あるが疑いの様相が未分類の往復に限り、セッション内上限までゲートして提示する（P7）。
    # 楽屋では出さない — 「集計に入りません」と宣言した枠で帰属確定 UI を出さない
    # （SD4、2026-08-15 レビュー是正。_tension_hint は backstage で常に False だが、
    # 明示アンカー経由でも出ないよう明示ガード）。
    _anchor_confirm = None
    if (
        _trace_id
        and not _is_casual
        and not _is_backstage
        # 応答の骨格 RS2: 確認の区画は 1 往復に 1 つまで（逆質問・鏡があれば出さない）。
        and _response_shape.allows_anchor_confirm
        and (_tension_hint or _sel_anchor is not None)
        and check_and_count_confirm_prompt(current_user["id"], course_id, topic_id)
    ):
        _anchor_confirm = {
            "trace_id": _trace_id,
            # 第 15 周: 発言の再掲は先頭 40 字まで（何を選ぶ欄かは prompt が言う）。
            "question": excerpt((body.message or "").strip(), 40),
            "prompt": ANCHOR_CONFIRM_PROMPT,
            "options": _ANCHOR_CONFIRM_DOUBT_OPTIONS,
        }
    # 本文中のドリルダウンマーカーは構造化アクションへ正規化する。degraded ターンは
    # 根拠を伴わない固定文のため本文依存の後処理をスキップする（設計書 §4）。
    if degraded:
        clean_answer, inline_actions = answer, []
    else:
        clean_answer, inline_actions = extract_inline_actions(answer)
    if _prereq_gate_actions and not degraded:
        inline_actions = list(inline_actions) + _prereq_gate_actions
    # 鏡面化 move（seminar_brief_mirroring_design.md §2/§3 精査①③、EX-3b）: discuss の
    # ときのみ、本文中の 〔鏡〕…〔/鏡〕 マーカーをサーバ側で決定論抽出して構造化フィールド
    # （LearningChatResponse.mirror）へ正規化する（extract_inline_actions と同じ規律 —
    # フロントに regex を書かせない）。verbatim 検査（鏡文中の「」引用が学習者の直前発話の
    # 逐語部分文字列であること）に不合格ならマーカーだけ剥がして本文へ縮退（再生成なし・P6）。
    # 鏡文は痕跡（record_interest_trace）・専用テーブル・assistant_meta には書かない
    # （窓の外への持ち出しの禁止）。会話履歴 JSONB（persist_chat_history は上で実行済み）に
    # 生 answer がマーカー込みで残るのは既存挙動のままで、これは window_history の窓内
    # 再注入として設計が許容する範囲（§3 精査③）。
    _mirror = None
    if _is_discuss and not degraded:
        clean_answer, _mirror = extract_mirror(clean_answer, body.message)
        _mirror = mirror_core(_mirror, body.message)
        # IK-0468: 英語の会話では在処の事実文も英語にする（IK-0450 と同じ規則）。
        if _mirror is not None and _is_kana_kanji_free(body.message):
            clean_answer = clean_answer.replace(MIRROR_MOVED_NOTE, MIRROR_MOVED_NOTE_EN)

    # 送信意図で分岐（教材/チャット2区画 UX）:
    #  - on_path : 本筋維持。detour にせず origin/status_label を返さない（フロントは寄り道化しない）
    #  - casual  : 気軽に話せる先生。detour 化も復帰導線も付けない（会話を UI 遷移で邪魔しない）
    #  - discuss : 論文と話す（設計 §6.2）。「寄り道」化しない — origin=None により既存フロントの
    #              寄り道バナーは自動的に出ない（対等併記, DM5）
    #  - explore : 従来どおり寄り道（detail_explanation, 復帰導線つき）
    if (body.intent_mode or "").strip() in ("on_path", "casual", "discuss"):
        result = LearningSupportResult(
            answer=clean_answer,
            mode="normal",
            origin=None,
            next_actions=inline_actions,
        )
    else:
        result = support_agent.with_learning_actions(
            answer=clean_answer,
            mode="detail_explanation",
            origin=support_origin,
            include_continue=False,
            extra_actions=inline_actions,
        )
    # L1 tier・L2 位置ともに実データ化済み（Stage 1/2）。チャット応答に mock は含まれない。
    return LearningChatResponse(
        **result.model_dump(),
        course_update=course_update,
        sources=_displayed_sources,
        overall_tier=overall_tier,
        content_grounding=content_grounding,
        position_anchor=position_anchor,
        structure_anchor=_sel_anchor,
        anchor_confirm=_anchor_confirm,
        mirror=_mirror,
        # 応答の骨格（RS1〜RS5）: 問い返し・逆質問の有無・鏡の有無だけ（数値なし）。
        shape=shape_dto(_response_shape, mirror=_mirror),
        # 入口統合 Phase 1（設計 §5、LC6）: 推定したことを隠さず事実として返す。
        # RAG 応答（この最終 return）だけが設定し、HELP / 学習相談 / 地図 / 要素説明の
        # 早期 return は None のまま。数値キーは持たない（LC7）。
        stance=build_stance_dto(_stance, _stance_source),
        citation_check=_citation_check,
        mock=False,
        degraded=degraded,
    )


# ---------------------------------------------------------------------------
# 学習チャットのストリーミング（Phase 3-a）
#
# 正本: docs/features/llm_response_streaming_design.md（ST1〜ST9 / §2.2 / §3.4）。
# 前処理・後処理は `_learning_chat_core` の1本のまま（分岐は転送方式だけ）。
# ---------------------------------------------------------------------------

#: chunk 境界で ANSI エスケープ列が割れても衛生を掛け損ねないための保留幅（§4.2）。
_SSE_HYGIENE_TAIL = 16


def _sse_frame(event: str, payload: dict) -> str:
    """SSE の1フレーム。``data:`` は必ず JSON 1行（本文の改行で枠が壊れない）。"""
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _sse_frames(gen, first):
    """``_learning_chat_core`` のイベント列を SSE フレーム列に変換する（§3.4 手順5）。

    - ``start`` → delta（衛生済み）→ ``final``（``LearningChatResponse.model_dump()`` を
      そのまま。キーを間引かない = ST7）。
    - ``final`` すら組み立てられない例外だけ ``error`` フレーム（§2.2）。
    - クライアント切断（``GeneratorExit``）は ``gen.close()`` へ伝える。コアの
      ``except Exception`` は ``GeneratorExit`` を捕まえないので、保存・痕跡へは
      進まない（ST1/ST5: 中断した往復は記録しない）。
    """
    _, stance_dto = first
    try:
        yield _sse_frame("start", {"stance": stance_dto})
        pending = ""
        try:
            while True:
                kind, value = next(gen)
                if kind != "delta":
                    continue
                pending += value
                if len(pending) > _SSE_HYGIENE_TAIL:
                    emit, pending = pending[:-_SSE_HYGIENE_TAIL], pending[-_SSE_HYGIENE_TAIL:]
                    cleaned = strip_control_sequences(emit)
                    if cleaned:
                        yield _sse_frame("delta", {"t": cleaned})
        except StopIteration as stop:
            # DP1: 非ストリームの JSON 応答と同じ表示投影を ``final`` にも通す。
            response = project_learner_model(stop.value)
        cleaned_tail = strip_control_sequences(pending)
        if cleaned_tail:
            yield _sse_frame("delta", {"t": cleaned_tail})
        yield _sse_frame("final", response.model_dump())
    except GeneratorExit:
        gen.close()
        raise
    except Exception:
        logger.exception("Learning chat stream failed")
        gen.close()
        yield _sse_frame("error", {"reason": "upstream"})


@router.post("/courses/{course_id}/topics/{topic_id}/chat/stream")
def learning_chat_stream(
    course_id: str,
    topic_id: str,
    body: LearningChatRequest,
    current_user: dict = Depends(_get_current_user),
) -> StreamingResponse:
    """学習チャットの逐次配信（SSE, ストリーミング Phase 3-a §3.4）。

    非ストリーム版 ``learning_chat`` と**同じコア**（``_learning_chat_core``）を通し、
    最後の ``final`` イベントは同一入力に対する JSON レスポンスと同値（ST7）。

    ``settings.learning_chat_streaming_enabled`` が false のときは 404
    （機能が存在しない状態を正直に返す。フロントは従来の JSON 経路へ = ST9）。
    最初の ``next()`` は ``StreamingResponse`` を返す**前**に同期で呼ぶので、権限・
    可視性・値検証・CostGate（429）は 200 を返す前に通常の HTTP ステータスで出る
    （ST2 / 原則11）。
    """
    if not get_settings().learning_chat_streaming_enabled:
        raise HTTPException(status_code=404, detail="Not Found")

    gen = _learning_chat_core(course_id, topic_id, body, current_user, stream=True)
    try:
        first = next(gen)
    except StopIteration as stop:
        # LLM 非経由の確定応答（学習相談・HELP・地図・要素説明など）。delta を1つも
        # 出さずに start + final だけを流し、クライアントのコードパスを1本に保つ。
        response = stop.value

        def _immediate():
            yield _sse_frame("start", {"stance": response.stance})
            yield _sse_frame("final", response.model_dump())

        return StreamingResponse(
            _immediate(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
        )

    return StreamingResponse(
        _sse_frames(gen, first),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@router.get("/client-features")
def learning_client_features(
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """クライアントが使ってよい経路の配布（ストリーミング §3.4）。

    設定値の鏡で、bool 1キーのみ。数値・上限・モデル名は載せない（ST8 / M9）。
    取得できないときフロントは false 扱い（fail-to-current）。
    """
    return {"chat_streaming": bool(get_settings().learning_chat_streaming_enabled)}


@router.get("/courses/{course_id}/discuss/opening")
def get_discussion_opening(
    course_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """discuss モード（「論文と話す」）の開幕画面（設計書 §3.3・非LLM・読み取り専用）。

    白紙のチャット欄で始めないための3要素のうち、非LLM・A層成果の読み出しだけで
    組み立てられる分を返す（最初の一手の固定チップはフロント側で描く）:
    中心命題・支持構造（thesis_reconstruction artifact）／理論のバックボーン
    （TheoryOperationGraph の main 層・theory stage 順）／「最も脆い一手」
    （D層台帳の未検証合意リスト + review_required なバックボーンノードの事実提示）。

    加えて投影の是正（`discuss_opening_authoring_design.md` §3 Phase 0）で、agent が
    既に合成していた「この論文が答えようとした問い」（central_question / paper_goal）・
    中心命題の合成文（central_thesis.text）・支持構造の合成文・「別の見方」
    （alternative_theses、出所ラベル付き）も投影する。脆い箇所は主語ごとに
    （論文 / システム）分離できる形（fragile_points[].subject）で返す。
    Phase 0b の `course_focus`（教員の任意入力「このコースで議論したいこと」）も同梱する。

    「議論のきっかけ」（同 §7 Phase 3、`documents[].discussion_seeds`）だけは投影ではなく、
    解析パイプラインが生成し**教員が承認した**素材（`element_explanations` の
    `status='approved'` / `role='discussion_seed'` 行）の配信で、各件に出所表示
    （`authored` / `authored_by_label`）が付く。承認済みが1件も無い document は投影のまま
    （Phase 0 と同一の DTO）で、`available` の判定もこの素材の有無では変わらない。

    LLM 呼び出し 0 回・痕跡記録なし・migration なし（DM8）。confidence / load_score
    等の生数値は一切含めない（``core/discuss/opening.py::build_opening`` が
    ホワイトリスト射影 + 再帰除去の二重で保証する）。
    """
    course_data = get_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")

    document_ids = list_course_source_document_ids(course_data)
    # Phase 0b: 教員の任意入力（AI 生成なし）。course_data への素の dict アクセスは
    # しない（Tier 3-18: 正本は core/course_data.py のアクセサ）。
    result = build_discussion_opening(
        course_id, document_ids, course_focus=course_focus(course_data)
    )
    # 理解サイクル（UCサイクル §5.1/§5.2）: OPEN の一枠（初回動機 / 持ち越し問いの
    # 再提示）を optional キーとして同梱する。DB 取得失敗は fail-open — intention
    # キーを付けずに返し、opening 本体は壊さない（既存キー・ゲート・シグネチャは不変）。
    try:
        carryover = fetch_active_carryover(current_user["id"], course_id)
        intentions = fetch_intentions(current_user["id"], course_id)
        result["intention"] = build_intention_dto(carryover, bool(intentions))
    except Exception:
        logger.warning("Failed to build cycle intention for discuss opening", exc_info=True)
    _attach_attack_storyline_flags(result, document_ids)
    return result


def _attach_attack_storyline_flags(result: dict, allowed_document_ids) -> None:
    """攻略の型のライブラリ Phase 3（attack_pattern_library_design.md §11・AK-O1）: 開幕の ``documents[]`` のうち、
    教員が確定した攻略の読み取りを持つ論文にだけ ``attack_storyline_available: True`` を足す。

    本体（筋）は ``GET .../attack-storyline`` で遅延取得する。確定ゼロの論文にはキー自体を足さない
    （既存の DTO と完全一致）。読めなければ何も足さない（fail-soft）。LLM 0 回のまま。
    """
    try:
        documents = [d for d in (result or {}).get("documents") or [] if isinstance(d, dict)]
        allowed = {str(d) for d in allowed_document_ids or () if d}
        wanted = [str(d.get("document_id") or "") for d in documents if str(d.get("document_id") or "") in allowed]
        if not wanted:
            return
        from core.attack_patterns import learner as attack_learner

        session = _pg_session()
        try:
            found = set(attack_learner.documents_with_storyline(session, document_ids=wanted)) & set(wanted)
        finally:
            session.close()
        for document in documents:
            if str(document.get("document_id") or "") in found:
                document["attack_storyline_available"] = True
    except Exception:  # noqa: BLE001
        logger.warning("discuss opening: attack storyline flag lookup failed", exc_info=True)


class DiscussReflectionRequest(BaseModel):
    text: str = ""


@router.post("/courses/{course_id}/discuss/reflection", status_code=201)
def record_discuss_reflection(
    course_id: str,
    body: DiscussReflectionRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """着地画面の「今日の理解を自分の言葉で」を本人の tension 痕跡として残す。

    着地画面に並ぶ候補（tension / anchor）は、いずれも学習者が既に書いた発話から
    非同期 LLM が起こしたものであり、質問しかしていない対話からは「残す価値のある
    理解」が生まれない。この API は候補の生成を待たず、**本人が書いた一文をそのまま**
    確定済み（``status='articulated'``）の tension として記録する導線を与える。

    LLM 呼び出し 0 回・migration 不要（DM8）。確定するのは常に本人（P1）で、
    AI が代わりに理解を要約して置くことはしない。空文字は 422。
    """
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="text is required")
    course_data = get_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")
    result = record_learner_articulated_tension(
        current_user["id"], course_id, DISCUSSION_TOPIC_ID, text,
        context_label=DISCUSSION_TOPIC_LABEL,
        origin="discuss_landing",
    )
    if result is None:
        raise HTTPException(status_code=500, detail="Failed to record reflection")
    return {"ok": True, **result}


# ---------------------------------------------------------------------------
# コーパス回遊 Phase B — コース無し論文議論（document 直付け discuss）
# 正本設計書: docs/features/corpus_roaming_design.md §5（CR1/CR2/CR8/CR9）
#
# 会話は既存の learning_chat_history / interest_traces に、予約センチネル
# course_id="_doc:{document_id}" + topic_id="_discussion" で載せる（migration 0）。
# アクセスゲートは受講ゲートではなく **document 可視性のみ**（CR1・fail-closed）。
# ---------------------------------------------------------------------------


def _resolve_discuss_document(user_id: str, document_ref: str) -> tuple[str, str, str]:
    """document_ref（documents.id UUID / source_path=material_id）を解決し、
    閲覧可否を fail-closed で判定して ``(document_id, source_path, title)`` を返す。

    CR1: ゲートは ``user_can_view_document`` と同一判定（``resolve_document_access``
    の ``can_view``）。**不可・不在はいずれも 404 に統一**する（存在推測をさせない
    既存流儀 — 403 と 404 を撃ち分けない）。
    """
    access = resolve_document_access(user_id, document_ref)
    if not access.found or not access.can_view:
        raise HTTPException(status_code=404, detail="Document not found")
    document_id = str(access.document_id)
    title = ""
    try:
        from core.personal_graph.queries import fetch_document_titles

        title = (fetch_document_titles([document_id]) or {}).get(document_id, "") or ""
    except Exception:  # noqa: BLE001 — タイトルは表示用。取得失敗で議論を止めない。
        logger.warning("document discuss: title lookup failed for %s", document_id, exc_info=True)
    return document_id, access.source_path or "", title or access.source_path or document_id


def _document_discuss_course_data(document_id: str, source_path: str, title: str) -> dict:
    """document 直付け議論のための合成 course_data（DB には保存しない読み時の器）。

    ``_learning_chat_core`` がコースから読む項目（title / domain / sources / topics）だけを
    最小限で満たす。``sources`` に当該 document を入れることで、出所分類
    （``content_grounding``）がこの論文由来のチャンクを ``course_material``
    （＝いま議論している論文）として扱う。
    """
    source: dict = {"document_id": document_id, "title": title}
    if source_path:
        source["material_id"] = source_path
    return {
        "title": title,
        "sources": [source],
        "topics": [],
        "concepts": [],
    }


def _record_document_discuss_event(event: str, user_id: str, context_id: str) -> None:
    """discuss 観測イベント（設計 §5.5）を best-effort で1件記録する。

    DO6（計測失敗で UX を止めない）: 例外は握り潰す。payload は常に空
    （DO1: 本文非含有）。学習者にはこの数値を一切返さない（DO3）。
    """
    try:
        discuss_observation.insert_metric_events(
            user_id, [{"event": event, "course_id": context_id, "payload": {}}]
        )
    except Exception:  # noqa: BLE001
        logger.warning("document discuss: metric event %s failed", event, exc_info=True)


def _reading_path_notes(user_id: str, document_id: str) -> list[dict]:
    """本人に宛てられた読む順の、この論文への注記（fail-soft・読み取り専用）。"""
    session = _pg_session()
    try:
        return rp_notes.load_notes(session, user_id=str(user_id), document_id=str(document_id))
    except Exception:
        logger.warning("reading path notes lookup failed", exc_info=True)
        return []
    finally:
        session.close()


@router.get("/documents/{document_ref}/discuss/opening")
def get_document_discussion_opening(
    document_ref: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """コース無し論文議論の開幕画面（設計 §5.3・非LLM・読み取り専用）。

    コース版（``GET /courses/{course_id}/discuss/opening``）と**同じ**
    ``core.discuss.opening.build_opening`` を、センチネル course_id と単一 document で
    呼ぶだけ。``documents[].discussion_seeds``（教員承認済みの議論のきっかけ）は
    document 単位の素材なのでそのまま出る。LLM 呼び出し 0 回（CR9）。

    既知の縮退（設計 §5.4）: ``fragile_points``（D層台帳の未検証合意リスト）は
    ``epistemic_ledger.course_id`` 基準の投影のため、コース外のセッションでは空になる。
    UCサイクルの ``intention``（course 配下の持ち越し）も同梱しない。
    """
    document_id, _source_path, title = _resolve_discuss_document(current_user["id"], document_ref)
    context_id = document_context_id(document_id)
    result = build_discussion_opening(context_id, [document_id], course_focus="")
    # フロントがこの後のチャット・履歴 API に使う会話キーと、画面に出す論文名。
    result["document_context"] = {
        "document_id": document_id,
        "title": title,
        "context_id": context_id,
        "topic_id": DISCUSSION_TOPIC_ID,
        "label": DOCUMENT_DISCUSSION_TOPIC_LABEL,
    }
    _attach_attack_storyline_flags(result, {document_id})
    # 読む順の注記（reading_path_design.md §13）: 指導者がこの論文に書いた「なぜ読むか」を、
    # 読む順の一覧の外から開いたときにも見せる。注記が無ければキーを足さない。
    _notes = _reading_path_notes(current_user["id"], document_id)
    _notes_section = rp_notes.opening_section(_notes)
    if _notes_section:
        result["reading_path_notes"] = _notes_section
    _record_document_discuss_event("document_discuss_opened", current_user["id"], context_id)
    return result


@router.post("/documents/{document_ref}/discuss/chat", response_model=LearningChatResponse)
def document_discuss_chat(
    document_ref: str,
    body: LearningChatRequest,
    current_user: dict = Depends(_get_current_user),
) -> LearningChatResponse:
    """コース無し論文議論のチャット（設計 §5.2/§5.3）。

    既存 ``learning_chat`` の discuss 経路の**ファサード**で、本体は同じ
    ``_learning_chat_core`` を通る（応答様式 DA1〜DA6・書き直し/削除の truncate・
    tension プレフィルタ・痕跡記録・観測タグ ``learning:chat_discuss`` は共通コア由来）。

    - ゲートは document 可視性のみ（CR1）。受講ゲートは一切通らない。
    - 会話キーは ``course_id=_doc:{document_id}`` / ``topic_id=_discussion``（§5.1）。
    - RAG は既定で当該 document のみ。``discuss_scope="all_visible"`` のときだけ
      本人可視集合まで広げる（該当チャンクゼロでの無断フォールバックは無し = DM1）。
    - コストは既存 ``LEARNING_CHAT_MAX_CALLS_PER_DAY`` に相乗り（新設しない・CR9）。

    コース前提のペイロード（``action``＝グラフ要素説明 / ``atlas_context``＝分野の地図の
    ↗ アクション / ``cycle_mode``＝理解サイクルの AI モード）は v1 では提供しないので
    サーバ側で落とす（§5.4 の縮退を黙って壊さず、明示的に無効化する）。
    """
    document_id, source_path, title = _resolve_discuss_document(current_user["id"], document_ref)
    context_id = document_context_id(document_id)

    # 常に discuss として扱う（このエンドポイントに他の intent_mode は無い）。
    body.intent_mode = "discuss"
    body.action = None
    body.atlas_context = None
    body.cycle_mode = None

    response = _run_learning_turn(_learning_chat_core(
        context_id,
        DISCUSSION_TOPIC_ID,
        body,
        current_user,
        course_data=_document_discuss_course_data(document_id, source_path, title),
        scope_document_ids={document_id},
    ))
    _record_document_discuss_event("document_discuss_turn", current_user["id"], context_id)
    return response


@router.get(
    "/documents/{document_ref}/discuss/history",
    response_model=LearningChatHistoryResponse,
)
def get_document_discussion_history(
    document_ref: str,
    current_user: dict = Depends(_get_current_user),
) -> LearningChatHistoryResponse:
    """コース無し論文議論の履歴（センチネルキー）。形は既存 ``get_chat_history`` と同一。"""
    document_id, _source_path, _title = _resolve_discuss_document(current_user["id"], document_ref)
    return get_chat_history(
        document_context_id(document_id), DISCUSSION_TOPIC_ID, current_user
    )


@router.delete("/documents/{document_ref}/discuss/messages/{message_id}")
def delete_document_discussion_message_from(
    document_ref: str,
    message_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """機能3（削除）の document 直付け版: 指定メッセージ以降の往復を取り除く。

    既存のコース経路と同じ ``truncate_chat_and_supersede`` の truncate セマンティクス
    （当該 user メッセージ・その回答・以降の往復を履歴から除き、派生 interest_traces は
    削除せず ``status='superseded'`` に遷移させる = CR8/P4）。行削除 API ではない。
    """
    document_id, _source_path, _title = _resolve_discuss_document(current_user["id"], document_ref)
    try:
        result = truncate_chat_and_supersede(
            current_user["id"], document_context_id(document_id), DISCUSSION_TOPIC_ID, message_id,
            reason="delete",
        )
    except Exception:
        logger.exception(
            "Failed to delete document discuss message for user=%s doc=%s msg=%s",
            current_user["id"], document_id, message_id,
        )
        raise HTTPException(status_code=500, detail="Failed to delete chat message")

    if result is None:
        raise HTTPException(status_code=404, detail="Message not found")

    # 第 23 波 F2: 取り消しの直後に、往復は会話から外れたが痕跡は状態を変えて残る事実を返す
    # （文言の正本は core/label_vocab.py。画面は JS に焼き込まずこの文をそのまま描く）。
    return {
        "status": "deleted",
        "removed_count": result["removed_count"],
        "fact": label_vocab.CHAT_TURN_WITHDRAWN_FACT,
    }


@router.get("/courses/{course_id}/source-chunk/{chunk_id}")
def get_source_chunk_route(
    course_id: str,
    chunk_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """出典ポップアップ用: チャンク本文（数式プレースホルダ正規化済み）と数式を返す（L1）。

    スコープは **URL の course の sources に限定**する（P0 オブジェクトスコープ是正）。

    1. `get_accessible_course_data` — 本人がその course にアクセスできること（不可なら 404）。
    2. `list_course_source_document_ids(course_data)` — その course の source document 集合。
    3. `get_chunk_passage(..., allowed_document_ids=...)` の SQL 内
       `document_id = ANY(...)` でスコープを強制する（取得後の Python 判定にしない）。
       sources が空なら SQL を発行せず None → 404（fail-closed）。

    かつては `list_visible_document_ids`（本人の全域可視集合）で絞っていたため、
    course に紐づかない別コース・public 文書のチャンクも URL の course 経由で読めていた。
    course への正規アクセスが source 文書の開示根拠であるという設計はそのまま
    （`list_visible_document_ids` との積集合は取らない — 取ると教員 private のコース教材が
    受講者から読めなくなり、コース経由開示が壊れる）。

    4. 同じ論文の別の版（TeX 版・PDF 版）は、本人が閲覧できるものに限って足す
       （sim-sandbox E-0003）。学習チャットの検索は第 25 周 第 6 波（IK-0987）から
       `paper_version_siblings` で別版のチャンクも引いて出典に出すが、ここが course の
       source だけだと、その出典を開いた途端に 404 になる（検索の範囲と出典を開く範囲の不一致）。
       別版の可視性は検索側と同じく `list_visible_document_ids` で fail-closed。
    """
    course_data = get_accessible_course_data(current_user["id"], course_id)
    if course_data is None:
        raise HTTPException(status_code=404, detail=_SOURCE_CHUNK_NOT_FOUND_DETAIL)
    allowed_document_ids = list_course_source_document_ids(course_data)
    if allowed_document_ids:
        user_id = current_user["id"]
        siblings = paper_version_siblings(
            allowed_document_ids, allowed_document_ids=list_visible_document_ids(user_id),
        )
        allowed_document_ids = set(allowed_document_ids).union(*siblings.values())
    passage = get_chunk_passage(chunk_id, allowed_document_ids=allowed_document_ids)
    if not passage:
        raise HTTPException(status_code=404, detail=_SOURCE_CHUNK_NOT_FOUND_DETAIL)
    return _learner_source_passage(passage)


#: 出典ポップアップ（app.js ``openSourcePopup`` → ``renderMaterialChunk``）が読むキー（IK-0448）。
_LEARNER_PASSAGE_KEYS = ("chunk_id", "text", "section", "source_title", "formulas", "figures")
#: 式1件のうち描画に使うキー（``renderMaterialEquationBody`` と置換の索引）。
_LEARNER_FORMULA_KEYS = (
    "id", "latex", "summary", "plain_text", "raw_text", "label",
    "reconstructed", "reconstructed_mark", "reconstructed_note", "latex_note", "label_note",
)


def _learner_source_passage(passage: dict) -> dict:
    """出典ポップアップ用のチャンクを学習者向けに射影する（IK-0448）。

    ``chunks.formulas`` の要素は解析の内部情報（``review_reason`` / ``source_location`` の bbox /
    切り出し画像の base64 / ``block_id`` / ``section_id`` など）を丸ごと持っている。学習者に
    返すのは、ポップアップが描画に使うキーだけ（数値・内部 ID・画像データを載せない）。
    復元由来の式には、教材表示と同じ印と事実文を載せる。
    """
    out = {k: passage[k] for k in _LEARNER_PASSAGE_KEYS if k in passage}
    formulas = []
    for formula in passage.get("formulas") or []:
        if not isinstance(formula, dict):
            continue
        projected = {k: formula[k] for k in _LEARNER_FORMULA_KEYS if k in formula}
        # 式の ``id`` は置換の索引（番地）なので残す。表示に使う ``label`` が内部 ID
        # （``eq_tex_b14`` 等）なら印字番号ではないので出さない（DP2・論文の式番号は残る）。
        if contains_internal_id(projected.get("label")):
            projected.pop("label", None)
        formulas.append(projected)
    out["formulas"] = annotate_reconstructed_formulas(formulas)
    # 第 14 周: チャンクの境界は取り込み時の区切りで、語・文の途中で始まり・終わることがある
    # （「for th」で切れる）。本文は変えず、途中から・途中までであることを「…」で示す。
    text = str(out.get("text") or "")
    if text.strip():
        stripped = text.strip()
        if _PASSAGE_MID_START_RE.match(stripped):
            text = "…" + stripped
            stripped = text
        if not _PASSAGE_END_RE.search(stripped):
            text = stripped + "…"
        out["text"] = text
    return out


#: 出典本文が語・文の途中から始まる（小文字のラテン文字・句読点で始まる）。
_PASSAGE_MID_START_RE = re.compile(r"^[a-z,;.)\]]")
#: 文として終わっている（句点・終止符・閉じ括弧・数式区切り・プレースホルダーで終わる）。
_PASSAGE_END_RE = re.compile(r"([.!?。．！？」』)\]$:]|FORMULA_\d+\]\])\s*$")

#: 出典本文を開けなかったときの事実文（第 14 周: 英語の "Source chunk not found" だけだった）。
_SOURCE_CHUNK_NOT_FOUND_DETAIL = (
    "この出典の本文は、このコースの教材からは開けません。"
    "コースの教材ではない資料の出典か、すでに無くなった箇所です。"
)


@router.get("/courses/{course_id}/symbols/lookup")
def get_symbol_lookup_route(
    course_id: str,
    symbol: str = "",
    equation_id: str = "",
    chunk_id: str = "",
    topic_id: str = "",
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """記号の「直前の定義」（概念レジストリ P3-5 / ``concept_registry_design.md`` §7）。

    教材の数式の中の記号をタップしたときに、**その位置より前で最も近い定義**を
    論文の逐語で返す。**LLM を 1 度も呼ばず**（既存データの読みだけ）、quota も
    消費しない。

    fail-closed は既存の学習者向け文脈 API（``get_course_component_context`` /
    ``get_source_chunk_route``）と同じ3段:

    1. ``get_accessible_course_data`` — 本人が当該コースを閲覧できる（不可なら 404）
    2. ``list_course_source_document_ids(course_data)`` — そのコースの source 集合
       （**全域可視集合へ広げない** — P0 オブジェクトスコープ是正と同じ規律）
    3. ``core.symbol_lookup`` の SQL 内 ``document_id = ANY(...)`` で強制
       （sources が空なら SQL を発行せず ``available=false``）

    記号が空文字のときは 422（何を引くのか決まっていない照会は受けない）。記号は
    見つかったが定義が無い場合は 404 ではなく 200 + 事実文（「この論文には定義の
    記述が見つかりませんでした」）で返す — 定義の不在は異常ではなく事実である（KR8）。
    """
    if not str(symbol or "").strip():
        raise HTTPException(status_code=422, detail="記号が指定されていません。")

    course_data = get_accessible_course_data(current_user["id"], course_id)
    if course_data is None:
        raise HTTPException(status_code=404, detail=label_vocab.COURSE_NOT_AVAILABLE_NOTICE)

    allowed_document_ids = list_course_source_document_ids(course_data)
    # 定義は「この論文」から引く（別の論文の同名記号を持ってこない）。焦点論文の段は
    # タップ位置のチャンクの論文（core 側の明示段）→ 表示中トピックの論文 → 議論で直前に
    # 引用した論文（FD1。``_discussion`` でも効く）。
    focus = _learner_focus(
        current_user, course_data, course_id, topic_id,
        allowed_document_ids=allowed_document_ids,
    )
    session = _pg_session()
    try:
        return lookup_symbol_definition(
            session,
            symbol=symbol,
            document_ids=sorted(allowed_document_ids),
            equation_id=equation_id,
            chunk_id=chunk_id,
            focus_document_ids=list(focus.document_ids),
        )
    finally:
        session.close()


@router.get("/courses/{course_id}/chunks/{chunk_id}/claim-refs")
def get_chunk_claim_refs_route(
    course_id: str,
    chunk_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """出典タブの台帳併記（D3-6）を claim にも拡張するための学習者向け読み取り API。

    チャンクが当該コースの sources 教材に属するかを検証したうえで、そのチャンクに
    紐づく claim の最小情報（id・claim_type・短い label）のみを返す。数値
    （confidence 等）は含めない。コース非アクセス・チャンクがコース教材に属さない
    場合は 404（fail-closed。既存 source-chunk API のゲート欠落は繰り返さない）。
    """
    course_data = get_course_data(current_user["id"], course_id)
    if course_data is None:
        raise HTTPException(status_code=404, detail="Course not found")
    claims = get_chunk_claim_refs(course_data, chunk_id, user_id=current_user["id"])
    if claims is None:
        raise HTTPException(status_code=404, detail="Chunk not found in this course")
    return {"claims": claims}


@router.get("/courses/{course_id}/interest-traces")
def get_interest_traces_route(
    course_id: str,
    topic_id: str | None = None,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """問いの軌跡（未解決の問い・寄り道・誤答）を実データで返す（L3 資産化）。

    interest_traces から本人の痕跡を status 主役で返す。個人特定情報は含めない。
    """
    view = get_interest_traces(current_user["id"], course_id, topic_id)
    # 個人知識ネットワーク（わたしの地図）への表示除外フラグを付与する（UX proposal §6:
    # 地図には反映しない/地図に戻す）。既存の get_interest_traces は変更せず、
    # ここで1フィールド足すだけの最小変更にする。
    exclusion_flags = get_trace_map_exclusion_flags(current_user["id"], course_id)
    for trace in view.get("traces") or []:
        trace["map_excluded"] = exclusion_flags.get(trace["id"], False)
    return view


@router.post("/courses/{course_id}/interest-traces/{trace_id}/resolve")
def resolve_interest_trace_route(
    course_id: str,
    trace_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """痕跡を「解決済み」にする（本人の痕跡のみ）。"""
    ok = resolve_interest_trace(current_user["id"], trace_id, status="resolved")
    if not ok:
        raise HTTPException(status_code=404, detail="Trace not found")
    return {"ok": True, "trace_id": trace_id, "status": "resolved"}


class InternalizationRequest(BaseModel):
    reason: str = ""


@router.post("/courses/{course_id}/interest-traces/{trace_id}/internalize")
def internalize_interest_trace_route(
    course_id: str,
    trace_id: str,
    body: InternalizationRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """「なぜ自分に重要か」(Internalization Prompt) を痕跡へ保存する（L3・内発的動機）。"""
    ok = record_internalization(current_user["id"], trace_id, body.reason)
    if not ok:
        raise HTTPException(status_code=400, detail="Could not save internalization")
    return {"ok": True, "trace_id": trace_id}


# ---------------------------------------------------------------------------
# 分野の地図 — 学習パス提案カードの三択記録 (Issue C-3)
# ---------------------------------------------------------------------------


class AtlasPathDecisionRequest(BaseModel):
    node_id: str = ""
    node_label: str = ""
    level: int = 1
    skeleton_version: str = ""
    decision: str = ""  # proceed | edit | dismiss | connect
    learner_text: str = ""
    steps: list[str] = []
    topic_id: str | None = None


# 三択 + 「自分で繋ぐ」→ interest_traces の status。
# 却下 (dismiss) も status='dismissed' で保持し、削除しない (情報を落とさない §1.2)。
# connect は本人の言葉での記録なので articulated。
_ATLAS_PATH_DECISIONS = {
    "proceed": ("resolved", "この糸で進む"),
    "edit": ("resolved", "編集する"),
    "dismiss": ("dismissed", "今はやめる"),
    "connect": ("articulated", "自分で繋ぐ"),
}


@router.post("/courses/{course_id}/atlas/path-decision")
def record_atlas_path_decision(
    course_id: str,
    body: AtlasPathDecisionRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """学習パス提案カードの選択を interest_traces に帰属つきで記録する (Issue C-3)。

    [この糸で進む] [編集する] [今はやめる] と「自分で繋ぐ」入力のすべてを記録する。
    却下 (今はやめる) も記録する — 情報を落とさない。
    """
    if body.decision not in _ATLAS_PATH_DECISIONS:
        raise HTTPException(status_code=400, detail="Unknown decision")
    status, decision_label = _ATLAS_PATH_DECISIONS[body.decision]
    text = f"学習パス提案（「{body.node_label or body.node_id}」から）: {decision_label}"
    if body.decision == "connect" and body.learner_text.strip():
        # 「自分で繋ぐ」は本人の言葉をそのまま主文に残す (§1.2-5)
        text = body.learner_text.strip()
    record_interest_trace(
        current_user["id"], course_id, body.topic_id,
        kind="raw",
        text=text,
        context_label=body.node_label,
        extra_payload={
            "atlas": {
                "node_id": body.node_id,
                "level": body.level,
                "skeleton_version": body.skeleton_version,
                "action": "path_decision",
                "node_label": body.node_label,
            },
            "decision": body.decision,
            "path_steps": body.steps[:12],
        },
        status=status,
    )
    return {"ok": True, "decision": body.decision, "status": status}


# ---------------------------------------------------------------------------
# 違和感（tension）— TensionMiningAgent Stage 2: ダイジェスト・本人確定
# ---------------------------------------------------------------------------
# 権限: すべて本人（user_id 一致）のみ。教員・管理者は個別行にアクセス不可（P3）。


class TensionConfirmRequest(BaseModel):
    learner_text: str = ""


class TensionConnectRequest(BaseModel):
    component_id: str = ""
    edge_id: str = ""


@router.get("/courses/{course_id}/tension/digest")
def get_tension_digest_route(
    course_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """本人の tension 候補ダイジェスト（candidate・confidence>=0.55・新しい順に最大3件）。

    confidence の数値は返さない（学習者に数値スコアを見せない原則の準用）。
    セッション終了（20分無活動）後の未解析ヒントがあれば、ここで遅延起動する
    （best-effort・非同期。今回のレスポンスには間に合わなくてよい）。
    """
    session = _pg_session()
    try:
        topic_rows = session.execute(
            sa_text("""
                SELECT DISTINCT topic_id FROM interest_traces
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
                  AND payload->>'tension_hint' = 'true' AND analyzed_at IS NULL
            """),
            {"uid": current_user["id"], "cid": course_id},
        ).fetchall()
    except Exception:
        topic_rows = []
    finally:
        session.close()
    for (tid,) in topic_rows:
        maybe_schedule_tension_mining(current_user["id"], course_id, tid, session_end_check=True)

    digest = get_tension_digest(current_user["id"], course_id)
    # IK-0437: 候補ゼロを空配列だけで返すと「無い」のか「まだ作られていない」のか読めない。
    if isinstance(digest, dict) and not digest.get("items"):
        digest = {**digest, "facts": [label_vocab.TENSION_DIGEST_EMPTY_FACT]}
    return digest


@router.post("/tension/{trace_id}/confirm")
def confirm_tension_route(
    trace_id: str,
    body: TensionConfirmRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """候補を本人が引き受ける: candidate → open（learner_text ありなら articulated）。

    違和感を生成するのは人間であり、この操作だけが候補を tension として確定する（P1）。
    """
    result = confirm_tension_trace(current_user["id"], trace_id, body.learner_text)
    if result is None:
        raise HTTPException(status_code=404, detail="Tension candidate not found")
    return _learner_tension_decision_dto(result)


@router.post("/tension/{trace_id}/dismiss")
def dismiss_tension_route(
    trace_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """本人が「違う」と判定: candidate → dismissed（行は残す。P4）。"""
    result = dismiss_tension_trace(current_user["id"], trace_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Tension candidate not found")
    return _learner_tension_decision_dto(result)


# ---------------------------------------------------------------------------
# 構造帰属（structure_anchor）— StructureAnchorAgent Stage 2: ダイジェスト・本人確定
# ---------------------------------------------------------------------------
# 権限: すべて本人（user_id 一致）のみ。教員・管理者は個別行にアクセス不可（P3）。
# 行の status は変えない（問い自体は確定済み。候補なのは帰属だけ）。


class AnchorConfirmRequest(BaseModel):
    doubt_type: str = ""
    anchor_type: str = ""
    anchor_id: str = ""
    anchor_label: str = ""


@router.get("/courses/{course_id}/anchors/digest")
def get_anchor_digest_route(
    course_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """本人の帰属候補ダイジェスト（llm_candidate・confidence>=0.55・新しい順に最大3件）。

    「この疑問は◯◯についてでしたか？」の確認カード用。confidence の数値は返さない。
    セッション終了（20分無活動）後の未帰属の問いがあれば、ここで遅延起動する
    （best-effort・非同期。今回のレスポンスには間に合わなくてよい）。
    """
    session = _pg_session()
    try:
        topic_rows = session.execute(
            sa_text("""
                SELECT DISTINCT topic_id FROM interest_traces
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
                  AND kind = 'question'
                  -- 機能3: 差し替え済みの問いだけが残るトピックで帰属解析を起動しない
                  -- （_fetch_pending_questions と同じ supersede 意味論。設計書 §2.4）
                  AND status <> 'superseded'
                  AND payload->'structure_anchor' IS NULL
                  AND payload->>'anchor_analyzed_at' IS NULL
            """),
            {"uid": current_user["id"], "cid": course_id},
        ).fetchall()
    except Exception:
        topic_rows = []
    finally:
        session.close()
    for (tid,) in topic_rows:
        maybe_schedule_anchor_mining(current_user["id"], course_id, tid, session_end_check=True)

    digest = get_anchor_digest(current_user["id"], course_id)
    # IK-0437: 候補ゼロのときは事実文を添える（tension digest と同じ形）。
    if isinstance(digest, dict) and not digest.get("items"):
        digest = {**digest, "facts": [label_vocab.ANCHOR_DIGEST_EMPTY_FACT]}
    return digest


@router.post("/anchors/{trace_id}/confirm")
def confirm_anchor_route(
    trace_id: str,
    body: AnchorConfirmRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """帰属を本人が確定/訂正する: → attribution_source='confirmed'。

    帰属を確定するのは人間であり、この操作だけが LLM 候補を帰属として確定する（P1）。
    doubt_type / anchor_type / anchor_id を与えればその値で訂正して確定する。
    帰属が未生成の痕跡（方法Cの1タップ申告）には segment 縮退の最小アンカーを作る。
    """
    result = confirm_anchor_trace(
        current_user["id"], trace_id,
        doubt_type=body.doubt_type,
        anchor_type=body.anchor_type,
        anchor_id=body.anchor_id,
        anchor_label=body.anchor_label,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Anchor trace not found")
    # D層 (D3-6): 確定した anchor が分野で明示化済みの前提に対応していれば、
    # 事後に静かに併記する（通知しない・押し付けない。best-effort、失敗は無視）。
    try:
        from core.doubt.open_assumptions import related_confirmed_assumption
        from core.postgres import get_session as _doubt_session

        anchor = result.get("structure_anchor") or {}
        anchor_id = str(anchor.get("anchor_id") or "")
        if anchor_id:
            _ds = _doubt_session()
            try:
                related = related_confirmed_assumption(_ds, anchor_id)
            finally:
                _ds.close()
            if related:
                result["related_assumption"] = related
    except Exception:
        logger.debug("related assumption lookup skipped", exc_info=True)
    return _learner_anchor_decision_dto(
        result, status="confirmed", notice=label_vocab.ANCHOR_CONFIRMED_NOTICE,
    )


@router.post("/anchors/{trace_id}/dismiss")
def dismiss_anchor_route(
    trace_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """本人が帰属候補を「違う」と判定: structure_anchor.status='dismissed'（保持する。P4）。

    問い自体（行）は有効なまま残る。
    """
    result = dismiss_anchor_trace(current_user["id"], trace_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Anchor candidate not found")
    return _learner_anchor_decision_dto(
        result, status="dismissed", notice=label_vocab.ANCHOR_DISMISSED_NOTICE,
    )


def _learner_anchor_decision_dto(result: dict, *, status: str, notice: str) -> dict:
    """帰属の確定・却下の応答を学習者向けに射影する（IK-0411）。

    ``services.confirm_anchor_trace`` は保存した ``structure_anchor`` を丸ごと返す。そこには
    LLM 候補の ``confidence``（生の数値）・英語の ``reason``（内部の claim ID を含み得る）・
    ``anchor_id``（内部 ID）・``detector_version`` が載っていて、学習者に出すものではない
    （P3 / P7 / KO10）。ダイジェスト（``get_anchor_digest``）と同じラベルの投影だけを返す
    — 許可リスト方式で、新しいキーが payload に増えても応答へは漏れない。
    関連する前提（D3-6）は本文 ``statement`` だけを通す（前提の内部 ID は出さない）。
    """
    from core.structure_anchor.schema import ANCHOR_TYPE_LABELS, DOUBT_TYPE_LABELS

    result = result if isinstance(result, dict) else {}
    anchor = result.get("structure_anchor") if isinstance(result.get("structure_anchor"), dict) else {}
    dto: dict = {
        "ok": True,
        "trace_id": str(result.get("trace_id") or ""),
        "status": status,
        "notice": notice,
    }
    if anchor:
        atype = str(anchor.get("anchor_type") or "segment")
        dtype = str(anchor.get("doubt_type") or "unclassified")
        dto["anchor_label"] = str(anchor.get("anchor_label") or "")
        dto["anchor_type_label"] = ANCHOR_TYPE_LABELS.get(atype, "")
        dto["doubt_type"] = dtype if dtype in DOUBT_TYPE_LABELS else "unclassified"
        dto["doubt_type_label"] = DOUBT_TYPE_LABELS.get(dtype, DOUBT_TYPE_LABELS["unclassified"])
    related = result.get("related_assumption")
    if isinstance(related, dict) and str(related.get("statement") or "").strip():
        dto["related_assumption"] = {"statement": str(related.get("statement") or "")}
    return dto


def _learner_tension_decision_dto(result: dict) -> dict:
    """tension の確定・却下・接続の応答を許可リストで射影する（IK-0411 と同じ規律）。"""
    result = result if isinstance(result, dict) else {}
    return {
        "ok": True,
        "trace_id": str(result.get("trace_id") or ""),
        "status": str(result.get("status") or ""),
    }


# ---------------------------------------------------------------------------
# 誤解メモ（AI 候補 → 本人の3択）— 是正 F5 / 六つのレンズ 提案3
# ---------------------------------------------------------------------------
# 誤解メモは非LLM の文字列一致で検出した **AI の候補** にすぎない。「誤解」として
# 確定するのはこの経路の本人の3択だけで、却下も行を消さず status 遷移で保持する（P4）。
# 語彙は R層の自己確認と共有（core/reconstruction/schema.py::SELF_CHECK_VALUES）。


class MisconceptionReviewRequest(BaseModel):
    """誤解メモ候補への本人の判断（agreed / disagreed / verdict_wrong）。"""

    decision: str


@router.post("/courses/{course_id}/topics/{topic_id}/misconceptions/{entry_id}/review")
def review_misconception_route(
    course_id: str,
    topic_id: str,
    entry_id: str,
    body: MisconceptionReviewRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """誤解メモ候補を本人が確定 / 却下する（本人のみ・非LLM・migration 不要）。

    - ``agreed``: そう、これは私の誤解だった → ``confirmed``
    - ``disagreed``: これは誤解ではない → ``dismissed``（行は残す）
    - ``verdict_wrong``: AI の訂正のほうが違う → ``dismissed``（理由を分けて記帳する）

    語彙外は 422、候補が見つからない / すでに確定・却下済みは 404（他人の学習状態には
    そもそも到達できない — 更新は user_id 一致の行だけを対象にする）。
    """
    decision = str(body.decision or "").strip()
    if decision not in MISCONCEPTION_DECISIONS:
        raise HTTPException(status_code=422, detail="invalid misconception decision")

    course_data = get_accessible_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")
    if not find_course_topic(course_data, topic_id):
        raise HTTPException(status_code=404, detail="Topic not found")

    result = review_personal_misconception(
        current_user["id"], course_id, topic_id, entry_id, decision,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Misconception candidate not found")

    return {
        "ok": True,
        **result,
        # 更新後の個人レイヤーをそのまま返す（フロントは chat 応答と同じ経路でマージする）。
        "personal_layer": get_personal_layer(current_user["id"], course_id),
    }


# ---------------------------------------------------------------------------
# 個人知識ネットワーク（わたしの地図）— 表示除外/復帰 (UX proposal §6)
# ---------------------------------------------------------------------------
# 「地図には反映しない」「地図に戻す」操作。痕跡は削除されず（P4）、地図の導出
# （core/personal_graph/derive.py）から外れるだけ。tension/anchor の dismiss（候補の
# 当落判定）とは独立で、status には触れない。本人のみ（current_user 以外の
# user_id を受けない）。


@router.post("/traces/{trace_id}/map-exclude")
def map_exclude_trace_route(
    trace_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """個人知識ネットワークへの表示から本人の痕跡を除外する（削除ではない。P4）。"""
    result = set_trace_map_exclusion(current_user["id"], trace_id, True)
    if result is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return {"ok": True, **result}


@router.post("/traces/{trace_id}/map-restore")
def map_restore_trace_route(
    trace_id: str,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """表示除外していた痕跡を個人知識ネットワークの表示へ戻す。"""
    result = set_trace_map_exclusion(current_user["id"], trace_id, False)
    if result is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return {"ok": True, **result}


# ---------------------------------------------------------------------------
# ハンズフリー音声会話（カジュアル対話モード用）
# ---------------------------------------------------------------------------

# アップロード音声の上限（無音区切りの1発話分。長くても数十秒を想定）
_VOICE_MAX_AUDIO_BYTES = 10 * 1024 * 1024


class VoiceSpeakRequest(BaseModel):
    text: str


@router.post("/voice/transcribe")
async def voice_transcribe_route(
    audio: UploadFile = File(...),
    language: str = "ja",
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """音声（1発話分）を Whisper 系モデルでテキストに文字起こしする。

    フロントの無音検知が区切った短い音声チャンクを受ける。openai プロバイダ以外では 503。
    """
    data = await audio.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio")
    if len(data) > _VOICE_MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio too large")
    try:
        with usage_context("learning:voice_stt", user_id=current_user["id"]):
            text = transcribe_audio(data, audio.filename or "audio.webm", language=language)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("voice transcribe failed")
        raise HTTPException(status_code=500, detail=f"Transcription failed: {exc}") from exc
    return {"text": text}


@router.post("/voice/speak")
def voice_speak_route(
    body: VoiceSpeakRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """回答テキストを TTS で MP3(base64) に変換する（ハンズフリー会話の読み上げ用）。

    読み上げ前に LaTeX・markdown 記号・出典マーカーを除去する。
    """
    spoken = strip_text_for_speech(body.text)
    if not spoken:
        raise HTTPException(status_code=400, detail="Nothing to speak")
    try:
        with usage_context("learning:voice_tts", user_id=current_user["id"]):
            audio_bytes = generate_tts_audio(spoken)
    except Exception as exc:
        logger.exception("voice speak failed")
        raise HTTPException(status_code=500, detail=f"TTS failed: {exc}") from exc
    if audio_bytes is None:
        raise HTTPException(status_code=503, detail="TTS provider is not available")
    return {"audio_base64": base64.b64encode(audio_bytes).decode("ascii"), "format": "mp3"}


# ---------------------------------------------------------------------------
# インスペクト・モード（設計 docs/features/learning_ui_inspect_hover_design.md
# §5.2/§5.4/§9）: UI 論理アンカーの配信 + 未整備アンカーへのホバー滞留（no_hit）記録。
# どちらもコース非依存（トップバー・サイドバー等、画面全体のUI部品が対象）。
# ---------------------------------------------------------------------------

# interest_traces.course_id は NOT NULL のため、コース文脈を伴わない UI 全体の
# no_hit 記録には予約疑似コースIDを使う（discuss の "_discussion" と同じパターン）。
_UI_ANCHOR_EVENT_COURSE_ID = "_ui"

_UI_ANCHOR_EVENT_KINDS = frozenset({"no_hit"})

# 同一ユーザー×同一アンカーの no_hit 記録を書きすぎない簡易スパム防止（IH10/§5.4）。
_UI_ANCHOR_EVENT_DEDUP_WINDOW_MINUTES = 30


@router.get("/help/ui-anchors")
def get_ui_anchors_route(current_user: dict = Depends(_get_current_user)) -> dict:
    """インスペクト・モードの UI 論理アンカー配信（設計 §5.2/§9-3）。

    ログイン必須・読み取り専用・痕跡を書かない。クライアントはログイン時に1回
    フェッチしてキャッシュする前提で、ホバーごとに呼ばれることは想定しない。
    student audience で解決済みの節のみを返す（audience 越境なし）。
    """
    del current_user
    if _resolve_ui_anchors is None:
        return {"anchors": {}}
    try:
        return {"anchors": _resolve_ui_anchors()}
    except Exception:
        logger.warning("resolve_ui_anchors failed for ui-anchors endpoint", exc_info=True)
        return {"anchors": {}}


class UiAnchorEventRequest(BaseModel):
    anchor_id: str
    kind: str = "no_hit"
    # インスペクトは画面全体のモードのため、送信時点でコース/トピックが定まらない
    # 場合がある（例: コース選択前のトップバー）。両方任意。
    course_id: str | None = None
    topic_id: str | None = None


def _recent_duplicate_ui_anchor_event(user_id: str, help_anchor: str) -> bool:
    """直近（既定 30 分）に同一ユーザー×同一アンカーの no_hit 記録が無いかを確認する。

    スパム防止（IH10/§5.4）の簡易実装。実体は管理画面インスペクト・モード
    （``routes/admin_assistant.py``）と共有する ``services.recent_duplicate_ui_anchor_event``
    に委譲（外部挙動不変・DB 障害時 False で fail-open）。
    """
    return _recent_duplicate_ui_anchor_event_shared(
        user_id, help_anchor, window_minutes=_UI_ANCHOR_EVENT_DEDUP_WINDOW_MINUTES,
    )


@router.post("/help/ui-anchor-events", status_code=201)
def record_ui_anchor_event_route(
    body: UiAnchorEventRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """未整備 UI アンカーへのホバー滞留を help_usage 痕跡として記録する（設計 §5.4/§8）。

    質問の逐語は積まない（anchor_id は固定の論理IDであり自由文ではない）。
    滞留閾値・生ホバーイベントの記録禁止（IH10）はフロント側の責務 — ここは
    「一定時間ツールチップが表示され続けた」という事実の記録のみを担う。
    記録した行は G層 ``manual.help_gaps_pending`` の需要側集計にそのまま乗る
    （``help_anchor`` が空文字列にならない限り、no_hit の汎用バケツではなく
    ``ui:<anchor_id>`` 単位のバケツに集計される）。
    """
    anchor_id = (body.anchor_id or "").strip()
    if not anchor_id or anchor_id not in _KNOWN_UI_ANCHOR_IDS:
        raise HTTPException(status_code=422, detail=f"未知の UI アンカー: {body.anchor_id!r}")
    if body.kind not in _UI_ANCHOR_EVENT_KINDS:
        raise HTTPException(status_code=422, detail=f"未知の kind: {body.kind!r}")

    user_id = current_user["id"]
    help_anchor = f"ui:{anchor_id}"

    if _recent_duplicate_ui_anchor_event(user_id, help_anchor):
        return {"ok": True, "recorded": False}

    course_id = (body.course_id or "").strip() or _UI_ANCHOR_EVENT_COURSE_ID
    record_interest_trace(
        user_id, course_id, body.topic_id or None,
        kind="help_usage",
        text="UI要素の使い方（未整備）",
        extra_payload={"help_anchor": help_anchor, "documented": False, "no_hit": True},
    )
    return {"ok": True, "recorded": True}


def _tension_connect_edge_viewable(user_id: str, edge_id: str) -> bool:
    """connect 先の graph edge が本人にとって閲覧可能な document に属するか検証する（N38）。

    component 側の検証（``services._tension_connect_component_viewable``）と同型の
    予防的 fail-closed ゲート。graph edge は独立テーブルを持たず
    ``theory_component_graphs.graph_json`` の ``edges[]`` 内に ``edge_id`` キーで
    存在するため、JSONB containment で所属 document を解決し、
    ``services.resolve_document_access`` で閲覧可否を判定する。

    edge が見つからない・document が特定できない・閲覧不可、のいずれも False
    （安全側）。既存の connected 行には触らない — connect 時の新規書き込みだけを
    堰き止める（設計書 §6 / PN-7。journey が閲覧不可 document の情報を漏らす経路を
    connect 時点で断つ、component 側と同じ理由の予防措置）。
    """
    from services import resolve_document_access  # 既存 services の権限判定正本を再利用

    session = _pg_session()
    try:
        try:
            rows = session.execute(
                sa_text("""
                    SELECT DISTINCT document_id::text AS document_id FROM theory_component_graphs
                    WHERE graph_json->'edges' @> jsonb_build_array(
                        jsonb_build_object('edge_id', CAST(:eid AS text))
                    )
                """),
                {"eid": edge_id},
            ).fetchall()
        except Exception:
            return False
    finally:
        session.close()
    document_ids = sorted(str(r[0]) for r in rows if r and r[0])
    if not document_ids:
        return False
    return any(resolve_document_access(user_id, doc_id).can_view for doc_id in document_ids)


@router.post("/tension/{trace_id}/connect")
def connect_tension_route(
    trace_id: str,
    body: TensionConnectRequest,
    current_user: dict = Depends(_get_current_user),
) -> dict:
    """確定済み tension をグラフ上の node/edge に接続する（後続フェーズ）。

    component_id の閲覧可否は ``services.connect_tension_trace`` 内で検証済み。
    edge_id は route 側で同型に検証する（N38。fail-closed・既存データ非改変）。
    """
    edge_id = (body.edge_id or "").strip()
    if edge_id and not _tension_connect_edge_viewable(current_user["id"], edge_id):
        raise HTTPException(status_code=400, detail="Could not connect tension trace")
    result = connect_tension_trace(
        current_user["id"], trace_id,
        component_id=body.component_id, edge_id=body.edge_id,
    )
    if result is None:
        raise HTTPException(status_code=400, detail="Could not connect tension trace")
    return _learner_tension_decision_dto(result)


#: 学生向け説明一覧の事実文（IK-0861。固定文の正本はサーバ — JS にミラーしない）。
COMPONENT_EXPLANATIONS_EMPTY_NOTE = "この部品には、承認済みの説明がまだありません。"
COMPONENT_EXPLANATIONS_NOT_IN_COURSE = "この部品は、このコースの教材の中では見つかりませんでした。"
#: 部品の ID がコースの複数の論文に当たり、どの論文の部品か決められないとき（IK-0892）。
COMPONENT_EXPLANATIONS_AMBIGUOUS = (
    "どの論文の部品か特定できませんでした。表示中のトピックの教材から開き直すと説明を出せます。"
)

#: 学生へ届く説明の条件（IK-0861 + IK-0926・オーナー判断の推奨どおり）。承認済みに限り、
#: 標準の説明（document 単位）はコースをまたいで届き、教員の説明は書いたコース（出所
#: ``course_id``）の学生に届く。共有 ON の説明がほかのコースの学生に届くのは、著者以外の
#: 査読承認を受けたときだけ（e.shared = TRUE かつ最新の査読承認の記帳者が著者でない）。
#: 正本は ``core.explanation_governance.LEARNER_EXPLANATION_SCOPE_SQL``。
_LEARNER_EXPLANATION_SCOPE_SQL = _explanation_governance.LEARNER_EXPLANATION_SCOPE_SQL


@router.get("/courses/{course_id}/components/{component_id}/explanations")
def get_component_explanations_for_learner(
    course_id: str,
    component_id: str,
    current_user: dict = Depends(_get_current_user),
    topic_id: str | None = None,
    document_id: str | None = None,
) -> dict:
    """学習者向け: 1つの理論・概念の説明バージョン(標準/各教員の説明)を返す(C層 Phase 2)。

    承認済み(teacher_approved)の説明のみを返す。標準説明は kind='standard'。
    承認の厚みは段階ラベルで示し、数値スコアは学習者に提示しない(点数化を避ける)。

    ゲートは受講（``get_accessible_course_data``）で、部品はコースの教材の document に
    限って解決する（agent ID も UUID に解決してから引く — CAST しない）。範囲は
    ``_LEARNER_EXPLANATION_SCOPE_SQL``（IK-0861。2026-10-23 に部品の course_id 一致から
    切り替えた）。
    """
    from routes.theory_components import _endorsement_label  # 遅延 import(循環回避)

    course_data = get_accessible_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")
    course_document_ids = set(_course_document_ids(course_data))
    # IK-0892: 部品の文脈と同じ焦点論文（FD1/FD4）で解決する。「どの論文か」の条件式は
    # ここに書かず、焦点の解決（learner_focus_document）と resolve_in_focus に委ねる。
    focus = (
        _learner_focus(
            current_user, course_data, course_id, topic_id,
            explicit_document_id=str(document_id or "").strip() or None,
            allowed_document_ids=course_document_ids,
        )
        if str(topic_id or "").strip() or str(document_id or "").strip()
        else FocusDocument()
    )
    # 第 6 波（IK-1021）: 部品の文脈と同じく、凍結の ⚓ が指した部品を版をまたいで辿る。
    frozen_resolution = _resolve_frozen_component_ref(
        course_data, component_id, str(topic_id or ""), course_document_ids
    )
    if frozen_resolution is not None and frozen_resolution.get("status") in ("live", "remapped"):
        component_db_id = str(frozen_resolution.get("id") or "") or None
    else:
        component_db_id = resolve_course_component_id(
            component_id, course_document_ids, preferred_document_ids=focus.document_ids,
        )
    if frozen_resolution is not None and frozen_resolution.get("status") == "superseded":
        # IK-1021 doubt 側（第 7 波）: 404 で文だけ返すと説明ポップアップの見出しに名前が無い。
        # 凍結時の部品名と「置き換わり、後継が決まっていない」の事実文を 200 で返す（説明は空）。
        # IK-1051（面 A・第 7 波）: 出典の重なる新しい部品が 0 件なら「見つからない」と言う。
        return _superseded_component_payload(
            frozen_resolution, _superseded_learner_note(frozen_resolution), explanations=True
        )
    if not component_db_id:
        if component_matches_multiple_documents(component_id, course_document_ids):
            raise HTTPException(status_code=404, detail=COMPONENT_EXPLANATIONS_AMBIGUOUS)
        raise HTTPException(status_code=404, detail=COMPONENT_EXPLANATIONS_NOT_IN_COURSE)
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT e.id, e.kind, COALESCE(NULLIF(BTRIM(u.profile_name), ''), ''), e.title, e.body,
                       COALESCE(s.endorser_count, 0), COALESCE(s.strong_count, 0),
                       COALESCE(s.provisional_count, 0), COALESCE(s.expertise_breadth, 0)
                FROM component_explanations e
                LEFT JOIN users u ON u.id = e.author_id
                LEFT JOIN """ + _explanation_governance.COUNTED_ENDORSEMENT_SUMMARY_SQL + """ s ON s.explanation_id = e.id
                WHERE e.component_id = CAST(:cid AS uuid)
            """ + _LEARNER_EXPLANATION_SCOPE_SQL + """
                ORDER BY (e.kind = 'standard') DESC, COALESCE(s.endorser_count, 0) DESC, e.created_at ASC
            """),
            {"cid": component_db_id, "course_id": course_id},
        ).fetchall()
    finally:
        session.close()
    explanations = []
    for r in rows:
        summary = {
            "endorser_count": int(r[5] or 0),
            "strong_count": int(r[6] or 0),
            "provisional_count": int(r[7] or 0),
            "expertise_breadth": int(r[8] or 0),
        }
        explanations.append({
            "id": str(r[0]),
            "kind": str(r[1] or "personal"),
            # IK-1007: 説明を書いた教員は本人が登録した名前だけ（ログイン ID を学習者へ出さない）。
            "author_name": "" if str(r[1] or "") == "standard" else _account_display.label_or_unregistered(r[2]),
            "title": str(r[3] or ""),
            "body": str(r[4] or ""),
            "endorsement_label": _endorsement_label(summary),
        })
    result = {
        "component_id": component_db_id,
        "explanations": explanations,
        "indicator_id": "explanation-support-label",
    }
    if not explanations:
        result["note"] = COMPONENT_EXPLANATIONS_EMPTY_NOTE
    return result


def _first_approved_component_explanation(component_id: str, course_id: str) -> dict | None:
    """承認済み(teacher_approved)の component_explanations を1件返す(C層)。

    ``get_component_explanations_for_learner`` と同じ承認条件・範囲
    （``_LEARNER_EXPLANATION_SCOPE_SQL``）・並び順（標準優先 → 承認厚み → 作成順）で、
    先頭1件のみを ``get_course_component_context`` の ``instance.explanation`` に充填する。
    """
    from routes.theory_components import _endorsement_label  # 遅延 import(循環回避)

    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT e.kind, COALESCE(NULLIF(BTRIM(u.profile_name), ''), ''), e.title, e.body,
                       COALESCE(s.endorser_count, 0), COALESCE(s.strong_count, 0),
                       COALESCE(s.provisional_count, 0), COALESCE(s.expertise_breadth, 0)
                FROM component_explanations e
                LEFT JOIN users u ON u.id = e.author_id
                LEFT JOIN """ + _explanation_governance.COUNTED_ENDORSEMENT_SUMMARY_SQL + """ s ON s.explanation_id = e.id
                WHERE e.component_id = CAST(:cid AS uuid)
            """ + _LEARNER_EXPLANATION_SCOPE_SQL + """
                ORDER BY (e.kind = 'standard') DESC, COALESCE(s.endorser_count, 0) DESC, e.created_at ASC
                LIMIT 1
            """),
            {"cid": component_id, "course_id": course_id},
        ).fetchone()
    finally:
        session.close()
    if not row:
        return None
    summary = {
        "endorser_count": int(row[4] or 0),
        "strong_count": int(row[5] or 0),
        "provisional_count": int(row[6] or 0),
        "expertise_breadth": int(row[7] or 0),
    }
    return {
        "kind": str(row[0] or "personal"),
        "title": str(row[2] or ""),
        "body": str(row[3] or ""),
        "author_name": "" if str(row[0] or "") == "standard" else _account_display.label_or_unregistered(row[1]),  # IK-1007
        "endorsement_label": _endorsement_label(summary),
    }


def _component_context_with_explanation(
    component_id: str,
    course_id: str,
    course_document_ids: set[str],
    *,
    preferred_document_ids: "tuple[str, ...]" = (),
    user_id: str = "",
) -> dict | None:
    """コーススコープの component 文脈 DTO（C層の承認済み説明を充填済み）。解決不能なら ``None``。

    ``user_id`` があれば「共通部品として」の他の論文を、コースの sources ∪ 本人の可視集合
    （``list_visible_document_ids``）の中からだけ題名で列挙する（IK-0920）。無ければ
    コースの sources だけ（fail-closed）。

    ``get_course_component_context``（エンドポイント）と、画面文脈アダプター Phase 4
    （``assistant_screen_adapter_design.md`` §11.3 kind ``element``）の共通正本。
    document スコープの強制は ``core.component_context`` の SQL 内
    （``ANY(:doc_ids)``）が持つ — ここで再実装しない。
    """
    readable_document_ids = set(course_document_ids)
    if str(user_id or "").strip():
        try:
            readable_document_ids |= {str(d) for d in (list_visible_document_ids(user_id) or [])}
        except Exception:  # noqa: BLE001 - 読めなければコースの sources だけ（fail-closed）
            logger.debug("component context: visible documents unavailable", exc_info=True)
    context = (
        build_component_context(
            component_id, course_id, course_document_ids,
            preferred_document_ids=preferred_document_ids,
            readable_document_ids=readable_document_ids,
        )
        if preferred_document_ids
        else build_component_context(
            component_id, course_id, course_document_ids,
            readable_document_ids=readable_document_ids,
        )
    )
    if context is None:
        return None
    explanation = _first_approved_component_explanation(context["component_id"], course_id)
    if explanation is not None:
        context["instance"]["explanation"] = explanation
    return context


def resolve_learner_component_context(
    course_data: dict,
    component_id: str,
    course_id: str,
    course_document_ids: set[str],
    *,
    topic_id: str = "",
    preferred_document_ids: "tuple[str, ...]" = (),
    user_id: str = "",
) -> dict | None:
    """学習者に届く部品の文脈の**唯一の解決点**（IK-1075・2026-10-31 第 9 波）。

    凍結の ⚓（教材に焼き込まれた部品の参照）は、まず凍結時の記録から版をまたいで後継を辿り
    （``_resolve_frozen_component_ref`` — IK-1021 / IK-1051）、後継が決まらなければ
    ``_superseded_component_payload``（``available: False`` + 事実文）を返す。後継があれば
    その部品で、凍結の記録が無ければ従来どおり焦点論文で解決する。

    部品の文脈 API（``get_course_component_context``）と学習チャットの画面文脈
    （``_screen_element_sources`` — SA層 kind ``element``）の両方がここを通る。画面が
    「後継が決まっていません」と言う ⚓ を、AI の材料だけが別の live 部品へ素の agent ID で
    解決することを構造的に塞ぐ（経路の一覧は ``assistant_screen_adapter_design.md`` §11.18）。
    """
    version_note = ""
    frozen_resolution = _resolve_frozen_component_ref(
        course_data, component_id, topic_id, course_document_ids
    )
    if frozen_resolution is not None:
        status = frozen_resolution.get("status")
        if status == "superseded":
            return _superseded_component_payload(
                frozen_resolution, _superseded_learner_note(frozen_resolution)
            )
        if status == "remapped":
            from core.knowledge_objects.remap import REMAPPED_COMPONENT_NOTE

            version_note = REMAPPED_COMPONENT_NOTE
        component_id = str(frozen_resolution.get("id") or component_id)
    context = (
        _component_context_with_explanation(
            component_id, course_id, course_document_ids,
            preferred_document_ids=preferred_document_ids,
            user_id=user_id,
        )
        if preferred_document_ids
        else _component_context_with_explanation(
            component_id, course_id, course_document_ids,
            user_id=user_id,
        )
    )
    if context is not None and version_note and isinstance(context, dict):
        context["version_note"] = version_note
    return context


@router.get("/courses/{course_id}/components/{component_id}/context")
def get_course_component_context(
    course_id: str,
    component_id: str,
    current_user: dict = Depends(_get_current_user),
    topic_id: str = "",
    document_id: str = "",
) -> dict:
    """コーススコープ component 文脈 API（component_evidence_redesign Phase 2/3）。

    3条件の fail-closed（学習者向け図配信 API
    ``get_course_figure_image`` の Phase 4 パターンを踏襲）:
    1. 受講ゲート（``get_accessible_course_data`` — 本人が当該コースを閲覧できる）
    2. component の document がコースの document 集合
       （``_course_document_ids``）に含まれる（``core.component_context`` 内の
       SQL 制約として実施 — コース外文書の component は解決自体が失敗する）
    3. component 自体が解決できる（DB UUID または agent 側 legacy ID の両方を受理）

    いずれかが欠ければ 404（fail-closed）。承認済み(teacher_approved)の説明が
    1件あれば ``instance.explanation`` に充填する(C層。承認・共有レイヤーの
    既存条件をそのまま踏襲し、A/C層のコードは変更しない)。
    """
    course_data = get_accessible_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail=label_vocab.COURSE_NOT_AVAILABLE_NOTICE)

    course_document_ids = set(_course_document_ids(course_data))
    # 焦点論文（FD1/FD4）: agent 側 ID（``comp_001``）は論文をまたいで衝突するので、
    # 明示の論文 → 表示中トピックの論文 → 直前に引用した論文の順で先に解決する。
    # 焦点の外で複数の論文に当たるときは解決しない（fail-closed）。
    focus = (
        _learner_focus(
            current_user, course_data, course_id, topic_id,
            explicit_document_id=str(document_id or "").strip() or None,
            allowed_document_ids=course_document_ids,
        )
        if str(topic_id or "").strip() or str(document_id or "").strip()
        else FocusDocument()
    )
    # 第 6 波（IK-1021）の凍結の ⚓ の後継解決は、画面文脈と共通の 1 点（IK-1075）。
    context = resolve_learner_component_context(
        course_data, component_id, course_id, course_document_ids,
        topic_id=topic_id,
        preferred_document_ids=focus.document_ids,
        user_id=current_user["id"],
    )
    if context is None:
        raise HTTPException(status_code=404, detail="Component not found")
    return context


def _superseded_component_payload(resolution: dict, note: str, *, explanations: bool = False) -> dict:
    """後継の決まらない凍結の ⚓ の学習者向け応答（IK-1021 doubt 側・第 7 波）。

    ``available: False`` + ``note``（従来の文）に、凍結時の部品名 ``frozen_label`` と事実文
    ``frozen_label_line``（``label_vocab.frozen_component_superseded_line``）を足す。内部 ID は出さない。
    """
    frozen_label = str((resolution or {}).get("frozen_label") or "").strip()
    payload: dict = {
        "available": False,
        "note": note,
        "frozen_label_line": label_vocab.frozen_component_superseded_line(
            frozen_label, (resolution or {}).get("reason") or ""
        ),
    }
    if frozen_label:
        payload["frozen_label"] = frozen_label
    if explanations:
        payload["explanations"] = []
    return payload


def _superseded_learner_note(resolution: dict | None) -> str:
    """後継の決まらない凍結の ⚓ の学習者向けの文（0 件と「決まらない」を言い分ける・IK-1051）。"""
    from core.knowledge_objects.remap import (
        READ_TIME_NOT_FOUND,
        SUPERSEDED_COMPONENT_LEARNER_NOTE,
        SUPERSEDED_COMPONENT_NOT_FOUND_LEARNER_NOTE,
    )

    if str((resolution or {}).get("reason") or "") == READ_TIME_NOT_FOUND:
        return SUPERSEDED_COMPONENT_NOT_FOUND_LEARNER_NOTE
    return SUPERSEDED_COMPONENT_LEARNER_NOTE


def _resolve_frozen_component_ref(
    course_data: dict, component_id: str, topic_id: str, course_document_ids: set[str]
) -> dict | None:
    """凍結の ⚓ を今の部品に解決する（正本は ``core.frozen_component_refs``・fail-soft）。

    解決できたときは凍結時の部品名を ``frozen_label`` として添える（置き換わった事実を名指すため）。
    """
    try:
        from core.frozen_component_refs import frozen_component_ref, resolve_frozen_component

        frozen = frozen_component_ref(course_data, component_id, topic_id)
        if not frozen:
            return None
        session = _pg_session()
        try:
            resolved = resolve_frozen_component(
                session, component_id=component_id, frozen=frozen, document_ids=course_document_ids
            )
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 読み時の補助。引けなければ従来の解決
        logger.debug("frozen component ref resolution failed", exc_info=True)
        return None
    if isinstance(resolved, dict) and str(frozen.get("label") or "").strip():
        resolved = {**resolved, "frozen_label": str(frozen.get("label") or "").strip()}
    return resolved


#: 要素文脈が特定できなかったときの事実文（数値・内部 ID を含めない）。
ELEMENT_CONTEXT_UNRESOLVED_NOTE = "この要素の文脈は、このコースの教材からは特定できませんでした。"


@router.get("/courses/{course_id}/elements/{element_type}/{element_id}/context")
def get_course_element_context(
    course_id: str,
    element_type: str,
    element_id: str,
    current_user: dict = Depends(_get_current_user),
    topic_id: str = "",
    document_id: str = "",
) -> dict:
    """学習者向け claim / equation 文脈 API（learner_element_context_design Phase 3）。

    ``element_type`` は ``claim`` / ``equation`` のみ（それ以外は 404 — 学習者 API の
    404 統一方針）。component 文脈 API（``get_course_component_context``）と同じ
    3条件の fail-closed:
    1. 受講ゲート（``get_accessible_course_data`` — 本人が当該コースを閲覧できる）
    2. 要素の document がコースの document 集合（``_course_document_ids``）に含まれる
       （``core.element_context`` 内で claim は SQL の
       ``document_id = ANY(:doc_ids)``、equation はコース document 集合のみを
       走査対象にすることで実施 — コース外文書の要素は解決自体が失敗する）
    3. 要素自体が解決できる（claim は DB UUID / agent 側 legacy ID の両方を受理）

    いずれかが欠ければ 404（fail-closed）。要素は解決できたが W層 context lens が
    投影を返せない場合のみ ``{"available": false, "note": ...}`` を 200 で返す
    （fail-soft。文脈が無いことは異常ではない）。``upper`` / ``lower`` から
    ``relation_status == "candidate"`` は除外され、``confidence`` 等の数値は
    再帰的に除去される（学習者に未確定の AI 候補と生数値を出さない）。
    """
    if element_type not in CONTEXT_ELEMENT_TYPES:
        raise HTTPException(status_code=404, detail="Element not found")

    course_data = get_accessible_course_data(current_user["id"], course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail=label_vocab.COURSE_NOT_AVAILABLE_NOTICE)

    course_document_ids = set(_course_document_ids(course_data))
    # ⚓ が属する論文で先に解決する（式 ID の論文間衝突）。焦点論文の段は 明示 →
    # 表示中トピックの論文 → 直前に引用した論文（FD1/FD4）。
    preferred_document_ids: tuple[str, ...] = ()
    if str(topic_id or "").strip() or str(document_id or "").strip():
        preferred_document_ids = _learner_focus(
            current_user, course_data, course_id, topic_id,
            explicit_document_id=str(document_id or "").strip() or None,
            allowed_document_ids=course_document_ids,
        ).document_ids
    context = (
        build_element_context(
            element_type, element_id, course_document_ids,
            preferred_document_ids=preferred_document_ids,
        )
        if preferred_document_ids
        else build_element_context(element_type, element_id, course_document_ids)
    )
    if context is None:
        # 教材に表示された ⚓ が特定できない（コース外 / 曖昧 / 未知）ときは、英語の
        # エラーではなく事実文で縮退する（TRIAGE14）。コース外と不在は同じ応答で、
        # 存在を漏らさない（受講ゲート・未対応 element_type の 404 は上で維持）。
        return {"available": False, "note": ELEMENT_CONTEXT_UNRESOLVED_NOTE}
    return context
