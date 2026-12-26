---
id: IK-1490
title: "取り込みが付けた脚注の印「（脚注: …）」が、役割の判定の span と主張の本文に入った"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "主張の元になる span が、論文に書かれた字だけでできている"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 meaning — 取り込みは脚注の範囲を示す目印として印を置いたが、役割の判定の段はそれを論文の字として span に写していた。脚注の一覧（raw.footnotes）も渡っていたが、span を切る段は見ていなかった。
generalization:
  level: repo_pattern
  general_form: "前段が範囲を示すために置いた目印を、後段が中身の字として引用する"
pattern: contract-changed-one-side
discovery:
  perspective: [data_inspection, trace_walk]
  note: "採否の要求の Current Span を集め、「（脚注: 」で始まるもの、開きだけ・閉じだけのものがあった（seq 25599・25799・26229 など）。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    逐語の位置を確かめた後に、span を脚注の境目で分け、印を外す。本文の文と脚注が 1 つの span に混ざっていれば分け、役割は両方に引き継ぐ。脚注の部分には理由に印を残す。ブロックの本文の形は変えない。
  landed_in:
    - "src/episteme_graph/agents/rhetorical_role/repair.py"
    - "src/tests/agents/rhetorical_role/test_footnote_and_truncation_ik1490.py"
    - "backend/tests/test_tex_structure_ik1486.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の原稿を取り込み直すこと（原本は手元に無く、要求の本文と最小の合成断片だけで確かめた。取り込み済みの教材は再取り込みまで変わらない）"
      - "役割の判定を実際のモデルで流し直すこと"
      - "脚注が主張の根拠として妥当か（脚注由来であることは理由に残るだけで、採否の規則は変えていない）"
related: [IK-0713, IK-0698]
view_of: []
history: []
---

## 課題

「（脚注: The effective area also depends …）」がそのまま主張の候補になり、文の途中で切れた脚注は印の片側だけを持っていた。

## 発見の観点

役割の判定に渡る本文と、採否に渡る span を見比べた（`trace_walk`）。

## 解決の観点

脚注は限界や条件を述べることが多いので、対象から外さず、別の span にした。印の文字列は取り込みと一致することをテストで固定した。

## 一般化

目印を本文の中に置くなら、読む側で外すところまでが 1 つの仕組みになる。
