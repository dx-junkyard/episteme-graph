---
id: IK-1328
title: "知識の空間に検索欄が無く（マニュアルは在ると書いた）、論文に立っても来た元の論文と比べる出口が無かった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間に、名前で入る入口と、2 本の論文を並べる出口を置く"
  layers: [frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [none]
    governance: [completion]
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
    統制軸 completion — 検索 API（/search）は作られていたが、画面からは対話の縮退時にしか呼ばれず、マニュアルは「画面の検索」が在る前提で書かれていた。比較の画面（PaperCompare.open）も既に在ったが、空間からの出口として配線されていなかった。部品はそろっているのに入口と出口の配線を完了の範囲に入れていなかった。処理・構造・接続の軸は見たが要素なし。
generalization:
  level: general
  general_form: "API と行き先の画面がそろっていても、画面の入口・出口に配線するまでを完了の範囲に入れないと、利用者には在ることが分からない"
pattern: available-but-unwired
discovery:
  perspective: [doc_code_diff, symptom_report]
  note: "ペルソナが空間の中で名前を探そうとして検索欄が無いことに気づき、マニュアルの記述と突き合わせた。"
resolution:
  perspective: [single_point_fix]
  note: "上の帯に検索欄（既存の /search・結果は図の上の帯に「名前 ／ 種類」のボタン・0 件はサーバの fact）。論文に立ち、通ってきた場所に別の論文があれば「来た元の論文と並べて比べる」を出し、空間を閉じて PaperCompare.open を呼ぶ。出口は一覧の名前の直下に移した。3 点セット（マニュアル節・ADMIN_UI_ANCHORS・data-ui-anchor）を揃えた。"
  principles: []
  landed_in:
    - "frontend/public/js/knowledge-space.js"
    - "frontend/public/css/knowledge-space.css"
    - "docs/manual/teacher/30-admin-knowledge-space.md"
    - "backend/tests/test_knowledge_space_ui_static.py"
    - "backend/core/help_kb/admin_ui_anchors.py"
    - "backend/tests/test_admin_help_ui_anchors.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "画面は担当 B のハーネス（開発 DB から組んだ本物の DTO をそのまま流す）で確かめた。開発スタックの実機（稼働中の API に担当 A のバックエンドを載せた状態）では未確認"
      - "比較の画面はグラフレビューと同じ重なり（空間の下）なので、空間の上に重ねず閉じてから開く設計にした。比較から空間へ戻る経路は無い"
      - "作業台への出口は今回置いていない"
related: []
view_of: []
history: []
---

## 課題

空間に入る道はグラフレビューの論文 1 本からだけで、空間の中で名前を探せなかった。論文どうしを比べたくても出口が無かった。

## 発見の観点

マニュアルと画面を突き合わせた。

## 解決の観点

在る API と画面を、空間の入口と出口に配線する。

## 一般化

画面を足すときは、そこへ入る道と、そこから既存の画面へ出る道を、完了の範囲に入れて確かめる。
