---
id: IK-1381
title: "picture 環境の座標と描画命令が本文のブロックや式の中身として LLM に渡った"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §9"
feature_context:
  realizing: "図の描画命令を式・本文の母集合に入れない"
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
    処理軸 input_handling — 描画の環境を扱う規則が無く、本文・式の掃除が座標の並びを中身として残した。ほかの軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "中身を持たない描画・組版の構文を、読める中身の母集合から外す規則が無い"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, symptom_report]
  note: "seq 14764 / 15247 の材料と原本の picture 環境。"
resolution:
  perspective: [single_point_fix]
  note: >-
    本文の段で描画の環境（入れ子を数える）を外し、式の中は \\text{[diagram]} の印に置く。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "tikzpicture・pspicture は fixture でしか確かめていない"
related: [IK-1380, IK-1382, IK-1383, IK-1384, IK-1385, IK-1386, IK-1387]
view_of: []
history: []
---

## 課題

picture 環境の座標と描画命令が本文のブロックや式の中身として LLM に渡った。

## 発見の観点

seq 14764 / 15247 の材料と原本の picture 環境。

## 解決の観点

本文の段で描画の環境（入れ子を数える）を外し、式の中は \\text{[diagram]} の印に置く。 座標の並びの本文 18 → 0、描画入りの式 7 → 0。

## 一般化

中身を持たない描画・組版の構文を、読める中身の母集合から外す規則が無い。
