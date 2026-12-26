---
id: IK-1491
title: "長い段落の 1,800 字より後ろが役割の判定にも主張の採否にも渡らず、切った印「…」が span の字になった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "長い段落の後半の文も、役割の判定と主張の採否を受ける"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [meaning]
    governance: [budget]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    統制軸 budget — 1 ブロックの字数の上限が、窓ごとの字数の予算より小さいまま残り、上限の後ろの文は coverage に記録されるだけで一度も判定されなかった。接続軸 meaning — 切った側に付けた「…」を、後段が本文の字として span に入れていた。
generalization:
  level: repo_pattern
  general_form: "上限で切った残りを記録だけして処理せず、切った印を中身として後段へ渡す"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, trace_walk]
  note: "seq 25788 の Current Span が「….…」で終わり、Source Block の抜粋に対象の文が無かった。役割の判定の入力の上限まで遡った。"
resolution:
  perspective: [order_and_budget, guardrail_fix]
  note: >-
    1 ブロックの上限を窓の字数の予算と同じ 6,000 字に揃える（窓の数はほぼ変わらない）。上限で切ったかを入力に持たせ、span の末尾の「…」を外してから位置を確かめる。著者が書いた「…」は外さない。
  landed_in:
    - "src/episteme_graph/agents/rhetorical_role/input_builder.py"
    - "src/episteme_graph/agents/rhetorical_role/repair.py"
    - "src/tests/agents/rhetorical_role/test_footnote_and_truncation_ik1490.py"
    - "src/tests/agents/rhetorical_role/test_input_builder.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実際のモデルで長い段落の応答が途中で切れないこと"
      - "6,000 字を超える段落の後ろは、従来どおり記録だけが残る"
      - "実物の原稿を取り込み直すこと（原本は手元に無く、要求の本文と最小の合成断片だけで確かめた。取り込み済みの教材は再取り込みまで変わらない）"
related: [IK-0808, IK-0699]
view_of: []
history: []
---

## 課題

4143b388 の tex_b33 では、段落の最後の数文がどの段でも読まれなかった。採否の要求では、対象の文が原文の抜粋に無い状態になった。

## 発見の観点

採否の要求から役割の判定の要求へ遡り、同じ段落が同じ位置で切れているのを見た（`trace_walk`）。

## 解決の観点

切る位置を工夫するのではなく、切らずに済む大きさに揃えた。

## 一般化

切ったことの記録は、切った分の処理の代わりにはならない。
