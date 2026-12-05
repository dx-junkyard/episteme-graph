---
id: IK-1246
title: "グラフレビューの部品・式の詳細から、確定済みの共通ライブラリ（同じ式が他の論文にある）へ辿れない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/theory_module_layer_design.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "論文の式が他の論文と共有する共通部品をグラフレビューで示す"
  layers: [graph_review, concept_registry]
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
    同一性リンク（element_identity_links）の確定・候補はライブラリ画面でしか読まれず、論文層 DTO に配線されていなかった。
generalization:
  level: repo_pattern
  general_form: "確定済みの横断関係が保存されていても、要素の詳細画面へ配線されていなければ利用者は辿れない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    goal_loop r1 のペルソナ（T1・T2・S2・S3）の実物での使い込みと、開発 DB の読み取りでの DTO の実測。
resolution:
  perspective: [carry_through]
  note: >-
    論文層 API に shared_parts（式・部品ごとの確定/候補のエントリ名と、閲覧できる他の論文の題名）を足し、部品詳細の「共通ライブラリ」区画・式の項・論文の順の章の行（◆）に出す。判定は既存リンクの状態を読むだけ。
  landed_in:
    - "backend/api/routes/theory_components.py"
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [scratch_db, guardrail]
    unverified:
      - "画面の目視確認はしていない"
related: [IK-1207]
view_of: []
history: []
---

## 課題

グラフレビューの部品・式の詳細から、確定済みの共通ライブラリ（同じ式が他の論文にある）へ辿れない。同一性リンク（element_identity_links）の確定・候補はライブラリ画面でしか読まれず、論文層 DTO に配線されていなかった。

## 発見の観点

goal_loop r1 のペルソナの使い込み（uxsim/runs/goal_loop/r1/T1・T2・S2・S3）と、開発 DB の読み取りでサーバの外から関数を呼んだ DTO の実測。

## 解決の観点

論文層 API に shared_parts（式・部品ごとの確定/候補のエントリ名と、閲覧できる他の論文の題名）を足し、部品詳細の「共通ライブラリ」区画・式の項・論文の順の章の行（◆）に出す。判定は既存リンクの状態を読むだけ。

## 一般化

確定済みの横断関係が保存されていても、要素の詳細画面へ配線されていなければ利用者は辿れない
