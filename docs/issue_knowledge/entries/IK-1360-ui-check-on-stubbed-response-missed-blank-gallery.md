---
id: IK-1360
title: "画面の確認が応答を差し替えた環境だけで終わり、誤った文字列を固定する静的テストと定数を見ない検査が、空白の一覧を通した"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "管理画面の新しい画面を、出荷の前に画面の確認とテストで確かめる"
  layers: [cycle_verification, tests_guardrails]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [none]
    governance: [review]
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
    統制軸 review — 画面の確認は目録の応答を差し替えたハーネスでだけ行われ、実際の取得関数と取得先を通る確認が手順に無かった。
    静的テストは取得先の文字列が「この字面で 1 回現れる」ことを固定しており、誤った字面を正として守っていた。構造軸 aggregation —
    再発防止の検査が、同じ欠陥の表れ方（文字列の直接渡し・var path）を個別に並べて持ち、定数経由の形を覆っていなかった。
    比較画面の同型の課題のとき「差し替えた撮影では見えなかった」を教訓として残したが、手順にも検査にも入っていなかった。
    処理軸・接続軸は見たが要素なし（製品側の原因は別エントリ）。
generalization:
  level: general
  general_form: "確認が実際の呼び出し経路を通らない環境だけで行われ、既存の検査は欠陥の字面を正として固定していたため、同じ型の欠陥が出荷される"
pattern: guardrail-does-not-cover-new-path
discovery:
  perspective: [boundary_walk, inventory]
  note: >-
    応答を差し替えない画面の通しで欠陥が見え、そのあと同じ型の過去の課題と、検査・静的テストが何を固定していたかを並べた。
resolution:
  perspective: [explicit_contract, guardrail_fix]
  note: >-
    定数経由の接頭辞付きパスと、全 JS での直接渡しを検出する検査を足し、静的テストは「接頭辞付きの字面が無いこと」を固定するよう改めた。
    画面の確認は応答を差し替えた環境だけで終わらせず、実機の URL のままで 1 回開くことを指示書と設計書の手順に書いた。
  landed_in:
    - "backend/tests/test_admin_api_fetch_path_guardrails.py"
    - "backend/tests/test_plates_gallery_ui_static.py"
    - "AGENTS.md"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "取得関数に渡すパスを関数の戻り値や連結で組み立てる形（検査は定数と文字列の直接渡しだけを見る）"
      - "次の周回で実機の URL での確認が実際に行われるか（手順に書いただけ）"
related: [IK-1270, IK-1310]
view_of: [IK-1359]
history: []
---

## 課題

「部品の一覧」は実装時に画像の突き合わせとギャラリーの確認を経ていたが、どちらも目録の応答を差し替えたハーネスで行われ、
実際の `apiFetch` と取得先を通らなかった。静的テストは誤った取得先の字面を固定し、二重の接頭辞の検査は定数経由の形を見ていなかった。

## 発見の観点

応答を差し替えない画面の通しと、過去の同型課題・検査の対象の列挙。

## 解決の観点

検査の穴を塞ぎ、確認の手順に「実機の URL のまま 1 回開く」を足した（手法のカードの設計書 §24.4 の 4・§24.7）。

## 一般化

frontmatter の general_form のとおり。差し替えた応答での確認は描画の確認であって、取得の確認ではない。
