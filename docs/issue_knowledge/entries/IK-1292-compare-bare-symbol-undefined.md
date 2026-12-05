---
id: IK-1292
title: "記号 b のように論文本文で定義されない記号は、意味の違う同名の記号と比べられないまま並ぶ"
status: open
recorded_at: 2026-11-27
resolved_at: null
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "2 本の論文の記号を意味で並べて比べる"
  layers: [graph_review]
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
    接続軸 information — 4d93f5e0 の b は本文で定義されない（used）。定義の文が両方に無いと食い違いの規則が働かない。
generalization:
  level: general
  general_form: "片方に定義が無い同名の記号の意味の違いを見分けられない"
pattern: same-name-different-referents
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 3 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [pending]
  note: "未是正。「片方に定義の文が無く、意味は比べられません」と正直に言う表示のまま。"
related: []
view_of: []
history: []
---

## 課題

記号 b のように論文本文で定義されない記号は、意味の違う同名の記号と比べられないまま並ぶ

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
