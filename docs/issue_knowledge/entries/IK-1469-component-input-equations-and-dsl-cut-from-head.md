---
id: IK-1469
title: "部品生成の入力が式と DSL を先頭から固定件数で切り、同じ入力の中心命題と DSL が指す式の大半が落ちていた"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
  - "docs/pipeline/overview.md"
feature_context:
  realizing: "中心命題と DSL が指す式の中身を見ながら、再利用できる部品を組み立てる"
  layers: [pipeline_a, deployment]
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
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    確認済み: 式の多い論文の要求（seq 22281 / 22418 / 24686）で、載った式は全件の一覧の先頭 24 件と一致した。seq 22418 では中心命題・DSL が指す式の大半が載っていなかった。DSL のノードと辺は同じ先頭切りだが、見た 5 件の要求では上限に達していない。落とした事実はどこにも報告されていなかった。前の是正（IK-1460）で足した主張の上限の env は、設定の宣言と .env.example に無かった。
generalization:
  level: general
  general_form: "一つの入力の中で、参照する側と参照される側を別々に、しかも並び順の先頭から間引くため、後半の実体が落ちて参照だけが残る"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, inventory]
  note: "IK-1460 が未是正と記した残り。要求の式の一覧と、中心命題・DSL の参照の差を取った。"
resolution:
  perspective: [explicit_contract, order_and_budget]
  note: >-
    中心命題・DSL が指す式を先に載せ、残りの枠を式の選び方の正本（主張が指す式・結果の式・節単位の層化）で埋める。DSL は根拠の節で層化し、載せた辺の両端のノードは上限の外で必ず載せる。上限は env で変えられ（0 = 上限なし）、既定値は変えていない。渡さなかった分は種別ごとに診断へ残す。env は設定と .env.example に宣言し、既定値の一致をテストで固定した。
  landed_in:
    - "src/episteme_graph/agents/component_assembly/input_builder.py"
    - "src/episteme_graph/agents/component_assembly/agent.py"
    - "src/episteme_graph/agents/component_assembly/schema.py"
    - "backend/core/config.py"
    - ".env.example"
    - "src/tests/agents/component_assembly/test_input_material_limits.py"
    - "backend/tests/test_stage_input_coverage.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "開発スタックでの流し直し（部品の根拠が良くなるか）は未実施"
      - "実運転の材料から新しい入力を組み直しての比較はしていない（合成の材料だけ）"
      - "stage_outputs の coverage は主張だけのまま。式と DSL を合算する口は入力 builder に用意したが、orchestrator の呼び出しに渡していない（別の担当が編集中）"
      - "中心命題・支持構造のノード（上限 24）は先頭切りが残っている。見た要求では上限に達していない"
      - "dsl_linking の式の上限はコード定数のまま"
      - "参照の解決以外の、部品の根拠の良し悪しの比較"
related: [IK-1460, IK-0722]
view_of: []
history: []
---

## 課題

部品生成の入力は、式の詳細を先頭 24 件だけ載せていた。式の多い論文では後半の結果の式が落ち、中心命題と DSL の参照だけが残った。

## 発見の観点

要求の中の一覧どうしを突き合わせた（`data_inspection`）。同じ形の切り方がほかに残っていないかを入力 builder の中で数えた（`inventory`）。

## 解決の観点

主張側と同じ規則（参照されるものは必ず載せる・残りを節で層化・env・報告）に揃えた。式の選び方は新しく書かず、既存の正本を使った。

## 一般化

上限を是正するときは、同じ入力に載る素材の種別を全部数える。

## 2026-12-26 の流し直しでの確認

効いた。部品生成の要求（seq 24703・24710・24780・24794・25051・25088・25158・25210）のすべてで、中心命題と DSL が指す式は式の詳細の一覧に載っていた。
是正前の同じ論文の要求（24686）では、DSL が指す式が一覧に無かった。DSL の辺とノードは、どの入力でも使える ID の一覧と同じだけ載り、上限に
当たっていないので、DSL の層化と両端のノードの規則は通っていない。
