---
id: IK-1275
title: "理論の構成図の札が説明の文・工程の列挙で埋まり、全体表示で字が読めない（第 1 波は詳細ペインだけ直していた）"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/theory_architecture_diagram_design.md"
feature_context:
  realizing: "理論の構成図で部品の骨組みを読ませる"
  layers: [graph_review]
classification:
  axes:
    processing: [wording]
    structure: [representation]
    connection: [none]
    governance: [completion]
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
    札の見出しに説明の 1 文（日本語でも英語でも）を載せ、初期表示は全体を収める fit だった。
generalization:
  level: repo_pattern
  general_form: "図の部品の札に文を載せると、全体を収める倍率で字が潰れて骨組みが読めない"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop r2 のペルソナ（T1・S2）の実機の画面。
resolution:
  perspective: [single_point_fix]
  note: >-
    名前の無い札は「主役の工程の日本語 + 記号 2 つまで」の 1 行に（theory-architecture.js の headTextOf）。説明は詳細ペインだけ。初期表示は読む順 1・2 の区画に寄せ、倍率は札の字が読める 0.8 まで。06b3d852・4ab24c55 を実機画面（JS と DTO を作業ツリー版に差し替え）で撮って字が読めることを確かめた。
  landed_in:
    - "frontend/public/js/theory-architecture.js"
    - "frontend/public/js/admin-graph-review.js"
    - "backend/tests/test_theory_architecture_ui_static.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "稼働中のコンテナへの反映後の画面は見ていない（作業ツリーの JS と DTO を差し替えて撮った）"
related: [IK-1250]
view_of: []
history: []
---

## 課題

理論の構成図の札が説明の文・工程の列挙で埋まり、全体表示で字が読めない（第 1 波は詳細ペインだけ直していた）。

## 発見の観点

goal_loop r2 の実機の画面。

## 解決の観点

名前の無い札は「主役の工程の日本語 + 記号 2 つまで」の 1 行に（theory-architecture.js の headTextOf）。説明は詳細ペインだけ。初期表示は読む順 1・2 の区画に寄せ、倍率は札の字が読める 0.8 まで。06b3d852・4ab24c55 を実機画面（JS と DTO を作業ツリー版に差し替え）で撮って字が読めることを確かめた。

## 一般化

図の部品の札に文を載せると、全体を収める倍率で字が潰れて骨組みが読めない。
