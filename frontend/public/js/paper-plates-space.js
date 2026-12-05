/*
 * paper-plates-space.js — 論文の図解の絵の型（空間・宇宙の構造）。共有レンダラ paper-plates.js の登録口
 * window.PaperPlates.registerPicture(type, fn, {group, wide}) に描画関数を足す（設計書 §19・§20）。ES5。
 * 読み込み順は 核 → chart → space → matter。
 *
 * 型（契約 pv_v3 の A. 9 種）: curved_space / expanding_grid / structure_web / sightline_distortion /
 * point_tuples / nested_zoom / sky_shells / clump_anatomy / worldlines、追補 C の mesh_scales / fluid_response。
 *
 * 守ること（paper-plates.js と同じ）:
 *   - 文字は SVG に描かず、newPic のラベル（HTML・textContent・KaTeX）に置く。
 *   - 色は役割（target / nuisance / observable / neutral）にだけ結び付ける。地の絵（格子・網・箱）は中間色。
 *   - 部品のキー（data-pp-key）は backend の targets.enumerate_targets と同じ文字列。条件付きのキーは
 *     条件を満たすときだけ付ける。
 *   - 乱数は種つき rng だけ（同じ仕様からは同じ絵）。軸に数値の目盛りを描かない。
 *   - 立体は 1 つの透視カメラ（camera）で投影し、奥ほど細く・淡く描く。陰影は radialGradient /
 *     linearGradient（色は CSS 変数をクラスで当てる。ライト・ダークの両方で読める）。
 */
(function (root) {
  "use strict";
  var PP = root.PaperPlates;
  if (!PP || !PP.registerPicture || !PP.pic) return;

  var P = PP.pic;
  var newPic = P.newPic, need = P.need, roleClass = P.roleClass, roleOf = P.roleOf, rng = P.rng;
  var pathD = P.pathD, arr = P.arr, str = P.str, isObj = P.isObj, textUnits = P.textUnits, svgEl = P.svgEl;

  var SEED = 20261120;
  var TAU = Math.PI * 2;

  function n1(v) { return Math.round(v * 10) / 10; }
  // 舞台（16:9 の動画）では plate._pp_layout === "wide"。縦長の型は、そのとき横長（縦 ÷ 横 0.45 前後）に組み替える。
  function isWide(plate) { return isObj(plate) && plate._pp_layout === "wide"; }
  // 部品の代表点（まとめのピンが刺さる所）。そのキーの g 全部に、SVG の座標で書く（既に書いてあれば上書きしない）。
  function setAnchor(p, key, x, y, force) {
    if (!key || !isFinite(x) || !isFinite(y)) return;
    var nodes = p.svg.querySelectorAll('[data-pp-key="' + key + '"]');
    for (var i = 0; i < nodes.length; i++) {
      if (!force && nodes[i].getAttribute("data-pp-anchor")) continue;
      nodes[i].setAttribute("data-pp-anchor", n1(x) + "," + n1(y));
    }
  }
  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
  function lerp(a, b, t) { return a + (b - a) * t; }
  function trim(s) { return str(s).replace(/^\s+|\s+$/g, ""); }
  function has(s) { return trim(s) !== ""; }
  function oneOf(v, list, dflt) { return list.indexOf(v) >= 0 ? v : dflt; }
  function ptsAttr(list) {
    var s = [];
    for (var i = 0; i < list.length; i++) s.push(n1(list[i][0]) + "," + n1(list[i][1]));
    return s.join(" ");
  }
  // 滑らかな曲線（Catmull-Rom → 3 次ベジエ）。
  function smoothD(pts, close) {
    if (pts.length < 3) return pathD(pts, close);
    var d = "M" + n1(pts[0][0]) + " " + n1(pts[0][1]);
    var n = pts.length;
    for (var i = 0; i < n - (close ? 0 : 1); i++) {
      var p0 = pts[(i - 1 + n) % n], p1 = pts[i], p2 = pts[(i + 1) % n], p3 = pts[(i + 2) % n];
      if (!close) {
        if (i === 0) p0 = p1;
        if (i + 2 >= n) p3 = p2;
      }
      var c1x = p1[0] + (p2[0] - p0[0]) / 6, c1y = p1[1] + (p2[1] - p0[1]) / 6;
      var c2x = p2[0] - (p3[0] - p1[0]) / 6, c2y = p2[1] - (p3[1] - p1[1]) / 6;
      d += " C" + n1(c1x) + " " + n1(c1y) + " " + n1(c2x) + " " + n1(c2y) + " " + n1(p2[0]) + " " + n1(p2[1]);
    }
    return close ? d + " Z" : d;
  }

  // ---------------------------------------------------------------------------
  // 透視カメラ。世界座標は x = 右、y = 奥、z = 上。カメラは手前上から原点を見下ろす（yaw で z 軸回り、
  // pitch で見下ろす角）。返す [sx, sy, d] の d は奥行き（大きいほど遠い）。
  // ---------------------------------------------------------------------------
  function camera(yaw, pitch, dist) {
    var cyw = Math.cos(yaw), syw = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    return function (x, y, z) {
      var x1 = x * cyw + y * syw;
      var y1 = -x * syw + y * cyw;
      var d = dist + y1 * cp - z * sp;
      return [x1 / d, -(y1 * sp + z * cp) / d, d];
    };
  }

  // 世界の見本点が rect（[x1, y1, x2, y2]）に収まるように、カメラの像を一様に拡大・平行移動する。
  // fixedScale を渡すと拡大率はそれに固定（並べた段で大きさを比べられる）。
  function fitView(cam, samples, rect, fixedScale) {
    var mnx = Infinity, mxx = -Infinity, mny = Infinity, mxy = -Infinity, mnd = Infinity, mxd = -Infinity;
    for (var i = 0; i < samples.length; i++) {
      var q = cam(samples[i][0], samples[i][1], samples[i][2]);
      mnx = Math.min(mnx, q[0]); mxx = Math.max(mxx, q[0]);
      mny = Math.min(mny, q[1]); mxy = Math.max(mxy, q[1]);
      mnd = Math.min(mnd, q[2]); mxd = Math.max(mxd, q[2]);
    }
    var rw = rect[2] - rect[0], rh = rect[3] - rect[1];
    var s = fixedScale || Math.min(rw / Math.max(1e-6, mxx - mnx), rh / Math.max(1e-6, mxy - mny));
    var ox = (rect[0] + rect[2]) / 2 - s * (mnx + mxx) / 2;
    var oy = (rect[1] + rect[3]) / 2 - s * (mny + mxy) / 2;
    var v = function (x, y, z) {
      var q = cam(x, y, z || 0);
      return [ox + q[0] * s, oy + q[1] * s, q[2]];
    };
    v.s = s;
    v.dmin = mnd; v.dmax = mxd;
    // 奥行きの割合（0 = 手前・1 = 奥）
    v.t = function (d) { return clamp((d - mnd) / Math.max(1e-6, mxd - mnd), 0, 1); };
    // 世界の長さ L を、奥行き d の所で画面の長さに
    v.len = function (L, d) { return L * s / d; };
    v.raw = { mnx: mnx, mxx: mxx, mny: mny, mxy: mxy };
    return v;
  }

  // ---------------------------------------------------------------------------
  // 陰影のグラデーション。色は CSS 変数（クラス pp-sv-c-*）で当てるので、役割の色はその役割の
  // クラスの g の中に置く（CSS 変数 --pp-k / --pp-kb が効く）。
  // ---------------------------------------------------------------------------
  // 「暗い宇宙の窓」の中を描いている間は p._svWin が真。窓の中のグラデーションは窓用の色
  // （CSS の .pp-sv-win が --pp-ink などを明るい版に置き換える）で別に定義する。
  function roleDefs(p, role) {
    p._svRole = p._svRole || {};
    var r = roleOf(role) + (p._svWin ? "-w" : "");
    if (!p._svRole[r]) p._svRole[r] = p.add(p.defs, "g", { "class": roleClass(role) + (p._svWin ? " pp-sv-win" : "") });
    return p._svRole[r];
  }
  function grad(p, role, kind, name, attrs, stops) {
    var id = p.uid("sv-" + name + "-" + roleOf(role) + (p._svWin ? "-w" : ""));
    p._svGrad = p._svGrad || {};
    if (p._svGrad[id]) return id;
    var a = { id: id };
    for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) a[k] = attrs[k];
    var g = p.add(roleDefs(p, role), kind, a);
    for (var i = 0; i < stops.length; i++) {
      p.add(g, "stop", { offset: stops[i][0], "class": stops[i][1], "stop-opacity": stops[i][2] == null ? 1 : stops[i][2] });
    }
    p._svGrad[id] = true;
    return id;
  }
  // 球（左上から光が当たる）。
  function ballGrad(p, role) {
    // 窓の中の球: 明るい光の点（中心が白く、縁が役割の色）
    if (p._svWin) return grad(p, role, "radialGradient", "ballw", { cx: "42%", cy: "38%", r: "64%", fx: "34%", fy: "30%" },
      [[0, "pp-sv-c-ink", 1], [0.35, "pp-sv-c-k", 1], [0.85, "pp-sv-c-kb", 1], [1, "pp-sv-c-kb", 1]]);
    return grad(p, role, "radialGradient", "ball", { cx: "40%", cy: "36%", r: "68%", fx: "30%", fy: "26%" },
      [[0, "pp-sv-c-surface", 1], [0.22, "pp-sv-c-kb", 1], [0.7, "pp-sv-c-k", 1], [1, "pp-sv-c-kd", 1]]);
  }
  // 淡い球（中身の透ける殻・明るい粒）。
  function lightBallGrad(p, role) {
    if (p._svWin) return grad(p, role, "radialGradient", "lballw", { cx: "50%", cy: "50%", r: "50%" },
      [[0, "pp-sv-c-ink", 1], [0.4, "pp-sv-c-ink", 0.9], [1, "pp-sv-c-k", 0.4]]);
    return grad(p, role, "radialGradient", "lball", { cx: "40%", cy: "36%", r: "70%", fx: "30%", fy: "26%" },
      [[0, "pp-sv-c-surface", 1], [0.55, "pp-sv-c-kb", 1], [1, "pp-sv-c-k", 0.75]]);
  }
  // 光る塊（中心が濃く、縁へ消える）。
  function glowGrad(p, role) {
    return grad(p, role, "radialGradient", "glow", { cx: "50%", cy: "50%", r: "50%" },
      [[0, "pp-sv-c-ink", 0.95], [0.18, "pp-sv-c-k", 0.75], [0.55, "pp-sv-c-k", 0.22], [1, "pp-sv-c-k", 0]]);
  }
  // 透ける大きな球（殻・塊の外形）。縁が濃く中が淡い。
  function shellGrad(p, role) {
    return grad(p, role, "radialGradient", "shell", { cx: "44%", cy: "40%", r: "62%", fx: "36%", fy: "30%" },
      [[0, "pp-sv-c-surface", 0.5], [0.62, "pp-sv-c-kb", 0.55], [0.92, "pp-sv-c-k", 0.3], [1, "pp-sv-c-k", 0.45]]);
  }
  // レンズの視野（円の中の地）。
  function lensGrad(p) {
    return grad(p, "neutral", "radialGradient", "lens", { cx: "50%", cy: "45%", r: "60%" },
      [[0, "pp-sv-c-surface", 1], [0.75, "pp-sv-c-surface", 1], [1, "pp-sv-c-kb", 1]]);
  }
  function ball(p, parent, x, y, r, role, cls, light) {
    var id = light ? lightBallGrad(p, role) : ballGrad(p, role);
    return p.add(parent, "circle", { "class": "pp-sv-ball" + (cls ? " " + cls : ""), cx: n1(x), cy: n1(y), r: n1(Math.max(0.6, r)), fill: "url(#" + id + ")" });
  }
  function glow(p, parent, x, y, r, role, cls) {
    return p.add(parent, "circle", { "class": "pp-sv-glow" + (cls ? " " + cls : ""), cx: n1(x), cy: n1(y), r: n1(Math.max(0.6, r)), fill: "url(#" + glowGrad(p, role) + ")" });
  }
  // 銀河。kind = "spiral"（斜めから見た円盤 + 2 本の腕 + 明るい中心）か "elliptical"（丸みのある
  // 光の楕円 + 明るい中心）。kind を省くと rot から決定論で混ぜる（約 6 割が渦巻き）。
  function galaxy(p, parent, x, y, r, rot, role, kind) {
    if (kind !== "spiral" && kind !== "elliptical") kind = (Math.round(Math.abs(rot) * 7) % 5) < 3 ? "spiral" : "elliptical";
    var g = p.add(parent, "g", { "class": "pp-sv-galaxy", transform: "translate(" + n1(x) + " " + n1(y) + ") rotate(" + n1(rot) + ")" });
    var gid = grad(p, role || "neutral", "radialGradient", "gal", { cx: "50%", cy: "50%", r: "50%" },
      [[0, "pp-sv-c-ink", 1], [0.22, "pp-sv-c-ink", 0.85], [0.5, "pp-sv-c-k", 0.45], [1, "pp-sv-c-k", 0]]);
    if (kind === "elliptical") {
      p.add(g, "ellipse", { cx: 0, cy: 0, rx: n1(r * 0.82), ry: n1(r * 0.6), fill: "url(#" + gid + ")" });
      p.add(g, "ellipse", { "class": "pp-sv-gal-core", cx: 0, cy: 0, rx: n1(Math.max(1.3, r * 0.2)), ry: n1(Math.max(1.1, r * 0.16)) });
      return g;
    }
    var tilt = 0.4;
    p.add(g, "ellipse", { cx: 0, cy: 0, rx: n1(r), ry: n1(r * tilt), fill: "url(#" + gid + ")" });
    if (r >= 5) {
      // 腕（円盤の面の対数らせんを、傾けて押しつぶす）
      for (var arm = 0; arm < 2; arm++) {
        var pts = [];
        for (var i = 0; i <= 16; i++) {
          var t = i / 16 * 2.7;
          var rad = Math.min(r * 0.95, r * 0.16 * Math.exp(0.66 * t));
          var an = t + arm * Math.PI;
          pts.push([Math.cos(an) * rad, Math.sin(an) * rad * tilt]);
        }
        p.add(g, "path", { "class": "pp-sv-gal-arm", d: smoothD(pts), "stroke-width": n1(Math.max(0.7, r * 0.1) * 10) / 10 });
      }
    }
    p.add(g, "ellipse", { "class": "pp-sv-gal-core", cx: 0, cy: 0, rx: n1(Math.max(1.3, r * 0.2)), ry: n1(Math.max(1, r * 0.13)) });
    return g;
  }
  // 暗い宇宙の窓の地（濃紺 → 黒）。shape = SVG の要素名、attrs = その形。
  function skyWindow(p, parent, tag, attrs, cls) {
    var was = p._svWin;
    p._svWin = true;
    var id = grad(p, "neutral", "radialGradient", "sky", { cx: "50%", cy: "42%", r: "72%" },
      [[0, "pp-sv-c-sky0", 1], [0.7, "pp-sv-c-sky1", 1], [1, "pp-sv-c-sky2", 1]]);
    p._svWin = was;
    var a = { "class": "pp-sv-sky" + (cls ? " " + cls : ""), fill: "url(#" + id + ")" };
    for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) a[k] = attrs[k];
    var node = p.add(parent, tag, a);
    // 遠くの星（ごく小さな点）
    return node;
  }
  function starField(p, parent, inside, x0, y0, x1, y1, n, seed) {
    var r = bump(seed);
    for (var i = 0; i < n; i++) {
      var x = lerp(x0, x1, r()), y = lerp(y0, y1, r());
      if (inside && !inside(x, y)) continue;
      p.add(parent, "circle", { "class": "pp-sv-star", cx: n1(x), cy: n1(y), r: n1(0.5 + r() * 0.9), "fill-opacity": Math.round((0.25 + r() * 0.55) * 100) / 100 });
    }
  }
  // 窓の中に来たラベルを、白い文字 + 暗い縁取りに切り替える。
  function winLabel(res, inside) {
    if (!res || !res.node) return res;
    var b = res.box;
    if (inside((b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2)) res.node.className += " pp-sv-win pp-sv-wlbl";
    return res;
  }
  function inPoly(poly) {
    return function (x, y) {
      var c = false;
      for (var i = 0, j = poly.length - 1; i < poly.length; j = i++) {
        if ((poly[i][1] > y) !== (poly[j][1] > y) && x < (poly[j][0] - poly[i][0]) * (y - poly[i][1]) / (poly[j][1] - poly[i][1]) + poly[i][0]) c = !c;
      }
      return c;
    };
  }
  function inCircle(cx, cy, r) { return function (x, y) { return (x - cx) * (x - cx) + (y - cy) * (y - cy) < r * r; }; }
  function inRect(x0, y0, x1, y1) { return function (x, y) { return x > x0 && x < x1 && y > y0 && y < y1; }; }
  // 点の集まりの凸包（窓の外形）。
  function hull(pts) {
    var P2 = pts.slice().sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    var cross = function (o, a, b) { return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]); };
    var lo = [], up = [], i;
    for (i = 0; i < P2.length; i++) { while (lo.length >= 2 && cross(lo[lo.length - 2], lo[lo.length - 1], P2[i]) <= 0) lo.pop(); lo.push(P2[i]); }
    for (i = P2.length - 1; i >= 0; i--) { while (up.length >= 2 && cross(up[up.length - 2], up[up.length - 1], P2[i]) <= 0) up.pop(); up.push(P2[i]); }
    up.pop(); lo.pop();
    return lo.concat(up);
  }
  // 目（見る人）。s は半幅。
  function drawEye(p, parent, x, y, s) {
    var g = p.add(parent, "g", { "class": "pp-sv-eye" });
    p.add(g, "path", { "class": "pp-sv-eye-white pp-hb", d: "M" + n1(x - s) + " " + n1(y) + " Q" + n1(x) + " " + n1(y - s * 0.95) + " " + n1(x + s) + " " + n1(y) + " Q" + n1(x) + " " + n1(y + s * 0.95) + " " + n1(x - s) + " " + n1(y) + " Z" });
    p.add(g, "circle", { "class": "pp-sv-eye-iris", cx: n1(x), cy: n1(y), r: n1(s * 0.42) });
    p.add(g, "circle", { "class": "pp-sv-eye-pupil", cx: n1(x), cy: n1(y), r: n1(s * 0.2) });
    p.add(g, "circle", { "class": "pp-sv-eye-glint", cx: n1(x - s * 0.12), cy: n1(y - s * 0.14), r: n1(s * 0.08) });
    // 上まぶたの線（目に見えるように）
    p.add(g, "path", { "class": "pp-sv-eye-lid", d: "M" + n1(x - s * 1.05) + " " + n1(y - s * 0.05) + " Q" + n1(x) + " " + n1(y - s * 1.1) + " " + n1(x + s * 1.05) + " " + n1(y - s * 0.05) });
    return g;
  }
  // 線の太さ・濃さを奥行きで変えて、折れ線を短い区間に分けて描く。
  function depthLine(p, parent, view, pts3, o) {
    o = o || {};
    var chunk = o.chunk || 6;
    var wN = o.wNear || 1.8, wF = o.wFar || 0.6, aN = o.aNear == null ? 0.6 : o.aNear, aF = o.aFar == null ? 0.18 : o.aFar;
    var scr = [];
    for (var i = 0; i < pts3.length; i++) scr.push(view(pts3[i][0], pts3[i][1], pts3[i][2]));
    for (var j = 0; j < scr.length - 1; j += chunk) {
      var seg = scr.slice(j, Math.min(scr.length, j + chunk + 1));
      var dm = 0;
      for (var k = 0; k < seg.length; k++) dm += seg[k][2];
      var t = view.t(dm / seg.length);
      var attrs = { "class": o.cls || "pp-sv-grid", d: pathD(seg), "stroke-width": n1(lerp(wN, wF, t) * 10) / 10, "stroke-opacity": Math.round(lerp(aN, aF, t) * 100) / 100 };
      if (o.dash) attrs["stroke-dasharray"] = o.dash;
      p.add(parent, "path", attrs);
    }
    return scr;
  }
  function bump(seed, s) { return rng(SEED + seed * 7919 + (s || 0)); }
  // 箱の辺（12 本）。奥の頂点に集まる 3 本は点線。
  function drawBox(p, parent, view, x0, x1, y0, y1, z0, z1, cls) {
    var V = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]];
    var E = [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]];
    var S = [], far = 0;
    for (var i = 0; i < 8; i++) {
      S.push(view(V[i][0], V[i][1], V[i][2]));
      if (S[i][2] > S[far][2]) far = i;
    }
    var back = [], front = [];
    for (var e = 0; e < E.length; e++) {
      var a = S[E[e][0]], b = S[E[e][1]];
      var line = { x1: n1(a[0]), y1: n1(a[1]), x2: n1(b[0]), y2: n1(b[1]) };
      if (E[e][0] === far || E[e][1] === far) back.push(line); else front.push(line);
    }
    return { S: S, far: far, back: back, front: front, drawBack: function (g) {
      for (var q = 0; q < back.length; q++) { back[q]["class"] = (cls || "pp-sv-box") + " pp-sv-box-back"; p.add(g, "line", back[q]); }
    }, drawFront: function (g, hb) {
      for (var q = 0; q < front.length; q++) { front[q]["class"] = (cls || "pp-sv-box") + (hb ? " pp-hb" : ""); p.add(g, "line", front[q]); }
    } };
  }
  function centerOf(list) {
    var x = 0, y = 0;
    for (var i = 0; i < list.length; i++) { x += list[i][0]; y += list[i][1]; }
    return [x / list.length, y / list.length];
  }
  // 矢じりつきの滑らかな線（画面座標の点列）。
  function curveWithHead(p, parent, pts, o) {
    o = o || {};
    if (pts.length < 2) return;
    if (o.halo) p.add(parent, "path", { "class": "pp-sv-halo", d: smoothD(pts), "stroke-width": o.halo });
    var attrs = { "class": o.cls || "pp-sv-path", d: smoothD(pts) };
    if (o.w) attrs["stroke-width"] = o.w;
    if (o.dash) attrs["stroke-dasharray"] = o.dash;
    p.add(parent, "path", attrs);
    if (o.head !== false) {
      var a = pts[pts.length - 1], b = pts[Math.max(0, pts.length - 3)];
      p.head(parent, a[0], a[1], Math.atan2(a[1] - b[1], a[0] - b[0]), o.headSize || 16, o.headCls || "pp-sv-path-head");
    }
  }

  // ===========================================================================
  // 1. curved_space — 重さで空間（格子の面）がくぼみ、その上の道筋が曲がる。
  // ===========================================================================
  var CS_PLACE = { left: -0.52, center: 0, right: 0.52 };
  var CS_X = 1.15, CS_Y0 = -0.8, CS_Y1 = 0.9;

  function csSurface(wells) {
    return function (x, y) {
      var z = 0;
      for (var i = 0; i < wells.length; i++) {
        var w = wells[i];
        var rr = ((x - w.x) * (x - w.x) + (y - w.y) * (y - w.y)) / (w.a * w.a);
        z -= w.d / (1 + rr);
      }
      return z;
    };
  }

  // 格子の面を描く（陰影の小面 → 格子線 → 縁）。返り値は縁の画面座標。
  // 面の座標（u = -1..1 横、v = 0..1 手前→奥）→ 世界の (x, y)。expanding_sheet は奥ほど目が広がる。
  function csWarpDefault(u, v) { return [u * CS_X, lerp(CS_Y0, CS_Y1, v)]; }
  function csWarpExpanding(u, v) {
    var vv = Math.pow(v, 0.62);
    return [u * CS_X * lerp(0.62, 1.28, vv), lerp(CS_Y0, CS_Y1, vv)];
  }

  function csSheet(p, g, view, zf, warp) {
    warp = warp || csWarpDefault;
    var NX = 34, NY = 22;
    var L = [-0.42, -0.62, 0.66];
    var ln = Math.sqrt(L[0] * L[0] + L[1] * L[1] + L[2] * L[2]);
    var i, j, q0;
    var P = function (u, v) { var w = warp(u, v); return [w[0], w[1], zf(w[0], w[1])]; };
    var V = function (u, v) { var w = P(u, v); return view(w[0], w[1], w[2]); };
    var cells = p.add(g, "g", { "class": "pp-sv-cells" });
    var data = { cells: [], lines: [] };
    for (j = NY - 1; j >= 0; j--) {
      var va = j / NY, vb = (j + 1) / NY;
      for (i = 0; i < NX; i++) {
        var ua = lerp(-1, 1, i / NX), ub = lerp(-1, 1, (i + 1) / NX);
        var w00 = P(ua, va), w10 = P(ub, va), w11 = P(ub, vb), w01 = P(ua, vb);
        var dx = ((w10[0] - w00[0]) + (w11[0] - w01[0])) / 2, dy = ((w01[1] - w00[1]) + (w11[1] - w10[1])) / 2;
        var zx = ((w10[2] - w00[2]) + (w11[2] - w01[2])) / 2 / (dx || 1e-6);
        var zy = ((w01[2] - w00[2]) + (w11[2] - w10[2])) / 2 / (dy || 1e-6);
        var nl = Math.sqrt(zx * zx + zy * zy + 1);
        var lam = (-zx * L[0] - zy * L[1] + L[2]) / nl / ln;
        var depth = -(w00[2] + w10[2] + w11[2] + w01[2]) / 4;
        var op = 0.05 + 0.55 * Math.pow(clamp(1 - lam, 0, 1), 1.3) + Math.max(0, depth) * 0.35;
        var q = [view(w00[0], w00[1], w00[2]), view(w10[0], w10[1], w10[2]), view(w11[0], w11[1], w11[2]), view(w01[0], w01[1], w01[2])];
        var opr = Math.round(clamp(op, 0.04, 0.7) * 100) / 100;
        p.add(cells, "polygon", { "class": "pp-sv-cell", points: ptsAttr(q), "fill-opacity": opr });
        data.cells.push({ q: q, op: opr, d: (q[0][2] + q[1][2] + q[2][2] + q[3][2]) / 4 });
      }
    }
    var lines = p.add(g, "g", { "class": "pp-sv-gridlines" });
    for (j = 0; j <= 12; j++) {
      var row = [];
      for (i = 0; i <= 60; i++) row.push(P(lerp(-1, 1, i / 60), j / 12));
      data.lines.push(depthLine(p, lines, view, row, { chunk: 60, wNear: 1.9, wFar: 0.7, aNear: 0.62, aFar: 0.28 }));
    }
    for (i = 0; i <= 22; i++) {
      var col = [];
      for (j = 0; j <= 50; j++) col.push(P(lerp(-1, 1, i / 22), j / 50));
      data.lines.push(depthLine(p, lines, view, col, { chunk: 5, wNear: 1.9, wFar: 0.7, aNear: 0.62, aFar: 0.28 }));
    }
    // 縁（面の輪郭）
    var rim = [];
    for (i = 0; i <= 30; i++) rim.push(V(lerp(-1, 1, i / 30), 0));
    for (j = 0; j <= 20; j++) rim.push(V(1, j / 20));
    for (i = 30; i >= 0; i--) rim.push(V(lerp(-1, 1, i / 30), 1));
    for (j = 20; j >= 0; j--) rim.push(V(-1, j / 20));
    p.add(g, "path", { "class": "pp-sv-rim pp-hb", d: pathD(rim, true) });
    rim.data = data;
    void q0;
    return rim;
  }

  // 球より手前にある膜（小面と格子線）を、球の形で切り取って描き直す。深いくぼみの底の球は、
  // 手前の膜の縁に下半分が隠れる。
  function csOcclude(p, parent, data, view, bx, by, R, dBall) {
    var cid = p.uid("cs-occ-" + Math.round(bx) + "-" + Math.round(by));
    // 下半分だけ。境目は手前のくぼみの縁の形（中ほどが下がった弧）
    var e0 = by + R * 0.05, e1 = by + R * 0.45;
    p.add(p.add(p.defs, "clipPath", { id: cid }), "path", { d: "M" + n1(bx - R - 2) + " " + n1(e0) + " Q" + n1(bx) + " " + n1(e1 + (e1 - e0)) + " " + n1(bx + R + 2) + " " + n1(e0) + " L" + n1(bx + R + 2) + " " + n1(by + R + 2) + " L" + n1(bx - R - 2) + " " + n1(by + R + 2) + " Z" });
    var g = p.add(parent, "g", { "class": "pp-sv-occ", "clip-path": "url(#" + cid + ")" });
    var i, j;
    for (i = 0; i < data.cells.length; i++) {
      var c = data.cells[i];
      if (c.d >= dBall) continue;
      p.add(g, "polygon", { "class": "pp-sv-cell-base", points: ptsAttr(c.q) });
      p.add(g, "polygon", { "class": "pp-sv-cell", points: ptsAttr(c.q), "fill-opacity": c.op });
    }
    for (i = 0; i < data.lines.length; i++) {
      var ln = data.lines[i], run = [];
      for (j = 0; j <= ln.length; j++) {
        var ok = j < ln.length && ln[j][2] < dBall;
        if (ok) run.push(ln[j]);
        if ((!ok || j === ln.length) && run.length > 1) {
          var t = view.t(run[Math.floor(run.length / 2)][2]);
          p.add(g, "path", { "class": "pp-sv-grid", d: pathD(run), "stroke-width": n1(lerp(1.9, 0.7, t) * 10) / 10, "stroke-opacity": Math.round(lerp(0.62, 0.28, t) * 100) / 100 });
        }
        if (!ok) run = [];
      }
    }
  }

  function csOrbitR(W) { return W.a * (W.heavy ? 2.5 : 2.6); }

  function csPath(kind, wells, zf) {
    var W = wells[0];
    for (var w = 0; w < wells.length; w++) if (!wells[w].orbiting && wells[w].d > W.d) W = wells[w];
    if (W.orbiting) for (var w2 = 0; w2 < wells.length; w2++) if (!wells[w2].orbiting) W = wells[w2];
    var pts = [], ghost = null, i, t, x, y;
    var lift = 0.014;
    if (kind === "bent_ray") {
      var y0 = W.y - (W.heavy ? 0.5 : 0.36), defl = W.heavy ? 0.3 : 0.15;
      for (i = 0; i <= 80; i++) {
        x = lerp(-1.1, 1.1, i / 80);
        y = y0 + defl * (1 + Math.tanh((x - W.x) / 0.17)) / 2;
        pts.push([x, y, zf(x, y) + lift]);
      }
      ghost = [];
      for (i = 0; i <= 30; i++) { x = lerp(W.x - 0.05, 1.1, i / 30); ghost.push([x, y0, zf(x, y0) + lift]); }
    } else if (kind === "orbit") {
      var R = csOrbitR(W);
      for (i = 0; i <= 90; i++) {
        t = -1.05 + 0.3 + i / 90 * TAU * 0.9;
        x = W.x + R * Math.cos(t); y = W.y + R * 0.95 * Math.sin(t);
        pts.push([x, y, zf(x, y) + lift]);
      }
    } else if (kind === "infall") {
      var r0 = 0.66, r1 = W.r * 1.5, turns = 1.25;
      for (i = 0; i <= 120; i++) {
        var u = i / 120;
        var r = r0 * Math.pow(r1 / r0, Math.pow(u, 0.85));
        t = Math.PI + u * TAU * turns;
        x = W.x + r * Math.cos(t); y = W.y + r * Math.sin(t);
        pts.push([x, y, zf(x, y) + lift]);
      }
    } else if (kind === "straight") {
      y = W.y - 0.5;
      for (i = 0; i <= 60; i++) { x = lerp(-1.1, 1.1, i / 60); pts.push([x, y, zf(x, y) + lift]); }
    } else if (kind === "mutual_orbit" && wells.length === 2) {
      // 2 つの物体が共通の中心のまわりを回る: それぞれの軌道（重い方が小さな輪）
      var curves = [];
      for (var mb = 0; mb < 2; mb++) {
        var wb = wells[mb], cp2 = [];
        for (i = 0; i <= 80; i++) {
          t = wb.orbA + 0.3 + i / 80 * TAU * 0.88;
          x = wells.cx + wb.orbR * Math.cos(t); y = wells.cy + wb.orbR * 0.95 * Math.sin(t);
          // 輪はくぼみの縁の高さ（物体のくぼみに落ち込まない平らな輪）
          cp2.push([x, y, (wells.baseZ ? wells.baseZ(x, y) : 0) - 0.06]);
        }
        curves.push(cp2);
      }
      return { pts: curves[0].concat(curves[1]), curves: curves, ghost: null, W: { x: wells.cx, y: wells.cy } };
    }
    return { pts: pts, curves: [pts], ghost: ghost, W: W };
  }

  function renderCurvedSpace(spec, plate) {
    var bodies = arr(spec.bodies).slice(0, 2);
    var shape = oneOf(spec.shape, ["wells", "bowl", "saddle", "expanding_sheet"], "wells");
    need(bodies.length >= 1 || shape !== "wells");
    var cmp = !!spec.compare_flat;
    var kind = oneOf(spec.path, ["bent_ray", "orbit", "infall", "straight", "mutual_orbit"], "none");
    if (kind === "mutual_orbit" && bodies.length !== 2) kind = bodies.length ? "orbit" : "none";
    var h = cmp ? 350 : (isWide(plate) ? 430 : 470);
    var p = newPic(h, "curved_space");
    var wells = [];
    var usedX = {};
    for (var i = 0; i < bodies.length; i++) {
      var b = bodies[i];
      need(isObj(b));
      var heavy = (b.mass || b.weight) === "heavy";
      var bx = Object.prototype.hasOwnProperty.call(CS_PLACE, b.place) ? CS_PLACE[b.place] : (bodies.length === 1 ? 0 : (i ? 0.5 : -0.5));
      if (usedX[bx]) bx = bx + (bx <= 0 ? 0.62 : -0.62);
      usedX[bx] = true;
      wells.push({ x: bx, y: 0.1, d: heavy ? 0.72 : 0.46, a: heavy ? 0.22 : 0.15, r: heavy ? 0.12 : 0.072, heavy: heavy, role: b.role, label: b.label, i: i });
    }
    // 軌道を回る道筋で物体が 2 つなら、軽い方を重い方のまわりの軌道の上に載せる（へこんだ膜の上を回る玉）。
    if (kind === "orbit" && wells.length === 2) {
      var hv = wells[0].d >= wells[1].d ? wells[0] : wells[1], lt = hv === wells[0] ? wells[1] : wells[0];
      hv.x = 0; hv.y = 0.1; hv.d = Math.min(hv.d, 0.5);
      var orR = csOrbitR(hv);
      lt.x = hv.x + orR * Math.cos(-1.05); lt.y = hv.y + orR * 0.95 * Math.sin(-1.05);
      lt.d = Math.min(lt.d, 0.3); lt.a = 0.11; lt.orbiting = true;
    }
    // 互いを回る 2 つ: 共通の中心をはさんで向かい合い、それぞれのくぼみを持つ
    if (kind === "mutual_orbit") {
      var m0 = wells[0].heavy ? 2 : 1, m1 = wells[1].heavy ? 2 : 1, sep = 0.86;
      wells.cx = 0; wells.cy = 0.1;
      wells[0].orbR = sep * m1 / (m0 + m1); wells[1].orbR = sep * m0 / (m0 + m1);
      wells[0].orbA = -0.35; wells[1].orbA = -0.35 + Math.PI;
      for (var mo = 0; mo < 2; mo++) {
        var wm = wells[mo];
        wm.x = wells.cx + wm.orbR * Math.cos(wm.orbA); wm.y = wells.cy + wm.orbR * 0.95 * Math.sin(wm.orbA);
        wm.d = wm.heavy ? 0.5 : 0.36; wm.a = wm.heavy ? 0.16 : 0.13;
      }
    }
    var wellZ = csSurface(wells);
    // 面全体の形（wells 以外）。bowl = お椀、saddle = 鞍、expanding_sheet = 平らで奥ほど目が広がる
    var baseZ = function (x, y) {
      var ux = x / CS_X, vy = (y - 0.05) / 0.85;
      if (shape === "bowl") return 0.22 * (ux * ux + vy * vy - 1.1);
      if (shape === "saddle") return 0.3 * (ux * ux - vy * vy);
      return 0;
    };
    var zf = function (x, y) { return baseZ(x, y) + wellZ(x, y); };
    wells.baseZ = baseZ;
    var warp = shape === "expanding_sheet" ? csWarpExpanding : null;
    var flatZ = function () { return 0; };
    var cam = camera(0, 0.66, 3.4);
    var samples = [];
    for (var sx = -1; sx <= 1; sx++) for (var sy = -1; sy <= 1; sy += 2) samples.push([sx * CS_X, sy < 0 ? CS_Y0 : CS_Y1, 0]);
    for (var wi = 0; wi < wells.length; wi++) samples.push([wells[wi].x, wells[wi].y, -wells[wi].d]);
    // 面の形全体が収まるように、縁と中の点を見本に入れる
    for (var su = 0; su <= 8; su++) for (var sv = 0; sv <= 8; sv++) {
      var sw2 = (warp || csWarpDefault)(lerp(-1, 1, su / 8), sv / 8);
      samples.push([sw2[0], sw2[1], zf(sw2[0], sw2[1])]);
    }
    var rectC = cmp ? [450, 64, 985, h - 6] : [50, 62, 950, h - 44];
    var view = fitView(cam, samples, rectC);

    // 比べる平らな面（左）
    if (cmp) {
      var fsamp = [[-CS_X, CS_Y0, 0], [CS_X, CS_Y0, 0], [-CS_X, CS_Y1, 0], [CS_X, CS_Y1, 0], [0, 0, wells.length ? -wells[0].d : -0.3]];
      var fview = fitView(cam, fsamp, [15, 64, 395, h - 6]);
      var fg = p.part("flat", "neutral", "pp-sv-surface pp-hbo");
      csSheet(p, fg, fview, flatZ);
      if (kind !== "none") {
        var fp = [];
        for (var k = 0; k <= 20; k++) { var fx = lerp(-1.1, 1.1, k / 20); fp.push(fview(fx, -0.26, 0.01)); }
        var fpg = p.add(fg, "g", { "class": "pp-sv-pathg" });
        curveWithHead(p, fpg, fp, { halo: 10, w: 4.4 });
      }
      p.label(spec.flat_label, 205, 10, { key: "flat", ay: "t", fs: 20, w: 370, cls: "pp-lbl-strong" });
      // 平ら → くぼむ
      var ag = p.add(p.svg, "g", { "class": "pp-sv-between" });
      p.arrow(ag, 402, h / 2 + 34, 440, h / 2 + 34, { w: 4, head: 14, cls: "pp-flow", headCls: "pp-flow-head" });
    }

    var sg = p.part("surface", "neutral", "pp-sv-surface pp-hbo");
    var rim = csSheet(p, sg, view, zf, warp);

    // 道筋（奥半分は球の前に、手前半分は球の後に描いて、球の後ろを回る線が球に重ならない）
    var path = kind !== "none" ? csPath(kind, wells.length ? wells : [{ x: 0, y: 0.1, d: 0.3, a: 0.2, r: 0.08, heavy: true }], zf) : null;
    var pathG = null, pathScr = [];
    // 奥ほど目が広がる面では、道筋の横の広がりを面の幅に合わせる（同じ y の上ではまっすぐのまま）
    if (path && shape === "expanding_sheet") {
      for (var ep = 0; ep < path.pts.length; ep++) {
        var pt = path.pts[ep];
        var vvp = clamp((pt[1] - CS_Y0) / (CS_Y1 - CS_Y0), 0, 1);
        pt[0] = pt[0] / 1.1 * 0.95 * CS_X * lerp(0.62, 1.28, vvp);
        pt[2] = zf(pt[0], pt[1]) + 0.014;
      }
    }
    if (path) {
      pathG = p.part("path", "neutral", "pp-sv-pathg pp-hbo");
      for (var q = 0; q < path.pts.length; q++) pathScr.push(view(path.pts[q][0], path.pts[q][1], path.pts[q][2]));
      if (path.ghost) {
        var gs = [];
        for (var gq = 0; gq < path.ghost.length; gq++) gs.push(view(path.ghost[gq][0], path.ghost[gq][1], path.ghost[gq][2]));
        p.add(pathG, "path", { "class": "pp-sv-ghost", d: smoothD(gs) });
      }
    }
    var backPts = [], frontPts = [];
    if (path) {
      var W = path.W;
      // 奥の部分（y が井戸より奥）と手前の部分に分ける（線ごと・連続の区間ごと）
      var ringKind = kind === "orbit" || kind === "mutual_orbit";
      var off = 0;
      for (var cv = 0; cv < path.curves.length; cv++) {
        var cpts = path.curves[cv];
        var cur = null, curBack = null;
        for (var m = 0; m < cpts.length; m++) {
          var isBack = ringKind ? cpts[m][1] > W.y : false;
          if (cur === null || isBack !== curBack) {
            if (cur) (curBack ? backPts : frontPts).push(cur);
            cur = m > 0 ? [pathScr[off + m - 1]] : [];
            curBack = isBack;
          }
          cur.push(pathScr[off + m]);
        }
        if (cur) { (curBack ? backPts : frontPts).push(cur); cur.isEnd = true; cur.endBack = curBack; }
        off += cpts.length;
      }
      for (var bp = 0; bp < backPts.length; bp++) {
        p.add(pathG, "path", { "class": "pp-sv-halo", d: smoothD(backPts[bp]), "stroke-width": 9 });
        p.add(pathG, "path", { "class": "pp-sv-path pp-sv-path-back pp-hb", d: smoothD(backPts[bp]) });
      }
      p.avoidPath(pathScr, 10);
    }

    // 物体（くぼみの底に載る球）
    var bodyPos = [];
    for (var bi = 0; bi < wells.length; bi++) {
      var w = wells[bi];
      var zc = zf(w.x, w.y);
      var c = view(w.x, w.y, zc + w.r * 0.95);
      var R = view.len(w.r, c[2]);
      var bg = p.part("bodies/" + w.i, w.role, "pp-sv-body pp-hbo");
      ball(p, bg, c[0], c[1], R, w.role, "pp-hb");
      // 手前の膜で球の下を隠す（くぼみの縁より奥にある球）
      csOcclude(p, bg, rim.data, view, c[0], c[1], R, c[2] - w.r * 0.15);
      bodyPos.push({ x: c[0], y: c[1], r: R, w: w });
      p.avoid(c[0] - R - 4, c[1] - R - 4, c[0] + R + 4, c[1] + R + 4);
    }
    if (path) {
      // 手前の部分は物体より後の g に描く（物体の下半分を隠す膜より前に出す）
      pathG = p.part("path", "neutral", "pp-sv-pathg pp-hbo");
      for (var fp2 = 0; fp2 < frontPts.length; fp2++) {
        curveWithHead(p, pathG, frontPts[fp2], { halo: 10, w: 4.4, head: !!frontPts[fp2].isEnd, cls: "pp-sv-path pp-hb" });
      }
      for (var bh = 0; bh < backPts.length; bh++) {
        if (!backPts[bh].isEnd) continue;
        var lb = backPts[bh];
        var a1 = lb[lb.length - 1], a0 = lb[Math.max(0, lb.length - 3)];
        p.head(pathG, a1[0], a1[1], Math.atan2(a1[1] - a0[1], a1[0] - a0[0]), 16, "pp-sv-path-head");
      }
    }

    // ラベル
    var rb = [Infinity, -Infinity, Infinity, -Infinity];
    for (var ri = 0; ri < rim.length; ri++) {
      rb[0] = Math.min(rb[0], rim[ri][0]); rb[1] = Math.max(rb[1], rim[ri][0]);
      rb[2] = Math.min(rb[2], rim[ri][1]); rb[3] = Math.max(rb[3], rim[ri][1]);
    }
    for (var li = 0; li < bodyPos.length; li++) {
      var bpz = bodyPos[li];
      var lw = cmp ? 200 : 240;
      p.place(bpz.w.label, [
        [bpz.x, bpz.y - bpz.r - 54, "c", "b"], [bpz.x + bpz.r + 40, bpz.y - bpz.r - 40, "l", "b"],
        [bpz.x - bpz.r - 40, bpz.y - bpz.r - 40, "r", "b"], [bpz.x, rb[2] - 6, "c", "b"],
        [bpz.x - 150, rb[2] - 6, "c", "b"], [bpz.x + 150, rb[2] - 6, "c", "b"], [bpz.x, rb[3] + 8, "c", "t"]
      ], { key: "bodies/" + bpz.w.i, role: bpz.w.role, fs: 20, w: lw, cls: "pp-lbl-strong", from: [bpz.x, bpz.y - bpz.r], leader: true });
    }
    if (cmp) {
      p.label(spec.surface_label, 717, 10, { key: "surface", ay: "t", fs: 20, w: 500, cls: "pp-lbl-strong" });
    } else {
      var nearL = view(-CS_X, CS_Y0, 0);
      p.place(spec.surface_label, [
        [nearL[0] + 6, h - 8, "l", "b"], [rb[0] + 4, rb[2] + 4, "l", "t"], [rb[1] - 4, h - 8, "r", "b"]
      ], { key: "surface", fs: 20, w: 360, cls: "pp-lbl-strong" });
    }
    if (path && has(spec.path_label)) {
      var end = pathScr[pathScr.length - 1];
      var mid = pathScr[Math.floor(pathScr.length * 0.2)];
      p.place(spec.path_label, [
        [end[0] + 10, end[1] + 18, "r", "t"], [end[0], end[1] - 16, "r", "b"], [mid[0], mid[1] + 26, "c", "t"],
        [end[0] - 20, end[1] + 40, "r", "t"], [mid[0], mid[1] - 26, "c", "b"]
      ], { key: "path", fs: 20, w: 260, cls: "pp-lbl-strong", from: kind === "infall" ? pathScr[10] : end });
    }
    for (var an = 0; an < bodyPos.length; an++) setAnchor(p, "bodies/" + bodyPos[an].w.i, bodyPos[an].x, bodyPos[an].y - bodyPos[an].r);
    if (pathScr.length) setAnchor(p, "path", pathScr[Math.floor(pathScr.length * 0.75)][0], pathScr[Math.floor(pathScr.length * 0.75)][1]);
    var sfa = view(CS_X * 0.6, CS_Y0 + 0.25, 0);
    setAnchor(p, "surface", sfa[0], sfa[1]);
    if (cmp) { var fca = fview(0, 0.1, 0); setAnchor(p, "flat", fca[0], fca[1]); }
    return p.finish(plate);
  }

  // ===========================================================================
  // 2. expanding_grid — 同じ格子と天体が、段階ごとに引き伸ばされる。
  // ===========================================================================
  function egScale(pace, t) {
    if (pace === "speeding_up") return 1 + 0.95 * t * t;
    if (pace === "slowing") return 1 + 0.95 * (1 - (1 - t) * (1 - t));
    return 1 + 0.95 * t;
  }

  function renderExpandingGrid(spec, plate) {
    var stages = arr(spec.stages).slice(0, 3);
    need(stages.length >= 2);
    var n = stages.length;
    var pace = oneOf(spec.pace, ["steady", "speeding_up", "slowing"], "steady");
    var wave = !!spec.wave;
    var h = isWide(plate) ? 450 : 478;
    var p = newPic(h, "expanding_grid");
    var W = 940 / n;
    var cam = camera(0.62, 0.8, 7);
    var smax = egScale(pace, 1);
    var big = [];
    for (var a = -1; a <= 1; a += 2) for (var b = -1; b <= 1; b += 2) big.push([a * smax, b * smax, 0]);
    big.push([0, 0, 0.35]);
    var probe = fitView(cam, big, [0, 0, W - 26, 290]);
    var SC = probe.s;
    var cy = 250;
    // 天体の共動座標（格子に貼り付いている）
    var rnd = bump(2);
    var gals = [];
    while (gals.length < 8) {
      var gu = (rnd() * 2 - 1) * 0.82, gv = (rnd() * 2 - 1) * 0.82;
      var ok = true;
      for (var gi = 0; gi < gals.length; gi++) if (Math.abs(gals[gi][0] - gu) + Math.abs(gals[gi][1] - gv) < 0.5) ok = false;
      if (ok) gals.push([gu, gv, rnd() * 180]);
    }
    var A = [-0.62, -0.18], B = [0.58, 0.32];
    var objG = {};
    for (var i = 0; i < n; i++) {
      var s = egScale(pace, i / (n - 1));
      var cx = 30 + W * (i + 0.5);
      var v0 = cam(0, 0, 0);
      var view = (function (cxx) {
        var f = function (x, y, z) {
          var q = cam(x, y, z || 0);
          return [cxx + (q[0] - v0[0]) * SC, cy + (q[1] - v0[1]) * SC, q[2]];
        };
        f.len = function (L, d) { return L * SC / d; };
        f.t = function (d) { return clamp((d - (7 - smax * 1.2)) / (smax * 2.4), 0, 1); };
        return f;
      })(cx);
      var key = "stages/" + i;
      // 板の面は暗い宇宙の窓（天体は光る点）
      var winS = p.add(p.svg, "g", { "class": "pp-sv-win" });
      p._svWin = true;
      var gBack = p.add(winS, "g", { "class": "pp-sv-winbg" });
      var g = p.part(key, "neutral", "pp-sv-sheetg pp-hbo", winS);
      var c = [view(-s, -s), view(s, -s), view(s, s), view(-s, s)];
      var gid = grad(p, "neutral", "linearGradient", "sheet", { x1: "0", y1: "1", x2: "0.3", y2: "0" },
        [[0, "pp-sv-c-sky0", 1], [1, "pp-sv-c-sky2", 1]]);
      // 厚みのある板（下に影の縁）
      var c2 = [view(-s, -s, -0.07), view(s, -s, -0.07), view(s, s, -0.07)];
      p.add(gBack, "polygon", { "class": "pp-sv-slab-side", points: ptsAttr([c[0], c[1], c2[1], c2[0]]) });
      p.add(gBack, "polygon", { "class": "pp-sv-slab-side pp-sv-slab-side2", points: ptsAttr([c[1], c[2], c2[2], c2[1]]) });
      p.add(gBack, "polygon", { "class": "pp-sv-sheet", points: ptsAttr(c), fill: "url(#" + gid + ")" });
      p.add(g, "polygon", { "class": "pp-sv-win-edge pp-hb", points: ptsAttr(c) });
      var NG = 6;
      for (var k = 0; k <= NG; k++) {
        var u = lerp(-s, s, k / NG);
        var l1 = view(u, -s), l2 = view(u, s), l3 = view(-s, u), l4 = view(s, u);
        p.add(g, "line", { "class": "pp-sv-egrid", x1: n1(l1[0]), y1: n1(l1[1]), x2: n1(l2[0]), y2: n1(l2[1]) });
        p.add(g, "line", { "class": "pp-sv-egrid", x1: n1(l3[0]), y1: n1(l3[1]), x2: n1(l4[0]), y2: n1(l4[1]) });
      }
      // 遠くの淡い星（格子に貼り付いていて、板と一緒に散らばる）
      var sr = bump(21);
      for (var sq = 0; sq < 46; sq++) {
        var sp3 = view((sr() * 2 - 1) * s * 0.97, (sr() * 2 - 1) * s * 0.97, 0.005);
        p.add(gBack, "circle", { "class": "pp-sv-star", cx: n1(sp3[0]), cy: n1(sp3[1]), r: n1(0.6 + sr() * 0.7), "fill-opacity": Math.round((0.3 + sr() * 0.5) * 100) / 100 });
      }
      p.avoid(Math.min(c[0][0], c[3][0]) + 10, Math.min(c[2][1], c[3][1]), Math.max(c[1][0], c[2][0]) - 10, Math.max(c[0][1], c[1][1]));
      // 2 つの天体の間の距離（板の上の点線）
      var pa = view(A[0] * s, A[1] * s, 0.01), pb = view(B[0] * s, B[1] * s, 0.01);
      p.add(g, "line", { "class": "pp-sv-span", x1: n1(pa[0]), y1: n1(pa[1]), x2: n1(pb[0]), y2: n1(pb[1]) });
      // 光の波（2 天体の間。波の山の数は同じで、波長が伸びる）
      if (wave) {
        var wg = p.part("wave", "neutral", "pp-sv-waveg", winS);
        var wp = [];
        for (var wq = 0; wq <= 120; wq++) {
          var t = wq / 120;
          var wx = lerp(A[0], B[0], t) * s, wy = lerp(A[1], B[1], t) * s;
          wp.push(view(wx, wy, 0.2 + 0.11 * Math.sin(t * TAU * 4.5)));
        }
        p.add(wg, "path", { "class": "pp-sv-wave pp-hb", d: smoothD(wp) });
        if (i === n - 1) objG.waveMid = wp[60];
      }
      // 天体（大きさは変わらない）
      var og = p.part("objects", "neutral", "pp-sv-objs", winS);
      for (var q = 0; q < gals.length; q++) {
        var gp = view(gals[q][0] * s, gals[q][1] * s, 0.03);
        galaxy(p, og, gp[0], gp[1], 15, gals[q][2] * 0.4 - 20, "neutral", q % 3 === 2 ? "elliptical" : "spiral");
      }
      galaxy(p, og, pa[0], pa[1], 17, -18, "neutral", "spiral");
      galaxy(p, og, pb[0], pb[1], 17, 24, "neutral", "spiral");
      p._svWin = false;
      if (i === n - 1) objG.last = pb;
      // 段の題
      p.label(stages[i] && stages[i].label, cx, 8, { key: key, ay: "t", fs: 20, w: W - 30, cls: "pp-lbl-strong" });
      // 段のあいだの矢印。太さ・長さはその間の広がりの大きさ（速まる・ゆるむが矢印の太さの変化で見える）
      if (i < n - 1) {
        var ag = p.add(p.svg, "g", { "class": "pp-sv-between" });
        var axx = 30 + W * (i + 1);
        var grow = (egScale(pace, (i + 1) / (n - 1)) - s) / (smax - 1) * (n - 1);
        var aw = lerp(2.5, 9, clamp((grow - 0.35) / 1.3, 0, 1)), al = lerp(12, 26, clamp((grow - 0.35) / 1.3, 0, 1));
        p.arrow(ag, axx - al, cy + 4, axx + al, cy + 4, { w: aw, head: aw * 2 + 10, cls: "pp-flow", headCls: "pp-flow-head" });
      }
    }
    if (has(spec.objects_label)) {
      p.place(spec.objects_label, [
        [objG.last[0] - 20, h - 6, "c", "b"], [970, h - 6, "r", "b"], [objG.last[0] + 14, objG.last[1] + 70, "c", "t"]
      ], { key: "objects", fs: 20, w: 230, cls: "pp-lbl-strong", from: [objG.last[0], objG.last[1] - 2], leader: true });
    }
    if (wave && has(spec.wave_label) && objG.waveMid) {
      p.place(spec.wave_label, [
        [objG.waveMid[0], objG.waveMid[1] - 62, "c", "b"], [objG.waveMid[0] - 60, objG.waveMid[1] - 62, "c", "b"], [objG.waveMid[0] + 40, objG.waveMid[1] - 62, "c", "b"], [30 + W * (n - 1.5), h - 6, "c", "b"], [30 + W * 0.5, h - 6, "c", "b"]
      ], { key: "wave", fs: 20, w: 230, cls: "pp-lbl-strong", from: objG.waveMid, leader: true });
    }
    for (var sa2 = 0; sa2 < n; sa2++) setAnchor(p, "stages/" + sa2, 30 + W * (sa2 + 0.5), cy - 30);
    if (objG.last) setAnchor(p, "objects", objG.last[0], objG.last[1]);
    if (objG.waveMid) setAnchor(p, "wave", objG.waveMid[0], objG.waveMid[1]);
    return p.finish(plate);
  }

  // ===========================================================================
  // 3. structure_web — 立方体の中の網（節・糸・空洞）。
  // ===========================================================================
  function d3(a, b) { var x = a[0] - b[0], y = a[1] - b[1], z = a[2] - b[2]; return Math.sqrt(x * x + y * y + z * z); }

  // 網の生成: 空洞の中心を揺らした格子に置き、どの空洞からも等しく遠い所（境目）に物質が集まるとみなす。
  // 4 つ以上の空洞の境目 = 節、3 つの境目 = 糸、2 つの境目 = 壁（Voronoi の頂点・辺・面）。
  function swGenerate() {
    var r = bump(3);
    var voids = [];
    var G = [-1.05, -0.35, 0.35, 1.05];
    for (var a = 0; a < 4; a++) for (var b = 0; b < 4; b++) for (var c = 0; c < 4; c++) {
      voids.push([G[a] + (r() - 0.5) * 0.36, G[b] + (r() - 0.5) * 0.36, G[c] + (r() - 0.5) * 0.36]);
    }
    function nearest(q, k) {
      var ds = [];
      for (var v = 0; v < voids.length; v++) ds.push(d3(q, voids[v]));
      ds.sort(function (x, y) { return x - y; });
      return ds.slice(0, k);
    }
    var nodes = [];
    for (var t = 0; t < 9000 && nodes.length < 46; t++) {
      var q = [r() * 1.9 - 0.95, r() * 1.9 - 0.95, r() * 1.9 - 0.95];
      var ds = nearest(q, 4);
      if (ds[3] - ds[0] > 0.075) continue;
      var far = true;
      for (var k = 0; k < nodes.length; k++) if (d3(nodes[k], q) < 0.24) { far = false; break; }
      if (far) nodes.push(q);
    }
    var edges = [], seen = {};
    for (var i = 0; i < nodes.length; i++) {
      var near = [];
      for (var j = 0; j < nodes.length; j++) if (j !== i) near.push([d3(nodes[i], nodes[j]), j]);
      near.sort(function (x, y) { return x[0] - y[0]; });
      var made = 0;
      for (var m = 0; m < near.length && made < 4; m++) {
        if (near[m][0] > 0.78) break;
        var jj = near[m][1];
        var kk = i < jj ? i + "-" + jj : jj + "-" + i;
        if (seen[kk]) { made++; continue; }
        var ok = true;
        for (var s2 = 1; s2 <= 3; s2++) {
          var u = s2 / 4;
          var mp = [lerp(nodes[i][0], nodes[jj][0], u), lerp(nodes[i][1], nodes[jj][1], u), lerp(nodes[i][2], nodes[jj][2], u)];
          var dm = nearest(mp, 3);
          if (dm[2] - dm[0] > 0.16) ok = false;
        }
        if (!ok) continue;
        seen[kk] = true;
        edges.push([i, jj]);
        made++;
      }
    }
    var deg = [];
    for (var di = 0; di < nodes.length; di++) deg.push(0);
    for (var e = 0; e < edges.length; e++) { deg[edges[e][0]]++; deg[edges[e][1]]++; }
    // 壁: 互いに糸で結ばれた 3 つの節の三角形
    var adj = {};
    for (var e2 = 0; e2 < edges.length; e2++) { adj[edges[e2][0] + "-" + edges[e2][1]] = true; adj[edges[e2][1] + "-" + edges[e2][0]] = true; }
    var walls = [];
    for (var e3 = 0; e3 < edges.length; e3++) {
      for (var w = 0; w < nodes.length; w++) {
        var x0 = edges[e3][0], x1 = edges[e3][1];
        if (w <= x0 || w <= x1) continue;
        if (adj[x0 + "-" + w] && adj[x1 + "-" + w]) walls.push([x0, x1, w]);
      }
    }
    // 空洞（箱の中に中心があるもの）
    var inner = [];
    for (var vi = 0; vi < voids.length; vi++) {
      var vq = voids[vi];
      if (Math.abs(vq[0]) < 0.8 && Math.abs(vq[1]) < 0.8 && Math.abs(vq[2]) < 0.8) inner.push([vq[0], vq[1], vq[2], nearest(vq, 1)[0]]);
    }
    for (var iv = 0; iv < inner.length; iv++) {
      var md = Infinity;
      for (var nn = 0; nn < nodes.length; nn++) md = Math.min(md, d3(inner[iv], nodes[nn]));
      inner[iv][3] = md * 0.85;
    }
    return { nodes: nodes, edges: edges, deg: deg, walls: walls, voids: inner, r: r };
  }

  function renderStructureWeb(spec, plate) {
    var hl = oneOf(spec.highlight, ["nodes", "filaments", "voids", "none"], "none");
    var hasFil = has(spec.filament_label), hasVoid = has(spec.void_label), obs = !!spec.observer;
    var h = isWide(plate) ? 450 : 520;
    var p = newPic(h, "structure_web");
    var cam = camera(0.6, 0.42, 5.2);
    var corners = [];
    for (var a = -1; a <= 1; a += 2) for (var b = -1; b <= 1; b += 2) for (var c = -1; c <= 1; c += 2) corners.push([a, b, c]);
    var view = fitView(cam, corners, [obs ? 290 : 240, 30, obs ? 740 : 720, h - 30]);
    var web = swGenerate();
    var box = drawBox(p, null, view, -1, 1, -1, 1, -1, 1);
    // 暗い宇宙の窓（箱の影の形）。中の部品は窓の色（明るい光）で描く
    var winPoly = hull(box.S);
    var win = p.add(p.svg, "g", { "class": "pp-sv-win" });
    skyWindow(p, win, "polygon", { points: ptsAttr(winPoly) });
    starField(p, win, inPoly(winPoly), 0, 0, 1000, h, 160, 31);
    p._svWin = true;
    var faces = [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]];
    var boxKey = has(spec.box_label) ? "box" : "";
    var bxg = p.part(boxKey, "neutral", "pp-sv-boxg pp-hbo", win);
    var fgid = grad(p, "neutral", "linearGradient", "face", { x1: "0", y1: "0", x2: "1", y2: "1" }, [[0, "pp-sv-c-kb", 0.5], [1, "pp-sv-c-kb", 0.05]]);
    for (var f = 0; f < faces.length; f++) {
      if (faces[f].indexOf(box.far) < 0) continue;
      var fp = [];
      for (var fi = 0; fi < 4; fi++) fp.push(box.S[faces[f][fi]]);
      win.insertBefore(p.add(win, "polygon", { "class": "pp-sv-face", points: ptsAttr(fp), fill: "url(#" + fgid + ")" }), bxg);
    }
    box.drawBack(bxg);

    // 空洞（見える 3 つを透ける泡で）
    var voidG = p.part(hasVoid ? "voids" : "", "neutral", "pp-sv-voids pp-hbo" + (hl === "voids" ? " pp-sv-hl" : ""), win);
    var vlist = [];
    for (var v = 0; v < web.voids.length; v++) {
      var vc = view(web.voids[v][0], web.voids[v][1], web.voids[v][2]);
      vlist.push({ v: v, c: vc, r: view.len(web.voids[v][3], vc[2]) });
    }
    vlist.sort(function (x, y) { return x.c[2] - y.c[2]; });
    var shownVoids = [];
    for (var vs = 0; vs < vlist.length && shownVoids.length < 3; vs++) {
      var okv = true;
      for (var vt = 0; vt < shownVoids.length; vt++) {
        var ddx = vlist[vs].c[0] - shownVoids[vt].c[0], ddy = vlist[vs].c[1] - shownVoids[vt].c[1];
        if (Math.sqrt(ddx * ddx + ddy * ddy) < (vlist[vs].r + shownVoids[vt].r) * 0.92) okv = false;
      }
      if (okv) shownVoids.push(vlist[vs]);
    }
    for (var sv = shownVoids.length - 1; sv >= 0; sv--) {
      var vv = shownVoids[sv];
      // 暗い泡: 中は窓よりさらに暗く、縁がほのかに光る（highlight が voids のときだけ縁を強める）
      p.add(voidG, "circle", { "class": "pp-sv-void" + (sv === 0 ? " pp-hb" : ""), cx: n1(vv.c[0]), cy: n1(vv.c[1]), r: n1(vv.r), fill: "url(#" + grad(p, "neutral", "radialGradient", hl === "voids" ? "voidhl" : "void", { cx: "46%", cy: "44%", r: "52%" }, [[0, "pp-sv-c-void", 0.98], [0.7, "pp-sv-c-void", 0.9], [0.9, "pp-sv-c-k", hl === "voids" ? 0.3 : 0.14], [1, "pp-sv-c-k", hl === "voids" ? 0.55 : 0.26]]) + ")" });
    }
    // 糸（光の筋 + まわりの粒）
    var filG = p.part(hasFil ? "filaments" : "", "neutral", "pp-sv-fils" + (hl === "filaments" ? " pp-sv-hl" : hl !== "none" ? " pp-sv-mute" : ""), win);
    var r = web.r;
    var filW = hl === "filaments" ? 1.5 : 1;
    var longest = null;
    var order = [];
    for (var e = 0; e < web.edges.length; e++) {
      var A = web.nodes[web.edges[e][0]], B = web.nodes[web.edges[e][1]];
      var sa = view(A[0], A[1], A[2]), sb = view(B[0], B[1], B[2]);
      order.push({ e: e, d: (sa[2] + sb[2]) / 2, sa: sa, sb: sb, A: A, B: B });
    }
    order.sort(function (x, y) { return y.d - x.d; });
    // 壁（糸に囲まれた薄い面）
    for (var wl = 0; wl < web.walls.length; wl++) {
      var wv = web.walls[wl], wp = [];
      for (var wk = 0; wk < 3; wk++) wp.push(view(web.nodes[wv[wk]][0], web.nodes[wv[wk]][1], web.nodes[wv[wk]][2]));
      p.add(filG, "polygon", { "class": "pp-sv-wall", points: ptsAttr(wp), "fill-opacity": Math.round(lerp(0.2, 0.08, view.t((wp[0][2] + wp[1][2] + wp[2][2]) / 3)) * 100) / 100, "stroke-opacity": 0.15 });
    }
    for (var oi = 0; oi < order.length; oi++) {
      var o = order[oi];
      var tn = view.t(o.d);
      // 少したわんだ糸（中点を少し持ち上げる）
      var midp = [(o.A[0] + o.B[0]) / 2 + (r() - 0.5) * 0.08, (o.A[1] + o.B[1]) / 2 + (r() - 0.5) * 0.08, (o.A[2] + o.B[2]) / 2 + (r() - 0.5) * 0.08];
      var sm = view(midp[0], midp[1], midp[2]);
      var dpath = "M" + n1(o.sa[0]) + " " + n1(o.sa[1]) + " Q" + n1(2 * sm[0] - (o.sa[0] + o.sb[0]) / 2) + " " + n1(2 * sm[1] - (o.sa[1] + o.sb[1]) / 2) + " " + n1(o.sb[0]) + " " + n1(o.sb[1]);
      p.add(filG, "path", { "class": "pp-sv-fil-glow", d: dpath, "stroke-width": n1(lerp(12, 5, tn) * filW), "stroke-opacity": Math.round(lerp(0.28, 0.12, tn) * 100) / 100 });
      p.add(filG, "path", { "class": "pp-sv-fil-core" + (oi === order.length - 1 ? " pp-hb" : ""), d: dpath, "stroke-width": n1(lerp(2.2, 0.8, tn) * filW * 10) / 10, "stroke-opacity": Math.round(lerp(0.8, 0.35, tn) * 100) / 100 });
      for (var pk = 0; pk < 9; pk++) {
        var u = r();
        var qx = (1 - u) * (1 - u) * o.sa[0] + 2 * u * (1 - u) * (2 * sm[0] - (o.sa[0] + o.sb[0]) / 2) + u * u * o.sb[0];
        var qy = (1 - u) * (1 - u) * o.sa[1] + 2 * u * (1 - u) * (2 * sm[1] - (o.sa[1] + o.sb[1]) / 2) + u * u * o.sb[1];
        var jit = lerp(7, 3, tn);
        p.add(filG, "circle", { "class": "pp-sv-dust", cx: n1(qx + (r() - 0.5) * jit * 2), cy: n1(qy + (r() - 0.5) * jit * 2), r: n1(lerp(1.7, 0.9, tn)) });
      }
      var len = Math.abs(o.sa[0] - o.sb[0]) + Math.abs(o.sa[1] - o.sb[1]);
      if (tn < 0.55 && (!longest || len > longest.len)) longest = { len: len, m: sm };
    }
    // 節（明るい塊）。奥から手前へ
    var nodeG = p.part("nodes", "neutral", "pp-sv-nodes" + (hl === "nodes" ? " pp-sv-hl" : hl !== "none" ? " pp-sv-mute" : ""), win);
    var no = [];
    for (var ni = 0; ni < web.nodes.length; ni++) {
      var nd = web.nodes[ni];
      no.push({ i: ni, s: view(nd[0], nd[1], nd[2]), deg: web.deg[ni] });
    }
    no.sort(function (x, y) { return y.s[2] - x.s[2]; });
    var bigNode = null;
    var nscale = hl === "nodes" ? 1.3 : 1;
    for (var nj = 0; nj < no.length; nj++) {
      var nn = no[nj];
      var rr = view.len(0.012 + 0.008 * Math.min(5, nn.deg), nn.s[2]) * nscale;
      glow(p, nodeG, nn.s[0], nn.s[1], rr * 4.2, "neutral");
      p.add(nodeG, "circle", { "class": "pp-sv-node" + (nj === no.length - 1 ? " pp-hb" : ""), cx: n1(nn.s[0]), cy: n1(nn.s[1]), r: n1(rr), "fill-opacity": Math.round(lerp(1, 0.55, view.t(nn.s[2])) * 100) / 100 });
      if (view.t(nn.s[2]) < 0.6 && (!bigNode || nn.deg > bigNode.deg || (nn.deg === bigNode.deg && nn.s[2] < bigNode.s[2]))) bigNode = nn;
    }
    if (!bigNode) bigNode = no[no.length - 1];
    box.drawFront(bxg, true);
    p._svWin = false;

    // 見る人と視線
    if (obs) {
      var og = p.part("observer", "neutral", "pp-sv-observer pp-hbo");
      var ex = 120, ey = h - 150;
      var target = view(0, 0, 0);
      var fl = box.S;
      // 視線の円錐（箱の手前の面の端へ）
      var adx = target[0] - ex, ady = target[1] - ey, adl = Math.sqrt(adx * adx + ady * ady);
      var spread = 0.2;
      var aim1 = [ex + (adx * Math.cos(spread) - ady * Math.sin(spread)) * 1.25, ey + (adx * Math.sin(spread) + ady * Math.cos(spread)) * 1.25];
      var aim2 = [ex + (adx * Math.cos(-spread) - ady * Math.sin(-spread)) * 1.25, ey + (adx * Math.sin(-spread) + ady * Math.cos(-spread)) * 1.25];
      void adl;
      p.add(og, "polygon", { "class": "pp-sv-cone", points: ptsAttr([[ex + 18, ey], aim1, aim2]) });
      p.add(og, "line", { "class": "pp-sv-sight", x1: ex + 22, y1: ey, x2: n1(target[0]), y2: n1(target[1]) });
      p.head(og, target[0], target[1], Math.atan2(target[1] - ey, target[0] - ex), 14, "pp-sv-sight-head");
      // 窓の中の部分は光る色で描き直す（暗い地でも視線が見える）
      var wclip = p.uid("sw-winclip");
      p.add(p.add(p.defs, "clipPath", { id: wclip }), "polygon", { points: ptsAttr(winPoly) });
      var ow = p.add(og, "g", { "class": "pp-sv-win", "clip-path": "url(#" + wclip + ")" });
      p.add(ow, "polygon", { "class": "pp-sv-cone", points: ptsAttr([[ex + 18, ey], aim1, aim2]) });
      p.add(ow, "line", { "class": "pp-sv-sight", x1: ex + 22, y1: ey, x2: n1(target[0]), y2: n1(target[1]) });
      p.head(ow, target[0], target[1], Math.atan2(target[1] - ey, target[0] - ex), 14, "pp-sv-sight-head");
      drawEye(p, og, ex, ey, 26);
      p.avoid(ex - 30, ey - 26, ex + 30, ey + 26);
      p.label(spec.observer_label, ex, ey + 34, { key: "observer", ay: "t", fs: 20, w: 210, cls: "pp-lbl-strong" });
      void fl;
    }
    // ラベル（右の列へ引き出す）
    var colX = obs ? 760 : 745;
    p.place(spec.node_label, [
      [colX, bigNode.s[1] - 40, "l", "m"], [colX, 70, "l", "m"], [bigNode.s[0], bigNode.s[1] - 50, "c", "b"]
    ], { key: "nodes", fs: 20, w: 225, cls: "pp-lbl-strong", from: [bigNode.s[0], bigNode.s[1]], leader: true });
    if (hasFil && longest) {
      p.place(spec.filament_label, [
        [colX, longest.m[1], "l", "m"], [colX, h / 2 + 40, "l", "m"], [colX, h - 80, "l", "m"]
      ], { key: "filaments", fs: 20, w: 225, cls: "pp-lbl-strong", from: longest.m, leader: true });
    }
    if (hasVoid) {
      var vz = shownVoids[0];
      winLabel(p.place(spec.void_label, [
        [colX, vz.c[1] + 30, "l", "m"], [colX, h - 60, "l", "m"], [obs ? 40 : 30, 90, "l", "m"], [vz.c[0], vz.c[1], "c", "m"]
      ], { key: "voids", fs: 20, w: 225, cls: "pp-lbl-strong", from: [vz.c[0], vz.c[1]], leader: true }), inPoly(winPoly));
    }
    if (boxKey) {
      var tl = box.S[0];
      var topY = Infinity, topX = 0;
      for (var bi = 0; bi < 8; bi++) if (box.S[bi][1] < topY) { topY = box.S[bi][1]; topX = box.S[bi][0]; }
      p.place(spec.box_label, [
        [obs ? 30 : 30, 26, "l", "t"], [topX - 30, topY - 8, "r", "b"], [30, h - 30, "l", "b"]
      ], { key: "box", fs: 20, w: obs ? 240 : 200, cls: "pp-lbl-strong", from: [tl[0], tl[1]] });
    }
    setAnchor(p, "nodes", bigNode.s[0], bigNode.s[1]);
    if (longest) setAnchor(p, "filaments", longest.m[0], longest.m[1]);
    if (shownVoids.length) setAnchor(p, "voids", shownVoids[0].c[0], shownVoids[0].c[1] - shownVoids[0].r * 0.7);
    if (obs) setAnchor(p, "observer", ex, ey - 14);
    var btop = box.S[0];
    for (var bt = 0; bt < 8; bt++) if (box.S[bt][1] < btop[1]) btop = box.S[bt];
    setAnchor(p, "box", btop[0], btop[1]);
    return p.finish(plate);
  }

  // ===========================================================================
  // 4. sightline_distortion — 見る人からの奥行き方向だけ、位置がずれて見える。
  // ===========================================================================
  function renderSightlineDistortion(spec, plate) {
    var eff = oneOf(spec.effect, ["squashed", "stretched", "both"], "both");
    var doSq = eff !== "stretched", doSt = eff !== "squashed";
    var hasMotion = has(spec.motion_label);
    var h = isWide(plate) ? 476 : 520;
    var p = newPic(h, "sightline_distortion");
    var panels = [[24, 470], [530, 976]];
    var top = 56, bot = h - 18;
    var r = bump(4);
    // 大きな集まりと小さな塊の点（実際の配置）
    var bigPts = [], smallPts = [];
    var i;
    for (i = 0; i < 70; i++) {
      var ra = Math.sqrt(r()) * 0.95, th = r() * TAU;
      bigPts.push([Math.cos(th) * ra, Math.sin(th) * ra, r()]);
    }
    for (i = 0; i < 24; i++) {
      var rs = Math.sqrt(r()) * 0.9, ts = r() * TAU;
      smallPts.push([Math.cos(ts) * rs, Math.sin(ts) * rs, r(), r() * TAU]);
    }
    var eyes = [];
    for (var pi = 0; pi < 2; pi++) {
      var px0 = panels[pi][0], px1 = panels[pi][1], pw = px1 - px0, pcx = (px0 + px1) / 2;
      var seen = pi === 1;
      var key = seen ? "seen" : "real";
      // コマは暗い宇宙の窓
      var winP = p.add(p.svg, "g", { "class": "pp-sv-win" });
      p._svWin = true;
      // 窓の地（塗り・距離の輪・星・視線）は部品の外に置く（強調のとき薄くしない）
      skyWindow(p, winP, "rect", { x: px0, y: top, width: pw, height: bot - top, rx: 14 });
      var pgBack = p.add(winP, "g", { "class": "pp-sv-winbg" });
      var pg = p.part(key, "neutral", "pp-sv-panel pp-hbo", winP);
      p.add(pg, "rect", { "class": "pp-sv-win-edge pp-hb", x: px0, y: top, width: pw, height: bot - top, rx: 14 });
      var ex = pcx, ey = bot - 66;
      // 距離の輪（見る人からの奥行き）
      var clipId = p.uid("sl-clip-" + pi);
      var cp = p.add(p.defs, "clipPath", { id: clipId });
      p.add(cp, "rect", { x: px0, y: top, width: pw, height: bot - top, rx: 14 });
      var rings = p.add(pgBack, "g", { "clip-path": "url(#" + clipId + ")" });
      for (var rk = 1; rk <= 5; rk++) {
        var rad = rk * 88;
        p.add(rings, "circle", { "class": "pp-sv-range", cx: n1(ex), cy: n1(ey), r: rad, "stroke-opacity": Math.round(lerp(0.5, 0.18, rk / 5) * 100) / 100 });
      }
      for (var st = 0; st < 40; st++) p.add(rings, "circle", { "class": "pp-sv-star", cx: n1(px0 + r() * pw), cy: n1(top + r() * (bot - top)), r: n1(0.6 + r() * 0.9) });
      // 物体の位置
      var objs = [];
      if (doSq) objs.push({ kind: "squashed", cx: doSt ? px0 + pw * 0.36 : pcx, cy: doSt ? 200 : 210, R: doSt ? 80 : 96, first: true });
      if (doSt && doSq) {
        objs.push({ kind: "stretched", cx: px0 + pw * 0.8, cy: 250, R: 21, first: true });
        objs.push({ kind: "stretched", cx: px0 + pw * 0.72, cy: 118, R: 17 });
      } else if (doSt) {
        objs.push({ kind: "stretched", cx: px0 + pw * 0.5, cy: 196, R: 25, first: true });
        objs.push({ kind: "stretched", cx: px0 + pw * 0.2, cy: 214, R: 20 });
        objs.push({ kind: "stretched", cx: px0 + pw * 0.8, cy: 226, R: 21 });
      }
      for (var oi = 0; oi < objs.length; oi++) {
        var ob = objs[oi];
        // 視線（目からその物体へ、その先まで）
        var dx = ob.cx - ex, dy = ob.cy - ey, dl = Math.sqrt(dx * dx + dy * dy);
        var ux = dx / dl, uy = dy / dl;
        var sx2 = ex + ux * (dl + ob.R * (seen && ob.kind === "stretched" ? 4.4 : 1.6) + 20);
        var sy2 = ey + uy * (dl + ob.R * (seen && ob.kind === "stretched" ? 4.4 : 1.6) + 20);
        p.add(rings, "line", { "class": "pp-sv-sight", x1: n1(ex + ux * 30), y1: n1(ey + uy * 30), x2: n1(sx2), y2: n1(sy2) });
        var og = p.part(ob.kind, "neutral", "pp-sv-obj pp-hbo", winP);
        var fac = !seen ? 1 : ob.kind === "squashed" ? 0.36 : 4.2;
        var src = ob.kind === "squashed" ? bigPts : smallPts;
        // 実際の形の輪郭（見かけの側では点線の影として残す）
        if (seen) {
          p.add(og, "circle", { "class": "pp-sv-ghost-ring", cx: n1(ob.cx), cy: n1(ob.cy), r: n1(ob.R) });
        }
        // 見かけの形の外形（楕円・視線の向きに）
        var ang = Math.atan2(uy, ux) * 180 / Math.PI;
        var ell = p.add(og, "ellipse", { "class": "pp-sv-obj-halo pp-hb", cx: n1(ob.cx), cy: n1(ob.cy), rx: n1(ob.R * fac * 1.06 + 4), ry: n1(ob.R * 1.06 + 4), transform: "rotate(" + n1(ang) + " " + n1(ob.cx) + " " + n1(ob.cy) + ")", fill: "url(#" + glowGrad(p, "neutral") + ")" });
        void ell;
        for (var q = 0; q < src.length; q++) {
          var lx = src[q][0] * ob.R, ly = src[q][1] * ob.R;
          // 視線方向（radial）と横方向に分けて、radial だけを縮める・伸ばす
          var rad2 = lx * ux + ly * uy, tan = -lx * uy + ly * ux;
          rad2 *= fac;
          var qx = ob.cx + rad2 * ux - tan * uy, qy = ob.cy + rad2 * uy + tan * ux;
          p.add(og, "circle", { "class": "pp-sv-member", cx: n1(qx), cy: n1(qy), r: n1(ob.kind === "squashed" ? 2.6 + src[q][2] * 1.4 : 2.6 + src[q][2] * 0.8) });
        }
        // 動き（実際の側に矢印）
        if (!seen) {
          var mg = p.part(hasMotion ? "motion" : "", "neutral", "pp-sv-motion", winP);
          if (ob.kind === "squashed") {
            for (var ma = 0; ma < 8; ma++) {
              var an = ma * TAU / 8 + 0.3;
              p.arrow(mg, ob.cx + Math.cos(an) * (ob.R + 40), ob.cy + Math.sin(an) * (ob.R + 40), ob.cx + Math.cos(an) * (ob.R + 8), ob.cy + Math.sin(an) * (ob.R + 8), { w: 4.4, head: 15, cls: "pp-sv-move", headCls: "pp-sv-move-head" });
            }
          } else {
            for (var mb = 0; mb < 6; mb++) {
              var sp = smallPts[mb * 3];
              var bx = ob.cx + sp[0] * ob.R, by = ob.cy + sp[1] * ob.R;
              p.arrow(mg, bx, by, bx + Math.cos(sp[3]) * 24, by + Math.sin(sp[3]) * 24, { w: 3.4, head: 12, cls: "pp-sv-move", headCls: "pp-sv-move-head" });
            }
          }
        }
        ob.ang = ang; ob.fac = fac;
        p.avoid(ob.cx - ob.R * (seen && ob.kind === "squashed" ? 1 : 1) - 6, ob.cy - ob.R * (seen && ob.kind === "stretched" ? 4.4 : 1) - 6, ob.cx + ob.R + 6, ob.cy + ob.R * (seen && ob.kind === "stretched" ? 4.4 : 1) + 6);
      }
      // 見る人
      var eg = p.part("observer", "neutral", "pp-sv-observer pp-hbo", winP);
      p._svWin = false;
      var inP = inRect(px0, top, px1, bot);
      drawEye(p, eg, ex, ey, 24);
      eyes.push([ex, ey]);
      p.avoid(ex - 30, ey - 24, ex + 30, ey + 24);
      p.label(seen ? spec.seen_label : spec.real_label, pcx, 8, { key: key, ay: "t", fs: 20, w: pw - 20, cls: "pp-lbl-strong" });
      if (seen) {
        for (var oj = 0; oj < objs.length; oj++) {
          var o2 = objs[oj];
          if (!o2.first) continue;
          var lab = o2.kind === "squashed" ? spec.squashed_label : spec.stretched_label;
          var tipY = o2.kind === "stretched" ? o2.cy - o2.R * 4.2 : o2.cy - o2.R * 0.4;
          winLabel(p.place(lab, [
            o2.kind === "squashed" ? [o2.cx - 10, o2.cy + o2.R * 0.45 + 30, "c", "t"] : (doSq ? [px1 - 10, o2.cy + 100, "r", "t"] : [o2.cx - o2.R - 12, tipY - 4, "r", "m"]),
            [o2.cx, top + 10, "c", "t"], [o2.cx + 20, o2.cy + 96, "c", "t"], [px1 - 8, top + 10, "r", "t"]
          ], { key: o2.kind, fs: 20, w: 200, cls: "pp-lbl-strong", from: [o2.cx, o2.kind === "stretched" ? tipY + 14 : o2.cy + o2.R * 0.3], leader: true }), inP);
        }
      } else if (hasMotion) {
        var o0 = objs[0];
        winLabel(p.place(spec.motion_label, [
          [o0.cx, o0.cy + o0.R + 52, "c", "t"], [px0 + 12, top + 52, "l", "t"], [px1 - 12, top + 52, "r", "t"]
        ], { key: "motion", fs: 20, w: 220, cls: "pp-lbl-strong", from: [o0.cx + 6, o0.cy + o0.R + 36] }), inP);
      }
    }
    // 実際 → 見かけ
    var bg = p.add(p.svg, "g", { "class": "pp-sv-between" });
    p.arrow(bg, 476, 230, 524, 230, { w: 5, head: 16, cls: "pp-flow", headCls: "pp-flow-head" });
    winLabel(p.label(spec.observer_label, eyes[0][0], eyes[0][1] + 26, { key: "observer", ay: "t", fs: 20, w: 220, cls: "pp-lbl-strong" }), inRect(0, 0, 1000, h));
    winLabel(p.label(spec.observer_label, eyes[1][0], eyes[1][1] + 26, { key: "observer", ay: "t", fs: 20, w: 220, cls: "pp-lbl-strong" }), inRect(0, 0, 1000, h));
    // 見かけのコマ（最後に描いた objs）の塊の縁
    for (var so = 0; so < objs.length; so++) {
      if (!objs[so].first) continue;
      var oo = objs[so];
      if (oo.kind === "squashed") setAnchor(p, "squashed", oo.cx, oo.cy - oo.R * 0.42, true);
      else setAnchor(p, "stretched", oo.cx, oo.cy - oo.R * 3.6, true);
    }
    setAnchor(p, "observer", eyes[1][0], eyes[1][1] - 14);
    setAnchor(p, "real", (panels[0][0] + panels[0][1]) / 2, top + 30);
    setAnchor(p, "seen", (panels[1][0] + panels[1][1]) / 2, top + 30);
    return p.finish(plate);
  }

  // ===========================================================================
  // 5. point_tuples — 空間に散らばる点と、2・3・4 個組。
  // ===========================================================================
  var PT_SHAPES = {
    2: [[-0.34, 0, -0.08], [0.34, 0.1, 0.18]],
    3: [[-0.38, -0.04, -0.2], [0.36, -0.12, -0.14], [-0.02, 0.16, 0.34]],
    4: [[-0.42, -0.2, -0.22], [0.36, -0.26, -0.12], [0.44, 0.22, 0.26], [-0.3, 0.3, 0.2]]
  };

  function renderPointTuples(spec, plate) {
    var tuples = arr(spec.tuples).slice(0, 3);
    need(tuples.length >= 1);
    var nt = tuples.length;
    var hasNote = has(spec.note_label);
    var h = (hasNote ? 500 : 460) - (isWide(plate) ? 50 : 0);
    var p = newPic(h, "point_tuples");
    var cam = camera(0.22, 0.58, 7);
    var X = 2.1, Y = 1.05, Z = 0.55;
    var corners = [];
    for (var a = -1; a <= 1; a += 2) for (var b = -1; b <= 1; b += 2) for (var c = -1; c <= 1; c += 2) corners.push([a * X, b * Y, c * Z]);
    var view = fitView(cam, corners, [40, 36, 960, h - (hasNote ? 120 : 76)]);
    var box = drawBox(p, null, view, -X, X, -Y, Y, -Z, Z);
    var winPoly = hull(box.S), inWin = inPoly(winPoly);
    var win = p.add(p.svg, "g", { "class": "pp-sv-win" });
    skyWindow(p, win, "polygon", { points: ptsAttr(winPoly) });
    starField(p, win, inWin, 0, 0, 1000, h, 120, 41);
    p._svWin = true;
    var pg = p.part("points", "neutral", "pp-sv-points", win);
    // 床（箱の底の面）の淡い面
    var fl = [view(-X, -Y, -Z), view(X, -Y, -Z), view(X, Y, -Z), view(-X, Y, -Z)];
    var floorEl = p.add(win, "polygon", { "class": "pp-sv-floor", points: ptsAttr(fl), fill: "url(#" + grad(p, "neutral", "linearGradient", "floor", { x1: "0", y1: "1", x2: "0", y2: "0" }, [[0, "pp-sv-c-kb", 0.8], [1, "pp-sv-c-kb", 0.1]]) + ")" });
    win.insertBefore(floorEl, pg); // 窓の地（床）は部品の外（強調で薄くしない）
    box.drawBack(pg);
    var r = bump(5);
    var anchors = nt === 1 ? [0] : nt === 2 ? [-1.0, 1.0] : [-1.38, 0, 1.38];
    var cloud = [];
    for (var i = 0; i < 170; i++) {
      var q = [(r() * 2 - 1) * X * 0.95, (r() * 2 - 1) * Y * 0.92, (r() * 2 - 1) * Z * 0.9];
      var close = false;
      for (var an = 0; an < anchors.length; an++) if (Math.abs(q[0] - anchors[an]) < 0.42 && Math.abs(q[1] + 0.05) < 0.4 && Math.abs(q[2]) < 0.5) close = true;
      if (!close) cloud.push(view(q[0], q[1], q[2]));
    }
    cloud.sort(function (x, y) { return y[2] - x[2]; });
    var refPt = null;
    for (var ci = 0; ci < cloud.length; ci++) {
      var cp = cloud[ci];
      var t = view.t(cp[2]);
      // 光る点（銀河）: 暈 + 明るい中心。奥ほど小さく淡い
      glow(p, pg, cp[0], cp[1], lerp(9, 4, t), "neutral", "pp-sv-ptglow");
      p.add(pg, "circle", { "class": "pp-sv-pt" + (ci === cloud.length - 1 ? " pp-hb" : ""), cx: n1(cp[0]), cy: n1(cp[1]), r: n1(lerp(2.6, 1.1, t)), "fill-opacity": Math.round(lerp(1, 0.5, t) * 100) / 100 });
      if (!refPt && t < 0.4 && cp[0] < 300 && cp[1] < h * 0.62) refPt = cp;
    }
    if (!refPt) refPt = cloud[cloud.length - 1];
    var tpos = [];
    for (var k = 0; k < nt; k++) {
      var tu = tuples[k];
      need(isObj(tu));
      var size = tu.size === 2 || tu.size === 3 || tu.size === 4 ? tu.size : Number(tu.size);
      need(size === 2 || size === 3 || size === 4);
      var role = tu.role;
      var key = "tuples/" + k;
      var tg = p.part(key, role, "pp-sv-tuple pp-hbo", win);
      var shp = PT_SHAPES[size];
      var V = [];
      for (var s = 0; s < shp.length; s++) V.push(view(anchors[k] + shp[s][0] * (nt === 3 ? 1.35 : 1.6), -0.05 + shp[s][1] * 1.5, shp[s][2] * 1.2));
      // 面（透ける）
      if (size === 3) {
        p.add(tg, "polygon", { "class": "pp-sv-tface pp-fkb", points: ptsAttr(V) });
      } else if (size === 4) {
        // 4 点の組: 四角形（少し傾いた面）と 2 本の対角線
        p.add(tg, "polygon", { "class": "pp-sv-tface pp-fkb", points: ptsAttr(V) });
      }
      var E = size === 2 ? [[0, 1]] : size === 3 ? [[0, 1], [1, 2], [2, 0]] : [[0, 1], [1, 2], [2, 3], [3, 0]];
      // 4 個組の描き方: plain = 四角形 + 対角線、diagonals = 対角線を太く、split_pairs = 2 個組 2 つに色分け
      var style = size === 4 ? oneOf(tu.style, ["plain", "split_pairs", "diagonals"], "plain") : "plain";
      var lineAt = function (a2, b2, cls) {
        p.add(tg, "line", { "class": cls, x1: n1(V[a2][0]), y1: n1(V[a2][1]), x2: n1(V[b2][0]), y2: n1(V[b2][1]) });
      };
      if (style === "split_pairs") {
        // 組の外周は淡い点線、2 つの対（0-1 と 2-3）を太い線で。片方は役割の色、もう片方は中間色
        lineAt(1, 2, "pp-sk pp-sv-tedge pp-sv-tedge-back");
        lineAt(3, 0, "pp-sk pp-sv-tedge pp-sv-tedge-back");
        lineAt(0, 1, "pp-sk pp-sv-tpair pp-hb");
        var pairB = p.add(tg, "g", { "class": "pp-k-neutral" });
        p.add(pairB, "line", { "class": "pp-sk pp-sv-tpair", x1: n1(V[2][0]), y1: n1(V[2][1]), x2: n1(V[3][0]), y2: n1(V[3][1]) });
      } else {
        if (size === 4) {
          lineAt(0, 2, "pp-sk " + (style === "diagonals" ? "pp-sv-tdiag-strong" : "pp-sv-tdiag"));
          lineAt(1, 3, "pp-sk " + (style === "diagonals" ? "pp-sv-tdiag-strong" : "pp-sv-tdiag"));
        }
        for (var ei = 0; ei < E.length; ei++) {
          lineAt(E[ei][0], E[ei][1], "pp-sk pp-sv-tedge" + (style === "diagonals" ? " pp-sv-tedge-thin" : "") + (ei === 0 ? " pp-hb" : ""));
        }
      }
      // 床への影の線（点が空間のどこに浮いているかを見せる）
      for (var sd = 0; sd < shp.length; sd++) {
        var wx = anchors[k] + shp[sd][0] * (nt === 3 ? 1.35 : 1.6), wy = -0.05 + shp[sd][1] * 1.5;
        var fl0 = view(wx, wy, -Z);
        p.add(tg, "line", { "class": "pp-sv-drop", x1: n1(V[sd][0]), y1: n1(V[sd][1]), x2: n1(fl0[0]), y2: n1(fl0[1]) });
        p.add(tg, "ellipse", { "class": "pp-sv-dropdot", cx: n1(fl0[0]), cy: n1(fl0[1]), rx: 6, ry: 2.4 });
      }
      var order = [];
      for (var vo = 0; vo < V.length; vo++) order.push(vo);
      order.sort(function (x, y) { return V[y][2] - V[x][2]; });
      var mnx = Infinity, mxx = -Infinity, mny = Infinity, mxy = -Infinity;
      for (var vi = 0; vi < order.length; vi++) {
        var vp = V[order[vi]];
        ball(p, style === "split_pairs" && order[vi] >= 2 ? p.add(tg, "g", { "class": "pp-k-neutral" }) : tg, vp[0], vp[1], lerp(13, 9, view.t(vp[2])), style === "split_pairs" && order[vi] >= 2 ? "neutral" : role);
        mnx = Math.min(mnx, vp[0]); mxx = Math.max(mxx, vp[0]); mny = Math.min(mny, vp[1]); mxy = Math.max(mxy, vp[1]);
      }
      p.avoid(mnx - 14, mny - 14, mxx + 14, mxy + 14);
      tpos.push({ k: k, tu: tu, cx: (mnx + mxx) / 2, top: mny, bot: mxy, v0: V[0] });
    }
    box.drawFront(pg);
    p._svWin = false;
    var lw = nt === 3 ? 270 : 330;
    for (var li = 0; li < tpos.length; li++) {
      var tp = tpos[li];
      winLabel(p.place(tp.tu.label, [
        [tp.cx, tp.top - 22, "c", "b"], [tp.cx + 70, tp.top - 22, "c", "b"], [tp.cx - 70, tp.top - 22, "c", "b"], [tp.cx, tp.bot + 34, "c", "t"], [tp.cx, h - (hasNote ? 64 : 10), "c", "b"]
      ], { key: "tuples/" + tp.k, role: tp.tu.role, fs: 20, w: lw, cls: "pp-lbl-strong pp-lbl-boxed", from: [tp.cx, tp.top] }), inWin);
    }
    // 見る人と視線の向き（奥行き方向）
    if (spec.sightline) {
      var sgp = p.part("sightline", "neutral", "pp-sv-observer pp-hbo");
      var nearC = view(-X, -Y, 0), farC = view(-X * 0.15, Y * 0.95, 0);
      var ex2 = Math.max(60, nearC[0] - 70), ey2 = Math.min(h - 120, nearC[1] + 70);
      var sdx = farC[0] - ex2, sdy = farC[1] - ey2, sdl = Math.sqrt(sdx * sdx + sdy * sdy);
      var tip = [ex2 + sdx * 0.98, ey2 + sdy * 0.98];
      p.arrow(sgp, ex2 + sdx / sdl * 30, ey2 + sdy / sdl * 30, tip[0], tip[1], { w: 4, head: 16, cls: "pp-sv-sightarrow", headCls: "pp-sv-sightarrow-head" });
      var swc = p.uid("pt-winclip");
      p.add(p.add(p.defs, "clipPath", { id: swc }), "polygon", { points: ptsAttr(winPoly) });
      var sgw = p.add(sgp, "g", { "class": "pp-sv-win", "clip-path": "url(#" + swc + ")" });
      p.arrow(sgw, ex2 + sdx / sdl * 30, ey2 + sdy / sdl * 30, tip[0], tip[1], { w: 4, head: 16, cls: "pp-sv-sightarrow", headCls: "pp-sv-sightarrow-head" });
      drawEye(p, sgp, ex2, ey2, 24);
      p.avoid(ex2 - 30, ey2 - 24, ex2 + 30, ey2 + 24);
      p.avoidPath([[ex2, ey2], [(ex2 + tip[0]) / 2, (ey2 + tip[1]) / 2], tip], 14);
      winLabel(p.place(spec.sightline_label, [[Math.max(16, ex2 - 44), ey2 + 30, "l", "t"], [ex2, ey2 - 30, "c", "b"]], { key: "sightline", fs: 20, w: 170, cls: "pp-lbl-strong" }), inWin);
    }
    p.place(spec.points_label, [
      [24, 18, "l", "t"], [976, 18, "r", "t"], [24, h - (hasNote ? 64 : 10), "l", "b"]
    ], { key: "points", fs: 20, w: 300, cls: "pp-lbl-strong", from: [refPt[0], refPt[1]], leader: true });
    // 組から数える量: 組の図形から下の小さな計器（棒のアイコン）へ矢印を引き、その横に札を置く
    if (hasNote) {
      var ng = p.add(p.svg, "g", { "class": "pp-sv-note" });
      var nIy = h - 38, nIx = clamp(tpos[0].cx - 120, 40, 600);
      var nIw = 48, nIh = 36;
      p.add(ng, "rect", { "class": "pp-sv-meter", x: n1(nIx - nIw / 2), y: n1(nIy - nIh / 2), width: nIw, height: nIh, rx: 6 });
      var mh = [0.35, 0.8, 0.55];
      for (var mbI = 0; mbI < 3; mbI++) {
        var mbh = (nIh - 12) * mh[mbI];
        p.add(ng, "rect", { "class": "pp-sv-meterbar", x: n1(nIx - nIw / 2 + 8 + mbI * 12), y: n1(nIy + nIh / 2 - 6 - mbh), width: 8, height: n1(mbh), rx: 1.5 });
      }
      for (var nt2 = 0; nt2 < tpos.length; nt2++) {
        var fromN = [tpos[nt2].cx, tpos[nt2].bot + 14];
        p.curveArrow(ng, fromN[0], fromN[1], (fromN[0] + nIx) / 2, nIy - nIh / 2 - 34, nIx + (nt2 - (tpos.length - 1) / 2) * 10, nIy - nIh / 2 - 3, { w: 2.6, head: 12, cls: "pp-sv-notearrow pp-nofill", headCls: "pp-sv-notearrow-head" });
      }
      p.avoid(nIx - nIw / 2, nIy - nIh / 2, nIx + nIw / 2, nIy + nIh / 2);
      p.label(spec.note_label, nIx + nIw / 2 + 12, nIy, { ax: "l", ay: "m", fs: 20, w: Math.min(620, 990 - (nIx + nIw / 2 + 12)), cls: "pp-lbl-strong" });
    }
    for (var ta = 0; ta < tpos.length; ta++) setAnchor(p, "tuples/" + tpos[ta].k, tpos[ta].v0[0], tpos[ta].v0[1]);
    setAnchor(p, "points", refPt[0], refPt[1]);
    if (spec.sightline) setAnchor(p, "sightline", ex2, ey2 - 12);
    return p.finish(plate);
  }

  // ===========================================================================
  // 6. nested_zoom — 大きなものから小さなものへ。円の中の一部を次の円に拡大する。
  // ===========================================================================
  var NZ_SPACE_IMAGES = ["web", "cluster", "spiral", "clump", "star_system", "survey_volume"];
  var NZ_IMAGES = ["web", "cluster", "spiral", "clump", "star_system", "lattice", "atom", "nucleus",
    "composite_particle", "point_particle", "survey_volume", "instrument"];

  // 円（中心 cx, cy・半径 R）の中に image を描く。次の円へ拡大する場所 {x, y, r}（画面座標）を返す。
  function nzImage(p, g, image, cx, cy, R, idx) {
    var U = function (x, y) { return [cx + x * R, cy + y * R]; };
    var r = bump(60 + idx);
    var i, q, a, s;
    var lw = function (w) { return n1(w * R / 90 * 10) / 10; };
    if (image === "web") {
      var nodes = [];
      var tries = 0;
      while (nodes.length < 22 && tries++ < 3000) {
        q = [r() * 1.9 - 0.95, r() * 1.9 - 0.95];
        if (q[0] * q[0] + q[1] * q[1] > 0.95) continue;
        var ok = true;
        for (i = 0; i < nodes.length; i++) if (Math.abs(nodes[i][0] - q[0]) + Math.abs(nodes[i][1] - q[1]) < 0.3) ok = false;
        if (ok) nodes.push(q);
      }
      nodes[0] = [0.28, -0.12];
      for (i = 0; i < nodes.length; i++) {
        var near = [];
        for (var j = 0; j < nodes.length; j++) if (j !== i) near.push([Math.abs(nodes[i][0] - nodes[j][0]) + Math.abs(nodes[i][1] - nodes[j][1]), j]);
        near.sort(function (x, y) { return x[0] - y[0]; });
        for (var m = 0; m < 2; m++) {
          a = U(nodes[i][0], nodes[i][1]); s = U(nodes[near[m][1]][0], nodes[near[m][1]][1]);
          p.add(g, "line", { "class": "pp-sv-fil-glow", x1: n1(a[0]), y1: n1(a[1]), x2: n1(s[0]), y2: n1(s[1]), "stroke-width": lw(9), "stroke-opacity": 0.18 });
          p.add(g, "line", { "class": "pp-sv-fil-core", x1: n1(a[0]), y1: n1(a[1]), x2: n1(s[0]), y2: n1(s[1]), "stroke-width": lw(1.6), "stroke-opacity": 0.7 });
        }
      }
      for (i = 0; i < 60; i++) {
        var e0 = nodes[Math.floor(r() * nodes.length)];
        a = U(e0[0] + (r() - 0.5) * 0.3, e0[1] + (r() - 0.5) * 0.3);
        p.add(g, "circle", { "class": "pp-sv-dust", cx: n1(a[0]), cy: n1(a[1]), r: lw(1.3) });
      }
      for (i = 0; i < nodes.length; i++) { a = U(nodes[i][0], nodes[i][1]); glow(p, g, a[0], a[1], R * (i % 4 === 0 ? 0.14 : 0.09), "neutral"); }
      q = U(0.28, -0.12);
      return { x: q[0], y: q[1], r: R * 0.2 };
    }
    if (image === "cluster") {
      glow(p, g, cx, cy, R * 0.85, "neutral", "pp-sv-faint");
      for (i = 0; i < 34; i++) {
        var rr = Math.pow(r(), 1.3) * 0.75, th = r() * TAU;
        a = U(Math.cos(th) * rr, Math.sin(th) * rr * 0.85);
        galaxy(p, g, a[0], a[1], R * (0.075 + r() * 0.06), r() * 180, "neutral");
      }
      q = U(0.34, 0.2);
      galaxy(p, g, q[0], q[1], R * 0.11, 30, "neutral");
      return { x: q[0], y: q[1], r: R * 0.16 };
    }
    if (image === "spiral") {
      var sg = p.add(g, "g", { transform: "translate(" + n1(cx) + " " + n1(cy) + ") rotate(-22) scale(1 0.62)" });
      glow(p, sg, 0, 0, R * 0.95, "neutral", "pp-sv-faint");
      for (var arm = 0; arm < 2; arm++) {
        var ap = [];
        for (i = 0; i <= 60; i++) {
          var tt = i / 60 * 4.4;
          var rad = R * 0.1 * Math.exp(0.48 * tt);
          var ang = tt + arm * Math.PI;
          ap.push([Math.cos(ang) * Math.min(rad, R * 0.9), Math.sin(ang) * Math.min(rad, R * 0.9)]);
        }
        p.add(sg, "path", { "class": "pp-sv-arm", d: smoothD(ap), "stroke-width": lw(10) });
        p.add(sg, "path", { "class": "pp-sv-arm-core", d: smoothD(ap), "stroke-width": lw(2.4) });
        for (i = 6; i < ap.length; i += 3) p.add(sg, "circle", { "class": "pp-sv-dust", cx: n1(ap[i][0] + (r() - 0.5) * R * 0.1), cy: n1(ap[i][1] + (r() - 0.5) * R * 0.1), r: lw(1.6) });
      }
      glow(p, sg, 0, 0, R * 0.26, "neutral");
      // 拡大する場所: 腕の上の一点（傾けた座標を画面へ戻す）
      var tt2 = 3.3, rad2 = R * 0.1 * Math.exp(0.48 * tt2);
      var lx = Math.cos(tt2) * rad2, ly = Math.sin(tt2) * rad2 * 0.62;
      var c22 = Math.cos(-22 * Math.PI / 180), s22 = Math.sin(-22 * Math.PI / 180);
      return { x: cx + lx * c22 - ly * s22, y: cy + lx * s22 + ly * c22, r: R * 0.15 };
    }
    if (image === "clump") {
      glow(p, g, cx, cy, R * 0.82, "neutral");
      for (i = 0; i < 46; i++) {
        var rc = Math.pow(r(), 0.8) * 0.62, tc = r() * TAU;
        a = U(Math.cos(tc) * rc, Math.sin(tc) * rc);
        p.add(g, "circle", { "class": "pp-sv-member", cx: n1(a[0]), cy: n1(a[1]), r: lw(2.4 + r() * 1.5) });
      }
      return { x: cx + R * 0.05, y: cy - R * 0.05, r: R * 0.2 };
    }
    if (image === "star_system") {
      for (i = 0; i < 3; i++) {
        var orr = 0.32 + i * 0.22;
        p.add(g, "ellipse", { "class": "pp-sv-orbit", cx: n1(cx), cy: n1(cy), rx: n1(R * orr), ry: n1(R * orr * 0.36), "stroke-width": lw(1.6) });
      }
      glow(p, g, cx, cy, R * 0.34, "neutral");
      ball(p, g, cx, cy, R * 0.1, "neutral", null, true);
      var planets = [[0.32, 0.4], [0.54, 2.6], [0.76, 1.2]];
      var pr = null;
      for (i = 0; i < planets.length; i++) {
        a = U(Math.cos(planets[i][1]) * planets[i][0], Math.sin(planets[i][1]) * planets[i][0] * 0.36);
        ball(p, g, a[0], a[1], R * (0.045 + i * 0.012), "neutral");
        if (i === 2) pr = a;
      }
      return { x: pr[0], y: pr[1], r: R * 0.12 };
    }
    if (image === "lattice") {
      var latCam = camera(0.6, 0.5, 6);
      var lp = [];
      for (var ix = -1; ix <= 1; ix++) for (var iy = -1; iy <= 1; iy++) for (var iz = -1; iz <= 1; iz++) lp.push([ix, iy, iz]);
      var lv = fitView(latCam, lp, [cx - R * 0.62, cy - R * 0.62, cx + R * 0.62, cy + R * 0.62]);
      var lines = [];
      for (i = 0; i < lp.length; i++) for (var j2 = i + 1; j2 < lp.length; j2++) {
        var dd = Math.abs(lp[i][0] - lp[j2][0]) + Math.abs(lp[i][1] - lp[j2][1]) + Math.abs(lp[i][2] - lp[j2][2]);
        if (dd === 1) lines.push([lp[i], lp[j2]]);
      }
      for (i = 0; i < lines.length; i++) {
        var la = lv(lines[i][0][0], lines[i][0][1], lines[i][0][2]), lb = lv(lines[i][1][0], lines[i][1][1], lines[i][1][2]);
        p.add(g, "line", { "class": "pp-sv-bond", x1: n1(la[0]), y1: n1(la[1]), x2: n1(lb[0]), y2: n1(lb[1]), "stroke-width": lw(2), "stroke-opacity": Math.round(lerp(0.75, 0.3, lv.t((la[2] + lb[2]) / 2)) * 100) / 100 });
      }
      var lps = [];
      for (i = 0; i < lp.length; i++) lps.push(lv(lp[i][0], lp[i][1], lp[i][2]));
      lps.sort(function (x, y) { return y[2] - x[2]; });
      for (i = 0; i < lps.length; i++) ball(p, g, lps[i][0], lps[i][1], R * lerp(0.085, 0.055, lv.t(lps[i][2])), "neutral");
      q = lps[lps.length - 1];
      return { x: q[0], y: q[1], r: R * 0.14 };
    }
    if (image === "atom") {
      glow(p, g, cx, cy, R * 0.8, "neutral", "pp-sv-faint");
      for (i = 0; i < 3; i++) {
        p.add(g, "ellipse", { "class": "pp-sv-orbit", cx: n1(cx), cy: n1(cy), rx: n1(R * 0.66), ry: n1(R * 0.22), transform: "rotate(" + (i * 60 - 30) + " " + n1(cx) + " " + n1(cy) + ")", "stroke-width": lw(1.8) });
        var ea = i * 2.1 + 0.6, ec = Math.cos(ea) * 0.66, es = Math.sin(ea) * 0.22, rot = (i * 60 - 30) * Math.PI / 180;
        ball(p, g, cx + R * (ec * Math.cos(rot) - es * Math.sin(rot)), cy + R * (ec * Math.sin(rot) + es * Math.cos(rot)), R * 0.05, "neutral");
      }
      ball(p, g, cx, cy, R * 0.1, "neutral");
      return { x: cx, y: cy, r: R * 0.14 };
    }
    if (image === "nucleus") {
      var nuc = [];
      for (i = 0; i < 16; i++) {
        var rn = Math.pow(r(), 0.5) * 0.42, tn = r() * TAU;
        nuc.push([Math.cos(tn) * rn, Math.sin(tn) * rn, r()]);
      }
      nuc.sort(function (x, y) { return x[2] - y[2]; });
      glow(p, g, cx, cy, R * 0.75, "neutral", "pp-sv-faint");
      for (i = 0; i < nuc.length; i++) {
        a = U(nuc[i][0], nuc[i][1]);
        ball(p, g, a[0], a[1], R * (0.16 + nuc[i][2] * 0.04), "neutral", null, i % 2 === 1);
      }
      q = U(nuc[nuc.length - 1][0], nuc[nuc.length - 1][1]);
      return { x: q[0], y: q[1], r: R * 0.2 };
    }
    if (image === "composite_particle") {
      p.add(g, "circle", { "class": "pp-sv-shellball", cx: n1(cx), cy: n1(cy), r: n1(R * 0.72), fill: "url(#" + shellGrad(p, "neutral") + ")" });
      var qk = [[-0.3, -0.18], [0.3, -0.14], [0.02, 0.32]];
      for (i = 0; i < 3; i++) {
        var q1 = U(qk[i][0], qk[i][1]), q2 = U(qk[(i + 1) % 3][0], qk[(i + 1) % 3][1]);
        var wp = [];
        for (var wq = 0; wq <= 40; wq++) {
          var tw = wq / 40, nx = -(q2[1] - q1[1]), ny = q2[0] - q1[0], nl = Math.sqrt(nx * nx + ny * ny);
          var off = Math.sin(tw * TAU * 4) * R * 0.035;
          wp.push([lerp(q1[0], q2[0], tw) + nx / nl * off, lerp(q1[1], q2[1], tw) + ny / nl * off]);
        }
        p.add(g, "path", { "class": "pp-sv-gluon", d: pathD(wp), "stroke-width": lw(2) });
      }
      for (i = 0; i < 3; i++) { a = U(qk[i][0], qk[i][1]); ball(p, g, a[0], a[1], R * 0.11, "neutral"); }
      q = U(qk[1][0], qk[1][1]);
      return { x: q[0], y: q[1], r: R * 0.17 };
    }
    if (image === "point_particle") {
      // 1 つの粒: 陰影のある小さな球と、その動きの短い軌跡（的のような同心円にしない）
      var trail = [];
      for (i = 0; i <= 20; i++) { var tt3 = i / 20; trail.push([cx - R * 0.62 + tt3 * R * 0.58, cy + R * 0.28 - Math.sin(tt3 * 2.2) * R * 0.22]); }
      p.add(g, "path", { "class": "pp-sv-ptrail2", d: smoothD(trail), "stroke-width": lw(3) });
      glow(p, g, cx, cy, R * 0.34, "neutral", "pp-sv-faint");
      ball(p, g, cx, cy, R * 0.2, "neutral");
      return null;
    }
    if (image === "survey_volume") {
      var o0 = U(0, 0.78);
      var wedge = [o0];
      for (i = 0; i <= 20; i++) { var aw = -Math.PI / 2 - 0.42 + i / 20 * 0.84; wedge.push([o0[0] + Math.cos(aw) * R * 1.45, o0[1] + Math.sin(aw) * R * 1.45]); }
      p.add(g, "polygon", { "class": "pp-sv-wedge", points: ptsAttr(wedge), fill: "url(#" + grad(p, "neutral", "linearGradient", "wedge", { x1: "0", y1: "1", x2: "0", y2: "0" }, [[0, "pp-sv-c-kb", 1], [1, "pp-sv-c-k", 0.3]]) + ")" });
      for (i = 0; i < 70; i++) {
        var dr = Math.sqrt(r()) * 1.42, dw = -Math.PI / 2 - 0.4 + r() * 0.8;
        p.add(g, "circle", { "class": "pp-sv-member", cx: n1(o0[0] + Math.cos(dw) * R * dr), cy: n1(o0[1] + Math.sin(dw) * R * dr), r: lw(1.5 + r() * 1.3) });
      }
      ball(p, g, o0[0], o0[1] - R * 0.02, R * 0.07, "neutral");
      q = [o0[0] + R * 0.12, o0[1] - R * 1.0];
      return { x: q[0], y: q[1], r: R * 0.16 };
    }
    if (image === "instrument") {
      var ig = p.add(g, "g", { transform: "translate(" + n1(cx - R * 0.62) + " " + n1(cy - R * 0.6) + ") scale(" + (R * 1.22 / 100).toFixed(3) + ")" });
      P.drawIcon(p, ig, "instrument");
      return { x: cx - R * 0.62 + 75 * R * 1.22 / 100, y: cy - R * 0.6 + 36 * R * 1.22 / 100, r: R * 0.15 };
    }
    glow(p, g, cx, cy, R * 0.5, "neutral");
    return { x: cx, y: cy, r: R * 0.18 };
  }

  function renderNestedZoom(spec, plate) {
    var levels = arr(spec.levels).slice(0, 5);
    need(levels.length >= 2);
    var n = levels.length;
    var focus = parseInt(spec.focus, 10);
    if (!(focus >= 0 && focus < n)) focus = -1;
    var gap = n >= 5 ? 50 : 64;
    var R0 = Math.min(98, (950 - (n - 1) * gap) / (2 * n + 0.32));
    var Rf = R0 * 1.16;
    var labW = Math.min(250, 2 * R0 + gap - 14);
    var p0 = newPic(100, "nested_zoom");
    var maxLab = 0;
    for (var k = 0; k < n; k++) maxLab = Math.max(maxLab, p0.estimate(isObj(levels[k]) ? levels[k].label : "", 21, labW).h);
    var cy = 36 + Rf;
    var h = Math.ceil(cy + Rf + 16 + maxLab + 12);
    var p = newPic(h, "nested_zoom");
    var total = 0;
    var Rs = [];
    for (var i = 0; i < n; i++) { Rs.push(i === focus ? Rf : R0); total += 2 * Rs[i]; }
    var gp = (960 - total) / Math.max(1, n - 1);
    var x = 20;
    var src = null, prevImg = null, prevIdx = -1, prevSrcU = null;
    var lens = lensGrad(p);
    var labW2 = Math.min(300, 2 * R0 + gp - 10);
    for (var j = 0; j < n; j++) {
      var lv = levels[j];
      need(isObj(lv));
      var R = Rs[j];
      var cx = x + R;
      x += 2 * R + gp;
      var key = "levels/" + j;
      var isF = j === focus;
      // 前の円の一部 → この円（拡大の案内線と淡い光の束）
      if (src) {
        var gl = p.add(p.svg, "g", { "class": "pp-sv-zoomguide" });
        var t1 = [cx - R * 0.17, cy - R * 0.985], t2 = [cx - R * 0.17, cy + R * 0.985];
        p.add(gl, "polygon", { "class": "pp-sv-zoombeam", points: ptsAttr([[src.x, src.y - src.r], t1, t2, [src.x, src.y + src.r]]) });
        p.add(gl, "line", { "class": "pp-sv-zoomline", x1: n1(src.x), y1: n1(src.y - src.r), x2: n1(t1[0]), y2: n1(t1[1]) });
        p.add(gl, "line", { "class": "pp-sv-zoomline", x1: n1(src.x), y1: n1(src.y + src.r), x2: n1(t2[0]), y2: n1(t2[1]) });
      }
      var g = p.part(key, "neutral", "pp-sv-level pp-hbo" + (isF ? " pp-sv-level-focus" : ""));
      var clipId = p.uid("nz-clip-" + j);
      var cpth = p.add(p.defs, "clipPath", { id: clipId });
      p.add(cpth, "circle", { cx: n1(cx), cy: n1(cy), r: n1(R) });
      if (isF) p.add(g, "circle", { "class": "pp-sv-focus-glow", cx: n1(cx), cy: n1(cy), r: n1(R + 9) });
      var image = NZ_IMAGES.indexOf(lv.image) >= 0 ? lv.image : "clump";
      // 宇宙の中を描く円は暗い宇宙の窓にする（物質・装置の円は明るいレンズのまま）
      var dark = NZ_SPACE_IMAGES.indexOf(image) >= 0;
      // 窓の地（塗りと星）は部品の g の外・手前に置く（強調のとき薄くしない）
      var bgL = p.svg.insertBefore(svgEl("g", { "class": dark ? "pp-sv-win" : "" }), g);
      if (dark) {
        skyWindow(p, bgL, "circle", { cx: n1(cx), cy: n1(cy), r: n1(R) });
        p._svWin = true;
        starField(p, bgL, inCircle(cx, cy, R - 2), cx - R, cy - R, cx + R, cy + R, Math.round(R * 0.5), 70 + j);
      } else p.add(bgL, "circle", { "class": "pp-sv-lens", cx: n1(cx), cy: n1(cy), r: n1(R), fill: "url(#" + lens + ")" });
      var inner = p.add(g, "g", { "clip-path": "url(#" + clipId + ")", "class": dark ? "pp-sv-win" : "" });
      p._svWin = dark;
      var nsrc;
      if (image === prevImg && prevSrcU) {
        // 同じ絵が続く: 前の円で輪を付けた所をそのまま拡大して見せる（粒が大きく・数が少なく見える）
        var zz = 2.6;
        var zg = p.add(inner, "g", { transform: "translate(" + n1(cx) + " " + n1(cy) + ") scale(" + zz + ") translate(" + n1(-(cx + prevSrcU[0] * R)) + " " + n1(-(cy + prevSrcU[1] * R)) + ")" });
        nzImage(p, zg, image, cx, cy, R, prevIdx);
        nsrc = { x: cx + R * 0.22, y: cy - R * 0.08, r: R * 0.18 };
      } else {
        nsrc = nzImage(p, inner, image, cx, cy, R, j);
      }
      prevImg = image; prevIdx = j;
      prevSrcU = nsrc ? [(nsrc.x - cx) / R, (nsrc.y - cy) / R] : null;
      p._svWin = false;
      p.add(g, "circle", { "class": "pp-sv-lens-ring pp-hb" + (isF ? " pp-sv-lens-ring-focus" : ""), cx: n1(cx), cy: n1(cy), r: n1(R) });
      // 次の円へ拡大する場所の小さな輪
      if (j < n - 1 && nsrc) {
        p.add(dark ? inner : g, "circle", { "class": "pp-sv-zoomsrc", cx: n1(nsrc.x), cy: n1(nsrc.y), r: n1(nsrc.r) });
        src = nsrc;
      } else src = null;
      if (isF) {
        // いま話している大きさの印（上の三角）
        p.add(g, "polygon", { "class": "pp-sv-focus-mark", points: ptsAttr([[cx - 11, cy - R - 26], [cx + 11, cy - R - 26], [cx, cy - R - 12]]) });
      }
      setAnchor(p, key, cx + R * 0.7, cy - R * 0.7);
      // 名前は語の途中で折らない: 片仮名・英数字の続きがいちばん長い所が 1 行に入る字の大きさにする
      var lfs = isF ? 21 : 20;
      var runs = str(lv.label).match(/[\u30A0-\u30FFー・A-Za-z0-9]+/g) || [];
      var longRun = 0;
      for (var rr2 = 0; rr2 < runs.length; rr2++) longRun = Math.max(longRun, textUnits(runs[rr2]));
      if (longRun * lfs > labW2 - 10) lfs = Math.max(15, Math.floor((labW2 - 10) / longRun));
      // 日本語は文節で折るので、区切りの無い長い名前は 1 行に収まる大きさまで縮める（16 まで）
      if (textUnits(lv.label) * lfs > labW2 - 10) lfs = Math.max(16, Math.min(lfs, Math.floor((labW2 - 10) / textUnits(lv.label))));
      if (textUnits(lv.label) * lfs > (labW2 - 10) * 2) lfs = Math.max(15, Math.floor((labW2 - 10) * 2 / textUnits(lv.label)));
      var lwid = Math.min(labW2, textUnits(lv.label) * lfs + 12);
      var lcx = clamp(cx, lwid / 2 + 4, 996 - lwid / 2);
      p.label(lv.label, lcx, cy + Rf + 14, { key: key, ay: "t", fs: lfs, w: labW2, cls: isF ? "pp-lbl-strong pp-sv-lbl-focus" : "pp-lbl-strong" });
    }
    return p.finish(plate);
  }

  // ===========================================================================
  // 7. sky_shells — 中心に見る人、距離ごとの殻（遠いほど昔）。くさび形の切り口に点の分布。
  // ===========================================================================
  function renderSkyShells(spec, plate) {
    var shells = arr(spec.shells).slice(0, 3);
    need(shells.length >= 1);
    var ns = shells.length;
    var wedge = !!spec.wedge;
    var wideL = isWide(plate);
    var h = wideL ? 430 : 486;
    var p = newPic(h, "sky_shells");
    // 舞台では球を左へ寄せ、殻の札を右の列に広く取る
    var cx = wideL ? 250 : 430, cy = wideL ? 215 : 243, RM = wideL ? 178 : 204, EQ = 0.3;
    // 暗い宇宙の窓（見る人を中心にした丸い窓）
    var WR = RM + 34, inWin = inCircle(cx, cy, WR);
    skyWindow(p, p.svg, "circle", { cx: cx, cy: cy, r: WR });
    var win = p.add(p.svg, "g", { "class": "pp-sv-win" });
    starField(p, win, inCircle(cx, cy, WR - 4), cx - WR, cy - WR, cx + WR, cy + WR, 150, 61);
    p._svWin = true;
    var radii = [];
    for (var i = 0; i < ns; i++) radii.push(RM * (ns === 1 ? 1 : 0.42 + 0.58 * i / (ns - 1)));
    // 球の殻（大きい順に。奥の赤道は点線、手前は実線）
    var shellG = [];
    for (var s = ns - 1; s >= 0; s--) {
      var sh = shells[s];
      need(isObj(sh));
      var r = radii[s];
      var g = p.part("shells/" + s, sh.role, "pp-sv-shell pp-hbo", win);
      shellG[s] = g;
      p.add(g, "circle", { "class": "pp-sv-shellball", cx: cx, cy: cy, r: n1(r), fill: "url(#" + shellGrad(p, sh.role) + ")" });
      p.add(g, "circle", { "class": "pp-sv-shell-edge pp-hb", cx: cx, cy: cy, r: n1(r) });
      p.add(g, "path", { "class": "pp-sv-equator pp-sv-equator-back", d: "M" + n1(cx - r) + " " + cy + " A" + n1(r) + " " + n1(r * EQ) + " 0 0 1 " + n1(cx + r) + " " + cy });
      p.add(g, "path", { "class": "pp-sv-equator", d: "M" + n1(cx - r) + " " + cy + " A" + n1(r) + " " + n1(r * EQ) + " 0 0 0 " + n1(cx + r) + " " + cy });
    }
    // くさび（見る人から右上へ開く切り口）。中の点は、どの殻の範囲かで色が変わる
    var a0 = -1.02, a1 = -0.44, rOut = RM + 26;
    if (wedge) {
      var wg = p.part("wedge", "neutral", "pp-sv-wedgeg pp-hbo", win);
      var wp = [[cx, cy]], wp2 = [];
      for (var q = 0; q <= 24; q++) {
        var aq = lerp(a0, a1, q / 24);
        wp.push([cx + Math.cos(aq) * rOut, cy + Math.sin(aq) * rOut]);
        wp2.push([cx + Math.cos(aq) * rOut, cy + Math.sin(aq) * rOut + 16]);
      }
      // 厚み（切り口の下の面）
      var side = [[cx, cy], [cx, cy + 4]].concat(wp2.slice().reverse().slice(0, 1));
      p.add(wg, "polygon", { "class": "pp-sv-wedge-side", points: ptsAttr([[cx, cy], wp[wp.length - 1], wp2[wp2.length - 1], [cx, cy + 6]]) });
      p.add(wg, "path", { "class": "pp-sv-wedge-side", d: pathD([wp[1]].concat(wp.slice(1)).concat(wp2.slice().reverse()), true) });
      void side;
      p.add(wg, "polygon", { "class": "pp-sv-wedge pp-hb", points: ptsAttr(wp), fill: "url(#" + grad(p, "neutral", "radialGradient", "wedgeR", { cx: "0%", cy: "100%", r: "120%" }, [[0, "pp-sv-c-surface", 0.95], [1, "pp-sv-c-kb", 0.95]]) + ")" });
      var rnd = bump(7);
      for (var d = 0; d < 150; d++) {
        var dr = Math.sqrt(rnd()) * (rOut - 18) + 12, da = lerp(a0 + 0.03, a1 - 0.03, rnd());
        var si = -1;
        for (var k = 0; k < ns; k++) if (dr <= radii[k] + 1) { si = k; break; }
        var dg = si >= 0 ? p.add(shellG[si] ? wg : wg, "g", { "class": P.roleClass(shells[si].role) }) : wg;
        p.add(dg, "circle", { "class": "pp-sv-wpt" + (si < 0 ? " pp-sv-wpt-out" : ""), cx: n1(cx + Math.cos(da) * dr), cy: n1(cy + Math.sin(da) * dr), r: n1(1.4 + rnd() * 1.7) });
      }
      // 殻と切り口の交わり（弧）
      for (var kk = 0; kk < ns; kk++) {
        var arc = [];
        for (var aa = 0; aa <= 16; aa++) { var at = lerp(a0, a1, aa / 16); arc.push([cx + Math.cos(at) * radii[kk], cy + Math.sin(at) * radii[kk]]); }
        p.add(p.add(wg, "g", { "class": P.roleClass(shells[kk].role) }), "path", { "class": "pp-sk pp-sv-wedge-arc", d: pathD(arc) });
      }
      p.avoid(cx + 40, cy - rOut * 0.86, cx + rOut, cy - 40);
    }
    // 見る人（中心）
    var og = p.part("observer", "neutral", "pp-sv-observer pp-hbo", win);
    p.add(og, "circle", { "class": "pp-sv-obs-disc", cx: cx, cy: cy, r: 22 });
    drawEye(p, og, cx, cy, 17);
    p.avoid(cx - 24, cy - 20, cx + 24, cy + 20);
    // 奥行き（遠いほど昔）の矢印: 中心から左下へ、殻を横切る
    var dg2 = p.part("depth", "neutral", "pp-sv-depth", win);
    p._svWin = false;
    var da0 = Math.PI * 0.76;
    var dx1 = cx + Math.cos(da0) * 30, dy1 = cy + Math.sin(da0) * 30;
    var dx2 = cx + Math.cos(da0) * (RM + 14), dy2 = cy + Math.sin(da0) * (RM + 14);
    p.add(dg2, "line", { "class": "pp-sv-halo", x1: n1(dx1), y1: n1(dy1), x2: n1(dx2), y2: n1(dy2), "stroke-width": 10 });
    p.arrow(dg2, dx1, dy1, dx2, dy2, { w: 5.5, head: 20, cls: "pp-sv-depth-line", headCls: "pp-sv-depth-head" });
    for (var tk = 0; tk < ns; tk++) {
      var tx = cx + Math.cos(da0) * radii[tk], ty = cy + Math.sin(da0) * radii[tk];
      p.add(dg2, "circle", { "class": "pp-sv-depth-tick", cx: n1(tx), cy: n1(ty), r: 4.5 });
    }
    p.avoidPath([[dx1, dy1], [(dx1 + dx2) / 2, (dy1 + dy2) / 2], [dx2, dy2]], 12);
    winLabel(p.place(spec.depth_label, [
      [dx2 + 34, dy2 - 6, "l", "t"], [dx2 + 20, dy2 - 40, "l", "b"], [24, h - 10, "l", "b"]
    ], { key: "depth", fs: 20, w: 250, cls: "pp-lbl-strong" }), inWin);
    // 殻の名前（右の列へ。殻の右上の縁から）
    for (var li = 0; li < ns; li++) {
      var ang = wedge ? -0.12 : -0.7;
      var angB = 0.28 + li * 0.05;
      var ex = cx + Math.cos(angB) * radii[li], ey = cy + Math.sin(angB) * radii[li] * 0.98;
      var ex2 = cx + Math.cos(ang) * radii[li], ey2 = cy + Math.sin(ang) * radii[li];
      winLabel(p.place(shells[li].label, [
        [cx + WR + 12, cy + 40 + li * 70 - (ns - 1) * 35, "l", "m"], [cx + WR + 12, ey2, "l", "m"], [cx + WR + 12, h - 30 - (ns - 1 - li) * 60, "l", "m"]
      ], { key: "shells/" + li, role: shells[li].role, fs: 20, w: wideL ? 400 : 232, cls: "pp-lbl-strong", from: [ex, ey], leader: true }), inWin);
    }
    if (wedge) {
      var wm = [cx + Math.cos((a0 + a1) / 2) * rOut * 0.98, cy + Math.sin((a0 + a1) / 2) * rOut * 0.98];
      winLabel(p.place(spec.wedge_label, [
        [wm[0] + 30, wm[1] - 14, "l", "b"], [976, 20, "r", "t"], [wm[0], 12, "c", "t"]
      ], { key: "wedge", fs: 20, w: 230, cls: "pp-lbl-strong", from: wm, leader: true }), inWin);
    }
    // 見る人の札は目の右下に（強調の「要点」の印が目を隠さない）
    winLabel(p.label(spec.observer_label, cx + 26, cy + 24, { key: "observer", ax: "l", ay: "t", fs: 20, w: 170, cls: "pp-lbl-strong pp-lbl-boxed" }), inWin);
    for (var sh2 = 0; sh2 < ns; sh2++) setAnchor(p, "shells/" + sh2, cx + radii[sh2] * 0.72, cy - radii[sh2] * 0.69);
    setAnchor(p, "observer", cx, cy - 18);
    setAnchor(p, "depth", (dx1 + dx2) / 2, (dy1 + dy2) / 2);
    if (wedge) setAnchor(p, "wedge", wm[0], wm[1]);
    return p.finish(plate);
  }

  // ===========================================================================
  // 8. clump_anatomy — 1 つの塊（中心・中の粒の動き・まわりから流れ込むもの）。
  // ===========================================================================
  function renderClumpAnatomy(spec, plate) {
    var motion = oneOf(spec.motion, ["random", "infall", "both", "none"], "none");
    var hasCore = has(spec.core_label), hasMem = has(spec.members_label), hasSur = has(spec.surround_label);
    var wideC = isWide(plate);
    var h = wideC ? 440 : 500;
    var p = newPic(h, "clump_anatomy");
    var cx = wideC ? 290 : 316, cy = h / 2 + 2, R = wideC ? 146 : 168;
    var r = bump(8);
    // 暗い宇宙の窓（左の大きな角丸の枠）。中身は窓で切り取る
    var WX0 = 14, WY0 = 6, WX1 = wideC ? 560 : 606, WY1 = h - 6;
    var inWin = inRect(WX0, WY0, WX1, WY1);
    var wclip = p.uid("ca-clip");
    p.add(p.add(p.defs, "clipPath", { id: wclip }), "rect", { x: WX0, y: WY0, width: WX1 - WX0, height: WY1 - WY0, rx: 18 });
    skyWindow(p, p.svg, "rect", { x: WX0, y: WY0, width: WX1 - WX0, height: WY1 - WY0, rx: 18 });
    var win = p.add(p.svg, "g", { "class": "pp-sv-win", "clip-path": "url(#" + wclip + ")" });
    starField(p, win, null, WX0, WY0, WX1, WY1, 110, 51);
    p._svWin = true;
    // まわり（流れ込む筋と、遠くの散らばった粒）
    var surG = p.part(hasSur ? "surround" : "", "neutral", "pp-sv-surround", win);
    var streams = [[3.45, 0.35], [5.75, -0.3], [0.42, 0.3]];
    var streamPts = [];
    for (var si = 0; si < streams.length; si++) {
      var sa = streams[si][0], bend = streams[si][1];
      var sp = [];
      for (var t = 0; t <= 30; t++) {
        var u = t / 30;
        var rr = lerp(R * 1.95, R * 0.9, u);
        var aa = sa + bend * (1 - u) * (1 - u);
        sp.push([cx + Math.cos(aa) * rr, cy + Math.sin(aa) * rr * 0.92]);
      }
      streamPts.push(sp);
      p.add(surG, "path", { "class": "pp-sv-fil-glow", d: smoothD(sp), "stroke-width": 26, "stroke-opacity": 0.13 });
      p.add(surG, "path", { "class": "pp-sv-fil-core" + (si === 0 ? " pp-hb" : ""), d: smoothD(sp), "stroke-width": 2.2, "stroke-opacity": 0.6 });
      for (var sd = 0; sd < 22; sd++) {
        var k = Math.floor(r() * 30);
        p.add(surG, "circle", { "class": "pp-sv-dust", cx: n1(sp[k][0] + (r() - 0.5) * 16), cy: n1(sp[k][1] + (r() - 0.5) * 16), r: n1(1.2 + r() * 1.4) });
      }
    }
    for (var fd = 0; fd < 50; fd++) {
      var fa = r() * TAU, fr = R * (1.25 + r() * 1.1);
      var fx = cx + Math.cos(fa) * fr, fy = cy + Math.sin(fa) * fr * 0.92;
      if (fx < 10 || fx > 620 || fy < 10 || fy > h - 10) continue;
      p.add(surG, "circle", { "class": "pp-sv-dust pp-sv-dust-far", cx: n1(fx), cy: n1(fy), r: n1(0.9 + r() * 1.1) });
    }
    // 塊（透ける球）
    var cg = p.part("clump", "neutral", "pp-sv-clump pp-hbo", win);
    // 半透明の雲: 中ほど濃く、縁でぼやけて消える（硬い殻に見せない）。外形は淡い点線。
    var cloud = grad(p, "neutral", "radialGradient", "cloud", { cx: "46%", cy: "44%", r: "54%" },
      [[0, "pp-sv-c-k", 0.34], [0.5, "pp-sv-c-k", 0.2], [0.82, "pp-sv-c-kb", 0.35], [1, "pp-sv-c-kb", 0]]);
    p.add(cg, "circle", { "class": "pp-sv-cloud", cx: cx, cy: cy, r: n1(R * 1.12), fill: "url(#" + cloud + ")" });
    p.add(cg, "circle", { "class": "pp-sv-cloud-edge pp-hb", cx: cx, cy: cy, r: R });
    p.add(cg, "path", { "class": "pp-sv-equator pp-sv-equator-back", d: "M" + (cx - R) + " " + cy + " A" + R + " " + n1(R * 0.3) + " 0 0 1 " + (cx + R) + " " + cy });
    p.add(cg, "path", { "class": "pp-sv-equator", d: "M" + (cx - R) + " " + cy + " A" + R + " " + n1(R * 0.3) + " 0 0 0 " + (cx + R) + " " + cy });
    // 中の粒（3 次元に散らばる。奥ほど小さく淡い）
    var memG = p.part(hasMem ? "members" : "", "neutral", "pp-sv-members", win);
    var mem = [];
    while (mem.length < 58) {
      var q = [r() * 2 - 1, r() * 2 - 1, r() * 2 - 1];
      var d2 = q[0] * q[0] + q[1] * q[1] + q[2] * q[2];
      if (d2 > 0.86 || d2 < 0.07) continue;
      mem.push(q);
    }
    mem.sort(function (a, b) { return b[2] - a[2]; });
    for (var mi = 0; mi < mem.length; mi++) {
      var tz = (mem[mi][2] + 1) / 2;
      galaxy(p, memG, cx + mem[mi][0] * R * 0.92, cy + mem[mi][1] * R * 0.92, lerp(13, 7.5, tz), r() * 180, "neutral");
    }
    // 中心
    var coreG = p.part(hasCore ? "core" : "", "neutral", "pp-sv-core pp-hbo", win);
    glow(p, coreG, cx, cy, R * 0.36, "neutral");
    // 中心の大きな楕円銀河（明るい核）
    galaxy(p, coreG, cx, cy, 44, -14, "neutral", "elliptical");
    p.add(coreG, "ellipse", { "class": "pp-sv-core-ball pp-hb", cx: cx, cy: cy, rx: 9, ry: 7 });
    // 動き
    var mvKey = motion !== "none" ? "motion" : "";
    var mvG = p.part(mvKey, "neutral", "pp-sv-motion", win);
    var arrowAt = null;
    if (motion === "random" || motion === "both") {
      for (var ra = 0; ra < 14; ra++) {
        var m = mem[mem.length - 1 - ra * 3];
        if (!m) break;
        var mx = cx + m[0] * R * 0.92, my = cy + m[1] * R * 0.92, mang = r() * TAU, ml = 24 + r() * 12;
        p.arrow(mvG, mx, my, mx + Math.cos(mang) * ml, my + Math.sin(mang) * ml, { w: 3.6, head: 13, cls: "pp-sv-move", headCls: "pp-sv-move-head" });
        if (!arrowAt) arrowAt = [mx + Math.cos(mang) * ml, my + Math.sin(mang) * ml];
      }
    }
    if (motion === "infall" || motion === "both") {
      for (var ia = 0; ia < streamPts.length; ia++) {
        var spp = streamPts[ia];
        for (var c = 0; c < 2; c++) {
          var i0 = 6 + c * 12, i1 = i0 + 7;
          p.arrow(mvG, spp[i0][0], spp[i0][1], spp[i1][0], spp[i1][1], { w: 5.4, head: 18, cls: "pp-sv-move pp-sv-move-in", headCls: "pp-sv-move-head" });
        }
        if (motion === "infall" && !arrowAt && ia === 1) arrowAt = spp[13];
      }
    }
    p._svWin = false;
    p.avoid(cx - R, cy - R, cx + R, cy + R);
    // ラベル（右の列）
    var colX = WX1 + 18;
    winLabel(p.place(spec.clump_label, [[colX, 34, "l", "m"], [cx, 12, "c", "t"]], { key: "clump", fs: 20, w: 300, cls: "pp-lbl-strong", from: [cx + R * 0.6, cy - R * 0.8], leader: true }), inWin);
    if (hasCore) winLabel(p.place(spec.core_label, [[colX, cy - 20, "l", "m"], [colX, cy + 40, "l", "m"]], { key: "core", fs: 20, w: 300, cls: "pp-lbl-strong", from: [cx + 14, cy], leader: true }), inWin);
    if (hasMem) {
      var mm = mem[mem.length - 2];
      winLabel(p.place(spec.members_label, [[colX, cy - 100, "l", "m"], [colX, cy + 60, "l", "m"]], { key: "members", fs: 20, w: 300, cls: "pp-lbl-strong", from: [cx + mm[0] * R * 0.92, cy + mm[1] * R * 0.92], leader: true }), inWin);
    }
    if (hasSur) {
      var s0 = streamPts[2][5];
      winLabel(p.place(spec.surround_label, [[colX, h - 44, "l", "m"], [colX, s0[1], "l", "m"], [colX, h - 24, "l", "m"]], { key: "surround", fs: 20, w: 300, cls: "pp-lbl-strong", from: s0, leader: true }), inWin);
    }
    if (mvKey && has(spec.motion_label)) {
      var mf = arrowAt || [cx, cy];
      winLabel(p.place(spec.motion_label, [[colX, cy + 70, "l", "m"], [colX, cy + 130, "l", "m"], [colX, h - 24, "l", "m"]], { key: "motion", fs: 20, w: 300, cls: "pp-lbl-strong", from: mf, leader: true }), inWin);
    }
    setAnchor(p, "clump", cx + R * 0.7, cy - R * 0.7);
    setAnchor(p, "core", cx, cy - 10);
    if (hasMem) setAnchor(p, "members", cx + mm[0] * R * 0.92, cy + mm[1] * R * 0.92);
    if (hasSur) setAnchor(p, "surround", s0[0], s0[1]);
    if (mvKey && arrowAt) setAnchor(p, "motion", arrowAt[0], arrowAt[1]);
    return p.finish(plate);
  }

  // ===========================================================================
  // 9. worldlines — 縦が時間、横が空間。物体の軌跡（世界線）が、背景の上で近づき・やりとりする。
  // ===========================================================================
  // 立体の時空図: 横の 2 方向が空間（奥行きつきの板）、縦が時間。時間ごとの空間の板を積み重ね、
  // 物体の軌跡（世界線）が板を貫いて上へ伸びる。curved は板がくぼみ、expanding は上の板ほど格子が広い。
  function renderWorldlines(spec, plate) {
    var bodies = arr(spec.bodies).slice(0, 2);
    need(bodies.length >= 1);
    var bgk = oneOf(spec.background, ["flat", "curved", "expanding"], "flat");
    var ex = oneOf(spec.exchange, ["none", "wave", "contact"], "none");
    if (bodies.length < 2 && ex === "contact") ex = "none";
    var nb = bodies.length;
    var h = isWide(plate) ? 460 : 540;
    var p = newPic(h, "worldlines");
    var TT = 1.7, YD = 0.55;
    var aT = function (t) { return bgk === "expanding" ? 0.55 + 0.6 * Math.pow(t, 1.15) : 1; };
    var dip = function (x, y, t) {
      if (bgk !== "curved") return 0;
      return -0.2 * Math.exp(-(x * x + y * y) / 0.09) * (0.55 + 0.45 * t);
    };
    var cam = camera(0.42, 0.48, 6);
    var samples = [];
    for (var sa = -1; sa <= 1; sa += 2) for (var sb = -1; sb <= 1; sb += 2) for (var sc = 0; sc <= 1; sc++) samples.push([sa * aT(sc) * 1.1, sb * YD * aT(sc), sc * TT]);
    var cmpF = !!spec.compare_flat;
    var view = fitView(cam, samples, cmpF ? [470, 64, 860, h - 64] : [150, 40, 800, h - 64]);
    var tMeet = 0.62;
    var flatAx = Infinity;
    // 比べる平らな背景（左）: 時間ごとの平らな板と、まっすぐ上へ伸びる軌跡
    if (cmpF) {
      var fsm = [];
      for (var fa = -1; fa <= 1; fa += 2) for (var fb = -1; fb <= 1; fb += 2) for (var fc = 0; fc <= 1; fc++) fsm.push([fa * 1.1, fb * YD, fc * TT]);
      var fv = fitView(cam, fsm, [70, 64, 380, h - 64]);
      for (var fq = 0; fq < fsm.length; fq++) flatAx = Math.min(flatAx, fv(fsm[fq][0], fsm[fq][1], fsm[fq][2])[0]);
      var fg = p.part("flat", "neutral", "pp-sv-spacetime pp-hbo");
      var fgr = grad(p, "neutral", "linearGradient", "slice", { x1: "0", y1: "0", x2: "1", y2: "1" }, [[0, "pp-sv-c-kb", 0.5], [1, "pp-sv-c-kb", 0.2]]);
      var fx0 = bodies.length === 1 ? [-0.15] : [-0.5, 0.5];
      for (var fs2 = 0; fs2 < 4; fs2++) {
        var ft = fs2 / 3 * TT, ft0 = (fs2 - 1) / 3 * TT;
        if (fs2 > 0) {
          for (var fbd = 0; fbd < fx0.length; fbd++) {
            var fl0 = fv(fx0[fbd], 0, ft0), fl1 = fv(fx0[fbd], 0, ft);
            var lgp = p.add(fg, "g", { "class": roleClass(bodies[fbd].role) });
            p.add(lgp, "line", { "class": "pp-sv-halo", x1: n1(fl0[0]), y1: n1(fl0[1]), x2: n1(fl1[0]), y2: n1(fl1[1]), "stroke-width": 11 });
            p.add(lgp, "line", { "class": "pp-sk pp-sv-tube" + (fs2 === 1 && fbd === 0 ? " pp-hb" : ""), x1: n1(fl0[0]), y1: n1(fl0[1]), x2: n1(fl1[0]), y2: n1(fl1[1]), "stroke-width": 7 });
          }
        }
        var fr = [fv(-1.1, -YD, ft), fv(1.1, -YD, ft), fv(1.1, YD, ft), fv(-1.1, YD, ft)];
        p.add(fg, "polygon", { "class": "pp-sv-slice-fill", points: ptsAttr(fr), fill: "url(#" + fgr + ")" });
        for (var fgx = 0; fgx <= 6; fgx++) {
          var fa1 = fv(lerp(-1.1, 1.1, fgx / 6), -YD, ft), fa2 = fv(lerp(-1.1, 1.1, fgx / 6), YD, ft);
          p.add(fg, "line", { "class": "pp-sv-slice-grid", x1: n1(fa1[0]), y1: n1(fa1[1]), x2: n1(fa2[0]), y2: n1(fa2[1]) });
        }
        p.add(fg, "polygon", { "class": "pp-sv-slice-edge", points: ptsAttr(fr) });
      }
      for (var fbt = 0; fbt < fx0.length; fbt++) {
        var ftp = fv(fx0[fbt], 0, TT);
        ball(p, p.add(fg, "g", { "class": roleClass(bodies[fbt].role) }), ftp[0], ftp[1], 11, bodies[fbt].role);
      }
      p.label(spec.flat_label, 225, 8, { key: "flat", ay: "t", fs: 20, w: 330, cls: "pp-lbl-strong" });
      p.label(spec.background_label, 665, 8, { key: "background", ay: "t", fs: 20, w: 330, cls: "pp-lbl-strong" });
      var fag = p.add(p.svg, "g", { "class": "pp-sv-between" });
      p.arrow(fag, 400, h / 2, 446, h / 2, { w: 4, head: 14, cls: "pp-flow", headCls: "pp-flow-head" });
    }
    var W = function (t, x, y) { return view(x * aT(t), y * aT(t), t * TT + dip(x * aT(t), y * aT(t), t)); };
    // 物体の空間の位置（共動座標 x）
    var posX = function (b, t) {
      if (nb === 1) return 0.1 * Math.sin(t * Math.PI * 1.4) - 0.15;
      var sgn = b === 0 ? -1 : 1;
      if (ex === "contact") {
        if (t > tMeet) return sgn * 0.012;
        return sgn * 0.62 * Math.cos(t / tMeet * Math.PI / 2 * 0.98);
      }
      if (bgk === "curved") return sgn * (0.66 - 0.4 * Math.sin(t * Math.PI * 0.9));
      if (ex === "wave") return sgn * (0.62 - 0.22 * Math.sin(t * Math.PI));
      return sgn * (0.6 - 0.26 * t);
    };
    var NS = 4;
    var slices = [];
    for (var k = 0; k < NS; k++) slices.push(k / (NS - 1));
    var bg = p.part("background", "neutral", "pp-sv-spacetime pp-hbo");
    var sgid = grad(p, "neutral", "linearGradient", "slice", { x1: "0", y1: "0", x2: "1", y2: "1" }, [[0, "pp-sv-c-kb", 0.5], [1, "pp-sv-c-kb", 0.2]]);
    // 時間の柱の縁（板の四隅を結ぶ細い線）
    var corners = [[-1.1, -YD], [1.1, -YD], [1.1, YD], [-1.1, YD]];
    for (var cI = 0; cI < 4; cI++) {
      var col = [];
      for (var ti = 0; ti <= 20; ti++) { var tc = ti / 20; col.push(view(corners[cI][0] * aT(tc), corners[cI][1] * aT(tc), tc * TT)); }
      p.add(bg, "path", { "class": "pp-sv-st-pillar" + (cI === 2 ? " pp-sv-st-pillar-back" : ""), d: smoothD(col) });
    }
    var lineG = [];
    for (var b = 0; b < nb; b++) {
      need(isObj(bodies[b]));
      lineG.push(p.part("bodies/" + b, bodies[b].role, "pp-sv-wline pp-hbo"));
    }
    var exG = ex !== "none" ? p.part("exchange", "neutral", "pp-sv-exchange") : null;
    var tubePts = [];
    for (var b2 = 0; b2 < nb; b2++) {
      var tp = [];
      var tEnd = ex === "contact" && b2 === 1 ? tMeet : 1;
      for (var q = 0; q <= 60; q++) {
        var tt = q / 60 * tEnd;
        tp.push(W(tt, posX(b2, tt), 0));
      }
      tubePts.push(tp);
    }
    function drawSlice(t, idx) {
      var sg = p.add(bg, "g", { "class": "pp-sv-slice" });
      var NXg = 10, NYg = 5;
      var rim = [];
      var i2;
      for (i2 = 0; i2 <= 20; i2++) rim.push(W(t, lerp(-1.1, 1.1, i2 / 20), -YD));
      for (i2 = 0; i2 <= 10; i2++) rim.push(W(t, 1.1, lerp(-YD, YD, i2 / 10)));
      for (i2 = 20; i2 >= 0; i2--) rim.push(W(t, lerp(-1.1, 1.1, i2 / 20), YD));
      for (i2 = 10; i2 >= 0; i2--) rim.push(W(t, -1.1, lerp(-YD, YD, i2 / 10)));
      p.add(sg, "path", { "class": "pp-sv-slice-fill" + (idx === NS - 1 ? " pp-hb" : ""), d: pathD(rim, true), fill: "url(#" + sgid + ")" });
      for (var gx = 0; gx <= NXg; gx++) {
        var xx = lerp(-1.1, 1.1, gx / NXg), ln = [];
        for (var gy = 0; gy <= 16; gy++) ln.push(W(t, xx, lerp(-YD, YD, gy / 16)));
        p.add(sg, "path", { "class": "pp-sv-slice-grid", d: smoothD(ln) });
      }
      for (var gy2 = 0; gy2 <= NYg; gy2++) {
        var yy = lerp(-YD, YD, gy2 / NYg), ln2 = [];
        for (var gx2 = 0; gx2 <= 30; gx2++) ln2.push(W(t, lerp(-1.1, 1.1, gx2 / 30), yy));
        p.add(sg, "path", { "class": "pp-sv-slice-grid", d: smoothD(ln2) });
      }
      p.add(sg, "path", { "class": "pp-sv-slice-edge", d: pathD(rim, true) });
      // 世界線が板を貫く所の印
      for (var bb = 0; bb < nb; bb++) {
        if (ex === "contact" && bb === 1 && t > tMeet) continue;
        var cp = W(t, posX(bb, t), 0);
        p.add(lineG[bb], "ellipse", { "class": "pp-fk pp-sv-pierce", cx: n1(cp[0]), cy: n1(cp[1]), rx: 9, ry: 3.6 });
      }
      return rim;
    }
    // 板と世界線を下から順に（上の板が下の線を半透明に覆う）
    var topRim = null;
    for (var si = 0; si < NS; si++) {
      var t0 = si === 0 ? 0 : slices[si - 1], t1 = slices[si];
      for (var b3 = 0; b3 < nb; b3++) {
        var seg = [];
        for (var q2 = 0; q2 < tubePts[b3].length; q2++) {
          var tq = q2 / 60 * (ex === "contact" && b3 === 1 ? tMeet : 1);
          if (tq >= t0 - 1e-6 && tq <= t1 + 1e-6) seg.push(tubePts[b3][q2]);
        }
        if (seg.length > 1) {
          p.add(lineG[b3], "path", { "class": "pp-sv-halo", d: smoothD(seg), "stroke-width": 13 });
          p.add(lineG[b3], "path", { "class": "pp-sk pp-sv-tube" + (si === 1 ? " pp-hb" : ""), d: smoothD(seg) });
          p.add(lineG[b3], "path", { "class": "pp-sv-tube-core", d: smoothD(seg) });
        }
      }
      if (exG && ex === "wave" && si === 2) drawExchange();
      var rimS = drawSlice(slices[si], si);
      if (si === NS - 1) topRim = rimS;
    }
    var exPos = null;
    function drawExchange() {
      var tw0 = 0.42, tw1 = 0.6;
      if (nb === 2) {
        var pa = W(tw0, posX(0, tw0), 0), pb = W(tw1, posX(1, tw1), 0);
        var dxw = pb[0] - pa[0], dyw = pb[1] - pa[1], dl = Math.sqrt(dxw * dxw + dyw * dyw);
        var wv = [];
        for (var i3 = 0; i3 <= 90; i3++) {
          var tw = i3 / 90, off = Math.sin(tw * TAU * 7) * 8;
          wv.push([pa[0] + dxw * tw - dyw / dl * off, pa[1] + dyw * tw + dxw / dl * off]);
        }
        curveWithHead(p, exG, wv.slice(0, 86), { cls: "pp-sv-xwave pp-hb", headCls: "pp-sv-xwave-head", headSize: 15, halo: 9 });
        exPos = [(pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2];
      } else {
        var src = W(0.5, posX(0, 0.5), 0);
        for (var i4 = 1; i4 <= 3; i4++) p.add(exG, "path", { "class": "pp-sv-xwave" + (i4 === 1 ? " pp-hb" : ""), d: "M" + n1(src[0] + 14 * i4) + " " + n1(src[1] - 13 * i4) + " A" + 19 * i4 + " " + 19 * i4 + " 0 0 1 " + n1(src[0] + 14 * i4) + " " + n1(src[1] + 13 * i4) });
        exPos = [src[0] + 56, src[1]];
      }
    }
    if (exG && ex === "wave" && !exPos) drawExchange();
    if (ex === "contact") {
      var mp = W(tMeet, 0, 0);
      for (var i5 = 0; i5 < 10; i5++) {
        var ra = i5 * TAU / 10;
        p.add(exG, "line", { "class": "pp-sv-burst" + (i5 === 0 ? " pp-hb" : ""), x1: n1(mp[0] + Math.cos(ra) * 14), y1: n1(mp[1] + Math.sin(ra) * 14), x2: n1(mp[0] + Math.cos(ra) * 30), y2: n1(mp[1] + Math.sin(ra) * 30) });
      }
      glow(p, exG, mp[0], mp[1], 26, "neutral");
      exPos = mp;
    }
    // 上の端（いま）の物体
    var tops = [];
    for (var b4 = 0; b4 < nb; b4++) {
      var tpp = tubePts[b4][tubePts[b4].length - 1];
      if (!(ex === "contact" && b4 === 1)) ball(p, lineG[b4], tpp[0], tpp[1], ex === "contact" ? 16 : 13, bodies[b4].role);
      tops.push(tpp);
      p.avoidPath(tubePts[b4], 10);
    }
    // 軸（目盛りなし）: 時間は手前左の柱、空間は手前の板の縁に沿って
    var o0 = view(-1.1 * aT(0), -YD * aT(0), 0);
    var o1 = view(-1.1 * aT(0), -YD * aT(0), TT * 1.08);
    var ax0 = Infinity;
    for (var smp = 0; smp < samples.length; smp++) ax0 = Math.min(ax0, view(samples[smp][0], samples[smp][1], samples[smp][2])[0]);
    if (cmpF) ax0 = Math.min(ax0, flatAx);
    ax0 = Math.max(24, ax0 - 34);
    p.axis(ax0, o0[1], ax0, Math.max(12, o1[1] - 10));
    var s1 = view(1.1 * aT(0), -YD * aT(0), 0);
    p.axis(o0[0], o0[1] + 40, s1[0] + 40, s1[1] + 40);
    p.place(spec.time_label, [[ax0 - 10, Math.max(12, o1[1] - 10), "r", "t"], [ax0 + 12, Math.max(12, o1[1] - 10), "l", "t"]], { fs: 20, w: 140, cls: "pp-lbl-axis" });
    p.label(spec.space_label, s1[0] + 48, s1[1] + 40, { ax: "l", ay: "m", fs: 20, w: 140, cls: "pp-lbl-axis" });
    for (var li = 0; li < nb; li++) {
      var tq2 = tops[li];
      if (ex === "contact" && li === 1) tq2 = tubePts[1][40];
      var right = li === 1 || nb === 1;
      p.place(bodies[li].label, [
        [tq2[0] + (right ? 24 : -24), tq2[1] - 4, right ? "l" : "r", "m"],
        [tq2[0], tq2[1] - 22, "c", "b"], [tq2[0] + (right ? -24 : 24), tq2[1], right ? "r" : "l", "m"]
      ], { key: "bodies/" + li, role: bodies[li].role, fs: 20, w: 210, cls: "pp-lbl-strong" });
    }
    if (exPos && has(spec.exchange_label)) {
      p.place(spec.exchange_label, [
        [exPos[0], exPos[1] + 30, "c", "t"], [exPos[0], exPos[1] - 34, "c", "b"], [exPos[0] + 70, exPos[1] + 26, "l", "t"], [exPos[0] - 70, exPos[1] + 26, "r", "t"]
      ], { key: "exchange", fs: 20, w: 230, cls: "pp-lbl-strong pp-lbl-boxed", from: exPos });
    }
    var rb = topRim[Math.floor(topRim.length * 0.3)];
    if (!cmpF) p.place(spec.background_label, [
      [820, rb[1] - 10, "l", "m"], [820, h / 2, "l", "m"], [820, h - 120, "l", "m"]
    ], { key: "background", fs: 20, w: 170, cls: "pp-lbl-strong", from: view(1.1 * aT(0.67), 0, 0.67 * TT), leader: true });
    for (var wa = 0; wa < nb; wa++) { var tpm = tubePts[wa][Math.floor(tubePts[wa].length / 2)]; setAnchor(p, "bodies/" + wa, tpm[0], tpm[1]); }
    if (exPos) setAnchor(p, "exchange", exPos[0], exPos[1]);
    var bga = W(0.66, 0.85, -0.3);
    setAnchor(p, "background", bga[0], bga[1]);
    return p.finish(plate);
  }

  // ===========================================================================
  // 10. mesh_scales — 同じ点の分布を、粗い網目と細かい網目で数えた 2 枚（柱の高さ = 升目の中の数）。
  // ===========================================================================
  var MS_LEVEL = { low: 0.3, medium: 0.6, high: 0.95 };

  function msPoints() {
    var r = bump(11);
    var centers = [[0.28, 0.3, 0.09], [0.7, 0.62, 0.12], [0.36, 0.76, 0.07], [0.78, 0.2, 0.06], [0.55, 0.45, 0.05]];
    var pts = [];
    function gauss() { return Math.sqrt(-2 * Math.log(Math.max(1e-9, r()))) * Math.cos(TAU * r()); }
    while (pts.length < 300) {
      var q;
      if (r() < 0.3) q = [r(), r()];
      else {
        var c = centers[Math.floor(r() * centers.length)];
        q = [c[0] + gauss() * c[2], c[1] + gauss() * c[2]];
      }
      if (q[0] > 0.01 && q[0] < 0.99 && q[1] > 0.01 && q[1] < 0.99) pts.push(q);
    }
    return pts;
  }

  // 1 枚の板（点 + 升目ごとの柱）。返り値は点の 1 つの画面位置（引き出し線の根元）。
  function msPanel(p, rect, pts, N, key, ptsKey) {
    var cam = camera(0.55, 0.86, 5);
    var Hs = 0.5;
    var view = fitView(cam, [[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0], [-1, 1, Hs], [1, 1, Hs], [-1, -1, Hs]], rect);
    var P3 = function (u, v, z) { return view(u * 2 - 1, v * 2 - 1, z || 0); };
    // 板の面は暗い宇宙の窓（点 = 光る銀河）
    var win = p.add(p.svg, "g", { "class": "pp-sv-win" });
    p._svWin = true;
    var mBack = p.add(win, "g", { "class": "pp-sv-winbg" });
    var pg = p.part(ptsKey, "neutral", "pp-sv-ms-points", win);
    var plate = [P3(0, 0), P3(1, 0), P3(1, 1), P3(0, 1)];
    var under = [P3(0, 0, -0.06), P3(1, 0, -0.06), P3(1, 1, -0.06)];
    p.add(mBack, "polygon", { "class": "pp-sv-slab-side", points: ptsAttr([plate[0], plate[1], under[1], under[0]]) });
    p.add(mBack, "polygon", { "class": "pp-sv-slab-side pp-sv-slab-side2", points: ptsAttr([plate[1], plate[2], under[2], under[1]]) });
    p.add(mBack, "polygon", { "class": "pp-sv-sheet", points: ptsAttr(plate), fill: "url(#" + grad(p, "neutral", "linearGradient", "sheet", { x1: "0", y1: "1", x2: "0.3", y2: "0" }, [[0, "pp-sv-c-sky0", 1], [1, "pp-sv-c-sky2", 1]]) + ")" });
    var g = p.part(key, "neutral", "pp-sv-ms-bars pp-hbo", win);
    for (var k = 0; k <= N; k++) {
      var a1 = P3(k / N, 0), a2 = P3(k / N, 1), b1 = P3(0, k / N), b2 = P3(1, k / N);
      p.add(g, "line", { "class": "pp-sv-mesh" + (k === 0 ? " pp-hb" : ""), x1: n1(a1[0]), y1: n1(a1[1]), x2: n1(a2[0]), y2: n1(a2[1]) });
      p.add(g, "line", { "class": "pp-sv-mesh", x1: n1(b1[0]), y1: n1(b1[1]), x2: n1(b2[0]), y2: n1(b2[1]) });
    }
    var ref = null;
    for (var i = 0; i < pts.length; i++) {
      var sp = P3(pts[i][0], pts[i][1], 0.004);
      glow(p, pg, sp[0], sp[1], 6.5, "neutral", "pp-sv-ptglow");
      p.add(pg, "circle", { "class": "pp-sv-pt pp-sv-ms-pt", cx: n1(sp[0]), cy: n1(sp[1]), r: 1.6 });
      if (!ref && pts[i][0] < 0.35 && pts[i][1] < 0.4) ref = sp;
    }
    // 升目ごとの数 → 柱
    var counts = [], mx = 1;
    for (var cI = 0; cI < N * N; cI++) counts.push(0);
    for (var j = 0; j < pts.length; j++) {
      var ci = Math.min(N - 1, Math.floor(pts[j][0] * N)), cj = Math.min(N - 1, Math.floor(pts[j][1] * N));
      counts[cj * N + ci]++;
    }
    for (var m = 0; m < counts.length; m++) mx = Math.max(mx, counts[m]);
    var cells = [];
    for (var cj2 = 0; cj2 < N; cj2++) for (var ci2 = 0; ci2 < N; ci2++) {
      var c = counts[cj2 * N + ci2];
      if (!c) continue;
      cells.push({ i: ci2, j: cj2, c: c, d: P3((ci2 + 0.5) / N, (cj2 + 0.5) / N)[2] });
    }
    cells.sort(function (x, y) { return y.d - x.d; });
    var inset = 0.16 / N;
    var topG = grad(p, "neutral", "linearGradient", "bartop", { x1: "0", y1: "0", x2: "1", y2: "1" }, [[0, "pp-sv-c-surface", 0.95], [1, "pp-sv-c-kb", 0.95]]);
    for (var cc = 0; cc < cells.length; cc++) {
      var ce = cells[cc];
      var u0 = ce.i / N + inset, u1 = (ce.i + 1) / N - inset, v0 = ce.j / N + inset, v1 = (ce.j + 1) / N - inset;
      var hz = Hs * ce.c / mx;
      var B = [P3(u0, v0), P3(u1, v0), P3(u1, v1), P3(u0, v1)];
      var T = [P3(u0, v0, hz), P3(u1, v0, hz), P3(u1, v1, hz), P3(u0, v1, hz)];
      var bg = p.add(g, "g", { "class": "pp-sv-bar3" });
      p.add(bg, "polygon", { "class": "pp-sv-bar-side", points: ptsAttr([B[0], B[1], T[1], T[0]]) });
      p.add(bg, "polygon", { "class": "pp-sv-bar-side pp-sv-bar-side2", points: ptsAttr([B[1], B[2], T[2], T[1]]) });
      p.add(bg, "polygon", { "class": "pp-sv-bar-top", points: ptsAttr(T), fill: "url(#" + topG + ")" });
    }
    p._svWin = false;
    return { ref: ref || P3(0.3, 0.3), top: view.raw };
  }

  function renderMeshScales(spec, plate) {
    var bars = arr(spec.bars).slice(0, 4);
    need(bars.length >= 2);
    // 横に 3 区画（粗い網目・細かい網目・大きさごとの強さ）。縦横比を横長に保つ（動画で半分の幅にならない）
    var h = 440;
    var p = newPic(h, "mesh_scales");
    var pts = msPoints();
    var left = msPanel(p, [8, 70, 272, 330], pts, 4, "coarse", "points");
    msPanel(p, [290, 70, 554, 330], pts, 10, "fine", "points");
    p.label(spec.coarse_label, 140, 6, { key: "coarse", ay: "t", fs: 20, w: 262, cls: "pp-lbl-strong" });
    p.label(spec.fine_label, 422, 6, { key: "fine", ay: "t", fs: 20, w: 262, cls: "pp-lbl-strong" });
    p.avoid(14, 76, 548, 330);
    var ga = p.add(p.svg, "g", { "class": "pp-sv-between" });
    p.arrow(ga, 268, 200, 294, 200, { w: 4, head: 12, cls: "pp-flow", headCls: "pp-flow-head" });
    // 大きさごとの強さ（立体の棒）
    var base = h - 72, top = 96, nbI = bars.length, barTops = [];
    var x0 = 584, x1 = 996, step = (x1 - x0) / nbI, bw = Math.min(62, step * 0.5);
    p.add(p.svg, "line", { "class": "pp-sv-trend-base", x1: x0 - 8, y1: base, x2: x1, y2: base });
    for (var i = 0; i < nbI; i++) {
      var b = bars[i];
      need(isObj(b));
      var lv = MS_LEVEL[b.level] || MS_LEVEL.medium;
      var hh = (base - top) * lv;
      var cx = x0 + step * (i + 0.5);
      var g = p.part("bars/" + i, b.role, "pp-sv-sbar pp-hbo");
      var dx = bw * 0.28, dy = bw * 0.2;
      var bx0 = cx - bw / 2;
      p.add(g, "polygon", { "class": "pp-fk pp-sv-sbar-side", points: ptsAttr([[bx0 + bw, base], [bx0 + bw + dx, base - dy], [bx0 + bw + dx, base - hh - dy], [bx0 + bw, base - hh]]) });
      p.add(g, "rect", { "class": "pp-sv-sbar-front pp-hb", x: n1(bx0), y: n1(base - hh), width: n1(bw), height: n1(hh), fill: "url(#" + grad(p, b.role, "linearGradient", "sbar", { x1: "0", y1: "0", x2: "1", y2: "0.4" }, [[0, "pp-sv-c-kb", 1], [1, "pp-sv-c-k", 0.9]]) + ")" });
      p.add(g, "polygon", { "class": "pp-fkb pp-sv-sbar-top", points: ptsAttr([[bx0, base - hh], [bx0 + bw, base - hh], [bx0 + bw + dx, base - hh - dy], [bx0 + dx, base - hh - dy]]) });
      barTops.push([cx + bw * 0.14, base - hh - bw * 0.1]);
      p.label(b.label, cx, base + 8, { key: "bars/" + i, role: b.role, ay: "t", fs: 20, w: step + 2, cls: "pp-lbl-strong" });
    }
    p.label(spec.strength_label, (x0 + x1) / 2, 6, { ay: "t", fs: 20, w: x1 - x0 + 10, cls: "pp-lbl-strong" });
    p.place(spec.points_label, [
      [20, h - 6, "l", "b"], [180, h - 6, "c", "b"]
    ], { key: "points", fs: 20, w: 320, cls: "pp-lbl-strong", from: left.ref, leader: true });
    setAnchor(p, "points", left.ref[0], left.ref[1]);
    setAnchor(p, "coarse", 140, 120);
    setAnchor(p, "fine", 422, 120);
    for (var ba = 0; ba < barTops.length; ba++) setAnchor(p, "bars/" + ba, barTops[ba][0], barTops[ba][1]);
    return p.finish(plate);
  }

  // ===========================================================================
  // 11. fluid_response — 流れるものの性質（押すと押し返す・波が伝わる・こすれて遅れる）。
  // ===========================================================================
  function frTank(p, g, view, L, D, H) {
    // ガラスの水槽（奥の面は淡く、手前の縁は線）
    var box = drawBox(p, null, view, 0, L, -D, D, 0, H, "pp-sv-tank");
    var fl = [view(0, -D, 0), view(L, -D, 0), view(L, D, 0), view(0, D, 0)];
    p.add(g, "polygon", { "class": "pp-sv-tank-floor", points: ptsAttr(fl) });
    var back = [view(0, D, 0), view(L, D, 0), view(L, D, H), view(0, D, H)];
    p.add(g, "polygon", { "class": "pp-sv-tank-back", points: ptsAttr(back) });
    box.drawBack(g);
    return box;
  }

  function renderFluidResponse(spec, plate) {
    var panels = arr(spec.panels).slice(0, 3);
    need(panels.length >= 1);
    var n = panels.length;
    var W = 960 / n;
    var p0 = newPic(100, "fluid_response");
    var maxLine = 0, maxTitle = 0;
    for (var e = 0; e < n; e++) {
      var pe = isObj(panels[e]) ? panels[e] : {};
      maxTitle = Math.max(maxTitle, p0.estimate(pe.label, 19, W - 30).h);
      if (has(pe.line)) maxLine = Math.max(maxLine, p0.estimate(pe.line, 16, W - 30).h);
    }
    var hasMed = has(spec.medium_label);
    var top = 10 + maxTitle + 10;
    var bodyH = n === 1 ? 300 : 250;
    var h = Math.ceil(top + bodyH + 8 + maxLine + (hasMed ? 50 : 14));
    var p = newPic(h, "fluid_response");
    var r = bump(12);
    var medRef = null, fluidTops = [];
    for (var i = 0; i < n; i++) {
      var pn = panels[i];
      need(isObj(pn));
      var kind = oneOf(pn.kind, ["push_back", "wave_travel", "rubbing"], "push_back");
      var px0 = 20 + W * i, pcx = px0 + W / 2;
      var key = "panels/" + i;
      fluidTops.push([pcx, top + bodyH * 0.25]);
      var L = 2.4, D = 0.55, H = 1;
      var cam = camera(0.38, 0.42, 6);
      var padX = n === 1 ? 170 : 14;
      var view = fitView(cam, [[0, -D, 0], [L, -D, 0], [L, D, 0], [0, D, 0], [0, -D, H], [L, D, H], [0, D, H], [L, -D, H], [-0.6, 0, 0.5], [-0.5, 0, 1.7], [L, -D, 1.75]], [px0 + padX, top + 6, px0 + W - padX, top + bodyH - 6]);
      var g = p.part(key, pn.role, "pp-sv-fluid pp-hbo");
      var med = p.part(hasMed ? "medium" : "", "neutral", "pp-sv-medium");
      var box = frTank(p, g, view, L, D, H);
      var parts = [];
      var j, x, y, z;
      if (kind === "push_back") {
        // ピストン（左）で押し込む。押した側に粒が詰まり、押し返す矢印が出る
        var px = 0.5;
        // 粒を層（柱）に並べ、ピストンに近い層ほど間隔を詰める（押された側が密になるのが見える）
        var ncol = 16;
        for (j = 0; j < ncol; j++) {
          var uc = Math.pow(j / (ncol - 1), 1.7);
          var xc = px + 0.07 + uc * (L - px - 0.13);
          for (var gy2 = 0; gy2 < 3; gy2++) for (var gz2 = 0; gz2 < 4; gz2++) {
            parts.push([xc + (r() - 0.5) * 0.02, lerp(-D * 0.8, D * 0.8, gy2 / 2) + (r() - 0.5) * 0.08, lerp(0.12, H - 0.12, gz2 / 3) + (r() - 0.5) * 0.06]);
          }
        }
        // 押されて密になった所の淡い帯
        var db0 = [view(px + 0.02, -D, 0), view(px + 0.42, -D, 0), view(px + 0.42, -D, H), view(px + 0.02, -D, H)];
        p.add(g, "polygon", { "class": "pp-fk pp-sv-band pp-sv-band-dense", points: ptsAttr(db0) });
        var pist = [view(px, -D, 0), view(px, D, 0), view(px, D, H), view(px, -D, H)];
        var pist2 = [view(px - 0.12, -D, 0), view(px, -D, 0), view(px, -D, H), view(px - 0.12, -D, H)];
        drawParts();
        p.add(g, "polygon", { "class": "pp-fk pp-sv-piston-side", points: ptsAttr(pist2) });
        p.add(g, "polygon", { "class": "pp-fkb pp-sk pp-sv-piston pp-hb", points: ptsAttr(pist) });
        var rod0 = view(-0.6, 0, H / 2), rod1 = view(px - 0.06, 0, H / 2);
        p.add(g, "line", { "class": "pp-sk pp-sv-rod", x1: n1(rod0[0]), y1: n1(rod0[1]), x2: n1(rod1[0]), y2: n1(rod1[1]) });
        ball(p, g, rod0[0], rod0[1], 11, pn.role);
        var pa = view(-0.45, 0, H * 1.25), pb = view(0.35, 0, H * 1.25);
        p.arrow(g, pa[0], pa[1], pb[0], pb[1], { w: 6, head: 18, cls: "pp-sk", headCls: "pp-fk" });
        var ra0 = view(px + 0.9, 0, H * 1.18), rac = view(px + 0.45, 0, H * 1.62), ra1 = view(px + 0.12, 0, H * 1.22);
        p.curveArrow(g, ra0[0], ra0[1], rac[0], rac[1], ra1[0], ra1[1], { w: 4, head: 15, cls: "pp-sk pp-nofill pp-sv-pushback", headCls: "pp-fk" });
      } else if (kind === "wave_travel") {
        // 粒の層の詰まり・まばらが、右へ進む。粒は柱（層）に並べ、詰まった所に淡い帯を置く
        var nl = 30;
        for (j = 0; j < nl; j++) {
          var s0 = j / (nl - 1);
          x = clamp(0.06 + s0 * (L - 0.12) + 0.16 * Math.sin(s0 * TAU * 2.2), 0.05, L - 0.05);
          for (var gy = 0; gy < 3; gy++) for (var gz = 0; gz < 4; gz++) {
            parts.push([x + (r() - 0.5) * 0.02, lerp(-D * 0.8, D * 0.8, gy / 2) + (r() - 0.5) * 0.08, lerp(0.12, H - 0.12, gz / 3) + (r() - 0.5) * 0.06]);
          }
        }
        for (j = 0; j < 3; j++) {
          var xc = 0.06 + (j + 0.5) / 2.2 * (L - 0.12);
          if (xc > L - 0.1) continue;
          var band = [view(xc - 0.07, -D, 0), view(xc - 0.07, D, 0), view(xc - 0.07, D, H), view(xc - 0.07, -D, H)];
          var band2 = [view(xc + 0.07, -D, 0), view(xc + 0.07, D, 0), view(xc + 0.07, D, H), view(xc + 0.07, -D, H)];
          p.add(g, "polygon", { "class": "pp-fk pp-sv-band", points: ptsAttr([band[0], band2[0], band2[3], band[3]]) });
          p.add(g, "polygon", { "class": "pp-fk pp-sv-band", points: ptsAttr(band2) });
        }
        drawParts();
        // 密度の波（上に曲線）と進む向き
        var wv = [];
        for (j = 0; j <= 80; j++) {
          var sw = j / 80;
          wv.push(view(0.06 + sw * (L - 0.12), -D, H * 1.22 - 0.16 * Math.cos(sw * TAU * 2.2)));
        }
        p.add(g, "path", { "class": "pp-sk pp-nofill pp-sv-dwave pp-hb", d: smoothD(wv) });
        var wa = view(L * 0.35, -D, H * 1.62), wb = view(L * 0.85, -D, H * 1.62);
        p.arrow(g, wa[0], wa[1], wb[0], wb[1], { w: 5, head: 17, cls: "pp-sk", headCls: "pp-fk" });
      } else {
        // 上の板が右へ動き、下の板は止まっている。間の層の速さが下へ行くほど遅れる
        var NL = 5;
        for (j = 0; j < NL; j++) {
          z = 0.12 + j * (H - 0.24) / (NL - 1);
          for (var m = 0; m < 22; m++) parts.push([0.1 + r() * (L - 0.2), (r() * 2 - 1) * D * 0.85, z + (r() - 0.5) * 0.05]);
        }
        drawParts();
        var bot = [view(0, -D, 0), view(L, -D, 0), view(L, D, 0), view(0, D, 0)];
        var hatch = p.add(g, "g", { "class": "pp-sv-wall-fixed" });
        for (j = 0; j < 14; j++) {
          var hp = view(0.1 + j * (L - 0.2) / 13, -D, 0);
          p.add(hatch, "line", { "class": "pp-sv-hatch", x1: n1(hp[0]), y1: n1(hp[1]), x2: n1(hp[0] - 10), y2: n1(hp[1] + 12) });
        }
        void bot;
        var tp = [view(0, -D, H), view(L, -D, H), view(L, D, H), view(0, D, H)];
        var tp2 = [view(0, -D, H), view(L, -D, H), view(L, -D, H + 0.1), view(0, -D, H + 0.1)];
        p.add(g, "polygon", { "class": "pp-fkb pp-sk pp-sv-plate pp-hb", points: ptsAttr(tp) });
        p.add(g, "polygon", { "class": "pp-fk pp-sv-piston-side", points: ptsAttr(tp2) });
        for (j = 0; j < NL; j++) {
          z = 0.12 + j * (H - 0.24) / (NL - 1);
          var len = 0.15 + 0.85 * j / (NL - 1);
          var a0 = view(0.2, -D, z), a1 = view(0.2 + len * 1.2, -D, z);
          p.arrow(g, a0[0], a0[1], a1[0], a1[1], { w: 3.4, head: 13, cls: "pp-sk", headCls: "pp-fk" });
        }
        var ta = view(L * 0.4, -D, H * 1.35), tb = view(L * 0.9, -D, H * 1.35);
        p.arrow(g, ta[0], ta[1], tb[0], tb[1], { w: 6, head: 18, cls: "pp-sk", headCls: "pp-fk" });
        // 速さの先端を結ぶ線（下ほど遅れる形）
        var prof = [];
        for (j = 0; j < NL; j++) { z = 0.12 + j * (H - 0.24) / (NL - 1); prof.push(view(0.2 + (0.15 + 0.85 * j / (NL - 1)) * 1.2, -D, z)); }
        p.add(g, "path", { "class": "pp-sk pp-nofill pp-sv-profile", d: pathD(prof) });
      }
      box.drawFront(g, false);
      function drawParts() {
        parts.sort(function (aa, bb) { return view(bb[0], bb[1], bb[2])[2] - view(aa[0], aa[1], aa[2])[2]; });
        for (var q = 0; q < parts.length; q++) {
          var sp = view(parts[q][0], parts[q][1], parts[q][2]);
          var t = view.t(sp[2]);
          p.add(med, "circle", { "class": "pp-sv-particle", cx: n1(sp[0]), cy: n1(sp[1]), r: n1(lerp(5, 3, t)), "fill-opacity": Math.round(lerp(0.9, 0.45, t) * 100) / 100 });
          if (i === 0 && t < 0.3 && (!medRef || sp[1] > medRef[1])) medRef = sp;
        }
      }
      p.label(pn.label, pcx, 8, { key: key, role: pn.role, ay: "t", fs: 20, w: W - 30, cls: "pp-lbl-strong" });
      if (has(pn.line)) p.label(pn.line, pcx, top + bodyH + 4, { key: key, role: pn.role, ay: "t", fs: 20, w: W - 30, cls: "pp-lbl-sub" });
    }
    if (hasMed) {
      p.place(spec.medium_label, [[500, h - 6, "c", "b"]], { key: "medium", fs: 20, w: 600, cls: "pp-lbl-strong", from: medRef, leader: true });
    }
    for (var fa2 = 0; fa2 < fluidTops.length; fa2++) setAnchor(p, "panels/" + fa2, fluidTops[fa2][0], fluidTops[fa2][1]);
    if (hasMed && medRef) setAnchor(p, "medium", medRef[0], medRef[1]);
    return p.finish(plate);
  }

  // ===========================================================================
  // 12. structure_growth — 同じ箱を 2〜3 の時点で並べ、ほぼ一様な点が寄り集まって網と塊に育つ。
  // ===========================================================================
  var SG_GROWTH = { slow: 0.45, standard: 0.75, fast: 1 };

  // 粒: はじめはほぼ一様。行き先はいちばん近い網の上（糸か節）なので、時間とともにその場で寄り集まる。
  function sgParticles(web) {
    var r = bump(81);
    var gauss = function () { return Math.sqrt(-2 * Math.log(Math.max(1e-9, r()))) * Math.cos(TAU * r()); };
    var list = [];
    for (var i = 0; i < 300; i++) {
      var st = [r() * 1.9 - 0.95, r() * 1.9 - 0.95, r() * 1.9 - 0.95];
      var best = null, bd = Infinity;
      for (var e = 0; e < web.edges.length; e++) {
        var A = web.nodes[web.edges[e][0]], B = web.nodes[web.edges[e][1]];
        var ab = [B[0] - A[0], B[1] - A[1], B[2] - A[2]];
        var t = ((st[0] - A[0]) * ab[0] + (st[1] - A[1]) * ab[1] + (st[2] - A[2]) * ab[2]) / Math.max(1e-6, ab[0] * ab[0] + ab[1] * ab[1] + ab[2] * ab[2]);
        t = clamp(t, 0, 1);
        // 節の近くへ寄りやすく（端に寄せる）
        t = t < 0.5 ? t * t * 2 : 1 - (1 - t) * (1 - t) * 2;
        var q = [A[0] + ab[0] * t, A[1] + ab[1] * t, A[2] + ab[2] * t];
        var dd = d3(st, q);
        if (dd < bd) { bd = dd; best = q; }
      }
      var en = [best[0] + gauss() * 0.03, best[1] + gauss() * 0.03, best[2] + gauss() * 0.03];
      list.push({ s: st, e: en });
    }
    return list;
  }

  function renderStructureGrowth(spec, plate) {
    var stages = arr(spec.stages).slice(0, 3);
    var variants = arr(spec.variants).slice(0, 2);
    need(stages.length >= 2 && variants.length >= 1);
    var n = stages.length, nv = variants.length;
    var hasBox = has(spec.box_label);
    var LW = 170;
    var top = 46, bottom = 64;
    var RH = isWide(plate) ? (nv === 1 ? 320 : 186) : (nv === 1 ? 330 : 270);
    var h = top + RH * nv + bottom;
    var p = newPic(h, "structure_growth");
    var W = (985 - LW) / n;
    var web = swGenerate();
    var parts = sgParticles(web);
    var cam = camera(0.6, 0.42, 5.2);
    var corners = [];
    for (var a = -1; a <= 1; a += 2) for (var b = -1; b <= 1; b += 2) for (var c = -1; c <= 1; c += 2) corners.push([a, b, c]);
    // 窓の地（全部の箱）は部品の外にまとめて先に描く
    var bgAll = p.add(p.svg, "g", { "class": "pp-sv-win" });
    var cells = [];
    for (var v = 0; v < nv; v++) {
      for (var i = 0; i < n; i++) {
        var x0 = LW + W * i, y0 = top + RH * v;
        var view = fitView(cam, corners, [x0 + 14, y0 + 10, x0 + W - 14, y0 + RH - 10]);
        var box = drawBox(p, null, view, -1, 1, -1, 1, -1, 1);
        var poly = hull(box.S);
        skyWindow(p, bgAll, "polygon", { points: ptsAttr(poly) });
        p._svWin = true;
        starField(p, bgAll, inPoly(poly), x0, y0, x0 + W, y0 + RH, 40, 90 + v * 7 + i);
        p._svWin = false;
        cells.push({ v: v, i: i, view: view, box: box, poly: poly, x0: x0, y0: y0 });
      }
    }
    var firstBox = null;
    for (var vv = 0; vv < nv; vv++) {
      var va = variants[vv];
      need(isObj(va));
      var G = SG_GROWTH[va.growth] || SG_GROWTH.standard;
      var row = p.part("variants/" + vv, va.role, "pp-sv-growrow", null);
      row.setAttribute("class", row.getAttribute("class") + " pp-sv-win");
      p._svWin = true;
      for (var ci = 0; ci < cells.length; ci++) {
        var ce = cells[ci];
        if (ce.v !== vv) continue;
        var amt = ce.i / (n - 1) * G;
        var e = amt;
        var cg = p.part("stages/" + ce.i, va.role, "pp-sv-growcell pp-hbo", row);
        cg.setAttribute("class", cg.getAttribute("class") + " pp-sv-win");
        ce.box.drawBack(cg);
        // 育ってきた網（糸と節の淡い光）は寄り集まりが進んだ箱だけ
        if (e > 0.35) {
          var fa = Math.round(clamp((e - 0.35) * 1.15, 0, 0.75) * 100) / 100;
          for (var ed = 0; ed < web.edges.length; ed++) {
            var A = web.nodes[web.edges[ed][0]], B = web.nodes[web.edges[ed][1]];
            var sa = ce.view(A[0], A[1], A[2]), sb = ce.view(B[0], B[1], B[2]);
            p.add(cg, "line", { "class": "pp-sv-fil-glow", x1: n1(sa[0]), y1: n1(sa[1]), x2: n1(sb[0]), y2: n1(sb[1]), "stroke-width": 6, "stroke-opacity": Math.round(fa * 0.35 * 100) / 100 });
          }
          for (var nd = 0; nd < web.nodes.length; nd++) {
            var ns = ce.view(web.nodes[nd][0], web.nodes[nd][1], web.nodes[nd][2]);
            var gl = glow(p, cg, ns[0], ns[1], 9 + 6 * e, va.role);
            gl.setAttribute("opacity", fa);
          }
        }
        var pts = [];
        for (var q = 0; q < parts.length; q++) {
          var P0 = parts[q].s, P1 = parts[q].e;
          var wpt = [lerp(P0[0], P1[0], e), lerp(P0[1], P1[1], e), lerp(P0[2], P1[2], e)];
          pts.push(ce.view(wpt[0], wpt[1], wpt[2]));
        }
        pts.sort(function (x, y) { return y[2] - x[2]; });
        for (var pq = 0; pq < pts.length; pq++) {
          var t = ce.view.t(pts[pq][2]);
          p.add(cg, "circle", { "class": "pp-sv-gpt" + (pq === pts.length - 1 ? " pp-hb" : ""), cx: n1(pts[pq][0]), cy: n1(pts[pq][1]), r: n1(lerp(2.3, 1.1, t)), "fill-opacity": Math.round(lerp(1, 0.5, t) * 100) / 100 });
        }
        ce.box.drawFront(cg, true);
        if (ce.v === nv - 1 && ce.i === 0) firstBox = ce;
      }
      p._svWin = false;
      p.label(va.label, LW - 14, top + RH * (vv + 0.5), { key: "variants/" + vv, role: va.role, ax: "r", ay: "m", fs: 20, w: LW - 24, cls: "pp-lbl-strong" });
    }
    for (var si = 0; si < n; si++) {
      need(isObj(stages[si]));
      p.label(stages[si].label, LW + W * (si + 0.5), 6, { key: "stages/" + si, ay: "t", fs: 20, w: W - 20, cls: "pp-lbl-strong" });
    }
    // 時間の矢印（左から右へ）
    var ty = h - bottom + 22;
    p.axis(LW + 10, ty, 985, ty);
    p.label(spec.time_label, 985, ty + 10, { ax: "r", ay: "t", fs: 20, w: 300, cls: "pp-lbl-axis" });
    if (hasBox && firstBox) {
      var bl = firstBox.box.S;
      var lowest = bl[0];
      for (var bi = 0; bi < 8; bi++) if (bl[bi][1] > lowest[1]) lowest = bl[bi];
      p.place(spec.box_label, [[LW + 12, ty + 10, "l", "t"], [LW + 12, h - 4, "l", "b"]], { key: "box", fs: 20, w: Math.min(420, W * 1.6), cls: "pp-lbl-strong", from: lowest, leader: true });
    }
    for (var gc = 0; gc < cells.length; gc++) {
      var cc2 = cells[gc], ccx = cc2.x0 + W / 2, ccy = cc2.y0 + RH / 2;
      if (cc2.v === 0) setAnchor(p, "stages/" + cc2.i, ccx, cc2.y0 + 24);
      if (cc2.i === n - 1) setAnchor(p, "variants/" + cc2.v, ccx, ccy);
    }
    return p.finish(plate);
  }

  // ===========================================================================
  // 13. field_map — 場所ごとの値（場）を、高さの起伏の面と上から見た色の地図で。坂を感じて動く粒。
  // ===========================================================================
  function fmField(pattern) {
    if (pattern === "valley") return function (x, y) { return 1 - Math.exp(-((x - 0.05) * (x - 0.05) + (y + 0.05) * (y + 0.05)) / 0.32); };
    if (pattern === "ripples") return function (x, y) { var r = Math.sqrt(x * x + y * y); return 0.5 + 0.5 * Math.cos(r * 10) * Math.exp(-r * 0.7); };
    if (pattern === "gradient") return function (x, y) { return clamp(0.5 + 0.36 * x + 0.1 * y + 0.06 * Math.sin(3 * y + x), 0, 1); };
    return function (x, y) { return Math.exp(-((x + 0.08) * (x + 0.08) + (y - 0.06) * (y - 0.06)) / 0.3); };
  }

  // 等値線（marching squares）。返り値は線分の配列 [[x1,y1],[x2,y2]]（-1..1 の座標）。
  function fmContours(F, level, N) {
    var segs = [];
    var g = function (i, j) { return F(lerp(-1, 1, i / N), lerp(-1, 1, j / N)); };
    for (var i = 0; i < N; i++) for (var j = 0; j < N; j++) {
      var v = [g(i, j), g(i + 1, j), g(i + 1, j + 1), g(i, j + 1)];
      var P = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]];
      var cross = [];
      for (var k = 0; k < 4; k++) {
        var a = v[k], b = v[(k + 1) % 4];
        if ((a < level) !== (b < level)) {
          var t = (level - a) / (b - a);
          var pa = P[k], pb = P[(k + 1) % 4];
          cross.push([lerp(-1, 1, lerp(pa[0], pb[0], t) / N), lerp(-1, 1, lerp(pa[1], pb[1], t) / N)]);
        }
      }
      if (cross.length >= 2) segs.push([cross[0], cross[1]]);
      if (cross.length === 4) segs.push([cross[2], cross[3]]);
    }
    return segs;
  }

  function fmProbePath(F, pattern, kind) {
    var pts = [], x, y, i;
    if (kind === "rides_ripples") {
      var ang = -0.55;
      for (i = 0; i <= 30; i++) { var rr = lerp(0.18, 0.85, i / 30); pts.push([Math.cos(ang) * rr, Math.sin(ang) * rr]); }
      return pts;
    }
    var start = pattern === "valley" ? [0.78, -0.7] : pattern === "gradient" ? [0.75, -0.55] : pattern === "ripples" ? [0.08, -0.06] : [0.12, -0.18];
    x = start[0]; y = start[1];
    for (i = 0; i < 70; i++) {
      pts.push([x, y]);
      var h = 0.01, gx = (F(x + h, y) - F(x - h, y)) / (2 * h), gy = (F(x, y + h) - F(x, y - h)) / (2 * h);
      var gl = Math.sqrt(gx * gx + gy * gy);
      if (gl < 0.02 && i > 4) break;
      x -= gx / Math.max(gl, 0.3) * 0.035; y -= gy / Math.max(gl, 0.3) * 0.035;
      if (Math.abs(x) > 0.95 || Math.abs(y) > 0.95) break;
    }
    return pts;
  }

  // 値 → 色（淡い色と濃い色を値の割合で混ぜる。色は CSS 変数）。不透明なので小面の継ぎ目が出ない。
  function fmColor(v) {
    var pc = Math.round(clamp(v, 0, 1) * 20) * 5;
    return "fill: color-mix(in srgb, var(--pp-sv-fhi-c) " + pc + "%, var(--pp-sv-flo-c)); stroke: color-mix(in srgb, var(--pp-sv-fhi-c) " + pc + "%, var(--pp-sv-flo-c));";
  }

  function renderFieldMap(spec, plate) {
    var pattern = oneOf(spec.pattern, ["smooth_hill", "valley", "ripples", "gradient"], "smooth_hill");
    var probe = oneOf(spec.probe, ["none", "rolls_downhill", "rides_ripples"], "none");
    var hasVal = has(spec.value_label);
    var h = 430;
    var p = newPic(h, "field_map");
    var F = fmField(pattern);
    var HZ = 0.62;
    var cam = camera(0.62, 0.62, 5.6);
    var smp = [];
    for (var a = 0; a <= 6; a++) for (var b = 0; b <= 6; b++) { var sx = lerp(-1, 1, a / 6), sy = lerp(-1, 1, b / 6); smp.push([sx, sy, F(sx, sy) * HZ]); smp.push([sx, sy, 0]); }
    var mkLabel = spec.markers === "points" && has(spec.markers_label);
    var view = fitView(cam, smp, [24, mkLabel ? 100 : 48, 566, h - 12]);
    var S3 = function (x, y) { return view(x, y, F(x, y) * HZ); };
    var fg = p.part("field", "neutral", "pp-sv-field pp-hbo");
    // 立体の面: 小面ごとに「淡い色 + 濃い色を値の割合で重ねる + 坂の陰影」
    var N = 30, i, j;
    var L = [-0.45, -0.55, 0.7], ln = Math.sqrt(L[0] * L[0] + L[1] * L[1] + L[2] * L[2]);
    var quads = [];
    for (j = 0; j < N; j++) for (i = 0; i < N; i++) {
      var xa = lerp(-1, 1, i / N), xb = lerp(-1, 1, (i + 1) / N), ya = lerp(-1, 1, j / N), yb = lerp(-1, 1, (j + 1) / N);
      var q = [S3(xa, ya), S3(xb, ya), S3(xb, yb), S3(xa, yb)];
      var fv = (F(xa, ya) + F(xb, ya) + F(xb, yb) + F(xa, yb)) / 4;
      var zx = (F(xb, ya) - F(xa, ya) + F(xb, yb) - F(xa, yb)) / 2 / (xb - xa) * HZ;
      var zy = (F(xa, yb) - F(xa, ya) + F(xb, yb) - F(xb, ya)) / 2 / (yb - ya) * HZ;
      var nl = Math.sqrt(zx * zx + zy * zy + 1), lam = (-zx * L[0] - zy * L[1] + L[2]) / nl / ln;
      quads.push({ q: q, v: fv, sh: clamp(1 - lam, 0, 1), d: (q[0][2] + q[1][2] + q[2][2] + q[3][2]) / 4 });
    }
    quads.sort(function (x, y) { return y.d - x.d; });
    // 底の枠（高さ 0 の平面）
    var base = [view(-1, -1, 0), view(1, -1, 0), view(1, 1, 0), view(-1, 1, 0)];
    p.add(fg, "polygon", { "class": "pp-sv-fbase", points: ptsAttr(base) });
    for (var qi = 0; qi < quads.length; qi++) {
      var Q = quads[qi];
      p.add(fg, "polygon", { "class": "pp-sv-fcell", points: ptsAttr(Q.q), style: fmColor(Q.v) });
      p.add(fg, "polygon", { "class": "pp-sv-fshade", points: ptsAttr(Q.q), "fill-opacity": Math.round(Q.sh * 0.5 * 100) / 100 });
    }
    for (j = 0; j <= 10; j++) {
      var rowL = [], colL = [];
      for (i = 0; i <= 40; i++) { rowL.push(S3(lerp(-1, 1, i / 40), lerp(-1, 1, j / 10))); colL.push(S3(lerp(-1, 1, j / 10), lerp(-1, 1, i / 40))); }
      p.add(fg, "path", { "class": "pp-sv-fgrid", d: pathD(rowL) });
      p.add(fg, "path", { "class": "pp-sv-fgrid", d: pathD(colL) });
    }
    var rim3 = [];
    for (i = 0; i <= 20; i++) rim3.push(S3(lerp(-1, 1, i / 20), -1));
    for (i = 0; i <= 20; i++) rim3.push(S3(1, lerp(-1, 1, i / 20)));
    for (i = 20; i >= 0; i--) rim3.push(S3(lerp(-1, 1, i / 20), 1));
    for (i = 20; i >= 0; i--) rim3.push(S3(-1, lerp(-1, 1, i / 20)));
    p.add(fg, "path", { "class": "pp-sv-frim pp-hb", d: pathD(rim3, true) });
    // 上から見た色の地図（右）
    var MX0 = 630, MY0 = 84, MS = 290;
    var M = function (x, y) { return [MX0 + (x + 1) / 2 * MS, MY0 + (1 - (y + 1) / 2) * MS]; };
    var mg = p.part("field", "neutral", "pp-sv-fmap pp-hbo");
    var NM = 44;
    var cw = MS / NM;
    for (j = 0; j < NM; j++) for (i = 0; i < NM; i++) {
      var cx = lerp(-1, 1, (i + 0.5) / NM), cy = lerp(-1, 1, (j + 0.5) / NM);
      var mp = M(lerp(-1, 1, i / NM), lerp(-1, 1, (j + 1) / NM));
      p.add(mg, "rect", { "class": "pp-sv-fcell", x: n1(mp[0]), y: n1(mp[1]), width: n1(cw + 0.8), height: n1(cw + 0.8), style: fmColor(F(cx, cy)) });
    }
    var levels = [0.2, 0.4, 0.6, 0.8];
    for (var lv = 0; lv < levels.length; lv++) {
      var segs = fmContours(F, levels[lv], 36);
      for (var sgi = 0; sgi < segs.length; sgi++) {
        var c1 = M(segs[sgi][0][0], segs[sgi][0][1]), c2 = M(segs[sgi][1][0], segs[sgi][1][1]);
        p.add(mg, "line", { "class": "pp-sv-fcontour", x1: n1(c1[0]), y1: n1(c1[1]), x2: n1(c2[0]), y2: n1(c2[1]) });
        // 同じ等値線を立体の面にも
        var d1 = view(segs[sgi][0][0], segs[sgi][0][1], levels[lv] * HZ + 0.004), d2 = view(segs[sgi][1][0], segs[sgi][1][1], levels[lv] * HZ + 0.004);
        p.add(fg, "line", { "class": "pp-sv-fcontour", x1: n1(d1[0]), y1: n1(d1[1]), x2: n1(d2[0]), y2: n1(d2[1]) });
      }
    }
    p.add(mg, "rect", { "class": "pp-sv-fmapedge pp-hb", x: MX0, y: MY0, width: MS, height: MS });
    p.avoid(MX0, MY0, MX0 + MS, MY0 + MS);
    // 点（値の高い所ほど密に散らす。面の起伏に乗せ、地図の同じ場所にも打つ）
    if (spec.markers === "points") {
      var mkg = p.part("markers", "neutral", "pp-sv-markers");
      var mr = bump(97);
      var mk = [];
      for (var tries = 0; mk.length < 170 && tries < 6000; tries++) {
        var mx = mr() * 1.9 - 0.95, my = mr() * 1.9 - 0.95;
        var fvv = clamp(F(mx, my), 0, 1);
        if (mr() < fvv * fvv * 0.95 + 0.02) mk.push([mx, my, fvv]);
      }
      var mk3 = [];
      for (var mi = 0; mi < mk.length; mi++) mk3.push({ s: view(mk[mi][0], mk[mi][1], mk[mi][2] * HZ + 0.012), m: M(mk[mi][0], mk[mi][1]), v: mk[mi][2] });
      mk3.sort(function (x, y) { return y.s[2] - x.s[2]; });
      var dense = null;
      for (var mj = 0; mj < mk3.length; mj++) {
        var t3 = view.t(mk3[mj].s[2]);
        p.add(mkg, "circle", { "class": "pp-sv-marker" + (mj === mk3.length - 1 ? " pp-hb" : ""), cx: n1(mk3[mj].s[0]), cy: n1(mk3[mj].s[1]), r: n1(lerp(3.6, 2.4, t3)) });
        p.add(mkg, "circle", { "class": "pp-sv-marker", cx: n1(mk3[mj].m[0]), cy: n1(mk3[mj].m[1]), r: 2.6 });
        if (!dense || mk3[mj].v > dense.v) dense = mk3[mj];
      }
      if (dense) setAnchor(p, "markers", dense.s[0], dense.s[1]);
      if (dense && has(spec.markers_label)) {
        p.place(spec.markers_label, [
          [20, 44, "l", "t"], [20, h - 70, "l", "t"], [dense.s[0] + 60, 40, "c", "t"]
        ], { key: "markers", fs: 20, w: 220, cls: "pp-lbl-strong pp-lbl-boxed", from: [dense.s[0], dense.s[1]], leader: true });
      }
    }
    // 立体 → 地図（上から見る）
    var ag = p.add(p.svg, "g", { "class": "pp-sv-between" });
    p.arrow(ag, 572, MY0 + MS / 2, 626, MY0 + MS / 2, { w: 4, head: 14, cls: "pp-flow", headCls: "pp-flow-head" });
    // 値（高さ = 値）: 立体に縦の矢印、地図の横に濃淡の帯
    if (hasVal) {
      var vg = p.part("value", "neutral", "pp-sv-value pp-hbo");
      var pk = [0, 0], best = -1;
      for (var vi = 0; vi <= 10; vi++) for (var vj = 0; vj <= 10; vj++) {
        var vx = lerp(-0.8, 0.8, vi / 10), vy = lerp(-0.8, 0.8, vj / 10);
        if (F(vx, vy) > best) { best = F(vx, vy); pk = [vx, vy]; }
      }
      var v0 = view(pk[0], pk[1], 0), v1 = S3(pk[0], pk[1]);
      p.add(vg, "line", { "class": "pp-sv-vdrop", x1: n1(v0[0]), y1: n1(v0[1]), x2: n1(v1[0]), y2: n1(v1[1]) });
      p.arrow(vg, v0[0], v0[1], v1[0], v1[1] + 6, { w: 3.6, head: 14, cls: "pp-sv-varrow pp-hb", headCls: "pp-sv-varrow-head" });
      p.add(vg, "circle", { "class": "pp-sv-vbase", cx: n1(v0[0]), cy: n1(v0[1]), r: 4 });
      var bx = MX0 + MS + 16;
      var bid = grad(p, "neutral", "linearGradient", "fbar", { x1: "0", y1: "1", x2: "0", y2: "0" }, [[0, "pp-sv-c-flo", 1], [1, "pp-sv-c-fhi", 1]]);
      p.add(vg, "rect", { "class": "pp-sv-fbar", x: bx, y: MY0, width: 16, height: MS, rx: 3, fill: "url(#" + bid + ")" });
      p.arrow(vg, bx + 8, MY0 + MS + 4, bx + 8, MY0 - 2, { w: 2, head: 10, cls: "pp-sv-varrow", headCls: "pp-sv-varrow-head" });
      p.avoid(v0[0] - 8, v1[1], v0[0] + 8, v0[1]);
      p.place(spec.value_label, [[bx + 18, MY0 - 12, "r", "b"], [MX0 + MS / 2, MY0 + MS + 14, "c", "t"]], { key: "value", fs: 20, w: 240, cls: "pp-lbl-strong" });
    }
    // 粒（坂を下る／さざ波に乗る）
    if (probe !== "none") {
      var pp = fmProbePath(F, pattern, probe);
      var pg = p.part("probe", "neutral", "pp-sv-probe pp-hbo");
      var tr3 = [], tr2 = [];
      for (i = 0; i < pp.length; i++) { var z3 = view(pp[i][0], pp[i][1], F(pp[i][0], pp[i][1]) * HZ + 0.02); tr3.push(z3); tr2.push(M(pp[i][0], pp[i][1])); }
      var at = Math.max(1, Math.floor(pp.length * (probe === "rides_ripples" ? 0.45 : 0.62)));
      var past3 = tr3.slice(0, at + 1), fut3 = tr3.slice(at);
      p.add(pg, "path", { "class": "pp-sv-halo", d: smoothD(tr3), "stroke-width": 8 });
      p.add(pg, "path", { "class": "pp-sv-ptrail", d: smoothD(past3) });
      if (fut3.length > 1) curveWithHead(p, pg, fut3, { cls: "pp-sv-path", w: 3.6, headSize: 15 });
      ball(p, pg, tr3[at][0], tr3[at][1] - 8, 10, "neutral", "pp-hb");
      p.add(pg, "path", { "class": "pp-sv-ptrail", d: smoothD(tr2.slice(0, at + 1)) });
      if (tr2.length - at > 1) curveWithHead(p, pg, tr2.slice(at), { cls: "pp-sv-path", w: 3.2, headSize: 13 });
      p.add(pg, "circle", { "class": "pp-sv-pdot", cx: n1(tr2[at][0]), cy: n1(tr2[at][1]), r: 7 });
      setAnchor(p, "probe", tr3[at][0], tr3[at][1] - 12);
      p.avoidPath(tr3, 10);
      p.place(spec.probe_label, [
        [tr3[at][0] + 24, tr3[at][1] - 30, "l", "b"], [tr3[at][0] - 24, tr3[at][1] - 30, "r", "b"], [tr3[at][0], tr3[at][1] + 30, "c", "t"]
      ], { key: "probe", fs: 20, w: 240, cls: "pp-lbl-strong pp-lbl-boxed", from: [tr3[at][0], tr3[at][1] - 10] });
    }
    p.label(spec.field_label, 295, 8, { key: "field", ay: "t", fs: 20, w: 520, cls: "pp-lbl-strong" });
    var pkA = [0, 0], pkV = -1;
    for (var ai = 0; ai <= 12; ai++) for (var aj = 0; aj <= 12; aj++) {
      var ax2 = lerp(-0.9, 0.9, ai / 12), ay2 = lerp(-0.9, 0.9, aj / 12);
      if (F(ax2, ay2) > pkV) { pkV = F(ax2, ay2); pkA = [ax2, ay2]; }
    }
    var pkS = S3(pkA[0], pkA[1]);
    setAnchor(p, "field", pkS[0], pkS[1], true);
    if (hasVal) setAnchor(p, "value", MX0 + MS + 24, MY0 + 20);
    return p.finish(plate);
  }

  // ===========================================================================
  // 14. question_fork — 大きな問いの分かれ道。手前の観測事実から、奥で答えの候補へ分かれる立体の道と道標。
  //     この論文の測定は、分岐点に立つ灯台の明かり。outcome で道の様子（霧・柵・照らす・どれも開く）を描き分ける。
  // ===========================================================================
  // 道の帯（中心線の点列を左右に広げた多角形）。pts は世界の [x, y]、w は半幅。
  function qfRibbon(view, pts, w) {
    var L = [], R = [];
    for (var i = 0; i < pts.length; i++) {
      var a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)];
      var dx = b[0] - a[0], dy = b[1] - a[1], dl = Math.sqrt(dx * dx + dy * dy) || 1;
      var nx = -dy / dl, ny = dx / dl;
      L.push(view(pts[i][0] + nx * w, pts[i][1] + ny * w, 0));
      R.push(view(pts[i][0] - nx * w, pts[i][1] - ny * w, 0));
    }
    return { L: L, R: R, poly: L.concat(R.slice().reverse()) };
  }
  function qfCurve(a, c, b, n) {
    var out = [];
    for (var i = 0; i <= n; i++) {
      var t = i / n, u = 1 - t;
      out.push([u * u * a[0] + 2 * u * t * c[0] + t * t * b[0], u * u * a[1] + 2 * u * t * c[1] + t * t * b[1]]);
    }
    return out;
  }

  // 板（看板・道標）の高さ: 題と副題の両方の行数を控えめに多く見積もる（折れても板からはみ出さない）。
  // 板の字は題 21・副題はその 0.76 倍 = 16（舞台でも読める大きさ）。
  var QF_FS = 21;
  function qfBoard(title, line, w) {
    var tl = Math.max(1, Math.ceil(textUnits(title) * QF_FS * 1.08 / w - 0.02));
    var sl = has(line) ? Math.max(1, Math.ceil(textUnits(line) * QF_FS * 0.76 * 1.08 / w - 0.02)) : 0;
    var tw = Math.min(w, Math.max(textUnits(title) * QF_FS, sl ? textUnits(line) * QF_FS * 0.76 : 0) * 1.04);
    return { w: tw, h: tl * QF_FS * 1.36 + (sl ? sl * QF_FS * 0.76 * 1.4 + 6 : 0) + 18 };
  }

  function renderQuestionFork(spec, plate) {
    var cands = arr(spec.candidates).slice(0, 3);
    need(cands.length >= 2);
    var n = cands.length;
    var outcome = oneOf(spec.outcome, ["undecided", "narrows", "supports_one", "consistent_with_all"], "undecided");
    var sup = parseInt(spec.supported, 10);
    if (!(sup >= 0 && sup < n)) sup = 0;
    var h = isWide(plate) ? 470 : 560;
    var p = newPic(h, "question_fork");
    var cam = camera(0, 0.42, 6.2);
    var FY = 1.7, EY = 5.2, HW = 0.36;
    var ends = n === 2 ? [[-2.3, EY], [2.3, EY]] : [[-2.9, EY - 0.2], [0, EY + 0.5], [2.9, EY - 0.2]];
    var smp = [[-1.6, -0.35, 0], [1.6, -0.35, 0], [-3.4, EY + 0.6, 0], [3.4, EY + 0.6, 0]];
    var view = fitView(cam, smp, [40, 190, 960, h - 4]);
    // 空と地面（地平線より上は淡い空、下は奥ほど明るい地面）
    var hz = view(0, 40, 0)[1];
    var bg = p.add(p.svg, "g", { "class": "pp-sv-qfbg" });
    var skyG = grad(p, "neutral", "linearGradient", "qfsky", { x1: "0", y1: "0", x2: "0", y2: "1" }, [[0, "pp-sv-c-surface", 1], [1, "pp-sv-c-kb", 1]]);
    hz = clamp(hz, 20, h - 40);
    p.add(bg, "rect", { x: 0, y: 0, width: 1000, height: n1(hz), fill: "url(#" + skyG + ")", "class": "pp-sv-qfsky" });
    var grG = grad(p, "neutral", "linearGradient", "qfground", { x1: "0", y1: "0", x2: "0", y2: "1" }, [[0, "pp-sv-c-kb", 0.9], [1, "pp-sv-c-kb", 0.35]]);
    p.add(bg, "rect", { x: 0, y: n1(hz), width: 1000, height: n1(h - hz), fill: "url(#" + grG + ")", "class": "pp-sv-qfground" });
    p.add(bg, "line", { "class": "pp-sv-qfhorizon", x1: 0, y1: n1(hz), x2: 1000, y2: n1(hz) });
    // 遠くの丘（奥行きの手がかり）
    var hills = [];
    for (var hq = 0; hq <= 40; hq++) { var hx = hq / 40 * 1000; hills.push([hx, hz - 10 - 14 * Math.sin(hq * 0.45) - 8 * Math.sin(hq * 1.3 + 1)]); }
    hills.push([1000, hz]); hills.push([0, hz]);
    p.add(bg, "polygon", { "class": "pp-sv-qfhill", points: ptsAttr(hills) });
    // 枝道（奥から先に描く）と幹の道
    var branchPts = [];
    for (var i = 0; i < n; i++) {
      var e = ends[i];
      branchPts.push(qfCurve([0, FY], [e[0] * 0.15, FY + (e[1] - FY) * 0.5], e, 30));
    }
    var trunk = [];
    for (var tq = 0; tq <= 10; tq++) trunk.push([0, lerp(-0.35, FY, tq / 10)]);
    var lit = function (k) {
      if (outcome === "supports_one") return k === sup ? 2 : 0;
      if (outcome === "consistent_with_all") return 1;
      if (outcome === "narrows") return 1;
      return 0;
    };
    var fenced = -1;
    if (outcome === "narrows") fenced = sup === n - 1 ? 0 : n - 1;
    var signs = [];
    var bgroups = [];
    for (var bI = 0; bI < n; bI++) {
      var ci = cands[bI];
      need(isObj(ci));
      var g = p.part("candidates/" + bI, ci.role, "pp-sv-branch pp-hbo");
      bgroups.push(g);
      var rb = qfRibbon(view, branchPts[bI], HW);
      p.add(g, "polygon", { "class": "pp-sv-road", points: ptsAttr(rb.poly) });
      p.add(g, "path", { "class": "pp-sv-roadedge", d: pathD(rb.L) });
      p.add(g, "path", { "class": "pp-sv-roadedge", d: pathD(rb.R) });
      var mid = [];
      for (var mq = 0; mq < branchPts[bI].length; mq++) mid.push(view(branchPts[bI][mq][0], branchPts[bI][mq][1], 0.002));
      p.add(g, "path", { "class": "pp-sv-roadmid", d: pathD(mid) });
      // 道の様子
      var lv = lit(bI);
      if (lv === 2) p.add(g, "polygon", { "class": "pp-sk pp-fk pp-sv-roadlit pp-hb", points: ptsAttr(rb.poly) });
      else if (lv === 1) p.add(g, "polygon", { "class": "pp-fk pp-sv-roadlit1 pp-hb", points: ptsAttr(rb.poly) });
      else p.add(g, "polygon", { "class": "pp-sv-roaddark" + (outcome === "supports_one" ? "" : " pp-sv-roaddark0") + " pp-hb", points: ptsAttr(rb.poly) });
      if (bI === fenced) {
        // 柵: 道を横切る杭と横木
        var fp = branchPts[bI][15], fq2 = branchPts[bI][16];
        var fdx = fq2[0] - fp[0], fdy = fq2[1] - fp[1], fdl = Math.sqrt(fdx * fdx + fdy * fdy);
        var fnx = -fdy / fdl, fny = fdx / fdl;
        var posts = [];
        for (var pk = 0; pk <= 4; pk++) {
          var off = lerp(-HW * 1.25, HW * 1.25, pk / 4);
          posts.push([view(fp[0] + fnx * off, fp[1] + fny * off, 0), view(fp[0] + fnx * off, fp[1] + fny * off, 0.32)]);
        }
        var fg = p.add(g, "g", { "class": "pp-sv-fence" });
        for (var pk2 = 0; pk2 < posts.length; pk2++) p.add(fg, "line", { "class": "pp-sv-fencepost", x1: n1(posts[pk2][0][0]), y1: n1(posts[pk2][0][1]), x2: n1(posts[pk2][1][0]), y2: n1(posts[pk2][1][1]) });
        for (var rl = 0; rl < 2; rl++) {
          var hy = [0.12, 0.26][rl];
          var a0 = view(fp[0] + fnx * (-HW * 1.25), fp[1] + fny * (-HW * 1.25), hy), a1 = view(fp[0] + fnx * HW * 1.25, fp[1] + fny * HW * 1.25, hy);
          p.add(fg, "line", { "class": "pp-sv-fencerail", x1: n1(a0[0]), y1: n1(a0[1]), x2: n1(a1[0]), y2: n1(a1[1]) });
        }
      }
      signs.push({ i: bI, end: view(ends[bI][0], ends[bI][1], 0), dir: ends[bI][0] });
    }
    var tg = p.add(p.svg, "g", { "class": "pp-sv-trunk" });
    var tr = qfRibbon(view, trunk, HW * 1.05);
    p.add(tg, "polygon", { "class": "pp-sv-road", points: ptsAttr(tr.poly) });
    p.add(tg, "path", { "class": "pp-sv-roadedge", d: pathD(tr.L) });
    p.add(tg, "path", { "class": "pp-sv-roadedge", d: pathD(tr.R) });
    var tmid = [];
    for (var tm = 0; tm < trunk.length; tm++) tmid.push(view(trunk[tm][0], trunk[tm][1], 0.002));
    p.add(tg, "path", { "class": "pp-sv-roadmid", d: pathD(tmid) });
    // 霧（決まっていない道の先）
    if (outcome === "undecided" || outcome === "narrows") {
      var fogG = p.add(p.svg, "g", { "class": "pp-sv-fog" });
      var fogId = grad(p, "neutral", "radialGradient", "fog", { cx: "50%", cy: "50%", r: "50%" }, [[0, "pp-sv-c-surface", 0.95], [0.6, "pp-sv-c-surface", 0.7], [1, "pp-sv-c-surface", 0]]);
      for (var fz = 0; fz < n; fz++) {
        if (outcome === "narrows" && fz === fenced) continue;
        var fe = signs[fz].end;
        var fr = outcome === "undecided" ? 1 : 0.6;
        p.add(fogG, "ellipse", { cx: n1(fe[0]), cy: n1(fe[1] - 6), rx: n1(150 * fr + 40), ry: n1(46 * fr + 16), fill: "url(#" + fogId + ")" });
      }
    }
    // 灯台（分岐点の脇）と明かり
    var pg = p.part("probe", "neutral", "pp-sv-lighthouse pp-hbo");
    var lb = n === 2 ? view(0, FY + 1.1, 0) : view(1.05, FY + 0.35, 0);
    var lsz = view.len(1, lb[2]);
    var TH = 0.62 * lsz, TW0 = 0.11 * lsz, TW1 = 0.07 * lsz;
    var lamp = [lb[0], lb[1] - TH - 0.12 * lsz];
    var beamMode = outcome === "undecided" ? 0 : 1;
    var beamG = p.add(pg, "g", { "class": "pp-sv-beams" });
    var beamLines = [];
    for (var bm = 0; bm < n; bm++) {
      var tgt = view(ends[bm][0], ends[bm][1] - (beamMode ? 0 : 2.2), 0.1);
      if (outcome === "supports_one" && bm !== sup) continue;
      var bdx = tgt[0] - lamp[0], bdy = tgt[1] - lamp[1], bl = Math.sqrt(bdx * bdx + bdy * bdy);
      var bln = [];
      for (var bq = 1; bq <= 10; bq++) bln.push([lamp[0] + bdx * bq / 10, lamp[1] + bdy * bq / 10]);
      beamLines.push(bln);
      var spread = (outcome === "supports_one" ? 0.16 : 0.11) * bl;
      var nx2 = -bdy / bl, ny2 = bdx / bl;
      var bid = grad(p, "neutral", "linearGradient", "beam" + bm, { gradientUnits: "userSpaceOnUse", x1: n1(lamp[0]), y1: n1(lamp[1]), x2: n1(tgt[0]), y2: n1(tgt[1]) }, [[0, "pp-sv-c-beam", 0.95], [1, "pp-sv-c-beam", beamMode ? 0.18 : 0]]);
      p.add(beamG, "polygon", { "class": "pp-sv-beam", points: ptsAttr([lamp, [tgt[0] + nx2 * spread, tgt[1] + ny2 * spread], [tgt[0] - nx2 * spread, tgt[1] - ny2 * spread]]), fill: "url(#" + bid + ")" });
    }
    // 照らされた道の先の光だまり
    for (var lp = 0; lp < n; lp++) {
      var lvv = lit(lp);
      if (!lvv || lp === fenced) continue;
      var le = signs[lp].end;
      var poolId = grad(p, "neutral", "radialGradient", "pool", { cx: "50%", cy: "50%", r: "50%" }, [[0, "pp-sv-c-beam", 0.9], [1, "pp-sv-c-beam", 0]]);
      p.add(bgroups[lp], "ellipse", { "class": "pp-sv-pool", cx: n1(le[0]), cy: n1(le[1]), rx: n1(lvv === 2 ? 120 : 80), ry: n1(lvv === 2 ? 34 : 22), fill: "url(#" + poolId + ")" });
    }
    var towerId = grad(p, "neutral", "linearGradient", "tower", { x1: "0", y1: "0", x2: "1", y2: "0" }, [[0, "pp-sv-c-surface", 1], [0.6, "pp-sv-c-kb", 1], [1, "pp-sv-c-k", 0.8]]);
    p.add(pg, "ellipse", { "class": "pp-sv-towershadow", cx: n1(lb[0]), cy: n1(lb[1]), rx: n1(TW0 * 1.4), ry: n1(TW0 * 0.45) });
    p.add(pg, "polygon", { "class": "pp-sv-tower pp-hb", points: ptsAttr([[lb[0] - TW0, lb[1]], [lb[0] + TW0, lb[1]], [lb[0] + TW1, lb[1] - TH], [lb[0] - TW1, lb[1] - TH]]), fill: "url(#" + towerId + ")" });
    for (var st = 1; st <= 2; st++) {
      var sy0 = lb[1] - TH * (st * 0.33), sy1 = sy0 - TH * 0.12;
      var w0 = lerp(TW0, TW1, st * 0.33), w1 = lerp(TW0, TW1, st * 0.33 + 0.12);
      p.add(pg, "polygon", { "class": "pp-sv-towerstripe", points: ptsAttr([[lb[0] - w0, sy0], [lb[0] + w0, sy0], [lb[0] + w1, sy1], [lb[0] - w1, sy1]]) });
    }
    p.add(pg, "rect", { "class": "pp-sv-towerdeck", x: n1(lb[0] - TW1 * 1.5), y: n1(lb[1] - TH - 3), width: n1(TW1 * 3), height: 5, rx: 2 });
    var lampGlow = grad(p, "neutral", "radialGradient", "lampglow", { cx: "50%", cy: "50%", r: "50%" }, [[0, "pp-sv-c-beam", 1], [1, "pp-sv-c-beam", 0]]);
    p.add(pg, "circle", { cx: n1(lamp[0]), cy: n1(lamp[1]), r: n1(TW1 * 3.2), fill: "url(#" + lampGlow + ")" });
    p.add(pg, "rect", { "class": "pp-sv-lamp", x: n1(lamp[0] - TW1 * 0.9), y: n1(lamp[1] - TW1 * 0.8), width: n1(TW1 * 1.8), height: n1(TW1 * 1.6), rx: 2 });
    p.add(pg, "polygon", { "class": "pp-sv-towerroof", points: ptsAttr([[lamp[0] - TW1 * 1.3, lamp[1] - TW1 * 0.8], [lamp[0] + TW1 * 1.3, lamp[1] - TW1 * 0.8], [lamp[0], lamp[1] - TW1 * 2.4]]) });
    p.avoid(lb[0] - TW0 - 6, lamp[1] - TW1 * 2.6, lb[0] + TW0 + 6, lb[1] + 6);
    // 道標（枝道の先）: 杭と、道の向きを指す板。板の大きさは文字から決める
    var colW = n === 2 ? 330 : 290;
    for (var si = 0; si < n; si++) {
      var c = cands[si], sg = signs[si];
      var sx = clamp(sg.end[0], colW / 2 + 22, 1000 - colW / 2 - 22);
      var bd = qfBoard(c.label, c.line, colW - 30);
      var bw = Math.min(colW, bd.w + 36), bh = bd.h;
      var by0 = Math.max(8, sg.end[1] - 46 - bh);
      var sgG = p.part("candidates/" + si, c.role, "pp-sv-signpost pp-hbo");
      var lvs = lit(si);
      var dimSign = (outcome === "supports_one" && si !== sup) || si === fenced;
      // 杭（板の下から道の先へ）
      p.add(sgG, "line", { "class": "pp-sv-signpole", x1: n1(sx), y1: n1(by0 + bh), x2: n1(sg.end[0]), y2: n1(sg.end[1] - 2) });
      p.add(sgG, "circle", { "class": "pp-sv-signfoot", cx: n1(sg.end[0]), cy: n1(sg.end[1] - 2), r: 4 });
      var dirL = sg.dir < -0.1, dirR = sg.dir > 0.1, tipW = 16;
      var x0 = sx - bw / 2, x1 = sx + bw / 2, y0 = by0, y1 = by0 + bh, ym = (y0 + y1) / 2;
      var shape = dirL ? [[x0 - tipW, ym], [x0, y0], [x1, y0], [x1, y1], [x0, y1]] : dirR ? [[x0, y0], [x1, y0], [x1 + tipW, ym], [x1, y1], [x0, y1]] : [[x0, y0 + 8], [sx, y0 - 6], [x1, y0 + 8], [x1, y1], [x0, y1]];
      p.add(sgG, "polygon", { "class": "pp-sv-signshadow", points: ptsAttr(shape), transform: "translate(3 4)" });
      p.add(sgG, "polygon", { "class": "pp-fkb pp-sk pp-sv-sign pp-hb" + (dimSign ? " pp-sv-signdim" : "") + (lvs === 2 ? " pp-sv-signlit" : "") + (outcome === "undecided" ? " pp-sv-signfog" : ""), points: ptsAttr(shape) });
      p.avoid(x0 - tipW, y0 - 6, x1 + tipW, y1 + 4);
      var lab = p.label(c.label, sx, y0 + 8, { key: "candidates/" + si, role: c.role, ay: "t", fs: QF_FS, w: colW - 30, cls: "pp-lbl-strong pp-lbl-in" + (dimSign ? " pp-sv-lbldim" : "") + (outcome === "undecided" ? " pp-sv-lblfog" : ""), sub: has(c.line) ? c.line : null, noBox: true });
      void lab;
    }
    // 観測事実（道の入口の台座の板）
    var fgp = p.part("fact", "neutral", "pp-sv-fact pp-hbo");
    var fw = 330;
    var fh = qfBoard(spec.fact_label, spec.fact_line, fw - 30).h + 4;
    var road0 = view(-HW * 1.05, -0.3, 0);
    var fx1 = road0[0] - 30, fx0 = Math.max(16, fx1 - fw), fy1 = h - 26, fy0 = fy1 - fh;
    p.add(fgp, "line", { "class": "pp-sv-factpost", x1: n1(fx0 + 34), y1: n1(fy1), x2: n1(fx0 + 34), y2: n1(h - 4) });
    p.add(fgp, "line", { "class": "pp-sv-factpost", x1: n1(fx1 - 34), y1: n1(fy1), x2: n1(fx1 - 34), y2: n1(h - 4) });
    p.add(fgp, "rect", { "class": "pp-sv-factside", x: n1(fx0 + 5), y: n1(fy0 + 5), width: n1(fx1 - fx0), height: n1(fh), rx: 6 });
    p.add(fgp, "rect", { "class": "pp-sv-factboard pp-hb", x: n1(fx0), y: n1(fy0), width: n1(fx1 - fx0), height: n1(fh), rx: 6 });
    p.avoid(fx0, fy0, fx1, h);
    p.label(spec.fact_label, (fx0 + fx1) / 2, fy0 + 10, { key: "fact", ay: "t", fs: QF_FS, w: fw - 30, cls: "pp-lbl-strong pp-lbl-in", sub: has(spec.fact_line) ? spec.fact_line : null, noBox: true });
    // 灯台の札
    // 光の筋と道標を避ける（光の中心線に沿って避ける箱を置く）。長い札は 2 行に折る幅で
    for (var ba2 = 0; ba2 < beamLines.length; ba2++) p.avoidPath(beamLines[ba2], 16);
    var plw = textUnits(spec.probe_label) > 20 ? Math.min(330, Math.ceil(textUnits(spec.probe_label) * 20 / 2) + 34) : 300;
    p.place(spec.probe_label, [
      [lb[0] + TW0 + 14, lb[1] - TH * 0.35, "l", "m"], [lb[0] + TW0 + 14, lb[1] + 6, "l", "t"], [lb[0] - TW0 - 14, lb[1] - TH * 0.35, "r", "m"], [lb[0], lb[1] + 14, "c", "t"],
      [lb[0] + TW0 + 14, lamp[1] + 10, "l", "m"], [lb[0] - TW0 - 14, lamp[1] + 10, "r", "m"]
    ], { key: "probe", fs: 20, w: plw, cls: "pp-lbl-strong pp-lbl-boxed", from: [lamp[0] + TW1, lamp[1]] });
    for (var qa = 0; qa < signs.length; qa++) setAnchor(p, "candidates/" + qa, signs[qa].end[0], signs[qa].end[1] - 4);
    setAnchor(p, "fact", fx1 - 14, fy0 + 4);
    setAnchor(p, "probe", lamp[0] - TW1 * 1.2, lamp[1] - TW1 * 0.9);
    return p.finish(plate);
  }

  PP.registerPicture("curved_space", renderCurvedSpace, { group: "space", wide: true });
  PP.registerPicture("expanding_grid", renderExpandingGrid, { group: "space", wide: true });
  PP.registerPicture("structure_web", renderStructureWeb, { group: "space", wide: true });
  PP.registerPicture("sightline_distortion", renderSightlineDistortion, { group: "space", wide: true });
  PP.registerPicture("point_tuples", renderPointTuples, { group: "space", wide: true });
  PP.registerPicture("nested_zoom", renderNestedZoom, { group: "space", wide: false });
  PP.registerPicture("sky_shells", renderSkyShells, { group: "space", wide: true });
  PP.registerPicture("clump_anatomy", renderClumpAnatomy, { group: "space", wide: true });
  PP.registerPicture("worldlines", renderWorldlines, { group: "space", wide: true });
  PP.registerPicture("mesh_scales", renderMeshScales, { group: "space", wide: false });
  PP.registerPicture("fluid_response", renderFluidResponse, { group: "space", wide: false });
  PP.registerPicture("structure_growth", renderStructureGrowth, { group: "space", wide: true });
  PP.registerPicture("field_map", renderFieldMap, { group: "space", wide: false });
  PP.registerPicture("question_fork", renderQuestionFork, { group: "space", wide: true });
  void svgEl; void textUnits;
})(typeof window !== "undefined" ? window : this);
