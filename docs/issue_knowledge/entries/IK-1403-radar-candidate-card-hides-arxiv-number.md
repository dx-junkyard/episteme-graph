---
id: IK-1403
title: "論文レーダーの候補カードで arXiv の番号がリンクの中にしか無く、人に「この論文」と伝えられなかった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/paper_radar_design.md §28"
feature_context:
  realizing: "研究者が論文レーダーの候補を見て、気になる論文を番号で人に伝える・控える"
  layers: [paper_radar, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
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
    接続軸 information — 候補 DTO は arXiv の番号を持ち、カードもリンク先に使っていたが、読める文字として画面に出していなかった。
generalization:
  level: repo_pattern
  general_form: "画面が持っている識別子をリンクの中だけに使い、利用者が読み取って他所へ持ち出せる形で見せない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: "ループ量子重力の研究者役が、候補を指導教員に伝えようとして番号が画面に無いことを挙げた（LQG 周回 C8）。"
resolution:
  perspective: [single_point_fix]
  note: >-
    candidateCardHtml のメタ行に「arXiv: {番号}」を足す（既存のエスケープを通す・新 API・アンカーなし）。
  landed_in:
    - "frontend/public/js/admin-paper-radar.js"
    - "backend/tests/test_paper_radar_ui_static.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の画面での見え方（反映後）"
      - "ディスカバリーのモーダルの候補行（同じ症状があるかは見ていない）"
related: []
view_of: []
history: []
---

## 課題

論文レーダーの候補カードで、arXiv の番号はタイトルのリンクの中にしか無く、画面の文字として読めなかった。

## 発見の観点

研究者役の所見から、候補カードの HTML を読み、番号がリンク先の URL にだけ使われていることを確かめた。

## 解決の観点

カードのメタ行に番号を読める文字として足した。

## 一般化

利用者が人に伝える・控える識別子は、リンクの中だけでなく読める文字として画面に出す。
