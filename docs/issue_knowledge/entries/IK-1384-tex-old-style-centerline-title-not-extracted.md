---
id: IK-1384
title: "LaTeX 2.09 の手組みの表紙（\\centerline{\\LARGE …} を 2 行）から題が取れず、教材の題がファイル名のまま残った"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §9"
feature_context:
  realizing: "古い TeX でも題を取る"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — 題の推定が \\title と「大きな太字」の形に限られていた。ほかの軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "入力の古い書式を推定の規則が想定していない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report, data_inspection]
  note: "gr-qc/9411005 の教材名が arXiv-gr-qc9411005v1。arXiv メタデータの写しにも行が無かった。"
resolution:
  perspective: [single_point_fix]
  note: >-
    いちばん大きな文字の行が続く範囲を題として結ぶ規則を足す。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "教材の題の書き換えは文書構造の段を作り直したとき（persistence の仮の題の同期）"
related: [IK-1380, IK-1381, IK-1382, IK-1383, IK-1385, IK-1386, IK-1387]
view_of: []
history: []
---

## 課題

LaTeX 2.09 の手組みの表紙（\\centerline{\\LARGE …} を 2 行）から題が取れず、教材の題がファイル名のまま残った。

## 発見の観点

gr-qc/9411005 の教材名が arXiv-gr-qc9411005v1。arXiv メタデータの写しにも行が無かった。

## 解決の観点

いちばん大きな文字の行が続く範囲を題として結ぶ規則を足す。 題なし 1 → 0。

## 一般化

入力の古い書式を推定の規則が想定していない。
