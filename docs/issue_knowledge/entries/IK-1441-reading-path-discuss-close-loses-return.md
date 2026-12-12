---
id: IK-1441
title: "「紹介された読む順」から開いた議論を閉じると、後ろの無関係なコースの画面に出て読む順へ戻れなかった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/reading_path_design.md"
feature_context:
  realizing: "若手が紹介された読む順から論文との議論へ進み、閉じたら同じ読む順へ戻って次の 1 本へ進む"
  layers: [corpus_roaming, discuss, frontend_learning_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [target]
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
    接続軸 target — CorpusSea.openDocument は開いた元を受け取らず、閉じると開く前の学習画面（無関係なコース）に戻った。
    読む順の枠 → 議論 → 閉じる、の段で「どこへ戻るか」の対象が落ちた。読む順・議論の各面は単体では仕様どおり。
generalization:
  level: repo_pattern
  general_form: "別の面から開いた画面を閉じるとき、開いた元の文脈が渡されておらず、無関係な既定の画面へ戻る"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [symptom_report]
  note: "LQG 周回（FINDINGS D1）: 若手が読む順の題から議論を開き、閉じた後に読む順へ戻れなかった。"
resolution:
  perspective: [carry_through]
  note: >-
    CorpusSea.openDocument(documentId, title, prefill, {onClose}) で閉じたときの戻り先を受け、一度だけ呼ぶ。reading-path-view.js は
    題・問いから開くときに同じ枠を開き直す onClose を渡す。index.html の ?v= を上げた。
  landed_in:
    - "frontend/public/js/corpus-sea.js"
    - "frontend/public/js/reading-path-view.js"
    - "frontend/public/index.html"
    - "backend/tests/test_reading_paths_ui_static.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の画面（議論を閉じて同じ読む順の枠に戻る）は開いていない"
      - "論文の海など他の入口から openDocument を呼んだときの閉じ方が変わっていないこと（静的検査だけ）"
related: [IK-1430]
view_of: []
history: []
---

## 課題

「紹介された読む順」から開いた議論を閉じると、後ろの無関係なコースの画面に出て読む順へ戻れなかった。

## 発見の観点

LQG 周回の若手の通し（FINDINGS D1）の症状報告。

## 解決の観点

議論を開く呼び出しに閉じたときの戻り先（onClose）を運び、読む順の同じ枠へ戻す。

## 一般化

別の面から開いた画面を閉じるとき、開いた元の文脈が渡されておらず、無関係な既定の画面へ戻る。
