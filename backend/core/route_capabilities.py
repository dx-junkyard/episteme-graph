"""ルート → 権能の宣言（研究者ロール・RC3）。

設計書: ``docs/features/researcher_role_design.md`` §6 / §8 / §18（Phase 0 の棚卸しの結果）。

``Depends(_require_teacher)`` を持つルートのうち、**教員（`teach`）以外の権能で開くものだけ**を
ここに宣言する。キーは ``"<routes 配下のモジュール>.<エンドポイントの関数名>"``。

- **宣言の無いルートは `teach` のまま**（研究者に開かない = RC3）。新しいルートを足しても、
  ここに書かない限り研究者には開かない。
- 学習者の集約を返すルートは ``learner.insight`` と明示する（RC4）。制度指標カタログの
  k-匿名・学習者特定の計器のルートが研究の権能で宣言されていないことは、ガードレールが固定する。
- 判定は ``api/dependencies.py::_require_teacher`` がこの表を引いて行う（この表は FastAPI を import しない純粋な宣言）。依存そのものは
  差し替えない（既存のテストの ``dependency_overrides`` と 430 か所の記述を変えないため）。

研究者に開く面の考え方（Phase 0）:

- 開くのは **論文（document）単位の権限判定を通る面**と、教員全体に開いている共通の読み物
  （共通ライブラリの本文・手法のカード・攻略の型・分野の地図の骨格）。
- **コースを選んで開く面は閉じたまま**（コース管理・原稿スタジオ・D層のコース単位の面・
  リリース前の確認 など）。研究者はコースを持たない。
- 共通の構造を確定・凍結する操作、学習者に届く素材（二層説明・図解・議論のきっかけ）の
  確定は閉じたまま。
"""

from __future__ import annotations

from core.role_policy import (
    CAP_ACCOUNTS_STUDENTS as A,
    CAP_LEARNER_INSIGHT as L,
    CAP_RESEARCH_CONFIRM as C,
    CAP_RESEARCH_READ as R,
    CAP_RESEARCH_WORK as W,
    CAP_SHARED_FREEZE as F,
    CAP_TEACH,
    CAPABILITIES,
)

#: ``"<module>.<endpoint>"`` → 権能。
ROUTE_CAPABILITIES: dict[str, str] = {
    # --- 教材（論文）の取り込み・一覧・共有 ------------------------------------------
    "admin.list_materials": R,
    "admin.get_material": R,
    "admin.get_material_pdf": R,
    "admin.get_document_figure_image": R,
    "admin.list_document_group_permissions": R,
    "admin.get_task_status": R,
    "admin.list_url_fetch_domains": R,
    "admin.upload_material": W,
    "admin.upload_material_from_url": W,
    "admin.reupload_material_pdf": W,
    "admin.update_material_visibility": W,  # 「公開」は teach を持つ人だけ（RC-O2・関数内で判定）
    "admin.delete_material": W,
    "admin.reanalyze_document": W,
    "admin.upsert_document_group_permission": W,
    "admin.delete_document_group_permission": W,
    "lecture_studio.pipeline.run_material_document_pipeline": W,
    "lecture_studio.pipeline.get_material_document_pipeline_status": R,
    "status.get_status_overview": R,
    "status.get_material_status": R,
    "status.get_status_events": R,
    "reference_health.get_reference_health": R,
    "export.export_document_bundle": R,
    "export.import_document_bundle": W,
    "cartridge_shape.get_cartridge_fit": R,
    # --- 共有物の版（所有者の判定は関数内） --------------------------------------------
    "versioning.list_notifications": R,
    "versioning.read_all_notifications": R,
    "versioning.read_notification": R,
    "versioning.get_release": R,
    "versioning.my_subscriptions": R,
    "versioning.list_releases": R,
    "versioning.get_version_state": R,
    "versioning.publish_release": W,
    "versioning.adopt_release": W,
    "versioning.schedule_deletion": W,
    "versioning.cancel_deletion": W,
    "notifications.list_notifications": R,
    "notifications.read_all_notifications": R,
    "notifications.dismiss_notification": R,
    "notifications.read_notification": R,
    # --- グラフレビュー・論文の順・理論モジュール ---------------------------------------
    "theory_components.get_component_graph": R,
    "theory_components.get_document_paper_layer": R,
    "theory_components.get_document_structure": R,
    "theory_components.list_section_components": R,
    "theory_components.list_chunk_claims": R,
    "theory_components.get_document_theory_modules": R,
    "theory_components.get_document_theory_modules_related": R,
    "theory_components.approve_theory_component": C,
    "theory_components.reject_theory_component": C,
    "theory_components.review_claim": C,
    "theory_components.update_claim": C,
    "theory_part_names.create_part_name": W,
    "theory_part_names.propose_part_names": W,
    "theory_part_names.patch_part_name": C,
    "revisions.list_revisions": R,
    "revisions.get_revision": R,
    "revisions.get_revision_report": R,
    "revisions.get_revision_run_status": R,
    "revisions.create_revision": W,
    "revisions.run_revision": W,
    "revisions.revise_revision": W,
    "revisions.accept_revision": C,
    "revisions.reject_revision": C,
    # --- 手法のカード・攻略の型 -------------------------------------------------------
    "method_cards.list_method_cards": R,
    "method_cards.get_method_card": R,
    "method_cards.create_method_kind": W,
    "method_cards.propose_method_kinds": W,
    "method_cards.create_method_name": W,
    "method_cards.draft_method_name": W,
    "method_cards.patch_method_kind": C,
    "method_cards.get_method_card_unclear_insights": L,
    "attack_patterns.list_attack_patterns": R,
    "attack_patterns.compare_attack_patterns": R,
    "attack_patterns.get_attack_pattern": R,
    "attack_patterns.get_attack_readings": R,
    "attack_patterns.create_attack_reading": W,
    "attack_patterns.propose_attack_readings": W,
    "attack_patterns.patch_attack_reading": C,
    # --- 論文の比較・ゼミ前ブリーフ（学習者からの引き継ぎの区画は関数内で落とす） ----------
    "paper_compare.get_paper_comparison": R,
    # --- 知識の空間（読み取り専用・knowledge_space_design.md §4） ---------------------------
    # --- 紹介の枠（reading_path_design.md RP1）: 書くのは研究・指導をする人 ---------------
    "reading_paths.list_my_reading_paths": W,
    "reading_paths.create_reading_path": W,
    "reading_paths.search_reading_path_documents": W,
    "reading_paths.get_reading_path_look_choices": W,
    "reading_paths.get_my_reading_path": W,
    "reading_paths.update_reading_path": W,
    "reading_paths.retire_reading_path": W,
    "reading_paths.restore_reading_path": W,
    "knowledge_space.get_knowledge_space_neighborhood": R,
    "knowledge_space.search_knowledge_space": R,
    "knowledge_space.talk_knowledge_space": R,
    "knowledge_space_voice.transcribe_knowledge_space_voice": R,
    "knowledge_space_voice.speak_knowledge_space_voice": R,
    "seminar_brief.get_seminar_brief": R,
    # --- 深く検討（W層）・グラフ全体対話・図 --------------------------------------------
    "deliberation.get_document_element_inventory": R,
    "deliberation.list_element_annotations": R,
    "deliberation.get_element_context": R,
    "deliberation.list_identity_links_for_element": R,
    "deliberation.get_element_overview": R,
    "deliberation.list_shared_part_candidates_for_element": R,
    "deliberation.list_identity_links_for_shared_part": R,
    "deliberation.get_deliberation_session": R,
    "deliberation.create_deliberation_session": W,
    "deliberation.post_deliberation_message": W,
    "deliberation.open_graph_dialogue_session": W,
    "deliberation.post_graph_dialogue_message": W,
    "deliberation.deliberation_voice_speak_route": W,
    "deliberation.deliberation_voice_transcribe_route": W,
    "deliberation.dismiss_element_annotation": W,
    "deliberation.create_identity_link": W,
    # 注釈の確定のうち、学習者向けの説明・共通の構造になる種別は teach を持つ人だけ（関数内で判定）。
    "deliberation.commit_element_annotation": C,
    "deliberation.confirm_identity_link": C,
    "deliberation.reject_identity_link": C,
    "deliberation.restore_identity_link": C,
    "deliberation.revoke_identity_link": C,
    "figure_presentation.list_document_figures_with_presentation": R,
    "figure_presentation.reanalyze_document_figure": W,
    "figure_presentation.update_figure_presentation_mode": C,
    # 二層説明・議論のきっかけ・図解は学習者に届く素材なので、読むだけを開く。
    "element_explanations.list_document_element_explanations": R,
    "visual_explainer.get_visual_explainer": R,
    "visual_explainer.get_visual_plates_catalog": R,
    "visual_explainer_audio.preview_plate_audio": R,
    "visual_explainer_video.preview_visual_explainer_video": R,
    # --- 検証の台帳（対象ごとの行。コース単位の面は閉じたまま） ---------------------------
    "doubt.get_ledger_entry": R,  # 「素朴な問い」の印は learner.insight を持つ人にだけ返す（関数内）
    "doubt.add_ledger_scope": W,
    "doubt.patch_ledger_scope": W,
    "doubt.put_verification_status": W,
    "doubt.add_falsification_condition": W,
    "doubt.patch_falsification_condition": W,
    "doubt.add_evidence_line": W,
    "doubt.patch_evidence_line": W,
    "doubt.confirm_scope_candidate": C,
    "doubt.dismiss_scope_candidate": C,
    "doubt.confirm_falsification_candidate": C,
    "doubt.dismiss_falsification_candidate": C,
    "doubt.confirm_simulation_candidate": C,
    "doubt.dismiss_simulation_candidate": C,
    # --- 検証シミュレーション（教員側の画面） -------------------------------------------
    "simulation_bridge.get_simulation_overview": R,
    "simulation_bridge.list_simulation_runs": R,
    "simulation_bridge.list_simulation_wirings": R,
    "simulation_bridge.list_simulation_parts": R,
    "simulation_bridge.get_simulation_run": R,
    "simulation_bridge.generate_simulation_program": W,
    "simulation_bridge.create_simulation_run": W,
    "simulation_bridge.create_simulation_wiring": W,
    "simulation_bridge.add_simulation_ledger_candidate": W,
    "simulation_bridge.propose_simulation_revision": W,
    "simulation_bridge.decide_simulation_program": C,
    "simulation_bridge.decide_simulation_wiring": C,
    # --- 論文の位置づけ（論文単位） ------------------------------------------------------
    "landscape.list_document_landscape_placements": R,
    "landscape.get_landscape_overview": R,
    "landscape.propose_landscape_placements": W,
    "landscape.update_landscape_placement_status": C,
    # --- 共通ライブラリ（読む・候補を出す。確定と凍結は閉じたまま） -------------------------
    "library.list_entries": R,
    "library.get_entry": R,
    "library.find_similar_entries": R,
    "library.list_entry_labels": R,
    "library.entry_link_locations": R,
    "library.list_versions": R,
    "library.list_relations": R,
    "library.list_atlas_links": R,
    "library.search_atlas_link_nodes": R,
    "library.domain_choices": R,
    "library.domain_summary": R,
    "library.list_identity_candidates": R,
    "library.library_overview": R,
    "library.create_entry": W,  # teach を持たない人が作るエントリは候補になる（関数内で判定）
    "library.freeze_entry": F,
    "library.review_entry": F,
    "library.confirm_entry_with_links": F,
    "library.retire_entry": F,
    "library.restore_entry": F,
    # --- 分野の地図・カートリッジ（読むだけ） ---------------------------------------------
    "atlas.list_atlas_domains": R,
    "atlas.get_atlas_skeleton_state": R,
    "atlas.freeze_atlas_skeleton": F,
    "atlas_edges.list_atlas_edge_candidates": R,
    "atlas_gaps.list_atlas_gap_candidates": R,
    "atlas_vectors.list_atlas_aliases": R,
    "atlas_vectors.get_atlas_vector_status": R,
    "cartridges.list_available_cartridges": R,
    "cartridges.get_cartridge": R,
    "cartridges.get_cartridge_component_types": R,
    "cartridges.get_cartridge_maturity_levels": R,
    "cartridges.get_cartridge_ontology": R,
    "cartridges.get_cartridge_relation_types": R,
    "cartridges.get_cartridge_support_statuses": R,
    # --- 論文を探す（レーダーと同期の取り込み。分野の購読・一括キューは閉じたまま） -----------
    "paper_discovery.get_radar_seed": R,
    "paper_discovery.radar_search": R,
    "paper_discovery.radar_compare": R,
    "paper_discovery.get_ingest_estimate": R,
    "paper_discovery.register_radar_provenance": W,
    "paper_discovery.ingest_candidates": W,
    "paper_discovery.list_frontier_interest": L,
    # --- 解析モデルの選択・続けて使える見込み ---------------------------------------------
    "llm_models.get_catalog": R,
    "llm_models.get_pipeline_stages": R,
    "llm_models.put_my_policy": W,
    "llm_models.delete_my_policy": W,
    "llm_usage.get_document_usage_estimate": R,
    "llm_usage.get_run_capacity_forecast": R,
    "llm_usage.get_document_run_forecast": R,
    # --- 使い方・案内（返す中身は権能で絞る） ---------------------------------------------
    "admin_assistant.get_admin_ui_anchors_route": R,
    "admin_assistant.record_admin_ui_anchor_event_route": R,
    "admin_assistant.assistant_list_capabilities": R,
    "admin_assistant.assistant_chat": R,
    "admin_assistant.get_next_steps": R,
    "admin_assistant.dismiss_next_step": R,
    "admin_assistant.restore_next_step": R,
    # --- 学習者の集約（RC4: 研究者に開かない） --------------------------------------------
    "admin.get_interest_dashboard": L,
    "admin.get_anchor_insights": L,
    "admin.get_bridge_insights": L,
    "admin.list_unanswered_queries": L,
    "doubt.get_naive_signals": L,
    "reconstruction.document_stumble_summary": L,
    "theory_components.sharing_dashboard": L,
    # --- 学生のアカウント ---------------------------------------------------------------
    "admin.list_users": A,
    "admin.create_student": A,
    "admin.suspend_user": A,
    "admin.restore_user": A,
}


def route_key(endpoint: object) -> str:
    """エンドポイントの関数から宣言のキーを作る（``routes.`` より前の接頭辞は落とす）。"""
    module = str(getattr(endpoint, "__module__", "") or "")
    name = str(getattr(endpoint, "__name__", "") or "")
    marker = "routes."
    idx = module.rfind(marker)
    tail = module[idx + len(marker):] if idx >= 0 else module
    return f"{tail}.{name}" if tail else name


def capability_for_endpoint(endpoint: object) -> str:
    """エンドポイントが要求する権能。宣言が無ければ ``teach``（閉じる = RC3）。"""
    if endpoint is None:
        return CAP_TEACH
    capability = ROUTE_CAPABILITIES.get(route_key(endpoint), CAP_TEACH)
    return capability if capability in CAPABILITIES else CAP_TEACH


__all__ = ["ROUTE_CAPABILITIES", "capability_for_endpoint", "route_key"]
