# 読み手への指示 — 手法のカードに「使われる妨げ」と「手放すもの」の型を付ける

材料 cards.json には、理論物理・宇宙論の手法のカードが 93 枚入っています（`key`・`name`・`one_line`・`use_when` = 使う場面・
`loses` = 失われるもの・`breaks_when`）。各カードに次の 2 つの型を付けてください。カードの文だけから判断します。

- `concession_kind`（その手法が手放すもの）: `nothing`（等価な書き換え。何も手放さない）/ `detail`（高い次数・細かい尺度・点の間などの細部。誤差として残る）/
  `determination`（値を理論から決める権利。観測・当てはめ・周辺化に委ねる）/ `scope`（適用範囲。扱う範囲・場合を限る）/ `other`（note に具体的に）
- `obstacle_kind`（その手法が持ち出される理由 = 何が妨げているときに使うか）: `small_ratio`（1 より十分小さい比で量を並べられる）/
  `unknown_part`（理論から値を決められない部分・未知の係数がある）/ `coupled_degrees`（式が互いに結ばれ、そのままでは 1 つずつ解けない）/
  `observation_geometry`（観測者の位置・向き・測る範囲・測る座標が、理論の量と測る量をずらす）/ `too_costly`（式は書けるが計算が重すぎる）/
  `finite_data`（標本・実現が限られ、不確かさが要る）/ `general`（特定の妨げに結び付かない、どこでも使う道具）/ `other`（note に具体的に）

無理に当てはめないでください。合わなければ `other` か `general` が正しい答えです。

出力: 指定されたファイルに、次の形の JSON だけを Write で書く（json.loads で読めること・93 枚すべて）。

```json
{"reader": "…", "cards": [{"key": "…", "concession_kind": "…", "obstacle_kind": "…", "sure": true, "note": "迷った理由や other の中身（無ければ空）"}]}
```

禁止: git・docker の操作、外部 API や LLM の呼び出し、Web の検索、リポジトリのファイルの変更、ほかの読み手の出力（cards_out_*.json）を読むこと。
最後に、迷ったカードと、型の分け方について気づいたことを 3〜6 行で報告してください。
