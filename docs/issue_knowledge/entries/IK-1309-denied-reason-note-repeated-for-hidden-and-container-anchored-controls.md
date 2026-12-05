---
id: IK-1309
title: "押せない操作の理由の 1 行が、隠れた操作の分まで並び、区画に付いたアンカーの中の操作は無効にならなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/researcher_role_design.md"
feature_context:
  realizing: "権能が無くて押せない操作を、消さずに無効にして理由を添える"
  layers: [frontend_admin_ui, auth_visibility]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [target]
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
    処理軸 logic — 理由の 1 行を、見えているかを確かめずに操作 1 つごとに足していた（分野の地図では隠れたボタン 3 つ分の同じ文が並んだ）。
    接続軸 target — 無効にする対象を「アンカーを持つ操作要素」だけと決めていたが、実際のアンカーは区画（操作を包む要素）や
    見出しに付いているものがあり、中の「確定」「見送り」「追加」は対象から外れた。構造・統制の軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "画面の目印を手がかりに一括で規則を当てるとき、目印が付いている単位（操作・区画・見出し）がそろっていないと、当たらない要素と余計に当たる要素が出る"
pattern: last-mile-missing
discovery:
  perspective: [reproduction]
  note: "検証用の研究者アカウントで管理画面を実際に開き、スクリーンショットで分野の地図とナレッジライブラリを見た。単体のテストは応答の表（どのアンカーが押せないか）しか見ていなかった。"
resolution:
  perspective: [single_point_fix]
  note: >-
    出し分けのモジュール 1 か所で、アンカーが区画なら中の操作をまとめて無効にし、理由は見えている並びに 1 回だけ添える。
    自分のアンカーを持たない操作は data-cap-anchor で「どのアンカーの規則に従うか」を示す。
  principles: []
  landed_in:
    - "frontend/public/js/admin-capabilities.js"
    - "frontend/public/js/admin.js"
    - "backend/core/ui_capabilities.py"
  verification:
    methods: [docker_e2e]
    unverified:
      - "押せない操作として宣言した約 50 のうち、画面で実際に無効になるのを見たのは教材管理・ナレッジライブラリ・分野の地図の初期表示に出るものだけ（詳細の画面・図解のモーダル・深く検討の中は開いていない）"
      - "宣言していない操作（別名の見送り・関係の判断など）は、押すとサーバの 403 の文が出るだけで、事前には無効にならない"
related: []
view_of: []
history: []
---

## 課題

研究者の画面で、教員だけができる操作を無効にして理由を添える仕組みを入れたところ、分野の地図の上部に同じ文
「この操作は教員のアカウントで行います。」が 3 つ並び、ナレッジライブラリの候補の「確定」「見送り」は押せるままだった。

## 発見の観点

実機の画面を歩いて見た。

## 解決の観点

出し分けの 1 か所で、区画のアンカーと見えていない操作を扱う。

## 一般化

画面の目印を手がかりに規則を一括で当てる仕組みは、目印の付き方（操作そのもの・区画・見出し）を実物で数えてから作り、
作った後は応答の表ではなく実機の画面で確かめる。
