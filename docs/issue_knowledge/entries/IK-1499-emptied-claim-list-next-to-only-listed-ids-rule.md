---
id: IK-1499
title: "主張の一覧が予算で空になっても「一覧の ID だけを使う」と指示し、部分集合だと説明していた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "入力の大きさを抑えながら、根拠に使える主張を正しく伝える"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [budget]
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
    確認済み: b6a4c73c の要求では使える主張の一覧が空の配列で、同じ入力の採択主張には ID があった。間引きは採択主張と重複する行を先に外すので、全部が重複なら空になる。注記は部分集合を載せたと述べ、制約は使える ID の一覧だけから選べと書いていた。
generalization:
  level: repo_pattern
  general_form: "一覧を間引く処理と、一覧を唯一の選択肢とする指示が別々に書かれ、間引いた結果が指示と食い違う"
pattern: contract-changed-one-side
discovery:
  perspective: [data_inspection]
  note: "空の配列と注記・制約文を並べて読み、間引きの順を辿った。"
resolution:
  perspective: [explicit_contract]
  note: >-
    空になったときは欄ごと出さず、採択主張の ID を使うと書く。制約にも採択主張の ID が使えることを明記した。間引きの順と予算は変えていない。
  landed_in:
    - "src/episteme_graph/agents/component_assembly/prompt.py"
    - "src/tests/agents/component_assembly/test_input_material_limits.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の論文での流し直し（要求の中身と出力が良くなるか）は未実施"
related: [IK-1498, IK-1469]
view_of: []
history: []
---

## 課題

空の一覧と「一覧の ID だけを使う」が並び、文字どおり読むと主張を 1 つも根拠にできなかった。

## 発見の観点

要求の文面を通しで読んだ（`data_inspection`）。

## 解決の観点

間引いた結果に合わせて文面を分けた。

## 一般化

材料を間引く処理を足したら、その材料を指す指示文も空の場合で読む。
