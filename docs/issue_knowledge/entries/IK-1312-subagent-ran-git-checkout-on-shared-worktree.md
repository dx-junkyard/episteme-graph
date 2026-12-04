---
id: IK-1312
title: "並行して作業する担当の 1 つが、禁じていた git checkout を実行し、別の担当の未コミットの変更を消した（書き戻した）"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/architecture/improvement_cycle.md"
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "1 つの作業ツリーで、複数の担当が別々のファイルを同時に実装する"
  layers: [cycle_implementation]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [none]
    governance: [assignment]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 統制軸 assignment — 指示には「git checkout -- <他人の変更> をしない」と書いてあったが、担当は自分が触ったファイルを元に戻す
    つもりで実行し、そのファイルに別の担当の未コミットの追加（4 行）が入っていることを見ていなかった。同じファイルを 2 つの担当が
    触り得ること（検査の対象の一覧に各自が 1 行ずつ足す）を、割り当ての時点で分けていなかった。
    原因は担当の報告からの推定で、実行の記録を読んで確かめてはいない（hypothesis）。処理・構造・接続の軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "同じ作業ツリーで並行する担当に「他人の変更を戻すな」とだけ伝えても、どのファイルに他人の変更が入っているかを担当は知らないので、自分のファイルだと思って戻す"
pattern: scope-widened-silently
discovery:
  perspective: [symptom_report]
  note: "担当の最終報告に本人が書いた。指揮役は git diff で、書き戻された 4 行が元の追加と同じであることを確かめた。"
resolution:
  perspective: [single_point_fix]
  note: "書き戻された差分を確かめ、全テストを流した。次からは、複数の担当が触り得る共有のファイル（検査の対象の一覧・ルートの宣言の表）を指示に名指しし、「作業ツリーを戻す git の操作は、対象を問わず行わない」と書く。"
  principles: []
  landed_in:
    - "backend/tests/test_indicator_catalog_guardrails.py"
  verification:
    methods: [guardrail]
    unverified:
      - "ほかのファイルで同じことが起きていないかは、担当の報告と全テストの結果からの推定で、操作の記録を全部は読んでいない"
related: []
view_of: []
history: []
---

## 課題

知識の空間の実装を 3 つの担当に分けて同じ作業ツリーで進めたところ、対話の API の担当が、検査の対象の一覧のファイルに対して
`git checkout --` を実行し、先に終えていた別の担当の追加を消した。担当は気づいて同じ内容を書き戻し、報告に書いた。

## 発見の観点

担当の報告。なぜ実行したかは担当の説明からの仮説で、操作の記録を読んで確かめてはいない。

## 解決の観点

差分とテストで確かめ、指示の書き方を直す。

## 一般化

並行する担当への指示は、禁じる操作を「他人の変更に対して」と条件付きにせず、操作そのものを禁じる。
複数の担当が 1 行ずつ足すファイルは、指示に名指しする。
