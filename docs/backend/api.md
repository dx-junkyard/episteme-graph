# API とルーティング

[← ドキュメント目次](../README.md)

FastAPI バックエンドのエンドポイント構成、認証・RBAC、開示範囲の制御をまとめます。
実装は `backend/api/`。

> **役割分担（正本の所在）**: 本ページは**エンドポイントの正本**（メソッド / パス / 権限 / 一行説明）。
> 画面操作の**手順の正本**は [docs/admin_operations/](../admin_operations/) 各ページ
> （materials / course / lecture_studio / atlas / doubt / library / llm_usage / interest_dashboard /
> users / system）に委ねる。手順の詳細をここに書かない。
>
> **網羅性（2026-09-03 時点）**: 起動後の `app.routes`（`backend/api/routes/` の全ルーター +
> `/healthz`。FastAPI 自動生成の `/docs` `/openapi.json` `/redoc` は除く）と本ページの一覧を
> 突合し、過不足なく一致することを確認済み（`GET
> /api/admin/documents/{id}/figures` は admin.py と figure_presentation.py の2定義が
> 1経路に収束するため1行）。**経路数は本ページに書かない**（正は起動後の `app.routes`）。
> ルーターやエンドポイントを追加したら本ページの該当節にも行を足すこと。

---

## 1. アプリ構成

| ファイル | 役割 |
|---|---|
| `backend/api/main.py` | FastAPI アプリ本体。lifespan（下記）・ルーター登録・CORS・エラーログ middleware |
| `backend/api/dependencies.py` | 認証・RBAC の依存関数（JWT 検証、ロール要求） |
| `backend/api/schemas.py` | API 固有の Pydantic リクエスト/レスポンスモデル |
| `backend/api/services.py` | 共通ビジネスロジック（バックグラウンドタスク CRUD、権限判定 `resolve_document_access` など） |
| `backend/api/routes/*.py` | 機能別ルーター（下記マウント一覧参照。`export_artifacts.py` はルーターではなく export のヘルパー） |
| `backend/api/ingest_worker.py` | 論文ディスカバリーの取り込みキュー worker（daemon スレッド。lifespan 起動・**arxiv_client を import しない**＝発見しない。migration 072） |

**lifespan（`main.py::_lifespan`）の起動時処理**: ①マイグレーション適用
（`core/migrations.py::run_migrations`。PostgreSQL 起動待ちで最大10回リトライ）→
②システム管理者アカウント `Administrator` の初期化 → ③カートリッジ／`backend/atlas_domains/` 同梱の
凍結骨格シード取込（`core.atlas_store.import_bundled_skeletons`、migration 027）→
④ビルトインスキーマ型・述語の seed（`core.schema_registry.seed_builtin_schema`）→
⑤L層ナレッジライブラリの同梱シード取込（`core.library.seed`、migration 042）→
⑥M層 LLM モデルポリシーの env → DB シード取込と `DbPolicyBackend` への差し替え（migration 061）→
⑦V層の削除猶予スイーパ起動（`core.versioning.worker`、migration 037。アカウント削除予約の
purge も同スイーパに相乗り、migration 068/069）→ ⑧論文ディスカバリーの取り込みキュー worker 起動
（`backend/api/ingest_worker.py`、migration 072。`PAPER_DISCOVERY_WORKER_ENABLED` 既定 on）→
⑨状態管理・通知基盤の遷移検知 watcher 起動（`core.status.watcher`、migration 038）→
⑩help_kb のバリデーション3種（`validate_manual` / `check_ui_anchor_mappings` /
`check_admin_ui_anchor_mappings`）→ ⑪help_kb 配信スナップショットの content-hash 監査記帳
（`core.help_kb.audit`）→ ⑫help_kb ベクトル補助層の同期（バックグラウンドスレッド、migration 058）。
③⑤〜⑫は fail-open（失敗しても起動を止めず warning ログのみ）。**④ だけは fail-open ではない** —
`seed_builtin_schema()` は①②と同じリトライループの中で例外を握らずに呼ばれるため、失敗すると
リトライののち起動中止（`sys.exit(1)`）になる（[デプロイ構成](../architecture/deployment.md) の
起動シーケンス表と同じ扱い）。

**ルーターのマウント（main.py、Tier 3-17c でフラット化）**: 全ルーターは `main.py` から直接
`app.include_router(...)` で登録される（admin.py 経由の二段ネストは廃止済み）。

- **自前 prefix で直接登録（`main.py` の登録順。本数の正は `main.py` の `include_router` 行）**: `auth`（/api/auth）/ `learning`
  （/api/learning）/ `figure_presentation`（/api/admin）/ `element_explanations`（/api/admin）/
  `admin`（/api/admin）/ `error_logs`（/api/admin/error-logs）/ `lecture`（/api/learning/lecture）/
  `groups`（prefix なし。/api/groups・/api/me をパスに直書き）/ `export`（prefix なし。
  /api/courses・/api/documents）/ `atlas.learning_router`（/api/learning/atlas）/
  `atlas.report_router`（/api/atlas）/ `atlas_view`（/api/atlas）/ `doubt.learning_router`
  （/api/learning）/ `reconstruction.learning_router`（/api/learning）/
  `discuss_observation.learning_router`（/api/learning）/ `cycle.learning_router`（/api/learning）/
  `descent.learning_router`（/api/learning）/ `library`（/api/admin/library）/ `llm_usage`
  （/api/admin/llm-usage）/ `llm_models`（/api/admin/llm-models）/ `personal_map.router`
  （/api/learning）/ `personal_map.me_router`（/api/me）/ `my_records.me_router`（/api/me）/
  `landscape.learning_router`（/api/learning）/ `paper_discovery`（/api/admin/discovery）/
  `corpus.learning_router`（/api/learning）/ `indicators`（/api/indicators）/
  `disclosure`（/api/disclosure）
- **`prefix="/api/admin"` を付けて登録される admin 系子ルーター（27本、2026-09-13 時点。正本はコードで `main.py` の登録行を数える）**:
  `lecture_studio`（パッケージ。`_shared`/`scripts`/`pipeline`/`topics` に分割、Tier 3-17a）/
  `theory_components` / `cartridges`（/cartridges）/ `revisions` / `atlas.router`（/cartridges 配下）/
  `atlas.admin_atlas_router`（/atlas）/ `atlas.binding_router`（/courses）/ `atlas_gaps`
  （/cartridges 配下）/ `atlas_vectors`（/cartridges 配下）/ `atlas_edges`（/cartridges 配下）/
  `doubt.admin_router`（/doubt）/ `admin_assistant.admin_router`（/assistant）/
  `reconstruction.admin_router` / `seminar_brief.admin_router`（/documents 配下）/
  `discuss_observation.admin_router` / `simulation_bridge.admin_router`（/simulation）/ `theory_part_names.router`（自前の `/api/admin` プレフィックス）/ `method_cards.router`（自前の `/api/admin` プレフィックス）/ `method_cards_learning.learning_router`（自前の `/api/learning` プレフィックス・`LearnerDisplayRoute`・`routes/method_cards_learning.py`）/ `attack_patterns_learning.learning_router`（自前の `/api/learning` プレフィックス・`LearnerDisplayRoute`・`routes/attack_patterns_learning.py`）/ `paper_compare.router`（自前の `/api/admin` プレフィックス）/ `knowledge_space.router`（自前の `/api/admin` プレフィックス・`routes/knowledge_space.py`）/ `knowledge_space_voice.router`（自前の `/api/admin` プレフィックス・`routes/knowledge_space_voice.py`・表示投影なし）/ `visual_explainer.router` と `visual_explainer_audio.admin_router` と `visual_explainer_video.admin_router`（自前の `/api/admin` プレフィックス・include 側では付けない）/ `course_prerequisites`（/course-builder/prerequisite-check）/
  `cartridge_shape`（/cartridges/{id}/fit。cartridge の形の宣言に対する適合事実の読み取り専用1本）/ `reference_health`（/documents/{id}/reference-health。DB live 行の参照整合の読み取り専用1本）/ `versioning` / `status`
  （/status）/ `notifications`（/notifications）/ `deliberation`（/deliberation）/ `teaching_figures` /
  `landscape.router`（/landscape）/ `admin_assistant.help_kb_router`（/help-kb）
- **例外（#496）**: `GET /api/admin/documents/{id}/figures` は admin.py にも定義が残るが、main.py が
  admin.router から当該 GET ルートを除去して `figure_presentation.py` 側のハンドラだけを配信する
  （admin.py 側は後方互換テスト用の残置）。

> `main.py` 側のコメントは 2026-08-14 に「本数はコードを数える」方式へ改訂済み
> （`doc_review_findings_2026-08-13.md` 7-2 の対応）。本ページの一覧が登録実態。

> `core/` には FastAPI を import しない方針（テスタビリティ確保）。API 固有モデルは `api/` 側に置きます。

---

## 2. 認証と RBAC

### 認証方式（`dependencies.py`）
- **JWT (HS256)**, 有効期限 24 時間。`JWT_SECRET` で署名。
- パスワードは **bcrypt**（passlib）でハッシュ。
- トークン payload: `{sub, username, email, role, exp}`。

### ロールのマッピング
| DB 上のロール | アプリ定数 | 説明 |
|---|---|---|
| `learner` | `ROLE_STUDENT` | 学生 |
| `instructor` | `ROLE_TEACHER` | 教員 |
| `admin` | `ROLE_SYSTEM_ADMIN` | システム管理者（最高権限） |

### 依存関数
- `_get_current_user()` — Bearer トークンを検証し `{id, username, email, role}` を返す（全保護エンドポイントで使用）
- `_require_teacher()` — TEACHER 以上でなければ 403
- `_require_system_admin()` — SYSTEM_ADMIN でなければ 403

権限階層は **SYSTEM_ADMIN > TEACHER > STUDENT**。詳細・開示範囲の制御は [認証・権限・開示範囲](../features/auth-visibility.md) を参照。
表中の「TEACHER」は `_require_teacher`（= TEACHER または SYSTEM_ADMIN）、
「SYSTEM_ADMIN」は `_require_system_admin` を指す。「本人のみ」は JWT の user_id で行レベルに絞ることを指す。

---

## 3. エンドポイント一覧

### 共通

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/healthz` | 公開 | ヘルスチェック |

### 認証 `/api/auth`（`routes/auth.py`）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/auth/login` | 公開 | ログイン（JWT 取得） |
| GET | `/api/auth/me` | 要ログイン | 現在のユーザー情報 |

### 学習 `/api/learning`（`routes/learning.py`）

全エンドポイントが要ログイン。ロールゲートは無く、権限は「所有 / 受講（`learning_states` 行）/
グループ共有 / 本人スコープ SQL」で決まる。RAG の中身は [RAG チャットフロー](rag-chat.md)、
学習 UI 側は [学習機能](../features/learning.md)。

#### コース CRUD・進捗・受講登録

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/learning/courses` | 要ログイン（`visibility='group'` は当該グループメンバーのみ） | コース作成（バックグラウンドでコース内容生成を起動） |
| GET | `/api/learning/courses` | 要ログイン | コース一覧（所有 + 受講中 + 公開テンプレ + グループ共有を重複排除） |
| GET | `/api/learning/courses/{cid}` | 所有者 or 受講者（純 viewer は V層発行版スナップショット） | コース詳細（マスター教材 + 個人レイヤーの分離形式） |
| GET | `/api/learning/courses/{cid}/version-notice` | 所有者 or 受講者（fail-open） | 削除予約など版ライフサイクルの一行通知（V層バナー用） |
| PUT | `/api/learning/courses/{cid}` | 所有者 or editor | コースの指定フィールドのみ部分更新 |
| DELETE | `/api/learning/courses/{cid}` | 所有者のみ | コース削除（object_group_permissions 孤児行も明示削除） |
| GET | `/api/learning/courses/{cid}/progress` | 所有者 or 受講者 | 学習進捗の計算 |
| POST | `/api/learning/courses/{cid}/enroll` | 公開テンプレ / group 可視 + メンバー / コース共有 viewer・editor | 受講登録（コースは複製せず `learning_states` に1行 INSERT。migration 011 でクローン方式は廃止済み） |

#### トピック教材・確認問題・チャット

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{cid}/topics/{tid}/material` | 所有者 or 受講者 | トピック教材（`student_material` 最優先 → content/summary → PDF チャンク） |
| POST | `/api/learning/courses/{cid}/topics/{tid}/check` | 所有者 or 受講者 | 確認問題の回答を出題の要件と並置（合否を返さない・完了も確定しない — 是正 F1。観点は全要素に1件ずつ = IK-0409） |
| POST | `/api/learning/courses/{cid}/topics/{tid}/check/self-check` | 所有者 or 受講者 | 自己確認の1タップ。`agreed` のときだけトピック完了を永続化（`disagreed` / `verdict_wrong` は記録のみ・`disagreed` は `notice` に事実文 = IK-0399） |
| POST | `/api/learning/courses/{cid}/topics/{tid}/chat` | 所有者 or 受講者 | RAG チャット（意図分類・casual モード・書き直し `replace_message_id`・tier/grounding 判定・tension/anchor 痕跡記録を内包） |
| POST | `/api/learning/courses/{cid}/topics/{tid}/chat/stream` | 所有者 or 受講者（上の `/chat` と同一ゲート） | 同じコア（`_learning_chat_core`）の SSE 版。`start`（`stance` のみ）→ `delta`（本文の部分文字列）→ `final`（`LearningChatResponse` と同値）。`LEARNING_CHAT_STREAMING_ENABLED`（既定 false）が off なら **404**。権限・422・429 は最初のバイトより前に通常の HTTP ステータスで返る。中断した往復は履歴・痕跡に残さない（quota は消費済みのまま） |
| GET | `/api/learning/client-features` | 要ログイン | クライアントが使ってよい経路の配布。`{"chat_streaming": <bool>}` の bool 1キーのみ（数値・上限・モデル名は載せない）。取得失敗時フロントは false 扱い |
| GET | `/api/learning/courses/{cid}/topics/{tid}/chat` | 本人の履歴のみ | チャット履歴取得 |
| DELETE | `/api/learning/courses/{cid}/topics/{tid}/chat` | 所有者 or 受講者（本人の行のみ） | 本人のトピック別チャット履歴を全削除 |
| DELETE | `/api/learning/courses/{cid}/topics/{tid}/chat/messages/{mid}` | 所有者 or 受講者（本人の履歴のみ） | 指定メッセージ以降の往復を truncate（派生 interest_traces は `superseded` 化。機能3） |
| GET | `/api/learning/courses/{cid}/source-chunk/{chunk_id}` | 所有者 or 受講者 **かつ chunk の document が当該コースの source** | 出典ポップアップ用のチャンク本文・数式・出典名（音声会話の教材パネルにも使用）。スコープは `list_course_source_document_ids(course_data)` を `get_chunk_passage(..., allowed_document_ids=)` の SQL 内 `ANY(...)` で強制。コース非アクセス・コース source 外・不明 chunk はすべて同一 404 |
| GET | `/api/learning/courses/{cid}/chunks/{chunk_id}/claim-refs` | 所有者 or 受講者 かつ chunk がコース教材に属する | 出典タブの台帳併記（D3-6）を claim へ拡張する読み取り。claim の id・claim_type・短い label のみ（confidence 等の数値なし）。属さない chunk は 404 |
| GET | `/api/learning/courses/{cid}/figures/{fid}/image` | 受講ゲート + 図の出所条件（下記） | 学習者向け図画像配信。**抽出図**（`document_figures`）は「受講 ∧ 図の document がコース sources ∧ コース content から参照されている」の AND、**教材図**（`course_teaching_figures`）は「受講 ∧ 図の course_id 一致 ∧ 参照されている ∧ `status='adopted'`」の AND。いずれか欠ければ 404（draft/retired は学習者に出ない） |
| GET | `/api/learning/courses/{cid}/symbols/lookup?symbol=&equation_id=&chunk_id=` | 所有者 or 受講者 かつ記号がコース sources の document 由来 | 記号の「直前の定義」（概念レジストリ §7・`core/symbol_lookup.py`）。受講ゲート → `list_course_source_document_ids` → `knowledge_symbols_live` を `document_id = ANY(:doc_ids)` で読む。**LLM 0 回・既存データのみ**。タップ位置より前にある定義のうち最も近いものを逐語で1件返し、前に無ければ後方の最初の定義を事実文付きで返す。定義が無ければ `definition_status` のラベルと「この論文には定義の記述が見つかりませんでした」。`concept_ref` は `confirmed` の識別リンクがあるときだけ（候補は出さない）。`confidence` / `stable_key` / 内部 ID は返さない |

#### 「論文と話す」（discuss、B層）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{cid}/discuss/opening` | 所有者 or 受講者 | 開幕画面（非LLM・読み取り専用）。中心命題・支持構造・別の見方・理論のバックボーン・「最も脆い一手」（主語別）・`course_focus`・教員承認済みの「議論のきっかけ」（`documents[].discussion_seeds`）を投影 |
| POST | `/api/learning/courses/{cid}/discuss/reflection` | 本人のみ | 着地画面「今日の理解を自分の言葉で」を `kind='tension'` / `status='articulated'` の痕跡として直接記録（LLM 0回・候補を経由しない。空文字は 422） |

#### コース無し論文議論（document 直付け discuss、コーパス回遊 Phase B）

正本: `docs/features/corpus_roaming_design.md` §5（CR1/CR2/CR8/CR9）。**受講ゲートを一切
経由せず、ゲートは document 可視性のみ**（`resolve_document_access(...).can_view` =
`user_can_view_document` と同一判定。閲覧不可も不在も同じ 404）。会話は既存の
`learning_chat_history` / `interest_traces` に予約センチネル
`course_id = "_doc:{document_id}"`（正本 `core/discuss/context.py`）+ `topic_id = "_discussion"`
で載せる（migration 0・新テーブルなし）。`{ref}` は `documents.id`(UUID) と
`source_path`(material_id) の両対応。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/documents/{ref}/discuss/opening` | document 閲覧権のみ | コース版と同じ `build_opening` をセンチネル + 単一 document で呼ぶ（LLM 0回）。レスポンスはコース版の DTO + `document_context: {document_id, title, context_id, topic_id, label}`。既知の縮退: `fragile_points` は `epistemic_ledger.course_id` 基準のため空／UCサイクルの `intention` は同梱しない |
| POST | `/api/learning/documents/{ref}/discuss/chat` | document 閲覧権のみ | 既存 `learning_chat` の discuss 経路のファサード（本体は共通コア `_learning_chat_core`）。body は `LearningChatRequest`（`message` 必須 / `history` / `discuss_scope` / `replace_message_id` / `message_id` / `selection_text` 等）。`intent_mode` はサーバが `discuss` に固定し、`action` / `atlas_context` / `cycle_mode` は落とす（§5.4 の縮退）。RAG は既定で当該 document のみ、`discuss_scope="all_visible"` のときだけ `list_visible_document_ids` まで。不正な `discuss_scope` は 422。レスポンスは `LearningChatResponse`（コース版と同型・`origin` は常に null） |
| GET | `/api/learning/documents/{ref}/discuss/history` | document 閲覧権のみ | センチネルキーの履歴（`LearningChatHistoryResponse`。形はコース版 `GET .../topics/{tid}/chat` と同一） |
| DELETE | `/api/learning/documents/{ref}/discuss/messages/{mid}` | document 閲覧権のみ | 指定メッセージ以降の往復を truncate（`truncate_chat_and_supersede`。派生 interest_traces は削除せず `superseded` 化 = CR8）。不明 mid は 404 |

コストは既存 `LEARNING_CHAT_MAX_CALLS_PER_DAY` に相乗り（専用上限なし）。U層 feature は
`learning:chat_discuss` を流用し、内部計測は `discuss_metric_events` の
`document_discuss_opened` / `document_discuss_turn`（サーバ側 best-effort 記録・payload 空・
学習者に数値を返さない）で分離する。痕跡の `context_label` は「論文との議論（コース外）」。

#### 問いの軌跡（interest_traces）・地図導線

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{cid}/interest-traces` | 本人のみ | 問いの軌跡一覧（`map_excluded` フラグ付き。`topic_id` で絞り込み可） |
| POST | `/api/learning/courses/{cid}/interest-traces/{tid}/resolve` | 本人のみ | 痕跡を resolved にする |
| POST | `/api/learning/courses/{cid}/interest-traces/{tid}/internalize` | 本人のみ | 「なぜ自分に重要か」を payload に保存 |
| POST | `/api/learning/courses/{cid}/atlas/path-decision` | 要ログイン（本人名義で記録） | 学習パス提案カードの選択（proceed/edit/dismiss/connect）を痕跡に記録 |
| POST | `/api/learning/traces/{trace_id}/map-exclude` | 本人の行のみ | 個人知識ネットワーク表示から除外（`payload.map_excluded` のみ。status・行は触らない） |
| POST | `/api/learning/traces/{trace_id}/map-restore` | 本人の行のみ | 表示へ戻す |

#### 違和感（tension、B層）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{cid}/tension/digest` | 本人のみ | tension 候補（confidence≥0.55・最大3件・数値は返さない）+ 遅延マイニング起動 |
| POST | `/api/learning/tension/{trace_id}/confirm` | 本人の candidate 行のみ | 候補を本人が確定（→ open / `learner_text` 付きは articulated） |
| POST | `/api/learning/tension/{trace_id}/dismiss` | 本人の candidate 行のみ | 却下（dismissed 遷移。行は保持） |
| POST | `/api/learning/tension/{trace_id}/connect` | 本人の open/articulated 行のみ + 接続先 document の閲覧可否を fail-closed 検証 | 確定済み tension をグラフ node/edge に接続（`connected_refs` に記録） |

#### 誤解メモ（misconception、是正 F5）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/learning/courses/{cid}/topics/{tid}/misconceptions/{entry_id}/review` | 本人の candidate エントリのみ（受講ゲート + 語彙外は 422） | AI が候補として記録した誤解メモへの3択（`agreed`→confirmed / `disagreed`・`verdict_wrong`→dismissed。行は保持。監査 `entity_type='misconception'`） |

#### 構造帰属型の問い（structure_anchor）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{cid}/anchors/digest` | 本人のみ | llm_candidate の帰属候補（最大3件・数値なし）+ 遅延マイニング起動 |
| POST | `/api/learning/anchors/{trace_id}/confirm` | 本人の行のみ | 帰属の確定/訂正（未生成なら segment 縮退アンカーを新規作成） |
| POST | `/api/learning/anchors/{trace_id}/dismiss` | 本人の llm_candidate 帰属のみ | `structure_anchor.status='dismissed'`（問い自体は保持） |

confirm / dismiss の応答は許可リストの射影（IK-0411, 2026-09-28）: `{ok, trace_id, status, notice,
anchor_label?, anchor_type_label?, doubt_type?, doubt_type_label?, related_assumption?: {statement}}`。
保存した `structure_anchor` の `confidence`（生の数値）・`reason`（LLM の理由文）・`anchor_id`・
`detector_version`・前提の ID は返さない（P3 / P7 / KO10）。tension の confirm / dismiss / connect も
`{ok, trace_id, status}` の許可リスト。

#### ハンズフリー音声会話・インスペクト・C層学習者向け

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/learning/voice/transcribe` | 要ログイン | multipart 音声の文字起こし（Whisper 系。10MB 上限、openai プロバイダ以外 503） |
| POST | `/api/learning/voice/speak` | 要ログイン | テキスト整形（LaTeX/markdown/出典マーカー除去）→ TTS で MP3(base64) |
| GET | `/api/learning/help/ui-anchors` | 要ログイン | 学習画面インスペクト・モードの UI 論理アンカー配信（student audience のみ・読み取り専用。ログイン時1回フェッチ想定） |
| POST | `/api/learning/help/ui-anchor-events` | 要ログイン（本人記録） | 未整備アンカーへのホバー滞留を `kind='help_usage'` 痕跡として記録（質問の逐語は積まない。30分デデュープ。G層 `manual.help_gaps_pending` に相乗り） |
| GET | `/api/learning/courses/{cid}/components/{comp_id}/explanations` | コース閲覧権限 | 承認済み（teacher_approved）説明バージョン一覧（段階ラベルのみ・数値スコアなし） |
| GET | `/api/learning/courses/{cid}/components/{comp_id}/context` | 受講ゲート + component の document がコースの document 集合に含まれる | コーススコープ component 文脈（instance / shared_part / graph）。DB UUID と agent 側 legacy ID の両方を受理。いずれか欠ければ 404 |
| GET | `/api/learning/courses/{cid}/elements/{etype}/{eid}/context` | 同上（`etype` は `claim` / `equation` のみ） | 学習者向け claim / equation 文脈。`relation_status='candidate'` を除外し confidence 等を再帰除去。要素は解決できたが投影が空のときのみ `{"available": false}` を 200 で返す |

### レクチャーモード `/api/learning/lecture`（`routes/lecture.py`）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/lecture/courses/{cid}/topics/{tid}/sequence` | 受講者（コース可視性） | レクチャーシーケンス構築（トピック教材 `core/lecture.py::lecture_uses_topic_material` 優先、無ければ PDF チャンク経路） |
| POST | `/api/learning/lecture/courses/{cid}/topics/{tid}/tts` | 受講者 | **キャッシュ済み** TTS 音声の配信のみ（未生成は 404。生成は管理側バッチ限定。`topic:{tid}` 形式はトピック音声キャッシュから） |
| GET | `/api/learning/lecture/courses/{cid}/topics/{tid}/audio-status` | 受講者 | 再生可能な音声の有無を軽量判定（レクチャーボタン活性用。生成は行わない） |
| POST | `/api/learning/lecture/courses/{cid}/topics/{tid}/interrupt` | 受講者 | レクチャー一時停止中の質問チャット（現在チャンクをコンテキストに回答） |

### 分野の地図 — 学習者向け（`routes/atlas.py` learning_router / report_router、`routes/atlas_view.py`）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/atlas/runtime-config` | 公開 | atlas-data.js のデータソース既定（api / fixture）を返す |
| GET | `/api/atlas` | 要ログイン | 地図データ一式（骨格+キャッシュ+個人層。`course`/`topic`/`focus` をサーバ側で解決。骨格なしは 404）。**optional な top-level キー `threads`**（推定の糸 = RE層 §6。`{available, skeleton_version, items[]}`。導出不能・ベクトル不在・見送り済みのみのときは**キー自体を付けない**。cosine は載せず近さは段階ラベル） |
| GET | `/api/atlas/node/{node_id}` | 要ログイン | 詳細パネル用のノード情報 |
| GET | `/api/learning/atlas/{cartridge_id}/skeleton` | 要ログイン | 学習者向け骨格（凍結・レビュー済み版のみ。draft のみの domain は 404） |
| GET | `/api/learning/atlas/cues/state` | 要ログイン | 導線の永続状態（first_login_seen。DB 不通時は seen=True の fail-closed） |
| POST | `/api/learning/atlas/cues/events` | 要ログイン | 導線イベント（shown/opened/dwell/learn_reached）の内部計測記録 |
| POST | `/api/atlas/report` | 要ログイン | 地図上からの修正報告を帰属つきで記録（教員レビューキューへ） |
| GET | `/api/atlas/reports/mine` | 本人のみ | 自分の報告一覧（`unacked=true` で未読の処理結果のみ） |
| POST | `/api/atlas/reports/{report_id}/ack` | 報告者本人 | 採用/見送り結果の既読化 |

### D層 — 学習者向け読み取り（`routes/doubt.py` learning_router、D3-6）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{cid}/ledger/{target_type}/{target_id}` | 要ログイン + コースアクセスゲート | 台帳の正直表示（検証状態ラベル・スコープ4軸・事実文のみ。記帳者 ID・疑義・生スコアは返さない。台帳なしは 404 の fail-closed） |
| GET | `/api/learning/courses/{cid}/open-assumptions` | 要ログイン + コースアクセスゲート | 未検証合意リストの閲覧（疑義者名を含めない読み取り専用版） |

### 再構成ループ — 学習者向け（`routes/reconstruction.py` learning_router、R層）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{cid}/topics/{tid}/reconstruction/next` | 受講者本人 | 次の出題を返す（expected 等の伏せフィールドは返さない） |
| POST | `/api/learning/reconstruction/{item_id}/submit` | 本人 | 応答保存 → 非LLM DIFF → verdict + 出典リビール |
| POST | `/api/learning/reconstruction/{item_id}/revise` | 本人 | 再挑戦（改訂履歴 `revision_of` でつなぐ） |
| POST | `/api/learning/reconstruction/{recon_id}/self-check` | 本人 | 自己確認（agreed / disagreed / verdict_wrong） |
| POST | `/api/learning/reconstruction/{recon_id}/descend` | 本人 | 記号葉（SymbolRegistry）への降下プローブ |

### 理解サイクル — 学習者向け（`routes/cycle.py` learning_router、UCサイクル）

全エンドポイントが本人のみ（受講ゲートは `get_accessible_course_data`）。非LLM・同期（UC8）で、
intention / 軽量アンカーは行削除せず状態遷移のみで保持する（UC6。削除 API は無い）。
監査記帳は行わない（本人専用メモ）。詳細は `docs/features/understanding_cycle_design.md`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/learning/courses/{cid}/cycle/intention` | 本人のみ | OPEN（初回動機・予想・持ち越し問いへの再回答）と LEAVE（持ち越す問いの選択）を `role` で分岐して記録。`role='revisit_answer'` のときだけ「帰り道の景色」の差分事実文（数値なし・最大3件）を `facts` に同梱（導出失敗は fail-open） |
| POST | `/api/learning/cycle/intention/{trace_id}/dismiss` | 本人の行のみ | intention 痕跡の dismiss（status 遷移のみ） |
| POST | `/api/learning/courses/{cid}/cycle/anchor` | 本人のみ | 軽量アンカー4ボタンの1タップ確定。既存 structure_anchor 経路A（`attribution_source='learner_selected'`）へ相乗りし、element → selection → chunk → segment の順に縮退 |
| GET | `/api/learning/courses/{cid}/cycle/landing-candidates` | 本人のみ | LEAVE の選択候補一覧（数値・件数を含めない。導出失敗時は空配列で縮退） |
| GET | `/api/learning/courses/{cid}/cycle/return-door` | 本人のみ | 帰還の扉（`docs/features/return_door_design.md` §2.1）。書き置き（`leave_note`）・持ち越しの問い（carryover）・最後に確定した tension を**本人の逐語のみ**で返す（AI 要約ゼロ・経過日数/件数なし）。3部品とも無ければ `{empty: true}`（導出失敗も同値へ縮退） |
| GET | `/api/learning/courses/{cid}/cycle/todays-words` | 本人のみ | 「今日のあなたの言葉」トレイ（同 §2.2）。当日にやり取りのあった学習チャットの **user ロール発話の逐語のみ**（assistant 行は返さない）。最新30件上限で超過は `truncated: true`（当日判定は行 `updated_at` の近似） |

### 個人知識ネットワーク（`routes/personal_map.py`、読み取り専用）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{cid}/personal-network` | 本人のみ | コースビュー（互換 API。`course_id` は provenance + フィルター） |
| GET | `/api/learning/courses/{cid}/personal-network/journey` | 本人のみ | コーススコープの旅（クエリ `node_id` 必須。当該コース sources 内限定 + cross_course_hint） |
| GET | `/api/me/personal-network` | 本人のみ | 正本 API（本人所有の全痕跡由来。`include_candidate_links=true` は 422 の fail-closed） |
| GET | `/api/me/personal-network/journey` | 本人のみ | コース横断の旅（クエリ `node_id` 必須。hop ごとに can_view_document で fail-closed フィルタ） |
| GET | `/api/me/personal-network/nearby` | 本人のみ | 近傍関係ビュー「いまここの周り」（クエリ `node_id` 必須 / `mode=near\|root` / `center_component_id` 任意。依存の向き + 検証状態のみ。数値なし・DB 非変更。topic 縮退痕跡は `mode:"range"` の範囲応答 — `topics[].linked_claim_ids` 経由の決定論解決で「トピックが触れる main 層ノード群」を返し、1点の中心を偽装しない。facts に広がり装置の事実文 — 共通部品の糸・晴れ間の近接・分野接続行 — が fail-soft で載る） |
| GET | `/api/me/personal-network/atlas-neighbors` | 本人のみ | 名前のある霧（クエリ `node_id` 必須。現在地の凍結骨格上の隣接概念を名前だけ返す — edge→sibling 順・最大8件・非LLM・数値なし。atlas_node_id 未解決は `available:false` + 事実文） |

> このルーターは**読み取り専用**（書き込み API を作らないことをガードレールで固定）。
> 訂正操作（map-exclude / map-restore）は `routes/learning.py` 側にある。

### 制度指標カタログ（`routes/indicators.py`、読み取り専用）

制度を観察するための集約計器の**定義だけ**を公開する（正本は
`backend/core/indicator_catalog.py`、設計は
`docs/features/indicator_governance_design.md` の IG1〜IG5）。**値は1つも返さない**ため
教員・管理者ゲートを掛けず、認証済みなら学習者も読める（IG1: 観察される側が定義を
読めなければ「全当事者に公開」にならない）。値の閲覧権限は各計器の API 側のまま。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/indicators` | 認証済み全ユーザー（`_get_current_user`） | 全計器の定義（`label` / `definition` / `purpose` / `values_audience` / `granularity` / `source` / `retention` / `k_anonymity` / `route` / `consumer` / `not_used_for` / `design_doc` / `side_effect_review`）+ 固定事実文 `note` + `k_anonymity`（`core/privacy.py` の正本値）。各項目に `readable_by_me`（呼び出し元が**値**を読める立場かの投影であって、この API の認可ではない） |
| GET | `/api/indicators/{indicator_id}` | 同上 | 1件。未知の id は 404 |

> 書き込みメソッドを作らない（カタログはコードが正本）。数値・件数・レンジを1つも
> 含まないことを `test_indicator_catalog.py` が再帰走査で固定する。
> 既存の計器レスポンス6本（llm-usage metrics / doubt metrics / discuss observation-status /
> interest-dashboard / bridge-insights / stumble-summary）にはトップレベル
> `indicator_id` を1キー追加してある（キー集合をテストで固定している経路には足さない）。

### 可視性6軸カタログ（`routes/disclosure.py`、読み取り専用）

各データ種別が「誰に見えて、どこへ送られ、いつ取り消せるか」の**宣言だけ**を公開する
（正本は `backend/core/disclosure_axes.py`、設計は
`docs/features/disclosure_axes_design.md` の DA1〜DA6）。**値は1つも返さない**ため
ロールゲートを掛けず、認証済みなら学習者も読める（DA3: 外部の AI に送っている当事者が
読めなければ告知にならない）。宛先は provider 名までで（DA2）、実行時の
`llm_provider` 設定から解決して差し込む（カタログには `{provider}` プレースホルダしか
無い）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/disclosure` | 認証済み全ユーザー（`_get_current_user`） | 6軸の宣言（`axes`）+ 全データ種別（`data_kinds`: `label` / `what` / 対話 UI に置く1行 `note` / 軸ごとの事実文 `axes` / `ai_touchpoints`（操作・送られるもの・U層 feature）/ `without_ai` / `retention` / `aggregation` / `portability` / `source` / `basis` / `design_doc`）+ `provider`（key と表示名）+ 固定事実文 `note` + `k_anonymity` |
| GET | `/api/disclosure/{data_kind}` | 同上 | 1件。未知の data_kind は 404 |

> 書き込みメソッドを作らない（カタログはコードが正本。DA5: 同意を取る層ではない）。
> `frontend/nginx.conf` に `/api/disclosure/` と `= /api/disclosure` の2 location が必須
> （欠けると SPA フォールバックが index.html を 200 で返し、事実文が黙って消える）。

### わたしの記録（`routes/my_records.py`、読み取り専用）

主権台帳v1（`docs/features/trace_registry_sovereignty_ledger_design.md` §3）。本人の
`interest_traces` 全行（kind 条件・status 条件なし — dismissed / superseded / candidate も
含む一望、P4）を系統（`core/trace_registry.py` の宣言順）でグルーピングし、各行に
公表状態の事実文を添えて返す。実体は `core/trace_ledger.py`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/me/records` | 本人のみ | 台帳 overview（系統グルーピング + status ラベル + 公表状態の事実文。新しい順・上限 500 行、超過は `truncated: true`。件数・スコアの数値フィールドなし — TR6） |
| GET | `/api/me/records/export` | 本人のみ | 持ち出し JSON ダウンロード（`Content-Disposition: attachment`。payload 全文・無加工、`user_id` キーなし、`schema_version: 1`。本人の持ち出しは監査記帳しない — 意図的） |

> このルーターは**読み取り専用**（書き込み・削除・封印メソッドを作らないことを
> `test_trace_registry_guardrails.py` で固定。TR4）。封印は v2 の専用設計書を経る。
> `{user_id}` パスパラメータは作らない — 対象は常に認証ユーザー本人。

### 人に見せる名前（`routes/my_profile.py`、本人のみ・migration 094）

`users.display_name` はログインの照合列を兼ねる（`routes/auth.py`）ので、帰属・所有者名・査読者名の
表示には使わない。人に見せる名前は本人が登録する `users.profile_name` だけで、読みの正本は
`core/account_display.py`（`display_label` — 空なら `None`、ログイン ID へフォールバックしない）。
正本は `docs/features/account_lifecycle_management_design.md` 2026-10-27 第 5 波の追補（IK-0848 / IK-1007）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/me/profile` | 本人のみ | `{profile_name, label, note, message}`。未登録なら `profile_name` は空・`label` は「名前の登録がありません」 |
| PATCH | `/api/me/profile` | 本人のみ | body `{profile_name}`（制御文字除去・空白を畳む・200 字超は 422・空文字で消す）。監査 `AUDIT_ENTITY_USER_ACCOUNT`（名前の本文は載せず登録の有無だけ） |

> `{user_id}` パスパラメータは作らない。ログイン ID・パスワード・トークン世代には触れない。

### 紹介の枠（`routes/reading_paths.py`、書き手 = research.work・読み手 = 全ロール・migration 112）

指導者が若手に「読む順・見る所・問い・探す方向」を渡す層。正本は `docs/features/reading_path_design.md`（RP1〜RP8）。
実体は `backend/core/reading_paths/`（schema / store / projection / look_choices。FastAPI 非 import）。書き手のルートは
`_require_teacher` + `core/route_capabilities.py` の `research.work` 宣言で、本人の行だけ（他人は 404）。読み手のルートは
`LearnerDisplayRoute`・`_get_current_user`（全ロール）で、本人が書いたもの・所属グループ宛て・公開の読む順を読み取り専用で返す。
閲覧できない論文の項目は題・本文を出さず「この論文は閲覧できません。」だけ（可視性は `list_research_visible_document_ids`）。
DELETE メソッドは無い。監査 `AUDIT_ENTITY_READING_PATH`（作成・宛先の変更・退役・復帰）。

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/admin/reading-paths` | 本人が書いた読む順（題・宛先・状態。項目の中身は含めない） |
| POST | `/api/admin/reading-paths` | 作成（201）。body `{title, intro, visibility, group_id, items}`。閲覧できない論文・論文層に無い見る所・グループ外・研究者の `public` は 422 |
| GET | `/api/admin/reading-paths/{id}` | 編集用の詳細（項目に論文の題と状態の事実文） |
| PUT | `/api/admin/reading-paths/{id}` | 全置換（`revision` 必須・不一致は 409） |
| POST | `/api/admin/reading-paths/{id}/retire` / `/restore` | 状態遷移 |
| GET | `/api/admin/reading-paths/documents?q=` | 項目に選べる論文（書き手が閲覧できる論文・解析中を含む） |
| GET | `/api/admin/reading-paths/documents/{document_id}/look-choices` | 見る所の選択肢（論文層の章と式・閲覧できない論文は 404） |
| GET | `/api/learning/reading-paths` | 本人に宛てられた読む順の一覧（退役は出さない・数は出さない） |
| GET | `/api/learning/reading-paths/{id}` | 読み取り用の詳細（項目ごとに `available` / `open_state` / `can_open` / 事実文） |

### 作業台（`routes/workbench.py`、全ロール・本人のみ・migration 102 / 104）

利用者が自分の枠（問い・軸・領域・概念）と部品を立て、読める論文に当てはめる層。正本は
`docs/features/workbench_design.md`（WB1〜WB8）。実体は `backend/core/workbench/`（store / fit / compare / share。
FastAPI 非 import）。依存は `_get_current_user`（**全ロール**）で、枠・部品・置き方・記録・指摘は持ち主を SQL の中で
絞り、他人の行は存在を明かさず 404。論文は `services.list_visible_document_ids` の内側だけ（WB3）。
**数（置けた・はみ出した・増減）を本人に見せるため `LearnerDisplayRoute` を付けない**（WB6 / WB-O4。
`test_display_projection_guardrails.py::EXCLUDED_ROUTE_MODULES` に理由つきで載る）。論文は題、ノードは本人が付けた
名前で返し、id は操作の宛先としてだけ返す。DELETE メソッドは無い（WB7）。

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/me/workbench/frames` | `{frames: [frame]}`（frame = `id, title, question, scope_mode, scope_document_ids, status, revision, origin, rival_of_frame_id, created_at, updated_at`） |
| POST | `/api/me/workbench/frames` | body `{title, question, scope_mode: all_visible\|selected, scope_document_ids}`（読めない論文は落とす）→ 201 + 枠の詳細（下） |
| GET | `/api/me/workbench/frames/{id}` | 枠の詳細 `{frame, scope_documents[{document_id,title}], nodes[（axis_id 付き）], axes[{axis_id\|null, label}], placements[（論文 × 軸。axis_id, axis_label 付き）], fits[直近2（method, method_label, axes[] 付き）], fit_is_stale, stale_fact, challenges[未対応]}` |
| PATCH | `/api/me/workbench/frames/{id}` | `{title?, question?, scope_mode?, scope_document_ids?, status?: active\|archived}`（範囲を変えると revision +1） |
| POST | `/api/me/workbench/frames/{id}/nodes` | `{kind: axis\|region\|concept, label, description?, parent_id?, order_index?}` → 201 `{node, frame_revision}`（revision +1） |
| PATCH | `/api/me/workbench/frames/{id}/nodes/{nid}` | `{kind?, label?, description?, parent_id?, clear_parent?, order_index?, status?: active\|retired}` → `{node, frame_revision}` |
| POST | `/api/me/workbench/frames/{id}/fit` | 当てはまりの計算（§6・LLM なし・埋め込みは `embedding:workbench_fit` 1 バッチ・`WORKBENCH_FIT_MAX_CALLS_PER_DAY`）→ `{available, facts, frame_revision, fit, previous_fit, diff{has_previous, placed_change, overflow_change, newly_placed, newly_overflow, moved[{document_id,title,from_labels,to_labels}]}}`。判定は範囲の論文が 6 本以上ならノードごとの標準化（設計書 §11.10）・論文 × 軸で置く。上限・障害は 200 + `available:false` + 事実文で、本人が置いた分だけを数える |
| PUT | `/api/me/workbench/frames/{id}/placements/{document_id}` | `{action: place\|confirm\|overflow\|reject\|release, node_id?, note?, axis_id?}` → `{placement}`（論文 × 軸で 1 行・place はノードの軸。本人の行は自動の再計算で動かない） |
| GET | `/api/me/workbench/frames/{id}/compare?other={id}` | 両者の範囲の積で並べる `{common_documents, a, b, only_a_placed, only_b_placed, both_overflow, undetermined, cross[{a_node_label, b_node_label, documents}]}` |
| PATCH | `/api/me/workbench/challenges/{id}` | `{status: addressed\|dismissed, response_note（必須）}` → `{challenge}` |
| GET | `/api/me/workbench/parts` | `{parts: [part（instances 込み）]}` |
| POST | `/api/me/workbench/parts` | `{layer, name, statement?, interface{inputs,assumptions,outputs,not_applicable}?, status?: draft\|active, attack_reading?}` → 201 `{part}`。`layer=attack_reading`（攻略の読み・migration 110）は `attack_reading = {document_id, obstacle_kind, strategy_key?, strategy_name?, concession_kind?, note?}` が必須で、論文は読める論文の中だけ（それ以外は 422 事実文）。語彙外の妨げは `other`・凍結版の無い攻略の型のキーは落とす（自由記述の名前は残る）。part DTO に `attack_reading{document_id, document_title, obstacle_kind, obstacle_name, strategy_key, strategy_name, concession_kind, concession_name, note}`。攻略の読みは共有（`/share`）の対象外（409） |
| PATCH | `/api/me/workbench/parts/{id}` | 同じ欄 + `status: retired` → `{part}` |
| POST | `/api/me/workbench/parts/{id}/instances` | `{document_id, element_type, element_id?, symbol_map?, quote?, note?}` → 201 `{part, instance_id}`（読めない論文は 404・式 / 理論モジュールの ID が論文に無ければ 422）。部品の現れ方は `element_resolved` / `element_label` / `element_latex` / `element_section`（内部 ID は表示に使わない） |
| POST | `/api/me/workbench/parts/{id}/share` | 共通ライブラリの candidate エントリを作る（`manual_curation`・`created_by` = 本人・`cand\|wb\|{part_id}`）→ `{part, created, link_candidate_count, fact}`。層「式」は `entry_type='equation'`、結んだ実在の式は同一性リンクの候補（`manual_curation`）。見送られた候補・退いた部品は 409。監査 `AUDIT_ENTITY_WORKBENCH` |
| GET | `/api/me/workbench/attack-vocab` | 攻略の読みの選択肢 `{obstacle_kinds[{key,name,tell}], concession_kinds[{key,name,meaning}], strategies[{card_key,name,concession_name}]（凍結版のある攻略の型だけ・名前順）, facts}` |
| GET | `/api/me/workbench/parts/{id}/attack-compare` | 本人の攻略の読みと、教員が確定した読み取り（その論文・本人が読めるとき）の並置 `{mine, teacher: (学習者向けの筋と同じ形・predict_options なし), label, facts}`。採点しない・一致 / 不一致の欄なし・数なし。攻略の読みでない部品は 422 |
| GET | `/api/me/workbench/papers/{document_id}/elements` | 論文の式・理論モジュールの一覧 `{equations[{element_type, element_id, display_label, latex, section_title, page}], modules[], truncated, facts}`（読めない論文は 404・読み取り専用） |
| GET | `/api/me/workbench/papers/{document_id}/summary` | 中心の問い・中心命題（解析の要約）と出所の事実文 |
| POST | `/api/me/workbench/library/lookup` | `{name, statement?}` → 共通ライブラリの確定済みの項目との決定論の照合 `{matches[{entry_id, name, entry_type_label, summary, reasons, reason_labels}], facts}`（埋め込みなし） |
| GET | `/api/me/workbench/hints` | 枠を作る手がかり（名前の列挙だけ）`{papers, papers_truncated, parts[{name, layer_label}], library[{name, entry_type_label}], facts}` |
| GET | `/api/me/workbench/papers` | 本人が読める論文 `{papers: [{document_id, title, status, is_mine, created_at}]}` |
| POST | `/api/me/workbench/papers/upload` | multipart `file`（PDF / TeX .tar.gz）→ 202（既存 `_accept_material_source` と同じ応答）。全ロール・本人のみ閲覧（visibility 既定 private）・`analyze_images` は false・`WORKBENCH_UPLOAD_MAX_PER_DAY`（既定 3）超過は 429 |

| POST | `/api/me/workbench/frames/{id}/challenges` | 反例役（§7・`workbench:counterexample`・LLM 1 回・body なし）→ `{available, facts[], challenges: [{id, kind:"counterexample", detail_kind, detail_kind_label, statement, statement_body, evidence_quote, document_id, document_title, title, status, status_label, response_note, frame_revision, created_at, updated_at}], dropped: bool}`。`detail_kind` = `does_not_fit\|straddles\|axis_cannot_distinguish\|missing_region`（DB の kind は `counterexample` のまま・`statement` の頭に `〔ラベル〕`）。`evidence_quote` は渡した資料の逐語の部分文字列だけ（違えばその項目を落とし `dropped:true`）。生きたノードなし・範囲に読める論文なしは 422、`WORKBENCH_CHALLENGE_MAX_CALLS_PER_DAY`（既定 20）超過は 429（422 の検査の後・LLM の前で消費）。LLM の失敗は 200 + `available:false` + 事実文（指摘ゼロの成功とは事実文で区別） |
| POST | `/api/me/workbench/frames/{id}/rival` | 対立する枠（§7・`workbench:rival_frame`・LLM 1 回・body なし）→ `{available, facts[], rival: <GET /frames/{id} と同じ形> \| null, compare: <GET compare と同じ形（a = 元の枠・b = 対立する枠）> \| null}`。`origin='ai_rival'`・`rival_of_frame_id` = 元の枠・範囲は元の枠と同じで保存し、続けて当てはまりを計算する（`WORKBENCH_FIT_MAX_CALLS_PER_DAY` を消費）。AI の説明（どこで切り方が違うか）は `question` の後ろに「（AI による切り方の違いの説明）」で添える。範囲に読める論文なしは 422、`WORKBENCH_RIVAL_MAX_CALLS_PER_DAY`（既定 10）超過は 429。LLM の失敗・置けるノードが残らない場合は 200 + `available:false`（枠は作らない） |

対立する枠（`origin='ai_rival'`）は**読み取りとしまう操作だけ**（WB4）: ノードの追加・変更、置き方の `PUT`、`PATCH` の題・問い・範囲は
409（事実文）。`PATCH {status}` と `POST /fit`・`POST /challenges` は受け付ける。本人の枠へ写す・ノードを複製する API は無い。

### 構造の降下路（`routes/descent.py`、読み取り専用）

足場ダイヤル・楽屋の降下エンジン（`docs/features/structure_descent_design.md`。実体は
`backend/core/descent/`、非LLM・決定論）。**閲覧をサーバに記録しない**（開示履歴・使用数の
記録なし — SD1/SD5）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/courses/{course_id}/descent/ladder` | 受講者本人 | 足場ダイヤルの梯子（想起プロンプト→stage 骨格事実文→記号の定義・スコープ・表記ゆれ→出典リビール。素材が無い段は返さず、全段不成立は `available: false`。出典リビールの各手順は、凍結版の手法のカードに解決できたときだけ `method_card {card_key, level, name, mark, document_id?, step_ref?}`（`step_ref` = `{derivation_id}:{step_id}`。学習者向けカード API の `step` 引数に渡す番地で、表示投影の番地キーとして残る）） |
| GET | `/api/learning/courses/{course_id}/descent/backstage-path` | 受講者本人 | 楽屋の降下路（notation_patterns → 記号定義 → generic 説明。宣言文「ここでの質問と閲覧は集計に入りません…」同梱） |

> `element_type` は `equation` / `component` / `claim` のみ（他は 422）。書き込みメソッドなし。
> 楽屋からの質問は既存 learning_chat の `backstage: true` フラグで送られ、痕跡 kind
> `backstage_question`（教員集約・digest・わたしの地図から除外）になる。

### グループ `/api/groups`・`/api/me`（`routes/groups.py`）

グループ内ロールは `admin`（作成者ほか）/ `member`。下表の「グループ admin」はグループ内ロールを指し、アプリロールとは別。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/groups` | 要ログイン | グループ作成（作成者がグループ admin になる） |
| GET | `/api/groups` | 要ログイン | 自分が所属するグループ一覧 |
| GET | `/api/groups/{gid}` | グループ member | グループ詳細（招待コードは admin のみ表示） |
| PUT | `/api/groups/{gid}` | グループ admin | 名前・説明の更新 |
| DELETE | `/api/groups/{gid}` | グループ admin | グループ削除（members / invitations は CASCADE） |
| POST | `/api/groups/{gid}/invite-code/rotate` | グループ admin | 招待コードの再発行 |
| POST | `/api/groups/{gid}/members` | グループ admin | ユーザーを直接招待（username / email 指定） |
| DELETE | `/api/groups/{gid}/members/{uid}` | admin または本人 | 退会/除名（非 admin は自分自身のみ） |
| POST | `/api/groups/join-by-code` | 要ログイン | 招待コードで参加 |
| GET | `/api/groups/{gid}/invitations` | グループ admin | グループの招待一覧 |
| GET | `/api/me/invitations` | 本人 | 自分宛ての pending 招待一覧 |
| POST | `/api/me/invitations/{inv}/accept` | 本人 | 招待を承諾 |
| POST | `/api/me/invitations/{inv}/decline` | 本人 | 招待を辞退 |

---

### 管理 `/api/admin`（`routes/admin.py`）

教材・コース・スキーマ・ユーザー管理の中核ルーター（エンドポイント数の正は `routes/admin.py` の
デコレータ行）。
手順の正本: [admin_operations/materials.md](../admin_operations/materials.md) /
[admin_operations/course.md](../admin_operations/course.md) /
[admin_operations/users.md](../admin_operations/users.md)（グループ管理） /
[admin_operations/students.md](../admin_operations/students.md) /
[admin_operations/teachers.md](../admin_operations/teachers.md) /
[admin_operations/system.md](../admin_operations/system.md)。

#### 教材管理・タスク

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/materials/upload` | TEACHER | PDF/TeX を MinIO へ保存しバックグラウンドで解析パイプライン起動、task_id を即時返却（`analyze_images` で装置図解析をオプトイン） |
| POST | `/api/admin/documents/{id}/reanalyze` | TEACHER + document 編集権（所有者 / document editor / SYSTEM_ADMIN） | 保存済み PDF を Agent パイプラインで再解析（`analyze_images` 未指定時は前回 run の options を継承）。認可は MinIO 取得・background task 起動より前。閲覧のみ（public / viewer / コース経由）と不明 ID は同一 404 |
| GET | `/api/admin/materials` | TEACHER（自分 + public + group/document 共有 + コース参照） | 教材一覧（status は projector 正本。`?include=summary` でサマリ付加） |
| GET | `/api/admin/materials/{id}` | TEACHER（一覧と同じポリシー） | 教材詳細（ナレッジグラフ含む） |
| GET | `/api/admin/materials/{id}/pdf` | TEACHER（閲覧権） | 教材 PDF を MinIO からプロキシ配信 |
| PUT | `/api/admin/materials/{id}/pdf` | TEACHER + document 編集権（所有者 / document editor / SYSTEM_ADMIN） | PDF の再登録（テキスト類似度 <0.3 は 409。欠落ページ情報を推定補完）。認可はファイル読取・PDF パース・MinIO upload より前。閲覧のみ（public / viewer / コース経由）と不明 material は同一 404 |
| PUT | `/api/admin/materials/{id}/visibility` | 教材所有者のみ | 開示範囲（public/group/private）を更新 |
| DELETE | `/api/admin/materials/{id}` | 教材所有者 + `confirm_name` 一致必須 | 教材削除（参照コース・チャンク・W層孤児行も削除、V層 teardown 通知） |
| GET | `/api/admin/tasks/{task_id}` | TEACHER | バックグラウンドタスクのステータス（ポーリング用） |

#### URL 指定による教材取得（migration 070）

教員が論文 URL（PDF / TeX `.tar.gz`）を指定するとサーバが取得し、**既存のアップロード
パイプラインへそのまま流す**（`_accept_material_source` に合流。新しい教材種別・新しい
ポーリングを作らない）。SSRF ガードと形式判定の正本は `core/url_fetch.py`
（ドット境界のドメイン照合・`getaddrinfo` の全アドレス検査・リダイレクト各ホップ再検証・
実バイトのマジックによる形式判定・100MB / 60秒上限）。**許可リストの初期状態は空 = 機能無効**で、
照合はサーバ側で強制する（UI の無効化は補助）。エラーの `detail` に解決した IP 等の内部情報を
載せない。監査 `entity_type='url_fetch_domain'`。詳細は
`docs/features/url_material_upload_design.md`（UF1〜UF6）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/materials/upload-from-url` | TEACHER | URL から取得して教材として受理（202・レスポンスは `materials/upload` と同形）。取得はリクエスト内同期。許可ドメイン未設定 / 非許可ドメイン / 私設アドレス / 非対応形式は 422、サイズ超過は 413、取得失敗は 502 |
| GET | `/api/admin/url-fetch-domains` | TEACHER | 取得先ドメインの許可リスト（教員も「どのドメインなら使えるか」を知る必要があるため参照は TEACHER 以上） |
| POST | `/api/admin/url-fetch-domains` | SYSTEM_ADMIN | 許可ドメインの登録（201・冪等。形式不正は 422） |
| DELETE | `/api/admin/url-fetch-domains/{domain}` | SYSTEM_ADMIN | 許可ドメインの解除（未登録は 404） |

#### コースビルダー

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/course-builder/chat` | TEACHER | 選択教材の theory_components 等を注入して AI とコース設計対話、course_draft JSON を抽出 |
| POST | `/api/admin/course-builder/sessions` | TEACHER | セッション新規作成 |
| GET | `/api/admin/course-builder/sessions` | TEACHER（本人のみ） | セッション一覧（更新日時降順） |
| GET | `/api/admin/course-builder/sessions/{sid}` | TEACHER（本人のみ） | セッション詳細（チャット履歴・course_draft） |
| PUT | `/api/admin/course-builder/sessions/{sid}` | TEACHER（本人のみ） | タイトル・履歴・draft・status の更新 |

#### コース管理・公開・グループ共有

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/courses` | TEACHER（所有 + group 共有 editor/viewer） | 管理可能なコース一覧（role・公開状態・atlas binding 状況付き） |
| GET | `/api/admin/courses/{cid}/draft-format` | 所有者 or editor | 登録済みコースを course_draft 形式へ変換（ビルダー再インポート用） |
| PUT | `/api/admin/courses/{cid}/visibility` | コース所有者のみ | 開示範囲更新（`is_published` を実態と同期） |
| DELETE | `/api/admin/courses/{cid}` | 所有者 or editor + `confirm_name` 一致必須 | コース削除（チャット履歴・group 権限行も明示削除、V層 teardown 通知） |
| GET | `/api/admin/courses/{cid}/unanswered-queries` | TEACHER + コース編集権（所有者 / course editor / SYSTEM_ADMIN） | コースの RAG 未回答クエリ（最大200件・学生表示名を含む）。認可は SQL 実行より前。権限なし・不明コースは空配列ではなく同一 404 |
| GET | `/api/admin/courses/{cid}/groups` | 閲覧可能な者 | コースのグループ権限一覧 |
| POST | `/api/admin/courses/{cid}/groups` | コース所有者のみ | グループ権限（viewer/editor）の付与・更新 |
| DELETE | `/api/admin/courses/{cid}/groups/{gid}` | コース所有者のみ | グループ権限の削除 |

#### ドキュメント × グループ共有（パイプライン成果共有、migration 044）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/documents/{id}/groups` | 閲覧可能な者 | ドキュメントのグループ共有設定一覧 |
| POST | `/api/admin/documents/{id}/groups` | ドキュメント所有者のみ | 解析成果のグループ共有（viewer/editor。`document_share` 監査記録） |
| DELETE | `/api/admin/documents/{id}/groups/{gid}` | ドキュメント所有者のみ | グループ共有の解除（監査記録あり） |

#### 図画像配信（L層、migration 041）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/documents/{id}/figures/{fid}/image` | TEACHER + document 閲覧権 | 図画像本体（PNG）を MinIO `figure-images` から配信 |

※ 図の**一覧** `GET /documents/{id}/figures` は admin.py にも関数定義が残るが非配信
（main.py がルート除去。配信される正本は下記 figure_presentation 節）。

#### ユーザー管理・システム統計

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/users/student` | TEACHER | 学生（learner）アカウント作成（重複 409） |
| POST | `/api/admin/users/teacher` | SYSTEM_ADMIN | 教員（instructor）アカウント作成 |
| GET | `/api/admin/system/materials-stats` | SYSTEM_ADMIN | 全コースのパイプライン進捗・受講者数・チャット数 |

#### アカウントライフサイクル（migration 068 / 069）

一覧・停止/再開・パスワードリセット・削除（移管 → 墓標化 → 選択的 purge）・利用実績照会の層。
**`users` 行を物理 DELETE しない**（削除 = `status` 遷移 + 匿名化墓標 + 明示 purge。AL1）。
失効はトークン世代（JWT の `gen` クレーム）で行い、停止・リセット API は
`core/account_status.py::invalidate()` を必ず呼ぶ。停止の効果は**認証拒否のみ**で
所有権・共有・受講は不変（AL2）。対象が教員・管理者なら SYSTEM_ADMIN を要求し
（`_require_role_for_target`、TEACHER は 403）、自分自身と bootstrap `Administrator` への
停止・削除予約は 422（AL10）。不在・不正 id はすべて同一 404（存在を教えない）。
平文パスワード・ハッシュを監査 / ログ / `auth_events` に入れない（AL4）。
監査 `entity_type='user_account'`。詳細は
`docs/features/account_lifecycle_management_design.md`（AL1〜AL10）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/users` | TEACHER（`role` は learner に強制固定の fail-closed）/ SYSTEM_ADMIN は全ロール | アカウント一覧（`role` / `status` / `q` / `limit` / `offset`。語彙外の `role` / `status` は 422） |
| POST | `/api/admin/users/{uid}/suspend` | TEACHER（対象が学生のとき）/ 教員・管理者への操作は SYSTEM_ADMIN | 停止（active → suspended。`reason` 必須＝空は 422、active 以外は 422） |
| POST | `/api/admin/users/{uid}/restore` | 同上 | 停止の解除（suspended → active）。`pending_deletion` の解除はここではなく削除予約の取消 API |
| POST | `/api/admin/users/{uid}/password-reset` | SYSTEM_ADMIN（**対象ロールを問わない**） | パスワード再設定 + トークン世代 ++ で発行済みトークンを即時失効。自分自身に実行した場合は `self_reset` を返す |
| GET | `/api/admin/users/{uid}/activity` | SYSTEM_ADMIN | 個票（`auth_events` の時系列 + LLM 利用サマリ。`limit` / `before` でページング）。学習評価に使わない（AL7） |
| POST | `/api/admin/users/{uid}/deletion` | SYSTEM_ADMIN | 削除予約（**停止済みが前提**。suspended → pending_deletion + `purge_after`。`grace_days` 既定14日・範囲外は 422）。期限後に V層スイーパが purge |
| DELETE | `/api/admin/users/{uid}/deletion` | SYSTEM_ADMIN | 削除予約の取消（pending_deletion → suspended。予約中でなければ 422） |
| POST | `/api/admin/users/{uid}/transfer-ownership` | SYSTEM_ADMIN | 所有物（教材 / コース / グループ）の後任への移管。移管先は教員・管理者かつ利用中で、対象本人は不可（いずれも 422）。受講状態・共有・V層の版はそのまま生きる |

#### スキーマ進化（[動的スキーマ進化](../pipeline/schema-evolution.md)）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/schema/types` | TEACHER | 登録済み OntologyType 一覧 |
| POST | `/api/admin/schema/types` | TEACHER | OntologyType 追加 |
| GET | `/api/admin/schema/predicates` | TEACHER | 登録済み CorePredicate 一覧 |
| POST | `/api/admin/schema/predicates` | TEACHER | CorePredicate 追加 |
| GET | `/api/admin/schema-proposals` | TEACHER | スキーマ拡張提案一覧（`?status=` フィルタ可） |
| POST | `/api/admin/schema-proposals/analyze` | TEACHER | 未回答クエリの LLM 分析 → 提案生成 |
| POST | `/api/admin/schema-proposals/{pid}/simulate` | TEACHER | Shadow Testing（Target/Similar/Control への試験適用と差分） |
| PUT | `/api/admin/schema-proposals/{pid}/approve` | TEACHER | 提案承認 → Type/Predicate 登録 + 再抽出ジョブのエンキュー |
| PUT | `/api/admin/schema-proposals/{pid}/approve-with-scope` | TEACHER | スコープ付き承認（full / canary=指定コースのみ） |
| PUT | `/api/admin/schema-proposals/{pid}/reject` | TEACHER | 提案却下 |
| GET | `/api/admin/reextraction-jobs` | TEACHER | 再抽出ジョブ一覧 |

#### 教員向け集約ダッシュボード（B層 / 個人知識ネットワーク Phase B）

手順の正本: [admin_operations/interest_dashboard.md](../admin_operations/interest_dashboard.md)。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/interest-dashboard` | TEACHER | interest_traces の集団集計（件数・比率・関与人数のみ。個人特定情報なし） |
| GET | `/api/admin/courses/{cid}/bridge-insights` | TEACHER + コース編集権（所有者 / course editor / SYSTEM_ADMIN） | 学習者が connect した橋候補の k-匿名集約（k=3・人数レンジ表示）。認可は `aggregate_bridge_candidates()` より前（権限のない教員へ集約の存在・空非空を開示しない）。権限なし・不明コースは同一 404 |
| GET | `/api/admin/courses/{cid}/anchor-insights` | TEACHER + コース編集権（所有者 / course editor / SYSTEM_ADMIN） | 構造帰属型の問いの k-匿名集約（`core/structure_anchor/insights.py`）。theory stage 別 anchor_type × doubt_type のセル（k=3・n<3 非表示・`count_range` のみ）。対象は `attribution_source ∈ (learner_selected, confirmed)` かつ `structure_anchor.status<>'dismissed'` かつ行 `status<>'superseded'`。全セルが k 未満なら `{"cells": [], "suppressed": true}`。認可はセッション取得より前・権限なし/不明コースは同一 404。読み取り専用・監査なし・LLM 0 回（**UI 未配線**） |

### 図の表示分類 `/api/admin`（`routes/figure_presentation.py`、#496）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/documents/{id}/figures` | TEACHER + document 閲覧権 | 図一覧 + 分類（機能構成図/データグラフ/解説画像）・装置候補・bbox・`viewer_is_owner` を返す（admin.py の旧ハンドラを置換） |
| PATCH | `/api/admin/documents/{id}/figures/{fid}/presentation-mode` | TEACHER + document 編集権 | 教員による表示モード上書き（`null` で解除し提案値に復帰。監査記録あり） |
| POST | `/api/admin/documents/{id}/figures/{fid}/reanalyze` | TEACHER + document 編集権 | 教員指示付き図再解析（`hint_text` / `focus_bbox`。AI 候補生成のみで自動確定しない） |

### 要素説明のレビュー `/api/admin`（`routes/element_explanations.py`、migration 056/062）

パイプライン（ContextualExplanationAgent / DiscussOpeningAgent 等）が書く `candidate` を教員が
確認・承認・却下・編集するためのルーター。全エンドポイント TEACHER + document の
閲覧（GET）/ 編集（承認・却下・編集）権。**DELETE endpoint は作らない**（P4。本文編集は旧行を
`superseded` に遷移させて新 revision 行を作る）。詳細は
`docs/features/hierarchical_context_explanation_design.md` §5.2 /
`docs/features/discuss_opening_authoring_design.md` §7.1。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/documents/{id}/element-explanations` | TEACHER + document 閲覧権 | document 内の説明一覧（レビューキューの供給元。`element_type` / `status` / `kind` / `role` で絞り込み可）。開幕素材（`element_type='document'` / `role='discussion_seed'`）には鮮度 `stale` / `stale_notice` を付ける（approved も対象。自動で非承認へは落とさない） |
| POST | `/api/admin/element-explanations/{eid}/approve` | TEACHER + document 編集権 | `candidate → approved`（監査記録あり） |
| POST | `/api/admin/element-explanations/{eid}/dismiss` | TEACHER + document 編集権 | `candidate → dismissed`（行は保持） |
| POST | `/api/admin/documents/{id}/element-explanations/bulk-review` | TEACHER + document 編集権 | 一括承認 / 一括却下（`action` は `approve` / `dismiss`、それ以外は 422）。1回あたり最大200件、遷移できなかった行は `skipped` に理由付きで返す部分成功セマンティクス |
| PATCH | `/api/admin/element-explanations/{eid}` | TEACHER + document 編集権 | 本文編集（旧行を `superseded` に遷移させ新 revision 行を作る。履歴保持） |

### エラーログ（`routes/error_logs.py`）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/error-logs` | SYSTEM_ADMIN | 直近ログ一覧（keyword / minutes / limit / include_info で絞り込み。5xx は middleware が記録） |

### 原稿スタジオ（`routes/lecture_studio/` パッケージ、Tier 3-17a）

`scripts.py` / `pipeline.py` / `topics.py` の3ルーター（いずれも自前 prefix なし）を `__init__.py` が束ね、
`/api/admin` にマウント。全エンドポイント TEACHER。コース単位の追加ゲートは
`get_viewable_course_data`（閲覧）/ `get_editable_course_data`（所有者 + editor グループ）。
手順の正本: [admin_operations/lecture_studio.md](../admin_operations/lecture_studio.md)。

#### scripts.py — 設定・原稿生成・音声生成

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/courses/{cid}/lecture-studio/settings` | TEACHER + コース閲覧 | コース単位設定（口調ペルソナ + 読み上げ言語）の取得 |
| PUT | `/api/admin/courses/{cid}/lecture-studio/settings` | TEACHER + コース編集 | 設定保存（変更時は原稿再生成フラグ。language 省略は変更しない） |
| POST | `/api/admin/courses/{cid}/lecture-scripts/generate` | TEACHER + コース編集 | 全チャンクの display/spoken_text・数式を非同期一括生成（202。`auto_audio` で音声チェーン可。チャンク0件は 422） |
| GET | `/api/admin/courses/{cid}/lecture-scripts` | TEACHER + コース閲覧 | チャンク原稿一覧（スライド数・音声準備状況付き） |
| POST | `/api/admin/lecture-studio/preview-split` | TEACHER | スライド分割プレビュー（配信側と同一の `core/lecture.py::split_slides`。DB 非変更）。応答の各 slide に WMレンズ（`core/lecture_wm.py`、教員支援 Phase 4 §3.2）の相互作用性段階 `wm: {level, level_label, fact, degraded?}` を相乗り — 最低段のスライドには wm キー自体を付けず、optional `document_id` 省略時は textual 照合へ縮退（degraded） |
| PUT | `/api/admin/chunks/{chunk_id}/lecture-script` | TEACHER | 教員編集の原稿・数式を保存し当該チャンクの音声キャッシュを無効化 |
| POST | `/api/admin/chunks/{chunk_id}/lecture-script/rewrite` | TEACHER | 教員指示に基づく LLM 原稿書き換え |
| POST | `/api/admin/courses/{cid}/lecture-audio/generate` | TEACHER + コース編集 | スライド単位 TTS 音声の非同期一括生成（202。空 spoken_text ありは 422、言語切替チェーン時は免除） |
| GET | `/api/admin/chunks/{chunk_id}/lecture-audio` | TEACHER | スライド単位音声の試聴配信（キャッシュのみ・未生成 404） |

#### pipeline.py — Agent Pipeline・再解析・コース内容生成

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/courses/{cid}/structure/reanalyze` | TEACHER + コース編集 | 既存チャンク維持のまま構造 DSL/変数を非同期再解析（進行中 409） |
| POST | `/api/admin/courses/{cid}/document-pipeline/run` | TEACHER + コース編集 | コース配下全教材の Agent Pipeline 起動（target_stage/start_stage 指定可） |
| GET | `/api/admin/materials/{mid}/document-pipeline/status` | TEACHER + アップロード者本人 or SYSTEM_ADMIN | 教材単位のパイプライン実行状態（stage 別・縮退情報・進行中タスク） |
| POST | `/api/admin/materials/{mid}/document-pipeline/run` | TEACHER + アップロード者本人 or SYSTEM_ADMIN | 教材単位の Agent Pipeline 起動（stage 単独再実行可。進行中 409） |
| POST | `/api/admin/courses/{cid}/course-content/generate` | TEACHER + コース編集 | パイプライン成果物からコース内容（章・トピック）を非同期再生成 |
| GET | `/api/admin/courses/{cid}/tasks/active` | TEACHER + コース閲覧 | 進行中バックグラウンドタスク最新1件（ポーリング再開用） |

#### topics.py — 章・トピック構造・授業用ドラフト

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/courses/{cid}/lecture-studio/course-structure` | TEACHER + コース閲覧 | 章・トピック構造（原稿/音声生成ステータス集計付き） |
| PUT | `/api/admin/courses/{cid}/lecture-studio/course-topics/{tid}` | TEACHER + コース所有者本人 or SYSTEM_ADMIN | トピックの授業用ドラフト（教材・読み上げ原稿・確認問題）保存 + トピック音声キャッシュ無効化 |
| POST | `/api/admin/courses/{cid}/lecture-studio/course-topics/{tid}/draft/rewrite` | TEACHER + コース閲覧 | LLM によるドラフト案生成（保存は別 PUT。DB 非変更） |
| GET | `/api/admin/courses/{cid}/lecture-studio/document-structure` | TEACHER + コース閲覧 | コース教材の文書構造（Agent 復元構造優先） |
| GET | `/api/admin/courses/{cid}/lecture-studio/components` | TEACHER + コース閲覧 | 理論コンポーネント一覧・依存グラフ・解析ステータスの集約 |

### 教材図スタジオ（`routes/teaching_figures.py`、migration 063）

AI 対話で説明図（SVG）を作り、既存の `![[figure:id]]` 記法で教材へ埋め込む層。全エンドポイント
TEACHER で、**書き込み系はコース所有者 / SYSTEM_ADMIN のみ**（`course_data_for_owner`。editor 共有教員は
403）、**読み取り系は editor 共有教員にも開く**（`_course_data_for_studio_editable`）。保存の唯一の入口は
`core/teaching_figures/sanitizer.py`（外部参照 / script / foreignObject / image / on* を拒否 = 422）。
行削除 API は無い（`draft` / `adopted` / `retired` の状態遷移のみ）。詳細は
`docs/features/teaching_figure_studio_design.md`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/courses/{cid}/figure-studio/turn` | TEACHER + コース所有者 | 図（SVG）を生成・修正する1ターン（DB 非変更）。LLM 失敗・サニタイズ失敗は 500 にせず `degraded=true` の 200 で返し、プレビューは前回版を保つ |
| POST | `/api/admin/courses/{cid}/teaching-figures` | TEACHER + コース所有者 | SVG をサニタイズして保存（拒否は 422）。`adopt=true` なら §7.1b の採用まで実行（本文挿入 + `topic.linked_figure_ids` / `evidence_links` 登録）。MinIO 配信スナップショットの失敗は `image_snapshot_failed: true` で正直に返す |
| PATCH | `/api/admin/courses/{cid}/teaching-figures/{fid}` | TEACHER + コース所有者 | 図の修正・状態遷移。`svg_source` 差し替えは再サニタイズ + 旧版を `revisions` に append、`draft → adopted` はトピック側登録も実行、`adopted → retired` はトピック側登録を**削除しない**（生 UUID 露出を防ぐ）。`register_topic_id` で別トピックへの参照登録のみも可（冪等） |
| GET | `/api/admin/courses/{cid}/teaching-figures` | TEACHER + コース編集権（editor 共有可） | コースの生成図一覧（draft を含む。挿入タブ・ストック表示用） |
| GET | `/api/admin/courses/{cid}/teaching-figures/{fid}/image` | TEACHER + コース編集権（editor 共有可） | 教員向け図画像配信（draft も見える）。正本は DB の `svg_source` で、MinIO 取得失敗時も DB の SVG で配信。SVG は `nosniff` + CSP sandbox 付き |
| POST | `/api/admin/courses/{cid}/topics/{tid}/figure-suggestions/generate` | TEACHER + コース所有者 | 「図で補うとよい箇所」候補の生成（単発 LLM・candidate のみ）。学習者信号は k-匿名集約のレンジ・段階ラベルのみを LLM に渡す |
| GET | `/api/admin/courses/{cid}/topics/{tid}/figure-suggestions` | TEACHER + コース編集権（editor 共有可） | candidate + accepted の提案一覧（段階ラベルのみ） |
| POST | `/api/admin/courses/{cid}/figure-suggestions/{sid}/accept` | TEACHER + コース所有者 | 提案を採択済みにする（行削除しない） |
| POST | `/api/admin/courses/{cid}/figure-suggestions/{sid}/dismiss` | TEACHER + コース所有者 | 提案を却下（`dismissed` 遷移で保持） |

### 理論コンポーネント + 承認・共有レイヤー（`routes/theory_components.py`、C層）

全エンドポイント TEACHER。document 単位は `_ensure_document_viewable/editable`
（所有者 / public / group 共有 / document 共有 / 閲覧可コース経由。SYSTEM_ADMIN は無条件）、
コース単位は course の閲覧/編集ゲート。詳細は [承認・共有レイヤー](../features/endorsement-sharing.md)。

#### A層成果の閲覧（structure / claims / component-graph）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/documents/{id}/structure` | TEACHER + document 閲覧権 | チャンクからセクション構造を構築して返す |
| GET | `/api/admin/documents/{id}/chunks/{chunk_id}/claims` | TEACHER + document 閲覧権 | チャンク単位の theory_claims（0件ならドキュメント全体にフォールバック） |
| GET | `/api/admin/documents/{id}/sections/{sid}/components` | TEACHER + document 閲覧権 | セクション単位の theory_components（0件ならドキュメント全体にフォールバック） |
| GET | `/api/admin/documents/{id}/component-graph` | TEACHER + document 閲覧権 | 保存済み TheoryOperationGraph の正規化返却（無ければ決定論的に構築） |
| GET | `/api/admin/documents/{id}/paper-layer` | TEACHER + document 閲覧権 | 理論操作グラフの論文層（フレーム→論文 / 論文→フレーム / 被覆）の読み時射影。LLM 0回・保存なし |
| GET | `/api/admin/documents/{id}/theory-modules` | TEACHER + document 閲覧権 | 理論モジュール（式の操作に「接点の狭さ」で境目を入れた外枠・内側のモジュール・共有の基礎・結果の吸い込み口・主張の並びの目印）の読み時導出。LLM 0回・保存なし。導出できない教材は `available:false` + 事実文で 200。手法の型の読み取り（migration 105）を表示にだけ反映する（`members[].kind_reading` / `members[].method_card.reading` / 確定で族が変わったときの `members[].analysis_family` / `modules[].primary_mark` / トップ `kind_legend`。 手法のカード §22.5（名前のある手法）: `members[].method_link`（`{id, status, status_label, name, origin_label, quote}` か null）と、結び付けがあれば `members[].method_card` が名前のある手法を指す（`level: "named"`・`link: confirmed|candidate`・印は親の型の印・族は変えない）。確定した読み取りだけが族を変える・保存行と指紋には渡さない — [手法のカード](../features/method_cards_design.md) §21.4）。正本は [理論モジュール層](../features/theory_module_layer_design.md) |
| GET | `/api/admin/documents/{id}/theory-modules/related` | TEACHER + document 閲覧権 | 保存済みの外枠モジュールごとに、構造の指紋（工程の型と受け渡す式の形）が完全一致するモジュールを持つ**閲覧できる**論文のタイトルを列挙。閲覧できない論文にもある事実は `hidden`（真偽値）と事実文だけ・件数と指紋は返さない・教員が見送った組は出さない。LLM 0回・書き込みなし。保存行が無い / 規則の版が違うときは `available:false` + 事実文。正本は [理論モジュール層](../features/theory_module_layer_design.md) §13.7 |
| POST | `/api/admin/documents/{id}/theory-modules/names/propose` | TEACHER + document 編集権 | 部品（外枠・内側のまとまり・母線・結果の吸い込み口）の短い名前の候補を作る（`routes/theory_part_names.py`・body `{model?, language?}`・日次上限 `THEORY_PART_NAMES_MAX_CALLS_PER_DAY`・素材が無ければ AI を呼ばず 200 + 事実文・LLM 失敗も 200 + 事実文）。応答 `{status, created[{id,part_key,part_kind,name,status,origin}], skipped_facts, facts, dropped}`。倒すのは候補だけ（確定・見送り済みは保持）。正本は [理論の構成図](../features/theory_architecture_diagram_design.md) §12 |
| GET | `/api/admin/documents/{a}/compare/{b}` | TEACHER + 両 document 閲覧可（不可視と不在は同じ 404） | 2 本の論文の式の形・記号・手続きを「両方にある / A だけ / B だけ」に分ける読み時導出（`routes/paper_compare.py`・保存なし・LLM 0 回）。正本は [2 本の論文を並べて比べる](../features/paper_pair_compare_design.md) |
| POST | `/api/admin/documents/{id}/theory-modules/names` | TEACHER + document 編集権 | 教員が白紙から名前を付ける（body `{part_key, name}` → 201・origin=teacher・approved） |
| PATCH | `/api/admin/theory-part-names/{name_id}` | TEACHER + 行の document の編集権（不在・権限なしは 404） | body `{action: approve\|dismiss\|rename, name?}`。rename は新しい行（teacher・approved）を作り旧行を superseded に。DELETE は無い |
| GET | `/api/admin/method-cards` | TEACHER | 手法のカードの一望（系統 → 族 → 型 → 名前のある手法。`routes/method_cards.py`・読み取り専用・LLM 0 回）。応答 `{groups: [{group, label, families: [{card_ref, kinds: [{…card_ref, named: [named_ref…]}], named: [named_ref…]}]}]}`（参照は `{card_key, level, name, mark, available}`・名前のある手法の参照は `{card_key, level: "named", name, mark（親の型の印）, parent_card_key, available, status_label}`・族を親にする名前のある手法は族の行の `named`・件数なし）。正本は [手法のカード](../features/method_cards_design.md) §20.3 |
| GET | `/api/admin/method-cards/unclear-insights` | TEACHER | 手法のカードの「まだ分からない」の k-匿名の集約（Phase 4・§9.1・MC-O2・制度指標 `method-card-unclear`・`{card_key}` のルートより前に宣言）。カード × 版の単位で人数を数え、k 未満は返さず件数はレンジだけ・取り消し済みは数えない・個人・時刻は返さない。応答 `{items: [{card_key, card_ref, name, version_no, count_range, newer_version_frozen, fact}], facts, indicator_id}`（集約の正本は `core/method_cards/unclear.py::aggregate_unclear`）。正本は [手法のカード](../features/method_cards_design.md) §9.1 |
| GET | `/api/admin/method-cards/{card_key}` | TEACHER（`document_id` + `step` を付けるときは document 閲覧権・不可視と不在は同じ 404） | カードの DTO（欄・兄弟の `contrast_line`・出所ラベル・`glossary`・`requires`。`intent` は返さない）。`step` = `{derivation_id}:{step_id}` で §6.4 の `context`（入力の式 → 出力の式・逐語根拠 2 件まで・事実文）を足す。未取込・語彙に無いキーは 404 ではなく `available:false` + 事実文。手順に型の読み取りがあれば `context.reading = {status_label, name, quote, facts}`。`named:…` のカードは `aliases`・`parent_ref`・`siblings`（`compare_with` があればそれ、無ければ同じ親の兄弟）と `appears_in = {documents: [{document_id, title}], hidden, facts}`（確定の結び付けがある教材のうち閲覧できるものだけ・件数なし）を持つ。全カードに攻略の型のライブラリの欄 `concession`（手放すものの型のキー・無ければ `""`）・`concession_name`・`serves_strategies = [{card_key, name, concession_name}]`（取り込まれている攻略の型だけ・名前のある手法は親の型の `serves` を引き継ぐ・族は空）を足す。カードの確定・凍結は既存のライブラリ API | Phase 4: `prerequisites = [{name, card_ref}]`（確定済みの関係 `requires` の 1 段・先がカードなら参照・下書きの名前）|
| POST | `/api/admin/documents/{id}/method-kinds/propose` | TEACHER + document 編集権 | 式の手順の手法の型の読み取り（AI・候補で保存。`routes/method_cards.py`・body `{model?}`・日次上限 `METHOD_KIND_MAX_CALLS_PER_DAY`（操作の回数）・対象が無ければ AI を呼ばず 200 + 事実文・LLM 失敗も 200 + 事実文で何も保存しない）。手順 20 件の束ごとに 1 コール・1 操作 4 コールまで。行のある手順（候補・確定・見送り）には作らない。応答 `{status, created[{id, step_ref, status, status_label, family_label, name, mark, quote, family_differs, analysis_family_label, origin_label, card_ref}], coverage{population, processed, truncated, reasons, unit}, facts, dropped}`。正本は [手法のカード](../features/method_cards_design.md) §21 |
| POST | `/api/admin/documents/{id}/method-kinds` | TEACHER + document 編集権 | 教員が手で型（または族）を付ける `{step, card_key}`（`card_key` は `family:…` / `kind:…`）。確定で入り、前の生きている読み取りは superseded。201 `{reading}` |
| PATCH | `/api/admin/method-step-kinds/{reading_id}` | TEACHER + 行の document の編集権 | `{action: approve \| dismiss}`（候補 → 確定 / 候補・確定 → 見送り）。不在・権限なしは同じ 404、判断済みは 409。DELETE ルートは無い |
| POST | `/api/admin/documents/{id}/method-names` | TEACHER + document 編集権 | 教員が手で式の手順を名前のある手法に結ぶ `{step, card_key}`（`card_key` は `named:…` だけ・取り込み済みのカードだけ・手順の実効の族と同じ族のカードだけ = 422）。同一性リンク（`instance_element_type='derivation_step'`・`manual_curation`）を作って同じ操作の中で確定する。同じ手法の候補があればそれを確定・別の手法の生きている結び付けがあれば 409・見送り / 取り消し済みの組は 409（候補に戻すのは既存の同一性リンクの API）。201 `{link{id, status, status_label, name, origin_label, quote, step_ref}, card_ref}`。判断（確定・見送り・取り消し・候補に戻す）は `/api/admin/deliberation/identity-links/{id}/…`。正本は [手法のカード](../features/method_cards_design.md) §22 |
| GET | `/api/learning/courses/{cid}/method-cards/{card_key}` | 受講（`get_accessible_course_data`） | 手法のカードの学習者向け DTO（Phase 4・MC-O1・`routes/method_cards_learning.py`・`LearnerDisplayRoute`・LLM 0 回）。**凍結版のカードだけ**（同梱カードは候補で入り凍結されていないので、教員が確定 → 凍結するまで `available:false` + 事実文 `{available:false, card_key, card_ref:null, facts}` — 画面はボタンを出さない）。キー: `available, card_key, card_ref, level, family, family_label, group, group_label, path_label, name, mark, aliases?, status_label, version_no, one_line, contrast_line, keeps, loses, use_when, breaks_when, general_form, sketch, picture, glossary, prerequisites[{name, card_ref}], siblings, parent_ref, children, facts`（兄弟・親・子・前提も凍結版を持つものだけ・`entry_id` / 攻略の型の欄 / `frozen` は返さない）。`document_id` + `step`（`{derivation_id}:{step_id}`）を付けると `context = {available, step_formulas, evidence, facts, reading?, step_card}`（document は**このコースのソースの中だけ**・それ以外は不可視と不在を区別しない 404・読み取りと結び付けは確定済みだけ・`step_card` はこの手順の凍結版のカードへの参照か null）。式と絵の仕様は `display_projection.VERBATIM_KEYS` で素通し |
| POST | `/api/learning/courses/{cid}/method-cards/{card_key}/unclear` | 受講 | 「まだ分からない」の 1 タップ（痕跡 kind `card_unclear`・payload はカードのキー・版・段だけ・自由記述なし）。201 `{ok, recorded, trace_id, fact}`。凍結版の無いカードは 404。同じカード・同じ版に有効な痕跡があればそれを返す（増やさない）。教員ロールは痕跡にしない（`recorded:false` + 事実文）。正本は [手法のカード](../features/method_cards_design.md) §9.1 |
| POST | `/api/learning/method-cards/unclear/{trace_id}/withdraw` | 本人 | 「まだ分からない」の取り消し（`dismissed` 遷移のみ・行を消さない）。他人の行・不在は同じ 404。`{ok, fact}` |
| POST | `/api/admin/documents/{id}/method-names/draft` | TEACHER + document 編集権 | 手順 1 つの名前のある手法の原案（AI・1 コール・`{step, model?}`）。順は 権限 → モデル検証 → 材料 → 日次上限 `METHOD_NAME_MAX_CALLS_PER_DAY`（AI を呼ぶ直前）→ 生成 → 保存 → 監査（`library_entry` / `method_name.draft`）。生きている結び付けのある手順は AI を呼ばず 200 + 事実文。`decision` = existing（候補のリンクだけ）/ new（候補のエントリ `mc\|named\|d-…` + 候補のリンク・同じ正規化名のカードがあればそれを使う）/ none（何も保存しない）。上限超過 429・LLM 失敗は 200 + 事実文で何も保存しない。応答 `{status: saved\|skipped\|none\|failed, decision, link\|null, card_ref\|null, facts}` |
| GET | `/api/learning/courses/{cid}/attack-patterns/{strategy_key}` | 受講（`get_accessible_course_data`） | 攻略の型のカードの学習者向け DTO（Phase 3・AK-O1・`routes/attack_patterns_learning.py`・`LearnerDisplayRoute`・LLM 0 回）。**凍結版のカードだけ**（同梱カードは候補で入り凍結されていないので、凍結されるまで `{available:false, card_key, card_ref:null, facts}`）。キー: `available, card_key, card_ref{card_key,name,concession_name}, name, status_label, version_no, obstacles[{key,name,tell}], any_obstacle, any_obstacle_name, concession, concession_name, concession_meaning, concession_varies, general_form, move_line, pays_line, tell_line, fails_when, methods[{card_key,level,name,mark}]（凍結版のある手法のカードだけ）, methods_facts, alternatives[{card_key,name,concession_name,shared_obstacles}]（凍結版だけ）, alternatives_facts, papers[{document_id,title}]（このコースの教材の中で確定した読み取りを持つ教材の題だけ）, papers_facts, facts`。`entry_id` / `frozen` / `origin` / `intent` / 閲覧できない教材の真偽は返さない |
| GET | `/api/learning/courses/{cid}/documents/{did}/attack-storyline` | 受講 + document がこのコースのソース（それ以外は不可視と不在を区別しない 404） | 論文の筋（確定した攻略の読み取りだけ）。`{available, document_id, storyline: [row], facts, label}`、確定が無ければ `{available:false, storyline:[], facts}`（区画を出させない）。`row = {ordered, stage_label, obstacle_kind, obstacle_name, obstacle_tell, obstacle_claims[{text}], concession_kind, concession_name, concession_claims[{text}], methods[{card_key,level,name,mark}], facts, strategy?{card_key,name,concession_name}, predict_options?[{card_key,name}]}`。`strategy` は攻略の型のカードに凍結版があるときだけ（無ければキー自体を付けず、トップの `facts` に「攻略の型の名前は、そのカードを教員が確認するまで表示しません。」）。`predict_options` は筋に出る凍結版の攻略の型が 2 つ以上のときだけ（名前順・正解・正誤の欄なし — 予想は保存しない）。主張の ID・stable_key・教員名・見送り・候補は返さない |
| GET | `/api/learning/documents/{ref}/attack-storyline` | document 閲覧（`resolve_document_access.can_view`・不可視と不在は同じ 404） | document 直付けの discuss 向けの同じ筋。discuss の開幕（コース版・document 直付け版）の `documents[]` には、確定した読み取りを持つ論文にだけ `attack_storyline_available: true` が付く（確定ゼロならキー自体なし・LLM 0 回のまま） |
| GET | `/api/admin/attack-patterns` | TEACHER | 攻略の表（`routes/attack_patterns.py`・読み取り専用・LLM 0 回）。応答 `{rows: [{obstacle_key, obstacle_name, obstacle_tell, strategies: [strategy_ref], used_strategies: [strategy_ref], papers: [{document_id, title}], facts}], any_obstacle: {name, strategies}, vocab: {obstacle_kinds: [{key, name, tell}], concession_kinds: [{key, name, meaning}]}, facts}`。行は妨げの型ごと（`other` を除く・語彙の順。2 軸の升には置かない）、妨げが空のカードは「どの妨げにも使われる」の段。`strategy_ref = {card_key, name, concession, concession_name, concession_varies, obstacles: [{key, name}], status_label}`。カードの無い行は事実文。`used_strategies` / `papers` は確定した攻略の読み取り（閲覧できる教材だけ）から。例の無い行は「このコーパスの中では例がありません。」、閲覧できない教材にもあるときはトップの `facts` に真偽の 1 文。数（本数・割合）を返さない。正本は [攻略の型のライブラリ](../features/attack_pattern_library_design.md) §8 / §9 |
| GET | `/api/admin/attack-patterns/compare?about=&obstacle=` | TEACHER | 同じ対象（`about` = ライブラリのエントリ ID）または同じ妨げ（`obstacle`）についての確定した攻略の読み取りを攻略の型ごとに並べる。どちらも無ければ 422。応答 `{about: {entry_id, name} | null, obstacle: {key, name} | null, groups: [{strategy: strategy_ref | null, strategy_facts, obstacles: [{key, name}], papers: [{document_id, title}]}], papers_hidden, facts}`。閲覧できる教材だけ・件数なし。`{strategy_key}` のルートより前に宣言 |
| GET | `/api/admin/attack-patterns/{strategy_key}` | TEACHER | カード 1 枚（`strategy_key` = `strategy:{slug}`）。応答 `{available, card_key, card_ref, entry_id, name, status_label, frozen, obstacles: [{key, name, tell}], any_obstacle, any_obstacle_name（妨げが空のときの段の名前 = 攻略の表の `any_obstacle.name` と同じ文字列・妨げがあれば空）, concession, concession_name, concession_meaning, concession_varies, move_line, pays_line, tell_line, fails_when, general_form, origin, methods: [{…手法のカードの参照, inherited}], methods_facts, alternatives: [{…strategy_ref, shared_obstacles}], alternatives_facts, papers: [{document_id, title}], papers_hidden, papers_facts, facts}`。`intent` は返さない。実現する手法は手法のカードの `serves` から読み時に並べる（名前のある手法は親の型の `serves` を引き継ぎ `inherited: true`）。現れる論文は確定した攻略の読み取り（閲覧できる教材の題だけ・閲覧できない教材は真偽）。未取込・形の違うキーは 404 ではなく `available:false` + 事実文 |
| GET | `/api/admin/documents/{id}/attack-readings` | TEACHER + document 閲覧権（不可視と不在は同じ 404） | 教材の攻略。応答 `{storyline: [{reading_id, ordered, stage_label, obstacle_name, strategy_name, strategy_card_key, concession_name, facts}], storyline_facts, readings: [reading], candidates: [reading], reverse_lookup: [...], reverse_lookup_label, material: {obstacle_claims: [{stable_key, text}], concession_claims, steps: [{stable_key, step_ref, operation_label, method_name}], strategies: [{card_key, name, concession_name}], obstacle_kinds, concession_kinds, truncated, facts（切り詰めたときの事実文）}, facts, can_edit（教材の編集権限。画面は false なら読み取り・確定・見送り・付け替え・手で作るを事前に無効にして理由を出す）}`。手放すものがカード由来の行は `facts` に「手放すものは攻略の型のカードのものです。」。`reading = {id, status, status_label, origin_label, obstacle_kind, obstacle_name, obstacle_tell, obstacle_claims: [{stable_key, claim_id, text}], strategy: strategy_ref | null, concession_kind, concession_name, concession_from_card, steps: [{stable_key, step_ref, operation_label, stage_key, stage_label, method}], concession_claims, about: [{entry_id, name}], stage_key, stage_label, refs_replaced, facts}`（`readings` = 確定・`candidates` = 候補）。参照は読むたびに live 行へ解決し、解決できない参照は落として「元の文は解析のやり直しで置き換わりました。」。筋は確定した読み取りを手順の理論の段階の順に、決まらないものは末尾に「順は決められません。」。逆引きの出所ラベルは必ず添える |
| POST | `/api/admin/documents/{id}/attack-readings/propose` | TEACHER + document 編集権 | AI の攻略の読み取り（`{model?}`・候補で保存）。順は 権限 → モデル検証 → 材料 → 日次上限（`ATTACK_READING_MAX_CALLS_PER_DAY`・AI を呼ぶ直前）→ 生成（1 コール + 修復 1 回まで）→ 保存 → 監査（`attack_reading`）。応答 `{status: saved \| skipped \| failed, created: [reading], coverage, facts, dropped, dropped_handles}`。上限超過は 429、LLM 失敗は 200 + 事実文。行のある読み取りは読み直さず、倒すのは候補だけ |
| POST | `/api/admin/documents/{id}/attack-readings` | TEACHER + document 編集権 | 教員が手で 1 行作る（`{obstacle_kind, obstacle_claim_keys, strategy_key?, step_keys, concession_claim_keys, concession_kind?}`・参照は当該教材の live 行の stable_key・その場で確定）。201 `{reading}`。語彙外・参照の不在・根拠ゼロは 422、同じ読み取りの確定があれば 409 |
| PATCH | `/api/admin/attack-readings/{reading_id}` | TEACHER + 行の document の編集権（不在・権限なしは同じ 404） | `{action: approve \| dismiss \| reassign, reason?, strategy_key?, obstacle_kind?, concession_kind?}`。見送りは理由必須（422）。付け替えは前の行を superseded にして確定の新しい行を入れる。状態の衝突は 409。応答 `{reading}`。DELETE なし。確定の `reason` は任意で、監査の記録にだけ残す（2026-12-04） |
| GET | （上の攻略の型の 4 本の追補） | TEACHER | 攻略の型の教員の面の追補（2026-12-04・ks_loop 第 1 周 担当 C・IK-1320〜1322）: 可視集合は `services.list_research_visible_document_ids`（論文単位で開ける論文だけ・コース経由を含めない）。`/attack-patterns` はトップに `confirmed_label` / `candidate_label`、各行に `candidate_strategies` / `candidate_papers`（確定の段に無いものだけ）。`/attack-patterns/compare` は `confirmed_label` / `candidate_groups` / `candidate_label`。`/attack-patterns/{strategy_key}` は `candidate_papers` / `candidate_papers_label`、`papers[]` と `candidate_papers[]` の各行に任意で `concessions`（読み取り自身の手放したもの）/ `methods`（使った手順の手法）。`attack-readings` の主張 `{…, source_quote?, source_quote_label?, section_id?}`（在りかから決定論で選んだ論文の逐語）。2 本の論文の比較の `attacks` は `candidates: {both, a_only, b_only, label, facts}` を足し、事実文の主語は論文の題。学習者向けの経路は確定だけのまま（AK-O1）。 |
| PATCH | `/api/admin/claims/{claim_id}` | TEACHER + document 編集権 | claim の全項目更新（review_status 遷移は監査、rejected は伝播、承認時は R層 item オーサリングを非同期起動） |
| POST | `/api/admin/claims/{claim_id}/review` | TEACHER + document 編集権 | **遷移専用**（本文フィールドを一切変更しない）。グラフ対話レビュー画面の claim 承認の実体で、フル upsert の PATCH を画面から使うと同時編集を巻き戻すため分離した。`review_status` は許可4語彙のみ（語彙外 422）、非 UUID の claim_id は 404。副作用（監査 / 却下伝播 / 承認時の R層オーサリング起動）は PATCH と共通 |

#### 理論コンポーネント CRUD（コース単位）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/courses/{cid}/theory-components` | TEACHER + コース閲覧 | コンポーネント一覧（`?chunk_id` 絞込可。0件時は chunk→document→sources の順にフォールバック） |
| POST | `/api/admin/chunks/{chunk_id}/theory-components/extract` | TEACHER + 当該教材を含む編集可能コース | SMILES DSL からの構造抽出（`use_llm` で LLM 補強）を candidate として upsert |
| POST | `/api/admin/courses/{cid}/theory-components` | TEACHER + コース編集 | コンポーネント手動作成（重複候補を自動付与） |
| PUT | `/api/admin/theory-components/{comp_id}` | TEACHER + コース編集 | 全項目更新（review_status 遷移は監査・rejected 伝播） |
| POST | `/api/admin/theory-components/{comp_id}/approve` | TEACHER + document 編集権（`_ensure_component_editable`。document 単位が主経路で course はフォールバック） | **遷移専用**の承認（`teacher_reviewed` / `teacher_approved`）。内容フィールドは変更しない。承認可能性（名前・source_chunks・inputs/outputs 非空 + 全項目に出典）をサーバ側で強制し、満たさなければ 422 の事実文 |
| POST | `/api/admin/theory-components/{comp_id}/reject` | 同上 | rejected 遷移（行削除しない）+ グラフエッジ無効化 |
| POST | `/api/admin/courses/{cid}/theory-components/validate-connection` | TEACHER + コース閲覧 | 2コンポーネント間の接続妥当性を非LLM検証（warnings を返す） |

#### C層: 説明バージョン・承認・引用

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/theory-components/{comp_id}/explanations` | TEACHER + コース閲覧 | 説明バージョン一覧（standard 無ければ summary から遅延生成） |
| POST | `/api/admin/theory-components/{comp_id}/explanations` | TEACHER + コース閲覧 | `kind='personal'` の独自解釈を作成（監査記録） |
| PATCH | `/api/admin/explanations/{eid}` | 作者本人 or SYSTEM_ADMIN | title/body/backing_claims/shared/review_status の部分更新（backing_claims の確定/却下も監査） |
| POST | `/api/admin/explanations/{eid}/endorse` | TEACHER + コース閲覧 | 承認を upsert（level=provisional/endorsed/strong。再承認で revoked 解除） |
| DELETE | `/api/admin/explanations/{eid}/endorse` | TEACHER（自分の承認行のみ） | 承認取り消し（`revoked=TRUE`。行削除せず履歴保持） |
| GET | `/api/admin/explanations/{eid}/endorsements` | TEACHER + コース閲覧 | 有効な承認一覧 + 集計 + 段階ラベル |
| POST | `/api/admin/explanations/{eid}/cite` | TEACHER + shared or 自分の説明 + 引用先コース編集権 | 説明を自コースへ帰属付き引用（V層の版固定 + auto-pin を best-effort 実行）。optional `citation_intent`（`core/schema.py::CITATION_INTENTS` の 5 語彙・語彙外 422・省略は NULL = 記録なし。migration 083） |
| GET | `/api/admin/courses/{cid}/sharing-dashboard` | TEACHER + コース閲覧 | 承認・共有・引用の集団集計（個人追跡ではない） |
| POST | `/api/admin/theory-components/candidates/from-query` | TEACHER + コース編集 | 質問 + AI 回答からコンポーネント候補を生成（candidate + `confirmed=False` の backing_claims。確定は教員のみ） |

### カートリッジ `/api/admin/cartridges`（`routes/cartridges.py`）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/cartridges` | TEACHER | 利用可能カートリッジのサマリ一覧 |
| GET | `/api/admin/cartridges/{id}` | TEACHER | カートリッジ全体（manifest + ontology + 各種定義） |
| GET | `/api/admin/cartridges/{id}/ontology` | TEACHER | ontology 部分のみ |
| GET | `/api/admin/cartridges/{id}/component-types` | TEACHER | component type 語彙 |
| GET | `/api/admin/cartridges/{id}/relation-types` | TEACHER | relation type 語彙 |
| GET | `/api/admin/cartridges/{id}/maturity-levels` | TEACHER | 成熟度レベル定義 |
| GET | `/api/admin/cartridges/{id}/support-statuses` | TEACHER | サポートステータス定義 |

### リビジョン（`routes/revisions.py`、マイグレーション 019）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/documents/{id}/revisions` | TEACHER | ドキュメントのリビジョン作成 |
| POST | `/api/admin/documents/{id}/revisions/{rid}/run` | TEACHER | リビジョンの再解析実行（非同期） |
| GET | `/api/admin/documents/{id}/revisions/{rid}/run-status` | TEACHER | 実行状態の取得 |
| GET | `/api/admin/documents/{id}/revisions` | TEACHER | リビジョン一覧 |
| GET | `/api/admin/documents/{id}/revisions/{rid}` | TEACHER | 単一リビジョン取得 |
| GET | `/api/admin/documents/{id}/revisions/{rid}/report` | TEACHER | 差分レポート取得 |
| POST | `/api/admin/documents/{id}/revisions/{rid}/accept` | TEACHER | 受理 |
| POST | `/api/admin/documents/{id}/revisions/{rid}/reject` | TEACHER | 棄却 |
| POST | `/api/admin/documents/{id}/revisions/{rid}/revise` | TEACHER | 差し戻し（再修正） |

### 分野の地図 — 管理（`routes/atlas.py` router / admin_atlas_router / binding_router）

手順の正本: [admin_operations/atlas.md](../admin_operations/atlas.md)。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/atlas/domains` | TEACHER | 骨格を持つ（または draft 中の）domain 一覧（migration 027） |
| GET | `/api/admin/cartridges/{cid}/atlas/skeleton` | TEACHER | 骨格のレビュー状態（draft / 凍結済み。DB が正本） |
| POST | `/api/admin/cartridges/{cid}/atlas/skeleton/generate` | TEACHER | 骨格 draft の LLM バッチ生成（再実行は `force` 明示。カートリッジ無し新分野は `body.domain` で可） |
| PUT | `/api/admin/cartridges/{cid}/atlas/skeleton/draft` | TEACHER | draft 保存（`revision` 楽観ロック、衝突 409） |
| POST | `/api/admin/cartridges/{cid}/atlas/skeleton/draft/from-frozen` | TEACHER | 現行凍結版を複製して次版 draft を作る（決定論・LLM 不使用。既存 draft あり / retired は 409、凍結版なしは 404）。node_id を振り直さないため既存の binding・配置・足跡が切れない |
| DELETE | `/api/admin/cartridges/{cid}/atlas/skeleton/draft` | TEACHER | draft の破棄（作業コピーのため AB3 の対象外。**retired 中も許可**する唯一の書き込み経路。凍結版履歴・学習者表示に影響しない） |
| GET | `/api/admin/cartridges/{cid}/atlas/freeze-impact` | TEACHER | 凍結前の影響プレビュー（draft ⇄ 現行凍結版の node_id 差分 + バインド中コースの topic 影響。draft なしは 404）。`correspondence`（`candidates` / `unmatched_removed` / `already_declared` / `facts`）= 版間のノード対応の候補（決定論・非LLM・embedding 0 回） |
| POST | `/api/admin/cartridges/{cid}/atlas/skeleton/freeze` | TEACHER | draft の凍結・版付与（レスポンスに `impact` 同梱。関係教員へ `atlas_skeleton_frozen` 通知）。body の `id_migrations: [{from, to}]`（additive・既定 []）に教員が確定したノード対応を載せると、凍結される骨格の `id_migrations` に記録される（`from` は現行凍結版・`to` は draft に実在し `from` は一意。違反は 422 の事実文） |
| POST | `/api/admin/cartridges/{cid}/atlas/retire` | TEACHER | domain を retired にする（削除ではなく状態遷移。propose 候補から除外・generate/draft 保存/freeze は 409。学習者表示は不変。関係教員へ best-effort 通知） |
| POST | `/api/admin/cartridges/{cid}/atlas/restore` | TEACHER | retired → active へ戻す（監査のみ・通知なし。retired でなければ 409） |
| POST | `/api/admin/cartridges/{cid}/atlas/skeleton/assist/interpret` | TEACHER | AI アシスト: 教員の発言を対象・要望に解釈（まだ編集しない） |
| POST | `/api/admin/cartridges/{cid}/atlas/skeleton/assist/propose` | TEACHER | AI アシスト: 確定済み解釈から編集案（JSON Patch）生成（draft は書き換えない） |
| GET | `/api/admin/cartridges/{cid}/atlas/reports` | TEACHER | 修正報告のレビューキュー |
| POST | `/api/admin/cartridges/{cid}/atlas/reports/{rid}/resolve` | TEACHER | 報告の採用/見送り確定（報告者へ結果通知） |
| POST | `/api/admin/cartridges/{cid}/atlas/reports/{rid}/incorporate` | TEACHER | 報告内容の骨格 draft への取り込み |
| POST | `/api/admin/cartridges/{cid}/atlas/overlay/refresh` | TEACHER | `atlas_overlay_cache` の状態導出バッチを明示実行 |
| POST | `/api/admin/courses/{cid}/atlas-binding/propose` | TEACHER | コース→地図配置の決定論的提案（LLM 不使用。教員が保存するまで確定しない） |
| PUT | `/api/admin/courses/{cid}/atlas-binding` | TEACHER | 承認済みバインディング保存（`cartridge_id` + `topics[].atlas_node_id`。監査記録あり。保存で pending は自動クリア） |
| PUT | `/api/admin/courses/{cid}/atlas-binding/pending` | TEACHER | 凍結待ちドメインの仮予約（`course_data.atlas_binding_pending`。コースの地図表示には影響しない。domain_key は英小文字・数字・アンダースコアのみ＝それ以外は 422） |
| DELETE | `/api/admin/courses/{cid}/atlas-binding/pending` | TEACHER | 仮予約の取り消し（予約が無くても 200 の冪等） |

### カテゴリギャップ候補（`routes/atlas_gaps.py`、migration 066）

論文の解析で「置けなかった」主題のうち、2論文以上で反復したものだけをレビュー候補として
**毎回読み時導出**する（候補行を蓄積しない）。骨格 draft を書くのは教員の既存
`PUT .../atlas/skeleton/draft` だけで、本ルーターは骨格に書き込まない（KN-3 / AB4）。
詳細は `docs/features/category_gap_candidates_design.md`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/cartridges/{cid}/atlas/gap-candidates` | TEACHER | 候補一覧（毎回導出。生 confidence・件数フィールドなし、支持論文はタイトル列挙）+ `skeleton_version` / `draft_exists` / `draft_revision`。`include_dismissed=true` で見送り済み・統合済みも返す |
| POST | `/api/admin/cartridges/{cid}/atlas/gap-candidates/decide` | TEACHER | 候補を採用・見送りにする（見送りの取り消しも同 API。見送りは理由必須）。骨格 draft は変わらない |
| POST | `/api/admin/cartridges/{cid}/atlas/gap-candidates/incorporate-preview` | TEACHER | 採用済み候補を次版 draft へ追加する JSON Patch（op は add のみ）と適用後 draft の**提示のみ**。DB 非変更。未採用 / draft なしは 409、満杯領域・親領域不在は 422 |
| POST | `/api/admin/cartridges/{cid}/atlas/gap-candidates/mark-incorporated` | TEACHER | 教員の `PUT draft` **成功後**に取り込み先 node を刻印。`draft_node_id` が現 draft に無ければ 409（誤順序を弾く） |

### 分野マップのベクトル係留（`routes/atlas_vectors.py`、migration 074）

凍結骨格の各ノードに**プロトタイプベクトル**（label + 確定別名 + 確定配置の evidence 引用の
埋め込み）を与える層の管理 API。索引の構築は凍結後の best-effort 再構築（`routes/atlas.py` の
freeze フック）が主経路で、本ルーターの refresh はそれ以前に凍結された骨格のバックフィル手段。
**DELETE ルートは無い**（別名の見送りは `status='dismissed'` への遷移で、同じ表記の再登録が復帰）。
返す数値は索引カバレッジだけで、cosine / 類似度は返さない（VA2）。詳細は
`docs/features/atlas_vector_anchoring_design.md` §5 / §7。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/cartridges/{cid}/atlas/vectors/status` | TEACHER | 索引の状態（`total_nodes` / `embedded_nodes` / `built_at` / `stale`）。凍結骨格が無い分野は 404 ではなく `{available: false}` |
| POST | `/api/admin/cartridges/{cid}/atlas/vectors/refresh` | TEACHER | 現行凍結版のアンカー索引を作り直す。builder の要約（`completed` / `skipped` + 理由）をそのまま返す。retired ドメインは 409、構築失敗は 422（detail は数値・内部情報を含まない事実文） |
| GET | `/api/admin/cartridges/{cid}/atlas/aliases` | TEACHER | 登録済み別名の一覧（既定は confirmed のみ。`include_dismissed=true` で見送り済みも）。`node_label` は現行凍結骨格から補い、骨格に無いノードは空文字 |
| POST | `/api/admin/cartridges/{cid}/atlas/aliases` | TEACHER | 別名の登録（教員の確定操作 — VA1）。`node_id` が現行凍結骨格に無い / 表記が空 / `source` が語彙外は 422。登録後に当該ノードのプロトタイプを best-effort で再構築（失敗しても登録は成功） |
| POST | `/api/admin/cartridges/{cid}/atlas/aliases/{alias_id}/dismiss` | TEACHER | 別名を見送りにする（行は消さない）。別分野の id・不在はいずれも 404 |

### 分野マップの関係表示 — 辺候補のレビュー（`routes/atlas_edges.py`、migration 076）

骨格の辺（adjacent / depends / related）の候補を、VA層の**保存済み**アンカーベクトルと
配置の共起から**毎回読み時導出**する（候補行を蓄積しない・embedding を呼ばない）。
骨格 draft を書くのは教員の既存 `PUT .../atlas/skeleton/draft` だけで、本ルーターは
骨格に書き込まない（RE3 / AB4 / KN-3）。**DELETE ルートは無い**（見送りは `dismissed`、
その取り消しは `candidate` への遷移）。cosine・共起件数は返さない（RE4。近さは段階ラベル、
共起の支持は論文タイトルの列挙）。凍結との接続（公開前チェックと `applied_version` の刻印）は
`routes/atlas.py` の freeze 側にある。詳細は
`docs/features/atlas_relation_edges_design.md` §5。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/cartridges/{cid}/atlas/edge-candidates` | TEACHER | 辺候補の一覧（毎回導出。`origins` / `nearness_label`（vector 由来のみ）/ `documents`（共起由来のみ）+ `decision`）+ `skeleton_version` / `draft_exists` / `draft_revision`。`include_dismissed=true` で見送り済みも返す。凍結版が無い分野は 404 |
| POST | `/api/admin/cartridges/{cid}/atlas/edge-candidates/decide` | TEACHER | 候補を採用・見送りにする（見送りの取り消しも同 API）。採用は `kind`（adjacent / depends / related）必須、見送りは理由必須（いずれも語彙外・空は 422）。別分野の `edge_key` は 422、復帰対象なしは 404。骨格 draft は変わらない |
| POST | `/api/admin/cartridges/{cid}/atlas/edge-candidates/incorporate-preview` | TEACHER | 採用済み候補を次版 draft へ追加する JSON Patch（op は add のみ）と適用後 draft の**提示のみ**。DB 非変更。未採用 / draft なしは 409、端点が draft に無い・同じ辺が既にあるは 422 |
| POST | `/api/admin/cartridges/{cid}/atlas/edge-candidates/mark-incorporated` | TEACHER | 教員の `PUT draft` **成功後**に反映を記録（監査のみ。判断は `accepted` のまま）。無向ペアが現 draft の `edges` に無ければ 409（誤順序を弾く） |

### 知識ランドスケープ（`routes/landscape.py`、migration 065）

論文（document）を分野の地図（atlas 骨格の凍結版）のアンカーへ複数観点で配置する層。
管理側は `/api/admin/landscape/...`、学習者向けは `/api/learning/courses/{cid}/landscape`。
**DELETE ルートは無い**（却下は `status='rejected'`、再解析での置換は `superseded` で保持）。
レスポンスは必ず `core.landscape.projection` の DTO を通し、`weight` / `confidence` はキーごと出さない
（教員向けも同じ）。不在・権限なしは 404 に統一する（403 を使わない）。詳細は
`docs/features/knowledge_landscape_design.md` §9 / `docs/features/release_review_flow_design.md`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/landscape/documents/{ref}/placements` | TEACHER + document 閲覧権 | 1論文の配置一覧（`document_ref` は UUID / source_path 両対応）。`unplaced_domains` / 骨格版 / `last_run_at` / `gap_signals_recorded`（真偽値のみ・件数なし）を同梱。`include_history=true` で `superseded` も返す |
| PATCH | `/api/admin/landscape/placements/{pid}` | TEACHER + document 編集権 | 配置の status 遷移（確認 / 却下 / 再検討）。`superseded` を指す・履歴行を動かすは 422、行なし・document 不可視は 404。監査 `entity_type='landscape_placement'` |
| POST | `/api/admin/landscape/documents/{ref}/placements/propose` | TEACHER + document 編集権 | 配置候補の作り直し（パイプラインと同一ビルダー・同一日次予算）。日次上限は 429、素材なし・骨格なしは 422。detail は数値を含まない事実文 |
| GET | `/api/admin/landscape/courses/{cid}/placements` | TEACHER（edit 不能なソース論文は静かに除外） | コースのソース論文の live 配置（リリース前の確認 ステップ2）。document 別に `editable` / `unplaced_domains`、未確認件数 `pending_count` を返す |
| POST | `/api/admin/landscape/courses/{cid}/placements/accept` | TEACHER + ソース論文の編集権 | 「次へ」= 一括確認。**edit 権限のある document の `inferred` のみ** `confirmed` へ。個別に却下・再検討された行は動かさない。権限外は除外件数として返す。監査は `action='accept_on_release'` |
| GET | `/api/admin/landscape/overview` | TEACHER | 本人可視 document の live 配置をノード別に集約（`domain_key` 必須。凍結骨格なしは 404）。骨格に無いノードの配置は集約に載せない |
| GET | `/api/learning/courses/{cid}/landscape` | 受講ゲート（`get_accessible_course_data`） | 学習者向け「論文の位置づけ」。対象はコース sources のみ・status は `confirmed` / `inferred` / `review_required` のみ。配置ゼロ・骨格なしでも 200 で空構造（非表示への縮退はフロント責務）。`unplaced_documents` / `skeleton_version` を同梱し、weight / confidence / claim_id は投影が構造的に落とす |

### 論文ディスカバリー `/api/admin/discovery`（`routes/paper_discovery.py`、migration 071 / 072 / 077）

arXiv を供給源とする分野購読と候補一覧。2026-09-09 時点 19本すべてが TEACHER 以上（`_require_teacher`）。
**候補を保存するテーブルは無い**（PD5 — 取り込み済み判定は `documents.source_url`、
見送りは `paper_discovery_dismissals` から毎回読み時導出）。**DELETE ルートは無い**
（見送りの取り消しは `revoked` 遷移）。取り込みは教員の明示操作だけが入口で、
取得は既存の `core/url_fetch.py`（許可ドメイン照合・SSRF ガード）へ完全合流する
（PD1 / PD2）。類似度・一致度の生数値は返さない（PD4）。監査は
`entity_type='paper_discovery'`（`metadata.action` = subscribe / ingest / ingest_batch /
ingest_retry / dismiss / restore）。
Phase 2（migration 072）はまとまった件数を**キューへ積むだけ**の経路を並置する
（実際の取得・受理は `backend/api/ingest_worker.py` の daemon スレッドが1件ずつ行い、
アイテム間に3秒の間隔を置く。進捗は教材一覧の既存 status が正本で、専用の進捗
ポーリングは作らない）。失敗した項目は行を消さず `status='failed'` + 事実文で残り、
再試行は教員の明示操作だけが `queued` へ戻す（P4 / PD1）。
Phase 3 は**並べ替えの強化**（`POST /search` の `order`）と**引用グラフ拡張口**
（`POST /citation-search`）を足す。関連度は分野コーパス（取り込み済み document の
チャンク重心）と候補アブストラクトの cosine で並べ替えるだけで候補を捨てず、生スコアは
返さない（段階ラベル `relevance_label` のみ — PD4）。embedding は `core.llm` 経由で
U層 feature `discovery:ranking` に帰属し、`DISCOVERY_RANKING_MAX_CALLS_PER_DAY`
（既定100）の日次上限に達しても検索は新着順で成立する（fail-soft）。引用グラフは
`DISCOVERY_CITATION_SOURCE_ENABLED`（既定 off）の明示オプトインで、宛先固定・3秒
スロットルの client（`core/paper_discovery/citation_client.py`）から
Semantic Scholar recommendations API を引く（LLM 0回）。
詳細は `docs/features/paper_discovery_design.md` §4.3 / §4.5 / §5 / §6。教材起点の
`/radar/*` 4ルート（論文レーダー — seed 解決・距離帯つき探索・AI 比較分析・出所の後付け登録）の
正本は `docs/features/paper_radar_design.md`（PR1〜PR8。migration なし。書き込みは
`/radar/provenance` が `documents.source_url` に記帳する1点のみで、他3本は読み時導出）。

**コーパスを補う論文**（`/complement/*` 2ルート、migration 077）は「近さ」ではなく
「このコーパスに何が足されるか」で候補を選ぶ第3の探し方で、正本は
`docs/features/corpus_complement_design.md`（CC1〜CC8。PD1〜PD8 を全継承）。3レンズ
（A 地図の薄い領域 = 生きた配置 × VA層アンカーベクトル / B 検証記録の無い前提 =
`epistemic_ledger` の `untested` × 空スコープ / C 基盤論文 = 取り込み済み論文の参照リスト）は
いずれも**決定論・LLM 0回**で、レンズ A/B の embedding は既存の関連度バッチ
（`ranking.py` の1コール・`DISCOVERY_RANKING_MAX_CALLS_PER_DAY` を1消費）へ**相乗り**する
（発見層の `core.llm` 接触 allowlist を増やさない）。レンズC は
`DISCOVERY_CITATION_SOURCE_ENABLED`（既定 off）のオプトインで、`citation_client` の
宛先固定・3秒スロットルを共有する。cosine・引用元の本数・配置件数・被引用数は返さず、
根拠は**名前の列挙**（ノード名・前提文・引用元タイトル）で示す（CC4）。レンズB の事実文は
SL1 の固定文に限る（CC5）。候補・レンズ判定は保存せず（PD5）、書き込みは参照リストという
**外部事実**のキャッシュ（`paper_discovery_reference_cache`）の upsert だけなので監査記帳は
しない（CC3）。取り込みは既存 `/ingest` / `/ingest-batch` のまま（CC7）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/discovery/subscriptions` | TEACHER | 分野購読の一覧（分野単位の共同財）。`{"subscriptions": [...], "citation_source_enabled": bool}`（後者は引用グラフ供給のオプトイン状態。フロントの活性判定用の補助で、強制はサーバ側） |
| PUT | `/api/admin/discovery/subscriptions/{domain_key}` | TEACHER | 購読の作成・更新（カテゴリ / キーフレーズ / 著者）。`enabled=false` のフレーズも保存する。分野キー空は 422。監査 `action='subscribe'` |
| GET | `/api/admin/discovery/subscriptions/{domain_key}/keyphrase-candidates` | TEACHER | 分野語彙（骨格概念 / カートリッジ ontology / 承認済み理論部品）からのキーフレーズ候補を出所付きで返す（PD3）。購読行には書かない |
| POST | `/api/admin/discovery/search` | TEACHER | 購読条件（body で上書き可）で arXiv を検索。副作用は `last_checked_at` の更新のみ。`query` / `closed_world_note` を必ず同梱し、条件ゼロなら arXiv を呼ばず空（PD6）。`max_results` はサーバ側で 1〜100 に丸める。arXiv 到達失敗は 502 + 事実文（空一覧に化けさせない）。`order`（`date` 既定 / `relevance`、語彙外は 422・空文字は既定）で並べ替えを指定でき、`relevance` のときだけ `order` と `ranking: {available, note?}` を足して候補を並べ替え、各候補に `relevance_label`（「関連: 高 / 中 / 低」）を付ける。並べ替え不能（コーパス無し / embedding 失敗 / 日次上限）は `ranking.available=false` + 事実文で**新着順のまま**返す。既定の `date` では `order` / `ranking` キー自体を付けない（Phase 1〜2 と完全に同一） |
| POST | `/api/admin/discovery/citation-search` | TEACHER | 取り込み済み論文（`documents.source_url` から arXiv ID が取れるもの・新しい順に最大5件）をシードに、引用グラフ API の推薦から候補を導出する（Phase 3）。**候補提示のみで取り込みはしない**（PD1）ため副作用ゼロ・監査記帳なし。`{"enabled", "available", "candidates": [{...arXiv メタデータ, status, derived_from: [{arxiv_id, title}]}], "seeds": [...], "closed_world_note"}`。`externalIds.ArXiv` を持つ推薦のみ返す（既存の取得経路に乗るもの — PD2）。オプトイン未設定は 403/404 ではなく `{"enabled": false, "note": ...}`、シードゼロは `available:false` + 事実文、外部 API 到達不能は 502 + 固定事実文（内部情報を載せない） |
| POST | `/api/admin/discovery/ingest` | TEACHER | 選択した候補を取得し既存アップロード経路へ流す（`_accept_material_source`。optional `cartridge_id` = 解析の分野で upload と同じ検証・同じ意味（None = 未指定 / `""` = 「指定しない」/ 語彙外 422。2026-10-16）、`documents.source_url` に PDF URL を保存）。**1リクエスト5件まで**（超過・空は 422）。1件ごとの取得失敗は `failed[{arxiv_id, detail}]` に積み残りを続行、許可ドメイン未設定のみ全体を 422。レスポンスは `{"accepted": [upload と同形 + arxiv_id], "failed": [...]}`。監査 `action='ingest'` |
| POST | `/api/admin/discovery/dismiss` / `/restore` | TEACHER | 候補の見送り / 復帰（`revoked` 遷移。行削除しない）。復帰対象の記録が無ければ 404。監査 `action='dismiss'` / `'restore'` |
| POST | `/api/admin/discovery/ingest-batch` | TEACHER | 選択した候補を取り込みキューへ積む（Phase 2）。optional `cartridge_id`（`/ingest` と同じ検証・キュー行 `cartridge_id` 列（migration 090）に保存し worker が受理へ渡す）。**1リクエスト50件まで**（超過・空は 422）。`models` はここで fail-closed 検証し、worker は再検証しない。202 + `{"queued": [{item_id, arxiv_id, title}], "skipped": [{arxiv_id, detail}]}`。積まない条件は「ID 不正 / 取り込み済み / 既にキュー内」の3つで、いずれも事実文つきで返す。arXiv が許可リストに無くても**受理はする**が `notice` に事実文を添える（PD6）。監査 `action='ingest_batch'` |
| GET | `/api/admin/discovery/ingest-queue` | TEACHER | 取り込みキューを新しい順に返す。`?domain_key=` / `?limit=`（1〜500、既定50）。`{"items": [{item_id, domain_key, arxiv_id, title, status, detail, material_id, task_id, attempts, requested_at, ...}]}`。`status ∈ {queued, fetching, accepted, failed}` |
| POST | `/api/admin/discovery/ingest-queue/{item_id}/retry` | TEACHER | 失敗した項目を `queued` へ戻す（前回の `detail` は消さない）。`failed` 以外・不在は 422。`{"item": {...}}`。監査 `action='ingest_retry'` |
| GET | `/api/admin/discovery/ingest-estimate` | TEACHER | 取り込み前のトークン目安（`?count=` 既定1・上限200）。`llm_usage_events` の `feature LIKE 'pipeline:%'` を document 単位に合算した直近実績から導出し、**実測（reported）と推計（estimated）を分離**して `per_document` / `batch` の `total_tokens_range: [low, high]` を返す（U1）。**点推定・金額は返さない**（U5）。実績ゼロは `{"available": false, "note": ...}`（捏造しない） |
| GET | `/api/admin/discovery/frontier-interest` | TEACHER | 地図の端への学習者の関心（コーパス回遊層 Phase D、migration 073）。`?domain_key=` 任意。集計単位は **分野 × 領域 × 輪**（`ring ∈ {fringe, outer}`）で、返すのは `{"rows": [{domain_key, region_id, ring, range_label}]}` の **k-匿名レンジのみ**（k=3・`3-5` / `6-10` / `11+`。`core/privacy.py` 委譲・n<3 の行は返さない）。**個人・時系列・順位・生の件数を返さない**（CR6）。取り消し済み（`dismissed`）は数えない。この行は需要の提示であって、購読条件・取り込み・骨格を自動変更する入力にしない（CR10） |
| GET | `/api/admin/discovery/radar/seed` | TEACHER | 論文レーダー（`docs/features/paper_radar_design.md`、migration なし）の seed 解決。`?document_ref=`（documents.id / source_path 両対応・**document 可視性ゲート**・不可視と不在は同一 404）。`{"seed": {document_id, title, arxiv_id?, abs_url?, summary, categories, categories_source ∈ {arxiv, subscription, manual}, keyphrase_candidates, domain_key}}`。arXiv 由来教材はメタデータを `id_list` で1コール取得（fail-soft — 失敗は購読条件へ縮退） |
| POST | `/api/admin/discovery/radar/search` | TEACHER | 教材起点の候補探索。body `{document_ref, distance ∈ {near, mid, far}（語彙外 422）, categories?, keyphrases?, start?, max_results?}`。seed 自身を除外し `status`（new / ingested のみ — dismissal は読まない）+ near のみ `matched_keyphrases` + 測定できた候補のみ `distance_label`（「近い / 中間 / 遠い」、正本は `label_vocab.RADAR_DISTANCE_SCALE`）を注釈。`banding: {available, primary_label?, note?}`（帯分け不能は新着順のまま + 事実文の fail-soft）。**購読の `last_checked_at` を更新しない・監査記帳なし**（読み取り専用）。条件ゼロは arXiv 非呼び出し（PD6）。cosine 生値は返さない（PR2） |
| POST | `/api/admin/discovery/radar/compare` | TEACHER | 選択候補と seed の比較分析（1 LLM コール・feature `discovery:compare`）。body `{document_ref, arxiv_ids}`（空 / 10件超は 422）。候補の要旨は**サーバが `id_list` で取り直し**、各 difference の `evidence_quote` を要旨に対して verbatim 検査（不一致はその項目のみ drop）。`{"items": [{arxiv_id, title, common_ground, differences: [{aspect, statement, evidence_quote}], caveat}], skipped, notes}`（`caveat` はサーバ固定文「アブストラクト（要旨）の比較に基づく AI の推定です。…」）。日次上限（`DISCOVERY_COMPARE_MAX_CALLS_PER_DAY`・ユーザー別）超過は 429、LLM / arXiv 全滅は 502。**結果は保存しない・監査記帳なし** |
| POST | `/api/admin/discovery/radar/provenance` | TEACHER + document 閲覧権（不在・不可視は同一 404）**かつ編集権**（view のみは 403） | 手動アップロード教材への arXiv 出所の後付け登録（レーダーの3段階の 2・3）。クライアントの `arxiv_id` を信用せず**サーバが seed を導出し直して**突き合わせる（推定なし・不一致は 422、arXiv に到達できず照合材料が無ければ `confirm=true` でも 422）。タイトルが正規化一致すれば `method="auto_title_match"`、不一致は `confirm=true` の教員確定（`teacher_confirmed`）が必要で、`confirm` なしは 409。既存の出所は上書きしない（409）。記帳先は既存 `documents.source_url` のみ。監査 `action='provenance_registered'` |
| POST | `/api/admin/discovery/complement/search` | TEACHER | コーパスを補う候補の検索（レンズ A/B）。body は `/search` と同形だが `order` は無視し常に関連度順で、補完の根拠がある候補を先頭へ寄せる（安定ソート・候補は捨てない）。各候補に optional `complement: {fills?: [{node_label, region_label}], skies?: [{statement, document_title, closed_world_note}]}`（該当なしはキー自体を付けない）。top-level に `complement: {available, skeleton_version?, lenses: {coverage: {available, note?}, skies: {available, note?}}}` を返し、レンズが1つでも成立しなければ**そのレンズだけ**事実文で縮退して検索自体は 200 で成立させる（CC8）。LLM 0回・embedding は関連度バッチに相乗り（1コール）。副作用は `/search` と同じ `last_checked_at` の更新のみ・監査記帳なし |
| POST | `/api/admin/discovery/complement/foundation` | TEACHER | 基盤論文の候補（レンズC）。body `{domain_key}`。取り込み済み arXiv 論文をシードに Semantic Scholar の**参照リスト**を引き、複数のシードが共通に引用していて未取り込みの論文を候補にする。1操作で新規取得するシードは `DISCOVERY_FOUNDATION_FETCH_PER_CALL`（既定5）本までで、残りは `pending_seeds: true` の事実文で正直に示す（続きは再実行）。各候補に `cited_by: [{arxiv_id, title}]` と `status`（new / ingested / dismissed — 取り込み済みも候補から外さず status で示す）。`{"enabled", "available", "candidates", "seeds_read", "pending_seeds", "closed_world_note", "note"?, "partial"?}`。オプトイン未設定は 403/404 ではなく `{"enabled": false, "note": ...}`、シードゼロ・候補ゼロは `available` と事実文で区別、全シードの取得失敗は 502（空一覧を「該当なし」と偽らない）。書き込みは参照キャッシュの upsert のみ・監査記帳なし |

### コーパス回遊 `/api/learning/corpus`（`routes/corpus.py`、migration 073）

コース非依存の「論文の海」。**受講ゲートを一切経由せず、`services.list_visible_document_ids`
（所有 / public / group / object_group_permissions / アクセス可能コースの sources）だけを
ゲートにする**（CR1。可視性交差は `core/corpus_view.py` の SQL 内 `= ANY(:doc_ids)` で強制し、
空集合は SQL を発行せず空を返す）。読み取りは非LLM・読み時導出・保存物なしで、
weight / confidence / 件数を返さない（CR3。配置には出所ラベルを必ず付ける）。
**DELETE ルートは無い**（関心の取り消しは `status='dismissed'` 遷移 — CR8）。
学習者本人の回遊・関心タップは監査記帳しない（本人行動の記帳は観察面の拡大 — 主権台帳 v1 と
同じ判断）。骨格そのもの（領域配置・座標）は既存の `GET /api/atlas?cartridge={domain_key}` が
返すため本ルーターは返さない（描画資産を二重管理しない）。
詳細は `docs/features/corpus_roaming_design.md` §4 / §6 / §7。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/learning/corpus/domains` | 認証済み本人 | 凍結骨格を持つ **active** ドメインの一覧。`{"domains": [{domain_key, domain_name, frozen_version, has_visible_papers}]}`。`has_visible_papers` は bool のみで**件数を返さない**。retired ドメインは並べない |
| GET | `/api/learning/corpus/landscape?domain_key=` | 認証済み本人 | 1分野のコーパス地図。`{domain_key, skeleton_version, placements, fringe, outer}`。`placements` は本人可視 document × `confirmed`/`inferred`/`review_required` の配置で `source_label`（「AIによる推定（未確認）」/「教員確認済み」）必須・現行骨格に無いノードは落とす。`fringe`（縁）は `landscape_gap_signals` の active を領域単位に集約した `{region_id, region_label, fact_line, paper_titles}`（支持論文は**可視 document のタイトルのみ**・件数なし。教員の判断 = `atlas_gap_decisions` は一切読まない）。`outer`（外）は購読の `last_search_found_new` が TRUE かつ時点があるときだけ `{fact_line}`、他は `null`。`domain_key` 空は 422、凍結骨格なしは **404**（地図領域ごと非表示） |
| GET | `/api/learning/corpus/documents?domain_key=` | 認証済み本人 | この分野に関係づけられた可視論文（配置あり ∪ 置けなかった信号あり）を**新しい順**で返す。`{"documents": [{document_id, title, authors, year, placed, can_discuss}]}`。`placed=false` は「取り込まれているが現行の地図には置かれていない」という事実。数値スコア・並べ替え指定は無い。`domain_key` 空は 422 |
| POST | `/api/learning/corpus/frontier-interest` | 認証済み本人 | 「この先を知りたい」の1タップ（Phase D）。body `{domain_key, ring, region_id?}`（`ring ∈ {fringe, outer}`、語彙外・分野空は 422）。`interest_traces` に kind `frontier_interest` で1行（**本文・質問文を持たない**。payload は `domain_key` / `region_id` / `ring` のみ）。201 + `{"ok": true, "trace_id"}` |
| POST | `/api/learning/corpus/frontier-interest/{trace_id}/withdraw` | 認証済み本人 | 関心の取り消し（`status='dismissed'` 遷移のみ・行削除しない）。他人の行・不在はどちらも 404 |

### D層 — 管理 `/api/admin/doubt`（`routes/doubt.py` admin_router）

2026-09-03 時点 admin_router の34本が TEACHER（metrics のみ SYSTEM_ADMIN。learning_router の2本は
上記 D3-6 節）。withdraw（疑義者本人）と反実仮想 PATCH（作成者本人）を除き、
course_id / target_id への所有・共有チェックは行わない（ロールゲートのみ）。
手順の正本: [admin_operations/doubt.md](../admin_operations/doubt.md)。
賭け金の台帳（SL層, migration 067）で反証条件・観測反実仮想の7本が加わっている
（下表の「反証条件（SL層）」節ほか）。

#### 台帳（Epistemic Ledger）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/doubt/ledger/{ttype}/{tid}` | TEACHER | 台帳行 + 検証スコープ + LLM 候補 + 合意2軸 + 負荷段階 + 疑義一覧（無ければ 404） |
| POST | `/api/admin/doubt/ledger/{ttype}/{tid}/scopes` | TEACHER | 検証スコープの記帳（4軸のうち1つ以上 + 根拠 + reason 必須。監査記録） |
| PATCH | `/api/admin/doubt/ledger/{ttype}/{tid}/scopes/{sid}` | TEACHER | 既存スコープの訂正（旧値は監査イベントに保持） |
| PUT | `/api/admin/doubt/ledger/{ttype}/{tid}/verification-status` | TEACHER | 検証状態の変更（`directly_verified` 昇格はスコープ1件以上必須 = 全称検証の構造的禁止） |
| POST | `/api/admin/doubt/ledger/{ttype}/{tid}/scope-candidates/{cid}/confirm` | TEACHER | LLM スコープ候補の確定（教員の帰属で本体へ転記。候補行は保持） |
| POST | `/api/admin/doubt/ledger/{ttype}/{tid}/scope-candidates/{cid}/dismiss` | TEACHER | LLM スコープ候補の却下（`dismissed` で保持） |
| GET | `/api/admin/doubt/courses/{cid}/ledger-summary` | TEACHER | コース単位の台帳サマリ（スコープあり/空欄の件数を事実として返す） |
| POST | `/api/admin/doubt/courses/{cid}/scope-candidates/refresh` | TEACHER | スコープ候補生成の非同期スケジュール（同期パスに LLM を入れない） |

#### 反証条件（SL層、migration 067）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/doubt/ledger/{ttype}/{tid}/falsification-conditions` | TEACHER | 反証条件の手動記帳（人間専用の記帳先。statement / kind / reason / 根拠 / reachability を必須検証） |
| PATCH | `/api/admin/doubt/ledger/{ttype}/{tid}/falsification-conditions/{cond_id}` | TEACHER | 反証条件の訂正（訂正後も必須項目を再検証） |
| POST | `/api/admin/doubt/ledger/{ttype}/{tid}/evidence-lines` | TEACHER | 根拠の線（SEPIO 型 evidence line）の手動記帳（migration 083）。`line_kind`（observation / derivation / external_reference / consistency）・`reason` 非空・evidence_ids ∪ claim_ids ∪ equation_ids 非空。帰属は認証ユーザー・worker は書かない・削除 API なし |
| PATCH | `/api/admin/doubt/ledger/{ttype}/{tid}/evidence-lines/{line_id}` | TEACHER | 根拠の線の訂正（訂正後も必須項目を再検証）。学習者向け台帳 GET には事実文 1 行（`evidence_lines_fact`）だけ射影し `recorded_by` / ID を出さない |
| POST | `/api/admin/doubt/ledger/{ttype}/{tid}/falsification-candidates/{cid}/confirm` | TEACHER | LLM 候補の確定（候補行は `confirmed` で保持し、教員の帰属で新規 FalsificationCondition を発行。候補が本体へ直接入らない） |
| POST | `/api/admin/doubt/ledger/{ttype}/{tid}/falsification-candidates/{cid}/dismiss` | TEACHER | LLM 候補の却下（`dismissed` で保持） |
| POST | `/api/admin/doubt/courses/{cid}/falsification-candidates/refresh` | TEACHER | 反証条件候補生成の非同期スケジュール（同期パスに LLM を入れない） |
| GET | `/api/admin/doubt/courses/{cid}/observation-targets` | TEACHER | 「観測を仮に倒す」の選択肢となる観測系 claim 一覧（`identified_via` 併記・数値なし） |

#### 素朴な問い・負荷度・暗黙前提

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/doubt/courses/{cid}/naive-signals` | TEACHER | anchor 単位の k-匿名集計（k=3・n<3 非表示・件数レンジのみ） |
| POST | `/api/admin/doubt/courses/{cid}/load/recompute` | TEACHER | 負荷度の決定論的バッチ再計算（生スコアは返さない） |
| GET | `/api/admin/doubt/courses/{cid}/assumptions` | TEACHER | 前提一覧（status フィルタ + 学習者シグナル有無を合成） |
| POST | `/api/admin/doubt/assumptions` | TEACHER | 前提の手動登録（即 confirmed、台帳行を `untested`・スコープ空欄で自動生成） |
| POST | `/api/admin/doubt/assumptions/{aid}/confirm` | TEACHER | candidate 前提の確定（reason 必須。台帳行を自動生成） |
| POST | `/api/admin/doubt/assumptions/{aid}/dismiss` | TEACHER | 前提候補の却下（`dismissed` 遷移で保持） |
| POST | `/api/admin/doubt/courses/{cid}/assumption-mining/run` | TEACHER | 経路A（導出の隙間の反復）マイニングの非同期スケジュール |
| POST | `/api/admin/doubt/courses/{cid}/corpus-audit/run` | TEACHER | 経路B（コーパス横断監査）の同期実行（非LLM） |
| GET | `/api/admin/doubt/courses/{cid}/assumption-atlas` | TEACHER | 前提の地図（負荷度×検証度の散布データ。生スコア・評価語なし） |

#### 疑義・検証提案・反実仮想・KPI

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/doubt/targets/{ttype}/{tid}/challenges` | TEACHER | 疑義の作成（assumption/claim のみ。challenge_type + reason 必須・匿名不可・監査記録）。optional `challenge_mode`（direct = 主張そのものへ / undercut = 主張と根拠のつながりへ・既定 direct）/ `target_element_ref`（グラフ上の位置。migration 083） |
| GET | `/api/admin/doubt/targets/{ttype}/{tid}/challenges` | TEACHER | 対象への疑義一覧（数値スコア化しない） |
| POST | `/api/admin/doubt/challenges/{chid}/withdraw` | 疑義者本人のみ | 疑義の取り下げ（`withdrawn` 遷移で履歴保持） |
| POST | `/api/admin/doubt/challenges/{chid}/proposals` | TEACHER | 疑義 → 検証提案への昇格（元 challenge を `led_to_verification` に遷移） |
| PATCH | `/api/admin/doubt/proposals/{pid}` | TEACHER | 検証提案のステータス遷移（proposed→in_progress→completed の前進 + 任意時点から withdrawn）と reachability の更新 |
| GET | `/api/admin/doubt/courses/{cid}/open-assumptions` | TEACHER | 未検証合意リスト（台帳の自動編纂・編集不可。教員版=疑義者名あり） |
| POST | `/api/admin/doubt/counterfactual/compute` | TEACHER | 保存なしの反実仮想試算（collapsed/surviving/indeterminate の決定論的伝播） |
| POST | `/api/admin/doubt/counterfactual/sessions` | TEACHER | 反実仮想セッションの保存（shared_scope 既定 private） |
| GET | `/api/admin/doubt/counterfactual/sessions` | TEACHER（自分所有 + public + 所属グループ共有のみ） | セッション一覧（`course_id` 絞り込み可） |
| PATCH | `/api/admin/doubt/counterfactual/sessions/{sid}` | 作成者本人のみ | notes・共有範囲の変更（scope 変更時のみ監査記録） |
| GET | `/api/admin/doubt/metrics` | SYSTEM_ADMIN | 運用判断用の内部 KPI（ダッシュボード UI は作らない前提） |

### コースビルダーの前提知識 半順序チェック（`routes/course_prerequisites.py`）

`POST /api/admin/course-builder/prerequisite-check`（`_require_teacher`・DB 非変更・LLM 0 回）。body は
course_draft の `chapters[]`（`topics[]` は文字列または `{title, prerequisites}`）。サーバが admin.js の登録と同じ規則で
`t{index}` / `chapter_index` を振ってから `core/course_prerequisites.py::analyze_prerequisite_order` を通し、
`{"available": bool, "facts": [str]}` を返す（循環 / 推移的冗長 / 未解決 / 前方参照の**事実文のみ・件数なし**）。
学習者の入力・痕跡は一切読まない（UC5/UC7 恒久排除）。正本は
[features/learning_units_design.md](../features/learning_units_design.md) §6.4。

### ゼミ前ブリーフ（`routes/seminar_brief.py` admin_router）

輪講の前に教員が対象論文の「賭け金」を10分で把握するための read-only 合成ビュー
（正本: [features/seminar_brief_mirroring_design.md](../features/seminar_brief_mirroring_design.md) §1、
不変条項 SB1〜SB4）。新テーブル・新 LLM ゼロ（SB1）— D層 open-assumptions の document 絞り込み +
SL層 `support_paths` + claim つまづきサマリー（k-匿名集約の再利用のみ, SB4）の読み時合成。
合成の実体は `core/doubt/seminar_brief.py::build_seminar_brief`（FastAPI 非 import）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/documents/{document_ref}/seminar-brief` | TEACHER + document 閲覧権（`_ensure_document_viewable`・404 fail-closed） | 4区画の合成ビュー: ①脆い前提（未検証×下流影響「高」。`dependent_count` 等の生数値は落とし、load 段階ラベル・challenge_count_label・SL 4キーの段階表示のみ・上位8件）②一点吊りの支持線（`level=single` の事実文・上限5）③晴れ間（「このコーパスの中では検証記録が見つかりません。」の閉世界固定文, SL1・上限8）④学習者からの問い（v1 は空欄予約, SB3）。document / course 対応が解決できないときは `{available: false, reason}` の正直縮退で 200 |

### 知識の空間（`routes/knowledge_space.py` router）

いま立っている点（論文・分野の地図の領域と概念・攻略の型・手法・式の形・そのほかのライブラリのエントリ）の周りを、
種類をまたいで 1 つ先までたどる読み取り専用の層（正本: [知識の空間](../features/knowledge_space_design.md) §4、不変条項 KS1〜KS10）。
書き込み・保存・埋め込み呼び出しなし（LLM を呼ぶのは talk の 1 本だけ・1 往復 1 コール）。権能は `research.read`（`core/route_capabilities.py` に宣言・研究者・教員・管理者に開く）。
論文の可視性は route が `list_visible_document_ids` を引き、core の読み取り（`core/knowledge_space/sources.py`）に
`allowed_document_ids=` で渡す（読めない論文は点・線・濃さの勘定・予告のどこにも入らない）。`TeacherDisplayRoute`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/knowledge-space/neighborhood?node={ref}` | `research.read` | `ref` = `paper:{document_id}` / `entry:{library_entry_id}` / `field:{domain_key}:{node_id}`。応答 `{center, groups[{key, rel, label, truncated, items[{node, sure, status_label, note, note_kind, note_kind_label, notes[{role_label, text, kind, kind_label}], context_facts[], folded, preview[{…, sure}], open?}]}], legend}`。`note_kind` = `paper_text`（論文の文）/ `analysis_summary`（解析の要約）/ `none`。`open` は中心が論文で手法・攻略の型のカードを開くときだけ（`document_id`・手法なら `step_ref`）。`context_facts` は観点（位置づけ）・この論文で手放すもの（攻略の型）。読める論文は論文単位で開ける論文だけ（`list_research_visible_document_ids`・コース経由を含めない）。同じ論文の別の取り込みは題に形式と取り込み日を添え、濃さでは 1 本と数える。点は `{ref, type, sub, type_label, name, label, level, fill, solid, provenance, provenance_label, line, extra, has_children}`（中心だけ `facts` と `open`）。まとまりは placed → appears → serves → family → contains の順・各 40 件まで（超えたら `truncated`）・予告は 3 件まで。濃さ `fill` は 4 段（数は返さない）。名前のある手法は中心が親でないとき親の型へ畳む（`folded`）。参照の形が違う・点が無い・論文が読めない はどれも同じ 404・`node` 省略は 422・読み込み失敗は 503 |
| GET | `/api/admin/knowledge-space/search?q={text}` | `research.read` | 名前・別名・1 行の説明・読める論文の題に対する決定論の照合（正規化の完全一致 → 部分一致 → 2 文字の重なり・非LLM）。応答 `{results[node…], fact?}`（8 件まで・`fact` は 0 件のときだけ）。`q` が空・200 字超は 422 |
| POST | `/api/admin/knowledge-space/talk` | `research.read` | 行き先を持ち手で選ぶ対話（§4.3・KS8）。要求 `{node, message, history[{role, content}], trail?[ref]}`。候補はサーバが決定論で作る（発話を語に割った検索の結果 → 通ってきた場所 `trail`（新しい方から 8 個・索引に無いものは捨てる）→ いまの場所の 1 つ先（線の文を出所の種別つきで材料に入れる）・重複なし・16 個まで・持ち手 `K1…`）、AI は持ち手で選ぶだけで候補に無い持ち手は捨てる。応答 `{reply, stance_label, destinations[{node, reason}], move_to(node or null), degraded}`（`destinations` は 4 件まで・`stance_label` は「AIの読み（未確認）」、縮退時は null）。`message` が空・600 字超は 422 / `node` の解決は neighborhood と同じ 404 / その後に日次の上限（`KNOWLEDGE_SPACE_TALK_MAX_CALLS_PER_DAY` 既定 120・本人キー）を消費し、超過は 429（数の無い事実文）。履歴は `window_history`（8 往復・各 500 字）を通すだけで保存しない。LLM の失敗は `degraded: true` + 固定文 + 検索の上位を行き先にして 200。feature `admin:knowledge_space_talk`・scene `knowledge_space`（`KNOWLEDGE_SPACE_LLM_MODEL`・空は fast） |
| POST | `/api/admin/knowledge-space/voice/transcribe` | `research.read` | 声の文字起こし（`routes/knowledge_space_voice.py`・`knowledge_space_voice_design.md` §6.2）。multipart `audio`（1 発話）・`node`（Form か Query・任意）・`language`（Query・既定 `ja`）。`node` が解決できれば、本人の索引（読める論文だけ）からいまの場所・1 つ先・2 つ先の予告の名前と別名を手がかりとして文字起こしに渡す（読めない・無い `node` は手がかりなしで続ける）。応答 `{text}`（手がかりの写り込みは空文字）。空 400 / 10MB 超 413 / 声の日次上限（`KNOWLEDGE_SPACE_VOICE_MAX_CALLS_PER_DAY` 既定 200・文字起こしと読み上げで共通）429（数の無い事実文・消費は 400/413 の後）/ 未対応の提供元 503 / 失敗 500。保存しない。feature `admin:knowledge_space_voice_stt` |
| POST | `/api/admin/knowledge-space/voice/speak` | `research.read` | 読み上げ。`{text}` → `{audio_base64, format: "mp3"}`。`strip_text_for_speech` の後に空なら 400 / 上限 429 / 提供元なし 503 / 失敗 500。feature `admin:knowledge_space_voice_tts`。本体は `api/voice_io.py`（グラフレビューの音声と共通） |

### 検証シミュレーション（`routes/simulation_bridge.py` admin_router）

理論モジュール 1 つを LLM が Python の理論プログラム候補に翻訳し、教員が組んだ実験機の配線（L層の凍結版部品）と
合わせて `sim-runner`（隔離コンテナ）で実行し、決定論の比較器で理論の出力と模擬観測を突き合わせる
（正本: [features/simulation_bridge_design.md](../features/simulation_bridge_design.md) §6、不変条項 SB1〜SB10）。
main.py が `prefix="/api/admin"` で直接登録する。全エンドポイント `_require_teacher`、ルーターは
本層専用の `route_class=SimulationDisplayRoute`（`TeacherDisplayRoute` は記号 `k` 等のキーを落とすため使わない —
落とすのは `schema.FORBIDDEN_DTO_KEYS` だけ）。生成コードは api-server で実行しない（SB3: 実行前にサーバ側 AST 検査を毎回やり直す）。
LLM を呼ぶのは generate / propose-revision の 2 本だけ（各 1 コール + 日次 CostGate
`SIMULATION_CODEGEN_MAX_CALLS_PER_DAY` / `SIMULATION_REVISION_MAX_CALLS_PER_DAY`。超過は 429 事実文）。
監査は `AUDIT_ENTITY_SIMULATION`（コミット後に記帳）。DELETE ルートは無い（SB7）。差の数値は計器
`simulation-agreement`（制度指標カタログ・教員向け `per_item_no_person`）として runs の DTO に出る。
v1.1（§14）以降、一覧に出るのは**教員本人の行 + 所有者の無い v1 の旧行 + 学習者が本人の操作で共有した run**
（run の DTO に `shared: bool`、他者が共有した run には `shared_by_label` = 表示名。学習者の user id は出さない）。
学習者の program / wiring / 共有していない run は見えず、id を指定しても 404。手順の正本は
`core/simulation_bridge/service.py`（学習者向けルーターと共有）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/simulation/documents/{document_id}/overview` | TEACHER + document 閲覧権 | 理論モジュール（`has_equation_text` / `reconstructed_inputs` / 最新の `program`）・programs・wirings・runs・観測系 claim・部品目録・`sandbox_configured` を 1 画面分 |
| POST | `/api/admin/simulation/documents/{document_id}/programs/generate` | TEACHER + document 編集権 + 日次上限 | body `{module_key, model?}` → LLM 1 コール → `candidate` 行（AST 検査に落ちた下書きも `provenance.ast_ok=false` で候補として残す）。式の本文が無いモジュールは LLM を呼ばず 422 |
| POST | `/api/admin/simulation/programs/{program_id}/decide` | 編集権（プログラムの document） | `{action: confirm \| dismiss, note?}`。`ast_ok=false` の確定は 422 |
| GET | `/api/admin/simulation/parts` | TEACHER | 凍結版の部品目録（`instrument_model` / `noise_source` / `signal_processing`・active・最新版） |
| GET / POST | `/api/admin/simulation/documents/{document_id}/wirings` | 閲覧権 / 編集権 | 一覧（教材の配線 + 汎用配線）/ 教員が組む（`instrument.validate_wiring` 通過時のみ・`confirmed` で作成） |
| POST | `/api/admin/simulation/wirings/{wiring_id}/decide` | 編集権（汎用配線は SYSTEM_ADMIN か作成者） | 改訂候補の confirm / dismiss |
| POST | `/api/admin/simulation/documents/{document_id}/runs` | 編集権 | 確定したプログラム（と確定した配線）を sim-runner で同期実行 → 比較 → append-only の 1 行。AST 不通過は `rejected`、実行環境の不達・失敗は `failed`（どちらも 200 で行を返す） |
| GET | `/api/admin/simulation/documents/{document_id}/runs` / `/api/admin/simulation/runs/{run_id}` | 閲覧権 | 実行記録（`result.comparison.metrics` と段階ラベル・閉世界の事実文） |
| POST | `/api/admin/simulation/runs/{run_id}/ledger-candidate` | 編集権 | 成功した run を観測系 claim ごとに台帳 `simulation_candidates` へ候補として追記 |
| POST | `/api/admin/simulation/runs/{run_id}/propose-revision` | 編集権 + 日次上限 | 配線の改訂案（凍結版部品の組み替えのみ・`origin=llm_candidate` の候補配線） |

台帳候補の判断は D層ルーター（`routes/doubt.py`）に置く:

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/doubt/ledger/{target_type}/{target_id}/simulation-candidates/{candidate_id}/confirm` | `_require_editable_ledger_target` | 確定。スコープ 1 件（`system` = 配線名・`condition` = 入力条件）を足し、`untested` / `unknown` のときだけ `indirectly_supported` に上げる（SB1: それ以上は上げない）。処理済みは 422 |
| POST | `/api/admin/doubt/ledger/{target_type}/{target_id}/simulation-candidates/{candidate_id}/dismiss` | `_require_editable_ledger_target` | 見送り（配列内の status 遷移・削除しない） |

教員向け台帳 GET（`/api/admin/doubt/ledger/{target_type}/{target_id}`）は未処理の `simulation_candidates` も返す。学習者向け台帳 GET には載せない。

### 動かして確かめる — 学習者向け（`routes/simulation_lab.py` learning_router、SB層 v1.1）

学習者が理論モジュールのシミュレーションを**作って試す**経路（正本: [features/simulation_bridge_design.md](../features/simulation_bridge_design.md) §14、
SB11〜SB15）。`learning_router = APIRouter(prefix="/api/learning", route_class=LearnerDisplayRoute)` を main.py が直接 include する
（cycle / descent と同型）。全エンドポイント `_get_current_user`（`_require_teacher` を置かない = SB11: 試行に承認ゲートを置かない。
安全の弁は AST 検査と sim-runner）。受講ゲートは `get_accessible_course_data`、教材はコースの sources
（`list_course_source_document_ids`）に限り外は 404。`document_id` を省くと焦点論文（`services.learner_focus_document` = FD1）。
programs / wirings / runs の読み書きは**本人所有の行だけ**（他者の行は存在を明かさず 404 = SB12）。LLM を呼ぶのは generate /
propose-revision の 2 本（feature `learning:simulation_codegen` / `learning:simulation_revision`・scene `simulation`・本人キーの
日次 CostGate `SIMULATION_LEARNER_MAX_CALLS_PER_DAY` 既定 20 を 2 本で共有・学習者はモデルを選ばない）。本人の試行は監査記帳しない。
DTO は射影が記号キーを落とさないよう `[{symbol, value}]` / `[{symbol, mean, std}]` / `[{name, value}]` のリストで返し、
所有者・作成者の user id・confidence を載せない。成功した run ごとに `interest_traces` kind `verification_attempt` を 1 行
（payload は run_id / document_id / module_key / agreement_level / separation_level / shared のみ・数値なし = SB15）。DELETE ルートは無い。

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/learning/courses/{course_id}/simulation/overview?document_id=&topic_id=` | 焦点論文の理論モジュール（`program` = 本人の最新）+ 本人の programs / wirings / runs + 観測系の主張 + 部品目録 + `documents`（コースの論文一覧）。教材が決まらなければ `available:false` + 事実文 |
| POST | `/api/learning/courses/{course_id}/simulation/programs/generate` | `{module_key, document_id?, topic_id?}` → 本人所有の candidate（LLM 1 コール） |
| POST | `/api/learning/simulation/programs/{program_id}/edit` | `{source_code}` → 本人の新版（AST 検査・本人の旧版を superseded。不合格も `ast_ok=false` で保存） |
| POST | `/api/learning/simulation/programs/{program_id}/adopt` | 本人の採用（`confirmed`）。AST 不合格は 422 |
| GET | `/api/learning/simulation/parts` | 凍結版の部品目録（`params: [{name, default, unit, min, max}]`） |
| GET / POST | `/api/learning/courses/{course_id}/simulation/wirings` | 本人の配線の一覧 / 本人が組む（`origin='learner'`・`confirmed` で作成・`parts[].params` は `[{name, value}]` か写像） |
| POST | `/api/learning/courses/{course_id}/simulation/runs` | `{program_id, wiring_id?, prediction?, values, params, instrument_params?, reference?, seed?, observation_claim_ids?, topic_id?}`。本人の採用済みプログラム（と本人の confirmed 配線）だけ。数値以外は 422・`observation_claim_ids` はこの論文の観測系の主張だけ |
| GET | `/api/learning/courses/{course_id}/simulation/runs` / `/api/learning/simulation/runs/{run_id}` | 本人の run だけ |
| POST | `/api/learning/simulation/runs/{run_id}/share` | 共有（`shared_at` を刻む・冪等）。初回だけ、成功した run の観測系の主張の台帳に `simulation_candidates` を追記（`created_by` = 学習者・確定は教員 = SB13） |
| POST | `/api/learning/simulation/runs/{run_id}/propose-revision` | 本人の配線の改訂候補（`origin='llm_candidate'`・本人所有の candidate。学習者向けの確定経路は v1.1 では持たない） |

### 論文の図解（`routes/visual_explainer.py` router / `routes/visual_explainer_audio.py` admin_router・learning_router、PV層）

論文 1 本を 4〜6 枚の図と図ごとの音声解説で一望させる層（正本: [features/paper_visual_explainer_design.md](../features/paper_visual_explainer_design.md) §11、
不変条項 PV1〜PV10・migration 099）。**2026-11-13 時点は骨組みだけ**（ルーターの登録まで。エンドポイントは第 1 波で足す）。
3 つのルーターはどれも自分のプレフィックス（`/api/admin` / `/api/learning`）を持ち、main.py が直接 include する。学習側は
`LearnerDisplayRoute` で、図の仕様は DTO のキー `plate_spec`（`display_projection.VERBATIM_KEYS`）にまとめて射影を素通しにする。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/documents/{id}/visual-explainer` | 教員・閲覧 | 図の行（候補・承認済み・見送り）、鮮度、音声の有無、照合の指摘 |
| POST | `/api/admin/documents/{id}/visual-explainer/propose` | 教員・編集 | 生成 + 照合（AI 2 回）。body `{use_findings?}`。上限超過は 429、素材なしは 422 |
| PATCH | `/api/admin/visual-plates/{plate_id}` | 教員・編集 | 説明文・読み上げ原稿の編集（新しい行を作って旧行を倒す） |
| GET | `/api/admin/visual-plates/catalog` | 教員 | 絵の部品ライブラリの目録（§20。`core/visual_explainer/catalog.py::build_catalog`。型ごとの名前・グループ・描かれるもの・使いどころ・1 本の上限・仕様の JSON schema・部品キー・舞台の横長の配置の有無・見本の仕様、札の語彙と見本。LLM 0 回・DB 非アクセス。見本の正本は `core/visual_explainer/catalog_samples.json`）。応答の `sketches` は手法のカードの下絵 30 型（`core/method_cards/sketch_catalog.py::build_sketch_catalog`・型ごとの名前・描かれるもの・いつ使うか・欄と種類・選択肢と値ごとの見本 `variants`・使っているカードの名前・描画の口 `MCSketch`。手法のカードの設計書 §24）で、`groups` に `sketch`（手法の下絵）が加わる。図解の絵の型 `types` には混ぜない |
| POST / GET | `/api/admin/visual-plates/{plate_id}/audio` | 教員・編集 / 閲覧 | 1 枚ぶんの音声の生成（承認済みのみ）/ 試聴 |
| GET | `/api/learning/courses/{course_id}/visual-plates/{plate_id}/audio` / `/api/learning/documents/{ref}/visual-plates/{plate_id}/audio` | 学習者 | キャッシュの配信だけ（範囲・承認・原稿のハッシュの不一致はすべて同じ 404） |

承認・見送り・一括は既存の説明レビュー API（`routes/element_explanations.py`）に乗る。

#### 音声解説つきの動画（`routes/visual_explainer_video.py`、§17・migration 100）

承認済みの図を順に写し、図ごとの読み上げと文ごとの強調を重ねた MP4。生成は教員の明示操作だけで、描画は別コンテナ
`video-renderer`。`GET …/visual-explainer` の応答には `video: {status, status_label, stale, stale_notice?, notice,
degraded, has_video, can_generate, renderer_configured}` が足される（画面は手動の「更新」で読み直す）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/documents/{id}/visual-explainer/video` | 教員・編集 | 動画の作成を始める（202 `{status, status_label, notice}`）。承認済みの図なし 422・描画の仕組みが未設定 503・作成中 409・日次上限 429（`detail` は日本語の事実文） |
| GET | `/api/admin/documents/{id}/visual-explainer/video` | 教員・閲覧 | 試写（`video/mp4`。無ければ 404） |
| GET | `/api/learning/courses/{course_id}/documents/{document_id}/visual-video` | 学習者 | コースの開幕からの配信（受講できるコースのソース・`ready`・いまの承認済みの図とハッシュ一致。欠ければ同じ 404。AI・音声合成・描画を呼ばない） |
| GET | `/api/learning/documents/{ref}/visual-video` | 学習者 | document 直付けの開幕からの配信（閲覧可・条件は同上） |

### W層 — 要素検討ワークスペース `/api/admin/deliberation`（`routes/deliberation.py`）

2026-09-03 時点 21本すべてが TEACHER。document-scoped 要素は `_ensure_document_viewable/editable`
（404 fail-closed）、domain-scoped 共通部品（shared_part = L層 `library_entries`）は TEACHER +
由来 document 権限での route 層フィルタ。詳細は
`docs/features/element_deliberation_workspace_design.md`。グラフ全体対話と音声入出力
（下記2節）は グラフ対話レビュー（migration 075）が本ルーターへ相乗りしたもので、正本は
`docs/features/graph_dialogue_review_design.md`（GR1〜GR8）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/deliberation/elements/{etype}/{eid}/overview` | TEACHER + document 閲覧権（equation は `document_id` クエリ必須） | 面①内訳 + 面②位置づけ4レンズの集約（非LLM・DB 非変更） |
| GET | `/api/admin/deliberation/elements/{etype}/{eid}/context` | TEACHER + document 閲覧権（equation / evidence / derivation は `document_id` クエリ必須） | 要素中心コンテキストレンズ（面③）のみを軽量に返す（`context_lens.build()` だけを実行。非LLM・DB 非変更）。ゲートは DB 行由来の `document_id` に対して行い、クエリの hint を信用しない |
| POST | `/api/admin/deliberation/identity-links` | TEACHER + インスタンス側 document 編集権 | 同一性リンク候補の作成（常に `candidate`。監査記録） |
| POST | `/api/admin/deliberation/identity-links/{lid}/confirm` | TEACHER + document 編集権（決定済みは 409） | 同一性リンクの人間確定 |
| POST | `/api/admin/deliberation/identity-links/{lid}/reject` | TEACHER + document 編集権 | 同一性リンクの却下（status 遷移で保持） |
| GET | `/api/admin/deliberation/elements/{etype}/{eid}/identity-links` | TEACHER + document 閲覧権 | インスタンス要素の同一性リンク一覧（shared_part 指定は 422） |
| GET | `/api/admin/deliberation/elements/{etype}/{eid}/shared-part-candidates` | TEACHER + document 閲覧権（document-scoped インスタンスのみ） | 手動リンク作成用の類似 `library_entries` 候補（非LLM・DB 非変更）。`domain_key` はサーバ側で決定論解決し、解決不能は 0 件 + 事実文で縮退。距離等の数値は返さない |
| GET | `/api/admin/deliberation/shared-parts/{spid}/identity-links` | TEACHER（閲覧不可 document 由来は除外し `hidden_count` で正直に返す） | 共通部品側の同一性リンク一覧 |
| POST | `/api/admin/deliberation/sessions` | TEACHER + document 閲覧権 | 対話的検討セッションの開始 |
| GET | `/api/admin/deliberation/sessions/{sid}` | 作成者本人のみ（他人は 404） | セッションのメッセージ履歴込み取得 |
| POST | `/api/admin/deliberation/sessions/{sid}/messages` | 作成者本人 + document 閲覧権 + コスト上限（超過 429） | 1ターン送信 → LLM 応答 + 候補注釈（1応答=1 LLM コール。figure は vision 添付） |
| GET | `/api/admin/deliberation/elements/{etype}/{eid}/annotations` | TEACHER + document 閲覧権 | 候補/確定/却下注釈の一覧（confidence は段階ラベルのみ） |
| POST | `/api/admin/deliberation/annotations/{aid}/commit` | TEACHER + document 編集権（未対応 kind は 422） | 候補注釈の確定 → 既存構造（C層 explanation / component / identity / standardization 等）へルーティング |
| POST | `/api/admin/deliberation/annotations/{aid}/dismiss` | TEACHER + document 編集権（candidate 以外 409） | 候補注釈の却下（status 遷移で保持） |
| POST | `/api/admin/deliberation/shared-parts/{spid}/standardization/assess` | TEACHER | 共通部品1件の標準化判定（三角測量）を非同期開始（`force` なしで既評価はスキップ） |
| POST | `/api/admin/deliberation/domains/{dkey}/standardization/assess` | TEACHER | domain 内 active 共通部品すべての標準化判定を非同期開始 |
| GET | `/api/admin/deliberation/documents/{id}/elements` | TEACHER + document 閲覧権 | 要素インベントリ: 教材1件分の全検出要素（component/claim/equation/figure）を統一カード形式で返す |

#### グラフ全体対話（グラフ対話レビュー、migration 075）

疑似要素型 `document_graph`（`deliberation_sessions.element_type` への追加のみ。
`element_annotations` の CHECK と `ElementRef` は非改変）。grounding は最新
`theory_component_graphs` からの**非LLM 決定論投影**（main バックボーン + 関係 + 式の詳細層の
規模 + 未レビュー一覧 + validation + narrative）で、**候補注釈を生成しない**（要素単位の注釈は
上のノード対話の責務）。**AI 応答から承認 API を呼ぶ経路は作らない**（GR1）。CostGate は W層の
`DELIBERATION_MAX_CALLS_*` に相乗りし、U層 feature だけ `deliberation:graph_chat` に分離する（GR5）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/deliberation/documents/{id}/graph-sessions` | TEACHER + document 閲覧権 | グラフ全体対話セッションの get-or-create（本人 × document で最新を再開）。グラフ未構築（ノード0）は 422 の事実文。`?force_new=true` はセッション上限に達した対話をやり直す唯一の口（旧履歴は残る） |
| POST | `/api/admin/deliberation/documents/{id}/graph-sessions/{sid}/messages` | 作成者本人 + document 閲覧権 | 1ターン（1 LLM コール・候補注釈なし）。履歴は 16件 / 4000字 / head_keep=1 でウィンドウ化。モデル検証・グラフ不在の 422 を**すべて通過した後**に CostGate を消費し、超過は 429 |

#### 音声対話（グラフ対話レビューのハンズフリー入出力、migration なし）

管理画面チャットの音声入出力。DB 非変更・読み取り専用で、day-only の CostGate
（`DELIBERATION_VOICE_MAX_CALLS_PER_DAY`）は上の対話上限とは**独立**。U層 feature は
`deliberation:voice_stt` / `deliberation:voice_tts`（学習側 `learning:voice_*` と混ぜない）。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/deliberation/voice/transcribe` | TEACHER | multipart 音声の文字起こし（空 400 / 10MB 超 413 / 上限超過 429 / openai プロバイダ以外 503） |
| POST | `/api/admin/deliberation/voice/speak` | TEACHER | 読み上げ用 MP3(base64)。`core.tts.strip_text_for_speech` で LaTeX・markdown 記号・出典マーカーを除去し、残らなければ 400 |

### Admin Copilot + G層 `/api/admin/assistant`（`routes/admin_assistant.py`）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/assistant/chat` | TEACHER | 統合 AI アシスタントチャット（guidance / locate / action / clarify を自動振り分け。1 LLM コール上限。`support_action="usage_help"` は意図分類 LLM をバイパスして非LLM guidance 直行） |
| GET | `/api/admin/assistant/capabilities` | TEACHER | 現在ロールで到達可能な capability 一覧（サーバ側でフィルタ）。`executable` で「代行できる」と「道案内のみ」を区別。読み取り専用・LLM 非呼び出し |
| GET | `/api/admin/assistant/help/ui-anchors` | TEACHER | 管理画面インスペクト・モードの UI 論理アンカー配信（TEACHER=teacher/ のみ・SYSTEM_ADMIN=+system_admin/ のロール fail-closed。ログイン時1回フェッチ想定） |
| POST | `/api/admin/assistant/help/ui-anchor-events` | TEACHER（本人記録） | 未整備アンカーへのホバー滞留を `kind='help_usage'` 痕跡として記録（逐語は積まない。course_id センチネル `"_ui"` で G層 `manual.help_gaps_pending` に相乗り） |
| POST | `/api/admin/assistant/actions` | TEACHER | 操作代行の実行（capability registry + ロールで fail-closed。不可逆操作は確認ゲート） |
| POST | `/api/admin/assistant/actions/{action_id}/revert` | TEACHER | 代行操作の取り消し（before スナップショットから復元。`reversible=false` は 409） |
| GET | `/api/admin/assistant/actions` | TEACHER | 代行操作の履歴一覧 |
| GET | `/api/admin/assistant/next-steps` | TEACHER | 状態導出型 To-Do（G層。`{steps, hidden, truncated, assistant_cue_pending}`） |
| POST | `/api/admin/assistant/next-steps/{step_key}/dismiss` | TEACHER | 却下を upsert（行削除しない） |
| POST | `/api/admin/assistant/next-steps/{step_key}/restore` | TEACHER | 却下の取り消し（`revoked` 遷移） |

### 利用者マニュアル KB `/api/admin/help-kb`（`routes/admin_assistant.py` help_kb_router）

`admin_router`（/assistant 配下）とは別ルーターとして `main.py` から直接登録される。
全エンドポイント SYSTEM_ADMIN、書き込みは `theory_review_events`（`entity_type='manual'`）に監査記帳。
**削除 API は無い**（版は append-only）。配信の既定はファイル（`docs/manual`）で、DB 配信へ切り替わるのは
`freeze` 成功後のみ。詳細は `docs/features/manual_help_kb_design.md`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/help-kb/refresh` | SYSTEM_ADMIN | `docs/manual` / capability KB のキャッシュをクリアし再構築後の状態（audience 別節数・validator 違反数・除外節）を返す。volume-mount 開発・hotfix 用の非常口（定期実行は想定しない） |
| GET | `/api/admin/help-kb/drafts` | SYSTEM_ADMIN | draft 一覧 + 配信状態（`serving_source` 等） |
| GET | `/api/admin/help-kb/drafts/{audience}/{file}` | SYSTEM_ADMIN | 単一 draft の取得（未知 audience/file は 400、不在は 404） |
| PUT | `/api/admin/help-kb/drafts/{audience}/{file}` | SYSTEM_ADMIN | draft 更新（`expected_revision` 楽観ロック。衝突は 409 + `current_revision`） |
| POST | `/api/admin/help-kb/drafts/seed` | SYSTEM_ADMIN | 現配信ファイルのスナップショットから draft を冪等シード（既存 draft は上書きしない） |
| POST | `/api/admin/help-kb/freeze` | SYSTEM_ADMIN | 全 draft を凍結検証ゲート（validator 全チェック + student denylist）に通し、通過時のみ新版発行 + db 配信へ切替。違反時は 422（`violations`）で版・配信状態を変更しない |
| POST | `/api/admin/help-kb/serving-source` | SYSTEM_ADMIN | 配信ソースの明示切替（`db` への切替は freeze 済みの版が必須。無ければ 409）。files への退避経路 |
| GET | `/api/admin/help-kb/versions` | SYSTEM_ADMIN | 版一覧（メタのみ・内容なし） |

### 再構成ループ — 管理（`routes/reconstruction.py` admin_router、R層）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/reconstruction/items/review-queue` | TEACHER | 疑わしさランク順の item レビューキュー（document_id / course_id で絞り込み） |
| PATCH | `/api/admin/reconstruction/items/{item_id}` | TEACHER | item の status 遷移（flagged / retired / confirmed）・prompt / expected 修正（削除 API は無い） |
| POST | `/api/admin/reconstruction/documents/{id}/author` | TEACHER | 手動オーサリング（claim → item の LLM 生成バッチ） |
| GET | `/api/admin/documents/{id}/claims/stumble-summary` | TEACHER | claim 単位のつまづきサマリー（k-匿名・レンジ表示） |

### 共有物のバージョン管理 `/api/admin/shared`（`routes/versioning.py`、V層）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/admin/shared/{otype}/{oid}/releases` | TEACHER + 所有者 | 共有版の発行（共有先へ version_published 通知） |
| GET | `/api/admin/shared/{otype}/{oid}/releases` | TEACHER | 版一覧 |
| GET | `/api/admin/shared/releases/{release_id}` | TEACHER | 単一版の取得 |
| GET | `/api/admin/shared/{otype}/{oid}/version-state` | TEACHER | 版状態（更新あり / 削除予定バッジ用） |
| POST | `/api/admin/shared/{otype}/{oid}/deletion` | TEACHER + 所有者 | 削除予約（既定14日猶予。期限後スイーパが物理削除） |
| DELETE | `/api/admin/shared/{otype}/{oid}/deletion` | TEACHER + 所有者 | 削除予約の取り消し |
| POST | `/api/admin/shared/{otype}/{oid}/subscription/adopt` | TEACHER | 版の取り込み（`expected_pinned_release_id` 楽観ロック・不一致 409） |
| GET | `/api/admin/shared/subscription/me` | TEACHER | 本人のピン一覧（更新有無つき） |
| GET | `/api/admin/shared/notifications` | TEACHER | 共有通知インボックス（`unread_only` 可） |
| POST | `/api/admin/shared/notifications/{nid}/read` | TEACHER | 既読化 |
| POST | `/api/admin/shared/notifications/read-all` | TEACHER | 全件既読化 |

`object_type ∈ {course, document}`。エラーは `PurgedError`→410 / `PendingDeletionError`・`AdoptConflictError`→409 / `VersioningError`→422。
学習者向けの削除予定バナーは `GET /api/learning/courses/{cid}/version-notice`（learning 側）。

### 状態・通知（`routes/status.py` / `routes/notifications.py`、migration 038）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/status/overview` | TEACHER | 自分の教材・コースの導出状態一覧（`core/status/projector.py` が正本） |
| GET | `/api/admin/status/materials/{id}` | TEACHER + 所有者 | 教材単体の状態 |
| GET | `/api/admin/status/courses/{id}` | TEACHER + 所有者 | コース単体の状態 |
| GET | `/api/admin/status/events` | TEACHER | status_events の読み取り（自分の所有分に限定。entity_id 指定時は entity_type 必須） |
| GET | `/api/admin/notifications` | TEACHER | 統合インボックス一覧（status / shared 由来を統合。`unread_only` 可） |
| POST | `/api/admin/notifications/{nid}/read` | TEACHER | 既読化（source 不問） |
| POST | `/api/admin/notifications/read-all` | TEACHER | 全件既読化 |
| POST | `/api/admin/notifications/{nid}/dismiss` | TEACHER | 却下（行削除しない。v1 は status 由来のみ対象） |

### ナレッジライブラリ `/api/admin/library`（`routes/library.py`、L層）

手順の正本: [admin_operations/library.md](../admin_operations/library.md)。削除 API は無く `retire` 遷移のみ。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/library/entries` | TEACHER | エントリ一覧（domain_key / entry_type / q / include_retired で絞り込み） |
| POST | `/api/admin/library/entries` | TEACHER | draft エントリ新規作成（昇格 / 手動作成の共通経路。例示画像は元 document 所有者のみ） |
| GET | `/api/admin/library/entries/{eid}` | TEACHER | 単一エントリ取得 |
| GET | `/api/admin/library/entries/{eid}/versions` | TEACHER | 凍結版履歴 |
| PUT | `/api/admin/library/entries/{eid}` | TEACHER | draft 更新（`revision` 楽観ロック・衝突 409。retired は 409） |
| POST | `/api/admin/library/entries/{eid}/freeze` | TEACHER | 凍結版の発行（パイプラインが読むのは凍結版のみ） |
| POST | `/api/admin/library/entries/{eid}/retire` | TEACHER | retire 遷移（retrieval から除外） |
| POST | `/api/admin/library/entries/{eid}/restore` | TEACHER | retire からの復帰 |
| GET | `/api/admin/library/domains` | TEACHER | domain 別サマリ |
| POST | `/api/admin/library/entries/similar` | TEACHER | 類似エントリ検索（昇格モーダルの統合候補提示用） |

#### 概念レジストリ（migration 082）

正本: [features/concept_registry_design.md](../features/concept_registry_design.md) §9。すべて
`_require_teacher`。**DELETE ルートは無く**、判断はすべて状態遷移（見送りは理由必須 = 422）。
候補づくりは決定論・非LLM・embedding 呼び出しゼロで、`detail` は数値なしの事実文。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/library/entries?include_candidates=` | TEACHER | 既定は `review_status='confirmed'` のみ（後方互換）。`include_candidates=true` で候補も返す |
| POST | `/api/admin/library/entries/{eid}/review` | TEACHER | `review_status` 遷移（`confirmed` / `dismissed`（理由必須） / `candidate`＝戻す）。`candidate` のエントリは凍結できない（409） |
| GET | `/api/admin/library/entries/{eid}/labels` | TEACHER | `alternate` / `hidden` ラベル一覧（`hidden` は検索にだけ効く SKOS hiddenLabel） |
| POST | `/api/admin/library/entries/{eid}/labels` | TEACHER | ラベルの追加（手動は `manual_curation`） |
| POST | `/api/admin/library/entries/{eid}/labels/{label_id}/dismiss` | TEACHER | ラベルの見送り（理由必須・行は残す） |
| GET | `/api/admin/library/relations?entry_id=` | TEACHER | 概念間の関係一覧（`broader` / `related` / `exact_match` / `close_match`。ドメイン跨ぎ可） |
| POST | `/api/admin/library/relations` | TEACHER | 関係の候補作成（手動 = `manual_curation`）。**リンクであってマージではない**（行の統合・名称の書き換えはしない） |
| POST | `/api/admin/library/relations/{id}/decide` | TEACHER | 関係の確定 / 見送り（理由必須） / 戻す |
| GET | `/api/admin/library/atlas-links?domain_key=` | TEACHER | レジストリ ↔ 分野の地図 node の対応一覧（版非依存。現行凍結版に node が無い行は `node_in_current_version: false` を付けて残す） |
| POST | `/api/admin/library/atlas-links/derive` | TEACHER | 対応候補の決定論導出（表記の一致・**保存済み**アンカーベクトルの近さ。retired ドメインは 409。書き込みは候補行の upsert のみで `atlas_skeletons` には触れない） |
| POST | `/api/admin/library/atlas-links/{id}/decide` | TEACHER | 対応の確定 / 見送り（理由必須） / 戻す |
| GET | `/api/admin/library/identity-candidates?domain_key=&include_dismissed=` | TEACHER | 同一性候補のレビューキュー。閲覧不可 document 由来のリンクは除外し `hidden_count` を正直に返す。リンクの確定は既存 `POST /api/admin/deliberation/identity-links/{id}/confirm\|reject` を再利用（entry を確定してもリンクは自動確定しない） |

### cartridge の形の宣言と適合事実 `/api/admin/cartridges/{id}/fit`（`routes/cartridge_shape.py`）

正本: [features/concept_registry_design.md](../features/concept_registry_design.md) §8。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/cartridges/{id}/fit?document_id=` | TEACHER + document 閲覧権 | `cartridges/<id>/shape.json` の宣言（covers / does_not_cover / expects）と、この論文の解析結果（配置の有無・`unplaced_domains`）を突き合わせた**事実文のみ**。数値・適合スコアは返さない。解析前は「まだ解析されていないため、適合の事実はありません」 |

### LLM 使用量 `/api/admin/llm-usage`（`routes/llm_usage.py`、U層）

手順の正本: [admin_operations/llm_usage.md](../admin_operations/llm_usage.md)。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/llm-usage/metrics` | SYSTEM_ADMIN | 使用量集計（reported / estimated 分離 + dropped_events + cost_usd） |
| GET | `/api/admin/llm-usage/estimate/documents/{id}` | TEACHER + document 閲覧権 | 解析実行前のトークン見積り（レンジのみ・金額なし） |
| GET | `/api/admin/llm-usage/forecast` | TEACHER | コスト見通しの一行（document 不要版・アップロードゾーン用。末端4ステージの日次カウンタ残数のみによる保守判定。返却は `{show, message}` のみ・数値なし・fail-open。教員支援 Phase 4 §3.1） |
| GET | `/api/admin/llm-usage/forecast/documents/{id}` | TEACHER + document 閲覧権 | コスト見通しの一行（document 版・再解析モーダル用。見積り上振れ × 日次カウンタ残数の合成による保守判定。返却は `{show, message}` のみ） |

### 場面別 LLM モデル選択 `/api/admin/llm-models`（`routes/llm_models.py`、M層 / migration 061）

モデル決定の正本は `core/llm_policy.py`。解決順序は 呼び出し引数 > 実行時 override > user 行 >
system 行 > `*_LLM_MODEL` env > tier 既定で、**選択はユーザーごとに保存される**。検証は
サーバ側 fail-closed（カタログ外・capability 不足・未知 scene は 422）。表示は実モデル名のみで
tier 名・金額は出さない。監査 `entity_type='llm_model_policy'`。詳細は
`docs/features/llm_model_selection_design.md`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/llm-models/catalog` | TEACHER | 選択肢 + 本人にとっての実効モデル（`scene` 未指定なら全 scene）。`catalog_available` でカタログ不在も正直に返す |
| GET | `/api/admin/llm-models/pipeline-stages` | TEACHER | 解析パイプラインの LLM ステージ一覧（`PIPELINE_STAGES` の順序 × `LLM_STAGE_NAMES` の交差）。各行に `feature`（`pipeline:<stage>`）/ `label` / `vision` / `effective` |
| GET | `/api/admin/llm-models/policies` | SYSTEM_ADMIN | システム既定一覧（各行に `is_feature_level`＝ステージ別上書き行かどうか、と `label`） |
| PUT | `/api/admin/llm-models/policies/{scene_key}` | SYSTEM_ADMIN | システム既定の設定・変更 |
| DELETE | `/api/admin/llm-models/policies/{scene_key}` | SYSTEM_ADMIN | システム既定の解除（行なしは 404） |
| PUT | `/api/admin/llm-models/my-policies/{scene_key}` | TEACHER（user_id は認証ユーザー固定） | ユーザー別既定の設定・変更 |
| DELETE | `/api/admin/llm-models/my-policies/{scene_key}` | TEACHER（本人の行のみ） | ユーザー別既定の解除（行なしは 404） |

### discuss 観測基盤（`routes/discuss_observation.py`、migration 060）

discuss モードの Phase 3 着手判断を実測ゲートで行うための観測層。本文非含有・仮名化で、
学習者に数値を見せる API は作らない。削除 API は無い（append-only）。詳細は
`docs/features/discuss_observation_design.md`。

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/learning/discuss/metric-events` | 要ログイン（本人記録） | discuss UI 操作イベントの取込（1リクエスト最大20件、語彙はサーバ側ホワイトリスト検証で未知は 422）。フロントは fire-and-forget 前提で、レスポンスは件数のみ |
| GET | `/api/admin/discuss/observation-status` | SYSTEM_ADMIN | 蓄積状況 + 分析開始の参考目安（`criteria` / `ready_for_analysis` は表示専用。自動ゲートにしない） |
| GET | `/api/admin/discuss/observation-dump` | SYSTEM_ADMIN | 分析用ダンプ（`format` は `tar.gz` / `zip`、それ以外は 422）。取得を `entity_type='discuss_observation'` で監査 |

### エクスポート（`routes/export.py`）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| POST | `/api/courses/{course_id}/export-bundle` | TEACHER | コース一式のエクスポート ZIP 生成・ダウンロード |
| POST | `/api/documents/{document_id}/export-bundle` | TEACHER | ドキュメント一式のエクスポート ZIP 生成・ダウンロード |
| POST | `/api/documents/{document_id}/import-bundle` | TEACHER + document 編集権限（不在・権限なしは 404） | export bundle（zip・schema 0.3.0 以上）の取り込み。query `dry_run`（既定 true・書き込み 0・検証結果と件数の事実を返す）/ `replace`（既定 false。live 行がある document へは 409）。取り込み行は常に `teacher_review_required` / `candidate` 始まり（承認は継承しない）。stable_key は取り込み先で再計算。監査 `entity_type='import'`。正本 `docs/features/knowledge_transfer_design.md` §4 |

束の JSON-LD 化（`ro-crate-metadata.json`・各項目の `stable_key` / `knowledge_object_id`・manifest `export_schema_version` 0.3.0）も同設計書 §4.1。

### 参照の健全性 `/api/admin/documents/{document_id}/reference-health`（`routes/reference_health.py`）

| メソッド | パス | 権限 | 説明 |
|---|---|---|---|
| GET | `/api/admin/documents/{document_id}/reference-health` | TEACHER + `_ensure_document_viewable` | DB live 行の参照整合（グラフノード→主張 / component→主張・式 / 主張→出典チャンク / 学ぶ単位→各表）をその場で検査して返す。`{status: ok|broken|unchecked, checked_at, facts[], details{kind: [{ref, from_label}]}}`。読み取り専用・保存しない・数字を書かない。解析完了時の同じ検査結果は run の `stage_outputs.reference_health` に残り、`GET /api/admin/materials` の `reference_health {status, checked_at}` に投影される。正本 `docs/features/knowledge_transfer_design.md` §6 |

---

## 4. 非同期処理パターン

重い処理（教材アップロード解析・スクリプト/音声バッチ生成・再抽出）は次の形を取ります。

```
クライアント         api-server                  background_tasks
   │  POST .../upload  │                              │
   │ ───────────────▶ │ 202 { task_id } を返す       │ INSERT (pending)
   │ ◀─────────────── │                              │
   │                  │  別スレッドで処理 ──────────▶ │ processing → completed/failed
   │  GET /tasks/{id} │                              │
   │ ───────────────▶ │  状態を返す                  │
```

`services.py` の `create_background_task` / `update_background_task` / `get_background_task` が状態を管理し、
`document_analysis_runs` の進捗も合わせて返します。

---

[← データモデル](../architecture/data-model.md) ｜ 次へ: [コアエンジン →](core-engine.md)
