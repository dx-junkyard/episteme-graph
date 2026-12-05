---
id: IK-1291
title: "新しい論文の b_1・b_2 に定義の文が無く、並べて比べても意味を比べられない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "2 本の論文の記号を意味で並べて比べる"
  layers: [graph_review, pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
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
    接続軸 information — 4d93f5e0 は b_i を「バイアス係数 {b_0, b_1, b_2, …}」と 1 度だけ定義し、b_1 は used（定義の文なし）。正規化キーのずれではなかった。
generalization:
  level: general
  general_form: "族の記号（b_i）だけに定義があり、個々の記号には定義が伝わらない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 3 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "比較の読み込みで、定義の文の無い添字つき記号に同じ論文の族の記号の定義を definition_via 付きで補う（保存行は不変）。"
  landed_in:
    - "backend/core/paper_compare/loaders.py"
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

新しい論文の b_1・b_2 に定義の文が無く、並べて比べても意味を比べられない

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
