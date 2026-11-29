---
id: IK-1261
title: "解析の再実行で landscape_placement が再び LLM を呼び、前の実行の方法の配置（統計推論・数値シミュレーション）が superseded になり消える"
status: open
recorded_at: 2026-11-26
resolved_at: null
sources:
  - "docs/features/corpus_roaming_design.md §15"
feature_context:
  realizing: "論文を分野の地図の複数の観点に配置し、学習者が観点ごとに論文を探す"
  layers: [knowledge_landscape, corpus_roaming]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [none]
    governance: [review]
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
    統制軸 review — Simulation-Based Priors…（dc69c78b）は 2026-11-20 の配置で numerical_simulation / statistical_inference（method）に置かれていたが、2026-11-21 01:14 の同じ run の再実行（created_by=pipeline・superseded 5・created 3）で LLM が method の観点を出さず、LS3（inferred は再解析で置き換えてよい）により消えた。ベクトルの前置き絞り込みは適用されておらず（applied=false）、上限（8）にも届いていない。骨格には該当ノードがある。配置の揺れを人が見る前に、前の推定が黙って置き換わる。
generalization:
  level: general
  general_form: "非決定的な推定を再実行で丸ごと置き換え、前の推定にあった観点が人の目を経ずに消える"
pattern: reexecution-overwrites-human-decision
discovery:
  perspective: [data_inspection]
  note: >-
    学生ペルソナ S3（統計・機械学習の修士・宇宙論は初めて）が実物で論文の海とコース外の議論を使い込んだ所見（uxsim/runs/goal_loop/r1/S3.md・画面の写し）を、是正担当が開発 DB（読み取りのみ）と作業ツリーのコードで確かめた。
resolution:
  perspective: [pending]
  note: >-
    未解決（指揮者の判断待ち）。再提案は LLM を呼ぶため実行していない。選択肢: 教員が landscape モーダルで再提案する / 再実行で消える inferred の観点を差分として記録する。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

症状: 題に Simulation-Based Priors とある論文が、論文の海の「統計推論」「シミュレーション」の絞り込みに出ない。

## 発見の観点

開発 DB（読み取りのみ）で landscape_placements の履歴と run の stage_outputs を突き合わせた（data_inspection）。

## 解決の観点

未解決（pending）。

## 一般化

推定の再実行で消える観点は、消えたことを残す。
