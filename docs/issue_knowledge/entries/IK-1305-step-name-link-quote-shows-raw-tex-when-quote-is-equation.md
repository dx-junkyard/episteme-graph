---
id: IK-1305
title: "名前のある手法の根拠の引用が式そのもののとき、生の TeX のまま出る"
status: resolved
recorded_at: 2026-12-02
resolved_at: 2026-12-02
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "手順の行に、名前のある手法の結び付けの根拠の引用を出す"
  layers: [graph_review]
classification:
  axes:
    processing: [input_handling]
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
    処理軸 input_handling — 根拠の引用は文を想定して描いていたが、AI が式そのもの（\begin で始まる逐語）を引用すると、数式の区切りが無いので生の TeX が出た。構造・接続・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "散文向けの欄に数式の逐語を区別せずに通す"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [trace_walk]
  note: "実機で、代役の応答（既存を選ぶ・根拠は出力の式）を保存した手順の行を画像で見た。"
resolution:
  perspective: [single_point_fix]
  note: >-
    \\begin で始まる引用は数式として描き、引用の枠の中で横に送れるようにした。
  principles: []
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
    - "frontend/public/css/styles.css"
    - "backend/tests/test_method_names_ui_static.py"
  verification:
    methods: [guardrail, docker_e2e, reproduction_rerun]
    unverified:
      - "文の途中に TeX の命令が混ざる引用（型の読み取りの引用を含む）は生のまま出る"
related: []
view_of: []
history: []
---

## 課題

AI の原案が根拠に出力の式を引用した手順で、行に `\begin{aligned} …` がそのまま出た。

## 発見の観点

実機の画面を歩き、画像で見た。

## 解決の観点

1 箇所の修正とテストでの固定。

## 一般化

frontmatter の general_form のとおり。
