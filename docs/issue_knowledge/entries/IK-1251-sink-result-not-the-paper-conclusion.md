---
id: IK-1251
title: "「論文全体の結果をまとめる」吸い込み口の結果が論文の結論ではなく入力の多い式になる"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/theory_module_layer_design.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "理論の構成図で論文の結果を示す"
  layers: [graph_review]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    結果の式に A層の system_level 手順の出力をそのまま使い、論文層の「導いたこと」（中心命題・直接の支持）を見ていなかった。
generalization:
  level: repo_pattern
  general_form: "要約の結論を、要約対象の上流で決まった結論ではなく機械手順の副産物で埋める"
pattern: upstream-loss-masked-downstream
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    goal_loop r1 のペルソナ（T1・T2・S2・S3）の実物での使い込みと、開発 DB の読み取りでの DTO の実測。
resolution:
  perspective: [carry_through]
  note: >-
    中心命題・直接の支持・診断の帰結に結ばれた式が吸い込み口の手順に入っていればそれを結果として最大 3 本優先し（result_source=thesis）、無ければ従来どおり。
  landed_in:
    - "backend/core/theory_modules/builder.py"
  verification:
    methods: [scratch_db, guardrail]
    unverified:
      - "画面の目視確認はしていない"
related: [IK-1207]
view_of: []
history: []
---

## 課題

「論文全体の結果をまとめる」吸い込み口の結果が論文の結論ではなく入力の多い式になる。結果の式に A層の system_level 手順の出力をそのまま使い、論文層の「導いたこと」（中心命題・直接の支持）を見ていなかった。

## 発見の観点

goal_loop r1 のペルソナの使い込み（uxsim/runs/goal_loop/r1/T1・T2・S2・S3）と、開発 DB の読み取りでサーバの外から関数を呼んだ DTO の実測。

## 解決の観点

中心命題・直接の支持・診断の帰結に結ばれた式が吸い込み口の手順に入っていればそれを結果として最大 3 本優先し（result_source=thesis）、無ければ従来どおり。

## 一般化

要約の結論を、要約対象の上流で決まった結論ではなく機械手順の副産物で埋める
