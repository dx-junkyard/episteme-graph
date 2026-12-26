---
id: IK-1477
title: "LLM が部品に付けた概念名を整形の段が上書きして捨て、そのうえで「概念が 0 個」と警告して修復の依頼に載せていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "部品に概念名を付け、足りなければ LLM に直させる"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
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
    seq 24780 の応答は全部品に概念名を 3〜4 個付けていたが、次の修復の依頼（seq 24789）は 9 部品を 0〜1 個と数えた。検査の数え方は正しく、検査の前の enrichment._fill_concepts が、主張の概念と語彙の一致だけで concepts を作り直し、応答の値を捨てていた。修復後の応答も同じ段を通るので、出し直しても直らない。修復の引き金になった誤りは依存の循環で、この警告だけで修復が走ったわけではない。
generalization:
  level: general
  general_form: "前段に書かせた値を後段が別の出所の値で置き換え、足りないと前段に差し戻す"
pattern: contract-changed-one-side
discovery:
  perspective: [trace_walk]
  note: "頭脳から、概念名が 3 個あるのに 0〜1 個という警告が出るという報告を受けた。"
resolution:
  perspective: [carry_through]
  note: >-
    決定論で拾った名前を先に置き、LLM が付けた名前を後ろに残す。前提の概念も同じ。記号の除外は従来の規則を両方に掛ける。
  landed_in:
    - "src/episteme_graph/agents/component_assembly/enrichment.py"
    - "src/tests/agents/component_assembly/test_refiner_child_inputs.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実機での流し直し（警告が減り、概念名の質が保たれること）"
      - "分割した子の概念名は主張の概念だけから作り直すままで、親に付いた名前は引き継がない（既存の規則）"
related: [IK-1457]
view_of: []
history: []
---

## 課題

LLM が付けた概念名が保存されず、付けていないという警告だけが LLM に返っていた。

## 発見の観点

応答の値が、検査に届くまでのどこで消えるかを辿った（`trace_walk`）。

## 解決の観点

捨てずに後段まで運んだ（`carry_through`）。

## 一般化

検査の対象が、前段の出力そのものか、途中で作り直した値かを確かめる。後者なら、差し戻しても直らない。
