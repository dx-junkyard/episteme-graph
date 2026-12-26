---
id: IK-1501
title: "グラフの段の説明を書く材料が空になり、概念はどの段も同じ先頭の数件だった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "理論の段ごとに、論文の中での役割を読み手に説明する"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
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
    確認済み: 要求 25923・26332・26475 で、段の説明文が無く、概念は全段で同じだった。説明文は式の ID を差し込んだ定型文なので読み手向けの整形で落ち、代わりの材料が渡っていなかった。段は多くの step を集めたもので、概念は集めた列の先頭から取るため、共通の頭が並ぶ。
generalization:
  level: repo_pattern
  general_form: "集約した単位の説明を各一覧の先頭から取ると、どの単位にも同じ共通部分が出て、違いを表す部分が落ちる"
pattern: available-but-unwired
discovery:
  perspective: [data_inspection, trace_walk]
  note: "要求の段の欄を並べ、整形と集約の処理を辿った。"
resolution:
  perspective: [carry_through]
  note: >-
    段に紐づく主張の本文と式の要約を渡し、ほかの段に無いものから順に並べる。全段に共通の概念は共通の欄に分けた。グラフは変えない。
  landed_in:
    - "src/episteme_graph/agents/narrative_annotator/input_builder.py"
    - "src/episteme_graph/agents/narrative_annotator/agent.py"
    - "src/episteme_graph/agents/narrative_annotator/prompt.py"
    - "src/episteme_graph/agents/narrative_annotator/schema.py"
    - "backend/core/document_pipeline/orchestrator.py"
    - "src/tests/agents/narrative_annotator/test_stage_material_ik1501.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の論文での流し直し（要求の中身と出力が良くなるか）は未実施"
      - "式の要約が解析に失敗した式では、材料は空のまま"
related: [IK-1015, IK-0753, IK-1502]
view_of: []
history: []
---

## 課題

段の説明を書く LLM に、段を見分ける材料が無かった。

## 発見の観点

前の是正（IK-1015）が機械文を外した後の入力を読んだ。

## 解決の観点

機械文を戻さず、前段が既に持つ主張と式の要約をつないだ。

## 一般化

材料を外す是正をしたら、外した後に何が残るかを見る。
