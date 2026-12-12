"""Episteme Graph — ビジネスロジック関数。

ルーターから呼び出されるヘルパー関数群。循環インポートを防ぐため main.py から分離。
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass

from sqlalchemy import text as sa_text

from core import candidate_flow
from core import document_refs as _document_refs
from core.course_data import (
    course_llm_models,
    course_source_material_ids,
    course_sources,
    course_topics,
    find_course_topic,
)
from core.display_projection import mask_internal_ids
from core.element_vocab import claim_type_label
from core.focus_document import FocusDocument, resolve_focus_document
from core.lecture import normalize_to_placeholder_format as _normalize_formulas
from core.llm import generate_text, generate_text_with_structured_output, generate_embeddings, get_embedding_dim
from core.llm_worker.single_shot import json_call
from core.personal_graph import graph_data as personal_graph_data
from core.postgres import get_session as _pg_session
from core.privacy import K_ANONYMITY
from core.schema import (
    AUDIT_ENTITY_MISCONCEPTION,
    AUDIT_ENTITY_STRUCTURE_ANCHOR,
    AUDIT_ENTITY_TENSION,
    PaperStructure,
)
from core.storage import get_storage_client as _get_storage
# 教材図（teaching_figure_studio_design.md §3.1）: course_id への FK を持たないため、
# コース削除3経路すべてで明示削除する。
from core.teaching_figures import store as _teaching_figures_store
from core.text_hygiene import strip_control_sequences

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Background material processing state
# ---------------------------------------------------------------------------

_material_lock = threading.Lock()
_material_status: dict[str, dict] = {}


# ---------------------------------------------------------------------------
# Background task DB helpers (Issue #63)
# ---------------------------------------------------------------------------


def create_background_task(
    task_id: str,
    task_type: str = "material_processing",
    created_by: str | None = None,
) -> None:
    """background_tasks テーブルにタスクレコードを作成する。"""
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO background_tasks (id, task_type, status, created_by)
                VALUES (:id, :task_type, 'pending', CAST(:created_by AS uuid))
            """),
            {"id": task_id, "task_type": task_type, "created_by": created_by},
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def update_background_task(
    task_id: str,
    status: str,
    result_data: dict | None = None,
    error_message: str | None = None,
) -> None:
    """background_tasks テーブルのステータスを更新する。"""
    session = _pg_session()
    try:
        params: dict = {"id": task_id, "status": status}
        set_clauses = ["status = :status", "updated_at = now()"]

        if result_data is not None:
            set_clauses.append("result_data = CAST(:result_data AS jsonb)")
            params["result_data"] = json.dumps(result_data, ensure_ascii=False)
        if error_message is not None:
            set_clauses.append("error_message = :error_message")
            params["error_message"] = error_message

        session.execute(
            sa_text(f"UPDATE background_tasks SET {', '.join(set_clauses)} WHERE id = :id"),
            params,
        )
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("Failed to update background task %s: %s", task_id, status, exc_info=True)
    finally:
        session.close()


#: サーバの再起動で中断したタスクに残す事実文（IK-1397）。
ORPHANED_TASK_MESSAGE = "サーバの再起動で中断しました。もう一度実行してください。"


def fail_orphaned_background_tasks() -> int:
    """起動時に、前のプロセスが残した実行中のタスクを失敗に倒す（IK-1397）。

    バックグラウンドのタスクはプロセス内のスレッドで走るので、サーバが再起動すると
    ``pending`` / ``processing`` の行だけが残り、誰も進めない。残った行は
    ``_get_active_task_for_material`` に「実行中」と数えられ、同じ教材の再実行を
    いつまでも 409 にしていた。起動直後（まだどのスレッドも走っていない時点）に
    1 回だけ呼ぶ。行は消さない（status の遷移と理由の記録だけ）。
    """
    session = _pg_session()
    try:
        result = session.execute(
            sa_text(
                """
                UPDATE background_tasks
                SET status = 'failed', error_message = :msg, updated_at = now()
                WHERE status IN ('pending', 'processing')
                """
            ),
            {"msg": ORPHANED_TASK_MESSAGE},
        )
        # 同じ理由で、解析の run と教材の状態も「実行中」のまま残る（教材一覧が解析中のまま動かない・
        # 走っていない run が「running」と出る — LQG 周回 12-11）。通常の失敗の経路と同じ状態へ倒す。
        session.execute(
            sa_text(
                """
                UPDATE document_analysis_runs
                SET status = 'failed', error_message = :msg, completed_at = now(), updated_at = now()
                WHERE status = 'running'
                """
            ),
            {"msg": ORPHANED_TASK_MESSAGE},
        )
        session.execute(
            sa_text("UPDATE documents SET status = 'failed', updated_at = now() WHERE status = 'processing'")
        )
        session.commit()
        return int(result.rowcount or 0)
    except Exception:
        session.rollback()
        logger.warning("Failed to fail orphaned background tasks", exc_info=True)
        return 0
    finally:
        session.close()


def get_background_task(task_id: str) -> dict | None:
    """background_tasks テーブルからタスク情報を取得する。"""
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT id, task_type, status, result_data, error_message, created_at, updated_at
                FROM background_tasks WHERE id = :id
            """),
            {"id": task_id},
        ).fetchone()
        if not row:
            return None
        task_type = row[1]
        result_data = row[3] or {}
        # Revision-pipeline tasks carry their own stage from the worker and must
        # NOT be enriched from the latest initial/non-revision run, which would
        # overwrite the revision stage with the initial run's current_stage
        # (#414-2). Their progress is read via the revision status API instead.
        is_revision_task = (
            task_type == "revision_pipeline"
            or (isinstance(result_data, dict) and result_data.get("revision_run_id"))
        )
        if isinstance(result_data, dict) and result_data.get("document_id") and not is_revision_task:
            run = session.execute(
                sa_text(
                    """
                    SELECT status, current_stage, error_message, stage_outputs
                    FROM document_analysis_runs
                    -- migration 080 以降 document_id は uuid（空文字は NULLIF で倒す）。
                    WHERE document_id = CAST(NULLIF(:document_id, '') AS uuid)
                      AND (run_type IS NULL OR run_type <> 'revision')
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                ),
                {"document_id": result_data["document_id"]},
            ).fetchone()
            if run:
                stage = run[1] or result_data.get("stage")
                stage_outputs = run[3] or {}
                stage_info = stage_outputs.get(stage) if isinstance(stage_outputs, dict) else {}
                if not isinstance(stage_info, dict):
                    stage_info = {}
                enriched = dict(result_data)
                enriched.update({
                    "stage": stage,
                    "analysis_status": run[0],
                })
                enriched.update(stage_info)
                result_data = enriched
        return {
            "task_id": row[0],
            "task_type": row[1],
            "status": row[2],
            "result_data": result_data,
            "error_message": row[4] or (run[2] if 'run' in locals() and run else None),
            "created_at": row[5].isoformat() if row[5] else "",
            "updated_at": row[6].isoformat() if row[6] else "",
        }
    finally:
        session.close()


def get_latest_revision_task(revision_run_id: str) -> dict | None:
    """Latest revision_pipeline task for a revision run (#414-4 reload restore).

    Returns id/status/stage/progress so the UI can restore polling after a reload
    without ever pulling in another revision's task. No initial-run enrichment is
    applied (revision tasks carry their own stage).
    """
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT id, task_type, status, result_data, error_message, created_at, updated_at
                FROM background_tasks
                WHERE task_type = 'revision_pipeline'
                  AND result_data IS NOT NULL
                  AND result_data->>'revision_run_id' = :rev
                ORDER BY created_at DESC
                LIMIT 1
            """),
            {"rev": revision_run_id},
        ).fetchone()
        if not row:
            return None
        result_data = row[3] or {}
        return {
            "task_id": row[0],
            "task_type": row[1],
            "status": row[2],
            "stage": (result_data or {}).get("stage") if isinstance(result_data, dict) else None,
            "result_data": result_data,
            "error_message": row[4],
            "created_at": row[5].isoformat() if row[5] else "",
            "updated_at": row[6].isoformat() if row[6] else "",
        }
    finally:
        session.close()


def get_active_task_for_course(course_id: str) -> dict | None:
    """指定コースに紐づく進行中 (pending/processing) タスクを最新1件返す (Issue #139)。"""
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT id, task_type, status, result_data, error_message, created_at, updated_at
                FROM background_tasks
                WHERE status IN ('pending', 'processing')
                  AND result_data IS NOT NULL
                  AND result_data->>'course_id' = :course_id
                ORDER BY created_at DESC
                LIMIT 1
            """),
            {"course_id": course_id},
        ).fetchone()
        if not row:
            return None
        return {
            "task_id": row[0],
            "task_type": row[1],
            "status": row[2],
            "result_data": row[3],
            "error_message": row[4],
            "created_at": row[5].isoformat() if row[5] else "",
            "updated_at": row[6].isoformat() if row[6] else "",
        }
    finally:
        session.close()

# ---------------------------------------------------------------------------
# Course CRUD helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CourseEntry:
    """学習者のコースへの入場判定（第 25 周 第 3 波・IK-0945）。

    「どのコースに入れるか」の条件式の**唯一の正本**。``get_course_data`` /
    ``get_accessible_course_data`` / 受講開始（``enroll_course``）/ コース一覧の事実文は
    すべてこの判定を読み、経路ごとに入場の規則を書かない。

    - ``is_owner``: 所有者。
    - ``is_enrolled``: 受講の行（``learning_states``）がある。**受講中のコースが後から
      非公開になっても、受講者は読み続けられる**（オーナー判断の推奨どおり。学習者の記録と
      途中の学習を所有者の操作で黙って切らない）。
    - ``open_for_enrollment``: いま新規の受講を受け付けている（公開テンプレート / 所属
      グループへの共有 / object_group_permissions の viewer・editor）。非公開化で止まるのは
      ここだけ（＝新規の受講開始）。
    """

    exists: bool
    data: dict | None
    is_owner: bool = False
    is_enrolled: bool = False
    open_for_enrollment: bool = False

    @property
    def readable(self) -> bool:
        return self.exists and (self.is_owner or self.is_enrolled or self.open_for_enrollment)


def course_open_for_enrollment(
    user_id: str,
    course_id: str,
    *,
    visibility: str | None,
    group_id: object | None,
    is_published: bool,
    is_template: bool,
) -> bool:
    """コースがいまこの利用者の新規の受講を受け付けているか（入場判定の正本の一部）。"""
    if (visibility or "private") == "public" and is_published and is_template:
        return True
    if visibility == "group" and group_id and user_can_access_group(user_id, str(group_id)):
        return True
    return user_can_view_course(user_id, course_id)


def resolve_course_entry(user_id: str, course_id: str, *, check_open: bool = False) -> CourseEntry:
    """学習者の入場判定を 1 回で解決する（IK-0945）。

    ``check_open=False`` のときは所有者・受講者について受付状態を調べない（チャット等の
    毎メッセージの経路で余計な問い合わせをしない）。受講の行も所有もない利用者については
    常に受付状態を調べる（それが入場の唯一の根拠になるため）。
    """
    session = _pg_session()
    try:
        record = session.execute(
            sa_text("""
                SELECT data, user_id, COALESCE(visibility, 'private'),
                       group_id, COALESCE(is_published, false), COALESCE(is_template, false)
                FROM learning_courses
                WHERE id = :course_id
                LIMIT 1
            """),
            {"course_id": course_id},
        ).fetchone()
        if not record or not record[0]:
            return CourseEntry(exists=False, data=None)
        data_raw, owner_id, visibility, group_id, is_published, is_template = tuple(record)[:6]
        data = data_raw if isinstance(data_raw, dict) else json.loads(data_raw)
        is_owner = str(owner_id) == str(user_id)
        is_enrolled = False
        if not is_owner:
            state_row = session.execute(
                sa_text("""
                    SELECT 1 FROM learning_states
                    WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                    LIMIT 1
                """),
                {"user_id": user_id, "course_id": course_id},
            ).fetchone()
            is_enrolled = bool(state_row)
    finally:
        session.close()

    open_ = False
    if check_open or not (is_owner or is_enrolled):
        open_ = course_open_for_enrollment(
            user_id, course_id,
            visibility=visibility, group_id=group_id,
            is_published=bool(is_published), is_template=bool(is_template),
        )
    return CourseEntry(
        exists=True, data=data, is_owner=is_owner, is_enrolled=is_enrolled,
        open_for_enrollment=open_,
    )


def get_course_data(user_id: str, course_id: str) -> dict | None:
    """LearningCourse のマスターデータを返す（オーナー or 受講者）。

    Issue #145: オーナー特例を削除。教員であっても自身の learning_states を通じて
    アクセスし、一般学生と同じ学習体験を得る。
    - オーナーが learning_states を持っていない場合は自動作成する。
    - マスターデータのみを返す（個人レイヤーは get_personal_layer() で別途取得）。

    入場判定は :func:`resolve_course_entry`（IK-0945 の正本）。この経路は受講の行を要する
    （受講を開始していない公開コースはここでは開けない — 受講開始は enroll の経路）。
    受講中のコースは非公開になった後も読める。
    """
    entry = resolve_course_entry(user_id, course_id)
    if not entry.exists:
        return None
    if entry.is_owner:
        # Issue #145: オーナーも learning_states を保持する（自動作成）
        enroll_user_in_course(user_id, course_id)
        return entry.data  # 所有者は HEAD（working copy）
    if not entry.is_enrolled:
        return None

    # V層（migration 037）: 受講学習者（非所有者）の主経路も発行版に追従させる。
    # editor は HEAD、純 viewer・学習者は有効な版のスナップショット（未発行なら live）。
    return _apply_course_version_view(course_id, user_id, entry.data)


def get_course_live_llm_models(course_id: str) -> dict:
    """コースの ``data.llm_models`` を **版ピン適用前の live（HEAD）行**から読む。

    M層 Phase 3（``docs/features/llm_model_selection_design.md`` §6.4）: モデル選択は
    学習内容ではなく運用パラメータのため、学習者が V層の版スナップショットを見ている
    場合でも、モデル解決だけは所有者の現在の設定に常に従う。``get_course_data()`` は
    非所有者に ``_apply_course_version_view`` 適用後のデータを返しうるため、ここでは
    それを経由せず ``learning_courses.data`` を直接1回 SELECT する（存在しない
    course_id・NULL data は空 dict）。

    fail-open: この呼び出しはチャット本体のホットパス（メッセージ毎）に乗るため、
    DB 取得に失敗しても例外を伝播させずチャットを止めない（``course_deletion_notice``
    と同型。未設定 = システム既定へフォールバックするだけなので安全に握りつぶせる）。
    """
    try:
        session = _pg_session()
        try:
            row = session.execute(
                sa_text("SELECT data FROM learning_courses WHERE id = :course_id LIMIT 1"),
                {"course_id": course_id},
            ).fetchone()
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — fail-open（設計書 M2: 既定で完結する）
        logger.warning(
            "get_course_live_llm_models: failed to load course %s; falling back to no override",
            course_id, exc_info=True,
        )
        return {}
    if not row or not row[0]:
        return {}
    data = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    return course_llm_models(data)


def get_personal_layer(user_id: str, course_id: str) -> dict:
    """ユーザー固有の学習レイヤーデータを返す。

    Issue #145: マスターコースとは分離して管理される個人データ。
    - misconceptions_by_topic: トピックIDをキーとした誤解メモ（**AI の候補**）のリスト
    - chat_anchors: チャット履歴から生成された注釈データ（将来拡張用）

    誤解メモは読み時に正規化して返す（是正 F5）: ``status`` の無い旧行は ``candidate``、
    中身のない訂正文は ``correct=None`` になり、各行は安定 ``id`` を持つ。UI は
    candidate を「AI が訂正を提案した箇所（未確認）」として仮説文体で出し、
    ``confirmed`` にだけ「誤解」と書く。
    """
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT personal_graph FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()
        if not row or not row[0]:
            return {"misconceptions_by_topic": {}, "chat_anchors": {}}
        raw = row[0] if isinstance(row[0], dict) else json.loads(row[0])
        # personal_graph 列の読み書きは core.personal_graph.graph_data アクセサに一本化
        # （Phase P-0。素の dict アクセスを新規に書かない）。
        data = personal_graph_data.parse_personal_graph(raw)
        return {
            "misconceptions_by_topic": personal_graph_data.normalized_misconceptions_by_topic(data),
            "chat_anchors": dict(data.chat_anchors),
        }
    finally:
        session.close()


def user_is_enrolled(user_id: str, course_id: str) -> bool:
    """ユーザーが learning_states を通じてコースに受講登録済みかを判定する。"""
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT 1 FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()
        return row is not None
    finally:
        session.close()


def enroll_user_in_course(user_id: str, course_id: str) -> bool:
    """learning_states に受講レコードを作成する（UNIQUE で二重受講を防止）。

    戻り値は「新しい受講記録を作ったか」。既に受講中なら False（ON CONFLICT DO NOTHING）。
    """
    session = _pg_session()
    try:
        result = session.execute(
            sa_text("""
                INSERT INTO learning_states (id, user_id, course_id)
                VALUES (gen_random_uuid(), CAST(:user_id AS uuid), :course_id)
                ON CONFLICT (user_id, course_id) DO NOTHING
            """),
            {"user_id": user_id, "course_id": course_id},
        )
        session.commit()
        rowcount = getattr(result, "rowcount", None)
        return not (isinstance(rowcount, int) and rowcount == 0)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def record_personal_misconception(
    user_id: str,
    course_id: str,
    topic_id: str,
    misconception: dict,
) -> None:
    """learning_states.personal_graph.misconceptions_by_topic に誤解メモを記録する。

    受講者が学習チャットで検出した誤解メモは、マスターコースではなくこの per-user 状態に
    保存する。**件数上限は無い**（是正 F5: かつての「per-topic 最新5件」は 6件目で古い行が
    黙って消えるため 2026-09-10 に撤廃した。原則3 情報を落とさない）。
    未受講の場合はレコードを自動生成してから書き込む（オーナーが自コースで学習する場合など）。
    """
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO learning_states (id, user_id, course_id)
                VALUES (gen_random_uuid(), CAST(:user_id AS uuid), :course_id)
                ON CONFLICT (user_id, course_id) DO NOTHING
            """),
            {"user_id": user_id, "course_id": course_id},
        )
        row = session.execute(
            sa_text("""
                SELECT personal_graph FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()

        personal_raw = row[0] if row and row[0] is not None else {}
        raw = personal_raw if isinstance(personal_raw, dict) else json.loads(personal_raw)
        # 「先頭に追加」（上限なし・古い行を消さない）はアクセサ側が正本（Phase P-0）。
        data = personal_graph_data.parse_personal_graph(raw)
        data = personal_graph_data.append_misconception(data, topic_id, misconception)

        session.execute(
            sa_text("""
                UPDATE learning_states
                SET personal_graph = CAST(:personal AS jsonb),
                    updated_at = now()
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
            """),
            {
                "user_id": user_id,
                "course_id": course_id,
                "personal": json.dumps(personal_graph_data.to_jsonb(data), ensure_ascii=False),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _course_topic_ids(course_data: dict) -> list[str]:
    """course_data.topics[].id を文字列で正規化して返す（id 無しはスキップ）。"""
    return [str(t["id"]) for t in course_topics(course_data) if t.get("id")]


def _course_completed_from_topic_ids(topic_ids: list[str], completed_topics: dict) -> bool:
    """コース完了状態を保存値ではなく毎回導出する。

    現在のコーストピック集合すべてが completed_topics に含まれ、かつトピックが
    1件以上あることを条件にする（トピックが1件も無いコースを完了扱いにしない。
    また、コース構成が後から変わった場合に古い完了断定を残さないよう、判定は
    常にこの関数を通す）。
    """
    if not topic_ids:
        return False
    return all(tid in completed_topics for tid in topic_ids)


def record_topic_check_pass(
    user_id: str,
    course_id: str,
    topic_id: str,
    course_data: dict,
) -> dict:
    """確認問題の合格を learning_states.progress_data に永続化する。

    - `progress_data.completed_topics`（topic_id → ISO8601 UTC タイムスタンプ）に upsert する。
      既に完了済みのトピックはタイムスタンプを上書きしない。
    - 現在のコーストピック（`core.course_data.course_topics`）が全て completed_topics に
      含まれ、かつ `progress_data.course_completed_at` が未設定なら現在時刻を設定する
      （一度設定した完了時刻は上書きしない）。
    - 未受講の場合はレコードを自動生成してから書き込む（record_personal_misconception と同じパターン）。
    """
    topic_ids = _course_topic_ids(course_data)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO learning_states (id, user_id, course_id)
                VALUES (gen_random_uuid(), CAST(:user_id AS uuid), :course_id)
                ON CONFLICT (user_id, course_id) DO NOTHING
            """),
            {"user_id": user_id, "course_id": course_id},
        )
        row = session.execute(
            sa_text("""
                SELECT progress_data FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()

        progress_raw = row[0] if row and row[0] is not None else {}
        progress = progress_raw if isinstance(progress_raw, dict) else json.loads(progress_raw)
        completed_topics = dict(progress.get("completed_topics") or {})

        topic_key = str(topic_id)
        if topic_key not in completed_topics:
            completed_topics[topic_key] = now_iso
        progress["completed_topics"] = completed_topics

        course_completed = _course_completed_from_topic_ids(topic_ids, completed_topics)
        if course_completed and not progress.get("course_completed_at"):
            progress["course_completed_at"] = now_iso

        session.execute(
            sa_text("""
                UPDATE learning_states
                SET progress_data = CAST(:progress AS jsonb),
                    updated_at = now()
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
            """),
            {
                "user_id": user_id,
                "course_id": course_id,
                "progress": json.dumps(progress, ensure_ascii=False),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    return {
        "topic_completed": True,
        "course_completed": course_completed,
        "completed_topic_ids": list(completed_topics.keys()),
    }


def get_course_completion(user_id: str, course_id: str, course_data: dict) -> dict:
    """コース完了状態を読み取り専用で返す（保存値ではなく毎回導出、record_topic_check_pass 不使用時にも安全）。"""
    topic_ids = _course_topic_ids(course_data)

    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT progress_data FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()
    finally:
        session.close()

    progress_raw = row[0] if row and row[0] is not None else {}
    progress = progress_raw if isinstance(progress_raw, dict) else json.loads(progress_raw)
    completed_topics = dict(progress.get("completed_topics") or {})

    return {
        "course_completed": _course_completed_from_topic_ids(topic_ids, completed_topics),
        "completed_topic_ids": list(completed_topics.keys()),
    }


def list_learner_touched_topic_ids(user_id: str, course_id: str) -> list[str]:
    """本人がそのコースで会話した（往復が残っている）トピックの id を返す（第 23 周）。

    コース目次の状態表示（``in_progress`` = 学習中）にだけ使う。接触は理解の根拠に
    ならないので、完了（``completed``）の判定には使わない（是正 F4 / UC5 — 提示内容は
    変えず、本人の操作を状態表示に反映するだけ）。``_`` で始まる疑似トピック
    （``_discussion`` 等）は除く。読み取り専用。
    """
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT topic_id FROM learning_chat_history
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                  AND jsonb_typeof(history) = 'array'
                  AND jsonb_array_length(history) > 0
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchall()
    finally:
        session.close()
    return sorted(
        {str(r[0]) for r in rows if r and r[0] and not str(r[0]).startswith("_")}
    )


def _fetch_course_data_row(course_id: str) -> dict | None:
    """course_id だけから data 本体を取得する内部ヘルパ。"""
    session = _pg_session()
    try:
        record = session.execute(
            sa_text("SELECT data FROM learning_courses WHERE id = :course_id LIMIT 1"),
            {"course_id": course_id},
        ).fetchone()
    finally:
        session.close()
    if not record or not record[0]:
        return None
    return record[0] if isinstance(record[0], dict) else json.loads(record[0])


def get_editable_course_data(user_id: str, course_id: str) -> dict | None:
    """編集権限（オーナー or editor グループ）でコースデータを取得する。"""
    # user_can_edit_course は下で定義されているので関数内で参照される
    if not user_can_edit_course(user_id, course_id):
        return None
    return _fetch_course_data_row(course_id)


def get_viewable_course_data(user_id: str, course_id: str) -> dict | None:
    """閲覧権限（オーナー / editor / viewer グループ）でコースデータを取得する。

    V層（migration 037）: 純 viewer（オーナー/editor でない共有先）は、発行済みなら
    有効な版（ピン or active）のスナップショットを見る。所有者・editor は HEAD（working copy）。
    版が無い（未発行）コースは live にフォールバックする（既存挙動）。
    """
    if not user_can_view_course(user_id, course_id):
        return None
    return _apply_course_version_view(course_id, user_id, _fetch_course_data_row(course_id))


def _resolve_versioned_course_data(course_id: str, viewer_id: str) -> dict | None:
    """V層の版解決（best-effort）。版が無い / エラー時は None で live にフォールバック。"""
    try:
        from core.versioning import resolver as _vresolver

        return _vresolver.resolve_course_data(course_id, viewer_id)
    except Exception:  # noqa: BLE001 — 版解決の失敗は live 読み取りを止めない
        logger.debug("course version resolution skipped for %s", course_id, exc_info=True)
        return None


def _apply_course_version_view(course_id: str, viewer_id: str, live_data: dict | None) -> dict | None:
    """コース読み取りの版解決を一元化する（V層, migration 037）。

    - 所有者・editor は HEAD（live working copy）を読む（版にピンしない）。
    - それ以外（純 viewer・受講学習者）は有効な版（ピン or active）のスナップショットを見る。
    - 版が未発行 / 解決失敗のときは live にフォールバックする（後方互換・学習を止めない）。

    大多数の未発行コースでは owner/editor 判定のコストを避けるため、まず版解決を試み、
    発行版がある場合にのみ owner/editor 判定を行う。学習者向けの全読み取り経路
    （get_course_data / get_viewable_course_data / get_accessible_course_data）は
    必ずこの関数を通し、同一学習者が経路ごとに違う版を見る不整合を防ぐ。
    """
    if live_data is None:
        return None
    resolved = _resolve_versioned_course_data(course_id, viewer_id)
    if resolved is None:
        return live_data  # 未発行 or 解決失敗 → HEAD（既存挙動）
    # 発行版がある。所有者・editor は常に HEAD を読む。
    if user_can_edit_course(viewer_id, course_id):
        return live_data
    return resolved


def get_accessible_course_data(user_id: str, course_id: str) -> dict | None:
    """アクセス可能な LearningCourse データを返す（入場判定の正本は :func:`resolve_course_entry`）。

    - オーナー本人: 常に可（HEAD）
    - 受講の行がある学習者: 可（**非公開化の後も読み続けられる** — IK-0945）
    - いま受講を受け付けている（公開テンプレート / 所属グループ / object_group_permissions）: 可
    """
    entry = resolve_course_entry(user_id, course_id)
    if not entry.readable:
        return None
    # オーナーは HEAD（working copy）。非オーナーの受講者・共有先は発行版に追従する。
    # editor（グループ）は _apply_course_version_view 内で HEAD 扱いとなる。
    if entry.is_owner:
        return entry.data
    return _apply_course_version_view(course_id, user_id, entry.data)


def course_deletion_notice(course_id: str) -> dict | None:
    """コース自体、またはその元教材が削除予約中なら学習者バナー用の通知 dict を返す（無ければ None）。

    V層（migration 037）: 削除は 2 経路でこのコースを消しうる。
    1. コース自身の削除予約（shared_version_state('course', course_id)）。
    2. 教材の削除予約: 教材 purge（`deletion._purge_document`）は「その教材を source に含む
       所有者のコース」を巻き添え削除する。よってコースの sources[].material_id が指す document が
       pending_deletion で、かつその document の所有者がコース所有者と一致する場合、このコースも
       猶予期限後に消える → 学習者に警告する。

    best-effort。取得失敗時は None（呼び出し側は active 扱いでバナーを出さない）。
    """
    try:
        from core.versioning import releases as _vreleases
    except Exception:  # noqa: BLE001
        return None

    def _pending(state: dict | None) -> dict | None:
        if state and state.get("lifecycle") == "pending_deletion":
            return {
                "lifecycle": "pending_deletion",
                "delete_purge_after": state.get("delete_purge_after"),
                "delete_reason": state.get("delete_reason", "") or "",
            }
        return None

    # 1) コース自体の削除予約
    try:
        own = _pending(_vreleases.get_state("course", course_id))
    except Exception:  # noqa: BLE001 — fail-open（学習を止めない）
        return None
    if own:
        return own

    # 2) 元教材の削除予約（所有者のコースは教材 purge で巻き添え削除される）
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("SELECT data, user_id::text FROM learning_courses WHERE id = :cid LIMIT 1"),
            {"cid": course_id},
        ).fetchone()
    finally:
        session.close()
    if not row or not row[0]:
        return None
    data = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    owner_id = row[1]
    sources = course_sources(data)

    candidates: list[tuple[str, dict]] = []
    seen_docs: set[str] = set()
    for src in sources:
        if not isinstance(src, dict):
            continue
        material_id = src.get("material_id")
        if not material_id:
            continue
        doc = _resolve_document(material_id)
        if not doc or doc["id"] in seen_docs:
            continue
        seen_docs.add(doc["id"])
        # 巻き添え削除の対象は「所有者のコース」のみ。所有者不一致なら消えない。
        if owner_id and doc.get("uploaded_by") and doc["uploaded_by"] != owner_id:
            continue
        try:
            notice = _pending(_vreleases.get_state("document", doc["id"]))
        except Exception:  # noqa: BLE001
            continue
        if notice:
            if not notice.get("delete_reason"):
                notice["delete_reason"] = "この教材が削除予定のため"
            candidates.append((notice.get("delete_purge_after") or "9999", notice))
    if not candidates:
        return None
    candidates.sort(key=lambda c: c[0])  # 期限が最も早いものを返す
    return candidates[0][1]


def save_course_data(
    user_id: str,
    course_id: str,
    data: dict,
    is_template: bool = False,
    *,
    visibility: str = "private",
    group_id: str | None = None,
    description: str = "",
    preserve_sharing_fields: bool = False,
) -> None:
    """LearningCourse データを PostgreSQL に UPSERT する。

    レビュー確定の修正2（D-5）: 既定の UPSERT は ``ON CONFLICT`` で
    ``visibility`` / ``group_id`` / ``description`` を無条件に上書きするため、
    これらを引数で指定しない部分更新（``PUT /api/learning/courses/{id}`` の
    course_focus / llm_models 保存など）が公開コースを ``visibility='private'`` に
    落とし、受講者全員がコースを開けなくなっていた（``is_published`` は残るため
    教員画面では公開済みのまま見える）。group 共有は ``group_id`` の NULL 化で失効し、
    ``description`` も消えていた。

    ``preserve_sharing_fields=True`` を渡すと、既存行がある場合に
    ``visibility`` / ``group_id`` / ``description`` を SET 句から外して**温存**する
    （既存行の読み取りを挟まないので TOCTOU も起きない）。新規行の INSERT 時のみ
    引数の値が使われる。既定 ``False`` は従来挙動（明示的に共有設定を指定する
    ``create_course`` 等）のまま。``is_template`` / ``is_published`` は従来どおり
    ``ON CONFLICT`` の SET 句に含めない（更新で変えない）。
    """
    conflict_assignments = [
        "data = CAST(EXCLUDED.data AS jsonb)",
        "title = EXCLUDED.title",
    ]
    if not preserve_sharing_fields:
        conflict_assignments += [
            "visibility = EXCLUDED.visibility",
            "group_id = EXCLUDED.group_id",
            "description = EXCLUDED.description",
        ]
    conflict_assignments.append("updated_at = now()")
    conflict_set_sql = ",\n                    ".join(conflict_assignments)

    session = _pg_session()
    try:
        session.execute(
            sa_text(f"""
                INSERT INTO learning_courses
                    (id, user_id, title, data, is_template, is_published, owner_id,
                     visibility, group_id, description)
                VALUES (
                    :course_id,
                    CAST(:user_id AS uuid),
                    :title,
                    CAST(:data AS jsonb),
                    :is_template,
                    false,
                    CAST(:user_id AS uuid),
                    :visibility,
                    CAST(:group_id AS uuid),
                    :description
                )
                ON CONFLICT (id) DO UPDATE
                SET {conflict_set_sql}
            """),
            {
                "course_id": course_id,
                "user_id": user_id,
                "title": data.get("title", course_id),
                "data": json.dumps(data, ensure_ascii=False),
                "is_template": is_template,
                "visibility": visibility,
                "group_id": group_id,
                "description": description,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_user_group_ids(user_id: str) -> list[str]:
    """ユーザーが参加しているグループIDのリストを返す。"""
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT group_id FROM group_members
                WHERE user_id = CAST(:uid AS uuid)
            """),
            {"uid": user_id},
        ).fetchall()
        return [str(r[0]) for r in rows]
    finally:
        session.close()


def get_course_group_permissions(course_id: str) -> list[dict]:
    """コースに紐づくグループ権限マッピング一覧を返す（グループ名付き）。

    object_group_permissions（migration 044、統合前は専用テーブル=migration 010）を
    object_type='course' で絞り込む。
    """
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT cgp.object_id AS course_id,
                       cgp.group_id,
                       COALESCE(g.name, '') AS group_name,
                       cgp.permission,
                       cgp.created_at,
                       cgp.updated_at
                FROM object_group_permissions cgp
                LEFT JOIN groups g ON g.id = cgp.group_id
                WHERE cgp.object_type = 'course' AND cgp.object_id = :course_id
                ORDER BY cgp.permission, g.name
            """),
            {"course_id": course_id},
        ).fetchall()
    finally:
        session.close()
    return [
        {
            "course_id": r[0],
            "group_id": str(r[1]),
            "group_name": r[2] or "",
            "permission": r[3],
            "created_at": r[4].isoformat() if r[4] else "",
            "updated_at": r[5].isoformat() if r[5] else "",
        }
        for r in rows
    ]


def user_owns_course(user_id: str, course_id: str) -> bool:
    """ユーザーがコースの所有者（オーナー）かを判定する。

    共有設定の変更など、オーナー限定の操作の認可に使う。
    """
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT 1 FROM learning_courses
                WHERE id = :course_id AND user_id = CAST(:uid AS uuid)
                LIMIT 1
            """),
            {"course_id": course_id, "uid": user_id},
        ).fetchone()
        return row is not None
    finally:
        session.close()


def user_can_edit_course(user_id: str, course_id: str) -> bool:
    """ユーザーがコースを編集できるかを判定する。

    - 所有者（learning_courses.user_id）
    - editor 権限のあるグループメンバー
    のいずれかに該当する場合に True。
    """
    if user_owns_course(user_id, course_id):
        return True
    session = _pg_session()
    try:
        editor_row = session.execute(
            sa_text("""
                SELECT 1
                FROM object_group_permissions cgp
                JOIN group_members gm ON gm.group_id = cgp.group_id
                WHERE cgp.object_type = 'course'
                  AND cgp.object_id = :course_id
                  AND cgp.permission = 'editor'
                  AND gm.user_id = CAST(:uid AS uuid)
                LIMIT 1
            """),
            {"course_id": course_id, "uid": user_id},
        ).fetchone()
        return editor_row is not None
    finally:
        session.close()


def user_can_view_course(user_id: str, course_id: str) -> bool:
    """ユーザーがコースを受講（閲覧）できるかを判定する。

    - 所有者
    - editor 権限のあるグループメンバー
    - viewer 権限のあるグループメンバー
    のいずれかに該当する場合に True。
    """
    if user_can_edit_course(user_id, course_id):
        return True
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT 1
                FROM object_group_permissions cgp
                JOIN group_members gm ON gm.group_id = cgp.group_id
                WHERE cgp.object_type = 'course'
                  AND cgp.object_id = :course_id
                  AND cgp.permission = 'viewer'
                  AND gm.user_id = CAST(:uid AS uuid)
                LIMIT 1
            """),
            {"course_id": course_id, "uid": user_id},
        ).fetchone()
        return row is not None
    finally:
        session.close()


def user_can_access_group(user_id: str, group_id: str | None) -> bool:
    """ユーザーが指定のグループに属しているかを判定する。

    group_id が None/空の場合は False を返す。
    """
    if not group_id:
        return False
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT 1 FROM group_members
                WHERE user_id = CAST(:uid AS uuid) AND group_id = CAST(:gid AS uuid)
                LIMIT 1
            """),
            {"uid": user_id, "gid": group_id},
        ).fetchone()
        return row is not None
    finally:
        session.close()


# ---------------------------------------------------------------------------
# ドキュメント（教材・パイプライン成果）× グループ 共有（migration 035）
# ---------------------------------------------------------------------------
# パイプライン成果（theory_components / theory_claims / theory_component_graphs /
# document_analysis_runs）はすべて document_id 由来なので、権限はドキュメント単位に
# 集約し、成果はそれを継承する（object_group_permissions の object_type='document'）。


def _resolve_document(document_ref: str) -> dict | None:
    """document_ref（documents.id UUID か source_path=material_id）から doc メタを解決する。

    2つの ID 体系を突き合わせる**単数の正本**（複数は ``core.document_refs.resolve_document_refs``。
    IK-0550 — ガードレール ``test_document_refs.py``）。同じ ref が一方の id と
    別の行の source_path に当たるときは id 一致を採る。
    """
    if not document_ref:
        return None
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT id::text, source_path,
                       uploaded_by::text,
                       COALESCE(visibility, 'private'),
                       group_id::text
                FROM documents
                WHERE id::text = :ref OR source_path = :ref
                ORDER BY (id::text = :ref) DESC
                LIMIT 1
            """),
            {"ref": document_ref},
        ).fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "source_path": row[1] or "",
            "uploaded_by": row[2],
            "visibility": row[3] or "private",
            "group_id": row[4],
        }
    finally:
        session.close()


def _has_document_group_permission(user_id: str, document_uuid: str, permissions: tuple[str, ...]) -> bool:
    """ユーザーが object_group_permissions（object_type='document'）経由で当該権限を持つか。"""
    if not permissions:
        return False
    session = _pg_session()
    try:
        ph = ", ".join(f":p{i}" for i in range(len(permissions)))
        params = {"uid": user_id, "did": document_uuid}
        for i, p in enumerate(permissions):
            params[f"p{i}"] = p
        row = session.execute(
            sa_text(f"""
                SELECT 1
                FROM object_group_permissions dgp
                JOIN group_members gm ON gm.group_id = dgp.group_id
                WHERE dgp.object_type = 'document'
                  AND dgp.object_id = CAST(:did AS uuid)::text
                  AND dgp.permission IN ({ph})
                  AND gm.user_id = CAST(:uid AS uuid)
                LIMIT 1
            """),
            params,
        ).fetchone()
        return row is not None
    finally:
        session.close()


def user_owns_document(user_id: str, document_ref: str) -> bool:
    """ユーザーがドキュメント（教材）の所有者（uploaded_by）か。共有設定の変更に使う。"""
    doc = _resolve_document(document_ref)
    return bool(doc and doc.get("uploaded_by") and doc["uploaded_by"] == user_id)


def user_can_view_document(user_id: str, document_ref: str) -> bool:
    """ユーザーがドキュメントの解析成果を閲覧できるか。

    - 所有者
    - visibility='public'
    - visibility='group' の単一グループ共有（既存）に所属
    - object_group_permissions（migration 044、統合前は専用テーブル=migration 035）の
      viewer/editor グループに所属
    のいずれか。コース経由の閲覧可否（既存の object_group_permissions object_type='course'）は
    呼び出し側（theory_components._ensure_document_viewable）が別途フォールバックする。
    """
    doc = _resolve_document(document_ref)
    if not doc:
        return False
    if doc.get("uploaded_by") and doc["uploaded_by"] == user_id:
        return True
    if doc.get("visibility") == "public":
        return True
    if doc.get("visibility") == "group" and doc.get("group_id") and user_can_access_group(user_id, doc["group_id"]):
        return True
    return _has_document_group_permission(user_id, doc["id"], ("viewer", "editor"))


def user_can_edit_document(user_id: str, document_ref: str) -> bool:
    """ユーザーがドキュメントの解析成果を編集（再解析・説明追加等）できるか。

    - 所有者
    - object_group_permissions（object_type='document'）の editor グループに所属
    のいずれか。
    """
    doc = _resolve_document(document_ref)
    if not doc:
        return False
    if doc.get("uploaded_by") and doc["uploaded_by"] == user_id:
        return True
    return _has_document_group_permission(user_id, doc["id"], ("editor",))


@dataclass(frozen=True)
class DocumentAccess:
    """ドキュメント（教材解析成果）に対するアクセス判定のスナップショット（Tier2 提案10）。

    `_resolve_document` の呼び出しを1回に集約し、view / edit / owner をまとめて返す。
    判定条件そのものは `user_can_view_document` / `user_can_edit_document` /
    `user_owns_document` と完全に同一にする（リファクタリングであって仕様変更ではない）。
    コース経由（object_group_permissions object_type='course'）のフォールバックはここには
    含めない（ドキュメント単体に閉じた判定のみ。コースフォールバックは呼び出し側 —
    theory_components.py の `_find_viewable_course_for_chunk` 等 — が現行どおり担当する）。
    """

    document_id: str | None
    source_path: str = ""
    uploaded_by: str | None = None
    is_owner: bool = False
    can_view: bool = False
    can_edit: bool = False

    @property
    def found(self) -> bool:
        return self.document_id is not None


def _document_group_permissions_for_user(user_id: str, document_uuid: str) -> set[str]:
    """object_group_permissions（object_type='document'）からユーザーの権限集合を
    1クエリで返す。

    旧実装は viewer/editor 判定用と editor 判定用でそれぞれ別クエリ
    （`_has_document_group_permission(..., ("viewer","editor"))` と
    `_has_document_group_permission(..., ("editor",))`）を発行していたが、
    両方必要な場面（`resolve_document_access`）では1回にまとめる。
    """
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT DISTINCT dgp.permission
                FROM object_group_permissions dgp
                JOIN group_members gm ON gm.group_id = dgp.group_id
                WHERE dgp.object_type = 'document'
                  AND dgp.object_id = CAST(:did AS uuid)::text
                  AND gm.user_id = CAST(:uid AS uuid)
            """),
            {"did": document_uuid, "uid": user_id},
        ).fetchall()
        return {r[0] for r in rows}
    finally:
        session.close()


def resolve_document_access(user_id: str, document_ref: str) -> DocumentAccess:
    """document_ref（documents.id UUID か source_path=material_id）を1回だけ解決し、
    view / edit / owner をまとめて返す（Tier2 提案10: theory_components.py の
    chunk ごとの再解決による N+1 を解消するための集約判定）。

    判定条件は既存の `user_can_view_document` / `user_can_edit_document` /
    `user_owns_document` と完全に同一（所有者 / public / group 単一共有 /
    object_group_permissions）。`_resolve_document` の呼び出しと
    object_group_permissions の行取得をそれぞれ1回にまとめることで、
    view と edit の両方が必要な呼び出し元（例: 同一リクエスト内で複数回
    判定するケース）でのクエリ往復を減らす。
    """
    doc = _resolve_document(document_ref)
    if not doc:
        return DocumentAccess(document_id=None)

    is_owner = bool(doc.get("uploaded_by") and doc["uploaded_by"] == user_id)
    can_view = is_owner
    can_edit = is_owner

    if not can_view and doc.get("visibility") == "public":
        can_view = True
    if not can_view and doc.get("visibility") == "group" and doc.get("group_id"):
        if user_can_access_group(user_id, doc["group_id"]):
            can_view = True

    if not can_view or not can_edit:
        perms = _document_group_permissions_for_user(user_id, doc["id"])
        if not can_view and perms:  # viewer/editor いずれでも閲覧可
            can_view = True
        if not can_edit and "editor" in perms:
            can_edit = True

    return DocumentAccess(
        document_id=doc["id"],
        source_path=doc.get("source_path", ""),
        uploaded_by=doc.get("uploaded_by"),
        is_owner=is_owner,
        can_view=can_view,
        can_edit=can_edit,
    )


def get_document_group_permissions(document_ref: str) -> list[dict]:
    """ドキュメントに紐づくグループ権限マッピング一覧を返す（グループ名付き）。

    object_group_permissions（migration 044、統合前は専用テーブル=migration 035）を
    object_type='document' で絞り込む。
    """
    doc = _resolve_document(document_ref)
    if not doc:
        return []
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT dgp.object_id AS document_id,
                       dgp.group_id,
                       COALESCE(g.name, '') AS group_name,
                       dgp.permission,
                       dgp.created_at,
                       dgp.updated_at
                FROM object_group_permissions dgp
                LEFT JOIN groups g ON g.id = dgp.group_id
                WHERE dgp.object_type = 'document'
                  AND dgp.object_id = CAST(:did AS uuid)::text
                ORDER BY dgp.permission, g.name
            """),
            {"did": doc["id"]},
        ).fetchall()
    finally:
        session.close()
    return [
        {
            "document_id": r[0],
            "group_id": str(r[1]),
            "group_name": r[2] or "",
            "permission": r[3],
            "created_at": r[4].isoformat() if r[4] else "",
            "updated_at": r[5].isoformat() if r[5] else "",
        }
        for r in rows
    ]


def record_review_event(
    entity_type: str,
    entity_id: str,
    old_status: str,
    new_status: str,
    user_id: str | None,
    metadata: dict | None = None,
) -> None:
    """theory_review_events に監査行を1件追記する（best-effort）。

    C層/D層の `_record_review_event` と同じ表を使う共通ヘルパー。共有付与・解除など
    admin ルータからの監査記録に使う。

    セッション取得は関数内で ``core.postgres`` を都度 import する（モジュール冒頭で
    束縛した ``_pg_session`` を使わない）。各層のテストが
    ``monkeypatch.setattr(core.postgres, "get_session", fake)`` で DB をフェイクに
    差し替える前提（atlas.py 等の旧実装と同型）に合わせるため。
    """
    from core.postgres import get_session as _get_session

    session = _get_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO theory_review_events (entity_type, entity_id, old_status, new_status, changed_by, metadata)
                VALUES (:entity_type, :entity_id, :old_status, :new_status, CAST(:changed_by AS uuid), CAST(:metadata AS jsonb))
            """),
            {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "old_status": old_status or "",
                "new_status": new_status or "",
                "changed_by": user_id or None,
                "metadata": json.dumps(metadata or {}, ensure_ascii=False),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("Failed to record review event for %s %s", entity_type, entity_id, exc_info=True)
    finally:
        session.close()


def remove_teaching_figure_objects(minio_keys: list[str]) -> None:
    """教材図の MinIO オブジェクトを best-effort で削除する（教材図スタジオ §3.1）。

    失敗は WARN ログのみで DB 削除を止めない（孤児オブジェクトが残っても
    正本である DB 行の削除を無効化しない）。
    """
    for key in minio_keys or []:
        if not key:
            continue
        try:
            _get_storage().remove_object("figure-images", key)
        except Exception:  # noqa: BLE001 — best-effort
            logger.warning("Failed to remove teaching figure object %s", key, exc_info=True)


def delete_course_data(user_id: str, course_id: str) -> bool:
    """LearningCourse レコードを削除する。"""
    session = _pg_session()
    try:
        result = session.execute(
            sa_text("""
                DELETE FROM learning_courses
                WHERE id = :course_id AND user_id = CAST(:user_id AS uuid)
                RETURNING id
            """),
            {"course_id": course_id, "user_id": user_id},
        ).fetchone()
        figure_keys: list[str] = []
        if result is not None:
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
            # course_id への FK を持たないため明示削除する（教材図スタジオ §3.1。
            # 孤児掃除は削除3経路すべてに同乗させる）。
            figure_keys = list(
                _teaching_figures_store.delete_figures_for_course(session, course_id) or []
            )
        session.commit()
        # MinIO オブジェクト削除は commit 後に best-effort で行う（DB 削除が確定して
        # から消す — ロールバック時に画像だけ消える事故を防ぐ）。
        remove_teaching_figure_objects(figure_keys)
        return result is not None
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Embedding / RAG helpers
# ---------------------------------------------------------------------------


def embed_text(text: str) -> list[float]:
    """テキストを embedding ベクトルに変換する。"""
    vectors = generate_embeddings([text])
    return vectors[0]


def search_relevant_chunks(
    query: str,
    material_ids: list[str],
    top_k: int = 5,
) -> list[str]:
    """PostgreSQL pgvector から関連チャンクをベクトル検索する。"""
    if not material_ids:
        return []

    try:
        query_vector = embed_text(query)
    except Exception as exc:
        logger.warning("Embedding failed: %s", exc)
        return []

    try:
        session = _pg_session()
        try:
            placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
            params: dict = {"query_vector": str(query_vector), "limit": top_k}
            for i, mid in enumerate(material_ids):
                params[f"mid_{i}"] = mid

            dim = get_embedding_dim()
            rows = session.execute(
                sa_text(f"""
                    SELECT c.text
                    FROM chunks c
                    WHERE c.material_id IN ({placeholders})
                      AND c.embedding IS NOT NULL
                    ORDER BY c.embedding::halfvec({dim}) <=> CAST(:query_vector AS halfvec({dim}))
                    LIMIT :limit
                """),
                params,
            ).fetchall()
            return [row[0] for row in rows if row[0]]
        finally:
            session.close()
    except Exception as exc:
        logger.warning("pgvector search failed: %s", exc)
        return []


def search_relevant_chunks_with_scores(
    query: str,
    material_ids: list[str],
    top_k: int = 5,
) -> tuple[list[str], list[float]]:
    """PostgreSQL pgvector から関連チャンクをベクトル検索し、テキストとスコアの両方を返す。"""
    if not material_ids:
        return [], []

    try:
        query_vector = embed_text(query)
    except Exception as exc:
        logger.warning("Embedding failed: %s", exc)
        return [], []

    try:
        session = _pg_session()
        try:
            mid_placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
            params: dict = {"query_vector": str(query_vector), "limit": top_k}
            for i, mid in enumerate(material_ids):
                params[f"mid_{i}"] = mid

            where_clause = f"c.material_id IN ({mid_placeholders})"
            dim = get_embedding_dim()

            rows = session.execute(
                sa_text(f"""
                    SELECT c.text,
                           1 - (c.embedding::halfvec({dim}) <=> CAST(:query_vector AS halfvec({dim}))) AS score
                    FROM chunks c
                    WHERE ({where_clause})
                      AND c.embedding IS NOT NULL
                    ORDER BY c.embedding::halfvec({dim}) <=> CAST(:query_vector AS halfvec({dim}))
                    LIMIT :limit
                """),
                params,
            ).fetchall()

            texts = [row[0] for row in rows if row[0]]
            scores = [float(row[1]) for row in rows]
            return texts, scores
        finally:
            session.close()
    except Exception as exc:
        logger.warning("pgvector search failed: %s", exc)
        return [], []


def list_visible_document_ids(user_id: str) -> set[str]:
    """本人が閲覧可能な document.id（テキスト表現）の集合を返す（discuss モード設計書 §6.1 Phase 0）。

    `search_chunks_with_metadata` の全域ベクトル検索に可視性フィルタを掛けるためのヘルパー。
    以下の和集合を1つの SQL（CTE 込みで1文）で計算する — チャンク単位・document 単位の
    ループでの N+1 判定呼び出しは横断基盤の既存ルールで禁止されている:

      (a) documents.uploaded_by = 本人（所有者）
      (b) documents.visibility = 'public'
      (c) documents.visibility = 'group' かつ本人がその group_id に所属（group_members）
      (d) object_group_permissions（object_type='document', permission IN viewer/editor）の
          グループに所属
      (e) 本人がアクセス可能なコース（所有 / visibility='public' かつ is_published かつ
          is_template / visibility='group' でメンバー / learning_states 受講中）の
          `data->'sources'[].material_id` が指す document（= documents.source_path）

    (e) を含める理由: 学習チャットの RAG は受講コースの sources（教員の private 文書のことが
    多い）を検索できる必要があり、document 単体の可視性だけで絞ると既存の学習体験
    （content_grounding='course_material'）が壊れる。コースへのアクセス自体が sources の
    開示を意味する、という設計判断（`docs/features/discussion_mode_design.md` §6.1）。

    例外時は空集合を返す（fail-closed。呼び出し側は「何も見えない」として扱う）。
    """
    try:
        session = _pg_session()
        try:
            rows = session.execute(
                sa_text("""
                    WITH accessible_courses AS (
                        SELECT lc.id, lc.data
                        FROM learning_courses lc
                        WHERE lc.user_id = CAST(:uid AS uuid)
                           OR EXISTS (
                               SELECT 1 FROM learning_states ls
                               WHERE ls.course_id = lc.id AND ls.user_id = CAST(:uid AS uuid)
                           )
                           OR (
                               COALESCE(lc.visibility, 'private') = 'public'
                               AND COALESCE(lc.is_published, false)
                               AND COALESCE(lc.is_template, false)
                           )
                           OR (
                               COALESCE(lc.visibility, 'private') = 'group'
                               AND lc.group_id IS NOT NULL
                               AND EXISTS (
                                   SELECT 1 FROM group_members gm
                                   WHERE gm.group_id = lc.group_id AND gm.user_id = CAST(:uid AS uuid)
                               )
                           )
                    ),
                    course_material_ids AS (
                        SELECT DISTINCT (src ->> 'material_id') AS material_id
                        FROM accessible_courses,
                             LATERAL jsonb_array_elements(
                                 CASE WHEN jsonb_typeof(accessible_courses.data -> 'sources') = 'array'
                                      THEN accessible_courses.data -> 'sources'
                                      ELSE '[]'::jsonb
                                 END
                             ) AS src
                        WHERE COALESCE(src ->> 'material_id', '') <> ''
                    )
                    SELECT d.id::text
                    FROM documents d
                    WHERE d.uploaded_by = CAST(:uid AS uuid)
                       OR d.visibility = 'public'
                       OR (
                           d.visibility = 'group' AND d.group_id IS NOT NULL AND EXISTS (
                               SELECT 1 FROM group_members gm2
                               WHERE gm2.group_id = d.group_id AND gm2.user_id = CAST(:uid AS uuid)
                           )
                       )
                       OR EXISTS (
                           SELECT 1 FROM object_group_permissions ogp
                           JOIN group_members gm3 ON gm3.group_id = ogp.group_id
                           WHERE ogp.object_type = 'document'
                             AND ogp.object_id = d.id::text
                             AND ogp.permission IN ('viewer', 'editor')
                             AND gm3.user_id = CAST(:uid AS uuid)
                       )
                       OR d.source_path IN (SELECT material_id FROM course_material_ids)
                       -- sources[].material_id に documents.id（UUID）を入れたコースもある
                       -- （list_course_source_document_ids と同じ両形の意味論・IK-0550）。
                       OR d.id::text IN (SELECT material_id FROM course_material_ids)
                """),
                {"uid": user_id},
            ).fetchall()
            return {str(row[0]) for row in rows if row[0]}
        finally:
            session.close()
    except Exception as exc:
        logger.warning("list_visible_document_ids failed (fail-closed, empty set): %s", exc)
        return set()


#: 研究の面の可視集合（論文単位で開ける論文）。``list_visible_document_ids`` の (a)〜(d) と同じ条件で、
#: (e) コース経由（公開テンプレート・受講・コースの共有のソース）を含めない。
_RESEARCH_VISIBLE_DOCUMENTS_SQL = """
    SELECT d.id::text
    FROM documents d
    WHERE d.uploaded_by = CAST(:uid AS uuid)
       OR d.visibility = 'public'
       OR (
           d.visibility = 'group' AND d.group_id IS NOT NULL AND EXISTS (
               SELECT 1 FROM group_members gm2
               WHERE gm2.group_id = d.group_id AND gm2.user_id = CAST(:uid AS uuid)
           )
       )
       OR EXISTS (
           SELECT 1 FROM object_group_permissions ogp
           JOIN group_members gm3 ON gm3.group_id = ogp.group_id
           WHERE ogp.object_type = 'document'
             AND ogp.object_id = d.id::text
             AND ogp.permission IN ('viewer', 'editor')
             AND gm3.user_id = CAST(:uid AS uuid)
       )
"""


def list_research_visible_document_ids(user_id: str) -> set[str]:
    """研究の面（知識の空間・攻略の型など、論文を横に並べる教員・研究者の面）で読める document.id の集合。

    論文単位で開ける論文だけ = ``list_visible_document_ids`` の直接の可視 (a)〜(d)（所有・public・
    グループ・object_group_permissions(document)）。**コース経由の開示 (e) を含めない** — コース経由は
    学習者の RAG のための判断（discuss §6.1）で、研究の面の行き先（グラフレビュー等の
    ``_ensure_document_viewable``）が開けない論文を空間に出さないため（知識の空間 第 1 周 B1）。
    ``list_visible_document_ids`` 自体は変えない。例外時は空集合（fail-closed）。
    """
    try:
        session = _pg_session()
        try:
            rows = session.execute(sa_text(_RESEARCH_VISIBLE_DOCUMENTS_SQL), {"uid": user_id}).fetchall()
            return {str(row[0]) for row in rows if row[0]}
        finally:
            session.close()
    except Exception as exc:
        logger.warning("list_research_visible_document_ids failed (fail-closed, empty set): %s", exc)
        return set()


def topic_source_document_ids(topic: dict | None) -> set[str]:
    """トピックが束ねる論文（document.id のテキスト表現）の集合（IK-0472・読み取り専用）。

    ``topic.document_id`` / ``topic.units[].document_id`` / ``topic.evidence_links[].document_id``
    の明示値と、``topic.material_chunk_ids`` のチャンクが属する document の和集合。
    取れなければ空集合（呼び出し側は並べ替えをしない — fail-soft）。
    """
    if not isinstance(topic, dict):
        return set()
    ids: set[str] = set()
    explicit = [topic.get("document_id")]
    for key in ("units", "evidence_links"):
        for item in topic.get(key) or []:
            if isinstance(item, dict):
                explicit.append(item.get("document_id"))
    ids.update(str(v).strip() for v in explicit if v and str(v).strip())
    chunk_ids = [str(c).strip() for c in (topic.get("material_chunk_ids") or []) if str(c or "").strip()]
    if chunk_ids:
        try:
            session = _pg_session()
            try:
                rows = session.execute(
                    sa_text("""
                        SELECT DISTINCT document_id::text FROM chunks
                        WHERE id::text = ANY(:ids) AND document_id IS NOT NULL
                    """),
                    {"ids": chunk_ids[:200]},
                ).fetchall()
            finally:
                session.close()
            ids.update(str(r[0]) for r in rows if r and r[0])
        except Exception:  # noqa: BLE001 — 並べ替えは補助。読めなければ並べ替えない。
            logger.debug("topic_source_document_ids failed", exc_info=True)
    return ids


def topic_equation_reconstruction_index(topic: dict | None, course_data: dict | None = None):
    """トピックの論文の生きた式の記録の索引（第 25 周 第 6 波・IK-0895。正本は
    ``core.equation_reconstruction``）。論文はトピックが束ねる論文（無ければコースの論文）。"""
    from core.equation_reconstruction import load_equation_reconstruction_index

    try:
        ids = topic_source_document_ids(topic)
        if not ids and course_data:
            ids = list_course_source_document_ids(course_data)
        return load_equation_reconstruction_index(ids)
    except Exception:  # noqa: BLE001 — 索引が無ければ写し自身の判定に戻る
        logger.debug("topic equation reconstruction index failed", exc_info=True)
        return None


def overlay_topic_equation_reconstruction(topic: dict | None, course_data: dict | None = None):
    """トピックの式の写しに、生きた式の記録から引いた復元の状態を載せた複製を返す（IK-0895）。

    本文・講義・付録（教材本文の式）・チャットの「表示中の教材」はこの複製を読む（保存データは
    書き換えない）。正本は ``learner_context_common.overlay_equation_reconstruction``。
    """
    from core.learner_context_common import overlay_equation_reconstruction

    if not isinstance(topic, dict):
        return topic
    index = topic_equation_reconstruction_index(topic, course_data)
    try:
        return overlay_equation_reconstruction(topic, index)
    except Exception:  # noqa: BLE001
        logger.debug("topic equation reconstruction overlay failed", exc_info=True)
        return topic


def list_course_source_document_ids(course_data: dict | None) -> set[str]:
    """コースの ``sources[]`` が指す document.id（テキスト表現）の集合を返す
    （discuss モード設計書 §6.2 Phase 1: discuss_scope='course_sources' の既定検索範囲の正本）。

    以下の和集合:
      (a) ``core.course_data.course_source_material_ids(course_data)``（``documents.source_path``）
          を1 SQL で ``documents.id`` に解決したもの
      (b) ``course_sources(course_data)`` の各要素が明示 ``document_id`` を持っていれば
          そのまま採用したもの（``routes/lecture.py::_course_document_ids`` と同じ意味論）

    ``routes/lecture.py`` の ``_resolve_course_document_ids`` / ``_course_document_ids`` は
    重複実装を残さないため本関数へ委譲する薄いラッパーに揃える（Tier 3-20 の横断基盤ルール）。

    course_data が dict でない、または例外発生時は空集合（fail-closed）。discuss モードの
    「該当チャンクが無ければ他スコープへ無断で広げない」（DM1）と対になる — ここで検索範囲を
    勝手に膨らませない。
    """
    if not isinstance(course_data, dict):
        return set()

    explicit_ids = {
        str(s["document_id"]) for s in course_sources(course_data) if s.get("document_id")
    }
    material_ids = course_source_material_ids(course_data)
    if not material_ids:
        return explicit_ids

    try:
        session = _pg_session()
        try:
            # ``sources[].material_id`` に documents.id（UUID）が入っているコースもある
            # （教材一覧の document_id で選んだ等）。両形を同じ document に着地させる（IK-0550）。
            resolved = _document_refs.resolve_document_refs(session, material_ids)
            resolved_ids = {entry["document_id"] for entry in resolved.values() if entry.get("document_id")}
        finally:
            session.close()
    except Exception as exc:
        logger.warning(
            "list_course_source_document_ids failed to resolve material_ids (fail-closed, "
            "returning explicit document_id only): %s", exc,
        )
        return explicit_ids

    return explicit_ids | resolved_ids


def resolve_course_source_titles(course_data: dict | None) -> dict[str, str]:
    """コースの ``sources[].material_id`` → 論文の題名（``documents.title``）の対応を返す。

    出典タブの「登録済み教材」は ``sources[].title`` をそのまま出すため、コース作成時に
    material_id（``arXiv-2407.01221v2`` のようなファイル名相当）が入っていると、学習者に
    ファイル名が論文名として表示される。解析済みの題名は ``documents.title`` にあるので、
    配信時にだけ差し替えられるよう対応表を返す（保存データは書き換えない）。

    題名が空の document は対応表に載せない（呼び出し側が保存値のままにできるよう、
    「解決できなかった」と「空題名」を区別しない — どちらも差し替えないのが正しい）。
    DB 不達・例外時は空 dict（fail-soft。教材一覧そのものは出し続ける）。
    """
    if not isinstance(course_data, dict):
        return {}
    material_ids = course_source_material_ids(course_data)
    if not material_ids:
        return {}
    try:
        session = _pg_session()
        try:
            resolved = _document_refs.resolve_document_refs(session, material_ids)
            doc_ids = sorted({e["document_id"] for e in resolved.values() if e.get("document_id")})
            rows = session.execute(
                sa_text("SELECT id::text, title FROM documents WHERE id::text = ANY(:ids)"),
                {"ids": doc_ids},
            ).fetchall() if doc_ids else []
            # IK-0664（第 25 周 第 7 波）: arXiv 番号のままの題名は、arXiv メタデータの写し
            # （外部事実のキャッシュの読みだけ）から読める題名を引く（無ければ番号のまま）。
            paper_titles = _document_refs.resolve_paper_titles(session, doc_ids)
        finally:
            session.close()
    except Exception as exc:  # noqa: BLE001 — fail-soft
        logger.warning("resolve_course_source_titles failed: %s", exc)
        return {}
    title_by_doc = {
        str(row[0]): str(row[1]).strip() for row in rows if row[0] and str(row[1] or "").strip()
    }
    for doc_id, readable in (paper_titles or {}).items():
        if doc_id in title_by_doc and _document_refs.title_is_readable(readable):
            title_by_doc[doc_id] = readable
    # キーは保存された ``material_id`` のまま（source_path でも documents.id でも。IK-0550）。
    return {
        ref: title_by_doc[entry["document_id"]]
        for ref, entry in resolved.items()
        if entry.get("document_id") in title_by_doc
    }


def course_source_document_id_map(course_data: dict | None) -> dict[str, str]:
    """コースの ``sources[].material_id`` → ``documents.id``（両形を受ける。fail-soft で空）。"""
    if not isinstance(course_data, dict):
        return {}
    material_ids = course_source_material_ids(course_data)
    if not material_ids:
        return {}
    try:
        session = _pg_session()
        try:
            resolved = _document_refs.resolve_document_refs(session, material_ids)
        finally:
            session.close()
    except Exception as exc:  # noqa: BLE001 — fail-soft
        logger.warning("course_source_document_id_map failed: %s", exc)
        return {}
    return {ref: entry["document_id"] for ref, entry in resolved.items() if entry.get("document_id")}


def with_course_source_document_ids(data: dict) -> dict:
    """``sources[]`` に ``document_id``（documents.id）を足したコピーを返す（IK-0550）。

    クライアントへ document を渡すキーは常に ``document_id``（UUID）。``material_id`` は
    アップロード時の ID（documents.source_path）としてそのまま残す。既に ``document_id`` を
    持つ source は触らない。解決できなければ何も足さない（保存データは変えない）。
    """
    if not isinstance(data, dict) or not data.get("sources"):
        return data
    mapping = course_source_document_id_map(data)
    if not mapping:
        return data
    sources: list = []
    changed = False
    for src in data.get("sources") or []:
        if isinstance(src, dict) and not src.get("document_id"):
            doc_id = mapping.get(str(src.get("material_id") or "").strip())
            if doc_id:
                src = {**src, "document_id": doc_id}
                changed = True
        sources.append(src)
    if not changed:
        return data
    return {**data, "sources": sources}


_FORMULA_PLACEHOLDER_RE = re.compile(r"\[\[FORMULA_\d+\]\]")
_LOCATION_SECTION_CHARS = 30
_LOCATION_HEAD_CHARS = 40
# 小文字・句読点で始まる短い ASCII 断片（前のチャンクから続く語の後半）+ 直後の空白
_LEADING_WORD_FRAGMENT_RE = re.compile(r"^[a-z0-9,;:'\)\]\.-]{1,12}\s+")


#: 段落頭の走り込み見出し（REVTeX の「Four-phase training.—」）。語 1〜8 個 + ピリオド + ダッシュで本文に
#: 続く形だけ（決定論・文の途中は見ない）。出典の行（routes/learning.py の _source_section_note）と出典の
#: 一覧の手がかり（chunk_location_hint）の共通正本（第 25 周 第 11 波・IK-1144 の再発）。
RUN_IN_HEADING_RE = re.compile(
    r"^([A-Z][A-Za-z0-9\-]*(?:[ \t][A-Za-z0-9\-()]+){0,7})\.[—―]"
)


def run_in_heading(text: object) -> str:
    """抜粋の頭の走り込み見出し（無ければ ``""``）。"""
    match = RUN_IN_HEADING_RE.match(strip_control_sequences(str(text or "")).lstrip())
    return match.group(1).strip() if match else ""


def chunk_location_hint(*, section_title: object, text: object) -> str:
    """出典チャンクの「論文の中のどこか」を表す短い手がかり（IK-0381）。

    同じ論文から複数の出典が引かれると、文書の題名だけでは区別できない。chunk 行が
    既に持つ情報だけで作る（追加クエリなし）: 節の見出し（``source_metadata.section_title``。
    あれば）と、その区画の冒頭の文。数値（類似度・順位・区画番号）は入れない。
    PDF 由来の文字列なので表示前に制御文字を除く（信頼境界 TB）。切り詰めは
    ``core.text_excerpt.excerpt`` の1実装を使う。
    """
    from core.course_content_builder import section_title_rejection_reason
    from core.text_excerpt import excerpt

    # 見出しの妥当性は IK-0370 と同じ判定（GROBID 由来の「K」「DE」のような断片を節名にしない）
    raw_section = strip_control_sequences(str(section_title or ""))
    if section_title_rejection_reason(raw_section) is not None:
        raw_section = ""
    if not raw_section.strip():
        # IK-1144 の再発（第 25 周 第 11 波）: 節の無いチャンクは走り込み見出しを節として添える
        # （本文の出典行 _source_section_note と一覧の手がかりを揃える）。
        raw_section = run_in_heading(text)
    section = excerpt(raw_section, _LOCATION_SECTION_CHARS)
    body = _FORMULA_PLACEHOLDER_RE.sub("（数式）", strip_control_sequences(str(text or ""))).lstrip()
    # チャンクの切れ目が語の途中のことがある（'s was assumed…'）。ラテン文字の断片で始まるときは
    # 最初の空白まで捨ててから「冒頭」を取る（第 9 周: 語の途中から始まる冒頭が出典ラベルに出た）
    body = _LEADING_WORD_FRAGMENT_RE.sub("", body, count=1)
    head = excerpt(body, _LOCATION_HEAD_CHARS)
    parts: list[str] = []
    if section:
        parts.append(f"節「{section}」")
    if head:
        parts.append(f"冒頭「{head}」")
    return "・".join(parts)


#: 検索結果から外す「本文ではない節」の見出し（IK-0390）。
#:
#: 参考文献・データの所在・謝辞は、論文の内容についての問いの出典にならない（書誌の
#: 羅列を「出典1」として学習者に見せ、``[出典N]`` の引用先にしてしまう）。照合は
#: 見出しを ``btrim`` → 先頭の節番号（``6`` / ``6.1.`` など）を除去 → ``lower`` した
#: **完全一致**と、``acknowledg`` / ``data availability`` の前方一致だけ。部分一致は
#: 使わない（「References to prior work」のような本文見出しを誤って落とさないため）。
#: 付録（Appendix）は本文の続きなので対象にしない。見出しの無いチャンク（空文字）は
#: **落とさない**（見出し不明を非本文と見なさない）。分野語は含めない。
NON_CONTENT_SECTION_TITLES: tuple[str, ...] = (
    "references",
    "reference",
    "bibliography",
    "literature cited",
    "works cited",
    "data availability",
    "data availability statement",
    "acknowledgements",
    "acknowledgments",
    "acknowledgement",
    "acknowledgment",
    "参考文献",
    "引用文献",
    "文献",
    "謝辞",
)
#: 前方一致で落とす見出し（``Acknowledgements and funding`` / ``Data Availability Statement`` 等）。
NON_CONTENT_SECTION_PREFIXES: tuple[str, ...] = ("acknowledg", "data availability")

# 見出しの正規化（SQL 側）。節番号の除去は数字と点だけ（ローマ数字は ``i`` 始まりの語を
# 壊すので扱わない）。
_SECTION_TITLE_NORMALIZED_SQL = (
    r"lower(regexp_replace(btrim(COALESCE(c.source_metadata->>'section_title', '')), "
    r"'^[0-9]+(\.[0-9]+)*\.?\s*', ''))"
)
#: IK-1448: 後付け（参考文献・謝辞）のブロック**だけ**でできたチャンク。TeX 経路は後付けを最後の節に
#: ぶら下げるので、見出しの述語では落ちない（「On quantum geometry」の節に書誌の列が 4 チャンク入り、
#: 書誌の題名（"… The master constraint"）が問いに一致して本文の章より上に来た）。本文と混ざった
#: チャンク（``["back_matter", "body_paragraph"]``）は落とさない。
_BACK_MATTER_ONLY_FILTER_SQL = (
    "AND NOT (COALESCE(c.source_metadata->'block_kinds', CAST('[]' AS jsonb)) "
    "= CAST('[\"back_matter\"]' AS jsonb))"
)
_NON_CONTENT_SECTION_FILTER_SQL = (
    f"AND NOT ({_SECTION_TITLE_NORMALIZED_SQL} = ANY(CAST(:non_content_titles AS text[])) "
    + " ".join(
        f"OR {_SECTION_TITLE_NORMALIZED_SQL} LIKE :non_content_prefix_{i}"
        for i in range(len(NON_CONTENT_SECTION_PREFIXES))
    )
    + ") "
    + _BACK_MATTER_ONLY_FILTER_SQL
)

_YEAR_RE = re.compile(r"\b(?:1[6-9]|20)\d{2}[a-z]?\b")
_VOLUME_PAGE_RE = re.compile(r"\b\d{1,4},\s*[A-Z]?\d{1,6}\b")
_ET_AL_RE = re.compile(r"\bet\s+al\.?", re.IGNORECASE)
_NUMERIC_TOKEN_RE = re.compile(r"^[-−+±~≈<>]?\d+(?:[.,]\d+)*(?:[%°′″hms]|deg)?$")
_URL_RE = re.compile(r"(?:https?://|www\.|doi\.org/)\S+", re.IGNORECASE)
#: IK-0445: 番号付き書誌の項目の頭（行頭の ``[12] A. Name``）。
_REF_ENTRY_RE = re.compile(r"(?m)^\s*\[\d{1,3}\]\s+\S")
#: IK-0445: 書誌にだけ現れる形（``(2022)`` の括弧年・``arXiv:2203.06142`` の ID）。本文の引用
#: ``(Houde et al. 2009)`` / ``[1–6]`` はどちらにも当たらない。
_REF_SIGNAL_RE = re.compile(
    r"\(\s*(?:1[6-9]|20)\d{2}[a-z]?\s*\)|\barXiv:\s*\d{4}\.\d{4,5}", re.IGNORECASE
)
#: IK-0445: 所属機関の行（表題・著者の区画）。
_AFFILIATION_LINE_RE = re.compile(
    r"\b(?:University|Universit[àäé]|Institute|Institut|Department|Dept\.|Observatory|"
    r"Laborator(?:y|ies)|Cent(?:er|re) for|School of|Faculty of|College)\b|@[\w.-]+\.\w+|"
    r"\bzip\b|大学|研究所|研究科|学部",
)
#: IK-0445: チャンクの先頭に現れたら本文ではない区画とみなす見出し（節の見出しが
#: ``section_title`` に入らず本文の先頭に残った場合）。:data:`NON_CONTENT_SECTION_TITLES` に加える。
_NON_CONTENT_HEAD_TITLES: tuple[str, ...] = (
    "software", "code availability", "funding", "author contributions", "conflict of interest",
    "conflicts of interest", "competing interests",
)
_HEAD_NUMBERING_RE = re.compile(r"^(?:[0-9]+(?:\.[0-9]+)*\.?|(?:[IVXLC]+|[A-Z])\.)(?:\s+|$)")


def _non_content_heading_at_head(raw: str) -> bool:
    """チャンク先頭の数行に、参考文献・データの所在・謝辞などの見出しがあるか（IK-0445）。"""
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    for line in lines[:3]:
        normalized = _HEAD_NUMBERING_RE.sub("", line).strip().lower()
        if not normalized:
            continue  # ``V.`` のような番号だけの行
        # 「Data Availability Statement: …」のように見出しと本文が同じ行でも、前方一致は効かせる。
        if any(normalized.startswith(prefix) for prefix in NON_CONTENT_SECTION_PREFIXES):
            return True
        if len(line.split()) > 6:
            return False
        normalized = normalized.rstrip(":.：").strip()
        if normalized in NON_CONTENT_SECTION_TITLES or normalized in _NON_CONTENT_HEAD_TITLES:
            return True
    return False


#: 謝辞の定型（語境界付き）。2つ以上で謝辞の区画とみなす。
_ACK_SIGNAL_RE = re.compile(
    r"\b(?:we\s+(?:gratefully\s+)?acknowledge|(?:are|is|am)\s+grateful\s+to|we\s+thank|"
    r"(?:is|was|were|are)\s+(?:partly\s+|partially\s+)?supported\s+by|funded\s+by|"
    r"grant\s+(?:no\.|number|nos?\.)|project\s+identification|acknowledg(?:e|es|ing)\s+(?:the\s+)?support)\b",
    re.IGNORECASE,
)
#: 表題行（組版の刻印）。
_TITLE_BLOCK_RE = re.compile(
    r"\b(?:typeset\s+using\s+latex|draft\s+version\s+\w+\s+\d{1,2},\s*\d{4}|preprint\s+typeset)\b",
    re.IGNORECASE,
)
#: 論文の構成を述べる文（章立て文）。
_OUTLINE_SENTENCE_RE = re.compile(
    r"\b(?:this\s+paper\s+is\s+organi[sz]ed\s+as\s+follows|the\s+(?:rest|remainder)\s+of\s+"
    r"(?:this|the)\s+paper|the\s+paper\s+is\s+structured\s+as\s+follows)\b|本論文の構成|以下の構成",
    re.IGNORECASE,
)
_SECTION_REF_RE = re.compile(r"\bSec(?:tion)?s?\.?\s*\d|第\s*\d+\s*章|\d+\s*節", re.IGNORECASE)
#: 第 25 周 第 5 波（IK-0987）: TeX の ``\ref`` が解決されず番号の落ちた節参照（``in Sec. .``）。
_SECTION_WORD_RE = re.compile(r"\bSec(?:tion)?s?\b\.?", re.IGNORECASE)


def _is_paper_outline_paragraph(raw: str, words: int) -> bool:
    """論文の構成を述べる定型段落（「This paper is organized as follows …」）か（IK-0987）。

    どの論文にもある段落で、問いの内容を答える材料にならない（焦点の外の論文から類似度だけで
    出典に混ざる）。構成の文が無ければ偽。あれば ①節参照（番号付き、または TeX の参照が
    落ちて番号の無い ``Sec.``）が 2 つ以上、または ②構成の文から後ろが段落の過半、の
    どちらかで真。長い段落（本文の導入に構成の 1 文が付いた区画）は落とさない。
    """
    if words > 150:
        return False
    match = _OUTLINE_SENTENCE_RE.search(raw)
    if not match:
        return False
    if len(_SECTION_REF_RE.findall(raw)) + len(_SECTION_WORD_RE.findall(raw)) >= 2 and words <= 90:
        return True
    return len(raw[match.start():].split()) / max(1, words) >= 0.5


def non_content_chunk_reason(text: object) -> str | None:
    """見出しでは捕まらない「本文ではないチャンク」の判定（IK-0390・決定論・安価）。

    返り値は理由の語（``bibliography`` / ``numeric_labels`` / ``url_only``）か None。
    どれも「多数派が非文」のときだけ真にする（引用の多い本文段落・数値を含む本文を
    落とさない）:

    * ``bibliography`` — 年の表記が4つ以上・語数に対する密度が高い・かつ
      「巻, ページ」形（``846, 122``）が2つ以上（書誌の列。本文の ``(Houde et al. 2009)``
      型の引用は巻・ページを伴わないので当たらない）。
    * ``numeric_labels`` — 8語以上で半数以上が数値だけの語（軸の目盛り・一語一行に
      割れた図のキャプション）。
    * ``url_only`` — 空白以外の文字の半分以上が URL（脚注の URL だけの区画）。
    * ``too_short`` — 4語以下かつ空白以外が 40 字未満（「2」「II. THEORY」のような見出し・
      ページ番号だけの区画。第 14 周: 本文「2」だけのチャンクが出典1 に採用された）。
      和文の短い文（かな・漢字 10 字以上）は落とさない。
    """
    raw = str(text or "")
    tokens = raw.split()
    if not tokens:
        return None
    words = len(tokens)
    if (
        words <= 4
        and len("".join(tokens)) < 40
        and len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", raw)) < 10
    ):
        return "too_short"
    years = len(_YEAR_RE.findall(raw))
    volume_pages = len(_VOLUME_PAGE_RE.findall(raw))
    et_al = len(_ET_AL_RE.findall(raw))
    if years >= 4 and years / words >= 0.05 and volume_pages >= 2 and (et_al + volume_pages) >= 4:
        return "bibliography"
    # IK-0445: 番号付き書誌の連なり。項目の頭が2つ以上・書誌だけの形（括弧年・arXiv ID）が
    # 3つ以上で、最初の項目から後ろがチャンクの過半を占めるとき（付録の段落や図の説明の
    # 末尾に書誌がつながった区画も、書誌が大半なら落とす）。本文の引用はどちらの形も伴わない。
    entries = list(_REF_ENTRY_RE.finditer(raw))
    ref_signals = len(_REF_SIGNAL_RE.findall(raw))
    if len(entries) >= 2 and ref_signals >= 3:
        tail = raw[entries[0].start():]
        if len(tail.split()) / words >= 0.5:
            return "bibliography"
    # 項目の頭が1つ以下でも（途中から始まる書誌の区画）、書誌だけの形が密なら書誌とみなす。
    if ref_signals >= 5 and ref_signals / words >= 0.02 and (et_al + volume_pages) >= 3:
        return "bibliography"
    if _non_content_heading_at_head(raw):
        return "non_content_heading"
    # 第 15 周: 見出しの無い謝辞・表題行・論文の構成の説明文（本文の内容を持たない区画）。
    if words <= 150 and len(_ACK_SIGNAL_RE.findall(raw)) >= 2:
        return "acknowledgments"
    if words <= 80 and _TITLE_BLOCK_RE.search(raw):
        return "title_block"
    if _is_paper_outline_paragraph(raw, words):
        return "outline"
    # IK-0445: 表題・著者・所属の区画（所属機関の行が3つ以上・行の4分の1以上）。
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    affiliation_lines = sum(1 for ln in lines if _AFFILIATION_LINE_RE.search(ln))
    if affiliation_lines >= 3 and affiliation_lines / max(1, len(lines)) >= 0.25:
        return "affiliation"
    numeric = sum(1 for tok in tokens if _NUMERIC_TOKEN_RE.match(tok.strip("()[],;:")))
    if words >= 8 and numeric / words >= 0.5:
        return "numeric_labels"
    compact = "".join(tokens)
    url_chars = sum(len(m.group(0)) for m in _URL_RE.finditer(raw))
    if compact and url_chars / len(compact) >= 0.5:
        return "url_only"
    return None


_FORMULA_REF_RE = re.compile(r"\[\[\s*FORMULA_(\d+)\s*\]\]")
#: 数式の LaTeX が引けなかったプレースホルダーの置き換え（IK-0391）。
FORMULA_UNRESOLVED_TEXT = "（数式）"
_LATEX_ERROR_MARKER = "[LaTeX extraction error"


def resolve_formula_placeholders(text: object, formulas: object) -> str:
    """チャンク本文の ``[[FORMULA_i]]`` を ``$<latex>$`` に解決する（IK-0391）。

    正本は :func:`core.text_hygiene.resolve_formula_placeholders`（要約の材料づくり — IK-1387 — と
    同じ規則を使うため core へ移した）。"""
    from core.text_hygiene import resolve_formula_placeholders as _resolve

    return _resolve(text, formulas)


#: IK-1191: ``search_chunks_with_metadata`` の行の ``matched_by`` の値。
MATCHED_BY_TEXT = "text"
MATCHED_BY_SUMMARY_JA = "summary_ja"


def search_chunks_sql(dim: int, doc_filter_sql: str = "", *, summary_in_focus: bool = False) -> str:
    """``search_chunks_with_metadata`` の 1 本の SQL（IK-1191 で本文と日本語の要約の 2 つの近傍）。

    score = ``GREATEST(本文の類似度, 要約の類似度)``。ただし要約（``embedding_ja``）の類似度を使うのは
    **焦点の論文（``:summary_doc_ids`` = ``prefer_document_ids``。版の兄弟を含む）の行だけ**
    （``summary_in_focus=True`` のとき）。焦点の外の行と、焦点が無い検索（``summary_in_focus=False``）は
    本文の類似度だけ（要約の側は -1）。同じ分野の論文の日本語の要約どうしは類似度の底が 0.30 前後まで
    上がり、焦点の外にまで要約の一致を許すと無関係な論文が採用下限 0.30 を越えるため（第 9 周の探り）。
    候補は本文の近傍と（焦点の論文の）要約の近傍をそれぞれの HNSW 索引で ``:limit`` 件ずつ引いた和で、
    可視性・非本文の節の述語は両方に同じものを掛ける。
    列の並びは従来の 11 列のあとに ``matched_by`` を足しただけ（行の添字を使う後段は不変）。
    """
    q = f"CAST(:query_vector AS halfvec({dim}))"
    text_dist = f"(c.embedding::halfvec({dim}) <=> {q})"
    ja_dist = f"(c.embedding_ja::halfvec({dim}) <=> {q})"
    in_focus = "c.document_id = ANY(CAST(:summary_doc_ids AS uuid[]))"
    if summary_in_focus:
        summary_branch = f"""
            UNION
            (SELECT c.id
             FROM chunks c
             LEFT JOIN documents d ON c.document_id = d.id
             WHERE c.embedding IS NOT NULL
               AND c.embedding_ja IS NOT NULL
               AND {in_focus}
             {doc_filter_sql}
             {_NON_CONTENT_SECTION_FILTER_SQL}
             ORDER BY {ja_dist}
             LIMIT :limit)"""
        ja_score = f"CASE WHEN {in_focus} THEN COALESCE(1 - {ja_dist}, -1) ELSE -1 END"
    else:
        summary_branch = ""
        ja_score = "CAST(-1 AS double precision)"
    return f"""
        WITH candidates AS (
            (SELECT c.id
             FROM chunks c
             LEFT JOIN documents d ON c.document_id = d.id
             WHERE c.embedding IS NOT NULL
             {doc_filter_sql}
             {_NON_CONTENT_SECTION_FILTER_SQL}
             ORDER BY {text_dist}
             LIMIT :limit){summary_branch}
        ),
        scored AS (
            SELECT c.id,
                   c.text,
                   COALESCE(d.title, '') AS source_title,
                   COALESCE(d.filename, '') AS source_file,
                   1 - {text_dist} AS text_score,
                   {ja_score} AS ja_score,
                   c.material_id,
                   COALESCE(c.source_metadata->>'section_title', '') AS section_title,
                   c.formulas,
                   c.document_id,
                   COALESCE(d.source_url, '') AS source_url,
                   COALESCE(d.source_path, '') AS source_path
            FROM chunks c
            JOIN candidates ON candidates.id = c.id
            LEFT JOIN documents d ON c.document_id = d.id
        )
        SELECT id,
               text,
               source_title,
               source_file,
               GREATEST(text_score, ja_score) AS score,
               material_id,
               section_title,
               formulas,
               document_id,
               source_url,
               source_path,
               CASE WHEN ja_score > text_score THEN '{MATCHED_BY_SUMMARY_JA}' ELSE '{MATCHED_BY_TEXT}' END AS matched_by
        FROM scored
        ORDER BY GREATEST(text_score, ja_score) DESC
        LIMIT :limit
    """


def _matched_by(row) -> str:
    """検索の行の ``matched_by``（12 列目。古い形の行・不明な値は ``text``）。"""
    value = row[11] if len(row) > 11 else None
    return MATCHED_BY_SUMMARY_JA if value == MATCHED_BY_SUMMARY_JA else MATCHED_BY_TEXT


#: 1 つの発話に問いが複数あるとき、問いごとに引く行の数と、扱う問いの数の上限（IK-1440）。
QUESTION_PART_ROWS = 2
QUESTION_PART_LIMIT = 3
_QUESTION_PART_SPLIT_RE = re.compile(r"(?<=[？?。])|\n+")
_QUESTION_PART_LEAD_RE = re.compile(r"^\s*(?:[（(]?\d+[）).．、]|[①-⑩]|[-・*])\s*")
_QUESTION_PART_CUE_RE = re.compile(
    r"[？?]|か[。．]?$|なぜ|どこ|どの|どう|どれ|(?<!幾)何|いつ|\b(?:what|why|how|where|which|when)\b",
    re.IGNORECASE,
)


def split_question_parts(message: str) -> tuple[str, ...]:
    """発話に問いが 2 つ以上あるとき、問いごとの文を返す（1 つ以下なら空）。

    3 つの問いを 1 通で送ると、問い全体の埋め込み 1 本では 1 つ目の問いの箇所ばかりが上位を占め、
    残りの問いの箇所（別の章）が検索に入らなかった（LQG の周回 D2: 「作用のどこに γ が入るか」の
    章が 8 件に入らず、AI が「抜粋に見当たりません」と答えた）。決定論・非LLM。
    """
    parts: list[str] = []
    seen: set[str] = set()
    for raw in _QUESTION_PART_SPLIT_RE.split(str(message or "")):
        part = _QUESTION_PART_LEAD_RE.sub("", (raw or "").strip()).strip()
        if len(part) < 6 or not _QUESTION_PART_CUE_RE.search(part):
            continue
        key = re.sub(r"\s+", "", part)
        if key in seen:
            continue
        seen.add(key)
        parts.append(part)
    if len(parts) < 2:
        return ()
    return tuple(parts[:QUESTION_PART_LIMIT])


#: IK-1448: 問いが章の題・式のラベルを名指ししたとき、その箇所の行を検索に足す。
NAMED_SECTION_TITLE_MIN = 6
NAMED_SECTION_LIMIT = 2
NAMED_SECTION_ROWS = 2
NAMED_LABEL_MIN = 3
NAMED_LABEL_LIMIT = 6
NAMED_LABEL_ROWS = 2
_NAMED_LABEL_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_:.\-])[A-Za-z0-9][A-Za-z0-9_:.\-]{2,40}(?![A-Za-z0-9_:\-])")


def named_section_titles(message: object, titles: "list[str] | tuple[str, ...]") -> list[str]:
    """問いの中に**語の境界つきで**現れる章の題（長い順・最大 ``NAMED_SECTION_LIMIT``）。

    ``titles`` はその検索の範囲の論文が実際に持つ章の題。題は ``NAMED_SECTION_TITLE_MIN`` 字以上で、
    本文でない節（参考文献・謝辞）の題は数えない。短い題が長い題の一部として当たっただけのときは
    長い方だけを残す（"Canonical approach" と "approach"）。部分文字列の一致は使わない（F-7）。
    """
    text = str(message or "").casefold()
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for title in sorted({str(t or "").strip() for t in titles}, key=lambda t: (-len(t), t)):
        key = title.casefold()
        if len(key) < NAMED_SECTION_TITLE_MIN or key in seen:
            continue
        if key in NON_CONTENT_SECTION_TITLES or key.startswith(NON_CONTENT_SECTION_PREFIXES):
            continue
        if not re.search(r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])", text):
            continue
        if any(key in longer.casefold() for longer in found):
            continue
        seen.add(key)
        found.append(title)
        if len(found) >= NAMED_SECTION_LIMIT:
            break
    return found


def named_label_tokens(message: object) -> list[str]:
    """問いの中の、原稿のラベルでありうる語（英数字で始まる 3 字以上・数字だけの語は除く）。

    照合は SQL 側でラベルとの**完全一致**（``tex_labels`` の要素）。ここは候補を切り出すだけ。
    """
    out: list[str] = []
    for match in _NAMED_LABEL_TOKEN_RE.finditer(str(message or "")):
        token = match.group(0).rstrip(".:-")
        if len(token) < NAMED_LABEL_MIN or token.isdigit() or token in out:
            continue
        out.append(token)
        if len(out) >= 24:
            break
    return out


def search_chunks_with_metadata(
    query: str,
    top_k: int = 8,
    *,
    allowed_document_ids: "set[str] | list[str] | None",
    prefer_document_ids: "tuple[str, ...] | list[str] | set[str]" = (),
    prefer_chunk_ids: "tuple[str, ...] | list[str] | set[str]" = (),
    query_parts: "tuple[str, ...] | list[str]" = (),
) -> list[dict]:
    """システム全域の chunks をベクトル検索し、出典情報を付けて返す。

    ``query_parts``（IK-1440）: 発話に問いが複数あるとき、呼び出し側が :func:`split_question_parts` の
    結果を渡す。問いごとに同じ SQL（同じ可視性の絞り込み）で上位 ``QUESTION_PART_ROWS`` 行を引き、
    全体の検索の上位に入っていなければ下位の行と入れ替えて ``top_k`` 件の中に残す（件数は増やさない）。
    空なら従来どおり埋め込み 1 回・SQL 1 本。

    discuss モード設計書 §6.1（Phase 0）: `allowed_document_ids` は必須キーワード引数にして
    呼び忘れを構造的に防ぐ（`core/help_kb/manual.py::search_manual(..., audience)` と同じ規律）。
    `None` を渡すと無フィルタ（全域検索）になるが、これは **テスト専用**
    （本番未接続だった `core/graphs/student_graph.py::retrieval_node` は撤去済み）。本番の呼び出し元
    （`routes/learning.py` の learning_chat / `routes/lecture.py` の
    `_generate_sequence_from_search`）は必ず `list_visible_document_ids(user_id)` の結果を渡すこと。

    `allowed_document_ids` が空集合（非 None）の場合は SQL を発行せず即座に `[]` を返す
    （fail-closed）。

    IK-0390: 参考文献・データの所在・謝辞の節（:data:`NON_CONTENT_SECTION_TITLES`）は
    同じ1本の SQL の述語で除外し、見出しで捕まらない書誌の列・数値ラベル・URL だけの
    区画は :func:`non_content_chunk_reason` で後段で落とす（そのため ``top_k * 2`` 件を
    引いてから ``top_k`` 件に詰める）。
    IK-0391: 返す ``text`` は ``[[FORMULA_i]]`` を ``chunks.formulas`` の LaTeX で解決した
    本文（:func:`resolve_formula_placeholders`）。解決前の本文は ``raw_text`` に残す。
    第 25 周 第 5 波（IK-0996）: 同じ論文の別の版（TeX 版と PDF 版）の同じ箇所は
    ``core.source_versions.collapse_paper_versions`` で 1 行に畳む（``prefer_document_ids`` =
    焦点の論文の版を先に残し、次に AI が復元した式の少ない版）。畳んだ行は ``version_note``
    （事実文）を持つ。
    IK-1191: score は本文の類似度と、取り込み時に作った日本語の要約（``chunks.embedding_ja``）の
    類似度の大きい方（:func:`search_chunks_sql`）。要約の類似度は ``prefer_document_ids``（焦点の論文と
    その版）の行にだけ使い、それ以外の行・焦点の無い検索は本文の類似度だけ。どちらが勝ったかを ``matched_by``
    （``text`` / ``summary_ja``）に持つ。問いの埋め込みは従来どおり 1 回、SQL も 1 本。
    """
    if allowed_document_ids is not None and len(allowed_document_ids) == 0:
        return []

    try:
        query_vector = embed_text(query)
    except Exception as exc:
        logger.warning("Embedding failed: %s", exc)
        return []

    try:
        session = _pg_session()
        try:
            dim = get_embedding_dim()
            params: dict = {
                "query_vector": str(query_vector),
                # 後段の非本文フィルタで減る分を見込んで多めに引く（IK-0390）。
                "limit": max(int(top_k), 0) * 2,
                "non_content_titles": list(NON_CONTENT_SECTION_TITLES),
            }
            for _i, _prefix in enumerate(NON_CONTENT_SECTION_PREFIXES):
                params[f"non_content_prefix_{_i}"] = f"{_prefix}%"
            doc_filter_sql = ""
            if allowed_document_ids is not None:
                # chunks.document_id は UUID 列（theory_components.document_id 等の TEXT 列とは
                # 異なる。component_context.py:131 の ANY(:doc_ids) をそのまま真似ると型不一致に
                # なりうるため、text[] → uuid[] の明示 CAST を挟む。
                doc_filter_sql = "AND c.document_id = ANY(CAST(:doc_ids AS uuid[]))"
                params["doc_ids"] = list(allowed_document_ids)
            # IK-1191 第 2 版: 日本語の要約の一致は焦点の論文（prefer_document_ids）の中だけで使う。
            summary_doc_ids = sorted({str(d) for d in (prefer_document_ids or ()) if d})
            if summary_doc_ids:
                params["summary_doc_ids"] = summary_doc_ids
            rows = session.execute(
                sa_text(search_chunks_sql(dim, doc_filter_sql, summary_in_focus=bool(summary_doc_ids))),
                params,
            ).fetchall()
            from core.learning_experience import attach_tiers, approved_chunk_ids

            kept_rows = [
                row for row in rows
                if row[1] and non_content_chunk_reason(row[1]) is None
            ]
            # IK-1440: 問いごとの上位の行。全体の検索の top_k 件に入っていないものだけを控える。
            part_row_ids: list[str] = []
            if query_parts and int(top_k) > 0:
                head_ids = {str(row[0]) for row in kept_rows[: int(top_k)]}
                known_ids = {str(row[0]) for row in kept_rows}
                for part in list(query_parts)[:QUESTION_PART_LIMIT]:
                    try:
                        part_vector = embed_text(part)
                    except Exception as exc:  # 問いごとの検索は補助。失敗したら全体の検索だけで続ける
                        logger.warning("Embedding failed for a question part: %s", exc)
                        continue
                    part_rows = session.execute(
                        sa_text(search_chunks_sql(dim, doc_filter_sql, summary_in_focus=bool(summary_doc_ids))),
                        {**params, "query_vector": str(part_vector), "limit": QUESTION_PART_ROWS * 2},
                    ).fetchall()
                    taken = 0
                    for row in part_rows:
                        if taken >= QUESTION_PART_ROWS:
                            break
                        if not row[1] or non_content_chunk_reason(row[1]) is not None:
                            continue
                        taken += 1
                        rid = str(row[0])
                        if rid in head_ids or rid in part_row_ids:
                            continue
                        part_row_ids.append(rid)
                        if rid not in known_ids:
                            known_ids.add(rid)
                            kept_rows.append(row)
            # IK-1448: 問いが章の題・式のラベルを名指ししたとき、その箇所の行を足す（範囲は
            # allowed_document_ids の中だけ。焦点の論文があればその中だけ）。補助なので失敗は握りつぶす。
            named_row_ids: list[str] = []
            if allowed_document_ids is not None and int(top_k) > 0:
                try:
                    named_rows = _named_location_rows(
                        session, query, dim=dim, params=params, doc_filter_sql=doc_filter_sql,
                        focus_document_ids=summary_doc_ids,
                    )
                except Exception as exc:
                    logger.warning("Named-location lookup failed: %s", exc)
                    session.rollback()
                    named_rows = []
                head_ids = {str(row[0]) for row in kept_rows[: int(top_k)]}
                known_ids = {str(row[0]) for row in kept_rows}
                for row in named_rows:
                    rid = str(row[0])
                    if rid in named_row_ids:
                        continue
                    named_row_ids.append(rid)
                    if rid not in known_ids:
                        known_ids.add(rid)
                        kept_rows.append(row)
                # 名指しの行を先に（席は top_k の半分まで）。上位に入っている行は控えに回さない。
                part_row_ids = [rid for rid in named_row_ids if rid not in head_ids] + [
                    rid for rid in part_row_ids if rid not in named_row_ids
                ]
            results = [
                {
                    "id": str(row[0]),
                    # IK-0391: LLM と出典表示が読むのは数式を解決した本文。
                    "text": resolve_formula_placeholders(
                        row[1], row[7] if len(row) > 7 else None
                    ),
                    "raw_text": row[1],
                    "source_title": row[2] or row[3] or "不明な教材",
                    "source_file": row[3],
                    "score": float(row[4]),
                    "material_id": str(row[5]) if row[5] else "",
                    "section_title": (row[6] if len(row) > 6 else "") or "",
                    # IK-0472: トピックの論文を優先する並べ替えに使う（学習者 DTO には載せない）。
                    "document_id": str(row[8]) if len(row) > 8 and row[8] else "",
                    # IK-0577: 出典ポップアップが描く式の事実（印字番号・AI復元の印）を
                    # チャットの文脈にも渡す1行（学習者 DTO には載せない）。
                    "formula_facts": _formula_fact_line(
                        row[7] if len(row) > 7 else None,
                        str(row[8]) if len(row) > 8 and row[8] else None,
                    ),
                    # 第 6 波: 版をまたいだ照合に使う式の記録（返す前に外す・DTO に載せない）。
                    "_formulas": row[7] if len(row) > 7 else None,
                    # 同じ論文の出典どうしを見分ける箇所の手がかり（IK-0381）。
                    "location_hint": chunk_location_hint(
                        section_title=(row[6] if len(row) > 6 else "") or "",
                        text=row[1],
                    ),
                    # IK-1191: score が本文と日本語の要約のどちらの類似度か（chat_context ログ用。
                    # 学習者 DTO には載せない）。
                    "matched_by": _matched_by(row),
                }
                for row in kept_rows
            ]
            results = _collapse_search_paper_versions(
                results, kept_rows,
                prefer_document_ids=prefer_document_ids,
                prefer_chunk_ids=prefer_chunk_ids,
            )
            results = _keep_question_part_rows(results, part_row_ids, max(int(top_k), 0))
            if named_row_ids:
                # 名指しの箇所の印（採用の判定の候補に必ず入れる。学習者 DTO には載せない）。
                _named = set(named_row_ids)
                results = [{**r, "named_location": True} if r.get("id") in _named else r for r in results]
            # 第 25 周 第 6 波（IK-1009 の残り）: 同じ式 (N) が PDF 版の抜粋で［AI復元］・TeX 版の
            # 教材で原文、と食い違わないよう、同じ論文の別の版の原文の式で照合し直す。
            results = confirm_formula_facts_across_versions(
                results, allowed_document_ids=allowed_document_ids
            )
            # L1 信頼性: 教員承認(teacher_reviewed)に紐づく chunk へ approved を付与してから tier 判定。
            approved = approved_chunk_ids(session, [r["id"] for r in results])
            for r in results:
                r["approved"] = r["id"] in approved
            return attach_tiers(results)
        finally:
            session.close()
    except Exception as exc:
        logger.warning("System-wide pgvector search failed: %s", exc)
        return []


def _named_location_rows(
    session,
    query: str,
    *,
    dim: int,
    params: dict,
    doc_filter_sql: str,
    focus_document_ids: "list[str] | tuple[str, ...]" = (),
) -> list:
    """問いが名指しした章・式のラベルの箇所の行（``search_chunks_sql`` と同じ列の並び・IK-1448）。

    * 章: 範囲の論文が持つ章の題のうち問いに現れるもの（:func:`named_section_titles`）の章から、
      問いに近い順に ``NAMED_SECTION_ROWS`` 行ずつ。
    * ラベル: ``tex_labels`` に問いの語（:func:`named_label_tokens`）と**完全一致**する要素を持つ行を、
      問いに近い順に ``NAMED_LABEL_ROWS`` 行。

    可視性（``doc_filter_sql``）と非本文の述語は全体の検索と同じものが掛かる。埋め込みは増やさない
    （全体の検索の ``query_vector`` を使う）。
    """
    scope_sql = doc_filter_sql
    scope_params = dict(params)
    if focus_document_ids:
        scope_sql += " AND c.document_id = ANY(CAST(:named_focus_ids AS uuid[]))"
        scope_params["named_focus_ids"] = list(focus_document_ids)
    rows: list = []
    title_sql = "btrim(COALESCE(c.source_metadata->>'section_title', ''))"
    title_rows = session.execute(
        sa_text(
            f"""
            SELECT DISTINCT {title_sql} AS title
            FROM chunks c
            LEFT JOIN documents d ON c.document_id = d.id
            WHERE c.embedding IS NOT NULL
            {scope_sql}
              AND length({title_sql}) >= :named_title_min
              AND position(lower({title_sql}) in :named_query_lower) > 0
            LIMIT 40
            """
        ),
        {
            **{k: v for k, v in scope_params.items() if k in {"doc_ids", "named_focus_ids"}},
            "named_title_min": NAMED_SECTION_TITLE_MIN,
            "named_query_lower": str(query or "").lower(),
        },
    ).fetchall()
    for title in named_section_titles(query, [r[0] for r in title_rows]):
        rows.extend(
            session.execute(
                sa_text(search_chunks_sql(dim, scope_sql + f" AND {title_sql} = :named_title")),
                {**scope_params, "named_title": title, "limit": NAMED_SECTION_ROWS},
            ).fetchall()
        )
    tokens = named_label_tokens(query)
    if tokens:
        rows.extend(
            session.execute(
                sa_text(
                    search_chunks_sql(
                        dim,
                        scope_sql
                        + " AND jsonb_exists_any(COALESCE(c.source_metadata->'tex_labels', CAST('[]' AS jsonb)),"
                        " CAST(:named_labels AS text[]))",
                    )
                ),
                {**scope_params, "named_labels": tokens[: NAMED_LABEL_LIMIT * 4], "limit": NAMED_LABEL_ROWS},
            ).fetchall()
        )
    return [row for row in rows if row[1] and non_content_chunk_reason(row[1]) is None]


def _keep_question_part_rows(results: list[dict], part_row_ids: list[str], top_k: int) -> list[dict]:
    """``top_k`` 件に詰める。問いごとに控えた行（``part_row_ids``）は下位の行と入れ替えて残す（IK-1440）。

    控えた行が無ければ従来どおり先頭 ``top_k`` 件。並びは score の降順のまま（控えた行の score は
    その問いとの類似度）。控えた行は ``top_k`` の半分までしか席を取らない。控えた行には
    ``question_part=True`` を付ける（後段の焦点の切り詰めで落とさないための目印。DTO には載せない）。
    """
    if top_k <= 0:
        return []
    wanted = [rid for rid in part_row_ids if any(r.get("id") == rid for r in results)]
    wanted = wanted[: max(top_k // 2, 1)]
    if not wanted:
        return results[:top_k]
    wanted_set = set(wanted)
    others = [r for r in results if r.get("id") not in wanted_set][: max(top_k - len(wanted), 0)]
    extras = [{**r, "question_part": True} for r in results if r.get("id") in wanted_set]
    return sorted(others + extras, key=lambda r: float(r.get("score") or 0.0), reverse=True)


def _collapse_search_paper_versions(
    results: list[dict],
    rows: list,
    *,
    prefer_document_ids: "tuple[str, ...] | list[str] | set[str]" = (),
    prefer_chunk_ids: "tuple[str, ...] | list[str] | set[str]" = (),
) -> list[dict]:
    """検索結果の同じ論文の別の版の同じ箇所を畳む（IK-0996。正本は ``core.source_versions``）。

    行のメタ（題名・ファイル名・source_url・source_path）と式の復元の数（並べ替えにだけ使う
    内部値で、返す dict には残さない）を組み、失敗したら畳まずにそのまま返す。
    """
    try:
        from core.learner_context_common import equation_latex_is_reconstructed
        from core.source_versions import collapse_paper_versions

        meta: dict[str, dict] = {}
        counts: dict[str, int] = {}
        for row in rows:
            doc_id = str(row[8]) if len(row) > 8 and row[8] else ""
            if doc_id and doc_id not in meta:
                meta[doc_id] = {
                    "title": row[2] or "",
                    "filename": row[3] or "",
                    "source_url": (row[9] if len(row) > 9 else "") or "",
                    "source_path": (row[10] if len(row) > 10 else "") or "",
                }
            formulas = row[7] if len(row) > 7 else None
            if isinstance(formulas, str):
                try:
                    formulas = json.loads(formulas)
                except Exception:  # noqa: BLE001
                    formulas = None
            counts[str(row[0])] = sum(
                1 for f in (formulas or []) if isinstance(f, dict) and equation_latex_is_reconstructed(f)
            )
        if len(meta) < 2:
            return results
        staged = [dict(r, _reconstructed_formula_count=counts.get(r["id"], 0)) for r in results]
        collapsed = collapse_paper_versions(
            staged, meta,
            prefer_document_ids=tuple(prefer_document_ids or ()),
            prefer_chunk_ids=tuple(prefer_chunk_ids or ()),
            reconstructed_key="_reconstructed_formula_count",
        )
        for r in collapsed:
            r.pop("_reconstructed_formula_count", None)
        return collapsed
    except Exception:  # noqa: BLE001 - 畳めなければ従来どおり（検索を止めない）
        logger.debug("paper version collapse failed", exc_info=True)
        return results


def _formula_fact_line(formulas: object, document_id: object = None) -> str:
    """チャンクの式の事実1行（IK-0577。正本は ``core.formula_facts``）。失敗は空。

    第 25 周 第 6 波（IK-0895）: チャンクの論文の生きた式の記録の索引から印を引く
    （本文・講義・付録・部品の文脈と同じ答え）。
    """
    try:
        from core.formula_facts import formula_fact_line

        index = None
        if document_id and formulas and formulas not in ("[]", "null"):
            try:
                from core.equation_reconstruction import load_equation_reconstruction_index

                index = load_equation_reconstruction_index([document_id])
            except Exception:  # noqa: BLE001
                index = None
        return formula_fact_line(formulas, index=index, document_id=document_id)
    except Exception:  # noqa: BLE001
        return ""


def paper_version_siblings(
    document_ids: "Iterable[str]",
    *,
    allowed_document_ids: "set[str] | list[str] | None",
) -> dict[str, set[str]]:
    """``document_ids`` の各 document と同じ論文の別の版（スコープ内）の集合（第 25 周 第 6 波）。

    同じ論文かの判定は正本 ``core.library.identity_candidates.same_paper``（IK-0919）。
    スコープ（``allowed_document_ids``）の外の版は返さない（範囲を広げない = DM1 / FD2）。
    ``None`` / 空のスコープ・失敗は ``{}``（fail-closed — 版を足さない）。自分自身は含めない。
    """
    wanted = sorted({str(d).strip() for d in (document_ids or []) if str(d or "").strip()})
    allowed = sorted({str(d).strip() for d in (allowed_document_ids or []) if str(d or "").strip()})
    if not wanted or not allowed or allowed_document_ids is None:
        return {}
    try:
        from core.library.identity_candidates import same_paper

        session = _pg_session()
        try:
            rows = session.execute(
                sa_text(
                    """
                    SELECT id::text, title, filename, source_url, source_path
                      FROM documents
                     WHERE id = ANY(CAST(:document_ids AS uuid[]))
                    """
                ),
                {"document_ids": allowed},
            ).fetchall()
        finally:
            session.close()
        meta = {
            str(r[0]): {"title": r[1], "filename": r[2], "source_url": r[3], "source_path": r[4]}
            for r in rows
            if r and r[0]
        }
        out: dict[str, set[str]] = {}
        for doc in wanted:
            mine = meta.get(doc)
            if mine is None:
                continue
            siblings = {
                other for other, row in meta.items()
                if other != doc and same_paper(dict(mine), dict(row))
            }
            if siblings:
                out[doc] = siblings
        return out
    except Exception:  # noqa: BLE001 - 版が引けなければ足さない
        logger.debug("paper version siblings failed", exc_info=True)
        return {}


def paper_original_formula_latex(
    document_ids: "Iterable[str]",
    *,
    allowed_document_ids: "set[str] | list[str] | None",
) -> dict[str, list[str]]:
    """``document_ids`` の各 document について、同じ論文の別の版の**原文の式**の LaTeX（第 6 波）。

    同じ式 (N) が TeX 版では原文、PDF 版では復元（［AI復元］）と判定され、教材と出典の抜粋で
    印が食い違う（IK-1009 の残り）。復元の印の判定材料を揃えるため、スコープ内の別の版の
    チャンクの式のうち印の付かない式（``equation_latex_is_reconstructed`` が偽）の LaTeX を返す。
    版が無い document はキーを持たない。失敗は ``{}``（印は従来どおり — 情報を落とさない側）。
    """
    siblings = paper_version_siblings(document_ids, allowed_document_ids=allowed_document_ids)
    if not siblings:
        return {}
    every = sorted({d for group in siblings.values() for d in group})
    try:
        from core.learner_context_common import equation_latex_is_reconstructed

        session = _pg_session()
        try:
            rows = session.execute(
                sa_text(
                    """
                    SELECT document_id::text, formulas
                      FROM chunks
                     WHERE document_id = ANY(CAST(:document_ids AS uuid[]))
                       AND formulas IS NOT NULL
                    """
                ),
                {"document_ids": every},
            ).fetchall()
        finally:
            session.close()
        originals_by_doc: dict[str, list[str]] = {}
        for doc_id, formulas in rows:
            if isinstance(formulas, str):
                try:
                    formulas = json.loads(formulas)
                except Exception:  # noqa: BLE001
                    continue
            for formula in formulas or []:
                if not isinstance(formula, dict) or equation_latex_is_reconstructed(formula):
                    continue
                latex = str(formula.get("latex") or "").strip()
                if latex:
                    originals_by_doc.setdefault(str(doc_id), []).append(latex)
        out: dict[str, list[str]] = {}
        for doc, group in siblings.items():
            merged: list[str] = []
            for other in sorted(group):
                for latex in originals_by_doc.get(other, []):
                    if latex not in merged:
                        merged.append(latex)
            if merged:
                out[doc] = merged
        return out
    except Exception:  # noqa: BLE001
        logger.debug("paper original formulas failed", exc_info=True)
        return {}


def confirm_formula_facts_across_versions(
    rows: "list[dict]",
    *,
    allowed_document_ids: "set[str] | list[str] | None",
) -> "list[dict]":
    """検索結果の ``formula_facts`` を、同じ論文の別の版の原文の式で照合し直す（第 6 波）。

    ``_formulas`` を持つ行のうち、印の付いた式を含む行だけを対象にし、照合できた式の印を外した
    事実行に置き換える。``_formulas`` は返す前に必ず外す（学習者 DTO・プロンプトに載せない）。
    """
    try:
        from core.formula_facts import has_reconstructed_fact

        targets = [r for r in rows if has_reconstructed_fact(str(r.get("formula_facts") or ""))]
        if targets:
            originals = paper_original_formula_latex(
                {str(r.get("document_id") or "") for r in targets},
                allowed_document_ids=allowed_document_ids,
            )
            if originals:
                from core.formula_facts import formula_fact_line

                for r in targets:
                    confirmed = originals.get(str(r.get("document_id") or ""))
                    if confirmed:
                        r["formula_facts"] = formula_fact_line(
                            r.get("_formulas"), confirmed_latex=confirmed
                        )
    except Exception:  # noqa: BLE001 - 照合できなければ従来の事実行のまま
        logger.debug("formula facts cross-version check failed", exc_info=True)
    for r in rows:
        r.pop("_formulas", None)
    return rows


def get_chunks_for_prompt(
    chunk_ids: "list[str]",
    *,
    allowed_document_ids: "set[str] | list[str] | None",
) -> list[dict]:
    """指定したチャンクを ``search_chunks_with_metadata`` と同じ形で返す（IK-0475・読み取り専用）。

    前の往復で回答が引用したチャンクを、次の往復の文脈へ元の番号で戻すための読み出し。
    可視性は検索と同じ意味論で SQL 内に強制する（``allowed_document_ids`` 必須・空集合は
    SQL 非発行で ``[]`` = fail-closed・``None`` はテスト専用）。返す順は ``chunk_ids`` の順で、
    見つからない・見えない id は黙って落とす。``score`` は持たない（検索ではない）。
    失敗は ``[]``（会話を止めない）。
    """
    ids = [str(c).strip() for c in (chunk_ids or []) if str(c or "").strip()]
    if not ids:
        return []
    if allowed_document_ids is not None and len(allowed_document_ids) == 0:
        return []
    try:
        session = _pg_session()
        try:
            params: dict = {"ids": ids}
            doc_filter_sql = ""
            if allowed_document_ids is not None:
                doc_filter_sql = "AND c.document_id = ANY(CAST(:doc_ids AS uuid[]))"
                params["doc_ids"] = list(allowed_document_ids)
            rows = session.execute(
                sa_text(f"""
                    SELECT c.id,
                           c.text,
                           COALESCE(d.title, '') AS source_title,
                           COALESCE(d.filename, '') AS source_file,
                           c.material_id,
                           COALESCE(c.source_metadata->>'section_title', '') AS section_title,
                           c.formulas,
                           c.document_id
                    FROM chunks c
                    LEFT JOIN documents d ON c.document_id = d.id
                    WHERE c.id = ANY(CAST(:ids AS uuid[]))
                    {doc_filter_sql}
                """),
                params,
            ).fetchall()
            from core.learning_experience import attach_tiers, approved_chunk_ids

            by_id = {}
            for row in rows:
                if not row[1]:
                    continue
                by_id[str(row[0])] = {
                    "id": str(row[0]),
                    "text": resolve_formula_placeholders(row[1], row[6]),
                    "raw_text": row[1],
                    "source_title": row[2] or row[3] or "不明な教材",
                    "source_file": row[3],
                    "material_id": str(row[4]) if row[4] else "",
                    "section_title": row[5] or "",
                    "document_id": str(row[7]) if row[7] else "",
                    "formula_facts": _formula_fact_line(row[6], str(row[7]) if row[7] else None),
                    "location_hint": chunk_location_hint(section_title=row[5] or "", text=row[1]),
                }
            results = [by_id[c] for c in ids if c in by_id]
            approved = approved_chunk_ids(session, [r["id"] for r in results])
            for r in results:
                r["approved"] = r["id"] in approved
            return attach_tiers(results)
        finally:
            session.close()
    except Exception as exc:
        logger.warning("get_chunks_for_prompt failed: %s", exc)
        return []


def _json_obj(value: object) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _find_text_offsets(text: str, needle: str) -> list[dict]:
    if not text or not needle:
        return []
    haystack = text.lower()
    target = needle.lower()
    offsets: list[dict] = []
    start = 0
    while True:
        idx = haystack.find(target, start)
        if idx < 0:
            break
        offsets.append({"start": idx, "end": idx + len(needle)})
        start = idx + len(needle)
        if len(offsets) >= 5:
            break
    return offsets


def _derive_graph_mentions(
    text: str,
    knowledge_graph: object,
    formulas: list[dict],
    source_metadata: object | None = None,
) -> list[dict]:
    """チャンク本文に現れる knowledge_graph 要素からサジェスト候補を作る。"""
    graph = _json_obj(knowledge_graph)
    concepts = graph.get("concepts", []) if isinstance(graph.get("concepts", []), list) else []
    relationships = (
        graph.get("relationships", [])
        if isinstance(graph.get("relationships", []), list)
        else []
    )

    concept_by_id: dict[str, dict] = {}
    mentions: list[dict] = []

    for c in concepts:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or c.get("name") or "").strip()
        name = str(c.get("name") or cid).strip()
        if not cid or not name:
            continue
        concept_by_id[cid] = c
        offsets = _find_text_offsets(text, name)
        if not offsets:
            continue
        importance = 0.9 if c.get("type") in ("definition", "theorem", "method") else 0.75
        mentions.append({
            "element_id": cid,
            "element_type": "concept",
            "label": name,
            "surface_text": name,
            "importance_score": importance,
            "offsets": offsets,
        })

    mentioned_ids = {m["element_id"] for m in mentions if m["element_type"] == "concept"}
    for rel in relationships:
        if not isinstance(rel, dict):
            continue
        source = str(rel.get("source") or "").strip()
        target = str(rel.get("target") or "").strip()
        relation = str(rel.get("relation") or "RELATED_TO").strip()
        if not source or not target:
            continue
        source_name = str(concept_by_id.get(source, {}).get("name") or source)
        target_name = str(concept_by_id.get(target, {}).get("name") or target)
        source_seen = source in mentioned_ids or bool(_find_text_offsets(text, source_name))
        target_seen = target in mentioned_ids or bool(_find_text_offsets(text, target_name))
        if not (source_seen and target_seen):
            continue
        mentions.append({
            "element_id": f"{source}:{relation}:{target}",
            "element_type": "relationship",
            "label": f"{source_name} と {target_name} の関係",
            "surface_text": f"{source_name} / {target_name}",
            "importance_score": 0.82,
            "offsets": [],
        })

    for f in formulas[:3]:
        formula_id = str(f.get("id") or "").strip() if isinstance(f, dict) else ""
        latex = str(f.get("latex") or "").strip() if isinstance(f, dict) else ""
        if not formula_id and not latex:
            continue
        mentions.append({
            "element_id": formula_id or f"formula:{len(mentions)}",
            "element_type": "formula",
            "label": "この数式",
            "surface_text": formula_id or latex[:60],
            "importance_score": 0.7,
            "offsets": _find_text_offsets(text, formula_id) if formula_id else [],
        })

    meta = _json_obj(source_metadata)
    for ref in meta.get("tex_refs", []) if isinstance(meta.get("tex_refs"), list) else []:
        if not isinstance(ref, dict):
            continue
        key = str(ref.get("key") or "").strip()
        if not key:
            continue
        mentions.append({
            "element_id": f"ref:{key}",
            "element_type": "reference",
            "label": f"参照 {key}",
            "surface_text": key,
            "importance_score": 0.68,
            "offsets": _find_text_offsets(text, key),
        })

    for citation in meta.get("tex_citations", []) if isinstance(meta.get("tex_citations"), list) else []:
        if not isinstance(citation, dict):
            continue
        key = str(citation.get("key") or "").strip()
        if not key:
            continue
        bib = citation.get("bib") if isinstance(citation.get("bib"), dict) else {}
        label = _citation_label(key, bib)
        mentions.append({
            "element_id": f"bib:{key}",
            "element_type": "citation",
            "label": label,
            "surface_text": key,
            "importance_score": 0.66,
            "offsets": _find_text_offsets(text, key),
        })

    mentions.sort(key=lambda m: m.get("importance_score", 0), reverse=True)
    deduped: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for mention in mentions:
        key = (mention["element_type"], mention["element_id"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(mention)
        if len(deduped) >= 6:
            break
    return deduped


def _get_or_create_chunk_graph_mentions(
    session,
    chunk_id: str,
    material_id: str,
    text: str,
    knowledge_graph: object,
    formulas: list[dict],
    source_metadata: object | None = None,
) -> list[dict]:
    rows = session.execute(
        sa_text("""
            SELECT element_id, element_type, surface_text, importance_score, offsets
            FROM chunk_graph_mentions
            WHERE chunk_id = CAST(:chunk_id AS uuid)
            ORDER BY importance_score DESC, created_at ASC
            LIMIT 6
        """),
        {"chunk_id": chunk_id},
    ).fetchall()
    if rows:
        return [
            {
                "element_id": row[0],
                "element_type": row[1],
                "label": row[2] or row[0],
                "surface_text": row[2] or "",
                "importance_score": float(row[3]),
                "offsets": row[4] if isinstance(row[4], list) else [],
            }
            for row in rows
        ]

    mentions = _derive_graph_mentions(text, knowledge_graph, formulas, source_metadata)
    for mention in mentions:
        session.execute(
            sa_text("""
                INSERT INTO chunk_graph_mentions (
                    chunk_id, material_id, element_id, element_type,
                    surface_text, importance_score, offsets
                )
                VALUES (
                    CAST(:chunk_id AS uuid), :material_id, :element_id, :element_type,
                    :surface_text, :importance_score, CAST(:offsets AS jsonb)
                )
                ON CONFLICT (chunk_id, element_id, element_type) DO NOTHING
            """),
            {
                "chunk_id": chunk_id,
                "material_id": material_id,
                "element_id": mention["element_id"],
                "element_type": mention["element_type"],
                "surface_text": mention.get("label") or mention.get("surface_text") or "",
                "importance_score": mention.get("importance_score", 0.5),
                "offsets": json.dumps(mention.get("offsets", []), ensure_ascii=False),
            },
        )
    if mentions:
        session.commit()
    return mentions


def _citation_label(key: str, bib: dict) -> str:
    title = str(bib.get("title") or "").strip()
    author = str(bib.get("author") or "").strip()
    year = str(bib.get("year") or "").strip()
    if author and year:
        first_author = author.split(" and ")[0].strip()
        return f"{first_author} ({year})"
    if title:
        return title[:80]
    return f"引用 {key}"


def _format_citation_description(key: str, bib: dict) -> str:
    if not bib:
        return f"TeX ソース内の引用です。BibTeX キー: {key}"
    parts = []
    title = str(bib.get("title") or "").strip()
    author = str(bib.get("author") or "").strip()
    year = str(bib.get("year") or "").strip()
    journal = str(bib.get("journal") or bib.get("booktitle") or "").strip()
    doi = str(bib.get("doi") or "").strip()
    arxiv = str(bib.get("eprint") or bib.get("archiveprefix") or "").strip()
    if title:
        parts.append(f"題名: {title}")
    if author:
        parts.append(f"著者: {author}")
    if year:
        parts.append(f"年: {year}")
    if journal:
        parts.append(f"掲載先: {journal}")
    if doi:
        parts.append(f"DOI: {doi}")
    if arxiv:
        parts.append(f"arXiv/eprint: {arxiv}")
    parts.append(f"BibTeX キー: {key}")
    return "\n".join(parts)


def get_course_chunks_ordered(course_data: dict) -> list[dict]:
    """コースのソース教材からチャンクをchunk_index順に全件取得する。

    lecture_studio._get_course_chunks と同じロジックで、学習ナビゲーション専用。
    N番目のトピックにはこのリストのN番目のチャンクをそのまま表示する。
    テキストは display_text（音声原稿用スクリプト）を優先し、旧フォーマットは
    normalize_to_placeholder_format で [[FORMULA_N]] 形式に正規化する。
    """
    material_ids = course_source_material_ids(course_data)

    if not material_ids:
        return []

    try:
        session = _pg_session()
        try:
            placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
            params: dict = {f"mid_{i}": mid for i, mid in enumerate(material_ids)}
            rows = session.execute(
                sa_text(f"""
                    SELECT c.id, c.chunk_index, c.text, c.display_text, c.formulas,
                           c.chapter, c.section, c.material_id, d.knowledge_graph,
                           c.source_metadata
                    FROM chunks c
                    LEFT JOIN documents d ON c.document_id = d.id
                    WHERE c.material_id IN ({placeholders})
                      AND c.text IS NOT NULL AND c.text != ''
                    ORDER BY c.chunk_index ASC
                """),
                params,
            ).fetchall()
            result = []
            for row in rows:
                raw_text = row[3] or row[2] or ""  # display_text → text
                raw_formulas = row[4] if row[4] else []
                text, formulas = _normalize_formulas(raw_text, raw_formulas)
                chunk_id = str(row[0])
                material_id = row[7] or ""
                result.append({
                    "id": chunk_id,
                    "chunk_index": row[1],
                    "text": text,
                    "formulas": formulas,
                    "chapter": row[5],
                    "section": row[6],
                    "material_id": material_id,
                    "graph_mentions": _get_or_create_chunk_graph_mentions(
                        session, chunk_id, material_id, text, row[8], formulas, row[9],
                    ),
                })
            return result
        finally:
            session.close()
    except Exception as exc:
        logger.warning("get_course_chunks_ordered failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Progress calculation
# ---------------------------------------------------------------------------


def calculate_progress(user_id: str, course_id: str, course_data: dict) -> dict:
    """コースデータとチャット履歴から進捗を計算する。"""
    topics = course_topics(course_data)
    concepts = course_data.get("concepts", [])

    learning = sum(1 for c in concepts if c.get("status") == "learning")

    # Issue #145: 個人誤解は personal_graph から取得（マスターデータには含まれない）
    # 是正 F5: 数に入れるのは**本人が確定した**もの（confirmed）だけ。AI が訂正を提案した
    # だけの候補を「訂正された誤解」として数えない（原則1: AI は候補まで）。
    personal = get_personal_layer(user_id, course_id)
    by_topic = personal.get("misconceptions_by_topic", {}) or {}
    total_misconceptions = sum(
        1
        for entries in by_topic.values()
        for entry in (entries or [])
        if isinstance(entry, dict)
        and entry.get("status") == personal_graph_data.MISCONCEPTION_STATUS_CONFIRMED
    )

    sessions_list = []
    # IK-0416: コースのソース論文に直付けした議論（``_doc:{document_id}``。コース外の
    # 会話コンテキスト）も、その論文の題名付きでこのコースの履歴に並べる。
    from core.discuss.context import document_context_id, parse_document_context

    doc_context_ids: list[str] = []
    try:
        for doc_id in sorted(list_course_source_document_ids(course_data)):
            if str(doc_id or "").strip():
                doc_context_ids.append(document_context_id(str(doc_id)))
    except Exception:  # noqa: BLE001 — 直付け議論が引けないだけでコースの履歴は出す
        logger.warning("calculate_progress: course source documents unavailable", exc_info=True)
        doc_context_ids = []
    doc_titles: dict[str, str] = {}
    pg_session = _pg_session()
    try:
        records = pg_session.execute(
            sa_text("""
                SELECT topic_id, history, updated_at, course_id
                FROM learning_chat_history
                WHERE user_id = CAST(:user_id AS uuid)
                  AND (course_id = :course_id OR course_id = ANY(:doc_context_ids))
                ORDER BY updated_at DESC
                LIMIT 10
            """),
            {
                "user_id": user_id,
                "course_id": course_id,
                "doc_context_ids": doc_context_ids,
            },
        ).fetchall()
        doc_ids_in_rows = sorted({
            parse_document_context(r[3]) for r in records
            if len(r) > 3 and parse_document_context(r[3])
        })
        if doc_ids_in_rows:
            title_rows = pg_session.execute(
                sa_text("""
                    SELECT id::text, COALESCE(NULLIF(title, ''), NULLIF(filename, ''), '')
                    FROM documents WHERE id::text = ANY(:ids)
                """),
                {"ids": doc_ids_in_rows},
            ).fetchall()
            doc_titles = {str(t[0]): str(t[1] or "") for t in title_rows}
    finally:
        pg_session.close()

    for r in records:
        topic_id_val = r[0]
        history = r[1] if isinstance(r[1], list) else []
        row_course_id = r[3] if len(r) > 3 else course_id

        topic_name = _progress_session_topic_label(
            topics, row_course_id, topic_id_val, doc_titles
        )

        msg_count = len(history)
        duration_min = max(5, msg_count * 2)

        sessions_list.append({
            "date": learner_date_label(r[2]) or "---",
            "topic": topic_name,
            "duration": f"{duration_min}分",
        })

    completion = get_course_completion(user_id, course_id, course_data)

    return {
        "learning_concepts": learning,
        "misconceptions": total_misconceptions,
        "sessions": sessions_list[:5],
        "completed_topic_ids": completion["completed_topic_ids"],
        "course_completed": completion["course_completed"],
    }


def _progress_session_topic_label(
    topics: list, row_course_id, topic_id_val, doc_titles: dict[str, str]
) -> str:
    """進捗の学習履歴1行の見出し（IK-0416）。内部 id を学習者に出さない。

    順に: 実在トピックの題名 → 予約疑似トピック（``_discussion``）の表示名
    （``core.topic_labels`` が正本・直付け議論なら「論文との議論（コース外）」）に
    論文の題名を添える → 見つからなければ予約語でない topic_id をそのまま（旧挙動）。
    """
    from core.discuss.context import parse_document_context
    from core.topic_labels import reserved_topic_label

    for t in topics or []:
        if isinstance(t, dict) and t.get("id") == topic_id_val:
            return str(t.get("title") or topic_id_val or "")
    reserved = reserved_topic_label(row_course_id, topic_id_val)
    if reserved:
        doc_id = parse_document_context(row_course_id)
        title = doc_titles.get(str(doc_id or ""), "") if doc_id else ""
        return f"{reserved}: {title}" if title else reserved
    return str(topic_id_val or "")


def learner_date_label(value) -> str:
    """学習者向けの日付表示「M/D」を日本時間（JST, UTC+9）で作る（IK-0416）。

    DB の timestamptz は UTC で返るため、そのまま月日を取ると日本の朝の学習が前日に
    見える。JST は夏時間が無いので固定オフセットで変換する（新しい env は足さない）。
    naive datetime は UTC とみなす。取れなければ空文字。
    """
    from core.learner_time import to_learner_local

    local = to_learner_local(value)
    if local is None:
        return ""
    return f"{local.month}/{local.day}"


# 2026-09-05: `calculate_streak`（連続学習日数）を撤去した。理解サイクルの不変条項
# UC4「セッション間は何もしない — 督促・連続日数・未消化バッジ・忘却曲線を作らない」に
# 正面から反する計器で、学習者の画面（トップバー・学習サマリ）にだけ出ていた。
# 学習者向けの数値表示なので DTO（schemas.LearningProgress.streak_days）ごと落としている。
# 再導入するときは UC4 の裁定からやり直すこと。


# ---------------------------------------------------------------------------
# Prerequisites check (Adaptive Routing)
# ---------------------------------------------------------------------------

# 2026-09-10（是正 F4 / 六つのレンズ レンズ6 提案6）: 前提知識の習得判定から
# **「そのトピックにチャット履歴があるか」という接触の痕跡を外した**。質問した・開いた
# ことは理解の根拠にならず、履歴からの自動スキップは AI が学習者の状態を暗黙に推定する
# 沈黙適応（UC5 / §3.6）そのものだった。判定の根拠は**本人への明示的な問い**とその答え
# （逆質問 → 「はい、理解しています」）だけに寄せ、その答えを
# ``learning_states.progress_data.acknowledged_prerequisites`` に記帳することで
# 同じ前提を何度も問い返さない（migration 不要・JSONB の正本スキーマ流儀）。
PROGRESS_ACKNOWLEDGED_PREREQUISITES_KEY = "acknowledged_prerequisites"

# 本人の明示的な肯定だけを記帳の根拠にする（否定形を含む発話は記帳しない）。
# 「理解できない」「理解していません」のような発話は従来どおり介入を抑止するだけで、
# 恒久的な「理解している」の記録にはしない。
_PREREQ_ACK_PHRASES = (
    "はい、理解しています",
    "理解しています",
    "理解している",
    "理解済み",
    "わかっています",
    "分かっています",
    "知っています",
    "学習済み",
)
_PREREQ_ACK_NEGATIONS = ("ない", "ません", "無い", "不安")
#: IK-0424: 英語で答えた受講者の「理解している」（逆質問に英語で答えた往復が記帳されず、
#: 同じ逆質問が後で戻っていた）。小文字化した発話に語として含まれるかで見る。
_PREREQ_ACK_PHRASES_EN = (
    "i understand",
    "i think i understand",
    "i already understand",
    "i know that",
    "i know this",
    "i know it",
    "i already know",
    "i'm familiar with",
    "i am familiar with",
    "understood",
)
#: 英語の否定形（含むなら記帳しない。``n't`` は don't / haven't / isn't 等を覆う）。
_PREREQ_ACK_NEGATIONS_EN_RE = re.compile(
    r"n't\b|n’t\b|\b(?:no|not|never|cannot|dont|please explain)\b"
)


#: IK-0469: 逆質問への「はい、〜は読みました／学びました」。完了形の動詞だけでは
#: 「私は…と読みました。合っていますか？」（解釈の表明）と区別できないので、発話が
#: 肯定の返事で**始まる**ときだけ認める（否定形を含む発話は従来どおり記帳しない）。
_PREREQ_ACK_AFFIRMATIVE_LEADS = ("はい", "ええ", "うん", "yes", "yeah", "yep")
_PREREQ_ACK_COMPLETION_PHRASES = (
    "読みました", "読んでいます", "読みます", "学びました", "学んでいます", "学習しました",
    "勉強しました", "習いました", "理解しました", "わかります", "分かります", "大丈夫です",
)
#: IK-0469: 英語の「読んだ・学んだ」（``i read`` は現在形とも読めるので肯定の返事で始まる
#: ときだけ。完了形 ``i have read`` / ``i've studied`` などは単独でも認める）。
_PREREQ_ACK_PHRASES_EN_PERFECT = (
    "i have read", "i've read", "i have studied", "i've studied", "i have learned",
    "i've learned", "i have learnt", "i've learnt", "i already read", "i already studied",
)
_PREREQ_ACK_PHRASES_EN_AFTER_YES = ("i read", "i studied", "i learned", "i learnt", "i know")


def normalize_prerequisite_name(name: str) -> str:
    """前提知識名の突合キー（小文字化 + 前後空白除去）。表記の正本は元の文字列。"""
    return (name or "").strip().casefold()


def _is_explicit_prerequisite_acknowledgement(message: str) -> bool:
    """本人が「この前提は理解している」と明示的に答えた発話か（否定形は除外）。"""
    msg = (message or "").strip()
    if not msg:
        return False
    if any(neg in msg for neg in _PREREQ_ACK_NEGATIONS):
        return False
    if any(phrase in msg for phrase in _PREREQ_ACK_PHRASES):
        return True
    lowered = msg.casefold()
    affirmative_lead = any(
        re.match(re.escape(lead) + r"(?![a-z])", lowered) for lead in _PREREQ_ACK_AFFIRMATIVE_LEADS
    )
    if affirmative_lead and any(phrase in msg for phrase in _PREREQ_ACK_COMPLETION_PHRASES):
        return True
    if _PREREQ_ACK_NEGATIONS_EN_RE.search(lowered):
        return False
    en_phrases = _PREREQ_ACK_PHRASES_EN + _PREREQ_ACK_PHRASES_EN_PERFECT + (
        _PREREQ_ACK_PHRASES_EN_AFTER_YES if affirmative_lead else ()
    )
    return any(
        re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", lowered)
        for phrase in en_phrases
    )


def prerequisite_topic_key(topic_id: str) -> str:
    """topic_id で結ばれた前提の記帳キー（IK-0469。名前のキーと並べて持つ追加の鍵）。"""
    return f"topic:{str(topic_id or '').strip()}"


def get_acknowledged_prerequisites(user_id: str, course_id: str) -> set[str]:
    """本人が「理解している」と明示的に答えた前提知識の正規化名集合（読み取り専用）。"""
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT progress_data FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()
    finally:
        session.close()

    progress_raw = row[0] if row and row[0] is not None else {}
    progress = progress_raw if isinstance(progress_raw, dict) else json.loads(progress_raw)
    acknowledged = progress.get(PROGRESS_ACKNOWLEDGED_PREREQUISITES_KEY) or {}
    if not isinstance(acknowledged, dict):
        return set()
    return {normalize_prerequisite_name(k) for k in acknowledged.keys() if str(k).strip()}


PROGRESS_PREREQUISITE_GATES_PRESENTED_KEY = "prerequisite_gates_presented"


def get_prerequisite_gate_presented(user_id: str, course_id: str, topic_key: str) -> bool:
    """このトピックの前提確認を本人に既に一度提示したか（読み取り専用・TRIAGE14）。

    「提示した」という事実の記録であって、理解度・能力の推定ではない（UC5）。
    読めないときは False（従来どおり1回は提示される側に倒す）。
    """
    key = str(topic_key or "").strip()
    if not key:
        return False
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT progress_data FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()
    finally:
        session.close()
    progress_raw = row[0] if row and row[0] is not None else {}
    progress = progress_raw if isinstance(progress_raw, dict) else json.loads(progress_raw)
    presented = progress.get(PROGRESS_PREREQUISITE_GATES_PRESENTED_KEY) or {}
    return isinstance(presented, dict) and key in presented


def record_prerequisite_gate_presented(user_id: str, course_id: str, topic_key: str) -> None:
    """前提確認をこのトピックで提示した事実を記帳する（upsert のみ・既存値は上書きしない, P4）。"""
    key = str(topic_key or "").strip()
    if not key:
        return
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO learning_states (id, user_id, course_id)
                VALUES (gen_random_uuid(), CAST(:user_id AS uuid), :course_id)
                ON CONFLICT (user_id, course_id) DO NOTHING
            """),
            {"user_id": user_id, "course_id": course_id},
        )
        row = session.execute(
            sa_text("""
                SELECT progress_data FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()
        progress_raw = row[0] if row and row[0] is not None else {}
        progress = progress_raw if isinstance(progress_raw, dict) else json.loads(progress_raw)
        presented_raw = progress.get(PROGRESS_PREREQUISITE_GATES_PRESENTED_KEY) or {}
        presented = dict(presented_raw) if isinstance(presented_raw, dict) else {}
        if key in presented:
            return
        presented[key] = now_iso
        progress[PROGRESS_PREREQUISITE_GATES_PRESENTED_KEY] = presented
        session.execute(
            sa_text("""
                UPDATE learning_states
                SET progress_data = CAST(:progress AS jsonb),
                    updated_at = now()
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
            """),
            {
                "user_id": user_id,
                "course_id": course_id,
                "progress": json.dumps(progress, ensure_ascii=False),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def record_prerequisite_acknowledgement(
    user_id: str,
    course_id: str,
    prerequisite_names: list[str],
) -> None:
    """本人の明示的な「理解している」を記帳する（既存の記録は上書きしない, P4）。

    `learning_states.progress_data.acknowledged_prerequisites`（正規化名 → ISO8601 UTC）
    への upsert のみ。行が無ければ record_topic_check_pass と同じパターンで作る。
    書き込みに失敗しても会話は止めない（呼び出し側で例外は握る）。
    """
    names = [n for n in (prerequisite_names or []) if (n or "").strip()]
    if not names:
        return
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO learning_states (id, user_id, course_id)
                VALUES (gen_random_uuid(), CAST(:user_id AS uuid), :course_id)
                ON CONFLICT (user_id, course_id) DO NOTHING
            """),
            {"user_id": user_id, "course_id": course_id},
        )
        row = session.execute(
            sa_text("""
                SELECT progress_data FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()
        progress_raw = row[0] if row and row[0] is not None else {}
        progress = progress_raw if isinstance(progress_raw, dict) else json.loads(progress_raw)
        acknowledged_raw = progress.get(PROGRESS_ACKNOWLEDGED_PREREQUISITES_KEY) or {}
        acknowledged = dict(acknowledged_raw) if isinstance(acknowledged_raw, dict) else {}
        for name in names:
            key = normalize_prerequisite_name(name)
            if key and key not in acknowledged:
                acknowledged[key] = now_iso
        progress[PROGRESS_ACKNOWLEDGED_PREREQUISITES_KEY] = acknowledged

        session.execute(
            sa_text("""
                UPDATE learning_states
                SET progress_data = CAST(:progress AS jsonb),
                    updated_at = now()
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
            """),
            {
                "user_id": user_id,
                "course_id": course_id,
                "progress": json.dumps(progress, ensure_ascii=False),
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_prerequisites(
    user_id: str,
    course_id: str,
    course_data: dict,
    topic_title: str,
    user_message: str,
) -> dict | None:
    """コースデータの prerequisites フィールドを基に前提知識を確認し、未習得なら介入情報を返す。

    習得の判定に使うのは**本人の明示的な答えだけ**（`acknowledged_prerequisites`）。
    チャット履歴の有無（＝接触の痕跡）は使わない（2026-09-10 是正 F4）。

    Returns
    -------
    dict | None
        未習得の前提知識がある場合は ``{"message", "first_prerequisite", "unlearned"}``。
        介入不要なら ``None``。選択肢ボタン（はい/いいえ）は呼び出し側（ルート）が
        構造化 ``next_actions`` として組み立てるため、ここでは本文のみを返す。
    """
    skip_keywords = ["理解", "わかります", "わかっています", "知っています", "できます", "学習済み"]

    try:
        current_topic = None
        for t in course_topics(course_data):
            if t.get("title") == topic_title or t.get("id") == topic_title:
                current_topic = t
                break

        if not current_topic:
            return None

        prereqs = current_topic.get("prerequisites", [])
        if not prereqs:
            return None

        # 学ぶ単位の一級化 P2-4（learning_units_design.md §6.4）: 前提要素に
        # `topic_id` があれば同コース topic を引き、**表示名は現在の題名**を使う
        # （題名を変えても接続が切れない）。判定材料（記帳キー）は従来どおり
        # 前提の**名前**のままで互換を保つ（LU1: 既存キーの意味を変えない）。
        topics_by_id = {
            str(t.get("id")): t for t in course_topics(course_data) if t.get("id")
        }
        # P2-R12: 表示名は**要素単位**で持つ（``名前 -> 表示名`` の dict だと、同じ
        # 名前で別の topic_id を指す前提が2つあるとき後勝ちで片方の題名が消える。
        # 記帳キー（名前）が重複していても、要素ごとの対応は失わない）。
        prereq_entries: list[tuple[str, str]] = []  # (記帳・突合キー, 表示名)
        # IK-0469: topic_id で結ばれた前提は、名前のほかに ``topic:{id}`` の鍵も記帳・突合する
        # （同じトピックを別の名前で前提にする別トピックでも、本人の「理解している」を守る）。
        prereq_topic_keys: dict[str, str] = {}
        for prereq in prereqs:
            if isinstance(prereq, dict):
                prereq_name = str(prereq.get("name") or "").strip()
                prereq_topic_id = str(prereq.get("topic_id") or "").strip()
            else:
                prereq_name = str(prereq).strip()
                prereq_topic_id = ""
            display = prereq_name
            linked = topics_by_id.get(prereq_topic_id) if prereq_topic_id else None
            if linked:
                linked_title = str(linked.get("title") or "").strip()
                if linked_title:
                    display = linked_title
            if not prereq_name:
                prereq_name = display  # topic_id だけの要素も記帳キーを持てるようにする
            if not prereq_name:
                continue
            prereq_entries.append((prereq_name, display or prereq_name))
            if prereq_topic_id:
                prereq_topic_keys[prereq_name] = prerequisite_topic_key(prereq_topic_id)

        if not prereq_entries:
            return None

        prereq_names = [name for name, _display in prereq_entries]

        # 発話中の言及判定は「元の名前」と「現在の題名」の両方で見る（表示を変えた
        # だけで説明要求が拾えなくなるのを防ぐ）。
        mention_names = set(prereq_names) | {display for _name, display in prereq_entries}

        # 本人の明示的な肯定は「この前提は理解している」の確定として記帳し、以後
        # 同じ前提では問い返さない（同一セッション内のループ抑止も、督促でも推定でも
        # なくこの記帳だけを根拠にする）。記帳に失敗しても会話は止めない。
        if _is_explicit_prerequisite_acknowledgement(user_message):
            try:
                record_prerequisite_acknowledgement(
                    user_id, course_id,
                    prereq_names
                    + [display for _name, display in prereq_entries if display not in prereq_names]
                    + list(prereq_topic_keys.values()),
                )
            except Exception:
                logger.warning("Failed to record prerequisite acknowledgement", exc_info=True)
            return None
        # 否定形を含む「理解できない」等はゲートを挟まないだけ（記帳はしない）。
        if any(kw in user_message for kw in skip_keywords):
            return None

        explanation_keywords = ["教えて", "説明", "詳しく", "知りたい", "わからない", "分からない"]
        if any(name in user_message for name in mention_names) and any(
            kw in user_message for kw in explanation_keywords
        ):
            return None

        acknowledged = get_acknowledged_prerequisites(user_id, course_id)
        # IK-0398: 前提が同コースのトピック（topic_id で結ばれる、または題名が一致する）で、
        # 本人がそのトピックを確認問題で完了しているなら、その前提は聞き直さない
        # （本人の明示的な確認の記録 = 完了も、接触の痕跡ではなく本人の判断に基づく）。
        # 記帳キーは変えない（読み時の判定だけ）。完了の取得に失敗しても会話は止めない。
        try:
            completed_ids = set(
                get_course_completion(user_id, course_id, course_data).get("completed_topic_ids") or []
            )
        except Exception:
            logger.warning("Failed to read course completion for prerequisites", exc_info=True)
            completed_ids = set()
        completed_titles = {
            normalize_prerequisite_name(str(t.get("title") or ""))
            for t in course_topics(course_data)
            if str(t.get("id") or "") in completed_ids and t.get("title")
        }
        completed_linked: set[str] = set()
        for prereq in prereqs:
            if isinstance(prereq, dict) and str(prereq.get("topic_id") or "").strip() in completed_ids:
                completed_linked.add(str(prereq.get("name") or "").strip())

        unlearned: list[str] = []
        for prereq_name, display in prereq_entries:
            if (
                normalize_prerequisite_name(prereq_name) in acknowledged
                or normalize_prerequisite_name(display) in acknowledged
                or (
                    prereq_name in prereq_topic_keys
                    and normalize_prerequisite_name(prereq_topic_keys[prereq_name]) in acknowledged
                )
            ):
                continue
            if (
                prereq_name in completed_linked
                or normalize_prerequisite_name(prereq_name) in completed_titles
                or normalize_prerequisite_name(display) in completed_titles
            ):
                continue
            if display not in unlearned:  # 表示の重複は並べない（順序は保存順）
                unlearned.append(display)

        if not unlearned:
            return None

        prereq_list = "、".join(unlearned[:3])
        first_prereq = unlearned[0]
        message = (
            f"「{topic_title}」を理解するには、まず以下の前提知識を押さえる必要があります：\n\n"
            f"**{prereq_list}**\n\n"
            f"この前提知識を理解していますか？\n"
            f"理解している場合は、その前提で「{topic_title}」の説明に進みます。"
            f"理解できていない場合は、まず「{first_prereq}」から説明します。\n\n"
            f"（下の選択肢から進め方を選んでください。）"
        )
        return {
            "message": message,
            "first_prerequisite": first_prereq,
            "unlearned": unlearned,
        }
    except Exception:
        logger.warning("Prerequisite check failed, continuing without intervention", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# Chat history persistence
# ---------------------------------------------------------------------------


def persist_chat_history(
    user_id: str,
    course_id: str,
    topic_id: str,
    history: list[dict],
    user_message: str,
    assistant_answer: str,
    user_message_id: str | None = None,
    assistant_message_id: str | None = None,
    assistant_meta: dict | None = None,
) -> dict:
    """チャット履歴を PostgreSQL に永続化し、付与したメッセージ id を返す。

    各メッセージに安定した ``id`` を焼き込む。これを interest_traces にも記録することで、
    「この問いに戻る」を同じ問いの再送信ではなく該当往復（元の Q/A）へのジャンプに使える。
    id は best-effort で、永続化に失敗しても返す（呼び出し側の in-memory 状態と一致させる）。

    ``assistant_meta`` は assistant メッセージに焼き込む描画メタ（``sources`` /
    ``overall_tier`` / ``content_grounding`` / ``manual_citations`` 等）。履歴復元後も
    本文中の ``[出典N]`` を出典チップに変換できるようにするためのもので、値が空のキーは
    保存しない（既存行にキーが無いのと同じ扱いにし、履歴 JSONB を無駄に太らせない）。
    ``role`` / ``content`` / ``id`` は上書きさせない。
    """
    user_message_id = user_message_id or str(uuid.uuid4())
    assistant_message_id = assistant_message_id or str(uuid.uuid4())
    assistant_entry: dict = {
        "role": "assistant", "content": assistant_answer, "id": assistant_message_id,
    }
    for key, value in (assistant_meta or {}).items():
        if key in ("role", "content", "id") or value in (None, "", [], {}):
            continue
        assistant_entry[key] = value
    updated_history = history + [
        {"role": "user", "content": user_message, "id": user_message_id},
        assistant_entry,
    ]
    try:
        session = _pg_session()
        try:
            session.execute(
                sa_text("""
                    INSERT INTO learning_chat_history (user_id, course_id, topic_id, history, updated_at)
                    VALUES (CAST(:user_id AS uuid), :course_id, :topic_id, CAST(:history AS jsonb), now())
                    ON CONFLICT (user_id, course_id, topic_id)
                    DO UPDATE SET history = CAST(:history AS jsonb), updated_at = now()
                """),
                {
                    "user_id": user_id,
                    "course_id": course_id,
                    "topic_id": topic_id,
                    "history": json.dumps(updated_history, ensure_ascii=False),
                },
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    except Exception:
        logger.exception(
            "Failed to persist learning chat for user=%s topic=%s",
            user_id, topic_id,
        )
    return {
        "user_message_id": user_message_id,
        "assistant_message_id": assistant_message_id,
    }


def load_stored_chat_history(user_id: str, course_id: str, topic_id: str) -> list[dict]:
    """サーバが保存している (user, course, topic) の会話履歴を読む（IK-0432・読み取り専用）。

    出典番号を会話の中で安定させるために、保存済み assistant メッセージの ``sources``
    （``persist_chat_history`` の ``assistant_meta``）を引く。クライアントが履歴を
    ``{role, content}`` だけで送り返しても、番号の対応を失わないための読み出し。
    失敗・行なし・形の崩れは空リスト（fail-soft — 会話を止めない）。
    """
    try:
        session = _pg_session()
        try:
            record = session.execute(
                sa_text("""
                    SELECT history FROM learning_chat_history
                    WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id AND topic_id = :topic_id
                    LIMIT 1
                """),
                {"user_id": user_id, "course_id": course_id, "topic_id": topic_id},
            ).fetchone()
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 番号の安定化は補助。読めなければ従来の連番に倒れる。
        logger.debug("load_stored_chat_history failed for topic=%s", topic_id, exc_info=True)
        return []
    if not record:
        return []
    history = record[0]
    if not isinstance(history, list):
        return []
    return [m for m in history if isinstance(m, dict)]


def previous_cited_document_ids(user_id: str, course_id: str, topic_id: str) -> list[str]:
    """保存済みの会話で直前の回答が引用した論文（焦点論文の「直前の引用」段の入力）。

    正本設計書 ``docs/features/focus_document_design.md``（FD1）。直前の assistant ターンの
    ``sources``（本文で引用していない ``cited: False`` は除く）を引用順に見て、保存時に
    焼き込んだ ``document_id`` を使う。旧履歴で ``document_id`` を持たない出典だけ、
    チャンク id から1回の SQL で解決する。読み取り専用・失敗は空リスト（fail-soft）。
    スコープとの積は呼び出し側（``core.focus_document.resolve_focus_document``）が取る。
    """
    history = load_stored_chat_history(user_id, course_id, topic_id)
    turn = next(
        (m for m in reversed(history) if isinstance(m, dict) and m.get("role") == "assistant"),
        None,
    )
    if not turn:
        return []
    ordered: list[str] = []
    missing_chunks: list[str] = []
    slots: list[tuple[str, str]] = []  # (document_id or "", chunk_id)
    for source in turn.get("sources") or []:
        if not isinstance(source, dict) or source.get("cited") is False:
            continue
        document_id = str(source.get("document_id") or "").strip()
        chunk_id = str(source.get("chunk_id") or "").strip()
        slots.append((document_id, chunk_id))
        if not document_id and chunk_id:
            missing_chunks.append(chunk_id)
    resolved: dict[str, str] = {}
    if missing_chunks:
        try:
            session = _pg_session()
            try:
                rows = session.execute(
                    sa_text("""
                        SELECT id::text, document_id::text FROM chunks
                        WHERE id::text = ANY(:ids) AND document_id IS NOT NULL
                    """),
                    {"ids": missing_chunks[:50]},
                ).fetchall()
            finally:
                session.close()
            resolved = {str(r[0]): str(r[1]) for r in rows if r and r[1]}
        except Exception:  # noqa: BLE001 — 焦点は補助。読めなければ段を空にする。
            logger.debug("previous_cited_document_ids: chunk resolution failed", exc_info=True)
    for document_id, chunk_id in slots:
        value = document_id or resolved.get(chunk_id, "")
        if value and value not in ordered:
            ordered.append(value)
    return ordered


def learner_focus_document(
    current_user: dict,
    course_data: dict,
    course_id: str,
    topic_id: str | None,
    *,
    explicit_document_id: "str | None" = None,
    allowed_document_ids: "set[str] | list[str] | None" = None,
    opening_document_id: "str | None" = None,
) -> FocusDocument:
    """学習者の非チャット操作（記号・要素文脈・部品文脈・降下路・前提の説明）の焦点論文。

    正本は ``core.focus_document.resolve_focus_document``（FD1）。スコープは既定で
    コースの sources（``allowed_document_ids`` で差し替え可・広げない = FD2）。段の入力:
    明示（タップ位置の論文など）→ 表示中トピックの論文 → 保存済みの会話で直前の回答が
    引用した論文（**``_discussion`` の議論のときだけ** — 通常のトピックでは使わない
    FD-note 2）→ 画面で選んだ論文（``opening_document_id``。チャット内の前提の説明が
    ``screen_context.selection.document_id`` を渡す）。直前の引用は上位の段が空のときだけ
    読む（保存済み履歴の読み出しを必要な操作に限る）。
    """
    allowed = (
        set(allowed_document_ids)
        if allowed_document_ids is not None
        else set(list_course_source_document_ids(course_data))
    )
    tid = str(topic_id or "").strip()
    topic = find_course_topic(course_data, tid) if tid and tid != "_discussion" else None
    topic_docs = topic_source_document_ids(topic) if isinstance(topic, dict) else set()
    previous: list[str] = []
    explicit_inside = bool(explicit_document_id) and str(explicit_document_id) in allowed
    # FD-note 2: 直前の引用の段は議論（``_discussion``）だけ。通常のトピックで束ねる論文が
    # スコープに無いときに前回引用した論文へ張り付かせない。
    if tid == "_discussion" and not explicit_inside and not (topic_docs & allowed):
        try:
            previous = previous_cited_document_ids(current_user["id"], course_id, tid)
        except Exception:  # noqa: BLE001 — 焦点は補助（段を空にする）
            logger.debug("learner focus: previous citation unavailable", exc_info=True)
            previous = []
    return resolve_focus_document(
        allowed_document_ids=allowed,
        explicit_document_id=explicit_document_id,
        topic_document_ids=topic_docs,
        previous_cited_document_ids=previous,
        opening_document_id=opening_document_id,
    )


def _split_history_at(history: list, from_message_id: str):
    """``history`` を ``from_message_id`` の位置で分割する（純粋関数・DB非依存）。

    Returns ``(truncated, removed, removed_ids)``。id が見つからなければ ``(None, None, None)``。
    truncate_chat_and_supersede から切り出し、単体テスト可能にしている。
    """
    index = None
    for i, m in enumerate(history or []):
        if isinstance(m, dict) and m.get("id") == from_message_id:
            index = i
            break
    if index is None:
        return None, None, None
    removed = history[index:]
    truncated = history[:index]
    removed_ids = [m.get("id") for m in removed if isinstance(m, dict) and m.get("id")]
    return truncated, removed, removed_ids


#: assistant ターンに焼き込む累積の「チャンク → 出典番号」の対応表のキー（IK-0444）。
#: 正本はここ（routes/learning.py は import して使う）。
CITATION_MAP_KEY = "citation_map"


def merged_citation_map(history: list | None) -> dict[str, int]:
    """履歴の全 assistant ターンから「チャンク → 出典番号」を集める（純関数・IK-0466）。

    各ターンの ``citation_map``（累積の控え）と ``sources`` を読み、同じチャンクは最初に
    見た番号を正とする。**別のチャンクがすでに持つ番号は割り当てない**（番号→チャンクの
    一対一を保つ）。履歴を切り詰める前にこれを取り、切り詰め後の履歴に控えとして残せば、
    取り除いた往復で出した番号が後で別のチャンクへ振り直されない。
    """
    by_chunk: dict[str, int] = {}
    owner: dict[int, str] = {}

    def _take(chunk_id: object, raw_index: object) -> None:
        try:
            index = int(raw_index or 0)
        except (TypeError, ValueError):
            return
        cid = str(chunk_id or "").strip()
        if index <= 0 or not cid or cid in by_chunk or index in owner:
            return
        by_chunk[cid] = index
        owner[index] = cid

    for turn in history or []:
        if not isinstance(turn, dict) or turn.get("role") != "assistant":
            continue
        citation_map = turn.get(CITATION_MAP_KEY)
        if isinstance(citation_map, dict):
            for chunk_id, raw_index in citation_map.items():
                _take(chunk_id, raw_index)
        for source in turn.get("sources") or []:
            if isinstance(source, dict):
                _take(source.get("chunk_id"), source.get("index"))
    return by_chunk


def _carry_citation_map_onto(truncated: list, mapping: dict[str, int]) -> list:
    """切り詰め後の履歴の最後の assistant ターンに対応表の控えを載せる（IK-0466）。"""
    if not mapping:
        return truncated
    out = list(truncated)
    for i in range(len(out) - 1, -1, -1):
        turn = out[i]
        if isinstance(turn, dict) and turn.get("role") == "assistant":
            carried = dict(turn)
            existing = carried.get(CITATION_MAP_KEY)
            merged = dict(existing) if isinstance(existing, dict) else {}
            for chunk_id, index in mapping.items():
                merged.setdefault(chunk_id, index)
            carried[CITATION_MAP_KEY] = merged
            out[i] = carried
            break
    return out


def truncate_chat_and_supersede(
    user_id: str,
    course_id: str,
    topic_id: str,
    from_message_id: str,
    *,
    reason: str = "rewrite",
) -> dict | None:
    """機能3: ``from_message_id`` 以降の往復を履歴から取り除き、派生痕跡を supersede する。

    ``reason`` は ``rewrite``（✏️ 書き直し）か ``delete``（🗑 取り消し）。派生痕跡の
    ``payload.superseded_reason`` に残し、「わたしの記録」が「書き直しで差し替え」と
    「取り消し」を言い分けられるようにする（第 23 波 F2。語彙の正本は
    ``core.label_vocab.TRACE_SUPERSEDED_REASONS``。未知の値は ``rewrite`` に倒さず拒否する）。

    - ``learning_chat_history.history`` から ``from_message_id`` の位置以降（当該メッセージを
      含む）を切り詰める（空になれば行削除）。
    - 取り除いたメッセージ id を ``payload.message_id`` に持つ ``interest_traces`` を
      ``status='superseded'`` にする（削除せず保持。P4）。以降の worker / digest は superseded を除外する。

    サーバ側の永続履歴を正本として位置を決めるため、クライアントの history は信用しない。
    戻り値 ``{"truncated_history": [...], "removed_ids": [...], "removed_count": n}``。
    ``from_message_id`` が履歴に無ければ ``None``（呼び出し側が 404 等を返す）。
    """
    from core.label_vocab import TRACE_SUPERSEDED_REASONS

    if reason not in TRACE_SUPERSEDED_REASONS:
        raise ValueError(f"unknown supersede reason: {reason!r}")
    session = _pg_session()
    try:
        record = session.execute(
            sa_text("""
                SELECT history FROM learning_chat_history
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid AND topic_id = :tid
                LIMIT 1
            """),
            {"uid": user_id, "cid": course_id, "tid": topic_id},
        ).fetchone()
        history = record[0] if record and isinstance(record[0], list) else []

        truncated, removed, removed_ids = _split_history_at(history, from_message_id)
        if truncated is None:
            return None
        # IK-0466: 取り除く往復で出した出典番号も会話の対応表に残す（番号は単調増加で、
        # 一度出した番号を別のチャンクへ振り直さない）。控えは残る最後の assistant ターンへ。
        truncated = _carry_citation_map_onto(truncated, merged_citation_map(history))

        if truncated:
            session.execute(
                sa_text("""
                    UPDATE learning_chat_history
                    SET history = CAST(:history AS jsonb), updated_at = now()
                    WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid AND topic_id = :tid
                """),
                {"uid": user_id, "cid": course_id, "tid": topic_id,
                 "history": json.dumps(truncated, ensure_ascii=False)},
            )
        else:
            session.execute(
                sa_text("""
                    DELETE FROM learning_chat_history
                    WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid AND topic_id = :tid
                """),
                {"uid": user_id, "cid": course_id, "tid": topic_id},
            )

        # 派生痕跡を supersede（削除せず保持。P4）。worker/digest は superseded を拾わない。
        if removed_ids:
            ph = ", ".join(f":rid_{i}" for i in range(len(removed_ids)))
            params = {"uid": user_id, "cid": course_id, "reason": reason}
            for i, rid in enumerate(removed_ids):
                params[f"rid_{i}"] = rid
            session.execute(
                sa_text(f"""
                    UPDATE interest_traces
                    SET status = 'superseded', last_seen_at = now(),
                        payload = COALESCE(payload, '{{}}'::jsonb)
                                  || jsonb_build_object('superseded_reason', CAST(:reason AS text))
                    WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
                      AND payload->>'message_id' IN ({ph})
                      AND status <> 'superseded'
                """),
                params,
            )
            # 第 23 周（st-06）: 取り除いた往復から生まれた誤解の**候補**も同じ理由で
            # superseded にする（personal_graph の誤解メモは message_id を持つ。行は消さない。
            # 本人が確定・却下したメモは人の判断なので動かさない）。
            _supersede_misconceptions_in_session(
                session, user_id, course_id, removed_ids, reason=reason
            )
        session.commit()
        return {
            "truncated_history": truncated,
            "removed_ids": removed_ids,
            "removed_count": len(removed),
            # IK-0466: 採番器が取り除いた往復の番号も予約できるように返す（読み取り専用）。
            "removed_history": removed,
        }
    except Exception:
        session.rollback()
        logger.exception(
            "Failed to truncate chat history for user=%s topic=%s from=%s",
            user_id, topic_id, from_message_id,
        )
        raise
    finally:
        session.close()


def _supersede_misconceptions_in_session(
    session, user_id: str, course_id: str, message_ids, *, reason: str
) -> int:
    """呼び出し元トランザクション内で、誤解メモの候補を message_id で supersede する。

    ``learning_states`` 行が無い・誤解メモが無いときは何もしない（SQL は SELECT 1 本）。
    遷移が 0 件なら UPDATE を発行しない。戻り値は遷移した件数。
    """
    row = session.execute(
        sa_text("""
            SELECT personal_graph FROM learning_states
            WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
            LIMIT 1
            FOR UPDATE
        """),
        {"uid": user_id, "cid": course_id},
    ).fetchone()
    if not row or row[0] is None:
        return 0
    raw = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    data = personal_graph_data.parse_personal_graph(raw)
    updated, changed = personal_graph_data.supersede_misconceptions_for_messages(
        data, message_ids, reason=reason
    )
    if changed:
        session.execute(
            sa_text("""
                UPDATE learning_states
                SET personal_graph = CAST(:personal AS jsonb), updated_at = now()
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
            """),
            {
                "uid": user_id,
                "cid": course_id,
                "personal": json.dumps(personal_graph_data.to_jsonb(updated), ensure_ascii=False),
            },
        )
    return changed


# ---------------------------------------------------------------------------
# Misconception detection（AI は候補まで・確定は本人の3択。是正 F5）
# ---------------------------------------------------------------------------

#: 本人の3択の語彙。R層の自己確認と共有する
#: （``core/reconstruction/schema.py::SELF_CHECK_VALUES``。``core.check_review`` が再エクスポート）。
#: - ``agreed``: そう、これは私の誤解だった → ``confirmed``
#: - ``disagreed``: これは誤解ではない → ``dismissed``
#: - ``verdict_wrong``: AI の訂正のほうが違う → ``dismissed``（理由を分けて記帳する）
_MISCONCEPTION_DECISION_ACTIONS: dict[str, tuple[str, str]] = {
    "agreed": (candidate_flow.ACTION_CONFIRM, ""),
    "disagreed": (candidate_flow.ACTION_DISMISS, "本人が「これは誤解ではない」と判断"),
    "verdict_wrong": (candidate_flow.ACTION_DISMISS, "本人が「AI の訂正のほうが違う」と判断"),
}
MISCONCEPTION_DECISIONS: tuple[str, ...] = tuple(_MISCONCEPTION_DECISION_ACTIONS)


def detect_and_record_misconception(
    user_id: str,
    course_id: str,
    course_data: dict,
    topic_id: str,
    user_message: str,
    ai_response: str,
    message_id: str | None = None,
) -> dict | None:
    """AI応答の訂正シグナルを**候補として** learning_states.personal_graph に記録する。

    Issue #133: マスターコースは不変に保ち、誤解メモはユーザーごとの learning_states に保存する。

    是正 F5（六つのレンズ 提案3, 2026-09-10）:

    - 検出は非LLM の文字列一致にすぎないので、書き込みは常に ``status='candidate'``。
      「誤解」として確定するのは本人の3択（``review_personal_misconception``）だけである。
    - 訂正文が抽出できなかった場合に「（AIの応答を参照してください）」という中身のない行を
      「あなたは間違っていた」として残すのをやめた。``correct`` は空のまま（読み出し時に
      ``None``）保持し、UI が事実文で正直に出す。
    - ``message_id`` を持たせる（機能3 の書き直し・削除で派生痕跡を supersede する将来の
      連携のため。取れない経路では None）。
    """
    wrong = user_message
    if len(wrong) > 60:
        wrong = wrong[:60] + "…"

    correct = ""
    _CORRECTION_MARKERS = ["訂正：", "訂正:", "【訂正】"]
    for line in ai_response.split("\n"):
        matched_marker = next((m for m in _CORRECTION_MARKERS if m in line), None)
        if matched_marker:
            correct = line.split(matched_marker, 1)[1].strip()
            break

    today = datetime.date.today()
    misconception = personal_graph_data.new_misconception_entry(
        label=f"{today.month}/{today.day} の訂正",
        wrong=wrong,
        correct=correct,
        message_id=message_id,
    )

    try:
        record_personal_misconception(user_id, course_id, topic_id, misconception)
    except Exception:
        logger.exception(
            "Failed to record misconception to learning_states for user=%s course=%s",
            user_id, course_id,
        )

    # Issue #145: 個人レイヤー更新をそのまま返す（マスターデータは不変）
    personal = get_personal_layer(user_id, course_id)
    return {"personal_layer": personal}


def review_personal_misconception(
    user_id: str,
    course_id: str,
    topic_id: str,
    entry_id: str,
    decision: str,
) -> dict | None:
    """誤解メモの候補に対する**本人の3択**を状態遷移として記帳する（是正 F5）。

    遷移の可否判定・監査の呼び出し順は共通プリミティブ ``core.candidate_flow``
    （:data:`core.personal_graph.graph_data.MISCONCEPTION_VOCAB`）に委ね、
    JSONB の書き換えだけをここで行う（新しいワークフローを書かない）。

    - 対象は ``status='candidate'`` の行だけ（確定済み・却下済みを押し直せない）。
    - 却下は行を消さず ``dismissed`` へ遷移させる（P4）。理由の入力は本人に要求しない
      （``require_dismiss_reason=False``。サーバ側の固定文を監査 reason に入れる）。
    - 監査は ``theory_review_events``（``entity_type='misconception'``）。本人の逐語・
      訂正文そのものは載せない。

    Returns:
        ``{"entry_id", "status", "decision"}``。対象が無い / 候補でない / 書き込みに
        失敗したときは ``None``（呼び出し側が 404 にする）。

    Raises:
        ValueError: ``decision`` が語彙外のとき（呼び出し側が 422 にする）。
    """
    decision = str(decision or "").strip()
    if decision not in _MISCONCEPTION_DECISION_ACTIONS:
        raise ValueError(f"unknown misconception decision: {decision!r}")
    action, audit_reason = _MISCONCEPTION_DECISION_ACTIONS[decision]

    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT personal_graph FROM learning_states
                WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                LIMIT 1
            """),
            {"user_id": user_id, "course_id": course_id},
        ).fetchone()
        if not row:
            return None
        raw = row[0] if isinstance(row[0], dict) else json.loads(row[0] or "{}")
        data = personal_graph_data.parse_personal_graph(raw)
        found = personal_graph_data.find_misconception(data, topic_id, entry_id)
        if found is None:
            return None

        def _apply_status(*, entity_id, old_status, new_status, actor_id, reason, metadata):
            result = personal_graph_data.set_misconception_status(
                data, topic_id, entity_id, new_status, decision=decision,
            )
            if result is None:  # pragma: no cover — 直前に find_misconception で確認済み
                raise candidate_flow.CandidateTransitionError("misconception entry vanished")
            updated, _old = result
            session.execute(
                sa_text("""
                    UPDATE learning_states
                    SET personal_graph = CAST(:personal AS jsonb), updated_at = now()
                    WHERE user_id = CAST(:user_id AS uuid) AND course_id = :course_id
                """),
                {
                    "user_id": user_id,
                    "course_id": course_id,
                    "personal": json.dumps(
                        personal_graph_data.to_jsonb(updated), ensure_ascii=False,
                    ),
                },
            )
            session.commit()
            return {"status": new_status}

        def _record_audit(**kwargs):
            record_review_event(
                kwargs["entity_type"],
                kwargs["entity_id"],
                kwargs["old_status"],
                kwargs["new_status"],
                kwargs["actor_id"],
                kwargs.get("metadata") or {},
            )

        flow = candidate_flow.CandidateFlow(
            vocab=personal_graph_data.MISCONCEPTION_VOCAB,
            audit_entity_type=AUDIT_ENTITY_MISCONCEPTION,
            apply_status=_apply_status,
            record_audit=_record_audit,
            # 学習者自身の却下に理由入力を要求しない（candidate_flow の docstring 準拠）。
            require_dismiss_reason=False,
        )
        transition = getattr(flow, action)(
            entry_id,
            current_status=found["status"],
            actor_id=str(user_id),
            reason=audit_reason,
            # 逐語（wrong / correct）は監査に載せない。
            metadata={"decision": decision, "course_id": course_id, "topic_id": topic_id},
        )
    except candidate_flow.CandidateTransitionError as exc:
        session.rollback()
        logger.info("review_personal_misconception rejected: %s", exc)
        return None
    except Exception:
        session.rollback()
        logger.warning(
            "review_personal_misconception failed for user=%s course=%s topic=%s",
            user_id, course_id, topic_id, exc_info=True,
        )
        return None
    finally:
        session.close()

    return {
        "entry_id": entry_id,
        "status": transition["new_status"],
        "decision": decision,
    }


# ---------------------------------------------------------------------------
# Unanswered query logging
# ---------------------------------------------------------------------------


def log_unanswered_query(user_id: str, course_id: str, topic_id: str, question: str) -> None:
    """RAG検索で回答できなかった質問をDBに記録する。"""
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO unanswered_query_logs (id, user_id, course_id, topic_id, question)
                VALUES (:id, CAST(:user_id AS uuid), :course_id, :topic_id, :question)
            """),
            {
                "id": str(uuid.uuid4()),
                "user_id": user_id,
                "course_id": course_id,
                "topic_id": topic_id,
                "question": question,
            },
        )
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to log unanswered query: %s", exc)
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 関心痕跡 InterestTraceStore (L3 資産化 / Stage 3) — 安価記録・LLM不使用
# ---------------------------------------------------------------------------

# tension は TensionMiningAgent (B層, backend/core/tension/) が追加する kind。
# LLM 出力は常に status='candidate' で、学習者本人の confirm/dismiss でのみ遷移する（P1）。
# help_usage は学生 HELP ルート（設計 docs/features/manual_help_kb_design.md §1-3-8）が
# 追加する kind。payload には質問逐語を積まない（help_anchor / documented / no_hit のみ,
# P3）。tension/anchor worker・digest・個人知識ネットワーク導出・問いの軌跡ビューは
# help_usage を対象にしない（意図的に除外。§6-6 ガードレール）。
# intention / anchor_mark は理解サイクル（UCサイクル, docs/features/understanding_cycle_design.md
# §4）が追加する kind。本人専用メモであり、tension/anchor worker・digest・個人知識
# ネットワーク導出・問いの軌跡ビュー・教員向け集約のいずれからも構造的に除外する
# （UC3。help_usage と同型の除外パターン）。
# kind 語彙の正本は core/trace_registry.py（TR1: 登録簿が単一の真実源。露出宣言
# なしに新しい kind を追加できない）。ここは登録簿からの導出のみ。
from core.trace_registry import ALL_TRACE_KINDS

_INTEREST_KINDS = frozenset(ALL_TRACE_KINDS)
_TRACE_STATUSES = (
    "open", "revisited", "resolved",   # 既存
    "candidate",      # LLM提案・本人未確定（tension のみ）
    "dismissed",      # 本人が「違う」と判定（削除しない。P4）
    "articulated",    # 本人が自分の言葉で編集済み
    "connected",      # グラフ上の node/edge に接続済み
    "abstracted",     # 新しい抽象化・教材提案へ昇格
    "superseded",     # 機能3: メッセージ書き直し/削除で往復ごと差し替えられた（削除しない。P4）
)


def record_interest_trace(
    user_id: str,
    course_id: str,
    topic_id: str | None,
    kind: str,
    text: str,
    context_label: str = "",
    extra_payload: dict | None = None,
    status: str = "open",
) -> str | None:
    """学習者の問い・寄り道・誤答を interest_traces に1行追記する（安価・LLM不使用）。

    失敗してもチャット応答を止めない（best-effort）。chat_anchors への二重書きはしない。
    戻り値は挿入した痕跡の id（帰属確認プロンプト等の後続操作用）。失敗時は None。
    """
    if kind not in _INTEREST_KINDS:
        kind = "raw"
    if status not in _TRACE_STATUSES:
        status = "open"
    payload = {"text": (text or "")[:500], "context_label": context_label or ""}
    if extra_payload:
        payload.update(extra_payload)
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                INSERT INTO interest_traces (id, user_id, course_id, topic_id, kind, payload, status)
                VALUES (gen_random_uuid(), CAST(:uid AS uuid), :cid, :tid, :kind,
                        CAST(:payload AS jsonb), :status)
                RETURNING id
            """),
            {
                "uid": user_id, "cid": course_id, "tid": topic_id, "kind": kind,
                "payload": json.dumps(payload, ensure_ascii=False), "status": status,
            },
        ).fetchone()
        session.commit()
        return str(row[0]) if row else None
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to record interest trace: %s", exc)
        return None
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 理解サイクル（Understanding Cycle, UCサイクル）Phase 1
# 正本: docs/features/understanding_cycle_design.md（UC1〜UC10）。migration 0（既存
# interest_traces の kind に 'intention' / 'anchor_mark' を追加するのみ、020確認済み）。
# 本人専用メモであり、監査記帳（theory_review_events）は行わない（指揮官裁定）。
# ---------------------------------------------------------------------------


def _supersede_active_carryover(
    user_id: str, course_id: str, role: str = "carryover_question"
) -> None:
    """本人×コースの active な intention（指定 ``role``, status='open'）を
    'superseded' に遷移させる（UC6: 削除せず状態遷移で保持）。

    新しい行を書く直前に呼ぶ（当該 role は常に最大1件/コース）。既定は従来どおり
    carryover（``role='carryover_question'``）で、帰還の扉（return_door_design.md §2.1）の
    書き置き ``role='leave_note'`` も同じ規約を共有する（role パラメータ化のみで
    carryover の挙動は不変）。
    """
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                UPDATE interest_traces
                SET status = 'superseded'
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
                  AND kind = 'intention' AND payload->>'role' = :role
                  AND status = 'open'
            """),
            {"uid": user_id, "cid": course_id, "role": role},
        )
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to supersede active carryover: %s", exc)
    finally:
        session.close()


def record_cycle_intention(
    user_id: str,
    course_id: str,
    role: str,
    text: str,
    source_trace_id: str | None = None,
    prediction: dict | None = None,
) -> dict | None:
    """理解サイクル OPEN/LEAVE の intention 痕跡を記録する（非LLM・逐語保存・UC10）。

    role は ``opening_motive`` / ``carryover_question`` / ``revisit_answer`` の3値
    （語彙の正本は ``core.cycle.schema.INTENTION_ROLES``）。role/text の妥当性検証は
    呼び出し側（ルート）が 422 を返す前提だが、ここでも安全側に倒す（不正値は None）。

    - ``carryover_question``: 新しい持ち越しを書く前に、既存 active carryover を
      superseded に遷移させる（置き換え。UC4: 未消化を催促しない）。
    - ``opening_motive``: ``prediction``（並置 DIFF の予想、§5.3）を任意で同居させる。
      confidence / load_score / score のキー名は含めない（UC9 の安全網）。
    - ``revisit_answer``: ``source_trace_id``（active carryover の trace id）が
      必須（無ければ None）。carryover 自体は消費しない（新しい carryover を書いた
      ときのみ superseded になる。REVISIT は連鎖記録が目的）。
    - ``leave_note``（帰還の扉 §2.1）: 「未来の自分への書き置き」。carryover と同じ
      「本人×コースにつき active 最大1件・新規記録時に旧 leave_note 行を superseded」
      規約を適用する（carryover の行には触れない — role 別に独立）。

    戻り値は ``{"trace_id": ...}``。失敗時は None。
    """
    from core.cycle.schema import INTENTION_ROLES, KIND_INTENTION

    role = (role or "").strip()
    if role not in INTENTION_ROLES:
        return None
    text = (text or "").strip()
    prediction_text = ""
    if isinstance(prediction, dict):
        prediction_text = str(prediction.get("text", "") or "").strip()
    # 「予想してから開く」（§5.3）は動機が空のまま予想だけを記録できる —
    # opening_motive に限り、prediction.text があれば text 空を許容する。
    if not text and not (role == "opening_motive" and prediction_text):
        return None
    if role == "revisit_answer" and not str(source_trace_id or "").strip():
        return None

    extra_payload: dict = {
        "role": role,
        "source_trace_id": source_trace_id or None,
        "structure_anchor": None,
        "session_ref": None,
    }
    if role == "opening_motive" and isinstance(prediction, dict) and prediction:
        # UC9 の安全網: 数値キー(confidence/load_score/score)は同居させない。
        safe_prediction = {
            k: v for k, v in prediction.items() if k not in ("confidence", "load_score", "score")
        }
        if safe_prediction:
            extra_payload["prediction"] = safe_prediction

    if role == "carryover_question":
        _supersede_active_carryover(user_id, course_id)
    elif role == "leave_note":
        # 帰還の扉（return_door_design.md §2.1）: 書き置きも carryover と同じ
        # 「active 最大1件」規約（旧 leave_note 行のみ superseded。carryover は不変）。
        _supersede_active_carryover(user_id, course_id, role="leave_note")

    trace_id = record_interest_trace(
        user_id, course_id, None, kind=KIND_INTENTION, text=text,
        context_label="", extra_payload=extra_payload, status="open",
    )
    if trace_id is None:
        return None
    return {"trace_id": trace_id}


def dismiss_cycle_intention(user_id: str, trace_id: str) -> bool:
    """本人の intention 痕跡を dismiss する（削除ではなく status='dismissed' 遷移。UC6）。"""
    from core.cycle.schema import KIND_INTENTION

    session = _pg_session()
    row = None
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET status = 'dismissed'
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid) AND kind = :kind
                RETURNING id
            """),
            {"tid": trace_id, "uid": user_id, "kind": KIND_INTENTION},
        ).fetchone()
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to dismiss cycle intention: %s", exc)
        return False
    finally:
        session.close()
    return row is not None


def record_cycle_anchor_mark(
    user_id: str,
    course_id: str,
    topic_id: str | None,
    quick_label_key: str,
    anchor_payload: dict,
    text: str,
) -> str | None:
    """軽量アンカー4ボタン（ANCHOR, 設計書 §4.2/§5.4）を1タップで確定記録する。

    既存 structure_anchor 経路A（``attribution_source='learner_selected'``・同期・
    非LLM）に相乗りする ``kind='anchor_mark'`` の新設行。``quick_label_key`` の妥当性は
    呼び出し側で検証済みの前提だが、ここでも安全側に倒す（語彙外は None）。
    """
    from core.cycle.schema import KIND_ANCHOR_MARK, QUICK_LABELS

    quick_label_key = (quick_label_key or "").strip()
    if quick_label_key not in QUICK_LABELS:
        return None
    revisit = bool(QUICK_LABELS[quick_label_key].get("revisit", False))
    extra_payload = {
        "structure_anchor": anchor_payload,
        "quick_label": quick_label_key,
        "revisit": revisit,
    }
    return record_interest_trace(
        user_id, course_id, topic_id, kind=KIND_ANCHOR_MARK, text=text,
        context_label="", extra_payload=extra_payload, status="open",
    )


def mark_verification_attempt_shared(user_id: str, run_id: str) -> bool:
    """「動かして確かめた」痕跡（kind ``verification_attempt``）の payload に ``shared: true`` を刻む。

    検証シミュレーション層 v1.1（simulation_bridge_design.md §14 SB13 / SB15）。本人が run を
    共有したことを本人の記録にも残すだけで、行は増やさず消さない（P4）。本人の行だけを対象に
    する（``user_id`` で絞る）。失敗しても共有そのものは止めない（best-effort・戻り値で通知）。
    """
    if not str(user_id or "").strip() or not str(run_id or "").strip():
        return False
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                UPDATE interest_traces
                   SET payload = jsonb_set(payload, '{shared}', 'true'::jsonb, true)
                 WHERE user_id = CAST(:uid AS uuid)
                   AND kind = 'verification_attempt'
                   AND payload->>'run_id' = :rid
            """),
            {"uid": user_id, "rid": run_id},
        )
        session.commit()
        return True
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        logger.warning("mark_verification_attempt_shared failed: %s", exc)
        return False
    finally:
        session.close()


def recent_duplicate_ui_anchor_event(
    user_id: str, help_anchor: str, *, window_minutes: int = 30,
) -> bool:
    """直近（既定30分）に同一ユーザー×同一アンカーの help_usage no_hit 記録が無いかを確認する。

    学習画面インスペクト・モード（``routes/learning.py``）と管理画面インスペクト・
    モード（``routes/admin_assistant.py``）で共通のスパム防止ヘルパー（IH10/§5.4 と
    同型）。DB 障害時は False（fail-open — 記録自体は止めない。ダブり抑制の失敗より
    記録漏れの方が実害が大きいため）。
    """
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT 1 FROM interest_traces
                WHERE user_id = CAST(:uid AS uuid)
                  AND kind = 'help_usage'
                  AND payload->>'help_anchor' = :anchor
                  AND created_at > now() - (:minutes || ' minutes')::interval
                LIMIT 1
            """),
            {
                "uid": user_id,
                "anchor": help_anchor,
                "minutes": window_minutes,
            },
        ).fetchone()
        return row is not None
    except Exception:
        logger.warning("ui anchor event dedup check failed", exc_info=True)
        return False
    finally:
        session.close()


def get_interest_traces(user_id: str, course_id: str, topic_id: str | None = None, limit: int = 50) -> dict:
    """問いの軌跡（UnfinishedQuestionBox）を実データで返す（L3）。

    status を主役に、未解決(open)→再訪推奨(revisited)→解決済み(resolved) の順で返す。
    行→ビューの変換と再訪のころ合い算出は core.learning_experience.build_traces_view に集約。
    """
    from core.learning_experience import build_traces_view

    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id, kind, status, payload, created_at
                FROM interest_traces
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
                  -- tension の未確定候補・棄却は問いの軌跡に出さない（提示はダイジェスト経由のみ。P1/P7）
                  AND NOT (kind = 'tension' AND status IN ('candidate', 'dismissed'))
                  -- 機能3: 書き直し/削除で往復ごと差し替えられた痕跡は出さない（保持はする。P4）
                  AND status <> 'superseded'
                  -- 学生 HELP ルート（設計 §1-3-8）: help_usage は使い方の質問の痕跡であり
                  -- 「問いの軌跡」（教材内容についての未解決の問い）には出さない
                  AND kind <> 'help_usage'
                  -- 理解サイクル（UCサイクル §4/§11-1）: intention（OPEN/LEAVE の本人メモ）と
                  -- anchor_mark（軽量アンカー）は本人専用メモであり「問いの軌跡」には出さない
                  AND kind NOT IN ('intention', 'anchor_mark')
                  -- コーパス回遊層（§7）: frontier_interest は「地図の端の先を知りたい」の
                  -- 1タップであって発話ではない。「問いの軌跡」には出さない（台帳には出る）
                  AND kind <> 'frontier_interest'
                  -- 検証シミュレーション層 v1.1（SB15）: verification_attempt は「動かして確かめた」
                  -- 試行の記録であって発話ではない。「問いの軌跡」には出さない（台帳には出る）
                  AND kind <> 'verification_attempt'
                  -- 手法のカード Phase 4（§9.1）: card_unclear は「まだ分からない」の1タップであって
                  -- 発話ではない。「問いの軌跡」には出さない（台帳には出る）
                  AND kind <> 'card_unclear'
                ORDER BY
                    CASE status WHEN 'revisited' THEN 0 WHEN 'open' THEN 1 ELSE 2 END,
                    created_at DESC
                LIMIT :lim
            """),
            {"uid": user_id, "cid": course_id, "lim": limit},
        ).fetchall()
    except Exception as exc:
        logger.warning("get_interest_traces failed: %s", exc)
        rows = []
    finally:
        session.close()

    view = build_traces_view(rows)
    view["course_id"] = course_id
    view["topic_id"] = topic_id
    return view


def aggregate_interest_dashboard(course_id: str, topic_title_map: dict | None = None, top_n: int = 10) -> dict:
    """教員向け InterestDashboard の集団集計（L4）。

    **個人を特定しない**: 返すのは件数・比率・関与人数（COUNT(DISTINCT user_id)）のみで、
    痕跡本文や user_id は一切出さない。集団集計を既定とする（仕様書 §6-5）。
    """
    title_map = topic_title_map or {}
    # 理解サイクル（UCサイクル）の intention / 軽量アンカー(anchor_mark)、
    # 学生 HELP ルートの help_usage、楽屋の質問 backstage_question は本人専用メモ・
    # 使い方の質問・私的降下であり、教員向け集団集計（関与人数・トピック別件数）には
    # 数えない（UC3 / §1-3-8 / 構造の降下路 SD4 と同型の除外。除外集合の正本は
    # core/trace_registry.py の DASHBOARD_EXCLUDED_KINDS — 登録簿ガードレールが
    # 全要素の出現を強制する）。
    # frontier_interest（コーパス回遊層 §7）はコース非依存の1タップで、専用の
    # k-匿名集約（aggregate_frontier_interest）だけが読む — コース単位の本集計には
    # 混ぜない（センチネル course_id のため実際には一致しないが、除外を明示する）。
    # verification_attempt（検証シミュレーション層 v1.1 SB12/SB15）は本人の試行の記録で、
    # 教員向け集約を作らない（作るなら k-匿名 + 指標カタログ）。
    # card_unclear（手法のカード Phase 4）は専用のカード × 版の k-匿名集約
    # （core/method_cards/unclear.py::aggregate_unclear）だけが読む — コース単位の本集計には混ぜない。
    _dashboard_excluded_kinds = (
        "('help_usage', 'intention', 'anchor_mark', 'backstage_question', "
        "'frontier_interest', 'verification_attempt', 'card_unclear')"
    )
    session = _pg_session()
    try:
        cohort = session.execute(
            sa_text(f"""
                SELECT COUNT(DISTINCT user_id) FROM interest_traces
                WHERE course_id = :cid AND kind NOT IN {_dashboard_excluded_kinds}
            """),
            {"cid": course_id},
        ).scalar() or 0

        rows = session.execute(
            sa_text(f"""
                SELECT topic_id,
                       COUNT(*) AS cnt,
                       COUNT(*) FILTER (WHERE status IN ('open', 'revisited')) AS unfinished,
                       COUNT(DISTINCT user_id) AS learners
                FROM interest_traces
                WHERE course_id = :cid AND kind NOT IN {_dashboard_excluded_kinds}
                GROUP BY topic_id
                ORDER BY cnt DESC
                LIMIT :lim
            """),
            {"cid": course_id, "lim": top_n},
        ).fetchall()

        summary = session.execute(
            sa_text("""
                SELECT
                    COUNT(*) FILTER (WHERE kind = 'question' AND status IN ('open','revisited')) AS open_q,
                    COUNT(*) FILTER (WHERE kind = 'detour') AS detours,
                    COUNT(*) FILTER (WHERE kind = 'misconception') AS miscon
                FROM interest_traces
                WHERE course_id = :cid
            """),
            {"cid": course_id},
        ).fetchone()

        # 違和感ヒートマップ（TensionMiningAgent Stage 3）。
        # 対象は本人が引き受けた status のみ（candidate/dismissed は集計に入れない —
        # 本人が引き受けたものだけが違和感。P1/P3）。
        tension_rows = session.execute(
            sa_text("""
                SELECT topic_id,
                       COALESCE(payload->>'tension_type', 'unclassified') AS tension_type,
                       COUNT(*) AS cnt,
                       COUNT(DISTINCT user_id) AS learners
                FROM interest_traces
                WHERE course_id = :cid AND kind = 'tension'
                  AND status IN ('open', 'articulated', 'connected', 'abstracted')
                GROUP BY topic_id, COALESCE(payload->>'tension_type', 'unclassified')
                ORDER BY cnt DESC
            """),
            {"cid": course_id},
        ).fetchall()

        # 構造帰属ヒートマップ（StructureAnchorAgent Stage 3）。
        # 対象は learner_selected / confirmed のみ（llm_candidate は本人未確定なので
        # 集計に入れない。P1/P3）。語彙（anchor_type/stage/doubt_type）単位の集計のみで
        # 自由記述ラベル・本文は出さない。
        anchor_rows = session.execute(
            sa_text("""
                SELECT topic_id,
                       COALESCE(payload->'structure_anchor'->>'anchor_type', 'segment') AS anchor_type,
                       CASE WHEN payload->'structure_anchor'->>'anchor_type' = 'stage'
                            THEN COALESCE(payload->'structure_anchor'->>'anchor_id', '')
                            ELSE '' END AS stage,
                       COALESCE(payload->'structure_anchor'->>'doubt_type', 'unclassified') AS doubt_type,
                       COUNT(*) AS cnt,
                       COUNT(DISTINCT user_id) AS learners
                FROM interest_traces
                WHERE course_id = :cid AND kind IN ('question', 'misconception')
                  AND payload->'structure_anchor'->>'attribution_source' IN ('learner_selected', 'confirmed')
                  AND COALESCE(payload->'structure_anchor'->>'status', 'active') = 'active'
                GROUP BY 1, 2, 3, 4
                ORDER BY cnt DESC
            """),
            {"cid": course_id},
        ).fetchall()
    except Exception as exc:
        logger.warning("aggregate_interest_dashboard failed: %s", exc)
        return {"course_id": course_id, "cohort_size": 0, "hotspots": [],
                "unfinished_summary": {"open_questions": 0, "repeated_detours": 0, "recurring_misconceptions": 0},
                "tension_heatmap": [], "anchor_heatmap": []}
    finally:
        session.close()

    # k-匿名化: 関与人数 n<3 のセルは表示しない（個人を特定不可能にする）。
    # 痕跡本文・user_id は一切出さない（匿名件数 + tension_type 分布のみ）。
    # 閾値は core/privacy.py の共通 k-匿名ゲート（提案8）を使う。
    tension_heatmap = []
    from core.tension.schema import TENSION_TYPE_LABELS as _TT_LABELS
    for r in tension_rows:
        tid, ttype, cnt, learners = r[0], str(r[1]), int(r[2]), int(r[3])
        if learners < K_ANONYMITY:
            continue
        tension_heatmap.append({
            "topic_title": title_map.get(tid) or tid or "(不明トピック)",
            "tension_type": ttype,
            "tension_type_label": _TT_LABELS.get(ttype, _TT_LABELS["unclassified"]),
            "count": cnt,
            "learners": learners,  # 関与人数（個人は特定しない）
        })

    # k-匿名化: 関与人数 n<3 のセルは表示しない（tension と同じ k=3。core/privacy.py 共通ゲート）。
    anchor_heatmap = []
    from core.structure_anchor.schema import (
        ANCHOR_TYPE_LABELS as _AT_LABELS,
        DOUBT_TYPE_LABELS as _DT_LABELS,
    )
    for r in anchor_rows:
        tid, atype, stage, dtype, cnt, learners = (
            r[0], str(r[1]), str(r[2]), str(r[3]), int(r[4]), int(r[5]),
        )
        if learners < K_ANONYMITY:
            continue
        anchor_heatmap.append({
            "topic_title": title_map.get(tid) or tid or "(不明トピック)",
            "anchor_type": atype,
            "anchor_type_label": _AT_LABELS.get(atype, atype),
            "stage": stage,  # anchor_type='stage' のときのみ非空（theory stage 語彙）
            "doubt_type": dtype,
            "doubt_type_label": _DT_LABELS.get(dtype, _DT_LABELS["unclassified"]),
            "count": cnt,
            "learners": learners,  # 関与人数（個人は特定しない）
        })

    # k-匿名化（原則5 / 指標カタログ `k_anonymity=True` の宣言どおり）: 関与人数が
    # 最小集計単位に満たないコースは、トピック別件数・未消化総量も含めて表示しない
    # （受講者1〜2名のコースでは「トピック × 件数」が個人の記録に一致してしまう）。
    # 「痕跡が無い」と「人数が足りず伏せた」を UI が区別できるよう suppressed を立てる。
    if int(cohort) < K_ANONYMITY:
        return {
            "course_id": course_id,
            "cohort_size": 0,
            "k_anonymity_suppressed": True,
            "hotspots": [],
            "unfinished_summary": {"open_questions": 0, "repeated_detours": 0, "recurring_misconceptions": 0},
            "tension_heatmap": [],
            "anchor_heatmap": [],
        }

    hotspots = []
    for r in rows:
        tid, cnt, unfinished, learners = r[0], int(r[1]), int(r[2]), int(r[3])
        # トピック単位でも関与人数 n<k のセルは出さない（ヒートマップと同じゲート）。
        if learners < K_ANONYMITY:
            continue
        hotspots.append({
            "topic_title": title_map.get(tid) or tid or "(不明トピック)",
            "interest_count": cnt,
            "unfinished_ratio": round(unfinished / cnt, 2) if cnt else 0.0,
            "learners": learners,  # 関与人数（個人は特定しない）
        })

    return {
        "course_id": course_id,
        "cohort_size": int(cohort),
        "hotspots": hotspots,
        "unfinished_summary": {
            "open_questions": int(summary[0]) if summary else 0,
            "repeated_detours": int(summary[1]) if summary else 0,
            "recurring_misconceptions": int(summary[2]) if summary else 0,
        },
        "tension_heatmap": tension_heatmap,
        "anchor_heatmap": anchor_heatmap,
    }


def resolve_interest_trace(user_id: str, trace_id: str, status: str = "resolved") -> bool:
    """痕跡の status を更新する（解決済み化など）。本人の痕跡のみ更新可。"""
    if status not in _TRACE_STATUSES:
        return False
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET status = :status, last_seen_at = now()
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                RETURNING id
            """),
            {"status": status, "tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
        return row is not None
    except Exception as exc:
        session.rollback()
        logger.warning("resolve_interest_trace failed: %s", exc)
        return False
    finally:
        session.close()


def get_chunk_passage(
    chunk_id: str,
    *,
    allowed_document_ids: "set[str] | list[str] | None",
) -> dict | None:
    """出典ポップアップ用に、チャンク本文（数式プレースホルダ正規化済み）と数式を返す。

    display_text を優先し、`normalize_to_placeholder_format` で [[FORMULA_N]] 形式へ正規化する
    （フロントの renderMaterialChunk がそのまま数式を KaTeX 描画できる形）。

    レビュー確定の修正1（セキュリティ）: `search_chunks_with_metadata` と同じ意味論の
    `allowed_document_ids` を必須キーワード引数にする。認証済みユーザーが任意の chunk_id を
    指定するだけで他人の Private 文書本文を取得できていた欠落を塞ぐ。`None` はテスト・
    未接続コード専用の無フィルタ、空集合は SQL を発行せず即座に None（fail-closed）、
    非空集合は SQL 内 `c.document_id = ANY(...)` で強制する。
    """
    if allowed_document_ids is not None and len(allowed_document_ids) == 0:
        return None

    session = _pg_session()
    try:
        params: dict = {"cid": chunk_id}
        doc_filter_sql = ""
        if allowed_document_ids is not None:
            doc_filter_sql = "AND c.document_id = ANY(CAST(:doc_ids AS uuid[]))"
            params["doc_ids"] = list(allowed_document_ids)
        row = session.execute(
            sa_text(f"""
                SELECT c.text, c.display_text, c.formulas, c.chapter,
                       COALESCE(NULLIF(c.section, ''), c.source_metadata->>'section_title') AS section,
                       COALESCE(d.title, d.filename, '') AS source_title, d.filename
                FROM chunks c
                LEFT JOIN documents d ON c.document_id = d.id
                WHERE c.id = CAST(:cid AS uuid)
                {doc_filter_sql}
                LIMIT 1
            """),
            params,
        ).fetchone()
    except Exception as exc:
        logger.warning("get_chunk_passage failed: %s", exc)
        return None
    finally:
        session.close()

    if not row:
        return None
    # 信頼境界（正本: docs/architecture/trust_boundary_pdf_input.md）: chunks 本文は
    # PDF 由来 = untrusted。出典ポップアップへ返す前に制御シーケンス（ANSI・裸の SGR
    # 残骸・C0）を落とす（表示テキストとして残してよい形へ整えるだけ）。
    raw_text = strip_control_sequences(row[1] or row[0] or "")
    raw_formulas = row[2] if row[2] else []
    text, formulas = _normalize_formulas(raw_text, raw_formulas)
    # 節はパイプライン経路では chunks.source_metadata.section_title にしか無い（旧 section 列は
    # 空）ため、出典チップの箇所の手がかり（IK-0381）と同じ出所で補う。PDF 由来なので衛生を通す。
    section = " · ".join([strip_control_sequences(str(s)) for s in [row[3], row[4]] if s])
    return {
        "chunk_id": str(chunk_id),
        "text": text,
        "formulas": formulas,
        "source_title": row[5] or row[6] or "不明な教材",
        "source_file": row[6] or "",
        "section": section,
    }


def get_chunk_claim_refs(
    course_data: dict | None, chunk_id: str, *, user_id: str | None = None,
) -> list[dict] | None:
    """学習者向け chunk→claim ID 解決（読み取り専用・最小フィールドのみ）。

    D3-6 の出典タブ台帳併記（equation）を claim にも拡張するための下請け。
    チャンクが当該コースの sources 教材に属することを ``chunks.material_id`` と
    ``course_source_material_ids(course_data)`` の一致で検証し、属さない場合・
    チャンクが存在しない場合・chunk_id が不正な場合は ``None`` を返す
    （呼び出し側は 404 として fail-closed に扱う）。ドキュメント全体への
    フォールバックはしない（チャンク厳密一致のみ）。数値（confidence 等）は含めない。

    レビュー確定の修正2: discuss モードの ``all_visible`` スコープで引用されたチャンクは
    コース sources に属さないため、上記判定だけでは常に None（fail-closed が過剰）になる。
    ``user_id`` が渡された場合は、チャンクの document が
    ``list_visible_document_ids(user_id)`` に含まれることも許可条件に加える
    （どちらにも該当しなければ従来どおり None）。``user_id`` 省略時は従来どおり
    コース sources 判定のみ（既存呼び出し元との後方互換・fail-closed 維持）。
    """
    course_material_ids = set(course_source_material_ids(course_data))
    session = _pg_session()
    try:
        try:
            chunk_row = session.execute(
                sa_text(
                    "SELECT material_id, document_id FROM chunks WHERE id = CAST(:cid AS uuid)"
                ),
                {"cid": chunk_id},
            ).fetchone()
        except Exception as exc:
            logger.warning("get_chunk_claim_refs: invalid chunk_id %s: %s", chunk_id, exc)
            return None
        if not chunk_row:
            return None
        chunk_material_id = str(chunk_row[0] or "")
        chunk_document_id = str(chunk_row[1] or "")
        allowed_by_course = bool(chunk_material_id) and chunk_material_id in course_material_ids
        allowed_by_visibility = False
        if not allowed_by_course and user_id and chunk_document_id:
            allowed_by_visibility = chunk_document_id in list_visible_document_ids(user_id)
        if not (allowed_by_course or allowed_by_visibility):
            return None
        rows = session.execute(
            sa_text("""
                SELECT id, claim_type, text, normalized_text
                FROM theory_claims_live
                WHERE chunk_id = CAST(:cid AS uuid)
                ORDER BY created_at ASC
            """),
            {"cid": chunk_id},
        ).fetchall()
    except Exception as exc:
        logger.warning("get_chunk_claim_refs failed: %s", exc)
        return None
    finally:
        session.close()

    claims: list[dict] = []
    for row in rows:
        label_source = (row[3] or row[2] or "").strip()
        label = (label_source[:60] + "…") if len(label_source) > 60 else label_source
        claims.append({
            "id": str(row[0]),
            "claim_type": row[1] or "",
            # 表示は日本語の種別名（語彙表の正本は core/element_vocab。未知は空）。
            "claim_type_label": claim_type_label(row[1]),
            # 内部 ID が混ざった本文は読める語に置き換える（表示投影層 DP2）。
            "label": mask_internal_ids(label),
        })
    return claims


def record_internalization(user_id: str, trace_id: str, reason: str) -> bool:
    """痕跡に「なぜ自分に重要か」(Internalization Prompt) を payload へ保存する（L3/内発的動機）。

    本人の痕跡のみ更新可。LLM は使わず、学習者の言語化テキストをそのまま保持する。
    """
    reason = (reason or "").strip()[:1000]
    if not reason:
        return False
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET payload = payload || jsonb_build_object('internalization', :reason),
                    last_seen_at = now()
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                RETURNING id
            """),
            {"reason": reason, "tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
        return row is not None
    except Exception as exc:
        session.rollback()
        logger.warning("record_internalization failed: %s", exc)
        return False
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 違和感（tension）— TensionMiningAgent (B層) Stage 2: ダイジェスト・本人確定
# ---------------------------------------------------------------------------
# P1: 確定は学習者本人のみ。P3: 候補・確定とも本人のみ可視（教員は個別行に触れない）。
# P4: dismiss は削除でなく status='dismissed' で保持する。

# ダイジェスト提示条件（設計書 §8/§9）
_TENSION_DIGEST_MIN_CONFIDENCE = 0.55
_TENSION_DIGEST_MAX_ITEMS = 3


def _record_tension_event(
    trace_id: str, old_status: str, new_status: str, user_id: str, metadata: dict | None = None,
) -> None:
    """tension の状態変更を theory_review_events に監査記録する（entity_type='tension'）。

    実体は共通ヘルパー ``record_review_event``（提案7の一本化）。
    """
    record_review_event(AUDIT_ENTITY_TENSION, str(trace_id), old_status, new_status, user_id, metadata)


def get_tension_digest(user_id: str, course_id: str) -> dict:
    """本人の status='candidate' かつ confidence>=0.55 を新しい順に最大3件返す。

    confidence の数値は返さない（学習者に数値スコアを見せない原則の準用）。
    件数バッジ・ランキング化はしない（P7）。
    """
    from core.tension.schema import TENSION_TYPE_LABELS

    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id, payload
                FROM interest_traces
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
                  AND kind = 'tension' AND status = 'candidate'
                  AND COALESCE((payload->>'confidence')::float, 0.0) >= :minc
                ORDER BY created_at DESC
                LIMIT :lim
            """),
            {
                "uid": user_id, "cid": course_id,
                "minc": _TENSION_DIGEST_MIN_CONFIDENCE, "lim": _TENSION_DIGEST_MAX_ITEMS,
            },
        ).fetchall()
    except Exception as exc:
        logger.warning("get_tension_digest failed: %s", exc)
        rows = []
    finally:
        session.close()

    items = []
    for r in rows:
        payload = r[1] if isinstance(r[1], dict) else (json.loads(r[1]) if r[1] else {})
        ttype = payload.get("tension_type", "unclassified")
        items.append({
            "trace_id": str(r[0]),
            "paraphrase": payload.get("paraphrase", ""),
            "evidence_quote": payload.get("text", ""),
            "tension_type_label": TENSION_TYPE_LABELS.get(ttype, TENSION_TYPE_LABELS["unclassified"]),
            # 旧行は予約 topic id（``_discussion``）を context_label に焼き込んでいる。
            # 読み時に表示名へ変換する（行は書き換えない）。
            "context_label": _learner_context_label(course_id, payload.get("context_label", "")),
        })
    return {"course_id": course_id, "items": items}


def _learner_context_label(course_id: str | None, label) -> str:
    """学習者向け context_label の読み時変換（予約 topic id を表示名へ。行は書き換えない）。"""
    from core.topic_labels import reserved_topic_label

    text = str(label or "")
    return reserved_topic_label(course_id, text) or text


def confirm_tension_trace(user_id: str, trace_id: str, learner_text: str = "") -> dict | None:
    """候補を本人が引き受ける: candidate → open（learner_text ありなら articulated）。

    本人の痕跡のみ更新可。状態変更は theory_review_events に監査記録する。
    """
    learner_text = (learner_text or "").strip()[:1000]
    new_status = "articulated" if learner_text else "open"
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET status = :new_status,
                    payload = payload || jsonb_build_object('learner_text', CAST(:ltext AS text)),
                    last_seen_at = now()
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                  AND kind = 'tension' AND status = 'candidate'
                RETURNING id
            """),
            {"new_status": new_status, "ltext": learner_text, "tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("confirm_tension_trace failed: %s", exc)
        return None
    finally:
        session.close()
    if row is None:
        return None
    _record_tension_event(trace_id, "candidate", new_status, user_id,
                          {"articulated": bool(learner_text)})
    return {"trace_id": str(trace_id), "status": new_status}


def dismiss_tension_trace(user_id: str, trace_id: str) -> dict | None:
    """本人が「違う」と判定: candidate → dismissed（行は残す。P4）。"""
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET status = 'dismissed', last_seen_at = now()
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                  AND kind = 'tension' AND status = 'candidate'
                RETURNING id
            """),
            {"tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("dismiss_tension_trace failed: %s", exc)
        return None
    finally:
        session.close()
    if row is None:
        return None
    _record_tension_event(trace_id, "candidate", "dismissed", user_id)
    return {"trace_id": str(trace_id), "status": "dismissed"}


def record_learner_articulated_tension(
    user_id: str,
    course_id: str,
    topic_id: str,
    text: str,
    context_label: str = "",
    origin: str = "",
) -> dict | None:
    """本人が自分の言葉で書いた理解・引っかかりを tension として1行記録する。

    LLM 候補（``status='candidate'``）を経由しない点が
    ``confirm_tension_trace`` との違い。着地画面の「今日の理解を自分の言葉で」の
    ように、本人の記述そのものが起点になる導線で使う。違和感を生成するのは人間で
    あるという不変条項（P1）はここでも保たれる — LLM は一切関与しない。

    ``status='articulated'`` は ``TENSION_OWNED_STATUSES``（本人が引き受けた状態）に
    含まれるため、この行はそのまま個人知識ネットワークのノードになる。
    空文字は記録しない（None を返す）。
    """
    text = (text or "").strip()[:1000]
    if not text:
        return None
    payload = {"learner_text": text, "self_articulated": True}
    if origin:
        payload["origin"] = origin
    trace_id = record_interest_trace(
        user_id, course_id, topic_id,
        kind="tension",
        text=text,
        context_label=context_label,
        extra_payload=payload,
        status="articulated",
    )
    if trace_id is None:
        return None
    # 監査（P5 相当）: 候補経由ではないので old_status は空文字にする。
    _record_tension_event(trace_id, "", "articulated", user_id,
                          {"origin": origin} if origin else None)
    return {"trace_id": str(trace_id), "status": "articulated"}


# ---------------------------------------------------------------------------
# コーパス回遊層 Phase D — 地図の端への関心信号
# 正本: docs/features/corpus_roaming_design.md §7（CR6 / CR8 / CR10）。
# migration 0（interest_traces の kind 'frontier_interest' に相乗り）。kind の
# 露出宣言は core/trace_registry.py（TR1）。
# ---------------------------------------------------------------------------

#: 端への関心はコースに属さない（コース非依存の回遊）。course_id 列は NOT NULL の
#: ため、コース id と衝突しないセンチネルを使う（help_usage の "_ui" と同型）。
CORPUS_TRACE_COURSE_ID = "_corpus"


def record_frontier_interest(
    user_id: str, domain_key: str, ring: str, region_id: str = ""
) -> str | None:
    """「この先を知りたい」の1タップを記録する（本人の明示操作のみ — CR6）。

    本文・質問文は持たない（payload は ``domain_key`` / ``region_id`` / ``ring`` のみ）。
    閲覧・滞在の暗黙計測を関心として扱わないため、書き込み経路はこの1本だけにする。
    記録は ``record_interest_trace`` の唯一入口を経由する（TR1）。
    """
    domain_key = (domain_key or "").strip()
    if not domain_key:
        return None
    return record_interest_trace(
        user_id,
        CORPUS_TRACE_COURSE_ID,
        None,
        kind="frontier_interest",
        text="",
        context_label="",
        extra_payload={
            "domain_key": domain_key,
            "region_id": (region_id or "").strip(),
            "ring": (ring or "").strip(),
        },
        status="open",
    )


def withdraw_frontier_interest(user_id: str, trace_id: str) -> bool:
    """関心の取り消し（``status='dismissed'`` 遷移のみ — 行削除しない, CR8）。

    本人の行だけを対象にする（他人の行は 0 行更新 = False → 呼び出し側は 404）。
    """
    trace_id = (trace_id or "").strip()
    if not trace_id:
        return False
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                   SET status = 'dismissed'
                 WHERE id = CAST(:tid AS uuid)
                   AND user_id = CAST(:uid AS uuid)
                   AND kind = 'frontier_interest'
                 RETURNING id
            """),
            {"tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
        return row is not None
    except Exception as exc:
        session.rollback()
        logger.warning("withdraw_frontier_interest failed: %s", exc)
        return False
    finally:
        session.close()


def aggregate_frontier_interest(domain_key: str | None = None) -> list[dict]:
    """端への関心の教員向け k-匿名集約（§7。個人・時系列・順位を出さない）。

    集計単位は ``domain_key × region_id × ring``。閾値・レンジは
    ``core/privacy.py`` の共通ゲート（k=3 / 3-5 / 6-10 / 11+）に委譲し、
    ``n < k`` の行は**返さない**。取り消し済み（``status='dismissed'``）は数えない。
    生の件数・user_id・時刻は一切返さない（CR3 / CR6）。
    """
    from core.privacy import bucket_count_range, meets_k_anonymity

    clauses = ["kind = 'frontier_interest'", "status = 'open'"]
    params: dict = {}
    key = (domain_key or "").strip()
    if key:
        clauses.append("payload->>'domain_key' = :domain_key")
        params["domain_key"] = key

    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(f"""
                SELECT COALESCE(payload->>'domain_key', '') AS domain_key,
                       COALESCE(payload->>'region_id', '')  AS region_id,
                       COALESCE(payload->>'ring', '')       AS ring,
                       COUNT(DISTINCT user_id)              AS learners
                  FROM interest_traces
                 WHERE {" AND ".join(clauses)}
                 GROUP BY 1, 2, 3
                 ORDER BY 1, 2, 3
            """),
            params,
        ).fetchall()
    except Exception as exc:
        logger.warning("aggregate_frontier_interest failed: %s", exc)
        rows = []
    finally:
        session.close()

    out: list[dict] = []
    for row in rows:
        learners = int(row[3] or 0)
        if not meets_k_anonymity(learners):
            continue
        out.append({
            "domain_key": str(row[0] or ""),
            "region_id": str(row[1] or ""),
            "ring": str(row[2] or ""),
            "range_label": bucket_count_range(learners),
        })
    return out


def _tension_connect_component_viewable(user_id: str, component_id: str) -> bool:
    """connect 先の component が本人にとって閲覧可能な document に属するかを検証する。

    Phase P（個人知識ネットワーク）の journey が connected tension の component アンカーから
    ``theory_component_graphs`` / 同一性リンクを辿れるようになったため、connect 時点で
    不正・閲覧不可な component 参照を弾く（設計書 §6 / PN-7 の fail-closed をここでも担保する）。

    ``theory_components`` は document_id 列を持たず ``source_scope`` JSONB に格納する
    （``routes/theory_components.py::_normalize_source_scope`` と同じ規約）。component_id が
    UUID として不正・component が存在しない・document が特定できない場合はすべて
    安全側（不可）に倒す。
    """
    session = _pg_session()
    try:
        try:
            row = session.execute(
                sa_text(
                    "SELECT source_scope->>'document_id' FROM theory_components_live "
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {"id": component_id},
            ).fetchone()
        except Exception:
            return False
    finally:
        session.close()
    document_id = str(row[0]) if row and row[0] else None
    if not document_id:
        return False
    return resolve_document_access(user_id, document_id).can_view


def connect_tension_trace(
    user_id: str, trace_id: str, component_id: str = "", edge_id: str = "",
) -> dict | None:
    """確定済み tension をグラフ上の node/edge に接続する: → connected（後続フェーズ）。

    candidate からの直接 connect は許さない（本人の confirm を経ること。P1）。
    ``component_id`` を指定する場合、本人が閲覧できる document に属する theory_component
    でなければ拒否する（不正・閲覧不可な component 参照を持つ trace から、Phase P の
    journey が閲覧不可 document の情報を漏らさないための事前検証。PN-7）。

    本人が connect 操作で明示的に指定した ID は ``payload.connected_refs`` に書く。
    LLM 候補生成時点で書かれる ``payload.target_refs``（``core/tension/worker.py``）とは
    別キーであり、こちらは後方互換・他機能（D1-5 素朴な問いの計器化 `core/doubt/naive_signal.py`
    等）のため変更せず引き続き追記する。Phase P の個人ネットワーク導出
    （``core/personal_graph/derive.py``）は ``connected_refs`` のみをアンカー・橋の根拠に使い、
    本人が接続していない LLM 候補由来の ``target_refs`` を使わない（PN-3）。
    """
    component_id = (component_id or "").strip()
    edge_id = (edge_id or "").strip()
    if not component_id and not edge_id:
        return None
    if component_id and not _tension_connect_component_viewable(user_id, component_id):
        return None
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET status = 'connected',
                    payload = jsonb_set(
                        jsonb_set(
                            payload,
                            '{target_refs}',
                            COALESCE(payload->'target_refs', '{}'::jsonb) || jsonb_build_object(
                                'component_ids',
                                COALESCE(payload->'target_refs'->'component_ids', '[]'::jsonb)
                                    || CASE WHEN :comp <> '' THEN jsonb_build_array(CAST(:comp AS text)) ELSE '[]'::jsonb END,
                                'edge_ids',
                                COALESCE(payload->'target_refs'->'edge_ids', '[]'::jsonb)
                                    || CASE WHEN :edge <> '' THEN jsonb_build_array(CAST(:edge AS text)) ELSE '[]'::jsonb END
                            )
                        ),
                        '{connected_refs}',
                        jsonb_build_object(
                            'component_ids',
                            COALESCE(payload->'connected_refs'->'component_ids', '[]'::jsonb)
                                || CASE WHEN :comp <> '' THEN jsonb_build_array(CAST(:comp AS text)) ELSE '[]'::jsonb END,
                            'edge_ids',
                            COALESCE(payload->'connected_refs'->'edge_ids', '[]'::jsonb)
                                || CASE WHEN :edge <> '' THEN jsonb_build_array(CAST(:edge AS text)) ELSE '[]'::jsonb END
                        )
                    ),
                    last_seen_at = now()
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                  AND kind = 'tension' AND status IN ('open', 'articulated')
                RETURNING status
            """),
            {"comp": component_id, "edge": edge_id, "tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("connect_tension_trace failed: %s", exc)
        return None
    finally:
        session.close()
    if row is None:
        return None
    _record_tension_event(trace_id, "open/articulated", "connected", user_id,
                          {"component_id": component_id, "edge_id": edge_id})
    return {"trace_id": str(trace_id), "status": "connected"}


# ---------------------------------------------------------------------------
# 構造帰属（structure_anchor）— StructureAnchorAgent Stage 2: ダイジェスト・本人確定
# ---------------------------------------------------------------------------
# 行の status は触らない（問い自体は確定済み。候補なのは帰属だけなので、確定状態は
# payload.structure_anchor.attribution_source のみで管理する）。

# ダイジェスト提示条件（worker.DIGEST_* と同値。循環 import を避けてここに持つ）
_ANCHOR_DIGEST_MIN_CONFIDENCE = 0.55
_ANCHOR_DIGEST_MAX_ITEMS = 3


def _record_anchor_event(
    trace_id: str, old_status: str, new_status: str, user_id: str, metadata: dict | None = None,
) -> None:
    """帰属の状態変更を theory_review_events に監査記録する（entity_type='structure_anchor'）。

    実体は共通ヘルパー ``record_review_event``（提案7の一本化）。
    """
    record_review_event(AUDIT_ENTITY_STRUCTURE_ANCHOR, str(trace_id), old_status, new_status, user_id, metadata)


def get_anchor_digest(user_id: str, course_id: str) -> dict:
    """本人の帰属候補（llm_candidate・active・confidence>=0.55）を新しい順に最大3件返す。

    「この疑問は◯◯についてでしたか？」の確認カード用。confidence の数値は返さない
    （学習者に数値スコアを見せない原則の準用。P7）。
    """
    from core.structure_anchor.schema import ANCHOR_TYPE_LABELS, DOUBT_TYPE_LABELS

    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id, payload
                FROM interest_traces
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
                  AND kind = 'question'
                  AND status <> 'superseded'  -- 機能3: 差し替え済み往復の帰属候補は出さない
                  AND payload->'structure_anchor'->>'attribution_source' = 'llm_candidate'
                  AND COALESCE(payload->'structure_anchor'->>'status', 'active') = 'active'
                  AND COALESCE((payload->'structure_anchor'->>'confidence')::float, 0.0) >= :minc
                ORDER BY created_at DESC
                LIMIT :lim
            """),
            {
                "uid": user_id, "cid": course_id,
                "minc": _ANCHOR_DIGEST_MIN_CONFIDENCE, "lim": _ANCHOR_DIGEST_MAX_ITEMS,
            },
        ).fetchall()
    except Exception as exc:
        logger.warning("get_anchor_digest failed: %s", exc)
        rows = []
    finally:
        session.close()

    items = []
    for r in rows:
        payload = r[1] if isinstance(r[1], dict) else (json.loads(r[1]) if r[1] else {})
        anchor = payload.get("structure_anchor") or {}
        atype = anchor.get("anchor_type", "segment")
        dtype = anchor.get("doubt_type", "unclassified")
        items.append({
            "trace_id": str(r[0]),
            "question_text": payload.get("text", ""),
            "anchor_type": atype,
            "anchor_type_label": ANCHOR_TYPE_LABELS.get(atype, atype),
            "anchor_label": anchor.get("anchor_label", ""),
            "doubt_type": dtype,
            "doubt_type_label": DOUBT_TYPE_LABELS.get(dtype, DOUBT_TYPE_LABELS["unclassified"]),
            "evidence_quote": anchor.get("evidence_quote", ""),
            "context_label": payload.get("context_label", ""),
        })
    return {"course_id": course_id, "items": items}


def confirm_anchor_trace(
    user_id: str,
    trace_id: str,
    doubt_type: str = "",
    anchor_type: str = "",
    anchor_id: str = "",
    anchor_label: str = "",
) -> dict | None:
    """帰属を本人が確定/訂正する: → attribution_source='confirmed'（P1）。

    引数の doubt_type / anchor_type / anchor_id / anchor_label が与えられた場合は
    その値で訂正する。structure_anchor が無い痕跡（方法Cの1タップ確定）には、
    payload.position_anchor の segment から最小のアンカーを新規作成する。
    """
    from core.structure_anchor.schema import (
        ANCHOR_TYPES,
        ATTRIBUTION_CONFIRMED,
        DOUBT_TYPES,
        build_anchor_payload,
    )

    doubt_type = (doubt_type or "").strip()
    anchor_type = (anchor_type or "").strip()
    if doubt_type and doubt_type not in DOUBT_TYPES:
        return None
    if anchor_type and anchor_type not in ANCHOR_TYPES:
        return None

    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT payload FROM interest_traces
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                  AND kind IN ('question', 'misconception')
            """),
            {"tid": trace_id, "uid": user_id},
        ).fetchone()
        if row is None:
            return None
        payload = row[0] if isinstance(row[0], dict) else (json.loads(row[0]) if row[0] else {})
        anchor = payload.get("structure_anchor") or {}
        old_source = anchor.get("attribution_source", "")
        if not anchor:
            # 方法C: 帰属未生成のまま本人が doubt_type を申告 → segment 縮退で新規作成
            pos = payload.get("position_anchor") or {}
            seg = pos.get("segment_id")
            anchor = build_anchor_payload(
                anchor_type="segment",
                anchor_id=f"seg_{seg}" if seg is not None else "",
                anchor_label=payload.get("context_label", ""),
                doubt_type=doubt_type or "unclassified",
                attribution_source=ATTRIBUTION_CONFIRMED,
                reason="learner_declared_via_confirm_prompt",
                confidence=1.0,
            )
        else:
            if doubt_type:
                anchor["doubt_type"] = doubt_type
            if anchor_type:
                anchor["anchor_type"] = anchor_type
                anchor["anchor_id"] = (anchor_id or "").strip()
                anchor["anchor_label"] = (anchor_label or "").strip()[:80]
            elif anchor_id:
                anchor["anchor_id"] = anchor_id.strip()
                if anchor_label:
                    anchor["anchor_label"] = anchor_label.strip()[:80]
            anchor["attribution_source"] = ATTRIBUTION_CONFIRMED
            anchor["status"] = "active"
        result = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET payload = jsonb_set(payload, '{structure_anchor}', CAST(:anchor AS jsonb)),
                    last_seen_at = now()
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                RETURNING id
            """),
            {"anchor": json.dumps(anchor, ensure_ascii=False), "tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("confirm_anchor_trace failed: %s", exc)
        return None
    finally:
        session.close()
    if result is None:
        return None
    _record_anchor_event(trace_id, old_source or "(none)", "confirmed", user_id,
                         {"doubt_type": anchor.get("doubt_type", ""),
                          "anchor_type": anchor.get("anchor_type", ""),
                          "corrected": bool(doubt_type or anchor_type or anchor_id)})
    return {"trace_id": str(trace_id), "structure_anchor": anchor}


def dismiss_anchor_trace(user_id: str, trace_id: str) -> dict | None:
    """本人が帰属候補を「違う」と判定: structure_anchor.status='dismissed'（保持する。P4）。

    行の status・問い本文には触らない（問い自体は有効なまま）。
    """
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET payload = jsonb_set(
                        payload, '{structure_anchor,status}', '"dismissed"'::jsonb),
                    last_seen_at = now()
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                  AND payload->'structure_anchor' IS NOT NULL
                  AND payload->'structure_anchor'->>'attribution_source' = 'llm_candidate'
                RETURNING id
            """),
            {"tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("dismiss_anchor_trace failed: %s", exc)
        return None
    finally:
        session.close()
    if row is None:
        return None
    _record_anchor_event(trace_id, "llm_candidate", "dismissed", user_id)
    return {"trace_id": str(trace_id), "anchor_status": "dismissed"}


# ---------------------------------------------------------------------------
# 個人知識ネットワーク — 「地図には反映しない/地図に戻す」(UX proposal §6)
# ---------------------------------------------------------------------------
# tension/anchor の dismiss（候補の当落判定）とは独立した「表示除外」フラグ。
# 行削除・status 変更ではなく payload.map_excluded を立てるだけ（P4: 情報を落とさない）。
# 導出側フィルタ（core/personal_graph/derive.py）が payload.map_excluded を見て
# 個人知識ネットワークの表示から外す（別実装。本関数は書き込みのみを担当する）。


def set_trace_map_exclusion(user_id: str, trace_id: str, excluded: bool) -> dict | None:
    """本人が痕跡の個人知識ネットワーク表示を除外/復帰する。

    対象は本人の tension/question 行のみ（他人の行・対象外 kind・存在しない trace_id は
    None を返し、呼び出し側で 404 とする）。status・structure_anchor.status には触れない
    （地図から消えるだけで digest・軌跡・既存機能の扱いは不変）。
    """
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE interest_traces
                SET payload = jsonb_set(payload, '{map_excluded}', to_jsonb(CAST(:excluded AS boolean))),
                    last_seen_at = now()
                WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
                  AND kind IN ('tension', 'question')
                RETURNING kind
            """),
            {"excluded": excluded, "tid": trace_id, "uid": user_id},
        ).fetchone()
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("set_trace_map_exclusion failed: %s", exc)
        return None
    finally:
        session.close()
    if row is None:
        return None
    kind = row[0]
    entity_type = AUDIT_ENTITY_TENSION if kind == "tension" else AUDIT_ENTITY_STRUCTURE_ANCHOR
    old_status, new_status = (
        ("included_in_map", "excluded_from_map") if excluded
        else ("excluded_from_map", "included_in_map")
    )
    record_review_event(
        entity_type, str(trace_id), old_status, new_status, user_id,
        {"action": "map_exclude" if excluded else "map_restore", "map_excluded": excluded},
    )
    return {"trace_id": str(trace_id), "map_excluded": excluded}


def get_trace_map_exclusion_flags(user_id: str, course_id: str) -> dict[str, bool]:
    """本人の痕跡のうち ``payload.map_excluded`` が真の trace_id 集合を返す。

    interest-traces 一覧（``get_interest_traces``）は既存関数を変更せず、ルート側で
    この関数の結果とマージして "map_excluded" フィールドを1つ足すだけにする
    （UX proposal §6: 地図には反映しない/地図に戻す）。
    """
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id
                FROM interest_traces
                WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid
                  AND kind IN ('tension', 'question')
                  AND payload->>'map_excluded' = 'true'
            """),
            {"uid": user_id, "cid": course_id},
        ).fetchall()
    except Exception as exc:
        logger.warning("get_trace_map_exclusion_flags failed: %s", exc)
        return {}
    finally:
        session.close()
    return {str(r[0]): True for r in rows}


def get_graph_element_context(
    course_data: dict,
    chunk_id: str,
    element_id: str,
    element_type: str | None = None,
    element_label: str | None = None,
    *,
    allowed_document_ids: "set[str] | list[str] | None",
) -> dict:
    """EXPLAIN_GRAPH_ELEMENT 用にチャンク、グラフ説明、関連教材を集める。

    レビュー確定の修正1（セキュリティ / DM2）: 主チャンククエリは chunk_id だけで
    引いており、受講中の学習者が任意の chunk_id を送るだけで他教員の Private 論文の
    本文・数式・knowledge_graph 由来の説明を取得できていた（そこから
    ``element_explanations`` の承認済み説明や ``student_stumble_events`` の記帳先まで
    他人の document に届いていた）。``get_chunk_passage`` / ``get_chunk_claim_refs`` と
    同じ流儀で ``allowed_document_ids`` を**必須キーワード引数**にし、主チャンククエリの
    WHERE で強制する:

      - ``None``: 無フィルタ（テスト・本番未接続コード専用）
      - 空集合: SQL を発行せず即座に ``{}``（fail-closed）
      - 非空集合: SQL 内 ``c.document_id = ANY(...)`` で強制

    呼び出し元（``routes/learning.py::_generate_graph_element_explanation``）は
    ``get_chunk_claim_refs`` と同じ意味論の複合集合（コース sources ∪ 本人可視 document）を
    渡す。範囲外の chunk_id は「チャンクが見つからない」（呼び出し側 404）に落ちる。

    secondary の ``related_chunks`` は従来どおり ``course_source_material_ids`` で
    スコープ済み（コース教材のみ）。
    """
    if allowed_document_ids is not None and len(allowed_document_ids) == 0:
        return {}

    material_ids = course_source_material_ids(course_data)
    session = _pg_session()
    try:
        main_params: dict = {"chunk_id": chunk_id}
        doc_filter_sql = ""
        if allowed_document_ids is not None:
            doc_filter_sql = "AND c.document_id = ANY(CAST(:doc_ids AS uuid[]))"
            main_params["doc_ids"] = list(allowed_document_ids)
        row = session.execute(
            sa_text(f"""
                SELECT c.id, c.text, c.display_text, c.formulas, c.material_id,
                       COALESCE(d.title, d.filename, '') AS source_title,
                       d.knowledge_graph, d.uploaded_by, c.source_metadata
                FROM chunks c
                LEFT JOIN documents d ON c.document_id = d.id
                WHERE c.id = CAST(:chunk_id AS uuid)
                {doc_filter_sql}
                LIMIT 1
            """),
            main_params,
        ).fetchone()
        if not row:
            return {}

        raw_text = row[2] or row[1] or ""
        raw_formulas = row[3] if row[3] else []
        normalized_text, formulas = _normalize_formulas(raw_text, raw_formulas)
        graph = _json_obj(row[6])
        source_metadata = _json_obj(row[8])
        graph_description = ""
        resolved_label = element_label or element_id
        target_formula = None
        target_citation = None
        target_reference = None

        if element_type == "citation":
            key = element_id.removeprefix("bib:")
            for citation in source_metadata.get("tex_citations", []) if isinstance(source_metadata.get("tex_citations"), list) else []:
                if not isinstance(citation, dict) or str(citation.get("key") or "") != key:
                    continue
                target_citation = citation
                bib = citation.get("bib") if isinstance(citation.get("bib"), dict) else {}
                resolved_label = _citation_label(key, bib)
                graph_description = _format_citation_description(key, bib)
                break

        if element_type == "reference":
            key = element_id.removeprefix("ref:")
            for ref in source_metadata.get("tex_refs", []) if isinstance(source_metadata.get("tex_refs"), list) else []:
                if not isinstance(ref, dict) or str(ref.get("key") or "") != key:
                    continue
                target_reference = ref
                resolved_label = f"参照 {key}"
                graph_description = f"TeX ソース内の \\\\ref / \\\\eqref 参照です。参照キー: {key}"
                break

        if element_type == "formula":
            for formula in formulas:
                if not isinstance(formula, dict):
                    continue
                fid = str(formula.get("id") or "").strip()
                latex = str(formula.get("latex") or "").strip()
                if fid == element_id or fid == element_label or element_id in (fid, latex):
                    target_formula = {
                        "id": fid,
                        "latex": latex,
                        "is_display": formula.get("is_display", True),
                    }
                    resolved_label = "この数式"
                    break
            if target_formula is None and len(formulas) == 1 and isinstance(formulas[0], dict):
                formula = formulas[0]
                target_formula = {
                    "id": str(formula.get("id") or "").strip(),
                    "latex": str(formula.get("latex") or "").strip(),
                    "is_display": formula.get("is_display", True),
                }
                resolved_label = "この数式"

        if element_type == "relationship" or (element_type != "formula" and ":" in element_id):
            for rel in graph.get("relationships", []) or []:
                if not isinstance(rel, dict):
                    continue
                rel_id = f"{rel.get('source')}:{rel.get('relation', 'RELATED_TO')}:{rel.get('target')}"
                if rel_id == element_id:
                    graph_description = str(rel.get("description") or "")
                    resolved_label = resolved_label or rel_id
                    break
        else:
            for concept in graph.get("concepts", []) or []:
                if not isinstance(concept, dict):
                    continue
                cid = str(concept.get("id") or concept.get("name") or "")
                name = str(concept.get("name") or cid)
                if cid == element_id or name == element_id or name == element_label:
                    graph_description = str(concept.get("description") or "")
                    resolved_label = name
                    break

        related_chunks: list[dict] = []
        if material_ids:
            placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
            params = {
                "chunk_id": chunk_id,
                "label": f"%{resolved_label}%",
                "limit": 3,
                **{f"mid_{i}": mid for i, mid in enumerate(material_ids)},
            }
            related_rows = session.execute(
                sa_text(f"""
                    SELECT c.id, c.text, COALESCE(d.title, d.filename, '') AS source_title
                    FROM chunks c
                    LEFT JOIN documents d ON c.document_id = d.id
                    WHERE c.material_id IN ({placeholders})
                      AND c.id != CAST(:chunk_id AS uuid)
                      AND c.text ILIKE :label
                    ORDER BY c.chunk_index ASC
                    LIMIT :limit
                """),
                params,
            ).fetchall()
            related_chunks = [
                {
                    "id": str(r[0]),
                    "text": r[1],
                    "source_title": r[2] or "教材",
                }
                for r in related_rows
                if r[1]
            ]

        return {
            "chunk_id": str(row[0]),
            "chunk_text": normalized_text,
            "formulas": formulas,
            "material_id": row[4] or "",
            "source_title": row[5] or "教材",
            "instructor_id": str(row[7]) if row[7] else None,
            "element_id": element_id,
            "element_type": element_type or "concept",
            "element_label": resolved_label,
            "target_formula": target_formula,
            "target_citation": target_citation,
            "target_reference": target_reference,
            "graph_description": graph_description,
            "related_chunks": related_chunks,
        }
    finally:
        session.close()


def record_student_stumble_event(
    *,
    instructor_id: str | None,
    student_id: str,
    course_id: str,
    material_id: str | None,
    chunk_id: str | None,
    element_id: str | None,
    element_label: str | None,
    event_type: str,
    user_message: str | None = None,
    generated_explanation: str | None = None,
) -> None:
    """教員向け教材改善フィードバックとして、説明要求や不足イベントを記録する。"""
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO student_stumble_events (
                    instructor_id, student_id, course_id, material_id, chunk_id,
                    element_id, element_label, event_type, user_message, generated_explanation
                )
                VALUES (
                    CAST(:instructor_id AS uuid), CAST(:student_id AS uuid), :course_id,
                    :material_id, CAST(:chunk_id AS uuid), :element_id, :element_label,
                    :event_type, :user_message, :generated_explanation
                )
            """),
            {
                "instructor_id": instructor_id,
                "student_id": student_id,
                "course_id": course_id,
                "material_id": material_id,
                "chunk_id": chunk_id,
                "element_id": element_id,
                "element_label": element_label,
                "event_type": event_type,
                "user_message": user_message,
                "generated_explanation": generated_explanation,
            },
        )
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to record student stumble event: %s", exc)
    finally:
        session.close()


# ---------------------------------------------------------------------------
# PDF processing helpers
# ---------------------------------------------------------------------------


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """PDFからテキストを抽出する。PyMuPDFを使用。"""
    import fitz  # PyMuPDF

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    text_parts = []
    for page in doc:
        text_parts.append(page.get_text())
    doc.close()
    return "\n".join(text_parts).replace("\x00", "")


def extract_pdf_pages(pdf_bytes: bytes) -> list[dict]:
    """PDFからページ単位のテキストを抽出する。"""
    import fitz  # PyMuPDF

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages = []
    for i, page in enumerate(doc, start=1):
        pages.append({"page": i, "text": page.get_text().replace("\x00", "")})
    doc.close()
    return pages


def _safe_dsl_value(value: str) -> str:
    cleaned = str(value or "").strip()
    cleaned = cleaned.replace("(", "[").replace(")", "]").replace(":", "-")
    return cleaned[:80] or "Concept"


def _node_var(value: str, index: int) -> str:
    base = "".join(ch.lower() for ch in str(value or "") if ch.isalnum())
    if not base:
        base = f"v{index}"
    if base[0].isdigit():
        base = "v" + base
    return base[:16]


def _synthesize_smiles_dsl(edges: list[dict]) -> str:
    node_vars: dict[str, str] = {}

    def _var(node: str) -> str:
        if node not in node_vars:
            node_vars[node] = _node_var(node, len(node_vars))
        return node_vars[node]

    parts: list[str] = []
    for edge in edges[:24]:
        source = str(edge.get("source") or "").strip()
        target = str(edge.get("target") or "").strip()
        if not source or not target:
            continue
        predicate = str(edge.get("core_predicate") or edge.get("relation") or "RELATED_TO").upper()
        domain_verb = str(edge.get("domain_verb") or predicate.lower()).replace(":", "-")
        polarity = str(edge.get("polarity") or "+")
        is_core = bool(edge.get("is_core", True))
        arrow = f"==[{predicate}:{domain_verb}:{polarity}]=>" if is_core else f"-[{predicate}:{domain_verb}:{polarity}]->"
        parts.append(
            f"({_var(source)}:Resource:{_safe_dsl_value(source)}) "
            f"{arrow} "
            f"({_var(target)}:Resource:{_safe_dsl_value(target)})"
        )
    return " ".join(parts)


def _paper_structure_to_knowledge_graph(structure: PaperStructure) -> dict:
    data = structure.model_dump(mode="json")
    abstract = data.get("abstract_structure") or {}
    edges = abstract.get("edges") if isinstance(abstract.get("edges"), list) else []
    smiles_dsl = str(abstract.get("smiles_dsl") or "").strip()
    if not smiles_dsl and edges:
        smiles_dsl = _synthesize_smiles_dsl(edges)
        abstract["smiles_dsl"] = smiles_dsl

    variables = abstract.get("variables") if isinstance(abstract.get("variables"), list) else []
    concepts = [
        {
            "id": _node_var(str(v), i),
            "name": str(v),
            "description": "",
            "type": "concept",
        }
        for i, v in enumerate(variables)
    ]
    relationships = [
        {
            "source": str(edge.get("source") or ""),
            "target": str(edge.get("target") or ""),
            "relation": str(edge.get("core_predicate") or "RELATED_TO"),
            "description": str(edge.get("domain_verb") or ""),
        }
        for edge in edges
        if edge.get("source") and edge.get("target")
    ]
    return {
        "title": data.get("title") or structure.title,
        "domain": data.get("domain") or "",
        "concepts": concepts,
        "relationships": relationships,
        "abstract_structure": abstract,
        "key_equations": data.get("key_equations") or [],
        "chapters": [],
    }


def build_knowledge_graph(text: str, title: str) -> dict:
    """抽出したテキストからDSLベースのナレッジグラフを構築する。"""
    structured_prompt = f"""以下の教材テキストから PaperStructure を抽出してください。

教材タイトル: {title}

教材テキスト:
{text[:12000]}

要件:
- abstract_structure.variables に主要概念・物理量・理論枠組みを入れる
- abstract_structure.edges に概念間の CONTAINS / REQUIRES / DEFINES / MEASURES / CAUSES / CORRELATES / EQUIVALENT 関係を入れる
- abstract_structure.smiles_dsl は必ず非空にする
- DSL のノードは必ず (varID:OntologyType:value) 形式にする
- CONTAINS 関係がある場合は edges に必ず含める
- 物理論文では MathematicalObject, PhysicalPhenomenon, TheoreticalFramework, Theorem, Symmetry, Particle を優先する
"""

    try:
        structure = generate_text_with_structured_output(
            messages=[{"role": "user", "content": structured_prompt}],
            response_format=PaperStructure,
        )
        graph = _paper_structure_to_knowledge_graph(structure)
        return graph  # smiles_dsl がなくても返す。呼び出し元で合成・プレースホルダーを処理する
    except Exception as exc:
        logger.warning("Structured knowledge graph extraction failed: %s", exc, exc_info=True)

    prompt = f"""以下の教材テキストから知識グラフを構築してください。

**教材タイトル:** {title}

**教材テキスト (抜粋):**
{text[:8000]}

以下のJSON形式で出力してください:
{{
  "title": "教材タイトル",
  "domain": "分野名",
  "concepts": [
    {{
      "id": "concept_1",
      "name": "概念名",
      "description": "概念の説明",
      "type": "definition|theorem|method|example"
    }}
  ],
  "relationships": [
    {{
      "source": "concept_1",
      "target": "concept_2",
      "relation": "REQUIRES|CONTAINS|CAUSES|DEFINES|EXTENDS|APPLIES_TO",
      "description": "関係の説明"
    }}
  ],
  "abstract_structure": {{
    "variables": ["concept_1", "concept_2"],
    "edges": [
      {{
        "source": "concept_1",
        "target": "concept_2",
        "core_predicate": "CONTAINS|REQUIRES|CAUSES|DEFINES|EXTENDS|APPLIES_TO",
        "domain_verb": "contains",
        "polarity": "+",
        "is_core": true
      }}
    ],
    "smiles_dsl": "(concept_1:Resource:概念名) ==[CONTAINS:contains:+]=> (concept_2:Resource:下位概念名)"
  }},
  "chapters": [
    {{
      "title": "章タイトル",
      "concepts": ["concept_1", "concept_2"],
      "topics": [
        {{
          "id": "topic_1",
          "title": "トピックタイトル",
          "concepts": ["concept_1"]
        }}
      ]
    }}
  ]
}}"""

    # 取り出しは共通実装へ委譲（フェンス・前後プロース・最外ブレース）。失敗時は
    # 従来どおり空グラフへ縮退する（教材登録そのものは止めない）。
    parsed = json_call(
        prompt,
        call=generate_text,
        temperature=0.2,
        degraded=None,
        log_label="knowledge graph extraction",
    )
    if parsed is None:
        return {"title": title, "concepts": [], "relationships": [], "chapters": []}
    return parsed


# ---------------------------------------------------------------------------
# Embedding 制約
# ---------------------------------------------------------------------------
# Vertex AI の text-embedding 系モデルは
#   - 1 入力あたり最大 ~2048 トークン
#   - 1 リクエストあたり最大 ~20000 トークン (バッチ合計)
# の制約を持つ。日本語や数式を含む論文ではトークン密度が高く、
# 文字数だけで判定するとこの上限を超えやすい。
# 安全側に倒した推定として「2 文字 = 1 トークン」を仮定し、
# チャンク自体を超過させない/バッチ合計が上限を超えないように制御する。
EMBEDDING_MAX_INPUT_TOKENS = 2000   # 1 入力あたりの安全上限 (Vertex AI 2048 に対して余裕)
EMBEDDING_MAX_BATCH_TOKENS = 18000  # 1 リクエスト合計の安全上限 (Vertex AI 20000 に対して余裕)
EMBEDDING_BATCH_MAX_ITEMS = 50      # 1 リクエストあたりの最大アイテム数


def _estimate_tokens(text: str) -> int:
    """テキストのトークン数を保守的に見積もる。

    日本語・数式を含む可能性があるため、1 トークン = 約 2 文字と仮定する
    (英語では実際にはもっと少ないが、過大評価で安全側に倒す)。
    """
    if not text:
        return 0
    return max(1, (len(text) + 1) // 2)


# 段落 → 改行 → 文末 → 空白 の優先順で分割を試みる。
_SPLIT_SEPARATORS: tuple[str, ...] = (
    "\n\n",   # 段落
    "\n",     # 改行
    "。",     # 日本語句点
    ". ",     # 英文末
    "！",
    "？",
    "; ",
    "、",
    ", ",
    " ",      # 空白 (最後のフォールバック)
)


def _split_with_separator(text: str, separator: str) -> list[str]:
    """指定セパレータで分割するが、セパレータを各セグメント末尾に残す。"""
    if not separator or separator not in text:
        return [text]
    parts: list[str] = []
    remaining = text
    while True:
        idx = remaining.find(separator)
        if idx == -1:
            if remaining:
                parts.append(remaining)
            break
        end = idx + len(separator)
        parts.append(remaining[:end])
        remaining = remaining[end:]
    return parts


def _split_oversize_segment(segment: str, max_chars: int) -> list[str]:
    """max_chars を超える単一セグメントを、自然な境界で再分割する。"""
    if len(segment) <= max_chars:
        return [segment]
    for sep in _SPLIT_SEPARATORS:
        if sep in segment:
            sub_parts = _split_with_separator(segment, sep)
            if len(sub_parts) > 1:
                # 分割結果を再帰的に max_chars 以下に揃える。
                result: list[str] = []
                for sub in sub_parts:
                    if len(sub) <= max_chars:
                        result.append(sub)
                    else:
                        result.extend(_split_oversize_segment(sub, max_chars))
                return result
    # 全セパレータで分割できなかった場合は文字単位で強制分割。
    return [segment[i:i + max_chars] for i in range(0, len(segment), max_chars)]


def chunk_text(
    text: str,
    chunk_size: int = 1000,
    overlap: int = 100,
    max_chars: int | None = None,
) -> list[str]:
    """テキストを段落・文・空白などの自然な境界で分割する。

    Parameters
    ----------
    text : str
        対象テキスト。
    chunk_size : int
        ターゲットとなるチャンク文字数 (これを超えたら次のチャンクを開始)。
    overlap : int
        隣接チャンク間のオーバーラップ文字数。
    max_chars : int | None
        ハード上限。1 チャンクが Embedding API の 1 入力上限を超えないようにする。
        既定では ``EMBEDDING_MAX_INPUT_TOKENS`` 相当の文字数 (2 文字/トークン換算)。
    """
    if max_chars is None:
        max_chars = EMBEDDING_MAX_INPUT_TOKENS * 2  # 1 トークン ≒ 2 文字 (保守的)
    # max_chars と chunk_size の関係を保つ (chunk_size が max_chars を超えないように)。
    chunk_size = min(chunk_size, max_chars)

    if not text:
        return []

    # 1) まず段落で大きく分け、長すぎるものは更に細かく分割する。
    raw_segments = _split_with_separator(text, "\n\n")
    segments: list[str] = []
    for seg in raw_segments:
        if len(seg) > max_chars:
            segments.extend(_split_oversize_segment(seg, max_chars))
        else:
            segments.append(seg)

    # 2) chunk_size に届くまでセグメントを連結してチャンクを作る。
    chunks: list[str] = []
    current = ""
    for seg in segments:
        if not seg:
            continue
        if not current:
            current = seg
            continue
        if len(current) + len(seg) <= chunk_size:
            current += seg
        else:
            stripped = current.strip()
            if stripped:
                chunks.append(stripped)
            # オーバーラップ: 直前チャンクの末尾を引き継いで文脈を維持する。
            if overlap > 0 and len(current) > overlap:
                tail = current[-overlap:]
                # オーバーラップ + 次セグメントが max_chars を超えないようにする。
                if len(tail) + len(seg) <= max_chars:
                    current = tail + seg
                else:
                    current = seg
            else:
                current = seg
    if current.strip():
        chunks.append(current.strip())

    return chunks


def chunk_pdf_pages(
    pages: list[dict],
    chunk_size: int = 1000,
    overlap: int = 100,
    max_chars: int | None = None,
) -> list[dict]:
    """ページ単位テキストをチャンク化し、ページ範囲を保持する。

    Embedding API の入力トークン上限を超えないよう、段落・文・改行などの
    自然な境界でチャンクを区切る。
    """
    if max_chars is None:
        max_chars = EMBEDDING_MAX_INPUT_TOKENS * 2

    full = ""
    spans: list[dict] = []
    for page in pages:
        page_text = str(page.get("text") or "")
        start = len(full)
        full += page_text + "\n"
        spans.append({"page": page.get("page"), "start": start, "end": len(full)})

    if not full.strip():
        return []

    text_chunks = chunk_text(full, chunk_size=chunk_size, overlap=overlap, max_chars=max_chars)

    # 各チャンクに対応するページ範囲を、テキスト内出現位置から逆引きする。
    chunks: list[dict] = []
    cursor = 0
    for chunk in text_chunks:
        idx = full.find(chunk, cursor)
        if idx == -1:
            # オーバーラップにより strip されている可能性があるため、先頭一致でフォールバック。
            head = chunk[:64]
            idx = full.find(head, cursor) if head else -1
        if idx == -1:
            chunk_start = cursor
            chunk_end = cursor + len(chunk)
        else:
            chunk_start = idx
            chunk_end = idx + len(chunk)
            cursor = max(cursor, chunk_end - overlap)

        touched = [
            span["page"]
            for span in spans
            if span["page"] and span["start"] < chunk_end and span["end"] > chunk_start
        ]
        chunks.append({
            "text": chunk,
            "page_start": min(touched) if touched else None,
            "page_end": max(touched) if touched else None,
        })
    return chunks


def _build_embedding_batches(
    texts: list[str],
    *,
    max_batch_tokens: int = EMBEDDING_MAX_BATCH_TOKENS,
    max_input_tokens: int = EMBEDDING_MAX_INPUT_TOKENS,
    max_items: int = EMBEDDING_BATCH_MAX_ITEMS,
) -> list[list[int]]:
    """インデックスのバッチ列を、トークン推定に基づいて構築する。

    各バッチは ``max_batch_tokens`` を超えず、
    各入力は ``max_input_tokens`` を超えないように切り詰める前提で
    呼び出し側がチャンク分割済みであることを期待する
    (チャンクが超過する場合でも、単独で 1 バッチに分けることでリクエスト自体は通す)。
    """
    batches: list[list[int]] = []
    current: list[int] = []
    current_tokens = 0
    for i, text in enumerate(texts):
        est = _estimate_tokens(text)
        # 単独でバッチ上限を超える場合でも、1 アイテムだけのバッチとして送る。
        if est >= max_batch_tokens:
            if current:
                batches.append(current)
                current = []
                current_tokens = 0
            batches.append([i])
            continue
        if current and (
            current_tokens + est > max_batch_tokens
            or len(current) >= max_items
        ):
            batches.append(current)
            current = []
            current_tokens = 0
        current.append(i)
        current_tokens += est
    if current:
        batches.append(current)
    return batches


def _extract_chunk_structure_metadata(knowledge_graph: object) -> tuple[str | None, object | None, object | None]:
    """knowledge_graph から chunks に保存する構造メタデータを取り出す。"""
    graph = _json_obj(knowledge_graph)
    abstract = graph.get("abstract_structure") if isinstance(graph.get("abstract_structure"), dict) else {}

    smiles_dsl = str(abstract.get("smiles_dsl") or graph.get("smiles_dsl") or "").strip() or None

    variables: object | None = abstract.get("variables") or None
    if variables is None:
        concepts = graph.get("concepts")
        if isinstance(concepts, list) and concepts:
            variables = [
                {
                    "id": c.get("id") or c.get("name"),
                    "name": c.get("name") or c.get("id"),
                    "type": c.get("type"),
                    "description": c.get("description"),
                }
                for c in concepts
                if isinstance(c, dict)
            ]

    edge_candidates = abstract.get("edges")
    if not isinstance(edge_candidates, list):
        edge_candidates = graph.get("relationships") if isinstance(graph.get("relationships"), list) else []

    if not smiles_dsl and edge_candidates:
        smiles_dsl = _synthesize_smiles_dsl(edge_candidates) or None

    ancestors = _build_ancestors_from_edges(edge_candidates)

    return smiles_dsl, variables, ancestors or None


def _edge_predicate(edge: dict) -> str:
    return str(
        edge.get("core_predicate")
        or edge.get("relation")
        or edge.get("predicate")
        or ""
    ).upper()


def _build_ancestors_from_edges(edges: object) -> dict[str, list[str]]:
    """CONTAINS エッジから child -> ancestors のマップを構築する。"""
    if not isinstance(edges, list):
        return {}

    parent_of: dict[str, set[str]] = {}
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        if _edge_predicate(edge) != "CONTAINS":
            continue
        source = str(edge.get("source") or "").strip()
        target = str(edge.get("target") or "").strip()
        if source and target:
            parent_of.setdefault(target, set()).add(source)

    def _get_ancestors(node: str, visited: set[str] | None = None) -> list[str]:
        visited = visited or set()
        if node in visited:
            return []
        visited.add(node)
        result: list[str] = []
        for parent in sorted(parent_of.get(node, set())):
            result.append(parent)
            result.extend(_get_ancestors(parent, visited))
        return result

    return {
        child: ancestors
        for child in parent_of
        if (ancestors := _get_ancestors(child))
    }


def embed_chunks(
    material_id: str,
    doc_id: str,
    chunks: list[str] | list[dict],
    knowledge_graph: object | None = None,
) -> int:
    """テキストチャンクをembeddingしてPostgreSQLに保存する。

    Returns:
        実際にDBに保存できたチャンク数

    Raises:
        Exception: embedding生成またはDB保存に失敗した場合（呼び出し元で要ハンドリング）
    """
    embedded_count = 0
    records = [
        c if isinstance(c, dict) else {"text": c, "page_start": None, "page_end": None}
        for c in chunks
    ]

    # Embedding API の 1 入力上限を超えそうなチャンクは、ここで再分割する。
    # チャンク化の段階で対策はしているが、将来の入力経路に備えた最終ガード。
    safe_records: list[dict] = []
    for record in records:
        text_value = str(record.get("text") or "")
        if _estimate_tokens(text_value) <= EMBEDDING_MAX_INPUT_TOKENS:
            safe_records.append(record)
            continue
        sub_texts = chunk_text(
            text_value,
            chunk_size=EMBEDDING_MAX_INPUT_TOKENS * 2,
            overlap=0,
            max_chars=EMBEDDING_MAX_INPUT_TOKENS * 2,
        )
        for sub in sub_texts:
            safe_records.append({
                "text": sub,
                "page_start": record.get("page_start"),
                "page_end": record.get("page_end"),
            })
    records = safe_records

    smiles_dsl, variables, ancestors = _extract_chunk_structure_metadata(knowledge_graph)
    total = len(records)
    all_texts = [str(item.get("text") or "") for item in records]
    batches = _build_embedding_batches(all_texts)
    try:
        progress = 0
        for batch_indices in batches:
            batch = [records[k] for k in batch_indices]
            batch_texts = [all_texts[k] for k in batch_indices]
            batch_tokens = sum(_estimate_tokens(t) for t in batch_texts)
            logger.info(
                "Embedding batch items=%d est_tokens=%d (progress %d/%d) for material %s",
                len(batch), batch_tokens, progress, total, material_id,
            )
            embeddings = generate_embeddings(batch_texts)
            session = _pg_session()
            try:
                for j, embedding in enumerate(embeddings):
                    record = batch[j]
                    chunk_id = uuid.uuid4()
                    session.execute(
                        sa_text("""
                            INSERT INTO chunks (
                                id, document_id, chunk_index, text, embedding,
                                material_id, page_start, page_end,
                                smiles_dsl, variables, ancestors
                            )
                            VALUES (
                                :id, CAST(:doc_id AS uuid), :idx, :text, :embedding,
                                :material_id, :page_start, :page_end,
                                :smiles_dsl, CAST(:variables AS jsonb), CAST(:ancestors AS jsonb)
                            )
                        """),
                        {
                            "id": chunk_id,
                            "doc_id": doc_id,
                            "idx": batch_indices[j],
                            "text": record.get("text") or "",
                            "embedding": str(embedding),
                            "material_id": material_id,
                            "page_start": record.get("page_start"),
                            "page_end": record.get("page_end"),
                            "smiles_dsl": smiles_dsl,
                            "variables": json.dumps(variables, ensure_ascii=False) if variables is not None else None,
                            "ancestors": json.dumps(ancestors, ensure_ascii=False) if ancestors is not None else None,
                        },
                    )
                session.commit()
                embedded_count += len(batch)
                progress += len(batch)
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

        logger.info(
            "Embedded %d / %d chunks for material %s",
            embedded_count, total, material_id,
        )
        return embedded_count
    except Exception as exc:
        logger.exception(
            "Embedding failed for material %s after saving %d / %d chunks: %s",
            material_id, embedded_count, total, exc,
        )
        raise  # 呼び出し元の process_material_background に伝搬させる


def process_material_background(
    material_id: str,
    doc_id: str,
    filename: str,
    pdf_bytes: bytes,
    task_id: str | None = None,
    cartridge_id: str | None = None,
    source_kind: str = "pdf",
    options: dict | None = None,
    user_id: str | None = None,
) -> None:
    """バックグラウンドで新Agent Pipelineを実行する (issue #226)。

    Stages:
        save_pdf → document_structure → figure_image_extraction →
        source_chunking → source_embedding → paper_skeleton → rhetorical_role
        → claim_qualification → equation_semantics → figure_table_semantics
        → apparatus_semantics → thesis_reconstruction → dsl_linking
        → dsl_embedding → component_assembly
        → persist_claims_components_graph → completed

    各ステージ完了時に background_tasks.result_data["stage"] を更新する。
    旧 build_knowledge_graph / chunk_pdf_pages ベースの導線は廃止。

    ``options``（画像パイプライン §3-2）はアップロード時オプションのスナップ
    ショット（例: ``{"analyze_images": True}``）。``run_document_pipeline`` へ
    そのまま受け渡し、``document_analysis_runs.options`` に保存される。

    ``cartridge_id``（分野・提案 C1）も ``run_document_pipeline`` へそのまま渡す。
    ``None`` は未指定（env → 分野中立）、``""`` は「指定しない」の明示選択
    （env へフォールバックしない）。値は既存列
    ``document_analysis_runs.cartridge_id`` に入る。
    """
    from core.document_pipeline import PipelineStageError, run_document_pipeline

    with _material_lock:
        _material_status[material_id] = {
            "status": "processing",
            "filename": filename,
        }

    if task_id:
        update_background_task(task_id, "processing", result_data={"stage": "started"})

    # 元ソースを MinIO に保存（pipeline は一時ファイルに書き出すが正本は MinIO）
    try:
        if source_kind == "tex_archive":
            suffix = ".tgz" if filename.lower().endswith(".tgz") else ".tar.gz"
            _get_storage().upload_bytes(
                "raw-papers",
                f"uploads/{material_id}{suffix}",
                pdf_bytes,
                content_type="application/gzip",
            )
        else:
            _get_storage().upload_pdf("raw-papers", f"uploads/{material_id}.pdf", pdf_bytes)
        logger.info("Source saved to MinIO for material=%s kind=%s", material_id, source_kind)
    except Exception as _storage_exc:
        logger.warning(
            "Failed to save source to MinIO for material=%s: %s", material_id, _storage_exc,
        )

    def _on_stage(stage: str, info: dict) -> None:
        if task_id:
            payload = {"stage": stage}
            payload.update(info or {})
            update_background_task(task_id, "processing", result_data=payload)

    try:
        result = run_document_pipeline(
            pdf_bytes=pdf_bytes,
            document_id=doc_id,
            material_id=material_id,
            filename=filename,
            source_kind=source_kind,
            cartridge_id=cartridge_id,
            user_id=user_id,
            progress_callback=_on_stage,
            options=options,
        )

        # documents テーブルの最終ステータスを更新
        session = _pg_session()
        try:
            session.execute(
                sa_text("""
                    UPDATE documents
                    SET status = 'completed',
                        chunk_count = :chunk_count,
                        updated_at = now()
                    WHERE id = CAST(:doc_id AS uuid)
                """),
                {"doc_id": doc_id, "chunk_count": result.chunk_count},
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with _material_lock:
            _material_status[material_id]["status"] = "completed"

        if task_id:
            update_background_task(task_id, "completed", result_data={
                "material_id": material_id,
                "doc_id": doc_id,
                "chunk_count": result.chunk_count,
                "claim_count": result.claim_count,
                "component_count": result.component_count,
                "dsl_node_count": result.dsl_node_count,
                "dsl_edge_count": result.dsl_edge_count,
                "stage": "completed",
            })

        logger.info(
            "Material processing completed: material=%s doc=%s filename=%s "
            "chunks=%d claims=%d components=%d",
            material_id, doc_id, filename,
            result.chunk_count, result.claim_count, result.component_count,
        )

    except Exception as exc:
        stage = getattr(exc, "stage", "unknown") if isinstance(exc, PipelineStageError) else "unknown"
        logger.exception(
            "Material processing FAILED at stage=%s: material=%s doc=%s filename=%s: %s",
            stage, material_id, doc_id, filename, exc,
        )
        with _material_lock:
            _material_status[material_id]["status"] = "failed"

        error_msg = f"[{stage}] {exc}" if stage != "unknown" else str(exc)
        if task_id:
            update_background_task(
                task_id,
                "failed",
                error_message=error_msg,
                result_data={"stage": stage},
            )

        # documents.status を 'failed' に更新する（ここでの失敗も明示的にログする）
        try:
            session = _pg_session()
            try:
                session.execute(
                    sa_text(
                        "UPDATE documents SET status = 'failed', updated_at = now() "
                        "WHERE id = CAST(:doc_id AS uuid)"
                    ),
                    {"doc_id": doc_id},
                )
                session.commit()
            except Exception:
                session.rollback()
            finally:
                session.close()
        except Exception as db_exc:
            # documents.status 更新まで失敗した場合はDBが不整合になるため critical で記録
            logger.critical(
                "CRITICAL: documents.status を 'failed' に更新できませんでした。"
                "DBが不整合状態の可能性があります。"
                " doc_id=%s material_id=%s error=%s",
                doc_id, material_id, db_exc,
            )


def reanalyze_course_structure_background(
    course_id: str,
    course_data: dict,
    task_id: str,
) -> None:
    """既存チャンクを維持したまま、コース教材の構造メタデータだけ再解析する。"""
    material_ids = list(dict.fromkeys(
        mid.strip() for mid in course_source_material_ids(course_data)
    ))

    total = len(material_ids)
    result_data = {
        "course_id": course_id,
        "total_materials": total,
        "processed_materials": 0,
        "updated_chunks": 0,
        "errors": 0,
        "progress": 0,
        "stage": "started",
    }
    update_background_task(task_id, "processing", result_data=result_data)

    if not material_ids:
        result_data["stage"] = "completed"
        update_background_task(task_id, "completed", result_data=result_data)
        return

    processed = 0
    updated_chunks = 0
    errors: list[str] = []

    # sources[].material_id には documents.id（UUID）が入っているコースもある。両形の
    # 突き合わせは core/document_refs に 1 回で委ねる（IK-0550）。解決に失敗したら
    # 各教材は「見つからない」として errors に残る（推測で別の教材を引かない）。
    resolved_docs: dict[str, dict] = {}
    try:
        session = _pg_session()
        try:
            resolved_docs = _document_refs.resolve_document_refs(session, material_ids)
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.warning("reanalyze_course_structure: document ref resolution failed", exc_info=True)

    for material_id in material_ids:
        try:
            resolved_doc = resolved_docs.get(material_id)
            row = None
            if resolved_doc:
                session = _pg_session()
                try:
                    row = session.execute(
                        sa_text("""
                            SELECT d.id, COALESCE(d.title, d.filename, d.source_path, '') AS title,
                                   string_agg(c.text, E'\n\n' ORDER BY c.chunk_index) AS full_text,
                                   COUNT(c.id) AS chunk_count
                            FROM documents d
                            LEFT JOIN chunks c ON c.document_id = d.id
                            WHERE d.id = CAST(:document_id AS uuid)
                            GROUP BY d.id, d.title, d.filename, d.source_path
                            LIMIT 1
                        """),
                        {"document_id": resolved_doc["document_id"]},
                    ).fetchone()
                finally:
                    session.close()

            if not row:
                raise RuntimeError(f"material not found: {material_id}")

            doc_id = str(row[0])
            title = row[1] or material_id
            full_text = row[2] or ""
            chunk_count = int(row[3] or 0)
            if not full_text.strip() or chunk_count == 0:
                raise RuntimeError(f"no chunks to analyze: {material_id}")

            result_data.update({
                "stage": "building_graph",
                "current_material_id": material_id,
            })
            update_background_task(task_id, "processing", result_data=result_data)

            knowledge_graph = build_knowledge_graph(full_text, title)
            smiles_dsl, variables, ancestors = _extract_chunk_structure_metadata(knowledge_graph)
            if not smiles_dsl:
                # LLM が DSL を生成できなかった場合は題名から最小限のプレースホルダーを生成する
                smiles_dsl = f"(doc:Resource:{_safe_dsl_value(title)})"
                logger.warning(
                    "smiles_dsl not generated for material %s, using placeholder", material_id
                )

            session = _pg_session()
            try:
                session.execute(
                    sa_text("""
                        UPDATE documents
                        SET knowledge_graph = CAST(:kg AS jsonb),
                            text_length = :text_length,
                            updated_at = now()
                        WHERE id = CAST(:doc_id AS uuid)
                    """),
                    {
                        "doc_id": doc_id,
                        "kg": json.dumps(knowledge_graph, ensure_ascii=False),
                        "text_length": len(full_text),
                    },
                )
                update_result = session.execute(
                    sa_text("""
                        UPDATE chunks
                        SET smiles_dsl = :smiles_dsl,
                            variables = CAST(:variables AS jsonb),
                            ancestors = CAST(:ancestors AS jsonb)
                        WHERE document_id = CAST(:doc_id AS uuid)
                    """),
                    {
                        "doc_id": doc_id,
                        "smiles_dsl": smiles_dsl,
                        "variables": json.dumps(variables, ensure_ascii=False) if variables is not None else None,
                        "ancestors": json.dumps(ancestors, ensure_ascii=False) if ancestors is not None else None,
                    },
                )
                session.commit()
                updated_chunks += int(update_result.rowcount or 0) if smiles_dsl else 0
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            processed += 1
        except Exception as exc:
            errors.append(f"{material_id}: {exc}")
            logger.warning("Structure reanalysis failed for material %s: %s", material_id, exc, exc_info=True)
        finally:
            done = processed + len(errors)
            result_data.update({
                "processed_materials": processed,
                "updated_chunks": updated_chunks,
                "errors": len(errors),
                "progress": int((done / total) * 100) if total else 100,
            })
            update_background_task(task_id, "processing", result_data=result_data)

    result_data.update({
        "stage": "completed",
        "processed_materials": processed,
        "updated_chunks": updated_chunks,
        "errors": len(errors),
        "progress": 100,
    })
    status = "completed" if not errors else "failed"
    update_background_task(
        task_id,
        status,
        result_data=result_data,
        error_message="; ".join(errors[:10]) if errors else None,
    )


# ---------------------------------------------------------------------------
# Course Builder session helpers
# ---------------------------------------------------------------------------


def save_cb_session(
    user_id: str,
    session_id: str,
    history: list[dict],
    course_draft: dict | None,
) -> bool:
    """コース構築セッションの履歴と draft を PostgreSQL に保存する。

    成否を bool で返す（正本: docs/features/assistant_common_infra_design.md §6）。
    例外は内部で catch して False を返す（ログは維持、呼び出し元へは伝播させない）。
    """
    try:
        session = _pg_session()
        try:
            session.execute(
                sa_text("""
                    UPDATE course_builder_sessions
                    SET history = CAST(:history AS jsonb),
                        course_draft = CAST(:course_draft AS jsonb),
                        updated_at = now()
                    WHERE id = :session_id AND user_id = CAST(:user_id AS uuid)
                """),
                {
                    "session_id": session_id,
                    "user_id": user_id,
                    "history": json.dumps(history, ensure_ascii=False),
                    "course_draft": (
                        json.dumps(course_draft, ensure_ascii=False)
                        if course_draft is not None else None
                    ),
                },
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        return True
    except Exception:
        logger.exception("Failed to save course builder session %s", session_id)
        return False
