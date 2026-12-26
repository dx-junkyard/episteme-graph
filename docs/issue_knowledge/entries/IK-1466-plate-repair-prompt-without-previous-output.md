---
id: IK-1466
title: "論文の図解の最初の作り直しが、前回の図を渡さずに「作り直して」とだけ頼み、足りない図のために全部の図が書き直された"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "図解の検査に落ちた所だけを、1 回の作り直しで直す"
  layers: [shared_infra]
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
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 検査の段は落ちた図と理由と通った図を持っているのに、作り直しの要求には理由の文だけが渡り、前回の出力が落ちていた。照合の後の作り直しは前回の図を渡しており、設計書に渡さないという定めは見当たらない。
generalization:
  level: general
  general_form: "やり直しを頼むときに前回の結果を渡さないと、受け手は直す所を特定できず、通っていた部分まで作り替える"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [data_inspection]
  note: "seq 24431・24572 の要求は指示が数行だけで、指摘の対象の図が載っていなかった。照合の後の作り直し（24449）には載っていた。"
resolution:
  perspective: [carry_through]
  note: >-
    最初の作り直しにも前回の出力の図（持ち手・逐語引用つき）を隔離した区画で添え、機械検査に落ちた図と理由を並べ、当てはまる図だけを直して残りはそのまま返すよう指示する。回数は変えない。
  landed_in:
    - "backend/core/visual_explainer/prompt.py"
    - "backend/core/visual_explainer/builder.py"
    - "backend/tests/test_visual_explainer_builder.py"
    - "backend/tests/test_visual_explainer_material_excerpt.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実際の作り直しで、通っていた図がそのまま返るか（AI の呼び出しをしていない）"
      - "前回の図が残ることで構成の違反が直りにくくならないか"
      - "作り直しのあとに構成の違反が残ったかどうか（検査の結果は要求の控えに出ない）"
related: [IK-1452, IK-1465]
view_of: []
history: []
---

## 課題

絵の型の不足や構成の違反で作り直すとき、要求に前回の図が無く、受け手は「当てはまる図」がどれかを知らないまま全部を書き直していた。

## 発見の観点

2 種類の作り直しの要求を並べ、片方にだけ前回の図があることを見た（`data_inspection`）。

## 解決の観点

後段の作り直しが既に使っている隔離した区画の形に揃えた（`carry_through`）。

## 一般化

やり直しの依頼には、理由と一緒に対象そのものを渡す。

## 2026-12-26 の流し直しでの確認

効いた。最初の作り直しの要求（seq 24802・24810・24914・24915・25159・25219）のすべてに前回の図と理由が入り、応答は理由に当たる図だけを変えて、
残りを同じ内容で返した（前の要求 24792・24793・24893・24892・25155・25218 の応答と図ごとに比べた）。照合の後の作り直し（24823・25138・25188・25221）でも、
一部の図は同じ内容のまま返り、全部の書き直しにはなっていない。

違反が直りにくくなったかは確かめられなかった。作り直しの理由になった検査そのものの不備は IK-1472 で扱う。
