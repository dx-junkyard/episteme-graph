---
id: IK-1483
title: "主張を機械で分けたままの断片（主語も述語も無い文）が、検証スコープ候補の抽出の対象に選ばれ、抽出する条件の無い呼び出しに上限を使っていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/doubt_layer_issues.md"
feature_context:
  realizing: "台帳の主張ごとに、検証された条件の候補を AI に抽出させる"
  layers: [doubt_d, pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [condition]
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
    接続軸 condition — 主張を組み立てる段は、機械で分けた子に「確定していない」印（atomicity と support_status=review_required）を付けるが、台帳から対象を選ぶ SQL は origin だけを見て、印を見ていなかった。atomicity は列に保存されないが、support_status は保存されているので、表現は足りている（構造軸 none）。
generalization:
  level: general
  general_form: "前段が「未確定」と印を付けた項目を、印を読まない消費者が 1 件ずつの処理の対象に選ぶ"
pattern: rule-enforced-per-surface
discovery:
  perspective: [data_inspection, trace_walk]
  note: "seq 24900 の対象「By expanding (1) at different orders in powers of $s$.」が、同じ運転の seq 24708 の split_suggestions の 1 つ目と一致した。元の文は 1 つの完結した文で、is_atomic=false・split_required だった。"
resolution:
  perspective: [carry_through]
  note: >-
    親の主張が live にあり、support_status が review_required で、教員が承認していない子を、対象を選ぶ SQL で外す（上限を数える前）。元の文は親の主張として対象に残る。外した事実は、合成主張と同じ形で skipped_reasons に理由だけを残す。文の形（主語・述語の有無）を見る判定は入れない — 印で足り、言語ごとの誤判定を持ち込まない。
  landed_in:
    - "backend/core/doubt/scope_candidates/worker.py"
    - "backend/tests/test_doubt_scope_candidates_targets.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実データの DB で SQL を流して、この断片が外れ元の文が残ること（DB の操作をしていない）"
      - "断片を作る側（1 つの文を接続の語で 2 つに分ける規則）。別の担当の範囲で、ここでは変えていない"
      - "根拠が壊れた（evidence_adequacy=broken）確定済みの子も同じ印になり外れること（親は残る）"
      - "AI が確定した子として返した断片（印が付かないので外れない）"
      - "反証条件の候補と、議論のきっかけの「未検証の前提」が、同じ台帳の行から断片を拾うか"
related: [IK-1468, IK-1461, IK-0790, IK-0816]
view_of: []
history: []
---

## 課題

「By expanding (1) and using (4), one can …」という 1 つの文が機械で 2 つに分けられ、前半だけの断片が台帳の対象として AI に渡った。命題では
ないので、抽出できる検証条件が無い。

## 発見の観点

断片の文を同じ運転の前の段の要求で探し（`data_inspection`）、主張の組み立てから保存・台帳・対象選択までの間で、印がどこで読まれなくなるかを
辿った（`trace_walk`）。

## 解決の観点

印は保存済みの列から読めたので、対象選択まで運んだ（`carry_through`）。IK-0790 は「is_atomic は列に無いので判定できない」として残していたが、
未確定の子に限れば support_status で分かる。

## 一般化

未確定の印を読む規則は、消費者ごとに入れると次の消費者で漏れる。IK-1468 と同じ型。
