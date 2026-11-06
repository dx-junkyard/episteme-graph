---
id: IK-1163
title: "前提知識の確認（LEARNING_ADVICE の前提ゲート）が、直後の本題の質問（…論文のどこにありますか）を説明要求と読み、RAG 無し・出典 0 で答えるため、学習者の質問が飲み込まれ、引用の連鎖も切れる"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/backend/rag-chat.md"
feature_context:
  realizing: "学生が学習チャットで論文の数値・式の所在を尋ね続け、前の回答の出典を手がかりに本文を確かめる"
  layers: [rag_chat]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
    governance: [ordering]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 処理軸 logic — 回答の末尾に前提の逆質問（「問題設定：中性子星EOSの逆問題 を理解していますか？」）が付いた次の往復で、
    _prerequisite_followup が「…論文のどこにありますか？…教えてください」を、教えて系の語（_PREREQ_TEACH_MARKERS）か前提名との
    内容語の重なり（_prerequisite_content_overlap）で explain と分類し、前提の説明（LEARNING_ADVICE）の経路に回す。この経路は
    RAG の組み立てを通らない早期 return なので（chat_context の行が無い）、所在の問いに答えず出典 0 件になる。接続軸 information —
    出典 0 件の手を挟むと、次の往復の前回引用の持ち越し（IK-0475）が空になり根拠が途切れた（IK-1160 の (c)。IK-1160 の修正で
    3 手まで遡るようにしたので、この経路の影響は持ち越しについては緩和済み）。統制軸 ordering — 逆質問への返事かどうかの判定が、
    本題の問いの判定より先に立つ順序の問題とも読める。確定に要る確認: 新規 1・2 の手 8 の発話を _prerequisite_followup に通して
    kind と、explain に至った条件（teach / mentioned / overlap / _names_other_subject）を特定する。
generalization:
  level: repo_pattern
  general_form: "確認の問いを返した直後の発話を、その確認への返事として優先的に読む分類が、語の重なりだけで本題の新しい問いまで返事とみなし、問いを別の応答型に吸い込む"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0008（campaign c-sandbox-p01-eos・st-11-m1-neutron-first-sim・対象版 b1563f2a）の新規 1
    （run 20261106T124759Z-49100）と新規 2（20261106T125132Z-49840）の手 8。どちらも手 7 の回答末尾が前提の逆質問で、手 8 の問い
    （新規 1「εの範囲の数値と、Pを出す式は論文のどこにありますか？本文、図、表のどれですか？…」、新規 2「Figure 2(a)の曲線は、
    論文のどこで確認できますか？…出典も教えてください。」）に対し、新規 1 は【ひとことで】【しくみ】の前提の説明、新規 2 は
    「抜粋に Figure 2(a) が含まれていない」と答え、どちらも出典 0 件・chat_context 行なし。新規 2 は手 9 で「不正確でした」と訂正した。
    逆質問は新規・replay A の 8 本すべてで手 7 前後に出た。根拠: sim-sandbox docs/02-experiments/E-0008-episteme-chat-reproducibility.md と
    E-0008-data/（chat_history-<run_id>.json・chat_context.log）。
resolution:
  perspective: [pending]
  note: >-
    未解決（原因は仮説）。候補: ①逆質問の直後でも、所在・数値・出典を尋ねる問い（どこ・出典・図・表・数値）は前提の説明に回さず、
    通常の RAG で答える（IK-1004 の _names_other_subject と同じ側に寄せる）。②前提の説明の経路でも、前の回答の引用を履歴に残して
    次の往復の持ち越しを切らない。
  landed_in: []
related: [IK-1160, IK-0383, IK-0509, IK-0590, IK-1004]
view_of: []
history: []
---

## 課題

症状: 前提の逆質問の直後に学習者が本題の問い（数値・式・図の所在）を重ねると、前提そのものの説明か「抜粋に無い」という
出典 0 件の回答が返り、問いに答えない。次の往復で回答が前の否定を訂正する（新規 2）か、根拠の持ち越しが途切れて前の値を撤回する（IK-1160 (c)）。

原因（仮説）: 逆質問の直後の発話を `_prerequisite_followup` が前提の説明要求（explain）と分類し、RAG を通らない LEARNING_ADVICE の経路に
回している。分類の手がかりは教えて系の語と前提名との内容語の重なりで、所在を尋ねる本題の問いと前提の説明要求を分けていない。

## 発見の観点

同じ campaign の反復（E-0008）で、撤回の原因（IK-1160）を追う中で、chat_context 行が無く出典 0 件の手が 2 本の手 8 にあり、
どちらも直前の回答末尾が前提の逆質問だったことから見えた（reproduction）。保存済みの会話と文脈ログを突き合わせた（data_inspection）。

## 解決の観点

未解決。分類の条件の特定（手 8 の発話を分類関数に通す）が先。

## 一般化

確認の問いを返す対話全般で、直後の発話を確認への返事として優先的に読む分類は、本題の新しい問いを取りこぼしうる。確かめ方:
確認の問いの直後に、確認対象の語を含む別の観点の問い（所在・数値）を送り、確認の説明ではなく問いへの答えが返るかを見る。
