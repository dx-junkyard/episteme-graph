---
id: IK-1503
title: "装置を組むための同梱部品の別名が論文の概念の辞書に入り、無関係な文に概念として付いていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "主張の本文に現れる概念を、共通ライブラリの確定した語彙で見つける"
  layers: [pipeline_a, image_library_l]
classification:
  axes:
    processing: [none]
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
    確認済み: 3a1a271e の要求で、group averaging を述べる主張の概念が「平均化(n 回)」だった。この名前は同梱の信号処理部品にだけあり、別名 averaging を持つ。部品は確定済みで分野を持たない行として入り、辞書は分野の無い確定行を種別を問わず全部取り込んでいた。
generalization:
  level: repo_pattern
  general_form: "一つの置き場に用途の違う項目を足したとき、以前からの読み手が種別を絞らず、新しい項目を元の用途で使ってしまう"
pattern: entry-scope-mismatch
discovery:
  perspective: [data_inspection, trace_walk]
  note: "誤った概念の名前を同梱データで引き、辞書の取り込み条件を読んだ。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    辞書の材料から実験機の部品の 3 種別を外した。種別の集合は、記号の候補の規則が使う既存の定数を共有する。ライブラリの行は変えない。
  landed_in:
    - "backend/core/library/concept_dictionary.py"
    - "backend/tests/test_claim_concept_grounding_dictionary.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の論文での流し直し（要求の中身と出力が良くなるか）は未実施"
      - "既に保存された主張の概念は再解析まで残る"
      - "式・攻略の型の種別も辞書に入り得るが、誤った接地は見つけていないので変えていない"
related: [IK-1211, IK-1215]
view_of: []
history: []
---

## 課題

「group averaging」の文に、測定を N 回平均する部品の名前が概念として付いた。drift・offset・detector などの別名も同じ経路で当たり得た。

## 発見の観点

1 つの誤りから、辞書の取り込み範囲を遡った（`trace_walk`）。

## 解決の観点

語の照合は正しく働いていたので、照合ではなく辞書の範囲を直した。

## 一般化

共有の置き場に種別を足すときは、種別を絞らない読み手を数える。
