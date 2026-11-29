---
id: IK-1276
title: "解析言語が英語の教材で、理論モジュールの札・帯の見出しと理論対象に英語の文が出る"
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
    見出しの材料（二層説明の最初の 1 文）と理論対象（本文由来の主張）が日本語かどうかを見ていなかった。
generalization:
  level: repo_pattern
  general_form: "図の部品の札に文を載せると、全体を収める倍率で字が潰れて骨組みが読めない"
pattern: wording-mismatch
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop r2 のペルソナ（T1・S2）の実機の画面。
resolution:
  perspective: [single_point_fix]
  note: >-
    theory_modules/builder.py の _Labels で、日本語を含まない説明・主張本文は見出し・理論対象に使わない（記号の列挙へ落とす）。札・詳細の日本語の欄に英語を出さない規律をこの 1 箇所に置いた。
  landed_in:
    - "backend/core/theory_modules/builder.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "稼働中のコンテナへの反映後の画面は見ていない（作業ツリーの JS と DTO を差し替えて撮った）"
related: [IK-1250]
view_of: []
history: []
---

## 課題

解析言語が英語の教材で、理論モジュールの札・帯の見出しと理論対象に英語の文が出る。

## 発見の観点

goal_loop r2 の実機の画面。

## 解決の観点

theory_modules/builder.py の _Labels で、日本語を含まない説明・主張本文は見出し・理論対象に使わない（記号の列挙へ落とす）。札・詳細の日本語の欄に英語を出さない規律をこの 1 箇所に置いた。

## 一般化

図の部品の札に文を載せると、全体を収める倍率で字が潰れて骨組みが読めない。
