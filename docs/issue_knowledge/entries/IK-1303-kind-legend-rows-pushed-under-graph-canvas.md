---
id: IK-1303
title: "型の凡例を足したら凡例の行が増え、グラフの描画領域が凡例の上にかぶさってボタンが押せない"
status: resolved
recorded_at: 2026-11-30
resolved_at: 2026-11-30
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "構成図の下の凡例に、この図に現れている手法の型を並べる"
  layers: [graph_review]
classification:
  axes:
    processing: [regression]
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
    処理軸 regression — 図の領域は最小の高さを持ち、入れ物からはみ出した分が下の凡例の上に描かれる作りだった。凡例が 1〜2 行のうちは重ならず、型の行を足して初めて重なった。構造・接続・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "隣の領域がはみ出して描かれる配置のまま、下の領域の行数を増やす"
pattern: last-mile-missing
discovery:
  perspective: [trace_walk]
  note: "描画用コンテナのブラウザで凡例の型のボタンを押したところ、キャンバスがクリックを受けて押せなかった。画面を撮って重なりを見た。静的テストは通っていた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    型の凡例を折りたたみ（既定は閉じる）にして行数を増やさず、図の入れ物ははみ出しを切り、凡例に背景と上限の高さを付けた。
  principles: []
  landed_in:
    - "frontend/public/js/theory-architecture.js"
    - "frontend/public/css/styles.css"
    - "frontend/public/css/method-card.css"
  verification:
    methods: [guardrail, docker_e2e, reproduction_rerun]
    unverified:
      - "狭い画面幅・低い画面高での並び"
related: []
view_of: []
history: []
---

## 課題

型の凡例（14 個のボタン + 注記）で凡例が 4 行増え、図の描画領域が凡例に重なった。凡例の文字は図の札の下に隠れ、ボタンは押せなかった。

## 発見の観点

実機でボタンを押す操作がタイムアウトし、画面の画像で重なりを確かめた。

## 解決の観点

凡例の組み立てと配置の定義で直し、作り直して凡例を開く → 型のカードが開くことを見た。

## 一般化

frontmatter の general_form のとおり。
