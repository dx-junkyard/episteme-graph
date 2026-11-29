---
id: IK-1296
title: "頁を持たない TeX の論文で、論文の順の全章が p.1 と出る"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "グラフレビューの論文の順で章の位置を示す"
  layers: [graph_paper_layer, graph_review]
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
    TeX 経路は metadata.pages=0 で章の page_start が一律 1。builder はそのまま出した。
generalization:
  level: general
  general_form: "記録の無い値を既定値で埋めて事実として見せる"
pattern: fallback-fabricates-missing-link
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 3 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "metadata.pages が 0 のときは章・式・図表の頁を None にする。"
  landed_in:
    - "backend/core/graph_paper_layer/builder.py"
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

頁を持たない TeX の論文で、論文の順の全章が p.1 と出る

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
