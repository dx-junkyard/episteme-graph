---
id: IK-1333
title: "知識の空間の攻略の読み取りの行で、札「論文の文」を主張の由来（origin）で決め、解析の書き直しを論文の文と見せた"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先をたどる画面）"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 meaning — 攻略の読み取りの主張は theory_claims_live の text をそのまま使い、由来（origin）が span / claim_object なら「論文の文」とした（sources.load_attack_appearances）。由来が span でも解析が書き直した文があり、逐語の出典（knowledge_evidence の sentence_quote / source_quote）とは一致しない。攻略の型の層は同じ主張に pick_source_quote で逐語を選んでいたので、2 つの画面で「」の意味が違った。処理・構造・統制は見たが要素なし（選び方の正本は既に在った）。
generalization:
  level: repo_pattern
  general_form: "生成物の出所の種別を、その行の由来の属性から推し量ると、属性と実体がずれた行で原文の札が嘘になる"
pattern: projection-mistaken-for-source
discovery:
  perspective: [symptom_report, data_inspection]
  note: "第 2 周の懐疑派の再演で、確定の行の「論文の文」が原文に無い文だと指摘され、開発 DB の主張と knowledge_evidence を突き合わせた。"
resolution:
  perspective: [canonical_source, single_point_fix]
  note: "攻略の型の層の読み手 derive.load_ref_index（pick_source_quote を含む）を論文ごとに呼び、逐語が取れたらその逐語を「論文の文」（段落なら「その文を含む段落」）、取れなければ主張の文を「解析の要約」で出す。由来は札の判定に使わない。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/sources.py"
    - "backend/core/knowledge_space/schema.py"
    - "backend/core/knowledge_space/builder.py"
    - "backend/tests/test_knowledge_space_wave2.py"
  verification:
    methods: [guardrail, scratch_db, reproduction_rerun]
    unverified:
      - "開発スタックの実機（稼働中の API）では未確認。開発 DB から組んだ DTO をハーネスで描いて確かめた"
      - "読み手を論文ごとに呼ぶので、攻略の読み取りのある論文が大きく増えたときの読み込みの時間"
related: []
view_of: []
history: []
---

## 課題

攻略の読み取りの行で、解析の書き直しに「論文の文」の札が付いた。

## 発見の観点

第 2 周の懐疑派の再演で、確定の行の「論文の文」が原文に無い文だと指摘され、開発 DB の主張と knowledge_evidence を突き合わせた。

## 解決の観点

逐語の選び方は攻略の型の層の読み手を呼んで 1 つにする。

## 一般化

原文の札は、原文の写しが手元にあるときだけ付ける。
