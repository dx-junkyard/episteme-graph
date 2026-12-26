---
id: IK-1507
title: "論文の図解の「扱っていない範囲」の札が、「扱った範囲」の札と 1 字しか違わないため同じ札として落ちた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "限界の図で、扱った範囲と扱っていない範囲を札で示す"
  layers: [shared_infra]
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
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 札の重複の判定が文字列の近さの割合だけを見ており、違う 1 字が意味の中身である対句を同じ文と数えた。接続の軸は見たが、欄の受け渡しは正しい。
generalization:
  level: general
  general_form: "文字列の近さの割合だけで重複と判定し、1 字の違いが中身である対句を片方落とす"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [data_inspection, reproduction]
  note: "起票時の見立ては「target が空の outside 札が落ちる」。控えの応答にあった target が空の outside 札 26 枚を検査の関数に通すと、落ちたのは seq 26339 の 1 枚だけで、空の target ではなく「エネルギーの 1 乗で効く型」と「2 乗で効く型」の近さが原因だった。"
resolution:
  perspective: [single_point_fix]
  note: >-
    割合に加えて、意味を担う文字（漢字・カタカナ・英数字）の並びが同じときだけ同じ札とみなす。活用や助詞だけの違いは従来どおりまとめる。
  landed_in:
    - "backend/core/visual_explainer/validator.py"
    - "backend/tests/test_visual_explainer_validator.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "意味を担う文字が違う言い換えの札が 2 枚残る場合の見え方"
      - "肯定と否定だけが違う対句（意味を担う文字が同じ）は、割合が高ければまだまとめられる"
related: [IK-1466]
view_of: []
history: []
---

## 課題

照合の指摘による作り直し（seq 26350）に渡る前回の図から、限界の図の「扱っていない範囲」の札が消えていた。保存される図でも同じ札が落ちる。

## 発見の観点

前後の応答と要求の札を突き合わせて消えた札を探し（`data_inspection`）、検査の関数に通して落ちる条件を再現した（`reproduction`）。

## 解決の観点

重複の判定の 1 箇所を直した（`single_point_fix`）。直した検査に 26 枚を通すと 1 枚も落ちない。

## 一般化

対になる項目の重複の判定では、違いの量ではなく、違う所が何かを見る。
