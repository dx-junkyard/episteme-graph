---
id: IK-1500
title: "責務名の順で先頭になる「適用」の子が、制約や結果の式の振り分け候補を全部取っていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "粗い部品を責務ごとの子に分け、式を責務の合う子へ振り分ける"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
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
    確認済み: 振り分けの要求を集計すると、適用の子がある部品では、役割が結果・定義・制約の式にも適用が候補として付いていた。候補は責務名の昇順に式を取る処理が作り、適用は制約式と出力式の両方を受け付けるので、制約や導出の子より先に取る。
generalization:
  level: repo_pattern
  general_form: "複数の受け手が同じ対象を受け付けるとき、名前の並び順で先着を決めると、受け付ける範囲の広い受け手に偏る"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: "振り分けの要求で、候補の責務・式の役割・子の組み合わせを数えた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    適用を最後の受け手にし、式そのものの役割に合う子が 1 つだけあるときはその責務を候補にする。候補は参考のままで、決めるのは振り分けの判断。
  landed_in:
    - "src/episteme_graph/agents/component_assembly/granularity_analyzer.py"
    - "src/episteme_graph/agents/component_assembly/component_refiner.py"
    - "src/tests/agents/component_assembly/test_granularity_analyzer.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の論文での流し直し（要求の中身と出力が良くなるか）は未実施"
      - "候補の偏りが LLM の最終の振り分けをどれだけ動かしていたかは測っていない"
      - "制約の子が無い部品では、出力式の候補は導出か適用に付く"
related: [IK-1478, IK-1479]
view_of: []
history: []
---

## 課題

子の候補の責務が適用に偏り、振り分けの LLM に誤った手がかりを渡していた。

## 発見の観点

1 件の印象でなく全要求を集計した（`data_inspection`）。

## 解決の観点

受け付ける範囲の広い責務を後ろに回した。

## 一般化

先着で割り当てるなら、範囲の狭い受け手から順に取らせる。
