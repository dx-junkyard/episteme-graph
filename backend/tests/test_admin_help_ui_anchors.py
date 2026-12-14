"""管理画面インスペクト・モード（❓ 使い方, help-conventions.md）のテスト。

学習画面側 ``test_help_ui_anchors.py`` と同型・独立のテストファイル。対象:
  - ``backend/core/help_kb/admin_ui_anchors.py``（admin 用 UI アンカー表の正本、新規）
  - ``backend/core/help_kb/validator.py`` の ``check_admin_ui_anchor_mappings``
  - ``backend/api/main.py`` lifespan からの独立呼び出し
  - ``backend/api/routes/admin_assistant.py`` の
    ``GET /help/ui-anchors`` / ``POST /help/ui-anchor-events`` / chat の usage_help 分岐
  - ``backend/api/schemas.py`` の ``AssistantChatRequest.support_action`` / ``ui_anchor``
  - ``backend/api/services.py`` の ``recent_duplicate_ui_anchor_event``（学習側と共通化）
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.help_kb import admin_ui_anchors as admin_anchors_mod  # noqa: E402
from core.help_kb import manual as kb_manual  # noqa: E402
from core.help_kb import validator as kb_validator  # noqa: E402
from tests.guardrail_helpers import assert_source_does_not_import  # noqa: E402

import routes.admin_assistant as admin_assistant_mod  # noqa: E402
import services as services_mod  # noqa: E402
from schemas import AssistantChatRequest, AssistantChatResponse  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_manual_cache():
    # 他テスト（test_help_kb_store 等）が合成ツリー・DB 状態で温めたモジュールキャッシュを
    # 持ち込まない／持ち出さない（実行順依存の flake 防止。学習側と同じ規約）。
    kb_manual.clear_manual_cache()
    yield
    kb_manual.clear_manual_cache()


def _source_of(fn) -> str:
    import inspect

    return inspect.getsource(fn)


# ===========================================================================
# 1. admin_ui_anchors.py — audience 越境禁止・FastAPI 非 import・実在解決
# ===========================================================================


class TestAdminUiAnchorsModule:
    def test_does_not_import_fastapi(self):
        src = Path(admin_anchors_mod.__file__).read_text(encoding="utf-8")
        assert_source_does_not_import(src, ["fastapi"], context="admin_ui_anchors.py")

    def test_all_mapped_values_reference_teacher_or_system_admin_only(self):
        for anchor_id, ref in admin_anchors_mod.ADMIN_UI_ANCHORS.items():
            assert ref.startswith("teacher/") or ref.startswith("system_admin/"), (
                f"{anchor_id} が teacher/system_admin 以外を参照: {ref}"
            )
            assert not ref.startswith("student/"), f"{anchor_id} が student/ を参照している: {ref}"

    def test_known_ids_is_superset_of_mapped_ids(self):
        assert set(admin_anchors_mod.ADMIN_UI_ANCHORS.keys()) <= admin_anchors_mod.KNOWN_ADMIN_UI_ANCHOR_IDS

    def test_all_anchors_currently_mapped(self):
        # 2026-08-01 時点で全240アンカーがマップ済み（223 + discuss 開幕素材オーサリング
        # の4件: 議論テーマのボタン/保存・説明レビューキューの開幕素材グループ/本文編集
        # + 原稿スタジオ 根拠リンクカードの開閉トグル lecture-studio.evidence-context
        # + 根拠リンクの構造アウトライン lecture-studio.evidence-group
        # + 教材図スタジオ（teaching_figure_studio_design.md）の11件:
        #   lecture-studio.insert-figure / .figure-suggestions{,-generate} /
        #   .stumble-tab-figures / .figure-studio-{modal,send,adopt}
        #   + 生成図のライフサイクル UI（§7.1b / §7.4）の4件:
        #     .figure-studio-{insert,caption,retire,restore}）
        # + 教材行操作の2層化（admin_ux_issues_2026-08-01.md §2.3）の1件:
        #   materials.row-more-menu。
        # + 知識ランドスケープ（knowledge_landscape_design.md §10.3）の3件:
        #   materials.row-landscape（⋯メニューの「位置づけ（分野マップ）…」）/
        #   materials.landscape-modal（配置レビューモーダル）/
        #   materials.landscape-propose（AIで再提案）。
        # + リリース前の確認（release_review_flow_design.md §3.3）の4件:
        #   course-management.release-review-btn（コース管理の「確認して公開」）/
        #   release-review.modal（ウィザード本体）/ release-review.next（各ステップの
        #   主ボタン＝確認の記録）/ release-review.publish（公開する）。
        # + カテゴリギャップ候補（category_gap_candidates_design.md §5.4）の7件:
        #   atlas.gap-candidates（修正報告セクション内の第2グループ）/ atlas.gap-accept /
        #   atlas.gap-dismiss / atlas.gap-restore / atlas.gap-incorporate /
        #   atlas.gap-draft-from-frozen / atlas.gap-dismissed-filter。
        # + 賭け金の台帳（stakes_ledger_design.md §9、教員UI層のみ・SL-1〜SL-4）の5件:
        #   doubt-atlas.falsification-record（覆る条件を記帳する）/
        #   doubt-atlas.falsification-candidate-decide（候補の確認・見送り）/
        #   doubt-atlas.falsification-refresh（AIに候補を出してもらう）/
        #   doubt-atlas.counterfactual-observation-toggle（観測を仮に倒す）/
        #   doubt-atlas.open-assumptions-reachable-filter（到達可能フィルタ）。
        # + 宣言された弁と静かな計器（teacher_triage_instruments_design.md）の4件:
        #   deliberation.review-sort-toggle / lecture-studio.recon-review-sort /
        #   materials.cost-forecast-note / lecture-studio.slide-wm-label。
        # + ゼミ前ブリーフ（seminar_brief_mirroring_design.md §1.3）の2件:
        #   materials.row-seminar-brief（⋯メニューの「ゼミ前ブリーフ…」）/
        #   materials.seminar-brief-modal（4区画の read-only 合成ビューモーダル）。
        # + アカウントライフサイクル管理（account_lifecycle_management_design.md §9.4）の11件:
        #   teachers.user-list / .user-suspend / .user-reset / .user-activity /
        #   .user-delete / .user-transfer（教員管理タブ、SYSTEM_ADMIN 限定）+
        #   students.user-list / .user-suspend（teacher/ 節）+
        #   students.user-reset / .user-activity / .user-delete
        #   （SYSTEM_ADMIN 限定ボタン → system_admin/ 節を指し、AL7 を
        #    resolve_admin_ui_anchors の fail-closed がそのまま担保する）。
        # + URL指定による教材取得（url_material_upload_design.md、migration 070）の6件:
        #   materials.url-upload / .url-upload-modal / .url-upload-submit（teacher/ 節）+
        #   llm-models.url-fetch-domains / .url-fetch-domain-add / .url-fetch-domain-remove
        #   （AIモデルタブ末尾の SYSTEM_ADMIN 限定区画 → system_admin/ 節）。
        # + 論文ディスカバリー（paper_discovery_design.md §4.4、Phase 1）の5件:
        #   materials.arxiv-discovery（アップロードゾーン内の入口リンク）/
        #   .arxiv-discovery-modal / .arxiv-discovery-search / .arxiv-discovery-subscribe /
        #   .arxiv-discovery-ingest（許可ドメイン未設定・未選択のとき無効化される）。
        # + 論文ディスカバリー Phase 2（バッチ取り込み + 取り込みキュー）の2件:
        #   materials.arxiv-discovery-queue（既定で閉じた取り込みキュー欄）/
        #   .arxiv-discovery-queue-refresh（[更新] ボタン。自動更新はしない — PD8）。
        # + 論文ディスカバリー Phase 3（並べ替えの強化 + 引用グラフ供給）の2件:
        #   materials.arxiv-discovery-order（新着順 / 関連度順。関連度は段階ラベルのみ — PD4）/
        #   .arxiv-discovery-citation-search（[引用グラフから探す]。
        #    DISCOVERY_CITATION_SOURCE_ENABLED のオプトインで既定は無効化される）。
        # + コーパス回遊層 Phase D（corpus_roaming_design.md §7）の1件:
        #   materials.arxiv-discovery-interest（学習者の関心。k-匿名レンジの事実行だけを
        #   出し、行が無ければ区画ごと非表示 — CR6 / CR10）。
        # + 論文レーダー（paper_radar_design.md §4.2）の6件:
        #   materials.row-radar（教材行の 📡 アイコン「近い論文を探す」。2026-09-06 に ⋯ メニューから昇格）/
        #   .radar-modal（起点の教材 / 距離と検索条件 / 候補一覧 / 取り込み）/
        #   .radar-distance（近い / 中間 / 同じ分野の別テーマ。段階ラベルのみ — PR2）/
        #   .radar-search（arXiv のメタデータのみ・テキスト LLM 不使用）/
        #   .radar-compare（違いを分析。AI 推定・非保存・日次上限で無効化される — PR4）/
        #   .radar-ingest（取り込みの弁は既存 ingest と同一 — PR3）。
        # + 論文レーダー 出所の後付け登録（paper_radar_design.md §11）の1件:
        #   materials.radar-provenance（[この論文として登録する]。ファイル名からの推定は
        #    書き込まず、自動記帳はタイトル完全一致時のみ。既存出所あり・編集権限なし・
        #    arXiv 未到達では出ない/押せない）。
        # + 分野マップのベクトル係留層（atlas_vector_anchoring_design.md §5 / §7）の3件:
        #   atlas.vector-refresh（[索引を再構築]。凍結骨格なし・日次上限では
        #    作り直されず、その事実が出る — VA4）/
        #   atlas.aliases（登録済みの別名の区画。見送りは行削除ではなく状態遷移 — VA6）/
        #   atlas.gap-alias-register（ギャップ候補カードの [別名として登録]。近傍注記の
        #    ある候補にだけ出る。注記は可能性の提示で、確定は教員 — VA1 / VA8）。
        # + グラフ対話レビュー（graph_dialogue_review_design.md §7）の10件:
        #   materials.row-graph-review（教材行のグラフアイコン。document_id を持つ行のみ。
        #    2026-09-06 に ⋯ メニューから昇格）/
        #   graph-review.modal / .layer / .filter-unreviewed / .next-unreviewed（見取り図と
        #    レビューナビ）/ .approve / .reject（component の状態遷移のみ。承認可能性は
        #    サーバが 422 の事実文で強制 — GR1/GR6）/ .claim-approve（backing claim の承認。
        #    R層オーサリングのトリガーにつながる）/ .chat（ノード対話 = W層セッション再利用）/
        #   .graph-chat（グラフ全体対話。候補注釈を生成しない）。
        # + 分野マップの関係表示（atlas_relation_edges_design.md §7）の3件:
        #   atlas.edge-candidates（関係（辺）の候補のグループ全体。候補は読み時導出で、
        #    採用しても下書きへ反映して凍結するまで骨格は変わらない — RE3/RE6）/
        #   atlas.edge-dismissed-filter（見送り済みも表示。見送りは行削除ではなく
        #    状態遷移で、学習者側の推定の関係からも消える — RE5/RE8）/
        #   atlas.edge-incorporate（[次版の下書きへ反映…]。採用済み・下書きあり・
        #    分野がアクティブのときだけ押せる。書くのは常に教員の PUT draft — RE3）。
        # + グラフ対話レビューのレビュー是正（2026-08-29 §11）の2件:
        #   graph-review.open-deliberation（ノード詳細の「深く検討」— W層完全版への遷移）/
        #   graph-review.new-chat（グラフ全体対話のセッション上限到達時の再開ボタン。
        #    force_new=true で新規セッション。旧対話の記録は残る — GR7）。
        # + グラフ対話レビューの音声対話追補（2026-08-29 §12）の1件:
        #   graph-review.voice（🎤 音声トグル。ハンズフリーの発話→文字起こし→応答の
        #    読み上げ。音声は対話の入出力手段のみで、承認・却下は教員のボタン — GR1）。
        # + グラフの論文層（graph_paper_layer_design.md §4.1）の2件:
        #   graph-review.paper-view（ツールバーの表示切替「グラフ / 論文の順」。論文の順は
        #    章立てに沿ったアウトラインで、掛かっていない章・要素も正直に列挙する —
        #    PL3/PL4）/
        #   graph-review.paper-facing（ノード詳細の「論文での対応」区画。既存の解析結果の
        #    読み時射影で、LLM 生成も承認状態の変更も伴わない — PL1/PL2/PL5）。
        # + 確定文脈の記帳（decision_context_design.md §5）の1件:
        #   release-review.evidence（リリース前の確認 ステップ2 各行の「根拠を見る」。
        #    判断の材料（論文からの逐語引用）を畳んで置き、引用の無い行もその事実を
        #    書く。何を見て確認したかを後から再構成できるようにするため — DC1/DC2）。
        # + マニュアル突合（2026-09-05）で見つかった未係留の操作要素4件:
        #   groups.refresh（グループ管理タブ見出し右の「更新」）/
        #   atlas.reports-refresh（修正報告の区画内の「更新」。タブ最上部の
        #    atlas.refresh とは別ボタン）/
        #   atlas.overview-action（状態カード下の「次にすること」ボタン。文言は状態で
        #    変わり、「最初の地図を作る」以外は画面内移動のみ）/
        #   course-builder.material-detail（教材カード右端の「詳細」。選択トグルとは
        #    独立で、サーバ問い合わせを伴わない）。
        # + 2026-09-05: lecture-studio.recon-item-restore（再構成レビューキューの
        #   「自動配信に戻す（auto）」。PATCH は auto への遷移を受けるのに UI に
        #   戻し口が無く、retire が一方通行に見えていた）。
        # + 2026-09-09: materials.arxiv-discovery-complement /
        #   materials.arxiv-discovery-foundation（コーパスを補う論文の2ボタン。
        #   docs/features/corpus_complement_design.md §8）。
        # + 2026-09-10: materials.upload-domain（教材アップロードの「分野」1行。既定は
        #   「指定しない」= 分野中立の解析）/ materials.reanalyze-domain（再解析モーダルの
        #   「分野」区画。前回値の事実文 + この解析だけの変更。六つのレンズ調査 提案 C1）。
        # + 2026-09-13: 概念レジストリ（migration 082）の6件 —
        #   knowledge-library.identity-candidates（同一性の候補の区画）/
        #   knowledge-library.identity-derive（分野一覧の「地図との対応を導出」）/
        #   knowledge-library.entry-review（候補 / 確定 / 見送りの切り替え）/
        #   knowledge-library.labels（別名・隠しラベル）/
        #   knowledge-library.relations（概念間の関係）/
        #   knowledge-library.atlas-links（分野の地図との対応）。
        #   docs/features/concept_registry_design.md §10。
        # + 2026-09-13: materials.reanalyze-domain-fit（再解析モーダルの「分野の適合」
        #   区画。形の宣言 shape.json とこの論文の解析結果の事実文・数値なし。
        #   docs/features/concept_registry_design.md §8 / P3-7）。
        # + 2026-09-13: 分野マップのノード版間対応（K-6）の2件 —
        #   atlas.freeze-correspondence（凍結の影響モーダル内「前の版のノードとの
        #    対応」区画。候補のチェックは既定オフ = NC3）/
        #   atlas.freeze-correspondence-manual（候補が見つからなかった項目に手で
        #    対応づける select）。
        #   docs/features/atlas_node_correspondence_design.md §7。
        # + 2026-09-13: 知識の転用層（Phase 4）の10件 —
        #   P4-1 束の取り込み: materials.row-import / materials.import-modal /
        #    materials.import-submit（確認 = dry-run → 取り込む の 2 段）。
        #   P4-3 参照の健全性: materials.row-reference-health /
        #    materials.reference-health-modal / materials.reference-health-recheck
        #    （読み取り専用・件数バッジを作らない = T-3）。
        #   P4-5 D層 / C層の表現語彙: doubt-atlas.challenge-mode /
        #    doubt-atlas.evidence-lines / doubt-atlas.evidence-line-add /
        #    lecture-studio.cite-intent。
        #   docs/features/knowledge_transfer_design.md §4.3 / §6 / §8。
        # + 2026-09-23: 理論モジュール層（Phase 0 UI）の2件 —
        #   graph-review.module-view（層トグルの「理論モジュール」。件数なし = TM6）/
        #   graph-review.module-member（モジュール詳細の成員 step → 式の詳細の当該ノードへ）。
        #   docs/features/theory_module_layer_design.md §8.1。
        # + 2026-09-30: arXiv の TeX 既定と生成言語の2件 —
        #   materials.url-upload-format（URLから取得モーダルの取得形式。arXiv の論文 URL のときだけ）/
        #   materials.upload-language（生成する言語。アップロード欄と再解析モーダル）。
        #   docs/features/paper_radar_design.md §15.9 / discuss_opening_authoring_design.md §14。
        # + 2026-10-01: 論文の取り込みモーダルの生成言語の2件 —
        #   materials.arxiv-discovery-language / materials.radar-language（同期の取り込みだけに効く）。
        #   docs/features/paper_radar_design.md §15.9。
        # + 2026-10-02: 検証シミュレーション層の9件 —
        #   materials.row-simulation（教材行「⋯」の「検証シミュレーション…」）/
        #   simulation.modal / simulation.generate / simulation.program-decide /
        #   simulation.wiring-new / simulation.wiring-decide / simulation.run /
        #   simulation.ledger-candidate / simulation.propose-revision。
        #   docs/features/simulation_bridge_design.md §7。
        # 第 21 波（2026-10-03）: +1 = simulation.ledger-candidate-decide（学習者が共有した実行の
        #   台帳候補を確定・見送る。simulation_bridge_design.md §12.4）。
        # 第 22 周（2026-10-04）: +1 = simulation.ledger-candidate-decided（共有された実行の判断済みの
        #   候補と見送りの理由を読む折りたたみ）。
        # 2026-10-16: +2 = materials.arxiv-discovery-ingest-domain / materials.radar-ingest-domain
        #   （取り込みの「解析の分野」。paper_discovery_design.md §12 / paper_radar_design.md §16）。
        # 第 25 周 面 C 第 2 波（2026-10-23）: +5 = atlas.gap-orphaned / atlas.edge-orphaned
        #   （導出から外れた採用済みの判断 — IK-0884）/ atlas.edge-show-all（畳んだ辺候補 — IK-0887）/
        #   atlas.freeze-blocked-goto（凍結を止める条件 — IK-0885）/ atlas.draft-relations（IK-0886）。
        # 第 25 周 面 D 第 2 波（2026-10-23）: +2 = lecture-studio.slides-indicator（分割インジケータ —
        #   IK-0913）/ lecture-studio.reattach-appendix（付録を付け直す — IK-0872 / IK-0880）。
        # 第 25 周 面 A 第 3 周（2026-10-23）: +1 = knowledge-library.bound-parts（結びついた教材の部品 — IK-0920）。
        # 同上: +1 = knowledge-library.atlas-link-manual（地図の概念を選んで手で対応を付ける — IK-0927）。
        # 第 25 周 面 A 第 4 周（2026-10-25）: +1 = deliberation.identity-link-revoke（確定した同一性リンクを
        #   理由を書いて取り消す — IK-0953。深く検討の同一性リンク区画とライブラリの結びついた教材の部品）。
        #   +1 = lecture-studio.explanation-evidence-open（標準の説明の根拠の主張を開く — IK-0960）。
        # 第 25 周 面 C 第 5 波（2026-10-27）: +1 = atlas.published-contents（下書きが無いとき公開中の版の
        #   項目と関係を読み取り専用で読み返す — IK-0992）。
        # 第 25 周 面 A 第 5 波（2026-10-27）: +4 = knowledge-library.bound-part-decide（詳細で未決の結び付きを
        #   確認・見送り — IK-0982）/ knowledge-library.bound-symbols・symbol-derive（記号 → 概念 — IK-0983）/
        #   lecture-studio.explanation-second-review（標準の説明のもう一人の査読者 — IK-0984）。
        # 第 25 周 面 B 第 5 波（2026-10-27）: +1 = doubt-atlas.withdrawn-challenges（取り下げ済みの疑義を
        #   台帳の疑義区画で読み取りのみ畳んで読む — IK-0998）。
        # 第 25 周 面 D 第 5 波（2026-10-27）: +2 = lecture-studio.insert-slide-marker-both（両方の欄に
        #   区切りを挿入）/ lecture-studio.align-slide-markers（読み上げ欄の区切りを教材欄に揃える — IK-0878）。
        # 第 25 周 面 B 第 6 波（2026-10-27）: +1 = doubt-atlas.assumption-open-ledger（確定済みの前提の
        #   カードから台帳を開く — IK-1028）。
        # 第 25 周 面 D 第 6 波（2026-10-27）: +1 = lecture-studio.reattach-appendix-all（付録を
        #   まとめて付け直す — 所有者の一括確定・オーナー判断 1）。
        # 第 25 周 面 D 第 7 波（2026-10-28）: +2 = lecture-studio.appendix-stale-list（付録が古い
        #   トピックの折りたたみの一覧 — IK-1054）/ lecture-studio.open-versions（版の管理を開く — IK-1053）。
        # 第 25 周 面 A 第 8 波（2026-10-28）: +1 = deliberation.identity-link-restore（見送り・確定を
        #   取り消した同一性リンクを理由を書いて候補に戻す — IK-1062）。
        # 第 25 周 面 D 第 8 波（2026-10-28）: +1 = lecture-studio.audio-request-copy（共有コースで
        #   音声を所有者に頼む文を写す — IK-1071）。
        # sim-sandbox E-0013（2026-11-07）: +1 = simulation.open-claim-ledger（検証シミュレーションの観測系の主張・
        #   共有された実行の候補の主張から主張の台帳を開く — IK-1182 / IK-1172）。
        # 論文の図解（2026-11-13・paper_visual_explainer_design.md §10.1）: +18 = materials.row-visual-explainer /
        #   visual-explainer.*（確認画面の操作 15）/ deliberation.visual-plate-{group,open}（説明レビューキュー）。
        # 論文の図解の動画（2026-11-18・paper_visual_explainer_design.md §17.5）: +5 = visual-explainer.video
        #   （区画）/ visual-explainer.video-{generate,refresh,preview,download}。
        # 作業台（2026-11-21・workbench_design.md §8）: +1 = header.workbench（ヘッダーの「作業台」リンク）。
        # 理論の構成図（2026-11-23・theory_architecture_diagram_design.md §7）: +1 =
        #   graph-review.module-paper-location（部品の詳細の「論文の順で開く」）。
        # 2 本の論文を並べて比べる（2026-11-27・paper_pair_compare_design.md §7）: +5 = materials.row-paper-compare /
        #   paper-compare.{modal,partner-select,open-graph,library-propose}。
        # 構成図の短い名前（2026-11-23・§12.6）: +2 = graph-review.module-names-propose（ツールバー）/
        #   graph-review.module-name-edit（詳細ペインの名前の操作）。
        # 名前のある手法（2026-12-01・method_cards_design.md §22.6）: +4 = graph-review.method-name-{pick,draft,decide}
        #   / graph-review.method-catalog（手法の一覧）。
        # 手法のカード Phase 4（2026-12-02・§9.1）: +1 = graph-review.method-unclear-insights（一覧の集約の区画）。
        # 攻略の型のライブラリ Phase 2（2026-12-03・attack_pattern_library_design.md §10）: +10 =
        #   graph-review.attack-{section,propose,row,decide,reassign,reverse,manual,manual-submit} /
        #   method-card.attack-compare / paper-compare.attacks。
        # 知識の空間（2026-12-04・knowledge_space_design.md §6）: +7 = graph-review.open-knowledge-space /
        #   knowledge-space.{canvas,list,spread,unfocus,open-target,talk}。
        # ks_loop 第 1 周 担当 C（2026-12-04・IK-1321）: +1 = graph-review.attack-source（候補の原文と在りか）。
        # ks_loop 第 1 周 担当 B（2026-12-04・IK-1328）: +2 = knowledge-space.{search,compare}。
        # ks_loop 第 2 周 担当 Y（2026-12-04・IK-1345）: +1 = graph-review.attack-confirm-reason（確定の理由）。
        # 知識の空間の音声対話（2026-12-05・knowledge_space_voice_design.md §8）: +3 =
        #   knowledge-space.{voice,voice-confirm,talk-copy}。
        # 論文の図解の入口（2026-12-13・paper_visual_explainer_design.md §21.5）: +2 =
        #   graph-review.open-plates / knowledge-space.open-plates。
        assert len(admin_anchors_mod.ADMIN_UI_ANCHORS) == len(admin_anchors_mod.KNOWN_ADMIN_UI_ANCHOR_IDS) == 498

    def test_resolve_against_real_docs_has_no_broken_mapping_for_system_admin(self):
        """docs/manual/{teacher,system_admin}/ の実データに対し、マップした全アンカーが解決できる。"""
        resolved = admin_anchors_mod.resolve_admin_ui_anchors("SYSTEM_ADMIN")
        assert set(resolved.keys()) == set(admin_anchors_mod.ADMIN_UI_ANCHORS.keys())
        for anchor_id, sec in resolved.items():
            assert sec["title"], f"{anchor_id} の title が空"
            assert sec["body"], f"{anchor_id} の body が空"
            assert sec["manual_anchor"] == admin_anchors_mod.ADMIN_UI_ANCHORS[anchor_id]

    def test_teacher_role_never_receives_system_admin_refs(self):
        resolved = admin_anchors_mod.resolve_admin_ui_anchors("TEACHER")
        for anchor_id, sec in resolved.items():
            assert sec["manual_anchor"].startswith("teacher/"), (
                f"{anchor_id} が system_admin/ 節を含めて TEACHER に配信された: {sec['manual_anchor']}"
            )
        sysadmin_only_ids = {
            aid for aid, ref in admin_anchors_mod.ADMIN_UI_ANCHORS.items()
            if ref.startswith("system_admin/")
        }
        assert sysadmin_only_ids, "テスト前提: system_admin 限定アンカーが実在すること"
        assert not (sysadmin_only_ids & set(resolved.keys()))

    def test_system_admin_role_receives_everything(self):
        resolved = admin_anchors_mod.resolve_admin_ui_anchors("SYSTEM_ADMIN")
        assert set(resolved.keys()) == set(admin_anchors_mod.ADMIN_UI_ANCHORS.keys())

    def test_unknown_role_returns_empty(self):
        assert admin_anchors_mod.resolve_admin_ui_anchors("STUDENT") == {}
        assert admin_anchors_mod.resolve_admin_ui_anchors("") == {}
        assert admin_anchors_mod.resolve_admin_ui_anchors("BOGUS_ROLE") == {}

    def test_resolve_single_matches_bulk_resolution(self):
        bulk = admin_anchors_mod.resolve_admin_ui_anchors("SYSTEM_ADMIN")
        single = admin_anchors_mod.resolve_admin_ui_anchor("materials.upload-zone", "SYSTEM_ADMIN")
        assert single == bulk["materials.upload-zone"]

    def test_resolve_single_unknown_anchor_returns_none(self):
        assert admin_anchors_mod.resolve_admin_ui_anchor("no.such.anchor", "SYSTEM_ADMIN") is None

    def test_resolve_single_out_of_role_returns_none(self):
        sysadmin_only_id = next(
            aid for aid, ref in admin_anchors_mod.ADMIN_UI_ANCHORS.items()
            if ref.startswith("system_admin/")
        )
        assert admin_anchors_mod.resolve_admin_ui_anchor(sysadmin_only_id, "TEACHER") is None
        assert admin_anchors_mod.resolve_admin_ui_anchor(sysadmin_only_id, "SYSTEM_ADMIN") is not None

    def test_split_manual_ref(self):
        assert admin_anchors_mod.split_manual_ref("teacher/10-admin-common.md#inspect-mode") == (
            "10-admin-common.md", "inspect-mode",
        )


# ===========================================================================
# 2. validator.py — check_admin_ui_anchor_mappings
# ===========================================================================


class TestAdminValidatorIntegration:
    def test_check_admin_ui_anchor_mappings_clean_against_real_docs(self):
        assert admin_anchors_mod.resolve_admin_ui_anchors("SYSTEM_ADMIN")  # 前提: 実データで解決できている
        assert kb_validator.check_admin_ui_anchor_mappings() == []

    def test_validate_manual_unaffected_by_admin_ui_anchor_check(self):
        """check_admin_ui_anchor_mappings は validate_manual() に混ぜない（独立関数、学習側と同じ理由）。"""
        assert "check_admin_ui_anchor_mappings" not in _source_of(kb_validator.validate_manual)

    def test_student_reference_is_flagged(self, monkeypatch):
        monkeypatch.setattr(
            admin_anchors_mod, "ADMIN_UI_ANCHORS",
            {"bogus.anchor": "student/02-student.md#ai-chat"},
        )
        violations = kb_validator.check_admin_ui_anchor_mappings()
        assert any("bogus.anchor" in v for v in violations)

    def test_missing_section_is_flagged(self, monkeypatch):
        monkeypatch.setattr(
            admin_anchors_mod, "ADMIN_UI_ANCHORS",
            {"bogus.anchor": "teacher/does-not-exist.md#nope"},
        )
        violations = kb_validator.check_admin_ui_anchor_mappings()
        assert any("bogus.anchor" in v for v in violations)

    def test_missing_system_admin_section_is_flagged(self, monkeypatch):
        monkeypatch.setattr(
            admin_anchors_mod, "ADMIN_UI_ANCHORS",
            {"bogus.anchor": "system_admin/does-not-exist.md#nope"},
        )
        violations = kb_validator.check_admin_ui_anchor_mappings()
        assert any("bogus.anchor" in v for v in violations)

    def test_unknown_id_not_in_known_set_is_flagged(self, monkeypatch):
        monkeypatch.setattr(admin_anchors_mod, "KNOWN_ADMIN_UI_ANCHOR_IDS", frozenset())
        violations = kb_validator.check_admin_ui_anchor_mappings()
        assert any("KNOWN_ADMIN_UI_ANCHOR_IDS" in v for v in violations)

    def test_check_is_independent_of_manual_root_monkeypatch_used_by_other_tests(self, tmp_path, monkeypatch):
        monkeypatch.setattr(kb_validator, "manual_root", lambda: tmp_path / "nope")
        assert kb_validator.validate_manual() == []


class TestMainLifespanWiring:
    def test_main_calls_check_admin_ui_anchor_mappings_in_separate_fail_open_block(self):
        main_src = (BACKEND / "api" / "main.py").read_text(encoding="utf-8")
        assert "check_admin_ui_anchor_mappings" in main_src
        idx = main_src.find("check_admin_ui_anchor_mappings")
        block = main_src[max(0, idx - 400): idx + 200]
        assert "except Exception" in block


# ===========================================================================
# 3. services.recent_duplicate_ui_anchor_event — 学習側・管理画面側の共有ヘルパー
# ===========================================================================


class TestSharedDedupHelper:
    def test_returns_false_on_db_error(self, monkeypatch):
        class _BoomSession:
            def execute(self, *a, **k):
                raise RuntimeError("boom")

            def close(self):
                pass

        monkeypatch.setattr(services_mod, "_pg_session", lambda: _BoomSession())
        assert services_mod.recent_duplicate_ui_anchor_event("uid", "ui:anchor") is False

    def test_learning_module_delegates_to_shared_helper(self):
        import routes.learning as learning_mod

        assert learning_mod._recent_duplicate_ui_anchor_event_shared is (
            services_mod.recent_duplicate_ui_anchor_event
        )


# ===========================================================================
# 4. AssistantChatRequest.support_action / ui_anchor フィールド
# ===========================================================================


class TestSchemaFields:
    def test_fields_exist_and_default_to_none(self):
        req = AssistantChatRequest(message="hi")
        assert req.support_action is None
        assert req.ui_anchor is None

    def test_fields_can_be_set(self):
        req = AssistantChatRequest(message="hi", support_action="usage_help", ui_anchor="header.inspect")
        assert req.support_action == "usage_help"
        assert req.ui_anchor == "header.inspect"


# ===========================================================================
# 5. API 結合テスト（TestClient）
# ===========================================================================

try:
    from fastapi.testclient import TestClient
    _HAS_FASTAPI = True
except Exception:  # pragma: no cover
    _HAS_FASTAPI = False

pytestmark_api = pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI 未導入（full API は Docker 内で）")

_UID_TEACHER = "55555555-5555-5555-5555-555555555555"
_UID_STUDENT = "66666666-6666-6666-6666-666666666666"
_UID_SYSTEM_ADMIN = "77777777-7777-7777-7777-777777777777"


def _headers(role: str, sub: str = _UID_TEACHER):
    import jwt

    payload = {"sub": sub, "role": role, "username": "u1", "email": "u1@test.com"}
    return {"Authorization": "Bearer " + jwt.encode(payload, "test-secret-key", algorithm="HS256")}


@pytest.fixture
def client():
    if not _HAS_FASTAPI:
        pytest.skip("FastAPI 未導入")
    for p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from api.main import app

    return TestClient(app)


# --- GET /api/admin/assistant/help/ui-anchors ---------------------------


@pytestmark_api
class TestGetAdminUiAnchorsApi:
    def test_requires_auth(self, client):
        resp = client.get("/api/admin/assistant/help/ui-anchors")
        assert resp.status_code in (401, 403)

    def test_student_forbidden(self, client):
        resp = client.get(
            "/api/admin/assistant/help/ui-anchors", headers=_headers("STUDENT", _UID_STUDENT),
        )
        assert resp.status_code == 403

    def test_teacher_gets_anchors(self, client):
        resp = client.get("/api/admin/assistant/help/ui-anchors", headers=_headers("TEACHER"))
        assert resp.status_code == 200
        anchors = resp.json()["anchors"]
        assert "materials.upload-zone" in anchors
        entry = anchors["materials.upload-zone"]
        assert set(entry.keys()) == {"title", "body", "manual_anchor"}
        sysadmin_only_ids = {
            aid for aid, ref in admin_anchors_mod.ADMIN_UI_ANCHORS.items()
            if ref.startswith("system_admin/")
        }
        assert not (sysadmin_only_ids & set(anchors.keys()))

    def test_system_admin_gets_everything(self, client):
        resp = client.get(
            "/api/admin/assistant/help/ui-anchors", headers=_headers("SYSTEM_ADMIN", _UID_SYSTEM_ADMIN),
        )
        assert resp.status_code == 200
        anchors = resp.json()["anchors"]
        assert set(anchors.keys()) == set(admin_anchors_mod.ADMIN_UI_ANCHORS.keys())

    def test_does_not_record_any_trace(self, client, monkeypatch):
        def _unexpected(*a, **k):
            raise AssertionError("GET ui-anchors は痕跡を書いてはならない（読み取り専用）")

        monkeypatch.setattr(services_mod, "record_interest_trace", _unexpected)
        resp = client.get("/api/admin/assistant/help/ui-anchors", headers=_headers("TEACHER"))
        assert resp.status_code == 200


# --- POST /api/admin/assistant/help/ui-anchor-events ---------------------


@pytestmark_api
class TestPostAdminUiAnchorEventsApi:
    def test_requires_auth(self, client):
        resp = client.post(
            "/api/admin/assistant/help/ui-anchor-events",
            json={"anchor_id": "header.inspect", "kind": "no_hit"},
        )
        assert resp.status_code in (401, 403)

    def test_student_forbidden(self, client):
        resp = client.post(
            "/api/admin/assistant/help/ui-anchor-events",
            json={"anchor_id": "header.inspect", "kind": "no_hit"},
            headers=_headers("STUDENT", _UID_STUDENT),
        )
        assert resp.status_code == 403

    def test_unknown_anchor_id_is_422(self, client):
        resp = client.post(
            "/api/admin/assistant/help/ui-anchor-events",
            json={"anchor_id": "not.a.real.anchor", "kind": "no_hit"},
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 422

    def test_bad_kind_is_422(self, client):
        resp = client.post(
            "/api/admin/assistant/help/ui-anchor-events",
            json={"anchor_id": "header.inspect", "kind": "shown"},
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 422

    def test_success_records_help_usage_trace_with_exact_payload(self, client, monkeypatch):
        monkeypatch.setattr(services_mod, "recent_duplicate_ui_anchor_event", lambda *a, **k: False)
        captured: dict = {}

        def _fake_record(user_id, course_id, topic_id, **kwargs):
            captured["args"] = (user_id, course_id, topic_id)
            captured["kwargs"] = kwargs
            return "trace-1"

        monkeypatch.setattr(services_mod, "record_interest_trace", _fake_record)

        resp = client.post(
            "/api/admin/assistant/help/ui-anchor-events",
            json={"anchor_id": "header.inspect", "kind": "no_hit"},
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 201
        assert resp.json() == {"ok": True, "recorded": True}
        assert captured["args"][1] == "_ui"  # 予約疑似コースID（学習側と同じセンチネル）
        assert captured["kwargs"]["kind"] == "help_usage"
        payload = captured["kwargs"]["extra_payload"]
        assert payload == {"help_anchor": "ui:header.inspect", "documented": False, "no_hit": True}
        # 逐語（自由文）を積まない — text は固定文言のみ。
        assert captured["kwargs"]["text"] == "UI要素の使い方（未整備）"

    def test_dedup_skips_recording(self, client, monkeypatch):
        monkeypatch.setattr(services_mod, "recent_duplicate_ui_anchor_event", lambda *a, **k: True)

        def _unexpected(*a, **k):
            raise AssertionError("直近重複がある場合は record_interest_trace を呼んではならない")

        monkeypatch.setattr(services_mod, "record_interest_trace", _unexpected)
        resp = client.post(
            "/api/admin/assistant/help/ui-anchor-events",
            json={"anchor_id": "header.inspect", "kind": "no_hit"},
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 201
        assert resp.json() == {"ok": True, "recorded": False}


# --- POST /api/admin/assistant/chat の usage_help 分岐 --------------------


@pytestmark_api
class TestChatUsageHelpBranch:
    def test_llm_and_intent_classification_not_called(self, client, monkeypatch):
        def _boom_classify(*a, **k):
            raise AssertionError("usage_help のとき intent_mod.classify を呼んではならない")

        def _boom_quota(*a, **k):
            raise AssertionError("usage_help のとき LLM quota reserve を呼んではならない")

        monkeypatch.setattr(admin_assistant_mod.intent_mod, "classify", _boom_classify)
        monkeypatch.setattr(admin_assistant_mod, "_reserve_llm_quota", _boom_quota)

        trace_calls: list = []
        monkeypatch.setattr(
            services_mod, "record_interest_trace",
            lambda *a, **k: trace_calls.append(k) or "trace-1",
        )

        resp = client.post(
            "/api/admin/assistant/chat",
            json={
                "message": "使い方を教えて",
                "support_action": "usage_help",
                "ui_anchor": "materials.upload-zone",
            },
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == "guidance"
        assert body["answer"]
        assert len(trace_calls) == 1
        assert trace_calls[0]["kind"] == "help_usage"
        # 逐語（送信メッセージ本文）を payload/text に積まない。
        assert "使い方を教えて" not in trace_calls[0].get("text", "")

    def test_ui_anchor_resolves_directly_without_guidance_search(self, client, monkeypatch):
        def _unexpected_guidance(*a, **k):
            raise AssertionError("ui_anchor が解決できるとき _guidance_response を呼んではならない")

        monkeypatch.setattr(admin_assistant_mod, "_guidance_response", _unexpected_guidance)

        expected = admin_anchors_mod.resolve_admin_ui_anchor("materials.upload-zone", "TEACHER")
        assert expected is not None

        trace_calls: list = []
        monkeypatch.setattr(
            services_mod, "record_interest_trace",
            lambda *a, **k: trace_calls.append(k) or "trace-1",
        )

        resp = client.post(
            "/api/admin/assistant/chat",
            json={
                "message": "アップロードの使い方",
                "support_action": "usage_help",
                "ui_anchor": "materials.upload-zone",
            },
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["answer"] == expected["body"]
        assert body["citations"] == [{"doc": "manual/teacher/11-admin-materials.md#upload-zone"}]

        payload = trace_calls[0]["extra_payload"]
        assert payload == {"help_anchor": "ui:materials.upload-zone", "documented": True, "no_hit": False}

    def test_unknown_ui_anchor_falls_back_to_guidance_response(self, client, monkeypatch):
        calls: list = []

        def _fake_guidance(message, role, cap, screen_context=None):
            calls.append((message, role, cap, screen_context))
            return AssistantChatResponse(
                answer="フォールバック応答", intent="guidance",
                citations=[{"doc": "admin_operations/x.md#y"}],
            )

        monkeypatch.setattr(admin_assistant_mod, "_guidance_response", _fake_guidance)
        trace_calls: list = []
        monkeypatch.setattr(
            services_mod, "record_interest_trace",
            lambda *a, **k: trace_calls.append(k) or "trace-1",
        )

        resp = client.post(
            "/api/admin/assistant/chat",
            json={
                "message": "使い方",
                "support_action": "usage_help",
                "ui_anchor": "no.such.anchor",
            },
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 200
        assert resp.json()["answer"] == "フォールバック応答"
        assert len(calls) == 1
        assert calls[0][2] is None  # cap は None で呼ばれる（capability 未特定）

        payload = trace_calls[0]["extra_payload"]
        assert payload == {"help_anchor": "ui:no.such.anchor", "documented": True, "no_hit": False}

    def test_unknown_ui_anchor_fallback_no_hit(self, client, monkeypatch):
        monkeypatch.setattr(
            admin_assistant_mod, "_guidance_response",
            lambda message, role, cap, screen_context=None: AssistantChatResponse(
                answer="できる操作の例: ...", intent="guidance", citations=[],
            ),
        )
        trace_calls: list = []
        monkeypatch.setattr(
            services_mod, "record_interest_trace",
            lambda *a, **k: trace_calls.append(k) or "trace-1",
        )

        resp = client.post(
            "/api/admin/assistant/chat",
            json={"message": "使い方", "support_action": "usage_help", "ui_anchor": "no.such.anchor"},
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 200
        payload = trace_calls[0]["extra_payload"]
        assert payload == {"help_anchor": "ui:no.such.anchor", "documented": False, "no_hit": True}

    def test_no_ui_anchor_uses_top_citation_as_help_anchor(self, client, monkeypatch):
        monkeypatch.setattr(
            admin_assistant_mod, "_guidance_response",
            lambda message, role, cap, screen_context=None: AssistantChatResponse(
                answer="ヒットしました", intent="guidance",
                citations=[{"doc": "manual/teacher/11-admin-materials.md#upload-zone"}],
            ),
        )
        trace_calls: list = []
        monkeypatch.setattr(
            services_mod, "record_interest_trace",
            lambda *a, **k: trace_calls.append(k) or "trace-1",
        )

        resp = client.post(
            "/api/admin/assistant/chat",
            json={"message": "アップロードのやり方", "support_action": "usage_help"},
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 200
        payload = trace_calls[0]["extra_payload"]
        assert payload == {
            "help_anchor": "manual/teacher/11-admin-materials.md#upload-zone",
            "documented": True,
            "no_hit": False,
        }

    def test_support_action_absent_uses_existing_intent_classification_path(self, client, monkeypatch):
        """既存の chat 動作（support_action なし）は一切変えない — 意図分類が通常どおり呼ばれる。"""
        from core.admin_assistant.schema import INTENT_GUIDANCE, IntentResult

        calls: list = []

        def _fake_classify(message, role, **kwargs):
            calls.append((message, role))
            return IntentResult(intent=INTENT_GUIDANCE, answer="", capability_id="", source="heuristic")

        monkeypatch.setattr(admin_assistant_mod.intent_mod, "classify", _fake_classify)
        monkeypatch.setattr(admin_assistant_mod, "_reserve_llm_quota", lambda uid: False)

        resp = client.post(
            "/api/admin/assistant/chat",
            json={"message": "コースを公開したい"},
            headers=_headers("TEACHER"),
        )
        assert resp.status_code == 200
        assert len(calls) == 1  # usage_help 分岐を通らず、通常の意図分類パスに到達する
