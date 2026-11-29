---
id: IK-1240
title: "層「式」の部品を共有しても entry_type が theory になり、結んだ式どうしの同一性を確かめる行が生まれない"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台の部品を共通ライブラリの候補に出す"
  layers: [learner_experience_b, concept_registry]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [none]
  axis_confidence:
    processing: low
    structure: low
    connection: high
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 contract — share.py の layer→entry_type の写像が、共通ライブラリの式の層（migration 101 の equation）より前に決めた theory のままだった。現れ方は source_document_ids に畳まれるだけで、同一性リンクの候補にならなかった。
generalization:
  level: general
  general_form: "片側（ライブラリ）の語彙が増えたのに、もう片側（共有の写像）が古い語彙のまま"
pattern: contract-changed-one-side
discovery:
  perspective: [data_inspection]
  note: "S2 が共有後のエントリを API で見て entry_type=theory、identity-candidates に結んだ式が無いことを確かめた。"
resolution:
  perspective: [carry_through]
  note: "層「式」は entry_type='equation'。share.link_instances が実在する式の現れ方だけを element_identity_links の候補（manual_curation）にする。既存の行は上書きしない。"
  landed_in:
    - "backend/core/workbench/schema.py"
    - "backend/core/workbench/share.py"
    - "backend/tests/test_workbench_fit_remediation.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実 DB での共有の通し（リンク作成）は未実施"
      - "既に theory で出た S2 の行は変えていない"
related: []
view_of: []
history: []
---

## 課題

層「式」の部品を共有しても entry_type が theory になり、結んだ式どうしの同一性を確かめる行が生まれない

## 発見の観点

S2 が共有後のエントリを API で見て entry_type=theory、identity-candidates に結んだ式が無いことを確かめた。

## 解決の観点

層「式」は entry_type='equation'。share.link_instances が実在する式の現れ方だけを element_identity_links の候補（manual_curation）にする。既存の行は上書きしない。

## 一般化

片側（ライブラリ）の語彙が増えたのに、もう片側（共有の写像）が古い語彙のまま（型 `contract-changed-one-side`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
