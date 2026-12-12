# グラフの論文層（Paper Layer — フレームに論文を肉付けする層）

> **状態: 実装済み（正本・凍結）**（2026-09-03 起票・同日 Phase 0 実装。migration なし・
> 新テーブルなし・LLM 0回の読み時射影。実装記録は §10。表示の是正（Phase 1・フロントのみ）は
> §11。Phase 2 は別途起票）

**正本**: 本ドキュメント。
**関連**: [グラフ対話レビュー](graph_dialogue_review_design.md)（GR1〜GR8 — 表示先の画面。
本層はその画面に「論文側の顔」と「論文の順で見る」ビューを足す）/
[要素中心コンテキストレンズ](element_context_lens_design.md)（要素 1-hop の読み時導出 —
本層は同じ artifact 群を論文構造の側から読む）/
[二層説明（generic / contextual）](hierarchical_context_explanation_design.md)
（component 単位の contextual 説明を本層が join して表示する）/
[図⇄概念構造の接続](figure_concept_linking_design.md)（claim ⇄ 図表リンクの正本 =
`FigureRecord.linked_claim_ids`）/ [段階ラベル・共有語彙表](label_vocab_design.md)
（`SUPPORT_SECTION_LABELS` を再利用する）。

---

## 1. 目的 — 「このノードは論文の何か」を読めるようにする

理論操作グラフ（TheoryOperationGraph）はコンポーネント間の関係をよく表す一方、
**もとの論文との対応・文脈を含まないため、各ノードが論文の何を表しているかが
ほとんど読めない**。これは偶然ではなく設計の帰結である:

- 主グラフ（`graph_layer="main"`）のラベルは #308 で **theory stage 名そのもの**
  （Theory basis / Equation system …）に固定され、分野・論文固有の語を排している。
  関係を domain-neutral に読める代わりに、「この論文では何か」がラベルから消える。
- 一方でノードは論文への指し先を **すでに持っている**: `linked_equation_ids` /
  `linked_claim_ids` / `linked_evidence_ids` / `linked_derivation_ids`、
  `eliminated_symbols` / `retained_symbols`、`supports_claim_ids`。
- しかしグラフレビュー画面（`admin-graph-review.js`）が描くのは `description` と
  根拠 claim 行だけで、式本体・evidence 逐語引用の所在（章・ページ）・図表・記号・
  導出ステップ・NarrativeAnnotator の `narrative_role` / `transition_text` を出していない。
- 論文全体の文脈も別 artifact に揃っている: paper_skeleton（目的・backbone）、
  thesis_reconstruction（中心命題・支持構造）、document_structure（章構成）、
  figure_table_semantics（claim⇄図表）、contextual_explanation（component の文脈説明）。
  いずれもグラフには射影されていない。

つまり「肉付けの部品は散在しているが、フレームに掛ける層が無い」。本層はその層を、
**フレームを触らず・保存せず・LLM を呼ばず**、読み時導出で足す。

### 1.1 二層モデル

| 層 | 実体 | 変更 |
|---|---|---|
| **フレーム層**（既存） | `theory_component_graphs.graph_json`（main / equation_detail / debug） | 非改変 |
| **論文層**（本層） | 論文自身の骨格（章 → 式・claim・図表の論文順）+ フレーム各ノードの「論文側の顔」+ 双方向リンク + 被覆 | 読み時導出・保存なし |

読む向きは二つあり、**どちらも一つの DTO で返す**:

- **フレーム→論文**（このノードは論文の何か）: ノード単位に式・claim・evidence・図表・
  記号・導出・narrative・thesis 上の役割・component 要約・contextual 説明を束ねる。
- **論文→フレーム**（この章・この図はどのノードか）: 章立て・式番号・図番号の論文順を
  背骨にして、そこにノードを吊る。「論文を再構成したもの」として読めるのはこちら。

ノード属性の追記だけでは後者が読めないため、論文の順序構造を一級の `paper` キーとして持つ。

## 2. 不変条項（PL1〜PL8）

| # | 条項 | 根拠・帰結 |
|---|---|---|
| PL1 | **フレーム非改変** | `graph_json`・#308 のラベル規律・`theory_components` / `theory_claims` の列に触れない。論文層は読み時導出で DB に保存しない（Phase 0）。 |
| PL2 | **決定論・非LLM** | 同期パスで LLM を呼ばない（W6 / GR5 と同じ）。artifact と DB 行の join のみ。 |
| PL3 | **リンクの無いものに対応を推定しない** | 章への結び付けは linked ids の実所在（式の `source_location.section_id`、evidence の `source.section_id`、claim の `section_id`、無ければ `block_id` → `document_structure.blocks[].section_id`）のみ。どれも無いノードは「論文上の位置を特定できません」と事実文で出す。名寄せ・類似度・見出し推定は使わない。 |
| PL4 | **数値非表示** | `confidence` / `weight` / `candidate_score` を DTO に載せない（GR3・W8）。件数バッジも作らない（リストは列挙で見せる）。 |
| PL5 | **承認オブジェクトを増やさない** | 承認は component / claim のまま（GR1）。論文層に review 状態を持たせない。将来 LLM 由来の対応候補を足す場合も candidate 止まりで、確定は教員（Phase 1）。 |
| PL6 | **権限 = document viewable** | `_ensure_document_viewable`（グラフと同一ゲート）。fail-closed。 |
| PL7 | **内部 ID を UI に出さない** | `eq_op_0001` / `theory_op_0003` / `ev_0012` / `claim_span_001` を表示ラベルに使わない。式は印字番号（「式 (12)」）、章は見出し、図表は `figure_label` / caption。番号の無い式は「番号なし」+ 本文先頭で示す。 |
| PL8 | **fail-soft・欠落の明示** | artifact / DB 行の欠落は例外にせず、その部品だけ空にして `facts[]` に「◯◯の解析結果が無いため…」を1行足す。グラフ未構築は `available:false`。 |

## 3. DTO 契約（Phase 0）

`GET /api/admin/documents/{document_id}/paper-layer`（TEACHER・PL6）。
既存 `GET .../component-graph` のレスポンスは **不変**（別エンドポイント・遅延取得）。

```jsonc
{
  "document_id": "…",
  "available": true,                 // グラフのノード 0 or artifact 皆無 → false
  "facts": ["章構成の解析結果が無いため、論文の順では表示できません。"],   // PL8 事実文
  "graph_updated_at": "…" | null,

  "paper": {                         // 論文→フレーム（論文順の背骨）
    "title": "…",                    // document_structure.metadata.title（無ければ ""）
    "goal": "…" | null,              // paper_skeleton.paper_goal.text
    "central_question": "…" | null,  // thesis_reconstruction.central_question ?? paper_skeleton.central_question.text
    "central_thesis": { "text": "…", "claim_ids": [db uuid…], "node_ids": ["…"] } | null,
    "sections": [
      {
        "section_id": "…", "title": "…", "level": 1, "order": 3,
        "page_start": 4, "page_end": 6, "parent_section_id": null,
        "node_ids": ["theory_op_0002", "eq_op_0007"],   // この章に結ばれたノード（main + detail）
        "equations": [ { "equation_id": "eq_12", "display_label": "式 (12)", "node_ids": [...] } ],
        "figures":   [ { "figure_id": "fig_3", "display_label": "Figure 3", "node_ids": [...] } ],
        "tables":    [ { "table_id": "table_1", "display_label": "Table 1", "node_ids": [...] } ],
        "claims":    [ { "claim_id": "<db uuid or ''>", "agent_id": "claim_…", "text": "…(≤200字)", "node_ids": [...] } ]
      }
    ],
    "backbone": [                    // paper_skeleton.logical_blocks（論文の論理ブロック）
      { "block_type": "derivation", "label": "…", "summary": "…", "section_ids": [...], "node_ids": [...] }
    ]
  },

  "nodes": {                         // フレーム→論文（graph の全ノード分。main は member を合算）
    "<node_id>": {
      "node_id": "…", "graph_layer": "main" | "equation_detail" | "debug", "label": "…",
      "narrative_role": "…",                       // graph_json.narrative.node_narratives[id].narrative_role
      "component": { "summary": "…", "teaching_takeaway": "…", "role_in_thesis": "…" } | null,
      "explanation": { "body": "…", "status": "approved" | "candidate" } | null,   // contextual 説明（approved 優先）
      "thesis_roles": [ { "thesis_ref": "central_thesis" | "support:direct_supports:0",
                          "section_label": "直接支持", "text": "…" } ],
      "sections":  [ { "section_id": "…", "title": "…", "page_start": 4 } ],   // 論文順
      "equations": [ { "equation_id": "…", "display_label": "式 (12)", "latex": "…", "plain_text": "…",
                       "role": "input" | "intermediate" | "output" | "definition" | "constraint" | "linked",
                       "section_id": "…", "page": 4, "needs_math_review": false } ],
      "claims":    [ { "agent_id": "…", "claim_id": "<db uuid or ''>", "text": "…", "review_status": "…",
                       "resolution": "db" | "artifact", "section_id": "…", "is_atomic": true } ],
      "evidence":  [ { "evidence_id": "…", "text": "…(≤200字・逐語)", "section_id": "…", "page": 4,
                       "block_id": "…", "role": "source_quote" } ],
      "figures":   [ { "figure_id": "…", "db_id": "<uuid>" | null, "display_label": "Figure 3",
                       "caption": "…", "page": 5, "via_claim_ids": ["…"] } ],
      "tables":    [ { "table_id": "…", "display_label": "Table 1", "caption": "…", "page": 6, "via_claim_ids": [...] } ],
      "symbols":   [ { "symbol": "…", "kind": "parameter", "role": "eliminated" | "retained",
                       "definition_quote": "…", "defining_equation_labels": ["式 (3)"] } ],
      "derivations": [ { "derivation_id": "…", "operation": "…", "chain_type": "…" } ],
                                     // 手順はトップの derivation_chains[derivation_id].steps（IK-1207）
      "unlocated": false             // sections が空のとき true（PL3・PL8 の事実文は facts でなく node 単位で UI が出す）
    }
  },

  "derivation_chains": {            // 導出チェーンの手順（チェーンごとに 1 回。ノードは derivation_id で指す）
    "<derivation_id>": { "derivation_id": "…", "operation": "…", "chain_type": "…",
                         "steps": [ { "step_id": "…", "operation": "…", "input_labels": ["式 (3)"],
                                      "output_labels": ["式 (4)"], "reason": "…" } ] }
  },

  "edges": {                         // 遷移文（NarrativeAnnotator）と根拠式ラベル
    "<edge_id>": { "transition_text": "…", "equation_labels": ["式 (3)", "式 (4)"] }
  },

  "coverage": {                      // フレームに掛かっていない論文要素（失敗ではなく信号）
    "unbound_sections":  [ { "section_id": "…", "title": "…" } ],
    "unbound_equations": [ { "equation_id": "…", "display_label": "式 (7)", "section_id": "…" } ],
    "unbound_figures":   [ { "figure_id": "…", "display_label": "Figure 2" } ],
    "unbound_claims":    [ { "agent_id": "…", "claim_id": "…", "text": "…(≤200字)", "section_id": "…" } ]
  },

  "narrative": { "graph_summary": "…" }
}
```

**載せないもの（PL4/PL7）**: `confidence` / `weight` / `candidate_score` / `reason`（LLM の理由文）/
`qualification_reason`。ID は `*_id` キーとしては返す（クリック遷移に必要）が、UI は
`display_label` / `title` / `text` だけを描く。

### 3.1 結び付け規則（決定論・PL3）

ID の対応関係は 2026-09-03 時点の実装から次のとおり（正本はコード）:

- **ノード ID**: main = `theory_op_NNNN`、detail = `eq_op_NNNN`（graph-native、DB 行なし）。
  debug / fallback ノードは `theory_components.id`（DB UUID）に書き換えられている。
  main の `member_component_ids` / `detail_node_ids` は `eq_op_*`、`linked_component_ids` /
  `representative_component_id` と detail の `parent_component_id` は **component_assembly の
  agent ID**（`theory_components.source_scope->'legacy_ids'` で DB 行に解決できる）。
- **式**: `artifacts["equation_semantics"]["equations"][]`（ネスト形。`to_equations_export` の
  フラット形ではない）。所在 = `source_extraction.source_location.{page, section_id, block_id}`、
  本文 = `reconstruction.latex ?? source_extraction.latex`、印字番号 = `label`（括弧は
  すでに剥がされている）。`display_label = "式 (" + label + ")"`、label 無しは
  `"番号なし: " + plain_text[:40]`。
- **evidence**: `artifacts["evidence_registry"]["records"][]`。所在 = `source.{page, section_id, block_id}`、
  本文 = `evidence_text`（逐語のみ）。
- **claim**: 既存 `reference_index.claims`（DB → artifact の2段解決、`resolution` 付き）を
  そのまま使い、章は `artifacts["claim_object_builder"]["claims"][].section_id`（無ければ
  `source_evidence_ids` → evidence の section_id）で補う。
- **章の解決順**: 直接の `section_id` → `block_id` から `document_structure.blocks[].section_id` →
  無ければ未特定。章の並びは `document_structure.sections[].order`。
- **図表**: `FigureRecord.linked_claim_ids` ∩ ノードの claim（agent ID）で図→ノード。
  `document_figures` 行（`id` / `figure_key` / `figure_label` / `page`）は
  `normalize_figure_join_key`（`core/document_pipeline/figure_images.py`）で `figure_id` と
  照合し `db_id` を付ける（画像 URL の生成はフロント側。行が無ければ `db_id:null`）。
- **記号**: `artifacts["symbol_registry"]["records"][]` を `canonical_symbol` / `notation_variants`
  でノードの `eliminated_symbols` / `retained_symbols` と照合。`definition_quote =
  definition_evidence_texts[0]`。
- **導出**: `artifacts["derivation_chain"]["chains"][]` を `linked_derivation_ids` で引き、
  `steps[]` をそのまま（`reason` は非LLM の理由文なので載せる。confidence は落とす）。
- **thesis 上の役割**: `thesis_reconstruction.central_thesis.claim_ids` と
  `support_structure[section][i].claim_ids` を claim agent ID で索き、`thesis_ref` は
  `"central_thesis"` / `f"support:{section}:{i}"`（`persistence._thesis_ref_nodes` と同じ規約）、
  `section_label` は `label_vocab.SUPPORT_SECTION_LABELS`（新しい訳語表を作らない）。
- **component 要約**: `artifacts["component_assembly"]["components"][]` を agent ID
  （`linked_component_ids` / `representative_component_id` / `parent_component_id` /
  `agent_component_id`）で引く。`teaching_takeaway` は DB に無いため artifact のみ。
- **contextual 説明**: `element_explanations`（`element_type='theory_component'`、
  `element_id` は **agent ID**、`kind='contextual'`）。`approved` があればそれ、無ければ
  `candidate` を `status` 付きで返す（`dismissed` / `superseded` は返さない）。
- **main ノードの顔** = 自身の linked ids ∪ `member_component_ids` の detail ノードの顔（重複除去・
  論文順）。detail ノードが結び付けの粒度で、main は集約表示（多対多を隠さない）。

### 3.2 被覆（coverage）

- `unbound_sections`: どのノードにも結ばれなかった章（全章を正直に列挙。参考文献も除外しない）。
- `unbound_equations`: どのノードの `*_equation_ids` にも現れない式。
- `unbound_figures`: `linked_claim_ids` がノードの claim と交差しない図。
- `unbound_claims`: `is_atomic` かつ `support_status="source_backed"` でどのノードにも結ばれない
  claim object（本文 200 字）。

被覆は「フレームが表現していない部分」の信号であり、失敗表示・警告色にしない。

## 4. 実装配置

| 部品 | 場所 | 規律 |
|---|---|---|
| core | `backend/core/graph_paper_layer/`（`__init__.py` / `schema.py` / `builder.py`） | **FastAPI・LLM・sqlalchemy 非 import**。純関数 `build_paper_layer(graph, artifacts, *, figure_rows, explanation_rows) -> dict`。入力は全て dict / list。 |
| route | `routes/theory_components.py` に `GET /documents/{document_id}/paper-layer` を追加 | 既存の `_components_for_document` → `_normalize_stored_component_graph` → `_build_graph_reference_index` を再利用してグラフを組み、`document_run_artifacts` を **1回** 読み、`document_figures` と `element_explanations` を小さな SELECT で引いて builder に渡す。各取得は try/except で fail-soft（PL8）。 |
| UI | `admin-graph-review.js` + `styles.css` の `graph-review-*` ブロック | ES5・`window.LectureStudio.graphView` 委譲（GR8）・新しい数式描画パイプラインを作らない（`richText` 経由）。 |
| 3点セット | `admin_ui_anchors.py`（KNOWN + ADMIN 両方）+ `docs/manual/teacher/26-admin-graph-review.md` の節 + `data-ui-anchor` | 件数の正は `test_admin_help_ui_anchors.py`。 |

### 4.1 UI（Phase 0）

- **ツールバーに表示切替** `グラフ | 論文の順`（アンカー `graph-review.paper-view`）。
  「論文の順」は左ペインの network を **章アウトライン**に差し替える: 章見出し（level で
  インデント・ページ範囲）→ その章に結ばれたノードのチップ（main = stage ラベル、detail =
  `graphView.detailHeading`）・式チップ（印字番号）・図表チップ（`figure_label`）。
  ノードチップのクリック = `selectNode` + 右ペイン詳細更新（network は非表示のまま）。
  結ばれたノードの無い章は「この章は、図の部品と対応づけられていません。」の事実文。
  末尾に被覆（掛かっていない式・図・claim）を列挙。
- **右ペイン詳細に「論文での対応」区画**（アンカー `graph-review.paper-facing`）を
  既存の description の直後・承認ボタンの前に置く: narrative_role → 論文上の位置（章・
  ページ）→ thesis 上の役割 → 式（KaTeX・役割チップ）→ 根拠の逐語引用（章・ページ付き）→
  図表（ラベル+caption）→ 記号（定義の引用）→ 導出ステップ → contextual 説明（status 付き）。
  `unlocated` のノードは「論文上の位置を特定できませんでした（式・根拠・claim への
  リンクがありません）」。取得失敗・`available:false` は区画ごと事実文1行に縮退し、
  既存のレビュー操作は影響を受けない。
- 論文層は `open()` 時に **グラフと並行して遅延取得**（`state.paperLayer`）。stale-response
  ガード（`state.documentId` 不一致で破棄）は graph fetch と同型。
- 既存の根拠 claim 行・承認/却下・深く検討・チャットは非改変。

## 5. Phase 計画

| Phase | 内容 | LLM | 保存 |
|---|---|---|---|
| **0（本設計の実装対象）** | 上記 DTO・API・UI。読み時射影・被覆列挙 | 0回 | なし |
| 1（後続・別途起票） | 「この論文ではこのノードが何をしているか」の一段落。まず contextual 説明の join で足りるかを実測し、足りなければ NarrativeAnnotator の拡張（candidate・確定は教員） | 1コール/document | element_explanations 相乗り想定 |
| 2（後続） | 被覆信号の下流: 掛かっていない章・claim を G層 To-Do やカテゴリギャップと同型の候補に | 0回 | 判断のみ |

## 6. 非スコープ（v1）

学習者向け表示 / 論文層の保存・版管理 / LLM による章推定 / edge の承認 / 被覆の件数バッジ /
図画像のインライン表示（v1 はラベル+caption。画像は既存の図モーダルへの導線を後続で検討）/
`to_equations_export` フラット形の受理（persist される artifact はネスト形のみ）。

## 7. ガードレール（実装時に追加）

- `test_graph_paper_layer_guardrails.py`: core が fastapi / routes / sqlalchemy / core.llm を
  import しない・DTO に `confidence` / `weight` / `candidate_score` / `qualification_reason`
  キーが再帰的に現れない・`DELETE` / `INSERT` / `UPDATE` 文が core に無い（読み時導出）・
  graph_json を書き換えない（入力 dict を mutate しない）。
- `test_graph_paper_layer_core.py`: 章解決順（section_id → block_id → 未特定）/ main の
  member 合算 / 図の二段キー照合 / thesis_ref 規約 / 被覆の除外規則 / artifact 欠落ごとの
  facts 事実文 / display_label に内部 ID が出ない。
- `test_graph_paper_layer_api.py`: 権限ゲート（viewable）/ artifact 取得失敗時の fail-soft /
  既存 component-graph レスポンス不変。
- `test_graph_review_ui_static.py` に論文層の節: アンカー2件・ES5・graphView 委譲・
  内部 ID 非描画・`available:false` の縮退文言。

## 8. 設計上の判断メモ

- **別エンドポイントにした理由**: component-graph は既存テスト・呼び出し元（原稿スタジオ）
  が多く、レスポンス肥大と副作用を避ける。論文層はレビュー画面だけが使う。
- **保存しない理由**: 入力（graph_json・artifacts・element_explanations）はいずれも既に永続化
  されており、論文層はその決定論的射影。保存すると再解析・承認との整合維持が必要になる。
  性能が問題になれば `stage_outputs` への artifact 追加（パイプライン末尾の非LLM ステージ）で
  対応でき、DTO は変わらない。
- **detail 粒度で結ぶ理由**: main は stage 単位で複数 derivation を跨いで集約されるため、
  論文との対応は多対多。detail で結び main へ集約すれば、多対多を隠さずに読める。

## 9. 開発チェックリスト §5 対応

- 5-1: 学習者向け機能・パイプラインステージ・ルーター・migration の追加はいずれも無し
  （既存ルーター `theory_components` へのエンドポイント追加のみ → `docs/backend/api.md` の
  A層成果閲覧の表に1行追加）。
- 5-2: 状態ヘッダあり。5-4: migration なし。5-5: 本書はリポジトリ内。5-6: 件数はテスト参照。

## 10. 実装記録（2026-09-03・Phase 0）

- **core**: `backend/core/graph_paper_layer/`（`schema.py` = 語彙・事実文定数・`display_label` /
  `truncate_snippet` / `thesis_ref_for` ヘルパ、`builder.py` = `build_paper_layer`）。
  FastAPI / sqlalchemy / LLM 非 import・入力を mutate しない。`normalize_figure_join_key` は
  `core/document_pipeline/figure_images.py` が sqlalchemy・storage・PyMuPDF を import するため
  同一規則を3行で局所再実装（コメントで正本を参照）。
- **API**: `routes/theory_components.py::get_document_paper_layer`
  （`GET /documents/{document_id}/paper-layer`・`response_model=None`）。builder 呼び出しは
  `_build_paper_layer_payload`（遅延 import・テストで差替可）経由、`document_figures`
  （`status='extracted'`）と `element_explanations`（`theory_component` × `contextual` ×
  approved/candidate・`_is_db_uuid` ガード）は各 try/except で `[]` に縮退、builder 例外は
  `available:false` + 事実文で 200。`_build_graph_reference_index` 内の artifact 再読込は
  許容（コメント明記・未リファクタ）。
- **既存経路への追加**: `_normalize_stored_component_graph` が `edge_id` を落としていたため
  NarrativeAnnotator の `edge_narratives` と辺を突合できなかった。読み時射影で `edge_id` を
  通し（`ComponentGraphEdge.edge_id: str = ""` を additive 追加）。旧 graph_json は空文字のまま。
- **UI**: `admin-graph-review.js` に `state.view` / `state.paperLayer` / `loadPaperLayer`
  （graph と並行取得・stale ガード同型）/ ツールバー「表示: グラフ | 論文の順」/
  `renderPaperOutline`（事実文 → 題名・目的・中心の問い・中心命題 → 章（level インデント・
  ページ範囲・ノード/式/図表チップ・claims details・ノード無しは事実文）→ backbone →
  掛かっていない要素）/ `paperFacingHtml`（§4.1 の順。要確認理由行の直後・承認ボタンの前）。
  network は破棄せず包みの `hidden` を切替、graph へ戻す時に `redraw()`。CSS は
  `.graph-review-paper-*`。アンカー `graph-review.paper-view` / `graph-review.paper-facing`
  + マニュアル `26-admin-graph-review.md#paper-view` / `#paper-facing`（件数の正は
  `test_admin_help_ui_anchors.py`）。
- **契約の解釈（実装時に確定）**: ①`paper.sections[].equations/figures/claims` は「所在が
  その章の要素」を全て列挙し、未結合は `node_ids: []`（§4.1 の被覆と整合。claims は
  結合済み ∪ atomic × source_backed に限定）。②`document_structure` に無い `section_id` は
  `title: ""` で保持（欠落を無言で落とさない。PL8 の事実文は別途出る）。
  ③`linked_derivation_ids` が step ID の場合は親 chain に解決して steps を投影。
  ④`central_thesis` の `section_label` は `""`（支持構造の節ではないため）。
- **ガードレール**: `test_graph_paper_layer_{core,guardrails,api}.py` +
  `test_graph_review_ui_static.py::TestPaperLayer`。
- **既知の限界（後続）**: `persistence.py::persist_component_graph` は辺の
  `evidence_equation_ids` / `evidence_derivation_ids` / `evidence_claim_ids` /
  `source_evidence_ids` を graph_json に保存していない（`edge_id` は保存済み）。このため
  `edges[].equation_labels` は保存済みグラフでは空になりやすい。永続化の是正は再解析後にしか
  効かないため別件で扱う（本層の DTO は不変）。

---

## 11. Phase 1 — 表示の是正と画面文脈アダプター（2026-09-06）

Phase 0 で DTO は揃ったが、**描かれていない部分**（ノードの `claims[]`・`available:true`
のときの `facts[]`）と、**キャンバスから論文層の存在が読めない**問題が残っていた。
本 Phase はフロント（`admin-graph-review.js` / `styles.css`）だけを触り、
DTO 契約（§3）・core・route・migration・アンカーはいずれも変えていない。
併せて、同画面の AI 対話に「いま見ている画面」を渡す
[画面文脈アダプター](assistant_screen_adapter_design.md) §5.1 のフロント側を実装した。

### 11.1 キャンバスの離散マーク（設計書 §5.3 / PL4）

- `state.paperLayer` が届いた時点で、そのノードの論文層エントリに
  `sections` / `equations` / `evidence` / `figures` / `tables` のいずれかがあれば、
  vis のノードラベル末尾に `¶` を1文字足す（`renderNetwork` の
  `gv().visNodeSpec` 直後。既存の `★`（thesis anchor）・`①`（path order）と同じ
  「ラベルに1文字足す」流儀で、新しい描画経路を作らない = GR8）。
- tooltip には**種別だけ**を並べる（`論文要素: 式 / 引用 / 図表`）。**件数は出さない**
  （PL4）。`paperNodeElementKinds()` は種別ラベルの配列を返し、長さは真偽判定にしか
  使わない。
- 凡例はツールバーの層トグルの隣に1行 `¶ 論文要素あり`（`renderPaperCueLegend`）。
  マークの付いたノードが表示中の層に1つも無ければ**凡例自体を出さない**（説明だけが
  残らないように）。警告色にしない。
- 論文層はグラフより後に届くため、`loadPaperLayer` の解決時に
  `preserveViewOnce` を立てて `renderNetwork()` を1回やり直す（見ている範囲は動かさない）。

### 11.2 詳細ペイン

- **`nodes[].claims[]` を描く**（区画「論文側の主張」。§3 の DTO にあったが Phase 0 では
  未描画だった）。状態は既存の表示ラベル（`reviewStatusLabel`）で書き、
  `resolution="artifact"` は既存語彙「未承認（解析結果）」に写す —
  **生の status コード・`resolution` の値は描かない**。所在（章）が解決できている場合だけ
  章タイトルを添える。**承認ボタンは置かない**: 確定の出口は従来どおり右下の
  「根拠 claim」行に一本化する（GR1 — 同じ確定に2つの入口を作らない）。
- **`facts[]` を「論文での対応」区画の先頭に描く**。従来は `available:false` のときしか
  出していなかったが、`available:true` でも事実文は出る（例: 理論操作グラフが未構築で
  ノードの対応を導出できない — §5.2 でバックエンドが足した事実文）。欠落を無言にしない
  （PL8）。論文の順ビュー側は Phase 0 から先頭に描いている。
- **未選択時の案内文**を差し替えた:
  「ノードを選ぶと、論文側の対応（章・式・引用・図表）と対話が使えます。」
  「詳細とレビュー操作（承認・却下）も同じ場所に表示されます。」（従来の1文が
  レビュー操作にしか触れておらず、論文層と対話の存在が画面から読めなかった）。

### 11.3 双方向ハイライト

- **グラフ表示中 → 論文**: 「論文での対応」の見出し行に、選択ノードの**章チップ**を
  並べる（`paperFacingHead`。`.graph-review-paper-facing-head`）。ビューを切り替えずに
  「いま見ているノードが論文のどこか」が読める。
- **論文の順 → グラフ**: 章の下のノードチップを押すと `state.focusNodeOnce` を立て、
  次にグラフを描いたとき（`setView("graph")` → `renderNetwork`）その視点へ
  `network.focus()` する。`graphView` 自体は focus/select API を公開していない（GR8 の
  公開面は lsState 非依存の純関数のみ）ため、モジュールが既に握っている vis network
  ハンドルを使う — `gotoNextUnreviewed` と同じ経路で、新しい依存を増やしていない。
  論文の順で見ている間は network を描かない方針は不変。

### 11.4 画面文脈アダプター（フロント側・`assistant_screen_adapter_design.md` §4.1/§5.1）

- `window.GraphReview.getScreenContext()` を公開。返すのは**参照だけ**（SA1）:
  `screen: "graph_review"` / `selection`（`document_id` / `node_id` /
  `component_id` = 既存 `deliberationTargetId` の解決結果 or null / `graph_layer` =
  選択ノード自身の層）/ `view`（`mode: "graph"|"paper"` / `layer: "main"|"detail"|"all"`
  — 層トグルの `equation_detail` を契約語彙 `detail` に写す）/ `visible_entities`
  （表示中の層の**最大20件**・`title` は `graphView.detailHeading` を**40字で切る**）。
- **DTO 本体・描画されたテキストは渡さない**: 論文層の式・引用・説明・caption・
  description には触れない（静的 grep でガードレール化）。
- 送信は `sendChatText` の1箇所だけで `{content, screen_context}` にする。
  ノード対話（`/sessions/{id}/messages`）とグラフ全体対話
  （`/graph-sessions/{id}/messages`）は同じ関数を通り、**音声経路も
  `sendChatText` へ合流している**ため自動的に同じボディになる（GR1 の
  「音声から承認 API を呼ばない」は不変 — 足したのは対話ボディのみ）。
- 保存・監査への影響はない（画面文脈はサーバ側で当該ターンの LLM 入力にだけ使われる
  = SA6。フロントはセッションキャッシュにも `content` しか積まない）。

### 11.5 3点セット・テスト

- **新しい操作要素を足していない**ため `data-ui-anchor` は増やしていない（凡例は事実の
  1行、章チップは `is-static` の非インタラクティブ表示、`claims[]` は既存
  `graph-review.paper-facing` 区画の中身）。`admin_ui_anchors.py` とマニュアル
  `26-admin-graph-review.md` は無変更。
- CSS 追加は `.graph-review-paper-facing-head` / `.graph-review-paper-cue-legend` の2つ
  （どちらも警告色を使わない）。
- テストは `test_graph_review_ui_static.py` に
  `TestScreenContext`（契約の形・上限・本文非送信・ES5）と `TestChat` の2件、
  `TestPaperLayer` の Phase 1 分7件を追加。

## 12. Phase 0 追補 — 文章層と DSL を「章の骨格」として出す（2026-09-12・P0-9）

`docs/architecture/knowledge_structure_review_2026-09-12.md` §4 Phase 0 の P0-9。F-12（DSL 層が最も
忠実なのに届かない）/ F-14（文章層は忠実で、壊れているのは単位の側）への読み時の是正。PL1〜PL8 は不変
（保存なし・LLM 0 回・追加 SQL 0 本・数値と内部 ID を表示に出さない）。

- `paper` に additive で追加: `support_structure[]`（thesis_reconstruction の `support_structure` を
  section ごとに。`section_label` は `label_vocab.SUPPORT_SECTION_LABELS`、`claim_ids` は DB UUID に
  解決できたもののみ、`equation_labels` は印字番号、`node_ids` は既存 `thesis_roles` の裏返し）/
  `dsl {nodes[], edges[]}`（dsl_linking の node を章順→artifact 順で。`node_value` が空のノードと端点を
  失った辺は落とす。`polarity_label` はサーバ側で語に開く — 表示語表 `schema.DSL_POLARITY_LABELS` は
  DSL 語彙が学習者側に出るようになったら `label_vocab` へ移す）。
- `coverage.unbound_backbone[]`（skeleton の logical_blocks のうち node が 1 つも掛かっていないもの。
  label 無しは出さない）。
- 欠落 artifact の事実文に `FACT_NO_DSL` を追加（`MISSING_ARTIFACT_FACTS` に `dsl_linking`）。
- UI（`admin-graph-review.js` の「論文の順」）: 章アウトライン → 骨格 → **中心命題の支持構造** →
  **概念関係（DSL）** → 被覆（「掛かっていない骨格」グループ追加）。新しい `data-ui-anchor` は足していない
  （既存 `graph-review.paper-view` 内の描画追加）。
- テスト: `test_graph_paper_layer_p09.py`（23 件）+ `test_graph_paper_layer_core.py` /
  `test_graph_review_ui_static.py` の追随。

## 13. 追補 — 見出し誤認の畳み込み（第 15 波 = ペルソナ通し受講 第 14 周 c-astro-structure-30 の是正・2026-09-30。課題ナレッジ IK-0526・IK-0527）

`builder.is_heading_like_title` が見出しらしくない節題（式・長文・テンプレート題）を判定し、その節を直前の章へ畳んで
`folded_section_ids` に残す（冒頭に章が無い場合は「冒頭（見出しなし）」）。SA層 document_graph 解決器は主ノードごとの章・式の所在を
事実文にし、無いときは「章・番号付きの式との対応は解析結果にありません」。

## 追補（2026-09-30・ペルソナ通し受講 第 16 波）

- **表の見出しは章にしない**（IK-0567）: `_looks_like_table_header` で表の見出し行を章候補から外し、親を失った要素は
  `_reattach_orphan_parents` で付け直す。

## 14. 追補 — 番号の無い式の表示ラベル（PL7 の順・第 21 周 R2・2026-10-03）

印字番号の無い式の表示ラベル（`schema.equation_display_label`）は、A層の英語要約（`plain_text`）を先に取っていたため、TeX 経路の
教材で学習者・教員の一覧が「番号なし: Defines the …」（40 字で切れた英語）で埋まった（ペルソナ通し受講 第 21 周・検証シミュレーションの
まとまりの一覧）。PL7 の「番号の無い式は『番号なし』+ 本文先頭」を次の**順**で読み替える:

1. 印字番号があれば「式 (N)」（従来どおり）。
2. 無ければ `latex` の先頭（`番号なし: $…$`）。表示用に数式環境の枠・`\label` / `\tag`・`&`・外側の区切りを落とし、
   `LABEL_SNIPPET_MAX` 字で切るときは `\` コマンドを割らず、引数の欠けたコマンド・末尾の `^` / `_` を落として KaTeX が描ける形で
   閉じる（決定論）。
3. `latex` が無ければ定義する記号の列挙（`番号なし: $M_J$、… を定義する式`・上限 `LABEL_SYMBOLS_MAX`）。
4. どちらも無いときだけ平文（英語要約）の先頭。

同じ正本から `equation_latex_snippet`（`LATEX_SNIPPET_MAX` 字）と `equation_defined_symbols` を公開し、理論モジュール層の
`member_equations`（`theory_module_layer_design.md` §12.7）が使う。理論モジュール側の `equation_display_label` は番号の無い式を
この関数に委ねる（ラベル規則の複製を持たない = P-0014）。内部 ID を含む結果は使わない（PL7）。テストは
`test_graph_paper_layer_core.py` の期待値を新しい順に合わせた。


## 15. 追補 — 読み出しの大きさの規律（IK-1207・2026-11-26）

式の多い論文（辺 62,753 本・保存行 59 MB・理論操作グラフの生成ログ 219 MB）で、グラフレビューを開く・論文層を
1 回取得する・教材一覧を 1 回開くだけで api-server がメモリ不足で落ちた。原因と是正:

| 原因 | 是正 | 正本 |
|---|---|---|
| 式の詳細層の辺を「先行するすべての出し手」から張っていた。導出チェーンが同じ step を chain ごとに繰り返すため、同じ受け渡しを言う辺が重複数 × 受け手数に膨らんだ | 同じ型（操作・入出力の式と主張が同一）の出し手からの辺は、受け手にいちばん近い 1 本だけを残す。型の違う出し手は畳まない。構築時（normalizer）と読み時（保存済みグラフ）が同じ規則を使う（冪等） | `src/episteme_graph/agents/component_graph/edge_folding.py` |
| 保存済みグラフを `SELECT graph_json` で丸ごと読んでいた | 辺を除いた本体を読み、辺は DB 側で `jsonb_array_elements` に展開して流しながら畳む。畳んだときだけ `edge_folding = {"folded": true}` を付け、画面には数なしの事実文（`FACT_EDGES_FOLDED`）を出す。グラフ取得・論文層・理論モジュール・グラフ全体対話・旅・文脈レンズ・パイプラインの理論モジュール段がこの 1 関数を通る | `backend/core/component_graph_read.py::load_latest_component_graph` |
| 生成ログの読み出しが全 stage の payload を返していた | `document_run_artifacts` / `resolve_artifact_runs` / `load_run_artifacts` に `stages` / `exclude_stages`（SQL 側で絞る・既定は従来どおり全 stage）。表示の読み手の入口 `refs.document_run_artifacts` は理論操作グラフの生成ログ（`GRAPH_LOG_STAGES`）を既定で読まない。教材一覧・原稿スタジオの章立ては `document_structure`、式のプレビューは `equation_semantics` だけを読む | `backend/core/document_pipeline/persistence.py` |
| 論文層がノードごとに導出チェーン全体の手順を複製していた | 手順はトップの `derivation_chains[derivation_id].steps` にチェーンごと 1 回。ノードの `derivations[]` は見出しだけ（§3 の DTO を更新）。画面とSA層の解決器は表から引く（旧形も読む） | `backend/core/graph_paper_layer/builder.py` |
| 論文層が生成ログを 2 回読んでいた（根拠索引の内部でもう 1 回） | 論文層が読んだ生成ログを `_build_graph_reference_index(..., artifacts)` に渡す | `backend/api/routes/theory_components.py` |

実測（サーバの外で同じ関数を呼び、常駐メモリの増分を読んだ。辺 62,753 本の論文）: グラフ取得 約 2.5 GB → 約 0.13 GB
（応答 57 MB → 6 MB）/ 論文層 約 2.6 GB → 約 0.12 GB（84 MB → 16 MB）/ 理論モジュール 約 2.4 GB → 約 0.07 GB（応答不変）。
教材一覧の生成ログ読み（35 教材）約 2.8 GB → 約 0.03 GB。理論モジュールと論文層のノード・章・被覆は畳む前と一致した。

残り: 既存の保存行と生成ログは再解析まで大きいまま（読み出しで畳む）/ 論文層はノードごとの式の一覧が残り、最大の
論文で十数 MB / 縮退のスナップショットを持たない旧 run はグラフ取得時に生成ログを丸ごと読む / 保存の段（IK-1197）は
新しい規則で辺がノード数の定数倍に収まるが、常駐メモリは測っていない。ガードレールは
`backend/tests/test_graph_read_memory_bound.py`（辺 2 万本超の合成グラフで応答が上限以下・SQL 側の stage 絞り込み・
読み手が丸ごと読まないこと）と `src/tests/agents/component_graph/test_edge_folding.py`。

## 16. 追補 — 論文の順の読みやすさ・共通ライブラリ・近い構造（goal_loop r1・2026-11-27・IK-1245〜1252）

- **式の詳細ノードの表示名**（IK-1245）: `component-graph` の読み時射影（`theory_components.readable_detail_node_label`）が
  `element_vocab.OPERATION_LABELS` の日本語工程名 + 論文層の式の呼び名（印字番号 → 定義する記号 → 本文先頭）で
  `label` / `display_label` / `visual_label` を組み直し、`operation_label` を足す（graph_json は不変）。
- **論文の順**: 章の既定表示は骨組み（工程ごとの対象の列）と主グラフの段のチップだけ。式の操作のチップと式の一覧は
  章ごとに畳む。主張の並び（`claim_sequence_node_ids`）のノード・英語の合成主張（`synth_claim_*`）・DSL の snake_case
  識別子は出さない。DSL 区画は既定で畳む。
- **共通ライブラリ**（IK-1246）: `GET .../paper-layer` に `shared_parts`（`{equation|theory_component: {id: [{entry_id, name,
  status, status_label, other_documents, others_hidden}]}}`。既存の同一性リンクの confirmed / candidate を読むだけ・
  相手は閲覧できる論文の題名のみ）。部品詳細・式の項・章の行（◆）に出す。
- **近い構造**（IK-1247・`theory_module_layer_design` §22 B の改訂）: 工程の型の共有に加え、特徴的な記号か式の骨格の
  共有を 1 つ以上要求。DTO の対に `shared_symbol_labels` / `shares_equation_form` を追加（既存キーは不変）。
- **空グラフでも構成図**（IK-1249）/ 詳細の見出しは主役の工程 + 理論対象・英語要約を出さない（IK-1250）/
  吸い込み口の結果は中心命題・直接の支持に結ばれた式を優先（`result_source`・IK-1251）。
- **読み出しの大きさ**（IK-1252・§15 の残り）: ノードの `equations` は `{equation_id, role}` の参照にし、本体はトップの
  `equations` 表に式ごとに 1 回（画面・SA層解決器は表を引き旧形も読む）。旧 run の縮退判定は生成ログを `nodes` / `edges`
  を除いて読み、式の記録は `equation_semantics` の 1 stage だけを読む。
- **公開口**: `window.GraphReview.openAt(documentId, title, opts)`（`opts.view = "paper"` / `sectionId` / `equationId` /
  `nodeId`。該当が無ければ無視）。

## 17. 追補 — 式チップの行き先・同名の章・数式の平文化（LQG 周回 r1 B2・B3・2026-12-11・IK-1410〜1413）

ループ量子重力の論文 3 本を読んだ若手研究者 3 名の所見。論文層の DTO（`paper.sections[].equations` と `equations`
の表）は式の LaTeX 全体と説明を持っていたので、崩れはすべて画面と平文化の段で起きていた（DTO は変えない）。

- **式チップの既定は式そのものの詳細**（IK-1411）: 論文の順の式チップは右ペインに「式の全体（`window.EGMath` に
  `$` で区切らず渡す）・何を定める式か（理論モジュールの `defined_symbols`）・この式の説明（二層説明）・論文での場所
  （章 ID のチップ → `showPaperSection`）・この式を使う手順・理論モジュール」を出す。共通の部品に結ぶのは詳細の中の
  ボタン。チップは短い形のまま（押した先で全体）。新 API なし。
- **同じ見出しのノードチップは 1 つに畳む**（IK-1412）: 導出の連なりごとに同じ操作のノードがあり、章のチップが 4 回
  並んだ。畳んだノードは `data-graph-review-node-ids` に持ち、選択強調に使う。
- **同名の章は章 ID で同定し、見出しに見分けを添える**（IK-1413）: `paperSectionTitles` が親の章の見出し（無ければ
  何番目の同名の章か）を添える。該当箇所の行は式が実際に在る章を先に並べる。章の見出し・出典の章名は `richText`
  で描く（`$SU(2)$` が生で出ていた）。
- **平文化の正本で TeX を扱う**（IK-1410）: `theory_modules/schema.py::plain_math` が区切りの大きさの命令（`\Big` /
  `\bigl` …）を字に残さず、時間微分の点（`\dot` / `\ddot`）を結合文字で残し（NFC）、波括弧なしの分数（`\frac12`）を開き、
  数式の中で未定義の `\l` を ℓ にする。KaTeX 側の受け皿は `math-macros.js` の `MACROS`（`\l → \ell`）。`\l_P` は著者
  マクロの展開漏れではなく原稿の書き方（定義が無い）なので、取り込み側は変えず表示の正本 2 箇所で扱う。

### pre-mortem

| 型 | 当たるか | 確かめ方 |
|---|---|---|
| `available-but-unwired` | 当たる（説明は DTO にあったのに押した先が別の画面） | 3 論文の論文の順で式チップを押し、右ペインに説明が出ることを撮って見る（反映後に指揮者が実施） |
| `same-name-different-referents` | 当たる（同名の章） | Zakopane の「Transition amplitudes」2 章が見分けられ、式の在る章が先に並ぶことを見る |
| `information-dropped-as-unrepresentable` | 当たる（ȧ の点） | `plain_math` のテストで点が残ることを固定（`test_graph_review_paper_equation_detail.py`） |
| `rule-enforced-per-surface` | 避けた — 面ごとの置換を足さず平文化の正本と EGMath の 2 箇所で扱う | 全面の文字列に `Big` / `$` が残らないことを反映後に走査 |

## 18. 追補 — 章の主張の一覧で同じ文を 1 行に畳む（LQG 周回 S3・2026-12-11・IK-1404）

「論文の順」の章の主張の一覧に、同じ文の主張（親の主張と、言い直しの無いまま残った atomic の子）が 4 回並んだ。`_build_paper` が章ごとの
主張を、空白を畳んで casefold した本文をキーに 1 行へ畳む。代表は DB の行に結ばれた主張（`claim_id` あり）を優先し、吊られるノードは合わせる。
**行は消さない**（artifact・`theory_claims` は不変・表示の一覧だけ）。本文が空の主張は畳まない。pre-mortem: `rule-enforced-per-surface` は
避けた（畳むのは論文層 DTO の 1 箇所で、画面に置換を足さない）。確かめていない範囲: 実機の 3 論文での見え方（反映後）・言い直しが
わずかに違う主張（畳まない — 同一とは言えないため）。テストは `test_graph_paper_layer_core.py::TestPaperSpine::test_same_text_claims_fold_into_one_row`。

## 19. 追補 — 中心命題を切らずに出す（LQG 周回 第 4 周・2026-12-12・IK-1445）

中心命題が一覧向けの抜粋（200 字）のまま要点の帯・詳細に出て、結論の手前（「…Bekenstein」）で終わっていた。論文層 DTO の
`central_thesis` に `full_text`（上限 `schema.CENTRAL_THESIS_FULL_MAX`）を足し、`admin-graph-review.js` の 3 箇所（要点の帯・詳細・
吸い込み口）が `full_text` を使う（無ければ従来の `text`）。抜粋の `text` は一覧向けに残す。`admin.html` の `?v=` を上げた。
実機: 若手 3 名が「切れずに読める」と報告。確かめていない範囲: 上限を超える中心命題（上限で切れる）。pre-mortem:
`information-dropped-as-unrepresentable`（抜粋を全文の面に流用）— 欄を分けて全文を運んだ。

