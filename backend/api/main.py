"""Episteme Graph — 学習支援APIサーバー。

大学院生の学習プロセスを支援し、文献から抽出した知識をグラフ構造で管理する。
コース管理・RAGチャット・進捗追跡・認証・PDF教材管理を統合的に担当する。

Endpoints
---------
POST /api/auth/login                                            ログイン
GET  /api/auth/me                                               現在のユーザー情報
POST /api/learning/courses                                      コースを新規作成
GET  /api/learning/courses                                      コース一覧 (公開テンプレート含む)
GET  /api/learning/courses/{course_id}                          コース詳細
PUT  /api/learning/courses/{course_id}                          コースを更新
DELETE /api/learning/courses/{course_id}                        コースを削除
GET  /api/learning/courses/{course_id}/progress                 進捗データ
POST /api/learning/courses/{course_id}/enroll                   公開コースに受講登録
GET  /api/learning/courses/{cid}/topics/{tid}/chat              チャット履歴
POST /api/learning/courses/{cid}/topics/{tid}/chat              RAGチャット
POST /api/admin/materials/upload                                PDF教材アップロード
GET  /api/admin/materials                                       教材一覧
GET  /api/admin/materials/{material_id}                         教材詳細(グラフ構造)
POST /api/admin/course-builder/sessions                         コース構築セッション作成
GET  /api/admin/course-builder/sessions                         セッション一覧
GET  /api/admin/course-builder/sessions/{session_id}            セッション取得
PUT  /api/admin/course-builder/sessions/{session_id}            セッション更新
POST /api/admin/course-builder/chat                             コース構築AIチャット
GET  /api/admin/courses/{course_id}/groups                      コースに紐づくグループ権限一覧 (Issue #125)
POST /api/admin/courses/{course_id}/groups                      コースにグループ権限を付与 (viewer/editor)
DELETE /api/admin/courses/{course_id}/groups/{group_id}         コースからグループ権限を削除
POST /api/admin/users/student                                   学生アカウント作成 (TEACHER)
POST /api/admin/users/teacher                                   教員アカウント作成 (SYSTEM_ADMIN)
POST /api/groups                                                グループ作成
GET  /api/groups                                                自グループ一覧
GET  /api/groups/{group_id}                                     グループ詳細
POST /api/groups/{group_id}/members                             ユーザーを直接招待
POST /api/groups/join-by-code                                   招待コードで参加
GET  /api/me/invitations                                        自分宛ての招待一覧
POST /api/me/invitations/{inv}/accept                           招待を承諾
GET  /healthz                                                   ヘルスチェック
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text as sa_text

from dependencies import _hash_password
from routes import auth, learning, admin, lecture, groups, error_logs, export as export_routes
from routes import figure_presentation as figure_presentation_routes
from routes import element_explanations as element_explanations_routes
from routes import atlas as atlas_routes
from routes import atlas_edges as atlas_edges_routes
from routes import atlas_gaps as atlas_gaps_routes
from routes import atlas_vectors as atlas_vectors_routes
from routes import atlas_view as atlas_view_routes
from routes import doubt as doubt_routes
from routes import reconstruction as reconstruction_routes
from routes import course_prerequisites as course_prerequisites_routes
from routes import cartridge_shape as cartridge_shape_routes
from routes import reference_health as reference_health_routes
from routes import seminar_brief as seminar_brief_routes
from routes import simulation_bridge as simulation_bridge_routes
from routes import simulation_lab as simulation_lab_routes
from routes import visual_explainer as visual_explainer_routes
from routes import theory_part_names as theory_part_names_routes
from routes import method_cards as method_cards_routes
from routes import method_cards_learning as method_cards_learning_routes
from routes import attack_patterns as attack_patterns_routes
from routes import attack_patterns_learning as attack_patterns_learning_routes
from routes import paper_compare as paper_compare_routes
from routes import knowledge_space as knowledge_space_routes
from routes import knowledge_space_voice as knowledge_space_voice_routes
from routes import visual_explainer_audio as visual_explainer_audio_routes
from routes import visual_explainer_video as visual_explainer_video_routes
from routes import discuss_observation as discuss_observation_routes
from routes import cycle as cycle_routes
from routes import descent as descent_routes
from routes import library as library_routes
from routes import llm_usage as llm_usage_routes
from routes import llm_models as llm_models_routes
from routes import personal_map as personal_map_routes
from routes import my_records as my_records_routes
from routes import my_profile as my_profile_routes  # IK-1007: 人に見せる名前（本人のみ）
from routes import landscape as landscape_routes
from routes import paper_discovery as paper_discovery_routes
from routes import corpus as corpus_routes
from routes import indicators as indicators_routes
from routes import disclosure as disclosure_routes
from routes import workbench as workbench_routes  # 作業台（workbench_design.md・本人のみ）
from routes import reading_paths as reading_paths_routes  # 紹介の枠（reading_path_design.md）
# Tier 3-17c: 旧 routes/admin.py 末尾で `router.include_router(...)` されていた
# 子ルーター群を、admin.py 経由の二段ネストではなく main.py から直接
# `/api/admin` prefix でフラットにマウントする（下記「ルーターのマウント」参照）。
# Tier 3-17c 導入当時は13本だったが、以降の機能追加でここに登録されるルーターは
# 増え続けている——正確な本数は下記の `app.include_router(..., prefix="/api/admin")`
# 呼び出しを数えること（数値をコメントに固定すると陳腐化する）。
from routes.lecture_studio import router as _lecture_studio_router
from routes.theory_components import router as _theory_components_router
from routes.cartridges import router as _cartridges_router
from routes.revisions import router as _revisions_router
from routes.admin_assistant import admin_router as _admin_assistant_router
from routes.admin_assistant import help_kb_router as _help_kb_router
from routes.versioning import router as _versioning_router
from routes.status import router as _status_router
from routes.notifications import router as _notifications_router
from routes.deliberation import router as _deliberation_router
from routes.teaching_figures import router as _teaching_figures_router
from core.config import get_settings as _get_settings
from core.postgres import get_session as _pg_session, check_connection as _pg_check
from core.migrations import run_migrations

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
error_logs.install_error_log_capture()


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def _lifespan(application: FastAPI):
    """起動時に migration 適用 → システム管理者アカウント初期化 → 各種シードを行う（PostgreSQL）。

    DDL の正本は ``backend/db/*.sql``（``core/migrations.py::run_migrations()`` が
    番号順に適用する。旧 ``_run_migrations()`` のインライン DDL は廃止済み）。
    """
    _ADMIN_PASSWORD = _get_settings().admin_password
    if not _ADMIN_PASSWORD:
        logger.critical("CRITICAL: ADMIN_PASSWORD is not set in .env.")
        sys.exit(1)

    # PostgreSQL の起動を待つ（最大30秒）
    max_retries = 10
    for attempt in range(max_retries):
        try:
            run_migrations()

            # Administrator ユーザー作成は migration 適用後に行う
            # （フレッシュ DB では users テーブルがランナー実行後に初めて存在するため）。
            session = _pg_session()
            try:
                existing = session.execute(
                    sa_text("SELECT id FROM users WHERE display_name = 'Administrator' LIMIT 1")
                ).fetchone()
                if not existing:
                    admin_id = uuid.uuid4()
                    hashed_pw = _hash_password(_ADMIN_PASSWORD)
                    session.execute(
                        sa_text("""
                            INSERT INTO users (id, email, display_name, role, password_hash)
                            VALUES (:id, 'admin@system.local', 'Administrator', 'admin', :pw)
                        """),
                        {"id": admin_id, "pw": hashed_pw},
                    )
                    session.commit()
                    logger.info("Created system administrator account 'Administrator' (id=%s)", admin_id)
                else:
                    logger.info("System administrator account 'Administrator' already exists.")
            finally:
                session.close()

            # 前のプロセスが残した実行中タスクを失敗に倒す（IK-1397）。タスクはプロセス内の
            # スレッドなので、再起動後は誰も進めない。残すと同じ教材の再実行が 409 のままになる。
            try:
                from services import fail_orphaned_background_tasks

                orphaned = fail_orphaned_background_tasks()
                if orphaned:
                    logger.info("Marked %d orphaned background task(s) as failed", orphaned)
            except Exception:
                logger.warning("orphaned background task cleanup failed", exc_info=True)

            # 骨格 DB 管理化 (027): カートリッジ同梱の凍結骨格を一度だけ DB へ取り込む (冪等)
            atlas_session = _pg_session()
            try:
                from core import atlas_store

                atlas_store.import_bundled_skeletons(atlas_session)
                atlas_session.commit()
            except Exception:  # noqa: BLE001
                atlas_session.rollback()
                logger.warning("bundled atlas skeleton import skipped", exc_info=True)
            finally:
                atlas_session.close()

            # Seed builtin schema types/predicates
            from core.schema_registry import seed_builtin_schema
            seed_builtin_schema()

            # ナレッジライブラリ（L層, migration 042）: カートリッジ同梱ライブラリの
            # 起動時冪等取込（atlas_skeletons と同じシードパターン）。seed 側は自身の
            # 例外を握る設計だが、念のため呼び出し側でも起動を止めない。
            try:
                from core.library import seed as _library_seed

                _library_seed.import_bundled_library()
            except Exception:  # noqa: BLE001
                logger.warning("bundled library seed import skipped", exc_info=True)

            # IK-0419: 題名の書き戻し（IK-0366）より前に解析された教材は、題名が
            # ファイル名・arXiv ID のまま残っている。採用 run の文書構造から題名が採れる
            # 教材だけを1回直す（冪等・人が付けた題名は上書きしない）。stable_key と同じく
            # 専用キーの advisory xact lock 配下で走らせ、失敗しても起動は止めない。
            try:
                from core.document_pipeline.persistence import (
                    DOCUMENT_TITLE_BACKFILL_LOCK_KEY,
                    backfill_document_titles_from_structure,
                )

                title_session = _pg_session()
                try:
                    title_session.execute(
                        sa_text("SELECT pg_advisory_xact_lock(:key)"),
                        {"key": DOCUMENT_TITLE_BACKFILL_LOCK_KEY},
                    )
                    fixed = backfill_document_titles_from_structure(title_session)
                    title_session.commit()
                    if fixed:
                        logger.info("documents: title backfill updated %d row(s)", fixed)
                except Exception:  # noqa: BLE001
                    title_session.rollback()
                    logger.warning("documents: title backfill skipped", exc_info=True)
                finally:
                    title_session.close()
            except Exception:  # noqa: BLE001
                logger.warning("documents: title backfill unavailable", exc_info=True)

            # 知識オブジェクト層（migration 078）: live 行の stable_key バックフィル。
            # fail-open — 失敗しても起動は続ける（旧行は stable_key NULL のまま残り、
            # 次回起動か次の再解析で付く）。対象ゼロなら何もしない（冪等）。
            #
            # migration と同じく **advisory lock（専用キー）配下**で走らせる（P1-R7）:
            # 複数レプリカ（uvicorn worker / 複数コンテナ）が同時起動すると、同じ NULL 行に
            # 対して両方がキーを計算し、同じ ``#n`` を取り合って部分一意索引
            # （uq_*_stable_key_live）で片方が落ちる。ロックを取れなかった側は待つ
            # （他プロセスが終われば対象ゼロになり、即座に抜ける）。
            #
            # ロックは **トランザクションスコープ（pg_advisory_xact_lock）** で取る。
            # ORM Session は commit のたびに接続をプールへ返すため、セッションスコープの
            # ``pg_advisory_lock`` を取って commit 後に ``pg_advisory_unlock`` を呼ぶと、
            # 解放が別の接続に乗って Postgres が
            # ``WARNING: you don't own a lock of type ExclusiveLock`` を出し、ロック本体は
            # 元の接続に握られたまま残る（2026-09-21 に起動ログで実測）。xact lock なら
            # バックフィルを含む単一トランザクションの commit / rollback で必ず外れ、
            # unlock の呼び出し自体が要らない（atlas_store / help_kb と同じ作法）。
            try:
                from core.knowledge_objects.backfill import (
                    BACKFILL_LOCK_KEY,
                    backfill_stable_keys,
                )

                ko_session = _pg_session()
                try:
                    ko_session.execute(
                        sa_text("SELECT pg_advisory_xact_lock(:key)"),
                        {"key": BACKFILL_LOCK_KEY},
                    )
                    counts = backfill_stable_keys(ko_session)
                    ko_session.commit()
                    if counts.get("claims") or counts.get("components"):
                        logger.info(
                            "knowledge_objects: stable_key backfill %s", counts
                        )
                except Exception:  # noqa: BLE001
                    ko_session.rollback()
                    logger.warning("knowledge_objects: stable_key backfill skipped", exc_info=True)
                finally:
                    ko_session.close()
            except Exception:  # noqa: BLE001
                logger.warning("knowledge_objects: stable_key backfill unavailable", exc_info=True)

            # M層（LLM モデル選択, migration 061）: 起動時冪等 env → DB シード取込
            # （設計書 §3 手順⑤→④）+ PolicyBackend を DB 実装へ差し替え。
            # fail-open — シード・差し替えのいずれが失敗しても NullPolicyBackend の
            # まま起動を継続する（env/tier 既定のみが効く Phase 0 相当の挙動）。
            try:
                from core import llm_policy as _llm_policy
                from core import llm_policy_store as _llm_policy_store

                seed_session = _pg_session()
                try:
                    inserted = _llm_policy_store.seed_env_policies(seed_session)
                    seed_session.commit()
                    logger.info("llm_policy: seeded %d system policy row(s) from env", inserted)
                except Exception:  # noqa: BLE001
                    seed_session.rollback()
                    logger.warning("llm_policy: env seed skipped", exc_info=True)
                finally:
                    seed_session.close()

                _llm_policy.set_policy_backend(_llm_policy_store.DbPolicyBackend())
            except Exception:  # noqa: BLE001
                logger.warning("llm_policy: DB backend activation skipped", exc_info=True)
            break
        except Exception as exc:
            if attempt < max_retries - 1:
                wait = 3 * (attempt + 1)
                logger.warning("PostgreSQL not ready (attempt %d/%d): %s. Retrying in %ds...", attempt + 1, max_retries, exc, wait)
                await asyncio.sleep(wait)
            else:
                logger.critical("Failed to connect to PostgreSQL after %d attempts.", max_retries)
                sys.exit(1)

    # V層（migration 037）: 削除猶予の定期スイーパを起動（best-effort。起動を止めない）
    try:
        from core.versioning import worker as _versioning_worker

        _versioning_worker.start_background_sweeper()
    except Exception:  # noqa: BLE001
        logger.warning("versioning sweeper startup skipped", exc_info=True)

    # 論文ディスカバリー層 Phase 2（migration 072）: 取り込みキューの worker を起動
    # （best-effort。教員がキューに積んだ行だけを処理する — PD1）
    try:
        import ingest_worker as _ingest_worker

        _ingest_worker.start_background_worker()
    except Exception:  # noqa: BLE001
        logger.warning("paper discovery ingest worker startup skipped", exc_info=True)

    # 状態管理・通知基盤（migration 038）: 遷移検知 watcher を起動（best-effort）
    try:
        from core.status import watcher as _status_watcher

        _status_watcher.start_watcher()
    except Exception:  # noqa: BLE001
        logger.warning("status watcher startup skipped", exc_info=True)

    # ヘルプKB（docs/manual）の起動時バリデーション（fail-open: 起動は止めない）
    try:
        from core.help_kb.validator import validate_manual

        for violation in validate_manual():
            logger.warning("help_kb manual validation: %s", violation)
    except Exception:  # noqa: BLE001
        logger.warning("help_kb manual validation skipped", exc_info=True)

    # 学習画面インスペクト・モード（migration 不要, §5.2/§9-2）: UI アンカー表
    # （core/help_kb/ui_anchors.py）の実在・audience 越境チェック（fail-open）。
    # validate_manual() とは独立に呼ぶ（理由は check_ui_anchor_mappings の docstring 参照）。
    try:
        from core.help_kb.validator import check_ui_anchor_mappings

        for violation in check_ui_anchor_mappings():
            logger.warning("help_kb ui_anchors validation: %s", violation)
    except Exception:  # noqa: BLE001
        logger.warning("help_kb ui_anchors validation skipped", exc_info=True)

    # 管理画面インスペクト・モード（migration 不要）: admin 用 UI アンカー表
    # （core/help_kb/admin_ui_anchors.py）の実在・audience 越境チェック（fail-open）。
    # check_ui_anchor_mappings と同じ理由で独立に呼ぶ（validator.py の
    # check_admin_ui_anchor_mappings docstring 参照）。
    try:
        from core.help_kb.validator import check_admin_ui_anchor_mappings

        for violation in check_admin_ui_anchor_mappings():
            logger.warning("help_kb admin_ui_anchors validation: %s", violation)
    except Exception:  # noqa: BLE001
        logger.warning("help_kb admin_ui_anchors validation skipped", exc_info=True)

    # カートリッジの形の宣言（concept_registry_design.md §8 / P3-7）の起動時検証
    # （fail-open）。expects.* が語彙表（core/schema.py）とずれていることを運用上の
    # 警告として出すだけで、解析の入口は止めない。
    try:
        from core.cartridge_shape import validate_all_shapes

        for violation in validate_all_shapes():
            logger.warning("cartridge shape validation: %s", violation)
    except Exception:  # noqa: BLE001
        logger.warning("cartridge shape validation skipped", exc_info=True)

    # ヘルプKB Phase 3: content-hash 監査記帳（変化時のみ・冪等、§2-3）と
    # ベクトル補助層の同期（全置換スナップショット、§5 Phase 3 ①）。
    # 記帳は軽いので同期実行、埋め込みは外部 API を呼ぶためバックグラウンド
    # スレッドで実行する（いずれも fail-open: 起動を止めない）。
    try:
        from core.help_kb.audit import record_snapshot_if_changed

        record_snapshot_if_changed()
    except Exception:  # noqa: BLE001
        logger.warning("help_kb snapshot audit skipped", exc_info=True)
    try:
        from core.help_kb.vector import sync_manual_vectors

        def _help_kb_vector_sync() -> None:
            try:
                result = sync_manual_vectors()
                logger.info("help_kb vector sync: %s", result)
            except Exception:  # noqa: BLE001
                logger.warning("help_kb vector sync failed", exc_info=True)

        threading.Thread(
            target=_help_kb_vector_sync, name="help-kb-vector-sync", daemon=True
        ).start()
    except Exception:  # noqa: BLE001
        logger.warning("help_kb vector sync startup skipped", exc_info=True)

    yield


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

app = FastAPI(title="Episteme Graph API", version="0.1.0", lifespan=_lifespan)
_cors_origins_raw = _get_settings().cors_origins
_cors_origins = _cors_origins_raw.split(",") if _cors_origins_raw != "*" else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
error_logs.register_error_log_middleware(app)

# ルーターのマウント
app.include_router(auth.router)
app.include_router(learning.router)
# #496 moved the figures list to figure_presentation so there is one
# registered GET operation (not two order-dependent handlers).  The legacy
# function remains importable for static/backward-compatibility tests.
admin.router.routes[:] = [
    route for route in admin.router.routes
    if not (
        getattr(route, "path", "") == "/api/admin/documents/{document_id}/figures"
        and "GET" in (getattr(route, "methods", set()) or set())
    )
]
app.include_router(figure_presentation_routes.router)
app.include_router(element_explanations_routes.router)
app.include_router(admin.router)
app.include_router(error_logs.router)
app.include_router(lecture.router)
app.include_router(groups.router)
app.include_router(export_routes.router)
app.include_router(atlas_routes.learning_router)
app.include_router(atlas_routes.report_router)
app.include_router(atlas_view_routes.router)
app.include_router(doubt_routes.learning_router)
app.include_router(reconstruction_routes.learning_router)
app.include_router(discuss_observation_routes.learning_router)
app.include_router(cycle_routes.learning_router)
app.include_router(descent_routes.learning_router)
app.include_router(library_routes.router)
app.include_router(llm_usage_routes.router)
app.include_router(llm_models_routes.router)
app.include_router(personal_map_routes.router)
app.include_router(personal_map_routes.me_router)
# わたしの記録（主権台帳v1、trace_registry_sovereignty_ledger_design.md §3.3）。
# 読み取り専用・本人のみ（/api/me 配下、personal_map.me_router と同型）。
app.include_router(my_records_routes.me_router)
# 人に見せる名前の登録（本人のみ・migration 094。IK-0848 / IK-1007）。
app.include_router(my_profile_routes.me_router)
# 作業台（workbench_design.md §5）。全ロール・本人のみ（/api/me/workbench 配下）。数（置けた・
# はみ出した・増減）を本人に見せるため LearnerDisplayRoute を付けない（WB6 / WB-O4）。
app.include_router(workbench_routes.me_router)
# 紹介の枠（reading_path_design.md §5）。書き手は research.work（route_capabilities.py で宣言）、
# 読み手は全ロール・LearnerDisplayRoute・読み取り専用。
app.include_router(reading_paths_routes.admin_router)
app.include_router(reading_paths_routes.learning_router)
# 知識ランドスケープ（knowledge_landscape_design.md §9.2）の学習者向け読み取り。
# ルーター自身が /api/learning プレフィックスを持つため追加 prefix は付けない。
app.include_router(landscape_routes.learning_router)
# 論文ディスカバリー層（paper_discovery_design.md §4.3、migration 071）。
# ルーター自身が /api/admin/discovery プレフィックスを持つため追加 prefix は付けない
# （landscape と同じ「直接登録」の扱い。admin.router には include しない）。
app.include_router(paper_discovery_routes.router)
# コーパス回遊層の学習者向け読み取り（corpus_roaming_design.md §4 / §6 / §7、
# migration 073）。ルーター自身が /api/learning プレフィックスを持つため追加
# prefix は付けない（コース非依存 — 可視性ゲートは CR1 の document 可視集合）。
app.include_router(corpus_routes.learning_router)
# 制度指標カタログ（indicator_governance_design.md、IG1）。**定義だけ**を返す
# 読み取り専用ルーターで、値は一切持たない。教員・管理者ゲートを掛けない
# （観察される側の学習者も定義を読めなければ「全当事者に公開」にならない）。
app.include_router(indicators_routes.router)
# 可視性6軸カタログ（disclosure_axes_design.md、DA3）。**宣言だけ**を返す読み取り専用
# ルーターで、値は一切持たない。外部 AI に何が送られるかを送っている当事者
# （学習者を含む）が読めなければ告知にならないため、ロールゲートを掛けない。
app.include_router(disclosure_routes.router)

# Tier 3-17c: 旧 routes/admin.py の `router.include_router(...)` 二段ネストを
# フラット化。以下の各ルーターは admin.router と同じ "/api/admin" prefix で
# 直接マウントする（URL・認可・レスポンスは従来と完全に不変）。Tier 3-17c 導入
# 当時は13本だったが、以降の機能追加でルーターは増え続けている——正確な本数は
# 本ブロック内で `prefix="/api/admin"` を指定した呼び出しを数えること。
app.include_router(_lecture_studio_router, prefix="/api/admin")
app.include_router(_theory_components_router, prefix="/api/admin")
app.include_router(_cartridges_router, prefix="/api/admin")
app.include_router(_revisions_router, prefix="/api/admin")
app.include_router(atlas_routes.router, prefix="/api/admin")
app.include_router(atlas_routes.admin_atlas_router, prefix="/api/admin")
app.include_router(atlas_routes.binding_router, prefix="/api/admin")
# カテゴリギャップ候補のレビュー（category_gap_candidates_design.md §5.4）。
# atlas_routes.router と同じ "/cartridges" 配下だがパスが衝突しないためフラット登録で足りる。
app.include_router(atlas_gaps_routes.router, prefix="/api/admin")
# 分野マップのベクトル係留（atlas_vector_anchoring_design.md §5 索引の状態・再構築 /
# §7 別名レジストリ。migration 074）。atlas_routes.router と同じ "/cartridges" 配下。
app.include_router(atlas_vectors_routes.router, prefix="/api/admin")
# 分野マップの関係表示（atlas_relation_edges_design.md §5 辺候補のレビュー・判断・
# 次版下書きへの反映。migration 076）。atlas_routes.router と同じ "/cartridges" 配下。
app.include_router(atlas_edges_routes.router, prefix="/api/admin")
app.include_router(doubt_routes.admin_router, prefix="/api/admin")
app.include_router(_admin_assistant_router, prefix="/api/admin")
app.include_router(reconstruction_routes.admin_router, prefix="/api/admin")
# ゼミ前ブリーフ（seminar_brief_mirroring_design.md §1）。読み時合成の admin API 1本
# （GET /api/admin/documents/{ref}/seminar-brief）。reconstruction.admin_router と同型。
app.include_router(seminar_brief_routes.admin_router, prefix="/api/admin")
app.include_router(discuss_observation_routes.admin_router, prefix="/api/admin")
# 検証シミュレーション層（simulation_bridge_design.md §6, migration 088）。理論プログラムの
# 生成・配線・sim-runner での実行・比較・台帳候補（/api/admin/simulation/...）。
# 既存 admin ルーターとパスが衝突しないためフラット登録で足りる（Tier 3-17c と同型）。
app.include_router(simulation_bridge_routes.admin_router, prefix="/api/admin")
# 検証シミュレーション層 v1.1「主語は学習者」（simulation_bridge_design.md §14, migration 089）。
# 学習者が作って試す「動かして確かめる」（/api/learning/...）。ルーター自身が /api/learning
# プレフィックスを持つ（cycle / descent と同型）。
app.include_router(simulation_lab_routes.learning_router)
# 論文の図解（paper_visual_explainer_design.md §11, migration 099）。教員向けの生成・確認
# （/api/admin/documents/{id}/visual-explainer ほか）と、図ごとの読み上げ音声（教員の生成・試聴 +
# 学習者のキャッシュ配信）。どのルーターも自分のプレフィックスを持つ（Tier 3-17c と同型）。
app.include_router(visual_explainer_routes.router)
# 理論モジュールの部品の短い名前（theory_architecture_diagram_design.md §12, migration 103）。教員の明示操作で AI の候補を作り、教員が確定する。
app.include_router(theory_part_names_routes.router)
# 手法のカード（method_cards_design.md §20.3）。教員向けの読み取り専用（GET のみ・LLM 0 回・migration なし）。
app.include_router(method_cards_routes.router)
# 手法のカード Phase 4（method_cards_design.md §11・MC-O1）: 学習者向けは凍結版のカードと
# 「まだ分からない」の痕跡だけ（/api/learning/...・LearnerDisplayRoute・LLM 0 回）。
app.include_router(method_cards_learning_routes.learning_router)
# 攻略の型のライブラリ（attack_pattern_library_design.md §9）。Phase 1 は教員向けの読み取り専用（GET のみ・LLM 0 回）。
app.include_router(attack_patterns_routes.router)
# 攻略の型のライブラリ Phase 3（同 §11・AK-O1）: 学習者向けは確定した読み取りの筋と凍結版のカードだけ
# （/api/learning/...・LearnerDisplayRoute・LLM 0 回・書き込みなし）。
app.include_router(attack_patterns_learning_routes.learning_router)
# 2 本の論文の部品を並べて比べる（paper_pair_compare_design.md §6）。読み取り専用・LLM 0 回。
app.include_router(paper_compare_routes.router)
# 知識の空間（knowledge_space_design.md §4）。読み取り専用・LLM 0 回・権能は research.read。
app.include_router(knowledge_space_routes.router)
# 知識の空間の声（knowledge_space_voice_design.md §6.2〜6.4）。research.read・保存なし。
app.include_router(knowledge_space_voice_routes.router)
app.include_router(visual_explainer_audio_routes.admin_router)
app.include_router(visual_explainer_audio_routes.learning_router)
# 音声解説つきの動画（同設計書 §17, migration 100）。
app.include_router(visual_explainer_video_routes.admin_router)
app.include_router(visual_explainer_video_routes.learning_router)
# コースビルダーの前提知識 半順序チェック（learning_units_design.md §6.4 / P2-4）。
# 下書きだけを入力に取る読み取り専用 API 1本（POST /api/admin/course-builder/prerequisite-check）。
# routes/admin.py の /course-builder/* とはパスが衝突しないためフラット登録で足りる。
app.include_router(course_prerequisites_routes.router, prefix="/api/admin")
# カートリッジの形の宣言と適合事実（concept_registry_design.md §8 / P3-7）。
# 読み取り専用 API 1本（GET /api/admin/cartridges/{id}/fit）。既存 admin ルーターと
# パスが衝突しないためフラット登録で足りる（Tier 3-17c と同型）。
app.include_router(cartridge_shape_routes.router, prefix="/api/admin")
# 参照の健全性（knowledge_transfer_design.md §6 / P4-3）。読み取り専用 API 1本
# （GET /api/admin/documents/{id}/reference-health）。routes/admin.py の /documents/* とは
# サフィックスが衝突しないためフラット登録で足りる（Tier 3-17c と同型）。
app.include_router(reference_health_routes.router, prefix="/api/admin")
app.include_router(_versioning_router, prefix="/api/admin")
app.include_router(_status_router, prefix="/api/admin")
app.include_router(_notifications_router, prefix="/api/admin")
app.include_router(_deliberation_router, prefix="/api/admin")
# 教材図スタジオ（teaching_figure_studio_design.md §8）。既存 admin ルーターと
# パスが衝突しないため登録順に依存しない（Tier 3-17c と同じフラット登録）。
app.include_router(_teaching_figures_router, prefix="/api/admin")
# 知識ランドスケープの配置レビュー（knowledge_landscape_design.md §9.1）。
# 既存 admin ルーターとパスが衝突しないためフラット登録で足りる（Tier 3-17c と同型）。
app.include_router(landscape_routes.router, prefix="/api/admin")
# 利用者マニュアル KB（help_kb, Phase 2 §2-2）の手動更新トリガー。
# admin_router（/assistant 配下）とは別ルーター（最終パス /api/admin/help-kb/refresh）。
app.include_router(_help_kb_router, prefix="/api/admin")


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": "episteme-graph-api"}
