---
id: IK-1250
title: "理論モジュールの詳細の見出しが工程 9 個の列挙で、式の要約に英語が出る"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/theory_module_layer_design.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "理論モジュールの部品詳細を読ませる"
  layers: [graph_review]
classification:
  axes:
    processing: [wording]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    詳細の見出しに全工程を連ねたラベルを使い、式の要約が日本語の説明が無いとき英語要約に縮退していた。
generalization:
  level: repo_pattern
  general_form: "日本語の欄に英語の機械要約へ縮退させると読み手の言語が混在する"
pattern: wording-mismatch
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop r1 のペルソナ（T1・T2・S2・S3）の実物での使い込みと、開発 DB の読み取りでの DTO の実測。
resolution:
  perspective: [single_point_fix]
  note: >-
    見出しは名前→主役の工程（2 つまで）+ 理論対象に絞り、全工程は「工程」区画へ。日本語を含まない要約は出さない。
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [guardrail]
    unverified:
      - "画面の目視確認はしていない"
      - "初期表示の範囲を最初の区画へ寄せる件は未着手"
related: [IK-1207]
view_of: []
history: []
---

## 課題

理論モジュールの詳細の見出しが工程 9 個の列挙で、式の要約に英語が出る。詳細の見出しに全工程を連ねたラベルを使い、式の要約が日本語の説明が無いとき英語要約に縮退していた。

## 発見の観点

goal_loop r1 のペルソナの使い込み（uxsim/runs/goal_loop/r1/T1・T2・S2・S3）と、開発 DB の読み取りでサーバの外から関数を呼んだ DTO の実測。

## 解決の観点

見出しは名前→主役の工程（2 つまで）+ 理論対象に絞り、全工程は「工程」区画へ。日本語を含まない要約は出さない。

## 一般化

日本語の欄に英語の機械要約へ縮退させると読み手の言語が混在する
