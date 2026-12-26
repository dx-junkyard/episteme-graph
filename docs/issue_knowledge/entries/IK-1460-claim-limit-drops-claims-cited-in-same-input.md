---
id: IK-1460
title: "主張を入力に載せる上限が、同じ入力の中心命題・支持構造が指す主張まで落とし、渡さなかった事実も進行の記録に出ていなかった"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
  - "docs/pipeline/overview.md"
feature_context:
  realizing: "中心命題と支持構造を、その裏付けになる主張と一緒に後段の抽出へ渡す"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [contract]
    governance: [budget]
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
    確認済み: 実運転の入力（seq 24164 / 24423 / 24676）で、参照の ID は atomic な子に揃っているのに accepted_claims に無いものがあった。dsl_linking の選抜は中心命題の参照を「落ちた」という印にだけ使い、残す条件に使っていなかった。上限はコード定数で、全体順位で切るため診断・仮定の節が落ちた。処理軸 logic = 選抜の条件に参照が入っていない。接続軸 contract = 参照する側と参照される側が別々に選ばれる。統制軸 budget = 上限の掛け方。
generalization:
  level: general
  general_form: "一つの入力の中で、参照する側と参照される側を別々に間引くため、指し先の無い参照が後段へ渡る"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, trace_walk]
  note: "論文 10 本の実運転で、応答者が「thesis_nodes の claim_id が accepted_claims に無い」と注記していた。"
resolution:
  perspective: [explicit_contract, order_and_budget]
  note: >-
    参照される主張は上限に数えず必ず載せ、残りにだけ上限を掛ける。上限は env で変えられ、節単位の層化で配り、渡さなかった主張を両ステージの coverage に出す。部品生成の文字数の予算で一覧を間引くときも、同じ入力の DSL が引く主張を先に残す。既定の上限値は文脈サンプリングとして残した。
  landed_in:
    - "src/episteme_graph/agents/claim_object_builder/downstream_claims.py"
    - "src/episteme_graph/agents/dsl_linking/input_builder.py"
    - "src/episteme_graph/agents/component_assembly/input_builder.py"
    - "backend/core/document_pipeline/orchestrator.py"
    - "src/tests/agents/claim_object_builder/test_downstream_claims.py"
    - "backend/tests/test_pipeline_coverage_report.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "開発スタックでの流し直し（実際の LLM 応答で DSL と部品の根拠が良くなるか）は未実施"
      - "参照の多い論文で入力が長くなることの費用と応答の質への影響"
      - "部品生成の式・DSL ノード・DSL エッジの先頭からの上限は残っている（今回の対象外）"
      - "選ばれなかった主張の coverage の記録（DB を見ていない。要求の控えだけで確かめた）"
related: [IK-0807, IK-1462]
view_of: []
history: []
---

## 課題

後段の入力は、中心命題・支持構造（参照する側）と採択主張の一覧（参照される側）を並べて渡す。一覧は重要度の順で上限まで選ばれ、参照されていることは選抜に効かなかった。そのため、診断的な帰結や仮定を支える主張が一覧から落ち、参照だけが残った。

## 発見の観点

実運転の入力を機械で突き合わせ、参照と一覧の差を取った（`data_inspection`）。ID の形は揃っていたので、落ちた段を選抜まで辿った（`trace_walk`）。

## 解決の観点

参照と一覧は一つの契約なので、参照される主張を上限の外に置いた。実運転の応答から主張を組み直して新しい入力を作り、参照が一覧の中で解決することを確かめた。

## 一般化

参照と実体を一緒に渡す入力では、実体を間引く規則が参照を知っていないと、指し先の無い参照ができる。

## 2026-12-26 の流し直しでの確認

効いた。DSL の要求（seq 24708・24777・24790・25045・25084・25154・25209）と部品生成の要求（24703・24710・24780・24794・25051・25088・25158・
25210）のすべてで、中心命題・支持構造が指す主張は同じ入力の一覧の中で解決した。是正前の要求（24676・24686）では、同じ照合で一覧に無い
参照が出る。24686 と 24703 は同じ論文の部品生成で、前後の比較になる。

残り: 入力は長くなり、部品生成の要求は大きい（25051）。応答の質への影響は比べていない。
