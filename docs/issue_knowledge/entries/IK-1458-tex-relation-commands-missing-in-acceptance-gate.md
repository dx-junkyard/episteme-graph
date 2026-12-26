---
id: IK-1458
title: "完全な TeX の式が、関係の命令（\\simeq・\\le・\\lesssim・矢印）を受理判定が知らないために「未解析」とされ、主張の根拠に使えなくなっていた"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX 原稿の式を完全な抽出として受け入れ、主張や導出の根拠に使う"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [aggregation]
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
    受理判定の関係命令の並びに別名と矢印が無く、等号も無い式が最後の分岐（未解析）に落ちることをコードで確認した。実物は seq 22344・22359・24259・24272・24681 で、TeX 経路の未解析はこれで尽きる。構造軸 aggregation — 行内の式を分ける側は別の並びを持ち、そちらには別名があった。接続軸は none — 印は後段へ正しく伝わり、伝わった印の元が誤っていた。
generalization:
  level: repo_pattern
  general_form: "同じ語彙を二か所が別々に持ち、片方だけが別名を知らないため、正しい入力が『形が分からない』側に落ちる"
pattern: duplicate-canonical-sources
discovery:
  perspective: [data_inspection]
  note: "依頼文に TeX の式が完全な形で載っているのに抽出の状態が unparsed だった。"
resolution:
  perspective: [canonical_source, single_point_fix]
  note: >-
    関係命令の並びを schema に一つ置き、受理判定と行内の式の分割が共有する。受理判定は矢印などを足す。行内の候補の選び方は変えていない。
  landed_in:
    - "src/episteme_graph/agents/equation_semantics/acceptance_gate.py"
    - "src/episteme_graph/agents/equation_semantics/schema.py"
    - "src/episteme_graph/agents/equation_semantics/input_builder.py"
    - "src/tests/agents/equation_semantics/test_repair_budget.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実機で解析し直した式が根拠として使われること"
      - "関係の記号を一つも持たない TeX の式（演算子だけの表示式）は未解析のまま"
      - "著者が独自に定義した関係の命令"
      - "`\\in`（属する）だけで書かれた TeX の式（2026-12-26 の運転の seq 25058 で未解析のまま）"
      - "文中の「i)」のような片括弧を含む TeX の式が一部だけ取れた扱いになること（seq 25081）"
related: [IK-1457]
view_of: []
history: []
---

## 課題

TeX 原稿から取った式が、文字は完全なのに「未解析」と印を付けられて意味づけに渡っていた。未解析の式は出典の質が「一部」とされ、
主張の根拠に使えない。

## 発見の観点

依頼文の式の本文と抽出の状態を見比べた（`data_inspection`）。TeX 経路で未解析の式はどれも等号が無く、関係が別名の命令か矢印だった。

## 解決の観点

二つに分かれていた関係命令の並びを一つにした（`canonical_source`）。実物の式の形をテストに置いた。

## 一般化

同じ語彙を読む処理が複数あるときは、片方の漏れが「知らない形」として現れる。もう片方の並びを見れば漏れが分かる。

## 2026-12-26 の流し直しでの確認

効いた。同じ式が、是正前の要求（seq 24681）では未解析、今回の要求（24706）では完全と付いていた。`\simeq`・`\le`・`\lesssim` を持つ
ほかの式（24714・24862・24974・25086）も完全になった。

残り: `\in` だけの式（25058）は関係の並びに無く、今も未解析になる。24821・25028 は関係の記号を持たない式で、起票時に残すと書いた範囲。
24895 はマクロ定義の残骸（IK-1463）。25081 は式の中の文「type i)」の片括弧で括弧が釣り合わないと読まれ、完全にならなかった（別の判定）。
解析後に根拠として使われたかは要求の控えからは確かめていない。
