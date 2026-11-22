# 作業台（Workbench — 利用者が自分の部品と枠を立て、コーパスと AI にぶつけて鍛える場）

> **状態: 一部実装済み**（2026-11-21 起票・同日にバックエンド全体（LLM を呼ばない部分 = §11.1、反例役・対立する枠 = §11.2）を実装。画面は別担当が実装中。実装記録は §11）。
> 親は [共通ライブラリの全体構想](shared_library_vision_design.md)（CL1〜CL10）と [ビジョン](../vision.md) §1（2026-11-21 改訂）。
> 関連: [知識ランドスケープ](knowledge_landscape_design.md) / [分野マップのベクトル係留](atlas_vector_anchoring_design.md) /
> [個人知識ネットワーク](personal_knowledge_network_design.md) / [検証シミュレーション](simulation_bridge_design.md) §14（主語は学習者）/
> [概念レジストリ](concept_registry_design.md)。

**オーナー判断（2026-11-21・本書の前提）**

| # | 判断 | 採用 |
|---|---|---|
| WB-O1 | ミッションの置き直し | 「学習の支援」から「AI を土台にした研究競争で、部品を使いこなし、部品の外側の枠組みを組める人を育てる」へ書き換える |
| WB-O2 | 利用者の権限 | 論文の取り込みと、部品・枠を作る操作を全ロールに開く。作業台の中は本人の確定だけで完結する |
| WB-O3 | 到達・当てはまりの宛先 | 本人だけ。他の利用者・教員には出さない |
| WB-O4 | 既存の不変条項 | 作業台の中では一旦外す（全体を一望できる・本人に数を見せる・AI に対立案を丸ごと出させる）。既存の層の挙動は変えない |

---

## 1. 目的

AI は部品の中の作業（導出・計算・検索・穴埋め）を速くこなす。人に残るのは部品の外側 — **何を問うか / どう切るか /
何を同じとみなすか / どう並べるか** — で、本書はこの 4 つを利用者が自分で作れる対象（「枠」と「自分の部品」）として持たせる。

いままで、枠（分野の地図の骨格・ライブラリの種別・段階の語彙・モジュールの切り方）は教員かシステムしか作れず、利用者は読む側だった。
作業台は、共有の構造それぞれに**本人が書ける対**を置く。

| 共有のもの | 作業台での対 |
|---|---|
| 共通ライブラリの部品 | 自分の部品（自分が見抜いた形・自分が立てた概念） |
| 分野の地図の骨格 | 自分の枠（自分の問いと軸・領域で論文を並べ直したもの） |
| 論文の配置と「置けなかった」信号 | 枠の当てはまり（置けた論文・はみ出した論文・前回との差） |
| AI の候補生成 | 反例役（はみ出す理由の指摘）と対立する枠（丸ごとの別案） |

## 2. 4 つの営みと本書の範囲

| 営み | 本書で作るもの |
|---|---|
| 部品で読む | 共通ライブラリ側（式の骨格の一致）。本書では自分の部品に「現れ方」を結ぶところまで |
| 組んで試す | 既存の検証シミュレーション・再構成を使う。本書では足さない |
| 枠を立てる | 自分の枠・自分の部品（§3〜§5） |
| 枠をぶつける | 当てはまりの計算・反例役・対立する枠・枠どうしの比較（§6〜§7） |

## 3. 条項（WB1〜WB8）

| # | 条項 |
|---|---|
| WB1 | **持ち主は本人。** 枠・部品・当てはまり・AI の指摘は `owner_id` の本人だけが読み書きできる。他人の行は不在と同じ 404 |
| WB2 | **作業台の中に承認は無い。** 本人が作り、本人が確定する。共有（共通ライブラリの候補に出す）は本人の明示操作 1 つで、その先は既存の弁（教員の確定）に従う |
| WB3 | **読める論文の中でだけ働く。** 枠に置く論文・現れ方・AI に渡す材料は `list_visible_document_ids` の内側に SQL の中で絞る |
| WB4 | **AI は本人の枠を書かない。** AI が出すのは反例の指摘と対立する枠まで。対立する枠を本人の枠に写す操作は作らない（本人が自分で書く） |
| WB5 | **出所を偽らない。** 置き方の出所（本人 / ベクトルによる自動 / AI の指摘）を行ごとに持って見せる。AI の文には逐語の根拠を添え、根拠が原文に無ければその項目を落とす |
| WB6 | **数は本人に見せる。** 当てはまりの数（置けた・はみ出した・前回からの増減）は本人の画面に出す。教員向け集約・順位は作らない |
| WB7 | **消さない。** 枠・ノード・部品は状態遷移（archived / retired）で退く。当てはまりの記録は追記のみ |
| WB8 | **既存の層は変えない。** 新しい表と新しいルーターだけを足す。共有の地図・ライブラリへの書き込みは既存の関数を通す |

## 4. データ（新しい表。採番は実装時）

所有者の列は `owner_id TEXT`（users への FK を張らない。検証シミュレーション層と同じ扱い）。

- **`workbench_frames`** — 枠。`id` / `owner_id` / `title` / `question`（何を問うか）/ `scope_mode`（`all_visible` | `selected`）/
  `scope_document_ids JSONB` / `status`（`active` | `archived`）/ `revision`（ノードを変えるたびに +1）/ `origin`（`self` | `ai_rival`）/
  `rival_of_frame_id`（対立する枠のとき、相手の枠）/ `created_at` / `updated_at`。
- **`workbench_frame_nodes`** — 枠のノード。`id` / `frame_id` / `kind`（`axis` 軸 | `region` 領域 | `concept` 概念）/ `label` / `description` /
  `parent_id` / `order_index` / `status`（`active` | `retired`）/ `embedding vector(3072)`（当てはまりの計算用・NULL 可）/ `embedding_source_hash`。
- **`workbench_frame_placements`** — 論文の置き方。`id` / `frame_id` / `document_id UUID`（documents FK・CASCADE）/ `node_id`（NULL = はみ出し）/
  `source`（`self` | `vector`）/ `status`（`proposed` | `confirmed` | `rejected`）/ `nearness`（`near` | `mid` | NULL）/ `note` /
  `frame_revision` / `created_at` / `updated_at`。一意: `(frame_id, document_id)`（本人が置いた行は自動の再計算で上書きしない）。
- **`workbench_frame_fits`** — 当てはまりの記録（追記のみ）。`id` / `frame_id` / `frame_revision` / `computed_at` / `placed_count` /
  `overflow_count` / `detail JSONB`（ノードごとの論文 id・はみ出した論文 id）。
- **`workbench_parts`** — 自分の部品。`id` / `owner_id` / `layer`（`term` 語 | `equation` 式 | `procedure` 手続き | `assumption` 前提 | `verification` 確かめ方）/
  `name` / `statement` / `interface JSONB`（`inputs` / `assumptions` / `outputs` / `not_applicable` — どれも文字列の配列）/
  `status`（`draft` | `active` | `retired`）/ `shared_entry_id`（共通ライブラリの候補に出したときのエントリ）/ `shared_at` / `created_at` / `updated_at`。
- **`workbench_part_instances`** — 部品の現れ方。`id` / `part_id` / `document_id UUID`（documents FK・CASCADE）/ `element_type`
  （`equation` | `theory_claim` | `theory_component` | `theory_module` | `passage`）/ `element_id` / `symbol_map JSONB` / `quote` / `note` / `created_at`。
- **`workbench_challenges`** — AI の指摘。`id` / `frame_id` / `kind`（`counterexample`）/ `document_id`（NULL 可）/ `statement` /
  `evidence_quote` / `status`（`open` | `addressed` | `dismissed`）/ `response_note`（本人がどう応じたか）/ `frame_revision` / `created_at`。

## 5. API（`/api/me/workbench/...`・全ロール・本人のみ）

| メソッドとパス | すること |
|---|---|
| `GET /frames` ・ `POST /frames` | 枠の一覧・作成 |
| `GET /frames/{id}` | 枠 1 つ（ノード・置き方・直近 2 回の当てはまり・未対応の指摘） |
| `PATCH /frames/{id}` | 題・問い・範囲・退き |
| `POST /frames/{id}/nodes` ・ `PATCH /frames/{id}/nodes/{nid}` | ノードの追加・変更・退き（revision を上げる） |
| `POST /frames/{id}/fit` | 当てはまりを計算する（§6）。記録を 1 行足して結果を返す |
| `PUT /frames/{id}/placements/{document_id}` | 本人が置く・外す・はみ出しに戻す |
| `GET /frames/{id}/compare?other={id}` | 2 つの枠を同じ論文の集合で並べる（§7） |
| `POST /frames/{id}/challenges` | AI に反例を探させる（1 回の呼び出し） |
| `PATCH /challenges/{id}` | 指摘に応じる（`addressed` + どう直したか / `dismissed` + 理由） |
| `POST /frames/{id}/rival` | AI に対立する枠を作らせる（1 回の呼び出し。`origin='ai_rival'` の枠として保存し、同じ範囲で当てはまりを計算する） |
| `GET /parts` ・ `POST /parts` ・ `PATCH /parts/{id}` | 自分の部品 |
| `POST /parts/{id}/instances` ・ `DELETE` は作らない | 現れ方を結ぶ |
| `POST /parts/{id}/share` | 共通ライブラリの候補に出す（既存のレジストリ関数で candidate エントリを作る。`mapping_justification='manual_curation'`） |
| `GET /papers` | 本人が読める論文の一覧（題・id・取り込み状態） |
| `POST /papers/upload` | 論文を取り込む（全ロール。本人のみ閲覧・日ごとの上限つき。既存の受け入れ処理に合流） |

## 6. 当てはまりの計算（LLM を呼ばない）

1. 範囲の論文（`scope_mode` に従い、読める論文との積）を決める。
2. ノードの埋め込みを作る（題 + 説明。変わったノードだけ。埋め込みは 1 回のバッチ・日ごとの上限つき）。
3. 論文ごとに重心（既存の `ranking.document_centroid`）とノードの cosine を取り、最も近い `region` / `concept` に置く。
   閾値は論文テキスト × アンカーの既存の校正値（`label_vocab.ANCHOR_LANDING_THRESHOLD_*`）を使う。届かなければはみ出し。
4. 本人が置いた行（`source='self'`）は動かさない。
5. 記録を 1 行足し、前回の記録との差（新しく置けた論文・新しくはみ出した論文）を返す。

埋め込みが作れないとき（上限・障害）は、本人が置いた分だけで記録を作り、その事実を返す。

## 7. AI の役割

- **反例役**（`workbench:counterexample`）: 枠（問い・ノード）と、範囲の論文の題・中心命題・はみ出しの有無を渡し、
  「この論文はこの枠のどこにも収まらない / 2 つの領域にまたがる / この軸では区別できない」を根拠の逐語つきで出させる。
  根拠が渡した材料に無い項目は落とす。
- **対立する枠**（`workbench:rival_frame`）: 同じ論文の集合に対して、本人の枠と違う切り方の枠を 1 つ出させる。
  本人の枠のノード名は渡すが「同じ切り方を避ける」ためにだけ使わせる。
- **比較**: 2 つの枠の当てはまりを同じ論文の集合で並べる。置けた数・はみ出した数・片方でだけ置けた論文・両方ではみ出した論文。LLM は呼ばない。

論文由来の文は untrusted 区画に置き、`core.text_hygiene.UNTRUSTED_SOURCE_NOTICE` を添える。上限は日ごと（`WORKBENCH_*_MAX_CALLS_PER_DAY`）。

## 8. 画面（第 2 波）

新しい画面「作業台」（`workbench.html`）。学習画面と管理画面の上部から入る。3 つの面: 「枠」（左にノード・中央に論文の並び・右にはみ出しと AI の指摘）/
「部品」（自分の部品と現れ方）/ 「論文」（読める論文と取り込み）。

## 9. 設計時の検査（pre-mortem）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 本人のものを他人が ID を知って読む | `condition-not-propagated` | 原理 `enforce-condition-in-query-with-required-argument`。store の全関数が `owner_id` を必須引数に取り SQL の中で絞る。論文は読める集合を SQL に渡す |
| ノードを変えたのに古い埋め込み・古い置き方が残る | `stale-derivative-served` | `embedding_source_hash` で変わったノードだけ作り直す。置き方と記録に `frame_revision` を刻み、画面は記録の revision が古いことを示す |
| 論文テキスト × アンカーで校正した閾値を、短いノード名 × 論文に当てる | `threshold-reused-across-regimes` | 既存の校正値を初期値にし、実データで置けた・はみ出したが両側に出ることを確かめる。片側に張り付くなら値を変えて §11 に実測を書く |
| 埋め込み・AI の失敗を「全部はみ出し」「反例なし」として返す | `failure-reported-as-success` | 失敗は `available: false` と事実文で返し、記録の数を作らない |
| 作業台の API は通るが、画面から枠を作って当てはまりを見るまで歩けない | `last-mile-missing` | 第 2 波の終わりを「枠を作る → ノードを足す → 計算 → はみ出しを見る → ノードを直す → 差を見る」を実機で歩いて判定する |
| 利用者が取り込んだ論文が、教員向けの一覧や G層の To-Do に混ざる | `condition-not-propagated` | 取り込みは本人のみ閲覧で保存し、既存の一覧は所有者・可視性で既に絞られていることをテストで確かめる |
| 当てはまりの数が教員向けの面に漏れる | `rule-enforced-per-surface` | 作業台のルーター以外に `workbench_` の表を読む経路を作らない（全文走査のテスト） |

当たらない族: 再実行と削除（再解析で消えるのは論文側の行で、作業台の行は documents の CASCADE だけに従う）。

## 10. 非スコープ（今回）

- 枠・部品のグループ共有、他人の枠の閲覧。
- 利用者が前提を仮に倒す操作（既存の教員向け機能を開くかは別に決める）。
- 別分野のコーパスでの転用の確認。
- 理論モジュールの境目の引き直し（自分の切り方）。
- 管理画面のタブの組み直し（入口の全面的な再編）。

## 11. 実装記録

### 11.1 第 1 波（2026-11-21・バックエンドのうち LLM を呼ばない部分）

**実装した範囲**

- migration **102** `backend/db/102_workbench.sql`: §4 の 7 表（`owner_id TEXT`・users FK なし・documents FK は
  置き方と現れ方が CASCADE、指摘は SET NULL・置き方は `UNIQUE(frame_id, document_id)`・シードなし・DELETE なし）。
- core `backend/core/workbench/`（FastAPI 非 import）:
  - `schema.py` — 語彙・日本語ラベル・上限・事実文。置き方の操作は `place` / `confirm`（自動の位置を引き受ける）/
    `overflow` / `reject`（自動の位置を退ける = はみ出し扱い・`status='rejected'`）/ `release`（自動の計算に戻す）の 5 つ。
  - `store.py` — 全公開関数が `owner_id` を必須キーワード引数に取り SQL の中で絞る（子の表は枠との JOIN）。
    論文に触れる関数は `allowed_document_ids` も必須で `= ANY(:allowed)` を SQL に入れる。自動の置き方の upsert は
    `ON CONFLICT ... WHERE p.source <> 'self'`。ノードの追加・変更と範囲の変更で `revision` +1（**範囲の変更でも上げる** —
    当てはまりが古くなるため。§4 の「ノードを変えるたびに」から広げた）。
  - `fit.py` — §6。重心は `ranking.document_centroid`、閾値は `label_vocab.ANCHOR_LANDING_THRESHOLD_NEAR/MID`。
    重心が無い論文（解析未了）は `unmeasured` として置けた・はみ出しのどちらにも数えない。埋め込みが作れないとき
    （上限・障害・領域/概念のノードなし）は `available: false` + 事実文で、本人が置いた分だけの記録（数えなかった論文は
    `not_counted`）。前回との差は今回数えた論文の間だけで取る。埋め込みの上限は本人キーの CostGate
    （`WORKBENCH_FIT_MAX_CALLS_PER_DAY`、作り直すノードがあるときだけ 1 消費）。
  - `compare.py` — 両者の範囲の積で並べる純関数。どちらかに置き方の行が無い論文は `undetermined`。
  - `share.py` — `library/store.create_entry` で candidate エントリ（`domain_key='unassigned'`・`manual_curation`・
    `created_by` = 本人・`candidate_key = cand|wb|{part_id}`・`source_document_ids` = 現れ方の論文）。layer → entry_type は
    term→concept / equation→theory / procedure→method / assumption→assumption / verification→observable。監査
    `AUDIT_ENTITY_WORKBENCH`（action `part_shared`）。
- API `backend/api/routes/workbench.py`（`/api/me/workbench`・`_get_current_user`）: §5 から `POST /frames/{id}/challenges` と
  `POST /frames/{id}/rival` を除く全部。一覧は [api.md](../backend/api.md) の「作業台」節。`GET /parts` は現れ方を込みで返す。
  `LearnerDisplayRoute` は付けず、`test_display_projection_guardrails.py::EXCLUDED_ROUTE_MODULES` に理由つきで足した（WB-O4）。
- 取り込み `POST /papers/upload` は `_accept_material_source` に合流（`analyze_images=False`・models なし・分野なし）。
  `documents.visibility` の既定が `'private'`（migration 009）で、受け入れ処理は visibility を書かないので本人だけが読める。
  教員の教材一覧（`list_materials`）と G層は所有者・可視性で絞っているので混ざらない（テストで固定）。上限は
  `WORKBENCH_UPLOAD_MAX_PER_DAY`（既定 3）。
- 後続のための登録: `KNOWN_FEATURES` に `embedding:workbench_fit` / `workbench:counterexample` / `workbench:rival_frame`、
  M層 scene `workbench`（`WORKBENCH_LLM_MODEL`・空は fast）、`_FEATURE_ENV_SETTINGS` 2 行。可視性 6 軸に data_kind
  `workbench`（「作業台の枠と部品」— 外部 AI の通過点は**当てはまりの計算の埋め込みだけ**を宣言。反例役・対立する枠は
  実装したときに通過点を足す = DA1）。学生向けマニュアルの §18 に 1 行。
- テスト: `test_workbench_{store,fit,compare,api,guardrails,migration}.py`（in-memory の store は `tests/workbench_fakes.py`）。

**未実装（後続）**

- AI: 反例役と対立する枠 → **§11.2 で実装済み**。
- 画面（§8 の `workbench.html`）・管理 UI アンカー・マニュアル節・Copilot。
- アカウント削除時の扱い: 作業台の表は `owner_id TEXT` のため `account_lifecycle.PURGE_TABLES`
  （`= CAST(:uid AS uuid)` の比較）に載せられず、**アカウントを削除しても作業台の行は残る**。載せるなら比較を
  text にする別経路が要る（オーナー判断の候補）。

**確かめていないこと**

- migration 102 を実 DB に適用していない（DDL の構文・`gen_random_uuid` / `vector` の可用性は既存 migration と同じ前提）。
  store の SQL も実 DB では流していない（記録セッションで形だけ確かめた）。
- **閾値の当てはまり（pre-mortem `threshold-reused-across-regimes`）は未確認**。校正値（0.36 / 0.30）は論文テキスト ×
  アンカー（題 + 別名 + 確定配置の逐語引用の合成テキスト）で決めたもので、作業台は「短いノード名 + 説明」× 論文重心
  （先頭チャンクの平均）。ノード側の埋め込みに外部 API が要るため、実データで置けた・はみ出したが両側に出るかを
  確かめていない。片側に張り付くなら値を変えてここに実測を書く。
- 画面から歩く確認（§9 `last-mile-missing`）は第 2 波で行う。

### 11.2 画面（2026-11-21・第 2 波）

新しいページ `frontend/public/workbench.html` + `js/workbench.js`（ES6・フレームワークなし）+ `css/workbench.css`。
ログインは学習画面と同じトークン（`eg_token`）を使い、無ければ学習画面（`/`）へ送る。3 つの面 — **枠**（一覧と作成。
開くと左 = ノードの追加・直す・退ける / 中央 = ノードごとに置かれた論文と本人の操作 place・confirm・overflow・reject・release /
右 = はみ出し・未測定（直近の記録の `not_counted`）・まだ並べていない論文・未対応の AI の指摘。上部に計算ボタンと数・
前回からの増減・新しく置けた / はみ出した論文の題、`fit_is_stale` なら `stale_fact`、`available:false` なら facts と
「自分で置いた分だけの数」の注記）/ **部品**（作成・直す・退ける・現れ方を結ぶ・共通ライブラリの候補に出す（確認つき））/
**論文**（一覧と取り込み。429 はサーバの事実文をそのまま出す）。文字はすべて `textContent`（`innerHTML` を使わない）、
サーバのラベル（`kind_label` / `source_label` / `nearness_label` / `layer_label` / `status_label`）は素通し、ポーリングなし
（操作の後と「更新」だけ）。反例役・対立する枠は §5 の契約で呼び、ルートが無い（404 `Not Found` / 405）ときは事実文を出すだけ。
対立する枠（`origin='ai_rival'`）は読み取り専用で、本人の枠へ写す操作は作らない（WB4）。外部 AI に渡る操作のそばに
`DisclosureNote.mount(…, "workbench")`。入口は学習画面のトップバー「作業台」（アンカー `topbar.workbench` →
`student/02-student.md#workbench`）と管理画面ヘッダー「作業台」（`header.workbench` → `teacher/10-admin-common.md#workbench`）。
作業台のページ内には `data-ui-anchor` を付けない（インスペクト・モードが無く、網羅テストの対象ファイルにも入れていない）。
テストは `backend/tests/test_workbench_ui_static.py`。**実機では歩いていない**（§9 `last-mile-missing` の判定は未了 —
開発スタックの再ビルド後に「枠を作る → ノードを足す → 計算 → はみ出しを見る → ノードを直す → 差を見る」を歩く）。
静的な確認は esprima の構文解析と、jsc（macOS の JavaScriptCore）上の最小の擬似 DOM で一覧 → 開く → 計算 → 置き方 →
反例・対立する枠（404 と成功）→ 比較 → 対立する枠を単独で開く（読み取り専用）を通したところまで。

### 11.2 第 1 波の続き（2026-11-21・AI の 2 つの役割のバックエンド）

**実装した範囲**（migration なし。DB の語彙・列は 102 のまま）

- `core/workbench/material.py` — 素材表（非 LLM）。範囲は `fit.scope_documents`（枠の scope ∩ 読める論文・
  `allowed_document_ids` は必須引数）、題が解決できた論文だけを載せる。論文ごとに持ち手 `D1…`・題・中心の問い・
  中心命題（`document_run_artifacts(policy="adopted")` の `thesis_reconstruction.central_thesis` /
  `central_question`、無ければ `paper_skeleton` の `headline_claim` / `central_question`、どちらも無ければ題だけ +
  事実文）・いまの置き方（どのノード / はみ出し / まだ置かれていない）。上限 `MAX_MATERIAL_DOCUMENTS`（30）を
  超えたら先頭で切らず、**はみ出し → まだ置かれていない → 置けた** の順に残し、省いた事実を `coverage`
  （population / processed / truncated / reasons）と事実文で返す。中心命題は上限で選んだ論文だけ読む。
  論文由来の文は `strip_control_sequences` → 空白を詰める → 上限で切る。
- `core/workbench/prompt.py` — 指示は user メッセージ 1 本（system ロールなし）。`[利用者の枠]` 区画と
  `[論文の資料（データ）]` 区画を分け、指示側に `UNTRUSTED_SOURCE_NOTICE`（`test_pdf_trust_boundary_guardrails.py`
  の `NOTICE_APPLIED_PATHS` に登録）。「いまの置き方」は作業台の記録で論文の内容ではないと明示し、根拠に使わせない。
- `core/workbench/challenger.py`（反例役・`workbench:counterexample`）— `structured_call` 1 回（`degraded=None`）。
  出力 `{items: [{document: "D3"|null, kind, statement, evidence_quote}]}`。検査はその項目だけを落とす:
  kind が 4 語彙外 / document が持ち手外 / `does_not_fit`・`straddles` なのに document なし / statement が空 /
  **evidence_quote が渡した素材の逐語の部分文字列でない**（論文を指す項目はその論文の題・中心の問い・中心命題と
  枠の題・問い・ノードの名前と説明、指さない項目は枠の文とすべての論文の文。空白は詰めて比べる・最短 2 文字・
  「いまの置き方」は含めない）/ 重複。上限 6 件。
  - **細かい種別の持ち方**: DB の `kind` は CHECK で `counterexample` だけなので、列を足さず `statement` の頭に
    `〔どこにも収まらない〕` 等の日本語ラベルを付けて保存する（`schema.format_counterexample_statement` /
    `split_counterexample_kind`）。API の指摘の DTO は `detail_kind` / `detail_kind_label` / `statement_body` を足して返す
    （枠の詳細の `challenges` も同じ）。
  - **失敗を成功に見せない**: 呼び出しの失敗は `available:false` + 「…指摘が無かったという意味ではありません」。
    指摘ゼロの成功（`FACT_CHALLENGE_NONE`）・全部落とした結果（`FACT_CHALLENGE_ALL_DROPPED`・`dropped:true`）・
    一部落とした結果（`FACT_CHALLENGE_SOME_DROPPED`）を事実文で区別する。
- `core/workbench/rival.py`（対立する枠・`workbench:rival_frame`）— `structured_call` 1 回。出力
  `{title, question, nodes: [{kind, label, description, parent}], rationale}`。検査: kind は語彙内 / label が空でない /
  **本人の枠と同じ名前（空白・大小を無視）は落とす** / 重複は落とす / 上限 12 / parent は自分より前に残ったノードの
  添字だけ（それ以外は親なし）。論文を置けるノード（領域・概念）が残らなければ**保存しない**（`available:false`）。
  保存は `store.create_frame(origin='ai_rival', rival_of_frame_id=元の枠, scope は元の枠と同じ)` + `create_node`、
  続けて `fit.compute_fit`（当てはまりの日次上限を使う）。AI の説明（rationale）は列が無いので `question` の後ろに
  「（AI による切り方の違いの説明）」で添える。**本人の枠へ写す関数・ノードを複製する関数は作らない**（WB4）。
- core は LLM のテキスト生成関数を名指ししない（既存ガードレール）。ルート `routes/workbench.py` が自モジュールの
  `generate_text_with_structured_output` を `structured_fn` として注入し、テストはルートの属性を差し替える。
  U層の帰属は core の `usage_context(feature, user_id=本人)`、モデルは引数で渡さず M層の scene `workbench` が解決する。
- API: `POST /frames/{id}/challenges` → `{available, facts, challenges, dropped}` / `POST /frames/{id}/rival` →
  `{available, facts, rival: <枠の詳細>, compare: <比較>}`（形の詳細は [api.md](../backend/api.md) の「作業台」節）。
  順序は「本人の枠（404）→ 生きたノード（反例役のみ）・範囲の論文（422）→ 日次上限の消費（429）→ LLM」。
  上限は `WORKBENCH_CHALLENGE_MAX_CALLS_PER_DAY`（既定 20）/ `WORKBENCH_RIVAL_MAX_CALLS_PER_DAY`（既定 10）、本人キーの
  `CostGate`（`consume_daily_quota`）。`GET /compare` の組み立ては `_compare_payload` に切り出して共有した。
- **対立する枠は読み取りと退きだけ**: ノードの追加・変更・置き方の `PUT`・`PATCH` の題 / 問い / 範囲は 409
  （`schema.FACT_RIVAL_READ_ONLY`）。`PATCH {status}`・`POST /fit`・`POST /challenges` は受け付ける。他人の枠は従来どおり 404。
- 可視性 6 軸の `workbench` に AI 通過点 2 件（反例役・対立する枠）を追加し、`note` / `external_transfer` / `basis`・
  [disclosure_axes_design.md](disclosure_axes_design.md) の行・学生向けマニュアル §18 の 1 行を合わせた。
- テスト: `test_workbench_{challenger,rival,ai_api,ai_guardrails}.py`（LLM は差し替え）。`tests/workbench_fakes.py` の
  `create_frame` は本物と同じく本人の枠を指すときだけ `rival_of_frame_id` を刻み、`create_challenge` は読めない論文で `None`。

**確かめていないこと**

- 実モデルでの出力の質（逐語の根拠をどれだけ守るか・落ちる率・対立する枠が本当に別の切り方になるか）は、
  外部 API を呼んでいないので確かめていない。プロンプトの文面は実データで調整する余地がある。
- 実 DB での通し（`create_challenge` / `create_frame(origin='ai_rival')` の SQL）は流していない（store は第 1 波のまま）。
- 素材表の上限 30 件・1 項目 600 字でプロンプトの長さが実運用で妥当か。
- 画面からの通し（§9 `last-mile-missing`）は画面の担当の第 2 波で行う。

### 11.9 実機での確認（2026-11-21・開発スタック）

開発スタックを再ビルドし（migration 101・102 を適用）、プロジェクトのテスト用アカウント（教員・学生）で API を通した。

- 枠を作る → 領域のノードを 2 つ足す（1 つは論文に合う説明、1 つは無関係な分野）→ 当てはまりを計算: 読める 1 本の論文は合う側のノードに置かれた（かなり近い）。
- 合う側のノードを退いて再計算: 同じ論文ははみ出しになり、前回の記録が並んで返った。戻して再計算すると置けた側に戻った。
  → 閾値は「置ける」「はみ出す」の両側に出た。ただし**読める論文が 1 本のアカウントでの確認**で、多数の論文での分布は見ていない（pre-mortem `threshold-reused-across-regimes` は部分的な確認）。
- 別のアカウントから同じ枠を開くと 404。
- 反例役: 200・指摘 0 件（事実文つき）。対立する枠: 本人の枠（重力理論の見分け）と別の切り方（統計量を組み立てる手順）の枠が保存され、同じ論文で当てはまりが計算された。
- **確かめていないこと**: ブラウザでの画面の操作と見た目 / 多数の論文を持つアカウントでの当てはまり / 部品の共有から教員の確定までの通し / 取り込みの上限。
