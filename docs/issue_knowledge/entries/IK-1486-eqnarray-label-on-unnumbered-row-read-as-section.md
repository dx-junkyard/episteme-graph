---
id: IK-1486
title: "eqnarray の番号の付かない行に書かれた式のラベルが、直前の節を指すと読まれ、本文の式の参照が「(Sec. 3.3)」になった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX の本文の式の参照が、紙面と同じ式の番号で読める"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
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
    処理軸 logic — 番号の付かない行の \label は直前の参照先を指す、という align 系の規則を eqnarray にも当てていた。eqnarray は環境の先頭と番号の付いた行の後で参照先を次の番号に進めるので、同じ行のラベルは次に付く番号を指す。最小の断片（1 行目に \label と \nonumber、2 行目に番号）で同じ誤りが出た。
generalization:
  level: general
  general_form: "ある書式で正しい解決の規則を、参照先の進め方が違う別の書式にも一律に当てる"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [data_inspection, reproduction]
  note: "gr-qc/9606089 の tex_b88（seq 24624）と 1305.3463 の「Eq. (Sec. 4.2)」（seq 25022）を、番号付けの読み方ごとに断片で再現した。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    eqnarray では番号の付かない行のラベルを控え、次に番号の付く行の番号を割り当てる。後ろに番号の付く行が無ければ、式であることだけを残してラベルを表示する。align 系は従来どおり。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_structure_ik1486.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実物の原稿を取り込み直すこと（原本は手元に無く、要求の本文と最小の合成断片だけで確かめた。取り込み済みの教材は再取り込みまで変わらない）"
      - "1305.3463 の「Eq. (Sec. 4.2)」が同じ書き方によること（形からの推定）"
related: [IK-1487, IK-0697]
view_of: []
history: []
---

## 課題

「each term in (Sec. 3.3) separately becomes symmetric」のように、式の参照が節の番号で本文に入り、主張と式の意味づけの入力にそのまま渡っていた。

## 発見の観点

要求の本文で「(3.7), (Sec. 3.3)」と並ぶことから、式のラベルの一部だけが節に落ちると分かった。行ごとの番号付けを読む箇所を断片で試した（`reproduction`）。

## 解決の観点

参照先の進め方が違う環境だけを分けた。違う番号を作るより、分からないときはラベルを残す。

## 一般化

書式の規則は環境ごとに違う。1 つの環境で確かめた規則を別の環境へ広げるときは、その環境で番号がいつ進むかを確かめる。
