---
id: IK-1401
title: "式の多い論文で、問われた式が対話の材料の予算の外に落ち、AI が「材料に見当たりません」と答えた"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/graph_dialogue_review_design.md §19"
feature_context:
  realizing: "教員がグラフレビューで論文全体について AI と対話し、特定の式を尋ねる"
  layers: [graph_review, deliberation_w]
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
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 式の材料は 30 行の予算で切られ、選ぶ順は論文側の手がかり（理論モジュールの出力・印字番号・章の代表）だけで、そのターンの問いを見ていなかった。接続軸 information — 問いの語は route にあったのに式の選択へ渡っていなかった（medium）。
generalization:
  level: repo_pattern
  general_form: "材料を予算で切るとき、選ぶ順をその場の問いと無関係な代理の手がかりで決め、問われた物が予算の外に落ちる"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [symptom_report, data_inspection]
  note: "ループ量子重力の論文（式が多い）を読む研究者役が、構成図にある面積の固有値の式を尋ね「渡された材料には見当たりません」と返された（LQG 周回 C1）。"
resolution:
  perspective: [carry_through, single_point_fix]
  note: >-
    route が教員の問い（user_content）を build_equation_digest(query=) に渡し、_query_terms が英数字の語・漢字やカタカナの連なりを取り（汎用語は除く）、説明・章名・式に語が現れる式を _MAX_QUERY_EQUATION_LINES（12）まで先に選ぶ。残りは従来の優先順。埋め込み・LLM は使わない。
  landed_in:
    - "backend/core/deliberation/graph_dialogue.py"
    - "backend/api/routes/deliberation.py"
    - "backend/tests/test_graph_dialogue_equations.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の LLM 応答（live 呼び出しをしていない）"
      - "記号だけの問い（語が取れない問い）では従来の優先順のまま"
related: []
view_of: []
history: []
---

## 課題

グラフ全体の AI 対話に渡す「この論文の式」は 30 行の予算で切られる。式の多い論文では、教員が尋ねた式が予算の外に落ち、AI が「渡された材料には見当たりません」と答えた。

## 発見の観点

同じ論文で grounding を組み直し、尋ねた式が式の区画に入っていないことを確かめた（問いを入れずに組むと予算外）。

## 解決の観点

そのターンの問いを式の選択まで運び、問いに当たる式を先に枠へ入れた（予算の値は変えず、選ぶ順だけを問いに結んだ）。

## 一般化

材料を予算で切るときは、その場の問いに当たる物を先に選ぶ。代理の手がかりだけで順を決めると、問われた物ほど落ちる。
