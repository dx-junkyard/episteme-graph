---
id: IK-1315
title: "知識の空間の線に添えた「」の中身が、論文の文・解析の要約・部品の名前と線の種類ごとに別物だった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先までたどる面）"
  layers: [graph_review, deliberation_w]
classification:
  axes:
    processing: [none]
    structure: [representation]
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
    接続軸 meaning — 位置づけの引用は論文の逐語、手法の型の引用は解析の要約の逐語、同一性リンクは部品の呼び名、攻略の読み取りは空、と出所が違うのに 1 つの note として同じ「」で出た。構造軸 representation — note に出所の種別を持たせる欄が無かった。
generalization:
  level: general
  general_form: "出所の違う文を 1 つの欄に入れると、表示が一律の装い（引用符）を付けて出所の違いを消す"
pattern: projection-mistaken-for-source
discovery:
  perspective: [reproduction, data_inspection]
  note: "ペルソナが「」の文を論文で探して見つからなかった。DB で手法の型の引用 143 件のうち、論文の本文・逐語の根拠に逐語で含まれるのは 1 件だけと確かめた。"
resolution:
  perspective: [vocabulary_table, explicit_contract]
  note: "item に note_kind（paper_text / analysis_summary / none）と日本語の note_kind_label、攻略の読み取りは役（何に阻まれたか・何を手放したか）付きの notes を足す。手法の型の引用は本文に逐語で含まれるときだけ論文の文、主張は由来が span / claim_object のときだけ論文の文。同一性リンクの呼び名と名前の繰り返しは添えない。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/schema.py"
    - "backend/core/knowledge_space/sources.py"
    - "backend/core/knowledge_space/builder.py"
  verification:
    methods: [guardrail]
    unverified:
      - "画面での書き分け（「」は論文の文だけ）は担当 B"
      - "逐語の判定は空白の正規化をしない strpos（保守側に倒れる）"
related: []
view_of: []
history: []
---

## 課題

知識の空間で線に添えた「」の文が、論文の文のときと、解析の英語の要約のときと、部品の名前のときがあった。攻略の型の線には文が無かった。

## 発見の観点

ペルソナが「」の文を論文で探して見つからなかった。DB で手法の型の引用 143 件のうち、論文の本文・逐語の根拠に逐語で含まれるのは 1 件だけと確かめた。

## 解決の観点

item に note_kind（paper_text / analysis_summary / none）と日本語の note_kind_label、攻略の読み取りは役（何に阻まれたか・何を手放したか）付きの notes を足す。手法の型の引用は本文に逐語で含まれるときだけ論文の文、主張は由来が span / claim_object のときだけ論文の文。同一性リンクの呼び名と名前の繰り返しは添えない。

## 一般化

線や項目に文を添えるときは、出所の種別を同じ DTO に持たせ、論文の逐語と確かめたものだけを引用として示す。
