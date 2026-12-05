---
id: IK-1186
title: "学習者向けの台帳の一行と対象の表示名に TeX（$N=15$・M_\\mathrm{max}・$R_{1.4}$）がそのまま出る"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/admin_operations/doubt.md#learner-view"
feature_context:
  realizing: "論文を読む学生が、出典カード・学習チャット・教員の Copilot の「学生に見える一行」で、検証の記録の対象と比べた量を読める形で知る"
  layers: [doubt_d, simulation_bridge_sb, frontend_learning_ui]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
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
    処理軸 input_handling — 学習者向けの投影が、TeX を含む入力（主張の本文・候補の compared の記号・スコープの値）を表示用に
    整えずに文へ埋め込んでいた。learner_compared_summary は compared[].symbol を入力の綴り（M_\mathrm{max}）のまま使い、
    learner_ledger_line / _learner_unrecorded_line の target_label は主張の本文（$N=15$・$M_\mathrm{max}=…$）のまま。照合には
    quantity.normalize_symbol / quantity_key があったが表示用の整形は無かった。構造・接続・統制は none（値は正しく運ばれ、表示の
    整形だけが無かった）。sim-sandbox E-0014 の (d) と E-0017 (b) の Copilot の答えで確認。
generalization:
  level: repo_pattern
  general_form: "照合用の正規化はあるが表示用の整形が無く、原文の記法がそのまま利用者向けの文に出る"
pattern: wording-mismatch
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0014（学生の一行「M_\mathrm{max} の出力を記載値と比べ…」）で指摘され、E-0017 (b)（2026-11-07・42920dab・
    runs 20261107T005034Z-64315 / 20261107T005137Z-64561）の手 7 の Copilot の「[学生に見える一行] 対象「Across $N=15$ …
    $M_\mathrm{max}=2.06^{+0.07}_{-0.09}$ …」」でも出た。
resolution:
  perspective: [canonical_source, guardrail_fix]
  note: >-
    表示用の軽い整形を simulation_bridge/quantity.py::learner_display_text の 1 か所に置いた（``$``・書体命令 \mathrm / \rm /
    \text 等・空白命令 \, を外し、ギリシャ文字名を文字に、添字の波括弧の中身が記号・数字・点だけなら外す。照合の鍵 quantity_key と
    同じ量を指す形: M_max・R_1.4・Λ_1.4）。本文の TeX 全体は除かない（^{+0.07}_{-0.09}・\frac などは残す — 原文の意味を変えない）。
    learner_compared_summary の記号と、学習者向けの台帳の投影 _learner_wording（表示名・事実の一行・支持線・根拠の線の一行・
    スコープの値）で通す。出典カード・学習チャットの画面文脈・Copilot の「[学生に見える一行]」はこの投影を通るので同時に整う。
    数を足さないこと（KT7）と、表示の形が照合の鍵と同じ量を指すことをテストで固定した。
  landed_in:
    - "backend/core/simulation_bridge/quantity.py"
    - "backend/api/routes/doubt.py"
    - "backend/tests/test_ik1186_learner_tex_display.py"
  verification:
    methods: [guardrail]
    unverified:
      - "再ビルドした砂場の出典カード・Copilot の一行で TeX が外れること"
      - "\\mathcal などの書体命令は残る（意味を持ちうるため外していない）。主張の本文の上下付き（^{+0.07}_{-0.09}）も残る"
related: [IK-1185, IK-1184, IK-1164]
view_of: []
history: []
---

## 課題

症状: 学生の出典カード・Copilot の「学生に見える一行」に、`$N=15$`・`M_\mathrm{max}`・`$R_{1.4}$` が TeX のまま出る。

原因: 学習者向けの投影が表示用の整形を持たず、照合用の正規化しか無かった（basis）。

## 発見の観点

E-0014 / E-0017 で学生の一行と Copilot の答えを読んだ（reproduction）。投影の入力（compared・主張の本文）を読んだ（data_inspection）。

## 解決の観点

表示用の整形を照合の鍵の隣に 1 つだけ置き、学習者向けの投影の 1 か所で通した（canonical_source）。数を足さないことと鍵の一致を
テストで固定した（guardrail_fix）。

## 一般化

原文の記法（TeX・Markdown）を持つ値を利用者向けの文に埋め込む投影全般。確かめ方: 記法を含む値を 1 つ入れ、利用者向けの文に記号が
そのまま出ないかを見る。
