---
id: IK-1451
title: "arXiv から取り込んだ論文の利用条件（ライセンス）をどこにも持っておらず、論文由来の文を外へ出してよいかを判断する材料がシステムに無かった"
status: resolved
recorded_at: 2026-12-13
resolved_at: 2026-12-13
sources:
  - "docs/features/paper_license_design.md"
feature_context:
  realizing: "取り込んだ論文ごとに、元の利用条件が論文と一緒に残り、束の持ち出しや fixture の同梱の前に確かめられる"
  layers: [paper_discovery, url_material_fetch, export_bundle, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [none]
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
    構造軸 representation — 論文の行には出所の URL しか無く、利用条件を置く列も語彙も無かった。取得に使っていた arXiv の
    検索 API はライセンスを返さないので、既存の写しにも入っていなかった。処理の誤りでも配線の漏れでもなく、表す場所が無かった。
generalization:
  level: repo_pattern
  general_form: "外から取り込んだ物に付いている条件（利用条件・出所の制約）を表す場所が無く、取り込んだ後の扱いを決める時点でその条件を参照できない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "周回記録とテスト用 fixture を公開してよいかを調べたとき、論文由来の文が入っているのに、元の論文のライセンスをシステムのどこからも引けなかった。"
resolution:
  perspective: [carry_through]
  note: >-
    documents に license_url / license_checked_at / license_arxiv_id（migration 113）。取得の解決器が本体の取得に成功したあと
    arXiv の OAI-PMH に 1 回問い合わせ、3 つの取り込み口が同じ引数で受理関数へ渡す。保存は URL だけで、種別・表示名・再配布の
    段は読み時に導く。教材行と束の来歴の 2 つの読み手に配線。既存分は後付けの API（上限つき・既知は写す・429 で止める）。
  landed_in:
    - "backend/db/113_document_license.sql"
    - "backend/core/paper_discovery/license.py"
    - "backend/core/paper_discovery/license_client.py"
    - "backend/core/paper_discovery/license_store.py"
    - "backend/api/source_resolution.py"
    - "backend/api/routes/paper_discovery.py"
    - "backend/tests/test_paper_license.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "取得時の確認の実機の通し（実機で通したのは後付けの API と教材一覧の応答。取得の合流は単体テストだけ）"
      - "教材行の表示の実画面"
      - "束の来歴の source_licenses の実応答"
      - "ほかの持ち主の論文の後付け（管理者での実行）"
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "取り込み口が 3 つあるので、確認は解決器の 1 箇所に置き、3 口が同じ引数で渡すことをテストで固定した。"
related: []
view_of: []
history: []
---

## 課題

arXiv から取り込んだ論文の利用条件をどこにも持っていなかった。論文由来の文（主張・式・引用・要旨）を外へ出してよいかを、
システムの中の情報からは判断できなかった。

## 発見の観点

周回記録とテスト用 fixture の公開可否の調査（データの点検）。

## 解決の観点

利用条件を論文の行に持たせ、取得のたびに arXiv に確かめる。開発スタックの既存の論文に後付けを実行し、arXiv が返した値が
教材一覧の応答に載ることを確かめた。結果は CC BY 系・arXiv 非独占配布ライセンス・記載なし（古い投稿）に分かれた。

fixture に使っている論文は、1 本が CC BY 4.0（出典の表示を fixture のフォルダに足した）、もう 1 本が arXiv 非独占配布ライセンス
（再配布は許されていない）だった。後者の fixture の扱いはオーナーの判断待ち。

## 一般化

外から取り込んだ物の条件を表す場所が無いと、後で扱いを決める時点で参照できない。取り込みと同じ記帳に載せ、未確認も事実として出す。
