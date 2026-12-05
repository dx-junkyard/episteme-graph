---
id: IK-1169
title: "共有後の学習チャットに、共有した実行が結び付いた観測系の主張と台帳候補の文が渡らないため、「先生に何が見えて台帳に何が残るか」を答えられない"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/features/assistant_screen_adapter_design.md"
feature_context:
  realizing: "学習者が実行を共有した後、学習チャットで先生に何が伝わり台帳に何が残ったかを確かめる"
  layers: [simulation_bridge_sb, screen_adapter_sa, rag_chat]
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
    接続軸 information — チャットが見る実行の記録（SA層 4-e）の事実文は FACT_SHARE_MEANING_SHARED（共有済み）までで、結び付けた主張の本文と候補の statement・level
    は文脈に入らない。チャットは「検索で参照された箇所と比較した量を分けて考える」と一般論で答え、主張が何か・候補に何が書かれたかを言えなかった（E-0011 run 2 手 16）。処理・構造・統制軸は
    none（解決器に項目が無いだけ）。
generalization:
  level: repo_pattern
  general_form: "利用者の操作で生じた記録（どこに何が残ったか）が、その操作について答える対話の文脈に運ばれず、対話が一般論で答える"
pattern: available-but-unwired
discovery:
  perspective: [reproduction]
  note: >-
    sim-sandbox E-0011（2026-11-06・campaign
    c-sandbox-p01-simlab・st-11-m1-neutron-first-sim・s-sim-own-code-share・コース 1bad7d9f・対象版 820ca694） の run
    2（20261106T140444Z-87643）手 16。質問「先生に何が見えて台帳に何が残るか」に、入力設定・M_max・比較ラベルは列挙したが、選ばれた主張（ea819881）と候補 c84784ac
    の文は答えなかった。
resolution:
  perspective: [pending]
  note: >-
    未解決。候補: 実行の記録の解決器に、共有済みなら結び付いた主張の本文（読める形）と候補の文・判断状態（判断待ち / 記録 / 見送り）を足す。教員名・見送りの理由は出さない（§14.5）。
  landed_in: []
related: [IK-1164]
view_of: []
history: []
---

## 課題

症状: 共有の後に「先生に何が見えて台帳に何が残るか」を聞いても、チャットは選ばれた主張と候補の中身を答えない。

原因（確定）: チャットの文脈に、共有した実行の主張と候補が入っていない（basis）。

## 発見の観点

ペルソナの通しで、共有の応答・台帳の候補とチャットの回答を突き合わせた（reproduction）。

## 解決の観点

未解決。解決器に項目を足す（carry_through）方向。学生に出してよい範囲（§14.5）を守る。

## 一般化

操作の結果を説明するチャット全般で再発しうる。確かめ方: 状態を変える操作の直後に「何が起きたか」を聞き、操作が残した記録の中身を言えるかを見る。
