---
id: IK-1249
title: "理論操作グラフのノードが 0 だと、理論モジュールが導出できても構成図に辿り着けない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/theory_module_layer_design.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "グラフレビューで理論モジュールの構成図を開く"
  layers: [graph_review]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [condition]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    描画と詳細ペインが「グラフのノードが 0 なら何も描かない」判定をモジュール図の判定より先に置いていた。
generalization:
  level: repo_pattern
  general_form: "上位の空判定が、別の材料で成立する下位の表示を塞ぐ"
pattern: gate-position-wrong
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop r1 のペルソナ（T1・T2・S2・S3）の実物での使い込みと、開発 DB の読み取りでの DTO の実測。
resolution:
  perspective: [single_point_fix]
  note: >-
    ノード 0 の判定をモジュール図表示中は通さず、事実文を「構成図は描けます」に分ける。
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [guardrail]
    unverified:
      - "画面の目視確認はしていない"
related: [IK-1207]
view_of: []
history: []
---

## 課題

理論操作グラフのノードが 0 だと、理論モジュールが導出できても構成図に辿り着けない。描画と詳細ペインが「グラフのノードが 0 なら何も描かない」判定をモジュール図の判定より先に置いていた。

## 発見の観点

goal_loop r1 のペルソナの使い込み（uxsim/runs/goal_loop/r1/T1・T2・S2・S3）と、開発 DB の読み取りでサーバの外から関数を呼んだ DTO の実測。

## 解決の観点

ノード 0 の判定をモジュール図表示中は通さず、事実文を「構成図は描けます」に分ける。

## 一般化

上位の空判定が、別の材料で成立する下位の表示を塞ぐ
