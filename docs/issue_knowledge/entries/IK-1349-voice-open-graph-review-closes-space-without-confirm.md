---
id: IK-1349
title: "知識の空間の声の操作「グラフレビューを開く」が、空間を閉じて会話を消すのに確かめなしで実行される設計になっていた"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/knowledge_space_voice_design.md §4"
feature_context:
  realizing: "研究者が声で AI と対話しながら、部品の間をたどって考えを進める"
  layers: [frontend_admin_ui, graph_review, tts_voice]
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
    処理: 操作の候補の組み立て・検証は設計どおりに動いていた。
    構造: 確かめが要るかどうかを表す欄（needs_confirm）は既にあった。
    接続 information: 「着いた先を開く」は、カードなら空間の上に出るだけだが、論文のグラフレビューなら
    既存の画面が空間を閉じる。この事実（開き方ごとに会話が残るか消えるか）が、操作の語彙を決める設計と
    サーバの候補の組み立てに渡っておらず、操作の種類だけで「すぐ実行」に分類していた。
    統制: 確かめの弁そのものは在り、検査の欠落ではない。
generalization:
  level: repo_pattern
  general_form: "操作を種類で「安全」と分類したが、同じ種類の中に、相手によって取り消せない結果になる経路が混ざっている"
pattern: destructive-action-without-confirmation
discovery:
  perspective: [trace_walk]
  note: >-
    開発スタックの実機で、声の 1 往復のあとに「グラフレビューを開く」を押すと、声の状態が
    「空間が閉じた」と同じ値になった。画面の openTarget を読み、論文のときは close() を先に呼ぶことを確かめた。
resolution:
  perspective: [explicit_contract, guardrail_fix]
  note: >-
    確かめが要るかを操作の種類だけでなく開き方でも決める（schema.OPEN_TARGET_CONFIRM_KINDS と
    確かめの文）。画面が案内の文を出すだけで開かない種類（ライブラリ・地図）は、操作の候補から外した。
    設計書の表と不変条項 KV3、マニュアル、指示書を合わせた。
  landed_in:
    - "backend/core/knowledge_space/schema.py"
    - "backend/core/knowledge_space/actions.py"
    - "backend/tests/test_knowledge_space_actions.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "実際のマイクで「はい」と言って確かめを通す経路（確かめは文字起こし済みの文を入れて行った）"
related: [IK-1310]
view_of: []
history: []
---

## 課題

設計書は、声や文で頼める操作のうち「着いた先を開く」を「すぐ実行（空間の上に出る）」に分類していた。
実際の画面では、手法と攻略の型のカードは空間の上に出るが、論文の「グラフレビューを開く」は空間を閉じてから
開く。空間を閉じると、通ってきた場所と会話は残らない。聞き違いや読み違いでこの操作が選ばれると、
壁打ちの中身が確かめなしで消える。

## 発見の観点

実機で操作列を 1 本歩き、声の状態の値が変わる所をコードまで辿った（`trace_walk`）。単体のテストは
設計の表のとおりに書かれていたので、緑のままだった。

## 解決の観点

確かめの要否を「操作の種類」ではなく「その操作で会話が消えるか」で決める契約にし（`explicit_contract`）、
開き方ごとの期待をテストで固定した（`guardrail_fix`）。

## 一般化

操作を種類で安全と分類しても、同じ種類の中に、相手によって取り消せない結果になる経路が混ざる。
既存の画面の振る舞いを語彙に写すときは、ボタンごとに「押したあと何が残るか」を実物で確かめる。
