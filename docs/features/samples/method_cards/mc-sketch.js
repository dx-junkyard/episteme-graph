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

  // 文字を 2 行までに収める。返り値 {lines, px}
  function fitLines(s, maxW) {
    var sizes = [12.5, 11.5, 11];
    var i;
    for (i = 0; i < sizes.length; i++) { if (textW(s, sizes[i]) <= maxW) return { lines: [s], px: sizes[i] }; }
    for (i = 0; i < sizes.length; i++) {
      var sp = splitBalanced(s, sizes[i]);
      if (textW(sp[0], sizes[i]) <= maxW && textW(sp[1], sizes[i]) <= maxW) return { lines: sp, px: sizes[i] };
    }
    // 最後の手段: 11px で 2 行、はみ出す分は切る
    var px = 11, line1 = "", j = 0;
    while (j < s.length && textW(line1 + s.charAt(j), px) <= maxW) { line1 += s.charAt(j); j++; }
    var line2 = "";
    while (j < s.length && textW(line2 + s.charAt(j) + "…", px) <= maxW) { line2 += s.charAt(j); j++; }
    if (j < s.length) line2 += "…";
    return { lines: [line1, line2], px: px };
  }
  function splitBalanced(s, px) {
    var best = 1, bestScore = 1e9;
    for (var k = 1; k < s.length; k++) {
      var a = s.slice(0, k), b = s.slice(k);
      var score = Math.max(textW(a, px), textW(b, px));
      var prev = s.charAt(k - 1), next = s.charAt(k);
      if (prev === " " || prev === "・" || prev === "、" || prev === "（" ) score -= px * 0.8;
      if (/[A-Za-z0-9]/.test(prev) && /[A-Za-z0-9]/.test(next)) score += px * 2; // 英単語の途中で切らない
      if (/[）」、。ー・ゃゅょっャュョッぁぃぅぇぉ]/.test(next)) score += px * 3;
      if (/[っッ]/.test(prev)) score += px * 3;
      if (/[のをでにはがとへ]/.test(prev) && !/[のをでにはがとへ]/.test(next)) score -= px * 1.6;
      if (/[\u4e00-\u9fff]/.test(prev) && /[\u4e00-\u9fff]/.test(next)) score += px * 0.6;
      if (score < bestScore) { bestScore = score; best = k; }
    }
    return [s.slice(0, best).replace(/\s+$/, ""), s.slice(best).replace(/^\s+/, "")];
  }

  /* ctx = {color, tex} */
  // label: (x, y) は文字の塊の中心の y。anchor = start | middle | end。maxW は幅。
  function label(ctx, parent, x, y, s, o) {
    s = str(s);
    if (!s) return null;
    o = o || {};
    var anchor = o.anchor || "middle";
    var maxW = o.maxW || 160;
    var color = o.color || INK;
    if (hasMath(s)) return mathLabel(ctx, parent, x, y, s, anchor, maxW, o.h || 40, color, o.weight);
    var f = fitLines(s, maxW);
    var lh = f.px * 1.22;
    var t = el("text", { x: x, "font-size": f.px, "font-family": FONT, fill: color, "text-anchor": anchor, "dominant-baseline": "central" }, parent);
    if (o.weight) t.setAttribute("font-weight", o.weight);
    for (var i = 0; i < f.lines.length; i++) {
      var ts = el("tspan", { x: x, y: y + (i - (f.lines.length - 1) / 2) * lh }, t);
      ts.textContent = f.lines[i];
    }
    return t;
  }
  function mathLabel(ctx, parent, x, y, s, anchor, maxW, h, color, weight) {
    var left = anchor === "start" ? x : (anchor === "end" ? x - maxW : x - maxW / 2);
    var fo = el("foreignObject", { x: left, y: y - h / 2, width: maxW, height: h }, parent);
    var div = document.createElementNS(XHTML, "div");
    div.setAttribute("style", "width:100%;height:100%;display:flex;align-items:center;justify-content:" +
      (anchor === "start" ? "flex-start" : (anchor === "end" ? "flex-end" : "center")) +
      ";flex-wrap:wrap;text-align:" + (anchor === "start" ? "left" : (anchor === "end" ? "right" : "center")) +
      ";font-size:12.5px;line-height:1.25;color:" + color + ";font-family:" + FONT + ";overflow:visible;" + (weight ? "font-weight:" + weight + ";" : ""));
    fo.appendChild(div);
    var parts = s.split(/(\$[^$]+\$)/);
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i];
      if (!p) continue;
      var span = document.createElementNS(XHTML, "span");
      if (/^\$[^$]+\$$/.test(p)) {
        var src = p.slice(1, -1);
        if (typeof ctx.tex === "function") {
          try { ctx.tex(span, src, false); } catch (e) { span.textContent = src; }
        } else { span.textContent = src; }
      } else {
        span.textContent = p;
      }
      div.appendChild(span);
    }
    return fo;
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
      line(parent, x + 3, y + h - 3, x + w - 3, y + 3, { color: o.strike, w: 1.2, opacity: 0.55 });
      var mx = x + w + 2, my = y - 2;
      line(parent, mx - 4, my - 4, mx + 4, my + 4, { color: o.strike, w: 1.8 });
      line(parent, mx - 4, my + 4, mx + 4, my - 4, { color: o.strike, w: 1.8 });
    }
    label(ctx, parent, x + w / 2, y + h / 2, s, { maxW: w - 12, h: h - 4, color: o.textColor || INK });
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
    if (xname) label(ctx, parent, P.x1 + 4, P.y1 + 18, xname, { anchor: "end", maxW: 170, color: MID });
    if (yname) label(ctx, parent, P.x0 + 10, P.y0 - 2, yname, { anchor: "start", maxW: 170, color: MID });
  }
  // 凡例（右の列）
  function Legend(ctx, parent, x, y) {
    this.ctx = ctx; this.g = parent; this.x = x; this.y = y;
  }
  Legend.prototype.row = function (s, icon) {
    s = str(s);
    if (!s) return;
    var cy = this.y + 14;
    icon(this.g, this.x, cy);
    label(this.ctx, this.g, this.x + 38, cy, s, { anchor: "start", maxW: 124 });
    this.y += 38;
  };
  function iconLine(o) { return function (g, x, y) { line(g, x, y, x + 30, y, o); }; }
  function iconDot(fill, r) { return function (g, x, y) { dot(g, x + 15, y, r || 4, fill); }; }
  function iconSwatch(color) { return function (g, x, y) { rect(g, x + 2, y - 8, 26, 16, { fill: color, fillOpacity: 0.14, stroke: color, w: 1.2, rx: 2 }); }; }

  /* ---------- 型 ---------- */
  var T = {};

  T.approx_window = function (ctx, g, L, opt) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    var shape = (opt && opt.shape) || "line";
    var u0 = 0.42;
    function f(u) { return 0.45 + 0.42 * Math.sin((u - 0.1) * 3.2) * (0.7 + 0.3 * u); }
    var h = 0.0005, f0 = f(u0), d1 = (f(u0 + h) - f(u0 - h)) / (2 * h), d2 = (f(u0 + h) - 2 * f0 + f(u0 - h)) / (h * h);
    function a(u) {
      var t = u - u0;
      if (shape === "flat") return f0;
      if (shape === "curve") return f0 + d1 * t + 0.5 * d2 * t * t;
      if (shape === "chord") { var fa = f(u0 - w), fb = f(u0 + w); return fa + (fb - fa) * (u - (u0 - w)) / (2 * w); }
      return f0 + d1 * t;
    }
    var w = shape === "flat" ? 0.11 : (shape === "curve" ? 0.22 : (shape === "chord" ? 0.17 : 0.15));
    var bl = P.X(u0 - w), br = P.X(u0 + w);
    rect(g, bl, P.y0, br - bl, P.y1 - P.y0, { fill: c, fillOpacity: 0.14, stroke: "none", rx: 0 });
    line(g, bl, P.y0, bl, P.y1, { color: c, w: 1, dash: "3 3" });
    line(g, br, P.y0, br, P.y1, { color: c, w: 1, dash: "3 3" });
    axes(ctx, g, P, L.x);
    path(g, fnPath(f, 0.02, 0.98, 80, P.X, P.Y), { w: 2.2 });
    var dd = "", pen = false;
    for (var i = 0; i <= 80; i++) {
      var u = 0.06 + 0.88 * i / 80, v = a(u);
      if (v < -0.02 || v > 1.02) { pen = false; continue; }
      dd += (pen ? " L" : " M") + P.X(u).toFixed(1) + "," + P.Y(v).toFixed(1); pen = true;
    }
    path(g, dd, { stroke: c, w: 2.2, dash: "7 5" });
    if (shape === "chord") {
      dot(g, bl, P.Y(f(u0 - w)), 5, "#fff", { stroke: c, w: 2.2 });
      dot(g, br, P.Y(f(u0 + w)), 5, "#fff", { stroke: c, w: 2.2 });
    }
    label(ctx, g, (bl + br) / 2, 11, L.window, { maxW: 200, color: c });
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.exact, iconLine({ w: 2.2 }));
    lg.row(L.approx, iconLine({ color: c, w: 2.2, dash: "7 5" }));
    lg.row(L.outside, function (gg, x, y) { line(gg, x, y, x + 30, y - 9, { w: 1.6 }); line(gg, x, y, x + 30, y + 9, { color: c, w: 1.6, dash: "4 3" }); });
  };

  T.limit_arrow = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    axes(ctx, g, P);
    var amps = [0.55, 0.32, 0.14], cols = ["#cbd2da", GRAY, MID];
    function base(u) { return 0.22 + 0.45 * u; }
    for (var i = 0; i < 3; i++) {
      (function (A) {
        path(g, fnPath(function (u) { return base(u) + A * Math.sin(u * 7.0) * Math.exp(-1.2 * u); }, 0.02, 0.97, 90, P.X, P.Y), { stroke: cols[i], w: 1.6 });
      })(amps[i]);
    }
    path(g, fnPath(base, 0.02, 0.97, 4, P.X, P.Y), { stroke: c, w: 4 });
    // 曲線から太線へ近づく矢印
    var ux = 0.225, yTop = P.Y(base(ux) + 0.55 * Math.sin(ux * 7) * Math.exp(-1.2 * ux));
    arrow(g, P.X(ux), yTop - 4, P.X(ux), P.Y(base(ux)) - 7, { color: INK, w: 1.4, size: 7 });
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.family, function (gg, x, y) { line(gg, x, y - 6, x + 30, y - 6, { color: "#cbd2da" }); line(gg, x, y, x + 30, y, { color: GRAY }); line(gg, x, y + 6, x + 30, y + 6, { color: MID }); });
    lg.row(L.limit, iconLine({ color: c, w: 4 }));
    lg.row(L.param, function (gg, x, y) { arrow(gg, x, y, x + 30, y, { w: 1.6, size: 7 }); });
  };

  T.terms_drop = function (ctx, g, L) {
    var c = ctx.color;
    var terms = arr(L.terms, 5), n = terms.length;
    if (n < 2) { while (terms.length < 3) terms.push(""); n = terms.length; }
    var df = parseInt(L.drop_from, 10);
    if (!(df >= 2 && df <= n)) df = n;
    var gap = 24, cw = Math.min(110, (500 - (n - 1) * gap) / n);
    var total = n * cw + (n - 1) * gap, x = (W - total) / 2, y = 34, ch = 50;
    var xs = [];
    for (var i = 0; i < n; i++) {
      var keep = i < df - 1;
      xs.push(x);
      if (keep) box(ctx, g, x, y, cw, ch, terms[i], { w: 2.6 });
      else {
        box(ctx, g, x, y, cw, ch, terms[i], { stroke: GRAY, w: 1.2, dash: "4 3", textColor: "#7b8794", strike: c });
      }
      if (i < n - 1) label(ctx, g, x + cw + gap / 2, y + ch / 2, "+", { maxW: 20, color: i < df - 2 ? INK : GRAY });
      x += cw + gap;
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

  T.tangent_slope = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    axes(ctx, g, P, L.x);
    function f(u) { return 0.08 + 0.95 * u * u * (1.15 - 0.4 * u); }
    var u0 = 0.55, h = 0.0005, f0 = f(u0), d = (f(u0 + h) - f(u0 - h)) / (2 * h);
    path(g, fnPath(f, 0.02, 0.97, 80, P.X, P.Y), { w: 2.2 });
    var t = function (u) { return f0 + d * (u - u0); };
    var ua = 0.25, ub = 0.86;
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

  T.points_mean = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    axes(ctx, g, P, L.x);
    var m = 0.53;
    var res = [3, 8, 11, 17, 20];
    for (var r = 0; r < res.length; r++) { var q = SCAT[res[r]]; line(g, P.X(q[0]), P.Y(q[1]), P.X(q[0]), P.Y(m), { color: GRAY, w: 1.2 }); }
    line(g, P.X(0.02), P.Y(m), P.X(0.98), P.Y(m), { color: c, w: 3.5 });
    for (var i = 0; i < SCAT.length; i++) dot(g, P.X(SCAT[i][0]), P.Y(SCAT[i][1]), 3.6, INK);
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.samples, iconDot(INK, 3.6));
    lg.row(L.mean, iconLine({ color: c, w: 3.5 }));
  };

  T.points_fit = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 150);
    axes(ctx, g, P, L.x);
    function f(u) { return 0.12 + 0.75 * (1 - Math.exp(-3.2 * u)); }
    var noise = [0.05, -0.06, 0.07, -0.03, 0.06, -0.07, 0.03, -0.05, 0.06, -0.02, 0.05, -0.06, 0.04, -0.04];
    path(g, fnPath(function (u) { return 0.1 + 0.8 * u; }, 0.02, 0.97, 4, P.X, P.Y), { stroke: GRAY, w: 1.4, dash: "5 4" });
    path(g, fnPath(function (u) { return 0.5 + 0.32 * Math.sin(u * 6.5 - 1.4); }, 0.02, 0.97, 80, P.X, P.Y), { stroke: GRAY, w: 1.4, dash: "5 4" });
    path(g, fnPath(f, 0.02, 0.97, 80, P.X, P.Y), { stroke: c, w: 2.6 });
    for (var i = 0; i < noise.length; i++) { var u = 0.05 + i * 0.068; dot(g, P.X(u), P.Y(f(u) + noise[i]), 3.6, INK); }
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.data, iconDot(INK, 3.6));
    lg.row(L.model, iconLine({ color: c, w: 2.6 }));
    lg.row(L.others, iconLine({ color: GRAY, w: 1.4, dash: "5 4" }));
  };

  T.area_integral = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 26, 22, 250, 150);
    function f(u) { return 0.05 + 0.82 * Math.exp(-Math.pow((u - 0.45) / 0.19, 2)); }
    var ua = 0.12, ub = 0.86;
    var d = fnPath(f, ua, ub, 60, P.X, P.Y) + " L" + P.X(ub) + "," + P.y1 + " L" + P.X(ua) + "," + P.y1 + " Z";
    path(g, d, { stroke: "none", fill: c, fillOpacity: 0.14 });
    line(g, P.X(ua), P.y1, P.X(ua), P.Y(f(ua)), { color: c, w: 1.2 });
    line(g, P.X(ub), P.y1, P.X(ub), P.Y(f(ub)), { color: c, w: 1.2 });
    axes(ctx, g, P, L.x);
    path(g, fnPath(f, 0.02, 0.97, 80, P.X, P.Y), { w: 2.2 });
    curveArrow(g, P.X(0.47), 126, 290, 112, 336, 128, { w: 1.8 });
    box(ctx, g, 340, 102, 166, 54, L.result, { w: 2.6 });
    var lg = new Legend(ctx, g, 340, 18);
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
    label(ctx, g, 257, 146, L.note, { maxW: 128, color: MID });
    rect(g, 326, 84, 184, 72, { w: 2.6 });
    label(ctx, g, 388, 120, L.result, { maxW: 118, h: 60 });
    rect(g, 454, 106, 46, 28, { fill: c, fillOpacity: 0.14, stroke: c, w: 1.6, rx: 3 });
  };

  T.relabel_axes = function (ctx, g, L) {
    var c = ctx.color;
    function f(u) { return 0.15 + 0.7 * Math.exp(-Math.pow((u - 0.35) / 0.18, 2)) + 0.1 * u; }
    function panel(x0, x1, ticks, col) {
      var P = plot(g, x0, 26, x1, 136);
      arrow(g, P.x0, P.y1, P.x1 + 6, P.y1, { color: MID, w: 1.2, size: 7 });
      arrow(g, P.x0, P.y1, P.x0, P.y0 - 6, { color: MID, w: 1.2, size: 7 });
      for (var i = 0; i < ticks.length; i++) line(g, P.X(ticks[i]), P.y1, P.X(ticks[i]), P.y1 + 6, { color: col, w: 1.6 });
      path(g, fnPath(f, 0.03, 0.95, 70, P.X, P.Y), { w: 2.2 });
      return P;
    }
    panel(22, 206, [0.15, 0.3, 0.45, 0.6, 0.75, 0.9], MID);
    panel(314, 498, [0.08, 0.14, 0.22, 0.34, 0.52, 0.8], c);
    arrow(g, 222, 64, 300, 64, { both: true, w: 1.8 });
    label(ctx, g, 261, 92, L.rule, { maxW: 96 });
    label(ctx, g, 210, 154, L.old_var, { anchor: "end", maxW: 180, color: MID });
    label(ctx, g, 502, 154, L.new_var, { anchor: "end", maxW: 180, color: c });
    label(ctx, g, 260, 178, L.same, { maxW: 300 });
  };

  T.two_forms = function (ctx, g, L) {
    box(ctx, g, 20, 34, 206, 72, L.form_a, { w: 1.8 });
    box(ctx, g, 294, 34, 206, 72, L.form_b, { w: 1.8 });
    var t = el("text", { x: 260, y: 70, "font-size": 30, "font-family": FONT, fill: INK, "text-anchor": "middle", "dominant-baseline": "central" }, g);
    t.textContent = "≡";
    path(g, "M123,110 L123,134 L397,134 L397,110", { stroke: ctx.color, w: 2 });
    label(ctx, g, 260, 158, L.same, { maxW: 300 });
  };

  T.intersect_lines = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 156);
    axes(ctx, g, P, L.x, L.y);
    function l1(u) { return 0.08 + 0.8 * u; }
    function l2(u) { return 0.72 - 0.55 * u; }
    path(g, "M" + P.X(0.04) + "," + P.Y(l1(0.04)) + " L" + P.X(0.96) + "," + P.Y(l1(0.96)), { w: 2.2 });
    path(g, "M" + P.X(0.04) + "," + P.Y(l2(0.04)) + " L" + P.X(0.96) + "," + P.Y(l2(0.96)), { w: 2.2, dash: "7 5" });
    var ui = (0.72 - 0.08) / 1.35;
    dot(g, P.X(ui), P.Y(l1(ui)), 9, c, { opacity: 0.25 });
    dot(g, P.X(ui), P.Y(l1(ui)), 5, c);
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.eq1, iconLine({ w: 2.2 }));
    lg.row(L.eq2, iconLine({ w: 2.2, dash: "7 5" }));
    lg.row(L.solution, iconDot(c, 5));
  };

  T.ladder_orders = function (ctx, g, L) {
    var c = ctx.color;
    var steps = arr(L.steps, 4), n = steps.length;
    if (n < 2) { steps = ["", "", ""]; n = 3; }
    var x0 = 16, wStep = (504 - x0) / n, rise = Math.min(42, 128 / n), base = 172;
    var cards = [];
    var d = "M" + x0 + "," + base;
    for (var i = 0; i < n; i++) {
      var ty = base - i * rise; // 段の上面
      var xL = x0 + i * wStep, xR = x0 + (i + 1) * wStep;
      d += " L" + xL + "," + (ty - 4) + " L" + xR + "," + (ty - 4);
      var cw = wStep - 16, chh = 36;
      cards.push({ x: xL + 6, y: ty - 8 - chh, w: cw, h: chh });
    }
    d += " L" + (x0 + n * wStep) + "," + base;
    path(g, d, { stroke: GRAY, w: 2 });
    for (var k = 0; k < n; k++) {
      var cd = cards[k];
      box(ctx, g, cd.x, cd.y, cd.w, cd.h, steps[k], { w: k === n - 1 ? 2.6 : 1.5 });
      if (k < n - 1) {
        var nx = cards[k + 1];
        curveArrow(g, cd.x + cd.w * 0.55, cd.y, cd.x + cd.w * 0.75, nx.y + nx.h / 2 - 6, nx.x - 2, nx.y + nx.h / 2, { color: c, w: 1.8 });
      }
    }
    var ct = str(L.carry);
    if (ct) {
      curveArrow(g, 20, 34, 30, 18, 44, 18, { color: c, w: 1.6, size: 7 });
      label(ctx, g, 52, 22, ct, { anchor: "start", maxW: Math.max(140, (n - 1) * wStep - 60) });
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
        if (i === k - 1) { box(ctx, g, x, y, cw, ch, items[i], { stroke: GRAY, w: 1.2, dash: "4 3", textColor: "#7b8794", strike: c }); }
        else box(ctx, g, x, y, cw, ch, items[i], { w: 2.6 });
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
    lg.row(L.view_b, function (gg, x, y) { line(gg, x + 4, y + 10, x + 28, y + 2, { color: MID, w: 1.4, dash: "4 3" }); line(gg, x + 4, y + 10, x - 2 + 4 + 4, y - 12, { color: MID, w: 1.4, dash: "4 3" }); });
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
    var pts = [[44, 52], [70, 40], [98, 60], [126, 46], [154, 66], [56, 84], [84, 96], [112, 80], [140, 102], [168, 88],
      [48, 120], [78, 132], [106, 116], [134, 138], [162, 124], [92, 150]];
    for (var i = 0; i < pts.length; i++) dot(g, pts[i][0], pts[i][1], 4.2, GRAY);
    var stop = [[230, 58], [238, 90], [226, 118], [240, 140]];
    for (var j = 0; j < stop.length; j++) dot(g, stop[j][0], stop[j][1], 4.2, GRAY, { opacity: 0.45 });
    line(g, 260, 30, 260, 158, { color: c, w: 3.4, dash: "9 6" });
    arrow(g, 186, 96, 214, 96, { color: GRAY, w: 1.4, size: 7 });
    arrow(g, 278, 96, 314, 96, { color: INK, w: 1.6, size: 7 });
    var keep = [[340, 74], [372, 104], [348, 124]];
    for (var k = 0; k < keep.length; k++) dot(g, keep[k][0], keep[k][1], 6, INK);
    label(ctx, g, 260, 16, L.condition, { maxW: 230, color: c, weight: "bold" });
    label(ctx, g, 105, 174, L.candidates, { maxW: 180, color: MID });
    label(ctx, g, 400, 174, L.remain, { maxW: 200 });
  };

  var OPS = { "+": "+", "-": "−", "−": "−", "×": "×", "*": "×", "x": "×", "÷": "÷", "/": "÷" };
  T.combine_blocks = function (ctx, g, L) {
    var parts = arr(L.parts, 3), n = parts.length;
    if (n < 2) { parts = ["", ""]; n = 2; }
    var ops = arr(L.ops, 2);
    var gap = 30, bw = n === 3 ? 84 : 124, x = 12, y = 66, bh = 60;
    for (var i = 0; i < n; i++) {
      box(ctx, g, x, y, bw, bh, parts[i], { w: 1.6 });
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

  T.split_parts = function (ctx, g, L) {
    var c = ctx.color;
    var parts = arr(L.parts, 3), n = parts.length;
    if (n < 2) { parts = ["", "", ""]; n = 3; }
    box(ctx, g, 18, 64, 150, 62, L.whole, { w: 2.4 });
    var ys = n === 3 ? [30, 95, 160] : [56, 134];
    for (var i = 0; i < n; i++) {
      curveArrow(g, 172, 95, 250, 95, 330, ys[i], { color: c, w: 1.8 });
      box(ctx, g, 336, ys[i] - 21, 170, 42, parts[i], { w: 1.5 });
    }
    label(ctx, g, 93, 152, L.rule, { maxW: 160, color: MID });
  };

  T.transform_pair = function (ctx, g, L) {
    var c = ctx.color;
    rect(g, 18, 28, 192, 108, { stroke: GRAY, w: 1.2 });
    var P = plot(g, 26, 38, 202, 126);
    path(g, fnPath(function (u) { return 0.5 + 0.22 * Math.sin(u * 18) + 0.16 * Math.sin(u * 7 + 1) + 0.08 * Math.sin(u * 41); }, 0, 1, 160, P.X, P.Y), { w: 1.8 });
    rect(g, 310, 28, 192, 108, { stroke: GRAY, w: 1.2 });
    line(g, 322, 124, 490, 124, { color: MID, w: 1.2 });
    var hs = [0.25, 0.55, 0.92, 0.4, 0.7, 0.18];
    for (var i = 0; i < hs.length; i++) { var bx = 336 + i * 26; rect(g, bx, 124 - hs[i] * 84, 12, hs[i] * 84, { fill: c, fillOpacity: i === 2 || i === 4 ? 1 : 0.55, stroke: "none", rx: 1 }); }
    arrow(g, 218, 70, 302, 70, { both: true, w: 1.8 });
    label(ctx, g, 260, 98, L.rule, { maxW: 92 });
    label(ctx, g, 114, 156, L.left, { maxW: 192 });
    label(ctx, g, 406, 156, L.right, { maxW: 192 });
  };

  T.steps_chain = function (ctx, g, L) {
    var c = ctx.color;
    var boxes = arr(L.boxes, 4), n = boxes.length;
    if (n < 3) { while (boxes.length < 3) boxes.push(""); n = boxes.length; }
    var moves = arr(L.moves, n - 1);
    var gap = 40, bw = (500 - (n - 1) * gap) / n, x0 = 10, y = 92, bh = 64;
    for (var i = 0; i < n; i++) {
      var x = x0 + i * (bw + gap);
      box(ctx, g, x, y, bw, bh, boxes[i], { w: i === n - 1 ? 3 : 1.5 });
      if (i < n - 1) {
        var ax = x + bw + 4, mid = x + bw + gap / 2;
        arrow(g, ax, y + bh / 2, ax + gap - 8, y + bh / 2, { color: c, w: 2 });
        var mv = moves[i];
        if (mv) {
          label(ctx, g, mid, 44, mv, { maxW: bw + gap - 22, color: c });
          line(g, mid, 62, mid, y + bh / 2 - 6, { color: c, w: 1, dash: "2 3" });
        }
      }
    }
  };

  T.principle_branch = function (ctx, g, L) {
    var c = ctx.color;
    rect(g, 130, 10, 260, 54, { w: 2.6 });
    label(ctx, g, 250, 37, L.principle, { maxW: 200, h: 48 });
    // 左右対称の印
    line(g, 364, 20, 364, 54, { color: c, w: 1.2, dash: "3 2" });
    el("polygon", { points: "360,30 348,37 360,44", fill: c }, g);
    el("polygon", { points: "368,30 380,37 368,44", fill: c }, g);
    var res = arr(L.results, 2);
    var n = res.length || 2;
    if (n === 1) {
      arrow(g, 260, 66, 260, 116, { w: 1.8 });
      box(ctx, g, 160, 120, 200, 56, res[0], { w: 1.6 });
      label(ctx, g, 272, 91, L.note, { anchor: "start", maxW: 200, color: MID });
    } else {
      arrow(g, 220, 66, 135, 116, { w: 1.8 });
      arrow(g, 300, 66, 385, 116, { w: 1.8 });
      box(ctx, g, 36, 120, 200, 56, res[0] || "", { w: 1.6 });
      box(ctx, g, 284, 120, 200, 56, res[1] || "", { w: 1.6 });
      label(ctx, g, 260, 94, L.note, { maxW: 130, color: MID });
    }
  };

  T.replace_shape = function (ctx, g, L) {
    var c = ctx.color;
    function cx(u) { return 0.5 + 0.25 * Math.sin(u * 5) + 0.12 * Math.sin(u * 23) + 0.07 * Math.sin(u * 47 + 0.5); }
    function sm(u) { return 0.5 + 0.25 * Math.sin(u * 5); }
    var A = plot(g, 22, 14, 196, 104), B = plot(g, 324, 14, 498, 104);
    path(g, fnPath(cx, 0, 1, 200, A.X, A.Y), { w: 1.6 });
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
    label(ctx, g, 412, 124, L.simple, { maxW: 170, color: c });
    label(ctx, g, 336, 158, L.diff, { anchor: "start", maxW: 172, color: MID });
  };

  T.compare_bars = function (ctx, g, L) {
    var c = ctx.color, x0 = 24, ea = 330, eb = 246;
    rect(g, x0, 30, ea - x0, 32, { fill: LIGHT, stroke: MID, w: 1.4, rx: 3 });
    rect(g, x0, 100, eb - x0, 32, { fill: c, fillOpacity: 0.14, stroke: c, w: 2, rx: 3 });
    label(ctx, g, x0 + 10, 46, L.a, { anchor: "start", maxW: ea - x0 - 20 });
    label(ctx, g, x0 + 10, 116, L.b, { anchor: "start", maxW: eb - x0 - 20 });
    line(g, ea, 62, ea, 150, { color: GRAY, w: 1, dash: "3 3" });
    line(g, eb, 132, eb, 150, { color: GRAY, w: 1, dash: "3 3" });
    arrow(g, eb, 146, ea, 146, { both: true, color: c, w: 1.8, size: 7 });
    dot(g, (ea + eb) / 2, 146, 3.2, c);
    label(ctx, g, (ea + eb) / 2, 170, L.gap, { maxW: 170, color: c });
    arrow(g, 346, 82, 372, 82, { w: 1.8, size: 7 });
    box(ctx, g, 378, 52, 130, 60, L.verdict, { w: 2.8 });
  };

  T.ruler_rescale = function (ctx, g, L, opt) {
    var half = opt && opt.ratio === "one_and_half";
    var c = ctx.color, x0 = 150, x1 = 500, a = 200, b = 350, yt = 62, yb = 128;
    function ruler(y, ticks, strong) {
      rect(g, a, y - 14, b - a, 14, { fill: c, fillOpacity: 0.14, stroke: c, w: 1.4, rx: 0 });
      line(g, x0, y, x1, y, { color: INK, w: 1.6 });
      for (var i = 0; i < ticks.length; i++) line(g, ticks[i], y, ticks[i], y + (strong ? 12 : 8), { color: INK, w: strong ? 2 : 1.3 });
    }
    var tt = [];
    for (var x = x0; x <= x1 + 0.1; x += 25) tt.push(x);
    ruler(yt, tt, false);
    var unitW = half ? 100 : (b - a);
    ruler(yb, half ? [x0, a, a + 100, a + 200, x1] : [x0, a, b, x1], true);
    if (half) line(g, b, yb, b, yb + 6, { color: INK, w: 1.3 });
    line(g, a, yt + 10, a, yb - 16, { color: GRAY, w: 1.2, dash: "2 3" });
    line(g, b, yt + 10, b, yb - 16, { color: GRAY, w: 1.2, dash: "2 3" });
    // 基準 = 1 の印
    var oneX = a + unitW / 2;
    if (half) path(g, "M" + (a + 2) + "," + (yb + 16) + " L" + (a + 2) + "," + (yb + 20) + " L" + (a + 98) + "," + (yb + 20) + " L" + (a + 98) + "," + (yb + 16), { stroke: c, w: 1.2 });
    dot(g, oneX, yb - 7, 8, "#fff", { stroke: c, w: 1.4 });
    var one = el("text", { x: oneX, y: yb - 7, "font-size": 11, "font-family": FONT, fill: c, "text-anchor": "middle", "dominant-baseline": "central", "font-weight": "bold" }, g);
    one.textContent = "1";
    label(ctx, g, (a + b) / 2, 30, L.span, { maxW: 220, color: c, weight: "bold" });
    label(ctx, g, 12, yt, L.top, { anchor: "start", maxW: 128 });
    label(ctx, g, 12, yb, L.bottom, { anchor: "start", maxW: 128 });
    label(ctx, g, (a + b) / 2, 164, L.unit, { maxW: 240, color: MID });
  };

  T.stretch_circle = function (ctx, g, L) {
    var c = ctx.color, cx = 80, cy = 84, r = 40;
    line(g, cx - 54, cy, cx + 54, cy, { color: GRAY, w: 1.2 });
    line(g, cx, cy - 54, cx, cy + 54, { color: GRAY, w: 1.2 });
    el("circle", { cx: cx, cy: cy, r: r, fill: "none", stroke: INK, "stroke-width": 2.2 }, g);
    arrow(g, 144, cy, 206, cy, { w: 1.8 });
    label(ctx, g, 175, cy + 24, L.note, { maxW: 80, color: MID });
    var ex = 310, ey = 84, rx = 80, ry = 52;
    line(g, ex - rx - 10, ey, ex + rx + 10, ey, { color: GRAY, w: 1.2 });
    line(g, ex, ey - ry - 10, ex, ey + ry + 10, { color: GRAY, w: 1.2 });
    el("circle", { cx: ex, cy: ey, r: r, fill: "none", stroke: GRAY, "stroke-width": 1.2, "stroke-dasharray": "3 3" }, g);
    el("ellipse", { cx: ex, cy: ey, rx: rx, ry: ry, fill: c, "fill-opacity": 0.14, stroke: c, "stroke-width": 2.4 }, g);
    arrow(g, ex - rx, ey + ry + 16, ex + rx, ey + ry + 16, { both: true, color: INK, w: 1.4, size: 7 });
    arrow(g, ex + rx + 18, ey - ry, ex + rx + 18, ey + ry, { both: true, color: INK, w: 1.4, size: 7 });
    label(ctx, g, cx, 160, L.before, { maxW: 150 });
    label(ctx, g, ex, 16, L.after, { maxW: 220, color: c, weight: "bold" });
    label(ctx, g, ex, 172, L.across, { maxW: 200 });
    label(ctx, g, ex + rx + 28, ey, L.along, { anchor: "start", maxW: 96 });
  };

  T.curve_root = function (ctx, g, L) {
    var c = ctx.color, P = plot(g, 30, 22, 330, 146), lv = 0.55;
    arrow(g, P.x0, P.y1, P.x1 + 6, P.y1, { color: MID, w: 1.2, size: 7 });
    arrow(g, P.x0, P.y1, P.x0, P.y0 - 6, { color: MID, w: 1.2, size: 7 });
    function f(u) { return 0.05 + 0.9 * (1 - Math.exp(-2.5 * u)); }
    function f2(u) { return 0.05 + 0.9 * (1 - Math.exp(-3.6 * u)); }
    var r1 = -Math.log(1 - 0.5 / 0.9) / 2.5, r2 = -Math.log(1 - 0.5 / 0.9) / 3.6;
    line(g, P.X(0.01), P.Y(lv), P.X(0.97), P.Y(lv), { color: MID, w: 1.6, dash: "8 4" });
    path(g, fnPath(f2, 0.01, 0.97, 80, P.X, P.Y), { stroke: "#c3cbd4", w: 1.8 });
    path(g, fnPath(f, 0.01, 0.97, 80, P.X, P.Y), { w: 2.4 });
    line(g, P.X(r1), P.Y(lv), P.X(r1), P.y1, { color: c, w: 1.3, dash: "2 3" });
    line(g, P.X(r2), P.Y(lv), P.X(r2), P.y1, { color: GRAY, w: 1, dash: "2 3" });
    arrow(g, P.X(r1) - 3, P.y1 - 8, P.X(r2) + 3, P.y1 - 8, { color: MID, w: 1.2, size: 6 });
    dot(g, P.X(r2), P.Y(lv), 3.5, GRAY);
    dot(g, P.X(r1), P.Y(lv), 5.5, c);
    dot(g, P.X(r1), P.y1, 3.5, c);
    label(ctx, g, P.X(r1), P.y1 + 18, L.root, { maxW: 140, color: c, weight: "bold" });
    label(ctx, g, P.x1 + 4, P.y1 + 18, L.x, { anchor: "end", maxW: 120, color: MID });
    var lg = new Legend(ctx, g, 350, 22);
    lg.row(L.curve, iconLine({ w: 2.4 }));
    lg.row(L.level, iconLine({ color: MID, w: 1.6, dash: "8 4" }));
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
    var lg = new Legend(ctx, g, 350, 8);
    lg.row(L.part_a, iconLine({ w: 1.4 }));
    lg.row(L.part_b, iconLine({ w: 1.4, dash: "5 4" }));
    lg.row(L.sum, iconLine({ color: c, w: 3.6 }));
    label(ctx, g, P.x1 + 14, P.y1, L.x, { anchor: "start", maxW: 160, color: MID });
  };

  var TYPE_NAMES = ["approx_window", "limit_arrow", "terms_drop", "tangent_slope", "points_mean", "points_fit", "area_integral",
    "interval_domain", "slot_insert", "relabel_axes", "two_forms", "intersect_lines", "ladder_orders", "grid_march", "cancel_pair",
    "absorb_coeff", "two_views", "fix_knob", "sieve_conditions", "combine_blocks", "split_parts", "transform_pair", "steps_chain",
    "principle_branch", "replace_shape", "compare_bars", "ruler_rescale", "stretch_circle", "curve_root", "sum_two_curves"];

  function render(container, sketch, options) {
    var wrap = null;
    try {
      if (!container || !sketch || typeof sketch.type !== "string" || !T.hasOwnProperty(sketch.type)) return null;
      options = options || {};
      var color = (typeof options.color === "string" && /^#[0-9a-fA-F]{3,8}$/.test(options.color)) ? options.color : "#d97706";
      var ctx = { color: color, tex: typeof options.tex === "function" ? options.tex : null };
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
      return wrap;
    } catch (e) {
      if (wrap && wrap.parentNode) wrap.parentNode.removeChild(wrap);
      return null;
    }
  }

  window.MCSketch = {
    types: function () { return TYPE_NAMES.slice(); },
    render: render
  };
})();
