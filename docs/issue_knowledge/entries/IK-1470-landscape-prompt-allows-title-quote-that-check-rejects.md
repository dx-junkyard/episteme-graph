---
id: IK-1470
title: "地図への配置で、指示は論文の題からの引用を許すのに、逐語の検査は題を照合対象に入れず、題を引いた応答が作り直しになった"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
  - "docs/features/knowledge_landscape_design.md"
feature_context:
  realizing: "論文を分野の地図に、素材の逐語引用を根拠にして配置する"
  layers: [knowledge_landscape]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    確認済み: seq 24393 の応答は題の一部を逐語で引き、seq 24406 の修復要求で placement_evidence_quote_not_verbatim になっていた。題を照合対象に入れないことは意図した設計で、schema の注記とテスト 3 件が固定している。指示の側だけが claim_id の説明で題を引用元に挙げ、素材の見出しも paper 全体から引いてよいと書いていた。
generalization:
  level: general
  general_form: "生成への指示と、その出力の検査が、許す範囲を別々に書いていて食い違う"
pattern: contract-changed-one-side
discovery:
  perspective: [data_inspection, doc_code_diff]
  note: "実運転で、題を逐語で引いた応答が検査で落ち、別の引用に差し替えて出し直していた。"
resolution:
  perspective: [explicit_contract, guardrail_fix]
  note: >-
    検査の設計（題は根拠として弱い）に指示を揃えた。題は文脈として渡すだけで引用元にできないことを、本文・素材の見出し・修復の指示の 3 箇所に書き、テストで固定した。
  landed_in:
    - "src/episteme_graph/agents/landscape_placement/prompt.py"
    - "src/episteme_graph/agents/landscape_placement/repair.py"
    - "src/tests/agents/landscape_placement/test_input_builder.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "直した指示で題からの引用が実際に出なくなるか（AI の呼び出しをしていない）"
      - "修復の指示の文面（2026-12-26 の運転では配置の修復が一度も起きず、使われていない）"
related: [IK-1457]
view_of: []
history: []
---

## 課題

指示に従った応答が検査で落ち、修復の呼び出しが 1 回余分に掛かった。修復の指示も「素材（paper / claims）から写す」とだけ言い、何が悪いのかが伝わらなかった。

## 発見の観点

落ちた引用を要求の素材と照合すると題に逐語で現れた（`data_inspection`）。検査側の注記とテストを読み、どちらが意図かを確かめた（`doc_code_diff`）。

## 解決の観点

検査を緩めずに指示を直した。題だけの論文は配置しないという既存の規則とも揃う。

## 一般化

検査で落とす条件は、生成への指示に同じ範囲で書く。

## 2026-12-26 の流し直しでの確認

効いた。配置の要求（seq 24786・24787・24883・24884・25096・25151・25182・25217）には題を引用元にできないという文が入り、応答の引用に題から取った
ものは無く、配置の作り直しの要求も来なかった。
