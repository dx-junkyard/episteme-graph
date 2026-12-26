---
id: IK-1422
title: "役割判定の span が略語の点（i.e.）で割られ、主語の無い断片「if γ is a loop.」が主張の採否に回っていた"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "段落を役割ごとの span に分け、主張の採否の単位にする"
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
    処理軸 logic — 文分割の正本（sentence_split）は略語の点を文の終わりにしないが、LLM が返した span の境界はその規則を通らず、略語で切れた span がそのまま後段に渡っていた。
generalization:
  level: general
  general_form: "決定論の正本が持つ分割規則を、LLM が出した境界には適用せず、同じ規則が経路ごとに効いたり効かなかったりする"
pattern: rule-enforced-per-surface
discovery:
  perspective: [symptom_report, data_inspection]
  note: "頭脳 M5 の報告（F10・seq 17487・2611.39722 tex_b42）。要求の材料の Previous Span / Current Span で、略語の後で切れていることを確かめた。"
resolution:
  perspective: [canonical_source, single_point_fix]
  note: >-
    rhetorical_role/repair.py の _parse_block_annotation の後段に merge_abbreviation_splits を置き、文分割の正本と同じ略語の表（NON_TERMINAL_ABBREVIATIONS）で、略語で終わり本文で隣接する逐語の span どうしを 1 つに結ぶ（役割は両方・主張の候補はどちらか）。
  landed_in:
    - "src/episteme_graph/agents/rhetorical_role/repair.py"
    - "src/tests/agents/rhetorical_role/test_abbreviation_merge_ik1422.py"
  verification:
    methods: [guardrail]
    unverified:
      - "既存の run の span は再解析まで変わらない"
related: [IK-0393]
view_of: []
history: []
---

## 課題

役割判定の span が略語の点（i.e.）で割られ、主語の無い断片「if γ is a loop.」が主張の採否に回っていた。

## 発見の観点

頭脳 M5 の報告（F10・seq 17487・2611.39722 tex_b42）。要求の材料の Previous Span / Current Span で、略語の後で切れていることを確かめた。

## 解決の観点

rhetorical_role/repair.py の _parse_block_annotation の後段に merge_abbreviation_splits を置き、文分割の正本と同じ略語の表（NON_TERMINAL_ABBREVIATIONS）で、略語で終わり本文で隣接する逐語の span どうしを 1 つに結ぶ（役割は両方・主張の候補はどちらか）。

## 一般化

決定論の正本が持つ分割規則を、LLM が出した境界には適用せず、同じ規則が経路ごとに効いたり効かなかったりする。
