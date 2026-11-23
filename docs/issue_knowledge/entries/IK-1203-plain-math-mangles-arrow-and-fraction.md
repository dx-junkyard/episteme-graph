---
id: IK-1203
title: "数式を札のラベル用の平文にするとき、矢印の命令の先頭が削られ、分数が「frac…」の語になる"
status: resolved
recorded_at: 2026-11-23
resolved_at: 2026-11-23
sources:
  - "docs/features/theory_architecture_diagram_design.md"
feature_context:
  realizing: "式の記号を平文に落として、部品の札の名前に使う"
  layers: [graph_review]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: high
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — backend/core/theory_modules/schema.py の plain_math で、右括弧様の命令の除去に語の境界が無く、より長い矢印の命令の先頭を食った。分数は波括弧の入れ子を扱えなかった。入力の記法の扱いの不良で、他の軸は none。型は部分文字列一致の誤検出に近いが、照合ではなく置換である点が違うため確信度は中程度（辞書の型としては近似）。
generalization:
  level: repo_pattern
  general_form: "記法の置換規則に語の境界と入れ子の扱いが無く、短い命令が長い命令の先頭に当たる"
pattern: substring-match-false-positive
discovery:
  perspective: [data_inspection]
  note: "札のラベルの主役になって表面化し、実物の教材の式から作られたラベルを読んで見つかった。"
resolution:
  perspective: [single_point_fix]
  note: "矢印・関係記号を記号表に足し、左右の括弧命令に境界を付け、分数を入れ子込みで「分子/分母」に開いた。"
  landed_in:
    - "backend/core/theory_modules/schema.py"
    - "backend/tests/test_theory_architecture_core.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "実物の教材に現れる全記法を網羅した確認"
      - "教員本人のブラウザでの目視は未実施"
related: []
view_of: []
history: []
---

## 課題

症状: 矢印が「arrow」に、分数が「frac…」の語になる。

原因: 置換に語の境界が無く、分数は入れ子に未対応だった。

## 発見の観点

実物から作ったラベルを読んだ（data_inspection）。

## 解決の観点

置換規則を直した（single_point_fix）。テストを置いた。

## 一般化

記法の置換は、長い命令の先頭に短い命令が当たらないよう境界を付け、入れ子の形を扱えるか確かめる。
