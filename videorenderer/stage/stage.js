/*
 * video-renderer の舞台の操作（論文の図解の動画 §17.2・§17.6）。server.py が Playwright から呼ぶ。
 *
 *   window.Stage.show(plate, beats, beatIndex, meta) -> Promise（描画・KaTeX・フォントの用意ができたら解決）
 *   window.Stage.title(title, subtitle)              -> Promise（冒頭の札）
 *   window.Stage.keyReport(plate)                    -> 描いた図の data-pp-key の一覧（結合テスト用）
 *
 * 図は共有レンダラ PaperPlates.render で描く（複製を書かない）。入力の文字は textContent で置き、
 * HTML として解釈しない（数式は paper-plates.js の中で KaTeX を通る）。
 */
(function (root) {
  "use strict";

  var doc = root.document;

  function byId(id) { return doc.getElementById(id); }
  function str(v) { return v == null ? "" : String(v); }

  function settle() {
    // フォント（Noto CJK・KaTeX）の読み込みと、2 フレームぶんのレイアウトを待つ。
    var fonts = doc.fonts && doc.fonts.ready ? doc.fonts.ready : Promise.resolve();
    return fonts.then(function () {
      return new Promise(function (resolve) {
        root.requestAnimationFrame(function () { root.requestAnimationFrame(function () { resolve(true); }); });
      });
    });
  }

  // 図を舞台に収める（収まらなければ縮め、小さい図は MAX_SCALE まで広げる）。
  var MAX_SCALE = 1.25;
  function fit() {
    var viewport = byId("st-viewport");
    var plate = byId("st-plate");
    var board = plate.querySelector(".pp-board");
    plate.style.transform = "translateX(-50%)";
    if (board) board.style.minHeight = "";
    var availW = viewport.clientWidth - 8;
    var availH = viewport.clientHeight - 16;
    var w = plate.scrollWidth || 1;
    var h = plate.scrollHeight || 1;
    var s = Math.min(MAX_SCALE, availW / w, availH / h);
    // 図が枠より低ければ、図の板を伸ばして枠の高さを使い切る（中身は CSS で縦の中央に置く。
    // 文の箱の型は区画そのものが伸びる）。
    if (board) {
      var spare = availH / s - h;
      if (spare > 4) board.style.minHeight = Math.floor(board.offsetHeight + spare) + "px";
    }
    plate.style.transform = "translateX(-50%) scale(" + s.toFixed(4) + ")";
    return s;
  }

  // 絵の型の図: 絵の縦横比から図の幅を決め、絵そのものが舞台の幅か高さのどちらかいっぱいになるようにする。
  // 図の題・凡例・説明の帯など絵以外の高さ（oh）と横の余白（ow）を測り、残りを絵に渡す（2 回で収束）。
  // 題を 1 行に収める（26px から 1px ずつ下げて 20px まで）。入らなければ 2 行に折る。
  function fitTitle() {
    var t = byId("st-plate").querySelector(".pp-title");
    if (!t) return;
    t.className = t.className.replace(/\s*st-title-2/g, "");
    for (var fs = 26; fs >= 20; fs--) {
      t.style.fontSize = fs + "px";
      if (t.scrollWidth <= t.clientWidth + 1) return;
    }
    t.style.fontSize = "22px";
    t.className += " st-title-2";
  }

  // 一般的な説明の帯: 3 行に収まるまで字を 15px から 13px へ縮める（それでも入らないときだけ 3 行で切れる）。
  function fitGeneral() {
    var t = byId("st-plate").querySelector(".pp-general-text");
    if (!t) return;
    for (var fs = 17; fs >= 15; fs--) {
      t.style.fontSize = fs + "px";
      if (t.scrollHeight <= t.clientHeight + 1) return;
    }
  }

  function fitPicture() {
    var viewport = byId("st-viewport");
    var plate = byId("st-plate");
    var svg = plate.querySelector("svg.pp-pic-svg");
    if (!svg) return fit();
    plate.style.transform = "translateX(-50%)";
    var board = plate.querySelector(".pp-board");
    if (board) board.style.minHeight = "";
    var availW = viewport.clientWidth - 8;
    var availH = viewport.clientHeight - 6;
    // 縦長の絵（縦 ÷ 横 > 0.5）に一般的な説明の帯があるときは、帯を絵の下ではなく右の列に置く（縦の余白を
    // 絵に回す。横は 16:9 の舞台で余っている）。
    plate.className = plate.className.replace(/\s*st-side-note/g, "");
    var vb = svg.viewBox && svg.viewBox.baseVal;
    if (vb && vb.width && vb.height / vb.width > 0.5 && plate.querySelector(".pp-general")) plate.className += " st-side-note";
    // 幅いっぱいから測り始める（狭い幅で測ると題・説明の帯が折れて絵以外が高く見え、絵がさらに縮む悪循環になる）。
    plate.style.width = Math.floor(availW) + "px";
    for (var it = 0; it < 4; it++) {
      fitTitle();
      fitGeneral();
      var sw = svg.getBoundingClientRect().width || 1, sh = svg.getBoundingClientRect().height || 1;
      var ow = plate.offsetWidth - sw, oh = plate.scrollHeight - sh;
      var target = Math.min(availW - ow, (availH - oh) * sw / sh);
      plate.style.width = Math.max(560, Math.floor(target + ow)) + "px";
    }
    fitTitle();
    fitGeneral();
    var s = Math.min(1, availW / (plate.scrollWidth || 1), availH / (plate.scrollHeight || 1));
    plate.style.transform = "translateX(-50%) scale(" + s.toFixed(4) + ")";
    // 横長の絵で縦が余るときは、図の板を枠の高さまで伸ばし、絵を板の縦の中央に置く（下が大きく空かない。
    // 題は上に残る）。
    if (board) {
      var spareP = availH / s - (plate.scrollHeight || 0);
      if (spareP > 8) board.style.minHeight = Math.floor(board.offsetHeight + spareP) + "px";
    }
    // 絵に重ねた札（overlay）は図の幅が決まってから置き直す。強調の印（data-pp-key の付いた札・ピン）が
    // 入れ替わるので、呼び出し側（show）が applyBeat を掛け直す。
    if (root.PaperPlates.layoutOverlays) root.PaperPlates.layoutOverlays(plate, true);
    return s;
  }

  // 出所ラベル・承認前の事実文・復元の印・論文の節を、図の上部から下部の小さな帯へ移す（§3: 上部は
  // 構成の札 + 題だけ）。要素は共有レンダラが作ったものをそのまま移す（文字を作り直さない）。
  // 下端の帯は 1 行に収める（右端で文字が切れない）。未確認の表示・復元式の表示は全部見せ、
  // 入らなければ論文の題を隠し、それでも入らなければ字を 1 段小さくする（節名は CSS で「…」）。
  function fitFoot() {
    var foot = byId("st-foot"), prov = byId("st-prov");
    if (!foot || !prov) return;
    foot.className = foot.className.replace(/\s*st-foot-(tight|small|nosrc|wrap)/g, "");
    function over() { return prov.scrollWidth > prov.clientWidth + 1 || foot.scrollWidth > foot.clientWidth + 1; }
    // 入らない分は、論文の節名 → 論文の題の順に落とし、それでも入らなければ 2 行に折る（字は 14px のまま）。
    if (over()) foot.className += " st-foot-nosrc";
    if (over()) foot.className += " st-foot-tight";
    if (over()) foot.className += " st-foot-wrap";
  }

  function moveProvenance(host) {
    var band = byId("st-prov");
    while (band.firstChild) band.removeChild(band.firstChild);
    var sel = [".pp-label", ".pp-reconstructed", ".pp-unreviewed", ".pp-sources"];
    for (var i = 0; i < sel.length; i++) {
      var nodes = host.querySelectorAll(sel[i]);
      for (var j = 0; j < nodes.length; j++) band.appendChild(nodes[j]);
    }
    var meta = host.querySelector(".pp-plate-meta");
    if (meta && !meta.childNodes.length && meta.parentNode) meta.parentNode.removeChild(meta);
  }

  function setCaption(text) {
    var cap = byId("st-caption");
    while (cap.firstChild) cap.removeChild(cap.firstChild);
    var t = str(text).replace(/^\s+|\s+$/g, "");
    if (!t) return;
    var span = doc.createElement("span");
    span.className = "st-caption-text";
    // 字幕の中の Λ_b・R_D なども添字で描く（共有レンダラの appendSubSup。文字は textContent で置く）。
    if (root.PaperPlates && root.PaperPlates.appendSubSup) root.PaperPlates.appendSubSup(span, t);
    else span.textContent = t;
    cap.appendChild(span);
    // 字幕の帯は常に 2 行ぶんの高さ（図の領域の高さを文で変えない）。2 行に収まらない長い文は
    // 文字を一段ずつ小さくして収める。
    var sizes = [26, 24, 22, 20, 18, 16];
    for (var i = 0; i < sizes.length; i++) {
      span.style.fontSize = sizes[i] + "px";
      var lh = sizes[i] * 1.5;
      if (span.scrollHeight <= lh * 2 + 2) break;
    }
  }

  function show(plate, beats, beatIndex, meta) {
    meta = meta || {};
    byId("st-title").hidden = true;
    var host = byId("st-plate");
    var list = beats instanceof Array ? beats : [];
    var idx = parseInt(beatIndex, 10);
    if (!(idx >= 0)) idx = -1;
    // 文の箱の型は舞台の幅いっぱいの段組みで描く（文字を大きくしても行が短くなりすぎない）。
    var isPicture = root.PaperPlates.isPictureType && root.PaperPlates.isPictureType(String(plate && plate.plate_type || ""));
    host.className = "st-plate" + (isPicture ? " st-plate-picture" : " st-plate-text");
    host.style.width = "";
    // 絵の型は 16:9 の舞台に合わせて「wide」（2 段の絵を横に並べられる型は横並び）で描く。学習画面は従来どおり。
    root.PaperPlates.render(host, [plate], { labels: true, legend: true, layout: isPicture ? "wide" : "" });
    // 図の番号は動画全体の並びで数える（1 枚だけ描くと全部「図 1」になるため、
    // 共有レンダラの番号付けの規則 PaperPlates.figureNumbers を全体の並びに当てて差し替える）。
    var no = host.querySelector(".pp-fig-no");
    var nums = meta.plateTypes instanceof Array
      ? root.PaperPlates.figureNumbers(meta.plateTypes.map(function (t, i) { return { plate_type: t, order: i }; }))
      : null;
    var figNo = nums && meta.index >= 0 ? nums[meta.index] : null;
    if (no && figNo === 0 && no.parentNode) no.parentNode.removeChild(no);
    else if (no && figNo > 0) no.textContent = "図 " + figNo;
    moveProvenance(host);
    root.PaperPlates.applyBeat(host, list, list.length ? idx : -1);
    var beat = idx >= 0 && list[idx] ? list[idx] : null;
    setCaption(beat ? beat.text : (list.length ? "" : str(meta.fallbackCaption)));
    var counter = byId("st-counter");
    counter.textContent = meta.count > 0 ? (Number(meta.index) + 1) + " / " + Number(meta.count) : "";
    byId("st-doc").textContent = str(meta.docTitle);
    fitFoot();
    var fitter = isPicture ? fitPicture : fit;
    var reBeat = function () { root.PaperPlates.applyBeat(host, list, list.length ? idx : -1); };
    return settle().then(function () { fitter(); reBeat(); return settle(); }).then(function () {
      var sc = fitter();
      reBeat();
      return { scale: sc };
    });
  }

  function title(main, subtitle) {
    var box = byId("st-title");
    byId("st-title-kicker").textContent = "論文の図解";
    byId("st-title-main").textContent = str(main);
    byId("st-title-sub").textContent = str(subtitle);
    box.hidden = false;
    setCaption("");
    byId("st-counter").textContent = "";
    return settle();
  }

  function keyReport(plate) {
    var host = byId("st-plate");
    var isPicture = root.PaperPlates.isPictureType && root.PaperPlates.isPictureType(String(plate && plate.plate_type || ""));
    root.PaperPlates.render(host, [plate], { labels: true, legend: true, layout: isPicture ? "wide" : "" });
    var nodes = host.querySelectorAll("[data-pp-key]");
    var seen = {};
    var out = [];
    for (var i = 0; i < nodes.length; i++) {
      var k = nodes[i].getAttribute("data-pp-key");
      if (!seen[k]) { seen[k] = true; out.push(k); }
    }
    return out;
  }

  root.Stage = { show: show, title: title, keyReport: keyReport, fit: fit, fitPicture: fitPicture };
})(window);
