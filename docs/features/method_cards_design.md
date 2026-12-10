# 手法のカード（Method Cards — アイコンの中の違いを型で分け、説明の行き先を 1 枚にする）

> **状態: Phase 1 第 1 波 実装済み**（2026-11-30。backend のみ・画面は第 2 波。記録は §20.6）／設計は 2026-11-29 起票（migration は次の空き番号を実装時に採番する。
> オーナー判断 MC-O1 / MC-O2 は §15。型の語彙（§5）は Phase 0 の実測（2026-11-30・取り込み済み 32 本・§19）で確定した。
> カードの原案 105 枚と見本ページ・読み合わせの道具は `docs/features/samples/method_cards/`。教師役・学生役の読み合わせは 7 周で全カード合格）
> 2026-12-05 改訂: 下絵（30 型）を絵の部品ライブラリに登録し、契約の正本を backend へ移し、同梱の絵の直しが既存の DB に届くようにした。
> 下絵の改善の周回を 6 周行った（§24。実装記録 §24.5・周回の結果 §24.6・実機の確認 §24.7・確かめていないこと §24.8）。migration なし。

**正本**: 本ドキュメント。
**関連**: [理論の構成図](theory_architecture_diagram_design.md)（AD1〜AD9・工程の型のアイコン — 本書が細分する対象）/
[理論モジュール層](theory_module_layer_design.md)（TM1〜TM15）/ [概念レジストリ](concept_registry_design.md)（KR1〜KR10・
カードの置き場と O-6）/ [共通ライブラリの構想](shared_library_vision_design.md)（CL1〜CL10・手続きの層）/
[論文の図解](paper_visual_explainer_design.md)（PV1〜PV10・絵の部品集 §20）/ [構造の降下路](structure_descent_design.md) /
[画面文脈アダプター](assistant_screen_adapter_design.md)（SA1〜SA7）/ [制度指標カタログ](indicator_governance_design.md)（IG1〜IG5）。

## 1. 目的と出発点

理論の構成図で、工程の型（定義・代入・近似…）はアイコンで見分けられるようになった。次の要求は 3 つ:

1. **同じアイコンに畳まれている手法の違いを分類し、アイコンに少しの違いを付ける。**
2. 手法ごとに、**同系の他の手法との違い・使う場面・制約・具体的な式・図**を持つ短い説明（カード）を作る。
3. 説明が要る場面では**必ずそのカードへ送り**、分からなければ**カードを直すか、前提のカードへ送る**。

### 1.1 実物で数えたこと（2026-11-29・TeX 経路の 2 本・試験用に保存してある解析結果）

| 論文 | 式の手順 | 内訳（操作の語） |
|---|---|---|
| arXiv 2407.01221 | 23 | 定義 8・代入 7・定義を適用 2・正規化 2・近似 2・制約を適用 1・消去 1 |
| arXiv 2609.15375 | 56 | 代入 15・定義 9・正規化 9・近似 7・結果を導出 7・制約 4・定義を適用 2・変換 2・制約を適用 1 |

- **操作の語が裸の動詞**（`approximate` / `substitute` / `normalize`）で、どの近似か・何を何に置き換えたかは語に入っていない。
  「定義 / 定義を適用」「制約 / 制約を適用」のように、動詞の段で既に区別があるものもある。
- A層の手順には細分の欄 `operation_subtype` があるが、2 本の 79 手順すべてで空。この欄は「語彙に無い分野固有の操作名を
  退避する場所」と「cartridge のヒントが当たったときの細分」で、分野未指定の経路では埋まらない
  （`src/episteme_graph/agents/theory_operations.py` / `derivation_chain/agent.py::_resolve_step_operation`）。
- **違いの材料は全手順にある**。79 手順すべてが前提の文（解析が書いた英語の要約。例: "Lowest-order approximation of
  perturbation theory." / "changing variables … to dimensionless vectors"）と、原文の逐語根拠への参照を持つ。

つまり、違いを言う材料はあるが、分類されておらず、説明の行き先も無い。

### 1.2 既存の層への当てはめ（新しく作るものを最小にする）

| 要求の要素 | 既にあるもの | 本書で足すもの |
|---|---|---|
| 手法の違いの分類 | 工程の族（12）と系統（4）。操作の動詞の表（A層） | 族の下の**型**（閉じた語彙・§5） |
| アイコンの少しの違い | 族の絵柄・系統の色と外形（`theory-architecture.js`） | 型の**印**（§7） |
| カードの置き場 | 共通ライブラリの `entry_type='method'`（語彙にあるが未使用）・下書き / 凍結 / 版・別名・関係 | カードの欄 `body.card`（§6）・同梱のカード（§10.2） |
| 手順とカードの結び付け | 同一性リンク `element_identity_links`（候補 → 確定・非破壊） | 要素型 `derivation_step`（§4.2） |
| 図 | 絵の部品集（`PaperPlates.renderPicture`・目録・検査） | 型ごとの既定の絵（§6.3） |
| この論文での使われ方 | 式（`knowledge_equations`）・逐語根拠（`knowledge_evidence`）・二層説明の contextual・論文層の所在 | 読み時の組み立て（§6.4） |
| 前提への誘導 | ライブラリの関係（SKOS 4 語）・前提の 3 段解決・降下路 | 関係の語 `requires`（§9.2） |
| カードの改善 | k-匿名の集約（`core/privacy.py`）・G層・制度指標カタログ・痕跡の登録簿 | 痕跡 kind 1 つ・集約 1 本・G層ルール 1 本（§9.1 / §14） |

## 2. 不変条項

| # | 条項 |
|---|---|
| MC1 | **型は閉じた語彙で、分野の語を入れない**。語彙の正本はサーバの 1 表。型に入らない手順は `unspecified` で族のカードへ送り、無理に当てない（AD1 / TM5 継承） |
| MC2 | **AI は絵柄も印も選ばない・描かない**。印は「型 → 印」の表で決まる。カードの絵は絵の部品集の型と欄を選ぶだけ（PV3 継承） |
| MC3 | **説明の行き先は 1 つ**。工程・手法の説明文を画面ごとに書かない。どの面も同じ解決器（§8.1）が返す参照でカードを開く |
| MC4 | **カードは「一般の説明」と「この論文での使われ方」を区画で分ける**。一般の説明に論文固有の主張を書かず、論文の区画には実在する式と逐語の根拠だけを出す（推定で埋めない） |
| MC5 | **出所をカードごと・区画ごとに示す**。同梱 / 教員が確定 / AI の原案（未確認）。未確認を確定に見せない |
| MC6 | **確定は人**。型の結び付け（AI が読んだ分）とカードの原案は候補で始まり、教員の操作なしに確定・凍結されない。再実行で人の確定を倒さない・見送りを再提案しない |
| MC7 | **数を出さない**。確信度・件数・「分からない」の数を画面に出さない。集約はレンジと段階ラベル（k-匿名は `core/privacy.py`） |
| MC8 | **推定で送らない**。「説明が要る」を理解度の推定で決めない。カードへ送るのは本人の操作（押す・尋ねる）だけ（UC5 継承）。自動で開かない・督促しない |
| MC9 | **消さない**。カード・結び付け・関係は状態遷移だけ（L層・KR7 継承）。行削除の API を作らない |
| MC10 | **A層非改変**。`operation_subtype` は材料として読むだけで、書かない。型は backend 側の読み時導出と別保存で持つ |
| MC11 | **fail-soft**。カードが引けない・絵が描けない・語彙に無い型が来た、のどれでも画面を止めず、族のカードか事実文に落とす |

## 3. 3 段の構造

```
族（12・既存）           定義 / 構成 / 正規化 / 線形化 / 近似 / 代入 / 求解 / 消去 / 導出 / 制約 / 診断 / 比較・検証
 └ 型（閉じた語彙・新設）   例: 近似 → 次数で打ち切る / 極限をとる / 小さい項を落とす / 簡単な形で置き換える
    └ 名前のある手法（開いた集合・ライブラリのエントリ）  例: ある分野で名前の付いた近似
```

| 段 | 集合 | 絵柄 | カード | 誰が作るか |
|---|---|---|---|---|
| 族 | 閉（`ICON_FAMILIES`） | 族の絵柄（既存） | 同梱 | リポジトリ（製品の文言として） |
| 型 | 閉（§5） | 族の絵柄 + 印 | 同梱 | リポジトリ |
| 名前のある手法 | 開 | 型の印をそのまま使う（固有の絵柄を作らない） | ライブラリの候補 → 教員の確定 → 凍結 | 教員の手、または教員の明示操作で AI が原案 |

族と型のカードが同梱で必ず在るので、**どの手順からも行き先が空にならない**（`other` と `unspecified` を除く。§8.3）。

## 4. 手順からカードへ

### 4.1 解決の順（決定論を先に）

式の手順 1 つに対して、次の順で最初に当たったカードを返す。

1. **名前のある手法**: その手順に確定済みの同一性リンクがあり、先が `method` エントリ（型の下）。
2. **型（決定論）**: 操作の語が「語 → 型」の表（§5.2）に載っている。保存なし・読み時導出。実測では、式の手順に現れる語のうち
   語だけで型が決まるのは `apply_definition` だけだった（§19.2）。ほとんどの手順は次の 3 で決まる。
3. **型（結び付け）**: その手順から型のエントリへの同一性リンク（確定済み。候補は教員の画面でだけ「未確認」として使う）。
4. **族**: 族のカード。
5. 族が `other`: カードなし。事実文「この操作は種類を特定できていません。」

### 4.2 結び付けの保存（既存の同一性リンクに相乗り）

- `element_identity_links` の `instance_element_type` に **`derivation_step`** を足す（symbol / theory_module の前例と同じ:
  identity link の instance 型だけに足し、W層 ElementRef の要素型にはしない）。
- `instance_element_id` は `knowledge_derivation_steps` の live 行（`superseded_at IS NULL`）の UUID、`shared_part_id` は型または名前のある手法の
  エントリ。`mapping_justification` は AI が読んだ分 = `llm_candidate`、教員が手で結んだ分 = `manual_curation`。
- 再解析で手順の stable_key が一致すれば UUID は保たれ、リンクも生きる（KO3）。一致しなかった手順のリンクは旧行に残り、
  表示に出ない（付け替えない — 理論モジュールの O-5 と同じ扱い）。
- 読み手は superseded でない行だけを読む（KO5 の規律。この表には `_live` ビューが無いので、条件は解決器の問い合わせ 1 箇所に書く）。

### 4.3 型の読み取り（AI・教員の明示操作）

裸の動詞の手順（§1.1）は、前提の文と逐語根拠を読まないと型が決まらない。キーワードの一致では決めない
（言語・分野で崩れる）。

- 入口: グラフレビューの「手法の型を読み取る」（教材 1 本につき 1 操作。同じ要約の手順は 1 つにまとめて読み、手順の多い教材は
  束に分けて複数コールにする。束の大きさと 1 操作の上限は実装時に決め、読まなかった分は取りこぼしとして報告する）。
- 入力: §4.1 の 2 で決まらなかった手順ごとに、操作の語・入力と出力の式・前提の文・逐語根拠。資料由来の文は
  untrusted 区画に入れ、`UNTRUSTED_SOURCE_NOTICE` を添える。
- 出力（structured）: 手順の持ち手ごとに「族のキー」「その族の型のキー 1 つ、または `unspecified`」と `evidence_quote`。
- **族も読み直す**。解析が付けた操作の語は、式の要約文に特定の文字列が含まれるかで決まっており、実測で 15% が中身と
  合っていなかった（「正規化」は過半が定義だった。§19.2）。読み取った族が解析の語と違うときは、型と一緒に「族の読み直し」の
  候補として同じリンクに残し、教員の確定でアイコンとカードの行き先に反映する。A層の値は書き換えない（MC10）。
- 検査: 型がその手順の族の語彙にあること・`evidence_quote` が渡した材料の逐語であること。満たさない項目はその項目だけ落とす。
- 保存: 候補の同一性リンク（§4.2）。既にリンク（候補・確定・見送り）のある手順には作らない。
- 取りこぼしは共通形式（`coverage_report`）で残す: 母集合 = 読み取り対象の手順、処理 = 型が付いた手順。
  `unspecified` の多さは語彙の見直しの材料（§5.3）。
- 上限 `METHOD_KIND_MAX_CALLS_PER_DAY`、scene / feature `method_cards` / `admin:method_kinds`、モデルは fast 既定。

## 5. 型の語彙

### 5.1 正本

`backend/core/method_cards/vocab.py` の `METHOD_KINDS`（順序つき・`(kind_key, family, label, mark)`）。日本語ラベルの正本も
ここ。JS は印の絵だけを持ち、キー集合の一致をテストで固定する（AD7 と同じ分け方）。同梱カード（§10.2）のキー集合とも
一致させる。

### 5.2 確定した語彙（2026-11-30 の実測・33 の型）

| 族 | 型 |
|---|---|
| 定義 | 組み合わせで定める / 平均として定める / 積分・変換で定める / 分解して定める / 微分で定める / 形を仮定して置く / 取り方を選ぶ / 条件から定める / 定義を当てはめる |
| 正規化 | 基準の量で割る / 係数の約束を決める / 係数に吸収する |
| 近似 | 次数で打ち切る / 極限をとる / 小さい項を落とす / 簡単な形で置き換える |
| 代入 | 式を入れる / 変数を取り替える / 恒等式で書き換える |
| 求解 | 連立して解く / 次数ごとに解く / 数値で解く / ある量について解く |
| 消去 | 解いて代入して消す / 組み合わせて打ち消す / 積分して消す |
| 導出 | 計算を進めて求める / 原理・保存則から導く / 当てはめで決める / 見積もりで求める |
| 制約 | 値を固定する / 条件を課す / 範囲を限る |

- 語だけで決まるのは `apply_definition` →「定義を当てはめる」だけ。残りは §4.3 の読み取りで決める。
- **線形化・構成・診断・比較・検証には型を置かない**（族のカードだけ）。線形化は手順が少なく、型を分けても読み手の区別がつかなかった。
- 起票時の初期案からの主な変更: 定義の族に「どう定めるか」の型を置いた（定義は全手順の半分を占め、語だけでは 1 種類に見えていた）/
  「無次元の変数にする」は「基準の量で割る」に、「定義で置き換える」は「定義を当てはめる」に寄せた / 「係数に吸収する」（くりこみ）・
  「変数を取り替える」「恒等式で書き換える」・「解いて代入して消す」・「見積もりで求める」「条件から定める」「ある量について解く」を足した。
- 弱い型（実測で論文 2 本未満・または束ねの手順にしか現れない）: 「連立して解く」「次数ごとに解く」「数値で解く」。名前のある手法の親として
  使われているので残し、論文が増えた時点で見直す。
- 多数の式を束ねただけの手順（system-level）は型を持たない（`aggregate`。族のカードへ送る）。

### 5.3 語彙の確かめ方（Phase 0・コードなし）

TeX 経路の取り込み済み論文（分野の違うものを含める）の式の手順を、初期案に手で当てる。記録するのは:
当たらなかった手順とその理由 / 2 つの型のどちらとも言える手順 / 1 度も使われなかった型。
同じ理由の「当たらない」が別々の論文に現れたら型を足す。使われない型は外す。**表を確定してから印とカードを作る。**
実施の記録は §19。
語彙を後から変えるときは、型を消さずに `retired` 相当（新しい手順に当てない・既存の結び付けは残す）にする。

## 6. カードの中身

### 6.1 欄（`library_entries.body.card`・凍結版に入る）

| 欄 | 中身 | 必須 |
|---|---|---|
| `one_line` | 何をする操作か（1 文） | ○ |
| `contrast_line` | 同系の中での特徴（1 文。「同系との違い」は兄弟のカードのこの欄を並べて作る） | ○ |
| `keeps` / `loses` | 変わらないもの / 失われるもの（各 1 文。失われるものが無ければ「何も失われない（等価な書き換え）」） | ○ |
| `use_when` | 使う場面（2 文まで） | ○ |
| `breaks_when` | 効かなくなる条件（2 文まで） | 型と名前のある手法で ○ |
| `general_form` | 一般の形 `{before, after}`（LaTeX。記号は一般的な文字） | 任意 |
| `picture` | `{plate_type, spec}`（§6.3） | 任意 |
| `origin` | `bundled` / `teacher` / `ai_draft` | ○ |

- 「同系との違い」を**対ごとの文として保存しない**。兄弟（同じ親の下のカード）の `contrast_line` を読み時に並べる。
  兄弟が増減しても古い比較文が残らない。
- 一般の説明に数値を書かない（条件は言葉で言う）。内部 ID・分野固有の主張を書かない。検査は
  `core/method_cards/schema.py` の Pydantic モデルと、`core/display_projection` の内部 ID の語彙。
- 名前（カードの見出し）は `library_entries.name`、別名は既存のラベル表。

### 6.2 具体的な式

「具体的な式」は 2 つの出所を分けて出す（MC4）。

- **一般の形**（`general_form`）: カードの欄。同梱カードは製品の文言、AI の原案は「AI の原案（未確認）」の印つき。
- **この論文の式**: その手順の入力の式 → 出力の式の実物（`knowledge_equations_live`）。数値や係数を含む「具体的な式」はこちらで見せる。PDF 経路の復元由来の式には
  既存の印（`label_vocab.RECONSTRUCTED_EQUATION_MARK`）を付ける。

### 6.3 図

- v1 の図は**模式図**。絵の部品集の型と欄（`plate_type` + `spec`）で持ち、`PaperPlates.renderPicture` で描く。
  軸に数値の目盛りを置かない・「模式図です」を出す、は部品集の規則のまま。
- 仕様は保存の前に図解の検査（`core/visual_explainer/validator.py`）を通す（外から仕様を渡す側の規律）。
- 型ごとの既定の絵の型を同梱カードで決める（例: 近似・線形化 → 曲線と読みどころ / 消去 → 消える札 / 正規化 → 2 本の物差し）。
- **実際の式を計算して描く曲線は v1 で扱わない**（§18）。
- **カード用の下絵**（2026-11-30 追加）。絵の部品集は論文の図解のための型で、手法の要点（近似と元の式の重なる範囲・項を落とす・
  式をはめる・変数を取り替える 等）を描ける型が少なかった（原案 102 枚のうち、作者が絵を付けられたのは 3 割 — §19.4）。
  そこで、カード専用の小さな下絵を**閉じた型**で足す（`card.sketch = {type, labels, options}`）。AI は型を選び、短い文字の欄を
  埋めるだけで、描くのは決まった部品（MC2 のまま）。カード 1 枚に絵の手段は 1 つ（下絵か、絵の部品か）。型の契約と描画の見本は
  `docs/features/samples/method_cards/`。実装では、下絵を絵の部品集の型として足す（図解の設計書 §20.5 の順）か、カード部品の中に置くかを決める。
  （2026-12-05 決定: 図解の絵の型にはせず、契約の正本を `backend/core/method_cards/sketch_contract.json` に置き、目録の独立の
  まとまり `sketches` として部品の一覧に載せる — §24）

### 6.4 この論文での使われ方（読み時に組む・保存しない）

カードを手順の文脈で開いたときだけ出す区画。

- 入力の式 → 出力の式（表示ラベルは論文層の正本 `equation_display_label`）。
- 逐語の根拠: 手順の `source_evidence_ids` → `knowledge_evidence` の live 行の原文（2 件まで）。**解析が書いた前提の要約文は
  原文の引用として出さない**（出すなら「解析による要約」と示す）。
- 出力の式の二層説明（contextual・承認済み、または未確認の印つき）があれば 1 文。
- 「論文での該当箇所」: 論文層の所在（構成図の §6.2 と同じ組み立てを使う。再実装しない）。
- 材料が無い項目は事実文にする（推定で埋めない）。

## 7. アイコンの印

- 印は「型 → 印」の閉じた表（`theory-architecture.js` の `KIND_MARKS`・キーは §5.1 の語彙）。族の絵柄の角に小さく重ねる。
  意味が同じ型は族をまたいで同じ印を使う（例: 「次数で打ち切る」と「小さい量の一次まで」）。
- **名前のある手法に固有の絵柄・印は作らない**（型の印を使う）。絵柄の種類が手法の数だけ増えるのを防ぐ。
- 未確認の結び付け（AI が読んだ候補）の印は輪郭だけで描き、凡例に 1 文で言う（MC5）。
- どこに出すか:

| 場所 | 印 |
|---|---|
| 式の詳細層のノード・詳細ペインの手順の行 | その手順の型の印 |
| 構成図のモジュールの札 | 主役の族の手順がすべて同じ型のときだけ、主役のバッジに印。混ざるときは付けない |
| 凡例 | この図に現れている型だけを「印 + 型の名前」で（件数なし） |

- 印の見分けやすさは実物の縮尺で確かめる（§14）。見分けられない印は種類を減らす方を選ぶ。

## 8. カードへの誘導（MC3）

### 8.1 入口は 1 つ

- サーバ: `backend/core/method_cards/resolve.py`（FastAPI / LLM 非 import）。
  `card_ref_for_step(...)` / `card_ref_for_family(family)` / `card_refs_for_steps(document_id, steps)`（N+1 にしない一括版）が
  `{card_key, level, name, mark, status_label}` を返す。§4.1 の順はここにだけ書く。
- 画面: `frontend/public/js/method-card.js`（ES5・`window.MethodCard.open(ref, context)`）。学習・管理の両方が読む
  （`paper-plates.js` と同じ置き方）。**カードの描画を画面ごとに再実装しない。**
- カードの DTO は `core/method_cards/projection.py` が組む（兄弟の並び・前提・出所の文・§6.4 の区画）。

### 8.2 面（段階導入は §16）

| 面 | 押すもの | 誰 |
|---|---|---|
| 構成図 | 札の絵柄・凡例の絵柄・詳細ペインの「工程」と手順の行 | 教員 |
| 式の詳細層 | ノードの絵柄・詳細の操作の行 | 教員 |
| 降下路の出典リビール | 操作のラベル（`operation_label`） | 学習者 |
| 学習チャット・グラフ対話 | カードを開いたまま尋ねると、カードが画面文脈として渡る（SA層の解決器 `method_card`: 一般の説明の欄と §6.4 の事実を渡す。AI は同じ言葉で答える） | 学習者・教員 |

各面の DTO には `method_card`（参照）を additive に足すだけで、説明文は載せない。

### 8.3 行き先が無いとき

`other` の操作・カードの取得失敗は、ボタンを出さずに事実文 1 行（MC11）。空のカードを開かない。

## 9. 分からなかったときの出口

カードの下に「まだ分からない」を置く。押すと、次の 3 つを同じ重さで出す（どれかを勧めない・MC8）。

1. **先に知っておくこと** — `requires` の先のカード（§9.2）。
2. **この論文での例** — §6.4 の区画へ（一般のカードを文脈なしで開いていたとき）。
3. **このカードについて尋ねる** — 対話欄へ。カードが画面文脈として渡る（§8.2）。

### 9.1 カードを直す回路

- 学習者が「まだ分からない」を押した事実を、痕跡 kind **`card_unclear`**（`payload` = カードのキー・版・段。自由記述なし）
  として残す。`core/trace_registry.py` に宣言する（問いの軌跡 × / 教員向け = k-匿名の集約のみ / わたしの地図 × /
  わたしの記録 ○）。取り消しは既存の状態遷移。
- 教員向けの集約 `GET /api/admin/method-cards/unclear-insights`: カード × 版の単位で、k 未満は出さず、レンジだけ。
  個人は見せない・評価に使わない。制度指標カタログに 1 件登録する（IG4）。
- G層ルール `method_card.unclear_pending`（recommended・道案内のみ）: 集約に出たカードがあり、その版以降に凍結が無い。
  新しい版を凍結すれば消える（完了フラグを持たない）。
- 直すのは教員（下書きの編集 → 凍結）。**集約は版ごと**なので、直した後も声が続くかが分かる。
- 教員自身の「まだ分からない」は痕跡にしない（教員はその場で直せる）。

### 9.2 前提

- ライブラリの関係の語彙に **`requires`**（from = カード、to = 先に知っておくこと）を足す。候補 → 確定は既存の
  `decide_relation`。カードに出すのは確定済みだけ・1 段だけ（連鎖を自動でたどって並べない）。
- 先がカードを持つエントリならそのカードを開く。カードを持たない概念なら名前だけ出し、既存の経路（記号の定義・
  前提の説明の 3 段解決）へ送る。**前提のカードを自動で作らない**（作るのは教員、または §12.2 の明示操作）。
- 同梱カードの `requires` は同梱の中だけで閉じる（外の概念を前提に書かない）。

## 10. 保存

### 10.1 migration（次の空き番号・実装時に採番・1 本）

- `element_identity_links.instance_element_type` の CHECK に `derivation_step`（086 と同じ張り替えの手順）。
- `knowledge_relation_kinds` に `requires` をシード（`core/schema.py::CONCEPT_RELATION_KINDS` と一致・テストで固定）。
- 新しい表は作らない。`library_entries` に列を足さない（カードは `body.card`）。

### 10.2 同梱カード

- `backend/library_common/method_cards.json`（族と型のカード。`entry_type='method'`・`domain_key='unassigned'`）。
  既存のシード取込（`core/library/seed.py`）が冪等に取り込み、初版を凍結する。型のエントリは族のエントリへ `broader`。
- エントリとの対応は固定のキー（`candidate_key = "mc|family|{family}"` / `"mc|kind|{kind_key}"`）で引く。
  いまのシード取込は「分野・名前・種別」の一致で既存行を見分けるので、教員がカードの名前を直すと次の起動で同じカードが
  もう 1 枚できる。同梱 JSON に `seed_key` を書けるようにし、あるときはそのキー（`candidate_key`）で見分けるよう取込を広げる
  （`seed_key` の無い既存の同梱部品の挙動は変えない）。
- 取込は既存行を上書きしない（教員が直した同梱カードを、次のリリースの文言で戻さない）。同梱の文言を変えたいときの
  扱いは実装時に決める（候補として横に置く・上書きしない、のどちらか）。

### 10.3 読み口

- 学習者向けは最新の**凍結版**の content だけを読む（`store.get_frozen_entry_for_learner` に `card` を additive で足す）。
- 教員向けは下書きと凍結版の両方（どちらを見ているかを示す）。

## 11. API

| メソッド | パス | 権限 | 中身 |
|---|---|---|---|
| GET | `/api/admin/method-cards/{card_key}` | TEACHER | カードの DTO。`document_id` + `step_id` を付けると §6.4 の区画つき（document の閲覧可が条件） |
| GET | `/api/admin/method-cards` | TEACHER | 族 → 型 → 名前のある手法の一覧（一望） |
| POST | `/api/admin/documents/{id}/method-kinds/propose` | TEACHER + 編集権 | §4.3（型の読み取り） |
| POST | `/api/admin/documents/{id}/derivation-steps/{step}/method-card/draft` | TEACHER + 編集権 | §12.2（名前のある手法の原案） |
| GET | `/api/admin/method-cards/unclear-insights` | TEACHER | §9.1 の集約 |
| GET | `/api/learning/courses/{cid}/method-cards/{card_key}` | 受講 | 凍結版のカード。`document_id` + `step_id` はコースのソースの中だけ（不可視と不在は同じ 404） |
| POST | `/api/learning/courses/{cid}/method-cards/{card_key}/unclear` | 受講 | §9.1 の痕跡 |

- カードの編集・凍結・関係・同一性リンクの確定は**既存の API**（ライブラリ・W層の identity-links）を使う。DELETE なし。
- 学習者向けルーターは `LearnerDisplayRoute`。式と絵の仕様のキーは `display_projection.VERBATIM_KEYS` に登録する。
- 教員向けは `TeacherDisplayRoute`。監査は既存の `AUDIT_ENTITY_LIBRARY_ENTRY` と同一性リンクの監査に乗せる。

## 12. AI を使う箇所

| 箇所 | 入口 | 回数 | 出力の扱い |
|---|---|---|---|
| 12.1 型の読み取り（§4.3） | 教員の明示操作 | 教材 1 本 1 コール | 候補の同一性リンク |
| 12.2 名前のある手法の原案 | 教員の明示操作（手順 1 つ） | 1 コール | 候補の `method` エントリ（`cand|mc|…`）+ 候補リンク |

- 12.2 の検査: 親の型が語彙にある / 欄が §6.1 の形 / 絵の仕様が図解の検査を通る / 内部 ID なし。通らない欄は空にして残りを保存する。
- 12.2 は概念レジストリの **O-6**（候補行を AI が起こしてよいか）に従う。否なら候補の置き場だけ別表に差し替える。
- 学習者の経路では AI を呼ばない（カードの表示・「まだ分からない」は LLM 0 回）。対話は既存の上限に相乗り。
- 構成図・カードの表示・決定論の型は LLM 0 回。

## 13. UI・アンカー・マニュアル

- カード部品（§8.1）: 見出し（絵柄 + 印・名前・系統 › 族）/ 出所の印 / 一言 / 図と一般の形 / 同系との違い / 使う場面・
  効かなくなる条件 / この論文での使われ方 / 先に知っておくこと / 「まだ分からない」。1 画面に収め、縦に流さない。
- 文言はサーバが解決した日本語を素通し（JS に族・型の日本語名を書かない）。
- 管理画面のアンカー（カードを開く・型の読み取り・候補の確定・原案を作る）と学習画面のアンカー（カード・まだ分からない）を
  3 点セットで揃える。件数の正本はテスト。マニュアルは `teacher/26-admin-graph-review.md` と `student/02-student.md` に節を足す。
- JS を変えたら `admin.html` / `index.html` の `?v=` を上げる。

## 14. 効いたかの確かめ方

「カードを作った」では完了にしない。

| 何を確かめるか | 方法 |
|---|---|
| どの面からもカードに届く | 全ての面の DTO 組み立てが §8.1 の解決器を通ることを静的検査で固定 + 実物の論文で各面から歩く |
| カードを見て分かる | 教師と学生のペルソナ（初見の評価役）に実物のカードだけを見せ、「何をする操作か・何が失われるか・どこで使えなくなるか」を言えるかで評価する |
| 直したカードが効いた | §9.1 の集約を版ごとに見る（新しい版に声が続くか） |
| 型の語彙が足りている | §4.3 の `unspecified` の取りこぼし報告 |

カードを開いた回数は記録しない（視聴を記録しない方針のまま）。「読まれたか」は上の 2 行目と 3 行目で見る。

## 15. オーナー判断

| # | 問い | 推奨 | 理由 |
|---|---|---|---|
| MC-O1 | AI が原案を書いた「名前のある手法」のカードと、AI が読んだ型の結び付けを、教員の確定前に学習者へ見せるか | **見せない**（学習者に届くのは凍結版と確定済みの結び付けだけ） | 置き場を共通ライブラリにしたので、「学習者向けは凍結版だけ」という既存の規律（KR2）がそのまま当たる。族と型のカードは同梱で必ず在るので、見せなくても行き先は空にならない。図解の裁定（未確認を印つきで見せる）は 1 論文の中の素材の話で、論文をまたぐ共有物には広げない |
| MC-O2 | 学習者の「まだ分からない」を、k-匿名の集約として教員に見せるか | **見せる** | カードを直す材料が他に無い。個人は出さない・評価に使わない・制度指標カタログで定義を公開する・本人のわたしの記録に出る、を条件にする |

起票時の会話では MC-O1 を「見せる」と推奨していた。カードの置き場と同梱カードを決めた結果、推奨を「見せない」に改めた。
従属: §12.2 は概念レジストリの O-6 に従う。

## 16. 段階

| 段 | 中身 | AI | migration |
|---|---|---|---|
| Phase 0 | 型の語彙の実測（§5.3）。表を確定する | 0 | なし |
| Phase 1 | 語彙・同梱カード・解決器・カード部品・構成図と式の詳細層からの誘導・決定論の型と印・前提（`requires`） | 0 | 1 本 |
| Phase 2 | 型の読み取り（§4.3）・候補の確定の画面・未確認の印 | 1 コール / 教材 | なし |
| Phase 3 | 名前のある手法の原案（§12.2・O-6 従属）・一望の画面 | 1 コール / 手順 | なし |
| Phase 4 | 学習者側（降下路・対話の画面文脈・「まだ分からない」・集約・G層・制度指標） | 0 | なし |

各段の終わりに §14 の確かめを行う。Phase 1 は第 1 波（語彙・同梱カード・解決器 = UI なし）と第 2 波（カード部品・誘導・
アンカー・マニュアル）に分ける。

## 17. 設計時の検査（pre-mortem）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 型の語彙・印・同梱カードを別々の場所に置く | `duplicate-canonical-sources` | 語彙はサーバ 1 表、印は JS 1 表、文言は同梱 JSON。3 つのキー集合の一致をテストで固定（§5.1） |
| カードへの誘導を面ごとに足す | `rule-enforced-per-surface` | 解決器とカード部品を 1 つずつ（§8.1）。面は参照を足すだけ。全面が解決器を通ることを静的検査で固定 |
| カードはあるのに開く場所が無い | `available-but-unwired` / `last-mile-missing` | 実物の論文で、各面 → カード → 論文での該当箇所・前提・対話 を通しで歩く（§14） |
| 型に入らない手順・族が `other` | `information-dropped-as-unrepresentable` | `unspecified` と事実文で残し、取りこぼしを報告する（§4.3 / §8.3） |
| カードが在ることを「説明した」とみなす | `completion-defined-by-proxy` | 完了はペルソナの評価と版ごとの集約で見る（§14）。声が無いことを「分かった」と読まない（k 未満は出ないだけ） |
| 型の読み取りを再実行する | `reexecution-overwrites-human-decision` | 既にリンクのある手順には作らない。確定・見送りを倒さない（MC6） |
| 再解析で手順が入れ替わる | `id-not-stable-across-versions` / `stale-derivative-served` | リンク先は live 行の UUID。一致しない手順のリンクは表示に出さない（§4.2）。カードは版を持ち、集約は版ごと |
| カードのキー・エントリの ID・手順の ID を同じ引数で受ける | `id-namespace-conflated` | 参照は `{card_key, level}` の形に固定し、手順は `document_id` + `step_id` で別に受ける |
| 論文での使われ方を出す | `condition-not-propagated` | document の可視性とコースのソースを問い合わせの中で強制する。学習者は凍結版だけ（§10.3 / §11） |
| 型の読み取り・原案の失敗 | `failure-reported-as-success` | 200 + 事実文で返し、何も保存しない。カード取得の失敗はボタンを出さない |
| 学習者向けの読み口の戻り値を広げる | `contract-changed-one-side` | `get_frozen_entry_for_learner` の既存の消費者（共通部品の面）を列挙して確かめる |
| 型をキーワードで決めたくなる | `substring-match-false-positive` | 決定論は操作の語の完全一致だけ。材料の読み取りは §4.3 の検査つきの選択だけ |
| 同梱カードを名前で見分ける | `id-not-stable-across-versions` | 取込は `seed_key` で見分ける。名前を直しても二重にならないことを確かめる（§10.2） |
| 解析が書いた要約を原文として見せる | `wording-mismatch` | 引用の枠には逐語根拠だけ。要約は「解析による要約」と示す（§6.4） |

読んだ解決原理: `route-all-surfaces-through-one-point`（§8.1 に採用。派生形「上流の入力を変える」は A層非改変のため見送り）/
`sync-by-stable-key-and-protect-human-decisions`（§4.2 に採用）/ `enforce-condition-in-query-with-required-argument`（§11 に採用）。

当たらない族: 順序と予算（外部 API を足さない。LLM は教員の明示操作の 2 箇所だけで、既存の日次上限の型に乗せる）。

## 18. 非スコープ（v1）

- 実際の式を計算して描く曲線・値を動かせる図（検証シミュレーション層の実行基盤に乗せる別の判断）
- 名前のある手法に固有の絵柄・印
- カードの文言の AI による書き直し（原案の生成だけ。直すのは教員）
- 前提のカードの自動生成・前提の連鎖の自動展開
- 学習者がカードを作る・カードへ異議を書く（作業台の自分の部品とは別）
- 理解度の推定によるカードの出し分け・自動表示・督促（MC8）
- カードを開いた回数の記録
- 構成・診断・比較・検証の族の型（初期案では置かない。実測で必要が出たら足す）
- 図解（論文の図解）・作業台・検証シミュレーションの画面からの誘導（解決器は使える形で置く。配線は別の判断）

## 19. 実施の記録（2026-11-29〜30・Phase 0 とカードの原案）

### 19.1 やり方

- 対象は開発用 DB に取り込み済みの論文のうち、式の手順を持つ 32 本。式のつながりの手順（equation_chain / system_level）は 6,702 件で、
  同じ要約の手順をまとめると 1,488 件。これを 6 つの束に分け、読み取り係（AI）が束ごとに全件へ「初期案の型」「やり方の短い言い回し」
  「解析が付けた操作の語が中身と合っているか」「名指しされた手法」を付けた。
- 言い回しの頻度と「当たらない」の理由から語彙を作り直し（§5.2）、別の係が全件を最終の語彙に当て直して被覆を数えた。
- 体制は、指揮（語彙・契約・検収・道具）と実務（読み取り・カードの原案・下絵の描画・評価役・審判・直し）を分けた。
  道具（検査・見本ページ・撮影・束分け）は作業フォルダに置き、成果だけを `docs/features/samples/method_cards/` に写した。

### 19.2 分かったこと 1 — 解析の操作の語は 15% が中身と合っていない

| 解析の語 | 手順 | 中身と合わない | 多い行き先 |
|---|---|---|---|
| 正規化（normalize） | 115 | 67 | 定義 43・結果の導出 13 |
| 近似（approximate） | 129 | 42 | 定義 14・結果の導出 5・求解 5 |
| 制約を適用（apply_constraint） | 133 | 31 | 定義 13・結果の導出 12 |
| 代入（substitute） | 82 | 25 | 結果の導出 11・定義 5 |
| 求解（solve） | 46 | 14 | 定義 10 |

- 原因は `derivation_chain/agent.py::_infer_operation`。式の要約文に `normaliz` / `approximat` / `solve` / `constrain` などの文字列が
  含まれるかを先に見て語を決めている（"renormalization"・"the … approximation"・"constraints on …" を含む定義の式が、その語になる）。
- 式の種別（definition / result …）を先に見る単純な規則に替えても、読み取り係の判定との一致は 85% → 87% にしか上がらなかった。
  規則の差し替えでは直らないので、**型の読み取りと一緒に族も読み直す**ことにした（§4.3）。構成図のアイコンは、読み直しの確定までは
  解析の語のままで、族が違っている手順がある。
- 式の手順に現れる操作の語は 14 種で、語だけで型まで決まるのは `apply_definition` だけだった（起票時の「動詞の段で区別があるもの」は
  claim の手順の語で、式の手順には現れない）。

### 19.3 分かったこと 2 — 語彙の被覆

- 最終の語彙（33 の型）で型が付いたのは 1,488 件中 1,267 件（85%）。多数の式を束ねただけの手順 70 件を除くと 89%。
- 定義が全体の半分（733 件）を占め、「組み合わせで定める」215・「形を仮定して置く」95・「分解して定める」95・「取り方を選ぶ」88 と分かれた。
  語だけでは 1 種類に見えていた所に、やり方の違いが最も多くあった。
- 型が付かなかった 151 件の主な束: 近似を伴う導出 25（族を近似に読み直す対象）/ 大きさの見積もり・比例の読み取り 31（「見積もりで求める」を追加）/
  線形化 14（型を置かない）/ 演算子を定める 13（型を足さず族のカードへ）。
- 名指しされた手法は 89 件。手続き・近似・変換・推定に当たる 60 件をカードにし、模型・方程式・効果・量の名前 13 件は対象外にした
  （手法のカードではなく、ライブラリのほかの種別に当たる）。

### 19.4 分かったこと 3 — 絵

- 原案の 1 周目では、作者が絵を付けられたのは 102 枚中 30 枚ほどだった。絵の部品集（論文の図解用）には、近似と元の式が重なる範囲・
  項を落とす・式をはめる・変数を取り替える、といった手法の要点を描ける型が少ない。
- カード用の下絵を閉じた型で足した（30 型。契約は当時は見本フォルダの `sketch_contract.json`（2026-12-05 に `backend/core/method_cards/sketch_contract.json` へ移した — §24）、描画は `mc-sketch.js`）。
- 名前のある手法では、一般的な下絵を当てると別の手法と同じ絵になり、評価役が「どちらの手法の絵か分からない」「本文と逆に見える」と
  答えた。**名前のある手法の絵は、その手法に固有の要点を描けるときだけ付ける**ことにした。

### 19.5 教師役・学生役による読み合わせ

- 役: 学生役 = 修士 1 年（学部は物理・専門の呼び名は中身を説明できない・カードだけから答える）。教員役 = 指導教員（自分の言い直し +
  内容の誤り・言い過ぎ・学生が起こしそうな誤解）。どちらも撮影したカードの画像だけを見る（原稿・意図は見ない）。周ごとに新しい役を立てる。
- 審判: カードごとに書いておいた「伝えたい要点」「起こしてはいけない誤解」（画面に出さない欄）と、両役の言い直しを突き合わせる。
  合格 = 要点がすべて学生役の言葉に現れる・誤解が出ない・教員役の誤りの指摘が無い・絵から要点が読める・学生役が「説明できない」ではない。

| 周 | 対象 | 合格 | 直し | 直しの主な理由 |
|---|---|---|---|---|
| 1 | 105 枚 | 23 | 82 | 言い過ぎ・前提の抜け 77 / 分からない語 61 / 絵 39 / 要点が伝わらない 12 / 誤解 3 |
| 2 | 変わった 87 枚 | 43 | 44 | 言い過ぎ・前提の抜け 31 / 分からない語 31 / 絵 14 / 要点が伝わらない 10 |
| 3 | 変わった 45 枚 | 19 | 26 | 分からない語 24 / 言い過ぎ・前提の抜け 23 / 絵 8 / 要点が伝わらない 6 |
| 4 | 変わった 27 枚 | 17 | 10 | カードの中の食い違い・量の向きや出所の抜け（どれも 1〜2 か所の直しに絞れた） |
| 5 | 変わった 10 枚 | 6 | 4 | 要点が下の欄にしか無い / 一般の形が本文・例と食い違う |
| 6 | 変わった 4 枚 | 3 | 1 | 欄どうしで対象の限定が食い違う（1 語の直し） |
| 7 | 変わった 1 枚 | 1 | 0 | — |

全体の合格は 23 → 61 → 79 → 95 → 101 → 104 → 105（105 枚中）と進み、7 周目で全カードが合格した。
合格は「AI の教師役・学生役の読み合わせで、意図した要点が伝わった」という意味で、内容を人の専門家が確かめたという意味ではない（§19.6）。

- 1 周目から、カードの骨子（何をする・何が失われる・どこで使えなくなる）は大半が伝わっていた。直しの中心は、教員役が挙げる
  **言い切り**（「何も失われない」「いつでも戻せる」）と**前提の抜け**、名前のある手法の冒頭の**説明の無い専門語**、絵だった。
- 道具の側で直したもの: 長い式を切って渡していたために式が壊れていた（全文で渡し、長すぎる式・描けない式はカードに出さない）/
  同じ親というだけの手法が比較の表に並んでいた（混同しやすい相手を指定したときだけ並べる）/ 無関係な 2 つの式が矢印でつながっていた
  （入力の式は、作者が確かめたときだけ出す）/ 引用に TeX の命令が残っていた / 族のカードにも「効かなくなる条件」を必須にした。

- **3 周目で打ち手を変えた**。2 周つづけて残ったカード（専門的な名前のある手法）は、文を足して直すと、周ごとに別の語・別の但し書きが
  引っかかった。新しい教員役は毎回別の「あればなお良い」を挙げ、前の周の指示で削った但し書きを次の周が「無い」と言う行き来も起きた。
  そこで、(a) 専門語は本文に詰めず「このカードの言葉」（3 つまで・1 行の言い換え）に出す、(b) 2 回指摘された絵は外す、
  (c) 記号の説明が付かない一般の形・食い違う例の式は出さない、(d) 審判には前の周の指示を渡し、「それを知らないと新入生が間違った
  計算や解釈をするか」で採否を決めさせる、とした。3 周目の直しになった 26 枚のうち 17 枚がこれで合格した。
- 4 周目で、比較の欄が相手カードの対比文（相手の兄弟に向けて書いた文）をそのまま借りており、「このカードとの違い」になっていない行が
  見つかった。比較の行に組ごとの文を持てるようにした。

### 19.6 設計への反映と、残っていること

- 反映済み: 族の読み直し（§4.3）・確定した語彙（§5.2）・カード用の下絵（§6.3）。
- カードの欄に足すもの（実装時。§6.1 の表に無い欄）:
  - `glossary`（このカードの言葉。専門語を 3 つまで、1 行で言い換える。一言の説明のすぐ下に出す。将来は前提のカードへの入口）
  - `compare_with`（比較の相手。名前のある手法は同じ親の全員ではなく、混同しやすい相手だけ。相手ごとに「このカードとの違い」の文を持てる。
    相手がいなければ比較の欄を出さない）
  - `intent`（伝えたい要点・起こしてはいけない誤解。画面に出さない。カードを直すときの確かめに使う）
  - 例の `show_formula` / `show_input`（式を出すか。入力の式は「この式からこの式へ」を確かめたときだけ）
- カードを直すときの決まり（§9.1 の回路に入れる）: 要点は一言の説明か対比の文に置く（下の欄にだけ置いた要点は届かなかった）/
  言い切りには条件を添える / 絵・一般の形・例の式は、要点と食い違うなら載せない / 直すときは前の指示を見て行き来させない。
- 下絵の中の数式で、平方根の線が描画されないことがあった（作者は $K^{1/2}$ の形で書いて避けた）。実装で下絵を作り込むときに直す。
- **見本のカードはどれも AI が書いた原案**で、人の専門家は確かめていない。族と型のカードも同じ（見本では「同梱予定の原案（未確認）」と
  表示している）。同梱する前に人が読むこと。


## 20. Phase 1 の実装の契約（2026-11-30）

Phase 1 は教員向けのグラフレビューまで。**migration なし・LLM 0 回**。§16 の表から変えた点: 同一性リンクの要素型と関係の語 `requires` は
Phase 2 / Phase 4 で使うので、migration はそのときに足す。名前のある手法 60 枚は見本フォルダに置いたままにする（§12.2・O-6 従属）。

### 20.1 同梱カード

- `backend/library_common/method_cards.json`: 族 12 + 型 33 の 45 件。見本フォルダの `cards_src/family.json`・`kinds_*.json` から作る
  （`backend/scripts/build_method_card_seed.py` が変換。手で二重管理しない）。1 件の形:
  `{"seed_key": "mc|family|approximates" | "mc|kind|approximates.truncate_order", "review_status": "candidate", "entry_type": "method",
  "name", "summary"(= one_line), "body": {"method_card": {"key", "level", "family", "parent", "card"{§6.1 の欄 + sketch / picture},
  "glossary", "requires", "intent"}}}`。`examples` は入れない（論文での使われ方は §6.4 の読み時の組み立て）。
- **同梱カードは候補（`review_status='candidate'`）で取り込み、凍結しない**。AI の原案を人が確かめる前に確定済みとして置かないため（§19.6）。
  教員がライブラリの既存の確定操作（entry の review → 凍結）を行うと「教員が確認」になる。
- シード取込（`core/library/seed.py`）の追加: `seed_key` があれば `candidate_key` に書き、既存行の判定を `candidate_key` で行う。
  `review_status` が `candidate` の件は初版凍結をしない。`seed_key` の無い既存の同梱部品の挙動は変えない。

### 20.2 core（`backend/core/method_cards/`・FastAPI / LLM 非 import）

| ファイル | 中身 |
|---|---|
| `vocab.py` | `METHOD_KINDS`（33・`(kind_key, family, label, mark)`）/ `OPERATION_TO_KIND`（語 → 型。Phase 1 は `apply_definition` だけ）/ `card_key_for_family` / `card_key_for_kind` / `seed_key_for(card_key)` |
| `schema.py` | カードの欄の Pydantic モデル（字数の上限は見本の `tools/build.py` と同じ）・出所ラベル（`candidate` →「同梱予定の原案（未確認）」/ `confirmed` →「教員が確認」） |
| `resolve.py` | `card_ref_for_family(family)` / `card_ref_for_operation(operation, family)` / `card_refs_for_members(members)`。戻り値 `{card_key, level, name, mark}`。DB を読まない（語彙だけ）。`other` と語彙に無い族は `None` |
| `store.py` | `load_cards(session)` — `library_entries` の `candidate_key LIKE 'mc|%'` かつ `status='active'` の行（候補を含む）を読み、`{card_key: row}` を返す。SELECT のみ |
| `projection.py` | `build_card_dto(cards, card_key)` — 欄・兄弟（同じ親・同じ段。`contrast_line` を並べる）・出所ラベル・`glossary`・`requires`。`build_step_context(...)` — §6.4 のうち 入力の式 → 出力の式 と逐語根拠 2 件まで（材料が無ければ事実文）。`intent` は DTO に出さない |

### 20.3 API（`backend/api/routes/method_cards.py`・main.py 直接登録・`TeacherDisplayRoute`・`_require_teacher`・GET のみ）

- `GET /api/admin/method-cards` — `{groups: [{group, label, families: [{card_ref, kinds: [card_ref…]}]}]}`。
- `GET /api/admin/method-cards/{card_key}` — カードの DTO。`document_id` と `step`（`{derivation_id}:{step_id}`）を付けると `context` つき
  （`_ensure_document_viewable`。不可視と不在は同じ 404）。カードが無い（未取込）ときは 404 ではなく `available:false` + 事実文。
- 理論モジュール DTO（`GET .../theory-modules`）に additive: `icon_families[].method_card` / `modules[].process_icons[].method_card` /
  `modules[].members[].method_card` / `sinks[].method_card`（参照だけ。説明文は載せない = MC3）。
- 式・下絵の仕様のキーは `display_projection.VERBATIM_KEYS` に登録する。

### 20.4 画面（第 2 波）

- `frontend/public/js/method-card.js`（ES5・`window.MethodCard.open(ref, context)`・モーダル 1 つ・文字は textContent・数式は `EGMath`）と
  `method-card-sketch.js`（見本の `mc-sketch.js` を移す。絵の部品は `PaperPlates.renderPicture`）・`css/method-card.css`。
- グラフレビュー（`admin-graph-review.js` / `theory-architecture.js`）: 凡例の絵柄・詳細ペインの「工程」の行・成員の手順の行から開く。
  印（型の印）は詳細ペインの手順の行にだけ出す（札には Phase 2 で）。カードが引けない参照はボタンにしない（MC11）。
- アンカー `graph-review.method-card`（開く）/ `method-card.modal` + `ADMIN_UI_ANCHORS` + `docs/manual/teacher/26-admin-graph-review.md`。
  JS を足したら `admin.html` の `?v=` を上げる。

### 20.5 ガードレール

`test_method_cards_{vocab,seed,resolve,projection,api,guardrails,ui_static}.py`: 語彙 ⇄ 同梱 JSON ⇄ 印の表（JS）のキー一致 / core の非 FastAPI・非 LLM・
`DELETE FROM` 不在 / `intent` が DTO に出ない / 理論モジュール DTO の参照が全部 `resolve.py` を通る / 同梱カードが候補で入り凍結されない /
`seed_key` の無い既存部品の取込が変わらない / 権限と 404。

### 20.6 実装記録（第 1 波・2026-11-30）

作ったもの: `backend/scripts/build_method_card_seed.py`（見本の `cards_src/family.json`・`kinds_*.json` → 同梱 JSON・`--check` で差分検査）/
`backend/library_common/method_cards.json`（45 件・候補）/ `backend/core/method_cards/`（`vocab` / `schema` / `resolve` / `store` / `projection`）/
`backend/api/routes/method_cards.py`（GET 2 本・`TeacherDisplayRoute`・`_require_teacher`）/ テスト `test_method_cards_{vocab,seed,resolve,projection,api,guardrails}.py`。
変えた既存: `core/library/seed.py`（`seed_key` → `candidate_key` 判定・`review_status: "candidate"` は凍結しない）/ `core/theory_modules/builder.py`・`schema.py`
（`method_card` 参照）/ `core/display_projection.py`（`VERBATIM_KEYS`）/ `api/main.py`（登録）/ `docs/backend/api.md` / `docs/architecture/layer_registry.md` / `tests/test_indicator_catalog_guardrails.py`（新しい GET 2 本を「集約ではない」に分類 — IG4）。
migration・A層・frontend は変えていない。

**契約と変えた点**

- **カードのキー**は見本と同じ `family:{family}` / `kind:{family}.{型}`（`card_key`）。`seed_key`（= `candidate_key`）は `mc|family|…` / `mc|kind|…` で、
  相互の変換は `vocab.seed_key_for` / `card_key_for_seed_key` の 1 箇所。
- **下絵の文字の欄**は DTO では `sketch.labels = [{slot, value}]` の列にした（保存の形 `{slot: value}` は変えない）。下絵の欄の名前 `limit`
  （`limit_arrow`）が教員向けの表示投影の禁止キーに当たり、値ごと落ちたため（`projection.sketch_for_dto`）。第 2 波の描画は列から欄を組み直す。
- **シードのバックフィル凍結**（版ゼロの同梱行を起動時に凍結する P0-7）から、`candidate_key` を持つ行を外した。教員が候補を確定した後、
  次の起動で教員の操作なしに凍結されるのを防ぐため（`seed_key` の無い既存部品は従来どおり）。
- 同梱カードの `mapping_justification` は `create_entry` の既定（`manual_curation`）のまま。同梱を表す語彙が無く、足すには migration が要るため。
- `requires` は見本どおり**名前の列**（同梱の中の文字列）で、ライブラリの関係（`requires`）は Phase 4。
- 理論モジュール DTO の参照は builder（`members[]` / `process_icons[]` / `sinks[]`）と `schema.icon_family_catalog()`（`icon_families[]`）で付ける。
  `members[]` は操作の語（`apply_definition` → 型）を使うため、route の後付けではなく builder で解決器を呼ぶ。参照の形は `{card_key, level, name, mark}`
  （`other` の族は `null`）。一望（`GET /api/admin/method-cards`）の参照にだけ `available`（取り込まれているか）を足した。
- `GET /api/admin/method-cards/{card_key}` は、語彙に無いキーも 404 にせず `available:false` + 事実文で返す（MC11）。`document_id` と `step` は
  両方そろえて渡す（片方だけは 422）。`step` の形が違うときは閲覧ゲートの後で 422。

**第 2 波が使う形**

- カードの DTO: `available` / `card_key` / `card_ref` / `entry_id` / `level` / `family` / `family_label` / `group` / `group_label` / `path_label` / `name` / `mark` /
  `status_label` / `frozen` / `one_line` / `contrast_line` / `keeps` / `loses` / `use_when` / `breaks_when` / `general_form` / `sketch` / `picture` / `glossary` /
  `requires` / `siblings`（参照 + `contrast_line` + `is_self`）/ `parent_ref` / `children` / `facts` /（`step` 指定時）`context` =
  `{available, step_formulas: {inputs, outputs: [{label, latex, reconstructed_mark?}]}, evidence: [{quote}], facts}`。`intent` は出さない。

**確かめた範囲**: 単体・ルート関数の直接呼び出し・TestClient の権限（学生 403）・教員向け表示投影を通した後の LaTeX と下絵の素通し・
見本からの同梱 JSON の再生成一致・シード取込の分岐（実 DB 不使用・store をモック）。

**確かめていない範囲**: 実 DB での起動時取込（45 件が候補で入り凍結されないこと・2 回目の起動で増えないこと）と、`load_cards` /
`load_step_material` の SQL の実行（`knowledge_derivation_steps` の `agent_step_id` の照合を含む）。docker を起動していない。画面（第 2 波）。

### 20.7 実装記録（第 2 波・2026-11-30）

作ったもの: `frontend/public/js/method-card.js`（ES5・`window.MethodCard = {init, open(ref, context), close}`・モーダル 1 つ）/
`frontend/public/js/method-card-sketch.js`（見本の `mc-sketch.js` をそのまま移した。`window.MCSketch`）/ `frontend/public/css/method-card.css`（接頭辞 `mc-`）/
テスト `backend/tests/test_method_cards_ui_static.py`。
変えた既存: `theory-architecture.js`（`groupStyle` / `shapeSvg` を公開・凡例の族の絵柄を `method_card` があるときだけボタンにする）/
`admin-graph-review.js`（工程の行・中の手順の行・吸い込み口の工程に「手法」ボタン、中の手順の行にだけ型の印。凡例と詳細ペインのボタンを委譲で配線）/
`admin.js`（`MethodCard.init({apiFetch})`）/ `admin.html`（CSS とスクリプト 2 本・`?v=`）/ `core/help_kb/admin_ui_anchors.py`（`graph-review.method-card` / `method-card.modal`）/
`docs/manual/teacher/26-admin-graph-review.md`（`{#method-cards}`）/ アンカー件数のテスト（455 → 457）/ `_ADMIN_FRONTEND_SOURCES`（`method-card.js`・`theory-architecture.js`）。

**契約と変えた点**

- **型の印の表を JS に持たない**。§7 は `theory-architecture.js` の `KIND_MARKS` を想定していたが、印は理論モジュール DTO とカード DTO の `mark`
  （正本 `core/method_cards/vocab.py`）をそのまま描く。表を二重に持たないため。ガードレールは「JS に印の文字列が表の数だけ並ばない」で見る。
- **見出しの順**は §20.4 の指示どおり、一言 → このカードの言葉 → 下絵（無ければ絵の部品）+ 模式図の注記 → 一般の形 → 同じ系統との違い →
  変わらない・失われる → 使う場面・効かなくなる → この論文での使われ方（context があるときだけ）→ 先に知っておくこと。
- `init(deps)` を足した（admin の `apiFetch` を注入。未注入のときは `/api` + `eg_token` の素の fetch に落ちる — 学習画面で使うときの備え）。
- 兄弟の名前はボタンにし、押すとそのカードに切り替わる（同じ context を引き継ぐ）。兄弟のボタンにも `graph-review.method-card` を付けた。
- 中の手順の行の context の `step` は member の `step_refs[0]`（`{derivation_id}:{step_id}`）。無ければ context なしで開く。

**確かめた範囲**: 静的テスト（ES5・公開・EGMath 経由・下絵の型 = 契約・印の表の不在・読み込み順・アンカー）。API なしの単体ページ
（`build_card_dto` → `project_for_teacher` で作った固定 DTO を返す差し替えの `apiFetch`）を描画用コンテナの Chromium で撮影:
族 3 枚（下絵・絵の部品・図なし + 言葉）・下絵の型 3 枚・絵の部品の型 1 枚・`available:false`・取得失敗・context つき 2 枚（式と根拠あり /
材料なしの事実文）。式の崩れ（`katex-error`）・はみ出しは 0。長い式は枠に収まるまで縮む。兄弟の切り替え・Esc・背景クリック・開く前の
フォーカスへの復帰を操作で確認。凡例の HTML からボタンが出てカードが開くことを確認。

**確かめていない範囲**: 実データのグラフレビュー画面での表示（開発スタック未起動。工程・中の手順・吸い込み口のボタンの並びと、
`step_refs` から組んだ step で第 1 波の `load_step_material` が実際に手順を引けるか）。狭い画面幅。学習画面からの利用（Phase 2）。

### 20.8 実機の確認（2026-11-30）

開発スタックを作り直して起動し、描画用コンテナの Chromium でテスト用の教員アカウントとして歩いた（教材は TeX 経路の 1 本）。

**確かめたこと**
- 起動時に同梱カード 45 枚が `library_entries` に入る（`review_status='candidate'`・凍結版なし）。3 回起動しても 45 枚のまま増えない。
- グラフレビュー → 「理論モジュール」で、図の下の凡例の族 7 つに「手法」ボタンが出る。押すと族のカードが開く。
- 図の部品を選ぶと、詳細の「工程」と中の手順の行に「手法」ボタンが出る。手順の行から開くと、`step_refs` から組んだ step で
  `load_step_material` が手順を引け、「この論文での使われ方」に入力の式 → 出力の式が描かれる。式の崩れ・ページのエラー・4xx / 5xx は 0。
- カードには「同梱予定の原案（未確認）」の札が出る。
- 型のカード 3 枚（次数で打ち切る・組み合わせて打ち消す・変数を取り替える）を実機の API から開き、型の印・下絵・一般の形・兄弟との違いの表が描かれる。

**見つけて直したこと（`core/method_cards/projection.py`）**
- 根拠の欄に式の逐語（生の TeX）がそのまま出ていた。上に描いた式と同じ内容なので、根拠の欄には散文だけを出す
  （式だけが根拠のときは「根拠が見つかりません」とも言わない）。
- 式の上に「番号なし: 式の先頭…」の見出しが付いていた。式そのものを下に描くので、番号の無い式には見出しを付けない。

**確かめていない範囲**: 型のカードが手順に当たる場面（この教材の手順は族までの解決だった）。吸い込み口のボタン。狭い画面幅。
PDF 経路の教材（理論モジュールが導出できないのでボタン自体が出ない想定）。人の専門家によるカードの確認。

## 21. Phase 2 の実装の契約（2026-11-30）

Phase 2 は「型の読み取り（§4.3）・候補の確定・未確認の印」。教員向けのグラフレビューの中だけで、学習者側は変えない。
**migration 1 本（105）・LLM は教員の明示操作 1 つだけ。**

### 21.1 §4.2 から変えた点 — 読み取りの置き場は専用の表

§4.2 は型の結び付けを同一性リンク（`element_identity_links`）に相乗りさせる設計だった。実装前に読み手を数えて、専用の表に改めた。

- 型は閉じた語彙のキーで、共通部品（開いた集合）ではない。同一性リンクは「論文の要素 ↔ 共通部品が同じもの」の記録で、
  読み手（ナレッジライブラリの同一性の候補・共通部品ごとのリンク一覧・所在の一覧・学習者の旅の相手の列挙・判断の文面の組み立て）が
  要素型ごとの分岐を持つ。手順 1 つにつき 1 行（教材 1 本で数十行）を足すと、これらの面すべてに「手順」の型の扱いを足す必要がある。
- 読み取りは「型」と「族の読み直し」の 2 つを 1 行に持つ。同一性リンクの「先のエントリ 1 つ」では族だけの読み直しを表しにくい。
- 部品の短い名前（`theory_part_names`・migration 103）が同じ形（教員の明示操作で AI が候補を作る・確定は人・消さない）で専用の表を
  使っており、それに揃える。
- **名前のある手法（Phase 3）は §4.2 のまま同一性リンクを使う**（先が共通ライブラリのエントリで、同一性リンクの意味に合う）。
  `instance_element_type` の `derivation_step` はそのときに足す。

### 21.2 保存（migration 105 `method_step_kinds`）

| 列 | 中身 |
|---|---|
| `id` | UUID |
| `document_id` | UUID・`documents(id)` へ FK CASCADE |
| `step_id` | UUID・`knowledge_derivation_steps.id`（FK なし。再解析で手順が置き換わった行は live の手順に結べず、表示に出ない） |
| `family` | 読んだ族（`ICON_FAMILIES` のキー・`other` を除く） |
| `kind_key` | 読んだ型（`vocab.METHOD_KINDS` のキー）。型なし（族の読み直しだけ）は空文字 |
| `analysis_family` | 読み取り時点の解析の族（読み直しかどうかの判定用） |
| `evidence_quote` | 逐語の根拠（教員が手で付けた行は空） |
| `origin` | `ai` / `teacher` |
| `status` | `candidate` / `confirmed` / `dismissed` / `superseded` |
| `basis` | JSONB（モデル名など。画面に出さない） |
| `created_by` / `decided_by` | TEXT（users への FK なし） |
| `decided_at` / `created_at` / `updated_at` | |

- 手順 1 つにつき生きている行（`candidate` / `confirmed`）は 1 つ（部分一意索引）。
- DELETE なし（MC9）。語彙は CHECK ではなくコードで検査する（語彙から外した型の行を残すため。§5.3）。
- 版の語彙は `docs/architecture/layer_registry.md` §4 に 1 行足す。

### 21.3 core（`backend/core/method_cards/`）

| ファイル | 中身 |
|---|---|
| `readings.py` | 読み取りの store。`load_step_readings(session, document_id)` → `{agent_step_id: reading}`（live の手順に結べる `candidate` / `confirmed` だけ）/ `steps_with_any_reading`（候補・確定・見送りのある手順 = 再提案しない）/ `insert_candidates` / `decide(id, action)` / `set_by_teacher`（確定で入れ、前の生きている行を `superseded` に）。SELECT / INSERT / UPDATE のみ |
| `kind_material.py` | 読み取りの材料（非 LLM）。対象 = live の手順のうち `chain_type ∈ {equation_chain, mixed_chain}`・語だけで型が決まらない・読み取りの行がまだ無いもの。手順ごとに 操作の語 / 解析の要約（`agent_payload.reason`。「解析による要約」と示す）/ 前提の文 / 入力と出力の式の LaTeX / 逐語根拠。材料の同じ手順は 1 つにまとめる |
| `kind_prompt.py` | プロンプトと structured output の形（持ち手 `S1…`・族のキー・型のキーか `unspecified`・`evidence_quote`）。資料由来の文は untrusted 区画 + `UNTRUSTED_SOURCE_NOTICE`。族と型の一覧は `vocab` から組む（分野の語を書かない） |
| `kind_validator.py` | 項目単位の検査: 持ち手が実在 / 族が語彙にある / 型がその族の語彙にあるか `unspecified` / `evidence_quote` が渡した材料の逐語（空白を正規化した部分文字列）。満たさない項目だけ落とす |
| `kind_builder.py` | **読み取りの唯一の入口** `build_and_store_readings(session, document_id, *, user_id, model, before_llm)`。材料 → 0 件なら AI を呼ばず `skipped` → 束（20 件）ごとに 1 コール・1 操作 4 コールまで → 検査 → 保存。型が `unspecified` で族も解析と同じ項目は保存しない。取りこぼしは `coverage_report` の形（母集合 = 対象の手順 / 処理 = 読み取りを保存した手順）で返す。LLM の例外は外に出さず `failed` + 事実文（何も保存しない） |
| `resolve.py`（追加） | `card_ref_for_step(operation, family, reading)` — §4.1 の順（確定の読み取り → 語 → 型 → 候補の読み取り（教員の画面だけ）→ 族）。参照に `reading`（`confirmed` / `candidate` / なし）を足す。**順はここにだけ書く** |

- 族の実効値: **確定した読み取りだけ**が手順の族（アイコン・工程の並び）を変える。候補は変えない（印と文で示すだけ）。
- 理論モジュールの builder は `step_readings`（任意引数）を受け、表示の DTO だけに反映する。**保存行・stable_key・構造の指紋には渡さない**
  （TM11 / TM12。パイプラインのステージは読み取りを渡さない）。
- 上限 `METHOD_KIND_MAX_CALLS_PER_DAY`（操作の回数）・モデル `METHOD_KIND_LLM_MODEL`（空 = fast）・scene `method_cards`・
  feature `admin:method_kinds`（`KNOWN_FEATURES` / `llm_policy.scene_for_feature` / `_FEATURE_ENV_SETTINGS` の 3 点・可視性 6 軸の AI 通過点）。

### 21.4 API（`backend/api/routes/method_cards.py` に追加）

| メソッド | パス | 権限 | 中身 |
|---|---|---|---|
| POST | `/api/admin/documents/{id}/method-kinds/propose` | 教員 + 編集 | 型の読み取り。順は 権限 → モデル検証 → 材料 → 日次上限（AI を呼ぶ直前）→ 生成 → 保存 → 監査。上限超過は 429、LLM 失敗は 200 + 事実文 |
| POST | `/api/admin/documents/{id}/method-kinds` | 教員 + 編集 | 教員が手で付ける `{step, card_key}`（`family:…` か `kind:…`）。確定で入る |
| PATCH | `/api/admin/method-step-kinds/{reading_id}` | 教員 + 編集 | `{action: approve \| dismiss}`。不在・権限なしは同じ 404 |

- 理論モジュール DTO への追加（additive）: `members[].method_card.reading` / `members[].kind_reading`
  （`{id, status, status_label, family_label, name, mark, quote, family_differs, origin_label}` か null）/ `members[].analysis_family`
  （確定で族が変わったときだけ）/ `modules[].primary_mark`（主役の族の手順がすべて同じ型のときだけ `{mark, name, reading}`）/
  トップ `kind_legend`（この図に現れている型の参照の列・件数なし）。
- カードの DTO（手順つき）の `context.reading`: `{status_label, name, quote, facts}`（読み取りがある手順だけ）。
- 監査 `AUDIT_ENTITY_METHOD_STEP_KIND`（読み取りの操作 1 行・確定・見送り・手での付与）。DELETE なし。

### 21.5 画面（第 2 波）

- グラフレビューの「理論モジュール」: 「手法の型を読み取る」ボタン（結果は事実文。件数を出さない）。
- 詳細ペインの手順の行: 型の印（確定 = 塗り / 候補 = 輪郭だけ）・「AI の読み取り（未確認）: 族 › 型」・根拠の引用・[確定] [見送り]・
  「型を選ぶ」（族 → 型の一覧から。手で付けると確定）。族の読み直しがあるときは「解析では◯◯の操作」と事実で添える。
- 構成図の札の主役のバッジの角に印（`primary_mark`。候補は輪郭）。図の下の凡例に「この図に現れている型」（印 + 名前）と、
  輪郭の印の意味の 1 文。
- カード（`method-card.js`）: 「この論文での使われ方」に読み取りの出所と根拠。
- アンカー・マニュアル（`teacher/26-admin-graph-review.md`）・`?v=`。文言はサーバが解決した日本語を素通し。

### 21.6 設計時の検査（pre-mortem・Phase 2 の分）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 読み取りを再実行する | `reexecution-overwrites-human-decision` | 行のある手順（候補・確定・見送り）は対象から外す。確定・見送りを AI が上書き・再提案しない |
| 再解析で手順が置き換わる | `id-not-stable-across-versions` / `stale-derivative-served` | 読み取りは live の手順に結べる行だけを読む。結べない行は表示に出ない（消さない） |
| 読み取りを表示の族に反映する | `duplicate-canonical-sources` | 族の実効値は builder の 1 箇所。保存行・指紋には渡さない（テストで固定） |
| 候補を確定に見せる | `completion-defined-by-proxy` | 族を変えるのは確定だけ。候補は輪郭の印と「未確認」の文 |
| 取りこぼし（束の上限・検査落ち・`unspecified`） | `information-dropped-as-unrepresentable` | `coverage_report` の形で返し、画面には事実文で出す |
| LLM の失敗 | `failure-reported-as-success` | `failed` + 事実文・何も保存しない |
| 作ったのに届かない | `available-but-unwired` / `last-mile-missing` | 実機で 読み取り → 行の印 → 確定 → 札の印と行き先のカード を通しで歩く |
| 読み取りの入口の権限 | `condition-not-propagated` | 書き込み 3 本は document の編集権限。読み取りの行から document を引いてゲートする |
| 資料由来の文をプロンプトへ | （信頼境界 TB1〜TB4） | untrusted 区画 + 固定の注意文。`test_pdf_trust_boundary_guardrails.py` の対象に足す |

読んだ解決原理: `sync-by-stable-key-and-protect-human-decisions`（手順の UUID は stable_key で保たれる。読み取りはそこに結ぶ）/
`route-all-surfaces-through-one-point`（解決の順は `resolve.py`、読み取りの入口は `kind_builder.py` の 1 つずつ）。

### 21.7 非スコープ（Phase 2）

まとめて確定する操作 / 式の詳細層のノードへの印 / 名前のある手法（Phase 3）/ 学習者側（Phase 4）/ A層の操作の語の是正（IK-1300）。

### 21.8 実装記録と実機の確認（2026-11-30）

作ったもの: migration `105_method_step_kinds.sql` / `core/method_cards/{readings,kind_material,kind_prompt,kind_validator,kind_builder}.py` /
`resolve.card_ref_for_step` / `routes/method_cards.py` の POST 2 本・PATCH 1 本 / 理論モジュールの builder の `step_readings`（表示の DTO だけ）/
画面（`admin-graph-review.js`・`theory-architecture.js`・`method-card.js`）/ アンカー 3 件（`graph-review.method-kinds-propose` /
`method-kind-decide` / `method-kind-pick`）とマニュアルの節 / テスト `test_method_kinds_*.py`。

**契約と変えた点・決めた点**

- 読み取りの対象は、入力の式と出力の式を両方持つ手順（理論モジュールの成員になる手順と同じ）。材料の同じ手順は
  （操作の語・入力の式・出力の式）で 1 つにまとめる。
- 候補は、型つきのときだけ手順の行き先を型のカードに変える（`reading: "candidate"`）。族だけの候補は解析の族のカードのまま。
  確定は、型なしなら読み直した族のカードへ送る。語彙から外れた型の行は族のカードに落とす。
- 見送りは候補からも確定からも受ける（教員が自分の判断を取り下げる）。確定は候補からだけ。判断済みの行への操作は 409。
- `members[].kind_reading` に `analysis_family_label` を足した（候補でも「解析では◯◯の操作」と言えるように）。
- 読み取りを渡すのは `GET .../theory-modules` だけ。学習者向けの面・検証シミュレーション・部品の名前・パイプラインには渡らない。
- 型の凡例は折りたたみ（既定は閉じる）。並べると凡例が 4 行増え、図の領域が凡例にかぶさってボタンが押せなかった（IK-1303）。
- 札の印は、型が主役の族のものであるときだけ付ける。族の読み直しが未確定の候補では絵柄と印が食い違った（IK-1304）。
- 「型を選ぶ」は族ごとにまとめた一覧で、各族の先頭に「型は指定しない」（族だけを付ける）を置く。

**実機で確かめたこと**（開発スタック・TeX 経路の教材 1 本・テスト用の教員）

- migration 105 が起動時に入る。
- 読み取りの対象は 29 手順（材料をまとめて 24 件・束 2 つ）。AI の役は定額枠の Opus に代行させ（プロンプトを書き出し、応答を
  検査と保存に通した。従量の API は呼んでいない）、24 件すべてが検査を通って 29 手順に候補が入った。うち 12 手順は族の読み直し
  （例: 解析では「正規化」→「定義 › 形を仮定して置く」/ 解析では「近似」→「導出 › 計算を進めて求める」）。
- グラフレビュー → 理論モジュール: 札のバッジの角に印（候補は輪郭）。凡例の「この図に現れている型」を開くと 14 の型が並び、
  押すと型のカードが開く。部品を選ぶと手順の行に「AI の読み取り（未確認）: 定義 › 積分・変換で定める」と根拠の引用、
  [確定] [見送り] [型を選ぶ] が出る。手順の行から開いたカードは型のカードで、「この論文での使われ方」に読み取りの出所と根拠が出る。
- [確定] で行が「教員が確定」に変わり、札の印が塗りになる。族の読み直しを確定すると、手順の族・工程の並び・主役の族が
  読み直した族に変わる（保存行と構造の指紋は変わらない）。確定済みへの再確定は 409、確定の見送りで読み取りは表示から外れる。
- 読み取り済みの教材でもう一度「手法の型を読み取る」を押すと、AI を呼ばずに「対象の手順がありません」の事実文が出る。
- 監査に 読み取り・確定・見送り が記帳される。

**確かめていない範囲**: 従量の API での実際の応答（形の崩れ・逐語でない引用が落ちる割合）。束の上限（20 件 × 4 コール）を超える教材。
手で型を付ける操作の送信（一覧が出るところまで）。狭い画面幅。札の印の見分けやすさ（実寸では小さい）。
読み取った型と族の読み直しの妥当性を人の専門家が見ること。再解析の後に読み取りが手順へ結び直ること。


## 22. Phase 3 の実装の契約（2026-12-01）

Phase 3 は「名前のある手法」。**同梱の原案 60 枚を取り込む・手順に結ぶ（手で / AI の原案で）・一望の画面**。教員向けのグラフレビューの中だけで、
学習者側は変えない。**migration 1 本（106）・LLM は教員の明示操作 1 つ（手順 1 つにつき 1 コール）。**

### 22.1 名前のある手法のカード

- カードのキーは `named:{slug}`、段は `named`、親は型（`kind:{族}.{型}`）。置き場は族・型と同じ共通ライブラリ
  （`library_entries`・`entry_type='method'`・`domain_key='unassigned'`・`candidate_key = mc|named|{slug}`）。
- **同梱の原案 60 枚**: `backend/library_common/method_cards_named.json`（見本フォルダの `cards_src/named_*.json` から
  `build_method_card_seed.py` が変換。手で二重管理しない）。族・型の 45 枚と同じく**候補で取り込み、凍結しない**。
  `examples`（見本を作ったときの論文の項目）は入れない。`aliases` は `library_entries.aliases`、`compare_with` は `body.method_card` に入れる。
- **AI の原案**（§22.4）: `candidate_key = mc|named|d-{名前の正規化の sha256 の先頭 16 桁}`・`body.method_card.origin = "ai_draft"`。
  下絵・絵は付けない（v1）。
- 出所ラベル: 候補かつ `origin` なし =「同梱予定の原案（未確認）」/ 候補かつ `ai_draft` =「AI の原案（未確認）」/ 確定 =「教員が確認」。
- 印は親の型の印をそのまま使う（§7。固有の絵柄・印を作らない）。
- 型は閉じた語彙のまま（MC1）。名前のある手法は開いた集合で、分野の語を名前に持ってよい（§3）。

### 22.2 手順との結び付け（同一性リンク・migration 106）

- `element_identity_links.instance_element_type` の CHECK に `derivation_step` を足す（086 と同じ張り替えの手順）。コード側の正本
  `core/deliberation/schema.py::IDENTITY_LINKABLE_ELEMENT_TYPES` にも足す（W層 ElementRef の要素型にはしない — symbol / theory_module の前例）。
- `instance_element_id` = `knowledge_derivation_steps.id`（live 行の UUID）、`instance_document_id` = 教材、`shared_part_id` = 名前のある手法の
  エントリ。`mapping_justification`: 教員が手で結んだ分 = `manual_curation`、AI の原案 = `llm_candidate`。作成は既存の
  `identity_links.create_candidate`（常に候補で始まる）。教員が手で結んだ分は、作成の直後に同じ操作の中で確定する（`decide`）。
- 確定・見送り・取り消しは**既存の同一性リンクの API**（`/api/admin/deliberation/identity-links/{id}/confirm|reject|revoke`）を使う
  （見送りは理由必須 = KR7）。手法のカード側に判断の API を足さない。
- **同一性リンクの読み手をすべて確かめる**（`contract-changed-one-side`）: 要素型の日本語名・行の表示名の組み立て・所在の一覧・
  置き換わった行の判定（再解析で手順が live でなくなったリンクは判断の対象にしない）・学習者の旅からの除外（Phase 4 まで学習者に出さない）・
  管理画面の訳語の逐語ミラー。
- 手順 1 つに生きている結び付け（候補・確定）は 1 つまで（コードで検査。既にあれば新しく作らない）。

### 22.3 core（`backend/core/method_cards/`）

| ファイル | 中身 |
|---|---|
| `vocab.py`（追加） | `LEVEL_NAMED`・`CARD_KEY_NAMED_PREFIX`・`parse_card_key` / `seed_key_for` / `card_key_for_seed_key` が `named` を扱う・`draft_slug_for_name(name)` |
| `schema.py`（追加） | `MethodCardBody` が `named` を受ける（親は同じ族の型）・`aliases`（5 つまで）・`compare_with`・`origin`・出所ラベル・事実文 |
| `named_links.py`（新設） | `load_step_links(session, document_id)` → `{agent_step_id: link}`（live の手順 × 候補か確定のリンク × active で見送られていない `mc\|named\|` のエントリ。確定を優先）/ `appears_in(session, entry_id)`（確定リンクの教材の ID の列）。SELECT のみ |
| `resolve.py`（変更） | `card_ref_for_step(operation, family, reading, link=None, *, include_candidate=True)`。順: **確定の結び付け（名前のある手法）→ 確定の読み取り → 語 → 候補の結び付け → 候補の読み取り → 族**。参照に `link`（`confirmed` / `candidate` / なし）を足す。`card_ref_for_named(row)` |
| `projection.py`（変更） | 名前のある手法のカードの DTO（道筋「系統 › 族 › 型」・親の型の参照・別名・比較の相手 = `compare_with` があればそれ、無ければ同じ親の兄弟）/ 一望に型の下の名前のある手法 / `method_link_dto` |
| `name_material.py` / `name_prompt.py` / `name_validator.py` / `name_builder.py`（新設） | §22.4 |

- 理論モジュールの builder は `step_links`（任意引数）を受け、表示の DTO だけに反映する（`step_readings` と同じ扱い。保存行・指紋には渡さない）。
  **結び付けは族を変えない**（族を変えるのは確定した型の読み取りだけ）。

### 22.4 名前のある手法の原案（AI・教員の明示操作・手順 1 つ）

- 入口は `name_builder.build_and_store_draft(session, document_id, step, *, user_id, model, before_llm)` の 1 つ。
- 生きている結び付けのある手順は AI を呼ばずに事実文で返す。
- 材料（非 LLM）: 型の読み取りと同じ手順の材料（操作の語・解析による要約・前提の文・入力と出力の式・逐語根拠）+ その手順の実効の族と型 +
  **その族の名前のある手法の一覧（キー・名前・別名）**。資料由来の文は untrusted 区画 + `UNTRUSTED_SOURCE_NOTICE`。
- 出力（structured）: `decision` = `existing`（一覧のキーを 1 つ）/ `new`（新しいカードの原案）/ `none`（名前のある手法ではない）と `evidence_quote`。
  `new` は 名前・別名・親の型・カードの欄（§6.1）・用語・前提。
- 検査: `existing` のキーが一覧にある / `new` の親の型が語彙にある / `evidence_quote` が材料の逐語 / カードの欄が `schema` を通る
  （任意の欄が通らなければその欄を空にして残す。必須の欄が通らなければ原案を保存しない）/ 内部 ID なし。
- 保存: `existing` = 候補のリンクだけ。`new` = 候補のエントリ（同じ正規化名のエントリが既にあればそれを使う）+ 候補のリンク。`none` = 何も保存しない。
  同じ組が見送り済みなら作り直さず事実文（`create_candidate` の既存行の扱いのまま）。
- LLM の例外は外に出さず `failed` + 事実文（何も保存しない）。
- 上限 `METHOD_NAME_MAX_CALLS_PER_DAY`（既定 20）・モデル `METHOD_NAME_LLM_MODEL`（空 = fast）・scene `method_cards`・feature `admin:method_names`
  （3 点登録 + 可視性 6 軸の AI 通過点）。
- 概念レジストリの **O-6**（候補行を AI が起こしてよいか）は裁定待ち。ここでは教員の明示操作で起こすので、現状の扱い（候補は凍結できず学習者に届かない）のまま実装する。
  否と裁定されたら、原案の置き場だけ差し替える。

### 22.5 API（`backend/api/routes/method_cards.py` に追加）

| メソッド | パス | 権限 | 中身 |
|---|---|---|---|
| POST | `/api/admin/documents/{id}/method-names` | 教員 + 編集 | 教員が手で結ぶ `{step, card_key}`（`named:…`）。確定で入る |
| POST | `/api/admin/documents/{id}/method-names/draft` | 教員 + 編集 | `{step, model?}`。順は 権限 → モデル検証 → 材料 → 日次上限（AI を呼ぶ直前）→ 生成 → 保存 → 監査。上限超過 429・LLM 失敗は 200 + 事実文 |

- `GET /api/admin/method-cards` の一望に `kinds[].named`（参照の列）。`GET /api/admin/method-cards/{card_key}` が `named:…` を受け、
  `appears_in`（確定の結び付けがある教材のうち閲覧できるものの題名の列・件数なし・閲覧できない教材があるかは真偽値だけ）を返す。
- 理論モジュール DTO への追加（additive）: `members[].method_link`（`{id, status, status_label, name, origin_label, quote}` か null）。
  `members[].method_card` は結び付けがあれば名前のある手法のカードを指す。
- 監査は `AUDIT_ENTITY_METHOD_STEP_KIND` を使わず、同一性リンクとライブラリの既存の監査に乗せる（原案の操作 1 行は `AUDIT_ENTITY_LIBRARY_ENTRY`）。DELETE なし。

### 22.6 画面（第 2 波）

- 詳細ペインの手順の行: 「名前のある手法: ◯◯」+ 出所（未確認 / 教員が確定）+ [確定] [見送り]（見送りは理由を尋ねる）・
  「名前のある手法を結ぶ」（その族の一覧から選ぶ。型ごとに並べる）・「名前の原案を作る」（AI）。
- カード（`method-card.js`）: 名前のある手法の段（道筋・親の型へのリンク・別名・比較の相手・この手法が現れる論文）。
- 一望「手法の一覧」: 系統 → 族 → 型 → 名前のある手法。構成図の凡例の横から開く。どの行からもカードを開ける。
- アンカー・マニュアル（`teacher/26-admin-graph-review.md`）・`?v=`。文言はサーバが解決した日本語を素通し。

### 22.7 設計時の検査（pre-mortem・Phase 3 の分）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 同一性リンクの要素型を足す | `contract-changed-one-side` | 読み手を全部挙げて確かめる（§22.2）。CHECK とコードの集合の一致は既存のテストが固定 |
| 学習者の旅に手順のリンクが出る | `condition-not-propagated` | 学習者向けの除外を 1 つの型から集合にし、`derivation_step` を入れる |
| 同じ手法のカードが 2 枚できる | `duplicate-canonical-sources` | AI には既存の一覧を渡し、既存を選べる形にする。新規は正規化した名前のキーで既存行を引く |
| 原案をもう一度作る | `reexecution-overwrites-human-decision` | 生きている結び付けのある手順は AI を呼ばない。見送った組は作り直さない |
| 再解析で手順が置き換わる | `id-not-stable-across-versions` | リンクは live の手順に結べる行だけを読む。結べないリンクは判断の対象にしない |
| 候補を確定に見せる | `completion-defined-by-proxy` | 候補の結び付けは「未確認」と示す。学習者には出さない（Phase 4・MC-O1） |
| カードはあるのに届かない | `available-but-unwired` / `last-mile-missing` | 実機で 一望 → カード / 手で結ぶ → 行の表示 → カード / 原案 → 確定 を歩く |
| LLM の失敗・検査落ち | `failure-reported-as-success` / `information-dropped-as-unrepresentable` | `failed` + 事実文。落とした欄・原案は事実文で言う |
| カードのキー・エントリの ID・リンクの ID | `id-namespace-conflated` | 手で結ぶ API は `card_key`（`named:` だけ受ける）、判断はリンクの ID、で分ける |
| 資料由来の文をプロンプトへ | （信頼境界 TB1〜TB4） | untrusted 区画 + 固定の注意文。ガードレールの対象に足す |

読んだ解決原理: `sync-by-stable-key-and-protect-human-decisions`（リンクは手順の UUID に結ぶ）/ `route-all-surfaces-through-one-point`
（解決の順は `resolve.py`、原案の入口は `name_builder.py`）/ `enforce-condition-in-query-with-required-argument`（`appears_in` は閲覧できる教材だけ）。

### 22.8 非スコープ（Phase 3）

教材 1 本の手順をまとめて既存のカードに照らす AI の読み取り / AI の原案への下絵 / カードの文言の画面での編集（ライブラリの既存の編集を使う）/
前提（`requires`）のカード化 / 学習者側（Phase 4）/ 同梱の原案を人の専門家が確かめること。

### 22.9 実装記録（第 1 波・バックエンド・2026-12-01）

**作ったもの**: migration `106_method_named_links.sql`（CHECK に `derivation_step`）/ `core/deliberation/schema.py::ELEMENT_DERIVATION_STEP`
（`IDENTITY_LINKABLE_ELEMENT_TYPES` にだけ足す）/ 同梱 `backend/library_common/method_cards_named.json`（60 枚・`build_method_card_seed.py`
が `named_*.json` から生成・`--check` は 2 ファイルとも見る）/ core: `vocab.py`（`LEVEL_NAMED`・`CARD_KEY_NAMED_PREFIX`・`CARD_LEVELS`・
`draft_slug_for_name`）・`schema.py`（`NamedMethodCardBody`・`validate_aliases`・`named_parent_is_valid`・結び付けのラベルと事実文）・
`named_links.py`（新）・`resolve.py`（`card_ref_for_named` / `kind_level_ref` / `card_ref_for_step(..., link=None)`）・`projection.py`
（名前のある手法のカード・一望の `named`・`method_link_dto`）・`name_material.py` / `name_prompt.py` / `name_validator.py` / `name_builder.py`（新）・
`kind_material.py`（`step_item` / `add_step_evidence` / `load_texts` を切り出して共有）・`store.load_cards`（見送りを除く・`aliases`）/
理論モジュールの builder（`step_links`・`members[].method_link`）/ API 2 本と カード GET の `appears_in`。設定は `METHOD_NAME_*` の 3 点登録と
可視性 6 軸の AI 通過点。同一性リンクの読み手: 要素型の日本語名（`INSTANCE_TYPE_DISPLAY`・`element-vocab.js`）・`describe_instance`
（操作の日本語名 + 出力の式の印字番号・live でなければ置き換わりの事実文）・`STRANDED_ELEMENT_TYPES` / `instance_is_live(..., live_step_ids)` と
`routes/library.py` の `_live_step_ids`・`core/library/locations.py`（出力の式 → 入力の式）・学習者の旅の除外（`LEARNER_EXCLUDED_IDENTITY_ELEMENT_TYPES`
の集合・`fetch_confirmed_identity_links` も読み口で落とす）。

**契約から変えた点**:

- **親が族のカードの名前のある手法を許す**。同梱の原案 60 枚のうち 4 枚（構成・診断など型を置かない族、どの型にも入らない手法）は親が
  `family:…`。`NamedMethodCardBody` は「同じ族の型」か「同じ族のカード」を親として受ける。印は親が型のときだけ（族なら印なし）。一望では
  族の行の `named` に並べる（型の行の `named` に加えて）。
- **名前のある手法の絵は対象を選ぶ絵の型も使ってよい**（`NamedPicture`）。族・型のカードは従来どおり禁止（同梱の原案に `landscape_surface` 等がある）。
- **`link` キーは名前のある手法の参照にだけ付ける**（族・型の参照には足さない）。既存の参照の形を固定しているテストと画面を壊さないため。
- **凡例と主役の印は名前のある手法を親の型の段に戻して数える**（`resolve.kind_level_ref`）。名前のある手法は型の印を使うので、型の凡例・
  主役のバッジから外さない。
- **手で結ぶ API は手順の実効の族と同じ族のカードだけを受ける**（違えば 422 + 「先に型を付け直す」事実文）。結び付けは族を変えないので、
  族の違うカードを結ぶと構成図のアイコンとカードの族が食い違うため。
- **`derivation_step` は W層 ElementRef の要素型にしない**ので、`ElementRef` は `validate()` を通さずに直接組む（`create_candidate` は
  scope と `IDENTITY_LINKABLE_ELEMENT_TYPES` だけを検査する）。
- フロントの訳語ミラーは `admin.js` ではなく、`admin.js` が委譲する `element-vocab.js::ELEMENT_TYPE_LABELS`（逐語ミラーのテストあり）に 1 行。
  `admin.html` の `?v=` は第 2 波で上げる。
- `store.load_cards` は見送られた行（`review_status='dismissed'`）を読まない（族・型のカードも同じ扱いになる）。

**確かめていないこと**: 実 DB への migration 106 の適用（ランナーでの毎起動の再実行・082 / 086 との往復なし）・同梱 60 枚の起動時取り込み・
従量の API での原案の応答・第 2 波の画面からの一連の操作。

### 22.10 実装記録（第 2 波・画面・2026-12-01）

**作ったもの**: `admin-graph-review.js` — 手順の行の型の読み取りの下に名前のある手法の区画（`methodNameLinkHtml`・
`.graph-review-name-link[data-graph-review-name-step]`）。結び付けがあれば「名前のある手法: ◯◯」+ 状態 + 出所 + 引用、候補なら
[確定] [見送り]（既存の同一性リンクの `confirm` / `reject`。見送りは `window.prompt` で理由を尋ね、空なら送らない）。無ければ
「名前のある手法を結ぶ」（一望 API から、手順の実効の族の `kinds[].named` と族直下の `named` を型ごとの optgroup にした select）と
「名前の原案を作る」（confirm → `POST .../method-names/draft` → `facts` を行の下に）。どの操作の後も `reloadTheoryModulesKeepingView()`
で取り直し、事実文は同じ手順の行に戻す（`state.methodNameNotice`）。ツールバーに「手法の一覧」（`#graph-review-method-catalog`・
理論モジュール図のときだけ）。`method-card.js` — 名前のある手法の段（親のカードへのリンク・別名・「この手法が現れる論文」= 題名の列 +
閲覧できない教材の真偽の 1 文 + facts）、比較の相手は既存の区画で 1 件から並べる、`window.MethodCard.openCatalog()`（同じモーダルで
系統 → 族 → 型 → 名前のある手法・`available:false` は押せない行・カードの上に「← 手法の一覧へ」）。アンカー 4 件
（`graph-review.method-name-{pick,draft,decide}` / `graph-review.method-catalog`）とマニュアルの節（`{#method-names}` ほか）・`?v=`・
テスト `test_method_names_ui_static.py`。

**契約から変えた点**: 一望の入口は凡例の横ではなくツールバー（「手法の型を読み取る」の隣）に置いた（凡例は折りたたみで図の下に
あり、ボタンを足すと図の領域にかぶさる恐れがある — IK-1303）。確定済みの結び付けの取り消し（`revoke`）は画面に出していない。
型のカードに「この型の名前のある手法」を並べることは見送った（一望から辿れる）。

**確かめていないこと**: 実機での一連の操作（一望 → カード / 手で結ぶ → 行の表示 → カード / 原案 → 確定 / 見送りの理由入力）。
狭い画面幅での手順の行の折り返し。

### 22.11 実機の確認（2026-12-02）

2026-12-01 の実装の時点では開発スタック（Docker）に届かず未実施だった。12-02 に api-server と frontend を作り直し、§21.8 と同じ手順
（開発スタック・TeX 経路の教材 1 本・テスト用の教員）で歩いた。

**確かめたこと**

- migration 106 が起動時に入り、`element_identity_links` の CHECK に `derivation_step` が入る。再起動しても通る。
- 同梱 60 枚が候補で入り、凍結されていない（族 12・型 33 と合わせて 105 枚）。再起動しても増えない。
- 手で結ぶ API: 同じ族のカード → 201（確定で入る）/ 同じカードをもう一度 → 既存の行をそのまま返す / 結び済みの手順に別のカード → 409 /
  族の違うカード → 422 / 取り込まれていないカード → 422 / 無い手順 → 404。
- 原案: AI の役は定額枠の Opus に代行させた（プロンプトを書き出し、応答を検査と保存に通した。従量の API は呼んでいない）。3 件を
  流し、既存を選ぶ（ガウス平滑化）・新しく作る（「線形理論近似（ツリーレベル）」= `named:d-…`・AI の原案）・該当なし の 3 通りが
  それぞれ 候補の結び付け / 候補のカード + 候補の結び付け / 保存なし になった。結び済みの手順への要求は AI を呼ばずに事実文を返す。
- 画面（グラフレビュー → 理論モジュール）: 「手法の一覧」が 系統 → 族 → 型 → 名前のある手法 で開き、行からカードが開く。カードに
  道筋・親の型・別名・出所ラベル・比較の相手・「この手法が現れる論文」が出て、「← 手法の一覧へ」で戻れる。AI の原案のカードは
  下絵なしで「AI の原案（未確認）」と出る。
- 手順の行: 手で結んだ行は「名前のある手法: フーリエ変換 / 教員が確定 / 教員が結んだ」。「手法」ボタンは名前のある手法のカードを
  開き、「この論文での使われ方」に手順の式が出る。候補の行は [確定] で「教員が確定」に変わる。[見送り] は理由を尋ね、送ると行が
  「結ぶ / 原案を作る」に戻る。「名前のある手法を結ぶ」は族の一覧を型ごとに出し、選ぶと確定で入る。名前のある手法の無い族では
  「この手順の族には、取り込まれている名前のある手法がありません。」と出る。「名前の原案を作る」は確認の文を出し、該当なしの
  応答の事実文を行の下に出す。
- 結び付けは族・工程の並び・主役の族を変えない（結んだ後も部品の工程は「定義」のまま）。
- ナレッジライブラリの同一性の候補の一覧に、結んだカードが「式の手順」の行（論文の題・章・判断の記録つき）として出る。
- 監査に 結び付けの作成・確定・見送り が記帳される。
- 幅 900px でも手順の行は折り返して読める。

**実機で見つけて直したこと**

- 根拠の引用が式そのもの（`\begin{aligned}…`）のとき、生の TeX のまま出ていた。`\begin` で始まる引用は数式として描く。
  狭い幅でははみ出すので、引用の枠の中で横に送れるようにした。
- 印が 2 文字の型（「n次」など）で、印のピルが名前に重なっていた。管理画面の共通の `.dot`（幅 7px 固定）が効いていたため。
  カード側の規則で幅を打ち消した（Phase 2 から在った不具合）。
- どちらも `test_method_names_ui_static.py::TestQuoteRendering` で固定した。

**確かめていない範囲**: 従量の API での実際の応答（形の崩れ・逐語でない引用が落ちる割合）。画面の「名前の原案を作る」から
サーバの原案の経路までを 1 本で通すこと（画面の確認では、サーバで実際に得た該当なしの応答を返して表示だけを見た）。日次上限の 429 の表示。
閲覧できない教材があるときの「この手法が現れる論文」の 1 文。確定済みの結び付けの取り消し。原案のカードとリンクの保存が分かれて失敗する場合。
再解析の後に結び付けが手順へ結び直ること。AI の原案のカードと既存の一覧からの選び方の妥当性を人の専門家が見ること。

**残したもの**: テスト用の教材には、確定の結び付け 3 本（フーリエ変換 2・ガウス平滑化 1）、見送り 1 本、AI の原案のカード 1 枚（候補）が残っている。

---

## 23. Phase 4 の実装の契約と記録（学習者側・2026-12-02〜03・migration 109）

Phase 4 は「学習者がカードを読む・『まだ分からない』を残す・教員がその声を集約で見る」。LLM 0 回。
オーナー判断 MC-O1 / MC-O2（§15）は推奨どおりに実装した状態で、裁定待ち。

### 23.1 学習者に届くもの（MC-O1 = 未確定は見せない）

- 学習者に届くのは**凍結版のカード**と**確定済みの読み取り・結び付け**だけ。同梱のカード（族・型・名前のある手法）は
  候補で取り込まれ凍結されていないので、**教員が凍結するまで学習者にはカードが出ない**（`available:false` → 画面はボタンを出さない）。
- API（`routes/method_cards_learning.py`・`LearnerDisplayRoute`・受講ゲート）:
  `GET /api/learning/courses/{cid}/method-cards/{card_key}`（`document_id` + `step` はコースのソースの中だけ・不可視と不在は同じ 404）/
  `POST …/method-cards/{card_key}/unclear` / `POST /api/learning/method-cards/unclear/{trace_id}/withdraw`。
- 兄弟・親・子・前提・仕える攻略の型も、凍結版を持つものだけを並べる。`entry_id`・候補の印・未確認の読み取りは返さない。

### 23.2 「まだ分からない」と集約（MC-O2 = k-匿名で見せる）

- 痕跡 kind `card_unclear`（payload = カードのキー・版・段。自由記述なし）。`core/trace_registry.py` に宣言
  （問いの軌跡 × / 教員向け = 専用の k-匿名集約のみ / わたしの地図 × / わたしの記録 ○）。同じカード・同じ版に有効な痕跡があれば増やさない。
  教員ロールが押しても痕跡にしない。取り消しは `dismissed` への遷移。
- 集約 `GET /api/admin/method-cards/unclear-insights`（カード × 版・`core/privacy.py` の k とレンジ）。制度指標カタログ
  `method-card-unclear` に登録し、定義を学習者向けマニュアルにも載せた。
- G層 `method_card.unclear_pending`（recommended・道案内のみ・件数なし）: 集約に出たカードのうち、その版以降に凍結が無いもの。
- カードの下の出口は 3 つを同じ重さで並べる（先に知っておくこと / この論文での例 / このカードについて尋ねる）。

### 23.3 前提・降下路・対話

- 関係の語彙に `requires`（有向・migration 109 でシード）。カードに出すのは確定済みの 1 段だけ。
- 降下路の出典リビールの項目に `method_card`（参照 `{card_key, level, name, mark, document_id, step_ref}`）。確定 → 語 → 族 の順で、
  凍結版のあるカードに解決できたときだけ付ける。番地のキー名は `step_ref`（`step` だと表示投影で値が内部 ID として置き換わる）。
- SA層に kind `method_card`（`screen_context.selection.method_card_key`）。学習側は凍結版だけ、グラフレビュー側は下書きも読む。
  casual と elicit の往復では出さない。

### 23.4 設計から変えた点

- §11 の引数 `step_id` は、実装済みの教員 API に合わせて `step`。
- `get_frozen_entry_for_learner` に足したキーは `card` ではなく `method_card`。
- 前提の先が凍結版を持たない概念のとき、学習者には名前も出さない（KR2）。
- 既存の DB では、同梱の取り込みが既存行を上書きしないため、後から足した本文の欄（攻略の型のライブラリの `concession` / `serves`）が
  入らない。本文に欄が無い同梱由来のカードに限り、読み時に同梱 JSON から補う（`core/method_cards/bundled_defaults.py`・IK-1307）。

### 23.5 確かめていないこと

- 凍結版のカードを持つ実データでの学習者の通し（実データを変えないため、凍結版ありの描画は応答を差し替えて確かめた）。
- 人の専門家はカードを見ていない。document 直付けの discuss（コースなし）ではカードを開けない（API がコース配下だけ）。

## 24. 下絵を絵の部品ライブラリに登録し、直しが届くようにする（2026-12-05・migration なし）

### 24.1 きっかけ

依頼者:「カードの絵として使用したパーツをライブラリに登録し、改善しているか」。調べると、同梱のカード 105 枚のうち 76 枚の絵は
カード専用の下絵（30 型）で、絵の部品ライブラリ（目録・部品の一覧）に載っていなかった。契約の正本は見本フォルダ
（`sketch_contract.json`。§24 で backend へ移して消した）にあり、サーバのイメージには入らない。型名だけが `schema.SKETCH_TYPES` に
写してあり、欄と選択肢の検査は同梱を組み立てるスクリプトだけが行っていた。さらに、同梱の取り込みは既存の行を上書きしないので、
下絵を直しても既存の DB のカードには届かない。

### 24.2 不変条項（SK1〜SK7）

- **SK1 契約の正本は 1 つ**: `backend/core/method_cards/sketch_contract.json`（型ごとの 名前・描かれるもの・いつ使うか・欄・選択肢）。
  見本フォルダの写しは置かない。`schema.SKETCH_TYPES` はここから導く。描画（`method-card-sketch.js` の型の一覧）との一致はテストで固定。
- **SK2 下絵は図解の絵の型にしない**: 下絵は小さな固定の枠・「欄 + 選択肢」の仕様で、図解の絵（`plate_type` + `spec`・部品キー・札・舞台）とは
  仕様の形が違う。`PLATE_TYPES` に足すと図解の生成の語彙と構成の検査に入ってしまう。目録では独立のまとまり `sketches` として並べる。
- **SK3 目録は導出**: `core/method_cards/sketch_catalog.py::build_sketch_catalog()` が契約・見本（`sketch_samples.json`）・同梱のカードから
  導き、`visual_explainer.catalog.build_catalog()` の `sketches` に合流する。手書きの二重管理をしない。どのカードが使っているかは名前の列挙
  （数を出さない）。使われていない型はそのことを事実として示す。
- **SK4 仕様は保存の前に契約で検査する**: `schema.Sketch` が、型に無い欄・選択肢の語彙外の値を落とす（同梱の組み立てと、教員の編集・AI の原案の
  保存が同じ検査を通る）。読み時には検査しない（既存の行を読めなくしない）。配列の欄の個数（`slot_counts`）と整数の欄の範囲
  （`slot_ranges`）も契約に書き、同じ検査で見る。
- **SK5 呼び出し口は 1 つ**: 描くのは `window.MCSketch.render(container, {type, labels, options}, {color, tex})`。目録が `renderer` で示す。
  `PaperPlates` に別名の口を足さない。
- **SK6 直しが届く**: 同梱由来・候補のまま・人が本文を編集していない・凍結版の無いカードは、読み時に同梱 JSON の絵（`sketch` / `picture`）を使う
  （DB には書かない。`bundled_defaults` の 1 箇所）。人が編集したか凍結したカードは本文が勝つ。
- **SK7 型の一覧・日本語名・見本を別の場所に書き写さない**（JS は目録の値を描く）。

### 24.3 設計時の検査（pre-mortem）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 契約が見本フォルダとサーバの 2 か所になる | `duplicate-canonical-sources` | 正本を backend に移し、見本フォルダの写しを消す。型名は契約から導出（SK1） |
| 欄・選択肢の検査が組み立てスクリプトにだけある | `rule-enforced-per-surface` | 検査を `schema.Sketch` の 1 箇所に置き、スクリプトはそれを呼ぶ（SK4） |
| 同梱を直しても既存の DB に届かない | `contract-changed-one-side` / `stale-derivative-served` | 読み時の補いを絵にも広げる（SK6）。人の編集を上書きしないことをテストで固定 |
| 目録に載せたが一覧に出ない・カードの描画と別の描画になる | `available-but-unwired` / `last-mile-missing` | 一覧は同じ `MCSketch.render` で描き、実機で一覧とカードを撮って確かめる |
| 検査を足して既存のカードが保存できなくなる | `contract-changed-one-side` | 同梱の全カードと開発用 DB の全カードが検査を通ることを確かめてから入れる |

当たらない族: 再実行と削除（行を書かない）・確定の担当（確定の経路を変えない）・順序と予算（LLM も外部 API も呼ばない）。

### 24.4 改善の周回

1. 全 30 型の見本（選択肢の全部の値）と、同梱のカードの下絵を実物で撮る。
2. 学生役・教員役に画像だけを見せ、何を描いた絵かを言わせる。審判が、契約の「描かれるもの」とカードの要点が伝わったかを判定する。
3. 描画・契約・カードの欄を直し、撮り直して見比べる。絵の無いカードと使われていない型は、固有の要点を描けるときだけ結ぶ（§17 のまま）。
4. 実機の確認は、応答を差し替えない状態（開発スタックの実際の URL・実際の `apiFetch`）で 1 回行う。

実装記録と周回の結果は §24.5 以降に足す。

### 24.5 実装記録（2026-12-05）

- **契約の正本**: `backend/core/method_cards/sketch_contract.json`（30 型。型ごとに `label` / `use_when` / `draws` / `options` / `option_note` /
  `slots`、欄の種類 `slot_kinds`（`list` / `integer`。書かれない欄は文字）・配列の要素の語 `slot_values`・配列の個数 `slot_counts`・
  整数の範囲 `slot_ranges`）。選択肢の値の並びは先頭が既定。見本フォルダの `sketch_contract.json` は削除した（SK1）。
- **読み口と検査**: `backend/core/method_cards/sketch_contract.py`（`load_contract` / `contract_types` / `sketch_type_names` /
  `sketch_problems`。下絵の文字の欄の字数の上限もここが正本）。`schema.SKETCH_TYPES` は `sketch_type_names()` から導く。
  `schema.Sketch` の `model_validator` が `sketch_problems` を呼び、型に無い欄・欄の種類の違い・選択肢の語彙外の値・配列の個数の範囲外・
  整数の範囲外を `ValueError` で拒む。同梱の組み立て（`backend/scripts/build_method_card_seed.py`）も同じ検査を通る（SK4）。
- **見本と目録**: 見本の正本 `backend/core/method_cards/sketch_samples.json`（30 型・選択肢の値ごとの見本 `variants`）。目録は
  `backend/core/method_cards/sketch_catalog.py::build_sketch_catalog()` が契約・見本・同梱のカードから導く（どのカードが使っているかは名前の列挙）。
  `core/visual_explainer/catalog.py::build_catalog()` の応答に `sketches` を足し、`groups` に `sketch`（「手法の下絵」）を足した。目録の版文字列
  （`catalog_version`）に契約の材料を含めた（SK2・SK3）。
- **読み時の補い（SK6）**: `bundled_defaults.pictures_follow_bundle(entry)` が真の行 — 同梱由来（`candidate_key` が `mc|…` で同梱にある）・
  `review_status = candidate`・凍結版なし（`latest_version_no = 0`）・`created_by = bundled_import`・`revision = 1`・`updated_by` が空か
  `bundled_import` — に限り、本文の `card.sketch` / `card.picture` を同梱 JSON のものに置き換えた写しを返す（DB には書かない）。列が欠ける行は
  補わない。凍結版の読み口は補わない。`store.py` のカードの SQL が判定に要る列（`revision` / `created_by` / `updated_by`）を読む。
- **部品の一覧**（`frontend/public/js/admin-plates-gallery.js`）: グループの切替に「手法の下絵」を足し、型ごとに見本の下絵（`MCSketch.render`）・
  名前・描かれるもの・いつ使うか・欄（種類つき）・選択肢・使っているカードの名前を目録の値のまま並べる。選択肢の値を押すと、選んでいる値の
  組み合わせで描き直す（各値の見本 `variants` の欄を重ねる）。「仕様をコピー」はいま表示している下絵の仕様をカードに保存する形で写す。
  使われていない型には事実文 1 行。描けない型は枠に事実文を出して他を描く。アンカー `visual-explainer.parts-gallery-sketch-option`
  （マニュアル `docs/manual/teacher/28-admin-visual-explainer.md#visual-explainer-parts-gallery-sketch-option`）。
- **描画**（`frontend/public/js/method-card-sketch.js`）: 寸法を測る処理（数式を枠に収める・同じ役の文字を揃える）を、要素が DOM に付いて
  寸法が出たときに行い（`ResizeObserver`、無い環境は数フレームの再試行）、付いた後に呼べる口 `MCSketch.refit(container)` を足した。
  `method-card.js` はカードを付けた後に `refit` を呼ぶ。
- **ガードレール**: `test_method_card_sketch_contract.py` / `test_method_card_sketch_catalog.py` / `test_method_card_sketch_defaults.py`、
  既存の `test_method_cards_vocab.py` / `test_method_cards_ui_static.py` / `test_plates_gallery_ui_static.py` /
  `test_admin_api_fetch_path_guardrails.py` / `test_admin_help_ui_anchors.py` の追随。

### 24.6 周回の結果（2026-12-05・6 周）

周ごとに、どのカードの絵かを伏せた画像だけを別の評価役（学生役・教員役）に見せた。記録は `uxsim/runs/sketch_loop/`（git 管理外。
`round{1..6}/`（`teacher.json` / `student.json` / `joined.json`。突き合わせは `tools/round.py join N`）・第 1 周の直しの一覧 = `round1/` の FIX_LIST・撮影の道具 `tools/`）。

| 周 | 評価した下絵 | 教員役（このまま使える / 直せば使える / 外したほうがよい） | 事実の誤りの指摘 | 学生役（言える / だいたい言える / 言えない） |
|---|---|---|---|---|
| 1 | 76 | 41 / 31 / 4 | なし | 48 / 23 / 5 |
| 2 | 80 | 68 / 12 / 0 | 3 枚 | 50 / 30 / 0 |
| 3 | 80 | 71 / 9 / 0 | なし | 54 / 26 / 0 |
| 4 | 80 | 77 / 3 / 0 | なし | 55 / 25 / 0 |
| 5 | 80 | 77 / 3 / 0 | なし | 55 / 25 / 0 |
| 6 | 80 | 79 / 1 / 0 | なし | 56 / 24 / 0 |

6 周目の所見を直した後（3 件・下の「4〜6 周目の直し」）は、評価役による読み直しをしていない。撮り直しの前後の画素の差分で変わった絵と
新しい見本を目で確かめただけ。学生役の「だいたい言える」の多くは、絵の中で説明しない専門の記号と語を理由にしている（本文と用語の欄で
説明する方針で、絵には足していない）。

同梱 105 枚の絵の手段（HEAD → 周回の後）: 下絵 76 → 80・絵の部品 7 → 6・絵なし 22 → 19。下絵を外したのは族「構成」「導出」の 2 枚
（教員役が「外したほうがよい」とした絵）。下絵を新しく付けたのは 6 枚（`kind:substitutes.change_variables` / `kind:eliminates.combine_to_cancel`
（絵の部品から替えた）/ `named:alcock-paczynski` / `named:cholesky-factorization` / `named:canonical-normalization` /
`named:laplace-approximation`）。30 型のうち同梱のカードで使われていない型は `sum_two_curves` だけ。

2 周目の事実の誤り 3 枚は、どれも 1 周目の直しで絵を新しく当てたか選択肢を新しく使ったカード（`named:laplace-approximation` = 新しく付けた
`approx_window` の帯と接点が山の頂点に無い / `kind:derives.by_estimate` = `compare_bars` の桁の目盛りでずれが 1 桁を超えて見える /
`named:laplace-transform` = `area_integral` の塗りが 0 から始まらない）。3 周目で 3 枚とも直り、教員役の判定は 2 枚が「このまま使える」、
`named:laplace-approximation` が「直せば使える」（帯の中でも左側で 2 本が離れて見える。4 周目は「このまま使える」）。

事実の誤りの指摘が出たのは 2 周目だけ（直しが新しい誤りを入れた実例はこの周だけ）。3〜5 周目に教員役が「直せば使える」とした下絵は、
直した次の周では 1 枚を除いて「このまま使える」になった。除いた 1 枚は `named:yamamoto-estimator` で、3 周目（何と視線の角度か）と
4 周目（注記の「視／線」の折れ）に別の指摘を受けた。また `kind:defines.assume_form` は 3 周目と 5 周目に同じ「札の位置」を指摘された
（4 周目は「このまま使える」）。

主な直し:

- 絵として誤っていたもの: `approx_window` の `line` が割線になっていた → 帯の中の 1 点で接する線にし、2 点で交わる線は `chord` に分けた。
  `curve_root` の条件の線が常に正の高さ → `level: zero`。`ruler_rescale` の基準の印と括弧の食い違い、`sieve_conditions` の点の対応、
  `ladder_orders` の線のずれ。
- 別の意味に読めたもの: `split_parts` の枝分かれが「どれか 1 つを選ぶ」に見えた → 部品の間に結び方の記号（`join`）。`two_forms` の記号が
  定義にも等式にも ≡ だった → `relation`（define = ≡ / equal = = / equivalent = ⇔）。`steps_chain` のくり返す手続に戻りの矢印が無かった →
  `loop` と欄 `loop_label`。`principle_branch` の印が鏡映だけ → `mark`（none / mirror / turn）。
- カードの欄: 式の誤り・欠け（Mellin–Barnes 表示・準静的近似ほか）を直し、各カードに上の選択肢を当てた。同じ型・同じ欄で区別がつかない組は
  固有の語・選択肢で描き分けるか、下絵を外した（§17 のまま）。

4〜6 周目の直し（各周の所見から）:

- 4 周目: 接線を「変化率」と呼んでいた凡例（`kind:defines.by_derivative`）/ 保存則の手続の段の抜け（`kind:derives.from_principle`）/
  注記の「視／線」の折れ（`named:yamamoto-estimator`。数式を含む塊の地の文が文字の欄の折り返しの規則を通らず、ブラウザの折り返しに任されて
  いた → 規則上よい切れ目でだけ折れるようにした）/ 箱の中の数式と文字の見た目の大きさの不ぞろい（`named:hartlap-correction`）/
  `relabel_axes` の点線と目盛りのずれ / `approx_window` の凡例の「開いていく線」の記号。
- 5 周目: `named:alcock-paczynski` の伸縮比の付け方（全長でなく元の円との対比に）/ `named:scoccimarro-estimator` の出力の呼び名
  （「3 点相関」→ バイスペクトル）/ `kind:defines.assume_form` の札の位置 / `named:quasi-static-approximation` に源の項が描かれていない →
  `terms_drop` に欄 `rhs`（右辺）と、項の個数の上限を `5-rhs`（右辺があれば 1 つ減る）にする規則を足した。
- 6 周目（直した後の読み直しなし）: `named:lagrangian-perturbation-theory` で上の次数の源が 1 つ下の次数だけに読める → `ladder_orders.feed`
  （previous / all_lower）/ `named:mellin-barnes-representation` の Γ がかぎ括弧に見える → Γ を数式で書いた / `named:alcock-paczynski` の
  横の伸縮が見えない → `stretch_circle.stretch` に `both_along`（縦を大きく伸ばす）。

足した選択肢と欄（HEAD の見本フォルダの契約との差。現物の `sketch_contract.json` で確かめた）:

| 型 | 足したもの |
|---|---|
| `approx_window` | `shape` に `periodic`、`anchor`（inside / peak / origin） |
| `tangent_slope` | `anchor`（inside / origin） |
| `points_mean` | `weights`（equal / varied）・`samples`（points / curve）・欄 `unweighted` |
| `points_fit` | `residuals`（none / vertical）・欄 `residual` |
| `area_integral` | `range`（finite / to_infinity / tail / whole） |
| `relabel_axes` | 欄 `y` |
| `two_forms` | `relation`（define / equal / equivalent） |
| `split_parts` | `join`（list / sum / product）・`rest`（closed / open）・`slot_counts`（parts） |
| `transform_pair` | `spectrum`（bars / curve）・`direction`（both / forward） |
| `steps_chain` | `loop`（none / back）・欄 `loop_label`・`slot_counts`（boxes / moves） |
| `principle_branch` | `mark`（mirror / none / turn）・`slot_counts`（results） |
| `replace_shape` | `family`（fixed / adjustable）・欄 `params` |
| `compare_bars` | `scale`（linear / orders）・`errors`（none / bars）・欄 `error` |
| `stretch_circle` | `eye`（none / along）・`stretch`（both / both_along / along / across） |
| `curve_root` | `level`（value / zero） |
| `terms_drop` | 欄 `rhs`・`slot_counts`（terms: 2〜`5-rhs`）・`slot_ranges`（drop_from） |
| `ladder_orders` | `feed`（previous / all_lower）・`slot_counts`（steps） |
| `cancel_pair` / `combine_blocks` | `slot_counts`（と `cancel_pair` は `slot_ranges`） |

### 24.7 実機の確認と見つかった欠陥（2026-12-05）

開発スタックの管理画面を描画用コンテナのブラウザで歩いた（記録は `uxsim/runs/sketch_loop/live_check/`）。最初の歩き（`walk_log.json`）は
目録の取得先を書き換えて行った。そのあと応答を差し替えずに歩き直し（`live2_log.json`）、目録の要求が
`/api/admin/visual-plates/catalog` に 200・`application/json` で届き、30 型の下絵がすべて描かれ、コンソールのエラーが無いことを見た。

見つかった欠陥と是正:

1. **「部品の一覧」が実機で空白だった**（2026-11-20 の実装から）。`admin-plates-gallery.js` の `CATALOG_PATH` が `/api/admin/...` で、
   `admin.js` の `apiFetch` が `/api` を前に付けるため `/api/api/...` を要求していた。返ってくる SPA の HTML を JSON として読めないと
   空の目録 `{}` として飲み込み、失敗の表示も出なかった。静的テストはこの誤った文字列を固定しており、偽の応答を返すハーネスでの確認では
   見えなかった。是正: パスを `/admin/visual-plates/catalog` にし、応答が JSON でない・目録の形でないときは事実文を出す。
   `test_admin_api_fetch_path_guardrails.py` に、定数に `/api/…` を置いて `apiFetch` に渡す形の検査と、全 JS で `/api` 付きの文字列を
   直接渡さない検査を足した（IK-1270 と同じ二重の接頭辞）。
2. **選択肢のボタンの強調が別の行に掛かった**（最初の歩きで `approx_window` の `shape=periodic`・`split_parts` の `join=product` を押すと
   その行のボタンが強調されなかった）。ES5 のループ変数をクロージャが共有していた。是正: 選択肢 1 つの行を関数（`optionRow`）に切り出し、
   強調の切り替えをその行の中に閉じた。歩き直しで、押した値だけがその行で強調されることを見た。
3. **カードの下絵で式が枠から切れた**。カードは DOM に付く前の要素に下絵を描くので、寸法を測る処理が空振りしていた。是正: §24.5 の
   描画の項。歩き直しで、`named:hartlap-correction` の数式が幅 1440 と 760 の両方で枠に収まったこと（`fitted`）を見た。

6 周目の直しの後、開発スタックを作り直して応答を差し替えずに歩き直した（`live3_log.json`・`compare_result.json`）: 目録の下絵 30 型、
同梱 105 枚と API の応答の絵の一致（食い違い 0）、「部品の一覧」の手法の下絵 30 型がすべて描かれること、`ladder_orders.feed` と
`stretch_circle` の選択肢の組み合わせで絵が描き替わり強調がその行に掛かること、絵のあるカード 86 枚を幅 1440 と 760 で開いて
描けない 0・数式のはみ出し 0・コンソールのエラー 0。学習画面と管理画面が同じ版の `method-card-sketch.js` を読み、`all_lower` と
`both_along` を含むことも見た。

### 24.8 確かめていないこと・残った限界

- 6 周目の直し 3 件（`ladder_orders.feed` / Mellin–Barnes の Γ / `stretch_circle` の `both_along`）の後の、評価役による読み直し。
- 学習者のアカウントでカードを開く確認（同梱のカードは凍結されていないので学習者には出ない。学習画面が同じ版の描画を読むことだけを見た）。
- グラフレビュー・知識の空間からカードへ辿る経路での下絵の表示。
- ダーク表示と「仕様をコピー」の実機での動作。
- `ResizeObserver` の無い環境での測り直し。
- 人の専門家による確認（式と物理の説明は一般的な理解で書いた）。
- 描画の限界:
  - `sum_two_curves` は和の形が U 字に固定で、同梱のカードで使われていない。
  - `ladder_orders` の `all_lower` は 4 段にすると弧が交差して混む（同梱で使うのは 3 段だけ）。
  - `named:alcock-paczynski` の絵は視線方向を大きく伸ばす例で、2 つの比のどちらが大きいかは手法として決まっていない。
  - 打ち消しの斜線（`cancel_pair` ほか）が取り消しと読めるかは、評価役に問うていない。
- 学生役の「だいたい言える」の理由の多くは絵の中で説明しない専門の記号と語で、絵の側では扱っていない（本文と用語の欄で説明する方針）。
