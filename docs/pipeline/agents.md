# PDF 解析 Agent 詳細

[← ドキュメント目次](../README.md) ｜ [← パイプライン概要](overview.md)

> **更新注記（2026-09-03）:** §1 のディレクトリ構成を「LLM agent と決定論 builder では
> 実ファイル構成が違う」実態に合わせて訂正。ApparatusSemanticsAgent に反復照合モード（#499）、
> FigureTableSemanticsAgent に mention クロスリンク、ClaimObjectBuilder に式由来 claim 合成を追記。
> §3 の共有モジュール表に `ref_resolution.py` / `cartridge_loader.py` / `cartridge_context.py` を追加。

各 Agent の役割・入出力・LLM/決定論の区別をまとめます。実装は `src/episteme_graph/agents/<agent_name>/`。

---

## 1. Agent ディレクトリの共通構造

実装ルール: Agent は `backend/` ではなく `src/episteme_graph/agents/<agent_name>/` に置きます。
公開インターフェースは `agent.py` の `run()` で、LLM SDK を `agent.py` から直接呼ばず
`llm_client.py` に分離します。**決定論 builder には `agent.py` / `run()` を持たず
`builder.py` の `build()` を公開するものがある**（`evidence_registry` /
`claim_object_builder`）ので、呼び出し側は agent ごとの実際のシグネチャに合わせます
（`symbol_registry` は `builder.py` に `run()` を持つ折衷型）。

**LLM-first の Agent**（`paper_skeleton` / `rhetorical_role` / `claim_qualification` /
`equation_semantics` / `apparatus_semantics` / `thesis_reconstruction` / `dsl_linking` /
`component_assembly` / `component_graph` / `narrative_annotator` / `contextual_explanation` /
`discuss_opening` / `landscape_placement`）は次のフルセットを持ちます。

```
<agent_name>/
  __init__.py
  agent.py            # Agent 本体クラス。run() が公開インターフェース
  cartridge_loader.py # CartridgeLoader（正本 agents/cartridge_loader.py の薄い再エクスポート）
  input_builder.py    # LLM 入力の構築
  prompt.py           # プロンプト定義
  llm_client.py       # LLM API 呼び出し（structured output）
  schema.py           # dataclass / Pydantic モデル
  validator.py        # 出力スキーマ検証
  repair.py           # validation 失敗時の再試行
  examples/           # サンプル入出力 JSON
```

**決定論的な builder**（`evidence_registry` / `claim_object_builder` / `symbol_registry` /
`derivation_chain` / `figure_table_semantics` / `course_mapping` / `blueprint`）は LLM を呼ばないため
`prompt.py` / `llm_client.py` / `repair.py` を持たず、`builder.py`（または `agent.py`）+ `schema.py`
を中心とした縮小構成です。各 Agent が実際に持つファイルは
`ls src/episteme_graph/agents/<agent_name>/` が正。

共通ルール:
1. **cartridge-aware** — active cartridge があれば語彙・検証に使う。無くても単独動作する（すべて Optional）。
   ※ **DSLLinkingAgent は現状 cartridge を参照しない**（`cartridge_loader.py` を持たず、プロンプト・validator とも cartridge 非依存）。本ルールの既知の例外で、着手するときは別途設計判断が要る。
2. **structured output** — LLM 出力は必ず JSON スキーマ検証し、失敗時は repair/retry。
3. **evidence-based** — 各フィールドに `reason` と `confidence`(0.0〜1.0)。
4. **情報を落とさない** — 不明は `unknown` / `deferred` で保持。
5. **maturity/review の最終確定禁止** — provisional に留める。

出力 dataclass は `to_dict()` で JSON シリアライズ可能。多くの Agent は `make_fallback(...)` を持ち、致命的でない失敗時にも検証 issue を付けた結果を返します。

---

## 2. 各 Agent

### DocumentStructureAgent（#216）— structure-first
`document_structure/agent.py`。PDF（または TEI-XML）から **ブロック・セクション・メタデータ**を復元。パーサ/レイアウト優先で意味解釈はしない。
- 入力: PDF bytes / TEI-XML（`source_kind="tex_archive"` の教材は agent を通さず
  `backend/core/document_pipeline/tex_archive.py::build_structure_from_tex_archive` が同じ
  `DocumentStructureResult` を組み立てる）。TeX 経路の数式では `\ensuremath{X}` を `X` に外す（入れ子も・
  `tex_archive._unwrap_ensuremath`）。引用の目印の直後に空白なしで次の文が続く原文（`\cite{…}.In`）は
  空白 1 字だけ補う（語は足さない。式の後ろの句点が原文に無い場合は補わない）（2026-10-16）
  題の脚注（`\title{…\footnote{…}}`）は題から外す（`tex_archive._clean_title`。本文の脚注は不変・既存の題は再取り込みまで変わらない。
  IK-1443）。節の見出しが 1 つも無い論文（レター形式）は、本文のブロックを見出しなしの 1 つの節に入れる（見出しのブロックは作らない。
  `tex_archive._attach_implicit_section`。節単位で入力を組む paper_skeleton・論文の順へ本文が届かなかった — IK-1444）（2026-12-12）
  `eqnarray` の番号の付かない行の `\label` は次に付く番号を指す（`align` 系は直前の参照先 — IK-1486）。著者の括弧の中に並ぶ式の参照には
  括弧を足さない（IK-1487）。式の直後の段落の頭に残った句読点は外して `raw.detached_equation_punctuation` に残す（IK-1488）。
  走り込み見出し（「Introduction.—The …」）は `paragraph_heading` + `run_in` の見出しブロックに分け、節は作らない（IK-1492）（2026-12-26）
  GROBID 経路の式番号の割れ残りだけの段落（「(79)」「(101」）は `unknown` + `raw.equation_number_fragment` で残し、本文に数えない（IK-1489）
  寸法の代入（`\baselineskip = 24pt`）・本文中のマクロ定義・図環境の外の画像命令は値ごと外し、位置指定つきの図の別名は開き、箱で組んだ
  記号は標準の命令へ寄せ、最初の節より前の手組みの表紙は前付け（`raw.front_matter`）にする（IK-1463）。「et al.」の直後の引用は `[ref]` だけを
  置く（IK-1464）（2026-12-25）
- 出力: `DocumentStructureResult`（blocks, sections, metadata）
- 設計上は「曖昧なブロックのみ LLM 補助」だが**その補助は未実装**で、実態は完全に決定論的
  （`_PIPELINE_STEPS` の宣言も `llm_kind="none"`。orchestrator の当該行のコメントが正）。
  型付けはフォント比・太字・中央寄せ・数式記号密度などのルール判定（`classifier.py`）で、
  判断できないものは `unknown` に落とす。

### EvidenceRegistryBuilder（#237）— 決定論
`evidence_registry/builder.py`。PDF **原文由来の evidence** を一元管理。`evidence_id → evidence_text`（ソース位置つき）のインデックスを作り、重複排除。
- 出力: `EvidenceRegistryResult`。以降の claim/equation はここを `source_evidence_ids` で参照。

### PaperSkeletonAgent（#217）— LLM-first
`paper_skeleton/agent.py`。論文の backbone（headline claim, 問題設定, 核となる関係, 結論, セクション役割）を仮説化。
- 入力: `DocumentStructureResult`
- 出力: `PaperSkeletonResult`

### RhetoricalRoleAgent（#218）— LLM-first
`rhetorical_role/agent.py`。chunk/span の論理役割（assumption / derivation / result など）をブロック単位で判定。
- 入力: DocumentStructure + PaperSkeleton
- 出力: `RhetoricalRoleResult`
- `span_id` は LLM に出させず、本文で位置を確かめた後にシステムが `span_{char_start:05d}_{char_end:05d}_{block_id}`
  と振る（`repair.system_span_id`。論文内で一意・同じ本文と範囲なら再実行でも同じ。IK-1178, 2026-11-07）。
- 直前の文脈ブロックが同じ小節の式ブロックで、かつ本文が続き語（小文字始まり・where / which / i.e. / This is because / In the second line …、
  `input_builder.starts_as_continuation`）で始まるときだけ、その式を `preceding_equation`
  （block_id / label / TeX 由来のみ本文）として材料に足す（話題の変わった段落には渡さない — IK-0714 精密化, 2026-10-17）。
  前後の文脈ブロックが別の節のものなら見出しを「(from the previous/next section, not part of this section)」にする（`prev_text_other_section` / `next_text_other_section`）。
  span の境界は数式（`$…$` / `\(…\)` / `\[…\]`）の内側に置かない — 内側に落ちた境界は
  `repair.snap_span_out_of_math` が数式の外へ出し `offset_correction="math_boundary"` を記録する。
  共有の文分割器 `agents/sentence_split.py` も数式の内側の句点では切らない（2026-10-16）
- 対象ブロック（6,000 字 = 窓の字数の予算 `window.DEFAULT_WINDOW_MAX_CHARS` と同じ。旧 1,800 字では後ろの文が一度も判定されなかった — IK-1491）・前後の文脈（280 字）は `agents/text_truncation.py::truncate_text`（文境界 → 語境界・`$…$` の外・切った側に「…」）で切り、対象を切ったブロックは coverage `details.truncated_blocks`（`reason=block_text_over_char_limit`）に残す（IK-0808, 2026-10-17）。切った印「…」は `RoleLLMInput.block_text_truncated` で見分けて span に入れない（IK-1491）
- span は脚注の印「（脚注: …）」の境目で分け、印そのものは span に入れない（`repair.split_spans_at_footnotes`・`offset_correction="footnote_boundary"`・
  脚注の部分は `reason` に `footnote_text`。ブロックの本文は変えない — IK-1490, 2026-12-26）

### ClaimQualificationAgent（#219, #317）— LLM-first
`claim_qualification/agent.py`。役割付き span の **採否・区分（paper_core/supporting/background）・粒度**を判定し、**atomic rewrite**（1 claim = 1 最小命題への再構成）を実施。
- 出力: `ClaimQualificationResult`。`QualifiedSpanRecord.atomic_claims`（text / normalized_text / claim_type_candidate / atomicity / status / source_span_id / evidence_quote / qualification_reason / confidence）。
- 識別子（span_id / block_id / section_id / atomic の source_span_id）は LLM の出力スキーマに置かず、入力の値を使う
  （`repair._parse_record`。2026-11-07・利用者の規則「変わってはならない ID は LLM に写させない」）。
- atomic 化できない箇所は `atomicity="non_atomic"` / `status="review_required"` で保持。
- 役割判定が reject 候補にし、役割が主張になり得ない語彙（`schema.NON_CLAIMABLE_ROLE_LABELS` = section_meta / meta_discourse / citation_context）だけの span は LLM を呼ばず `status="rejected"` / `qualification_reason="reject_candidate_from_rhetorical_role"`（confidence は役割判定の値）で記録し、`summary_stats.skipped_reject_candidates` と coverage `details.skipped_reject_candidates` に残す。先行研究（`prior_work`）は reject 候補にしない — rhetorical_role が reject 印を外し、採否判定の母集合に残す（IK-0803, 2026-10-17）。役割判定で reject=True だった span が採否判定の入力で False になるのは prior_work を含む span だけで、印は artifact を経て保たれる（`background_general` を含む reject 候補は主張を含み得るので LLM に回る。回帰 `test_reject_flag_flow_x1.py`）。
- 先頭の代名詞・指示語の検査（`context_lint.py`）は `normalized_text`（空なら `text`）を見て、1 回だけ聞き直す。聞き直しの要求に載せるのも同じ欄。形式主語の it（It can be argued that / It is possible to / It follows that など。語は閉じた一覧）は照応に数えない（IK-1485）
- 先頭の接続詞の禁止語彙は `schema.ATOMIC_CLAIM_LEADING_CONNECTOR_WORDS` が唯一の正本で、prompt と違反メッセージ（修復要求）はこれを全列挙する（部分列挙を書かない）。
- 因果の span「Because X, Y」は接続詞を剥がして X を `qualification_reason` に移さない（主張の内容を落とす）。主語から始まる 1 関係主張（「Y because X」）に言い直し（X 単独の主張を足してよい）、言い直せなければ `non_atomic` / `review_required` で保持する（2026-10-16）。
- 原文ブロック（`source_block_text`・1,800 字）は先頭で語の途中に切らず、対象 span を切らずに含む窓を `text_truncation.excerpt_around` で作って両端に「…」を付け、coverage `details.truncated_blocks`（`reason=source_block_over_char_limit`）に残す（IK-0808, 2026-10-17）。
- 式の導入文・続き文には隣接式 `adjacent_equations`（同じ小節の直前・直後の式ブロック 1 つずつ・ラベルと印字番号付き・式本文は TeX 由来のみで PDF 由来は印だけ）を添える。前はブロック先頭の span で本文が続き語か直前の式の名指し（「The last factor」）で始まるとき（判定の正本は rhetorical_role `refers_to_preceding_equation`）、後はブロック末尾の span で本文が文末記号で閉じていないとき（`ends_as_equation_intro`）だけ。prompt は「隣接式を参照先として採否を判断・式そのものは主張にしない」。LLM 呼び出し数は不変（IK-0714, 2026-10-17）。

- 役割が `unknown` だけの reject 候補で、数式も語も含まない span（式番号「(54)」・組版の残り「= 24pt」）も LLM を呼ばず `reason=reject_candidate_without_words` で同じ 2 箇所に残す（`schema.deterministic_reject_reason`）。箇条書きの項目・式の導入文・指示語で始まる span は、採択されて原子主張を生むことが多いので落とさない。`status="rejected"` の区分軸（claim_tier / granularity / evidence_adequacy / reviewability）の語彙外の値は修復に回さず慎重側の値に置き、元の値を `qualification.llm_out_of_vocab` に残す（採択・保留は従来どおり修復）（IK-1459, 2026-12-25）。

### EquationSemanticsAgent（#220）— LLM-first
`equation_semantics/agent.py`。数式ブロックの意味役割（equation_type、定義/使用シンボル、仮定、入出力式）を復元。`to_equations_export()` で `equations.json` 化。受理判定は `EquationAcceptanceGate`。
- 出力: `EquationSemanticsResult`（EquationRecord のリスト）
- LLM 入力に近傍の式の一覧 `neighbor_equations: [{equation_id, label, latex_head}]`（同一節優先・上限 12・
  文書順。PDF 由来の式は `latex_head=None`）を渡し、`input/output_equation_ids` はこの一覧の ID に限る。
  一覧外の ID は validator `restrict_io_links_to_neighbors` が外し、warning と review flag
  `io_id_not_in_neighbor_equations` に残す。ラベルの無い式は `label: `（空）で渡す（2026-10-16）
- display / inline の両経路で、式のブロックと同じ節の直前・直後の本文ブロックの役割付き span を `candidate_text_spans: [{handle, span_id, block_id, text, role_labels}]` として持ち、LLM には handle（`S1`..`Sn`）・本文・役割だけを見せる。LLM は `linked_text_spans` に handle を返し、validator `restrict_linked_spans_to_candidates` が handle → span_id / block_id に引き直す（2026-11-07・利用者の規則。span_id を LLM に写させない）。一覧に無い handle・handle の無い項目は外し、落とした数と handle を warning と review flag `linked_span_not_in_candidates` に残す。TeX 式の指示は出力欄の無い「式テキストにそのまま使え」をやめ「原文の TeX として読む」に改めた。文脈ブロックの切り詰めは coverage `details.truncated_blocks`（`reason=context_block_over_char_limit`）（IK-0809 / IK-0808, 2026-10-17）
- 生成要約（`semantics.summary`）に内部 ID（`tex_b80` 等）を書かない指示を prompt に 1 文。validator `scrub_internal_ids_from_summary` が残った ID を外し warning と review flag `internal_id_in_summary` に残す（A層の正本 `agents/internal_id_text.py`。contextual_explanation の input_builder も散文の材料から同じ関数で外す。表示側 `display_projection.INTERNAL_ID_TOKEN_RE` が A層の語彙を覆うことはガードレールで固定）（IK-0819, 2026-10-17）
- `EquationRecord` は「PDF 原文由来（`source_extraction`）」と「文脈補完で復元した部分
  （`reconstruction`）」を分離して保持する（混同禁止）
- `reconstruction.status` の語彙の正本は `schema.RECONSTRUCTION_STATUSES`（`none` /
  `inferred_from_context` / `reconstructed_from_neighbors` / `manually_supplied`）。`none` は
  正式な値で validator も受ける。経路で変わるのは選ぶ値だけ — TeX 原文がある式
  （`source_is_trusted`）は復元しないので `none`、PDF 由来の式は復元必須なので `none` を選ばない
  （validator `missing_mandatory_reconstruction`）。プロンプトの許容値の行と出力スキーマの例も
  この語彙に揃える（2026-10-16 まで経路を問わず「exclude 'none'」と書き、TeX 方針と矛盾していた）
- 復元しようのない PDF 式（項が図だけ等）は、`none`・latex / plain_text なし・`unknown`・確度 0.3 以下・理由ありの形
  （`schema.is_declared_unreconstructable`）なら修復に回さず warning `equation_not_reconstructable` で受け、理由を
  `reconstruction.review_reason` に残す。理由の無い `none` は従来どおり誤り（IK-1457, 2026-12-25）
- 補助欄（`secondary_types` / `linked_text_spans[].relation` / `defined_symbols[].definition_status` / `review_flags`）の
  語彙外の値は修復に回さず外し（関係は `unspecified`・定義の状態は `unknown`）、元の値を
  `source_location.llm_out_of_vocab` と warning `llm_out_of_vocab_value_dropped` に残す。主の欄は従来どおり修復（IK-1457）
- 関係命令の語彙の正本は `schema.LATEX_RELATION_COMMANDS`（受理判定と inline 候補の分割が共有。受理判定は矢印等を足す）（IK-1458）
- **条件付き vision**: PDF の数式テキスト層は inline / display を問わず信用しないため、
  `source_is_trusted` でない候補だけ `image_extractor.py` が該当領域を切り出して画像を添付し、
  「画像を LaTeX 復元の一次ソースとせよ」と指示する。画像が取れなければ捏造せず
  `needs_reconstruction` のまま理由付きで残す。M層のモデル選択上は **text ステージ**扱い
  （`_PIPELINE_STEPS` の `vision_optional=True`。`VISION_STAGE_NAMES` には入らない）
- **inline 式候補**（`input_builder._scan_inline_block`）: TeX 経路の本文は `$…$` / `\(…\)` の原文境界で切り出し `tex_source`（再構成なし・文脈は伏せず `[INLINE_MATH_TARGET]` で位置を示す）、PDF 経路だけが正規表現で拾い `inline_pdf_text_layer`（小数点・べきの途中で切らない）。2026-10-16 まで TeX 本文も PDF 向け正規表現で切り直し、添字・小数の途中で切れた断片を再構成に回していた
- 値の代入・パラメータ指定・閾値（`z=0` / `a=5` / `M>10^{12}M_\odot` / `0<z<1`、`classify_inline_relation`）は式候補にせず、coverage の `details.excluded_inline`（`reason=value_specification`）に残す。母集合には数えない（値の言及は後段の DSL・部品グラフ・二層説明に偽の依存を作り、LLM 呼び出しも増やす）
- 値の判定は、字間の命令（`\,` / `\!`）・誤差（`\pm`）・分数・角度・値の列挙や範囲（`n=\{1,2\}` / `k=1,...,N`）・符号だけの辺・同じ記号に添字を付けただけの代入（`\phi=\phi_o`）も値と読む。べき等・共役（`P^2=P` / `A=A^\dagger`）と注の中の定義は候補に残す（IK-1496）
- 同じ `excluded_inline` に、表の本体のセル（`table_body`）と、TeX 経路で同じ段落に同じ式がもう一度出たもの（`repeated_in_block`）も残す。段落が違う出現と PDF 経路の断片はまとめない（IK-1474）
- 括弧・句読点だけの式ブロック（式番号の閉じ括弧の割れ残り）は `needs_merge` の候補として残し、LLM に回さず近傍の式一覧にも出さない。演算子や番号が残る断片は、本文から復元できることがあるので回す（IK-1474）
- TeX 経路では本文の括弧つきの数を印字番号と読まず、`\in` / `\subset` 等も関係として受け、`\hbox{…}` の中の括弧は対応の検査に数えない（IK-1475）

### ClaimObjectBuilder（#237, #317）— 決定論
`claim_object_builder/builder.py`。ClaimQualification の atomic 候補 + EvidenceRegistry から **最終 claims.json** を組立。atomic rewrite はせず、変換・リンク・検証に責務を限定。`source_evidence_ids` を付与し atomicity を検証。**最終 claim_id の真実の源**（ID 正規化の基準）。
採否が `granularity="too_narrow"`（単独では一文にならない）とした span は、採否が文脈から補った文 `edit_suggestions.normalized_text_hint` を主張の本文にする。
原文ではないので `qualification_reason` に元の span を残し、`support_status` は `partially_source_backed` 止まり・根拠の参照は変えない。補った文が無い・代名詞で
始まる・二文以上のときは断片のまま `split_required` / `review_required` で保持する。`good` の span の hint は使わない（IK-1484）。
claim 種別の語彙 `schema.CLAIM_TYPE_ONTOLOGY` は、claim_qualification のプロンプトが許す
`CORE_CLAIM_TYPE_FALLBACKS` を全て受ける（`relation` / `correction` / `uncertainty` / `diagnostic_claim` は
2026-10-17 に追加。いずれも正本 `backend/core/schema.py::CLAIM_TYPES` に在り、語彙外は `unknown` に丸まる）。

同ディレクトリの `equation_claim_synthesis.py`（決定論・非 LLM）は、**散文としては書かれていないが
数式構造が語っている主張**を atomic claim に起こす。orchestrator の
`_hook_equation_claim_synthesis`（`derivation_chain` の直後）から呼ばれ、`synth_claim_*` の ID を持つ
claim を作る。
- claim 種別は domain-neutral（`definition_claim` / `dependency_claim` / `equation_system_claim` /
  `derivation_claim` / `constraint_claim` / `result_claim`）。
- `support_status` は原文散文の裏付けが無いので `source_backed` にはせず、
  `equation_backed` / `derived_from_linked_artifacts` / `review_required` に留める。
- 生成文に埋め込む記号は `_math()` が `$...$` で囲む（記号は生 LaTeX（`\mathbf{k}` 等）なので、
  裸で文に混ぜると描画できないため。冪等 — 既に `$x$` / `\(x\)` の形なら二重にしない。
  `concepts` 側は素の記号のまま＝区切りを付けるのは散文だけ）。
- **これらの合成 claim は `theory_claims` に永続化されない**（artifact のみ。→
  [パイプライン概要 §3](overview.md#3-データの依存関係抜粋)）。
- system-level の合成 claim が記号（消去 + 保持）を `MAX_SYMBOLS_PER_ATOMIC_SYSTEM_CLAIM`（6）より多く、
  または本文が 300 字より長く束ねるときは `split_required` / `is_atomic=False` / `review_required` +
  `review_reasons=["non_atomic_system_claim"]` に落とす（根拠件数では判定しない — IK-0798）。

採否の段が「分割不要」と明示した span（`granularity="good"` かつ `should_split=false`）は、文が 2 つ以上ある場合を除き
決定論分割に掛けず一つの命題として扱う（IK-1461）。決定論分割（LLM の atomic 候補が無いときの review suggestion）は、助動詞の直後（`can therefore`）・
節頭以外の接続副詞・述語の出ていない関係節の内側（`where A and B are …`）では切らず、動詞の無い断片は
接続語ごと戻して連結する。2 つに割れなければ子主張を作らない（IK-0797）。

### SymbolRegistryBuilder（#355）— 決定論
`symbol_registry/builder.py`。数式記号の定義・表記ゆれ・スコープを一元管理。LaTeX 正規化（`\mathrm` 除去、`\beta`→`β`、数式の大文字小文字は保持）+ カートリッジ aliases で重複排除、再定義検出。
- 出力: `SymbolRegistryResult`

#### 式どうしのつながりの正規化（EquationLinkNormalizer）
`symbol_registry/link_normalizer.py`（#432）。`symbol_registry` の段で、式の登録簿の `input_equation_ids` /
`output_equation_ids` を構造の手掛かりだけから作り直す決定論の処理（分野の語は使わない）。結んだ入力ごとに出所
`link_provenance` を持つ: `derivation_step`（上流の AI が宣言し、登録簿の式に解決できる入力）/ `shared_symbol`
（D が定義する記号を U が使う → D→U）/ `textual_reference`（U の本文が R の番号を参照する → R→U）。解決できない ID と
自己ループは落とし、入力の無い結果・関係式には `link_status`（`axiomatic` / `external_reference` / `unresolved`）を付ける。

`shared_symbol` は字面の一致だけで結ばず、次の規則で絞る（2026-12-05 改訂）。

1. **文書の順**: 定義する式は、使う式より文書の順で前にあるもの、または同じブロックの中にあるもの（「…, where X = …」）だけ。
   順は `source_location.block_id` の番号列（`tex_b30` → (30,)、`blk_003_0012` → (3,12)）で、同じ形の番号を持つ式が
   文書の式の過半のときだけ使う。同じブロックの中の前後は候補の `span_start`。順の取れない式は `shared_symbol` で結ばない。
2. **直前の定義 1 つ**: 同じ記号を定義する式が複数あれば、使う式から見て直前の定義だけを採る（再定義・別物の同名記号）。
3. **値の設定は定義に使わない**: 右辺が数値（の並び・±・単位）だけで左辺に演算の無い式（`a = 5`）は、同じ字面の一般の
   記号の定義として結ばない（宣言された入力としては残る）。
4. **共有の基礎**: 1〜3 のあとで `shared_symbol` の候補として `SHARED_FOUNDATION_MIN_CONSUMERS`（4）本以上の式に付く定義は、
   その式にほかの入力があるときだけ入力にしない（基礎しか上流に無い式では唯一の入力なので残す）。値と考え方は理論モジュール層の
   同名の定数とそろえてある。
5. **宣言どうしの 2 本循環**: 互いを入力にする上流の宣言の組は 1 本を落とす。記号の定義の向きと合う方を残し、決まらなければ
   文書の順で前 → 後を残す。落とした宣言は次回の正規化で宣言として戻し、同じ判断をする。
6. **冪等**: `link_status` か `link_provenance` を持つ式（正規化済み）は、出所に `derivation_step` を持つ入力（と出所の記録が
   無い入力）だけを宣言として扱い、`shared_symbol` / `textual_reference` だけの入力は捨てて計算し直す。正規化済みの式の
   `output_equation_ids` は相手の入力の写しなので宣言として読まない。出所も状態も無い古い成果は、従来どおり入力・出力の両方を
   宣言として扱う。

外した入力は捨てず、`EquationSemantics.withheld_input_links`（`{入力の式ID: [理由]}`・理由の語彙は
`equation_semantics/schema.py::WITHHELD_LINK_REASONS` = `shared_foundation` / `declared_cycle`）に残す。`asdict` /
`_record_from_dict` / `to_equations_export` の往復で落ちない。正規化の要約には `withheld_counts` / `shared_symbol_skipped` /
`document_order_available` が付く（既存キーは不変）。上流の宣言（`derivation_step`）の中身は変えない。

経緯: 旧規則は「定義する式 → 使う式」を文書全体で全部結び、ほぼ全論文で手順の入力に無関係な式・逆向き・循環を作っていた。
保存済みの成果に掛け直すと旧い `shared_symbol` の入力が宣言に化けた（再点検の記録は
[再現性レビュー §8](../architecture/knowledge_reproduction_review_2026-09-19.md)・IK-1350 / IK-1351）。残る限界
（付録で導く論文の向き・循環を切る側・GROBID 経路の順）は IK-1352。

### DerivationChainAgent（#237）— 決定論
`derivation_chain/agent.py`。EquationSemantics のリンク（上の正規化を通った入力・出力）から **式間導出チェーン**を構築（leaf-first 後方走査）。任意で claim チェーンも。
- 出力: `DerivationChainResult`（steps, operations, claims）
- step ⇄ claim 参照（`required_claim_ids`）は本 agent の実行時点では未確定（式由来の合成 claim は
  本 agent より後に生まれるため結べない）。合成フックが実行後に結び直し（出力式 ∪ 入力式）、
  未解決参照を掃除して `derivation_chain` artifact を再保存する
  → [DSL と理論操作グラフ](theory-graph.md)「step ⇄ claim 参照のバックフィル契約」。

### FigureTableSemanticsAgent（#237）— caption-first
`figure_table_semantics/agent.py`。図表の意味を caption 優先で復元。
- 出力: `FigureTableSemanticsResult`（`FigureRecord` / `TableRecord`）
- **LLM enricher は任意で、現状は未配線**（`_PIPELINE_STEPS` の宣言も `llm_kind="none"` = 決定論）
- **mention クロスリンク**（`crosslink.py`、決定論・非 LLM）: caption block は claim スパンにならない
  （rhetorical_role の対象は `body_paragraph` のみ）ので caption 経由のリンクは常に空振りする。
  そこで本文中の `Fig. N` / `Figure N` / `図N` / `Table N` 等の参照メンションを文書順に走査し、
  メンションを含む block の `block_id` で claim 索引を引いて `FigureRecord.linked_claim_ids` /
  `TableRecord.linked_claim_ids` に足す。GROBID 由来テキストで頻出する番号内部のスペース揺れ
  （`Fig. 3 .3`）も吸収する。
- **claim ⇄ 図・表リンクの正本はこの `linked_claim_ids` の一箇所**で、claim 側の `figure_ids` は
  artifact の冪等性のため意図的に populate しない
  （→ [図⇄概念構造の接続 設計書](../features/figure_concept_linking_design.md)）

### ApparatusSemanticsAgent（L層）— vision LLM・オプトイン
`apparatus_semantics/agent.py`。図画像（`document_figures` + MinIO `figure-images`）から
装置・パーツ候補を抽出する vision LLM agent（正本:
[画像パイプライン + L層 設計書](../features/image_pipeline_knowledge_library_design.md) §5）。
`figure_table_semantics` 直後に実行されるが、**アップロード時の `analyze_images`
チェックボックスがオン（既定 off）のときのみ**動く。off の run は
`{"skipped_by_option": true}` を `stage_outputs` に正直に記録する。
- 入力: 画像 + caption + 近傍本文（`figure_context.py` の決定論的収集）+ 図中ラベル
  （`document_figures.inner_labels`、migration 051）+ 略語辞書 + L層ライブラリ**凍結版**の
  retrieval 候補（0 件でも単独動作 — `match_status ∈ {novel, unknown}` に縮退）
- 出力: `ApparatusSemanticsResult`（`apparatus_records`: 装置同定候補・parts・connections。
  #496 以降は図の分類 `suggested_mode` / `analysis_profile` も同一 vision コールで出力）
- **label_ref grounding**: `ApparatusPart.label_ref`（図中ラベルへの参照）は validator が
  `inner_labels` 実在を hard error 検査し、`bbox` / `expanded_name` は **LLM 出力からは
  取らず** `agent.py::_attach_label_grounding` が label_ref → inner_labels / abbreviations の
  突合で決定論的に付与する
- **review_required 徹底**: 全出力は常に `review_status='review_required'` 系で、
  `source_backed` を自動付与しない（確定は人間のみ）。role は本文からの verbatim quote で
  裏付け、根拠のない役割は書かせない。2 回修復失敗した図も `match_status='unknown'` /
  `confidence=0.0` の 1 レコードとして保持（P4）
- **反復照合モードが既定**（#499、`iterative.py::IterativeFigureAnalyzer`。正本:
  [反証型反復パイプライン](../features/contextual_figure_analysis_iterative_verification.md)）。
  one-shot ではなく **文脈仮説 → 独立画像観察 → 照合 → ギャップ駆動再スキャン → 決定論的収束判定**
  の状態機械で動く。①仮説はテキストのみ（画像を見せない）②観察は画像 + inner_labels のみ
  （**caption・近傍本文を渡さない** = 確証バイアスの遮断）③照合は画像を渡さないテキスト統合で、
  parts は観察根拠（`observation_refs` / `label_ref`）必須（validator の hard error。
  「文章にあるから画像で発見した」を構造的に禁止）。非収束時も `review_questions` /
  `unresolved_conflicts` を残して人間へ引き継ぐ。
  切替は `APPARATUS_ANALYSIS_MODE`（既定 `iterative`、`one_shot` で旧方式）、
  試行回数は `APPARATUS_VERIFY_MAX_ITERATIONS`（既定 3）/ 教員指示付き再解析（同期 API）は
  `APPARATUS_REANALYZE_MAX_ITERATIONS`（既定 1）
- 上限: `APPARATUS_MAX_IMAGES_PER_DOCUMENT`（既定 20）/ `APPARATUS_MAX_CALLS_PER_DAY`
  （既定 30。vision 呼び出し数の意味で、orchestrator が日次残数を反復エンジンの予算として渡す）。
  超過分は `skipped_by_limit` で保持しステージは正常完了。
  周辺本文の収集上限は `APPARATUS_CONTEXT_MAX_ITEMS`（既定 12）/ `APPARATUS_CONTEXT_MAX_CHARS`
  （既定 6000）、ライブラリ retrieval 候補数は `APPARATUS_RETRIEVAL_TOP_K`（既定 5）、
  例示画像の few-shot 添付 `APPARATUS_FEWSHOT_IMAGES` は既定 off
- vision 呼び出しは `core/llm.py` の `generate_structured_with_images()`（v1 は OpenAI 経路のみ）。
  装置候補は ComponentAssembly 経由で `status='candidate'` の theory_components になるが、
  **TheoryOperationGraph には組み込まない**（式 backing が無いため）

### ThesisReconstructionAgent（#221）— LLM-first
`thesis_reconstruction/agent.py`。中心命題（headline thesis）と支持構造（supporting claims）を再構成。
- 入力: PaperSkeleton + ClaimQualification + EquationSemantics（+ claim objects）
- 出力: `ThesisReconstructionResult`
- 入力の式（`major_equations`・上限 16）は先頭切り捨てではなく `agents/equation_selection.py` の正本規則で選ぶ（主張が参照する式 → 結果系の節・結果の式 → 残りを節単位の層化。coverage に選び方と取りこぼした節。2026-10-16・IK-0722）。
- プロンプトの Output Schema は support_structure の各要素の形（`SupportEntry` の 6 項目）を全節に示す（`test_prompt_contract.py` が validator と突き合わせる。2026-10-16・IK-0725）。

### DSLLinkingAgent（#222）— LLM-first
`dsl_linking/agent.py`。Claim/Equation/Thesis を **DSL グラフ**（predicate 付きノード・エッジ）に接続。`DSLGraphCleanup` で整形。
- 出力: `DSLLinkingResult`（nodes, edges with predicate, source_ids）
- 入力の式（上限 24）も `equation_selection.py` で選ぶ（thesis・主張が参照する式を優先。2026-10-16・IK-0722）。
- `accepted_claims` は claim object を母集合に組み、ID を claim object の `claim_id` 一系統に揃える。原子化された親（atomic な子を持つ親）は子に置き換え、親は子が無いときだけ渡す。全行に `atomicity` / `is_atomic` を明示し、thesis_nodes の `claim_ids` も同じ名前空間に揃えて親を子へ展開する（IK-0807, 2026-10-17。component_assembly も同じ規則 — IK-1462）。
- atomic な子を持たない親の、非 atomic な子（機械分割の断片）は行にしない（親の `split_suggestions` に残る。IK-1461）。上限は thesis が参照しない主張にだけ掛かり（env `DSL_LINKING_MAX_CLAIMS`・既定 48・0 = 上限なし・節単位の層化）、渡さなかった主張は stage の `coverage` に出る（IK-1460）。

### ComponentAssemblyAgent（#223）— LLM-first + cartridge-aware
`component_assembly/agent.py`。claims/equations/thesis/DSL から **再利用可能コンポーネント**を生成（粒度のリファイン、決定論的フォールバックあり）。
- 出力: `ComponentAssemblyResult`
- `thesis_nodes[].claim_ids` は `accepted_claims` と同じ atomic な子の ID に展開する。atomic な子の無い主張は `non_atomic_claim_ids` に分け、根拠に引かせない（IK-1462）。
- 入力の採択主張（`accepted_claims`、上限は thesis が参照しない主張にだけ掛かり env `COMPONENT_ASSEMBLY_MAX_CLAIMS`・既定 48・0 = 上限なし）は節ごとに層化して選ぶ（`claim_selection.select_claim_rows(...,
  section_key_of=)` → `stratified_sampling.select_indices`。各節に最低 1 枠・残りは節の大きさに比例・節内は重要度順）。
  結果の節の paper_core 主張が枠を埋めて定式化・モデルの節が 0 件になる偏りの是正（2026-10-17・頭脳 W1 seq 3283）。
- 入力の式・DSL ノード・DSL エッジの上限は env `COMPONENT_ASSEMBLY_MAX_EQUATIONS`（24）/ `COMPONENT_ASSEMBLY_MAX_DSL_NODES`（48）/
  `COMPONENT_ASSEMBLY_MAX_DSL_EDGES`（64）で、0 = 上限なし。先頭切り捨てではなく節単位の層化で配る（DSL の節は根拠の主張・式の節）。
  中心命題・DSL が指す式と、載せたエッジの両端のノードは必ず載せる。渡さなかった分は
  `diagnostics.component_assembly_material_coverage` に種別ごとの coverage 形式で残す（IK-1469）。
- 入力の文字数上限はコード定数 `input_builder.MAX_INPUT_CHARS`（200,000 字・indent=2 の JSON）。超えたときは
  プロンプトに出す `available_claims` だけを間引き（accepted_claims と重複する行 → 非 atomic 行 → 節で層化した
  部分集合の順）、`available_claims` 本体は ID の許可リストとして全件のまま。間引いた事実は
  `llm_input.input_coverage`（coverage_report 形式）→ `diagnostics.component_assembly_input_coverage` に残す。
- **ComponentRefiner の分割規約（IK-0728 / IK-0755 / IK-0792, 2026-10-17）**:
  - 同じ (operation, 入力式集合, 出力式集合) の導出 step は 1 つの親の子にしかならない。持ち主は
    `_assign_step_owners`（導出チェーンの直結 → 共有する式の数 → 組立順）で決め、式を共有するだけの他の親には
    複製しない。
  - `unknown_specific_operation`（演算の型を特定できなかった step）は `transform` 等と同じ汎用扱いで、自分の子を
    作らず近い子の internal_flow に畳む（「Unknown specific operation: …」を name に出さない）。
  - 子の `summary` / `teaching_takeaway` は親（LLM が生成言語で書いた文）をそのまま保つ。分割の由来の機械文
    （「… isolated as a reusable … (#324)」「covers N equation step(s)」）は `reason` にだけ残す。
  - 振り分けの再判定理由は「low-confidence …」の定型文ではなく、実際に落ちた判定（`review flags: missing_label` /
    `review_status is teacher_review_required` / `confidence below 0.8` 等）を列挙する（`_rejudge_reason`）。
  - 式を持たない結果・診断・限界の部品（ClaimBundle / Diagnostic / Uncertainty）は分割の対象外で、そのまま残る。
    ComponentGraph の入力上限（`max_components` 32）は元の親ごとに round-robin で選び
    （`component_graph.input_builder.select_components_within_limit`）、後半の親が子の列に押し出されて辺候補から
    消える（IK-0765）ことを防ぐ。入り切らなかった部品は `last_component_coverage` に残る。
  - `chain_type="system_level"` の step は、部品が導出 ID で明示的に指したときだけその部品の操作に数える。式の共有では
    結び付けない。隣り合う子の依存の向きは式のつながりに従い、分からなければ並び順のまま。責務分割の子は同じ式を
    入力と出力の両方に書かない（IK-1478）。
  - 振り分けの LLM には主張の全文・確度と全式の要約を渡す（`routing_claims` / `routing_equations`。組み立ての
    プロンプトには載せない。IK-1479）。
- `available_derivation_ids` は重複のない chain の ID だけ（IK-1476）。LLM が付けた `concepts` / `prerequisite_concepts` は、
  決定論で拾った名前の後ろに残す（記号は従来どおり除く。IK-1477）。
- `available_equations` のうち詳細な `equations` に載らない行には、ラベル・LaTeX の頭・短い要約を添える。導出は
  `available_derivations` に型と各 step の「入力 -> 出力 (操作)」を渡す（主張の並びは 1 行）。予算で `available_claims` が空に
  なったときは欄ごと出さず、`accepted_claims` の `claim_id` を使うよう書く（IK-1498 / IK-1499）。
- 振り分けの `suggested_responsibility` は、式の役割に合う子が 1 つならその責務、無ければ analyzer の候補。analyzer の割り当てで
  `application` は最後に回る（IK-1500）。

### ComponentGraphAgent（#266, #302）— 決定論 + LLM エッジ
`component_graph/agent.py` + `normalizer.py`。DerivationChain から **理論操作グラフ（TheoryOperationGraph）** を構築。ノード生成は決定論的、エッジ推論に LLM。詳細は [DSL と理論操作グラフ](theory-graph.md)。
- 入力: `components` / `dsl` / `derivations` / `claims`（`orchestrator._component_graph_claims` が
  EvidenceRegistry から `evidence_text` を解決して enrich 済み）/ `evidence_snippets`
- 出力: `ComponentGraphResult`（2 層 + debug 層: main / equation_detail / debug、ソースバッキング状態つき）
- 辺の修復（repair）は辺の出力で直せる検証種別（`repair.EDGE_REPAIRABLE_RULE_IDS` = 端点不在・自己ループ・
  辺型語彙外・重複・依存の循環 等）だけで回し、ノード側の誤りは normalizer / 降格に任せて修復コールを出さない（IK-0729）。
  修復要求に引く前回出力は文字数で切らず、辺の配列を先頭から間引いて JSON のまま渡し範囲を注記する（IK-0763）
- 辺推論で LLM に渡す語彙はプロンプトが定義する関係 11 語（`schema.LLM_RELATION_EDGE_TYPES`）だけ。小文字の operation 由来語は normalizer 専用で validator だけが受理する。DSL の core_predicate → edge_type の写像の正本は `schema.CORE_PREDICATE_TO_EDGE_TYPE`（MEASURES → CHECKED_BY は向きを反転・INHIBITS は補正なので QUALIFIES）で、Material 2 の各辺に `suggested_edge_type` と向きを載せる。対応の無い CONTAINS / CORRELATES / CAUSES / EQUIVALENT は `RELATED_TO` + `mapping_note="no_specific_edge_type"` + warning（落とさない。IK-0791, 2026-10-17）
- **M層のステージ別モデル選択の対象外**（`_PIPELINE_STEPS` で `llm_kind="text"` かつ
  `model_policy=False`）。LLM は呼ぶが `GET /api/admin/llm-models/pipeline-stages` には現れず、
  `stage_outputs._stage_models` にも記録されない。集合に足すと API 応答とラベル表が変わるため、
  事実（LLM を呼ぶ）と意図的除外を宣言で分けたまま据え置かれている（オーナー判断の未決事項）

### NarrativeAnnotator（#360）— LLM-first（構造非変更）
`narrative_annotator/agent.py`。main graph に reader 向けの narrative（`narrative_role`, `transition_text`, `graph_summary`）を**注釈として**付与。グラフ構造は一切変更しない（スナップショット比較で検証、違反は hard error）。出力はすべて `llm_proposed`。
入力の材料から、差し込み欄が式 ID だけの定型文（「Derive … from … via …」）・ID だけの括弧・操作名や説明文の頭と同じ
`theory_object` を外し、辺の式は印字番号の一覧 `equations` で渡す（IK-1015）。
各ノードには、紐づく主張の本文（`teaching_takeaways`）と式の要約（`equation_summaries`）を、ほかのノードに無いものから順に渡す。
全ノードに共通の概念は `Shared Concepts` に分ける（IK-1501）。辺には読む順に対する向き（`direction`）と、同じ 2 ノードを結ぶ
逆向きの辺（`opposite_ref`）を添える。グラフの辺は変えない（IK-1502）。

### ContextualExplanationAgent（二層説明）— LLM-first
`contextual_explanation/agent.py`。パイプライン要素（figure / theory_component / theory_claim /
equation）に **2 層の説明**を生成する（正本:
[二層説明 設計書](../features/hierarchical_context_explanation_design.md) §5.1）。
- 入力: `ElementExplanationInput` のリスト。上位（何を支えるか）/ 下位（何から組み立てられているか）の
  文脈は**呼び出し側が解決済みテキストにして渡す**（構築は
  `backend/core/document_pipeline/contextual_explanation_inputs.py`）。agent 自身は不透明 ID を
  解決しない（設計原則 E4）
- 出力: `ContextualExplanationResult`。要素ごとに `contextual_explanation`（**この論文の中での役割**）と
  `generic_explanation`（**一般に何であるか**）
- 主張の下位文脈 `atomic_subclaim` に載せるのは atomic な子だけ。機械分割の断片（`split_required` / `split_pending`）は載せない（IK-1468）
- **E3 幻覚ガード**: `generic_explanation` は L層ライブラリの確定リンク（`library_excerpt`）が
  供給された要素にだけ生成する。リンクが無ければ、モデルが「知っていても」生成しない（validator の hard error）
- バッチ: 既定 8 要素 = 1 コール（`DEFAULT_MAX_ELEMENTS_PER_CALL`）。repair は検証に落ちた要素だけを
  対象にし、同じバッチの正しい兄弟説明を巻き添えにしない。修復後も説明できない要素は
  `skipped_reason` 付きで結果に残す（P4）
- 上限: `CTXEXPL_MAX_ELEMENTS_PER_DOCUMENT`（既定 40）/ `CTXEXPL_MAX_CALLS_PER_DAY`（既定 20）。
  日次上限に達した run は LLM を呼ばず `skipped_by_limit` を `stage_outputs` に記録
- 保存: orchestrator が `element_explanations` へ `status='candidate'` で書く（確定は教員）

### DiscussOpeningAgent — LLM-first
`discuss_opening/agent.py`。discuss（論文と議論する）開幕画面のうち、既存成果物の投影では
作れない唯一の生成物「**議論のきっかけ**」（立場を求める問い）を **1 document = 1 LLM コール**で
生成する（正本:
[discuss 開幕素材のオーサリング 設計書](../features/discuss_opening_authoring_design.md) §4.1）。
- 入力: `DiscussOpeningInput`。`backend/core/discuss/authoring.py` が解決済みテキストへ展開した
  D層の未検証前提（`epistemic_ledger` の `untested` / `unknown`。初回解析で台帳が空のときは
  in-run artifact から同じ保守的マッピングで導出）+ derivation の `operation` 列（＝著者が
  別様にもできた選択）+ thesis の合成文
- 出力: `DiscussOpeningResult`（`DiscussionSeed` のリスト。狙いは 2〜3 件、上限は
  `DISCUSS_OPENING_MAX_ITEMS_PER_DOCUMENT`（既定 4）。溢れは `truncated` / `truncated_count` で申告）
- **素材が無い document は LLM を呼ばない** — `skipped_reason='no_source_material'` を記録する
  （根拠の無い火種を創作しない）
- validator: `evidence_quote` の verbatim 包含と、煽り語の denylist（`FORBIDDEN_PHRASES`＝
  「疑え」「ノーベル賞」等、D層と同じ禁止語彙）を hard error
- 上限・設定: `DISCUSS_OPENING_MAX_CALLS_PER_DAY`（既定 20）/ `DISCUSS_OPENING_LANGUAGE`（既定 `ja`）
- 保存: orchestrator が `element_explanations` へ `element_type='document'` / `role='discussion_seed'` の
  candidate として書く（再解析で candidate は superseded、approved は不変）

### LandscapePlacementAgent — LLM-first
`landscape_placement/agent.py`。論文を**凍結済みの基準地図（atlas 骨格）のアンカー**へ、複数観点
（`perspective`: subject / question / method / theory / observation / application）で配置する候補を
生成する。**全ドメインを 1 コール**で扱い、ドメイン同士を相対評価させる（正本:
[知識ランドスケープ 設計書](../features/knowledge_landscape_design.md) §7.3）。
- 入力: `LandscapePlacementInput`。`backend/core/landscape/builder.py` が渡す解決済みテキスト
  （論文タイトル / thesis / goal / claim テキスト）+ 各ドメインの骨格ノード一覧
- 出力: `LandscapePlacementResult`（`PlacementCandidate`: `node_id` / `perspective` / `reason` /
  `evidence_quote` ほか。配置できなかったドメインは理由付きで `unplaced_domains` に申告）
- validator の hard error: `node_id` が供給された骨格に実在すること・`evidence_quote` の verbatim（論文の題は
  照合対象に入れず、プロンプトも題からの引用を許さない — IK-1470）・
  perspective 語彙。**地図を勝手に増やさない**（LS7）
- **「置けない」は失敗ではなく信号**（LS10）。無理に当てはめず `unplaced_domains` に残す
- agent は status を出さない。`builder.py` が `status='inferred'` で書き、確定は教員のみ（LS3）
- **カテゴリギャップ候補**（`category_gaps`）は**同一コール**に相乗りする追加出力
  （正本: [カテゴリギャップ候補 設計書](../features/category_gap_candidates_design.md) §5.1）。
  検証は **warning-only の soft collector** で、不正な候補が配置を巻き添えにしない。骨格への反映は
  教員の明示操作のみ
- 上限: `LANDSCAPE_MAX_PLACEMENTS_PER_DOCUMENT`（既定 8）/ `LANDSCAPE_MAX_CALLS_PER_DAY`（既定 20）/
  `LANDSCAPE_GAP_MAX_PER_DOCUMENT`（既定 3）

### CourseMappingAgent（#237）— 決定論
`course_mapping/agent.py`。Component → Course topic へマッピング（既定は 1 component = 1 topic）。
- 出力: `CourseMappingResult`（topics with linked_component_ids, learning_objectives, prerequisites）→ `course_info.json`

### BlueprintAgent — 決定論
`blueprint/`。CourseMapping + Component からナラティブアーク（学習順序とステップラベル）を合成。

### ExportValidationGate — 決定論
`backend/core/document_pipeline/export_validation_gate.py`。最終検証。成果物の完全性・ソースバッキング整合性・スキーマ妥当性をチェック。非 atomic / `split_required`（旧称 `split_pending` / `non_atomic` は legacy エイリアス。正本語彙は `claim_object_builder/schema.py`）な claim が main graph に強い backing として使われていないか等を明示 report（一部は hard error）。

### 未統合のディレクトリ
- `document_unit_boundary/` — 文書のユニット境界検出 Agent。実装（agent / detector / validator / schema）は
  存在するが、`orchestrator.py` の `PIPELINE_STAGES` にはまだ組み込まれていない（設計案は
  DocumentStructureAgent → 本 Agent → SourceChunking）。

---

## 3. 共有モジュール（agents/ 直下）

複数 Agent が使うライブラリ群。

| モジュール | 役割 |
|---|---|
| `theory_operations.py` | ドメイン中立な操作ファミリー分類（introduce_entity / define_relation / impose_assumption / construct_model / transform_representation / derive_consequence / evaluate_condition / compare_cases / validate_or_test / apply_to_context / state_limitation）。`theory_operations.classify_operation(operation_text, cartridge=...)` がキーワード（+ カートリッジの subtype ヒント）からファミリーへ。**同名の `component_graph/schema.py::classify_operation(operation)` は別物**（operation → (verb, edge_type, is_generic)。→ [理論操作グラフ](theory-graph.md)） |
| `figure_modes.py` | 図の提示モード語彙の正本（`FIGURE_MODES` = functional_diagram / data_plot / descriptive_image / mixed / unknown）。`effective_mode(suggested, reviewed)`（教員の `reviewed_mode` 優先）と、vision 不在時の caption ヒューリスティック `infer_mode_from_text()`（判別不能は `unknown`）。分類は常に候補で、確定は `document_figures.reviewed_mode`（教員）のみ |
| `claim_selection.py` | LLM ステージへ渡す claim の選択ポリシー。tier（paper_core→…）+ 関連度（headline 重なり）+ confidence で並べ、上限を超えた分は理由つきで除外 |
| `content_normalization.py` | 横断再利用のための claim/equation ハッシュ。散文は casefold、数式トークンは大文字小文字保持。`CONTENT_HASH_VERSION` でルール変更を検知 |
| `id_canonicalization.py` | 横断参照を canonical claim_id に揃える。`canonical_claim_id_for_span()` / `canonicalize_claim_refs()`。解決不能な参照は drop + warning |
| `ref_resolution.py` | 参照文字列の正規化・解決の正本（#443）。`normalize_ref()` は先頭 1 つの `scope:` 接頭辞のみ吸収（区切りが 2 つ以上ある構造的 id は温存）、`RefResolver.is_dangling` は**純粋な集合所属判定**で「legacy っぽい見た目」で分岐しない。`CANONICAL_FIELD_MAP` / `detect_field_alias_conflicts()` が同一概念の別名フィールド衝突を検出。`export_validation_gate.py` と export API が利用 |
| `cartridge_loader.py` / `cartridge_context.py` | `CartridgeLoader` / `CartridgeContext` の**正本**（2026-07 整理で 12 コピーを統合）。各 agent の `cartridge_loader.py` はここからの薄い再エクスポートで、必須フィールドが増える `component_assembly` / `component_graph` だけが固有の `CartridgeContext` を維持する → [カートリッジシステム](cartridges.md) |
| `text_truncation.py` | LLM 入力に載せる本文の切り詰めの正本（IK-0808）。`truncate_text(text, limit, keep_end=)`（文境界 → 語境界・`$…$` の外・切った側に「…」・空白は正規化しない）/ `excerpt_around()`（対象を切らずに前後を切る）。学習者向けの `backend/core/text_excerpt.excerpt` と同じ流儀（A層は backend を import しない） |
| `cartridge_paths.py` | カートリッジのパス解決（`EPISTEME_CARTRIDGES_DIR` → 自動探索） |
| `llm_json_client.py` | プロバイダ対応の JSON LLM クライアント（`core.llm.generate_text` をラップ、タイムアウト/構造化出力/raw 追跡） |

---

## 4. 関連

- 抽出単位で貫いた説明（ブロック → チャンク / エビデンス → atomic claim → 理論部品）: [論文の抽出単位](extraction-units.md)
- ドメイン語彙の注入: [カートリッジシステム](cartridges.md)
- 理論操作グラフの内部構造: [DSL と理論操作グラフ](theory-graph.md)
- パイプライン全体の流れ: [パイプライン概要](overview.md)

---

[← パイプライン概要](overview.md) ｜ 次へ: [カートリッジシステム →](cartridges.md)
