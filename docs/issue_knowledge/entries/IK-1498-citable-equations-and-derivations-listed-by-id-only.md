---
id: IK-1498
title: "部品の組み立てに、中身の無い式の ID と導出の ID だけが選択肢として並んでいた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "部品の根拠になる式と導出を、中身を見て選ばせる"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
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
    確認済み: 要求 25837・26080・26131・26314・26463 で、使える式の一覧のうち詳細の一覧に無い行は ID と役割だけだった。導出は ID の配列だけで、どの式からどの式へ進むかはどこにも無かった。入力の組み立ては、式の内容と導出の step を持ちながら渡していなかった。
generalization:
  level: repo_pattern
  general_form: "選択肢の全件を ID で並べ、内容は上限までの分にしか付けないので、選ぶ側が残りを名前から推測する"
pattern: available-but-unwired
discovery:
  perspective: [data_inspection, trace_walk]
  note: "要求の一覧どうしの差を取った。"
resolution:
  perspective: [carry_through]
  note: >-
    詳細の一覧に載らない式の行に、ラベル・原文の頭・短い要約を添えた。導出は型と、各 step の入力・出力・操作を 1 行で渡す。主張の並びは 1 行にまとめる。指せる ID の一覧と、式の詳細の上限は変えていない。足した分は入力の字数の予算に数える。
  landed_in:
    - "src/episteme_graph/agents/component_assembly/input_builder.py"
    - "src/episteme_graph/agents/component_assembly/prompt.py"
    - "src/episteme_graph/agents/component_assembly/schema.py"
    - "src/tests/agents/component_assembly/test_input_material_limits.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の論文での流し直し（要求の中身と出力が良くなるか）は未実施"
      - "増えた字数で、予算を超える論文の主張の一覧がどれだけ余分に間引かれるかは測っていない"
related: [IK-1469, IK-1476, IK-1479]
view_of: []
history: []
---

## 課題

詳細の上限から外れた式は ID だけが残り、導出も ID だけだった。LLM は中身を知らないまま根拠に選ぶことになる。DSL の組み立ての入力は、載せる式に要約があり同じ形ではなかった。

## 発見の観点

前の是正（IK-1469 / IK-1476）が一覧を全件・重複なしにした後に残ったものを見た。

## 解決の観点

上限を上げず、外れた分に短い説明を付けた。

## 一般化

許可リストに載せるなら、選べるだけの説明も添える。
