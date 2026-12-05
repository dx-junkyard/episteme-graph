---
id: IK-1308
title: "研究者に開いたルートの応答の中に、学習者の集約に由来する値が混ざっていた（台帳の印・ゼミ前ブリーフ・次にやること・Copilot の道案内）"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/researcher_role_design.md"
feature_context:
  realizing: "研究の面だけを開き、学習者の集約には届かないロールを足す"
  layers: [auth_visibility, doubt_d, seminar_brief, guidance_g, admin_copilot, indicator_catalog]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [condition]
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
    接続軸 condition — 「学習者の集約を読めるか」という条件はルートの入口でだけ判定され、応答を組み立てる関数には渡って
    いなかった。入口を研究の権能で開くと、中で計算される 学習者の集約由来の値（台帳の「素朴な問い」の印・ゼミ前ブリーフの
    つまづきの段階と「学習者からの問い」・次にやることの「使い方の不足」とコースのルール・閉じたタブへの道案内）が
    そのまま返る。処理・構造・統制の軸は見たが要素なし（各関数は単体では正しい）。
generalization:
  level: general
  general_form: "入口の判定を細かく分け直すと、入口の内側で一括に通していた別の条件が、分けた先の一部で外れる"
pattern: condition-not-propagated
discovery:
  perspective: [inventory, guardrail_failure]
  note: >-
    開く予定の全ルートについて応答の中身を走査し、台帳とゼミ前ブリーフの 2 か所を見つけた。残りの 2 つ（次にやることのルール・
    閉じたタブへの道案内）は、制度指標カタログから学習者の集約のルートを機械的に取る検査と、研究者に届く登録簿の項目を
    調べる検査が赤になって見つかった。
resolution:
  perspective: [required_argument, guardrail_fix]
  note: >-
    権能を引数で受け、無ければその区画を作らない（ゼミ前ブリーフは include_learner_signals・台帳の印は権能の判定の内側で計算）。
    次にやることはルールごとに要る権能を持たせ、Copilot の登録簿は操作ごとの必要な権能を 1 か所から引く。
    学習者の集約のルートは制度指標カタログから取り、研究の権能で開いていないことを検査で固定した。
  principles:
    - principle: enforce-condition-in-query-with-required-argument
      use: consulted
      note: "DB の問い合わせではなく応答の組み立てに当てた。既定値は従来の呼び出しを壊さないため True のままにし、ルートが明示して渡すことを検査で固定した"
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "ロール → 権能の表を 1 か所に置き、全ルートを走査して『宣言どおりの集合だけが研究者に開く』ことを固定した"
  landed_in:
    - "backend/core/role_policy.py"
    - "backend/core/route_capabilities.py"
    - "backend/core/doubt/seminar_brief.py"
    - "backend/api/routes/doubt.py"
    - "backend/core/admin_assistant/next_steps.py"
    - "backend/tests/test_researcher_role_guardrails.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "研究者に開いた約 190 本のうち、応答の全フィールドを 1 本ずつ目で読んだのは学習者の集約に関わる語を含むものだけ（語の走査に掛からない形の混入は見ていない）"
      - "指標カタログに登録されていない学習者由来の値があれば、機械的な検査の外になる"
related: []
view_of: []
history: []
---

## 課題

研究者ロールでは、グラフレビューから開く台帳の行・ゼミ前ブリーフ・「次にやること」・操作アシスタントを研究の権能で開く。
入口は正しく開閉できたが、応答の中に学習者の集約に由来する値が残っていた。

- 台帳の行の「素朴な問い」の印（学習者の問いの k-匿名の集約の有無）
- ゼミ前ブリーフの区画①のつまづきの段階ラベルと、区画④「学習者からの問い」
- 「次にやること」の「使い方の不足」（学習者の使い方の質問の集約）と、コースの状態を見るルール
- 操作アシスタントの、閉じたタブ（関心集約）への道案内

## 発見の観点

開く面の棚卸し（応答の中身の走査）と、指標カタログから機械的に組んだ検査の失敗。

## 解決の観点

権能を引数で受けて区画ごと作らない。ロールとの対応は 1 か所の表から引き、全ルートの走査で固定する。

## 一般化

入口の判定を細かく分け直すとき（1 つの判定に束ねていた条件をほどくとき）は、入口の内側で暗黙に成り立っていた条件を
洗い出し、応答を組み立てる関数へ引数として渡す。洗い出しは人の目だけに頼らず、条件に当たる面の一覧
（ここでは制度指標カタログ）から機械的に取る。
