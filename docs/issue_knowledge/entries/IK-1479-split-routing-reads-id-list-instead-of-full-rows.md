---
id: IK-1479
title: "分割後の振り分けが ID 一覧用の行を材料にし、主張は 200 字で切れて確度が無く、入力の上限から外れた式は要約も本文も無かった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "判定のつかない式と主張を、分割後のどの子に置くか LLM に選ばせる"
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
    振り分けの依頼の控えでは、本文がちょうど 200 字で切れた主張と、要約の無い式（seq 24791・24827・24832・25064・25070・25211）があり、すべての主張の理由に「確度が 0.8 未満」と書かれていた。refiner は ID 一覧（available_claims / available_equations）を先に読み、主張では後の詳しい行を捨てる。一覧の行は本文を 200 字で切り、確度の欄を持たないので 0 と数えられる。式は上限（既定 24 本）から外れたものが一覧の行だけになる。
generalization:
  level: general
  general_form: "番号の確認用に削った一覧を、中身を読んで判断する処理の材料に流用する"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, trace_walk]
  note: "頭脳から、要約の無い式と途中で切れた主張が混じるという報告を受けた。"
resolution:
  perspective: [carry_through]
  note: >-
    振り分け用に、全主張の全文と確度・全式の意味の行を別に持たせる。組み立てのプロンプトには載せないので入力の大きさは変わらない。一覧の本文は文の境界で切り、切った印を付ける。
  landed_in:
    - "src/episteme_graph/agents/component_assembly/input_builder.py"
    - "src/episteme_graph/agents/component_assembly/schema.py"
    - "src/episteme_graph/agents/component_assembly/component_refiner.py"
    - "src/tests/agents/component_assembly/test_refiner_child_inputs.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実機での流し直し"
      - "AI が作った主張は確認待ちの印を持つので、確度が高くても従来どおりすべて LLM の振り分けに回る（呼び出しは減らない）"
      - "式の詳しい行が全件そろうことで、子の式の役割の決まり方が変わりうる"
related: [IK-1469, IK-1465, IK-0792]
view_of: []
history: []
---

## 課題

振り分けの依頼に、途中で切れた主張と、ID だけの式が混じっていた。確度の理由も事実と違っていた。

## 発見の観点

欠けた欄がどの行から来たかを辿った（`data_inspection` / `trace_walk`）。

## 解決の観点

全文を振り分けまで運び、一覧は一覧のままにした（`carry_through`）。

## 一般化

大きさの都合で削った一覧には用途が付いている。別の処理が読むときは、削られた欄が判断に要らないかを確かめる。
