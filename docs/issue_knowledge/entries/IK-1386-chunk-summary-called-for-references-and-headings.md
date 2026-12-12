---
id: IK-1386
title: "参考文献・謝辞・見出しだけ・字数で割った切れ端のチャンクにも日本語要約の LLM 呼び出しが出た"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §9"
feature_context:
  realizing: "中身の無い一節には要約を頼まない"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [budget]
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
    統制軸 budget — 呼び出しの母集合を選ばず、中身の判定を LLM（NONE を返させる）に任せて 1 回ずつ費やした。接続軸 information — チャンクがどのブロックの種類でできているかが要約の段に渡っていなかった。処理・構造は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "LLM に「該当しなければ NONE」と言わせる設計で、決定論で分かる除外を呼び出しの前に行わない"
pattern: external-budget-exceeded
discovery:
  perspective: [symptom_report, inventory]
  note: "seq 14618〜14634 ほか。4 本の全チャンクを規則で数えた。"
resolution:
  perspective: [order_and_budget, carry_through]
  note: >-
    チャンクに block_kinds を載せ、要約の前に summary_skip_reason で外す（既存のチャンクは本文の形で判定）。
  landed_in:
    - "backend/core/document_pipeline/chunker.py"
    - "backend/core/document_pipeline/chunk_summary.py"
    - "backend/tests/test_tex_lqg_material_ik1380.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "本文の形の判定（参考文献らしさ）は英語の論文でしか確かめていない"
      - "字数で割った切れ端は検索の鍵を持たなくなる"
related: [IK-1380, IK-1381, IK-1382, IK-1383, IK-1384, IK-1385, IK-1387]
view_of: []
history: []
---

## 課題

参考文献・謝辞・見出しだけ・字数で割った切れ端のチャンクにも日本語要約の LLM 呼び出しが出た。

## 発見の観点

seq 14618〜14634 ほか。4 本の全チャンクを規則で数えた。

## 解決の観点

チャンクに block_kinds を載せ、要約の前に summary_skip_reason で外す（既存のチャンクは本文の形で判定）。 既存 329 チャンク中 25 件を呼ばない。

## 一般化

LLM に「該当しなければ NONE」と言わせる設計で、決定論で分かる除外を呼び出しの前に行わない。
