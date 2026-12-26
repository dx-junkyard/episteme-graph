---
id: IK-1484
title: "別行の式を主語とする文の後半だけが主張になり、採否の段が主語を補った文を返していたのに、後段は断片の本文のまま使った"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "採択した主張を、単独で読める一文として後段の根拠に使う"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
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
    採否の応答（seq 24355）は「is anomaly-free.」を採択・granularity=too_narrow とし、主語を式から補った文を normalized_text_hint に入れていた。この欄を読むコードは後段に無く、ClaimObjectBuilder は normalized_text / paraphrase という採否が出さない欄を見ていた。接続軸 information = 補った文が段の間で落ちる。応答も断片の判定も正しいので処理軸は none。
generalization:
  level: general
  general_form: "前段が不足を補った値を専用の欄で返すが、後段は別名の欄を見ていて、補う前の値を使い続ける"
pattern: available-but-unwired
discovery:
  perspective: [trace_walk, data_inspection]
  note: "後段の入力に並んだ主語の無い一行から、採否の応答まで遡った。"
resolution:
  perspective: [carry_through]
  note: >-
    採否が単独では文にならないとした span に限り、補った文を主張の本文にする。原文ではないので、元の span を理由の欄に残し、支持は partially_source_backed 止まり、根拠の参照は変えない。補った文が無い・代名詞で始まる・二文以上のときは、断片のまま review_required の非 atomic で保持する。
  landed_in:
    - "src/episteme_graph/agents/claim_object_builder/builder.py"
    - "src/episteme_graph/agents/claim_object_builder/downstream_claims.py"
    - "src/tests/agents/claim_object_builder/test_fragment_supplied_wording.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "thesis_reconstruction の入力は span の本文を直接読むので、断片のまま残る（granularity と採否の理由は一緒に渡る。担当範囲外・未是正）"
      - "実機で解析し直した DSL・部品・図解の入力（確かめたのは、控えの採否の応答を主張の組み立てに通すところまで）"
      - "補った文の主語が正しいかは機械では確かめていない"
      - "granularity=good の span にも補った文が付くことが多いが使っていない（主張の本文と同一性キーが広く変わるため）。「We treat …」「Such an …」で始まる主張は従来どおり残る"
      - "既存の解析成果は再解析するまで変わらず、再解析すると該当する主張の本文と同一性キーが変わる"
related: [IK-1461, IK-0714]
view_of: []
history: []
---

## 課題

TeX の原稿で、別行の式の直後から始まる段落の最初の文は、主語が式の側にある。span は原文のとおり「is anomaly-free.」になり、これが論文の主結果の主張として DSL・部品の入力に並んだ。

## 発見の観点

DSL と部品の入力の行から採否の応答まで遡った（`trace_walk` / `data_inspection`）。表層の分割で切れた断片（IK-1461）ではなく、span が最初からこの形をしていた。

## 解決の観点

主語はすでに採否の段が補っていたので、新しく作らずに運ぶ（`carry_through`）。控えの応答のうち、採択・too_narrow・原子主張なしのものをすべて現行コードに通し、補った文が本文になることと、使えないものが断片のまま残ることを見た。

## 一般化

応答の欄を足したとき、読む側が同じ名前の欄を見ているかを確かめないと、値は保存されるだけになる。
