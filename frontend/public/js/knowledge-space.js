/*
 * 知識の空間（docs/features/knowledge_space_design.md §6・見本 docs/features/samples/knowledge_space.html）。
 *
 * ES5・window.KnowledgeSpace = { init({apiFetch, escHtml}), open({node, title, returnTo?}), close() }。
 * - いま立っている点と、その 1 つ先（と 2 つ先の少数の予告）だけを描く（KS2）。移動のたびに
 *   GET /admin/knowledge-space/neighborhood を 1 回だけ呼ぶ（直前の分は閉じるまでメモリに置く）。
 * - 種類・関係・濃さ・出所・凡例・上下の意味の文は、すべて DTO（legend / groups[].label / provenance_label /
 *   status_label / facts）から描く（KS5）。この JS が持つ日本語は操作の文と、読み込み・失敗の事実文だけ。
 *   種類ごとの色と形の表（キーは type）だけはここに持つ。
 * - 数を出さない（KS4）。まとまりの溢れは「ほかにもあります」とだけ言う。
 * - 動くのは移動のときだけ。prefers-reduced-motion では動かさない。ポーリングしない。
 * - 文字は textContent。数式（$…$）を含む名前は mathHtml（esc + window.EGMath）だけを通して innerHTML に入れる。
 * - 図の上に操作の部品を重ねない（通ってきた場所・まとめた表示に戻るは図の上の帯、凡例は図の下、
 *   対話の印は右の一覧の列の下端）。
 * - 声（docs/features/knowledge_space_voice_design.md）: 聞き取りは window.AdminVoiceChat.createLoop へ委譲する
 *   （エンジンは変えない）。決まった短い言葉（FIXED_PHRASES の 1 か所）は画面が処理し、それ以外は対話の 1 往復へ
 *   （response_mode: "spoken"）。操作は応答の action だけを実行し、needs_confirm なら確かめてから（KV3）。
 *   声から確定・承認・保存の API を呼ばない（KV1）。声と会話は保存しない（KV7。控えは利用者のクリップボードへ）。
 *   マイクは利用者が入れたときだけ入り、閉じる・上に別の画面・一定の間声が無い、で切る（KV10）。
 */
(function () {
  "use strict";

  var deps = { apiFetch: null, escHtml: null };

  // 種類ごとの色と形（キーは DTO の type。名前はここに持たない — legend.types から引く）。
  var STYLE = {
    field: { color: "#7fb7ff", shape: "hex" },
    strategy: { color: "#ffb86b", shape: "diamond" },
    method: { color: "#6fe0c0", shape: "circle" },
    equation: { color: "#c7a6ff", shape: "circle" },
    part: { color: "#f39ab8", shape: "circle" },
    paper: { color: "#e9e9f2", shape: "square" }
  };
  var FALLBACK_STYLE = { color: "#9aa6c0", shape: "circle" };
  var FILL_ALPHA = [0, 0.26, 0.6, 1];
  // DTO の level（0〜4）→ 高さ。同じ段の中の細かい上下は sub から決める（§3.1）。
  var LEVEL_HEIGHT = { 0: -1.9, 1: -1.0, 2: 0.0, 3: 1.2, 4: 2.25 };
  var SUB_OFFSET = { region: 0.25, concept: -0.25, family: 0.7, kind: 0.2, named: -0.35 };
  var RING_LEVELS = [2.25, 0.1, -1.9];

  var CAP1 = 12, FOCUS_CAP = 14, R1 = 3.1, R2 = 5.3, H = 1.15, DUR = 720;
  var TALK_HISTORY_TURNS = 8;
  // 聞き取りのまま声が無ければマイクを切る（KV10）。1 回きりのタイマーで、ポーリングではない。
  var VOICE_IDLE_OFF_MS = 90000;

  // 決まった短い言葉（設計書 §3.1・KV6）。発話全体を normalizePhrase した結果が一致したときだけ使う。
  // 表はここ 1 か所（操作の文なので KS5 の対象外）。順番の言葉は ORDINAL_RE で読む。
  var FIXED_PHRASES = {
    yes: ["はい", "うん", "ええ", "お願い", "おねがい", "お願いします", "おねがいします", "どうぞ", "それで"],
    no: ["いいえ", "いえ", "いや", "やめて", "やめ", "やめる", "キャンセル", "取り消して", "とりけして"],
    back: ["戻って", "もどって", "戻る", "もどる", "一つ前へ", "ひとつ前へ", "一つ前", "ひとつ前", "ひとつまえへ",
      "1つ前へ", "1つ前", "前へ", "前に戻って", "一つ戻って", "ひとつ戻って"],
    repeat: ["もう一度", "もういちど", "もう1度", "もう一回", "もういっかい", "もう1回", "繰り返して", "くりかえして"],
    stop: ["音声を終わる", "音声を終わって", "音声を終わります", "音声終わり", "音声を止めて", "音声を止める",
      "マイクを切って", "マイクを切る", "マイク切って", "マイクをオフ", "マイクオフ"]
  };
  var ORDINAL_RE = /^(一|二|三|四|ひと|ふた|みっ|よっ|1|2|3|4)(つ目|つめ|番目|番)(へ|に)?(移って|移る|うつって|行って|いって|開いて|ひらいて)?$/;
  var ORDINAL_NUM = { "一": 1, "ひと": 1, "1": 1, "二": 2, "ふた": 2, "2": 2, "三": 3, "みっ": 3, "3": 3, "四": 4, "よっ": 4, "4": 4 };
  // 語尾の揺れ（正規化で末尾から剥がす）。
  var PHRASE_TAILS = ["ください", "下さい", "くれる", "くれ", "です", "ね", "よ"];

  var T = {
    title: "知識の空間",
    hint: "ドラッグで回す ／ ホイールで寄る ／ 点か右の一覧を押すと、そこへ移る",
    close: "閉じる",
    trail: "通ってきた場所:",
    unfocus: "← まとめた表示に戻る",
    spread: "図で広げる",
    more: "ほかにもあります",
    bundleSuffix: "（ほか）",
    loading: "読み込み中…",
    openFailed: "この場所を開けませんでした（見つからないか、閲覧できません）。",
    loadFailed: "読み込みに失敗しました。時間をおいて開き直してください。",
    talk: "対話しながら探す",
    talkPlaceholder: "探したいことを書いてください",
    talkSend: "送る",
    talkFailed: "応答を取得できませんでした。",
    talkSearchFound: "語の重なる部品:",
    talkWelcomeA: "探したいことを書いてください。いま立っているのは「",
    talkWelcomeB: "」です。",
    talkSpreadSuffix: "を広げる",
    openGraph: "グラフレビューを開く",
    openPlates: "図解を見る",
    platesNone: "この論文の図解はまだありません。",
    platesFailed: "図解を取得できませんでした。",
    openCard: "カードを開く",
    openLibrary: "ナレッジライブラリで開く",
    openAtlas: "分野の地図で開く",
    libraryNote: "このエントリは『ナレッジライブラリ』タブで開けます。",
    atlasNote: "この場所は『分野の地図』タブで開けます。",
    strategyNote: "カードを開けませんでした。",
    stripFrom: "出発: ",
    stripNow: "いま: ",
    stripSep: " ／ ",
    searchLabel: "空間の中を名前で探す",
    searchPlaceholder: "名前で探す（例: くりこみ）",
    searchSend: "探す",
    searchHead: "見つかった点:",
    searchClose: "閉じる",
    searchLength: "探す言葉を 1〜200 字で入れてください。",
    searchFailed: "検索できませんでした。時間をおいてもう一度お試しください。",
    figPartial: "このまとまりの一部だけを図に出しています。図に出ていない点は右の一覧から開けます。",
    compareWith: "と並べて比べる",
    compareHead: "通ってきた論文と並べて比べる:",
    noteSep: ": ",
    voice: "🎤 音声",
    voiceStop: "⏹ 音声停止",
    voiceLabel: "声で話しかける（もう一度押すと止まります）",
    voiceUnsupported: "このブラウザは録音に対応していないため、音声は使えません。Chrome または Edge でお試しください。",
    voiceInsecure: "この画面が安全な接続（https か localhost）で開かれていないため、ブラウザがマイクを使わせません。音声は使えません。",
    voiceNotLoaded: "音声の部品を読み込めていないため、音声は使えません。ページを再読み込みしてください。",
    voiceStopped: "音声を止めました。",
    voiceOffWindow: "対話の窓を閉じたので、マイクを切りました。",
    voiceOffCovered: "上に別の画面が開いたので、マイクを切りました。もう一度話すときは 🎤 を押してください。",
    voiceOffIdle: "しばらく声が無かったので、マイクを切りました。もう一度話すときは 🎤 を押してください。",
    voiceHeardNothing: "聞き取れませんでした。もう一度どうぞ。",
    voiceInterruptTitle: "読み上げ中に押すと、読み上げを止めて聞き取りに戻ります",
    confirmYes: "はい",
    confirmNo: "いいえ",
    confirmCancelled: "取りやめました。",
    confirmStale: "応答を待つ間に場所が変わったので、この操作は実行しませんでした。",
    actionUnavailable: "この操作は、いまの画面では実行できませんでした。",
    arrivedSuffix: "に移りました。",
    destHint: "「一つ目へ」と言うと移れます。",
    noDest: "その順の行き先はありません。",
    nothingToRepeat: "まだ読み上げた返事がありません。",
    backNone: "戻る場所がありません。",
    readAsTitle: "読み違いのときは押してください。場所や説明を尋ねる発話として読み直します",
    mirrorHead: "言い直し",
    copy: "この会話を控える",
    copied: "この会話をクリップボードに写しました（サーバには送っていません）。",
    copyFailed: "この環境ではクリップボードに写せませんでした。",
    copyEmpty: "控える会話がまだありません。",
    copyTitle: "知識の空間の会話",
    copyMe: "わたし: ",
    copyAi: "AI: ",
    copyDests: "  行き先: ",
    copyTrail: "通ってきた場所: ",
    canvasLabel: "いま立っている点と、その周りの点の図。同じ内容は右の一覧からたどれます"
  };

  var st = null; // 開いている間だけの状態（閉じたら捨てる）

  function freshState() {
    return {
      cache: {}, dto: null, centerRef: "", focusKey: null, trail: [], seq: 0,
      cur: null, prev: null, animT: 1, animStart: 0, raf: 0,
      hover: null, drawn: [], drag: null,
      cam: { yaw: 0.5, pitch: 0.3, dist: 10.5 },
      W: 0, HGT: 0, DPR: 1, reduce: false,
      history: [], talkBusy: false, returnTo: null, title: "", startName: "", startRef: "",
      centerCtx: null, searchSeq: 0,
      // 声（開いている間だけ。閉じたら捨てる — KV7）。
      voice: {
        loop: null, player: null, playerDone: null, kind: "off", idle: 0, heardNothing: false,
        pending: null, lastSpoken: "", lastDests: [], hinted: false
      },
      copyLog: [],
      listeners: []
    };
  }

  // ---------------------------------------------------------------------------
  // 小道具
  // ---------------------------------------------------------------------------

  function str(v) { return v == null ? "" : String(v); }

  function esc(text) {
    if (deps.escHtml) return deps.escHtml(str(text));
    return str(text).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // 地の文に $…$ が混ざる文字列を、$…$ の区間だけ数式として描いた HTML にする（それ以外は esc）。
  function mathHtml(text) {
    var src = str(text), out = "", re = /\$([^$]+)\$/g, last = 0, m;
    var canMath = !!(window.EGMath && window.EGMath.renderToString);
    while ((m = re.exec(src)) !== null) {
      out += esc(src.slice(last, m.index));
      out += canMath ? window.EGMath.renderToString(m[1], { displayMode: false }) : esc(m[0]);
      last = re.lastIndex;
    }
    return out + esc(src.slice(last));
  }

  function setMath(node, text) {
    if (str(text).indexOf("$") === -1) node.textContent = str(text);
    else node.innerHTML = mathHtml(text);
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function button(cls, text) {
    var b = el("button", cls, text);
    b.type = "button";
    return b;
  }

  function listen(target, type, fn, opts) {
    target.addEventListener(type, fn, opts || false);
    st.listeners.push([target, type, fn, opts || false]);
  }

  function styleOf(type) { return STYLE[type] || FALLBACK_STYLE; }

  function short(s, n) { s = str(s); return s.length > n ? s.slice(0, n - 1) + "…" : s; }

  function rgba(hex, a) {
    var v = parseInt(hex.slice(1), 16);
    return "rgba(" + (v >> 16) + "," + ((v >> 8) & 255) + "," + (v & 255) + "," + a + ")";
  }

  function plainName(n) { return str(n.label) || str(n.name).replace(/\$/g, ""); }

  // 種類の名前は DTO から（node.type_label があればそれ、無ければ legend.types）。
  function typeLabel(n) {
    if (!n) return "";
    if (str(n.type_label)) return str(n.type_label);
    var types = (st && st.dto && st.dto.legend && st.dto.legend.types) || [];
    for (var i = 0; i < types.length; i++) if (types[i].type === n.type) return str(types[i].label);
    return "";
  }

  function heightOf(n) {
    var base = LEVEL_HEIGHT[n.level];
    if (base == null) base = 0;
    var off = SUB_OFFSET[n.sub];
    if (off == null) off = n.type === "equation" || n.type === "part" ? -0.05 : 0;
    return base + off;
  }

  // ---------------------------------------------------------------------------
  // 外枠
  // ---------------------------------------------------------------------------

  var SKELETON_HTML = "" +
    '<div class="ks-frame" role="dialog" aria-modal="true">' +
      '<div class="ks-strip">' +
        '<span class="ks-strip-title"></span>' +
        '<form class="ks-search" role="search" data-ui-anchor="knowledge-space.search">' +
          '<input type="search" class="ks-search-input" autocomplete="off" maxlength="200">' +
          '<button type="submit" class="ks-search-send"></button>' +
        "</form>" +
        '<span class="ks-strip-hint"></span>' +
        '<button type="button" class="ks-close"></button>' +
      "</div>" +
      '<div class="ks-main">' +
        '<div class="ks-stage">' +
          '<div class="ks-nav">' +
            '<div class="ks-trail"></div>' +
            '<button type="button" class="ks-chip ks-unfocus" data-ui-anchor="knowledge-space.unfocus" hidden></button>' +
            '<div class="ks-status" aria-live="polite"></div>' +
            '<div class="ks-search-out" aria-live="polite" hidden></div>' +
            '<div class="ks-fig-note" hidden></div>' +
          "</div>" +
          '<div class="ks-view">' +
            '<canvas class="ks-canvas" data-ui-anchor="knowledge-space.canvas"></canvas>' +
            '<div class="ks-axis-note"></div>' +
            '<div class="ks-tip"></div>' +
          "</div>" +
          '<div class="ks-dock"><div class="ks-legend"></div></div>' +
        "</div>" +
        '<div class="ks-side">' +
          '<aside class="ks-panel" data-ui-anchor="knowledge-space.list" aria-live="polite"></aside>' +
          '<section class="ks-bot" hidden>' +
            '<header class="ks-bot-head"><strong></strong>' +
              '<button type="button" class="ks-talk-copy" data-ui-anchor="knowledge-space.talk-copy"></button>' +
            "</header>" +
            '<button type="button" class="ks-voice-status" aria-live="polite" hidden></button>' +
            '<div class="ks-bot-log" aria-live="polite"></div>' +
            '<form class="ks-bot-form">' +
              '<button type="button" class="ks-voice-btn" data-ui-anchor="knowledge-space.voice" aria-pressed="false"></button>' +
              '<input type="text" class="ks-bot-input" autocomplete="off">' +
              '<button type="submit" class="ks-bot-send"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M2 8h11M9 4l4 4-4 4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button>' +
            "</form>" +
          "</section>" +
          '<div class="ks-side-foot">' +
            '<button type="button" class="ks-bot-btn" data-ui-anchor="knowledge-space.talk" aria-expanded="false">' +
              '<svg width="30" height="30" viewBox="0 0 30 30" fill="none" aria-hidden="true"><path d="M7 20 15 8l8 9-9 5z" stroke="#7fb7ff" stroke-opacity=".55" stroke-width="1"/><path d="M15 8 14 22" stroke="#7fb7ff" stroke-opacity=".35" stroke-width="1" stroke-dasharray="2 2"/><circle cx="15" cy="8" r="2.6" fill="#7fb7ff"/><circle cx="7" cy="20" r="2" fill="#6fe0c0"/><circle cx="23" cy="17" r="2" fill="#ffb86b"/><circle cx="14" cy="22" r="1.8" fill="none" stroke="#e9e9f2" stroke-dasharray="1.6 1.6"/></svg>' +
            "</button>" +
          "</div>" +
        "</div>" +
      "</div>" +
    "</div>";

  function ensureOverlay() {
    var ov = document.getElementById("knowledge-space-overlay");
    if (ov) return ov;
    ov = document.createElement("div");
    ov.id = "knowledge-space-overlay";
    ov.className = "ks-overlay";
    ov.hidden = true;
    ov.innerHTML = SKELETON_HTML;
    ov.querySelector(".ks-frame").setAttribute("aria-label", T.title);
    ov.querySelector(".ks-strip-title").textContent = T.title;
    ov.querySelector(".ks-strip-hint").textContent = T.hint;
    ov.querySelector(".ks-close").textContent = T.close;
    ov.querySelector(".ks-unfocus").textContent = T.unfocus;
    ov.querySelector(".ks-canvas").setAttribute("aria-label", T.canvasLabel);
    ov.querySelector(".ks-canvas").setAttribute("role", "img");
    var botBtn = ov.querySelector(".ks-bot-btn");
    botBtn.setAttribute("title", T.talk);
    botBtn.setAttribute("aria-label", T.talk);
    ov.querySelector(".ks-bot").setAttribute("aria-label", T.talk);
    ov.querySelector(".ks-bot-head strong").textContent = T.talk;
    var input = ov.querySelector(".ks-bot-input");
    input.setAttribute("placeholder", T.talkPlaceholder);
    input.setAttribute("aria-label", T.talk);
    var send = ov.querySelector(".ks-bot-send");
    send.setAttribute("aria-label", T.talkSend);
    send.setAttribute("title", T.talkSend);
    var sIn = ov.querySelector(".ks-search-input");
    sIn.setAttribute("placeholder", T.searchPlaceholder);
    sIn.setAttribute("aria-label", T.searchLabel);
    ov.querySelector(".ks-search-send").textContent = T.searchSend;
    var copyBtn = ov.querySelector(".ks-talk-copy");
    copyBtn.textContent = T.copy;
    copyBtn.setAttribute("title", T.copy);
    var vs = ov.querySelector(".ks-voice-status");
    vs.setAttribute("title", T.voiceInterruptTitle);
    document.body.appendChild(ov);
    return ov;
  }

  function q(sel) { var ov = document.getElementById("knowledge-space-overlay"); return ov ? ov.querySelector(sel) : null; }

  // ---------------------------------------------------------------------------
  // 開く・閉じる
  // ---------------------------------------------------------------------------

  function open(opts) {
    opts = opts || {};
    var ref = str(opts.node);
    if (!deps.apiFetch || !ref) return;
    if (st) close();
    st = freshState();
    st.title = str(opts.title);
    st.returnTo = opts.returnTo || null;
    st.reduce = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    var ov = ensureOverlay();
    ov.querySelector(".ks-strip-title").textContent = st.title ? T.title + " — " + st.title : T.title;
    st.startName = st.title;
    hideSearchOut();
    ov.querySelector(".ks-search-input").value = "";
    ov.querySelector(".ks-fig-note").hidden = true;
    ov.querySelector(".ks-bot").hidden = true;
    ov.querySelector(".ks-main").className = "ks-main";
    ov.querySelector(".ks-bot-btn").setAttribute("aria-expanded", "false");
    ov.querySelector(".ks-bot-log").textContent = "";
    ov.querySelector(".ks-panel").textContent = "";
    ov.querySelector(".ks-legend").textContent = "";
    ov.querySelector(".ks-axis-note").textContent = "";
    ov.querySelector(".ks-trail").textContent = "";
    ov.querySelector(".ks-unfocus").hidden = true;
    var vst = ov.querySelector(".ks-voice-status");
    vst.textContent = "";
    vst.hidden = true;
    renderVoiceButton();
    ov.hidden = false;
    document.body.classList.add("ks-open");
    bindEvents(ov);
    resize();
    setStatus(T.loading);
    go(ref, { first: true });
    var closeBtn = ov.querySelector(".ks-close");
    if (closeBtn && closeBtn.focus) closeBtn.focus();
  }

  function close() {
    // マイクと読み上げを先に止める（空間を閉じたら切る — KV10）。
    if (st) stopVoice("");
    var ov = document.getElementById("knowledge-space-overlay");
    if (ov) {
      ov.hidden = true;
      var bot = ov.querySelector(".ks-bot");
      if (bot) bot.hidden = true;
    }
    document.body.classList.remove("ks-open");
    if (st) {
      if (st.raf) window.cancelAnimationFrame(st.raf);
      if (st.ro) st.ro.disconnect();
      for (var i = 0; i < st.listeners.length; i++) {
        var l = st.listeners[i];
        l[0].removeEventListener(l[1], l[2], l[3]);
      }
    }
    st = null; // キャッシュ・履歴・位置を捨てる
  }

  function setStatus(text) {
    var s = q(".ks-status");
    if (s) s.textContent = text || "";
  }

  // ---------------------------------------------------------------------------
  // 移動
  // ---------------------------------------------------------------------------

  // from = 来た元の論文（論文から論文へ移るときだけ。サーバが 1 つ先の重なりを名前で返す — 第 2 周 X7）。
  function fetchNeighborhood(ref, from) {
    var key = from ? ref + "|" + from : ref;
    if (st.cache[key]) return Promise.resolve({ ok: true, dto: st.cache[key] });
    var url = "/admin/knowledge-space/neighborhood?node=" + encodeURIComponent(ref);
    if (from) url += "&from=" + encodeURIComponent(from);
    return deps.apiFetch(url)
      .then(function (res) {
        if (!res.ok) return { ok: false, status: res.status };
        return res.json().then(function (dto) { return { ok: true, dto: dto }; });
      });
  }

  // go(ref, {keepTrail, keepFocus, first, onDone(ok, failText)})
  function go(ref, o) {
    o = o || {};
    if (!st || !ref) return;
    var seq = ++st.seq;
    var s = st;
    var from = originFor(ref);
    fetchNeighborhood(ref, from).then(function (r) {
      if (s !== st) return; // 閉じた
      if (seq !== st.seq) { if (o.onDone) o.onDone(false, ""); return; } // 別の移動が始まった
      if (!r.ok || !r.dto || !r.dto.center) {
        setStatus(r.status === 404 ? T.openFailed : T.loadFailed);
        if (o.first && !st.dto) renderPanelFact(r.status === 404 ? T.openFailed : T.loadFailed);
        if (o.onDone) o.onDone(false, r.status === 404 ? T.openFailed : T.loadFailed);
        return;
      }
      if (!r.dto.center.ref) r.dto.center.ref = ref;
      var ck = from ? "|" + from : "";
      st.cache[ref + ck] = r.dto;
      if (r.dto.center.ref) st.cache[r.dto.center.ref + ck] = r.dto;
      applyDto(r.dto, o);
      if (o.onDone) o.onDone(true, "");
    }).catch(function () {
      if (s !== st) return;
      if (seq !== st.seq) { if (o.onDone) o.onDone(false, ""); return; }
      setStatus(T.loadFailed);
      if (o.first && !st.dto) renderPanelFact(T.loadFailed);
      if (o.onDone) o.onDone(false, T.loadFailed);
    });
  }

  // 論文へ移るとき、来た元の論文（いまの中心が論文ならそれ、無ければ通ってきた直近の論文）。
  function originFor(ref) {
    if (!st || str(ref).indexOf("paper:") !== 0) return "";
    if (st.centerRef && st.centerRef !== ref && st.centerRef.indexOf("paper:") === 0) return st.centerRef;
    for (var i = st.trail.length - 1; i >= 0; i--) {
      var r = str(st.trail[i].ref);
      if (r.indexOf("paper:") === 0 && r !== ref) return r;
    }
    if (st.startRef && st.startRef !== ref && st.startRef.indexOf("paper:") === 0) return st.startRef;
    return "";
  }

  function applyDto(dto, o) {
    var newRef = str(dto.center.ref);
    if (!o.keepFocus) st.focusKey = null;
    if (st.dto && st.centerRef && newRef !== st.centerRef && !o.keepTrail) {
      st.trail.push({ ref: st.centerRef, name: plainName(st.dto.center) });
      if (st.trail.length > 7) st.trail.shift();
    }
    st.prev = st.cur ? { pos: currentPositions(), centerRef: st.centerRef } : null;
    st.dto = dto;
    st.centerRef = newRef;
    // 来た線の「開くときの文脈」（論文と手順）。図を広げる・戻すだけのときは保つ。
    if (!o.keepCtx) st.centerCtx = o.ctx || null;
    st.cur = buildLayout(dto, st.focusKey);
    st.hover = null;
    setStatus("");
    var unf = q(".ks-unfocus");
    if (unf) unf.hidden = !st.focusKey;
    if (!st.startName) st.startName = plainName(dto.center);
    if (!st.startRef) st.startRef = newRef;
    renderStrip();
    renderFigNote();
    renderLegend();
    renderPanel();
    renderTrail();
    startAnim();
  }

  function spread(key) {
    if (!st || !st.dto) return;
    st.focusKey = key;
    applyDto(st.dto, { keepTrail: true, keepFocus: true, keepCtx: true });
  }

  function unfocus() {
    if (!st || !st.dto) return;
    st.focusKey = null;
    applyDto(st.dto, { keepTrail: true, keepCtx: true });
  }

  // ---------------------------------------------------------------------------
  // 配置（見本の layout の規則: 1 つ先は全体で 12 個まで・まとまりごとに枠を割り、超えた分は束 1 つ）
  // ---------------------------------------------------------------------------

  function nodeOf(n, extra) {
    var o = {
      ref: str(n.ref), type: str(n.type), sub: str(n.sub), name: str(n.name), label: str(n.label),
      type_label: str(n.type_label), level: n.level, fill: Number(n.fill) || 0, solid: !!n.solid,
      stacked: !!n.has_children
    };
    if (extra) for (var k in extra) if (extra.hasOwnProperty(k)) o[k] = extra[k];
    return o;
  }

  function buildLayout(dto, focusKey) {
    var nodes = {}, pos = {}, role = {}, ring = [], edges = [];
    var c = nodeOf(dto.center);
    nodes[c.ref] = c;
    pos[c.ref] = [0, heightOf(c) * H, 0];
    role[c.ref] = 0;
    var groups = dto.groups || [];
    var seen = {};
    seen[c.ref] = 1;

    function entry(g, item) {
      var n = item.node || {};
      var ref = str(n.ref);
      if (!ref || seen[ref]) return null;
      seen[ref] = 1;
      nodes[ref] = nodeOf(n, { stacked: !!n.has_children || !!item.folded });
      return { ref: ref, sure: !!item.sure, groupKey: g.key, groupLabel: str(g.label), status: str(item.status_label), item: item };
    }

    var focusGroup = null, partial = false;
    if (focusKey) for (var fi = 0; fi < groups.length; fi++) if (groups[fi].key === focusKey) focusGroup = groups[fi];
    if (focusGroup) {
      var its = focusGroup.items || [];
      for (var a = 0; a < its.length; a++) {
        var r1 = str((its[a].node || {}).ref);
        if (!r1 || seen[r1]) continue;
        // 図に出しきれない点は一覧にだけ残る。そのことを図の上の帯で言う（数は出さない）。
        if (ring.length >= FOCUS_CAP) { partial = true; break; }
        var e0 = entry(focusGroup, its[a]);
        if (e0) ring.push(e0);
      }
    } else {
      var per = Math.max(2, Math.floor(CAP1 / Math.max(1, groups.length)));
      for (var gi = 0; gi < groups.length; gi++) {
        var g = groups[gi], items = g.items || [];
        var fits = items.length <= per && !g.truncated;
        var takeN = fits ? items.length : per - 1;
        for (var ii = 0; ii < takeN; ii++) {
          var e1 = entry(g, items[ii]);
          if (e1) ring.push(e1);
        }
        if (!fits) {
          var rest = items.slice(takeN), f = 0, t = rest.length ? str((rest[0].node || {}).type) : "";
          // 束への線は、束ねた中に確定が 1 つでもあれば実線、無ければ点線（KS6）。
          var anySure = false;
          for (var ri = 0; ri < rest.length; ri++) {
            f = Math.max(f, Number((rest[ri].node || {}).fill) || 0);
            if (rest[ri].sure) anySure = true;
          }
          var bid = "bundle:" + g.key;
          var firstNode = rest.length ? rest[0].node || {} : {};
          nodes[bid] = {
            ref: bid, type: t, sub: "", name: str(g.label) + T.bundleSuffix, label: str(g.label) + T.bundleSuffix,
            type_label: "", level: firstNode.level, fill: f, solid: true, stacked: true, bundle: g.key
          };
          seen[bid] = 1;
          ring.push({ ref: bid, sure: anySure, groupKey: g.key, groupLabel: str(g.label), status: "", bundle: true });
        }
      }
    }
    ring.sort(function (x, y) {
      return (heightOf(nodes[y.ref]) - heightOf(nodes[x.ref])) || ((x.bundle ? 1 : 0) - (y.bundle ? 1 : 0));
    });
    // 角度は段ごとに一周へ均等に割る。上下で離れた点は同じ角度に在っても重ならないので、
    // 全部を 1 本の列で並べる（同じ段の点が狭い弧に固まる）より、名前が重なりにくい。
    var bandCount = {}, bandSeen = {}, bandOrder = [];
    for (var bi = 0; bi < ring.length; bi++) {
      var lv = String(nodes[ring[bi].ref].level);
      if (!(lv in bandCount)) { bandCount[lv] = 0; bandSeen[lv] = 0; bandOrder.push(lv); }
      bandCount[lv]++;
    }
    for (var k = 0; k < ring.length; k++) {
      var band = String(nodes[ring[k].ref].level);
      var th = (bandSeen[band] / bandCount[band]) * Math.PI * 2 + 0.35 + bandOrder.indexOf(band) * 1.1;
      bandSeen[band]++;
      ring[k].th = th;
      pos[ring[k].ref] = [Math.cos(th) * R1, heightOf(nodes[ring[k].ref]) * H, Math.sin(th) * R1];
      role[ring[k].ref] = 1;
      edges.push({ a: c.ref, b: ring[k].ref, sure: ring[k].sure, near: true });
    }
    // 2 つ先の予告（DTO の preview）。中心と 1 つ先に在る点は除く。
    for (var p = 0; p < ring.length; p++) {
      var r0 = ring[p];
      if (r0.bundle || !r0.item) continue;
      var outer = [], pv = r0.item.preview || [];
      for (var j = 0; j < pv.length; j++) {
        var pr = str(pv[j].ref);
        if (pr && !(pr in pos)) outer.push(pv[j]);
      }
      outer = outer.slice(0, ring.length < 6 ? 6 : 3);
      var step = (Math.PI * 2) / (Math.max(ring.length, 6) * 3.4);
      for (var m = 0; m < outer.length; m++) {
        var on = nodeOf(outer[m]);
        if (on.ref in pos) continue;
        nodes[on.ref] = on;
        var th2 = r0.th + (m - (outer.length - 1) / 2) * step;
        pos[on.ref] = [Math.cos(th2) * R2, heightOf(on) * H, Math.sin(th2) * R2];
        role[on.ref] = 2;
        edges.push({ a: r0.ref, b: on.ref, sure: !!outer[m].sure, near: false });
      }
    }
    return { nodes: nodes, pos: pos, role: role, ring: ring, edges: edges, centerRef: c.ref, partial: partial };
  }

  // ---------------------------------------------------------------------------
  // 描画
  // ---------------------------------------------------------------------------

  function ease(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }
  function lerp(a, b, t) { return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]; }

  function frameState() {
    var t = ease(Math.min(1, st.animT)), out = {}, id, cur = st.cur, prev = st.prev;
    var from = prev && prev.pos[st.centerRef] ? prev.pos[st.centerRef] : [0, 0, 0];
    for (id in cur.pos) {
      if (!cur.pos.hasOwnProperty(id)) continue;
      var p0 = prev && prev.pos[id] ? prev.pos[id] : from;
      var a0 = prev && prev.pos[id] ? 1 : 0;
      out[id] = { p: lerp(p0, cur.pos[id], t), a: a0 + (1 - a0) * t, role: cur.role[id], node: cur.nodes[id] };
    }
    if (prev && t < 1) {
      for (id in prev.pos) {
        if (prev.pos.hasOwnProperty(id) && !(id in cur.pos) && prev.nodes && prev.nodes[id]) {
          out[id] = { p: prev.pos[id], a: 1 - t, role: 2, node: prev.nodes[id], leaving: true };
        }
      }
    }
    return out;
  }

  function currentPositions() {
    var s = frameState(), o = {};
    for (var k in s) if (s.hasOwnProperty(k) && !s[k].leaving) o[k] = s[k].p;
    // 去る点の描画に名前と形が要るので、いまの点の情報も控える
    st._prevNodes = st.cur ? st.cur.nodes : null;
    return o;
  }

  function startAnim() {
    if (st.prev) st.prev.nodes = st._prevNodes;
    st.animStart = window.performance && window.performance.now ? window.performance.now() : Date.now();
    st.animT = st.reduce || !st.prev ? 1 : 0;
    if (st.raf) window.cancelAnimationFrame(st.raf);
    if (st.animT >= 1) { st.prev = null; draw(); return; }
    st.raf = window.requestAnimationFrame(tick);
  }

  function tick(now) {
    if (!st) return;
    st.animT = st.reduce ? 1 : (now - st.animStart) / DUR;
    draw();
    if (st.animT < 1) st.raf = window.requestAnimationFrame(tick);
    else { st.animT = 1; st.prev = null; st.raf = 0; draw(); }
  }

  function canvasCtx() {
    var cv = q(".ks-canvas");
    return cv ? cv.getContext("2d") : null;
  }

  function resize() {
    if (!st) return;
    var view = q(".ks-view"), cv = q(".ks-canvas"), ctx = canvasCtx();
    if (!view || !cv || !ctx) return;
    st.DPR = window.devicePixelRatio || 1;
    st.W = view.clientWidth;
    st.HGT = view.clientHeight;
    cv.width = Math.round(st.W * st.DPR);
    cv.height = Math.round(st.HGT * st.DPR);
    ctx.setTransform(st.DPR, 0, 0, st.DPR, 0, 0);
    draw();
  }

  function project(p, target) {
    var cam = st.cam;
    var x = p[0] - target[0], y = p[1] - target[1], z = p[2] - target[2];
    var cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw);
    var x1 = x * cy - z * sy, z1 = x * sy + z * cy;
    var cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch);
    var y2 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
    // 上下の範囲が広いときは、その分だけ引いて全体を収める（利用者の寄り引きはその上に重なる）。
    var d = z2 + cam.dist + Math.max(0, (st.fitSpan || 0) - 2.6) * 1.5;
    if (d < 0.6) d = 0.6;
    var f = Math.min(st.W, st.HGT * 1.25) * 0.95;
    return { x: st.W / 2 + x1 * f / d, y: st.HGT * 0.46 - y2 * f / d, s: f / d / 90, d: d };
  }

  function shapePath(ctx, shape, x, y, r) {
    ctx.beginPath();
    if (shape === "square") {
      var qq = r * 0.86, c = r * 0.28;
      ctx.moveTo(x - qq + c, y - qq);
      ctx.arcTo(x + qq, y - qq, x + qq, y + qq, c);
      ctx.arcTo(x + qq, y + qq, x - qq, y + qq, c);
      ctx.arcTo(x - qq, y + qq, x - qq, y - qq, c);
      ctx.arcTo(x - qq, y - qq, x + qq, y - qq, c);
    } else if (shape === "diamond") {
      var m = r * 1.18;
      ctx.moveTo(x, y - m); ctx.lineTo(x + m, y); ctx.lineTo(x, y + m); ctx.lineTo(x - m, y);
    } else if (shape === "hex") {
      for (var i = 0; i < 6; i++) {
        var a = Math.PI / 6 + i * Math.PI / 3;
        if (i) ctx.lineTo(x + Math.cos(a) * r * 1.1, y + Math.sin(a) * r * 1.1);
        else ctx.moveTo(x + Math.cos(a) * r * 1.1, y + Math.sin(a) * r * 1.1);
      }
    } else {
      ctx.arc(x, y, r, 0, Math.PI * 2);
    }
    ctx.closePath();
  }

  function draw() {
    if (!st || !st.cur || !st.W || !st.HGT) return;
    var ctx = canvasCtx();
    if (!ctx) return;
    var W = st.W, HGT = st.HGT;
    ctx.clearRect(0, 0, W, HGT);
    var S = frameState();
    if (!S[st.centerRef]) return;
    // 視点の高さは、中心と 1 つ先の点の上下の範囲の真ん中に合わせる（論文に立つと 1 つ先は上の段にしか無い。
    // 中心だけに合わせると上の段が画面の外へ出る）。位置は移動の途中の値なので、視点も一緒に滑らかに動く。
    var c0 = S[st.centerRef].p, id, P = {}, yMin = c0[1], yMax = c0[1];
    for (id in S) {
      if (!S.hasOwnProperty(id) || S[id].leaving || S[id].role > 1) continue;
      if (S[id].p[1] < yMin) yMin = S[id].p[1];
      if (S[id].p[1] > yMax) yMax = S[id].p[1];
    }
    var target = [c0[0], (yMin + yMax) / 2, c0[2]];
    st.fitSpan = yMax - yMin;
    for (id in S) if (S.hasOwnProperty(id)) P[id] = project(S[id].p, target);

    // 上下の意味を示す 3 枚の輪
    for (var li = 0; li < RING_LEVELS.length; li++) {
      ctx.beginPath();
      for (var i = 0; i <= 72; i++) {
        var a = i / 72 * Math.PI * 2;
        var qp = project([Math.cos(a) * (R2 + 0.9), RING_LEVELS[li] * H, Math.sin(a) * (R2 + 0.9)], [0, target[1], 0]);
        if (i) ctx.lineTo(qp.x, qp.y); else ctx.moveTo(qp.x, qp.y);
      }
      ctx.strokeStyle = "rgba(127,150,200,.13)"; ctx.lineWidth = 1; ctx.setLineDash([]); ctx.stroke();
    }

    // 線: DTO の sure が真なら実線、偽なら点線（束への線は束ねた中に確定があるか、2 つ先は preview[].sure）。
    // 2 つ先の予告への線は、ごく薄く細く引く。
    var hover = st.hover;
    for (var ei = 0; ei < st.cur.edges.length; ei++) {
      var e = st.cur.edges[ei];
      if (!(e.a in S) || !(e.b in S)) continue;
      var hot = hover && (hover === e.b || (e.near && hover === e.a));
      var alpha = e.near ? 0.62 * S[e.b].a : 0.16 * Math.min(S[e.a].a, S[e.b].a);
      ctx.beginPath(); ctx.moveTo(P[e.a].x, P[e.a].y); ctx.lineTo(P[e.b].x, P[e.b].y);
      ctx.strokeStyle = "rgba(190,205,235," + (hot && e.near ? 0.95 : alpha) + ")";
      ctx.lineWidth = hot && e.near ? 1.8 : e.near ? 1.2 : 0.8;
      ctx.setLineDash(e.sure ? [] : [4, 4]); ctx.stroke();
    }
    ctx.setLineDash([]);

    // 点: 遠いものから
    var order = [];
    for (id in S) if (S.hasOwnProperty(id)) order.push(id);
    order.sort(function (x, y) { return P[y].d - P[x].d; });
    var drawn = [], labels = [];
    for (var oi = 0; oi < order.length; oi++) {
      var key = order[oi], s = S[key], n = s.node, qd = P[key], ty = styleOf(n.type);
      var base = s.role === 0 ? 22 : s.role === 1 ? 14 : 7;
      var r = Math.max(2.2, base * qd.s), vis = s.a * (s.role === 2 ? 0.5 : 1);
      var fog = Math.max(0.35, Math.min(1, 1.5 - (qd.d - st.cam.dist - Math.max(0, (st.fitSpan || 0) - 2.6) * 1.5 + 3) / 9));
      vis *= fog;
      var fill = Math.max(0, Math.min(3, n.fill || 0));
      shapePath(ctx, ty.shape, qd.x, qd.y, r);
      if (fill > 0) {
        if (fill === 3 && s.role < 2) { ctx.shadowColor = rgba(ty.color, 0.75 * vis); ctx.shadowBlur = 16; }
        var gr = ctx.createRadialGradient(qd.x - r * 0.35, qd.y - r * 0.4, r * 0.1, qd.x, qd.y, r * 1.15);
        gr.addColorStop(0, rgba(ty.color, FILL_ALPHA[fill] * vis));
        gr.addColorStop(1, rgba(ty.color, FILL_ALPHA[fill] * vis * 0.55));
        ctx.fillStyle = gr; ctx.fill(); ctx.shadowBlur = 0;
      } else {
        ctx.fillStyle = rgba(ty.color, 0.05 * vis); ctx.fill();
      }
      ctx.lineWidth = s.role === 0 ? 2.2 : 1.3;
      ctx.setLineDash(n.solid ? [] : [3, 3]);
      ctx.strokeStyle = rgba(ty.color, (fill ? 0.95 : 0.78) * vis); ctx.stroke(); ctx.setLineDash([]);
      if (key === hover || s.role === 0) {
        shapePath(ctx, ty.shape, qd.x, qd.y, r + 5);
        ctx.strokeStyle = "rgba(255,255,255," + (0.5 * vis) + ")"; ctx.lineWidth = 1; ctx.stroke();
      }
      if (s.role === 1 && n.stacked) {
        shapePath(ctx, ty.shape, qd.x + r * 0.34, qd.y - r * 0.34, r);
        ctx.strokeStyle = rgba(ty.color, 0.55 * vis); ctx.lineWidth = 1; ctx.stroke();
      }
      if (!s.leaving) drawn.push({ id: key, x: qd.x, y: qd.y, r: r, role: s.role });
      var isPaper = n.type === "paper";
      if ((s.role < 2 || key === hover || (isPaper && !s.leaving)) && !(s.leaving && key !== hover)) {
        labels.push({ i: key, q: qd, r: r, vis: vis, role: s.role, fill: fill, text: plainName(n), paper: isPaper });
      }
    }
    st.drawn = drawn;

    // 名前: 重なるものは出さない（中心とホバー中の点は必ず出す）。論文の点（2 つ先を含む）は短い題を
    // 先に置き、下で重なれば上に置く。どちらも重なっても論文の題は落とさない。
    var placed = [];
    labels.sort(function (x, y) {
      return (x.i === hover ? -1 : y.i === hover ? 1 : 0) || ((x.role === 0 ? 0 : 1) - (y.role === 0 ? 0 : 1)) ||
        ((y.paper ? 1 : 0) - (x.paper ? 1 : 0)) || (x.role - y.role) || (x.q.d - y.q.d);
    });
    var font = " -apple-system, 'Hiragino Sans', 'Noto Sans JP', sans-serif";
    for (var lb = 0; lb < labels.length; lb++) {
      var L = labels[lb], txt = short(L.text, L.role === 0 ? 26 : L.role === 2 ? 11 : 13);
      ctx.font = (L.role === 0 ? "600 14px" : L.role === 2 ? "11px" : "12px") + font;
      var tw = ctx.measureText(txt).width, lh = L.role === 2 ? 17 : 19;
      // 置き場所の候補: 下 → 上（論文はさらに 1 段ずつ下・上へずらして重ならない所を探す）。
      var x0 = L.q.x - tw / 2 - 4, x1 = L.q.x + tw / 2 + 4;
      var tops = [L.q.y + L.r + 3, L.q.y - L.r - 3 - lh];
      if (L.paper) tops.push(L.q.y + L.r + 3 + lh, L.q.y - L.r - 3 - 2 * lh, L.q.y + L.r + 3 + 2 * lh, L.q.y - L.r - 3 - 3 * lh);
      var box = [x0, tops[0], x1, tops[0] + lh], must = L.i === hover || L.role === 0, found = must;
      for (var ti = 0; !found && ti < tops.length; ti++) {
        var cand = [x0, tops[ti], x1, tops[ti] + lh];
        if (!overlaps(placed, cand)) { box = cand; found = true; }
      }
      if (!found) continue;
      placed.push(box);
      ctx.textAlign = "center"; ctx.textBaseline = "top";
      ctx.lineWidth = 3.5; ctx.strokeStyle = "rgba(10,15,28," + (0.92 * L.vis) + ")";
      ctx.strokeText(txt, L.q.x, box[1] + 2);
      var alphaT = (L.fill ? 0.96 : 0.74) * Math.min(1, L.vis + (L.role === 2 ? 0.35 : 0.15));
      ctx.fillStyle = "rgba(232,236,246," + alphaT + ")";
      ctx.fillText(txt, L.q.x, box[1] + 2);
    }
  }

  function overlaps(placed, box) {
    for (var i = 0; i < placed.length; i++) {
      var b = placed[i];
      if (box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1]) return true;
    }
    return false;
  }

  // ---------------------------------------------------------------------------
  // 右の一覧（空間と同じ内容。キーボードでもたどれる）
  // ---------------------------------------------------------------------------

  function renderPanelFact(text) {
    var panel = q(".ks-panel");
    if (!panel) return;
    panel.textContent = "";
    panel.appendChild(el("div", "ks-fact", text));
  }

  function dot(n) {
    var d = el("span", "ks-dot");
    var ty = styleOf(n.type);
    d.style.background = n.fill ? ty.color : "transparent";
    d.style.border = "1px " + (n.solid ? "solid " : "dashed ") + ty.color;
    return d;
  }

  function renderPanel() {
    var panel = q(".ks-panel"), dto = st.dto;
    if (!panel || !dto) return;
    var c = dto.center;
    panel.textContent = "";
    var kind = el("div", "ks-kind");
    kind.appendChild(dot({ type: c.type, fill: 3, solid: true }));
    kind.appendChild(el("span", "", typeLabel(c)));
    panel.appendChild(kind);
    var h = el("div", "ks-name");
    setMath(h, c.name || c.label);
    panel.appendChild(h);
    if (str(c.provenance_label)) panel.appendChild(el("span", "ks-prov" + (c.solid ? " ks-ok" : ""), c.provenance_label));
    if (str(c.line)) { var ln = el("p", "ks-line"); setMath(ln, c.line); panel.appendChild(ln); }
    var extra = c.extra || [];
    for (var xi = 0; xi < extra.length; xi++) { var xp = el("p", "ks-line"); setMath(xp, extra[xi]); panel.appendChild(xp); }
    var facts = c.facts || [];
    for (var fi = 0; fi < facts.length; fi++) panel.appendChild(el("div", "ks-fact", str(facts[fi])));
    // 出口（着いた先を開く・来た元の論文と並べて比べる）は名前の直下に置く（一覧の末尾だと見つからない）。
    renderActions(panel, c);

    var groups = dto.groups || [];
    for (var gi = 0; gi < groups.length; gi++) panel.appendChild(groupBlock(groups[gi]));
    // 移ったら一覧の頭（いま立っている点の名前）から見せる。
    if (st.panelRef !== st.centerRef) { panel.scrollTop = 0; st.panelRef = st.centerRef; }
  }

  function groupBlock(g) {
    var box = el("div", "ks-grp");
    var h = el("div", "ks-grp-title", str(g.label));
    var items = g.items || [];
    if (items.length > 2) {
      var sp = button("ks-spread", T.spread);
      sp.setAttribute("data-ui-anchor", "knowledge-space.spread");
      sp.addEventListener("click", function () { spread(g.key); });
      h.appendChild(sp);
    }
    box.appendChild(h);
    var ul = el("ul", "ks-list");
    for (var i = 0; i < items.length; i++) ul.appendChild(itemRow(items[i]));
    box.appendChild(ul);
    if (g.truncated) box.appendChild(el("div", "ks-more", T.more));
    return box;
  }

  function itemRow(item) {
    var n = item.node || {};
    var li = el("li");
    var b = button("ks-go");
    b.appendChild(dot({ type: n.type, fill: Number(n.fill) || 0, solid: !!n.solid }));
    var box = el("span", "ks-nm-box");
    var nm = el("span", "ks-nm");
    setMath(nm, n.name || n.label);
    box.appendChild(nm);
    // 同じ名前の別物（種類だけが違う点）があるので、種類の名前を添える。札は題の下の行（題の列を細くしない）。
    var meta = el("span", "ks-meta");
    var tl = typeLabel(n);
    if (tl) meta.appendChild(el("span", "ks-ty", tl));
    if (str(item.status_label)) meta.appendChild(el("span", "ks-st", item.status_label));
    if (meta.childNodes.length) box.appendChild(meta);
    b.appendChild(box);
    b.addEventListener("click", function () { goFromItem(item); });
    li.appendChild(b);
    appendNotes(li, item);
    // 注記の無い行の事実文（サーバの note_fact。中心が部品で相手が論文の行だけ）。
    if (str(item.note_fact)) li.appendChild(el("div", "ks-note ks-note-none", str(item.note_fact)));
    var cf = item.context_facts || [];
    for (var ci = 0; ci < cf.length; ci++) if (str(cf[ci])) li.appendChild(el("div", "ks-ctx", str(cf[ci])));
    return li;
  }

  // 線に添える文。出所の種別の名前はサーバの kind_label（KS5）。「」で囲むのは論文の文（paper_text）だけで、
  // 解析の要約は種別の名前を添えて地の文で出す（引用の見た目にしない — KS6）。攻略の線は役（何に阻まれたか・
  // 何を手放したか）ごとに 1 行。
  function itemNotes(item) {
    var notes = item.notes;
    if (notes && notes.length) return notes;
    if (!str(item.note)) return [];
    return [{ role_label: "", text: item.note, kind: str(item.note_kind) || "none", kind_label: str(item.note_kind_label) }];
  }

  function appendNotes(li, item) {
    var notes = itemNotes(item);
    for (var i = 0; i < notes.length; i++) {
      var nt = notes[i] || {}, kind = str(nt.kind), text = str(nt.text);
      if (!text || kind === "none") continue;
      var paper = kind === "paper_text";
      var row = el("div", "ks-note " + (paper ? "ks-note-paper" : "ks-note-analysis"));
      if (str(nt.role_label)) row.appendChild(el("span", "ks-note-role", str(nt.role_label) + T.noteSep));
      if (str(nt.kind_label)) row.appendChild(el("span", "ks-note-kind", str(nt.kind_label)));
      var body = el("span", "ks-note-text");
      setMath(body, paper ? "「" + text + "」" : text);
      row.appendChild(body);
      li.appendChild(row);
    }
  }

  // 一覧の行・図の点から移るとき、その線が持つ「開くときの文脈」（論文と手順）を移り先に控える。
  function goFromItem(item) {
    var n = (item && item.node) || {};
    var ref = str(n.ref);
    if (!ref) return;
    go(ref, { ctx: item.open || null });
  }

  // 比べる相手の候補: 通ってきた場所の論文（出発点を含む・いまの論文を除く・新しい順に 3 つまで）。
  function comparePapers() {
    var out = [], seen = {};
    if (!st) return out;
    seen[st.centerRef] = 1;
    var pool = [];
    for (var i = st.trail.length - 1; i >= 0; i--) pool.push({ ref: str(st.trail[i].ref), name: st.trail[i].name });
    if (st.startRef) pool.push({ ref: st.startRef, name: st.startName });
    for (var j = 0; j < pool.length && out.length < 3; j++) {
      var r = pool[j].ref;
      if (r.indexOf("paper:") !== 0 || seen[r]) continue;
      seen[r] = 1;
      out.push({ id: r.slice(6), name: str(pool[j].name) });
    }
    return out;
  }

  // 通ってきた場所のうち、いちばん新しい論文（いまの中心を除く）。
  function lastTrailPaper() {
    if (!st) return null;
    for (var i = st.trail.length - 1; i >= 0; i--) {
      var r = str(st.trail[i].ref);
      if (r.indexOf("paper:") === 0 && r !== st.centerRef) return { id: r.slice(6), name: st.trail[i].name };
    }
    return null;
  }

  // カードを開くときの文脈: 来た線の文脈（論文と手順）→ 無ければ通ってきた直近の論文だけ。
  function cardContext() {
    var ctx = (st && st.centerCtx) || null;
    var out = {};
    if (ctx && str(ctx.document_id)) {
      out.document_id = str(ctx.document_id);
      if (str(ctx.step_ref)) out.step = str(ctx.step_ref);
      return out;
    }
    var p = lastTrailPaper();
    if (p) out.document_id = p.id;
    return out;
  }

  function renderActions(panel, c) {
    var target = c.open;
    if (!target || !target.kind) return;
    var acts = el("div", "ks-acts");
    var said = el("div", "ks-said");
    var label = target.kind === "graph_review" ? T.openGraph
      : target.kind === "method_card" || target.kind === "strategy_card" ? T.openCard
      : target.kind === "library_entry" ? T.openLibrary
      : target.kind === "atlas" ? T.openAtlas : "";
    if (!label) return;
    var b = button("ks-act", label);
    b.setAttribute("data-ui-anchor", "knowledge-space.open-target");
    b.addEventListener("click", function () { openTarget(target, said); });
    acts.appendChild(b);
    // 論文に立っているときは、その論文の図解（図と読み上げ原稿のスライド）をこの場で開ける。
    if (target.kind === "graph_review" && str(target.document_id) && window.PaperPlates && window.PaperPlates.openPlayer) {
      var pb = button("ks-act", T.openPlates);
      pb.setAttribute("data-ui-anchor", "knowledge-space.open-plates");
      pb.addEventListener("click", function () { openPlates(str(target.document_id), said, pb); });
      acts.appendChild(pb);
    }
    acts.appendChild(said);
    panel.appendChild(acts);
    var papers = target.kind === "graph_review" ? comparePapers() : [];
    if (papers.length && window.PaperCompare && window.PaperCompare.open) {
      var cmp = el("div", "ks-acts");
      cmp.appendChild(el("div", "ks-said", T.compareHead));
      for (var pi = 0; pi < papers.length; pi++) {
        (function (origin) {
          var cb = button("ks-act", short(origin.name, 28) + T.compareWith);
          cb.setAttribute("data-ui-anchor", "knowledge-space.compare");
          cb.setAttribute("title", origin.name + T.compareWith);
          cb.addEventListener("click", function () { openCompare(origin, c); });
          cmp.appendChild(cb);
        })(papers[pi]);
      }
      panel.appendChild(cmp);
    }
    renderShared(panel);
  }

  // 来た元の論文と、いまの論文の 1 つ先で重なるもの（サーバの shared_with_origin。事実文と名前だけ）。
  function renderShared(panel) {
    var sh = st && st.dto && st.dto.shared_with_origin;
    if (!sh || !str(sh.fact)) return;
    var box = el("div", "ks-shared");
    box.appendChild(el("div", "", str(sh.fact)));
    var items = sh.items || [];
    if (items.length) {
      var row = el("div", "ks-shared-items");
      for (var i = 0; i < items.length; i++) {
        (function (it) {
          var b = button("ks-shared-item" + (it.sure ? "" : " ks-unsure"));
          var nm = el("span", "");
          setMath(nm, it.name);
          b.appendChild(nm);
          if (str(it.type_label)) b.appendChild(el("span", "ks-ty", " ／ " + str(it.type_label)));
          b.addEventListener("click", function () { if (str(it.ref)) go(str(it.ref)); });
          row.appendChild(b);
        })(items[i]);
      }
      if (sh.truncated) row.appendChild(el("span", "ks-more", T.more));
      box.appendChild(row);
    }
    panel.appendChild(box);
  }

  // 比べる画面はグラフレビューと同じ重なり（空間の下）で、そこからグラフレビューへも移るので、
  // 空間を閉じてから開く（「グラフレビューを開く」と同じく空間の出口）。
  function openCompare(origin, center) {
    var cur = str(center.ref).indexOf("paper:") === 0 ? str(center.ref).slice(6) : "";
    if (!cur || !origin || !origin.id) return;
    var curName = plainName(center);
    close();
    window.PaperCompare.open(origin.id, cur, origin.name, curName);
  }

  // 論文の図解をスライドで開く（空間の上に重なる・閉じると空間に戻る）。押したときだけ取りに行く
  // （移動のたびには取らない）。出すのは承認済みの図と候補（見送った図は出さない）。図ごとの状態の
  // ラベルはサーバの status_label を素通しにする。
  function openPlates(documentId, said, returnTo) {
    if (!deps.apiFetch || !documentId) return;
    function say(text) { if (said) said.textContent = text; }
    say("");
    deps.apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/visual-explainer")
      .then(function (res) {
        // apiFetch は Response を返す。JSON を取り出してから読む（取り出さずに読むと常に空になる）。
        if (!res || !res.ok) throw new Error("plates");
        return res.json();
      })
      .then(function (data) {
        var plates = [];
        var all = (data && data.plates) || [];
        for (var i = 0; i < all.length; i++) {
          if (all[i] && all[i].status !== "dismissed") plates.push(all[i]);
        }
        if (!plates.length) { say(T.platesNone); return; }
        stopVoice(T.voiceOffCovered); // 図解が空間の上に出る（KV10）
        var player = window.PaperPlates.openPlayer(plates, {
          showSources: true,
          returnFocus: returnTo || null,
          labels: function (plate) { return str(plate.status_label); }
        });
        if (!player) say(T.platesNone);
      })
      .catch(function () { say(T.platesFailed); });
  }

  // said = 事実文を書く場所（一覧の出口の下）。声の操作から呼ぶときは null で、事実文は対話の窓に出す。
  function openTarget(target, said) {
    var kind = target.kind;
    if (kind === "graph_review") {
      var docId = str(target.document_id);
      var rt = st && st.returnTo;
      var gr = document.getElementById("graph-review-modal");
      var sameOpen = rt && rt.kind === "graph_review" && str(rt.document_id) === docId && gr && !gr.hidden;
      var title = str(target.title);
      close();
      if (!sameOpen && window.GraphReview && docId) window.GraphReview.open(docId, title);
      return;
    }
    if (kind === "method_card" && window.MethodCard && str(target.card_key)) {
      stopVoice(T.voiceOffCovered); // カードが空間の上に出る（KV10）
      window.MethodCard.open({ card_key: str(target.card_key) }, cardContext());
      return;
    }
    if (kind === "strategy_card" && window.MethodCard) {
      var key = str(target.strategy_key || target.card_key);
      if (key) {
        if (key.indexOf("strategy:") !== 0) key = "strategy:" + key;
        stopVoice(T.voiceOffCovered);
        window.MethodCard.open({ card_key: key }, cardContext());
        return;
      }
      putFact(said, T.strategyNote);
      return;
    }
    if (kind === "library_entry") { putFact(said, T.libraryNote); return; }
    if (kind === "atlas") { putFact(said, T.atlasNote); return; }
  }

  function putFact(said, text) {
    if (said) said.textContent = text;
    else say("ai", text);
  }

  // 上の帯の題: 「出発: 〜 ／ いま: 〜」（移動のたびに更新）。
  function renderStrip() {
    var t = q(".ks-strip-title");
    if (!t || !st || !st.dto) return;
    var now = plainName(st.dto.center);
    var start = st.startName || now;
    t.textContent = T.title + " — " + T.stripFrom + short(start, 40) + T.stripSep + T.stripNow + short(now, 40);
    t.setAttribute("title", T.stripFrom + start + T.stripSep + T.stripNow + now);
  }

  function renderFigNote() {
    var f = q(".ks-fig-note");
    if (!f) return;
    var show = !!(st && st.cur && st.cur.partial);
    f.textContent = show ? T.figPartial : "";
    f.hidden = !show;
  }

  function hideSearchOut() {
    var o = q(".ks-search-out");
    if (o) { o.textContent = ""; o.hidden = true; }
  }

  // 検索（非LLM・既存の /search）。結果は図の上の帯に、名前 ＋ 種類の名前のボタンで並べる（図には重ねない）。
  function runSearch(text) {
    if (!st) return;
    var out = q(".ks-search-out");
    if (!out) return;
    var s = st, seq = ++st.searchSeq;
    out.hidden = false;
    out.textContent = "";
    if (!text || text.length > 200) { out.appendChild(el("span", "ks-search-fact", T.searchLength)); return; }
    out.appendChild(el("span", "ks-search-fact", T.loading));
    deps.apiFetch("/admin/knowledge-space/search?q=" + encodeURIComponent(text))
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (s !== st || seq !== st.searchSeq) return;
        out.textContent = "";
        if (!data) { out.appendChild(el("span", "ks-search-fact", T.searchFailed)); }
        else {
          var results = data.results || [];
          if (results.length) {
            out.appendChild(el("span", "ks-trail-head", T.searchHead));
            for (var i = 0; i < results.length; i++) {
              (function (n) {
                if (!str(n.ref)) return;
                var tl = typeLabel(n);
                var b = button("ks-chip ks-search-hit");
                var hn = el("span", "ks-hit-name");
                setMath(hn, str(n.name) || plainName(n));
                b.appendChild(hn);
                var sub = [tl, str(n.where)].filter(function (x) { return !!x; }).join(" ／ ");
                if (sub) b.appendChild(el("span", "ks-hit-sub", sub));
                b.setAttribute("title", plainName(n) + (sub ? " ／ " + sub : ""));
                b.addEventListener("click", function () { hideSearchOut(); go(str(n.ref)); });
                out.appendChild(b);
              })(results[i]);
            }
          } else {
            out.appendChild(el("span", "ks-search-fact", str(data.fact) || T.searchFailed));
          }
        }
        var x = button("ks-search-close", T.searchClose);
        x.addEventListener("click", hideSearchOut);
        out.appendChild(x);
      })
      .catch(function () {
        if (s !== st || seq !== st.searchSeq) return;
        out.textContent = "";
        out.appendChild(el("span", "ks-search-fact", T.searchFailed));
      });
  }

  function renderTrail() {
    var t = q(".ks-trail");
    if (!t) return;
    t.textContent = "";
    if (!st.trail.length) return;
    t.setAttribute("aria-label", T.trail);
    t.appendChild(el("span", "ks-trail-head", T.trail));
    for (var i = 0; i < st.trail.length; i++) {
      (function (idx) {
        var stop = st.trail[idx];
        var b = button("ks-trail-btn", short(stop.name, 14));
        b.addEventListener("click", function () {
          st.trail = st.trail.slice(0, idx);
          go(stop.ref, { keepTrail: true });
        });
        t.appendChild(b);
        if (idx < st.trail.length - 1) t.appendChild(el("span", "ks-trail-sep", "›"));
      })(i);
    }
  }

  // ---------------------------------------------------------------------------
  // 凡例（DTO の legend だけを描く。図の下に置く）
  // ---------------------------------------------------------------------------

  var SVGNS = "http://www.w3.org/2000/svg";

  function swatch(shape, color, fillOpacity, dash) {
    var svg = document.createElementNS(SVGNS, "svg");
    svg.setAttribute("width", "16"); svg.setAttribute("height", "16");
    svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("aria-hidden", "true");
    var body;
    if (shape === "square") {
      body = document.createElementNS(SVGNS, "rect");
      body.setAttribute("x", "2.5"); body.setAttribute("y", "2.5");
      body.setAttribute("width", "11"); body.setAttribute("height", "11"); body.setAttribute("rx", "3");
    } else if (shape === "diamond" || shape === "hex") {
      body = document.createElementNS(SVGNS, "path");
      body.setAttribute("d", shape === "diamond" ? "M8 1.5 14.5 8 8 14.5 1.5 8Z" : "M8 1.5 13.6 4.8V11.2L8 14.5 2.4 11.2V4.8Z");
    } else {
      body = document.createElementNS(SVGNS, "circle");
      body.setAttribute("cx", "8"); body.setAttribute("cy", "8"); body.setAttribute("r", "6");
    }
    body.setAttribute("fill", color); body.setAttribute("fill-opacity", String(fillOpacity));
    body.setAttribute("stroke", color); body.setAttribute("stroke-width", "1.3");
    if (dash) body.setAttribute("stroke-dasharray", "2 2");
    svg.appendChild(body);
    return svg;
  }

  function stackedSwatch() {
    var svg = document.createElementNS(SVGNS, "svg");
    svg.setAttribute("width", "18"); svg.setAttribute("height", "16");
    svg.setAttribute("viewBox", "0 0 18 16"); svg.setAttribute("aria-hidden", "true");
    var a = document.createElementNS(SVGNS, "circle");
    a.setAttribute("cx", "10.5"); a.setAttribute("cy", "6"); a.setAttribute("r", "5");
    a.setAttribute("fill", "none"); a.setAttribute("stroke", "#9aa6c0");
    var b = document.createElementNS(SVGNS, "circle");
    b.setAttribute("cx", "7.5"); b.setAttribute("cy", "9"); b.setAttribute("r", "5");
    b.setAttribute("fill", "#0c1220"); b.setAttribute("stroke", "#9aa6c0");
    svg.appendChild(a); svg.appendChild(b);
    return svg;
  }

  function legendRow(sw, text) {
    var row = el("div", "ks-lg-row");
    row.appendChild(sw);
    row.appendChild(el("span", "", str(text)));
    return row;
  }

  function legendGroup(title) {
    var g = el("div", "ks-lg-grp");
    if (str(title)) g.appendChild(el("span", "ks-lg-title", title));
    return g;
  }

  function renderLegend() {
    var lg = q(".ks-legend"), axis = q(".ks-axis-note");
    var legend = (st.dto && st.dto.legend) || {};
    var titles = legend.titles || {};
    if (lg) {
      lg.textContent = "";
      var types = legend.types || [];
      if (types.length) {
        var g1 = legendGroup(titles.types);
        for (var i = 0; i < types.length; i++) {
          var ty = styleOf(types[i].type);
          g1.appendChild(legendRow(swatch(ty.shape, ty.color, 0.8, false), types[i].label));
        }
        lg.appendChild(g1);
      }
      var fills = legend.fills || [];
      if (fills.length) {
        var g2 = legendGroup(titles.fills);
        for (var f = 0; f < fills.length; f++) {
          g2.appendChild(legendRow(swatch("circle", "#6fe0c0", FILL_ALPHA[Math.min(3, f)], false), fills[f]));
        }
        lg.appendChild(g2);
      }
      var lines = legend.lines || {};
      if (lines.sure || lines.unsure || lines.stacked) {
        var g3 = legendGroup(titles.lines);
        if (lines.sure) g3.appendChild(legendRow(swatch("circle", "#9aa6c0", 0, false), lines.sure));
        if (lines.unsure) g3.appendChild(legendRow(swatch("circle", "#9aa6c0", 0, true), lines.unsure));
        if (lines.stacked) g3.appendChild(legendRow(stackedSwatch(), lines.stacked));
        // 点の縁と線は別のことを言う（サーバの文をそのまま）。
        if (lines.node) g3.appendChild(el("div", "ks-lg-row", str(lines.node)));
        if (lines.edge) g3.appendChild(el("div", "ks-lg-row", str(lines.edge)));
        lg.appendChild(g3);
      }
    }
    if (axis) {
      axis.textContent = "";
      if (str(titles.axis)) axis.appendChild(el("b", "", titles.axis));
      var ax = legend.axis || [];
      for (var a = 0; a < ax.length; a++) axis.appendChild(el("div", "", str(ax[a])));
    }
  }

  // ---------------------------------------------------------------------------
  // 対話の窓
  // ---------------------------------------------------------------------------

  function say(who, text, opts) {
    var log = q(".ks-bot-log");
    if (!log) return null;
    opts = opts || {};
    var m = el("div", "ks-msg ks-msg-" + who);
    // 読み分けの印（turn_kind_label が空でないときだけ・押すと guide として読み直す — 設計書 §5.1）。
    if (opts.turnKind && str(opts.turnKind.label)) {
      var tk = button("ks-turn-kind", str(opts.turnKind.label));
      tk.setAttribute("title", T.readAsTitle);
      if (opts.turnKind.run) tk.addEventListener("click", opts.turnKind.run);
      m.appendChild(tk);
    }
    if (opts.stance) m.appendChild(el("span", "ks-stance", opts.stance));
    // 鏡（壁打ちの言い直し）は本文の上に引用として出す（サーバが逐語を検査済みの mirror.text）。
    if (opts.mirror && str(opts.mirror.text)) {
      var mq = el("blockquote", "ks-mirror");
      mq.appendChild(el("span", "ks-mirror-head", T.mirrorHead));
      var mt = el("span", "ks-mirror-text");
      setMath(mt, opts.mirror.text);
      mq.appendChild(mt);
      m.appendChild(mq);
    }
    var body = el("span", "ks-msg-body");
    setMath(body, text);
    m.appendChild(body);
    var chips = opts.chips || [];
    if (chips.length) {
      var box = el("div", "ks-chips");
      for (var i = 0; i < chips.length; i++) {
        (function (ch) {
          var row = el("div", "ks-chip-row");
          var b = button("ks-chip ks-chip-dest", ch.label);
          if (ch.reason) b.setAttribute("title", str(ch.reason).replace(/\$/g, ""));
          b.addEventListener("click", ch.run);
          row.appendChild(b);
          if (ch.reason) {
            // 行き先の説明も、返事の本文と同じく数式を描く（第 2 周 X4）。
            var rs = el("span", "ks-chip-reason");
            setMath(rs, ch.reason);
            row.appendChild(rs);
          }
          box.appendChild(row);
        })(chips[i]);
      }
      m.appendChild(box);
    }
    log.appendChild(m);
    log.scrollTop = log.scrollHeight;
    // 「この会話を控える」の材料（画面の中だけ・サーバへ送らない — KV7）。
    if (!opts.transient && st) {
      var names = [];
      for (var ci = 0; ci < chips.length; ci++) if (chips[ci].dest) names.push(chips[ci].dest);
      st.copyLog.push({ who: who, text: str(text), mirror: opts.mirror ? str(opts.mirror.text) : "", dests: names });
    }
    return m;
  }

  function nodeChip(n, reason) {
    var tl = typeLabel(n);
    return {
      label: short(plainName(n), 18) + (tl ? " ／ " + tl : ""),
      dest: plainName(n) + (tl ? "（" + tl + "）" : ""),
      reason: str(reason),
      run: function () { go(str(n.ref)); }
    };
  }

  function nextChips() {
    var out = [], groups = (st.dto && st.dto.groups) || [];
    for (var i = 0; i < groups.length && out.length < 4; i++) {
      (function (g) {
        out.push({ label: str(g.label) + T.talkSpreadSuffix, reason: "", run: function () { spread(g.key); } });
      })(groups[i]);
    }
    return out;
  }

  function toggleBot(force) {
    var bot = q(".ks-bot"), btn = q(".ks-bot-btn");
    if (!bot || !btn || !st) return;
    var show = typeof force === "boolean" ? force : bot.hidden;
    bot.hidden = !show;
    btn.setAttribute("aria-expanded", String(show));
    // 広い画面では対話の窓を 3 つ目の列にする（一覧を押し縮めない）。列が変わるので図の寸法を取り直す。
    var main = q(".ks-main");
    if (main) main.className = "ks-main" + (show ? " ks-talk-open" : "");
    resize();
    if (show) {
      var log = q(".ks-bot-log");
      if (log && !log.childNodes.length && st.dto) {
        say("ai", T.talkWelcomeA + plainName(st.dto.center) + T.talkWelcomeB, { chips: nextChips() });
      }
      var input = q(".ks-bot-input");
      if (input && input.focus) input.focus();
    } else {
      // 窓を閉じたらマイクも切る（聞き取りを見えない所で続けない — KV10）。
      if (voiceActive()) stopVoice(T.voiceOffWindow);
      if (btn.focus) btn.focus();
    }
  }

  function trimHistory() {
    var max = TALK_HISTORY_TURNS * 2;
    if (st.history.length > max) st.history = st.history.slice(st.history.length - max);
  }

  // opts = {spoken: 声の往復, readAs: "guide"（読み違いの訂正の 1 往復だけ）, onDone(err, speakText, status)}。
  // onDone は声の往復のときだけ渡る（読み上げる文 = spoken → 無ければ reply ＋ 確かめの文）。
  function sendTalk(message, opts) {
    opts = opts || {};
    var onDone = opts.onDone || null;
    if (!st || !message) { if (onDone) onDone(null, ""); return; }
    if (st.talkBusy) { if (onDone) onDone(null, ""); return; }
    // 別の送信が来たら、確かめ待ちの操作は取りやめる（KV3）。
    cancelPending();
    st.talkBusy = true;
    var s = st;
    var sentCenter = st.centerRef; // 応答を待つ間に場所が変わったかを見るため
    var sendBtn = q(".ks-bot-send");
    if (sendBtn) sendBtn.disabled = true;
    say("me", message);
    var waiting = say("ai", T.loading, { transient: true });
    var trailRefs = [];
    // 出発点を先頭に（通ってきた場所は 7 つで古い方が落ちるため）。サーバは先頭を出発点として読む。
    if (st.startRef && st.startRef !== st.centerRef) trailRefs.push(st.startRef);
    for (var ti = 0; ti < st.trail.length; ti++) {
      var tr = str(st.trail[ti].ref);
      if (tr && trailRefs.indexOf(tr) === -1) trailRefs.push(tr);
    }
    // 通ってきた場所は古い順（サーバが新しい方から取る）。
    var body = { node: st.centerRef, message: message, history: st.history.slice(), trail: trailRefs };
    if (opts.spoken) body.response_mode = "spoken";
    if (st.focusKey) body.view = { focus_group: st.focusKey };
    if (opts.readAs === "guide") body.read_as = "guide";
    deps.apiFetch("/admin/knowledge-space/talk", { method: "POST", body: JSON.stringify(body) })
      .then(function (res) {
        return res.json().then(function (data) { return { res: res, data: data }; }, function () { return { res: res, data: null }; });
      })
      .then(function (r) {
        if (s !== st) return;
        removeNode(waiting);
        if (r.res.status === 429) {
          var detail = str(r.data && r.data.detail) || T.talkFailed;
          say("ai", detail);
          // 声の往復なら聞き取りを止める（上限のまま回し続けない — KV9）。
          if (onDone) { stopVoice(detail); onDone = null; }
          return;
        }
        if (!r.res.ok || !r.data) {
          talkFailed(message);
          if (onDone) { onDone(null, T.talkFailed); onDone = null; }
          return;
        }
        var d = r.data;
        var dests = d.destinations || [], chips = [], destNodes = [];
        // 行き先は {node, reason} の形で返る（点の DTO は node の中）。
        for (var i = 0; i < dests.length; i++) {
          if (dests[i] && dests[i].node && str(dests[i].node.ref)) {
            chips.push(nodeChip(dests[i].node, dests[i].reason));
            destNodes.push(dests[i].node);
          }
        }
        st.voice.lastDests = destNodes; // 「一つ目へ」の宛先は直前の返事が出した行き先
        var turnKind = null;
        if (str(d.turn_kind_label)) {
          turnKind = { label: str(d.turn_kind_label), run: function () { sendTalk(message, { readAs: "guide" }); } };
        }
        var msgNode = say("ai", str(d.reply), { stance: str(d.stance_label), chips: chips, turnKind: turnKind, mirror: d.mirror || null });
        st.history.push({ role: "user", content: message });
        st.history.push({ role: "assistant", content: str(d.reply) });
        trimHistory();
        var speakText = str(d.spoken) || str(d.reply);
        if (opts.spoken && destNodes.length && !st.voice.hinted) {
          st.voice.hinted = true; // 「一つ目へ」の案内は初めて行き先を出した声の往復で 1 回だけ
          speakText += " " + T.destHint;
        }
        var act = d.action && str(d.action.op) ? d.action : null;
        if (act && act.needs_confirm) {
          // 会話が消える操作（比較へ移る・閉じる）は確かめてから（KV3）。サーバは reply / spoken を
          // confirm_text と同じ文にして返すので、確かめの文を別に出さず・別に読み上げない（ボタンだけ足す）。
          showConfirm(act, sentCenter, msgNode);
        }
        // 先に読み上げを渡す（空間が閉じない操作はすぐ実行し、そのまま読み上げる）。
        if (onDone) { onDone(null, speakText); onDone = null; }
        if (act && !act.needs_confirm) runAction(act, sentCenter);
        else if (!act && d.move_to && str(d.move_to.ref)) go(str(d.move_to.ref));
      })
      .catch(function () {
        if (s !== st) return;
        removeNode(waiting);
        talkFailed(message);
        if (onDone) { onDone(null, T.talkFailed); onDone = null; }
      })
      .then(function () {
        if (s !== st) return;
        st.talkBusy = false;
        if (sendBtn) sendBtn.disabled = false;
      });
  }

  // ---------------------------------------------------------------------------
  // 操作の実行（応答の action。声でも文字でも同じ — 設計書 §4）
  // ---------------------------------------------------------------------------

  // 確かめ待ち（KV3）: 返事の吹き出し（= サーバの確かめの文）の下に「はい」「いいえ」を足す。
  function showConfirm(act, sentCenter, msgNode) {
    if (!st || !msgNode) return;
    var box = el("div", "ks-confirm");
    box.setAttribute("data-ui-anchor", "knowledge-space.voice-confirm");
    var yes = button("ks-confirm-yes", T.confirmYes);
    var no = button("ks-confirm-no", T.confirmNo);
    yes.addEventListener("click", function () { resolvePending(true); });
    no.addEventListener("click", function () { resolvePending(false); });
    box.appendChild(yes);
    box.appendChild(no);
    msgNode.appendChild(box);
    // ボタンが入力欄の陰に隠れないよう、足したあとで末尾まで送る。
    var log = q(".ks-bot-log");
    if (log) log.scrollTop = log.scrollHeight;
    st.voice.pending = { action: act, center: sentCenter, box: box };
  }

  function finishPendingBox(p, text) {
    if (!p || !p.box) return;
    p.box.textContent = "";
    p.box.appendChild(el("span", "ks-confirm-done", text));
  }

  // 別の発話・別の送信が来たら取りやめる。
  function cancelPending() {
    if (!st || !st.voice.pending) return;
    var p = st.voice.pending;
    st.voice.pending = null;
    finishPendingBox(p, T.confirmCancelled);
  }

  // yes = 実行 / no = 取りやめ。戻り値は読み上げる文（空間が閉じたときは空）。
  function resolvePending(yes) {
    if (!st || !st.voice.pending) return "";
    var p = st.voice.pending;
    st.voice.pending = null;
    if (!yes) { finishPendingBox(p, T.confirmCancelled); return T.confirmCancelled; }
    finishPendingBox(p, "");
    return runAction(p.action, p.center);
  }

  // 実行の直前に、送ったときの中心といまの中心が同じかを見る（違えば実行せず事実文 — 設計書 §4）。
  // 声から確定・承認・保存の API は呼ばない（KV1）。届くのは画面のボタンと同じ操作だけ。
  // 戻り値: 実行できたら ""、できなければ画面に出した事実文（読み上げにも使う）。
  function runAction(act, sentCenter) {
    if (!st || !act) return "";
    if (sentCenter && st.centerRef !== sentCenter) { say("ai", T.confirmStale); return T.confirmStale; }
    var op = str(act.op), target = str(act.target);
    if (op === "spread") {
      var groups = (st.dto && st.dto.groups) || [];
      for (var i = 0; i < groups.length; i++) if (groups[i].key === target) { spread(target); return ""; }
    } else if (op === "unfocus") {
      if (st.focusKey) { unfocus(); return ""; }
    } else if (op === "back") {
      if (goBack(target, null)) return "";
    } else if (op === "open_target") {
      var tgt = st.dto && st.dto.center && st.dto.center.open;
      if (tgt && tgt.kind) { openTarget(tgt, null); return ""; }
    } else if (op === "compare") {
      var id = target.indexOf("paper:") === 0 ? target.slice(6) : "";
      var papers = comparePapers();
      for (var j = 0; j < papers.length; j++) {
        if (papers[j].id === id && window.PaperCompare && window.PaperCompare.open && st.dto) {
          openCompare(papers[j], st.dto.center); // 空間が閉じる（マイクも切れる）
          return "";
        }
      }
    } else if (op === "close") {
      close();
      return "";
    }
    say("ai", T.actionUnavailable);
    return T.actionUnavailable;
  }

  // 通ってきた場所の 1 つ前（ref があればその場所）へ戻る。
  function goBack(ref, onDone) {
    if (!st || !st.trail.length) return false;
    var idx = st.trail.length - 1;
    if (ref) {
      idx = -1;
      for (var i = st.trail.length - 1; i >= 0; i--) if (str(st.trail[i].ref) === ref) { idx = i; break; }
      if (idx < 0) return false;
    }
    var stop = st.trail[idx];
    st.trail = st.trail.slice(0, idx);
    go(stop.ref, { keepTrail: true, onDone: onDone });
    return true;
  }

  // ---------------------------------------------------------------------------
  // 声（エンジンは window.AdminVoiceChat。ここは配線と決まった短い言葉だけ）
  // ---------------------------------------------------------------------------

  function voiceActive() { return !!(st && st.voice.loop && st.voice.loop.isActive()); }

  function voiceSupported() {
    return !!(window.AdminVoiceChat && window.AdminVoiceChat.createLoop &&
      (!window.AdminVoiceChat.isSupported || window.AdminVoiceChat.isSupported()));
  }

  // 🎤 の見た目。録音に対応しない・部品が無いときは消さずに無効 + 理由の 1 行。
  function renderVoiceButton() {
    var b = q(".ks-voice-btn");
    if (!b || !st) return;
    var on = voiceActive();
    b.textContent = on ? T.voiceStop : T.voice;
    b.setAttribute("aria-pressed", String(on));
    b.setAttribute("title", T.voiceLabel);
    b.setAttribute("aria-label", T.voiceLabel);
    b.className = "ks-voice-btn" + (on ? " is-active" : "") + (st.voice.kind === "speaking" ? " is-speaking" : "");
    var ok = voiceSupported();
    b.disabled = !ok;
    if (!ok) {
      setVoiceStatus("error", !window.AdminVoiceChat ? T.voiceNotLoaded
        : (window.isSecureContext === false ? T.voiceInsecure : T.voiceUnsupported));
    }
  }

  function setVoiceStatus(kind, label) {
    var v = q(".ks-voice-status");
    if (!v || !st) return;
    st.voice.kind = kind || "off";
    v.textContent = label || "";
    v.hidden = !label;
    v.className = "ks-voice-status" + (kind && kind !== "off" ? " is-" + kind : "");
  }

  function clearIdle() {
    if (st && st.voice.idle) { window.clearTimeout(st.voice.idle); st.voice.idle = 0; }
  }

  function armIdle() {
    clearIdle();
    var s = st;
    st.voice.idle = window.setTimeout(function () {
      if (s === st && voiceActive()) stopVoice(T.voiceOffIdle);
    }, VOICE_IDLE_OFF_MS);
  }

  function startVoice() {
    if (!st) return;
    if (!voiceSupported()) { renderVoiceButton(); return; }
    toggleBot(true); // 入れると対話の窓は開く
    var holder = {};
    holder.loop = window.AdminVoiceChat.createLoop({
      transcribe: voiceTranscribe,
      speak: voiceSpeak,
      onUtterance: function (text, done) {
        handleUtterance(text, once(function (err, speakText) {
          if (st && speakText) st.voice.lastSpoken = speakText; // 「もう一度」で読み直す文
          done(err, speakText);
        }));
      },
      onStatus: function (kind, label) {
        if (!st || holder.loop !== st.voice.loop) return; // 止めた後の "off" で理由の文を消さない
        if (kind === "listening" && st.voice.heardNothing) {
          st.voice.heardNothing = false;
          setVoiceStatus("error", T.voiceHeardNothing);
        } else {
          setVoiceStatus(kind, label);
        }
        // 聞き取りに戻った（失敗の事実文を残したまま戻る error を含む）ら、声の無い間を数え始める。
        if (kind === "listening" || kind === "error") armIdle(); else clearIdle();
        renderVoiceButton();
      },
      onStopped: function () {
        if (st && holder.loop === st.voice.loop) st.voice.loop = null;
        if (st) { clearIdle(); renderVoiceButton(); }
      }
    });
    st.voice.loop = holder.loop;
    holder.loop.start();
    renderVoiceButton();
  }

  // reason = 状態の行に残す事実文（空なら行を消す）。上の画面を閉じても自動では入れ直さない。
  function stopVoice(reason) {
    if (!st) return;
    clearIdle();
    stopPlayer(false);
    var loop = st.voice.loop;
    st.voice.loop = null;
    if (loop) { try { loop.stop(); } catch (e) { /* noop */ } }
    if (loop || reason) setVoiceStatus("off", reason || "");
    renderVoiceButton();
  }

  function toggleVoice() {
    if (voiceActive() || (st && st.voice.loop)) { stopVoice(T.voiceStopped); return; }
    startVoice();
  }

  function once(fn) {
    var called = false;
    return function (a, b) { if (called) return; called = true; fn(a, b); };
  }

  // 読み上げの再生を止める。resume = true ならエンジンに「読み終えた」と返し、すぐ聞き取りに戻す（§3.2）。
  function stopPlayer(resume) {
    if (!st) return;
    var p = st.voice.player, done = st.voice.playerDone;
    st.voice.player = null;
    st.voice.playerDone = null;
    if (p) { try { p.pause(); } catch (e) { /* noop */ } }
    if (resume && done) done(null, true);
  }

  function interruptSpeech() {
    if (st && st.voice.player) stopPlayer(true);
  }

  // multipart は Content-Type を付けない（apiFetch の _noJson）。node はいまの場所（聞き取りの手がかり — KV8）。
  function voiceTranscribe(blob, done) {
    if (!st) { done(new Error("closed")); return; }
    var s = st;
    var ext = str(blob && blob.type).indexOf("mp4") >= 0 ? "mp4" : "webm";
    var form = new FormData();
    form.append("audio", blob, "speech." + ext);
    if (st.centerRef) form.append("node", st.centerRef);
    deps.apiFetch("/admin/knowledge-space/voice/transcribe?language=ja", { method: "POST", body: form, _noJson: true })
      .then(function (res) {
        return res.json().then(function (data) { return { res: res, data: data }; }, function () { return { res: res, data: null }; });
      })
      .then(function (r) {
        if (s !== st) return;
        if (r.res.status === 429) { stopVoice(str(r.data && r.data.detail) || T.talkFailed); return; }
        if (!r.res.ok) { done(new Error("transcribe")); return; }
        var text = str(r.data && r.data.text).trim();
        if (!text) st.voice.heardNothing = true; // 対話を呼ばず、状態の行に「聞き取れませんでした」
        done(null, text);
      })
      .catch(function (err) { if (s === st) done(err || new Error("transcribe")); });
  }

  function voiceSpeak(text, done) {
    if (!st) { done(null, false); return; }
    var s = st;
    var finish = once(function (err, played) {
      if (s === st) { st.voice.player = null; st.voice.playerDone = null; }
      done(err || null, !!played);
    });
    st.voice.playerDone = finish;
    deps.apiFetch("/admin/knowledge-space/voice/speak", { method: "POST", body: JSON.stringify({ text: text }) })
      .then(function (res) {
        return res.json().then(function (data) { return { res: res, data: data }; }, function () { return { res: res, data: null }; });
      })
      .then(function (r) {
        if (s !== st) return;
        // 上限: 返事は画面に残したまま、事実文を出して聞き取りを止める（KV9）。
        if (r.res.status === 429) { stopVoice(str(r.data && r.data.detail) || T.talkFailed); return; }
        var b64 = str(r.data && r.data.audio_base64);
        if (!r.res.ok || !b64) { finish(null, false); return; }
        if (st.voice.playerDone !== finish) return; // 取り寄せの間に止められた
        var player = new Audio("data:audio/mp3;base64," + b64);
        st.voice.player = player;
        player.onended = function () { finish(null, true); };
        player.onerror = function () { finish(null, false); };
        var playing = player.play();
        if (playing && playing.catch) playing.catch(function () { finish(null, false); });
      })
      .catch(function (err) { finish(err || new Error("speak"), false); });
  }

  // 決まった短い言葉の正規化: 互換文字・空白・句読点を落とし、語尾の揺れを末尾から剥がす。
  function normalizePhrase(text) {
    var s = str(text);
    if (s.normalize) s = s.normalize("NFKC");
    s = s.toLowerCase().replace(/[\s、。，．,.!！?？…・「」『』〜~]/g, "");
    var changed = true;
    while (changed && s) {
      changed = false;
      for (var i = 0; i < PHRASE_TAILS.length; i++) {
        var t = PHRASE_TAILS[i];
        if (s.length > t.length && s.slice(-t.length) === t) { s = s.slice(0, -t.length); changed = true; }
      }
    }
    return s;
  }

  // 発話全体が一致したときだけ {kind, n?} を返す（文の一部の一致では発動しない — §3.1）。
  function matchFixedPhrase(text) {
    var s = normalizePhrase(text);
    if (!s) return null;
    for (var kind in FIXED_PHRASES) {
      if (!FIXED_PHRASES.hasOwnProperty(kind)) continue;
      var list = FIXED_PHRASES[kind];
      for (var i = 0; i < list.length; i++) if (normalizePhrase(list[i]) === s) return { kind: kind };
    }
    var m = ORDINAL_RE.exec(s);
    if (m) return { kind: "ordinal", n: ORDINAL_NUM[m[1]] };
    return null;
  }

  // この経路で移ったら、着いた場所の名前と種類を短く読み上げる（名前と種類は DTO）。
  function arrivedText() {
    var c = st && st.dto && st.dto.center;
    if (!c) return "";
    var tl = typeLabel(c);
    return "「" + short(plainName(c), 40) + "」" + (tl ? "（" + tl + "）" : "") + T.arrivedSuffix;
  }

  function moveAndSay(done) {
    return function (ok, failText) {
      if (!st) return;
      var text = ok ? arrivedText() : str(failText);
      if (text) say("ai", text);
      done(null, text);
    };
  }

  // 声の 1 往復（エンジンの onUtterance）。done(err, 読み上げる文)。
  function handleUtterance(text, done) {
    if (!st) { done(null, ""); return; }
    clearIdle();
    var cmd = matchFixedPhrase(text);
    if (cmd && (cmd.kind === "yes" || cmd.kind === "no") && st.voice.pending) {
      say("me", text);
      // 結果の事実文（取りやめ・実行できなかった）は確かめの枠か対話の窓に出ている。読み上げにだけ使う。
      var reply = resolvePending(cmd.kind === "yes");
      if (!st) return; // 空間が閉じた（比較へ移った・閉じた）
      done(null, reply);
      return;
    }
    if (cmd && cmd.kind !== "yes" && cmd.kind !== "no") {
      cancelPending();
      say("me", text);
      if (cmd.kind === "stop") { stopVoice(T.voiceStopped); return; }
      if (cmd.kind === "repeat") {
        var again = st.voice.lastSpoken || T.nothingToRepeat;
        if (!st.voice.lastSpoken) say("ai", again);
        done(null, again);
        return;
      }
      if (cmd.kind === "back") {
        if (!goBack("", moveAndSay(done))) { say("ai", T.backNone); done(null, T.backNone); }
        return;
      }
      if (cmd.kind === "ordinal") {
        var dest = st.voice.lastDests[cmd.n - 1];
        if (!dest || !str(dest.ref)) { say("ai", T.noDest); done(null, T.noDest); return; }
        go(str(dest.ref), { onDone: moveAndSay(done) });
        return;
      }
    }
    // それ以外（確かめ待ちの無い「はい」「いいえ」を含む）は対話の 1 往復へ。
    sendTalk(text, { spoken: true, onDone: done });
  }

  // ---------------------------------------------------------------------------
  // この会話を控える（クリップボードへ。サーバへ送らない — KV7）
  // ---------------------------------------------------------------------------

  function conversationText() {
    var lines = [T.copyTitle];
    for (var i = 0; i < st.copyLog.length; i++) {
      var e = st.copyLog[i];
      if (e.mirror) lines.push(T.copyAi + "〔" + T.mirrorHead + "〕" + e.mirror);
      lines.push((e.who === "me" ? T.copyMe : T.copyAi) + e.text);
      if (e.dests.length) lines.push(T.copyDests + e.dests.join(" ／ "));
    }
    var trail = [];
    if (st.startName) trail.push(st.startName);
    for (var t = 0; t < st.trail.length; t++) if (trail.indexOf(st.trail[t].name) === -1) trail.push(st.trail[t].name);
    if (st.dto) trail.push(plainName(st.dto.center));
    if (trail.length) lines.push(T.copyTrail + trail.join(" › "));
    return lines.join("\n");
  }

  function copyConversation() {
    if (!st) return;
    var hasTalk = false;
    for (var i = 0; i < st.copyLog.length; i++) if (st.copyLog[i].who === "me") hasTalk = true;
    if (!hasTalk) { setVoiceStatus("info", T.copyEmpty); return; }
    var text = conversationText();
    var s = st;
    function ok() { if (s === st) setVoiceStatus("info", T.copied); }
    function fail() { if (s === st) setVoiceStatus("error", T.copyFailed); }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(ok, function () { if (legacyCopy(text)) ok(); else fail(); });
    } else if (legacyCopy(text)) ok();
    else fail();
  }

  function legacyCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    var done = false;
    try { done = document.execCommand("copy"); } catch (e) { done = false; }
    document.body.removeChild(ta);
    return done;
  }

  // 対話が使えないとき: 失敗の事実文を出し、決定論の検索（非LLM）の結果があれば行き先として添える。
  function talkFailed(message) {
    say("ai", T.talkFailed);
    var s = st;
    deps.apiFetch("/admin/knowledge-space/search?q=" + encodeURIComponent(message.slice(0, 200)))
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (s !== st || !data) return;
        var results = data.results || [], chips = [];
        for (var i = 0; i < results.length; i++) chips.push(nodeChip(results[i], ""));
        if (chips.length) say("ai", T.talkSearchFound, { chips: chips });
        else if (str(data.fact)) say("ai", data.fact);
      })
      .catch(function () { /* 検索も届かなければ失敗の文だけ */ });
  }

  function removeNode(n) { if (n && n.parentNode) n.parentNode.removeChild(n); }

  // ---------------------------------------------------------------------------
  // 操作
  // ---------------------------------------------------------------------------

  function pick(x, y) {
    var best = null, bd = 1e9, drawn = st.drawn || [];
    for (var i = 0; i < drawn.length; i++) {
      var d = drawn[i], dd = Math.sqrt((d.x - x) * (d.x - x) + (d.y - y) * (d.y - y));
      if (dd <= Math.max(d.r + 7, 12) && dd < bd) { bd = dd; best = d; }
    }
    return best;
  }

  function ringEntry(ref) {
    var ring = (st.cur && st.cur.ring) || [];
    for (var i = 0; i < ring.length; i++) if (ring[i].ref === ref) return ring[i];
    return null;
  }

  function showTip(p, x, y) {
    var tip = q(".ks-tip");
    if (!tip) return;
    if (!p) { tip.style.display = "none"; return; }
    var n = st.cur.nodes[p.id];
    tip.textContent = "";
    tip.appendChild(el("span", "", plainName(n)));
    var sub = typeLabel(n), re = p.id !== st.centerRef ? ringEntry(p.id) : null;
    if (re && re.groupLabel) sub += (sub ? " ／ " : "") + re.groupLabel + (re.status ? "（" + re.status + "）" : "");
    if (sub) tip.appendChild(el("small", "", sub));
    tip.style.display = "block";
    tip.style.left = Math.max(8, Math.min(x + 14, st.W - 290)) + "px";
    tip.style.top = Math.max(8, y - 12) + "px";
  }

  function bindEvents(ov) {
    var cv = ov.querySelector(".ks-canvas");
    listen(ov.querySelector(".ks-close"), "click", function () { close(); });
    listen(ov.querySelector(".ks-unfocus"), "click", unfocus);
    listen(ov.querySelector(".ks-bot-btn"), "click", function () { toggleBot(); });
    listen(ov.querySelector(".ks-search"), "submit", function (ev) {
      ev.preventDefault();
      runSearch(str(ov.querySelector(".ks-search-input").value).trim());
    });
    listen(ov.querySelector(".ks-bot-form"), "submit", function (ev) {
      ev.preventDefault();
      var input = ov.querySelector(".ks-bot-input"), msg = str(input.value).trim();
      if (!msg) return;
      input.value = "";
      sendTalk(msg);
    });
    listen(ov.querySelector(".ks-voice-btn"), "click", toggleVoice);
    listen(ov.querySelector(".ks-talk-copy"), "click", copyConversation);
    // 読み上げの中断（§3.2）: 状態の行を押す・点や一覧・帯を押す・Space キー。止めたらすぐ聞き取りに戻る。
    listen(ov.querySelector(".ks-voice-status"), "click", interruptSpeech);
    listen(ov.querySelector(".ks-panel"), "click", interruptSpeech, true);
    listen(ov.querySelector(".ks-nav"), "click", interruptSpeech, true);
    listen(window, "resize", resize);
    // 図の上の帯（検索の結果・図の事実文）や対話の窓で図の枠の大きさが変わったときも描き直す。
    if (window.ResizeObserver) {
      st.ro = new window.ResizeObserver(function () { resize(); });
      st.ro.observe(ov.querySelector(".ks-view"));
    }
    listen(document, "keydown", function (e) {
      if (!st || ov.hidden) return;
      if ((e.key === " " || e.code === "Space" || e.keyCode === 32) && st.voice.player) {
        var ae = document.activeElement, tag = ae && ae.tagName ? ae.tagName.toLowerCase() : "";
        if (tag !== "input" && tag !== "textarea" && tag !== "button" && tag !== "select" && !(ae && ae.isContentEditable)) {
          e.preventDefault();
          interruptSpeech();
        }
        return;
      }
      if (e.key !== "Escape" && e.keyCode !== 27) return;
      var mc = document.getElementById("method-card-modal");
      if (mc && !mc.hidden) return; // 手法のカードが上に開いていれば、そちらが閉じる
      var bot = ov.querySelector(".ks-bot"), sOut = ov.querySelector(".ks-search-out");
      if (sOut && !sOut.hidden) hideSearchOut();
      else if (bot && !bot.hidden) toggleBot(false);
      else close();
    });
    listen(cv, "pointerdown", function (e) {
      st.drag = { x: e.clientX, y: e.clientY, moved: false };
      if (cv.setPointerCapture) { try { cv.setPointerCapture(e.pointerId); } catch (err) { /* noop */ } }
      cv.classList.add("ks-dragging");
    });
    listen(cv, "pointermove", function (e) {
      if (!st || !st.cur) return;
      var b = cv.getBoundingClientRect(), x = e.clientX - b.left, y = e.clientY - b.top;
      if (st.drag) {
        var dx = e.clientX - st.drag.x, dy = e.clientY - st.drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 3) st.drag.moved = true;
        st.cam.yaw += dx * 0.006;
        st.cam.pitch = Math.max(-0.25, Math.min(1.1, st.cam.pitch + dy * 0.004));
        st.drag.x = e.clientX; st.drag.y = e.clientY;
        showTip(null);
        draw();
        return;
      }
      var p = pick(x, y), h = p ? p.id : null;
      if (h !== st.hover) { st.hover = h; draw(); }
      showTip(p, x, y);
    });
    listen(cv, "pointerup", function (e) {
      if (!st || !st.cur) return;
      var b = cv.getBoundingClientRect(), d = st.drag;
      st.drag = null;
      cv.classList.remove("ks-dragging");
      if (!d || d.moved) return;
      var p = pick(e.clientX - b.left, e.clientY - b.top);
      if (!p || p.id === st.centerRef) return;
      interruptSpeech();
      var n = st.cur.nodes[p.id];
      var re = ringEntry(p.id);
      if (n && n.bundle) spread(n.bundle);
      else if (re && re.item) goFromItem(re.item);
      else go(p.id);
    });
    listen(cv, "pointerleave", function () {
      if (!st) return;
      showTip(null);
      if (st.hover) { st.hover = null; draw(); }
    });
    listen(cv, "wheel", function (e) {
      e.preventDefault();
      st.cam.dist = Math.max(6, Math.min(17, st.cam.dist + e.deltaY * 0.01));
      draw();
    }, { passive: false });
  }

  // ---------------------------------------------------------------------------
  // 公開 API
  // ---------------------------------------------------------------------------

  window.KnowledgeSpace = {
    init: function (options) {
      options = options || {};
      deps.apiFetch = options.apiFetch || null;
      deps.escHtml = options.escHtml || null;
    },
    open: open,
    close: close,
    // 画面の確認用（読み取りのみ）: いま描いている点の位置と大きさ。点の端を押す確認に使う。
    drawnPoints: function () {
      var out = [], drawn = (st && st.drawn) || [];
      for (var i = 0; i < drawn.length; i++) {
        out.push({ id: drawn[i].id, x: drawn[i].x, y: drawn[i].y, r: drawn[i].r, role: drawn[i].role });
      }
      return out;
    },
    // 画面の確認用: 文字起こし済みの文を声の 1 往復に入れる（マイク・文字起こし・読み上げを通さない。
    // 読み上げる文は voiceState().lastSpoken に入る）。drawnPoints と同じ扱いの確認用。
    voiceSay: function (text) {
      if (!st || !str(text)) return;
      var s = st;
      handleUtterance(str(text), once(function (err, speakText) {
        if (s === st && speakText) st.voice.lastSpoken = speakText;
      }));
    },
    // 画面の確認用（読み取りのみ）: 聞き取り中か・確かめ待ちの操作・直前の読み上げ文。
    voiceState: function () {
      if (!st) return null;
      var p = st.voice.pending;
      return {
        active: voiceActive(), status: st.voice.kind,
        pending: p ? { op: str(p.action.op), target: str(p.action.target), confirm_text: str(p.action.confirm_text) } : null,
        lastSpoken: st.voice.lastSpoken
      };
    },
    // 画面の確認用（読み取りのみ）: いま描いている線（両端と確かさ）。束・2 つ先の線の実線/点線の確認に使う。
    drawnEdges: function () {
      var out = [], edges = (st && st.cur && st.cur.edges) || [];
      for (var i = 0; i < edges.length; i++) out.push({ a: edges[i].a, b: edges[i].b, sure: !!edges[i].sure, near: !!edges[i].near });
      return out;
    }
  };
})();
