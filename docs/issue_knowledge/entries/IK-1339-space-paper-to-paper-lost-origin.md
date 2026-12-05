---
id: IK-1339
title: "知識の空間で論文から論文へ移っても、来た元の論文を画面とサーバが受け渡さず、なぜ近いかが出ず、比べる相手も直前の 1 本に固定された"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先をたどる画面）"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [target]
    governance: [none]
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
    接続軸 target — 近傍の要求は中心の参照だけで、来た元の論文がサーバに渡らなかったので、2 本の論文の 1 つ先の重なりを導けなかった。比べる相手も画面が直前の 1 本（lastTrailPaper）に固定していた。どの論文と比べるか・どこから来たかという対象が段の間で落ちる。処理・構造・統制は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "移動の文脈（どこから来たか）を要求に載せないと、着いた先で「なぜここか」を言えない"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [symptom_report]
  note: "第 2 周の再演（P4 #12・N3・P2 N5）で、2 つ先の論文へ移ってもなぜ近いかが書かれず、比べたい相手を選べないと指摘された。"
resolution:
  perspective: [carry_through]
  note: "neighborhood に任意の from=paper:… を受け、中心も論文なら shared_with_origin（重なる点の名前・種類・確定か・事実文。数を出さない）を返す。読めない from は 404。画面は論文へ移るとき来た元の論文を from に載せ、比べる相手は通ってきた論文（出発点を含む）から新しい順に 3 つまでボタンで出す。"
  principles: []
  landed_in:
    - "backend/api/routes/knowledge_space.py"
    - "backend/core/knowledge_space/builder.py"
    - "backend/core/knowledge_space/schema.py"
    - "frontend/public/js/knowledge-space.js"
    - "backend/tests/test_knowledge_space_wave2.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "開発スタックの実機の API には載せていない（稼働中の api-server は直す前のコード）。ハーネスで本物の DTO を描いて確かめた"
related: []
view_of: []
history: []
---

## 課題

論文から論文へ移っても、なぜ近いかが分からず、比べる相手を選べなかった。

## 発見の観点

第 2 周の再演（P4 #12・N3・P2 N5）で、2 つ先の論文へ移ってもなぜ近いかが書かれず、比べたい相手を選べないと指摘された。

## 解決の観点

来た元の論文を要求に載せ、サーバが決定論で重なりを返す。

## 一般化

移動の文脈は画面の中だけに持たず、要求に載せる。
