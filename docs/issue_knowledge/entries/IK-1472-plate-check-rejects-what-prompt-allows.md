---
id: IK-1472
title: "論文の図解の検査が、普通の言い切りの結論と、プロンプトが認めた分かれ道の図の再掲を不備と数え、要らない作り直しを頼んだ"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "図解の構成の不備だけを 1 回の作り直しで直す"
  layers: [shared_infra]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [contract]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 結論の文かどうかを固定の語の部分一致で見ており、「分かっ」はあるのに「分かり」が無く、可能の形も拾わなかった。接続軸 contract — 分かれ道の図を結果で出し直してよいとプロンプトと枚数の上限が定めるのに、後から足した近い重複の検査がその例外を知らなかった。
generalization:
  level: general
  general_form: "生成側に許した形を検査側が知らないと、指示どおりの出力が不備として差し戻され、直させるたびに費用と新しい崩れが増える"
pattern: contract-changed-one-side
discovery:
  perspective: [trace_walk, data_inspection]
  note: "作り直しの要求 4 件（seq 24802・24914・24915・25159）に付いた前回の図を検査の関数に通し、どの文と組が落ちたかを見た。24914 で直した文は 2 つのことを 1 文に詰め、照合 24920 で長いと指摘され 24926 でまた作り直された。"
resolution:
  perspective: [canonical_source]
  note: >-
    プロンプトを正とし（設計書の枚数の上限も同じ前提）、舞台か問いの 1 枚と結果の 1 枚で答えの欄が違う組だけを重複から外す。結論の語に活用形を足し、可能の形は「だから」「これで」などで受けた文だけで数える。作り直しの指示には 1 文に詰め込まないことを足す。
  landed_in:
    - "backend/core/visual_explainer/validator.py"
    - "backend/core/visual_explainer/prompt.py"
    - "backend/tests/test_visual_explainer_picture_plates.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "作り直しの要求が実際に減るか（AI の呼び出しをしていない）"
      - "受ける語の後に手順の文が来たときの見逃し（「だから、次に幅を調べます」は意味の文と数えられる）"
related: [IK-1466, IK-1470]
view_of: []
history: []
---

## 課題

結果の図の原稿が「分かりました」「たどれるようになります」「外せます」で終わると、意味を言っていないとして図解全体の作り直しが 1 回走った。
問いの分かれ道を結果で答えとして出し直した図は、近い重複として別の絵への置き換えを求められた。

## 発見の観点

作り直しの要求から前回の図を取り出し（`trace_walk`）、検査の関数に通して落ちた理由と原稿を並べた（`data_inspection`）。

## 解決の観点

生成側の規則を正として検査の例外を揃えた（`canonical_source`）。4 件の前回の図は、直した検査ではどれも該当しない。

## 一般化

検査を足すときは、生成側が認めている形を検査の例としてテストに置く。
