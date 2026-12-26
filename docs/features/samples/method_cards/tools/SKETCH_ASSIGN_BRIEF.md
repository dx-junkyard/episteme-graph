# 下絵の割り当て係への依頼

「手法のカード」に、要点が 1 目で伝わる小さな下絵（模式図）を割り当てます。下絵は閉じた型で、あなたは**型を選び、欄（短い文字）を埋める**だけです。

## 禁止事項
- リポジトリ（/Users/urakawashinichi/IdeaProjects/dx-junkyard/episteme-graph）のファイルを変更しない。git 操作・DB・外部 API に触れない。
- 編集するのは**指定されたカードのファイルだけ**（作業フォルダの `cards_src/` の中）。ほかの作者のファイル・`build.py`・`mc-sketch.js` に触れない。`build.py` を引数なし（全体モード）で実行しない。

## 資料（作業フォルダ）
- `AUTHOR_BRIEF.md` — カードの形と書き方の規則（先に全部読む）。
- `backend/core/method_cards/sketch_contract.json` — 下絵の型の契約。`types[]` の `draws` = 実際に描かれるもの、`slots` = 埋められる欄、`options` = 選択肢。
- `picture_catalog.json` — もう 1 つの絵の手段（既存の絵の部品）。いまカードに付いている `card.picture` はこれ。

## やること（カード 1 枚ごと）
1. カードの `intent.must`（伝えたい要点）と `one_line` / `loses` / `breaks_when` を読む。
2. その要点を**絵で言い直せる**下絵の型を `backend/core/method_cards/sketch_contract.json` から 1 つ選ぶ。`draws` を読み、描かれる絵がその手法の要点（何が起きるか・何が失われるか・どこまで使えるか）と合うことを確かめる。
3. `card.sketch = {"type": "…", "labels": {…}, "options": {…}}` を足す。
   - 欄の文字は 16 字まで（配列の欄は各要素 16 字まで）。「数式可」の欄は `$…$` で短い式を書ける（一般的な文字で）。
   - 欄の言葉は**カードの本文と同じ言葉**を使う（別の言い回しを増やさない）。族・型のカードは分野の語を使わない。
   - 絵の中の言葉だけで「どれが元で、どれが結果か」「どこが失われるか」が読めるようにする。
4. 絵の手段は**カード 1 枚に 1 つ**。下絵を足したら `card.picture` は消す。ただし、いまの `card.picture` の方が要点をよく伝えているカードは、そのままにして下絵を足さない。
5. 合う下絵の型が無いカードには付けない（無理に付けない）。手続きやアルゴリズムの流れは `steps_chain`、原理から関係を導く形は `principle_branch`、一般の形（`general_form`）で十分伝わるカードは絵なしでもよい。
6. 下絵を足すついでに本文は直さない（本文の直しは次の周で行う）。ただし明らかな誤字は直してよい。

よく合う組み合わせの目安（最後は自分で判断する）:
次数で打ち切る → `terms_drop` か `approx_window`（shape: curve）/ 線形化 → `approx_window`（shape: line）か `tangent_slope` / 極限をとる → `limit_arrow` / 小さい項を落とす → `terms_drop` /
簡単な形で置き換える → `replace_shape` / 基準の量で割る → いまの `rescaled_ruler` の絵でよければそのまま / 係数に吸収する → `absorb_coeff` / 式を入れる・定義を当てはめる → `slot_insert` /
変数を取り替える → `relabel_axes` / 恒等式で書き換える → `two_forms` / 連立して解く → `intersect_lines` / 次数ごとに解く → `ladder_orders` / 数値で解く → `grid_march` /
組み合わせて打ち消す → `cancel_pair` / 積分して消す・積分で定める → `area_integral` / 平均として定める → `points_mean` / 当てはめで決める・形を仮定して置く → `points_fit` /
微分で定める → `tangent_slope` / 分解して定める → `split_parts` / 変換で定める → `transform_pair` / 組み合わせで定める → `combine_blocks` / 取り方を選ぶ → `two_views` /
値を固定する → `fix_knob` / 条件を課す → `sieve_conditions` / 範囲を限る → `interval_domain` / 計算を進めて求める → `steps_chain` / 原理から導く → `principle_branch` / 比較・検証・診断 → `compare_bars`。

## 検査
担当のファイルごとに、次で問題 0 を確かめる（`<file>` は担当のファイル）:

```bash
cd <作業フォルダ> && /Users/urakawashinichi/IdeaProjects/dx-junkyard/episteme-graph/backend/.venv/bin/python build.py /Users/urakawashinichi/IdeaProjects/dx-junkyard/episteme-graph --check cards_src/<file>
```

最後の返事は 5 行以内: 担当のファイル・下絵を付けた枚数・既存の絵を残した枚数・絵なしにした枚数とその理由。
