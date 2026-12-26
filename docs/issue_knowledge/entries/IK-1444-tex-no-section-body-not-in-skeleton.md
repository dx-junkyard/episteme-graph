---
id: IK-1444
title: "節の見出しの無い TeX 論文（レター形式）は sections が空で、論文の骨格の入力に本文が届かず題からの推定になり、「論文の順」が空になった"
status: resolved
recorded_at: 2026-12-12
resolved_at: 2026-12-12
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "節の見出しを持たない短い論文でも、本文を材料に論文の骨格と論文の順が組まれる"
  layers: [pipeline_a, graph_paper_layer]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 文書構造が「節に属する本文」しか表せず、見出しの無い論文の本文はどの節にも属さなかった。接続軸 information —
    節単位で入力を組む後段（paper_skeleton・論文層の章の背骨）へ本文が届かず、骨格は「入力にはタイトルしかなく」と題から推定した。
generalization:
  level: repo_pattern
  general_form: "後段が「入れ物（節）」単位で材料を集めるとき、入れ物を持たない入力の中身が黙って材料から落ちる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: "LQG 周回 第 4 周: ABCK（レター形式）の中心の問いが「タイトルからの推定」で、論文の順が空だった。"
resolution:
  perspective: [representation_change, carry_through]
  note: >-
    tex_archive._attach_implicit_section が、節が 1 つも無いとき本文のブロックを見出しなしの 1 つの節に入れる（見出しのブロックは作らない）。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_implicit_section.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "PDF 経路で節の見出しの無い論文（GROBID が節を返さない場合）"
      - "見出しの無い節が論文の順の画面でどう見えるか（見出しなしの章の表示）"
related: [IK-1446]
view_of: []
history: []
---

## 課題

節の見出しの無い論文（ABCK）は sections が空で、論文の骨格の入力に本文が届かず題からの推定になり、論文の順が空になった。

## 発見の観点

LQG 周回 第 4 周の症状報告。

## 解決の観点

本文のブロックを見出しなしの 1 つの節に入れる。実機: ABCK で節 1・本文 46 ブロックが節に入り、骨格が本文由来になった。

## 一般化

入れ物単位で材料を集める後段では、入れ物を持たない入力の中身が黙って落ちる。
