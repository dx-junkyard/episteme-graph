---
id: IK-1493
title: "行末のハイフンで割れた語の後半が実在の語に数えられ、同じ形に割れた合字の語（「a nite set」）が戻らなかった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "PDF の文字層で抜けた合字が、本文のどこでも元の語に戻る"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 断片が文字層に単独で現れるなら実在の語とみなして戻さない、という歯止めに、行をまたいで割れた語の後半（defi- / nite）が数えられていた。3 字以上の断片で、元の語が 1 つに決まるのに戻らない理由は、この歯止めしか残らない。合成の文字層で同じ結果が出た。
generalization:
  level: repo_pattern
  general_form: "実在するかの確認に、版面の都合で割れた断片を証拠として数える"
pattern: completion-defined-by-proxy
discovery:
  perspective: [data_inspection, reproduction]
  note: "gr-qc/9505006 の本文で、defined や first は戻っているのに nite だけが残っていた。戻さない条件を 1 つずつ当てた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    実在の語の一覧から、行末がハイフンの行の最後の語と、次の行の最初の語を外す（つないだ形は別の行にある）。ほかの場所に単独で現れる語は、従来どおり書き換えない。
  landed_in:
    - "backend/core/document_pipeline/pdf_ligatures.py"
    - "backend/tests/test_tex_structure_ik1486.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実物の PDF の文字層（手元に無い。nite が行またぎで割れて現れることは、戻らなかった理由からの推論）"
      - "2 字の断片（find の nd・five の ve）は、長さの下限により戻らない（意図した歯止め）"
      - "「modi ed」「coe cients」は別の理由で残る（IK-1494）"
related: [IK-1454, IK-1494]
view_of: []
history: []
---

## 課題

「a nite number of ways」「nite dimensional」が 6 か所以上で残った。

## 発見の観点

戻った語と残った語を並べ、分かれ目の条件を探した（`data_inspection`）。

## 解決の観点

歯止めは残し、証拠の数え方だけを直した。

## 一般化

「実在する」の証拠は、その語が語として書かれた場所から取る。
