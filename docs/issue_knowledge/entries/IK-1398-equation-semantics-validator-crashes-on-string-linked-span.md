---
id: IK-1398
title: "equation_semantics の検証が、linked_text_spans の要素が文字列（handle だけ）のときに例外を出し、その 1 件で解析 run 全体が失敗した"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
feature_context:
  realizing: "式の意味役割の LLM 出力を検証し、形の誤りは修復に回して解析を最後まで通す"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [contract]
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
    処理軸 input_handling — 検証が LLM 出力の list 要素を dict と決めつけて .get を呼び、文字列の要素で AttributeError を出した。
    接続軸 contract — schema は linked_text_spans を list[dict] と宣言するが、repair の組み立ては要素の型を検査せず生の list を通していた。
    検証の中の例外は修復に回らず、run 全体を失敗にした。構造・統制は見たが要素なし。
generalization:
  level: general
  general_form: "生成出力の要素の形を検査せずに属性アクセスし、形の誤りが「修復すべき検証の指摘」ではなく例外になって処理全体を止める"
pattern: unchecked-type-contract-at-boundary
discovery:
  perspective: [reproduction, symptom_report]
  note: "arXiv 2612.10143 の解析で equation_semantics が 'str' object has no attribute 'get' で失敗し、run が failed になった。"
resolution:
  perspective: [explicit_contract, single_point_fix]
  note: >-
    validator._check_record で非 dict の要素を invalid_linked_text_span_shape（severity error）の issue にして continue し、
    修復の対象にする。handle の引き直し（restrict_linked_spans_to_candidates）は既に非 dict を落としていた。
    同型の箇所を agents/*/validator.py と equation_semantics 配下で AST 走査して洗い、LLM 出力の list 要素を dict と決めつける
    検証箇所はほかに無かった（残りはシステムが組んだ入力か、isinstance で絞った後の参照）。
  landed_in:
    - "src/episteme_graph/agents/equation_semantics/validator.py"
    - "src/tests/agents/equation_semantics/test_validator.py"
  verification:
    methods: [guardrail]
    unverified:
      - "2612.10143 の解析の再実行（外部 API・LLM を呼ばないため未実施）"
      - "修復でも文字列のまま返り続けたときに要素がどう残るか（handle 引き直しで落ちる経路は候補一覧がある場合のみ）"
related: []
view_of: []
history: []
---

## 課題

LLM が `linked_text_spans` を `{"handle": ..., "relation": ...}` ではなく `"S1"` のような handle の文字列だけで返すことがあり、
検証が `span.get("relation")` で例外を出した。検証の中の例外は修復に回らず、その 1 件で解析 run 全体が失敗した。

## 発見の観点

実論文の解析ログの例外から、検証の該当行を突き止めた。

## 解決の観点

形の誤りは例外ではなく検証の指摘（error）にして修復へ回す。同型の箇所を他の agent の検証でも洗った。

## 一般化

生成出力の要素の形は、属性アクセスの前に検査し、形の誤りを指摘として扱う。
