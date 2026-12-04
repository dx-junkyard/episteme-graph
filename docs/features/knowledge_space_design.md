# 知識の空間（Knowledge Space — いま立っている部品の周りを、種類をまたいでたどる）

> **状態:** 実装済み（2026-12-04・v1。実装記録と、設計から変えた点・確かめていない範囲は §12）。オーナー判断 PG-O3 / PG-O4 は
> [画面の全体構成](screen_structure_design.md) §13.6 の推奨どおりで進める（裁定待ち）。
> 親: [画面の全体構成](screen_structure_design.md) §13（提案・改善した形・見本で確かめたこと）。
> 見本（見た目と動きの仕様）: [knowledge_space.html](samples/knowledge_space.html)
> 関連: [グラフ対話レビュー](graph_dialogue_review_design.md) / [手法のカード](method_cards_design.md) /
> [攻略の型のライブラリ](attack_pattern_library_design.md) / [知識ランドスケープ](knowledge_landscape_design.md) /
> [共通ライブラリの構想](shared_library_vision_design.md) / [研究者ロール](researcher_role_design.md) /
> [画面文脈アダプター](assistant_screen_adapter_design.md)

## 1. 何を作るか

グラフレビュー（論文を構成する部品のグラフ）から 1 操作で切り替えられる、**種類をまたぐ近傍の画面**。開いている論文に立ち、
その論文の 分野での位置・攻略の型・手法・式の形・共通部品の候補 を 1 つ先に見て、点を押してそこへ移り、別の論文・別の分野へ
たどる。右下の対話の窓に関心を書くと、近い部品へ移る。

- 見た目と動き（視点のある空間・上下の意味・濃さの段・点線と実線・派生を畳む・束ねて寄ると広がる・右下の対話の窓）は
  見本のとおり。見本は静的な 1 ファイルで、本実装はサーバの読み取りを描く。
- v1 は **読むだけ**（確定・保存・取り込みをしない）で、管理画面（研究の面を読める人）に置く。

## 2. 不変条項

| ID | 条項 |
|---|---|
| KS1 | **読み取り専用。** 本層は表・行・監査のどれにも書かない。確定や承認は、着いた先の既存の画面（グラフレビュー・カード・ライブラリ）で行う |
| KS2 | **視点起点。** API が返すのは「1 つの点と、その 1 つ先（と、2 つ先の少数の予告）」だけ。全体を返す API・全体を描く表示を作らない（横断設計原則 6） |
| KS3 | **論文の可視性は fail-closed。** 論文に触れる読み取りは `allowed_document_ids`（必須のキーワード引数・空集合は SQL 非発行）で SQL の内側に強制する。読めない論文は点にも、濃さの勘定にも入れない。読めない論文・存在しない点への要求は同じ 404 |
| KS4 | **数を出さない。** 濃さは 4 段の語彙、束は名前だけ。件数・confidence・weight・cosine を DTO と画面に出さない |
| KS5 | **語彙はサーバ。** 種類の名前・関係の名前・濃さの段の文・出所の文は DTO（`legend`）で返す。JS に日本語の表を持たない |
| KS6 | **出所を点と線に付ける。** 点 = 教員が凍結した地図 / 教員確認済み / AI の原案（未確認）/ 取り込み済みの論文。線 = 確定 / 候補・推定 / 定義による。例が無いことは「このコーパスの中では例がありません」とだけ言う（閉世界） |
| KS7 | **位置に意味を持たせるのは上下だけ。** 上下の段はサーバが種類から決めて返す。左右と奥行きは画面の都合で、意味が無いことを画面に書く（表示原則 ①′）。近さからの自動の束ね・配置をしない |
| KS8 | **AI は行き先を持ち手で選ぶだけ。** 対話の 1 往復 = LLM 1 コール。候補（検索の結果と、いまの近傍）はサーバが決定論で作り、AI は持ち手で選ぶ。候補に無い持ち手は捨てる。AI は点・線・名前を作らない。失敗は決定論の検索へ縮退して 200 |
| KS9 | **A層非改変・migration なし・新しい格納庫なし。** 既存の読み手（手法のカード・攻略の型・地図・ライブラリ）を呼び、同じ SQL を書き直さない |
| KS10 | **学習者には出さない（v1）。** ルートは研究の面を読む権能（`research.read`）。学習者向けは PG-O2 の後 |

## 3. 点と線

### 3.1 点の種類と参照

| 種類 `type` | 参照 `ref` | 中身 | 上下の段 `level` |
|---|---|---|---|
| `paper` | `paper:{document_id}` | 取り込み済みの論文（読めるものだけ） | 0（下） |
| `field` | `field:{domain_key}:{node_id}` | 凍結済みの分野の地図の 領域 / 概念（`sub` = `region` / `concept`） | 4（上） |
| `strategy` | `entry:{library_entry_id}` | 攻略の型（ライブラリの種別 `strategy`） | 3 |
| `method` | `entry:{library_entry_id}` | 手法のカード（`sub` = `family` / `kind` / `named`） | 2 |
| `equation` | `entry:{library_entry_id}` | 式の形（種別 `equation`） | 2 |
| `part` | `entry:{library_entry_id}` | そのほかのライブラリのエントリ（概念・理論・装置など。種類の名前は既存の種別の日本語名） | 2 |

- ライブラリのエントリは `status='active'` かつ `review_status <> 'dismissed'` のものだけ。
- 段は 0〜4 の整数で返す（画面はこれを高さに写す。同じ段の中の細かい上下 — 族 > 型 > 名前のある手法 — は `sub` から画面が決めてよい）。

### 3.2 線（関係）

| `rel` | 向き（a → b） | 出どころ | `sure`（実線） |
|---|---|---|---|
| `placed` | field → paper | `landscape_placements`（`confirmed` / `inferred`・現行の凍結版へ読み替えたノード） | `confirmed` のとき |
| `appears` | entry → paper | 同一性リンク（`candidate` / `confirmed`）・手法の型の読み取り（`candidate` / `confirmed`）・攻略の読み取り（`candidate` / `confirmed`） | 確定のとき |
| `serves` | strategy → method | 手法のカードの `serves`（解決は `core/attack_patterns/resolve.py`） | 常に点線（AI の原案） |
| `family` | 親 → 子 | 手法のカードの親（族 → 型 → 名前のある手法） | 常に実線（定義による） |
| `contains` | 領域 → 概念 | 凍結済みの地図 | 常に実線 |

関係の名前は向きごとに 2 つ持つ（例 `appears`: entry から見て「現れる論文」/ paper から見て「この論文に現れる部品」）。正本は
`core/knowledge_space/schema.py`。

### 3.3 濃さの段 `fill`

| 値 | エントリ（攻略・手法・式の形・そのほか） | 分野 |
|---|---|---|
| 0 | 見立てのみ（読める論文との結びつきが無い） | 位置づく論文が無い |
| 1 | 候補の結びつきがある（確定は無い） | 薄い |
| 2 | 論文 1 本に現れる（確定） | 中 |
| 3 | 別の論文 2 本以上に現れる（確定） | 厚い |

- 勘定は**その人が読める論文の中**で行う（KS3）。族・型は、下の型・名前のある手法の最も濃い段まで上げる。領域は下の概念の最も濃い段まで上げる。
- 分野の段の境目は `core/knowledge_space/schema.py` の定数（画面と DTO に出さない）。論文は常に 3。
- `solid`（縁が実線）= 教員が凍結した地図・論文・`review_status='confirmed'` のエントリ。それ以外は点線。

## 4. API（`/api/admin/knowledge-space/...`・読み取りだけ・`research.read`）

ルーターは `backend/api/routes/knowledge_space.py`（main.py 直接登録・`route_class=TeacherDisplayRoute`）。`core/route_capabilities.py` に
3 本とも `research.read` で宣言する。core は `backend/core/knowledge_space/`（FastAPI 非 import）。

### 4.1 `GET /api/admin/knowledge-space/neighborhood?node={ref}`

```json
{
  "center": {"ref": "paper:…", "type": "paper", "sub": "", "name": "…", "label": "…", "level": 0,
             "fill": 3, "solid": true, "provenance": "paper", "provenance_label": "取り込み済みの論文",
             "line": "", "extra": [], "facts": ["…"], "has_children": false,
             "open": {"kind": "graph_review", "document_id": "…", "title": "…"}},
  "groups": [
    {"key": "appears:in:method", "rel": "appears", "label": "この論文の手法", "truncated": false,
     "items": [{"node": { …同じ形（facts・open を除く）… }, "sure": true, "status_label": "確定",
                "note": "論文での現れ方の逐語（あれば）", "folded": false,
                "preview": [{"ref": "…", "type": "paper", "sub": "", "label": "…", "level": 0, "fill": 3, "solid": true}]}]}
  ],
  "legend": {"types": [{"type": "field", "label": "分野"}, …],
             "fills": ["見立てのみ", "候補の結びつきがある", "論文 1 本に現れる", "別の論文 2 本以上に現れる"],
             "lines": {"sure": "実線: 人が確かめた・定義による", "unsure": "点線: AI の原案・推定（未確認）", "stacked": "二重: 下にまとまりがある（寄ると出る）"},
             "axis": ["上: 分野・攻略の型（広い）", "中: 部品（手法・式の形）", "下: 論文（具体例）", "左右と奥行きに意味はありません"]}
}
```

- `name` = 名前そのまま（数式は `$…$`）。`label` = キャンバスに描ける平文（`core/theory_modules/schema.py` の `canvas_math` か同等の既存の関数。新しい変換を書かない）。
- `line` = 1 行の説明（手法 = `one_line`、攻略 = `move_line`、そのほか = `summary`）。`extra` = 追加の事実文（攻略の「手放すもの」など）。
- `facts` = 中心だけに付く事実文。結びつきの無いエントリには「このコーパスの中では例がありません。」、位置づく論文の無い分野には
  「このコーパスの中では、ここに位置づく論文がありません。」。
- `open` = 着いた先で開く既存の画面の宛先。`graph_review`（論文）/ `method_card`（`card_key`）/ `strategy_card`（`strategy_key`）/
  `library_entry`（`entry_id`）/ `atlas`（`domain_key`・`node_id`）。開けるものが無ければ null。
- **畳み**: 中心が親でないとき、名前のある手法との `appears` / `serves` は親の型の点として返す（`folded: true`・同じ親は 1 つにまとめ、`sure` は確定が 1 つでもあれば true）。
  中心が親の型・族のときは `family` のまとまりに子が出る。
- **まとまりの順と上限**: まとまりは `placed` → `appears` → `serves` → `family` → `contains` の順、中は 確定 → 濃い → 名前 の順。1 つのまとまりは 40 件まで
  （超えたら `truncated: true`。数は返さない）。`preview` は 1 つ先の点それぞれの「さらに先」の予告で 3 件まで（中心自身と、すでに 1 つ先に在る点は除く）。
- 束ねて寄ると広がる表示は画面の仕事（見本の規則: 1 つ先は全体で 12 個まで・まとまりごとに枠を割り、超えた分は束 1 つ）。
- 404: 参照の形が違う・点が無い・論文が読めない、はどれも同じ 404。

### 4.2 `GET /api/admin/knowledge-space/search?q={text}`

非LLM。名前・別名・1 行の説明に対する決定論の照合（正規化の完全一致 → 部分一致 → 2 文字の重なり）。論文の題も対象（読めるものだけ）。

```json
{"results": [{ …4.1 の node と同じ形（facts を除く）… }], "fact": "語の重なる部品が見つかりませんでした。"}
```

結果は 8 件まで。`q` が空・長すぎる（200 字超）は 422。`fact` は 0 件のときだけ。

### 4.3 `POST /api/admin/knowledge-space/talk`

```json
// 要求
{"node": "paper:…", "message": "分からない係数を消したい", "history": [{"role": "user", "content": "…"}, {"role": "assistant", "content": "…"}]}
// 応答
{"reply": "…", "stance_label": "AIの読み（未確認）", "destinations": [{ …node… , "reason": "…"}],
 "move_to": { …node… } , "degraded": false}
```

- 手順: 権能 → `node` の解決（404）→ 4.2 と同じ検索で候補を作る + いまの近傍の 1 つ先を候補に足す（合わせて 16 件まで・持ち手 `K1…`）→
  日次の上限の消費（**422 / 404 の検査の後**）→ LLM 1 コール（`core/llm_worker/chat_turn.structured_turn`）→ 持ち手の検証（候補に無いものは捨てる）。
- AI の出力: `reply`（3〜5 文・数式は `$…$`・数と内部 ID を書かない）/ `move_to`（持ち手 1 つか空）/ `destinations`（持ち手と 1 行の理由・4 件まで）。
  `move_to` は、利用者の文が行き先を尋ねているときだけ埋めさせる。画面は `move_to` があればそこへ移り、`destinations` を行き先の候補として出す。
- プロンプトの材料（候補の名前・説明・逐語）は untrusted 区画に入れ、`UNTRUSTED_SOURCE_NOTICE` を添える。履歴は `window_history`（8 往復・各 500 字）を通す。履歴は保存しない。
- 失敗・上限: LLM の失敗は `degraded: true` + 固定文 + 検索の上位を `destinations` に入れて 200。日次の上限超えは 429 + 数の無い事実文。
- 登録: scene `knowledge_space`・feature `admin:knowledge_space_talk`・env `KNOWLEDGE_SPACE_TALK_MAX_CALLS_PER_DAY`（既定 60）/
  `KNOWLEDGE_SPACE_LLM_MODEL`（空 = fast）。`KNOWN_FEATURES`・`llm_policy.scene_for_feature`・`_FEATURE_ENV_SETTINGS`・可視性 6 軸の AI 通過点を同時に足す。

## 5. core の構成

```
backend/core/knowledge_space/
  schema.py     語彙（種類・関係・濃さ・出所・凡例の文）・参照の組み立てと解析・定数
  sources.py    読み取り（SELECT だけ。論文に触れる関数は allowed_document_ids 必須）。既存の読み手を呼ぶ
  builder.py    純関数: 読み取った行 → neighborhood DTO（畳み・順・上限・濃さ・出所・事実文）
  search.py     決定論の検索（純関数 + sources の読み取り）
  talk.py       対話（候補の持ち手・プロンプト・検証・縮退）。LLM 関数は呼び出し側が注入する
```

- 表示名の日本語は `core/label_vocab.py`・`core/library/schema.py`・`core/method_cards/vocab.py`・`core/attack_patterns/vocab.py` の既存の表から引き、
  無いもの（関係の名前・濃さの段・凡例の文）だけを `schema.py` に置く。
- `DELETE` / `INSERT` / `UPDATE` を含まないことをガードレールで固定する。

## 6. 画面

- `frontend/public/js/knowledge-space.js`（ES5・`window.KnowledgeSpace`・`init({apiFetch, escHtml})` / `open({node, title})` / `close()`）と
  `frontend/public/css/knowledge-space.css`。管理画面の全画面のオーバーレイ（暗い空間）として開く。描画は見本のキャンバスの実装を移す
  （視点・上下の段・濃さ・点線・二重の縁・名前の重なりを避ける・束と「まとめた表示に戻る」・通ってきた場所・右の一覧・凡例は図の下）。
- **導線**: グラフレビューの上の帯に「知識の空間で見る」。押すと、いま開いている論文を中心に開く（グラフレビューは閉じない・空間を閉じると戻る）。
  空間の論文の点からは「グラフレビューを開く」で、その論文のグラフレビューへ移る。手法・攻略は既存のカード（`window.MethodCard.open`）、
  ライブラリのエントリと分野は、タブへ移る案内の文を出す（v1 は遷移を作らない）。
- **対話の窓**: 空間の右下の印（見本の星座の印）で開く。空間の中の専用の窓で、管理画面の AI アシスタントとは別（空間を開いている間、
  アシスタントのボタンは空間の下に隠れる）。送ると 4.3 を呼び、`move_to` があれば移り、`destinations` を点線の輪郭の候補として出す。
  応答の先頭に `stance_label` を印として出す。縮退のときは固定文をそのまま出す。
- 文言・凡例・関係の名前はすべて DTO から描く（KS5）。数式を含む名前は一覧では `window.EGMath`、キャンバスでは `label` を使う。
- 動くのは移動のときだけ（待機中の動きなし）。`prefers-reduced-motion` では動かさない。ポーリングなし。
- キーボード: 右の一覧のボタンで同じ移動ができる。Esc で閉じる。
- アンカー（3 点セット）: `graph-review.open-knowledge-space` / `knowledge-space.canvas` / `knowledge-space.list` / `knowledge-space.spread` /
  `knowledge-space.unfocus` / `knowledge-space.open-target` / `knowledge-space.talk`。マニュアルは `docs/manual/teacher/30-admin-knowledge-space.md`
  （研究者が読めるファイルとして `RESEARCHER_TEACHER_FILES` に宣言）。Copilot の capability `materials.knowledge_space`（道案内のみ）。

## 7. 確かめ方

- core: 読み取りを fake の行で差し替えた純関数のテスト（畳み・順・上限・濃さの段・読めない論文が勘定に入らない・出所・事実文・数の非漏洩）。
- API: 権能（学生 403・研究者 200）・404 の統一・422・429・縮退・持ち手の検証（候補に無い持ち手を捨てる）・CostGate の位置。
- ガードレール: core が FastAPI を import しない・書き込みの SQL が無い・`allowed_document_ids` が必須・全体を返す関数が無い・DTO に数のキーが無い・
  JS に日本語の語彙表が無い・アンカーの双方向の網羅。
- 実機: 開発スタックで、グラフレビュー → 「知識の空間で見る」→ 論文 → 攻略の型 → 手法 → 別の論文、を描画用コンテナの Playwright で歩く。
  クリックは点の端でも確かめる。研究者のアカウントで全部の面が開くこと、学生のアカウントで API が閉じることを見る。
- 対話の実 LLM 呼び出しは従量なので、テストは注入した偽の関数で行う。実機では縮退の経路（LLM を呼ばない設定）を確かめ、実呼び出しは未確認として記録する。

## 8. 非スコープ（v1）

- 自分の見立てを置く（作業台の部品への書き込み）・「この部品を扱う論文を探す」（取り込みの入口）。見本には在るが v1 では出さない。
- 論文の中の部品（理論モジュール・主グラフのノード）を空間の点にすること。v1 の起点は論文の点で、論文の中はグラフレビューで見る。
- 学習者向けの表示。モデルが分野ごとの「あるはず」を新しく作る経路（PG-O4）。全体を一望するモード（PG-O3）。
- 対話の履歴の保存・音声。

## 9. 既存の層との関係

- 読むもの: `library_entries`・`element_identity_links`・`method_step_kinds`・`paper_attack_readings`・`landscape_placements`・凍結済みの地図・`documents`。
- 呼ぶ読み手: `core/method_cards`（カードの解決・親・同梱の補完）/ `core/attack_patterns`（`serves` の解決・カード）/ `core/atlas_store`（凍結版）/
  `core/atlas_correspondence`（ノードの読み替え）/ `services.list_visible_document_ids`（route 層）。
- 変えないもの: グラフレビューの中身・手法のカード・攻略の型・地図・ライブラリの API と表。

## 10. オーナー判断

本書に固有の判断は無い。PG-O3（視点起点に限って置く）・PG-O4（モデルの見立ては出所つき・地形は凍結した地図だけ）は親の文書の推奨どおりで、
v1 は既存の素材（同梱のカード・凍結済みの地図）だけを薄い点として使う。

## 11. 設計時の検査（pre-mortem）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 新しい読み取りが、論文の可視性を呼び出し側の善意に頼る | `condition-not-propagated` | KS3。`allowed_document_ids` を必須のキーワード引数にし、SQL の内側で絞る。空集合は SQL 非発行。原理 `enforce-condition-in-query-with-required-argument` |
| 画面を作ったが、利用者の操作列で届かない・戻れない | `last-mile-missing` | §6 の導線（グラフレビューの帯 → 空間 → グラフレビュー）を実機で歩く。点の端のクリックも確かめる |
| 既存の読み手を使わず、同じ SQL・同じ解決を書き直す | `available-but-unwired` | KS9・§9。手法のカード・攻略の型・地図の読み手を呼ぶ |
| 種類・関係・濃さの日本語が、サーバと JS と見本に別々に在る | `duplicate-canonical-sources` | KS5。正本は `schema.py`。JS は DTO の `legend` を描くだけ（ガードレール） |
| 新しい画面・API が、内部 ID・数の遮断や案内の網羅の検査の外に出る | `guardrail-does-not-cover-new-path` | `TeacherDisplayRoute` を通す・アンカーの走査対象に新しい JS を足す・DTO の数のキーを再帰で検査する |
| 例の無い点を「無い」と断言する・候補を確定に見せる | `information-dropped-as-unrepresentable` | KS6。濃さ 0 と点線を受け皿にし、閉世界の文だけを言う。候補は点線で必ず出す |
| 手法の型と攻略の型に同じ名前がある | `same-name-different-referents` | 点は形と種類の名前で分け、一覧・候補・対話の応答では名前に種類を添える |
| LLM の失敗を成功と同じ形で返す | `failure-reported-as-success` | KS8。`degraded: true` と固定文で区別し、画面はそのまま出す |

当たらない族: 再実行と削除 — 該当なし（書き込みが無い）。読んだ解決原理: `enforce-condition-in-query-with-required-argument` /
`route-all-surfaces-through-one-point`。

## 12. 実装記録（2026-12-04・v1）

体制: 全体の指揮 = Fable 5.2、サブタスク = Opus 5.5 の 3 体（core と読み取りの API 2 本 / 画面・入口・使い方の案内 / 対話の API）。
core と画面は契約（本書 §3〜§6）だけを共有して同時に進め、対話の API は core の完成後に出した。migration なし。

### 12.1 作ったもの

- **core**: `backend/core/knowledge_space/`（`schema.py` = 語彙・凡例・濃さの段・まとまりの名前の正本 / `sources.py` = SELECT だけ・
  論文に触れる関数は `allowed_document_ids` が必須のキーワード引数 / `builder.py` = 索引と近傍 / `search.py` / `talk.py`）。
- **API**: `backend/api/routes/knowledge_space.py`（`GET .../neighborhood`・`GET .../search`・`POST .../talk`。`TeacherDisplayRoute`・
  3 本とも `research.read`）。
- **画面**: `frontend/public/js/knowledge-space.js`（ES5・`window.KnowledgeSpace`）・`frontend/public/css/knowledge-space.css`。
  入口はグラフレビューの上の帯の「知識の空間で見る」。空間はグラフレビューの上に重なり、閉じると元の画面に戻る。
- **使い方の案内**: アンカー 7 件・マニュアル `docs/manual/teacher/30-admin-knowledge-space.md`（研究者にも配る宣言つき）・
  グラフレビューのマニュアルの節・Copilot の道案内 `materials.knowledge_space`。
- **登録**: scene `knowledge_space`・feature `admin:knowledge_space_talk`・env `KNOWLEDGE_SPACE_TALK_MAX_CALLS_PER_DAY`（既定 60）/
  `KNOWLEDGE_SPACE_LLM_MODEL`（空 = fast）・可視性 6 軸の AI 通過点（`course_materials`）。

### 12.2 設計から変えた点

- **論文から見た「現れる部品」は種類ごとのまとまりに分ける**（`appears:in:strategy` / `:method` / `:equation` / `:part`。名前は
  「この論文の攻略の型」「この論文の手法」…）。1 つのまとまりにすると、実物の論文（分野 5・部品 22）では手法と攻略の型の大半が
  束 1 つに隠れ、たどる入口が図から読めなかった（IK-1311）。まとまりの `key` は画面にとって不透明な文字列。
- **索引は要求のたびに組む。** 決まった本数の SELECT（エントリ・題・同一性リンク・型の読み取り・攻略の読み取り・位置づけ・地図）で
  読める範囲の材料を読み、メモリ上で近傍と予告を切り出す（N+1 なし）。応答に索引は載せない（KS2）。材料の量はコーパス全体に
  比例するので、論文が大きく増えたら読み方を変える（下の「確かめていない範囲」）。
- **未確定のエントリの可視性**: 確定していないエントリは、出どころの論文が 1 本も読めなければ点にしない（概念レジストリの是正と同じ規則）。
- **濃さの境目**: エントリは 確定 2 本以上 → 3 / 確定 1 本 → 2 / 候補だけ → 1 / 無し → 0。分野は位置づく論文が 1 本 → 1 / 2〜3 本 → 2 /
  4 本以上 → 3（定数は `schema.py`）。同じ論文の PDF 版と TeX 版は別々に数える。
- **DTO の追加**: 全点に `type_label`（種類の日本語名）、`legend` に `titles` と `subs`。対話の `move_to` は点の DTO（参照の文字列ではない）、
  `destinations[]` は `{node, reason}`。AI が返事を返せなかったとき（`degraded`）は `stance_label` が null（固定文に「AIの読み」の
  ラベルを付けない）。読み込みの失敗は 503 と事実文。
- **対話の骨格の置き場**: `core/knowledge_space` は LLM の層を import しない（ガードレール）ので、1 往復の呼び出しは route が注入する。
  指示と資料の区画は毎ターン、いまの発話の頭に載せる（候補が往復ごとに変わるため）。AI が本文に持ち手を書いたら候補の名前に置き換える。
- **検索の使い道**: 対話が使えないとき（通信の失敗・応答の不正）、失敗の文に続けて検索の結果を行き先の候補として並べる。
- **視点と配置**（画面）: 視点の高さは中心と 1 つ先の上下の範囲の真ん中に合わせ、範囲が広いときは引いて収める。角度は段ごとに
  一周へ均等に割る（見本は全部を 1 本の列で並べていた）。通ってきた場所と「← まとめた表示に戻る」は図の上の独立した帯、凡例は図の下。
- **マニュアルの番号は 30**（29 は 2 本の論文の比較が使用中）。

### 12.3 確かめたこと

- バックエンドの全テスト（23,616 件）。知識の空間のテストは 6 本（core・API・ガードレール・対話・対話の API・画面の静的検査）。
- 実 DB の読み出し（SELECT のみ）: 全論文が読める場合で 点 342・線 601（現れる 220・位置づく 136・仕える 97・親子 94・含む 54）。
- 開発スタックの実機（検証用のアカウント・Playwright）:
  - 教員と研究者: 教材の行 → グラフレビュー →「知識の空間で見る」→ 論文 → 分野（点の端を押す）→ 通ってきた場所で戻る →
    攻略の型（点の端を押す）→「カードを開く」（手法のカードが空間の上に出て、Esc はカードだけを閉じる）→ 一覧から手法の型 →
    点の端を押して族 → 束を広げる → まとめた表示に戻る → 対話を 1 往復（実際の AI。行き先へ移り、候補が並ぶ）→ Esc で対話の窓 →
    空間の順に閉じ、グラフレビューに戻る。知識の空間の API はすべて 200。
  - 学生: 3 本とも 403。読めない論文の参照は 404、空の検索は 422。
- 実機で見つけて直したもの: 対話の行き先の候補のボタンが空（IK-1310）・上の段の見切れとまとまりの偏り（IK-1311）。

### 12.4 確かめていない範囲

- 検証用のアカウントが読める論文は 1 本だけ。**別の論文へ飛ぶ移動**と、手法や分野に立ったときに論文が十数本並ぶ配置は、偽のデータの
  テストと実 DB の読み出しでしか確かめていない。
- 対話の縮退（AI が返事を返せないとき）と 1 日の上限（429）は、実機では起こしていない。
- 「❓ 使い方」で空間の中のアンカーにツールチップが出ること、Copilot の道案内の点灯、狭い画面（860px 以下）、キーボードだけの操作。
- 論文が数千本あるコーパスでの応答の時間（いまは要求のたびに読める範囲の材料を全部読む）。
- 数式（`$…$`）を含む名前の描画（検証用の論文の周りには無かった）。
- 分野の濃さの境目（1 本 / 3 本）が実物で見て妥当か。

### 12.5 並行の実装で起きたこと

対話の API の担当が、禁じていた `git checkout --` を共有の作業ツリーで実行し、別の担当の未コミットの追加を消して書き戻した（IK-1312）。
画面の担当は自作の偽の応答で確かめており、本物の応答との形のずれは実機で見つかった（IK-1310）。
