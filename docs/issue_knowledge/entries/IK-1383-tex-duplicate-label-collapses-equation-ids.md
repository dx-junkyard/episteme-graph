---
id: IK-1383
title: "原本が同じ \\label を 2 つの式に付けており、ラベル由来の式 ID が 1 つに潰れた"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §9"
feature_context:
  realizing: "式ごとに一意の ID を配る"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [representation]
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
    構造軸 representation — 式 ID をラベルから作るため、ラベルの重複をそのまま ID の重複にした。ほかの軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "外部の入力が一意と仮定したキーから内部 ID を作り、入力側の重複で別の実体が 1 つに潰れる"
pattern: id-not-stable-across-versions
discovery:
  perspective: [data_inspection]
  note: "seq 15247 のラベル fsimpic が 2 つの式に付いていた。"
resolution:
  perspective: [representation_change]
  note: >-
    2 つ目以降はラベルを raw.duplicate_label に残し、ID はブロック由来にする。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "\\eqref は最初の式を指したまま（LaTeX は最後の定義を指す）"
related: [IK-1380, IK-1381, IK-1382, IK-1384, IK-1385, IK-1386, IK-1387]
view_of: []
history: []
---

## 課題

原本が同じ \\label を 2 つの式に付けており、ラベル由来の式 ID が 1 つに潰れた。

## 発見の観点

seq 15247 のラベル fsimpic が 2 つの式に付いていた。

## 解決の観点

2 つ目以降はラベルを raw.duplicate_label に残し、ID はブロック由来にする。 衝突 3 → 0。

## 一般化

外部の入力が一意と仮定したキーから内部 ID を作り、入力側の重複で別の実体が 1 つに潰れる。
