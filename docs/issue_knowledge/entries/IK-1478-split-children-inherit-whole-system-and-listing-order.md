---
id: IK-1478
title: "分割した子部品が、式群全体への一括操作を式 1 本の共有だけで引き受けて全式を入力に持ち、依存の向きと入出力は式のつながりではなく並び順で決まっていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "大きい部品を、操作や責務ごとの子部品に分ける"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [target]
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
    分割の規則を読み、部品グラフの依頼（seq 25083・25125・25214）と照らした。入力が 66 本と 73 本の子（comp_007__op3・comp_003__op1）は名前が記号の列で、これは一括操作（system_level）の step だけが持つ消去・保持の記号から付く。部品との結び付けは式を 1 本でも共有すれば成り立ち、一括操作はほぼ全式を持つので、必ずどれかの部品に付く。子どうしの依存は無条件に「後の子が前の子に依存」で、25214 では eq_rg を作る Define が、それを使う Derive に依存していた。責務分割の子は式の 1 本目を入力、全部を出力としていたので、式が 1 本なら両方が同じになる。IK-0728 の「無関係な式の束」のうち、原因を確認できた部分。
generalization:
  level: repo_pattern
  general_form: "共有が 1 つあれば関係ありとする規則に、全体を対象にする項目を混ぜるため、その項目が無関係な相手に付く"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection, trace_walk]
  note: "頭脳から、全式を入力に持つ子・入出力が同じ子・向きが逆の依存の実例を受けた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    一括操作は、部品が導出 ID で指したときだけその部品の操作に数える。隣り合う子の依存は、式のつながりが逆向きだけを示すときに向きを入れ替える。責務分割の子は同じ式を入力と出力の両方に書かない。
  landed_in:
    - "src/episteme_graph/agents/component_assembly/component_refiner.py"
    - "src/tests/agents/component_assembly/test_refiner_child_inputs.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実機での流し直し（子の数と名前の変化）"
      - "主張を持たない子（comp_014__r1・r2）は残る。式だけの子を立てない規則にするかは IK-0728 の分割の単位の問題"
      - "責務分割の子の input / output_equation_ids は、式の並び順で最後を出力とするまま"
      - "LLM が一括操作の ID を選んだ部品は、従来どおり全式を持つ"
related: [IK-0728, IK-1469]
view_of: []
history: []
---

## 課題

分割した子に、部品と関係のない数十本の式が入力として付き、定義の子が導出の子に依存し、入力と出力が同じ式の子があった。

## 発見の観点

報告された子の入出力と依存を並べ、付け方の規則まで辿った（`data_inspection` / `trace_walk`）。

## 解決の観点

三つとも、式の中身ではなく共有の有無や並び順で決めていた箇所だったので、それぞれの規則を直した（`single_point_fix`）。理論モジュール層は同じ一括操作を初めから成員に数えていない。

## 一般化

「1 つでも共有すれば関係あり」とする規則は、全体を対象にする項目が混ざった時点で成り立たない。
