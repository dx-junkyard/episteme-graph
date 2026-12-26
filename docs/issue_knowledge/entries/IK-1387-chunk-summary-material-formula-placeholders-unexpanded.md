---
id: IK-1387
title: "日本語要約の材料に [[FORMULA_0]] の占位子のまま式が渡った"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §9"
feature_context:
  realizing: "要約の材料に式の中身を渡す"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [information]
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
    構造軸 aggregation — 占位子を戻す正本が api 層にあり、core の要約の段が使えなかった。接続軸 information — 式の中身が要約に渡らない。処理・統制は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "派生表現（占位子）を戻す規則が別の層にあり、新しい消費者が戻さずに読む"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report, data_inspection]
  note: "seq 14508 ほか。後段が formulas の id を式 ID に書き換えた行が 20 件あった。"
resolution:
  perspective: [canonical_source]
  note: >-
    resolve_formula_placeholders を core/text_hygiene.py へ移し（services は委譲）、要約の材料も同じ正本で戻す。
  landed_in:
    - "backend/core/text_hygiene.py"
    - "backend/api/services.py"
    - "backend/core/document_pipeline/chunk_summary.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "ほかの LLM の段（要約以外）がチャンク本文を占位子のまま読んでいないかは調べていない"
related: [IK-1380, IK-1381, IK-1382, IK-1383, IK-1384, IK-1385, IK-1386]
view_of: []
history: []
---

## 課題

日本語要約の材料に [[FORMULA_0]] の占位子のまま式が渡った。

## 発見の観点

seq 14508 ほか。後段が formulas の id を式 ID に書き換えた行が 20 件あった。

## 解決の観点

resolve_formula_placeholders を core/text_hygiene.py へ移し（services は委譲）、要約の材料も同じ正本で戻す。 占位子のチャンク 42 件で戻らない式 0。

## 一般化

派生表現（占位子）を戻す規則が別の層にあり、新しい消費者が戻さずに読む。
