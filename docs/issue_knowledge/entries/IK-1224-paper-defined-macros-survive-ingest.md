---
id: IK-1224
title: "論文が自分で定義したマクロ（\\H・\\mpls・\\td・\\L 等）の一部が取り込みで展開されずに保存され、式全体が描けなくなる"
status: open
recorded_at: 2026-11-26
resolved_at: null
sources:
  - "docs/features/shared_library_vision_design.md §12.7"
feature_context:
  realizing: "arXiv の TeX から式を取り出し、論文のマクロを開いた標準の LaTeX として保存する"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [unknown]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: low
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 処理軸 input_handling —— tex_archive._extract_simple_macros は 0・1 引数の \newcommand / \def だけを
    受け、2 引数以上・\DeclareRobustCommand・\newcommand* の一部の書き方・同梱でない .sty の定義を落とす。
    開発 DB では \td 79・\H 70・\mpls 60 回が未展開で残る（1 論文 2611.06330 が大半）。\H は KaTeX では地の文の
    アクセントなので数式中で式全体の解析が止まる。原文（MinIO）は今回読めず、どの書き方が落ちたかは未確認
    （接続軸 unknown）。
generalization:
  level: repo_pattern
  general_form: "原文の定義を限られた書き方だけ読み、読めなかった定義の使用箇所を未展開のまま保存する"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "開発 DB の knowledge_equations の命令を集計し、KaTeX が知らない命令を論文ごとに数えた（2026-11-26）。"
resolution:
  perspective: [pending]
  note: >-
    表示側の縮退だけ入れた: KaTeX が未定義と言った命令は名前を等幅で見せて残りの式を描く（意味を推測して
    置き換えない — \H を \mathcal{H} と決め打ちしない）。取り込み側の是正は、原文の定義の書き方を確かめてから
    展開器の受け付ける形を広げる（未着手）。
  landed_in:
    - "frontend/public/js/math-macros.js"
related: [IK-1220, IK-1221]
view_of: []
history: []
---

## 課題

症状: \H・\mpls などを含む式が描けず、所見では赤い生 TeX だった。

原因（仮説）: 取り込みの展開器が受け付けない書き方の定義が落ちている。原文は未確認。

## 発見の観点

開発 DB の保存値の集計（data_inspection）。

## 解決の観点

未解決（pending）。表示側の縮退のみ。

## 一般化

読めなかった定義は捨てずに、どの書き方が落ちたかを取り込みの記録に残す。
