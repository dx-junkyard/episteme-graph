# 学習機能（学生UI）

[← ドキュメント目次](../README.md)

> **更新注記（2026-08-14）:** discuss モード（§3.8）・理解サイクル（§3.9）・
> 検証状態の事実併記（§3.10）を追補した。他の節は 2026-07-18 時点の記述で、
> 残る差分は CLAUDE.md の該当節を参照。
> **更新注記（2026-08-15）:** わたしの記録（§6.5、主権台帳v1）と帰還の扉（§3.11）を追補した。
> **更新注記（2026-09-03）:** 実装（`frontend/public/index.html` / `app.js` / 各モジュール）と
> 照合し、論文の海（§5.5）・論文の位置と推定の糸（§5）・共有版の削除予定バナー（§2.4）を
> 追補、わたしの地図のタブ構成（§6、4→3 タブ）と音声・レクチャーのボタン表記を実装に合わせた。

学生向け学習 UI の機能を、画面と裏側の API の両面から解説します。
実装: `frontend/public/index.html` + `frontend/public/js/app.js`（ES6+ SPA）+ 分離モジュール
（`discuss.js` / `reconstruction.js` / `personal-map.js` / `personal-map-home.js` /
`my-records.js` / `corpus-sea.js` / `landscape-layer.js` / `atlas-threads-layer.js` /
`atlas-overlay.js` ほか。読み込み順は `index.html` 末尾が正）。
バックエンドは `/api/learning/*` と `/api/me/*`（[API](../backend/api.md)）。

---

## 1. 3 パネルレイアウト

| パネル | 内容 |
|---|---|
| 左サイドバー（260px） | 学習パス（章→トピックのツリー、進捗ドット: 完了🟢/進行中🔵/ロック⚫）、概念マップ（習得/学習中/未来） |
| 中央 | RAG チャット UI + レクチャーコンテンツ表示領域。トピック教材チャンクをチャット上部に表示 |
| 右パネル（300px） | Context / Progress / Sources タブ（前提知識・誤解・学習支援ヒント、章進捗、PDF 出典） |

主要 state（`app.js`）: `token / role / courseId / course(マスター) / personalLayer(誤解・アンカー) / currentTopicId / chatMessages / topicMaterial / learningSupport` に加え、`lastGrounding / lastSources / lastOverallTier`（出所・出典表示）、`interestTraces`（問いの軌跡）、`tensionDigest / tensionDeferred`（違和感ダイジェスト）、`topicHasAudio`（レクチャー音声の有無）。

### 1.1 トップバー

| ボタン | UI アンカー | 内容 |
|---|---|---|
| グループ | — | グループ一覧・招待の承諾（未処理の招待があるとバッジ） |
| 地図 | `topbar.atlas` | 分野の地図オーバーレイ（§5） |
| わたしの地図 | `topbar.my-map` | 個人知識ネットワークの最上位パネル（§6） |
| わたしの記録 | `topbar.my-records` | 痕跡の主権台帳（§6.5） |
| ❓ 使い方 | `topbar.inspect` | **インスペクト・モード**の ON/OFF トグル |

「❓ 使い方」は押した瞬間に質問を送るボタンではなく、ON の間だけ `[data-ui-anchor]` を
持つ UI 部品にホバーするとマニュアル節をツールチップ表示するモードになる（正本:
[learning_ui_inspect_hover_design.md](learning_ui_inspect_hover_design.md)）。
配信は `GET /api/learning/help/ui-anchors`（ログイン後 1 回だけ取得）、対応節が無い部品への
ホバーは `POST /api/learning/help/ui-anchor-events` に記録して未整備の発見に回す
（捏造で埋めない）。アンカー ID の正本は `backend/core/help_kb/ui_anchors.py`
（値は必ず `docs/manual/student/` の節を指す。teacher / system_admin 側は構造的に参照しない）。
インスペクト ON のまま入力欄・音声で発話すると、その発話は無条件に使い方ルート
（`support_action="usage_help"`）へ確定し、マニュアル本文の素通し + 出典（`manual_citations`）で
答える（テキスト経路は **LLM 0 回・利用回数を消費しない**）。OFF のときも、使い方らしい
質問は非 LLM の pre-route で同じ経路に入る。無ヒットは固定文で正直に返す（捏造しない）。

### 1.2 概念マップ — 記号は出さない

左サイドバーの概念マップ（`app.js` の `course.concepts` 描画）に**数式の記号は出さない**。
コース登録時（`POST /api/learning/courses`）に `name` / `children[]` を記号判定
（A層 `is_symbol_like_concept_name` = P0-3 に委譲する `core/course_data.py::
is_symbol_concept_name`）で振り分け、記号は概念マップから外す。**外した名前は捨てず**
`learning_courses.data.excluded_symbol_concepts` に残るが、学習者向け DTO
（`LearningCourseDetail`）には出ない。記号そのものは `knowledge_symbols` /
symbol_registry が正本で、教材の数式をタップすれば §3.13 の「直前の定義」から辿れる。

正本: [claim_concept_grounding_design.md](claim_concept_grounding_design.md) §8 / CG5・CG6。

---

## 2. コース受講と進捗

| 機能 | 仕組み | API |
|---|---|---|
| コース一覧 | 「自分のコース」と「受講可能なコース（公開テンプレート）」を分けて表示 | `GET /api/learning/courses` |
| 受講登録 | 公開テンプレートをクローンせず、`learning_states` に1行 INSERT して個人の学習状態を作成 | `POST /api/learning/courses/{id}/enroll` |
| コース読込 | マスター + 個人レイヤーを取得 | `GET /api/learning/courses/{id}` |
| 進捗 | 章ごとの完了状況、セッション履歴 | `GET /api/learning/courses/{id}/progress` |
| トピック教材 | コンテキスト用にチャンクを取得 | `GET .../topics/{tid}/material` |

> マスター（不変）と個人進捗（可変）の分離は [データモデル](../architecture/data-model.md#重要な設計パターン) を参照。

### 2.1 受講登録の確認ダイアログ

コース選択で「受講可能なコース」を選んでも即時には受講登録しない。確認モーダル
（`app.js` の受講確認オーバーレイ。コースタイトル + `description` を提示し
「受講する / キャンセル」）を経てから `POST .../enroll` を呼ぶ。キャンセル時は
select を元の値へ戻し、失敗時はモーダル内にエラー表示して再試行できる。

### 2.2 コース完了カード（サーバー正本の完了判定・確定は本人）

確認問題（設問は `GET .../topics/{tid}/material` の `check_questions` から選ぶ）の
`POST .../topics/{tid}/check` は**合否を返さない**（2026-09-10 是正 F1。正本は
`backend/core/check_review.py`）。LLM は `answer_requirements` の各要素について「回答で触れられて
いる / 触れられていない可能性 / 不明」の観点を並置し、模範解答・解説を開示するだけで、
`passed` フィールドは存在しない。トピック完了の確定は本人の 1 タップ
`POST .../topics/{tid}/check/self-check`（body `self_check ∈ {agreed, disagreed, verdict_wrong}`、
語彙外は 422）に移り、`agreed`（「合っていた」）のときだけサーバーが
`services.record_topic_check_pass()` で **`learning_states.progress_data`** に永続化する
（2026-09-28 是正 IK-0399: `disagreed`「違っていた」は本人の見立てが要件と合わなかったという申告で、
完了にしない。レスポンスの `notice` に事実文 `label_vocab.CHECK_SELF_CHECK_DISAGREED_NOTICE` を返す。
当初の「違っていたが先へ進むと決めた」という読みはボタンの文言から読み取れなかった）:

- `progress_data.completed_topics`（topic_id → 確認を終えた時刻 ISO8601。既存タイムスタンプは上書きしない）
- 全トピックを終えたときに `progress_data.course_completed_at` を一度だけ設定

`disagreed` / `verdict_wrong`（「観点がおかしい」）は完了させず進行も止めない（トピックはロック
表示でも開ける。本人が書き直して改めて「合っていた」を押せば完了する）。観点は出題の**全要素に
1件ずつ**付く（IK-0409: LLM が一部しか返さなくても `check_review.fill_missing_requirements` が
`unclear` +「この要素についての観点は得られませんでした。」で補う）。観点文・解答例・解説は受講者の
回答と同じ言語で書かせ（ラテン文字が大半の回答には「英語で書く」を明示）、英語の判定語
（correct / wrong / score / grade 等）も日本語の判定語と同じく観点文から落とす。並置の固定文
（「あなたは「…」と述べました。」等）は UI の言語（日本語）のまま。LLM 失敗時は 200 + `degraded: true` + 固定文「AI の観点提示ができませんでした。出題の
要件と自分の回答を見比べてください。」に縮退し、**判定を生まない**（旧「40 字以上で合格」の
フォールバックは撤去）。不合格時に回答逐語を `student_stumble_events` へ記帳していた経路も撤去した
（AI の判定を学習者の属性として書かない）。

self-check レスポンスの `course_completed` / `completed_topic_ids` が**サーバー正本**で、
フロント（`app.js` の `showCourseCompletionCard`）は `course_completed === true` のときだけ
「全トピックを学習しました」と断定する（「次のトピックが無い」ことだけで完走と断定しない。
未確認なら「まだ確認を終えていないトピックがあります」に縮退 — fail-closed）。カードは
事実文のみ（数値・スコア・祝祭演出なし）で、「他のコースを見る」「わたしの地図を見る」
（`PersonalMapHome.open()`）への導線を添える。

### 2.3 確認問題の並置と自己確認（採点しない）

確認問題モーダル（`app.js::openCheckModal`）の出口は3つ — 「回答する」／
「AIと議論して理解を深める」（UI アンカー `check.discuss`。書きかけの回答と並置結果を捨てずに
議論へ持ち出す）／弱いリンク「今回は確認せず次へ進む」（同 `check.skip`。押し付けないための
逃げ道なので API を呼ばず痕跡も残さない）。

`/check` の応答は `{advisory: true, observations[{requirement, status, statement}], covered[],
not_mentioned[], statements[], model_answer, explanation, answer_requirements, degraded,
self_check_required, ...}`。フロントは要件との並置（触れられている / 触れられていない可能性）を
一等地に出し、解答例・解説は `<details>`（「解答例と解説を読む」）に畳む。その下に R層の
自己確認と同型の問いかけ「あなたの見立てはどうでしたか？」と 3 択
**「合っていた」／「違っていた」／「観点がおかしい」**を置く（前 2 つはどちらを選んでも
「この確認を終えた」という同じ記録になることを補足行で明記）。

- 3 択を押すまで完了せず、押す前の主ボタンは「もう一度答える」（REVISE）。押した後は
  `data-advance="true"` の「次へ進む」／最終トピックでは「確認を終える」に切り替え、既存の
  data-advance 経路（地図 cue・完了カード）に合流させる。**自動遷移しない**。
- 提出した回答は `readOnly` で残す。確認を終えたあとに「今回は確認せず次へ進む」は事実で
  なくなるため、スキップ導線は取り除く。
- UI 文言から「合格 / 不合格 / 正解 / 採点」の語彙を使わない
  （`test_check_juxtaposition_ui_static.py` が固定）。

**確認後の深掘りは壁打ちモードにしない。** `check_scaffold`（解答そのものを出さず要素の
説明と問いかけに留める拘束）は「まだ答えを組み立てていない学習者」のための拘束なので、
自己確認後の議論では `state.checkScaffoldActive = false` として通常のチャット（教材にもとづく
RAG 応答）で送る。

### 2.4 共有版の削除予定バナー（V層）

受講中のコースが削除予約されている場合、コース読込時に主カラム（`.mn`）先頭へ
一行バナーを出す（`app.js::showVersionNoticeBanner`）。取得は
`GET /api/learning/courses/{id}/version-notice` で、`lifecycle === 'pending_deletion'`
のときだけ描画する。

- 文面は事実文のみ（「このコースは {日付} 以降に削除される予定です。それまでは通常どおり
  学習できます。」＋所有者が入力した理由。期限が取れないときは「近日中に」へ縮退）。
- コース本体の削除予約に加え、**元教材の削除予約**（教材の purge はそれを参照するコースを
  巻き添えにする）もサーバー側で検出して同じ通知に載せる。
- 取得失敗・版未発行は何も出さない（fail-open。学習を止めない）。学習者側に版のピン留め
  （adopt）UI は無い — 版の取り込みは教員側の操作（[管理機能](admin.md)）。
- ログアウト・コース離脱で必ず除去する（`removeVersionNoticeBanner`）。

---

## 3. RAG チャット

- 送信ボタンは「質問」1 つに統合済み（旧「教材に沿って質問」「自由に質問」の 2 ボタンは廃止。
  `intent_mode` の on_path / explore は寄り道状態からフロントが自動判定して送る内部値）。
- 送信: `POST /api/learning/courses/{id}/topics/{tid}/chat`（`message` + `history` + 任意のアクション payload）
- 応答に含まれるもの:
  - `answer`（Markdown、末尾にドリルダウンリンク `[〇〇について詳しく聞く]`）
  - `next_actions`（「学習に戻る」「詳細を続ける」などをボタン化）
  - `support_mode` / `status_label` / `origin`
  - `content_grounding`（出所: 教材 / 別の資料 / モデル生成 — 下記）
  - `stance`（どの様相で答えたか — 下記。RAG 応答のみ）
  - `course_update.personal_layer`（`misconceptions_by_topic`, `chat_anchors`）
- **誤解検出（AI は候補まで・是正 F5, 2026-09-10）**: 回答に訂正シグナル（`訂正：` 等の
  文字列一致・非LLM）が含まれると個人レイヤーへ **`status="candidate"`** で記録される
  （`services.detect_and_record_misconception` → `core/personal_graph/graph_data.py`）。
  「誤解」として確定するのは本人の3択
  `POST /api/learning/courses/{id}/topics/{tid}/misconceptions/{entry_id}/review`
  （`decision ∈ {agreed, disagreed, verdict_wrong}` — R層の自己確認と同じ語彙。語彙外は 422）
  だけで、却下は行を消さず `dismissed` へ遷移する（P4）。遷移の可否判定・監査は
  `core/candidate_flow.py`（`entity_type='misconception'`）。トピックのバッジは
  確定件数（`⚑ N`）と未確認の候補あり（数字なしの `⚑`）を区別し、進捗の
  「確定した誤解メモ」には confirmed だけが入る。**per-topic 5件の上限は撤廃**
  （古い行を黙って消さない。表示は古い順に畳む）。
- **前提知識チェック**: 本人が「理解している」と答えていない前提があれば逆質問
  （`mode="prerequisite_review"`）。判定に使うのは本人の明示的な答えの記帳だけで、
  チャット履歴（接触の痕跡）は使わない。前提の**説明**は
  ①同コースのトピック → ②本人が閲覧できる資料 → ③どちらにも無ければ AI の説明
  （`content_grounding="model_generated"` + 閉世界の事実文）の3段で解決する
  （詳細は [../backend/rag-chat.md](../backend/rag-chat.md) §①/①-b）。
- **確認問題**: `POST .../topics/{tid}/check`（設問は `GET .../topics/{tid}/material` の
  `check_questions`）で要件との並置を得て、`POST .../check/self-check` の本人の 1 タップで確認を終える（§2.2）。

### 回答の出所表示（content_grounding）
回答バブル下部と出典タブのバナーに、回答が何に基づくかをバッジで表示します
（`app.js` の `GROUNDING_META` / `groundingBadge()`）。

| 値 | 表示 |
|---|---|
| `course_material` | 教材から回答 |
| `other_material` | 別の資料から回答 |
| `model_generated` | AI の一般知識（出典なし） |

`tier`（教員承認状況のバッジ）とは別軸です。判定ロジックは [RAG チャットフロー](../backend/rag-chat.md#4-出所判定content_grounding)。

### 様相（stance）— どう話すかを選ばせない

話しかける前に「話し方」を UI の語彙で選ばせるのをやめ、**会話の調子（様相）は当該発話から
サーバが読みます**（正本:
[learning_chat_entry_unification_design.md](learning_chat_entry_unification_design.md) LC1〜LC8）。
入力欄は 1 つのままで、`intent_mode` の値集合も増えていません。

- **雑談は拒否しません**。雑談めいた発話には、根拠の一線（RAG 検索・tier・
  OutOfSourceGuard・`content_grounding`）を保ったまま**気軽な調子で**応じます。
  テキストでは数式（LaTeX）と `[出典N]` もそのまま使います。
- **推定するのは調子だけ**です。検索範囲（discuss のスコープ）・予想を先に聞く形
  （理解サイクル）・楽屋（記録の私有化）・確認問題の壁打ちは、**本人の明示操作のまま**
  切り替わりません。「議論として続ける」も推定では起きません（入口は二枚看板のまま）。
- **推定したことは隠しません**。応答の `stance` に
  `{stance, source, label}` が入り（`source` は `explicit` = 明示 / `inferred` = 推定、
  `label` の正本は `core/label_vocab.py` の `LEARNING_STANCE_LABELS`）、
  推定で調子が変わった往復だけ回答の下に事実の 1 行が出て、1 タップで聞き直せます。
  **確信度・当たり外れのような数値は出しません**。
- **学習者モデルは作りません**。推定の入力は当該発話と画面の明示状態だけで、過去の
  産出・正答率・滞在時間・前の往復の様相は使わず、セッションを跨いで持ち越しません
  （UC5 沈黙適応をしない）。

### いま画面で見ているものを踏まえて答える（構造 grounding）

教材上で範囲選択した箇所と、いま開いている ⚓ チップ（論理要素 / 主張 / 式 / 図）が、
回答を作るときの手がかりとして使われます（正本:
[assistant_screen_adapter_design.md](assistant_screen_adapter_design.md) §11 / 実装記録 §11.15。
裏側の合流点は [../backend/rag-chat.md](../backend/rag-chat.md) §④-b）。

- 画面が送るのは**参照だけ**（種別と ID・表示中のトピックとスライド・表示モード・チップの
  題名まで）。**画面に描かれた本文を送りません**。中身はサーバが、これまでと同じ
  学習者向けの見え方（数値・内部 ID を出さない／本人が読める資料だけ）で組み立てます。
- 範囲選択した文はそのまま引用として渡り、**表示中の教材と一致したかどうかが必ず併記**
  されます（一致しなくても、選んだ事実は落としません）。
- **検索の範囲は広がりません**。「論文と議論する」のスコープ・予想を先に聞く形・楽屋・
  確認問題の壁打ちは、これまでどおり本人の明示操作のままです。
- **予想を先に聞く場面（理解サイクルの Elicit）では、主張や検証の事実は渡しません**
  （答えを先に手渡さないため）。気軽な調子の応答でも構造の事実は足さず、選択した箇所だけを渡します。
- 検証記録について言えるのは「このコーパスの中では検証記録がありません」までで、分野全体の
  話には広げません。AI が推定した位置づけは「AIによる推定（未確認）」のラベル付きのまま渡ります。
- **画面で何を見ていたかは保存しません**（履歴にも痕跡にも残りません）。外部の AI に何が
  送られるかは [マニュアルの §18](../manual/student/02-student.md#disclosure) にも明記しています。

#### 検索で当たった箇所の構造

質問に答えるために教材から探し出した箇所（回答の下に出る〈出典N〉）について、その箇所に
**解析で切り出してある主張**と、それが**論文の理論の骨格のどの段階に置かれているか**も、
同じやり方で手がかりとして渡ります（正本:
[knowledge_transfer_design.md](knowledge_transfer_design.md) §5）。画面で何も選んでいなくても
働きます — 入口が「何を見ているか」ではなく「どこが検索に当たったか」だからです。

- 渡るのは、出典ごとに**主張の本文（先頭だけ）とその種類**が最大2つ、それが骨格に
  掛かるときは**段階の名前**が1行。件数・一致度のような数値は出しません。
- **探した範囲は広がりません**。「論文と議論する」でスコープを広げていないかぎり、
  構造も同じ範囲の資料からしか引きません。
- **予想を先に聞く場面（Elicit）と気軽な調子の往復では渡しません**（答えを先に手渡さない
  ため／短い会話と事実の列挙が衝突するため）。
- **AI への問い合わせ回数は増えません**。見え方も、これまでの回答・出典の出方と変わりません。

### 回答の逐次表示と停止（ストリーミング）

回答を**書かれている途中から読める**経路があります（正本:
[llm_response_streaming_design.md](llm_response_streaming_design.md) ST1〜ST9 / §12 実装記録。
裏側は [../backend/rag-chat.md](../backend/rag-chat.md) §④⑤）。**運用の既定は off**
（`LEARNING_CHAT_STREAMING_ENABLED`）で、off のときは従来どおり完成した回答が一度に出ます。
サーバがこの経路を配っているかは `GET /api/learning/client-features` の 1 値で決まり、
学習者に設定項目は出しません。

- **逐次表示中はプレーンテキスト**です。数式・出典チップ・ドリルダウン・鏡ブロック・
  帰属確認の 1 タップは、**回答が届き切った後に一度だけ**従来と同じ形で描き直されます
  （途中の半端なマークダウンを見せないため）。
- **送信ボタンが生成中だけ「停止」になります**。押すと生成を止め、**その往復は記録に
  残りません**（履歴にも問いの軌跡にも残らず、書いた文面は入力欄へ戻ります）。
  画面には「途中で止めました。この応答は記録に残していません。」とだけ出ます。
- **止めても回答が届き切っていた場合は、その回答が残ります**（サーバ側で保存が済んでいる
  往復を、画面の都合だけで消さないため）。
- **読み返している最中に画面を引き戻しません**。自動スクロールは、すでに一番下の近くを
  見ているときだけ働きます。
- **経路が変わっても答えの中身は変わりません**。出所バッジ・出典・`out_of_source` の注意書き・
  誤解メモ・痕跡の記録は、完成した回答に対してこれまでどおり行われます。
- **音声（ハンズフリー）・気軽な調子の往復・書き直し（✏️）・ボタンからの質問は従来どおり**
  一度に届きます。途中でつまずいたときも、これまでと同じ 1 つの吹き出しが
  「AI 応答を生成できませんでした…」に置き換わります。
- **速度・残り回数・かかった時間のような数値は出しません。**

裏側の流れの詳細は [RAG チャットフロー](../backend/rag-chat.md)。

---

## 3.5 ハンズフリー音声会話（カジュアル対話モード）

チャット入力欄の「🎤 音声で話す」ボタン（`#voice-mode-btn`、UI アンカー `composer.voice`）で
「気軽に話せる先生」との音声会話を開始します（`app.js`）。

1. MediaRecorder + WebAudio の無音検知（発話後 ~1.4 秒の沈黙）で発話を自動区切り
2. `POST /api/learning/voice/transcribe` で Whisper 文字起こし
3. `intent_mode='casual'` でチャット送信（意図分類・前提知識ゲート・誤解検出をバイパスし、
   短い会話調で応答。RAG 検索・tier・OutOfSourceGuard はそのまま → [RAG チャットフロー](../backend/rag-chat.md#3-インテントモードon_path--explore--casual--discuss)）。
   読み上げ向きの本文（2〜4 文・記号なし・LaTeX なし）になるのは**音声モードのときだけ**で、
   テキストで気軽な調子になった往復は数式・出典をそのまま使います（上記「様相」）
4. 応答を `POST /api/learning/voice/speak`（TTS, MP3）で再生（再生中はマイク停止、終了で聞き取り再開）
5. 応答の第 1 根拠チャンク（`sources[0].chunk_id`）を `GET .../source-chunk/{chunk_id}` で取得し、
   ボイスパネルに「いま話している題材」として教材表示

状態表示（「聞いています…」「文字起こし中…」「先生が話しています…」）付き。
interest_traces 記録と tension プレフィルタは通常どおり効きます（payload に `casual: true`）。

---

## 3.6 違和感（tension）ダイジェスト

対話ログから TensionMiningAgent（B層）が検出した「理解した上での引っかかり」の**候補**を、
進捗タブに「引っかかりの気配」カードとして提示します（`app.js` の `renderTensionDigestCard()`）。

- 取得: `GET /api/learning/courses/{id}/tension/digest`（本人のみ・candidate・最大 3 件。confidence 数値は見せない）
- 本人の操作: **そう、これ**（confirm → 自分の言葉で言い直すと articulated）/ **違う**（dismiss）/ あとで
- 確定した tension は「問いの軌跡」に昇格し、グラフ上の node/edge への接続（connect）もできる
- 教員・管理者は個別の tension 行にアクセスできない（k-匿名化された集計のみ）

検出パイプラインの詳細は [RAG チャットフロー](../backend/rag-chat.md#5-tension-プレフィルタと-tensionminingagentb層)。

---

## 3.7 チャットメッセージの書き直し・削除（truncate セマンティクス）

学習者は自分の入力メッセージを **書き直し（✏️）／以降削除（🗑）** できる（`app.js`。
id を持つ user バブルにのみボタンを出し、送信中は出さない）。どちらも
「そのメッセージ以降の往復を捨てる」**truncate セマンティクス**で統一されている。

- **書き直し**: ✏️ で本文を入力欄へ戻し `editingMessageId` を立てる。送信時に
  `LearningChatRequest.replace_message_id` を添えると、サーバーは
  `services.truncate_chat_and_supersede()` で正本履歴を当該メッセージ位置で切り詰めてから、
  新しい本文を同じ位置から通常フローで再処理する（誤解検出・tier・grounding は自然に再実行）。
  クライアント履歴も同位置で truncate する。トピック切替で編集状態は解除。
- **削除**: 🗑 で確認の上
  `DELETE /api/learning/courses/{id}/topics/{tid}/chat/messages/{message_id}` を呼ぶ
  （同じ truncate、再送なし。履歴が空になれば行削除）。
- **派生痕跡の後始末（P4）**: 取り除いたメッセージ由来の `interest_traces` は削除せず
  `status='superseded'` へ遷移し、以降の tension / anchor worker・ダイジェスト・
  問いの軌跡ビューから除外される。

---

## 3.8 「論文と話す」（discuss モード）

トピックを順にたどらず、コースのソース論文と最初から議論するモード
（`intent_mode='discuss'`。正本: [discussion_mode_design.md](discussion_mode_design.md)
DM1〜DM8 / 対話の進め方は
[discuss_dialogue_alignment_design.md](discuss_dialogue_alignment_design.md) DA1〜DA6）。
会話は予約疑似トピック `_discussion`（表示ラベル「論文との議論」）の上で行われ、
新テーブル・新チャットエンドポイントは持たない。

### 入口 — 二枚看板
サイドバー上部（コース非依存の「🌊 論文の海」入口の直下。§5.5）に
「**順番に学ぶ**」（現行の逐次型・無変更）と「**論文と議論**」を
同じ視覚的重みで並べたセグメントコントロール（`app.js` の `discuss-mode-switch`。
UI アンカー `sidebar.mode-sequential` / `sidebar.mode-discuss`）。入口はここに一本化されており、
チャット欄の常設リンク「もっと自由に話す」は重複のため廃止済み。discuss は
**寄り道（explore）ではない** — 復帰バナー・「寄り道」語彙は出さない。

### 検索スコープ 2 段（`discuss_scope`）
入力欄上部の discuss バー（`#discuss-scope-toggle`、UI アンカー `discuss.scope-toggle`）で

| 値 | 表示 | 検索対象 |
|---|---|---|
| `course_sources`（既定） | このコースのソース論文 | コースの `sources[]` が指す document のみ |
| `all_visible` | 閲覧できる周辺資料まで | 本人が閲覧可能な document 全体 |

を切り替える。**該当チャンクが 0 件でも他スコープへ無断で広げない**（DM1）。
選択状態そのものが出所の正直さの UI になる。判定・fail-closed の詳細は
[RAG チャットフロー](../backend/rag-chat.md#35-discuss-モードの分岐)。
音声会話（§3.5）は discuss では無効で、その旨を近傍に事実文で示す。

### 開幕画面 — 白紙のチャット欄で始めない
`GET /api/learning/courses/{id}/discuss/opening`（**LLM 0 回・読み取り専用**。
`core/discuss/opening.py`）を教材区画に描画する（`discuss.js`）。返るのは:

- `course_focus` — 教員が任意入力した「このコースで議論したいこと」（AI 生成なし）
- `documents[].thesis` — この論文が答えようとした問い / 中心命題 / 支持構造チップ /
  「別の見方」（出所ラベル「AI が提示した別の定式化（出典との対応は未確認）」付き）
- `documents[].backbone` — TheoryOperationGraph の main 層を theory stage 順に。
  ノードから対話を始められる
- `documents[].discussion_seeds` — 解析パイプラインが生成し**教員が承認した**
  「議論のきっかけ」（承認 0 件の document ではキー自体が付かない）
- `fragile_points` — 脆い箇所を**主語ごとに分けて**提示（「この論文が確かめていないこと」＝
  D層の未検証合意 / 「まだ確認できていないところ」＝解析が裏づけを取れていない箇所）

すべて事実文で、confidence・件数・網羅率などの数値は一切返らない（DM6）。
会話が始まると開幕カードは畳まれ、`開く / たたむ` トグル（`#discuss-opening-toggle`）で
開き直せる（対話ファースト）。開幕画面末尾には「最初の一手」の定型チップ（押すとその文が
そのまま送信される）、AI 応答のたびに分岐チップ「🔎 深掘り / 🧭 横展開」が付く。

### 図で見る（論文の図解・PV層）
正本は `docs/features/paper_visual_explainer_design.md`（PV1〜PV10・§9.4 再生・§10.2 画面）。
開幕 DTO の `documents[].visual_plates`（教員が承認した図 + 出所ラベル「AI による図解（未確認）」と事実文
`unreviewed_notice` を付けた承認前の図 — 照合が行われ指摘が付かなかった候補だけ。オーナー裁定 PV-O1。
出せる図が無い document ではキー自体が付かない）を、論文の区画の「議論のきっかけ」の後に **既定で閉じた `<details>`
「図で見る」**として出す（`discuss.js::renderVisualPlatesSection`）。開いたときに共有レンダラ
`frontend/public/js/paper-plates.js`（`window.PaperPlates.render`）で 6 型（glance / chain / lanes /
comparison / range / premises）を縦に描き、「▶ 音声解説つきで再生」が
`PaperPlates.openPlayer` のスライド再生を開く。

- 描画は**文字を `textContent`・数式だけ KaTeX**（`$…$` と `latex` の欄。描けなければ素の文字）。
  仕様の文字列を `innerHTML` に入れない（PV3）。図ごとに題 → 図 → 説明文 → 論文の節 → 注記、
  出所ラベルは DTO の `label`（「教員確認済みの図解」）。役割の色の凡例は
  `label_vocab.PLATE_ROLE_LABELS` の逐語ミラー。
- 再生は開くだけでは鳴らない（再生ボタンで始まる・PV9）。音声は図ごとに初回だけ
  `GET /api/learning/courses/{course_id}/visual-plates/{plate_id}/audio`（document 直付けの開幕は
  `GET /api/learning/documents/{ref}/visual-plates/{plate_id}/audio`）を呼んでメモリに持つ。
  `has_audio` が偽・404・再生拒否の図は字幕とタイマーで進み「音声なし（字幕で進みます）」を出す
  （時間換算はレクチャー再生 `simulatePlayback` と同じ値）。残り時間・割合・視聴の記録は作らない。
- 開幕は送信のたびに描き直されるため、本人が開いた「図で見る」だけをメモリで覚えて
  開いたまま描き直す（保存しない）。アンカーは `discuss.visual-plates` /
  `discuss.visual-plates-play`。ガードレールは `test_paper_plates_ui_static.py`。
- **音声解説つきの動画**（§17・migration 100）: 開幕 DTO の `documents[].visual_video = {"available": true}`
  （教員が作った動画が在り、いまの承認済みの図と一致するときだけキーが付く）のとき、「図で見る」の中、
  「▶ 音声解説つきで再生」の隣に「🎬 動画で見る」（`discuss.visual-video-play`）と事実文「動画に入っているのは、
  教員が確認した図だけです。」を出す（`discuss.js::renderVisualVideoEntry` / `bindVisualVideo`）。押したときに
  1 回だけ `GET /api/learning/courses/{course_id}/documents/{document_id}/visual-video`（document 直付けの開幕は
  `GET /api/learning/documents/{ref}/visual-video`）を `fetch` → `blob` で読み、全画面のオーバーレイに
  `<video controls>`（自動再生しない・閉じるボタンと Esc・閉じたら object URL を解放）。失敗・404 は
  「動画を取得できませんでした。」の 1 行で、区画はそのまま使える。視聴を記録しない・ポーリングしない。
  ガードレールは `test_visual_explainer_video_ui_static.py`。

### 対話 — 歩調合わせ（revoice / uptake）
discuss 専用のシステムプロンプト（`_get_discuss_system_prompt`）が発話タイプ別に応じる:

- **質問には即答**（出し惜しみせず、要約でなく完全な形で）
- **解釈・立場の表明には言い直し（revoice）から** — 解説で応じず、学習者の読みを
  言い直して確認 → 論文の主張との重なりとズレを事実として並べる → **どのズレから
  検討するかを学習者が選ぶ**
- **詰まりには一点だけの足場かけ**
- 回答末尾には、学習者の直前の発話を引用・組み込んだ固有の誘い（言い換え・予測・
  自己説明）か why / how / what-if の問い返しを**必ず 1 つ**添える（uptake。汎用の
  決まり文句は不可）

局面（係留 → ギャップの地図 → 共同検討）はプロンプトが自己管理し、**サーバに会話状態を
持たない**（migration 0）。

### 鏡面化（mirror） — 言い直しの視覚区別と訂正チップ

解釈表明・詰まりへの「言い直し」部分は、プロンプトが固定マーカー `〔鏡〕…〔/鏡〕` で
出力し、サーバ（`core/discuss/mirroring.py::extract_mirror`）が決定論抽出して
`LearningChatResponse.mirror = {text}`（optional）に正規化する（正本:
[seminar_brief_mirroring_design.md](seminar_brief_mirroring_design.md) §2/§3。
フロントに regex を書かせない — `extract_inline_actions` と同じ規律）。鏡文中の「」引用が
学習者の直前発話の逐語部分文字列でなければ鏡扱いせずマーカーだけ剥がして本文へ縮退
（再生成なし・P6）。フロント（`app.js` `renderMirrorBlock`）は AI 応答バブルの先頭に
`.mirror-block`（左ボーダー + 淡背景 + ラベル「AIによる言い直し」）で本人発話と視覚区別して
描画し（EX-3b⑤）、訂正チップ **[そのとおり] / [少し違う]** を添える。チップは入力欄への
文言プリフィル（「そのとおりです。」/「少し違います。」）+ フォーカスのみで **API は
呼ばない** — 送信は本人の通常発話として既存の tension/anchor digest の弁に流れる（§3
精査⑤・新しい確定経路を作らない）。鏡文は localStorage へ保存しない・そのまま再送信
しない（窓の外へ持ち出さない）。履歴に残ったレガシーマーカーは `renderAiContent` が
剥がして本文として表示する（鏡ブロックの再構成はしない＝許容劣化）。
「議論を終える」ボタン（`discuss.end`）／通常トピックへの切替／無活動 15 分
（ポーリングなし）で `discuss.js` が軽量パネルを出す。スキップ可・スキップしても痕跡は残る。

1. **今日の理解を自分の言葉で** — `POST .../discuss/reflection`（非LLM）。本人の一文を
   そのまま確定済み（`status='articulated'`）の tension として記録する。AI 候補を待たない
2. **今日話した内容を地図に置く（帰属カード）** — その日の tension / structure_anchor
   候補を confirm / dismiss。anchor カードは質問文の再掲ではなく「どこ（`anchor_label`）への
   **どの様相**（`doubt_type_label`）の引っかかりか」を提示し、違う様相へ 1 タップで
   訂正できるチップを添える。候補が 0 件でも「痕跡は残っており、後から『わたしの地図』で
   確認できます」の事実文を出す（接続（connect）は「わたしの地図」の既存導線から）
3. **持ち越し（LEAVE）** — §3.9
4. **再構成プローブ、あれば 1 問**（§7。出題対象の制約上「必ず 1 問」にはしない）

---

## 3.9 理解サイクル（Understanding Cycle）

「予測し → 差を見て → 理解を更新し → 問いを持ち越し → 時間をおいて再訪する」ループを
**opt-in の層**として既存機構の上に載せたもの（正本:
[understanding_cycle_design.md](understanding_cycle_design.md) UC1〜UC10。migration 0）。
既定の読書体験は変えない（UC1）・採点しない（UC2）・数値を見せない（UC9）・
セッション間に督促を作らない（UC4）。

- **精読モード**: discuss バーの `精読モード` トグル（既定 off。localStorage
  `eg_precision_reading:<courseId>`。サーバに学習者設定を持たない）。ON にすると
  「予想してから開く」が既定表示になるだけで、OFF でも小さなリンクから入れる。
- **OPEN**: 開幕画面の一枠（`discuss/opening` の optional キー `intention`）。
  初回は「この論文を、なぜ今開きましたか？」の任意一文、再訪時は**他の何よりも先に**
  前回の持ち越し問いを再提示して任意の再回答。記録は
  `POST /api/learning/courses/{id}/cycle/intention`（`role` =
  `opening_motive` / `carryover_question` / `revisit_answer`）。
- **ELICIT / DIFF**: タイトルだけを見て予想を書く →「あなたの予想」と「論文の骨格」
  （中心の問い ／ 中心命題）を**並置**し、任意の一行「予想と何が違いましたか？」を添える
  （判定・採点・一致度は出さない）。任意で
  「AI から問いをもらう」（`cycle_mode='elicit'`。解を提示せず問いを 1 つだけ返す）と
  「AI に違いの観点を出してもらう」（`cycle_mode='diff'`。断定しない候補提示）を使える。
  いずれも**既存チャットの 1 コールに相乗り**する内部値で、不正値は 422。
- **式スケール ELICIT**: R層カード内の選択式出題に `regime`（支配項・消える記号当て）と
  `next_step`（次の操作当て）を追加（§7）。出題は derivation_chain の近似・削減系
  operation の地点だけで、判定は従来どおり非LLM・決定論。
- **ANCHOR（軽量アンカー 4 ボタン）**: 教材区画下の常設ストリップ
  （`#quick-anchor-strip`、UI アンカー `material.quick-anchor`）とテキスト選択時の
  ポップオーバーに「気になる / まだ分からない / あとで戻る / 何かとつながりそう」。
  1 タップで確定（確認ダイアログを出さない）し、`POST .../cycle/anchor` が
  既存 structure_anchor の経路A（`learner_selected`・同期・非LLM）へ相乗りする。
- **LEAVE**: 着地画面の「次に持ち越すなら、どの問いにしますか？」。新規入力欄ではなく
  当日の本人の痕跡からの**選択リスト**（`GET .../cycle/landing-candidates`）＋自由入力 1 枠。
  旧持ち越しは行削除せず `superseded` へ遷移（UC6）。選ばなければ何も起きない。
- **REVISIT（帰り道の景色）**: 再回答の直後に、前回持ち越した時点の個人知識ネットワークと
  現在の導出結果の**構造差分**を肯定形の事実文（最大 3 件・数値なし）で返す
  （「あなたの地図に『…』が加わっています」など）。過去時点の不在は断言しない。

痕跡（`kind='intention'` / `'anchor_mark'`）は**本人のみ可視**で、問いの軌跡ビュー・
教員向け集約・tension / anchor の worker とダイジェストからは構造的に除外される（UC3）。

---

## 3.10 検証状態の事実併記（D層・SL層）

学習者側の D層／SL層は**読み取り専用**で、煽らず数値も出さない一行の事実として現れる。

- **出典タブの根拠カード**: そのチャンクに含まれる数式・claim について
  `GET /api/learning/courses/{id}/ledger/{target_type}/{target_id}` を引き、
  「この内容の検証スコープはまだ記帳されていません。」のような**一行の事実文**
  （＋記帳スコープ）を併記する。台帳未記帳（404）・取得失敗ならセクション自体を出さない
  （fail-closed。台帳を使っていないコースでは表示が一切変わらない）。記帳者 ID・
  生スコアは返らない。教材内の component チップから開く説明ポップアップにも
  同じ様式で併記する。
- **未検証の前提リスト**: 出典タブ末尾の「この分野の未検証の前提を見る」はプル型
  （開いた人だけが `GET .../open-assumptions` を読む）。疑義者の氏名は含まれない。
- **SL層（賭け金の台帳）**: 上記の台帳 API は「覆る条件」（反証条件）の事実文
  （種別・到達可能性の段階ラベル＋「教員の記帳」の出所ラベル）と支持線の一行も
  DTO に含めて返す（出典タブが併記する一行は `fact_line`）。
  discuss 開幕の「この論文が確かめていないこと」（§3.8）には、記帳状況が
  「何が起これば覆るかが記帳されている前提です。」「覆る条件はまだ定式化されていません。」
  のように一文で連結される。学習者からの反実仮想・晴れ間の閲覧・条件への異議は
  非スコープ（正本: [stakes_ledger_design.md](stakes_ledger_design.md) §8、
  D層の学習者導線は [doubt_layer_issues.md](doubt_layer_issues.md)）。

---

## 3.11 帰還の扉（書き置き・今日のあなたの言葉・欄外の印）

セッションの「間」を埋めずに、本人の再訪だけをトリガーとして前回の文脈へ戻す層
（正本: [return_door_design.md](return_door_design.md) RD1〜RD5。migration 不要）。
扉に出るのは**本人の言葉の逐語のみ**（RD1: AI 要約ゼロ）で、通知・督促・経過日数表示は
作らない（RD2）。書かなければ何も出ない（RD3）。すべて非LLM の読み時導出（RD4）・
件数や日数を数えない（RD5）。

- **書き置き（leave_note）**: discuss 着地画面の末尾に「未来の自分への書き置き」欄
  （任意・確認プロンプトなし）。保存は既存 `POST .../cycle/intention` に
  `role='leave_note'` で相乗り（`discuss.js`）。
- **「今日のあなたの言葉」トレイ**: 書き置き欄の脇の**既定畳み** `<details>`。開いたときに
  1回だけ `GET .../cycle/todays-words` を取得し、当日の本人発話（user ロール）の逐語だけを
  列挙する（「あなたの言葉」ラベル必須・AI 応答を混ぜない）。行タップでその一文が
  書き置き欄へ引用される。
- **扉（再入口インレイ `#return-door`）**: コースビュー最上部（教材区画より上）に
  `GET .../cycle/return-door` の結果を「書き置き → 持ち越しの問い → 最後に確定した
  引っかかり」の固定順・各1行で表示（`app.js`、描画は textContent のみ）。empty・取得失敗は
  インレイ自体を描画しない（fail-closed）。取得はコース読込時に1回のみ（ポーリング禁止）。
  ×で閉じるとそのセッション中は再表示しない（メモリ内フラグのみ・localStorage 非永続）。
  UI アンカーは `material.return-door`。
- **欄外の印 `#margin-marks`**: 教材区画の右余白に、本人の確定痕跡（`structure_anchor` を
  持つ確定済み問い + 確定 tension。既存 `GET .../interest-traces` 応答からの抽出）を
  「段差でつまずく人」の淡いアイコン（`app.js::createStumbleIcon` の SVG 線画。旧 ● の点は
  何の印か伝わらないため 2026-08-18 に図案化）で新しい順に最大12点表示。数は出さない・
  `map_excluded` の行は出さない。ホバー/タップで本人の text 逐語をツールチップ表示
  （帰属ラベルを添える近似 — 素材位置への正確な対応付けは v1 非スコープ）。表示トグルは
  教材ヘッダの「引っかかり」ボタン（同じアイコン付き）で、状態は
  localStorage `eg_margin_marks:<courseId>`（精読モードと同型の許容例外・既定 ON）。

ガードレールは `backend/tests/test_return_door_ui_static.py`（「あなたの言葉」ラベル・
経過日数語彙の禁止・textContent 描画・setInterval 禁止・アンカー4点セット）。

---

## 3.12 構造の降下路（足場ダイヤル・楽屋）

要素文脈パネル（⚓チップ・数式カードの「文脈を見る」）から、答えを配らずに段階的に
ヒントを開く「足場ダイヤル」と、集計に入らない私的な質問場所「楽屋」へ降りられる層
（正本: [structure_descent_design.md](structure_descent_design.md) SD1〜SD6。migration 不要）。

- **宣言された留保（SD6）**: 出し惜しみが働く opt-in 枠（降下路の枠・精読モードの
  Elicit・R層の出題カード）には「いまは答えを配らない対話です」の宣言一行を常設する
  （`app.js` の降下路枠 / `discuss.js` の予想欄 / `reconstruction.js` の出題カード）。
- **足場ダイヤル**: `GET .../descent/ladder` の段（想起プロンプト → stage 骨格事実文 →
  記号の定義・スコープ・表記ゆれ → 出典リビール）を「ヒントを一段引く」で 1 段ずつ開く。
  段を引くのは常に本人（SD1: 自動開放・誘導をしない）で、開示状況はクライアント側のみ
  （サーバへ送らない・記録しない）。`available:false` は枠ごと静かに消す。定義が無い
  記号は「論文中に明示的な定義が見つかりません」の事実文で正直に出す。
  産出欄（「自分の語で書いてみる」）は既定畳みで、どこにも送信・保存しない（SD3）。
- **楽屋（SD4）**: 「楽屋へ降りる」でパネルを落ち着いたトーンの楽屋に置き換え、
  「ここでの質問と閲覧は集計に入りません。記録はあなたにだけ残ります」を先頭に常設。
  `GET .../descent/backstage-path` の記法の約束 → 記号の定義 → 前提概念の一般説明を
  順に表示し、質問は既存 learning_chat に `backstage: true` で送る（痕跡は楽屋扱い＝
  教員向け集約・digest・わたしの地図から除外）。「本流に戻る」は直前の DOM を
  そのまま復元する（再フェッチしない）。R層の既存「点検口: 記号を確認」
  （descend・DB 記録あり＝集計対象）とは別物（設計書 §6 精査記録③）。
- UI アンカーは `material.descent-ladder`（マニュアル節
  `student/02-student.md#descent-ladder`）。ガードレールは
  `backend/tests/test_descent_ui_static.py`（宣言一行の3箇所逐語・産出欄の無送信・
  誘導語彙 denylist・backstage フラグ・アンカー4点セット）。

---

## 3.13 数式の記号の「直前の定義」（概念レジストリ P3-5）

教材に描画された数式の中の**記号そのもの**をタップすると、その位置より**前**で最も近い
定義を論文の逐語で返すポップオーバー（正本:
[concept_registry_design.md](concept_registry_design.md) §7 / KR1〜KR10。migration 082 は
担当 A の範囲で、本機能自体は読み取りのみ）。ScholarPhi の「直前の定義を出す」規則を、
Phase 1 で行になった `knowledge_symbols` / `knowledge_equations` / `knowledge_evidence`
から**決定論的に**導出する。**LLM を 1 度も呼ばず、quota も消費しない。**

- **API**: `GET /api/learning/courses/{course_id}/symbols/lookup?symbol=&equation_id=&chunk_id=`
  （`routes/learning.py::get_symbol_lookup_route` → `core/symbol_lookup.py::
  lookup_symbol_definition`）。fail-closed は既存の学習者向け文脈 API と同じ3段 —
  受講ゲート（`get_accessible_course_data`）→ コースの sources
  （`list_course_source_document_ids`。**全域可視集合へ広げない**）→ core の SQL 内
  `document_id = ANY(CAST(:doc_ids AS uuid[]))`。sources が空なら SQL を 1 本も発行せず
  `available:false`。記号が空文字のときだけ 422。
- **記号の一致は完全一致のみ**: `core/concept_normalizer.py::normalize_key` で正規化した
  `canonical_symbol` / `notation_variants` との完全一致（部分一致をしない — `SM` が
  `cosmological` に当たった F-7 / P0-2 の再発防止）。フロントは添字を `V_cb` の形に
  組み直して送るので、`V_{cb}` と同じキーに畳まれる。
- **位置の解決（ScholarPhi 規則）**: タップ位置は `equation_id` →
  `knowledge_equations` の `block_id`、無ければ `chunk_id` → `chunks.block_ids`。
  順序は `chunks.block_ids` を chunk 順に並べた連番（＝配信された本文の順）で、
  それが引けないときだけ `page` を使う。**異なる順序空間どうしは比較しない**。
  前に定義があればそれ、無ければ後ろの最初を「この位置より後で定義されています。」
  付きで、位置が解けなければ「位置を特定できないため、最初の定義を表示しています。」
  付きで返す（黙って先頭を出さない）。
- **定義が無いとき**: `element_vocab.DEFINITION_STATUS_LABELS` のラベル（「定義なし」等）+
  「この論文には定義の記述が見つかりませんでした。」。**主語は常に「この論文」**で、
  分野レベルの不在は言わない（KR8 / SL1 の閉世界語彙）。
- **概念参照（`concept_ref`）**: `element_identity_links` の `instance_element_type='symbol'`
  かつ `status='confirmed'`、かつエントリが `active` のときだけ `{entry_id, name,
  entry_type}` を 1 件返す（**candidate は出さない** = KR2。A層の `SymbolRecord` は不変
  = KR1 — 読み時の join で実現する）。
- **返さないもの**: `confidence` / `stable_key` / `produced_by_run_id` / 内部 ID
  （`sym_…` / `eq_op_*` / `ev_*`）。返すのは `unit` / `scope_label`（`element_vocab`）と
  出所（論文タイトル）。表示前に `core/text_hygiene.py::strip_control_sequences` を通す。
- **UI**（`app.js` の `initSymbolLookup` / `openSymbolLookup` / `renderSymbolLookupPopover`）:
  `#material-body` 内の KaTeX 描画済み数式（`.katex`）の記号トークン（1〜3文字のラテン /
  ギリシャ文字）クリックで `#symbol-lookup-popover` を出す。**自動では出さない**
  （タップのみ・ポーリングなし）。位置は最近傍の `[data-equation-id]`（数式カードに付く
  追加属性）と `[data-chunk-id]`。既存の教材導線（テキスト選択の「ここについて質問」・
  ホバーツールチップ・数式カードの「文脈を見る」）とは `stopPropagation` を使わずに
  併存する。Escape / 外クリックで閉じる。
- UI アンカーは `material.symbol-lookup`（マニュアル節
  `student/02-student.md#symbol-lookup`）。ガードレールは
  `backend/tests/test_symbol_lookup_{core,api,ui_static}.py`。

## 3.14 動かして確かめる（検証シミュレーション層 v1.1）

論文の理論モジュール 1 つを、学習者が**自分でシミュレーションに起こして走らせ**、出力の予想と
理論の出力・模擬観測を並べて見る導線（正本:
[simulation_bridge_design.md](simulation_bridge_design.md) §14 / SB11〜SB15）。

- **主体は学習者**（SB11）: コードを生成（AI 1 コール）するか自分で書き、**本人が採用**して実行する。
  教員の承認は要らない。安全の弁は AST 検査と隔離実行（sim-runner）で、実行前に毎回やり直す。
- **所有・可視は本人**（SB12）: programs / wirings / runs は本人の所有物で、他の学習者にも教員にも
  見えない。教員に見えるのは本人が「共有する」を押した run だけ（表示名つき）。評価に使わない。
- **共有は 1 操作**（SB13）: 共有すると、選んだ観測系の主張の台帳に「確かめた結果の候補」が入る。
  確定するのは教員で、確定しても「間接的な支持」止まり（一致は検証ではない = SB1）。
- **予想は並置**（SB14）: 実行前に書いた予想は、結果の横にそのまま並べるだけで採点しない。
  一致の段階ラベルが付くのは理論の出力と模擬観測の間だけ。本人には自分の run の数値（相対差・
  分離比）も見せる。
- **痕跡**（SB15）: 成功した run ごとに `interest_traces` の kind `verification_attempt` を 1 行
  （「わたしの記録」に出る・問いの軌跡 / 教員集約 / わたしの地図には出ない・payload に数値なし）。
- **API**: `routes/simulation_lab.py`（`/api/learning/courses/{course_id}/simulation/...` と
  `/api/learning/simulation/...`。一覧は [api.md](../backend/api.md) の「動かして確かめる」節）。
  教材は焦点論文（`services.learner_focus_document`）が既定で、コースの sources の外は 404。
- ガードレールは `backend/tests/test_simulation_lab_{api,guardrails}.py`。

---

## 4. インタラクティブ・レクチャーモード

論文チャンクを **セミナー形式の音声講義**に変換する没入型機能。教材ヘッダの表示形式
セグメント `[📖 読む | 🎙 講義]`（`#lecture-toggle`、UI アンカー `material.lecture-toggle`）で
切り替える（ラベルは静的固定。discuss モード中・コース未選択時はセグメントごと隠す）。
スライド分割・音声・言語の規約は
[lecture_slide_sync_design.md](lecture_slide_sync_design.md) が正本。

### シーケンス構築
- `GET /api/learning/lecture/courses/{id}/topics/{tid}/sequence`
- 返り値: `{segments: [{text, formulas: [{latex, spoken, is_display}], ...}]}`
- **内容は学習者の状態で変えない（是正 F3、2026-09-10）**: かつて習得済み概念によるセグメントの
  スキップ・要約版への置換（沈黙適応）を行っていたが、vision §3.6（沈黙適応をしない・UC5）と
  §6 原則8 に抵触するため撤去した。`build_lecture_sequence` は**入力チャンクと同数のセグメントを
  必ず返し**、`spoken_text` を書き換えない（`segment_mode` は `full` のみ。省略件数を返す
  `skipped_segments` / `summary_segments` も撤去済み）。習得状態
  （`learner_mastered_concepts` + course_data の `status="mastered"`。**チャット履歴からの推定は
  しない**）は注記フラグ `previously_touched` の生成にだけ使う。
- **畳むのは本人のトグル**: 再生バーの「短く聴く」（既定 OFF・localStorage
  `eg_lecture_condensed:<courseId>`・UI アンカー `material.lecture-condensed`）が ON のときだけ
  `previously_touched` のスライドを畳み、畳んだ位置に「前に触れた箇所（開く）」の1行を残す
  （消さずに畳む。畳まれたスライドは音声を再生せず次へ送る）。設計の根拠は
  `docs/architecture/six_lenses_2026-09-10/01_learner.md` §2 提案1。

### 再生・カラオケ風ハイライト
- プレイヤーバー（前/再生/次、進捗バー、タイムスタンプ）
- 現在セグメント = 強調（青背景・左ボーダー）、過去 = 50% 不透明、未来 = 非表示
- 音声は `POST .../topics/{tid}/tts`（spoken_text → TTS、`lecture_audio_cache` にキャッシュ）

### 数式の扱い
- LaTeX 表示と、音声読み上げ用テキスト（例: `E=mc^2` → 「E イコール mc の二乗」）を自動生成（`lecture.py:generate_spoken_text_and_formulas`）。

### 中断チャット
- 「❓ 質問」で再生を一時停止し、別スレッドで質問 → コンテキストを保持して回答 → 「再開する」で続行。
- `POST .../topics/{tid}/interrupt`（再開位置を返す）。中断チャットの音声入力はブラウザの Web Speech API
  （ハンズフリー音声会話の Whisper 文字起こしとは別実装）。

教員側の原稿・音声の事前生成は [管理機能 — Lecture Studio](admin.md#4-lecture-studio) を参照。

---

## 5. 分野の地図（Field Atlas: オーバーレイ + ミニマップ）

学習中の箇所が**分野全体のどこに該当するか**を示す機能（CLAUDE.md「分野の地図」節が正本）。
宣言しない・煽らない・**踏破率を数値にしない**・リアルタイム LLM 生成をしない、が設計原則。

- **全画面オーバーレイ**: ヘッダの「地図」ボタン（`#atlas-btn`）や各導線カードから
  `AtlasOverlay.open()`（`atlas-overlay.js`）で開く。詳細パネルは `atlas-panel.js`、
  修正報告は `atlas-report.js`。
- **常設ミニマップ**（`atlas-minimap.js`）: 左パネル下・切手大。「いまここ + 状態ドット +
  霧ハッチ」のみで、数値・ラベル・凡例は描かない。更新はトピック遷移とオーバーレイ閉時のみ
  （ポーリング禁止）。
- **導線**（`atlas-cues.js`）: ①トピック完了直後 ②章末 ③寄り道復帰（戻った位置を
  ハイライト）④初回ログインの一度きり自動表示。①〜③はカード提示に留め自動では開かない。
  内部計測は `POST /api/learning/atlas/cues/events` / `GET .../cues/state`（数値をユーザーに
  見せる UI は無い）。
- **データ取得**: `GET /api/atlas`（`atlas-data.js`。状態判定はサーバー側のみ）。
  骨格の無いコース・カートリッジでは 404 → 地図領域ごと非表示（fail-closed。フィクスチャへの
  自動退避はしない）。コース文脈も明示 `cartridge` も無ければ**取得せず null**
  （既定カートリッジへのフォールバックは廃止済み）。

### 5.1 オーバーレイに重なる 3 つのレイヤー

骨格の描画（領域・概念ノード・状態ドット・霧・足あと）には手を入れず、
`mountControls / onLevelRendered / onOverlayClosed` の同じ 3 フック契約で重なる薄い層が
3 つある。いずれも既定オフ・取得失敗時はその層ごと静かに消える（fail-closed）。

| レイヤー | 実装 | トグル | 内容 |
|---|---|---|---|
| 自分の記録 | `personal-map.js` | 「わたしの地図」 | 本人の確定痕跡を骨格に重ねる（§6） |
| 論文の位置 | `landscape-layer.js` | 「論文の位置」 | 論文（document）の配置を L1 の概念ノード横に 📄 マーカーで置く。表示は段階ラベル（`weight_label`）と出所ラベル（「AIによる推定（未確認）」／「教員確認済み」）のみで、weight・confidence の生値は API にも UI にも出ない（正本: [knowledge_landscape_design.md](knowledge_landscape_design.md) LS1〜LS10）。出典タブの「分野の中の位置づけ」（UI アンカー `sources.paper-placement`）は同じ `getData(courseId)` を共有する。地図の改訂後に対応する場所が無い位置づけは、位置に置かず事実文で示す（位置の解決は `current_node_id || node_id`。正本: [atlas_node_correspondence_design.md](atlas_node_correspondence_design.md) NC5 / NC6） |
| 推定の糸 | `atlas-threads-layer.js` | 「推定の糸」（UI アンカー `atlas.relation-threads`） | 骨格 L2 の概念間に「まだ凍結されていない関係」を**点線**で重ねる。`GET /api/atlas` の optional キー `threads` をそのまま読むだけで追加フェッチをしない。必ず「AIによる推定（未確認）」＋骨格版を伴い、実線の凍結エッジと視覚的に混ざらない。教員が見送った辺はサーバーが返さない（正本: [atlas_relation_edges_design.md](atlas_relation_edges_design.md) RE1〜RE8） |

---

## 5.5 論文の海（コーパス回遊）

コースの外から、閲覧できる論文コーパスを歩ける常設の入口（正本:
[corpus_roaming_design.md](corpus_roaming_design.md) CR1〜CR10）。サイドバー最上部の
「🌊 論文の海」（UI アンカー `sidebar.corpus-sea`、`corpus-sea.js` / `window.CorpusSea`）から
オーバーレイで開く。**自動では開かない・ポーリングしない**。コース未選択でも押せる。

- **可視性が唯一のゲート**（CR1）: 見えるのは本人が閲覧できる document だけ。コース学習の
  挙動は一切変えない（CR2。atlas-overlay は流用せず自前の簡易 SVG で描く）。
- **コーパス地図**: `GET /api/learning/corpus/{domains,landscape,documents}`。骨格そのものは
  返さず（骨格は既存 `GET /api/atlas?cartridge=`）、配置・縁・外だけを返す。地図は領域の塗りと
  アンカーごとの円で**厚みの段階**だけを示し、件数・比例した連続量・閾値は描かない（CR3）。
- **コース無しの論文議論**: 論文を選ぶとその論文に直付けした discuss ができる
  （`GET/POST /api/learning/documents/{ref}/discuss/{opening,chat,history}`。ゲートは document の
  閲覧可否のみで、不可視と不在は同じ 404）。コース経路の discuss（§3.8）は非改変。
- **地図の端**: 縁（現行凍結版に実在する領域の事実文）と外（教員の購読条件で新着があったか
  という集約 1 ビット）を事実文で示す。教員の判断内容は学習者に出さない（CR4）。
- **この先を知りたい**: 端への関心は**明示タップのときだけ**送る（`POST /api/learning/corpus/
  frontier-interest`、取り消しは `.../withdraw` の状態遷移）。バッジ・督促・連続日数は作らない
  （CR5/CR6）。学習者起点で外部 API（arXiv 等）を呼ぶ経路は無い（CR7）。

---

## 6. わたしの地図（個人知識ネットワーク）

本人の確定痕跡（tension / 帰属付き問い / 再構成成功 / connect した橋）から**毎回決定論的に
導出される**個人の知識ネットワーク（正本: `docs/features/personal_knowledge_network_design.md`）。
保存物ではなく導出・**本人のみ可視**・candidate は数えない・数値を見せない。

- **最上位パネル**（`personal-map-home.js`、ヘッダ「わたしの地図」ボタン `#my-map-btn`）:
  「いまここの周り / いまの地図 / 問いからの旅」の 3 タブ（既定は先頭）。
  ※「振り返り」タブは月別の再掲でしかなく独自の情報価値が無いため 2026-08-22 に削除済み
  （設計書 §17）。
  データソースは正本 API `GET /api/me/personal-network`
  （+ `GET /api/me/personal-network/journey?node_id=` / `GET /api/me/personal-network/nearby`）のみ。
  常設注記「この地図はあなたにだけ表示されます。成績評価には使用されません。」
- **いまここの周り（近傍関係ビュー）**: 正本は
  [personal_map_nearby_design.md](personal_map_nearby_design.md)（PMN-1〜PMN-7）。
  **地図が見せるのは周囲との関係**であって分類の配置ではない、という原則に沿って
  2 つの関係だけを描く — ①**縦軸＝依存の向き**（上＝これが前提にしていること／
  下＝これに依存していること。TheoryOperationGraph の main 層。`inferred` /
  `review_required` の推測辺は描かない）②**枠線＝確かめられているか**
  （`epistemic_ledger` の段階ラベル + 支持線の事実文。実線＝記帳あり／
  破線＝このコーパスの中では検証記録がない）。記号は本人の関与（問い／引っかかり／
  再構成）で、コースビューと同じ `.personal-map-dot-*` を共有する。
  「近く（前後1階層）」と「土台までの道筋」を切替でき、チップを押すと中心が移動する
  （同じ document の main 層内のみ）。台帳の記帳が1件も無ければ検証の区別ごと出さず、
  依存の向きだけを見せる（fail-closed）。座標・順位・距離・数値は描かない。
  普通のチャット質問（topic 縮退）は**範囲モード**でそのトピックが触れている論文の理論構成を
  粗く表示し、トピック⇄理論構成の対応が未記録のコースでも**コース範囲フォールバック**で
  ソース論文のバックボーンを「対応は未記録」の事実文付きで表示する（notice 1行で
  終わらせない。設計書 §11）。中心選択チップは発話の生テキストではなくトピック題名で表示される。
- **範囲モード（topic 縮退痕跡の事実ベース粗表示、2026-08-21）**: 普通のチャット質問など
  topic 粒度に縮退した痕跡（N3 等）も中心に選べる。`topics[].linked_claim_ids`
  （コース内容生成の決定論マッピング）→ claim → main 層ノードの**AI推定ゼロ**の経路で
  「このトピックの教材が触れている理論構成」を範囲として描く（`mode:"range"`、
  1点の中心を偽装しない）。触れているノードは通常表示・それ以外は淡色。topic 縮退痕跡は
  特定ノードに記録ドットとして**載せない**（偽精度の構造的禁止 — `node_matches_anchor` が
  topic に False を返す）。事実文で「どこについてかは、まだ記録されていません」と正直に言い、
  精密化の出口（テキスト選択質問 / 帰属カード confirm）を案内する。ノードを押すと従来の
  点ビュー（near/root）へ移動する。`linked_claim_ids` が無い・突合ゼロは
  `available:false` + 事実文に縮退。
- **広がり装置（2026-08-22）**: 正本は
  [personal_map_curiosity_design.md](personal_map_curiosity_design.md)。好奇心の文法＝
  「存在だけを事実として見せ、詳細は本人の明示操作まで伏せる」（cross_course_hint と
  同族）。①**名前のある霧** — 「いまの地図」タブの現在地の隣に、凍結骨格の隣接概念の
  名前だけを淡いチップで見せる（`GET /api/me/personal-network/atlas-neighbors`、
  非インタラクティブ・最大8件・失敗は何も描かない）②**共通部品の糸** — nearby 点ビューの
  中心ノードに confirmed 同一性リンク経由の「共通部品『◯』は、論文『△』にも現れます」
  （can_view フィルタ・最大3行）③**晴れ間の近接** — 表示集合外の未検証ノードを
  「この近くには、このコーパスの中では検証記録がない場所があります」の1行で提示
  ④**分野接続行** — 範囲ビューに「このトピックは、分野の地図の『◯』にある『△』に
  対応づけられています」。全装置とも非LLM・決定論・数値なし・失敗時はその行だけ静かに消える。
- **コースビュー**（`personal-map.js`）: Field Atlas オーバーレイに自分の記録を重ねる表示 +
  旅カード。コーススコープの旅 API は
  `GET /api/learning/courses/{id}/personal-network(...)`。別コースに同一アンカーの兄弟が
  あれば `cross_course_hint`（「以前の学習につながる道があります」）だけを返し、本人が
  開いたときのみコース横断版へ差し替える。
- **訂正操作**: `POST /api/learning/traces/{trace_id}/map-exclude` / `.../map-restore`
  （`payload.map_excluded` の状態遷移のみ。dismiss とは独立・行削除しない）。問いの軌跡の
  除外済み項目には「地図に戻す」チップが付く。

---

## 6.5 わたしの記録（主権台帳v1）

本人の学習痕跡（`interest_traces`）**すべて**を系統ごとに一望できる読み取り専用の台帳
（正本: [trace_registry_sovereignty_ledger_design.md](trace_registry_sovereignty_ledger_design.md)
TR1〜TR7）。ヘッダの「わたしの記録」ボタン（`#my-records-btn`、`my-records.js` /
`window.MyRecords`）からオーバーレイパネルで開く（ポーリング禁止・開いたときのみフェッチ）。

- 確定した引っかかりだけでなく、dismiss したまま保持されている候補・書き直しで
  superseded になった問い・学習の意図・軽量アンカーも消えずに並ぶ（P4 の一望）。
  各行に status ラベルと**公表状態の事実文**（「あなた以外には表示されません」など）が
  添えられる。件数バッジ・数値は出さない（TR6）。
- **本人のみ可視・読み取り専用**（TR4）。API は `GET /api/me/records` と
  `GET /api/me/records/export` のみで、台帳から行削除・確定・却下は行わない
  （訂正操作は既存画面のまま）。
- **持ち出し**: 「持ち出す」ボタンで自分の痕跡一式を JSON でダウンロードできる。
  一覧表示が最新分に省略されていても持ち出しは常に全件。
- **封印は準備中の正直表示**: 封印ボタンは置かず、「封印の仕組みは、封印したという事実を
  残したまま内容を読めなくする形で設計中です」の事実文を常設する
  （偽のボタン・先取りの約束を出さない。TR5）。
- 常設注記「この記録はあなたにだけ表示されます。成績評価には使用されません。」
  （わたしの地図と同文）。

---

## 6.6 作業台（自分の枠と部品）

利用者が**自分の枠**（何を問うか・どう切るか — 軸・領域・概念のノード）と**自分の部品**を立て、
読める論文に当てはめて「置けた・はみ出した」を確かめる場（正本:
[workbench_design.md](workbench_design.md) WB1〜WB8）。学生を含む全ロールが使え、中身は本人にだけ見える。
2026-11-21 時点で**バックエンドのみ**（`/api/me/workbench/...`・migration 102）。画面（`workbench.html`）は後続。

- **当てはまり**: 「計算する」でノード（領域・概念）を埋め込み、論文ごとの重心と比べて最も近いノードに置く。
  届かなければはみ出し。本人が置いた論文は動かさない。計算のたびに記録を 1 行足し、前回との差
  （新しく置けた・新しくはみ出した論文）を返す。埋め込みが作れないとき（上限・障害）は事実文を返し、
  本人が置いた分だけを数える。
- **数は本人に見せる**（WB6）。置けた数・はみ出した数・増減は本人の画面に出る。教員向けの集約・順位は無い。
- **論文の取り込み**: 学生も論文（PDF / TeX）を取り込める（1 日の上限つき・本人だけが読める）。取り込んだ論文は
  教員の教材一覧や「次にやること」には混ざらない。
- **部品の共有**: 自分の部品を「共通ライブラリの候補に出す」と、教員の確認待ちの候補エントリになる
  （確定は教員 — WB2）。
- **AI の 2 つの役割**（§7・どちらも 1 回の呼び出し・日ごとの上限つき）: 「反例を探す」は、範囲の論文の題・中心命題と
  枠のノードから、どこにも収まらない / またがる / 軸で区別できない / 対応する領域が無い、を**渡した資料の逐語の根拠つき**で
  指摘させる（根拠が逐語でない指摘は落とす）。「対立する枠を作る」は、本人の枠と違う切り方の枠を別の枠（AI が作った枠）として
  保存し、当てはまりを計算して本人の枠と並べる。AI は本人の枠を書かない — 対立する枠はノードも置き方も変えられず、
  取り入れたい切り方は本人が自分の枠に書く（WB4）。AI の呼び出しの失敗は「指摘なし」と区別して事実文で返す。
- 行は消さない（枠はしまう・ノードと部品は退かせる）。外部 AI に渡るのは、当てはまりの計算でのノードの名前と説明、
  反例役・対立する枠での枠の問いとノード・範囲の論文の題と中心命題（可視性 6 軸の `workbench`）。

---

## 7. 再構成ループ（Reconstruction Loop）

学習者に理論の再構成（予測 / 言い直し）をさせ、A層の `theory_claims` を答えキーとして
**非LLM の構造照合**でズレを事実として返す閉ループ（R層。正本:
`docs/features/reconstruction_loop_design.md`）。

- **導線**: トピック学習ビュー下部の「🧩 再構成に挑戦」ボタン（`reconstruction.js`、
  `window.Reconstruction`）。自動では開かない。カードには「この問いは AI が自動生成した
  ものです」を常に明示。
- **フロー**: ELICIT（出題 `GET .../topics/{tid}/reconstruction/next`）→ CAPTURE（提出
  `POST /api/learning/reconstruction/{item_id}/submit` → DIFF + 出典リビール）→
  SELF-CHECK（必須 `POST .../{recon_id}/self-check`。「そのとおり / 納得できない /
  判定が間違っている」）→ 再挑戦（`POST .../{item_id}/revise`）または記号葉への降下
  （`POST .../{recon_id}/descend`）。
- 判定は「食い違いの可能性」という仮説文体で表示し、権威は出典のリビールに置く。
  数値スコア・正答率は学習者に見せない（サーバー側でも返さない）。

---

## 8. 認証フロー

1. ログイン `POST /api/auth/login` → JWT 取得
2. `localStorage["eg_token"]` に保存
3. 以降のリクエストに `Authorization: Bearer {token}`

アカウントが停止された場合や管理者がパスワードをリセットした場合は、期限内のトークンでも
サーバー側の世代照合（`gen` クレーム）で 401 になる（学習画面はログイン画面へ戻る）。

→ ロール・権限の詳細は [認証・権限・開示範囲](auth-visibility.md)。

---

[← 動的スキーマ進化](../pipeline/schema-evolution.md) ｜ 次へ: [管理機能 →](admin.md)
