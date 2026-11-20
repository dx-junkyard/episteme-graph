---
id: IK-1194
title: "コロンの無い TeX の label キー（skewness-consistency など）を印字番号と見なし、式の表示名が「式 (skewness-consistency)」になる"
status: resolved
recorded_at: 2026-11-13
resolved_at: 2026-11-13
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "式を、論文に印字された番号で人に示す（番号が無ければ別の表示名に落とす）"
  layers: [graph_paper_layer, shared_infra]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: high
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — backend/core/display_projection.py の is_tex_label_key は TEX_LABEL_KEY_RE（コロンを含む
    eq:acf の形）だけを label キーと判定していた。TeX 経路の論文（arXiv:2407.01221 の equation_semantics の label）には
    skewness-consistency / delta-fourier / sigma0 / tdeltag-dhost のようにコロンの無いキーがあり、判定を素通りして
    theory_modules.schema.has_printed_label が真を返していた。入力の形の取りこぼし。構造軸は none（判定の正本は 1 箇所で、
    利用側はすべてそこを通る）。接続軸は none（正本を直せば利用側に届く。medium なのは利用側を全部は歩いていないため）。統制軸は none。
generalization:
  level: repo_pattern
  general_form: "識別子か人向けの番号かを 1 つの書式（区切り記号の有無）だけで見分け、その書式を取らない識別子を人向けの値として表示する"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: >-
    論文の図解の素材を実物（dev DB の見本の論文の採用 run）で組み立て、式の表示名の欄に label キーがそのまま入ることを見た。
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    判定の正本に TEX_LABEL_BARE_KEY_RE（空白の無い 1 語で英字が 3 字以上続く）を足した。印字番号（12 / 2.7 / A.3 / B1 / 3a）は
    英字が続かないので当たらない。利用側（理論モジュール・論文層・図解の素材）は正本を通るので個別には直していない。
  landed_in:
    - "backend/core/display_projection.py"
    - "backend/tests/test_tex_label_bare_key.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実画面（グラフレビュー・論文の順・理論モジュール）で、表示名が番号なしの扱いに落ちること"
      - "\\tag{Friedmann} のように語で印字する番号を使う論文（label キーと見なして番号なしに落ちる）"
related: [IK-0858]
view_of: []
history: []
---

## 課題

症状: TeX 経路の論文で、式の表示名に `\label` の名前がそのまま出る（「式 (skewness-consistency)」）。

原因: label キーの判定がコロンを含む形だけを見ていて、コロンの無いキーを印字番号として通していた。

## 発見の観点

実物の素材を読んだ（data_inspection）。fixture の式はコロン付きのキーだったので、テストでは見えなかった。

## 解決の観点

判定の正本 1 箇所を直した（single_point_fix）。面ごとに「番号らしくなければ出さない」を書き足す形にはしていない。
語で印字する番号（`\tag{…}`）を label キーと見なしてしまう副作用は残る。その場合は番号なしの表示名に落ちるだけで、誤った番号は出ない。

## 一般化

識別子と人向けの値が同じ欄に入るとき、片方の書式だけを見ていると、もう片方の書式ゆれが人向けに漏れる。
確かめ方は、実物の入力から欄の値を全件取り出し、人向けの値として読めないものが残らないかを見ること。
