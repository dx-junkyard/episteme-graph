---
id: IK-1191
title: "学習チャットの検索が、問いの節のチャンク（四段階学習の第 3 段階の閾値 3×10⁻³、ab1cecd4）を類似度 0.23 で返しながら採用下限 0.30 で落とし、「今回の抜粋では確かめられない」と答える"
status: open
recorded_at: 2026-11-07
resolved_at: null
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/backend/rag-chat.md"
feature_context:
  realizing: "学生が学習チャットに論文の特定の節の手順と基準の値を日本語で尋ね、その節の記述を根拠つきで受け取る"
  layers: [rag_chat]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [budget]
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
    確定（2026-11-07、sim-sandbox E-0019。campaign c-sandbox-p01-ledger-reading・s-value-two-turns-back・st-11、修正前 3 run・修正後 3 run の
    api-server chat_context ログ）: 統制軸 budget — 問い「四段階の学習の第 3 段階では、何を、どの基準になるまで調整しますか？」に対し、
    閾値を含むチャンク ab1cecd4（document ce667c63、節 Four-phase training、`$3\times10^{-3}$`）は検索で返る（origin: retrieved）が
    score≈0.23 で採用下限 0.30（learning.py の chunk_results のループ）を下回り、文脈に入らない（cited_number: null, chars: 0）。
    5/6 run で AI は「第 3 段階で何を調整しどの基準まで続けるかは、今回の抜粋では確かめられません」と答えた。残り 1 run は前の手で
    同じチャンクが [出典30] として引用されており、持ち越し（IK-1189）で値の窓ごと運ばれて答えられた。接続軸 information —
    問いの節の記述が文脈に届かない。固定の問いはペルソナが言い換えて送り（runner の仕様）、英語の「four-phase training」が落ちたことが
    類似度を下げた可能性がある（推測・未確認）。
generalization:
  level: repo_pattern
  general_form: "検索付きチャットで、問いの言い換え（他言語の語の脱落）により節のチャンクの類似度が採用下限をわずかに下回り、本文にある記述を『抜粋に無い』と答える"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0019（2026-11-07）。IK-1189 の計測で、取り消しではない「確かめられない」として分離した。chat_context ログの
    chunks[].score と origin/chars の突き合わせ（E-0019-data/{before,after}/carry_analysis.txt）。
resolution:
  perspective: [pending]
  note: >-
    未着手。候補: 採用下限の近傍（0.2〜0.3）で、問いの節名・見出し語（Four-phase training / Phase 3）との一致を加点する、
    または問いが論文の節を名指すときは節のチャンクを節名で引く。下限そのものを下げるのは、無関係なチャンクが増える副作用があるので
    計測してから。
  landed_in: []
related: [IK-1189, IK-1160]
view_of: []
history: []
---

## 課題

症状: 論文の節の手順と基準の値を日本語で尋ねると、その節のチャンクが検索で返っているのに採用下限で落ち、AI が「今回の抜粋では確かめられない」と答える。
前の手でそのチャンクを引用していた場合だけ、持ち越しで答えられる。

原因（確定）: 類似度 0.23 が採用下限 0.30 を下回る。問いの言い換えで英語の節名が落ちたことが寄与した可能性（推測）。

## 発見の観点

E-0019 の計測で、前の手の値の取り消し（IK-1189）と区別して数えた（reproduction）。chat_context ログの score と origin を読んだ（data_inspection）。

## 解決の観点

未着手。節名の一致の加点か、節名での引き直しが候補。

## 一般化

検索付きチャット全般。確かめ方: 論文の節名を含む問いと、節名を日本語に言い換えた問いで、同じチャンクの score と採否を比べる。
