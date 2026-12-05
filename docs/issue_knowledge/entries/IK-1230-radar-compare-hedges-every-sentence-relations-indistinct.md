---
id: IK-1230
title: "論文レーダーの AI 比較が文ごとに「〜ようだ」「〜らしい」を付け、関係の種類も 3 件とも「隣り合う話題」で区別がつかない"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/paper_radar_design.md §26"
feature_context:
  realizing: "起点の論文の主題に近い論文を、arXiv の検索で取った網から近さで並べて教員に提示する"
  layers: [paper_radar, paper_discovery]
classification:
  axes:
    processing: [wording]
    structure: [none]
    connection: [none]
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
    処理軸 wording — compare.build_prompt の契約「断定せず推量形で書く」（PR4）が全文に推量形を付けさせ、関係の種類の指示は語彙を並べるだけで決め方の順を持たなかった。グラフ対話レビュー §15 の裁定（留保は固定ラベル 1 つ・本文は断定調）が比較には及んでいなかった。統制軸は none（確信度 medium — 裁定の適用範囲の手続とも読める）。
generalization:
  level: repo_pattern
  general_form: "AI の推定であることを文ごとの推量形で示させ、読み手が区別に使う情報（関係の種類）の決め方を与えない"
pattern: wording-mismatch
discovery:
  perspective: [symptom_report]
  note: "教師ペルソナ T2 が実物の教材 06b3d852 / 18f79546 / bf2204b2 でレーダーを使い込み、所見として記録した（uxsim/runs/goal_loop/r1/T2.md）。是正担当が保存済みの応答 JSON と開発 DB（読み取りのみ）で原因を確かめた。"
resolution:
  perspective: [explicit_contract]
  note: "プロンプトの文体の契約を COMPARE_STYLE_RULE（本文は簡潔な断定調・推定であることはサーバ固定の注意書き caveat が示す）に置き換え、関係の種類は COMPARE_RELATION_ORDER_RULE（同じ対象 → 同じ方法 → それ以外だけ adjacent）の順で決めさせ、adjacent でも何が隣り合うかを書かせた。caveat・逐語引用の検査・数値禁止は不変。"
  landed_in:
    - "backend/core/paper_discovery/compare.py"
    - "backend/tests/test_paper_radar_wave26.py"
    - "backend/tests/test_paper_radar_guardrails.py"
    - "docs/features/paper_radar_design.md §2 PR4 / §26"
  verification:
    methods: [guardrail]
    unverified:
      - "live の LLM で文体と関係の種類の分布が変わること（OpenAI の呼び出しは禁止のため未実施）"
      - "PR4 の読み替え（仮説文体 → 固定の注意書き）はグラフ対話 §15 の裁定の適用として行った — オーナーの追認は未取得"
related: []
view_of: []
history: []
---

## 課題

症状: 比較の各文が推量形で、関係の種類で候補を区別できない。

原因: 文体の契約が文ごとの留保を求め、関係の種類の決め方の順が無かった。

## 発見の観点

教師ペルソナ T2 の実物での使い込みの所見（uxsim/runs/goal_loop/r1/T2.md）を、保存済みの応答と開発 DB（読み取りのみ）で確かめた（symptom_report / data_inspection）。

## 解決の観点

留保は固定の注意書きに寄せ、関係の種類に決め方の順を与えた。

## 一般化

AI の推定の留保は 1 つの固定ラベルで示し、本文は区別に使える形で書かせる。
