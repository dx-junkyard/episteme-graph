---
id: IK-1297
title: "レーダーの起点のキーフレーズに ΛCDM の断片 CDM が入る"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "レーダーの起点から検索語を供給する"
  layers: [paper_radar]
classification:
  axes:
    processing: [input_handling]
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
    英字の語の切り出しがギリシャ文字に続く英字を独立語とみなした。
generalization:
  level: general
  general_form: "記号に続けて書かれた名前の一部を独立した語として切り出す"
pattern: substring-match-false-positive
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 3 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "strip_tex_for_phrases と固有名の取り出しで、ギリシャ文字・$・} に続く英字を断片として外す。修正重力の語が出ないのは中心命題が日本語のため（未是正）。"
  landed_in:
    - "backend/core/paper_discovery/radar.py"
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

レーダーの起点のキーフレーズに ΛCDM の断片 CDM が入る

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
