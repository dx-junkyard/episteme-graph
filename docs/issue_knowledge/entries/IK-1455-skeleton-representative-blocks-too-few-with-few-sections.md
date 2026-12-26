---
id: IK-1455
title: "論文の骨格の代表ブロックを節ごとの先頭と末尾から取るため、節の少ない短報では表紙と謝辞しか渡らず、主張が題名からの推定になった"
status: resolved
recorded_at: 2026-12-24
resolved_at: 2026-12-24
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "節の少ない短い論文でも、本文を材料に論文の骨格が組まれ、主張の採否がそれを前提に進む"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 代表を節ごとの位置（先頭と末尾）で選ぶ条件が、節の数が少ない入力では材料の量も中身も確保しない。接続軸
    information — 本文は文書構造にあるのに骨格の入力へ届かず、後段は推定の骨格を前提に進んだ。構造軸は low — 節を抽出の単位に
    していること自体を問題と見る余地があるが、節が十分ある入力は変えずに直るので none とした。
generalization:
  level: repo_pattern
  general_form: "入れ物ごとに決まった位置から代表を取る抽出は、入れ物が少ない入力で材料が足りなくなり、位置がたまたま指した中身の無い部分が代表になる"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: "論文の追加取り込み（2026-12-24）で、骨格の確認の注記に代表ブロックが少ない・本文が途中で切れている旨が出て確信度が下がっていた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    代表が足りない論文だけ、本文の段落を文書の順で区間の中央から等間隔に足し、ブロックの本文も長めに渡す。節が十分ある論文の入力は
    変わらない。
  landed_in:
    - "src/episteme_graph/agents/paper_skeleton/input_builder.py"
    - "src/tests/agents/paper_skeleton/test_input_builder.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実物の論文を流し直した骨格が本文由来になったかは未確認（開発スタックで流し直し中）"
      - "節は多いが各節が長い論文（代表は足りる判定になる）での取りこぼし"
      - "等間隔の選び方が結論の段落を外す場合"
related: [IK-1444]
view_of: []
history: []
---

## 課題

論文の骨格の代表ブロックは「節ごとに先頭と末尾の段落」で、本文は短く切って渡していた。見出しの無い短報は節が一つなので渡る本文が
ごくわずかになり、しかも先頭と末尾は表紙のレポート番号や謝辞になりやすい。ある短報では主張が題名からの推定になり、後段の主張採否も
それを前提に進んだ。

## 発見の観点

骨格の確認の注記と代表ブロックの中身を読んだ（`data_inspection`）。

## 解決の観点

代表を組む一つの処理で、足りないときに本文全体から足せば直ると見立てた。単体テストと agents の既存テストで確かめた。

## 一般化

入れ物と位置で代表を決める抽出は、選んだ中身に本文があるかを見ないので、入れ物の少ない入力で表紙や謝辞が代表になる。
