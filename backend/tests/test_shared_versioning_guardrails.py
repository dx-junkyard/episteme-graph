"""V層のガードレール（構造テスト・実 DB / FastAPI 不要）。

- core/versioning/ は FastAPI を import しない（テスタビリティ・project rule 2）
- 発行・削除予約・取消は所有者ガード（_require_owner）
- purge は既存削除相当 + orphan gap 解消（document_analysis_runs / theory_* を消す）
- 削除スイーパは threading + 環境フラグでガード
- 監査 entity_type / 通知種別 / 既定猶予日数の語彙
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tests.guardrail_helpers import (  # noqa: E402
    assert_module_tree_does_not_import,
    assert_module_tree_forbids,
)

_CORE_DIR = BACKEND / "core" / "versioning"
_ROUTE_SRC = (BACKEND / "api" / "routes" / "versioning.py").read_text(encoding="utf-8")
_MAIN_SRC = (BACKEND / "api" / "main.py").read_text(encoding="utf-8")
_ADMIN_SRC = (BACKEND / "api" / "routes" / "admin.py").read_text(encoding="utf-8")
_DELETION_SRC = (_CORE_DIR / "deletion.py").read_text(encoding="utf-8")
_WORKER_SRC = (_CORE_DIR / "worker.py").read_text(encoding="utf-8")
_SCHEMA_SRC = (_CORE_DIR / "schema.py").read_text(encoding="utf-8")
_AUDIT_SRC = (_CORE_DIR / "audit.py").read_text(encoding="utf-8")
_NOTIF_SRC = (_CORE_DIR / "notifications.py").read_text(encoding="utf-8")
_NOTIF_RECIPIENTS_SRC = (BACKEND / "core" / "notification_recipients.py").read_text(encoding="utf-8")
_SERVICES_SRC = (BACKEND / "api" / "services.py").read_text(encoding="utf-8")
_FRONTEND_JS = BACKEND.parent / "frontend" / "public" / "js"
_VERSIONING_JS = (_FRONTEND_JS / "versioning.js").read_text(encoding="utf-8")
_APP_JS = (_FRONTEND_JS / "app.js").read_text(encoding="utf-8")


class TestCourseVersionViewCentralized:
    """Issue 1: 学習者の全読み取り経路が同一の版解決を通り、経路差の不整合が出ないこと。"""

    def test_shared_helper_used_by_all_read_paths(self):
        # get_course_data / get_viewable_course_data / get_accessible_course_data(public+group)
        assert "def _apply_course_version_view" in _SERVICES_SRC
        # 第 25 周 第 3 波（IK-0945）: get_course_data / get_accessible_course_data は入場判定
        # resolve_course_entry に委譲したので呼び出し箇所は 3（主経路・viewable・accessible）。
        assert _SERVICES_SRC.count("_apply_course_version_view(course_id, user_id") >= 3

    def test_learner_primary_path_is_version_resolved(self):
        # 学習者の主経路 get_course_data も版解決を通す（旧実装は live HEAD 直返しだった）
        idx = _SERVICES_SRC.find("def get_course_data(")
        end = _SERVICES_SRC.find("def get_personal_layer(")
        body = _SERVICES_SRC[idx:end]
        assert "_apply_course_version_view(course_id, user_id, entry.data)" in body

    def test_editor_reads_head_in_shared_helper(self):
        # owner/editor は helper 内で HEAD（live）を読む（get_accessible の editor 免除ズレを解消）
        assert "user_can_edit_course(viewer_id, course_id)" in _SERVICES_SRC


class TestManualDeleteTeardown:
    """Issue 2b: 既存の即時削除も V層状態を掃除し購読者へ通知する（幽霊ピン・陳腐化通知を残さない）。"""

    def test_deletion_module_exposes_teardown(self):
        assert "def teardown_versioning" in _DELETION_SRC
        assert "def _cleanup_version_tables" in _DELETION_SRC

    def test_admin_delete_endpoints_call_teardown(self):
        # delete_material と delete_course の両方が teardown を呼ぶ
        assert _ADMIN_SRC.count("_versioning_teardown_after_delete(") >= 2
        assert "_versioning_collect_recipients(" in _ADMIN_SRC

    def test_purge_document_cleans_doubt_layer_orphans(self):
        # Issue 2c: D層の FK-less polymorphic 行の孤児を掃除する
        for tbl in ("epistemic_ledger", "challenges", "counterfactual_sessions"):
            assert tbl in _DELETION_SRC, tbl

    def test_purge_document_cleans_visual_plate_audio_cache(self):
        # 論文の図解の音声キャッシュ（migration 099）。FK CASCADE でも消えるが、
        # 何が教材と一緒に消えるかを読めるよう明示 DELETE を置く（図の行より先）。
        stmt = "DELETE FROM document_plate_audio_cache WHERE document_id = CAST(:a AS uuid)"
        assert stmt in _DELETION_SRC
        assert _DELETION_SRC.index(stmt) < _DELETION_SRC.index(
            "DELETE FROM element_explanations WHERE document_id"
        )
        # 明示 DELETE が抜けても取り残さない二重の歯止め: documents への CASCADE の FK。
        mig = (BACKEND / "db" / "099_paper_visual_explainer.sql").read_text(encoding="utf-8")
        assert "document_id     UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE" in mig
        # users への FK を張らない（account_lifecycle の PURGE / RETAIN 宣言を要しない）。
        assert "REFERENCES users" not in mig

    def test_purge_document_cleans_visual_plate_videos(self):
        # 論文の図解の動画（migration 100）。音声キャッシュと同じ扱い。
        stmt = "DELETE FROM document_plate_videos WHERE document_id = CAST(:a AS uuid)"
        assert stmt in _DELETION_SRC
        mig = (BACKEND / "db" / "100_paper_visual_explainer_video.sql").read_text(encoding="utf-8")
        assert "document_id   UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE" in mig
        assert "REFERENCES users" not in mig


class TestNotificationRecipientsLegacyGroup:
    """Issue 2c: レガシー単一グループ共有（documents.visibility='group'）の閲覧者も通知宛先に含む。

    JOIN の形（*_group_permissions を group_members と JOIN する部分）は
    core/notification_recipients.py に集約済み（Tier2 提案10, core/status/notification_rules.py
    と同型の実装が独立に存在していたのを統合）。レガシー可視性クエリ自体はそこに移設したが、
    「viewer も含める」「所有者は含めない」という V層固有の組み立てはこのファイルに残る。
    """

    def test_recipients_unified_source_of_truth(self):
        assert "def _recipient_ids" in _NOTIF_SRC
        assert '_recipients.document_group_member_ids(session, object_id, ("viewer", "editor"))' in _NOTIF_SRC
        assert '_recipients.course_group_member_ids(session, object_id, ("viewer", "editor"))' in _NOTIF_SRC

    def test_document_recipients_include_legacy_group_visibility(self):
        assert "document_legacy_group_visibility_member_ids" in _NOTIF_SRC
        assert "d.visibility = 'group'" in _NOTIF_RECIPIENTS_SRC


class TestSourceDocumentDeletionNotice:
    """Issue 2a: 元教材の削除予約も学習者バナーで警告する（教材 purge は所有者コースを巻き添え削除）。"""

    def test_services_exposes_course_deletion_notice(self):
        assert "def course_deletion_notice" in _SERVICES_SRC

    def test_learner_notice_route_uses_helper(self):
        learning_src = (BACKEND / "api" / "routes" / "learning.py").read_text(encoding="utf-8")
        assert "course_deletion_notice(course_id)" in learning_src


class TestDocumentUIHonest:
    """Issue 3: 教材(document)の版固定ブラウズは未対応 → UI で過剰な約束をしない。"""

    def test_document_intro_does_not_overpromise(self):
        assert "_introText" in _VERSIONING_JS
        # 「同意するまで自分の版に留まる」の約束は course 限定。document は未対応を明記する。
        assert "今後対応予定" in _VERSIONING_JS

    def test_notification_note_not_double_escaped(self):
        # _notifText は生テキストを返し、_renderNotif の esc() で一度だけエスケープする
        assert "esc(_notifText(n))" in _VERSIONING_JS
        assert "esc(n.payload.note)" not in _VERSIONING_JS


class TestVersionModalReadOnlyMode:
    """N10残: 版管理モーダルの非所有者開放（見せて、できない操作は理由付きで無効化）。"""

    def test_owner_flags_strict_fail_closed(self):
        # フラグ未取得（state={}）でも false 扱いになる === true の厳密判定
        assert "state.is_owner === true" in _VERSIONING_JS
        assert "state.can_publish === true" in _VERSIONING_JS
        assert "state.can_schedule_deletion === true" in _VERSIONING_JS

    def test_disabled_sections_carry_factual_reason(self):
        # セクションを消すのではなく、事実文の理由付きで無効化する
        assert "所有者のみ操作できます" in _VERSIONING_JS

    def test_non_owner_handlers_not_bound(self):
        # disabled 属性 + ハンドラ未バインドの二重防御（fail-closed）
        assert "if (isOwner !== true) return;" in _VERSIONING_JS

    def test_viewer_sees_own_pin_state(self):
        # viewer が「自分がいまどの版を見ているか」を確認できる（V層の核心の約束）
        assert "_viewingLine" in _VERSIONING_JS
        assert "あなたが見ている版" in _VERSIONING_JS

    def test_api_returns_permission_flags(self):
        # version-state レスポンスに権限フラグが載る（フロント契約の下地）
        assert "_permission_flags" in _ROUTE_SRC
        assert '"is_owner"' in _ROUTE_SRC
        assert '"can_publish"' in _ROUTE_SRC


class TestLearnerBannerRobust:
    """Issue 2a UX: 猶予バナーの文法崩れ回避 + 画面離脱時の残留除去。"""

    def test_banner_cleanup_helper_defined_and_called(self):
        assert "function removeVersionNoticeBanner" in _APP_JS
        # 定義 + showNoCourseState + renderAuth の3箇所
        assert _APP_JS.count("removeVersionNoticeBanner") >= 3

    def test_banner_anchored_to_main_column(self):
        assert 'querySelector(".mn")' in _APP_JS


class TestCoreFastAPIFree:
    def test_no_fastapi_import_in_core(self):
        assert_module_tree_does_not_import(_CORE_DIR, ["fastapi"])


class TestOwnerGuards:
    def test_publish_and_deletion_owner_guarded(self):
        # publish / schedule_deletion / cancel_deletion の3つは所有者限定
        assert _ROUTE_SRC.count("_require_owner(") >= 3

    def test_adopt_and_reads_viewer_guarded(self):
        assert "_require_viewer(" in _ROUTE_SRC

    def test_non_owner_maps_to_404(self):
        # 既存 user_owns_* の慣習: 非所有者は 404
        assert "status_code=404" in _ROUTE_SRC

    def test_error_mapping_covers_states(self):
        assert "410" in _ROUTE_SRC   # PurgedError
        assert "409" in _ROUTE_SRC   # PendingDeletion / AdoptConflict
        assert "422" in _ROUTE_SRC   # VersioningError


class TestPurgeClosesOrphanGap:
    def test_purge_deletes_analysis_runs(self):
        assert "DELETE FROM document_analysis_runs" in _DELETION_SRC

    def test_purge_deletes_document_scoped_theory_tables(self):
        for tbl in ("theory_claims", "theory_components", "theory_component_graphs", "theory_component_links"):
            assert tbl in _DELETION_SRC, tbl

    def test_purge_cleans_versioning_tables(self):
        # share_notifications は migration 045 で user_notifications に統合済み。
        for tbl in ("shared_versions", "shared_version_subscriptions"):
            assert f"DELETE FROM {tbl}" in _DELETION_SRC, tbl
        assert "DELETE FROM user_notifications" in _DELETION_SRC

    def test_purge_notification_delete_scoped_to_shared_source(self):
        # Tier 3-15 最重要注意点: source='shared' を付け忘れると status 層
        # （状態管理・通知基盤）の通知履歴まで巻き込んで削除してしまう。
        idx = _DELETION_SRC.find("DELETE FROM user_notifications")
        assert idx != -1
        end = _DELETION_SRC.find(")", idx)
        stmt = _DELETION_SRC[idx: end if end != -1 else idx + 300]
        assert "source = 'shared'" in stmt

    def test_purge_leaves_purged_tombstone(self):
        assert "'purged'" in _DELETION_SRC

    def test_purge_idempotent_guard(self):
        assert "already_purged" in _DELETION_SRC


class TestNoLeftoverShareNotificationsReferences:
    """通知テーブル統合（migration 045, Tier 3-15）後: share_notifications は

    backend/core・backend/api の Python コードのどこからも参照されていないこと
    （実テーブルが無いため、参照が残っていれば実行時にエラーになる）。
    migration SQL（backend/db/*.sql）・テスト自身・docs は対象外。
    """

    def test_no_python_source_references_share_notifications(self):
        assert_module_tree_forbids(
            [BACKEND / "core", BACKEND / "api"],
            ["share_notifications"],
        )


class TestSweeper:
    def test_uses_thread_and_env_flag(self):
        assert "threading.Thread" in _WORKER_SRC
        assert "VERSION_SWEEPER_ENABLED" in _WORKER_SRC

    def test_only_purges_due_pending(self):
        assert "pending_deletion" in _WORKER_SRC
        assert "delete_purge_after <= now()" in _WORKER_SRC

    def test_notifies_before_permissions_gone(self):
        # 宛先収集は purge の前（権限が消える前）に行う
        idx_recips = _WORKER_SRC.find("recipients_for")
        idx_purge = _WORKER_SRC.find("purge_object")
        assert idx_recips != -1 and idx_purge != -1 and idx_recips < idx_purge


class TestAuditVocabulary:
    def test_audit_entity_types(self):
        """entity_type の値は core/schema.py の AUDIT_ENTITY_* カタログが正本（提案7）。

        core/versioning/schema.py はその値を再エクスポートするだけなので、ここでは
        カタログ定数を実際に import して値を検証する（生文字列のソース検査はしない）。
        """
        from core.schema import (
            AUDIT_ENTITY_SHARED_DELETION,
            AUDIT_ENTITY_SHARED_RELEASE,
            AUDIT_ENTITY_SHARED_SUBSCRIPTION,
        )
        from core.versioning.schema import AUDIT_DELETION, AUDIT_RELEASE, AUDIT_SUBSCRIPTION

        assert AUDIT_RELEASE == AUDIT_ENTITY_SHARED_RELEASE == "shared_release"
        assert AUDIT_DELETION == AUDIT_ENTITY_SHARED_DELETION == "shared_deletion"
        assert AUDIT_SUBSCRIPTION == AUDIT_ENTITY_SHARED_SUBSCRIPTION == "shared_subscription"
        assert "core_schema.AUDIT_ENTITY_SHARED_RELEASE" in _SCHEMA_SRC
        assert "core_schema.AUDIT_ENTITY_SHARED_DELETION" in _SCHEMA_SRC
        assert "core_schema.AUDIT_ENTITY_SHARED_SUBSCRIPTION" in _SCHEMA_SRC

    def test_audit_uses_review_events_table(self):
        assert "theory_review_events" in _AUDIT_SRC

    def test_every_state_changing_operation_is_audited(self):
        """原則14 — V層の状態変更（発行・予約・取消・purge・adopt）が全て記帳される。

        六つのレンズ F11 は「版の adopt に記帳が無い」と読んだが、それは route 側の
        `record_review_event` を grep した結果で、V層は CLAUDE.md が認めた core 直記帳
        （`core/versioning/audit.py`）の経路で既に監査している。**route 側に足すと
        1操作2行になる**ので、記帳はこの1箇所に保つ（回帰の検出をここで固定する）。
        """
        subs = (_CORE_DIR / "subscriptions.py").read_text(encoding="utf-8")
        adopt = subs.split("def adopt_latest")[1].split("\ndef ")[0]
        assert "audit.record_event(" in adopt
        assert "schema.AUDIT_SUBSCRIPTION" in adopt
        assert '"action": "adopt"' in adopt
        # route は委譲するだけ（二重記帳しない）。
        route_adopt = _ROUTE_SRC.split("def adopt_release")[1].split("\n@router")[0]
        assert "record_review_event(" not in route_adopt
        assert "subscriptions.adopt_latest(" in route_adopt

    def test_notification_kinds(self):
        for k in ("version_published", "deletion_scheduled", "deletion_cancelled", "deleted"):
            assert k in _SCHEMA_SRC, k

    def test_default_grace_is_14(self):
        assert "DEFAULT_GRACE_DAYS = 14" in _SCHEMA_SRC


class TestRouterRegistration:
    def test_router_mounted_under_admin(self):
        # versioning ルータは "/api/admin" prefix でマウントする。
        # Tier 3-17c: admin.py 経由の二段ネストではなく main.py から直接マウント。
        assert "from routes.versioning import router as _versioning_router" in _MAIN_SRC
        assert 'app.include_router(_versioning_router, prefix="/api/admin")' in _MAIN_SRC

    def test_sweeper_wired_in_lifespan(self):
        assert "start_background_sweeper" in _MAIN_SRC


_CAN_IMPORT_SCHEMA = True
try:  # pragma: no cover - 依存が無い CI-lite では skip
    from core.versioning import schema as _vschema
except Exception:  # noqa: BLE001
    _CAN_IMPORT_SCHEMA = False


@pytest.mark.skipif(not _CAN_IMPORT_SCHEMA, reason="core.versioning の依存（sqlalchemy 等）未導入")
class TestSchemaLogic:
    def test_object_type_validation(self):
        assert _vschema.is_valid_object_type("course")
        assert _vschema.is_valid_object_type("document")
        assert not _vschema.is_valid_object_type("widget")

    def test_grace_default(self):
        assert _vschema.DEFAULT_GRACE_DAYS == 14

    def test_error_hierarchy(self):
        assert issubclass(_vschema.PurgedError, _vschema.VersioningError)
        assert issubclass(_vschema.AdoptConflictError, _vschema.VersioningError)
