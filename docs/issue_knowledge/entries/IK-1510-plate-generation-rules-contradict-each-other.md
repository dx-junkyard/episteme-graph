---
id: IK-1510
title: "論文の図解の生成の規則に、両方は守れない対があった"
status: resolved
recorded_at: 2026-12-26
resolved_at: 2026-12-26
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "生成の規則だけで、作り直しの要らない図解を作る"
  layers: [shared_infra]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [contract]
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
    構造軸 aggregation — 規則を評価の周ごとに足し、同じ事柄（限界の図の土台・問いの図の型・ラベルの言葉）を決める文が複数の規則に分かれた。接続軸 contract — 枚数の上限を数える検査と、写しを勧める規則が両立しなかった。
generalization:
  level: general
  general_form: "規則を後から足し続け、同じ事柄を決める文が分散して、片方を守ると片方に反する"
pattern: duplicate-canonical-sources
discovery:
  perspective: [inventory]
  note: "規則の定数を全部並べ、同じ区画・同じ型・同じ欄について言う文を突き合わせた。"
resolution:
  perspective: [canonical_source]
  note: >-
    矛盾する 8 対だけを直し、枚数の上限と検査の側を正として文に例外か優先順を書いた。規則の数は変えていない。
  landed_in:
    - "backend/core/visual_explainer/prompt.py"
    - "backend/tests/test_visual_explainer_picture_plates.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実際の作り直しの結果（AI の呼び出しをしていない）"
      - "直した文で図の出来が変わるか"
      - "控えの中で、分かれ道の図が上限を超えた例は無かった（規則の文だけから見つけた矛盾）"
related: [IK-1472]
view_of: []
history: []
---

## 課題

直した対（左が残した側）:

1. 分かれ道の図（question_fork）は写しも含めて上限まで ⇔ まとめは結果の図の写し。結果で再掲したときは、まとめは別の結果の図を写す（model_knobs も同じ）。
2. 限界の図の土台は新しく選ぶのが第一候補 ⇔ 舞台かしくみの図を写す。写すのは無いときだけ（作り直しの文も同じ）。
3. 問いの図は絵の型 ⇔ 問いには絵の型か chain。chain は、ほかで描けないときの最後の選択として文の箱の 1 枚に数える。
4. 結果で分かれ道を再掲してよい ⇔ 結果の型はことば・問いと変える。再掲を例外にした。
5. ラベルの固有の名前は消さない ⇔ 名詞は鍵の用語と易しい言葉だけ。ラベルの固有の名前を例外にした。
6. まとめと限界では絵の説明をしない ⇔ 部品を指しながら進め、全部の部品に触れる。この 2 枚を例外にした。
7. ラベルは空にできない欄がある（schema）⇔ 触れない部品のラベルは空にする。空にできなければ部品を置かない。
8. 2 文目までに「分かると何が決まるか」を言う ⇔ それを最後に言う語順。大きな問いの所で言うと書いた。

## 発見の観点

規則を区画・型・欄で並べ直して読み比べた（`inventory`）。

## 解決の観点

検査と上限を正本にし、文の側をそろえた（`canonical_source`）。

## 一般化

規則を 1 つ足すときは、同じ区画・型・欄について言う既存の文を探してから書く。

## 提案（していない）

規則は約 90 項あり、事柄ごとに分かれていない。区画（舞台・ことば・問い・結果・限界・まとめ）ごとに 1 項へまとめ、枚数の上限は表 1 つにすると、
同じ矛盾は起きにくい。出来が変わりうるので、受け手役の評価とセットで行う。直していない弱い食い違い: 数字は素材のまま言う ⇔ 重い単位は言い換える。
