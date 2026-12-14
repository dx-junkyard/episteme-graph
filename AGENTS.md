# AGENTS.md

This file provides guidance to coding agents (Claude Code, Codex など) when working with code in this repository.
`CLAUDE.md` はこのファイルを取り込む 1 行だけを持つ。指示の正本はこのファイルで、`CLAUDE.md` に内容を書き戻さない。

## ミッション

大学院生の学習プロセスを支援する知識グラフ管理システム。
文献から抽出した知識をグラフ構造で管理し、RAGベースの対話型学習を実現する。

**2026-11-21 置き直し（オーナー判断・`docs/vision.md` §1.3）**: 育てる能力は「部品化された知識を使いこなして
分野の理解を深める / 新しい概念を立てる / 部品の外側の枠組みを組む」。AI を土台にした研究競争が前提。
共有の構造（部品・地図）それぞれに**本人が書ける対**を持たせる — 正本は
`docs/features/shared_library_vision_design.md`（共通ライブラリ）と `docs/features/workbench_design.md`（作業台）。

横断設計原則の正本は `docs/vision.md` §6（2026-09-04 改訂版・14原則）。新しい層・機能を
設計するときは §6 の表に照らし、原則の例外は設計書に明記する。特に**原則1 の改訂**
（確定は再構成可能な手続にのみ — 一括確定は `decision_context` を記帳）と**原則4 の改訂**
（制度指標は定義・用途を公開、個人ランキングは作らない）を新規実装で守る。

## 技術スタック

| レイヤー | 技術 |
|---|---|
| フロントエンド | Vanilla JS SPA + nginx |
| API | FastAPI (Python 3.11) |
| RDB + ベクトル | PostgreSQL 16 + pgvector (cosine, 3072次元) |
| ストレージ | MinIO (S3互換) |
| LLM | OpenAI API (gpt-4o / text-embedding-3-large) |
| 認証 | JWT (HS256) + bcrypt |

## コマンド

```bash
# 開発サーバー起動（ローカル開発は local オーバーレイを重ねる。
# ベース単独はマネージド DB 前提で postgres コンテナを持たず、開発用ポートも公開しない）
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d

# APIサーバーのみ再ビルド（コード変更後）
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build api-server

# ログ確認
docker compose logs -f api-server

# テスト実行（全件 / backend）
cd backend && pytest tests/

# テスト実行（全件 / agents）
cd src && ../backend/.venv/bin/python -m pytest tests -q

# テスト実行（単一ファイル）
cd backend && pytest tests/test_docs_registry_guardrails.py -v

# アクセス先
# http://localhost:3000              → 学習UI（nginx）
# http://localhost:3000/admin.html   → 管理UI（nginx）
# http://localhost:9001              → MinIO コンソール（docker-compose.local.yml 併用時のみ）
```

**外部公開ポートは frontend:3000 のみ**。`api-server`（8001）はどの compose でも publish せず、
nginx の `/api/*` proxy 経由でのみ到達する（`frontend/nginx.conf`）。Swagger UI（`/docs`）は
nginx に proxy location が無いため**ブラウザからは開けない**。スキーマを見たいときは
`docker compose exec api-server curl -s localhost:8001/openapi.json` を使う。

## アーキテクチャ

### ディレクトリ構成

```
frontend/                      → SPA (HTML/CSS/JS) + nginx リバースプロキシ
backend/api/                   → FastAPI サーバー（認証・学習・Admin エンドポイント）
backend/core/                  → コアエンジン（スキーマ・抽出・埋め込み・検索）
backend/cartridges/            → ドメインカートリッジ定義（particle_physics など）
backend/tests/                 → pytest テスト（FastAPI / core 用）
backend/scripts/               → 初期化スクリプト
src/episteme_graph/agents/     → PDF解析エージェント群（アップロード後処理）
src/tests/                     → agents 用 pytest テスト
```

### バックエンド主要ファイル

| ファイル | 役割 |
|---|---|
| `backend/core/schema.py` | 全 Pydantic モデル定義（OntologyType, CorePredicate, PaperStructure など） |
| `backend/api/main.py` | FastAPI アプリ本体（lifespan・全ルーターのフラット登録。admin 系子ルーターは `prefix="/api/admin"` で main.py から直接登録する — admin.router に子ルーターを include しない（Tier 3-17c）。本数は Tier 3-17c 当時の13本から増え **25本（2026-09-13 時点）**。正本はコードで、`prefix="/api/admin"` の登録行を数える） |
| `backend/api/routes/lecture_studio/` | 原稿スタジオルーター（Tier 3-17a で `_shared` / `scripts` / `pipeline` / `topics` に分割したパッケージ。`__init__.py` が router と互換シンボルを再エクスポートするため import 面は旧単一ファイルと同じ） |
| `backend/core/extractor.py` | GROBID 変換（PDF→TEI XML）。orchestrator の下請け。旧 diff/merge は本番未使用のため削除済み（2026-07） |
| `backend/core/embedder.py` | pgvector ベクトル保存・検索 (PostgreSQL) |
| `backend/core/postgres.py` | PostgreSQL セッション管理 |
| `backend/core/llm.py` | OpenAI クライアントファクトリ |
| `backend/core/storage.py` | MinIO S3互換ストレージ |
| `backend/core/llm_worker/` | LLM を呼ぶ系統の共通基盤（client / run_with_repair / CostGate / history に加え、2026-09-10 の棚卸しで `system.py`（worker 7系統の宣言スペック）/ `chat_turn.py`（会話ターン骨格）/ `single_shot.py`（単発 JSON 抽出・降格）/ `embedding.py` を新設。正本は `docs/architecture/agent_inventory_and_refactoring_2026-09-10.md`） |
| `backend/core/privacy.py` | k-匿名ゲートの正本（K_ANONYMITY=3・件数レンジ導出） |
| `backend/core/notification_recipients.py` | 通知宛先解決の共通 JOIN プリミティブ（status 系 / V層が利用） |
| `backend/core/course_data.py` | `learning_courses.data` JSONB の正本スキーマ（CourseData 系 Pydantic モデル＝全て `extra="allow"` + アクセサ群）。course_data への素の dict アクセスを新規に書かない（Tier 3-18） |
| `backend/core/revision_store.py` | draft/freeze/楽観ロックの共通プリミティブ（`RevisionConflictError` / `update_with_revision_lock` / `idempotent_seed_import`。atlas_store と library/store が委譲。Tier 3-20） |
| `backend/core/status/projector.py` | 教材・コース状態導出の正本（MaterialStatus / CourseStatus、バッチ導出 `project_material_statuses_bulk` 付き）。`/api/admin/materials` は projector の導出 + legacy 語彙マッピングを使う — status を独自 JOIN で再合成しない（Tier 3-16） |
| `backend/core/migrations.py` | マイグレーションランナー。`backend/db/*.sql`（init.sql + 番号順ファイル群）が正本で、毎起動・番号順に全ファイルを冪等再実行する（pg_advisory_lock で多重起動排他） |

### データストア構成

- **PostgreSQL（正本）:** ユーザー・認証、教材メタデータ、チャンク本文+embedding (pgvector)、概念構造
  （`theory_components` / `theory_claims` / `theory_component_graphs`）、学習者状態、コース管理、対話履歴、
  コースビルダーセッション、承認・共有（`component_explanations` / `component_endorsements` /
  `component_citations` — 承認・共有レイヤー(C層)）
- **MinIO:** PDF原本 (`raw-papers`)、図画像 (`figure-images`)

### PDF → ナレッジグラフ パイプライン

1. PDF アップロード → MinIO (`raw-papers` バケット)
2. GROBID TEI-XML パース（利用不可の場合は PyMuPDF → 文分割にフォールバック）
3. テキストチャンク → PostgreSQL pgvector に埋め込み（3072次元）
4. PDF解析Agentパイプライン（下記参照）が LLM で構造抽出・意味解析を実行
5. 概念構造・claim → PostgreSQL (`theory_components` / `theory_claims` / `theory_component_graphs`) に保存

### PDF解析エージェント パイプライン（ドキュメントアップロード後処理）

ドキュメントがアップロードされた後、コース作成とは切り離した形で以下のagent群が順番に実行され、最終的に再利用可能な理論コンポーネントを生成する。各agentは独立したモジュールとして `src/episteme_graph/agents/` に実装する。

#### パイプライン概要

**実行順序の正本は `orchestrator._PIPELINE_STEPS`**（全ステージ一覧・種別は
`docs/pipeline/overview.md` §2）。下図は主要 agent の連なりの見取り図で、**ここに順序を
書き写して二重管理しないこと**（保存・埋め込み等の非 agent ステージも省いてある）。

```
PDF ファイル
    ↓
[#216] DocumentStructureAgent   — 文書構造復元（structure-first, parser-driven）
    ↓  DocumentStructureResult (JSON)
[#217] PaperSkeletonAgent       — 論文backbone仮説化（LLM-first）
    ↓  PaperSkeletonResult (JSON)
[#218] RhetoricalRoleAgent      — chunk/span の論理役割判定（LLM-first）
    ↓  RhetoricalRoleResult (JSON)
[#219] ClaimQualificationAgent  — Claim採否・区分・粒度 + atomic rewrite（LLM-first, #317）
    ↓  ClaimQualificationResult (JSON; atomic_claims を含む)
[#220] EquationSemanticsAgent   — 数式ブロック意味役割復元（LLM-first）
                                  + to_equations_export() で equations.json 化
    ↓  EquationSemanticsResult (JSON)
[#237] EvidenceRegistryBuilder  — PDF 原文由来 evidence の一元管理（非LLM）
                                  ※ 採択スパン・式に絞って逐語根拠を張るため
                                    claim_qualification / equation_semantics の後段に置く
    ↓  EvidenceRegistryResult (JSON)
[#237] ClaimObjectBuilder       — 最終 claims.json の決定論的組立（非LLM, #317）
    ↓  ClaimObjectBuildResult (JSON)
[#355] SymbolRegistryBuilder    — 数式記号の定義・表記ゆれ・スコープの一元管理（非LLM）
    ↓  SymbolRegistryResult (JSON)
[#237] DerivationChainAgent     — 式間導出チェーン構築（非LLM）
    ↓  DerivationChainResult (JSON)
[#237] FigureTableSemanticsAgent — 図表の意味復元（caption-first, LLM enricher 任意）
                                  + mention クロスリンク（本文の Fig./Table/図/表 参照から
                                    claim ⇄ 図・表を決定論リンク。crosslink.py, 2026-07-18）
    ↓  FigureTableSemanticsResult (JSON)
[L層]  ApparatusSemanticsAgent    — 図画像の装置・パーツ候補抽出（vision LLM、`analyze_images` オプトイン時のみ）
    ↓  ApparatusSemanticsResult (JSON; 全出力 review_required 系)
[#221] ThesisReconstructionAgent — 中心命題・支持構造の再構成（LLM-first）
    ↓  ThesisReconstructionResult (JSON)
[#222] DSLLinkingAgent          — Claim/Equation/Thesis → DSL グラフ接続（LLM-first）
    ↓  DSLLinkingResult (JSON)
[#223] ComponentAssemblyAgent   — 再利用可能コンポーネント生成（LLM-first + cartridge-aware）
    ↓  ComponentAssemblyResult (JSON)
[#237] CourseMappingAgent       — Component → Course topic 接続（決定論的マッピング）
    ↓  CourseMappingResult (course_info.json)
```

#### 各Agentの実装場所

```
src/episteme_graph/agents/
  document_structure/      → DocumentStructureAgent (#216)
  evidence_registry/       → EvidenceRegistryBuilder (#237)
  paper_skeleton/          → PaperSkeletonAgent (#217)
  rhetorical_role/         → RhetoricalRoleAgent (#218)
  claim_qualification/     → ClaimQualificationAgent (#219)
  claim_object_builder/    → ClaimObjectBuilder (#237)
  equation_semantics/      → EquationSemanticsAgent (#220)
  symbol_registry/         → SymbolRegistryBuilder (#355)
  derivation_chain/        → DerivationChainAgent (#237)
  figure_table_semantics/  → FigureTableSemanticsAgent (#237)
  apparatus_semantics/     → ApparatusSemanticsAgent (L層) — 図画像から装置・パーツ候補（vision LLM）
  course_mapping/          → CourseMappingAgent (#237)
  thesis_reconstruction/ → ThesisReconstructionAgent (#221)
  dsl_linking/          → DSLLinkingAgent (#222)
  component_assembly/   → ComponentAssemblyAgent (#223)
  component_graph/      → ComponentGraphAgent (#266) — TheoryOperationGraph 構築
  narrative_annotator/  → NarrativeAnnotator (#360) — main graph への narrative 注釈（LLM-first, graph 構造非変更）
  contextual_explanation/ → ContextualExplanationAgent — 要素の二層説明（generic / contextual）候補生成（LLM-first・バッチ）
  discuss_opening/      → DiscussOpeningAgent — discuss 開幕の「議論のきっかけ」候補生成（LLM-first・1 document = 1 コール）
  landscape_placement/  → LandscapePlacementAgent — 凍結骨格への論文配置候補 + カテゴリギャップ候補（LLM-first・全ドメイン1コール）
  blueprint/            → BlueprintAgent — CourseMapping + Component からナラティブアーク合成（決定論）
  document_unit_boundary/ → DocumentUnitBoundaryAgent — block 単位の分析対象ユニット検出（非LLM・**パイプライン未統合**）
```

各Agentディレクトリは最低限以下のファイルを持つ:
```
__init__.py
agent.py           → Agent本体クラス
cartridge_loader.py → CartridgeLoader（正本は agents/cartridge_loader.py。各agent側は薄い再エクスポート。固有差分があるagentのみサブクラス化）
input_builder.py   → LLM入力の構築
prompt.py          → プロンプト定義
llm_client.py      → LLM API呼び出し（structured output）
schema.py          → dataclass/Pydanticモデル定義
validator.py       → 出力スキーマ検証
repair.py          → validation失敗時の再試行ロジック
examples/          → サンプル入出力JSON
```

#### 設計原則

**DocumentStructureAgent (#216)**: structure-first（パーサ・レイアウト優先）。意味解釈は行わない。曖昧なblockのみLLM補助。

**PaperSkeletonAgent (#217) 以降**: LLM-first。生成・採否・関係付けの高次判断はLLMに委ねる。入力整形・validation・repairは非LLMで処理する。

**Claim atomic rewrite の責務分担 (#317)**: 長い / paper-level / 複数命題の claim を
1 claim = 1 minimal proposition に再構成する atomic rewrite は **ClaimQualificationAgent**
の正式ステップ（LLM-first）が担当し、結果を `QualifiedSpanRecord.atomic_claims`
（`text` / `normalized_text` / `claim_type_candidate` / `atomicity` / `status` /
`source_span_id` / `evidence_quote` / `qualification_reason` / `confidence`）に出力する。
atomic 化できない箇所は `atomicity="non_atomic"` / `status="review_required"` で保持する
（情報を落とさない）。**ClaimObjectBuilder** は atomic rewrite を行わず、その候補を
ClaimObjectRecord に変換・リンク・検証するだけに責務を限定する。LLM 候補が無い場合の
deterministic split は `atomicity="split_pending"` / `support_status="review_required"`
の review suggestion に留め、確定 `source_backed` atomic claim にはしない。非 atomic /
split_pending claim（`is_atomic=False`）は ComponentGraph / TheoryOperationGraph の
強い backing に使わない。ExportValidationGate は非 atomic / split_pending を明示 report する。

**全Agent共通ルール**:
1. **cartridge-aware**: active cartridgeが指定されていれば語彙・検証ルールに使う。cartridgeがなくても単独動作すること
2. **structured output**: LLM出力は必ずJSONスキーマ検証し、失敗時はrepair/retryを実行
3. **evidence-based**: 各出力フィールドに `reason` と `confidence` (0.0〜1.0) を付与
4. **情報を落とさない**: 不明は `unknown` / `deferred` で保持し、削除しない
5. **maturity・review情報の最終確定禁止**: LLMが提案しても provisional に留める

#### TheoryOperationGraph (ComponentGraphAgent #266 / #302)

`component_graph/normalizer.py` が DerivationChain から **理論操作グラフ (TheoryOperationGraph)** を
決定論的に構築する。**特定分野・特定論文の用語をハードコードしない**（domain-independent）。

- **node / edge の語彙は `operation` から導出する**: `schema.classify_operation()` が
  `define_* → defines` / `linearize_* → linearizes` / `solve_* → solves` /
  `eliminate_* → eliminates` / `derive_* → derives` / `constrain_* → constrains` /
  `diagnose_* → diagnoses` / `compare_* → compares` のように prefix で edge_type を決める。
  `transform` / `relate` / `connect` / `support` / `associate` など抽象的な operation は
  generic 扱いとし warning を出す。generic step でも input/output 両方の式 backing があれば
  equation_detail 層に `partially_source_backed` + `review_reasons=["generic_operation"]` で残し、
  式 backing が無い generic のみ debug 層で `inferred` にする (#361)。
- **source-backing を必ず明示する**: 各 node は
  `linked_equation_ids` / `linked_derivation_ids` / `linked_claim_ids` / `linked_evidence_ids` と
  `source_backing_status`（`source_backed` / `partially_source_backed` / `inferred` / `review_required`）を持つ。
  各 edge は `evidence_equation_ids` / `evidence_derivation_ids` / `evidence_claim_ids` /
  `source_evidence_ids` を持ち、node と同じ語彙の `source_backing_status`
  （`source_backed` / `partially_source_backed` / `inferred` / `review_required`）と、
  そこから `review_status_for_backing()` で導出される `review_status`
  （`source_backed` / `review_required`）を持つ (#311)。
- **review の理由を必ず付与する**: `review_required` の node / edge は `review_reasons` を空にしない
  （`missing_atomic_claim` / `missing_evidence_link` / `missing_equation_link` /
  `missing_derivation_link` / `equation_needs_math_review` / `edge_not_source_backed` /
  `fallback_or_inferred_node` / `source_span_missing` から選ぶ）。
- **fallback / inferred node を main graph で確定扱いしない**: `deterministic_fallback` や
  `inferred` の node は `graph_layer = "debug"` に分離し、`source_backed` にしてはならない（hard error）。
- **graph を 2 層に分離する (#306 / #308)**: main graph は上位理論構成を表す少数の集約 node
  (`graph_layer = "main"`, `component_type = "TheoryOperationNode"`)、式単位の step は
  (`graph_layer = "equation_detail"`, `component_type = "EquationOperationNode"`) に保持する。
  各 detail node は `parent_component_id`、各 main node は `member_component_ids` で相互参照する。
  generic operation は main node にしない（式 backing があれば detail に `partially_source_backed`、
  無ければ debug に `inferred`。#361）。
- **main graph は theory stage 単位で集約する (#308)**: 式 step は `(derivation_id, operation family)`
  ではなく **theory stage** で集約する。stage は `schema.stage_for_edge_type()` が operation の
  edge_type family から domain-neutral に導出する（`defines → theory_basis` /
  `constructs・normalizes → observable_construction` / `linearizes・approximates・substitutes →
  equation_system` / `solves・eliminates → elimination` / `derives・constrains →
  consistency_relation` / `diagnoses・compares → diagnostic_application`）。stage は全 derivation
  を跨いで集約されるため、main graph は理論構成 5–8 個程度のバックボーンになる。stage の候補語彙は
  `schema.THEORY_STAGES` / 表示名は `schema.THEORY_STAGE_LABELS`。特定分野・特定論文の用語は使わない。
- **main label は短い theory stage label にする (#308)**: main node の label は stage label
  （`Theory basis` / `Observation model` / `Observable construction` / `Equation system` /
  `Elimination` / `Consistency relation` / `Diagnostic / application`）**そのもの**を使い、短く保つ。
  atomic claim text や step reason のような長い説明は label に詰め込まず、node の `description`
  フィールドに入れて UI 詳細ペインで表示する（`Stage: 長い説明文` のような label は作らない）。
  **equation ID fallback は使わない**ので `Define eq_2_7` / `Derive result eq_...` のような label は
  main に出ない。validator は main node の equation-id label (`main_graph_node_equation_id_label`) と
  generic operation (`main_graph_generic_operation`) を hard error として検出する。
- **review_status は source_backing_status から導出する (#306)**: `schema.review_status_for_backing()`
  が `source_backed → source_backed` / `partially_source_backed → teacher_review_required` /
  `inferred・review_required → review_required` にマップする。全 node を一律
  `teacher_review_required` にしない。
- **atomic claim を優先する (#306)**: node の主たる backing は atomic claim（短く、evidence_text が
  非空、paper-level でない）を優先する。atomic claim が無ければ `review_reasons=["missing_atomic_claim"]`
  を付け、equation ID だけの label は `partially_source_backed` に留める。空の evidence_text を
  強い source backing として扱わない。evidence link により `source_backed` になった node でも
  atomic claim が無ければ `missing_atomic_claim` を warning として残す（`review_status` は
  `source_backed` のまま）。
- **UI (`admin.js`)** は `source_backing_status` で表示を区別する
  （source_backed=通常 / partially=細線 / review_required=点線枠 / inferred・fallback=薄色+⚠）。
  グラフ層トグル（主グラフ / 式の詳細 / すべて）で `graph_layer` を切り替え、既定は main を優先表示する。

#### カートリッジシステム

ドメイン固有の語彙・ルール・検証定義を持つJSONファイル群。`backend/cartridges/<cartridge_id>/` に配置する。

**分野は入口で教員が選ぶ（2026-09-10 是正 F9 = 提案 C1・C2）**: `EPISTEME_DEFAULT_CARTRIDGE_ID` の出荷既定は
**空**（素粒子物理は検証用の明示スイッチ）。upload / URL 取得 / reanalyze は optional `cartridge_id`（実在キーのみ・
不明は 422。reanalyze は None=前回 run 継承 / `""`=「指定しない」の明示）を `document_analysis_runs.cartridge_id` に通し、
orchestrator は「引数 > env > None」で解決する。**None のときは cartridge を読まない分野中立経路が走る**（A層 agent は
None で縮退）。`load_cartridge(None)` の particle_physics フォールバック自体は残っているので、新規コードは
「cartridge_id が空なら呼ばない」規律（descent / learning / concept_normalizer / orchestrator と同じ）を守る。
`concept_normalizer.normalize_concepts` は `name` を上書きせず `canonical` / `canonical_name` を併記し、
教員確定の別名（`atlas_anchor_aliases`）を `normalization_source="teacher_alias"` の第2供給源として受ける。
UI は教材管理のアップロード直下「分野: 指定しない [変更]」（`admin.js loadDomainOptions()` が選択肢合成の唯一の正本）。

```
backend/cartridges/particle_physics/
  ontology.json         → concept types / aliases / notation_patterns / normalization_hints
  validation_rules.json → block typing / claim field / component field の妥当性チェック
  component_types.json  → 許可されるcomponent type語彙
  relation_types.json   → dependency / connector 語彙
  support_statuses.json → サポートステータス定義
  maturity_levels.json  → 成熟度レベル定義
```

`CartridgeContext` の正本は `src/episteme_graph/agents/cartridge_context.py`、`CartridgeLoader` の正本は
`src/episteme_graph/agents/cartridge_loader.py`（2026-07 整理で12コピーを統合）。各agentの
`cartridge_loader.py` / `schema.py` は正本からの再エクスポートで、prompt builder / validator に渡す
（component_assembly / component_graph はフィールド構成が異なる固有 `CartridgeContext` を維持）:
```python
@dataclass
class CartridgeContext:
    cartridge_id: str
    ontology: dict
    validation_rules: dict
    aliases: dict | None = None
    notation_patterns: dict | None = None
    normalization_rules: dict | None = None
    extraction_hints: dict | None = None
```

### RAG チャットフロー

1. ユーザー質問 → PostgreSQL pgvector 検索（`services.search_chunks_with_metadata`、tier(L1信頼性) 付与）
2. 検索結果の `material_id` から `content_grounding`（course_material / other_material / model_generated）を判定
3. チャット履歴 + コンテキストで LLM プロンプト構築
4. レスポンスから誤解検出（「訂正」「誤り」「間違い」パターン）
5. ドリルダウンリンク提示（`[〇〇について詳しく聞く]`）

### 認可モデル (RBAC)

- **STUDENT**: 学習UIアクセス、チャット
- **RESEARCHER**: 研究の面（論文の取り込み・グラフレビュー・手法のカード・攻略の型・共通ライブラリの読み取りと候補）。
  コース・学習者の集約・学生のアカウントには届かない（下記「研究者ロール」）
- **TEACHER**: 教材アップロード、学生アカウント作成
- **SYSTEM_ADMIN**: 全権限（教師・研究者アカウント作成とロールの変更を含む）

### 研究者ロール（Researcher Role — ロールを「できること」の束として 1 か所に宣言する, migration 111, 2026-12-04）

「教員以上」の 1 つの判定に束ねられていた 研究する・教える・学習者の集約を読む・学生のアカウントを扱う をほどき、研究だけをする人に
渡せるロールを足した層。正本は `docs/features/researcher_role_design.md`（RC1〜RC9・§18 実装記録と設計から変えた点）。

- **ロール → 権能の対応の正本は `backend/core/role_policy.py` だけ**（RC2）。権能は 8 語 = `research.read` / `research.work` /
  `research.confirm` / `shared.freeze` / `teach` / `learner.insight` / `accounts.students` / `operate`。研究者は最初の 3 つ、教員は
  `operate` 以外すべて、管理者は全部。未知のロール・未知の権能は False。**ロール名を比べる条件式・ロールの順位の表・JS のロール表を
  新しく書かない**（Copilot の `_ROLE_RANK` は廃止済み。画面は `GET /api/me/capabilities` の応答を描くだけ）。
- **ルート → 権能の宣言は `backend/core/route_capabilities.py`**（キーは `"<routes 配下のモジュール>.<関数名>"`）。`Depends(_require_teacher)` は
  そのままで、`_require_teacher` がこの表を引いて判定する。**宣言の無いルートは `teach`**（RC3 = 新しいルートは書かない限り研究者に開かない）。
  新しいルートは `require_capability("…")` を直接使ってもよい。研究者に開くのは、論文（document）単位の権限判定を通る面と、教員全体に
  開いている共通の読み物だけ。**コースを選んで開く面・共通の構造の確定と凍結・学習者に届く素材（二層説明・図解・議論のきっかけ）の確定は
  開かない。**
- **学習者の集約は研究者に出さない（RC4）**: 集約のルートは `learner.insight` で宣言し、制度指標カタログの k-匿名・学習者特定の計器の
  ルートが研究の権能で開いていないことをガードレールが機械的に固定する。**開いたルートの応答の中に学習者の集約を混ぜない** —
  権能を引数で受けて区画ごと作らない（ゼミ前ブリーフ `include_learner_signals`・台帳の「素朴な問い」の印）。
- **開いたルートの中で閉じる所**: 論文の「公開」は `teach`（RC-O2・`update_material_visibility`）/ W層の注釈の確定のうち C層の説明・標準化に
  なる種別と共通部品スコープは `teach` / 研究者が作る共通ライブラリのエントリは常に候補 / 取り込みは日次の上限
  （`RESEARCHER_UPLOAD_MAX_PER_DAY`・`consume_researcher_upload_quota`）。
- **アカウント**: `POST /api/admin/users/researcher` と `POST /api/admin/users/{id}/role`（管理者だけ・学習者 ⇄ 研究者 ⇄ 教員）。変更は
  `AUDIT_ENTITY_USER_ACCOUNT` に `role_change` で記帳し、`token_generation` を進める（RC8）。教える権能を失う変更は所有するコースがあれば 409。
  研究者は教員の一覧に出ず、教員は研究者を停止できない（`_ELEVATED_DB_ROLES`）。所有物の移管先は教員・管理者のまま。
- **画面**: `core/ui_capabilities.py`（タブ・操作要素 `data-ui-anchor` → 権能）→ 応答の `admin_tabs` / `denied_anchors` →
  `frontend/public/js/admin-capabilities.js` がタブを隠し、押せない操作を**消さずに無効 + 理由の 1 行**にする（区画に付いたアンカーは中の操作を
  まとめて無効・自分のアンカーを持たない操作は `data-cap-anchor`）。**新しい管理画面のタブは `TAB_CAPABILITIES` に宣言する**（無いとテストが落ちる）。
- **まわり**: Copilot は操作ごとの必要な権能（`capabilities.needed_capability`）で絞り、研究者には説明と道案内だけ（代行は開かない）。
  「次にやること」はルールごとの権能（`rule_required_capability`・`course.*` は `teach`）。使い方は、研究者が読める `teacher/` のファイルを
  `core/help_kb/manual.py::RESEARCHER_TEACHER_FILES` に宣言する（**フォルダは増やさない**・宣言の無いファイルは研究者に返らない）。
- オーナー判断 RC-O1（研究者の確定を教員の確定と同じに数えるか・推奨「数える」）/ RC-O2（研究者が論文を公開にできるか・推奨「できない」）/
  RC-O3（組織の外の研究者に渡してよいか・推奨「渡してよい」）は推奨どおりに実装した状態で裁定待ち。
- ガードレール: `test_role_policy.py` / `test_researcher_role_{guardrails,api}.py`。

### アカウントライフサイクル管理（migration 068/069, 2026-08-23）

アカウントの一覧・停止/再開・パスワードリセット・削除（移管→墓標化→選択的purge）・
最終ログイン・認証/LLM 利用実績照会の層。正本は
`docs/features/account_lifecycle_management_design.md`（AL1〜AL10・§15 実装記録）。

- **AL1 users 行を物理 DELETE しない**（削除 = `status` 遷移 + 匿名化墓標 +
  `core/account_lifecycle.py` の `PURGE_TABLES` / `RETAIN_TABLES` による明示 purge。
  users への FK は NO ACTION 17列 + 破壊的 CASCADE 連鎖があるため、行を消す設計に戻さない）。
- **失効はトークン世代**: JWT の `gen` クレームを `_get_current_user` が
  `core/account_status.py`（30秒 TTL キャッシュ・DB 例外のみ fail-open・行不在は 401）で
  照合。停止・リセット API は `account_status.invalidate()` を必ず呼ぶ。
- **ログインの判定順序は資格情報→status**（先に status を見ると停止中アカウントの列挙
  リークになる。`password_hash IS NULL` は `_verify_password` を呼ばず 401）。
- **`auth_events`**（migration 068、FK なし・append-only・削除 API なし）: 語彙の正本は
  `core/auth_events.py`（login_success / login_failed / login_rejected_suspended /
  token_rejected_suspended / token_rejected_stale / password_reset）。IP は X-Real-IP →
  XFF 末尾。`last_seen_at` は5分スロットルの列更新のみ（イベント化しない）。
- **権限**: 一覧は TEACHER 以上（TEACHER は learner 固定に fail-closed）、学生の停止/再開は
  TEACHER 以上、教員への操作・パスワードリセット（対象問わず）・個票 activity・削除予約・
  移管は SYSTEM_ADMIN のみ。自分自身と bootstrap `Administrator`（固定名一致）は
  停止・削除不可（422）。停止は認証拒否のみで所有権・共有・受講は不変（AL2）。
- **削除**: suspended 前提で予約（既定14日 `DEFAULT_GRACE_DAYS`）→ V層スイーパに
  `_due_users` として相乗り（`shared_version_state.object_type` に 'user' は足さない）→
  所有物（documents / courses / groups）残存なら purge 中止 + 通知（24時間デデュープ）。
  移管 API は `uploaded_by` / `learning_courses.user_id`+`owner_id` / `groups.created_by` を
  付け替え、移管先を group_members の admin として保証。
- **利用実績**: `GET /api/admin/users/{id}/activity`（SYSTEM_ADMIN）+ U層 `collect_metrics`
  の `user_id` 集計軸/フィルタ（migration 069 のインデックス。表示名解決は route 層・
  未帰属/不明ユーザーを正直表示、reported/estimated 非合算 = U1/AL6）。
- **監査**: `AUDIT_ENTITY_USER_ACCOUNT`。平文パスワード・ハッシュを監査/ログ/イベントに
  入れない（`sanitize_payload` + ガードレール）。
- **ガードレール**: `test_account_lifecycle_{auth,api,guardrails,purge,ui_static}.py`
  （AL1 の ORM 削除語彙込み検査・purge 網羅性 = `REFERENCES users(id)` 全表が
  PURGE ∪ RETAIN に現れる・判定順序・fail-closed・数値開示）。
  UI アンカーの件数の正本は `backend/tests/test_admin_help_ui_anchors.py`（表の正本は
  `core/help_kb/admin_ui_anchors.py`）。

### URL指定による教材取得（migration 070, 2026-08-25）

教員が教材管理タブの「URLから取得」から論文 URL（PDF / TeX `.tar.gz`）を指定すると、
サーバが取得して**既存のアップロードパイプラインへそのまま流す**層。正本は
`docs/features/url_material_upload_design.md`（UF1〜UF6）。

- **取得先は許可リストのみ**（migration 070 `url_fetch_domains`）。参照は TEACHER 以上、
  変更は SYSTEM_ADMIN（「AIモデル」タブ末尾の区画）。**初期状態は空 = 機能無効**で、
  照合はサーバ側で強制する（UI の無効化は補助）。
- **migration でシードしない**。毎起動・番号順の全再実行方式のため、初期ドメインを
  INSERT すると管理者が削除した行が再起動で復活し、削除が効かなくなる。
- **SSRF ガードの正本は `backend/core/url_fetch.py`**（FastAPI 非 import）: ドット境界の
  ドメイン照合・`getaddrinfo` の全アドレス検査（private/loopback/link-local/reserved 拒否）・
  リダイレクト手動追跡（最大5ホップ・**各ホップで再検証**）・実バイトのマジックによる
  形式判定（拡張子と `Content-Type` を信用しない）・100MB / 60秒の上限。
  `fetch_source_from_url` は `allowed_domains` 必須引数で、空は専用エラー（迂回口を作らない）。
- 取得後は `_accept_material_source` へ合流し、フロントも `handleUploadAccepted` で
  既存アップロードと同一経路（新しい教材種別・新しいポーリングを作らない）。
- 監査は `AUDIT_ENTITY_URL_FETCH_DOMAIN`。エラーは日本語事実文で、解決した IP 等の内部情報を
  `detail` に載せない。UI アンカーは `materials.url-upload{,-modal,-submit}` +
  `llm-models.url-fetch-domain{s,-add,-remove}` の6件（件数の正はテスト）。
- ガードレールは `test_url_fetch_{core,api,guardrails,ui_static}.py`。
- **arXiv は TeX が既定・PDF は同期フォールバック（2026-09-30、`paper_radar_design.md` §15.9）**:
  `pd_schema.DEFAULT_SOURCE_FORMAT = "tex"`。取得方針の正本は `api/source_resolution.py`
  （`/src/` → マジックが PDF なら 1 回で終わり / gzip は `tex_archive.load_tex_archive` で**受理前に**
  読めるか確かめ、読めない・404 のときだけ `/pdf/` = **1 件あたり最大 2 回**・**429
  （`url_fetch.RateLimitedError`）では 2 回目を取らない**）。`/ingest`・キュー worker・汎用
  「URLから取得」の arXiv URL（abs / pdf / src を書き換え）が通る。`documents.source_url` は実際に
  バイト列を返した URL、応答に `effective_format` / `fell_back`。解析 run の生成言語
  `options.language`（`ja` / `en`、再解析は継承）は discuss_opening・contextual_explanation の
  指示だけを変え LLM 呼び出しを増やさない（`discuss_opening_authoring_design.md` §14）。
  2026-10-01 に paper_skeleton / thesis_reconstruction / narrative_annotator / component_assembly の
  生成文にも拡張（正本 `agents/generation_language.py`・orchestrator は `_run_language(ctx)`。未指定なら
  prompt は 1 バイトも不変。決定論の後段が英語キーワードで読む component の label / summary と
  equation_semantics は対象外 — `generation_language_design.md`）。

### 論文ディスカバリー層（arXiv 分野購読, migration 071/072, 2026-08-27）

分野（atlas ドメイン / cartridge_id 名前空間）ごとの購読条件（arXiv カテゴリ + キーフレーズ）で
arXiv API を検索し、教員が選んだ候補だけを既存の URL 取得（migration 070）→ 解析パイプラインへ
流す層。正本は `docs/features/paper_discovery_design.md`（PD1〜PD8・§10 実装記録。§7 の
コーパス回遊は v2 提案 — 着手時は専用設計書）。

- **PD1 発見は自動・取り込みは教員の明示承認のみ**（全自動クロール・worker/cron からの
  ingest 経路なし。ガードレールが構造的に固定）。**PD2 取得は `url_fetch` 経由のみ**
  （UF1〜UF6 継承。`arxiv.org` が許可リストに無ければ候補は見えても取り込めない —
  UI 無効化は補助・強制はサーバ側）。
- **DB（migration 071・シードしない）**: `paper_discovery_subscriptions`（domain_key PK・
  分野単位の教員共同財・last-write-wins）+ `paper_discovery_dismissals`（見送り。行削除せず
  `revoked` 遷移で復帰）+ `documents.source_url`（URL 経由取り込みの出所。**取り込み済み
  判定の正本** — 手動アップロード分は判定不能と正直に表示）。候補は保存せず毎回 API から
  読み時導出（PD5）。
- **core（`backend/core/paper_discovery/`、FastAPI・LLM 非 import）**: `schema.py`
  （`normalize_arxiv_id` = version 抜き正規化・URL 両形式吸収）/ `arxiv_client.py`
  （宛先 `export.arxiv.org` 固定・**3秒スロットル**・Atom パース。PD7）/ `vocab.py`
  （キーフレーズ供給: 骨格概念 + カートリッジ aliases + 承認済み theory_components。
  出所5語彙 `skeleton|cartridge|component|alias|manual` — PD3。`alias` は VA層の教員確定別名）/
  `store.py`（`DELETE FROM` なし）/
  `search.py`（条件ゼロなら arXiv を呼ばない・`closed_world_note` 必須 — PD6。数値スコア
  なし — PD4）。発見層は LLM 0回・embedding 0回。
- **API（`routes/paper_discovery.py`、main.py 直接登録、`/api/admin/discovery/...`、全て
  `_require_teacher`）**: subscriptions GET/PUT・keyphrase-candidates・search・
  ingest（**上限5件/回**・部分失敗は `failed[]`・202）・dismiss/restore。ingest は
  `_accept_material_source(source_url=...)` へ合流（レスポンス形は既存 upload と同一）。
  監査は `AUDIT_ENTITY_PAPER_DISCOVERY`。
- **UI**: 教材管理タブ「arXivから探す」→ 3区画モーダル（`admin-paper-discovery.js`、ES5・
  `window.PaperDiscovery`・DI 注入）。検索条件と閉世界注記を常時表示、供給チップは外しても
  打ち消し表示で保持、既存購読への新規供給候補は enabled=false で追加（AI が教員の操作なしに
  条件を広げない）。ポーリング・バッジ・G層ルールなし（PD8）。アンカーは
  `materials.arxiv-discovery{,-modal,-search,-ingest,-subscribe}` の5件 + Copilot capability
  `materials.arxiv_discovery`（guidance_only）。
- **Phase 2（同日実装）**: バッチ取り込みキュー `paper_discovery_ingest_items`（migration 072・
  status = queued/fetching/accepted/failed・FK なし）。**キュー store は core
  （`ingest_queue.py`、threading 非使用のまま）・worker ループは api 層
  （`backend/api/ingest_worker.py`、lifespan 起動・`PAPER_DISCOVERY_WORKER_ENABLED` 既定 on /
  `PAPER_DISCOVERY_WORKER_INTERVAL_SECONDS` 既定 30）**。worker は arxiv_client 非 import
  （発見しない = PD1）・claim は `FOR UPDATE SKIP LOCKED`・アイテム間3秒・許可リストは取得の
  たびに再読込。API は ingest-batch（上限50・202・queued/skipped/notice）/ ingest-queue /
  retry（failed のみ）/ ingest-estimate（`core/llm_usage/metrics.py::
  recent_document_run_estimate` — 実績中央値±25%・reported/estimated 非合算 = U1・レンジのみ =
  U5・実績ゼロは available:false）。フロントは選択5件以下 = 同期 / 6件以上 = キュー登録
  （候補行を ingested に偽装しない）・キュー欄は手動[更新]のみ。アンカー +2（`materials.
  arxiv-discovery-queue{,-refresh}`）。
- **Phase 3（同日実装・migration なし）**: ①関連度ランキング — `POST /search` の
  `order: "relevance"`（既定 date は完全後方互換）。`core/paper_discovery/ranking.py` が
  分野コーパス（`corpus.py` = 分野→document 解決の正本）のチャンク重心と候補アブストの
  cosine で並べ替え。**発見層で唯一 `core.llm` に触れるファイル**（`generate_embeddings`
  1バッチ・feature `discovery:ranking`・scene は None = M5 embedding 扱い・
  `DISCOVERY_RANKING_MAX_CALLS_PER_DAY` 既定100）。生スコア非漏洩、段階ラベルの正本は
  `label_vocab.DISCOVERY_RELEVANCE_SCALE`（関連: 高/中/低）。不能時は新着順のまま
  `ranking.available:false` + 事実文（fail-soft）。②引用グラフ拡張口 —
  `POST /citation-search`（`citation_client.py` = `api.semanticscholar.org` 固定・独立3秒
  スロットル・`externalIds.ArXiv` 持ちのみ・LLM 0回）。シード = 取り込み済み arXiv 論文
  最大5件・`derived_from` で出所明示・候補提示のみ（取り込みは既存経路 = PD1）。
  オプトインは env `DISCOVERY_CITATION_SOURCE_ENABLED`（既定 off・ゲートは core 側）。
  アンカー +2（`materials.arxiv-discovery-{order,citation-search}`、正確な総数は
  `test_admin_help_ui_anchors.py` が正）。
- **論文レーダー（教材起点の類似論文探索, 2026-08-28・migration なし）**: 正本は
  `docs/features/paper_radar_design.md`（PR1〜PR8・§10 実装記録。PD1〜PD8 を全継承）。
  教材行の 📡 アイコンボタン「近い論文を探す」（2026-09-06 に `⋯` メニューから昇格）→ 距離3択（near=カテゴリ+キーフレーズ /
  mid・far=カテゴリのみ）で arXiv 検索し、seed 教材のチャンク重心（`ranking.
  document_centroid`・不能時は seed 要旨を同一バッチ埋め込み）との cosine を3帯の
  段階ラベル（`label_vocab.RADAR_DISTANCE_SCALE`「近い/中間/遠い」・未測定はラベルなし =
  慎重側フォールバック不使用）に変換。API 3本 `/api/admin/discovery/radar/{seed,search,
  compare}`（全て可視性ゲート・監査記帳なし・購読 `last_checked_at` 非更新・dismissal
  非関与）。compare = 1 LLM コール（feature `discovery:compare`・scene
  `discovery_compare`・`DISCOVERY_COMPARE_MAX_CALLS_PER_DAY` 既定20・ユーザー別日次
  キー）で候補要旨をサーバが `id_list` 取り直し → evidence_quote verbatim 検査 →
  仮説文体 + サーバ固定 caveat・**非保存**。`compare.py` は ranking.py と並ぶ発見層
  LLM 接触 allowlist の2本目。UI は `admin-paper-radar.js`（ES5・`window.PaperRadar`）、
  アンカー +6（`materials.row-radar` / `materials.radar-{modal,distance,search,compare,
  ingest}`）+ capability `materials.paper_radar`（guidance_only）。取り込みは既存
  `/ingest`・`/ingest-batch` 再利用。**出所の後付け登録（同日追補・§11・migration
  なし）**: 手動アップロード教材（`documents.source_url` 空）でも `resolve_seed` が
  ファイル名から arXiv ID を決定論推定（`schema.arxiv_id_from_filename`・相異なる ID
  複数なら推定しない・推定ゼロなら arXiv を呼ばない = PD6）し、
  `categories_source="arxiv_inferred"` + `seed.provenance` で「推定」と正直に出す
  （書き込みなし = PR1）。タイトル正規化（NFKC→casefold→英数字以外除去・長さ≥10）の
  **完全一致時のみ**フロントが `POST /radar/provenance` を1回自動記帳
  （サーバが再照合。`method=auto_title_match`）、不一致は並置 + 「この論文として登録
  する」の教員確定（`teacher_confirmed`）、arXiv 未到達は登録不可 422。記帳先は既存
  `documents.source_url` のみ（404=不可視/不在・403=view のみ・409=既存出所は上書き
  しない。監査 `AUDIT_ENTITY_PAPER_DISCOVERY` / `new_status="provenance_registered"`）。
  API +1本（レーダーは4本）・アンカー +1（`materials.radar-provenance`）。
  **重なり・差分提示（2026-08-29 追補・§12・migration / env / アンカー / LLM コール
  いずれも増やさない）**: ①着地予測 — VA層 §8 の `landing`（node_label / region_label /
  nearness_label / skeleton_version）を radar にも配線。`band_candidates` の候補ベクトル
  流用で**追加 embedding ゼロ**、`radar.py` の import 境界は不変で route が
  `_anchor_context` を `run_radar_search(anchor_context_resolver=)` に注入し、
  `_merge_distance_labels` が landing も移す。top-level に
  `relation_context: {available, skeleton_version}`。②非LLM チップ — 重なり
  （`overlap_components`・seed の承認済み `theory_components` ラベルと候補の casefold
  部分一致・最大6）/ 新しい面（`new_facets`・最上位帯アンカーのうち seed の
  `landscape_placements`（status NOT IN superseded/rejected）に無い node・最大2）。
  **未測定はキー自体を付けない**（PR2）。③compare の2区画化 — 既存1コールの
  structured output に `overlaps: [{component_label, statement, evidence_quote}]` を追加
  （プロンプトは seed 部品ラベルの閉世界リスト提示、validator は evidence_quote verbatim
  で項目 drop + component_label のリスト実在検査でリスト外は空文字化して statement は
  保持）。`common_ground` は後方互換で維持・非保存・日次20・caveat 不変。UI は凡例1行 +
  着地1行 + 〈推定〉タグ付きチップ（重なり最大3表示 + ほか）+ 2区画比較。
  **縮退の事実文（2026-09-13 追補・§13）**: seed のメタデータを引けなかった理由は
  3つ（混雑 = HTTP 429 / その他の到達失敗 / 200 だが該当なし）に分け、`radar.py` の
  `NOTE_ARXIV_*` 3定数と `arxiv_client.ArxivRateLimitedError`（`ArxivApiError` の
  部分型・リトライしない）で区別する。**フロントは `seed.note` を必ず描く**
  （`#pr-seed-note`。ここを落とすと条件ゼロの 0 件が「近い論文が無い」と読める）。
  seed の再取得は `GET /radar/seed` だけで、検索ボタンの再押下では走らない。
  ガードレールは `test_paper_radar_{core,api,guardrails,ui_static}.py`。
  **arXiv 呼び出しの上限（2026-09-14 追補・§14・migration 085）**: オーナー指示「教員の
  一連の操作で arXiv API は一回、せいぜい二回」。①arXiv メタデータ（タイトル・要旨・
  カテゴリ）を `paper_discovery_arxiv_metadata_cache`（`core/paper_discovery/metadata_cache.py`、
  upsert のみ・`DELETE FROM` なし・TTL `DISCOVERY_ARXIV_METADATA_TTL_DAYS` 既定30）に**外部事実の
  写し**として残す（`reference_cache` と同じ CC3 型の PD5 明示例外。候補・帯・教員の判断は
  保存しない・失敗は書かない）。`resolve_seed` / `run_compare` は read-through、
  `run_radar_search` / 購読 `search` は結果を remember。route 層が
  `_persist_arxiv_metadata_cache` で写しだけ commit（fail-soft）。予算: モーダルを開く ≤1
  （写しがあれば 0）/ 検索 1 / 比較 0〜1 / 出所登録 ≤1（`resolve_seed(fetch_arxiv=True)` 2回
  → 1回）。seed DTO に事実ラベル `metadata_source`（`arxiv` / `cache`）。②`arxiv_client` は
  HTTP 429 を受けたら `ARXIV_RATE_LIMIT_COOLDOWN_SECONDS`（既定600・0で無効）の間 **HTTP を
  出さずに** `ArxivRateLimitedError` を投げる（リトライではなく抑制 — PD7 と衝突しない。
  429 中に人が操作するたびにブロック窓が延びる循環を断つ）。`cooldown_active()` は読み取り
  専用で、残り秒数は API / UI に出さない。**調査・デバッグでも arXiv API を叩く回数は最小に**
  （到達性の切り分けは1回。開発機とコンテナは同じ公衆 IP）。ガードレールに
  `test_paper_discovery_metadata_cache.py` と `test_paper_discovery_core.py::TestRateLimitCooldown`。
  **ブロックの目印（2026-09-15 追補・§14.7/§14.8・migration なし）**: 429 の事実を文章にだけ
  残さず構造化する。seed DTO に `arxiv_blocked`（常在・`arxiv_client.cooldown_active()`）+
  `arxiv_blocked_note`（ブロック中のみ・正本 `radar.NOTE_ARXIV_BLOCKED`）+ `metadata_failure`
  （`rate_limited` / `unavailable` / `not_found`・失敗時のみ）。**ブロック中と分かっている検索・
  比較・購読検索は arXiv を呼ばず 200 で `arxiv_blocked: true` + 空候補 + 事実文を返す**
  （CostGate 非消費・`last_checked_at` 非更新。live の 429 は §13 どおり 502 のまま）。文言は
  「混雑」ではなく「arXiv からアクセスを制限されています」と事実を言い、条件を変えても解けるまで
  検索できないことを明示する（残り秒数など数値は出さない — `cooldown_remaining_seconds` を
  route / radar から参照しないことをガードレールで固定）。UI は両モーダルに専用バナー
  （`#pr-arxiv-blocked` / discovery 側同型・見出しは静的・本文はサーバ文言の素通し・
  `arxiv_blocked: false` 明示以外で消さない）を出し、ブロック中は「候補が見つかりません」を
  出さない。事実表示なので `data-ui-anchor` は付けない。JS 変更時は `admin.html` の `?v=` を
  **必ず上げる**（896468f の教訓）。
- **コーパスを補う論文（近さではなく「何が足されるか」で選ぶ第3の探し方, migration 077,
  2026-09-09）**: 正本は `docs/features/corpus_complement_design.md`（CC1〜CC8・§11 実装記録。
  PD1〜PD8 を全継承）。**3レンズはすべて既存構造からの決定論導出**で、A 地図の薄い領域
  （`landscape_placements` の live 配置 distinct document 数 ≤
  `DISCOVERY_COMPLEMENT_THIN_MAX_DOCUMENTS` の concept × VA層アンカーベクトル。region は
  対象外）/ B 検証記録の無い前提（`epistemic_ledger` の `verification_status='untested'` かつ
  スコープ空。本文は**人間が確定した** assumption / 承認済み claim のみ）/ C 基盤論文
  （Semantic Scholar の参照リストで2本以上のシードが共通に引用 ∧ 未取り込み ∧ arXiv ID あり）。
  **CC1 学習者信号を混ぜない**（`frontier_interest` / stumble / tension を選定入力にしない —
  CR10・IG2 を構造的に守る）/ **CC2 LLM 0回**（embedding は `ranking.py` の既存1バッチに
  相乗り。発見層の `core.llm` 接触 allowlist を増やさない）/ **CC3 候補は読み時導出・保存は
  外部事実のキャッシュだけ**（migration 077 は参照リストという外部 API のメタデータの写しで、
  教員の判断でも候補のスナップショットでもない = PD5 の設計明示例外）/ CC4 数値非表示
  （cosine・引用元の本数・配置件数・被引用数を出さず、根拠は名前の列挙）/ CC5 レンズB は
  SL1 の固定文のみ・レンズA は骨格版を明示（VA8）/ CC6 仮説文体・〈推定〉を剥がさない /
  CC7 取り込みは既存 `/ingest` `/ingest-batch` の弁のみ（worker・cron から本層を呼ばない・
  バッジ / G層ルール / ポーリングなし）/ CC8 TEACHER 以上・レンズ単位の fail-soft
  （成立しないレンズだけ事実文で縮退し検索は必ず成立）。**core**（FastAPI / LLM 非 import）=
  `backend/core/paper_discovery/complement.py`（薄い concept 集合・前提文の解決・純関数の
  fills / skies 判定・補完あり先頭の安定ソート）+ `foundation.py`（シード集約・キャッシュ
  read-through・部分失敗の続行）+ `reference_cache.py`（upsert のみ・`DELETE FROM` なし。
  `store.py` には触れない）+ `citation_client.references_for_arxiv`（宛先固定・3秒スロットル
  共有）。**API 2本**（`routes/paper_discovery.py`・`_require_teacher`・監査記帳なし）=
  `POST /api/admin/discovery/complement/{search,foundation}`。**env** =
  `DISCOVERY_COMPLEMENT_THIN_MAX_DOCUMENTS`(1) / `DISCOVERY_FOUNDATION_MIN_CITING_SEEDS`(2) /
  `DISCOVERY_FOUNDATION_FETCH_PER_CALL`(5) / `DISCOVERY_REFERENCE_CACHE_TTL_DAYS`(30)。
  レンズC は既存 `DISCOVERY_CITATION_SOURCE_ENABLED`（既定 off）、レンズ A/B は既存
  `DISCOVERY_RANKING_MAX_CALLS_PER_DAY` を1消費（**新カウンタなし**）。UI は既存モーダル
  （`admin-paper-discovery.js`）にボタン2つ + 注釈行を足すだけで、新モーダル・新タブを
  作らない。アンカーは `materials.arxiv-discovery-{complement,foundation}` の2件（件数の
  正本は `test_admin_help_ui_anchors.py`）。ガードレールは
  `test_corpus_complement_{core,foundation,api,guardrails,ui_static}.py`。
  **非スコープ（v1）**: LLM による「読むと何が足されるか」の一段落説明 / 外部の被引用数の
  利用・表示 / 学習者向け表示（CR7）/ レンズC の被引用（citations）方向への拡張 /
  参照キャッシュの起動時バックフィル・定期更新 / レンズ結果の購読条件への自動還流（PD3）。
- **ガードレール**: `test_paper_discovery_{core,api,guardrails,ui_static,worker,ranking,citation}.py`。
- **非スコープ（v1）**: 引用グラフ候補の関連度ランキング / OpenAlex 等の第3供給源。
  学習者向け表示・コーパス回遊は §7 → 専用設計書で**実装済み**（下記コーパス回遊層）。

### 論文のライセンス（arXiv の利用条件を論文と一緒に持つ, migration 113, 2026-12-13）

arXiv から論文を取得するたびにライセンスを確かめ、論文の行に残す層。正本は `docs/features/paper_license_design.md`（LC-1〜LC-7）。

- **取得口は arXiv の OAI-PMH**（`oaipmh.arxiv.org/oai`・`metadataPrefix=arXiv`）。検索 API（Atom）はライセンスを返さない。
  クライアントは `core/paper_discovery/license_client.py`（宛先固定・1 回の確認 = HTTP 1 回・リトライなし・3 秒間隔・429 の窓。
  検索 API のクライアントとは別のホストなので状態も別）。
- **保存は URL だけ**（`documents.license_url` / `license_checked_at` / `license_arxiv_id`）。種別のキー 12 語・表示名・再配布の 4 段は
  `core/paper_discovery/license.py` が URL から読み時に導き、表示名と条文の要約は `label_vocab.PAPER_LICENSE_*`。**JS に語彙の表を持たない。**
  `license_checked_at` が NULL = 未確認、時刻あり・URL 空 = arXiv の記録に記載なし。**失敗は書かない**（未確認のまま残す）。
- **確認は解決器の 1 箇所**（`api/source_resolution.py::fetch_arxiv_source` が本体の取得に成功したあと `lookup_license` を 1 回）。
  3 つの取り込み口（URL から取得・発見層の取り込み・キューの worker）は `_accept_material_source(license_fact=resolved.license)` で渡す。
  **取得を止めない** — 確かめられなければ未確認で受理する。arXiv の論文 1 本の取り込みで外へ出るのは最大 3 回（本体 2 + ライセンス 1）。
- **未確認・知らないライセンス・記載なしを「再配布できる」側に倒さない。** 条文の要約は法的な助言ではない。
- 読み手は 2 つ: 教材行（`MaterialOut.license` → `admin.js::materialLicenseChipHtml`・事実の表示なのでアンカーなし）と
  束の来歴（export の `provenance.source_licenses`・未確認も載せる）。
- 後付け: `POST /api/admin/discovery/licenses/backfill`（自分の論文・管理者は全員分。1 回の要求の問い合わせは
  `ARXIV_LICENSE_BACKFILL_PER_CALL` 本まで・同じ論文の確かめ済みは問い合わせずに写す・429 で止める）。
- テストの既定では問い合わせを切ってある（`conftest.py` の `arxiv_license_check_enabled=False`）。
- **論文由来の文（主張・式・引用・要旨）や画面の写しをリポジトリ・fixture・公開物に入れる前に、その論文のライセンスを確かめる。**
  再配布を許さないライセンスの論文は合成データに置き換える。fixture のフォルダには出典の `ATTRIBUTION.md` を置く。
- ガードレール: `test_paper_license.py`。非スコープ: ライセンスによる取り込み・公開・持ち出しの制止（v1 は事実を出すだけ）/ 後付けの画面のボタン /
  学習者向けの表示 / arXiv 以外の出所。

### コーパス回遊層（コース無し論文議論・コーパス地図・地図の端, migration 073, 2026-08-27）

育てたコーパスを学習者がコースの外から歩ける層。正本は
`docs/features/corpus_roaming_design.md`（CR1〜CR10・§12 実装記録。ディスカバリー §7 と
discuss Phase 3 予約を引き受けた専用設計書）。

- **不変条項の要点**: CR1 document 可視性が唯一のゲート（fail-closed・SQL 内 `ANY(:doc_ids)`
  強制）/ CR2 コース学習の非改変 / CR3 数値非表示 / CR4 閉世界の正直さ / CR5 好奇心の文法
  （バッジ・督促・自動表示なし）/ CR6 監視しない（明示タップのみ・k=3）/ **CR7 学習者起点で
  外部 API を呼ばない** / CR8 行削除なし / CR9 同期パス非LLM / CR10 取り込みの弁は教員のまま。
- **Phase A コーパス地図**: `core/corpus_view.py`（FastAPI/LLM 非 import・読み時導出）+
  `routes/corpus.py`（`/api/learning/corpus/{domains,landscape,documents}`）。**骨格は返さず**
  配置・縁・外のみ（骨格は既存 `GET /api/atlas?cartridge=` — 二重管理回避）。documents の
  母集合は「配置あり ∪ gap 信号あり」（分野帰属の捏造防止）。UI は `corpus-sea.js`
  （ES6・`window.CorpusSea`・サイドバー常設「🌊 論文の海」・簡易 SVG 地図・atlas-overlay
  非流用）。アンカーは学習側 `sidebar.corpus-sea`。**地図の密度表現（2026-08-28）**: 論文
  マーカーの羅列をやめ、領域の塗り（4段ビン・fog は従来の霧のまま）とアンカーごとの段階
  サイズの円1つ（固定3段・クリックで論文リスト絞り込み）+ 凡例「閲覧できる論文の厚み」で
  厚みを示す（クライアント側の決定論導出・API/DB 変更なし）。**CR3 のオーナー裁定**:
  段階ビン（離散の濃淡・サイズ）は可、連続比例と件数・閾値の表示は禁止。
- **Phase B コース無し議論（discuss document 直付け）**: センチネル
  `course_id = "_doc:{document_id}"` の正本は `core/discuss/context.py`（組み立ては AST
  ガードレールで1ファイルに固定・migration 0）。`learning_chat` は本体を
  `_learning_chat_core` に分離（route は1行委譲・コース経路は不変・分岐4点のみ）。
  API 4本 `/api/learning/documents/{ref}/discuss/{opening,chat,history,messages}` — ゲートは
  `resolve_document_access.can_view` のみ・不可視と不在は同一 404。opening の
  `fragile_points` は空・`action`/`atlas_context`/`cycle_mode` はサーバ側 null 化（縮退の
  明示）。観測は `document_discuss_{opened,turn}`（サーバ側記録）。コストは既存
  `LEARNING_CHAT_MAX_CALLS_PER_DAY` 相乗り。
- **Phase C 地図の端**: 縁 = `landscape_gap_signals` の学習者向け事実文（現行凍結版に実在
  する region のみ・可視論文タイトルのみ・教員判断は非開示）。外 = migration 073
  `paper_discovery_subscriptions.last_search_found_new BOOLEAN`（教員の `POST /search` 実行時
  のみ更新・候補スナップショットなし = PD5 両立の集約1ビット。DEFAULT なし = NULL は
  「まだ検索していない」）。
- **Phase D 関心信号**: kind `frontier_interest`（trace_registry 宣言済み: 問いの軌跡×・
  教員=専用 k-匿名集約のみ・わたしの地図×・わたしの記録○）。痕跡 course_id はセンチネル
  `services.CORPUS_TRACE_COURSE_ID="_corpus"`。学習者は「この先を知りたい」明示タップ +
  withdraw（`status='dismissed'` 遷移）。教員向け `GET /api/admin/discovery/
  frontier-interest`（k=3・レンジのみ・dismissed 非計上）をディスカバリーモーダルに表示
  （行ゼロ・取得失敗は区画ごと非表示 = 「関心なし」と言わない）。アンカー
  `materials.arxiv-discovery-interest`。
- **ガードレール**: `test_corpus_roaming_{core,api,guardrails,ui_static}.py` +
  `test_document_discuss_{api,guardrails}.py`。
- **非スコープ（v1）**: document 直付けの出典タブ・数式レンダリング・着地画面・
  tension/anchor digest・fragile_points / EmergentRegion 系 / G層ルール /
  関心信号による自動化（CR10 で恒久禁止）。

### 資料の開示範囲 (Visibility)
教材 (Document) や コース (LearningCourse) は、以下のいずれかの開示範囲を持つ。
- **Public**: システム全体（全ユーザー）に公開
- **Group**: 指定されたグループ（Group）の参加メンバーのみアクセス可能
- **Private**: 作成者（自分）のみアクセス可能
※ グループへの参加は、管理者による直接招待、または招待コードにより行われる。

### パイプライン成果のグループ共有（migration 035 → 044 でテーブル統合）

コースを作らずに **PDF 解析パイプラインの成果**（`theory_components` / `theory_claims` /
`theory_component_graphs` / `document_analysis_runs`）を指定グループへ共有する層。成果は
すべて `document_id` 由来なので、**権限はドキュメント単位に集約**し、成果はそれを継承する
（成果テーブルに列を足さない）。当初は `course_group_permissions`（migration 010）の完全な
移植として `document_group_permissions`（migration 035）が独立テーブルで実装されたが、
アーキテクチャ整理 Tier 3-14（migration 044）で `course_group_permissions` と統合され、
`object_group_permissions`（`object_type ∈ {course, document}` のポリモーフィック1枚）に
一本化された。以下の記述はテーブル名以外は現行のまま有効。

- **`object_group_permissions`**（migration 044、`object_type='document'` 行が本層に対応）:
  `PRIMARY KEY(object_type, object_id, group_id)`、`object_id` は `document_id` の正規化済み
  テキスト表現。`permission ∈ {viewer, editor}`。viewer=解析成果の閲覧・引用、editor=再解析・
  説明追加等の編集。`object_id` には FK を張らない（ポリモーフィックのため）ので、document
  削除経路（`_purge_document` / `delete_material` 等）が明示 `DELETE` で孤児行を防ぐ
  （`groups(id)` への `group_id` のみ `ON DELETE CASCADE`）。旧 `document_group_permissions`
  （035）は 044 適用時にデータ移行のうえ `DROP TABLE` 済み（`backend/db/035_*.sql` はコメントのみの
  スタブに書き換え済み）。
- **アクセス判定（`services.py`）**: `user_can_view_document` / `user_can_edit_document` /
  `user_owns_document`（共有変更は所有者のみ）。`_resolve_document(ref)` は `documents.id`(UUID) と
  `source_path`(material_id) の両方を解決する。view = 所有者 / public / group単一共有 /
  object_group_permissions(document, viewer|editor)。既存のコース経由（course 側の
  object_group_permissions 行）は `theory_components._ensure_document_viewable/editable` が
  フォールバックで併用する。
- **成果読み取りゲート**: `/api/admin/documents/{document_id}/...`（structure / component-graph /
  sections/{id}/components / chunks/{id}/claims）は `_ensure_document_viewable/editable` を通すため、
  ドキュメント共有だけで全成果が閲覧可能になる（コース不要）。
- **API**（`backend/api/routes/admin.py`、実パス `/api/admin/...`）:
  `GET /documents/{id}/groups`（閲覧可能な者は参照、変更は所有者のみ）、
  `POST /documents/{id}/groups`（共有付与/更新）、`DELETE /documents/{id}/groups/{group_id}`（解除）。
  `list_materials` / `get_material` は object_group_permissions 経由の共有も一覧・取得対象に含める。
  API パス・レスポンス形式は 044 統合後も不変。
- **監査**: 付与・解除を `theory_review_events`（`entity_type='document_share'`）に記録。
- **UI**（`admin.js`）: 教材管理タブの各行「共有」ボタン → `openDocumentShareModal`（コース共有
  モーダルと同型。グループ選択＋viewer/editor）。
- 想定利用は**教員間コラボ**（査読・再利用）。学習者への読み取り開示は現状スコープ外（将来別途）。

### 承認・共有レイヤー（C層, migration 021）

A層（`src/episteme_graph/agents/` の生成パイプライン、export_validation_gate 等）には手を入れず、
その上に「教員による査読承認」と「教員間の共有」を積む層。C層は A層が出力した
`theory_components` / `theory_claims` を**読む側**として実装し、承認・共有情報を新規テーブルに積む
（B層＝学習者体験レイヤーと同じ立場）。**A層のコードは変更しない。**

- **`component_explanations`**: 1コンポーネントに複数の説明バージョンを並存させる。
  `kind='standard'` は A層/AI 由来の標準説明（`theory_components.summary` から**遅延生成**。
  A層は explanation 行を作らないため、承認対象を成立させるために C層が
  `_ensure_standard_explanation()` で補う）、`kind='personal'` は教員の独自解釈。
- **`component_endorsements`**: 個々の教員の承認を1行ずつ記録。**承認は説明バージョン（explanation）単位**
  （どの説明を承認したかを区別できる）。`UNIQUE(explanation_id, endorser_id)` で二重カウントを防ぎ、
  取り消しは行削除ではなく `revoked=TRUE`（履歴を残す）。`level`（provisional/endorsed/strong）と
  `expertise_tag` を集計ビュー `component_explanation_endorsement_summary` で合成する。
- **`component_citations`**: 他教員が承認済み説明を再利用・引用したことを帰属付きで記録。

**設計原則**:
1. **承認の重みは学習者への評価点にしない** — 表示は段階ラベル（例「専門家3名が承認」）で、数値スコアを学習者に出さない。
2. **claim 紐づけの最終確定は必ず教員** — 質問→候補生成（`core/component_candidates.py`）は AI が候補提示に限定し、
   `backing_claims` は `confirmed=False` の候補扱い。教員が確定するまで確定しない。
3. **状態変更は監査** — 承認・引用・共有切替・説明の review_status 遷移は `theory_review_events` に記録
   （`entity_type` を `'endorsement'` / `'explanation'` / `'citation'` に拡張）。既存の `_record_review_event` を再利用。

**API**（`backend/api/routes/theory_components.py`、実パスは `/api/admin/...`）:
`POST /theory-components/candidates/from-query`（候補生成）、
`GET|POST /theory-components/{id}/explanations`、`PATCH /explanations/{id}`（編集・shared切替・review_status）、
`POST|DELETE /explanations/{id}/endorse`、`GET /explanations/{id}/endorsements`、
`POST /explanations/{id}/cite`、`GET /courses/{course_id}/sharing-dashboard`。
学習者向けは `GET /api/learning/courses/{course_id}/components/{component_id}/explanations`（承認済みのみ）。

### TensionMiningAgent（B層, migration 022）

学習者との対話ログから「未理解（gap）」ではなく「理解した上での引っかかり（tension）」の
**候補**を抽出し、学習者本人の確定を経て `interest_traces` に記録する（新テーブルなし・
`kind='tension'` と status 語彙の拡張のみ）。実装は `backend/core/tension/`
（prefilter / agent / input_builder / prompt / llm_client / schema / validator / repair / worker / examples）。

**設計原則（不変条項）**: P1 違和感を生成するのは人間（LLM 出力は常に `status='candidate'`、
本人 confirm なしに確定しない）/ P2 断定しない（`paraphrase` は推量形を validator でハード強制）/
P3 監視にしない（本人のみ可視、教員へは k-匿名化集約のみ、評価利用禁止）/
P4 情報を落とさない（dismiss は `status='dismissed'` で保持、分類不能は `unclassified`）/
P5 evidence-based（逐語 `evidence_quote`・`reason`・`confidence` 必須）/
P6 チャット応答を遅延させない（同期パスは非 LLM prefilter のみ、LLM は非同期バッチ）/
P7 演技化させない（バッジ・ランキング化しない）。

**ステージ構成**: Stage 0 `prefilter.judge_tension_hint()`（同期・非LLM、`payload.tension_hint` 付与）
→ Stage 1 `TensionMiningAgent.run()`（非同期バッチ・LLM 1コール/窓、validator/repair 付き、
2回修復失敗は `unclassified`/`confidence=0.0`/`payload.repair_failed=true` で1行保持）
→ Stage 2 学習者ダイジェスト & 確定 API（confirm → `open`/`articulated`、dismiss → `dismissed`、
`theory_review_events` に `entity_type='tension'` で監査記録）
→ Stage 3 `aggregate_interest_dashboard` の tension 集計
（対象は本人が引き受けた status のみ、n<3 セル非表示の k-匿名化）。

**Worker**（`backend/core/tension/worker.py`）: `threading.Thread` 方式。トリガーは
未解析 `tension_hint` 累積5件 or セッション終了（20分無活動）。冪等性は raw 痕跡の
`analyzed_at` で管理。コスト上限は `TENSION_MAX_CALLS_PER_SESSION`（既定3）/
`TENSION_MAX_CALLS_PER_DAY`（既定10）、モデルは fast tier 既定（`TENSION_LLM_MODEL` で上書き）。

**API**（`backend/api/routes/learning.py`）:
`GET /api/learning/courses/{course_id}/tension/digest`（本人の candidate・confidence≥0.55・最大3件、
confidence 数値は返さない）、`POST /api/learning/tension/{trace_id}/confirm`（body: `learner_text?`）、
`POST /api/learning/tension/{trace_id}/dismiss`、`POST /api/learning/tension/{trace_id}/connect`。
すべて本人のみ（教員・管理者は個別行にアクセス不可）。

### 構造帰属型の問い記録（Structure-Anchored Questions, B層, migration 025）

学習チャットの問いを質問文の保存だけでなく **「提示された情報構造のどこに（anchor）、
どう引っかかったか（doubt_type）」** として記録する。新テーブルなし・
`interest_traces.payload.structure_anchor` の拡張のみ（質問原文 `text` は残す, P4）。
実装は `backend/core/structure_anchor/`
（agent / input_builder / prompt / llm_client / schema / validator / repair / worker / examples、
tension と同型の独立モジュール。コスト上限も tension とは独立）。

**payload 形式**（`payload.structure_anchor`）:
`anchor_type`（`claim | equation | derivation_step | concept | stage | chunk | segment`）/
`anchor_id` / `anchor_label` / `doubt_type`（`definition | justification_gap | premise |
prior_conflict | scope | connection | unclassified`）/
`attribution_source`（`learner_selected | llm_candidate | confirmed`）/
`evidence_quote` / `reason` / `confidence` / `status`（`active | dismissed`）。
帰属語彙は domain-independent（theory stage は `schema.THEORY_STAGES` を使う）。
構造を持たない教材では `claim → concept → chunk → segment` の順で粗い粒度へ縮退させる。

**帰属の3経路**:
- **A 明示アンカー（同期・非LLM）**: 教材区画のテキスト選択→「ここについて質問」
  （`LearningChatRequest.selection_text` / `selection_segment_id`）、または
  数式・claim 要素タップ（既存 `chunk_id`/`element_id`/`element_type`/`element_label`）。
  `attribution_source='learner_selected'` で即確定（doubt_type は `unclassified` のまま可）。
- **B 非同期LLM帰属**: worker が未帰属の `kind='question'` 痕跡をバッチ処理し
  `attribution_source='llm_candidate'` の候補を書く。**行の `status` は変更しない**
  （tension と違い問い自体は確定済み。候補なのは帰属だけなので、確定状態は
  `attribution_source` のみで管理する）。本人の confirm/訂正で `confirmed` になる（P1）。
- **C 回答末尾の確認プロンプト**: `tension_hint` が立ったとき等にゲートして
  doubt_type の1タップ選択肢を回答に添付（`anchor_confirm`）。毎回は出さない（P7）。

**Worker**（`backend/core/structure_anchor/worker.py`）: `threading.Thread` 方式・
冪等性は `payload.anchor_analyzed_at`。コスト上限 `ANCHOR_MAX_CALLS_PER_SESSION`（既定3）/
`ANCHOR_MAX_CALLS_PER_DAY`（既定10）、モデルは fast tier 既定（`ANCHOR_LLM_MODEL` で上書き）。

**API**（`backend/api/routes/learning.py`）:
`GET /api/learning/courses/{course_id}/anchors/digest`（本人の `llm_candidate`・最大3件、
confidence 数値は返さない）、`POST /api/learning/anchors/{trace_id}/confirm`
（body: `doubt_type?` / `anchor_type?` / `anchor_id?` — 訂正可）、
`POST /api/learning/anchors/{trace_id}/dismiss`（`structure_anchor.status='dismissed'` で保持, P4）。
確定・却下は `theory_review_events` に `entity_type='structure_anchor'` で監査記録。
教員向けは `GET /api/admin/courses/{course_id}/anchor-insights`
（stage / doubt_type 単位の k-匿名化集約、k=3・n<3 セル非表示。対象は
`learner_selected` / `confirmed` のみ。評価利用禁止, P3）。

**設計原則**: tension の不変条項（P1/P4/P5/P6/P7）を継承。同期パスは非LLM（A）のみ、
LLM（B）は非同期バッチ。LLM 候補は本人確定まで確定扱いしない。

### 分野の地図（Field Atlas, Stage 2, issue A〜F 実装済み）

学習中の箇所が分野全体のどこに該当するかを示す全画面オーバーレイ + 常設ミニマップ。
仕様の正本は **原本消失のため 2026-08-14 の再構成版 `docs/features/field_atlas_overlay_spec.md`**
とする（3層モデル: S=骨格カートリッジ同梱 / C=`atlas_overlay_cache` /
P=個人層 `interest_traces`）。設計原則: 宣言しない・煽らない・
出所の正直さ・**踏破率を数値にしない**・リアルタイム LLM 生成をしない。

- **バックエンド**: `core/atlas*.py`（骨格・状態導出・配置・報告）、
  `routes/atlas.py`（骨格生成/レビュー/凍結・修正報告・**導線計測**）、
  `routes/atlas_view.py`（`GET /api/atlas` 閲覧 API。状態判定はサーバ側のみ）
- **フロント**: `atlas-overlay.js`（オーバーレイ B/C）/ `atlas-panel.js`（詳細パネル）/
  `atlas-report.js`（修正報告 D）/ `atlas-data.js`（fixture ⇄ API 切替。404=骨格なし→null）/
  `atlas-minimap.js`（F-1）/ `atlas-cues.js`（F-2）
- **骨格は DB 管理（migration 027, `atlas_skeletons`）**: draft/凍結版は
  `core/atlas_store.py` 経由で DB が正本（同梱 `atlas/skeleton.yaml` は起動時に一度だけ
  取込むシード兼フォールバック）。draft の同時編集は**楽観ロック**（`revision` 照合、
  衝突は 409）。凍結版は (domain_key, version) で履歴保持。**カートリッジファイルの無い
  新分野**も generate API の `body.domain`（name/description 等）で骨格を生成でき、
  ファイルデプロイ不要（例: `modified_gravity`）。骨格の読みは必ず
  `atlas_store.load_learner_skeleton()` を使う（`cartridge.learner_atlas_skeleton` 直読み禁止）。
- **コース⇄地図バインディング（S2）**: `POST /api/admin/courses/{id}/atlas-binding/propose`
  が全ドメイン骨格への topic 対応カバレッジを**決定論的に**提案し（LLM 不使用）、教員承認で
  `PUT .../atlas-binding` が `learning_courses.data.cartridge_id` + `topics[].atlas_node_id`
  を保存（監査: `theory_review_events` `entity_type='atlas_binding'`）。コースビルダーの
  登録直後と管理画面「学習マップ編集」から操作。明示 cartridge_id は下記ゲートを免除。
- **コース⇄カートリッジの妥当性ゲート（gap3 hardening）**: カートリッジが**導出**
  （`course_data.cartridge_id` 明示なし）で決まった場合、コースのどのトピックも骨格概念に
  対応しなければ `GET /api/atlas` は 404（骨格なし扱い→地図領域ごと非表示）。解析パイプ
  ラインは既定カートリッジで走るため、`document_analysis_runs` 由来の導出だけでは別分野
  コースに無関係な地図が出る（`atlas_state.course_has_skeleton_anchor`）。
- **バインディングの該当なしUX + ドメインライフサイクル（migration 057）**: 正本は
  `docs/features/atlas_binding_lifecycle_design.md`（一致ゼロは正常な状態＝発見、AB1）。
  ①propose は retired ドメインを除外し `domains_checked` / `retired_skipped` /
  `atlas_binding_pending` / `current_retired` を返す。0一致時のフロント既定は
  「バインドしない」（proposals[0] への fallback は廃止）で、出口3つ（手動対応 /
  後回し=G層 To-Do / コース起点の新分野作成）。topic 対応 0 件のまま cartridge_id を
  保存する時と、候補に無い現行バインド（retired）を空選択で解除する時は、フロントで
  事実文 confirm（明示バインドのゲート免除自体は維持。retired な現行バインドは
  保存しない限り維持される — 設計書 §2.5）。②新分野作成は
  `PUT .../atlas-binding/pending`（`course_data.atlas_binding_pending`。読みは
  `course_data.course_atlas_binding_pending`）→ 既存 generate（body.domain）の順。
  バインド保存（解除含む）で pending は自動クリア。③ドメインは
  `atlas_domain_meta.lifecycle`（active/retired）で `POST .../atlas/retire|restore`。
  retired は propose 候補から除外・generate/draft保存/freeze は 409（読み取り専用、
  L層 retired と同型）・**学習者表示は不変**（バインド済みコースの地図は出続ける）。
  ドメイン削除 API なし。draft の破棄 `DELETE .../atlas/skeleton/draft` のみ retired 中も
  許可（後始末。draft は作業コピーで AB3 の対象外）。retire/restore と書き込み系は
  domain 単位 advisory lock（`atlas_store.lock_domain_for_write`）で直列化し、
  generate/freeze は書き込みトランザクション内で lifecycle を再確認する（check-then-write
  競合の防止）。④凍結前に `GET .../atlas/freeze-impact`（draft と現行凍結版の突合 +
  バインド中コースの topic 影響、`core/atlas_lifecycle.compute_freeze_impact`）を
  フロントが事実文 confirm で提示し、freeze レスポンスにも `impact` 同梱。⑤freeze /
  retire は cross_layer_notify（kind=`atlas_skeleton_frozen` / `atlas_domain_retired`、
  source='status'）で「バインド中コース所有者 + 骨格編集履歴のある教員」（actor 除外）へ
  best-effort 通知（宛先 SQL は `notification_recipients.py`、方針の合成は
  `core/atlas_lifecycle.notify_atlas_event`）。学習者・draft レビューには通知しない。
  ⑥G層に `course.atlas_binding_ready`（pending の骨格が凍結された）/
  `course.atlas_binding_stale`（バインド済み node_id が現行凍結版に無い）を追加
  （いずれも recommended・capability `course.atlas_binding` 再利用）。
  `course.no_atlas_binding` は pending 中のコースには出さない。
- **フロントの fail-closed**: `atlas-data.js` は API 失敗時にフィクスチャへ退避しない
  （`null`＝非表示）。フィクスチャは `ATLAS_DATA_SOURCE=fixture` の明示時のみ。
  `/api/atlas` は `frontend/nginx.conf` の明示 proxy が必須（欠落すると SPA フォール
  バックが index.html を 200 で返し、JSON パース失敗経由で事故る）。

**F: 常設ミニマップと見晴らしの導線（issue F, migration 026）**
- ミニマップ（左パネル下・切手大）は「いまここ + 状態ドット + 霧ハッチ」**のみ**。
  数値・ラベル・凡例を描かない。L1 をそのまま縮小（縮約アルゴリズムの決定）。
  更新はトピック遷移とオーバーレイ閉時のみ（ポーリング禁止）。骨格なしカートリッジ
  （`/api/atlas` 404）ではミニマップ・導線とも領域ごと非表示。
- 導線4箇所: ①トピック完了直後 ②章末（章の最後のトピックのみ）③寄り道復帰
  （戻った位置を `atlas-pulse` でハイライト）④初回ログインの一度きり自動表示。
  ①〜③はカード提示に留め**自動で開かない**。抑制ルール: 直近10分以内にオーバーレイを
  開いていたら①②のカードを出さない（③は対象外）。カードは常に最新1枚。
- 初回自動表示フラグは `atlas_cue_events` の `(user_id, 'first_login', 'opened')` 行の
  存在で永続化（再ログイン・別端末でも一度きり）。オプトアウトは設定項目ではなく
  オーバーレイ内注記（§16-6 の決定）。フラグ確認不能時は自動表示しない（fail-closed）。
- 内部計測（`POST /api/learning/atlas/cues/events`: shown/opened/dwell/learn_reached、
  `GET /api/learning/atlas/cues/state`）は Stage 2 ゲート判断の材料。
  **数値をユーザーに見せる API・UI は作らない**。

### 知識ランドスケープ（Knowledge Landscape 配置層, migration 065, 2026-08-04）

論文（document）を分野の地図（atlas 骨格）のアンカーへ**複数観点（perspective）で配置**する層。
正本は `docs/features/knowledge_landscape_design.md`（不変条項 LS1〜LS10。地図は正解でなく投影 /
AI配置は inferred 止まり・確定は教員 / evidence 必須・verbatim 検査 / **数値非表示（教員含む。
weight・confidence は DB のみ、表示は段階ラベル）** / 配置不能は失敗でなく信号）。骨格＝座標系は
atlas 側の既存フロー（draft→freeze・binding・retire）を**非改変**で使い、本層は配置だけを持つ。

- **DB**: `landscape_placements`（065。`documents(id)` FK CASCADE — 削除2経路とも documents 行
  削除で自動掃除。一意制約は `status <> 'superseded'` の部分インデックス）。語彙・ラベルの正本は
  `core/landscape/schema.py`（perspective 6語彙 = subject/question/method/theory/observation/
  application、status = inferred/confirmed/rejected/review_required/superseded）。
- **再解析セマンティクス（LS3）**: inferred のみ superseded → 新候補挿入。confirmed / rejected は
  AI が上書き・再提案で復活させられない。**空 candidates は SQL 非発行**（0件配置の解析が生きた
  inferred を消さない）。store に DELETE 文なし（P4）。
- **生成**: パイプラインステージ `landscape_placement`（`LLM_STAGE_NAMES`、discuss_opening の直後）。
  agent は `src/episteme_graph/agents/landscape_placement/`（discuss_opening 同型。node 実在・
  evidence_quote verbatim・perspective 語彙を hard error 検査、**無理に配置せず**
  `unplaced_domains` に理由付き申告）。実体は `core/landscape/builder.py::
  build_and_store_placements` — **pipeline と教員の手動再提案が同一経路・同一 CostGate**。
  モデル解決も builder 側（`pipeline:landscape_placement`、M層 run override 有効）。
  skip 語彙: `no_frozen_skeleton` / `no_source_material` / `daily_call_limit_reached` /
  `placement_limit_is_zero`（いずれも `llm_calls:0` か `skipped_by_limit` を伴う）。
- **基準骨格のバンドルドメイン経路（新設）**: `backend/atlas_domains/<domain_key>/skeleton.yaml`
  （+ `domain.json`）— カートリッジ一式なしの骨格専用ドメインを起動時に冪等シード
  （`atlas_store` が cartridges と併せて走査。frozen + reviewed のみ受理・meta は既存行を
  上書きしない）。**宇宙物理 `astrophysics`（10領域・49概念・19エッジ）を同梱**。
  `atlas.py MAX_REGIONS` は 7→12（フロント `atlas-overlay.js LIMITS.l1Regions` も 12 に同期）。
  backend/Dockerfile が `atlas_domains/` を COPY。
- **API**（`routes/landscape.py`、main.py 直接登録）: admin =
  `GET /api/admin/landscape/documents/{ref}/placements`（unplaced_domains・骨格版・last_run_at
  同梱）/ `PATCH .../placements/{id}`（確認/却下/再検討。監査
  `AUDIT_ENTITY_LANDSCAPE_PLACEMENT`）/ `POST .../placements/propose`（手動再提案。429=日次上限・
  422=素材/骨格なし、detail は数値なしの事実文）/ `GET /api/admin/landscape/overview?domain_key=`。
  学習者 = `GET /api/learning/courses/{id}/landscape`（受講ゲート + コース sources のみ。
  表示 status は confirmed/inferred/review_required、**weight・confidence・claim_id 非漏洩**、
  出所ラベル「AIによる推定（未確認）」「教員確認済み」必須）。DELETE ルートなし。
- **UI**: 学習者 = atlas オーバーレイ「論文の位置」レイヤー（`landscape-layer.js`、
  personal-map と同じ3フック型・fail-closed・`getData(courseId)` を app.js と共有）+
  出典タブ「分野の中の位置づけ」セクション + コーパス事実行（LS8）。教員 = 教材管理⋯メニュー
  「位置づけ（分野マップ）…」→ レビューモーダル（ドメイン別グループ・status チップ・
  [確認][却下][再検討]・[AIで再提案]・unplaced 事実文）。アンカー3点セット登録済み
  （`materials.row-landscape` / `landscape-modal` / `landscape-propose`。件数の正本は
  `test_admin_help_ui_anchors.py`）。
- **env**: `LANDSCAPE_PLACEMENT_LLM_MODEL`（fast 既定）/ `LANDSCAPE_MAX_CALLS_PER_DAY`(20) /
  `LANDSCAPE_MAX_PLACEMENTS_PER_DOCUMENT`(8)。
- **ガードレール**: `test_landscape_guardrails.py`（core 非FastAPI・DELETE 不在・migration⇄schema
  語彙一致・数値非漏洩・骨格 valid）+ `test_landscape_{store,stage,api,ui_static,admin_ui_static}.py`
  + `src/tests/agents/landscape_placement/`。
- **非スコープ（Phase 2〜4 は設計書 §12）**: 橋渡し概念の一級ノード化 / EmergentRegion・
  コーパス別地図・MapSnapshot / 問い・方法・系譜ビュー / G層 `material.landscape_unreviewed` /
  W層 positioning レンズへの合流 / 学習者の配置異議。

### カテゴリギャップ候補（分野マップを論文から育てる, migration 066, 2026-08-11）

論文カテゴリ判定（landscape_placement）の「置けなかった」を構造化信号として永続化し、
反復（2論文以上）した主題だけを教員レビュー候補に浮上させ、教員の明示操作でのみ骨格
（分野の地図）へ additive に反映する層。正本は
`docs/features/category_gap_candidates_design.md`（多観点パネルの裁定込み。§3 合意12項・
§4 裁定5件が確定仕様）。**個人地図・集合候補・共有骨格の層分離**が主題 — 論文由来の
反復信号だけを集約し、共有骨格への流路に人間の弁を置く。

- **生成（§5.1）**: `landscape_placement` の**同一 LLM コール**に出力 `category_gaps` を追加
  （新ステージ・新コールなし。1件 = `layer`(region|concept) / `domain_key` /
  `parent_region_id`（concept で必須）/ `proposed_label` / `reason` / `evidence_quote` /
  `confidence`（DB のみ））。プロンプトは骨格を region→concepts ネスト+
  `concept_slots_remaining` の閉世界で提示し「既存概念の言い換えを新概念にしない」
  （捏造ガード）・「placements 最優先・gap は最後・任意・上限3件」を明示。検証は
  `_collect_unplaced` 同型の **warning-only soft collector**（hard error にすると配置が
  全滅する）。evidence_quote は verbatim 検査、不一致はその gap のみ drop。
- **DB（migration 066・2層分離, §4.3 裁定）**: `landscape_gap_signals`（論文単位の信号。
  documents FK CASCADE・再解析は LS3 同型 supersede・空入力 SQL 非発行）+
  `atlas_gap_decisions`（cluster 単位の教員判断のみ。`cluster_key UNIQUE` =
  `gap|{domain_key}|{parent_region_id}|{normalize_label(label)}` — **版非依存**（§4.2 裁定:
  却下ゾンビ防止。skeleton_version は signal 側の刻印列）。status =
  candidate/accepted/dismissed/merged — 'candidate' は restore を行削除なしで実現する追加語彙。
  `draft_node_id` / `applied_version` で採用と反映を分離）。**レビューキュー（候補）は毎回
  読み時導出**: active 信号を cluster 化 → distinct document ≥ 2
  （`MIN_DOCUMENTS_FOR_CANDIDATE`）→ 現行凍結版で解消済みを除外 → dismissed 抑止。
  完了フラグ・掃除バッチを持たない（G1/PN-2）。
- **実装**: `backend/core/atlas_gaps/`（schema=語彙・normalize_label・cluster_key の正本 /
  store=DELETE FROM なし / patching=決定論 JSON Patch 生成・**op は add のみ**。FastAPI 非
  import）。保存は `core/landscape/builder.py` の `_persist` と同一トランザクション
  （agent 出力は `getattr(result, "category_gaps", [])` の防御アクセス）。
  env `LANDSCAPE_GAP_MAX_PER_DOCUMENT`(3)。監査は `AUDIT_ENTITY_CATEGORY_GAP`
  （action: detect/accept/dismiss/restore/merge/incorporate）。
- **骨格への反映（§5.5）**: 新設 `POST /api/admin/cartridges/{id}/atlas/skeleton/draft/from-frozen`
  （現行凍結版→次版 draft の決定論複製。既存 draft あり / retired は 409）→ 決定論 patch
  プレビュー → 教員の既存 `PUT draft`（revision 楽観ロック）→ mark-incorporated 刻印。
  **AI/サーバが draft を書く経路は作らない**（KN-3/AB4。gap 系コードから `atlas_skeletons`
  への INSERT/UPDATE 不在をガードレールで証明 — LS7）。freeze は「採用済み未反映候補」を
  修正報告ゲートと同列で中止し、凍結成功時に `applied_version` を刻印。満杯領域
  （概念 6/6）への取り込みは非活性 + 事実文。
- **レビュー UI**: 分野の地図タブの `atlas-reports-section` 内 第2グループ
  「論文の解析から見つかった候補」（専用タブを新設しない）。支持論文は**タイトル列挙**
  （件数バッジなし — LS5。教員にも数値を見せない）。却下は理由必須・
  「見送り済み」フィルタから restore 可。教材管理 landscape モーダルの unplaced 行には
  案内一行のみ（1論文の画面に「地図を直す」ボタンを置かない — §4.1 裁定）。
- **学習者側（§5.6）**: 共有候補・教員判断・集約は学習者に一切出さない（gap 語彙の再帰
  キー走査ガードレール）。①v1-a: 出典タブの**配置ゼロ事実文**「この論文は、現在の分野の
  地図（版 {version}）のどの領域にも配置されていません。」（配置済み論文が1件もない場合は
  節ごと非表示のまま）②v1-b: **個人地図の暫定ノード**（本人のコース sources の未配置主題を
  personal map に読み時導出で表示。共有骨格・共有候補へ書かない・数値なし・出所ラベル付き）。
  版更新の告知・NEW バッジ・貢献演出は作らない（新ノードは霧として静かに現れる）。
- **ガードレール**: `test_atlas_gaps_guardrails.py`（§5.7 の10項: core 非 FastAPI・DELETE 不在・
  migration⇄schema 語彙一致・DTO 非漏洩・soft collector・骨格書込不在証明・監査語彙・
  dismiss 理由必須・捏造ガード文言・禁止語彙）+
  `test_atlas_gaps_{schema,store,patching,api,admin_ui_static}.py` +
  `test_personal_graph_provisional.py` + `src/tests/agents/landscape_placement/test_category_gaps.py`。
  管理UI アンカー（`atlas.gap-*`。件数の正本は `test_admin_help_ui_anchors.py`）+ teacher
  マニュアル節はA5実装時に3点セット済み。
- **非スコープ（v1, §7）**: 削除/改名/統合の候補化（additive-only）/ 学習者信号の入力混合
  （KN-4）/ 件数バッジ・カバー率・横断ダッシュボード / 過去論文の自動再配置 / 浮遊アンカー・
  EmergentRegion（Phase 2/3）/ G層 To-Do（運用実測後に判断 — §4.6 裁定）。

### 分野マップのベクトル係留層（VA層, migration 074, 2026-08-29）

骨格ノード（region / concept）に**プロトタイプベクトル**（label + 教員確定別名 +
confirmed 配置の evidence 引用の合成テキストを chunks と同一 embedding で埋め込み）を
与え、①配置プレフィルタ ②別名レジストリ（語彙標準化） ③着地予測を実現する層。
正本は `docs/features/atlas_vector_anchoring_design.md`（VA1〜VA9・§12 実装記録）。

- **不変条項の要点**: VA1 ベクトルは候補生成器・確定は常に人間 / VA2 cosine 生値
  非表示（段階ラベルの正本は `label_vocab` の2表: gap 注記=ラベル×ラベルは
  `ANCHOR_NEARNESS_SCALE` 0.55/0.40、着地予測・新しい面=論文テキスト×アンカーは
  `ANCHOR_LANDING_SCALE` 0.36/0.30 — 言語間レジームの実測校正 2026-08-29、
  設計書 §9。ラベルは共通「かなり近い/近い可能性/遠い」）/ VA3 埋め込みは凍結時・教員起点・パイプライン
  のみ（学習者起点ゼロ = CR7）/ VA4 fail-soft 全縮退（freeze を止めない・不在時は
  従来動作）/ VA5 モデルは chunks と同一（feature `embedding:atlas_anchors`・scene
  なし = M5）/ VA6 別名は status 遷移のみ（(domain, version) 単位の全置換再構築だけ
  設計明示例外）/ VA7 プレフィルタの間引きは `stage_outputs.vector_prefilter` に記録 /
  VA8 骨格版を明示した閉世界言明のみ / VA9 `atlas_skeletons` への書き込み経路なし
  （KN-3/AB4 継承・ガードレールで固定）。
- **DB（migration 074・シードなし）**: `atlas_anchor_embeddings`（`UNIQUE(domain_key,
  skeleton_version, node_id)`・vector(3072)・FK/index なし・`source_hash` で不変
  ノードの再埋め込みスキップ）+ `atlas_anchor_aliases`（版非依存・
  `UNIQUE(domain_key, node_id, normalized_alias)`・normalize は atlas_gaps の
  `normalize_label` 正本を流用・status = confirmed/dismissed・削除 API なし）。
- **core（`backend/core/atlas_vectors/`、FastAPI 非 import）**: schema（合成テキスト
  `build_anchor_source_text` / 語彙）/ store（全置換保存・AnchorVector・alias CRUD =
  状態遷移のみ）/ builder（`build_anchor_embeddings` = 1バッチ embed + CostGate 日次
  ゲート `ATLAS_VECTOR_MAX_CALLS_PER_DAY` 既定50、`anchors_with_labels`）/ query
  （純計算: cosine・`prefilter_domains`・`landing_for_vector`）/ annotate（gap
  クラスタ label の近傍注記・in-process キャッシュ・fail-soft）。
- **構築トリガー**: freeze 後の best-effort daemon thread（`routes/atlas.py`）+ 手動
  `POST /api/admin/cartridges/{id}/atlas/vectors/refresh`（TEACHER・retired 409）。
  起動時の自動バックフィルはしない。status は `GET .../atlas/vectors/status`。
- **別名レジストリ（語彙標準化の回路）**: gap レビューキューに読み時 `near_anchor`
  注記（最上位帯のみ・保存しない）→ 教員の「別名として登録」（`POST .../atlas/
  aliases`、現行凍結版に node 実在必須 422）→ ①プロトタイプへ還流（単ノード
  best-effort 再埋め込み）②keyphrase 供給へ還流（`vocab.py` の alias サプライヤ。
  KEYPHRASE_SOURCES は5語彙に拡張済み）。登録時は既存 gap 却下 API を理由自動填入で
  併用（2段動作・フロント）。監査は `AUDIT_ENTITY_ATLAS_VECTOR`
  （vectors_refresh / alias_register / alias_dismiss）。
- **配置プレフィルタ**: `landscape/builder.py` が論文重心（`ranking.document_centroid`
  再利用・追加 embedding ゼロ）× アンカー cosine で concept を上位
  `LANDSCAPE_VECTOR_PREFILTER_TOPK`（既定32・0=off）に絞って LLM へ閉世界提示
  （region は常に全提示・ベクトルなし concept は保持・プロンプトに絞り込み注記）。
- **着地予測**: discovery 検索の `order:"relevance"` 経路のみ、既存バッチの候補
  ベクトルを流用（追加呼び出しゼロ）して候補に `landing`（node_label / region_label /
  nearness_label / skeleton_version）を付与。下位帯・アンカー不在はキー自体なし。
  **論文レーダーにも配線済み（2026-08-29。seed のドメイン帰属は
  `corpus.document_domain_keys` で解決・追加 embedding ゼロ。仕様の正本は
  `paper_radar_design.md` §12）**。`query.new_facet_labels`（最上位帯アンカーのうち
  seed の confirmed 系配置に無い node）も radar 向けに追加。date 順は v1 非対象。
- **UI**: 分野の地図タブ「ベクトル索引」+「登録済みの別名」区画、gap カードの注記 +
  登録ボタン、discovery 候補行の着地1行。アンカー +3
  （`atlas.vector-refresh` / `atlas.aliases` / `atlas.gap-alias-register`）。
- **ガードレール**: `test_atlas_vectors_{core,api,guardrails,ui_static}.py`。
- **非スコープ（v1）**: date 順検索への着地予測（radar は 2026-08-29 に実装済み）/
  alias candidate 行の自動生成 / 配置共起のグラフ埋め込み（node2vec）/
  学習者向け表示 / skip-gram 自前学習。

### 分野マップの関係表示（辺候補レビューと推定の糸, RE追補, migration 076, 2026-08-29）

VA層の直後にオーナー討議で確定した表示原則（正本
`docs/architecture/field_map_display_principles_2026-08-29.md` — 原則①′
「地形は人間・関係は離散の辺」ほか5箇条。**分野マップに表示を足すときはこの記録に
照らす**）の実装。設計正本は `docs/features/atlas_relation_edges_design.md`
（RE1〜RE8・§11 実装記録）。

- **不変条項の要点**: RE1 地形不変・主張は離散の辺のみ / RE2 推定は点線 +
  「AIによる推定（未確認）」+ 骨格版明示 / RE3 恒久配線は candidate → 教員確定 →
  凍結のみ（preview は patched_draft を返すだけ・draft への反映は教員の既存 PUT）/
  RE4 数値非表示 / RE5 判断は status 遷移のみ（行削除なし・見送りは理由必須）/
  RE6 候補は読み時導出・保存は判断のみ・**embedding API を呼ばない**（保存済み
  アンカーベクトルの読みのみ）/ RE7 糸は concept–concept・NEAR 閾値のみ・
  ノードあたり2本・全体30本 / RE8 教員の dismiss は学習者の糸からも消える。
- **DB（migration 076・シードなし）**: `atlas_edge_decisions`（無向・版非依存の
  `edge_key = "edge|{domain}|{min}|{max}"` UNIQUE・status =
  candidate/accepted/dismissed・`edge_kind` は採用時に教員が選択・
  `applied_version` で採用と凍結反映を分離 — gap decisions の辺版で `merged` /
  `draft_node_id` なし（draft 反映済みかは draft の edges 実在で判定））。
- **core（`backend/core/atlas_edges/`、FastAPI/LLM 非 import）**: schema（edge_key /
  語彙・上限定数）/ derive（候補 = ①アンカーcosine ≥ `ANCHOR_NEARNESS_THRESHOLD_NEAR`
  ②live 配置の共起 distinct 2論文以上。既存辺・同一 region 内・region 端点は除外）/
  store（**遷移は `core/candidate_flow.py` 経由 — 本番初適用**。record_audit は注入）/
  patching（op=add `/edges/-` — `apply_json_patch` がそのまま適用可）/ threads
  （学習者向け糸の読み時導出・(domain, version) キャッシュ・dismissed 除外・
  fail-soft で `{"available": False}`）。
- **API（`routes/atlas_edges.py`、main.py 直接登録・全て `_require_teacher`）**:
  edge-candidates GET / decide（accept は kind 必須・dismiss は理由必須）/
  incorporate-preview（読み取り専用）/ mark-incorporated（draft に辺実在で 409 判定 +
  監査のみ — 専用列を持たない）。**freeze 統合**: gap と同列の pending ゲート
  （採用済み未反映の辺で 409・`pending_edges` はラベル列挙）+ 凍結トランザクション内
  `stamp_applied_versions`。監査 `AUDIT_ENTITY_ATLAS_EDGE`（語彙カタログの正本は
  `core/schema.py` の `AUDIT_ENTITY_TYPES`）。
- **学習者向け「推定の糸」**: `GET /api/atlas` に optional key `threads`（route 層で
  fail-soft 合流・不能時はキー自体なし）。表示は `atlas-threads-layer.js`
  （landscape-layer と同じ3フック型・L2 のみ・点線・既定オフ・事実文
  「AIによる推定（未確認）・骨格 版{v}」・localStorage 不使用）。学習者アンカー
  `atlas.relation-threads` + `docs/manual/student/02-student.md#relation-threads`。
- **管理UI**: `atlas-reports-section` の第3グループ「関係（辺）の候補」（gap 群と
  同じ後付けパターン。出所チップ・kind 選択（正本 `label_vocab.EDGE_KIND_LABELS` =
  隣接/依存/関連・JS はミラー規律）・採用/見送り/戻す/下書きへ反映 =
  preview → confirm → `applyAssistProposal` → mark-incorporated の gap 同型3段）。
  管理アンカー +3（`atlas.edge-candidates` / `atlas.edge-dismissed-filter` /
  `atlas.edge-incorporate`）。
- **ガードレール**: `test_atlas_edges_{core,api,guardrails,admin_ui_static}.py` +
  `test_atlas_threads_ui_static.py`。
- **非スコープ（v1）**: co_occurrence 由来の糸（学習者は vector のみ）/ region を
  含む辺候補 / 辺の削除・改名候補 / 糸のホバー・L1/L3 描画 / node2vec 由来候補 /
  G層 To-Do。

### リリース前の確認（Release Review Flow, migration 不要, 2026-08-05）

「AI が作った地図をリリース前に提示し、教員が明示的に直さなければそのまま公開される」ための
ウィザード層。正本は `docs/features/release_review_flow_design.md`（不変条項 RR1〜RR7:
既定は提示されたものが出る / 「次へ」＝人間の1操作を承認とみなす / 一括承認の出所を偽らない /
修正はいつでも / 情報を落とさない / 数値を見せない / **リリースを止めない**）。新テーブル・
新ステージ・新 LLM 呼び出しは無く、既存 API（atlas-binding / landscape / visibility）を
束ねるだけ。

- **3ステップ**: ①学習マップの割り当て（既存 `atlasBindingRenderEditor` をそのまま埋め込み、
  保存ボタンを `options.saveLabel` / `options.saveAnchor` で「この対応で次へ」に差し替える —
  **分割・保存ペイロードをクライアントに再実装しない**）②論文の位置づけ（コースのソース論文の
  live 配置をドメイン別に提示。各行に [却下][再検討]）③公開（`PUT .../visibility` public）。
  各ステップに「あとで」があり、飛ばしても学習者側の表示は変わらない（RR1）。
- **API**（`routes/landscape.py`）: `GET /api/admin/landscape/courses/{course_id}/placements`
  （course-scoped の教員ビュー。`pending_count` / document 別 `editable` / `unplaced_domains` /
  骨格版。生 weight・confidence は `projection` が落とす）/
  `POST .../courses/{course_id}/placements/accept`（「次へ」の実体。**edit 権限のある
  document の `inferred` のみ** `confirmed` へ。実体は
  `core/landscape/store.py::accept_inferred_for_documents`）。DELETE ルートは無い。
  権限の無いソース論文は 403 にせず静かに除外し件数だけ返す（RR7）。
- **RR3 の記録**: 一括確認は `review_note="リリース前の確認画面で一括確認"` +
  監査 `action="accept_on_release"`（個別レビューの `action="review"` と混ぜない）。
  学習者向けラベルは個別確認と区別しない（内部事情を学習者に見せない）。
- **入口2つ**: コースビルダーの登録直後（自動。ウィザード未ロード時は従来のインライン
  atlas-binding パネルへ縮退）/ コース管理の所有行「確認して公開」。
- **UI**: `frontend/public/js/admin-release-review.js`（ES5・`window.AdminReleaseReview`・
  admin.js から DI 注入）。ポーリングしない。アンカー4点登録済み
  （`course-management.release-review-btn` / `release-review.{modal,next,publish}`。件数の正本は
  `test_admin_help_ui_anchors.py`）。
- **ガードレール**: `test_release_review.py`（accept が inferred 限定・空入力で SQL 非発行・
  監査語彙・404 統一）+ `test_release_review_ui_static.py`（3ステップ・「次へ」の意味の明示・
  既存 UI への委譲・数値非表示・fail-open で公開を止めない）。
- **非スコープ**: 教材／コース一覧の行インジケータ / G層 `material.landscape_unreviewed` /
  `GET /api/admin/landscape/overview` の UI 配線（API は実装済み・UI ゼロ）。

### D層（Doubt Layer, migration 029〜033）

A層（構造化）・B層（学習）・C層（承認）に続く第四の層。「合意の強さ」と「検証の強さ」を
データ構造レベルで分離した**認識的地位台帳（epistemic ledger）**を軸に、暗黙前提の明示化・
疑義・検証提案・反実仮想を制度化する。issue 分割の正本は
`docs/features/doubt_layer_issues.md`。実装は `backend/core/doubt/`（tension /
structure_anchor と同型の独立モジュール群）+ `backend/api/routes/doubt.py`
（実パス `/api/admin/doubt/...`、学習者向け読み取りは `/api/learning/.../ledger` 等）。

**不変条項（§0）**: A層非改変（`src/episteme_graph/agents/` を読むだけ）/
AIに疑わせない（LLM 出力は常に candidate、確定は人間。反実仮想の「再構築」は計算しない）/
帰属必須・匿名疑義なし（全書き込みを `theory_review_events` に監査。entity_type は
`'ledger'` `'assumption'` `'challenge'` `'verification_proposal'` `'counterfactual_session'` を追加）/
情報を落とさない（dismiss・withdraw は status 遷移で保持, P4）/
煽らない・数値を見せない（`load_score`・confidence の生数値を API/UI に出さない。段階ラベルのみ）/
同期パスに LLM を入れない（スコープ候補・前提正規化は非同期 worker, P6）/
学習者を監視しない（naive signals は k-匿名 k=3・n<3 非表示, P3）。

- **台帳（D1, migration 029 `epistemic_ledger`）**: `UNIQUE(target_id, target_type)`。
  `verification_status`（`directly_verified | indirectly_supported | untested | refuted | unknown`）と
  `verification_scopes JSONB`（**配列**。各要素 = condition/domain/precision/system +
  `evidence_ids` + `recorded_by` + `reason`。検証を単一ブールにしない — 構想の心臓部）。
  スコープ 0 件（空欄）は正常状態であり**発見**（エラー表示・警告色にしない）。
  `directly_verified` への昇格はスコープ 1 件以上のときのみ許可（全称検証の構造的禁止）。
  `directly_verified` は人間の記帳専用で、`ledger_builder.py`（非LLM バックフィル）は生成しない
  （evidence 付き `source_backed` atomic claim も `indirectly_supported` 止まり）。
  LLM スコープ候補（`backend/core/doubt/scope_candidates/`）は `scope_candidates` 列に
  `status='candidate'` で保持し、教員確定まで `verification_scopes` 本体に入らない。
  コスト上限 `DOUBT_SCOPE_MAX_CALLS_PER_DAY`（既定 10、tension とは独立）。
- **素朴な問いの計器化（D1-5）**: `naive_signal.py` が interest_traces のうち
  **本人が引き受けた行のみ**（tension: owned status / anchor: `learner_selected`・`confirmed`）を
  anchor 単位で k-匿名集計（件数はレンジ表示 3-5 / 6-10 / 11+）。candidate は集計に入れない（P1）。
- **負荷度（D2-1）**: `load_calculator.py` が TheoryOperationGraph + derivation +
  claim リンクから下流到達集合サイズを決定論的に計算（閉路対応）。`graph_layer='debug'` /
  `inferred` ノードは根拠にしない。生値は DB のみ、API は段階ラベル（低/中/高/最高位）。
- **暗黙前提マイニング（D2-2 経路A / D3-5 経路B, migration 030 `assumption_nodes`）**:
  経路A = `inferred`/`review_required` 補完ステップのコーパス横断クラスタ（**2 論文以上 or
  2 導出以上**の反復のみ候補化、LLM は正規化のみ・非同期）。経路B = 「依存されているが
  被主張・被引用がないノード」の検出（`corpus_audit.py`、3 論文未満のコーパスでは実行しない）。
  出力は常に `status='candidate'`。確定（`confirmed`）・却下（`dismissed` 保持）は教員 API（D2-4）。
  確定時に台帳行を自動生成（既定 `untested`・スコープ空欄）。
- **前提の地図（D2-3, Assumption Atlas）**: 負荷度×検証度の散布図（admin.js タブ +
  `doubt-atlas.js`）。ゾーン名・煽り文句・推奨マークを描かない。空欄スコープの点は
  塗りなし・点線輪郭。**Field Atlas（分野の地図）とは別機能** — コード・API・UI 文言とも
  `doubt-` / `assumption-` プレフィックスで衝突回避。
- **疑義（D3-1, migration 031 `challenges`）**: 承認と対になる一級市民。
  `challenge_type`（`scope_extrapolation | untested_in_domain | definitional | hidden_lemma`）+
  `reason` 必須・匿名不可。withdraw は status 遷移で履歴保持。疑義カードの主語は常に型
  （人格対立の文面にしない）。数値スコア化しない。
- **検証提案 + 未検証合意リスト（D3-2, migration 032 `verification_proposals`）**:
  challenge → proposal 昇格で `led_to_verification` に遷移。open-assumptions リストは
  台帳の投影（高負荷×低検証の自動編纂・編集不可）。
- **反実仮想（D3-3/D3-4, migration 033 `counterfactual_sessions`）**: 前提を仮に偽に倒し
  `collapsed / surviving / indeterminate` の 3 区分を決定論的に伝播計算（再構築は計算しない）。
  セッション保存は既存 Visibility 語彙（private/group/public）。UI は可逆・非破壊を明示し
  「崩壊」でなく「この前提に依存する範囲」と事実で書く。
- **学習者導線（D3-6）**: 読み取り専用 + 間接参加のみ。出典タブ・教材詳細に検証状態を
  一行の事実として併記（未検証と検証済みを同じ精度で併記, §8-1/8-2）。学習者の直接疑義投稿は
  意図的にやらない（地位勾配 §8-3、運用観察後に別 issue で判断）。
  台帳未記帳コースではセクション自体が出ない（fail-closed）。
- **ガードレール（DX-1）**: `backend/tests/test_doubt_guardrails.py` が AI断定禁止・
  匿名疑義なし・数値非表示・k-匿名・P4 保持・禁止語彙（「疑え」「ノーベル賞」等）を構造的に守る。
- **KPI（DX-2）**: `GET /api/admin/doubt/metrics`（SYSTEM_ADMIN のみ）。
  `theory_review_events` の再集計のみで専用カウンタテーブルを持たない。ダッシュボード UI は作らない。

### 賭け金の台帳（Stakes Ledger, SL層, migration 067）

D層の上に積む第4の拡張。「この主張は、何が崩れたら危うくなるのか」を読めるようにする4部品
— SL-1 反証条件レジストリ（何が起これば覆るか）/ SL-2 観測の反実仮想（覆れば何処まで届くか）/
SL-3 独立支持経路（どこが一点吊りか）/ SL-4 晴れ間（どこで確かめられていないか）— を
**D層の既存5テーブルの意味論を変えずに**載せ、出口は既存 `verification_proposals` に一本化する
（新しい出口を作らない）。正本は `docs/features/stakes_ledger_design.md`（SL1〜SL10・§15 実装記録。
理解サイクル設計書 §7 が要求する Phase 3 の専用設計書）。

**不変条項（§1）**: SL1 閉世界語彙の固定（検証記録の不在について言えるのは
**「このコーパスの中では検証記録がありません」だけ**。「この分野では未検証」「誰も検証して
いない」「世界初」「未踏」は denylist で構造的に禁止 — 台帳はコーパスの射影であって分野の射影
ではない。晴れ間は発見の候補地であって発見ではない）/ SL2 AI に疑わせない（LLM 出力は常に
candidate・確定は教員。「反証不可能」の記帳も人間のみ）/ SL3 到達可能性（reachability）は人間
専用語彙で worker が書かない・帰属必須 / SL4 数値を見せない（支持経路の本数・最小カットの
サイズ・confidence を出さず段階事実文のみ）/ SL5 情報を落とさない（`core/doubt/` 配下に置いて
既存 `DELETE FROM` 禁止ガードレールを継承）/ SL6 egocentric のみ / SL7 研究価値の判断は師弟の
対話に残す（D層の煽り語彙禁止を継承）/ SL8 昇格にコーパス外文献確認の記帳を必須化 / SL9 同期
パスに LLM を入れない / SL10 既存意味論の非改変（反証条件は `verification_scopes` の双対の別列）。

- **DB（migration 067、新テーブルなし）**: `epistemic_ledger` に `falsification_conditions`
  （人間の記帳）/ `falsification_candidates`（LLM 候補）/ `falsification_analyzed_at`（worker の
  冪等マーカー・部分 index 付き）、`verification_proposals` に `course_id` / `reachability` /
  `external_check` / `external_checked_by`、`counterfactual_sessions` に `toggled_observations`。
- **core**（`backend/core/doubt/`）: `falsification_conditions/`（`scope_candidates/` 同型の非同期
  worker 一式。validator は evidence_quote の verbatim・kind 2値を hard 検査し、reachability の
  混入は剥いで warning・`not_formulable` 候補はその1件のみ drop）/ `observation_targets.py`
  （観測系 claim の3段同定 A=DSL `MEASURES` → B=theory stage → C=`claim_type`。`identified_via`
  を保持し `dsl` が空の旧 run でも fail-soft）/ `support_paths.py`（**純 Python の単位容量
  Edmonds–Karp**。networkx/numpy を追加しない。容量1は `source_backing_status ∈ {source_backed,
  partially_source_backed}` のエッジのみ。出力は `level ∈ {none, single, several}` / `fact_line` /
  `cut_members` / `observation_roots` で経路数・容量を関数外に出さない）。語彙・ラベル・Pydantic
  モデルは `core/doubt/schema.py` に追加（実 JSONB と完全一致させる）。
- **API**（`routes/doubt.py`。admin は実パス `/api/admin/doubt/...`・全て `_require_teacher`）:
  `POST|PATCH /ledger/{t}/{id}/falsification-conditions[/{condition_id}]`（手動記帳・訂正）/
  `POST /ledger/{t}/{id}/falsification-candidates/{cid}/confirm|dismiss`（確定は候補行を昇格させず
  status 遷移で保持し `recorded_by` に教員 user_id）/ `GET /courses/{id}/observation-targets` /
  `POST /courses/{id}/falsification-candidates/refresh` / `PATCH /proposals/{id}`（新設）。
  `POST /challenges/{cid}/proposals` は `external_check` 必須（空は 422）+ withdrawn な疑義からの
  昇格を 422 に是正。台帳 GET は `falsification_conditions` と optional `support_lines`（導出失敗は
  キーごと落とす fail-soft）を返す。**監査は新 entity_type を作らず `AUDIT_ENTITY_LEDGER` を流用**。
- **反実仮想・投影・結線**: `CounterfactualComputeRequest` の optional `toggled_observations`
  （`claim_id` + `aspect ∈ {value, systematics}`。aspect は Duhem 区別の記帳のみで伝播は同一）は既存
  seed 解決の fallback に流すだけで **`counterfactual.py` の伝播は非改変**（両方空のときだけ 422）。
  `compile_open_assumptions` の item に `has_falsification_condition` /
  `falsification_not_formulable` / `reachability_summary` / `support_line_level` を追加（既存キー・
  並び順は不変）。discuss 開幕「最も脆い一手」の `_assumption_fact_line` に3文言を分岐追加
  （**第3の kind・第3の主語は作らない**）。学習者向け台帳 GET は事実文のみ（`cut_members`・
  `recorded_by` は非漏洩、台帳未記帳なら従来どおり 404）。
- **コスト・UI**: `DOUBT_FALSIFICATION_MAX_CALLS_PER_DAY`（既定10・D層の他カウンタと独立）/
  `DOUBT_FALSIFICATION_LLM_MODEL`（空 = fast tier）。`doubt:falsification_conditions` は
  `KNOWN_FEATURES` + `llm_policy.scene_for_feature` + `_FEATURE_ENV_SETTINGS` に3点同時登録する。
  `doubt-atlas.js` に「覆る条件」区画・「観測を仮に倒す」・支持線の事実行・未検証合意リスト3列 +
  到達可能フィルタ・external_check フォーム（空欄は警告色にしない＝空欄は発見）。段階ラベルは
  サーバ / フロントの二重表の**両方に**追加し、アンカー5件の3点セットを揃える。
- **ガードレール**: `test_stakes_ledger_{guardrails,core,api,ui_static}.py`（閉世界語彙 denylist と
  固定文言の原文存在・worker の書き込み分離・reachability の人間専用性・数値非表示・`DELETE FROM`
  不在・external_check の 422・`support_paths` / `observation_targets` が fastapi / LLM /
  networkx を import しないこと・監査 action 語彙の固定）。
- **非スコープ（v1, §13）**: LLM 事前知識への三角測量照会 / コーパス横断の認識的ストレステスト /
  Assumption Atlas 散布図への支持線・反証条件の表示 / 学習者の反実仮想操作・晴れ間閲覧・条件への
  異議 / 反証条件の自動再生成トリガー / 「前提×領域」二次元晴れ間マップ。

### 横断ユーティリティ層（Admin Copilot, migration 034）

管理画面に点在する AI 機能（コース構築チャット・原稿スタジオ rewrite・コンポーネント候補生成）を、
全タブ横断の**統合 AI アシスタント（Admin Copilot）**に統合する層。正本は
`docs/features/admin_assistant_design.md`。A層/B層/C層/D層の**コードは変更せず**、既存 API を
呼ぶ側として実装する（P7）。実装は `backend/core/admin_assistant/` + `backend/api/routes/admin_assistant.py`
（実パス `/api/admin/assistant/...`）+ `frontend/public/js/admin-assistant.js`（ES5・`window.AdminAssistant`）。

**不変条項**: P1 権限を越えない（fail-closed。**capability registry** に登録され、かつ現在ユーザーの
ロールで許可された操作のみ説明・代行・道案内。判定はサーバ側、フロント表示を信頼しない）/
P2 破壊的操作（`reversible=false`＝削除・公開・freeze・アカウント作成）は代行前に明示確認ゲート/
P3 情報を落とさない（apply 前に before スナップショット、取り消しは状態遷移で行削除しない）/
P4 断定・捏造しない（説明は登録済み KB に基づき根拠併記、無ければ「未整備」）/
P5 監査必須（apply/revert/confirm を `theory_review_events` `entity_type='assistant_action'` に記録）/
P6 同期パスを重くしない（chat は 1 LLM コール上限、失敗時は非LLMヒューリスティックへ縮退）/
P7 既存 A/B/C/D 層コードを変更しない/ P8 道案内は誘導まで（画面遷移＋入力箇所の点灯のみ。
値入力・送信・保存は本人。fail-closed は同じく適用）。

- **3 モード（単一チャットで自動振り分け）**: `intent.py` が `guidance`（説明・DB非変更）/
  `locate`（道案内・DB非変更）/ `action`（代行・変更）/ `clarify`（聞き返し）に分類。
- **Capability Registry（心臓部）**: `core/admin_assistant/capabilities.py` が画面横断の**単一の真実源**。
  各 `Capability` は `id` / `screen` / `required_role` / `scope` / `kind`（`guidance_only`|`action`）/
  `reversible` / `confirm`（`reversible=false` は必ず `confirm=true`）/ `api` / `revert` / `howto_doc` /
  `locate_steps`（道案内の順序付き点灯手順。各要素 = `{screen, anchor_id, hint, precondition?}`。
  `anchor_id` は**論理 ID**でバックエンドは DOM セレクタを持たない）を宣言。全 API を一度に載せず
  安全・高頻度から段階登録（fail-closed）。ロール階層 SYSTEM_ADMIN ≥ TEACHER ≥ STUDENT。
- **操作 KB**: `docs/admin_operations/*.md`（front-matter は `screen:` / `role:` の2キー。
  `capability` キーは存在しない — 結び付けは capability 側の `howto_doc` → `{#anchor}`）。`knowledge.py` が
  起動時にインデックス化し、検索前に `capabilities_for(role)` で絞る（権限外の手順は出さない）。
  リアルタイム生成しない。KB に無ければ「未整備」。
- **操作代行 + 戻す**: `action` capability は `actions/` に tool（`capture_before`/`apply`/`revert`）として実装し
  `apply` は既存 API/関数を呼ぶだけ（P7）。リスク階層 = 局所可逆(L1・クライアント Undo) /
  永続可逆(L2・サーバ revert) / 不可逆(要確認)。取り消しは `assistant_actions`（migration 034）の
  before/after スナップショットで復元。`reversible=false` の revert は 409。
- **道案内（Locate & Spotlight）**: `locate_plan.steps` をフロント `runLocatePlan()` が順に実行し
  `activateTabView` → `registerUiAnchors` で DOM 解決 → `scrollIntoView` → `.admin-assistant-spotlight` 点灯
  + hint 吹き出し。`precondition` 未達のステップで停止し画面の選択完了を待って次へ。DB 非変更・監査対象外。
- **コスト上限**: `ASSISTANT_MAX_CALLS_PER_DAY`（既定 20）/ モデルは fast tier 既定（`ASSISTANT_LLM_MODEL` で上書き）。
- **ガードレール**: `backend/tests/test_admin_assistant.py` が「全 `reversible=false` は `confirm=true`」
  「`core/admin_assistant/` が FastAPI を import しない」「locate は role で fail-closed」を構造的に守る。

### 利用者マニュアル KB（help_kb, migration 058/059, 2026-07-25）

- **マニュアル検索の是正（2026-10-04・第 22 周・正本は設計書 §9）**: 目次節（リンクの並びだけの節 — 構造で判定）は検索の候補から外す
  （索引からは外さない）/ マニュアル検索だけ語の切り方を漢字・カタカナ 1 字 + かな漢字 2 字 n-gram に（ひらがな 1 字は数えない・Copilot KB
  の `tokenize` は不変）/ かな・漢字を含まない問いは語の照合を使わずベクトル補助層 → 開いているパネルの節（英語の前置き 1 行・LLM 0 回）/
  「🧪 動かして確かめる」のパネルが開いていて実行結果の言葉（`simulation_bridge.schema.mentions_simulation_result`）を含む問いは
  pre-route でも分類の USAGE_HELP でも HELP に回さず DOMAIN_RAG へ（型付き `usage_help` は HELP のまま）。

docs/manual を AI アシスタントの知識源にする非ベクトル KB。正本は
`docs/features/manual_help_kb_design.md`。ベクトル RAG は建てない（97KB・70節に埋め込み
基盤は過剰。無ヒット率の計器が要求してから Phase 3 で検討）。**chunks テーブルへの
マニュアル相乗りは禁止**（`search_chunks_with_metadata` は全域検索のため教材回答へ混入する）。

- **`backend/core/help_kb/`**（FastAPI 非 import）: `admin_assistant/knowledge.py` の索引
  エンジンを一般化した正本。`index.py`（見出し節分割 + 語彙重なり検索 + マニュアル専用の
  決定論変換 = HTMLコメント除去・テーブル平坦化・**TODOマーカー入りチャンクの索引除外**）/
  `manual.py`（`search_manual(query, *, audience, limit)` — **audience は必須キーワード引数**。
  student → student/ のみ、teacher → +teacher/、system_admin → 全部の上位継承。学生索引
  ビルダーは student/ パスしか組めない構造分離）/ `validator.py`（front-matter・anchor・
  リンクの起動時検証。main.py lifespan から fail-open で呼ぶ）。
  `admin_assistant/knowledge.py` は外部シグネチャ不変の薄い委譲（admin_operations 側は
  変換なし・挙動不変）。
- **docs/manual は audience でディレクトリ物理分離**: `student/` / `teacher/` /
  `system_admin/`（README.md は KB 非対象）。front-matter `audience:` はディレクトリと一致
  必須、全 `##`〜`####` 見出しに明示 `{#anchor}`、student/ は禁止語彙 denylist
  （ADMIN_PASSWORD・/api/admin 等）を機械検査。**backend/Dockerfile は
  docs/admin_operations と docs/manual のみ COPY**（docs/features 等の設計書は
  イメージ非同梱 = fail-closed のビルド時前倒し）。
- **学生 HELP ルート**（`routes/learning.py`）: ①typed action `usage_help`（誤爆ゼロ）
  ②非LLM pre-route `_is_usage_question()` を **casual バイパスより手前**に配置（音声・casual
  ユーザーに届く唯一の位置 — ここより後ろに戻さない）。テキスト経路 = マニュアル本文
  素通し + `manual_citations`（新 optional DTO フィールド）+ **quota 非消費・LLM 0回**。
  音声/casual 経路のみ 1 LLM コールで会話調整形（`feature="learning:help_usage"` で U層計測、
  失敗時は raw 本文へフェイルソフト）。無ヒットは固定文（捏造禁止）。痕跡は
  `interest_traces` の kind `help_usage`（**質問逐語を積まない**。anchor/documented/no_hit
  のみ。tension/anchor worker・digest・個人知識ネットワーク・問いの軌跡から除外）。
- **教員/管理者**: Admin Copilot guidance の第2知識源（capability KB が手順の正本・manual は
  概念/全体像。primary 未整備時のみ本文フォールバック + citation 出所別併記。screen_context の
  tab を `search_manual(..., screen=)` ヒントとして伝播）。
- **Phase 2 実装済み（2026-07-25）**:
  ①意図分類の 4 ラベル化 — `_classify_intent` に `USAGE_HELP` 追加（迷えば DOMAIN_RAG の
  保守設計。分類経由でも Phase 1 の HELP ハンドラへ委譲）。
  ②`screen_mode` コンテキストヘルプ — `LearningChatRequest.screen_mode`（voice/lecture/chat、
  app.js の `resolveScreenMode()` が全送信経路で付与）→ front-matter `screen:` 一致節を
  検索ランキングで優先（スコア正の節に限る。`search_manual(..., screen=)`）。
  ③G層ルール3本 — `manual.help_gaps_pending`（TEACHER・recommended。help_usage 痕跡の
  無ヒット/未整備節を anchor 単位で k-匿名集計、`core/privacy.py` 正本・レンジ表示のみ）/
  `assistant_kb.undocumented`（SYSTEM_ADMIN・optional。howto_doc 未整備 capability）/
  `manual.todo_unresolved`（SYSTEM_ADMIN。`excluded_sections()` ≥1 で点灯・解消で自動消滅）。
  ④`POST /api/admin/help-kb/refresh`（SYSTEM_ADMIN・`AUDIT_ENTITY_MANUAL` で監査記帳。
  volume-mount 開発や hotfix の非常口 — 運用の主経路はデプロイ=再起動のまま）。
- **Phase 3 実装済み（2026-07-25、封印はオーナー指示で解除。着手時必須条件は遵守）**:
  ①**ベクトル補助層**（migration 058 `manual_sections`、`core/help_kb/vector.py`）—
  専用テーブル（chunks 非汚染）・全置換スナップショット同期（孤児行は同一トランザクション
  DELETE）・凍結検証（validator 違反あり）時は埋め込まない・埋め込み失敗時は一切書き込まない。
  学生 HELP の**非ベクトル無ヒット時のみ**のフォールバック検索（`_MAX_COSINE_DISTANCE=0.55`
  の保守的足切り — 「なんとなく関連」は捏造に見えるため厳格。痕跡 payload に `vector:true`）。
  `HELP_KB_VECTOR_ENABLED`（既定 on）。起動時 lifespan + refresh/freeze/serving-source 後に
  best-effort 再同期（`_resync_help_kb_derived`）。DB 不達は fail-open（skipped を正直に返す）。
  ②**DB draft/freeze**（migration 059、`core/help_kb/store.py` — `revision_store` 委譲）—
  **配信既定は files のまま**（デプロイ=凍結切替の運用を壊さない。atlas と違い起動時に DB を
  正本化しない）。DB 配信は `POST /api/admin/help-kb/freeze` 実行後のみ（freeze = 検証ゲート
  通過が条件: validator 全チェック + student denylist をコード側ゲートに昇格、違反は 422 で
  版を作らない）。draft は revision 楽観ロック（409）・版は append-only・DB 障害は files へ
  fail-open。API は drafts CRUD / seed / freeze / serving-source（files への escape hatch）/
  versions（全て SYSTEM_ADMIN・監査記帳）。UI は `admin-manual-editor.js`（ES5・運用タブ・
  SYSTEM_ADMIN のみ・409 は事実文 + 再読込・freeze は事実文 confirm + violations 素通し表示）。
  ③**content-hash 監査記帳**（`core/help_kb/audit.py`）— 配信スナップショットの決定論 sha256 を
  起動時に照合し**変化時のみ** `theory_review_events`（`AUDIT_ENTITY_MANUAL`・
  entity_id=`help_kb_snapshot`・`changed_by=NULL`）へ記帳（冪等・fail-open。二元台帳:
  誰が書いたか=git / いつ配信状態になったか=DB。取れない帰属を偽装記帳しない）。
- **ガードレール**: `backend/tests/test_help_kb_guardrails.py`（audience 越境禁止・denylist・
  TODO 凍結拒否・痕跡非汚染・Dockerfile 回帰・chunks 非汚染ほか。`DELETE FROM` 禁止は
  vector.py の内部スナップショット同期のみ設計明示で例外化 — 公開削除 API 禁止は不変）+
  `test_help_kb.py` / `test_help_usage_route.py` / `test_help_usage_ui_static.py` /
  `test_help_kb_refresh_api.py` / `test_help_kb_vector.py` / `test_help_kb_store.py` /
  `test_help_kb_audit.py` / `test_manual_editor_ui_static.py` +
  `test_next_steps_guardrails.py`（G層3ルール分）。
- **管理画面「？使い方」＝admin インスペクト・モード（2026-07-30、migration 不要）**:
  学習画面のインスペクト・モード（`core/help_kb/ui_anchors.py`）の管理画面版。
  ①アンカー表の正本は `core/help_kb/admin_ui_anchors.py`（`KNOWN_ADMIN_UI_ANCHOR_IDS` /
  `ADMIN_UI_ANCHORS`（件数の正本は `test_admin_help_ui_anchors.py`）。値は `teacher/` か `system_admin/` の節のみ — **student/ 参照は
  構造的禁止**、`resolve_admin_ui_anchors(role)` は TEACHER=teacher/ のみ・SYSTEM_ADMIN=+
  system_admin/ のロール fail-closed）。②配信 `GET /api/admin/assistant/help/ui-anchors`、
  no_hit 記録 `POST /api/admin/assistant/help/ui-anchor-events`（`_require_teacher`・30分
  デデュープは `services.recent_duplicate_ui_anchor_event`（learning 側と共有化済み）・痕跡は
  kind=`help_usage`/course_id センチネル `"_ui"` で G層 `manual.help_gaps_pending` に相乗り）。
  ③Copilot chat の `support_action="usage_help"`（+`ui_anchor`）は意図分類 LLM を**バイパス**して
  非LLM guidance 直行（ui_anchor 直接解決 → 無ければ capability KB+manual 検索）。④フロントは
  `admin-help-inspect.js`（ES5・`window.AdminHelpInspect`、ヘッダー「❓ 使い方」トグル →
  `[data-ui-anchor]` ホバーでツールチップ・API はログイン後1回フェッチのみ）。disabled 要素は
  インスペクト中のみ `pointer-events:none` で親ラッパー（同じ anchor を重複付与）に透過させる。
  ⑤マニュアル本体はタブ別リファレンス `docs/manual/teacher/1x〜2x-admin-*.md`（15ファイル）+
  `system_admin/1x-*.md`（7ファイル）— **操作要素1つ=1節（`###`+明示anchor）**、無効化され得る
  要素は「ボタンが無効になっている場合: 理由+解消方法」を必ず持つ（front-matter `screen:` =
  admin タブの `data-tab` 値で検索ランキング優先が効く）。⑥ガードレール:
  `test_admin_help_ui_anchors.py`（表整合・ロール fail-closed・chat 非LLM・痕跡形）+
  `test_admin_help_inspect_ui_static.py`（UI 契約 + **双方向網羅**: KNOWN 全IDに frontend 担体 /
  frontend の全 data-ui-anchor 値が KNOWN 登録済み・1属性1ID）+ validator
  `check_admin_ui_anchor_mappings()`（lifespan で fail-open 実行）。**新しい管理UIを追加したら
  マニュアル節 + ADMIN_UI_ANCHORS + data-ui-anchor の3点を揃えること**（網羅テストが落ちる）。

### ガイダンス層（G層, migration 039）

「次にやること」バッジ + 状態導出型 To-Do + 地図 fail-closed 徹底。正本は
`docs/features/guidance_layer_design.md`（設計書は migration 038 と記載だが **実装は 039**。
038 は状態管理・通知基盤が使用済み）。Admin Copilot の capability registry と
`runLocatePlan` を再利用する薄い層で、A/B/C/D/R/V 層のコードは変更しない（G7）。

**不変条項**: G1 完了フラグを持たない（To-Do はサーバ状態から毎回決定論的に導出。実施すれば
自動消滅）/ G2 非LLM・同期 / G3 capability registry を単一の真実源に（ロールで fail-closed。
権限外ルールは評価すらしない）/ G4 押し付けない（バッジは件数のみ。パネル自動表示・ポーリング
禁止）/ G5 却下は保持（dismiss は `revoked` 遷移で行削除しない）/ G6 理由は事実文（煽り・
督促・数値スコア禁止）/ G8 道案内は誘導まで（`AdminAssistant.runLocatePlan` を呼ぶだけ）。

- **エンジン**: `backend/core/admin_assistant/next_steps.py`（FastAPI / LLM 非 import）。
  `compute_next_steps(session, user)` がルールカタログ（**正本は同ファイルの `RULE_CATALOG` /
  `_RULE_EVALUATORS`** — 件数をここに書き写さない）を本人所有の教材・コースに対して評価:
  `materials.none`（本人所有ゼロかつ可視な教材もゼロのときだけ）/ `material.analysis_failed` / `material.no_course`（required）、
  `materials.shared_available`（所有ゼロ・共有教材あり → コースビルダーへ。IK-0363）/ `material.analysis_llm_failed`
  （採用 run の `stage_outputs.llm_failures` あり = 解析中に AI 提供元の呼び出しが失敗。IK-0362。要約は
  `core/llm_usage/run_failures.py`、orchestrator が完了時に書く）、
  `course.not_published` / `course.no_atlas_binding` / `course.atlas_binding_ready` /
  `course.atlas_binding_stale` / `figure.unreviewed_modes`（未レビューの図分類が残る教材）/
  `course.discuss_opening_unreviewed` / `manual.help_gaps_pending`（recommended）、
  `course.audio_missing` / `assistant_kb.undocumented` / `manual.todo_unresolved`（optional）。
  severity→古い順、上限 10 件（切り捨ては `truncated: true` で正直に返す）。
  ルールは「次の一歩だけ」を出すチェーン設計（教材登録→コース作成→binding/公開と順に現れる）。
- **API**（`routes/admin_assistant.py`、TEACHER 以上）: `GET /api/admin/assistant/next-steps`
  → `{steps, hidden, truncated, assistant_cue_pending}`。
  `POST .../next-steps/{step_key}/dismiss` / `POST .../{step_key}/restore`（upsert / `revoked`
  遷移。`theory_review_events` に `entity_type='next_step'` で監査）。
- **DB**（migration 039 `assistant_step_dismissals`）: `UNIQUE(user_id, step_key)`、
  `step_key = "{rule_id}:{target_id}"`。初回ログイン cue のフラグも同テーブルの
  `step_key='cue:first_login'` 行で代用（テーブルを増やさない）。
- **追加 capability**: `course.atlas_binding` / `lecture_studio.generate_audio`
  （いずれも `KIND_GUIDANCE_ONLY`。v1 は道案内のみ）。
- **フロント**: `frontend/public/js/admin-next-steps.js`（ES5・`window.AdminNextSteps`）。
  ヘッダーの `📋 次にやること` バッジ → severity 別パネル → `[案内する]` が
  `AdminAssistant.runLocatePlan(step.locate_plan)` を呼ぶ。再取得はログイン時 / タブ切替 /
  教材アップロード・コース登録・公開・binding 保存の成功後のみ（ポーリング禁止）。
  cue（🤖 pulse）は `assistant_cue_pending` が true のとき一度きり、表示後に
  `cue:first_login` を dismiss して永続化。取得失敗時は出さない（fail-closed）。
- **地図 fail-closed（Phase 0）**: `atlas-data.js` の `DEFAULT_CARTRIDGE = "particle_physics"`
  フォールバックを廃止。コース文脈も明示 cartridge も無ければ取得せず null（地図領域ごと
  非表示）。未設定コースで無関係な素粒子物理の地図が出る最後の経路を塞いだ。
- **ガードレール**: `backend/tests/test_next_steps_guardrails.py`（capability 存在・fail-closed・
  行削除しない・core 非 FastAPI・禁止語彙・上限と truncated の整合）。
- **非スコープ**: 学習者向けバッジ / To-Do 自動実行 / メール・プッシュ通知 / 進捗率表示。

### レクチャーの表示ソースと音声（トピック教材ベース、migration 047）

**レクチャー受講の表示は、非レクチャー時の教材表示（`get_topic_material` =
`topics[].student_material` 最優先）と一致させる。** かつては音声キャッシュのために
「実チャンク教材を持つトピックはチャンク経路（PDF由来チャンク）を優先」していたが、
これだと受講画面のレクチャーが「トピックに紐づく整形済み教材」ではなく生 PDF チャンク
（英語原文・OCR ノイズ）を流してしまい、表示が非レクチャー時と食い違った。現在は逆に
**トピック教材を最優先**する。

- **表示ソース判定の正本は `lecture_uses_topic_material(topic)`**（`backend/core/lecture.py`。
  `routes/lecture.py` / `lecture_studio/scripts.py` は import して使うだけ。旧名
  `_lecture_uses_topic_material` は撤去済み）:
  トピックが `student_material`/`content`/`summary` または `spoken_script` を持つなら
  トピック教材経路（`_build_topic_draft_segment`＝display=student_material /
  read=spoken_script をスライド分割）を使う。持たないトピックだけが PDF 由来
  チャンク経路へフォールバックする。`get_lecture_sequence` / `get_topic_audio_status` /
  studio のトピック音声生成の3者が**同じ述語**を使い、表示・ボタン活性・音声生成の
  食い違いを防ぐ（`_topic_has_linkable_material` は撤去済み）。
- **スライド分割の正本は `build_topic_slides(topic)`**（`backend/core/lecture.py`、決定論的・
  LLM 非使用。旧名 `_build_topic_slides` は撤去済み）:
  正規化＋`![[equation]]` 解決のうえ `core/lecture.py::auto_paginate_slides` で分割する。
  受講表示・音声生成・readiness の3者が**この関数を通る**ことで `slide_index` を完全一致させる。
  分割規約: `===` マーカーがあれば教員の明示分割を優先。無く display が長い（既定600字目安・
  数式1個=60字換算）場合は**段落境界で自動ページ分割**し、表示と読み上げを同数ページ・同順で
  対応させる（読み上げが同数ページに割れないときは spoken を空＝タイマー送りに縮退し表示だけ
  分割）。チャンク経路は従来どおり `split_slides`（自動ページ分割しない）。
- **トピック音声は別テーブル `topic_lecture_audio_cache`（migration 047）**にキャッシュする。
  キーは `(course_id, topic_id, slide_index, voice)`。`lecture_audio_cache` は `chunk_id`
  が `chunks(id)` への FK を持ちトピック（JSON キー）を格納できないため独立テーブルにした
  （既存のチャンク音声・#491 readiness には影響しない）。学習側 `generate_tts` は
  chunk_id が `topic:{topic_id}` 形式なら本テーブルから配信する（`_parse_topic_ref` /
  `_get_topic_audio_cache`）。生成は studio の音声生成（`_batch_audio_worker` 内の
  `_generate_course_topic_audio`）が担い、受講側と同じ `split_slides` で分割して各スライドの
  `spoken_text` を TTS 化する（表示スライドと音声スライドが同じ `slide_index` で一致）。
  トピックの授業用教材/読み上げ原稿を編集すると当該トピックのトピック音声は無効化される
  （`save_lecture_studio_course_topic` が `DELETE`）。学習者経路からの音声生成禁止
  （`generate_tts` はキャッシュ配信のみ・404 方針）は不変。

### レクチャースライド同期 + 音声言語切替（migration 040）

受講レクチャーを「スライド + スピーカーノーツ」モデルへ転換し、表示と読み上げを構造的に
一致させる層。正本は `docs/features/lecture_slide_sync_design.md`。

- **スライド = 表示と音声の同期最小単位**: 既定 1チャンク=1スライド。`display_text` /
  `spoken_text` 内の**単独行 `===` マーカー**で対分割できる。分割は DB に保存せず
  `core/lecture.py` の `split_slides()` が読み出し時に決定論的に導出する。表示/読み上げの
  分割数不一致は**1スライドに縮退**（エラーにしない・情報を落とさない）し、スタジオで
  `slide_mismatch` 警告を出す。`formulas` は各スライドの display_text が参照する
  `[[FORMULA_N]]` だけを割当（未参照分は最後のスライドに残す）。
- **音声はスライド単位で生成・キャッシュ**: `lecture_audio_cache` に `slide_index` /
  `language` 列を追加（migration 040、`UNIQUE(chunk_id, slide_index, voice)` に張替え）。
  `_batch_audio_worker` はスライドごとに `generate_tts_audio(spoken_text, language)` を
  呼ぶ。原稿編集・AI書き換え時の無効化はチャンク単位で全スライド分 DELETE（既存挙動）。
  学習者経路からの音声生成禁止（`generate_tts` はキャッシュ配信のみ・404 方針）は不変。
- **言語**: コース単位の `lecture_language`（`ja`|`en`、lecture-studio settings に保持）。
  TTS への言語指定ハードコード禁止（開発ルール8。Google 経路の `ja-JP` 固定は撤廃済み）。
  `chunks.spoken_language` に原稿の生成言語を記録（NULL は `ja` とみなす）し、
  `lecture_language` と不一致の音声は audio-status の ready に数えない（`stale_language`）。
  言語切替は音声生成モーダルで選択 →「原稿再生成 → 音声再生成」の自動チェーン
  （既存音声が無効になることを生成前に明示告知する）。
- **受講画面（`app.js`）**: レクチャーモード中は `#lecture-slide-stage` にスライド1枚
  表示（縦スクロールさせない。収まらない場合はフォント段階縮小 → 等比縮小で全文表示）。
  表示ソースは `segment.slides[].display_text` に一本化（`student_material` 全文表示・
  線形オートスクロール・キャプション領域・非表示ステージング `#lecture-content` は
  レクチャーモードから廃止）。◀▶ = スライド移動、音声 `ended` で自動送り。
  文ハイライトは表示中スライド本文への文字数比近似（`word_timestamps` は非スコープ）。
  音声なしスライドはタイマー送り（ja 300字/分・en 150wpm・最低3秒）+「音声未生成」表示。
- **原稿スタジオ（`admin.js`）**: displayView に `slides` プレビュー（受講画面と同一
  レンダラ・分割整合インジケータ・長さ警告・スライド単位試聴
  `GET /api/admin/chunks/{chunk_id}/lecture-audio`（`_require_teacher`・キャッシュ配信のみ））。
  音声生成はモーダルで言語選択。教員がプレビューで見た分割・聞いた音声がそのまま
  学習者に配信される（プレビューと配信のレンダラ・分割ロジックを共有すること）。
- **分割・readiness の正本は Python 側（2026-07 整理）**: スライド分割のプレビューは
  `POST /api/admin/lecture-studio/preview-split`（`_require_teacher`・DB 非変更）が
  `core/lecture.py::split_slides` をそのまま返す。admin.js の JS 並行実装（`lsSplitSlides`）は
  廃止済み — **クライアント側に分割ロジックを再実装しないこと**。音声準備完了の判定も
  `core/lecture.py::compute_material_audio_readiness()`（スライド単位 + 言語一致）が単一の
  正本で、`core/status/projector.py` と `routes/lecture.py::get_topic_audio_status` の両方が
  これを呼ぶ（G層 To-Do と UI ボタン活性の食い違いを構造的に防止）。
- **音声生成の準備確認フロー（Issue #491、`lecture_studio/scripts.py` + `admin-lecture-studio.js`）**:
  音声生成は「コースを選ぶ → 読み上げ可能を確認 → 言語を選ぶ → 生成」の状態起点操作にする。
  - **フロント**: 音声言語モーダル `#ls-audio-lang-modal` は `class="ls-settings-modal"`（`display:flex`）
    が `[hidden]` を上書きするため、`#ls-audio-lang-modal[hidden]{display:none!important}` を明示
    （でないとコース未選択でも開いたまま漏れる）。モーダルを開けるのは `lsCanGenerateAudio()` が
    真のときの `#ls-audio-all-btn` 押下時だけ（コース選択・タブ初期化・原稿一覧読込では開かない）。
    音声生成の有効化 = `lsCanGenerateAudio()`（コース選択 / lecture-scripts・コース構造の両ロード完了 /
    コース内容完了 / チャンク≥1 / **全チャンクに spoken_text（＝`status!=="ungenerated"`。API の
    `spoken_text` は display_text へフォールバックするため使わない）** / タスク非進行中）。未準備時は
    `lsAudioReadinessState()` で理由＋次操作を近傍表示。コース切替の開始時に前コースの
    chunks・構造・分析・ロード完了フラグをクリアし、遅延応答は courseId 不一致で破棄する。
  - **API**: `POST /api/admin/courses/{id}/lecture-audio/generate` は UI 非経由の呼び出しにも同じ
    前提を強制する。対象チャンクなし=422、通常経路（言語切替チェーンでない）で空 `spoken_text` の
    対象があれば不足件数付き 422。判定は DB 実値 `stored_spoken_text` を使う。言語切替チェーン
    （原稿再生成 → 音声生成）は原稿を作り直すため、この事前チェックを免除する。

### 画像読み取りパイプライン + 分野別ナレッジライブラリ（L層, migration 041/042）

PDF 内の画像（装置図・設計図等）を解析パイプラインに取り込み、分野別ナレッジライブラリを
参照して装置・パーツを候補抽出する層。正本は
`docs/features/image_pipeline_knowledge_library_design.md`。既存 agent は非改変
（`parser.py` の画像スキップ・FigureTableSemanticsAgent はそのまま）。

- **アップロードオプション**: `upload_material` / `reanalyze_document` に
  `analyze_images`（既定 false）。`document_analysis_runs.options JSONB`（migration 041）に
  run 単位で保存（`stage_outputs` への相乗り禁止）。
- **`figure_image_extraction`**（`core/document_pipeline/figure_images.py`、非LLM・**常時実行**、
  `document_structure` 直後）: 図領域は `figure_regions.py` が決める（2026-09-24 改訂・設計書 §17）—
  障害物（本文・見出し・番号付き式・他の caption・柱）を**組版と幾何から**判定し（reading order を
  使わない）、caption の上（空なら下）の障害物に挟まれた帯に掛かる**インクの連結成分**を集める。
  成分は帯の外へはみ出してよい（切り抜き境界の向こうへ連続する要素を取り込む）。「図 → 短い文字塊 →
  図」と連続していれば文字塊を障害物から外してやり直し、阻まれたままの辺は artifact の
  `quality[].truncated_edges` に残す。図領域の 90% 以上を1つの画像配置が覆うときだけ `embedded`、
  それ以外（ベクター図・部品画像入りの図）は `region_render`（どちらも配置を描き直す・180dpi 以上）。
  情報量（インク比・エッジ密度）の乏しい画像は図として提示しない（caption 付きは画像なしの failed 行、
  caption 無しは保存せず `skipped` に数える）。**caption 幅や reading order で図領域を決める実装に
  戻さない**（`extraction_method='embedded'|'region_render'`）。
  **2026-09-25 追補（設計書 §18・migration 087）**: 絵の無いものは行を作らない（`skipped` / `not_saved`
  に残す）。抽出が最後まで通ったら今回作られなかった前回までの行を `status='superseded'` にし（行は
  消さない）、図・画像一覧・検出要素・G層・二層説明の入力は `figure_images.is_listed_figure`
  （`status='extracted'`）だけを使う。**caption の位置の正本は PDF の文字層**
  （`figure_regions.anchor_caption`。構造化の頁・位置は当てにしない — GROBID 経路は頁違い・本文段落の
  誤認・bbox なしが起こる）。文書構造に無い caption は文字層から足す（`caption_block_id` なし）。MinIO `figure-images` バケット +
  `document_figures` テーブル（`UNIQUE(document_id, figure_key)` upsert）。caption 対応が
  取れない画像も `caption_block_id=NULL` で保持（P4）。図単位の失敗は `status='failed'` で
  非致命。**図中ラベル抽出（migration 051）**: 図領域内のテキストスパンを
  `page.get_text("words", clip=...)` で収集し、同一行・近接語をグルーピングして
  `document_figures.inner_labels JSONB`（`[{"text","bbox":[x0,y0,x1,y1]}]`、ページ座標系）に
  保存する（決定論・非LLM。caption ブロックと重なる語は除外。`f = 75 mm` 等の
  パラメータ表記も落とさない、P4）。ベクター描画の図（TikZ 等）でラベルが PDF テキスト層に
  埋まっているケース（装置模式図）のパーツ列挙グラウンディングに使う。
- **`figure_context.py`**（`core/document_pipeline/`、非LLM・決定論的）: 図ごとの文脈収集
  `collect_figure_context(structure, figure_row, inner_labels=...) -> FigureContext`。
  ① caption ブロックが属するセクションの本文 ② `Fig. 5.2` 型の参照メンション段落（±1ブロック、
  図番号は figure_label / figure_key から導出）③ `フル表記 (略語)` / `略語 (フル表記)` パターンの
  略語辞書（inner_labels の語で引けるものに絞る）を優先度順
  （略語定義 > caption 直近 > 参照段落 > セクション残り）に収集。上限は
  `APPARATUS_CONTEXT_MAX_ITEMS`（既定12）/ `APPARATUS_CONTEXT_MAX_CHARS`（既定6000）。
- **`apparatus_semantics`**（`src/episteme_graph/agents/apparatus_semantics/`、vision LLM、
  `figure_table_semantics` 直後・`analyze_images=true` のときのみ）: 画像 + caption + 近傍本文
  （`figure_context.py` の実収集結果。かつて `nearby_text=[]` 固定だったギャップは解消済み）
  + 図中ラベル + 略語辞書 + ライブラリ**凍結版**の retrieval（caption + 近傍本文 + 略語展開の
  テキスト embedding → pgvector top-k、既定5）を入力に、装置同定・パーツ分解を structured
  output で候補化。`ApparatusPart` は `label_ref`（図中ラベルへの参照、LLM出力・validator が
  inner_labels 実在を hard error 検査）/ `expanded_name` / `bbox` を持ち、**bbox と
  expanded_name は agent 側で label_ref → inner_labels / abbreviations の突合により決定論的に
  付与する（LLM 出力からは取らない）**。role は本文からの verbatim quote で裏付け、根拠のない
  役割は書かせない（見た目の推測は reason に留める）。図中ラベルは網羅を促すがパラメータ表記
  （`f = 75 mm`・`s-pol.` 等）はスキップ可、未カバーは warning で保持（P4）。出力は常に
  `review_status='review_required'` 系・`source_backed` を自動付与しない（確定は人間のみ）。
  off 時は `{"skipped_by_option": true}` を `stage_outputs` に正直に記録。ライブラリ 0 件でも
  単独動作（`match_status ∈ {novel, unknown}` に縮退）。参照版は
  `stage_outputs.referenced_library_versions` に記録。vision は `core/llm.py` の
  `generate_structured_with_images()`（v1 は OpenAI 経路のみ）。上限は
  `APPARATUS_MAX_IMAGES_PER_DOCUMENT`（既定20）/ `APPARATUS_MAX_CALLS_PER_DAY`（既定30）、
  超過分は `skipped_by_limit` で保持しステージは正常完了。
- **反復照合解析（#499, migration 054）**: apparatus_semantics は既定で one-shot ではなく
  **文脈仮説 → 独立画像観察 → 照合 → ギャップ駆動再スキャン → 決定論的収束判定** の状態機械
  （`apparatus_semantics/iterative.py::IterativeFigureAnalyzer`、正本は
  `docs/features/contextual_figure_analysis_iterative_verification.md` 末尾の実装記録）で動く。
  ①仮説はテキストのみ（画像を見せない）②観察は画像+inner_labels のみ（**caption・近傍本文を
  渡さない** — 確証バイアス遮断）③照合は画像を渡さないテキスト統合で、**parts は観察根拠
  （observation_refs / label_ref）必須**（validator `part_without_visual_support` = hard error。
  「文章にあるから画像で発見」を構造的に禁止）。text_only の期待要素は alignment item
  （`supported_by_both / visual_only / text_only / contradicted / unresolved`）として保持され
  parts に入らない。④再スキャン課題は `(target_item_ids, question)` で重複排除し無目的再実行を
  禁止（iteration の `executed_task_ids` 空は validator error）。非収束時は `review_questions` /
  `unresolved_conflicts` を必ず残して人間へ引き継ぐ（`convergence_status ∈ {converged,
  max_iterations_reached, no_progress, aborted_error, aborted_cost_limit, not_run}`）。段階失敗・
  コスト枯渇でも部分結果を `stage_failures` 付きで保持（P4）。結果は
  `document_figures.iterative_analysis JSONB`（migration 054、AI 提案層・再抽出でリセット・教員
  確定列なし）+ `stage_outputs._artifacts`（llm_calls/vision_calls/model/iteration差分の監査）。
  API 投影は `figure_presentation.iterative_analysis_payload()` が confidence 生値を除去し
  `confidence_label` のみ返す（W8）。reanalyze API は `unresolved_item_ids` で保存済み未解決
  項目を指定した再解析が可能（hint_text/focus_bbox を決定論合成し既存 guided 経路に乗せる）。
  設定: `APPARATUS_ANALYSIS_MODE`（`iterative`|`one_shot`、既定 iterative）/
  `APPARATUS_VERIFY_MAX_ITERATIONS`（既定3）/ `APPARATUS_REANALYZE_MAX_ITERATIONS`（既定1）。
  `APPARATUS_MAX_CALLS_PER_DAY` は vision 呼び出し数の意味のまま（orchestrator が日次残数を
  `IterativeConfig.vision_call_budget` として渡し、engine が図間で観察1回分を予約しつつ動的消費。
  同期再解析も日次残数を budget として渡し、完了後に実測 `vision_calls` を日次カウンタへ事後計上 —
  `CostGate.daily_remaining` / `count_extra_daily`）。
  `IterativeConfig` 未指定の agent は従来 one-shot（後方互換）。
- **component_type 語彙拡張**（migration 041）: `theory_components.component_type` CHECK に
  `apparatus` / `instrument` / `part` を追加。カートリッジ `component_types.json` にも同語彙。
  装置候補は ComponentAssembly 経由で `status='candidate'` の theory_components になる。
  **TheoryOperationGraph には組み込まない**（v1。式 backing が無いため）。
- **図⇄概念構造の接続（2026-07-18）**: 正本は `docs/features/figure_concept_linking_design.md`。
  ①claim ⇄ 図・表リンクの正本は `FigureRecord.linked_claim_ids` /
  `TableRecord.linked_claim_ids` の一箇所（`figure_table_semantics/crosslink.py` の
  mention ベースクロスリンク。**claim 側 `figure_ids` は artifact 冪等性のため populate
  しない** — `_link_figures_tables` は意図的に空のまま）。②orchestrator の
  `claim_link_index` は **block_id キー**（claim の `source_evidence_ids` → evidence の
  block_id join が主経路。rhetorical_role の span_id は block ごとに振り直され文書内で
  一意でないため、span map は一意対応時のみ使用）。③`persist_components` は agent 側
  `ComponentRecord.source_scope` を保持したうえで `document_id` / `legacy_ids` を上書き
  マージする（全上書きに戻さない — 装置候補の `figure_id` / `figure_key` が図単位対応の
  正本）。④W層 context lens は figure_id/figure_key で装置候補を図単位に絞り込み、
  linked claim との `evidence_claims` 交差で図→component 候補（inferred）と図→thesis を
  読み時導出する。
- **L層ライブラリ**（migration 042 `library_entries` / `library_entry_versions`、
  `backend/core/library/`（store/search/seed、FastAPI 非 import）+
  `backend/api/routes/library.py`（実パス `/api/admin/library/...`、`_require_teacher`））:
  分野（domain_key = cartridge_id 名前空間）ごとの教員共同財。atlas_skeletons パターン踏襲
  （draft 正本 + `revision` 楽観ロック（衝突 409）+ 凍結版履歴 + カートリッジ同梱
  `library/*.json` シードの冪等取込）。**パイプラインが読むのは凍結版のみ**（draft 不使用）。
  削除 API は無く `status='retired'` 遷移のみ（P4）。retired は retrieval に出ない。
- **昇格は人間の操作のみ**（LLM がライブラリへ書き込む経路を作らない）:
  — ただし**概念レジストリ（Phase 3, migration 082）はこの条項を「candidate 行はパイプラインが作る・可視化（凍結）は
  人間のみ」と読み替えて実装している**（`library_entries.review_status='candidate'` の行を `atlas_links` /
  `identity_candidates` が起こす）。**可視化の弁は `freeze_entry` の 409 ゲート**で、候補行はパイプライン retrieval にも
  学習者にも届かない。この読み替えの可否は**オーナー判断 O-6 として裁定待ち**（正本は
  `docs/features/concept_registry_design.md` 冒頭の判断表・§13.3）。裁定まで実装は現状維持。
  以下は装置候補経由の昇格（従来どおり人間の操作のみ）: 装置候補 /
  theory_components / 白紙の 3 経路 → 昇格モーダル（類似エントリ提示・統合可）。
  **例示画像は既定で含めない** — 含有は元 document 所有者のみが明示確認を経て実行
  （所有者以外は 403、fail-closed）。エントリ本文（テキスト）は教員全体に開示、
  画像は元 document の権限を継承。
- **図画像 API**: `GET /api/admin/documents/{id}/figures` / `GET .../figures/{fid}/image` —
  必ず `_ensure_document_viewable` を通す（権利 fail-closed）。figures 一覧は図の `bbox` /
  `inner_labels` と装置候補パーツの `label_ref` / `expanded_name` / `bbox` / `evidence_quote`
  も返し、管理UI（`admin.js` 図モーダル）が図画像上に bbox オーバーレイ（%座標 = ページ座標を
  図 bbox で正規化。region_render / embedded 両方式で同一変換）+ パーツ詳細を表示する。
  オーバーレイは閲覧・レビュー用で、確定操作は既存のライブラリ昇格導線のみ（candidate-only 原則）。
- **監査**: 作成・draft 更新・凍結・retire/restore・画像含有承認を `theory_review_events`
  `entity_type='library_entry'` に記録。
- **ガードレール**: `backend/tests/test_image_library_guardrails.py`（LLM 直接書込経路なし・
  review_required 徹底・画像既定非含有・配信 API の権限ゲート・行削除 API 不在・
  skipped_by_option 記録・core/library の FastAPI 非 import・retrieval が draft を読まない）。
- **非スコープ（v1）**: 学習者向け表示 / TheoryOperationGraph への装置ノード / CLIP 等の
  画像埋め込みモデル / グループ限定ライブラリ / vision 自動有効化 / table の画像解析。
- **図・画像の分類と「深く検討」UI 切替（#496, migration 052/053）**: vision 解析
  （apparatus_semantics の**同一コール**に相乗り・追加 LLM なし）が図を提示モードに分類する。
  語彙の正本は `src/episteme_graph/agents/figure_modes.py` の `FIGURE_MODES`
  （`functional_diagram`（機能構成図）/ `data_plot`（グラフ）/ `descriptive_image`
  （写真・解説画像）/ `mixed` / `unknown`）。vision 不在時は caption ヒューリスティック
  `infer_mode_from_text()` に縮退（判別不能は `unknown`）。保存先は `document_figures`:
  AI 候補 = `suggested_mode` / `mode_reason` / `analysis_profile JSONB`（052、再解析で置換可）、
  教員の分類オーバーライド = `reviewed_mode` / `mode_review_status(pending|reviewed)` /
  `mode_reviewed_by/at`（052）、教員確定の構造化解析 = `reviewed_analysis_mode` /
  `reviewed_analysis_profile` / `analysis_review_status` / `analysis_reviewed_by/at` /
  `analysis_review_source_annotation_id`（053。W層注釈 commit 由来・AI 再解析で消えない）。
  `effective_mode = reviewed_mode ?? suggested_mode` で、モード訂正後に対応解析が未確定なら
  旧モードの解析を新モードの顔で見せず空プロファイルに縮退（`analysis_source` を明示）。
  API は `routes/figure_presentation.py`（figures GET の正本 / `PATCH .../presentation-mode` /
  `POST .../reanalyze`＝候補注釈化。監査 `entity_type='figure_presentation'`）。UI は
  `deliberation.js`「深く検討」モーダルが `effective_mode` 別に解析ペインを切替
  （機能・ポート・接続 / 軸・系列・観察と解釈の分離 / 被写体・領域・教示ポイント / パネル別）。
  分類・解析とも教員の確定操作なしに reviewed にならない（candidate-only 原則を継承）。
  詳細は `docs/features/image_pipeline_knowledge_library_design.md` §15。
- **retired エントリは読み取り専用（2026-07-17 確定）**: retired の draft 編集・凍結は 409。
  変更は `restore` で active に戻してから（同設計書 §16）。

### LLM トークン使用量推計（U層, migration 043）

全 LLM 呼び出し（agent 群は `ProviderJSONLLMClient` 経由で `core.llm` に集約済み）の
トークン消費を記録・推計する観測レイヤー。正本は `docs/features/llm_usage_metering_design.md`。
呼び出し側のコードは変更せず、フックは `core/llm.py`（+ `core/tts.py`）に一元化する。

- **不変条項**: U1 実測優先・推計は正直に（`usage_source ∈ {reported, estimated_tokenizer,
  estimated_heuristic}` を分離集計、混ぜた単一数値を見せない）/ U2 呼び出しを止めない
  （記録は bounded buffer + flusher thread、`record()` は例外を漏らさない）/ U3 計測点は
  `core/llm.py` に一元化（帰属は contextvars）/ U4 A層非改変 / U5 数値は SYSTEM_ADMIN のみ
  （事前見積りのみ TEACHER・レンジ表示）/ U6 削除 API を作らない（append-only）/
  U7 料金をハードコードしない（価格表は `LLM_PRICE_TABLE_PATH` の JSON、無ければ cost=null）/
  U8 バッファ溢れ（dropped_events）を隠さない。
- **実装**: `backend/core/llm_usage/`（schema / context / estimator / recorder / observe /
  pricing / metrics。FastAPI 非 import）+ migration 043 `llm_usage_events`（FK なし・金額列
  なし）+ `backend/api/routes/llm_usage.py`。
- **帰属**: `usage_context(feature=..., user_id=..., document_id=..., run_id=...)` を
  orchestrator / chat / 各 worker がセット。未設定は `feature='unattributed'` で記録
  （記録自体は fail-open、消費量を落とさない）。feature 語彙は `pipeline:{stage}` /
  `learning:chat` / `admin:course_builder` 等（正本は `llm_usage/schema.py`）。
- **推計**: reported が無いときのみ。tiktoken は optional、フォールバックは
  `ceil(CJK×1.0 + その他/4)` ±40% レンジ。vision は寸法既知なら `85+170×tiles`、
  不明なら 765/枚。structured output は schema JSON も入力に算入。
- **API**: `GET /api/admin/llm-usage/metrics`（SYSTEM_ADMIN、reported/estimated 分離 +
  dropped_events + cost_usd）/ `GET /api/admin/llm-usage/estimate/documents/{id}`
  （TEACHER・`_ensure_document_viewable`・レンジのみ・金額なし）。
- **既存の回数上限（`*_MAX_CALLS_PER_*`）は変更しない**。enforcement・ストリーミング
  usage・学習者向け表示は非スコープ。
- **ガードレール**: `backend/tests/test_llm_usage_guardrails.py`（recorder 非漏洩・
  FastAPI 非 import・削除 API 不在・権限 fail-closed・分離集計・レンジのみ・
  価格ハードコード検出・学習者 API 非漏洩・estimator 決定性）。

### 場面別 LLM モデル選択（M層, migration 061）

各 LLM 使用場面（scene）のモデルを UI から実モデル名で選べる層。正本は
`docs/features/llm_model_selection_design.md`（不変条項 M1〜M10）。

- **モデル決定の正本は `core/llm_policy.py`**（FastAPI 非 import）。U層 `usage_context` の
  feature 文字列を scene キーに再利用し、`core/llm.py` の `generate_text` /
  `generate_text_with_structured_output` / `generate_structured_with_images` /
  `generate_conversation_turn` が `model=None` のときのみ入口で1回解決する。
  **「env を読んでモデルを決める」処理を他所に新規に書かない（M1）**。既存の
  `core/llm_worker/client.py::resolve_model` は `llm_policy.resolve_for_setting` への
  委譲（外部シグネチャ不変）。
- **解決順序**: 呼び出し引数 > 実行時 override（contextvar `model_override`、スレッドを
  またがない）> user 行 > system 行（`llm_model_policies`, migration 061）> 既存
  `*_LLM_MODEL` env > tier 既定。**モデル選択はユーザーごとに保存される**
  （`scope='user'` + user_id。教員 A の選択は B に影響しない）。起動時に env →
  `scope='system'` 行を冪等シード取込（既存 DB 行は上書きしない。以降 DB が勝つ）。
  DB 実装は `core/llm_policy_store.py`（fail-open・20秒 TTL キャッシュ・書き込み後
  `invalidate()`）。
- **カタログ**: 選択肢は `LLM_MODEL_CATALOG_PATH`（既定同梱 `backend/config/llm_models.json`）
  のホワイトリストのみ。provider / capability（vision）で絞り fail-closed（M4/M5）。
  embedding モデルは選択対象外（pgvector 次元と結合）。
  `deliberation:figure_reanalysis` は実体が apparatus vision エンジンのため scene は
  `pipeline.vision` / env は `apparatus_llm_model`（非 vision モデルへ落とさない）。
- **API**（`routes/llm_models.py`、`/api/admin/llm-models/...`）: `GET /catalog?scene=`
  （TEACHER・本人にとっての実効モデル + 選択肢）/ `GET|PUT|DELETE /policies/{scene_key}`
  （SYSTEM_ADMIN・システム既定）/ `PUT|DELETE /my-policies/{scene_key}`（TEACHER・
  user_id は認証ユーザー固定）。検証はサーバ側 fail-closed（カタログ外・capability 不足・
  未知 scene は 422）。監査は `AUDIT_ENTITY_LLM_MODEL_POLICY`。
- **Phase 4（ステージ別指定、実装済み）**:
  `GET /pipeline-stages`（TEACHER）— `orchestrator.PIPELINE_STAGES` の順序で
  `orchestrator.LLM_STAGE_NAMES`（旧 `_LLM_STAGE_NAMES` を公開昇格。2026-08-14 以降は
  `_PIPELINE_STEPS` 各行の `model_policy=True` 宣言からの**導出値** — 意味論は
  「M層のステージ別選択・`_stage_models` 記録の対象」であって「LLM を呼ぶ事実」ではない。
  事実の集合は `LLM_CALLING_STAGE_NAMES`（13件。差集合は component_graph のみ＝意図的除外）、
  vision は `VISION_STAGE_NAMES`。整合は `test_pipeline_stage_registry.py` が固定）と交差した
  LLM ステージのみ一覧し、各ステージの `feature`（`pipeline:<stage>`）/ `label`
  （`llm_policy.PIPELINE_STAGE_LABELS`、orchestrator 非 import で llm_policy 側に
  静的定義・キー集合の相互整合はテストで固定）/ `vision`（`apparatus_semantics` のみ
  true）/ `effective`（本人にとっての実効モデル）を返す。`GET /policies` の
  システム既定一覧は各行に `is_feature_level`（scene_key が `SCENES` に無い =
  `pipeline:<stage>` 等のステージ別上書き行）と `label` を付与し、UI がステージ別の
  指定（§6.6）をシステム既定の表と区別して描画できるようにする。フロント
  （`admin-llm-models.js`）: 教材管理の変更パネルに既定で閉じた「▸ ステージ別に指定する
  （詳細）」（各行 = ラベル + select、先頭は `継承（実効モデル）`。vision ステージは
  vision 対応 options のみ。**選択は run-only** — `getUploadModels` の
  `pipeline:<stage>` キーに合流するだけで user 既定としては保存しない）。再解析モーダルは
  ステージ別指定の事実文表示のみ（編集はアップロード時 —
  `getReanalyzeModels` は backend が `options.models` を全置換するため前回の
  `pipeline:<stage>` キーを引き継いで送る）。運用タブは feature 行が1件以上あるときだけ
  「▸ ステージ別の指定（N件）」を表示（変更/解除は既存の confirm 経路を再利用 +
  ステージ追加導線）。
- **解析 run 単位の指定**: `POST /materials/upload` の `models`（JSON 文字列）/
  reanalyze body `models` → `document_analysis_runs.options.models`（キーは `pipeline` /
  `pipeline.vision` / `pipeline:<stage>`。前回 run から自動継承）。orchestrator は
  `_PIPELINE_STEPS` ループ1箇所で stage ごとに `model_override` を張り
  （`apparatus_semantics` は `pipeline.vision` キーのみ参照 — 汎用 text 指定を vision に
  流さない）、実行したLLMステージの使用モデルを `stage_outputs._stage_models` に記録する
  （M7。resume 再利用ステージは前回値を保持、skip は記録しない）。
- **UI**: 教材管理 = アップロードゾーン直下の1行サマリ `解析モデル: gpt-5.2（システム既定）
  [変更]`（既定入り・必須入力にしない。確定は本人の user 既定として保存）。再解析モーダル =
  前回値継承表示。運用タブ「AIモデル」（SYSTEM_ADMIN のみ、システム既定の表 + 事実文
  confirm）。実装は `admin-llm-models.js`（ES5・`window.AdminLlmModels`）。
  **表示は実モデル名のみ — tier 名（fast/standard/deep/analysis）を UI に出さない（M3）。
  学生にはモデル名自体を出さない（M9）。教員に金額を出さない（M8）**。
- **Phase 3（チャット型・単発操作のチップ、実装済み）**: 共通部品は
  `AdminLlmModels.createModelChip(opts)`（scene 別カタログキャッシュ・「既定に戻す」項目・
  catalog 不在時は表示のみの fail-closed）。配置と受け口:
  ①コースビルダーチャット（`.cb-chat-header`、body `model`、in-memory セッション保持・
  モデル変更時に表示専用の事実文区切りを挿入）②原稿スタジオの AI 書き換えモーダル
  （chunk rewrite / topic draft rewrite の body `model`）③コース管理の所有行「AIモデル」
  モーダル = 受講チャットのコース単位上書き（`PUT /api/learning/courses/{id}` の
  `llm_models: {learning_chat}`。v1 は learning_chat のみ・事実文 confirm。現在値は
  `GET /api/admin/courses` の `llm_models` 投影から読む — 学習者向け DTO には出さない）
  ④地図骨格 generate（body `model`）⑤W層対話（`deliberation.js`、figure 要素は
  `deliberation:vision` で vision 検証）。**受講チャットの実行時解決は必ず live（HEAD）の
  course 行から読む**（`services.get_course_live_llm_models`。版ピン中の学習者にも所有者の
  現在の設定を適用 — モデルは運用パラメータで学習内容ではない）。共通検証は
  `llm_policy.validate_model_for_scene(scene_key, model)`（fail-closed の単一正本）。
- **ガードレール**: `test_llm_model_policy_guardrails.py`（FastAPI 非 import・tier 名非表示・
  金額非表示・KNOWN_FEATURES 全解決・ユーザー分離・llm_usage_events 非接触・fail-open・
  llm_policy が orchestrator を import しないこと）+
  `test_llm_policy{,_store}.py` / `test_llm_model_policy_api.py` /
  `test_pipeline_model_override.py` / `test_llm_models_ui_static.py` /
  `test_llm_model_phase4.py`（pipeline-stages の順序・vision フラグ・実効モデル、
  `PIPELINE_STAGE_LABELS` と `LLM_STAGE_NAMES` の相互整合、policies 一覧の
  `is_feature_level`/`label`、feature キー単位の vision fail-closed 検証）。
- **非スコープ（v1）**: 学習者向け表示 / embedding 切替 / グループ scope / 自動フォール
  バック / コスト上限との連動（`*_MAX_CALLS_*` は不変, M10）/ ステージ別選択の
  ユーザー既定保存（ステージ別はアップロードパネルでは run-only。永続化はシステム既定
  =運用タブ or API の `pipeline:<stage>` キーのみ）。

### 質問の出所分類（教材/別の資料/モデル生成）

学習チャットの「教材に沿って質問」「自由に質問・探索」ボタンは廃止し「質問」1つに
統合済み（`intent_mode` の on_path/explore 自体は寄り道復帰導線のため内部的に残り、
単一ボタンは Enter キーと同じ判定＝寄り道中なら explore、そうでなければ on_path で送る）。
代わりに **回答が何に基づくか**（`content_grounding`: `course_material` | `other_material` |
`model_generated`）を RAG 実行後に判定し、回答バブルと出典タブに提示する。
`tier`（教員承認状況）とは別軸: `origin` はチャンクの `material_id` がそのコースの
`sources[].material_id` に含まれるか（教材）否か（別の資料）で決め、`cited_sources` が
完全に空なら `model_generated`。判定は `search_chunks_with_metadata` が返す
`material_id` を使うため、この関数のクエリを変更する際は `material_id` の SELECT を
落とさないこと。
第 17 周（2026-10-01）: 表示中トピックの出典チャンク（`material_chunk_ids`）も `[出典N]（表示中の教材の出典）` として登録し
（`_topic_source_rows`・可視性は `get_chunks_for_prompt` で強制・最大3件）、式の印字番号と AI復元の印を文脈に1行で添える
（`core/formula_facts.py`・IK-0577）。答え方のメタ語（一言・根拠・短く…）は内容語に数えない。

### component 根拠カードの引用チップ化 + コーススコープ component 文脈API（2026-07-21）

学習UI教材内の `![[component:id]]` / `![[claim:id]]` はブロックカードではなく
**インラインチップ（⚓）+ クリック展開**で描画する（equation / figure / source のみ
ブロックカード維持）。正本は `docs/features/component_evidence_redesign.md`（§8 に実装記録）。
role/confidence（`_best_mapping` の照合来歴 `exact_title|title_similarity|none`）は
**学習UIに一切出さない** — admin 原稿スタジオのみ日本語ラベル（「根拠 / 対応付け:
タイトル類似」）で表示する。

- **Phase 1（snapshot 投影・freeze で固定）**: `_content_blocks` の components 投影は
  従来4フィールド + `narrative_role`（`_artifacts.narrative_annotator` を agent 側
  component_id で join）/ `document_id` / `preconditions・inputs・outputs・cautions`
  （text 付き）/ `dependencies`（reason 付き）/ `equations`（役割分類 input/intermediate/
  output/constraint/definition/linked）/ `claims`。`build_topic_evidence_items` の
  component item は **title=label（summary 流用禁止）** + rich 投影 `supports` をマージ
  （旧投影データは劣化許容）。
- **Phase 2/3（文脈API）**: `GET /api/learning/courses/{course_id}/components/{component_id}/context`
  （`backend/core/component_context.py`、FastAPI 非import）。図配信 Phase 4 と同型の
  fail-closed（受講ゲート + document スコープを SQL 内 `ANY(:doc_ids)` で強制 + 404 統一）。
  component_id は DB UUID / agent ID（`source_scope.legacy_ids`）両対応。DTO =
  `instance`（component / in_paper（narrative_role 優先順: graph_json["narrative"] →
  `thesis_context.role_in_thesis` → teaching_takeaway → summary。teaching_takeaway は
  DB 列に無いため component_assembly artifact 併読）/ supports / explanation（C層
  teacher_approved のみ・route 側でマージ）/ provenance="course_freeze"）+
  `shared_part`（confirmed identity link + active L層エントリが揃う場合のみ・無ければ
  null で枠ごと非表示）+ `graph`（W層 context_lens の 1-hop を candidate 除外で射影・
  失敗時 null 縮退。フロントは SVG 表示 + component ノードクリックで再フェッチ=「旅」）。
  confidence キーは再帰除去（W8 相当）。
- **トピック優先解決（2026-09-30）**: 式 ⚓ などの要素文脈は表示中トピックの論文で優先解決し、複数の論文に当たれば未解決にする
  （IK-0553）。component 文脈の依存先は同一論文の live component に解決して辿れる項目にする（IK-0554）。
  **2026-09-30 以降この優先は焦点論文（下記「焦点論文」節・`core/focus_document.py`）に一本化** — 部品本体の
  解決もコース横断 `LIMIT 1` をやめ、焦点の論文 → スコープ内で一意 → それ以外は未解決（FD4）。
- **主張の宛先（2026-10-01）**: 新しい freeze は `![[claim:…]]` を論文内で一意な形（DB UUID → `{block_id}:{agent_claim_id}`）で書き
  （`course_content_builder.assign_claim_addresses`）、`element_context._resolve_claim` は UUID / block 付き / 素の番号の順に狭める。素の番号が論文内で曖昧なら事実文（`ambiguous_claim_number`）。教材の document は常に `document_id`（UUID）で渡し、両形の突き合わせは `_resolve_document` / `core/document_refs.py` だけ（IK-0550）。
- **ガバナンス**: コース公開（freeze）= ソース文書内 1-hop 近傍の露出承認（設計書 §6）。
- ガードレール: `test_component_context_{core,api}.py` /
  `test_component_evidence_chips_ui_static.py` / `test_component_evidence_admin_ui_static.py`。

### カジュアル対話モード + ハンズフリー音声会話（B層）

学習チャットに「気軽に話せる先生」モード（`intent_mode='casual'`）を追加。
雑談拒否（CHIT_CHAT ルート）・前提知識ゲート・誤解検出をバイパスし、短い会話調
（音声向け・箇条書き/ドリルダウンマーカーなし）で応答する。**根拠の一線は維持**:
RAG 検索・tier 集約・OutOfSourceGuard の system 注入はそのまま
（可視の注意書きプレフィックスのみ casual では省略、tier はレスポンスで返す）。
interest_traces 記録と tension プレフィルタも通常どおり効く（payload に `casual: true`）。

**音声 API**（`backend/api/routes/learning.py`）:
- `POST /api/learning/voice/transcribe` — multipart 音声 → `core.llm.transcribe_audio()`
  （OpenAI Whisper 系、`LLM_TRANSCRIBE_MODEL` 既定 `whisper-1`。openai プロバイダのみ）
- `POST /api/learning/voice/speak` — `{text}` → `core.tts.generate_tts_audio()` で MP3(base64)。
  読み上げ前に LaTeX・markdown 記号・出典マーカーを除去（`_spoken_text_for_voice`）

**フロント**（`app.js`）: 通常学習画面の入力欄に 🤖 ボタン。押すとハンズフリーモード:
MediaRecorder + WebAudio 無音検知（発話後 ~1.4 秒の沈黙）で区切って自動送信 →
casual チャット → 応答を TTS 再生（再生中はマイク停止）→ 再生終了で聞き取り再開。
応答の第1根拠チャンク（`sources[0].chunk_id`）を `/source-chunk/` から取得し
ボイスパネルに教材表示する。

### 「論文と話す」ディスカッションモード（discuss, B層, migration 不要, 2026-07-25）

学習チャットの4値目 `intent_mode='discuss'`。コース教材を順にたどらず、ソース論文全体＋
周辺資料と最初から議論できる係留付きディスカッションモード。正本は
`docs/features/discussion_mode_design.md`（不変条項 DM1〜DM8。Phase 0〜2 実装済み、
Phase 3=document 直付け入口は v2 として未着手 — 着手時は専用設計文書を切る。設計書の
「migration 058 想定」は help_kb が 058/059 を消費済み・観測基盤が 060 を消費のため実際は 061〜。
Phase 3 着手判断の実測ゲートは discuss 観測基盤
（`docs/features/discuss_observation_design.md`、migration 060 `discuss_metric_events`・
DO1〜DO6: 本文非含有/仮名化/学習者に数値非表示/削除APIなし/参考目安は自動ゲートにしない/
計測失敗でUXを止めない。`GET /api/admin/discuss/observation-status`・
`GET /api/admin/discuss/observation-dump`（tar.gz|zip・監査 entity_type='discuss_observation'）・
`POST /api/learning/discuss/metric-events`、core は `backend/core/discuss/observation.py`）が担う）。

- **Phase 0（可視性フィルタ、discuss と独立の先行バグ修正）**:
  `search_chunks_with_metadata` は**必須キーワード引数** `allowed_document_ids` で可視性を
  強制する（`None` はテスト・本番未接続コード専用、空集合は SQL 非発行で `[]` の fail-closed。
  `material_id` の SELECT は grounding 判定の生命線なので落とさない）。可視集合の正本は
  `services.list_visible_document_ids(user_id)` — document 直接可視（所有/public/group/
  object_group_permissions）**∪ アクセス可能コース（所有/公開テンプレート/グループ/受講中）の
  sources 由来 document**。コース経由開示を含むのは、受講コースの sources（教員 private が多い）
  を RAG できないと既存学習体験が壊れるため。コース sources→document 解決の正本は
  `services.list_course_source_document_ids(course_data)`（lecture.py の旧ヘルパーは委譲済み）。
  **チャンク直読み API も fail-closed**（2026-07-25 レビュー修正）: いずれも
  `allowed_document_ids`（必須キーワード引数・空集合は SQL 非発行）で SQL 内強制する。
  検索経路だけ塞いで直読み経路を残さない。ただし `GET .../source-chunk/{chunk_id}` の
  スコープは**全域可視集合ではなく URL の course の sources**（P0 オブジェクトスコープ
  是正、2026-08-11）: `get_accessible_course_data` → `list_course_source_document_ids`
  → `get_chunk_passage(chunk_id, allowed_document_ids=...)`。`list_visible_document_ids`
  に戻すと、そのコースに紐づかない別コース・public 文書のチャンクが読めてしまう
  （積集合も取らない — コースへの正規アクセスが source 文書の開示根拠）。副作用として
  コース sources 外の引用（`other_material` grounding・discuss `all_visible`）の出典
  ポップアップは 404 に縮退する（フロントは事実文表示で degrade）。claim-refs は従来どおり
  「コース sources ∪ 本人可視 document」の複合判定（`get_chunk_claim_refs(..., user_id=)`）。
- **Phase 1（v1 最小: migration 0・新テーブル 0・新エンドポイント 0）**: casual と同型の
  バイパス4点（意図分類 / 前提知識ゲート / detour 化 / U層タグ `learning:chat_discuss`）。
  usage_help pre-route → casual → discuss の判定順を崩さない。会話は予約疑似トピック
  `_discussion`（`DISCUSSION_TOPIC_ID`、表示・プロンプト・痕跡 context_label は
  `DISCUSSION_TOPIC_LABEL="論文との議論"` へ1箇所で変換）。応答は casual と違い
  **学術ディスカッション調**（`_get_discuss_system_prompt`: 即答・出し惜しみ禁止 +
  **生成プロンプト構造的必須**（応答末尾に言い換え/予測/自己説明の誘い or why/how/what-if
  問い返しを必ず1つ — DM4））。**対話進行は歩調合わせ型（2026-07-31、正本は
  `docs/features/discuss_dialogue_alignment_design.md` DA1〜DA6）**: 発話タイプ別 move
  （質問=即答維持 / 解釈表明=revoice（言い直し＋確認）→ギャップ提示→学習者が検討箇所を選ぶ /
  詰まり=一点だけの足場かけ）+ マクロ3局面（係留→ギャップの地図→共同検討）+ 末尾必須問いの
  uptake 化（学習者の直前の発話を引用・組み込み、汎用文禁止）。局面状態はサーバに持たない
  （プロンプト自己管理・migration 0）。スコープ2段 `LearningChatRequest.discuss_scope`
  （`course_sources` 既定 / `all_visible`、不正値 422）。該当チャンクゼロでも他スコープへ
  **無断フォールバックしない**（DM1。事実文の context_block に置換）。out_of_source_notice は
  casual と違い discuss では維持（DM1 の明示）。痕跡 payload に `entry_mode: 'discuss'`。
  tension prefilter / structure_anchor / 書き直し・削除は無変更で効く。コスト上限は既存
  `LEARNING_CHAT_MAX_CALLS_PER_DAY`（専用上限は U層実測後に判断 — 裁定 #9）。
- **Phase 2（開幕・着地、非LLM）**: `GET /api/learning/courses/{course_id}/discuss/opening`
  （`backend/core/discuss/`、FastAPI 非 import・読み取り専用・LLM 0回・confidence 等の
  生数値非漏洩）— thesis_reconstruction artifact（`document_run_artifacts`）+
  `theory_component_graphs` main 層バックボーン + 「最も脆い一手」（`compile_open_assumptions`
  + review_required ノードの事実文）を投影。着地画面はフロントの既存 API 束ね
  （tension/anchors digest の confirm/dismiss + 再構成プローブ「あれば1問」=
  `reconstruction/next` の未知 topic コース全体フォールバック挙動を `_discussion` で流用 +
  「このトピックで続きを学ぶ」情報的提示）。トリガー = 明示終了 / トピック切替 /
  無活動15分（ポーリング禁止）。着地の帰属カードは anchors/digest の
  `anchor_label` / `doubt_type_label` を必ず提示する（質問文だけの echo に戻さない —
  confirm の実体は「理解を残す」ではなく帰属の確定。app.js の `renderAnchorDigestCard`
  と同型、様相の訂正チップ付き）。加えて着地画面先頭の「今日の理解を自分の言葉で」
  （`POST /api/learning/courses/{course_id}/discuss/reflection`、非LLM・migration 不要）が
  本人の記述を `kind='tension'` / `status='articulated'` の痕跡として直接記録する
  （`services.record_learner_articulated_tension`。候補 candidate を経由しない = LLM 非関与、
  `articulated` は `TENSION_OWNED_STATUSES` なのでそのまま「わたしの地図」に載る）。
  観測イベントは `landing_reflection_saved`（候補の `landing_confirmed` と合算しない）。
  設計記録は設計書 §9.6。
- **フロント**（`app.js` + `discuss.js`（`window.Discuss`、reconstruction.js と同型の後付け
  パターン））: サイドバー最上部の**二枚看板**（「順番に学ぶ」/「この論文と議論する」を等重表示。
  現アプリにコース着地画面が無いため設計書 §3.2 の想定をサイドバー常設ブロックに軌道修正、
  既存の先頭トピック自動選択は不変）・スコープトグル（※「もっと自由に話す」常設リンクは
  二枚看板と重複のため削除済み — app.js §3.5 コメント参照）・
  モードバー「論文と議論中」（中立色）・応答後の分岐チップ（深掘り/横展開）。
  **discuss UI 文言に「寄り道」を使わない**（DM5。explore の内部語彙・既存 UI は不変）。
- **ガードレール**: `test_discuss_guardrails.py` / `test_discuss_mode.py` /
  `test_discuss_opening.py` / `test_search_visibility.py` / `test_discuss_ui_static.py` /
  `test_discuss_phase2_ui_static.py`（可視性 fail-closed・無断フォールバック禁止・
  生成プロンプト必須要素・数値非表示・`_discussion` 痕跡動作・U層タグ分離・k=3 正本）。

### 応答の骨格（Dialogue Response Shape, migration なし, 2026-09-30）

学習チャット RAG 応答の**区画**（答え → 確認 → 問い返し 1 つ → 前提の逆質問）を生成後にサーバが組み立てる層。
正本は `docs/features/dialogue_response_shape_design.md`（RS1〜RS5・課題 IK-0548 / IK-0575 / IK-0576）。

- **RS1 先に答える / RS2 確認は後ろ・1 往復に 1 つまで**（前提の逆質問か鏡があれば `anchor_confirm` を出さない）/
  **RS3 問い返しは 1 つまで**（末尾に連なる問いは最後の 1 つだけ・確認のあるターンは問い返しなし・本文が問いだけなら
  組み替えない）/ **RS4 鏡は核心語のみ**（同意・挨拶・前置きは映さない・核心語が残らなければ鏡を出さない）/
  **RS5 保存文の形は不変**（本文 → `\n\n---\n\n` + `PREREQUISITE_GATE_ANSWERED_MARKER` + 逆質問。履歴の判定器 4 本が依存）。
- 正本は `backend/core/dialogue_shape.py`（純関数・FastAPI / LLM 非 import。`assemble` / `render_answer_text` /
  `split_closing_question` / `mirror_core` / `shape_dto` / `previous_correction_fact`）。`_learning_chat_core` は
  `assemble` を `persist_chat_history` の前で 1 回だけ呼び、鏡は既存 `extract_mirror` の直後に `mirror_core`（冪等）。
- DTO `LearningChatResponse.shape = {closing_question, has_gate, mirror_kept}`（数値なし）。フロントは `renderAiContent` が
  末尾の問い返しを `.closing-question` の独立段落に切り分ける。ストリーミングは `final` が区画済み本文で置き換える。
- IK-0576: 直前の assistant 往復の訂正文（逐語・200 字）を `[前の往復での訂正]` として system 末尾に持ち越し、
  撤回するなら撤回と明示させる（`_anchor_ladder_hint` の直後。casual / elicit では持ち越さない）。
- **応答の順序・問いの数・鏡の範囲を新しい固定文の継ぎ足しで制御しない — `core/dialogue_shape.py` を通す**。
  プロンプトは区画の中身を埋めるだけ（discuss ルール 2 の核心語の 1 文・ルール 6 の「問いは 1 つ」の 1 文は同じことを言う補助）。
- **詰まりの区画（第 17 周）**: 「わからない」とだけ返した往復（`is_stuck_reply`・casual / discuss / 楽屋を除く）は
  `assemble(stuck=True)` が足場 1 つ（3 文まで）・問い返しなしにし、前提の逆質問は次の往復へ回す（提示の記帳もしない）。
  RS3 の問いの検出は「か。」で終わる日本語の問いも拾う（`test_dialogue_shape_stuck.py`）。
- ガードレール: `test_dialogue_shape_{core,guardrails,route}.py`。

### discuss 開幕素材のオーサリング（投影是正 + AI生成 + 教員添削, migration 062, 2026-07-30）

discuss 開幕画面の情報を「主語で分けて全部出す」層。正本は
`docs/features/discuss_opening_authoring_design.md`（OA1〜OA8。§12 に実装記録）。

- **Phase 0 投影の是正（非LLM）**: `core/discuss/opening.py` が thesis artifact の
  `central_question` / `central_thesis.text` / `alternative_theses`（出所ラベル
  「AI が提示した別の定式化（出典との対応は未確認）」付き）/ `support_structure[].text` を
  投影（**`paper_goal` の正本は paper_skeleton artifact** — 同一 artifacts dict から併読）。
  `fragile_points[].subject`（`paper`|`system`）で主語を構造化し、`discuss.js` が
  「この論文が確かめていないこと」（論文）と「まだ確認できていないところ」（システム。
  内部用語は平易化）の2区画に分離。少数を一等地・残りは「くわしく見る」details（OA7）。
- **Phase 0b course_focus**: 教員の「このコースで議論したいこと」＝
  `learning_courses.data.course_focus`（読みは `core.course_data.course_focus()`、保存は
  `PUT /api/learning/courses/{id}`・600字上限・空で解除。admin コース管理「議論テーマ」
  モーダル）。開幕画面の先頭に表示（AI 生成なし）。
- **Phase 1 生成ステージ `discuss_opening`**: `src/episteme_graph/agents/discuss_opening/`
  （llm_worker 8系統目アダプタ・1 document = 1 コール）。contextual_explanation 後・
  course_mapping 前に `_PIPELINE_STEPS` 登録。入力は解決済みテキスト（D層未検証前提 +
  derivation operation 列 + thesis 合成文）、出力は「議論のきっかけ」（立場を求める問い）。
  素材が無ければ **LLM を呼ばず** `skipped_reason` 記録（根拠の無い火種を創作しない）。
  validator は evidence_quote の **verbatim 包含**（捏造ガード）+ D層 denylist を hard error。
  設定: `DISCUSS_OPENING_MAX_ITEMS_PER_DOCUMENT`(4) / `DISCUSS_OPENING_MAX_CALLS_PER_DAY`(20) /
  `DISCUSS_OPENING_LANGUAGE`(ja) / `DISCUSS_OPENING_LLM_MODEL`（fast。scene は
  `pipeline:discuss_opening`）。
- **格納庫は element_explanations に相乗り（migration 062）**: element_type CHECK に
  `'document'`（element_id=document_id）、`role TEXT`（CHECK: NULL or `'discussion_seed'`。
  §4.2 thesis_restatement は v1 見送り）。行は `kind='contextual'` / `status='candidate'`、
  evidence に `source_fingerprint`（正本 `core/discuss/authoring.py::compute_source_fingerprint`
  = central_question + central_thesis_text + claim id 集合の決定論 sha256）。再解析は
  candidate のみ superseded・approved 不変（#496 と同じ原則）。
- **レビュー導線**: 既存説明レビューキュー（`deliberation.js`）先頭に独立グループ
  「この論文の議論のきっかけ」（深く検討なし・インライン編集=既存 PATCH の履歴保持経路・
  一括承認対応）。一覧 API が `role` と鮮度 `stale`/`stale_notice`（指紋不一致・fail-open・
  **approved も対象だが status は変えない**）を付与。G層 `course.discuss_opening_unreviewed`
  （recommended、capability `course.discuss_opening_review`）は**全却下 document を再点灯させない**
  （dismissed>0 かつ approved==0 の履歴導出・新列なし）。
- **配信（OA2/OA4/OA6）**: `build_opening` が approved のみを
  `documents[].discussion_seeds[{body, evidence_quote, authored, authored_by_label}]` で配信
  （承認ゼロならキー自体を足さず Phase 0 DTO と完全一致。created_at 降順・上限4。署名行は
  サーバ側定数）。`available` 判定は不変。`GET /discuss/opening` は LLM 0回のまま（OA3）。
- **ガードレール**: `test_discuss_opening_projection.py` /
  `test_discuss_opening_authoring_guardrails.py` / `test_discuss_opening_stage.py` +
  `test_next_steps_guardrails.py`（全却下抑止）+ `test_element_explanation_review_ui_static.py`。

### 学習チャットの入口統合（様相はサーバが読む, migration なし, 2026-09-12）

学習者に「どう話すか」を UI 語彙（`intent_mode` の on_path/explore/casual/discuss）で先に
選ばせるのをやめ、**入口を 1 つにして様相（会話の調子）を当該発話からサーバが読む**層。
正本は `docs/features/learning_chat_entry_unification_design.md`（LC1〜LC8・§13 実装記録。
AI アシスタント UX 3段ロードマップ `docs/architecture/assistant_ux_roadmap_2026-09-12.md` の
Phase 1。Phase 2 = 構造 grounding（SA層 §11）/ Phase 3 = ストリーミングの 3-a も
2026-09-12 実装済み）。

- **不変条項の要点**: LC1 **推定してよいのは「様相」だけ**（`discuss_scope` / `cycle_mode` /
  `backstage` / `check_scaffold` はサーバが推定で切り替えない — DM1 / UC1 / SD4）/ LC2 明示は
  常に推定に勝つ / LC3 HELP pre-route は非LLM・最前段のまま（推定器はその後）/ LC4 推定の
  入力は**当該発話 + 画面の明示状態だけ**・セッションを跨がない（UC5 沈黙適応との線引き
  4条件は恒久条項）/ LC5 **LLM 呼び出しを増やさない**（非LLM 一次判定でむしろ減らし、失敗は
  tutor へ縮退）/ LC6 推定した事実は記録し本人に見せ 1 タップで訂正できる / LC7 数値を
  見せない / LC8 既存層は非改変（`_is_casual` / `_is_discuss` 以降の下流の条件式を書き換えず、
  解決済みの様相を上流で確定させて流し込むだけ）。
- **解決順は 4 段**（`_learning_chat_core`。判定順そのものは rag-chat §2.9 のまま崩さない）:
  [0] HELP pre-route（非LLM・最前段）→ [1] 明示チェック（discuss / casual / cycle_mode /
  typed action / atlas_context のいずれかが立っていれば推定器を走らせない）→
  [2] 非LLM 一次判定 `prejudge`（「明らかに教材内容の問い」だけ `"DOMAIN_RAG"` を先に確定させ
  意図分類の LLM コールを省く。決められなければ `None` で LLM 分類へ落とす）→
  [3] 既存 `_classify_intent` → [4] ラベル→様相。
- **正本モジュールは `backend/core/learning_stance/`**（FastAPI / sqlalchemy / `core.llm` 非
  import の純データ + 純関数）: `schema.py` = 様相 5 語彙（`tutor` / `casual_light` /
  `discuss` / `cycle_elicit` / `cycle_diff`）+ 出所 2 語彙（`explicit` / `inferred`）+
  `resolve_stance()` / `build_stance_dto()` の正本、`heuristic.py` = `prejudge()`。
  **分野語をこのモジュールに書かない** — 内容語は呼び出し側が
  `_CONTENT_QUESTION_TERMS + _cartridge_content_terms(cartridge_id)`（空 cartridge_id では
  後者を呼ばない）で渡す。表示ラベルの正本は `core/label_vocab.py::LEARNING_STANCE_LABELS`
  で、**JS 側に日本語表をミラーしない**（サーバが解決済みの `label` を返す）。
- **CHIT_CHAT の意味が変わった（オーナー判断）**: 定型の拒否文（「…学習支援に特化した
  AIです」）は**廃止**し、`casual_light` 様相として通常の RAG フローへ合流させる（実装は
  `_is_casual = True` の再代入 1 行で下流は無改変）。**根拠の一線は落ちない** — RAG 検索・
  tier 集約・OutOfSourceGuard の system 注入・`content_grounding` は全経路共通。使い方への
  再誘導は HELP pre-route + 分類 USAGE_HELP 委譲の 2 経路に一本化された。
- **様相と伝達形式の分離**: `_get_casual_teacher_system_prompt(..., *, spoken: bool = True)`。
  `spoken=True` の本文は従来のまま（2〜4文・記号なし・LaTeX 禁止）、`spoken=False`（テキストの
  casual_light）は LaTeX と `[出典N]` を許可し `[ACTION_BUTTON: ...]` は引き続き禁止。
  `spoken` は `screen_mode == "voice"` または（明示 casual かつ `screen_mode` 未指定）。
- **DTO・痕跡・観測**: `LearningChatResponse.stance`（`{stance, source, label}` の 3 キーのみ・
  数値キーなし・RAG 応答の最終 return だけが設定）/ 痕跡 payload に `stance`・`stance_source`
  の enum 2 つ（**楽屋にはキー自体を足さない** = `entry_mode` と同じ SD4 のガード。レスポンス
  には楽屋でも返す）/ 観測は `stance_corrected` イベント + `discuss_traces.jsonl` の 2 列
  （行フィルタ `entry_mode='discuss'` は不変なので、誤ルーティングの後追いは主に
  `stance_corrected`）。**教員向け集約は作らない**（作るなら `core/indicator_catalog.py` への
  登録が必須 = IG4。v1 は 1 件も足していない）。
- **フロント**（`app.js`）: `renderStanceLine()` は `source === "inferred"` かつ
  `stance !== "tutor"` かつ非 discuss のときだけ 1 行（`chat.stance-chip`）。**tutor では
  何も出さない**（既定は無表示＝静音）。`correctStance()` は新 API を作らず既存の書き直し経路
  （`_replace_message_id` + typed action `ask_question`）に相乗りし、効くのはその 1 往復だけ
  （sticky にしない）。`sendWith` / `sendCurrent` / 音声ループ・discuss 中の音声 fail-closed は
  無改変。
- **ガードレール**: `test_learning_stance_{core,routing,guardrails,ui_static}.py`（件数の正本は
  この 4 ファイル）+ 既存 `test_domain_neutral_wording.py` / `test_help_usage_route.py` /
  `test_discuss_observation.py` の追随。
- **非スコープ（v1）**: discuss / cycle / backstage の推定（LC1 で恒久排除）/ 様相の sticky 化・
  学習者ごとの既定様相の保存 / 教員向けの様相集約・誤ルーティング率の表示 / 精読モード・
  再構成・楽屋の入口統合 / ストリーミング（= Phase 3）。**Phase 2（学習チャットへの構造
  grounding）は 2026-09-12 実装済み** — 上記「画面文脈アダプター（SA層）」節の Phase 4。
  **Phase 3 の 3-a も同日実装済み** — 下記「LLM 応答のストリーミング」節。

### 焦点論文（Focus Document, migration なし, 2026-09-30）

「いまの会話・操作はどの論文についてか」を**1つの解決器と1つの優先規則**で決める層。正本は
`docs/features/focus_document_design.md`（FD1〜FD5）。**「どの論文か」を決める条件式を新しく書かない —
`core/focus_document.py` を通す。**

- **段順（FD1）**: `resolve_focus_document` = ①明示（document 直付け discuss の単一 document・タップ位置のチャンク）→
  ②トピックの論文 → ③直前の回答が引用した論文 → ④画面で選んだ論文（discuss 開幕の起点チップ / トピック教材の
  `TopicMaterialResponse.document_id`）。各段はスコープとの積だけ（FD2 = DM1。範囲を広げない）。
- **優先規則（FD3）**: `prefer_focus` — 採用の下限（`>= 0.30`）を満たす焦点の行があれば、焦点の外は焦点内の最良より
  **厳密に高い（`>`）**ものだけ残す。旧 `_prefer_topic_documents` / `_drop_off_topic_chunks` は薄い委譲。
- **ID 衝突（FD4）**: `resolve_in_focus` — 焦点の段をまとまりで見て候補を持つ焦点の論文がちょうど1つ → 焦点に無ければ
  スコープ内で一意 → それ以外は `None`（2本束ねたトピックの両方に `eq_5` があれば `None`。コース横断 `LIMIT 1` 禁止）。element_context / component_context / descent / symbol_lookup が使う。
- **配線**: chat core は `resolve_focus_document(` を**1回だけ**呼び、RAG の並べ替え・画面文脈の要素解決・痕跡の
  `cited_chunk_ids` が同じ値を受け取る。前提の説明と非チャットの操作（記号・要素/部品文脈・降下路。`topic_id` /
  `document_id` クエリ）は `services.learner_focus_document`（③段は `services.previous_cited_document_ids` =
  保存済み出典メタの `document_id`）。チャット内の前提の説明（LEARNING_ADVICE）は chat core の1回とは別に
  `learner_focus_document` を呼ぶが、④段（`screen_context.selection.document_id`）まで同じ段順を渡す。
  **段の条件（FD-note）**: document 直付けで `all_visible` を明示したときは単一 document を①段に入れない /
  ③段は議論（discuss・`_discussion`）だけ。範囲表示（`nearby`）は③段で `_discussion` の痕跡をコース全体へ広げない。
- **FD5**: 痕跡に焦点の document_id 列を焼かない（記録してよいのは `source` の enum のみ）。
- 対応する課題: IK-0513 / 0552 / 0553 / 0554 / 0556（前提の説明が議論中の論文を受け取っていなかった件を含む）。
- ガードレール: `test_focus_document_{guardrails,core}.py`（1回呼び出し・独自比較の禁止・消費者の import・段順・衝突）。

### LLM 応答のストリーミング（Phase 3-a, migration なし, 2026-09-12）

学習チャットの本文を **SSE で逐次配信**し、学習者が生成を止められるようにする層。正本は
`docs/features/llm_response_streaming_design.md`（ST1〜ST9・§12 実装記録。UX 3段ロード
マップの Phase 3）。**実装したのは 3-a（学習チャット本文のテキスト経路）のみ**で、3-b
（グラフ要素の説明）/ 3-c（文単位 TTS）/ 3-d（W層・グラフ全体対話）は未着手。フラグ
`LEARNING_CHAT_STREAMING_ENABLED` は**既定 false**（off の間は挙動が1バイトも変わらない）。

- **不変条項の要点**: ST1 **ストリームは表示の先行であって正本ではない**（保存・痕跡・誤解
  候補・出典突合は完成テキストにだけ行い、途中経過をどこにも保存しない）/ ST2 CostGate は
  最初の1バイトより前に消費（429 は SSE の中でなく HTTP ステータス）/ ST3 1ストリーム =
  `llm_usage_events` 1行（reported/estimated を混ぜない = U1）/ ST4 衛生は delta にだけ掛ける
  （`final.answer` に掛けると非ストリーム版と値が食い違う）/ ST5 途中失敗は同じストリームの
  中で degraded に落として 200 で閉じる・**部分テキストを正本にしない** / ST6 後処理由来の
  メタは `final` に一括（**delta に本文以外を載せない**）/ ST7 **非ストリーム API は不変**
  （リクエスト・レスポンス・処理順序・`api.routes.learning.generate_text` の patch seam）/
  ST8 学習者に数値を見せない（トークン・秒・残回数・速度）/ ST9 段階導入は既定 off から。
- **継ぎ目の方式（生成器）**: `_learning_chat_core` は **generator 関数**で、前処理・生成・
  後処理は1本のまま。分岐するのは転送方式だけ。非ストリームは同期ドライバ
  `_run_learning_turn(gen)` が `StopIteration.value` を返す（`learning_chat` /
  `document_discuss_chat` の2ルートとも）。`yield ("start", stance_dto)` は `_consume_quota()`
  と SA層の画面文脈注入の**後**（前処理の終わり）。**`yield` / `yield from` を
  `with usage_context(` / `model_override(` の内側に置かない**（Starlette が `next()` ごとに
  別スレッド・複製 context で再開するため contextvar の reset で落ちる）— U層の帰属は
  `_stream_answer(..., usage_ctx=...)` の**値渡し**。`generate_text_stream` を呼ぶのは
  `_stream_answer` の1箇所。中断（`GeneratorExit`）は `except Exception` を素通りするので
  後処理へ進まない（＝ O-1 裁定の「中断した往復は保存しない」はこの構造で成立する）。
- **ガードレールが固定している字面**: §3.3 の逐語3点（`window_history(...)` /
  `if _is_discuss:` の scaffold / `messages: list[dict] = [`）・`learning_chat` と
  `_learning_chat_core` の**間に `@router` を挟まない**（新ルートはコアの後ろ）・
  `_learning_chat_core` の本体を別関数へ切り出さない（7本のテストが本体の字面を検査）・
  フロントも `sendMessage` の本体に応答適用ブロックを置いたまま（`_function_block(
  "sendMessage")` 検査）。
- **API**: `POST /api/learning/courses/{cid}/topics/{tid}/chat/stream`（SSE。フラグ off は
  404・最初の `next()` は `StreamingResponse` の**前**に同期で呼ぶ・`start` / `delta` /
  `final` / `error`。`start` に `message_id` は載せない・`start.stance` と `final.stance` は
  常に一致・`final` は `LearningChatResponse.model_dump()` そのまま）+
  `GET /api/learning/client-features`（`{"chat_streaming": bool}` の1キーのみ）。
  ヘッダは `X-Accel-Buffering: no` + `Cache-Control: no-cache`（**nginx.conf は非改変**）。
- **UI**（`app.js`・新ファイルを作らない）: ログイン後1回の `fetchClientFeaturesOnce()`（失敗は
  false = fail-to-current）/ `shouldStreamChatTurn()`（**音声・casual・書き直し・typed action・
  `ui_anchor` は従来の JSON 経路**）/ `runChatStream()`（`fetch` + `ReadableStream`。
  `EventSource` は Authorization を付けられないので不使用）/ 停止ボタンは送信ボタンの差し替え
  （新しい帯を作らない）/ **ストリーム中は `renderChat()` を呼ばず** delta は `textContent`
  追記のみ、`final` 後に1回だけ `renderChat()`（KaTeX・出典チップ・ドリルダウン・鏡）。
  自動スクロールは最下部付近（40px）にいるときだけ。停止した往復は `rollbackStreamedTurn()`
  で履歴から取り除き発話を入力欄へ戻す（事実文「途中で止めました。この応答は記録に残して
  いません。」）。**`final` を受け取っていれば停止と競合しても `final` を採る**（サーバ側で
  保存済みの往復をクライアントだけ捨てない）。
- **U層**: `operation` は `'chat'` のまま（`OPERATIONS` を増やさない）。転送方式は
  `metadata.streamed` / 中断は `metadata.client_aborted`。`observe_chat(..., extra_metadata=)`
  の additive な引数1つだけが U層への変更で、`usage_source` の意味・`KNOWN_FEATURES`・
  集計軸は不変。コストは既存 `LEARNING_CHAT_MAX_CALLS_PER_DAY` に相乗り（新カウンタなし）。
- **env**: `LEARNING_CHAT_STREAMING_ENABLED`（既定 false・`core/config.py`）。
- **ガードレール**: `test_llm_streaming_{core,api,guardrails,ui_static}.py`（件数の正本は
  この4ファイル）。
- **非スコープ（v1）**: 確認問題（構造化 JSON）/ コースビルダー / Copilot のストリーム化 /
  意図分類・embedding 検索の短縮 / 部分マークダウン・数式の中間レンダリング（delta はプレーン
  テキスト）/ 回答本文への `strip_control_sequences` 適用（別件・やるなら両エンドポイント同時）/
  SSE の再接続・`Last-Event-ID` / document 直付け discuss のストリーム化 / `operation='stream'`。

### 理解サイクル（Understanding Cycle, UCサイクル, migration 不要, 2026-08-13）

AI を「回答装置」として改善するのではなく、**学習者が予測し、差を見て、理解を更新し、問いを
持ち越し、時間をおいて再訪する**閉ループ（OPEN → ELICIT → DIFF → REVEAL → UPDATE → ANCHOR →
LEAVE → REVISIT）を一級の体験として設計し、AI をその補助レイヤーへ再配置する層。新しい大機構を
作らず、各段は既存機構（discuss 開幕・着地 / R層 / structure_anchor / personal_graph）の薄い拡張で
構成し、単独論文の読解は discuss の `_discussion` 疑似トピックに載せる（新しい会話コンテキストを
発明しない）。正本は `docs/features/understanding_cycle_design.md`（UC1〜UC10・§14=Phase 1 /
§15=Phase 2 の実装記録）。

**不変条項（§2）**: UC1 ELICIT-first は opt-in（精読モードの明示トグルでのみ有効。既定の
読書体験・既定レンダリングを変えず、通覧に摩擦税をかけない）/ UC2 DIFF は採点しない（正解・
点数・一致度を出さず、事実の並置と「食い違いの可能性」の仮説文体。権威は常に出典リビール）/
UC3 予測・想起・意図の痕跡は本人のみ可視・評価利用禁止 / UC4 セッション間は何もしない
（督促・連続日数・未消化バッジ・忘却曲線を作らない — 「間」を埋めないこと自体が設計）/
UC5 沈黙適応をしない（能力・理解度・スキーマ距離の推定で提示内容・提示順・対話方針を暗黙に
変えない）/ UC6 情報を落とさない（status 遷移のみ・行削除 API なし）/ UC7 cold start で能力
推定をしない / UC8 サイクルの骨格は非LLM・同期（AI 失敗時も骨格だけでサイクルが閉じる）/
UC9 数値を見せない / UC10 既存層は非改変。

- **DB**: `interest_traces` に kind `intention`（`payload.role ∈ {opening_motive,
  carryover_question, revisit_answer}`）と `anchor_mark`（軽量アンカー4種）を足すだけ
  （kind は CHECK なし TEXT）。status は既存語彙を流用し active の意味で `'open'` を使う。
  carryover は本人×コースにつき active 最大1件で、新規記録時に旧行を `superseded` にする。
- **core**（`backend/core/cycle/`、FastAPI 非 import）: `schema.py`（`INTENTION_ROLES` /
  `QUICK_LABELS`＝軽量アンカー語彙の正本）/ `queries.py`（読み取り SQL）/ `derive.py`
  （`build_intention_dto` / `build_revisit_facts` / `build_landing_candidates` の純関数）/
  `map_diff.py`（Phase 2「帰り道の景色」= `build_network_as_of` + `build_map_diff_facts`。
  personal_graph を非改変で再利用し、**否定形の断言をしない**＝肯定形の事実文のみ）。書き込みは
  services.py の `record_cycle_intention` / `dismiss_cycle_intention` / `record_cycle_anchor_mark`
  に置き、`record_interest_trace` 唯一入口を維持する。
- **API**（`backend/api/routes/cycle.py` の `learning_router` を main.py 直接登録。すべて本人のみ・
  受講ゲートは `get_accessible_course_data`）: `POST /api/learning/courses/{id}/cycle/intention`
  （201）/ `POST /api/learning/cycle/intention/{trace_id}/dismiss` /
  `POST /api/learning/courses/{id}/cycle/anchor`（201。1タップ確定の専用経路）/
  `GET /api/learning/courses/{id}/cycle/landing-candidates`（LEAVE の選択リスト）。discuss 開幕
  `GET .../discuss/opening` には optional キー `intention` を route 層で fail-open マージする
  （`core/discuss` は非改変・LLM 0回のまま）。
- **構造的除外**: `intention` / `anchor_mark` は「問いの軌跡」（`get_interest_traces`）と教員
  向け集約（`aggregate_interest_dashboard`）から明示除外する。tension / structure_anchor の
  worker・digest・personal_graph 導出は許可リスト方式のため非改変で構造的に除外される。
- **Phase 2（式スケール ELICIT + AI モード）**: R層 `ELICIT_MODES` に `regime` / `next_step` を
  追加し `CHOICE_MODES`（選択式 DIFF の集合）を新設。出題は
  `core/reconstruction/derivation_source.py` が derivation_chain から3段ゲート（`REGIME_OPERATIONS`
  の近似・削減系のみ / 出典 evidence 非空 / claim 解決可）で決定論生成する（非LLM）。AI モード
  （Elicit / Diff）は**新エンドポイントを作らず**既存 learning_chat の1コール地点に相乗りする
  （`LearningChatRequest.cycle_mode ∈ {elicit, diff}`、不正値 422）。Explain は既存 RAG のまま。
- **コスト・計測・フロント**: LLM は既存 `LEARNING_CHAT_MAX_CALLS_PER_DAY` の CostGate に相乗り
  （専用上限なし）。U層 feature は `learning:cycle_elicit` / `learning:cycle_diff`、内部計測は
  discuss 観測基盤（`discuss_metric_events`）に `cycle_motive_saved` を含む cycle_* 6語彙を追加（DO1〜DO6
  継承・payload は常に空・正答率や連続日数を KPI にしない）。UI は `discuss.js`（開幕の動機入力・
  carryover 再回答と差分事実文・予想→並置 DIFF・着地の LEAVE 区画）+ `app.js`
  （`#quick-anchor-popover` / `#quick-anchor-strip`、精読モードは localStorage
  `eg_precision_reading:<courseId>` — **サーバに学習者設定テーブルを作らない**）。3点セットは
  `material.quick-anchor` + `docs/manual/student/02-student.md`。
- **ガードレール**: `test_understanding_cycle_{core,api,guardrails,ui_static,regime,phase2}.py`
  （kind の構造的除外・行削除 API 不在・本人以外からの fail-closed・DIFF に正誤/点数語彙が出ない・
  精読モード既定 off・数値非表示・督促語彙の不在・Elicit プロンプトの契約フレーズ・R層新
  elicit_mode の伏せフィールド非漏洩・core 非 FastAPI）。
- **非スコープ（v1, §12）**: 学習者モデル・習熟度推定による適応（UC5/UC7 で恒久排除）/ 白地図
  スケッチ（地図スケール ELICIT）/ 時間レンズ / intention の「わたしの地図」時間層表示 /
  音声・casual 経路への精読モード適用 / 教員向けのサイクル痕跡の可視化（既存 k-匿名集約のみ）。

### 教材図スタジオ（Teaching Figure Studio, migration 063, 2026-07-31）

わかりづらい箇所に AI 対話で説明図（SVG）を生成し、既存の `![[figure:id]]` 記法で教材に
埋め込む層。正本は `docs/features/teaching_figure_studio_design.md`（不変条項 FG1〜FG9、
§13 に実装記録）。実装は `backend/core/teaching_figures/`（FastAPI 非 import）+
`backend/api/routes/teaching_figures.py`（`/api/admin/...`、main.py 直接登録）+
`frontend/public/js/admin-figure-studio.js`（ES5・`window.FigureStudio`、init は
`LectureStudio.init()` から DI）。

- **SVG-first（FG3）**: 生成図は SVG のみ（ラスター生成 API 不使用）。**保存の唯一の入口は
  `core/teaching_figures/sanitizer.py`**（lxml 固定・`resolve_entities=False` 等 +
  `<!DOCTYPE`/`<!ENTITY` 事前拒否 + 要素/属性許可リスト + 外部参照/script/foreignObject/
  image/on* 拒否 = 422、viewBox 必須・width/height 正規化付与。stdlib xml.etree への
  フォールバック禁止）。SVG 配信は学習者・教員とも `nosniff` + CSP sandbox ヘッダ必須。
- **DB（migration 063）**: `course_teaching_figures`（`svg_source` が正本、MinIO
  `figure-images` の `teaching/{course_id}/{id}.svg` は配信スナップショット。
  `status ∈ {draft, adopted, retired}`・行削除 API なし・revisions JSONB に旧版 append）+
  `teaching_figure_suggestions`（ギャップ候補。再生成は candidate のみ superseded）。
  孤児掃除はコース物理削除の **5 経路**（`delete_course_data` / `_purge_course` /
  `_purge_document` 内ループ / `delete_material` / `delete_course`）に同乗、
  `StorageManager.remove_object`（新設）で MinIO も best-effort 削除。
- **採用時の参照登録が要石（§7.1b）**: adopt で本文挿入と同時に `topic.linked_figure_ids` +
  `topic.evidence_links`（トップレベルに figure_id/caption + `extra.teaching:true`）へ
  サーバ側登録。これで ①AI 書き換え（本文丸ごと再生成）後も `_required_figure_items`
  （evidence_links ∪ linked_figure_ids に拡張済み）の決定論復元が効く（rewrite 応答
  `figures_restored`）②retired 時に学習者へ生 UUID が出ず「配信対象ではありません」カードに
  落ちる ③配信ゲート条件3が本文 embed 消失後も成立する。
- **解決・配信は既存資産へ相乗り（FG9）**: `_load_course_figures_by_id` に adopted 図を
  **document 走査の早期 return より前に**マージ（`document_id: None` / `teaching: true`）。
  学習者配信 `GET /api/learning/courses/{id}/figures/{fid}/image` は document_figures に
  無ければ教材図を 4 条件（受講 / course_id 一致 / `_course_references_figure` / adopted）で
  fail-closed 配信、media_type は行の content_type（抽出図は PNG 不変）。
  `_course_references_figure` は `iter_all_topics` 化済み（章ネスト取りこぼしの既存バグ修正）。
  studio プレビューは course-structure の `figures_index`（admin 経路 URL）で2段フォール
  バック解決。
- **権限**: 書き込み系（turn / 保存 / PATCH / 提案 generate・確定）= コース所有者 /
  SYSTEM_ADMIN（`_shared.course_data_for_owner`。トピック保存の権限と同水準）。
  読み取り系（一覧 / 画像 / 提案一覧）= editor 共有教員も可
  （`_course_data_for_studio_editable`、`_shared.py` へ移設済み）。
- **対話生成**: `generate_conversation_turn` + structured output（毎ターン完全 SVG、
  差分パッチにしない）。sanitize 失敗は同一コール内 1 回修復 → 失敗時は前回版維持。
  LLM 失敗は degraded 事実文 + 200。履歴はブラウザ内のみ（atlas-assist 前例）。
  会話 grounding の図制約 = 「grounding に現れる関係のみ描く」+ data_plot は
  実測値捏造禁止（プロンプト制約文はガードレールが grep）。
- **ギャップ検出（candidate-only）**: 入力 = 本文 + stumble 4軸 / naive signals の
  **k-匿名通過済みレンジ・段階ラベルのみ**（生値・個人行・逐語質問文を LLM に渡さない、
  FG8。signals.py は個人行テーブルを直接 SELECT しない）。`anchor_excerpt` は verbatim
  検査（捏造ガード）。提示は原稿スタジオ右ペイン第3トグル「図の提案」。
- **M層/U層/コスト**: scene `figure_studio`・feature `admin:figure_studio` /
  `admin:figure_suggest`・`FIGURE_STUDIO_MAX_CALLS_PER_DAY`(60) /
  `FIGURE_SUGGEST_MAX_CALLS_PER_DAY`(20)・fast tier 既定（`FIGURE_STUDIO_LLM_MODEL`）。
  監査 `AUDIT_ENTITY_TEACHING_FIGURE`。
- **副作用の正直な提示**: トピック保存で音声キャッシュ全消去（既存挙動を変えない・
  事前告知）/ 図 1 個 = 200 字換算でページ分割が動き得る（spoken 縮退の警告）。
- **ガードレール**: `test_teaching_figures_guardrails.py` +
  `test_teaching_figures_{sanitizer,store,api}.py` + `test_figure_studio_ui_static.py`。
  管理UI 3点セット（マニュアル節 `docs/manual/teacher/14-admin-lecture-studio.md` +
  ADMIN_UI_ANCHORS 7件 + data-ui-anchor + `_ADMIN_FRONTEND_SOURCES` 登録）実施済み。
- **非スコープ（v1）**: ラスター生成 / 学習者起点の図リクエスト / 版ピン学習者への図スナップ
  ショット / data_plot への実データ接続 / mermaid 等の図 DSL / 図の読み上げ /
  figure_presentation・W層モード分類の対象化。

### 学習チャットのメッセージ書き直し・削除（機能3, B層）

学習チャットで、学習者が自分の入力メッセージを **書き直し（✏️）／以降削除（🗑）** できる。
どちらも「そのメッセージ以降の往復を捨てる」truncate セマンティクスで統一する。

- **書き直し**: `LearningChatRequest.replace_message_id` を付けて送信。`learning_chat` は本処理の
  前に `services.truncate_chat_and_supersede()` を呼び、**サーバ正本の履歴**を当該メッセージの
  位置で切り詰め（当該 user メッセージ・その回答・以降の往復を除去）、`body.history` を切り詰め
  済みで上書きしてから、`message` を同じ位置から通常フローで再処理する。誤解検出・tier・
  grounding・intent 分類は再処理で自然に再実行される。
- **削除**: `DELETE /api/learning/courses/{course_id}/topics/{topic_id}/chat/messages/{message_id}`。
  同じ `truncate_chat_and_supersede()` を使い、再送はしない。履歴が空になれば行削除。
- **派生痕跡の後始末（P4 情報を落とさない）**: 取り除いたメッセージ id を `payload.message_id` に
  持つ `interest_traces` は **削除せず** `status='superseded'` にする。以降 tension/anchor の
  worker（`_fetch_pending_*`）と各 digest・問いの軌跡ビューは `status <> 'superseded'` で除外する。
  誤解記録（`personal_layer.misconceptions_by_topic`）も同じトランザクションで `candidate` の行だけ
  `superseded` + `superseded_reason` に遷移する（2026-10-09 第 23 波。`graph_data.supersede_misconceptions_for_messages`。
  本人が確定・却下した行と message_id の無い旧行は動かさない）。取り消しの理由は `payload.superseded_reason`
  （`rewrite` / `delete`・正本 `label_vocab.TRACE_SUPERSEDED_REASONS`）で、わたしの記録が言い分ける。
- **フロント（app.js）**: user バブルに ✏️/🗑。書き直しは本文を入力欄へ戻し `editingMessageId` を
  立て、送信で `_replace_message_id`（内部）→ クライアント履歴も同位置で truncate。削除は確認の上
  DELETE API を呼び、成功時にクライアント履歴を truncate。トピック切替で編集状態は解除する。

### 再構成ループ（Reconstruction Loop, R層, migration 036）

学習者の「能動的・生成的理解」を支える第五の学習機構。学習者に理論の再構成（予測 /
言い直し）をさせ、A層が生成した精密な構造（`theory_claims`）を **答えキー（ground truth）**
として構造照合し、ズレを事実として返す閉ループ。併せて claim 単位のつまづき信号を集約し、
原稿スタジオ「根拠リンク」ペインに表示切り替えで提示する。正本は
`docs/features/reconstruction_loop_design.md`。A層（`src/episteme_graph/agents/`）は**読むだけ・非改変**。
実装は `backend/core/reconstruction/`（tension / structure_anchor と同型の独立モジュール）+
`backend/api/routes/reconstruction.py` + `frontend/public/js/reconstruction.js`（学習）/
`admin.js`（原稿スタジオ トグル）。

**融合ループ**: 出題 ELICIT → 提出 CAPTURE → 照合 DIFF(=仮説・非LLM同期) →
開示 REVEAL(=権威) → 自己確認 SELF-CHECK(必須) →（再挑戦 REVISE ↺ / 記号葉へ降下 DESCEND ↓）。

**設計原則（不変条項）**: A層非改変 / 判定は構造（非LLM同期）で権威は出典リビール、
判定を authoritative に見せない（「食い違いの可能性」の仮説文体）/ item は LLM 自動オーサリング
（`status='auto'`=candidate 相当）で教員確定なしに配信、教員は事後の監査役（confirmed 追認 /
retired 回収）/ P4 情報を落とさない（item は削除せず `auto → flagged → retired` 状態遷移。学習者の
成果物・自己確認・異議も行削除しない）/ P6 実行時 DIFF は非LLM（LLM はオーサリング worker のみ）/
P7 スコア・正答率数値を学習者に見せない、REFLECT は事実文のみ、教員向けも段階ラベル + レンジ
（3-5 / 6-10 / 11+）/ P3 教員向け集計は k-匿名（k=3・n<3 セル非表示、個別履歴を見せない、評価利用禁止）。
出題対象は `support_status='source_backed'` かつ承認済み review_status（`teacher_approved` 等）の claim のみ。
葉は主張（claim）が既定、記号（SymbolRegistry）は原因が絞れないときだけ降りる点検口（§1.6）。

- **DB（migration 036）**: `reconstruction_items`（claim → ELICIT 変換の出題。
  `elicit_mode ∈ {predict, restate, symbol}` / `response_space`（predict の選択肢）/ `expected`（想定解）/
  `status ∈ {auto, flagged, retired, confirmed}`）、`learner_reconstructions`（学習者の産出物・改訂履歴。
  `machine_verdict ∈ {match, mismatch, na}` / `self_check ∈ {agreed, disagreed, verdict_wrong}` /
  `descended_to_symbol` / `revision_of`）、`reconstruction_item_health`（集計ビュー。疑わしさランクは
  `core/reconstruction/health.py` がアプリ側で計算し SQL に埋め込まない）。
- **core/reconstruction/**: `schema.py`（語彙・伏せフィールド・承認語彙の正本）/ `item_builder.py`
  （predict 可否判定・restate 縮退・伏せ・降下プローブ。非LLM）/ `diff.py`（実行時 DIFF + REFLECT 事実文。
  非LLM）/ `prompt.py`・`input_builder.py`・`llm_client.py`・`validator.py`・`repair.py`（item オーサリング。
  LLM は選択肢・expected 生成のみ、2回修復失敗で item を生成しない=配信しない）/ `worker.py`
  （オーサリング worker。トリガー: claim 承認時（`theory_components.update_claim` のフック）/ 手動バッチ API。
  冪等性: claim に非 retired item があればスキップ）/ `health.py`（review キュー）/ `stumble.py`
  （claim 単位つまづきサマリー。k-匿名）。
- **API**: 学習者向け（`routes/reconstruction.py` `learning_router`、本人のみ・受講ゲートは
  `get_accessible_course_data`）= `GET /api/learning/courses/{course_id}/topics/{topic_id}/reconstruction/next`
  （伏せフィールドを返さない）/ `POST /api/learning/reconstruction/{item_id}/submit`（応答保存 → DIFF →
  verdict + リビール）/ `POST .../{recon_id}/self-check` / `POST .../{recon_id}/descend` /
  `POST .../{item_id}/revise`。教員向け（`admin_router`、`_require_teacher`）=
  `GET /api/admin/reconstruction/items/review-queue`（疑わしさランク順）/
  `PATCH /api/admin/reconstruction/items/{item_id}`（status 遷移・prompt/expected 修正。削除 API は無い）/
  `POST /api/admin/reconstruction/documents/{document_id}/author`（手動オーサリング）/
  `GET /api/admin/documents/{document_id}/claims/stumble-summary`（つまづきサマリー）。
- **監査**: item 生成 / status 遷移 / self-check(verdict_wrong) / descend を `theory_review_events`
  （`entity_type` を `'reconstruction_item'` / `'reconstruction_response'` に拡張）に記録。
- **コスト上限**: `RECON_MAX_ITEMS_PER_DOCUMENT`（既定 30）/ `RECON_MAX_CALLS_PER_DAY`（既定 10、
  他機能と独立）、モデルは fast tier 既定（`RECON_LLM_MODEL` で上書き）。
- **フロント**: 学習画面は `reconstruction.js`（`window.Reconstruction`。トピック学習ビュー下部に
  「再構成に挑戦」導線。自動では開かない。P7）。原稿スタジオは `admin.js` 右ペインタイトル行の
  トグル `根拠リンク | つまづき`（別タブにしない。`lsState.rightPaneMode`）。
- **ガードレール**: `backend/tests/test_reconstruction_guardrails.py`（伏せフィールド非漏洩・
  スコア非表示・出題対象制限・削除 API 不在・k-匿名・core が FastAPI 非 import・REFLECT 禁止語彙）。

### 共有物のバージョン管理（V層, migration 037）

パイプライン生成物（`theory_components` / `theory_claims` / `theory_component_graphs` +
`document_analysis_runs`）とコース（`learning_courses`）を「発行版（Release）」として不変
スナップショット化し、共有先の教員が**所有者の一方的な更新・削除から保護される**第五の運用機構。
正本は `docs/features/shared_versioning_design.md`。A層は**読むだけ・非改変**。実装は
`backend/core/versioning/`（`schema.py` / `audit.py` / `releases.py` / `subscriptions.py` /
`notifications.py` / `deletion.py` / `resolver.py` / `worker.py`）+
`backend/api/routes/versioning.py`（実パス `/api/admin/shared/...`）+
`frontend/public/js/versioning.js`（ES5・`window.Versioning`）。

**確定した仕様**: 版（Release）は所有者の明示発行のみ（下書き編集は発行するまで共有先に見えない）/
削除猶予は所有者が予約時に指定（既定14日、`DEFAULT_GRACE_DAYS`）。期限（`purge_after`）後に
全ユーザーから物理削除 / 消費側は fork せず発行版にピン留めして読む（同意（adopt）するまで
内容が変わらない）。editor は working copy を編集できるが発行・削除はできず、常に HEAD を読む
（ピンしない）。

- **DB（migration 037）**: `shared_versions`（不変 Release。`object_type CHECK('course','document')` /
  `object_id TEXT`（ポリモーフィック・FK なし）/ `version_no` / `snapshot JSONB` /
  `UNIQUE(object_type,object_id,version_no)`）、`shared_version_state`
  （`PRIMARY KEY(object_type,object_id)`。`active_release_id` / `latest_version_no` /
  `lifecycle CHECK('active','pending_deletion','purged')` / 削除予約情報）、
  `shared_version_subscriptions`（消費者のピン。`UNIQUE(object_type,object_id,subscriber_id)` /
  `pinned_release_id`）、通知インボックス（当初は専用テーブル `share_notifications` として実装
  されたが、アーキテクチャ整理 Tier 3-15（migration 045）で状態管理・通知基盤の
  `user_notifications` に統合済み。V層由来行は `source='shared'` で区別し、`kind`/`release_id`/
  `acted_at` 列は `user_notifications` へ移設されている。下記 API・フロントの挙動・列名の意味は
  不変）。既存 `component_citations`（migration 021）に引用の版固定列
  （`source_object_type` / `source_object_id` / `source_release_id` / `source_version_no`）を追加。
  document の版は成果物を複製せず、既に不変な `document_analysis_runs.stage_outputs` を指す
  `analysis_run_id` をピンする（既存資産の再利用）。
- **API**（`routes/versioning.py`、`/api/admin/shared/...`、全 endpoint `_require_teacher`）:
  `POST /shared/{object_type}/{object_id}/releases`（発行、所有者限定）/
  `GET /shared/{object_type}/{object_id}/releases`・`GET /shared/releases/{release_id}`（版一覧・単一）/
  `GET /shared/{object_type}/{object_id}/version-state`（版状態 + 更新あり/削除予定バッジ）/
  `POST|DELETE /shared/{object_type}/{object_id}/deletion`（削除予約・取消、所有者限定）/
  `POST /shared/{object_type}/{object_id}/subscription/adopt`（取り込み、`expected_pinned_release_id`
  楽観ロック・不一致 409）/ `GET /shared/subscription/me`（本人のピン一覧）/
  `GET /shared/notifications`・`POST /shared/notifications/{id}/read`・`.../read-all`（インボックス）。
  学習者向けは `GET /api/learning/courses/{course_id}/version-notice`（削除予定の一行バナー、fail-open）。
  エラーは `PurgedError`→410 / `PendingDeletionError`・`AdoptConflictError`→409 /
  `VersioningError`→422 にマッピングする。
- **読み取りの版解決**: コースは `services._apply_course_version_view()` に一元化し、学習者の
  全読み取り経路（チャット・lecture・atlas_view 等）が必ず通す。所有者・editor は HEAD（live
  working copy）、純 viewer・学習者は有効な版（ピン or `active_release_id`）のスナップショットを見る。
  版未発行のコースは live へフォールバック（既存挙動・後方互換）。document 成果物の読み取り
  エンドポイント自体のピン凍結ブラウズは v1 未実装（既知の限界。現行は「更新ありバッジ + 通知 +
  引用時の版固定（auto-pin）」で保護する）。
- **物理削除（`purge_object`）**: 1オブジェクトを独立トランザクションで冪等削除し、course/document
  それぞれの既存 orphan（D層 FK-less 孤児含む）まで削除範囲に含める。既存の即時削除
  `delete_material`/`delete_course` 自体は非改変のまま、削除後に `teardown_versioning()` を
  best-effort で呼んで版・ピン・通知を掃除し、state を `purged` 墓標として残す。
- **スイーパ**（`core/versioning/worker.py`）: `main.py _lifespan` で migration 適用後に
  `threading.Thread` daemon として起動（`VERSION_SWEEPER_ENABLED` 既定 on、
  `VERSION_SWEEP_INTERVAL_SECONDS` 既定 3600）。`lifecycle='pending_deletion' AND
  delete_purge_after<=now()` を検出し、権限が消える前に宛先を収集 → `purge_object` →
  `deleted` 通知配信 → 監査。
- **監査**: 発行・削除予約/取消/purge・取り込みを `theory_review_events`
  （`entity_type='shared_release'|'shared_deletion'|'shared_subscription'`）に記録。
- **フロント**: `versioning.js` の `openModal()`（発行・版履歴・削除予約/取消）+ `initInbox()`
  （右下の通知ベル🔔・未読バッジ）。`admin.js` の教材管理行/コース管理（所有者行）に「共有版」
  ボタン。`app.js`（学習者）は受講コースが削除予約中なら猶予バナーを表示するのみ（ピン UI なし）。
- **ガードレール**: `backend/tests/test_shared_versioning_guardrails.py`（core が FastAPI 非 import・
  所有者ガード・purge の orphan gap 解消・スイーパの thread+env・監査語彙・ルータ登録）他、
  `test_shared_versioning_{migration,api,logic}.py`。

### 個人知識ネットワーク（Personal Knowledge Network, Phase P + P-0.5〜P-3）

学習者本人の確定痕跡（tension / 帰属付き問い / 再構成成功 / connect した橋）から
**決定論的に導出される**個人の知識ネットワーク。正本は
`docs/features/personal_knowledge_network_design.md`（§16 に P-0.5〜P-3 の意味論移行）。
親文書は `knowledge_network_vision.md`（KN-1〜4）。**保存物ではなく毎回導出**（PN-2）・
**本人のみ可視**（PN-1、教員向けは Phase B の k-匿名橋候補集約
`GET /api/admin/courses/{id}/bridge-insights` のみ）・candidate を数えない（PN-3）・
数値を見せない（PN-4）・旅は非LLM/境界付き/明示操作のみ（PN-5）・同一性リンクは
confirmed のみ（PN-6）・fail-closed（PN-7）。migration 不要（既存テーブルの読みのみ）。

- **所有単位は本人（P-0.5, 2026-07-16）**: 個人ネットワークの所有は常に `user_id`。
  `course_id` は所有境界ではなく **provenance（出所）+ フィルター**。正本 API は
  `GET /api/me/personal-network`（`{nodes, edges, anchor_groups, courses}`。
  `include_candidate_links=true` は 422 の fail-closed）と
  `GET /api/me/personal-network/journey?node_id=`。コース配下
  `GET /api/learning/courses/{id}/personal-network(...)` は「コースビュー」＝互換。
  コース削除後も本人の痕跡はノードとして残る（タイトルが引けなくなるだけ）。
- **実装**: `backend/core/personal_graph/`（schema / queries / derive / journey / graph_data /
  bridges。FastAPI 非 import・DB 読みは queries.py に集約）+ `routes/personal_map.py`
  （`router`=コースビュー / `me_router`=正本。**両方とも読み取り専用** — 書き込みAPIを
  ここに作らない。ガードレールで固定）。導出純粋部（build_network /
  build_person_network / build_journey / build_person_journey）は fake rows のみで
  テスト可能（sqlalchemy 遅延 import）。
- **ノード導出規則の正本は設計書 §2**: tension は `TENSION_OWNED_STATUSES` +
  connect 済みは `payload.connected_refs` のみアンカー化（LLM 候補由来の `target_refs` は
  使わない・PN-3）。question は本人確定 structure_anchor（llm_candidate 不使用・topic 縮退）。
  reconstruction は revision チェーン終端の match + 非異議（opt-out 同意汲み取り）。
  `payload.map_excluded` truthy な trace は導出から除外。
- **旅（journey）**: 本人ノード→[1]論文ローカルグラフ→[2]confirmed 同一性リンク→
  [3]L層ハブ(active のみ)→他インスタンス→[4]atlas 骨格→[5]本人の別ノード。
  fan-out≤5・step≤12・事実文のみ。コーススコープの旅は当該コース sources 内限定 +
  `cross_course_hint`（別コースに同一アンカーの兄弟がいれば「以前の学習につながる道が
  あります」だけを返す。詳細は本人が開くまで伏せる）。コース横断版
  （`journey_for_person_node`）は can_view_document で hop を個別 fail-closed
  フィルタし、別コース兄弟の事実文にコース名を含める（出所を失わない）。
- **訂正操作（提案書 §6）**: `POST /api/learning/traces/{trace_id}/map-exclude` /
  `.../map-restore`（routes/learning.py。`payload.map_excluded` の状態遷移のみで
  **status・行は触らない**。dismiss とは独立。監査は既存カタログ定数
  tension/structure_anchor で記帳）。`GET .../interest-traces` 各項目に `map_excluded`。
- **フロント**: `personal-map.js`（コースビュー: atlas トグル・kind 別ドット・
  「まだ地図にない」トレイ・旅カード + cross_course_hint 導線 + 「地図には反映しない」
  「地図に戻す」）と `personal-map-home.js`（P-3 最上位「わたしの地図」パネル。
  ヘッダ `#my-map-btn` → いまここの周り / いまの地図 / 問いからの旅 の**3タブ**
  （「振り返り」タブは 2026-08-22 のオーナー裁定で削除 — 独自の情報価値ゼロの月別再掲
  だったため。設計書 §17）+ `/api/me/...` の旅カード。常設注記「この地図はあなたにだけ
  表示されます。成績評価には使用されません。」・ポーリング禁止・数値/進捗/
  ゲーミフィケーション表示禁止）。
- **UX 是正（2026-08-22, 設計書 §17, migration 不要）**: ①旅の縮退是正 — steps 空の旅は
  `notice`（`NOTICE_JOURNEY_EMPTY`）+ `facts`（`nearby.FACT_RANGE_SHARPEN` 再利用）を返し、
  フロントはカードを隠さず事実文＋精密化の出口を描画（欠落の無言化禁止）。topic 縮退
  アンカーの旅は `fetch_topic_claim_binding` → claim → main ノードの AI 推定ゼロ経路で
  [1'] 範囲エントリ step（決定論順・fan-out≤5・粗さを前置き文で明示）を先頭挿入し、
  [2][3] は topic では実行しない（帰属の偽装防止）。②いまの地図・旅タブのノード行に
  「この場所の周りを見る」（`data-pm-home-nearby-jump`、NEARBY_ANCHOR_TYPES と同一述語）で
  nearby タブへ中心を引き渡す。③旅タブのノード行を `nodeRowHtml()` に統一（訂正操作の
  タブ間非対称解消）。④reconstruction ノードの label は元 claim 本文の80字切り詰め
  （取得不能時は従来の固定文字列）。
- **「いまここの周り」＝近傍関係ビュー（2026-08-18, migration 不要）**: 正本は
  `docs/features/personal_map_nearby_design.md`（PMN-1〜PMN-7）。**地図は周囲との関係で
  あって分類の配置ではない**という原則から、位置に意味の無い配置を禁じ（PMN-1）、
  2つの関係だけを描く — ①縦軸＝**依存の向き**（TheoryOperationGraph main 層の上流/下流。
  採用する辺は `source_backing_status ∈ {source_backed, partially_source_backed}` のみで
  `inferred` / `review_required` の**推測辺は描かない**＝PMN-2）②枠線＝**確かめられて
  いるか**（`epistemic_ledger` の `target_type='component'` 行 + `support_paths` の事実文。
  閉世界語彙 SL1 を継承し「このコーパスの中では検証記録がありません」しか言わない＝PMN-3）。
  実装は `core/personal_graph/nearby.py`（FastAPI 非 import・非LLM・DB 非変更。訳語は
  `element_vocab`（theory stage）/ `label_vocab`（検証状態）/ `personal_graph.schema`
  （node_kind）からのみ引き**新しい訳語表を作らない**）+
  `GET /api/me/personal-network/nearby`（`node_id` 必須 / `mode=near|root` /
  `center_component_id` は同一 document の main 層のみ・他は 404）。中心解決は5種の
  アンカー（component / claim / equation / derivation_step / stage）で、解決不能は
  エラーにせず `available:false` + 事実文（P4）。台帳行ゼロは `ledger_available:false` で
  検証の区別ごと出さず依存の向きだけを見せる（PMN-7）。数値（confidence / load_score /
  支持経路の本数 / 件数）は返さない（PMN-4）。**範囲モード（2026-08-21 追加、設計書 §10）**:
  topic 縮退痕跡（普通のチャット質問の N3 等）は `topics[].linked_claim_ids` → claim →
  main ノードの**AI推定ゼロ**の決定論経路で `mode:"range"`（`range_documents[]` +
  touched フラグ）を返す。1点の中心を偽装せず、topic 痕跡を特定ノードの mine に載せない
  （`node_matches_anchor` が topic に False = 偽精度の構造的禁止）。`center_component_id`
  指定で従来の点ビューへ移動（範囲→点の明示ナビゲーション）。**縮退是正（2026-08-22、
  設計書 §11）**: `linked_claim_ids` が引けない場合は notice で終わらせず**コース範囲
  フォールバック**（コース sources の解析済み論文の main バックボーンを `touched` なし +
  `range_fallback:true` + 事実文 `FACT_RANGE_COURSE_FALLBACK` で範囲表示。UI は見出し・
  凡例も切替）。claim 解決済みで main 交差ゼロの場合も表示する（旧 `has_touch` ゲート
  撤廃・touched は交差ノードのみ）。`NOTICE_TOPIC_NO_MAPPING` はフォールバックでも
  グラフのある閲覧可能 document がゼロの場合のみで、`unavailable(facts=)` が精密化の出口
  （テキスト選択質問 / 帰属カード confirm）を必ず案内する。PMN-1 の解釈補足（設計書
  §11.2）: **粗い対応は隠すのではなく粗いとラベルして見せる**。topic 縮退アンカーの
  `anchor_label` にはトピック題名が入る（`derive._topic_anchor` +
  `queries.fetch_topic_labels{,_for_courses}`。題名が引けなければ空のまま = 捏造しない。
  中心選択チップが発話の生テキストではなくトピック題名表示になる）。**ノード情報の拡充
  （2026-08-23、設計書 §12）**: ①ノード DTO に `claim_excerpt`（source_backed・承認済み
  優先の代表 claim 本文80字。claim_id 昇順の決定論・無ければ null。範囲ビューのチップ
  2行目にのみ描画）②検証ラベルの差分表示化 — 表示ノードに差分となる status
  （directly_verified / indirectly_supported / refuted / untested）が無ければ全ノード
  `verification:null` + `ledger_available:false` + facts に
  `FACT_NO_VERIFICATION_RECORDS`（一様な「検証情報なし」の氾濫＝ノイズを1事実文に集約。
  D層 ledger_builder の unknown バックフィルで「台帳行ゼロ」縮退が空振りしていた
  ミスマッチの是正。差分があるときは従来どおり per-node 表示）。
- **広がり装置（2026-08-22, migration 不要）**: 正本は
  `docs/features/personal_map_curiosity_design.md`。好奇心の文法＝「存在だけを事実として
  見せ、詳細は本人の明示操作まで伏せる」（cross_course_hint / 霧 / 晴れ間と同族。推薦・
  督促・カウント・AI紹介文は禁止）。①名前のある霧 = `core/personal_graph/atlas_fog.py` +
  `GET /api/me/personal-network/atlas-neighbors`（凍結骨格の隣接概念を名前だけ・
  edge→sibling 順・最大8件・「いまの地図」タブに非インタラクティブな淡いチップ。失敗は
  何も描かない）②共通部品の糸 = nearby 点ビュー中心ノードの facts に confirmed 同一性
  リンク経由の「共通部品『◯』は、論文『△』にも現れます」（旅 [2][3] の鏡写し規則・
  最大3行）③晴れ間の近接 = 表示集合外の `untested`/`unknown` ノードを閉世界語彙の
  1行で提示（台帳行なしノードは対象外）④分野接続行 = 範囲ビュー facts 末尾に topic の
  atlas binding 由来の対応行。全装置 fail-soft（その行だけ静かに消える）。
  `invalidate()` は `nearbyCache`/`fogCache` も破棄する（PN-1: ログアウト後の
  in-memory 残留防止）。
- **ガードレール**: `test_personal_graph_guardrails.py`（core 非 FastAPI・読み取り専用・
  connected_refs・confirmed のみ・Phase B の k=3 は `core/privacy.py` 正本）+
  `test_personal_graph_{derive,person_scope,journey,journey_person,map_ops}.py` +
  `test_personal_map_{ui_guardrails,home_ui_static}.py` +
  `test_personal_map_nearby.py`（近傍関係ビュー: 推測辺の非採用・数値非漏洩・閉世界語彙・
  台帳ゼロでの縮退・訳語の非重複）。

### 要素検討ワークスペース（W層, migration 048〜050）

一度パイプラインで処理された**任意の1要素**（figure / theory_component / theory_claim /
equation / 共通部品）を選び、内訳・文脈を確認し AI と対話し、解釈を**候補として**付与する
横断ハブ。正本は `docs/features/element_deliberation_workspace_design.md`（親文書
`knowledge_network_vision.md`。KN-1〜4 の不変条項に従う）。Phase 0/1/W-β/2/S 実装済み。
「E層」は Exposition Layer が占有しているため W層（Workspace）。Field Atlas とは別機能
（`deliberation-` / `element-` プレフィックスで衝突回避）。教員（TEACHER 以上）のみ。
実装は `backend/core/deliberation/`（refs / decomposition / positioning / dialogue /
annotations / store / identity_links / standardization/。FastAPI 非 import）+
`backend/api/routes/deliberation.py`（実パス `/api/admin/deliberation/...`）+
`frontend/public/js/deliberation.js`（ES5・`window.Deliberation`）。

**不変条項**: W1 A層非改変（成果テーブルに列を足さず W層専用テーブルに積む）/
W2 確定は人間・AI は候補のみ（対話の解釈は常に `status='candidate'`、`source_backed` を
自動付与しない）/ W3 evidence-based（evidence + reason + confidence。**2026-09-10 改訂**: 文ごとの仮説文体は廃止し、不確かさは返答冒頭の固定ラベル `label_vocab.AI_READING_LABEL`「AIの読み（未確認）」1つで示す — 本文は簡潔な断定調）/
W4 情報を落とさない（対話ログ・候補・却下は削除せず `candidate → committed / dismissed`
遷移。行削除 API なし）/ W5 権限 fail-closed（document-scoped は
`_ensure_document_viewable/editable`、domain-scoped 共通部品は L層の権限モデル）/
W6 同期パスを重くしない（1応答=1 LLM コール、失敗時は非LLM集約へ縮退）/ W7 監査必須
（`entity_type='deliberation'`）/ W8 数値を見せない（confidence は段階ラベル）/
W9 U層計測（`deliberation:chat` / `deliberation:vision` / `deliberation:cross_corpus`）。

- **ElementRef と2スコープ**: `(scope, element_type, element_id, anchor)`。
  `scope='document'`（1論文からの出現: figure=document_figures.id /
  theory_component・theory_claim=DB UUID / equation=equations.json の equation_id —
  テーブル無しのため `stage_outputs` を索く。**Phase 5（2026-08-01, migration 064）で
  `evidence`（evidence_registry）と `derivation`（derivation_chain）も同方式で解決対象化** —
  document_id 必須。中心移動・文脈レンズ focus・内訳・対話・候補注釈は可、
  位置づけ4レンズ・注釈 commit・共通部品化（identity/standardization）は v1 不可＝422、
  学習者投影（`core/element_context.py`）では navigable を強制 false。正本は
  `element_deliberation_workspace_design.md` §16）と `scope='domain'`（共通部品
  `shared_part` = **L層 `library_entries.id`**。W層は共通部品テーブルを新設しない）。
- **3つの面**: ①内訳・同定（`decomposition.py`、A層成果の読み出しのみ。figure は #496 の
  presentation 分類を同梱）②文脈的位置づけ（`positioning.py` の4レンズ = 論文内 /
  コーパス横断（chunk-proxy ベクトル検索・唯一の新下地。閲覧不可 document は route 層
  `_apply_cross_corpus_gate` で除外）/ 分野の地図 / C層承認・D層疑義）③対話的検討
  （`dialogue.py`。figure は vision。`core/llm.py::generate_conversation_turn` で
  マルチターン + 候補注釈を同一コールの structured output で取得。スキーマ検証失敗は
  注釈なしに縮退・LLM 失敗は `degraded:true` の非LLMフォールバック）。
- **DB（migration 049）**: `deliberation_sessions`（対話ログ・追記のみ）/
  `element_annotations`（`kind ∈ {meaning, decomposition, positioning_note, interpretation,
  identity, standardization}`・`status ∈ {candidate, committed, dismissed}`）。
  FK は element_id に張らない（ポリモーフィック）。孤児掃除は document 削除経路に同乗。
- **コミットルーティング（v1 は3経路）**: `interpretation` → C層 explanation
  (`kind='personal'`) / `meaning`・`decomposition` → `theory_components.summary` /
  `teacher_notes` / `identity` → W-β `create_candidate`。`positioning_note` は 422（後続）。
  W層独自の最終格納庫を持たない（既存構造へ返すハブ）。
- **同一性リンク（Phase W-β, migration 048 `element_identity_links`）**: instance ↔
  shared_part の**非破壊リンク**（KN-2。インスタンス側の表記は書き換えず、共通部品側
  `local_expressions` に出所付き表現を追記）。candidate/confirmed/rejected、一意性は
  `instance_document_id` を含む4列（equation の element_id が論文間で衝突しうるため）。
  `confirmed_links_for_document` が P-2 旅 traversal の読み取り正本。閲覧不可 document 由来の
  リンクは一覧から除外し `hidden_count` を正直に返す。
- **標準化判定（Phase S, migration 050）**: `core/deliberation/standardization/`
  （llm_worker 6系統目アダプタ）が三角測量（LLM 事前知識 + L層凍結版類似 + コーパス反復）→
  `aggregate.decide()` の決定論5語彙（`standard / field_standard / emerging_common / novel /
  unknown`）合成。**LLM 単独主張は unknown（幻覚ガード）**。確定は教員 commit のみで
  `library_entries.standardization_status`（migration 050。draft 編集から書けないガバナンス列、
  語彙の正本は `core/library/schema.py`）へ反映。上限 `STDPART_MAX_CALLS_PER_DAY`（既定10）。
- **コスト上限**: `DELIBERATION_MAX_CALLS_PER_SESSION`（既定8）/
  `DELIBERATION_MAX_CALLS_PER_DAY`（既定40）、fast tier 既定（`DELIBERATION_LLM_MODEL`）。
- **フロント導線**: 4要素型すべてに「深く検討」ボタン（`admin.js` 図モーダル・revisions の
  equation 変更、`admin-lecture-studio.js` の論理要素カード・選択中コンポーネント・主張一覧）。
  モーダルは2ペイン（左=内訳+4レンズ / 右=対話+候補注釈カード confirm/dismiss）。figure は
  #496 のモード別解析ペイン切替 + 「AIで図を再解析」（教員指示付き再解析）を持つ。
- **要素中心コンテキストレンズ（#498）**: overview に `context`（focus/upper/lower、各
  1階層・レーン上限20・relation は動詞語彙＋relation_status(source_backed/candidate/
  confirmed)）を追加。正本は `core/deliberation/context_lens.py`（読み取り専用・非LLM）＋
  `docs/features/element_context_lens_design.md`。上位関係ゼロは unidentified（推測穴埋め
  禁止）。UI は `deliberation.js` の上位/中心/下位レーン＋パンくず中心移動（モーダル非破棄）。
  dialogue grounding にも同じ focus/upper/lower を注入する。文脈上の役割は要素の固定属性に
  保存しない。
- **図の文脈の可読性（2026-09-25・migration なし）**: 図を参照する本文の文（メンション文）を
  `placement.mentions` で出して主役にする（抽出は `core/deliberation/figure_mentions.py`・A層非改変）。
  段落メンション由来の主張は `cited_for_claim`「を述べる本文で参照される」・group `mention_claim`
  （証拠関係 `provides_evidence_for` は caption 由来のみ）/ 親子 claim は親へ畳む / ITEM `full_text` /
  カードの語順は「ITEM → 関係語」（全要素共通）。正本は `element_context_presentation_redesign.md` §11。
- **ガードレール**: `test_deliberation_guardrails.py` / `test_deliberation_positioning.py` /
  `test_deliberation_ui_static.py` / `test_deliberation_annotations.py`（FastAPI 非 import・
  candidate-only・削除 API 不在・権限ゲート・confidence 生値非漏洩・A層非改変）。

### グラフ対話レビュー（教材起点のグラフ確認・承認画面, migration 075, 2026-08-29）

教材管理の各行のグラフアイコンボタン（inline SVG のノード・辺図形。2026-09-06 に `⋯` メニューから
昇格し、📡 レーダーと並ぶ）から開くフルスクリーンモーダル。
理論操作グラフを見取り図に、①構造を見る ②AI と確かめる ③その場で確定する
（component 承認/却下・backing claim 承認）を1画面で行う。正本は
`docs/features/graph_dialogue_review_design.md`（GR1〜GR8・§11 実装記録）。

- **不変条項の要点**: GR1 確定は人間のみ（AI 応答から承認 API を呼ぶ経路なし・プロンプトは
  承認判断の非代行 + 捏造ガードを強制。文体は 2026-09-10 改訂で「留保はラベル・本文は断定調」）/ GR2 A層非改変 / GR3 数値非表示 / GR4 監査は既存
  `AUDIT_ENTITY_COMPONENT` / `AUDIT_ENTITY_CLAIM`（新 entity_type なし）/ GR5 グラフ全体
  対話は1コール・CostGate は W層 `DELIBERATION_MAX_CALLS_*` に相乗り（U層 feature のみ
  `deliberation:graph_chat` を分離。scene は `deliberation` 共用・専用 env なし）/
  GR6 閲覧・対話 = viewable / 承認・却下 = editable / GR7 却下も status 遷移 /
  GR8 グラフ描画の正本はスタジオの lsGraph* 群 — `window.LectureStudio.graphView` として
  公開し、レビュー画面は委譲する（描画ロジックを二重実装しない）。
- **承認 API（遷移専用・新設2本）**: `POST /api/admin/theory-components/{id}/approve`
  （内容フィールド非変更。承認可能性 = name・source_chunks・inputs/outputs 非空 +
  全項目に出典、をサーバ強制 — 満たさなければ 422 事実文）と
  `POST /api/admin/claims/{id}/review`（body `{review_status}`・許可4語彙のみ）。
  **component の遷移実体は `_transition_component_review`（status 系の列だけを UPDATE・
  監査は実行者付き・却下伝播あり）** — `_dump_model` 往復のフル UPDATE は
  component_type CHECK 違反と source_scope（legacy_ids / figure_id）破壊を起こすため
  使わない（設計書 §11.1）。claim 側の遷移副作用（監査・却下伝播・承認時の R層
  item オーサリング起動）は `_apply_claim_review_side_effects` に抽出しフル upsert と共通。
  **権限は `_ensure_component_editable`（document 単位が主経路・course フォールバック）** —
  既存 `/reject` も同ゲートに是正済み（course_id 無しのパイプライン component が 404 に
  なる旧バグの解消）。非 UUID の component/claim id（集約 main ノード等）は
  `_is_db_uuid` で 404 に落とす。フル PUT / PATCH（upsert）は非改変。
  **stored graph のノード review_status は、人間の判断（approved/rejected 等）のとき
  live の `theory_components.review_status` が焼き込み値に勝つ**
  （`_normalize_stored_component_graph` + core `merge_live_review_statuses` — これが
  無いと承認してもレビューループが閉じない）。
- **根拠 claim の読み時解決は DB → artifact の2段（2026-09-02・migration なし）**:
  グラフのノードが参照する claim ID には `theory_claims` に**行が無い**ものがある
  （ClaimObjectBuilder の atomic rewrite 子 claim と式由来の合成 claim `synth_claim_*`。
  `persist_qualified_claims` は qualified_spans しか永続化しない — claim_objects を
  永続化するかはオーナー判断の別件）。`_resolve_claim_reference_index` は DB で
  解決できない ID を `claim_object_builder` artifact から解決し、エントリに
  `resolution="db"|"artifact"` を付ける（artifact は `claim_id=""` / `origin` =
  equation_synthesis | atomic_rewrite | claim_object / 親 span claim が DB にあれば
  `parent_claim_id` + `parent_review_status`。追加 SQL なし・confidence と reason は
  載せない）。UI は artifact 由来を**隠さず本文を出したうえで「未承認（解析結果）」**
  と明示し、親があれば「元の主張を承認」（既存アンカー `graph-review.claim-approve`
  再利用）へ導く。「承認状態で根拠を隠す」設計にはしない（設計書 §14）。
  **claim 本文の数式（2026-09-03・§14.1）**: 式由来合成 claim の記号は生成時に
  `equation_claim_synthesis._math()` が `$...$` で区切る（concept 名は素の記号のまま）。
  旧 artifact は `_delimit_synth_claim_math`（origin=equation_synthesis・`$` 無しの本文に
  concept 名を長い順に包む読み時投影・書き込みなし）で補い、snippet 切り詰めは `$` 区間を
  割らない。表示は `graphView.inlineMathHtml`（`lsInlineMathHtml` = `$..$` / `\(..\)` /
  `$$..$$` を `lsRenderKatex` で描く共有ヘルパ。preserveMath の4本目を作らない）を
  `admin-graph-review.js::richText` が使い、studio 側のラベル経路は `$` 区切りだけ剥がす
  （ElementCard は symbol 型以外のラベルに数式描画をしない）。
- **グラフ全体対話**: `core/deliberation/graph_dialogue.py`（FastAPI 非 import）。
  疑似要素型 `document_graph`（migration 075 = `deliberation_sessions.element_type` CHECK
  への追加のみ。**`element_annotations` の CHECK と `ElementRef`/`ELEMENT_TYPES` は
  非改変** — overview / context / annotations / identity の対象にしない）。grounding は
  最新 `theory_component_graphs` からの非LLM 決定論投影（main バックボーン + 関係 +
  式の詳細層の規模 + 未レビュー一覧 + validation + narrative）。グラフ未構築は 422。
  **候補注釈を生成しない**（要素単位の注釈はノード対話 = 既存 W層 sessions の責務）。
  API は `POST /api/admin/deliberation/documents/{id}/graph-sessions`（get-or-create。
  `?force_new=true` = セッション上限到達後の再開手段・旧履歴は保持）+
  `.../graph-sessions/{sid}/messages`（CostGate 消費は全 422 経路の後）。
- **UI**: `admin-graph-review.js`（ES5・`window.GraphReview`・DI 注入）。層トグル・
  未レビューのみ強調（非該当は薄く残す）・「次の未レビューへ」ナビ・ノード詳細
  （承認/却下/深く検討 + 根拠 claim 行の承認。claim の DB UUID / review_status は
  `reference_index.claims` に additive 追加済み）・チャット2タブ（ノード = W層セッション
  再利用 / グラフ全体）。アンカーは `materials.row-graph-review` + `graph-review.*`
  （§11.1 の open-deliberation / new-chat と §12 の voice を含む。**正確な件数は
  `test_admin_help_ui_anchors.py` が正**）+ マニュアル
  `docs/manual/teacher/26-admin-graph-review.md`。
- **音声対話（§12 追補・2026-08-29・migration なし）**: チャットのハンズフリー入出力。
  API 2本 `POST /api/admin/deliberation/voice/{transcribe,speak}`（`_require_teacher`・
  DB 非変更・読み上げ前に `core.tts.strip_text_for_speech`）+ day-only CostGate
  `dialogue.check_and_count_voice_call`（STT/TTS 共通・env
  `DELIBERATION_VOICE_MAX_CALLS_PER_DAY` 既定200。**GR5 の対話上限とは独立**）+
  U層 feature `deliberation:voice_stt` / `deliberation:voice_tts`（読み取り専用の音声
  scene に束ねる。学習側 `learning:voice_*` と混ぜない）。フロントは DOM 非依存エンジン
  `admin-voice-chat.js`（ES5・`window.AdminVoiceChat`。**学習側 app.js は非改変**）で、
  `admin-graph-review.js` は 🎤 トグル（`graph-review.voice`）と
  `sendChatText` への配線だけを持つ。429 でループ停止・close でマイク解放・数値非表示。
  **音声から承認 API を呼ぶ経路は作らない（GR1）**。
- **応答文体の改訂 — 留保はラベルで（§15・2026-09-10・migration なし）**: 教員の指摘
  「数式が生 LaTeX / 読み上げが書き言葉のまま / 文ごとの「可能性があります」が聞きづらい」に
  対するオーナー裁定。①文ごとの仮説文体をやめ、不確かさは返答全体に付く固定ラベル
  `label_vocab.AI_READING_LABEL`「AIの読み（未確認）」で示す（`stance_label` として応答に載せ、
  UI は非操作チップで描く・保存も読み上げもしない）。GR1 の承認判断の非代行・捏造ガード・
  数値禁止は不変。W層 `dialogue.py` も同じ契約（W3 改訂）。②`response_mode: "text"|"spoken"`
  （音声経路のみ spoken）— 同一の1コールの structured output に聞き手向け `spoken`（結論先・
  3〜5文・箇条書きと LaTeX なし・数式は言葉で）を足し、TTS は `spoken || reply` を読む。
  LLM 回数・CostGate 不変。③数式は `$…$` に統一し、吹き出しは `richText` で描く。
  ④制御文字の衛生: `core/text_hygiene.py::strip_control_sequences`（ANSI・`[0m` 残骸・C0）を
  LLM 応答・画面文脈の事実文・論文層 snippet に適用し、`strip_text_for_speech` は `\(…\)` も除去。
- **読みやすさ — 層状レイアウトと配置の記憶（§17 追補・2026-09-17・migration / API / LLM
  いずれも増やさない）**: ①`lsGraphLayoutPositions`（graphView の正本 = 原稿スタジオと共有）を
  **層状レイアウト**に書き換え。段は構造（辺）だけから決める — 弱い辺（`UNCERTAIN_DUE_TO` /
  `RELATED_TO`）は段の決定に使わない / 後退辺を落とした DAG の最長路で段を決め**深さに上限を
  置かない**（旧実装の `Math.min(4, …)` が式の詳細層の 30 ノード中 28 個を一段に潰していた）/
  段内はバリセンタ法で交差を減らす（初期順は `display_order`。特定論文の語彙で並べる
  `lsGraphNodeSortKey` と語彙から段を決める `lsGraphNodeLevel` は撤去 — domain-independent）/
  連結成分は横に並べ、辺を持たないノードは格子に畳む。②教員がドラッグで動かしたノードの位置を
  `localStorage`（`eg_graph_review_layout:{document_id}`・教材単位・node_id は層をまたいで
  一意なので層で分けない・上限600）に控え、描画時に自動レイアウトへ重ねる。**サーバへ送らない**
  （端末で見るときの都合であって共有物ではない — 保存 API も列も作らない）。出口は
  「配置を元に戻す」（アンカー `graph-review.reset-layout`）。保存できない環境では黙って自動配置。
- **対話の読みやすさ — 論文の事実と処理の記録を分ける（§18 追補・2026-09-22・migration / API /
  LLM コールいずれも増やさない）**: 応答冒頭に「AIの読み（未確認）：」が二重に出て読み上げも
  そこから始まり、末尾に「未レビューのノードや式詳細は多数ありますが…」が付いていた
  （オーナー報告）。原因は**材料の混在** — grounding が「論文自体についての事実」と「システムが
  論文を処理したときの記録」（レビュー状態・検証記録・展開しなかった層・省略・件数）を1つの
  平らな一覧で渡し、未レビュー欄には式の詳細層のノード名まで数十行並べていた。**混ざる材料を
  渡さないのが先で、プロンプトの禁止はその後**。①`graph_grounding_to_text` を2区画に分割 —
  `[この論文の理論構成]` / `[構成どうしの関係]` / `[グラフの読み方]`（**原文の裏付けはここに
  残す** = 推定を確定として語らせない）と `[解析・レビューの記録（…教員がこの点を尋ねたときだけ
  使ってください）]`。名前で挙げる未レビューは**論文区画と同じ母集合（主グラフ）だけ**、詳細層は
  1行に集約、**数（ノード数・残り件数）は渡さない**（「多数ありますが」の出所）。②プロンプトは
  禁止の列挙ではなく区画の使い分けを宣言（「既定では前者だけを使って答えてください」+ 概要志向
  「全体像をおおづかみに」「5文程度」）。§15 の契約フレーズは逐語のまま。③ラベルは「画面が
  自動で表示します。返答本文にラベルを書かないでください」+ `core/llm_worker/chat_turn.py::
  strip_stance_prefix` が `reply` / `spoken` の**先頭**の `stance_label` を落とす（要素対話にも
  効く・文中は残す）。④網羅性の常在表示は会話の最後の1枚のラベル
  `label_vocab.REVIEW_PENDING_LABEL` =「未レビューの要素あり」（JS は逐語ミラー・グラフ状態
  からの読み時導出・保存しない・件数なし）。**新しい AI 対話の grounding を作るときは、論文の
  事実と処理・レビューの記録を同じ区画に混ぜない。**
- **ガードレール**: `test_graph_review_{core,api,guardrails,ui_static}.py` +
  `test_graph_review_voice_api.py` + `test_llm_worker_stance_prefix.py`。
- **非スコープ（v1）**: 一括承認 / edge の承認 / equation・evidence ノードの承認 /
  G層 To-Do ルール（恒常点灯するため運用実測後に判断）/ 学習者向け表示。

### グラフの論文層（Paper Layer — フレームに論文を肉付けする層, migration なし, 2026-09-03）

理論操作グラフは #308 の規律で main ラベルが theory stage 名に固定されているため、
「このノードは論文の何か」がグラフ単体では読めない。本層は **フレーム（graph_json）を
触らず・保存せず・LLM を呼ばず**、既存 artifact（document_structure / equation_semantics /
evidence_registry / claim_object_builder / symbol_registry / derivation_chain /
figure_table_semantics / paper_skeleton / thesis_reconstruction / component_assembly）と
`element_explanations`（contextual）・`document_figures` を読み時に join して、
①フレーム→論文（ノードごとの「論文側の顔」）②論文→フレーム（章立て・式番号・図番号の
論文順の背骨にノードを吊る）③被覆（フレームに掛かっていない章・式・図・claim）を
1つの DTO で返す。正本は `docs/features/graph_paper_layer_design.md`（PL1〜PL8・§3 DTO 契約・
§10 実装記録）。

- **不変条項の要点**: PL1 フレーム非改変（graph_json・#308 ラベル規律・成果テーブルの列に
  触れない）/ PL2 決定論・非LLM / PL3 リンクの無いものに対応を推定しない（章の解決は
  式の `source_location.section_id` → evidence `source.section_id` → claim `section_id` →
  `block_id` → `document_structure.blocks[].section_id` の実所在のみ。無ければ `unlocated`）/
  PL4 数値非表示（confidence / weight / candidate_score / qualification_reason を DTO に
  載せない・件数バッジなし）/ PL5 承認オブジェクトを増やさない（承認は component / claim
  のまま）/ PL6 権限 = document viewable / PL7 内部 ID（`eq_op_*` / `theory_op_*` / `ev_*`）を
  表示ラベルに使わない（式は印字番号「式 (12)」、章は見出し、図表は `figure_label`）/
  PL8 fail-soft（artifact 欠落ごとに `facts[]` へ事実文1行・グラフ未構築は `available:false`）。
- **core**: `backend/core/graph_paper_layer/`（schema / builder。FastAPI・sqlalchemy・LLM
  非 import の純関数 `build_paper_layer(graph, artifacts, *, figure_rows, explanation_rows)`。
  入力を mutate しない）。結び付けの粒度は **式の詳細層（detail）**、main は
  `member_component_ids` の合算（多対多を隠さない）。図は `FigureRecord.linked_claim_ids` ∩
  ノード claim → `document_figures` 行を `normalize_figure_join_key` の二段キーで照合。
  thesis 上の役割は `thesis_ref`（`central_thesis` / `support:{section}:{idx}`）+
  `label_vocab.SUPPORT_SECTION_LABELS`（新しい訳語表を作らない）。
- **API**: `GET /api/admin/documents/{document_id}/paper-layer`（`routes/theory_components.py`・
  TEACHER + `_ensure_document_viewable`）。既存 `component-graph` レスポンスは不変（別
  エンドポイント・レビュー画面が遅延取得）。builder 例外は 500 にせず `available:false` +
  事実文で 200。
- **UI**（`admin-graph-review.js`）: ツールバー「表示: グラフ | 論文の順」
  （`graph-review.paper-view`）で左ペインを章アウトライン（章 → ノード・式・図表チップ、
  ノードの無い章は「このフレームには掛かっていません」、末尾に被覆）に切替。右ペイン詳細に
  「論文での対応」区画（`graph-review.paper-facing`: narrative_role → 位置 → thesis 役割 →
  式 → 逐語引用 → 図表 → 記号 → 導出 → contextual 説明 → component 要約）。既存の承認・
  却下・claim 承認・チャットは非改変。数式は `richText`（graphView.inlineMathHtml）のみ。
- **ガードレール**: `test_graph_paper_layer_{core,api,guardrails}.py` +
  `test_graph_review_ui_static.py::TestPaperLayer`。
- **非スコープ（v1）**: 学習者向け表示 / 論文層の保存 / LLM による章推定・一段落説明
  （Phase 1 — まず contextual 説明の join で足りるか実測）/ 被覆の下流（G層・候補化 = Phase 2）/
  図画像のインライン表示。

### 個人化5フェーズ（討論由来、migration なし、2026-08-15）

`docs/architecture/ai_assistant_personalization_debate_2026-08-15.md` の討論から出た5提案を、
既存機構の薄い拡張として同日に実装した層群。計画は `docs/architecture/personalization_implementation_plan.md`、
各フェーズの正本設計書は下記（すべて「実装済み」・§実装記録あり）。いずれも新テーブルなし・
数値非表示・本人のみ可視・AI は候補提示までの各層不変条項を継承する。

- **Phase 1 主権台帳 v1「わたしの記録」**（`trace_registry_sovereignty_ledger_design.md`）:
  `core/trace_registry.py`（kind 登録簿の正本）+ `core/trace_ledger.py` + `routes/my_records.py`
  （GET のみ・本人のみ）。詳細は下記「横断基盤」の `trace_registry.py` 項。
- **Phase 2 帰還の扉**（`return_door_design.md`）: `core/cycle/schema.py` の `ROLE_LEAVE_NOTE`
  （INTENTION_ROLES 4値化）/ `core/cycle/derive.py::build_return_door` / `build_todays_words` /
  `routes/cycle.py` の GET `return-door`・`todays-words`。フロントは `discuss.js` の書き置き欄 +
  逐語トレイ、`app.js` の扉インレイ `#return-door` と欄外の印 `#margin-marks`（上限12・
  `map_excluded` 除外・トグルは localStorage `eg_margin_marks:<courseId>`）。扉の last_tension は
  `map_excluded` を意図的に尊重しない（扉は地図ではなく本人の言葉の再提示）。アンカー
  `material.return-door`。
- **Phase 3 構造の降下路（足場ダイヤル・楽屋）**（`structure_descent_design.md`）:
  `backend/core/descent/`（`engine.py::build_ladder` / `build_backstage_path`、`resolve.py`）+
  `routes/descent.py`（GET `ladder`・`backstage-path`、受講ゲート・element_type 422）。楽屋の
  痕跡は kind `backstage_question`（登録簿宣言・教員集約から除外・`entry_mode:'discuss'` を
  焼き込まない）。`learning_chat` は `_is_backstage` をハンドラ冒頭で判定し、楽屋では
  `action` / `atlas_context` を無効化・`anchor_confirm` を出さない。楽屋の notation_patterns
  段は明示 cartridge のみ（`load_cartridge(None)` の既定カートリッジ縮退を踏まない）。
  アンカー `material.descent-ladder`。
- **Phase 4 宣言された弁と静かな計器（教員支援）**（`teacher_triage_instruments_design.md`）:
  `core/teacher_triage.py`（説明レビューキュー / R層 review-queue の `sort=load` — 台帳の
  負荷度による安定ソート・導出不能は末尾・`sort` 不正値 422・course 混在時は全件導出不能扱い）/
  `core/llm_usage/forecast.py`（`GET /api/admin/llm-usage/forecast[/documents/{id}]`、4カウンタ
  最小残数の近似・`{show, message}` のみ・`daily_limit <= 0` は無効化扱いで除外）/
  `core/lecture_wm.py`（preview-split の optional `document_id` で WM レンズ相乗り・
  `label_vocab.WM_INTERACTION` 3段・縮退文はサーバ fact `WM_DEGRADED_NOTICE` に一本化）。
- **Phase 5 ゼミ前ブリーフと鏡面化**（`seminar_brief_mirroring_design.md`）:
  `core/doubt/seminar_brief.py`（4区画 `fragile_assumptions` / `single_support_lines` /
  `clear_skies` / `learner_handoff`、SL1 閉世界語彙のガードレール対象。2026-10-01: 同文面の項目は式名で区別するか 1 行に畳み・
  自分の主張を自分の支持線に数えない・`learner_handoff` は k-匿名の素朴な問いの集約（名前とレンジのみ）を出す — IK-0593）+ `routes/seminar_brief.py`
  （GET 1本・権限2段ゲート）+ 教材行 ⋯ メニュー「ゼミ前ブリーフ…」。鏡面化は
  `_get_discuss_system_prompt` の 〔鏡〕 契約 + `core/discuss/mirroring.py::extract_mirror`
  （鏡文中の**すべて**の「」引用が学習者の直前発話の逐語部分文字列であること・最短2文字・
  不合格はマーカー剥がしの縮退）+ `LearningChatResponse.mirror` + `app.js` の `.mirror-block`。
- **ガードレール**: `test_return_door_{core,api,ui_static}.py` / `test_descent_{core,guardrails,api,ui_static}.py` /
  `test_teacher_triage_{core,api}.py` / `test_quiet_instruments_{core,ui_static}.py` /
  `test_seminar_brief_{api,ui_static}.py` / `test_mirroring_prompt_guardrails.py` / `test_mirroring_ui_static.py`。

### 制度指標カタログ（Indicator Governance, migration なし, 2026-09-04）

集約計器（教員・管理者が値を読む指標）の**定義・目的・宛先・粒度・出所・保持・非利用・
副作用レビュー**を1つの機械可読カタログに宣言し、**学習者を含む全当事者に公開**する層。
正本は `docs/features/indicator_governance_design.md`（IG1〜IG5・§9 実装記録）。vision §6
**改訂原則4**（「数値を見せない」→「数値の用途と粒度を統治する」）の実装。

- **不変条項の要点**: IG1 値の宛先は変えない・定義だけを公開する（カタログは値を1つも
  持たず、`GET /api/indicators` の依存は `_get_current_user` で **`_require_teacher` では
  ない**。各計器の値は従来どおり各 API のロールゲートの内側）/ IG2 非利用4項目
  （`ranking` / `grading` / `recommendation` / `auto_gate`）は `IndicatorSpec.__post_init__`
  が全 spec に強制（「この計器だけは成績に使う」spec は書けない）/ IG3 個人ランキング・
  自動ゲートを作らない（discuss 観測 DO5 の一般化）/ IG4 カタログに無い集約 API を
  新設しない（教員・管理者に集約を見せる経路を足したらカタログにも1件足す）/
  IG5 定義の変更は設計書とカタログの両方に記録する。
- **実装**: `backend/core/indicator_catalog.py`（**カタログ本体の正本**。FastAPI /
  sqlalchemy / `core.llm` 非 import。粒度語彙5種 = `aggregate_k_anonymous` /
  `aggregate_system` / `self_only` / `per_item_no_person` / `per_account_operational`。
  k の正本は `core/privacy.py::K_ANONYMITY`）+ `backend/api/routes/indicators.py`
  （`GET /api/indicators` / `GET /api/indicators/{indicator_id}`。**書き込みメソッドを
  作らない** — カタログはコードが正本）+ `frontend/public/js/admin-indicators.js`
  （ES5・`window.AdminIndicators`・DI 注入。`mount()` が事実文1行を差し込むだけで、
  カタログ取得失敗時は**何も描かない** fail-soft）。
- **nginx**: `/api/indicators/` と末尾スラッシュなしの `= /api/indicators` の2 location が
  `frontend/nginx.conf` に必須（欠けると SPA フォールバックが index.html を 200 で返す —
  `/api/atlas` と同じ事故形）。
- **既存計器レスポンス**への追加は、キー集合をテストで固定していない経路にだけトップレベル
  `indicator_id` を足す**ルート層**の変更に留める（core の集計関数の戻り値契約は変えない）。
- **UI 配置**は計器が実際に描かれる箇所（LLM使用量 / discuss 観測状況 / 関心集約）。事実の
  段落であって操作要素ではないため `data-ui-anchor` は付けない。**学習者側の UI 変更はなく**、
  学習者への言明はマニュアル（student/ の節）に置く。
- **ガードレール**: `test_indicator_catalog{,_guardrails}.py` / `test_indicators_api.py`
  （core の純粋性・全 spec の `route` が実在の登録済みパスであること・IG4 の集約経路網羅・
  公開ビューに値らしいキーが再帰的に無いこと・`_require_teacher` 不使用・全 `label` が
  マニュアル節に逐語で現れること・JS がカタログから数値を読まないこと）。

### 確定文脈の記帳（`decision_context`, migration なし, 2026-09-04）

一括確定（「次へ＝承認」型・「選択したN件を承認」型）を、**後から再構成・異議申立できる
手続**としてのみ成立させるための監査ブロック。正本は
`docs/features/decision_context_design.md`（DC1〜DC4・§8 実装記録）。vision §6 **改訂原則1**
（確定は十分な能力・情報・時間・拒否権を持つ人間の判断を含み、再構成可能な手続にのみ与える）
の実装で、automation bias / moral crumple zone への具体的な歯止め。

- **不変条項の要点**: DC1 一括確定は `decision_context` 無しに記帳しない（ガードレールが
  各経路のソースを構造検査）/ DC2 提示（`presented`）と適用（`applied`）は別キーで持ち、
  一致は**集合比較で導出**する（呼び出し側が「一致した」と申告できない。表示上限で切り
  詰めた事実は `truncated`）/ DC3 代替の無い確定は記帳できない（`alternatives_available`
  が空なら `ValueError`。`decline_possible` は引数ではなく導出値）/ DC4 クライアントの
  来歴申告は `client_reported` に隔離し、未指定なら載せない。
- **実装**: `backend/core/decision_context.py`（`build_decision_context(...) -> dict` /
  `attach_decision_context(...)`。FastAPI / sqlalchemy / pydantic / openai 非 import・SQL を
  書かない）。**新テーブル・新 `entity_type` を作らない** — 既存 `theory_review_events` の
  `metadata` JSONB に1ブロック足すだけ。数値（`confidence` / `weight` / `score`）は載せない。
- **適用済みの2経路**: ①リリース前の確認 ステップ2「この配置で次へ」
  （`POST /api/admin/landscape/courses/{course_id}/placements/accept`、`basis`
  `release_review.placements`）②説明レビューキューの一括承認・一括却下
  （`POST /api/admin/documents/{document_id}/element-explanations/bulk-review`、`basis`
  `explanation_review.bulk`）。**段階適用中**で、単発の承認・骨格の凍結・コース公開・
  学習者側の確定は未適用（着手時は設計書 §4 に節を足し `basis` 定数を1本足す）。
- **UI**（リリース前の確認）: 各行に根拠の逐語引用の折りたたみ（`release-review.evidence`。
  引用が無い行でも折りたたみは出し「引用が残っていません」と事実で書く — 無い行だけ静かに
  欠けると「見た／見ていない」が再構成できない）+ 再審経路の事実文 + 提示と適用の一致の
  事実文（差があっても公開は止めない = RR7）。
- **ガードレール**: `test_decision_context{,_guardrails}.py` + 経路側の
  `test_release_review.py` / `test_teacher_triage_api.py`。

### 可視性6軸の宣言（disclosure_axes, migration なし, 2026-09-10）

データ種別ごとに「誰に見えて、名前が出るか、引用できるか、評価に使うか、**外部の AI に
渡るか**、いつ撤回できるか」の6軸を宣言し、**学習者を含む全当事者に公開**する層。正本は
`docs/features/disclosure_axes_design.md`（DA1〜DA6・§7 実装記録）。vision §5.4「可視性は
一軸に畳まない」の実装で、制度指標カタログ（IG1）が計器の定義に対して行ったことを可視性
そのものに対して行う（第5軸は従来「常に渡る」で固定・学習者向け記述ゼロだった）。

- **不変条項の要点**: DA1 宣言は現物から確認できることだけ（`basis` に挙げた実装を読んで
  書く。ガードレールが `basis` のファイル実在を検査）/ DA2 **AI 通過点の宛先は provider
  だけ**（モデル名・トークン数・金額を書かない = `FORBIDDEN_DESTINATION_TERMS` を
  `__post_init__` で強制。provider はカタログに焼き込まず実行時の `llm_provider` から解決 —
  `note` は `{provider}` プレースホルダのみ）/ DA3 ロールゲートを掛けない
  （`_get_current_user`。送っている当事者が読めない告知は告知ではない）/ DA4 学習者向け
  文言に内部名を出さない（`LEARNER_TEXT_DENYLIST` = help_kb の `STUDENT_DENYLIST` の
  ミラー。包含関係はガードレールが固定 — core の推移的純粋性を崩さないため import しない）/
  DA5 **同意を装わない**（書き込みメソッドなし・同意ボタン / チェックボックス / モーダルを
  作らない。初回告知カードはオーナー判断 D4 で未決 = 非スコープ）/ DA6 外部 AI を**通らない**
  経路も同じ表に書く（`without_ai`。学習者向け spec では非空を `validate_catalog()` が強制）。
- **core**: `backend/core/disclosure_axes.py`（FastAPI / sqlalchemy / LLM 非 import の純宣言・
  **値を1つも持たない**。`indicator_catalog.py` と同じ作法）。軸は vision §5.4 の6つに固定し
  （`audience` / `name_disclosure` / `reuse` / `evaluation_use` / `external_transfer` /
  `withdrawal`）、`retention` / `aggregation` / `portability` は軸に昇格させず補足3項目として
  持つ。data_kind は6種（`learning_chat` / `learner_traces` / `check_answers` /
  `course_materials` / `teacher_reviews` / `account`）で、値は既存の正本
  （`trace_registry` の露出3宣言・`privacy.K_ANONYMITY`・`llm_policy` の provider・
  `account_lifecycle` の PURGE/RETAIN）から導く。`ai_touchpoints[].feature` は
  `llm_usage/schema.py::KNOWN_FEATURES` の要素であることをガードレールが固定する。
- **API**: `GET /api/disclosure` / `GET /api/disclosure/{data_kind}`
  （`backend/api/routes/disclosure.py`・main.py 直接登録・書き込みなし）。`frontend/nginx.conf`
  に `/api/disclosure/` と `= /api/disclosure` の2 location が必須（`/api/indicators` と同じ
  事故形）。
- **常設の事実文**: `frontend/public/js/disclosure-note.js`（ES5・`window.DisclosureNote`）が
  静的担体 `data-disclosure-note` と動的 `mount(container, data_kind)` の両方を埋める。
  **文言をフロントに焼き込まない**（サーバの `note` をそのまま描く）・取得失敗時は何も
  描かない fail-soft・ポーリングなし・警告色にしない。配置は学習 composer / 音声パネル /
  discuss の予想枠 / Copilot / W層 / グラフレビュー / コースビルダー。事実の段落なので
  `data-ui-anchor` は付けない（`admin-indicators.js` と同じ規律）。学習画面は
  `flex: 0 0 auto` の下段に1行（`test_learning_layout_static.py` の規律）。
- **マニュアル**: `docs/manual/student/02-student.md` §18（`{#disclosure}`）/
  `docs/manual/teacher/10-admin-common.md`（`{#disclosure}`）。全 `label` がマニュアルに
  逐語で現れることをガードレールが固定する。
- **ガードレール**: `test_disclosure_axes{,_guardrails}.py` / `test_disclosure_api.py`。
- **非スコープ（v1）**: 初回1回の告知カード（D4）/ 本人向け AI 通過点履歴
  （`GET /api/me/ai-touchpoints`）/ opt-out（外部 AI を通さない学習モード）/ 第1軸の学習者側
  （引き受けの段）・第2軸の帰属と開示の分離・第3軸の条件付き再利用（**宣言**の層であって
  可視性の選択肢を増やす層ではない）。

### 表示投影層（Display Projection, migration なし, 2026-09-30）

学習者向けの全ルートの戻り値を**1つの射影**に通し、解析層の内部 ID（`eq_blk_*` / `eq_tex_*` /
`claim_span_*` / `theory_op_*` / `ev_*` / `synth_claim_*` / `sym_N` / `k1:` / UUID ラベル）・生の数値
（confidence / weight / score / 件数）・英語の生成ラベル文を画面に出さない層。正本は
`docs/features/display_projection_design.md`（DP1〜DP6・§6 実装記録）。

- **語彙の正本は `backend/core/display_projection.py`**（FastAPI / sqlalchemy / LLM / pydantic 非 import）:
  統合語彙 `INTERNAL_ID_TOKEN_RE`（論文の式番号 `eq_12` / `eq_2_7` は除外）・`FORBIDDEN_KEYS_LEARNER` /
  `FORBIDDEN_KEYS_TEACHER`・番地キー `ID_KEY_RE`（値を遮断しない）・表示キー・`LABEL_KEYS`（英語生成文の
  置換対象）・`UNIDENTIFIED_ELEMENT_TEXT`・`project_for_learner` / `project_for_teacher`。旧遮断器
  （learner_context_common / deliberation.labels / theory_modules.schema / graph_paper_layer.schema /
  course_content_builder / reference_health / discuss.opening / doubt.seminar_brief）は判定を変えずに
  ここの系統別定数を参照する（ガードレールが同一オブジェクトを検査）。
- **`backend/api/display_route.py::LearnerDisplayRoute`**: ルーター 15 本が `route_class=` に持ち、
  エンドポイントの戻り値を直列化の前に射影する（Response・None は素通し・射影失敗は元の値 = DP6）。
  SSE の `final` は `project_learner_model` を通す（`_sse_frame("final", response.model_dump())` の字面は不変）。
- 値全体が 1 トークンの内部 ID は**表示キーでだけ**置き換え、`chain` / `edges` / `footprints` のような
  番地の列は残す（DP3）。本文中の埋め込み参照（`![[component:comp_001]]` / `![[equation: [[eq_x]] ]]` /
  `[[FORMULA_3]]`、`EMBED_MARKER_RE`）の内側と、`*_url` / `*_src` / `*_href` / `*_path` キー・`/api/` か
  `http(s)://` で始まる値は番地として遮断しない（図の画像・教材の埋め込みが引けなくなるため）。
  英語生成文の置換は `LABEL_KEYS` かつ定型の目印を持ち、既知の `element_type` を持つ項目だけ
  （論文タイトルは残す・`response_space` / `next_actions` / `sources` / `options` の選択肢は畳まない）。
  応答本文が置き換わるため、履歴の出典メタの復元（`_rehydrate_history_sources`）は assistant `id` →
  `reply_to_id` → 本文の順に突き合わせる。
- **新しい学習者向けルートは `LearnerDisplayRoute` を持つルーターに置く・遮断語彙（内部 ID の正規表現・
  禁止キー集合）を再定義しない**。対象外は auth / groups / export / indicators / disclosure。
- **教員向け（DP7, 2026-10-01）: 名指しの面（グラフレビュー・論文の順・理論モジュール・ゼミ前ブリーフ・W層の要素文脈・
  グラフ全体対話）は `project_for_teacher` を通す** — 専用ルーターは `route_class=TeacherDisplayRoute`、admin ルーターに
  同居する面はエンドポイントで `project_teacher_dto` / `_teacher_view` を呼ぶ（admin ルーター全体には掛けない）。
- ガードレール: `test_display_projection_{guardrails,core}.py`（全学習者ルートの route class・
  response_model・語彙・純粋性・委譲の同一性・リーク走査）。

### 画面文脈アダプター（Assistant Screen Adapter, SA層, migration なし, 2026-09-06）

各画面の AI 対話（テキスト・音声）に「教員がいま画面で選んでいるもの」を渡す層。**画面は
参照だけを渡し、サーバが既存の権限ゲート付き core でそれを解決して当該ターンの入力に足す**。
正本は `docs/features/assistant_screen_adapter_design.md`（SA1〜SA7・§10 実装記録）。
第1適用先はグラフレビュー（ノード対話 = W層セッション / グラフ全体対話）で、論文層
（`core/graph_paper_layer`）の DTO を解決器が事実文にする。

- **不変条項の要点**: SA1 画面は参照のみ（ID・種別・表示モード・見えている項目の ID と40字
  以内の題名。描画テキスト・数値・DTO 本体を送らない）/ SA2 解決はサーバ側・既存の権限
  ゲート付き経路のみ（権限外・不在は静かに落とす）/ SA3 決定論・非LLM・事前解決（LLM に
  取得ツールを持たせない。1ターン1コール・CostGate 不変）/ SA4 数値・内部 ID 非表示
  （`graph_paper_layer.schema.FORBIDDEN_KEYS` / PL7 継承）/ SA5 読み取り専用（書き込み経路
  なし・音声も同じ）/ SA6 `screen_context` は保存しない（message・session・監査に永続化しない
  — W層 `selected_context` と同じ位置・同じ規約）/ SA7 プロンプト予算はコード定数
  （`MAX_BLOCK_CHARS` と解決器ごとの項目上限。env で緩めない）。
- **core（`backend/core/assistant_context/`、FastAPI / sqlalchemy / LLM 非 import）**:
  `schema.py`（`ScreenContext` / `normalize_screen_context` = 未知 screen は None・上限で
  切り詰め・例外を出さない / `BLOCK_HEADER` / `MAX_BLOCK_CHARS`）/ `registry.py`
  （`register(screen, kind, resolver)` / `resolve(ctx, sources) -> facts[]` / `render_block`）/
  `resolvers/graph_review.py`（kind `graph_node` = 選択ノードの章・式・逐語引用・図表・記号・
  導出・中心命題での役割・contextual 説明 / `document_graph` = 章→ノードの背骨 + 被覆のラベル
  列挙（件数なし）/ `view` = 表示モードの事実1行）。解決器は入力を mutate せず例外を外に出さない。
- **契約**: フロントは `window.<Screen>.getScreenContext()` を
  `{screen, selection, view, visible_entities}` の統一形で公開し（グラフレビューは
  `window.GraphReview.getScreenContext`）、送信ボディの optional `screen_context` に載せる。
  route（`routes/deliberation.py` の要素対話 / グラフ全体対話 messages）は
  `selection.document_id` がセッションの document と一致するときだけ解決し、結果ブロックを
  `llm_user_content` の先頭に prepend（`selected_context` より前・当該ターンのみ）。**保存する
  `message.content` は不変**。sources の組み立ては `routes/theory_components.py::
  build_paper_layer_for_document`（GET paper-layer と同一経路）に一本化 — 二重実装しない。
- **Phase 4 = 学習チャット（`screen="learning"`, 2026-09-12 実装・migration なし・新エンドポイント
  なし・LLM 回数不変）**: 正本は同設計書 §11（実装記録 §11.15）。段階導入のうち **4-a（選択
  テキストの注入）/ 4-b（`element` + `view`）/ 4-d（`verification` + `placement`）が出荷済みで、
  4-c（`topic` / `visible`）は保留（2026-09-30 再確認: スライド位置・復元式の印が grounding に載らない件は IK-0577 で未解決）**（ガードレールが「登録 kind は element/verification/
  placement/view の4つだけ・`resolve_topic` / `resolve_visible` が定義されていない」ことを AST で
  固定。フロントは `visible_entities` を契約どおり送るがサーバは正規化して捨てる）。
  core は `resolvers/learning.py`（4解決器。`learner_context_common` からは
  `contains_internal_id` / `is_internal_id_label` の純関数のみ import）+ `selection.py`
  （選択逐語は制御文字除去 → 600字 → 空白正規化の部分文字列一致で「一致を確認済み」／
  「一致は確認できていません」を**必ず併記**・不一致でも落とさない）。`registry.py` は
  `render_block(..., *, header, max_chars)` / `resolve(..., *, kinds)` の additive kwarg で、
  既定は Phase 1 とバイト等価。合流点は `_learning_chat_core` の **`_consume_quota()` 直後・
  `generate_text` 前**1箇所で、`messages[-1]` を「画面文脈ブロック → 選択箇所ブロック → 発話」に
  差し替える（**保存 message・痕跡 payload は不変 = SA6**）。**モード別**: casual は画面文脈なし・
  選択あり / `cycle_mode="elicit"` は `kinds=("view",)` で射影 DB クエリ0本 / diff・discuss・
  楽屋・確認問題の壁打ちは両方。権限3段（受講ゲート済み course_data → `scope_document_ids` か
  `list_course_source_document_ids` → 射影内 `ANY(:doc_ids)`）で、**discuss の `all_visible` でも
  広げない**（DM1）。台帳の事実が実際にブロックへ載ったときだけ system 末尾に
  `LEARNING_VERIFICATION_OUTPUT_CONSTRAINT`（SL1 の言い換え防止・**禁止語を例示せず肯定形**）。
  `ScreenContextPayload` の正本は `backend/api/schemas.py`（`routes/deliberation.py` は再
  エクスポート）。学習者射影は route から2本抽出（`routes/doubt.py::learner_ledger_line` /
  `routes/landscape.py::learner_landscape_for_documents` — 既存 GET は1行委譲・挙動不変）。
  観測は `discuss_metric_events` の `structured_grounding_present`（種別だけ・payload 空・
  サーバ側記録）。ガードレールは `test_assistant_context_learning_{core,guardrails,route}.py` +
  `test_learning_screen_context_ui_static.py`。
- **4-e `simulation`（2026-10-03・第 21 波・migration なし）**: 学習者が「🧪 動かして確かめる」で開いている実行の記録を
  `screen_context.selection.simulation_run_id` で渡し、`resolvers/learning.py::resolve_simulation` が**本人所有**の run だけ
  （`simulation_store.get_run` / `is_owner`・grounding の範囲内）を事実 8 行（入力・理論の出力・模擬観測・予想は当否なし・段階ラベル・
  FACT_NOT_VERIFICATION・比較の事実）にする。SB1 の行が載ったときだけ system 末尾に `LEARNING_SIMULATION_OUTPUT_CONSTRAINT`。
  casual では出さず elicit では引かない。登録 kind は 6 つ（`resolve_topic` / `resolve_visible` の不在は固定のまま）。
  学習 route が SB 層から呼んでよいのは `get_run` / `is_owner` / `ledger_decisions_for_run`（SELECT のみ・第 22 周）だけ（`test_simulation_bridge_guardrails.py`）。
- **横展開（設計予約、着手時に設計書へ §追加）**: Phase 2 = W層要素モーダル / Phase 3 = Admin
  Copilot（既存 `collectScreenContext()` に `screen` を足して同じ語彙へ）。**新しい画面に AI 対話を
  置くときは、画面テキストを送らず、この規約で参照を渡して解決器を1本足す。**
- **ガードレール**: `test_assistant_context_{core,guardrails}.py` + 経路側
  `test_deliberation_api.py` / `test_graph_review_api.py`（保存 content 非汚染・document 不一致の
  無視・CostGate 位置不変）+ `test_graph_review_ui_static.py`（送信ボディ・`getScreenContext`
  が本文フィールドを参照しない）。
- **非スコープ**: LLM のツール呼び出し（SA3 で恒久排除）/ 画面状態の保存・集約 /
  解決結果からの書き込み / DOM テキスト・スクリーンショットの送信 / Phase 4 の 4-c
  （表示中トピックの主張要約・`visible` の事実化。実測後に判断）。

### 知識構造の見直し Phase 0（即効の是正, migration なし, 2026-09-12）

論文の構造化成果を「学ぶ人の知識」として共通化・管理・転用するための見直し
（正本 `docs/architecture/knowledge_structure_review_2026-09-12.md`、D1〜D5 の診断と Phase 0〜4）。
Phase 0 の 10 項目は設計書を切らず同日に実装し、レビュー文書の各行に解消注記を付けた（§4 Phase 0
実装記録）。Phase 1（知識オブジェクトの一級化）は 2026-09-13 に専用設計書を切って実装済み（次節）。Phase 2 以降
（学ぶ単位・概念レジストリ・転用）は §6 のオーナー判断 O-3〜O-5 を待って Phase ごとに設計書を切る。

- **P0-1 rhetorical_role の 64 打ち切り廃止**: 既定は全 body_paragraph を処理（env
  `RHETORICAL_ROLE_MAX_BLOCKS`、0 = 上限なし。`config["max_blocks"]` が優先）。上限があるときは
  先頭切り捨てではなく**節単位の層化サンプリング**。`order` が全ブロックで一意なら `order` のみで
  整列（GROBID 経路の `page=1` 誤付与を先頭に集めない）。取りこぼしは `summary_stats["coverage"]`。
- **P0-2 alias 照合は語境界付き**: 正本 `src/episteme_graph/agents/alias_matching.py`（3 文字以下は
  大小区別の単語完全一致、それ以外は大小無視の語境界一致）。rhetorical_role validator /
  component_assembly enrichment・refiner / claim_object_builder の 4 箇所が使う。**`alias in text` の
  部分文字列一致を新規に書かない**（`SM` が `cosmological` に当たる F-7 の再発防止）。
- **P0-3 概念層と記号層の分離**: `component_assembly/schema.py::concept_name_list`（str は 1 要素・
  文字反復禁止）/ `is_symbol_like_concept_name`（ASCII 3 文字未満・非 ASCII 2 文字未満・LaTeX 制御
  記法・各部分 2 文字以下の添字記法は記号。`重力` / `zero_recoil_limit` は概念）。式記号は
  `component.concepts` に混ぜず symbol_registry が正本。導出 component の「数学性」は記号でなく
  **式リンクの有無**で判定（export_validation_gate / component validator 同一規則、warning のまま）。
- **P0-4 コース生成の位置代入出典の廃止**（`course_content_builder.py`、新規 freeze のみ）:
  出典は component の evidence / claim / 式の block_id ∩ `chunks.block_ids`（document_id 込み・上限 5）。
  無接続 topic は `material_chunk_ids=[]` / `content_source="unlinked"` / `grounding_note` +
  `topic.coverage={status:"missing"}`。`content_blocks` の式は `linked_equation_ids` ∪ 本文参照に限定。
- **P0-5 完全性ゲート**: TeX ラベル差集合 `equation_labels_missing_from_registry`（ラベル一覧が無い
  PDF では走らない）と頁被覆 `structure_page_coverage_low`（`STRUCTURE_PAGE_COVERAGE_MIN = 0.9`、
  `ingest_incomplete` とは別コード・gate の警告文も別）。
- **P0-6 claim の `legacy_ids`**: `{block_id}:{span_id}` と claim object の `claim_id`（親 + atomic 子。
  evidence→block_id の一意 join でのみ結ぶ）を追加。旧キーは残す。Phase 1 の stable_key までの応急。
- **P0-7 L層シードの初版凍結**: `library/seed.py` が取込直後に `freeze_entry`、`bundled_import` 由来の
  版ゼロ行を起動時にバックフィル（冪等・fail-soft）。凍結版しか読まない retrieval に L層が初めて見える。
- **P0-8 artifact の run 選択を 1 本に**: `persistence.document_run_artifacts(document_id, *,
  policy="adopted")` / `resolve_artifact_runs(..., policy)`・`ARTIFACT_RUN_POLICIES = ("adopted",
  "latest")`。成果物表示は全て adopted、`latest`（`get_latest_analysis_run`）は resume / options
  継承・走行中 run の進捗表示専用（`list_materials` は進捗を latest、見出し一覧を adopted と分離）。自前 SQL で `stage_outputs._artifacts` を読まない（`test_artifact_run_policy_guardrails.py`）。
- **P0-9 文章層と DSL を読み時に出す**: 論文層 `paper.support_structure` / `paper.dsl` /
  `coverage.unbound_backbone`（設計書 §12）、discuss 開幕 `documents[].chapter_skeleton`
  （authoring 設計書 §13）。保存なし・LLM 0 回・新アンカーなし。
- **P0-10 取りこぼしの共通報告形式**: 正本 `src/episteme_graph/agents/coverage_report.py`
  （`{population, processed, truncated, reasons, unit?, details?}`、`truncated` は導出値・数値は 3 値で
  尽くし `details` に件数を入れない）。orchestrator は `_attach_coverage` だけがこのキーを組み立て
  （`test_pipeline_coverage_report.py`）、8 ステージに付与。新ステージで打ち切りがあるなら同じ形式で
  報告する（`docs/pipeline/overview.md` §4）。

### 知識オブジェクト層（知識構造の見直し Phase 1, migration 078/079/080/084, 2026-09-13）

論文の構造化成果を **stable_key（内容由来・版非依存キー）を持つ一級の行**にし、再解析を DELETE ではなく
supersede 遷移にする層。正本は `docs/features/knowledge_objects_design.md`（KO1〜KO10・§12 実装記録。
親は `docs/architecture/knowledge_structure_review_2026-09-12.md` §4 Phase 1）。オーナー判断は
O-1(a) artifact は生成ログ / O-2(a) `theory_claims` は nullable 列追加で既存行不変、六つのレンズ D1
（persistence.py への手入れを認める）を前提にした。**A層（`src/episteme_graph/agents/`）は非改変**。

- **stable_key の正本は `core/knowledge_objects/stable_key.py`**（純関数。`digest = "k1:" + sha256[:32]`、材料は
  `document_id` + 正規化テキスト + 出典 block_id 集合 + 種別固有の少数の構造項。正規化は agent 側 `content_hash`
  と同じ `episteme_graph.agents.content_normalization`。run_id・出現順・agent ID・confidence を材料にしない。
  同一 run 内の衝突は `assign_stable_keys` が **項目ごとに** agent ID 昇順で `#2`… を付ける — 行に配る
  キーを `{agent_id: key}` の写像で配らない（式 ID は印字番号由来で `eq_7` が別ブロックにも現れる。
  写像だと同じ ID の行が同じキーを受け取り部分一意索引違反になる = V-6）。既存行は起動時 `backfill_stable_keys`
  （lifespan・fail-open・NULL 行のみ）で近似キーを埋める。
- **再解析は DELETE しない（KO3）**: `core/knowledge_objects/sync.py::sync_live_rows` が「stable_key 一致 → 同 UUID で
  内容列を更新（`review_status` / `status` / `teacher_notes` / `created_by`、人間が触った component の
  `name` / `summary` は不変）/ 不一致の旧行 → `superseded_at` / `superseded_by_run_id` 刻印 / 新規 → INSERT」。
  `persist_qualified_claims` / `persist_components` / revision accept の `_rebuild_*_in_session` はすべてこれを通る。
  **`theory_component_links` だけは派生構造として DELETE → 再作成を明示例外**として維持。早期 return（S-7）は撤去。
- **全知識オブジェクトが行になる（KO4）**: claim は claim object 全件（親 `claim_object` / atomic 子 `atomic_rewrite` /
  式由来 `equation_synthesis`）+ 吸収されない span（`span`）を `origin` / `parent_claim_id` / `claim_tier` 付きで。
  equation / evidence / derivation step / symbol は `knowledge_equations` / `knowledge_evidence` /
  `knowledge_derivation_steps` / `knowledge_symbols`（`persist_knowledge_objects`。record 全体は `agent_payload`）。
  components の学習属性（`teaching_takeaway` / `teaching_granularity` / `prerequisite_concepts` / `assumptions` /
  `linked_*_ids` / `operation`）は列に。`claim_id_map` は全 claim の agent ID を覆うので graph の claim 参照は DB UUID。
- **読み手は live ビューを読む（KO5）**: `theory_claims_live` / `theory_components_live`（`superseded_at IS NULL`）。
  基表を SELECT してよいのは `persistence.py` / `versioning/deletion.py` のみ（`test_knowledge_objects_guardrails.py`
  が allowlist で固定）。**この2表に列を足す migration は末尾で `CREATE OR REPLACE VIEW` を再実行する**
  （`test_knowledge_objects_vocab.py` が固定）。
- **artifact は生成ログ（KO6）**: `document_analysis_artifacts(run_id, stage, payload)` に 1 run × 1 stage = 1 行
  （migration 079 が旧 `stage_outputs._artifacts` blob を1回だけ移送）。`upsert_analysis_run` /
  `update_revision_status` / `accept_revision` は `_artifacts` を表へ upsert し、orchestrator の `save_artifact`
  は**その1ステージだけ**を渡す（S-9 の単調増加の解消）。読み手の契約（`document_run_artifacts()` が
  `{stage: payload}` を返す・run getter が `stage_outputs["_artifacts"]` を hydrate）は不変。知識行は
  `produced_by_run_id` で自分を出した run を指す。
- **型語彙の正本は `core/schema.py`（KO7）**: `CLAIM_TYPES` / `CLAIM_TIERS` / `COMPONENT_TYPES` / `CLAIM_ORIGINS` /
  `KNOWLEDGE_OBJECT_KINDS`、`CorePredicate.PRODUCES`。DB は CHECK ではなく語彙表 `knowledge_claim_types` /
  `knowledge_component_types` への FK（migration がコードと同じ列挙を `ON CONFLICT DO NOTHING` でシード — 一致は
  テストで固定）。語彙外は `claim_type='unknown'` / `component_type='theory'` に丸め、自称は `claim_type_text` /
  `component_type_text` に残す。
- **参照の再係留（KO8）**: `core/knowledge_objects/remap.py::record_and_reanchor` が `element_id_remap` に
  (old_id → new_id) を残し、`element_explanations` / `epistemic_ledger` / `challenges` / `element_annotations` /
  `deliberation_sessions` / `element_identity_links` の agent-ID 参照を同一トランザクションで書き換える
  （一意制約に当たる行はスキップを `reanchored` に記録。推測で結び直さない）。
- **`document_id` は UUID + FK（KO9）**: migration 080 が 14 組の (表, 列) を TEXT → UUID にし
  `REFERENCES documents(id) ON DELETE CASCADE` を張る。適用時に material_id 形を UUID へ正規化し、`documents` に
  対応行の無い**到達不能な孤児行だけを1回掃除**（本 Phase 唯一の破壊的ステップ。`''` は NULL に倒す）。
  Python 側は `document_id IN (:a, :b)`（両形）/ `id::text = document_id` 比較を撲滅し、`SELECT document_id::text`
  で str を返す（psycopg2 は uuid 列を `uuid.UUID` で返す）。**material_id しか無い経路は `_resolve_document` /
  `resolve_document_access` で UUID に解決してから知識表を引く**。教材の物理削除は `_purge_document` 1 本
  （`delete_material` は委譲。`document_figures.minio_key` も集めて best-effort で消す）。
- **監査**: `AUDIT_ENTITY_KNOWLEDGE_OBJECT`（run 単位の要約1行・件数のみ）。学習者向け DTO に `stable_key` /
  `produced_by_run_id` / `superseded_at` を出さない（KO10・ガードレール）。
- **ガードレール**: `test_knowledge_objects_{guardrails,vocab,stable_key,backfill,sync,remap,persist,document_id}.py`。
- **非スコープ（v1）**: 学ぶ単位 / 概念レジストリ / import・JSON-LD（Phase 2〜4）/ superseded 行の教員向け履歴 UI /
  `chunks.formulas` の ID 参照化 / W層 meaning commit の旧本文退避。
- **レビュー是正（2026-09-13・敵対的レビュー + scratch DB 実測。正本は設計書 §12.2）**:
  ①**再解析は chunks を DELETE せず `chunk_index` キーで upsert する**（余剰行だけ削除）。migration **084** が
  `theory_claims.chunk_id` の FK を `ON DELETE CASCADE → SET NULL` に張り替え、`chunks(document_id, chunk_index)`
  の一意索引を足す（重複があれば作らず NOTICE）。chunks 経由の CASCADE で claim を消す経路は塞いだ（KO3 の穴）。
  ②`persist_knowledge_objects` の preserved 列は**表ごと**（equations / derivation_steps = `review_status`、
  evidence / symbols = なし — 078 の列構成と一致させる。旧実装は evidence で `UndefinedColumn` を出し run を落としていた）。
  ③derivation step の **agent ID / stable_key の正本は `stable_key.derivation_step_agent_id`（`{derivation_id}:{step_id}`）
  / `derivation_step_stable_key(..., derivation_id=, step_index=)`**（KO2 の明示例外。step ID はチェーン内でしか
  一意でなく、operation + 式キーだけでは論文 B の 72 step が素キー 9 種に潰れた）。パイプラインと `knowledge_import`
  は同じ関数を使う。④`claim_tier` は `qualification.claim_tier`（`tier` はフォールバック）。`CLAIM_TYPES` に式由来 claim
  の 4 語（`dependency_claim` / `definition_claim` / `result_claim` / `equation_system_claim`）を追加。
  ⑤**KO5 のガードレールは全文走査 + `ファイル:シンボル` 粒度**。`FROM {table}` のように動的補間で表名を受ける関数を
  新設したら、渡し元の定数を理由に書いて `BASE_TABLE_ALLOWLIST` に登録する（旧行単位の正規表現は
  `deliberation/refs.py` / `descent/resolve.py` / `load_revision_projection_overlay` の 3 箇所の漏れを通していた）。
  ⑥`sync_live_rows(..., fallback_match_column=)`: stable_key 不一致でも claim=`normalized_text` / component=`name` の
  1 対 1 完全一致なら UUID と確定列を引き継ぎ、`element_id_remap` に `remap_kind="stable_key"` で記録のみ
  （backfill の近似キーと agent 側キーの構造差を吸収）。⑦claim にも `human_touched` +
  `protected_when_touched=("text","normalized_text")`（教員が直した本文を AI 出力で上書きしない）。
  ⑧**KO6 の読み替え**: artifact は「1 run × 1 stage・最後の書き込みが勝つ」生成ログ。**後段のステージ・フックは
  他ステージの artifact を書き換えない**（概念接地フックの `claim_object_builder` 上書きは撤去）。
  ⑨起動時 backfill は `BACKFILL_LOCK_KEY` の advisory lock 配下（**`pg_advisory_xact_lock`**。ORM Session で
  セッションスコープの `pg_advisory_lock` / `unlock` を使うと commit 後の unlock が別接続に乗ってロックが残留する —
  2026-09-21 是正）、`load_run_artifacts` の except は rollback、
  079 の blob 剥がしは `jsonb_typeof = 'object'` の行のみ。⑩`persist_learning_units` の失敗は
  `stage_outputs.knowledge_objects.learning_units.failed` に記録し run は completed を維持。
  後続課題: sync の N+1・3 系統の別トランザクション（設計書 §12.2）。

### 学ぶ単位層（知識構造の見直し Phase 2, migration 081, 2026-09-13）

論文の「教える単位」を `learning_units` の一級の行にし、コース topic を `topic.units` でその並びとして定義する層。正本は
`docs/features/learning_units_design.md`（LU1〜LU9・§12 実装記録。親は `knowledge_structure_review_2026-09-12.md` §4 Phase 2）。
オーナー判断は O-3(a) freeze を `decision_context` に記帳 / O-5(a) 承認ゼロ配信は教員へ事実文、UC5/UC7 の適応評価は恒久排除。

- **不変条項の要点**: LU1 A層非改変・既存キー不変（`units` が空の topic は従来の文字列一致で動く）/ LU2 unit は candidate 始まり・
  束ねる選択は教員（行削除なし）/ LU3 決定論・非LLM（LLM が触るのは候補から選ぶだけ・**候補に無い handle は捨てる**）/ LU4 stable_key +
  supersede（Phase 1 と同じ作法）/ LU5 数値非表示 / LU6 前提検査はコース構造だけを入力にする / LU7 一括確定は `decision_context`
  （候補ゼロなら記帳しない = DC3）/ LU8 配信は止めない / LU9 痕跡は本人可視のまま（新 kind なし）。
- **DB（081）**: `knowledge_unit_kinds`（語彙表・`core/schema.py::LEARNING_UNIT_KINDS` と一致）+ `learning_units`（5 種別 =
  `section_block` / `thesis_support` / `parent_component` / `dsl_node` / `figure`。`agent_payload.linked_component_agent_ids` は
  コース側が artifact と突合する契約）+ `learning_units_live` + `theory_components.parent_component_id` / `parent_agent_component_id`
  （FK なし・v1 は agent ID 側だけ書く）。**基表を読むのは persistence / deletion のみ**、他は live ビュー。
- **導出・永続化**: `core/knowledge_objects/learning_units.py::build_learning_unit_items`（純関数・内部 ID を label にしない）→
  `persistence.persist_learning_units`（components 保存後・`id_map` 確定後。5 種別とも素材 None のときだけ SQL 非発行）。
  子 component の `name` / stable_key 材料は変えない — 「Transform representation: …」を学習者から消すのは表示側の `display_label`。
- **コース側**: `core/course_units.py`（候補 `U1..Un` の決定論的な並び = (material_ids 順, kind 順, order_index, label)・
  `resolve_unit_handles` は捏造ガード・`candidate_keys`）。コースビルダーは `_build_material_context` 末尾の「学ぶ単位の候補」区画 +
  プロンプト規則で topic ごとに `"units": ["U3"]` を選ばせ、`admin.js` が handle を素通しし、`create_course` が解決する
  （**document 順は `_build_material_context` と同じ material_ids 順** — ずれると handle が別の単位を指す）。freeze は
  `topic.units` 優先で `content_source="learning_units"` / `content_confidence="unit_selection"`、units が空のときだけ
  `_best_mapping`（救済・一致した component が unit の子なら `source:"title_match"` で後付け）。`topic.narrative` は blueprint 由来。
  学習者向け `GET /api/learning/courses/{id}` は `learner_topic_units_projection`（kind / label のみ）を通す（KO10 ガードレールは
  `routes/learning.py` に内部列名のリテラルがあるだけで落ちる）。
- **前提（P2-4）**: `core/course_prerequisites.py`（`resolve_prerequisite_topic_ids` = 正規化題名の完全一致・曖昧なら引かない /
  `analyze_prerequisite_order` = 循環・推移的冗長・未解決・前方参照の事実文・件数なし）+
  `POST /api/admin/course-builder/prerequisite-check`（`routes/course_prerequisites.py`・main.py 直接登録）。`check_prerequisites`
  は表示名だけ現在の題名にし、記帳キーは名前のまま。
- **確定と G層（P2-5）**: `create_course` が候補提示ありのときだけ `BASIS_COURSE_REGISTER_UNITS` の `decision_context` を
  `AUDIT_ENTITY_COURSE_TOPIC` に記帳。G層 `course.delivered_unreviewed`（公開コースの束ねた live component / claim に
  `teacher_approved` が無い・capability `materials.graph_review` 再利用・units だけのコースには出さない）。
- **痕跡（P2-7）**: `_learner_selected_anchor(body, screen_selection=, segment_texts=)` — 優先順は要素タップ > テキスト選択 >
  画面文脈の選択要素。区画は申告 → `core/structure_anchor/selection_segment.py::resolve_selection_segment`（一意のときだけ）→ 空。
  `app.js` は `.material-chunk` の `data-segment-index` から取り、取れなければ `selection_segment_id` を送らない（0 を既定にしない）。
- **ガードレール**: `test_learning_units_{stable_key,derive,persist,guardrails}.py` / `test_course_units.py` /
  `test_course_content_units.py` / `test_course_builder_units_ui_static.py` / `test_course_register_units.py` /
  `test_course_prerequisites{,_api}.py` / `test_next_steps_delivered_unreviewed.py` / `test_structure_anchor_selection{,_ui_static}.py`。
- **非スコープ（v1）**: unit の教員確定 UI / `display_label` のチップ描画配線（app.js・原稿スタジオ）/ `PUT /courses/{id}` での
  handle 再解決 / freeze から component 投影を外すこと / `dsl_node` のコース提示 / 学習者向け `narrative` 表示。
- **レビュー是正（2026-09-13・正本は設計書 §12.2）**: ①**教材区画の粒度の正本は `core/lecture.py::build_topic_slides`**。
  配信（`get_topic_material`）・痕跡帰属（`_anchor_segment_texts`）・レクチャー・音声・readiness が同じページ境界を通る
  （`seg_0` 固定の解消）。区画ごとに `formulas` / `figures` / `evidence_items` を間引かない（プレースホルダーの位置依存解決を
  壊す）。②**freeze は教員が選んだ unit を上書きしない**。live に無い unit は `resolved: false` で保持し、救済
  （`title_match`）は追記のみ。事実文は `course_content_status.extra.units_note` / `uncovered_sections_note`（件数なし）。
  ③units があるトピックの散文は `exact_title` 一致の mapping からのみ採り、`content_confidence` は `unit_selection` /
  `unit_selection_with_title_mapping` で正直に。④`update_course` は参照キーの無い incoming units を topic id で温存し、
  `concepts` にも `_split_symbol_concepts` を通す。⑤**候補表を組む経路は必ず可視性ゲートを通す**
  （`_ordered_source_document_ids(..., user_id=)` / `_build_material_context(..., user_id=)` は
  `list_visible_document_ids` との積・fail-closed）。`material_id` が sources にあることは読んでよい根拠ではない。
  ⑥教材コンテキストは untrusted 入力（`UNTRUSTED_SOURCE_NOTICE` + `strip_control_sequences`、
  `test_pdf_trust_boundary_guardrails.py` の適用パスに `api/routes/admin.py`）。⑦`next_steps.APPROVED_REVIEW_STATUSES`
  （`teacher_approved` / `teacher_reviewed` / `endorsed`）が「教員が確認した」の単一正本。⑧コースビルダーの学ぶ単位表示は
  handle（`U3`）ではなく候補表の label（レスポンス `unit_candidates`）。

### 概念レジストリ層（知識構造の見直し Phase 3, migration 082, 2026-09-13）

`library_entries` を概念レジストリに拡張し、10 系統に散った概念を **SKOS 語彙で「リンク」する**層（統合・置換ではない）。正本は
`docs/features/concept_registry_design.md`（KR1〜KR10・§13 実装記録。親は `knowledge_structure_review_2026-09-12.md` §4 Phase 3・
判断材料は付属調査 E）。オーナー判断 O-4 は **(b) `library_entries` を軸**（atlas 骨格は座標系として非改変・レジストリ ↔ node は版非依存の
リンク表）。**A層（`src/episteme_graph/agents/`）は非改変**。

- **不変条項の要点**: KR1 A層非改変（`SymbolRecord.concept_ref` は agent 側ではなく読み時の join）/ KR2 **確定は人間・AI は candidate まで**
  （`library_entries.review_status='candidate'` の行は `freeze_entry` が 409 で拒否 → パイプラインの retrieval（凍結版のみ）・学習者・keyphrase
  供給に届かない。`atlas_skeletons` への書き込み経路は増やさない）/ KR3 リンクであってマージではない（`exact_match` は 2 行を並存させる記録）/
  KR4 **`mapping_justification` 必須**（未指定・語彙外は ValueError → 422。既存行は NULL = 記録なしで正直に残す）/ KR5 決定論・非LLM・
  **embedding 呼び出しゼロ**（保存済みベクトルと正規化ラベル一致だけ。`core/library/{atlas_links,identity_candidates}.py` は `core.llm` 非 import）/
  KR6 数値非表示（近さは `label_vocab.ANCHOR_NEARNESS_SCALE`）/ KR7 行削除なし・見送りは理由必須 / KR8 閉世界（「このコーパスの中では」）/
  KR9 版非依存キー（`link_key = anode|{entry_id}|{domain_key}|{node_id}`・現行版に node が無い事実は読み時 `node_in_current_version`）/
  KR10 TEACHER 以上・閲覧不可 document 由来の候補は除外して `hidden_count`。
- **語彙の正本は `core/schema.py`**: `LIBRARY_ENTRY_TYPES`（apparatus / theory_component + concept / theory / method / observable / assumption /
  quantity / process）/ `CONCEPT_LABEL_KINDS`（preferred / alternate / hidden）/ `CONCEPT_RELATION_KINDS`（broader / related / exact_match /
  close_match）/ `MAPPING_JUSTIFICATIONS`（manual_curation / lexical_match / vector_similarity / cartridge_declared / corpus_cooccurrence /
  llm_candidate）/ `CONCEPT_REVIEW_STATUSES`。DB は語彙表 `knowledge_{entry_types,label_kinds,relation_kinds,mapping_justifications}` への FK
  （KO7 と同型・一致は `test_concept_registry_vocab.py`）。日本語表は `core/library/schema.py` の 5 表が正本で、`admin.js` の
  `_library*Labels` 5 表は逐語ミラー（`test_library_vocab_mirror.py`）。`entry_type_for_component_type()` が既存型語彙 → entry_type の写像。
- **DB（082）**: `library_entries` に `review_status` / `review_note` / `mapping_justification` / `candidate_key`（部分 UNIQUE）/ `decided_by/at`
  （既存行は DEFAULT confirmed で意味不変。`dismissed` は候補の見送りで `status='retired'` とは別軸）+ 新表 `library_entry_labels`
  （alternate / hidden。**preferred は `name` が正本で行にしない**。`aliases` JSONB は残し、store が同一トランザクションで alternate 行へ片方向
  ミラー）/ `library_entry_relations`（無向 kind は `relation_key` で畳む・ドメイン跨ぎ可）/ `library_atlas_node_links`（exact_match / close_match
  のみ・ハブ経由でドメイン跨ぎの同一概念を表す。node—node 直接リンクは作らない）+ `mapping_justification` を `element_identity_links` /
  `atlas_anchor_aliases` / `atlas_gap_decisions` / `atlas_edge_decisions` / `landscape_placements` に additive 追加（バックフィルは provenance 等から
  決定論的に導ける landscape / aliases のみ）+ `element_identity_links.instance_element_type` に `symbol` + `knowledge_symbols_live`。
- **core**（`backend/core/library/`）: `registry.py`（labels / relations / node links の CRUD = 状態遷移のみ・`decide_entry_review` は
  `candidate_flow` 経由・`annotate_node_links` 純関数）/ `atlas_links.py`（P3-4 候補導出 = 語彙一致 → exact_match・保存済みアンカー × 凍結版
  embedding の cosine ≥ NEAR → close_match・別ドメインの双子は candidate entry 1 行 + node link 2 本。dismissed は再提案しない）/
  `identity_candidates.py`（P3-6 = 当該 document の live **親** component（`parent_agent_component_id IS NULL`）を対象に ①confirmed entry の
  ラベル一致 ②他 document の親 component との正規化名一致 ③chunk-proxy（`primary_chunk_id` の `chunks.embedding` × 他 document のチャンク・
  `IDENTITY_CHUNK_PROXY_THRESHOLD`）→ candidate entry + `element_identity_links` candidate 2 本 + `theory_components.duplicate_candidates`
  （既存の受け皿・`persistence.set_duplicate_candidates` 経由）。上限 `IDENTITY_CANDIDATES_MAX_PER_DOCUMENT`（既定 20）・超過は `coverage`）。
  パイプラインステージ **`identity_candidates`**（`_PIPELINE_STEPS` 末尾・非LLM・非致命）。
- **P3-5 記号 → 概念**: 概念参照は `symbol` instance の `element_identity_links`（confirmed のみ DTO に載る）。学習者 API
  `GET /api/learning/courses/{id}/symbols/lookup?symbol=&equation_id=&chunk_id=`（`core/symbol_lookup.py`・コース sources に `ANY(:doc_ids)` 強制・
  **ScholarPhi 規則 = タップ位置より前の最も近い定義**・無ければ後方 / 定義なしを事実文・LLM 0 回・quota 非消費）。UI は `app.js` の KaTeX 記号
  クリック → `#symbol-lookup-popover`（アンカー `material.symbol-lookup`）。記号は互換字形（µ→μ 等）を正規化して照合し、
  レジストリに無い記号は `chunks.formulas` から決定論フォールバック（`registered:false`・印字番号のみ・IK-0518）。探索は**「この論文」に限る**（chunk の document → 焦点論文（`core/focus_document.py`: トピック → 議論で直前に引用した論文）。`topic_id` を受ける。別論文の同記号・不在は事実文・IK-0552）。
- **P3-7 cartridge の形の宣言**: `backend/cartridges/<id>/shape.json`（`covers` / `does_not_cover` / `expects.{entry_types,component_types,
  claim_types}` / `atlas_domain_key`。読み手は `core/cartridge_shape.py`・A層は読まない・起動時 validator は fail-open）。`particle_physics` は
  `description` / `target_domain` を実内容（フレーバー物理）に訂正（`cartridge_id` は不変）。適合事実 `GET /api/admin/cartridges/{id}/fit?
  document_id=`（`routes/cartridge_shape.py`・adopted run の `unplaced_domains` / live 配置の有無 / `covers` 語の語境界一致の名前列挙・数値なし）
  を再解析モーダル（`admin-cartridge-fit.js`・アンカー `materials.reanalyze-domain-fit`）に表示。アップロード時は解析前なので出さない。
- **API**（`routes/library.py`・`_require_teacher`・DELETE なし）: `GET /entries?include_candidates=` / `POST /entries/{id}/review` /
  `GET|POST /entries/{id}/labels` + `.../labels/{id}/dismiss` / `GET|POST /relations` + `.../relations/{id}/decide` / `GET /atlas-links` +
  `POST /atlas-links/derive` + `.../atlas-links/{id}/decide` / `GET /identity-candidates`。リンクの確定は既存
  `POST /api/admin/deliberation/identity-links/{id}/confirm|reject` を再利用。監査は既存 `AUDIT_ENTITY_LIBRARY_ENTRY`（action は
  `core/library/schema.py::REGISTRY_AUDIT_ACTIONS`）。
- **UI**: ナレッジライブラリタブに「同一性の候補」区画 + 詳細の「別名 / 隠しラベル / 関係 / 分野の地図との対応」4 区画 + 「地図との対応を導出」。
  アンカー `knowledge-library.{identity-candidates,identity-derive,entry-review,labels,relations,atlas-links}`（件数の正本は
  `test_admin_help_ui_anchors.py`）+ `docs/manual/teacher/19-admin-knowledge-library.md`。
- **ガードレール**: `test_concept_registry_{vocab,store,guardrails,api,ui_static,atlas_links,identity_candidates,stage,candidates_api}.py` /
  `test_symbol_lookup_{core,api,ui_static}.py` / `test_cartridge_shape_{core,api,ui_static}.py`。
- **K-2 追補 = 主張の概念接地（`docs/features/claim_concept_grounding_design.md`・CG1〜CG7・migration なし・同日）**: 主張の `concepts` 欄が
  記号だけになる原因は「辞書が空」（orchestrator が `cartridge_ontology=None` で組み立て、分野未指定では照合材料がゼロ）。オーナー判断
  CG-O1 = **既存の `concept_resolver` 注入口に backend が合成した辞書を渡すのは A層非改変の範囲内** / CG-O2 = LLM 抽出ステージは実測後に
  判断。辞書は `core/library/concept_dictionary.py`（②レジストリ confirmed entry の name + alternate / hidden ラベル → `registry_label` /
  ③cartridge 別名（`cartridge_id` 非空のときだけ読む）→ `cartridge_alias` / ①DSL ノード名 → `dsl_node`。記号は `is_symbol_like_concept_name`
  で除く・照合は `alias_matching.text_mentions_alias` の語境界一致のみ・`in text` を書かない）。前段は `_build_claim_objects(concept_resolver=)`、
  後段は新フック `_hook_claim_concept_grounding`（`dsl_linking` 直後・DSL ノード名の照合 + `source_refs.claim_ids` の直接参照 →
  `claim_object_builder` artifact を再保存 + `claim_concept_grounding` artifact に出所と `coverage`）。`concept_assignment_status` は**昇格させない**
  （CG3）。永続化は `theory_claims.concepts` の各要素に `source` / `entry_id` / `mapping_justification` を additive マージ（列追加なし）。
  `identity_candidates` の規則 ④ が `entry_id` 付き主張を `theory_claim → entry` の identity link candidate にする。学習者の概念マップ
  （`create_course` の `data.concepts`）は記号を除き `excluded_symbol_concepts` に残す（学習者 DTO には出さない）。
- **非スコープ（v1）**: 学習者向け概念一覧・コーパス全体の知識グラフ画面（原則6）/ `owl:sameAs` 的統合・行削除 / LLM による概念名・定義生成
  （K-2 の LLM 抽出ステージ = CG-O2 実測後）/ W層モーダルでの `symbol` 要素の対象化 / atlas node_id の版間対応表（K-6）/ alias 候補行の自動生成。

### 分野マップのノード版間対応（K-6 追補, migration なし, 2026-09-13）

地図（atlas 骨格）を改訂すると node_id が総取り替えになり（実測: 版間の重なり 0）、`landscape_placements` の確認済みの位置づけが
新版から見えなくなる問題（K-6）の是正。正本は `docs/features/atlas_node_correspondence_design.md`（NC1〜NC8・§11 実装記録）。
オーナー判断は推奨案を採用: NC-O1 対応表を**持つ** / NC-O2 確定は**凍結前の `freeze-impact` 画面** / NC-O3 対応が付かないノードは
**旧版の行を残し現行版では事実文**（自動付け替えなし・削除なし）。

- **格納庫は新表ではなく骨格の既存スロット `AtlasSkeleton.id_migrations`**（`{from, to, version}`。修正報告の付け替えが既に使う）。
  骨格へ書くのは教員の凍結操作（`POST .../atlas/skeleton/freeze` body `id_migrations: [{from, to}]`）だけ（NC1 = LS7 / AB4 継承）。
- **候補は決定論・非LLM・embedding 0 回**（`core/atlas_correspondence.py::derive_correspondence_candidates`）: 旧版で消える node × draft で
  増える node を `normalize_label` 完全一致 / 教員確定別名一致 / レジストリの confirmed node リンク経由で結ぶ。justification は
  `lexical_match` / `manual_curation` のみ。**cosine は使わない**（draft にベクトルは無く、埋め込みを増やさない）。
- **確定は人間・一括確定は `decision_context`**（basis `atlas_skeleton.node_correspondence`・候補ゼロなら記帳しない）。UI のチェックボックスは
  **既定オフ**（選択済みに見せない）。1 旧 → 1 新（`from` 一意・merge 可・split は v1 非対応）。サーバは `from` が現行凍結版に・`to` が draft に
  実在することを検証（422 事実文）。
- **読み手は読み替えるだけで `node_id` を UPDATE しない**（NC5）: `atlas_store.load_frozen_history` で全凍結版の `id_migrations` を版順に辿る
  `NodeResolver`（`current` / `migrated` / `unmapped`）を、landscape の配置 DTO（`current_node_id` / `node_status` を additive）・学習者
  オーバーレイ（`current_node_id || node_id`）・論文の海（`corpus_view`）・Phase 3 `annotate_node_links` が共有する。unmapped は学習者向けでは
  位置に置かず `facts` に「前の版（版 X）の地図で確認された位置づけで、現行版（版 Y）に対応する場所がありません」の 1 行。
- **非改変**: コース binding（`topics[].atlas_node_id`）は既存 G層 `course.atlas_binding_stale` + propose で直す経路のまま。アンカーベクトルは
  凍結後の再構築のまま（旧版の行は残る）。
- UI: 凍結時の `confirm()` を小さなモーダルに置き換え（既存の事実文 + 「前の版のノードとの対応」区画 + 手動対応の select）。アンカー
  `atlas.freeze-correspondence` / `atlas.freeze-correspondence-manual`（件数の正本は `test_admin_help_ui_anchors.py`）+
  `docs/manual/teacher/17-admin-atlas.md`。配置行に `node_status` チップ（教材管理 landscape モーダル / リリース前の確認ステップ 2）。
- ガードレール: `test_atlas_node_correspondence_{core,api,readthrough,guardrails,ui_static}.py`。
- 非スコープ（v1）: split / 凍結後の対応の追加・訂正 UI / cosine 候補 / コース binding の自動読み替え / ベクトルの版間継承 /
  対応表の学習者向け表示。
- **レビュー是正（2026-09-13・正本は設計書 §13.3）**: ①候補エントリ（`review_status='candidate'`）の一覧は route 層で
  `source_document_ids` の可視性を判定し、不可視由来は落として `hidden_count` を返す（fail-closed）。②同一性リンクの
  `reason` に相手 document の component 名を入れない（相手名は可視性を通る `links[]` / `supporting_titles` のみ）。
  ③学習者向け `concept_ref` は `name` / `entry_type_label` のみ（`entry_id` は出さない = PL7）。④retired エントリへの
  label / relation / node link / review 判断は `LibraryRetiredError` → 409（L層の読み取り専用規律を新編集面にも）。
  ⑤`q` 検索は `library_entry_labels.normalized_label` の**正規化完全一致**を OR（部分一致は F-7 再発源なので禁止）。
  `hidden` は検索に当たり表示に出ない。⑥identity 候補一覧は live component に解決できない候補を落とし
  `hidden_unresolved` + 事実文。⑦`build_concept_dictionary(..., domain_key=)` は既定 `cartridge_id` で当該分野 +
  `unassigned` に絞り、逆引き索引で `match()` を表記数走査に。⑧082 の entry_type CHECK 総なめ DROP は FK 未作成時のみ。
  ⑨`pipeline:identity_candidates` の `KNOWN_FEATURES` 削除は**見送り**（U層の feature は帰属語彙表で、
  `report_start` が全ステージに `pipeline:{stage}` を立てる。非LLM ステージも登録するのが正）。

### 知識の転用層（知識構造の見直し Phase 4, migration 083, 2026-09-13）

構造化成果を「外」と「対話」へ運ぶ層。正本は `docs/features/knowledge_transfer_design.md`（KT1〜KT8・T-1〜T-3・§14 実装記録。
親は `knowledge_structure_review_2026-09-12.md` §4 Phase 4）。新しい格納庫は作らず、既存の束・SA層の解決器登録・run 記録・
既存 3 表への列追加で済ませる。**A層非改変・LLM 0 回・確定は人間・数値非表示**。

- **P4-1 束の往復**（`routes/export.py` 同居 + `core/knowledge_import/`）: export bundle に `ro-crate-metadata.json`（RO-Crate 1.1 + PROV 語彙・
  人名なし）と各項目の `stable_key` / `knowledge_object_id`（live 行との join。無ければキー自体を付けない）、manifest
  `export_schema_version` **0.3.0**。import は `POST /api/documents/{id}/import-bundle`（multipart `bundle`・query `dry_run` 既定 true /
  `replace` 既定 false・権限は document **編集**・不在と権限なしは 404）。検証は束の `_validate_export_references`（errors 非空は 422）。
  **T-1 承認は継承しない**（取り込み行は常に `teacher_review_required` / `candidate`、束の値は `agent_payload.import.source_review_status`）/
  **T-2 live 行がある document へは 409**（`replace=true` の明示で Phase 1 と同じ supersede 同期）/ **KT4 stable_key は取り込み先 document_id で
  再計算**（束の値は `agent_payload.import.source_stable_key`）。書き込みは `sync_live_rows` 経由のみ・DELETE なし・run は採用しない・
  監査 `AUDIT_ENTITY_IMPORT` + `record_knowledge_audit`。UI は `admin-knowledge-import.js`（dry-run の事実 → 確定の 2 段）。
- **P4-2 RAG の構造 1 hop**（SA層 kind `retrieved_structure`・`resolvers/learning.py`）: 採用 chunk（score ≥ 0.30・当該ターンの
  `allowed_document_ids` を `ANY(:doc_ids)` で強制）→ `theory_claims_live(chunk_id)` → 理論操作グラフ **main 層**ノードを決定論で解決し、
  画面文脈ブロックの直後に事実文ブロック（`BLOCK_HEADER_RETRIEVED`・出典ごと 2 主張・全体 8 行）を足す。`screen_context` が無くても働く。
  casual / `cycle_mode=elicit` では出さない。**LLM 呼び出し箇所は増えない**（ガードレールで固定）。登録 kind は 6 つ
  （element / verification / placement / view / retrieved_structure / simulation（2026-10-03・第 21 波 4-e）。`resolve_topic` / `resolve_visible` は引き続き作らない）。
  ノード事実文は stage の日本語ラベル（`element_vocab`）+ `display_label` の理論対象で、英語の stage 名（内部表示名）は学習者に出さない。
  観測は既存 `structured_grounding_present` に相乗り。docs は SA層設計書 §11.16 / `rag-chat.md` ④-b' / `learning.md`。
- **P4-3 参照の健全性**（`core/reference_health.py`・FastAPI 非 import・live ビューのみ）: グラフノード → 主張 / component → 主張・式 /
  主張 → 出典チャンク / 学ぶ単位 → 各表 の参照切れを検査し `{status: ok|broken|unchecked, checked_at, facts[], details{}}` を返す
  （facts に数字を書かない = T-3・`debug` 層は対象外）。解析完了時に `stage_outputs.reference_health` へ検査時点の事実を残し
  （「解決済み」フラグではない = KT5）、`MaterialOut.reference_health {status, checked_at}` が教材行の事実文チップに、
  `GET /api/admin/documents/{id}/reference-health`（`routes/reference_health.py`・閲覧・読み取り専用）が詳細モーダルに出る。
  束の `check_refs`（artifact 側）とは別軸で両方残す。
- **P4-4 版の語彙**（コード変更 0）: `docs/architecture/layer_registry.md` §4 が「版」を持つ全構造に PROV-O の 2 語
  （revision = `prov:wasRevisionOf` / alternate = `prov:alternateOf`）を宣言する。同一性リンク系（identity_links / entry_relations /
  atlas_node_links / anchor_aliases）は alternate で統合しない。**版・同一性を持つ構造を足すときは §4 に 1 行足す**
  （`test_version_semantics_docs.py` が網羅を固定）。export の JSON-LD も同じ語を使う。
- **P4-5 D層・C層の表現語彙**（migration 083・列追加のみ）: `challenges.challenge_mode`（`direct` / `undercut`・既定 direct）+
  `target_element_ref JSONB`、`epistemic_ledger.evidence_lines JSONB`（SEPIO 型の根拠の線。**人間の記帳専用**・worker / ledger_builder は
  書かない・support_paths の結果は記帳しない・`POST|PATCH /api/admin/doubt/ledger/{t}/{id}/evidence-lines[/{line_id}]`・削除なし・
  学習者向けは事実文 1 行 `evidence_lines_fact` のみ）、`component_citations.citation_intent`（CiTO 最小 5 語彙・正本
  `core/schema.py::CITATION_INTENTS`・NULL = 記録なし・`/cite` の optional body）。ラベルは `label_vocab` の 3 表（JS は逐語ミラー）。
- **ガードレール**: `test_knowledge_import_{core,api,guardrails}.py` / `test_export_jsonld.py` / `test_retrieved_structure_{core,route,guardrails}.py` /
  `test_reference_health_{core,api,guardrails}.py` / `test_version_semantics_docs.py` / `test_doubt_citation_vocab_{migration,api,guardrails}.py` /
  `test_knowledge_transfer_{vocab_mirror,ui_static}.py`。
- **非スコープ（v1）**: コース・chunks・embedding・図・learning_units・同一性リンクの取り込み / 他インスタンスの承認の継承 / import の差分プレビュー・
  取り消し / P4-2 の detail 層・derivation・symbol / 健全性の自動修復・G層 To-Do / `prov:alternateOf` の束への書き出し / evidence_lines の LLM 候補。
- **レビュー是正（2026-09-13・セキュリティレビュー + scratch DB 実測。正本は設計書 §14.1）**: ①束の上限は
  **圧縮 50MB / 展開後 200MB（1 ファイル 64MB）/ 1 種別 5,000 項目**で、検査は `parse_bundle` 内 = dry-run でも効く。
  zip は `zf.open() + read(limit+1)` の実測打ち切りでのみ読む（`extractall` / 素の `open(` はガードレールで禁止。
  旧実装は圧縮サイズしか見ず 654KB の zip で RSS 1.1GB を実測 → 29.5MB）。`RecursionError` は 422 の `BundleError`。
  ②**`replace=true` でも人間が確定した行（承認・却下・要修正）は supersede しない**。保護は import 側が incoming に
  既存行を合流させて実現し `sync_live_rows` は非改変。dry-run は `would_supersede_counts`（superseded /
  kept_human_decided / 対象ラベル列挙）を返し、事実文は「束に無い既存の項目は表示対象から外れます」+「教員が確定した
  項目は外しません」の 2 文。③**確定（dry_run=false）は dry-run が返した `bundle_sha256` が必須**（欠落 422・不一致
  409・書き込み 0）。監査 metadata に `decision_context`（`BASIS_KNOWLEDGE_IMPORT_BUNDLE`・presented = 種別:件数・
  applied = 着地件数・`client_reported` に replace / dry_run 申告）。④`manifest.app` は `{name, version, git_commit}`
  各 200 字、ids も上限で切ってから `stage_outputs` / 監査へ。取り込み claim の `support_status` 既定は
  `review_required`（`source_backed` を作らない）。⑤export は claim の `origin` / `parent_claim_id` を載せ、import は
  語彙内 origin のみ復元・不明なら上書きしない（親子は `link_claim_parents` で id 写像を張り直す）。
  ⑥`GET .../reference-health` は**既定が run 保存済みスナップショット**、`?recheck=true`（UI の「再確認」）で再計算。
  取り込み run も `stage_outputs.reference_health` を持つ。`origin='equation_synthesis'` の claim（chunk を持たない）は
  `claim_without_chunk` の対象外（常時 broken の解消）。⑦D層 evidence-lines の POST/PATCH は**対象教材の編集権限**
  （`_require_editable_ledger_target`）が必要 — `_require_teacher` だけでは足りない。⑧SA層 `retrieved_structure` の
  事実文は `learner_context_common.safe_text` を通し生 TeX を出さない。nginx の `client_max_body_size` は 55m。

### 理論モジュール層（グラフの中間層 — 式の操作に「接点の狭さ」で境目を入れる, migration 086, 2026-09-23）

グラフレビューの「主グラフ（stage 固定語彙で最大 7）」と「式の詳細（数百）」の間を埋める**読み時導出・
非LLM の中間層**。正本は `docs/features/theory_module_layer_design.md`（TM1〜TM15・§5 導出規則・
§7 claim チェーンの位置づけ・§9 オーナー判断・§12 実装記録・§13 Phase 1 設計）。Phase 0（表示）と
Phase 1（保存・同一性候補）は同日に実装済み。目的は**理論の構造を見抜き、共通構造を
抽象化して他への転用を楽にする**こと（コース側で束ねる用途 = 学ぶ単位や、論文の章立て = 論文層とは別）。

- **実測が出発点**: 2609.15375v1（PDF 経路）の「式の詳細 470」は全部 claim チェーン（章ごとに主張を出現順に
  並べた 15 本の path）で式チェーンは 0 本。式 64 個は consistency policy で全件除外。**構造がデータに無いので
  構造で切っても章分けに戻る**。同一論文を TeX（arXiv e-print）で取り込み直すと式チェーン 13 本・一意な式 step
  35 が立ち、claim チェーン由来のノードが detail の約 300 を占めたまま残る（§3.1〜3.3）。**構造層の議論・試作は
  TeX 経路の教材で行い、PDF 経路の detail 数を式の量と読まない。**
- **モジュール = 少数の入力式と前提を受けて少数の結果式を返す部分系**。式操作 DAG（重複除去済み・`chain_type ∈
  {equation_chain, mixed_chain}` の step のみ・claim_chain は成員にしない）で、隣接 step を「接点（外から受ける式 +
  外へ出す式）≤ k」を保つ限り接点最小の対から貪欲に併合する。外枠 `OUTER_INTERFACE_LIMIT = 3`・内側
  内側は**分岐点と循環で切る**（外枠の中で 2 つ以上の単位に消費される式を生む単位と循環群を起点にし、起点へ入る
  受け渡しを切る。`INNER_HUB_MIN_CONSUMERS = 2` / `INNER_INTERFACE_LIMIT = 2`。接点 ≤ 2 の貪欲併合は閉じた本体で
  止まらず開いた本体で 1 step に割れた — §12.3 の 9 候補比較）。**共有の基礎**（入次数を問わず 4 step 以上に消費
  される式 = `SHARED_FOUNDATION_MIN_CONSUMERS`）は接点に数えない（配線でいう電源レール）。system_level の一括操作
  は成員でなく**結果の吸い込み口（sink）**。循環は強連結成分ごとに 1 初期モジュールにまとめて事実文で報告。k と
  閾値はコード定数で env から読まない（値を変えるときは設計書に実測を足す）。
- **正本**: `backend/core/theory_modules/{schema,builder}.py`（FastAPI / sqlalchemy / LLM 非 import の純関数
  `build_theory_modules(document_id=, artifacts=, graph_json=)`。入力を mutate しない・例外を外に出さない・式 step 0
  は `available:false` + 事実文）。API は `GET /api/admin/documents/{document_id}/theory-modules`
  （`routes/theory_components.py`・TEACHER + `_ensure_document_viewable`・既存 `component-graph` 不変）。ラベルは
  「工程の動詞列（`element_vocab.OPERATION_LABELS`）+ 理論対象」。理論対象は本文由来の atomic claim を先に、無ければ
  式から合成した主張（`equation_claim_synthesis` の定型文）から**記号だけ**を取り出して列挙（実測では本文由来の主張は
  `equation_ids` を持たないため実際は記号になる）。ノード用 `visual_label` は `$…$` をプレーンテキストに落としたもの。
  内部 ID（`eq_op_*` / `eq_tex_*` / `module_key`）を表示しない（TM10）。k・接点本数・モジュール数・指紋は DTO と
  UI に出さない（TM6）。
- **claim チェーンの位置づけ（O-2 = (b-読)・A層非改変）**: DTO の `claim_sequence_node_ids` を目印に、グラフ
  レビューの「式の詳細」「すべて」層は claim チェーン由来の詳細ノードとその辺をキャンバスから外す（主張の並びは論文層
  「論文の順」で見る）。判定はサーバの射影で、フロントは目印だけを見る。`graph_json` と他の消費者は不変。A層側で順序を
  `required_claim_ids` に書くのをやめる案（b-A）は別の判断として保留。
- **主グラフは残す（O-3 = (b)）**: `graph_json` の main 層と #308 のラベル規律は不変。グラフレビューの初期表示だけ、
  モジュールが導出できる教材ではモジュール図（`state.moduleView`。`getScreenContext` は非変更）。UI は
  `admin-graph-review.js` の層トグル「理論モジュール」（件数なし）・モジュール図（共有の基礎の受け渡しは点線・sink への
  辺）・詳細ペイン（工程 / 理論対象 / 段階 / 接点 / 共通に使う式 / 要求される前提 / 部品との照合「照合用（AI の原案）」
  / 内側モジュール / 成員 step → 式の詳細へ `focusNodeOnce`）。描画は `graphView` 委譲（GR8）。アンカーは
  `graph-review.module-view` / `graph-review.module-member` + `docs/manual/teacher/26-admin-graph-review.md#theory-modules`
  （件数の正本は `test_admin_help_ui_anchors.py`）。
- **保存（Phase 1・O-1 = (c)・§13.2〜13.6）**: 表示は読み時導出のまま（保存行は表示の正本ではない = TM11）、
  同一性の参照先として外枠・内側の両方を `knowledge_theory_modules`（migration 086・`_live` ビュー・DELETE なし）に
  行で持つ。stable_key の材料は document_id + 規則版 + 段 + **生む式の stable_key 集合**（`RULE_VERSION = "m2"`。
  `module_key` も同材料で、route は `equation_stable_key_map` を builder に渡す）。書くのは新ステージ
  **`theory_modules`**（`_PIPELINE_STEPS` の `persist_claims_components_graph` と `identity_candidates` の間・
  非LLM・非致命）だけで、純関数は `core/knowledge_objects/theory_modules.py`、SQL は
  `persistence.sync_theory_modules`（`sync_live_rows` 経由）。式の手順 0 は「それが今回の結果」として旧行を
  superseded に（TM14）。**起動時バックフィルなし** — 既存教材の行は再解析か `target_stage=theory_modules`
  （教材行「パイプラインを実行 ▼」）で作る。基表を読むのは persistence のみ（KO5 の allowlist）。
- **構造の指紋と同一性候補（Phase 1・§13.4 / §13.8）**: 指紋 = 工程の型の多重集合 + 外から受ける式の本数 + 外へ出す式の
  本数 + 前提の有無（`m2|outer|ops=…|in=…|out=…|premise=…`）。**内部表現で DTO・UI に出さない（TM12）**。
  `identity_candidates` ステージの規則 ⑤（`core/library/identity_candidates.py::run_structural_module_rule`）が
  当該 document の live 外枠（`identity_eligible` = 成員 ≥ 3・汎用でない工程の型 ≥ 2 種）と他 document の指紋
  **完全一致**を candidate entry（`candidate_key = "cand|tm|" + sha256`・`domain_key='unassigned'`・名前は工程の
  動詞のみ = TM15）+ `element_identity_links` candidate 2 本（`instance_element_type='theory_module'`・
  `mapping_justification='structural_match'`）にする。上限は別枠 env `IDENTITY_MODULE_CANDIDATES_MAX_PER_DOCUMENT`
  （既定 10）。見送り・リンク済みは再提案しない。候補の置き場は概念レジストリの **O-6 に従属**（否なら書き込み先と
  一覧の読み先だけ差し替え）。**確定は人間**（TM7・TM13）。`theory_module` は W層 ElementRef の要素型にしない
  （symbol の前例どおり identity link の instance 型だけ）。学習者の旅の相手 document 列挙からは除外。
- **related（§13.7）**: `GET /api/admin/documents/{id}/theory-modules/related` が外枠モジュールごとに「同じ構造の
  外枠を持つ論文」を**タイトル列挙**（可視性 fail-closed・`hidden` は真偽値のみ・保存行なし / 規則版不一致 /
  閲覧不可の相手にもある の 3 事実文・教員が見送った組は出さない）。組み立ては `core/theory_modules/related.py`
  （SQL なし）、読み出しは `core/library/structural_matches.py`（`_live` ビューのみ）。
- **オーナー判断の残り**: O-5（規則版を上げたとき確定済み同一性リンクを新版の行へ付け替えるか — 推奨「付け替えない」で
  実装）/ O-4 は O-6 従属。
- **ガードレール**: `test_theory_module_{core,guardrails,api,ui_static,store,identity}.py`。fixture は
  `backend/tests/fixtures/theory_modules/`（arXiv-2407.01221v2 = 外枠 8・内側 5 / 2609.15375v1 TeX = 外枠 10・内側 4 /
  同 PDF = `available:false` のゴールデン。2 論文間に指紋一致なし）。
- **非スコープ**: 学習者向け表示 / SA層解決器（`view.layer = "module"`）/ 辺の承認 / LLM による命名・境目提案 /
  全論文横断の一枚図（原則 6）/ 直線チェーン（分岐も循環も無い長い連なり）の内側分割。

### 2 本の論文の部品を並べて比べる（Paper Pair Compare, migration なし, 2026-11-27）

2 本の論文の式の形・記号・手続き（外枠の理論モジュール）を「両方にある / A だけ / B だけ」に分ける読み時導出。正本は
`docs/features/paper_pair_compare_design.md`（PC1〜PC8）。core は `backend/core/paper_compare/`（FastAPI / LLM 非 import・
SELECT のみ・保存なし・LLM と埋め込み 0 回）、API は `GET /api/admin/documents/{a}/compare/{b}`（`routes/paper_compare.py`・
TeacherDisplayRoute・両方を `_ensure_document_viewable`・不可視と不在は同じ 404）。式は `equation_skeleton` の段つき一致
（段の言葉は `EQUATION_MATCH_TIER_TEXTS`）、記号は `symbol_match_key` + 大文字小文字の署名（`case_signature`）、手続きは
式の一致か「具体的な記号」（裸のギリシャ文字 1 字を除く）の共有だけを数え、工程の型だけの一致は数えない。**大きい論文でも
`component_graph` の artifact と `graph_json` を読まない**（artifact は 5 stage だけ）。数値は出さない。UI は
`admin-paper-compare.js`（ES5・`window.PaperCompare.open(a, b)`・数式は `window.EGMath`）で、教材行「⋯」から開く。
共通ライブラリへの候補化は既存 API（library entries + identity-links）を呼ぶだけで、確定はライブラリ。

### 知識の空間（Knowledge Space — いま立っている部品の周りを、種類をまたいでたどる, migration なし, 2026-12-04）

グラフレビューの「知識の空間で見る」から開く全画面の図。論文 1 本を中心に、近い分野・攻略の型・手法・式の形・ほかの論文へ
点を押してたどり、右下の窓で対話しながら行き先を探す。正本は `docs/features/knowledge_space_design.md`（KS1〜KS10・§12 実装記録と
確かめていない範囲）。見本は `docs/features/samples/knowledge_space.html`。親は `docs/features/screen_structure_design.md` §13。

- **不変条項の要点**: KS1 読み取り専用（書き込み・保存・migration なし）/ **KS2 視点起点 — 返すのは 1 つの点とその 1 つ先（と予告）だけで、
  全体を返す API を作らない**（横断設計原則 6）/ KS3 論文の可視性は fail-closed（route が `services.list_research_visible_document_ids` = **論文ごとの権限で開ける論文だけ**（所有・公開・グループ・論文の共有。コース経由の開示は含めない — 着いた先の画面と同じ範囲）を引き、core の読み取りは
  `allowed_document_ids` が必須のキーワード引数・空集合は SQL を出さない・読めない論文と無い点は同じ 404・濃さも読める論文の中で数える）/
  KS4 数を出さない（濃さは 4 段の語・溢れは「ほかにもあります」）/ **KS5 語彙はサーバ**（種類・関係・濃さ・出所・凡例・上下の意味の文は
  `core/knowledge_space/schema.py` が正本で DTO の `legend` / `groups[].label` / `type_label` / `provenance_label` から描く。JS が持つのは
  操作の文と、種類ごとの色と形の表だけ）/ KS6 出所を点と線ごとに持つ / KS7 意味を持つのは上下だけ（`level` 0〜4。左右と奥行きは意味なし =
  表示原則 ①′）/ **KS8 AI は候補の中から持ち手で行き先を選ぶだけ**（1 往復 1 コール・候補は決定論・候補に無い持ち手は捨てる・失敗は
  degraded の 200）/ KS9 A層非改変・既存の読み手を呼ぶ / KS10 学習者には出さない（`research.read`）。
- **点と線**: 参照は `paper:{document_id}` / `field:{domain_key}:{node_id}` / `entry:{library_entry_id}`。関係は `placed`（分野 → 論文・
  現行の凍結版へ読み替えたノードだけ）/ `appears`（エントリ → 論文 = 同一性リンク・手法の型の読み取り・攻略の読み取り）/ `serves`
  （攻略の型 → 手法・常に未確認）/ `family`（族 → 型 → 名前のある手法）/ `contains`（領域 → 概念）。名前のある手法は親の型に畳み、
  親に立ったときだけ出す。**論文から見た「現れる部品」は種類ごとのまとまりに分けて返す**（`appears:in:strategy` 等。まとまりの `key` は
  画面にとって不透明）。
- **core**（`backend/core/knowledge_space/`・FastAPI / LLM 非 import・SELECT のみ）: `sources.py`（表ごとに 1 文・N+1 なし）→
  `builder.build_index` → `build_neighborhood(index, ref)` / `search.find_candidates` / `talk.run_talk(..., turn=)`（1 往復の呼び出しは
  route が注入）。カードの解釈・手法 → 攻略の解決・地図の読み替えは既存の正本（`method_cards` / `attack_patterns.resolve` /
  `atlas_store` / `atlas_correspondence`）を呼ぶ。索引は要求のたびに組み、応答には載せない。
- **API**（`routes/knowledge_space.py`・`TeacherDisplayRoute`・main.py 直接登録・3 本とも `research.read`）:
  `GET /api/admin/knowledge-space/neighborhood?node=` / `GET .../search?q=`（非LLM・8 件・空と 200 字超は 422）/
  `POST .../talk`（`{node, message, history, trail?}` → `{reply, stance_label, destinations[{node, reason}], move_to, degraded}`。
  上限の消費は 422・404 の検査の後・429 は数値なしの事実文・履歴は保存しない）。scene `knowledge_space`・feature
  `admin:knowledge_space_talk`・env `KNOWLEDGE_SPACE_TALK_MAX_CALLS_PER_DAY`（120）/ `KNOWLEDGE_SPACE_LLM_MODEL`。
- **画面**: `frontend/public/js/knowledge-space.js`（ES5・`window.KnowledgeSpace = {init, open({node, title, returnTo}), close, drawnPoints}`）+
  `css/knowledge-space.css`。Canvas 2D と自前の透視投影（描画ライブラリなし）。移動のたびに neighborhood を 1 回だけ取る・ポーリングなし・
  閉じたらキャッシュと履歴を捨てる。1 つ先は全体で十数個、まとまりごとに枠を割り、溢れは束 1 つ（「図で広げる」でそのまとまりだけ広げる）。
  視点の高さは中心と 1 つ先の上下の範囲に合わせる。**図の上に操作の部品を重ねない**（凡例は図の下・通ってきた場所は図の上の帯・
  対話の窓は右の列の上）。着いた先は既存の画面で開く（論文 = グラフレビュー / 手法・攻略の型 = 手法のカード。空間より上に出る）。
  対話の窓は空間の中の専用の窓で、既存の Copilot とは別（Copilot は操作の説明と道案内）。`drawnPoints()` は画面の確認用（点の端を押す確認）。
- **ペルソナ周回の是正（2026-12-04・設計書 §13）**: ①同じ論文の別の取り込みは題に見分けを付け（`workbench/titles.display_titles`）、濃さは 1 本と数える
  （`document_refs.representative_document_ids`）②一覧の行の注記は出所の種類を持つ（`note_kind` = `paper_text` / `analysis_summary` / `none`・
  `notes[{role_label, text, kind, kind_label}]`・`context_facts`。**「」で引くのは論文の文だけ**で、解析の要約と名前だけの行は札で分ける）
  ③行の `open`（`method_card` / `strategy_card` + `document_id` / `step_ref`）でカードへ「この論文での手順」を渡す（DTO のキーは `step_ref` —
  `step` は表示投影が内部 ID として置き換える）④対話は `trail`（通ってきた場所・古い順・サーバは新しい 8 つ）と行の注記を材料に持ち、問いは語に分けて探す
  （`search.message_terms`）⑤束と 2 つ先の線は確かめた物があるときだけ実線（`preview[].sure`）・「図で広げる」で出し切れないときは事実文
  ⑥空間の中の検索欄・論文に着いたときの「来た元の論文と並べて比べる」（空間を閉じて 2 本の論文の比較を開く）・帯は「出発: 〜 ／ いま: 〜」。
  ⑦**「論文の文」の札は逐語の出典が取れたときだけ**（主張の由来では決めない。読み手は攻略の型の層の `derive.load_ref_index` / `pick_source_quote`。
  取れなければ「解析の要約」— IK-1333）。妨げと手放したものが同じ文なら 1 行 ⑧広い画面（1200px 以上）では対話の窓は一覧の隣の 3 列目
  （一覧を押し縮めない）⑨対話の材料は行の注記 400 字・行の状態と札・通ってきた論文に現れるか・同じ分野の論文 ⑩検索の 2 文字の重なりは過半が
  重なるときだけ ⑪`neighborhood?from=paper:…` → `shared_with_origin`（来た元の論文と 1 つ先で重なるものの名前）⑫凡例は点の縁（部品そのもの）と
  線（中心との結び付き）を分けて言う。
  **新しい読み取りの面で「読める論文」を決めるときは、着いた先の画面が使う権限と同じ関数を使う**（空間に出るのに開けない論文があった — IK-1313）。
  **引用の札・「」を付ける面では、その文が逐語かどうかを出典の行で確かめる**（解析の文に論文の札が付いていた）。
  **裁定済み（2026-12-05・設計書 §13.6）**: Q1 = 研究・管理の面の「読める論文」にコース経由の開示は含めない。開けない論文は点にも題にもせず、
  攻略の型の点に事実の 1 行だけ出す（判定と文は `readings_store.confirmed_outside_exists` / `attack_patterns.schema.FACT_HIDDEN_PAPERS`・濃さに数えない）。
  Q2 = 日本語の言葉から英語の部品への橋は、検索 0 件の事実文で別名の登録（ナレッジライブラリの「別名・隠しラベル」）へ案内する。AI の言い換えは使わない。
- アンカーは `graph-review.open-knowledge-space` と `knowledge-space.{canvas,list,spread,unfocus,open-target,talk,search,compare}`（件数の正本は
  `test_admin_help_ui_anchors.py`）+ `docs/manual/teacher/30-admin-knowledge-space.md`（`RESEARCHER_TEACHER_FILES` に宣言）+
  Copilot capability `materials.knowledge_space`（道案内のみ）。
- **画面と API を別々に作るときは、画面を自作の偽の応答ではなく本物の応答で確かめる**（対話の行き先の形のずれは実機で見つかった —
  IK-1310）。**図の配置とまとめ方は実物のデータで各段を中心に開いて確かめる**（IK-1311）。
- ガードレール: `test_knowledge_space_{core,api,guardrails,talk,talk_api,ui_static}.py`。
- **非スコープ（v1）**: 自分の見立てを点として置く / 「この部品を扱う論文を探す」 / 論文の中の部品（理論モジュール・主グラフのノード）を
  空間の点にする / 学習者向け / モデルが生成した「あるはず」の点 / 全体を一望する表示 / 対話の履歴の保存・音声。オーナー判断
  PG-O3 / PG-O4（`screen_structure_design.md` §13.6）は推奨どおりに実装した状態で裁定待ち。
- **音声対話（2026-12-05・migration なし・正本は `docs/features/knowledge_space_voice_design.md`・KV1〜KV10）**: 対話の窓に声の入出力を足し、
  声で動かす・声で探す・声で考える（壁打ち）を同じ 1 往復（LLM 1 コール）で扱う。文字で打っても同じ。オーナー裁定 KV-O1（KS8 を「行き先と、閉じた語彙の
  操作を、持ち手で選ぶ」と読む）/ KV-O2（壁打ちの一般的な知識は「一般的には」と断って 1 文まで）は推奨どおり。
  - **操作は閉じた 6 語**（`spread` / `unfocus` / `back` / `open_target` / `compare` / `close`。語彙・表示名・確かめの文の正本は
    `core/knowledge_space/schema.py`）。いま実行できる操作を `actions.build_action_candidates` が決定論で並べ（持ち手 `A1…`）、AI は 1 つ選ぶだけ。
    検証は `talk.resolve_choices`（候補外を捨てる・`move_to` と両方なら操作を捨てる）。**会話が消える操作（`compare`・`close`・グラフレビューを開く `open_target`）は確かめてから**
    （`needs_confirm`。返事と読み上げはサーバの確かめの文）。
  - **`turn_kind`**（`operate` / `guide` / `think`）は同じ 1 コールの出力。**`think`（壁打ち）ではサーバが移動と操作を null にする**（プロンプトに頼らない）。
    言い直しは `core/discuss/mirroring.extract_mirror` で逐語を検査して `mirror` に。読み違いの訂正は要求の `read_as: "guide"`（その 1 往復だけ）。
  - talk の要求に `response_mode`（`spoken` のときだけ `spoken` を返す・`chat_turn.spoken_variant`）と `view.focus_group`。既存の 5 キーは不変。
  - **声のルート 2 本** `POST /api/admin/knowledge-space/voice/{transcribe,speak}`（`routes/knowledge_space_voice.py`・`research.read`・書き込みなし・
    声も文字起こしも保存しない）。本体は `backend/api/voice_io.py` で、グラフレビューの音声 2 本も同じ補助関数に委譲している（**音声ルートの 3 本目の複製を書かない**）。
    文字起こしには、利用者の索引（読める論文だけ）から作った名前の手がかりを渡す（`core/knowledge_space/voice.py`・写り込みは空として返す）。
    feature `admin:knowledge_space_voice_{stt,tts}`・env `KNOWLEDGE_SPACE_VOICE_MAX_CALLS_PER_DAY`（200・対話の上限とは別）。
  - **画面**: エンジンは既存の `window.AdminVoiceChat`（非改変）。「はい / いいえ」「戻って」「一つ目」「もう一度」「音声を終わる」は発話全体が一致したときだけ
    画面が処理し、対話を呼ばない（表は `knowledge-space.js` の 1 か所）。マイクは利用者が入れたときだけ入り、空間を閉じる・上に別の画面が出る・
    しばらく声が無い、で切れる。声から確定・承認・保存の API を呼ばない（KV1）。
  - **定額の経路（bridge）の受け口は文字起こしと読み上げを持たない。** 画面の確認は 2 つを偽の応答に差し替えて行い、実呼び出しは従量として数える。

### 理論の構成図（Theory Architecture Diagram — 理論モジュールをアイコンと構成図の文法で見せる, migration なし, 2026-11-23）

グラフレビューの「理論モジュール」層を、文字だけの箱の図から**工程の型のアイコン・段階の区画・共通に使う式の母線・
結果の吸い込み口**で描く構成図にし、部品を押すと**詳細と「論文での該当箇所」へのリンク**が出るようにした層。正本は
`docs/features/theory_architecture_diagram_design.md`（AD1〜AD9・§8 pre-mortem・§10 実装記録）。理論モジュール層の
導出規則・保存行・stable_key・構造の指紋は変えない（DTO への追加だけ）。新 API・保存・LLM なし。

- **不変条項の要点**: AD1 アイコンは閉じた語彙の写像（AI は選ばない・分野の絵柄を作らない）/ AD2 **借りるのは構成図の文法で、
  IT 機器の絵ではない**（サーバ・ルータ・DB の絵柄を使わない）/ AD3 数を出さない（アイコンの省略は「…」）/ AD4 裏付けの枠
  （通常・細線・点線）を消さない / AD5 該当箇所は論文層の実所在だけ（推定しない）/ AD6 読み取り専用（承認経路を足さない）/
  AD7 **正本を分けて 1 つずつ** — 工程の型の語彙とラベルはサーバ、絵柄は JS の 1 表 / AD8 fail-soft（独自描画が使えなければ
  従来の箱の図）/ AD9 内部 ID を表示しない。
- **語彙の正本**: `core/theory_modules/schema.py` の `ICON_FAMILIES`（A層 `classify_operation` の edge_type をそのまま族の
  キーにした 12 族 + `other`）/ `icon_family_for_edge_type` / `icon_family_label`（族 → 代表の動詞キー →
  `element_vocab.OPERATION_LABELS`。**新しい訳語表を作らない**）。A層に族が増えたら `test_theory_architecture_core.py` が赤になる。
- **DTO への追加**（`GET .../theory-modules`・additive）: トップ `icon_families` / module の `process_icons`・
  `visual_theory_object`・`members[].family` / sinks の `family`・`output_equations` / foundations の `visual_label`・
  `latex_snippet`・`defined_symbols` / edges の `visual_equation_labels`。キャンバスに出す文字は `plain_math` を通したもの。
- **構成図の正本は `frontend/public/js/theory-architecture.js`**（ES5・`window.TheoryArchitecture`: `GLYPHS` / `iconSvg` /
  `legendHtml` / `busFoundations` / `buildModel` / `mount`）。`admin-graph-review.js` の `renderModuleNetwork` はここへ委譲し、
  `mount` が `null` なら従来の箱の図（`renderModuleNetworkBoxes`）に落ちる。色（段階）と枠（裏付け）は graphView から受け取る。
  **絵柄の表を画面ごとに持たない・JS に族の日本語名を書かない**（凡例の文言は DTO の `icon_families`）。
  札は描画ライブラリ標準の箱（`shape: "box"`）で、中身（絵柄・文字）は `afterDrawing` で重ねて描く。**独自形状
  （`shape: "custom"`）に戻さない** — 当たり判定が札の実寸にならず、端や絵柄を押しても選べなかった。箱の取得は
  `visibleBox` の 1 箇所（描画・絵柄の当たり判定・区画の枠が同じ箱を通る）。
- **結線**: 常時描くのはモジュール間の受け渡しだけ（線にラベルは付けずツールチップ）。**母線・吸い込み口との結線は選んだ部品の
  分だけ描く**（実物の論文で全部を線にすると 243 本になり受け渡しが読めなかった — 電子回路図が電源レールを線で引かないのと同じ）。
  母線にするのは外枠モジュール 2 つ以上に関わる共通の式だけ。
- **論文での該当箇所**: 論文層 DTO との突き合わせだけで組む（章の解決を再実装しない）。モジュール = 成員のノード +
  **成員の式**（`member_equations[].equation_id` → `paper.sections[].equations`。式の詳細層を持たない教材では成員の
  ノード対応が空になるため）、母線・吸い込み口 = 式。「論文の順で開く」は左ペインを論文の順へ切り替え、章と式のチップを
  強調する（アウトライン容器の `scrollTop` だけを動かす）。**原本 PDF の頁へのリンクは作らない**（構成図が出るのは TeX 経路の教材）。
- **見て分かるための要素（2026-11-23 の改善ループ・設計書 §11）**: 図の上の**要点の帯**（論文層の 問い・導いたこと・ねらい + 「読む順」。
  出所ラベル「AI による読み取り（未確認）」）/ 札は 3 行（**見出し = その式の日本語の説明（二層説明）の最初の 1 文** → 記号 → 工程の言葉。
  説明の無い札は「工程: 記号」で組み、**札に英語の要約を出さない**）/ 区画は読む順の番号 + 一文の説明（`schema.STAGE_HINTS` → DTO `stage_hints`）/
  キャンバスの記号は `schema.canvas_math`（添字を Unicode に。`plain_math` は変えない）/ 理論モジュール DTO の式ラベルに「番号なし: 」を付けない。
  **構造を見せる図は、教師と学生のペルソナ（初見の評価役）に実機の画面だけを見せ、30 秒で主題と骨組みを言えるかで確かめる。**
  用語の説明・段の間の矢印は既存データでは作れず、判断点として設計書 §11.4 に残した。
- **部品の短い名前（migration 103・設計書 §12・PN1〜PN7）**: 教員の明示操作「名前の候補を作る」で、部品（外枠・内側・母線・吸い込み口）ごとに
  14 字以内の日本語の名前を AI に作らせる（1 操作 = LLM 1 コール・修復 1 回まで・`THEORY_PART_NAMES_MAX_CALLS_PER_DAY`・scene / feature
  `theory_part_names` / `admin:theory_part_names`）。保存は `theory_part_names`（`part_key` = `module_key` / `eq:{式}` / `sink:{式,…}`・
  status = candidate / approved / dismissed / superseded・DELETE なし）。**候補は未確認と示して図に出す**（PV-O1 と同じ扱い）。確定・訂正・見送りは
  `PATCH /api/admin/theory-part-names/{id}`。**作り直しで倒すのは候補だけ**・見送った名前は同じ部品に再提案しない。名前は表示だけに使い、
  理論モジュールの stable_key・指紋・同一性候補の材料にしない（PN6）。core は `backend/core/theory_part_names/`、DTO への合流は route 層
  （`modules[] / foundations[] / sinks[].name`）。
- **アイコンの見た目（設計書 §13・IC1〜IC6）**: 札の左に**主役のバッジ**（`primary_family` の絵柄を白抜き）。色と外形は工程の 4 系統
  （置く = 丸 / 変える = 角丸の四角 / 絞る = 六角 / 確かめる = ひし形。正本は `schema.ICON_GROUPS` → DTO `icon_groups`、色は JS の 1 表）。
  絵柄は塗りのシルエット。札の枠は実線で、裏付けの区別は角の印（状態が混ざるときだけ。**全部同じなら印を描かず凡例の 1 文で言う** —
  全札に付く印は警告に見えた）。札に載せるのは名前と記号だけで、説明・工程の内訳は詳細ペイン。系統の見本は図の上の帯に置く。
- **矢印の経路（設計書 §15・RT1〜RT8）**: 描画ライブラリの線は使わず（`hidden`）、`theory-architecture-router.js`（ES5・DOM / vis 非依存の純関数
  `route` / `straightMetrics`）が**部品を避ける直交の折れ線**を引き、`theory-architecture.js` が `beforeDrawing` で描く。格子上の A*（折れ・同じ向きの
  重なり・交点に罰）→ 同じ通路の線を等間隔にずらすレーン分け → 短い線から引く。受け渡しの線は出発部品ごとに色分け。引き直すのは 初回・選択の変更・
  `dragEnd` だけ（毎フレーム探索しない）。Router が無い・失敗したら描画ライブラリの線に戻す。**`afterDrawing` の中から `redraw()` を直接呼ばない**
  （描画が入れ子になる。`setTimeout` で回す）。実測（論文 3 本）: 部品を横切る線は 0、重なりはほぼ 0、**交点は直線より増えた**（§15.4）。
  `mount().routeMetrics()` は検証用で画面に出さない。**線の図を直したら、部品の横切り・重なり・交点を実物の論文で数えて確かめる。**
- **入口**: 式の詳細層を持たない単層グラフの教材でも、モジュールが導出できれば層トグルに「主グラフ」「理論モジュール」を出す
  （従来は入口が無く、導出できている図に届かなかった）。
- **画面の確認**: 組み込みブラウザは開発スタックに届かない。描画用コンテナのイメージ（Chromium + Playwright）を開発用
  ネットワークにつないで歩く（`docker run --rm --network episteme-graph_episteme -v <作業用フォルダ>:/work --entrypoint python
  episteme-graph-video-renderer:dev /work/<スクリプト>.py`。ページは `http://frontend:3000`）。**クリックの確認は中央だけでなく
  四隅でも行う**（設計書 §10.2 の 5）。
- アンカーは `graph-review.module-paper-location`（件数の正本は `test_admin_help_ui_anchors.py`）+
  `docs/manual/teacher/26-admin-graph-review.md`。ガードレールは `test_theory_architecture_{core,ui_static}.py`。
- **非スコープ（v1）**: 部品の呼び名を AI が付ける / 内側のまとまりのキャンバス上での入れ子展開 / 学習者向け表示・作業台や
  図解への組み込み / 原本 PDF の頁へのリンク / 辺・部品の承認。

### 手法のカード（Method Cards — アイコンの族の下に型を置き、説明の行き先を 1 枚にする, migration 105, 2026-11-30）

構成図のアイコン（工程の族 12）に畳まれた手法の違いを、**型（閉じた語彙 33）**に分け、説明を「手法のカード」1 か所へ送る層。
正本は `docs/features/method_cards_design.md`（MC1〜MC11・§20 = Phase 1・§21 = Phase 2・§22 = Phase 3・§23 = Phase 4 の契約と実装記録）。Phase 1（語彙・同梱カード・
解決器・カード部品）・Phase 2（型の読み取り・確定・印）・Phase 3（名前のある手法）・Phase 4（学習者側）を実装済み。

- **語彙の正本は `core/method_cards/vocab.py`**（`METHOD_KINDS` = キー・族・日本語名・印）。JS に型の日本語名も印の表も持たない
  （DTO の `name` / `mark` を描くだけ）。分野の語を語彙・プロンプトに入れない（MC1）。
- **カードの置き場は共通ライブラリ**（`library_entries`・`entry_type='method'`・`body.method_card`・`candidate_key = mc|family|… / mc|kind|…`）。
  同梱 45 枚（`backend/library_common/method_cards.json`・生成は `backend/scripts/build_method_card_seed.py`）は AI の原案なので
  **候補で取り込み、凍結しない**。カードのキーは `family:{族}` / `kind:{族}.{型}`。
- **手順からカードへの解決は `core/method_cards/resolve.py` の 1 箇所**（確定の読み取り → 語だけで決まる型 → 候補の読み取り（教員の画面だけ）
  → 族。`other` は参照なし）。各面の DTO は参照 `{card_key, level, name, mark, reading}` を足すだけで、説明文を載せない（MC3）。
  画面は `window.MethodCard.open({card_key}, {document_id, step})`（`method-card.js`・下絵は `method-card-sketch.js`）。
- **型の読み取り（Phase 2）**: 教員の明示操作「手法の型を読み取る」だけが入口（`core/method_cards/kind_builder.py::build_and_store_readings`。
  束 20 件ごとに 1 コール・1 操作 4 コールまで・`METHOD_KIND_MAX_CALLS_PER_DAY`・scene `method_cards`・feature `admin:method_kinds`）。
  AI は族と型を語彙から選び、逐語の根拠を添える。検査は項目単位（語彙外・逐語でない引用は落とす）。保存は専用の表
  `method_step_kinds`（migration 105・`candidate / confirmed / dismissed / superseded`・DELETE なし・手順の UUID に結ぶ）。
  **同一性リンクには乗せない**（型は閉じた語彙で共通部品ではない。理由は設計書 §21.1）。行のある手順は読み直さない
  （確定・見送りを AI が上書き・再提案しない）。
- **族を変えるのは確定した読み取りだけ**。候補は輪郭の印と「未確認」の文で示す。族の実効値は理論モジュールの builder の 1 箇所で、
  `step_readings` を渡すのは `GET .../theory-modules` だけ。**保存行・stable_key・構造の指紋・学習者向けの面には渡さない**。
  A層の操作の語は書き換えない（MC10。解析の語は 15% が中身と合わない — IK-1300）。
- API: `GET /api/admin/method-cards[/{card_key}]` / `POST /api/admin/documents/{id}/method-kinds/propose` /
  `POST /api/admin/documents/{id}/method-kinds`（教員が手で付ける）/ `PATCH /api/admin/method-step-kinds/{id}`。書き込みは教材の編集権限。
  監査 `AUDIT_ENTITY_METHOD_STEP_KIND`。
- **名前のある手法（Phase 3・migration 106）**: カードのキーは `named:{slug}`・親は型（同梱の一部は族）。同梱の原案 60 枚
  （`backend/library_common/method_cards_named.json`・`mc|named|…`）も**候補で取り込み、凍結しない**。手順との結び付けは**同一性リンク**
  （`instance_element_type='derivation_step'`・手順の live 行の UUID）で、型の読み取りの表には置かない。作るのは 教員が手で結ぶ
  （`POST .../method-names`・その場で確定・手順の族と同じ族のカードだけ）か、手順 1 つの AI の原案（`name_builder.build_and_store_draft`・
  既存の一覧を渡して 既存を選ぶ / 新しく作る / 該当なし・`METHOD_NAME_MAX_CALLS_PER_DAY`・feature `admin:method_names`）。確定・見送りは
  **既存の同一性リンクの API**。解決の順は 確定の結び付け → 確定の読み取り → 語 → 候補の結び付け → 候補の読み取り → 族。**結び付けは族を変えない。**
  `derivation_step` のリンクは学習者の旅から除外している（`personal_graph/queries.py`）。同一性リンクの要素型を足すときは読み手
  （要素型の日本語名・表示名・所在・置き換わりの判定・学習者向けの除外・`element-vocab.js`）を全部確かめる。
- **学習者側（Phase 4・migration 109）**: 学習者に届くのは**凍結版のカードと確定済みの読み取り・結び付けだけ**（MC-O1 の推奨どおり）。同梱のカードは
  候補のままなので、教員が凍結するまで学習者にはカードが出ない（`available:false` → ボタンを出さない）。API は `routes/method_cards_learning.py`
  （`LearnerDisplayRoute`・受講ゲート・`GET /api/learning/courses/{cid}/method-cards/{card_key}`・`POST …/unclear`・取り消し）、core は
  `core/method_cards/{learner,unclear}.py`。「まだ分からない」は痕跡 kind `card_unclear`（本人のみ・自由記述なし・教員ロールは痕跡にしない）、
  教員向けは k-匿名の集約 `GET /api/admin/method-cards/unclear-insights`（制度指標 `method-card-unclear`）と G層 `method_card.unclear_pending`。
  関係の語彙に `requires`（前提・確定済みの 1 段だけ出す）。降下路の出典リビールの `items[].method_card`（番地のキーは `step_ref` —
  `step` は表示投影で内部 ID として置き換わる）と SA層の kind `method_card`（`selection.method_card_key`）が入口。画面は `method-card.js` の
  学習者モード（`open(ref, {mode:"learner", course_id})`）。**カードの本文に欄を足しても、同梱の取り込みは既存行を上書きしない** —
  既存の DB で欄が欠けるので、同梱由来のカードは読み時に `core/method_cards/bundled_defaults.py` の 1 箇所で同梱 JSON から補う。
- **カードの下絵（2026-12-05・migration なし・設計書 §24 SK1〜SK7）**: 契約の正本は `core/method_cards/sketch_contract.json`（30 型の 名前・描かれるもの・
  いつ使うか・欄・欄の種類・選択肢・配列の個数 `slot_counts`・整数の範囲 `slot_ranges`。見本フォルダに写しを置かない）、読み口と検査は
  `sketch_contract.py`（`schema.SKETCH_TYPES` はここから導く）、見本は `sketch_samples.json`、目録は `sketch_catalog.py`（絵の部品ライブラリの目録の
  `sketches` に合流・図解の絵の型にはしない）。`schema.Sketch` が保存の前に契約で検査する（同梱の組み立てもこれを通る・読み時は検査しない）。
  同梱由来・候補のまま・凍結版なし・一度も編集されていない行は、読み時に同梱 JSON の `sketch` / `picture` を使う（`bundled_defaults.pictures_follow_bundle`・
  DB に書かない）。描くのは `window.MCSketch.render(container, {type, labels, options}, {color, tex})`、DOM に付いた後の測り直しは `MCSketch.refit(container)`。
  **下絵の型・欄・選択肢を足すときは 契約 → 見本 → 描画 → 撮って確かめる の順。日本語名・見本を JS に写さない**（描画の型の一覧は契約との一致をテストで固定）。
- オーナー判断 MC-O1（未確定のカードを学習者に見せるか・推奨「見せない」）/ MC-O2（「まだ分からない」の k-匿名集約・推奨「見せる」）は
  推奨どおりに実装した状態で裁定待ち。
- ガードレール: `test_method_cards_*.py` / `test_method_kinds_*.py` / `test_method_names_*.py` / `test_method_card_sketch_{contract,catalog,defaults}.py`。

### 攻略の型のライブラリ（Attack Pattern Library — 論文が何に阻まれ、何を手放して進んだかを型で並べる, migration 107/108/110, 2026-12-03）

手法のカード（どう操作するか）の 1 つ外側 —「この論文は何に阻まれて、何を手放すことで先へ進んだか」— を部品にする層。正本は
`docs/features/attack_pattern_library_design.md`（AK1〜AK12・§18 = Phase 0 の実測・§19 = Phase 1〜3 の実装記録）。実測の記録と原案は
`docs/features/samples/attack_patterns/`。

- **語彙の正本は `core/attack_patterns/vocab.py`**: 妨げの型 11 + other（`OBSTACLE_KINDS`）と手放すものの型 5 + other（`CONCESSION_KINDS`）。
  分野の語を入れない。JS に日本語名を持たない（DTO の `*_name` を描く）。入らないものは `other` で保存する（AK1）。
- **攻略の型のカード**は共通ライブラリのエントリ（種別 `strategy`・キー `strategy:{slug}`・`body.attack_card`・`candidate_key = ak|{slug}`）。
  同梱 23 枚（`backend/library_common/attack_cards.json`・生成は `backend/scripts/build_attack_card_seed.py`）は AI の原案なので
  **候補で取り込み、凍結しない**。画面の名前は「攻略の型」で、「戦略」「手続き」と言い換えない。AI は攻略の型のエントリを起こさない（AK12）。
  攻略の型は手放すものの型を 1 つ持つが、論文によって変わる型は `concession_varies` で示す（23 枚のうち 11 枚）。
- **手法 → 攻略**は手法のカードの本文の欄 `concession` / `serves`（値の出どころは `samples/attack_patterns/cards/method_tags.json` →
  `build_method_card_seed.py`）。解決は `core/attack_patterns/resolve.py` の 1 箇所（名前のある手法は親の型の `serves` を読み時に引き継ぐ）。
  逆引きの行には出所「手法からの逆引き（論文の文との対応は未確認）」を必ず添え、読み取りの行と混ぜない。
- **攻略の読み取り**（Phase 2）: 専用の表 `paper_attack_readings`（migration 108・`candidate / confirmed / dismissed / superseded`・DELETE なし）。
  1 行 =「妨げの型・妨げの文・攻略の型・使った手順・手放した文（+ 論文ごとの手放すものの型）」で、**AI は文を書かず、材料の主張と手順を
  持ち手（P / L / S / K）で選ぶだけ**（AK2。参照は stable_key で持ち、読むたびに live 行へ解決する）。入口は教員の明示操作「攻略を読み取る」だけ
  （`builder.build_and_store_readings`・1 操作 1 コール・`ATTACK_READING_MAX_CALLS_PER_DAY`・scene `attack_patterns`・feature `admin:attack_readings`）。
  行のある `reading_key` は読み直さない（確定・見送りを AI が上書き・再提案しない）。書き込みは `readings_store.py` だけ・LLM を呼ぶのは `builder.py` だけ。
  読み取りは表示と検索にだけ使い、手順の族・理論モジュールの stable_key・構造の指紋・同一性候補・D層の台帳の材料にしない（AK10・AK-O2）。
- **読み時に導くもの**（保存しない・`derive.py`）: 論文の筋（確定した読み取りを段階の順に。順そのものを型としては言わない）・攻略の表
  （妨げの型ごとの列。2 軸の升にしない）・現れる論文（題の列挙・数を出さない・可視性 fail-closed）・同じ妨げへの別の攻略の比較。
  空は「このコーパスの中では例がありません」（AK5）。良し悪し・推奨を付けない（AK6）。
- API: `routes/attack_patterns.py`（`/api/admin/attack-patterns[/compare|/{strategy_key}]`・`/api/admin/documents/{id}/attack-readings[/propose]`・
  `PATCH /api/admin/attack-readings/{id}`。**`compare` は `{strategy_key}` より前に宣言**）。監査 `AUDIT_ENTITY_ATTACK_READING`。
  画面はグラフレビューの「この論文の攻略」・`method-card.js` の段 `strategy` と「攻略の表で見る」・2 本の論文の比較の「攻略」。
- **学習者側**（Phase 3・AK-O1 の推奨どおり）: 届くのは教員が確定した読み取りと凍結版のある攻略の型のカードだけ。カードが未凍結の間、
  筋の行は 妨げの型の名前・論文の逐語の文・手放すものの型の名前 だけを出し、攻略の型の名前とカードの参照は付けない。
  `core/attack_patterns/learner.py`・`routes/attack_patterns_learning.py`、discuss の開幕には印 `attack_storyline_available` だけを足して本体は遅延取得
  （区画「この論文の攻め方」・既定は閉じた details）。「予測してから見る」は精読モードのときだけ `predict_options` を並置に使い、保存しない・正誤を言わない。
  作業台には層 `attack_reading`（migration 110・本人が書ける対・`GET /api/me/workbench/parts/{id}/attack-compare` で並置・**共有はできない** = 409）。
- **教員の面は候補の段を持つ（2026-12-04・設計書 §19.7）**: 攻略の型のカードの「現れる論文」・攻略の表・同じ妨げの比較・2 本の論文の比較の「攻略」・
  グラフレビューの「この論文の攻略」は、確定と分けて「候補（未確認）」の段を出す（`readings_store.load_readings` が状態を選ぶ。
  `load_confirmed_readings` は学習者向けの包みで、**学習者向けの経路は候補を読まない** — `test_attack_patterns_teacher_candidates.py` が固定）。
  論文によって手放すものが変わる型は、カードの値に「典型: 」を添え、論文の行ごとにその論文の値を出す。確定の画面には「原文」の折りたたみと
  任意の理由 1 行（監査にだけ残し、教員の面の確定した行に `confirm_reason` として出す）。読める論文は空間と同じ `services.list_research_visible_document_ids`。
  **2 本の論文の比較の「攻略」は、行を「同じ攻略の型 / 同じ妨げに別の攻略 / A だけ / B だけ」で分け、確定・候補は行の中で言う**（段で切ると同じ型が
  並ばなかった — 設計書 §19.8）。「手放すもの」の言い方の正本は `vocab.concession_phrase(key, varies)`（論文によって変わる型は
  「論文によって変わります（典型: 〜）」の 1 句）。同じ文の重複は `derive.sentence_key` で畳む。
- オーナー判断 AK-O1（未確定を学習者に見せるか・MC-O1 に束ねる）/ AK-O2（手放したものを D層の前提と台帳に結ぶか・推奨「結ばない」）は裁定待ち。
- ガードレール: `test_attack_patterns_*.py` / `test_attack_readings_*.py` / `test_workbench_attack_part.py`。

### 検証シミュレーション層（Simulation Bridge, SB層 — 理論⇔シミュレーション⇔実験の翻訳層, migration 088, 2026-10-02）

理論モジュール（式の部分系）を**数値で走らせ、実験機のモデルを通し、論文が言う観測量が見えるか**を
確かめる製品機能。**主語は学習者**（学生が作って試す。試行に承認ゲートを置かず、教員の弁は共有物＝台帳・部品へ
入るときだけ — 2026-10-03 是正・設計書 §14 SB11〜SB15・migration 089）。正本は `docs/features/simulation_bridge_design.md`（SB1〜SB10・§4 データモデル・
§5 規則・§6 API・§12 実装記録）。uxsim（開発用のペルソナ通し受講テスト）から借りたのは「実行・審判・
是正者を分けて所見を記帳する」運転の型だけで、本層は教員・研究者が自分の教材に対して使い、結果は
D層の台帳へ**候補**として戻る。

- **不変条項の要点**: SB1 **シミュレーションの一致は検証ではない**（vision §2.8 の「分析妥当性」の候補。
  台帳では `indirectly_supported` 止まり・`directly_verified` にしない・閉世界「このモデルと配線のもとでは」）/
  SB2 3 部品の独立（理論プログラムは装置を知らず、配線は理論を知らず、比較器だけが両方を読む）/ SB3 コードは
  候補・実行は隔離（サーバ側 AST 許可リスト `ast_guard` + 別コンテナ `sim-runner`。**api-server プロセス内で
  `exec` しない**）/ SB4 比較器は決定論 / SB5 是正者は L層**凍結版**の部品の組み替えだけ（目録外は drop）/
  SB6 数値は教員向け計器として制度指標カタログ `simulation-agreement` に登録して出す・学習者向け経路なし /
  SB7 runs は append-only・programs / wirings は status 遷移・DELETE なし / SB8 A層非改変 / SB9 LLM は生成と
  改訂提案だけ・各 1 コール + 日次 CostGate・自動反復なし / SB10 復元式（`must_not_treat_as_source_extracted`）
  の印を program → run → 台帳候補まで写す。
- **3 部品**: 理論シミュレータ `simulation_programs`（LLM 候補 → 教員確定。`simulate(inputs, params) -> dict`）/
  実験機シミュレータ `instrument_wirings`（L層 `library_entries` の新 entry_type 3 種 `instrument_model` /
  `noise_source` / `signal_processing` を一本の信号経路に配線。`instrument.compose_instrument` が決定論で
  `simulate_instrument(signal, params, seed)` を合成）/ 比較器 `comparator.compare`（相対差・分離比・論文の
  記載値との差 → `label_vocab.SIMULATION_AGREEMENT_LABELS` / `SIMULATION_SEPARATION_LABELS` の段階ラベル +
  事実文 + `metrics`）。
- **core**（`backend/core/simulation_bridge/`、FastAPI 非 import）: `schema.py`（語彙・契約・事実文の正本）/
  `ast_guard.py` / `sandbox.py`（`SandboxClient`・transport 注入・未設定 / 不達は事実文の failed）/
  `codegen.py`（untrusted 区画 + structured_call・同一コール内修復 1 回）/ `instrument.py` / `comparator.py` /
  `revision.py` / `catalog.py`（凍結版部品の目録）/ `store.py`（`candidate_flow` 経由の遷移・台帳
  `simulation_candidates` の追記と確定）。sandbox 本体は `simrunner/`（リポジトリ直下・`backend/Dockerfile`
  は COPY しない・compose `sim-runner` は `internal: true` のネットワークのみ・`SIM_RUNNER_URL`）。
- **DB（088）**: `simulation_programs` / `instrument_wirings` / `simulation_runs` + `epistemic_ledger.
  simulation_candidates` + `knowledge_entry_types` 3 件のシード。`created_by` は TEXT（users FK なし）。
  同梱部品は `backend/library_common/instrument_parts.json`（`domain_key='unassigned'`・`seed.py` が
  cartridges と併せて走査・初版凍結）。
- **API**（`routes/simulation_bridge.py`・main.py 直接登録・`/api/admin/simulation/...`・閲覧 = viewable /
  生成・配線・実行・記帳 = editable）+ `routes/doubt.py` の `simulation-candidates/{cid}/confirm|dismiss`。
  監査 `AUDIT_ENTITY_SIMULATION`。U層 feature `simulation:codegen` / `simulation:revision`、scene
  `simulation`、env `SIM_RUNNER_URL` / `SIMULATION_RUN_TIMEOUT_SECONDS` / `SIMULATION_LLM_MODEL` /
  `SIMULATION_{CODEGEN,REVISION}_MAX_CALLS_PER_DAY`。可視性 6 軸の AI 通過点 2 件を `course_materials` に宣言。
- **学習者側（v1.1）**: `routes/simulation_lab.py`（`/api/learning/.../simulation/...`・`LearnerDisplayRoute`・本人所有のみ・
  他人の行は 404）。生成 → 自分で編集 → 採用 → 配線 → 予想（並置のみ・採点しない）→ 実行 → 「共有する」で
  `shared_at` + 台帳候補。痕跡は kind `verification_attempt`（本人のみ）。学習画面は教材区画「🧪 動かして確かめる」
  （`simulation-lab.js`・アンカー `material.simulation-lab`）。学習者 DTO は記号キーの写像をリストで返す。
- **UI（教員側）**: 教材管理の行 ⋯ メニュー「検証シミュレーション…」→ `admin-simulation-bridge.js`（ES5・
  `window.SimulationBridge`・DI 注入）。4 区画（理論モジュール / 配線 / 実行 / 記帳と改訂）。段階ラベルは
  サーバが解決した日本語を素通し（JS に表をミラーしない）。アンカー `materials.row-simulation` +
  `simulation.*`（件数の正本は `test_admin_help_ui_anchors.py`）+ `docs/manual/teacher/27-admin-simulation-bridge.md`。
- **運用上の前提**: PDF 経路の式は復元由来が多いので **TeX 経路の教材で使う**（再現性レビュー E-1）。
- **ガードレール**: `test_simulation_bridge_{store,migration,ast_guard,sandbox,codegen,instrument,comparator,
  revision,api,guardrails,ui_static}.py` + `test_simrunner_harness.py`。
- **第 21 周 = uxsim 8 場面による UX 検証と是正（2026-10-03・migration なし）**: 正本は
  `persona_enactment_testing_design.md` §19（場面 (a)〜(h)・行為 13・審判 `uxsim/oracles/simulation.py`）と設計書 §12.4。
  学生 6・教員 2 を砂場（TeX 4 本）に通し、課題 IK-0608〜0628 を起票。是正: 段階ラベルは「軸名: 段階」（軸名の正本
  `label_vocab.SIMULATION_AXIS_LABELS`）/ ゼロ出力は記号を名指し / 配線なしの `observed` は理論値（std None） / 生成 facts の
  `role=` は日本語化・残れば落とす / 重なりの事実文は両方の記号を名指し / adopt 応答に `FACT_ADOPTED`（本人の選択・教員の承認ではない）/
  観測系の主張の候補から本文の無い・内部 ID 形のラベルを外す（`service.is_readable_target_label` の 1 箇所・候補ゼロは
  `FACT_NO_OBSERVATION_TARGETS`）/ **SB13 の読み替え**: 3 軸とも未測定の run は共有しても台帳の候補を作らない
  （`FACT_SHARED_UNMEASURED`）/ overview の modules に `equations`（成員の式）と `to_sink` を additive 追加 /
  式の表示ラベルは論文層の正本（`graph_paper_layer.schema.equation_display_label` = 印字番号 → LaTeX の先頭 → 定義する記号 → 平文。
  `theory_modules/schema.py` の複製は委譲）/ SA層 4-e `simulation`（上記 SA層の節）。UI・アンカー・マニュアル・Copilot KB は第 2 波。
- **第 22 周 = 第 21 周の残根と通せなかった経路（2026-10-04・migration なし）**: 正本は `persona_enactment_testing_design.md` §19.6 と
  設計書 §12.5 / §14.5。砂場の運転は reset（SB層 3 表と台帳候補の要素も対象・`--exclude-persona` で (l) のレーンだけ残す）→ pin →
  snapshot、教員への editor 共有は所有者の共有 API（`uxsim/sandbox/grant_document_editors.py`）。core: 理論モジュールに
  `input_symbols` / `output_symbols`（受け取る記号 → 定める記号。`clean_symbol_name` / `symbol_match_key` が正本・`codegen.normalize_symbol`
  は委譲・指紋不変 = TM12）と `subtitle` / `output_symbols_note`（`FACT_NO_OUTPUT_SYMBOLS`）/ 適性判定 `suitability.assess_module`
  （損失・目的関数のまとまりは `simulable: false` + `FACT_NOT_SIMULABLE`・判定できなければ None・試行は止めない）/ codegen の資料は
  記号の名前だけ・英語要約は `summary`・記号表はこの式群の記号だけ・`io_contract.cannot_compute` + `FACT_CANNOT_COMPUTE` /
  学習者 run DTO に `ledger_decision {status, fact}`（§14.5・教員名と理由は出さない）/ `store.display_metrics`（配線なしの相対差・分離比は
  None・データ不変）/ 教員の記帳経路にも `is_unmeasured_run` → 422 / 台帳 GET に `simulation_candidates_decided`（`dismiss_reason`）/
  比較器のゼロの名指しは配線ありのときだけ・記載値の単位と出所を `FACT_REFERENCE_INPUT` と SA層の事実文に / **「平均化（N 回）」を
  実装**（`instrument._is_averaging_part` = 宣言の形で見分け、上流の段を n 回引き直して平均。分散 1/n・系統ずれ不変）/ 改訂案なしの理由
  （`FACT_NO_PROPOSAL_NONE` / `_ALL_DROPPED`）/ `separation_ratio` の表示名は「理論の出力と模擬観測のばらつきの比」。学習チャット:
  開いている実行についての問い（結果の語 + 共有・配線・前の実行 / share・run・wiring）は HELP に回さず RAG へ、解決器が
  `FACT_SHARE_MEANING_*` と `ledger_decision.fact` を渡す（`manual_help_kb_design.md` §9）。UI（第 2 波）: 「受け取る記号 → 定める記号」・
  副題・適性の文・`ledger_decision.fact`・判断済みの候補の折りたたみ（見送りの理由・日時）・権限の無い教員はボタン無効 + 理由
  （teacher overview の `can_decide_ledger`）・アンカー `simulation.ledger-candidate-decided`。ハーネスの投影は UI と同じ欄・同じ形
  （IK-0634）。課題 IK-0629〜0648。**オーナー判断の候補（推奨どおり実装・§14.5）**: 見送り理由の学習者開示（推奨: 出さない）/
  「担当教員」= 教材の編集者（推奨: そのまま）/ 英語 HELP に LLM を使うか（推奨: 使わない）。
- **非スコープ（v1.1）**: 自動反復 / 複数配線の自動探索 / Python 以外 / 実測データの取り込み /
  装置候補から `instrument_model` への自動昇格 / `evidence_lines` への記帳。

### 論文の図解（Paper Visual Explainer, PV層 — 図と音声解説で論文を一望する, migration 099/100, 2026-11-13）

取り込み済みの論文 1 本を **4〜6 枚の図と図ごとの音声解説**で一望できるようにし、1 枚ずつ送るスライドとして
再生できる層。教材図スタジオ（コースの教材の 1 箇所に置く図）とは別で、対象は論文（document）、素材は
パイプラインの解析成果。正本は `docs/features/paper_visual_explainer_design.md`（PV1〜PV10・§2 見本と原本照合の
記録・§13 pre-mortem・§16 実装記録）。見本は `docs/features/samples/paper_visual_explainer_2407_01221.html`。

- **不変条項の要点**: PV1 図は候補で始まり、教員の操作なしに承認済みにならない。学習者に届くのは承認済みの図と、独立照合が行われ指摘が付かなかった承認前の図（出所ラベル「AI による図解（未確認）」+ 事実文つき。2026-11-18 PV-O1 裁定「見せる」。選別は `projection.project_plates_for_learner` の 1 箇所）/ PV2 記号と数値は素材の式に
  逐語で現れるものだけ（満たさない図はその図だけ落とす）/ **PV3 AI は図の型と項目を選ぶだけで、描くのは決まった
  部品**（AI に SVG・HTML を書かせない。図は閉じた語彙の JSON 仕様）/ PV4 A層非改変・新しい格納庫を作らない
  （新設は音声キャッシュの表だけ）/ PV5 出所を図ごとに持ち見せる・復元由来の式に拠る図には事実文 / PV6 作り直しで
  倒すのは候補だけ（承認済み・見送り済みは AI が上書きも復活もさせない）/ PV7 内部の数値を見せない / **PV8 学習者の
  経路で AI も音声合成も呼ばない** / PV9 自動で開かない・自動で鳴らさない・視聴を記録しない / PV10 図は検証の状態を
  語らない（SL1）。
- **設計の出発点（§2.3）**: 解析成果だけから図を作ると、数値・記号は合っても**言い回し**がずれる（解析成果の語を
  論文の語として引用する・一部の記述を全体に広げる・消えるものだけ書いて残るものを書かない・見積もりを結果として
  書く）。機械検査では拾えないので、**生成とは別の呼び出しによる独立照合**と、**教員が原文と並べて確かめる画面**を
  手続に入れた。照合の指摘は候補で、図には自動で反映しない。
- **図の型（閉じた語彙 6 種）**: `glance`（問い・やり方・分かったこと）/ `chain`（流れ）/ `lanes`（使うもの → 決まるもの →
  残るもの → 関係）/ `comparison`（場合ごとの表）/ `range`（数値の範囲。条件の欄は必須）/ `premises`（仮定）。役割は
  4 語（`target` / `nuisance` / `observable` / `neutral`）で、色は役割にだけ結び付ける。型・役割・上限・Pydantic
  モデルの正本は `backend/core/visual_explainer/schema.py`。**分野の語を語彙・プロンプトに入れない**。
- **保存**: `element_explanations` に相乗り（`element_type='document'`・`kind='contextual'`・**`role='visual_plate'`**。
  role の語彙の正本は `core/element_explanations.py::ROLES`）。`body` = 説明文、`evidence` = `plate_type` / `order` /
  `title` / `spec` / `narration` / `sources` / `notes` / `flags` / `review_findings` / `source_fingerprint` / `language`。
  図は中身（式の LaTeX）を自分で持ち、読むたびに成果へ結合しない。鮮度は議論のきっかけと同じ
  `core/discuss/authoring.compute_source_fingerprint`。作り直しは既存の `insert_candidates`（倒す範囲のキーに role を
  含むので議論のきっかけを巻き込まない）。説明文の無い図は `body` に題を入れ `flags.caption_is_title`。
  **説明レビューキュー（`deliberation.js`）は document スコープの行を role で分ける** —「この論文の図解」は独立の
  グループ。
- **core（`backend/core/visual_explainer/`、FastAPI 非 import・`DELETE FROM` なし）**: `schema.py` / `material.py`
  （素材表。持ち手 `B`/`T`/`E`/`Y`/`M`/`S`/`C`。成果は `document_run_artifacts(policy="adopted")` だけ）/ `prompt.py`
  （生成と照合の規則を定数に分ける）/ `validator.py`（V1〜V9。図単位で落とす。内部 ID の語彙は
  `core/display_projection` を import して使う）/ `verify.py`（独立照合）/ `builder.py`（**`build_and_store_plates` が
  唯一の生成経路**: 素材 → 生成 → 検査 → 0 枚か絵の型不足なら 1 回修復 → 照合 → 指摘があれば 1 回作り直して再照合 → 保存。LLM は最大 5 回）/ `store.py` /
  `projection.py`（許可したキーだけ。学習者向けに `review_findings`・`flags`・指紋・状態を出さない）/ `audio.py`。
- **生成の入口は教員の明示操作だけ**（パイプラインのステージにしていない）。教材管理の行メニュー「図解…」→
  「図解を作る」。`POST /api/admin/documents/{id}/visual-explainer/propose`（編集権限 → `consume_daily_quota` →
  builder → 監査）。上限 `VISUAL_EXPLAINER_MAX_CALLS_PER_DAY`（**操作の回数**）、モデルは scene `visual_explainer`
  （env `VISUAL_EXPLAINER_LLM_MODEL`・空は analysis）、U層 feature `admin:visual_explainer` /
  `admin:visual_explainer_verify` / `admin:visual_explainer_tts`。
- **音声**: 教員の明示操作で 1 枚ずつ生成し、新表 `document_plate_audio_cache`（`UNIQUE(explanation_id, voice)`・
  `text_hash`）にキャッシュ。**配信はいまの原稿のハッシュと一致するときだけ**（原稿の編集は行の ID も変わるので
  二重の歯止め）。学習者の配信 2 本（`/api/learning/courses/{cid}/visual-plates/{pid}/audio`・
  `/api/learning/documents/{ref}/visual-plates/{pid}/audio`）は、受講できるコースのソースであること（後者は閲覧可）・
  承認済み・document の一致・音声が在ること、のどれが欠けても同じ 404。**既存のレクチャー音声の配信の形
  （受講の確認が無い — IK-1193）は踏襲しない**。
- **API**: admin = `routes/visual_explainer.py`（GET・propose・`PATCH /api/admin/visual-plates/{id}` = 説明文と原稿の
  編集。新しい行を作って旧行を倒す）+ `routes/visual_explainer_audio.py`（音声の POST・GET）。承認・見送り・一括は
  **既存の説明レビュー API をそのまま使う**。DELETE ルートなし。
- **学習者**: discuss の開幕 DTO の `documents[].visual_plates`（承認済み + ラベル付きの承認前。出せる図が無ければキーを足さない）→ 論文の区画
  「図で見る」（既定は閉じた details）→「▶ 音声解説つきで再生」。図の仕様は DTO の `plate_spec` に入れ、
  `display_projection.VERBATIM_KEYS` で射影を素通しにする（LaTeX の添字が内部 ID の形に当たって壊れないため。
  同じ語彙の検査は保存の前に 1 回通す。**仕様のキー名に禁止キーを使わない**ことを schema のテストが固定）。
- **フロント**: 共有レンダラ `paper-plates.js`（ES5・`window.PaperPlates.render / openPlayer`。学習・管理の両方が
  読む。文字は `textContent`、数式は KaTeX。**スライド再生の時間換算は `app.js` の `simulatePlayback` と同じ値**で、
  一致をテストが固定）+ `css/paper-plates.css` + `admin-visual-explainer.js`（ES5・`window.VisualExplainer`。図の横に
  出所と照合の指摘を並べる）。**図の描画を画面ごとに再実装しない**。アンカー・マニュアル
  （`docs/manual/teacher/28-admin-visual-explainer.md`・`student/02-student.md#visual-plates`）・Copilot capability
  `materials.visual_explainer`（道案内のみ）。件数の正本は `test_admin_help_ui_anchors.py`。
- **音声解説つきの動画（2026-11-18・migration 100・設計書 §17）**: 承認済みの図を順に写し、図ごとの読み上げを重ね、
  **読み上げの文ごとに図のどこを見るかを切り替える** MP4。絵は共有レンダラのまま（**映像生成 API は使わない** — PV3）。AI が
  決めるのは演出だけで、`core/visual_explainer/direction.py` が原稿を決定論で文に割り（`split_narration`）、
  `targets.py::enumerate_targets` が仕様から列挙した部品のキー（`paper-plates.js` の `data-pp-key` と同じ文字列）の中から
  文ごとの `focus` と 1 枚に 1 つまでの `emphasis` を 1 コールで選ばせる（feature `admin:visual_explainer_direction`。失敗は
  演出なしで続行）。描画は別コンテナ `videorenderer/`（Playwright の Chromium + ffmpeg・`render-internal` だけに参加・
  `VIDEO_RENDERER_URL`・クライアントは `render_client.py`）で、**レンダラの複製を書かずビルド時に同じ JS / CSS を COPY する**。
  保存は `document_plate_videos`（1 論文 1 本・`status` = rendering / ready / failed・`content_hash`）。**配信は ready かつ
  いまの承認済みの図から計算したハッシュと一致するときだけ**（無効化を入口に書かない）。生成は教員の明示操作
  `POST /api/admin/documents/{id}/visual-explainer/video`（202・裏スレッド・`VISUAL_EXPLAINER_VIDEO_MAX_CALLS_PER_DAY`）、
  学習者は開幕 DTO の `visual_video` → `GET /api/learning/courses/{cid}/documents/{did}/visual-video` /
  `/api/learning/documents/{ref}/visual-video`（fail-closed・この経路で AI / 音声合成 / 描画を呼ばない）。動画に入るのは承認済みの
  図だけ（PV-O1 で見せる承認前の図は入れない）。画面はポーリングせず手動の「更新」。
- **初学者に伝わる絵（2026-11-19・migration なし・設計書 §18）**: 受け手（その分野に初めてふれる学生の役）に動画を見せて「わかりにくい」
  と評価されたことから、①構成の型（図の `section` = stage / term / question / mechanism / result / limits / summary。validator が
  この順に並べる・1 本 7〜9 枚・glance はまとめだけ・premises は限界だけ）②**絵の型 12 種**（`schema.PICTURE_PLATE_TYPES` =
  scene / peaks / plane_regions / elimination / scatter_pair / dist_shape / curve_window / fraction_bars / inflow / rescaled_ruler /
  mix_separate / scale_layers。AI は型と欄を選ぶだけで描くのは `paper-plates.js` = PV3 不変・軸に数値目盛りなし・
  「模式図です」を固定表示・2 枚未満なら作り直し）③一般的な説明の帯 `general_note`（論文の記述と分けて表示・数字や式を含めば空に・
  照合の種別 `general_error`。**オーナー判断 PV-O2 は 2026-11-20 に「入れたままにする」で裁定済み** — 帯とラベルで分ける・数字や式を含めば空にする検査と照合は外さない）④読み上げの規則（並べた順に話す・全部品に触れる・数字は条件と組）
  ⑤照合で指摘が付いたら 1 回だけ作り直して再照合（1 操作の LLM は最大 5 回）⑥強調で部品を拡大しない。**解説物は原文との
  一致だけでなく、受け手が見て分かるかで評価する。部品キーは Python（`targets.py`）と JS で同じ文字列**（fixture
  `picture_plates.json` を両側のテストが読む）。
- **対象の像と絵に重ねる札（2026-11-20〜21・migration なし・設計書 §19）**: 初学者役の「グラフは読めるが、軸の『もの』を見たことがない」から、
  対象そのものの像の型 20 種を足して絵の型は **32 種**（空間・宇宙 = curved_space / expanding_grid / structure_web / sightline_distortion /
  point_tuples / nested_zoom / sky_shells / clump_anatomy / worldlines / mesh_scales / fluid_response / structure_growth / field_map /
  question_fork、粒子・装置・立体の面 = particle_decay / collision_event / apparatus / landscape_surface / projection_shadow / model_knobs）。
  描画は `paper-plates-space.js` / `paper-plates-matter.js` が共有レンダラの登録口 `PaperPlates.registerPicture` に足す（PV3 不変・
  遠近法と陰影で立体に・宇宙の中を描く型は暗い窓に光る点と線）。**型ごとに「画面に実際に描かれるもの」を宣言し
  （`schema.PICTURE_DRAWN_CONTENT`・`COSMIC_PLATE_TYPES` / `PARTICLE_PLATE_TYPES`）、違う種類の対象に使わせない**。図の共通の欄
  `overlay`（限界 = scope: 扱った部品は通常・ほかは霧と斜線 / まとめ = pins: 結論の絵に 問い・やり方・分かったこと の札をピンで刺す。
  target は部品キーで `display_projection.VERBATIM_KEYS` に登録）。構成の検査は `validator.composition_issues`（作り直しの理由に回し、
  1 本 1 枚の型の 2 枚目だけ外す）。動画の舞台は絵を画面いっぱいに合わせ（`stage.js` の `fitPicture`・`layout: "wide"`）、ピンは部品の
  `data-pp-anchor` に刺す。**新しい絵の型は、契約（欄・部品キー）→ schema / targets / fixture → 描画 → 見本を撮って目で確かめる、の順で足し、
  受け手役には「何を・なぜ・何が分かったかを 3 文で書けるか」で評価させる。**
- **絵の部品ライブラリ（2026-11-23・migration なし・設計書 §20）**: 図解の絵の部品を機能の外からも使える部品集にした。①目録 =
  `core/visual_explainer/catalog.py::build_catalog`（schema / targets / label_vocab からの導出・見本の正本は `catalog_samples.json`）と
  `GET /api/admin/visual-plates/catalog`（教員以上・読み取り専用）②呼び出し口 = `PaperPlates.pictureTypes()` / `renderPicture(…)`（図解の枠なしで
  絵 1 枚）/ `describeKeys(…)` ③部品ギャラリー = 図解のモーダルの「部品の一覧」（`admin-plates-gallery.js`）。描画は登録口
  `registerPicture(type, fn, {group, wide})` にそろえ、`paper-plates.js`（核）/ `-chart.js`（量の模式図 12）/ `-space.js` / `-matter.js` の 4 本。
  **新しい絵の型は設計書 §20.5 の順で足し、型の一覧・見本・日本語の表を別の場所に書き写さない。外から仕様を渡す側は必ず validator を通す。**
  目録の応答には手法のカードの下絵 30 型が `sketches`（グループ「手法の下絵」）として載る（正本は手法のカードの側 §24・設計書 §20.7）。
  「部品の一覧」は `/api/api/…` を要求して実機で空白のまま出荷されていた — **画面の確認は応答を差し替えた環境だけで終わらせず、実機の URL のままで 1 回開く。**
- **照合の指摘の種別（2026-11-22・設計書 §19.4d）**: 学習者への表示を止めるのは論文との食い違いの指摘だけ（`projection.blocks_learner_display` の
  1 箇所）。伝わり方の指摘 `clarity` は教員の画面と作り直しに使い、表示は止めない。山・領域の絵は欄 `relation` から位置と幅を決める（§19.4c）。
- **特有の概念の図・自由描画・末尾のステージ（2026-12-13・migration なし・設計書 §21・PV11〜PV16）**: オーナー裁定で PV3 を改訂 —
  **本体の 7 区画は閉じた部品のまま、「この論文ならではの概念」の図（`section="concept"`・`plate_type="freeform"`）に限り AI が SVG を描く**。
  作るのは `core/visual_explainer/concepts.py` だけ（概念を選ぶ 1 コール → 概念ごとに描く 1 コール・サニタイザで落ちたら 1 回描き直し →
  機械検査 → 本体とは別の 1 コールで照合）。**SVG を保存してよい形にするのは `freeform.clean_svg` の 1 箇所**（教材図スタジオの
  サニタイザ）で、`schema.FreeformSpec` が保存の前に必ず通す。画面は SVG を DOM に差し込まず data URI の `<img>` で出す。概念は節の本文の
  逐語引用を必須にし、図の中の文字（`freeform.svg_texts`）にも内部 ID・禁止語・数値の検査を掛ける。形そのものは機械で検査できないので、
  注記（`label_vocab.PLATE_FREEFORM_NOTICE`）を図ごとに出す。**本体の生成の語彙（`PLATE_TYPES` / `SPEC_MODELS` / `PLATE_SECTIONS`）には
  足さず、保存・投影・描画だけが `STORED_*` で受ける**。上限は env `VISUAL_EXPLAINER_MAX_CONCEPT_PLATES`（3・0 で作らない）・
  feature `admin:visual_explainer_concept`。パイプライン末尾のステージ **`visual_explainer`**（`identity_candidates` の後・`llm_kind=text`・
  `model_policy=False`・非致命・env `VISUAL_EXPLAINER_PIPELINE_ENABLED`）は同じ `build_and_store_plates` に**今回の run の解析結果**を渡す
  （採用 run を読むと 1 つ前の解析から作る）。教員が承認した図のある教材では作り直さない。解析済みの論文のやり直しは
  `backend/scripts/backfill_visual_explainer.py`。入口は知識の空間の「図解を見る」（スライド再生を空間の上に開く・押したときだけ取得）と
  グラフレビューの「図解を見る」。ステージは音声を作らない（音声は承認済みの図だけ）。
- **ガードレール**: `test_visual_explainer_{schema,store,api,opening,material,validator,builder,guardrails,audio,audio_api,admin_ui_static,direction,video,video_api,video_ui_static,picture_plates,concepts,stage}.py` / `test_videorenderer_static.py` /
  `test_paper_plates_ui_static.py`。
- **非スコープ（v1）**: パイプラインのステージ化 / 論文の原図に注釈を付ける型 / 学習者が自分で作る・図への異議 /
  教材への埋め込み・学習チャットの文脈への供給 / 図の仕様の対話編集 / 視聴の計測。**オーナー判断 PV-O1**
  （承認前の図を出所ラベル付きで学習者に見せるか）は 2026-11-18 に「見せる」で裁定済み（設計書 §15・§16.7。
  音声は承認済みの図だけのまま）。

### 共通ライブラリの構想と式の層（migration 101, 2026-11-21）

共通ライブラリは「論文をまたいで同じ形を同じものとして扱う場所」。正本は `docs/features/shared_library_vision_design.md`
（語・式・手続き・前提・確かめ方の 5 層・CL1〜CL10・§12 実装記録と実測）。段 0〜1 を実装済み。

- **CL3 / CL4**: 候補は別の論文 2 本以上に現れる形だけ。**本文の近さ（chunk-proxy）は探す範囲を絞るだけで、単独では候補を作らない**。
  規則 ③ は「近傍で絞り、骨格の一致で決める」。旧来の `vector_similarity` 単独の候補行は消さず、ナレッジライブラリの一覧の既定から外す
  （`include_proximity_only=true` で含める・`proximity_only_hidden` と事実文を返す）。
- **規則 ⑦ = 式の骨格の一致・段つき・集まり単位**（`identity_candidates.run_equation_skeleton_rule`・規則の版 `r10-equation-groups`）:
  骨格の正本は `core/library/equation_skeleton.py`（純関数・骨格の版 `s2`。表示だけの命令を落とし、命令の別名を揃え、記号を初出順のプレースホルダに
  置き換える。数値は N。自明な式は `is_substantial`、**一般形（係数つきの和・1 変数の多項式・関数 2 つ以下の積の期待値・右辺が和だけの分解）は
  `is_generic_form` / `is_generic_equation` で候補にしない**）。段は強い順に 骨格 → 記号と添字を塊にした骨格 → 符号と並びを無視した骨格 → 部分式
  （`EQUATION_SUBEXPRESSION_ENABLED` で切れる）。段の語彙と事実文の正本は `core/library/schema.py::EQUATION_MATCH_TIER_TEXTS`（段が弱いほど弱く言う）。
- **候補は「結ばれる式の集まり」で 1 行**（`core/library/equation_groups.py`）: 毎回コーパス全体を同じ規則で導出し（流す順に依存しない）、式ごとの最も強い
  一致を辺にして連結成分にまとめる。部分式の辺は、相手が別の部分式を最も強い一致にしているときは張らない（別の形が 1 つに連なるのを防ぐ）。
  1 つの集まりにつき同じ論文（別の版を含む）からは代表の 1 式だけを結ぶ。エントリは `entry_type='equation'`・`candidate_key = cand|eq|g|…`・
  `mapping_justification='skeleton_match'`。名前は「何を定める式か」から付け、仮であることは `body.name_provisional` で示す（字句を区切った LaTeX・
  内部 ID を名前に入れない。数式は `summary` / `body.matched_form_latex` に `$…$` で持つ）。evidence には**自分の側の記号表・部分式だけ**を書く。
  上限 env `IDENTITY_EQUATION_CANDIDATES_MAX_PER_DOCUMENT` は集まりの数で数える。
- **機械による整理**: 段の実行のたびに、いまの導出が出さない「誰も判断していない機械由来の式の候補」を倒す（`retire_unproduced`。行は消さず、
  エントリ `dismissed`・リンク `rejected`・`decided_by` は NULL・evidence に `basis: rule_retired`）。印つきの行は導出がもう一度出せば候補に戻る。
  **人が判断した行には触らず、人の見送りは従来どおり再提案しない。**
- **実測（29 論文）**: 式全体の骨格だけでは別の論文どうしの一致は 2 組。段つき + 部分式 + 集まりで 13 件（2 点関数の定義は 5 論文で 1 件）。
  **有効場理論の 5 本の中ではどの段でも一致 0** — この群は式の形ではなく、人の記帳か理論モジュールの構造で見る（設計書 §12.3〜12.5）。
  **式の同一性を言うときは骨格を通し、文字列の正規化の一致に頼らない。機械が拾える同一性には限りがあるので、人が結ぶ経路（作業台の部品の現れ方）を併せて使う。**
- ガードレール: `test_equation_skeleton_{core,rule,guardrails}.py` / `test_equation_groups.py` / `test_equation_candidates_ui_static.py`。

### 作業台（Workbench — 自分の部品と枠を立て、コーパスと AI にぶつける, migration 102, 2026-11-21）

利用者（全ロール）が**自分の枠**（問い・軸・領域・概念で論文を並べ直したもの）と**自分の部品**を作り、当てはまりを数で見て、AI の反例と
対立する枠を受けて直す場。正本は `docs/features/workbench_design.md`（WB1〜WB8・オーナー判断 WB-O1〜O4・§11 実装記録）。
ミッションの置き直し（`docs/vision.md` §1.3）の実装。

- **不変条項の要点**: WB1 持ち主は本人（他人の行は 404）/ WB2 作業台の中に承認は無い（共有は本人の明示操作 → 既存の弁）/ WB3 読める論文の中だけ /
  **WB4 AI は本人の枠を書かない**（対立する枠 `origin='ai_rival'` は読み取りと退きだけ = 409・本人の枠へ写す API を作らない）/ WB5 出所を行ごとに持つ・
  AI の文は逐語の根拠が無ければ項目を落とす / **WB6 数は本人に見せる**（教員向け集約・順位は作らない）/ WB7 消さない / WB8 既存の層は変えない。
- **作業台の中に限り、既存の原則の一部を外している**（WB-O4: 全体の一望・本人への数・AI の丸ごとの対立案・本人の確定）。ほかの層へ持ち出さない。
  ルーターは `LearnerDisplayRoute` を付けず、`test_display_projection_guardrails.py` の対象外リストに理由つきで載せてある。
- **DB（102 / 104）**: `workbench_frames` / `_frame_nodes` / `_frame_placements` / `_frame_fits`（追記のみ）/ `workbench_parts` / `_part_instances` / `workbench_challenges`。
  置き方は**論文 × 軸で 1 行**（104 の `axis_key`・軸の決め方の正本は `fit.node_axis_keys`・読み手は `fit.effective_placements`）。
  当てはまりは範囲の論文が 6 本以上ならノードごとの標準化で判定する（絶対の閾値だけだと同じ分野のコーパスで全部置けた — 設計書 §11.10）。
  `owner_id TEXT`（users FK なし — **アカウント削除で作業台の行は消えない。扱いは未決**）。`workbench_` の表を読んでよいのは作業台のモジュールだけ。
- **core（`backend/core/workbench/`、FastAPI 非 import）**: `store.py`（全関数が `owner_id` 必須・論文に触れる関数は `allowed_document_ids` 必須・`DELETE FROM` なし・
  本人が置いた行は自動の再計算で上書きしない・ノードか範囲を変えると `revision` +1）/ `fit.py`（当てはまり = ノードの埋め込み 1 バッチ
  `embedding:workbench_fit` × `ranking.document_centroid` の cosine・閾値は `label_vocab.ANCHOR_LANDING_THRESHOLD_*`・失敗は `available:false` で本人が置いた分だけ）/
  `compare.py` / `share.py`（部品を `library_entries` の candidate に出す・`manual_curation`・`cand|wb|{part_id}`）/ `material.py`・`prompt.py`・
  `challenger.py`（`workbench:counterexample`）・`rival.py`（`workbench:rival_frame`）— 各 1 コール・生成関数はルートが注入・上限の消費は 422 の検査の後。
- **API**: `/api/me/workbench/...`（`routes/workbench.py`・`_get_current_user`・DELETE なし）。全ロールの論文取り込み `POST /papers/upload`（本人のみ閲覧・
  `WORKBENCH_UPLOAD_MAX_PER_DAY`）。env `WORKBENCH_{FIT,CHALLENGE,RIVAL}_MAX_CALLS_PER_DAY` / `WORKBENCH_LLM_MODEL`（scene `workbench`）。
  可視性 6 軸の data_kind `workbench`。監査 `AUDIT_ENTITY_WORKBENCH`（共有の操作）。
- **画面**: `workbench.html` / `js/workbench.js` / `css/workbench.css`（独立ページ・`eg_token`・文字は textContent・サーバのラベルは素通し・ポーリングなし・
  ページ内に `data-ui-anchor` なし）。入口は学習画面 `topbar.workbench` と管理画面 `header.workbench`。
- ガードレール: `test_workbench_{store,fit,compare,api,guardrails,migration,challenger,rival,ai_api,ai_guardrails,ui_static}.py`。
- **非スコープ**: 枠・部品のグループ共有 / 利用者が前提を仮に倒す操作 / 自分の切り方（モジュールの境目）/ 管理画面のタブの組み直し / 別分野での転用の確認。

### 紹介の枠（Reading Path — 指導者が、読む順と見る所と問いを若手に渡す面, migration 112, 2026-12-11）

指導者（`research.work` = 研究者・教員・管理者）が順序つきの読む順を書き、既存の開示範囲の語彙で若手に渡す層。正本は
`docs/features/reading_path_design.md`（RP1〜RP8）。要求の出どころは LQG 周回（uxsim/runs/lqg_loop/r1/T2_exam（gitignore 対象の周回記録） §4-1）。

- **作業台の枠とは別の種類**（別の表・別のルーター）。作業台の WB1（本人のみ）・非スコープ（枠のグループ共有）は不変で、
  作業台の中の例外（WB-O4 = 数を本人に見せる等）は持ち出さない — 読み手のルートは `LearnerDisplayRoute` を通り数を出さない。
- **項目**: 段（見出し）か論文（取り込み済みの document・解析中も可）+ なぜ読むか + 見る所（論文層 DTO の章か式。送るのは ID だけで
  ラベルはサーバが付け直す = RP4・自由文の章名を保存しない）+ 問い 0〜3 + 探す方向。語彙・上限の正本は `core/reading_paths/schema.py`。
- **宛先は private（既定）/ group（書き手が所属するグループ）/ public（`teach` だけ）**。**渡しても論文の閲覧権限は広がらない（RP3）**:
  可視性は `services.list_research_visible_document_ids`（document 直付け discuss の `can_view` と同じ直接の可視）を必須引数で受け、
  題は `ANY(:doc_ids)` で可視集合との積だけを引く。閲覧できない論文の項目は題・本文・ID を出さず「この論文は閲覧できません。」だけ。
- **監視にしない（RP5）**: 自動で開かない・バッジ / 未読の印なし・読んだ印・閲覧の事実を記録しない・新しい痕跡の kind を作らない。
  退役は status 遷移（DELETE なし）。共有の操作は `AUDIT_ENTITY_READING_PATH`（本文は載せない）。
- **実装**: migration `112_reading_paths.sql` / core `backend/core/reading_paths/`（schema / store / projection / look_choices。FastAPI 非 import）/
  route `routes/reading_paths.py`（`/api/admin/reading-paths` = `route_capabilities.py` に `research.work` で宣言・`/api/learning/reading-paths` =
  全ロール読み取り専用）/ `account_lifecycle.RETAIN_TABLES` に `reading_paths`。
- **画面**: 読み手は学習画面のサイドバー「📚 紹介された読む順」（`sidebar.reading-paths`・`js/reading-path-view.js` = `window.ReadingPaths`）。
  題 → `CorpusSea.openDocument`（document 直付け discuss）、問い →「入力欄に入れる」（送信は本人）。書き手は独立ページ `reading-paths.html`
  （`js/reading-path-editor.js`・入口は作業台のトップバー「紹介の枠」・管理画面のタブは足していない）。マニュアルは
  `student/02-student.md#reading-paths` と `teacher/31-teacher-reading-paths.md`（`RESEARCHER_TEACHER_FILES` に宣言）。
- **論文の議論への注記（§13・RP-N1〜N3）**: 本人に宛てられた読む順のうち当の論文の項目の注記を、document 直付けの議論の開幕 DTO
  `reading_path_notes` と議論の system 末尾の区画に出す（`core/reading_paths/notes.py`・出どころは指導者の注記と明示・保存なし・LLM 0 回・コース配下の議論には出さない）。
- ガードレール: `test_reading_paths_{store,api,ui_static}.py` / `test_reading_path_notes.py`。
- **非スコープ（v1）**: 若手の答えの提出 / 読んだ印・進み具合 / 指導者向けの集約 / AI による読む順の生成 / 未取り込みの arXiv 論文 /
  見る所からグラフレビューの「論文の順」への入口。オーナー判断 RP-O1〜O3（設計書 §10）は推奨どおりに実装した状態で裁定待ち。

### 論文の再現性レビューと是正（migration なし, 2026-09-19）

Phase 0〜4 実装後の**再照合**（実論文 12 本の原本 ⇄ 成果）。正本は
`docs/architecture/knowledge_reproduction_review_2026-09-19.md`（E-0〜E-12・判断 J-1〜J-4・
§5.2 改善しきれないものの理由・§7 実装記録。課題ナレッジ IK-0328〜IK-0343）。結論: 文章層と
学ぶ単位（section_block）は忠実、**式・導出・図表の層は PDF 経路で未再現**だった。以下は現行の姿。

- **打ち切りの既定は「上限なし」**（E-2 / J-3）。並び順・節単位の層化サンプリング・上限解決の正本は
  `src/episteme_graph/agents/stratified_sampling.py`（rhetorical_role は委譲）。上限を敷く運用は env
  `CLAIM_QUALIFICATION_MAX_SPANS` / `EQUATION_SEMANTICS_MAX_EQUATIONS` /
  `EQUATION_SEMANTICS_MAX_INLINE_EQUATIONS`（inline だけ既定 32）/ `PAPER_SKELETON_MAX_SECTIONS` で明示
  （`RHETORICAL_ROLE_MAX_BLOCKS` と同じ「値の正本は env」パターン）。**新しい入力 builder に `_MAX_*` の
  先頭切り捨てを書かない**。paper_skeleton / claim_qualification / equation_semantics（母集合 = 式ブロック +
  inline 候補）/ thesis_reconstruction に coverage が付き、**resume 経路でも artifact 由来の被覆を
  `details.source="artifact"` 付きで報告する**（E-7。`upsert_analysis_run` は stage の dict を丸ごと置換する）。
- **PDF 由来の数式の信頼連鎖**（E-1）: prompt は原文を隠さず untrusted 区画で提示（J-2）。導出の veto は
  その式固有の疑い（mismatch / ラベル不一致 / corrupted）に限定し、`pdf_text_layer_untrusted` だけなら既存の
  救済条件（`reconstruction.confidence >= 0.7` 等）で判定（J-1。`EquationConsistency.untrusted_pdf_only()`）。
  救われても `must_not_treat_as_source_extracted` / `can_support_claim=False` は不変で、復元由来しか backing の
  無い node / edge / step は **`partially_source_backed` 止まり**（`RECONSTRUCTION_BACKED_REASON`。正本は
  `derivation_chain/schema.py`、印はローカル chain と system 導出の**両方**の step が書く — R-1）。mismatch かつ
  低信頼の record は label を退避し `semantic_status='unknown'` に降格。導出は式 chain と claim chain の併走。
  `chunks.formulas[].reconstructed` / `latex_source`、学習者向け事実文は `label_vocab.RECONSTRUCTED_EQUATION_NOTE`
  （DTO `latex_note` / `label_note`・JS にミラーしない）。
- **文書構造**（E-4）: GROBID の `<back>/annex` を歩く・body/back 直下の `<figure>` / `<figure type="table">` を
  caption block に・表本体は行テキストで保持・`head/@n` から level / parent・REVTeX `FIG. 1.` caption・走り込み
  見出し。`Section.section_number` / `is_appendix`、`metadata.structure_recovery`。
- **役割判定**（E-3）: span のオフセットは LLM に要求せずサーバ側で決定論解決（`repair.py::resolve_span_offsets`、
  検証基準は不変。訂正したときは本文のスライスを `span.text` にする — R-2）。修復失敗・unknown 比率は `summary_stats`。
  表本体（`raw.in_table`）は役割判定・主張採否の母集合に入れない（R-4）。
- **接続**（E-8〜E-10）: node↔部品は claim 交差でも突合。辺に `graph_layer`。導出 step は裸 ID と合成 ID
  `{derivation_id}:{step_id}` を併記（A層は `knowledge` 層の語を書かない・一致はテストで固定）。claim 参照の
  `claim:` 正規化の正本は `backend/core/knowledge_objects/references.py`（discuss opening / theory_components /
  export gate が使う）。承認ゲートは `claim_ids` / `equation_ids` を出典として読み時受理し `source_chunks` は
  根拠 claim の chunk から導出（弁は維持）。**PUT 経路（`_validate_for_review`）と approve 経路
  （`_component_approval_problems`）は同じ補助関数で読む**。復元由来の式（採用 run の `equation_semantics`
  artifact の `must_not_treat_as_source_extracted`）だけを指す `equation_ids` は出典に数えない（R-3）。学ぶ単位は 3 種別に `section_ids` を伝播し候補順は章順。
- **計器**（E-5 / E-6 / E-11）: `reference_health` は破断の検査種別 9 + 欠落（空層・打ち切り・skip・完全性理由・
  主グラフに吊られていない式の詳細ノード `detail_node_parent` — 破断ではなく欠落なので status を変えない、R-5）の
  事実文（`core/coverage_facts.py`）。「ok」の文言は「検査した参照はすべて解決しています」で、旧文言のスナップ
  ショットは未確認扱い（教材行チップも同じ）。永続化の要約は `stage_outputs.knowledge_objects` に必ず書く。
  G層 `material.explanations_skipped`（recommended）/ `material.ingest_incomplete`（optional）— 道案内先は
  capability `materials.rerun_pipeline`（guidance_only・行の「パイプラインを実行 ▼」。再実行は代行しない）。
  グラフレビューは説明の出所 `explanation_element` と主張・式の行単位の説明を描き、辺は自分の `graph_layer` で
  層トグルに従う（第 2 波・§7.2）。
- **LLM 回数の計器**（R-6）: 上限を撤廃したステージは呼び出し回数が母集合に比例する。共通 JSON クライアント
  `ProviderJSONLLMClient.calls` を計器に、claim_qualification は `summary_stats.llm_calls` / stage payload `llm_calls`
  に run ごとの回数を残す（実測の正本は U層）。学習者向けの復元式の印は `label_vocab.RECONSTRUCTED_EQUATION_MARK` を
  `core/lecture.annotate_reconstructed_formulas` が `reconstructed_mark` / `reconstructed_note` として載せる
  （JS に直書きしない）。
- **改善しきれないもの**（§5.2）: 表のセル構造化 / PDF 数式の vision OCR / main グラフの集約粒度 /
  日次予算の run 按分（O-A）/ 既定 cartridge の運用 / 旧 run の再生（再解析はオーナー操作）/ TeX 図の画像化。
- **式どうしのつながり（2026-12-05 追補・§8）**: 式の入力・出力は `symbol_registry` の段の決定論の
  `EquationLinkNormalizer`（`src/episteme_graph/agents/symbol_registry/link_normalizer.py`）が作り直す。出所は
  `derivation_step`（上流の宣言）/ `shared_symbol`（記号の定義 → 使用）/ `textual_reference`（番号の参照）。`shared_symbol` は
  字面の一致では結ばず、①文書の順で前か同じブロックの定義だけ（`block_id` の番号列で順が取れない式は結ばない）②直前の定義 1 つ
  ③値の設定（`a = 5`）は定義に使わない ④4 本以上に付く共有の基礎は、ほかに入力がある式では入力にしない ⑤宣言どうしの 2 本循環は
  記号の向き（決まらなければ文書の順）で 1 本落とす ⑥正規化済みの式は `derivation_step` の入力だけを宣言として読み直す（冪等。
  `output_equation_ids` は写しなので読まない）。外した入力は `EquationSemantics.withheld_input_links`（理由
  `shared_foundation` / `declared_cycle`）に残す。**字面の一致で式を全部結ぶ規則に戻さない・正規化済みの `shared_symbol` を宣言として
  読まない**。規則の正本は `docs/pipeline/agents.md`「式どうしのつながりの正規化」、残る限界（付録で導く論文の向き・循環を切る側・
  GROBID 経路の順）は IK-1352。

### 横断基盤（共有ユーティリティ、2026-07 整理で新設）

同型実装のコピペ増殖を止めるための正本モジュール群。**新機能で同種の処理を書くときは
必ずこれらを使う**（正本の所在は `docs/architecture/consolidation_survey_2026-07.md` の
実施記録も参照）。

- **`backend/core/llm_worker/`** — LLM を呼ぶ系統の共通骨格。`client.py`
  （`BaseJSONLLMClient(model_setting_key)`・`core.llm` 経由で U層計測を維持）/ `repair.py`
  （`run_with_repair(...)`: 1+2回試行、修復失敗時の後処理は `on_repair_failed` 注入で各系統に残す。
  `call=` で `complete_json` 以外の呼び出し形も受ける）/ `cost_gate.py`（`CostGate`(session+daily) /
  `InMemoryCounterGate`）/ `history.py`。**2026-09-10 の全件棚卸し**（正本
  `docs/architecture/agent_inventory_and_refactoring_2026-09-10.md`）で次を追加:
  ①`system.py::WorkerSystem / CostSpec` — 非同期 worker 7系統（tension / structure_anchor /
  reconstruction / doubt.scope_candidates / doubt.assumption_mining / doubt.falsification_conditions /
  deliberation.standardization）は各 `core/<系統>/system.py` に `SYSTEM = WorkerSystem(...)` を1つ宣言し、
  client 生成・gate・`run_with_repair` 結線・daemon thread 起動（`SYSTEM.spawn(thread_factory=threading.Thread)`）
  をそこから引く。**8系統目は `system.py` を1つ書いて接続する**（llm_client / repair / agent は
  テスト seam と source-text ガードレールのための薄いシム。`test_llm_worker_guardrails.py` が
  7系統の委譲と `CostGate()` の再インスタンス化禁止を固定）。②`chat_turn.py::structured_turn /
  build_turn_messages / spoken_variant / TurnResult` — 同期の会話ターン骨格（grounding を指定ターンに
  注入 → `usage_context` 内で 1 structured コール（model は callable 可・context 内で解決）→ 失敗は
  degraded 固定文 → hygiene。W層 `dialogue.py` / `graph_dialogue.py` / 教材図 `generator.py` が利用。
  `stance_label` は `TurnResult` に載る）。③`single_shot.py::extract_json / json_call / structured_call` —
  単発呼び出しの JSON 抽出（フェンス・最外 `{...}`・opt-in の LaTeX バックスラッシュ修復・切り詰め復元）と
  structured → text 降格。**LLM 関数は呼び出し側モジュールの属性を注入する**（`patch("<module>.generate_text")`
  の seam を壊さない）。フェンス除去の自前実装は `test_llm_single_shot_guardrails.py` が禁止。
  ④`embedding.py::embed_with_context` — U層帰属つき embedding の唯一のラッパ。
  ⑤`api/quota.py::consume_daily_quota` — 同期 API の「settings → CostGate → 429 事実文」（FastAPI 層）。
  **`src/episteme_graph/agents/llm_step.py`（パイプライン agent の repair ループ。例外で break・
  `generate(messages)` プロトコル）とは意図的に別実装**で統合しない（discuss_opening / landscape_placement
  は `run_with_repair` 側、他の LLM agent 10本は `llm_step` 側）。環境変数名・冪等性フラグ・
  トリガー条件・DB 書き込み・grounding の中身・429 の文言はドメイン側の責務。
- **チャット型 AI の共通規約（2026-07-20 整理、正本は
  `docs/features/assistant_common_infra_design.md`。学習者向け UX の3段＝入口統合 → 構造 grounding（SA層 Phase 4）→
  ストリーミング は `docs/architecture/assistant_ux_roadmap_2026-09-12.md` が順序と依存の正本。
  3段とも 2026-09-12 実装済み（ストリーミングは 3-a のみ・既定 off。残る 3-b〜3-d は未着手））** — ①会話履歴を LLM に渡すときは
  `core/llm_worker/history.py::window_history(history, max_messages, max_chars, head_keep,
  current_message)` を必ず通す（学習チャット 20/2000、コースビルダー 20/4000/head_keep=2
  ＝フロントが履歴先頭に注入する course_draft 疑似ターン2件の保護、W層 16/4000/head_keep=1
  ＝grounding 注入先の先頭 user メッセージの保護、Copilot 8/500。**保存用の履歴は
  ウィンドウ化しない**）。②同期チャット・単発 AI にも CostGate(day-only) を置く
  （`LEARNING_CHAT_MAX_CALLS_PER_DAY` 既定300 / `COURSE_BUILDER_MAX_CALLS_PER_DAY` 100 /
  `LECTURE_REWRITE_MAX_CALLS_PER_DAY` 100 / Copilot は既存 `ASSISTANT_MAX_CALLS_PER_DAY` を
  CostGate 実装に移行済み。超過は 429 + 事実文で数値を返さない。CostGate は in-memory・
  プロセスローカルである制約を許容ずみ。atlas assist の DB 集計ゲートは意図的に別実装の
  まま）。③モデル解決は `resolve_model(key, *, fallback="fast"|"analysis")`
  （学習チャット `LEARNING_CHAT_LLM_MODEL` / コースビルダー `COURSE_BUILDER_LLM_MODEL` は
  空 → analysis で従来挙動）。④チャット型メイン応答の LLM 失敗は 500 にせず degraded
  固定文 + 200 + 履歴保存（誤解検出など回答本文依存の後処理はスキップ）。単発の明示操作
  （rewrite）はエラー返却のまま。⑤原稿スタジオの chunk 書き換えは
  `lecture_studio/_shared.py::_ensure_chunk_editable`（document 単位の edit 権限）を通す。
- **`backend/core/privacy.py`** — k-匿名ゲートの正本（`K_ANONYMITY = 3` /
  `meets_k_anonymity` / `bucket_count_range`(3-5 / 6-10 / 11+) 等）。reconstruction/health.py・
  doubt/schema.py・services.py の集計はここに委譲済み（表示文言は各所に残る）。
  **k=3 をリテラルで再定義しない**。
- **監査 entity_type カタログ** — `backend/core/schema.py` の `AUDIT_ENTITY_*` 定数 +
  `AUDIT_ENTITY_TYPES`（**正本はコード**。層が増えるたびに本数も増えるので、必要なときは
  `core/schema.py` の `AUDIT_ENTITY_TYPES` を数える。件数をドキュメントに書き写さない）。
  `theory_review_events` への記帳は、**API 層（route / services）からは
  `services.record_review_event` に委譲する**のが原則。直接 `INSERT` を書いてよいのは
  次の2種だけ: ①`core/` 配下のモジュールが FastAPI 非 import の制約下で自前セッションに
  記帳する場合（`core/versioning/audit.py` / `core/help_kb/audit.py` /
  `core/atlas_gaps/store.py` / `core/account_lifecycle.py` / `core/reconstruction/worker.py`）
  ②呼び出し元トランザクションに同乗する `core/document_pipeline/persistence.py`。
  いずれの経路でも entity_type は必ずカタログ定数（`core/schema.py` の `AUDIT_ENTITY_*`）を使う。
- **`backend/core/notification_recipients.py`** — 通知宛先解決（所有者 / group member）の共通
  JOIN プリミティブ。宛先集合の方針（status 系 = owner+editor のみ / V層 = viewer+editor・owner 除外）
  は各層に残し、SQL だけを共有する。
- **`services.resolve_document_access(user_id, ref) -> DocumentAccess`** — document の
  view / edit / owner / canonical id を1回で解決する権限判定の入口（`documents.id` と
  `source_path` の両対応）。チャンク単位のループ内で `user_can_view_document` を繰り返し
  呼ばないこと（N+1）。
- **`backend/tests/guardrail_helpers.py`** — ガードレールテスト用共通アサーション
  （`assert_module_tree_does_not_import` / `assert_source_forbids` / `extract_function_source` 等）。
  新しい層のガードレールテストはこれを使って書く。
- **`src/episteme_graph/agents/coverage_report.py` / `alias_matching.py`**（2026-09-12 新設） —
  取りこぼし報告の共通形式と語境界付き alias 照合の正本（上記「知識構造の見直し Phase 0」）。
  stdlib のみ依存で src / backend 双方から import する。
- **`src/episteme_graph/agents/cartridge_loader.py` / `cartridge_context.py`** —
  agent 側 cartridge 読み込みの正本（上記「カートリッジシステム」参照）。
- **`backend/core/course_data.py`**（Tier 3-18） — `learning_courses.data` の正本スキーマ + アクセサ
  （`course_topics`（フラット）/ `iter_all_topics`（chapters ネスト防御込み）/ `course_sources` /
  `course_source_material_ids` / `course_cartridge_id` / `course_title` / `lecture_studio_settings` /
  `find_course_topic` / `course_atlas_binding_facts` / `validate_course_data`）。
  **course_data への素の dict アクセスを新規に書かない**。モデルは全て `extra="allow"` で
  未知キーを落とさない。atlas binding の判定方針（projector=AND / next_steps=cartridge_id 単独で
  不要）は各層に残る意図的差異 — 走査だけがここに一本化されている。
- **`backend/core/revision_store.py`**（Tier 3-20） — draft/freeze/楽観ロックの共通プリミティブ。
  revision 照合更新と冪等シード取込の**制御フロー**だけを共有し、draft 粒度・freeze 方式・
  status 語彙・セッション規約はドメイン側（atlas_store / library/store）に残す。
  第3の draft/freeze 利用者はコピペせずこれに接続すること。
- **`backend/core/candidate_flow.py`**（2026-08-14 新設、正本設計書
  `docs/features/candidate_flow_design.md`） — 候補→確定ワークフローの共通制御フロー
  （`CandidateVocabulary`（status 語彙の宣言）/ `CandidateFlow`（confirm / dismiss / supersede の
  制御フローと監査記帳の呼び出し順）/ `select_supersedable`（再解析時に倒せる候補の選別。
  確定済み・却下済みを AI が復活させないための選別規則））。**語彙・SQL・トリガはドメイン側に残す**
  （テーブル名・粒度・却下理由の必須性・冪等マーカー・k-匿名集約は各層の責務）。
  **新しい候補→確定系統はコピペせずこれに接続する**。既存8系統（tension / structure_anchor /
  D層 scope_candidates / assumption_nodes / W層 element_annotations / C層 explanations /
  ランドスケープ placements / カテゴリギャップ decisions）の巻き取りは非スコープ。
- **`backend/core/label_vocab.py`**（2026-08-14 新設、正本設計書
  `docs/features/label_vocab_design.md`） — 段階ラベル・共有語彙表の正本
  （`GradedScale`（閾値→段階ラベル。None/非数値は必ず最も慎重な末尾ラベルへ）/
  confidence 2種・weight・支持構造セクション・検証状態2表（宛先別の意図差は統合せず並置）/
  状態投影の日本語訳）。**数値→段階ラベルの変換表・enum→日本語の語彙表を新規に直書きしない**
  （ガードレール `test_label_vocab_guardrails.py` が重複表・黙った分裂を ast 走査で検出。
  フロントの表は削除ではなく `test_doubt_vocab_mirror.py` / `test_element_vocab_mirror.py`
  型の逐語ミラーで固定する。k-匿名レンジは従来どおり `privacy.py` が正本）。
- **`backend/core/learner_context_common.py`**（2026-08-14 新設） — 学習者向け要素文脈
  API（component / claim / equation）の共通正本（ID解決スコープ強制・candidate 除外・
  レーン上限・ITEM 射影・内部 ID / 生 TeX 遮断・`navigable` fail-closed・
  `strip_confidence`）。`component_context.py` / `element_context.py` は再エクスポートで
  これに委譲する。**学習者向け文脈の射影・遮断を再実装しない**（agent ID トークン遮断は
  2026-09-30 の第 15 波で claim / equation レーンにも拡張済み（IK-0517）。DTO は component=旧6キー /
  element=ITEM v2 の意図的世代差を維持）。
- **`backend/core/course_units.py` / `core/course_prerequisites.py` / `core/knowledge_objects/learning_units.py`**（2026-09-13 新設、
  正本設計書 `docs/features/learning_units_design.md`） — 学ぶ単位の候補提示・handle 解決・freeze 向けの読み / 前提の ID 解決と
  半順序検査 / unit の決定論導出の正本。コース側で成果を束ねるときは `topic.units` を優先し、**タイトル文字列一致を新規に書かない**。
- **`backend/core/library/{registry,atlas_links,identity_candidates}.py` / `core/symbol_lookup.py` / `core/cartridge_shape.py`**
  （2026-09-13 新設、正本設計書 `docs/features/concept_registry_design.md`） — 概念レジストリ（SKOS ラベル / 関係 / 骨格リンクの状態遷移・
  決定論の候補導出・記号の直前定義・cartridge 形の宣言）の正本。**概念の同一性・別名・関係を新たに書くときは `library_entries` を軸に
  `mapping_justification` 付きの candidate として置き、独自の概念表・部分文字列一致・embedding 呼び出しを新設しない**。
- **`backend/core/knowledge_objects/`**（2026-09-13 新設、正本設計書 `docs/features/knowledge_objects_design.md`） —
  知識オブジェクトの同一性（`stable_key`）・live 行の同期（`sync_live_rows`）・参照の再係留
  （`record_and_reanchor`）の正本。**構造化成果を DB に書く経路を新設するときは DELETE → 再 INSERT を書かず
  `sync_live_rows` に接続し、読み手は `_live` ビューを読む**。
  **V-6（2026-09-13）**: 学習者向けの記号除外は `core/learner_context_common.py` の
  `is_symbol_like_concept` / `visible_concept_names`（`component_context` / `element_context` が委譲）。判定表を新設せず P0-3 の
  `component_assembly.schema.is_symbol_like_concept_name` と `text_excerpt.looks_like_tex_math` の OR で、
  **記号様の概念名を学習者に出さない**（行は消さない = P4）。学習者向けに `concepts` を出す新しい射影はこれを通す。
  A層正本は SA層解決器の推移的純粋性検査（`backend` だけを sys.path に置く別プロセス）を壊さないよう関数内 import。
- **`backend/core/trace_registry.py`**（2026-08-15 新設、正本設計書
  `docs/features/trace_registry_sovereignty_ledger_design.md`） — `interest_traces` の
  **kind 登録簿の正本**（全 kind の露出3宣言 = 問いの軌跡 / 教員向け k-匿名集約 / わたしの地図、
  + 主要消費者の方式宣言 `CONSUMERS`）。**新しい kind・消費者は登録簿に宣言する** —
  `test_trace_registry_guardrails.py` が消費面ソースとの一致を固定し、`services._INTEREST_KINDS`
  は登録簿からの導出。最初の読み手は主権台帳v1「わたしの記録」（`core/trace_ledger.py` +
  `routes/my_records.py`、GET のみ・本人のみ・status ラベルは `label_vocab.TRACE_STATUS_LABELS`。
  学習者本人の持ち出しは意図的に監査記帳しない — 本人行動の記録は観察面の拡大になるため）。
- **`backend/core/document_pipeline/orchestrator.py` のステージ追加**（Tier 3-19） —
  新ステージは `_stage_<name>(ctx)` 関数 + `_PIPELINE_STEPS` リストへの登録で追加する
  （インライン展開に戻さない）。ステージ間の受け渡しは `PipelineContext` のフィールド。
- **ドキュメント運用規約の正本は `docs/development_checklist.md` §5**（機能解説の同時更新 /
  設計書の状態ヘッダ / レビュー文書への解消注記 / 想定 migration 番号を書かない /
  リポジトリ外正本の禁止 / カウント記法）。**機械検証は
  `backend/tests/test_docs_registry_guardrails.py`**（migration・ルーター・パイプラインステージ・
  設計書索引の網羅とリンク実在）。


## 開発ルール

### 1. 環境変数
- シークレット値はハードコードしない。全て環境変数経由（`.env.example` 参照）
- 主要変数: `OPENAI_API_KEY`, `JWT_SECRET`, `ADMIN_PASSWORD`, `MINIO_ACCESS_KEY`

### 2. Pydanticスキーマ
- データモデルの定義は `backend/core/schema.py` に集約
- API固有のリクエスト/レスポンスモデルは `backend/api/main.py` 内に定義
- `core/` モジュールには FastAPI のインポートを入れない（テスタビリティ確保）

### 3. ナレッジグラフ DSL
- 概念間の関係は `CorePredicate` 列挙型で定義:
  `CAUSES, INHIBITS, CORRELATES, DEFINES, MEASURES, TRANSFORMS, REQUIRES, CONTAINS, EQUIVALENT, PRODUCES`
  （`PRODUCES` は 2026-09-13 に dsl_linking の `CORE_PREDICATES` と揃えて追加。包含はテストで固定）
- 各エッジは `CausalEdge` スキーマに準拠
- 抽象構造は SMILES DSL で表現: `(varID:OntologyType:value) ==[CorePredicate:verb:polarity]=> (...)`
  ※化学の SMILES ではなく独自形式

### 4. LLM 呼び出しの注意点
- `system` ロールと `temperature`/`max_tokens` を避ける（o1/o3-mini 互換のため）
- シングルトンパターン: `llm.py`, `storage.py` は `@lru_cache` または同等の初期化済みインスタンスを使用
- PostgreSQL セッションは `core/postgres.py` の `get_session()` を使い、必ず `try/finally` で `session.close()` する
- **信頼境界**: PDF / URL 取得 / arXiv 由来のテキスト（chunks 本文・blocks・caption・
  `inner_labels`・要旨、およびそこから A層が導出した claim 本文・逐語引用）は
  **第三者が書いた untrusted 入力**。プロンプトへ載せる経路は①ラベル付き区画または
  `json.dumps` で隔離し、②指示側に `core.text_hygiene.UNTRUSTED_SOURCE_NOTICE`
  （固定文の正本。経路ごとに言い換えない）を添える。SQL / シェル / ファイルパスへ
  資料由来文字列を補間しない。表示・読み上げ前に `strip_control_sequences` を通す。
  規約と経路の調査表は `docs/architecture/trust_boundary_pdf_input.md`（TB1〜TB4）、
  機械検証は `backend/tests/test_pdf_trust_boundary_guardrails.py`

### 5. フロントエンド
- `admin.js` は Vanilla JS (ES5互換) で記述すること（既存コードに合わせる）
- 原稿スタジオ（`ls` 接頭辞の関数群）は `admin-lecture-studio.js` に分離済み（Tier 3-17b。
  ES5・`window.LectureStudio`、公開 API は `init` / `openExportModal` / `getScreenContext`。
  admin-assistant.js と同型の DI 注入、読み込み順は doubt-atlas.js より後・admin.js より前）。
  原稿スタジオの UI 変更はこちらに書く
- `app.js` は ES6+ (const/let, async/await) を使用している
- フレームワーク不使用（Vanilla JS のみ）
- **学習画面（index.html）は1画面に収めるレイアウト**: ページ（document）と主カラム `.mn` は
  `overflow: clip`（`hidden` にしない — hidden は `scrollIntoView()` / `input.focus()` で
  プログラム的にスクロールしてしまい、トップバーごと画面全体がずれる）。縦が足りないときに
  縮むのは上段（`.material-region` = `flex: 0 1 auto` + `min-height: 0`）と会話（`.ca`、floor
  120px）で、下段（`.mode-bar` / `.discuss-bar` / `.ia` / `.lecture-player`）は `flex: 0 0 auto`
  で潰さない。教材区画の高さを px 指定する JS（分割ハンドル・自動圧縮）は inline で
  `flex: 0 1 auto` を入れる（`0 0 auto` にすると下段が押し出される）。ガードレールは
  `backend/tests/test_learning_layout_static.py`。ページスクロールが正な admin 画面には
  `<html class="learn-page">` を付けない

### 6. テスト
- `pytest` を使用
- FastAPI / core 用テストは `backend/tests/` に配置
- agents 用テストは `src/tests/agents/<agent_name>/` に配置

### 7. PDF解析Agentの実装ルール
- 実装場所は `src/episteme_graph/agents/<agent_name>/` とする（`backend/` には置かない）
- 各Agentは `agent.py` の `run()` メソッドを公開インターフェースとする
- LLM呼び出しは `llm_client.py` に分離し、`agent.py` から直接LLM SDKを呼ばない
- `CartridgeLoader` / `CartridgeContext` の正本は `agents/cartridge_loader.py` / `agents/cartridge_context.py`。
  各agentディレクトリの `cartridge_loader.py` は正本の薄い再エクスポート（または固有差分のサブクラス）とし、
  実装をコピペしない（import パスの共通インターフェースは維持）
- agentの出力は `schema.py` の dataclass に型付けし、必ずJSONシリアライズ可能にする
- cartridgeがない場合でもagentが単独動作できるよう、すべてのcartridge参照は `Optional` とする
- domain-specific なロジックをagent内にハードコードしない（cartridgeから読む）

### 8. 課題の記録（課題ナレッジ, `docs/issue_knowledge/`, 2026-09-18）
- **設計・実装に着手する前に `docs/issue_knowledge/recall.md`（想起シート・機械生成・短い 1 枚）を読む**（2026-10-02）。
  変更の語から当てる族・繰り返し出ている型の見分け方と確かめ方・解決原理が載っている。新しい `*_design.md`
  （`docs/features` / `docs/architecture`）には見出しに `pre-mortem` を含む節を置き、当たる型の slug か「該当なし」を
  書く（無いと `test_issue_knowledge_guardrails.py` が落ちる。レガシーは allowlist・減らす方向のみ）。実装後のエントリは
  `resolution.principles` を `use: consulted` で残す。予告した型と実際に出た型は索引 §14.5 が突き合わせる。
  索引・辞書・原理は 2026-10-02 の効果検証で「書かれたが設計前に読まれていない」ことが分かったため、読み込み経路に
  この 1 枚を置く（正本は `docs/architecture/issue_knowledge_effectiveness_review_2026-10-02.md`）
- 調査記録・レビュー文書・是正リストに課題を載せたとき／解消したときは、`docs/issue_knowledge/entries/`
  に 1 課題 = 1 エントリで記帳する（正本は `docs/issue_knowledge/README.md`・分類体系は `taxonomy.md`）
- 分類は **4 軸の座標**（処理 `processing` / 構造 `structure` / 接続 `connection` / 統制 `governance`。各軸 1〜2 値か
  単独の `none` / `unknown`。排他の主分類は無く、群「局所 / 構造・接続・統制」は座標から導出）。**原因の性質で決め、
  症状の場所・修正行数・修正手段で決めない**。原因未確定は `cause_status: hypothesis`（unknown の軸を伴う）を明示する。
  軸ごとに確信度（high/medium/low）を付け、低い軸から「新しい値か軸が要るか」の提案を出す。同じ軸・同じ相手の提案が
  high 3 件以上で設定候補 → 人が暫定の値として足し、相手の軸だけ再評価（taxonomy §2.1〜2.4）
- 発見観点（何と何を突き合わせて見えたか）・解決観点（どの見立てで解いたか）はそれぞれ**最大 2・先頭が主**。
  「どの機能を実現するときに出るか」・機能名を剥がした一般形（`general_form`）と型（`pattern` →
  `dictionary.md` の `####` 見出し。辞書は族 `###` → 型 `####` の 2 段）を必ず書く。層は `layers.md` の語彙のみ
- **AI が起こした分類は `classification.review: candidate`**。人が読んで `confirmed` + `reviewed_by/at` を書くまで
  型の成立（確定 2 件以上）に数えない。解決済みの `landed_in` には実在するコードのパスかコミットを最低 1 つ
- 解決済みには `resolution.verification`（確かめた方法 `methods` / 確かめていない範囲 `unverified`。語彙は
  taxonomy §8）を残す。省略は「記録なし」、確かめていないなら `not_verified` 単独。数値（件数・率・時間）は書かない。
  辞書の各型の「確かめ方」行が処方、索引 §14.4「型ごとの確かめ方」が実績で、次に同じ型を直すときの検証計画の下書き
  （読んで選ぶのはエージェント・点数による自動選択はしない。人は問題が明らかになったときだけ介入する）
- **解決原理**（`docs/issue_knowledge/principles.md`・taxonomy §9・索引 §15、2026-09-27）: 型を横断する条件付きの
  解決知識（守る条件 = 不変条項 ID / 破られる条件 / 当たる型 / 併用する部品 = 補完 / 派生形 = 選択 / 非適用 / 反例 /
  正本）。設計時の pre-mortem で型を当てたら、結びついた原理の部品・派生形・非適用を読んで設計書に書き、エントリには
  `resolution.principles`（`principle` / `use` = 設計前に読んだ `consulted` か後付けの `extracted` / `note` = 固有の差分）
  を残す。読んで当てるのはエージェントで人の確定を待たない（人は問題が明らかになったときだけ介入）。成立は
  `consulted` が別々の型から 2 件以上・適用後の同型の見逃しなし、を索引が導く。参照の無い原理は置かない・「原理」行に
  機能名を書かない・自動推薦を作らない・`consulted` が現れない原理は統合か廃止（撤退条件）
- `index.md` は `backend/scripts/issue_knowledge_index.py` の機械生成（手編集しない）。ガードレールは
  `backend/tests/test_issue_knowledge_guardrails.py`（語彙の taxonomy ⇄ モジュール一致・索引同期・
  辞書の型実在・sources のリンク実在）

### 9. 改善サイクルの運用（`docs/architecture/improvement_cycle.md`, 2026-09-19）
- 調査 → 選別 → 設計 → 実装 → 検証 → 是正 → 記録 → 体系の育成 の段・入力・出力・手順の正本・計器の正本は
  `docs/architecture/improvement_cycle.md`（製品機能ではなくエージェント向けの運用規約。Python 実装は無い）。
  段を飛ばすときは「未実施」と書く（無言のスキップだけを禁じる）
- **選別**: オーナーに問うのは①不変条項の解釈変更 ②人の権利・制度・法 ③後戻りしにくい構造 の 3 種だけ。
  推奨を付け、同じ原因の項目は 1 つの判断に束ねる。 着手の地図の見出しに**この波が前提とする利用状況**を 1 行
  宣言し、各項目に候補比較 6 観点（目的への寄与 / 利用状況での必要性 / 放置時に起きること / 負担 / 前提関係 /
  まだ分かっていないこと）を事実文で書く。点数・順位にしない（同文書 §2.2）。**実装**: 第 1 波 = UI なしを並列 / 第 2 波 = UI・アンカー・
  マニュアルを 1 体に集約。サブエージェントには `git stash`・実 DB の破壊的操作・外部 API の live 呼び出しの
  禁止を明記。**検証**: 実行経路が複数あるなら CI は全経路を流す
- **サイクル自身の課題も課題ナレッジに記帳する**（層は `layers.md` の `cycle_*`。段の名前を分類根拠にしない）。
  閉じるときの振り返りの起票条件は同文書 §3、自律と人の線引きは §4（確定・体系変更・サイクル改編は人）。
  索引 §14「サイクルの計器」は次のサイクルで弱い段を選ぶ材料で、目標値・KPI にしない。再帰は 1 段で止める

## 優先タスク（Priority A）— 実装完了 (2026-03-26)

以下の3課題は `feature/a1-a2-a3-priority-fixes` ブランチで実装済み。

### A1: コース構築チャット履歴の永続化

**問題:** 管理画面のコースビルダーでAIとチャットした履歴がメモリにしか保持されておらず、
ページリロードで消失する。以前のコース設計をもとにした修正ができない。

**実装方針:**
1. PostgreSQL に `course_builder_sessions` テーブルを追加（マイグレーションSQL）
2. `main.py` に以下のAPIを追加:
   - `POST /api/admin/course-builder/sessions` — 新規セッション作成
   - `GET /api/admin/course-builder/sessions` — セッション一覧
   - `GET /api/admin/course-builder/sessions/{session_id}` — 履歴取得
   - `PUT /api/admin/course-builder/sessions/{session_id}` — 履歴更新
3. `POST /api/admin/course-builder/chat` に `session_id` パラメータを追加し、
   チャット後に自動で履歴を永続化する
4. `admin.js` を修正:
   - 起動時にセッション一覧をロードし、UIに選択肢を表示
   - 新規セッション作成ボタンを追加
   - 既存セッションを選択するとチャット履歴と course_draft を復元

### A2: 教員が作成したコースを学生が利用できるようにする

**問題:** `learning_courses` テーブルが `user_id` にバインドされているため、
教員がコースビルダーで作成したコースは教員自身にしか見えない。学生のコース一覧は空。

**実装方針:**
1. `learning_courses` に以下のカラムを追加:
   - `is_template BOOLEAN DEFAULT FALSE` — テンプレートフラグ
   - `is_published BOOLEAN DEFAULT FALSE` — 公開フラグ
   - `cloned_from TEXT` — クローン元コースID
   - `description TEXT DEFAULT ''` — コース説明文
2. コースビルダーの「承認してコースを登録」時に `is_template = TRUE` をセット
3. 教員用API追加:
   - `PUT /api/admin/courses/{course_id}/publish` — コースを公開
4. 学生用API修正:
   - `GET /api/learning/courses` を修正: 自分のコース + 公開テンプレート一覧を返す
   - `POST /api/learning/courses/{course_id}/enroll` — テンプレートをクローンして自分用インスタンスを作成
5. `app.js` を修正:
   - コース選択UIに公開テンプレートを「受講可能なコース」として表示
   - 「受講開始」ボタンでクローンAPIを呼び出す
6. `admin.js` を修正:
   - コースビルダーの承認後に「公開する」ボタンを表示

**※現行仕様（Issue #133 / migration 011 で更新、クローン方式は廃止済み）**:
上記の `cloned_from` によるコース丸ごとクローン方式は、①マスター更新がクローンに反映されない
（陳腐化）②マスター削除後もクローンが残る（ゴーストデータ）③同一マスターから複数クローンが
増殖する、という技術的負債が判明したため `backend/db/011_course_states_separation.sql` で
廃止された（既存クローンをハードリセットのうえ `learning_courses.cloned_from` カラム自体を
DROP）。現行は「1つの不変なマスターコース（`learning_courses`）+ ユーザーごとの学習状態
（`learning_states`）」の分離方式で、`POST /api/learning/courses/{course_id}/enroll`
（`routes/learning.py::enroll_course`）はコースを複製せず、`services.enroll_user_in_course()`
が `learning_states`（`user_id`, `course_id`, `progress_data`, `personal_graph`,
`UNIQUE(user_id, course_id)` で二重受講を DB レベルで防止）に1行 INSERT するだけになっている。
`app.js` の「受講開始」ボタンが呼ぶ API パス自体は変わっていないが、内部動作はクローン生成
ではなく学習状態の作成である。

### A3: 前提知識チェックをコースデータで動作させる

**問題:** `_check_prerequisites` が Neo4j の REQUIRES エッジに依存しているが、
コースビルダーで作られたトピック名と Neo4j の概念名が一致しないため、ほぼ機能していない。

**実装方針:**
1. `_check_prerequisites` を書き換え:
   - Neo4j クエリを削除（フォールバックとしてのみ残す）
   - コースデータ内の `topic.prerequisites` を主たるソースにする
   - 学習者の習得状態は、チャット履歴の有無（`learning_chat_history` の存在）で判定
2. 判定ロジック:
   - 現在のトピックの `prerequisites` を取得
   - 各前提知識について、関連するトピックのチャット履歴が存在するか確認
   - 未習得の前提知識があれば逆質問を返す
   - 学生が「理解している」と答えた場合はスキップ（既存ロジックを維持）
3. コースビルダーで生成される `topics[].prerequisites` に適切な値がセットされるよう、
   `_COURSE_BUILDER_SYSTEM_PROMPT` を修正

（※Neo4j は2026-07 のアーキテクチャ整理（Tier 1）で完全撤去済み。現行の `check_prerequisites` は
Neo4j 非依存で、コースデータの `topic.prerequisites` のみを参照する。）

（※**2026-09-10 是正 F4**（六つのレンズ 提案6・migration 不要）: 上記2の「チャット履歴の有無で
習得を判定」は撤去した。接触の痕跡（質問した・開いた）は理解の根拠にならず、履歴による自動
スキップは沈黙適応（UC5 / §3.6）だったため。逆質問は 1 コース×トピック×学習者で一度だけ
（`progress_data.prerequisite_gates_presented`）・ゲートのターンでも元の質問に答える（2026-09-30・IK-0509）。現行の判定は**本人が明示的に「理解している」と
答えた記録**（`learning_states.progress_data.acknowledged_prerequisites`。書き込みは
`services.record_prerequisite_acknowledgement`・否定形を含む発話は記帳しない）だけを見る。
前提の**説明**は3段解決 — ①同コース topic → ②本人が閲覧できる document のチャンク
（`search_chunks_with_metadata(..., allowed_document_ids=list_visible_document_ids(...))` を
1回・逐語一致のみを「扱っている」と数える）→ ③どこにも無ければ LLM 説明 +
`content_grounding="model_generated"` + 閉世界の事実文
「このコーパスの中には、この前提を扱う資料がありません。」（SL1 継承・分野レベルの不在は
言わない）。**`LEARNING_ADVICE` の全分岐で `content_grounding` を None にしない**（原則8）。
教員側は G層 `course.prerequisite_uncovered`（recommended・道案内のみ・capability は
`materials.upload` 再利用・件数なしの事実文）。正本は `docs/backend/rag-chat.md` §①/①-b、
ガードレールは `test_prerequisite_grounding_guardrails.py` / `test_prerequisite_resolution.py` /
`test_prerequisite_routing.py`。）

## 実装時の注意事項

- マイグレーションSQLは `backend/db/` に `002_a1_a2_a3.sql` として配置する
  （※これは Priority A 実装時点の記述。以降のマイグレーション運用ルールは次項参照）

### マイグレーションの正本一本化（アーキテクチャ整理 Tier 3-13）

`backend/db/*.sql`（init.sql + 番号順ファイル群）が**唯一の正本**。かつて `backend/api/main.py`
の `_run_migrations()` に約1,600行のインライン DDL が並行して存在したが撤去済みで、現在は
`backend/core/migrations.py` の薄いランナーが **毎起動、番号順に全ファイルを冪等再実行**する
（pg_advisory_lock で多重起動排他・ファイル単位トランザクション）。

- **新しいスキーマ変更は必ず新番号の SQL ファイルを追加する**（既存ファイルの編集は typo や
  冪等性のような「最終状態の是正」に限り、過去に適用済みの意味を変えない）。
- **すべてのファイルは冪等でなければならない**（`CREATE TABLE IF NOT EXISTS` /
  `ADD COLUMN IF NOT EXISTS` / `DO $$ ... $$` の存在確認ガード等）。再起動のたびに全ファイルが
  再実行されるため、非冪等な DDL は次回起動でエラーになるか、既存データを壊す
  （例: 無ガードの `CREATE INDEX` を伴う次元変更は再起動ごとに embedding を全消失させ得る）。
- **`main.py` に DDL を書き戻さない**（DDL の正本を2箇所に増やさない）。
- **SQL ファイルは psql で読める plain SQL で書く**（`RAISE NOTICE '... %'` / `LIKE '%x%'` / `format('%I')` の
  `%` は 1 個）。psycopg2 のパラメータ補間で `%` が壊れる問題は、ランナー
  `core/migrations.py::escape_percent_for_driver` が **1 箇所で** `%` → `%%` に直して吸収する。ファイル側に
  `%%` を書かない（2026-09-19 まで逆の規約で、CI の psql 経路と両立せず 078 が落ちた。ガードレールは
  `test_migrations_runner.py::TestPercentEscapeLint`）。CI は psql 経路とランナー経路の**両方**で適用する。
- ガードレールは `backend/tests/test_migrations_runner.py`（冪等性 lint・番号連続性・
  main.py への DDL 再侵入禁止）が構造的に守る。
- 統合系マイグレーション（複数の旧テーブルを1枚に集約するもの。例: migration 044/045）は、
  置換された旧ファイルを空撤去にはせず**コメントのみのスタブ化**に留める（`002_a1_a2_a3.sql` の
  `cloned_from` 列と同じ「最終状態への巻き戻し」パターン。毎起動再実行方式では、旧ファイルを
  削除・空にすると「作って即壊す」往復が起きるため）。
