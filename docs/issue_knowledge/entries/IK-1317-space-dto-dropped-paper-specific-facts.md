---
id: IK-1317
title: "知識の空間が論文ごとの事実（手放すもの・位置づけの観点・2 つ先の確かさ・カードを開く論文と手順）を DTO に載せていなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先までたどる面）"
  layers: [graph_review, knowledge_landscape]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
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
    接続軸 information — 攻略の型の点の「手放すもの」はカードの値だけで、論文の読み取りの値を見なかった。位置づけの観点を SELECT せず、2 つ先の予告は確かさを持たず、カードを開くときの論文と手順を渡していなかった。どれも読み手と値は在った。
generalization:
  level: general
  general_form: "対象の一般の値（カード）だけを持ち、文脈ごとの値（論文の読み取り）を落とすと、画面ごとに違う値が出る"
pattern: available-but-unwired
discovery:
  perspective: [reproduction, trace_walk]
  note: "ペルソナが空間とカードで手放すものが違うと指摘した。凡例は実線＝確かめたと言うのに、2 つ先の線は確かさの値を持っていなかった。"
resolution:
  perspective: [carry_through]
  note: "中心が論文のとき、攻略の型の item に context_facts「この論文で手放すもの: X（攻略の型のカードでは: Y）」を添える。位置づけは観点を landscape の訳語表で「観点: 応用から」。preview に sure。手法・攻略の型の item に open（document_id と、手法なら step_ref）。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/builder.py"
    - "backend/core/knowledge_space/sources.py"
    - "backend/core/knowledge_space/schema.py"
  verification:
    methods: [guardrail]
    unverified:
      - "画面での描き分けとカードへの受け渡しは担当 B"
      - "カード・比較の面の確定だけの読み（B5 の既存側）は担当 C"
related: []
view_of: []
history: []
---

## 課題

知識の空間で、ある論文の攻略の型の手放すものがカードと違って見え、位置づけの観点も出なかった。

## 発見の観点

ペルソナが空間とカードで手放すものが違うと指摘した。凡例は実線＝確かめたと言うのに、2 つ先の線は確かさの値を持っていなかった。

## 解決の観点

中心が論文のとき、攻略の型の item に context_facts「この論文で手放すもの: X（攻略の型のカードでは: Y）」を添える。位置づけは観点を landscape の訳語表で「観点: 応用から」。preview に sure。手法・攻略の型の item に open（document_id と、手法なら step_ref）。

## 一般化

一般の値と文脈ごとの値が両方ある所では、文脈が決まっている画面では文脈の値を優先し、一般の値と違えば両方を示す。
