---
id: IK-1511
title: "論文の図解の作り直しで、前回の図に混ぜた番号の欄が出力に写され、出力が形の検査に通らなくなった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "照合の指摘を受けた図だけを直した版を得る"
  layers: [shared_infra]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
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
    接続軸 contract — 作り直しの要求は、指摘との対応のために図の中へ order を入れて見せるが、受け取る形は余分なキーを許さない。見せた形と受け取る形が違った。
generalization:
  level: general
  general_form: "入力で見せた例に出力の契約に無い欄が混じり、写した出力が丸ごと拒まれる"
pattern: contract-changed-one-side
discovery:
  perspective: [data_inspection, reproduction]
  note: "seq 25612 の応答は 8 枚すべてに order があり、出力の形（PlatesLLMWire）に通すと全部の図が余分なキーとして拒まれた。ほかの作り直しの応答には無い。"
resolution:
  perspective: [explicit_contract]
  note: >-
    番号は図の外側に plate_order として置き、図の中身は出力の形にあるキーだけにする。番号を出力に書かないことも要求に書く。
  landed_in:
    - "backend/core/visual_explainer/prompt.py"
    - "backend/tests/test_visual_explainer_builder.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実際の作り直しの結果（AI の呼び出しをしていない）"
      - "seq 25612 の作り直しが実際に捨てられたか（保存された版を見ていない）"
      - "閉じた形を強制する提供元ではこの写しは起きない（文字で返す経路の不具合）"
related: [IK-1466, IK-1506]
view_of: []
history: []
---

## 課題

照合の指摘による作り直しの応答が、番号の欄のために形の検査に通らない。この場合は前の版が残り、作り直しの 1 回が無駄になる。

## 発見の観点

応答を出力の形に通して拒まれる理由を見た（`data_inspection`・`reproduction`）。

## 解決の観点

見せる形を受け取る形に合わせた（`explicit_contract`）。

## 一般化

例として見せるデータは、受け取る形にそのまま通るものにする。
