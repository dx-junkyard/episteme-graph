/* 手法のカードの下絵（閉じた型）。ES5・外部ライブラリなし。
 * window.MCSketch.render(container, {type, labels, options}, {color, tex}) */
(function () {
  "use strict";
  var SVGNS = "http://www.w3.org/2000/svg";
  var XHTML = "http://www.w3.org/1999/xhtml";
  var INK = "#1f2933", GRAY = "#9aa5b1", LIGHT = "#e4e9f0", MID = "#5f6b7a";
  var FONT = "Hiragino Sans, Noto Sans JP, Noto Sans CJK JP, sans-serif";
  var W = 520, H = 190;

  /* ---------- 基本部品 ---------- */
  function el(tag, attrs, parent) {
    var n = document.createElementNS(SVGNS, tag);
    if (attrs) { for (var k in attrs) { if (attrs.hasOwnProperty(k) && attrs[k] !== null && attrs[k] !== undefined) n.setAttribute(k, String(attrs[k])); } }
    if (parent) parent.appendChild(n);
    return n;
  }
  function str(v) {
    if (v === null || v === undefined) return "";
    if (typeof v === "number") return String(v);
    if (typeof v !== "string") return "";
    return v.replace(/^\s+|\s+$/g, "");
  }
  function arr(v, max) {
    var out = [];
    if (Object.prototype.toString.call(v) !== "[object Array]") return out;
    for (var i = 0; i < v.length && out.length < max; i++) out.push(str(v[i]));
    return out;
  }
  function charW(c) {
    var code = c.charCodeAt(0);
    if (code >= 0x2E80 || (code >= 0xFF00 && code <= 0xFFEF)) return 1.0;
    if (code >= 0x0370 && code <= 0x03FF) return 0.62;
    if (c === " ") return 0.3;
    if (/[A-Z]/.test(c)) return 0.68;
    if (/[mw]/.test(c)) return 0.85;
    if (/[il.,:;'|!]/.test(c)) return 0.3;
    return 0.58;
  }
  function textW(s, px) { var w = 0; for (var i = 0; i < s.length; i++) w += charW(s.charAt(i)); return w * px; }
  function hasMath(s) { return /\$[^$]+\$/.test(s); }

  /* 折り返しの規則（全型共通 — label の 1 箇所）。
   * 行頭に来てはいけない文字・行末に残してはいけない開き括弧・カタカナ語と英数字の連なりの途中は折らない。
   * 熟語（漢字の連なり）の途中は避ける（最後の手段としてのみ許す）。 */
  var NO_LINE_START = /[）)」』】〕〉》］\]｝}、。，．,.・：:；;！!？?ーぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ々〜…]/;
  var NO_LINE_END = /[（(「『【〔〈《［\[｛{]/;
  function isKana(c) { return /[゠-ヿー]/.test(c); }
  function isAlnum(c) { return /[A-Za-z0-9_^′'+\-=]/.test(c); }
  function breakPenalty(s, k, px) {
    var prev = s.charAt(k - 1), next = s.charAt(k);
    if (NO_LINE_START.test(next)) return 1e6;
    if (NO_LINE_END.test(prev)) return 1e6;
    if (isKana(prev) && isKana(next)) return 1e6;
    if (isAlnum(prev) && isAlnum(next)) return 1e6;
    var p = 0;
    // 括弧の中では折らない（括弧の前で折るほうを選ぶ）
    var depth = 0;
    for (var q = 0; q < k; q++) {
      if (NO_LINE_END.test(s.charAt(q))) depth++;
      else if (/[）)」』】〕〉》］\]｝}]/.test(s.charAt(q))) depth = Math.max(0, depth - 1);
    }
    if (depth > 0) p += px * 3;
    if (NO_LINE_END.test(next)) p -= px * 1.2;
    if (prev === " " || prev === "・" || prev === "、" || prev === "：" || prev === "。") p -= px * 0.8;
    if (/[のをでにはがとへもや]/.test(prev) && !/[のをでにはがとへもや]/.test(next)) p -= px * 1.6;
    // 熟語（漢字の連なり）の途中: 最初の探索（pass 0）では使わない。ほかに折れる所が無いときだけ使う（fitLines の pass 1）。
    if (/[一-鿿々]/.test(prev) && /[一-鿿々]/.test(next)) p += 1e5;
    if (/[぀-ゟ]/.test(prev) && /[぀-ゟ]/.test(next)) p += px * 0.6;
    return p;
  }
  // k 行に分ける最良の切れ目（k = 2 / 3・各行が maxW に収まるものの中で）。返り値 {lines, score} か null
  function splitBest(s, px, k, maxW) {
    var best = null, i, j, a, b, c, sc;
    var n = s.length;
    function trimL(x) { return x.replace(/\s+$/, "").replace(/^\s+/, ""); }
    if (k === 2) {
      for (i = 1; i < n; i++) {
        a = trimL(s.slice(0, i)); b = trimL(s.slice(i));
        if (!a || !b) continue;
        sc = Math.max(textW(a, px), textW(b, px));
        if (sc > maxW) continue;
        sc += breakPenalty(s, i, px);
        if (!best || sc < best.score) best = { lines: [a, b], score: sc };
      }
    } else {
      for (i = 1; i < n - 1; i++) {
        var p1 = breakPenalty(s, i, px);
        if (p1 >= 1e6 && best && best.score < 1e6) continue;
        for (j = i + 1; j < n; j++) {
          a = trimL(s.slice(0, i)); b = trimL(s.slice(i, j)); c = trimL(s.slice(j));
          if (!a || !b || !c) continue;
          sc = Math.max(textW(a, px), textW(b, px), textW(c, px));
          if (sc > maxW) continue;
          sc += p1 + breakPenalty(s, j, px);
          if (!best || sc < best.score) best = { lines: [a, b, c], score: sc };
        }
      }
    }
    return best;
  }
  function linesFit(sp, px, maxW) {
    if (!sp) return false;
    for (var i = 0; i < sp.lines.length; i++) if (textW(sp.lines[i], px) > maxW) return false;
    return true;
  }
  // 文字を maxLines 行（既定 2）までに収める。返り値 {lines, px}。
  // 縮める前に折る: 大きい字（12.5 / 12）で 1 行 → 同じ字で折る → それでも収まらないときだけ字を小さくする。
  // 規則を守れる切れ目を先に探し、守れないときだけ規則を破る切れ目（漢字の途中 等）を使う。
  var SIZE_TIERS = [[12.5, 12], [11.5, 11], [10.5]];
  function fitLines(s, maxW, maxLines) {
    maxLines = maxLines || 2;
    var t, i, k, sp, sz;
    for (var pass = 0; pass < 2; pass++) {
      for (t = 0; t < SIZE_TIERS.length; t++) {
        for (i = 0; i < SIZE_TIERS[t].length; i++) { sz = SIZE_TIERS[t][i]; if (textW(s, sz) <= maxW) return { lines: [s], px: sz }; }
        for (k = 2; k <= maxLines; k++) {
          for (i = 0; i < SIZE_TIERS[t].length; i++) {
            sz = SIZE_TIERS[t][i];
            sp = splitBest(s, sz, k, maxW);
            if (!sp || (pass === 0 && sp.score >= 1e5)) continue;
            if (linesFit(sp, sz, maxW)) return { lines: sp.lines, px: sz };
          }
        }
      }
    }
    // 最後の手段: 最小の字で maxLines 行、はみ出す分は切る
    var px = 10.5, lines = [], j = 0;
    for (k = 0; k < maxLines; k++) {
      var ln = "";
      var last = k === maxLines - 1;
      while (j < s.length && textW(ln + s.charAt(j) + (last && j < s.length - 1 ? "…" : ""), px) <= maxW) { ln += s.charAt(j); j++; }
      lines.push(ln);
    }
    if (j < s.length) lines[lines.length - 1] += "…";
    return { lines: lines, px: px };
  }

  /* ctx = {color, tex, maths} */
  // label: (x, y) は文字の塊の中心の y。anchor = start | middle | end。maxW は幅。
  // o.h = 使ってよい高さ（既定 40）。o.lines = 最大の行数（既定 2。o.h が許せば 3）。
  // 塊は viewBox の中に収める（はみ出すときは位置をずらす）。
  function label(ctx, parent, x, y, s, o) {
    s = str(s);
    if (!s) return null;
    o = o || {};
    var anchor = o.anchor || "middle";
    var maxW = o.maxW || 160;
    var color = o.color || INK;
    if (hasMath(s)) {
      var fo0 = mathLabel(ctx, parent, x, y, s, anchor, maxW, o.h || 40, color, o.weight, o.halo);
      // pure = 数式だけの塊（KaTeX は字を 1.21 倍で描くので、見た目の大きさは指定より大きい）
      if (o.group) joinGroup(ctx, o.group, { kind: "math", div: fo0.firstChild, pure: !s.replace(/\$[^$]+\$/g, "").replace(/\s+/g, "") });
      return fo0;
    }
    var maxLines = o.lines || ((o.h && o.h >= 3 * 10.5 * 1.22) ? 3 : 2);
    var f = fitLines(s, maxW, maxLines);
    var lh = f.px * 1.22;
    var bh = f.lines.length * lh;
    if (y - bh / 2 < 1) y = 1 + bh / 2;
    if (y + bh / 2 > H - 1) y = H - 1 - bh / 2;
    var wmax = 0;
    for (var q = 0; q < f.lines.length; q++) wmax = Math.max(wmax, textW(f.lines[q], f.px));
    var xl = anchor === "start" ? x : (anchor === "end" ? x - wmax : x - wmax / 2);
    if (xl < 1) x += 1 - xl;
    else if (xl + wmax > W - 1) x -= xl + wmax - (W - 1);
    var t = el("text", { x: x, "font-size": f.px, "font-family": FONT, fill: color, "text-anchor": anchor, "dominant-baseline": "central" }, parent);
    if (o.weight) t.setAttribute("font-weight", o.weight);
    if (o.halo) { t.setAttribute("stroke", "#fff"); t.setAttribute("stroke-width", "4"); t.setAttribute("stroke-linejoin", "round"); t.setAttribute("paint-order", "stroke"); }
    for (var i = 0; i < f.lines.length; i++) {
      var ts = el("tspan", { x: x, y: y + (i - (f.lines.length - 1) / 2) * lh }, t);
      ts.textContent = f.lines[i];
    }
    if (o.group) joinGroup(ctx, o.group, { kind: "text", node: t, y: y, n: f.lines.length, px: f.px });
    return t;
  }
  // 数式を含む文字。描いた後（DOM に付いてから）、枠に収まるまで字を小さくする（fitMaths）。
  function mathLabel(ctx, parent, x, y, s, anchor, maxW, h, color, weight, halo) {
    var left = anchor === "start" ? x : (anchor === "end" ? x - maxW : x - maxW / 2);
    if (left < 0) left = 0;
    if (left + maxW > W) left = W - maxW;
    var top = y - h / 2;
    if (top < 0) top = 0;
    if (top + h > H) top = H - h;
    var fo = el("foreignObject", { x: left, y: top, width: maxW, height: h }, parent);
    var div = document.createElementNS(XHTML, "div");
    div.setAttribute("style", "width:100%;height:100%;display:flex;align-items:center;justify-content:" +
      (anchor === "start" ? "flex-start" : (anchor === "end" ? "flex-end" : "center")) +
      ";overflow:visible;font-size:12.5px;color:" + color + ";font-family:" + FONT + ";" + (weight ? "font-weight:" + weight + ";" : "") +
      (halo ? "text-shadow:0 0 1px #fff,0 0 2px #fff,0 0 2px #fff,0 0 3px #fff,0 0 3px #fff,0 0 4px #fff,0 0 5px #fff;" : ""));
    fo.appendChild(div);
    var inner = document.createElementNS(XHTML, "div");
    // halo: 線の上に置く文字（取り消しの斜線の上など）。数式の字形には text-shadow が効きにくいので、
    // 文字の幅だけの白い下地を敷いて、線の上に文字が読めるまま乗るようにする（線は文字の所だけ隠れる）。
    inner.setAttribute("style", "max-width:100%;line-height:1.3;line-break:strict;word-break:normal;text-align:" +
      (anchor === "start" ? "left" : (anchor === "end" ? "right" : "center")) + ";" +
      (halo ? "background:rgba(255,255,255,0.9);border-radius:3px;padding:0 3px;" : ""));
    div.appendChild(inner);
    var parts = s.split(/(\$[^$]+\$)/);
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i];
      if (!p) continue;
      var span = document.createElementNS(XHTML, "span");
      if (/^\$[^$]+\$$/.test(p)) {
        var src = p.slice(1, -1);
        span.setAttribute("style", "white-space:nowrap;display:inline-block;vertical-align:middle;line-height:1.1");
        if (typeof ctx.tex === "function") {
          try { ctx.tex(span, src, false); } catch (e) { span.textContent = src; }
        } else { span.textContent = src; }
      } else {
        appendBreakable(span, p);
      }
      inner.appendChild(span);
    }
    if (ctx.maths) ctx.maths.push(div);
    return fo;
  }
  // 数式を含む塊の地の文も、折り返しは label と同じ規則で決める（ブラウザに任せると熟語の途中で折る）。
  // 規則上よい切れ目（breakPenalty が小さい所）でだけ折れるように、その間を折らない小片にして <wbr> でつなぐ。
  // よい切れ目が 1 つも無い長い地の文は 1 片のまま（枠に収まらなければ fitMaths が字を小さくする）。
  function breakChunks(t) {
    var out = [], from = 0;
    for (var k = 1; k < t.length; k++) {
      var pen = breakPenalty(t, k, 12.5), a = t.charAt(k - 1), b = t.charAt(k);
      // よい切れ目: 助詞・読点・空白の後と開き括弧の前（pen < 0）、ひらがなから漢字・カタカナ・英数字へ移る境目。
      var good = pen < 0 || (pen < 1e5 && /[぀-ゟ]/.test(a) && /[一-鿿々゠-ヿA-Za-z0-9]/.test(b));
      if (good) { out.push(t.slice(from, k)); from = k; }
    }
    out.push(t.slice(from));
    return out;
  }
  // 空白は小片に入れず地の文のまま置く（nowrap の中の空白では折れないため。数式の前後の空白で折れるように）。
  function appendBreakable(span, t) {
    var runs = t.split(/(\s+)/);
    for (var r = 0; r < runs.length; r++) {
      var run = runs[r];
      if (!run) continue;
      if (/^\s+$/.test(run)) { span.appendChild(document.createTextNode(run)); continue; }
      var chunks = breakChunks(run);
      for (var i = 0; i < chunks.length; i++) {
        if (i) span.appendChild(document.createElementNS(XHTML, "wbr"));
        var c = document.createElementNS(XHTML, "span");
        c.setAttribute("style", "white-space:nowrap");
        c.textContent = chunks[i];
        span.appendChild(c);
      }
    }
  }
  // 数式の塊を枠に収める（字を段階的に小さくする）。DOM に付いていないとき（大きさが測れない）は何もしない。
  // 横のはみ出しは 2px まで見逃す（KaTeX の読み上げ用の隠し要素が 1〜2px 押し出すため）。
  // 字は 0.5px ずつ小さくし、下限は 7.5px（切れた式を出すよりは小さくする）。
  function fitMaths(list) {
    for (var i = 0; i < list.length; i++) {
      var div = list[i], fs = 12.5, guard = 0;
      if (!div.clientWidth) continue;
      while ((div.scrollWidth > div.clientWidth + 2 || div.scrollHeight > div.clientHeight + 1 ||
              overInner(div)) && fs > 7.5 && guard < 20) {
        fs -= 0.5; guard++;
        div.style.fontSize = fs + "px";
      }
    }
  }
  // 同じ役の文字（札の列・凡例の行 等）を、いちばん小さい字にそろえる（描いた後に 1 回）。
  function joinGroup(ctx, name, item) {
    if (!ctx.groups) return;
    if (!ctx.groups[name]) ctx.groups[name] = [];
    ctx.groups[name].push(item);
  }
  // 文字の側は「見た目の大きさ」で比べる: 数式だけの塊は KaTeX が 1.21 倍で描くので、指定の字の大きさ × 1.21 が見た目。
  // （指定の大きさで比べると、数式が枠に合わせて縮んだだけで隣の文字が数式より小さく見えた。）
  // 数式の側は従来どおり指定の大きさで比べる（文字に合わせて縮めるだけで、大きくはしない）。
  var KATEX_SCALE = 1.21;
  function unifyGroups(groups) {
    for (var name in groups) {
      if (!groups.hasOwnProperty(name)) continue;
      var items = groups[name], m = 99, mv = 99, i, it, px;
      for (i = 0; i < items.length; i++) {
        it = items[i];
        px = it.kind === "text" ? it.px : (parseFloat(it.div.style.fontSize) || 12.5);
        if (px < m) m = px;
        var vis = it.kind === "math" && it.pure ? px * KATEX_SCALE : px;
        if (vis < mv) mv = vis;
      }
      for (i = 0; i < items.length; i++) {
        it = items[i];
        if (it.kind === "text") {
          var mt = Math.max(mv, 10.5); // 文字は 10.5px より小さくしない
          if (it.px <= mt) continue;
          it.node.setAttribute("font-size", mt);
          var spans = it.node.childNodes;
          for (var q = 0; q < spans.length; q++) spans[q].setAttribute("y", it.y + (q - (it.n - 1) / 2) * mt * 1.22);
        } else if ((parseFloat(it.div.style.fontSize) || 12.5) > m) {
          it.div.style.fontSize = m + "px";
        }
      }
    }
  }
  function overInner(div) {
    var inner = div.firstChild;
    if (!inner || !inner.getBoundingClientRect) return false;
    var a = inner.getBoundingClientRect(), b = div.getBoundingClientRect();
    return a.width > b.width + 1 || a.height > b.height + 1;
  }
  function line(parent, x1, y1, x2, y2, o) {
    o = o || {};
    return el("line", { x1: x1, y1: y1, x2: x2, y2: y2, stroke: o.color || INK, "stroke-width": o.w || 1.5,
      "stroke-dasharray": o.dash || null, "stroke-linecap": "round", opacity: o.opacity || null }, parent);
  }
  function head(parent, x, y, ang, color, size) {
    size = size || 8;
    var a1 = ang + Math.PI * 0.85, a2 = ang - Math.PI * 0.85;
    el("polygon", { points: x + "," + y + " " + (x + size * Math.cos(a1)) + "," + (y + size * Math.sin(a1)) + " " +
      (x + size * Math.cos(a2)) + "," + (y + size * Math.sin(a2)), fill: color }, parent);
  }
  function arrow(parent, x1, y1, x2, y2, o) {
    o = o || {};
    var c = o.color || INK, size = o.size || 8;
    var ang = Math.atan2(y2 - y1, x2 - x1);
    var bx = x2 - Math.cos(ang) * size * 0.6, by = y2 - Math.sin(ang) * size * 0.6;
    var sx = x1, sy = y1;
    if (o.both) { sx = x1 + Math.cos(ang) * size * 0.6; sy = y1 + Math.sin(ang) * size * 0.6; }
    line(parent, sx, sy, bx, by, { color: c, w: o.w || 1.6, dash: o.dash });
    head(parent, x2, y2, ang, c, size);
    if (o.both) head(parent, x1, y1, ang + Math.PI, c, size);
  }
  // 二次ベジェの矢印
  function curveArrow(parent, x1, y1, cx, cy, x2, y2, o) {
    o = o || {};
    var c = o.color || INK, size = o.size || 8;
    var ang = Math.atan2(y2 - cy, x2 - cx);
    var bx = x2 - Math.cos(ang) * size * 0.6, by = y2 - Math.sin(ang) * size * 0.6;
    el("path", { d: "M" + x1 + "," + y1 + " Q" + cx + "," + cy + " " + bx + "," + by, fill: "none", stroke: c, "stroke-width": o.w || 1.6, "stroke-dasharray": o.dash || null }, parent);
    head(parent, x2, y2, ang, c, size);
  }
  function rect(parent, x, y, w, h, o) {
    o = o || {};
    return el("rect", { x: x, y: y, width: w, height: h, rx: o.rx === undefined ? 6 : o.rx, fill: o.fill || "#fff",
      "fill-opacity": o.fillOpacity || null, stroke: o.stroke || INK, "stroke-width": o.w || 1.4, "stroke-dasharray": o.dash || null, opacity: o.opacity || null }, parent);
  }
  // 箱 + 中の文字
  function box(ctx, parent, x, y, w, h, s, o) {
    o = o || {};
    var r = rect(parent, x, y, w, h, o);
    if (o.strike) {
      // 取り消しの斜線は札の枠の対角に 1 本通す（途切れさせない）。文字は白い縁取り（halo）で斜線の上に読めるまま置く。
      line(parent, x + 2, y + h - 2, x + w - 2, y + 2, { color: o.strike, w: 1.6, opacity: 0.6 });
      var mx = x + w + 2, my = y - 2;
      line(parent, mx - 4, my - 4, mx + 4, my + 4, { color: o.strike, w: 1.8 });
      line(parent, mx - 4, my + 4, mx + 4, my - 4, { color: o.strike, w: 1.8 });
    }
    label(ctx, parent, x + w / 2, y + h / 2, s, { maxW: w - 12, h: h - 4, color: o.textColor || INK, halo: !!o.strike, group: o.group });
    return r;
  }
  function strike(parent, x, y, w, h, color) {
    line(parent, x + 4, y + h - 5, x + w - 4, y + 5, { color: color || INK, w: 1.6, opacity: 0.8 });
  }
  function fnPath(fn, x0, x1, n, X, Y) {
    var d = "";
    for (var i = 0; i <= n; i++) {
      var u = x0 + (x1 - x0) * i / n;
      d += (i ? " L" : "M") + X(u).toFixed(1) + "," + Y(fn(u)).toFixed(1);
    }
    return d;
  }
  function path(parent, d, o) {
    o = o || {};
    return el("path", { d: d, fill: o.fill || "none", "fill-opacity": o.fillOpacity || null, stroke: o.stroke === undefined ? INK : o.stroke,
      "stroke-width": o.w || 1.8, "stroke-dasharray": o.dash || null, "stroke-linejoin": "round", "stroke-linecap": "round", opacity: o.opacity || null }, parent);
  }
  function dot(parent, x, y, r, fill, o) {
    o = o || {};
    return el("circle", { cx: x, cy: y, r: r, fill: fill, stroke: o.stroke || null, "stroke-width": o.w || null, opacity: o.opacity || null }, parent);
  }
  // 座標平面: u,v ∈ [0,1]
  function plot(parent, x0, y0, x1, y1) {
    return {
      X: function (u) { return x0 + u * (x1 - x0); },
      Y: function (v) { return y1 - v * (y1 - y0); },
      x0: x0, y0: y0, x1: x1, y1: y1
    };
  }
  function axes(ctx, parent, P, xname, yname) {
    arrow(parent, P.x0, P.y1, P.x1 + 6, P.y1, { color: MID, w: 1.2, size: 7 });
    arrow(parent, P.x0, P.y1, P.x0, P.y0 - 6, { color: MID, w: 1.2, size: 7 });
    if (xname) label(ctx, parent, P.x1 + 4, P.y1 + 20, xname, { anchor: "end", maxW: 170, color: MID, h: 30 });
    if (yname) label(ctx, parent, P.x0 + 10, P.y0 - 4, yname, { anchor: "start", maxW: 200, color: MID, h: 24, lines: 1 });
  }
  // 凡例（右の列）
  function Legend(ctx, parent, x, y, step) {
    this.ctx = ctx; this.g = parent; this.x = x; this.y = y; this.step = step || 38;
  }
  Legend.prototype.row = function (s, icon) {
    s = str(s);
    if (!s) return;
    var cy = this.y + 14;
    icon(this.g, this.x, cy);
    label(this.ctx, this.g, this.x + 38, cy, s, { anchor: "start", maxW: 124, h: this.step - 4, group: "legend" });
    this.y += this.step;
  };
  function iconLine(o) { return function (g, x, y) { line(g, x, y, x + 30, y, o); }; }
  function iconDot(fill, r) { return function (g, x, y) { dot(g, x + 15, y, r || 4, fill); }; }
  function iconSwatch(color) { return function (g, x, y) { rect(g, x + 2, y - 8, 26, 16, { fill: color, fillOpacity: 0.14, stroke: color, w: 1.2, rx: 2 }); }; }

  /* ---------- 型 ---------- */
  var T = {};

  T.approx_window = function (ctx, g, L, opt) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    var shape = (opt && opt.shape) || "line";
    var anchor = (opt && opt.anchor) || "inside";
    var f, u0, w, f0, d1, d2, a, gauss = null;
    if (anchor === "peak") {
      // 元の曲線は山。帯と接点を山の頂点に置く。
      u0 = 0.45;
      if (shape === "curve") {
        // 頂点で同じ高さ・同じ曲がりの山（破線）と、裾の重さが左右で違う元の山（実線）。帯の中では重なり、両側の裾で外れる。
        var sg = 0.11;
        // 帯の中（|t| ≤ w）では山と同じ形。帯の外へ出た分だけ裾の重さを左右で変える（帯の中では重なる）。
        f = function (u) { var t = u - u0, s0 = t - Math.max(-w, Math.min(w, t)), den = Math.max(0.05, 1 + 3.5 * s0); return 0.03 + 0.9 * Math.exp(-t * t / (2 * sg * sg) / den); };
        gauss = function (u) { var t = u - u0; return 0.03 + 0.9 * Math.exp(-t * t / (2 * sg * sg)); };
        w = 0.08;
      } else {
        f = function (u) { var t = (u - u0) / 0.56; return Math.abs(t) >= 1 ? 0.06 : 0.06 + 0.84 * Math.cos(t * Math.PI / 2); };
        w = shape === "chord" ? 0.13 : 0.1;
      }
      f0 = f(u0); d1 = 0;
      var hh = 0.002; d2 = (f(u0 + hh) - 2 * f0 + f(u0 - hh)) / (hh * hh);
    } else if (anchor === "origin") {
      // 横軸の 0（縦軸の位置）のまわり。縦軸は帯の中央を通る。
      u0 = 0.5;
      f = function (u) { var t = u - u0; return 0.42 + 0.55 * t + 1.0 * t * t; };
      f0 = 0.42; d1 = 0.55; d2 = 2.0;
      w = shape === "curve" ? 0.15 : (shape === "chord" ? 0.15 : 0.11);
    } else {
      // 曲がり方の向きが一定の曲線（変曲点を持たない範囲）。接線は帯の中の 1 点でだけ曲線に触れる。
      f = function (u) { return 0.1 + 0.78 * Math.sin(2.6 * u); };
      var df = function (u, k) { // k 階の導関数
        var A = 0.78, ww = 2.6, ph = [Math.sin, Math.cos, function (x) { return -Math.sin(x); }, function (x) { return -Math.cos(x); }][k % 4];
        return A * Math.pow(ww, k) * ph(ww * u) + (k === 0 ? 0.1 : 0);
      };
      u0 = shape === "flat" ? Math.PI / (2 * 2.6) : (shape === "curve" ? 0.42 : (shape === "periodic" ? 0.3 : 0.3));
      w = shape === "flat" ? 0.1 : (shape === "curve" ? 0.16 : (shape === "chord" ? 0.17 : (shape === "periodic" ? 0.14 : 0.11)));
      f0 = f(u0); d1 = df(u0, 1); d2 = df(u0, 2);
    }
    a = function (u) {
      var t = u - u0;
      if (shape === "flat") return f0;
      if (shape === "curve") return gauss ? gauss(u) : f0 + d1 * t + d2 * t * t / 2;
      if (shape === "chord") { var fa = f(u0 - w), fb = f(u0 + w); return fa + (fb - fa) * (u - (u0 - w)) / (2 * w); }
      if (shape === "periodic") { var lo = u0 - w, per = 2 * w, m = (u - lo) % per; if (m < 0) m += per; return f(lo + m); }
      return f0 + d1 * t;
    };
    var bl = P.X(u0 - w), br = P.X(u0 + w);
    rect(g, bl, P.y0, br - bl, P.y1 - P.y0, { fill: c, fillOpacity: 0.14, stroke: "none", rx: 0 });
    line(g, bl, P.y0, bl, P.y1, { color: c, w: 1, dash: "3 3" });
    line(g, br, P.y0, br, P.y1, { color: c, w: 1, dash: "3 3" });
    if (anchor === "origin") {
      arrow(g, P.x0, P.y1, P.x1 + 6, P.y1, { color: MID, w: 1.2, size: 7 });
      arrow(g, P.X(u0), P.y1, P.X(u0), P.y0 + 2, { color: MID, w: 1.2, size: 7 });
      var z0 = el("text", { x: P.X(u0), y: P.y1 + 11, "font-size": 11, "font-family": FONT, fill: MID, "text-anchor": "middle", "dominant-baseline": "central" }, g);
      z0.textContent = "0";
      if (L.x) label(ctx, g, P.x1 + 4, P.y1 + 20, L.x, { anchor: "end", maxW: 150, color: MID, h: 30 });
    } else {
      axes(ctx, g, P, L.x);
    }
    path(g, fnPath(f, 0.02, 0.98, 120, P.X, P.Y), { w: 2.2 });
    var dd = "", pen = false, prev = null;
    for (var i = 0; i <= 160; i++) {
      var u = 0.03 + 0.94 * i / 160, v = a(u);
      if (v < -0.02 || v > 1.06) { pen = false; continue; }
      if (prev !== null && Math.abs(v - prev) > 0.08) pen = false; // くり返しの継ぎ目は線をつながない
      dd += (pen ? " L" : " M") + P.X(u).toFixed(1) + "," + P.Y(v).toFixed(1); pen = true; prev = v;
    }
    path(g, dd, { stroke: c, w: 2.2, dash: "7 5" });
    if (shape === "chord") {
      dot(g, bl, P.Y(f(u0 - w)), 5, "#fff", { stroke: c, w: 2.2 });
      dot(g, br, P.Y(f(u0 + w)), 5, "#fff", { stroke: c, w: 2.2 });
    } else if (shape === "line" || shape === "flat" || (shape === "curve" && anchor !== "inside")) {
      dot(g, P.X(u0), P.Y(f0), 4.5, "#fff", { stroke: c, w: 2.2 });
    }
    label(ctx, g, (bl + br) / 2, 11, L.window, { maxW: 200, color: c, halo: true });
    // 帯の外で 2 本が離れている所に、2 本の間の幅を示す両向きの矢印（「外では離れる」の印）。
    // 凡例の 3 行目は同じ矢印を実線と破線の間に描く（絵の中の矢印と同じ形で対応が分かる）。
    // periodic は「外では帯の中の形をくり返す」ので、矢印ではなく従来どおりくり返しの印（凡例）で示す。
    var gapAt = shape === "periodic" ? null : outsideGap(f, a, u0, w, P);
    var gaps = gapAt ? (gapAt.other && anchor === "peak" ? [gapAt, gapAt.other] : [gapAt]) : [];
    for (var gi = 0; gi < gaps.length; gi++) arrow(g, gaps[gi].x, gaps[gi].ya, gaps[gi].x, gaps[gi].yb, { both: true, color: c, w: 1.6, size: gaps[gi].gap < 20 ? 5 : 6 });
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.exact, iconLine({ w: 2.2 }));
    lg.row(L.approx, iconLine({ color: c, w: 2.2, dash: "7 5" }));
    lg.row(L.outside, shape === "periodic" ?
      function (gg, x, y) { path(gg, "M" + x + "," + (y + 7) + " L" + (x + 13) + "," + (y - 7) + " M" + (x + 15) + "," + (y + 7) + " L" + (x + 28) + "," + (y - 7), { stroke: c, w: 1.8, dash: "4 3" }); } :
      function (gg, x, y) {
      // 絵の中に矢印が無いとき（2 本の差が小さすぎる）は印を描かず、言葉だけ置く。
      if (!gapAt) return;
      line(gg, x, y - 9, x + 30, y - 9, { w: 1.6 });
      line(gg, x, y + 9, x + 30, y + 9, { color: c, w: 1.6, dash: "4 3" });
      arrow(gg, x + 15, y - 7, x + 15, y + 7, { both: true, color: c, w: 1.5, size: 6 });
    });
  };
  // 帯の外で、実線 f と破線 a の縦の差がはっきり見える最初の位置（帯の端から外へ向かって探す。右を先に）。
  // 見つからなければ null（絵の中の矢印を描かず、凡例も矢印のない印にする）。periodic には使わない。
  function outsideGap(f, a, u0, w, P) {
    // 各側で「差が 30px に届く最初の位置」、届かなければその側で差が最大の位置。右を先に（差が 16px 以上なら右）。
    var sides = [1, -1], found = [];
    for (var si = 0; si < 2; si++) {
      var dir = sides[si], first = null, best = null;
      for (var k = 2; k <= 80; k++) {
        var u = u0 + dir * (w + 0.012 * k);
        if (u < 0.04 || u > 0.96) break;
        var vf = f(u), va = a(u);
        if (vf < 0.02 || vf > 1.04 || va < 0.02 || va > 1.04) continue;
        var yf = P.Y(vf), ya = P.Y(va), gap = Math.abs(yf - ya);
        var cand = { x: P.X(u), ya: Math.min(yf, ya) + 2.5, yb: Math.max(yf, ya) - 2.5, gap: gap };
        if (gap >= 30) { first = cand; break; }
        if (!best || gap > best.gap) best = cand;
      }
      found.push(first || best);
    }
    var r = found[0], l = found[1], pick = null;
    if (r && r.gap >= 14) pick = r;
    else if (l && l.gap >= 14) pick = l;
    // 両側とも離れていく（山の頂点に帯がある 等）ときは、反対側にも同じ矢印を置く
    if (pick && pick === r && l && l.gap >= 14) pick.other = l;
    return pick;
  }


  T.limit_arrow = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    axes(ctx, g, P);
    // 族の曲線は互いに交わらない（同じ横の位置ではパラメータの大きい曲線ほど上）。極限の太線へ上から近づく。
    var amps = [0.5, 0.28, 0.12], cols = ["#cbd2da", GRAY, MID];
    function base(u) { return 0.16 + 0.42 * u; }
    function bump(u) { return 0.64 + 0.36 * Math.sin(u * 6.2 + 0.4); } // 0.28〜1.0（0 にならない）
    function fam(A) { return function (u) { return base(u) + A * bump(u) * (1 - 0.3 * u); }; }
    for (var i = 0; i < 3; i++) path(g, fnPath(fam(amps[i]), 0.02, 0.97, 90, P.X, P.Y), { stroke: cols[i], w: 1.6 });
    path(g, fnPath(base, 0.02, 0.97, 4, P.X, P.Y), { stroke: c, w: 4 });
    // 曲線から太線へ近づく矢印（族の外側から内側へ）
    var ux = 0.2, yTop = P.Y(fam(amps[0])(ux));
    arrow(g, P.X(ux), yTop - 2, P.X(ux), P.Y(base(ux)) - 2.5, { color: INK, w: 1.4, size: 7 });
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.family, function (gg, x, y) { line(gg, x, y - 6, x + 30, y - 6, { color: "#cbd2da" }); line(gg, x, y, x + 30, y, { color: GRAY }); line(gg, x, y + 6, x + 30, y + 6, { color: MID }); });
    lg.row(L.limit, iconLine({ color: c, w: 4 }));
    // 凡例の矢印は絵の中と同じ向き（上から下へ・曲線の族から極限の太線へ）。
    lg.row(L.param, function (gg, x, y) { arrow(gg, x + 15, y - 9, x + 15, y + 8, { color: INK, w: 1.4, size: 7 }); });
  };

  T.terms_drop = function (ctx, g, L) {
    var c = ctx.color;
    // rhs = 等号の右辺（任意）。あれば列の最後に「=」と右辺の札を置く（右辺は落とさない — 細い実線の枠）。
    // 右辺があるときの項は 4 個まで（契約の slot_counts "5-rhs"。札が 6 枚並ぶと札が狭すぎて読めない）。
    var rhs = str(L.rhs);
    var terms = arr(L.terms, rhs ? 4 : 5), n = terms.length;
    if (n < 2) { while (terms.length < 3) terms.push(""); n = terms.length; }
    var df = parseInt(L.drop_from, 10);
    if (!(df >= 2 && df <= n)) df = n;
    var slots = n + (rhs ? 1 : 0);
    var gap = 24, cw = Math.min(110, (500 - (slots - 1) * gap) / slots);
    var total = slots * cw + (slots - 1) * gap, x = (W - total) / 2, y = 34, ch = 50;
    var xs = [];
    for (var i = 0; i < n; i++) {
      var keep = i < df - 1;
      xs.push(x);
      if (keep) box(ctx, g, x, y, cw, ch, terms[i], { w: 2.6, group: "terms" });
      else {
        box(ctx, g, x, y, cw, ch, terms[i], { stroke: GRAY, w: 1.2, dash: "4 3", textColor: "#7b8794", strike: c, group: "terms" });
      }
      if (i < n - 1) label(ctx, g, x + cw + gap / 2, y + ch / 2, "+", { maxW: 20, color: i < df - 2 ? INK : GRAY });
      x += cw + gap;
    }
    if (rhs) {
      label(ctx, g, x - gap / 2, y + ch / 2, "=", { maxW: 20 });
      box(ctx, g, x, y, cw, ch, rhs, { w: 1.6, group: "terms" });
    }
    function brace(x1, x2, yy, color) {
      var m = (x1 + x2) / 2;
      path(g, "M" + x1 + "," + yy + " q0,10 10,10 L" + (m - 8) + "," + (yy + 10) + " q8,0 8,8 q0,-8 8,-8 L" + (x2 - 10) + "," + (yy + 10) + " q10,0 10,-10", { stroke: color, w: 1.5 });
    }
    var by = y + ch + 10;
    var kx1 = xs[0], kx2 = xs[df - 2] + cw, dx1 = xs[df - 1], dx2 = xs[n - 1] + cw;
    brace(kx1, kx2, by, INK);
    brace(dx1, dx2, by, c);
    label(ctx, g, (kx1 + kx2) / 2, by + 38, L.keep, { maxW: Math.max(110, kx2 - kx1), weight: "bold" });
    label(ctx, g, (dx1 + dx2) / 2, by + 38, L.drop, { maxW: Math.max(110, dx2 - dx1), color: c });
  };

  T.tangent_slope = function (ctx, g, L, opt) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    var origin = opt && opt.anchor === "origin";
    var f, u0;
    if (origin) {
      // 点は横軸の 0（縦軸の位置）。縦軸は点を通る。
      u0 = 0.45;
      f = function (u) { var t = u - u0; return 0.4 + 0.7 * t + 0.9 * t * t; };
      arrow(g, P.x0, P.y1, P.x1 + 6, P.y1, { color: MID, w: 1.2, size: 7 });
      arrow(g, P.X(u0), P.y1, P.X(u0), P.y0 + 2, { color: MID, w: 1.2, size: 7 });
      var z0 = el("text", { x: P.X(u0), y: P.y1 + 11, "font-size": 11, "font-family": FONT, fill: MID, "text-anchor": "middle", "dominant-baseline": "central" }, g);
      z0.textContent = "0";
      if (L.x) label(ctx, g, P.x1 + 4, P.y1 + 20, L.x, { anchor: "end", maxW: 150, color: MID, h: 30 });
    } else {
      u0 = 0.55;
      f = function (u) { return 0.08 + 0.95 * u * u * (1.15 - 0.4 * u); };
      axes(ctx, g, P, L.x);
    }
    var h = 0.0005, f0 = f(u0), d = (f(u0 + h) - f(u0 - h)) / (2 * h);
    path(g, fnPath(f, 0.02, 0.97, 80, P.X, P.Y), { w: 2.2 });
    var t = function (u) { return f0 + d * (u - u0); };
    var ua = u0 - 0.3, ub = u0 + 0.31;
    path(g, "M" + P.X(ua) + "," + P.Y(t(ua)) + " L" + P.X(ub) + "," + P.Y(t(ub)), { stroke: c, w: 2.2 });
    var u1 = u0 + 0.18;
    path(g, "M" + P.X(u0) + "," + P.Y(f0) + " L" + P.X(u1) + "," + P.Y(f0) + " L" + P.X(u1) + "," + P.Y(t(u1)) + " Z",
      { stroke: c, w: 1.2, fill: c, fillOpacity: 0.14, dash: "3 2" });
    dot(g, P.X(u0), P.Y(f0), 5, "#fff", { stroke: INK, w: 2.2 });
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.curve, iconLine({ w: 2.2 }));
    lg.row(L.tangent, iconLine({ color: c, w: 2.2 }));
    lg.row(L.point, function (gg, x, y) { dot(gg, x + 15, y, 5, "#fff", { stroke: INK, w: 2.2 }); });
  };

  var SCAT = [[0.05, 0.62], [0.09, 0.38], [0.14, 0.55], [0.18, 0.72], [0.22, 0.44], [0.26, 0.3], [0.3, 0.6], [0.34, 0.52],
    [0.38, 0.77], [0.42, 0.4], [0.46, 0.58], [0.5, 0.26], [0.54, 0.66], [0.58, 0.47], [0.62, 0.7], [0.66, 0.35],
    [0.7, 0.55], [0.74, 0.8], [0.78, 0.43], [0.82, 0.62], [0.86, 0.29], [0.9, 0.57], [0.94, 0.68]];

  T.points_mean = function (ctx, g, L, opt) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    var varied = opt && opt.weights === "varied";
    var curve = opt && opt.samples === "curve";
    axes(ctx, g, P, L.x);
    var i, m;
    if (curve) {
      // 場所ごとに続けて変わる量（1 本の曲線）と、その平均の水平線。曲線と平均線の間を薄く塗る。
      var fq = function (u) { return 0.5 + 0.2 * Math.sin(u * 9.5 + 0.3) + 0.1 * Math.sin(u * 23 + 1.1) + 0.06 * Math.sin(u * 41); };
      var sum = 0, N = 200;
      for (i = 0; i <= N; i++) sum += fq(0.02 + 0.96 * i / N);
      m = sum / (N + 1);
      var dd = fnPath(fq, 0.02, 0.98, 160, P.X, P.Y) + " L" + P.X(0.98) + "," + P.Y(m) + " L" + P.X(0.02) + "," + P.Y(m) + " Z";
      path(g, dd, { stroke: "none", fill: GRAY, fillOpacity: 0.18 });
      line(g, P.X(0.02), P.Y(m), P.X(0.98), P.Y(m), { color: c, w: 3.5 });
      path(g, fnPath(fq, 0.02, 0.98, 160, P.X, P.Y), { w: 2 });
      var lg0 = new Legend(ctx, g, 350, 22);
      lg0.row(L.samples, iconLine({ w: 2 }));
      lg0.row(L.mean, iconLine({ color: c, w: 3.5 }));
      return;
    }
    // 重み（varied のときだけ点の大きさで示す。重い点ほど低い所に多い = 重み付きの平均は単純な平均より下に来る）
    var sw = 0, sy = 0, s0 = 0, wts = [];
    for (i = 0; i < SCAT.length; i++) {
      var yv = SCAT[i][1], r = (0.8 - yv) / 0.54;
      var wi = varied ? 0.35 + 2.9 * r * r : 1;
      wts.push(wi); sw += wi; sy += wi * yv; s0 += yv;
    }
    m = sy / sw;
    var plain = s0 / SCAT.length;
    // 平均からのずれ（全部の点に薄く同じように）
    for (i = 0; i < SCAT.length; i++) line(g, P.X(SCAT[i][0]), P.Y(SCAT[i][1]), P.X(SCAT[i][0]), P.Y(m), { color: LIGHT, w: 1.2 });
    if (varied && str(L.unweighted)) line(g, P.X(0.02), P.Y(plain), P.X(0.98), P.Y(plain), { color: GRAY, w: 1.6, dash: "6 4" });
    line(g, P.X(0.02), P.Y(m), P.X(0.98), P.Y(m), { color: c, w: 3.5 });
    for (i = 0; i < SCAT.length; i++) dot(g, P.X(SCAT[i][0]), P.Y(SCAT[i][1]), varied ? 1.5 + 1.7 * wts[i] : 3.6, INK, varied ? { opacity: 0.85 } : null);
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.samples, varied ? function (gg, x, y) { dot(gg, x + 6, y, 2.4, INK); dot(gg, x + 15, y, 3.8, INK); dot(gg, x + 26, y, 5.4, INK); } : iconDot(INK, 3.6));
    lg.row(L.mean, iconLine({ color: c, w: 3.5 }));
    if (varied) lg.row(L.unweighted, iconLine({ color: GRAY, w: 1.6, dash: "6 4" }));
  };

  T.points_fit = function (ctx, g, L, opt) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    axes(ctx, g, P, L.x);
    function f(u) { return 0.12 + 0.75 * (1 - Math.exp(-3.2 * u)); }
    var noise = [0.05, -0.06, 0.07, -0.03, 0.06, -0.07, 0.03, -0.05, 0.06, -0.02, 0.05, -0.06, 0.04, -0.04];
    path(g, fnPath(function (u) { return 0.1 + 0.8 * u; }, 0.02, 0.97, 4, P.X, P.Y), { stroke: GRAY, w: 1.4, dash: "5 4" });
    path(g, fnPath(function (u) { return 0.5 + 0.32 * Math.sin(u * 6.5 - 1.4); }, 0.02, 0.97, 80, P.X, P.Y), { stroke: GRAY, w: 1.4, dash: "5 4" });
    path(g, fnPath(f, 0.02, 0.97, 80, P.X, P.Y), { stroke: c, w: 2.6 });
    var resid = opt && opt.residuals === "vertical";
    for (var i = 0; i < noise.length; i++) {
      var u = 0.05 + i * 0.068;
      if (resid) line(g, P.X(u), P.Y(f(u) + noise[i]), P.X(u), P.Y(f(u)), { color: c, w: 1.6 });
      dot(g, P.X(u), P.Y(f(u) + noise[i]), 3.6, INK);
    }
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.data, iconDot(INK, 3.6));
    lg.row(L.model, iconLine({ color: c, w: 2.6 }));
    lg.row(L.others, iconLine({ color: GRAY, w: 1.4, dash: "5 4" }));
    if (resid) lg.row(L.residual, function (gg, x, y) { line(gg, x + 15, y - 9, x + 15, y + 6, { color: c, w: 1.6 }); dot(gg, x + 15, y - 9, 3.2, INK); });
  };

  T.area_integral = function (ctx, g, L, opt) {
    // 塗る範囲は 横軸の下の括弧でも示し、括弧から右の箱へ矢印（矢印は曲線と交わらない）。
    var c = ctx.color, P = plot(g, 26, 22, 250, 132);
    var range = (opt && opt.range) || "finite";
    var f, ua, ub, yAxisU = 0, openL = false, openR = false;
    if (range === "to_infinity") {
      // 0（縦軸）から ∞ まで。曲線は縦軸の上で 0 でない値から始まり、右へ 0 に近づく。
      f = function (u) { return (0.7 + 5.2 * u) * Math.exp(-u / 0.2) + 0.015; };
      ua = 0; ub = 0.99; openR = true;
    } else if (range === "tail") {
      // 閾値（縦線）より上の裾だけ。
      f = function (u) { return 0.04 + 0.84 * Math.exp(-Math.pow((u - 0.3) / 0.2, 2)); };
      ua = 0.52; ub = 0.99; openR = true;
    } else if (range === "whole") {
      // 両側とも無限の先まで（縦軸は中央）。
      f = function (u) { return 0.03 + 0.84 * Math.exp(-Math.pow((u - 0.5) / 0.17, 2)); };
      ua = 0.01; ub = 0.99; openL = true; openR = true; yAxisU = 0.5;
    } else {
      f = function (u) { return 0.05 + 0.82 * Math.exp(-Math.pow((u - 0.45) / 0.19, 2)); };
      ua = 0.14; ub = 0.78;
    }
    var d = fnPath(f, ua, ub, 70, P.X, P.Y) + " L" + P.X(ub) + "," + P.y1 + " L" + P.X(ua) + "," + P.y1 + " Z";
    path(g, d, { stroke: "none", fill: c, fillOpacity: 0.14 });
    if (!openL && ua > 0) line(g, P.X(ua), P.y1, P.X(ua), P.Y(f(ua)), { color: c, w: 1.4 });
    if (!openR) line(g, P.X(ub), P.y1, P.X(ub), P.Y(f(ub)), { color: c, w: 1.4 });
    arrow(g, P.x0, P.y1, P.x1 + 6, P.y1, { color: MID, w: 1.2, size: 7 });
    arrow(g, P.X(yAxisU), P.y1, P.X(yAxisU), P.y0 - 6, { color: MID, w: 1.2, size: 7 });
    if (yAxisU > 0 || range === "to_infinity") {
      var z0 = el("text", { x: P.X(yAxisU), y: P.y1 + 10, "font-size": 11, "font-family": FONT, fill: MID, "text-anchor": "middle", "dominant-baseline": "central" }, g);
      z0.textContent = "0";
      if (range === "to_infinity") z0.setAttribute("x", P.X(0) - 8);
    }
    path(g, fnPath(f, range === "to_infinity" ? 0 : 0.02, 0.99, 100, P.X, P.Y), { w: 2.2 });
    if (L.x) label(ctx, g, P.x1 + 10, P.y1 - 16, L.x, { anchor: "start", maxW: 76, color: MID, h: 26 });
    // 横軸の下の括弧（塗った範囲）。開いた側は矢印と ∞。
    var by = P.y1 + 22, xa = P.X(ua), xb = P.X(ub);
    if (openL) { arrow(g, xa + 16, by, xa - 2, by, { color: c, w: 1.4, size: 6 }); }
    else line(g, xa, by - 5, xa, by, { color: c, w: 1.4 });
    if (openR) { arrow(g, xb - 16, by, xb + 2, by, { color: c, w: 1.4, size: 6 }); }
    else line(g, xb, by - 5, xb, by, { color: c, w: 1.4 });
    line(g, openL ? xa + 14 : xa, by, openR ? xb - 14 : xb, by, { color: c, w: 1.4 });
    function inf(x, y, s) { var t = el("text", { x: x, y: y, "font-size": 14, "font-family": FONT, fill: c, "text-anchor": "middle", "dominant-baseline": "central" }, g); t.textContent = s; }
    if (openR) inf(xb + 12, by, "∞");
    if (openL) inf(xa - 13, by, "−∞");
    var mx = (xa + xb) / 2;
    curveArrow(g, mx, by + 3, mx + 40, 184, 336, 160, { w: 1.8 });
    box(ctx, g, 340, 120, 166, 56, L.result, { w: 2.6 });
    var lg = new Legend(ctx, g, 340, 14);
    lg.row(L.integrand, iconLine({ w: 2.2 }));
    lg.row(L.area, iconSwatch(c));
  };

  T.interval_domain = function (ctx, g, L) {
    var c = ctx.color, y = 92, a = 180, b = 340;
    function hatch(x1, x2) {
      for (var x = x1; x < x2 - 2; x += 9) line(g, x, y + 12, Math.min(x + 12, x2), y - 12 + Math.max(0, x + 12 - x2), { color: "#c3cbd4", w: 1 });
    }
    hatch(26, a - 8); hatch(b + 8, 488);
    arrow(g, 18, y, 504, y, { color: MID, w: 1.4, size: 8 });
    line(g, a, y, b, y, { color: c, w: 9 });
    function mark(x) { line(g, x, y - 16, x, y + 16, { w: 2.4 }); dot(g, x, y, 5, "#fff", { stroke: INK, w: 2.2 }); }
    mark(a); mark(b);
    label(ctx, g, (a + b) / 2, 58, L.allowed, { maxW: 220, color: c, weight: "bold" });
    var bt = str(L.boundary);
    if (bt) {
      label(ctx, g, (a + b) / 2, 140, bt, { maxW: 140 });
      line(g, (a + b) / 2 - 50, 128, a + 3, y + 18, { color: GRAY, w: 1 });
      line(g, (a + b) / 2 + 50, 128, b - 3, y + 18, { color: GRAY, w: 1 });
    }
    label(ctx, g, 95, 132, L.outside, { maxW: 140, color: MID });
    label(ctx, g, 425, 132, L.outside, { maxW: 140, color: MID });
    label(ctx, g, 506, 176, L.x, { anchor: "end", maxW: 200, color: MID });
  };

  T.slot_insert = function (ctx, g, L) {
    var c = ctx.color;
    // 空欄のある式
    rect(g, 10, 84, 178, 72, { w: 1.6 });
    label(ctx, g, 70, 120, L.host, { maxW: 112, h: 60 });
    rect(g, 132, 106, 46, 28, { fill: "#fff", stroke: c, w: 1.6, dash: "4 3", rx: 3 });
    // 札
    box(ctx, g, 90, 10, 150, 44, L.piece, { fill: c, fillOpacity: 0.14, stroke: c, w: 1.8 });
    arrow(g, 155, 56, 155, 102, { color: c, w: 1.8 });
    // 埋まった式
    arrow(g, 194, 120, 320, 120, { w: 1.8 });
    label(ctx, g, 257, 146, L.note, { maxW: 108, color: MID, h: 30 });
    rect(g, 326, 84, 184, 72, { w: 2.6 });
    label(ctx, g, 388, 120, L.result, { maxW: 118, h: 60 });
    rect(g, 454, 106, 46, 28, { fill: c, fillOpacity: 0.14, stroke: c, w: 1.6, rx: 3 });
  };

  T.relabel_axes = function (ctx, g, L) {
    // 同じ量を、左は元の変数で、右は新しい変数で描く。変数の対応は一様でないので、右の曲線は伸び縮みした形になる。
    // 対応する点（山の頂と 2 か所）に同じ印と、軸へ下ろす点線。目盛りは対応する点の位置にだけ置く
    // （点線の足と目盛りが一致する。左右で目盛りの間隔が違うことが、変数の対応が一様でないことを示す）。
    var c = ctx.color;
    function f(x) { return 0.15 + 0.7 * Math.exp(-Math.pow((x - 0.35) / 0.18, 2)) + 0.1 * x; }
    function xOf(u) { return Math.pow(u, 1.9); }          // 新しい変数 u → 元の変数 x
    function uOf(x) { return Math.pow(x, 1 / 1.9); }
    function panel(x0, x1, fn) {
      var P = plot(g, x0, 26, x1, 136);
      arrow(g, P.x0, P.y1, P.x1 + 6, P.y1, { color: MID, w: 1.2, size: 7 });
      arrow(g, P.x0, P.y1, P.x0, P.y0 - 6, { color: MID, w: 1.2, size: 7 });
      path(g, fnPath(fn, 0.03, 0.95, 90, P.X, P.Y), { w: 2.2 });
      return P;
    }
    var A = panel(22, 206, f);
    var B = panel(314, 498, function (u) { return f(xOf(u)); });
    var marks = [0.2, 0.35, 0.62];
    for (var k = 0; k < marks.length; k++) {
      var xm = marks[k], um = uOf(xm);
      dot(g, A.X(xm), A.Y(f(xm)), k === 1 ? 5 : 3.8, c);
      dot(g, B.X(um), B.Y(f(xm)), k === 1 ? 5 : 3.8, c);
      line(g, A.X(xm), A.Y(f(xm)) + 6, A.X(xm), A.y1, { color: c, w: 1, dash: "2 3", opacity: 0.7 });
      line(g, B.X(um), B.Y(f(xm)) + 6, B.X(um), B.y1, { color: c, w: 1, dash: "2 3", opacity: 0.7 });
      line(g, A.X(xm), A.y1, A.X(xm), A.y1 + 5, { color: MID, w: 1.3 });
      line(g, B.X(um), B.y1, B.X(um), B.y1 + 5, { color: MID, w: 1.3 });
    }
    arrow(g, 222, 64, 300, 64, { both: true, w: 1.8 });
    label(ctx, g, 261, 92, L.rule, { maxW: 96 });
    if (L.y) { label(ctx, g, A.x0 + 8, 12, L.y, { anchor: "start", maxW: 140, color: MID, lines: 1, h: 20 }); label(ctx, g, B.x0 + 8, 12, L.y, { anchor: "start", maxW: 140, color: MID, lines: 1, h: 20 }); }
    label(ctx, g, 210, 154, L.old_var, { anchor: "end", maxW: 180, color: MID });
    label(ctx, g, 502, 154, L.new_var, { anchor: "end", maxW: 180, color: c });
    label(ctx, g, 260, 178, L.same, { maxW: 300 });
  };

  T.two_forms = function (ctx, g, L, opt) {
    var rel = (opt && opt.relation) || "define";
    box(ctx, g, 20, 34, 206, 72, L.form_a, { w: 1.8 });
    box(ctx, g, 294, 34, 206, 72, L.form_b, { w: 1.8 });
    var t = el("text", { x: 260, y: 70, "font-size": rel === "equivalent" ? 26 : 30, "font-family": FONT, fill: INK, "text-anchor": "middle", "dominant-baseline": "central" }, g);
    t.textContent = rel === "equal" ? "=" : (rel === "equivalent" ? "⇔" : "≡");
    path(g, "M123,110 L123,134 L397,134 L397,110", { stroke: ctx.color, w: 2 });
    label(ctx, g, 260, 160, L.same, { maxW: 300, h: 36 });
  };

  T.intersect_lines = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 156);
    axes(ctx, g, P, L.x, L.y);
    function l1(u) { return 0.08 + 0.8 * u; }
    function l2(u) { return 0.72 - 0.55 * u; }
    path(g, "M" + P.X(0.04) + "," + P.Y(l1(0.04)) + " L" + P.X(0.96) + "," + P.Y(l1(0.96)), { w: 2.2 });
    path(g, "M" + P.X(0.04) + "," + P.Y(l2(0.04)) + " L" + P.X(0.96) + "," + P.Y(l2(0.96)), { w: 2.2, dash: "7 5" });
    var ui = (0.72 - 0.08) / 1.35, ix = P.X(ui), iy = P.Y(l1(ui));
    dot(g, ix, iy, 9, c, { opacity: 0.25 });
    dot(g, ix, iy, 5, c);
    // 交点の名前は交点の上（2 本の線に挟まれた、上へ開いた所）に置く
    label(ctx, g, ix + 8, iy - 40, L.solution, { maxW: 132, h: 34, color: c, weight: "bold" });
    if (str(L.solution)) line(g, ix, iy - 24, ix, iy - 11, { color: c, w: 1.2 });
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.eq1, iconLine({ w: 2.2 }));
    lg.row(L.eq2, iconLine({ w: 2.2, dash: "7 5" }));
  };

  T.ladder_orders = function (ctx, g, L, opt) {
    var c = ctx.color;
    // feed: previous = 1 つ下の段の札からだけ矢印（既定）/ all_lower = それより下のすべての段の札から矢印。
    var allLower = !!(opt && opt.feed === "all_lower");
    var steps = arr(L.steps, 4), n = steps.length;
    if (n < 2) { steps = ["", "", ""]; n = 3; }
    var ct = str(L.carry);
    var x0 = 16, x1 = 504, wStep = (x1 - x0) / n, base = 180, top = ct ? 44 : 22;
    var chh = 50, rise = Math.min(46, (base - top - chh - 10) / (n - 1));
    // 階段: 段の上面に札がちょうど乗る。下の線と右の端まで閉じた形。
    var d = "M" + x0 + "," + base;
    for (var i = 0; i < n; i++) {
      var ty = base - 8 - i * rise;
      d += " L" + (x0 + i * wStep) + "," + ty + " L" + (x0 + (i + 1) * wStep) + "," + ty;
    }
    d += " L" + x1 + "," + base + " Z";
    path(g, d, { stroke: GRAY, w: 1.6, fill: LIGHT, fillOpacity: 0.6 });
    var cards = [];
    for (var k = 0; k < n; k++) {
      var tyk = base - 8 - k * rise;
      cards.push({ x: x0 + k * wStep + 8, y: tyk - 6 - chh, w: wStep - 16, h: chh });
    }
    for (var m = 0; m < n; m++) {
      var cd = cards[m];
      box(ctx, g, cd.x, cd.y, cd.w, cd.h, steps[m], { w: m === n - 1 ? 2.6 : 1.5, group: "steps" });
      if (m < n - 1) {
        var nx = cards[m + 1];
        curveArrow(g, cd.x + cd.w * 0.6, cd.y - 1, cd.x + cd.w * 0.8, nx.y + nx.h / 2 - 4, nx.x - 2, nx.y + nx.h / 2, { color: c, w: 1.8 });
      }
    }
    if (allLower) {
      // 2 段以上離れた札へも矢印: 間の札と隣どうしの矢印の上を越える弧で、行き先の札の左辺の上寄りに入れる。
      // 離れるほど高い弧・上の位置に入れる（同じ札へ入る矢印どうしが重ならない）。
      for (var s = 0; s < n - 2; s++) {
        for (var t = s + 2; t < n; t++) {
          var a = cards[s], b = cards[t], gap = t - s - 2;
          var sx = a.x + a.w * (0.3 - 0.1 * gap), sy = a.y - 1;
          var exx = b.x - 2, eyy = b.y + b.h * Math.max(0.1, 0.3 - 0.16 * gap);
          var cy0 = Math.max(4, b.y - 10 - 14 * gap), cx0 = sx + 0.3 * (exx - sx);
          curveArrow(g, sx, sy, cx0, cy0, exx, eyy, { color: c, w: 1.5, size: 7 });
        }
      }
    }
    if (ct) {
      curveArrow(g, 20, 34, 30, 18, 44, 18, { color: c, w: 1.6, size: 7 });
      label(ctx, g, 52, 22, ct, { anchor: "start", maxW: Math.max(140, (n - 1) * wStep - 60), lines: 1 });
    }
  };

  T.grid_march = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 146);
    axes(ctx, g, P, L.x);
    function f(u) { return 0.08 + 0.85 * u * u; }
    path(g, fnPath(f, 0.02, 0.97, 80, P.X, P.Y), { stroke: "#c3cbd4", w: 3 });
    var hs = 0.155, u = 0.05, v = f(0.05), pts = [[u, v]];
    for (var i = 0; i < 5; i++) { var sl = 2 * 0.85 * u; u += hs; v += sl * hs; pts.push([u, v]); }
    var d = "";
    for (var j = 0; j < pts.length; j++) d += (j ? " L" : "M") + P.X(pts[j][0]) + "," + P.Y(pts[j][1]);
    path(g, d, { stroke: c, w: 2.2 });
    for (var k = 0; k < pts.length; k++) dot(g, P.X(pts[k][0]), P.Y(pts[k][1]), 3.8, c);
    // 1 歩の幅
    var xa = P.X(pts[2][0]), xb = P.X(pts[3][0]);
    line(g, xa, P.y1 - 4, xa, P.y1 - 16, { w: 1.2 });
    line(g, xb, P.y1 - 4, xb, P.y1 - 16, { w: 1.2 });
    arrow(g, xa, P.y1 - 10, xb, P.y1 - 10, { both: true, w: 1.2, size: 6 });
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.true_curve, iconLine({ color: "#c3cbd4", w: 3 }));
    lg.row(L.steps, function (gg, x, y) { path(gg, "M" + x + "," + (y + 5) + " L" + (x + 15) + "," + (y - 1) + " L" + (x + 30) + "," + (y - 7), { stroke: c, w: 2.2 }); dot(gg, x + 15, y - 1, 3, c); });
    lg.row(L.step, function (gg, x, y) { line(gg, x + 2, y - 6, x + 2, y + 6, { w: 1.2 }); line(gg, x + 28, y - 6, x + 28, y + 6, { w: 1.2 }); arrow(gg, x + 2, y, x + 28, y, { both: true, w: 1.2, size: 6 }); });
  };

  T.cancel_pair = function (ctx, g, L) {
    var c = ctx.color;
    var r1 = arr(L.row1, 3), r2 = arr(L.row2, 3);
    if (r1.length < 2 && r2.length < 2) { r1 = ["", "", ""]; r2 = ["", "", ""]; }
    if (r1.length < 2) { while (r1.length < r2.length) r1.push(""); }
    if (r2.length < 2) { while (r2.length < r1.length) r2.push(""); }
    var n = Math.max(r1.length, r2.length);
    var k = parseInt(L.cancel, 10);
    if (!(k >= 1 && k <= Math.min(r1.length, r2.length))) k = 1;
    var gap = 14, x0 = 14, cw = (316 - x0 - (n - 1) * gap) / n, ch = 40, y1 = 22, y2 = 94;
    function row(items, y) {
      for (var i = 0; i < items.length; i++) {
        var x = x0 + i * (cw + gap);
        if (i === k - 1) { box(ctx, g, x, y, cw, ch, items[i], { stroke: GRAY, w: 1.2, dash: "4 3", textColor: "#7b8794", strike: c, group: "cells" }); }
        else box(ctx, g, x, y, cw, ch, items[i], { w: 2.6, group: "cells" });
      }
    }
    row(r1, y1); row(r2, y2);
    var cx = x0 + (k - 1) * (cw + gap) + cw / 2;
    path(g, "M" + (cx - 12) + "," + (y1 + ch + 2) + " Q" + (cx - 26) + "," + ((y1 + y2 + ch) / 2) + " " + (cx - 12) + "," + (y2 - 2), { stroke: c, w: 1.8, dash: "4 3" });
    var nt = str(L.note);
    if (nt) {
      var nx = Math.max(x0 + 80, Math.min(316 - 80, cx));
      label(ctx, g, nx, 160, nt, { maxW: 160, color: c });
    }
    arrow(g, 324, 80, 366, 80, { w: 1.8 });
    box(ctx, g, 372, 52, 134, 56, L.result, { w: 2.6 });
  };

  T.absorb_coeff = function (ctx, g, L) {
    var c = ctx.color;
    box(ctx, g, 18, 84, 124, 52, L.coeff, { w: 1.8 });
    box(ctx, g, 160, 18, 112, 38, L.extra, { stroke: c, w: 1.6, dash: "4 3", fill: c, fillOpacity: 0.14 });
    curveArrow(g, 166, 50, 110, 46, 96, 82, { color: c, w: 1.8 });
    arrow(g, 148, 112, 326, 112, { w: 1.8 });
    label(ctx, g, 238, 136, L.note, { maxW: 168, color: MID });
    rect(g, 332, 64, 176, 96, { w: 2.6 });
    label(ctx, g, 420, 100, L.new_coeff, { maxW: 160, h: 40 });
    rect(g, 446, 132, 50, 18, { stroke: c, w: 1, dash: "3 2", fill: c, fillOpacity: 0.14, rx: 3 });
  };

  T.two_views = function (ctx, g, L) {
    var c = ctx.color, cx = 170, cy = 98, R = 76;
    arrow(g, cx - R, cy, cx + R, cy, { color: INK, w: 1.4, size: 7 });
    arrow(g, cx, cy + R, cx, cy - R, { color: INK, w: 1.4, size: 7 });
    var a = -Math.PI / 7;
    function rot(x, y) { return [cx + x * Math.cos(a) - y * Math.sin(a), cy + x * Math.sin(a) + y * Math.cos(a)]; }
    var p1 = rot(-R, 0), p2 = rot(R, 0), q1 = rot(0, R), q2 = rot(0, -R);
    arrow(g, p1[0], p1[1], p2[0], p2[1], { color: MID, w: 1.4, dash: "6 4", size: 7 });
    arrow(g, q1[0], q1[1], q2[0], q2[1], { color: MID, w: 1.4, dash: "6 4", size: 7 });
    arrow(g, cx, cy, cx + 50, cy - 54, { color: c, w: 3.6, size: 11 });
    var lg = new Legend(ctx, g, 300, 22);
    lg.row(L.object, function (gg, x, y) { arrow(gg, x + 4, y + 7, x + 26, y - 7, { color: c, w: 3, size: 8 }); });
    lg.row(L.view_a, function (gg, x, y) { line(gg, x + 4, y + 9, x + 26, y + 9, { w: 1.4 }); line(gg, x + 4, y + 9, x + 4, y - 9, { w: 1.4 }); });
    lg.row(L.view_b, function (gg, x, y) {
      // 本体と同じ角だけ回した直交の 2 本（L 字）
      var ox = x + 8, oy = y + 9, len = 22, ca = Math.cos(a), sa = Math.sin(a);
      line(gg, ox, oy, ox + len * ca, oy + len * sa, { color: MID, w: 1.4, dash: "4 3" });
      line(gg, ox, oy, ox + len * sa, oy - len * ca, { color: MID, w: 1.4, dash: "4 3" });
    });
    var s = str(L.same);
    if (s) label(ctx, g, 300, Math.max(lg.y + 18, 150), s, { anchor: "start", maxW: 210 });
  };

  T.fix_knob = function (ctx, g, L) {
    var c = ctx.color, cy = 70;
    var tracks = [[26, 160, 0.3], [192, 328, 0.55], [360, 494, 0.7]];
    for (var i = 0; i < 3; i++) {
      var t = tracks[i], kx = t[0] + (t[1] - t[0]) * t[2], fixed = i === 1;
      line(g, t[0], cy, t[1], cy, { color: LIGHT, w: 6 });
      line(g, t[0], cy, kx, cy, { color: fixed ? c : GRAY, w: 6 });
      if (fixed) {
        // 留め具（錠）
        path(g, "M" + (kx - 6) + "," + (cy - 22) + " v-6 a6,6 0 0 1 12,0 v6", { stroke: INK, w: 2 });
        rect(g, kx - 9, cy - 23, 18, 13, { fill: INK, stroke: INK, w: 1, rx: 2 });
        dot(g, kx, cy, 10, c, { stroke: INK, w: 2.4 });
      } else {
        dot(g, kx, cy, 10, "#fff", { stroke: INK, w: 2 });
        arrow(g, kx - 16, cy - 22, kx - 36, cy - 22, { w: 1.6, size: 7 });
        arrow(g, kx + 16, cy - 22, kx + 36, cy - 22, { w: 1.6, size: 7 });
      }
    }
    label(ctx, g, 260, 108, L.fixed, { maxW: 150, color: c, weight: "bold" });
    label(ctx, g, 93, 108, L.free, { maxW: 150 });
    label(ctx, g, 427, 108, L.free, { maxW: 150 });
    label(ctx, g, 260, 158, L.note, { maxW: 470, color: MID });
  };

  T.sieve_conditions = function (ctx, g, L) {
    var c = ctx.color;
    // 候補の群れ。濃い 3 点だけが仕切りの切れ目を同じ高さのまま通り抜け、右の同じ列に並ぶ（矢印はどれも同じ長さ）。
    // 薄い点は通らない候補で、群れの中に残る。
    var pts = [[44, 52], [70, 40], [98, 60], [126, 46], [154, 66], [56, 84], [84, 96], [112, 80], [140, 102], [168, 88],
      [48, 120], [78, 132], [106, 116], [134, 138], [162, 124], [92, 150]];
    var pass = { 3: 1, 8: 1, 13: 1 };
    var yTop = 30, yBot = 156, gx = 260, dest = 384, gapH = 8, i;
    var gaps = [];
    for (i = 0; i < pts.length; i++) if (pass[i]) gaps.push(pts[i][1]);
    gaps.sort(function (p, q) { return p - q; });
    var y = yTop;
    for (i = 0; i < gaps.length; i++) {
      line(g, gx, y, gx, gaps[i] - gapH, { color: c, w: 3.4 });
      y = gaps[i] + gapH;
    }
    line(g, gx, y, gx, yBot, { color: c, w: 3.4 });
    for (i = 0; i < pts.length; i++) {
      if (!pass[i]) continue;
      var yy = pts[i][1];
      line(g, pts[i][0] + 7, yy, dest - 46, yy, { color: INK, w: 1.1, dash: "2 4", opacity: 0.6 });
      arrow(g, dest - 44, yy, dest - 9, yy, { color: INK, w: 1.4, size: 6 });
      dot(g, dest, yy, 6, INK);
    }
    for (i = 0; i < pts.length; i++) dot(g, pts[i][0], pts[i][1], pass[i] ? 4.8 : 4.2, pass[i] ? INK : "#c3cbd4");
    label(ctx, g, gx, 16, L.condition, { maxW: 230, color: c, weight: "bold", lines: 1 });
    label(ctx, g, 105, 172, L.candidates, { maxW: 180, color: MID, h: 30 });
    label(ctx, g, dest, 172, L.remain, { maxW: 200, h: 30 });
  };

  var OPS = { "+": "+", "-": "−", "−": "−", "×": "×", "*": "×", "x": "×", "÷": "÷", "/": "÷" };
  T.combine_blocks = function (ctx, g, L) {
    var parts = arr(L.parts, 3), n = parts.length;
    if (n < 2) { parts = ["", ""]; n = 2; }
    var ops = arr(L.ops, 2);
    var gap = 30, bw = n === 3 ? 84 : 124, x = 12, y = 66, bh = 60;
    for (var i = 0; i < n; i++) {
      box(ctx, g, x, y, bw, bh, parts[i], { w: 1.6, group: "parts" });
      if (i < n - 1) {
        var op = OPS[ops[i]] || "+";
        var t = el("text", { x: x + bw + gap / 2, y: y + bh / 2, "font-size": 20, "font-family": FONT, fill: INK, "text-anchor": "middle", "dominant-baseline": "central" }, g);
        t.textContent = op;
      }
      x += bw + gap;
    }
    var ax = x - gap + 6;
    arrow(g, ax, y + bh / 2, ax + 34, y + bh / 2, { color: ctx.color, w: 2.2 });
    box(ctx, g, ax + 40, y - 10, 508 - ax - 40, bh + 20, L.result, { w: 3 });
  };

  T.split_parts = function (ctx, g, L, opt) {
    var c = ctx.color;
    var join = (opt && opt.join) || "list";
    var open = opt && opt.rest === "open";
    var parts = arr(L.parts, 3), n = parts.length;
    if (n < 2) { parts = ["", "", ""]; n = 3; }
    box(ctx, g, 18, 64, 150, 62, L.whole, { w: 2.4 });
    // 元の量 → 成分の組（1 本の矢印と括弧。成分の 1 つを選ぶ枝分かれには描かない）
    // rest = open のときは最後の箱の右に「+ ⋯」（成分は描いた分で尽きず、続きがある）。
    var bh = 42, gapY = n === 3 ? 22 : 34, total = n * bh + (n - 1) * gapY, y0 = 95 - total / 2;
    arrow(g, 172, 95, 296, 95, { color: c, w: 1.8 });
    var bx = 306, top = y0 - 2, bot = y0 + total + 2;
    path(g, "M" + (bx + 10) + "," + top + " Q" + bx + "," + top + " " + bx + "," + (top + 10) + " L" + bx + "," + (95 - 8) +
      " Q" + bx + "," + 95 + " " + (bx - 6) + "," + 95 + " Q" + bx + "," + 95 + " " + bx + "," + (95 + 8) + " L" + bx + "," + (bot - 10) +
      " Q" + bx + "," + bot + " " + (bx + 10) + "," + bot, { stroke: c, w: 1.8 });
    var sym = join === "sum" ? "+" : (join === "product" ? "×" : "");
    for (var i = 0; i < n; i++) {
      var yy = y0 + i * (bh + gapY), last = i === n - 1;
      var bw = open && last ? 140 : 184;
      box(ctx, g, 322, yy, bw, bh, parts[i], { w: 1.5, group: "parts" });
      if (sym && i < n - 1) {
        var t = el("text", { x: 414, y: yy + bh + gapY / 2, "font-size": 18, "font-family": FONT, fill: INK, "text-anchor": "middle", "dominant-baseline": "central", "font-weight": "bold" }, g);
        t.textContent = sym;
      }
      if (open && last) {
        var tail = el("text", { x: 322 + bw + 22, y: yy + bh / 2, "font-size": 18, "font-family": FONT, fill: MID, "text-anchor": "middle", "dominant-baseline": "central", "font-weight": "bold" }, g);
        tail.textContent = (sym ? sym + " " : "") + "⋯";
      }
    }
    label(ctx, g, 93, 152, L.rule, { maxW: 160, color: MID });
  };

  T.transform_pair = function (ctx, g, L, opt) {
    var c = ctx.color;
    var curve = opt && opt.spectrum === "curve";
    rect(g, 18, 28, 192, 108, { stroke: GRAY, w: 1.2 });
    var P = plot(g, 26, 38, 202, 126);
    path(g, fnPath(function (u) { return 0.5 + 0.22 * Math.sin(u * 18) + 0.16 * Math.sin(u * 7 + 1) + 0.08 * Math.sin(u * 41); }, 0, 1, 160, P.X, P.Y), { w: 1.8 });
    rect(g, 310, 28, 192, 108, { stroke: GRAY, w: 1.2 });
    line(g, 322, 124, 490, 124, { color: MID, w: 1.2 });
    if (curve) {
      // 連続な成分の強さ（なめらかな曲線の下を薄く塗る）
      var Q = plot(g, 322, 40, 490, 124);
      var sp = function (u) { return 0.02 + 0.85 * Math.exp(-Math.pow((u - 0.32) / 0.11, 2)) + 0.45 * Math.exp(-Math.pow((u - 0.66) / 0.09, 2)); };
      path(g, fnPath(sp, 0, 1, 80, Q.X, Q.Y) + " L" + Q.X(1) + "," + Q.y1 + " L" + Q.X(0) + "," + Q.y1 + " Z", { stroke: "none", fill: c, fillOpacity: 0.14 });
      path(g, fnPath(sp, 0, 1, 80, Q.X, Q.Y), { stroke: c, w: 2.2 });
    } else {
      var hs = [0.25, 0.55, 0.92, 0.4, 0.7, 0.18];
      for (var i = 0; i < hs.length; i++) { var bx = 336 + i * 26; rect(g, bx, 124 - hs[i] * 84, 12, hs[i] * 84, { fill: c, fillOpacity: 0.75, stroke: "none", rx: 1 }); }
    }
    // direction: both = 行き来できる（両向き・既定）/ forward = 左から右への一方向（rule は右向きの操作）
    var forward = opt && opt.direction === "forward";
    arrow(g, 218, 70, 302, 70, { both: !forward, w: 1.8 });
    label(ctx, g, 260, 100, L.rule, { maxW: 92, h: 44 });
    label(ctx, g, 114, 160, L.left, { maxW: 192, h: 40 });
    label(ctx, g, 406, 160, L.right, { maxW: 192, h: 40 });
  };

  T.steps_chain = function (ctx, g, L, opt) {
    var c = ctx.color;
    var back = opt && opt.loop === "back";
    var boxes = arr(L.boxes, 4), n = boxes.length;
    if (n < 3) { while (boxes.length < 3) boxes.push(""); n = boxes.length; }
    var moves = arr(L.moves, n - 1);
    var gap = 40, bw = (500 - (n - 1) * gap) / n, x0 = 10, y = back ? 66 : 92, bh = 64, my = back ? 22 : 44;
    for (var i = 0; i < n; i++) {
      var x = x0 + i * (bw + gap);
      box(ctx, g, x, y, bw, bh, boxes[i], { w: i === n - 1 ? 3 : 1.5, h: bh - 4, group: "boxes" });
      if (i < n - 1) {
        var ax = x + bw + 4, mid = x + bw + gap / 2;
        arrow(g, ax, y + bh / 2, ax + gap - 8, y + bh / 2, { color: c, w: 2 });
        var mv = moves[i];
        if (mv) {
          label(ctx, g, mid, my, mv, { maxW: bw + gap - 22, color: c, h: 34, group: "moves" });
          line(g, mid, my + 17, mid, y + bh / 2 - 6, { color: c, w: 1, dash: "2 3" });
        }
      }
    }
    if (back) {
      // くり返し: 最後の箱から最初の箱へ戻る矢印（下を回る）
      var xl = x0 + bw / 2, xr = x0 + (n - 1) * (bw + gap) + bw / 2, yb = y + bh, yl = yb + 22;
      path(g, "M" + xr + "," + (yb + 2) + " L" + xr + "," + (yl - 8) + " Q" + xr + "," + yl + " " + (xr - 8) + "," + yl +
        " L" + (xl + 8) + "," + yl + " Q" + xl + "," + yl + " " + xl + "," + (yl - 8) + " L" + xl + "," + (yb + 10), { stroke: c, w: 1.8, dash: "6 4" });
      head(g, xl, yb + 3, -Math.PI / 2, c, 8);
      var lb = str(L.loop_label);
      if (lb) label(ctx, g, (xl + xr) / 2, yl + 13, lb, { maxW: Math.min(320, xr - xl - 20), color: c, lines: 1 });
    }
  };

  T.principle_branch = function (ctx, g, L, opt) {
    var c = ctx.color;
    var mark = (opt && opt.mark) || "mirror";
    var res = arr(L.results, 2);
    var n = res.length || 2;
    var hasMark = mark !== "none";
    rect(g, 130, 10, 260, 54, { w: 2.6 });
    label(ctx, g, hasMark ? 240 : 260, 37, L.principle, { maxW: hasMark ? 196 : 240, h: 48 });
    if (mark === "mirror") {
      // 左右の反転（離散な対称性）の印
      line(g, 368, 20, 368, 54, { color: c, w: 1.2, dash: "3 2" });
      el("polygon", { points: "364,30 352,37 364,44", fill: c }, g);
      el("polygon", { points: "372,30 384,37 372,44", fill: c }, g);
    } else if (mark === "turn") {
      // 連続な変換（少しずつ回す）の印
      var cx = 368, cy = 37, r = 12;
      el("path", { d: "M" + (cx + r) + "," + cy + " A" + r + "," + r + " 0 1 1 " + (cx + r * Math.cos(-0.5)) + "," + (cy + r * Math.sin(-0.5)), fill: "none", stroke: c, "stroke-width": 1.8 }, g);
      head(g, cx + r * Math.cos(-0.5), cy + r * Math.sin(-0.5), -0.5 + Math.PI / 2, c, 7);
      dot(g, cx, cy, 2.2, c);
    }
    if (n === 1) {
      arrow(g, 260, 66, 260, 116, { w: 1.8 });
      box(ctx, g, 160, 120, 200, 56, res[0], { w: 1.6 });
      label(ctx, g, 272, 91, L.note, { anchor: "start", maxW: 200, color: MID, lines: 2, h: 44 });
    } else {
      arrow(g, 220, 66, 135, 116, { w: 1.8 });
      arrow(g, 300, 66, 385, 116, { w: 1.8 });
      box(ctx, g, 36, 120, 200, 56, res[0] || "", { w: 1.6 });
      box(ctx, g, 284, 120, 200, 56, res[1] || "", { w: 1.6 });
      label(ctx, g, 260, 96, L.note, { maxW: 110, color: MID, h: 40 });
    }
  };

  T.replace_shape = function (ctx, g, L, opt) {
    var c = ctx.color;
    var adjustable = opt && opt.family === "adjustable";
    // 複雑な形 = なめらかな傾向 + 小さな細かい揺れ。右の単純な形はその傾向そのもの（右に元の形を薄く重ねる）。
    function sm(u) { return 0.52 + 0.3 * Math.sin(u * 4.6 - 0.2); }
    function cx(u) { return sm(u) + 0.07 * Math.sin(u * 23) + 0.04 * Math.sin(u * 47 + 0.5); }
    // 動かすパラメータの言葉を右に足すときは、右の図を下へずらし、言葉を動く形（破線と両矢印）の真上に置く。
    // 言葉 → 両矢印 → 動く形が縦に 1 本で並び、言葉が何を指すかが一目で分かる。右の名前は右の図の下。
    var withParams = adjustable && !!str(L.params);
    var A = plot(g, 22, 14, 196, 104), B = withParams ? plot(g, 324, 40, 498, 112) : plot(g, 324, 14, 498, 104);
    path(g, fnPath(cx, 0, 1, 200, A.X, A.Y), { w: 1.6 });
    path(g, fnPath(cx, 0, 1, 200, B.X, B.Y), { stroke: "#c3cbd4", w: 1.2 });
    if (adjustable) {
      // 少数のパラメータで動かせる形: 同じ形の仲間を薄い破線で 2 本と、動かす向きの両矢印
      path(g, fnPath(function (u) { return 0.52 + 0.18 * Math.sin(u * 4.6 - 0.2); }, 0, 1, 80, B.X, B.Y), { stroke: c, w: 1.2, dash: "4 3", opacity: 0.7 });
      path(g, fnPath(function (u) { return 0.52 + 0.42 * Math.sin(u * 4.6 - 0.2); }, 0, 1, 80, B.X, B.Y), { stroke: c, w: 1.2, dash: "4 3", opacity: 0.7 });
      var ux = 0.38, ya = B.Y(0.52 + 0.42 * Math.sin(ux * 4.6 - 0.2)), yb = B.Y(0.52 + 0.18 * Math.sin(ux * 4.6 - 0.2));
      arrow(g, B.X(ux), yb + 1, B.X(ux), ya - 1, { both: true, color: c, w: 1.4, size: 6 });
      if (withParams) {
        // 言葉から両矢印の上端へ短い点線（言葉が指すのは動く形）
        line(g, B.X(ux), 24, B.X(ux), ya - 4, { color: c, w: 1, dash: "2 3" });
        label(ctx, g, B.X(ux), 14, L.params, { maxW: 236, color: c, lines: 1, h: 22 });
      }
    }
    path(g, fnPath(sm, 0, 1, 80, B.X, B.Y), { stroke: c, w: 2.4 });
    arrow(g, 210, 60, 310, 60, { w: 1.8 });
    var C = plot(g, 202, 124, 322, 180);
    var d = fnPath(cx, 0, 1, 120, C.X, C.Y);
    for (var i = 120; i >= 0; i--) { var u = i / 120; d += " L" + C.X(u).toFixed(1) + "," + C.Y(sm(u)).toFixed(1); }
    path(g, d + " Z", { stroke: "none", fill: c, fillOpacity: 0.22 });
    path(g, fnPath(cx, 0, 1, 120, C.X, C.Y), { w: 1.1 });
    path(g, fnPath(sm, 0, 1, 60, C.X, C.Y), { stroke: c, w: 1.6 });
    rect(g, 198, 120, 128, 64, { stroke: LIGHT, w: 1, fill: "none", rx: 4 });
    label(ctx, g, 108, 124, L.complex, { maxW: 170 });
    label(ctx, g, 412, withParams ? 128 : 120, L.simple, { maxW: 176, color: c, h: withParams ? 26 : 40 });
    if (withParams) label(ctx, g, 336, 171, L.diff, { anchor: "start", maxW: 182, color: MID, h: 30 });
    else label(ctx, g, 336, 162, L.diff, { anchor: "start", maxW: 172, color: MID });
  };

  function errBar(g, x, y, half, color) {
    line(g, x - half, y, x + half, y, { color: color, w: 2 });
    line(g, x - half, y - 7, x - half, y + 7, { color: color, w: 2 });
    line(g, x + half, y - 7, x + half, y + 7, { color: color, w: 2 });
    dot(g, x, y, 3, color);
  }
  T.compare_bars = function (ctx, g, L, opt) {
    var orders = opt && opt.scale === "orders";
    // orders: 桁の目盛り 1 つは 76px。ずれは桁より十分小さく（係数 2 ほど = 目盛り 1 つの 3 割）。
    var c = ctx.color, x0 = 24, ea = 330, eb = orders ? 307 : 246;
    rect(g, x0, 30, ea - x0, 32, { fill: LIGHT, stroke: MID, w: 1.4, rx: 3 });
    rect(g, x0, 100, eb - x0, 32, { fill: c, fillOpacity: 0.14, stroke: c, w: 2, rx: 3 });
    label(ctx, g, x0 + 10, 46, L.a, { anchor: "start", maxW: ea - x0 - 20, lines: 1 });
    label(ctx, g, x0 + 10, 116, L.b, { anchor: "start", maxW: eb - x0 - 20, lines: 1 });
    if (orders) {
      // 桁の目盛り（数値は置かない）: 大きい目盛りが等間隔で、その間の小さい目盛りは右へ詰まる
      var ay = 150, step = 76;
      line(g, x0, ay, 340, ay, { color: MID, w: 1.2 });
      for (var x = x0; x <= 340 + 0.1; x += step) {
        line(g, x, ay, x, ay + 9, { color: MID, w: 1.6 });
        for (var k = 2; k <= 9 && x + step <= 340 + 0.1; k++) {
          var mx = x + step * Math.log(k) / Math.LN10;
          line(g, mx, ay, mx, ay + 4, { color: GRAY, w: 1 });
        }
      }
      line(g, ea, 62, ea, 81, { color: GRAY, w: 1, dash: "3 3" });
      line(g, eb, 100, eb, 81, { color: GRAY, w: 1, dash: "3 3" });
      arrow(g, eb, 81, ea, 81, { both: true, color: c, w: 1.8, size: 7 });
      // 差の名前は桁の目盛りの下（2 本の点線の端の下）に置く（棒の間の狭い所に詰めない）。
      label(ctx, g, ea + 8, 172, L.gap, { anchor: "end", maxW: 240, color: c, lines: 1 });
      line(g, ea, 132, ea, ay, { color: GRAY, w: 1, dash: "3 3" });
      line(g, eb, 132, eb, ay, { color: GRAY, w: 1, dash: "3 3" });
    } else {
      line(g, ea, 62, ea, 150, { color: GRAY, w: 1, dash: "3 3" });
      line(g, eb, 132, eb, 150, { color: GRAY, w: 1, dash: "3 3" });
      arrow(g, eb, 146, ea, 146, { both: true, color: c, w: 1.8, size: 7 });
      label(ctx, g, (ea + eb) / 2, 170, L.gap, { maxW: 170, color: c, h: 34 });
    }
    if (opt && opt.errors === "bars") {
      // 誤差の幅: 各棒の端に横の幅（ひげ）。2 本の幅が重なるかで「誤差の範囲で合うか」を読む。
      var eh = 34;
      errBar(g, ea, 46, eh, MID);
      errBar(g, eb, 116, eh, c);
      if (str(L.error)) label(ctx, g, ea, 14, L.error, { maxW: 150, color: MID, h: 26 });
    }
    arrow(g, 346, 82, 372, 82, { w: 1.8, size: 7 });
    box(ctx, g, 378, 52, 130, 60, L.verdict, { w: 2.8 });
  };

  T.ruler_rescale = function (ctx, g, L, opt) {
    var half = opt && opt.ratio === "one_and_half";
    // 2 本の物差しは同じ所（帯の左端 = 0）から始まる。下の物差しは基準の 1 区間ごとに目盛り。
    var c = ctx.color, a = 200, b = 350, x1 = 500, yt = 62, yb = 124;
    var unitW = half ? 100 : (b - a);
    function ruler(y, ticks, strong) {
      rect(g, a, y - 14, b - a, 14, { fill: c, fillOpacity: 0.14, stroke: c, w: 1.4, rx: 0 });
      line(g, a, y, x1, y, { color: INK, w: 1.6 });
      for (var i = 0; i < ticks.length; i++) line(g, ticks[i], y, ticks[i], y + (strong ? 12 : 8), { color: INK, w: strong ? 2 : 1.3 });
    }
    var tt = [];
    for (var x = a; x <= x1 + 0.1; x += 25) tt.push(x);
    ruler(yt, tt, false);
    var bt = [];
    for (var xb = a; xb <= x1 + 0.1; xb += unitW) bt.push(xb);
    ruler(yb, bt, true);
    line(g, a, yt + 10, a, yb - 16, { color: GRAY, w: 1.2, dash: "2 3" });
    line(g, b, yt + 10, b, yb - 16, { color: GRAY, w: 1.2, dash: "2 3" });
    // 0 の位置
    var z = el("text", { x: a - 6, y: yb + 6, "font-size": 11, "font-family": FONT, fill: MID, "text-anchor": "end", "dominant-baseline": "central" }, g);
    z.textContent = "0";
    // 基準 = 1 の印: 下の物差しの最初の 1 区間に括弧と「1」
    var by = yb + 22, mx = a + unitW / 2;
    path(g, "M" + (a + 2) + "," + (by - 5) + " L" + (a + 2) + "," + by + " L" + (mx - 11) + "," + by +
      " M" + (mx + 11) + "," + by + " L" + (a + unitW - 2) + "," + by + " L" + (a + unitW - 2) + "," + (by - 5), { stroke: c, w: 1.4 });
    dot(g, mx, by, 8, "#fff", { stroke: c, w: 1.4 });
    var one = el("text", { x: mx, y: by, "font-size": 11, "font-family": FONT, fill: c, "text-anchor": "middle", "dominant-baseline": "central", "font-weight": "bold" }, g);
    one.textContent = "1";
    label(ctx, g, (a + b) / 2, 30, L.span, { maxW: 240, color: c, weight: "bold", lines: 1 });
    label(ctx, g, 12, yt - 4, L.top, { anchor: "start", maxW: 170, h: 40 });
    label(ctx, g, 12, yb - 4, L.bottom, { anchor: "start", maxW: 170, h: 40 });
    // 基準の言葉は括弧の真下（物差しの目盛りの数字と取り違えないよう、目盛りの線から離す）
    label(ctx, g, half ? a : (a + b) / 2, 176, L.unit, half ? { anchor: "start", maxW: 300, color: c, lines: 1 } : { maxW: 280, color: c, lines: 1 });
  };

  T.stretch_circle = function (ctx, g, L, opt) {
    var c = ctx.color, cx = 80, cy = 84, r = 40;
    // stretch: both = 縦横とも別の比で伸ばす・横を大きく（既定）/ both_along = 縦横とも別の比で伸ばす・縦を大きく /
    // along = 縦（along）だけ伸ばし横は元の円のまま / across = 横だけ伸ばす。
    var st0 = (opt && opt.stretch) || "both", bothAlong = st0 === "both_along";
    var st = bothAlong ? "both" : st0;
    line(g, cx - 54, cy, cx + 54, cy, { color: GRAY, w: 1.2 });
    line(g, cx, cy - 54, cx, cy + 54, { color: GRAY, w: 1.2 });
    el("circle", { cx: cx, cy: cy, r: r, fill: "none", stroke: INK, "stroke-width": 2.2 }, g);
    arrow(g, 144, cy, 206, cy, { w: 1.8 });
    label(ctx, g, 175, cy + 30, L.note, { maxW: 84, color: MID, lines: 3 });
    var ex = 310, ey = st === "along" ? 88 : (bothAlong ? 82 : 84);
    var rx = st === "along" ? r : (bothAlong ? 46 : 80), ry = st === "along" ? 58 : (st === "across" ? r : (bothAlong ? 54 : 52));
    line(g, ex - rx - 10, ey, ex + rx + 10, ey, { color: GRAY, w: 1.2 });
    line(g, ex, ey - ry - 10, ex, ey + ry + 10, { color: GRAY, w: 1.2 });
    el("circle", { cx: ex, cy: ey, r: r, fill: "none", stroke: GRAY, "stroke-width": 1.2, "stroke-dasharray": "3 3" }, g);
    el("ellipse", { cx: ex, cy: ey, rx: rx, ry: ry, fill: c, "fill-opacity": 0.14, stroke: c, "stroke-width": 2.4 }, g);
    // 伸びた向きの両矢印は色付きの太線、元の円のままの向きは細い灰色（どちらが伸びたかを一目で読む）。
    var alongOn = st !== "across", acrossOn = st !== "along";
    var ay = st === "along" ? ey + ry + 12 : (bothAlong ? ey + ry + 8 : ey + ry + 16);
    // 伸びた向きには、元の円の径（細い灰色の両矢印）を伸びた径の矢印の内側に並べる。
    // 2 本の長さを見比べて「比」で伸びたことが読める（言葉が径の長さそのものに見えないように）。
    var axn = alongOn ? ex + rx + 22 : ex + rx + 18, ayn = acrossOn ? ay + (bothAlong ? 8 : 10) : ay;
    // 灰色の両矢印の端から元の円（点線）の端へ細い点線（灰色の矢印が元の円の径だと読める）。
    if (acrossOn) {
      arrow(g, ex - r, ay, ex + r, ay, { both: true, color: GRAY, w: 1.2, size: 6 });
      line(g, ex - r, ey + 3, ex - r, ay - 4, { color: GRAY, w: 1, dash: "2 3" });
      line(g, ex + r, ey + 3, ex + r, ay - 4, { color: GRAY, w: 1, dash: "2 3" });
    }
    if (alongOn) {
      arrow(g, ex + rx + 10, ey - r, ex + rx + 10, ey + r, { both: true, color: GRAY, w: 1.2, size: 6 });
      line(g, ex + 3, ey - r, ex + rx + 6, ey - r, { color: GRAY, w: 1, dash: "2 3" });
      line(g, ex + 3, ey + r, ex + rx + 6, ey + r, { color: GRAY, w: 1, dash: "2 3" });
    }
    arrow(g, ex - rx, ayn, ex + rx, ayn, { both: true, color: acrossOn ? (st === "both" ? INK : c) : GRAY, w: acrossOn && st !== "both" ? 2 : 1.4, size: 7 });
    arrow(g, axn, ey - ry, axn, ey + ry, { both: true, color: alongOn ? (st === "both" ? INK : c) : GRAY, w: alongOn && st !== "both" ? 2 : 1.4, size: 7 });
    label(ctx, g, cx, 160, L.before, { maxW: 150 });
    if (opt && opt.eye === "along") {
      // 目の印: 縦の向き（along）が見る向き。目から楕円へ点線。
      var ey0 = 13, exx = ex;
      path(g, "M" + (exx - 13) + "," + ey0 + " Q" + exx + "," + (ey0 - 9) + " " + (exx + 13) + "," + ey0 + " Q" + exx + "," + (ey0 + 9) + " " + (exx - 13) + "," + ey0 + " Z", { stroke: INK, w: 1.6, fill: "#fff" });
      dot(g, exx, ey0, 3.6, INK);
      if (ey - ry - 3 - (ey0 + 8) > 8) arrow(g, exx, ey0 + 8, exx, ey - ry - 3, { color: MID, w: 1.2, size: 6, dash: "2 3" });
      label(ctx, g, ex - 22, 16, L.after, { anchor: "end", maxW: 150, color: c, weight: "bold" });
    } else label(ctx, g, ex, 16, L.after, { maxW: 220, color: c, weight: "bold" });
    label(ctx, g, ex, acrossOn ? ayn + 15 : 177, L.across, { maxW: 200, lines: 1 });
    // 幅は右端までに収める（収まらない幅を渡すと塊が左へずれて矢印に重なる）
    label(ctx, g, axn + 10, ey, L.along, { anchor: "start", maxW: Math.min((st === "along" || bothAlong) ? 150 : 96, W - 2 - (axn + 10)), lines: 3 });
  };

  T.curve_root = function (ctx, g, L, opt) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 146), lv = 0.55;
    var zero = opt && opt.level === "zero";
    // zero: 条件は「= 0」。横軸を基準線の高さに置き、曲線が横軸を横切る所が答え。
    var axisY = zero ? P.Y(lv) : P.y1;
    arrow(g, P.x0, axisY, P.x1 + 6, axisY, { color: MID, w: 1.2, size: 7 });
    arrow(g, P.x0, P.y1, P.x0, P.y0 - 6, { color: MID, w: 1.2, size: 7 });
    function f(u) { return 0.05 + 0.9 * (1 - Math.exp(-2.5 * u)); }
    function f2(u) { return 0.05 + 0.9 * (1 - Math.exp(-3.6 * u)); }
    var r1 = -Math.log(1 - 0.5 / 0.9) / 2.5, r2 = -Math.log(1 - 0.5 / 0.9) / 3.6;
    // zero: 基準線は横軸そのもの。破線を軸に重ねると軸と見分けにくいので、軸に沿った色の帯で示す（軸は細い線のまま）。
    if (zero) line(g, P.X(0.01), axisY, P.X(0.97), axisY, { color: c, w: 7, opacity: 0.22 });
    else line(g, P.X(0.01), P.Y(lv), P.X(0.97), P.Y(lv), { color: MID, w: 1.6, dash: "8 4" });
    path(g, fnPath(f2, 0.01, 0.97, 80, P.X, P.Y), { stroke: "#c3cbd4", w: 1.8 });
    path(g, fnPath(f, 0.01, 0.97, 80, P.X, P.Y), { w: 2.4 });
    if (zero) {
      arrow(g, P.X(r1) - 2, axisY + 16, P.X(r2) + 12, axisY + 16, { color: MID, w: 1.3, size: 6 });
      dot(g, P.X(r2), axisY, 3.5, GRAY);
      dot(g, P.X(r1), axisY, 5.5, c);
      label(ctx, g, P.X(r1) + 12, axisY + 32, L.root, { anchor: "start", maxW: 150, color: c, weight: "bold", lines: 1 });
      label(ctx, g, P.x1 + 4, axisY - 14, L.x, { anchor: "end", maxW: 120, color: MID, lines: 1 });
    } else {
      line(g, P.X(r1), P.Y(lv), P.X(r1), P.y1, { color: c, w: 1.3, dash: "2 3" });
      line(g, P.X(r2), P.Y(lv), P.X(r2), P.y1, { color: GRAY, w: 1, dash: "2 3" });
      arrow(g, P.X(r1) - 3, P.y1 - 8, P.X(r2) + 3, P.y1 - 8, { color: MID, w: 1.2, size: 6 });
      dot(g, P.X(r2), P.Y(lv), 3.5, GRAY);
      dot(g, P.X(r1), P.Y(lv), 5.5, c);
      dot(g, P.X(r1), P.y1, 3.5, c);
      label(ctx, g, P.X(r1), P.y1 + 18, L.root, { maxW: 140, color: c, weight: "bold", lines: 1 });
      label(ctx, g, P.x1 + 4, P.y1 + 18, L.x, { anchor: "end", maxW: 120, color: MID, lines: 1 });
    }
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.curve, iconLine({ w: 2.4 }));
    lg.row(L.level, zero ? function (gg, x, y) { line(gg, x, y, x + 30, y, { color: c, w: 7, opacity: 0.22 }); line(gg, x, y, x + 30, y, { color: MID, w: 1.2 }); } :
      iconLine({ color: MID, w: 1.6, dash: "8 4" }));
    lg.row(L.moved, iconLine({ color: "#c3cbd4", w: 1.8 }));
  };

  T.sum_two_curves = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 18, 330, 124);
    arrow(g, P.x0, P.y1, P.x1 + 6, P.y1, { color: MID, w: 1.2, size: 7 });
    arrow(g, P.x0, P.y1, P.x0, P.y0 - 6, { color: MID, w: 1.2, size: 7 });
    function fa(u) { return 0.78 * Math.exp(-4 * u); }
    function fb(u) { return 0.78 * Math.exp(-4 * (1 - u)); }
    path(g, fnPath(function (u) { return fa(u) + fb(u) + 0.04; }, 0.01, 0.97, 80, P.X, P.Y), { stroke: c, w: 3.6 });
    path(g, fnPath(fa, 0.01, 0.97, 80, P.X, P.Y), { w: 1.4 });
    path(g, fnPath(fb, 0.01, 0.97, 80, P.X, P.Y), { w: 1.4, dash: "5 4" });
    rect(g, P.X(0.02), 138, P.X(0.36) - P.X(0.02), 8, { fill: INK, fillOpacity: 0.55, stroke: INK, w: 1, rx: 2 });
    rect(g, P.X(0.62), 138, P.X(0.96) - P.X(0.62), 8, { fill: "#fff", stroke: INK, w: 1.2, dash: "4 3", rx: 2 });
    label(ctx, g, (P.X(0.02) + P.X(0.36)) / 2, 164, L.range_a, { maxW: 130 });
    label(ctx, g, (P.X(0.62) + P.X(0.96)) / 2, 164, L.range_b, { maxW: 130 });
    var lg = new Legend(ctx, g, 350, 4, 36);
    lg.row(L.part_a, iconLine({ w: 1.4 }));
    lg.row(L.part_b, iconLine({ w: 1.4, dash: "5 4" }));
    lg.row(L.sum, iconLine({ color: c, w: 3.6 }));
    label(ctx, g, P.x1 + 14, P.y1 + 16, L.x, { anchor: "start", maxW: 160, color: MID });
  };

  var TYPE_NAMES = ["approx_window", "limit_arrow", "terms_drop", "tangent_slope", "points_mean", "points_fit", "area_integral",
    "interval_domain", "slot_insert", "relabel_axes", "two_forms", "intersect_lines", "ladder_orders", "grid_march", "cancel_pair",
    "absorb_coeff", "two_views", "fix_knob", "sieve_conditions", "combine_blocks", "split_parts", "transform_pair", "steps_chain",
    "principle_branch", "replace_shape", "compare_bars", "ruler_rescale", "stretch_circle", "curve_root", "sum_two_curves"];

  // ---- 寸法を測る処理（数式の縮小・同じ役の文字の揃え）の測り直し --------------------
  // 寸法は DOM に付いて見えているときにしか測れない。render は付いていなくても描けるので、
  // 測る処理は「付いた後に何度でもやり直せる」形にする（既定の大きさへ戻してから測る）。
  function measurable(wrap) {
    if (!wrap || !wrap.isConnected) return false;
    var r = wrap.getBoundingClientRect ? wrap.getBoundingClientRect() : null;
    return !!(r && r.width > 0 && r.height > 0);
  }
  function resetFit(ctx) {
    var i;
    for (i = 0; i < ctx.maths.length; i++) ctx.maths[i].style.fontSize = "12.5px";
    for (var name in ctx.groups) {
      if (!ctx.groups.hasOwnProperty(name)) continue;
      var items = ctx.groups[name];
      for (i = 0; i < items.length; i++) {
        var it = items[i];
        if (it.kind !== "text") continue;
        it.node.setAttribute("font-size", it.px);
        var spans = it.node.childNodes;
        for (var q = 0; q < spans.length; q++) spans[q].setAttribute("y", it.y + (q - (it.n - 1) / 2) * it.px * 1.22);
      }
    }
  }
  function fitFigure(wrap) {
    var ctx = wrap && wrap._mcFit;
    if (!ctx || !measurable(wrap)) return false;
    try { resetFit(ctx); } catch (e1) { /* 戻せないときはいまの大きさから測る */ }
    try { fitMaths(ctx.maths); } catch (e2) { /* 測れないときは既定の字の大きさのまま */ }
    try { unifyGroups(ctx.groups); } catch (e3) { /* そろえられないときはそれぞれの大きさのまま */ }
    wrap.setAttribute("data-mc-fitted", "1");
    return true;
  }
  function watchUntilMeasured(wrap) {
    if (wrap._mcWatch) return;
    wrap._mcWatch = true;
    var done = false;
    function tryFit() {
      if (done) return true;
      if (fitFigure(wrap)) { done = true; if (ro) ro.disconnect(); return true; }
      return false;
    }
    var ro = null;
    if (typeof window.ResizeObserver === "function") {
      try { ro = new window.ResizeObserver(function () { tryFit(); }); ro.observe(wrap); } catch (e) { ro = null; }
    }
    // ResizeObserver の無い環境（と、付いた直後の 1 フレーム）向けに数フレームだけ見る。
    var frames = 0;
    var raf = window.requestAnimationFrame || function (f) { return setTimeout(f, 16); };
    (function tick() {
      if (tryFit() || ++frames > 120) return;
      raf(tick);
    })();
  }
  // 付いた後に測り直す口。container の中の下絵すべて（container 自身が下絵でもよい）。
  function refit(container) {
    if (!container) return 0;
    var list = [];
    if (container.classList && container.classList.contains("mc-sketch-figure")) list.push(container);
    if (container.querySelectorAll) {
      var found = container.querySelectorAll(".mc-sketch-figure");
      for (var i = 0; i < found.length; i++) list.push(found[i]);
    }
    var n = 0;
    for (var j = 0; j < list.length; j++) if (fitFigure(list[j])) n++;
    return n;
  }

  function render(container, sketch, options) {
    var wrap = null;
    try {
      if (!container || !sketch || typeof sketch.type !== "string" || !T.hasOwnProperty(sketch.type)) return null;
      options = options || {};
      var color = (typeof options.color === "string" && /^#[0-9a-fA-F]{3,8}$/.test(options.color)) ? options.color : "#d97706";
      var ctx = { color: color, tex: typeof options.tex === "function" ? options.tex : null, maths: [], groups: {} };
      var labels = (sketch.labels && typeof sketch.labels === "object") ? sketch.labels : {};
      var opts = (sketch.options && typeof sketch.options === "object") ? sketch.options : {};
      wrap = document.createElement("div");
      wrap.className = "mc-sketch-figure";
      wrap.setAttribute("data-sketch-type", sketch.type);
      var svg = el("svg", { viewBox: "0 0 " + W + " " + H, width: "100%", role: "img", style: "display:block;overflow:visible" });
      svg.setAttribute("xmlns", SVGNS);
      wrap.appendChild(svg);
      T[sketch.type](ctx, svg, labels, opts);
      container.appendChild(wrap);
      wrap._mcFit = ctx;
      fitFigure(wrap);
      // DOM に付く前（寸法 0）に呼ばれたときは、付いて寸法が出た後に測り直す（呼び出し側に依らない）。
      if (!measurable(wrap)) watchUntilMeasured(wrap);
      if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
        document.fonts.ready.then(function () { if (measurable(wrap)) fitFigure(wrap); }, function () {});
      }
      return wrap;
    } catch (e) {
      if (wrap && wrap.parentNode) wrap.parentNode.removeChild(wrap);
      return null;
    }
  }

  window.MCSketch = {
    types: function () { return TYPE_NAMES.slice(); },
    render: render,
    refit: refit
  };
})();
