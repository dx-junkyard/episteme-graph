---
id: IK-1293
title: "制約の工程に出力の式が無い 1 ノードの error で、200 ノードのグラフ全体が保存されない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "解析した論文の理論操作グラフ・モジュール・同一性候補を作る"
  layers: [pipeline_a, graph_review]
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
    処理軸 none — 降格で解消できる規則の列挙に constraint_component_missing_output_equations が無く、export_validation の 1 件で skip_graph_persist になった。
generalization:
  level: general
  general_form: "1 要素の hard error が全体の保存を止め、状態は completed のまま中身が空になる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 3 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "規則を DEMOTABLE に足し、降格時に工程を汎用（transform）に中和する。実物の artifact で再検証 error 0・主層 199 ノード。"
  landed_in:
    - "backend/core/document_pipeline/graph_demotion.py"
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

制約の工程に出力の式が無い 1 ノードの error で、200 ノードのグラフ全体が保存されない

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
