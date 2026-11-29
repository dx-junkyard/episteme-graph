---
id: IK-1279
title: "理論モジュール図の結果の札がすべて同じ見出しで見分けられない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "グラフレビューで論文の式を共通ライブラリと結び、理論の構成図を読ませる"
  layers: [graph_review]
classification:
  axes:
    processing: [wording]
    structure: [representation]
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
    goal_loop r4 の教師役の所見。理論モジュール図の結果の札がすべて同じ見出しで見分けられない。
generalization:
  level: repo_pattern
  general_form: "人が育てる途中の対象（候補・同名の札）を、確定済みの対象と同じ見せ方・同じ入口で扱えていない"
pattern: wording-mismatch
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop r4 の教師役（T1）の実物での使い込み。
resolution:
  perspective: [single_point_fix]
  note: >-
    IK-1278: 検索に人が作った候補（manual_curation）を含めて確定済みと分けて並べ、該当が無ければ式から部品の候補を起こして結ぶ
    （既存 API の 2 段・as_candidate）。IK-1279: 同じ見出しの吸い込み口を、結果の式が定める記号（無ければ工程と受け取る式の記号）で区別する。
  landed_in:
    - "backend/core/theory_modules/builder.py"
    - "backend/tests/test_theory_module_core.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "稼働中のコンテナへの反映後の画面は見ていない（作業ツリーの JS を差し替えて撮った）"
related: [IK-1277]
view_of: []
history: []
---

## 課題

理論モジュール図の結果の札がすべて同じ見出しで見分けられない。

## 発見の観点

goal_loop r4 の教師役の実機の使い込み。

## 解決の観点

既存の API と既存の見出しの組み立ての 1 箇所で直した。

## 一般化

人が育てる途中の対象を、確定済みの対象と同じ見せ方・同じ入口で扱えていない。
