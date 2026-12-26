---
id: IK-1482
title: "議論のきっかけの入力の「著者が選んだ手」に、主張採否の内部メモと、行き先の無い式の操作が並び、学習者向けの問いの材料になっていた"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/discuss_opening_authoring_design.md"
feature_context:
  realizing: "論文の著者が選んだ手を材料に、学習者が立場を取れる問いを作る"
  layers: [discuss, pipeline_a]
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
    接続軸 meaning — 導出の step の reason は、式の step では式の説明、主張を出現順に並べた step では主張採否のレビュー用メモ、連立の一括操作では機械の定型文で、同じ欄に意味の違う文が入る。入力の組み立ては欄の名前だけを見て、どれも「著者の手の説明」として渡していた。式の少ない論文では式の step が無く、メモだけが並ぶ。
generalization:
  level: general
  general_form: "同じ欄に、経路によって意味の違う文（外に見せる説明と内部のメモ）が入り、読む側が欄の名前だけで外向きの材料にする"
pattern: same-name-different-referents
discovery:
  perspective: [data_inspection, trace_walk]
  note: "seq 25179 の author_choices を読み、infer_intermediate_claim / flag_limitation の reason が「accepted at prior_work tier and split」「PDF ligature loss」であることを見て、導出の step を作る所（claim の review_note を写す）まで遡った。同じ運転のほかの 7 件の要求は式の step だけだった。"
resolution:
  perspective: [explicit_contract]
  note: >-
    著者の手として渡すのは、前後の式が両方そろう step だけにする。連立の一括操作の定型文は説明として渡さない。reason は引用の照合先にもなるので、渡さないことで、メモが逐語引用の検査を通って学習者に「引用」として出る道も閉じる。式の無い論文では手が空になるが、未検証の前提から問いを作る経路は残る。
  landed_in:
    - "backend/core/discuss/authoring.py"
    - "backend/tests/test_discuss_opening_stage.py"
  verification:
    methods: [guardrail]
    unverified:
      - "直した材料で作り直した問いの質（AI の呼び出しをしていない）"
      - "過去の運転で保存された問いに、メモを引用したものが残っているか"
      - "前後の式がそろっていても論文の主題と関係の薄い操作（選ぶ規則は入れていない。IK-0817）"
      - "導出の step の reason を読むほかの消費者"
related: [IK-0817, IK-0752, IK-0808]
view_of: []
history: []
---

## 課題

式の少ない PDF の論文で、議論のきっかけの入力の author_choices が、連立の一括操作 1 つ（r = b + c などの補助の式。行き先は空）と、主張採否の
メモだけになった。メモは英語で、先行研究の段の扱いや PDF の文字抜けを述べており、著者の選択ではない。

## 発見の観点

要求の材料を読み（`data_inspection`）、メモの文がどの段で書かれたかを遡った（`trace_walk`）。

## 解決の観点

「手」を、どの式からどの式へが言えるものと決めた（`explicit_contract`）。導出の成果そのものは変えていない。

本文が述べる方法の選択を材料に足す件は IK-0817 に残る。

## 一般化

内部メモを写した欄は、外向きの材料を組む所で、どの経路が書いた値かを確かめてから使う。
