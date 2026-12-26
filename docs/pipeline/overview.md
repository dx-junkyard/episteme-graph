# PDF 解析パイプライン概要

[← ドキュメント目次](../README.md)

> **更新注記（2026-09-23）:** §2 に理論モジュールの保存ステージ `theory_modules`（30 番・
> `persist_claims_components_graph` の直後、`identity_candidates` の直前）を追記し、名前付き
> 31 ステージ・`_PIPELINE_STEPS` 35 要素に更新した（正本は `theory_module_layer_design.md` §13.5 / §12.4）。
>
> **更新注記（2026-09-13）:** §2 に主張の概念接地のフック `_hook_claim_concept_grounding`
> （`dsl_linking` の直後）を追記し、フック列を 4 件・`_PIPELINE_STEPS` を 34 要素に更新した
> （正本は `claim_concept_grounding_design.md`）。
>
> **更新注記（2026-09-03）:** §2 のフック列を現行の `_PIPELINE_STEPS`（フック 3 件）に合わせ、
> 種別欄を各行の `llm_kind` / `model_policy` 宣言に合わせて訂正。§4 に restart 時の
> 欠落 artifact 補完（`stage_outputs.resume.backfilled_stages`）を追記した。
> ステージ構成の一次情報は常に `backend/core/document_pipeline/orchestrator.py` の
> `PIPELINE_STAGES` / `_PIPELINE_STEPS`（判定用の集合 `LLM_STAGE_NAMES` /
> `LLM_CALLING_STAGE_NAMES` / `VISION_STAGE_NAMES` は `_PIPELINE_STEPS` からの導出値）。
> 整合は `backend/tests/test_pipeline_stage_registry.py` が固定する。

教材としてアップロードされた PDF を、再利用可能な理論コンポーネント／コース教材へ変換する
**ドキュメントファースト・パイプライン**の全体像です。

- オーケストレータ: `backend/core/document_pipeline/orchestrator.py` の `run_document_pipeline()`
- 各 Agent 実装: `src/episteme_graph/agents/<agent_name>/`
- 各 Agent の詳細: [PDF 解析 Agent 詳細](agents.md)
- 「論文をどの単位で切り出しているか」を縦串で読むなら: [論文の抽出単位](extraction-units.md)

---

## 1. 設計思想

- **コース作成と切り離す** — ドキュメントを解析して再利用可能なコンポーネントを作る工程は、コース化とは独立。
- **ステージ単位で再開可能** — 各ステージは JSON 成果物を PostgreSQL（`document_analysis_runs.stage_outputs`）に永続化。`start_stage` / `target_stage` で途中から再実行できる。
- **structure-first → LLM-first** — 文書構造の復元はパーサ/レイアウト優先（意味解釈しない）。それ以降の高次判断（生成・採否・関係付け）は LLM-first、入力整形/検証/修復は非 LLM。
- **evidence-based / 情報を落とさない** — 各出力に `reason` と `confidence`、ソースバッキング状態を付与。不明は `unknown` / `deferred` / `review_required` で保持し削除しない。
- **maturity の最終確定禁止** — LLM が提案しても確定はせず provisional に留める。
- **domain-independent** — 特定分野・特定論文の語彙をコードにハードコードしない。ドメイン知識は[カートリッジ](cartridges.md)から読む。

---

## 2. パイプライン 32 ステージ

`orchestrator.py` の `_PIPELINE_STEPS` は 36 要素 = **名前付き 32 ステージ**（`PIPELINE_STAGES`
の 33 要素から終端マーカー `completed` を除いた分）+ between-stage 決定論的後処理の
`_hook_*` フック 4 件（`PIPELINE_STAGES` に対応エントリを持たない = `name=None`。
`report_start` / `finish_target_stage` を持たず、artifact ゲートも通らない）。

種別欄の凡例（正本は `_PIPELINE_STEPS` 各行の `llm_kind` / `model_policy` 宣言）:

| 表記 | 意味 |
|---|---|
| LLM | text LLM を呼び、M層のステージ別モデル選択の対象（`llm_kind="text"`。**`LLM_STAGE_NAMES` は `model_policy=True` のみから導出**され、vision ステージ（`apparatus_semantics`）も含む — 「text である」ことは条件ではない） |
| vision LLM | vision LLM を呼ぶ（`llm_kind="vision"` = `VISION_STAGE_NAMES`。現状 `apparatus_semantics` のみ） |
| LLM（M層対象外） | LLM は呼ぶが `model_policy=False` で、ステージ別モデル選択と `_stage_models` 記録の対象外（現状 `component_graph` と `source_summary_ja`。`LLM_CALLING_STAGE_NAMES` と `LLM_STAGE_NAMES` の差分） |
| Emb | embedding API を呼ぶ（`llm_kind="embedding"`。モデル選択の対象外 — pgvector の次元と結合しているため） |
| Det | LLM も embedding も呼ばない決定論的処理（`llm_kind="none"`） |

| # | ステージ | 担当 Agent / 処理 | 種別 | 出力（要旨） |
|---|---|---|---|---|
| 1 | `save_pdf` | 入力バイト列を一時ファイルへ | Det | — |
| 2 | `grobid_parse` | GROBID で TEI-XML 抽出（失敗時 PyMuPDF へフォールバック、非致命的） | Det | TEI-XML |
| 3 | `document_structure` | **DocumentStructureAgent** 文書構造復元 | Det（structure-first） | DocumentStructureResult（blocks, sections, metadata） |
| 4 | `figure_image_extraction` | caption ごとに障害物（本文・見出し・柱）に挟まれた帯のインク連結成分から図領域を決め、埋め込み画像が図のほぼ全体を覆うときだけ embedded・それ以外は領域レンダリング（情報量の乏しい画像は提示しない。常時実行・設計書 §17） | Det | document_figures（MinIO `figure-images`） |
| 5 | `source_chunking` | ブロックからチャンク生成 | Det | チャンク |
| 6 | `source_embedding` | チャンクを pgvector へ保存 | Emb | — |
| 6b | `source_summary_ja` | 各チャンクの日本語の要約（150〜300 字・論文固有の英語の語は括弧で残す）を fast tier で作り、その埋め込みと一緒に保存する（IK-1191・2026-11-08。要約の無い行だけ・失敗は非致命・env `CHUNK_SUMMARY_LANGUAGE`（既定 `ja`、空で無効）。feature `pipeline:source_summary_ja` は fast tier に解決） | LLM（M層対象外）+ Emb | `chunks.summary_ja` / `chunks.embedding_ja`（migration 098） |
| 7 | `paper_skeleton` | **PaperSkeletonAgent** 論文 backbone 仮説化 | LLM | PaperSkeletonResult |
| 8 | `rhetorical_role` | **RhetoricalRoleAgent** 論理役割判定（既定は全 body_paragraph。上限は env `RHETORICAL_ROLE_MAX_BLOCKS`、上限時は節単位の層化サンプリング。2026-09-12 P0-1） | LLM | RhetoricalRoleResult（`summary_stats.coverage` に取りこぼし報告） |
| 9 | `claim_qualification` | **ClaimQualificationAgent** Claim 採否・区分 + atomic rewrite | LLM | ClaimQualificationResult |
| 10 | `equation_semantics` | **EquationSemanticsAgent** 数式の意味役割復元（信用できない数式候補のみ切り出し画像を添付＝条件付き vision。M層では text 扱い） | LLM | EquationSemanticsResult |
| 11 | `evidence_registry` | **EvidenceRegistryBuilder** PDF 原文 evidence の一元管理 | Det | EvidenceRegistryResult |
| — | （フック） `_hook_equation_evidence_backfill` | 式レコードへ `source_evidence_ids` を還流（決定論・追加のみ） | Det | — |
| 12 | `claim_object_builder` | **ClaimObjectBuilder** 最終 claims.json 組立 | Det | ClaimObjectBuildResult |
| — | （フック） `_hook_claim_equation_canonicalization` | claim/equation の正規化後処理 | Det | — |
| 13 | `symbol_registry` | **SymbolRegistryBuilder** 数式記号の定義・表記ゆれ管理 + 式どうしのつながりの正規化（`EquationLinkNormalizer`。規則は [agents.md](agents.md)「式どうしのつながりの正規化」） | Det | SymbolRegistryResult |
| 14 | `derivation_chain` | **DerivationChainAgent** 式間導出チェーン構築 | Det | DerivationChainResult |
| — | （フック） `_hook_equation_claim_synthesis` | 式↔claim の合成後処理 + step ⇄ claim 参照のバックフィル | Det | — |
| 15 | `figure_table_semantics` | **FigureTableSemanticsAgent** 図表の意味復元（caption-first。LLM enricher は任意で現状未配線） | Det | FigureTableSemanticsResult |
| 16 | `apparatus_semantics` | **ApparatusSemanticsAgent**（L層）装置・パーツ候補抽出（`analyze_images=true` 時のみ、常に `review_required`。既定は反復照合モード #499） | vision LLM | ApparatusSemanticsResult |
| 17 | `thesis_reconstruction` | **ThesisReconstructionAgent** 中心命題・支持構造の再構成 | LLM | ThesisReconstructionResult |
| 18 | `dsl_linking` | **DSLLinkingAgent** Claim/Equation/Thesis → DSL グラフ接続 | LLM | DSLLinkingResult |
| — | （フック） `_hook_claim_concept_grounding` | 主張の `concepts` に概念層の mention を追加（レジストリ確定ラベル / カートリッジ別名 / DSL ノード名の語境界照合 + DSL の `source_refs.claim_ids` 参照。決定論・LLM 0 回・`concept_assignment_status` は不変） | Det | `claim_object_builder`（再保存）/ `claim_concept_grounding` |
| 19 | `dsl_embedding` | DSL を pgvector（`document_embeddings`）へ保存（検索用） | Emb | — |
| 20 | `component_assembly` | **ComponentAssemblyAgent** 再利用可能コンポーネント生成 | LLM | ComponentAssemblyResult |
| 21 | `component_graph` | **ComponentGraphAgent** 理論操作グラフ構築（ノード生成は決定論、エッジ推論に LLM） | LLM（M層対象外） | ComponentGraphResult |
| 22 | `narrative_annotator` | **NarrativeAnnotator** main graph への narrative 注釈（構造非変更） | LLM | NarrativeAnnotationResult |
| 23 | `contextual_explanation` | **ContextualExplanationAgent** 要素の二層説明（contextual / generic）生成 | LLM | `element_explanations` の candidate（stage_outputs に件数・上限情報） |
| 24 | `discuss_opening` | **DiscussOpeningAgent** discuss 開幕の「議論のきっかけ」生成（1 document = 1 コール） | LLM | `element_explanations`（`role='discussion_seed'`）の candidate |
| 25 | `landscape_placement` | **LandscapePlacementAgent** 論文を凍結済み基準地図へ配置（+ カテゴリギャップ候補） | LLM | `landscape_placements`（`status='inferred'`）/ `landscape_gap_signals` |
| 26 | `course_mapping` | **CourseMappingAgent** Component → Course topic 接続 | Det | CourseMappingResult |
| 27 | `blueprint` | **BlueprintAgent** ナラティブアーク合成 | Det | Blueprint |
| 28 | `export_validation` | **ExportValidationGate** 最終検証ゲート | Det | 検証結果 |
| 29 | `persist_claims_components_graph` | claims/components/graph を PostgreSQL へ永続化 | Det | — |
| 30 | `theory_modules` | 理論モジュール（外枠・内側）の保存（理論モジュール層 Phase 1・`theory_module_layer_design.md` §13.5）。採用 run の artifact と保存済み `graph_json` を `build_theory_module_records` に通し、`knowledge_theory_modules` へ `sync_live_rows` で同期（DELETE なし・supersede）。素材欠落（導出の解析結果が無い・今回グラフを保存していない）は SQL を発行しない。保存行は表示の正本ではない（画面は読み時導出のまま）。LLM / embedding 0 回・非致命 | Det | `knowledge_theory_modules`（`stage_outputs.theory_modules` に件数と `rule_version`） |
| 31 | `identity_candidates` | 同一性候補の生成（概念レジストリ P3-6。正規化ラベル一致・他 document の live 親 component・**保存済み** `chunks.embedding` の近傍だけを見る決定論。LLM / embedding 0 回・非致命） | Det | `library_entries`（candidate）/ `element_identity_links`（candidate）/ `theory_components.duplicate_candidates` |
| 32 | `visual_explainer` | 論文の図解の候補づくり（`paper_visual_explainer_design.md` §21）。教員の「図解を作る」と同じ `build_and_store_plates` を、**今回の run の解析結果**を素材にして通す（本体の図 = 閉じた部品 + 「この論文ならではの概念」の図 = AI が描く SVG・サニタイザ必須）。作るのは候補だけで、作り直しで倒れるのも候補だけ。教員が承認した図のある教材・`VISUAL_EXPLAINER_PIPELINE_ENABLED=false` では AI を呼ばず `skipped_reason` を残す。非致命。モデルは scene `visual_explainer`（M層のステージ別選択の対象外） | LLM | `element_explanations`（`role='visual_plate'`・candidate） |
| — | `completed` | ラン完了マーク | — | — |

> **入力の種別**: `source_kind` は `"pdf"` と `"tex_archive"`（arXiv の TeX ソース `.tar.gz`）の
> 2 種で、それ以外は `ValueError`。`tex_archive` の場合は 3 の `document_structure` で
> DocumentStructureAgent を通さず `core/document_pipeline/tex_archive.py::build_structure_from_tex_archive`
> が同じ `DocumentStructureResult` を組み立てる（以降のステージは共通）。

---

## 3. データの依存関係（抜粋）

```
PDF
 └▶ DocumentStructure ─┬▶ PaperSkeleton ─┬▶ RhetoricalRole ─┬▶ ClaimQualification ─┐
                       │                 │                  │                       │
                       │                 │                  └▶ EquationSemantics ──┐│
                       │                                                           ││
   EvidenceRegistry ◀──┘  (PDF原文 evidence を集約)                                ││
        │                                                                          ││
        └▶ ClaimObjectBuilder ◀─────────────────────────────(atomic_claims)───────┘│
                  │                                                                  │
   SymbolRegistry ◀──────────────────────────────────────────(equations)───────────┘
        │
   DerivationChain ◀──(equations + claim objects)
        │
   ThesisReconstruction ─▶ DSLLinking ─▶ ComponentAssembly ─▶ ComponentGraph
                                                                     │
                                                  NarrativeAnnotator ─┤(注釈のみ)
                                                                     │
                                                       CourseMapping ─▶ Blueprint ─▶ ExportValidation
```

> この図は**実行順ではなくデータ依存関係**を示す（矢印は「どの成果物に依存するか」）。実際の実行順は §2 のステージ表が正。特に `evidence_registry` はステージ 11 で、`claim_qualification`（9）・`equation_semantics`（10）の**後**に走り、それらの採択スパン・式に絞って逐語根拠を張る（`_build_evidence_registry` は `structure` に加え `qualified` と `equations` を入力に取る）。

責務分担の要点:
- **Claim の atomic 化は ClaimQualificationAgent（LLM）が担当**。ClaimObjectBuilder は候補を変換・リンク・検証するだけ（atomic rewrite はしない）。非 atomic / split_required（旧称 `split_pending` / `non_atomic` は legacy エイリアスで、正本語彙は `claim_object_builder/schema.py` の `split_required`）は `review_required` で保持。
- **Evidence は PDF 原文由来のみ**を EvidenceRegistry が一元管理。各 claim/equation は `source_evidence_ids` で参照する。
- **理論操作グラフ（ComponentGraph）**は導出チェーンから決定論的に構築し、ソースバッキング状態とレビュー理由を必ず付与する。詳細 → [DSL と理論操作グラフ](theory-graph.md)。
- **`contextual_explanation` / `discuss_opening` / `landscape_placement`（23〜25）は非致命**。グラフ・narrative が揃った位置に置かれ、既存成果物の解決済みテキストだけを読んで**候補**（`candidate` / `inferred`）を書く。ここで失敗しても `course_mapping` 以降（永続化）を止めない。確定は必ず教員が行う。

### 永続化されるもの / artifact に留まるもの

最終ステージ `persist_claims_components_graph`（`document_pipeline/persistence.py`）が DB に書くのは次の系統です
（2026-09-13 知識オブジェクト層 Phase 1 — 正本 [knowledge_objects_design.md](../features/knowledge_objects_design.md)）。

| 永続化先 | 元になる成果物 | 補足 |
|---|---|---|
| `theory_claims` | `claim_object_builder` の **全 claim object**（親 / atomic 子 / 式由来合成）+ それに吸収されない `claim_qualification` の `qualified_spans` | `persist_qualified_claims`。各行に `origin`（`span` / `claim_object` / `atomic_rewrite` / `equation_synthesis`）・`parent_claim_id`・`claim_tier`・`stable_key`・`agent_claim_id`・`produced_by_run_id`。`claim_type` は `core/schema.py::CLAIM_TYPES` にあればその値（無ければ `unknown`・自称は `claim_type_text`）。`evidence_text` は空文字で保存し、逐語根拠は `knowledge_evidence` / EvidenceRegistry artifact に委譲する（#257）。`source_scope.legacy_ids` の旧キー（`{block_id}:{span_id}` 等）は維持 |
| `knowledge_equations` / `knowledge_evidence` / `knowledge_derivation_steps` / `knowledge_symbols` | `equation_semantics` / `evidence_registry` / `derivation_chain` / `symbol_registry` | `persist_knowledge_objects`。record 全体は `agent_payload` に保持（`confidence` は列に昇格させない） |
| `theory_components` / `theory_component_links` | `component_assembly` の components | `persist_components`。学習属性（`teaching_takeaway` / `teaching_granularity` / `prerequisite_concepts` / `assumptions` / `linked_*_ids` / `operation`）を列に、残りを `agent_payload` に。links は派生構造で人間の書き込み経路が無いため document 単位の DELETE → 再作成（設計書の明示例外） |
| `theory_component_graphs` | `component_graph` の graph（+ `narrative_annotator` の注釈） | `persist_component_graph`（1 document 1 行の upsert）。claim 参照は `claim_id_map` が全 claim を覆うため DB UUID になる |
| `learning_units`（+ `theory_components.parent_agent_component_id`） | `paper_skeleton` / `thesis_reconstruction` / `component_assembly`（原案 + `refinement_report.split_actions`）/ `dsl_linking` / `figure_table_semantics` | `persist_learning_units`（components 保存後・`id_map` 確定後に呼ぶ。学ぶ単位の一級化 Phase 2 — 正本 [learning_units_design.md](../features/learning_units_design.md)）。5 種別とも素材 `None` のときだけ SQL 非発行 |
| `element_id_remap` + 参照の再係留 | 上記の同期で agent ID だけが変わった組 | `core/knowledge_objects/remap.py`。`element_explanations` / `epistemic_ledger` / `challenges` / `element_annotations` / `deliberation_sessions` / `element_identity_links` の agent-ID 参照を書き換える（一意制約に当たる行はスキップを記録） |

**再解析は DELETE しません**（KO3）。`stable_key`（`document_id` + 正規化テキスト + 出典 block 集合の内容由来キー、
`core/knowledge_objects/stable_key.py`）が一致する live 行は**同じ UUID のまま**内容を更新し、人間の確定列
（`review_status` / `status` / `teacher_notes` 等）は触りません。一致しない旧行は `superseded_at` を刻んで残り、
読み手は `theory_claims_live` / `theory_components_live` ビューだけを読みます（KO5）。監査は
`theory_review_events`（`entity_type='knowledge_object'`）に run 単位で1行。

なお `export_validation` が `failed_validation` を返した場合でも run は `completed` へ進み、
エラー種別に応じて **components / graph の保存だけを落として claims は保存**する縮退
（`_compute_persist_degradation_flags`。落とした段階は `degraded_stages` に記録）を行います。

> 上表の各出力を「論文の抽出単位（ブロック → チャンク / エビデンス → span → atomic claim → 理論部品）」という縦串で読み直すなら → [論文の抽出単位](extraction-units.md)。

---

## 4. 実行と監視

### 取りこぼしの報告（`stage_outputs[<stage>].coverage`、2026-09-12 P0-10）

入力母集合を打ち切る・除外する・上限で間引くステージは、既存のステージ固有キー
（`truncated_count` / `skipped_by_limit` / `unplaced_domains` …）に加えて、共通形式
`coverage = {population, processed, truncated, reasons[], unit?, details?}` を stage payload に
持つ。正本は `src/episteme_graph/agents/coverage_report.py::build_coverage_report`
（`truncated` は `population - processed` の導出値。`reasons` は理由コードの列で数値を載せない。
`details` に件数キーを入れない）。orchestrator では `_attach_coverage` だけがこのキーを組み立てる
（ガードレール `backend/tests/test_pipeline_coverage_report.py`）。対象は rhetorical_role
（agent の `summary_stats.coverage` がそのまま落ちる）/ **paper_skeleton**（母集合 = level-1 節・reasons
`max_sections` / `appendix_excluded`）/ **claim_qualification**（母集合 = 役割判定済み span・reasons
`max_spans`。agent の `summary_stats.coverage`。2026-09-19 追加）/ equation_semantics（母集合 =
式ブロック **+ inline 候補**・unit `equation_candidates`・reasons `max_equations` / `max_inline_equations`）/
**thesis_reconstruction**（文脈サンプリングの上限 32/16/16 を unit `context_items` で報告）/
**dsl_linking** / **component_assembly**（母集合 = 入力に載せ得た主張・unit `claims`・reasons `max_claims`。上限は
env `DSL_LINKING_MAX_CLAIMS` / `COMPONENT_ASSEMBLY_MAX_CLAIMS`（既定 48・0 = 上限なし）を節単位の層化で配り、
**中心命題・支持構造が参照する主張は上限に数えず必ず載せる** — IK-1460）/
figure_image_extraction / figure_table_semantics / apparatus_semantics / contextual_explanation /
discuss_opening / landscape_placement / identity_candidates（母集合 = 当該 document の live 親 component 数。
`core/library/identity_candidates.py` が組み立てる）。
**打ち切りの既定は「上限なし」**（2026-09-19 [再現性レビュー](../architecture/knowledge_reproduction_review_2026-09-19.md)
E-2 / J-3。上限を敷く運用は env `RHETORICAL_ROLE_MAX_BLOCKS` / `CLAIM_QUALIFICATION_MAX_SPANS` /
`EQUATION_SEMANTICS_MAX_EQUATIONS` / `EQUATION_SEMANTICS_MAX_INLINE_EQUATIONS`（inline だけは既定 32）/
`PAPER_SKELETON_MAX_SECTIONS` で明示し、上限があるときは先頭切り捨てではなく節単位の層化サンプリング —
正本 `src/episteme_graph/agents/stratified_sampling.py`）。
**resume で artifact を再利用したステージ**には今回の母集合を捏造せず、**前回 run の artifact から導ける
事実だけ**を `details.source="artifact"` 付きで報告する（`upsert_analysis_run` は stage の dict を丸ごと
置換するため、無報告だと前回の coverage が消える — 同レビュー E-7）。
**`reasons` は実際に効いた弁だけ**を書く（equation_semantics で inline 上限だけが効いたときに `max_equations` を
並べない。2026-09-19 レビュー是正）。**表本体**（GROBID の表を行テキストで残した `body_paragraph`・`raw.in_table`）
は役割判定・主張採否の母集合に入れず、除外した block ID を `details.excluded_table_block_ids` に残す（件数なし）。
**LLM 呼び出し回数**: 上限を撤廃したステージでは呼び出し回数が母集合に比例する（主張採否は 1 span = 1 コール +
修復・参照再試行）。共通 JSON クライアント `ProviderJSONLLMClient.calls` を計器に、claim_qualification は
`summary_stats.llm_calls`（run ごとの差分）に残し、orchestrator が stage payload の `llm_calls` に写す
（実測の正本は U層 `llm_usage_events` — こちらは agent 側の自己申告）。

### 理論操作グラフの縮退はノード単位（2026-10-16・IK-0727）

export_validation が component_graph に hard error を出したとき、従来はグラフ全体を保存しなかった
（`skip_graph_persist`）。1 ノードの欠陥で全ノード・全辺が教材から消えるのを避けるため、次の 2 段にした。

- **生成側（normalizer）**: `eliminate` を宣言しながら `eliminated_symbols` が空の derivation step は、記号を推測で
  補わず generic（`transform`）として扱う。宣言された操作は `review_reason` に、理由コード
  `elimination_target_unresolved` を `review_reasons` に残す。式 backing（入力・出力の両方）があれば式の詳細層に
  `partially_source_backed`、無ければ debug 層（#361 と同じ規則）。main 層の elimination stage は作らない（#308）。
- **保存側（orchestrator）**: component_graph の error が**すべて**ノード単位で降格により解消できる規則
  （`core/document_pipeline/graph_demotion.py::DEMOTABLE_RULE_IDS` — main 層でだけ error になる規則と、降格時に
  中和できる規則）なら、該当ノードを `graph_layer="debug"` / `source_backing_status="review_required"` /
  `review_reasons += ["validation_demoted"]` に降格し、触れる辺も debug 層に移して ComponentGraphValidator で
  **再検証**する。error がゼロのときだけ降格版を保存し、降格したノード ID を
  `stage_outputs.persist_claims_components_graph.graph_demoted_node_ids` に残す。列挙外の error（依存の循環・gate 自身の
  参照検査など）が 1 件でもあれば従来どおりグラフを保存しない。
- **P4 と #306 / #308 の両立**: ノードも辺も 1 つも削らない（P4）。降格したノードは debug 層・review_required で
  確定扱いせず、main 層にも置かない（#306 / #308）。validator の hard error の規則は変えない。component_graph の
  artifact は書き換えず（KO6）、降格は persist の時点で毎回決定論的に再計算する。

### 解析の縮退の可視化（2026-10-22・IK-0715）

A層 agent の LLM 呼び出しが打ち切り（`AGENT_LLM_WALL_TIMEOUT_SECONDS`）や提供元障害で失敗すると、ステージは
決定論の代替（`*_deterministic_fallback`）か空の成果（`*_failed`）に落ちて**成功として**終わり、run は
`completed` になる。完了判定は変えず、縮退の事実を 1 つの投影 `backend/core/analysis_degradation.py::
summarize_run_degradation(stage_outputs, *, artifacts=None) -> {status: ok|degraded|unchecked, facts, stages, details}`
にまとめ、教材行のチップ（`MaterialOut.analysis_degradation`）・グラフレビューのバナー
（`ComponentGraphResponse.analysis_degradation`）・G層 `material.analysis_llm_failed` がすべてこれを通す。
読む信号は agent が書くものだけ — artifact の `validation_issues[].rule_id`（表 `FALLBACK_RULE_KINDS`）/
`paper_skeleton.review_notes` の `Skeleton generation failed:` / `component_assembly` の `diagnostics.fallback_reason`
と `components[].maturity_source="deterministic_fallback"`（完了ペイロード `fallback: true` も）/
`skipped_reason ∈ {llm_call_failed, repair_failed}`（項目単位は一部欠落）/ `stage_outputs.llm_failures`。
打ち切りは U層に失敗行を残さない（壁時計の打ち切りは呼び出し側で投げる）ため、`llm_failures` だけでは
点かなかったのが IK-0715 の穴だった。上限・素材なしの `skipped_*` は参照の健全性（`core/coverage_facts.py`）が
報告するので含めない。完了時に orchestrator が in-memory の artifact から `stage_outputs.analysis_degradation`
を書き（新しいステージにはしない）、教材一覧はそのスナップショットを読む（無い旧 run は軽い信号だけで判定し、
見つからなければ `unchecked` = 行には出さない）。グラフレビューは採用 run の artifact から読み時に導く。
事実文に数字・例外文を書かず、件数は `details` にだけ置く。

### artifact の run 選択（2026-09-12 P0-8）

成果物は `document_analysis_artifacts`（1 run × 1 stage = 1 行・migration 079。旧 `stage_outputs._artifacts` blob は 079 が1回だけ移送）に保存され、読む側は `persistence.document_run_artifacts(document_id, *,
policy="adopted")`（1 document）か `resolve_artifact_runs(session, ids, *, policy)`（複数）を使う。
`adopted` = `documents.active_analysis_run_id` → 無ければ最新の completed。`latest`（status 無視）は
resume 判定・前回 run の options 継承（orchestrator / `routes/admin.py` の reanalyze 入口）専用。
`core/deliberation/refs.py::document_run_artifacts` は persistence への委譲。自前 SQL で
`stage_outputs` を読む経路の新設はガードレール `test_artifact_run_policy_guardrails.py` が禁止する。

- 起動: 教材アップロード（`POST /api/admin/materials/upload`）後、または `POST /api/admin/materials/{id}/document-pipeline/run` / `POST /api/admin/documents/{id}/reanalyze`。
- 進捗: `GET /api/admin/materials/{id}/document-pipeline/status`、`GET /api/admin/tasks/{task_id}`。
- 実行履歴は `document_analysis_runs`（`current_stage`, `stage_outputs`, `status`）。リビジョン機能で再解析候補を並存させ、`documents.active_analysis_run_id` でアクティブを切替（[データモデル](../architecture/data-model.md#パイプライン実行リビジョン)）。
- ステージ失敗時は `PipelineStageError` がどのステージで失敗したかを保持し、UI に返します。

### resume / restart / 単一ステージ実行

`run_document_pipeline()` は `start_stage`（restart）と `target_stage`（単一ステージの点検実行）を取り、
前回 run の artifact（`stage_outputs._artifacts`）の再利用可否を `should_use_artifact()` で決めます。

- **restart（`start_stage` 指定）** — `start_stage` より前のステージは artifact を再利用する。
  ただし artifact が**無い**ステージは hard error にせず live 実行で補完する。ステージは後から追加される
  （例: `figure_image_extraction` は 2026-07 追加）ため、hard error だと「新ステージが増えるたびに
  古い run が restart 不能になる」ため。補完は無音では行わず、`logger.warning` と
  `stage_outputs.resume.backfilled_stages`（補完したステージ名の配列）に残す。
- **単一ステージ実行（`target_stage` 指定）** — 必要な先行 artifact が欠けていれば
  `PipelineStageError`（挙動は不変）。DB は更新しない点検用の経路。
- **作り直しの中断からの再開（2026-12-12・IK-1446）** — restart の開始時に `stage_outputs[RESTART_KEY]`
  （`{start_stage, started_at}`）を残す。その run を resume するとき、`stale_stages_after_restart` が
  「作り直しの開始点以降のステージで、artifact の作成時刻（`persistence.get_run_artifact_times`）が開始時刻より前のもの」を
  再利用せず作り直す（`stale_stages_recomputed` に記録）。作り直した前段と作り直し前の後段が 1 つの run に混ざるのを防ぐ。
  印の無い run（是正前）は従来どおり。
- `_hook_*` フックは artifact ゲートを持たないため、restart の起点に関わらず毎回走る
  （ただし `target_stage` がフックより手前で止まる単一ステージ実行では到達しない）。
- **使用モデルの記録（M7）** — 実際に実行した LLM ステージ（`LLM_STAGE_NAMES`）だけ、解決済みモデル名を
  `stage_outputs._stage_models` に記録する。artifact を再利用したステージは前回の記録がそのまま残り、
  skip されたステージは記録しない。
  単一ステージ実行（`start_stage` と `target_stage` が同じ LLM ステージ）で run が終わったあとの記録は、`run_finished` を渡して
  completed のまま書く（以前は running に書き戻し、次の起動で取り残しとして failed に倒された — IK-1447）。
- **役割判定の窓判定とステージ内チェックポイント（2026-10-22・IK-0699 / IK-0710）** — rhetorical_role は同じ節の
  連続する本文ブロックを窓（既定 6 ブロック・本文 6000 字まで。`config["blocks_per_call"]` /
  `config["window_max_chars"]` > env `RHETORICAL_ROLE_BLOCKS_PER_CALL` / `RHETORICAL_ROLE_WINDOW_MAX_CHARS` >
  既定、`blocks_per_call` が 1 以下なら従来どおり 1 ブロック = 1 コール）にまとめて 1 コールで判定し、ブロック ID
  ごとの答えをブロックごとの `BlockRoleAnnotation`（出力の形は従来と同じ）に戻す。span のオフセットはブロックごとに
  サーバ側で解決する（IK-0331）。窓の答えに欠けた・検証に落ちたブロックは窓の修復 1 回の後に 1 ブロックの経路
  （従来の修復ループと全体 `unknown` の代替つき）で問い直し、ブロックを落とさない。回数は
  `summary_stats.llm_calls` / `windows` / `window_fallback_windows` / `window_fallback_blocks` に残る。
  窓を 1 つ終えるごとに agent の作業状態を `stage_outputs._stage_checkpoints.rhetorical_role` に書き
  （進捗の `stage_outputs.rhetorical_role` には載せない — タスクのポーリング応答に展開されるため）、**resume
  （`start_stage` なし）**では前回 run のその状態を agent に渡して、ブロックの指紋（ID + 本文 + 形式の版）と分野が
  一致する判定済みブロックを問い直さない（`summary_stats.resumed_blocks`。提供元障害で `unknown` になったブロックは
  引き継がず問い直す）。artifact は従来どおり完了時に 1 回だけ書き（KO6）、チェックポイントは完了時と、引き継がない
  run（restart・新規）の最初に外す。
- **主張の採否・式の意味づけの途中経過（2026-12-25・IK-1467）** — claim_qualification（span ごと）と equation_semantics
  （式ごと）も、同じ `stage_outputs._stage_checkpoints.<stage>` に 1 件終えるごとに検証済みの結果を書く。形式と照合の正本は
  `src/episteme_graph/agents/item_checkpoint.py`。照合のキーは**実際に送るメッセージ + 構造化した入力 + 式の画像**の内容ハッシュ
  なので、プロンプト・本文・隣接する式・分野のどれかが変わった項目は呼び直す。採った結果はもう一度検証に通す。LLM の失敗や修復の
  打ち切りで作った代替の記録は残さない（再開時に問い直す）。式の候補 ID は実行ごとに変わる乱数入りなので、照合と保存では置き換え、
  復元のとき今回の ID に戻す。切り抜き画像は保存せず作り直す。使った件数は `resumed_spans`（agent の `summary_stats` と段の
  payload）と `resumed_equations`（段の payload）に残す（`coverage.details` には入れない）。
  対象は**完了していない run の再開**だけで、`start_stage` の作り直しは run の途中経過を最初に空にし、完了した run の再解析は
  新しい run として全件呼ぶ。保存・読み出しの失敗では段を止めず、全件を呼ぶ。使用モデルは照合に含めない。

---

[← RAG チャットフロー](../backend/rag-chat.md) ｜ 次へ: [PDF 解析 Agent 詳細 →](agents.md)
