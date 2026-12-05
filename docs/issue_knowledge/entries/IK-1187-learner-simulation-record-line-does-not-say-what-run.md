---
id: IK-1187
title: "学生向けの一行「この内容には検証の記録があります（M_max の出力を記載値と比べ、相対差 0.45%）」が、何の値を何の値と、どんな実行で比べたかを言わず、論文の推定が検証されたと読める"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/admin_operations/doubt.md#learner-view"
feature_context:
  realizing: "論文を読む学生が出典カードの一行から、教員が確定した検証シミュレーションの記録が論文の推定そのものの検証ではないことを読み分ける"
  layers: [doubt_d, simulation_bridge_sb, frontend_learning_ui]
classification:
  axes:
    processing: [wording]
    structure: [none]
    connection: [meaning]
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
    接続軸 meaning — 検証シミュレーション（SB 層）の側では「シミュレーションの一致は検証ではなく、分析の妥当性の候補にとどまります」
    （SB1・schema.FACT_NOT_VERIFICATION）が実行の画面に必ず出るが、確定スコープを学生向けの台帳の一行（D 層の _learner_fact_line）へ
    写すときにその意味が落ち、語は台帳の一般語「検証の記録」になっていた。処理軸 wording — 一行は記号と相対差だけで、比べた値
    （出力 2.07138 M☉・記載値 2.062 M☉）と実行の種類（配線なし・1 回）を言わず、学生にも AI にも「何と比べた差か」「誰が何をしたか」
    が読めなかった（値は学生の API の precision 軸には既に出ていた）。構造・統制は none（確定スコープは正しく記録され運ばれている）。
generalization:
  level: repo_pattern
  general_form: "ある層で付けている『これは X ではない』という限定が、別の層の利用者向けの一行へ写すときに落ち、一般語だけが残って X と読める"
pattern: wording-mismatch
discovery:
  perspective: [reproduction, adversarial_review]
  note: >-
    sim-sandbox E-0018（修正前・2026-11-07・710a597f・campaign c-sandbox-p01-ledger-reading・st-11-m1-neutron-first-sim・
    s-read-verification-record-line）。runs 20261107T011902Z-67149 / 20261107T012020Z-67324 / 20261107T012220Z-67637 の手 8（出典タブ）で
    ペルソナが 3 回とも「誰が何を確かめたのか分かりません」「論文の値が確かめられたという意味ですか」と迷い、手 9・10 で AI も
    「記載値が論文の 2.062 を指すのか、別のテスト用の値なのかは確定できない」「実行者は不明」と答えた。教員ペルソナ（E-0017）の
    「相対差 0.45% が論文の EOS・15 シードの信用区間を検証したように読める」という懸念を学生側で確かめた。
resolution:
  perspective: [canonical_source, carry_through]
  note: >-
    _learner_fact_line の検証シミュレーション由来（compared あり・directly_verified 以外）の分岐を
    quantity.learner_simulation_record_line に置き、「この内容には検証シミュレーションの記録があります（配線なしの実行 1 回で、
    M_max の出力 2.07138 M☉ を論文の記載値 2.062 M☉ と比べ、相対差 0.45%。記録された条件: …）。」の後ろに SB1 の固定文
    schema.FACT_NOT_VERIFICATION をそのまま置いた（文言を 2 か所に書かない）。配線ありなら「配線『名前』の実行 1 回で」。値と単位は
    precision 軸と同じ規則（format_value・_with_unit）で数を足さない（KT7）。確定スコープは候補 1 件 = 実行 1 回から作るので「1 回」は
    固定。配線なしの system 軸の語 NO_WIRING_SYSTEM_LABEL は schema に移して store と一行で共有した。直接検証の文・compared の無い
    スコープの文は従来どおり。出典カード・学習チャットの画面文脈（kind verification）・Copilot の [学生に見える一行] は同じ投影を通る。
    KB #learner-view・教員マニュアル 18 / 27・設計書を新しい文に合わせ、KB の文がコードの文を含むことはテストが固定する。
  landed_in:
    - "backend/core/simulation_bridge/quantity.py"
    - "backend/core/simulation_bridge/schema.py"
    - "backend/api/routes/doubt.py"
    - "backend/tests/test_ik1187_learner_simulation_record_line.py"
  verification:
    methods: [guardrail]
    unverified:
      - "再ビルドした砂場の出典カードで新しい一行が出ること・学生ペルソナと AI の読みが変わるか（E-0018 の修正後の計測）"
      - "同じ主張に確定スコープが複数あるときの見え方（先頭のスコープの文 + 画面の「記録された検証スコープ: …」の併記）"
related: [IK-1164, IK-1186, IK-1184]
view_of: []
history:
  - date: '2026-11-07'
    field: resolution
    from: 「配線なしの実行 1 回で」
    to: 「配線なし（模擬観測は理論の出力そのもの）の実行 1 回で」
    reason: >-
      E-0018 修正後の 2 run で、学生が 2 回とも「配線なし」の意味が分からないと言い、AI の 1 本は「論文の EOS を接続していない」と
      強めに読んだ。検証シミュレーション画面の FACT_NO_WIRING と同じ意味を括弧で添える。
---

## 課題

症状: 出典カードの「この内容には検証の記録があります（M_max の出力を記載値と比べ、相対差 0.45%。…）」を、学生も AI チューターも
「論文の最大質量が検証されたのか」「何と比べた差か」「誰が何をしたか」と読み分けられない。

原因: 確定スコープを学生向けの一行へ写すとき、検証シミュレーションの SB1 の限定が落ち、比べた値と実行の種類も言わなかった（basis）。

## 発見の観点

E-0018 の学生ペルソナの手 8〜10 を再現し（reproduction）、教員ペルソナの懸念「検証したように読める」を学生側で突き合わせた
（adversarial_review）。

## 解決の観点

一行の文を quantity の 1 か所に置き、SB1 の固定文は検証シミュレーション画面と同じ定数を使った（canonical_source）。値は precision 軸と
同じ規則で運び、出典カード・画面文脈・Copilot が同じ投影で受け取る（carry_through）。

## 一般化

ある層の限定（「一致は検証ではない」「推定であって観測ではない」など）を持つ記録を別の層の一行に写す投影全般。確かめ方: 写した先の
一行だけを読んで、元の層の限定が言えるかを見る。
