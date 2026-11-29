---
id: IK-1294
title: "start_stage の流し直しが、前段の AI の段の成果が無いと黙って AI で補完する"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "非 LLM の段だけを流し直す"
  layers: [pipeline_a, lecture_studio, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [condition]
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
    統制寄りの欠落 — orchestrator は artifact の欠けを live 実行で補い、route は事前に知らせなかった。
generalization:
  level: general
  general_form: "利用者の操作の範囲を越える費用の発生が、同意なしに内部の補完で起こる"
pattern: scope-widened-silently
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 3 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "llm_stages_to_backfill で欠けた LLM 段を求め、allow_llm_backfill なしなら 409 + 事実文。admin.js は確認を取って送り直す。"
  landed_in:
    - "backend/api/routes/lecture_studio/pipeline.py"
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

start_stage の流し直しが、前段の AI の段の成果が無いと黙って AI で補完する

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
