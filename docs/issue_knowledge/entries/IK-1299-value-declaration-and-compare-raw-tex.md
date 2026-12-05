---
id: IK-1299
title: "数値の宣言だけの式が式の候補になり、並べて比べる画面の定義文が生の TeX のまま出る"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "共通部品の候補と並べて比べる画面で式の意味を読む"
  layers: [concept_registry, graph_review]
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
    処理軸 input_handling — 「記号 = 数値 × 単位」が一般形の判定を通り抜け、定義文の地の文の TeX は区切らずに返していた。
generalization:
  level: general
  general_form: "設定値・表記の材料を、部品や表示可能な数式と区別せずに通す"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 4 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "is_generic_equation に値の宣言の判定を足し、比較の定義文は表示時に delimit_bare_tex で区切る。"
  landed_in:
    - "backend/core/library/equation_skeleton.py"
    - "backend/tests/test_library_growth_attachments.py"
  verification:
    methods: [guardrail]
    unverified:
      - "稼働中の API への反映と段の流し直し（指揮者が行う）"
related: []
view_of: []
history: []
---

## 課題

数値の宣言だけの式が式の候補になり、並べて比べる画面の定義文が生の TeX のまま出る

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
