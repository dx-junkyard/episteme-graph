---
id: IK-1226
title: "論文レーダーの検索式が長い句（Horndeski theory of gravity）を完全一致だけで引き、同じ主題の論文（Horndeski gravity）に 1 件も当たらない"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/paper_radar_design.md §26"
feature_context:
  realizing: "起点の論文の主題に近い論文を、arXiv の検索で取った網から近さで並べて教員に提示する"
  layers: [paper_radar, paper_discovery]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [contract]
    governance: [none]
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
    接続軸 contract — 供給側（radar.title_thesis_keyphrases）は X of Y の複合語を 1 句として保つ（§23）が、検索式側（search.build_search_query）は全語句を all:"…" の完全一致にしたため、言い回しの句は同じ主題の論文に当たらなかった。供給と検索式の契約が片側だけ変わった。処理軸 logic（確信度 medium）。arXiv の句検索の挙動は live で確かめていない（禁止）ので、原因のうち「網が暗黒物質で埋まった」分は IK-1225 と重なる。
generalization:
  level: repo_pattern
  general_form: "外部検索へ渡す語句の形（句の完全一致）を、語句を作る側の規則（言い回しを保つ複合語）と合わせずに組み、同じ主題の言い換えに当たらない"
pattern: contract-changed-one-side
discovery:
  perspective: [symptom_report, data_inspection]
  note: "教師ペルソナ T2 が実物の教材 06b3d852 / 18f79546 / bf2204b2 でレーダーを使い込み、所見として記録した（uxsim/runs/goal_loop/r1/T2.md）。是正担当が保存済みの応答 JSON と開発 DB（読み取りのみ）で原因を確かめた。"
resolution:
  perspective: [single_point_fix, canonical_source]
  note: "search.keyphrase_query_term を 1 箇所に置き、内容語 3 語以上で of を挟むか主題を担う語（ハイフン・数字・語中や 2 語目以降の大文字）を含む句は、完全一致に加えて内容語の AND（各語は引用符）でも引く。画面の一致チップ（matched_keyphrases）と当たり外れの事実文（keyphrase_hits）も同じ規則 keyphrase_matches_all_words を通す。小文字の一般語の句（Linear perturbation theory）は完全一致のまま。"
  landed_in:
    - "backend/core/paper_discovery/search.py"
    - "backend/tests/test_paper_radar_wave26.py"
    - "docs/features/paper_radar_design.md §26"
  verification:
    methods: [guardrail]
    unverified:
      - "arXiv の all: で引用符付きの語の AND が意図どおりに当たること（live 呼び出しは禁止のため検索式の文字列でだけ確かめた）"
      - "AND に倒した句が網を一般語へ広げないか（実網の分布は未測定）"
      - "分野購読（arXivから探す）の検索式も同じ規則で変わる — 購読の網の変化は未測定"
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "検索項と画面の一致チップを同じ判定関数に通した"
related: []
view_of: []
history: []
---

## 課題

症状: Horndeski の起点で「Horndeski theory of gravity」が取得した候補のどれにも当たらない。

原因: 語句を作る側は言い回しを保ち、検索式は句の完全一致だけで引いていた。

## 発見の観点

教師ペルソナ T2 の実物での使い込みの所見（uxsim/runs/goal_loop/r1/T2.md）を、保存済みの応答と開発 DB（読み取りのみ）で確かめた（symptom_report / data_inspection）。

## 解決の観点

検索項と一致判定を同じ関数に寄せ、長い句は語のすべてでも当たるようにした。

## 一般化

外部検索へ渡す語の形は、語を作る側の規則と同じ場所で決める。
