---
id: IK-1473
title: "最初の見出しより前にある本文が図解の素材の節に入らず、導入と結果が見出しなしで始まる論文で逐語引用が取れなかった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "論文の本文を根拠に図解を作り、引用と数値を原文と照合する"
  layers: [shared_infra]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 節の本文を節の ID を持つブロックだけから組んでいた。接続軸 information — 構造化は見出しの前の本文を節なしのブロックとして残していたのに、素材を組む段がそれを黙って落とし、取りこぼしの記録にも現れなかった。見出しが 1 つも無い論文には仮の節が置かれるが、後ろに 1 つでも見出しがあると置かれない。
generalization:
  level: general
  general_form: "所属の無い要素を所属ごとの集計だけで拾うと、要素は残っているのに後段から見えなくなる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, trace_walk]
  note: "seq 24893 の素材表で節が Methods と Acknowledgements の 2 件だけで、主張の節の欄が空だった。同じ論文の式の要求（seq 24711 など）では、導入のブロックの節が None だった。"
resolution:
  perspective: [carry_through]
  note: >-
    素材を組む段で、最初の節より前にある節なしの本文を仮の節として先頭に載せ、引用と数値の照合先、主張と式の節にも使う。表紙・後付け・参考文献の印や種別のものは入れない。構造化の結果は変えない。
  landed_in:
    - "backend/core/visual_explainer/material.py"
    - "backend/tests/test_visual_explainer_material_excerpt.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の論文（seq 24893 の論文）の構造化の結果での素材表（DB を読んでいない。合成の構造で確かめた）"
      - "直した素材で作り直した図の質（AI の呼び出しをしていない）"
      - "表紙の印の付かない経路（PDF）で、題や所属の文字列が仮の節に混じる程度"
      - "節の数が上限いっぱいの論文で末尾の節が 1 つ外れる影響"
      - "節の ID だけを見るほかの段（骨格・学ぶ単位など）での同じ取りこぼし"
related: [IK-1465, IK-1444]
view_of: []
history: []
---

## 課題

Nature 形式の論文は、導入から結論までが見出しなしで続き、見出しは Methods と Acknowledgements だけだった。素材の節もその 2 つだけになり、
図解は導入と結果の文を引用できなかった。TeX の要旨も同じ理由で素材に入っていなかった。

## 発見の観点

要求の素材表で節の一覧と主張の節の欄を見て（`data_inspection`）、前の段の要求に残るブロックの節まで辿った（`trace_walk`）。

## 解決の観点

落ちていた本文を、受け取る側で節として扱った（`carry_through`）。

## 一般化

所属ごとに束ねるときは、所属の無い要素の行き先を決めておく。
