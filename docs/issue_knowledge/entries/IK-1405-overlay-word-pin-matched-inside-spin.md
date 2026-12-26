---
id: IK-1405
title: "図解の読み上げ原稿の検査語「ピン」が「スピン」「スピンネットワーク」の中に当たり、作り直しの理由になった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/paper_visual_explainer_design.md §20"
feature_context:
  realizing: "AI が作った論文の図解の原稿を、札（overlay）の有無と食い違わないか機械検査する"
  layers: [exposition_e, shared_infra]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 札を指す語の検査が素の部分一致で、カタカナの語の中の「ピン」（スピン）を札の言及と数えた。
generalization:
  level: general
  general_form: "短い検査語を素の部分一致で探し、より長い語の一部に当てて誤検出する"
pattern: substring-match-false-positive
discovery:
  perspective: [symptom_report, data_inspection]
  note: "ループ量子重力の論文の図解が、原稿に札が無いのに毎回作り直しの理由（札の語の残り）に掛かった（LQG 周回）。原稿の「スピンネットワーク」が当たっていた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    validator.overlay_word_count が数える 1 箇所にし、「ピン」は前後がカタカナのときは数えない。_overlay_narration_meta と composition_issues の両方がこれを通る。
  landed_in:
    - "backend/core/visual_explainer/validator.py"
    - "backend/tests/test_visual_explainer_validator.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実機での作り直しの回数の変化（LLM の live 呼び出しなし）"
      - "漢字・ひらがなに挟まれた語の中の誤検出（カタカナ以外は判定しない）"
related: []
view_of: []
history: []
---

## 課題

図解の読み上げ原稿の「札を指す語」の検査が、「スピン」「スピンネットワーク」の中の「ピン」に当たっていた。スピンを扱う論文の図解が毎回作り直しの理由に掛かった。

## 発見の観点

作り直しの理由と原稿を突き合わせ、札が無いのに札の語の検査が当たっていることを確かめた。

## 解決の観点

検査語の照合を 1 箇所の関数に集め、カタカナの語の一部には当てない境界を置いた。

## 一般化

短い検査語は語の境界を見て照合する。素の部分一致は長い語の一部に当たる。
