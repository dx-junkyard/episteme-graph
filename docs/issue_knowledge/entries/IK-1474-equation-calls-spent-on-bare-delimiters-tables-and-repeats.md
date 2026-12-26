---
id: IK-1474
title: "式の意味づけで、括弧 1 つだけのブロック・表の見出しのセル・同じ段落に二度出た同じ式にも LLM を 1 件ずつ使っていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "式の候補ごとに意味と役割を LLM で読む"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [none]
    governance: [budget]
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
    依頼と応答の控えを式ごとに並べた。「)」だけの式ブロック 6 件（seq 24834・24930・24945・24966・25000・25061）はすべて復元不能で、直前の番号「( 10」の閉じ括弧の割れ残りだった。受理判定は、ブロック分類の確度が高い断片を中身に関わらず復元に回す（#259 の規則）。表の見出し n={1,2}（seq 25075）は表の本体の段落から、γ≥γ'（25183・25186）と c=1/2（25202・25203）は同じ段落の二度目の出現から作られていた。
generalization:
  level: general
  general_form: "結果が出ないと分かる入力や、同じ場所の同じ入力の繰り返しにも、一件ずつ外部呼び出しを使う"
pattern: gate-position-wrong
discovery:
  perspective: [data_inspection]
  note: "頭脳から、語も記号も無い断片・切れた行内式・同じ式の重複に依頼が来ているという報告を受け、応答の結果で分けた。"
resolution:
  perspective: [order_and_budget]
  note: >-
    括弧と句読点だけの断片は候補として残し、呼び出しに回さない。表の本体のセルと、TeX で同じ段落に出た同じ式の二度目以降は、理由付きで coverage の一覧に残す。
  landed_in:
    - "src/episteme_graph/agents/equation_semantics/acceptance_gate.py"
    - "src/episteme_graph/agents/equation_semantics/input_builder.py"
    - "src/tests/agents/equation_semantics/test_unrecoverable_and_repeated_candidates.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail]
    unverified:
      - "実機で解析し直して呼び出しが減ること"
      - "項が図だけの式（「+ + = 0」「(76)」）には従来どおり LLM を使う。同じ形の「1 ] = 0: (6)」「01 = 01 = 1: (35)」は本文から復元できており、文字列の形では分けられない"
      - "式番号が「( 10」と「)」に割れること自体（文書構造の段）は直していない"
      - "段落をまたいだ同じ式の重複は残る（役割が違うことがある）"
related: [IK-1459, IK-1457]
view_of: []
history: []
---

## 課題

PDF の式ブロックのうち「)」だけのもの、表の見出しのセル、同じ段落に二度出た同じ式が、それぞれ 1 件の依頼になっていた。

## 発見の観点

報告された形ごとに応答を読み、復元できたかどうかで分けた（`data_inspection`）。「p = c」「A) = d」のように数文字で切れた PDF の行内式は、位置の印と前後の本文から大半が別々の式に復元されていて、無駄な重複ではなかった。

## 解決の観点

落とすのは、控えで復元できた例が一つも無い形と、文脈まで同じ繰り返しだけにした（`order_and_budget`）。

## 一般化

IK-1459 の式版。形が貧しいことと、答えが出ないことは同じではない。止める条件は応答の結果から決める。
