---
id: IK-1184
title: "学習者向けの台帳 API は evidence_lines_fact（根拠の線の一行・外部検証の文）を返すが、学習画面の出典カード（app.js）は fact_line しか描かず、学習チャットの画面文脈（resolve_verification）にも入らないため、記帳した外部検証が学生に見えない"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/knowledge_transfer_design.md"
  - "docs/features/assistant_screen_adapter_design.md §11.3"
  - "docs/admin_operations/doubt.md#learner-view"
feature_context:
  realizing: "教員が研究室の外で確かめた結果を主張の台帳に外部検証として記帳し、論文を読む学生がそれを出典カードと AI チューターで知る"
  layers: [doubt_d, frontend_learning_ui, screen_adapter_sa]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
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
    接続軸 information — 学習者向けの台帳の投影（routes/doubt.py::learner_ledger_line）は P4-5 で evidence_lines_fact
    （「根拠の線が記録されています（種類: …）。」+ 外部検証の線ごとの「研究室の外の実行による確認があります（道具: 条件 → 結果）。」）
    を返すが、消費側の二つ — 出典カード・部品のポップアップ（app.js fetchLearnerLedgerFactLine は fact_line・scopes・target_note
    だけを読む）と学習チャットの画面文脈（core/assistant_context/resolvers/learning.py resolve_verification は fact_line・
    support_fact_line・覆る条件だけを渡す）— はどちらもこのキーを読んでいなかった。さらに test_knowledge_transfer_ui_static の
    KT7 ガードレールが app.js に "evidence_lines" の文字列があることを禁じており、事実文 1 行（_fact）まで描けない形で固定していた。
    確定: 両ファイルのコード読み（IK-1177 の解決中・2026-11-07）。
generalization:
  level: repo_pattern
  general_form: "利用者向けの投影は情報を返すが、その利用者の画面・AI の材料のどちらもそのキーを読まず、記録した側は届いたと思っている"
pattern: available-but-unwired
discovery:
  perspective: [data_inspection, adversarial_review]
  note: >-
    sim-sandbox E-0013（2026-11-07・te-03・episteme-graph 720e2786）と E-0016（episteme-graph 4e29d407・runs
    20261106T231116Z-54522 / 20261106T231322Z-54719）では、外部検証の線を記帳した主張 9c458bf5 の学習者向け台帳 API の応答に
    evidence_lines_fact が外部検証の文として入っていることを API では確かめていたが、学生の画面（出典カード）での表示は確かめて
    いなかった。IK-1177 の解決で Copilot の KB に「学生にどう見えるか」を書くために消費側のコードを読み、出典カードも学習
    チャットの画面文脈もこのキーを読まないことが分かった。
resolution:
  perspective: [carry_through, guardrail_fix]
  note: >-
    出典カード・部品のポップアップで、fact_line の行の次に evidence_lines_fact の行を描く（キーが無ければ描かない。サーバの
    投影の文を textContent で描くだけで、画面側で件数・ID・数値を足さない — KT7）。出典カードは対象ごとの文なので、事実の一行の
    まとまりの下に「主張 … — 根拠の線の一行」の形で並べる。学習チャットの resolve_verification に evidence_lines_fact を
    fact_line の次の事実文として足す（上限 MAX_LEARNING_VERIFICATION_FACTS・文字数 MAX_TEXT_CHARS・内部 ID / 生 TeX の遮断は
    既存の _safe）。KT7 ガードレールは「生の evidence_lines を学習画面に持ち込まない」に絞り（evidence_lines_fact だけを許す）、
    IK-1177 で書いた KB・マニュアル・Copilot の一行の「学習画面には描かれていません」を「出典カードで事実の一行の次の行に出る」に
    直した（KB の文とコードを結ぶテストも向きを変えた）。
  landed_in:
    - "6dc8eeb6"
    - "frontend/public/js/app.js"
    - "backend/core/assistant_context/resolvers/learning.py"
    - "backend/api/routes/admin_assistant.py"
    - "docs/admin_operations/doubt.md#learner-view"
    - "docs/manual/teacher/18-admin-doubt-atlas.md#learner-view"
    - "backend/tests/test_ik1184_learner_evidence_line.py"
    - "backend/tests/test_knowledge_transfer_ui_static.py"
    - "backend/tests/test_admin_assistant_cross_layer.py"
  verification:
    methods: [guardrail]
    unverified:
      - "再ビルドした砂場で、外部検証を記帳した主張（9c458bf5）の出典カードに根拠の線の一行が出ること（JS は構文検査と静的テストだけ）"
      - "学生の AI チューターがその文を材料に答えること（学生ペルソナの再演）"
      - "出典カードの行数の上限（事実の一行のまとまり 3 つ）と根拠の線の行を合わせたときの見た目"
related: [IK-1177, IK-1164]
view_of: []
history: []
---

## 課題

症状: 教員が主張の台帳に外部検証を記帳しても、学生の出典カードにも学生の AI チューターの材料にも、その文が出ない。

原因: 学習者向けの台帳の投影は evidence_lines_fact を返すが、消費する画面と画面文脈の解決器がどちらもそのキーを読まず、
KT7 のガードレールが学習画面に evidence_lines の文字列を書くことを禁じていた（basis）。

## 発見の観点

API の応答は確かめていたが画面は確かめていなかったことに、IK-1177 で KB の文を書くため消費側のコードを読んで気づいた
（data_inspection）。「学生にどの言葉で見えるか」を教員が問うた答えを、画面の実装と突き合わせた（adversarial_review）。

## 解決の観点

投影の文を消費側の二つへ運んだ（carry_through）。静的テストで描画の順と resolver の扱いを固定し、KT7 ガードレールは生の
配列だけを禁じる形に絞った（guardrail_fix）。

## 一般化

利用者向けの投影にキーを足すとき、消費側（画面・AI の材料）を同じ変更で直さないと、記録した側だけが届いたと思う。確かめ方:
投影の各キーについて、利用者の画面と AI の材料のどちらかがそれを読んでいるかを grep で見る。
