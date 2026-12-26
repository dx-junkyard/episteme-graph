---
id: IK-1465
title: "論文の図解が節の本文を先頭の固定字数で切って渡し、概念の題も字数で切ったので、結果の数値が素材に無く、文と語が途中で終わった"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "論文 1 本の図解を、本文に書かれた数値と概念の名前を使って作る"
  layers: [shared_infra, pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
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
    処理軸 logic — 抜粋も題も先頭からの字数の切り出しで、文・語・数式の境目を見ていなかった。接続軸 information — 見出しの無い論文は節が 1 つで、節ごとの固定の上限がそのまま論文全体の上限になり、後ろにある結果の数値が生成の段に届かなかった。
generalization:
  level: general
  general_form: "単位ごとの固定の上限で先頭から切ると、単位の数が少ない入力では大半が落ち、落ちたことが後段には見えない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, trace_walk]
  note: "seq 24411・24431・24449（節 1 つ）と 24563・24572 の素材表で、S が 1 件・1500 字で文の途中で終わることを見た。題は 22434・24471・24611 の概念名が 40 字を超えていた。"
resolution:
  perspective: [carry_through, single_point_fix]
  note: >-
    節の抜粋の合計の上限は変えずに、短い節の余りを長い節へ回す。上限を超える節は文の単位で、書き出し・結び・数値を含む文・書き出しの続きの順に選び、省いた所に「…」を置く。表紙のブロックは抜粋に入れない。概念の題だけ上限を広げ、超えるときも語と数式の途中で切らない。
  landed_in:
    - "backend/core/visual_explainer/material.py"
    - "backend/core/visual_explainer/schema.py"
    - "backend/core/visual_explainer/concepts.py"
    - "backend/tests/test_visual_explainer_material_excerpt.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "直した素材で図解を作り直したときの図の質（AI の呼び出しをしていない）"
      - "上限に届く長い論文で、選ばれた数値の文が図に要る文かどうか"
      - "長い題の画面での見え方"
      - "式の要約と主張の本文が文の境目で切れて短くなったときに、図に要る内容が落ちていないか（2026-12-26 の追補）"
related: [IK-1452, IK-1455]
view_of: []
history: []
---

## 課題

節の見出しの無い論文では素材の節が 1 つになり、本文の先頭 1500 字（表紙の文字列を含む）だけが渡っていた。図解は数値を素材に無いものとして
書けず、抜粋は文の途中で終わっていた。概念の図の題は 40 字で語や数式の途中で切れた。

## 発見の観点

要求の素材表を読み（`data_inspection`）、chunk 要約の要求から組み直した本文と比べて、どこで落ちたかを辿った（`trace_walk`）。

## 解決の観点

組み直した 2 本の本文に当てると、どちらも合計の上限に収まって全文が載り、小数の値が 0 件から全件になった。

要求の中で出力スキーマが 2 回現れる件（seq 24411・24449）は製品側ではない。製品は `response_format` で 1 回だけ送り、
`uxsim/sandbox/claude_proxy.py` が要求ファイルの `note` に同じスキーマを書き足している。担当範囲の外なので直していない。

## 一般化

上限は単位ごとではなく全体で持ち、余りを回す。切るときは意味の単位で切り、省いた跡を残す。

## 2026-12-26 の流し直しでの確認

節の抜粋と概念の題は効いた。節の無い論文の要求（seq 24792・24793・24892）には本文が結びまで載り、節の多い論文（25126・25155・25185・25218）の
抜粋は文の終わりで切れて、省いた所に「…」がある。40 字を超える概念の題（25144・25223）は、描く要求（25148・25224）に途中で切れずに渡った。

残り: 同じ素材表の式の要約と主張の本文は、今も固定の字数で語の途中で切れる（24892 の E1〜E3 と C40「… not of physical interes」）。現行コードの
backend/core/visual_explainer/material.py が字数で切っている。

別の原因として、最初の見出しより前の本文が節に入らない論文があった（24893。結果の数値を持つ導入が抜粋に無い）。IK-1473 で扱う。

## 2026-12-26 の追補（式の要約・主張の本文）

上の残りを直した。素材の文字列はどれも `material.py` の 1 つの関数で字数で切っていたので、そこを節の抜粋と同じ切り方（文 → 語の境目・数式の途中では
切らない・「…」を付ける）に替えた。上限は変えていない。式の要約・主張・骨格・中心命題・記号の説明・見出しのすべてに効く。上限より長い数式で始まる
文だけは、数式の中の語の境目で切る。テストで確かめ、図解の作り直しはしていない。
