---
id: IK-1485
title: "主張の代名詞の検査が形式主語の it を未解決の照応と読んで聞き直し、聞き直しには検査した文とは別の欄の文を載せた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "単独で読めない主張だけを見つけて言い直させる"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [target]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    seq 24854 の原子主張は text が「One can argue that …」、normalized_text が「It can be argued that …」。検査は normalized_text を見て it + can を照応と判定し、聞き直し（seq 24859）には text の先頭を載せていた。応答は同じ内容で返り、主張は review_required に落ちたまま残る。処理軸 logic = 指す先の無い it を数える規則。接続軸 target = 判定した文と示した文が違う。
generalization:
  level: general
  general_form: "表層の一致で不備と判定し、直しを頼むときに、判定に使ったのとは別の値を見せる"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: "同じ span の採否が続けて二度来たことに気づき、要求の差分を読んだ。"
resolution:
  perspective: [single_point_fix]
  note: >-
    that / whether 節か不定詞を伴う形式主語の定型を、閉じた語の一覧で照応から外す。検査する文と聞き直しに載せる文を同じ関数から取る。
  landed_in:
    - "src/episteme_graph/agents/claim_qualification/context_lint.py"
    - "src/episteme_graph/agents/claim_qualification/prompt.py"
    - "src/tests/agents/claim_qualification/test_context_lint.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実機で聞き直しが減ること"
      - "一覧に無い語の形式主語（It would be interesting to 等）は従来どおり聞き直す"
      - "「It is possible to …」の it が前の語を指す文は見逃す"
      - "指示形容詞の誤検出（That … が節の頭になる文など）は見ていない"
      - "既存の解析成果で review_required に落ちた主張は、再解析するまで戻らない"
related: [IK-1459, IK-1484]
view_of: []
history: []
---

## 課題

「It can be argued that …」の it には指す先が無い。検査はこれを未解決の代名詞と数え、LLM に言い直しを頼んだ。頼む文面には「One can argue …」という別の欄の文が載っていて、読んだ側には何が問題なのか分からない。直しようが無いので、呼び出しが 1 回むだになり、読める主張が要確認に落ちた。

## 発見の観点

二つの要求を並べ、増えた区画だけを読んだ（`data_inspection`）。

## 解決の観点

控えの応答にある it で始まる原子主張をすべて新旧の規則に通した（`single_point_fix`）。旧規則が落としていたものは、読むとどれも形式主語だった。「It is expected to vanish」「It is easy to compute」のように主語が実在しうる形は、これまでどおり検出する。

## 一般化

直しを頼むときは、判定に使った値そのものを見せる。別の値を見せると、誤検出に気づく手掛かりも消える。
