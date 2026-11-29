"""Episteme Graph — Lecture Script Studio: 原稿スタジオ左ペイン系 (Tier 3-17a パッケージ分割)。

- コース章・トピック構造取得 (course-structure)
- コーストピックの授業用ドラフト保存・AI書き換え
- 文書構造・理論コンポーネント一覧取得
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text as sa_text

from dependencies import ROLE_SYSTEM_ADMIN, _require_teacher
from services import get_viewable_course_data, record_review_event
from core.schema import AUDIT_ENTITY_COURSE_TOPIC
from core.course_data import (
    course_chapters,
    course_source_material_ids,
    course_sources,
    course_title as _course_title,
    course_topics,
    find_course_topic,
)
from core import llm_policy
from core.course_content_builder import (
    GENERATED_EQUATIONS_HEADING,
    GENERATED_FIGURES_HEADING,
    TOPIC_DRAFT_FIELD_RULES,
    TOPIC_DRAFT_HANDOFF_RULE,
    _appendix_equation_label,
    _ensure_required_figures_in_material,
    _required_figure_items,
    build_topic_evidence_items,
    reattach_generated_appendix,
    split_cautions_and_handoff,
)
from core import lecture_studio_state as studio_state
from core.course_units import load_units_for_documents
from core.display_projection import project_for_teacher
from core.lecture import get_course_lecture_language, lecture_uses_topic_material
from core.document_pipeline.persistence import resolve_artifact_runs
from core.llm import generate_text, generate_text_with_structured_output, get_llm_params
from core.llm_usage.context import usage_context
from core.llm_worker.single_shot import LLMSingleShotError, structured_call
from core.postgres import get_session as _pg_session
from core import element_explanations
# 教材図スタジオ（teaching_figure_studio_design.md §7.3）: 原稿スタジオプレビューの
# 図解決マップ。学習画面（``_load_course_figures_by_id``）と同じ解決規則を共有する。
from routes.lecture import load_course_figures_index_for_admin

from ._shared import (
    _chunk_status,
    _course_data_for_studio_editable as _shared_course_data_for_studio_editable,
    _get_course_chunks,
    _get_system_admin_course_data,
    consume_lecture_rewrite_quota,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Lecture Script Studio"])


# ---------------------------------------------------------------------------
# 7. 原稿スタジオ — 左ペイン用 3系統データ取得 (Issue #232)
# ---------------------------------------------------------------------------


def _course_data_for_studio(course_id: str, current_user: dict) -> dict:
    """閲覧権限チェック付きでコースデータを返す。"""
    course_data = get_viewable_course_data(current_user["id"], course_id)
    if not course_data and current_user.get("role") == ROLE_SYSTEM_ADMIN:
        course_data = _get_system_admin_course_data(course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")
    return course_data


def _course_data_for_studio_editable(course_id: str, current_user: dict) -> dict:
    """編集権限チェック付きでコースデータを返す。

    正本は ``_shared.py``（教材図スタジオ設計書 §8 で共有化。本モジュールは委譲に
    置き換え、``routes.lecture_studio.topics._course_data_for_studio_editable`` という
    参照名と挙動は不変に保つ）。
    """
    return _shared_course_data_for_studio_editable(course_id, current_user)


@router.get("/courses/{course_id}/lecture-studio/course-structure")
def get_lecture_studio_course_structure(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """コース章・トピック構造を返す。

    ``learning_courses.data.chapters`` / ``data.topics`` を使い、
    各トピックのスクリプトステータスをチャンク情報から算出する。
    """
    course_data = _course_data_for_studio(course_id, current_user)

    # --- コースタイトル ---
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("SELECT title FROM learning_courses WHERE id = :cid LIMIT 1"),
            {"cid": course_id},
        ).fetchone()
    finally:
        session.close()
    course_title = (row[0] if row else None) or _course_title(course_data)
    # IK-0908 / IK-0915: 閲覧者が保存できるか・保存がいつ受講者に届くかを 1 つの値で返す。
    save_facts = _topic_save_facts_for(course_id, current_user)

    # --- チャンクのステータス集計 ---
    chunks = _get_course_chunks(course_data)
    total_chunks = len(chunks)
    generated_chunks = sum(1 for c in chunks if c.get("stored_spoken_text"))
    audio_chunks = 0
    if chunks:
        chunk_ids = [c["id"] for c in chunks]
        placeholders = ", ".join(f":cid_{i}" for i in range(len(chunk_ids)))
        params: dict = {f"cid_{i}": cid for i, cid in enumerate(chunk_ids)}
        session = _pg_session()
        try:
            rows = session.execute(
                sa_text(f"SELECT COUNT(*) FROM lecture_audio_cache WHERE chunk_id IN (SELECT unnest(ARRAY[{placeholders}]::uuid[]))"),
                params,
            ).fetchone()
            audio_chunks = rows[0] if rows else 0
        except Exception:
            pass
        finally:
            session.close()

    # --- コース全体ステータス ---
    if total_chunks == 0:
        course_status = "no_chunks"
    elif audio_chunks == total_chunks:
        course_status = "audio_generated"
    elif generated_chunks == total_chunks:
        course_status = "generated"
    elif generated_chunks > 0:
        course_status = "partial"
    else:
        course_status = "draft"

    # --- 章・トピック構造を構築 ---
    chapters_raw = course_chapters(course_data)
    topics_raw = course_topics(course_data)

    # 第 25 周 面 D（IK-0874〜0877）: コース内容生成の前後で何が揃っているかを
    # 1 度に返す（コースの論文・各トピックの論文・根拠の状態・音声の有無）。
    # どれも読み取りだけで、取れなければ空のまま返す（構造取得自体は止めない = fail-soft）。
    studio_facts = _load_course_studio_facts(course_id, course_data, topics_raw)

    # topics_raw が chapter_index でグループ化されている形式に対応
    chapter_topics: dict[int, list] = {}
    for t in topics_raw:
        ci = t.get("chapter_index", 0)
        chapter_topics.setdefault(ci, []).append(t)

    chapters_out = []
    for ci, ch in enumerate(chapters_raw):
        topics_in_chapter = chapter_topics.get(ci, ch.get("topics", []))
        topics_out = []
        for ti, t in enumerate(topics_in_chapter):
            prereqs = []
            for p in t.get("prerequisites", []):
                name = p.get("name", "") if isinstance(p, dict) else str(p)
                if name:
                    prereqs.append(name)
            topics_out.append({
                "id": t.get("id", f"topic_{ci}_{ti}"),
                "topic_index": ti,
                "title": t.get("title", ""),
                "key_concepts": t.get("key_concepts", []),
                "student_material": t.get("student_material", {}),
                "spoken_script": t.get("spoken_script", ""),
                "cautions": t.get("cautions", []),
                "check_questions": t.get("check_questions", []),
                "evidence_links": t.get("evidence_links", []),
                "coverage": t.get("coverage", {}),
                "prerequisites": prereqs,
                "summary": t.get("summary", ""),
                "content": t.get("content", ""),
                "content_blocks": t.get("content_blocks", []),
                "content_source": t.get("content_source", ""),
                "content_confidence": t.get("content_confidence", ""),
                "linked_component_ids": t.get("linked_component_ids", []),
                "linked_equation_ids": t.get("linked_equation_ids", []),
                "source_evidence_ids": t.get("source_evidence_ids", []),
                "linked_chunk_ids": t.get("linked_chunk_ids", []) or t.get("material_chunk_ids", []),
                "status": "generated" if (t.get("content") or t.get("summary")) else "draft",
                "units": t.get("units", []),
                # 根拠リンクの正本（element_context_presentation_redesign.md §6 S3-1 / RC8）:
                # 学習画面と**同一の純関数**が組み立てた evidence DTO を同梱する。原稿スタジオの
                # `lsTopicEvidenceItems` はこれを優先して使い、同じ根拠が画面ごとに別の見出し・
                # 別の欠落で表示される並行実装を終わらせる。DB 追加アクセスなし（トピックに
                # 公開済みの参照だけを読む純関数）。既存キーは不変・純増。
                **_topic_studio_view(t, studio_facts),
            })
        chapters_out.append({
            "chapter_index": ci,
            "title": ch.get("title", ""),
            "topics": topics_out,
        })

    # 第 25 周 第 6 波（オーナー判断 1）: 付録がいまの根拠と違うトピックを、コースの見出しで
    # 題名ごとに知らせる（システムは保存済みの付録を書き直さない。付け直しは所有者の明示操作）。
    appendix_stale_topics = [
        {"id": t.get("id"), "title": t.get("title") or ""}
        for ch_out in chapters_out for t in ch_out.get("topics") or []
        if t.get("appendix_state")
    ]

    # 第 25 周 第 9 波（IK-1081）: 古い生成規則の作業メモが残るトピックを見出しで題名ごとに知らせる
    # （保存物は書き直さない。本文の注の段落は受講者への配信の読み時に外している）。
    work_note_topics = [
        {
            "id": t.get("id"),
            "title": t.get("title") or "",
            # 第 10 波（IK-1081）: 残っている場所（body / cautions）で一覧を分ける。
            "places": list((t.get("work_note_state") or {}).get("place_keys") or []),
        }
        for ch_out in chapters_out for t in ch_out.get("topics") or []
        if t.get("work_note_state")
    ]

    # 図マップ（教材図スタジオ設計書 §7.3）: 学習画面と同じ解決規則で
    # figure_id -> {caption, image_url(admin 経路), document_id, teaching} を返す。
    # これにより studio プレビューが evidence_links 由来の図だけでなく、教員が本文に
    # 手で書いた任意の figure_id も画像表示できる（学習画面との非対称の解消）。
    # 取得失敗はプレビューの劣化に留める（構造取得自体は成功させる・fail-soft）。
    try:
        figures_index = load_course_figures_index_for_admin(course_id, course_data)
    except Exception:  # noqa: BLE001
        logger.warning("Failed to build figures_index for course %s", course_id, exc_info=True)
        figures_index = {}

    # 第 25 周 第 7 波（IK-1051・オーナー判断）: 再解析で置き換わり後継の決まらない部品を指す ⚓ が
    # あれば、所有者に凍結し直しの案内を出す（凍結した本文は変えない・自動で凍結し直さない・
    # G層 To-Do は作らない）。読み取りだけで、失敗は何も足さない（fail-soft）。
    frozen_anchor_facts = _frozen_anchor_stale_facts(course_data, bool(save_facts.get("can_save")))

    return {
        "course_id": course_id,
        "title": course_title,
        "course_status": course_status,
        **frozen_anchor_facts,
        # IK-0876: コースの論文（つまづき・図スタジオの論文の選び先）。
        "documents": studio_facts["documents"],
        # IK-0877: トピック教材の経路の音声の揃い方（チャンクの数ではなくトピック単位）。
        "topic_audio_status": studio_facts["topic_audio_status"],
        "topic_audio_save_notice": studio_state.TOPIC_AUDIO_SAVE_NOTICE,
        # IK-0951: 題名に生の TeX 記法が残っていれば、その事実文と該当の題名（見出しに出す）。
        **_raw_tex_title_facts(course_data),
        "topic_document_unresolved_notice": studio_state.TOPIC_DOCUMENT_UNRESOLVED_NOTICE,
        # IK-0908: 保存は所有者だけ（editor は書き換えまで）。IK-0915: 保存の届き方。
        **save_facts,
        # IK-0979: 図の採用の知らせの部品（保存の届き方と音声の文を保存側と同じ正本から）。
        "figure_adopt_notice_parts": studio_state.figure_adopt_notice_parts(save_facts.get("delivery")),
        # IK-0872 / IK-0880: 付録の付け直しの前の確認文（音声・区切りが動くことを事前に言う）。
        "appendix_reattach_confirm": studio_state.APPENDIX_REATTACH_CONFIRM,
        **(
            {
                "appendix_stale_topics": appendix_stale_topics,
                "appendix_stale_course_notice": studio_state.APPENDIX_STALE_COURSE_NOTICE,
                "appendix_stale_list_summary": studio_state.APPENDIX_STALE_LIST_SUMMARY,
                "appendix_reattach_all_confirm": studio_state.APPENDIX_REATTACH_ALL_CONFIRM,
                **(
                    {} if save_facts.get("can_save")
                    else {"appendix_reattach_all_notice": studio_state.APPENDIX_REATTACH_ALL_OWNER_ONLY_NOTICE}
                ),
            }
            if appendix_stale_topics else {}
        ),
        **(
            {
                "work_note_topics": work_note_topics,
                "work_note_course_notice": studio_state.WORK_NOTE_COURSE_NOTICE,
                "work_note_list_summary": studio_state.WORK_NOTE_LIST_SUMMARY,
                "work_note_list_summaries": studio_state.work_note_list_summaries(),
            }
            if work_note_topics else {}
        ),
        # IK-0880: 決定論付録の見出し（図の挿入位置を付録の前へ寄せる判定に使う。正本は
        # course_content_builder — JS に文字列をミラーしない）。
        "generated_appendix_headings": [GENERATED_EQUATIONS_HEADING, GENERATED_FIGURES_HEADING],
        "course_content_status": course_data.get("course_content_status") or {},
        "total_chunks": total_chunks,
        "generated_chunks": generated_chunks,
        "audio_chunks": audio_chunks,
        "chapters": chapters_out,
        "figures_index": figures_index,
    }


def _frozen_anchor_stale_facts(course_data: dict, can_save: bool) -> dict:
    """凍結の ⚓ が後継の決まらない部品を指していれば ``frozen_anchor_notice`` と名前の列挙。"""
    try:
        from services import list_course_source_document_ids
        from core.frozen_component_refs import (
            frozen_anchor_stale_notice,
            stale_frozen_component_labels,
        )

        doc_ids = sorted(list_course_source_document_ids(course_data))
        session = _pg_session()
        try:
            names = stale_frozen_component_labels(session, course_data, doc_ids)
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 案内の補助（構造取得は止めない）
        logger.debug("frozen anchor stale facts unavailable", exc_info=True)
        return {}
    notice = frozen_anchor_stale_notice(names, can_save=can_save)
    if not notice:
        return {}
    return {"frozen_anchor_notice": notice, "frozen_anchor_stale_labels": names}


def _topic_save_facts_for(course_id: str, current_user: dict) -> dict:
    """保存 API と同じ所有者判定 + V層の版の有無から、保存の可否と届き方を返す（fail-soft）。"""
    is_owner = False
    delivered = False
    owner_display_name = None
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT c.user_id, COALESCE(c.visibility, 'private'), COALESCE(c.is_published, false),
                       c.group_id, COALESCE(NULLIF(BTRIM(u.profile_name), ''), '')
                FROM learning_courses c
                LEFT JOIN users u ON u.id::text = c.user_id::text
                WHERE c.id = :course_id LIMIT 1
            """),
            {"course_id": course_id},
        ).fetchone()
        if row:
            is_owner = str(row[0]) == str(current_user.get("id"))
            delivered = studio_state.course_is_delivered(
                visibility=row[1], is_published=bool(row[2]), group_id=row[3]
            )
            # IK-0978: 共有された教員に所有者の表示名を見せる（オーナー判断 §6-1 の推奨どおり）。
            # IK-1007: 名前は本人が登録した profile_name だけ。空なら名前なしの文に戻る（ログイン ID を出さない）。
            owner_display_name = (row[4] if len(row) > 4 else "") or None
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.debug("course ownership unavailable for studio", exc_info=True)
    finally:
        session.close()
    # 第 25 周 第 9 波（IK-1079）: 受講者の版と HEAD の比較は core の 1 本（版の管理モーダルと共有）。
    release_version_no, unpublished_changes = studio_state.course_release_comparison(course_id)
    return studio_state.topic_save_facts(
        is_owner=is_owner,
        is_system_admin=current_user.get("role") == ROLE_SYSTEM_ADMIN,
        delivered=delivered,
        release_version_no=release_version_no,
        owner_display_name=owner_display_name,
        unpublished_changes=unpublished_changes,
    )


def _course_document_rows(course_data: dict) -> list[dict]:
    """コースの論文（``sources`` から解決した document）の ``[{document_id, title}]``。"""
    from services import list_course_source_document_ids

    try:
        doc_ids = sorted(list_course_source_document_ids(course_data))
    except Exception:  # noqa: BLE001 — fail-soft
        return []
    if not doc_ids:
        return []
    titles: dict[str, str] = {}
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("SELECT id::text, title FROM documents WHERE id::text = ANY(:ids)"),
            {"ids": doc_ids},
        ).fetchall()
        titles = {str(r[0]): str(r[1] or "") for r in rows}
    except Exception:  # noqa: BLE001
        logger.debug("course document titles unavailable", exc_info=True)
    finally:
        session.close()
    # 題名を引けた document だけを返す（題名の取得自体が失敗したときは ID だけでも返す）。
    out = [{"document_id": did, "title": titles.get(did, "")} for did in doc_ids if did in titles or not titles]
    out.sort(key=lambda row: (row["title"], row["document_id"]))
    return out


def _load_course_studio_facts(course_id: str, course_data: dict, topics: list[dict]) -> dict:
    """course-structure がトピックごとに読む事実（論文・学ぶ単位・チャンクの論文・音声）を1度に読む。"""
    documents = _course_document_rows(course_data)
    doc_ids = [row["document_id"] for row in documents]
    unit_rows: dict = {}
    chunk_docs: dict[str, str] = {}
    audio_topics: set[str] = set()
    language = get_course_lecture_language(course_data)
    chunk_ids = list(dict.fromkeys(cid for t in topics for cid in studio_state.topic_chunk_ids(t)))
    session = _pg_session()
    try:
        if doc_ids and any(studio_state.topic_has_units(t) for t in topics):
            try:
                unit_rows = load_units_for_documents(session, doc_ids)
            except Exception:  # noqa: BLE001
                session.rollback()
                logger.debug("learning units unavailable for studio", exc_info=True)
        if chunk_ids:
            try:
                rows = session.execute(
                    sa_text("SELECT id::text, document_id::text FROM chunks WHERE id::text = ANY(:ids)"),
                    {"ids": chunk_ids},
                ).fetchall()
                chunk_docs = {str(r[0]): str(r[1] or "") for r in rows}
            except Exception:  # noqa: BLE001
                session.rollback()
                logger.debug("chunk documents unavailable for studio", exc_info=True)
        try:
            rows = session.execute(
                sa_text("""
                    SELECT DISTINCT topic_id FROM topic_lecture_audio_cache
                    WHERE course_id = :course_id AND COALESCE(language, 'ja') = :language
                """),
                {"course_id": course_id, "language": language},
            ).fetchall()
            audio_topics = {str(r[0]) for r in rows}
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.debug("topic audio cache unavailable for studio", exc_info=True)
    finally:
        session.close()

    topic_material = [t for t in topics if lecture_uses_topic_material(t)]
    with_audio = [t for t in topic_material if str(t.get("id") or "") in audio_topics]
    if not topic_material:
        audio_key = "no_topics"
    elif not with_audio:
        audio_key = "none"
    elif len(with_audio) == len(topic_material):
        audio_key = "all"
    else:
        audio_key = "partial"
    return {
        "documents": documents,
        "document_ids": doc_ids,
        "unit_rows": unit_rows,
        "chunk_docs": chunk_docs,
        "audio_topics": audio_topics,
        "topic_audio_status": {
            "status": audio_key,
            "message": studio_state.TOPIC_AUDIO_STATUS_MESSAGES[audio_key],
        },
    }


def _studio_equation_replacer(topic: dict):
    """教員向け射影の ``token_replacer``: トピックの式の内部 ID を付録と同じ名前の段
    （印字番号 → 人が付けた名前 → 「この節の式」）へ（IK-0873。内部 ID を名前にしない）。"""
    records: dict[str, dict] = {}
    for block in topic.get("content_blocks") or []:
        if isinstance(block, dict) and block.get("type") == "equations":
            for item in block.get("items") or []:
                if isinstance(item, dict):
                    eq_id = str(item.get("equation_id") or item.get("id") or "").strip()
                    if eq_id:
                        records.setdefault(eq_id, item)

    def _replace(token: str) -> str | None:
        key = str(token or "").rstrip("_.-")
        record = records.get(key)
        if record is not None:
            return _appendix_equation_label(record, key)
        return None

    return _replace


def _topic_studio_view(topic: dict, facts: dict) -> dict:
    """トピックごとの読み取り専用の区画（根拠リンク・注意点の表示・根拠の状態・論文・音声）。

    DP7 の読み替え（2026-10-23・第 25 周 面 D の指揮判断）: **編集欄の本文には投影を掛けない**
    （埋め込み記法を教員が編集するため）。読み取り専用の区画だけを ``project_for_teacher`` に
    通し、内部 ID を式の名前へ写す。編集欄の値（``cautions`` 等）はそのまま返す。
    """
    evidence_items = build_topic_evidence_items(topic)
    replacer = _studio_equation_replacer(topic)
    try:
        projected_items = studio_state.studio_equation_titles(
            project_for_teacher(evidence_items, token_replacer=replacer)
        )
        cautions_display = project_for_teacher(_clean_str_list(topic.get("cautions")), token_replacer=replacer)
    except Exception:  # noqa: BLE001 — DP6
        logger.warning("studio teacher projection failed", exc_info=True)
        projected_items, cautions_display = evidence_items, _clean_str_list(topic.get("cautions"))
    topic_id = str(topic.get("id") or "")
    return {
        "evidence_items": projected_items,
        "cautions_display": cautions_display,
        "evidence_state": studio_state.topic_evidence_state(topic, evidence_items),
        "document_ids": studio_state.topic_document_ids(
            topic,
            course_document_ids=facts.get("document_ids") or [],
            unit_rows_by_key=facts.get("unit_rows") or {},
            chunk_document_by_id=facts.get("chunk_docs") or {},
        ),
        "uses_topic_material": lecture_uses_topic_material(topic),
        "has_topic_audio": topic_id in (facts.get("audio_topics") or set()),
        # IK-0872 / IK-0880: 保存済みの付録がいまの根拠から作る形と違うときだけ。
        **({"appendix_state": appendix} if (appendix := studio_state.topic_appendix_state(topic)) else {}),
        # IK-1081: 是正前の生成規則の作業メモが保存済みの本文・注意点に残るときだけ。
        **({"work_note_state": work_note} if (work_note := studio_state.topic_work_note_state(topic)) else {}),
    }


def _find_course_topic(course_data: dict, topic_id: str, chapter_index: object = None, topic_index: object = None) -> dict | None:
    """正本は ``core/course_data.py::find_course_topic``（Tier3-18 で委譲に変更）。"""
    return find_course_topic(course_data, topic_id, chapter_index, topic_index)


def _clean_str_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [line.strip() for line in value.splitlines() if line.strip()]
    return []


def _topic_figures_for_prompt(topic: dict) -> list[dict]:
    """トピックの evidence_links から kind='figure' を抜き出し、LLM が
    `![[figure:<figure_id>]]` を実 ID で埋め込めるようにする（Phase 4 §7.1）。

    Phase 2 §5.3 続き: 承認済み(approved)/候補(candidate) の contextual
    element_explanations があれば ``explanation`` / ``explanation_status``
    （``"approved"`` | ``"ai_candidate"``）を添える。教員向け下書きの根拠材料のため、
    未確定の candidate も「AI候補」であることが分かるラベル付きで供給してよい
    （学習者向け descriptor / チャット説明とは異なり candidate-only 原則の例外——
    ここでの読者は必ず教員であり、最終確認は教員が下書きをレビューする際に行う）。
    approved を candidate より優先する。element_explanations が無い/未取得の場合は
    従来どおり ``{figure_id, caption}`` のみ返す（情報を落とさない・fail-soft）。
    """
    figures: list[dict] = []
    seen: set[str] = set()
    figure_document_ids: dict[str, str] = {}
    for link in topic.get("evidence_links") or []:
        if not isinstance(link, dict) or link.get("kind") != "figure":
            continue
        figure_id = str(link.get("figure_id") or link.get("target_id") or "").strip()
        if not figure_id or figure_id in seen:
            continue
        seen.add(figure_id)
        figures.append({
            "figure_id": figure_id,
            "caption": str(link.get("caption") or link.get("summary") or ""),
        })
        doc_id = str(link.get("document_id") or "").strip()
        if doc_id:
            figure_document_ids[figure_id] = doc_id

    if not figures or not figure_document_ids:
        return figures

    by_document: dict[str, list[str]] = {}
    for fig_id, doc_id in figure_document_ids.items():
        by_document.setdefault(doc_id, []).append(fig_id)

    # figure_id -> (body, "approved"|"ai_candidate")
    explanations: dict[str, tuple[str, str]] = {}
    session = _pg_session()
    try:
        for doc_id, fig_ids in by_document.items():
            rows = element_explanations.list_for_document(
                session,
                doc_id,
                element_type=element_explanations.ELEMENT_TYPE_FIGURE,
                kind=element_explanations.KIND_CONTEXTUAL,
            )
            by_figure: dict[str, list[dict]] = {}
            for row in rows:
                fid = row.get("element_id")
                if fid in fig_ids:
                    by_figure.setdefault(fid, []).append(row)
            for fig_id in fig_ids:
                candidates = by_figure.get(fig_id) or []
                approved_row = next(
                    (r for r in candidates if r.get("status") == element_explanations.STATUS_APPROVED and r.get("body")),
                    None,
                )
                if approved_row:
                    explanations[fig_id] = (approved_row["body"], "approved")
                    continue
                candidate_row = next(
                    (r for r in candidates if r.get("status") == element_explanations.STATUS_CANDIDATE and r.get("body")),
                    None,
                )
                if candidate_row:
                    explanations[fig_id] = (candidate_row["body"], "ai_candidate")
    except Exception:
        logger.warning("Failed to load figure explanations for lecture studio prompt", exc_info=True)
        explanations = {}
    finally:
        session.close()

    for fig in figures:
        info = explanations.get(fig["figure_id"])
        if info:
            fig["explanation"], fig["explanation_status"] = info
    return figures


def _normalize_check_questions(value: object) -> list[dict]:
    """Normalize legacy string questions and detailed check-question objects."""
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    normalized: list[dict] = []
    for item in items:
        if isinstance(item, str):
            question = item.strip()
            if question:
                normalized.append({
                    "question": question,
                    "model_answer": "",
                    "answer_requirements": [],
                    "explanation": "",
                })
            continue
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or item.get("text") or "").strip()
        if not question:
            continue
        normalized.append({
            "question": question,
            "model_answer": str(item.get("model_answer") or item.get("answer") or "").strip(),
            "answer_requirements": _clean_str_list(
                item.get("answer_requirements")
                or item.get("required_elements")
                or item.get("requirements")
            ),
            "explanation": str(item.get("explanation") or item.get("rationale") or "").strip(),
        })
    return normalized


#: 原稿スタジオのトピック保存が書き換えるフィールドと、その「空」の正規形
#: （監査の ``changed_fields`` の母集合。保存は未指定フィールドを空で埋めるので、
#: 未設定 → 空を「変更」と書かないために正規形で比較する）。本文そのものは監査に
#: 載せず、**どのフィールドが変わったか**だけを列挙する（是正 F11）。
_TOPIC_DRAFT_FIELD_EMPTY: dict[str, object] = {
    "student_material": None,
    "key_concepts": [],
    "spoken_script": "",
    "cautions": [],
    "check_questions": [],
}
_TOPIC_DRAFT_FIELDS = tuple(_TOPIC_DRAFT_FIELD_EMPTY)


def _topic_field_snapshot(topic: dict) -> dict[str, str]:
    """保存前後の比較用に各フィールドを決定論的な文字列へ畳む（値は監査に出さない）。"""
    snapshot: dict[str, str] = {}
    for field, empty in _TOPIC_DRAFT_FIELD_EMPTY.items():
        value = topic.get(field)
        if value is None or value == [] or value == "":
            value = empty
        snapshot[field] = json.dumps(
            value, ensure_ascii=False, sort_keys=True, default=str
        )
    return snapshot


@router.put("/courses/{course_id}/lecture-studio/course-topics/{topic_id}")
def save_lecture_studio_course_topic(
    course_id: str,
    topic_id: str,
    body: dict,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """原稿スタジオで編集したコーストピックの授業用ドラフトを保存する。"""
    course_data = _course_data_for_studio(course_id, current_user)
    target = _find_course_topic(course_data, topic_id, body.get("chapter_index"), body.get("topic_index"))
    if target is None:
        raise HTTPException(status_code=404, detail="Topic not found")

    before = _topic_field_snapshot(target)

    student_material = body.get("student_material")
    if isinstance(student_material, dict):
        source_text = str(student_material.get("source_text") or "")
        target["student_material"] = {
            "source_format": student_material.get("source_format") or "eg-markdown-v1",
            "source_text": source_text,
        }
    target["key_concepts"] = _clean_str_list(body.get("key_concepts"))
    target["spoken_script"] = str(body.get("spoken_script") or "")
    target["cautions"] = _clean_str_list(body.get("cautions"))
    target["check_questions"] = _normalize_check_questions(body.get("check_questions"))

    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT user_id
                FROM learning_courses
                WHERE id = :course_id
                LIMIT 1
            """),
            {"course_id": course_id},
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Course not found")
        if str(row[0]) != str(current_user["id"]) and current_user.get("role") != ROLE_SYSTEM_ADMIN:
            # IK-0908: 理由と出口（所有者へ依頼）を日本語の事実文で返す。画面は detail を描く。
            raise HTTPException(status_code=403, detail=studio_state.TOPIC_SAVE_FORBIDDEN_DETAIL)
        session.execute(
            sa_text("""
                UPDATE learning_courses
                SET data = CAST(:data AS jsonb),
                    updated_at = now()
                WHERE id = :course_id
            """),
            {
                "course_id": course_id,
                "data": json.dumps(course_data, ensure_ascii=False),
            },
        )
        # トピックの授業用教材（student_material）/読み上げ原稿（spoken_script）が変わったため、
        # 生成済みのトピック音声を無効化する（原稿編集時のチャンク音声無効化と同じ方針。
        # 次回の音声生成で作り直される）。表示スライドと音声スライドの食い違いを防ぐ。
        deleted = session.execute(
            sa_text("""
                DELETE FROM topic_lecture_audio_cache
                WHERE course_id = :course_id AND topic_id = :topic_id
            """),
            {"course_id": course_id, "topic_id": topic_id},
        )
        # IK-0877: 消したかどうかを応答に運ぶ（元から音声が無ければ何も告げない）。
        try:
            audio_invalidated = bool(int(getattr(deleted, "rowcount", 0) or 0) > 0)
        except (TypeError, ValueError):
            audio_invalidated = False
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        logger.exception("Failed to save course topic draft: course_id=%s topic_id=%s", course_id, topic_id)
        raise HTTPException(status_code=500, detail="Failed to save topic draft")
    finally:
        session.close()

    # 原則14（是正 F11）: このトピック保存は**学習者に配信される**授業用教材・読み上げ原稿を
    # 上書きし、副作用として当該トピックの生成済み音声を消す。誰がいつどのトピックの
    # 何を変えたかを記帳する（本文は載せず、変わったフィールド名だけを列挙する）。
    after = _topic_field_snapshot(target)
    changed_fields = [f for f in _TOPIC_DRAFT_FIELDS if before.get(f) != after.get(f)]
    record_review_event(
        AUDIT_ENTITY_COURSE_TOPIC,
        course_id,
        "",
        "edited",
        current_user.get("id"),
        {
            "action": "topic_draft_saved",
            "topic_id": topic_id,
            "changed_fields": changed_fields,
            # 保存の副作用を事実として残す（実際に消した行があったときだけ True）。
            # 教員には、音声のあるトピックでは保存ボタンの近くに常時の事実文
            # （TOPIC_AUDIO_SAVE_NOTICE）が出ており、保存後は応答の notice で告げる（IK-0877）。
            "topic_audio_cache_invalidated": audio_invalidated,
        },
    )
    notice = {"notice": studio_state.TOPIC_AUDIO_INVALIDATED_NOTICE} if audio_invalidated else {}
    # IK-0915: この保存がいつ受講者に届くか（版なし = すぐ / 版あり = 発行するまで届かない）。
    delivery = _topic_save_facts_for(course_id, current_user).get("delivery")
    return {"course_id": course_id, "topic_id": topic_id, "status": "edited",
            "audio_invalidated": audio_invalidated, **notice,
            **({"delivery": delivery} if delivery else {})}


def _raw_tex_title_facts(course_data: dict) -> dict:
    from core import label_vocab
    from core.course_data import course_titles_with_raw_tex

    try:
        titles = course_titles_with_raw_tex(course_data)
    except Exception:  # noqa: BLE001 — 知らせが付かないだけ
        return {}
    if not titles:
        return {}
    return {"title_notice": label_vocab.COURSE_TITLE_RAW_TEX_NOTICE, "raw_tex_titles": titles}


_COURSE_TOPIC_DRAFT_PROMPT = """あなたは大学教員の授業用ドラフト作成を支援するアシスタントです。

目的:
- 教員が設定したコースの説明順序と想定受講者の理解を優先する
- Claim / コンポーネント / 数式 / 原文抜粋は、本文の主役ではなく根拠材料として使う
- 教材欄と本文説明を分離する

教材欄の表記:
- Markdown風の軽量表記を使う
- インライン数式は `$...$`
- ブロック数式は `$$...$$`
- `\\(...\\)` や `\\[...\\]` は使わず、必ず `$...$` / `$$...$$` を使う
- 埋め込みは `![[equation:id]]`, `![[figure:id]]`, `![[source:id]]`, `![[claim:id]]`, `![[component:id]]`
- 本文に書く埋め込みはバッククォート（`）で囲まない（ここでの `…` は表記の説明。埋め込みはコードではない）
- `![[figure:id]]` は根拠候補の `figures` に列挙された `figure_id` のみ使用可（一覧に無い id を発明しない）

欄の用途（コース内容生成と同じ規則表 — core/course_content_builder.py::TOPIC_DRAFT_FIELD_RULES）:
""" + TOPIC_DRAFT_FIELD_RULES + TOPIC_DRAFT_HANDOFF_RULE + """
必ずJSONのみを返してください。
JSON文字列内のLaTeXバックスラッシュは必ず `\\Lambda` のように二重化してください。
形式:
{{
  "key_concepts": ["重要概念"],
  "student_material": {{"source_format": "eg-markdown-v1", "source_text": "学生に見せる教材"}},
  "spoken_script": "教員が話せる自然文。音声読み上げ対象。",
  "cautions": ["学生に見せる注意点"],
  "handoff_notes": ["教員への申し送り（学生には見せない）"],
  "check_questions": [
    {{
      "question": "確認問題",
      "model_answer": "模範解答",
      "answer_requirements": ["回答に含めるべき要素"],
      "explanation": "難しい問題では、なぜそうなるかの解説"
    }}
  ]
}}

コーストピック:
{topic_json}

根拠候補:
{evidence_json}

現在の授業用ドラフト:
{draft_json}

教員の指示:
{instructor_prompt}
"""


class CourseTopicStudentMaterialDraft(BaseModel):
    source_format: str = "eg-markdown-v1"
    source_text: str = ""


class CourseTopicDraftLLMResponse(BaseModel):
    key_concepts: list[str] = Field(default_factory=list)
    student_material: CourseTopicStudentMaterialDraft = Field(default_factory=CourseTopicStudentMaterialDraft)
    spoken_script: str = ""
    cautions: list[str] = Field(default_factory=list)
    handoff_notes: list[str] = Field(default_factory=list)
    check_questions: list[dict] = Field(default_factory=list)


def _normalize_course_topic_draft_response(parsed: object) -> dict:
    if isinstance(parsed, BaseModel):
        parsed = parsed.model_dump()
    if not isinstance(parsed, dict):
        parsed = {}
    student_material = parsed.get("student_material")
    if isinstance(student_material, BaseModel):
        student_material = student_material.model_dump()
    if not isinstance(student_material, dict):
        student_material = {"source_format": "eg-markdown-v1", "source_text": str(student_material or "")}
    return {
        "key_concepts": _clean_str_list(parsed.get("key_concepts")),
        "student_material": {
            "source_format": student_material.get("source_format") or "eg-markdown-v1",
            "source_text": str(student_material.get("source_text") or ""),
        },
        "spoken_script": str(parsed.get("spoken_script") or ""),
        "cautions": _clean_str_list(parsed.get("cautions")),
        "check_questions": _normalize_check_questions(parsed.get("check_questions")),
    }


def _rewrite_prompt_draft(topic: dict, draft: dict) -> dict:
    """書き換えの材料に渡す「現在の授業用ドラフト」（IK-1081・製品頭脳 A の所見）。

    是正前の生成規則で保存された作業メモ（本文の「注」の段落・注意点の内部 ID / 作業記録）と、
    旧い規則の付録（定型文「中心的な関係式です」・本文に現れない式）をモデルに写させない:
    付録はいまの根拠から付け直した形に、注の段落と注意点の作業メモは外して渡す。
    応答の比較（``draft_changed``）と保存物は元の ``draft`` のまま（ここはプロンプト用の写し）。
    """
    from core.course_content_builder import is_work_note_text, split_work_note_paragraphs

    out = dict(draft or {})
    material = out.get("student_material")
    if isinstance(material, dict):
        text = str(material.get("source_text") or "")
        try:
            reattached = reattach_generated_appendix(topic or {}, text)
            # 教員が付録を外した下書きに付録を足さない（付録のあるものだけ今の規則に揃える）。
            if reattached.get("had_appendix"):
                text = reattached["source_text"]
        except Exception:  # noqa: BLE001 — 付け直せなければ本文のまま
            logger.debug("rewrite prompt appendix reattach failed", exc_info=True)
        out["student_material"] = {**material, "source_text": split_work_note_paragraphs(text)[0]}
    out["cautions"] = [item for item in _clean_str_list(out.get("cautions")) if not is_work_note_text(item)]
    return out


@router.post("/courses/{course_id}/lecture-studio/course-topics/{topic_id}/draft/rewrite")
def rewrite_lecture_studio_course_topic(
    course_id: str,
    topic_id: str,
    body: dict,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """教員の指示に基づいてコーストピックの授業用ドラフトを生成する。"""
    course_data = _course_data_for_studio_editable(course_id, current_user)
    topic = _find_course_topic(course_data, topic_id, body.get("chapter_index"), body.get("topic_index"))
    if topic is None:
        raise HTTPException(status_code=404, detail="Topic not found")

    draft = {
        "key_concepts": body.get("key_concepts") if body.get("key_concepts") is not None else topic.get("key_concepts", []),
        "student_material": body.get("student_material") if body.get("student_material") is not None else topic.get("student_material", {}),
        "spoken_script": body.get("spoken_script") if body.get("spoken_script") is not None else topic.get("spoken_script", ""),
        "cautions": body.get("cautions") if body.get("cautions") is not None else topic.get("cautions", []),
        "check_questions": body.get("check_questions") if body.get("check_questions") is not None else topic.get("check_questions", []),
    }
    evidence = {
        "summary": topic.get("summary", ""),
        "source_excerpt": topic.get("source_excerpt", ""),
        "linked_component_ids": topic.get("linked_component_ids", []),
        "linked_equation_ids": topic.get("linked_equation_ids", []),
        "source_evidence_ids": topic.get("source_evidence_ids", []),
        "evidence_links": topic.get("evidence_links", []),
        "figures": _topic_figures_for_prompt(topic),
        "content_blocks": topic.get("content_blocks", []),
        "coverage": topic.get("coverage", {}),
        "content_confidence": topic.get("content_confidence", ""),
        # IK-0874: 教員がコースビルダーで選んだ学ぶ単位の中身（コース内容生成の前でも
        # 書き換えの根拠になる。freeze と同じ live 行の読み）。
        "units": _rewrite_unit_grounding(course_data, topic),
    }
    if (
        studio_state.rewrite_grounding_is_empty(evidence)
        and not topic.get("linked_figure_ids")
        and not studio_state.draft_has_body(draft)
    ):
        # 根拠が全部空で、下書きも見出しだけなら LLM を呼ばず、日次上限も消費しない
        # （空の材料で走って「学ぶ単位を紐づけてから」と済んだ操作を求める応答を作らない）。
        # 教員が本文を書いた下書きは、その本文が書き換えの材料になるので通す。
        return {
            **_normalize_course_topic_draft_response(draft),
            "skipped": True,
            "changed": False,
            "notice": studio_state.REWRITE_NO_GROUNDING_NOTICE,
            "figures_restored": False,
        }
    compact_evidence, trimmed_keys = studio_state.compact_rewrite_evidence(evidence)
    prompt = _COURSE_TOPIC_DRAFT_PROMPT.format(
        topic_json=json.dumps({
            "id": topic.get("id", ""),
            "title": topic.get("title", ""),
            "prerequisites": topic.get("prerequisites", []),
        }, ensure_ascii=False, indent=2)[:3000],
        # IK-0909: 直列化してから頭で切らない（末尾の学ぶ単位が落ち JSON も壊れる）。
        # キーごとに予算を配り、学ぶ単位は必ず残し、失敗状態の文は材料から外す。
        evidence_json=json.dumps(compact_evidence, ensure_ascii=False, indent=2),
        draft_json=json.dumps(_rewrite_prompt_draft(topic, draft), ensure_ascii=False, indent=2)[:6000],
        instructor_prompt=str(body.get("prompt") or "")[:2000],
    )

    params = get_llm_params("fast")
    # M層 Phase 3（§6.3）: この実行だけのモデル上書き（scene "lecture_studio"）。
    # **未指定のときは model=None のまま渡し、入口（core/llm.py）の resolve_scene_model に
    # 解決を委ねる**（scripts.py の rewrite と同じ裁定・レビュー指摘 J3 同型。以前は
    # fast tier のモデルを明示引数で渡していたため解決順①に化けて、運用タブ・本人既定の
    # 設定が効かなかった）。feature は下の usage_context が張る "admin:lecture_rewrite" で、
    # ポリシー行も env も無い環境では llm_policy._FEATURE_TIER_ONLY により従来と同じ
    # fast tier に解決される。
    requested_model = str(body.get("model") or "").strip() or None
    if requested_model:
        reason = llm_policy.validate_model_for_scene(llm_policy.SCENE_LECTURE_STUDIO, requested_model)
        if reason:
            raise HTTPException(status_code=422, detail=reason)
    effective_model = requested_model
    effective_effort = None if requested_model else params["reasoning_effort"]

    parsed: object = {}
    consume_lecture_rewrite_quota(current_user["id"])
    with usage_context("admin:lecture_rewrite", user_id=current_user["id"], course_id=course_id):
        # 構造化出力 → 失敗時のみテキスト JSON へ1回降格（共通実装
        # ``core/llm_worker/single_shot.py::structured_call``。コース内容生成
        # （core/course_content_builder.py）と同じ制御フロー）。本文に LaTeX が
        # 混ざるため降格経路は ``repair_backslashes=True``。
        try:
            parsed = structured_call(
                prompt,
                CourseTopicDraftLLMResponse,
                structured_fn=generate_text_with_structured_output,
                text_fn=generate_text,
                model=effective_model,
                text_fallback=True,
                reasoning_effort=effective_effort,
                repair_backslashes=True,
                log_label=f"course topic draft course_id={course_id} topic_id={topic_id}",
            )
        except LLMSingleShotError:
            logger.exception(
                "AI course topic draft retry failed for course_id=%s topic_id=%s", course_id, topic_id
            )
            raise HTTPException(status_code=502, detail="AI draft generation failed")
    result = _normalize_course_topic_draft_response(parsed)
    # IK-0948: 教員宛ての申し送りは注意点に入れず別キーで返す。モデルが注意点に紛れ込ませた
    # 作業メモ（内部 ID・材料の欄名）も決定論で申し送りへ移す（落とさない）。
    kept_cautions, moved_notes = split_cautions_and_handoff(result["cautions"])
    result["cautions"] = kept_cautions
    raw_handoff = parsed.get("handoff_notes") if isinstance(parsed, dict) else getattr(parsed, "handoff_notes", None)
    result["handoff_notes"] = list(dict.fromkeys(_clean_str_list(raw_handoff) + moved_notes))
    # IK-1011: 申し送りが挙げる根拠は教員の画面で読める材料に限る。画面の文と照合できない
    # 引用・引用の無い取り下げには「根拠の表示なし」の事実文を添える（項目は落とさない）。
    try:
        visible = studio_state.teacher_visible_texts(topic, draft, build_topic_evidence_items(topic))
    except Exception:  # noqa: BLE001 — 照合先が組めなければ下書きと題名だけで照らす
        visible = studio_state.teacher_visible_texts(topic, draft, [])
    result["handoff_notes"] = studio_state.qualify_handoff_basis(result["handoff_notes"], visible)
    if not any([
        result["key_concepts"],
        result["student_material"]["source_text"].strip(),
        result["spoken_script"].strip(),
        result["cautions"],
        result["check_questions"],
    ]):
        logger.error("AI course topic draft returned empty result for course_id=%s topic_id=%s", course_id, topic_id)
        raise HTTPException(status_code=502, detail="AI draft response was empty")

    # AI 書き換え耐性（教材図スタジオ設計書 §7.1b-3）: rewrite は本文を丸ごと再生成する
    # ため、トピックに紐づく図（evidence_links ∪ linked_figure_ids）の
    # ``![[figure:id]]`` が黙って消えることがある。消えていたら決定論的に末尾へ復元し、
    # 「位置がリセットされた」ことをフロントへ正直に伝える（黙って直さない）。
    result["figures_restored"] = _restore_missing_figure_embeds(result, topic)
    # IK-0874: 応答が下書きを変えたかを返し、変えなかったら「反映しました」と言わない。
    changed = studio_state.draft_changed(_normalize_course_topic_draft_response(draft), result)
    result["changed"] = changed or bool(result["figures_restored"])
    result["notice"] = (
        studio_state.REWRITE_APPLIED_NOTICE if result["changed"] else studio_state.REWRITE_UNCHANGED_NOTICE
    )
    # IK-0909: 根拠を予算に収めるために省いた材料があれば、そのことを記録して言う。
    if trimmed_keys:
        result["grounding_trimmed"] = list(trimmed_keys)
        result["grounding_notice"] = studio_state.rewrite_grounding_trimmed_notice(trimmed_keys)
    # IK-0908: 保存できない閲覧者（editor）には、書き換えの結果が保存されないことを添える。
    save_facts = _topic_save_facts_for(course_id, current_user)
    if not save_facts.get("can_save"):
        result["save_notice"] = save_facts.get("save_notice") or studio_state.TOPIC_SAVE_OWNER_ONLY_NOTICE
        # IK-0950: 既定の成功文（「保存すると確定します」）に継ぎ足さず置き換える。
        result["can_save"] = False
        if result["changed"]:
            result["notice"] = studio_state.REWRITE_PROPOSAL_UNSAVABLE_NOTICE
    return result


@router.post("/courses/{course_id}/lecture-studio/course-topics/{topic_id}/appendix/reattach")
def reattach_lecture_studio_topic_appendix(
    course_id: str,
    topic_id: str,
    body: dict,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """末尾の決定論付録を、いまの根拠から付け直した本文を返す（DB 非変更・LLM なし）。

    IK-0872 / IK-0880 の残り: 保存済みの付録は読み時に付け直さない。教員がこの操作で
    付け直した本文を編集欄に入れ、[原稿を保存] で確定する（保存は所有者だけ・保存で音声は
    作り直しになる — 既存の保存経路のまま）。``body.source_text`` があれば編集中の本文を使う。
    """
    course_data = _course_data_for_studio_editable(course_id, current_user)
    topic = _find_course_topic(course_data, topic_id, body.get("chapter_index"), body.get("topic_index"))
    if topic is None:
        raise HTTPException(status_code=404, detail="Topic not found")
    material = body.get("student_material") if isinstance(body.get("student_material"), dict) else {}
    source_text = material.get("source_text") if "source_text" in material else body.get("source_text")
    cautions = body.get("cautions") if body.get("cautions") is not None else None
    outcome = reattach_generated_appendix(
        topic,
        None if source_text is None else str(source_text),
        _clean_str_list(cautions) if cautions is not None else None,
    )
    return {
        "course_id": course_id,
        "topic_id": topic_id,
        "student_material": {"source_format": "eg-markdown-v1", "source_text": outcome["source_text"]},
        "changed": bool(outcome["changed"]),
        # 第 25 周 第 6 波（IK-1032）: 結果の分岐（replaced / removed / added / unchanged）と、
        # 分岐ごとの知らせ（サーバの 1 箇所 ``appendix_reattach_notice``）。
        "outcome": outcome.get("outcome") or ("replaced" if outcome["changed"] else "unchanged"),
        "notice": studio_state.appendix_reattach_notice(
            outcome.get("outcome") or ("replaced" if outcome["changed"] else "unchanged")
        ),
    }


@router.post("/courses/{course_id}/lecture-studio/appendix/reattach-all")
def reattach_all_lecture_studio_topic_appendices(
    course_id: str,
    body: dict,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """一覧のトピックの末尾の付録を、いまの根拠から付け直して**保存する**（所有者の一括確定）。

    第 25 周 第 6 波（オーナー判断 1）: 保存済みの付録はシステムが書き直さない。所有者が
    原稿スタジオのコース見出しで題名の一覧を見て、この 1 操作で付け直す。保存は所有者 /
    SYSTEM_ADMIN だけ（トピックの保存と同じ判定）。``body.topic_ids`` は画面に提示した一覧で、
    いま付録が古いトピックとの積だけを付け直す。付け直したトピックの音声は作り直しになる
    （トピックの保存と同じ）。一括確定なので ``decision_context`` を記帳する（DC1）。
    """
    from core import decision_context
    from core.course_content_builder import topic_appendix_is_stale
    from core.course_data import iter_all_topics

    course_data = _course_data_for_studio(course_id, current_user)
    presented = [str(x).strip() for x in (body.get("topic_ids") or []) if str(x or "").strip()]
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("SELECT user_id FROM learning_courses WHERE id = :course_id LIMIT 1"),
            {"course_id": course_id},
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Course not found")
        if str(row[0]) != str(current_user["id"]) and current_user.get("role") != ROLE_SYSTEM_ADMIN:
            raise HTTPException(
                status_code=403, detail=studio_state.APPENDIX_REATTACH_ALL_OWNER_ONLY_NOTICE
            )
        applied: list[str] = []
        titles: list[str] = []
        outcomes: dict[str, str] = {}
        seen: set[int] = set()
        for topic in iter_all_topics(course_data):
            if id(topic) in seen:
                continue
            seen.add(id(topic))
            topic_id = str(topic.get("id") or "")
            if not topic_id or topic_id not in presented or topic_id in applied:
                continue
            try:
                if not topic_appendix_is_stale(topic):
                    continue
                outcome = reattach_generated_appendix(topic)
            except Exception:  # noqa: BLE001 — 付け直せないトピックは触らない
                logger.warning("appendix reattach failed: course=%s topic=%s", course_id, topic_id, exc_info=True)
                continue
            if not outcome.get("changed"):
                continue
            material = topic.get("student_material") if isinstance(topic.get("student_material"), dict) else {}
            topic["student_material"] = {
                "source_format": material.get("source_format") or "eg-markdown-v1",
                "source_text": outcome["source_text"],
            }
            applied.append(topic_id)
            titles.append(str(topic.get("title") or ""))
            outcomes[topic_id] = str(outcome.get("outcome") or "replaced")
        audio_invalidated = False
        if applied:
            session.execute(
                sa_text("""
                    UPDATE learning_courses
                    SET data = CAST(:data AS jsonb), updated_at = now()
                    WHERE id = :course_id
                """),
                {"course_id": course_id, "data": json.dumps(course_data, ensure_ascii=False)},
            )
            deleted = session.execute(
                sa_text("""
                    DELETE FROM topic_lecture_audio_cache
                    WHERE course_id = :course_id AND topic_id = ANY(:topic_ids)
                """),
                {"course_id": course_id, "topic_ids": applied},
            )
            try:
                audio_invalidated = bool(int(getattr(deleted, "rowcount", 0) or 0) > 0)
            except (TypeError, ValueError):
                audio_invalidated = False
            session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        logger.exception("Failed to reattach appendices: course_id=%s", course_id)
        raise HTTPException(status_code=500, detail="Failed to reattach appendices")
    finally:
        session.close()

    if applied:
        ctx = decision_context.build_decision_context(
            basis=decision_context.BASIS_LECTURE_STUDIO_APPENDIX_REATTACH_ALL,
            presented_ids=presented,
            applied_ids=applied,
            alternatives=[decision_context.ALT_DESELECT, decision_context.ALT_EDIT, decision_context.ALT_SKIP_STEP],
            reopen_path="PUT /api/admin/courses/{course_id}/lecture-studio/course-topics/{topic_id}",
            evidence_shown=None,
            skipped_ids=[t for t in presented if t not in applied],
            skipped_reason="not_stale_or_unchanged",
        )
        record_review_event(
            AUDIT_ENTITY_COURSE_TOPIC,
            course_id,
            "",
            "edited",
            current_user.get("id"),
            decision_context.attach_decision_context(
                {
                    "action": "topic_appendix_reattached_all",
                    "topic_ids": applied,
                    "outcomes": outcomes,
                    "changed_fields": ["student_material"],
                    "topic_audio_cache_invalidated": audio_invalidated,
                },
                ctx,
            ),
        )
    delivery = _topic_save_facts_for(course_id, current_user).get("delivery")
    # IK-1080: 結果の分岐（外した / 作り直した / 新しく付けた）ごとに段を分けて題名を言う。
    outcome_items = [(outcomes.get(tid, "replaced"), title) for tid, title in zip(applied, titles)]
    notice = studio_state.appendix_reattach_all_notice(outcome_items)
    return {
        "course_id": course_id,
        "applied_topic_ids": applied,
        "outcomes": outcomes,
        "outcome_groups": studio_state.appendix_reattach_all_outcome_groups(outcome_items),
        "changed": bool(applied),
        "audio_invalidated": audio_invalidated,
        "notice": notice,
        **({"audio_notice": studio_state.TOPIC_AUDIO_INVALIDATED_NOTICE} if audio_invalidated else {}),
        **({"delivery": delivery} if delivery and applied else {}),
    }


def _rewrite_unit_grounding(course_data: dict, topic: dict) -> list[dict]:
    """``topic.units`` をコースの論文の live 行で解決した中身（読めなければ選んだ名前だけ）。"""
    if not studio_state.topic_has_units(topic):
        return []
    from services import list_course_source_document_ids

    rows: dict = {}
    try:
        doc_ids = sorted(list_course_source_document_ids(course_data))
    except Exception:  # noqa: BLE001
        doc_ids = []
    if doc_ids:
        session = _pg_session()
        try:
            rows = load_units_for_documents(session, doc_ids)
        except Exception:  # noqa: BLE001 — fail-soft（選んだ名前だけで続ける）
            logger.debug("learning units unavailable for rewrite", exc_info=True)
        finally:
            session.close()
    return studio_state.unit_grounding_for_prompt(topic, rows)


def _restore_missing_figure_embeds(result: dict, topic: dict) -> bool:
    """rewrite 応答の本文から消えた図 embed を末尾へ復元する。復元したら True。

    注入そのものは ``core.course_content_builder._ensure_required_figures_in_material``
    （コース内容生成と同じ決定論注入）に委譲し、「何が欠けていたか」の判定だけを行う
    （空白の正規化だけで ``figures_restored`` が立たないようにするため）。
    """
    material = result.get("student_material")
    source_text = str(material.get("source_text") or "") if isinstance(material, dict) else ""
    missing = [
        item
        for item in _required_figure_items(topic)
        if item.get("figure_id") and f"![[figure:{item['figure_id']}]]" not in source_text
    ]
    if not missing:
        return False
    _ensure_required_figures_in_material(result, topic)
    return True


@router.get("/courses/{course_id}/lecture-studio/document-structure")
def get_lecture_studio_document_structure(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """コースに紐づく教材の文書構造を返す。

    優先順: document_analysis_runs._artifacts.document_structure > chunks のセクション情報
    """
    course_data = _course_data_for_studio(course_id, current_user)
    sources = course_sources(course_data)
    material_ids = course_source_material_ids(course_data)

    if not material_ids:
        return {"course_id": course_id, "documents": []}

    mid_placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
    params: dict = {f"mid_{i}": mid for i, mid in enumerate(material_ids)}

    # --- 教材 → document_id マッピング + タイトル取得 ---
    session = _pg_session()
    try:
        mat_rows = session.execute(
            sa_text(f"""
                SELECT m.id AS material_id, m.title AS material_title,
                       d.id AS document_id, d.title AS doc_title
                FROM materials m
                LEFT JOIN documents d ON d.material_id = m.id
                WHERE m.id IN ({mid_placeholders})
                ORDER BY m.id
            """),
            params,
        ).fetchall()
    finally:
        session.close()

    # material_id → {document_id, title}
    mat_map: dict[str, dict] = {}
    for r in mat_rows:
        mid = str(r[0])
        if mid not in mat_map:
            mat_map[mid] = {
                "material_id": mid,
                "material_title": r[1] or "",
                "document_id": str(r[2]) if r[2] else "",
                "doc_title": r[3] or "",
            }

    # --- Agent 復元済み文書構造は**採用 run** から読む（C-8）---------------
    # 知識構造の見直し 2026-09-12 C-8: 以前はここだけ material ごとに
    # ``ORDER BY created_at DESC LIMIT 1``（status 不問）の自前 SQL を発行していたため、
    # 走行中の再解析 run の途中構造が原稿スタジオに出得た。成果物参照の正本
    # ``resolve_artifact_runs``（adopted）に寄せ、ついでに N+1 セッションも解消する。
    # 本エンドポイントは「解析済みの構造」を返すものなので、``analysis_status`` も
    # 同じ採用 run の状態にする（採用 run が無ければ "not_started" = 出せる構造がまだない）。
    doc_ids = sorted({m["document_id"] for m in mat_map.values() if m["document_id"]})
    adopted_runs: dict[str, dict] = {}
    if doc_ids:
        session = _pg_session()
        try:
            adopted_runs = resolve_artifact_runs(session, doc_ids, stages=("document_structure",))
        finally:
            session.close()

    documents_out = []
    for source in sources:
        mid = source.get("material_id", "")
        if not mid or mid not in mat_map:
            continue
        mat = mat_map[mid]
        doc_id = mat["document_id"]

        agent_structure = None
        analysis_status = "not_started"
        run_entry = adopted_runs.get(doc_id) if doc_id else None
        if run_entry:
            analysis_status = run_entry.get("status") or "not_started"
            stage_outputs = run_entry.get("stage_outputs") or {}
            artifacts = stage_outputs.get("_artifacts") or {}
            agent_structure = artifacts.get("document_structure")

        # --- チャンクベースのフォールバック構造 ---
        chunks = _get_course_chunks(course_data)
        doc_chunks = [c for c in chunks if (c.get("document_id") or c.get("material_id")) == (doc_id or mid)]
        sections: dict[str, dict] = {}
        for c in doc_chunks:
            sid = c.get("section_id") or "default"
            if sid not in sections:
                sections[sid] = {
                    "section_id": sid,
                    "title": c.get("section_title") or sid,
                    "level": c.get("section_level", 0),
                    "order": c.get("section_order", 0),
                    "chunks": [],
                }
            sections[sid]["chunks"].append({
                "chunk_id": c["id"],
                "chunk_index": c.get("chunk_index", 0),
                "text": (c.get("text") or "")[:200],
                "page_start": c.get("page_start"),
                "page_end": c.get("page_end"),
                "status": _chunk_status(c),
            })
        sections_list = sorted(sections.values(), key=lambda s: s["order"])

        documents_out.append({
            "material_id": mid,
            "material_title": source.get("title") or mat["material_title"],
            "document_id": doc_id,
            "analysis_status": analysis_status,
            "agent_structure": agent_structure,
            "sections": sections_list,
        })

    return {"course_id": course_id, "documents": documents_out}


@router.get("/courses/{course_id}/lecture-studio/components")
def get_lecture_studio_components(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """コースの理論コンポーネント一覧とグラフを返す。

    - ``theory_components`` から全コンポーネントを取得
    - ``theory_component_graphs`` からすべての依存グラフを取得
    - ``theory_claims`` から各コンポーネントに紐づくclaimを集約
    """
    course_data = _course_data_for_studio(course_id, current_user)
    source_document_ids: list[str] = []
    material_ids = course_source_material_ids(course_data)
    if material_ids:
        mid_placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
        params_mid: dict = {f"mid_{i}": mid for i, mid in enumerate(material_ids)}
        session = _pg_session()
        try:
            doc_rows = session.execute(
                sa_text(f"SELECT DISTINCT document_id FROM chunks WHERE material_id IN ({mid_placeholders})"),
                params_mid,
            ).fetchall()
            source_document_ids = [str(r[0]) for r in doc_rows if r[0]]
        finally:
            session.close()

    component_filter = "course_id = :course_id"
    component_params: dict = {"course_id": course_id}
    if source_document_ids:
        # migration 080 以降 theory_components.document_id は uuid（バインドを明示キャストする）。
        doc_placeholders = ", ".join(f"CAST(:doc_{i} AS uuid)" for i in range(len(source_document_ids)))
        component_filter = f"({component_filter} OR document_id IN ({doc_placeholders}))"
        component_params.update({f"doc_{i}": doc_id for i, doc_id in enumerate(source_document_ids)})

    # --- theory_components ---
    session = _pg_session()
    try:
        comp_rows = session.execute(
            sa_text(f"""
                SELECT id, course_id, primary_chunk_id, name, component_type, summary, status,
                       source_chunks, inputs, outputs, preconditions, constraints,
                       invalid_conditions, dependencies, blackbox_policy, validation_warnings,
                       teacher_notes, source_scope, evidence_claims, maturity_level, maturity_source,
                       review_status, cautions, connectors, created_at, updated_at,
                       component_type_text, internal_flow, duplicate_candidates
                FROM theory_components_live
                WHERE {component_filter}
                ORDER BY updated_at DESC, created_at DESC
            """),
            component_params,
        ).fetchall()
    finally:
        session.close()

    def _jv(v: object, default: object) -> object:
        if v is None:
            return default
        if isinstance(v, (dict, list)):
            return v
        if isinstance(v, str) and v.strip():
            try:
                return json.loads(v)
            except Exception:
                pass
        return default

    components = []
    for row in comp_rows:
        components.append({
            "id": str(row[0]),
            "course_id": row[1],
            "primary_chunk_id": str(row[2]) if row[2] else None,
            "name": row[3] or "",
            "component_type": row[26] or row[4] or "",
            "summary": row[5] or "",
            "status": row[6] or "candidate",
            "source_chunks": _jv(row[7], []),
            "inputs": _jv(row[8], []),
            "outputs": _jv(row[9], []),
            "preconditions": _jv(row[10], []),
            "dependencies": _jv(row[13], []),
            "evidence_claims": _jv(row[18], []),
            "maturity_level": row[19] or "paper_claim",
            "review_status": row[21] or "teacher_review_required",
            "cautions": _jv(row[22], []),
        })

    # --- theory_component_graphs ---
    graph_edges: list[dict] = []
    graph_nodes: list[dict] = []
    session = _pg_session()
    try:
        graph_rows = session.execute(
            sa_text(f"""
                SELECT document_id::text AS document_id, graph_json, validation_results
                FROM theory_component_graphs
                WHERE {component_filter}
                ORDER BY updated_at DESC
            """),
            component_params,
        ).fetchall()
    finally:
        session.close()
    graphs_by_doc: list[dict] = []
    for row in graph_rows:
        gj = _jv(row[1], {})
        graphs_by_doc.append({
            "document_id": row[0],
            "edges": _jv(gj.get("edges") if isinstance(gj, dict) else None, []),  # type: ignore[attr-defined]
            "nodes": _jv(gj.get("nodes") if isinstance(gj, dict) else None, []),  # type: ignore[attr-defined]
            "validation_results": _jv(row[2], []),
        })
        graph_edges.extend(_jv(gj.get("edges") if isinstance(gj, dict) else None, []))  # type: ignore[attr-defined]
        graph_nodes.extend(_jv(gj.get("nodes") if isinstance(gj, dict) else None, []))  # type: ignore[attr-defined]

    # --- analysis status ---
    analysis_status = "not_started"
    if source_document_ids:
        session = _pg_session()
        try:
            status_rows = session.execute(
                sa_text("""
                    SELECT status FROM document_analysis_runs
                    WHERE document_id = ANY(CAST(:doc_ids AS uuid[]))
                    ORDER BY created_at DESC
                    LIMIT 10
                """),
                {"doc_ids": source_document_ids},
            ).fetchall()
        finally:
            session.close()
        statuses = [r[0] for r in status_rows]
        if "running" in statuses:
            analysis_status = "running"
        elif "completed" in statuses:
            analysis_status = "completed"
        elif "failed" in statuses:
            analysis_status = "failed"
        elif "pending" in statuses:
            analysis_status = "pending"

    return {
        "course_id": course_id,
        "analysis_status": analysis_status,
        "components": components,
        "graphs_by_document": graphs_by_doc,
        "all_edges": graph_edges,
        "all_nodes": graph_nodes,
    }
