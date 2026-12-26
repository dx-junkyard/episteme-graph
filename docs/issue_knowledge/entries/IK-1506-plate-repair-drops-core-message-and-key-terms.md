---
id: IK-1506
title: "論文の図解の作り直しの要求に、前回の結論の 1 文と鍵の用語が入っていなかった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "図解の不備だけを作り直しで直す"
  layers: [shared_infra]
classification:
  axes:
    processing: [none]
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
    接続軸 information — builder は生成の出力から結論の 1 文と鍵の用語を取り出して持っているのに、作り直しの要求を組む関数へは図の列だけを渡していた。処理・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "前回の結果を渡すときに主な列だけを渡し、同じ出力にあった残りの欄を落とす"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "seq 25584 と 25612 の要求を開くと、図の列はあるが core_message も key_terms も無い。24400 番台以降の作り直しの要求はどれも同じだった。検査の理由は鍵の用語を名指しするのに、何を選んだかが見えない。"
resolution:
  perspective: [carry_through]
  note: >-
    最初の作り直し（部分・全部落ちたとき）と、照合の指摘による作り直しの両方に、前回の結論の 1 文と鍵の用語を渡す。機械が 1 枚目の notes に足した「結論: …」の行は渡す前に外す（写されると、新しい結論の行と並んで残る）。作り直しの出力にこの欄が無ければ前回の値を使う。
  landed_in:
    - "backend/core/visual_explainer/prompt.py"
    - "backend/core/visual_explainer/builder.py"
    - "backend/tests/test_visual_explainer_builder.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実際の作り直しの結果（AI の呼び出しをしていない）"
related: [IK-1466, IK-1511]
view_of: []
history: []
---

## 課題

IK-1466 で前回の図を渡すようにしたが、同じ出力にある結論の 1 文と鍵の用語が落ちていた。作り直しで結論や用語が変わりうる（seq 24793 → 24810 の応答では鍵の用語が増えた）。

## 発見の観点

要求の控えから前回の区画を取り出し、応答の欄と突き合わせた（`data_inspection`）。seq 24926・25612 の応答は、機械が足した「結論: …」の行を notes に写していた。

## 解決の観点

builder が既に持っている値を要求まで運んだ（`carry_through`）。

## 一般化

前回の結果を渡すときは、出力の形のすべての欄を渡したかを見る。
