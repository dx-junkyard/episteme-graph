---
id: IK-1476
title: "部品生成に渡す導出 ID の一覧に、導出ごとに振り直される step_001 … が親の導出なしで並び、同じ ID が何度も出ていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "部品がどの導出に拠るかを、実在する ID で指させる"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [representation]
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
    seq 24710 の一覧は 82 件中 26 種、24780 は 111 件中 30 種、24703 は 121 件中 27 種だった。一覧の組み立てが chain と step の ID を平らに足していた。部品の linked_derivation_ids を読む側（refiner・aligner）は chain の ID としか照合せず、控えの応答も chain の ID だけを使っていた。
generalization:
  level: general
  general_form: "内側でだけ一意な ID を、外側の一覧に所属なしで並べるため、同じ名前が複数の実体を指す"
pattern: id-unique-only-within-inner-scope
discovery:
  perspective: [data_inspection]
  note: "頭脳から、一覧の step ID が重複していて指せないという報告を受けた。"
resolution:
  perspective: [representation_change]
  note: >-
    一覧は重複のない chain の ID だけにする。step は導出の成果の側に残っている。
  landed_in:
    - "src/episteme_graph/agents/component_assembly/input_builder.py"
    - "src/tests/agents/component_assembly/test_refiner_child_inputs.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実機での流し直し"
related: [IK-1469]
view_of: []
history: []
---

## 課題

導出 ID の一覧の大半が、どの導出のものか分からない step の番号だった。

## 発見の観点

一覧の件数と種類の数を比べ、読み手が何と照合するかを確かめた（`data_inspection`）。

## 解決の観点

読み手が使える ID だけを渡した（`representation_change`）。グラフの側は親の導出を付けた形を別に持つので、変えていない。

## 一般化

指せる ID の一覧を渡すときは、それを受け取る側の照合の単位に合わせる。
