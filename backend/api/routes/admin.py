"""Episteme Graph — 管理者エンドポイント (/api/admin)。"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text as sa_text

from core import role_policy
from core.role_policy import CAP_TEACH
from dependencies import (
    _get_current_user,
    _has_capability,
    _hash_password,
    _pg_role_to_app_role,
    _require_system_admin,
    _require_teacher,
    ROLE_STUDENT,
    ROLE_SYSTEM_ADMIN,
    ROLE_TEACHER,
)
from quota import consume_daily_quota
import source_resolution
from schemas import (
    ApproveWithScopeRequest,
    AuthEventOut,
    BackgroundTaskOut,
    ChangeUserRoleRequest,
    CourseBuilderChatRequest,
    CourseBuilderChatResponse,
    CourseBuilderSessionCreate,
    CourseBuilderSessionOut,
    CourseBuilderSessionUpdate,
    CourseGroupPermissionOut,
    CourseGroupPermissionUpsertRequest,
    CreateUserRequest,
    DeleteConfirmRequest,
    DocumentGroupPermissionOut,
    DocumentGroupPermissionUpsertRequest,
    MaterialOut,
    PasswordResetRequest,
    PasswordResetResponse,
    ReextractionJobOut,
    ScheduleDeletionRequest,
    SimulationResponse,
    SchemaProposalOut,
    SchemaTypeCreateRequest,
    SchemaTypeOut,
    SuspendUserRequest,
    TransferOwnershipRequest,
    TransferOwnershipResponse,
    UserActivityResponse,
    UserActivityUser,
    UserListItem,
    UserListResponse,
    UserOut,
    UserStatusResponse,
    VisibilityUpdateRequest,
)
from services import (
    DocumentAccess,
    _fetch_course_data_row,
    _material_lock,
    _material_status,
    _resolve_document,
    create_background_task,
    extract_pdf_pages,
    get_background_task,
    get_editable_course_data,
    remove_teaching_figure_objects as _remove_teaching_figure_objects,
    get_course_group_permissions,
    get_document_group_permissions,
    get_user_group_ids,
    list_visible_document_ids,
    process_material_background,
    record_review_event,
    resolve_document_access,
    save_cb_session,
    user_can_access_group,
    user_can_edit_course,
    user_can_view_course,
    user_can_view_document,
    user_owns_course,
    user_owns_document,
)
from core import account_lifecycle
from core import account_status
from core import auth_events as auth_events_module
from core import decision_context
from core import document_refs as _document_refs
from core.paper_discovery import schema as pd_schema
from core.config import get_settings
from core.label_vocab import COURSE_ROLE_LABELS, atlas_binding_coverage_label
from core.label_vocab import ACCOUNT_NAME_UNREGISTERED  # IK-1007: 名前の登録なしの事実文
from core.label_vocab import (
    MATERIAL_EDIT_REQUEST_TEMPLATE,
    MATERIAL_EDIT_REQUEST_UNKNOWN,
    MATERIAL_ROLE_LABELS,
)
from core.course_data import (
    course_cartridge_id,
    course_chapters,
    course_focus,
    course_llm_models,
    course_sources,
    course_title as _course_title,
    course_topics,
    is_symbol_concept_name,
)
from core.course_units import (
    candidate_key_table,
    list_unit_candidates,
    normalize_draft_unit_refs,
    render_unit_candidates_block,
    unit_concept_terms_by_document,
    unit_kind_label,
)
from core.document_pipeline.figure_images import is_listed_figure, load_document_figures
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE, strip_control_sequences
from core.document_pipeline.orchestrator import PIPELINE_STAGES, VISION_STAGE_NAMES
from core.document_pipeline.persistence import (
    document_run_artifacts,
    get_latest_analysis_run,
    resolve_artifact_runs,
)
from core import llm_policy
from core.llm import generate_text
from core.llm_usage import metrics as llm_usage_metrics
from core.llm_usage.context import usage_context
from core.llm_worker.client import resolve_model
from core.llm_worker.cost_gate import CostGate
from core.llm_worker.history import window_history
from core.llm_worker.single_shot import strip_code_fence
from core.meta_analyzer import (
    analyze_unanswered_queries,
    approve_proposal,
    get_proposals,
    reject_proposal,
)
from core.postgres import get_session as _pg_session
from core import analysis_degradation as analysis_degradation_core
from core import reference_health as reference_health_core
from core.reextractor import enqueue_reextraction, get_jobs as get_reextraction_jobs
from core.schema import (
    AUDIT_ENTITY_DOCUMENT_SHARE,
    AUDIT_ENTITY_MATERIAL,
    AUDIT_ENTITY_URL_FETCH_DOMAIN,
    AUDIT_ENTITY_USER_ACCOUNT,
    AUDIT_ENTITY_VISIBILITY,
)
from core.schema_registry import (
    add_ontology_type,
    add_predicate,
    get_ontology_types,
    get_predicates,
)
from core.status import projector as status_projector
# URL指定による教材取得（migration 070）: 許可リスト CRUD と SSRF ガード付き
# ダウンローダの正本。API 層は例外型を HTTP ステータスへ写像するだけ。
from core import url_fetch
from core.status import schema as status_schema
from core.storage import get_storage_client
# 教材図（teaching_figure_studio_design.md §3.1）: course_id への FK を持たないため、
# コース物理削除の全経路で明示削除する（delete_material の巻き添え削除・delete_course）。
from core.teaching_figures import store as _teaching_figures_store
# 教材の物理削除は core 側の削除経路（V層スイーパと共用）に委譲する。
# HTTP 層に残るのは所有者確認・確認名照合・監査・V層 teardown・MinIO の後始末だけ
# （知識オブジェクト層 設計書 §8.1 = KO9）。
from core.versioning.deletion import _purge_document
from core.versioning.schema import DEFAULT_GRACE_DAYS
# 画像パイプライン §7: 図画像 API は theory_components.py の
# _ensure_document_viewable（document_id は UUID / material_id 両対応）を必ず通す。
from routes.theory_components import _ensure_document_viewable

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["Admin"])

# --- 研究者ロール（docs/features/researcher_role_design.md） -------------------------------
#: RC-O2: 「公開」を選べるのは教える権能を持つ人だけ。
_PUBLIC_VISIBILITY_DENIED_DETAIL = (
    "論文を全員に公開する操作は教員のアカウントで行います。本人のみ・グループへの共有は選べます。"
)
#: §12: 教える権能を持たないアカウントの取り込みの日次上限（本人キー・in-memory）。
_researcher_upload_gate = CostGate()
_RESEARCHER_UPLOAD_QUOTA_MESSAGE = (
    "本日の論文の取り込み回数の上限に達しました。明日以降にもう一度お試しください。"
)


def consume_researcher_upload_quota(current_user: dict, *, count: int = 1) -> None:
    """教える権能を持たない人（研究者）の取り込みを日次上限に数える（教員・管理者は数えない）。"""
    if _has_capability(current_user, CAP_TEACH):
        return
    limit = int(getattr(get_settings(), "researcher_upload_max_per_day", 10) or 0)
    for _ in range(max(1, int(count or 1))):
        consume_daily_quota(
            _researcher_upload_gate,
            user_id=str(current_user.get("id") or ""),
            limit=limit,
            message=_RESEARCHER_UPLOAD_QUOTA_MESSAGE,
        )


# ---------------------------------------------------------------------------
# オブジェクトスコープの権限ゲート（P0 セキュリティ）
#
# `_require_teacher` が保証するのは「TEACHER 以上であること」だけで、対象オブジェクト
# （document / course）への権限は何も見ていない。ID を直指定するエンドポイントは、
# 副作用（DB 集計・学生名取得・MinIO 読み書き・background task 起動）より **先に**
# ここを通す。不在と権限なしは同一の 404・同一 detail に畳み、外部からオブジェクトの
# 存在を判別させない（fail-closed）。
#
# 判定そのものは再実装しない。権限の正本
#   - document: `services.resolve_document_access()`（UUID / source_path 両対応）
#   - course:   `services.get_editable_course_data()`（owner or editor グループ）
# へ委譲する（ルートごとの独自 SQL で visibility / group / editor 判定を作らない）。
# 流儀は `routes/lecture_studio/_shared.py::_ensure_chunk_editable` /
# `_course_data_for_studio_editable` と同型（SYSTEM_ADMIN のみ明示 bypass）。
#
# 閲覧ゲート（`get_material()` / `routes/theory_components.py::_ensure_document_viewable`）は
# public / viewer / コース経由の閲覧者も通すため、**変更系の認可には使わない**。
# ---------------------------------------------------------------------------

_DOCUMENT_NOT_FOUND_DETAIL = "Document not found"
_COURSE_NOT_FOUND_DETAIL = "Course not found"


def _require_editable_document_or_404(document_ref: str, current_user: dict) -> DocumentAccess:
    """document への編集権限を要求し、解決済みの `DocumentAccess` を返す。

    許可: 所有者 / `object_group_permissions('document', …, 'editor')` のグループ員 /
    SYSTEM_ADMIN。不在・権限なしはどちらも 404（detail も同一）。

    SYSTEM_ADMIN でも `resolve_document_access()` は必ず呼ぶ（canonical な
    `document_id` / `source_path` を得るため。存在しなければ 404）。
    """
    access = resolve_document_access(current_user["id"], document_ref)
    if not access.found:
        raise HTTPException(status_code=404, detail=_DOCUMENT_NOT_FOUND_DETAIL)
    if access.can_edit or current_user.get("role") == ROLE_SYSTEM_ADMIN:
        return access
    raise HTTPException(status_code=404, detail=_DOCUMENT_NOT_FOUND_DETAIL)


def _require_editable_course_or_404(course_id: str, current_user: dict) -> dict:
    """course への編集権限を要求し、HEAD（live working copy）のコースデータを返す。

    許可: 所有者 / `object_group_permissions('course', …, 'editor')` のグループ員 /
    SYSTEM_ADMIN。不在・権限なしはどちらも 404（detail も同一）。
    """
    course_data = get_editable_course_data(current_user["id"], course_id)
    if course_data is None and current_user.get("role") == ROLE_SYSTEM_ADMIN:
        course_data = _fetch_course_data_row(course_id)
    if course_data is None:
        raise HTTPException(status_code=404, detail=_COURSE_NOT_FOUND_DETAIL)
    return course_data


_TEX_ARCHIVE_SUFFIXES = (".tar.gz", ".tgz")


def _uploaded_source_kind(filename: str | None) -> str | None:
    lower = (filename or "").lower()
    if lower.endswith(".pdf"):
        return "pdf"
    if lower.endswith(_TEX_ARCHIVE_SUFFIXES):
        return "tex_archive"
    return None


def _source_object_suffix(filename: str | None, source_kind: str) -> str:
    lower = (filename or "").lower()
    if source_kind == "tex_archive":
        return ".tgz" if lower.endswith(".tgz") else ".tar.gz"
    return ".pdf"


def _source_content_type(source_kind: str) -> str:
    if source_kind == "tex_archive":
        return "application/gzip"
    return "application/pdf"


def _source_title(filename: str | None) -> str:
    name = filename or "document"
    lower = name.lower()
    for suffix in (".tar.gz", ".tgz", ".pdf"):
        if lower.endswith(suffix):
            return name[: -len(suffix)]
    return os.path.splitext(name)[0]


def _word_set(text: str) -> set[str]:
    """テキストを正規化して3文字以上の単語セットを返す。"""
    return {w for w in re.findall(r"[A-Za-z0-9぀-鿿]+", text.lower()) if len(w) >= 3}


def _jaccard(set_a: set[str], set_b: set[str]) -> float:
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


def _normalized_chars(text: str, *, max_chars: int = 20000) -> str:
    """ページ推定用に空白差分を除いた比較文字列へ正規化する。"""
    return re.sub(r"\s+", "", (text or "").replace("\x00", "").lower())[:max_chars]


def _char_ngrams(text: str, *, size: int = 5) -> set[str]:
    normalized = _normalized_chars(text)
    if len(normalized) < size:
        return {normalized} if normalized else set()
    return {normalized[i : i + size] for i in range(len(normalized) - size + 1)}


def _infer_chunk_page_range(
    chunk_text: str,
    pages: list[dict],
    *,
    max_window_pages: int = 3,
    min_score: float = 0.04,
    candidates: list[tuple[int, int, set[str]]] | None = None,
) -> tuple[int | None, int | None, float]:
    """PDFページ本文と既存チャンク本文を照合し、最も近いページ範囲を推定する。"""
    chunk_grams = _char_ngrams(chunk_text)
    if not chunk_grams:
        return None, None, 0.0

    best_start: int | None = None
    best_end: int | None = None
    best_score = 0.0
    if candidates is None:
        candidates = _build_page_window_candidates(pages, max_window_pages=max_window_pages)
    for page_start, page_end, page_grams in candidates:
        score = _jaccard(chunk_grams, page_grams)
        if score > best_score:
            best_score = score
            best_start = page_start
            best_end = page_end

    if best_score < min_score:
        return None, None, best_score
    return best_start, best_end, best_score


def _build_page_window_candidates(
    pages: list[dict],
    *,
    max_window_pages: int = 3,
) -> list[tuple[int, int, set[str]]]:
    """連続ページの候補 n-gram を事前計算する。"""
    candidates: list[tuple[int, int, set[str]]] = []
    page_count = len(pages)
    for start_idx in range(page_count):
        combined_text = ""
        for end_idx in range(start_idx, min(page_count, start_idx + max_window_pages)):
            combined_text = f"{combined_text}\n{pages[end_idx].get('text') or ''}"
            page_grams = _char_ngrams(combined_text)
            if page_grams:
                candidates.append(
                    (
                        int(pages[start_idx]["page"]),
                        int(pages[end_idx]["page"]),
                        page_grams,
                    )
                )
    return candidates


def _backfill_missing_chunk_pages_from_pdf(material_id: str, pdf_bytes: bytes) -> int:
    """ページ情報が欠けている既存チャンクへ、再登録PDFから推定したページ情報を補完する。"""
    pages = extract_pdf_pages(pdf_bytes)
    pages = [page for page in pages if (page.get("text") or "").strip()]
    if not pages:
        return 0
    candidates = _build_page_window_candidates(pages)
    if not candidates:
        return 0

    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id, text
                FROM chunks
                WHERE material_id = :mid
                  AND (page_start IS NULL OR page_end IS NULL)
                ORDER BY chunk_index, id
            """),
            {"mid": material_id},
        ).fetchall()

        updated = 0
        for row in rows:
            page_start, page_end, score = _infer_chunk_page_range(
                row[1] or "",
                pages,
                candidates=candidates,
            )
            if page_start is None or page_end is None:
                logger.debug(
                    "Skipped chunk page backfill: material=%s chunk=%s score=%.3f",
                    material_id,
                    row[0],
                    score,
                )
                continue
            session.execute(
                sa_text("""
                    UPDATE chunks
                    SET page_start = :page_start, page_end = :page_end
                    WHERE id = :chunk_id
                """),
                {
                    "page_start": page_start,
                    "page_end": page_end,
                    "chunk_id": row[0],
                },
            )
            updated += 1

        if updated:
            session.commit()
        return updated
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------


def _validate_models_option(models: dict) -> dict:
    """アップロード/再解析リクエストの ``models`` を fail-closed 検証する
    （M層設計書 §7・M4/M5）。

    許可するキーは ``"pipeline"`` / ``"pipeline.vision"`` /
    ``"pipeline:<stage>"``（stage は ``orchestrator.PIPELINE_STAGES`` に実在する
    もの）のみ。値は ``llm_policy.load_catalog()`` に載っているモデルで、かつ
    現在の provider（``catalog_models()`` が既に絞り込み済み）と一致するものだけ
    許可する。``"pipeline.vision"`` キー（および ``"pipeline:<stage>"`` のうち
    ``orchestrator.VISION_STAGE_NAMES`` に属する vision ステージ = 現状
    ``apparatus_semantics``）は capability に ``"vision"`` を含むモデルのみ許可する。

    カタログ自体が未設定/読めない環境で ``models`` 指定があれば、検証不能なため
    422 で拒否する（架空の候補を許可しない、M4）。``models`` が未指定/空の場合は
    この関数を呼び出し側が呼ばない前提（従来どおり素通り）。
    """
    if not isinstance(models, dict) or not models:
        raise HTTPException(status_code=422, detail="'models' must be a non-empty object")

    catalog = llm_policy.load_catalog()
    if not catalog:
        raise HTTPException(
            status_code=422,
            detail="Model catalog is not configured; cannot validate 'models' selection",
        )

    text_model_ids = {entry.get("id") for entry in llm_policy.catalog_models()}
    vision_model_ids = {
        entry.get("id") for entry in llm_policy.catalog_models(capability="vision")
    }

    validated: dict[str, str] = {}
    for key, value in models.items():
        if not isinstance(key, str) or not key:
            raise HTTPException(status_code=422, detail=f"invalid 'models' key: {key!r}")

        if key == llm_policy.SCENE_PIPELINE_VISION:
            allowed_ids = vision_model_ids
        elif key == llm_policy.SCENE_PIPELINE:
            allowed_ids = text_model_ids
        elif key.startswith("pipeline:"):
            stage_name = key.split(":", 1)[1]
            if stage_name not in PIPELINE_STAGES:
                raise HTTPException(
                    status_code=422,
                    detail=f"unknown pipeline stage in 'models' key: {key!r}",
                )
            allowed_ids = vision_model_ids if stage_name in VISION_STAGE_NAMES else text_model_ids
        else:
            raise HTTPException(status_code=422, detail=f"invalid 'models' key: {key!r}")

        if not isinstance(value, str) or not value.strip():
            raise HTTPException(status_code=422, detail=f"invalid model value for {key!r}")
        model_id = value.strip()
        if model_id not in allowed_ids:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"model {model_id!r} is not available for {key!r} "
                    "(not in catalog, provider mismatch, or missing 'vision' capability)"
                ),
            )
        validated[key] = model_id

    return validated


#: 分野（cartridge_id / atlas domain_key）として受け付ける形。DB 照合の手前で弾く。
_CARTRIDGE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _known_domain_keys() -> set[str]:
    """選べる分野キーの集合（同梱カートリッジ ∪ 骨格を持つ atlas ドメイン）。

    フロントの選択肢（``GET /api/admin/cartridges`` + ``GET /api/admin/atlas/domains``
    の合成）と同じ母集合をサーバ側でも組み立て、UI を経由しない呼び出しにも
    同じ制約を課す（フロントの絞り込みを信頼しない）。
    """
    from core import atlas_store
    from core.cartridges import list_cartridges

    keys: set[str] = set()
    try:
        keys.update(s.cartridge_id for s in list_cartridges() if s.cartridge_id)
    except Exception:  # noqa: BLE001 — カートリッジディレクトリが読めない場合
        logger.warning("cartridge list unavailable while validating 'cartridge_id'", exc_info=True)
    session = _pg_session()
    try:
        for domain in atlas_store.list_domains(session):
            key = str(domain.get("domain_key") or "").strip()
            if key:
                keys.add(key)
    except Exception:  # noqa: BLE001 — DB 不達（list_domains 自体は fail-soft）
        logger.warning("atlas domain list unavailable while validating 'cartridge_id'", exc_info=True)
    finally:
        session.close()
    return keys


def _validate_cartridge_option(value: str | None) -> str | None:
    """分野（cartridge_id）の明示指定を検証する。

    戻り値の意味は ``run_document_pipeline`` の ``cartridge_id`` と同じ:

    - ``None``: 未指定（呼び出し側の既定に委ねる。アップロードでは env → 分野中立）
    - ``""``: 教員が明示的に「指定しない」を選んだ（分野語彙を注入しない）
    - それ以外: 選択肢に実在する分野キー

    選択肢に無いキーは 422（fail-closed）。存在しない分野キーで解析を走らせると
    ``document_analysis_runs.cartridge_id`` に誰も持たない分野が刻まれ、地図・L層
    retrieval の解決が静かに空振りする。
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return ""
    if not _CARTRIDGE_ID_PATTERN.match(text):
        raise HTTPException(status_code=422, detail="分野の指定に使えない文字が含まれています。")
    if text not in _known_domain_keys():
        raise HTTPException(
            status_code=422,
            detail=f"分野 '{text}' は選択肢にありません（分野マップまたはカートリッジが必要です）。",
        )
    return text


#: 生成物の言語（run options ``language``）の語彙。表示ラベルはフロントの select が持つ。
#: 正本はここ（``api/schemas.py`` の lecture_language と同じ ``ja`` / ``en``）。
GENERATION_LANGUAGES = ("ja", "en")


def _validate_language_option(value: str | None) -> str | None:
    """multipart で届く ``language`` を語彙へ畳む（空・未指定は None、語彙外は 422）。"""
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text not in GENERATION_LANGUAGES:
        raise HTTPException(status_code=422, detail="生成する言語は日本語（ja）か英語（en）を指定してください。")
    return text


def _accept_material_source(
    *,
    source_bytes: bytes,
    filename: str | None,
    source_kind: str,
    analyze_images: bool,
    models_option: dict | None,
    current_user: dict,
    source_url: str | None = None,
    cartridge_id: str | None = None,
    language: str | None = None,
    license_fact=None,
) -> dict:
    """教材ソース（実バイト）を受理して解析パイプラインを起動する共通処理。

    ``license_fact``（migration 113 / paper_license_design.md）: arXiv に確かめたライセンスの
    事実（``core.paper_discovery.license.LicenseFact``）。あれば論文の行と同じ INSERT で
    記帳する。``None`` は未確認（列は NULL のまま・後付けで埋まる）。

    ``upload_material``（multipart アップロード）と ``upload_material_from_url``
    （URL 指定取得）の**後半**を共有する。両者の違いは「バイト列をどこから得るか」
    だけなので、MinIO 保存 → ``documents`` INSERT → background task 登録 →
    処理スレッド起動 → レスポンス組立を1箇所に集約する。

    レスポンス形は既存のアップロード API と**完全に同一**（フロントの分岐を増やさない）。

    ``source_url``（migration 071 / 論文ディスカバリー層 PD5）: URL 経由で取得した
    場合の出所 URL。``documents.source_url`` に保存し、arXiv 候補一覧の「取り込み済み」
    判定（``core.paper_discovery.search.ingested_arxiv_ids``）の**読み時導出**の材料に
    する。multipart アップロードは ``None`` のまま（出所 URL が存在しないため、
    重複判定できないことを偽装しない — 設計書 §8）。

    ``cartridge_id``（分野）: 教員が入口で選んだ分野。``None`` は未指定
    （``run_document_pipeline`` が env → 分野中立の順で決める）、``""`` は
    「指定しない」の明示選択。値は既存列 ``document_analysis_runs.cartridge_id``
    に入るだけで、新しい列・テーブルは要らない。
    """
    import datetime

    material_id = str(uuid.uuid4())[:12]
    object_suffix = _source_object_suffix(filename, source_kind)
    source_object_name = f"uploads/{material_id}{object_suffix}"
    doc_id = uuid.uuid4()
    task_id = str(uuid.uuid4())[:12]
    now = datetime.datetime.utcnow().isoformat()

    try:
        get_storage_client().upload_bytes(
            "raw-papers",
            source_object_name,
            source_bytes,
            content_type=_source_content_type(source_kind),
        )
    except Exception:
        logger.exception("Failed to store uploaded source for material %s", material_id)
        raise HTTPException(status_code=500, detail="Source storage failed")

    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO documents (id, title, filename, status, uploaded_by, doc_type, source_path, source_url,
                                       license_url, license_checked_at, license_arxiv_id)
                VALUES (:id, :title, :filename, 'uploaded', CAST(:uploaded_by AS uuid), 'textbook', :material_id, :source_url,
                        :license_url, CASE WHEN :license_checked THEN now() ELSE NULL END, :license_arxiv_id)
            """),
            {
                "id": doc_id,
                "title": _source_title(filename),
                "filename": filename,
                "uploaded_by": current_user["id"],
                "material_id": material_id,
                "source_url": (source_url or None),
                "license_url": (license_fact.license_url if license_fact is not None else None),
                "license_checked": license_fact is not None,
                "license_arxiv_id": (license_fact.arxiv_id if license_fact is not None else None),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    create_background_task(task_id, "material_processing", current_user["id"])

    upload_options: dict = {"analyze_images": bool(analyze_images)}
    if models_option:
        upload_options["models"] = models_option
    # 生成物の言語（run 単位・``ja`` / ``en``）。未指定はキー自体を入れない
    # （orchestrator は env → 既定の順で決める。値の検証は入口の Literal / _validate_language_option）。
    if language:
        upload_options["language"] = language

    thread = threading.Thread(
        target=process_material_background,
        args=(material_id, str(doc_id), filename, source_bytes, task_id, cartridge_id, source_kind),
        kwargs={"options": upload_options, "user_id": str(current_user["id"])},
        daemon=True,
    )
    thread.start()

    logger.info(
        "Material upload accepted: %s (%s) task=%s by user=%s analyze_images=%s models=%s cartridge=%s",
        material_id, filename, task_id, current_user["id"], analyze_images, bool(models_option),
        (cartridge_id if cartridge_id else ("(指定しない)" if cartridge_id == "" else "(未指定)")),
    )

    return {
        "task_id": task_id,
        "material_id": material_id,
        "filename": filename,
        "title": _source_title(filename),
        "source_kind": source_kind,
        "status": "pending",
        "uploaded_at": now,
        "analyze_images": bool(analyze_images),
    }


@router.post("/materials/upload", status_code=202)
def upload_material(
    file: UploadFile = File(...),
    analyze_images: bool = Form(False),
    models: str | None = Form(None),
    cartridge_id: str | None = Form(None),
    language: str | None = Form(None),
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """PDF/TeX教材をアップロードし、バックグラウンドでグラフ化処理を開始する。

    即座に task_id を返却し、処理完了はポーリングで確認する。

    ``analyze_images``（画像パイプライン §3）: True のとき ``apparatus_semantics``
    ステージ（vision LLM による装置図同定）が有効になる。既定 off（原則6:
    コスト fail-closed）。``figure_image_extraction``（非LLM の図画像抽出）は
    このフラグに関係なく常時実行される（決定 0-4-2）。

    ``models``（M層設計書 §7・Phase 2）: JSON 文字列でエンコードされた
    ``{"pipeline": "gpt-5.4-mini", "pipeline.vision": "gpt-4o", ...}`` 形式の
    run 単位モデル上書き。未指定/空文字は従来どおり素通り（options に
    ``models`` キーを含めない）。指定時は ``_validate_models_option`` で
    fail-closed 検証し、``document_analysis_runs.options.models`` に保存する。

    ``cartridge_id``（分野・提案 C1）: この教材をどの分野として解析するか。
    未指定/空は「指定しない」= 分野固有の語彙・検証を注入しない**分野中立の解析**
    （A層 agent は cartridge なしで単独動作する）。必須入力にしない（原則12）。
    選択肢に無いキーは 422（``_validate_cartridge_option``）。値は既存列
    ``document_analysis_runs.cartridge_id`` に入る（migration 不要）。
    """
    source_kind = _uploaded_source_kind(file.filename)
    if source_kind is None:
        raise HTTPException(status_code=400, detail="Only PDF files or TeX .tar.gz archives are accepted")

    models_option: dict | None = None
    if models:
        try:
            parsed_models = json.loads(models)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="'models' must be a JSON object") from exc
        if not isinstance(parsed_models, dict):
            raise HTTPException(status_code=422, detail="'models' must be a JSON object")
        if parsed_models:
            models_option = _validate_models_option(parsed_models)

    # 分野（提案 C1）: 未指定/空は None に畳む（アップロードは継承元が無いので
    # 「未指定」と「指定しない」を区別する必要がなく、env 既定の余地を残す）。
    cartridge_option = _validate_cartridge_option(cartridge_id) or None
    # 生成物の言語（run 単位）。未指定は env → 既定（原則12: 必須入力にしない）。
    language_option = _validate_language_option(language)

    source_bytes = file.file.read()
    if len(source_bytes) == 0:
        raise HTTPException(status_code=400, detail="Empty file")

    consume_researcher_upload_quota(current_user)
    return _accept_material_source(
        source_bytes=source_bytes,
        filename=file.filename,
        source_kind=source_kind,
        analyze_images=analyze_images,
        models_option=models_option,
        current_user=current_user,
        cartridge_id=cartridge_option,
        language=language_option,
    )


# ---------------------------------------------------------------------------
# URL指定による教材取得（migration 070）
#
# サーバ側から任意の URL を取得する経路は SSRF の入口になるため、取得先ドメインを
# SYSTEM_ADMIN が管理する許可リスト（`url_fetch_domains`）で制限する。**初期状態は
# 空 = 機能無効**（fail-closed）。取得そのもの（scheme 検査・許可リスト照合・
# 名前解決結果の IP 検査・手動リダイレクト追跡・サイズ上限・マジックバイトによる
# 形式判定）は `core/url_fetch.py` が正本で、ここは権限・監査・HTTP 写像だけを担う。
# ---------------------------------------------------------------------------


class UrlFetchDomainCreateRequest(BaseModel):
    """許可ドメインの登録リクエスト。値は `normalize_domain` で正規化して保存する。"""

    domain: str


class UploadFromUrlRequest(BaseModel):
    """URL指定による教材取得のリクエスト。

    ``analyze_images`` / ``models`` / ``cartridge_id``（分野）の意味は
    ``upload_material`` と同一（画像パイプライン §3 / M層設計書 §7 / 提案 C1）。
    """

    url: str
    analyze_images: bool = False
    models: dict[str, str] | None = None
    cartridge_id: str | None = None
    #: arXiv の論文 URL のときだけ効く取得形式（``tex`` / ``pdf``）。空・未指定は
    #: URL のパスが示す形式 → 既定（TeX）の順。arXiv 以外の URL では無視する。
    source_format: str = ""
    #: 生成物の言語（``ja`` / ``en``。``None`` = 指定なし → env → 既定）。
    language: Literal["ja", "en"] | None = None


@router.get("/url-fetch-domains")
def list_url_fetch_domains(current_user: dict = Depends(_require_teacher)) -> dict:
    """取得先ドメインの許可リストを返す（TEACHER 以上）。

    教員は「どのドメインなら URL 取得が使えるか」を知る必要があるため参照は
    TEACHER 以上。**変更は SYSTEM_ADMIN のみ**（下の2エンドポイント）。
    """
    session = _pg_session()
    try:
        domains = url_fetch.list_url_fetch_domains(session)
    finally:
        session.close()
    return {"domains": domains}


@router.post("/url-fetch-domains", status_code=201)
def add_url_fetch_domain(
    body: UrlFetchDomainCreateRequest,
    current_user: dict = Depends(_require_system_admin),
) -> dict:
    """取得先ドメインを許可リストへ登録する（**SYSTEM_ADMIN のみ**）。冪等。"""
    session = _pg_session()
    try:
        try:
            normalized = url_fetch.add_url_fetch_domain(session, body.domain, current_user["id"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"ドメインの形式が正しくありません: {exc}") from exc
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    record_review_event(
        AUDIT_ENTITY_URL_FETCH_DOMAIN, normalized, "", "allowed", current_user["id"],
        {"action": "create", "domain": normalized},
    )
    logger.info(
        "URL fetch domain allowed: %s by user=%s", normalized, current_user["id"],
    )
    return {"domain": normalized}


@router.delete("/url-fetch-domains/{domain}")
def delete_url_fetch_domain(
    domain: str,
    current_user: dict = Depends(_require_system_admin),
) -> dict:
    """取得先ドメインを許可リストから解除する（**SYSTEM_ADMIN のみ**）。"""
    session = _pg_session()
    try:
        removed = url_fetch.remove_url_fetch_domain(session, domain)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    if not removed:
        raise HTTPException(status_code=404, detail="Domain not found")

    record_review_event(
        AUDIT_ENTITY_URL_FETCH_DOMAIN, domain, "allowed", "removed", current_user["id"],
        {"action": "delete", "domain": domain},
    )
    logger.info(
        "URL fetch domain removed: %s by user=%s", domain, current_user["id"],
    )
    return {"domain": domain, "deleted": True}


#: `core/url_fetch.py` の例外型 → HTTP ステータス / 事実文の写像。
#: detail に内部情報（解決した IP・スタックトレース）を載せない。
_URL_FETCH_ERROR_STATUS: dict[type, int] = {
    url_fetch.NoDomainsConfiguredError: 422,
    url_fetch.DomainNotAllowedError: 422,
    url_fetch.PrivateAddressError: 422,
    url_fetch.UnsupportedContentError: 422,
    url_fetch.TooLargeError: 413,
    url_fetch.FetchFailedError: 502,
    # 上流のアクセス制限。本アプリ自身のコスト上限（429）と同じ形にしない（§13）。
    url_fetch.RateLimitedError: 502,
}


@router.post("/materials/upload-from-url", status_code=202)
def upload_material_from_url(
    body: UploadFromUrlRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """URL を指定して教材を取得し、既存のアップロードパイプラインへ流す。

    取得は**リクエスト内同期**（v1）。成功時のレスポンスは
    ``POST /api/admin/materials/upload`` と同形（202）。
    """
    models_option: dict | None = None
    if body.models:
        models_option = _validate_models_option(body.models)
    cartridge_option = _validate_cartridge_option(body.cartridge_id) or None
    source_format_text = str(body.source_format or "").strip()
    source_format: str | None = None
    if source_format_text:
        source_format = pd_schema.normalize_source_format(source_format_text)
        if source_format is None:
            raise HTTPException(
                status_code=422,
                detail="取得する形式は TeX ソース（tex）か PDF（pdf）を指定してください。",
            )

    session = _pg_session()
    try:
        allowed = [row["domain"] for row in url_fetch.list_url_fetch_domains(session)]
    finally:
        session.close()

    # arXiv の論文 URL（abs / pdf / src）は形式を解決して取り直す（TeX 既定・PDF への
    # 同期フォールバック・最大 2 回・429 では 2 回目を取らない）。それ以外の URL は
    # 従来どおり 1 回取得する。方針の正本は api/source_resolution.py。
    try:
        resolved = source_resolution.fetch_url_source(
            body.url, source_format=source_format, allowed_domains=allowed,
        )
    except url_fetch.UrlFetchError as exc:
        status = _URL_FETCH_ERROR_STATUS.get(type(exc), 502)
        logger.info(
            "URL fetch rejected (%s) for user=%s: %s",
            type(exc).__name__, current_user["id"], exc,
        )
        raise HTTPException(status_code=status, detail=str(exc)) from exc

    fetched = resolved.fetched
    consume_researcher_upload_quota(current_user)
    result = _accept_material_source(
        source_bytes=fetched.content,
        filename=fetched.filename,
        source_kind=fetched.source_kind,
        analyze_images=body.analyze_images,
        models_option=models_option,
        current_user=current_user,
        # 実際にバイト列を返した URL を出所として記帳する（arXiv 以外は body.url そのもの）。
        source_url=resolved.source_url,
        license_fact=resolved.license,
        cartridge_id=cartridge_option,
        language=body.language,
    )
    payload = dict(result or {})
    payload["effective_format"] = resolved.effective_format
    payload["fell_back"] = bool(resolved.fell_back)
    return payload


class ReanalyzeRequest(BaseModel):
    """画像パイプライン §3: 再解析時の analyze_images オプション（任意 body）。

    ``None``（未指定）は「前回 run の options を引き継ぐ」。orchestrator の継承分岐
    （options is None → 最新 run の options を再利用）を生かすため、
    ``reanalyze_document`` は ``options=None`` を渡す。明示 true/false のときのみ
    上書きする。かつては未指定でも常に ``{"analyze_images": False}`` を渡していた
    ため継承分岐が到達不能で、画像解析 ON で作った未レビューの AI 図分類
    （suggested_mode / analysis_profile）が再解析のたびに無警告で消えていた。

    ``models``（M層設計書 §7・Phase 2）: run 単位モデル上書き
    （``{"pipeline": "gpt-5.4-mini", ...}``）。``None``（未指定/空）は
    ``analyze_images`` と同じ規則で「前回 run の値を引き継ぐ」。明示指定時は
    ``_validate_models_option`` で fail-closed 検証する。

    ``cartridge_id``（分野・提案 C1）: ``None``（未指定）は「前回 run の分野を
    引き継ぐ」。空文字 ``""`` は「指定しない」への**解除**（分野中立で解析し直す）。
    値は選択肢に実在するキーのみ（``_validate_cartridge_option``、422）。
    ``models`` / ``analyze_images`` と同じ流儀（明示があれば上書き、無ければ継承）。"""
    analyze_images: bool | None = None
    models: dict[str, str] | None = None
    cartridge_id: str | None = None
    #: 生成物の言語（``ja`` / ``en``）。``None`` は前回 run の ``options.language`` を
    #: 引き継ぐ（``models`` / ``analyze_images`` と同じ流儀）。空文字 ``""`` は
    #: 「指定しない」への**解除**（``cartridge_id`` と同じ約束 — 2026-10-01 レビュー m6）。
    language: Literal["ja", "en", ""] | None = None


def _previous_run_options(document_id: str, material_id: str) -> dict:
    """前回 run の ``options`` を best-effort で読む（読めなければ空 dict）。

    orchestrator は ``options`` を wholesale 置換するため、片方だけ明示された再解析でも
    前回値を土台にする必要がある（レビュー指摘 J1）。ここで例外を伝播させると
    「前回値が読めない」だけで再解析自体が 500 になってしまうので fail-open にする
    （その場合は明示された値のみの options になる = 従来挙動）。
    """
    try:
        previous_run = get_latest_analysis_run(document_id=document_id, material_id=material_id)
    except Exception:  # noqa: BLE001 — fail-open（再解析を止めない）
        logger.warning(
            "reanalyze: failed to read previous run options for document=%s", document_id,
            exc_info=True,
        )
        return {}
    return dict((previous_run or {}).get("options") or {})


def _previous_run_cartridge_id(document_id: str, material_id: str) -> str | None:
    """前回 run の分野（``document_analysis_runs.cartridge_id``）を best-effort で読む。

    戻り値は ``run_document_pipeline`` の語彙に合わせる:

    - 前回 run があれば ``str``（NULL の run は ``""`` = 分野中立だった事実）
    - 前回 run が無い・読めない場合は ``None``（未指定 = 呼び出し側の既定に委ねる）

    前回が分野中立だったときに ``None`` を返すと env 既定が復活してしまうため、
    「run はあった」ことと「分野は空だった」ことを区別する（``""`` を返す）。
    """
    try:
        previous_run = get_latest_analysis_run(document_id=document_id, material_id=material_id)
    except Exception:  # noqa: BLE001 — fail-open（再解析を止めない）
        logger.warning(
            "reanalyze: failed to read previous run cartridge for document=%s", document_id,
            exc_info=True,
        )
        return None
    if not previous_run:
        return None
    return str(previous_run.get("cartridge_id") or "")


@router.post("/documents/{document_id}/reanalyze", status_code=202)
def reanalyze_document(
    document_id: str,
    body: ReanalyzeRequest | None = None,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """新Agent Pipeline (issue #226) で document を再解析する。

    保存済み PDF を MinIO から取り出し、process_material_background と同じ
    pipeline をバックグラウンド起動する。旧 course/section/chunk 単位の解析
    エンドポイントの後継。

    ``body.analyze_images``（画像パイプライン §3）: True のとき
    ``apparatus_semantics`` ステージを有効にする。省略（None）時は前回 run の
    options を引き継ぐ（初回解析で ON にした選択が再解析で黙って落ちない）。
    前回 run が無い場合の実効値は orchestrator 側の既定で False
    （明示オプトインのみ有効、原則6）。

    ``body.cartridge_id``（分野・提案 C1）: 省略（None）時は前回 run の
    ``cartridge_id`` を引き継ぐ。空文字は「指定しない」への解除（分野中立で
    解析し直す）。

    権限（P0）: 再解析は成果物を作り直す**変更系**の操作なので、閲覧できるだけ
    （public / viewer / コース経由）では実行させない。document owner / editor
    （SYSTEM_ADMIN は可）を要求し、不在・権限なしはどちらも 404 に畳む。
    MinIO 取得・前回 options 読み出し・background task 起動より先に判定する。
    """
    access = _require_editable_document_or_404(document_id, current_user)
    # 以降はゲートが解決した canonical ID を使う（アクセス判定を二重に解決しない）。
    document_id = access.document_id or document_id
    material_id = access.source_path

    session = _pg_session()
    try:
        row = session.execute(
            sa_text(
                "SELECT title, filename FROM documents "
                "WHERE id = CAST(:id AS uuid) LIMIT 1"
            ),
            {"id": document_id},
        ).fetchone()
    finally:
        session.close()

    filename = (row[1] if row else None) or (row[0] if row else None) or "document.pdf"

    if not material_id:
        raise HTTPException(
            status_code=400,
            detail="Document has no material_id; cannot fetch PDF for reanalysis",
        )

    # 同じ教材の解析がこのプロセスで走っている間は重ねて起動しない（IK-0702）。
    # resume は走行中の run を同じ run id で拾うため、重ねると旧スレッド（前回の分野・
    # オプション）が並走し続け、run 行と LLM 呼び出しに前回の分野が残る。
    with _material_lock:
        _running = (_material_status.get(material_id) or {}).get("status") == "processing"
    if _running:
        raise HTTPException(
            status_code=409,
            detail="この教材の解析が実行中です。完了してから再解析してください。",
        )

    filename_kind = _uploaded_source_kind(filename)
    object_candidates = []
    if filename_kind:
        object_candidates.append(f"uploads/{material_id}{_source_object_suffix(filename, filename_kind)}")
    object_candidates.extend([
        f"uploads/{material_id}.pdf",
        f"uploads/{material_id}.tar.gz",
        f"uploads/{material_id}.tgz",
        filename,
        material_id,
    ])
    storage = get_storage_client()
    source_bytes: bytes | None = None
    source_kind: str | None = filename_kind
    for object_name in object_candidates:
        if not object_name:
            continue
        try:
            source_bytes = storage.get_object("raw-papers", object_name)
            if source_kind is None:
                source_kind = _uploaded_source_kind(object_name) or "pdf"
            break
        except Exception:
            continue
    if source_bytes is None:
        raise HTTPException(status_code=404, detail="Source object not found in MinIO")

    task_id = str(uuid.uuid4())[:12]
    create_background_task(task_id, "document_reanalysis", current_user["id"])

    session = _pg_session()
    try:
        session.execute(
            sa_text(
                "UPDATE documents SET status = 'processing', updated_at = now() "
                "WHERE id = CAST(:id AS uuid)"
            ),
            {"id": document_id},
        )
        session.commit()
    except Exception:
        session.rollback()
    finally:
        session.close()

    # None（body 無し / analyze_images 未指定）は options=None を渡し、orchestrator の
    # 「前回 run の options を引き継ぐ」分岐を生かす。明示 true/false のみ上書きする。
    analyze_images = body.analyze_images if body is not None else None
    models_option: dict | None = None
    if body is not None and body.models:
        models_option = _validate_models_option(body.models)
    language_option = body.language if body is not None else None

    # 分野（提案 C1）: 明示があれば上書き（"" = 「指定しない」への解除）、無ければ
    # 前回 run の分野を引き継ぐ。継承値は env へフォールバックさせない
    # （前回が分野中立だった教材が、再解析で黙って env の分野を着せられない）。
    cartridge_option = (
        _validate_cartridge_option(body.cartridge_id) if body is not None else None
    )
    if cartridge_option is None:
        cartridge_option = _previous_run_cartridge_id(document_id, material_id)

    # orchestrator は options を **wholesale 置換**する（部分マージしない）ため、
    # 片方だけを明示した再解析でも前回 run の options を土台にして組み立てる
    # （レビュー指摘 J1: models 未指定 + analyze_images 明示のとき、前回 run の
    # `options.models` が黙って捨てられ、モーダルが「前回と同じ」と表示しながら
    # 実 run はモデル指定を失っていた。逆方向だけ温存されている非対称も解消する）。
    if models_option is None and analyze_images is None and language_option is None:
        # どちらも未指定: options=None を渡し、orchestrator の「前回 run の options を
        # そのまま引き継ぐ」分岐に委ねる（従来どおり・DB 読み出しも増やさない）。
        options = None
    else:
        options = dict(_previous_run_options(document_id, material_id))
        if analyze_images is not None:
            options["analyze_images"] = bool(analyze_images)
        else:
            options.setdefault("analyze_images", False)
        if models_option is not None:
            options["models"] = models_option
        # models 未指定なら前回 run の `models` はそのまま温存される（コピー済み）。
        if language_option == "":
            # 「指定しない」への解除: 前回 run の言語を持ち越さない（env → 既定で決まる）。
            options.pop("language", None)
        elif language_option is not None:
            options["language"] = language_option
        # language 未指定なら前回 run の `language` はそのまま温存される（コピー済み）。

    thread = threading.Thread(
        target=process_material_background,
        args=(
            material_id, document_id, filename, source_bytes, task_id,
            cartridge_option, source_kind or "pdf",
        ),
        kwargs={"options": options, "user_id": str(current_user["id"])},
        daemon=True,
    )
    thread.start()

    logger.info(
        "Document reanalysis accepted: doc=%s material=%s task=%s by user=%s cartridge=%s",
        document_id, material_id, task_id, current_user["id"],
        (cartridge_option if cartridge_option else
         ("(指定しない)" if cartridge_option == "" else "(未指定)")),
    )
    return {
        "task_id": task_id,
        "document_id": document_id,
        "material_id": material_id,
        "status": "pending",
    }


# Tier3-16: list_materials / get_material の status 合成を core/status/projector.py に委譲する。
# projector の6値語彙 (uploaded/chunking/analyzing/analyzed/analysis_failed/unknown) のうち、
# 実際に run が存在し running/failed/completed のいずれかであるときにのみ生まれる3状態だけを
# legacy 4値語彙 (uploaded/processing/completed/failed) へマップする。
# uploaded/chunking/unknown は意図的にマップしない（None を返す）: これらは
# 「run が無い」または「run が pending」のときにしか生まれず、その場合は現行どおり
# 上書きしない（documents.status の生値 or アップロード直後のメモリ上書き値を維持する）。
_LEGACY_MATERIAL_STATUS_OVERRIDE = {
    status_schema.MATERIAL_STATE_ANALYZING: "processing",
    status_schema.MATERIAL_STATE_ANALYZED: "completed",
    status_schema.MATERIAL_STATE_ANALYSIS_FAILED: "failed",
}


def _legacy_material_status(mstatus: status_schema.MaterialStatus) -> str | None:
    """projector の MaterialStatus を admin API のレガシー4値語彙へ変換する。

    None を返す場合、呼び出し側は既存の status（documents.status の生値 or
    アップロード直後のメモリ上書き値）をそのまま使う。
    """
    return _LEGACY_MATERIAL_STATUS_OVERRIDE.get(mstatus.state)


def _material_reference_health(stage_outputs: dict | None) -> dict:
    """run の ``stage_outputs.reference_health`` から教材行用の投影を作る（P4-3 / T-3）。

    行に出すのは ``status`` と ``checked_at`` **だけ**。事実文の一覧・切れている参照の
    列挙・件数は詳細 API（``GET /api/admin/documents/{id}/reference-health``）の責務で、
    一覧行には出さない。事実が無ければ「未確認」（検査していないことを偽装しない）。
    """
    snapshot = (stage_outputs or {}).get("reference_health")
    if not isinstance(snapshot, dict):
        return {"status": reference_health_core.STATUS_UNCHECKED}
    # 2026-09-19 以前の「参照の切れはありません。」は検査対象が 6 種しか無かった頃の
    # 記録で、層が空でも ok と言っていた。詳細 API と同じく再検査対象＝未確認として
    # 出す（旧 ok を根拠に「壊れていない」と読ませない。再解析か「再確認」で更新される）。
    facts = snapshot.get("facts")
    if isinstance(facts, (list, tuple)) and reference_health_core.LEGACY_FACT_OK in facts:
        return {"status": reference_health_core.STATUS_UNCHECKED}
    status = str(snapshot.get("status") or "").strip()
    if status not in (
        reference_health_core.STATUS_OK,
        reference_health_core.STATUS_BROKEN,
        reference_health_core.STATUS_UNCHECKED,
    ):
        status = reference_health_core.STATUS_UNCHECKED
    projected: dict = {"status": status}
    checked_at = str(snapshot.get("checked_at") or "").strip()
    if checked_at:
        projected["checked_at"] = checked_at
    return projected


def _material_analysis_degradation(stage_outputs: dict | None) -> dict:
    """run の ``stage_outputs`` から教材行用の縮退の投影 ``{status, facts}`` を作る（IK-0715）。

    完了時に orchestrator が書いた ``stage_outputs.analysis_degradation`` を優先し、
    それが無い旧 run でも ``llm_failures`` / ``component_assembly`` の完了ペイロードから
    縮退が見つかれば ``degraded``。何も確かめられなければ ``unchecked``（行には出さない）。
    判定は ``core.analysis_degradation`` の 1 関数だけが持つ（面ごとに判定を書かない）。
    """
    summary = analysis_degradation_core.summarize_run_degradation(stage_outputs or {})
    return analysis_degradation_core.public_view(summary)


def _material_visibility_clauses(user_groups: list, params: dict) -> tuple[str, str, str]:
    """教材一覧・詳細（list_materials / get_material）が共有する可視性の 3 条件。

    返すのは ``(group_clause, course_mat_clause, doc_perm_clause)``。グループのプレースホルダ
    （``:g_{i}``）は ``params`` に足す。コース経由の開示は ``sources[].material_id`` が
    source_path 形でも documents.id（UUID）形でも同じ教材に効かせる
    （``services.list_visible_document_ids`` と同じ両形の意味論・IK-0550）。
    """
    if not user_groups:
        return "FALSE", "FALSE", "FALSE"
    gph = ", ".join(f"CAST(:g_{i} AS uuid)" for i in range(len(user_groups)))
    for i, gid in enumerate(user_groups):
        params[f"g_{i}"] = gid
    group_clause = f"(d.visibility = 'group' AND d.group_id IN ({gph}))"
    course_source_refs = f"""
        SELECT (jsonb_array_elements(lc.data->'sources')->>'material_id')
        FROM learning_courses lc
        JOIN object_group_permissions cgp
            ON cgp.object_type = 'course' AND cgp.object_id = lc.id
        JOIN group_members gm ON gm.group_id = cgp.group_id
        WHERE gm.user_id = CAST(:user_id AS uuid)
          AND cgp.group_id IN ({gph})
          AND cgp.permission IN ('viewer', 'editor')
          AND lc.data IS NOT NULL
          AND jsonb_typeof(lc.data->'sources') = 'array'
    """
    course_mat_clause = (
        f"(d.source_path IN ({course_source_refs}) OR d.id::text IN ({course_source_refs}))"
    )
    # migration 044: 解析成果をグループへ直接共有（object_group_permissions object_type='document' 経由）
    doc_perm_clause = f"""
        d.id::text IN (
            SELECT dgp.object_id
            FROM object_group_permissions dgp
            JOIN group_members gm ON gm.group_id = dgp.group_id
            WHERE dgp.object_type = 'document'
              AND gm.user_id = CAST(:user_id AS uuid)
              AND dgp.group_id IN ({gph})
              AND dgp.permission IN ('viewer', 'editor')
        )
    """
    return group_clause, course_mat_clause, doc_perm_clause


def _material_role_fields(record, current_user: dict) -> dict:
    """教材一覧の行の役割（IK-0974）。判定は ``user_can_edit_document`` と同じ条件
    （所有者 / document の editor 共有 / SYSTEM_ADMIN は台帳の記帳と同じく編集可）を一括で読む。
    行が古い形（列が無い）なら何も足さない（fail-soft）。
    """
    try:
        is_owner = bool(record[13])
        is_editor = bool(record[14])
        owner_name = str(record[15] or "").strip()
    except (IndexError, TypeError):
        return {}
    if is_owner:
        role = "owner"
    elif is_editor or current_user.get("role") == ROLE_SYSTEM_ADMIN:
        role = "editor"
    else:
        role = "viewer"
    out = {"role": role, "role_label": MATERIAL_ROLE_LABELS.get(role, "")}
    if role == "viewer":
        out["edit_request_note"] = (
            MATERIAL_EDIT_REQUEST_TEMPLATE.format(owner=owner_name)
            if owner_name else MATERIAL_EDIT_REQUEST_UNKNOWN
        )
    return out


@router.get("/materials", response_model=list[MaterialOut])
def list_materials(
    include: str | None = None,
    current_user: dict = Depends(_require_teacher),
) -> list[MaterialOut]:
    """アップロード済み教材の一覧を返す。

    Issue #128: 「自分がアップロードしたもの」に加え、以下を含める。
    - visibility='public' の教材
    - visibility='group' かつ自分の参加グループで共有された教材
    - 自分が editor/viewer 権限を持つコースで参照されている教材
      （object_group_permissions object_type='course' 経由）

    ``include=summary`` を指定すると、教材選択UI向けにサマリ情報
    （主要 theory component 名・件数・文書構造の見出し・コース作成済みか）を
    既存テーブルから追加集約して返す。指定しない場合の挙動は従来どおり。
    """
    want_summary = bool(include and "summary" in include)
    user_groups = get_user_group_ids(current_user["id"])

    params: dict = {"user_id": current_user["id"]}
    group_clause, course_mat_clause, doc_perm_clause = _material_visibility_clauses(
        user_groups, params
    )

    session = _pg_session()
    try:
        records = session.execute(
            sa_text(f"""
                SELECT d.source_path, d.filename, d.title, d.status, d.created_at, d.knowledge_graph,
                       COALESCE(d.visibility, 'private'), d.group_id,
                       COALESCE(d.chunk_count, cs.chunk_count, 0) AS chunk_count,
                       d.id::text AS document_id,
                       COALESCE(d.authors, '{{}}') AS authors, d.year, d.doc_type,
                       (d.uploaded_by = CAST(:user_id AS uuid)) AS is_owner,
                       EXISTS (
                           SELECT 1 FROM object_group_permissions rp
                           JOIN group_members rgm ON rgm.group_id = rp.group_id
                           WHERE rp.object_type = 'document' AND rp.permission = 'editor'
                             AND rp.object_id = d.id::text
                             AND rgm.user_id = CAST(:user_id AS uuid)
                       ) AS is_editor,
                       COALESCE(NULLIF(BTRIM(owner_u.profile_name), ''), '') AS owner_name,
                       d.license_url, d.license_checked_at
                FROM documents d
                LEFT JOIN users owner_u ON owner_u.id = d.uploaded_by
                LEFT JOIN (
                    SELECT material_id, COUNT(*) AS chunk_count
                    FROM chunks
                    GROUP BY material_id
                ) cs ON cs.material_id = d.source_path
                WHERE d.filename IS NOT NULL
                  AND (
                      d.uploaded_by = CAST(:user_id AS uuid)
                      OR d.visibility = 'public'
                      OR {group_clause}
                      OR {course_mat_clause}
                      OR {doc_perm_clause}
                  )
                ORDER BY d.created_at DESC
            """),
            params,
        ).fetchall()

        material_ids = [r[0] for r in records if r[0]]
        # NOTE: ここは**進捗表示**のための最新 run（status / current_stage /
        # error_message / projector の status 合成）。走行中・失敗中の run も見たい
        # 用途なので、意図的に latest ポリシのまま（C-8 の「成果物は採用 run」とは
        # 別の軸）。成果物（document_structure）は下の adopted_structures で別に引く。
        latest_runs: dict[str, dict] = {}
        if material_ids:
            run_params = {f"mid_{i}": mid for i, mid in enumerate(material_ids)}
            run_placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
            run_rows = session.execute(
                sa_text(
                    f"""
                    SELECT DISTINCT ON (material_id)
                           id::text AS id, material_id, status, current_stage, error_message,
                           stage_outputs, options, cartridge_id, updated_at, completed_at
                    FROM document_analysis_runs
                    WHERE material_id IN ({run_placeholders})
                    ORDER BY material_id, created_at DESC
                    """
                ),
                run_params,
            ).mappings().all()
            latest_runs = {row["material_id"]: dict(row) for row in run_rows}

        # --- サマリ集約（?include=summary のときのみ）---------------------
        # 教材選択UI向け。すべて既存テーブルからの読み取りで、A層は非改変。
        components_by_mid: dict[str, list[str]] = {}
        # material_id -> document_structure artifact（**採用 run** から。C-8）
        adopted_structures: dict[str, dict] = {}
        # material_id -> 学ぶ単位が教える言葉（claim_concept_grounding_design.md §8 / 案 E）。
        unit_terms_by_mid: dict[str, list[str]] = {}
        materials_with_course: set[str] = set()
        if want_summary and records:
            uuid_to_mid = {r[9]: r[0] for r in records if r[9]}
            doc_uuids = [u for u in uuid_to_mid if u]
            if doc_uuids:
                # 学ぶ単位（Phase 2）の teaches から分野の言葉を読む。記号は除いてある。
                for doc_uuid, terms in unit_concept_terms_by_document(session, doc_uuids).items():
                    mid_for_uuid = uuid_to_mid.get(doc_uuid)
                    if mid_for_uuid and terms:
                        unit_terms_by_mid[mid_for_uuid] = terms
                # migration 080 以降 theory_components.document_id は uuid。
                uuid_ph = ", ".join(f"CAST(:u_{i} AS uuid)" for i in range(len(doc_uuids)))
                uuid_params = {f"u_{i}": u for i, u in enumerate(doc_uuids)}
                comp_rows = session.execute(
                    sa_text(
                        f"""
                        SELECT document_id::text, name
                        FROM theory_components_live
                        WHERE document_id IN ({uuid_ph}) AND name IS NOT NULL
                        ORDER BY document_id,
                            CASE review_status WHEN 'teacher_reviewed' THEN 0 ELSE 1 END,
                            CASE maturity_level
                                WHEN 'peer_reviewed' THEN 0 WHEN 'textbook' THEN 1
                                WHEN 'paper_claim' THEN 2 ELSE 3 END
                        """
                    ),
                    uuid_params,
                ).fetchall()
                for uid, name in comp_rows:
                    mid = uuid_to_mid.get(uid)
                    if mid:
                        components_by_mid.setdefault(mid, []).append(name)

                # 見出しの出所は**成果物**なので採用 run から読む（C-8）。
                # 進捗表示の latest_runs とは run が違い得る（走行中の再解析中でも
                # 一覧には採用済みの構造が出る）。
                for doc_uuid, entry in resolve_artifact_runs(
                    session, doc_uuids, stages=("document_structure",)
                ).items():
                    stage_outputs = entry.get("stage_outputs") or {}
                    structure = (stage_outputs.get("_artifacts") or {}).get("document_structure")
                    mid = uuid_to_mid.get(doc_uuid)
                    if mid and isinstance(structure, dict):
                        adopted_structures[mid] = structure

            # 自分がこの教材からコースを作成済みか（コース未作成リスト用）
            course_mid_rows = session.execute(
                sa_text(
                    """
                    SELECT DISTINCT (jsonb_array_elements(lc.data->'sources')->>'material_id') AS mid
                    FROM learning_courses lc
                    WHERE lc.user_id = CAST(:user_id AS uuid)
                      AND lc.data IS NOT NULL
                      AND jsonb_typeof(lc.data->'sources') = 'array'
                    """
                ),
                {"user_id": current_user["id"]},
            ).fetchall()
            materials_with_course = {row[0] for row in course_mid_rows if row[0]}
    finally:
        session.close()

    # MinIO に元ソースが存在する教材のIDセットを一括取得
    existing_pdf_ids: set[str] = set()
    try:
        for obj_name in get_storage_client().list_objects("raw-papers", "uploads/"):
            if obj_name.endswith(".pdf"):
                existing_pdf_ids.add(obj_name[len("uploads/"):-len(".pdf")])
            elif obj_name.endswith(".tar.gz"):
                existing_pdf_ids.add(obj_name[len("uploads/"):-len(".tar.gz")])
            elif obj_name.endswith(".tgz"):
                existing_pdf_ids.add(obj_name[len("uploads/"):-len(".tgz")])
    except Exception:
        pass  # MinIO 不達の場合は全件 has_pdf=False のまま

    materials = []
    for r in records:
        mid = r[0] or ""
        kg = r[5] if r[5] else None

        status = r[3] or "uploaded"
        with _material_lock:
            if mid in _material_status:
                status = _material_status[mid].get("status", status)

        run = latest_runs.get(mid)
        run_data = run or {}
        stage_outputs = run_data.get("stage_outputs") or {}
        current_stage = run_data.get("current_stage")
        stage_info = stage_outputs.get(current_stage) if current_stage else None
        if not isinstance(stage_info, dict):
            stage_info = {}

        # 参照の健全性（knowledge_transfer_design.md §6 / P4-3）。
        # 最新 run に残った**検査時点の事実**から状態と時刻だけを投影する（facts /
        # details は行に出さない = T-3）。run が無い / 事実が無い教材は「未確認」。
        reference_health = _material_reference_health(stage_outputs)
        # 解析の縮退（IK-0715）: AI の応答が得られず決定論の代替で作られた段の事実。
        analysis_degradation = _material_analysis_degradation(stage_outputs)

        # Tier3-16: run の有無・状態からの status 合成は projector に一本化する
        # （get_material と同一ロジック。一覧と詳細の status を一致させる）。
        mstatus = status_projector.derive_material_status(
            document_id=r[9], material_id=mid, doc_status=r[3],
            chunk_count=r[8], doc_updated_at=None, run=run,
        )
        legacy_status = _legacy_material_status(mstatus)
        if legacy_status is not None:
            status = legacy_status

        completed_at = run_data.get("completed_at")
        analyzed_at = (
            completed_at.isoformat()
            if completed_at is not None and status == "completed"
            else None
        )

        # メタデータ（authors / year / doc_type は常時付与）
        authors = list(r[10]) if r[10] else []
        year = r[11]
        doc_type = r[12]

        # サマリ（?include=summary のときのみ）
        component_names: list[str] = []
        top_concepts: list[str] = []
        section_outline: list[str] = []
        has_course = False
        if want_summary:
            component_names = components_by_mid.get(mid, [])
            has_course = mid in materials_with_course
            # 概念名の供給（claim_concept_grounding_design.md §8 / 案 E）。
            # ①学ぶ単位（Phase 2）の teaches が教える分野の言葉を先に並べる
            # ②legacy knowledge_graph の概念名で補う
            # いずれも記号（P0-3）は出さない。件数の上限は従来のまま増やさない。
            top_concepts.extend(unit_terms_by_mid.get(mid, []))
            if isinstance(kg, dict):
                for c in (kg.get("concepts") or [])[:8]:
                    name = c.get("name") if isinstance(c, dict) else str(c)
                    name = str(name or "").strip()
                    if not name or is_symbol_concept_name(name):
                        continue
                    if name not in top_concepts:
                        top_concepts.append(name)
            # 文書構造の見出し（採用 run の成果物。C-8）
            doc_structure = adopted_structures.get(mid)
            if isinstance(doc_structure, dict):
                struct_sections = doc_structure.get("sections") or doc_structure.get("blocks") or []
                for sec in struct_sections[:12]:
                    if not isinstance(sec, dict):
                        continue
                    sec_title = sec.get("title") or sec.get("heading") or sec.get("label")
                    if sec_title:
                        section_outline.append(str(sec_title))

        uploaded_at = r[4].isoformat() if r[4] else ""
        role_fields = _material_role_fields(r, current_user)
        materials.append(MaterialOut(
            material_id=mid,
            document_id=r[9],
            filename=r[1] or "",
            title=r[2] or "",
            status=status,
            uploaded_at=uploaded_at,
            chunk_count=int(r[8] or 0),
            knowledge_graph=kg,
            visibility=r[6] or "private",
            group_id=str(r[7]) if r[7] else None,
            has_pdf=mid in existing_pdf_ids,
            analysis_stage=current_stage,
            analysis_progress=stage_info.get("progress"),
            analysis_processed=stage_info.get("processed"),
            analysis_total=stage_info.get("total"),
            analysis_error=run_data.get("error_message") or None,
            # 最新 run の options（JSONB）。run が無ければ None（フロント契約: analysis_options）。
            analysis_options=(run_data.get("options") if run else None),
            # 最新 run の分野（提案 C1）。run が無ければ None（未解析）、run はあるが
            # 分野中立で解析した場合は ""（「指定しない」で走った事実を偽装しない）。
            analysis_cartridge_id=(
                str(run_data.get("cartridge_id") or "") if run else None
            ),
            reference_health=reference_health,
            analysis_degradation=analysis_degradation,
            **role_fields,
            authors=authors,
            year=year,
            doc_type=doc_type,
            analyzed_at=analyzed_at,
            component_count=(len(component_names) if want_summary else None),
            top_components=component_names[:6],
            top_concepts=top_concepts[:6],
            section_outline=section_outline,
            has_course=has_course,
            format_label=_material_format_label(r[1]),
            license=_material_license(r, 16),
        ))

    return materials



def _material_has_source_object(material_id: str) -> bool:
    """原本（PDF / TeX 束）が MinIO にあるか。一覧側の existing_pdf_ids と同じ判定を 1 件に絞って行う。

    MinIO 不達は False（一覧と同じ縮退）。
    """
    if not material_id:
        return False
    try:
        for obj_name in get_storage_client().list_objects("raw-papers", f"uploads/{material_id}"):
            if obj_name in (f"uploads/{material_id}.pdf", f"uploads/{material_id}.tar.gz", f"uploads/{material_id}.tgz"):
                return True
    except Exception:  # noqa: BLE001 — 一覧側と同じく MinIO 不達は has_pdf=False
        return False
    return False


@router.get("/materials/{material_id}", response_model=MaterialOut)
def get_material(
    material_id: str,
    current_user: dict = Depends(_require_teacher),
) -> MaterialOut:
    """教材の詳細情報（ナレッジグラフ含む）を返す。

    Issue #128: list_materials と同じアクセスポリシーで判定する。
    """
    user_groups = get_user_group_ids(current_user["id"])

    params: dict = {"user_id": current_user["id"], "material_id": material_id}
    group_clause, course_mat_clause, doc_perm_clause = _material_visibility_clauses(
        user_groups, params
    )

    session = _pg_session()
    try:
        # 教材一覧の document_id（UUID）でも開けるよう、両形の突き合わせは core/document_refs に
        # 委ね（IK-0550・第 15 周 te-04 seq25: 一覧の ID で詳細が 404 になった）、可視性の判定は
        # 解決した documents.id 1 行に対して行う。
        resolved = _document_refs.resolve_document_row(session, material_id)
        record = None
        if resolved:
            params["document_id"] = resolved["document_id"]
            record = session.execute(
                sa_text(f"""
                    SELECT d.source_path, d.filename, d.title, d.status, d.created_at, d.knowledge_graph,
                           COALESCE(d.visibility, 'private'), d.group_id,
                           COALESCE(d.chunk_count, cs.chunk_count, 0) AS chunk_count,
                           d.id::text AS document_id,
                           d.license_url, d.license_checked_at
                    FROM documents d
                    LEFT JOIN (
                        SELECT material_id, COUNT(*) AS chunk_count
                        FROM chunks
                        GROUP BY material_id
                    ) cs ON cs.material_id = d.source_path
                    WHERE d.id = CAST(:document_id AS uuid)
                      AND (
                          d.uploaded_by = CAST(:user_id AS uuid)
                          OR d.visibility = 'public'
                          OR {group_clause}
                          OR {course_mat_clause}
                          OR {doc_perm_clause}
                      )
                    LIMIT 1
                """),
                params,
            ).fetchone()
        # 以降は material_id（source_path）に揃える（_material_status のキー・応答の形は不変）。
        if record and record[0]:
            material_id = str(record[0])
        # Tier3-16: list_materials と同じ projector 導出で run を反映する
        # （従来 get_material は run を一切見ておらず、一覧と詳細の status が
        # 食い違うバグがあった。同一セッション内で1回だけ追加で投影する）。
        mstatus = status_projector.project_material_status(session, material_id) if record else None
    finally:
        session.close()

    if not record:
        raise HTTPException(
            status_code=404,
            detail="指定された教材が見つからないか、閲覧できる教材ではありません。",
        )

    kg = record[5] if record[5] else None

    status = record[3] or "uploaded"
    with _material_lock:
        if material_id in _material_status:
            status = _material_status[material_id].get("status", status)

    legacy_status = _legacy_material_status(mstatus)
    if legacy_status is not None:
        status = legacy_status

    uploaded_at = record[4].isoformat() if record[4] else ""
    return MaterialOut(
        material_id=record[0] or "",
        # 一覧（list_materials）と同じく document_id / has_pdf を返す（IK-0361 / IK-0367: 詳細だけ欠けていた）
        document_id=(str(record[9]) if len(record) > 9 and record[9] else None),
        has_pdf=_material_has_source_object(record[0] or ""),
        filename=record[1] or "",
        title=record[2] or "",
        status=status,
        uploaded_at=uploaded_at,
        chunk_count=int(record[8] or 0),
        knowledge_graph=kg,
        visibility=record[6] or "private",
        group_id=str(record[7]) if record[7] else None,
        format_label=_material_format_label(record[1]),
        license=_material_license(record, 10),
    )


def _material_license(record, url_index: int) -> dict | None:
    """教材行のライセンスの投影（paper_license_design.md LC-5）。

    行に列が無い（古い形の行・テストの短い行）ときは ``None`` = キーを出さない。
    列があれば未確認でも必ず返す（「未確認」も事実として見せる）。
    """
    try:
        if len(record) <= url_index + 1:
            return None
        from core.paper_discovery import license as license_core

        return license_core.license_dto(record[url_index], record[url_index + 1])
    except Exception:  # noqa: BLE001 — 表示の補助で一覧を落とさない
        return None


def _material_format_label(filename: object) -> str:
    """教材の取り込み元の形式（``TeX 版`` / ``PDF 版`` / 空文字・第 10 波 IK-0956 の面）。fail-soft。"""
    try:
        from core.deliberation.identity_links import document_format_label

        return document_format_label(filename)
    except Exception:  # noqa: BLE001 — 見出しの補助（言えなければ言わない）
        return ""


@router.get("/materials/{material_id}/pdf")
def get_material_pdf(
    material_id: str,
    current_user: dict = Depends(_require_teacher),
) -> Response:
    """認証済みユーザーに教材PDFをプロキシ配信する。"""
    material = get_material(material_id, current_user)
    object_candidates = [
        f"uploads/{material_id}.pdf",
        material.filename,
        material.material_id,
    ]
    storage = get_storage_client()
    for object_name in object_candidates:
        if not object_name:
            continue
        try:
            pdf_bytes = storage.get_object("raw-papers", object_name)
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": f'inline; filename="{material_id}.pdf"',
                    "Cache-Control": "private, max-age=300",
                },
            )
        except Exception as exc:
            logger.debug(
                "PDF not found in MinIO: bucket=raw-papers object=%s error=%s",
                object_name, exc,
            )
            continue
    logger.warning("PDF object not found for material=%s candidates=%s", material_id, object_candidates)
    raise HTTPException(status_code=404, detail="PDF object not found")


@router.put("/materials/{material_id}/pdf")
def reupload_material_pdf(
    material_id: str,
    file: UploadFile = File(...),
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """既存教材のPDFをMinIOへ再登録し、欠落したチャンクページ情報を補完する。

    MinIOへのPDF保存が欠落している旧教材の復元に使用する。

    権限（P0）: 教材原本の差し替えは**変更系**なので、閲覧ゲート
    （`get_material()` は public / viewer / コース経由の閲覧者も通す）では足りない。
    document owner / editor（SYSTEM_ADMIN は可）を要求し、ファイル読取・PDF パース・
    類似度計算・MinIO upload のいずれよりも先に 404 で弾く。
    """
    _require_editable_document_or_404(material_id, current_user)

    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")

    pdf_bytes = file.file.read()
    if len(pdf_bytes) == 0:
        raise HTTPException(status_code=400, detail="Empty file")

    # ── テキスト照合（先頭3ページ vs DBの先頭チャンク群） ──────────────
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        new_text = " ".join(
            page.get_text().replace("\x00", "") for page in list(doc)[:3]
        )
        doc.close()
    except Exception:
        new_text = ""

    if new_text.strip():
        session = _pg_session()
        try:
            rows = session.execute(
                sa_text("""
                    SELECT text FROM chunks
                    WHERE material_id = :mid
                    ORDER BY chunk_index
                    LIMIT 5
                """),
                {"mid": material_id},
            ).fetchall()
        finally:
            session.close()

        existing_text = " ".join(r[0] or "" for r in rows)
        if existing_text.strip():
            similarity = _jaccard(_word_set(new_text), _word_set(existing_text))
            logger.info(
                "PDF re-upload similarity check: material=%s similarity=%.3f",
                material_id, similarity,
            )
            if similarity < 0.3:
                raise HTTPException(
                    status_code=409,
                    detail=f"アップロードされたPDFは登録済みの教材と一致しません（テキスト類似度: {similarity:.0%}）。元と同じPDFファイルを選択してください。",
                )

    pdf_object_name = f"uploads/{material_id}.pdf"
    try:
        get_storage_client().upload_pdf("raw-papers", pdf_object_name, pdf_bytes)
    except Exception:
        logger.exception("Failed to re-upload PDF for material %s", material_id)
        raise HTTPException(status_code=500, detail="PDF storage failed")

    page_info_updated = 0
    try:
        page_info_updated = _backfill_missing_chunk_pages_from_pdf(material_id, pdf_bytes)
    except Exception:
        logger.exception("Failed to backfill chunk page info for material %s", material_id)

    logger.info(
        "PDF re-uploaded for material=%s size=%d similarity_ok=True page_info_updated=%d",
        material_id,
        len(pdf_bytes),
        page_info_updated,
    )
    return {
        "material_id": material_id,
        "object_name": pdf_object_name,
        "page_info_updated": page_info_updated,
    }


@router.put("/materials/{material_id}/visibility")
def update_material_visibility(
    material_id: str,
    body: VisibilityUpdateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教材の開示範囲を更新する。"""
    if body.visibility not in ("public", "group", "private"):
        raise HTTPException(status_code=400, detail=f"Invalid visibility: {body.visibility}")
    # RC-O2: 「公開」の論文は学習者の議論の範囲に入るので、教える権能を持つ人だけが選べる。
    if body.visibility == "public" and not _has_capability(current_user, CAP_TEACH):
        raise HTTPException(status_code=403, detail=_PUBLIC_VISIBILITY_DENIED_DETAIL)
    if body.visibility == "group":
        if not body.group_id:
            raise HTTPException(status_code=400, detail="visibility='group' requires group_id")
        if not user_can_access_group(current_user["id"], body.group_id):
            raise HTTPException(status_code=403, detail="指定されたグループに参加していません")

    session = _pg_session()
    try:
        # 一覧の document_id（UUID）でも material_id でも同じ教材に着地させる（IK-0550）。
        # 両形の突き合わせは core/document_refs に委ね、以降は documents.id 1 行で判定する。
        resolved = _document_refs.resolve_document_row(session, material_id)
        if not resolved:
            raise HTTPException(status_code=404, detail="Material not found")
        if resolved.get("material_id"):
            material_id = resolved["material_id"]
        # 旧 visibility は監査記帳のために同一トランザクション内で読む
        # （どこから どこへ 開いたかを記録するため。UPDATE の 404 判定は不変）。
        previous = session.execute(
            sa_text("""
                SELECT COALESCE(visibility, 'private')
                FROM documents
                WHERE id = CAST(:document_id AS uuid)
                  AND uploaded_by = CAST(:user_id AS uuid)
            """),
            {"document_id": resolved["document_id"], "user_id": current_user["id"]},
        ).fetchone()
        result = session.execute(
            sa_text("""
                UPDATE documents
                SET visibility = :visibility,
                    group_id = CAST(:group_id AS uuid),
                    updated_at = now()
                WHERE id = CAST(:document_id AS uuid)
                  AND uploaded_by = CAST(:user_id AS uuid)
                RETURNING id
            """),
            {
                "visibility": body.visibility,
                "group_id": body.group_id if body.visibility == "group" else None,
                "document_id": resolved["document_id"],
                "user_id": current_user["id"],
            },
        ).fetchone()
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    if not result:
        raise HTTPException(status_code=404, detail="Material not found")
    logger.info(
        "Material %s visibility=%s group=%s by user=%s",
        material_id, body.visibility, body.group_id, current_user["id"],
    )
    # 原則14: 公開（開示範囲の変更）は取り消しの効かない操作なので必ず記帳する。
    # 資料本文・受講者情報は載せない（対象と旧・新の範囲、実行者だけ）。
    record_review_event(
        AUDIT_ENTITY_VISIBILITY,
        material_id,
        str(previous[0]) if previous else "",
        body.visibility,
        current_user["id"],
        {
            "action": "material_visibility",
            "object_type": "document",
            "group_id": body.group_id if body.visibility == "group" else None,
        },
    )
    return {
        "material_id": material_id,
        "visibility": body.visibility,
        "group_id": body.group_id if body.visibility == "group" else None,
    }


@router.put("/courses/{course_id}/visibility")
def update_course_visibility(
    course_id: str,
    body: VisibilityUpdateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """コースの開示範囲を更新する。

    G1-1 是正: is_published は「現在 visibility='public' か」を常に正確に反映させる
    （旧実装は public 化のときだけ true を立て、group/private へ戻しても is_published が
    true のまま残っていた。学習者向け一覧・enroll・get_accessible_course_data は
    visibility も併せて見るため受講可能一覧への漏れは無かったが、教員向けの公開状態表示
    （コース管理タブ・G層 next-steps の「未公開」判定）が実態とずれていたため是正する）。
    is_template は「テンプレートとして作られたことがあるか」の意図を保つため、
    従来どおり public 化時のみ true を立て、離脱時にリセットはしない。
    """
    if body.visibility not in ("public", "group", "private"):
        raise HTTPException(status_code=400, detail=f"Invalid visibility: {body.visibility}")
    if body.visibility == "group":
        if not body.group_id:
            raise HTTPException(status_code=400, detail="visibility='group' requires group_id")
        if not user_can_access_group(current_user["id"], body.group_id):
            raise HTTPException(status_code=403, detail="指定されたグループに参加していません")

    session = _pg_session()
    try:
        # 旧 visibility は監査記帳のために同一トランザクション内で読む（材料と同型）。
        previous = session.execute(
            sa_text("""
                SELECT COALESCE(visibility, 'private')
                FROM learning_courses
                WHERE id = :course_id AND user_id = CAST(:user_id AS uuid)
            """),
            {"course_id": course_id, "user_id": current_user["id"]},
        ).fetchone()
        result = session.execute(
            sa_text("""
                UPDATE learning_courses
                SET visibility = :visibility,
                    group_id = CAST(:group_id AS uuid),
                    is_published = (:visibility = 'public'),
                    is_template = CASE WHEN :visibility = 'public' THEN true ELSE is_template END,
                    updated_at = now()
                WHERE id = :course_id AND user_id = CAST(:user_id AS uuid)
                RETURNING id, data
            """),
            {
                "visibility": body.visibility,
                "group_id": body.group_id if body.visibility == "group" else None,
                "course_id": course_id,
                "user_id": current_user["id"],
            },
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    if not result:
        raise HTTPException(status_code=404, detail="Course not found")
    logger.info(
        "Course %s visibility=%s group=%s by user=%s",
        course_id, body.visibility, body.group_id, current_user["id"],
    )
    # 原則14: コースの公開・非公開の切替を記帳する（誰がいつどこへ開いたか）。
    # リリース前確認ウィザード経由かどうかはサーバから判別できないため申告しない
    # （偽装しない。ステップ2の一括確認は landscape 側で decision_context 付きに記帳される）。
    metadata: dict = {
        "action": "course_visibility",
        "object_type": "course",
        "group_id": body.group_id if body.visibility == "group" else None,
    }
    if body.visibility == "public":
        # 改訂原則1（DC1）: 公開＝「このコースを学習者に出す」確定で、一度出た資料は
        # 戻らない。リリース前の確認ウィザードのステップ3もこの経路を通る（フロントは
        # ボタンのラベルだけを差し替える）ので、記帳はこの1箇所で足りる。
        # 確定の対象はコース1件なので、提示集合と適用集合はどちらもそのコースである
        # （提示を「ウィザードで見せた配置」にすると、この経路の一致判定が常に不一致に
        # なってしまい、DC2 の「差の検出」を意味の無い定数に変えてしまう）。
        metadata = decision_context.attach_decision_context(
            metadata,
            decision_context.build_decision_context(
                basis=decision_context.BASIS_COURSE_VISIBILITY_PUBLISH,
                presented_ids=[course_id],
                applied_ids=[course_id],
                # ウィザードには各ステップに「あとで」があり、飛ばしても学習者側の表示は
                # 変わらない（RR1）。コース管理から公開せずに置いておくのも同じ選択。
                alternatives=(decision_context.ALT_SKIP_STEP,),
                # 公開はこの同じ経路で group / private へ戻せる（visibility の語彙が
                # そのまま「戻せる status」になる。ただし一度見られた事実は戻らない）。
                reopen_path="PUT /api/admin/courses/{course_id}/visibility",
                reopen_statuses=("group", "private"),
                # 公開前に何が画面に出ていたか（配置・対応付けの確認）はサーバから
                # 検証できない。ウィザード経由かどうかも判別できない（上記コメント）。
                evidence_shown=None,
            ),
        )
    record_review_event(
        AUDIT_ENTITY_VISIBILITY,
        course_id,
        str(previous[0]) if previous else "",
        body.visibility,
        current_user["id"],
        metadata,
    )
    return {
        "course_id": course_id,
        "visibility": body.visibility,
        "group_id": body.group_id if body.visibility == "group" else None,
        # IK-0947: 学習者へ開いた（public / group）のに本文の無いトピックが残るなら、その事実文。
        "readiness_note": (
            _course_empty_topics_note(result[1] if len(tuple(result)) > 1 else None)
            if body.visibility in ("public", "group") else ""
        ),
    }


def _course_empty_topics_note(data_raw) -> str:
    """コースに本文の無いトピックがあれば公開時の事実文を返す（IK-0947・件数なし）。"""
    from core.course_data import iter_all_topics
    from core.label_vocab import COURSE_PUBLISHED_WITH_EMPTY_TOPICS_NOTICE
    from core.lecture import topic_student_material

    try:
        data = data_raw if isinstance(data_raw, dict) else json.loads(data_raw or "{}")
        for topic in iter_all_topics(data):
            if not str(topic_student_material(topic) or "").strip():
                return COURSE_PUBLISHED_WITH_EMPTY_TOPICS_NOTICE
    except Exception:  # noqa: BLE001 — 事実文が付かないだけ（公開は止めない）
        logger.warning("empty-topic check failed on publish", exc_info=True)
    return ""


# ---------------------------------------------------------------------------
# Material Deletion
# ---------------------------------------------------------------------------


def _versioning_collect_recipients(object_type: str, object_id: str) -> list[str]:
    """物理削除の前に V層の通知宛先（グループ共有先 + 購読者）を集める（best-effort）。

    削除でグループ権限が消える前に集めておく（消えた後は recipients_for が空になる）。
    """
    try:
        from core.versioning import notifications as _vn, subscriptions as _vs
        ids = list(_vn.recipients_for(object_type, str(object_id)))
        ids += _vs.subscriber_ids(object_type, str(object_id))
        return ids
    except Exception:  # noqa: BLE001 — 収集失敗は削除本体を止めない
        logger.debug("versioning recipient collection skipped: %s %s", object_type, object_id, exc_info=True)
        return []


def _versioning_teardown_after_delete(targets, *, primary_recipients=None, actor=None) -> None:
    """既存の即時削除（delete_material / delete_course）後の V層あと片付け（best-effort）。

    共有版・ピン・通知を掃除し state を 'purged' 墓標にして、購読者へ 'deleted' を送る。
    これにより手動削除でも幽霊ピン・陳腐化通知・active のままの state を残さない（orphan gap 解消）。
    targets: (object_type, object_id) のリスト。primary_recipients は targets[0] のみに適用する。
    """
    try:
        from core.versioning import deletion as _vdeletion
    except Exception:  # noqa: BLE001
        return
    for i, (object_type, object_id) in enumerate(targets):
        try:
            _vdeletion.teardown_versioning(
                object_type, str(object_id),
                extra_recipients=(primary_recipients if i == 0 else None),
                actor=actor,
            )
        except Exception:  # noqa: BLE001 — 片付け失敗は削除本体を無効化しない
            logger.debug("versioning teardown skipped: %s %s", object_type, object_id, exc_info=True)


@router.delete("/materials/{material_id}")
def delete_material(
    material_id: str,
    body: DeleteConfirmRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教材を削除する。紐づくコースも同時に削除される。

    confirm_name がタイトルと一致しない場合は 400 を返す。
    """
    session = _pg_session()
    try:
        # 1) 教材の存在確認 & タイトル照合。一覧の document_id（UUID）でも material_id でも
        #    同じ教材に着地させる（両形の突き合わせは core/document_refs・IK-0550）。
        resolved = _document_refs.resolve_document_row(session, material_id)
        doc = None
        if resolved:
            if resolved.get("material_id"):
                material_id = resolved["material_id"]
            doc = session.execute(
                sa_text("""
                    SELECT id, title, filename, source_path
                    FROM documents
                    WHERE id = CAST(:document_id AS uuid)
                      AND uploaded_by = CAST(:user_id AS uuid)
                    LIMIT 1
                """),
                {"document_id": resolved["document_id"], "user_id": current_user["id"]},
            ).fetchone()

        if not doc:
            raise HTTPException(status_code=404, detail="Material not found")

        doc_id = doc[0]
        doc_title = doc[1] or doc[2] or ""

        if body.confirm_name != doc_title:
            raise HTTPException(
                status_code=400,
                detail="確認用の名前が一致しません。正確な教材名を入力してください。",
            )

        # V層（migration 037）: 削除でグループ権限が消える前に通知宛先を集めておく
        doc_recipients = _versioning_collect_recipients("document", doc_id)

        # 2) DB の削除本体は core/versioning/deletion.py::_purge_document に委譲する
        #    （知識オブジェクト層 設計書 §8.1 = KO9。教材の物理削除経路を1本にする）。
        #    ここで消える範囲は purge_object（V層スイーパ）と同一で、この教材を sources に
        #    含む所有者のコース・チャンク・解析 run・A層成果・D層/W層の polymorphic 行・
        #    object_group_permissions・図画像を含む。委譲前に自前の DELETE を書き戻さない
        #    （書き戻すと削除範囲の正本が2つに割れる）。
        purged = _purge_document(session, doc_id)
        deleted_course_ids: list[str] = list(purged.course_ids)
        # 図画像（教材図 063 / PDF 抽出図 041）の MinIO キー。commit 後に best-effort で消す。
        teaching_figure_keys: list[str] = (
            list(purged.teaching_figure_keys) + list(purged.figure_image_keys)
        )

        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # 教材図の MinIO オブジェクトは DB 削除の commit 後に best-effort で消す
    # （ロールバック時に画像だけ消える事故を防ぐ）。
    _remove_teaching_figure_objects(teaching_figure_keys)

    logger.info(
        "Material %s (%s) deleted by user=%s, cascade-deleted courses: %s",
        material_id, doc_title, current_user["id"], deleted_course_ids,
    )
    # 原則14（是正 F11）: 教材の物理削除は不可逆で、学習者に届いている教材と解析成果を
    # まとめて消す。誰がいつ何を消したか（と巻き添えで消えたコース）を記帳する。
    # 資料本文・タイトルは載せない（監査は内容の写しではない）。DB 削除の commit 後に
    # 記帳するのは、ロールバックした削除を「消した」と書かないため。
    record_review_event(
        AUDIT_ENTITY_MATERIAL,
        material_id,
        "active",
        "deleted",
        current_user["id"],
        {
            "action": "deleted",
            "document_id": str(doc_id),
            "deleted_course_ids": list(deleted_course_ids),
            # 削除は確認用の教材名入力を通過している（`DeleteConfirmRequest`）。
            "confirm_name_matched": True,
        },
    )
    # V層（migration 037）: 教材とその巻き添えコースの共有版状態を掃除し購読者へ通知する
    _versioning_teardown_after_delete(
        [("document", doc_id)] + [("course", cid) for cid in deleted_course_ids],
        primary_recipients=doc_recipients,
        actor=current_user["id"],
    )
    return {
        "material_id": material_id,
        "deleted": True,
        "deleted_courses": deleted_course_ids,
    }


# ---------------------------------------------------------------------------
# Background Task Polling (Issue #63)
# ---------------------------------------------------------------------------


@router.get("/tasks/{task_id}", response_model=BackgroundTaskOut)
def get_task_status(
    task_id: str,
    current_user: dict = Depends(_require_teacher),
) -> BackgroundTaskOut:
    """バックグラウンドタスクのステータスを返す。ポーリング用エンドポイント。"""
    task = get_background_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return BackgroundTaskOut(**task)


# ---------------------------------------------------------------------------
# Course Builder Chat
# ---------------------------------------------------------------------------

_COURSE_BUILDER_SYSTEM_PROMPT = """あなたは大学教員が学習コース（シラバス）を設計するのを支援するAIアシスタントです。

**あなたの役割:**
- 教員の要望に基づいて、体系的な学習コースの構成案を段階的に作成・改善する
- 不足している前提知識や学習順序の問題を指摘する
- 各章・トピックが論理的に繋がるよう構成を提案する

**【最重要】ソース文献への厳密な準拠:**
- 提案するすべての章・トピック・概念は、提供された教材の記述内容に基づかなければならない
- 教材に記載されていないトピックを「一般的だから」「基礎的だから」という理由で追加してはならない
- 教材の内容を超えた一般知識に基づく補足は、明示的に「教材外の補足」として区別すること
- 提供された理論コンポーネント・依存関係グラフ・根拠Claimを最大限活用してコースを設計すること

**【重要】段階的構造化の原則:**
- コースの章・トピック候補は `theory_components` を主に使用する（各コンポーネントの name / summary / inputs / outputs / preconditions を参照）
- 学習順序は `theory_component_graphs` の依存関係（edges）を優先する（PDFの出現順よりも依存関係を重視）
- `theory_claims` は各コンポーネントの根拠確認・evidence検証に使う
- `chunks`（原文抜粋）は説明補助として使い、コース設計の主判断材料にしない
- 前提知識が必要な概念は、その前提となる概念より後の章・トピックに配置する（依存関係に基づいたシラバス）
- 初学者がその分野に初めて触れることを想定し、専門用語は最初に出現する章で定義・説明するよう構成する

**【注意】ナレッジグラフの扱い:**
- `documents.knowledge_graph` はAgentパイプライン未実行の旧教材のみに利用するfallbackである
- Agent解析済み教材では `theory_components` / `theory_component_graphs` を優先し、ナレッジグラフは参照しない

**コース構成のJSONスキーマ (course_draft):**
生成するコース構成案は以下の形式に従ってください:
{
  "title": "コースタイトル",
  "domain": "コースの専門分野（例: 素粒子物理学、経済学、機械学習など）",
  "target_audience": "対象者（例: 物理学専攻の大学院1年生）",
  "goal": "到達目標",
  "prerequisites": ["前提知識1", "前提知識2"],
  "chapters": [
    {
      "title": "章タイトル",
      "topics": [
        {"title": "トピック名", "prerequisites": [], "units": ["U3"]},
        {"title": "トピック名", "prerequisites": ["前のトピック名"], "units": ["U5", "U6"]}
      ]
    }
  ],
  "concepts": [
    {"name": "概念名", "children": ["子概念1", "子概念2"]}
  ],
  "sources": []
}

**対話の進め方:**
1. まず教員の要望（テーマ、対象者、使用教材等）をヒアリングする
2. 提供された理論コンポーネントと依存関係グラフを精査し、教材の範囲と構成を把握する
3. theory_components を章・トピック候補として使い、theory_component_graphs の依存関係で順序を決定する
4. 教員のフィードバックに基づいて構成案を改善する
5. 前提知識の不足や学習順序の問題があれば指摘する

**重要なルール:**
- 応答は必ず日本語で行う
- コース構成案を提示・更新する場合は、応答テキストの最後に `---COURSE_DRAFT_JSON---` という区切り文字の後にJSONを出力する
- JSONは上記スキーマに従った valid JSON であること
- 構成案がまだ不完全な場合でも、現時点の案を出力する
- 教員が単なる質問をしている場合（構成変更を伴わない場合）は区切り文字とJSONを出力しない
- topics[].prerequisites には、そのトピックを学ぶ前に習得しておくべき**同コース内の**トピックのタイトルを列挙する
  - 例: 第2章のトピックは第1章のトピックタイトルを prerequisites に入れる
  - 最初のトピックや前提知識不要なトピックは prerequisites を空配列 [] にする
- topics[].units には、教材コンテキストの「学ぶ単位の候補」区画に列挙された handle（U1, U2 …）だけを列挙する
  - 候補に無い handle を書いてはならない。単位を自分で作り出してもならない（候補に無いものは捨てられる）
  - 1つのトピックには 1〜3 個の handle を選ぶ。適切な候補が無ければ空配列 [] にする
  - 同じ handle を複数のトピックに置いてよい（同じ単位を別の角度から扱う場合）
  - 候補区画そのものが無い場合は units を空配列 [] にする
  - handle は JSON の units にだけ書く。回答本文（区切り文字より前の文章）では handle（U1 等）を書かず、単位の名前で言う
- 回答本文で式に触れるときは、教材コンテキストに添えた印字番号（「式 (12)」）か式の短い原文で言う。Component ID・Claim ID などの番地は回答本文に書かない
- コースタイトル・章タイトル・トピック名には数式の記法（`\\alpha` のようなバックスラッシュの命令、`c_s^2` のような添字・べき、`$…$`）を書かない。題名は学生の画面で素の文字列として表示されるので、記号は言葉で言う（例: 「有効音速の2乗」「μ が 1 を超える領域」）
- domain フィールドは教材の分野情報（コンポーネントや旧ナレッジグラフの「**分野:**」）から引き継ぐこと
  - 教材の分野情報がなければ、コースの内容を踏まえて適切な専門分野名を設定する
- sources フィールドは常に空配列 [] のままにすること（教材はシステムが自動的に設定する）"""


_COURSE_DRAFT_MARKER_RE = re.compile(
    r"(?:-{3,}\s*)?COURSE_DRAFT_JSON(?:\s*-{3,})?\s*:?\s*",
    re.IGNORECASE,
)


def _extract_course_draft_from_answer(raw_answer: str) -> tuple[str, dict | None]:
    """LLM応答から course_draft JSON を分離する。

    モデルが指示通りの `---COURSE_DRAFT_JSON---` だけでなく、ダッシュなしの
    `COURSE_DRAFT_JSON` や fenced code block を返した場合もプレビューへ渡せるよう
    にする。パースに失敗した場合も、会話本文からマーカー以降は除去する。
    """
    marker = _COURSE_DRAFT_MARKER_RE.search(raw_answer or "")
    if not marker:
        return raw_answer, None

    answer = raw_answer[: marker.start()].strip()
    json_part = raw_answer[marker.end() :].strip()

    # フェンス除去は共通実装（core/llm_worker/single_shot.py::strip_code_fence）へ委譲する。
    # **マーカー分離と raw_decode（本文と JSON が1応答に同居する COURSE_DRAFT_JSON
    # プロトコル）はこのルート固有**なので残す。
    json_part = strip_code_fence(json_part)
    if json_part.lower().startswith("json"):
        json_part = json_part[4:].strip()

    try:
        course_draft, _ = json.JSONDecoder().raw_decode(json_part)
    except Exception:
        logger.warning("Failed to parse course_draft JSON: %s", json_part[:200])
        return answer, None

    if not isinstance(course_draft, dict):
        logger.warning("Parsed course_draft JSON is not an object: %s", type(course_draft).__name__)
        return answer, None
    return answer, course_draft


# ---------------------------------------------------------------------------
# Course Builder: Material Context Builder
# ---------------------------------------------------------------------------

# サイズ制限（1教材あたり）
_MAX_CHUNK_CHARS_PER_MATERIAL = 4000
_MAX_COMPONENTS_PER_MATERIAL = 40
_MAX_CLAIMS_PER_MATERIAL = 80
_MAX_GRAPH_EDGES_PER_MATERIAL = 80
# 概念の供給（claim_concept_grounding_design.md §8 / 案 E）。学ぶ単位の teaches から
# 取る分野の言葉の上限。既存区画の上限は増やさない。
_MAX_CONCEPT_TERMS_PER_MATERIAL = 12


def _graph_edge_endpoint(edge: dict, *keys: str) -> str:
    for key in keys:
        value = edge.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _component_dependency_lines(
    graph_json: dict,
    *,
    component_names: dict[str, str] | None = None,
    limit: int = _MAX_GRAPH_EDGES_PER_MATERIAL,
) -> list[str]:
    """理論操作グラフの辺を「名前 (ID) -> 名前 (ID)」の行にする（IK-0379）。

    - 端点は保存形 ``source_component_id`` / ``target_component_id`` を先に読み、
      旧形・テスト形の ``source`` / ``from`` / ``target`` / ``to`` へ落とす。
    - 名前はグラフ自身のノード（``display_label`` → ``label``）→ theory_components の
      ``name`` の順で引く。名前が引けなければ ID だけを書く（推測で埋めない）。
    - 両端のどちらかが空のままの辺は行にしない。
    """
    if not isinstance(graph_json, dict):
        return []
    names: dict[str, str] = {
        str(k): str(v).strip()
        for k, v in (component_names or {}).items()
        if k and v and str(v).strip()
    }
    for node in graph_json.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        label = _graph_edge_endpoint(node, "display_label", "label", "name")
        if not label:
            continue
        for key in ("component_id", "id", "agent_component_id"):
            node_id = node.get(key)
            if node_id and str(node_id).strip():
                names.setdefault(str(node_id).strip(), label)

    def render(endpoint_id: str) -> str:
        name = names.get(endpoint_id, "")
        if name and name != endpoint_id:
            return f"{name} ({endpoint_id})"
        return endpoint_id

    lines: list[str] = []
    for edge in graph_json.get("edges") or []:
        if len(lines) >= limit:
            break
        if not isinstance(edge, dict):
            continue
        src = _graph_edge_endpoint(edge, "source_component_id", "source", "from")
        tgt = _graph_edge_endpoint(edge, "target_component_id", "target", "to")
        if not src or not tgt:
            continue
        etype = _graph_edge_endpoint(edge, "type", "relation", "edge_type")
        evidence = edge.get("evidence") if isinstance(edge.get("evidence"), dict) else {}
        reason = _graph_edge_endpoint(edge, "reason", "label") or _graph_edge_endpoint(
            evidence, "reason"
        )
        line = f"- {render(src)} -> {render(tgt)}"
        if etype:
            line += f"  (Type: {etype})"
        if reason:
            line += f"  Reason: {reason}"
        lines.append(line)
    return lines


_UNIT_HANDLE_IN_TEXT_RE = re.compile(r"(?<![A-Za-z0-9_])U(\d+)(?![A-Za-z0-9_])")


def _replace_unit_handles_in_answer(answer: str, candidates: list | None) -> str:
    """回答本文の handle（``U141``）を候補表の名前「…」へ置き換える（IK-0883）。

    候補表に無い ``U\\d+`` は触らない（単位以外の語かもしれない）。JSON（区切り文字以降）は
    ``_extract_course_draft_from_answer`` が既に外した後の本文だけに掛ける。
    """
    if not answer or not candidates:
        return answer
    names: dict[str, str] = {}
    for candidate in candidates:
        handle = str(getattr(candidate, "handle", "") or "").strip().upper()
        label = str(getattr(candidate, "label", "") or "").strip()
        if handle and label:
            names[handle] = label

    def _sub(match: "re.Match[str]") -> str:
        label = names.get(f"U{match.group(1)}")
        return f"「{label}」" if label else match.group(0)

    return _UNIT_HANDLE_IN_TEXT_RE.sub(_sub, answer)


#: 教材コンテキストの式の短い原文の上限（IK-0883）。
_MATERIAL_EQUATION_SNIPPET_MAX = 60


def _material_equation_names(analysis_run: dict | None) -> dict[str, str]:
    """``equation_id`` → 「式 (12)」/「式 (12) `a=b`」/ 短い原文（教材コンテキスト用・IK-0883）。

    印字番号も短い原文も無い式は載せない（内部 ID を名前に使わない）。取れなければ空（fail-soft）。
    """
    from core.course_content_builder import _equation_printed_label, is_tex_label_key

    try:
        stage_outputs = (analysis_run or {}).get("stage_outputs") or {}
        payload = (stage_outputs.get("_artifacts") or {}).get("equation_semantics") or {}
        records = payload.get("records") or payload.get("equations") or []
    except Exception:  # noqa: BLE001
        return {}
    names: dict[str, str] = {}
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict) or not record.get("equation_id"):
            continue
        printed = _equation_printed_label(record)
        body = ""
        for key in ("latex", "latex_canonical", "raw_text", "text"):
            value = " ".join(str(record.get(key) or "").split())
            if value and len(value) <= _MATERIAL_EQUATION_SNIPPET_MAX and not is_tex_label_key(value):
                body = value
                break
        if printed and body:
            names[str(record["equation_id"])] = f"{printed} `{body}`"
        elif printed or body:
            names[str(record["equation_id"])] = printed or f"`{body}`"
    return names


def _material_field_text(values: list, equation_names: dict[str, str]) -> str:
    """部品の属性（ComponentFieldRef の列）を本文だけの文に（IK-0883）。"""
    parts: list[str] = []
    for value in values or []:
        if isinstance(value, dict):
            text = str(value.get("text") or value.get("label") or value.get("name") or "").strip()
            eq_names = [
                equation_names[str(eq_id)]
                for eq_id in (value.get("equation_ids") or [])
                if str(eq_id) in equation_names
            ]
            if eq_names:
                joined = "、".join(dict.fromkeys(eq_names))
                text = f"{text}（{joined}）" if text else joined
        else:
            text = str(value or "").strip()
        if text:
            parts.append(text)
    return "・".join(parts)


def _build_material_context(
    material_ids: list[str],
    pg_session_factory=None,
    *,
    user_id: str | None = None,
    unit_candidates_out: list | None = None,
    unit_candidate_objects_out: list | None = None,
) -> str | None:
    """選択された教材のAgent解析済み理論コンポーネントを主入力としてコンテキスト文字列を構築する。

    主入力: theory_components / theory_component_graphs / theory_claims
    補助入力: chunks (原文抜粋) / document_analysis_runs._artifacts.document_structure
    fallback: documents.knowledge_graph (Agent未実行の旧教材のみ)

    ``user_id`` を渡すと **可視性ゲート**（P2-R5）を掛ける: その利用者にとって
    見えない document は文脈にもユニット候補にも出さない（fail-closed。可視集合が
    空なら ``None``）。``None`` のままなら従来どおりゲートを掛けない（既存テスト・
    内部呼び出しの後方互換。ルート層は必ず渡すこと）。

    ``unit_candidates_out`` を渡すと、そこに「学ぶ単位」の候補
    （``{"handle", "kind", "kind_label", "label"}``）を追記する。戻り値の型は
    変えない（呼び出し面・パッチ面を保つ）。

    ``unit_candidate_objects_out`` を渡すと、同じ候補表を ``UnitCandidate`` のまま
    追記する（IK-0371: 草案に handle → 参照キーの対応表を同梱するための材料。
    プレビュー用の ``unit_candidates_out`` の形は変えない）。

    Returns None if no usable context could be built.
    """
    if not material_ids:
        return None

    _get_pg = pg_session_factory or _pg_session
    session = _get_pg()
    try:
        placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
        params: dict = {f"mid_{i}": mid for i, mid in enumerate(material_ids)}

        # --- 1) ドキュメントメタデータ取得（UUID と source_path の対応も取得）---
        doc_rows = session.execute(
            sa_text(f"""
                SELECT source_path, title, filename, id::text AS doc_uuid,
                       status, knowledge_graph
                FROM documents
                WHERE source_path IN ({placeholders})
            """),
            params,
        ).fetchall()

        if not doc_rows:
            return None

        # 可視性ゲート（P2-R5・fail-closed）: 選択された material_id がそのまま
        # 「読んでよい」証拠にはならない。``user_id`` が指定されたときは、本人が
        # 見られる document だけを残す（見えないものは静かに落とす）。
        if user_id is not None:
            visible = set(list_visible_document_ids(str(user_id)) or [])
            doc_rows = [row for row in doc_rows if str(row[3]) in visible]
            if not doc_rows:
                return None
            allowed_mids = {row[0] for row in doc_rows}
            material_ids = [mid for mid in material_ids if mid in allowed_mids]
            # 以降の SELECT（原文抜粋など）も絞り込み後の集合で撃つ。
            placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
            params = {f"mid_{i}": mid for i, mid in enumerate(material_ids)}

        # doc_uuid → source_path マッピング
        uuid_to_mid: dict[str, str] = {row[3]: row[0] for row in doc_rows}
        doc_uuids = list(uuid_to_mid.keys())
        # migration 080 以降 theory_* の document_id は uuid（バインドを明示キャストする）。
        uuid_placeholders = ", ".join(f"CAST(:uuid_{i} AS uuid)" for i in range(len(doc_uuids)))
        uuid_params: dict = {f"uuid_{i}": uid for i, uid in enumerate(doc_uuids)}

        # --- 2) theory_components (主入力) ---
        component_rows = session.execute(
            sa_text(f"""
                SELECT id::text, document_id::text AS document_id, name, component_type, component_type_text,
                       summary, inputs, outputs, preconditions, cautions,
                       source_chunks, evidence_claims, review_status, maturity_level
                FROM theory_components_live
                WHERE document_id IN ({uuid_placeholders})
                ORDER BY
                    CASE review_status WHEN 'teacher_reviewed' THEN 0 ELSE 1 END,
                    CASE maturity_level
                        WHEN 'peer_reviewed' THEN 0
                        WHEN 'textbook' THEN 1
                        WHEN 'paper_claim' THEN 2
                        ELSE 3
                    END
            """),
            uuid_params,
        ).fetchall() if doc_uuids else []

        # --- 3) theory_component_graphs (主入力) ---
        graph_rows = session.execute(
            sa_text(f"""
                SELECT document_id::text AS document_id, graph_json
                FROM theory_component_graphs
                WHERE document_id IN ({uuid_placeholders})
            """),
            uuid_params,
        ).fetchall() if doc_uuids else []

        # --- 4) theory_claims (補助入力) ---
        claim_rows = session.execute(
            sa_text(f"""
                SELECT id::text, document_id::text AS document_id, claim_type, text, normalized_text,
                       source_scope, evidence_text, support_status, review_status
                FROM theory_claims_live
                WHERE document_id IN ({uuid_placeholders})
                ORDER BY
                    CASE review_status WHEN 'teacher_reviewed' THEN 0 ELSE 1 END,
                    CASE support_status WHEN 'source_backed' THEN 0 ELSE 1 END
            """),
            uuid_params,
        ).fetchall() if doc_uuids else []

        # --- 5) chunks (補助入力: 原文抜粋) ---
        chunk_rows = session.execute(
            sa_text(f"""
                SELECT material_id, chunk_index, section_id, text, page_start, page_end
                FROM chunks
                WHERE material_id IN ({placeholders})
                ORDER BY material_id, chunk_index
            """),
            params,
        ).fetchall()

        # --- 6) 採用 run: 完了状態確認 + document_structure ---
        # ここで見たいのは「この教材の成果物」なので、run 選択は成果物参照の正本
        # ``resolve_artifact_runs``（adopted）に従う（知識構造の見直し 2026-09-12 C-8。
        # 以前は status を問わない ``ORDER BY updated_at DESC`` の自前 SQL だったため、
        # 走行中の再解析 run の途中構造をコース設計の文脈に混ぜ得た）。
        # 戻り値は ``{document_id: {"run_id", "stage_outputs", "status", "cartridge_id"}}``。
        analysis_by_uuid: dict[str, dict] = (
            resolve_artifact_runs(
                session, doc_uuids, stages=("document_structure", "equation_semantics")
            )
            if doc_uuids
            else {}
        )

        # --- 7) 学ぶ単位の候補（learning_units_design.md §6.2 / P2-3）---
        # ``material_ids`` の順で document を並べ、handle（U1..Un）を決定論的に振る。
        # **区画ごと fail-soft**: 表が無い / 読めない環境ではコンテキストからこの
        # 区画が消えるだけで、コースビルダー自体は従来どおり動く。失敗した SELECT で
        # トランザクションが中断状態になり得るため rollback してから縮退する
        # （この時点まで書き込みは無い）。
        ordered_doc_uuids = [
            uuid_for_mid
            for mid in material_ids
            for uuid_for_mid in [next((u for u, m in uuid_to_mid.items() if m == mid), None)]
            if uuid_for_mid
        ]
        try:
            unit_candidates = list_unit_candidates(session, ordered_doc_uuids)
        except Exception:
            logger.warning("learning unit candidates unavailable", exc_info=True)
            try:
                session.rollback()
            except Exception:
                logger.warning("rollback after learning unit lookup failed", exc_info=True)
            unit_candidates = []

        # --- 8) 概念の供給（claim_concept_grounding_design.md §8 / 案 E）---
        # 学ぶ単位の ``teaches`` が教える**分野の言葉**（記号は除いてある）。読めない
        # 環境では空 dict へ縮退する（区画ごと fail-soft）。
        unit_terms_by_uuid = unit_concept_terms_by_document(session, ordered_doc_uuids)

    finally:
        session.close()

    # --- 7) コンテキスト文字列を組み立て ---
    sections: list[str] = []
    # 資料本文（PDF / URL 取得 / arXiv 由来）は第三者が書いた untrusted 入力なので、
    # 指示側に固定文を添える（開発ルール4「信頼境界」・正本 core/text_hygiene.py）。
    # **経路ごとに言い換えない**（ガードレールが原文で固定する）。
    sections.append(UNTRUSTED_SOURCE_NOTICE)
    sections.append(
        "## Agent解析済み教材コンテキスト\n"
        "以下は選択された教材からAgentパイプラインが生成した理論コンポーネント情報です。"
        "コース設計はこの内容に基づいて行ってください。\n"
    )

    for doc in doc_rows:
        mid = doc[0] or ""
        title = doc[1] or doc[2] or ""
        doc_uuid = doc[3] or ""
        kg = doc[5] if doc[5] and isinstance(doc[5], dict) else {}

        sections.append(f"### 教材: {title}")

        # Agent完了状態チェック
        analysis_run = analysis_by_uuid.get(doc_uuid)
        pipeline_complete = (
            analysis_run is not None and analysis_run.get("status") == "completed"
        )

        doc_components = [r for r in component_rows if r[1] == doc_uuid]
        doc_graphs = [r for r in graph_rows if r[0] == doc_uuid]
        has_agent_data = bool(doc_components or doc_graphs)

        if not has_agent_data and not pipeline_complete:
            sections.append(
                "> **警告:** この教材はAgentパイプラインが未完了のため、"
                "コース構築に十分な解析情報がありません。"
                "教材のアップロード後しばらく待ってから再試行してください。"
            )

        # ---- 主入力: 理論コンポーネント ----
        doc_equation_names = _material_equation_names(analysis_run)
        if doc_components:
            sections.append("#### 理論コンポーネント")
            for comp in doc_components[:_MAX_COMPONENTS_PER_MATERIAL]:
                comp_id = comp[0]
                name = comp[2] or ""
                ctype = comp[4] or comp[3] or ""
                summary = comp[5] or ""
                inputs = comp[6] if isinstance(comp[6], list) else []
                outputs = comp[7] if isinstance(comp[7], list) else []
                preconditions = comp[8] if isinstance(comp[8], list) else []
                cautions = comp[9] if isinstance(comp[9], list) else []
                review = comp[12] or ""
                maturity = comp[13] or ""

                lines = [f"- Component ID: {comp_id}"]
                lines.append(f"  Name: {name}")
                if ctype:
                    lines.append(f"  Type: {ctype}")
                if summary:
                    lines.append(f"  Summary: {summary}")
                # IK-0883: 属性は本文（text）だけを「・」で並べ、式は印字番号と短い原文で
                # 添える（Python の辞書表記・claim_ids / equation_ids の内部 ID を材料にしない）。
                for field_label, values, limit in (
                    ("Inputs", inputs, 5),
                    ("Outputs", outputs, 5),
                    ("Preconditions", preconditions, 5),
                    ("Cautions", cautions, 3),
                ):
                    field_text = _material_field_text(values[:limit], doc_equation_names)
                    if field_text:
                        lines.append(f"  {field_label}: {field_text}")
                if review:
                    lines.append(f"  Review: {review}")
                if maturity:
                    lines.append(f"  Maturity: {maturity}")
                sections.append("\n".join(lines))

        # ---- 主入力: コンポーネント依存関係グラフ ----
        if doc_graphs:
            graph_json = doc_graphs[0][1] if isinstance(doc_graphs[0][1], dict) else {}
            # IK-0379: 端点は保存形（``source_component_id`` / ``target_component_id``。
            # persistence.persist_component_graph）から読み、名前へ解決する。端点が
            # 空のまま残る辺は行にしない（``-  ->   (Type: derives)`` を渡さない）。
            dependency_lines = _component_dependency_lines(
                graph_json,
                component_names={str(c[0]): str(c[2] or "") for c in doc_components},
                limit=_MAX_GRAPH_EDGES_PER_MATERIAL,
            )
            if dependency_lines:
                sections.append("#### コンポーネント依存関係")
                sections.extend(dependency_lines)

        # ---- 補助入力: 根拠Claim ----
        doc_claims = [r for r in claim_rows if r[1] == doc_uuid]
        if doc_claims:
            sections.append("#### 根拠Claim")
            for claim in doc_claims[:_MAX_CLAIMS_PER_MATERIAL]:
                claim_id = claim[0]
                ctype = claim[2] or ""
                text = claim[3] or ""
                evidence = claim[6] or ""
                support = claim[7] or ""
                lines = [f"- Claim ID: {claim_id}"]
                if ctype:
                    lines.append(f"  Type: {ctype}")
                if text:
                    lines.append(f"  Text: {text[:200]}")
                if evidence:
                    lines.append(f"  Evidence: {evidence[:150]}")
                if support:
                    lines.append(f"  Support: {support}")
                sections.append("\n".join(lines))

        # ---- 補助入力: 原文抜粋 ----
        material_chunks = [r for r in chunk_rows if r[0] == mid]
        if material_chunks:
            sections.append("#### 原文抜粋")
            char_budget = _MAX_CHUNK_CHARS_PER_MATERIAL
            for chunk in material_chunks:
                if char_budget <= 0:
                    sections.append("... (以降省略)")
                    break
                idx = chunk[1]
                section_id = chunk[2] or ""
                text = chunk[3] or ""
                page_start = chunk[4]
                page_end = chunk[5]
                header = f"[Chunk {idx}"
                if section_id:
                    header += f" / section {section_id}"
                if page_start is not None:
                    page_info = f"page {page_start}"
                    if page_end is not None and page_end != page_start:
                        page_info += f"-{page_end}"
                    header += f" / {page_info}"
                header += "]"
                snippet = text[:char_budget]
                if len(text) > char_budget:
                    snippet += "..."
                sections.append(f"{header}\n{snippet}")
                char_budget -= len(snippet)

        # ---- 補助入力: 文書構造 (document_structure) ----
        if analysis_run:
            stage_outputs = analysis_run.get("stage_outputs") or {}
            doc_structure = (stage_outputs.get("_artifacts") or {}).get("document_structure")
            if doc_structure and isinstance(doc_structure, dict):
                struct_sections = doc_structure.get("sections") or doc_structure.get("blocks") or []
                if struct_sections:
                    sections.append("#### 文書構造（セクション一覧）")
                    for sec in struct_sections[:20]:
                        if not isinstance(sec, dict):
                            continue
                        sec_title = sec.get("title") or sec.get("heading") or sec.get("label") or ""
                        if sec_title:
                            sections.append(f"- {sec_title}")

        # ---- 概念の供給: 学ぶ単位が教える言葉（案 E・記号は含まない）----
        # 記号（``R`` / ``\lambda``）の羅列ではなく分野の言葉を先に出す。
        # 単位が無ければ区画ごと出さない（空欄を警告にしない）。
        doc_concept_terms = unit_terms_by_uuid.get(doc_uuid) or []
        if doc_concept_terms:
            sections.append(
                "#### この教材が教える言葉\n"
                + "、".join(doc_concept_terms[:_MAX_CONCEPT_TERMS_PER_MATERIAL])
            )

        # ---- fallback: 旧 knowledge_graph (Agent未実行の場合のみ) ----
        if not has_agent_data:
            logger.warning(
                "Course builder falling back to legacy documents.knowledge_graph "
                "because no agent components were found for material %s",
                mid,
            )
            if kg.get("summary"):
                sections.append(f"**概要 (legacy):** {kg['summary']}")
            if kg.get("domain"):
                sections.append(f"**分野:** {kg['domain']}")
            concepts = kg.get("concepts", [])
            if concepts:
                concept_lines = []
                for c in concepts:
                    name = c.get("name", "") if isinstance(c, dict) else str(c)
                    # 案 E: 記号（P0-3）は概念として供給しない。
                    if is_symbol_concept_name(name):
                        continue
                    desc = c.get("description", "") if isinstance(c, dict) else ""
                    ctype = c.get("type", "") if isinstance(c, dict) else ""
                    line = f"- {name}"
                    if ctype:
                        line += f" ({ctype})"
                    if desc:
                        line += f": {desc}"
                    concept_lines.append(line)
                sections.append("**主要概念 (legacy):**\n" + "\n".join(concept_lines))

        sections.append("")  # blank line separator

    # 学ぶ単位の候補は document を跨いだ通し handle（U1..Un）なので、教材ごとの
    # 区画ではなく末尾に1区画としてまとめる（handle の一意性を保つ）。
    units_block = render_unit_candidates_block(unit_candidates)
    if units_block:
        sections.append(units_block)
        sections.append("")

    # 候補表（handle → 種別・名前）を呼び出し側へ返す。プレビューで ``U3`` ではなく
    # 単位の名前を出すための材料（P2-R10）。数値（件数・order_index・confidence）は
    # 載せない（LU5）。表示テキストは untrusted 由来なので制御シーケンスを落とす。
    if unit_candidate_objects_out is not None:
        unit_candidate_objects_out.extend(unit_candidates)
    if unit_candidates_out is not None:
        for candidate in unit_candidates:
            unit_candidates_out.append({
                "handle": candidate.handle,
                "kind": candidate.unit_kind,
                "kind_label": unit_kind_label(candidate.unit_kind),
                "label": strip_control_sequences(candidate.label),
            })

    return "\n".join(sections)


class _CourseBuilderChatResponseOut(CourseBuilderChatResponse):
    """course_builder_chat レスポンス拡張（正本: assistant_common_infra_design.md §4/§6）。

    ``schemas.CourseBuilderChatResponse`` 自体はファイル所有権の都合上変更せず、
    ここでサブクラス化して ``degraded``（LLM 縮退）/ ``session_saved``
    （save_cb_session 正直化）を追加する。
    """

    degraded: bool = False
    session_saved: bool = True
    # 「学ぶ単位」の候補表（handle → 種別・名前）。プレビューが ``U3`` ではなく
    # 単位の名前を出すための材料（P2-R10・learning_units_design.md §6.2）。
    # 数値は載せない（LU5）。候補が無ければ空配列。
    unit_candidates: list[dict] = Field(default_factory=list)


# コースビルダーチャットの日次 LLM コール上限（正本: core/llm_worker/cost_gate.py の
# 共通 CostGate、day-only）。プロセスローカル・in-memory カウンタ
# （設計書 I6: 複数ワーカーで実効上限が緩む・再起動でリセットされる制約は許容）。
_course_builder_cost_gate = CostGate()

_COURSE_BUILDER_DEGRADED_MESSAGE = (
    "AI 応答を生成できませんでした。しばらくしてからもう一度お試しください。"
)

# IK-0365: 提供元の利用上限・残高切れは待っても直らない（恒常的な失敗）。教員向けの
# コースビルダーだけ、取るべき行動（管理者に知らせる）が分かる事実文に分ける。
# 数値・提供元の生メッセージ・URL は載せない。学習者向けの文面は変えない。
_COURSE_BUILDER_PROVIDER_QUOTA_MESSAGE = (
    "AI 提供元の利用上限または残高の制限で応答を生成できませんでした。"
    "システム管理者に提供元の設定・残高の確認を依頼してください。"
)

#: 提供元の利用上限・残高切れを示すメッセージ断片（小文字で照合）。
_PROVIDER_QUOTA_MESSAGE_MARKERS = ("insufficient_quota", "credit", "billing")


def _is_provider_quota_error(exc: BaseException | None) -> bool:
    """LLM 提供元の利用上限・残高切れによる失敗か（IK-0365）。

    判定は例外の型名に ``RateLimit`` を含むか、メッセージに
    ``insufficient_quota`` / ``credit`` / ``billing`` を含むか。``core.llm`` が包んで
    投げ直す場合に備え、``__cause__`` / ``__context__`` を数段たどる。判定材料の
    生メッセージは画面へ出さない（呼び出し側は固定の事実文を返す）。
    """
    seen: set[int] = set()
    current = exc
    depth = 0
    while current is not None and depth < 6 and id(current) not in seen:
        seen.add(id(current))
        if "ratelimit" in type(current).__name__.lower():
            return True
        try:
            message = str(current).lower()
        except Exception:  # noqa: BLE001 — str() が落ちる例外は判定材料にしない
            message = ""
        if any(marker in message for marker in _PROVIDER_QUOTA_MESSAGE_MARKERS):
            return True
        current = current.__cause__ or current.__context__
        depth += 1
    return False


def _course_builder_degraded_message(exc: BaseException | None) -> str:
    """コースビルダーの縮退文（失敗の種類で分ける。IK-0365）。"""
    if _is_provider_quota_error(exc):
        return _COURSE_BUILDER_PROVIDER_QUOTA_MESSAGE
    return _COURSE_BUILDER_DEGRADED_MESSAGE


def _attach_unit_identity_to_draft(course_draft: dict, candidates: list) -> None:
    """草案に「このターンの候補表」の handle → 参照キーを同梱する（IK-0371）。

    handle（``U3``）はこのターンの教材集合を並べた候補表の位置で、登録時の sources が
    違うと別の単位を指す。そこで ①``course_draft["unit_candidate_keys"]`` に対応表を置き
    ②``chapters[].topics[].units``（と ``topics[].units``）の handle を、このターンの
    候補表で引けるものだけ ``{"handle", "stable_key"}`` に直す。引けない handle は文字列の
    まま残す（参照キーを作らない = 捏造ガード）。LLM が履歴から写した
    ``unit_candidate_keys`` は信用せず、サーバの候補表で上書きする（候補表が無いターンは
    キーごと外す）。入力 dict をその場で更新する。
    """
    course_draft.pop("unit_candidate_keys", None)
    if not candidates:
        return
    course_draft["unit_candidate_keys"] = candidate_key_table(candidates)

    def _normalize_topics(topics: object) -> None:
        if not isinstance(topics, list):
            return
        for topic in topics:
            if isinstance(topic, dict) and isinstance(topic.get("units"), list):
                topic["units"] = normalize_draft_unit_refs(candidates, topic["units"])

    chapters = course_draft.get("chapters")
    if isinstance(chapters, list):
        for chapter in chapters:
            if isinstance(chapter, dict):
                _normalize_topics(chapter.get("topics"))
    _normalize_topics(course_draft.get("topics"))


def _canonical_selected_material_ids(refs: list[str]) -> list[str]:
    """選択教材の ref（material_id / documents.id の混在可）を material_id の並びへ揃える。

    解決は ``core.document_refs``（両形の突き合わせの正本）に委ねる。解決できない ref は
    元の値のまま残す（後段の可視性ゲート・存在確認がそのまま効く。DB 不達でも従来どおり）。
    """
    try:
        session = _pg_session()
        try:
            resolved = _document_refs.resolve_document_refs(session, refs)
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — fail-soft（従来の値で続ける）
        logger.warning("course builder: material ref canonicalization failed", exc_info=True)
        return list(refs)
    out: list[str] = []
    for ref in refs:
        text = str(ref or "").strip()
        material_id = (resolved.get(text) or {}).get("material_id") or text
        if material_id and material_id not in out:
            out.append(material_id)
    return out


@router.post(
    "/course-builder/chat",
    response_model=_CourseBuilderChatResponseOut,
)
def course_builder_chat(
    body: CourseBuilderChatRequest,
    current_user: dict = Depends(_require_teacher),
) -> _CourseBuilderChatResponseOut:
    """教員がAIと対話しながらコースを設計するエンドポイント。"""
    settings = get_settings()
    consume_daily_quota(
        _course_builder_cost_gate,
        user_id=current_user["id"],
        limit=int(getattr(settings, "course_builder_max_calls_per_day", 100) or 0),
        message="本日のAI呼び出し回数の上限に達しました。明日以降に再度お試しください。",
    )

    # M層 Phase 3（§6.2）: この実行だけのモデル上書き（scene "course_builder"）。
    # 未指定なら従来どおり resolve_model() の解決順序に委ねる（挙動不変）。
    _requested_model = (body.model or "").strip()
    if _requested_model:
        reason = llm_policy.validate_model_for_scene(llm_policy.SCENE_COURSE_BUILDER, _requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)
    _course_builder_override = (
        llm_policy.model_override(_requested_model, source=llm_policy.SOURCE_RUN_OVERRIDE)
        if _requested_model else nullcontext()
    )

    messages: list[dict] = [
        {"role": "system", "content": _COURSE_BUILDER_SYSTEM_PROMPT},
    ]

    # 選択教材は material_id（source_path）でも documents.id（教材一覧の document_id）でも
    # 受ける。以降の経路は source_path を前提に書かれているので、ここで1回だけ揃える
    # （IK-0550: documents.id で選ぶと教材コンテキストも sources も空になっていた）。
    if body.selected_material_ids:
        body.selected_material_ids = _canonical_selected_material_ids(body.selected_material_ids)

    # 選択教材のナレッジグラフ・チャンクテキストを含む詳細コンテキストを注入
    unit_candidates_out: list[dict] = []
    unit_candidate_objects: list = []
    if body.selected_material_ids:
        try:
            material_context = _build_material_context(
                body.selected_material_ids,
                user_id=current_user["id"],
                unit_candidates_out=unit_candidates_out,
                unit_candidate_objects_out=unit_candidate_objects,
            )
            if material_context:
                messages.append({
                    "role": "user",
                    "content": material_context
                        + "\n\n上記の教材内容に基づいてコースを設計してください。"
                        "教材に記載されている内容の範囲内で、段階的に学べるコース構成を提案してください。",
                })
                messages.append({
                    "role": "assistant",
                    "content": "承知しました。提供された教材の内容を精査し、"
                        "教材の記述に基づいたコース設計を支援します。",
                })
        except Exception:
            logger.warning("Failed to load selected materials context for course builder", exc_info=True)

    # 会話履歴のウィンドウ化（設計書 §2-2）。フロント（admin.js::sendCourseChat）が
    # course_draft を JSON 化して履歴の先頭に user/assistant 疑似ターン（draftContext /
    # draftAck の2件）を注入するため、head_keep=2 でこの2件を保護する。
    windowed_history = window_history(body.history, max_messages=20, max_chars=4000, head_keep=2)
    for turn in windowed_history:
        messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": body.message})

    degraded = False
    course_draft: dict | None = None
    try:
        with usage_context("admin:course_builder", user_id=current_user["id"]), _course_builder_override:
            raw_answer = generate_text(
                messages=messages,
                temperature=0.4,
                model=resolve_model("course_builder_llm_model", fallback="analysis"),
            )
    except Exception as exc:
        logger.exception("Course builder chat LLM call failed")
        degraded = True
        answer = _course_builder_degraded_message(exc)
    else:
        answer, course_draft = _extract_course_draft_from_answer(raw_answer)
        # IK-0883（置換の後ろ盾）: プロンプトで禁じても回答本文に handle（U141）が残ったら、
        # このターンの候補表の名前へ置き換える（handle は教員に意味を持たない番地）。
        answer = _replace_unit_handles_in_answer(answer, unit_candidate_objects)

        # IK-0371: 草案の handle をこのターンの候補表の参照キーに結び付けて運ぶ。
        if course_draft is not None:
            try:
                _attach_unit_identity_to_draft(course_draft, unit_candidate_objects)
            except Exception:  # noqa: BLE001 — 失敗しても草案は返す（登録側が最終の弁）
                logger.warning("Failed to attach unit identity to course_draft", exc_info=True)

        # 選択教材の正しい material_id を確定的に course_draft["sources"] に注入する
        if course_draft is not None and body.selected_material_ids:
            try:
                pg_session = _pg_session()
                try:
                    placeholders = ", ".join(f":mid_{i}" for i in range(len(body.selected_material_ids)))
                    params = {}
                    for i, mid in enumerate(body.selected_material_ids):
                        params[f"mid_{i}"] = mid
                    records = pg_session.execute(
                        sa_text(f"""
                            SELECT source_path, title, filename, id::text
                            FROM documents
                            WHERE source_path IN ({placeholders}) AND status = 'completed'
                        """),
                        params,
                    ).fetchall()
                finally:
                    pg_session.close()

                sources = []
                for r in records:
                    source = {
                        "material_id": r[0] or "",
                        "title": r[1] or r[2] or "",
                        "subtitle": "",
                    }
                    # document は常に document_id（documents.id）で運ぶ（IK-0550）。
                    if len(r) > 3 and r[3]:
                        source["document_id"] = str(r[3])
                    sources.append(source)
                course_draft["sources"] = sources
            except Exception:
                logger.warning("Failed to inject material sources into course_draft", exc_info=True)

    logger.info(
        "Course builder chat for user=%s, draft=%s, degraded=%s",
        current_user["id"],
        "yes" if course_draft else "no",
        degraded,
    )

    # セッション保存は履歴を丸ごと（ウィンドウ化しない）保存する。degraded ターンも
    # 通常どおり保存する（設計書 I4: 情報を落とさない）。
    session_saved = True
    if body.session_id:
        updated_history = body.history + [
            {"role": "user", "content": body.message},
            {"role": "assistant", "content": answer},
        ]
        session_saved = save_cb_session(current_user["id"], body.session_id, updated_history, course_draft)

    return _CourseBuilderChatResponseOut(
        answer=answer,
        course_draft=course_draft,
        degraded=degraded,
        session_saved=session_saved,
        unit_candidates=unit_candidates_out,
    )


# ---------------------------------------------------------------------------
# Course Builder Sessions
# ---------------------------------------------------------------------------

_FORBIDDEN_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _generate_session_display_name(source_file_name: str | None, title: str) -> str:
    """セッション表示名を <source_file>_<YYYYMMDD_HHMM>_<title_short> 形式で生成する。"""
    now_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    title_str = (title or "").strip()
    if not title_str:
        title_str = "新規コース設計"
    title_short = title_str[:20] if len(title_str) > 20 else title_str
    title_short = _FORBIDDEN_CHARS_RE.sub("_", title_short).strip("_")

    if source_file_name:
        src = _FORBIDDEN_CHARS_RE.sub("_", source_file_name.strip()).strip("_")
        src = src[:40] if len(src) > 40 else src
        return f"{src}_{now_str}_{title_short}"
    return f"{now_str}_{title_short}"


@router.post("/course-builder/sessions", response_model=CourseBuilderSessionOut, status_code=201)
def create_cb_session(
    body: CourseBuilderSessionCreate,
    current_user: dict = Depends(_require_teacher),
) -> CourseBuilderSessionOut:
    """コース構築セッションを新規作成する。"""
    session_id = str(uuid.uuid4())[:12]
    title = body.title or ""
    display_name = body.display_name or _generate_session_display_name(body.source_file_name, title)
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO course_builder_sessions
                    (id, user_id, title, history, course_draft,
                     source_file_name, display_name, status)
                VALUES (:session_id, CAST(:user_id AS uuid), :title, '[]', null,
                        :source_file_name, :display_name, 'draft')
            """),
            {
                "session_id": session_id,
                "user_id": current_user["id"],
                "title": title,
                "source_file_name": body.source_file_name,
                "display_name": display_name,
            },
        )
        row = session.execute(
            sa_text("SELECT created_at, updated_at FROM course_builder_sessions WHERE id = :id"),
            {"id": session_id},
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    created_at = row[0].isoformat() if row and row[0] else ""
    updated_at = row[1].isoformat() if row and row[1] else ""
    logger.info("Created course builder session %s for user=%s", session_id, current_user["id"])
    return CourseBuilderSessionOut(
        session_id=session_id, title=title,
        display_name=display_name, source_file_name=body.source_file_name,
        status="draft", published_course_id=None,
        created_at=created_at, updated_at=updated_at,
    )


@router.get("/course-builder/sessions", response_model=list[CourseBuilderSessionOut])
def list_cb_sessions(
    current_user: dict = Depends(_require_teacher),
) -> list[CourseBuilderSessionOut]:
    """コース構築セッション一覧を返す（更新日時の降順）。"""
    session = _pg_session()
    try:
        records = session.execute(
            sa_text("""
                SELECT id, title, created_at, updated_at,
                       source_file_name, display_name,
                       COALESCE(status, 'draft'), published_course_id
                FROM course_builder_sessions
                WHERE user_id = CAST(:user_id AS uuid)
                ORDER BY updated_at DESC
            """),
            {"user_id": current_user["id"]},
        ).fetchall()
    finally:
        session.close()
    return [
        CourseBuilderSessionOut(
            session_id=r[0],
            title=r[1] or "",
            created_at=r[2].isoformat() if r[2] else "",
            updated_at=r[3].isoformat() if r[3] else "",
            source_file_name=r[4],
            display_name=r[5],
            status=r[6] or "draft",
            published_course_id=r[7],
        )
        for r in records
    ]


@router.get("/course-builder/sessions/{session_id}")
def get_cb_session(
    session_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """コース構築セッションの詳細（履歴・draft含む）を返す。"""
    session = _pg_session()
    try:
        record = session.execute(
            sa_text("""
                SELECT id, title, history, course_draft, created_at, updated_at,
                       source_file_name, display_name,
                       COALESCE(status, 'draft'), published_course_id
                FROM course_builder_sessions
                WHERE id = :session_id AND user_id = CAST(:user_id AS uuid)
            """),
            {"session_id": session_id, "user_id": current_user["id"]},
        ).fetchone()
    finally:
        session.close()

    if not record:
        raise HTTPException(status_code=404, detail="Session not found")

    history = record[2] if isinstance(record[2], list) else (
        json.loads(record[2]) if record[2] else []
    )
    course_draft = record[3] if isinstance(record[3], dict) else (
        json.loads(record[3]) if record[3] else None
    )

    return {
        "session_id": record[0],
        "title": record[1] or "",
        "history": history,
        "course_draft": course_draft,
        "created_at": record[4].isoformat() if record[4] else "",
        "updated_at": record[5].isoformat() if record[5] else "",
        "source_file_name": record[6],
        "display_name": record[7],
        "status": record[8] or "draft",
        "published_course_id": record[9],
    }


@router.put("/course-builder/sessions/{session_id}", response_model=CourseBuilderSessionOut)
def update_cb_session(
    session_id: str,
    body: CourseBuilderSessionUpdate,
    current_user: dict = Depends(_require_teacher),
) -> CourseBuilderSessionOut:
    """コース構築セッションのタイトル・履歴・draft を更新する。"""
    session = _pg_session()
    try:
        record = session.execute(
            sa_text("""
                SELECT title, history, course_draft, created_at,
                       source_file_name, display_name,
                       COALESCE(status, 'draft'), published_course_id
                FROM course_builder_sessions
                WHERE id = :session_id AND user_id = CAST(:user_id AS uuid)
            """),
            {"session_id": session_id, "user_id": current_user["id"]},
        ).fetchone()
        if not record:
            raise HTTPException(status_code=404, detail="Session not found")

        new_title = body.title if body.title is not None else (record[0] or "")
        new_history = (
            json.dumps(body.history, ensure_ascii=False)
            if body.history is not None
            else json.dumps(
                record[1] if isinstance(record[1], list) else (json.loads(record[1]) if record[1] else []),
                ensure_ascii=False,
            )
        )
        new_draft = (
            json.dumps(body.course_draft, ensure_ascii=False)
            if body.course_draft is not None
            else (json.dumps(record[2]) if record[2] else None)
        )
        new_source_file_name = body.source_file_name if body.source_file_name is not None else record[4]
        new_display_name = body.display_name if body.display_name is not None else record[5]
        new_status = body.status if body.status is not None else (record[6] or "draft")
        new_published_course_id = (
            body.published_course_id if body.published_course_id is not None else record[7]
        )

        updated = session.execute(
            sa_text("""
                UPDATE course_builder_sessions
                SET title = :title,
                    history = CAST(:history AS jsonb),
                    course_draft = CAST(:draft AS jsonb),
                    source_file_name = :source_file_name,
                    display_name = :display_name,
                    status = :status,
                    published_course_id = :published_course_id,
                    updated_at = now()
                WHERE id = :session_id AND user_id = CAST(:user_id AS uuid)
                RETURNING updated_at
            """),
            {
                "session_id": session_id,
                "user_id": current_user["id"],
                "title": new_title,
                "history": new_history,
                "draft": new_draft,
                "source_file_name": new_source_file_name,
                "display_name": new_display_name,
                "status": new_status,
                "published_course_id": new_published_course_id,
            },
        ).fetchone()
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    created_at = record[3].isoformat() if record[3] else ""
    updated_at = updated[0].isoformat() if updated and updated[0] else ""
    return CourseBuilderSessionOut(
        session_id=session_id, title=new_title,
        display_name=new_display_name, source_file_name=new_source_file_name,
        status=new_status, published_course_id=new_published_course_id,
        created_at=created_at, updated_at=updated_at,
    )


# ---------------------------------------------------------------------------
# Course publish & unanswered queries
# ---------------------------------------------------------------------------

@router.get("/courses")
def list_teacher_courses(
    current_user: dict = Depends(_require_teacher),
) -> list[dict]:
    """教員が管理できるコース一覧を返す。"""
    session = _pg_session()
    try:
        # 修正: LEFT JOINによる行増殖を防ぎ、権限の優先順位（owner > editor > viewer）を厳密化
        records = session.execute(
            sa_text("""
                SELECT lc.id, lc.title,
                       COALESCE(lc.is_template, false) AS is_template,
                       COALESCE(lc.is_published, false) AS is_published,
                       lc.created_at, lc.updated_at,
                       CASE
                           WHEN lc.user_id = CAST(:user_id AS uuid) THEN 'owner'
                           WHEN EXISTS (
                               SELECT 1 FROM object_group_permissions cgp
                               JOIN group_members gm ON gm.group_id = cgp.group_id
                               WHERE cgp.object_type = 'course'
                                 AND cgp.object_id = lc.id
                                 AND gm.user_id = CAST(:user_id AS uuid)
                                 AND cgp.permission = 'editor'
                           ) THEN 'editor'
                           ELSE 'viewer'
                       END AS role,
                       lc.data,
                       COALESCE(lc.visibility, 'private') AS visibility,
                       lc.group_id,
                       COALESCE(lc.description, '') AS description
                FROM learning_courses lc
                WHERE lc.user_id = CAST(:user_id AS uuid)
                   OR EXISTS (
                       SELECT 1 FROM object_group_permissions cgp
                       JOIN group_members gm ON gm.group_id = cgp.group_id
                       WHERE cgp.object_type = 'course'
                         AND cgp.object_id = lc.id
                         AND gm.user_id = CAST(:user_id AS uuid)
                         AND cgp.permission IN ('editor', 'viewer')
                   )
                ORDER BY lc.updated_at DESC
            """),
            {"user_id": current_user["id"]},
        ).fetchall()
    finally:
        session.close()

    result = []
    _domain_label_cache: dict[str, str] = {}
    for r in records:
        data = r[7] if len(r) > 7 and isinstance(r[7], dict) else {}
        topics = [t for t in course_topics(data) if isinstance(t, dict)]
        bound_topics = sum(1 for t in topics if str(t.get("atlas_node_id") or "").strip())
        result.append({
            "id": r[0],
            "title": r[1],
            "is_template": bool(r[2]),
            "is_published": bool(r[3]),
            "created_at": r[4].isoformat() if r[4] else "",
            "updated_at": r[5].isoformat() if r[5] else "",
            "role": r[6],  # "owner" | "editor" | "viewer"
            # IK-0911: 役割の表示語（正本は label_vocab.COURSE_ROLE_LABELS。画面に英語を出さない）。
            "role_label": COURSE_ROLE_LABELS.get(str(r[6] or ""), ""),
            # Atlas operations dashboard projection.  These additive fields do
            # not expose course content; they only let the UI identify courses
            # whose map placement needs attention.
            "atlas_cartridge_id": course_cartridge_id(data),
            "atlas_topic_count": bound_topics,
            "topic_count": len(topics),
            # IK-0929: 画面は内部キーと比ではなく、分野の表示名と段階の語で描く。
            "atlas_domain_label": _course_atlas_domain_label(course_cartridge_id(data), _domain_label_cache),
            "atlas_binding_coverage_label": atlas_binding_coverage_label(bound_topics, len(topics)),
            # G1-1/G5-2: 公開状態・開示範囲を管理画面のコース管理テーブルで確認できるようにする。
            "visibility": (r[8] if len(r) > 8 else None) or "private",
            "group_id": str(r[9]) if len(r) > 9 and r[9] else None,
            # 学習マップ編集の「このコースから新しい分野マップを作る」prefill 用 (§2.3)。
            # description 列が空なら course_data 側の description に縮退する。
            "description": (str(r[10]) if len(r) > 10 and r[10] else "")
            or str(data.get("description") or ""),
            # M層 Phase 3（§6.4）: コース単位のモデル上書き（現状 "learning_chat" のみ
            # 意味を持つ）。教員向け（本ルートは _require_teacher）専用の投影で、
            # 学生向け LearningCourseDetail には出さない（M9）。空 dict = 上書きなし
            # （システム既定に従う）。実効モデル・出所は GET /api/admin/llm-models/catalog
            # 側で解決するため、ここでは生の上書き値のみを返す。
            "llm_models": course_llm_models(data),
            # Phase 0b（discuss_opening_authoring_design.md §2 最下段）: discuss 開幕画面の
            # 「このコースで議論したいこと」。教員の任意入力で、コース管理タブの編集
            # モーダルが現在値の prefill に使う（保存は PUT /api/learning/courses/{id}）。
            "course_focus": course_focus(data),
        })
    return result


@router.get("/courses/{course_id}/draft-format")
def get_course_as_draft(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """登録済みコースのデータを course_draft 形式に変換して返す。

    Course Builder にインポートするためのアダプタエンドポイント。
    所有者に加え、editor 権限グループのメンバーもアクセスできる。
    """
    if not user_can_edit_course(current_user["id"], course_id):
        raise HTTPException(status_code=404, detail="Course not found")

    session = _pg_session()
    try:
        record = session.execute(
            sa_text("""
                SELECT data, title FROM learning_courses
                WHERE id = :course_id
                LIMIT 1
            """),
            {"course_id": course_id},
        ).fetchone()
    finally:
        session.close()

    if not record:
        raise HTTPException(status_code=404, detail="Course not found")

    data = record[0] if isinstance(record[0], dict) else (
        json.loads(record[0]) if record[0] else {}
    )
    course_title = record[1] or _course_title(data)

    # --- Convert registered course data → course_draft format ---
    topics = course_topics(data)
    chapters_raw = course_chapters(data)

    # Group topics by chapter_index
    chapter_topics: dict[int, list] = {}
    for t in topics:
        ci = t.get("chapter_index", 0)
        if ci not in chapter_topics:
            chapter_topics[ci] = []
        prereqs = []
        for p in t.get("prerequisites", []):
            name = p.get("name", "") if isinstance(p, dict) else str(p)
            if name:
                prereqs.append(name)
        chapter_topics[ci].append({
            "title": t.get("title", ""),
            "prerequisites": prereqs,
        })

    # Build chapters with topics
    chapters = []
    for ci, ch in enumerate(chapters_raw):
        chapters.append({
            "title": ch.get("title", ""),
            "topics": chapter_topics.get(ci, []),
        })

    # Build concepts
    concepts = []
    for c in data.get("concepts", []):
        concepts.append({
            "name": c.get("name", ""),
            "children": c.get("children", []),
        })

    # Build sources
    sources = []
    for s in course_sources(data):
        sources.append({
            "title": s.get("title", ""),
            "subtitle": s.get("subtitle", ""),
            "license": s.get("license", ""),
            "used_section": s.get("used_section", ""),
            "material_id": s.get("material_id", ""),
        })

    draft = {
        "title": course_title,
        "domain": data.get("domain", ""),
        "target_audience": data.get("target_audience", ""),
        "goal": data.get("goal", ""),
        "prerequisites": [],
        "chapters": chapters,
        "concepts": concepts,
        "sources": sources,
    }

    return {
        "course_id": course_id,
        "course_title": course_title,
        "course_draft": draft,
    }


# ---------------------------------------------------------------------------
# Course × Group Permissions (Issue #125)
# ---------------------------------------------------------------------------


@router.get(
    "/courses/{course_id}/groups",
    response_model=list[CourseGroupPermissionOut],
)
def list_course_group_permissions(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> list[CourseGroupPermissionOut]:
    """コースに紐づくグループ権限マッピングの一覧を返す。

    所有者、editor/viewer 権限グループのメンバーいずれもが現在の共有設定を
    参照できる（表示用）。変更は所有者のみ。
    """
    if not user_can_view_course(current_user["id"], course_id):
        raise HTTPException(status_code=404, detail="Course not found")
    rows = get_course_group_permissions(course_id)
    return [CourseGroupPermissionOut(**r) for r in rows]


@router.post(
    "/courses/{course_id}/groups",
    response_model=CourseGroupPermissionOut,
    status_code=201,
)
def upsert_course_group_permission(
    course_id: str,
    body: CourseGroupPermissionUpsertRequest,
    current_user: dict = Depends(_require_teacher),
) -> CourseGroupPermissionOut:
    """コースにグループ権限を付与する（既存なら権限を更新）。

    共有設定の変更はコースの所有者のみ可能。
    """
    if body.permission not in ("viewer", "editor"):
        raise HTTPException(
            status_code=400, detail="permission must be 'viewer' or 'editor'",
        )
    if not user_owns_course(current_user["id"], course_id):
        raise HTTPException(status_code=404, detail="Course not found")

    session = _pg_session()
    try:
        group_row = session.execute(
            sa_text("SELECT name FROM groups WHERE id = CAST(:gid AS uuid) LIMIT 1"),
            {"gid": body.group_id},
        ).fetchone()
        if not group_row:
            raise HTTPException(status_code=404, detail="Group not found")

        row = session.execute(
            sa_text("""
                INSERT INTO object_group_permissions
                    (object_type, object_id, group_id, permission)
                VALUES ('course', :course_id, CAST(:gid AS uuid), :permission)
                ON CONFLICT (object_type, object_id, group_id) DO UPDATE
                SET permission = EXCLUDED.permission,
                    updated_at = now()
                RETURNING object_id, group_id, permission, created_at, updated_at
            """),
            {
                "course_id": course_id,
                "gid": body.group_id,
                "permission": body.permission,
            },
        ).fetchone()
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    logger.info(
        "Course %s group permission set: group=%s permission=%s by user=%s",
        course_id, body.group_id, body.permission, current_user["id"],
    )
    return CourseGroupPermissionOut(
        course_id=row[0],
        group_id=str(row[1]),
        group_name=group_row[0] or "",
        permission=row[2],
        created_at=row[3].isoformat() if row[3] else "",
        updated_at=row[4].isoformat() if row[4] else "",
    )


@router.delete("/courses/{course_id}/groups/{group_id}")
def delete_course_group_permission(
    course_id: str,
    group_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """コースからグループ権限マッピングを削除する。

    共有設定の変更はコースの所有者のみ可能。
    """
    if not user_owns_course(current_user["id"], course_id):
        raise HTTPException(status_code=404, detail="Course not found")

    session = _pg_session()
    try:
        result = session.execute(
            sa_text("""
                DELETE FROM object_group_permissions
                WHERE object_type = 'course' AND object_id = :course_id
                  AND group_id = CAST(:gid AS uuid)
                RETURNING object_id
            """),
            {"course_id": course_id, "gid": group_id},
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    if not result:
        raise HTTPException(status_code=404, detail="Permission mapping not found")
    logger.info(
        "Course %s group permission removed: group=%s by user=%s",
        course_id, group_id, current_user["id"],
    )
    return {"course_id": course_id, "group_id": group_id, "deleted": True}


# ---------------------------------------------------------------------------
# ドキュメント（教材・パイプライン成果）× グループ 共有（migration 044、旧 035）
# ---------------------------------------------------------------------------
# コースを作らずに解析成果（theory_components / theory_claims / graphs / analysis_runs、
# すべて document_id 由来）を指定グループへ共有する。object_group_permissions
# （object_type='document'）を使う。


@router.get(
    "/documents/{document_id}/groups",
    response_model=list[DocumentGroupPermissionOut],
)
def list_document_group_permissions(
    document_id: str,
    current_user: dict = Depends(_require_teacher),
) -> list[DocumentGroupPermissionOut]:
    """ドキュメントに紐づくグループ共有設定の一覧を返す。

    閲覧可能な者（所有者・共有先グループメンバー）は現在の設定を参照できる。変更は所有者のみ。
    """
    if not user_can_view_document(current_user["id"], document_id):
        raise HTTPException(status_code=404, detail="Document not found")
    rows = get_document_group_permissions(document_id)
    return [DocumentGroupPermissionOut(**r) for r in rows]


@router.post(
    "/documents/{document_id}/groups",
    response_model=DocumentGroupPermissionOut,
    status_code=201,
)
def upsert_document_group_permission(
    document_id: str,
    body: DocumentGroupPermissionUpsertRequest,
    current_user: dict = Depends(_require_teacher),
) -> DocumentGroupPermissionOut:
    """ドキュメントの解析成果をグループへ共有する（既存なら権限を更新）。共有設定の変更は所有者のみ。"""
    if body.permission not in ("viewer", "editor"):
        raise HTTPException(
            status_code=400, detail="permission must be 'viewer' or 'editor'",
        )
    doc = _resolve_document(document_id)
    if not doc or not user_owns_document(current_user["id"], document_id):
        raise HTTPException(status_code=404, detail="Document not found")

    session = _pg_session()
    try:
        group_row = session.execute(
            sa_text("SELECT name FROM groups WHERE id = CAST(:gid AS uuid) LIMIT 1"),
            {"gid": body.group_id},
        ).fetchone()
        if not group_row:
            raise HTTPException(status_code=404, detail="Group not found")

        row = session.execute(
            sa_text("""
                INSERT INTO object_group_permissions
                    (object_type, object_id, group_id, permission)
                VALUES ('document', CAST(:did AS uuid)::text, CAST(:gid AS uuid), :permission)
                ON CONFLICT (object_type, object_id, group_id) DO UPDATE
                SET permission = EXCLUDED.permission,
                    updated_at = now()
                RETURNING object_id, group_id, permission, created_at, updated_at
            """),
            {"did": doc["id"], "gid": body.group_id, "permission": body.permission},
        ).fetchone()
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # 監査: 共有付与を theory_review_events に記録（entity_type='document_share'）
    record_review_event(
        AUDIT_ENTITY_DOCUMENT_SHARE, doc["id"], "", body.permission, current_user["id"],
        {"group_id": body.group_id, "action": "grant"},
    )
    logger.info(
        "Document %s group permission set: group=%s permission=%s by user=%s",
        doc["id"], body.group_id, body.permission, current_user["id"],
    )
    return DocumentGroupPermissionOut(
        document_id=str(row[0]),
        group_id=str(row[1]),
        group_name=group_row[0] or "",
        permission=row[2],
        created_at=row[3].isoformat() if row[3] else "",
        updated_at=row[4].isoformat() if row[4] else "",
    )


@router.delete("/documents/{document_id}/groups/{group_id}")
def delete_document_group_permission(
    document_id: str,
    group_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """ドキュメントからグループ共有を解除する。共有設定の変更は所有者のみ。"""
    doc = _resolve_document(document_id)
    if not doc or not user_owns_document(current_user["id"], document_id):
        raise HTTPException(status_code=404, detail="Document not found")

    session = _pg_session()
    try:
        result = session.execute(
            sa_text("""
                DELETE FROM object_group_permissions
                WHERE object_type = 'document' AND object_id = CAST(:did AS uuid)::text
                  AND group_id = CAST(:gid AS uuid)
                RETURNING object_id
            """),
            {"did": doc["id"], "gid": group_id},
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    if not result:
        raise HTTPException(status_code=404, detail="Permission mapping not found")
    record_review_event(
        AUDIT_ENTITY_DOCUMENT_SHARE, doc["id"], "shared", "removed", current_user["id"],
        {"group_id": group_id, "action": "revoke"},
    )
    logger.info(
        "Document %s group permission removed: group=%s by user=%s",
        doc["id"], group_id, current_user["id"],
    )
    return {"document_id": doc["id"], "group_id": group_id, "deleted": True}


# ---------------------------------------------------------------------------
# 図画像（画像パイプライン §4-3 / §7、migration 041）
# ---------------------------------------------------------------------------
# _ensure_document_viewable（routes/theory_components.py）を必ず通す（原則7:
# 抽出画像は元 document の権限を継承する）。document_id は UUID / material_id の
# どちらでも解決できるが、document_figures.document_id は常に documents.id
# （UUID 文字列）で保存されている（figure_image_extraction が orchestrator の
# document_id=doc_id をそのまま使うため）ので、chunks から解決した canonical な
# document_id で照会する。


def _canonical_document_id(chunks: list[dict], fallback: str) -> str:
    for chunk in chunks:
        did = chunk.get("document_id")
        if did:
            return did
    return fallback


@router.get("/documents/{document_id}/figures")
def list_document_figures(
    document_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """図画像一覧（caption・抽出方式・装置候補つき）を返す。"""
    chunks = _ensure_document_viewable(document_id, current_user)
    canonical_document_id = _canonical_document_id(chunks, document_id)

    rows = [row for row in load_document_figures(canonical_document_id) if is_listed_figure(row)]

    # 採用 run の apparatus_semantics artifact から figure_id 単位の候補を拾う
    # （無ければ空リスト。apparatus_semantics は常に review_required 系の
    # candidate であり、ここでは表示用に必要なフィールドだけを抜粋する）。
    # run の選び方は成果物参照の正本 document_run_artifacts（adopted）に従う
    # （知識構造の見直し 2026-09-12 C-8）。
    apparatus_by_figure: dict[str, list[dict]] = {}
    try:
        artifacts = document_run_artifacts(canonical_document_id)
        apparatus_artifact = artifacts.get("apparatus_semantics") or {}
        for record in apparatus_artifact.get("apparatus_records") or []:
            fig_id = str(record.get("figure_id") or "")
            if not fig_id:
                continue
            apparatus_by_figure.setdefault(fig_id, []).append({
                "apparatus_name_candidate": record.get("apparatus_name_candidate", ""),
                "match_status": record.get("match_status", "unknown"),
                "parts": [
                    {
                        "name": p.get("name", ""),
                        "role": p.get("role", ""),
                        # Phase 2 拡張（label_ref/expanded_name/bbox/evidence_quote/reason/confidence）。
                        # 旧 artifact にはキーが無いため .get() でデフォルトを与える（情報を落とさない）。
                        "label_ref": p.get("label_ref"),
                        "expanded_name": p.get("expanded_name", ""),
                        "bbox": p.get("bbox"),
                        "evidence_quote": p.get("evidence_quote", ""),
                        "reason": p.get("reason", ""),
                        "confidence": p.get("confidence", 0.0),
                    }
                    for p in (record.get("parts") or [])
                    if isinstance(p, dict)
                ],
                "confidence": record.get("confidence", 0.0),
                "review_status": record.get("review_status", "review_required"),
                "matched_library_entry_id": record.get("matched_library_entry_id"),
            })
    except Exception:
        logger.warning(
            "list_document_figures: failed to load apparatus candidates for document=%s",
            canonical_document_id, exc_info=True,
        )

    figures = []
    for row in rows:
        fig_id = str(row.get("id") or "")
        figures.append({
            "id": fig_id,
            "figure_key": row.get("figure_key"),
            "figure_label": row.get("figure_label"),
            "page": row.get("page"),
            "caption_text": row.get("caption_text"),
            "extraction_method": row.get("extraction_method"),
            "region_confidence": row.get("region_confidence"),
            "status": row.get("status"),
            "image_url": f"/api/admin/documents/{document_id}/figures/{fig_id}/image",
            "bbox": row.get("bbox"),
            "inner_labels": row.get("inner_labels") or [],
            "apparatus_candidates": apparatus_by_figure.get(fig_id, []),
        })
    return {"figures": figures}


@router.get("/documents/{document_id}/figures/{figure_id}/image")
def get_document_figure_image(
    document_id: str,
    figure_id: str,
    current_user: dict = Depends(_require_teacher),
) -> Response:
    """図画像そのものを配信する（MinIO bucket figure-images）。"""
    chunks = _ensure_document_viewable(document_id, current_user)
    canonical_document_id = _canonical_document_id(chunks, document_id)

    rows = load_document_figures(canonical_document_id)
    row = next((r for r in rows if str(r.get("id")) == figure_id), None)
    if not row or not row.get("minio_key"):
        raise HTTPException(status_code=404, detail="Figure not found")

    try:
        image_bytes = get_storage_client().get_object("figure-images", row["minio_key"])
    except Exception:
        logger.warning(
            "get_document_figure_image: MinIO fetch failed document=%s figure=%s",
            canonical_document_id, figure_id, exc_info=True,
        )
        raise HTTPException(status_code=404, detail="Figure image not found")

    return Response(content=image_bytes, media_type="image/png")


@router.delete("/courses/{course_id}")
def delete_course(
    course_id: str,
    body: DeleteConfirmRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """コースを削除する。

    confirm_name がコースタイトルと一致しない場合は 400 を返す。
    所有者、または editor 権限グループのメンバーのみ削除可能。
    """
    if not user_can_edit_course(current_user["id"], course_id):
        raise HTTPException(status_code=404, detail="Course not found")

    session = _pg_session()
    try:
        record = session.execute(
            sa_text("""
                SELECT id, title FROM learning_courses
                WHERE id = :course_id
                LIMIT 1
            """),
            {"course_id": course_id},
        ).fetchone()

        if not record:
            raise HTTPException(status_code=404, detail="Course not found")

        course_title = record[1] or ""
        if body.confirm_name != course_title:
            raise HTTPException(
                status_code=400,
                detail="確認用の名前が一致しません。正確なコース名を入力してください。",
            )

        # V層（migration 037）: 削除でグループ権限が消える前に通知宛先を集めておく
        course_recipients = _versioning_collect_recipients("course", course_id)

        # 関連する学習チャット履歴を削除
        session.execute(
            sa_text("DELETE FROM learning_chat_history WHERE course_id = :cid"),
            {"cid": course_id},
        )
        # object_group_permissions は course_id への FK が無いポリモーフィック
        # テーブルなので明示削除する（孤児防止。migration 044。旧テーブルは
        # learning_courses への FK CASCADE で自動的に消えていた）。
        session.execute(
            sa_text(
                "DELETE FROM object_group_permissions "
                "WHERE object_type = 'course' AND object_id = :course_id"
            ),
            {"course_id": course_id},
        )
        # 教材図（course_teaching_figures / teaching_figure_suggestions、migration 063）も
        # course_id への FK が無いため明示削除する（教材図スタジオ設計書 §3.1）。
        teaching_figure_keys = list(
            _teaching_figures_store.delete_figures_for_course(session, course_id) or []
        )
        # コース削除
        session.execute(
            sa_text("DELETE FROM learning_courses WHERE id = :course_id"),
            {"course_id": course_id},
        )
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # MinIO オブジェクトは commit 後に best-effort で削除する。
    _remove_teaching_figure_objects(teaching_figure_keys)

    logger.info("Course %s (%s) deleted by user=%s", course_id, course_title, current_user["id"])
    # V層（migration 037）: コースの共有版状態を掃除し購読者へ通知する（orphan gap 解消）
    _versioning_teardown_after_delete(
        [("course", course_id)], primary_recipients=course_recipients, actor=current_user["id"],
    )
    return {"course_id": course_id, "deleted": True}


@router.get("/courses/{course_id}/unanswered-queries")
def list_unanswered_queries(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> list[dict]:
    """コースに紐づくつまづきデータ（RAG未回答クエリ）を返す。

    学生の表示名と質問本文を返すため、`_require_teacher`（ロール）だけでは足りない。
    course owner / editor（SYSTEM_ADMIN は可）を SQL 実行より先に要求し、権限が
    無ければ空配列ではなく 404 にする（件数・学生名・質問・日時のいずれも返さない）。
    """
    _require_editable_course_or_404(course_id, current_user)

    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT uql.id, uql.topic_id, uql.question, uql.asked_at,
                       COALESCE(NULLIF(BTRIM(u.profile_name), ''), '') AS student_name
                FROM unanswered_query_logs uql
                JOIN users u ON uql.user_id = u.id
                WHERE uql.course_id = :course_id
                ORDER BY uql.asked_at DESC
                LIMIT 200
            """),
            {"course_id": course_id},
        ).fetchall()
    finally:
        session.close()
    return [
        {
            "id": r[0],
            "topic_id": r[1],
            "question": r[2],
            "asked_at": r[3].isoformat() if r[3] else "",
            # IK-1007: 学生の名前は本人が登録した名前だけ（ログイン ID を教員へ出さない）。
            "student_name": r[4] or ACCOUNT_NAME_UNREGISTERED,
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# System Statistics (Issue #144)
# ---------------------------------------------------------------------------


@router.get("/system/materials-stats")
def get_materials_stats(
    current_user: dict = Depends(_require_system_admin),
) -> list[dict]:
    """全コースのパイプライン進捗・利用統計を返す（SYSTEM_ADMIN 専用）。"""
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                WITH CourseSources AS (
                    SELECT
                        lc.id::text AS course_id,
                        (src->>'material_id') AS material_id
                    FROM learning_courses lc,
                    LATERAL jsonb_array_elements(
                        CASE WHEN jsonb_typeof(lc.data->'sources') = 'array'
                             THEN lc.data->'sources'
                             ELSE '[]'::jsonb
                        END
                    ) AS src
                    WHERE src->>'material_id' IS NOT NULL
                ),
                ChunkStats AS (
                    SELECT
                        cs.course_id,
                        COUNT(DISTINCT c.id) AS total_chunks,
                        COUNT(DISTINCT CASE
                            WHEN c.smiles_dsl IS NOT NULL AND c.smiles_dsl != '' THEN c.id
                        END) AS structure_chunks,
                        COUNT(DISTINCT CASE
                            WHEN c.spoken_text IS NOT NULL AND c.spoken_text != '' THEN c.id
                        END) AS script_chunks,
                        COUNT(DISTINCT a.chunk_id) AS audio_chunks
                    FROM CourseSources cs
                    JOIN chunks c ON c.material_id = cs.material_id
                    LEFT JOIN lecture_audio_cache a ON a.chunk_id = c.id
                    WHERE c.text IS NOT NULL AND c.text != ''
                    GROUP BY cs.course_id
                ),
                SectionStats AS (
                    SELECT
                        cs.course_id,
                        COUNT(DISTINCT (
                            COALESCE(c.document_id::text, c.material_id, '') || ':' ||
                            CASE
                                WHEN c.page_start IS NOT NULL THEN 'page_' || c.page_start::text
                                ELSE 'section_' || (floor(COALESCE(c.chunk_index, 0) / 4.0)::int + 1)::text
                            END
                        )) AS total_sections
                    FROM CourseSources cs
                    JOIN chunks c ON c.material_id = cs.material_id
                    WHERE c.text IS NOT NULL AND c.text != ''
                    GROUP BY cs.course_id
                ),
                ClaimStats AS (
                    SELECT
                        cs.course_id,
                        COUNT(DISTINCT tc.chunk_id) AS claim_chunks
                    FROM CourseSources cs
                    JOIN chunks c ON c.material_id = cs.material_id
                    JOIN theory_claims_live tc ON tc.chunk_id = c.id
                    GROUP BY cs.course_id
                ),
                ComponentStats AS (
                    SELECT
                        course_id,
                        COUNT(DISTINCT source_scope->>'section_id') AS component_sections
                    FROM theory_components_live
                    WHERE source_scope->>'level' = 'section'
                    GROUP BY course_id
                ),
                GraphStats AS (
                    SELECT
                        course_id,
                        COUNT(DISTINCT document_id) AS graph_documents
                    FROM theory_component_graphs
                    GROUP BY course_id
                ),
                DocumentStats AS (
                    SELECT
                        cs.course_id,
                        COUNT(DISTINCT COALESCE(c.document_id::text, c.material_id)) AS total_documents
                    FROM CourseSources cs
                    JOIN chunks c ON c.material_id = cs.material_id
                    WHERE c.text IS NOT NULL AND c.text != ''
                    GROUP BY cs.course_id
                ),
                EnrolledStats AS (
                    SELECT
                        ls.course_id,
                        COUNT(DISTINCT ls.user_id) AS enrolled_students
                    FROM learning_states ls
                    GROUP BY ls.course_id
                ),
                ChatStats AS (
                    SELECT
                        lch.course_id,
                        COALESCE(SUM(jsonb_array_length(lch.history)), 0) AS chat_count
                    FROM learning_chat_history lch
                    GROUP BY lch.course_id
                ),
                ActiveTasks AS (
                    SELECT DISTINCT ON (result_data->>'course_id')
                        result_data->>'course_id' AS course_id,
                        task_type
                    FROM background_tasks
                    WHERE status IN ('pending', 'processing')
                      AND result_data IS NOT NULL
                      AND result_data->>'course_id' IS NOT NULL
                    ORDER BY result_data->>'course_id', created_at DESC
                )
                SELECT
                    lc.id::text AS course_id,
                    lc.title,
                    u.display_name AS uploaded_by,
                    lc.created_at,
                    COALESCE(cs.total_chunks, 0) AS chunk_count,
                    CASE
                        WHEN COALESCE(cs.total_chunks, 0) = 0 THEN 0.0
                        ELSE ROUND(COALESCE(cs.structure_chunks, 0)::numeric / cs.total_chunks * 100, 1)
                    END AS structure_progress,
                    CASE
                        WHEN COALESCE(cs.total_chunks, 0) = 0 THEN 0.0
                        ELSE ROUND(COALESCE(claims.claim_chunks, 0)::numeric / cs.total_chunks * 100, 1)
                    END AS claim_progress,
                    CASE
                        WHEN COALESCE(sections.total_sections, 0) = 0 THEN 0.0
                        ELSE ROUND(COALESCE(components.component_sections, 0)::numeric / sections.total_sections * 100, 1)
                    END AS component_progress,
                    CASE
                        WHEN COALESCE(docs.total_documents, 0) = 0 THEN 0.0
                        ELSE ROUND(COALESCE(graphs.graph_documents, 0)::numeric / docs.total_documents * 100, 1)
                    END AS graph_progress,
                    CASE
                        WHEN COALESCE(cs.total_chunks, 0) = 0 THEN 0.0
                        ELSE ROUND(cs.script_chunks::numeric / cs.total_chunks * 100, 1)
                    END AS script_progress,
                    CASE
                        WHEN COALESCE(cs.total_chunks, 0) = 0 THEN 0.0
                        ELSE ROUND(COALESCE(cs.audio_chunks, 0)::numeric / cs.total_chunks * 100, 1)
                    END AS audio_progress,
                    COALESCE(es.enrolled_students, 0) AS enrolled_students,
                    COALESCE(chats.chat_count, 0) AS chat_count,
                    active.task_type AS active_task_type
                FROM learning_courses lc
                LEFT JOIN users u ON u.id = lc.user_id
                LEFT JOIN ChunkStats cs ON cs.course_id = lc.id::text
                LEFT JOIN SectionStats sections ON sections.course_id = lc.id::text
                LEFT JOIN ClaimStats claims ON claims.course_id = lc.id::text
                LEFT JOIN ComponentStats components ON components.course_id = lc.id::text
                LEFT JOIN GraphStats graphs ON graphs.course_id = lc.id::text
                LEFT JOIN DocumentStats docs ON docs.course_id = lc.id::text
                LEFT JOIN EnrolledStats es ON es.course_id = lc.id
                LEFT JOIN ChatStats chats ON chats.course_id = lc.id
                LEFT JOIN ActiveTasks active ON active.course_id = lc.id::text
                ORDER BY lc.created_at DESC
            """),
        ).fetchall()
    finally:
        session.close()

    return [
        {
            "course_id": r[0],
            "title": r[1] or "",
            "uploaded_by": r[2] or "",
            "created_at": r[3].isoformat() if r[3] else "",
            "chunk_count": int(r[4]) if r[4] else 0,
            "structure_progress": float(r[5]) if r[5] is not None else 0.0,
            "claim_progress": float(r[6]) if r[6] is not None else 0.0,
            "component_progress": float(r[7]) if r[7] is not None else 0.0,
            "graph_progress": float(r[8]) if r[8] is not None else 0.0,
            "script_progress": float(r[9]) if r[9] is not None else 0.0,
            "audio_progress": float(r[10]) if r[10] is not None else 0.0,
            "enrolled_students": int(r[11]) if r[11] else 0,
            "chat_count": int(r[12]) if r[12] else 0,
            "active_task_type": r[13] or "",
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# User Management
# ---------------------------------------------------------------------------


# --- アカウントライフサイクル管理の共通部品 -------------------------------------
# 正本: docs/features/account_lifecycle_management_design.md §5（API 設計）。
#
# 権限の原則: 学生アカウントへの操作（一覧・停止・再開）は TEACHER 以上、
# 教員・管理者アカウントへの操作は SYSTEM_ADMIN のみ。パスワードリセット・個票照会・
# 削除・移管は対象ロールを問わず SYSTEM_ADMIN のみ（§14-1 裁定 / AL7）。
# **対象ユーザーのロールはリクエストではなく必ず DB から読んで判定する**（fail-closed）。

_DB_ROLE_LEARNER = role_policy.DB_ROLE_LEARNER
_DB_ROLE_RESEARCHER = role_policy.DB_ROLE_RESEARCHER
_DB_ROLE_INSTRUCTOR = role_policy.DB_ROLE_INSTRUCTOR
_DB_ROLE_ADMIN = role_policy.DB_ROLE_ADMIN
#: users.role の全語彙（DB 語彙。API の role パラメータもこの語彙で受ける。正本は core/role_policy.py）。
_DB_ROLES = role_policy.DB_ROLES
#: SYSTEM_ADMIN のみが操作できる対象ロール（研究者・教員・管理者アカウント。RC6: 教員は研究者を
#: 停止できず、一覧にも見えない）。
_ELEVATED_DB_ROLES = (_DB_ROLE_RESEARCHER, _DB_ROLE_INSTRUCTOR, _DB_ROLE_ADMIN)
#: 所有物の移管先にできるロール（コースを含むので教える権能を持つ人に限る。v1 は従来どおり）。
_TRANSFER_DESTINATION_DB_ROLES = (_DB_ROLE_INSTRUCTOR, _DB_ROLE_ADMIN)
#: ロールの変更（RC8）で行き来できるロール。管理者への昇格・管理者からの降格はこの API で扱わない。
_CHANGEABLE_DB_ROLES = (_DB_ROLE_LEARNER, _DB_ROLE_RESEARCHER, _DB_ROLE_INSTRUCTOR)

#: bootstrap Administrator の同定（§14-5 裁定: 固定名一致。is_bootstrap 列は追加しない）。
BOOTSTRAP_ADMIN_DISPLAY_NAME = "Administrator"

_USER_LIST_LIMIT_DEFAULT = 50
_USER_LIST_LIMIT_MAX = 200
_ACTIVITY_LIMIT_DEFAULT = 50
_ACTIVITY_LIMIT_MAX = 100
_MIN_PASSWORD_LENGTH = 8
#: 個票の LLM 利用サマリの集計窓（日）。設計書 §7.3。
_ACTIVITY_USAGE_WINDOW_DAYS = 30
#: 個票の LLM 利用サマリで返す feature の件数（設計書 §7.3「上位 5 件」）。
_ACTIVITY_TOP_FEATURES = 5
_MAX_GRACE_DAYS = 365

_USER_COLUMNS_SQL = """
    id::text, display_name, email, role, status,
    created_at, last_login_at, last_seen_at, status_reason, purge_after,
    profile_name
"""


def _iso(value) -> str | None:
    """timestamptz を ISO 文字列にする（None は None のまま）。"""
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _user_row_to_dict(row) -> dict:
    """`_USER_COLUMNS_SQL` の 1 行を dict にする（role はアプリ語彙へ変換）。"""
    return {
        "id": str(row[0]),
        "username": row[1] or "",
        "email": row[2] or "",
        "db_role": row[3] or _DB_ROLE_LEARNER,
        "role": _pg_role_to_app_role(row[3] or _DB_ROLE_LEARNER),
        "status": row[4] or account_status.ACCOUNT_STATUS_ACTIVE,
        "created_at": _iso(row[5]),
        "last_login_at": _iso(row[6]),
        "last_seen_at": _iso(row[7]),
        "status_reason": row[8] or "",
        "purge_after": _iso(row[9]),
        # migration 094: 本人が登録した人に見せる名前（空 = 登録なし。ログインの照合列とは別）。
        "profile_name": (row[10] or "") if len(row) > 10 else "",
    }


def _load_user_or_404(session, user_id: str) -> dict:
    """対象ユーザーを DB から読む。不在・不正な id は 404 統一（存在を教えない）。"""
    try:
        uuid.UUID(str(user_id))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=404, detail="対象のユーザーが見つかりません。")
    row = session.execute(
        sa_text(f"SELECT {_USER_COLUMNS_SQL} FROM users WHERE id = CAST(:uid AS uuid)"),
        {"uid": str(user_id)},
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="対象のユーザーが見つかりません。")
    return _user_row_to_dict(row)


def _require_role_for_target(current_user: dict, target: dict) -> None:
    """対象が教員・管理者なら SYSTEM_ADMIN を要求する（DB の role で判定・fail-closed）。"""
    if target["db_role"] in _ELEVATED_DB_ROLES and current_user.get("role") != ROLE_SYSTEM_ADMIN:
        raise HTTPException(status_code=403, detail="System admin role required")


def _guard_lockout(current_user: dict, target: dict) -> None:
    """自分自身と bootstrap Administrator への停止・削除を拒否する（AL10）。"""
    if str(target["id"]) == str(current_user.get("id")):
        raise HTTPException(
            status_code=422,
            detail="自分自身のアカウントは停止・削除できません。別の管理者に依頼してください。",
        )
    if target["username"] == BOOTSTRAP_ADMIN_DISPLAY_NAME:
        raise HTTPException(
            status_code=422,
            detail="初期管理者アカウント（Administrator）は停止・削除できません。",
        )


def _status_response(target: dict, **overrides) -> UserStatusResponse:
    payload = {
        "id": target["id"],
        "username": target["username"],
        "role": target["role"],
        "status": target["status"],
        "status_reason": target["status_reason"],
        "purge_after": target["purge_after"],
    }
    payload.update(overrides)
    return UserStatusResponse(**payload)


def _apply_status_change(
    session,
    target: dict,
    *,
    new_status: str,
    actor_id: str,
    reason: str | None = None,
    purge_after=None,
) -> None:
    """users の状態列だけを更新する。

    **所有権（documents.uploaded_by / learning_courses.user_id）・可視性・グループ・
    共有・受講状態には一切触らない**（AL2。所有列を触ると共有先教員の閲覧と学習者の
    受講が全滅する）。
    """
    session.execute(
        sa_text("""
            UPDATE users
            SET status = :status,
                status_changed_at = now(),
                status_changed_by = CAST(:by AS uuid),
                status_reason = COALESCE(:reason, status_reason),
                purge_after = :purge_after,
                updated_at = now()
            WHERE id = CAST(:uid AS uuid)
        """),
        {
            "status": new_status,
            "by": actor_id or None,
            "reason": reason,
            "purge_after": purge_after,
            "uid": target["id"],
        },
    )


def _audit_account(target: dict, old_status: str, new_status: str, actor_id: str,
                   action: str, extra: dict | None = None) -> None:
    """アカウント状態変更を監査記帳する。

    **資格情報（平文パスワード・ハッシュ）を metadata に入れない**（AL4）。
    """
    metadata = {"action": action, "target_role": target["db_role"]}
    if extra:
        metadata.update(extra)
    record_review_event(
        AUDIT_ENTITY_USER_ACCOUNT, target["id"], old_status, new_status, actor_id, metadata,
    )


@router.post("/users/student", response_model=UserOut, status_code=201)
def create_student(
    body: CreateUserRequest,
    current_user: dict = Depends(_require_teacher),
) -> UserOut:
    """教員が学生アカウントを作成する。"""
    session = _pg_session()
    try:
        existing = session.execute(
            sa_text("SELECT id FROM users WHERE display_name = :username LIMIT 1"),
            {"username": body.username},
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Username already taken")
        # email も UNIQUE 制約を持つ。事前チェックしないと DB 例外 → 500 になる（§2.6-①）。
        if session.execute(
            sa_text("SELECT id FROM users WHERE email = :email LIMIT 1"),
            {"email": body.email},
        ).fetchone():
            raise HTTPException(status_code=409, detail="Email already registered")

        user_id = uuid.uuid4()
        hashed_pw = _hash_password(body.password)
        session.execute(
            sa_text("""
                INSERT INTO users (id, email, display_name, role, password_hash)
                VALUES (:id, :email, :username, 'learner', :pw)
            """),
            {"id": user_id, "email": body.email, "username": body.username, "pw": hashed_pw},
        )
        session.commit()
    finally:
        session.close()

    logger.info("Teacher '%s' created student '%s' (id=%s)", current_user["username"], body.username, user_id)
    return UserOut(id=str(user_id), username=body.username, email=body.email, role=ROLE_STUDENT)


@router.post("/users/teacher", response_model=UserOut, status_code=201)
def create_teacher(
    body: CreateUserRequest,
    current_user: dict = Depends(_require_system_admin),
) -> UserOut:
    """管理者が教員アカウントを作成する。"""
    session = _pg_session()
    try:
        existing = session.execute(
            sa_text("SELECT id FROM users WHERE display_name = :username LIMIT 1"),
            {"username": body.username},
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Username already taken")
        # email も UNIQUE 制約を持つ（§2.6-① の 500 是正）。
        if session.execute(
            sa_text("SELECT id FROM users WHERE email = :email LIMIT 1"),
            {"email": body.email},
        ).fetchone():
            raise HTTPException(status_code=409, detail="Email already registered")

        user_id = uuid.uuid4()
        hashed_pw = _hash_password(body.password)
        session.execute(
            sa_text("""
                INSERT INTO users (id, email, display_name, role, password_hash)
                VALUES (:id, :email, :username, 'instructor', :pw)
            """),
            {"id": user_id, "email": body.email, "username": body.username, "pw": hashed_pw},
        )
        session.commit()
    finally:
        session.close()

    logger.info("Admin '%s' created teacher '%s' (id=%s)", current_user["username"], body.username, user_id)
    return UserOut(id=str(user_id), username=body.username, email=body.email, role=ROLE_TEACHER)


@router.post("/users/researcher", response_model=UserOut, status_code=201)
def create_researcher(
    body: CreateUserRequest,
    current_user: dict = Depends(_require_system_admin),
) -> UserOut:
    """管理者が研究者アカウントを作成する（研究者ロール §11・RC6）。"""
    session = _pg_session()
    try:
        if session.execute(
            sa_text("SELECT id FROM users WHERE display_name = :username LIMIT 1"),
            {"username": body.username},
        ).fetchone():
            raise HTTPException(status_code=409, detail="Username already taken")
        if session.execute(
            sa_text("SELECT id FROM users WHERE email = :email LIMIT 1"),
            {"email": body.email},
        ).fetchone():
            raise HTTPException(status_code=409, detail="Email already registered")

        user_id = uuid.uuid4()
        hashed_pw = _hash_password(body.password)
        session.execute(
            sa_text("""
                INSERT INTO users (id, email, display_name, role, password_hash)
                VALUES (:id, :email, :username, :role, :pw)
            """),
            {
                "id": user_id, "email": body.email, "username": body.username,
                "role": _DB_ROLE_RESEARCHER, "pw": hashed_pw,
            },
        )
        session.commit()
    finally:
        session.close()

    logger.info("Admin '%s' created researcher '%s' (id=%s)", current_user["username"], body.username, user_id)
    return UserOut(
        id=str(user_id), username=body.username, email=body.email, role=role_policy.ROLE_RESEARCHER,
    )


@router.post("/users/{user_id}/role", response_model=UserStatusResponse)
def change_user_role(
    user_id: str,
    body: ChangeUserRoleRequest,
    current_user: dict = Depends(_require_system_admin),
) -> UserStatusResponse:
    """アカウントのロールを変える（研究者ロール §11・RC8。SYSTEM_ADMIN のみ）。

    - 行き来できるのは 学習者 ⇄ 研究者 ⇄ 教員。管理者のロールはこの API で扱わない。
    - 自分自身と初期管理者は変えられない。
    - 教える権能を失う変更（教員 → 研究者・学習者）は、所有するコースが残っていれば止める
      （先に移管する。論文は残してよい）。
    - 変更は監査に残し、``token_generation`` を進めて発行済みのトークンを失効させる。
      権能はトークンに焼かず判定のたびに表から引くが、トークンのロール名は発行時のものなので、
      世代を進めて入り直してもらう。
    """
    new_db_role = (body.role or "").strip()
    if new_db_role not in _CHANGEABLE_DB_ROLES:
        raise HTTPException(
            status_code=422,
            detail="role は learner / researcher / instructor のいずれかを指定してください。",
        )
    session = _pg_session()
    try:
        target = _load_user_or_404(session, user_id)
        if str(target["id"]) == str(current_user.get("id")):
            raise HTTPException(status_code=422, detail="自分自身のロールは変えられません。別の管理者に依頼してください。")
        if target["username"] == BOOTSTRAP_ADMIN_DISPLAY_NAME or target["db_role"] == _DB_ROLE_ADMIN:
            raise HTTPException(status_code=422, detail="管理者アカウントのロールは、この操作では変えられません。")
        old_db_role = target["db_role"]
        if old_db_role == new_db_role:
            return _status_response(target)
        loses_teach = role_policy.has_capability(
            role_policy.app_role_for_db_role(old_db_role), CAP_TEACH
        ) and not role_policy.has_capability(role_policy.app_role_for_db_role(new_db_role), CAP_TEACH)
        if loses_teach:
            owns_course = session.execute(
                sa_text(
                    "SELECT 1 FROM learning_courses "
                    "WHERE user_id = CAST(:uid AS uuid) OR owner_id = CAST(:uid AS uuid) LIMIT 1"
                ),
                {"uid": target["id"]},
            ).fetchone()
            if owns_course:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "このアカウントが所有するコースが残っています。"
                        "コースを別の教員へ移管してから、ロールを変えてください。"
                    ),
                )
        session.execute(
            sa_text("""
                UPDATE users
                SET role = :role,
                    token_generation = token_generation + 1,
                    updated_at = now()
                WHERE id = CAST(:uid AS uuid)
            """),
            {"role": new_db_role, "uid": target["id"]},
        )
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        logger.exception("Failed to change role for user %s", user_id)
        raise HTTPException(status_code=500, detail="ロールを変更できませんでした。")
    finally:
        session.close()

    account_status.invalidate(target["id"])
    _audit_account(
        target, target["status"], target["status"], str(current_user.get("id") or ""),
        "role_change",
        {"old_role": old_db_role, "new_role": new_db_role},
    )
    logger.info(
        "Admin '%s' changed role of user %s: %s -> %s",
        current_user["username"], target["id"], old_db_role, new_db_role,
    )
    return _status_response(
        target, role=role_policy.app_role_for_db_role(new_db_role),
    )


@router.get("/users", response_model=UserListResponse)
def list_users(
    role: str | None = None,
    status: str | None = None,
    q: str | None = None,
    limit: int = _USER_LIST_LIMIT_DEFAULT,
    offset: int = 0,
    current_user: dict = Depends(_require_teacher),
) -> UserListResponse:
    """アカウント一覧（設計書 §5）。

    **TEACHER は role='learner' に強制固定する**（パラメータを無視する fail-closed。
    TEACHER に教員・管理者アカウントの存在を見せない = AL7）。SYSTEM_ADMIN は全ロール。
    """
    is_admin = current_user.get("role") == ROLE_SYSTEM_ADMIN
    if is_admin:
        role_filter = (role or "").strip() or None
        if role_filter is not None and role_filter not in _DB_ROLES:
            raise HTTPException(
                status_code=422,
                detail="role は learner / researcher / instructor / admin のいずれかを指定してください。",
            )
    else:
        # fail-closed: TEACHER は学生のみ（リクエストの role を採用しない）
        role_filter = _DB_ROLE_LEARNER

    status_filter = (status or "").strip() or None
    if status_filter is not None and status_filter not in account_status.ACCOUNT_STATUSES:
        raise HTTPException(
            status_code=422,
            detail="status は active / suspended / pending_deletion / deleted のいずれかを指定してください。",
        )

    limit = max(1, min(int(limit or _USER_LIST_LIMIT_DEFAULT), _USER_LIST_LIMIT_MAX))
    offset = max(0, int(offset or 0))

    clauses: list[str] = []
    params: dict = {}
    if role_filter is not None:
        clauses.append("role = :role")
        params["role"] = role_filter
    if status_filter is not None:
        clauses.append("status = :status")
        params["status"] = status_filter
    keyword = (q or "").strip()
    if keyword:
        clauses.append("(display_name ILIKE :kw OR email ILIKE :kw)")
        params["kw"] = f"%{keyword}%"
    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""

    session = _pg_session()
    try:
        total_row = session.execute(
            sa_text(f"SELECT COUNT(*) FROM users{where_sql}"), params,  # noqa: S608 — 定数句のみ
        ).fetchone()
        rows = session.execute(
            sa_text(
                f"SELECT {_USER_COLUMNS_SQL} FROM users{where_sql} "  # noqa: S608
                "ORDER BY created_at DESC NULLS LAST, display_name LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": limit, "offset": offset},
        ).fetchall()
    finally:
        session.close()

    users = []
    for row in rows:
        item = _user_row_to_dict(row)
        users.append(UserListItem(
            id=item["id"], username=item["username"], email=item["email"], role=item["role"],
            status=item["status"], created_at=item["created_at"],
            last_login_at=item["last_login_at"], last_seen_at=item["last_seen_at"],
            profile_name=item["profile_name"],
        ))
    return UserListResponse(users=users, total=int(total_row[0]) if total_row else 0)


@router.post("/users/{user_id}/suspend", response_model=UserStatusResponse)
def suspend_user(
    user_id: str,
    body: SuspendUserRequest,
    current_user: dict = Depends(_require_teacher),
) -> UserStatusResponse:
    """アカウントを停止する（active → suspended）。

    効果は**認証の拒否のみ**（AL2）。所有権・可視性・共有・受講状態は一切触らない。
    停止中も共有先教員は教材を閲覧でき、学習者は受講を継続できる。
    """
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="停止の理由を入力してください（監査記録に残します）。")

    session = _pg_session()
    try:
        target = _load_user_or_404(session, user_id)
        _require_role_for_target(current_user, target)
        _guard_lockout(current_user, target)
        if target["status"] != account_status.ACCOUNT_STATUS_ACTIVE:
            raise HTTPException(
                status_code=422,
                detail="このアカウントは利用中ではありません。停止できるのは利用中のアカウントだけです。",
            )
        _apply_status_change(
            session, target,
            new_status=account_status.ACCOUNT_STATUS_SUSPENDED,
            actor_id=current_user.get("id"), reason=reason, purge_after=None,
        )
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # commit の後に落とす（AL3。同一プロセスは即時・多プロセスでも最大 TTL 秒で反映）
    account_status.invalidate(target["id"])
    _audit_account(
        target, target["status"], account_status.ACCOUNT_STATUS_SUSPENDED,
        current_user.get("id"), "suspend", {"reason": reason},
    )
    logger.info("account suspended: %s by %s", target["id"], current_user.get("id"))
    return _status_response(
        target, status=account_status.ACCOUNT_STATUS_SUSPENDED, status_reason=reason,
        purge_after=None,
    )


@router.post("/users/{user_id}/restore", response_model=UserStatusResponse)
def restore_user(
    user_id: str,
    current_user: dict = Depends(_require_teacher),
) -> UserStatusResponse:
    """停止を解除する（suspended → active）。

    ``pending_deletion`` の解除は削除予約の取消 API（`DELETE .../deletion`）でのみ行う
    （削除予約を「再開」で黙って解除しない）。
    """
    session = _pg_session()
    try:
        target = _load_user_or_404(session, user_id)
        _require_role_for_target(current_user, target)
        if target["status"] != account_status.ACCOUNT_STATUS_SUSPENDED:
            raise HTTPException(
                status_code=422,
                detail="このアカウントは停止中ではありません。削除予約中の場合は「削除予約の取消」を使ってください。",
            )
        _apply_status_change(
            session, target,
            new_status=account_status.ACCOUNT_STATUS_ACTIVE,
            actor_id=current_user.get("id"), reason="", purge_after=None,
        )
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    account_status.invalidate(target["id"])
    # 停止理由は列から消えるが、監査台帳に previous_reason として残す（AL8）
    _audit_account(
        target, account_status.ACCOUNT_STATUS_SUSPENDED, account_status.ACCOUNT_STATUS_ACTIVE,
        current_user.get("id"), "restore", {"previous_reason": target["status_reason"]},
    )
    logger.info("account restored: %s by %s", target["id"], current_user.get("id"))
    return _status_response(
        target, status=account_status.ACCOUNT_STATUS_ACTIVE, status_reason="", purge_after=None,
    )


@router.post("/users/{user_id}/password-reset", response_model=PasswordResetResponse)
def reset_user_password(
    user_id: str,
    body: PasswordResetRequest,
    request: Request,
    current_user: dict = Depends(_require_system_admin),
) -> PasswordResetResponse:
    """パスワードを再設定する（**SYSTEM_ADMIN のみ・対象ロールを問わない**。§14-1 裁定）。

    ``token_generation++`` により対象の発行済みトークンは即時失効する（AL3）。
    自分自身に対して実行した場合も無条件で ++ するため、実行者のトークンも失効する
    （レスポンスの ``self_reset`` で UI にログイン画面へ誘導させる）。

    **平文・ハッシュを監査 metadata / auth_events payload / ログに入れない**（AL4）。
    """
    new_password = body.new_password or ""
    if len(new_password) < _MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"パスワードは{_MIN_PASSWORD_LENGTH}文字以上で設定してください。",
        )

    hashed = _hash_password(new_password)
    session = _pg_session()
    try:
        target = _load_user_or_404(session, user_id)
        row = session.execute(
            sa_text("""
                UPDATE users
                SET password_hash = :pw,
                    token_generation = token_generation + 1,
                    password_updated_at = now(),
                    updated_at = now()
                WHERE id = CAST(:uid AS uuid)
                RETURNING password_updated_at
            """),
            {"pw": hashed, "uid": target["id"]},
        ).fetchone()
        auth_events_module.record_auth_event(
            session,
            event=auth_events_module.AUTH_EVENT_PASSWORD_RESET,
            user_id=target["id"],
            ip_address=auth_events_module.client_ip_from_headers(request.headers),
            user_agent=auth_events_module.user_agent_from_headers(request.headers),
            payload={"actor_id": str(current_user.get("id") or "")},
        )
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    account_status.invalidate(target["id"])
    _audit_account(
        target, target["status"], target["status"], current_user.get("id"), "password_reset",
    )
    self_reset = str(target["id"]) == str(current_user.get("id"))
    logger.info("password reset for %s by %s (self=%s)",
                target["id"], current_user.get("id"), self_reset)
    return PasswordResetResponse(
        id=target["id"], username=target["username"],
        password_updated_at=_iso(row[0]) if row else None,
        self_reset=self_reset,
    )


def _activity_llm_usage(session, user_id: str) -> dict:
    """個票の LLM 利用サマリ（設計書 §7.3）。

    既存の U層 ``collect_metrics`` の再利用のみで新集計 SQL を書かない。reported /
    estimated は分離したまま返す（U1: 合算した単一数値を作らない）。集計に失敗したら
    ``{"available": False}`` に縮退して個票表示を止めない（fail-soft）。
    """
    now = datetime.now(timezone.utc)
    try:
        metrics = llm_usage_metrics.collect_metrics(
            session,
            date_from=now - timedelta(days=_ACTIVITY_USAGE_WINDOW_DAYS),
            date_to=now + timedelta(days=1),
            group_by=["feature"],
            user_id=str(user_id),
        )
    except Exception:  # noqa: BLE001 — 集計の失敗で個票を落とさない
        logger.warning("activity: llm usage aggregation failed for %s", user_id, exc_info=True)
        return {"available": False}

    empty = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "calls": 0}
    totals = {"reported": dict(empty), "estimated": dict(empty)}
    features = []
    for row in metrics.get("rows", []) or []:
        reported = row.get("reported") or dict(empty)
        estimated = row.get("estimated") or dict(empty)
        for bucket_name, bucket in (("reported", reported), ("estimated", estimated)):
            for key in empty:
                totals[bucket_name][key] += int(bucket.get(key) or 0)
        features.append({
            "feature": (row.get("key") or {}).get("feature"),
            "reported": reported,
            "estimated": estimated,
        })
    # 並べ替えのキーだけ内部で合算する（表示値は reported / estimated を分離したまま）
    features.sort(
        key=lambda f: int(f["reported"].get("total_tokens") or 0)
        + int(f["estimated"].get("total_tokens") or 0),
        reverse=True,
    )
    return {
        "available": True,
        "window_days": _ACTIVITY_USAGE_WINDOW_DAYS,
        "reported": totals["reported"],
        "estimated": totals["estimated"],
        "top_features": features[:_ACTIVITY_TOP_FEATURES],
    }


@router.get("/users/{user_id}/activity", response_model=UserActivityResponse)
def get_user_activity(
    user_id: str,
    limit: int = _ACTIVITY_LIMIT_DEFAULT,
    before: str | None = None,
    current_user: dict = Depends(_require_system_admin),
) -> UserActivityResponse:
    """アカウント個票（認証イベント時系列 + LLM 利用サマリ）。**SYSTEM_ADMIN のみ**。

    AL7: 学生の個票も TEACHER には開示しない。用途はアカウント運用（不正利用・休眠検知）に
    限定し、学習評価に使わない。
    """
    limit = max(1, min(int(limit or _ACTIVITY_LIMIT_DEFAULT), _ACTIVITY_LIMIT_MAX))
    session = _pg_session()
    try:
        target = _load_user_or_404(session, user_id)
        clause = ""
        params: dict = {"uid": target["id"], "limit": limit}
        cursor = (before or "").strip()
        if cursor:
            clause = " AND created_at < CAST(:before AS timestamptz)"
            params["before"] = cursor
        try:
            rows = session.execute(
                sa_text(
                    "SELECT event, created_at, ip_address, user_agent FROM auth_events "
                    f"WHERE user_id = CAST(:uid AS uuid){clause} "  # noqa: S608 — 定数句のみ
                    "ORDER BY created_at DESC LIMIT :limit"
                ),
                params,
            ).fetchall()
        except Exception:  # noqa: BLE001 — 不正な before 等で個票全体を落とさない
            session.rollback()
            logger.warning("activity: auth_events query failed for %s", target["id"], exc_info=True)
            rows = []
        usage = _activity_llm_usage(session, target["id"])
    finally:
        session.close()

    return UserActivityResponse(
        user=UserActivityUser(
            id=target["id"], username=target["username"], email=target["email"],
            role=target["role"], status=target["status"], created_at=target["created_at"],
            last_login_at=target["last_login_at"], last_seen_at=target["last_seen_at"],
            status_reason=target["status_reason"], purge_after=target["purge_after"],
        ),
        auth_events=[
            AuthEventOut(
                event=str(r[0] or ""), created_at=_iso(r[1]),
                ip_address=r[2] or None, user_agent=r[3] or None,
            )
            for r in rows
        ],
        llm_usage=usage,
    )


@router.post("/users/{user_id}/deletion", response_model=UserStatusResponse)
def schedule_user_deletion(
    user_id: str,
    body: ScheduleDeletionRequest,
    current_user: dict = Depends(_require_system_admin),
) -> UserStatusResponse:
    """アカウント削除を予約する（suspended → pending_deletion + purge_after）。

    前提は **停止済み**（いきなり削除予約できない）。期限到来後に
    ``core/versioning/worker.py`` のスイーパが purge するが、所有物（教材・コース・
    グループ）が残っている限り users 行は消えず、SYSTEM_ADMIN へ事実文が届く（AL9）。
    """
    days = body.grace_days if body.grace_days is not None else DEFAULT_GRACE_DAYS
    try:
        days = int(days)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="猶予日数は整数で指定してください。")
    if days < 1 or days > _MAX_GRACE_DAYS:
        raise HTTPException(
            status_code=422,
            detail=f"猶予日数は 1〜{_MAX_GRACE_DAYS} 日の範囲で指定してください。",
        )
    purge_after = account_lifecycle.default_purge_after(days)

    session = _pg_session()
    try:
        target = _load_user_or_404(session, user_id)
        _guard_lockout(current_user, target)
        if target["status"] != account_status.ACCOUNT_STATUS_SUSPENDED:
            raise HTTPException(
                status_code=422,
                detail="削除を予約できるのは停止中のアカウントだけです。先に停止してください。",
            )
        _apply_status_change(
            session, target,
            new_status=account_status.ACCOUNT_STATUS_PENDING_DELETION,
            actor_id=current_user.get("id"), reason=None, purge_after=purge_after,
        )
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    account_status.invalidate(target["id"])
    _audit_account(
        target, account_status.ACCOUNT_STATUS_SUSPENDED,
        account_status.ACCOUNT_STATUS_PENDING_DELETION, current_user.get("id"),
        "schedule_deletion", {"grace_days": days, "purge_after": purge_after.isoformat()},
    )
    logger.info("account deletion scheduled: %s purge_after=%s", target["id"], purge_after)
    return _status_response(
        target, status=account_status.ACCOUNT_STATUS_PENDING_DELETION,
        purge_after=purge_after.isoformat(),
    )


@router.delete("/users/{user_id}/deletion", response_model=UserStatusResponse)
def cancel_user_deletion(
    user_id: str,
    current_user: dict = Depends(_require_system_admin),
) -> UserStatusResponse:
    """削除予約を取消す（pending_deletion → suspended）。AL8: 取消可能な状態遷移。"""
    session = _pg_session()
    try:
        target = _load_user_or_404(session, user_id)
        if target["status"] != account_status.ACCOUNT_STATUS_PENDING_DELETION:
            raise HTTPException(
                status_code=422, detail="このアカウントは削除予約中ではありません。",
            )
        _apply_status_change(
            session, target,
            new_status=account_status.ACCOUNT_STATUS_SUSPENDED,
            actor_id=current_user.get("id"), reason=None, purge_after=None,
        )
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    account_status.invalidate(target["id"])
    _audit_account(
        target, account_status.ACCOUNT_STATUS_PENDING_DELETION,
        account_status.ACCOUNT_STATUS_SUSPENDED, current_user.get("id"), "cancel_deletion",
    )
    logger.info("account deletion cancelled: %s", target["id"])
    return _status_response(
        target, status=account_status.ACCOUNT_STATUS_SUSPENDED, purge_after=None,
    )


@router.post("/users/{user_id}/transfer-ownership", response_model=TransferOwnershipResponse)
def transfer_user_ownership(
    user_id: str,
    body: TransferOwnershipRequest,
    current_user: dict = Depends(_require_system_admin),
) -> TransferOwnershipResponse:
    """所有物（教材 / コース / グループ）を後任へ移管する（設計書 §8.2）。

    受講者の ``learning_states``・共有・V層の版はそのまま生きる（所有者 UUID の
    付け替えだけで権限判定と通知宛先が新所有者へ切り替わる）。
    ``shared_versions.published_by`` は発行時点の事実なので付け替えない。
    """
    session = _pg_session()
    try:
        target = _load_user_or_404(session, user_id)
        destination = _load_user_or_404(session, body.to_user_id)
        if str(destination["id"]) == str(target["id"]):
            raise HTTPException(status_code=422, detail="移管先には別のユーザーを指定してください。")
        if destination["db_role"] not in _TRANSFER_DESTINATION_DB_ROLES:
            raise HTTPException(
                status_code=422, detail="移管先には教員または管理者のアカウントを指定してください。",
            )
        if destination["status"] != account_status.ACCOUNT_STATUS_ACTIVE:
            raise HTTPException(
                status_code=422, detail="移管先には利用中のアカウントを指定してください。",
            )
        transferred = account_lifecycle.transfer_ownership(session, target["id"], destination["id"])
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    _audit_account(
        target, target["status"], target["status"], current_user.get("id"),
        account_lifecycle.AUDIT_ACTION_TRANSFER_OWNERSHIP,
        {"to_user_id": destination["id"], "to_username": destination["username"],
         "transferred": transferred},
    )
    logger.info("ownership transferred %s -> %s: %s",
                target["id"], destination["id"], transferred)
    return TransferOwnershipResponse(
        id=target["id"], to_user_id=destination["id"], transferred=transferred,
    )


# ---------------------------------------------------------------------------
# Schema Evolution (Issue #36)
# ---------------------------------------------------------------------------


@router.get("/schema/types", response_model=list[SchemaTypeOut])
def list_ontology_types(
    current_user: dict = Depends(_require_teacher),
) -> list[SchemaTypeOut]:
    """登録済みOntologyType一覧を返す。"""
    types = get_ontology_types()
    return [SchemaTypeOut(**t) for t in types]


@router.post("/schema/types", response_model=SchemaTypeOut, status_code=201)
def create_ontology_type(
    body: SchemaTypeCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> SchemaTypeOut:
    """新しいOntologyTypeを追加する。"""
    add_ontology_type(body.id, body.label, body.description)
    logger.info("OntologyType '%s' added by user=%s", body.id, current_user["id"])
    return SchemaTypeOut(id=body.id, label=body.label, description=body.description, is_builtin=False)


@router.get("/schema/predicates", response_model=list[SchemaTypeOut])
def list_predicates(
    current_user: dict = Depends(_require_teacher),
) -> list[SchemaTypeOut]:
    """登録済みCorePredicate一覧を返す。"""
    preds = get_predicates()
    return [SchemaTypeOut(**p) for p in preds]


@router.post("/schema/predicates", response_model=SchemaTypeOut, status_code=201)
def create_predicate(
    body: SchemaTypeCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> SchemaTypeOut:
    """新しいCorePredicateを追加する。"""
    add_predicate(body.id, body.label, body.description)
    logger.info("Predicate '%s' added by user=%s", body.id, current_user["id"])
    return SchemaTypeOut(id=body.id, label=body.label, description=body.description, is_builtin=False)


@router.get("/schema-proposals", response_model=list[SchemaProposalOut])
def list_schema_proposals(
    status: str | None = None,
    current_user: dict = Depends(_require_teacher),
) -> list[SchemaProposalOut]:
    """スキーマ拡張提案一覧を返す。"""
    proposals = get_proposals(status=status)
    return [SchemaProposalOut(**p) for p in proposals]


def _editable_course_ids(user_id: str) -> list[str]:
    """本人が編集できるコース（所有 or editor グループ）の ID 一覧。

    権限判定の述語は ``list_teacher_courses`` / ``services.user_can_edit_course`` と同一
    （所有者、または ``object_group_permissions(object_type='course', permission='editor')``
    のグループ員）。viewer は含めない — 学習者の質問原文を読む根拠にはならない。
    """
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT lc.id
                FROM learning_courses lc
                WHERE lc.user_id = CAST(:user_id AS uuid)
                   OR EXISTS (
                       SELECT 1 FROM object_group_permissions cgp
                       JOIN group_members gm ON gm.group_id = cgp.group_id
                       WHERE cgp.object_type = 'course'
                         AND cgp.object_id = lc.id
                         AND cgp.permission = 'editor'
                         AND gm.user_id = CAST(:user_id AS uuid)
                   )
            """),
            {"user_id": user_id},
        ).fetchall()
    finally:
        session.close()
    return [str(r[0]) for r in rows]


@router.post("/schema-proposals/analyze", response_model=SchemaProposalOut | dict)
def trigger_schema_analysis(
    current_user: dict = Depends(_require_teacher),
) -> SchemaProposalOut | dict:
    """未回答クエリを分析してスキーマ拡張提案を生成する。

    目的外利用の禁止: 分析対象は**本人が編集できるコース**の未回答クエリだけに限定する
    （旧実装は全コースを横断し、他教員のコースの学生の質問原文を最大100件プロンプトへ
    埋めていた）。SYSTEM_ADMIN は従来どおり全件を対象にできる。編集できるコースが
    1件も無ければ LLM を呼ばず、事実文だけを返す。
    """
    scope: list[str] | None = None
    if current_user.get("role") != ROLE_SYSTEM_ADMIN:
        scope = _editable_course_ids(current_user["id"])
        if not scope:
            return {
                "message": "分析対象がありません。あなたが編集できるコースがまだありません。"
            }
    # U層計測（U3）: 計測点は core/llm.py に一元化されているが、帰属は呼び出し側が
    # 張る。ここを張らないと未回答クエリ分析の消費が unattributed に落ちる。
    with usage_context("admin:schema_analysis", user_id=current_user["id"]):
        result = analyze_unanswered_queries(course_ids=scope)
    if result is None:
        return {"message": "分析の結果、スキーマ拡張の提案はありません。未回答クエリが不足しているか、現在のスキーマで十分カバーされています。"}
    return SchemaProposalOut(**result)


@router.put("/schema-proposals/{proposal_id}/approve")
def approve_schema_proposal(
    proposal_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """スキーマ拡張提案を承認し、新しいType/Predicateを登録する。"""
    success = approve_proposal(proposal_id, current_user["id"])
    if not success:
        raise HTTPException(status_code=404, detail="Proposal not found or already reviewed")

    # 再抽出ジョブをキューに追加
    job = enqueue_reextraction(proposal_id)
    logger.info(
        "Schema proposal %s approved by user=%s, reextraction job %s enqueued",
        proposal_id, current_user["id"], job["job_id"],
    )
    return {
        "proposal_id": proposal_id,
        "status": "approved",
        "reextraction_job": job,
    }


@router.put("/schema-proposals/{proposal_id}/reject")
def reject_schema_proposal(
    proposal_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """スキーマ拡張提案を却下する。"""
    success = reject_proposal(proposal_id, current_user["id"])
    if not success:
        raise HTTPException(status_code=404, detail="Proposal not found or already reviewed")
    return {"proposal_id": proposal_id, "status": "rejected"}


@router.get("/reextraction-jobs", response_model=list[ReextractionJobOut])
def list_reextraction_jobs(
    current_user: dict = Depends(_require_teacher),
) -> list[ReextractionJobOut]:
    """再抽出ジョブ一覧を返す。"""
    jobs = get_reextraction_jobs()
    return [ReextractionJobOut(**j) for j in jobs]


# ---------------------------------------------------------------------------
# Shadow Testing / Simulation (Issue #45)
# ---------------------------------------------------------------------------


@router.post(
    "/schema-proposals/{proposal_id}/simulate",
    response_model=SimulationResponse,
)
def simulate_schema_proposal(
    proposal_id: str,
    current_user: dict = Depends(_require_teacher),
) -> SimulationResponse:
    """スキーマ提案のShadow Testingシミュレーションを実行する。

    Target/Similar/Control の3層のドキュメントに対して新スキーマを
    テスト適用し、差分（Diff）を返す。
    """
    from core.simulator import run_simulation

    # U層計測（U3）: シミュレーションは文書ごとに LLM を呼ぶ。帰属を張らないと
    # まとまった消費が unattributed に落ちる。
    with usage_context("admin:schema_simulate", user_id=current_user["id"]):
        result = run_simulation(proposal_id)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Proposal not found",
        )
    return SimulationResponse(**result)


@router.put("/schema-proposals/{proposal_id}/approve-with-scope")
def approve_schema_proposal_with_scope(
    proposal_id: str,
    body: ApproveWithScopeRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """スキーマ提案をスコープ付きで承認する。

    scope="full": システム全体に適用
    scope="canary": 指定コースのみに適用（カナリアリリース）
    """
    from core.simulator import approve_with_scope

    result = approve_with_scope(
        proposal_id=proposal_id,
        reviewer_id=current_user["id"],
        scope=body.scope,
        course_ids=body.course_ids,
    )
    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Proposal not found or already reviewed",
        )
    logger.info(
        "Schema proposal %s approved (scope=%s) by user=%s",
        proposal_id, body.scope, current_user["id"],
    )
    return result


# ---------------------------------------------------------------------------
# 学習者体験レイヤー(B層) — 教員向け関心集約ダッシュボード (Stage 4)
# ---------------------------------------------------------------------------
@router.get("/interest-dashboard")
def get_interest_dashboard(
    course_id: str | None = None,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教員向け InterestDashboard（集団集計を既定・L4）。

    interest_traces を集団集計し、件数・比率・関与人数のみを返す（個人特定情報なし）。
    course_id 未指定なら空集計を返す（フロントでコースを選択する）。
    """
    from services import aggregate_interest_dashboard

    if not course_id:
        return {"course_id": None, "cohort_size": 0, "hotspots": [],
                "unfinished_summary": {"open_questions": 0, "repeated_detours": 0, "recurring_misconceptions": 0},
                "indicator_id": "interest-dashboard"}

    # 集約処理より先に course owner / editor ゲートを通す（anchor-insights 等の他の
    # 教員向け集約と同じ。不在も権限なしも同一の 404 — 原則11 オブジェクトスコープ）。
    data = _require_editable_course_or_404(course_id, current_user)

    title_map: dict = {}
    try:
        for t in course_topics(data):
            if isinstance(t, dict) and t.get("id"):
                title_map[t["id"]] = t.get("title") or t["id"]
    except Exception:
        title_map = {}

    payload = aggregate_interest_dashboard(course_id, title_map)
    # 制度指標カタログへの参照（IG1）。定義は GET /api/indicators/interest-dashboard。
    payload["indicator_id"] = "interest-dashboard"
    return payload


# ---------------------------------------------------------------------------
# 知識ネットワークビジョン Phase B — 学習者重ね合わせの橋候補（教員向け）
# ---------------------------------------------------------------------------
@router.get("/courses/{course_id}/bridge-insights")
def get_bridge_insights(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教員向け橋候補インサイト（ビジョン §3 修正①・§4 KN-4・§7 Phase B）。

    学習者が tension の connect 操作で自分の引っかかりを公共構造
    （theory_component / TheoryOperationGraph の edge）へ自分で繋いだ「橋」を、
    コース単位で k-匿名集約（k=3・人数はレンジ表示のみ。正本は core/privacy.py）した
    橋候補として返す。ゲート・集約の流儀は interest-dashboard（B層教員向け集約）と同一。

    - 個別の学習者・個別の痕跡行は一切返さない（PN-1/P3・評価利用禁止）
    - 教員への候補提示のみで、ドメイン知識候補への自動昇格経路は作らない（KN-4）
    - 「繋がりを見失う」側（迷いの集約）は v1 見送り（橋のみ）

    k-匿名集約であっても、権限のない教員へ集約の存在・空非空・対象 course ID を
    開示しない。集約処理より **先に** course owner / editor ゲートを通す。
    """
    _require_editable_course_or_404(course_id, current_user)

    from core.personal_graph.bridges import aggregate_bridge_candidates

    bridges = aggregate_bridge_candidates(course_id)
    return {
        "course_id": course_id,
        "bridges": bridges,
        "note": "学習者個人は特定できません（k-匿名集約・人数はレンジ表示のみ）。評価利用は禁止です。",
        # 制度指標カタログへの参照（IG1）。定義は GET /api/indicators/bridge-insights。
        "indicator_id": "bridge-insights",
    }


# ---------------------------------------------------------------------------
# 構造帰属型の問い記録（B層, migration 025）— 教員向け anchor インサイト
# 正本: docs/features/structure-anchored-questions.md §7 Stage 3 / §8-5
# ---------------------------------------------------------------------------
@router.get("/courses/{course_id}/anchor-insights")
def get_anchor_insights(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """stage / doubt_type 単位の k-匿名集約（k=3・n<3 セル非表示・レンジ表示のみ）。

    「理論構成のどの段階に、どういう型の引っかかりが集まっているか」を教材改善の
    ためだけに返す粗い断面。個々の anchor 単位の内訳は D層の
    `GET /api/admin/courses/{course_id}/naive-signals` が持つ（責務の重複を避ける）。

    - 対象は本人が確定した帰属のみ（`learner_selected` / `confirmed`）。
      LLM 候補（`llm_candidate`）は教員側に出さない（P1）。
    - 個別の学習者・個別の痕跡行・質問原文・confidence は一切返さない（P3）。
    - 読み取り専用・監査記帳なし・LLM 0 回。評価利用は禁止。

    bridge-insights と同じく、k-匿名集約であっても権限のない教員へ集約の存在・
    空非空・対象 course ID を開示しない。集約処理より **先に** course owner /
    editor ゲートを通す（不在も権限なしも同一の 404）。
    """
    _require_editable_course_or_404(course_id, current_user)

    from core.structure_anchor.insights import aggregate_anchor_insights

    session = _pg_session()
    try:
        return aggregate_anchor_insights(session, course_id)
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Tier 3-17c: 従来ここで13個の子ルーター（lecture_studio / theory_components /
# cartridges / revisions / atlas 系 / doubt / admin_assistant / reconstruction /
# versioning / status / notifications）を import + include_router していたが、
# 「router(prefix=/api/admin) に子ルーターをネストする」二段構造をやめ、
# api/main.py から `app.include_router(<router>, prefix="/api/admin")` で
# 直接マウントするフラット構造に統一した（URL・認可・レスポンスは不変）。
# ---------------------------------------------------------------------------


def _course_atlas_domain_label(cartridge_id: str, cache: dict) -> str:
    """コース管理の一覧の分野の表示名（IK-0929。atlas_state.domain_display_name が正本・fail-soft）。"""
    key = str(cartridge_id or "").strip()
    if not key:
        return ""
    if key in cache:
        return cache[key]
    label = ""
    try:
        from core.atlas_state import domain_display_name

        session = _pg_session()
        try:
            label = domain_display_name(session, key)
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 表示語が引けなくても一覧は返す
        logger.debug("course atlas domain label unavailable for %s", key, exc_info=True)
    cache[key] = label
    return label
