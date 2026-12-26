---
id: IK-1463
title: "TeX の寸法指定・本文中のマクロ定義・図の別名・箱で組んだ記号・手組みの表紙から命令だけが外れ、値や残骸が本文のブロックになった"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX から取り込んだ論文の本文ブロックに、読者が紙面で読む文だけが入る"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — 命令の名前だけを外す後始末が、値を取る命令（寸法の代入）・本体を取る命令（定義）・位置指定の付いた図の別名を、値や本体ごと扱っていなかった。段の間の受け渡しも表現も変えずに、入力の読み方を直せば再発しないので他の軸は none。
generalization:
  level: repo_pattern
  general_form: "入力の文法を名前だけで剥がすと、その名前が支配していた引数や範囲が中身のように残る"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: "実運転の要求（chunk 要約 seq 22780・22850・22873・22790・22930、図の残骸 22839・23741・23845、箱の記号 22443・22824・23664）の本文から逆算した。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    寸法の代入と図環境の外の画像命令は値ごと外し、本文中の定義は別名展開の前に外して前文側に渡し、位置指定つきの図の別名を開き、箱で組んだ記号は標準の命令へ寄せる。最初の節より前で表紙の印を持つ段落は前付けにする。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_residue_ik1463.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実物の原稿（手元に無く、再取得は禁止されていた。要求の本文から組み立てた合成の TeX だけで確かめた）"
      - "1305.3463 の和の式の崩れ（seq 22932・22944）が、引数つきの数式マクロの未展開によるという推定"
      - "表紙の判定が、表紙の印を持つ短い本文で始まる論文を前付けに倒さないこと"
      - "取り込み済みの教材（再取り込みまで変わらない）"
      - "是正後のコードで実物の原稿を取り込み直すこと（2026-12-26 の運転は、是正前に作った文書構造を再利用していて、この是正を通っていない）"
related: [IK-1453, IK-1456, IK-1421]
view_of: []
history: []
---

## 課題

古い書き方の TeX で、「= 24pt」「0.1cm」のような寸法の値、定義の本体、`\begin{figure}[h]` と caption、`\mathchoice` や `\rlap` の並び、
報告番号と著者の列が、普通の段落として本文に入った。これらは後段の役割判定・主張の採否・図解の素材にそのまま渡っていた。

## 発見の観点

モデルに渡った要求の本文を読み、どの TeX の書き方なら同じ残骸になるかを合成の原稿で再現した（`data_inspection`）。
seq 24017 は残骸に見えたが普通の本文で、課題に含めない。

## 解決の観点

命令ごとに、名前だけでなく値・本体・範囲まで外す。式を消す側に倒れないよう、残す側の合成例もテストに入れた。

## 一般化

名前だけを剥がす後始末は、新しい書き方が来るたびに別の残骸を出す。命令が何を引数に取るかまで見て範囲を決める。

## 2026-12-26 の流し直しでの確認

残骸は要求に再び出た（`\mathchoice` = seq 24887・24896・25126・25135、定義の残骸 = 24880・24895・25155 の節の抜粋、`-.8ex` = 24711）。ただし
是正後のコードの出力ではない。今回の要求には、文書構造から作るチャンクの要約も役割の判定も無く、同じ残骸が是正前の取り込みの要求
（22658・22790・22930）に同じ文字列で載っている。

是正前（HEAD）と現行の tex_archive.py に、同じ最小の原稿を通して比べた。是正前のコードは 24896 の `\mathchoice` の並び、24895 の
`\#1` の式と「[1]Eq. (#1)」、24711 の `-.8ex` の段落と同じ形を出し、現行のコードはどれも出さない（黒板太字の C と、何も残らない本文になる）。
合成の原稿なので、実物で出ないことの確認は再取り込みまで残る。
