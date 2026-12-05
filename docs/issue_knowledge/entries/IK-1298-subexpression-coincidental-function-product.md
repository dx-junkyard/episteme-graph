---
id: IK-1298
title: "部分式の段で、無関係な 2 つの関数値の積が同じ形として式の候補になる"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "新しい論文の式を共通部品の候補にする"
  layers: [concept_registry, pipeline_a]
classification:
  axes:
    processing: [logic]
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
    処理軸 logic — 部分式の一般形の判定が係数つきの和と期待値の括弧だけで、引数が記号か短い和の関数値 2 つの積を通していた。
generalization:
  level: general
  general_form: "形の一致の下限が、どの論文にも現れる見かけ（関数値の積）を中身の一致と取り違える"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 4 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "is_generic_form に「関数値 2 つ以下の積（引数は記号か 2 項以下の和）」を足した。全コーパスで落ちるのはこの組だけで、確定済み 7 件は残る（実測）。"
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

部分式の段で、無関係な 2 つの関数値の積が同じ形として式の候補になる

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
