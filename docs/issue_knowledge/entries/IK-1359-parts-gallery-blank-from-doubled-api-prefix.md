---
id: IK-1359
title: "「部品の一覧」が /api/api/… を要求し、返る HTML を空の目録として飲み込み、実機で空白のまま出荷された"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "絵の部品の目録をサーバから読み、一覧の画面に並べる"
  layers: [frontend_admin_ui]
classification:
  axes:
    processing: [resource]
    structure: [none]
    connection: [contract]
    governance: [completion]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 contract — 呼び出し側の取得関数は接頭辞 /api を前に付ける約束なのに、画面のモジュールは接頭辞付きのパスを定数に置いて渡していた。
    処理軸 resource — 応答が JSON として読めないときに空の目録へ置き換え、失敗を握りつぶした。統制軸 completion — 読み込みの失敗が成功と
    区別されず、一覧が空であることが「部品が無い」と同じ見え方になり、完了の判定に使えなかった。構造軸は見たが要素なし。
generalization:
  level: general
  general_form: "取得先の取り違えで別の種類の応答が返り、読めない応答を空の結果として扱うため、失敗が空の画面として見える"
pattern: failure-reported-as-success
discovery:
  perspective: [boundary_walk]
  note: >-
    開発スタックの管理画面を、目録の取得先を書き換えない状態で開き直し、目録の要求が二重の接頭辞で HTML を受け取っていることを見た。
resolution:
  perspective: [explicit_contract, single_point_fix]
  note: >-
    パスから接頭辞を外し、応答が JSON でない・目録の形でないときは事実文を出すようにした。定数に置いた接頭辞付きのパスを取得関数に渡す形を
    全 JS で検出する検査を足した。
  landed_in:
    - "frontend/public/js/admin-plates-gallery.js"
    - "backend/tests/test_admin_api_fetch_path_guardrails.py"
    - "backend/tests/test_plates_gallery_ui_static.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "サーバが落ちている・権限が無いときの事実文の実機での表示"
related: [IK-1270, IK-1356]
view_of: [IK-1360]
history: []
---

## 課題

図解の画面の「部品の一覧」が、2026-11-20 の実装から実機では空白だった。`admin-plates-gallery.js` が `apiFetch` に
`/api/admin/visual-plates/catalog` を渡し、`apiFetch` が `/api` を前に付けるため `/api/api/...` を要求していた。返る SPA の HTML を
JSON として読めないと `{}` に置き換えて空の目録として描き、失敗の表示も出なかった。

## 発見の観点

応答を差し替えない開発スタックでの画面の通し（手法のカードの設計書 §24.7）。

## 解決の観点

取得関数の約束どおりのパスに直し、失敗を空として扱わない。検査の穴（定数経由の形）を塞いだ。比較画面の同じ二重の接頭辞（IK-1270）の
ときに足した検査は、文字列を直接渡す形と `var path` の形しか見ていなかった。

## 一般化

frontmatter の general_form のとおり。読めない応答は空の結果ではなく失敗として出す。
