---
id: IK-1290
title: "後から来た論文の式を、成立済みの共通部品へ現れ方の候補として足す経路が無い"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "新しい論文を取り込むと共通ライブラリの既存部品に現れ方が増える"
  layers: [concept_registry, pipeline_a]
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
    接続軸 condition — 規則 ⑦ は集まりの digest からキーを作るため、新しい式が加わるとキーが変わり、確定済みの式は blocked で外れ残りが 1 論文になって候補を立てない。
generalization:
  level: general
  general_form: "集まりのキーが成員から導出され、成員が増えるとキーが変わって既存の確定エントリに辿り着かない"
pattern: available-but-unwired
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 3 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "entry_forms / derive_entry_attachments（コーパス全体・決定論）で成立済みエントリの一致形に骨格の段で一致する式をリンク候補にし、retire_unproduced は attached を倒さない。65a867f6 は骨格の一致が無く（平坦 FRW・z 形の CPL）0 件のまま。"
  landed_in:
    - "backend/core/library/equation_groups.py"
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

後から来た論文の式を、成立済みの共通部品へ現れ方の候補として足す経路が無い

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
