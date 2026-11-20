/*
 * paper-plates-matter.js — 論文の図解の絵の型（粒子・装置・立体の面）。共有レンダラ paper-plates.js の登録口
 * window.PaperPlates.registerPicture(type, fn, {group, wide}) に描画関数を足す（設計書 §19・§20）。ES5。
 * 読み込み順は 核 → chart → space → matter。
 *
 *   particle_decay    … 中に構成要素をもつ親の粒子が、いくつかの粒子に変わる（1〜2 通りを上下に比べる）
 *   collision_event   … 輪切りの検出器の中心で衝突が起き、粒子の跡が放射状に出る
 *   apparatus         … 実験・観測の装置の立体的な絵（6 つの形）と部位の引き出し
 *   landscape_surface … 立体的な起伏の面（谷・二つの谷・輪の谷・坂・丘）と、その上の玉
 *   projection_shadow … 平面の上の立体的な山を、片方の軸へ押しつぶした影
 *
 * 描き方の決まりは paper-plates.js の「絵の型」と同じ（図形は SVG、文字は HTML のラベル、色は役割だけ、
 * 地の絵は中間色、乱数は種つき）。立体は遠近・等角の投影と、陰影のグラデーション（光は左上から）、
 * 前後の重なり、奥ほど細く淡い線で見せる。陰影の色は CSS 変数（--pp-m-*）で、ライト・ダークの両方で読める。
 * 部品のキー（data-pp-key）は backend/core/visual_explainer/targets.py と同じ文字列。
 */
(function (root) {
  "use strict";
  var PP = root.PaperPlates;
  if (!PP || !PP.registerPicture || !PP.pic) return;

  var K = PP.pic;
  var newPic = K.newPic, need = K.need, arr = K.arr, str = K.str, isObj = K.isObj;
  var rng = K.rng, pathD = K.pathD, textUnits = K.textUnits, roleOf = K.roleOf, roleClass = K.roleClass;
  var SEED = 20261120;
  var PI = Math.PI;

  function n1(v) { return Math.round(v * 10) / 10; }
  function trim(s) { return str(s).replace(/^\s+|\s+$/g, ""); }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function ptsAttr(list) {
    var s = [];
    for (var i = 0; i < list.length; i++) s.push(n1(list[i][0]) + "," + n1(list[i][1]));
    return s.join(" ");
  }
  function smoothD(list, close) {
    // 点列を通る滑らかな曲線（Catmull-Rom → 3 次ベジエ）。
    if (list.length < 3) return pathD(list, close);
    var d = "M" + n1(list[0][0]) + " " + n1(list[0][1]);
    var n = list.length;
    for (var i = 0; i < (close ? n : n - 1); i++) {
      var p0 = list[(i - 1 + n) % n], p1 = list[i], p2 = list[(i + 1) % n], p3 = list[(i + 2) % n];
      if (!close) { if (i === 0) p0 = p1; if (i + 2 >= n) p3 = p2; }
      var c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      var c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += " C" + n1(c1x) + " " + n1(c1y) + " " + n1(c2x) + " " + n1(c2y) + " " + n1(p2[0]) + " " + n1(p2[1]);
    }
    return close ? d + " Z" : d;
  }
  // 円環（扇形の帯）の path。中心 (cx, cy)、半径 r0〜r1、角度 a0〜a1（ラジアン）。sx/sy で楕円に潰せる。
  function annulusD(cx, cy, r0, r1, a0, a1, sx, sy) {
    sx = sx || 1; sy = sy || 1;
    var full = Math.abs(a1 - a0) >= 2 * PI - 1e-6;
    if (full) {
      return "M" + n1(cx + r1 * sx) + " " + n1(cy) +
        " A" + n1(r1 * sx) + " " + n1(r1 * sy) + " 0 1 1 " + n1(cx - r1 * sx) + " " + n1(cy) +
        " A" + n1(r1 * sx) + " " + n1(r1 * sy) + " 0 1 1 " + n1(cx + r1 * sx) + " " + n1(cy) +
        (r0 > 0 ? " M" + n1(cx + r0 * sx) + " " + n1(cy) +
          " A" + n1(r0 * sx) + " " + n1(r0 * sy) + " 0 1 0 " + n1(cx - r0 * sx) + " " + n1(cy) +
          " A" + n1(r0 * sx) + " " + n1(r0 * sy) + " 0 1 0 " + n1(cx + r0 * sx) + " " + n1(cy) : "") + " Z";
    }
    var large = (a1 - a0) > PI ? 1 : 0;
    function pt(r, a) { return n1(cx + r * sx * Math.cos(a)) + " " + n1(cy + r * sy * Math.sin(a)); }
    return "M" + pt(r1, a0) + " A" + n1(r1 * sx) + " " + n1(r1 * sy) + " 0 " + large + " 1 " + pt(r1, a1) +
      " L" + pt(r0, a1) + " A" + n1(r0 * sx) + " " + n1(r0 * sy) + " 0 " + large + " 0 " + pt(r0, a0) + " Z";
  }
  // 波線（仲立ちの粒子・結びつき）。始点から終点へ、振幅 amp・山の数 waves。
  function waveD(x1, y1, x2, y2, amp, waves) {
    var L = Math.sqrt((x2 - x1) * (x2 - x1) + (y2 - y1) * (y2 - y1)) || 1;
    var ux = (x2 - x1) / L, uy = (y2 - y1) / L, px = -uy, py = ux;
    var list = [];
    var steps = Math.max(16, Math.round(waves * 14));
    for (var i = 0; i <= steps; i++) {
      var t = i / steps;
      var env = Math.min(1, Math.min(t, 1 - t) * 8);
      var o = Math.sin(t * waves * 2 * PI) * amp * env;
      list.push([x1 + ux * L * t + px * o, y1 + uy * L * t + py * o]);
    }
    return smoothD(list);
  }

  // ---- 陰影の素材（1 枚の絵に 1 組。色は CSS 変数で、テーマが変わっても読める） ----
  function mx(p) {
    if (p._mx) return p._mx;
    var o = {};
    function grad(tag, name, attrs, stops, cls) {
      var id = p.uid("m-" + name);
      attrs.id = id;
      if (cls) attrs["class"] = cls;
      var g = p.add(p.defs, tag, attrs);
      for (var i = 0; i < stops.length; i++) {
        p.add(g, "stop", { offset: stops[i][0], "class": stops[i][1], "stop-opacity": stops[i][2] });
      }
      return "url(#" + id + ")";
    }
    o.grad = grad;
    // 球の光（左上）と影（右下の縁）。
    o.hl = grad("radialGradient", "hl", { cx: "36%", cy: "30%", r: "60%", fx: "30%", fy: "24%" },
      [["0%", "pp-m-hi", 0.95], ["30%", "pp-m-hi", 0.42], ["100%", "pp-m-hi", 0]]);
    o.sh = grad("radialGradient", "sh", { cx: "40%", cy: "36%", r: "66%" },
      [["0%", "pp-m-lo", 0], ["58%", "pp-m-lo", 0.04], ["100%", "pp-m-lo", 0.5]]);
    // 円筒の陰影（軸に垂直な向きの明暗）。X = 縦の円筒、Y = 横の円筒。
    var cyl = [["0%", "pp-m-lo", 0.42], ["20%", "pp-m-hi", 0.55], ["40%", "pp-m-hi", 0.08], ["72%", "pp-m-lo", 0.12], ["100%", "pp-m-lo", 0.48]];
    o.cylX = grad("linearGradient", "cylx", { x1: "0", y1: "0", x2: "1", y2: "0" }, cyl);
    o.cylY = grad("linearGradient", "cyly", { x1: "0", y1: "0", x2: "0", y2: "1" }, cyl);
    // 凹んだ内側（水槽の内壁など）: 中ほどが明るく、両端が暗い。
    o.concave = grad("linearGradient", "concave", { x1: "0", y1: "0", x2: "1", y2: "0" },
      [["0%", "pp-m-lo", 0.42], ["50%", "pp-m-lo", 0], ["100%", "pp-m-lo", 0.42]]);
    // 面の明暗（上が明るい・左上から右下へ）。
    o.topLit = grad("linearGradient", "toplit", { x1: "0", y1: "0", x2: "0.6", y2: "1" },
      [["0%", "pp-m-hi", 0.5], ["100%", "pp-m-hi", 0]]);
    o.faceDim = grad("linearGradient", "facedim", { x1: "0", y1: "0", x2: "1", y2: "1" },
      [["0%", "pp-m-hi", 0.18], ["100%", "pp-m-lo", 0.3]]);
    var f = p.add(p.defs, "filter", { id: p.uid("m-blur"), x: "-60%", y: "-60%", width: "220%", height: "220%" });
    p.add(f, "feGaussianBlur", { stdDeviation: "5" });
    o.blur = "url(#" + p.uid("m-blur") + ")";
    var f2 = p.add(p.defs, "filter", { id: p.uid("m-blur2"), x: "-60%", y: "-60%", width: "220%", height: "220%" });
    p.add(f2, "feGaussianBlur", { stdDeviation: "2.2" });
    o.blur2 = "url(#" + p.uid("m-blur2") + ")";
    o.glow = {};
    p._mx = o;
    return o;
  }
  // 役割色の光の輪（中心が濃く、外へ消える）。
  function glowOf(p, role) {
    var o = mx(p);
    var r = roleOf(role);
    if (!o.glow[r]) {
      o.glow[r] = o.grad("radialGradient", "glow-" + r, { cx: "50%", cy: "50%", r: "50%" },
        [["0%", "pp-m-k", 0.55], ["45%", "pp-m-k", 0.2], ["100%", "pp-m-k", 0]], roleClass(r));
    }
    return o.glow[r];
  }
  // 陰影のある球。base は地の塗りのクラス（役割色なら pp-fk）。
  function ball(p, g, cx, cy, r, base, rim) {
    var o = mx(p);
    p.add(g, "circle", { "class": base || "pp-fk", cx: n1(cx), cy: n1(cy), r: n1(r) });
    p.add(g, "circle", { "class": "pp-m-ov", cx: n1(cx), cy: n1(cy), r: n1(r), fill: o.sh });
    p.add(g, "circle", { "class": "pp-m-ov", cx: n1(cx), cy: n1(cy), r: n1(r), fill: o.hl });
    if (rim) p.add(g, "circle", { "class": rim, cx: n1(cx), cy: n1(cy), r: n1(r) });
  }
  // 球の縁のつや（左上の細い弧）。
  function glint(p, g, cx, cy, r, w) {
    var a0 = PI * 1.08, a1 = PI * 1.42, rr = r * 0.8;
    p.add(g, "path", {
      "class": "pp-m-glint", "stroke-width": w || Math.max(2, r * 0.09),
      d: "M" + n1(cx + rr * Math.cos(a0)) + " " + n1(cy + rr * Math.sin(a0)) + " A" + n1(rr) + " " + n1(rr) + " 0 0 1 " +
        n1(cx + rr * Math.cos(a1)) + " " + n1(cy + rr * Math.sin(a1))
    });
  }
  // 2 点を結ぶ円筒（管）。cap = "start" | "end" | "both" | "none"、capK は端の楕円の潰れ。
  function tube(p, g, x1, y1, x2, y2, r, o) {
    o = o || {};
    var M = mx(p);
    var L = Math.sqrt((x2 - x1) * (x2 - x1) + (y2 - y1) * (y2 - y1));
    var ang = Math.atan2(y2 - y1, x2 - x1) * 180 / PI;
    var t = p.add(g, "g", { transform: "translate(" + n1(x1) + " " + n1(y1) + ") rotate(" + n1(ang) + ")" });
    var base = o.base || "pp-m-metal";
    var ck = o.capK == null ? 0.32 : o.capK;
    var cap = o.cap || "end";
    if (cap === "start" || cap === "both") p.add(t, "ellipse", { "class": base, cx: 0, cy: 0, rx: n1(r * ck), ry: n1(r) });
    p.add(t, "rect", { "class": base, x: 0, y: n1(-r), width: n1(L), height: n1(2 * r) });
    p.add(t, "rect", { "class": "pp-m-ov", x: 0, y: n1(-r), width: n1(L), height: n1(2 * r), fill: M.cylY });
    p.add(t, "line", { "class": "pp-m-edge", x1: 0, y1: n1(-r), x2: n1(L), y2: n1(-r) });
    p.add(t, "line", { "class": "pp-m-edge", x1: 0, y1: n1(r), x2: n1(L), y2: n1(r) });
    if (cap === "end" || cap === "both") {
      p.add(t, "ellipse", { "class": o.capBase || base, cx: n1(L), cy: 0, rx: n1(r * ck), ry: n1(r) });
      p.add(t, "ellipse", { "class": "pp-m-ov", cx: n1(L), cy: 0, rx: n1(r * ck), ry: n1(r), fill: M.faceDim });
      p.add(t, "ellipse", { "class": "pp-m-edge", cx: n1(L), cy: 0, rx: n1(r * ck), ry: n1(r) });
    }
    return t;
  }
  // 斜めから見た箱（正面・上面・右側面）。d は奥行き。
  function box3(p, g, x, y, w, h, d, o) {
    o = o || {};
    var M = mx(p);
    var dx = d * 0.78, dy = d * 0.52;
    var base = o.base || "pp-m-metal";
    var top = [[x, y], [x + dx, y - dy], [x + w + dx, y - dy], [x + w, y]];
    var side = [[x + w, y], [x + w + dx, y - dy], [x + w + dx, y + h - dy], [x + w, y + h]];
    p.add(g, "polygon", { "class": base, points: ptsAttr(side) });
    p.add(g, "polygon", { "class": "pp-m-ov pp-m-shade", points: ptsAttr(side) });
    p.add(g, "polygon", { "class": base, points: ptsAttr(top) });
    p.add(g, "polygon", { "class": "pp-m-ov pp-m-light", points: ptsAttr(top) });
    p.add(g, "rect", { "class": base, x: n1(x), y: n1(y), width: n1(w), height: n1(h) });
    p.add(g, "rect", { "class": "pp-m-ov", x: n1(x), y: n1(y), width: n1(w), height: n1(h), fill: M.faceDim });
    p.add(g, "polygon", { "class": "pp-m-edge", points: ptsAttr([[x, y], [x + dx, y - dy], [x + w + dx, y - dy], [x + w + dx, y + h - dy], [x + w, y + h], [x, y + h]]) });
    p.add(g, "polyline", { "class": "pp-m-edge", points: ptsAttr([[x, y], [x + w, y], [x + w + dx, y - dy]]) });
    p.add(g, "line", { "class": "pp-m-edge", x1: n1(x + w), y1: n1(y), x2: n1(x + w), y2: n1(y + h) });
    return { front: [x, y, w, h], dx: dx, dy: dy };
  }
  // 星空の一画（地の絵）。
  function starField(p, g, x, y, w, h, n, seed, rx) {
    p.add(g, "rect", { "class": "pp-m-sky", x: n1(x), y: n1(y), width: n1(w), height: n1(h), rx: rx == null ? 14 : rx });
    var r = rng(SEED + seed);
    for (var i = 0; i < n; i++) {
      var sx = x + 6 + r() * (w - 12), sy = y + 6 + r() * (h - 12);
      var big = r() < 0.12;
      p.add(g, "circle", { "class": "pp-m-star", cx: n1(sx), cy: n1(sy), r: n1(big ? 2.1 : 0.7 + r() * 1.0), opacity: n1(0.5 + r() * 0.5) });
    }
    for (var k = 0; k < Math.max(2, Math.round(n / 14)); k++) {
      var gx = x + 16 + r() * (w - 32), gy = y + 12 + r() * (h - 24), a = Math.round(r() * 180);
      var gg = p.add(g, "g", { transform: "translate(" + n1(gx) + " " + n1(gy) + ") rotate(" + a + ")" });
      p.add(gg, "ellipse", { "class": "pp-m-galaxy", cx: 0, cy: 0, rx: 8, ry: 3 });
      p.add(gg, "ellipse", { "class": "pp-m-star", cx: 0, cy: 0, rx: 2.4, ry: 1.4 });
    }
  }
  // 陰影の塗り（明るさ b: 0〜1）。color-mix を知らない古いブラウザでは、クラスの塗りに戻る。
  function shadeStyle(b) {
    var pc = Math.round(clamp(b, 0, 1) * 100);
    return "fill:color-mix(in srgb, var(--pp-m-lit) " + pc + "%, var(--pp-m-shd))";
  }
  // 円盤の近似で、ラベルが図形を避けるための矩形を足す。
  function avoidDisk(p, cx, cy, r) {
    p.avoid(cx - r * 0.42, cy - r, cx + r * 0.42, cy + r);
    p.avoid(cx - r * 0.82, cy - r * 0.6, cx + r * 0.82, cy + r * 0.6);
    p.avoid(cx - r, cy - r * 0.3, cx + r, cy + r * 0.3);
  }
  // 引き出し線（実線の細い線と根元の点）。キーは部品と同じ（縁取りは掛けない）。
  function leader(p, key, x1, y1, x2, y2) {
    var g = p.part(key, "neutral", "pp-hbo pp-leaders");
    p.add(g, "line", { "class": "pp-m-callline", x1: n1(x1), y1: n1(y1), x2: n1(x2), y2: n1(y2) });
    p.add(g, "circle", { "class": "pp-m-calldot", cx: n1(x1), cy: n1(y1), r: 4.5 });
    return g;
  }
  // 縦の列にラベルを積む（引き出し線の根元の高さに寄せ、重ならないよう上下へ押す）。
  // items: {text, sub, key, role, at:[x, y]}。side = "l"（列の右端 x にそろえる）| "r"（列の左端 x）。
  function stackColumn(p, items, side, x, w, top, bottom, fs) {
    if (!items.length) return;
    items.sort(function (a, b) { return a.at[1] - b.at[1]; });
    var gap = 18, hs = [], ys = [];
    for (var i = 0; i < items.length; i++) {
      // 文節で折る・行をそろえる（balance）ぶん、実際の行は見積もりより増えやすい。狭めの幅で見積もる。
      var e = p.estimate(items[i].text, fs, w * 0.82);
      var hh = e.h;
      if (items[i].sub) hh += p.estimate(items[i].sub, fs * 0.76, w * 0.82).h + 4;
      hs.push(hh);
      var y = items[i].at[1] - hh / 2;
      if (i > 0) y = Math.max(y, ys[i - 1] + hs[i - 1] + gap);
      ys.push(Math.max(top, y));
    }
    var over = ys[ys.length - 1] + hs[hs.length - 1] - bottom;
    if (over > 0) {
      ys[ys.length - 1] -= over;
      for (var j = ys.length - 2; j >= 0; j--) ys[j] = Math.min(ys[j], ys[j + 1] - hs[j] - gap);
    }
    for (var k = 0; k < items.length; k++) {
      var it = items[k];
      var res = p.label(it.text, x, ys[k], { key: it.key, role: it.role, ax: side === "l" ? "r" : "l", ay: "t", fs: fs, w: w, cls: "pp-lbl-strong", sub: it.sub || "" });
      if (!res) continue;
      var bx = side === "l" ? res.box.x2 + 4 : res.box.x1 - 4;
      var by = clamp(it.at[1], ys[k] + 10, ys[k] + Math.max(12, hs[k] - 10));
      if (it.at[1] >= ys[k] && it.at[1] <= ys[k] + hs[k]) by = it.at[1];
      leader(p, it.key, it.at[0], it.at[1], bx, by);
    }
  }
  // 先細りの線（根元 w1・先 w2）。
  function taper(p, g, x1, y1, x2, y2, w1, w2, cls) {
    var L = Math.sqrt((x2 - x1) * (x2 - x1) + (y2 - y1) * (y2 - y1)) || 1;
    var px = -(y2 - y1) / L, py = (x2 - x1) / L;
    return p.add(g, "polygon", { "class": cls, points: ptsAttr([[x1 + px * w1 / 2, y1 + py * w1 / 2], [x2 + px * w2 / 2, y2 + py * w2 / 2], [x2 - px * w2 / 2, y2 - py * w2 / 2], [x1 - px * w1 / 2, y1 - py * w1 / 2]]) });
  }
  // 矢じりのついた折れ線（点列）。
  function polyArrow(p, g, list, o) {
    o = o || {};
    if (list.length < 2) return;
    var a = list[list.length - 1], b = list[list.length - 2];
    var ang = Math.atan2(a[1] - b[1], a[0] - b[0]);
    var hs = o.head || 14;
    var trimmed = list.slice(0, list.length - 1);
    trimmed.push([a[0] - Math.cos(ang) * hs * 0.75, a[1] - Math.sin(ang) * hs * 0.75]);
    var attrs = { "class": (o.cls || "pp-sk") + " pp-nofill", d: smoothD(trimmed), "stroke-width": o.w || 3 };
    if (o.dash) attrs["stroke-dasharray"] = o.dash;
    p.add(g, "path", attrs);
    p.head(g, a[0], a[1], ang, hs, o.headCls || "pp-fk");
    if (o.both) {
      var c = list[0], d = list[1];
      p.head(g, c[0], c[1], Math.atan2(c[1] - d[1], c[0] - d[0]), hs, o.headCls || "pp-fk");
    }
  }

  // ===========================================================================
  // 10. particle_decay: 中に構成要素をもつ親の粒子が、いくつかの粒子に変わる
  // ===========================================================================

  var DECAY_KINDS = ["track", "composite", "invisible"];

  function renderParticleDecay(spec, plate) {
    var chs = arr(spec.channels);
    need(chs.length >= 1);
    var nc = Math.min(2, chs.length);
    var cmp = trim(spec.compare_label);
    var PX = 168, PR = 74, VX = 418;
    var p0 = newPic(100, "particle_decay");
    // 構成要素の名前が長いときは、球の左に名前の列を置き、小球ごとに引き出し線を引く（どの小球がどれか分かる）。
    // その列のぶん、親の球と変化の点を右へずらす。
    var longParts = false;
    for (var lc = 0; lc < nc; lc++) {
      var lp = isObj(chs[lc]) && isObj(chs[lc].parent) ? arr(chs[lc].parent.parts) : [];
      for (var lq = 0; lq < lp.length && lq < 3; lq++) if (textUnits(trim(lp[lq])) > 2.6) longParts = true;
    }
    if (longParts) { PX = 292; PR = 72; VX = 500; }
    var rows = [];
    var total = 18;
    for (var c = 0; c < nc; c++) {
      var ch = chs[c];
      need(isObj(ch) && isObj(ch.parent));
      var prods = arr(ch.products).slice(0, 4);
      need(prods.length >= 2);
      var parts = [];
      var rawParts = arr(ch.parent.parts);
      for (var q = 0; q < rawParts.length && parts.length < 3; q++) if (trim(rawParts[q])) parts.push(trim(rawParts[q]));
      var shortParts = true;
      for (var q2 = 0; q2 < parts.length; q2++) if (textUnits(parts[q2]) > 2.6) shortParts = false;
      var sub = "";
      var labH = p0.estimate(ch.parent.label, 20, 300).h;
      var n = prods.length;
      var sp = n === 2 ? 150 : n === 3 ? 112 : 92;
      var spreadHalf = (n - 1) / 2 * sp;
      var up = Math.max(PR + 26, spreadHalf + 34);
      var down = Math.max(PR + 14 + labH + 6, spreadHalf + 40);
      rows.push({ ch: ch, prods: prods, parts: parts, shortParts: shortParts, sub: sub, sp: sp, up: up, down: down });
      total += up + down;
    }
    // 舞台（16:9）の「wide」: 2 通りを左右に並べる（構成要素の名前が長いときは名前の列の幅が取れないので上下のまま）。
    if (isObj(plate) && plate._pp_layout === "wide") return renderDecayWide(rows, cmp, plate, longParts, p0);
    var GAP = nc > 1 ? (cmp ? 86 : 40) : 0;
    var h = Math.ceil(total + GAP + 12);
    var p = newPic(h, "particle_decay");
    mx(p);
    var y = 18;
    var centers = [];
    for (var r = 0; r < rows.length; r++) {
      var row = rows[r];
      var cy = y + row.up;
      centers.push(cy);
      drawDecayChannel(p, row, r, cy, PX, PR, VX);
      y = cy + row.down + GAP;
    }
    if (nc > 1) {
      var midY = (centers[0] + rows[0].down + centers[1] - rows[1].up) / 2;
      var cg = cmp ? p.part("compare", "neutral", "pp-m-compare") : p.add(p.svg, "g", { "class": "pp-m-compare" });
      p.add(cg, "line", { "class": "pp-m-divider", x1: 70, y1: n1(midY), x2: 980, y2: n1(midY) });
      var cmx = PX > 200 ? 16 : 34;
      p.arrow(cg, cmx, centers[0] + 10, cmx, centers[1] - 10, { w: 3, head: 13, both: true, cls: "pp-m-cmp-arrow", headCls: "pp-m-cmp-head" });
      if (cmp) p.label(cmp, 520, midY, { key: "compare", fs: 19, w: 560, cls: "pp-lbl-boxed pp-lbl-strong" });
    }
    return p.finish(plate);
  }

  // 横並びの舞台: 長い構成要素名を球の下（親の名前の下）に 1 行ずつ並べ、小球から折れ線の引き出し線を引く。
  // 上の小球ほど外側の通り道を通って下の行へ（引き出し線どうしが交わらない）。
  function partsBelow(p, parts, pos, pr0, pkey, prole, PX, PR, cy, G) {
    var top = cy + PR + 12 + G.parentH + 8;
    var n = pos.length, lx = PX - PR + 10;
    for (var k = 0; k < n; k++) {
      var row = n - 1 - k;
      var ly = top + row * 30 + 13;
      var lane = PX - PR - 8 - k * 9;
      var g = p.part(pkey, "neutral", "pp-hbo pp-leaders");
      p.add(g, "polyline", { "class": "pp-m-callline pp-nofill", points: ptsAttr([[pos[k][0] - pr0 * 0.6, pos[k][1]], [lane, pos[k][1]], [lane, ly], [lx - 6, ly]]) });
      p.add(g, "circle", { "class": "pp-m-calldot", cx: n1(pos[k][0] - pr0 * 0.6), cy: n1(pos[k][1]), r: 4 });
      p.label(parts[k], lx, ly, { key: pkey, role: prole, ax: "l", ay: "m", fs: 19, w: G.partsW || 220, cls: "pp-lbl-strong pp-lbl-nowrap" });
    }
  }

  // 舞台（16:9）の「wide」。2 通りは左右に並べ、1 通りは横長の枠を使い切る（親を大きく、生成物を広い扇に）。
  // 構成要素の名前が長いときは、名前を球の左ではなく球の下に引き出す（partsBelow）ので、いつでも左右に並べられる。
  function renderDecayWide(rows, cmp, plate, longParts, p0) {
    var two = rows.length === 2;
    var geo = [];
    for (var c = 0; c < rows.length; c++) {
      var ox = c * 500;
      var G = two
        ? { PX: ox + (longParts ? 100 : 70), PR: 54, VX: ox + (longParts ? 240 : 214), reach: longParts ? 106 : 118, right: ox + 496, parentW: longParts ? 190 : 150, viaW: 160, partsW: 200 }
        : { PX: 210, PR: 96, VX: 470, reach: 330, right: 985, parentW: 320, viaW: 240, partsW: 260 };
      G.partsBelow = longParts;
      // 文節で折る・行をそろえると見積もりより行が増えやすいので、狭めの幅で見積もって余白を足す。
      G.parentH = p0.estimate(rows[c].ch.parent.label, 20, G.parentW * 0.7).h + 8;
      if (!two) rows[c].sp = rows[c].sp * 1.3;
      var n = rows[c].prods.length, spreadHalf = (n - 1) / 2 * rows[c].sp;
      var partsH = longParts ? rows[c].parts.length * 30 + 12 : 0;
      G.up = Math.max(G.PR + 30, spreadHalf + 34);
      G.down = Math.max(G.PR + 14 + G.parentH + partsH + 6, spreadHalf + 40);
      geo.push(G);
    }
    var up = 0, down = 0;
    for (var r = 0; r < geo.length; r++) { up = Math.max(up, geo[r].up); down = Math.max(down, geo[r].down); }
    var h = Math.ceil(18 + up + down + (two && cmp ? 64 : 16));
    var p = newPic(h, "particle_decay");
    mx(p);
    var cy = 18 + up;
    for (var c2 = 0; c2 < rows.length; c2++) {
      var g2 = geo[c2];
      drawDecayChannel(p, rows[c2], c2, cy, g2.PX, g2.PR, g2.VX, g2);
    }
    if (two) {
      var cg = cmp ? p.part("compare", "neutral", "pp-m-compare") : p.add(p.svg, "g", { "class": "pp-m-compare" });
      p.add(cg, "line", { "class": "pp-m-divider", x1: 500, y1: 14, x2: 500, y2: n1(cy + down) });
      if (cmp) {
        var yb = h - 30;
        p.arrow(cg, 150, yb, 850, yb, { w: 3, head: 13, both: true, cls: "pp-m-cmp-arrow", headCls: "pp-m-cmp-head" });
        p.label(cmp, 500, yb, { key: "compare", fs: 19, w: 560, cls: "pp-lbl-boxed pp-lbl-strong" });
      }
    }
    return p.finish(plate);
  }

  function drawDecayChannel(p, row, c, cy, PX, PR, VX, G) {
    G = G || { reach: 268, right: 985, parentW: 300 };
    var ch = row.ch, par = ch.parent;
    var base = "channels/" + c;
    var prole = roleOf(par.role);
    // 仲立ち（波線）か、ただの変化の矢印。
    var via = trim(ch.via_label);
    var ax0 = PX + PR + 10, ax1 = VX - 20;
    if (via) {
      var vg = p.part(base + "/via", "neutral", "pp-m-via");
      p.add(vg, "path", { "class": "pp-sk pp-nofill pp-m-wave", d: waveD(ax0, cy, ax1 - 6, cy, 9, 4.5) });
      p.head(vg, ax1 + 4, cy, 0, 14, "pp-fk");
      p.avoid(ax0, cy - 14, ax1, cy + 14);
      p.label(via, (ax0 + ax1) / 2, cy - 20, { key: base + "/via", ay: "b", fs: 19, w: G.viaW || 230, cls: "pp-lbl-strong" });
    } else {
      var ag = p.add(p.svg, "g", { "class": "pp-m-change" });
      p.arrow(ag, ax0, cy, ax1, cy, { w: 5, head: 18, cls: "pp-flow", headCls: "pp-flow-head" });
    }
    // 変わる点（小さな閃光）。
    var bg = p.add(p.svg, "g", { "class": "pp-m-vertex" });
    p.add(bg, "circle", { "class": "pp-m-ov", cx: VX, cy: n1(cy), r: 30, fill: glowOf(p, "neutral") });
    var star = [];
    for (var s = 0; s < 16; s++) {
      var rr = s % 2 ? 6 : 15, aa = s * PI / 8 + 0.2;
      star.push([VX + Math.cos(aa) * rr, cy + Math.sin(aa) * rr]);
    }
    p.add(bg, "polygon", { "class": "pp-m-burst", points: ptsAttr(star) });
    // 生成物（放射状に飛び出す）。
    var n = row.prods.length;
    var fs = 19;
    for (var i = 0; i < n; i++) {
      var pr = row.prods[i];
      need(isObj(pr));
      var kind = DECAY_KINDS.indexOf(pr.kind) >= 0 ? pr.kind : "track";
      var dy = (i - (n - 1) / 2) * row.sp;
      var tx = VX + G.reach - Math.abs(dy) * 0.32 * G.reach / 268, ty = cy + dy;
      var ang = Math.atan2(ty - cy, tx - VX);
      var ca = Math.cos(ang), sa = Math.sin(ang);
      var key = base + "/products/" + i;
      var g = p.part(key, pr.role, "pp-m-prod pp-m-" + kind);
      var sx = VX + ca * 20, sy = cy + sa * 20;
      var tr;
      if (kind === "composite") {
        tr = 30;
        taper(p, g, sx, sy, tx - ca * (tr + 2), ty - sa * (tr + 2), 1.4, 5.5, "pp-fk pp-m-taper");
        p.add(g, "circle", { "class": "pp-m-ov", cx: n1(tx), cy: n1(ty), r: tr + 12, fill: glowOf(p, pr.role) });
        p.add(g, "circle", { "class": "pp-fkb", cx: n1(tx), cy: n1(ty), r: tr });
        p.add(g, "circle", { "class": "pp-m-ov", cx: n1(tx), cy: n1(ty), r: tr, fill: mx(p).sh, opacity: 0.6 });
        var ia = 0.6;
        var p1 = [tx + Math.cos(ia) * 12, ty + Math.sin(ia) * 12], p2 = [tx - Math.cos(ia) * 12, ty - Math.sin(ia) * 12];
        p.add(g, "path", { "class": "pp-m-spring", d: waveD(p1[0], p1[1], p2[0], p2[1], 3.5, 2.5) });
        ball(p, g, p1[0], p1[1], 8.5, "pp-fk");
        ball(p, g, p2[0], p2[1], 8.5, "pp-fk");
        p.add(g, "circle", { "class": "pp-sk pp-nofill", "stroke-width": 3, cx: n1(tx), cy: n1(ty), r: tr });
        glint(p, g, tx, ty, tr, 3);
      } else if (kind === "invisible") {
        tr = 12;
        p.add(g, "line", { "class": "pp-sk pp-m-invis", x1: n1(sx), y1: n1(sy), x2: n1(tx - ca * (tr + 6)), y2: n1(ty - sa * (tr + 6)) });
        p.head(g, tx - ca * (tr + 2), ty - sa * (tr + 2), ang, 13, "pp-fk pp-m-invis-head");
        p.add(g, "circle", { "class": "pp-sk pp-nofill pp-m-invis-ring", cx: n1(tx + ca * 4), cy: n1(ty + sa * 4), r: tr });
        tr += 4;
      } else {
        tr = 11;
        // 飛跡: 根元が細く、玉へ向かって太る（走っている向きが分かる）。
        taper(p, g, sx, sy, tx - ca * tr * 0.6, ty - sa * tr * 0.6, 1.4, 7, "pp-fk pp-m-taper");
        p.add(g, "circle", { "class": "pp-m-ov", cx: n1(tx), cy: n1(ty), r: 22, fill: glowOf(p, pr.role) });
        ball(p, g, tx, ty, tr, "pp-fk");
      }
      p.avoid(VX, Math.min(cy, ty) - 8, tx + tr, Math.max(cy, ty) + 8);
      var lx = tx + tr + 14;
      p.label(pr.label, lx, ty, { key: key, role: pr.role, ax: "l", fs: fs, w: Math.max(100, G.right - lx), cls: "pp-lbl-strong" });
    }
    // 親の粒子: 中に構成要素の小球（名前付き）。構成要素が無ければ中まで詰まった球。
    var pkey = base + "/parent";
    var pg = p.part(pkey, prole, "pp-m-parent");
    p.add(pg, "circle", { "class": "pp-m-ov", cx: PX, cy: n1(cy), r: PR + 28, fill: glowOf(p, prole) });
    var parts = row.parts;
    if (!parts.length) {
      ball(p, pg, PX, cy, PR, "pp-fk");
      glint(p, pg, PX, cy, PR, 6);
    } else {
      p.add(pg, "circle", { "class": "pp-fkb", cx: PX, cy: n1(cy), r: PR });
      p.add(pg, "circle", { "class": "pp-m-ov", cx: PX, cy: n1(cy), r: PR, fill: mx(p).sh, opacity: 0.7 });
      var pos = [];
      var ks = PR / 74;
      var pr0 = parts.length === 1 ? 30 : parts.length === 2 ? 25 : 22;
      if (!row.shortParts) {
        // 名前を左から引き出すので、小球は上下に並べる（引き出し線が他の小球を横切らない）。
        pr0 = parts.length === 3 ? 19 : 23;
        if (parts.length === 1) pos = [[PX - 8, cy]];
        else if (parts.length === 2) pos = [[PX - 10, cy - 26], [PX + 6, cy + 26]];
        else pos = [[PX - 2, cy - 42], [PX - 18, cy], [PX - 2, cy + 42]];
      } else if (parts.length === 1) pos = [[PX, cy]];
      else if (parts.length === 2) pos = [[PX - 26, cy + 4], [PX + 26, cy - 4]];
      else pos = [[PX, cy - 28], [PX - 28, cy + 18], [PX + 28, cy + 18]];
      // 球の大きさに合わせて小球の配置と大きさを伸縮する（舞台の大きな親・横並びの小さな親）。
      for (var ps = 0; ps < pos.length; ps++) pos[ps] = [PX + (pos[ps][0] - PX) * ks, cy + (pos[ps][1] - cy) * ks];
      pr0 *= Math.min(1.25, ks);
      // 構成要素どうしを結ぶ波線（結びつき）。
      for (var a = 0; a < pos.length; a++) {
        for (var b = a + 1; b < pos.length; b++) {
          p.add(pg, "path", { "class": "pp-m-spring", d: waveD(pos[a][0], pos[a][1], pos[b][0], pos[b][1], 4, 3) });
        }
      }
      for (var k = 0; k < pos.length; k++) {
        ball(p, pg, pos[k][0], pos[k][1], pr0, "pp-fk");
        if (row.shortParts) {
          p.label(parts[k], pos[k][0], pos[k][1] + 1, { key: pkey, role: prole, fs: 19, w: 60, cls: "pp-m-inlbl", noBox: true });
        }
      }
      p.add(pg, "circle", { "class": "pp-m-ov", cx: PX, cy: n1(cy), r: PR, fill: mx(p).hl, opacity: 0.55 });
      p.add(pg, "circle", { "class": "pp-sk pp-nofill", "stroke-width": 3.5, cx: PX, cy: n1(cy), r: PR });
      glint(p, pg, PX, cy, PR, 5);
      if (!row.shortParts && G.partsBelow) {
        partsBelow(p, parts, pos, pr0, pkey, prole, PX, PR, cy, G);
      } else if (!row.shortParts) {
        var named = [];
        for (var k2 = 0; k2 < pos.length; k2++) {
          named.push({ text: parts[k2], key: pkey, role: prole, at: [pos[k2][0] - pr0 * 0.55, pos[k2][1]] });
        }
        stackColumn(p, named, "l", PX - PR - 22, PX - PR - 34, cy - PR - 10, cy + PR + 10, 19);
      }
    }
    p.avoid(PX - PR - 6, cy - PR - 6, PX + PR + 6, cy + PR + 6);
    p.label(par.label, PX, cy + PR + 12, { key: pkey, role: prole, ay: "t", fs: 20, w: G.parentW, cls: "pp-lbl-strong", sub: row.sub });
  }

  // ===========================================================================
  // 11. collision_event: 輪切りの検出器の中心で衝突が起き、粒子の跡が放射状に出る
  // ===========================================================================

  var TRACK_KINDS = ["straight", "curved", "jet", "shower", "invisible"];
  // 層の帯（内 → 外）。半径は R に対する割合。
  var CE_BANDS = [[0.085, 0.44], [0.48, 0.775], [0.81, 1.0]];
  var CE_TRACKER = [0.13, 0.19, 0.26, 0.335, 0.41];

  function renderCollisionEvent(spec, plate) {
    var tracks = arr(spec.tracks).slice(0, 5);
    need(tracks.length >= 2);
    var layers = arr(spec.layers).slice(0, 3);
    var h = 620;
    var p = newPic(h, "collision_event");
    var M = mx(p);
    var R = 236, cx = 452, cy = 334;
    var DX = 46, DY = -36;
    // ---- 検出器の胴（奥へ伸びる円筒の側面） ----
    var body = p.add(p.svg, "g", { "class": "pp-m-can" });
    var dl = Math.sqrt(DX * DX + DY * DY), nx = -DY / dl, ny = DX / dl;
    p.add(body, "circle", { "class": "pp-m-metal2", cx: cx + DX, cy: cy + DY, r: R });
    p.add(body, "polygon", { "class": "pp-m-metal2", points: ptsAttr([[cx + nx * R, cy + ny * R], [cx + DX + nx * R, cy + DY + ny * R], [cx + DX - nx * R, cy + DY - ny * R], [cx - nx * R, cy - ny * R]]) });
    p.add(body, "circle", { "class": "pp-m-ov", cx: cx + DX, cy: cy + DY, r: R, fill: M.sh });
    for (var rb = 1; rb <= 2; rb++) {
      var t = rb / 3;
      p.add(body, "circle", { "class": "pp-m-rib", cx: n1(cx + DX * t), cy: n1(cy + DY * t), r: R });
    }
    p.add(body, "circle", { "class": "pp-m-edge", cx: cx + DX, cy: cy + DY, r: R });
    // 奥へ抜けるビームの管。
    p.add(body, "line", { "class": "pp-m-pipe", x1: cx, y1: cy, x2: cx + DX * 2.6, y2: cy + DY * 2.6 });
    // ---- 正面（切り口）: 内から外へ層の帯 ----
    var face = p.add(p.svg, "g", { "class": "pp-m-face-g" });
    p.add(face, "circle", { "class": "pp-m-metal", cx: cx, cy: cy, r: R });
    var bandGroups = [];
    for (var bi = 0; bi < 3; bi++) {
      var lay = bi < layers.length && isObj(layers[bi]) ? layers[bi] : null;
      var bg = lay ? p.part("layers/" + bi, "neutral", "pp-m-layer") : p.add(face, "g", { "class": "pp-m-layer" });
      if (lay) face.appendChild(bg);
      bandGroups.push(bg);
      var r0 = CE_BANDS[bi][0] * R, r1 = CE_BANDS[bi][1] * R;
      p.add(bg, "path", { "class": "pp-m-band" + bi, "fill-rule": "evenodd", d: annulusD(cx, cy, r0, r1, 0, 2 * PI) });
      if (bi === 0) {
        for (var tl = 0; tl < CE_TRACKER.length; tl++) {
          p.add(bg, "circle", { "class": "pp-m-trk-layer", cx: cx, cy: cy, r: n1(CE_TRACKER[tl] * R) });
        }
      } else if (bi === 1) {
        var rm = (r0 + r1) * 0.47;
        p.add(bg, "circle", { "class": "pp-m-cell", cx: cx, cy: cy, r: n1(rm) });
        for (var cl = 0; cl < 48; cl++) {
          var ca = cl * PI / 24;
          p.add(bg, "line", { "class": "pp-m-cell", x1: n1(cx + Math.cos(ca) * r0), y1: n1(cy + Math.sin(ca) * r0), x2: n1(cx + Math.cos(ca) * r1), y2: n1(cy + Math.sin(ca) * r1) });
        }
      } else {
        for (var mc = 0; mc < 12; mc++) {
          var m0 = mc * PI / 6 + 0.035, m1 = (mc + 1) * PI / 6 - 0.035;
          p.add(bg, "path", { "class": "pp-m-chamber", d: annulusD(cx, cy, r0 + 4, r1 - 4, m0, m1) });
          p.add(bg, "path", { "class": "pp-m-cell", d: annulusD(cx, cy, (r0 + r1) / 2, (r0 + r1) / 2 + 0.01, m0, m1) });
        }
      }
    }
    // 磁石のコイル（飛跡検出器とカロリメータの間の金属の輪）。
    p.add(face, "circle", { "class": "pp-m-coil", cx: cx, cy: cy, r: n1(0.462 * R) });
    p.add(face, "circle", { "class": "pp-m-coil-hi", cx: cx - 1.5, cy: cy - 1.5, r: n1(0.462 * R) });
    // 帯の境目の段差（内側の縁は明るく、外側の縁は暗く — 切り口に厚みがあるように見せる）。
    for (var bv = 0; bv < 3; bv++) {
      p.add(face, "circle", { "class": "pp-m-bevel-lo", cx: cx + 1.2, cy: cy + 1.2, r: n1(CE_BANDS[bv][1] * R - 1) });
      p.add(face, "circle", { "class": "pp-m-bevel-hi", cx: cx + 1.2, cy: cy + 1.2, r: n1(CE_BANDS[bv][0] * R + 1) });
    }
    p.add(face, "circle", { "class": "pp-m-ov", cx: cx, cy: cy, r: R, fill: M.topLit, opacity: 0.6 });
    p.add(face, "circle", { "class": "pp-m-edge pp-m-edge-strong", cx: cx, cy: cy, r: R });
    p.add(face, "circle", { "class": "pp-m-pipe-end", cx: cx, cy: cy, r: 8 });
    avoidDisk(p, cx, cy, R + 6);
    p.avoid(cx, cy - R + DY - 6, cx + R + DX + 4, cy + R * 0.5);
    // ---- 粒子の跡 ----
    var vis = [], invis = [];
    for (var i = 0; i < tracks.length; i++) {
      need(isObj(tracks[i]));
      if (tracks[i].kind === "invisible") invis.push(i); else vis.push(i);
    }
    var A0 = -0.42; // 見える跡の中心の向き（右上）
    var spread = vis.length > 1 ? Math.min(4.4, 1.15 * (vis.length - 1) + 0.6) : 0;
    var angles = {};
    for (var v = 0; v < vis.length; v++) {
      angles[vis[v]] = vis.length > 1 ? A0 - spread / 2 + spread * v / (vis.length - 1) : A0;
    }
    for (var w = 0; w < invis.length; w++) angles[invis[w]] = A0 + PI + (w - (invis.length - 1) / 2) * 0.32;
    var r0c = CE_BANDS[1][0] * R, r1c = CE_BANDS[1][1] * R, rmc = (r0c + r1c) * 0.47;
    var ends = [];
    var rand = rng(SEED + 7);
    for (var j = 0; j < tracks.length; j++) {
      var tk = tracks[j];
      var kind = TRACK_KINDS.indexOf(tk.kind) >= 0 ? tk.kind : "straight";
      var a = angles[j];
      var key = "tracks/" + j;
      var g = p.part(key, tk.role, "pp-m-track pp-m-" + kind);
      var ux = Math.cos(a), uy = Math.sin(a);
      var end;
      if (kind === "straight") {
        var rEnd = R + 22;
        p.add(g, "line", { "class": "pp-sk pp-m-trk", x1: n1(cx + ux * 10), y1: n1(cy + uy * 10), x2: n1(cx + ux * rEnd), y2: n1(cy + uy * rEnd) });
        p.head(g, cx + ux * (rEnd + 12), cy + uy * (rEnd + 12), a, 15, "pp-fk");
        trackerHits(p, g, cx, cy, R, function (rr) { return [cx + ux * rr, cy + uy * rr]; });
        var mr = [0.86 * R, 0.95 * R];
        for (var mh = 0; mh < 2; mh++) {
          p.add(g, "rect", { "class": "pp-fk", x: n1(cx + ux * mr[mh] - 5), y: n1(cy + uy * mr[mh] - 5), width: 10, height: 10, transform: "rotate(" + n1(a * 180 / PI) + " " + n1(cx + ux * mr[mh]) + " " + n1(cy + uy * mr[mh]) + ")" });
        }
        end = [cx + ux * (rEnd + 12), cy + uy * (rEnd + 12)];
      } else if (kind === "curved") {
        var sgn = j % 2 ? 1 : -1;
        var Rc = 0.78 * R;
        var curve = [];
        var last = null;
        for (var sI = 0; sI <= 60; sI++) {
          var sl = sI * 0.012 * R;
          var th = sl / Rc;
          var px = cx + Rc * (Math.sin(th) * ux + sgn * (1 - Math.cos(th)) * (-uy));
          var py = cy + Rc * (Math.sin(th) * uy + sgn * (1 - Math.cos(th)) * ux);
          var dist = Math.sqrt((px - cx) * (px - cx) + (py - cy) * (py - cy));
          if (dist > r0c + 2) break;
          curve.push([px, py]);
          last = [px, py];
        }
        p.add(g, "path", { "class": "pp-sk pp-nofill pp-m-trk", d: smoothD(curve) });
        trackerHits(p, g, cx, cy, R, function (rr) {
          for (var q = 1; q < curve.length; q++) {
            var d1 = Math.sqrt(Math.pow(curve[q][0] - cx, 2) + Math.pow(curve[q][1] - cy, 2));
            if (d1 >= rr) return curve[q];
          }
          return null;
        });
        var ea = Math.atan2(last[1] - cy, last[0] - cx);
        deposit(p, g, cx, cy, r0c, rmc, ea, 0.07);
        end = [cx + Math.cos(ea) * (r0c + 14), cy + Math.sin(ea) * (r0c + 14)];
      } else if (kind === "jet") {
        var jl = r1c - 6, jw = 0.2;
        p.add(g, "path", { "class": "pp-fk pp-m-cone", d: "M" + cx + " " + cy + " L" + n1(cx + Math.cos(a - jw) * jl) + " " + n1(cy + Math.sin(a - jw) * jl) + " A" + n1(jl) + " " + n1(jl) + " 0 0 1 " + n1(cx + Math.cos(a + jw) * jl) + " " + n1(cy + Math.sin(a + jw) * jl) + " Z" });
        for (var jt = 0; jt < 9; jt++) {
          var aj = a + (rand() - 0.5) * jw * 1.6, lj = r0c * (0.82 + rand() * 0.2);
          var bend = (rand() - 0.5) * 0.25;
          var mxp = cx + Math.cos(aj) * lj * 0.5 - Math.sin(aj) * lj * bend * 0.4, myp = cy + Math.sin(aj) * lj * 0.5 + Math.cos(aj) * lj * bend * 0.4;
          p.add(g, "path", { "class": "pp-sk pp-nofill pp-m-jettrk", d: "M" + cx + " " + cy + " Q" + n1(mxp) + " " + n1(myp) + " " + n1(cx + Math.cos(aj) * lj) + " " + n1(cy + Math.sin(aj) * lj) });
        }
        deposit(p, g, cx, cy, r0c, r1c, a, 0.16);
        end = [cx + Math.cos(a) * (r1c - 10), cy + Math.sin(a) * (r1c - 10)];
      } else if (kind === "shower") {
        // 光子は飛跡を残さない（細い点線）→ カロリメータの中で枝分かれして止まる。
        var rs = r0c + 2;
        p.add(g, "line", { "class": "pp-sk pp-m-trk pp-m-dashtrk", x1: n1(cx + ux * 10), y1: n1(cy + uy * 10), x2: n1(cx + ux * rs), y2: n1(cy + uy * rs) });
        deposit(p, g, cx, cy, r0c, r1c - 6, a, 0.13);
        showerTree(p, g, cx + ux * rs, cy + uy * rs, a, 15, 0, rng(SEED + 31 + j), cx, cy, r1c - 4);
        end = [cx + ux * (rmc + 10), cy + uy * (rmc + 10)];
      } else {
        var ri = R + 54;
        p.add(g, "line", { "class": "pp-sk pp-m-invis", x1: n1(cx + ux * 14), y1: n1(cy + uy * 14), x2: n1(cx + ux * (ri - 12)), y2: n1(cy + uy * (ri - 12)) });
        p.head(g, cx + ux * ri, cy + uy * ri, a, 17, "pp-fk pp-m-invis-head");
        end = [cx + ux * ri, cy + uy * ri];
      }
      ends.push({ i: j, a: a, end: end, key: key, role: tk.role, label: tk.label, kind: kind });
    }
    // ---- 少し離れた点で崩れた粒子（V 字） ----
    var disp = null;
    if (spec.displaced) {
      var ad = vis.length > 1 ? (angles[vis[0]] + angles[vis[1]]) / 2 : A0 + 0.6;
      var dr = 0.2 * R;
      var dxp = cx + Math.cos(ad) * dr, dyp = cy + Math.sin(ad) * dr;
      var dg = p.part("displaced", "neutral", "pp-m-displaced");
      p.add(dg, "line", { "class": "pp-m-flight", x1: cx, y1: cy, x2: n1(dxp), y2: n1(dyp) });
      for (var vv = -1; vv <= 1; vv += 2) {
        var av = ad + vv * 0.26, lv = 0.34 * R;
        p.add(dg, "line", { "class": "pp-m-vtrk", x1: n1(dxp), y1: n1(dyp), x2: n1(dxp + Math.cos(av) * lv), y2: n1(dyp + Math.sin(av) * lv) });
      }
      p.add(dg, "circle", { "class": "pp-m-vdot", cx: n1(dxp), cy: n1(dyp), r: 6.5 });
      disp = [dxp, dyp, ad];
    }
    // ---- 衝突点 ----
    var cg = p.part("center", "neutral", "pp-m-center");
    p.add(cg, "circle", { "class": "pp-m-ov", cx: cx, cy: cy, r: 34, fill: glowOf(p, "neutral") });
    var star = [];
    for (var s = 0; s < 16; s++) {
      var rr2 = s % 2 ? 5.5 : 15, aa = s * PI / 8;
      star.push([cx + Math.cos(aa) * rr2, cy + Math.sin(aa) * rr2]);
    }
    p.add(cg, "polygon", { "class": "pp-m-burst", points: ptsAttr(star) });
    // ---- ラベル: 層は左の列、跡は外側の端、衝突点と V 字は空いた所 ----
    var colItems = [];
    for (var li = 0; li < Math.min(3, layers.length); li++) {
      var L = layers[li];
      if (!isObj(L) || !trim(L.label)) continue;
      var lr = (CE_BANDS[li][0] + CE_BANDS[li][1]) / 2 * R;
      var la = PI + 0.5 - li * 0.5;
      colItems.push({ text: L.label, key: "layers/" + li, at: [cx + Math.cos(la) * lr, cy + Math.sin(la) * lr] });
    }
    stackColumn(p, colItems, "l", 196, 182, 30, h - 140, 19);
    for (var e = 0; e < ends.length; e++) {
      var en = ends[e];
      var oa = en.a;
      var base = en.kind === "invisible" ? R + 70 : en.kind === "straight" ? R + 46 : R + 24;
      var cands = [];
      var offs = [0, 0.16, -0.16, 0.32, -0.32, 0.5, -0.5];
      for (var oi = 0; oi < offs.length; oi++) {
        var aa2 = oa + offs[oi];
        var lx = cx + Math.cos(aa2) * base, ly = cy + Math.sin(aa2) * base;
        var cs = Math.cos(aa2), sn = Math.sin(aa2);
        cands.push([lx, ly, cs > 0.35 ? "l" : cs < -0.35 ? "r" : "c", sn > 0.5 ? "t" : sn < -0.5 ? "b" : "m"]);
      }
      p.place(en.label, cands, { key: en.key, role: en.role, fs: 19, w: 230, cls: "pp-lbl-strong", from: en.end, leader: en.kind !== "straight" && en.kind !== "invisible" });
    }
    if (disp) {
      p.place(spec.displaced_label, [
        [cx + Math.cos(disp[2]) * (R + 30), cy + Math.sin(disp[2]) * (R + 30), "l", "b"],
        [cx + R + 30, cy - R + 10, "l", "t"], [cx + R + 40, cy + 30, "l", "m"], [cx - R - 10, 40, "r", "t"]
      ], { key: "displaced", fs: 19, w: 220, cls: "pp-lbl-strong", from: [disp[0], disp[1]], leader: true });
    }
    // 衝突点の名前は、跡の通らない向きの検出器の内側に札で置く（長い引き出し線で図を横切らない）。
    var used = [];
    for (var u2 = 0; u2 < ends.length; u2++) used.push(ends[u2].a);
    if (disp) used.push(disp[2]);
    var best = PI / 2, bestGap = -1;
    for (var ga = 0; ga < 72; ga++) {
      var cand = ga * PI / 36, gapMin = 9;
      for (var uu = 0; uu < used.length; uu++) {
        var dA = Math.abs(((cand - used[uu]) % (2 * PI) + 3 * PI) % (2 * PI) - PI);
        gapMin = Math.min(gapMin, dA);
      }
      // 横向き（ラベルが横に長い）を少し好む。
      gapMin += 0.15 * Math.abs(Math.sin(cand));
      if (gapMin > bestGap) { bestGap = gapMin; best = cand; }
    }
    var cr = 0.27 * R;
    p.label(spec.center_label, cx + Math.cos(best) * cr, cy + Math.sin(best) * cr, { key: "center", fs: 19, w: 150, cls: "pp-lbl-boxed pp-lbl-strong" });
    return p.finish(plate);
  }

  // 飛跡検出器の層を跡が横切る所の小さな印（検出された点）。
  function trackerHits(p, g, cx, cy, R, at) {
    for (var i = 0; i < CE_TRACKER.length; i++) {
      var q = at(CE_TRACKER[i] * R);
      if (q) p.add(g, "circle", { "class": "pp-fk pp-m-hit", cx: n1(q[0]), cy: n1(q[1]), r: 3.6 });
    }
  }
  // カロリメータに残ったエネルギー（跡の向きの区画が塗られる）。
  function deposit(p, g, cx, cy, r0, r1, a, wd) {
    p.add(g, "path", { "class": "pp-fk pp-m-depo", d: annulusD(cx, cy, r0 + 2, r1, a - wd, a + wd) });
    p.add(g, "path", { "class": "pp-fk pp-m-depo-core", d: annulusD(cx, cy, r0 + 2, r0 + (r1 - r0) * 0.6, a - wd * 0.45, a + wd * 0.45) });
  }
  // シャワー（層の中で枝分かれして止まる）。
  function showerTree(p, g, x, y, a, len, depth, rand, cx, cy, rmax) {
    if (depth > 5) return;
    var x2 = x + Math.cos(a) * len, y2 = y + Math.sin(a) * len;
    var d2 = Math.sqrt((x2 - cx) * (x2 - cx) + (y2 - cy) * (y2 - cy));
    if (d2 > rmax) return;
    p.add(g, "line", { "class": "pp-sk pp-m-shower", "stroke-width": n1(3.6 - depth * 0.5), x1: n1(x), y1: n1(y), x2: n1(x2), y2: n1(y2) });
    var nb = depth < 4 ? 2 : (rand() < 0.5 ? 1 : 2);
    for (var i = 0; i < nb; i++) {
      var da = (i - (nb - 1) / 2) * (0.36 + rand() * 0.18) + (rand() - 0.5) * 0.12;
      showerTree(p, g, x2, y2, a + da, len * (0.86 + rand() * 0.12), depth + 1, rand, cx, cy, rmax);
    }
  }

  // ===========================================================================
  // 12. apparatus: 実験・観測の装置の立体的な絵と、部位の引き出し
  // ===========================================================================
  //
  // 装置の絵は 500×440 の局所座標で描き、図の中央（x = 250〜750）に置く。部位の名前は左右の列に積み、
  // 部位の決まった点（APP_ANCHORS）から引き出し線を引く。部位の図形は callouts/{i} のキーの g に入れる
  // （役割色は使わない。強調は縁取りで示す）。

  var APP_FORMS = ["survey_telescope", "ring_accelerator", "layered_detector", "interferometer", "sensor_tank", "space_probe"];
  var APP_PARTS = ["source", "collector", "path", "sensor", "output"];
  var APP_W = 500, APP_H = 440;
  var APP_ANCHORS = {
    survey_telescope: { source: [92, 60], collector: [268, 300], path: [198, 228], sensor: [180, 160], output: [398, 64] },
    ring_accelerator: { source: [90, 255], collector: [421, 145], path: [90, 137], sensor: [236, 262], output: [428, 374] },
    layered_detector: { source: [64, 300], collector: [205, 180], path: [217, 237], sensor: [123, 301], output: [446, 372] },
    interferometer: { source: [128, 400], collector: [380, 257], path: [137, 267], sensor: [374, 404], output: [250, 186] },
    sensor_tank: { source: [92, 26], collector: [66, 312], path: [196, 168], sensor: [334, 118], output: [448, 338] },
    space_probe: { source: [96, 46], collector: [282, 186], path: [330, 96], sensor: [222, 206], output: [436, 392] }
  };

  function rotPt(x, y, cx, cy, deg) {
    var a = deg * PI / 180, c = Math.cos(a), s = Math.sin(a);
    return [cx + x * c - y * s, cy + x * s + y * c];
  }

  function renderApparatus(spec, plate) {
    var form = APP_FORMS.indexOf(spec.form) >= 0 ? spec.form : "survey_telescope";
    var cos = arr(spec.callouts).slice(0, 4);
    need(cos.length >= 1);
    var keyOf = {}, items = [];
    for (var i = 0; i < cos.length; i++) {
      var c = cos[i];
      need(isObj(c));
      var part = APP_PARTS.indexOf(c.part) >= 0 ? c.part : null;
      if (!part) continue;
      // 同じ部位が 2 度来たら、図形のキーは最初のものに付け、名前は両方とも同じ点から引き出す。
      if (!keyOf[part]) keyOf[part] = "callouts/" + i;
      items.push({ part: part, text: c.label, sub: trim(c.line), key: "callouts/" + i });
    }
    need(items.length >= 1);
    var cap = trim(spec.caption_label);
    // 左右の列に振り分ける（根元の点が絵の左半分なら左の列）。数が偏れば中央寄りのものを移す。
    var anchors = APP_ANCHORS[form];
    var left = [], right = [];
    for (var k = 0; k < items.length; k++) (anchors[items[k].part][0] < APP_W / 2 ? left : right).push(items[k]);
    function center(a) { return Math.abs(anchors[a.part][0] - APP_W / 2); }
    while (Math.abs(left.length - right.length) > 1) {
      var from = left.length > right.length ? left : right, to = from === left ? right : left;
      from.sort(function (a, b) { return center(a) - center(b); });
      to.push(from.shift());
    }
    var p0 = newPic(100, "apparatus");
    var FS = 19, CW = 214;
    function colH(list) {
      var s = 0;
      for (var q = 0; q < list.length; q++) {
        s += p0.estimate(list[q].text, FS, CW * 0.82).h + (list[q].sub ? p0.estimate(list[q].sub, FS * 0.76, CW * 0.82).h + 4 : 0) + 18;
      }
      return s;
    }
    var mainH = Math.ceil(Math.max(APP_H + 24, colH(left) + 30, colH(right) + 30));
    var h = mainH + (cap ? 64 : 0);
    var p = newPic(h, "apparatus");
    var ox = 250, oy = Math.round((mainH - APP_H) / 2);
    var root = p.add(p.svg, "g", { "class": "pp-m-app pp-m-app-" + form, transform: "translate(" + ox + " " + oy + ")" });
    var ctx = {
      p: p, root: root, M: mx(p),
      pg: function (part) {
        if (keyOf[part]) return p.part(keyOf[part], "neutral", "pp-m-callpart", root);
        return p.add(root, "g", { "class": "pp-m-plain" });
      },
      g: function () { return p.add(root, "g", {}); }
    };
    APP_DRAW[form](ctx);
    function toItems(list) {
      var out = [];
      for (var q = 0; q < list.length; q++) {
        var an = anchors[list[q].part];
        out.push({ text: list[q].text, sub: list[q].sub, key: list[q].key, at: [an[0] + ox, an[1] + oy] });
      }
      return out;
    }
    stackColumn(p, toItems(left), "l", ox - 14, CW, 10, mainH - 8, FS);
    stackColumn(p, toItems(right), "r", ox + APP_W + 14, CW, 10, mainH - 8, FS);
    if (cap) p.label(cap, 500, mainH + 14, { key: "caption", ay: "t", fs: 19, w: 640, cls: "pp-lbl-boxed pp-lbl-strong" });
    return p.finish(plate);
  }

  var APP_DRAW = {};

  // ---- 分光サーベイ望遠鏡: ドームの開いた望遠鏡・空の一画・主鏡から検出器・スペクトルの帯 ----
  APP_DRAW.survey_telescope = function (x) {
    var p = x.p, M = x.M;
    var PX = 280, PY = 318, ANG = -122;
    // 地面
    var gr = x.g();
    p.add(gr, "rect", { "class": "pp-m-groundfill", x: -10, y: 426, width: 520, height: 18, rx: 4 });
    // 空（見る対象）
    var sky = x.pg("source");
    starField(p, sky, 0, 0, 200, 120, 46, 3);
    // 建物の円筒の壁
    var bld = x.g();
    p.add(bld, "ellipse", { "class": "pp-m-castshadow", cx: PX + 14, cy: 430, rx: 132, ry: 14 });
    var wall = "M168 318 L168 426 A112 18 0 0 0 392 426 L392 318 Z";
    p.add(bld, "path", { "class": "pp-m-metal", d: wall });
    p.add(bld, "path", { "class": "pp-m-ov", d: wall, fill: M.cylX });
    p.add(bld, "path", { "class": "pp-m-edge", d: wall });
    p.add(bld, "path", { "class": "pp-m-darkfill", d: "M262 426 L262 384 A18 18 0 0 1 298 384 L298 426 Z" });
    // ドーム（半球の陰影）とスリット
    var dome = "M168 318 A112 104 0 0 1 392 318 Z";
    p.add(bld, "path", { "class": "pp-m-metal", d: dome });
    p.add(bld, "path", { "class": "pp-m-ov", d: dome, fill: M.sh });
    p.add(bld, "path", { "class": "pp-m-ov", d: dome, fill: M.hl });
    var clipId = p.uid("m-dome");
    var cp = p.add(p.defs, "clipPath", { id: clipId });
    p.add(cp, "path", { d: dome });
    var slit = p.add(bld, "g", { "clip-path": "url(#" + clipId + ")" });
    var sp = [rotPt(-10, -46, PX, PY, ANG), rotPt(170, -46, PX, PY, ANG), rotPt(170, 46, PX, PY, ANG), rotPt(-10, 46, PX, PY, ANG)];
    p.add(slit, "polygon", { "class": "pp-m-sky", points: ptsAttr(sp) });
    p.add(bld, "path", { "class": "pp-m-edge", d: dome });
    p.add(bld, "path", { "class": "pp-m-edge", d: "M168 318 A112 18 0 0 0 392 318" });
    var tr = "translate(" + PX + " " + PY + ") rotate(" + ANG + ")";
    // 鏡筒（中が透けて見える筒）: 根元の架台 → 筒 → 環。
    var tb = p.add(x.g(), "g", { transform: tr });
    p.add(tb, "rect", { "class": "pp-m-metal2", x: -22, y: -44, width: 22, height: 88, rx: 3 });
    p.add(tb, "rect", { "class": "pp-m-ov", x: -22, y: -44, width: 22, height: 88, fill: M.cylY });
    p.add(tb, "rect", { "class": "pp-m-tubeglass", x: -2, y: -38, width: 214, height: 76 });
    p.add(tb, "rect", { "class": "pp-m-ov", x: -2, y: -38, width: 214, height: 76, fill: M.cylY, opacity: 0.7 });
    p.add(tb, "line", { "class": "pp-m-edge", x1: -2, y1: -38, x2: 212, y2: -38 });
    p.add(tb, "line", { "class": "pp-m-edge", x1: -2, y1: 38, x2: 212, y2: 38 });
    p.add(tb, "ellipse", { "class": "pp-m-ring", cx: 106, cy: 0, rx: 9, ry: 39 });
    p.add(tb, "ellipse", { "class": "pp-m-darkfill pp-m-aperture", cx: 212, cy: 0, rx: 10, ry: 38 });
    p.add(tb, "ellipse", { "class": "pp-m-ring pp-m-ring-top", cx: 212, cy: 0, rx: 10, ry: 39 });
    // 光の道（空 → 主鏡 → 焦点）
    var pth = p.add(x.pg("path"), "g", { transform: tr });
    var ys = [-24, 0, 24];
    for (var i = 0; i < ys.length; i++) {
      var y = ys[i], xm = 6 + 15 * (1 - (y / 34) * (y / 34));
      p.add(pth, "line", { "class": "pp-m-ray", x1: 330, y1: y, x2: n1(xm + 2), y2: y });
      p.head(pth, 262, y, PI, 11, "pp-m-ray-head");
      if (y !== 0) p.add(pth, "line", { "class": "pp-m-ray pp-m-ray-thin", x1: n1(xm + 2), y1: y, x2: 176, y2: 0 });
    }
    // 主鏡（集める部分）
    var mir = p.add(x.pg("collector"), "g", { transform: tr });
    var md = "M2 -36 Q24 0 2 36 L-6 36 L-6 -36 Z";
    p.add(mir, "path", { "class": "pp-m-mirrorfill", d: md });
    p.add(mir, "path", { "class": "pp-m-ov", d: md, fill: M.cylY });
    p.add(mir, "path", { "class": "pp-m-mirror", d: "M2 -36 Q24 0 2 36" });
    // 焦点のカメラ（検出する部分）・光ファイバー・分光器
    var sen = x.pg("sensor");
    var cam = p.add(sen, "g", { transform: tr });
    p.add(cam, "line", { "class": "pp-m-vane", x1: 192, y1: -12, x2: 210, y2: -37 });
    p.add(cam, "line", { "class": "pp-m-vane", x1: 192, y1: 12, x2: 210, y2: 37 });
    p.add(cam, "rect", { "class": "pp-m-darkfill", x: 176, y: -14, width: 30, height: 28, rx: 4 });
    p.add(cam, "rect", { "class": "pp-m-ov", x: 176, y: -14, width: 30, height: 28, rx: 4, fill: M.cylY });
    p.add(cam, "rect", { "class": "pp-m-sensorface", x: 174, y: -9, width: 4, height: 18 });
    var c0 = rotPt(200, 0, PX, PY, ANG);
    p.add(sen, "path", { "class": "pp-m-cable", d: "M" + n1(c0[0]) + " " + n1(c0[1]) + " C110 230 300 250 404 368" });
    box3(p, sen, 404, 360, 74, 50, 24);
    p.add(sen, "rect", { "class": "pp-m-sensorface", x: 414, y: 372, width: 18, height: 10, rx: 2 });
    // 出てくる記録: スペクトルの帯（波長の帯と吸収線）
    var out = x.pg("output");
    p.arrow(out, 448, 334, 420, 98, { w: 2.6, head: 12, cls: "pp-m-ray", headCls: "pp-m-ray-head" });
    var strip = [[302, 50], [486, 36], [490, 76], [306, 90]];
    var sg = M.grad("linearGradient", "spec", { x1: "0", y1: "0", x2: "1", y2: "0" },
      [["0%", "pp-m-lo", 0.55], ["18%", "pp-m-hi", 0.2], ["50%", "pp-m-hi", 0.55], ["82%", "pp-m-hi", 0.2], ["100%", "pp-m-lo", 0.55]]);
    p.add(out, "polygon", { "class": "pp-m-metal", points: ptsAttr(strip) });
    p.add(out, "polygon", { "class": "pp-m-ov", points: ptsAttr(strip), fill: sg });
    var lines = [0.16, 0.27, 0.31, 0.48, 0.63, 0.66, 0.81];
    for (var l = 0; l < lines.length; l++) {
      var t = lines[l];
      p.add(out, "line", { "class": "pp-m-absline", x1: n1(302 + 184 * t), y1: n1(50 - 14 * t + 2), x2: n1(306 + 184 * t), y2: n1(90 - 14 * t - 2), "stroke-width": l % 3 === 1 ? 3.4 : 2 });
    }
    p.add(out, "polygon", { "class": "pp-m-edge", points: ptsAttr(strip) });
  };

  // ---- 円形加速器: 斜め上から見た輪・磁石の区画・逆向きのビーム・衝突点の検出器 ----
  APP_DRAW.ring_accelerator = function (x) {
    var p = x.p, M = x.M;
    var CX = 250, CY = 196, RX = 200, RY = 98;
    function E(t, rx, ry) { return [CX + (rx || RX) * Math.cos(t), CY + (ry || RY) * Math.sin(t)]; }
    function tang(t, rx, ry) { return Math.atan2((ry || RY) * Math.cos(t), -(rx || RX) * Math.sin(t)); }
    var gr = x.g();
    p.add(gr, "ellipse", { "class": "pp-m-groundfill", cx: CX, cy: CY + 14, rx: 250, ry: 136 });
    p.add(gr, "ellipse", { "class": "pp-m-gridline", cx: CX, cy: CY + 14, rx: 150, ry: 66 });
    box3(p, gr, 222, 190, 46, 24, 20);
    // 輪（磁石の輪 = 集める部分）: 影・管の胴・上の光・磁石の区画（奥 → 手前）
    var col = x.pg("collector");
    p.add(col, "ellipse", { "class": "pp-m-tubeshadow", cx: CX, cy: CY + 9, rx: RX, ry: RY });
    p.add(col, "ellipse", { "class": "pp-m-tubebody", cx: CX, cy: CY, rx: RX, ry: RY });
    p.add(col, "ellipse", { "class": "pp-m-tubehi", cx: CX, cy: CY - 6, rx: RX - 1, ry: RY - 1 });
    var NM = 22, order = [];
    for (var k = 0; k < NM; k++) order.push(k * 2 * PI / NM + 0.07);
    order.sort(function (a, b) { return Math.sin(a) - Math.sin(b); });
    for (var m = 0; m < order.length; m++) {
      var t = order[m];
      if (Math.abs(t - PI / 2) < 0.32) continue;
      var e = E(t), s = 0.78 + 0.26 * Math.sin(t);
      var ga = p.add(col, "g", { transform: "translate(" + n1(e[0]) + " " + n1(e[1]) + ") rotate(" + n1(tang(t) * 180 / PI) + ")" });
      p.add(ga, "rect", { "class": "pp-m-magnet", x: n1(-12 * s), y: n1(-13 * s), width: n1(24 * s), height: n1(26 * s), rx: 2 });
      p.add(ga, "rect", { "class": "pp-m-ov", x: n1(-12 * s), y: n1(-13 * s), width: n1(24 * s), height: n1(26 * s), rx: 2, fill: M.cylY });
      p.add(ga, "rect", { "class": "pp-m-edge", x: n1(-12 * s), y: n1(-13 * s), width: n1(24 * s), height: n1(26 * s), rx: 2 });
    }
    // ビームの通り道（周回の軌道・逆向きの 2 本）
    var pth = x.pg("path");
    p.add(pth, "ellipse", { "class": "pp-m-orbit", cx: CX, cy: CY, rx: RX - 7, ry: RY - 4 });
    p.add(pth, "ellipse", { "class": "pp-m-orbit", cx: CX, cy: CY, rx: RX + 7, ry: RY + 4 });
    var hd = [[-2.5, 1, -7, -4], [-1.2, 1, -7, -4], [0.6, 1, -7, -4], [-2.1, -1, 7, 4], [-0.6, -1, 7, 4], [2.9, -1, 7, 4]];
    for (var a = 0; a < hd.length; a++) {
      var rx2 = RX + hd[a][2], ry2 = RY + hd[a][3];
      var hp = E(hd[a][0], rx2, ry2), ang = tang(hd[a][0], rx2, ry2) + (hd[a][1] < 0 ? PI : 0);
      p.head(pth, hp[0], hp[1], ang, 13, "pp-m-orbit-head");
    }
    // ビーム（ぶつける対象）: 粒子の束が逆向きに走る
    var src = x.pg("source");
    var bunches = [[2.05, -7, -4, 1], [2.6, -7, -4, 1], [2.33, 7, 4, -1], [2.9, 7, 4, -1]];
    for (var b = 0; b < bunches.length; b++) {
      var bb = bunches[b], rr = RX + bb[1], ryy = RY + bb[2];
      var bp = E(bb[0], rr, ryy), ba = tang(bb[0], rr, ryy) * 180 / PI;
      var bg = p.add(src, "g", { transform: "translate(" + n1(bp[0]) + " " + n1(bp[1]) + ") rotate(" + n1(ba) + ")" });
      p.add(bg, "ellipse", { "class": "pp-m-ov", cx: 0, cy: 0, rx: 16, ry: 9, fill: glowOf(p, "neutral") });
      p.add(bg, "ellipse", { "class": "pp-m-bunch", cx: 0, cy: 0, rx: 8, ry: 3.6 });
      p.add(bg, "path", { "class": "pp-m-chev", d: bb[3] > 0 ? "M10 -4 L15 0 L10 4" : "M-10 -4 L-15 0 L-10 4" });
    }
    // 衝突点の検出器（横倒しの円筒、手前の面に層）
    var sen = x.pg("sensor");
    var DX = 250, DYc = 294, DR = 44;
    p.add(sen, "ellipse", { "class": "pp-m-castshadow", cx: DX + 8, cy: DYc + DR + 6, rx: 70, ry: 9 });
    p.add(sen, "rect", { "class": "pp-m-metal2", x: DX - 52, y: DYc - DR, width: 104, height: 2 * DR });
    p.add(sen, "rect", { "class": "pp-m-ov", x: DX - 52, y: DYc - DR, width: 104, height: 2 * DR, fill: M.cylY });
    for (var rbi = 0; rbi < 3; rbi++) p.add(sen, "line", { "class": "pp-m-rib", x1: DX - 20 + rbi * 26, y1: DYc - DR, x2: DX - 20 + rbi * 26, y2: DYc + DR });
    p.add(sen, "ellipse", { "class": "pp-m-metal2", cx: DX + 52, cy: DYc, rx: 14, ry: DR });
    p.add(sen, "ellipse", { "class": "pp-m-ov", cx: DX + 52, cy: DYc, rx: 14, ry: DR, fill: M.faceDim });
    p.add(sen, "line", { "class": "pp-m-edge", x1: DX - 52, y1: DYc - DR, x2: DX + 52, y2: DYc - DR });
    p.add(sen, "line", { "class": "pp-m-edge", x1: DX - 52, y1: DYc + DR, x2: DX + 52, y2: DYc + DR });
    var fr = [1, 0.78, 0.5, 0.26];
    var fc = ["pp-m-band2", "pp-m-band1", "pp-m-band0", "pp-m-darkfill"];
    for (var f = 0; f < fr.length; f++) p.add(sen, "ellipse", { "class": fc[f], cx: DX - 52, cy: DYc, rx: n1(14 * fr[f]), ry: n1(DR * fr[f]) });
    p.add(sen, "ellipse", { "class": "pp-m-edge pp-m-edge-strong", cx: DX - 52, cy: DYc, rx: 14, ry: DR });
    // 出てくる記録: 跡の映ったモニター
    var out = x.pg("output");
    p.add(out, "path", { "class": "pp-m-cable", d: "M" + (DX + 58) + " " + (DYc + 20) + " C350 330 350 370 372 372" });
    p.add(out, "rect", { "class": "pp-m-metal2", x: 420, y: 408, width: 14, height: 18 });
    p.add(out, "rect", { "class": "pp-m-metal2", x: 400, y: 424, width: 54, height: 6, rx: 3 });
    var bx = box3(p, out, 372, 336, 112, 74, 14);
    screenTracks(p, out, 380, 343, 96, 60, 11);
  };

  // モニターの画面（暗い面に、中心から放射状に出る跡）。
  function screenTracks(p, g, x, y, w, h, seed) {
    p.add(g, "rect", { "class": "pp-m-sky", x: x, y: y, width: w, height: h, rx: 3 });
    var cx = x + w / 2, cy = y + h / 2, r = rng(SEED + seed);
    p.add(g, "circle", { "class": "pp-m-screenline", cx: cx, cy: cy, r: n1(h * 0.42) });
    for (var i = 0; i < 9; i++) {
      var a = r() * 2 * PI, L = h * (0.22 + r() * 0.24), bend = (r() - 0.5) * 0.6;
      var ex = cx + Math.cos(a) * L, ey = cy + Math.sin(a) * L;
      var mx2 = cx + Math.cos(a + bend) * L * 0.55, my2 = cy + Math.sin(a + bend) * L * 0.55;
      p.add(g, "path", { "class": "pp-m-screentrk", d: "M" + n1(cx) + " " + n1(cy) + " Q" + n1(mx2) + " " + n1(my2) + " " + n1(ex) + " " + n1(ey) });
    }
    p.add(g, "circle", { "class": "pp-m-star", cx: n1(cx), cy: n1(cy), r: 2.4 });
  }

  // ---- 層の検出器: 手前を切り欠いた樽形（切り口に層が見える）・ぶつかるビーム ----
  APP_DRAW.layered_detector = function (x) {
    var p = x.p, M = x.M;
    var FX = 185, FY = 250, BX = 375, BY = 170, RX = 110, RY = 150;
    function F(r, th) { return [FX + r * RX * Math.cos(th), FY + r * RY * Math.sin(th)]; }
    var gr = x.g();
    p.add(gr, "ellipse", { "class": "pp-m-castshadow", cx: (FX + BX) / 2 + 30, cy: FY + RY + 4, rx: 190, ry: 20 });
    // 胴（奥へ伸びる円筒）と、輪のような補強
    var bodyD = "M" + FX + " " + (FY - RY) + " L" + BX + " " + (BY - RY) + " A" + RX + " " + RY + " 0 0 1 " + BX + " " + (BY + RY) + " L" + FX + " " + (FY + RY) + " Z";
    p.add(gr, "path", { "class": "pp-m-metal2", d: bodyD });
    p.add(gr, "path", { "class": "pp-m-ov", d: bodyD, fill: M.cylY });
    var ribs = [0.22, 0.46, 0.7];
    for (var r = 0; r < ribs.length; r++) {
      var cx2 = FX + (BX - FX) * ribs[r], cy2 = FY + (BY - FY) * ribs[r];
      p.add(gr, "path", { "class": "pp-m-rib pp-m-rib-strong", d: "M" + n1(cx2) + " " + n1(cy2 - RY) + " A" + RX + " " + RY + " 0 0 1 " + n1(cx2) + " " + n1(cy2 + RY) });
    }
    p.add(gr, "path", { "class": "pp-m-edge", d: bodyD });
    // 隠れたビーム管（胴の中を通る・点線）
    p.add(gr, "line", { "class": "pp-m-hidden", x1: FX, y1: FY, x2: BX + 40, y2: BY - 17 });
    // 切り口: 外側の鉄（ミューオンの区画）→ カロリメータ → コイル → 飛跡検出器
    var sen = x.pg("sensor");
    p.add(sen, "path", { "class": "pp-m-band2", "fill-rule": "evenodd", d: annulusD(FX, FY, 0.8, 1, 0, 2 * PI, RX, RY) });
    for (var mc = 0; mc < 12; mc++) {
      var m0 = mc * PI / 6 + 0.04, m1 = (mc + 1) * PI / 6 - 0.04;
      p.add(sen, "path", { "class": "pp-m-chamber", d: annulusD(FX, FY, 0.83, 0.97, m0, m1, RX, RY) });
    }
    p.add(sen, "path", { "class": "pp-m-band1", "fill-rule": "evenodd", d: annulusD(FX, FY, 0.53, 0.8, 0, 2 * PI, RX, RY) });
    for (var cl = 0; cl < 40; cl++) {
      var ca = cl * PI / 20, a0 = F(0.53, ca), a1 = F(0.8, ca);
      p.add(sen, "line", { "class": "pp-m-cell", x1: n1(a0[0]), y1: n1(a0[1]), x2: n1(a1[0]), y2: n1(a1[1]) });
    }
    p.add(sen, "ellipse", { "class": "pp-m-cell", cx: FX, cy: FY, rx: n1(0.66 * RX), ry: n1(0.66 * RY) });
    p.add(sen, "ellipse", { "class": "pp-m-band0", cx: FX, cy: FY, rx: n1(0.44 * RX), ry: n1(0.44 * RY) });
    var tl = [0.12, 0.2, 0.28, 0.36];
    for (var q = 0; q < tl.length; q++) p.add(sen, "ellipse", { "class": "pp-m-trk-layer", cx: FX, cy: FY, rx: n1(tl[q] * RX), ry: n1(tl[q] * RY) });
    // コイル（集める部分 = 磁石）
    var col = x.pg("collector");
    p.add(col, "path", { "class": "pp-m-coilfill", "fill-rule": "evenodd", d: annulusD(FX, FY, 0.45, 0.52, 0, 2 * PI, RX, RY) });
    p.add(col, "path", { "class": "pp-m-ov", "fill-rule": "evenodd", d: annulusD(FX, FY, 0.45, 0.52, 0, 2 * PI, RX, RY), fill: M.cylY });
    // 切り口全体の光と縁
    var top = x.g();
    p.add(top, "ellipse", { "class": "pp-m-ov", cx: FX, cy: FY, rx: RX, ry: RY, fill: M.topLit, opacity: 0.55 });
    p.add(top, "ellipse", { "class": "pp-m-edge pp-m-edge-strong", cx: FX, cy: FY, rx: RX, ry: RY });
    // 粒子の跡（通り道）: 中心から曲がって出る
    var pth = x.pg("path");
    var tr = [[-0.3, 1], [0.9, -1], [2.0, 1], [2.9, -1], [-1.5, -1], [4.0, 1]];
    for (var t = 0; t < tr.length; t++) {
      var a = tr[t][0], sg = tr[t][1], Rc = 0.62, pts = [];
      for (var s = 0; s <= 30; s++) {
        var sl = s * 0.016, th = sl / Rc;
        var ux = Math.cos(a), uy = Math.sin(a);
        var u = Rc * (Math.sin(th) * ux + sg * (1 - Math.cos(th)) * (-uy));
        var v = Rc * (Math.sin(th) * uy + sg * (1 - Math.cos(th)) * ux);
        if (Math.sqrt(u * u + v * v) > 0.47) break;
        pts.push([FX + u * RX, FY + v * RY]);
      }
      p.add(pth, "path", { "class": "pp-m-trkink", d: smoothD(pts) });
      var last = pts[pts.length - 1], ea = Math.atan2((last[1] - FY) / RY, (last[0] - FX) / RX);
      p.add(pth, "path", { "class": "pp-m-depo-ink", d: annulusD(FX, FY, 0.54, 0.7, ea - 0.1, ea + 0.1, RX, RY) });
    }
    // ぶつかるビーム（手前から入る管と、奥から来る隠れた 1 本）・衝突点
    var src = x.pg("source");
    var dxv = (FX - BX), dyv = (FY - BY), dl = Math.sqrt(dxv * dxv + dyv * dyv);
    var ux2 = dxv / dl, uy2 = dyv / dl;
    tube(p, src, FX + ux2 * 6, FY + uy2 * 6, FX + ux2 * 150, FY + uy2 * 150, 7, { cap: "end", capK: 0.45, base: "pp-m-metal" });
    p.arrow(src, FX + ux2 * 176, FY + uy2 * 176, FX + ux2 * 22, FY + uy2 * 22, { w: 4, head: 16, cls: "pp-m-beamline", headCls: "pp-m-beamhead" });
    p.arrow(src, FX - ux2 * 120, FY - uy2 * 120, FX - ux2 * 30, FY - uy2 * 30, { w: 3, head: 14, cls: "pp-m-beamline pp-m-beam-hidden", headCls: "pp-m-beamhead" });
    var star = [];
    for (var si = 0; si < 14; si++) {
      var rr = si % 2 ? 5 : 13, aa = si * PI / 7;
      star.push([FX + Math.cos(aa) * rr, FY + Math.sin(aa) * rr]);
    }
    p.add(src, "polygon", { "class": "pp-m-burst", points: ptsAttr(star) });
    // 出てくる記録: 読み出しの箱（ヒストグラムの映る画面）
    var out = x.pg("output");
    p.add(out, "path", { "class": "pp-m-cable", d: "M300 296 C340 330 370 350 404 360" });
    box3(p, out, 404, 344, 86, 58, 22);
    p.add(out, "rect", { "class": "pp-m-sky", x: 412, y: 352, width: 70, height: 42, rx: 2 });
    var hb = [8, 16, 30, 22, 12, 6, 3];
    for (var i = 0; i < hb.length; i++) p.add(out, "rect", { "class": "pp-m-star", x: 416 + i * 9.4, y: 390 - hb[i], width: 7, height: hb[i] });
  };

  // ---- 干渉計: 直角に伸びる 2 本の腕・中央の分け鏡・端の鏡・光の道 ----
  APP_DRAW.interferometer = function (x) {
    var p = x.p, M = x.M;
    var C = [250, 332], dR = [0.866, -0.5], dL = [-0.866, -0.5], L = 250;
    function at(d, s) { return [C[0] + d[0] * s, C[1] + d[1] * s]; }
    var Re = at(dR, L), Le = at(dL, L), Far = [C[0], C[1] - L];
    var gr = x.g();
    p.add(gr, "polygon", { "class": "pp-m-groundfill", points: ptsAttr([[C[0], C[1] + 44], [Re[0] + 42, Re[1] + 8], [Far[0], Far[1] - 30], [Le[0] - 42, Le[1] + 8]]) });
    for (var gi = 1; gi < 5; gi++) {
      var a1 = at(dR, gi * L / 5), b1 = [a1[0] + dL[0] * L, a1[1] + dL[1] * L];
      var a2 = at(dL, gi * L / 5), b2 = [a2[0] + dR[0] * L, a2[1] + dR[1] * L];
      p.add(gr, "line", { "class": "pp-m-gridline", x1: n1(a1[0]), y1: n1(a1[1]), x2: n1(b1[0]), y2: n1(b1[1]) });
      p.add(gr, "line", { "class": "pp-m-gridline", x1: n1(a2[0]), y1: n1(a2[1]), x2: n1(b2[0]), y2: n1(b2[1]) });
    }
    // 腕（真空の管）と端の建物・鏡（集める部分）
    var col = x.pg("collector");
    var arms = [[dL, Le], [dR, Re]];
    for (var a = 0; a < 2; a++) {
      var d = arms[a][0], e = arms[a][1];
      box3(p, col, e[0] - 24, e[1] - 26, 48, 30, 24);
      var s0 = at(d, 40), s1 = [e[0] - d[0] * 22, e[1] - d[1] * 22];
      var tg = tube(p, col, s0[0], s0[1], s1[0], s1[1], 12, { cap: "none" });
      var len = L - 62;
      for (var ri = 22; ri < len; ri += 34) p.add(tg, "ellipse", { "class": "pp-m-band-ring", cx: ri, cy: 0, rx: 3.4, ry: 12.5 });
      // 端の鏡（試験質量）: 光の来る側を向いた円柱
      var mpos = [e[0] - d[0] * 30, e[1] - d[1] * 30];
      p.add(col, "ellipse", { "class": "pp-m-mirrorfill", cx: n1(mpos[0]), cy: n1(mpos[1]), rx: 8, ry: 13, transform: "rotate(" + (a ? -30 : 30) + " " + n1(mpos[0]) + " " + n1(mpos[1]) + ")" });
      p.add(col, "ellipse", { "class": "pp-m-mirror", cx: n1(mpos[0]), cy: n1(mpos[1]), rx: 8, ry: 13, transform: "rotate(" + (a ? -30 : 30) + " " + n1(mpos[0]) + " " + n1(mpos[1]) + ")" });
    }
    // 中央の建物と分け鏡
    box3(p, col, C[0] - 40, C[1] - 18, 80, 38, 26);
    var bsx = C[0] + 10, bsy = C[1] - 30;
    p.add(col, "polygon", { "class": "pp-m-glassfill", points: ptsAttr([[bsx - 16, bsy - 10], [bsx + 14, bsy + 8], [bsx + 14, bsy + 18], [bsx - 16, bsy]]) });
    p.add(col, "polygon", { "class": "pp-m-edge pp-m-edge-strong", points: ptsAttr([[bsx - 16, bsy - 10], [bsx + 14, bsy + 8], [bsx + 14, bsy + 18], [bsx - 16, bsy]]) });
    // 光の道: レーザー → 分け鏡 → 2 本の腕を往復 → 光検出器
    var pth = x.pg("path");
    var B = [bsx - 1, bsy + 4];
    var laser = [160, 392], det = [356, 398];
    var legs = [[laser, B], [B, [Le[0] - dL[0] * 30, Le[1] - dL[1] * 30]], [B, [Re[0] - dR[0] * 30, Re[1] - dR[1] * 30]], [B, det]];
    for (var l = 0; l < legs.length; l++) {
      var u = legs[l][0], v = legs[l][1];
      p.add(pth, "line", { "class": "pp-m-beamglow", x1: n1(u[0]), y1: n1(u[1]), x2: n1(v[0]), y2: n1(v[1]) });
      p.add(pth, "line", { "class": "pp-m-beamcore", x1: n1(u[0]), y1: n1(u[1]), x2: n1(v[0]), y2: n1(v[1]) });
      var mxp = u[0] + (v[0] - u[0]) * 0.55, myp = u[1] + (v[1] - u[1]) * 0.55;
      p.head(pth, mxp, myp, Math.atan2(v[1] - u[1], v[0] - u[0]), 11, "pp-m-beamhead");
    }
    // レーザー（光を出す元）
    var src = x.pg("source");
    box3(p, src, 96, 388, 62, 28, 18);
    p.add(src, "circle", { "class": "pp-m-darkfill", cx: 160, cy: 401, r: 5 });
    // 光検出器
    var sen = x.pg("sensor");
    box3(p, sen, 352, 394, 42, 26, 16);
    p.add(sen, "circle", { "class": "pp-m-sensorface", cx: 360, cy: 402, r: 6 });
    // 出てくる記録: 波形の映る画面
    var out = x.pg("output");
    p.add(out, "path", { "class": "pp-m-cable", d: "M392 398 C440 340 360 250 312 210" });
    box3(p, out, 186, 150, 124, 66, 12);
    p.add(out, "rect", { "class": "pp-m-sky", x: 192, y: 156, width: 112, height: 54, rx: 2 });
    var wv = [];
    for (var w = 0; w <= 100; w++) {
      var tt = w / 100;
      var amp = 4 + 18 * Math.pow(tt, 3);
      wv.push([196 + tt * 104, 183 + Math.sin(2 * PI * (2 * tt + 6 * tt * tt * tt)) * amp * (tt < 0.94 ? 1 : (1 - tt) * 16)]);
    }
    p.add(out, "path", { "class": "pp-m-screentrk pp-m-wavetrace", d: pathD(wv) });
  };

  // ---- 光センサーの水槽: 内壁にセンサーが並ぶ円筒（手前を外した図）・中で広がる光の円錐 ----
  APP_DRAW.sensor_tank = function (x) {
    var p = x.p, M = x.M;
    var CX = 200, TOP = 44, BOT = 404, RX = 175, RY = 38;
    var gr = x.g();
    p.add(gr, "ellipse", { "class": "pp-m-castshadow", cx: CX + 10, cy: BOT + 12, rx: 200, ry: 26 });
    // 内壁（奥の半分）と床
    var inner = "M" + (CX - RX) + " " + TOP + " A" + RX + " " + RY + " 0 0 1 " + (CX + RX) + " " + TOP + " L" + (CX + RX) + " " + BOT + " A" + RX + " " + RY + " 0 0 1 " + (CX - RX) + " " + BOT + " Z";
    p.add(gr, "path", { "class": "pp-m-wall", d: inner });
    p.add(gr, "path", { "class": "pp-m-ov", d: inner, fill: M.concave });
    p.add(gr, "ellipse", { "class": "pp-m-floor", cx: CX, cy: BOT, rx: RX, ry: RY });
    // 光の輪の位置（壁に当たる所）
    var RCX = 262, RCY = 262, RRX = 70, RRY = 62;
    function lit(px, py) {
      var q = Math.sqrt(Math.pow((px - RCX) / RRX, 2) + Math.pow((py - RCY) / RRY, 2));
      return Math.abs(q - 1) < 0.2;
    }
    // 光センサー（検出する部分）: 壁と床に並ぶ電球
    var sen = x.pg("sensor");
    for (var row = 0; row < 14; row++) {
      var wy = TOP + 26 + row * 25;
      for (var col = 0; col < 15; col++) {
        var th = PI + 0.14 + col * (PI - 0.28) / 14;
        var px = CX + RX * Math.cos(th), py = wy + RY * Math.sin(th) * 0.92;
        var on = lit(px, py);
        var rx = 6.4 * Math.abs(Math.sin(th)) + 1.4;
        if (on) p.add(sen, "ellipse", { "class": "pp-m-ov", cx: n1(px), cy: n1(py), rx: 15, ry: 15, fill: glowOf(p, "neutral") });
        p.add(sen, "ellipse", { "class": on ? "pp-m-pmt-on" : "pp-m-pmt", cx: n1(px), cy: n1(py), rx: n1(on ? rx + 1 : rx), ry: on ? 7.4 : 6.4 });
      }
    }
    var rings = [0.3, 0.56, 0.82];
    for (var ri = 0; ri < rings.length; ri++) {
      var nn = 8 + ri * 7;
      for (var fi = 0; fi < nn; fi++) {
        var ph = fi * 2 * PI / nn + ri * 0.3;
        p.add(sen, "ellipse", { "class": "pp-m-pmt", cx: n1(CX + RX * rings[ri] * Math.cos(ph)), cy: n1(BOT + RY * rings[ri] * Math.sin(ph)), rx: 5, ry: 2.2 });
      }
    }
    // 光の円錐（通り道）: 粒子の跡から前へ広がり、壁に輪を作る
    var pth = x.pg("path");
    var A = [124, 66];
    var ax = RCX - A[0], ay = RCY - A[1], al = Math.sqrt(ax * ax + ay * ay);
    var nx = -ay / al, ny = ax / al;
    var P1 = [RCX + nx * 64, RCY + ny * 64], P2 = [RCX - nx * 64, RCY - ny * 64];
    p.add(pth, "polygon", { "class": "pp-m-conefill", points: ptsAttr([A, P1, P2]) });
    p.add(pth, "line", { "class": "pp-m-coneedge", x1: A[0], y1: A[1], x2: n1(P1[0]), y2: n1(P1[1]) });
    p.add(pth, "line", { "class": "pp-m-coneedge", x1: A[0], y1: A[1], x2: n1(P2[0]), y2: n1(P2[1]) });
    p.add(pth, "ellipse", { "class": "pp-m-coneedge pp-m-conering", cx: RCX, cy: RCY, rx: RRX, ry: RRY });
    // 水（集める部分）: 水の色・水面・槽の壁の切り口
    var colg = x.pg("collector");
    p.add(colg, "path", { "class": "pp-m-water", d: "M" + (CX - RX) + " " + (TOP + 18) + " L" + (CX - RX) + " " + BOT + " A" + RX + " " + RY + " 0 0 0 " + (CX + RX) + " " + BOT + " L" + (CX + RX) + " " + (TOP + 18) + " A" + RX + " " + RY + " 0 0 0 " + (CX - RX) + " " + (TOP + 18) + " Z" });
    p.add(colg, "ellipse", { "class": "pp-m-watersurf", cx: CX, cy: TOP + 18, rx: RX - 2, ry: RY - 2 });
    p.add(colg, "rect", { "class": "pp-m-metal", x: CX - RX - 8, y: TOP, width: 8, height: BOT - TOP });
    p.add(colg, "rect", { "class": "pp-m-metal", x: CX + RX, y: TOP, width: 8, height: BOT - TOP });
    // 飛び込んでくる粒子（見る対象）と、水の中の跡
    var src = x.pg("source");
    p.arrow(src, 62, -4, A[0] - 4, A[1] - 6, { w: 3, head: 14, cls: "pp-m-incoming", headCls: "pp-m-inkhead", dash: "8 6" });
    var T2 = [A[0] + ax / al * 120, A[1] + ay / al * 120];
    p.arrow(src, A[0], A[1], T2[0], T2[1], { w: 4.5, head: 16, cls: "pp-m-inkline", headCls: "pp-m-inkhead" });
    // 槽の縁: 奥の弧は実線、外した手前の弧は点線
    var rim = x.g();
    p.add(rim, "path", { "class": "pp-m-edge pp-m-edge-strong", d: "M" + (CX - RX - 8) + " " + TOP + " A" + (RX + 8) + " " + (RY + 4) + " 0 0 1 " + (CX + RX + 8) + " " + TOP });
    p.add(rim, "path", { "class": "pp-m-cutline", d: "M" + (CX - RX - 8) + " " + TOP + " A" + (RX + 8) + " " + (RY + 4) + " 0 0 0 " + (CX + RX + 8) + " " + TOP });
    p.add(rim, "path", { "class": "pp-m-edge pp-m-edge-strong", d: "M" + (CX - RX - 8) + " " + BOT + " A" + (RX + 8) + " " + (RY + 4) + " 0 0 0 " + (CX + RX + 8) + " " + BOT });
    p.add(rim, "line", { "class": "pp-m-edge pp-m-edge-strong", x1: CX - RX - 8, y1: TOP, x2: CX - RX - 8, y2: BOT });
    p.add(rim, "line", { "class": "pp-m-edge pp-m-edge-strong", x1: CX + RX + 8, y1: TOP, x2: CX + RX + 8, y2: BOT });
    // 出てくる記録: 光の輪の画像（展開した壁の図）
    var out = x.pg("output");
    p.add(out, "path", { "class": "pp-m-cable", d: "M" + (CX + RX + 8) + " 380 C400 380 396 360 404 352" });
    box3(p, out, 404, 302, 90, 76, 12);
    p.add(out, "rect", { "class": "pp-m-sky", x: 410, y: 308, width: 78, height: 64, rx: 2 });
    for (var hy = 0; hy < 7; hy++) {
      for (var hx = 0; hx < 9; hx++) {
        var qx = 414 + hx * 8.8, qy = 313 + hy * 8.6;
        var d2 = Math.sqrt(Math.pow((qx - 452) / 22, 2) + Math.pow((qy - 340) / 19, 2));
        p.add(out, "circle", { "class": Math.abs(d2 - 1) < 0.28 ? "pp-m-star" : "pp-m-screendot", cx: n1(qx), cy: n1(qy), r: Math.abs(d2 - 1) < 0.28 ? 2.6 : 1.3 });
      }
    }
  };

  // ---- 宇宙探査機: 太陽電池の羽・アンテナ・望遠鏡筒と、見ている空の帯 ----
  APP_DRAW.space_probe = function (x) {
    var p = x.p, M = x.M;
    var src = x.pg("source");
    starField(p, src, 0, 0, 500, 96, 70, 9);
    // 視野（通り道）: 望遠鏡の口から空へ広がる
    var T = [300, 132], B = [262, 236];
    var axl = Math.sqrt(Math.pow(T[0] - B[0], 2) + Math.pow(T[1] - B[1], 2));
    var ux = (T[0] - B[0]) / axl, uy = (T[1] - B[1]) / axl, px = -uy, py = ux;
    var far = [T[0] + ux * 96, T[1] + uy * 96];
    var pth = x.pg("path");
    p.add(pth, "polygon", { "class": "pp-m-conefill", points: ptsAttr([[T[0] + px * 24, T[1] + py * 24], [far[0] + px * 70, far[1] + py * 70], [far[0] - px * 70, far[1] - py * 70], [T[0] - px * 24, T[1] - py * 24]]) });
    p.add(pth, "line", { "class": "pp-m-coneedge", x1: n1(T[0] + px * 24), y1: n1(T[1] + py * 24), x2: n1(far[0] + px * 70), y2: n1(far[1] + py * 70) });
    p.add(pth, "line", { "class": "pp-m-coneedge", x1: n1(T[0] - px * 24), y1: n1(T[1] - py * 24), x2: n1(far[0] - px * 70), y2: n1(far[1] - py * 70) });
    p.add(pth, "ellipse", { "class": "pp-m-coneedge pp-m-conering", cx: n1(far[0]), cy: n1(far[1]), rx: 70, ry: 16, transform: "rotate(" + n1(Math.atan2(py, px) * 180 / PI) + " " + n1(far[0]) + " " + n1(far[1]) + ")" });
    // 太陽電池の羽（斜めの板にセルの格子）
    var wings = x.g();
    solarWing(p, wings, [[198, 248], [26, 272], [16, 314], [188, 290]], M);
    solarWing(p, wings, [[338, 244], [486, 222], [480, 262], [334, 286]], M);
    p.add(wings, "line", { "class": "pp-m-boom", x1: 188, y1: 268, x2: 208, y2: 264 });
    p.add(wings, "line", { "class": "pp-m-boom", x1: 334, y1: 264, x2: 344, y2: 262 });
    // 本体
    var body = x.g();
    box3(p, body, 205, 230, 95, 70, 44);
    p.add(body, "path", { "class": "pp-m-foil", d: "M212 242 L292 242 M212 258 L292 258 M212 274 L292 274 M212 290 L292 290" });
    // 出てくる記録: アンテナ・電波・地上
    var out = x.pg("output");
    var dc = [318, 322];
    p.add(out, "line", { "class": "pp-m-boom", x1: 296, y1: 296, x2: dc[0], y2: dc[1] });
    var dish = p.add(out, "g", { transform: "translate(" + dc[0] + " " + dc[1] + ") rotate(-55)" });
    p.add(dish, "ellipse", { "class": "pp-m-metal2", cx: 0, cy: 0, rx: 30, ry: 12 });
    p.add(dish, "ellipse", { "class": "pp-m-metal", cx: 0, cy: -2, rx: 27, ry: 9.5 });
    p.add(dish, "ellipse", { "class": "pp-m-ov", cx: 0, cy: -2, rx: 27, ry: 9.5, fill: M.hl });
    p.add(dish, "line", { "class": "pp-m-vane", x1: 0, y1: -2, x2: 0, y2: -24 });
    p.add(dish, "circle", { "class": "pp-m-darkfill", cx: 0, cy: -25, r: 3.5 });
    var dirx = 0.76, diry = 0.65;
    for (var w = 0; w < 3; w++) {
      var rr = 34 + w * 22, a0 = Math.atan2(diry, dirx) - 0.42, a1 = a0 + 0.84;
      p.add(out, "path", { "class": "pp-m-radio", d: "M" + n1(dc[0] + Math.cos(a0) * rr) + " " + n1(dc[1] + Math.sin(a0) * rr) + " A" + rr + " " + rr + " 0 0 1 " + n1(dc[0] + Math.cos(a1) * rr) + " " + n1(dc[1] + Math.sin(a1) * rr) });
    }
    ball(p, out, 454, 404, 30, "pp-m-earth");
    p.add(out, "ellipse", { "class": "pp-m-lat", cx: 454, cy: 404, rx: 30, ry: 9 });
    p.add(out, "ellipse", { "class": "pp-m-lat", cx: 454, cy: 404, rx: 12, ry: 30 });
    // 望遠鏡（集める部分）: 本体から空へ向いた筒、開いた口の奥に鏡
    var col = x.pg("collector");
    var tg = tube(p, col, B[0], B[1], T[0], T[1], 26, { cap: "end", capK: 0.36 });
    p.add(tg, "ellipse", { "class": "pp-m-darkfill", cx: n1(axl), cy: 0, rx: n1(26 * 0.36 - 2.5), ry: 22 });
    p.add(tg, "ellipse", { "class": "pp-m-mirrorglint", cx: n1(axl - 1), cy: 4, rx: 3, ry: 10 });
    p.add(tg, "ellipse", { "class": "pp-m-band-ring", cx: 18, cy: 0, rx: 9, ry: 26.5 });
    // 焦点の検出器（筒の根元の箱と、受光面の格子）
    var sen = x.pg("sensor");
    box3(p, sen, 206, 194, 36, 26, 14);
    p.add(sen, "rect", { "class": "pp-m-sky", x: 211, y: 199, width: 26, height: 16 });
    for (var cx3 = 0; cx3 < 4; cx3++) for (var cy3 = 0; cy3 < 2; cy3++) p.add(sen, "rect", { "class": "pp-m-ccd", x: 212.5 + cx3 * 6.2, y: 200.5 + cy3 * 7, width: 5, height: 6 });
  };

  function solarWing(p, g, q, M) {
    p.add(g, "polygon", { "class": "pp-m-solar", points: ptsAttr(q) });
    for (var i = 1; i < 6; i++) {
      var t = i / 6;
      p.add(g, "line", { "class": "pp-m-cellline", x1: n1(q[0][0] + (q[1][0] - q[0][0]) * t), y1: n1(q[0][1] + (q[1][1] - q[0][1]) * t), x2: n1(q[3][0] + (q[2][0] - q[3][0]) * t), y2: n1(q[3][1] + (q[2][1] - q[3][1]) * t) });
    }
    for (var j = 1; j < 3; j++) {
      var s = j / 3;
      p.add(g, "line", { "class": "pp-m-cellline", x1: n1(q[0][0] + (q[3][0] - q[0][0]) * s), y1: n1(q[0][1] + (q[3][1] - q[0][1]) * s), x2: n1(q[1][0] + (q[2][0] - q[1][0]) * s), y2: n1(q[1][1] + (q[2][1] - q[1][1]) * s) });
    }
    p.add(g, "polygon", { "class": "pp-m-ov", points: ptsAttr(q), fill: M.topLit });
    p.add(g, "polygon", { "class": "pp-m-edge", points: ptsAttr(q) });
  }

  // ===========================================================================
  // 13. landscape_surface: 立体的な起伏の面と、その上の玉
  // ===========================================================================
  //
  // 等角投影の網目の面（s = 横、t = 奥行き。手前が t = 1）。厚みのある板として描き（手前の 2 面に側壁）、
  // 網目の 1 枚ずつを光（左上の奥から）に対する傾きで塗り分ける。玉は面の上に影を落とす。

  var LS_SHAPES = {
    // 縁で頭打ちにする（四隅だけが尖らず、谷と山の形が主役になる）。
    valley: function (s, t) { return 1 - Math.exp(-(s * s + t * t) / 0.3); },
    double_well: function (s, t) { return tanh(Math.pow((s * s - 0.3) / 0.3, 2) / 2.5) + 0.3 * t * t; },
    ring_valley: function (s, t) { var r2 = s * s + t * t; return tanh(Math.pow((r2 - 0.3) / 0.3, 2) / 2.2); },
    slope: function (s, t) { return Math.pow((1 - s) / 2, 1.3) + 0.05 * t * t; },
    hill: function (s, t) { return Math.exp(-(s * s + t * t) / 0.17); }
  };
  // 玉の置き場（s, t）と動き。roll / oscillate は道の両端と、玉を置く割合。
  var LS_BALL = {
    valley: { rest: [0, 0.1], roll: [[0.78, 0.05], [0.02, 0.08], 0.36], oscillate: [[-0.6, 0.08], [0.6, 0.08], 0.85] },
    double_well: { rest: [0.548, 0.08], roll: [[0.04, 0.08], [-0.54, 0.08], 0.42], oscillate: [[0.26, 0.08], [0.84, 0.08], 0.88] },
    ring_valley: { rest: [0.4, 0.38], roll: [[0.02, 0.0], [0.56, 0.04], 0.45], oscillate: [[0.25, 0.04], [0.86, 0.04], 0.9] },
    slope: { rest: [0.84, 0.06], roll: [[-0.62, 0.05], [0.66, 0.05], 0.4], oscillate: [[0.55, 0.06], [0.95, 0.06], 0.9] },
    hill: { rest: [0, 0], roll: [[0.04, 0.0], [0.74, 0.06], 0.38], oscillate: [[0.5, 0.06], [0.9, 0.06], 0.9] }
  };
  var LS_MOTIONS = ["rest", "roll", "oscillate"];
  function tanh(x) { var e = Math.exp(2 * x); return (e - 1) / (e + 1); }

  function renderLandscapeSurface(spec, plate) {
    var shape = Object.prototype.hasOwnProperty.call(LS_SHAPES, spec.shape) ? spec.shape : "valley";
    var motion = LS_MOTIONS.indexOf(spec.motion) >= 0 ? spec.motion : "rest";
    var f0 = LS_SHAPES[shape];
    var N = 28, i, j;
    var zmax = 0;
    for (i = 0; i <= N; i++) for (j = 0; j <= N; j++) {
      var uu = -1 + 2 * i / N, vv = -1 + 2 * j / N;
      zmax = Math.max(zmax, f0((uu - vv) / 2, (uu + vv) / 2));
    }
    function f(s, t) { return f0(s, t) / zmax * 0.86; }
    var posLabel = trim(spec.position_label), hLabel = trim(spec.height_label);
    var SX = 430, ST = 160, SZ = 150, ZF = -0.2;
    var YB = 334, XC = 500;
    var floorFront = YB + ST - ZF * SZ;
    var h = Math.ceil(floorFront + (posLabel ? 76 : 22));
    var p = newPic(h, "landscape_surface");
    var M = mx(p);
    function P(s, t, z) { return [XC + SX * s, YB + ST * t - z * SZ]; }
    function st(u, v) { return [(u - v) / 2, (u + v) / 2]; }
    // ---- 面 ----
    var sg = p.part("surface", "neutral", "pp-m-surface");
    p.add(sg, "ellipse", { "class": "pp-m-castshadow", cx: XC + 20, cy: n1(floorFront - 60), rx: 470, ry: 90, filter: M.blur });
    var quads = [];
    for (i = 0; i < N; i++) for (j = 0; j < N; j++) {
      var c = [], zs = [];
      var corners = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]];
      for (var q = 0; q < 4; q++) {
        var a = st(-1 + 2 * corners[q][0] / N, -1 + 2 * corners[q][1] / N);
        var z = f(a[0], a[1]);
        zs.push(z);
        c.push(P(a[0], a[1], z));
      }
      var m = st(-1 + 2 * (i + 0.5) / N, -1 + 2 * (j + 0.5) / N);
      var e = 0.02;
      var zs1 = (f(m[0] + e, m[1]) - f(m[0] - e, m[1])) / (2 * e);
      var zt1 = (f(m[0], m[1] + e) - f(m[0], m[1] - e)) / (2 * e);
      quads.push({ c: c, t: m[1], zs: zs1, zt: zt1 });
    }
    quads.sort(function (a, b) { return a.t - b.t; });
    var L = [-0.62, -0.42, 0.66], LL = Math.sqrt(L[0] * L[0] + L[1] * L[1] + L[2] * L[2]);
    for (var k = 0; k < quads.length; k++) {
      var qd = quads[k];
      var nx = -qd.zs * 1.15, ny = -qd.zt * 1.6, nz = 1, nl = Math.sqrt(nx * nx + ny * ny + nz * nz);
      var dot = (nx * L[0] + ny * L[1] + nz * L[2]) / (nl * LL);
      var b = 0.24 + 0.8 * Math.max(0, dot);
      p.add(sg, "polygon", { "class": "pp-m-face pp-m-mesh", points: ptsAttr(qd.c), style: shadeStyle(b), "stroke-width": n1(0.5 + 0.7 * (qd.t + 1) / 2) });
    }
    // 手前の 2 面の側壁（厚みのある板）。
    var leftWall = [], rightWall = [];
    for (i = 0; i <= N; i++) {
      var aL = st(-1 + 2 * i / N, 1);
      leftWall.push(P(aL[0], aL[1], f(aL[0], aL[1])));
      var aR = st(1, 1 - 2 * i / N);
      rightWall.push(P(aR[0], aR[1], f(aR[0], aR[1])));
    }
    var lwf = leftWall.slice();
    lwf.push(P(0, 1, ZF)); lwf.push(P(-1, 0, ZF));
    var rwf = rightWall.slice();
    rwf.push(P(1, 0, ZF)); rwf.push(P(0, 1, ZF));
    p.add(sg, "polygon", { "class": "pp-m-face", points: ptsAttr(lwf), style: shadeStyle(0.5) });
    p.add(sg, "polygon", { "class": "pp-m-face", points: ptsAttr(rwf), style: shadeStyle(0.26) });
    for (var sl = 1; sl < 4; sl++) {
      var zz = ZF * sl / 4;
      p.add(sg, "polyline", { "class": "pp-m-strata", points: ptsAttr([P(-1, 0, zz), P(0, 1, zz), P(1, 0, zz)]) });
    }
    p.add(sg, "polyline", { "class": "pp-m-edge", points: ptsAttr(leftWall) });
    p.add(sg, "polyline", { "class": "pp-m-edge", points: ptsAttr(rightWall) });
    p.add(sg, "polyline", { "class": "pp-m-edge", points: ptsAttr([P(-1, 0, ZF), P(0, 1, ZF), P(1, 0, ZF)]) });
    p.add(sg, "line", { "class": "pp-m-edge", x1: n1(P(-1, 0, 0)[0]), y1: n1(P(-1, 0, f(-1, 0))[1]), x2: n1(P(-1, 0, ZF)[0]), y2: n1(P(-1, 0, ZF)[1]) });
    p.add(sg, "line", { "class": "pp-m-edge", x1: n1(P(0, 1, 0)[0]), y1: n1(P(0, 1, f(0, 1))[1]), x2: n1(P(0, 1, ZF)[0]), y2: n1(P(0, 1, ZF)[1]) });
    p.add(sg, "line", { "class": "pp-m-edge", x1: n1(P(1, 0, 0)[0]), y1: n1(P(1, 0, f(1, 0))[1]), x2: n1(P(1, 0, ZF)[0]), y2: n1(P(1, 0, ZF)[1]) });
    // ラベルが避ける面の外形（大まかに）。
    for (var ax = -1; ax <= 1.001; ax += 0.25) {
      var top = Infinity, bot = -Infinity;
      for (var tt = -1; tt <= 1.001; tt += 0.1) {
        if (Math.abs(ax) + Math.abs(tt) > 1.0001) continue;
        var pt = P(ax, tt, f(ax, tt));
        top = Math.min(top, pt[1]); bot = Math.max(bot, pt[1]);
      }
      if (top < Infinity) p.avoid(XC + SX * ax - 50, top - 4, XC + SX * ax + 50, Math.max(bot, P(ax, 1 - Math.abs(ax), ZF)[1]));
    }
    // ---- 玉と動き ----
    var cfg = LS_BALL[shape];
    var R = 21;
    function ballAt(s, t) { var z = f(s, t), q2 = P(s, t, z); return [q2[0], q2[1] - R * 0.92, q2[1]]; }
    function along(a, b2, fr) { return [a[0] + (b2[0] - a[0]) * fr, a[1] + (b2[1] - a[1]) * fr]; }
    var bpos, path = null;
    if (motion === "rest") bpos = cfg.rest;
    else {
      var mv = cfg[motion];
      bpos = along(mv[0], mv[1], mv[2]);
      path = mv;
    }
    var bg = p.part("ball", "neutral", "pp-m-ballg");
    var bc = ballAt(bpos[0], bpos[1]);
    if (path && motion === "roll") {
      var gh = [0.22, 0.12];
      for (var g2 = 0; g2 < gh.length; g2++) {
        var fr = path[2] - 0.17 * (g2 + 1);
        if (fr < 0) continue;
        var gp = ballAt.apply(null, along(path[0], path[1], fr));
        p.add(bg, "circle", { "class": "pp-m-ghost", cx: n1(gp[0]), cy: n1(gp[1]), r: R, opacity: gh[g2] });
      }
      var pts2 = [];
      var f1 = path[2] + 0.1;
      for (var s2 = 0; s2 <= 16; s2++) {
        var ff = f1 + (1 - f1) * s2 / 16;
        var bp = ballAt.apply(null, along(path[0], path[1], ff));
        pts2.push([bp[0], bp[1] + R * 0.35]);
      }
      polyArrow(p, bg, pts2, { cls: "pp-m-motion", headCls: "pp-m-motionhead", w: 5, head: 19 });
    } else if (path && motion === "oscillate") {
      var ea = ballAt.apply(null, path[0]), eb = ballAt.apply(null, path[1]);
      p.add(bg, "circle", { "class": "pp-m-ghost", cx: n1(ea[0]), cy: n1(ea[1]), r: R, opacity: 0.2 });
      p.add(bg, "circle", { "class": "pp-m-ghost", cx: n1(eb[0]), cy: n1(eb[1]), r: R, opacity: 0.2 });
      var arc = [];
      for (var s3 = 0; s3 <= 20; s3++) {
        var bp3 = ballAt.apply(null, along(path[0], path[1], 0.06 + 0.88 * s3 / 20));
        arc.push([bp3[0], bp3[1] - R * 1.55]);
      }
      polyArrow(p, bg, arc, { cls: "pp-m-motion", headCls: "pp-m-motionhead", w: 4, head: 17, both: true });
    }
    p.add(bg, "ellipse", { "class": "pp-m-castshadow pp-m-ballshadow", cx: n1(bc[0] + 7), cy: n1(bc[2] + 1), rx: 22, ry: 7, filter: M.blur2 });
    ball(p, bg, bc[0], bc[1], R, "pp-m-ballfill");
    glint(p, bg, bc[0], bc[1], R, 3);
    p.avoid(bc[0] - R - 4, bc[1] - R - 4, bc[0] + R + 4, bc[1] + R + 4);
    // ---- 高さ・位置の矢印 ----
    if (hLabel) {
      var hg = p.part("height", "neutral", "pp-m-dim");
      var hx = 34, hy0 = P(-1, 0, ZF)[1], hy1 = Math.max(46, hy0 - 280);
      p.arrow(hg, hx, hy0, hx, hy1, { w: 3, head: 15, cls: "pp-m-dimline", headCls: "pp-m-dimhead" });
      p.add(hg, "line", { "class": "pp-m-dimtick", x1: hx - 10, y1: n1(hy0), x2: P(-1, 0, ZF)[0], y2: n1(hy0) });
      p.avoid(hx - 8, hy1, hx + 8, hy0);
      p.place(hLabel, [[hx - 6, hy1 - 8, "l", "b"], [hx + 14, hy1 + 4, "l", "t"], [hx + 14, (hy0 + hy1) / 2, "l", "m"]], { key: "height", fs: 19, w: 220, cls: "pp-lbl-strong" });
    }
    if (posLabel) {
      var pg = p.part("position", "neutral", "pp-m-dim");
      var py = floorFront + 24;
      p.arrow(pg, XC - SX * 0.86, py, XC + SX * 0.86, py, { w: 3, head: 15, cls: "pp-m-dimline", headCls: "pp-m-dimhead" });
      p.label(posLabel, XC, py + 12, { key: "position", ay: "t", fs: 19, w: 420, cls: "pp-lbl-strong" });
    }
    // ---- 名前 ----
    p.place(spec.ball_label, [
      [bc[0], bc[1] - R - 16, "c", "b"], [bc[0] + R + 16, bc[1] - 6, "l", "m"], [bc[0] - R - 16, bc[1] - 6, "r", "m"],
      [bc[0], bc[1] - R - 70, "c", "b"]
    ], { key: "ball", fs: 19, w: 240, cls: "pp-lbl-strong pp-lbl-boxed", from: [bc[0], bc[1] - R], leader: true });
    var sfrom = P(-0.5, -0.32, f(-0.5, -0.32));
    p.place(spec.surface_label, [
      [60, 14, "l", "t"], [940, 14, "r", "t"], [60, h - 10, "l", "b"]
    ], { key: "surface", fs: 20, w: 360, cls: "pp-lbl-strong", from: sfrom, leader: true });
    return p.finish(plate);
  }

  // ===========================================================================
  // 14. projection_shadow: 平面の上の立体的な山を、片方の軸へ押しつぶした影
  // ===========================================================================
  //
  // 斜めから見た床（横 = 見たい量 kept・奥行き = 見ない量 hidden）の上に、領域の山。
  // 床の手前の壁に、奥行き方向へ足し合わせた影（1 次元の山）を描く。

  var PS_REGIONS = ["banana", "wedge", "ellipse"];

  function psDensity(region, shifted) {
    function gauss(dk, dh, sa, sb, ang) {
      var c = Math.cos(ang), s = Math.sin(ang);
      var a = dk * c + dh * s, b = -dk * s + dh * c;
      return Math.exp(-0.5 * (a * a / (sa * sa) + b * b / (sb * sb)));
    }
    function edge(h) { return clamp((h - 0.04) / 0.08, 0, 1) * clamp((0.96 - h) / 0.08, 0, 1); }
    if (region === "banana") {
      return shifted ? function (k, h) {
        // 尾根は手前ほど見ない量の向きに寝ていて（影が 1 か所に積もる）、奥で急に曲がる。頂上は奥の少し高い所。
        // 頂上の真下の影は裾の途中になり、こぶを作らない（影は一こぶで、本当の値の側へ長い裾を引く）。
        var kr = 0.2 + 0.6 * Math.pow(h, 3.5), a = 0.72 + 0.28 * Math.exp(-Math.pow((h - 0.82) / 0.18, 2));
        var sw = 0.05 + 0.02 * h;
        return a * Math.exp(-Math.pow(k - kr, 2) / (2 * sw * sw)) * edge(h);
      } : function (k, h) {
        var kr = 0.42 + 1.05 * Math.pow(h - 0.5, 2), a = 0.55 + 0.45 * Math.exp(-Math.pow((h - 0.5) / 0.2, 2));
        return a * Math.exp(-Math.pow(k - kr, 2) / (2 * 0.06 * 0.06)) * edge(h);
      };
    }
    if (region === "wedge") {
      return function (k, h) {
        var sg = 0.028 + 0.16 * h;
        var k0 = shifted ? 0.24 + 0.5 * h : 0.5;
        var mass = shifted ? 0.3 + 1.3 * h : 1;
        return 0.03 / sg * mass * Math.exp(-Math.pow(k - k0, 2) / (2 * sg * sg)) * edge(h);
      };
    }
    return shifted ? function (k, h) {
      // 傾いた楕円で、片端（小さい側）が高く細い山、反対側は低いが見ない量の向きに広い。頂上（本当の値）は
      // 高い端に、片方へ足し合わせた影の頂上は広い側に来る（影の頂上が本当の値からずれる）。
      var hc = 0.5 + 0.55 * (k - 0.5);
      var env = Math.exp(-Math.pow((k - 0.5) / 0.24, 2));
      var amp = 0.55 + 0.45 * Math.exp(-Math.pow((k - 0.3) / 0.09, 2));
      var sw = 0.025 + 0.2 * Math.pow(clamp(k, 0, 1), 1.6);
      return env * amp * Math.exp(-Math.pow(h - hc, 2) / (2 * sw * sw)) * edge(h);
    } : function (k, h) {
      return gauss(k - 0.48, h - 0.5, 0.21, 0.07, 0.62);
    };
  }

  function renderProjectionShadow(spec, plate) {
    var region = PS_REGIONS.indexOf(spec.region) >= 0 ? spec.region : "ellipse";
    var shifted = spec.shift === "shifted";
    var dfn0 = psDensity(region, shifted);
    // shift_direction = "higher": 影の山の頂上が本当の値より軸の大きい側（右）に来るよう、領域を左右反転する。
    // 領域の型ごとに元の向きが違う（banana は影の頂上が小さい側、wedge・ellipse は大きい側）ので、
    // 元の向きを測ってから、求める向き（既定 lower）と逆なら反転する。
    var flipK = false;
    if (shifted) {
      var want = spec.shift_direction === "higher" ? 1 : -1;
      var mk = 0, mbest = -1, gk = 0, gbest = -1;
      for (var oi = 0; oi <= 56; oi++) {
        var msum = 0;
        for (var oj = 0; oj <= 44; oj++) {
          var ov = dfn0(oi / 56, oj / 44);
          msum += ov;
          if (ov > mbest) { mbest = ov; mk = oi / 56; }
        }
        if (msum > gbest + 1e-12) { gbest = msum; gk = oi / 56; }
      }
      var have = gk > mk + 1e-9 ? 1 : gk < mk - 1e-9 ? -1 : 0;
      flipK = have !== 0 && have !== want;
    }
    var dfn = flipK ? function (k, h) { return dfn0(1 - k, h); } : dfn0;
    var NK = 56, NH = 44, i, j;
    var D = [], dmax = 0;
    for (i = 0; i <= NK; i++) {
      D.push([]);
      for (j = 0; j <= NH; j++) { var v = dfn(i / NK, j / NH); D[i].push(v); dmax = Math.max(dmax, v); }
    }
    var mode = [0, 0], best = -1, marg = [], mmax = 0;
    for (i = 0; i <= NK; i++) {
      var sm = 0;
      for (j = 0; j <= NH; j++) {
        D[i][j] /= dmax;
        sm += D[i][j];
        if (D[i][j] > best) { best = D[i][j]; mode = [i / NK, j / NH]; }
      }
      marg.push(sm); mmax = Math.max(mmax, sm);
    }
    var kPeak = 0;
    for (i = 0; i <= NK; i++) if (marg[i] >= mmax - 1e-9) { kPeak = i / NK; break; }
    if (!shifted) kPeak = mode[0];
    function dAt(k, hh) {
      var x = clamp(k, 0, 1) * NK, y = clamp(hh, 0, 1) * NH;
      var i0 = Math.min(NK - 1, Math.floor(x)), j0 = Math.min(NH - 1, Math.floor(y));
      var fx = x - i0, fy = y - j0;
      return D[i0][j0] * (1 - fx) * (1 - fy) + D[i0 + 1][j0] * fx * (1 - fy) + D[i0][j0 + 1] * (1 - fx) * fy + D[i0 + 1][j0 + 1] * fx * fy;
    }
    function mAt(k) {
      var x = clamp(k, 0, 1) * NK, i0 = Math.min(NK - 1, Math.floor(x)), fx = x - i0;
      return (marg[i0] * (1 - fx) + marg[i0 + 1] * fx) / mmax;
    }
    var X0 = 120, KW = 560, HD = 230, HY = 190, YF = 400, ZS = 176;
    var WB = 590, WH = 118;
    var hPic = 660;
    // 舞台（16:9）の「wide」: 奥行きと山の高さを詰めて横長に（同じ構図のまま縦を 15% ほど低く）。
    var wideLayout = isObj(plate) && plate._pp_layout === "wide";
    if (wideLayout) { X0 = 104; KW = 600; HD = 250; HY = 150; YF = 330; ZS = 150; WB = 505; WH = 104; hPic = 566; }
    function P(k, hh, z) { return [X0 + k * KW + hh * HD, YF - hh * HY - z * ZS]; }
    var h = hPic;
    var p = newPic(h, "projection_shadow");
    var M = mx(p);
    // ---- 床の板（上面・手前の壁・右の側面） ----
    var slab = p.add(p.svg, "g", { "class": "pp-m-slab" });
    var F0 = P(0, 0, 0), F1 = P(1, 0, 0), B1 = P(1, 1, 0), B0 = P(0, 1, 0);
    p.add(slab, "polygon", { "class": "pp-m-face", points: ptsAttr([F1, B1, [B1[0], B1[1] + (WB + 8 - YF)], [F1[0], WB + 8]]), style: shadeStyle(0.5) });
    p.add(slab, "polygon", { "class": "pp-m-floorplane", points: ptsAttr([F0, F1, B1, B0]) });
    p.add(slab, "polygon", { "class": "pp-m-ov", points: ptsAttr([F0, F1, B1, B0]), fill: M.faceDim });
    for (var gk = 2; gk < 10; gk += 2) {
      var a1 = P(gk / 10, 0, 0), a2 = P(gk / 10, 1, 0), b1 = P(0, gk / 10, 0), b2 = P(1, gk / 10, 0);
      p.add(slab, "line", { "class": "pp-m-gridline", x1: n1(a1[0]), y1: n1(a1[1]), x2: n1(a2[0]), y2: n1(a2[1]) });
      p.add(slab, "line", { "class": "pp-m-gridline", x1: n1(b1[0]), y1: n1(b1[1]), x2: n1(b2[0]), y2: n1(b2[1]) });
    }
    // 床に落ちた山の足跡（濃さの段）。
    var fp = p.add(slab, "g", { "class": "pp-m-footprint" });
    var FN = 40;
    for (i = 0; i < FN; i++) for (j = 0; j < FN; j++) {
      var dv = dAt((i + 0.5) / FN, (j + 0.5) / FN);
      if (dv < 0.06) continue;
      p.add(fp, "polygon", { "class": "pp-m-footcell", "fill-opacity": n1(Math.min(0.5, 0.12 + dv * 0.5) * 100) / 100,
        points: ptsAttr([P(i / FN, j / FN, 0), P((i + 1) / FN, j / FN, 0), P((i + 1) / FN, (j + 1) / FN, 0), P(i / FN, (j + 1) / FN, 0)]) });
    }
    p.add(slab, "polygon", { "class": "pp-m-edge", points: ptsAttr([F0, F1, B1, B0]) });
    // 手前の壁（影を映す面）
    p.add(slab, "rect", { "class": "pp-m-wallface", x: F0[0], y: YF, width: KW, height: WB + 8 - YF });
    p.add(slab, "rect", { "class": "pp-m-edge", x: F0[0], y: YF, width: KW, height: WB + 8 - YF });
    // ---- 影へ押しつぶす向き（床の上の矢印）: 山の下を通るので、山より先に描く ----
    var shadowParts1 = p.part("shadow", "neutral", "pp-m-shadow pp-hbo");
    var sk = [];
    for (i = 0; i <= NK; i += 1) if (marg[i] / mmax > 0.3) sk.push(i / NK);
    var picks = [];
    // 補助線（押しつぶす矢印・落とし線）は 3 本だけ（主役 = 山・影・本当の値・ずれを濃く見せる）。
    if (sk.length) for (var pi = 0; pi < 3; pi++) picks.push(sk[Math.round(pi * (sk.length - 1) / 2)]);
    function ridgeH(k) {
      var bh = 0, bv = -1;
      for (var jj = 0; jj <= NH; jj++) { var vv2 = dAt(k, jj / NH); if (vv2 > bv) { bv = vv2; bh = jj / NH; } }
      return bh;
    }
    for (var pk = 0; pk < picks.length; pk++) {
      var kk = picks[pk], hh0 = ridgeH(kk);
      var s0 = P(kk, hh0, 0), s1 = P(kk, 0.02, 0);
      p.add(shadowParts1, "line", { "class": "pp-m-squash", x1: n1(s0[0]), y1: n1(s0[1]), x2: n1(s1[0] + 6), y2: n1(s1[1] - 5) });
      p.head(shadowParts1, s1[0], s1[1], Math.atan2(s1[1] - s0[1], s1[0] - s0[0]), 12, "pp-m-squashhead");
    }
    // 本当の値の印（床の上・山の下）と床の上の補助線
    var hasTrue = !!trim(spec.true_label);
    var tg1 = null;
    if (hasTrue) {
      tg1 = p.part("true", "neutral", "pp-m-true");
      var mf = P(mode[0], mode[1], 0), me = P(mode[0], 0, 0);
      p.add(tg1, "line", { "class": "pp-m-trueguide", x1: n1(mf[0]), y1: n1(mf[1]), x2: n1(me[0]), y2: n1(me[1]) });
      p.add(tg1, "ellipse", { "class": "pp-m-truering", cx: n1(mf[0]), cy: n1(mf[1]), rx: 12, ry: 5 });
    }
    // ---- 山（網目の面・奥から手前へ） ----
    var rg = p.part("region", "neutral", "pp-m-region");
    var GN = 84, GH = 56;
    var L = [-0.55, -0.42, 0.72], LL = Math.sqrt(L[0] * L[0] + L[1] * L[1] + L[2] * L[2]);
    for (j = GH - 1; j >= 0; j--) {
      for (i = 0; i < GN; i++) {
        var k0 = i / GN, k1 = (i + 1) / GN, h0 = j / GH, h1 = (j + 1) / GH;
        var z00 = dAt(k0, h0), z10 = dAt(k1, h0), z11 = dAt(k1, h1), z01 = dAt(k0, h1);
        if (Math.max(z00, z10, z11, z01) < 0.025) continue;
        var dzk = ((z10 + z11) - (z00 + z01)) / 2 / (k1 - k0) * 0.95 * ZS / KW;
        var dzh = ((z01 + z11) - (z00 + z10)) / 2 / (h1 - h0) * 0.95 * ZS / 300;
        var nx = -dzk, ny = -dzh, nz = 1, nl = Math.sqrt(nx * nx + ny * ny + 1);
        var dot = (nx * L[0] + ny * L[1] + nz * L[2]) / (nl * LL);
        var zc = (z00 + z10 + z11 + z01) / 4;
        var bb = clamp(0.2 + 0.85 * Math.max(0, dot) - 0.12 * zc, 0, 1);
        p.add(rg, "polygon", { "class": "pp-m-face pp-m-mesh pp-m-regionface", style: shadeStyle(bb), "stroke-width": n1(0.25 + 0.35 * (1 - h0)),
          points: ptsAttr([P(k0, h0, z00 * 0.95), P(k1, h0, z10 * 0.95), P(k1, h1, z11 * 0.95), P(k0, h1, z01 * 0.95)]) });
      }
    }
    var summit = P(mode[0], mode[1], 0.95);
    p.avoid(summit[0] - 70, summit[1] - 10, summit[0] + 70, YF);
    // ---- 壁の影（1 次元の山）と、上から下ろす投影の線 ----
    var shadowParts2 = p.part("shadow", "neutral", "pp-m-shadow pp-hbo");
    var curve = [];
    for (i = 0; i <= 120; i++) { var kc = i / 120; curve.push([X0 + kc * KW, WB - mAt(kc) * WH]); }
    var fill = curve.slice();
    fill.push([X0 + KW, WB]); fill.push([X0, WB]);
    p.add(shadowParts2, "polygon", { "class": "pp-m-shadowfill pp-hb", points: ptsAttr(fill) });
    p.add(shadowParts2, "path", { "class": "pp-m-shadowline", d: pathD(curve) });
    for (var pk2 = 0; pk2 < picks.length; pk2++) {
      var xk = X0 + picks[pk2] * KW;
      p.add(shadowParts2, "line", { "class": "pp-m-drop", x1: n1(xk), y1: YF + 4, x2: n1(xk), y2: n1(WB - mAt(picks[pk2]) * WH) });
    }
    var xp = X0 + kPeak * KW, yp = WB - mAt(kPeak) * WH;
    p.add(shadowParts2, "circle", { "class": "pp-m-peakdot", cx: n1(xp), cy: n1(yp), r: 6 });
    p.avoidPath(curve, 10);
    p.avoid(X0, WB - 30, X0 + KW, WB);
    // 見たい量の軸（壁の下の縁）と見ない量の軸（床の左の縁）
    var axg = p.add(p.svg, "g", { "class": "pp-m-axes" });
    p.arrow(axg, X0 - 2, WB, X0 + KW + 34, WB, { w: 2.4, head: 13, cls: "pp-axis-line", headCls: "pp-axis-head" });
    p.arrow(axg, F0[0] - 16, F0[1] - 2, B0[0] - 14, B0[1] - 2, { w: 2.4, head: 13, cls: "pp-axis-line", headCls: "pp-axis-head" });
    p.avoid(F0[0] - 22, B0[1], B0[0] - 6, F0[1]);
    // ---- 本当の値（山頂の旗・壁の縦線）とずれ ----
    var xt = X0 + mode[0] * KW;
    if (hasTrue) {
      var tg2 = p.part("true", "neutral", "pp-m-true");
      p.add(tg2, "line", { "class": "pp-m-pole", x1: n1(summit[0]), y1: n1(summit[1] - 2), x2: n1(summit[0]), y2: n1(summit[1] - 40) });
      p.add(tg2, "polygon", { "class": "pp-m-flag", points: ptsAttr([[summit[0], summit[1] - 40], [summit[0] + 22, summit[1] - 33], [summit[0], summit[1] - 26]]) });
      p.add(tg2, "line", { "class": "pp-m-trueline", x1: n1(xt), y1: YF + 2, x2: n1(xt), y2: WB + 10 });
      p.add(tg2, "polygon", { "class": "pp-m-flag", points: ptsAttr([[xt, WB + 2], [xt - 8, WB + 16], [xt + 8, WB + 16]]) });
      p.avoid(xt - 4, WB - mAt(mode[0]) * WH - 4, xt + 4, WB + 16);
      p.avoid(summit[0] - 2, summit[1] - 44, summit[0] + 26, summit[1]);
    }
    var shiftY = Math.min(yp, WB - mAt(mode[0]) * WH) - 24;
    if (shifted) {
      var sg2 = p.part("shift", "neutral", "pp-m-shiftg");
      if (Math.abs(xp - xt) > 18) {
        p.arrow(sg2, xt, shiftY, xp, shiftY, { w: 3.4, head: 14, both: true, cls: "pp-m-shiftline", headCls: "pp-m-shifthead" });
        p.add(sg2, "line", { "class": "pp-m-drop", x1: n1(xp), y1: n1(yp), x2: n1(xp), y2: n1(shiftY) });
      }
      p.avoid(Math.min(xt, xp), shiftY - 6, Math.max(xt, xp), shiftY + 6);
      var rightward = xp > xt;
      if (trim(spec.shift_label)) p.place(spec.shift_label, [[(xt + xp) / 2, shiftY - 10, "c", "b"],
        [rightward ? xp + 6 : xp - 6, shiftY - 10, rightward ? "l" : "r", "b"], [rightward ? xp + 18 : xp - 18, shiftY, rightward ? "l" : "r", "m"],
        [rightward ? xt - 6 : xt + 6, shiftY - 10, rightward ? "r" : "l", "b"]], { key: "shift", fs: 19, w: 300, cls: "pp-lbl-strong pp-lbl-boxed" });
    }
    // ---- 名前 ----
    p.place(spec.kept_label, [[X0 + KW + 40, WB, "l", "m"], [X0 + KW, WB + 14, "r", "t"]], { fs: 19, w: 220, cls: "pp-lbl-axis" });
    p.place(spec.hidden_label, [[B0[0] - 22, B0[1] - 6, "r", "b"], [B0[0] - 18, B0[1] - 8, "c", "b"],
      [(B0[0] + F0[0]) / 2 - 40, (B0[1] + F0[1]) / 2, "r", "m"], [B0[0] - 70, B0[1] - 30, "r", "b"]], { fs: 19, w: 230, cls: "pp-lbl-axis" });
    if (hasTrue) {
      p.place(spec.true_label, [[xt, WB + 22, "c", "t"], [xt - 12, WB + 22, "r", "t"], [xt + 12, WB + 22, "l", "t"]], { key: "true", fs: 19, w: 220, cls: "pp-lbl-strong" });
    }
    var mid = curve[Math.round(curve.length * 0.15)];
    p.place(spec.shadow_label, [
      [X0 + 10, YF + 10, "l", "t"], [X0 + KW - 10, YF + 10, "r", "t"], [X0 + KW + 40, WB - 40, "l", "b"], [X0 + KW / 2, h - 8, "c", "b"]
    ], { key: "shadow", fs: 19, w: 260, cls: "pp-lbl-strong" });
    p.place(spec.region_label || "", [
      [summit[0] + 90, summit[1] - 30, "l", "m"], [summit[0] - 90, summit[1] - 30, "r", "m"], [summit[0], summit[1] - 60, "c", "b"], [940, 60, "r", "t"]
    ], { key: "region", fs: 19, w: 260, cls: "pp-lbl-strong", from: [summit[0], summit[1] + 10], leader: true });
    return p.finish(plate);
  }

  // ===========================================================================
  // 17. model_knobs: 理論の模型 = 立体の計器盤の箱。左からデータが入り、右へ推定が出る。盤面につまみ。
  // ===========================================================================
  //
  // free = 回転の矢印つきで自由に回る、fixed_by_theory = 留め金と錠で固定、absorbs_data = 入力の流れの
  // 一部がそのつまみへ吸い込まれる（細い流れ）。吸い込むつまみがあるほど、出ていく推定の流れは細る。

  var KNOB_STATES = ["free", "fixed_by_theory", "absorbs_data"];

  function renderModelKnobs(spec, plate) {
    var machines = arr(spec.machines).slice(0, 2);
    need(machines.length >= 1);
    var nm = machines.length;
    var cmp = trim(spec.compare_label);
    var BX = 262, BW = 488, PH = 150, DEPTH = 44;
    var p0 = newPic(100, "model_knobs");
    var rows = [];
    for (var m = 0; m < nm; m++) {
      var mc = machines[m];
      need(isObj(mc));
      var knobs = arr(mc.knobs).slice(0, 6);
      need(knobs.length >= 1);
      var sp = BW / knobs.length;
      var lh = 0;
      for (var k = 0; k < knobs.length; k++) {
        need(isObj(knobs[k]));
        lh = Math.max(lh, p0.estimate(knobs[k].label, 19, (sp - 10) * 0.82).h);
      }
      rows.push({ mc: mc, knobs: knobs, sp: sp, lh: lh, h: 40 + DEPTH * 0.52 + PH + 12 + lh + 16 });
    }
    // 舞台（16:9）の「wide」: 2 台を左右に並べる（つまみが 5 個以上ある台は幅が足りないので上下のまま）。
    var maxK = 0;
    for (var mk = 0; mk < nm; mk++) maxK = Math.max(maxK, rows[mk].knobs.length);
    if (nm === 2 && maxK <= 4 && isObj(plate) && plate._pp_layout === "wide") return renderKnobsWide(machines, cmp, spec, plate, p0, PH, DEPTH);
    var GAP = nm > 1 ? (cmp ? 76 : 34) : 0;
    var h = 14;
    for (var r0 = 0; r0 < nm; r0++) h += rows[r0].h;
    h = Math.ceil(h + GAP + 8);
    var p = newPic(h, "model_knobs");
    mx(p);
    var y = 14;
    var mids = [];
    for (var r = 0; r < nm; r++) {
      var top = y + 40 + DEPTH * 0.52;
      drawMachine(p, rows[r], r, BX, top, BW, PH, DEPTH, spec);
      mids.push([y, top + PH + 12 + rows[r].lh]);
      y += rows[r].h + GAP;
    }
    if (nm > 1) {
      var midY = (mids[0][1] + 8 + mids[1][0]) / 2 + 4;
      var cg = cmp ? p.part("compare", "neutral", "pp-m-compare") : p.add(p.svg, "g", { "class": "pp-m-compare" });
      p.add(cg, "line", { "class": "pp-m-divider", x1: 40, y1: n1(midY), x2: 960, y2: n1(midY) });
      if (cmp) p.label(cmp, 500, midY, { key: "compare", fs: 19, w: 600, cls: "pp-lbl-boxed pp-lbl-strong" });
    }
    return p.finish(plate);
  }

  function renderKnobsWide(machines, cmp, spec, plate, p0, PH, DEPTH) {
    var BW = 318, rows = [], lh = 0;
    for (var m = 0; m < 2; m++) {
      var knobs = arr(machines[m].knobs).slice(0, 6);
      var sp = BW / knobs.length;
      for (var k = 0; k < knobs.length; k++) lh = Math.max(lh, p0.estimate(knobs[k].label, 19, (sp - 10) * 0.82).h);
      rows.push({ mc: machines[m], knobs: knobs, sp: sp });
    }
    var top = 14 + 34 + 40 + DEPTH * 0.52;
    var h = Math.ceil(top + PH + 12 + lh + (cmp ? 70 : 16));
    var p = newPic(h, "model_knobs");
    mx(p);
    for (var r = 0; r < 2; r++) {
      rows[r].lh = lh;
      var ox = r * 500;
      drawMachine(p, rows[r], r, ox + 92, top, BW, PH, DEPTH, spec, { x0: ox + 8, x1: ox + 494, wide: true, last: r === 1 });
    }
    var cg = cmp ? p.part("compare", "neutral", "pp-m-compare") : p.add(p.svg, "g", { "class": "pp-m-compare" });
    p.add(cg, "line", { "class": "pp-m-divider", x1: 500, y1: 52, x2: 500, y2: n1(top + PH + 12 + lh) });
    if (cmp) {
      var yb = h - 30;
      p.arrow(cg, 150, yb, 850, yb, { w: 3, head: 13, both: true, cls: "pp-m-cmp-arrow", headCls: "pp-m-cmp-head" });
      p.label(cmp, 500, yb, { key: "compare", fs: 19, w: 600, cls: "pp-lbl-boxed pp-lbl-strong" });
    }
    return p.finish(plate);
  }

  function drawMachine(p, row, m, BX, top, BW, PH, DEPTH, spec, G) {
    G = G || { x0: 26, x1: 966, wide: false };
    var M = mx(p);
    var mkey = "machines/" + m;
    var knobs = row.knobs, n = knobs.length;
    var absorb = 0;
    for (var a = 0; a < n; a++) if (knobs[a].state === "absorbs_data") absorb += 1;
    var cy = top + PH / 2;
    var IN_W = 34;
    var OUT_W = Math.max(8, IN_W * (1 - 0.26 * absorb));
    // 入力の流れ（データ）: 左から箱の側面へ入る帯と、その中を流れる粒。
    var ig = p.part("input", "neutral", "pp-m-flow pp-m-inflow");
    var inPath = [[G.x0, cy], [BX - 4, cy]];
    p.add(ig, "path", { "class": "pp-m-flowband", d: pathD(inPath), "stroke-width": IN_W });
    p.add(ig, "path", { "class": "pp-m-flowedge", d: pathD(inPath), "stroke-width": IN_W + 3 });
    var rd = rng(SEED + 40 + m);
    for (var d = 0; d < 22; d++) {
      var dx = G.x0 + 8 + rd() * (BX - G.x0 - 44), dy = cy + (rd() - 0.5) * (IN_W - 10);
      p.add(ig, "circle", { "class": "pp-m-datadot", cx: n1(dx), cy: n1(dy), r: n1(2 + rd() * 1.6) });
    }
    p.head(ig, BX + 6, cy, 0, 22, "pp-m-flowhead");
    // 箱（計器盤）: 上面・右の側面・正面。正面の盤はわずかに凹んだ板。
    var bg = p.part(mkey, "neutral", "pp-m-machine pp-hbo");
    var b = box3(p, bg, BX, top, BW, PH, DEPTH, { base: "pp-m-metal" });
    p.add(bg, "rect", { "class": "pp-m-panel pp-hb", x: BX + 10, y: n1(top + 10), width: BW - 20, height: PH - 20, rx: 8 });
    p.add(bg, "rect", { "class": "pp-m-ov", x: BX + 10, y: n1(top + 10), width: BW - 20, height: PH - 20, rx: 8, fill: M.faceDim, opacity: 0.8 });
    for (var sc = 0; sc < 4; sc++) p.add(bg, "circle", { "class": "pp-m-screw", cx: n1(sc % 2 ? BX + BW - 6 : BX + 6), cy: n1(sc < 2 ? top + 6 : top + PH - 6), r: 2.6 });
    p.label(row.mc.label, BX + 4, top - DEPTH * 0.52 - 8, { key: mkey, ax: "l", ay: "b", fs: 20, w: 520, cls: "pp-lbl-strong" });
    // 吸い込まれる細い流れ（盤の手前を通ってつまみへ）。
    var kx = function (i) { return BX + row.sp * (i + 0.5); };
    var ky = top + PH * 0.44;
    var KR = Math.min(30, row.sp / 2 - 12);
    for (var s = 0; s < n; s++) {
      if (knobs[s].state !== "absorbs_data") continue;
      var sg = p.part(mkey + "/knobs/" + s, knobs[s].role, "pp-m-sip");
      var x1 = BX + 4, y1 = cy + 6, x2 = kx(s), y2 = ky + KR + 10;
      var dsip = "M" + n1(x1) + " " + n1(y1) + " C" + n1(x1 + 60) + " " + n1(top + PH - 8) + " " + n1(x2) + " " + n1(top + PH - 4) + " " + n1(x2) + " " + n1(y2 + 8);
      p.add(sg, "path", { "class": "pp-m-sipband", d: dsip });
      p.add(sg, "path", { "class": "pp-sk pp-nofill pp-m-sipline", d: dsip });
      p.head(sg, x2, y2, -PI / 2, 13, "pp-fk");
    }
    // 箱の中を通る 1 本の管: 入力 → つまみ（管に付いた弁）で調整 → 出力。吸い込みのあるつまみの先で管は細る。
    var pipe = p.add(p.svg, "g", { "class": "pp-m-pipeg" });
    var px0 = BX + 6, px1 = BX + BW - 6, pw0 = IN_W * 0.7;
    var segs = [], wcur = pw0;
    var xs0 = px0;
    for (var ps = 0; ps < n; ps++) {
      var xk = kx(ps);
      segs.push([xs0, xk, wcur]);
      if (knobs[ps].state === "absorbs_data") wcur = Math.max(6, wcur - IN_W * 0.7 * 0.26);
      xs0 = xk;
    }
    segs.push([xs0, px1, wcur]);
    for (var sgi = 0; sgi < segs.length; sgi++) {
      p.add(pipe, "line", { "class": "pp-m-pipe-in", x1: n1(segs[sgi][0]), y1: n1(ky), x2: n1(segs[sgi][1]), y2: n1(ky), "stroke-width": n1(segs[sgi][2]) });
    }
    p.add(pipe, "path", { "class": "pp-m-pipe-in", d: "M" + n1(BX - 2) + " " + n1(cy) + " C" + n1(BX + 4) + " " + n1(cy) + " " + n1(BX + 2) + " " + n1(ky) + " " + n1(px0 + 4) + " " + n1(ky), "stroke-width": n1(pw0) });
    p.add(pipe, "path", { "class": "pp-m-pipe-in", d: "M" + n1(px1 - 4) + " " + n1(ky) + " C" + n1(px1 + 6) + " " + n1(ky) + " " + n1(px1) + " " + n1(cy) + " " + n1(BX + BW + 2) + " " + n1(cy), "stroke-width": n1(wcur) });
    bg.appendChild(pipe);
    // つまみ（立体の円筒 + 目盛り）。
    for (var i = 0; i < n; i++) {
      var kn = knobs[i];
      var st = KNOB_STATES.indexOf(kn.state) >= 0 ? kn.state : "free";
      var key = mkey + "/knobs/" + i;
      var kg = p.part(key, kn.role, "pp-m-knob pp-m-knob-" + st);
      var x = kx(i);
      // 目盛り（270° の弧に短い線）
      for (var t = 0; t <= 10; t++) {
        var ta = PI * 0.75 + t * PI * 1.5 / 10, r1 = KR + 6, r2 = KR + (t % 5 === 0 ? 13 : 10);
        p.add(kg, "line", { "class": "pp-m-tick", x1: n1(x + Math.cos(ta) * r1), y1: n1(ky + Math.sin(ta) * r1), x2: n1(x + Math.cos(ta) * r2), y2: n1(ky + Math.sin(ta) * r2) });
      }
      // 円筒の側面（下へ少し厚み）と上面
      p.add(kg, "ellipse", { "class": "pp-m-castshadow", cx: n1(x + 5), cy: n1(ky + 9), rx: n1(KR), ry: n1(KR * 0.95) });
      p.add(kg, "rect", { "class": "pp-fk", x: n1(x - KR), y: n1(ky), width: n1(2 * KR), height: 8 });
      p.add(kg, "ellipse", { "class": "pp-fk", cx: n1(x), cy: n1(ky + 8), rx: n1(KR), ry: n1(KR) });
      p.add(kg, "ellipse", { "class": "pp-m-ov", cx: n1(x), cy: n1(ky + 8), rx: n1(KR), ry: n1(KR), fill: M.sh });
      p.add(kg, "circle", { "class": "pp-fkb pp-sk", "stroke-width": 2.6, cx: n1(x), cy: n1(ky), r: n1(KR) });
      p.add(kg, "circle", { "class": "pp-m-ov", cx: n1(x), cy: n1(ky), r: n1(KR), fill: M.hl, opacity: 0.8 });
      // 握りの溝と指針
      for (var gr = 0; gr < 12; gr++) {
        var ga = gr * PI / 6;
        p.add(kg, "line", { "class": "pp-sk pp-m-grip", x1: n1(x + Math.cos(ga) * (KR - 5)), y1: n1(ky + Math.sin(ga) * (KR - 5)), x2: n1(x + Math.cos(ga) * (KR - 1)), y2: n1(ky + Math.sin(ga) * (KR - 1)) });
      }
      var pa = st === "fixed_by_theory" ? -PI / 2 : -PI / 2 + (i % 2 ? 0.9 : -0.7);
      p.add(kg, "line", { "class": "pp-sk pp-m-pointer", x1: n1(x), y1: n1(ky), x2: n1(x + Math.cos(pa) * (KR - 6)), y2: n1(ky + Math.sin(pa) * (KR - 6)) });
      p.add(kg, "circle", { "class": "pp-fk", cx: n1(x), cy: n1(ky), r: 3.6 });
      if (st === "free") {
        // 回転の矢印（つまみのまわりの弧・両向き）
        var ra = Math.min(KR + 18, row.sp / 2 - 3), a0 = -PI * 0.86, a1 = -PI * 0.14;
        var arc = [];
        for (var q = 0; q <= 14; q++) { var aa = a0 + (a1 - a0) * q / 14; arc.push([x + Math.cos(aa) * ra, ky + Math.sin(aa) * ra]); }
        polyArrow(p, kg, arc, { cls: "pp-sk", headCls: "pp-fk", w: 2.8, head: 11, both: true });
      } else if (st === "fixed_by_theory") {
        // 留め金（つまみをまたぐ帯）と錠
        p.add(kg, "rect", { "class": "pp-m-clamp", x: n1(x - KR - 7), y: n1(ky - 5), width: n1(2 * KR + 14), height: 10, rx: 3 });
        p.add(kg, "circle", { "class": "pp-m-clampbolt", cx: n1(x - KR - 2), cy: n1(ky), r: 2.6 });
        p.add(kg, "circle", { "class": "pp-m-clampbolt", cx: n1(x + KR + 2), cy: n1(ky), r: 2.6 });
        var lx = x + KR * 0.72, ly = ky - KR - 4;
        p.add(kg, "path", { "class": "pp-m-shackle", d: "M" + n1(lx - 6) + " " + n1(ly) + " L" + n1(lx - 6) + " " + n1(ly - 7) + " A6 6 0 0 1 " + n1(lx + 6) + " " + n1(ly - 7) + " L" + n1(lx + 6) + " " + n1(ly) });
        p.add(kg, "rect", { "class": "pp-m-lock", x: n1(lx - 10), y: n1(ly - 1), width: 20, height: 15, rx: 3 });
        p.add(kg, "circle", { "class": "pp-m-keyhole", cx: n1(lx), cy: n1(ly + 6), r: 2.2 });
      }
      p.label(kn.label, x, top + PH + 12, { key: key, role: kn.role, ay: "t", fs: 19, w: row.sp - 10, cls: "pp-lbl-strong" });
    }
    // 出力の流れ（推定）: 箱の右の側面から出る帯。吸い込まれた分だけ細い。
    var og = p.part("output", "neutral", "pp-m-flow pp-m-outflow");
    var ox0 = BX + BW + b.dx * 0.5, oy = cy - b.dy * 0.5;
    var hsz = Math.max(16, OUT_W * 0.9 + 10);
    p.add(og, "path", { "class": "pp-m-flowband pp-m-outband", d: pathD([[ox0, oy], [G.x1 - hsz * 0.8, oy]]), "stroke-width": n1(OUT_W) });
    p.add(og, "path", { "class": "pp-m-flowedge", d: pathD([[ox0, oy], [G.x1 - hsz * 0.8, oy]]), "stroke-width": n1(OUT_W + 3) });
    p.head(og, G.x1, oy, 0, hsz, "pp-m-flowhead pp-m-outhead");
    // 入力・出力の名前（2 台なら上の台だけに付ける）
    if (G.wide) {
      // 横並び: 入力の名前は左上、出力の名前は右上に 1 つずつ（帯の短い左右の端には置かない）。
      if (m === 0) p.label(spec.input_label, G.x0, 14, { key: "input", ax: "l", ay: "t", fs: 19, w: 420, cls: "pp-lbl-strong pp-lbl-inflowname" });
      if (G.last) p.label(spec.output_label, 988, 14, { key: "output", ax: "r", ay: "t", fs: 19, w: 420, cls: "pp-lbl-strong pp-lbl-outflowname" });
    } else if (m === 0) {
      p.label(spec.input_label, G.x0, cy - IN_W / 2 - 10, { key: "input", ax: "l", ay: "b", fs: 19, w: BX - 40, cls: "pp-lbl-strong" });
      p.label(spec.output_label, 966, oy - Math.max(OUT_W, 18) / 2 - 12, { key: "output", ax: "r", ay: "b", fs: 19, w: 970 - ox0 - 6, cls: "pp-lbl-strong" });
    }
  }

  PP.registerPicture("particle_decay", renderParticleDecay, { group: "matter", wide: true });
  PP.registerPicture("model_knobs", renderModelKnobs, { group: "matter", wide: true });
  PP.registerPicture("apparatus", renderApparatus, { group: "matter", wide: false });
  PP.registerPicture("landscape_surface", renderLandscapeSurface, { group: "matter", wide: false });
  PP.registerPicture("projection_shadow", renderProjectionShadow, { group: "matter", wide: true });
  PP.registerPicture("collision_event", renderCollisionEvent, { group: "matter", wide: false });
})(typeof window !== "undefined" ? window : this);
