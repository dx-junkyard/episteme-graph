---
id: IK-1311
title: "知識の空間で論文に立つと、上の段の点が画面の外へ出て、手法と攻略の型の大半が束 1 つに隠れた"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "論文を中心に、近い分野・攻略の型・手法へ図でたどる"
  layers: [frontend_admin_ui, graph_review]
classification:
  axes:
    processing: [logic]
    structure: [aggregation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: high
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 視点の高さを「中心と部品の段の真ん中」に固定していたため、中心が最も下の段（論文）のとき、最も上の段（分野）が
    画面の上へ出た。同じ段の点を 1 本の列で順に並べる角度の決め方も、同じ段の点を狭い弧に固めて名前を重ねた。
    構造軸 aggregation — 論文から見た「現れる部品」を関係 1 つのまとまりにしていたため、攻略の型・手法・理論が同じ枠を分け合い、
    1 つ先に出るのは数個で、残りは束 1 つに入った。入口（分野・手法へたどる）が図から読めなかった。接続・統制の軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "見本と少数の偽のデータで決めた配置とまとめ方の規則は、実物の偏り（中心が端の段に在る・1 つの関係に大半が入る）で崩れる"
pattern: last-mile-missing
discovery:
  perspective: [reproduction, data_inspection]
  note: "実 DB から検証用の論文の 1 つ先を読み出して数え（分野 5・現れる部品 22 が 1 つのまとまり）、開発スタックの画面写真で上の段の見切れを見た。"
resolution:
  perspective: [representation_change, single_point_fix]
  note: >-
    サーバは、論文から見た「現れる部品」を種類ごとのまとまり（攻略の型・手法・式の形・そのほか）に分けて返す。
    画面は、視点の高さを中心と 1 つ先の上下の範囲の真ん中に合わせ、範囲が広いときは引いて収め、角度は段ごとに一周へ均等に割る。
  principles: []
  landed_in:
    - "backend/core/knowledge_space/schema.py"
    - "backend/core/knowledge_space/builder.py"
    - "frontend/public/js/knowledge-space.js"
  verification:
    methods: [docker_e2e]
    unverified:
      - "読める論文が 1 本だけのアカウントで確かめた。手法や分野に立ったときに論文が十数本並ぶ配置は、実機の画面では見ていない"
      - "名前の重なりは減ったが、まだ残る（束の名前と隣の点の名前が重なる箇所がある）"
related: []
view_of: []
history: []
---

## 課題

グラフレビューから知識の空間を開くと、論文が画面の下、部品が上に並ぶが、分野の点の一部が画面の上へ切れた。
1 つ先に出ている点は数個で、手法と攻略の型のほとんどは「（ほか）」の束 1 つの中に在った。

## 発見の観点

実物のデータを数え、実機の画面写真を見た。

## 解決の観点

まとめ方はサーバで種類ごとに分け、配置は画面で上下の範囲に合わせる。

## 一般化

図の配置とまとめ方の規則は、中心が各段（最も下・最も上・中）に在る場合と、1 つの関係に大半が入る場合を、実物のデータで
1 回ずつ開いて確かめる。
