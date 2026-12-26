---
id: IK-1354
title: "単独の段の再実行が、後から足された段の成果が無い古い解析で止まる（途中から流す経路は live で補うのに、単独の段は例外にする）"
status: open
recorded_at: 2026-12-05
resolved_at: null
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §8"
  - "docs/pipeline/overview.md"
feature_context:
  realizing: "教員が教材行の「パイプラインを実行」から、解析の 1 つの段だけを流し直す"
  layers: [pipeline_a, frontend_admin_ui]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [version]
    governance: [resume]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    統制 resume: 再実行の経路のうち、途中から流す経路（start_stage）は「段は後から足されるので古い run には成果が無い」を前提に
    live 実行で補う（backfilled_stages に記録）が、単独の段の経路（target_stage）は同じ欠けを例外にする。再実行の規則が経路で
    食い違う。
    接続 version: 古い解析の run には、その後に足された段（source_summary_ja・2026-11）の成果が構造的に無い。run の世代と
    段の一覧の世代がずれている。
    処理 logic: orchestrator の should_use_artifact の分岐で、欠けの扱いが start_index の有無だけで決まっている。
    構造: 成果の持ち方の問題ではない。
generalization:
  level: repo_pattern
  general_form: "後から増える段の欠けを許す規則が、再実行の一方の経路にだけ書かれ、もう一方の経路では古い記録が実行不能になる"
pattern: rule-enforced-per-surface
discovery:
  perspective: [reproduction, trace_walk]
  note: >-
    式のつながりの是正のあとで、教員の操作と同じ API で target_stage=symbol_registry を流したところ、一部の教材が
    「required artifact 'source_summary_ja' is missing for single-stage run」で止まった。orchestrator の should_use_artifact を読み、
    start_stage 経路は live 補完・target_stage 経路は例外という非対称を確かめた。
resolution:
  perspective: [pending]
  note: >-
    未解決。回避として要約の段を先に流して通した。直し方の候補は、①単独の段でも欠けた前段を live で補う（ただし AI を使う段なら
    途中から流す経路と同じく費用の同意の弁 llm_backfill_required を通す）②単独の段を起動する前に欠けを検査して 409 で知らせる
    （いまは起動後にバックグラウンドで失敗する）。どちらにするかは決めていない。
  landed_in: []
related: [IK-1350, IK-1294]
view_of: []
history: []
---

## 課題

`backend/core/document_pipeline/orchestrator.py` の `should_use_artifact` は、途中から流す経路（`start_stage`）で前の段の成果が
無いときは「段は後から足されるので、古い run には構造的に存在しない」として live 実行へ倒し、`resume.backfilled_stages` に
記録する。単独の段の経路（`target_stage`）では、前の段の成果が無いと `PipelineStageError`（`required artifact '…' is missing for
single-stage run '…'`）にする。

日本語の要約の段（`source_summary_ja`・2026-11-08 追加）より前に解析した教材では、この段の成果が無い。そのため式の段だけを
流し直そうとすると、要約とは関係の無い段でも止まる。API（`document-pipeline/run`）の 409 の事前検査（費用の同意を求める
`llm_backfill_required`）は `start_stage` のときだけで、`target_stage` の欠けは起動後にバックグラウンドの失敗として現れる。

## 発見の観点

作り直しを教員の操作と同じ経路で流して再現した（`reproduction`）。止まった理由を orchestrator の分岐まで辿った（`trace_walk`）。

## 解決の観点

未解決。何が分かれば解けるか: 単独の段で欠けた前段を補うとき、AI を使う段を同意なしに呼ばないこと（IK-1294 の弁）と
両立させる形。補えない段は起動前に知らせる。

## 一般化

段は後から増える。「古い記録には新しい段の成果が無い」を許す規則は、再実行のすべての経路が通る 1 か所に置く。
