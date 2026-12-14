"""LLM トークン使用量推計（U層）— UsageEvent dataclass と語彙定数の正本。

正本ドキュメント: docs/features/llm_usage_metering_design.md (§3.1, §6.1)
FastAPI には依存しない（開発ルール2 / U4）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --- operation 語彙（migration 043 の CHECK 制約と一致させる） ---
OPERATIONS = ("chat", "structured", "embedding", "vision", "transcribe", "tts")

# --- usage_source 語彙（U1: 実測と推計を混ぜて単一の数値にしない。分離集計の単位） ---
USAGE_SOURCES = ("reported", "estimated_tokenizer", "estimated_heuristic")

# 帰属（feature）未設定時の既定値。記録自体は fail-open（消費量を落とさない）。
UNATTRIBUTED = "unattributed"

# feature 語彙（設計書 §6.1 の「文脈セット地点と feature 語彙」表を定数リスト化したもの）。
# CHECK 制約はかけない（enforce しない）— 新機能追加時に計測が壊れる方が害が大きいため。
# あくまで参照用の正本であり、未知の feature を record() が拒否することはない。
KNOWN_FEATURES = (
    UNATTRIBUTED,
    # --- 解析パイプライン（core/document_pipeline/orchestrator.py がステージ単位でセット） ---
    # "pipeline"（無印）は run_id 確定直後の bind_usage_context 直後、最初の
    # report_start("pipeline:{stage}") が呼ばれるまでの一瞬だけ存在しうる暫定値。
    "pipeline",
    "pipeline:grobid_parse",
    "pipeline:document_structure",
    "pipeline:figure_image_extraction",
    "pipeline:source_chunking",
    "pipeline:source_embedding",
    "pipeline:source_summary_ja",
    "pipeline:evidence_registry",
    "pipeline:paper_skeleton",
    "pipeline:rhetorical_role",
    "pipeline:claim_qualification",
    "pipeline:claim_object_builder",
    "pipeline:equation_semantics",
    "pipeline:symbol_registry",
    "pipeline:derivation_chain",
    "pipeline:figure_table_semantics",
    "pipeline:apparatus_semantics",
    "pipeline:thesis_reconstruction",
    "pipeline:dsl_linking",
    "pipeline:dsl_embedding",
    "pipeline:component_assembly",
    "pipeline:component_graph",
    "pipeline:narrative_annotator",
    "pipeline:contextual_explanation",
    "pipeline:discuss_opening",
    "pipeline:landscape_placement",
    "pipeline:course_mapping",
    "pipeline:blueprint",
    "pipeline:export_validation",
    "pipeline:persist_claims_components_graph",
    "pipeline:theory_modules",
    "pipeline:identity_candidates",
    "pipeline:visual_explainer",
    "pipeline:extractor",
    # --- 学習（routes/learning.py の各チャット経路・音声） ---
    "learning:chat",
    "learning:chat_casual",
    "learning:chat_discuss",
    # IK-1192: 学習チャットの根拠の採用の判定（上位 K 件が問いの答えを含むか。1 往復 1 回・fast）。
    "learning:chat_adoption_judge",
    # レクチャー一時停止中の割込み質問（routes/lecture.py::lecture_interrupt_chat）。
    # 講義中の1往復で、履歴も同じトピックのスレッドへ保存される。従来は帰属なし
    # （unattributed）で記録されていた配線漏れの是正。
    "learning:lecture_interrupt",
    # 理解サイクル Phase 2（docs/features/understanding_cycle_design.md §8）: AI 4モードの
    # うち Elicit/Diff は既存 learning_chat の1コール地点に相乗りするが、U層タグは
    # discuss/casual と同様に分離計測する。
    "learning:cycle_elicit",
    "learning:cycle_diff",
    "learning:voice_stt",
    "learning:voice_tts",
    "learning:tension",
    "learning:structure_anchor",
    "learning:understanding_check",
    "learning:help_usage",
    # --- 管理画面（コースビルダー・原稿スタジオ・Admin Copilot・Field Atlas） ---
    "admin:course_builder",
    "admin:lecture_rewrite",
    "admin:lecture_generate",
    "admin:lecture_tts",
    # コース内容生成（原稿スタジオの「コース内容を生成」/ パイプライン完了後の自動生成）。
    # core/course_content_builder.py::_generate_course_topic_drafts が
    # トピック1件 = 1コールで授業用ドラフト（student_material / spoken_script 等）を作る。
    # 従来は帰属なし（unattributed）で記録されていた配線漏れの是正。
    "admin:course_content",
    # 原稿スタジオ「理論」タブの理論コンポーネント補完
    # （core/theory_components.py::enrich_theory_components_with_llm。抽出そのものは
    #  非LLM の extract_theory_components_from_dsl）。C層の質問→候補生成
    # （admin:component_candidates）とは別経路なので feature を分ける。
    "admin:component_extract",
    "admin:component_candidates",
    # スキーマ拡張の分析（core/meta_analyzer.py::analyze_unanswered_queries）と
    # 提案の Shadow Testing（core/simulator.py::run_simulation。対象文書ごとに1コール）。
    # どちらも運用系の明示操作で、従来は帰属なし（unattributed）だった配線漏れの是正。
    "admin:schema_analysis",
    "admin:schema_simulate",
    "admin:assistant",
    "admin:reconstruction_authoring",
    "admin:atlas_skeleton",
    "admin:atlas_assist",
    # --- 教材図スタジオ（migration 063、正本 docs/features/teaching_figure_studio_design.md
    # §4.3）。figure_studio は対話1ターン（SVG 生成・修正）、figure_suggest は
    # ギャップ検出 + 図タイプ提案の単発コール。どちらも教員の明示操作のみ。---
    "admin:figure_studio",
    "admin:figure_suggest",
    # --- 論文の図解（PV層, migration 099、正本 docs/features/paper_visual_explainer_design.md
    # §12）。visual_explainer は図の生成 1 コール、visual_explainer_verify は独立照合 1 コール、
    # visual_explainer_tts は図 1 枚ぶんの読み上げ。いずれも教員の明示操作のみ。---
    "admin:visual_explainer",
    "admin:visual_explainer_verify",
    "admin:visual_explainer_tts",
    # 動画の演出（読み上げの文ごとに図のどこを強調するかを閉じた候補から選ぶ 1 コール・§17.3）。
    "admin:visual_explainer_direction",
    # 特有の概念の図（概念を選ぶ 1 コール + 概念ごとに描く 1 コール。§21）。
    "admin:visual_explainer_concept",
    # --- 理論モジュールの部品の短い名前（docs/features/theory_architecture_diagram_design.md §12）。
    # 教員の明示操作 1 回 = 生成 1 コール（+ 検査で全滅したときの作り直し 1 コール）。---
    "admin:theory_part_names",
    # --- 手法のカード: 式の手順の型の読み取り（docs/features/method_cards_design.md §21.3）。
    # 教員の明示操作 1 回 = 手順の束ごとに 1 コール（最大 4 コール）。---
    "admin:method_kinds",
    # --- 手法のカード: 名前のある手法の原案（method_cards_design.md §22.4）。
    # 教員の明示操作 1 回 = 手順 1 つ = 1 コール。---
    "admin:method_names",
    # --- 攻略の型のライブラリ: 論文の攻略の読み取り（attack_pattern_library_design.md §7.4）。
    # 教員の明示操作 1 回 = 1 コール（応答が読めない・根拠ゼロのときだけ修復 1 コール）。---
    "admin:attack_readings",
    # --- D層（Doubt Layer） ---
    "doubt:scope_candidates",
    "doubt:assumption_normalize",
    # 賭け金の台帳（SL層, migration 067）— 反証条件候補抽出 worker
    # （doubt:scope_candidates と同型・独立カウンタ。正本
    # docs/features/stakes_ledger_design.md §3.3/§10）。
    "doubt:falsification_conditions",
    # --- W層（Element Deliberation Workspace）。cross_corpus は §4.2 chunk-proxy レンズの
    # embedding 生成（Phase 1）。chat/vision は面③対話（Phase 2、設計書 §0 W9）の
    # 1ターン=1構造化出力コール（core.llm.generate_conversation_turn）。standardization は
    # Phase S 標準化判定 worker（知識ネットワークビジョン §6・三角測量の証拠①LLM 事前知識）。---
    "deliberation:cross_corpus",
    "deliberation:chat",
    "deliberation:vision",
    "deliberation:figure_reanalysis",
    "deliberation:standardization",
    # グラフ対話レビューの「グラフ全体対話」（正本
    # docs/features/graph_dialogue_review_design.md §5）。コスト上限は W層対話の
    # CostGate に相乗り（GR5）— 計測上の帰属だけを分離する。
    "deliberation:graph_chat",
    # グラフレビュー画面の音声対話（管理画面のハンズフリー入出力）。学習側の
    # ``learning:voice_*`` と同じく STT / TTS の呼び出しで、モデル選択の対象外
    # （scene は読み取り専用の音声場面へ束ねる）。教員・管理者のみ。
    "deliberation:voice_stt",
    "deliberation:voice_tts",
    # --- 論文ディスカバリー層 Phase 3（正本 docs/features/paper_discovery_design.md §6）---
    # 候補アブストラクトの埋め込み（1検索 = 1バッチコール）。発見層で LLM/embedding を
    # 使う唯一の地点で、モデル選択の対象外（embedding は M5 で scene を持たない）。
    "discovery:ranking",
    # 論文レーダー（正本 docs/features/paper_radar_design.md §5.3）— 起点論文と候補
    # アブストラクトの比較分析（1リクエスト = 1コール）。発見層で**テキスト**生成を
    # 使う唯一の地点で、教員の明示ボタンでのみ発火する（PR5）。
    "discovery:compare",
    # --- 検証シミュレーション層（SB層、正本 docs/features/simulation_bridge_design.md §5.1 / §5.4）---
    "simulation:codegen",
    "simulation:revision",
    # v1.1（§14.3）: 学習者が「動かして確かめる」から起動する生成・改訂提案（教員の操作と帰属を分ける）
    "learning:simulation_codegen",
    "learning:simulation_revision",
    # --- 作業台（正本 docs/features/workbench_design.md §7）---
    # 反例役（枠にはみ出す論文の指摘）と対立する枠（丸ごとの別案）。各 1 コール・本人キーの日次上限。
    "workbench:counterexample",
    "workbench:rival_frame",
    # --- 知識の空間（正本 docs/features/knowledge_space_design.md §4.3）---
    # 行き先を持ち手で選ぶ対話。1 往復 = 1 コール・本人キーの日次上限。
    "admin:knowledge_space_talk",
    # 声の入出力（正本 docs/features/knowledge_space_voice_design.md §6.4）。読み取り専用の音声の scene。
    "admin:knowledge_space_voice_stt",
    "admin:knowledge_space_voice_tts",
    # --- 埋め込み ---
    "embedding:chunks",
    "embedding:library_search",
    # W層「共通部品と結びつける」の検索（IK-0928。core/library/search.py の
    # FEATURE_SHARED_PART_SEARCH。embedding: プレフィックスで scene 対象外 = M5）。
    "embedding:shared_part_search",
    # help_kb ベクトル補助層（Phase 3 ①、正本 docs/features/manual_help_kb_design.md
    # §5）。core/help_kb/vector.py::sync_manual_vectors が凍結節を埋め込む際に使う。
    "admin:help_kb_embed",
    # 分野マップのベクトル係留層（正本 docs/features/atlas_vector_anchoring_design.md
    # §4/§5）。骨格ノードのプロトタイプ埋め込みとギャップ候補ラベルの埋め込みが使う。
    # VA5 でモデル切替は非対応（`embedding:` プレフィックスにより scene 対象外）。
    "embedding:atlas_anchors",
    # 作業台の当てはまりの計算（正本 docs/features/workbench_design.md §6）。枠のノード（題 + 説明）を
    # 1 回の計算につき 1 バッチ埋め込む。`embedding:` プレフィックスで scene 対象外（M5）。
    "embedding:workbench_fit",
)


@dataclass
class UsageEvent:
    """1回の LLM / TTS / STT 呼び出しの使用量記録（migration 043 の1行に対応する）。

    id 系の帰属フィールド（user_id / document_id / run_id）はすべて文字列のまま保持する
    （DB 側で CAST するのは recorder の責務。FK は張らない設計 — §5）。
    """

    provider: str
    model: str
    operation: str
    feature: str
    usage_source: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None
    input_characters: int | None = None
    output_characters: int | None = None
    image_count: int = 0
    audio_bytes: int | None = None
    tts_characters: int | None = None
    duration_ms: int | None = None
    success: bool = True
    error_type: str | None = None
    user_id: str | None = None
    document_id: str | None = None
    course_id: str | None = None
    run_id: str | None = None
    metadata: dict = field(default_factory=dict)
