/*
 * 作業台（Workbench）— 利用者が自分の枠と部品を立て、コーパスと AI にぶつけて鍛える画面。
 *
 * 正本: docs/features/workbench_design.md（WB1〜WB8・§5 API・§8 画面）。
 * API は /api/me/workbench/...（本人のみ。レスポンスの形は backend/api/routes/workbench.py が正）。
 *
 * 守ること:
 *   - 文字は textContent で入れる（論文の題・AI の文・本人の文を innerHTML に入れない）。
 *     DOM は el() で組み立て、要素を空にするときは replaceChildren() を使う。
 *   - サーバが返すラベル（kind_label / source_label / nearness_label / layer_label / status_label）は
 *     素通しする。JS に訳語の表を作らない。
 *   - ポーリングしない。更新は操作の後と、手動の「更新」ボタンだけ。
 *   - 数は本人に見せる（WB6）。ただし available:false のときは facts を出し、数を偽らない。
 *   - AI が作った対立する枠（origin === "ai_rival"）は読み取り専用。本人の枠へ写す操作は作らない（WB4）。
 *   - 反例役・対立する枠の API が未実装（404 / 405）でも画面は壊れない（事実文を出すだけ）。
 *   - data-ui-anchor は付けない（このページにインスペクト・モードは無い）。
 */
(function () {
  "use strict";

  const TOKEN_KEY = "eg_token";
  const BASE = "/api/me/workbench";
  const ORIGIN_AI_RIVAL = "ai_rival";
  const DISCLOSURE_KIND = "workbench";

  const state = {
    token: null,
    role: "STUDENT",
    tab: "frames",
    frames: [],
    frameDetail: null,
    lastFit: null,        // {frameId, data} — 直近に計算した当てはまり（差の表示用）
    challengeNotice: null, // {frameId, facts[], dropped}
    rival: null,          // {frameId, data}
    compare: null,        // {frameId, data}
    papers: null,
    parts: [],
    framesFailed: false,  // 一覧の取得に失敗した（空と区別する — S1 所見 9）
    partsFailed: false,
    hints: null,          // 枠を作る場面の手がかり（名前の列挙）
    summaries: {},        // {document_id: 論文の要約}（AI の指摘の根拠を確かめる入口）
    attackVocab: null,    // 攻略の読みの選択肢（GET /attack-vocab）
    busy: false,
  };

  // -------------------------------------------------------------------------
  // DOM ヘルパ（文字は必ず textContent）
  // -------------------------------------------------------------------------

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        const value = attrs[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "text") node.textContent = String(value);
        else if (key === "className") node.className = value;
        else if (key === "onClick") node.addEventListener("click", value);
        else if (key === "onSubmit") node.addEventListener("submit", value);
        else if (key === "onChange") node.addEventListener("change", value);
        else if (value === true) node.setAttribute(key, "");
        else node.setAttribute(key, String(value));
      });
    }
    appendChildren(node, children);
    return node;
  }

  function appendChildren(node, children) {
    if (children === null || children === undefined) return;
    const list = Array.isArray(children) ? children : [children];
    list.forEach(function (child) {
      if (child === null || child === undefined || child === false) return;
      if (Array.isArray(child)) appendChildren(node, child);
      else if (typeof child === "string" || typeof child === "number") node.appendChild(document.createTextNode(String(child)));
      else node.appendChild(child);
    });
  }

  function clear(node) {
    if (node) node.replaceChildren();
  }

  function $(id) {
    return document.getElementById(id);
  }

  function factList(facts) {
    const items = (facts || []).filter(Boolean);
    if (!items.length) return null;
    return el("ul", { className: "wb-facts" }, items.map(function (f) { return el("li", { text: f }); }));
  }

  function emptyLine(text) {
    return el("p", { className: "wb-empty", text: text });
  }

  /**
   * LaTeX を描く。KaTeX の呼び出しは共有の口 EGMath.renderToString（math-macros.js）だけを通す
   * （マクロ表・描けない式の代替を画面ごとに持たない）。口が無いときは文字のまま（textContent）。
   * 口が返す HTML は DOMParser で組み立てて差し込む（innerHTML を使わない）。
   */
  function mathNode(latex, display) {
    const node = el("span", { className: display ? "wb-math wb-math-display" : "wb-math" });
    const text = String(latex || "");
    if (window.EGMath && text) {
      try {
        const html = window.EGMath.renderToString(text, { displayMode: Boolean(display), throwOnError: false });
        const parsed = new DOMParser().parseFromString(String(html || ""), "text/html");
        node.replaceChildren.apply(node, Array.prototype.slice.call(parsed.body.childNodes));
        if (node.childNodes.length) return node;
      } catch (_) { /* 下の文字の描画へ */ }
    }
    node.textContent = text;
    return node;
  }

  /** 「$…$」を含む文を、数式は KaTeX・それ以外は文字で描く。 */
  function richText(text, className) {
    const box = el("span", { className: className || "" });
    const parts = String(text || "").split(/(\$[^$]+\$)/);
    parts.forEach(function (part) {
      if (!part) return;
      if (part.length > 2 && part.charAt(0) === "$" && part.charAt(part.length - 1) === "$") {
        box.appendChild(mathNode(part.slice(1, -1), false));
      } else {
        box.appendChild(document.createTextNode(part));
      }
    });
    return box;
  }

  function flash(text, kind) {
    const box = $("wb-flash");
    if (!box) return;
    if (!text) {
      box.hidden = true;
      box.textContent = "";
      return;
    }
    box.textContent = text;
    box.className = "wb-flash" + (kind === "error" ? " wb-flash-error" : "");
    box.hidden = false;
  }

  function linesToArray(text) {
    return String(text || "")
      .split(/\r?\n/)
      .map(function (s) { return s.trim(); })
      .filter(Boolean);
  }

  function signed(n) {
    if (n === null || n === undefined) return "";
    if (n > 0) return "+" + n;
    return String(n);
  }

  // -------------------------------------------------------------------------
  // 認証と API
  // -------------------------------------------------------------------------

  function parseJwtPayload(token) {
    try {
      const parts = token.split(".");
      if (parts.length !== 3) return null;
      return JSON.parse(atob(parts[1].replace(/-/g, "+").replace(/_/g, "/")));
    } catch (e) {
      return null;
    }
  }

  function goLogin() {
    // 学習画面がログイン画面を出す（トークンは学習画面と共用 = eg_token）。
    window.location.href = "/";
  }

  function detailText(data, status) {
    const detail = data && data.detail;
    if (typeof detail === "string" && detail) return detail;
    if (Array.isArray(detail) && detail.length) {
      return detail.map(function (d) { return (d && d.msg) || ""; }).filter(Boolean).join(" / ") || "入力を確かめてください。";
    }
    if (status === 429) return "本日の上限に達しました。";
    return "処理できませんでした（" + status + "）。";
  }

  async function rawFetch(path, opts) {
    const options = opts || {};
    const headers = Object.assign({}, options.headers || {});
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    const res = await fetch(path, Object.assign({}, options, { headers: headers }));
    if (res.status === 401) {
      try { localStorage.removeItem(TOKEN_KEY); } catch (_) { /* noop */ }
      if (window.DisclosureNote) window.DisclosureNote.invalidate();
      goLogin();
      throw new Error("Unauthorized");
    }
    return res;
  }

  // 可視性の事実文（disclosure-note.js）用。パスは "/api" からの相対で渡ってくる。
  function disclosureFetch(path, opts) {
    return rawFetch("/api" + path, opts);
  }

  /** 作業台 API を呼ぶ。{ok, status, data} を返す（例外は通信失敗のときだけ）。 */
  async function api(path, opts) {
    const options = Object.assign({}, opts || {});
    const headers = Object.assign({}, options.headers || {});
    if (options.json !== undefined) {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(options.json);
      delete options.json;
    }
    options.headers = headers;
    const res = await rawFetch(BASE + path, options);
    let data = null;
    try { data = await res.json(); } catch (_) { data = null; }
    return { ok: res.ok, status: res.status, data: data };
  }

  /** 未実装の経路（ルートが無い）かどうか。枠が見つからない 404 とは detail で区別する。 */
  function isMissingRoute(result) {
    if (result.status === 405) return true;
    if (result.status === 404) {
      const detail = result.data && result.data.detail;
      return detail === "Not Found" || !detail;
    }
    return false;
  }

  /**
   * 応答を待ちきれなかった（ゲートウェイの待ち時間切れ 504）。AI の処理は裏で続き、結果は
   * 記帳されることがあるので「失敗」と断定しない（N8）。更新で拾える。
   */
  function isGatewayTimeout(result) {
    return result && result.status === 504;
  }

  const SLOW_AI_TEXT = "時間がかかっています。AI の処理は続いていることがあります。少し待ってから「更新」を押すと、届いた結果を確かめられます。";

  async function guarded(fn) {
    if (state.busy) return;
    state.busy = true;
    document.body.classList.add("wb-busy");
    try {
      await fn();
    } catch (err) {
      if (err && err.message !== "Unauthorized") flash("サーバーに接続できませんでした。", "error");
    } finally {
      state.busy = false;
      document.body.classList.remove("wb-busy");
    }
  }

  // -------------------------------------------------------------------------
  // 面の切り替え
  // -------------------------------------------------------------------------

  function switchTab(tab) {
    state.tab = tab;
    document.querySelectorAll("[data-wb-tab]").forEach(function (btn) {
      const on = btn.getAttribute("data-wb-tab") === tab;
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
    });
    document.querySelectorAll("[data-wb-face]").forEach(function (face) {
      face.hidden = face.getAttribute("data-wb-face") !== tab;
    });
    flash("");
    if (tab === "frames") guarded(loadFrames);
    if (tab === "parts") guarded(loadParts);
    if (tab === "papers") guarded(loadPapers);
  }

  // -------------------------------------------------------------------------
  // 論文（一覧と取り込み）
  // -------------------------------------------------------------------------

  async function ensurePapers(force) {
    if (state.papers && !force) return state.papers;
    const result = await api("/papers");
    state.papers = result.ok ? ((result.data && result.data.papers) || []) : [];
    return state.papers;
  }

  /** documents.status（内部の状態語）を利用者向けの短い言い方にする。ラベルの表は持たない。 */
  function paperStateText(status) {
    if (status === "completed") return "解析済み";
    if (status === "failed") return "解析できませんでした";
    return "解析中または順番待ち";
  }

  async function loadPapers() {
    await ensurePapers(true);
    renderPapers();
  }

  function renderPapers() {
    const box = $("wb-paper-list");
    clear(box);
    const papers = state.papers || [];
    if (!papers.length) {
      box.appendChild(emptyLine("読める論文はまだありません。上の「論文を取り込む」から PDF か TeX の .tar.gz を取り込めます。"));
      return;
    }
    papers.forEach(function (p) {
      box.appendChild(
        el("div", { className: "wb-card wb-paper" }, [
          el("div", { className: "wb-paper-title", text: p.title || "（題なし）" }),
          el("div", { className: "wb-meta" }, [
            el("span", { className: "wb-chip", text: paperStateText(p.status) }),
            p.is_mine ? el("span", { className: "wb-chip wb-chip-mine", text: "自分が取り込んだ" }) : null,
          ]),
        ])
      );
    });
  }

  async function onUpload(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const input = form.querySelector('input[type="file"]');
    const file = input && input.files && input.files[0];
    if (!file) {
      flash("取り込むファイルを選んでください。", "error");
      return;
    }
    await guarded(async function () {
      const body = new FormData();
      body.append("file", file);
      const res = await rawFetch(BASE + "/papers/upload", { method: "POST", body: body });
      let data = null;
      try { data = await res.json(); } catch (_) { data = null; }
      if (!res.ok) {
        // 429（一日の上限）もサーバの事実文をそのまま出す。残りの回数は出さない。
        flash(detailText(data, res.status), "error");
        return;
      }
      form.reset();
      flash("取り込みを受け付けました。解析が終わるまで時間がかかります。「更新」で状態を確かめられます。");
      await ensurePapers(true);
      renderPapers();
    });
  }

  // -------------------------------------------------------------------------
  // 枠の一覧と作成
  // -------------------------------------------------------------------------

  async function loadFrames() {
    const result = await api("/frames");
    state.framesFailed = !result.ok;
    // 取得に失敗したときは、前に読めた一覧を消さない（「枠がない」と見せない）。
    if (result.ok) state.frames = (result.data && result.data.frames) || [];
    if (!result.ok) flash(detailText(result.data, result.status), "error");
    renderFrameList();
  }

  function renderFrameList() {
    const box = $("wb-frame-list");
    clear(box);
    if (state.framesFailed) {
      box.appendChild(el("p", {
        className: "wb-notice",
        text: "枠の一覧を読み込めませんでした。枠が消えたわけではありません。少し待ってから「更新」を押してください。",
      }));
      if (!state.frames.length) return;
    }
    if (!state.frames.length) {
      box.appendChild(emptyLine("まだ枠がありません。最初の一歩は、問いを 1 つ書いて枠を作ることです。"));
      return;
    }
    state.frames.forEach(function (f) {
      const isRival = f.origin === ORIGIN_AI_RIVAL;
      box.appendChild(
        el("div", { className: "wb-card wb-frame-row" + (f.status === "archived" ? " wb-retired" : "") }, [
          el("div", { className: "wb-frame-row-main" }, [
            el("div", { className: "wb-frame-title", text: f.title || "（題なし）" }),
            f.question ? el("div", { className: "wb-frame-question", text: f.question }) : null,
            el("div", { className: "wb-meta" }, [
              isRival ? el("span", { className: "wb-chip wb-chip-ai", text: "AI が作った対立する枠（読み取り専用）" }) : null,
              f.status === "archived" ? el("span", { className: "wb-chip", text: "退いた枠" }) : null,
              el("span", { className: "wb-chip", text: f.scope_mode === "selected" ? "範囲: 選んだ論文" : "範囲: 読める論文すべて" }),
            ]),
          ]),
          el("button", {
            type: "button",
            className: "wb-btn",
            text: "開く",
            onClick: function () { guarded(function () { return openFrame(f.id); }); },
          }),
        ])
      );
    });
  }

  async function onScopeModeChange() {
    const form = $("wb-frame-create");
    const mode = form.querySelector('input[name="scope_mode"]:checked').value;
    const box = $("wb-scope-docs");
    if (mode !== "selected") {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    clear(box);
    box.appendChild(emptyLine("論文を読み込んでいます…"));
    const papers = await ensurePapers(false);
    clear(box);
    if (!papers.length) {
      box.appendChild(emptyLine("読める論文がまだありません。「論文」の面から取り込めます。"));
      return;
    }
    papers.forEach(function (p) {
      box.appendChild(
        el("label", { className: "wb-inline wb-scope-doc" }, [
          el("input", { type: "checkbox", name: "scope_doc", value: p.document_id }),
          el("span", { text: p.title || "（題なし）" }),
        ])
      );
    });
  }

  async function onCreateFrame(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const title = form.elements.title.value.trim();
    const question = form.elements.question.value.trim();
    const mode = form.querySelector('input[name="scope_mode"]:checked').value;
    const ids = Array.prototype.map.call(form.querySelectorAll('input[name="scope_doc"]:checked'), function (c) { return c.value; });
    if (!title && !question) {
      flash("題か問いのどちらかを書いてください。", "error");
      return;
    }
    if (mode === "selected" && !ids.length) {
      flash("範囲を「選んだ論文」にしたときは、論文を 1 つ以上選んでください。", "error");
      return;
    }
    await guarded(async function () {
      const result = await api("/frames", {
        method: "POST",
        json: { title: title, question: question, scope_mode: mode, scope_document_ids: ids },
      });
      if (!result.ok) {
        flash(detailText(result.data, result.status), "error");
        return;
      }
      form.reset();
      $("wb-scope-docs").hidden = true;
      flash("枠を作りました。左の欄からノード（軸・領域・概念）を足していきます。");
      await loadFrames();
      showFrameDetail(result.data);
    });
  }

  // -------------------------------------------------------------------------
  // 枠を開く
  // -------------------------------------------------------------------------

  async function openFrame(frameId) {
    const result = await api("/frames/" + encodeURIComponent(frameId));
    if (!result.ok) {
      flash(detailText(result.data, result.status), "error");
      return;
    }
    showFrameDetail(result.data);
  }

  async function reloadFrame() {
    if (!state.frameDetail) return;
    await openFrame(state.frameDetail.frame.id);
  }

  function closeFrame() {
    state.frameDetail = null;
    $("wb-frame-view").hidden = true;
    $("wb-frames-home").hidden = false;
    guarded(loadFrames);
  }

  function showFrameDetail(detail) {
    state.frameDetail = detail;
    $("wb-frames-home").hidden = true;
    $("wb-frame-view").hidden = false;
    renderFrameView();
  }

  function isReadOnly(frame) {
    return frame && frame.origin === ORIGIN_AI_RIVAL;
  }

  function activeNodes(detail) {
    return (detail.nodes || []).filter(function (n) { return n.status !== "retired"; });
  }

  function placeableNodes(detail) {
    return activeNodes(detail).filter(function (n) { return n.kind === "region" || n.kind === "concept"; });
  }

  function renderFrameView() {
    const detail = state.frameDetail;
    const view = $("wb-frame-view");
    clear(view);
    if (!detail || !detail.frame) return;
    const frame = detail.frame;
    const readOnly = isReadOnly(frame);

    view.appendChild(
      el("div", { className: "wb-frame-head" }, [
        el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "← 枠の一覧へ", onClick: closeFrame }),
        el("button", {
          type: "button",
          className: "wb-btn wb-btn-ghost",
          text: "更新",
          onClick: function () { guarded(reloadFrame); },
        }),
      ])
    );

    view.appendChild(renderFrameSummary(detail, readOnly));
    if (readOnly) {
      view.appendChild(
        el("p", {
          className: "wb-notice",
          text: "この枠は AI が作った対立する枠です。読み取り専用で、あなたの枠へ写す操作はありません。取り入れたい切り方があれば、あなたの枠に自分の言葉で書いてください。",
        })
      );
    }
    const additions = detail.scope_additions || [];
    if (additions.length && !readOnly) {
      view.appendChild(el("div", { className: "wb-card wb-notice" }, [
        el("p", { text: detail.scope_additions_fact || "" }),
        docTitleList(additions),
        el("button", {
          type: "button",
          className: "wb-btn",
          text: "範囲に足す",
          onClick: function () {
            guarded(async function () {
              const ids = (frame.scope_document_ids || []).concat(additions.map(function (d) { return d.document_id; }));
              const result = await api("/frames/" + encodeURIComponent(frame.id), {
                method: "PATCH",
                json: { scope_document_ids: ids },
              });
              if (!result.ok) {
                flash(detailText(result.data, result.status), "error");
                return;
              }
              flash("範囲に足しました。「当てはまりを計算する」で、足した論文がどこに入るかが出ます。");
              showFrameDetail(result.data);
            });
          },
        }),
      ]));
    }
    view.appendChild(renderFitArea(detail, readOnly));

    view.appendChild(
      el("div", { className: "wb-columns" }, [
        el("div", { className: "wb-col wb-col-nodes" }, renderNodesColumn(detail, readOnly)),
        el("div", { className: "wb-col wb-col-placed" }, renderPlacedColumn(detail, readOnly)),
        el("div", { className: "wb-col wb-col-side" }, renderSideColumn(detail, readOnly)),
      ])
    );

    view.appendChild(renderCompareArea(detail));
    if (state.rival && state.rival.frameId === frame.id) view.appendChild(renderRivalArea(state.rival.data));
  }

  function renderFrameSummary(detail, readOnly) {
    const frame = detail.frame;
    const box = el("div", { className: "wb-card wb-frame-summary" }, [
      el("h2", { className: "wb-frame-title", text: frame.title || "（題なし）" }),
      el("div", { className: "wb-frame-question" }, [
        el("span", { className: "wb-label", text: "問い: " }),
        el("span", { text: frame.question || "（まだ書いていません）" }),
      ]),
      el("div", { className: "wb-meta" }, [
        el("span", { className: "wb-chip", text: frame.scope_mode === "selected" ? "範囲: 選んだ論文" : "範囲: 読める論文すべて" }),
        el("span", { className: "wb-chip", text: "範囲の論文 " + (detail.scope_documents || []).length + " 本" }),
        frame.status === "archived" ? el("span", { className: "wb-chip", text: "退いた枠" }) : null,
      ]),
    ]);
    if (readOnly) return box;

    const editForm = el("form", { className: "wb-form wb-inline-form", hidden: true }, [
      el("label", null, ["題", el("input", { type: "text", name: "title", maxlength: "200", value: frame.title || "" })]),
      el("label", null, ["問い", el("textarea", { name: "question", rows: "2", maxlength: "2000", text: frame.question || "" })]),
      el("button", { type: "submit", className: "wb-btn wb-btn-primary", text: "保存する" }),
    ]);
    editForm.addEventListener("submit", function (event) {
      event.preventDefault();
      guarded(async function () {
        const result = await api("/frames/" + encodeURIComponent(frame.id), {
          method: "PATCH",
          json: { title: editForm.elements.title.value.trim(), question: editForm.elements.question.value.trim() },
        });
        if (!result.ok) {
          flash(detailText(result.data, result.status), "error");
          return;
        }
        flash("題と問いを保存しました。");
        showFrameDetail(result.data);
      });
    });
    const archived = frame.status === "archived";
    box.appendChild(
      el("div", { className: "wb-actions" }, [
        el("button", {
          type: "button",
          className: "wb-btn wb-btn-ghost",
          text: "題と問いを直す",
          onClick: function () { editForm.hidden = !editForm.hidden; },
        }),
        el("button", {
          type: "button",
          className: "wb-btn wb-btn-ghost",
          text: archived ? "枠を戻す" : "枠を退ける",
          onClick: function () {
            if (!archived && !window.confirm("この枠を退けます。消えはせず、一覧に「退いた枠」として残ります。")) return;
            guarded(async function () {
              const result = await api("/frames/" + encodeURIComponent(frame.id), {
                method: "PATCH",
                json: { status: archived ? "active" : "archived" },
              });
              if (!result.ok) {
                flash(detailText(result.data, result.status), "error");
                return;
              }
              showFrameDetail(result.data);
            });
          },
        }),
      ])
    );
    box.appendChild(editForm);
    return box;
  }

  // -------------------------------------------------------------------------
  // 当てはまり（数と差）と AI の操作
  // -------------------------------------------------------------------------

  function docTitleList(items, emptyText) {
    if (!items || !items.length) return emptyText ? emptyLine(emptyText) : null;
    return el("ul", { className: "wb-doc-list" }, items.map(function (d) {
      return el("li", { className: "wb-doc-title", text: d.title || "（題なし）" });
    }));
  }

  function renderFitArea(detail, readOnly) {
    const frame = detail.frame;
    const area = el("div", { className: "wb-card wb-fit" });
    area.appendChild(el("h3", { text: "当てはまり" }));

    if (!readOnly) {
      const actions = el("div", { className: "wb-actions" }, [
        el("button", {
          type: "button",
          className: "wb-btn wb-btn-primary",
          text: "当てはまりを計算する",
          onClick: function () { guarded(computeFit); },
        }),
        el("button", {
          type: "button",
          className: "wb-btn",
          text: "AI に反例を探させる",
          onClick: function () { guarded(requestChallenges); },
        }),
        el("button", {
          type: "button",
          className: "wb-btn",
          text: "AI に対立する枠を作らせる",
          onClick: function () { guarded(requestRival); },
        }),
      ]);
      area.appendChild(actions);
      // 外部 AI に渡る操作のそばに、可視性の事実文（取得できなければ何も出さない）。
      const disclosure = el("div", { className: "wb-disclosure" });
      area.appendChild(disclosure);
      if (window.DisclosureNote) window.DisclosureNote.mount(disclosure, DISCLOSURE_KIND);
    }

    if (detail.fit_is_stale && detail.stale_fact) {
      area.appendChild(el("p", { className: "wb-notice", text: detail.stale_fact }));
    }

    const recent = state.lastFit && state.lastFit.frameId === frame.id ? state.lastFit.data : null;
    if (recent) {
      area.appendChild(renderFitResult(recent));
    } else {
      const fits = detail.fits || [];
      if (!fits.length) {
        area.appendChild(emptyLine(readOnly
          ? "この枠の当てはまりの記録はまだありません。"
          : "まだ計算していません。ノード（領域か概念）を足してから「当てはまりを計算する」を押すと、論文が置けたか・はみ出したかが数で出ます。"));
      } else {
        area.appendChild(renderFitRecord(fits[0], fits[1] || null));
      }
    }

    if (state.challengeNotice && state.challengeNotice.frameId === frame.id) {
      const notice = state.challengeNotice;
      const facts = factList(notice.facts);
      if (facts) area.appendChild(facts);
      if (notice.dropped) {
        area.appendChild(el("p", {
          className: "wb-hint",
          text: "根拠の引用が渡した材料に見つからなかったため、落とした指摘があります（" + notice.dropped + " 件）。",
        }));
      }
    }
    return area;
  }

  function countsLine(placed, overflow) {
    return el("div", { className: "wb-counts" }, [
      el("span", { className: "wb-count" }, [el("span", { className: "wb-count-num", text: String(placed) }), " 本 置けた"]),
      el("span", { className: "wb-count" }, [el("span", { className: "wb-count-num", text: String(overflow) }), " 本 はみ出した"]),
    ]);
  }

  /** 置き方の決め方（サーバの文をそのまま）と、軸ごとの数。 */
  function appendFitMethod(box, fit) {
    if (fit.method_label) box.appendChild(el("p", { className: "wb-hint", text: fit.method_label + "。" }));
    const axes = (fit.axes || []).filter(function (a) { return a.axis_id; });
    if (axes.length > 1) {
      box.appendChild(el("ul", { className: "wb-axis-counts" }, axes.map(function (a) {
        return el("li", { text: "軸「" + (a.label || "") + "」: 置けた " + a.placed_count + " 本 / はみ出した " + a.overflow_count + " 本" });
      })));
    }
  }

  /** POST /fit の応答（差つき）を描く。 */
  function renderFitResult(data) {
    const box = el("div", { className: "wb-fit-result" });
    const fit = data.fit;
    if (data.available === false) {
      box.appendChild(el("p", {
        className: "wb-notice",
        text: "自動の配置は今回できませんでした。下の数は、あなたが自分で置いた論文だけを数えたものです。",
      }));
    }
    if (fit) {
      box.appendChild(countsLine(fit.placed_count, fit.overflow_count));
      appendFitMethod(box, fit);
    }
    const facts = factList(data.facts);
    if (facts) box.appendChild(facts);
    const diff = data.diff || {};
    if (diff.has_previous) {
      const moved = diff.moved || [];
      const diffFacts = factList(diff.facts);
      if (diffFacts) box.appendChild(diffFacts);
      box.appendChild(el("div", { className: "wb-diff" }, [
        el("span", {
          text: "前回から: 置けた " + signed(diff.placed_change) + " 本 / はみ出した " + signed(diff.overflow_change) +
            " 本 / ノードを移った " + moved.length + " 本",
        }),
      ]));
      box.appendChild(el("div", { className: "wb-diff-lists" }, [
        el("div", null, [
          el("h4", { text: "新しく置けた論文（入った場所）" }),
          (diff.newly_placed || []).length
            ? el("ul", { className: "wb-doc-list" }, diff.newly_placed.map(function (d) {
              return el("li", null, [
                el("div", { className: "wb-doc-title", text: d.title || "（題なし）" }),
                (d.to_labels || []).length ? el("div", { className: "wb-hint", text: "→ " + d.to_labels.join("・") }) : null,
              ]);
            }))
            : emptyLine("ありません。"),
        ]),
        el("div", null, [el("h4", { text: "新しくはみ出した論文" }), docTitleList(diff.newly_overflow, "ありません。")]),
        el("div", null, [
          el("h4", { text: "ノードを移った論文（前 → 後）" }),
          moved.length
            ? el("ul", { className: "wb-doc-list" }, moved.map(function (m) {
              return el("li", null, [
                el("div", { className: "wb-doc-title", text: m.title || "（題なし）" }),
                el("div", { className: "wb-hint", text: ((m.from_labels || []).join("・") || "（なし）") + " → " + ((m.to_labels || []).join("・") || "（なし）") }),
              ]);
            }))
            : emptyLine("ありません。"),
        ]),
      ]));
    } else {
      box.appendChild(el("p", { className: "wb-hint", text: "これが最初の記録です。ノードを直してからもう一度計算すると、前回との差が出ます。" }));
    }
    return box;
  }

  /** GET /frames/{id} の記録（直近 2 回）を描く。 */
  function renderFitRecord(latest, previous) {
    const box = el("div", { className: "wb-fit-result" });
    if (latest.available === false) {
      box.appendChild(el("p", {
        className: "wb-notice",
        text: "直近の記録では自動の配置ができませんでした。数は、あなたが自分で置いた論文だけを数えたものです。",
      }));
    }
    box.appendChild(countsLine(latest.placed_count, latest.overflow_count));
    appendFitMethod(box, latest);
    const facts = factList(latest.facts);
    if (facts) box.appendChild(facts);
    if (previous) {
      box.appendChild(el("div", { className: "wb-diff", text:
        "前回から: 置けた " + signed(latest.placed_count - previous.placed_count) +
        " 本 / はみ出した " + signed(latest.overflow_count - previous.overflow_count) + " 本" }));
    }
    return box;
  }

  async function computeFit() {
    const frame = state.frameDetail.frame;
    const result = await api("/frames/" + encodeURIComponent(frame.id) + "/fit", { method: "POST" });
    if (!result.ok) {
      flash(detailText(result.data, result.status), "error");
      return;
    }
    state.lastFit = { frameId: frame.id, data: result.data };
    flash(result.data && result.data.available === false ? "記録を作りました（自動の配置はできませんでした）。" : "当てはまりを計算しました。");
    await reloadFrame();
  }

  async function requestChallenges() {
    const frame = state.frameDetail.frame;
    const result = await api("/frames/" + encodeURIComponent(frame.id) + "/challenges", { method: "POST" });
    if (isGatewayTimeout(result)) {
      flash(SLOW_AI_TEXT);
      return;
    }
    if (isMissingRoute(result)) {
      flash("この環境では、AI に反例を探させる機能はまだ使えません。", "error");
      return;
    }
    if (!result.ok) {
      flash(detailText(result.data, result.status), "error");
      return;
    }
    const data = result.data || {};
    const dropped = Array.isArray(data.dropped) ? data.dropped.length : (Number(data.dropped) || 0);
    state.challengeNotice = { frameId: frame.id, facts: data.facts || [], dropped: dropped };
    if (data.available === false) {
      flash("AI の指摘を作れませんでした。理由は当てはまりの欄に出ています。", "error");
    } else {
      const n = (data.challenges || []).length;
      flash(n ? "AI の指摘が届きました。右の欄で一つずつ応じてください。" : "AI は今回、反例を挙げませんでした。");
    }
    await reloadFrame();
  }

  async function requestRival() {
    const frame = state.frameDetail.frame;
    const result = await api("/frames/" + encodeURIComponent(frame.id) + "/rival", { method: "POST" });
    if (isGatewayTimeout(result)) {
      // 対立する枠は裏で保存されることがある。更新すると枠の一覧に現れる。
      flash(SLOW_AI_TEXT);
      await loadFrames();
      return;
    }
    if (isMissingRoute(result)) {
      flash("この環境では、AI に対立する枠を作らせる機能はまだ使えません。", "error");
      return;
    }
    if (!result.ok) {
      flash(detailText(result.data, result.status), "error");
      return;
    }
    const data = result.data || {};
    if (data.available === false || !data.rival) {
      state.rival = null;
      state.challengeNotice = { frameId: frame.id, facts: data.facts || [], dropped: 0 };
      flash("対立する枠を作れませんでした。理由は当てはまりの欄に出ています。", "error");
      renderFrameView();
      return;
    }
    state.rival = { frameId: frame.id, data: data };
    flash("AI が対立する枠を作りました。画面の下で、あなたの枠と並べて見られます。");
    await loadFrames();
    renderFrameView();
  }

  // -------------------------------------------------------------------------
  // 左: ノード
  // -------------------------------------------------------------------------

  function renderNodesColumn(detail, readOnly) {
    const frame = detail.frame;
    const out = [el("h3", { text: "ノード" })];
    const nodes = detail.nodes || [];
    if (!nodes.length) {
      out.push(emptyLine(readOnly ? "ノードがありません。" : "まだノードがありません。軸（並べ方の向き）・領域（まとまり）・概念を足します。論文が置かれるのは領域と概念です。"));
    }
    const labels = {};
    nodes.forEach(function (n) { labels[n.id] = n.label; });
    nodes.forEach(function (n) {
      const retired = n.status === "retired";
      const card = el("div", { className: "wb-node" + (retired ? " wb-retired" : "") }, [
        el("div", { className: "wb-node-head" }, [
          el("span", { className: "wb-chip", text: n.kind_label }),
          el("span", { className: "wb-node-label", text: n.label || "（名前なし）" }),
          retired ? el("span", { className: "wb-chip", text: "退いたノード" }) : null,
        ]),
        n.parent_id && labels[n.parent_id] ? el("div", { className: "wb-hint", text: "上位: " + labels[n.parent_id] }) : null,
        n.description ? el("div", { className: "wb-node-desc", text: n.description }) : null,
      ]);
      if (!readOnly) {
        const form = el("form", { className: "wb-form wb-inline-form", hidden: true }, [
          el("label", null, ["名前", el("input", { type: "text", name: "label", maxlength: "200", value: n.label || "" })]),
          el("label", null, ["説明", el("textarea", { name: "description", rows: "2", maxlength: "2000", text: n.description || "" })]),
          el("button", { type: "submit", className: "wb-btn wb-btn-primary", text: "保存する" }),
        ]);
        form.addEventListener("submit", function (event) {
          event.preventDefault();
          patchNode(frame.id, n.id, { label: form.elements.label.value.trim(), description: form.elements.description.value.trim() });
        });
        card.appendChild(el("div", { className: "wb-actions" }, [
          el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "直す", onClick: function () { form.hidden = !form.hidden; } }),
          el("button", {
            type: "button",
            className: "wb-btn wb-btn-ghost",
            text: retired ? "戻す" : "退ける",
            onClick: function () { patchNode(frame.id, n.id, { status: retired ? "active" : "retired" }); },
          }),
        ]));
        card.appendChild(form);
      }
      out.push(card);
    });
    if (!readOnly) out.push(renderNodeCreateForm(detail));
    return out;
  }

  /**
   * 軸・領域を立てる手がかり（名前の列挙だけ）: 読める論文・自分の部品・共通ライブラリの確定済みの項目。
   * AI は呼ばない。決めるのは本人で、手がかりは枠に書き込まれない（WB4）。開いたときに 1 回だけ取る。
   */
  function hintsPanel() {
    const body = el("div", { className: "wb-hints-body" }, emptyLine("開くと読み込みます。"));
    const panel = el("details", { className: "wb-hints" }, [
      el("summary", { text: "手がかりを見る（読める論文・自分の部品・共通ライブラリ）" }),
      body,
    ]);
    panel.addEventListener("toggle", function () {
      if (!panel.open) return;
      if (state.hints) {
        renderHints(body, state.hints);
        return;
      }
      clear(body);
      body.appendChild(emptyLine("読み込んでいます…"));
      api("/hints").then(function (result) {
        clear(body);
        if (!result.ok) {
          body.appendChild(el("p", { className: "wb-notice", text: "手がかりを読み込めませんでした。閉じてからもう一度開いてください。" }));
          return;
        }
        state.hints = result.data || {};
        renderHints(body, state.hints);
      }).catch(function () {
        clear(body);
        body.appendChild(el("p", { className: "wb-notice", text: "手がかりを読み込めませんでした。" }));
      });
    });
    return panel;
  }

  function renderHints(body, hints) {
    clear(body);
    body.appendChild(el("p", {
      className: "wb-hint",
      text: "軸は「論文をどの違いで分けたいか」、領域・概念は「その違いの値」です。下の名前を見ながら、自分の言葉で書いてください。",
    }));
    function block(title, items, emptyText, extra) {
      return el("div", { className: "wb-hints-block" }, [
        el("h5", { text: title }),
        items.length
          ? el("ul", { className: "wb-hints-list" }, items.map(function (t) { return el("li", { text: t }); }))
          : emptyLine(emptyText),
        extra || null,
      ]);
    }
    const papers = hints.papers || [];
    body.appendChild(block(
      "読める論文の題",
      papers,
      "読める論文はまだありません。",
      hints.papers_truncated ? el("p", { className: "wb-hint", text: "多いため一部だけを並べています。" }) : null
    ));
    body.appendChild(block(
      "自分の部品",
      (hints.parts || []).map(function (p) { return (p.layer_label ? "〔" + p.layer_label + "〕" : "") + p.name; }),
      "部品はまだありません。"
    ));
    body.appendChild(block(
      "共通ライブラリ（確定済みの項目）",
      (hints.library || []).map(function (e) { return (e.entry_type_label ? "〔" + e.entry_type_label + "〕" : "") + e.name; }),
      "確定済みの項目はまだありません。"
    ));
    const facts = factList(hints.facts);
    if (facts) body.appendChild(facts);
  }

  function renderNodeCreateForm(detail) {
    const frame = detail.frame;
    const parentSelect = el("select", { name: "parent_id" }, [el("option", { value: "", text: "（上位なし）" })]);
    activeNodes(detail).forEach(function (n) {
      parentSelect.appendChild(el("option", { value: n.id, text: n.label || "（名前なし）" }));
    });
    const form = el("form", { className: "wb-form wb-node-create" }, [
      el("h4", { text: "ノードを足す" }),
      el("label", null, ["種類", el("select", { name: "kind" }, [
        el("option", { value: "region", text: "領域（まとまり）" }),
        el("option", { value: "concept", text: "概念" }),
        el("option", { value: "axis", text: "軸（並べ方の向き）" }),
      ])]),
      el("label", null, ["名前", el("input", { type: "text", name: "label", maxlength: "200", required: true })]),
      el("label", null, ["説明（当てはまりの計算に使います）", el("textarea", { name: "description", rows: "2", maxlength: "2000" })]),
      el("label", null, ["上位", parentSelect]),
      el("p", { className: "wb-hint", text: "上位に軸を選ぶと、論文はその軸ごとに 1 つずつ置かれます（2 つの軸なら升目で見られます）。" }),
      el("button", { type: "submit", className: "wb-btn wb-btn-primary", text: "足す" }),
      hintsPanel(),
    ]);
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      const label = form.elements.label.value.trim();
      if (!label) {
        flash("ノードの名前を書いてください。", "error");
        return;
      }
      const body = {
        kind: form.elements.kind.value,
        label: label,
        description: form.elements.description.value.trim(),
      };
      if (form.elements.parent_id.value) body.parent_id = form.elements.parent_id.value;
      guarded(async function () {
        const result = await api("/frames/" + encodeURIComponent(frame.id) + "/nodes", { method: "POST", json: body });
        if (!result.ok) {
          flash(detailText(result.data, result.status), "error");
          return;
        }
        flash("ノードを足しました。当てはまりはいまの枠でもう一度計算すると更新されます。");
        await reloadFrame();
      });
    });
    return form;
  }

  function patchNode(frameId, nodeId, body) {
    guarded(async function () {
      const result = await api(
        "/frames/" + encodeURIComponent(frameId) + "/nodes/" + encodeURIComponent(nodeId),
        { method: "PATCH", json: body }
      );
      if (!result.ok) {
        flash(detailText(result.data, result.status), "error");
        return;
      }
      flash("ノードを更新しました。");
      await reloadFrame();
    });
  }

  // -------------------------------------------------------------------------
  // 中央: ノードごとの論文 / 右: はみ出し・未測定・AI の指摘
  // -------------------------------------------------------------------------

  /** 論文が置ける軸ごとのまとまり（サーバの detail.axes。軸の無い枠は 1 つ）。 */
  function frameAxes(detail) {
    const axes = detail.axes || [];
    return axes.length ? axes : [{ axis_id: null, label: "" }];
  }

  function sameAxis(a, b) {
    return (a || null) === (b || null);
  }

  function placementActions(detail, p, readOnly) {
    if (readOnly) return null;
    const frame = detail.frame;
    // 置き方は論文 × 軸で 1 行。行のある論文は同じ軸のノードの中でだけ置き直す。
    const hasAxis = Object.prototype.hasOwnProperty.call(p, "axis_id") && Boolean(p.source);
    const nodes = placeableNodes(detail).filter(function (n) {
      return n.id !== p.node_id && (!hasAxis || sameAxis(n.axis_id, p.axis_id));
    });
    const axisBody = p.axis_id ? { axis_id: p.axis_id } : {};
    const select = el("select", { className: "wb-place-select", "aria-label": "置くノード" }, [
      el("option", { value: "", text: "ノードを選ぶ…" }),
    ]);
    nodes.forEach(function (n) { select.appendChild(el("option", { value: n.id, text: n.label || "（名前なし）" })); });
    const buttons = [];
    if (nodes.length) {
      buttons.push(select);
      buttons.push(el("button", {
        type: "button",
        className: "wb-btn wb-btn-small",
        text: "ここに置く",
        onClick: function () {
          if (!select.value) {
            flash("置くノードを選んでください。", "error");
            return;
          }
          setPlacement(frame.id, p.document_id, { action: "place", node_id: select.value });
        },
      }));
    }
    // 置き方の行がまだ無い論文（未測定・まだ並べていない）は「ここに置く」だけ。
    const hasRow = Boolean(p.source);
    const automatic = hasRow && p.source !== "self";
    // ボタンの文言は動作そのものを言う（S1 所見 11: 「引き受ける」「はみ出しに戻す」が分かりにくかった）。
    if (automatic && p.status === "proposed" && p.node_id) {
      buttons.push(el("button", {
        type: "button", className: "wb-btn wb-btn-small", text: "この位置で確定",
        onClick: function () { setPlacement(frame.id, p.document_id, Object.assign({ action: "confirm" }, axisBody)); },
      }));
    }
    if (automatic && !p.node_id) {
      buttons.push(el("button", {
        type: "button", className: "wb-btn wb-btn-small", text: "はみ出しで確定",
        onClick: function () { setPlacement(frame.id, p.document_id, Object.assign({ action: "overflow" }, axisBody)); },
      }));
    }
    if (hasRow && p.node_id) {
      buttons.push(el("button", {
        type: "button", className: "wb-btn wb-btn-small", text: "はみ出しにする",
        onClick: function () { setPlacement(frame.id, p.document_id, Object.assign({ action: "overflow" }, axisBody)); },
      }));
    }
    if (automatic && p.node_id && p.status !== "rejected") {
      buttons.push(el("button", {
        type: "button", className: "wb-btn wb-btn-small", text: "自動の位置を退ける",
        onClick: function () { setPlacement(frame.id, p.document_id, Object.assign({ action: "reject" }, axisBody)); },
      }));
    }
    if (hasRow && (p.source === "self" || p.status !== "proposed")) {
      buttons.push(el("button", {
        type: "button", className: "wb-btn wb-btn-small wb-btn-ghost", text: "自動に戻す",
        onClick: function () { setPlacement(frame.id, p.document_id, Object.assign({ action: "release" }, axisBody)); },
      }));
    }
    return el("div", { className: "wb-actions wb-place-actions" }, buttons);
  }

  function placementAnchor(documentId, axisId) {
    return "wb-pl-" + documentId + "-" + (axisId || "none");
  }

  function placementRow(detail, p, readOnly) {
    return el("div", { className: "wb-placement", id: p.source ? placementAnchor(p.document_id, p.axis_id) : null }, [
      el("div", { className: "wb-doc-title", text: p.title || "（題なし）" }),
      el("div", { className: "wb-meta" }, [
        p.source_label ? el("span", { className: "wb-chip", text: p.source_label }) : null,
        p.nearness_label ? el("span", { className: "wb-chip", text: p.nearness_label }) : null,
        p.status === "rejected" ? el("span", { className: "wb-chip", text: "自動の位置を退けた" }) : null,
      ]),
      (p.reason_terms || []).length
        ? el("div", { className: "wb-hint", text: "ノードの説明と論文の要点に共通する語: " + p.reason_terms.join("・") })
        : null,
      p.note ? el("div", { className: "wb-hint", text: p.note }) : null,
      placementActions(detail, p, readOnly),
    ]);
  }

  function renderPlacedColumn(detail, readOnly) {
    const out = [el("h3", { text: "置かれた論文" })];
    const placements = detail.placements || [];
    const nodes = placeableNodes(detail);
    if (!nodes.length) {
      out.push(emptyLine("領域・概念のノードがまだ無いので、論文を置く場所がありません。"));
      return out;
    }
    const axes = frameAxes(detail);
    const realAxes = axes.filter(function (a) { return a.axis_id; });
    if (realAxes.length >= 2) out.push(renderAxisGrid(detail, realAxes[0], realAxes[1]));
    axes.forEach(function (axis) {
      const axisNodes = nodes.filter(function (n) { return sameAxis(n.axis_id, axis.axis_id); });
      if (!axisNodes.length) return;
      if (axes.length > 1) {
        out.push(el("h4", { className: "wb-axis-head", text: axis.axis_id ? "軸: " + (axis.label || "（名前なし）") : "軸の外のノード" }));
      }
      axisNodes.forEach(function (n) {
        const here = placements.filter(function (p) { return p.node_id === n.id; });
        out.push(el("div", { className: "wb-node-bucket" }, [
          el("div", { className: "wb-node-head" }, [
            el("span", { className: "wb-chip", text: n.kind_label }),
            el("span", { className: "wb-node-label", text: n.label || "（名前なし）" }),
          ]),
          here.length
            ? here.map(function (p) { return placementRow(detail, p, readOnly); })
            : emptyLine("ここに置かれた論文はありません。"),
        ]));
      });
    });
    return out;
  }

  /**
   * 2 つの軸の交差表（升目）。論文は軸ごとに 1 つずつ置かれるので、行の軸と列の軸の両方で
   * そのノードに置かれた論文が升目に入る。論文の無い升目は「空き」。自動の配置は誤ることがあるので、
   * 空きは「論文が無い」ではなく「この枠の置き方では入っていない」と書く（偽の空き地 — S2-F5）。
   */
  function renderAxisGrid(detail, rowAxis, colAxis) {
    const nodes = placeableNodes(detail);
    const rows = nodes.filter(function (n) { return sameAxis(n.axis_id, rowAxis.axis_id); });
    const cols = nodes.filter(function (n) { return sameAxis(n.axis_id, colAxis.axis_id); });
    const rowIds = {};
    rows.forEach(function (n) { rowIds[n.id] = true; });
    const colIds = {};
    cols.forEach(function (n) { colIds[n.id] = true; });
    const byDoc = {};
    (detail.placements || []).forEach(function (p) {
      if (!p.node_id) return;
      const entry = byDoc[p.document_id] || (byDoc[p.document_id] = { title: p.title, nodes: {}, auto: false });
      entry.nodes[p.node_id] = true;
      if (p.source !== "self") entry.auto = true;
    });
    function hasAny(entry, ids) {
      return Object.keys(entry.nodes).some(function (n) { return ids[n]; });
    }
    function docList(docs) {
      return el("ul", { className: "wb-doc-list" }, docs.map(function (d) {
        // 升目の論文から 1 操作で置き直しの行へ移る（第 3 周 M3: 自動の誤配置を直す導線）。
        return el("li", { className: "wb-doc-title" + (byDoc[d].auto ? " wb-grid-auto" : "") }, [
          el("span", { text: (byDoc[d].auto ? "〔自動〕" : "") + (byDoc[d].title || "（題なし）") }),
          el("button", {
            type: "button",
            className: "wb-btn wb-btn-small wb-btn-ghost",
            text: "置き直す",
            onClick: function () { jumpToPlacement(d, rowAxis.axis_id); },
          }),
        ]);
      }));
    }
    function cell(docs) {
      // 空きは断定しない: 自動の配置の結果としての空き（第 2 周 N4）。
      if (!docs.length) return el("td", { className: "wb-grid-empty", text: "空き（自動の配置では）" });
      return el("td", null, docList(docs));
    }
    // 片方の軸だけで置けた論文は升目から消さず、「もう一方は未定」の行・列に出す（N4）。
    const undecidedCol = "（" + (colAxis.label || "") + ": 未定）";
    const undecidedRow = "（" + (rowAxis.label || "") + ": 未定）";
    const head = el("tr", null, [el("th", { text: (rowAxis.label || "") + " ＼ " + (colAxis.label || "") })]
      .concat(cols.map(function (c) { return el("th", { text: c.label || "（名前なし）" }); }))
      .concat([el("th", { className: "wb-grid-undecided", text: undecidedCol })]));
    const body = rows.map(function (r) {
      const inRow = Object.keys(byDoc).filter(function (d) { return byDoc[d].nodes[r.id]; });
      return el("tr", null, [el("th", { text: r.label || "（名前なし）" })]
        .concat(cols.map(function (c) { return cell(inRow.filter(function (d) { return byDoc[d].nodes[c.id]; })); }))
        .concat([el("td", { className: "wb-grid-undecided" }, docList(inRow.filter(function (d) { return !hasAny(byDoc[d], colIds); })))]));
    });
    const onlyCol = Object.keys(byDoc).filter(function (d) { return !hasAny(byDoc[d], rowIds) && hasAny(byDoc[d], colIds); });
    body.push(el("tr", { className: "wb-grid-undecided" }, [el("th", { text: undecidedRow })]
      .concat(cols.map(function (c) {
        return el("td", null, docList(onlyCol.filter(function (d) { return byDoc[d].nodes[c.id]; })));
      }))
      .concat([el("td", { text: "" })])));
    return el("div", { className: "wb-card wb-axis-grid" }, [
      el("h4", { text: "2 つの軸の升目" }),
      el("p", {
        className: "wb-hint",
        text: "論文は軸ごとに 1 つずつ置かれます。片方の軸でしか置けなかった論文は「未定」の行・列に出ます。"
          + "「空き」は、いまの自動の配置ではその組み合わせに入った論文が無いという意味で、論文を置き直すと変わります。"
          + "自動の配置（斜体）は誤ることがあるので、空きが本当に空いているかは、論文を自分で置き直して確かめてください。",
      }),
      el("div", { className: "wb-grid-wrap" }, el("table", { className: "wb-grid" }, [el("thead", null, head), el("tbody", null, body)])),
    ]);
  }

  function jumpToPlacement(documentId, axisId) {
    const row = document.getElementById(placementAnchor(documentId, axisId))
      || document.querySelector('[id^="' + "wb-pl-" + documentId + '-"]');
    if (!row) return;
    row.scrollIntoView({ block: "center" });
    const select = row.querySelector("select");
    if (select) select.focus();
  }

  function renderSideColumn(detail, readOnly) {
    const out = [];
    const placements = detail.placements || [];
    const overflow = placements.filter(function (p) { return !p.node_id; });
    out.push(el("h3", { text: "はみ出した論文" }));
    const axes = frameAxes(detail);
    if (!overflow.length) {
      out.push(emptyLine("はみ出した論文はありません。"));
    } else if (axes.length > 1) {
      // 軸ごとに、どのノードにも特に近くなかった論文。
      axes.forEach(function (axis) {
        const here = overflow.filter(function (p) { return sameAxis(p.axis_id, axis.axis_id); });
        if (!here.length) return;
        out.push(el("h4", { className: "wb-axis-head", text: axis.axis_id ? "軸「" + (axis.label || "") + "」で" : "軸の外のノードで" }));
        here.forEach(function (p) { out.push(placementRow(detail, p, readOnly)); });
      });
    } else {
      overflow.forEach(function (p) { out.push(placementRow(detail, p, readOnly)); });
    }

    const latest = (detail.fits || [])[0];
    const notCounted = (latest && latest.not_counted) || [];
    // 置き方の行の「軸」を持たない形で描く行（未測定・まだ並べていない論文）は、全ノードから置ける。
    const placedIds = {};
    placements.forEach(function (p) { placedIds[p.document_id] = true; });
    notCounted.forEach(function (d) { placedIds[d.document_id] = true; });
    const unplaced = (detail.scope_documents || []).filter(function (d) { return !placedIds[d.document_id]; });

    out.push(el("h3", { text: "未測定の論文" }));
    out.push(el("p", { className: "wb-hint", text: "解析が済んでいない論文は、自動の配置の対象にしていません。自分で置くことはできます。" }));
    if (notCounted.length) {
      notCounted.forEach(function (d) { out.push(unplacedRow(detail, d, readOnly)); });
    } else {
      out.push(emptyLine("ありません。"));
    }
    if (unplaced.length) {
      out.push(el("h3", { text: "まだ並べていない論文" }));
      unplaced.forEach(function (d) { out.push(unplacedRow(detail, d, readOnly)); });
    }

    out.push(el("h3", { text: "AI の指摘" }));
    const challenges = detail.challenges || [];
    if (!challenges.length) {
      out.push(emptyLine(readOnly ? "ありません。" : "未対応の指摘はありません。「AI に反例を探させる」で、この枠に収まらない論文を挙げさせられます。"));
    } else {
      challenges.forEach(function (c) { out.push(challengeCard(c, readOnly)); });
    }
    return out;
  }

  function unplacedRow(detail, d, readOnly) {
    return placementRow(detail, {
      document_id: d.document_id,
      title: d.title,
      node_id: null,
      source: "",
      status: "",
    }, readOnly);
  }

  function setPlacement(frameId, documentId, body) {
    guarded(async function () {
      const result = await api(
        "/frames/" + encodeURIComponent(frameId) + "/placements/" + encodeURIComponent(documentId),
        { method: "PUT", json: body }
      );
      if (!result.ok) {
        flash(detailText(result.data, result.status), "error");
        return;
      }
      flash("置き方を変えました。数は「当てはまりを計算する」で記録し直すと更新されます。");
      await reloadFrame();
    });
  }

  /**
   * 論文の中心の問い・中心命題（解析の要約）を開く入口。AI の指摘の根拠の引用がどこから来たかを
   * 確かめられるようにする（S1 所見 7・S2-F8）。開いたときに 1 回だけ取る。
   */
  function paperSummaryToggle(documentId) {
    const body = el("div", { className: "wb-summary-body" });
    const panel = el("details", { className: "wb-paper-summary" }, [
      el("summary", { text: "この論文の要約を見る（根拠の出どころ）" }),
      body,
    ]);
    panel.addEventListener("toggle", function () {
      if (!panel.open) return;
      const cached = state.summaries[documentId];
      if (cached) {
        renderSummary(body, cached);
        return;
      }
      clear(body);
      body.appendChild(emptyLine("読み込んでいます…"));
      api("/papers/" + encodeURIComponent(documentId) + "/summary").then(function (result) {
        clear(body);
        if (!result.ok) {
          body.appendChild(el("p", { className: "wb-notice", text: "要約を読み込めませんでした。" }));
          return;
        }
        state.summaries[documentId] = result.data || {};
        renderSummary(body, state.summaries[documentId]);
      }).catch(function () {
        clear(body);
        body.appendChild(el("p", { className: "wb-notice", text: "要約を読み込めませんでした。" }));
      });
    });
    return panel;
  }

  function renderSummary(body, data) {
    clear(body);
    body.appendChild(el("dl", { className: "wb-iface" }, [
      el("dt", { text: "中心の問い" }),
      el("dd", { text: data.central_question || "（まだ取り出されていません）" }),
      el("dt", { text: "中心命題" }),
      el("dd", { text: data.central_thesis || "（まだ取り出されていません）" }),
    ]));
    if (data.source_note) body.appendChild(el("p", { className: "wb-hint", text: data.source_note }));
  }

  function challengeCard(c, readOnly) {
    const title = c.document_title || c.title || "";
    const card = el("div", { className: "wb-card wb-challenge" }, [
      el("div", { className: "wb-meta" }, [
        el("span", { className: "wb-chip wb-chip-ai", text: "AI の指摘" }),
        c.status_label ? el("span", { className: "wb-chip", text: c.status_label }) : null,
      ]),
      title ? el("div", { className: "wb-doc-title", text: title }) : null,
      el("p", { className: "wb-challenge-statement", text: c.statement || "" }),
      c.evidence_quote ? el("div", { className: "wb-hint", text: "根拠の引用（AI に渡した資料から一字一句）" }) : null,
      c.evidence_quote ? el("blockquote", { className: "wb-quote", text: c.evidence_quote }) : null,
      c.document_id ? paperSummaryToggle(c.document_id) : null,
    ]);
    if (readOnly || (c.status && c.status !== "open")) return card;
    const note = el("textarea", { rows: "2", maxlength: "2000", placeholder: "どう直したか、または退ける理由を書きます", "aria-label": "応じ方" });
    function respond(status) {
      const text = note.value.trim();
      if (!text) {
        flash(status === "addressed" ? "どう直したかを書いてください。" : "退ける理由を書いてください。", "error");
        return;
      }
      guarded(async function () {
        const result = await api("/challenges/" + encodeURIComponent(c.id), {
          method: "PATCH",
          json: { status: status, response_note: text },
        });
        if (!result.ok) {
          flash(detailText(result.data, result.status), "error");
          return;
        }
        flash("指摘に応じました。");
        await reloadFrame();
      });
    }
    card.appendChild(el("div", { className: "wb-form" }, [
      note,
      el("div", { className: "wb-actions" }, [
        el("button", { type: "button", className: "wb-btn wb-btn-small", text: "直した", onClick: function () { respond("addressed"); } }),
        el("button", { type: "button", className: "wb-btn wb-btn-small wb-btn-ghost", text: "退ける", onClick: function () { respond("dismissed"); } }),
      ]),
    ]));
    return card;
  }

  // -------------------------------------------------------------------------
  // 2 つの枠の比較・対立する枠
  // -------------------------------------------------------------------------

  function renderCompareArea(detail) {
    const frame = detail.frame;
    const area = el("div", { className: "wb-card wb-compare" }, [el("h3", { text: "2 つの枠を比べる" })]);
    const others = state.frames.filter(function (f) { return f.id !== frame.id; });
    if (!others.length) {
      area.appendChild(emptyLine("比べられるほかの枠がありません。枠をもう 1 つ作るか、「AI に対立する枠を作らせる」を使います。"));
    } else {
      const select = el("select", { "aria-label": "比べる枠" }, others.map(function (f) {
        const suffix = f.origin === ORIGIN_AI_RIVAL ? "（AI の対立する枠）" : "";
        return el("option", { value: f.id, text: (f.title || "（題なし）") + suffix });
      }));
      area.appendChild(el("div", { className: "wb-actions" }, [
        select,
        el("button", {
          type: "button",
          className: "wb-btn",
          text: "比べる",
          onClick: function () {
            guarded(async function () {
              const result = await api(
                "/frames/" + encodeURIComponent(frame.id) + "/compare?other=" + encodeURIComponent(select.value)
              );
              if (!result.ok) {
                flash(detailText(result.data, result.status), "error");
                return;
              }
              state.compare = { frameId: frame.id, data: result.data };
              renderFrameView();
            });
          },
        }),
      ]));
    }
    if (state.compare && state.compare.frameId === frame.id) area.appendChild(renderCompareResult(state.compare.data));
    return area;
  }

  function renderCompareResult(data) {
    if (!data || !data.a || !data.b) return emptyLine("比較を描けませんでした。");
    const box = el("div", { className: "wb-compare-result" });
    box.appendChild(el("p", { className: "wb-hint", text: "2 つの枠の範囲に共通する論文（" + (data.common_documents || []).length + " 本）で並べています。" }));
    box.appendChild(el("table", { className: "wb-compare-table" }, [
      el("thead", null, el("tr", null, [el("th", { text: "" }), el("th", { text: data.a.title || "（題なし）" }), el("th", { text: data.b.title || "（題なし）" })])),
      el("tbody", null, [
        el("tr", null, [el("th", { text: "置けた" }), el("td", { text: data.a.placed_count + " 本" }), el("td", { text: data.b.placed_count + " 本" })]),
        el("tr", null, [el("th", { text: "はみ出した" }), el("td", { text: data.a.overflow_count + " 本" }), el("td", { text: data.b.overflow_count + " 本" })]),
      ]),
    ]));
    box.appendChild(el("div", { className: "wb-diff-lists" }, [
      el("div", null, [el("h4", { text: "「" + (data.a.title || "（題なし）") + "」でだけ置けた論文" }), docTitleList(data.only_a_placed, "ありません。")]),
      el("div", null, [el("h4", { text: "「" + (data.b.title || "（題なし）") + "」でだけ置けた論文" }), docTitleList(data.only_b_placed, "ありません。")]),
      el("div", null, [el("h4", { text: "どちらでもはみ出した論文" }), docTitleList(data.both_overflow, "ありません。")]),
      (data.undetermined || []).length
        ? el("div", null, [el("h4", { text: "どちらかでまだ並べていない論文" }), docTitleList(data.undetermined)])
        : null,
    ]));
    // 同じ論文が 2 つの枠でどのノードに入ったか（置けた数が同じでも、切り方の違いはここに出る）。
    const cross = data.cross || [];
    if (cross.length) {
      box.appendChild(el("h4", { text: "同じ論文が、それぞれの枠でどこに入ったか" }));
      box.appendChild(el("table", { className: "wb-compare-table wb-cross-table" }, [
        el("thead", null, el("tr", null, [
          el("th", { text: data.a.title || "（題なし）" }),
          el("th", { text: data.b.title || "（題なし）" }),
          el("th", { text: "論文" }),
        ])),
        el("tbody", null, cross.map(function (c) {
          return el("tr", null, [
            el("td", { text: c.a_node_label || "（はみ出し）" }),
            el("td", { text: c.b_node_label || "（はみ出し）" }),
            el("td", null, docTitleList(c.documents)),
          ]);
        })),
      ]));
    }
    return box;
  }

  /** AI が作った対立する枠を読み取り専用で描き、比較を並べる。本人の枠へ写す操作は無い（WB4）。 */
  function renderRivalArea(data) {
    const area = el("div", { className: "wb-card wb-rival" });
    area.appendChild(el("h3", { text: "AI が作った対立する枠（読み取り専用）" }));
    const facts = factList(data.facts);
    if (facts) area.appendChild(facts);
    const rival = data.rival || {};
    const frame = rival.frame || {};
    area.appendChild(el("div", { className: "wb-frame-title", text: frame.title || "（題なし）" }));
    if (frame.question) {
      area.appendChild(el("div", { className: "wb-frame-question" }, [
        el("span", { className: "wb-label", text: "問い: " }),
        el("span", { text: frame.question }),
      ]));
    }
    const nodes = (rival.nodes || []).filter(function (n) { return n.status !== "retired"; });
    const placements = rival.placements || [];
    if (!nodes.length) {
      area.appendChild(emptyLine("ノードがありません。"));
    } else {
      area.appendChild(el("div", { className: "wb-rival-nodes" }, nodes.map(function (n) {
        const here = placements.filter(function (p) { return p.node_id === n.id; });
        return el("div", { className: "wb-node-bucket" }, [
          el("div", { className: "wb-node-head" }, [
            el("span", { className: "wb-chip", text: n.kind_label }),
            el("span", { className: "wb-node-label", text: n.label || "（名前なし）" }),
          ]),
          n.description ? el("div", { className: "wb-node-desc", text: n.description }) : null,
          docTitleList(here.map(function (p) { return { title: p.title }; }), "置かれた論文はありません。"),
        ]);
      })));
    }
    if (data.compare) {
      area.appendChild(el("h4", { text: "あなたの枠との比較" }));
      area.appendChild(renderCompareResult(data.compare));
    }
    if (frame.id) {
      area.appendChild(el("div", { className: "wb-actions" }, [
        el("button", {
          type: "button",
          className: "wb-btn wb-btn-ghost",
          text: "対立する枠を単独で開く",
          onClick: function () { guarded(function () { return openFrame(frame.id); }); },
        }),
      ]));
    }
    return area;
  }

  // -------------------------------------------------------------------------
  // 部品
  // -------------------------------------------------------------------------

  async function loadParts() {
    const result = await api("/parts");
    state.partsFailed = !result.ok;
    if (result.ok) state.parts = (result.data && result.data.parts) || [];
    if (!result.ok) flash(detailText(result.data, result.status), "error");
    renderParts();
  }

  /** 部品の名前・内容に似た、共通ライブラリの確定済みの項目を並べる（決定論・埋め込みなし）。 */
  async function lookupLibrary(name, statement, box, partId) {
    clear(box);
    box.appendChild(emptyLine("共通ライブラリを照らし合わせています…"));
    const body = { name: name, statement: statement };
    if (partId) body.part_id = partId;  // 結んだ現れ方の式も、式の形の照合に使う
    const result = await api("/library/lookup", { method: "POST", json: body });
    clear(box);
    if (!result.ok) {
      box.appendChild(el("p", { className: "wb-notice", text: "共通ライブラリを読み込めませんでした。" }));
      return;
    }
    const data = result.data || {};
    const matches = data.matches || [];
    box.appendChild(el("h5", { text: "共通ライブラリの似た項目（確定済み）" }));
    if (!matches.length) {
      const facts = factList(data.facts);
      box.appendChild(facts || emptyLine("似た項目はありません。"));
      return;
    }
    box.appendChild(el("ul", { className: "wb-library-matches" }, matches.map(function (m) {
      return el("li", null, [
        el("div", null, [
          m.entry_type_label ? el("span", { className: "wb-chip", text: m.entry_type_label }) : null,
          el("span", { className: "wb-node-label", text: m.name || "（名前なし）" }),
        ]),
        el("div", { className: "wb-hint", text: "一致の理由: " + (m.reason_labels || []).join("・") }),
        m.summary ? richText(m.summary, "wb-hint") : null,
      ]);
    })));
    box.appendChild(el("p", {
      className: "wb-hint",
      text: "同じものなら、自分の部品を「共通ライブラリの候補に出す」と、教員が同じ項目として確かめられます。",
    }));
  }

  function interfaceOf(form) {
    return {
      inputs: linesToArray(form.elements.inputs.value),
      assumptions: linesToArray(form.elements.assumptions.value),
      outputs: linesToArray(form.elements.outputs.value),
      not_applicable: linesToArray(form.elements.not_applicable.value),
    };
  }

  async function onCreatePart(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const name = form.elements.name.value.trim();
    if (!name) {
      flash("部品の名前を書いてください。", "error");
      return;
    }
    const layer = form.elements.layer.value;
    const json = {
      layer: layer,
      name: name,
      statement: form.elements.statement.value.trim(),
      interface: interfaceOf(form),
    };
    if (layer === LAYER_ATTACK_READING) {
      const reading = attackReadingOf(form);
      if (!reading.document_id) {
        flash("攻略の読みには、論文を 1 本選んでください。", "error");
        return;
      }
      json.attack_reading = reading;
      json.interface = {};
    }
    await guarded(async function () {
      const result = await api("/parts", { method: "POST", json: json });
      if (!result.ok) {
        flash(detailText(result.data, result.status), "error");
        return;
      }
      form.reset();
      onPartLayerChange();
      if (layer === LAYER_ATTACK_READING) {
        flash("攻略の読みを作りました。「教員が確定した読み取りと並べる」で、教員が確認した読み取りと並べて見られます。");
        await loadParts();
        return;
      }
      flash("部品を作りました。論文での現れ方を結んでおくと、あとで共通ライブラリの候補に出すときの根拠になります。");
      await loadParts();
      const created = result.data && result.data.part;
      const libraryBox = $("wb-part-library");
      if (created && libraryBox) await lookupLibrary(created.name, created.statement, libraryBox);
    });
  }

  const INTERFACE_ROWS = [
    ["inputs", "何に使えるか"],
    ["assumptions", "何が成り立つ必要があるか"],
    ["outputs", "何が得られるか"],
    ["not_applicable", "どこで使えなくなるか"],
  ];

  function renderParts() {
    const box = $("wb-part-list");
    clear(box);
    if (state.partsFailed) {
      box.appendChild(el("p", {
        className: "wb-notice",
        text: "部品の一覧を読み込めませんでした。部品が消えたわけではありません。少し待ってから「更新」を押してください。",
      }));
      if (!state.parts.length) return;
    }
    if (!state.parts.length) {
      box.appendChild(emptyLine("まだ部品がありません。論文を読んで見抜いた形を、1 つ名前を付けて書いてみます。"));
      return;
    }
    const live = state.parts.filter(function (p) { return p.status !== "retired"; });
    const retired = state.parts.filter(function (p) { return p.status === "retired"; });
    live.forEach(function (part) { box.appendChild(partCard(part)); });
    if (retired.length) {
      // 退いた部品は消さずに残すが、既定では畳む（S1 所見 12）。
      box.appendChild(el("details", { className: "wb-retired-parts" }, [
        el("summary", { text: "退いた部品（" + retired.length + "）" }),
      ].concat(retired.map(function (part) { return partCard(part); }))));
    }
  }

  function partCard(part) {
    if (part.layer === LAYER_ATTACK_READING) return attackPartCard(part);
    const retired = part.status === "retired";
    const iface = part.interface || {};
    const card = el("div", { className: "wb-card wb-part" + (retired ? " wb-retired" : "") }, [
      el("div", { className: "wb-node-head" }, [
        el("span", { className: "wb-chip", text: part.layer_label }),
        el("span", { className: "wb-node-label", text: part.name || "（名前なし）" }),
        retired ? el("span", { className: "wb-chip", text: "退いた部品" }) : null,
        part.status === "draft" ? el("span", { className: "wb-chip", text: "下書き" }) : null,
      ]),
      part.statement ? el("p", { className: "wb-part-statement" }, richText(part.statement)) : null,
      el("dl", { className: "wb-iface" }, INTERFACE_ROWS.map(function (row) {
        const items = iface[row[0]] || [];
        return [
          el("dt", { text: row[1] }),
          el("dd", null, items.length
            ? el("ul", null, items.map(function (s) { return el("li", { text: s }); }))
            : el("span", { className: "wb-empty", text: "（まだ書いていません）" })),
        ];
      })),
      part.shared
        ? el("p", { className: "wb-notice", text: "共通ライブラリの候補に出しています。教員が確かめるまで、候補のままです。" })
        : null,
    ]);

    const instances = part.instances || [];
    card.appendChild(el("h4", { text: "論文での現れ方" }));
    if (!instances.length) {
      card.appendChild(emptyLine("まだ結んでいません。"));
    } else {
      card.appendChild(el("ul", { className: "wb-instances" }, instances.map(function (i) {
        // 内部 ID は出さない。論文の中で見つかった式は、表示ラベル・章・式そのもの（LaTeX）を出す。
        return el("li", { className: "wb-instance" }, [
          el("div", { className: "wb-doc-title", text: i.document_title || "（読めない論文）" }),
          el("div", { className: "wb-meta" }, [
            el("span", { className: "wb-chip", text: elementTypeText(i.element_type) }),
            i.element_resolved && i.element_label ? el("span", { className: "wb-chip" }, richText(i.element_label)) : null,
            i.element_resolved && i.element_section ? el("span", { className: "wb-chip", text: "章: " + i.element_section }) : null,
          ]),
          i.element_resolved && i.element_latex ? el("div", { className: "wb-instance-math" }, mathNode(i.element_latex, true)) : null,
          !i.element_resolved && i.element_note ? el("div", { className: "wb-hint", text: "メモ: " + i.element_note }) : null,
          i.quote ? el("blockquote", { className: "wb-quote", text: i.quote }) : null,
          (i.symbol_map || []).length
            ? el("ul", { className: "wb-symbols" }, i.symbol_map.map(function (s) { return el("li", { text: s.symbol + " → " + s.meaning }); }))
            : null,
          i.note ? el("div", { className: "wb-hint", text: i.note }) : null,
        ]);
      })));
    }

    if (!retired) {
      const instanceForm = buildInstanceForm(part);
      const editForm = buildPartEditForm(part);
      const actions = [
        el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "現れ方を結ぶ", onClick: function () {
          instanceForm.hidden = !instanceForm.hidden;
          if (!instanceForm.hidden) fillPaperSelect(instanceForm.elements.document_id);
        } }),
        el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "直す", onClick: function () { editForm.hidden = !editForm.hidden; } }),
      ];
      if (!part.shared) {
        actions.push(el("button", { type: "button", className: "wb-btn", text: "共通ライブラリの候補に出す", onClick: function () { sharePart(part); } }));
      } else if (part.layer === "equation") {
        // 共有の後に結んだ式も、ライブラリの項目との同一性の候補に足せる（既存の候補は上書きしない）。
        actions.push(el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "結んだ式を候補に足す", onClick: function () { sharePart(part, true); } }));
      }
      const libraryBox = el("div", { className: "wb-library-box" });
      actions.push(el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "共通ライブラリで似た項目を探す", onClick: function () {
        guarded(function () { return lookupLibrary(part.name, part.statement, libraryBox, part.id); });
      } }));
      actions.push(el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "退ける", onClick: function () {
        if (!window.confirm("この部品を退けます。消えはせず、一覧に「退いた部品」として残ります。")) return;
        patchPart(part.id, { status: "retired" });
      } }));
      card.appendChild(el("div", { className: "wb-actions" }, actions));
      card.appendChild(libraryBox);
      card.appendChild(instanceForm);
      card.appendChild(editForm);
    } else {
      card.appendChild(el("div", { className: "wb-actions" }, [
        el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "戻す", onClick: function () { patchPart(part.id, { status: "active" }); } }),
      ]));
    }
    return card;
  }

  // -------------------------------------------------------------------------
  // 攻略の読み（攻略の型のライブラリ §11・本人が書ける対）
  //   論文を選び、妨げの型・攻略の型（凍結版の選択肢 + 自由記述の名前）・手放すものの型・メモを本人が置く。
  //   選択肢の名前・見分け方は GET /attack-vocab の値を素通しする（JS に語彙の表を持たない）。
  //   置いた後に「教員が確定した読み取りと並べる」（GET /parts/{id}/attack-compare）。並置だけで採点しない（UC2）。
  //   この層は共通ライブラリの部品ではないので、共有のボタンを出さない（サーバも 409 を返す）。
  // -------------------------------------------------------------------------

  const LAYER_ATTACK_READING = "attack_reading";

  async function ensureAttackVocab() {
    if (state.attackVocab) return state.attackVocab;
    const result = await api("/attack-vocab");
    if (!result.ok) return null;
    state.attackVocab = result.data || {};
    return state.attackVocab;
  }

  function vocabOptions(list, emptyText) {
    const options = [];
    if (emptyText) options.push(el("option", { value: "", text: emptyText }));
    (list || []).forEach(function (item) {
      if (item && item.key) options.push(el("option", { value: item.key, text: item.name || item.key }));
    });
    return options;
  }

  /** 部品を作るフォームの「攻略の読み」の欄を組む（層を選んだときに 1 回）。 */
  async function buildAttackFields(box) {
    if (box.getAttribute("data-wb-built") === "1") return;
    box.setAttribute("data-wb-built", "1");
    clear(box);
    box.appendChild(emptyLine("選択肢を読み込んでいます…"));
    const vocab = await ensureAttackVocab();
    const papers = await ensurePapers(false);
    clear(box);
    if (!vocab) {
      box.removeAttribute("data-wb-built");
      box.appendChild(el("p", { className: "wb-notice", text: "攻略の読みの選択肢を読み込めませんでした。" }));
      return;
    }
    const paperSelect = el("select", { name: "attack_document_id" }, [el("option", { value: "", text: "論文を選ぶ…" })]
      .concat(papers.map(function (p) { return el("option", { value: p.document_id, text: p.title || "（題なし）" }); })));
    const obstacleTell = el("div", { className: "wb-hint" });
    const obstacleSelect = el("select", { name: "attack_obstacle_kind" }, vocabOptions(vocab.obstacle_kinds, "妨げの型を選ぶ…"));
    obstacleSelect.addEventListener("change", function () {
      const hit = (vocab.obstacle_kinds || []).filter(function (o) { return o.key === obstacleSelect.value; })[0];
      obstacleTell.textContent = hit && hit.tell ? hit.tell : "";
    });
    const strategySelect = el("select", { name: "attack_strategy_key" }, [el("option", { value: "", text: "一覧から選ばない" })]
      .concat((vocab.strategies || []).map(function (s) {
        return el("option", { value: s.card_key, text: s.name + (s.concession_name ? "（" + s.concession_name + "）" : "") });
      })));
    const concessionMeaning = el("div", { className: "wb-hint" });
    const concessionSelect = el("select", { name: "attack_concession_kind" }, vocabOptions(vocab.concession_kinds, "選ばない"));
    concessionSelect.addEventListener("change", function () {
      const hit = (vocab.concession_kinds || []).filter(function (c) { return c.key === concessionSelect.value; })[0];
      concessionMeaning.textContent = hit && hit.meaning ? hit.meaning : "";
    });
    box.appendChild(el("label", null, ["論文", paperSelect]));
    if (!papers.length) box.appendChild(emptyLine("読める論文がありません。"));
    box.appendChild(el("label", null, ["妨げの型", obstacleSelect]));
    box.appendChild(obstacleTell);
    box.appendChild(el("label", null, ["攻略の型（教員が確認した型の一覧）", strategySelect]));
    const facts = factList(vocab.facts);
    if (facts) box.appendChild(facts);
    box.appendChild(el("label", null, ["一覧に無いときの攻略の名前（自分の言葉で）",
      el("input", { type: "text", name: "attack_strategy_name", maxlength: "200" })]));
    box.appendChild(el("label", null, ["手放すものの型", concessionSelect]));
    box.appendChild(concessionMeaning);
    box.appendChild(el("label", null, ["メモ", el("textarea", { name: "attack_note", rows: "3", maxlength: "2000" })]));
  }

  function onPartLayerChange() {
    const form = $("wb-part-create");
    const attack = form.elements.layer.value === LAYER_ATTACK_READING;
    const box = $("wb-attack-fields");
    box.hidden = !attack;
    $("wb-iface-fields").hidden = attack;
    $("wb-part-lookup").hidden = attack;  // 共通ライブラリの部品ではない
    if (attack) guarded(function () { return buildAttackFields(box); });
  }

  function attackReadingOf(form) {
    return {
      document_id: form.elements.attack_document_id ? form.elements.attack_document_id.value : "",
      obstacle_kind: form.elements.attack_obstacle_kind ? form.elements.attack_obstacle_kind.value : "",
      strategy_key: form.elements.attack_strategy_key ? form.elements.attack_strategy_key.value : "",
      strategy_name: form.elements.attack_strategy_name ? form.elements.attack_strategy_name.value.trim() : "",
      concession_kind: form.elements.attack_concession_kind ? form.elements.attack_concession_kind.value : "",
      note: form.elements.attack_note ? form.elements.attack_note.value.trim() : "",
    };
  }

  /** 攻略の読み 1 件の中身（本人の値 + サーバが付けた語彙の名前）。 */
  function attackReadingRows(reading) {
    const r = reading || {};
    return el("dl", { className: "wb-iface wb-attack-reading" }, [
      el("dt", { text: "論文" }),
      el("dd", { text: r.document_title || "（読めない論文）" }),
      el("dt", { text: "妨げ" }),
      el("dd", { text: r.obstacle_name || "（選んでいません）" }),
      el("dt", { text: "攻略" }),
      el("dd", { text: r.strategy_name || "（選んでいません）" }),
      el("dt", { text: "手放すもの" }),
      el("dd", { text: r.concession_name || "（選んでいません）" }),
      r.note ? el("dt", { text: "メモ" }) : null,
      r.note ? el("dd", { text: r.note }) : null,
    ]);
  }

  /** 教員が確定した読み取り（学習者向けの筋 DTO）の 1 行。文は DTO の値を素通しする。 */
  function teacherStoryRow(item) {
    const quotes = function (claims) {
      return (claims || []).filter(function (c) { return c && c.text; }).map(function (c) {
        return el("blockquote", { className: "wb-quote" }, richText(c.text));
      });
    };
    return el("li", { className: "wb-attack-teacher-row" }, [
      item.stage_label ? el("div", { className: "wb-hint", text: item.stage_label }) : null,
      el("div", null, [el("span", { className: "wb-chip", text: "妨げ" }), el("span", { text: " " + (item.obstacle_name || "") })]),
    ].concat(quotes(item.obstacle_claims)).concat([
      item.strategy && item.strategy.name
        ? el("div", null, [el("span", { className: "wb-chip", text: "攻略" }), el("span", { text: " " + item.strategy.name })])
        : null,
      item.concession_name
        ? el("div", null, [el("span", { className: "wb-chip", text: "手放すもの" }), el("span", { text: " " + item.concession_name })])
        : null,
    ]).concat(quotes(item.concession_claims)).concat([factList(item.facts)]));
  }

  async function showAttackCompare(part, box) {
    clear(box);
    box.appendChild(emptyLine("読み込んでいます…"));
    const result = await api("/parts/" + encodeURIComponent(part.id) + "/attack-compare");
    clear(box);
    if (!result.ok) {
      box.appendChild(el("p", { className: "wb-notice", text: detailText(result.data, result.status) }));
      return;
    }
    const data = result.data || {};
    if (data.label) box.appendChild(el("p", { className: "wb-hint", text: data.label }));
    const facts = factList(data.facts);
    if (facts) box.appendChild(facts);
    const teacher = data.teacher || {};
    const teacherCol = el("div", { className: "wb-attack-col" }, [el("h5", { text: "教員が確認した読み取り" })]);
    if (teacher.available === true) {
      if (teacher.label) teacherCol.appendChild(el("p", { className: "wb-hint", text: teacher.label }));
      const tf = factList(teacher.facts);
      if (tf) teacherCol.appendChild(tf);
      teacherCol.appendChild(el("ol", { className: "wb-attack-teacher" },
        (teacher.storyline || []).filter(Boolean).map(teacherStoryRow)));
    } else {
      teacherCol.appendChild(factList(teacher.facts) || emptyLine("並べられる読み取りはありません。"));
    }
    box.appendChild(el("div", { className: "wb-attack-compare" }, [
      el("div", { className: "wb-attack-col" }, [el("h5", { text: "あなたの読み" }), attackReadingRows(data.mine)]),
      teacherCol,
    ]));
  }

  function buildAttackEditForm(part) {
    const form = el("form", { className: "wb-form wb-inline-form", hidden: true }, [
      el("label", null, ["名前", el("input", { type: "text", name: "name", maxlength: "200", value: part.name || "" })]),
      el("label", null, ["内容", el("textarea", { name: "statement", rows: "3", maxlength: "4000", text: part.statement || "" })]),
      el("button", { type: "submit", className: "wb-btn wb-btn-primary", text: "保存する" }),
    ]);
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      patchPart(part.id, { name: form.elements.name.value.trim(), statement: form.elements.statement.value.trim() });
    });
    return form;
  }

  /** 攻略の読みの部品のカード（現れ方・共有・共通ライブラリの照合を出さない）。 */
  function attackPartCard(part) {
    const retired = part.status === "retired";
    const card = el("div", { className: "wb-card wb-part wb-part-attack" + (retired ? " wb-retired" : "") }, [
      el("div", { className: "wb-node-head" }, [
        el("span", { className: "wb-chip", text: part.layer_label }),
        el("span", { className: "wb-node-label", text: part.name || "（名前なし）" }),
        retired ? el("span", { className: "wb-chip", text: "退いた部品" }) : null,
        part.status === "draft" ? el("span", { className: "wb-chip", text: "下書き" }) : null,
      ]),
      part.statement ? el("p", { className: "wb-part-statement" }, richText(part.statement)) : null,
      attackReadingRows(part.attack_reading),
    ]);
    if (retired) {
      card.appendChild(el("div", { className: "wb-actions" }, [
        el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "戻す", onClick: function () { patchPart(part.id, { status: "active" }); } }),
      ]));
      return card;
    }
    const compareBox = el("div", { className: "wb-attack-compare-box" });
    const editForm = buildAttackEditForm(part);
    card.appendChild(el("div", { className: "wb-actions" }, [
      el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "教員が確定した読み取りと並べる", onClick: function () {
        guarded(function () { return showAttackCompare(part, compareBox); });
      } }),
      el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "直す", onClick: function () { editForm.hidden = !editForm.hidden; } }),
      el("button", { type: "button", className: "wb-btn wb-btn-ghost", text: "退ける", onClick: function () {
        if (!window.confirm("この部品を退けます。消えはせず、一覧に「退いた部品」として残ります。")) return;
        patchPart(part.id, { status: "retired" });
      } }),
    ]));
    card.appendChild(compareBox);
    card.appendChild(editForm);
    return card;
  }

  // 現れ方の種別の選択肢（入力フォームの選択肢。サーバのラベルを持たない語なので、
  // 選択肢と表示を同じ 1 か所から作る）。
  const ELEMENT_TYPE_OPTIONS = [
    ["passage", "本文の一節"],
    ["equation", "式"],
    ["theory_claim", "主張"],
    ["theory_component", "部品（解析の成果）"],
    ["theory_module", "理論のまとまり"],
  ];

  function elementTypeText(type) {
    const hit = ELEMENT_TYPE_OPTIONS.filter(function (o) { return o[0] === type; })[0];
    return hit ? hit[1] : "";
  }

  async function fillPaperSelect(select) {
    if (select.options.length > 1) return;
    const papers = await ensurePapers(false);
    papers.forEach(function (p) { select.appendChild(el("option", { value: p.document_id, text: p.title || "（題なし）" })); });
    if (!papers.length) select.appendChild(el("option", { value: "", text: "（読める論文がありません）", disabled: true }));
  }

  /**
   * 現れ方を結ぶフォーム。論文を選ぶと、その論文の式・理論モジュールの一覧から選べる（S2-F6）。
   * 一覧から選んだものだけを「式」「理論のまとまり」として結び、番号を手で入れる欄は作らない。
   * 式が分からないときは種別「本文の一節」などにして、メモに書く。
   */
  function buildInstanceForm(part) {
    const elementSelect = el("select", { name: "element_ref" }, [el("option", { value: "", text: "先に論文を選んでください" })]);
    const preview = el("div", { className: "wb-instance-preview" });
    const elementsFacts = el("div", { className: "wb-elements-facts" });
    const otherType = el("select", { name: "other_type" }, ELEMENT_TYPE_OPTIONS.filter(function (o) {
      return o[0] !== "equation" && o[0] !== "theory_module";
    }).map(function (o) { return el("option", { value: o[0], text: o[1] }); }));
    const paperSelect = el("select", { name: "document_id", required: true }, [el("option", { value: "", text: "論文を選ぶ…" })]);
    const form = el("form", { className: "wb-form wb-inline-form", hidden: true }, [
      el("label", null, ["論文", paperSelect]),
      el("label", null, ["論文の中の式・理論モジュール（一覧から選ぶ）", elementSelect]),
      elementsFacts,
      preview,
      el("label", null, ["一覧に無いとき・式ではないときの種別", otherType]),
      el("label", null, ["引用（論文の文をそのまま）", el("textarea", { name: "quote", rows: "2", maxlength: "2000" })]),
      el("label", null, ["記号の対応（1 行に「記号=意味」）", el("textarea", { name: "symbol_map", rows: "2" })]),
      el("label", null, ["メモ（式の番号が分からないときはここに書く）", el("textarea", { name: "note", rows: "2", maxlength: "2000" })]),
      el("button", { type: "submit", className: "wb-btn wb-btn-primary", text: "結ぶ" }),
    ]);
    const items = {};
    paperSelect.addEventListener("change", function () {
      const documentId = paperSelect.value;
      clear(elementSelect);
      clear(preview);
      clear(elementsFacts);
      Object.keys(items).forEach(function (k) { delete items[k]; });
      if (!documentId) {
        elementSelect.appendChild(el("option", { value: "", text: "先に論文を選んでください" }));
        return;
      }
      elementSelect.appendChild(el("option", { value: "", text: "読み込んでいます…" }));
      api("/papers/" + encodeURIComponent(documentId) + "/elements").then(function (result) {
        clear(elementSelect);
        elementSelect.appendChild(el("option", { value: "", text: "選ばない（下の種別で結ぶ）" }));
        if (!result.ok) {
          elementsFacts.appendChild(el("p", { className: "wb-notice", text: "この論文の式の一覧を読み込めませんでした。" }));
          return;
        }
        const data = result.data || {};
        const facts = factList(data.facts);
        if (facts) elementsFacts.appendChild(facts);
        function addGroup(label, list) {
          if (!list.length) return;
          const group = el("optgroup", { label: label });
          list.forEach(function (item, index) {
            const key = item.element_type + ":" + index;
            items[key] = item;
            const where = item.section_title ? "（" + item.section_title + "）" : "";
            // option は数式を描けないので、区切りの $ を外した文字で出す（選ぶと下に式を描く）。
            const label = String(item.display_label || "").replace(/\$/g, "");
            group.appendChild(el("option", { value: key, text: label + where }));
          });
          elementSelect.appendChild(group);
        }
        addGroup("式", data.equations || []);
        addGroup("理論モジュール", data.modules || []);
      }).catch(function () {
        clear(elementSelect);
        elementSelect.appendChild(el("option", { value: "", text: "選ばない（下の種別で結ぶ）" }));
        elementsFacts.appendChild(el("p", { className: "wb-notice", text: "この論文の式の一覧を読み込めませんでした。" }));
      });
    });
    elementSelect.addEventListener("change", function () {
      clear(preview);
      const item = items[elementSelect.value];
      if (!item) return;
      if (item.latex) preview.appendChild(mathNode(item.latex, true));
      if (item.theory_object) preview.appendChild(el("div", { className: "wb-hint", text: item.theory_object }));
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      const documentId = paperSelect.value;
      if (!documentId) {
        flash("論文を選んでください。", "error");
        return;
      }
      const symbolMap = {};
      linesToArray(form.elements.symbol_map.value).forEach(function (line) {
        const at = line.indexOf("=");
        if (at <= 0) return;
        symbolMap[line.slice(0, at).trim()] = line.slice(at + 1).trim();
      });
      const item = items[elementSelect.value];
      guarded(async function () {
        const result = await api("/parts/" + encodeURIComponent(part.id) + "/instances", {
          method: "POST",
          json: {
            document_id: documentId,
            element_type: item ? item.element_type : otherType.value,
            element_id: item ? item.element_id : "",
            symbol_map: symbolMap,
            quote: form.elements.quote.value.trim(),
            note: form.elements.note.value.trim(),
          },
        });
        if (!result.ok) {
          flash(detailText(result.data, result.status), "error");
          return;
        }
        flash("現れ方を結びました。");
        await loadParts();
      });
    });
    return form;
  }

  function buildPartEditForm(part) {
    const iface = part.interface || {};
    const fields = [
      el("label", null, ["名前", el("input", { type: "text", name: "name", maxlength: "200", value: part.name || "" })]),
      el("label", null, ["内容", el("textarea", { name: "statement", rows: "3", maxlength: "4000", text: part.statement || "" })]),
    ];
    INTERFACE_ROWS.forEach(function (row) {
      fields.push(el("label", null, [row[1] + "（1 行に 1 項目）", el("textarea", { name: row[0], rows: "2", text: (iface[row[0]] || []).join("\n") })]));
    });
    fields.push(el("button", { type: "submit", className: "wb-btn wb-btn-primary", text: "保存する" }));
    const form = el("form", { className: "wb-form wb-inline-form", hidden: true }, fields);
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      patchPart(part.id, {
        name: form.elements.name.value.trim(),
        statement: form.elements.statement.value.trim(),
        interface: interfaceOf(form),
      });
    });
    return form;
  }

  function patchPart(partId, body) {
    guarded(async function () {
      const result = await api("/parts/" + encodeURIComponent(partId), { method: "PATCH", json: body });
      if (!result.ok) {
        flash(detailText(result.data, result.status), "error");
        return;
      }
      flash("部品を更新しました。");
      await loadParts();
    });
  }

  function sharePart(part, again) {
    const question = again
      ? "結んだ式のうち、まだ候補になっていないものを、共通ライブラリの項目と同じものかどうか教員が確かめる候補に足します。"
      : "この部品を共通ライブラリの候補に出します。教員が確かめるまで、候補のままで、ほかの人の共通ライブラリには出ません。出したあとに取り下げる操作はありません。";
    if (!window.confirm(question)) return;
    guarded(async function () {
      const result = await api("/parts/" + encodeURIComponent(part.id) + "/share", { method: "POST" });
      if (!result.ok) {
        flash(detailText(result.data, result.status), "error");
        return;
      }
      flash((result.data && result.data.fact) || "共通ライブラリの候補に出しました。");
      await loadParts();
    });
  }

  // -------------------------------------------------------------------------
  // 起動
  // -------------------------------------------------------------------------

  function init() {
    let token = null;
    try { token = localStorage.getItem(TOKEN_KEY); } catch (_) { token = null; }
    if (!token) {
      goLogin();
      return;
    }
    state.token = token;
    const payload = parseJwtPayload(token);
    state.role = (payload && payload.role) || "STUDENT";
    let username = "";
    try { username = localStorage.getItem("eg_username") || ""; } catch (_) { username = ""; }
    $("wb-username").textContent = username;
    if (state.role === "TEACHER" || state.role === "SYSTEM_ADMIN") {
      document.querySelectorAll(".wb-admin-only").forEach(function (node) { node.hidden = false; });
    }
    if (window.DisclosureNote) window.DisclosureNote.init({ apiFetch: disclosureFetch });

    document.querySelectorAll("[data-wb-tab]").forEach(function (btn) {
      btn.addEventListener("click", function () { switchTab(btn.getAttribute("data-wb-tab")); });
    });
    $("wb-frame-create").addEventListener("submit", onCreateFrame);
    document.querySelectorAll('#wb-frame-create input[name="scope_mode"]').forEach(function (radio) {
      radio.addEventListener("change", function () { guarded(onScopeModeChange); });
    });
    $("wb-frames-refresh").addEventListener("click", function () { guarded(loadFrames); });
    $("wb-part-create").addEventListener("submit", onCreatePart);
    $("wb-part-create").elements.layer.addEventListener("change", onPartLayerChange);
    $("wb-part-lookup").addEventListener("click", function () {
      const form = $("wb-part-create");
      const name = form.elements.name.value.trim();
      if (!name) {
        flash("部品の名前を書いてから探してください。", "error");
        return;
      }
      guarded(function () { return lookupLibrary(name, form.elements.statement.value.trim(), $("wb-part-library")); });
    });
    // 枠を作る場面にも、軸・領域の手がかりを置く（名前の列挙だけ — S1 所見 4）。
    const createForm = $("wb-frame-create");
    createForm.insertBefore(hintsPanel(), createForm.querySelector('button[type="submit"]'));
    $("wb-parts-refresh").addEventListener("click", function () { guarded(loadParts); });
    $("wb-paper-upload").addEventListener("submit", onUpload);
    $("wb-papers-refresh").addEventListener("click", function () { guarded(loadPapers); });

    switchTab("frames");
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
