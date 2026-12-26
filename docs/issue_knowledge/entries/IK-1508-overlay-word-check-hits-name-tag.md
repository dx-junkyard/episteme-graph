---
id: IK-1508
title: "論文の図解の検査が、「名札」の中の「札」を絵の札への言及と数えて作り直しを頼んだ"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "札の無い図の原稿が、無い札の話をしていないかを確かめる"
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
    処理軸 logic — 「ピン」には前後の字の境界を置いたのに、「札」は素の部分一致のままだった。
generalization:
  level: general
  general_form: "短い検査語を素の部分一致で探し、より長い語の一部に当てて誤検出する"
pattern: substring-match-false-positive
discovery:
  perspective: [data_inspection]
  note: "seq 26548 の作り直しの理由に「札の無い図の原稿が札と言う」「札を何度も言う」が付いていたが、前回の原稿の「札」は全部「名札」だった。作り直しは「名札」を「名前」に言い換え、図の言葉が変わった。"
resolution:
  perspective: [single_point_fix]
  note: >-
    「札」も前後が漢字なら数えない（「札付き」は数える）。「スピン」の中の「ピン」は IK-1405 の境界で既に当たらず、今回の控えにも当たった例は無かった。
  landed_in:
    - "backend/core/visual_explainer/validator.py"
    - "backend/tests/test_visual_explainer_validator.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "「各札」のように漢字に続く本当の言及は見逃す"
      - "「確かめられた」など、ほかの検査語の部分一致（IK-1512 に分けた）"
related: [IK-1405, IK-1512]
view_of: []
history: []
---

## 課題

線に付ける名前のたとえとして「名札」と書いた原稿が、絵の札の話と読まれて作り直しの理由になった。

## 発見の観点

作り直しの理由と原稿を並べ、当たった語の前後を全部の控えで見た（`data_inspection`）。

## 解決の観点

数える関数の境界を直した（`single_point_fix`）。

## 一般化

検査語の 1 つに境界を足したら、同じ並びの残りの語にも要るかを見る。
