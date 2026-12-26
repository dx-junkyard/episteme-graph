---
id: IK-1404
title: "「論文の順」の章の主張の一覧で、同じ文の主張（親と同文の子）が 4 回並んだ"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/graph_paper_layer_design.md §18"
feature_context:
  realizing: "教員がグラフレビューの「論文の順」で、章ごとの主張を論文の順に読む"
  layers: [graph_paper_layer, graph_review]
classification:
  axes:
    processing: [none]
    structure: [representation]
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
    構造軸 representation — 主張の行は agent の主張 ID 単位で、親の主張と言い直しの無い atomic の子が同じ文のまま別行になる。表示の一覧の単位（文）と行の単位（主張 ID）が定義されていなかった（medium）。
generalization:
  level: repo_pattern
  general_form: "記録の単位（ID）と表示の単位（中身）が違うのに、記録の単位のまま一覧に並べ、同じ中身が繰り返し出る"
pattern: unit-of-work-undefined
discovery:
  perspective: [symptom_report, data_inspection]
  note: "LQG の論文で「論文の順」の章に同じ主張の文が 4 回並んだ（LQG 周回 C13・S3）。"
resolution:
  perspective: [single_point_fix]
  note: >-
    _build_paper が章ごとの主張を、空白を畳んで casefold した本文をキーに 1 行へ畳む。代表は DB の行に結ばれた主張を優先し、吊られるノードは合わせる。行（artifact・theory_claims）は消さない — 表示の一覧だけ。
  landed_in:
    - "backend/core/graph_paper_layer/builder.py"
    - "backend/tests/test_graph_paper_layer_core.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の 3 論文での見え方（反映後）"
      - "わずかに言い回しの違う主張（同一とは言えないため畳まない）"
related: []
view_of: []
history: []
---

## 課題

「論文の順」の章の主張の一覧に、同じ文の主張が 4 回並んだ。親の主張と、言い直しの無いまま残った atomic の子が別の行だった。

## 発見の観点

論文層 DTO の章の claims を読み、agent ID は別でも本文が同じ行が並ぶことを確かめた。

## 解決の観点

表示の一覧の単位を本文に定め、論文層 DTO の 1 箇所で畳んだ（行は消さない）。

## 一般化

記録の単位と表示の単位が違うときは、一覧を組む 1 箇所で表示の単位に畳む。記録は消さない。
