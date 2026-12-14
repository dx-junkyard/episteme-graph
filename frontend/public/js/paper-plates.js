/*
 * 論文の図解（Paper Visual Explainer, PV層）の共有レンダラとスライド再生。
 * 設計: docs/features/paper_visual_explainer_design.md（§4 図の型・§9.4 再生の振る舞い・§10.3 共有部品）。
 *
 * 学習画面（discuss の開幕）と管理画面（教員の確認画面）の両方が読む。書き方は element-card.js と
 * 同じ ES5 の IIFE で、**取得はしない**（DTO を受け取って描くだけ。音声の取得も呼び出し側が渡す
 * options.fetchAudio に任せる）。
 *
 *   window.PaperPlates.render(container, plates, options) -> [各図の要素]
 *   window.PaperPlates.openPlayer(plates, options)        -> { close, goTo, isOpen }
 *   window.PaperPlates.applyBeat(rootEl, beats, index)     … 文ごとの強調（動画の演出・§17.2）
 *   window.PaperPlates.beatDurations(beats, totalMs)       -> 各文の長さ ms の配列
 *
 * 図の部品には data-pp-key（§17.3 の表のキー）を付ける。キーは
 * backend/core/visual_explainer/targets.py::enumerate_targets と同じ文字列。
 *
 * 守ること:
 *   PV3 文字は必ず textContent。仕様の文字列を innerHTML に入れない。innerHTML に入れてよいのは
 *       KaTeX が返した文字列だけ（mathNode の 1 箇所）。描けなければ素の文字に落とす。
 *   PV5 出所（節の見出し・式の印字番号・逐語引用）を図ごとに出す。内部 ID は描かない。
 *       復元由来の式に拠る図の印は DTO の事実文をそのまま使う（JS に事実文を持たない）。
 *   PV7 内部の数値を見せない（図に載る数値は仕様に書かれた論文の数値だけ）。
 *   PV9 自動で鳴らさない（openPlayer は開くだけ。音声は再生ボタンの操作で始まる）。
 *       残り時間・割合・視聴済みの印を出さない。視聴を記録しない。
 *
 * 役割の日本語ラベルは core/label_vocab.py::PLATE_ROLE_LABELS の逐語ミラー
 * （backend/tests/test_paper_plates_ui_static.py が一致を固定する）。
 * 音声なしのタイマーの時間換算は app.js の simulatePlayback と同じ値（同テストが固定する）。
 */
(function (root) {
  "use strict";

  // 役割の日本語ラベル（正本 core/label_vocab.py::PLATE_ROLE_LABELS の逐語ミラー）。
  var ROLE_LABELS = {
    "target": "知りたいもの",
    "nuisance": "決めにくいもの",
    "observable": "測れるもの",
    "neutral": ""
  };
  var ROLES = ["target", "nuisance", "observable", "neutral"];

  // 音声なしのタイマー（app.js の simulatePlayback と同じ値）。
  // 日本語: 1 字 200ms、英語: 1 語 400ms、最短 3 秒。
  var TIMER_MIN_MS = 3000;
  var TIMER_MS_PER_CHAR = 200;
  var TIMER_MS_PER_WORD = 400;
  // 1 枚の音声が終わってから次へ進むまでの間。
  var ADVANCE_DELAY_MS = 700;

  var NO_AUDIO_TEXT = "音声なし（字幕で進みます）";

  // ---------------------------------------------------------------------------
  // 小道具
  // ---------------------------------------------------------------------------

  var doc = root.document || null;
  var SVG_NS = "http://www.w3.org/2000/svg";

  function isObj(v) { return !!v && typeof v === "object" && !(v instanceof Array); }
  function arr(v) { return v instanceof Array ? v : []; }
  function str(v) { return v == null ? "" : String(v); }
  function roleOf(r) { return ROLES.indexOf(r) >= 0 ? r : "neutral"; }

  function el(tag, cls, text) {
    var n = doc.createElement(tag);
    if (cls) n.className = cls;
    if (text != null && text !== "") n.textContent = String(text);
    return n;
  }

  function svgEl(tag, attrs, text) {
    var n = doc.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (var k in attrs) {
        if (Object.prototype.hasOwnProperty.call(attrs, k)) n.setAttribute(k, String(attrs[k]));
      }
    }
    if (text != null) n.textContent = String(text);
    return n;
  }

  function katexLib() {
    // 学習画面の KaTeX は defer 読み込みなので、呼び出しのたびに在るかを確かめる。
    var k = root.katex;
    return k && typeof k.renderToString === "function" ? k : null;
  }

  // 数式 1 つ。KaTeX が返した文字列だけを innerHTML に入れる（PV3 の唯一の例外）。
  function mathNode(tex, display) {
    var span = el("span", display ? "pp-math pp-math-display" : "pp-math");
    var source = str(tex);
    var k = katexLib();
    var m = root.EGMath; // 数式描画の共有の口（math-macros.js・IK-1220）
    if (k && m && source) {
      var html = "";
      try {
        html = m.renderToString(source, { throwOnError: false, trust: false, displayMode: !!display, strict: "ignore" });
      } catch (e) {
        html = "";
      }
      if (html && !m.isFailed(html)) {
        span.innerHTML = html;
        return span;
      }
    }
    span.className += " pp-math-plain";
    span.textContent = source;
    return span;
  }

  // 「文 + $…$ の数式」の欄。文は textContent、$…$ の中は KaTeX。
  function appendRich(parent, text) {
    var src = str(text);
    var re = /\$([^$]+)\$/g;
    var last = 0;
    var m;
    while ((m = re.exec(src)) !== null) {
      if (m.index > last) appendSubSup(parent, src.slice(last, m.index));
      parent.appendChild(mathNode(m[1], false));
      last = re.lastIndex;
    }
    if (last < src.length) appendSubSup(parent, src.slice(last));
    return parent;
  }
  // $…$ の外の「英字・ギリシャ文字・数字・閉じ括弧 + _ / ^ + 1〜3 字（または {…}）」を添字・上付きの要素で描く
  // （Λ_b・R_D・f_8・x^2 など）。文字は textContent で置き、HTML として解釈しない。
  var SUBSUP_RE = /([A-Za-z0-9\u0370-\u03FF\)\]])([_^])(?:\{([^{}]{1,8})\}|([A-Za-z0-9\u0370-\u03FF+*\u2032'\-]{1,3}))/g;
  function appendSubSup(parent, text) {
    var src = str(text);
    var last = 0, m;
    SUBSUP_RE.lastIndex = 0;
    while ((m = SUBSUP_RE.exec(src)) !== null) {
      var upto = m.index + m[1].length;
      if (upto > last) parent.appendChild(doc.createTextNode(src.slice(last, upto)));
      var node = doc.createElement(m[2] === "_" ? "sub" : "sup");
      node.className = "pp-subsup";
      node.textContent = m[3] != null ? m[3] : m[4];
      parent.appendChild(node);
      last = SUBSUP_RE.lastIndex;
    }
    if (last < src.length) parent.appendChild(doc.createTextNode(src.slice(last)));
    return parent;
  }

  function rich(tag, cls, text) {
    return appendRich(el(tag, cls), text);
  }

  // SVG の文字（KaTeX を使えない）用に、簡単な LaTeX を読める文字にする。
  var GREEK = {
    alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", varepsilon: "ε", zeta: "ζ", eta: "η",
    theta: "θ", iota: "ι", kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", rho: "ρ",
    sigma: "σ", tau: "τ", upsilon: "υ", phi: "φ", varphi: "φ", chi: "χ", psi: "ψ", omega: "ω",
    Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ", Pi: "Π", Sigma: "Σ", Phi: "Φ",
    Psi: "Ψ", Omega: "Ω", lesssim: "≲", gtrsim: "≳", le: "≤", ge: "≥", leq: "≤", geq: "≥",
    times: "×", cdot: "·", pm: "±", infty: "∞", approx: "≈", sim: "∼"
  };
  function texToPlain(tex) {
    return str(tex)
      .replace(/\$/g, "")
      .replace(/\\(mathrm|mathit|mathbf|text|operatorname)\s*\{([^{}]*)\}/g, "$2")
      .replace(/\\([A-Za-z]+)/g, function (_m, name) {
        return Object.prototype.hasOwnProperty.call(GREEK, name) ? GREEK[name] : name;
      })
      .replace(/\\[,;:! ]/g, " ")
      .replace(/[{}]/g, "")
      .replace(/[\^_]/g, "")
      .replace(/\s+/g, " ")
      .replace(/^\s+|\s+$/g, "");
  }

  function fmtNum(v) {
    var n = Number(v);
    if (!isFinite(n)) return "";
    var s = String(Math.round(n * 1e6) / 1e6);
    return s;
  }

  // ---------------------------------------------------------------------------
  // 型ごとの描画（不正な仕様は例外で知らせ、呼び出し側がその図だけを飛ばす）
  // ---------------------------------------------------------------------------

  function need(cond) {
    if (!cond) throw new Error("invalid plate spec");
  }

  // 部品のキー（動画の演出が「どこを見るか」を指す先）。設計 §17.3 の表どおりの文字列で、
  // backend/core/visual_explainer/targets.py::enumerate_targets が列挙するキーと一致させる。
  var KEY_ATTR = "data-pp-key";
  // 部品の代表点（SVG の座標・部品の g の座標系）。重ねる札のピンは、あればここに刺す。
  var ANCHOR_ATTR = "data-pp-anchor";
  function keyed(node, key) {
    if (node && key) node.setAttribute(KEY_ATTR, key);
    return node;
  }

  // AI が自由に描いた図（「この論文ならではの概念」の図）。SVG はサーバがサニタイザを通して保存したもの
  // （core/visual_explainer/freeform.py）。ここでも DOM に差し込まず、画像（data URI の <img>）として
  // 表示する — 画像として読まれた SVG はスクリプトを実行せず、外部の資源も読まない。
  // 部品のキーは持たない（動画の演出は「強調なし」で写す）。注記の文言はサーバの schematic_notice。
  function renderFreeform(spec, plate) {
    var svg = str(spec.svg);
    need(svg && svg.indexOf("<svg") >= 0);
    var wrap = el("div", "pp-freeform");
    var notice = plate && plate.schematic_notice ? str(plate.schematic_notice) : "";
    if (notice) {
      var top = el("div", "pp-freeform-top");
      top.appendChild(el("p", "pp-schematic", notice));
      wrap.appendChild(top);
    }
    var img = doc.createElement("img");
    img.className = "pp-freeform-img";
    img.setAttribute("alt", str(spec.alt) || texToPlain(str(plate && plate.title)));
    img.setAttribute("src", "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg));
    wrap.appendChild(img);
    return wrap;
  }

  function renderGlance(spec) {
    need(spec.question || spec.approach || spec.finding);
    // 番号つきの 3 段を矢印でつなぐ（話す順 = 並べる順: 問い → やり方 → わかったこと）。
    var box = el("div", "pp-glance");
    var parts = [["問い", spec.question, "question"], ["やり方", spec.approach, "approach"], ["わかったこと", spec.finding, "finding"]];
    for (var i = 0; i < parts.length; i++) {
      if (i > 0) {
        var arrow = el("div", "pp-glance-arrow");
        arrow.setAttribute("aria-hidden", "true");
        box.appendChild(arrow);
      }
      var cell = el("div", "pp-glance-cell pp-glance-" + parts[i][2]);
      // 文の無い欄にはキーを付けない（targets.py も列挙しない）。
      if (str(parts[i][1]).replace(/^\s+|\s+$/g, "")) keyed(cell, parts[i][2]);
      var hd = el("h4", "pp-glance-hd");
      var num = el("span", "pp-glance-num", String(i + 1));
      num.setAttribute("aria-hidden", "true");
      hd.appendChild(num);
      hd.appendChild(el("span", "", parts[i][0]));
      cell.appendChild(hd);
      cell.appendChild(rich("p", "pp-glance-text", parts[i][1]));
      box.appendChild(cell);
    }
    return box;
  }

  function renderChain(spec) {
    var nodes = arr(spec.nodes);
    need(nodes.length >= 1);
    var box = el("div", "pp-chain");
    for (var i = 0; i < nodes.length; i++) {
      var n = nodes[i];
      need(isObj(n));
      if (i > 0) {
        var a = el("div", "pp-chain-arrow");
        a.setAttribute("aria-hidden", "true");
        box.appendChild(a);
      }
      var node = keyed(el("div", "pp-node pp-role-" + roleOf(n.role)), "nodes/" + i);
      if (n.tag) node.appendChild(el("span", "pp-node-tag", n.tag));
      node.appendChild(rich("span", "pp-node-name", n.name));
      if (n.line) node.appendChild(rich("span", "pp-node-line", n.line));
      box.appendChild(node);
    }
    return box;
  }

  function renderTiles(tiles) {
    var wrap = el("div", "pp-tiles");
    tiles = arr(tiles);
    for (var i = 0; i < tiles.length; i++) {
      var t = tiles[i];
      need(isObj(t));
      wrap.appendChild(rich("span", "pp-tile pp-role-" + roleOf(t.role), t.text));
    }
    return wrap;
  }

  function renderLanes(spec) {
    var lanes = arr(spec.lanes);
    need(lanes.length >= 1);
    var box = el("div", "pp-lanes");
    var carry = arr(spec.carry_notes);
    for (var i = 0; i < lanes.length; i++) {
      var lane = lanes[i];
      need(isObj(lane));
      var cells = arr(lane.cells);
      var steps = arr(lane.steps);
      need(cells.length >= 1);
      var row = el("div", "pp-lane");
      var cols = ["fit-content(10em)"];
      var name = rich("div", "pp-lane-name", lane.name);
      if (lane.note) name.appendChild(rich("small", "pp-lane-note", lane.note));
      row.appendChild(name);
      for (var c = 0; c < cells.length; c++) {
        if (c > 0) {
          row.appendChild(el("div", "pp-lane-step", steps[c - 1] || ""));
          cols.push("auto");
        }
        var cell = keyed(el("div", "pp-lane-cell"), "lanes/" + i + "/cells/" + c);
        if (cells[c] && cells[c].label) cell.appendChild(el("span", "pp-lane-cell-label", cells[c].label));
        cell.appendChild(renderTiles(cells[c] && cells[c].tiles));
        row.appendChild(cell);
        cols.push("minmax(0, 1.2fr)");
      }
      if (isObj(lane.result) && lane.result.text) {
        var arrow = el("div", "pp-lane-yield");
        arrow.setAttribute("aria-hidden", "true");
        row.appendChild(arrow);
        cols.push("auto");
        var result = keyed(rich("div", "pp-lane-result", lane.result.text), "lanes/" + i + "/result");
        if (lane.result.note) result.appendChild(rich("small", "pp-lane-result-note", lane.result.note));
        row.appendChild(result);
        cols.push("minmax(0, 1.3fr)");
      }
      // 列の並びは CSS 変数で渡す（狭い幅では CSS が 1 列に上書きする）。
      row.style.setProperty("--pp-lane-cols", cols.join(" "));
      box.appendChild(row);
      if (carry[i]) {
        var carryRow = el("div", "pp-carry");
        carryRow.appendChild(rich("span", "pp-carry-text", carry[i]));
        box.appendChild(carryRow);
      }
    }
    var tally = spec.tally;
    if (isObj(tally) && arr(tally.terms).length) {
      var t = keyed(el("div", "pp-tally"), "tally");
      var terms = arr(tally.terms);
      var ops = arr(tally.operators);
      for (var j = 0; j < terms.length; j++) {
        if (j > 0) t.appendChild(el("span", "pp-tally-op", ops[j - 1] || ""));
        var term = el("span", "pp-tally-term");
        term.appendChild(el("b", "pp-tally-amount pp-role-" + roleOf(terms[j] && terms[j].role), terms[j] && terms[j].amount));
        if (terms[j] && terms[j].unit) term.appendChild(rich("span", "pp-tally-unit", terms[j].unit));
        t.appendChild(term);
      }
      box.appendChild(t);
    }
    var formula = spec.formula;
    if (isObj(formula) && formula.latex) {
      var f = keyed(el("div", "pp-formula"), "formula");
      if (formula.label) f.appendChild(rich("div", "pp-formula-label", formula.label));
      var eq = el("div", "pp-formula-eq");
      eq.appendChild(mathNode(formula.latex, true));
      f.appendChild(eq);
      if (formula.conditions) f.appendChild(rich("div", "pp-formula-cond", formula.conditions));
      box.appendChild(f);
    }
    return box;
  }

  function renderComparison(spec) {
    var columns = arr(spec.columns);
    var rows = arr(spec.rows);
    need(columns.length >= 1 && rows.length >= 1);
    var scroll = el("div", "pp-scroll");
    var table = el("table", "pp-compare");
    var thead = el("thead");
    var groups = arr(spec.column_groups);
    if (groups.length) {
      var gr = el("tr", "pp-compare-groups");
      gr.appendChild(el("th", "pp-compare-group"));
      for (var g = 0; g < groups.length; g++) {
        var gth = el("th", "pp-compare-group", groups[g] && groups[g].label);
        var span = parseInt(groups[g] && groups[g].span, 10);
        if (span > 1) gth.setAttribute("colspan", String(span));
        gth.setAttribute("scope", "colgroup");
        gr.appendChild(gth);
      }
      thead.appendChild(gr);
    }
    var hr = el("tr");
    hr.appendChild(el("th", "pp-compare-corner"));
    for (var c = 0; c < columns.length; c++) {
      var th = keyed(el("th", columns[c] && columns[c].key ? "pp-compare-col pp-compare-key" : "pp-compare-col"), "columns/" + c);
      th.setAttribute("scope", "col");
      th.appendChild(mathNode(columns[c] && columns[c].latex, false));
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    table.appendChild(thead);
    var tbody = el("tbody");
    for (var r = 0; r < rows.length; r++) {
      var row = rows[r];
      need(isObj(row));
      var tr = keyed(el("tr"), "rows/" + r);
      var rh = rich("th", "pp-compare-row", row.name);
      rh.setAttribute("scope", "row");
      if (row.note) rh.appendChild(rich("small", "pp-compare-row-note", row.note));
      tr.appendChild(rh);
      var cells = arr(row.cells);
      for (var k = 0; k < cells.length; k++) {
        var cell = cells[k] || {};
        var td;
        if (cell.kind === "free") {
          td = el("td", "pp-compare-free", spec.free_label);
        } else if (cell.kind === "fixed") {
          td = rich("td", "pp-compare-fixed", cell.text);
        } else {
          td = rich("td", "pp-compare-text", cell.text);
        }
        // 列の強調は同じ列のセルにも効かせる（見出しと同じキー）。
        keyed(td, "columns/" + k);
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    scroll.appendChild(table);
    var box = el("div", "pp-comparison");
    box.appendChild(scroll);
    if (spec.key_note) {
      var note = el("div", "pp-keynote");
      var mark = el("i", "pp-keynote-mark");
      mark.setAttribute("aria-hidden", "true");
      note.appendChild(mark);
      note.appendChild(rich("span", "", spec.key_note));
      box.appendChild(note);
    }
    return box;
  }

  // 範囲の図。SVG は DOM API で組む（軸・目盛り・箱・基準点・範囲の外の値）。説明の文
  // （箱・基準点・範囲の外のラベル）は数式を含みうるので、SVG の外の凡例に HTML で描く。
  function renderRangeSvg(spec) {
    var axes = arr(spec.axes);
    var two = axes.length === 2;
    var ax = axes[0];
    var ay = two ? axes[1] : null;
    need(isObj(ax) && Number(ax.high) > Number(ax.low));
    if (two) need(isObj(ay) && Number(ay.high) > Number(ay.low));
    var box = spec.box || {};
    var bx = arr(box.x);
    need(bx.length === 2);
    var X0 = 70, X1 = 400, Y0 = two ? 30 : 50, Y1 = two ? 300 : 50;
    var W = 420, H = two ? 360 : 112;
    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
    function px(v) {
      var t = (Number(v) - Number(ax.low)) / (Number(ax.high) - Number(ax.low));
      return clamp(X0 + t * (X1 - X0), X0, X1);
    }
    function py(v) {
      if (!two) return Y1;
      var t = (Number(v) - Number(ay.low)) / (Number(ay.high) - Number(ay.low));
      return clamp(Y1 - t * (Y1 - Y0), Y0, Y1);
    }
    var svg = svgEl("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "class": "pp-range-svg" });
    var aria = texToPlain(ax.symbol) + " " + fmtNum(bx[0]) + "〜" + fmtNum(bx[1]);
    var ticksX = arr(ax.ticks);
    var i;
    if (two) {
      var by = arr(box.y);
      need(by.length === 2);
      aria += "、" + texToPlain(ay.symbol) + " " + fmtNum(by[0]) + "〜" + fmtNum(by[1]);
      // 目盛りの格子
      for (i = 0; i < ticksX.length; i++) {
        svg.appendChild(svgEl("line", { "class": "pp-r-grid", x1: px(ticksX[i]), y1: Y0, x2: px(ticksX[i]), y2: Y1 }));
      }
      var ticksY = arr(ay.ticks);
      for (i = 0; i < ticksY.length; i++) {
        svg.appendChild(svgEl("line", { "class": "pp-r-grid", x1: X0, y1: py(ticksY[i]), x2: X1, y2: py(ticksY[i]) }));
      }
      var rx0 = px(bx[0]), rx1 = px(bx[1]), ry0 = py(by[1]), ry1 = py(by[0]);
      svg.appendChild(keyed(svgEl("line", { "class": "pp-r-drop", x1: rx0, y1: ry1, x2: rx0, y2: Y1 }), "box"));
      svg.appendChild(keyed(svgEl("line", { "class": "pp-r-drop", x1: rx1, y1: ry1, x2: rx1, y2: Y1 }), "box"));
      svg.appendChild(keyed(svgEl("line", { "class": "pp-r-drop", x1: X0, y1: ry0, x2: rx0, y2: ry0 }), "box"));
      svg.appendChild(keyed(svgEl("line", { "class": "pp-r-drop", x1: X0, y1: ry1, x2: rx0, y2: ry1 }), "box"));
      svg.appendChild(keyed(svgEl("rect", { "class": "pp-r-box", x: rx0, y: ry0, width: Math.max(1, rx1 - rx0), height: Math.max(1, ry1 - ry0) }), "box"));
      svg.appendChild(svgEl("line", { "class": "pp-r-axis", x1: X0, y1: Y0, x2: X0, y2: Y1 }));
      svg.appendChild(svgEl("line", { "class": "pp-r-axis", x1: X0, y1: Y1, x2: X1, y2: Y1 }));
      for (i = 0; i < ticksY.length; i++) {
        if (sameValue(ticksY[i], by[0]) || sameValue(ticksY[i], by[1])) continue;
        svg.appendChild(svgEl("text", { "class": "pp-r-tick", x: X0 - 10, y: py(ticksY[i]) + 4, "text-anchor": "end" }, fmtNum(ticksY[i])));
      }
      svg.appendChild(keyed(svgEl("text", { "class": "pp-r-edge", x: X0 - 10, y: ry0 + 4, "text-anchor": "end" }, fmtNum(by[1])), "box"));
      svg.appendChild(keyed(svgEl("text", { "class": "pp-r-edge", x: X0 - 10, y: ry1 + 4, "text-anchor": "end" }, fmtNum(by[0])), "box"));
      svg.appendChild(svgEl("text", { "class": "pp-r-axt", x: 18, y: (Y0 + Y1) / 2 + 5, "text-anchor": "middle" }, texToPlain(ay.symbol)));
    } else {
      svg.appendChild(keyed(svgEl("rect", { "class": "pp-r-box", x: px(bx[0]), y: Y1 - 12, width: Math.max(1, px(bx[1]) - px(bx[0])), height: 24 }), "box"));
      svg.appendChild(svgEl("line", { "class": "pp-r-axis", x1: X0, y1: Y1, x2: X1, y2: Y1 }));
      for (i = 0; i < ticksX.length; i++) {
        svg.appendChild(svgEl("line", { "class": "pp-r-axis", x1: px(ticksX[i]), y1: Y1 - 5, x2: px(ticksX[i]), y2: Y1 + 5 }));
      }
    }
    // 範囲の外の値（太線）
    var excluded = arr(spec.excluded);
    for (i = 0; i < excluded.length; i++) {
      var ex = excluded[i];
      if (!isObj(ex)) continue;
      if (ex.axis === "y" && two) {
        svg.appendChild(keyed(svgEl("line", { "class": "pp-r-out", x1: X0, y1: py(ex.value), x2: X1, y2: py(ex.value) }), "excluded/" + i));
      } else if (ex.axis === "x") {
        var ox = px(ex.value);
        svg.appendChild(keyed(svgEl("line", { "class": "pp-r-out", x1: ox, y1: two ? Y0 : Y1 - 18, x2: ox, y2: two ? Y1 : Y1 + 18 }), "excluded/" + i));
      }
    }
    // 基準点
    var ref = spec.reference;
    if (isObj(ref) && ref.x != null && isFinite(Number(ref.x))) {
      svg.appendChild(keyed(svgEl("circle", { "class": "pp-r-ref", cx: px(ref.x), cy: two ? py(ref.y) : Y1, r: 4.5 }), "reference"));
    }
    var tickY = Y1 + 20;
    // 目盛りの数字と箱の端の数字が同じ値なら 1 つだけ描く（「0 0」と二重に出さない）。端の数字を残す。
    for (i = 0; i < ticksX.length; i++) {
      if (sameValue(ticksX[i], bx[0]) || sameValue(ticksX[i], bx[1])) continue;
      svg.appendChild(svgEl("text", { "class": "pp-r-tick", x: px(ticksX[i]), y: tickY, "text-anchor": "middle" }, fmtNum(ticksX[i])));
    }
    svg.appendChild(keyed(svgEl("text", { "class": "pp-r-edge", x: px(bx[0]), y: tickY, "text-anchor": "middle" }, fmtNum(bx[0])), "box"));
    svg.appendChild(keyed(svgEl("text", { "class": "pp-r-edge", x: px(bx[1]), y: tickY, "text-anchor": "middle" }, fmtNum(bx[1])), "box"));
    // 軸の名前: 記号 1 つなら斜体の数式風、言葉なら本文と同じ書体（斜体の大きな日本語にしない）。
    var axName = texToPlain(ax.symbol);
    svg.appendChild(svgEl("text", { "class": axName.length > 3 ? "pp-r-axt pp-r-axt-words" : "pp-r-axt", x: (X0 + X1) / 2, y: H - 10, "text-anchor": "middle" }, axName));
    svg.setAttribute("aria-label", aria);
    return svg;
  }

  function sameValue(a, b) { return isFinite(Number(a)) && isFinite(Number(b)) && Math.abs(Number(a) - Number(b)) < 1e-9; }

  function legendItem(cls, text, key) {
    var li = keyed(el("li", "pp-r-legend-item"), key);
    var sw = el("span", "pp-r-swatch " + cls);
    sw.setAttribute("aria-hidden", "true");
    li.appendChild(sw);
    li.appendChild(rich("span", "", text));
    return li;
  }

  function renderRange(spec) {
    var conds = arr(spec.conditions);
    var box = el("div", "pp-range");
    var figure = el("div", "pp-range-figure");
    figure.appendChild(renderRangeSvg(spec));
    var legend = el("ul", "pp-r-legend");
    if (spec.box_label) legend.appendChild(legendItem("pp-r-swatch-box", spec.box_label, "box"));
    if (isObj(spec.reference) && spec.reference.label) legend.appendChild(legendItem("pp-r-swatch-ref", spec.reference.label, "reference"));
    var excluded = arr(spec.excluded);
    for (var e = 0; e < excluded.length; e++) {
      if (isObj(excluded[e]) && excluded[e].label) legend.appendChild(legendItem("pp-r-swatch-out", excluded[e].label, "excluded/" + e));
    }
    if (legend.childNodes.length) figure.appendChild(legend);
    box.appendChild(figure);
    var side = el("div", "pp-range-side");
    var readout = arr(spec.readout);
    if (readout.length) {
      // 読み取りの行は箱の範囲を数式で書いたもの（箱と同じ部品として強調する）。
      var ro = keyed(el("div", "pp-readout"), "box");
      for (var i = 0; i < readout.length; i++) ro.appendChild(rich("div", "pp-readout-line", readout[i]));
      side.appendChild(ro);
    }
    if (conds.length) {
      var dl = el("dl", "pp-cond");
      for (var j = 0; j < conds.length; j++) {
        if (!isObj(conds[j])) continue;
        dl.appendChild(keyed(rich("dt", "", conds[j].term), "conditions/" + j));
        dl.appendChild(keyed(rich("dd", "", conds[j].text), "conditions/" + j));
      }
      side.appendChild(dl);
    }
    if (spec.shape_note) side.appendChild(rich("p", "pp-shape-note", spec.shape_note));
    box.appendChild(side);
    return box;
  }

  function renderPremises(spec) {
    var items = arr(spec.items);
    need(items.length >= 1);
    var box = el("div", "pp-premises-wrap");
    if (spec.lede) box.appendChild(keyed(rich("p", "pp-lede", spec.lede), "lede"));
    var grid = el("div", "pp-premises");
    for (var i = 0; i < items.length; i++) {
      if (!isObj(items[i])) continue;
      var item = keyed(el("div", "pp-premise"), "items/" + i);
      item.appendChild(rich("h4", "pp-premise-title", items[i].title));
      item.appendChild(rich("p", "pp-premise-line", items[i].line));
      grid.appendChild(item);
    }
    box.appendChild(grid);
    return box;
  }

  // ---------------------------------------------------------------------------
  // 絵の型（模式図）12 種。設計 v2 の契約 §2・§3。
  //
  // 描き方の決まり（全型で統一）:
  //   - 図形は SVG（viewBox の幅は PIC_W で固定・高さは型ごと）。文字は SVG に描かず、図の上に重ねた
  //     HTML のラベルに置く（textContent と KaTeX。位置は % 、大きさは図の幅に比例する cqw）。
  //     SVG の text は折り返さず KaTeX も使えないため。ラベルは max-width で自動に折り返す。
  //   - 部品は data-pp-key を持つ SVG の g と、同じキーの HTML ラベルの組。applyBeat はどちらにも効く。
  //   - 色は役割にだけ結び付ける（g と ラベルに pp-k-<role> を付け、CSS 変数 --pp-k / --pp-kb で塗る）。
  //   - 消える = 灰色 + 取り消し線、残る = 太枠、仮定・基準・変形 = 点線。軸に数値の目盛りを描かない。
  //   - 凡例は図の左上（使った役割だけ）、schematic_notice は図の右下の隅に固定で出す。
  //   - 乱数は固定の種の擬似乱数だけ（同じ仕様からは同じ絵）。
  // ---------------------------------------------------------------------------

  var PIC_W = 1000;
  var PIC_SEED = 20261119;
  var picSeq = 0;

  function n1(v) { return Math.round(v * 10) / 10; }
  // 図の中のラベルの位置（CSS の長さ）。割合を文字として出すものではない。
  function cssPct(v) { return n1(v) + "%"; }

  function rng(seed) {
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      var t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function pathD(pts, close) {
    var d = "";
    for (var i = 0; i < pts.length; i++) d += (i ? " L" : "M") + n1(pts[i][0]) + " " + n1(pts[i][1]);
    return close ? d + " Z" : d;
  }

  // 文字の幅（em）の見積もり。$…$ は読める文字に直して数える。
  function textUnits(s) {
    var w = 0;
    var src = str(s).replace(/\$([^$]*)\$/g, function (_m, t) { w += texToPlain(t).length * 0.25; return texToPlain(t); });
    for (var i = 0; i < src.length; i++) {
      var c = src.charCodeAt(i);
      if (c === 32) w += 0.3;
      else if (c < 0x2E80) w += 0.58;
      else w += 1;
    }
    return w;
  }

  // 途中で折らない連なり（カタカナ・英数字・長音）のうち最も長いものの幅（textUnits と同じ単位）。
  // 例:「非線形銀河バイアス」の「バイアス」。ラベルの字の大きさをこの連なりが 1 行に入るまで下げる（fitRunFs）。
  var RUN_RE = /[\u30A0-\u30FF\uFF66-\uFF9F\u30FC]+|[A-Za-z0-9\u0370-\u03FF.\-]+/g;
  function longestRunUnits(s) {
    var src = str(s).replace(/\$([^$]*)\$/g, function (_m, t) { return texToPlain(t); });
    var m, best = 0;
    RUN_RE.lastIndex = 0;
    while ((m = RUN_RE.exec(src))) best = Math.max(best, textUnits(m[0]));
    return best;
  }
  function fitRunFs(text, fs, w) {
    var run = longestRunUnits(text);
    if (!run || run * fs <= w * 0.96) return fs;
    return Math.max(fs * 0.7, Math.floor(w * 0.96 / run * 10) / 10);
  }

  // ラベルの中のカタカナ・英数字の連なりを語の途中で折らない: 連なりを折らない span に入れ、その前に
  // 折ってよい印（wbr）を置く（KaTeX の中は触らない）。連なりが 1 行に入る字の大きさは fitRunFs が決める。
  // 折らない単位: 連なり（カタカナ・英数字）に、直前の開き括弧・直後の閉じ括弧を含める。括弧と隣の 1 文字も 1 単位。
  var GUARD_RE = /[(（「『【][ \u3000]?(?:[\u30A0-\u30FF\uFF66-\uFF9F\u30FC]+|[A-Za-z0-9\u0370-\u03FF.\-]+|[^ \u3000)）」』】])[)）」』】]?|(?:[\u30A0-\u30FF\uFF66-\uFF9F\u30FC]+|[A-Za-z0-9\u0370-\u03FF.\-]+)[)）」』】]?|[^ \u3000(（「『【][)）」』】]/g;
  function guardRuns(node) {
    if (!node || !node.childNodes || !doc || !doc.createTextNode) return;
    var texts = [];
    (function walk(n) {
      for (var i = 0; i < n.childNodes.length; i++) {
        var c = n.childNodes[i];
        if (c.nodeType === 3) texts.push(c);
        else if (c.nodeType === 1 && !/katex|pp-nobr/.test(str(c.className))) walk(c);
      }
    })(node);
    for (var t = 0; t < texts.length; t++) {
      var tn = texts[t], v = tn.nodeValue, m, last = 0, parts = [];
      GUARD_RE.lastIndex = 0;
      while ((m = GUARD_RE.exec(v))) {
        // 括弧の付かない 1 文字だけの連なりは包まない（括弧付きは「Λc (」のような折れを防ぐため包む）。
        if (m[0].length < 2) continue;
        if (m.index > last) parts.push(doc.createTextNode(v.slice(last, m.index)));
        if (m.index > 0) parts.push(doc.createElement("wbr"));
        var sp = doc.createElement("span");
        sp.className = "pp-nobr";
        sp.textContent = m[0];
        parts.push(sp);
        last = m.index + m[0].length;
      }
      if (!parts.length) continue;
      if (last < v.length) parts.push(doc.createTextNode(v.slice(last)));
      for (var q = 0; q < parts.length; q++) tn.parentNode.insertBefore(parts[q], tn);
      tn.parentNode.removeChild(tn);
    }
  }

  // 折り返しの行数（連なり = カタカナ・英数字は途中で折らない・開き括弧の直後と閉じ括弧の直前でも折らない）。
  function wrapLines(text, fs, w) {
    var src = str(text).replace(/\$([^$]*)\$/g, function (_m, t) { return texToPlain(t); });
    var units = [], m, last = 0;
    RUN_RE.lastIndex = 0;
    while ((m = RUN_RE.exec(src))) {
      for (var a = last; a < m.index; a++) units.push(src.charAt(a));
      units.push(m[0]);
      last = m.index + m[0].length;
    }
    for (var b = last; b < src.length; b++) units.push(src.charAt(b));
    // 開き括弧は次の単位に、閉じ括弧・句読点は前の単位にくっつける。
    var glued = [];
    for (var u = 0; u < units.length; u++) {
      var cur = units[u];
      if (glued.length && /^[)）」』】、。，．,.]/.test(cur)) { glued[glued.length - 1] += cur; continue; }
      if (glued.length && /[(（「『【]$/.test(glued[glued.length - 1])) { glued[glued.length - 1] += cur; continue; }
      glued.push(cur);
    }
    var lines = 1, lw = 0, W = Math.max(1, w);
    for (var g = 0; g < glued.length; g++) {
      var uw = textUnits(glued[g]) * fs;
      if (lw > 0 && lw + uw > W) { lines++; lw = 0; }
      lw += uw;
      while (lw > W && uw > W) { lines++; lw -= W; uw -= W; }
    }
    return lines;
  }

  function overlapArea(a, b) {
    var w = Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1);
    var h = Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1);
    return w > 0 && h > 0 ? w * h : 0;
  }

  function roleClass(role) { return "pp-k-" + roleOf(role); }

  // 強調の縁取り（役割色の太い輪郭）を作る SVG フィルタ。文書に 1 組だけ置き、CSS から
  // filter: url(#pp-halo-<role>) で参照する。形の内側は塗らない（半透明の塗りを濃くしない）:
  // 形の不透明部分を太らせた輪から形そのものを抜いた「輪」だけを役割色で描き、元の形を重ねる。
  var HALO_ID = "pp-halo-defs";
  function ensureHaloDefs() {
    if (!doc || !doc.body || doc.getElementById(HALO_ID)) return;
    var svg = svgEl("svg", { id: HALO_ID, width: 0, height: 0, "aria-hidden": "true", focusable: "false" });
    svg.setAttribute("style", "position:absolute;width:0;height:0;overflow:hidden");
    var defs = svgEl("defs");
    svg.appendChild(defs);
    var sets = [["", 3.2, 1.6], ["-em", 5, 4]];
    for (var i = 0; i < ROLES.length; i++) {
      for (var j = 0; j < sets.length; j++) {
        var f = svgEl("filter", { id: "pp-halo" + sets[j][0] + "-" + ROLES[i], filterUnits: "userSpaceOnUse", x: -200, y: -200, width: 1400, height: 1400 });
        f.appendChild(svgEl("feComponentTransfer", { "in": "SourceAlpha", result: "solid" })).appendChild(svgEl("feFuncA", { type: "linear", slope: 40, intercept: 0 }));
        f.appendChild(svgEl("feMorphology", { "in": "solid", operator: "dilate", radius: sets[j][1], result: "fat" }));
        f.appendChild(svgEl("feGaussianBlur", { "in": "fat", stdDeviation: sets[j][2], result: "soft" }));
        f.appendChild(svgEl("feComposite", { "in": "soft", in2: "solid", operator: "out", result: "ring" }));
        f.appendChild(svgEl("feFlood", { "class": "pp-flood pp-flood-" + ROLES[i], result: "color" }));
        f.appendChild(svgEl("feComposite", { "in": "color", in2: "ring", operator: "in", result: "halo" }));
        var mg = svgEl("feMerge");
        mg.appendChild(svgEl("feMergeNode", { "in": "halo" }));
        mg.appendChild(svgEl("feMergeNode", { "in": "SourceGraphic" }));
        f.appendChild(mg);
        defs.appendChild(f);
      }
    }
    doc.body.appendChild(svg);
  }

  // 1 枚の絵の作業台。
  function newPic(h, type) {
    picSeq += 1;
    ensureHaloDefs();
    var p = {
      w: PIC_W, h: h, id: "pp" + picSeq, roles: {}, boxes: [], obst: [], aria: [],
      svg: svgEl("svg", { viewBox: "0 0 " + PIC_W + " " + h, "class": "pp-pic-svg", role: "img", focusable: "false" }),
      layer: el("div", "pp-pic-labels"),
      below: [],
      type: type
    };
    p.defs = svgEl("defs");
    p.svg.appendChild(p.defs);
    p.svg.setAttribute("aria-hidden", "true");

    p.add = function (parent, tag, attrs) {
      var n = svgEl(tag, attrs);
      (parent || p.svg).appendChild(n);
      return n;
    };
    // 部品の g。role は色、key は演出の対象（空なら付けない）。
    p.part = function (key, role, cls, parent) {
      var g = svgEl("g", { "class": "pp-part " + roleClass(role) + (cls ? " " + cls : "") });
      if (key) keyed(g, key);
      if (role && roleOf(role) !== "neutral") p.roles[roleOf(role)] = true;
      (parent || p.svg).appendChild(g);
      return g;
    };
    p.estimate = function (text, fs, w, cls) {
      var tw = textUnits(text) * fs;
      // 行数は、カタカナ・英数字の連なりを折らない前提で数える（guardRuns と同じ規則）。
      var lines = Math.max(1, Math.ceil(tw / Math.max(1, w) - 0.02), wrapLines(text, fs, w));
      var boxed = String(cls || "").indexOf("pp-lbl-boxed") >= 0;
      return { w: Math.min(tw, w) + (boxed ? 26 : 8), h: lines * fs * 1.36 + (boxed ? 14 : 4) };
    };
    function boxAt(x, y, ax, ay, bw, bh) {
      var x1 = ax === "l" ? x : ax === "r" ? x - bw : x - bw / 2;
      var y1 = ay === "t" ? y : ay === "b" ? y - bh : y - bh / 2;
      return { x1: x1, y1: y1, x2: x1 + bw, y2: y1 + bh };
    }
    // ラベル 1 つ。o: {key, role, ax: l|c|r, ay: t|m|b, fs, w, cls, noBox}
    p.label = function (text, x, y, o) {
      o = o || {};
      if (!str(text).replace(/^\s+|\s+$/g, "")) return null;
      var w = o.w || 260;
      var fs = fitRunFs(text, o.fs || 19, w);
      var ax = o.ax || "c", ay = o.ay || "m";
      var node = rich("div", "pp-lbl " + roleClass(o.role) + (o.cls ? " " + o.cls : ""), text);
      guardRuns(node);
      // 2 行目（補足の 1 行）。ラベルと同じ箱に入れ、折り返しても重ならない。
      if (o.sub) node.appendChild(rich("span", "pp-lbl-subline", o.sub));
      if (o.key) keyed(node, o.key);
      if (o.role && roleOf(o.role) !== "neutral") p.roles[roleOf(o.role)] = true;
      node.style.left = cssPct(x / PIC_W * 100);
      node.style.top = cssPct(y / h * 100);
      // 折り返しの幅 w は文字の幅。枠つきのラベルは内側の余白のぶん広げる。
      var padW = String(o.cls || "").indexOf("pp-lbl-boxed") >= 0 ? 26 : 8;
      node.style.maxWidth = cssPct((w + padW) / PIC_W * 100);
      node.style.fontSize = "max(10px, " + (fs / PIC_W * 100).toFixed(3) + "cqw)";
      node.style.transform = "translate(" + (ax === "l" ? "0" : ax === "r" ? "-100%" : "-50%") + ", " +
        (ay === "t" ? "0" : ay === "b" ? "-100%" : "-50%") + ")";
      if (ax === "l") node.style.textAlign = "left";
      else if (ax === "r") node.style.textAlign = "right";
      p.layer.appendChild(node);
      var est = p.estimate(text, fs, w, o.cls);
      if (o.sub) {
        var es = p.estimate(o.sub, fs * 0.76, w);
        est = { w: Math.max(est.w, es.w), h: est.h + es.h + 4 };
      }
      var box = boxAt(x, y, ax, ay, est.w, est.h);
      if (!o.noBox) p.boxes.push(box);
      p.aria.push(texToPlain(text));
      return { node: node, box: box };
    };
    // 置き場所の候補から、他のラベル・図形と重ならない所を選んで置く。
    // o.from = [x, y] があり、最初の候補でない所に置いたときは引き出し線を引く（o.leader で常に）。
    p.place = function (text, cands, o) {
      o = o || {};
      if (!str(text).replace(/^\s+|\s+$/g, "")) return null;
      var w = o.w || 260, fs = fitRunFs(text, o.fs || 19, w);
      var est = p.estimate(text, fs, w, o.cls);
      var best = -1, bestScore = Infinity, froms = [];
      for (var i = 0; i < cands.length; i++) {
        var c = cands[i];
        var b = boxAt(c[0], c[1], c[2] || "c", c[3] || "m", est.w, est.h);
        // 引き出し線の根元: 固定の点か、置き場所ごとに決まる点（o.fromFn — 領域の縁のうちラベルに近い所）。
        var from = o.fromFn ? o.fromFn((b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2) : o.from;
        froms.push(from);
        var score = 0;
        for (var j = 0; j < p.boxes.length; j++) score += overlapArea(b, p.boxes[j]) * 4;
        for (var k = 0; k < p.obst.length; k++) score += overlapArea(b, p.obst[k]);
        var out = 0;
        if (b.x1 < 4) out += (4 - b.x1) * est.h;
        if (b.x2 > PIC_W - 4) out += (b.x2 - PIC_W + 4) * est.h;
        if (b.y1 < 2) out += (2 - b.y1) * est.w;
        if (b.y2 > h - 2) out += (b.y2 - h + 2) * est.w;
        // 引き出し線が他のラベルを横切る置き場所は避ける。
        if (from) {
          var lx = Math.max(b.x1, Math.min(b.x2, from[0])), ly = Math.max(b.y1, Math.min(b.y2, from[1]));
          for (var sgi = 1; sgi < 12; sgi++) {
            var qx = from[0] + (lx - from[0]) * sgi / 12, qy = from[1] + (ly - from[1]) * sgi / 12;
            for (var lb = 0; lb < p.boxes.length; lb++) {
              var bb = p.boxes[lb];
              if (qx > bb.x1 && qx < bb.x2 && qy > bb.y1 && qy < bb.y2) score += 3000;
            }
          }
          score += Math.sqrt((lx - from[0]) * (lx - from[0]) + (ly - from[1]) * (ly - from[1])) * 0.08;
        }
        score += out * 20 + i * 12;
        if (score < bestScore) { bestScore = score; best = i; }
      }
      var cc = cands[best];
      var res = p.label(text, cc[0], cc[1], { key: o.key, role: o.role, ax: cc[2] || "c", ay: cc[3] || "m", fs: fs, w: w, cls: o.cls });
      var f0 = froms[best];
      var bx = res ? res.box : null;
      var tx = bx && f0 ? Math.max(bx.x1, Math.min(bx.x2, f0[0])) : 0;
      var ty = bx && f0 ? Math.max(bx.y1, Math.min(bx.y2, f0[1])) : 0;
      var far = f0 ? Math.sqrt((tx - f0[0]) * (tx - f0[0]) + (ty - f0[1]) * (ty - f0[1])) > 16 : false;
      if (res && f0 && (best > 0 || o.leader) && far) {
        // 引き出し線は部品と同じキーで薄くなるが、縁取りは掛けない（pp-hbo・体なし）。
        var lp = p.part(o.key, o.role, "pp-hbo pp-leaders");
        p.add(lp, "line", { "class": "pp-leader", x1: n1(f0[0]), y1: n1(f0[1]), x2: n1(tx), y2: n1(ty) });
        p.add(lp, "circle", { "class": "pp-leader-dot", cx: n1(f0[0]), cy: n1(f0[1]), r: 3.5 });
      }
      return res;
    };
    // 図形の置き場（ラベルが避ける矩形）。
    p.avoid = function (x1, y1, x2, y2) { p.obst.push({ x1: Math.min(x1, x2), y1: Math.min(y1, y2), x2: Math.max(x1, x2), y2: Math.max(y1, y2) }); };
    p.avoidPath = function (pts, pad) {
      pad = pad || 8;
      for (var i = 0; i < pts.length; i += 2) p.avoid(pts[i][0] - pad, pts[i][1] - pad, pts[i][0] + pad, pts[i][1] + pad);
    };
    // 矢じり（先端 x,y・向き ang ラジアン）。
    p.head = function (parent, x, y, ang, size, cls) {
      var s = size, wv = size * 0.62;
      var bx = x - s * Math.cos(ang), by = y - s * Math.sin(ang);
      var px = -Math.sin(ang) * wv, py = Math.cos(ang) * wv;
      return p.add(parent, "polygon", {
        "class": cls || "pp-fk",
        points: n1(x) + "," + n1(y) + " " + n1(bx + px) + "," + n1(by + py) + " " + n1(bx - px) + "," + n1(by - py)
      });
    };
    // 直線の矢印。o: {w, head, cls, headCls, both, dash}
    p.arrow = function (parent, x1, y1, x2, y2, o) {
      o = o || {};
      var wd = o.w || 3;
      var hs = o.head || (wd * 2.6 + 7);
      var ang = Math.atan2(y2 - y1, x2 - x1);
      var sx = x1, sy = y1;
      if (o.both) {
        sx = x1 + Math.cos(ang) * hs * 0.8; sy = y1 + Math.sin(ang) * hs * 0.8;
        p.head(parent, x1, y1, ang + Math.PI, hs, o.headCls);
      }
      var ex = x2 - Math.cos(ang) * hs * 0.8, ey = y2 - Math.sin(ang) * hs * 0.8;
      var attrs = { "class": o.cls || "pp-sk", x1: n1(sx), y1: n1(sy), x2: n1(ex), y2: n1(ey), "stroke-width": wd };
      if (o.dash) attrs["stroke-dasharray"] = o.dash;
      p.add(parent, "line", attrs);
      p.head(parent, x2, y2, ang, hs, o.headCls);
    };
    // 二次ベジエの矢印（制御点 cx, cy）。
    p.curveArrow = function (parent, x1, y1, cx, cy, x2, y2, o) {
      o = o || {};
      var wd = o.w || 3;
      var hs = o.head || (wd * 2.6 + 7);
      var ang = Math.atan2(y2 - cy, x2 - cx);
      var ex = x2 - Math.cos(ang) * hs * 0.8, ey = y2 - Math.sin(ang) * hs * 0.8;
      var attrs = { "class": o.cls || "pp-sk pp-nofill", d: "M" + n1(x1) + " " + n1(y1) + " Q" + n1(cx) + " " + n1(cy) + " " + n1(ex) + " " + n1(ey), "stroke-width": wd };
      if (o.dash) attrs["stroke-dasharray"] = o.dash;
      p.add(parent, "path", attrs);
      p.head(parent, x2, y2, ang, hs, o.headCls);
    };
    // 軸（矢印つき・目盛りなし）。
    p.axis = function (x1, y1, x2, y2) {
      var g = p.add(p.svg, "g", { "class": "pp-axis" });
      p.arrow(g, x1, y1, x2, y2, { w: 2.2, head: 13, cls: "pp-axis-line", headCls: "pp-axis-head" });
      return g;
    };
    p.uid = function (s) { return p.id + "-" + s; };
    // 仕上げ: 凡例（左上）・絵・その下の HTML・模式図の注記（右下）。
    p.finish = function (plate) {
      var wrap = el("div", "pp-pic pp-pic-" + type);
      var legend = el("ul", "pp-pic-legend");
      legend.setAttribute("aria-label", "色の意味");
      for (var i = 0; i < ROLES.length; i++) {
        var r = ROLES[i];
        if (!p.roles[r] || !ROLE_LABELS[r]) continue;
        var li = el("li", "pp-legend-item");
        var dot = el("span", "pp-legend-dot pp-role-" + r);
        dot.setAttribute("aria-hidden", "true");
        li.appendChild(dot);
        li.appendChild(el("span", "", ROLE_LABELS[r]));
        legend.appendChild(li);
      }
      // 見出しの行: 左上に凡例、右上の隅に模式図の注記（どの図でも同じ位置）。
      var top = el("div", "pp-pic-top");
      top.appendChild(legend);
      var notice = plate && plate.schematic_notice ? str(plate.schematic_notice) : "";
      if (notice) top.appendChild(el("p", "pp-schematic", notice));
      if (legend.childNodes.length || notice) wrap.appendChild(top);
      var scroll = el("div", "pp-pic-scroll");
      var stage = el("div", "pp-pic-stage");
      stage.setAttribute("role", "img");
      stage.setAttribute("aria-label", p.aria.join("、"));
      stage.appendChild(p.svg);
      stage.appendChild(p.layer);
      scroll.appendChild(stage);
      wrap.appendChild(scroll);
      for (var j = 0; j < p.below.length; j++) wrap.appendChild(p.below[j]);
      return wrap;
    };
    return p;
  }

  // 絵の型（plate_type → 描画関数）。描画関数は各ファイルが registerPicture で登録する
  // （量の模式図 = paper-plates-chart.js、空間・宇宙 = paper-plates-space.js、粒子・装置・立体の面 = paper-plates-matter.js）。
  var PICTURE_RENDERERS = {};
  // 登録された絵の型の宣言（registerPicture の第 3 引数 {group, wide}）。登録順を保つ。
  var PICTURE_META = [];

  var RENDERERS = {
    freeform: renderFreeform,
    glance: renderGlance,
    chain: renderChain,
    lanes: renderLanes,
    comparison: renderComparison,
    range: renderRange,
    premises: renderPremises
  };

  function isPictureType(type) { return Object.prototype.hasOwnProperty.call(PICTURE_RENDERERS, type); }

  // 絵の型の追加登録口（設計書 §19）。立体・空間・装置の絵は別ファイル
  // （paper-plates-space.js / paper-plates-matter.js）がここへ登録する。描画の道具は PaperPlates.pic で共有する。
  // meta = {group: "chart"|"space"|"matter", wide: 舞台の横長の配置（plate._pp_layout === "wide"）を読むか}。
  function registerPicture(type, fn, meta) {
    if (!type || typeof fn !== "function") return;
    PICTURE_RENDERERS[type] = fn;
    RENDERERS[type] = fn;
    var m = isObj(meta) ? meta : {};
    for (var i = 0; i < PICTURE_META.length; i++) {
      if (PICTURE_META[i].type === type) { PICTURE_META.splice(i, 1); break; }
    }
    PICTURE_META.push({ type: type, group: str(m.group), wide: !!m.wide });
  }
  // 登録済みの絵の型の一覧（[{type, group, wide}]、登録順）。
  function pictureTypes() {
    var out = [];
    for (var i = 0; i < PICTURE_META.length; i++) out.push({ type: PICTURE_META[i].type, group: PICTURE_META[i].group, wide: PICTURE_META[i].wide });
    return out;
  }

  // ---------------------------------------------------------------------------
  // 絵に重ねる札（overlay, 契約 v4 §3）。絵の型の図を描いたあとの後処理で、どの絵の型にも同じに効く。
  //   scope … covered の部品だけ通常の濃さ、他の部品（data-pp-key を持つ g とラベル）は霧。outside の札は破線の枠。
  //   pins  … target の部品に番号つきのピンを刺し、絵の横（狭いときは下）に番号つきの札を並べる。
  // 部品の位置は、図が文書に付いてから外接箱を測って決める（SVG の部品は getBBox + 座標変換、無ければ HTML ラベル）。
  // ピン・引き出し線は SVG の viewBox の座標で描くので、絵が縮んでも位置はずれない。札の文字は HTML（textContent）。
  // 札とピンのキーは overlay/{i}。札が読まれている間は、data-pp-link の部品（target）も薄くしない（applyBeat）。
  // ---------------------------------------------------------------------------

  // 札の見出しの既定（label_vocab のミラー。投影が tag_label を付けたときはそちらを使う）。
  var OVERLAY_TAG_LABELS = {
    "covered": "この論文が扱った範囲",
    "outside": "扱っていない範囲",
    "question": "問い",
    "method": "やり方",
    "finding": "分かったこと"
  };
  var OVERLAY_KINDS = ["scope", "pins"];
  var OVERLAY_TAGS = { scope: ["covered", "outside"], pins: ["question", "method", "finding"] };
  var OVERLAY_MAX_ITEMS = 4;
  var overlaySeq = 0;
  var LINK_ATTR = "data-pp-link";

  function overlayOf(plate) {
    var ov = isObj(plate) ? plate.overlay : null;
    if (!isObj(ov) || OVERLAY_KINDS.indexOf(ov.kind) < 0) return null;
    var items = [];
    var raw = arr(ov.items);
    for (var i = 0; i < raw.length && items.length < OVERLAY_MAX_ITEMS; i++) {
      var it = raw[i];
      if (!isObj(it) || OVERLAY_TAGS[ov.kind].indexOf(it.tag) < 0) continue;
      items.push({ index: i, target: str(it.target), tag: it.tag, label: str(it.label), line: str(it.line),
        tagLabel: str(it.tag_label) || OVERLAY_TAG_LABELS[it.tag] });
    }
    return items.length ? { kind: ov.kind, items: items } : null;
  }

  function keyMatches(key, target) {
    return !!target && (key === target || key.indexOf(target + "/") === 0);
  }

  // 札 1 枚（HTML）。num は pins の番号（scope は 0）。
  function overlayCard(it, num, kind) {
    var card = el("div", "pp-ov-card pp-ov-" + it.tag + (kind === "pins" ? " pp-ov-pincard" : ""));
    keyed(card, "overlay/" + it.index);
    if (it.target) card.setAttribute(LINK_ATTR, it.target);
    var hd = el("div", "pp-ov-card-hd");
    if (num) {
      var badge = el("span", "pp-ov-num", String(num));
      badge.setAttribute("aria-hidden", "true");
      hd.appendChild(badge);
    }
    hd.appendChild(el("span", "pp-ov-tag", it.tagLabel));
    card.appendChild(hd);
    if (it.label) card.appendChild(rich("div", "pp-ov-label", it.label));
    if (it.line) card.appendChild(rich("div", "pp-ov-line", it.line));
    guardRuns(card);
    return card;
  }

  // 図（.pp-pic）に札を組み込む。位置の要る部分（ピン・部品の近くの札）は layoutOverlay が後で置く。
  function attachOverlay(body, plate) {
    var ov = overlayOf(plate);
    if (!ov || !body || !body.querySelector) return body;
    var stage = body.querySelector(".pp-pic-stage");
    var scroll = body.querySelector(".pp-pic-scroll");
    if (!stage || !scroll) return body;
    setClass(body, "pp-ov", true);
    setClass(body, "pp-ov-" + ov.kind, true);
    // 部品のキーの一覧（図に在るか）
    var keyedNodes = body.querySelectorAll("[" + KEY_ATTR + "]");
    function present(target) {
      if (!target) return false;
      for (var q = 0; q < keyedNodes.length; q++) if (keyMatches(keyedNodes[q].getAttribute(KEY_ATTR), target)) return true;
      return false;
    }
    // 霧（scope）: covered の部品・その中・それを含む部品は残し、他の部品を霧にする。
    var keptCount = 0;
    if (ov.kind === "scope") {
      var keep = [];
      for (var c = 0; c < ov.items.length; c++) if (ov.items[c].tag === "covered" && ov.items[c].target) keep.push(ov.items[c].target);
      var keptNodes = [];
      for (var k = 0; k < keyedNodes.length; k++) {
        var kk = keyedNodes[k].getAttribute(KEY_ATTR);
        for (var t = 0; t < keep.length; t++) if (keyMatches(kk, keep[t])) { keptNodes.push(keyedNodes[k]); break; }
      }
      // 霧を掛けるのは covered の部品が 1 つ以上実際に見つかったときだけ（target の無い・当たらない
      // covered の札だけなら、絵は通常の濃さのまま、outside の札だけを破線で示す）。
      keptCount = keptNodes.length;
      for (var cn = 0; cn < keptNodes.length; cn++) setClass(keptNodes[cn], "pp-ov-covered", true);
      for (var m = 0; keptNodes.length && m < keyedNodes.length; m++) {
        var node = keyedNodes[m], related = false;
        for (var r = 0; r < keptNodes.length; r++) {
          if (keptNodes[r] === node || keptNodes[r].contains(node) || node.contains(keptNodes[r])) { related = true; break; }
        }
        if (!related) setClass(node, "pp-ov-fog", true);
      }
    }
    // 札の列（絵の横・狭いときは下）。scope の outside で部品のあるものは部品の近くに置くので列に入れない。
    var side = el("div", "pp-ov-cards");
    side.setAttribute("aria-label", ov.kind === "pins" ? "まとめ" : "扱った範囲");
    var pending = [];
    var num = 0;
    // pins でピンを 1 本も刺せない（target の無い札だけの）図は、番号を付けない札として並べる。
    var anyPin = false;
    for (var ap = 0; ap < ov.items.length; ap++) if (present(ov.items[ap].target)) anyPin = true;
    var seenLabel = {};
    for (var i = 0; i < ov.items.length; i++) {
      var it = ov.items[i];
      var has = present(it.target);
      // 同じ文の札は 1 枚にまとめる（重複した札が列からはみ出す崩れを防ぐ）。
      // label が違っても line が同じ札も 1 枚に。
      var lk0 = it.tag + "|" + it.label.replace(/\s+/g, "");
      var lk1 = it.line ? "line|" + it.line.replace(/\s+/g, "") : "";
      if ((it.label && seenLabel[lk0]) || (lk1 && seenLabel[lk1])) continue;
      seenLabel[lk0] = true;
      if (lk1) seenLabel[lk1] = true;
      if (ov.kind === "pins") {
        num += 1;
        var pc = overlayCard(it, anyPin ? num : 0, anyPin ? "pins" : "scope");
        // ピンの無い札（target が空・当たらない）は番号の丸を白抜きにする。
        if (anyPin && !has) setClass(pc, "pp-ov-nopin", true);
        side.appendChild(pc);
        if (has) pending.push({ item: it, num: num });
        // 刺す部品が無い札も、絵の縁（札にいちばん近い端）に白抜きの小さなピンを置き、札と案内線で結ぶ
        // （番号が欠けて見えないように）。
        else if (anyPin) pending.push({ item: it, num: num, edge: true });
      } else if (it.tag === "outside" && has) {
        pending.push({ item: it, num: 0 });
      } else {
        side.appendChild(overlayCard(it, 0, "scope"));
      }
    }
    var row = el("div", "pp-ov-row");
    scroll.parentNode.insertBefore(row, scroll);
    row.appendChild(scroll);
    if (side.childNodes.length) row.appendChild(side);
    // 霧・斜線が出る図には、絵の隅（凡例の位置）に「斜線・淡い部分 = 扱っていない範囲」を出す。
    if (ov.kind === "scope" && keptCount > 0) {
      var outLabel = OVERLAY_TAG_LABELS.outside;
      for (var ol3 = 0; ol3 < ov.items.length; ol3++) if (ov.items[ol3].tag === "outside") { outLabel = ov.items[ol3].tagLabel; break; }
      var legend = body.querySelector(".pp-pic-legend");
      if (!legend) {
        var topRow = body.querySelector(".pp-pic-top");
        if (!topRow) { topRow = el("div", "pp-pic-top"); body.insertBefore(topRow, body.firstChild); }
        legend = el("ul", "pp-pic-legend");
        topRow.insertBefore(legend, topRow.firstChild);
      }
      var li = el("li", "pp-legend-item pp-ov-legend");
      var sw = el("span", "pp-ov-legend-swatch");
      sw.setAttribute("aria-hidden", "true");
      li.appendChild(sw);
      li.appendChild(el("span", "", "斜線・淡い部分 = " + outLabel));
      legend.appendChild(li);
    }
    var coveredKeys = [];
    for (var cvi = 0; cvi < ov.items.length; cvi++) if (ov.items[cvi].tag === "covered" && ov.items[cvi].target) coveredKeys.push(ov.items[cvi].target);
    body._ppOverlay = { kind: ov.kind, pending: pending, covered: coveredKeys, fogged: ov.kind === "scope" && keptCount > 0, done: false, tries: 0 };
    watchOverlay(body);
    return body;
  }

  function overlayNeedsLayout(st) { return !!(st.pending.length || st.fogged); }

  // 図が文書に付いて大きさを持ったら置く（render の最後・ResizeObserver・数回の再試行のどれか）。
  function watchOverlay(body) {
    var st = body._ppOverlay;
    if (!st || st.done || !overlayNeedsLayout(st)) return;
    var stage = body.querySelector(".pp-pic-stage");
    if (root.ResizeObserver && !st.observer) {
      st.observer = new root.ResizeObserver(function () { layoutOverlay(body); });
      st.observer.observe(stage);
    } else if (!root.ResizeObserver) {
      var retry = function () {
        if (st.done || st.tries > 40) return;
        st.tries += 1;
        if (!layoutOverlay(body) && root.setTimeout) root.setTimeout(retry, 250);
      };
      if (root.setTimeout) root.setTimeout(retry, 0);
    }
  }


  // ---- 部品の形の測り方（ピン・強調の枠・扱った範囲の輪郭で共有） ----
  // 部品（キーの付いた g）の中の形の輪郭の上の点を、絵（SVG）の座標で集める。光の暈・影・引き出し線・
  // 強調の枠は形に数えない。要素が多い部品は 1 要素あたりの点を減らす。
  var SHAPE_SEL = "circle, ellipse, path, line, polyline, polygon, rect";
  function shapePoints(svg, nodes) {
    var out = [];
    var inv;
    try { inv = svg.getScreenCTM().inverse(); } catch (e) { return out; }
    var els = [];
    for (var i = 0; i < nodes.length; i++) {
      var list = nodes[i].querySelectorAll(SHAPE_SEL);
      for (var j = 0; j < list.length; j++) els.push(list[j]);
    }
    var per = els.length > 300 ? 2 : els.length > 80 ? 4 : 10;
    for (var k = 0; k < els.length; k++) {
      var el0 = els[k];
      if (el0.closest && el0.closest(".pp-leaders, .pp-ov-pin, .pp-hull-layer, .pp-hull-skip, defs, clipPath, mask, pattern")) continue;
      var cls = str(el0.getAttribute("class"));
      if (/pp-m-ov|castshadow|pp-focus-hull|pp-m-glow|-glow\b/.test(cls)) continue;
      if (!isVisibleShape(el0)) continue;
      var m, len;
      try { m = inv.multiply(el0.getScreenCTM()); len = el0.getTotalLength(); } catch (e2) { continue; }
      if (!(len > 0)) continue;
      for (var q = 0; q < per; q++) {
        var pt;
        try { pt = el0.getPointAtLength(len * q / per); } catch (e3) { pt = null; }
        if (!pt) continue;
        out.push([m.a * pt.x + m.c * pt.y + m.e, m.b * pt.x + m.d * pt.y + m.f]);
      }
    }
    return out;
  }
  // 見える形か（塗りも線も無い当たり判定用の形・透明な形・隠れた形は数えない）。
  function isVisibleShape(el0) {
    if (!root.getComputedStyle) return true;
    var cs = root.getComputedStyle(el0);
    if (!cs || cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity) === 0) return false;
    var fillOn = cs.fill && cs.fill !== "none" && parseFloat(cs.fillOpacity) > 0.02;
    var strokeOn = cs.stroke && cs.stroke !== "none" && parseFloat(cs.strokeOpacity) > 0.02 && parseFloat(cs.strokeWidth) > 0;
    return !!(fillOn || strokeOn);
  }
  // 絵の座標の点 (x, y) が部品の見える形（塗りか線）の上にあるか。
  function onVisibleShape(svg, nodes, x, y) {
    var inv0;
    for (var i = 0; i < nodes.length; i++) {
      var list = nodes[i].querySelectorAll(SHAPE_SEL);
      for (var j = 0; j < list.length; j++) {
        var e0 = list[j];
        if (!e0.isPointInFill || !isVisibleShape(e0)) continue;
        try {
          inv0 = e0.getScreenCTM().inverse().multiply(svg.getScreenCTM());
          var pt = svg.createSVGPoint();
          pt.x = inv0.a * x + inv0.c * y + inv0.e; pt.y = inv0.b * x + inv0.d * y + inv0.f;
          if (e0.isPointInFill(pt) || (e0.isPointInStroke && e0.isPointInStroke(pt))) return true;
        } catch (e1) { /* 測れない形は飛ばす */ }
      }
    }
    return false;
  }
  function convexHull(pts) {
    if (pts.length < 3) return pts.slice();
    var p2 = pts.slice().sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    function cross(o, a, b) { return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]); }
    var lower = [], upper = [], i;
    for (i = 0; i < p2.length; i++) {
      while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p2[i]) <= 0) lower.pop();
      lower.push(p2[i]);
    }
    for (i = p2.length - 1; i >= 0; i--) {
      while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p2[i]) <= 0) upper.pop();
      upper.push(p2[i]);
    }
    upper.pop(); lower.pop();
    return lower.concat(upper);
  }
  // 凸包を外へ pad だけ広げた多角形（頂点を重心から押し出す）。
  function padHull(hull, pad) {
    var cx = 0, cy = 0;
    for (var i = 0; i < hull.length; i++) { cx += hull[i][0]; cy += hull[i][1]; }
    cx /= hull.length; cy /= hull.length;
    var out = [];
    for (var j = 0; j < hull.length; j++) {
      var dx = hull[j][0] - cx, dy = hull[j][1] - cy, d = Math.sqrt(dx * dx + dy * dy) || 1;
      out.push([hull[j][0] + dx / d * pad, hull[j][1] + dy / d * pad]);
    }
    return out;
  }
  function pointInPoly(x, y, poly) {
    var c = false;
    for (var i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      var xi = poly[i][0], yi = poly[i][1], xj = poly[j][0], yj = poly[j][1];
      if (((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-9) + xi)) c = !c;
    }
    return c;
  }
  function hullPoints(list) {
    var s0 = "";
    for (var i = 0; i < list.length; i++) s0 += (i ? " " : "") + n1(list[i][0]) + "," + n1(list[i][1]);
    return s0;
  }
  function nodesForKey(svg, key) {
    var all = svg.querySelectorAll("[" + KEY_ATTR + "]"), out = [];
    for (var i = 0; i < all.length; i++) {
      var k = all[i].getAttribute(KEY_ATTR);
      if (!keyMatches(k, key)) continue;
      if (classList(all[i]).indexOf("pp-leaders") >= 0 || classList(all[i]).indexOf("pp-ov-pin") >= 0) continue;
      out.push(all[i]);
    }
    return out;
  }

  // 部品（キー）の外接箱を viewBox の座標で。SVG の形を優先し、引き出し線の g は除く。無ければ HTML ラベル。
  function partBox(stage, svg, target, scale) {
    var nodes = svg.querySelectorAll("[" + KEY_ATTR + "]");
    var box = null, bestArea = -1, best = null, all = [];
    var inv = null;
    try { inv = svg.getScreenCTM().inverse(); } catch (e) { inv = null; }
    for (var i = 0; i < nodes.length; i++) {
      var n = nodes[i];
      if (!keyMatches(n.getAttribute(KEY_ATTR), target)) continue;
      if (classList(n).indexOf("pp-leaders") >= 0 || classList(n).indexOf("pp-ov-pin") >= 0) continue;
      var b;
      try { b = n.getBBox(); } catch (e2) { b = null; }
      if (!b || (b.width <= 0 && b.height <= 0)) continue;
      var m = null;
      try { m = inv && n.getScreenCTM() ? inv.multiply(n.getScreenCTM()) : null; } catch (e3) { m = null; }
      var xs = [], ys = [];
      var pts = [[b.x, b.y], [b.x + b.width, b.y], [b.x, b.y + b.height], [b.x + b.width, b.y + b.height]];
      for (var q = 0; q < 4; q++) {
        var px = pts[q][0], py = pts[q][1];
        if (m) { var tx = m.a * px + m.c * py + m.e, ty = m.b * px + m.d * py + m.f; px = tx; py = ty; }
        xs.push(px); ys.push(py);
      }
      var nb = { x1: Math.min.apply(null, xs), y1: Math.min.apply(null, ys), x2: Math.max.apply(null, xs), y2: Math.max.apply(null, ys) };
      var area = (nb.x2 - nb.x1) * (nb.y2 - nb.y1);
      all.push(nb);
      if (area > bestArea) { bestArea = area; best = nb; }
      box = box ? { x1: Math.min(box.x1, nb.x1), y1: Math.min(box.y1, nb.y1), x2: Math.max(box.x2, nb.x2), y2: Math.max(box.y2, nb.y2) } : nb;
    }
    if (box) return { box: box, main: best, all: all };
    var labels = stage.querySelectorAll(".pp-pic-labels [" + KEY_ATTR + "]");
    var sr = stage.getBoundingClientRect();
    for (var j = 0; j < labels.length; j++) {
      if (!keyMatches(labels[j].getAttribute(KEY_ATTR), target)) continue;
      var lr = labels[j].getBoundingClientRect();
      if (!lr.width) continue;
      var lb = { x1: (lr.left - sr.left) * scale, y1: (lr.top - sr.top) * scale, x2: (lr.right - sr.left) * scale, y2: (lr.bottom - sr.top) * scale };
      return { box: lb, main: lb, all: [lb] };
    }
    return null;
  }

  function layoutOverlay(body) {
    var st = body && body._ppOverlay;
    if (!st || st.done) return true;
    var stage = body.querySelector(".pp-pic-stage");
    var svg = stage && stage.querySelector("svg.pp-pic-svg");
    var layer = stage && stage.querySelector(".pp-pic-labels");
    if (!svg || !layer || !svg.viewBox || !svg.viewBox.baseVal) { st.done = true; return true; }
    var sr = stage.getBoundingClientRect();
    if (!sr.width || !sr.height) return false;
    var VW = svg.viewBox.baseVal.width, VH = svg.viewBox.baseVal.height;
    var scale = VW / sr.width;
    st.done = true;
    if (st.observer) { try { st.observer.disconnect(); } catch (e) { /* 測り終えた */ } }
    // 既存のラベルの箱（札を重ねない）
    var occupied = [];
    var lbls = layer.querySelectorAll(".pp-lbl");
    for (var i = 0; i < lbls.length; i++) {
      var r = lbls[i].getBoundingClientRect();
      if (r.width) occupied.push({ x1: (r.left - sr.left) * scale, y1: (r.top - sr.top) * scale, x2: (r.right - sr.left) * scale, y2: (r.bottom - sr.top) * scale });
    }
    function overlap(a, b) {
      var w = Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1), h = Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1);
      return w > 0 && h > 0 ? w * h : 0;
    }
    // 絵の描かれた範囲（札はなるべく絵の上に重ねない）
    var content = null;
    try {
      var cb0 = svg.getBBox();
      if (cb0 && cb0.width > 0) content = { x1: cb0.x, y1: cb0.y, x2: cb0.x + cb0.width, y2: cb0.y + cb0.height };
    } catch (e4) { content = null; }
    var labelBoxes = occupied.slice();
    // scope: covered の部品の上にも札を置かない
    if (st.kind === "scope" && st.covered) {
      for (var cv = 0; cv < st.covered.length; cv++) {
        var cvb = partBox(stage, svg, st.covered[cv], scale);
        if (cvb) for (var cva = 0; cva < cvb.all.length; cva++) occupied.push(cvb.all[cva]);
      }
    }
    // scope を絵で: 範囲外（霧）の部品ごとに、その部品の形の凸包の内側にだけ淡い斜線を敷く（絵全体には敷かない）。
    // 扱った部品は形の凸包を実線で縁取る。ただし縁取りが絵の大半（面積の 6 割超）を囲むときは何を囲んだか
    // 分からないので出さず、その部品のラベルに「この論文が扱った範囲」の小さな札を付ける。背景のように絵の大半を
    // 占める霧の部品にも斜線は敷かない。
    if (st.kind === "scope" && st.fogged) {
      var sg = svgEl("g", { "class": "pp-ov-scopeg" });
      var picArea = VW * VH;
      function hullArea(hl) {
        var a = 0;
        for (var hi = 0; hi < hl.length; hi++) { var j2 = (hi + 1) % hl.length; a += hl[hi][0] * hl[j2][1] - hl[j2][0] * hl[hi][1]; }
        return Math.abs(a) / 2;
      }
      var defs = svg.querySelector("defs") || svg.insertBefore(svgEl("defs"), svg.firstChild);
      var pid = svg.getAttribute("data-pp-ovid") || ("ppov" + (++overlaySeq));
      svg.setAttribute("data-pp-ovid", pid);
      var old2 = defs.querySelectorAll(".pp-ov-defs");
      for (var od = 0; od < old2.length; od++) defs.removeChild(old2[od]);
      var pat = svgEl("pattern", { "class": "pp-ov-defs", id: pid + "-hatch", width: 12, height: 12, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
      pat.appendChild(svgEl("line", { "class": "pp-ov-hatchline", x1: 0, y1: 0, x2: 0, y2: 12 }));
      defs.appendChild(pat);
      // 斜線は霧の部品の形そのものの上にだけ: 霧の部品の写しをマスクにして、斜線の面をその形で切り抜く
      // （写しは元の位置の座標変換ごと置き、塗りも線も白で少し太らせる。光の暈は除く — CSS の pp-ov-maskclone）。
      var mk = svgEl("mask", { "class": "pp-ov-defs", id: pid + "-mask", maskUnits: "userSpaceOnUse", x: 0, y: 0, width: VW, height: VH });
      var fogNodes = svg.querySelectorAll(".pp-ov-fog[" + KEY_ATTR + "]");
      var invS;
      try { invS = svg.getScreenCTM().inverse(); } catch (e5) { invS = null; }
      var nFog = 0;
      for (var fk = 0; fk < fogNodes.length; fk++) {
        var fn = fogNodes[fk];
        if (classList(fn).indexOf("pp-leaders") >= 0 || !fn.parentNode || !fn.parentNode.getScreenCTM) continue;
        var mm2 = null;
        try { mm2 = invS ? invS.multiply(fn.parentNode.getScreenCTM()) : null; } catch (e6) { mm2 = null; }
        var wrap = svgEl("g", { "class": "pp-ov-maskclone" });
        if (mm2) wrap.setAttribute("transform", "matrix(" + [mm2.a, mm2.b, mm2.c, mm2.d, mm2.e, mm2.f].map(function (v) { return n1(v * 1000) / 1000; }).join(" ") + ")");
        var cl2 = fn.cloneNode(true);
        cl2.removeAttribute(KEY_ATTR);
        cl2.removeAttribute("class");
        wrap.appendChild(cl2);
        mk.appendChild(wrap);
        nFog += 1;
      }
      // 範囲外の部品が絵の大半（斜線の面積が絵の 5 割超）なら斜線はやめ、霧（淡い灰色）だけで示す。
      var fogArea = 0;
      for (var fa = 0; fa < fogNodes.length; fa++) {
        var fb = partBox(stage, svg, fogNodes[fa].getAttribute(KEY_ATTR), scale);
        if (fb) fogArea += (fb.main.x2 - fb.main.x1) * (fb.main.y2 - fb.main.y1);
      }
      // 線だけの部品は形の写しだけでは斜線がほとんど見えないので、霧の部品ごとに形の凸包（少し太らせる）も
      // マスクに足す。扱った部品の凸包は黒で抜く（扱った部品の上に斜線を掛けない）。
      var hullSum = 0;
      for (var fh = 0; fh < fogNodes.length; fh++) {
        var fnh = fogNodes[fh];
        if (classList(fnh).indexOf("pp-leaders") >= 0) continue;
        var par = fnh.parentNode, nested = false;
        while (par && par !== svg) { if (classList(par).indexOf("pp-ov-fog") >= 0) { nested = true; break; } par = par.parentNode; }
        if (nested) continue;
        // 形ごとの凸包（部品全体の凸包だと、離れた形の間の何も無い所まで斜線になる）。
        var shapes = fnh.querySelectorAll(SHAPE_SEL);
        var shapeList = [];
        for (var sl0 = 0; sl0 < shapes.length; sl0++) shapeList.push(shapes[sl0]);
        if (fnh.matches && fnh.matches(SHAPE_SEL)) shapeList.push(fnh);
        for (var sl = 0; sl < shapeList.length && sl < 400; sl++) {
          var one = shapeList[sl];
          var fpts = shapePoints(svg, [{ querySelectorAll: function () { return [one]; } }]);
          if (fpts.length < 2) continue;
          var fhl = padHull(convexHull(fpts.length >= 3 ? fpts : fpts.concat([[fpts[0][0] + 0.5, fpts[0][1] + 0.5]])), 7);
          var fha = hullArea(fhl);
          if (fha > picArea * 0.3) continue;
          hullSum += fha;
          mk.appendChild(svgEl("polygon", { "class": "pp-ov-maskhull", points: hullPoints(fhl) }));
        }
      }
      for (var ck = 0; ck < st.covered.length; ck++) {
        var cpts0 = shapePoints(svg, nodesForKey(svg, st.covered[ck]));
        if (cpts0.length >= 3) mk.appendChild(svgEl("polygon", { "class": "pp-ov-maskcut", points: hullPoints(padHull(convexHull(cpts0), 10)) }));
      }
      // 面積は入れ子の部品を二重に数えない（いちばん外側の霧の部品の凸包の和）。
      if (nFog && Math.min(fogArea, hullSum) <= picArea * 0.5) {
        defs.appendChild(mk);
        sg.appendChild(svgEl("rect", { "class": "pp-ov-hatch", x: 0, y: 0, width: VW, height: VH, fill: "url(#" + pid + "-hatch)", mask: "url(#" + pid + "-mask)" }));
      }
      // 絵全体の広がり（扱った部品の縁取りが絵の大半を囲むかどうかの基準）。
      var allPts = [], allKeyed2 = svg.querySelectorAll("[" + KEY_ATTR + "]"), allNodes = [];
      for (var an = 0; an < allKeyed2.length; an++) if (str(allKeyed2[an].getAttribute(KEY_ATTR)).indexOf("overlay/") !== 0) allNodes.push(allKeyed2[an]);
      allPts = shapePoints(svg, allNodes);
      var drawArea = allPts.length >= 3 ? hullArea(convexHull(allPts)) : picArea;
      for (var cv2 = 0; cv2 < st.covered.length; cv2++) {
        var cpts = shapePoints(svg, nodesForKey(svg, st.covered[cv2]));
        var ch2 = cpts.length >= 3 ? padHull(convexHull(cpts), 10) : null;
        if (ch2 && hullArea(ch2) <= Math.min(picArea, drawArea) * 0.6) {
          sg.appendChild(svgEl("polygon", { "class": "pp-ov-coveredline", points: hullPoints(ch2) }));
        } else {
          // 縁取りの代わりに、扱った部品のラベルへ小さな札を付ける。
          var lbs = layer.querySelectorAll(".pp-lbl[" + KEY_ATTR + "]");
          for (var lb2 = 0; lb2 < lbs.length; lb2++) {
            if (!keyMatches(lbs[lb2].getAttribute(KEY_ATTR), st.covered[cv2])) continue;
            if (lbs[lb2].querySelector(".pp-ov-coveredtag")) break;
            var tagEl = el("span", "pp-ov-coveredtag", OVERLAY_TAG_LABELS.covered);
            lbs[lb2].insertBefore(tagEl, lbs[lb2].firstChild);
            break;
          }
        }
      }
      svg.appendChild(sg);
    }
    var g = svgEl("g", { "class": "pp-ov-geom" });
    svg.appendChild(g);
    var heads = [];
    // 他の部品の主な形（ピンの頭と針が隠さない）
    var partBoxes = [];
    var seenKeys = {};
    var allKeyed = svg.querySelectorAll("[" + KEY_ATTR + "]");
    for (var ak = 0; ak < allKeyed.length; ak++) {
      var kk0 = allKeyed[ak].getAttribute(KEY_ATTR);
      if (seenKeys[kk0] || kk0.indexOf("overlay/") === 0) continue;
      seenKeys[kk0] = true;
      var pbx = partBox(stage, svg, kk0, scale);
      if (pbx) for (var aj = 0; aj < pbx.all.length; aj++) partBoxes.push({ key: kk0, box: pbx.all[aj] });
    }
    function segHits(x1, y1, x2, y2, b) {
      for (var q = 1; q < 10; q++) {
        var qx = x1 + (x2 - x1) * q / 10, qy = y1 + (y2 - y1) * q / 10;
        if (qx > b.x1 && qx < b.x2 && qy > b.y1 && qy < b.y2) return true;
      }
      return false;
    }
    // ピン: 部品の形の外側の縁（線・輪なら線の上の 1 点）に刺し、頭は部品の外へ向ける。8 方向それぞれで
    // 「その向きにいちばん出っ張った形の点」を刺す点の候補にし、頭と針が他の部品の主な形・ラベル・他のピンに
    // 重ならない向きを選ぶ（上・右上を好む）。同じ部品に何本も刺すときは縁に沿って離れる。
    function anchorOf(nodes) {
      var inv;
      try { inv = svg.getScreenCTM().inverse(); } catch (e) { return null; }
      for (var i = 0; i < nodes.length; i++) {
        var a = nodes[i].getAttribute && nodes[i].getAttribute(ANCHOR_ATTR);
        if (!a) continue;
        var xy = a.split(",");
        var x = parseFloat(xy[0]), y = parseFloat(xy[1]);
        if (!isFinite(x) || !isFinite(y)) continue;
        try {
          var m = inv.multiply(nodes[i].getScreenCTM());
          return [m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f];
        } catch (e2) { return [x, y]; }
      }
      return null;
    }
    function placePin(it, pend, mb) {
      var tnodes = nodesForKey(svg, it.target);
      var anc = anchorOf(tnodes);
      // 描画関数が代表点（山の頂点・棒の先端・領域の中心など）を書いていれば、そこに刺す。
      // 代表点が他のピンの刺す点と近い（頭の直径の 2 倍以内）ときは、部品の輪郭に沿って離れた点へずらす。
      if (anc) {
        var tooClose = false;
        for (var hc = 0; hc < heads.length; hc++) {
          if (Math.sqrt(Math.pow(heads[hc][2] - anc[0], 2) + Math.pow(heads[hc][3] - anc[1], 2)) < 70) tooClose = true;
        }
        if (tooClose) {
          var outline = shapePoints(svg, tnodes), bestA = null, bestD = Infinity;
          for (var ol2 = 0; ol2 < outline.length; ol2++) {
            var far = true;
            for (var hc2 = 0; hc2 < heads.length; hc2++) {
              if (Math.sqrt(Math.pow(heads[hc2][2] - outline[ol2][0], 2) + Math.pow(heads[hc2][3] - outline[ol2][1], 2)) < 70) { far = false; break; }
            }
            if (!far) continue;
            var dA = Math.pow(outline[ol2][0] - anc[0], 2) + Math.pow(outline[ol2][1] - anc[1], 2);
            if (dA < bestD) { bestD = dA; bestA = outline[ol2]; }
          }
          if (bestA) anc = bestA;
        }
      }
      // 代表点の無い部品は、輪郭の出っ張りではなく、見える形の重心にいちばん近い輪郭上の点に刺す
      // （箱の角のような意味の無い位置を避ける）。
      if (!anc) {
        var opts = shapePoints(svg, tnodes);
        if (opts.length) {
          var gx = 0, gy = 0;
          for (var gq = 0; gq < opts.length; gq++) { gx += opts[gq][0]; gy += opts[gq][1]; }
          gx /= opts.length; gy /= opts.length;
          var cbest = null, cd = Infinity;
          for (var gq2 = 0; gq2 < opts.length; gq2++) {
            var near2 = false;
            for (var hc3 = 0; hc3 < heads.length; hc3++) {
              if (Math.sqrt(Math.pow(heads[hc3][2] - opts[gq2][0], 2) + Math.pow(heads[hc3][3] - opts[gq2][1], 2)) < 60) { near2 = true; break; }
            }
            var dg = Math.pow(opts[gq2][0] - gx, 2) + Math.pow(opts[gq2][1] - gy, 2) + (near2 ? 1e7 : 0);
            if (dg < cd) { cd = dg; cbest = opts[gq2]; }
          }
          anc = cbest;
        }
      }
      // 刺す点が部品の見える形（塗りか線）の上に無ければ、最も近い形の上の点へ寄せる（何も無い余白に刺さない）。
      if (anc && !onVisibleShape(svg, tnodes, anc[0], anc[1])) {
        var outl = shapePoints(svg, tnodes), nb = null, nd = Infinity;
        for (var oq2 = 0; oq2 < outl.length; oq2++) {
          var dq2 = Math.pow(outl[oq2][0] - anc[0], 2) + Math.pow(outl[oq2][1] - anc[1], 2);
          if (dq2 < nd) { nd = dq2; nb = outl[oq2]; }
        }
        if (nb) anc = nb;
      }
      var pts = anc ? [anc] : shapePoints(svg, tnodes);
      var dirs = [-60, -120, -20, -160, -90, 20, 160, 90];
      var best = null, bestS = Infinity;
      for (var di = 0; di < dirs.length; di++) {
        var da = dirs[di] * Math.PI / 180, ux = Math.cos(da), uy = Math.sin(da);
        var ex, ey;
        if (pts.length) {
          var bd = -Infinity;
          for (var pi = 0; pi < pts.length; pi++) {
            var dv = pts[pi][0] * ux + pts[pi][1] * uy;
            if (dv > bd) { bd = dv; ex = pts[pi][0]; ey = pts[pi][1]; }
          }
        } else {
          var mcx = (mb.x1 + mb.x2) / 2, mcy = (mb.y1 + mb.y2) / 2;
          ex = mcx + ux * (mb.x2 - mb.x1) / 2; ey = mcy + uy * (mb.y2 - mb.y1) / 2;
        }
        var hx0 = Math.max(20, Math.min(VW - 20, ex + ux * 46)), hy0 = Math.max(18, Math.min(VH - 18, ey + uy * 46));
        var hb = { x1: hx0 - 19, y1: hy0 - 19, x2: hx0 + 19, y2: hy0 + 19 };
        var sc = di * 25;
        for (var oi = 0; oi < occupied.length; oi++) sc += overlap(hb, occupied[oi]) * 14;
        for (var bi = 0; bi < partBoxes.length; bi++) {
          var pbb = partBoxes[bi];
          if (keyMatches(pbb.key, it.target)) continue;
          var ar = Math.max(1, (pbb.box.x2 - pbb.box.x1) * (pbb.box.y2 - pbb.box.y1));
          // 小さな部品（目のアイコン・球）を隠すのは大きな背景を隠すより悪い。
          var wgt = ar < 20000 ? 6 : ar < 80000 ? 2 : 0.4;
          sc += overlap(hb, pbb.box) * wgt;
          if (ar < 80000 && segHits(ex, ey, hx0, hy0, pbb.box)) sc += 2500;
        }
        for (var hh = 0; hh < heads.length; hh++) {
          var dd = Math.sqrt(Math.pow(heads[hh][0] - hx0, 2) + Math.pow(heads[hh][1] - hy0, 2));
          if (dd < 48) sc += (48 - dd) * 500;
          var da2 = Math.sqrt(Math.pow(heads[hh][2] - ex, 2) + Math.pow(heads[hh][3] - ey, 2));
          if (da2 < 20) sc += (20 - da2) * 200;
          // 同じ向きのピンが近くに並ぶと針が 1 本の線に重なって見える（同心の輪など）。向きを散らす。
          if (heads[hh][4] === di && da2 < 220) sc += 3000;
          // 他のピンの針や頭を横切らない。
          if (segHits(ex, ey, hx0, hy0, { x1: heads[hh][0] - 19, y1: heads[hh][1] - 19, x2: heads[hh][0] + 19, y2: heads[hh][1] + 19 })) sc += 3000;
        }
        if (sc < bestS) { bestS = sc; best = [ex, ey, hx0, hy0, di]; }
      }
      drawPin(it, pend, best[0], best[1], best[2], best[3], best[4]);
    }
    function drawPin(it, pend, ax, ay, hx, hy, di) {
      heads.push([hx, hy, ax, ay, di]);
      var pg = svgEl("g", { "class": "pp-ov-pin pp-ov-" + it.tag });
      keyed(pg, "overlay/" + it.index);
      pg.setAttribute(LINK_ATTR, it.target);
      pg.appendChild(svgEl("ellipse", { "class": "pp-ov-pinshadow", cx: n1(ax + 3), cy: n1(ay + 2), rx: 9, ry: 3.5 }));
      pg.appendChild(svgEl("line", { "class": "pp-ov-needle", x1: n1(ax), y1: n1(ay), x2: n1(hx), y2: n1(hy) }));
      pg.appendChild(svgEl("circle", { "class": "pp-ov-pinhole", cx: n1(ax), cy: n1(ay), r: 3.5 }));
      pg.appendChild(svgEl("circle", { "class": "pp-ov-headshadow", cx: n1(hx + 3), cy: n1(hy + 4), r: 17 }));
      pg.appendChild(svgEl("circle", { "class": "pp-ov-head", cx: n1(hx), cy: n1(hy), r: 17 }));
      pg.appendChild(svgEl("circle", { "class": "pp-ov-headshine", cx: n1(hx - 5), cy: n1(hy - 6), r: 5 }));
      g.appendChild(pg);
      var nl = el("div", "pp-ov-pinnum", String(pend.num));
      keyed(nl, "overlay/" + it.index);
      nl.setAttribute(LINK_ATTR, it.target);
      nl.style.left = cssPct(hx / VW * 100);
      nl.style.top = cssPct(hy / VH * 100);
      layer.appendChild(nl);
      occupied.push({ x1: hx - 20, y1: hy - 20, x2: hx + 20, y2: hy + 20 });
    }
    for (var p = 0; p < st.pending.length; p++) {
      var pend = st.pending[p], it = pend.item;
      if (pend.edge) continue;
      var pb = partBox(stage, svg, it.target, scale);
      if (!pb) {
        // 測れない: 札だけ列に戻す（pins の札は列に在る）
        if (st.kind === "scope") appendSideCard(body, overlayCard(it, 0, "scope"));
        continue;
      }
      var mb = pb.main;
      var ax = (mb.x1 + mb.x2) / 2, ay = (mb.y1 + mb.y2) / 2;
      if (st.kind === "pins") {
        placePin(it, pend, mb);
        continue;
      }
      if (st.kind === "pins") {
        // ピン: 部品の中ほどに刺さり、頭は右上（他のピンの頭と重なれば左上へ）。
        // 同じ所を指すピンが続くときは、刺す点を少しずつずらす（針が重ならない）。
        for (var sa = 0; sa < heads.length; sa++) {
          if (Math.abs(heads[sa][2] - ax) < 14 && Math.abs(heads[sa][3] - ay) < 14) { ax += 14; ay += 6; }
        }
        // 頭の置き場: 刺す点のまわりの 8 方向から、既存のラベル・他のピンの頭と重ならず、頭どうしが
        // 離れる向きを選ぶ（右上を好む）。
        var dirs = [-55, -125, -20, -160, -90, 25, 155, 90];
        var hx = ax + 26, hy = ay - 40, bestH = Infinity;
        for (var oq = 0; oq < dirs.length; oq++) {
          var da = dirs[oq] * Math.PI / 180, rr = 50;
          var cxh = Math.max(20, Math.min(VW - 20, ax + Math.cos(da) * rr)), cyh = Math.max(18, Math.min(VH - 18, ay + Math.sin(da) * rr));
          var hb = { x1: cxh - 19, y1: cyh - 19, x2: cxh + 19, y2: cyh + 19 };
          var hs = oq * 40;
          for (var ho = 0; ho < occupied.length; ho++) hs += overlap(hb, occupied[ho]) * 3;
          for (var hh = 0; hh < heads.length; hh++) {
            var dd = Math.sqrt(Math.pow(heads[hh][0] - cxh, 2) + Math.pow(heads[hh][1] - cyh, 2));
            if (dd < 46) hs += (46 - dd) * 400;
          }
          if (hs < bestH) { bestH = hs; hx = cxh; hy = cyh; }
        }
        heads.push([hx, hy, ax, ay]);
        var pg = svgEl("g", { "class": "pp-ov-pin pp-ov-" + it.tag });
        keyed(pg, "overlay/" + it.index);
        pg.setAttribute(LINK_ATTR, it.target);
        pg.appendChild(svgEl("ellipse", { "class": "pp-ov-pinshadow", cx: n1(ax + 3), cy: n1(ay + 2), rx: 9, ry: 3.5 }));
        pg.appendChild(svgEl("line", { "class": "pp-ov-needle", x1: n1(ax), y1: n1(ay), x2: n1(hx), y2: n1(hy) }));
        pg.appendChild(svgEl("circle", { "class": "pp-ov-pinhole", cx: n1(ax), cy: n1(ay), r: 3 }));
        pg.appendChild(svgEl("circle", { "class": "pp-ov-headshadow", cx: n1(hx + 3), cy: n1(hy + 4), r: 17 }));
        pg.appendChild(svgEl("circle", { "class": "pp-ov-head", cx: n1(hx), cy: n1(hy), r: 17 }));
        pg.appendChild(svgEl("circle", { "class": "pp-ov-headshine", cx: n1(hx - 5), cy: n1(hy - 6), r: 5 }));
        g.appendChild(pg);
        var nl = el("div", "pp-ov-pinnum", String(pend.num));
        keyed(nl, "overlay/" + it.index);
        nl.setAttribute(LINK_ATTR, it.target);
        nl.style.left = cssPct(hx / VW * 100);
        nl.style.top = cssPct(hy / VH * 100);
        layer.appendChild(nl);
        occupied.push({ x1: hx - 20, y1: hy - 20, x2: hx + 20, y2: hy + 20 });
      } else {
        // scope の outside: 部品の近くに破線の札と引き出し線。置き場所は既存のラベル・他の札と重ならない所。
        var card = overlayCard(it, 0, "scope");
        setClass(card, "pp-ov-floating", true);
        layer.appendChild(card);
        var cr = card.getBoundingClientRect();
        var cw = cr.width * scale, ch = cr.height * scale;
        // 近さは部品の主な形（いちばん大きな塊）で測る（同じキーが離れた 2 か所にあっても、片方の近くに置く）。
        var bx = mb, gap = 24;
        var cands = [
          [bx.x2 + gap, (bx.y1 + bx.y2) / 2 - ch / 2], [bx.x1 - gap - cw, (bx.y1 + bx.y2) / 2 - ch / 2],
          [(bx.x1 + bx.x2) / 2 - cw / 2, bx.y1 - gap - ch], [(bx.x1 + bx.x2) / 2 - cw / 2, bx.y2 + gap],
          [bx.x2 - cw * 0.3, bx.y1 - ch * 0.6], [VW - cw - 6, 6], [VW - cw - 6, VH - ch - 6], [6, VH - ch - 6]
        ];
        var bestI = 0, bestS = Infinity;
        for (var ci = 0; ci < cands.length; ci++) {
          var cx0 = Math.max(4, Math.min(VW - cw - 4, cands[ci][0])), cy0 = Math.max(4, Math.min(VH - ch - 4, cands[ci][1]));
          cands[ci] = [cx0, cy0];
          var cb = { x1: cx0, y1: cy0, x2: cx0 + cw, y2: cy0 + ch };
          var sc = ci * 30;
          for (var oi = 0; oi < occupied.length; oi++) sc += overlap(cb, occupied[oi]) * 10;
          sc += overlap(cb, bx) * 2;
          if (content) sc += overlap(cb, content) * 0.3;
          if (sc < bestS) { bestS = sc; bestI = ci; }
        }
        // 他のラベルと重ならない場所が無ければ、絵の上に浮かべず札の列へ回す。
        var cbBest = { x1: cands[bestI][0], y1: cands[bestI][1], x2: cands[bestI][0] + cw, y2: cands[bestI][1] + ch };
        var hitLbl = 0;
        for (var ol = 0; ol < labelBoxes.length; ol++) hitLbl += overlap(cbBest, labelBoxes[ol]);
        if (hitLbl > 0) {
          card.parentNode.removeChild(card);
          setClass(card, "pp-ov-floating", false);
          card.style.left = ""; card.style.top = "";
          appendSideCard(body, card);
          continue;
        }
        var fx = cands[bestI][0], fy = cands[bestI][1];
        card.style.left = cssPct(fx / VW * 100);
        card.style.top = cssPct(fy / VH * 100);
        occupied.push({ x1: fx, y1: fy, x2: fx + cw, y2: fy + ch });
        var lx = Math.max(fx, Math.min(fx + cw, ax)), ly = Math.max(fy, Math.min(fy + ch, ay));
        var lg = svgEl("g", { "class": "pp-ov-leadg" });
        keyed(lg, "overlay/" + it.index);
        lg.setAttribute(LINK_ATTR, it.target);
        lg.appendChild(svgEl("line", { "class": "pp-ov-lead", x1: n1(ax), y1: n1(ay), x2: n1(lx), y2: n1(ly) }));
        lg.appendChild(svgEl("circle", { "class": "pp-ov-leaddot", cx: n1(ax), cy: n1(ay), r: 5 }));
        g.appendChild(lg);
      }
    }
    fitOverlayCards(body);
    // 刺す部品の無い札: 絵の縁（札にいちばん近い端）に白抜きのピンを置く。
    for (var pe = 0; pe < st.pending.length; pe++) {
      if (!st.pending[pe].edge) continue;
      var eit = st.pending[pe].item;
      var ecard = body.querySelector(".pp-ov-cards [" + KEY_ATTR + "=\"overlay/" + eit.index + "\"]");
      var srr = svg.getBoundingClientRect();
      if (!ecard || !srr.width) continue;
      var ecr = ecard.getBoundingClientRect();
      var ecx = (ecr.left + ecr.width / 2 - srr.left) * scale, ecy = (ecr.top + ecr.height / 2 - srr.top) * scale;
      var ehx, ehy;
      if (ecr.left >= srr.right - 4) { ehx = VW - 22; ehy = Math.max(22, Math.min(VH - 22, ecy)); }
      else if (ecr.top >= srr.bottom - 4) { ehy = VH - 22; ehx = Math.max(22, Math.min(VW - 22, ecx)); }
      else { ehx = VW - 22; ehy = Math.max(22, Math.min(VH - 22, ecy)); }
      // 部品・他のピンの頭に重ならない所へ、縁に沿ってずらす。
      var offs = [0, 34, -34, 68, -68, 102, -102, 136, -136, 170, -170];
      var bestE = null, bestES = Infinity;
      for (var eo = 0; eo < offs.length; eo++) {
        var tx = ehx, ty = ehy;
        if (ehx === VW - 22) ty = ehy + offs[eo]; else tx = ehx + offs[eo];
        if (tx < 20 || tx > VW - 20 || ty < 20 || ty > VH - 20) continue;
        var eb = { x1: tx - 17, y1: ty - 17, x2: tx + 17, y2: ty + 17 };
        var es = Math.abs(offs[eo]) * 2;
        for (var ep = 0; ep < partBoxes.length; ep++) es += overlap(eb, partBoxes[ep].box) * 3;
        for (var eq = 0; eq < occupied.length; eq++) es += overlap(eb, occupied[eq]) * 6;
        for (var eh = 0; eh < heads.length; eh++) {
          if (Math.abs(heads[eh][0] - tx) < 40 && Math.abs(heads[eh][1] - ty) < 40) es += 5000;
        }
        if (es < bestES) { bestES = es; bestE = [tx, ty]; }
      }
      if (bestE) { ehx = bestE[0]; ehy = bestE[1]; }
      heads.push([ehx, ehy, ehx, ehy, -1]);
      var epg = svgEl("g", { "class": "pp-ov-pin pp-ov-edgepin pp-ov-" + eit.tag });
      keyed(epg, "overlay/" + eit.index);
      epg.appendChild(svgEl("circle", { "class": "pp-ov-head", cx: n1(ehx), cy: n1(ehy), r: 15 }));
      g.appendChild(epg);
      var enl = el("div", "pp-ov-pinnum pp-ov-edgenum", String(st.pending[pe].num));
      keyed(enl, "overlay/" + eit.index);
      enl.style.left = cssPct(ehx / VW * 100);
      enl.style.top = cssPct(ehy / VH * 100);
      layer.appendChild(enl);
      occupied.push({ x1: ehx - 18, y1: ehy - 18, x2: ehx + 18, y2: ehy + 18 });
    }
    drawCardGuides(body);
    return true;
  }

  // 札の列が絵の高さを超えないよう、字を段階的に縮める（下限 = 0.8 倍）。それでも入らなければ line を省いて
  // label だけにする。札は切らない（「…」にしない）。
  function fitOverlayCards(body) {
    var side = body.querySelector(".pp-ov-cards");
    var stage = body.querySelector(".pp-pic-stage");
    if (!side || !stage) return;
    var row = body.querySelector(".pp-ov-row");
    if (row && row.style) { /* 横並びのときだけ（狭い幅で下に回るときは高さを気にしない） */ }
    var cs = root.getComputedStyle ? root.getComputedStyle(row || side) : null;
    if (cs && cs.flexDirection === "column") return;
    setClass(side, "pp-ov-noline", false);
    var levels = [1, 0.93, 0.86, 0.8];
    for (var lv = 0; lv < levels.length; lv++) {
      side.style.setProperty("--pp-ov-scale", String(levels[lv]));
      if (side.scrollHeight <= stage.offsetHeight + 2) return;
    }
    setClass(side, "pp-ov-noline", true);
  }

  // 札の列の札から、対応するピン（番号）へ細い案内線を引く（同じ色・絵の枠をまたいでよい）。
  function drawCardGuides(body) {
    var row = body.querySelector(".pp-ov-row");
    if (!row) return;
    var old = row.querySelector(":scope > svg.pp-ov-guides");
    if (old) row.removeChild(old);
    var cards = row.querySelectorAll(".pp-ov-cards .pp-ov-pincard");
    if (!cards.length) return;
    // 札の列が絵の下に回る狭い幅（列が縦並び）では案内線を引かない（絵を斜めに横切るため）。番号の対応だけで示す。
    var rcs = root.getComputedStyle ? root.getComputedStyle(row) : null;
    if (rcs && rcs.flexDirection === "column") return;
    var rr = row.getBoundingClientRect();
    if (!rr.width) return;
    var k = row.offsetWidth / rr.width;
    var gsvg = svgEl("svg", { "class": "pp-ov-guides", width: row.offsetWidth, height: row.offsetHeight, viewBox: "0 0 " + row.offsetWidth + " " + row.offsetHeight, "aria-hidden": "true" });
    var n = 0;
    for (var i = 0; i < cards.length; i++) {
      var key = cards[i].getAttribute(KEY_ATTR);
      var num = null;
      var nums = row.querySelectorAll(".pp-ov-pinnum[" + KEY_ATTR + "]");
      for (var j = 0; j < nums.length; j++) if (nums[j].getAttribute(KEY_ATTR) === key) num = nums[j];
      if (!num) continue;
      var cr = cards[i].getBoundingClientRect(), nr = num.getBoundingClientRect();
      var x1 = (cr.left - rr.left) * k, y1 = (cr.top + cr.height / 2 - rr.top) * k;
      var x2 = (nr.left + nr.width / 2 - rr.left) * k, y2 = (nr.top + nr.height / 2 - rr.top) * k;
      var lg = svgEl("g", { "class": "pp-ov-guide" });
      keyed(lg, key);
      lg.appendChild(svgEl("path", { d: "M" + n1(x1) + " " + n1(y1) + " C" + n1(x1 - 40) + " " + n1(y1) + " " + n1(x2 + 40) + " " + n1(y2) + " " + n1(x2 + 16) + " " + n1(y2) }));
      gsvg.appendChild(lg);
      n += 1;
    }
    if (n) row.appendChild(gsvg);
  }

  function appendSideCard(body, card) {
    var side = body.querySelector(".pp-ov-cards");
    if (!side) {
      var row = body.querySelector(".pp-ov-row");
      if (!row) return;
      side = el("div", "pp-ov-cards pp-ov-laid");
      row.appendChild(side);
    }
    // 配置のときに足した札（置き直しで必ず外す。外さないと置き直すたびに同じ札が増える）。
    setClass(card, "pp-ov-laid", true);
    side.appendChild(card);
  }

  // 文書に付いた図の札をまとめて置く（render の最後に呼ぶ。測れなければ ResizeObserver か再試行が後で置く）。
  // relayout = 真なら、置き終えた札・ピンを外して今の大きさで置き直す（舞台が図の幅を変えたあとなど）。
  function layoutOverlays(scope, relayout) {
    if (!scope || !scope.querySelectorAll) return;
    var list = scope.querySelectorAll(".pp-ov");
    for (var i = 0; i < list.length; i++) {
      var st = list[i]._ppOverlay;
      if (relayout && st && st.done && overlayNeedsLayout(st)) {
        var old = list[i].querySelectorAll(".pp-ov-geom, .pp-ov-pinnum, .pp-ov-floating, .pp-ov-scopeg, .pp-ov-laid, svg.pp-ov-guides, .pp-ov-coveredtag");
        for (var j = 0; j < old.length; j++) if (old[j].parentNode) old[j].parentNode.removeChild(old[j]);
        st.done = false;
      }
      layoutOverlay(list[i]);
    }
  }

  // ---------------------------------------------------------------------------
  // 図 1 枚
  // ---------------------------------------------------------------------------

  function specOf(plate) {
    if (isObj(plate.plate_spec)) return plate.plate_spec;
    if (isObj(plate.spec)) return plate.spec;
    return null;
  }

  function sortedPlates(plates) {
    var list = [];
    var src = arr(plates);
    for (var i = 0; i < src.length; i++) {
      if (isObj(src[i])) list.push({ plate: src[i], pos: i });
    }
    list.sort(function (a, b) {
      var oa = Number(a.plate.order), ob = Number(b.plate.order);
      oa = isFinite(oa) ? oa : 0;
      ob = isFinite(ob) ? ob : 0;
      return oa !== ob ? oa - ob : a.pos - b.pos;
    });
    var out = [];
    for (var j = 0; j < list.length; j++) out.push(list[j].plate);
    return out;
  }

  function labelFor(plate, opt) {
    var labels = opt.labels;
    if (!labels) return "";
    if (typeof labels === "function") {
      try { return str(labels(plate)); } catch (e) { return ""; }
    }
    if (isObj(labels)) return str(labels[str(plate.plate_id)]);
    return str(plate.label);
  }

  function renderSources(plate, opt) {
    var sources = arr(plate.sources);
    var titles = [];
    var eqLabels = [];
    var quotes = [];
    for (var i = 0; i < sources.length; i++) {
      var s = sources[i];
      if (!isObj(s)) continue;
      if (s.section_title && titles.indexOf(s.section_title) < 0) titles.push(str(s.section_title));
      var labels = arr(s.equation_labels);
      for (var j = 0; j < labels.length; j++) {
        if (labels[j] && eqLabels.indexOf(str(labels[j])) < 0) eqLabels.push(str(labels[j]));
      }
      if (s.evidence_quote) quotes.push(str(s.evidence_quote));
    }
    var wrap = el("div", "pp-sources");
    // 節名に入った $…$ は数式として描く（生の LaTeX を出さない）。
    if (titles.length) wrap.appendChild(rich("p", "pp-src", "論文の節：" + titles.join(" ／ ")));
    if (opt.showSources) {
      if (eqLabels.length) {
        var eqText = [];
        for (var k = 0; k < eqLabels.length; k++) eqText.push("式 (" + eqLabels[k] + ")");
        wrap.appendChild(el("p", "pp-src", eqText.join("、")));
      }
      for (var q = 0; q < quotes.length; q++) {
        wrap.appendChild(rich("blockquote", "pp-quote", quotes[q]));
      }
    }
    return wrap.childNodes.length ? wrap : null;
  }

  // 図 1 枚の要素を作る。仕様が壊れている・型が未知なら null（例外を外に出さない）。
  function buildPlate(plate, opt, figNo) {
    try {
      var type = str(plate.plate_type);
      var renderer = Object.prototype.hasOwnProperty.call(RENDERERS, type) ? RENDERERS[type] : null;
      var spec = specOf(plate);
      if (!renderer || !spec) return null;
      // 表示の段組み（舞台の 16:9 で「wide」= 2 段の絵を横に並べる）。描画関数は plate._pp_layout で読む。
      if (opt && opt.layout === "wide" && isPictureType(type)) {
        var wide = {};
        for (var pk in plate) if (Object.prototype.hasOwnProperty.call(plate, pk)) wide[pk] = plate[pk];
        wide._pp_layout = "wide";
        plate = wide;
      }
      var body = renderer(spec, plate);
      if (!body) return null;
      // 絵に重ねる札（overlay）。絵の型の図でだけ。描いた図そのものは変えず、後処理で重ねる。
      if (isPictureType(type)) body = attachOverlay(body, plate);

      var section = el("section", "pp-plate pp-type-" + type);
      section.setAttribute("data-plate-id", str(plate.plate_id));
      if (plate.title) section.setAttribute("aria-label", texToPlain(plate.title));

      var head = el("div", "pp-plate-head");
      // 構成の中の役割（「ことば」「しくみ」…）を題の上の札に。
      if (plate.section_label) head.appendChild(el("span", "pp-section pp-section-" + str(plate.section), str(plate.section_label)));
      var label = labelFor(plate, opt);
      var meta = el("div", "pp-plate-meta");
      if (figNo) meta.appendChild(el("span", "pp-fig-no", "図 " + figNo));
      if (label) meta.appendChild(el("span", "pp-label", label));
      if (plate.reconstructed) {
        var noticeText = str(plate.reconstructed_notice || opt.reconstructedNotice);
        if (noticeText) meta.appendChild(el("span", "pp-reconstructed", noticeText));
      }
      if (meta.childNodes.length) head.appendChild(meta);
      head.appendChild(rich("h3", "pp-title", plate.title));
      // 承認前の図に添える事実文（文言はサーバの unreviewed_notice を素通し。焼き込まない）。
      if (plate.unreviewed_notice) head.appendChild(el("p", "pp-unreviewed", str(plate.unreviewed_notice)));
      section.appendChild(head);

      var board = el("div", "pp-board");
      board.appendChild(body);
      section.appendChild(board);

      // 一般的な説明（論文に書かれていないこと）は、図の下の別の地色の帯に分けて出す。
      if (plate.general_note) {
        var gn = el("div", "pp-general");
        if (plate.general_note_label) gn.appendChild(el("span", "pp-general-label", str(plate.general_note_label)));
        gn.appendChild(rich("p", "pp-general-text", plate.general_note));
        section.appendChild(gn);
      }
      if (plate.caption) section.appendChild(rich("p", "pp-caption", plate.caption));
      var sources = renderSources(plate, opt);
      if (sources) section.appendChild(sources);
      var notes = arr(plate.notes);
      if (notes.length) {
        var ul = el("ul", "pp-notes");
        for (var i = 0; i < notes.length; i++) {
          if (notes[i]) ul.appendChild(rich("li", "pp-note", notes[i]));
        }
        if (ul.childNodes.length) section.appendChild(ul);
      }
      return section;
    } catch (e) {
      return null;
    }
  }

  function usedRoles(plates) {
    var seen = {};
    function walk(v, depth) {
      if (depth > 8 || v == null) return;
      if (v instanceof Array) { for (var i = 0; i < v.length; i++) walk(v[i], depth + 1); return; }
      if (typeof v !== "object") return;
      if (typeof v.role === "string") seen[v.role] = true;
      for (var k in v) {
        if (Object.prototype.hasOwnProperty.call(v, k) && k !== "role") walk(v[k], depth + 1);
      }
    }
    for (var i = 0; i < plates.length; i++) {
      // 絵の型は図の左上に自分の凡例を持つので、全体の凡例には数えない。
      if (isPictureType(str(plates[i].plate_type))) continue;
      walk(specOf(plates[i]), 0);
    }
    return seen;
  }

  // 役割の凡例（ラベルが空の neutral は出さない）。使われている役割だけ。
  function buildLegend(plates) {
    var seen = usedRoles(plates);
    var legend = el("ul", "pp-legend");
    legend.setAttribute("aria-label", "色の意味");
    for (var i = 0; i < ROLES.length; i++) {
      var r = ROLES[i];
      if (!seen[r] || !ROLE_LABELS[r]) continue;
      var li = el("li", "pp-legend-item");
      var dot = el("span", "pp-legend-dot pp-role-" + r);
      dot.setAttribute("aria-hidden", "true");
      li.appendChild(dot);
      li.appendChild(el("span", "", ROLE_LABELS[r]));
      legend.appendChild(li);
    }
    return legend.childNodes.length ? legend : null;
  }

  function figureNumbers(list) {
    // 「一枚で」（glance）と前提（premises）には番号を付けない。他は並びの順に 1 から。
    var nums = [];
    var n = 0;
    for (var i = 0; i < list.length; i++) {
      var t = str(list[i].plate_type);
      if (t === "glance" || t === "premises") nums.push(0);
      else { n += 1; nums.push(n); }
    }
    return nums;
  }

  function buildAll(plates, opt) {
    var list = sortedPlates(plates);
    var nums = figureNumbers(list);
    var out = [];
    for (var i = 0; i < list.length; i++) {
      var node = buildPlate(list[i], opt, nums[i]);
      if (node) out.push({ plate: list[i], node: node });
    }
    return out;
  }

  /**
   * 図を並びの順に縦に描く。container の中身は置き換える。
   * options: { showSources?: bool, labels?: true | {plate_id: label} | function(plate),
   *            reconstructedNotice?: string, legend?: bool（既定 true） }
   * 戻り値: 描いた各図の要素（data-plate-id 付き）の配列。描けなかった図は含まない。
   */
  function render(container, plates, options) {
    if (!doc || !container) return [];
    var opt = isObj(options) ? options : {};
    while (container.firstChild) container.removeChild(container.firstChild);
    var built;
    try {
      built = buildAll(plates, opt);
    } catch (e) {
      built = [];
    }
    if (!built.length) return [];
    var wrap = el("div", "pp-plates");
    if (opt.legend !== false) {
      var legend = buildLegend(built.map(function (b) { return b.plate; }));
      if (legend) wrap.appendChild(legend);
    }
    var nodes = [];
    for (var i = 0; i < built.length; i++) {
      wrap.appendChild(built[i].node);
      nodes.push(built[i].node);
    }
    container.appendChild(wrap);
    layoutOverlays(wrap);
    return nodes;
  }

  // 図 1 枚を、図解の枠（題・出所・照合・番号）なしで描く（部品ライブラリの呼び出し口・設計書 §20）。
  // pic = {plate_type, spec, overlay?, title?, general_note?, schematic_notice?}。options = {layout: "wide"|undefined,
  // theme: "light"|"dark"|undefined, legend: 真偽（既定 真）, notice: 真偽（既定 真 = 模式図の注記。文言は
  // pic.schematic_notice か options.noticeText — サーバの値を渡す）}。
  // 札（overlay）は絵の型でだけ重なる。戻り値は描いた要素（描けなければ null）。
  function renderPicture(container, pic, options) {
    if (!doc || !container || !isObj(pic)) return null;
    var opt = isObj(options) ? options : {};
    while (container.firstChild) container.removeChild(container.firstChild);
    var type = str(pic.plate_type);
    var renderer = Object.prototype.hasOwnProperty.call(RENDERERS, type) ? RENDERERS[type] : null;
    var spec = isObj(pic.spec) ? pic.spec : (isObj(pic.plate_spec) ? pic.plate_spec : null);
    if (!renderer || !spec) return null;
    var plate = { plate_type: type, plate_spec: spec };
    if (pic.overlay) plate.overlay = pic.overlay;
    if (pic.title) plate.title = pic.title;
    // 模式図の注記の文言は呼び出し側（目録などサーバの値）から受け取る（JS に焼き込まない）。
    var noticeText = str(pic.schematic_notice || opt.noticeText);
    if (isPictureType(type) && opt.notice !== false && noticeText) plate.schematic_notice = noticeText;
    if (opt.layout === "wide" && isPictureType(type)) plate._pp_layout = "wide";
    var body;
    try { body = renderer(spec, plate); } catch (e) { body = null; }
    if (!body) return null;
    if (isPictureType(type)) body = attachOverlay(body, plate);
    if (opt.legend === false) {
      var lg = body.querySelector ? body.querySelector(".pp-pic-legend") : null;
      if (lg && lg.parentNode) lg.parentNode.removeChild(lg);
    }
    var wrap = el("div", "pp-plates pp-picture-only" + (opt.theme === "dark" ? " pp-theme-dark" : ""));
    var section = el("section", "pp-plate pp-type-" + type);
    if (plate.title) section.setAttribute("aria-label", texToPlain(plate.title));
    var board = el("div", "pp-board");
    board.appendChild(body);
    section.appendChild(board);
    if (pic.general_note) {
      var gn = el("div", "pp-general");
      gn.appendChild(rich("p", "pp-general-text", pic.general_note));
      section.appendChild(gn);
    }
    wrap.appendChild(section);
    container.appendChild(wrap);
    layoutOverlays(wrap);
    return wrap;
  }

  // その仕様で描かれる部品キーの配列（描いた要素の data-pp-key を出現順に集める。札のキーは含めない）。
  function describeKeys(plateType, spec) {
    var type = str(plateType);
    var renderer = Object.prototype.hasOwnProperty.call(RENDERERS, type) ? RENDERERS[type] : null;
    if (!doc || !renderer || !isObj(spec)) return [];
    var body;
    try { body = renderer(spec, { plate_type: type, plate_spec: spec }); } catch (e) { body = null; }
    if (!body || !body.querySelectorAll) return [];
    var out = [], seen = {};
    var nodes = body.querySelectorAll("[" + KEY_ATTR + "]");
    for (var i = 0; i < nodes.length; i++) {
      var k = nodes[i].getAttribute(KEY_ATTR);
      if (!k || seen[k] || k.indexOf("overlay/") === 0) continue;
      seen[k] = true;
      out.push(k);
    }
    return out;
  }

  // ---------------------------------------------------------------------------
  // 再生の状態（DOM に依存しない）
  // ---------------------------------------------------------------------------

  function fallbackMs(text, language) {
    text = str(text);
    if (language === "en") {
      var trimmed = text.replace(/^\s+|\s+$/g, "");
      var words = trimmed ? trimmed.split(/\s+/).length : 0;
      return Math.max(TIMER_MIN_MS, words * TIMER_MS_PER_WORD);
    }
    return Math.max(TIMER_MIN_MS, text.length * TIMER_MS_PER_CHAR);
  }

  /* o.count, o.textOf(i), o.languageOf(i), o.hasAudio(i), o.render(state), o.clock{now,setTimeout,
     clearTimeout,setInterval,clearInterval}, o.audio{start(i) -> promise|undefined, resume(), pause(), stop()} */
  function createController(o) {
    var clock = o.clock;
    var last = o.count - 1;
    var st = { index: 0, playing: false, mode: null, done: false, progress: 0, noAudio: false };
    var token = 0, advanceH = null, tickH = null;
    var timerStart = 0, timerElapsed = 0, timerDur = 0;

    function emit() { o.render(st); }
    function clearTimers() {
      if (advanceH !== null) { clock.clearTimeout(advanceH); advanceH = null; }
      if (tickH !== null) { clock.clearInterval(tickH); tickH = null; }
    }
    function halt() {
      token++;
      clearTimers();
      o.audio.stop();
      st.mode = null; st.done = false; st.progress = 0; st.noAudio = false;
      timerElapsed = 0; timerDur = 0;
    }
    function finishSegment(tok) {
      if (tok !== token || st.done) return;
      clearTimers();
      st.done = true; st.progress = 1;
      if (st.playing) {
        advanceH = clock.setTimeout(function () {
          advanceH = null;
          if (tok !== token) return;
          if (st.index < last) { goTo(st.index + 1); }
          else { st.playing = false; emit(); }
        }, ADVANCE_DELAY_MS);
      }
      emit();
    }
    function runTimer(tok) {
      timerStart = clock.now();
      tickH = clock.setInterval(function () {
        if (tok !== token) return;
        var e = timerElapsed + (clock.now() - timerStart);
        if (e >= timerDur) { timerElapsed = timerDur; finishSegment(tok); return; }
        st.progress = e / timerDur;
        emit();
      }, 100);
      emit();
    }
    function toTimer(tok) {
      if (tok !== token || st.mode === "timer") return;
      o.audio.stop();
      st.mode = "timer"; st.noAudio = true; st.progress = 0;
      timerElapsed = 0;
      timerDur = fallbackMs(o.textOf(st.index), o.languageOf ? o.languageOf(st.index) : "ja");
      if (st.playing) runTimer(tok); else emit();
    }
    function watch(p, tok) {
      if (p && typeof p.then === "function") {
        p.then(null, function () { if (st.playing) toTimer(tok); });
      }
    }
    function startSegment() {
      var tok = token;
      if (o.hasAudio(st.index)) {
        st.mode = "audio";
        var p;
        try { p = o.audio.start(st.index); } catch (e) { toTimer(tok); return; }
        watch(p, tok);
        emit();
      } else {
        st.mode = "audio"; // toTimer() が切り替えられるように
        toTimer(tok);
      }
    }
    function goTo(i) {
      if (i < 0) i = 0;
      if (i > last) i = last;
      halt();
      st.index = i;
      if (st.playing) startSegment(); else emit();
    }
    function play() {
      if (st.playing) return;
      st.playing = true;
      if (st.done) { goTo(st.index < last ? st.index + 1 : st.index); return; }
      if (st.mode === "audio") {
        var p;
        try { p = o.audio.resume(); } catch (e) { toTimer(token); return; }
        watch(p, token);
        emit();
        return;
      }
      if (st.mode === "timer") { runTimer(token); return; }
      startSegment();
    }
    function pause() {
      if (!st.playing) return;
      st.playing = false;
      if (advanceH !== null) { clock.clearTimeout(advanceH); advanceH = null; }
      if (st.mode === "audio") o.audio.pause();
      if (st.mode === "timer" && tickH !== null) {
        clock.clearInterval(tickH); tickH = null;
        timerElapsed += clock.now() - timerStart;
      }
      emit();
    }

    return {
      state: st,
      goTo: goTo,
      play: play,
      pause: pause,
      toggle: function () { if (st.playing) pause(); else play(); },
      next: function () { if (st.index < last) goTo(st.index + 1); },
      prev: function () { if (st.index > 0) goTo(st.index - 1); },
      stop: function () { st.playing = false; halt(); emit(); },
      onAudioEnded: function () { if (st.mode === "audio") finishSegment(token); },
      onAudioError: function () { if (st.mode === "audio") toTimer(token); },
      onAudioProgress: function (f) {
        if (st.mode !== "audio" || st.done || !(f >= 0)) return;
        st.progress = Math.min(1, f); emit();
      },
      timerDuration: function () { return timerDur; }
    };
  }

  // ---------------------------------------------------------------------------
  // 文ごとの強調（動画の演出。設計 §17.2・§17.3）
  // ---------------------------------------------------------------------------

  var BEAT_CLASSES = ["pp-focus", "pp-dim", "pp-pending", "pp-emphasis", "pp-ov-lit", "pp-hull", "pp-hull-soft"];
  var BEAT_MIN_MS = 1200;
  var KEY_BADGE_TEXT = "要点";

  // SVG の要素にも効くよう、class 属性を直接読み書きする（className は SVG では文字列でない）。
  function classList(node) {
    var c = node.getAttribute ? node.getAttribute("class") : "";
    return c ? String(c).split(/\s+/) : [];
  }
  function setClass(node, name, on) {
    var list = classList(node);
    var out = [];
    var had = false;
    for (var i = 0; i < list.length; i++) {
      if (!list[i]) continue;
      if (list[i] === name) { had = true; if (!on) continue; }
      out.push(list[i]);
    }
    if (on && !had) out.push(name);
    node.setAttribute("class", out.join(" "));
  }

  function beatFocus(beat) {
    var out = [];
    var f = isObj(beat) ? arr(beat.focus) : [];
    for (var i = 0; i < f.length; i++) {
      if (typeof f[i] === "string" && f[i]) out.push(f[i]);
    }
    return out;
  }

  function isHtmlNode(node) {
    return !!node && node.namespaceURI !== SVG_NS;
  }

  /**
   * beats[index] に合わせて、rootEl の中の [data-pp-key] に強調のクラスを付け替える。
   *   pp-focus    … いまの文が述べている部品
   *   pp-dim      … いまの文が述べていない部品（focus が空の文では誰も薄くしない）
   *   pp-pending  … まだ話していない部品（最初に focus される文が index より後）。位置は保つ
   *   pp-emphasis … 要点の文（beats[index].emphasis）の focus の部品。印「要点」を 1 つ出す
   * どの文にも focus されない部品は常に通常表示（隠したまま終わらない）。focus の部品の祖先・子孫は
   * dim / pending にしない（表の行を強調したとき、その行のセルまで薄くしない）。
   * index が負・beats が空なら、すべてのクラスを外す。
   */
  function applyBeat(rootEl, beats, index) {
    if (!rootEl || !rootEl.querySelectorAll) return;
    var list = arr(beats);
    var idx = parseInt(index, 10);
    var nodes = rootEl.querySelectorAll("[" + KEY_ATTR + "]");
    var badges = rootEl.querySelectorAll(".pp-key-badge, .pp-hull-layer");
    var i, j, k;
    for (i = 0; i < badges.length; i++) {
      if (badges[i].parentNode) badges[i].parentNode.removeChild(badges[i]);
    }
    for (i = 0; i < nodes.length; i++) {
      setClass(nodes[i], "pp-focus-big", false);
      for (j = 0; j < BEAT_CLASSES.length; j++) setClass(nodes[i], BEAT_CLASSES[j], false);
    }
    if (!list.length || !(idx >= 0) || idx >= list.length) {
      setClass(rootEl, "pp-beat-active", false);
      return;
    }
    setClass(rootEl, "pp-beat-active", true);

    // 図に在るキーだけを数える（図に無いキーを指す文は「何も指していない文」と同じに扱う）。
    var present = {};
    for (i = 0; i < nodes.length; i++) present[nodes[i].getAttribute(KEY_ATTR)] = true;
    function focusIn(beat) {
      var raw = beatFocus(beat), out = [];
      for (var q = 0; q < raw.length; q++) if (present[raw[q]]) out.push(raw[q]);
      return out;
    }
    // 部品ごとに「最初に focus される文」
    var firstAt = {};
    for (i = 0; i < list.length; i++) {
      var f = focusIn(list[i]);
      for (j = 0; j < f.length; j++) {
        if (!Object.prototype.hasOwnProperty.call(firstAt, f[j])) firstAt[f[j]] = i;
      }
    }
    var anyFocus = false;
    for (var fk in firstAt) if (Object.prototype.hasOwnProperty.call(firstAt, fk)) { anyFocus = true; break; }
    // この文が何も指さない（focus が空・図に無いキーだけ）なら、直前に何かを指した文の強調を保つ。
    // 最初の文から何も指していなければ、図全体を通常表示にする（全部を薄くしない）。
    var at = idx;
    while (at >= 0 && !focusIn(list[at]).length) at--;
    if (at < 0) {
      setClass(rootEl, "pp-beat-active", false);
      return;
    }
    var now = focusIn(list[at]);
    var nowSet = {};
    for (i = 0; i < now.length; i++) nowSet[now[i]] = true;
    var emphasis = at === idx && !!(isObj(list[idx]) && list[idx].emphasis) && now.length > 0;

    var focused = [];
    for (i = 0; i < nodes.length; i++) {
      if (nowSet[nodes[i].getAttribute(KEY_ATTR)]) focused.push(nodes[i]);
    }
    // 重ねた札（overlay）が読まれている間は、札の指す部品（data-pp-link）も薄くせず、霧から出す。
    var linked = [];
    for (i = 0; i < focused.length; i++) {
      var lk = focused[i].getAttribute ? focused[i].getAttribute("data-pp-link") : "";
      if (lk) linked.push(lk);
    }
    function linkedTo(key) {
      for (var q = 0; q < linked.length; q++) if (key === linked[q] || str(key).indexOf(linked[q] + "/") === 0) return true;
      return false;
    }
    function relatedToFocus(node) {
      if (linked.length && linkedTo(node.getAttribute(KEY_ATTR))) return true;
      for (var q = 0; q < focused.length; q++) {
        if (focused[q] === node) return true;
        if (focused[q].contains(node) || node.contains(focused[q])) return true;
      }
      return false;
    }
    for (i = 0; i < nodes.length; i++) {
      var node = nodes[i];
      var key = node.getAttribute(KEY_ATTR);
      if (nowSet[key]) {
        setClass(node, "pp-focus", true);
        if (emphasis) setClass(node, "pp-emphasis", true);
        continue;
      }
      if (relatedToFocus(node)) {
        if (linked.length && linkedTo(key)) setClass(node, "pp-ov-lit", true);
        continue;
      }
      var first = Object.prototype.hasOwnProperty.call(firstAt, key) ? firstAt[key] : -1;
      if (first < 0) {
        // どの文でも読まれない部品は最初から薄く（濃いまま残さない）。演出の無い図では誰も薄くしない。
        if (anyFocus) setClass(node, "pp-dim", true);
        continue;
      }
      if (first > idx) setClass(node, "pp-pending", true);
      else setClass(node, "pp-dim", true);
    }
    // 点の多い部品（点の集まり・粒の群れ）は、子の形ごとに暈が付いて絵が丸で埋まる。部品の外接に
    // 1 つだけ枠を足し、その部品の暈を止める（CSS の pp-hull）。
    // 絵の 4 割を超える大きな面の部品は、面全体を光らせず、いちばん大きな形の輪郭だけを強める。
    for (k = 0; k < focused.length; k++) addBigOutline(focused[k]);
    for (k = 0; k < focused.length; k++) addHull(focused[k]);
    // 「要点」の印は HTML の要素 1 つにだけ差し込む（SVG の中には入れられない。絵の型では同じキーの
    // ラベルに付く）。印は部品の中の先頭に流し込み、隣の部品の文字に重ねない（表のセルだけは位置を CSS で
    // 決める）。
    if (emphasis) {
      for (k = 0; k < focused.length; k++) {
        var host = focused[k];
        if (!isHtmlNode(host)) continue;
        if (host.tagName && host.tagName.toLowerCase() === "tr") {
          host = host.firstChild;
          if (!host) continue;
        }
        var badge = el("span", "pp-key-badge", KEY_BADGE_TEXT);
        badge.setAttribute("aria-hidden", "true");
        var tag = host.tagName ? host.tagName.toLowerCase() : "";
        var lead = host.firstChild;
        var leadTag = lead && lead.tagName ? lead.tagName.toLowerCase() : "";
        if (tag === "td" || tag === "th") host.appendChild(badge);
        else if ((leadTag === "h3" || leadTag === "h4") && classList(host).indexOf("pp-glance-cell") < 0) lead.insertBefore(badge, lead.firstChild);
        else host.insertBefore(badge, host.firstChild);
        if (classList(host).indexOf("pp-lbl") >= 0) placeBadge(badge, host);
        break;
      }
    }
  }

  // 絵の上のラベルに付けた「要点」の印を、絵の枠の内側で、ピンの頭・他のラベルと重ならない側に置く
  // （上 → 下 → 右 → 左の順に試す）。
  function placeBadge(badge, host) {
    var stage = host.closest ? host.closest(".pp-pic-stage") : null;
    if (!stage || !badge.getBoundingClientRect) return;
    var sr = stage.getBoundingClientRect();
    if (!sr.width) return;
    var others = [];
    var lbls = stage.querySelectorAll(".pp-lbl, .pp-ov-pinnum, .pp-ov-head, .pp-tmark, .pp-ov-floating");
    for (var i = 0; i < lbls.length; i++) {
      if (lbls[i] === host || host.contains(lbls[i])) continue;
      var r0 = lbls[i].getBoundingClientRect();
      if (r0.width) others.push(r0);
    }
    var opts = ["", "pp-badge-b", "pp-badge-r", "pp-badge-l"];
    var best = "", bestS = Infinity;
    for (var o = 0; o < opts.length; o++) {
      for (var c = 1; c < opts.length; c++) setClass(badge, opts[c], false);
      if (opts[o]) setClass(badge, opts[o], true);
      var br = badge.getBoundingClientRect();
      var sc = o * 2;
      var out = Math.max(0, sr.top - br.top) + Math.max(0, br.bottom - sr.bottom) + Math.max(0, sr.left - br.left) + Math.max(0, br.right - sr.right);
      sc += out * 1000;
      for (var k = 0; k < others.length; k++) {
        var w = Math.min(br.right, others[k].right) - Math.max(br.left, others[k].left);
        var h = Math.min(br.bottom, others[k].bottom) - Math.max(br.top, others[k].top);
        if (w > 0 && h > 0) sc += w * h;
      }
      if (sc < bestS) { bestS = sc; best = opts[o]; }
      if (sc === o * 2) break;
    }
    for (var c2 = 1; c2 < opts.length; c2++) setClass(badge, opts[c2], false);
    if (best) setClass(badge, best, true);
  }

  function addBigOutline(node) {
    if (isHtmlNode(node) || !node.getBoundingClientRect || str(node.tagName).toLowerCase() !== "g") return;
    if (classList(node).indexOf("pp-ov-pin") >= 0 || classList(node).indexOf("pp-leaders") >= 0) return;
    var svg = node.ownerSVGElement;
    if (!svg || !svg.getBoundingClientRect) return;
    var sr = svg.getBoundingClientRect(), nr = node.getBoundingClientRect();
    if (!(sr.width > 0) || !(sr.height > 0)) return;
    if (nr.width * nr.height <= sr.width * sr.height * 0.4) return;
    var shapes = node.querySelectorAll(SHAPE_SEL), best = null, bestA = 0;
    for (var i = 0; i < shapes.length; i++) {
      if (shapes[i].closest && shapes[i].closest("defs, clipPath, mask, pattern")) continue;
      if (!isVisibleShape(shapes[i])) continue;
      var r = shapes[i].getBoundingClientRect(), a = r.width * r.height;
      if (a > bestA) { bestA = a; best = shapes[i]; }
    }
    setClass(node, "pp-focus-big", true);
    if (!best || !best.getScreenCTM) return;
    var mm;
    try { mm = svg.getScreenCTM().inverse().multiply(best.getScreenCTM()); } catch (e) { return; }
    var layer = svg.querySelector(":scope > .pp-hull-layer");
    if (!layer) { layer = svgEl("g", { "class": "pp-hull-layer" }); svg.appendChild(layer); }
    var cl = classList(node), rcls = "pp-k-neutral";
    for (var c = 0; c < cl.length; c++) if (cl[c].indexOf("pp-k-") === 0) rcls = cl[c];
    var g = svgEl("g", { "class": "pp-big-outline " + rcls, transform: "matrix(" + [mm.a, mm.b, mm.c, mm.d, mm.e, mm.f].map(function (v) { return n1(v * 1000) / 1000; }).join(" ") + ")" });
    var cp = best.cloneNode(false);
    cp.removeAttribute("class");
    cp.removeAttribute("transform");
    cp.removeAttribute(KEY_ATTR);
    cp.setAttribute("class", "pp-big-edge");
    if (best.getAttribute("transform")) cp.setAttribute("transform", best.getAttribute("transform"));
    g.appendChild(cp);
    layer.appendChild(g);
  }

  var HULL_MIN_SHAPES = 14;
  // 点の多い部品の強調は、子の形ごとの暈ではなく、部品の形の凸包に沿った 1 本の枠で示す（3D の箱の中の点なら
  // 箱の傾きに沿う）。枠は絵の最上位の層に置き、色は部品の役割（--pp-k）を写す。不自然な形（絵の幅の 8 割を
  // 超える・極端に小さい・細長い）なら枠を出さず従来の暈に戻す。
  function addHull(node) {
    if (isHtmlNode(node) || !node.getBBox || str(node.tagName).toLowerCase() !== "g") return;
    if (classList(node).indexOf("pp-leaders") >= 0 || classList(node).indexOf("pp-ov-pin") >= 0) return;
    var svg = node.ownerSVGElement;
    if (!svg || !svg.viewBox || !svg.viewBox.baseVal) return;
    if (node.querySelectorAll("circle, ellipse").length < HULL_MIN_SHAPES) return;
    // 枠を出さない点の多い部品は、子の形ごとの縁取り（四角い暈が点の数だけ付く）をやめ、部品ごと明るくする。
    setClass(node, "pp-hull-soft", true);
    var pts = shapePoints(svg, [node]);
    if (pts.length < 6) return;
    var hull = convexHull(pts);
    var x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
    for (var i = 0; i < hull.length; i++) {
      x1 = Math.min(x1, hull[i][0]); x2 = Math.max(x2, hull[i][0]); y1 = Math.min(y1, hull[i][1]); y2 = Math.max(y2, hull[i][1]);
    }
    var VW = svg.viewBox.baseVal.width, w = x2 - x1, h = y2 - y1;
    if (!(w > 0) || !(h > 0) || w > VW * 0.8 || w < 24 || h < 24 || w / h > 2.6 || h / w > 2.6) return;
    // 枠は、点の集まりが 1 つのまとまり（外形が丸に近く、中が点で埋まっている）のときだけ。まとまりが複数に
    // 分かれる部品・細長く曲がった部品では、いびつな多角形が対象からずれて見えるので出さない（従来の暈）。
    var GN = 10, occ = {}, inside = 0, filled = 0;
    for (var pi = 0; pi < pts.length; pi++) {
      occ[Math.min(GN - 1, Math.floor((pts[pi][0] - x1) / w * GN)) + "," + Math.min(GN - 1, Math.floor((pts[pi][1] - y1) / h * GN))] = true;
    }
    for (var gx = 0; gx < GN; gx++) {
      for (var gy = 0; gy < GN; gy++) {
        if (!pointInPoly(x1 + (gx + 0.5) * w / GN, y1 + (gy + 0.5) * h / GN, hull)) continue;
        inside += 1;
        if (occ[gx + "," + gy]) filled += 1;
      }
    }
    if (!inside || filled / inside < 0.45) return;
    var layer = svg.querySelector(":scope > .pp-hull-layer");
    if (!layer) { layer = svgEl("g", { "class": "pp-hull-layer" }); svg.appendChild(layer); }
    var rcls = "pp-k-neutral";
    var cl = classList(node);
    for (var c = 0; c < cl.length; c++) if (cl[c].indexOf("pp-k-") === 0) rcls = cl[c];
    var g = svgEl("g", { "class": rcls + (cl.indexOf("pp-emphasis") >= 0 ? " pp-hull-em" : "") });
    g.appendChild(svgEl("polygon", { "class": "pp-focus-hull", points: hullPoints(padHull(hull, 12)) }));
    layer.appendChild(g);
    setClass(node, "pp-hull-soft", false);
    setClass(node, "pp-hull", true);
  }

  /**
   * 各文の長さ（ms）。文字数の比で totalMs を按分し、1 文の下限を BEAT_MIN_MS とする。
   * 合計は totalMs に一致する（整数に丸めて端数を配る）。totalMs が小さすぎて下限を
   * 満たせないときは均等割り。beats が空なら []、totalMs が 0 以下・数でなければ 0 の列。
   */
  function beatDurations(beats, totalMs) {
    var list = arr(beats);
    var n = list.length;
    if (!n) return [];
    var total = Math.round(Number(totalMs));
    var out = [];
    var i;
    if (!(total > 0)) {
      for (i = 0; i < n; i++) out.push(0);
      return out;
    }
    var shares = [];
    if (total < BEAT_MIN_MS * n) {
      for (i = 0; i < n; i++) shares.push(total / n);
    } else {
      var weights = [];
      for (i = 0; i < n; i++) {
        var t = isObj(list[i]) ? str(list[i].text) : str(list[i]);
        weights.push(Math.max(1, t.replace(/\s+/g, "").length));
      }
      // 下限に満たない文を下限に固定し、残りを残りの文で按分し直す（固定が増えなくなるまで）。
      var fixed = [];
      for (i = 0; i < n; i++) fixed.push(false);
      var changed = true;
      while (changed) {
        changed = false;
        var rest = total, wsum = 0;
        for (i = 0; i < n; i++) {
          if (fixed[i]) rest -= BEAT_MIN_MS;
          else wsum += weights[i];
        }
        for (i = 0; i < n; i++) {
          if (fixed[i]) { shares[i] = BEAT_MIN_MS; continue; }
          shares[i] = wsum > 0 ? rest * weights[i] / wsum : 0;
          if (shares[i] < BEAT_MIN_MS) { fixed[i] = true; changed = true; }
        }
      }
    }
    // 端数の大きい順に 1ms ずつ配って合計を合わせる。
    var sum = 0;
    var rema = [];
    for (i = 0; i < n; i++) {
      var fl = Math.floor(shares[i]);
      out.push(fl);
      sum += fl;
      rema.push({ i: i, r: shares[i] - fl });
    }
    rema.sort(function (a, b) { return b.r !== a.r ? b.r - a.r : a.i - b.i; });
    var left = total - sum;
    for (i = 0; left > 0 && i < rema.length; i++, left--) out[rema[i].i] += 1;
    return out;
  }

  // ---------------------------------------------------------------------------
  // スライド再生（DOM）
  // ---------------------------------------------------------------------------

  var current = null; // 開いている再生（同時に 1 つだけ）

  // Safari は利用者の操作の中で一度鳴らした audio 要素でないと、あとからの play() を拒む。
  // 再生ボタンの押下の中で、無音の短い音を同じ要素で一度鳴らしておく。
  var silentWavUrl = null;
  function silentWav() {
    if (silentWavUrl) return silentWavUrl;
    var n = 80, rate = 8000;
    var bytes = [];
    function push32(v) { bytes.push(v & 255, (v >> 8) & 255, (v >> 16) & 255, (v >> 24) & 255); }
    function push16(v) { bytes.push(v & 255, (v >> 8) & 255); }
    function pushStr(s) { for (var i = 0; i < s.length; i++) bytes.push(s.charCodeAt(i)); }
    pushStr("RIFF"); push32(36 + n); pushStr("WAVE"); pushStr("fmt "); push32(16); push16(1); push16(1);
    push32(rate); push32(rate); push16(1); push16(8); pushStr("data"); push32(n);
    for (var i = 0; i < n; i++) bytes.push(128);
    var bin = "";
    for (var j = 0; j < bytes.length; j++) bin += String.fromCharCode(bytes[j]);
    silentWavUrl = "data:audio/wav;base64," + root.btoa(bin);
    return silentWavUrl;
  }

  function button(cls, label, sym, txt) {
    var b = el("button", "pp-btn " + cls);
    b.type = "button";
    b.setAttribute("aria-label", label);
    var s = el("span", "pp-btn-sym", sym);
    s.setAttribute("aria-hidden", "true");
    b.appendChild(s);
    if (txt) {
      var t = el("span", "pp-btn-txt", txt);
      t.setAttribute("aria-hidden", "true");
      b.appendChild(t);
    }
    return b;
  }

  /**
   * スライド再生を開く（開いただけでは鳴らさない。再生ボタンで始まる）。
   * options: { fetchAudio?: function(plate) -> Promise<{audio_base64, content_type}|null>,
   *            language?: "ja"|"en", startIndex?: number, labels?, showSources?,
   *            reconstructedNotice?, returnFocus?: Element, onClose?: function(index, plateId) }
   * 戻り値: { close(), goTo(i), isOpen() }。描ける図が無ければ null。
   */
  function openPlayer(plates, options) {
    if (!doc || !doc.body) return null;
    var opt = isObj(options) ? options : {};
    if (current) current.close();

    var built;
    try { built = buildAll(plates, opt); } catch (e) { built = []; }
    if (!built.length) return null;
    var list = [];
    var slides = [];
    for (var b = 0; b < built.length; b++) { list.push(built[b].plate); slides.push(built[b].node); }
    var count = list.length;
    var fetchAudio = typeof opt.fetchAudio === "function" ? opt.fetchAudio : null;
    var returnFocus = opt.returnFocus || doc.activeElement || null;
    var htmlEl = doc.documentElement;

    // --- 骨組み ---
    var overlay = el("div", "pp-player");
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", "図解のスライド再生");
    var stage = el("div", "pp-player-stage");
    var stageInner = el("div", "pp-player-slides pp-plates");
    var legend = buildLegend(list);
    if (legend) stageInner.appendChild(legend);
    for (var s = 0; s < slides.length; s++) {
      slides[s].hidden = true;
      stageInner.appendChild(slides[s]);
    }
    stage.appendChild(stageInner);

    var bar = el("div", "pp-player-bar");
    bar.setAttribute("role", "region");
    bar.setAttribute("aria-label", "スライド再生の操作");
    var inner = el("div", "pp-player-inner");
    var captionId = "pp-player-caption-" + String(new Date().getTime());
    var caption = el("div", "pp-player-caption");
    caption.id = captionId;
    caption.setAttribute("aria-live", "polite");
    var row = el("div", "pp-player-row");
    var bPrev = button("pp-prev", "前の図", "◀", "前へ");
    var bPlay = button("pp-play", "再生", "▶", "再生");
    bPlay.setAttribute("aria-pressed", "false");
    var bNext = button("pp-next", "次の図", "▶", "次へ");
    var pos = el("span", "pp-pos");
    pos.setAttribute("aria-live", "polite");
    var spacer = el("span", "pp-spacer");
    var bCc = el("button", "pp-btn pp-cc", "字幕");
    bCc.type = "button";
    bCc.setAttribute("aria-label", "字幕を表示");
    bCc.setAttribute("aria-pressed", "true");
    bCc.setAttribute("aria-controls", captionId);
    var bClose = button("pp-close", "スライド再生を閉じる", "✕", "閉じる");
    var meter = el("div", "pp-meter");
    var track = el("div", "pp-track");
    track.setAttribute("aria-hidden", "true");
    var fill = el("div", "pp-fill");
    track.appendChild(fill);
    var note = el("span", "pp-noaudio", NO_AUDIO_TEXT);
    note.hidden = true;
    meter.appendChild(track);
    meter.appendChild(note);
    var parts = [bPrev, bPlay, bNext, pos, spacer, bCc, bClose];
    for (var p = 0; p < parts.length; p++) row.appendChild(parts[p]);
    inner.appendChild(caption);
    inner.appendChild(row);
    inner.appendChild(meter);
    bar.appendChild(inner);
    overlay.appendChild(stage);
    overlay.appendChild(bar);

    // --- 音声（図ごとに初回だけ取得してメモリに持つ） ---
    var audio = doc.createElement("audio");
    audio.preload = "auto";
    var urlCache = {};      // index -> data URL | "" （"" = 音声なしと分かった）
    var fetching = {};      // index -> Promise
    var loadedIndex = -1;
    var seq = 0;
    var want = false;
    var pendingStart = null;
    var startedIndex = -1;
    var unlocked = false;

    function hasAudio(i) {
      return !!(fetchAudio && list[i] && list[i].has_audio);
    }
    function urlFor(i) {
      if (Object.prototype.hasOwnProperty.call(urlCache, i)) return Promise.resolve(urlCache[i]);
      if (fetching[i]) return fetching[i];
      var pr = Promise.resolve()
        .then(function () { return fetchAudio(list[i]); })
        .then(function (payload) {
          if (!isObj(payload) || !payload.audio_base64) return "";
          var type = str(payload.content_type) || "audio/mpeg";
          return "data:" + type + ";base64," + str(payload.audio_base64);
        }, function () { return ""; })
        .then(function (url) {
          urlCache[i] = url;
          delete fetching[i];
          return url;
        });
      fetching[i] = pr;
      return pr;
    }
    var adapter = {
      start: function (i) {
        seq += 1;
        var my = seq;
        want = true;
        startedIndex = i;
        pendingStart = urlFor(i).then(function (url) {
          if (my !== seq) return undefined;
          if (!url) throw new Error("no audio");
          if (loadedIndex !== i) { audio.src = url; loadedIndex = i; }
          else { try { audio.currentTime = 0; } catch (e) { /* まだ seek できない */ } }
          if (!want) return undefined;
          return audio.play();
        });
        return pendingStart;
      },
      resume: function () {
        want = true;
        if (Object.prototype.hasOwnProperty.call(urlCache, startedIndex)) {
          if (!urlCache[startedIndex]) return Promise.reject(new Error("no audio"));
          if (loadedIndex === startedIndex) return audio.play();
        }
        return pendingStart || undefined;
      },
      pause: function () { want = false; audio.pause(); },
      stop: function () { seq += 1; want = false; audio.pause(); }
    };

    // --- 描画 ---
    var shownIndex = -1;
    var captionsOn = true;
    function narrationOf(i) {
      var pl = list[i] || {};
      return str(pl.narration || pl.caption || pl.title);
    }
    function renderState(st) {
      if (st.index !== shownIndex) {
        for (var k = 0; k < slides.length; k++) slides[k].hidden = k !== st.index;
        shownIndex = st.index;
        stage.scrollTop = 0;
        caption.textContent = str(list[st.index] && list[st.index].narration);
        caption.scrollTop = 0;
        pos.textContent = (st.index + 1) + " / " + count;
      }
      bPrev.disabled = st.index === 0;
      bNext.disabled = st.index === count - 1;
      var playing = st.playing;
      bPlay.setAttribute("aria-pressed", playing ? "true" : "false");
      bPlay.setAttribute("aria-label", playing ? "一時停止" : "再生");
      bPlay.firstChild.textContent = playing ? "⏸" : "▶";
      bPlay.lastChild.textContent = playing ? "一時停止" : "再生";
      fill.style.width = (Math.max(0, Math.min(1, st.progress)) * 100).toFixed(2) + "%";
      note.hidden = !st.noAudio;
      caption.hidden = !captionsOn || !caption.textContent;
    }

    var ctrl = createController({
      count: count,
      textOf: narrationOf,
      languageOf: function (i) { return str((list[i] && list[i].language) || opt.language || "ja"); },
      hasAudio: hasAudio,
      render: renderState,
      audio: adapter,
      clock: {
        now: function () { return new Date().getTime(); },
        setTimeout: function (f, ms) { return root.setTimeout(f, ms); },
        clearTimeout: function (h) { root.clearTimeout(h); },
        setInterval: function (f, ms) { return root.setInterval(f, ms); },
        clearInterval: function (h) { root.clearInterval(h); }
      }
    });

    // 無音の解錠音（loadedIndex < 0）の出来事は再生の状態に渡さない。
    function onEnded() { if (loadedIndex >= 0) ctrl.onAudioEnded(); }
    function onError() { if (loadedIndex >= 0 && audio.getAttribute("src")) ctrl.onAudioError(); }
    function onTime() {
      if (loadedIndex >= 0 && audio.duration > 0 && isFinite(audio.duration)) ctrl.onAudioProgress(audio.currentTime / audio.duration);
    }
    audio.addEventListener("ended", onEnded);
    audio.addEventListener("error", onError);
    audio.addEventListener("timeupdate", onTime);

    function unlockAudio() {
      // 利用者の押下の中で同期に呼ぶ。以後この要素の play() が許される。
      if (unlocked || !fetchAudio) return;
      unlocked = true;
      try {
        loadedIndex = -1;
        audio.src = silentWav();
        var pr = audio.play();
        if (pr && typeof pr.then === "function") {
          pr.then(function () { if (loadedIndex < 0) audio.pause(); }, function () { /* 解錠に失敗しても再生は続く */ });
        }
      } catch (e) {
        /* ignore */
      }
    }

    function onPlayClick() {
      if (!ctrl.state.playing) unlockAudio();
      ctrl.toggle();
    }

    var open = true;
    function close() {
      if (!open) return;
      open = false;
      var idx = ctrl.state.index;
      ctrl.stop();
      try { audio.removeAttribute("src"); audio.load(); } catch (e) { /* ignore */ }
      audio.removeEventListener("ended", onEnded);
      audio.removeEventListener("error", onError);
      audio.removeEventListener("timeupdate", onTime);
      doc.removeEventListener("keydown", onKey, true);
      if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
      if (htmlEl && htmlEl.classList) htmlEl.classList.remove("pp-player-open");
      if (current === handle) current = null;
      if (returnFocus && typeof returnFocus.focus === "function") {
        try { returnFocus.focus({ preventScroll: true }); } catch (e) { try { returnFocus.focus(); } catch (e2) { /* ignore */ } }
      }
      if (typeof opt.onClose === "function") {
        try { opt.onClose(idx, str(list[idx] && list[idx].plate_id)); } catch (e) { /* ignore */ }
      }
    }

    function isFormTarget(t) {
      if (!t || !t.tagName) return false;
      var tag = t.tagName.toLowerCase();
      return tag === "input" || tag === "textarea" || tag === "select" || t.isContentEditable;
    }
    function focusables() {
      var nodes = overlay.querySelectorAll("button, a[href], [tabindex]");
      var out = [];
      for (var i = 0; i < nodes.length; i++) {
        if (!nodes[i].disabled && nodes[i].getAttribute("tabindex") !== "-1" && nodes[i].offsetParent !== null) out.push(nodes[i]);
      }
      return out;
    }
    function onKey(e) {
      if (!open || e.defaultPrevented || e.isComposing || e.altKey || e.ctrlKey || e.metaKey) return;
      var k = e.key;
      if (k === "Tab") {
        var f = focusables();
        if (!f.length) return;
        var first = f[0], lastF = f[f.length - 1];
        if (e.shiftKey && (doc.activeElement === first || !overlay.contains(doc.activeElement))) {
          lastF.focus(); e.preventDefault();
        } else if (!e.shiftKey && (doc.activeElement === lastF || !overlay.contains(doc.activeElement))) {
          first.focus(); e.preventDefault();
        }
        return;
      }
      if (isFormTarget(e.target)) return;
      if (k === "Escape" || k === "Esc") { close(); e.preventDefault(); e.stopPropagation(); }
      else if (k === "ArrowRight") { ctrl.next(); e.preventDefault(); }
      else if (k === "ArrowLeft") { ctrl.prev(); e.preventDefault(); }
      else if (k === " " || k === "Spacebar") {
        var tag = e.target && e.target.tagName ? e.target.tagName.toLowerCase() : "";
        if (tag === "button" || tag === "a") return; // フォーカス中の部品に任せる
        onPlayClick(); e.preventDefault();
      }
    }

    bPrev.addEventListener("click", function () { ctrl.prev(); });
    bNext.addEventListener("click", function () { ctrl.next(); });
    bPlay.addEventListener("click", onPlayClick);
    bClose.addEventListener("click", close);
    bCc.addEventListener("click", function () {
      captionsOn = !captionsOn;
      bCc.setAttribute("aria-pressed", captionsOn ? "true" : "false");
      bCc.setAttribute("aria-label", captionsOn ? "字幕を表示" : "字幕を隠す");
      caption.hidden = !captionsOn || !caption.textContent;
    });
    doc.addEventListener("keydown", onKey, true);

    var handle = {
      close: close,
      goTo: function (i) { ctrl.goTo(i); },
      isOpen: function () { return open; }
    };
    current = handle;

    doc.body.appendChild(overlay);
    if (htmlEl && htmlEl.classList) htmlEl.classList.add("pp-player-open");
    var start = parseInt(opt.startIndex, 10);
    ctrl.goTo(isFinite(start) ? start : 0);
    try { bPlay.focus({ preventScroll: true }); } catch (e) { bPlay.focus(); }
    return handle;
  }

  root.PaperPlates = {
    render: render,
    openPlayer: openPlayer,
    ROLE_LABELS: ROLE_LABELS,
    fallbackMs: fallbackMs,
    createController: createController,
    applyBeat: applyBeat,
    layoutOverlays: layoutOverlays,
    appendSubSup: appendSubSup,
    beatDurations: beatDurations,
    figureNumbers: function (plates) { return figureNumbers(sortedPlates(plates)); },
    isPictureType: isPictureType,
    registerPicture: registerPicture,
    pictureTypes: pictureTypes,
    renderPicture: renderPicture,
    describeKeys: describeKeys,
    // 絵の型の描画関数が共有する道具（drawIcon は paper-plates-chart.js が足す）。
    pic: {
      newPic: newPic, el: el, svgEl: svgEl, rich: rich, appendRich: appendRich, keyed: keyed, need: need,
      roleClass: roleClass, roleOf: roleOf, rng: rng, pathD: pathD, textUnits: textUnits, wrapLines: wrapLines,
      arr: arr, str: str, isObj: isObj, cssPct: cssPct, n1: n1, ANCHOR_ATTR: ANCHOR_ATTR, PIC_SEED: PIC_SEED
    },
    KEY_ATTR: KEY_ATTR,
    BEAT_MIN_MS: BEAT_MIN_MS,
    ADVANCE_DELAY_MS: ADVANCE_DELAY_MS,
    TIMER_MIN_MS: TIMER_MIN_MS
  };
})(typeof window !== "undefined" ? window : this);
