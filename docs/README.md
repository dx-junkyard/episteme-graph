# episteme-graph ドキュメント

> 大学院生の学習プロセスを支援する **知識グラフ管理システム** の設計・動作解説ドキュメント。
> ソースコードを読み解いて整理した、開発者・運用者向けの解説集です。

> **利用者向けマニュアル:** 立場別（受講者 / 教員 / システム管理者）の使い方と仕様の
> まとめは [manual/](manual/README.md) を参照してください。以下は開発者・運用者向けの
> 設計・動作解説です。

このディレクトリは「**ビジョン → 全体像 → 機能群別の詳細**」という構成になっています。

---

## 0. まず読むもの

| 目的 | ドキュメント |
|---|---|
| このシステムの**思想・設計原則**を知りたい | [ビジョンと思想（正本）](vision.md) — ミッション / 知識観・学習観 / AIの役割 / 横断14原則（2026-09-04 改訂版）/ 機能群マップ |
| **なぜこのシステムが必要か**を知りたい（外部ステークホルダー向け） | [サービスデザイン](service_design.md) — 現状認識 → 課題 → gap → UX → 機能への対応表 |
| **vision → UX → feature のつながりをヒアリングし、機能を見直したい** | [機能見直しとヒアリング](feature_review.md) — 利用場面・質問の順序・既存機能と検証の限界・未決の判断点・回答の記録様式 |
| **どの層が何の機能で、どの migration か**を知りたい | [レイヤー索引表](architecture/layer_registry.md) |
| 開発ルール・各層の実装規約を知りたい | [AGENTS.md](../AGENTS.md)（リポジトリルート。`CLAUDE.md` は取り込み 1 行） |
| 過去の課題が**どんな原因の型**で、**どう見つかり・どう解かれたか**を引きたい | [課題ナレッジ](issue_knowledge/README.md) — 4 軸の座標（処理・構造・接続・統制）・発見観点・解決観点・型の辞書・索引 |
| コーディングエージェントが回す**改善サイクル**の段・規律・自律と人の線引きを知りたい | [改善サイクル（運用規約）](architecture/improvement_cycle.md) — 発見 → 選別 → 設計 → 実装 → 検証 → 是正 → 記録 → 体系の育成。サイクル自身の課題も課題ナレッジへ |
| 課題ナレッジが**本当に効いているか**（蓄積と活用の検証・想起シートの導入）を知りたい | [課題ナレッジの効果検証 2026-10-02](architecture/issue_knowledge_effectiveness_review_2026-10-02.md) — 記録から確認できた蓄積と活用の差・導入した読み込み経路（`issue_knowledge/recall.md`・設計書の pre-mortem 節・索引 §14.5） |
| 立場の異なる**ペルソナ集団に実物のコースを通しで受講させて UX を確かめる**仕組みを知りたい | [ペルソナ通し受講テスト（設計中）](architecture/persona_enactment_testing_design.md) — 砂場・宇宙物理コーパスの snapshot・学生／教員ペルソナ・API／ブラウザ実行器・5 系統の審判・課題ナレッジへの起票と改善サイクル接続 |

---

## 1. このシステムは何をするのか

研究者・大学院生が直面する **「散在する先行研究の統合」** と **「前提知識の体系的習得」** を
解決するために、PDF 論文を投入するだけで知識をグラフ構造に変換し、それを土台に
対話型・**産出型**の学習体験を提供します。

利用者から見た大枠は次の 7 つの機能群です（思想との対応は [vision.md](vision.md) §8）。

| 群 | やること | 主なキーワード |
|---|---|---|
| 1. 知の構造化 | PDF を概念・主張・数式・導出・理論操作グラフに自動構造化 | A層パイプライン / L層（図・装置）/ カートリッジ |
| 2. 学びの対話と講義 | 構造の上での RAG チャット・論文との議論・音声講義 | discuss / casual音声 / レクチャー / コーパス回遊（論文の海） |
| 3. 理解の産出と痕跡 | 予測・再構成・違和感・問いを本人の痕跡として育てる | R層 / 理解サイクル / tension / わたしの地図 / わたしの記録 / 帰還の扉 / 構造の降下路 |
| 4. 地図と位置づけ | 分野の中の「いまここ」と論文の位置づけ | Field Atlas / ランドスケープ / カテゴリギャップ / VA層（ベクトル係留）/ RE層（辺候補・推定の糸） |
| 5. 疑いと検証 | 合意と検証を分離した台帳と、学習者自身の試行 | D層 / SL層（賭け金の台帳）/ ゼミ前ブリーフ / SB層（検証シミュレーション・自分で確かめた試行） |
| 6. 教員の検討と共同体 | 説明の並存・承認・要素検討・共通部品化 | C層 / W層 / ライブラリ / 図スタジオ / グラフ対話レビュー（+論文層） |
| 7. 運営基盤 | 権限・アカウント・版管理・通知・ガイダンス・AI運用・コーパスの成長 | V層 / G層 / Copilot / U層 / M層 / help_kb / アカウントライフサイクル / URL取得 / 論文ディスカバリー・レーダー |

---

## 2. 全体アーキテクチャ

```
┌────────────────────────────────────────────────────────────┐
│ ブラウザ                                                    │
│   index.html + app.js   … 学習UI（学生, ES6+ SPA）          │
│   admin.html + admin.js … 管理UI（教員/管理者, ES5互換 SPA） │
└───────────────┬────────────────────────────────────────────┘
                │ HTTP (REST/JSON, JWT)
        ┌───────▼────────┐  ← 外部公開はこの 3000 番ポートのみ
        │ frontend       │  nginx：静的配信 + /api リバースプロキシ
        │ (nginx :3000)  │
        └───────┬────────┘
                │ (Docker内部ネットワーク episteme)
        ┌───────▼─────────────────────────────────────────────┐
        │ api-server (FastAPI :8001)                           │
        │   backend/api/   … 認証・学習・管理エンドポイント     │
        │   backend/core/  … 抽出・埋め込み・RAG・講義・各層コア │
        │   src/episteme_graph/agents/ … PDF解析Agent群        │
        └──┬──────────┬──────────┬──────────────────────────────┘
           │          │          │
   ┌───────▼──┐ ┌─────▼────┐ ┌───▼─────────┐
   │PostgreSQL│ │ MinIO    │ │ LLM / TTS   │
   │+ pgvector│ │(S3互換   │ │ OpenAI /    │
   │ (正本)   │ │ 原本)    │ │ Gemini      │
   └──────────┘ └──────────┘ └─────────────┘
                              ┌─────────────┐
                              │ GROBID      │
                              │ (PDF解析)   │
                              └─────────────┘
```

各データストアの役割分担：

- **PostgreSQL + pgvector（正本）** — ユーザー・認証、教材/ドキュメントメタデータ、チャンク本文+埋め込みベクトル、学習者状態・関心痕跡、コース、対話履歴、理論コンポーネント/claim/操作グラフ、各層のテーブル群（承認・疑義・版管理・通知・台帳 …）
- **MinIO（S3 互換）** — PDF 原本、図画像（抽出図・教材図）など
- **GROBID** — PDF → TEI-XML の構造解析（利用不可時は PyMuPDF にフォールバック）
- **LLM / TTS** — OpenAI または Gemini（`LLM_PROVIDER` で切替）、TTS は OpenAI / Google。モデルの場面別選択は M層（`core/llm_policy.py`）が単一正本

> 旧 Neo4j は書き込み経路がなく実質未使用だったため 2026-07 に撤去済み。
> マイグレーションは `backend/db/*.sql`（init + 002〜076（2026-09-03 時点）、毎起動・番号順・
> 冪等再実行）が唯一の正本。番号の一次情報は常に `ls backend/db/` の実ファイル名。

詳細は [アーキテクチャ概要](architecture/overview.md) と [デプロイ構成](architecture/deployment.md) を参照。

---

## 3. データの流れ（ハイレベル）

### 教材投入（教員）
```
PDF アップロード（ファイル / URL 指定 / arXiv ディスカバリー・論文レーダーからの取り込み）
  → MinIO 保存 → GROBID / PyMuPDF でテキスト化
  → PDF解析 Agent パイプライン（named 29 ステージ。`PIPELINE_STAGES` は終端マーカー
     `completed` を含め 30 エントリ）で
     構造・主張・数式・導出・理論操作グラフ・文脈説明・discuss開幕素材・
     ランドスケープ配置を段階的に生成
  → チャンク+埋め込みを PostgreSQL(pgvector) へ
  → 理論コンポーネント・操作グラフを PostgreSQL へ / 図画像を MinIO へ
  → コースビルダーでコース化 → 地図バインディング → リリース前確認 → 公開
```
→ [パイプライン概要](pipeline/overview.md) / [Agent 詳細](pipeline/agents.md)

### 学習（学生）
```
公開コースを受講登録（learning_states に1行。コース本体は複製しない）
  → トピック選択 → RAG チャット / discuss（論文と議論）/ レクチャー受講
  → 予測・再構成・違和感・問いが本人確定の痕跡として蓄積
  → 「わたしの地図」・分野の地図で自分の位置と旅を確認
  → コースの外は「論文の海」（コーパス回遊）から可視の論文へ直接議論
  → 痕跡の一覧は「わたしの記録」（主権台帳）で本人だけが読める
```
→ [学習機能](features/learning.md) / [RAG チャット](backend/rag-chat.md)

---

## 4. ドキュメント一覧

### アーキテクチャ / 基盤

- [ビジョンと思想（正本）](vision.md) — ミッション・認識論・横断設計原則・機能群マップ
- [アーキテクチャ概要](architecture/overview.md) — システム全体構成、ディレクトリ構成
- [デプロイ構成](architecture/deployment.md) — Docker Compose、環境変数、ネットワーク設計
- [データモデル](architecture/data-model.md) — PostgreSQL テーブル設計、マイグレーション一覧
- [レイヤー索引表](architecture/layer_registry.md) — 全レイヤーの正本設計書/実装場所/migration 対応
- [candidate → confirm 共通プリミティブ](features/candidate_flow_design.md) — 候補→確定ワークフローの共通制御フロー（`core/candidate_flow.py`）
- [段階ラベル辞書の正本](features/label_vocab_design.md) — 生値→段階ラベルの境界と共有語彙表（`core/label_vocab.py`）
- [新機能 PR チェックリスト](development_checklist.md) — docs 3点セット・境界回帰テスト・アンカー整合
- [改善サイクル（コーディングエージェントの運用規約）](architecture/improvement_cycle.md) — 段の宣言・各段の規律・サイクル自身の課題の記帳・自律と人の線引き・索引 §14 の計器の読み方
- [ペルソナ通し受講テスト（UX 検証の刷新・設計中）](architecture/persona_enactment_testing_design.md) — 不変条項 PE1〜PE10・砂場と snapshot・ペルソナ 2 集団・行為レジストリ・審判 A〜E・改善サイクルへの接続・段階導入 Phase 0〜4・オーナー判断 D1〜D3

### バックエンド

- [API とルーティング](backend/api.md) — エンドポイント一覧、認証・RBAC・開示範囲
- [コアエンジン](backend/core-engine.md) — `backend/core/` 各モジュールの責務
- [RAG チャットフロー](backend/rag-chat.md) — 検索 → 生成 → 誤解検出、出所判定、casual、tension

### 群1: 知の構造化（A層・L層・カートリッジ）

- [パイプライン概要](pipeline/overview.md) — PDF → ナレッジグラフの全ステージ
- [論文の抽出単位](pipeline/extraction-units.md) — ブロック → チャンク／evidence → atomic claim → 理論部品
- [PDF 解析 Agent 詳細](pipeline/agents.md) — 各 Agent の役割・入出力・LLM/決定論の区別
- [カートリッジシステム](pipeline/cartridges.md) — ドメイン固有語彙・検証ルールの注入
- [DSL と理論操作グラフ](pipeline/theory-graph.md) — SMILES 風 DSL、TheoryOperationGraph、ソースバッキング
- [動的スキーマ進化](pipeline/schema-evolution.md) — 未回答クエリ → 提案 → Shadow Testing → 再抽出
- [画像パイプライン + ナレッジライブラリ（L層）](features/image_pipeline_knowledge_library_design.md)
- [図解析の反証型反復検証（#499）](features/contextual_figure_analysis_iterative_verification.md)
- [教員指示付き図再解析](features/guided_figure_reanalysis_design.md)
- [図⇄概念構造の接続](features/figure_concept_linking_design.md)
- [生成言語を A層の生成文へ運ぶ（run options `language`・IK-0571）](features/generation_language_design.md)

### 群2: 学びの対話と講義

- [学習機能（学生UI）](features/learning.md) — 3パネルUI、RAGチャット、音声会話、レクチャー
- [「論文と話す」discuss モード](features/discussion_mode_design.md)
  ／[対話の歩調合わせ](features/discuss_dialogue_alignment_design.md)
  ／[応答の骨格（答え→確認→問い返し1つ・鏡は核心語のみ）](features/dialogue_response_shape_design.md)
  ／[開幕素材のオーサリング](features/discuss_opening_authoring_design.md)
  ／[観測基盤](features/discuss_observation_design.md)
  ／[コーパス回遊層（コース無し議論・コーパス地図・地図の端）](features/corpus_roaming_design.md)
- [レクチャースライド同期 + 音声言語切替](features/lecture_slide_sync_design.md)
  ／[音声生成の準備確認フロー（#491）](features/lecture_audio_generation_readiness.md)
- [学習画面UI再編 + インスペクト/ホバー係留](features/learning_ui_inspect_hover_design.md)

### 群3: 理解の産出と痕跡

- [再構成ループ（R層）](features/reconstruction_loop_design.md)
- [理解サイクル（UCサイクル）](features/understanding_cycle_design.md) — OPEN→ELICIT→…→REVISIT
- [構造帰属型の問い記録（B層）](features/structure-anchored-questions.md)
- [個人知識ネットワーク（わたしの地図・旅）](features/personal_knowledge_network_design.md)
  ／[外部レビュー](features/personal_knowledge_network_review.md)
  ／[いまここの周り（近傍関係ビュー）](features/personal_map_nearby_design.md)
  ／[広がり装置（名前のある霧ほか）](features/personal_map_curiosity_design.md)
- [component 根拠カードのチップ化 + 文脈API](features/component_evidence_redesign.md)
- [学習者向け要素文脈API](features/learner_element_context_design.md)
  ／[要素文脈の提示再設計](features/element_context_presentation_redesign.md)
- [数式ホバー内容](features/equation_hover_content_design.md)
  ／[数式文脈パネル表示](features/equation_context_panel_display_design.md)
- [痕跡kind登録簿と主権台帳v1「わたしの記録」](features/trace_registry_sovereignty_ledger_design.md) — パーソナライズ実装計画 Phase 1
- [帰還の扉（帰還の三段 v1）](features/return_door_design.md) — 同 Phase 2
- [構造の降下路（足場ダイヤル・楽屋 v1）](features/structure_descent_design.md) — 同 Phase 3

### 群4: 地図と位置づけ

- 分野の地図（Field Atlas）: [オーバーレイ仕様（正本・2026-08-14 再構成版）](features/field_atlas_overlay_spec.md) /
  [骨格](features/field_atlas_skeleton.md) /
  [バインディング](features/field_atlas_binding.md) /
  [修正報告](features/field_atlas_correction_reports.md) /
  [DB 管理化](features/field_atlas_db_managed_skeleton.md) /
  [詳細パネル](features/field_atlas_detail_panel.md) /
  [骨格エディタ強化](features/field_atlas_skeleton_editor_upgrade.md) /
  [バインディング該当なしUX + ドメインライフサイクル](features/atlas_binding_lifecycle_design.md)
- [知識ランドスケープ（配置層）](features/knowledge_landscape_design.md)
- [カテゴリギャップ候補（地図を論文から育てる）](features/category_gap_candidates_design.md)
- [分野マップのベクトル係留層（VA層 — アンカー埋め込み・別名レジストリ・着地予測）](features/atlas_vector_anchoring_design.md)
- [分野マップの関係表示（辺候補レビューと推定の糸）](features/atlas_relation_edges_design.md)
  ・親: [表示原則の討議記録](architecture/field_map_display_principles_2026-08-29.md)
- [分野マップのノード版間対応（地図を改訂しても論文の位置づけが切れない）](features/atlas_node_correspondence_design.md)
- [リリース前の確認フロー](features/release_review_flow_design.md)

### 群5: 疑いと検証

- [疑義・認識的地位台帳（D層）](features/doubt_layer_issues.md)
- [賭け金の台帳（SL層）](features/stakes_ledger_design.md) — 反証条件・観測反実仮想・独立支持経路・晴れ間

### 群6: 教員の検討と共同体

- [承認・共有レイヤー（C層）](features/endorsement-sharing.md)
- [要素検討ワークスペース（W層）](features/element_deliberation_workspace_design.md)
  ／[外部レビュー](features/element_deliberation_workspace_review.md)
  ／[要素中心コンテキストレンズ（#498）](features/element_context_lens_design.md)
  ／[要素インベントリ](features/element_inventory_design.md)
  ／[グラフ対話レビュー（教材起点のグラフ確認・承認画面）](features/graph_dialogue_review_design.md)
  ／[グラフの論文層（フレームに論文を肉付けする層）](features/graph_paper_layer_design.md)
  ／[理論モジュール層（式の操作に「接点の狭さ」で境目を入れる中間層）と claim チェーンの位置づけ（**設計中**・オーナー判断待ち）](features/theory_module_layer_design.md)
  ／[理論の構成図（理論モジュールをアイコンと構成図の文法で見せ、押すと詳細と論文での該当箇所へ移る）](features/theory_architecture_diagram_design.md)
  ／[手法のカード（アイコンの中の違いを型で分け、説明の行き先を 1 枚にする。**Phase 1〜4 実装済み**・§24 = カードの下絵を絵の部品ライブラリの目録に「手法の下絵」として登録し、同梱の絵の直しを既存の DB に届ける（2026-12-05）・MC-O1 / MC-O2 は裁定待ち）](features/method_cards_design.md)
  ／[攻略の型のライブラリ（論文が何に阻まれ、何を手放して進んだかを型で並べる。**設計中**・実装未着手）](features/attack_pattern_library_design.md)
  ／[2 本の論文の部品を並べて比べる（式の形・記号・手続きを「両方にある / 片方だけ」に分ける読み時導出）](features/paper_pair_compare_design.md)
  ／[知識オブジェクト層（構造化成果を stable_key 付きの一級の行にし、再解析を supersede 遷移にする層。知識構造の見直し Phase 1）](features/knowledge_objects_design.md)
  ／[学ぶ単位の一級化（論文の「教える単位」を `learning_units` の行にし、コース topic をその並びにする層。知識構造の見直し Phase 2）](features/learning_units_design.md)
  ／[概念レジストリ（`library_entries` を軸に、概念を SKOS 語彙でリンクする層。同一性候補・別名・関係・地図との対応。知識構造の見直し Phase 3）](features/concept_registry_design.md)
  ／[共通ライブラリの全体構想（論文をまたいで「同じ形」を同じものとして扱う場所。語・式・手続き・前提・確かめ方の 5 層、育ち方、論文との接続。**設計中**・オーナー判断待ち）](features/shared_library_vision_design.md)
  ／[作業台（利用者が自分の部品と枠を立て、コーパスと AI にぶつけて鍛える場。当てはまりの計算・反例役・対立する枠。**設計中**）](features/workbench_design.md)
  ／[論文のライセンス（arXiv の取得時に利用条件を確かめて論文と一緒に持つ・既存分は後付け・束の来歴に載せる。**実装済み（v1）**）](features/paper_license_design.md)
  ／[紹介の枠（指導者が読む順・見る所・問いを若手に渡す面。宛先は既存の開示範囲・読み手は読み取り専用・閲覧できない論文は事実文だけ。**実装済み（v1）**）](features/reading_path_design.md)
  ／[主張の概念接地（主張の `concepts` 欄に分野の言葉を供給する。Phase 3 の追補 K-2。記号は概念マップに出さない）](features/claim_concept_grounding_design.md)
  ／[知識の転用層（束の往復 export JSON-LD + import・RAG への構造 1 hop・参照の健全性・版の語彙・D/C層の表現語彙。知識構造の見直し Phase 4）](features/knowledge_transfer_design.md)
  ／[画面文脈アダプター（AI 対話に「いま見ている画面」を渡す層）](features/assistant_screen_adapter_design.md)
  ／[学習チャットの入口統合（様相はサーバが推定・casual のテキスト入口。**実装済み**）](features/learning_chat_entry_unification_design.md)
  ／[LLM 応答ストリーミング（学習チャットの逐次配信と停止。**Phase 3-a 実装済み**・既定 off）](features/llm_response_streaming_design.md)
- [二層説明（generic/contextual）+ 図のコース流通](features/hierarchical_context_explanation_design.md)
- [教材図スタジオ（AI対話SVG生成）](features/teaching_figure_studio_design.md)
- [管理機能（教員/管理者UI）](features/admin.md)
- [宣言された弁と静かな計器（教員支援 v1）](features/teacher_triage_instruments_design.md) — パーソナライズ実装計画 Phase 4
- [確定文脈の記帳（decision_context）](features/decision_context_design.md) — 一括確定（リリース前の確認・説明レビューの一括承認）に「何が提示され・何が選べ・どこから再審できるか」を監査 payload として必須記帳。vision.md §4 改訂原則1（2026-09-04）の実装
- [ゼミ前ブリーフと鏡面化](features/seminar_brief_mirroring_design.md) — 同 Phase 5

### 群7: 運営基盤

- [認証・権限・開示範囲](features/auth-visibility.md)
  ／[アカウントライフサイクル管理（一覧・停止・削除・リセット・利用実績照会）](features/account_lifecycle_management_design.md)
  ／[研究者ロール（研究の面を使えて、教える面と学習者の集約には届かないロール。ロールは「できること」の束として 1 か所に宣言。**実装済み**・RC-O1〜O3 は裁定待ち）](features/researcher_role_design.md)
  ／[画面の全体構成（道具のタブをやめ、対象（論文・コース・部品）のページに面として置く。上の帯を 3 ページで共通にし、出し分けは権能の応答から。**設計中**・PG-O1 / PG-O2 は裁定待ち）](features/screen_structure_design.md)
  ／[知識の空間（いま立っている部品の周りを、種類をまたいでたどる画面。グラフレビューから切り替える。読み取り専用・視点起点・対話で行き先を探す。**実装済み（v1）**）](features/knowledge_space_design.md)
  ／[知識の空間の音声対話（対話の窓に声の入出力を足す。声で動かす・声で探す・声で考える（壁打ち）。操作は閉じた語彙から持ち手で選ぶ。**実装済み（v1）**）](features/knowledge_space_voice_design.md)
  ／[オブジェクトスコープ権限是正（Security Phase 3）指示書](features/security_and_context_phase3_implementation_directive.md)
  ・[完了報告](features/security_and_context_phase3_completion_report.md)
- [URL指定による教材取得（取得先ドメイン許可リスト + SSRF ガード）](features/url_material_upload_design.md)
- [論文ディスカバリー層（arXiv 分野購読とコーパス成長ループ）](features/paper_discovery_design.md)
  ／[論文レーダー（教材起点の類似論文探索と比較分析）](features/paper_radar_design.md)
  ／[コーパスを補う論文（地図の薄い領域・検証記録の無い前提・基盤論文）](features/corpus_complement_design.md)
  ／[論文レーダーの自律周回（探す → ペルソナの審判 → 取り込む → 確かめる、を bridge で回す検証の方式と実施記録）](features/paper_radar_autonomous_loop_design.md)
- [制度指標カタログ（indicator governance）](features/indicator_governance_design.md) — 運営者・教員向け集約計器の定義・目的・宛先・粒度・非利用（ランキング / 成績 / 推薦 / 自動ゲート禁止）を一箇所に宣言し `GET /api/indicators` で全当事者に公開。vision.md §6.1 原則4 改訂（2026-09-04）の実装
- [可視性6軸の宣言（disclosure axes）](features/disclosure_axes_design.md) — データ種別ごとに「誰に見えて、名前が出るか、引用できるか、評価に使うか、**外部の AI に渡るか**、いつ撤回できるか」を宣言し `GET /api/disclosure` で全当事者に公開。各対話 UI の入力欄には常設の事実文1行。vision.md §5.4（可視性を一軸に畳まない）の実装（2026-09-10）
- [焦点論文（focus document）](features/focus_document_design.md) — 「いまの会話・操作はどの論文についてか」を `core/focus_document.py` の1関数（段順: 明示 → トピック → 直前の引用 → 画面の選択）と1規則（優先）・1規則（ID 衝突は fail-closed）で決め、RAG・前提の説明・画面文脈・記号・要素/部品文脈・降下路・範囲表示・構造帰属が同じ値を受け取る（2026-09-30）
- [表示投影層（display projection）](features/display_projection_design.md) — 学習者向けの全ルート（`/api/learning` / `/api/me` / `/api/atlas`）の戻り値を1つの射影に通し、解析層の内部 ID・生の数値・英語の生成ラベル文を画面に出さない。遮断語彙の正本を `core/display_projection.py` 1箇所に集約（2026-09-30）

- [共有物のバージョン管理（V層）](features/shared_versioning_design.md)
- [状態管理・通知基盤](features/status_notification_design.md)
- [ガイダンス層（G層）](features/guidance_layer_design.md)
- [Admin Copilot（統合AIアシスタント）](features/admin_assistant_design.md)
  ／[チャット型AI支援の共通基盤](features/assistant_common_infra_design.md)
- [利用者マニュアル KB（help_kb）](features/manual_help_kb_design.md)
- [LLM トークン使用量推計（U層）](features/llm_usage_metering_design.md)
- [場面別 LLM モデル選択（M層）](features/llm_model_selection_design.md)

### ビジョン文書・将来構想

- [知識ネットワークビジョン（KN-1〜4、W層/個人知識ネットワークの親文書）](features/knowledge_network_vision.md)
- [ビジョン拡張提案（7分野専門家パネル討論, 2026-08）](features/vision_expansion_proposals_2026-08.md)
- [ビジョン拡張・UX再設計提案書（理解サイクルの原案）](features/vision_expansion_ux_proposal_revised_2026-08-13.md)
- [ビジョン再検証討論 2026-08-29（外部環境に照らした陳腐化チェック・UXギャップ監査）](architecture/vision_review_debate_2026-08-29.md)
- [ビジョン展望討論 2026-09-03（学習・研究の未来と episteme-graph の寄り添い方。「遅さ→答責性」「消費側の半円→生産側の半円」）](architecture/vision_future_debate_2026-09-03.md)
- [ビジョン草案討論 2026-09-04 第1回（「問いが公の知へ育つ共有地」草案の内部整合を叩く。近傍相対性・切断の強度・免疫記憶・段8の未検証可視）](architecture/vision-debate-commons-of-questions-2026-09-04.md)
- [ビジョン草案討論 2026-09-04 第2回（中心テーマ「教育と研究はどこへ向かうべきか」に照らした第1回判定の再審。階段の頂点は職でない・検査に開かれた主張・近傍ごとの免疫記憶・group 上限・再統合の条件）](architecture/vision-debate-education-research-direction-2026-09-04.md)
- [研究調査による再審 2026-09-04（討論の結論を関連研究と照合し、支持 / 条件付き支持 / 要修正 / 未証明を区別。中心比喩を「答責の階段」から「検証可能な判断の循環を学ぶ、保護された共有地」へ置き換え、14原則の改訂案と 12か月 pilot を提示）](architecture/vision-research-evaluation-and-reframed-direction-2026-09-04.md)
- [ビジョン草案「問いが公の知へ育つ共有地」（復元版, 2026-09-04）](architecture/vision-draft-2026-09-04.md) — 原本消失のため討論記録から §骨格を復元したもの。**正本ではない**（正本は [vision.md](vision.md)）。各節の「→ 再審後の扱い」が採用/不採用の対応表を兼ねる
- [段階的翻訳レイヤー（E層・**未実装**）](features/exposition_layer_design.md)
- [論文の図解（Paper Visual Explainer・PV層）](features/paper_visual_explainer_design.md) — 取り込み済みの論文を 4〜6 枚の図と図ごとの音声解説で一望する。図は閉じた語彙の仕様で保存し、教員が原文と並べて確かめた図だけを学習者に出す（PV1〜PV10・見本と原本照合の記録つき）。§17 = 承認済みの図に読み上げと文ごとの強調を重ねた音声解説つきの動画（migration 100・描画コンテナ `video-renderer`）。§20 = 絵の部品ライブラリ（目録・呼び出し口・「部品の一覧」。§20.7 = 目録の `sketches` に手法の下絵が加わり、「部品の一覧」が実機で空白だった欠陥を是正）

### 調査・レビュー記録（完了済みのスナップショット）

いずれも実施当時の記録であり、指摘の多くは解消済み。「やることリスト」として読まないこと。

- [アーキテクチャ整理調査 2026-07（提案1〜20 全実施済み）](architecture/consolidation_survey_2026-07.md)
- [ビジョン×UXギャップ調査 2026-07-16（22/25 修正済み）](architecture/vision_ux_gap_survey_2026-07.md)
  ／[再調査 2026-07-17（🔧/💬 全件解消済み）](architecture/vision_ux_gap_survey_2026-07-17.md)
- [ビジョン×UXギャップ調査「六つのレンズ」2026-09-10（§9 非参照・6観点・是正11 + 提案30 + 着手の地図。詳細は architecture/six_lenses_2026-09-10/）](architecture/vision_ux_gap_six_lenses_2026-09-10.md)
- [知識構造の見直し提案 2026-09-12（実論文2本の原本⇄構造化成果を照合。正本の所在・ID 安定性・学ぶ単位・概念同一性・外部標準の5観点で診断し、「知識オブジェクトの一級化 + 版非依存キー + 概念レジストリ」の段階案を提示。付属調査 A〜E は architecture/knowledge_structure_review_2026-09-12/）](architecture/knowledge_structure_review_2026-09-12.md)
- [論文の再現性レビュー 2026-09-19（Phase 0〜4 実装後の再照合。実論文 12 本で「文章層と学ぶ単位は忠実・式/導出/図表は PDF 経路で未再現」を実測し、打ち切り・式の信頼連鎖・文書構造・接続・計器の是正を第 1 波として実装）](architecture/knowledge_reproduction_review_2026-09-19.md)
- [根の是正 2026-09-30（60 件超の個別修正が当たっていた 4 つの根 — 表示投影の分散・焦点論文の不在・PDF 経路の上流品質・対話の型のプロンプト任せ — を、全ルートが通る 1 箇所と横断ガードレールに畳んだ記録）](architecture/root_cause_consolidation_2026-09-30.md)
- [知識コンポーネントと抽象化の研究展望 2026-09-15（知識部品の利用契約・概要⇄詳細の対応検査・同一性/同値性/類似性の区別・段階的形式化・理解の測り方の5方針。文献調査 + 現行コードの静的確認で、実装提案ではなく研究展望）](architecture/knowledge_components_research_2026-09-15.md)
- [対ユーザー支援エージェント調査（推奨1〜6 実施済み）](architecture/user_assistant_agents_survey_2026-07.md)
- [AI アシスタント UX ロードマップ 2026-09-12（入口統合 → 構造 grounding（SA層 Phase 4） → ストリーミング の3段。順序の根拠・依存・受け入れ条件）](architecture/assistant_ux_roadmap_2026-09-12.md)
- [AI エージェント全件棚卸しと共通化リファクタリング 2026-09-10（パイプライン agent 22 / worker 7 / チャット型 11 / 単発 34地点を A 共通化・B アダプター・C 独自に分類し、llm_step / WorkerSystem / chat_turn / single_shot を新設）](architecture/agent_inventory_and_refactoring_2026-09-10.md)
- [管理画面UX課題 2026-08-01（全件実装済み）](architecture/admin_ux_issues_2026-08-01.md)
- [Issue #494 実装レビュー（指摘6件は現行コードで解消済み）](architecture/issue_494_implementation_review_2026-07-16.md)
- [ドキュメント総点検 2026-08-13（不具合報告）](architecture/doc_review_findings_2026-08-13.md)
- [原則改訂の影響整理 2026-09-04（14原則改訂 → 影響機能 → 実装 / 文書 / 保留の処置表）](architecture/vision_revision_impact_2026-09-04.md)
  ／[機能整備提案](architecture/feature_consolidation_proposals_2026-08-13.md)

### フロントエンド

- [フロントエンド構成](frontend/overview.md) — SPA 構成、画面フロー、API 連携
  （`frontend/public/js/` は 2026-09-03 時点で 38 ファイル。正確な構成は `ls frontend/public/js/` を正とする）

---

## 5. クイックスタート（参考）

```bash
# 環境変数を設定
cp .env.example .env
#  LLM_API_KEY / ADMIN_PASSWORD / JWT_SECRET などを設定

# 全サービス起動（postgres はマネージド or local compose 併用）
docker compose up -d

# ログ確認
docker compose logs -f api-server

# テスト（backend/ からの相対パスは tests/。リポジトリルートからなら backend/tests/）
cd backend && pytest tests/
```

アクセス先・開発手順の詳細は [デプロイ構成](architecture/deployment.md) を参照してください。

> 注: 本ドキュメントはソースコード（`backend/`, `src/`, `frontend/`）を読み解いて整理したものです。
> 実装と差異を見つけた場合は、ソースを正とし本ドキュメントを更新してください。
