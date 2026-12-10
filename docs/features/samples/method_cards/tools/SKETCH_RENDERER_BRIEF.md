# 下絵の描画係への依頼

「手法のカード」に載せる小さな下絵（模式図）を描く JavaScript を 1 ファイル書きます。**型は閉じた語彙**で、カードは型と短い文字（欄）を選ぶだけです。描くのはあなたの書く決まった部品です。

## 禁止事項
- リポジトリ（/Users/urakawashinichi/IdeaProjects/dx-junkyard/episteme-graph）のファイルを変更しない。git 操作・DB・外部 API に触れない。
- 書くのは作業フォルダの `mc-sketch.js` と確認用の `sketch_sheet.html`・`sketch_shoot.py`・`sketch_shots/` だけ。`cards_src/`・`build.py`・`gallery_template.html` に触れない。

## 契約
`backend/core/method_cards/sketch_contract.json`（リポジトリ）が正本。`types[]` の各型について、`draws`（描くもの）・`slots`（欄）・`options` を満たす絵を描く。

```js
window.MCSketch = {
  types: function () { return [...型の名前の配列...]; },
  // container に下絵 1 枚を描いて、描いた要素（svg を含む div）を返す。型が無い・例外なら null（何も残さない）。
  render: function (container, sketch, options) { ... }   // sketch = {type, labels: {...}, options: {...}} / options = {color: "#d97706", tex: function (node, src, display) {...}}
};
```

## 仕様
- ES5（`var`・`function`。アロー関数・`let`/`const`・テンプレート文字列を使わない）。IIFE で包む。外部ライブラリなし。
- 1 枚 = `<svg viewBox="0 0 520 190">` を 1 つ。幅は親に合わせる（`width="100%"`）。背景は透明。
- 色: 墨 `#1f2933`、補助の灰 `#9aa5b1`、薄い灰 `#e4e9f0`、**強調色は `options.color`**（無ければ `#d97706`）。強調色の淡い塗りは `fill-opacity="0.14"`。色に頼りきらない（実線 / 破線・太さ・取り消し線でも区別する）。
- 文字は SVG の `<text>`（12.5px・ゴシック体は `font-family="Hiragino Sans, Noto Sans JP, Noto Sans CJK JP, sans-serif"`）。**文字列は必ず `textContent` で入れる**（innerHTML に欄の文字を連結しない）。
- **数式の入る欄**（契約で「数式可」とある欄。`$…$` を含む文字列）は、`<foreignObject>` の中の `<div>` に `options.tex(node, 式の中身, false)` で描く。`options.tex` が無いときは `$` を外した素の文字を出す。`$…$` と地の文が混ざる文字列は、分けて順に並べる。
- **欄はどれも任意**。無い欄の文字は描かない（既定の文言を作らない）。配列の欄は契約の個数の範囲で受け、超えた分は切る。
- 文字が重ならない・枠からはみ出さないこと。長い文字（16 字）でも収まるよう、文字の位置と `text-anchor` を決める。箱の中の文字は箱の幅に応じて 2 行に折るか、字を 11px まで縮める。
- 曲線・点の位置は固定の座標で決め打ちにする（乱数を使わない。毎回同じ絵になる）。
- 絵は「何が起きたか」が文字なしでも半分は伝わる形にする（矢印の向き・取り消し線・塗り・太枠）。飾りを足さない。軸に数値の目盛りを置かない。
- `render` は例外を外に出さない（try / catch で null）。

## 確かめ方（必ず行う）
1. `sketch_sheet.html` を作る: 全型を、欄をすべて埋めた見本（日本語の 10〜16 字の文字と、数式可の欄には `$f(\epsilon)$` のような式）で 2 列に並べて描くページ。型の名前を各下絵の上に出す。
   数式の描画には、コンテナの中の KaTeX を使う: `file:///app/stage/katex/katex.min.css` と `file:///app/stage/katex/katex.min.js`、`file:///fe/js/math-macros.js`（`window.EGMath.renderToString(src, {displayMode})` が HTML 文字列を返す）。`options.tex` は `function (node, src, display) { node.innerHTML = window.EGMath.renderToString(String(src), {displayMode: !!display}); }` を渡す。
2. 撮影（Playwright・python）:
   ```bash
   cd <作業フォルダ> && docker run --rm -v "$PWD":/work -v /Users/urakawashinichi/IdeaProjects/dx-junkyard/episteme-graph/frontend/public:/fe:ro --entrypoint python episteme-graph-video-renderer:dev /work/sketch_shoot.py
   ```
   `sketch_shoot.py` は `file:///work/sketch_sheet.html` を開き（`chromium.launch(args=["--allow-file-access-from-files"])`・`async_playwright`）、下絵 1 枚ずつを `sketch_shots/<型>.png` に撮る（`device_scale_factor=1.5`）。`shoot.py` が書き方の見本。
3. 撮った PNG を Read ツールで**全部**見て、文字の重なり・はみ出し・意味の取りにくさを直す。直したら撮り直して見る。全型が読めるまで繰り返す。
4. 欄を全部空にした場合（`labels: {}`）でも例外が出ず、絵だけが描けることを確かめる。

最後の返事は 6 行以内: 書いたファイル・型の数・見て直した点・残った気がかり。
