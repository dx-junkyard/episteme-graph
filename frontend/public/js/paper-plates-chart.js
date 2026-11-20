/*
 * paper-plates-chart.js — 論文の図解の絵の型（量の模式図 12 種）。共有レンダラ paper-plates.js の登録口
 * window.PaperPlates.registerPicture(type, fn, {group: "chart", wide}) に描画関数を足す（設計書 §19・§20）。ES5。
 *
 * 型: scene / peaks / plane_regions / elimination / scatter_pair / dist_shape / curve_window / fraction_bars /
 * inflow / rescaled_ruler / mix_separate / scale_layers。読み込み順は 核 → chart → space → matter。
 *
 * 守ること（paper-plates.js と同じ）:
 *   - 文字は SVG に描かず、newPic のラベル（HTML・textContent・KaTeX）に置く。
 *   - 色は役割（target / nuisance / observable / neutral）にだけ結び付ける。
 *   - 部品のキー（data-pp-key）は backend の targets.enumerate_targets と同じ文字列。
 *   - 乱数は種つき rng だけ（同じ仕様からは同じ絵）。軸に数値の目盛りを描かない。
 */
(function (root) {
  "use strict";
  var PP = root.PaperPlates;
  if (!PP || !PP.registerPicture || !PP.pic) return;

  var K = PP.pic;
  var newPic = K.newPic, el = K.el, rich = K.rich, keyed = K.keyed, need = K.need;
  var roleClass = K.roleClass, roleOf = K.roleOf, rng = K.rng, pathD = K.pathD, textUnits = K.textUnits;
  var wrapLines = K.wrapLines, arr = K.arr, str = K.str, isObj = K.isObj, n1 = K.n1;
  var ANCHOR_ATTR = K.ANCHOR_ATTR, PIC_SEED = K.PIC_SEED;

  // ---- 1. scene: 何を観測し、何を数にするか ---------------------------------

  var SCENE_ICONS = ["instrument", "sample", "map", "histogram", "number", "model", "simulation", "question",
    "cluster", "curve", "table", "balance"];

  // 100×100 の線画のアイコン。意味が一目で分かる形にする（何にでも見える抽象形を避ける）。
  function drawIcon(p, g, icon) {
    var a = function (tag, attrs) { return p.add(g, tag, attrs); };
    var L = "pp-ico", F = "pp-ico pp-ico-fill", D = "pp-ico-dot";
    var i;
    if (icon === "instrument") {
      // 三脚に載った望遠鏡と星
      a("polygon", { "class": F, points: "16,58 70,28 79,45 25,75" });
      a("ellipse", { "class": F, cx: 75, cy: 36, rx: 6, ry: 11, transform: "rotate(-29 75 36)" });
      a("line", { "class": L, x1: 26, y1: 72, x2: 21, y2: 80 });
      a("line", { "class": L, x1: 46, y1: 62, x2: 30, y2: 96 });
      a("line", { "class": L, x1: 46, y1: 62, x2: 62, y2: 96 });
      a("line", { "class": L, x1: 46, y1: 62, x2: 46, y2: 96 });
      a("circle", { "class": D, cx: 88, cy: 12, r: 2.6 });
      a("circle", { "class": D, cx: 94, cy: 26, r: 1.8 });
      a("circle", { "class": D, cx: 80, cy: 8, r: 1.6 });
    } else if (icon === "sample") {
      // 調べる対象の集まり: 枠（調べる範囲）の中に散らばる大小の粒
      a("rect", { "class": F, x: 8, y: 12, width: 84, height: 76, rx: 8 });
      a("rect", { "class": "pp-ico-box", x: 8, y: 12, width: 84, height: 76, rx: 8 });
      var sr = rng(PIC_SEED + 45);
      for (i = 0; i < 26; i++) {
        var big = i % 6 === 0;
        a("circle", { "class": D, cx: n1(16 + sr() * 68), cy: n1(20 + sr() * 60), r: big ? 4.6 : 2.6 });
      }
    } else if (icon === "map") {
      // 折りたたんだ地図: 格子・道・目印のピン（点の塊に見えないよう、点は使わない）
      a("polygon", { "class": F, points: "8,22 36,12 64,22 92,12 92,80 64,90 36,80 8,90" });
      a("line", { "class": L, x1: 36, y1: 12, x2: 36, y2: 80 });
      a("line", { "class": L, x1: 64, y1: 22, x2: 64, y2: 90 });
      a("path", { "class": "pp-ico-web", d: "M12 60 Q30 46 46 56 T88 40" });
      a("path", { "class": "pp-ico-web", d: "M20 30 L28 84" });
      a("path", { "class": L + " pp-ico-pin", d: "M68 64 C61 54 56 46 56 38 A12 12 0 0 1 80 38 C80 46 75 54 68 64 Z" });
      a("circle", { "class": "pp-ico-pin-dot", cx: 68, cy: 38, r: 4.2 });
    } else if (icon === "histogram") {
      var hb = [22, 44, 66, 54, 32, 16];
      for (var b = 0; b < hb.length; b++) a("rect", { "class": F, x: 20 + b * 12, y: 84 - hb[b], width: 10, height: hb[b] });
      a("polyline", { "class": L, points: "14,10 14,84 92,84" });
    } else if (icon === "number") {
      a("path", { "class": F, d: "M14 66 A36 36 0 0 1 86 66 Z" });
      a("path", { "class": L, d: "M14 66 A36 36 0 0 1 86 66" });
      for (var t = 0; t <= 6; t++) {
        var an = Math.PI + t * Math.PI / 6;
        a("line", { "class": L, x1: n1(50 + Math.cos(an) * 30), y1: n1(66 + Math.sin(an) * 30), x2: n1(50 + Math.cos(an) * 36), y2: n1(66 + Math.sin(an) * 36) });
      }
      a("line", { "class": L + " pp-ico-strong", x1: 50, y1: 66, x2: 70, y2: 42 });
      a("circle", { "class": D, cx: 50, cy: 66, r: 4.5 });
      a("rect", { "class": F, x: 30, y: 76, width: 40, height: 16, rx: 3 });
      a("line", { "class": L, x1: 37, y1: 84, x2: 47, y2: 84 });
      a("line", { "class": L, x1: 53, y1: 84, x2: 63, y2: 84 });
    } else if (icon === "model") {
      // 式・しくみ: 入力 → 箱 → 出力（箱の中に「f」の札）
      a("rect", { "class": F, x: 30, y: 28, width: 40, height: 44, rx: 6 });
      p.add(g, "text", { "class": "pp-ico-glyph", x: 50, y: 61, "text-anchor": "middle" }).textContent = "f";
      a("line", { "class": L, x1: 4, y1: 50, x2: 22, y2: 50 });
      a("polygon", { "class": "pp-ico-head", points: "28,50 19,44 19,56" });
      a("line", { "class": L, x1: 72, y1: 50, x2: 88, y2: 50 });
      a("polygon", { "class": "pp-ico-head", points: "96,50 87,44 87,56" });
      a("circle", { "class": D, cx: 6, cy: 40, r: 3 });
      a("circle", { "class": D, cx: 12, cy: 62, r: 3 });
    } else if (icon === "simulation") {
      // 計算機の画面の中の箱と粒
      a("rect", { "class": F, x: 6, y: 10, width: 88, height: 64, rx: 6 });
      a("line", { "class": L, x1: 50, y1: 74, x2: 50, y2: 86 });
      a("line", { "class": L, x1: 30, y1: 90, x2: 70, y2: 90 });
      a("rect", { "class": "pp-ico-box", x: 20, y: 20, width: 60, height: 44 });
      var rr = rng(PIC_SEED + 21);
      for (i = 0; i < 22; i++) a("circle", { "class": D, cx: n1(25 + rr() * 50), cy: n1(25 + rr() * 34), r: i % 5 === 0 ? 2.8 : 1.9 });
    } else if (icon === "cluster") {
      // 集まり・塊: 中心ほど密な点の丸い塊
      var cr = rng(PIC_SEED + 33);
      a("circle", { "class": "pp-ico-halo", cx: 50, cy: 50, r: 44 });
      for (i = 0; i < 40; i++) {
        var ra = Math.pow(cr(), 1.5) * 40, th = cr() * Math.PI * 2;
        a("circle", { "class": D, cx: n1(50 + Math.cos(th) * ra), cy: n1(50 + Math.sin(th) * ra), r: 3.6 });
      }
    } else if (icon === "curve") {
      // 曲線・関係: 軸と曲線
      a("polyline", { "class": L, points: "14,10 14,86 92,86" });
      a("path", { "class": L + " pp-ico-strong", d: "M18 78 C36 74 42 30 58 28 C70 26 76 52 90 56" });
      a("circle", { "class": D, cx: 58, cy: 28, r: 4.5 });
    } else if (icon === "table") {
      // 数の表: 見出しの行と格子
      a("rect", { "class": F, x: 10, y: 16, width: 80, height: 68, rx: 4 });
      a("rect", { "class": "pp-ico-head", x: 10, y: 16, width: 80, height: 15, rx: 4 });
      for (i = 1; i < 4; i++) a("line", { "class": "pp-ico-grid", x1: 10, y1: 31 + i * 13.3, x2: 90, y2: 31 + i * 13.3 });
      for (i = 1; i < 3; i++) a("line", { "class": "pp-ico-grid", x1: 10 + i * 26.7, y1: 31, x2: 10 + i * 26.7, y2: 84 });
      for (i = 0; i < 4; i++) {
        for (var c = 0; c < 3; c++) a("line", { "class": "pp-ico-cell", x1: 16 + c * 26.7, y1: 38.5 + i * 13.3, x2: 28 + c * 26.7 - (i + c) % 3 * 2, y2: 38.5 + i * 13.3 });
      }
    } else if (icon === "balance") {
      // 比べる: 天秤
      a("line", { "class": L, x1: 50, y1: 18, x2: 50, y2: 86 });
      a("line", { "class": L, x1: 30, y1: 88, x2: 70, y2: 88 });
      a("line", { "class": L + " pp-ico-strong", x1: 14, y1: 30, x2: 86, y2: 22 });
      a("circle", { "class": D, cx: 50, cy: 18, r: 4 });
      a("line", { "class": L, x1: 14, y1: 30, x2: 6, y2: 56 });
      a("line", { "class": L, x1: 14, y1: 30, x2: 24, y2: 56 });
      a("path", { "class": F, d: "M2 56 L28 56 Q15 68 2 56 Z" });
      a("line", { "class": L, x1: 86, y1: 22, x2: 76, y2: 48 });
      a("line", { "class": L, x1: 86, y1: 22, x2: 96, y2: 48 });
      a("path", { "class": F, d: "M72 48 L100 48 Q86 60 72 48 Z" });
    } else {
      a("circle", { "class": F, cx: 50, cy: 50, r: 38 });
      a("path", { "class": L + " pp-ico-strong", d: "M36 38 Q36 22 50 22 Q64 22 64 36 Q64 46 52 52 L52 62" });
      a("circle", { "class": D, cx: 52, cy: 76, r: 4.5 });
    }
  }

  function renderScene(spec, plate) {
    var items = arr(spec.items);
    need(items.length >= 1);
    var n = items.length;
    var cw = 940 / n;
    var r = Math.min(74, cw * 0.34);
    var cy = 14 + r;
    // 高さはラベル（題 + 補足の 1 行）の折り返しの見積もりから決める（下が切れない）。
    var p0 = newPic(100, "scene");
    var maxLab = 0;
    for (var k = 0; k < n; k++) {
      var it0 = isObj(items[k]) ? items[k] : {};
      var eh = p0.estimate(it0.label, 22, cw - 14).h;
      if (it0.line) eh += p0.estimate(it0.line, 22 * 0.76, cw - 14).h + 4;
      maxLab = Math.max(maxLab, eh);
    }
    var h = Math.ceil(cy + r + 12 + maxLab + 14);
    var p = newPic(h, "scene");
    for (var i = 0; i < n; i++) {
      var it = items[i];
      need(isObj(it));
      var cx = 30 + cw * (i + 0.5);
      var key = "items/" + i;
      var g = p.part(key, "neutral", "pp-scene-item pp-hbo");
      p.add(g, "circle", { "class": "pp-scene-frame pp-hb", cx: n1(cx), cy: n1(cy), r: n1(r) });
      var icon = SCENE_ICONS.indexOf(it.icon) >= 0 ? it.icon : "question";
      var s = r * 1.2 / 100;
      var ig = p.add(g, "g", { transform: "translate(" + n1(cx - 50 * s) + " " + n1(cy - 50 * s) + ") scale(" + s.toFixed(3) + ")" });
      drawIcon(p, ig, icon);
      if (i < n - 1) {
        var ax1 = cx + r + 8, ax2 = 30 + cw * (i + 1.5) - r - 8;
        var ga = p.add(p.svg, "g", { "class": "pp-scene-arrow" });
        if (ax2 - ax1 > 14) p.arrow(ga, ax1, cy, ax2, cy, { w: 4, head: 15, cls: "pp-flow", headCls: "pp-flow-head" });
      }
      p.label(it.label, cx, cy + r + 12, { key: key, ay: "t", fs: 22, w: cw - 14, cls: "pp-lbl-strong", sub: it.line });
    }
    return p.finish(plate);
  }

  // ---- 2. peaks: 山の位置・幅・高さ・面積 -------------------------------------

  var PEAK_X = { left: 285, center: 500, right: 715 };
  var PEAK_SIGMA = { narrow: 32, medium: 56, wide: 92 };
  var PEAK_H = { low: 105, medium: 170, high: 235 };

  // relation → [中心のずれ（medium の σ を単位に）, 幅の倍率, 高さの倍率]。基準の山（baseline）との関係を
  // 絵の位置と幅に写す（言葉と絵を同じ欄から作る）。
  var PEAK_REL = {
    baseline: [0, 1, 1], agrees: [0, 0.96, 1.03],
    shifted_higher: [2.6, 1, 1], shifted_lower: [-2.6, 1, 1],
    narrower: [0, 0.45, 1.55], slightly_narrower: [0, 0.85, 1.12], wider: [0, 1.5, 0.72]
  };
  var PEAK_WIDTH_RELS = { agrees: 1, narrower: 1, slightly_narrower: 1, wider: 1 };
  function relOf(q) {
    var r = isObj(q) ? str(q.relation) : "";
    return Object.prototype.hasOwnProperty.call(PEAK_REL, r) ? r : "";
  }
  function peakRelations(peaks) {
    var out = { mode: false, baseline: -1, widthRows: [], sameIndex: {} };
    var seen = {}, widthCmp = false;
    for (var i = 0; i < peaks.length; i++) {
      var r = relOf(peaks[i]);
      if (!r) continue;
      out.mode = true;
      if (r === "baseline" && out.baseline < 0) out.baseline = i;
      if (PEAK_WIDTH_RELS[r]) widthCmp = true;
      out.sameIndex[i] = seen[r] || 0;
      seen[r] = (seen[r] || 0) + 1;
    }
    if (widthCmp) {
      // 基準の棒を先頭に、続いて幅を比べる山。
      if (out.baseline >= 0) out.widthRows.push(out.baseline);
      for (var j = 0; j < peaks.length; j++) {
        var rj = relOf(peaks[j]);
        if (j !== out.baseline && (PEAK_WIDTH_RELS[rj] || rj === "baseline")) out.widthRows.push(j);
      }
    }
    return out;
  }

  function renderPeaks(spec, plate) {
    var peaks = arr(spec.peaks);
    need(peaks.length >= 1);
    var bars = !!spec.area_bars;
    var refLabel = str(spec.reference_label).replace(/^\s+|\s+$/g, "");
    var y0 = refLabel ? 330 : 300;
    var X0 = 50, X1 = 950;
    // relation（基準の山との関係）が 1 つでもあれば、位置と幅は relation から決める（絵と言葉を同じ欄から作る）。
    var rel = peakRelations(peaks);
    var relMode = rel.mode;
    // 幅を比べる関係があれば、山の下に幅の棒（両矢印）を山ごとに並べる段を足す。
    var widthRows = relMode ? rel.widthRows.length : 0;
    var wbH = widthRows ? 22 + widthRows * 26 : 0;
    // 面積の棒の段: 名前の列の幅を名前の長さから決め、棒はその右から（名前と棒が重ならない）。
    var p0 = newPic(100, "peaks");
    var nameW = 0, rowHs = [];
    for (var r0 = 0; r0 < peaks.length; r0++) {
      var nm = isObj(peaks[r0]) ? peaks[r0].label : "";
      nameW = Math.max(nameW, Math.min(330, textUnits(nm) * 17 + 10));
    }
    for (var r1 = 0; r1 < peaks.length; r1++) {
      var nm1 = isObj(peaks[r1]) ? peaks[r1].label : "";
      rowHs.push(Math.max(40, p0.estimate(nm1, 17, nameW).h + 10));
    }
    var barsH = 0;
    for (var r2 = 0; r2 < rowHs.length; r2++) barsH += rowHs[r2];
    var by = y0 + 86 + wbH;
    var h = bars ? by + barsH + 14 : y0 + 66 + wbH;
    var p = newPic(h, "peaks");
    // 同じ位置の山は少しずらさない（重なりこそが比べたいこと）。描く順は広い山から。
    var order = [];
    for (var i = 0; i < peaks.length; i++) { need(isObj(peaks[i])); order.push(i); }
    var baseX = refLabel ? (PEAK_X[spec.reference_position] || PEAK_X.center) : PEAK_X.center;
    var sig = function (q) {
      var r = relOf(q);
      if (relMode && r) return PEAK_SIGMA.medium * PEAK_REL[r][1];
      return PEAK_SIGMA[q.width] || PEAK_SIGMA.medium;
    };
    var hgt = function (q) {
      var r = relOf(q);
      if (relMode && r) return Math.min(270, PEAK_H.medium * PEAK_REL[r][2]);
      return PEAK_H[q.height] || PEAK_H.medium;
    };
    order.sort(function (a, b) { return sig(peaks[b]) - sig(peaks[a]) || a - b; });
    // 位置・幅・高さがすべて同じ山（dup > 0）は、破線の輪郭にしてごくわずかにずらし、2 本の線が見えるようにする。
    // 同じ位置の山どうし（samePos）は、ラベルを左右に振り分ける。
    var dup = [], samePos = [];
    for (var d0 = 0; d0 < peaks.length; d0++) {
      var nd = 0, np = 0;
      for (var d1 = 0; d1 < d0; d1++) {
        var A = peaks[d0], B = peaks[d1];
        var posA = PEAK_X[A.position] ? A.position : "center", posB = PEAK_X[B.position] ? B.position : "center";
        if (posA !== posB) continue;
        np++;
        if (sig(A) === sig(B) && hgt(A) === hgt(B)) nd++;
      }
      dup.push(nd);
      samePos.push(np);
    }
    var posCount = {};
    for (var d2 = 0; d2 < peaks.length; d2++) {
      var pk = PEAK_X[peaks[d2].position] ? peaks[d2].position : "center";
      posCount[pk] = (posCount[pk] || 0) + 1;
    }
    var geo = [];
    for (var o = 0; o < order.length; o++) {
      var idx = order[o];
      var q = peaks[idx];
      var mu = PEAK_X[q.position] || PEAK_X.center;
      var sg = sig(q), H = hgt(q);
      var rq = relMode ? relOf(q) : "";
      if (rq) {
        mu = Math.max(X0 + 120, Math.min(X1 - 120, baseX + PEAK_REL[rq][0] * PEAK_SIGMA.medium));
        // 同じ関係の山が複数あるときは、幅をわずかに変えて 2 つあると分かるようにする。
        var same = rel.sameIndex[idx] || 0;
        if (same) { sg *= 1 + 0.08 * same; H *= 1 - 0.06 * same; }
      } else if (dup[idx] > 0) mu += (dup[idx] % 2 ? 1 : -1) * Math.ceil(dup[idx] / 2) * Math.max(6, sg * 0.16);
      var pts = [];
      for (var t = -4.2; t <= 4.2001; t += 0.1) {
        var x = mu + t * sg;
        if (x < X0 || x > X1) continue;
        pts.push([x, y0 - H * Math.exp(-t * t / 2)]);
      }
      var g = p.part("peaks/" + idx, q.role, "pp-peak" + (!rq && dup[idx] > 0 ? " pp-peak-dup" : "") + (rq === "baseline" ? " pp-peak-base" : "") + (rq ? " pp-peak-rel" : ""));
      // 部品の代表点（重ねる札のピンはここに刺す）: 山の頂点。
      g.setAttribute(ANCHOR_ATTR, n1(mu) + "," + n1(y0 - H));
      p.add(g, "path", { "class": "pp-area", d: pathD([[pts[0][0], y0]].concat(pts).concat([[pts[pts.length - 1][0], y0]]), true) });
      p.add(g, "path", { "class": "pp-sk pp-nofill pp-curve" + (!rq && dup[idx] > 0 ? " pp-curve-dup" : "") + (rq === "baseline" ? " pp-curve-base" : ""), d: pathD(pts) });
      var hw = sg * 1.1774;
      // relation の図では幅は山の下の棒で比べる（山の中の両矢印は重なって読めないので描かない）。
      if (!relMode) p.arrow(g, mu - hw, y0 - H / 2, mu + hw, y0 - H / 2, { w: 2, head: 9, both: true });
      p.avoidPath(pts, 6);
      geo[idx] = { mu: mu, sg: sg, H: H, g: g, rel: rq };
    }
    if (relMode) {
      // ずれ: 基準の中心から、ずれた山の中心へ矢印（頂上の少し上の高さ）。
      var baseIdx = rel.baseline;
      var bTop = baseIdx >= 0 ? y0 - geo[baseIdx].H : y0 - PEAK_H.medium;
      for (var sh = 0; sh < peaks.length; sh++) {
        var gs = geo[sh];
        if (gs.rel !== "shifted_higher" && gs.rel !== "shifted_lower") continue;
        var ay = Math.min(bTop, y0 - gs.H) - 22;
        p.add(gs.g, "line", { "class": "pp-sk pp-shift-guide", x1: n1(baseX), y1: n1(ay - 10), x2: n1(baseX), y2: n1(ay + 10) });
        p.arrow(gs.g, baseX, ay, gs.mu, ay, { w: 4, head: 16, cls: "pp-sk pp-shift-arrow", headCls: "pp-fk" });
        p.avoid(Math.min(baseX, gs.mu) - 4, ay - 14, Math.max(baseX, gs.mu) + 4, ay + 14);
      }
      // 幅: 山ごとに、その山の幅（半値の幅）を示す両矢印の棒を軸の下に段で並べる（長さの差がそのまま見える）。
      for (var wr = 0; wr < rel.widthRows.length; wr++) {
        var wi = rel.widthRows[wr], gw = geo[wi];
        var yw = y0 + 40 + wr * 26;
        var hw2 = gw.sg * 1.1774;
        var wg = p.add(gw.g, "g", { "class": "pp-widthbar" });
        p.add(wg, "line", { "class": "pp-sk pp-widthbar-tick", x1: n1(gw.mu - hw2), y1: n1(yw - 8), x2: n1(gw.mu - hw2), y2: n1(yw + 8) });
        p.add(wg, "line", { "class": "pp-sk pp-widthbar-tick", x1: n1(gw.mu + hw2), y1: n1(yw - 8), x2: n1(gw.mu + hw2), y2: n1(yw + 8) });
        p.arrow(wg, gw.mu - hw2, yw, gw.mu + hw2, yw, { w: 4, head: 11, both: true, cls: "pp-sk pp-widthbar-line", headCls: "pp-fk" });
        p.avoid(gw.mu - hw2 - 4, yw - 10, gw.mu + hw2 + 4, yw + 10);
      }
    }
    // 基準の値（入力した値など）: 目立つ実線の縦線と、上の札。
    if (refLabel) {
      var rx = PEAK_X[spec.reference_position] || PEAK_X.center;
      var rg = p.part("reference", "neutral", "pp-peak-ref");
      rg.setAttribute(ANCHOR_ATTR, n1(rx) + "," + n1((y0 + 44) / 2));
      p.add(rg, "line", { "class": "pp-ref-mark", x1: rx, y1: y0 + 6, x2: rx, y2: 44 });
      p.add(rg, "circle", { "class": "pp-ref-dot", cx: rx, cy: y0, r: 6 });
      p.avoid(rx - 6, 40, rx + 6, y0);
      p.place(refLabel, [[rx, 6, "c", "t"], [rx + 10, 6, "l", "t"], [rx - 10, 6, "r", "t"]], { key: "reference", fs: 18, w: 300, cls: "pp-lbl-strong pp-lbl-tag" });
    }
    p.axis(X0, y0, X1, y0);
    p.label(spec.axis_label, X1, y0 + 12, { ax: "r", ay: "t", fs: 17, w: relMode && widthRows ? 300 : 520, cls: "pp-lbl-axis" });
    for (var j = 0; j < peaks.length; j++) {
      var gm = geo[j];
      var top = y0 - gm.H;
      var sideR = [gm.mu + gm.sg * 0.9 + 12, top + gm.H * 0.25, "l", "m"];
      var sideL = [gm.mu - gm.sg * 0.9 - 12, top + gm.H * 0.25, "r", "m"];
      // 同じ位置に山が重なるときは、ラベルを左右に振り分ける（真上は 1 つ目だけ）。
      var shared = posCount[PEAK_X[peaks[j].position] ? peaks[j].position : "center"] > 1;
      var goRight = samePos[j] % 2 === 1;
      if (relMode) {
        // relation の図: 中心が同じ山どうし（絵の上で重なる山）でラベルを振り分ける。
        var nSame = 0, before = 0;
        for (var js = 0; js < peaks.length; js++) {
          if (Math.abs(geo[js].mu - gm.mu) < 30) { nSame++; if (js < j) before++; }
        }
        shared = nSame > 1;
        goRight = before % 2 === 1;
      }
      var firstCands = !shared ? [[gm.mu, top - 14, "c", "b"], sideR, sideL]
        : (goRight ? [sideR, sideL] : [sideL, sideR]);
      // 線の上の点（ラベルが自分の線を指す）: 振り分けた側の山の肩。
      var shoulder = function (dir) { return [gm.mu + dir * gm.sg * 0.85, y0 - gm.H * Math.exp(-0.36)]; };
      var fromPt = !shared ? [gm.mu, top] : shoulder(goRight ? 1 : -1);
      p.place(peaks[j].label, firstCands.concat([
        [gm.mu + gm.sg * 1.6 + 12, y0 - gm.H * 0.12, "l", "b"],
        [gm.mu - gm.sg * 1.6 - 12, y0 - gm.H * 0.12, "r", "b"],
        [gm.mu + 120, top - 30, "l", "b"],
        [gm.mu - 120, top - 30, "r", "b"],
        [gm.mu, top - 54, "c", "b"]
      ]), { key: "peaks/" + j, role: peaks[j].role, fs: 20, w: 380, cls: "pp-lbl-strong", from: fromPt, leader: shared });
    }
    if (bars) {
      var areas = [], maxA = 0;
      for (var a = 0; a < peaks.length; a++) {
        areas.push(geo[a].sg * geo[a].H);
        maxA = Math.max(maxA, areas[a]);
      }
      var ga = p.part("areas", "neutral", "pp-areas");
      var bx0 = X0 + nameW + 18;
      var maxLen = X1 - bx0 - 10;
      if (spec.area_label) p.label(spec.area_label, X0, by - 14, { key: "areas", ax: "l", ay: "b", fs: 18, w: 600, cls: "pp-lbl-heading" });
      var yy = by;
      p.add(ga, "line", { "class": "pp-baseline", x1: bx0, y1: by - 4, x2: bx0, y2: by + barsH - 6 });
      for (var b = 0; b < peaks.length; b++) {
        var len = maxA > 0 ? maxLen * areas[b] / maxA : 0;
        var row = p.add(ga, "g", { "class": roleClass(peaks[b].role) });
        var cyRow = yy + rowHs[b] / 2 - 4;
        p.add(row, "rect", { "class": "pp-fk pp-bar", x: n1(bx0), y: n1(cyRow - 13), width: n1(Math.max(4, len)), height: 26, rx: 4 });
        p.label(peaks[b].label, bx0 - 12, cyRow, { key: "areas", role: peaks[b].role, ax: "r", ay: "m", fs: 17, w: nameW, cls: "pp-lbl-in" });
        yy += rowHs[b];
      }
    }
    return p.finish(plate);
  }

  // ---- 3. plane_regions: 2 量の平面の領域 -------------------------------------

  var PLANE_PLACE = {
    center: [0, 0], upper_right: [1, -1], lower_right: [1, 1], upper_left: [-1, -1], lower_left: [-1, 1]
  };
  var PLANE_SIZE = { small: [95, 50], medium: [150, 78], large: [215, 108] };
  var BAND_HALF = { small: 22, medium: 34, large: 50 };
  var PLANE_TILT = { up: -28, down: 28, flat: 0 };

  // relation → [ずらすか, 大きさの倍率]。基準の領域（baseline）との関係を絵に写す。
  var PLANE_REL = {
    baseline: [0, 1], agrees: [0, 0.96], shifted: [1, 1], smaller: [0, 0.55], slightly_smaller: [0, 0.86], larger: [0, 1.4]
  };
  function planeRelOf(r) {
    var v = isObj(r) ? str(r.relation) : "";
    return Object.prototype.hasOwnProperty.call(PLANE_REL, v) ? v : "";
  }

  function renderPlaneRegions(spec, plate) {
    var regions = arr(spec.regions);
    need(regions.length >= 1);
    // 大きさを比べる relation があれば、軸の下に領域ごとの幅の棒（両矢印）を並べる段を足す。
    var sizeRows = [];
    for (var sr0 = 0; sr0 < regions.length; sr0++) {
      var rv0 = planeRelOf(regions[sr0]);
      // 帯（band）は太さの違いが絵でそのまま見えるので、横の棒は出さない。
      if (isObj(regions[sr0]) && regions[sr0].kind === "band") continue;
      if (rv0 === "baseline" || rv0 === "agrees" || rv0 === "smaller" || rv0 === "slightly_smaller" || rv0 === "larger") sizeRows.push(sr0);
    }
    var cmpSize = false;
    for (var sr1 = 0; sr1 < sizeRows.length; sr1++) if (planeRelOf(regions[sizeRows[sr1]]) !== "baseline") cmpSize = true;
    if (!cmpSize) sizeRows = [];
    var h = 520 + (sizeRows.length ? 30 + sizeRows.length * 26 : 0);
    var p = newPic(h, "plane_regions");
    var X0 = 120, X1 = 920, Y0 = 46, Y1 = 462;
    var cx0 = (X0 + X1) / 2, cy0 = (Y0 + Y1) / 2;
    var clipId = p.uid("plane");
    var cp = p.add(p.defs, "clipPath", { id: clipId });
    p.add(cp, "rect", { x: X0 + 2, y: Y0, width: X1 - X0, height: Y1 - Y0 - 2 });
    var hatchId = p.uid("hatch");
    var pat = p.add(p.defs, "pattern", { id: hatchId, width: 9, height: 9, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
    p.add(pat, "line", { "class": "pp-hatch", x1: 0, y1: 0, x2: 0, y2: 9 });
    var geo = [];
    var field = p.add(p.svg, "g", { "clip-path": "url(#" + clipId + ")" });
    // relation（基準の領域との関係）が 1 つでもあれば、中心と大きさは relation から決める。
    var relMode = false, baseR = null, relSeen = {};
    for (var r0 = 0; r0 < regions.length; r0++) {
      var rr0 = planeRelOf(regions[r0]);
      if (rr0) relMode = true;
      if (rr0 === "baseline" && !baseR) baseR = regions[r0];
    }
    var baseTilt = baseR && PLANE_TILT[baseR.tilt] != null ? PLANE_TILT[baseR.tilt] : null;
    var baseKind = baseR ? baseR.kind : "";
    var shifts = [];
    for (var i = 0; i < regions.length; i++) {
      var rg = regions[i];
      need(isObj(rg));
      var pl = PLANE_PLACE[rg.place] || PLANE_PLACE.center;
      var cx = cx0 + pl[0] * 175, cy = cy0 + pl[1] * 100;
      var ang = PLANE_TILT[rg.tilt] != null ? PLANE_TILT[rg.tilt] : 0;
      var band = rg.kind === "band";
      var sz = PLANE_SIZE[rg.size] || PLANE_SIZE.medium;
      var rx = band ? 700 : sz[0], ry = band ? (BAND_HALF[rg.size] || BAND_HALF.medium) : sz[1];
      var rrel = relMode ? planeRelOf(rg) : "";
      if (rrel) {
        // 基準: 平面の中央・基準の領域の傾き（無ければ自分の傾き）・中くらいの大きさ。
        var bpl = baseR ? (PLANE_PLACE[baseR.place] || PLANE_PLACE.center) : PLANE_PLACE.center;
        cx = cx0 + bpl[0] * 120; cy = cy0 + bpl[1] * 70;
        if (baseTilt != null) ang = baseTilt;
        if (baseKind) band = baseKind === "band";
        var bsz = PLANE_SIZE.medium;
        rx = band ? 700 : bsz[0]; ry = band ? BAND_HALF.medium : bsz[1];
        var k = PLANE_REL[rrel];
        var nth = relSeen[rrel] || 0;
        relSeen[rrel] = nth + 1;
        var scl = k[1] * (1 - 0.07 * nth);
        if (!band) rx *= scl;
        ry *= scl;
        if (k[0]) {
          var ca = Math.cos(ang * Math.PI / 180), sa = Math.sin(ang * Math.PI / 180);
          var dxs = (band ? 0 : PLANE_SIZE.medium[0] * 0.95), dys = (band ? BAND_HALF.medium * 2.3 : PLANE_SIZE.medium[1] * -0.55);
          var bcx = cx, bcy = cy;
          cx += dxs * ca - dys * sa; cy += dxs * sa + dys * ca;
          shifts.push([bcx, bcy, cx, cy, i]);
        }
      }
      // 種類・傾き・位置・大きさが前の領域と同じなら（完全に重なって 2 つあることが見えない）、peaks の重なりと
      // 同じ扱いにする: 少し内側の点線の輪郭にずらして描く（ラベルは配置が別々の側へ引き出す）。
      var dupN = 0;
      for (var dq = 0; !relMode && dq < i; dq++) {
        var pr = regions[dq];
        if (isObj(pr) && pr.kind === rg.kind && pr.tilt === rg.tilt && pr.place === rg.place && pr.size === rg.size) dupN += 1;
      }
      if (dupN > 0) {
        var shrink = Math.pow(0.82, dupN);
        if (band) ry *= shrink; else { rx *= shrink; ry *= shrink; }
        cx += 8 * dupN; cy -= 6 * dupN;
      }
      var g = p.part("regions/" + i, rg.role, "pp-region" + ((rrel ? rrel === "baseline" : rg.style === "dashed") || dupN > 0 ? " pp-dashed" : "") + (dupN > 0 ? " pp-region-dup" : "") + (rrel === "baseline" ? " pp-region-base" : ""), field);
      g.setAttribute(ANCHOR_ATTR, n1(cx) + "," + n1(cy));
      var attrs = band
        ? { x: n1(cx - rx), y: n1(cy - ry), width: rx * 2, height: ry * 2 }
        : { cx: n1(cx), cy: n1(cy), rx: rx, ry: ry };
      attrs["class"] = "pp-region-shape";
      attrs.transform = "rotate(" + ang + " " + n1(cx) + " " + n1(cy) + ")";
      var shape = p.add(g, band ? "rect" : "ellipse", attrs);
      geo.push({ cx: cx, cy: cy, rx: rx, ry: ry, ang: ang * Math.PI / 180, band: band, g: g, attrs: attrs, tag: band ? "rect" : "ellipse", shape: shape });
    }
    function inside(gm, x, y) {
      var dx = x - gm.cx, dy = y - gm.cy;
      var c = Math.cos(-gm.ang), s = Math.sin(-gm.ang);
      var u = dx * c - dy * s, v = dx * s + dy * c;
      if (gm.band) return Math.abs(v) <= gm.ry && Math.abs(u) <= gm.rx;
      return (u * u) / (gm.rx * gm.rx) + (v * v) / (gm.ry * gm.ry) <= 1;
    }
    // 重なり: 2 つ以上の領域が許す所に斜線をかける（最初の 2 領域の積を clip で描く）。
    var ovKey = spec.overlap_label ? "overlap" : "";
    var sx = 0, sy = 0, sn = 0;
    if (geo.length >= 2) {
      for (var gx = X0 + 6; gx < X1; gx += 8) {
        for (var gy = Y0 + 6; gy < Y1; gy += 8) {
          // 斜線を掛けるのと同じ「最初の 2 領域の重なり」の重心に引き出し線を当てる。
          if (inside(geo[0], gx, gy) && inside(geo[1], gx, gy)) { sx += gx; sy += gy; sn++; }
        }
      }
      var ocp = p.add(p.defs, "clipPath", { id: p.uid("ov") });
      var a0 = geo[0].attrs, cattrs = {};
      for (var ak in a0) if (Object.prototype.hasOwnProperty.call(a0, ak) && ak !== "class") cattrs[ak] = a0[ak];
      p.add(ocp, geo[0].tag, cattrs);
      var og = p.part(ovKey, "neutral", "pp-overlap", field);
      og.setAttribute("clip-path", "url(#" + p.uid("ov") + ")");
      var b1 = geo[1].attrs, battrs = { fill: "url(#" + hatchId + ")", "class": "pp-overlap-fill" };
      for (var bk in b1) if (Object.prototype.hasOwnProperty.call(b1, bk) && bk !== "class") battrs[bk] = b1[bk];
      p.add(og, geo[1].tag, battrs);
    }
    p.axis(X0, Y1, X1 + 18, Y1);
    p.axis(X0, Y1, X0, Y0 - 18);
    p.label(spec.x_label, X1 + 18, Y1 + 12, { ax: "r", ay: "t", fs: 18, w: 320, cls: "pp-lbl-axis" });
    p.label(spec.y_label, X0 + 14, Y0 - 22, { ax: "l", ay: "t", fs: 18, w: 320, cls: "pp-lbl-axis" });
    // 印（平面の中央）
    if (spec.marker_label) {
      var mg = p.part("marker", "neutral", "pp-marker");
      p.add(mg, "line", { "class": "pp-marker-line", x1: cx0 - 13, y1: cy0, x2: cx0 + 13, y2: cy0 });
      p.add(mg, "line", { "class": "pp-marker-line", x1: cx0, y1: cy0 - 13, x2: cx0, y2: cy0 + 13 });
      p.add(mg, "circle", { "class": "pp-marker-ring", cx: cx0, cy: cy0, r: 6 });
      p.avoid(cx0 - 16, cy0 - 16, cx0 + 16, cy0 + 16);
    }
    // 領域のふち（ラベルが線に重ならないよう、楕円の輪郭の点を避ける）
    for (var e = 0; e < geo.length; e++) {
      var gm2 = geo[e];
      var c2 = Math.cos(gm2.ang), s2 = Math.sin(gm2.ang);
      var ring = [];
      // 点の間隔が 12 前後になるよう細かく取る（粗いと点の間をラベルがすり抜けて輪郭に重なる）。
      var thStep = Math.min(0.2, 12 / Math.max(60, (gm2.band ? 420 : gm2.rx) + gm2.ry));
      for (var th = 0; th < Math.PI * 2; th += thStep) {
        var uu = Math.cos(th) * (gm2.band ? Math.min(gm2.rx, 420) : gm2.rx), vv = Math.sin(th) * gm2.ry;
        if (gm2.band) { uu = th < Math.PI ? Math.cos(th * 2) * 420 : -Math.cos(th * 2) * 420; vv = th < Math.PI ? gm2.ry : -gm2.ry; }
        var px = gm2.cx + uu * c2 - vv * s2, py = gm2.cy + uu * s2 + vv * c2;
        if (px > X0 && px < X1 && py > Y0 && py < Y1) ring.push([px, py]);
      }
      for (var rq = 0; rq < ring.length; rq++) p.avoid(ring[rq][0] - 7, ring[rq][1] - 7, ring[rq][0] + 7, ring[rq][1] + 7);
    }
    // 大きさ: 領域ごとに、横方向の広がりを示す両矢印の棒を軸の下に段で並べる（長さの差がそのまま見える）。
    for (var sb = 0; sb < sizeRows.length; sb++) {
      var gz = geo[sizeRows[sb]];
      var hx = gz.band ? Math.min(gz.rx, 300) : Math.sqrt(Math.pow(gz.rx * Math.cos(gz.ang), 2) + Math.pow(gz.ry * Math.sin(gz.ang), 2));
      if (gz.band) hx = gz.ry * 2.2;
      var ybar = Y1 + 46 + sb * 26;
      var sbg = p.add(gz.g.parentNode === field ? p.svg : p.svg, "g", { "class": "pp-widthbar " + roleClass(regions[sizeRows[sb]].role) });
      keyed(sbg, "regions/" + sizeRows[sb]);
      p.add(sbg, "line", { "class": "pp-sk pp-widthbar-tick", x1: n1(gz.cx - hx), y1: n1(ybar - 8), x2: n1(gz.cx - hx), y2: n1(ybar + 8) });
      p.add(sbg, "line", { "class": "pp-sk pp-widthbar-tick", x1: n1(gz.cx + hx), y1: n1(ybar - 8), x2: n1(gz.cx + hx), y2: n1(ybar + 8) });
      p.arrow(sbg, gz.cx - hx, ybar, gz.cx + hx, ybar, { w: 4, head: 11, both: true, cls: "pp-sk pp-widthbar-line", headCls: "pp-fk" });
      p.avoid(gz.cx - hx - 4, ybar - 10, gz.cx + hx + 4, ybar + 10);
    }
    // ずれ（shifted）: 基準の中心からずれた領域の中心へ矢印。
    for (var sf = 0; sf < shifts.length; sf++) {
      var shf = shifts[sf], sgp = geo[shf[4]].g;
      p.add(sgp, "circle", { "class": "pp-shift-origin", cx: n1(shf[0]), cy: n1(shf[1]), r: 5 });
      p.arrow(sgp, shf[0], shf[1], shf[2], shf[3], { w: 4, head: 16, cls: "pp-sk pp-shift-arrow", headCls: "pp-fk" });
    }
    // 領域の縁のうち、ラベルの置き場所に近い点（引き出し線がその領域の輪郭を指す）。
    function edgePoint(gm) {
      return function (lx, ly) {
        var dx = lx - gm.cx, dy = ly - gm.cy;
        var c = Math.cos(-gm.ang), sn = Math.sin(-gm.ang);
        var u = dx * c - dy * sn, v = dx * sn + dy * c;
        var eu, ev;
        if (gm.band) {
          eu = Math.max(-300, Math.min(300, u));
          ev = v >= 0 ? gm.ry : -gm.ry;
        } else {
          var t = 1 / Math.sqrt(Math.max(1e-9, (u * u) / (gm.rx * gm.rx) + (v * v) / (gm.ry * gm.ry)));
          eu = u * t; ev = v * t;
        }
        var cb = Math.cos(gm.ang), sb = Math.sin(gm.ang);
        var ex = gm.cx + eu * cb - ev * sb, ey = gm.cy + eu * sb + ev * cb;
        return [Math.max(X0 + 4, Math.min(X1 - 4, ex)), Math.max(Y0 + 4, Math.min(Y1 - 4, ey))];
      };
    }
    // 領域の内側もラベルが避ける所にする（名前は領域の外に置き、楕円の中に重ねない）。
    for (var ix = X0 + 12; ix < X1; ix += 22) {
      for (var iy = Y0 + 12; iy < Y1; iy += 22) {
        for (var ig = 0; ig < geo.length; ig++) {
          if (inside(geo[ig], ix, iy)) { p.avoid(ix - 11, iy - 11, ix + 11, iy + 11); break; }
        }
      }
    }
    if (spec.marker_label) {
      p.place(spec.marker_label, [
        [cx0 + 22, cy0 - 18, "l", "b"], [cx0 - 22, cy0 - 18, "r", "b"], [cx0 + 22, cy0 + 18, "l", "t"], [cx0 - 22, cy0 + 18, "r", "t"],
        // 印のまわりが領域で埋まっているときは、領域の外へ引き出す（輪郭の上に置かない）。
        [cx0 - 250, cy0 + 150, "r", "t"], [cx0 + 250, cy0 + 150, "l", "t"], [cx0 - 250, cy0 - 150, "r", "b"], [cx0 + 250, cy0 - 150, "l", "b"],
        [X0 + 30, Y1 - 14, "l", "b"], [X1 - 6, Y1 - 14, "r", "b"]
      ], { key: "marker", fs: 17, w: 200, cls: "pp-lbl-strong", from: [cx0, cy0] });
    }
    for (var k = 0; k < geo.length; k++) {
      var gm3 = geo[k];
      var c3 = Math.cos(gm3.ang), s3 = Math.sin(gm3.ang);
      var reach = gm3.band ? 330 : gm3.rx;
      var ex1 = gm3.cx + c3 * reach, ey1 = gm3.cy + s3 * reach;
      var ex2 = gm3.cx - c3 * reach, ey2 = gm3.cy - s3 * reach;
      var nx = -s3 * (gm3.ry + 14), ny = c3 * (gm3.ry + 14);
      p.place(regions[k].label, [
        [ex1 + 14, ey1, "l", "m"],
        [ex2 - 14, ey2, "r", "m"],
        [gm3.cx + c3 * reach * 0.55 - nx, gm3.cy + s3 * reach * 0.55 - ny, "c", "b"],
        [gm3.cx - c3 * reach * 0.55 + nx, gm3.cy - s3 * reach * 0.55 + ny, "c", "t"],
        [gm3.cx, gm3.cy - gm3.ry - 12, "c", "b"],
        [gm3.cx, gm3.cy + gm3.ry + 12, "c", "t"],
        [X1 - 6, gm3.cy - gm3.ry - 14, "r", "b"],
        [X1 - 6, gm3.cy + gm3.ry + 14, "r", "t"],
        [X0 + 24, gm3.cy - gm3.ry - 14, "l", "b"],
        [X0 + 24, gm3.cy + gm3.ry + 14, "l", "t"]
      ], { key: "regions/" + k, role: regions[k].role, fs: 19, w: 300, cls: "pp-lbl-strong", fromFn: edgePoint(gm3) });
    }
    if (spec.overlap_label) {
      var ox = sn ? sx / sn : (geo[0].cx + (geo[1] || geo[0]).cx) / 2;
      var oy = sn ? sy / sn : (geo[0].cy + (geo[1] || geo[0]).cy) / 2;
      var lg = p.part("overlap", "neutral", "pp-overlap-lead");
      var ocands = [];
      for (var oa = 0; oa < 8; oa++) {
        var an = -Math.PI / 2 + oa * Math.PI / 4;
        ocands.push([ox + Math.cos(an) * 190, oy + Math.sin(an) * 150, Math.cos(an) > 0.3 ? "l" : Math.cos(an) < -0.3 ? "r" : "c", Math.sin(an) > 0.3 ? "t" : Math.sin(an) < -0.3 ? "b" : "m"]);
      }
      ocands.push([X1 - 6, Y0 + 6, "r", "t"], [X0 + 30, Y0 + 6, "l", "t"], [X1 - 6, Y1 - 12, "r", "b"], [X0 + 30, Y1 - 12, "l", "b"]);
      p.place(spec.overlap_label, ocands, { key: "overlap", fs: 18, w: 280, cls: "pp-lbl-strong pp-lbl-boxed", from: [ox, oy], leader: true, leaderParent: lg });
    }
    return p.finish(plate);
  }

  // ---- 4. elimination: 未知の量が式から消え、関係が残る ----------------------

  // 式の両辺に同じものがあって打ち消し合う絵（2 段）。上段 = 元の関係（左の並び ＝ 右の並び、立体の札）。
  // 消える量（eliminated）は両辺に同じ札があり、同じ色の弧で結ばれて × が付き、下へ落ちる（落ちた先は淡い影）。
  // 下段 = 残った量（kept）だけの関係として result_label を大きく。手順は番号つきの短い札として一番下に。
  function renderElimination(spec, plate) {
    var tokens = arr(spec.tokens);
    var steps = arr(spec.steps);
    need(tokens.length >= 1);
    var n = tokens.length;
    for (var t0 = 0; t0 < n; t0++) need(isObj(tokens[t0]));
    var elim = [], kept = [];
    for (var a = 0; a < n; a++) (tokens[a].fate === "eliminated" ? elim : kept).push(a);
    // 左辺 = 消える量 + 残る量の前半、右辺 = 消える量 + 残る量の後半（消える量は両辺の同じ順に並ぶ）。
    var left = elim.slice(), right = elim.slice();
    var half = Math.ceil(kept.length / 2);
    for (var k0 = 0; k0 < kept.length; k0++) (k0 < half ? left : right).push(kept[k0]);
    // 舞台（wide）では絵が横長になりすぎないよう、札・字・段の間隔を 1.3 倍にして縦に伸ばす（tall の配置）。
    // 札の列（まとめのピン）が横に付くと絵の幅が狭まり縦が余るので、そのときに縦へ伸ばす。
    var sideCards = isObj(plate) && isObj(plate.overlay) && plate.overlay.kind === "pins" && arr(plate.overlay.items).length > 0;
    var T = isObj(plate) && plate._pp_layout === "wide" && sideCards ? 1.3 : 1;
    var EQ = 500, SIDE = 448;
    var slots = Math.max(left.length, right.length, 1);
    var cw = Math.min(200, (SIDE - 10 * (slots - 1)) / slots);
    var fs = 20;
    var maxU = 0;
    for (var mu0 = 0; mu0 < n; mu0++) maxU = Math.max(maxU, textUnits(tokens[mu0].label));
    if (maxU * fs > (cw - 18) * 3.2) fs = 18;
    // 札の上部に、量の印（役割ごとの立体の小さな形）を描く。同じ量は両辺で同じ印になる。
    var MK = 30 * T;
    var lblH = 36;
    for (var w0 = 0; w0 < n; w0++) lblH = Math.max(lblH, Math.max(Math.ceil(textUnits(tokens[w0].label) * fs / ((cw - 18) * 0.74) - 0.02), wrapLines(tokens[w0].label, fs, (cw - 18) * 0.92)) * fs * 1.35 + 14);
    var chh = MK + 14 + lblH;
    var ARC = (26 + elim.length * 22) * T;
    var TOP = 16 + ARC;
    var fallY = TOP + chh + 54 * T;
    var resTop = fallY + 40 * T;
    var RFS = 26 * Math.min(T, 1.15);
    var resLines = Math.max(1, Math.ceil(textUnits(spec.result_label) * RFS / (700 * 0.8)));
    var resH = resLines * RFS * 1.4 + 34 * T;
    var m = steps.length;
    var stepW = m ? (960 - 12 * (m - 1)) / m : 0;
    var stepH = 0;
    var SFS = 17 * Math.min(T, 1.1);
    for (var s0 = 0; s0 < m; s0++) stepH = Math.max(stepH, Math.ceil(textUnits(steps[s0]) * SFS / ((stepW - 56) * 0.78)) * SFS * 1.4 + 18);
    var stepTop = resTop + resH + 22 * T;
    var h = Math.ceil(stepTop + (m ? stepH + 10 : 0) + 6);
    var p = newPic(h, "elimination");
    // 上段の「＝」
    // 左右の並びの間は「＝」にしない（並べた量どうしの等式に読めてしまう）。仕切りの線と、両側の同じ印が
    // 打ち消し合うことの短い説明だけを置く（等号は結果の箱の中の言葉に任せる）。
    var divG = p.add(p.svg, "g", { "class": "pp-elim-divider" });
    p.add(divG, "line", { "class": "pp-elim-divline", x1: EQ, y1: n1(TOP - 6), x2: EQ, y2: n1(TOP + chh + 16) });
    if (elim.length) {
      p.label("左右に同じ印 → 打ち消し合う", EQ, TOP + chh + 34 * T, { fs: 15, w: 150, cls: "pp-lbl-elimnote", noBox: true });
    }
    var posOf = {};
    var sides = [[EQ - 36 - SIDE, left], [EQ + 36, right]];
    for (var sd = 0; sd < 2; sd++) {
      var list = sides[sd][1];
      var x0 = sd === 0 ? EQ - 36 - (list.length * (cw + 10) - 10) : EQ + 36;
      for (var q = 0; q < list.length; q++) {
        var idx = list[q], tk = tokens[idx];
        var gone = tk.fate === "eliminated";
        var wx = x0 + q * (cw + 10);
        var g = p.part("tokens/" + idx, tk.role, (gone ? "pp-token pp-gone" : "pp-token pp-kept") + " pp-hbo pp-weight");
        weight3d(p, g, wx, TOP, cw, chh, 10, gone);
        tokenMark(p, g, wx + cw / 2, TOP + 8 + MK / 2, MK / 2, tk.role, gone);
        p.label(tk.label, wx + cw / 2, TOP + MK + 14 + (chh - MK - 14) / 2, { key: "tokens/" + idx, role: tk.role, fs: fs, w: cw - 18, cls: (gone ? "pp-lbl-goneweight" : "pp-lbl-strong") + " pp-lbl-in", noBox: true });
        if (!posOf[idx]) posOf[idx] = [];
        posOf[idx].push([wx + cw / 2, TOP, TOP + chh]);
      }
    }
    // 打ち消し合う対: 同じ色の弧で結び、頂に ×、そこから下へ落ちて淡い影になる。
    for (var e = 0; e < elim.length; e++) {
      var ps = posOf[elim[e]];
      if (!ps || ps.length < 2) continue;
      var tkE = tokens[elim[e]];
      var gp = p.part("tokens/" + elim[e], tkE.role, "pp-token pp-gone pp-hbo pp-pairg pp-hull-skip");
      var ay0 = TOP - 8, peak = TOP - 18 - (elim.length - e) * 22;
      p.add(gp, "path", { "class": "pp-sk pp-nofill pp-cancel-arc", d: "M" + n1(ps[0][0]) + " " + n1(ay0) + " C" + n1(ps[0][0]) + " " + n1(peak) + " " + n1(ps[1][0]) + " " + n1(peak) + " " + n1(ps[1][0]) + " " + n1(ay0) });
      // × は弧の上（対ごとに位置をずらし、重ならないようにする）
      var tt = elim.length > 1 ? 0.5 + (e % 2 ? 1 : -1) * Math.min(0.3, 0.12 * Math.ceil(e / 2) + (e ? 0.06 : 0)) : 0.5;
      var u = 1 - tt;
      var xo = u * u * u * ps[0][0] + 3 * u * u * tt * ps[0][0] + 3 * u * tt * tt * ps[1][0] + tt * tt * tt * ps[1][0];
      var cyx = u * u * u * ay0 + 3 * u * u * tt * peak + 3 * u * tt * tt * peak + tt * tt * tt * ay0;
      p.add(gp, "circle", { "class": "pp-cancel-badge", cx: n1(xo), cy: n1(cyx), r: 12 });
      p.add(gp, "line", { "class": "pp-cross", x1: n1(xo - 6), y1: n1(cyx - 6), x2: n1(xo + 6), y2: n1(cyx + 6) });
      p.add(gp, "line", { "class": "pp-cross", x1: n1(xo + 6), y1: n1(cyx - 6), x2: n1(xo - 6), y2: n1(cyx + 6) });
      for (var pp2 = 0; pp2 < 2; pp2++) {
        var fx = ps[pp2][0];
        p.add(gp, "line", { "class": "pp-fall", x1: n1(fx), y1: n1(ps[pp2][2] + 4), x2: n1(fx), y2: n1(fallY - 8) });
        p.add(gp, "ellipse", { "class": "pp-fall-shadow", cx: n1(fx), cy: n1(fallY), rx: n1(cw * 0.36), ry: 6 });
      }
    }
    // 残る量: 下段の関係へ流れ込む
    var resultG = p.part("result", "neutral", "pp-result");
    p.add(resultG, "rect", { "class": "pp-result-box", x: 150, y: n1(resTop), width: 700, height: n1(resH), rx: 14 });
    p.label(spec.result_label, 500, resTop + resH / 2, { key: "result", fs: RFS, w: 660, cls: "pp-lbl-strong pp-lbl-in" });
    for (var r = 0; r < kept.length; r++) {
      var kp = posOf[kept[r]][0];
      var gk = p.part("tokens/" + kept[r], tokens[kept[r]].role, "pp-token pp-kept pp-hbo pp-flowg pp-hull-skip");
      var tx2 = Math.max(190, Math.min(810, kp[0] * 0.55 + 500 * 0.45));
      p.curveArrow(gk, kp[0], kp[2] + 6, kp[0], resTop - 24, tx2, resTop - 2, { w: 5, head: 16, cls: "pp-sk pp-nofill pp-lane-kept", headCls: "pp-fk" });
    }
    p.avoid(20, 8, 980, fallY + 10);
    for (var s = 0; s < m; s++) {
      var sx = 20 + s * (stepW + 12);
      var sg = p.part("steps/" + s, "neutral", "pp-step pp-hbo");
      p.add(sg, "rect", { "class": "pp-step-band pp-hb", x: n1(sx), y: n1(stepTop), width: n1(stepW), height: n1(stepH), rx: 10 });
      p.add(sg, "circle", { "class": "pp-step-no", cx: n1(sx + 22), cy: n1(stepTop + stepH / 2), r: 14 });
      p.add(sg, "text", { "class": "pp-step-no-text", x: n1(sx + 22), y: n1(stepTop + stepH / 2 + 6), "text-anchor": "middle" }).textContent = String(s + 1);
      p.label(steps[s], sx + 44, stepTop + stepH / 2, { key: "steps/" + s, ax: "l", ay: "m", fs: SFS, w: stepW - 56, cls: "pp-lbl-strong pp-lbl-in" });
    }
    return p.finish(plate);
  }

  // 量の印（役割ごとの小さな立体の形）: 知りたいもの = 球、決めにくいもの = 立方体、測れるもの = 三角錐、
  // その他 = ひし形。消える量の印も色は残し（両辺で同じ印が消えることが文字なしで見える）、少し淡くする。
  function tokenMark(p, g, cx, cy, r, role, gone) {
    var mg = p.add(g, "g", { "class": "pp-tmark" + (gone ? " pp-tmark-gone" : "") });
    var ro = roleOf(role);
    p.add(mg, "ellipse", { "class": "pp-tmark-shadow", cx: n1(cx + 2), cy: n1(cy + r * 0.92), rx: n1(r * 0.9), ry: n1(r * 0.22) });
    if (ro === "target") {
      p.add(mg, "circle", { "class": "pp-fk pp-tmark-body", cx: n1(cx), cy: n1(cy), r: n1(r * 0.82) });
      p.add(mg, "circle", { "class": "pp-tmark-shine", cx: n1(cx - r * 0.28), cy: n1(cy - r * 0.3), r: n1(r * 0.26) });
    } else if (ro === "nuisance") {
      var s2 = r * 0.62, d = r * 0.36;
      p.add(mg, "polygon", { "class": "pp-fk pp-tmark-side", points: [cx + s2, cy - s2, cx + s2 + d, cy - s2 - d * 0.8, cx + s2 + d, cy + s2 - d * 0.8, cx + s2, cy + s2].map(n1).join(" ") });
      p.add(mg, "polygon", { "class": "pp-fk pp-tmark-top", points: [cx - s2, cy - s2, cx - s2 + d, cy - s2 - d * 0.8, cx + s2 + d, cy - s2 - d * 0.8, cx + s2, cy - s2].map(n1).join(" ") });
      p.add(mg, "rect", { "class": "pp-fk pp-tmark-body", x: n1(cx - s2), y: n1(cy - s2), width: n1(s2 * 2), height: n1(s2 * 2) });
    } else if (ro === "observable") {
      p.add(mg, "polygon", { "class": "pp-fk pp-tmark-body", points: [cx, cy - r * 0.85, cx - r * 0.8, cy + r * 0.65, cx + r * 0.1, cy + r * 0.8].map(n1).join(" ") });
      p.add(mg, "polygon", { "class": "pp-fk pp-tmark-side", points: [cx, cy - r * 0.85, cx + r * 0.1, cy + r * 0.8, cx + r * 0.85, cy + r * 0.5].map(n1).join(" ") });
    } else {
      p.add(mg, "polygon", { "class": "pp-fk pp-tmark-body", points: [cx, cy - r * 0.85, cx + r * 0.7, cy, cx, cy + r * 0.85, cx - r * 0.7, cy].map(n1).join(" ") });
      p.add(mg, "polygon", { "class": "pp-fk pp-tmark-side", points: [cx, cy - r * 0.85, cx + r * 0.7, cy, cx, cy + r * 0.85].map(n1).join(" ") });
    }
    return mg;
  }

  // 立体のおもり（正面・上面・右の側面）。消える量は塗らずに点線の輪郭。
  function weight3d(p, g, x, y, w, h, d, gone) {
    var dx = d, dy = d * 0.7;
    var top = n1(x) + "," + n1(y) + " " + n1(x + dx) + "," + n1(y - dy) + " " + n1(x + w + dx) + "," + n1(y - dy) + " " + n1(x + w) + "," + n1(y);
    var side = n1(x + w) + "," + n1(y) + " " + n1(x + w + dx) + "," + n1(y - dy) + " " + n1(x + w + dx) + "," + n1(y + h - dy) + " " + n1(x + w) + "," + n1(y + h);
    if (gone) {
      p.add(g, "polygon", { "class": "pp-weight-gone", points: top });
      p.add(g, "polygon", { "class": "pp-weight-gone", points: side });
      p.add(g, "rect", { "class": "pp-weight-gone pp-hb", x: n1(x), y: n1(y), width: n1(w), height: n1(h), rx: 6 });
      return;
    }
    p.add(g, "polygon", { "class": "pp-fk pp-weight-side", points: side });
    p.add(g, "polygon", { "class": "pp-fkb pp-sk pp-weight-top", points: top });
    p.add(g, "rect", { "class": "pp-fkb pp-sk pp-weight-front pp-hb", x: n1(x), y: n1(y), width: n1(w), height: n1(h), rx: 6 });
  }


  // ---- 5. scatter_pair: なめらかな場と、そこから選ばれた点 -------------------

  function renderScatterPair(spec, plate) {
    var left = isObj(spec.left) ? spec.left : null;
    var right = isObj(spec.right) ? spec.right : null;
    need(left && right);
    var h = spec.link_label ? 500 : 470;
    var p = newPic(h, "scatter_pair");
    var PW = 420, PH = 360, PY = 64;
    var LX = 40, RX = 540;
    var rand = rng(PIC_SEED + (left.texture === "clumpy" ? 7 : 3));
    var clumpy = left.texture === "clumpy";
    var blobs = [];
    var nb = clumpy ? 15 : 6;
    for (var i = 0; i < nb; i++) {
      blobs.push({
        x: 0.1 + rand() * 0.8, y: 0.1 + rand() * 0.8,
        s: clumpy ? 0.035 + rand() * 0.045 : 0.1 + rand() * 0.07,
        w: clumpy ? 0.45 + rand() * 0.55 : 0.5 + rand() * 0.5
      });
    }
    function dens(x, y) {
      var d = clumpy ? 0.06 : 0.1;
      for (var k = 0; k < blobs.length; k++) {
        var dx = x - blobs[k].x, dy = y - blobs[k].y;
        d += blobs[k].w * Math.exp(-(dx * dx + dy * dy) / (2 * blobs[k].s * blobs[k].s));
      }
      return d;
    }
    var maxD = 0;
    for (var gx = 0; gx <= 40; gx++) for (var gy = 0; gy <= 40; gy++) maxD = Math.max(maxD, dens(gx / 40, gy / 40));
    var clipL = p.uid("cl"), clipR = p.uid("cr"), blurId = p.uid("blur");
    var c1 = p.add(p.defs, "clipPath", { id: clipL });
    p.add(c1, "rect", { x: LX, y: PY, width: PW, height: PH, rx: 12 });
    var c2 = p.add(p.defs, "clipPath", { id: clipR });
    p.add(c2, "rect", { x: RX, y: PY, width: PW, height: PH, rx: 12 });
    var flt = p.add(p.defs, "filter", { id: blurId, x: "-5%", y: "-5%", width: "110%", height: "110%" });
    p.add(flt, "feGaussianBlur", { stdDeviation: clumpy ? 4 : 7 });
    // 左: 濃淡。右の点を打つのと同じ密度の関数を、格子の濃さとして描いてぼかす（左右が厳密に対応する）。
    var gl = p.part("left", "neutral", "pp-field");
    p.add(gl, "rect", { "class": "pp-panel", x: LX, y: PY, width: PW, height: PH, rx: 12 });
    var fl = p.add(gl, "g", { "clip-path": "url(#" + clipL + ")" });
    var heat = p.add(fl, "g", { filter: "url(#" + blurId + ")" });
    var NX = 60, NY = 52, cwid = PW / NX, chgt = PH / NY;
    for (var hx = 0; hx < NX; hx++) {
      for (var hy = 0; hy < NY; hy++) {
        var dv = dens((hx + 0.5) / NX, (hy + 0.5) / NY) / maxD;
        if (dv < 0.012) continue;
        p.add(heat, "rect", { "class": "pp-heat", x: n1(LX + hx * cwid), y: n1(PY + hy * chgt), width: n1(cwid + 0.6), height: n1(chgt + 0.6), "fill-opacity": Math.min(0.92, Math.pow(dv, 1.15) * 0.9).toFixed(3) });
      }
    }
    p.add(gl, "rect", { "class": "pp-panel-edge", x: LX, y: PY, width: PW, height: PH, rx: 12 });
    // 右: 点
    var gr = p.part("right", "neutral", "pp-points");
    p.add(gr, "rect", { "class": "pp-panel", x: RX, y: PY, width: PW, height: PH, rx: 12 });
    var fr = p.add(gr, "g", { "clip-path": "url(#" + clipR + ")" });
    var pr = rng(PIC_SEED + 11);
    var mode = right.sampling;
    var count = 0;
    for (var c = 0; c < 6000 && count < 520; c++) {
      var ux = pr(), uy = pr(), u = pr();
      var dn = dens(ux, uy) / maxD;
      var acc;
      if (mode === "amplified") acc = Math.pow(dn, 3) * 0.95;
      else if (mode === "threshold") acc = dn > 0.45 ? 0.5 : 0;
      else acc = dn * 0.42;
      if (u < acc) {
        p.add(fr, "circle", { "class": "pp-pt", cx: n1(RX + ux * PW), cy: n1(PY + uy * PH), r: 3.4 });
        count++;
      }
    }
    p.add(gr, "rect", { "class": "pp-panel-edge", x: RX, y: PY, width: PW, height: PH, rx: 12 });
    // 対応線: 濃い所の上位 3 つを左右で結ぶ。
    var sorted = blobs.slice().sort(function (a, z) { return dens(z.x, z.y) - dens(a.x, a.y); });
    var ranked = [];
    for (var rk = 0; rk < sorted.length && ranked.length < 3; rk++) {
      var far = true;
      for (var rq = 0; rq < ranked.length; rq++) {
        var ddx = sorted[rk].x - ranked[rq].x, ddy = sorted[rk].y - ranked[rq].y;
        if (ddx * ddx + ddy * ddy < 0.2 * 0.2) far = false;
      }
      if (far && sorted[rk].x > 0.12 && sorted[rk].x < 0.88 && sorted[rk].y > 0.12 && sorted[rk].y < 0.88) ranked.push(sorted[rk]);
    }
    var gk = p.part(spec.link_label ? "link" : "", "neutral", "pp-link");
    var linkMid = null;
    for (var t = 0; t < Math.min(3, ranked.length); t++) {
      var lx = LX + ranked[t].x * PW, ly = PY + ranked[t].y * PH;
      var rx2 = RX + ranked[t].x * PW;
      // 同じ場所を同じ枠で囲み（左 = 濃い所、右 = 点の多い所）、番号つきで結ぶ。
      var fw = 34;
      for (var side2 = 0; side2 < 2; side2++) {
        var fxc = side2 ? rx2 : lx;
        p.add(gk, "rect", { "class": "pp-link-frame", x: n1(fxc - fw), y: n1(ly - fw), width: fw * 2, height: fw * 2, rx: 10 });
        p.add(gk, "circle", { "class": "pp-link-badge", cx: n1(fxc - fw), cy: n1(ly - fw), r: 11 });
        p.add(gk, "text", { "class": "pp-link-badge-text", x: n1(fxc - fw), y: n1(ly - fw + 5), "text-anchor": "middle" }).textContent = String(t + 1);
      }
      var my = ly - 40 - t * 12;
      p.add(gk, "path", { "class": "pp-link-line", d: "M" + n1(lx + fw) + " " + n1(ly) + " Q" + n1((lx + rx2) / 2) + " " + n1(my) + " " + n1(rx2 - fw) + " " + n1(ly) });
      if (!linkMid) linkMid = [(lx + rx2) / 2, (ly + my) / 2];
    }
    p.label(left.label, LX + PW / 2, PY - 12, { key: "left", ay: "b", fs: 21, w: PW - 20, cls: "pp-lbl-strong" });
    p.label(right.label, RX + PW / 2, PY - 12, { key: "right", ay: "b", fs: 21, w: PW - 20, cls: "pp-lbl-strong" });
    if (spec.link_label) {
      p.label(spec.link_label, 500, PY + PH + 14, { key: "link", ay: "t", fs: 18, w: 520, cls: "pp-lbl-boxed" });
      if (linkMid) p.add(gk, "line", { "class": "pp-leader", x1: n1(linkMid[0]), y1: n1(linkMid[1]), x2: 500, y2: PY + PH + 14 });
    }
    return p.finish(plate);
  }

  // ---- 6. dist_shape: 分布の形 ---------------------------------------------

  function distCurve(skew, tail, X0, X1) {
    var pw = tail === "heavy" ? 1.3 : tail === "light" ? 3.6 : 2;
    var mu = skew === "right" ? 420 : skew === "left" ? 580 : 500;
    var sL = 72, sR = 72;
    if (skew === "right") { sL = 50; sR = 128; }
    if (skew === "left") { sL = 128; sR = 50; }
    if (tail === "heavy") { sL *= 0.8; sR *= 0.8; }
    if (tail === "light") { sL *= 1.15; sR *= 1.15; }
    var pts = [];
    for (var x = X0; x <= X1; x += 4) {
      var s = x < mu ? sL : sR;
      var z = Math.abs((x - mu) / s);
      pts.push([x, Math.exp(-Math.pow(z, pw) / pw)]);
    }
    return { pts: pts, mu: mu, sL: sL, sR: sR };
  }

  function renderDistShape(spec, plate) {
    var shapes = arr(spec.shapes);
    need(shapes.length >= 1);
    var h = 400;
    var p = newPic(h, "dist_shape");
    var X0 = 50, X1 = 950, y0 = 320, HMAX = 250;
    var curves = [];
    var refC = distCurve("none", "normal", X0, X1);
    var area = function (pts) { var s = 0; for (var i = 0; i < pts.length; i++) s += pts[i][1]; return s; };
    var refA = area(refC.pts);
    var maxH = 1;
    for (var i = 0; i < shapes.length; i++) {
      need(isObj(shapes[i]));
      var cv = distCurve(shapes[i].skew, shapes[i].tail, X0, X1);
      var k = refA / area(cv.pts);
      for (var j = 0; j < cv.pts.length; j++) cv.pts[j][1] *= k;
      cv.peak = k;
      maxH = Math.max(maxH, k);
      curves.push(cv);
    }
    var scale = HMAX / maxH;
    var toXY = function (pts) { var o = []; for (var q = 0; q < pts.length; q++) o.push([pts[q][0], y0 - pts[q][1] * scale]); return o; };
    for (var c = 0; c < curves.length; c++) {
      var cvv = curves[c];
      var sh = shapes[c];
      var g = p.part("shapes/" + c, sh.role, "pp-shape");
      g.setAttribute(ANCHOR_ATTR, n1(cvv.mu) + "," + n1(y0 - cvv.peak * scale));
      var xy = toXY(cvv.pts);
      cvv.xy = xy; cvv.g = g;
      p.add(g, "path", { "class": "pp-area", d: pathD([[X0, y0]].concat(xy).concat([[X1, y0]]), true) });
      p.add(g, "path", { "class": "pp-sk pp-nofill pp-curve", d: pathD(xy) });
      p.avoidPath(xy, 7);
      // 違いの出る所の印
      var apexY = y0 - cvv.peak * scale;
      var mark = function (x, y, dir) {
        p.add(g, "circle", { "class": "pp-sk pp-nofill pp-mark", cx: n1(x), cy: n1(y), r: 13 });
        p.avoid(x - 15, y - 15, x + 15, y + 15);
        if (dir) {
          p.arrow(g, x + dir * 18, y - 4, x + dir * 66, y - 4, { w: 3, head: 12 });
          p.avoid(x + dir * 16, y - 12, x + dir * 68, y + 4);
        }
      };
      var yAt = function (x) {
        var best = xy[0];
        for (var t = 0; t < xy.length; t++) if (Math.abs(xy[t][0] - x) < Math.abs(best[0] - x)) best = xy[t];
        return best[1];
      };
      if (sh.skew === "right" || sh.skew === "left") {
        var dir = sh.skew === "right" ? 1 : -1;
        var tx = cvv.mu + dir * (sh.skew === "right" ? cvv.sR : cvv.sL) * 1.6;
        mark(tx, yAt(tx) - 4, dir);
      }
      if (sh.tail === "heavy") {
        mark(cvv.mu, apexY, 0);
        var far = cvv.mu + (sh.skew === "left" ? -1 : 1) * (sh.skew ? 2.9 : 2.6) * Math.max(cvv.sL, cvv.sR);
        if (far > X0 + 20 && far < X1 - 20 && !(sh.skew === "right" || sh.skew === "left")) mark(far, yAt(far) - 6, far > cvv.mu ? 1 : -1);
      } else if (sh.tail === "light") {
        p.arrow(g, cvv.mu - cvv.sL * 1.0, apexY - 16, cvv.mu + cvv.sR * 1.0, apexY - 16, { w: 3, head: 12, both: true });
        p.avoid(cvv.mu - cvv.sL, apexY - 26, cvv.mu + cvv.sR, apexY - 6);
      }
    }
    // 基準の山は形の塗りの上に重ねる（塗りに隠れない）。
    if (spec.reference) {
      var rg = p.part("reference", "neutral", "pp-reference");
      var rp = toXY(refC.pts);
      p.add(rg, "path", { "class": "pp-ref-line", d: pathD(rp) });
      p.avoidPath(rp, 6);
      refC.xy = rp;
      refC.g = rg;
    }
    // 裾の重さ・軽さは山の頂ではなく裾で決まる。裾の部分を拡大した差し込み図を図の上の隅に置き、
    // 基準（左右対称の山）の点線と並べて「裾が上にある／下にある」を見せる。本図の裾には点線の枠と
    // 拡大の引き出し線。
    var ti = -1;
    for (var tq = 0; tq < shapes.length; tq++) if (shapes[tq].tail === "heavy" || shapes[tq].tail === "light") { ti = tq; break; }
    if (ti >= 0) {
      var tside = shapes[ti].skew === "left" ? -1 : 1;
      var za = 500 + tside * 72 * 2.3, zb = 500 + tside * 72 * 4.6;
      var zx1 = Math.min(za, zb), zx2 = Math.max(za, zb);
      var valAt = function (pts, x) {
        for (var vi = 1; vi < pts.length; vi++) {
          if (pts[vi][0] >= x) {
            var a0 = pts[vi - 1], a1 = pts[vi];
            return a0[1] + (a1[1] - a0[1]) * (x - a0[0]) / Math.max(1e-6, a1[0] - a0[0]);
          }
        }
        return 0;
      };
      var vmax = 0;
      for (var vx = zx1; vx <= zx2; vx += 4) vmax = Math.max(vmax, valAt(refC.pts, vx), valAt(curves[ti].pts, vx));
      vmax = Math.max(vmax * 1.15, 1e-6);
      var zTop = y0 - Math.min(80, vmax * scale + 18);
      var IW = 280, IH = 150;
      var ix0 = tside > 0 ? X1 - IW - 4 : X0 + 4, iy0 = 6;
      var ish = curves[ti].g;
      var zg = p.part("", "neutral", "pp-zoom");
      p.add(zg, "rect", { "class": "pp-zoom-src", x: n1(zx1), y: n1(zTop), width: n1(zx2 - zx1), height: n1(y0 + 4 - zTop), rx: 4 });
      p.add(zg, "line", { "class": "pp-zoom-line", x1: n1(zx1), y1: n1(zTop), x2: ix0, y2: iy0 + IH });
      p.add(zg, "line", { "class": "pp-zoom-line", x1: n1(zx2), y1: n1(zTop), x2: ix0 + IW, y2: iy0 + IH });
      p.add(zg, "rect", { "class": "pp-inset-frame", x: ix0, y: iy0, width: IW, height: IH, rx: 8 });
      p.add(zg, "circle", { "class": "pp-inset-glass", cx: ix0 + 22, cy: iy0 + 22, r: 9 });
      p.add(zg, "line", { "class": "pp-inset-glass", x1: ix0 + 29, y1: iy0 + 29, x2: ix0 + 37, y2: iy0 + 37 });
      var ib = iy0 + IH - 16;
      var imap = function (pts) {
        var o = [];
        for (var mx = zx1; mx <= zx2 + 0.01; mx += 3) o.push([ix0 + 12 + (mx - zx1) / (zx2 - zx1) * (IW - 24), ib - valAt(pts, mx) / vmax * (IH - 40)]);
        return o;
      };
      p.add(zg, "line", { "class": "pp-inset-base", x1: ix0 + 10, y1: ib, x2: ix0 + IW - 10, y2: ib });
      // 差し込み図の線は枠の上に描く（枠の地に隠れない）。部品のキーは本図の線と同じ。
      ish = p.part("shapes/" + ti, shapes[ti].role, "pp-shape pp-inset-shape");
      var ip = imap(curves[ti].pts);
      p.add(ish, "path", { "class": "pp-area", d: pathD([[ip[0][0], ib]].concat(ip).concat([[ip[ip.length - 1][0], ib]]), true) });
      p.add(ish, "path", { "class": "pp-sk pp-nofill pp-curve", d: pathD(ip) });
      var irg = spec.reference ? p.part("reference", "neutral", "pp-reference") : zg;
      p.add(irg, "path", { "class": "pp-inset-ref", d: pathD(imap(refC.pts)) });
      // ラベルに「要点」の札が付いても枠にかからない余白（札のぶん左右に広く）。
      p.avoid(ix0 - 70, iy0 - 6, ix0 + IW + 70, iy0 + IH + 10);
      p.avoid(zx1, zTop, zx2, y0);
    }
    p.axis(X0, y0, X1, y0);
    p.label(spec.axis_label, X1, y0 + 12, { ax: "r", ay: "t", fs: 17, w: 380, cls: "pp-lbl-axis" });
    for (var l = 0; l < curves.length; l++) {
      var cl = curves[l];
      var ay = y0 - cl.peak * scale;
      p.place(shapes[l].label, [
        [cl.mu + 30, ay - 10, "l", "b"], [cl.mu - 30, ay - 10, "r", "b"],
        [cl.mu + cl.sR * 1.6 + 20, y0 - 120, "l", "b"], [cl.mu - cl.sL * 1.6 - 20, y0 - 120, "r", "b"],
        [X1 - 10, 20, "r", "t"], [X0 + 10, 20, "l", "t"], [X0 + 10, 180, "l", "t"], [X1 - 10, 180, "r", "t"]
      ], { key: "shapes/" + l, role: shapes[l].role, fs: 20, w: 300, cls: "pp-lbl-strong", from: [cl.mu, ay], leaderParent: cl.g });
    }
    if (spec.reference) {
      var rx = 500 - 72 * 1.9, ry = y0 - Math.exp(-(1.9 * 1.9) / 2) * scale;
      p.place(spec.reference_label, [
        [rx - 70, ry - 20, "r", "b"], [rx - 30, ry + 30, "r", "t"], [X0 + 10, 30, "l", "t"], [500 + 72 * 2 + 50, ry - 20, "l", "b"]
      ], { key: "reference", fs: 17, w: 220, cls: "pp-lbl-ref", from: [rx, ry], leader: true, leaderParent: refC.g });
    }
    return p.finish(plate);
  }

  // ---- 7. curve_window: 曲線のどの性質を読むか ------------------------------

  function curveFn(kind) {
    if (kind === "decline") return function (t) { return 0.86 / (1 + Math.pow(t / 0.22, 1.7)) + 0.07; };
    if (kind === "wiggles") return function (t) { return (0.82 / (1 + Math.pow(t / 0.3, 1.4))) * (1 + 0.16 * Math.sin(2 * Math.PI * t * 5.2 - 1.2)) + 0.06; };
    return function (t) { return 0.08 + 0.82 * Math.exp(-Math.pow((t - 0.45) / 0.15, 2)); };
  }

  function renderCurveWindow(spec, plate) {
    var feats = arr(spec.features);
    var kind = spec.curve === "decline" || spec.curve === "wiggles" ? spec.curve : "peak";
    var h = 470;
    var p = newPic(h, "curve_window");
    var X0 = 120, X1 = 920, Y0 = 50, YB = 400;
    var f = curveFn(kind);
    var tx = function (t) { return X0 + 30 + t * (X1 - X0 - 50); };
    var ty = function (v) { return YB - 10 - v * 300; };
    var pts = [];
    for (var t = 0; t <= 1.0001; t += 0.01) pts.push([tx(t), ty(f(t))]);
    // 読み取りの点
    var tc = 0.45;
    if (kind === "decline") tc = 0.22;
    if (kind === "wiggles") {
      var bestV = -1;
      for (var s = 0.2; s < 0.6; s += 0.002) {
        var v0 = f(s - 0.002), v1 = f(s), v2 = f(s + 0.002);
        if (v1 >= v0 && v1 >= v2) { tc = s; bestV = v1; break; }
      }
      if (bestV < 0) tc = 0.3;
    }
    var px = tx(tc), py = ty(f(tc));
    var cg = p.part("curve", "neutral", "pp-curve-main");
    cg.setAttribute(ANCHOR_ATTR, n1(px) + "," + n1(py));
    // 形（shape）の帯は曲線の下に先に描く。
    for (var i = 0; i < feats.length; i++) {
      if (isObj(feats[i]) && feats[i].part === "shape") {
        var sg = p.part("features/" + i, feats[i].role, "pp-feature");
        sg.setAttribute(ANCHOR_ATTR, n1(px) + "," + n1(py));
        p.add(sg, "path", { "class": "pp-sk pp-nofill pp-shape-band", d: pathD(pts) });
      }
    }
    if (spec.variant === "shape_changed") {
      var vg = p.part("variant", "neutral", "pp-variant");
      var g2;
      var fc = f(tc);
      if (kind === "peak") g2 = function (u) { return 0.03 + (fc - 0.03) * Math.exp(-Math.pow((u - tc) / 0.27, 2)); };
      else if (kind === "decline") g2 = function (u) { return fc * (1 + Math.pow(tc / 0.5, 0.8)) / (1 + Math.pow(u / 0.5, 0.8)); };
      else {
        var trend = function (u) { return 0.6 / (1 + Math.pow(u / 0.55, 1.0)); };
        var base = function (u) { return trend(u) * (1 + 0.1 * Math.sin(2 * Math.PI * u * 5.2 - 1.2)); };
        var kk = fc / base(tc);
        g2 = function (u) { return base(u) * kk; };
      }
      var vpts = [], maxDiff = 0, dpt = null;
      for (var u = 0; u <= 1.0001; u += 0.01) {
        var vv = Math.max(0, Math.min(1.08, g2(u)));
        vpts.push([tx(u), ty(vv)]);
        var df = Math.abs(vv - f(u));
        if (df > maxDiff && u > 0.08 && u < 0.92) { maxDiff = df; dpt = [tx(u), ty(vv)]; }
      }
      p.add(vg, "path", { "class": "pp-variant-line", d: pathD(vpts) });
      p.avoidPath(vpts, 6);
      vg.dpt = dpt;
    }
    p.add(cg, "path", { "class": "pp-curve-line", d: pathD(pts) });
    // 形の帯（太い帯）があるときは、ラベルが帯に乗らないよう帯の太さぶん広く避ける。
    var hasBand = false;
    for (var hb0 = 0; hb0 < feats.length; hb0++) if (isObj(feats[hb0]) && feats[hb0].part === "shape") hasBand = true;
    for (var ap = 0; ap < pts.length; ap++) {
      var pad0 = hasBand ? 24 : 10;
      p.avoid(pts[ap][0] - pad0, pts[ap][1] - pad0, pts[ap][0] + pad0, pts[ap][1] + pad0);
    }
    p.axis(X0, YB, X1 + 20, YB);
    p.axis(X0, YB, X0, Y0 - 20);
    p.label(spec.x_label, X1 + 20, YB + 12, { ax: "r", ay: "t", fs: 18, w: 300, cls: "pp-lbl-axis" });
    p.label(spec.y_label, X0 + 14, Y0 - 26, { ax: "l", ay: "t", fs: 18, w: 300, cls: "pp-lbl-axis" });
    for (var k = 0; k < feats.length; k++) {
      var ft = feats[k];
      need(isObj(ft));
      var key = "features/" + k;
      if (ft.part === "position") {
        var pg = p.part(key, ft.role, "pp-feature");
        pg.setAttribute(ANCHOR_ATTR, n1(px) + "," + n1(YB));
        p.add(pg, "line", { "class": "pp-sk pp-guide", x1: n1(px), y1: n1(py + 10), x2: n1(px), y2: YB });
        p.add(pg, "polygon", { "class": "pp-fk", points: n1(px) + "," + (YB - 2) + " " + n1(px - 12) + "," + (YB + 18) + " " + n1(px + 12) + "," + (YB + 18) });
        p.avoid(px - 14, YB, px + 14, YB + 20);
        p.place(ft.label, [[px, YB + 24, "c", "t"], [px + 18, YB + 24, "l", "t"]], { key: key, role: ft.role, fs: 19, w: 220, cls: "pp-lbl-strong" });
      } else if (ft.part === "amplitude") {
        var ag = p.part(key, ft.role, "pp-feature");
        var axX = X0 + 32;
        ag.setAttribute(ANCHOR_ATTR, n1(axX) + "," + n1((py + YB) / 2));
        p.add(ag, "line", { "class": "pp-sk pp-guide", x1: axX, y1: n1(py), x2: n1(px - 10), y2: n1(py) });
        p.arrow(ag, axX, YB - 4, axX, py, { w: 4, head: 14, both: true });
        p.avoid(axX - 10, py, axX + 10, YB);
        p.place(ft.label, [
          [axX + 14, (py + YB) / 2 + 30, "l", "m"], [axX + 14, py + 16, "l", "t"], [axX + 14, YB - 14, "l", "b"], [axX - 16, py - 12, "l", "b"]
        ], { key: key, role: ft.role, fs: 19, w: 200, cls: "pp-lbl-strong" });
      } else {
        p.place(ft.label, [
          [tx(0.04) + 10, ty(f(0.04)) - 26, "l", "b"], [tx(0.85), ty(f(0.85)) - 34, "c", "b"], [tx(0.7), ty(f(0.7)) - 34, "c", "b"]
        ], { key: key, role: ft.role, fs: 19, w: 220, cls: "pp-lbl-strong" });
      }
    }
    p.add(cg, "circle", { "class": "pp-point", cx: n1(px), cy: n1(py), r: 8 });
    p.avoid(px - 12, py - 12, px + 12, py + 12);
    if (spec.variant === "shape_changed") {
      var dp = vg.dpt || [tx(0.8), ty(0.3)];
      p.place(spec.variant_label, [
        [dp[0] + 26, dp[1] - 30, "l", "b"], [dp[0] - 26, dp[1] - 30, "r", "b"], [dp[0] + 26, dp[1] + 30, "l", "t"], [dp[0], dp[1] + 40, "c", "t"],
        [dp[0] + 40, dp[1] - 90, "l", "b"], [dp[0] - 40, dp[1] - 90, "r", "b"], [dp[0] + 40, dp[1] + 90, "l", "t"]
      ], { key: "variant", fs: 17, w: 220, cls: "pp-lbl-ref", from: dp, leader: true, leaderParent: vg });
    }
    if (spec.readout_label) {
      var rg = p.part("readout", "neutral", "pp-readout-mark");
      p.add(rg, "circle", { "class": "pp-readout-ring", cx: n1(px), cy: n1(py), r: 20 });
      p.place(spec.readout_label, [
        [px + 40, py - 62, "l", "b"], [px - 40, py - 62, "r", "b"], [px + 50, py + 70, "l", "t"], [px + 60, py - 120, "l", "b"],
        [px - 60, py - 120, "r", "b"], [px + 90, py + 130, "l", "t"], [X1 + 10, Y0 - 10, "r", "t"], [X1 - 10, YB - 16, "r", "b"]
      ], { key: "readout", fs: 18, w: 300, cls: "pp-lbl-strong pp-lbl-boxed", from: [px + 14, py - 14], leader: true, leaderParent: rg });
    }
    return p.finish(plate);
  }

  // ---- 8. fraction_bars: それぞれの割合 -------------------------------------

  function renderFractionBars(spec, plate) {
    var bars = arr(spec.bars);
    need(bars.length >= 1);
    var TX = 330, TW = 470;
    // 値の文字は 1 行に収まる大きさまで縮める（38 → 下限 20）。値の後ろに説明が続く（「約85% 比較の基準となる全体」）
    // ときは、先頭の数値表記だけを大きく、説明は小さい字で下に分ける。
    var VW = 1000 - TX - TW - 26;
    var p0 = newPic(100, "fraction_bars");
    var vals = [], rowHs = [], total = 18;
    for (var r0 = 0; r0 < bars.length; r0++) {
      var vt = isObj(bars[r0]) ? str(bars[r0].value_text).replace(/^\s+|\s+$/g, "") : "";
      var head = vt, rest = "";
      var m0 = vt.match(/^(\S+)[\s\u3000]+([\s\S]+)$/);
      if (m0 && /[0-9０-９]/.test(m0[1]) && textUnits(vt) * 38 > VW) { head = m0[1]; rest = m0[2]; }
      var vfs = Math.max(20, Math.min(38, Math.floor(VW / Math.max(1, textUnits(head)))));
      var restH = rest ? p0.estimate(rest, 16, VW * 0.9).h : 0;
      var rh = Math.max(78, vfs * 1.3 + restH + 14);
      vals.push({ head: head, rest: rest, fs: vfs, restH: restH });
      rowHs.push(rh);
      total += rh;
    }
    var h = Math.ceil(total + 6);
    var p = newPic(h, "fraction_bars");
    var yAt = 18;
    for (var i = 0; i < bars.length; i++) {
      var b = bars[i];
      need(isObj(b));
      var v = Math.max(0, Math.min(100, Number(b.value)));
      if (!isFinite(v)) v = 0;
      var y = yAt + rowHs[i] / 2;
      yAt += rowHs[i];
      var key = "bars/" + i;
      var g = p.part(key, b.role, "pp-fbar");
      g.setAttribute(ANCHOR_ATTR, n1(TX + (v > 0 ? Math.max(6, TW * v / 100) : 0)) + "," + n1(y - 18));
      // 塗りは角の丸い枠で切り抜く（塗りの右端に丸みの隙間を作らない）。
      var clipB = p.uid("bar" + i);
      var cpb = p.add(p.defs, "clipPath", { id: clipB });
      p.add(cpb, "rect", { x: TX, y: y - 18, width: TW, height: 36, rx: 8 });
      p.add(g, "rect", { "class": "pp-track", x: TX, y: y - 18, width: TW, height: 36, rx: 8 });
      if (v > 0) p.add(g, "rect", { "class": "pp-fk", x: TX, y: y - 18, width: n1(Math.max(6, TW * v / 100)), height: 36, "clip-path": "url(#" + clipB + ")" });
      p.add(g, "rect", { "class": "pp-track-edge", x: TX, y: y - 18, width: TW, height: 36, rx: 8 });
      p.label(b.label, TX - 18, y, { key: key, role: b.role, ax: "r", ay: "m", fs: 19, w: TX - 40, cls: "pp-lbl-strong" });
      var vv = vals[i];
      var vy = vv.rest ? y - vv.restH / 2 - 2 : y;
      p.label(vv.head, TX + TW + 18, vy, { key: key, role: b.role, ax: "l", ay: "m", fs: vv.fs, w: VW, cls: "pp-lbl-value pp-lbl-nowrap" });
      if (vv.rest) p.label(vv.rest, TX + TW + 18, vy + vv.fs * 0.62, { key: key, role: b.role, ax: "l", ay: "t", fs: 16, w: VW * 0.9, cls: "pp-lbl-valuenote" });
    }
    var conds = arr(spec.conditions);
    if (conds.length) {
      var box = el("div", "pp-pic-conds");
      box.appendChild(el("span", "pp-pic-conds-hd", "条件"));
      var ul = el("ul", "pp-pic-conds-list");
      for (var c = 0; c < conds.length; c++) {
        if (!conds[c]) continue;
        ul.appendChild(keyed(rich("li", "pp-pic-cond", conds[c]), "conditions/" + c));
      }
      box.appendChild(ul);
      p.below.push(box);
    }
    return p.finish(plate);
  }

  // ---- 9. inflow: 中心へ流れ込む量と向き ------------------------------------

  function renderInflow(spec, plate) {
    var panels = arr(spec.panels);
    need(panels.length >= 1);
    var n = Math.min(2, panels.length);
    var h = 470;
    var p = newPic(h, "inflow");
    var cy = 215;
    for (var i = 0; i < n; i++) {
      var pn = panels[i];
      need(isObj(pn));
      var cx = n === 1 ? 500 : (i === 0 ? 260 : 740);
      var key = "panels/" + i;
      var g = p.part(key, "neutral", "pp-inflow pp-hbo");
      p.add(g, "circle", { "class": "pp-inflow-edge pp-hb", cx: cx, cy: cy, r: 175 });
      // 中心の集まり: 偏りなしは丸く、偏って流れ込むと流れの向きに伸びた楕円（形のゆがみを絵で示す）。
      var coreRot = 0, coreRx = 30, coreRy = 30;
      var strong = pn.strength === "strong";
      var wd = strong ? 7 : 3.4;
      var hs = strong ? 22 : 13;
      if (pn.pattern === "along_line") {
        var ang = -0.38;
        var c0 = Math.cos(ang), s0 = Math.sin(ang);
        coreRot = ang * 180 / Math.PI; coreRx = strong ? 48 : 40; coreRy = strong ? 20 : 24;
        p.add(g, "line", { "class": "pp-filament", x1: n1(cx - c0 * 175), y1: n1(cy - s0 * 175), x2: n1(cx + c0 * 175), y2: n1(cy + s0 * 175) });
        // 線に沿って両側から、矢印を数珠つなぎに（流れの向きが線の向きと一致して見える）。
        var per = strong ? 2 : 1;
        var seg = (166 - 54) / per;
        hs = strong ? 19 : 13;
        for (var sd = -1; sd <= 1; sd += 2) {
          for (var a = 0; a < per; a++) {
            var r1 = 166 - a * seg, r2 = Math.max(coreRx + 10, r1 - seg + 8);
            p.arrow(g, cx + sd * c0 * r1, cy + sd * s0 * r1, cx + sd * c0 * r2, cy + sd * s0 * r2, { w: wd, head: hs, cls: "pp-flow", headCls: "pp-flow-head" });
          }
        }
      } else if (pn.pattern === "one_direction") {
        var nb = strong ? 5 : 3;
        coreRx = strong ? 48 : 40; coreRy = strong ? 20 : 24;
        for (var b = 0; b < nb; b++) {
          var dy = (b - (nb - 1) / 2) * (strong ? 21 : 26);
          var ex = cx - coreRx - 14 - Math.abs(dy) * 0.55;
          p.arrow(g, cx - 168, cy + dy * 1.25, ex, cy + dy * 0.62, { w: wd, head: hs, cls: "pp-flow", headCls: "pp-flow-head" });
        }
      } else {
        var na = strong ? 12 : 8;
        for (var k = 0; k < na; k++) {
          var an = k * Math.PI * 2 / na + 0.2;
          p.arrow(g, cx + Math.cos(an) * 158, cy + Math.sin(an) * 158, cx + Math.cos(an) * 52, cy + Math.sin(an) * 52, { w: wd, head: hs, cls: "pp-flow", headCls: "pp-flow-head" });
        }
      }
      var rot = "rotate(" + n1(coreRot) + " " + cx + " " + cy + ")";
      p.add(g, "ellipse", { "class": "pp-core-glow", cx: cx, cy: cy, rx: coreRx + 14, ry: coreRy + 14, transform: rot });
      p.add(g, "ellipse", { "class": "pp-core", cx: cx, cy: cy, rx: coreRx, ry: coreRy, transform: rot });
      p.label(pn.label, cx, 6, { key: key, ay: "t", fs: 21, w: 400, cls: "pp-lbl-strong" });
      // 中心と効果の文は札の題と同じ部品（枠は題にだけ付け、ここは濃さだけが変わる）。
      p.label(pn.center_label, cx, cy + 186 + 4, { key: key, ay: "t", fs: 19, w: 400, cls: "pp-lbl-center pp-lbl-in" });
      if (pn.effect_label) p.label(pn.effect_label, cx, cy + 186 + 38, { key: key, ay: "t", fs: 19, w: 420, cls: "pp-lbl-effect pp-lbl-in" });
    }
    return p.finish(plate);
  }

  // ---- 10. rescaled_ruler: 同じ幅を 2 つの単位で ------------------------------

  function renderRescaledRuler(spec, plate) {
    var rulers = arr(spec.rulers);
    need(rulers.length >= 1);
    // つまみの説明が下で切れないよう、説明の行数から絵の高さを決める。
    var linkLines = Math.max(1, Math.ceil(textUnits(spec.link_label) * 16 / (170 * 0.85)));
    var h = Math.max(360, Math.ceil(272 + 36 + linkLines * 16 * 1.4 + 16));
    var p = newPic(h, "rescaled_ruler");
    // 物差しの名前の列は名前の長さで広げる（「毎エイ/チ」のように泣き別れさせない）。
    var nameW = 0;
    for (var nw = 0; nw < rulers.length; nw++) nameW = Math.max(nameW, textUnits(isObj(rulers[nw]) ? rulers[nw].label : "") * 19);
    var RX0 = Math.max(210, Math.min(330, Math.ceil(nameW) + 44)), RX1 = 830, BW = 220, MID = (RX0 + RX1) / 2;
    var ys = [96, 276];
    var vary = [];
    for (var i = 0; i < Math.min(2, rulers.length); i++) {
      var ru = rulers[i];
      need(isObj(ru));
      var y = ys[i];
      var key = "rulers/" + i;
      var g = p.part(key, ru.role, "pp-ruler pp-hbo");
      p.add(g, "rect", { "class": "pp-ruler-body pp-hb", x: RX0, y: y - 20, width: RX1 - RX0, height: 40, rx: 4 });
      p.avoid(RX0, y - 50, RX1, y + 52);
      for (var t = 0; t * 20 <= RX1 - RX0; t++) {
        var tx = RX0 + t * 20;
        var long = t % 5 === 0;
        p.add(g, "line", { "class": "pp-ruler-tick", x1: tx, y1: y - 20, x2: tx, y2: y - 20 + (long ? 18 : 9) });
      }
      var varies = ru.state === "varies";
      if (varies) {
        vary.push({ y: y, g: g });
        // 伸びた姿（広く・背の高い輪郭）と縮んだ姿（狭い輪郭）を、帯と高さを変えて重ねる。
        p.add(g, "rect", { "class": "pp-ghost", x: MID - BW * 0.78, y: y - 31, width: BW * 1.56, height: 62, rx: 6 });
        p.add(g, "rect", { "class": "pp-ghost pp-ghost-in", x: MID - BW * 0.32, y: y - 25, width: BW * 0.64, height: 50, rx: 4 });
        // 端が「縮んだ姿」と「伸びた姿」のあいだを動く（両向きの矢印）。
        p.arrow(g, MID + BW * 0.32, y + 42, MID + BW * 0.78, y + 42, { w: 3.4, head: 12, both: true });
        p.arrow(g, MID - BW * 0.32, y + 42, MID - BW * 0.78, y + 42, { w: 3.4, head: 12, both: true });
      }
      p.add(g, "rect", { "class": "pp-span", x: MID - BW / 2, y: y - 20, width: BW, height: 40 });
      // 幅の括弧
      var by = y - 44;
      p.add(g, "path", { "class": "pp-sk pp-nofill pp-bracket", d: "M" + (MID - BW / 2) + " " + (by + 10) + " L" + (MID - BW / 2) + " " + by + " L" + (MID + BW / 2) + " " + by + " L" + (MID + BW / 2) + " " + (by + 10) });
      p.label(ru.label, RX0 - 16, y, { key: key, role: ru.role, ax: "r", ay: "m", fs: 19, w: RX0 - 24, cls: "pp-lbl-strong" });
      if (i === 0 && spec.span_label) p.label(spec.span_label, MID, by - 8, { key: key, role: ru.role, ay: "b", fs: 18, w: 300, cls: "pp-lbl-strong" });
    }
    // つまみ
    if (spec.link_label || vary.length) {
      var lg = p.part("link", "neutral", "pp-knob pp-hbo");
      var kx = 900, ky = vary.length ? vary[0].y - 4 : 186;
      p.add(lg, "path", { "class": "pp-knob-arc", d: "M" + (kx - 38) + " " + (ky - 10) + " A40 40 0 0 1 " + (kx + 30) + " " + (ky - 28) });
      p.head(lg, kx + 34, ky - 24, 0.65, 12, "pp-knob-head");
      p.add(lg, "circle", { "class": "pp-knob pp-hb", cx: kx, cy: ky, r: 27 });
      p.add(lg, "line", { "class": "pp-knob-grip", x1: kx, y1: ky, x2: kx + 13, y2: ky - 20 });
      for (var v = 0; v < vary.length; v++) {
        p.add(lg, "path", { "class": "pp-link-line", d: "M" + (kx - 27) + " " + ky + " Q" + (MID + BW) + " " + (vary[v].y - 80) + " " + n1(MID + BW * 0.78) + " " + (vary[v].y - 24) });
      }
      // つまみの説明は図の中に収まる側へ（下で切れない）。
      p.avoid(kx - 40, ky - 44, kx + 44, ky + 30);
      p.place(spec.link_label, [
        [kx, ky + 36, "c", "t"], [kx, ky - 52, "c", "b"], [kx - 44, ky, "r", "m"], [kx + 5, h - 4, "c", "b"]
      ], { key: "link", fs: 16, w: 170, cls: "pp-lbl-strong" });
    }
    return p.finish(plate);
  }

  // ---- 11. mix_separate: 混ざって、分ける ------------------------------------

  function renderMixSeparate(spec, plate) {
    var sources = arr(spec.sources);
    var outputs = arr(spec.outputs);
    need(sources.length >= 1 && outputs.length >= 1);
    var ns = sources.length, no = outputs.length;
    var SP = 118, OUTSP = 112;
    var GH = Math.max(150, (no - 1) * OUTSP + 90);
    var half = Math.max(GH / 2, (Math.max(ns, no) - 1) * SP / 2 + 34);
    var CY = Math.max(110, 64 + half);
    var h = Math.ceil(CY + half + 26);
    var p = newPic(h, "mix_separate");
    var MX = 330, SX = 600, GW = 120;
    var stripeH = Math.max(12, Math.min(18, 54 / ns));
    var bandH = stripeH * ns + 10;
    var boxH = function (text, w) { return Math.max(58, Math.ceil(textUnits(text) * 18 / ((w - 20) * 0.85)) * 25 + 18); };
    var stripeY = function (j) { return CY - bandH / 2 + 5 + stripeH * (j + 0.5); };
    // 源: 箱から、それぞれの色の流れが束の自分の縞へ入る。
    for (var i = 0; i < ns; i++) {
      var s = sources[i];
      need(isObj(s));
      var y = CY + (i - (ns - 1) / 2) * SP;
      var bh = boxH(s.label, 180);
      var g = p.part("sources/" + i, s.role, "pp-source");
      var sy = stripeY(i);
      p.add(g, "path", { "class": "pp-sk pp-nofill pp-stream", style: "stroke-width:" + n1(stripeH) + "px", d: "M200 " + n1(y) + " C270 " + n1(y) + " 270 " + n1(sy) + " " + MX + " " + n1(sy) });
      p.add(g, "rect", { "class": "pp-fkb pp-sk pp-box", x: 20, y: n1(y - bh / 2), width: 180, height: n1(bh), rx: 12 });
      p.label(s.label, 110, y, { key: "sources/" + i, role: s.role, fs: 18, w: 160, cls: "pp-lbl-strong pp-lbl-in", noBox: true });
    }
    // 混ざった帯: 源の色の縞を 1 本に束ね、帯（バンド）で縛る。
    var mg = p.part("mixed", "neutral", "pp-mixed");
    var clipM = p.uid("mix");
    var cpm = p.add(p.defs, "clipPath", { id: clipM });
    p.add(cpm, "rect", { x: MX, y: n1(CY - bandH / 2), width: SX - MX + 12, height: n1(bandH), rx: n1(bandH / 2) });
    var sg = p.add(mg, "g", { "clip-path": "url(#" + clipM + ")" });
    p.add(sg, "rect", { "class": "pp-mix-band", x: MX, y: n1(CY - bandH / 2), width: SX - MX + 12, height: n1(bandH) });
    for (var j = 0; j < ns; j++) {
      var sgr = p.add(sg, "g", { "class": roleClass(sources[j].role) });
      p.add(sgr, "rect", { "class": "pp-fk pp-mix-stripe", x: MX, y: n1(stripeY(j) - stripeH / 2), width: SX - MX + 12, height: n1(stripeH) });
    }
    for (var t = 0; t < 3; t++) {
      var tx = MX + 60 + t * ((SX - MX - 90) / 2);
      p.add(mg, "rect", { "class": "pp-mix-tie", x: n1(tx), y: n1(CY - bandH / 2 - 5), width: 9, height: n1(bandH + 10), rx: 3 });
    }
    p.add(mg, "rect", { "class": "pp-mix-edge", x: MX, y: n1(CY - bandH / 2), width: SX - MX + 12, height: n1(bandH), rx: n1(bandH / 2) });
    p.avoid(MX, CY - bandH / 2 - 6, SX + 12, CY + bandH / 2 + 6);
    p.place(spec.mixed_label, [[(MX + SX) / 2, CY - bandH / 2 - 14, "c", "b"], [(MX + SX) / 2, CY + bandH / 2 + 14, "c", "t"]], { key: "mixed", fs: 18, w: 260, cls: "pp-lbl-strong" });
    // 仕分けの門: 入口 1 つ、出口は出力の数だけ。中の線は出力の色で、入口からどの出口へ行くかを示す。
    var gx0 = SX + 12, gx1 = gx0 + GW, gy0 = CY - GH / 2, gy1 = CY + GH / 2;
    var outY = function (k) { return CY + (k - (no - 1) / 2) * OUTSP; };
    var gate = p.part("separator", "neutral", "pp-separator pp-hbo");
    p.add(gate, "rect", { "class": "pp-gate-body pp-hb", x: gx0, y: n1(gy0), width: GW, height: n1(GH), rx: 10 });
    for (var k = 0; k < no; k++) {
      var o = outputs[k];
      need(isObj(o));
      var rem = o.kind === "remainder";
      var rg = p.add(gate, "g", { "class": roleClass(o.role) });
      var oy = outY(k);
      p.add(rg, "path", { "class": "pp-sk pp-nofill pp-route" + (rem ? " pp-route-rem" : ""), d: "M" + (gx0 + 4) + " " + CY + " C" + (gx0 + 60) + " " + CY + " " + (gx1 - 60) + " " + n1(oy) + " " + (gx1 - 2) + " " + n1(oy) });
      if (k > 0) {
        var wy = (outY(k - 1) + oy) / 2;
        p.add(gate, "line", { "class": "pp-gate-wall", x1: gx1 - 46, y1: n1(wy), x2: gx1, y2: n1(wy) });
      }
      p.add(gate, "rect", { "class": "pp-gate-hole", x: gx1 - 3, y: n1(oy - 11), width: 6, height: 22 });
    }
    p.add(gate, "rect", { "class": "pp-gate-hole", x: gx0 - 3, y: n1(CY - bandH / 2), width: 6, height: n1(bandH) });
    p.avoid(gx0 - 4, gy0 - 4, gx1 + 4, gy1 + 4);
    p.label(spec.separator_label, (gx0 + gx1) / 2, gy0 - 10, { key: "separator", ay: "b", fs: 17, w: 260, cls: "pp-lbl-strong" });
    // 出口から出力の箱へ（出力の役割色。remainder は点線）。
    for (var m = 0; m < no; m++) {
      var out = outputs[m];
      var remm = out.kind === "remainder";
      var oyy = outY(m);
      var obh = boxH(out.label, 190);
      var og = p.part("outputs/" + m, out.role, "pp-output" + (remm ? " pp-remainder" : ""));
      p.add(og, "path", { "class": "pp-sk pp-nofill pp-stream pp-stream-out" + (remm ? " pp-stream-rem" : ""), d: "M" + (gx1 + 4) + " " + n1(oyy) + " L" + 794 + " " + n1(oyy) });
      p.head(og, 794, oyy, 0, 16, remm ? "pp-fk pp-head-rem" : "pp-fk");
      p.add(og, "rect", { "class": remm ? "pp-box pp-box-rem" : "pp-fkb pp-sk pp-box pp-box-kept", x: 800, y: n1(oyy - obh / 2), width: 190, height: n1(obh), rx: 12 });
      p.label(out.label, 895, oyy, { key: "outputs/" + m, role: out.role, fs: 18, w: 170, cls: (remm ? "" : "pp-lbl-strong") + " pp-lbl-in", noBox: true });
    }
    return p.finish(plate);
  }

  // ---- 12. scale_layers: 大きな波と小さな構造 ---------------------------------

  function renderScaleLayers(spec, plate) {
    // 下に「同じ帯を遠くから見た細い帯」（広い範囲のゆるやかな濃淡）と拡大鏡を足し、上の絵がその一部を
    // 拡大した 2 段の絵にする。上の絵の高さは従来どおり 460。
    var MH = 460, h = 582;
    var p = newPic(h, "scale_layers");
    var X0 = 40, X1 = 960;
    var wy = function (x) { return 215 + 74 * Math.sin(2 * Math.PI * (x - X0) / 620 + 0.35); };
    var pts = [];
    for (var x = X0; x <= X1; x += 5) pts.push([x, wy(x)]);
    var smallG = p.part("small", "neutral", "pp-small");
    var eddies = spec.small !== "clumps";
    var rand = rng(PIC_SEED + 5);
    var spots = [];
    var k = 0;
    for (var sx = X0 + 46; sx <= X1 - 30; sx += 58) {
      var cx = sx + (rand() - 0.5) * 14;
      var side = k % 2 ? 1 : -1;
      var cy = wy(cx) + side * (30 + rand() * 8);
      spots.push({ x: cx, y: cy, side: side });
      k++;
      if (eddies) {
        var r = 15 + rand() * 5;
        var a0 = rand() * 6.28, a1 = a0 + 4.9;
        var arc = [];
        for (var t = a0; t <= a1; t += 0.18) {
          var rr = r * (0.45 + 0.55 * (t - a0) / (a1 - a0));
          arc.push([cx + Math.cos(t) * rr, cy + Math.sin(t) * rr]);
        }
        p.add(smallG, "path", { "class": "pp-eddy", d: pathD(arc) });
        var la = arc[arc.length - 1], lb = arc[arc.length - 2];
        p.head(smallG, la[0], la[1], Math.atan2(la[1] - lb[1], la[0] - lb[0]), 9, "pp-eddy-head");
      } else {
        var nd = 8 + Math.floor(rand() * 5);
        for (var d = 0; d < nd; d++) {
          var ang = rand() * 6.28, rd = Math.sqrt(rand()) * 15;
          p.add(smallG, "circle", { "class": "pp-clump", cx: n1(cx + Math.cos(ang) * rd), cy: n1(cy + Math.sin(ang) * rd), r: 3.8 });
        }
      }
      p.avoid(cx - 22, cy - 22, cx + 22, cy + 22);
    }
    var lg = p.part("large", "neutral", "pp-large");
    p.add(lg, "path", { "class": "pp-wave", d: pathD(pts) });
    p.avoidPath(pts, 10);
    var win = null;
    if (spec.window) {
      var wg = p.part("window", "neutral", "pp-window");
      var w0 = 400, w1 = 620;
      var mn = Infinity, mx = -Infinity;
      for (var q = w0; q <= w1; q += 5) { mn = Math.min(mn, wy(q)); mx = Math.max(mx, wy(q)); }
      win = { x1: w0, x2: w1, y1: mn - 56, y2: mx + 56 };
      p.add(wg, "rect", { "class": "pp-window-box", x: w0, y: n1(win.y1), width: w1 - w0, height: n1(win.y2 - win.y1), rx: 14 });
      // 枠の中で平均すると、小さな構造がならされて大きな波だけが残る（太い淡い線）。
      var avg = [];
      for (var q2 = w0 + 8; q2 <= w1 - 8; q2 += 5) avg.push([q2, wy(q2)]);
      p.add(wg, "path", { "class": "pp-window-avg", d: pathD(avg) });
      p.avoid(w0, win.y1, w1, win.y1 + 4);
      p.avoid(w0, win.y2 - 4, w1, win.y2);
      p.place(spec.window_label, [[(w0 + w1) / 2, win.y1 - 8, "c", "b"], [(w0 + w1) / 2, win.y2 + 8, "c", "t"]], { key: "window", fs: 18, w: 300, cls: "pp-lbl-strong" });
    }
    var effFrom = null, effTo = null;
    if (spec.effect === "small_to_large") {
      var eg = p.part("effect", "neutral", "pp-effect");
      // 始点: 波の下側の小さな構造 3 つを点線の枠で「群れ」として囲む（枠の中、無ければ中央付近）。
      var below = [];
      for (var e = 0; e < spots.length; e++) {
        var sp = spots[e];
        var inWin = win ? sp.x > win.x1 + 6 && sp.x < win.x2 - 6 : sp.x > 330 && sp.x < 640;
        if (inWin && sp.side > 0) below.push(sp);
      }
      if (!below.length) {
        for (var e2 = 0; e2 < spots.length; e2++) if (spots[e2].side > 0 && spots[e2].x > 300 && spots[e2].x < 700) below.push(spots[e2]);
      }
      if (!below.length) below.push(spots[Math.floor(spots.length / 2)]);
      var gx1 = Infinity, gx2 = -Infinity, gy1 = Infinity, gy2 = -Infinity;
      for (var b2 = 0; b2 < below.length; b2++) {
        gx1 = Math.min(gx1, below[b2].x - 26); gx2 = Math.max(gx2, below[b2].x + 26);
        gy1 = Math.min(gy1, below[b2].y - 24); gy2 = Math.max(gy2, below[b2].y + 26);
      }
      if (win) {
        // 平均する枠があれば、その枠を群れとして使う（点線の枠を二重にしない）。
        gx1 = win.x1; gx2 = win.x2; gy1 = win.y1; gy2 = win.y2;
      } else {
        p.add(eg, "rect", { "class": "pp-effect-group", x: n1(gx1), y: n1(gy1), width: n1(gx2 - gx1), height: n1(gy2 - gy1), rx: 16 });
      }
      // 終点: 大きな波の上の 1 点（輪の印）。枠の右の、波の谷の手前。
      var tx = Math.min(X1 - 70, gx2 + 150);
      var ty = wy(tx);
      effFrom = [gx2 - 6, gy2 - 10];
      effTo = [tx, ty + 14];
      p.curveArrow(eg, effFrom[0], effFrom[1], (effFrom[0] + tx) / 2 + 20, Math.max(effFrom[1], ty) + 70, effTo[0], effTo[1], { w: 6, head: 20, cls: "pp-effect-line pp-nofill", headCls: "pp-effect-head" });
      p.add(eg, "circle", { "class": "pp-effect-target", cx: n1(tx), cy: n1(ty), r: 11 });
      p.avoid(gx1, gy1, gx2, gy2);
      p.avoid(effFrom[0], Math.min(effFrom[1], ty), tx + 12, Math.max(effFrom[1], ty) + 52);
    }
    p.place(spec.large_label, [
      [X0 + 6, 10, "l", "t"], [X1 - 6, 10, "r", "t"], [X0 + 6, MH - 10, "l", "b"]
    ], { key: "large", fs: 21, w: 380, cls: "pp-lbl-strong", from: [X0 + 110, wy(X0 + 110)], leader: true, leaderParent: lg });
    var zs = spots[2] || spots[0];
    p.place(spec.small_label, [
      [X0 + 6, MH - 10, "l", "b"], [zs.x, zs.y + 60, "c", "t"], [X1 - 6, MH - 10, "r", "b"]
    ], { key: "small", fs: 18, w: 320, cls: "pp-lbl-strong", from: [zs.x, zs.y + (zs.side > 0 ? 20 : -20)], leader: true, leaderParent: smallG });
    if (effFrom) {
      // 文は矢印のふくらみの下に沿わせる（矢印の中ほどの真下）。
      var midx = (effFrom[0] + effTo[0]) / 2 + 10, midy = Math.max(effFrom[1], effTo[1]) + 44;
      p.place(spec.effect_label, [
        [midx, midy + 8, "c", "t"], [midx + 30, midy + 8, "l", "t"], [midx - 30, midy + 8, "r", "t"], [X1 - 6, MH - 10, "r", "b"]
      ], { key: "effect", fs: 18, w: 440, cls: "pp-lbl-strong pp-lbl-effectline" });
    }
    // 遠くから見た帯: 大きな波の高さを濃さに置き換えた細い帯（大きな波のキー）。小さな塊はここでは見えない。
    var SY = 512, SH = 46;
    var strip = p.part("large", "neutral", "pp-large pp-strip");
    var cols = 90;
    for (var sc = 0; sc < cols; sc++) {
      var xs = X0 + (X1 - X0) * sc / cols, xm = xs + (X1 - X0) / cols / 2;
      var v = (wy(xm) - 141) / 148;
      p.add(strip, "rect", { "class": "pp-strip-cell", x: n1(xs), y: SY, width: n1((X1 - X0) / cols + 0.6), height: SH, "fill-opacity": n1((0.1 + 0.55 * (1 - v)) * 100) / 100 });
    }
    p.add(strip, "rect", { "class": "pp-panel-edge", x: X0, y: SY, width: X1 - X0, height: SH, rx: 4 });
    // 拡大鏡: 帯の一部を囲み、上の絵の左右の端へ広がる線（上の絵がこの一部の拡大）。
    var lx0 = 430, lx1 = 570;
    var lens = p.add(p.svg, "g", { "class": "pp-lens" });
    p.add(lens, "path", { "class": "pp-lens-ray", d: "M" + lx0 + " " + SY + " L" + (X0 + 4) + " " + (MH - 4) + " M" + lx1 + " " + SY + " L" + (X1 - 4) + " " + (MH - 4) });
    p.add(lens, "rect", { "class": "pp-lens-frame", x: lx0, y: SY - 6, width: lx1 - lx0, height: SH + 12, rx: 10 });
    p.add(lens, "line", { "class": "pp-lens-handle", x1: lx1 - 6, y1: SY + SH + 4, x2: lx1 + 22, y2: SY + SH + 26 });
    return p.finish(plate);
  }

  // 見出しのアイコン（scene の部品）は space / matter の型も使う。
  K.drawIcon = drawIcon;

  PP.registerPicture("scene", renderScene, { group: "chart", wide: false });
  PP.registerPicture("peaks", renderPeaks, { group: "chart", wide: false });
  PP.registerPicture("plane_regions", renderPlaneRegions, { group: "chart", wide: false });
  PP.registerPicture("elimination", renderElimination, { group: "chart", wide: true });
  PP.registerPicture("scatter_pair", renderScatterPair, { group: "chart", wide: false });
  PP.registerPicture("dist_shape", renderDistShape, { group: "chart", wide: false });
  PP.registerPicture("curve_window", renderCurveWindow, { group: "chart", wide: false });
  PP.registerPicture("fraction_bars", renderFractionBars, { group: "chart", wide: false });
  PP.registerPicture("inflow", renderInflow, { group: "chart", wide: false });
  PP.registerPicture("rescaled_ruler", renderRescaledRuler, { group: "chart", wide: false });
  PP.registerPicture("mix_separate", renderMixSeparate, { group: "chart", wide: false });
  PP.registerPicture("scale_layers", renderScaleLayers, { group: "chart", wide: false });
})(typeof window !== "undefined" ? window : this);
