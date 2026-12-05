---
id: IK-1188
title: "出典カードの台帳の一行を読んだあとの問いで、その一行が学習チャットの画面文脈（kind verification）に届かず、AI が学生の貼った文だけから「実行者は不明」と答える"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/assistant_screen_adapter_design.md"
  - "docs/admin_operations/doubt.md#learner-view"
feature_context:
  realizing: "学生が出典カードの検証の記録の一行を読んで AI に意味を尋ね、AI がその一行の範囲で答える"
  layers: [rag_chat, doubt_d, frontend_learning_ui]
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
    接続軸 information — 出典カード（app.js annotateOneSourceCardLedger）は台帳の一行を描くが、画面文脈（getScreenContext）は
    出典カードの対象を申告せず、サーバの _learning_screen_sources は選択した要素（selection.kind=element の claim / component）の
    台帳だけを引いていた（要素が無ければ verification の材料を作らずに返る）。画面に出ている一行が AI の材料に渡る段が無かった。
    処理軸は none（各段は単体で正しい）、構造軸は none（参照を運ぶ visible_entities も台帳の投影の正本もあった）、統制軸は none。
generalization:
  level: repo_pattern
  general_form: "画面に出している事実が、利用者が明示に選んだものでないという理由で、同じ画面の AI の材料に渡らない"
pattern: available-but-unwired
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0018（修正前・2026-11-07・710a597f・campaign c-sandbox-p01-ledger-reading）の runs 20261107T011902Z-67149 /
    20261107T012020Z-67324 / 20261107T012220Z-67637 の手 9 で、AI が 3 回とも「ご提示の記述から分かるのは」「誰が実行したかは、
    提示された記録には明記されていません」と、学生の問いに貼られた文だけを根拠に答えた（evidence_lines_fact の「研究室の外の実行」も
    使わなかった）。コードで _learning_screen_sources の「if not element: return sources」と app.js の getScreenContext を読み、
    出典カードを読んだだけでは selection が kind=topic のままであることを確かめた（data_inspection）。
resolution:
  perspective: [carry_through, guardrail_fix]
  note: >-
    app.js は出典カードに記録のある一行（recorded: true — 追補、history 参照）を描いた主張・式の参照（種別・ID だけ・上限 3）を visible_entities の先頭に
    where: "source_card_ledger" で載せる（回答ごとに入れ替え）。サーバは選択した要素の台帳が無いときだけ、その参照を grounding の
    論文の中で doubt.learner_recorded_ledger_line_in_documents（コース教材 ∩ 対象の論文のゲートと同じ考え方・主張は UUID・式は
    selection.document_id の中）から引き、resolve_verification が対象ごとに 1 文（事実の一行 + 根拠の線の一行）を
    MAX_LEARNING_VERIFICATION_FACTS 件まで渡す（_safe）。記帳の無い行は渡さない。uxsim の learning_screen_context も出典タブを
    読んだ直後の問いで同じ参照を送る。静的テスト（app.js の語・参照だけ・exists のみ）・resolver・route・論文ゲートのテストで固定。
  landed_in:
    - "frontend/public/js/app.js"
    - "backend/api/routes/learning.py"
    - "backend/api/routes/doubt.py"
    - "backend/core/assistant_context/resolvers/learning.py"
    - "backend/tests/test_ik1188_source_card_ledger_screen_context.py"
    - "uxsim/tests/test_e0018_student_scenario.py"
    - "uxsim/runner/actions_exec.py"
    - "uxsim/runner/doubt_exec.py"
  verification:
    methods: [guardrail]
    unverified:
      - "再ビルドした砂場の実画面での往復（chat_context ログで kind verification の事実が載ること）"
      - "AI が受け取った一行の範囲（配線なしの実行・記載値との比較・人の判断）を越えて語らないか（E-0018 の修正後の計測）"
related: [IK-1187, IK-1184, IK-1147]
view_of: []
history:
  - date: '2026-11-07'
    field: resolution
    from: 画面へ渡す対象を exists（台帳の行がある）で選ぶ
    to: 学習者向けの台帳の投影の recorded（検証状態が unknown / untested 以外・スコープあり・根拠の線ありのどれか）で選ぶ
    reason: >-
      欠陥。E-0018 修正後の run 20261107T014029Z-70232 / 20261107T014218Z-70496 で、状態 unknown・スコープ 0 の台帳行を持つ
      先の出典カードの主張（14795f4c / 954b9489 / 50d0ff1e）が上限 3 を埋め、記録のある 9c458bf5 の一行が画面文脈に入らず、
      代わりに「まだありません」の 3 文が渡っていた（ハーネスの参照を live 砂場で再現して確認）。応答に recorded を足し、app.js・
      ハーネス・サーバ（learner_recorded_ledger_line_in_documents と resolve_verification）の 3 か所で recorded の真の行だけを扱う。
      あわせて chat_context_screen ログ（kind ごとの件数・has_ledger）を足し、届いたかをログで確かめられるようにした。
---

## 課題

症状: 出典カードの「検証の記録」の一行を読んで AI に尋ねると、AI はその一行を受け取らず、学生が貼った文だけから答える。

原因: 画面文脈が出典カードの対象を申告せず、サーバは選択した要素の台帳しか引かなかった（basis）。

## 発見の観点

E-0018 の学生ペルソナの手 9 の答えを再現し（reproduction）、画面文脈の組み立てとサーバの材料の経路を読んだ（data_inspection）。

## 解決の観点

画面に描いた一行の対象を参照だけで運び、文はサーバの台帳の投影から引いた（carry_through）。参照だけであること・記帳のある行だけで
あること・論文のゲートをテストで固定した（guardrail_fix）。

## 一般化

画面に出した事実と AI の材料の経路が別々に組まれている面全般。確かめ方: 画面の一行をそのまま問いに引用せずに「これはどういう意味」と
尋ね、AI がその一行を知っているかを見る。
