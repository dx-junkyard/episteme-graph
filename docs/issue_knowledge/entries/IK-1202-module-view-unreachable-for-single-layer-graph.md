---
id: IK-1202
title: "理論モジュール図の入口が、式の詳細層を持たない教材では画面に出ない（単層のとき層の切り替えごと隠していた）"
status: resolved
recorded_at: 2026-11-23
resolved_at: 2026-11-23
sources:
  - "docs/features/theory_architecture_diagram_design.md"
feature_context:
  realizing: "理論モジュールの導出結果を、グラフレビューの画面から開く"
  layers: [graph_review]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — frontend/public/js/admin-graph-review.js の renderLayerToolbar と maybeStartWithModuleView が、グラフが単層のときに層の切り替えと初期表示の自動切替を除外する条件を持っていた。導出は API 側で成立しているのにその結果へ届く入口が条件で閉じていた（接続軸 information は、導出結果が画面に伝わらなかった点。medium）。他の軸は見立てを持たない。
generalization:
  level: repo_pattern
  general_form: "導出の結果は在るが、特定の入力の形（層が 1 つ）のときだけ入口の条件が閉じ、利用者が結果に到達できない"
pattern: last-mile-missing
discovery:
  perspective: [trace_walk]
  note: "実物の教材をヘッドレスブラウザで開き、入口から画面の初期表示までを歩いた。API ではモジュールが導出できているのに画面には出なかった。"
resolution:
  perspective: [carry_through]
  note: "単層でも「主グラフ」「理論モジュール」を出し、初期表示の自動切替の単層除外を外した。"
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [manual_ui]
    unverified:
      - "教員本人のブラウザでの目視は未実施"
      - "式の詳細層を持つ教材での既存の層切り替えの回帰"
related: []
view_of: []
history: []
---

## 課題

症状: 式の詳細層を持たない教材で、理論モジュール図に画面から届かない。

原因: 単層のとき層の切り替えを出さない条件が、モジュール図の入口まで巻き込んでいた。

## 発見の観点

入口から表示までを実物で歩いた（trace_walk）。

## 解決の観点

入口の出し分け条件に単層を含め、結果へ届くようにした（carry_through）。

## 一般化

導出機能の入口は、入力の形の違い（層の数など）で閉じないか、実物の入力の形ごとに確かめる。
