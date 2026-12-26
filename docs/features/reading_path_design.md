# 紹介の枠（Reading Path — 指導者が、読む順と見る所と問いを若手に渡す面）

> **状態: 実装済み（v1）**（2026-12-11 起票・同日に v1 を実装。実装記録は §12。実機の画面は未確認）。
> 要求の出どころ: uxsim/runs/lqg_loop/r1/T2_exam（gitignore 対象の周回記録） §4-1（第 1 位）と r1/T1 の所見 1・5 —
> ループ量子重力の若手 3 名をベテラン 2 名が指導する周回で、「この順で読め・ここを見よ・この問いに答えよ・
> 次はこの方向」を渡す面がシステムに無く、指示をシステムの外のファイルに書くしかなかった。若手は 3 名とも
> 「次の 1 本」で止まった。
> 関連: [作業台](workbench_design.md)（WB1〜WB8）/ [コーパス回遊層](corpus_roaming_design.md)（document 直付け discuss）/
> [研究者ロール](researcher_role_design.md)（RC1〜RC9）/ [グラフの論文層](graph_paper_layer_design.md)（PL1〜PL8）/
> [表示投影層](display_projection_design.md)（DP1〜DP7）/ [可視性 6 軸の宣言](disclosure_axes_design.md)。

## 1. 何を作るか

指導者（教員・研究者 = `research.work` を持つ人）が **順序つきの読む順**を 1 本書き、既存の開示範囲の語彙
（本人のみ / グループ / 公開）で宛先を決める。1 項目 = 取り込み済みの論文 1 本 +「なぜ読むか」1 行 +「見る所」
（その論文の章か式を **論文層の DTO から選んで**結ぶ・任意）+ 問い 0〜3 個 +「探す方向」の語（任意）。段（見出し）で
区切れる。読み手（若手）は学習画面のサイドバーの入口「紹介された読む順」から読み取り専用で開き、題を押すと
その論文との議論（document 直付けの discuss）が開き、問いを押すと議論の入力欄に問いが入る（送信は本人）。

## 2. 作業台の枠との関係（別の種類として持つ）

作業台の枠に「紹介」の型を足す案は採らず、**別の表・別のルーター**にした。理由:

| 作業台の条項 | 紹介の枠との関係 |
|---|---|
| WB1 持ち主は本人・他人の行は 404 | 紹介の枠は**他人に読ませるため**のもの。WB1 を破る型を作業台に入れると、作業台の全 SQL（`owner_id` の絞り）に例外が入る |
| WB2 共有は本人の明示操作 → 既存の弁 | 紹介の枠の宛先は本人の明示操作で決まる点は同じ。ただし行き先は共通ライブラリではなく読み手 |
| 非スコープ「枠のグループ共有・他人の枠の閲覧」 | 作業台の非スコープは**そのまま**（作業台の枠を共有可能にしたのではない） |
| WB-O4（作業台の中では数を本人に見せる・全体を一望できる等） | **持ち出さない**。紹介の枠は学習者に届く面なので `LearnerDisplayRoute` を通し、数を出さない |

## 3. 不変条項（RP1〜RP8）

| ID | 条項 |
|---|---|
| RP1 | **書くのは指導者だけ。** 作成・編集・退役は `research.work`（研究者・教員・管理者）。読み手は読み取り専用で、読み手が書く欄は v1 に無い |
| RP2 | **宛先は既存の開示範囲の語彙で、既定は本人のみ。** `private` / `group`（指導者が所属するグループだけ）/ `public`。`public` は `teach` を持つ人だけ（RC-O2 と同じ扱い — 研究者は学習者全体に向けて公開しない） |
| RP3 | **渡しても論文の閲覧権限は広がらない。** 読み手が閲覧できない論文の項目は、題・なぜ読むか・見る所・問い・探す方向を出さず「この論文は閲覧できません」の事実文だけにする。可視性は `services.list_research_visible_document_ids`（document 直付け discuss の `can_view` と同じ直接の可視）を**必須引数**で受け、題は可視集合との積だけを SQL で引く（fail-closed） |
| RP4 | **見る所は論文層の DTO から選ぶ。** クライアントが送るのは章の ID か式の ID だけで、表示ラベルはサーバが論文層から付け直す。論文層に無い ID は 422。自由文の章名は保存しない |
| RP5 | **監視にしない。** 自動で開かない・バッジや未読の印を付けない・読んだ印・進み具合を記録しない・指導者に閲覧の事実を返さない。新しい学習者の痕跡（`interest_traces` の kind）は作らない |
| RP6 | **数を出さない。** 項目の数・読んだ人数・順位を出さない。並びは指導者が書いた順だけ |
| RP7 | **行を消さない。** 退役は `status` の遷移（`active → retired`、`restore` で戻す）。DELETE ルートは無い。項目の編集は指導者が自分の下書きを書き直す操作で、`revision` の楽観ロック（衝突は 409） |
| RP8 | **共有の操作は監査する。** 作成・宛先の変更・退役・復帰を `theory_review_events`（`AUDIT_ENTITY_READING_PATH`）に記帳する。本文は載せず、宛先の語と状態だけ |

## 4. データモデル（migration 112）

`reading_paths`（1 行 = 1 本の読む順）:

| 列 | 型 | 意味 |
|---|---|---|
| `id` | UUID PK | |
| `owner_id` | UUID NOT NULL REFERENCES users(id) | 書いた指導者（AL1 により users 行は消えない。`account_lifecycle.RETAIN_TABLES` に宣言） |
| `title` / `intro` | TEXT | 題・前書き（1 段落・任意） |
| `visibility` | TEXT CHECK (private/group/public) DEFAULT private | 宛先（RP2） |
| `group_id` | UUID REFERENCES groups(id) ON DELETE SET NULL | `group` のときの宛先 |
| `items` | JSONB DEFAULT '[]' | 順序つきの列（下） |
| `status` | TEXT CHECK (active/retired) | 退役は遷移（RP7） |
| `revision` | INTEGER | 楽観ロック |
| `created_at` / `updated_at` | TIMESTAMPTZ | |

`items` の要素（正本は `backend/core/reading_paths/schema.py::normalize_items`）:

- 段: `{"kind": "heading", "text": "段 1: 基礎"}`
- 論文: `{"kind": "paper", "document_id": "<uuid>", "why": "…", "look_at": {"kind": "section"|"equation", "section_id": "…", "equation_id": "…", "label": "…"} | null, "questions": ["…"], "direction": "…"}`

上限: 項目 40・問い 3・題 120 字・なぜ読むか 300 字・問い 300 字・探す方向 120 字・前書き 1,000 字。
シードなし・DELETE なし。

## 5. API

指導者（`routes/reading_paths.py`・`/api/admin/reading-paths`・`_require_teacher` + `core/route_capabilities.py` に `research.work` で宣言）:

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/admin/reading-paths` | 本人が書いた読む順（退役を含む） |
| POST | `/api/admin/reading-paths` | 作成（201）。項目の論文は書き手が閲覧できるものだけ（それ以外は 422） |
| GET | `/api/admin/reading-paths/{id}` | 編集用の詳細（本人のみ・他人は 404） |
| PUT | `/api/admin/reading-paths/{id}` | 全置換（`revision` 必須・不一致は 409） |
| POST | `/api/admin/reading-paths/{id}/retire` / `/restore` | 状態遷移 |
| GET | `/api/admin/reading-paths/documents?q=` | 項目に選べる論文（書き手が閲覧できる論文・解析中も含む・状態の事実文つき） |
| GET | `/api/admin/reading-paths/documents/{document_id}/look-choices` | 見る所の選択肢（論文層の章と式。閲覧できない論文は 404） |

読み手（`routes/reading_paths.py` の `learning_router`・`/api/learning/reading-paths`・`LearnerDisplayRoute`・全ロール）:

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/learning/reading-paths` | 本人に宛てられた読む順（本人が書いたもの・所属グループ宛て・公開）。退役は出さない |
| GET | `/api/learning/reading-paths/{id}` | 読み取り用の詳細。項目ごとに `available` / `open_state`（`open` / `processing` / `failed` / `not_visible`）と事実文 |

教員・研究者も読み手のルートで同じ読み口を見る（管理側の編集ページのプレビューもこれを読む）。

## 6. 画面

- **読み手**: 学習画面のサイドバー、「🌊 論文の海」の直下に「📚 紹介された読む順」（アンカー `sidebar.reading-paths`）。
  押すとモーダルで一覧 → 1 本を開く。自動で開かない・バッジなし。題 → `CorpusSea.openDocument`（document 直付け discuss）。
  問い →「入力欄に入れる」（同じ議論を開き、入力欄に問いを入れるだけ）。見る所は章名・式の表示にとどめる（v1）。
  解析中・失敗・閲覧不可の項目は押せず理由 1 行。実装は `frontend/public/js/reading-path-view.js`（`window.ReadingPaths`）。
- **書き手**: 独立ページ `reading-paths.html`（`js/reading-path-editor.js`）。入口は作業台のトップバーの「紹介の枠」リンク
  （作業台は管理画面のヘッダから行ける）。管理画面のタブは足さない（admin.html を触らない・タブの権能宣言を増やさない）。
  `research.work` を持たない人には書く欄を出さず、読み手と同じ一覧だけを出す。プレビューは読み手の描画（`ReadingPaths.render`）を共有する。

## 7. 可視性 6 軸と痕跡

- 外部 AI: 通らない（LLM を呼ばない）。新しい data_kind は足さない — 指導者が書いた本文は「教材（course_materials）」と同じく
  宛先の範囲に見える。v1 は `disclosure_axes.py` を変えない（判断の候補 §10 に残す）。
- 痕跡: 読み手の操作は何も記録しない（RP5）。議論を開いたあとの痕跡は既存の document 直付け discuss の規約のまま。

## 8. 設計時の検査（pre-mortem）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 宛先の読み手に、閲覧できない論文の題が漏れないか | `condition-not-propagated` | 可視集合を必須引数で受け、題は `ANY(:doc_ids)` で可視集合との積だけ引く（原理 `enforce-condition-in-query-with-required-argument`）。不可視の項目の DTO を固定するテストを置く |
| 「読む順を渡した」が教材の閲覧権限の拡大にならないか | `scope-widened-silently` | 渡しても可視性は不変（RP3）。読み手のルートは可視性の正本関数を通るだけ |
| 見る所を自由文にしない・ラベルの二重管理 | `duplicate-canonical-sources` | ラベルはサーバが論文層から付け直す（RP4）。章・式の訳語表を新設しない |
| 入口を作ったが議論へつながらない | `last-mile-missing` | 題 → `CorpusSea.openDocument` を静的テストで固定。実機の操作列は未確認（§12.3） |

当たらない族: 再実行と削除（再解析で書き換わる成果を保存しない — 見る所の ID が再解析で消えたら読み時にラベルだけ残す）。

## 9. 非スコープ（v1）

若手の答えの提出（「先生に見せる」）/ 読んだ印・進み具合 / 指導者向けの集約 / AI による読む順の生成 /
arXiv の未取り込み論文を項目にすること / 見る所からグラフレビューの「論文の順」へ飛ぶ入口（グラフレビューは管理画面の中にあり、
学習画面から開く入口が無い）/ 見る所を議論の開幕で強調すること / 宛先の複数グループ / 作業台の枠からの写し。

## 10. オーナー判断の候補（推奨つき・推奨どおりに実装済み）

| # | 判断 | 推奨 |
|---|---|---|
| RP-O1 | 若手の答えの提出（「先生に見せる」）を足すか | **v2 で足す**（本人が押したときだけ・集約や順位は作らない）。提出は監視と紙一重で、宛先・撤回の宣言（可視性 6 軸）が要る |
| RP-O2 | 研究者が `public` の読む順を書けるか | **書けない**（RC-O2 と同じ。学習者全体に向ける語りは `teach`） |
| RP-O3 | 紹介の枠を可視性 6 軸の data_kind として宣言するか | **v1 は宣言しない**（学習者のデータではなく、外部 AI も通らない）。答えの提出を足すときに宣言する |

## 11. 確かめ方

- 不可視の論文の項目が題・問いを漏らさないこと（store と API の両方）/ 他人の読む順が 404 / グループ外の利用者に届かないこと /
  `public` が研究者に 422 / 学習者ルートの route class / 監査の記帳 / UI の静的契約（自動で開かない・数を出さない・題 → 議論）。

## 12. 実装記録

### 12.1 v1（2026-12-11）

- migration `backend/db/112_reading_paths.sql`（表 1 つ・冪等・シードなし・DELETE なし）。
- core `backend/core/reading_paths/`（`schema.py` = 語彙・上限・`normalize_items` / `store.py` = SQL（DELETE なし・読み手の絞りは SQL の中）/
  `projection.py` = 読み手の DTO（可視集合は必須キーワード引数）/ `look_choices.py` = 論文層 DTO → 章と式の選択肢）。FastAPI 非 import。
- route `backend/api/routes/reading_paths.py`（admin router と learning router）。main.py 直接登録。権能の宣言は
  `core/route_capabilities.py`。監査 `core/schema.py::AUDIT_ENTITY_READING_PATH`。`account_lifecycle.RETAIN_TABLES` に `reading_paths`。
- 画面: `frontend/public/js/reading-path-view.js` + `css/reading-paths.css`（学習画面）、`reading-paths.html` + `js/reading-path-editor.js`（書き手）、
  `app.js` のサイドバーの入口、`corpus-sea.js` の公開 API `openDocument(documentId, title, prefill)`、作業台のトップバーのリンク。
- マニュアル `docs/manual/student/02-student.md#reading-paths` / `docs/manual/teacher/31-teacher-reading-paths.md`。アンカー `sidebar.reading-paths`。
- テスト `backend/tests/test_reading_paths_{store,api,ui_static,migration}.py`。

### 12.2 設計から変えた点

なし。

### 12.3 確かめていない範囲

実機の画面（学習画面のサイドバーの入口・モーダル・議論の入力欄への差し込み・書き手のページ）は開いていない。論文層の DTO を
実際の論文で組んだときの見る所の選択肢は、単体テストの擬似 DTO でしか確かめていない。

### 12.4 追補 — 議論を閉じたら読む順へ戻る（2026-12-11・IK-1441）

題・問いから開いた議論を閉じると、後ろの無関係なコースの画面に出て読む順へ戻れなかった（LQG 周回 D1）。`CorpusSea.openDocument(documentId,
title, prefill, {onClose})` が閉じたときの戻り先を一度だけ呼び、`reading-path-view.js` は同じ枠を開き直す `onClose` を渡す。`index.html` の
`?v=` を上げた。テスト `test_reading_paths_ui_static.py`。確かめていない範囲: 実機の画面。pre-mortem: `context-lost-across-execution-boundary`
（開いた元の文脈が閉じる段へ渡らない）。

## 13. 読む順の注記を論文の議論に出す（2026-12-12・IK-1449）

指導者が読む順の項目に書いた「なぜ読むか」・問い・探す方向（後の研究による訂正など）は、読む順の一覧の中でしか読めなかった。論文を別の入口
（論文の海・検索）から開いた議論では見えず、AI にも渡っていなかった（LQG 周回 C3）。正本は `backend/core/reading_paths/notes.py`。

- **RP-N1**: 出すのは本人に宛てられた読む順（`store.list_readable`）の、当の論文の項目だけ。論文の閲覧権限は document 直付けの議論の
  ゲート（`can_view`）が確かめ済みであることを前提にする（注記が論文の閲覧権限を広げない = RP3）。
- **RP-N2**: 注記は指導者の文であって論文の本文ではない。開幕 DTO の区画は見出し「紹介された読む順での注記」と添え書きで出どころを示し、
  議論の system 末尾の区画は「指導者の注記によると」と出どころを言って触れるよう指示する（注記に無いことを注記として述べさせない）。
- **RP-N3**: 読み取り専用・保存しない・LLM を呼ばない・数を出さない（上限は注記 3 件・1 件 600 字・問い 3 つ）。
- 配線: document 直付けの議論の開幕 DTO に `reading_path_notes`（注記が無ければキーを足さない）/ 議論の system 末尾の区画
  （`notes.prompt_block`）/ `frontend/public/js/discuss.js` の `renderReadingPathNotesSection`。見出しと添え書きは DTO から描く（JS に書き写さない）。
- 非スコープ: コース配下の議論への表示 / 注記への若手の返信 / 注記を読んだかの記録（RP5）/ 注記の AI による要約・言い換え。
- 確かめた範囲: 単体テスト（`backend/tests/test_reading_path_notes.py`）+ 開幕 API の実応答。確かめていない範囲: AI が実際の対話で注記に触れるか。
- pre-mortem: 当たる型は `available-but-unwired`（一覧の面にだけ配線された注記が、同じ論文の議論の面と AI の文脈に届かない）。

### 追補（2026-12-12）— コース配下の議論にも渡す

議論の system 末尾の区画は、論文 1 本に直付けの議論に加えて、コース配下の議論でも**焦点の論文がちょうど 1 本に決まっているとき**に渡す（`core/focus_document.py` の解決結果をそのまま使い、範囲は広げない）。開幕画面の区画は論文 1 本に直付けの議論だけのまま（コースの開幕は複数の論文を並べるため）。実際の対話での確認は直付けの議論だけで行った。
