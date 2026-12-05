---
id: IK-1207
title: "グラフレビュー・論文層・教材一覧を開くだけで api-server がメモリ不足で落ちる（重複 step 間の全対全の辺と、全 stage の生成ログを丸ごと読む読み出し）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/graph_paper_layer_design.md"
  - "docs/features/graph_dialogue_review_design.md"
feature_context:
  realizing: "保存済みの理論操作グラフと解析の生成ログを、グラフレビュー・論文層・理論モジュール・教材一覧の画面に読み出す"
  layers: [graph_review, graph_paper_layer, pipeline_a]
classification:
  axes:
    processing: [resource]
    structure: [representation, responsibility]
    connection: [none]
    governance: [budget]
  axis_confidence:
    processing: high
    structure: high
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 resource — 1 回の読みで常駐メモリが数 GB に達し、コンテナが OOM で落ちた（実測は resolution.note）。
    構造軸 representation — 理論操作グラフの式の詳細層は「先行するすべての出し手から辺を張る」規則で、導出チェーンが
    同じ step を chain ごとに繰り返すため、重複数 × 受け手数の辺ができていた（同じ受け渡しを言う辺の重複）。
    論文層はノードごとに導出チェーン全体の手順を複製していた。構造軸 responsibility — 生成ログの読み出し
    （document_run_artifacts / resolve_artifact_runs / load_run_artifacts）が全 stage の payload を丸ごと返す設計で、
    1 stage しか使わない読み手（教材一覧の見出し・論文層・根拠索引）まで理論操作グラフの生成ログを載せていた。
    統制軸 budget — 読み出しの大きさに上限も宣言も無かった。接続軸は none（段階間で値は落ちていない）。
    型は辞書に「読み出しの大きさ」の型が無く、予算超過の external-budget-exceeded に近似（確信度は低）。
generalization:
  level: repo_pattern
  general_form: "成果の大きさが入力の二乗で増える表現と、使わない部分まで丸ごと読む読み出しが重なり、最大の 1 件を開くだけで共有プロセスが落ちる"
pattern: external-budget-exceeded
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    開発スタックで api-server が 3 回 exit 137。保存行と生成ログの大きさを DB で読み、サーバの外で各読み出し関数を
    直接呼んで常駐メモリの増分を測った（生成ログ 1 件の読みだけで約 1.9 GB、グラフ本体で約 0.5 GB）。
resolution:
  perspective: [representation_change, order_and_budget]
  note: >-
    ①辺の表現: 同じ型（操作・入出力の式と主張が同一）の出し手からの辺は受け手にいちばん近い 1 本だけを残す規則を
    edge_folding.py に置き、構築時（normalizer）と読み時（保存済みグラフ）の両方が同じ意味で使う。型の違う出し手は
    畳まない。読み時は辺を DB 側で jsonb_array_elements に展開して流しながら畳み、畳んだ事実を数なしの事実文で出す。
    ②生成ログの読み出しに stages / exclude_stages を足し SQL 側で絞る。表示の読み手の入口
    （refs.document_run_artifacts）は理論操作グラフの生成ログを既定で読まない。教材一覧は document_structure だけ。
    ③論文層の導出手順はチェーンごとに derivation_chains へ 1 回だけ載せ、根拠索引は論文層が読んだ生成ログを
    受け取る（二重読みをやめた）。実測（辺 62,753 本の論文）: グラフ取得の常駐メモリ増分は約 2.5 GB から約 0.13 GB、
    応答は 57 MB から 6 MB、論文層は約 2.6 GB / 84 MB から約 0.12 GB / 16 MB、理論モジュールは約 2.4 GB から約 0.07 GB。
    教材一覧の生成ログ読みは約 2.8 GB から約 0.03 GB。
  landed_in:
    - "src/episteme_graph/agents/component_graph/edge_folding.py"
    - "src/episteme_graph/agents/component_graph/normalizer.py"
    - "backend/core/component_graph_read.py"
    - "backend/core/document_pipeline/persistence.py"
    - "backend/core/deliberation/refs.py"
    - "backend/core/graph_paper_layer/builder.py"
    - "backend/api/routes/theory_components.py"
    - "backend/api/routes/admin.py"
    - "backend/tests/test_graph_read_memory_bound.py"
    - "src/tests/agents/component_graph/test_edge_folding.py"
  verification:
    methods: [scratch_db, guardrail]
    unverified:
      - "稼働中の api-server（コンテナ）での再現は行っていない（サーバの外で同じ関数を呼んで測った）"
      - "既存の保存行と生成ログは書き換えていない。再解析までは保存行が大きいまま残り、読み出しで畳む"
      - "保存の段（IK-1197）での常駐メモリは測っていない"
      - "縮退のスナップショットを持たない旧 run は、グラフ取得時に従来どおり生成ログを丸ごと読む"
      - "論文層の応答は辺の畳み込み後も式の一覧がノードごとに並ぶため、最大の論文で十数 MB 残る"
related: [IK-1197]
view_of: []
history: []
---

## 課題

症状: 式の多い論文でグラフレビューを開く・論文層を 1 回取得する・教材一覧を 1 回開くだけで、api-server（Docker VM
全体で 7.6GB）がメモリ不足で落ちた。

原因（確定）: 3 つが重なっていた。

1. 理論操作グラフの式の詳細層は、先行するすべての step のうち出力が後続の入力に重なるものから辺を張っていた。導出
   チェーンは同じ step を chain ごとに繰り返す（実測: ノード 1,197 の型は 98 種、同じ工程が最大 46 回）ので、同じ式を
   出す重複 k 個 × 使う step m 個の辺ができ、1 本の論文で辺 62,753 本・保存行 59 MB になった。
2. 生成ログの読み出しが全 stage の payload を返し、理論操作グラフの生成ログ（同じ論文で 219 MB）まで読み手が載せて
   いた。グラフ取得は根拠索引で 1 回、論文層は 2 回、理論モジュールは 1 回、教材一覧は全教材分を読んでいた。
3. 論文層はノードごとに導出チェーン全体の手順を複製していた。

## 発見の観点

コンテナの強制終了の報告（symptom_report）から、保存行・生成ログの大きさと、読み出し関数ごとの常駐メモリの増分を実データで測った（data_inspection）。

## 解決の観点

辺の表現を変えた（representation_change）: 同じ受け渡しを言う重複辺を、構築時と読み時の同じ規則で畳む。読み出しの
大きさを統制した（order_and_budget）: 生成ログは必要な stage だけを SQL 側で読み、グラフの辺は DB 側で流しながら畳む。

## 一般化

成果の大きさが入力の二乗で増える表現と、使わない部分まで丸ごと読む読み出しは、それぞれ単独では「重い」で済むが、
重なると最大の 1 件で共有プロセスが落ちる。表現側は同じ意味の重複を作らない規則にし、読み出し側は必要な部分だけを
絞って読む引数を持たせ、既定で巨大な部分を読まない入口を用意する。IK-1197（保存の段で落ちる）は同じ辺の爆発の
保存側の現れで、新しく作るグラフでは辺の本数がノード数の定数倍に収まる。
