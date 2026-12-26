---
id: IK-1502
title: "段に集めたグラフで同じ 2 つの段が両向きの辺で結ばれ、どちらが先かが説明の入力に無かった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "理論の段を読む順にたどり、段の間で何が渡るかを説明する"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [information]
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
    確認済み: 要求に同じ 2 段の間の逆向きの辺が並んでいた。辺は step どうしのつながりを段へ集めて作るので、後の段の step が前の段の step に渡すと逆向きの辺になる。段の並びは決まった順で付いているのに、入力はそれが読む順だと述べていなかった。
generalization:
  level: repo_pattern
  general_form: "細かい単位の順序を粗い単位へ集めると循環が生じ、並びの意味を伝えないと順序が読めなくなる"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [data_inspection]
  note: "辺の一覧から逆向きの組を拾い、段の順の付け方をコードで確かめた。"
resolution:
  perspective: [carry_through, explicit_contract]
  note: >-
    段は読む順に並ぶと明記し、辺ごとに順方向か戻りかと、逆向きの相手の辺を添えた。辺そのものは減らしていない。
  landed_in:
    - "src/episteme_graph/agents/narrative_annotator/input_builder.py"
    - "src/episteme_graph/agents/narrative_annotator/prompt.py"
    - "src/tests/agents/narrative_annotator/test_stage_material_ik1501.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の論文での流し直し（要求の中身と出力が良くなるか）は未実施"
      - "段の集約が循環を作ること自体は残る（グラフの側の設計で、担当の外）"
related: [IK-1501]
view_of: []
history: []
---

## 課題

2 段の間に両向きの辺があり、説明が互いに矛盾し得た。

## 発見の観点

要求の辺を組にして数えた（`data_inspection`）。

## 解決の観点

情報を落とさず、向きの意味を入力に足した。

## 一般化

集約で順序が崩れるなら、元の順の根拠を一緒に渡す。
