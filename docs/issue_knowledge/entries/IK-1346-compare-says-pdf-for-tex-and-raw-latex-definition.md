---
id: IK-1346
title: "2 本の論文の比較が、TeX で取り込んだ論文にも「PDF から復元」と書き、記号の定義に生の LaTeX を出した"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "2 本の論文の式と記号を並べて比べる"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [wording]
    structure: [none]
    connection: [meaning]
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
    接続軸 meaning — 復元の印は取り込みの経路を表さないのに、事実文が PDF 経路と読んでいた。処理軸 wording — 式で書かれた定義を文として出した。
generalization:
  level: repo_pattern
  general_form: "印の意味を作った側と別の意味で読むと、事実文が事実と違うことを言う"
pattern: wording-mismatch
discovery:
  perspective: [data_inspection]
  note: "TeX の論文で式の一部が復元の印を持つことを実 DB で見た。"
resolution:
  perspective: [single_point_fix]
  note: >-
    事実文は経路を名指ししない言い方にし、一致した式に復元が含まれるときだけ出す。式で書かれた定義は文を空にして注記を出す。
  principles: []
  landed_in:
    - "backend/core/paper_compare/compare.py"
    - "backend/core/paper_compare/schema.py"
    - "frontend/public/js/admin-paper-compare.js"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "PDF で取り込んだ論文どうしの比較は見ていない"
related: []
view_of: []
history: []
---

## 課題

2 本の論文の比較が、TeX で取り込んだ論文にも「PDF から復元」と書き、記号の定義に生の LaTeX を出した。

## 発見の観点

TeX の論文で式の一部が復元の印を持つことを実 DB で見た。

## 解決の観点

事実文は経路を名指ししない言い方にし、一致した式に復元が含まれるときだけ出す。式で書かれた定義は文を空にして注記を出す。

## 一般化

印の意味を作った側と別の意味で読むと、事実文が事実と違うことを言う。
