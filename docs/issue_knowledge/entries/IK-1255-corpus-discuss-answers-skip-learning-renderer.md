---
id: IK-1255
title: "論文の海から開いた議論の応答・開幕の数式と強調が、学習チャットのレンダラを通らず生の LaTeX / Markdown のまま出る"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/corpus_roaming_design.md §15"
feature_context:
  realizing: "コースの外で論文 1 本と議論し、応答・開幕画面の数式を読める形で見せる"
  layers: [corpus_roaming, discuss, frontend_learning_ui]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 aggregation — 応答の描画（数式・強調・見出し）の正本が app.js の renderAiContent にあるのに、corpus-sea.js は自前の bodyHtml（esc と改行だけ）で応答を描き、discuss.js の開幕画面は esc で組んだ文字をそのまま入れていた。描画の規則が面ごとに書き写され、片方だけ生の LaTeX が残った。加えて開幕の中心となる式のラベルは opening.py が生の LaTeX を 80 字で切っていた（区切りが無く数式として描けない）。
generalization:
  level: general
  general_form: "共有すべき描画（数式・書式）の規則を面ごとに持ち、一部の面だけ素通しの描画が残る"
pattern: rule-enforced-per-surface
discovery:
  perspective: [symptom_report, trace_walk]
  note: >-
    学生ペルソナ S3（統計・機械学習の修士・宇宙論は初めて）が実物で論文の海とコース外の議論を使い込んだ所見（uxsim/runs/goal_loop/r1/S3.md・画面の写し）を、是正担当が開発 DB（読み取りのみ）と作業ツリーのコードで確かめた。
resolution:
  perspective: [canonical_source, guardrail_fix]
  note: >-
    app.js に描画の正本（preserveLatexBlocks / restoreLatexBlocks / renderInlineRich / typesetRichText）を切り出して window.LearnRender で公開し、corpus-sea.js の応答（履歴の復元を含む）は renderAiContent を surface=document で通す。discuss.js の開幕・着地は esc で組んだ HTML の文字ノードだけを同じ規則で描き直す（送信する問いの属性は不変）。中心となる式のラベルは論文層の正本 equation_display_label（$…$ で区切る）に。
  landed_in:
    - "frontend/public/js/app.js"
    - "frontend/public/js/corpus-sea.js"
    - "frontend/public/js/discuss.js"
    - "backend/core/discuss/opening.py"
    - "backend/tests/test_corpus_sea_render_and_map_ui_static.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "学習者自身の発話（ユーザーのバブル）は素通しのまま（入力した TeX は描かない）"
      - "KaTeX のフォントは描画用コンテナで取れず、字形は確認していない"
      - "開幕の式ラベルの変更は稼働中の API には未反映（再ビルド後に確認）"
related: []
view_of: []
history: []
---

## 課題

症状: 論文の海から開いた議論で、応答の `$\bm\Theta$` や `**…**`、開幕の中心となる式が生のまま出た。

原因: 応答の描画の正本（renderAiContent）を通らない面が残っていた。式のラベルは生の LaTeX を文字数で切っていた。

## 発見の観点

所見の画面の写しから、応答・開幕の描画経路を 1 本ずつたどった（symptom_report / trace_walk）。

## 解決の観点

描画の正本を 1 つにし、面はそれを呼ぶだけにした（canonical_source）。静的検査で書き写しを禁じた（guardrail_fix）。

## 一般化

数式や書式の描き方は 1 か所に置き、新しい会話面はそれを呼ぶ。
