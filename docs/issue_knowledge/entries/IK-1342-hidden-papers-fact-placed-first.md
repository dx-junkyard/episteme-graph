---
id: IK-1342
title: "開けない論文の読み取りがある事実文が一覧の先頭に出て、読める行より目立った"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "攻略の型の表・カードで現れる論文を並べる"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [wording]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 wording — 事実文の位置と言い方が、行より先に読まれる形になっていた。他の軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "補足の事実文を先頭に置くと、本体より先に読まれて意味が強く伝わる"
pattern: wording-mismatch
discovery:
  perspective: [symptom_report]
  note: "一覧の先頭に見えない論文の文が出ていた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    事実文は行の後ろに置き、「あなたが開けない論文にも、確定した読み取りがあります（題は出しません）」と言い換える。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/schema.py"
    - "frontend/public/js/method-card.js"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の画面で見ていない"
related: []
view_of: []
history: []
---

## 課題

開けない論文の読み取りがある事実文が一覧の先頭に出て、読める行より目立った。

## 発見の観点

一覧の先頭に見えない論文の文が出ていた。

## 解決の観点

事実文は行の後ろに置き、「あなたが開けない論文にも、確定した読み取りがあります（題は出しません）」と言い換える。

## 一般化

補足の事実文を先頭に置くと、本体より先に読まれて意味が強く伝わる。
