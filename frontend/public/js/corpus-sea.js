/* コーパス回遊層（学習者フロント）— 「論文の海」
 *
 * 設計の正本: docs/features/corpus_roaming_design.md
 *   §4.2（Phase A UI）/ §5（Phase B: コース無し論文議論）/ §6（Phase C: 地図の端）/
 *   §7（Phase D: 関心信号）。参照する不変条項（同 §2）:
 *     CR2 既存のコース学習を壊さない — 回遊はサイドバーに並置される別の入口であり、
 *         既存入口の置き換え・自動遷移をしない。atlas-overlay / landscape-layer の
 *         コース前提コードには触らない（このモジュールは自前の描画を持つ）。
 *     CR3 数値を見せない — weight / confidence / 件数 / 類似度を描かない。配置には
 *         サーバが返す出所ラベル（source_label）をそのまま添える。
 *     CR4 閉世界の正直さ — 端の文言（fact_line）はサーバが唯一の正本。ここでは
 *         組み立てず、受け取った文字列をそのまま表示する。
 *     CR5 好奇心の文法 — バッジ・督促・自動表示をしない。ポーリングしない。
 *         「この先を知りたい」を押しても、見えている内容は変わらない。
 *     CR6 学習者を監視しない — 端への関心は明示タップのときだけ送る。
 *     CR7 学習者起点で外部 API を呼ばない — 呼ぶのは自サーバの読み取り API だけ。
 *     CR8 情報を落とさない — 取り消しは withdraw API（状態遷移）で行う。
 *
 * 公開契約 window.CorpusSea（呼び出し側は app.js。名前・引数は固定）:
 *   init(deps)   — 一度だけ。deps は将来の DI 用（現状は未使用）
 *   open()       — サイドバーの「論文の海」ボタンから。自動では絶対に呼ばない（CR5）
 *   close()      — オーバーレイを閉じる
 *   invalidate() — コース切替・ログアウト時。取得結果・議論の下書きを破棄する
 *
 * 描画資産についての決定（設計 §11 の「コース非依存化がどこまで素直か」への答え）:
 *   atlas-overlay.js は単一の #atlas-overlay を持ち、詳細パネル（atlas-panel.js）と
 *   landscape-layer.js が window.AtlasContext.courseId と学習者のコース状態に結び
 *   ついている。回遊のためにそこへ手を入れるとコースの地図の挙動が変わりうるため
 *   （CR2）、本モジュールは L1 骨格（GET /api/atlas?cartridge=）だけを読み、自前の
 *   簡易 SVG で「領域 + 論文ドット」を描く。atlas-data.js を経由しないのは、
 *   AtlasData.load() が window.AtlasContext.courseId を優先するため、コース選択中は
 *   分野を指定しても**コースの地図**が返ってしまうから（既存挙動は変更しない）。
 */
(function () {
  "use strict";

  const API = "/api";

  // 地図の組み直し（IK-1256）。骨格の座標は領域の箱が小さく、6 概念の領域でラベルが
  // 重なって読めなかった（「統計推論 シミュレーション装置・検出器」が一続きに見えた）。
  // 海は自前の描画なので、領域の並び（列と上下）は骨格のまま保ち、領域の中の概念だけを
  // ラベル幅から決めた格子に並べ直し、足りない領域は下へ伸ばす（コースの地図は変えない = CR2）。
  // 単位は SVG（font-size 10）。描画の都合の定数で、件数・量の表現ではない。
  const LABEL_CJK_W = 10;
  const LABEL_ASCII_W = 6;
  const LABEL_LINE_H = 12;
  const LABEL_FIRST_DY = 22;
  const MAX_LABEL_LINES = 2;
  const MAX_NODE_COLS = 3;
  const REGION_HEAD_H = 28;
  const NODE_ROW_PAD = 18;

  // 情報密度の段階表現（案A）。地図に出すのは「厚み」の**段階**だけで、件数も、
  // 件数に比例する連続量も描かない（CR3。オーナー裁定: 段階ビンは可、連続比例と
  // 数値は不可）。閾値は描画から見えない定数として1箇所に置く。
  //   領域の塗り: 0 → d0 / 1〜2 → d1 / 3〜5 → d2 / 6以上 → d3
  //   アンカーの円: 1 → 6 / 2〜3 → 9 / 4以上 → 12
  const REGION_DENSITY_THRESHOLDS = [1, 3, 6];
  const ANCHOR_RADIUS_THRESHOLDS = [1, 2, 4];
  const ANCHOR_RADII = [6, 9, 12];
  // 凡例の語彙。段階の名前であって、数量の言い換えではない（数字を書かない）。
  const DENSITY_LEGEND_LABELS = ["なし", "少しある", "蓄積あり", "厚い"];
  const DENSITY_LEGEND_TITLE = "閲覧できる論文の厚み";

  // 回答の出所（grounding）と根拠の格（tier）の表示語彙。app.js の GROUNDING_META /
  // TIER_META と同じ語彙を使う（学習者から見て同じものが同じ名前で見える必要がある）。
  // モジュールを自己完結させるため、discuss.js の DISCUSS_TOPIC_ID と同様に意図的な複製。
  const GROUNDING_META = {
    course_material: { label: "教材から回答", cls: "grounding-course", icon: "📘" },
    other_material: { label: "別の資料から回答", cls: "grounding-other", icon: "📄" },
    model_generated: { label: "AIの一般知識（出典なし）", cls: "grounding-model", icon: "💭" },
  };
  const TIER_META = {
    approved: { label: "承認済み", cls: "tier-approved" },
    source: { label: "原典", cls: "tier-source" },
    out_of_source: { label: "参考", cls: "tier-out" },
  };

  // document 直付け議論のスコープ。値はサーバ契約のまま（course_sources = その論文のみ）。
  // ラベルだけを document 文脈の事実に合わせる（設計 §5.2）。
  const SCOPE_OPTIONS = [
    { value: "course_sources", label: "この論文のみ" },
    { value: "all_visible", label: "閲覧できる周辺資料まで" },
  ];

  const state = {
    deps: {},
    overlayEl: null,
    lastFocus: null,
    view: "map", // "map" | "discuss"
    domainsLoaded: false,
    domains: [],
    domainKey: "",
    landscape: null,
    skeleton: null,
    documents: [],
    // 一覧に出ない閲覧可能な論文についてのサーバの事実文（IK-0414・optional）。
    documentFacts: [],
    selectedDocumentId: "",
    // 取得に失敗した区画（IK-1256）。失敗を「無い」と言い換えないための区別で、
    // 「この分野で閲覧できる論文はまだありません」は documents が空で取れたときだけ出す。
    loadFailed: { skeleton: false, documents: false },
    // 地図のアンカー円を押したときの論文リスト絞り込み。null で全件。
    // 押しても地図の見え方は変わらない（右のリストの範囲が変わるだけ）。
    anchorFilter: null,
    loading: false,
    // 端への関心（Phase D）。この画面で押した分の trace_id を持つだけで、
    // 押した結果によって地図・論文リスト・端の文言は一切変わらない（CR5）。
    interest: {},
    // 押した直後のサーバの事実文（何が起きたか。IK-1258）。キーは interestKey。
    interestFact: {},
    discuss: {
      documentId: "",
      title: "",
      scope: "course_sources",
      messages: [],
      sending: false,
      editingMessageId: "",
      historyLoaded: false,
    },
  };

  // -------------------------------------------------------------------
  // 取得（すべて読み取り専用。ポーリングしない — CR5 / CR9）
  // -------------------------------------------------------------------

  function token() {
    try {
      return localStorage.getItem("eg_token") || null;
    } catch (e) {
      return null;
    }
  }

  function apiFetch(path, opts) {
    opts = opts || {};
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    const t = token();
    if (t) headers["Authorization"] = "Bearer " + t;
    return fetch(API + path, Object.assign({}, opts, { headers: headers }));
  }

  // 取得失敗・404 はすべて null に丸める。呼び出し側はその区画ごと出さない
  // （fail-closed。代替データ・作り話で埋めない）。
  async function getJson(path) {
    try {
      const res = await apiFetch(path);
      if (!res.ok) return null;
      return await res.json();
    } catch (e) {
      return null;
    }
  }

  // 取得の結果を「取れた / 無い（404）/ 失敗」に分ける（IK-1256）。
  async function fetchJsonResult(path) {
    try {
      const res = await apiFetch(path);
      if (res.status === 404) return { status: "missing", data: null };
      if (!res.ok) return { status: "failed", data: null };
      return { status: "ok", data: await res.json() };
    } catch (e) {
      return { status: "failed", data: null };
    }
  }

  const LOAD_FAILED_TEXT = "読み込めませんでした。";
  const DOMAIN_HINT_TEXT = "分野を選ぶと、その分野の地図と、閲覧できる論文の一覧が出ます。";
  const DOMAINS_FAILED_TEXT = "論文の海を読み込めませんでした。閉じて、もう一度開いてください。";

  function loadFailedHtml() {
    return '<div class="corpus-sea-load-failed" role="note">' + esc(LOAD_FAILED_TEXT) +
      ' <button type="button" class="corpus-sea-reload" data-corpus-reload="1">もう一度読み込む</button></div>';
  }

  function bindReload(box) {
    if (!box) return;
    box.querySelectorAll("[data-corpus-reload]").forEach(function (b) {
      b.addEventListener("click", function () {
        if (state.domainKey) selectDomain(state.domainKey);
      });
    });
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // -------------------------------------------------------------------
  // オーバーレイの骨組み
  // -------------------------------------------------------------------

  function ensureOverlay() {
    if (state.overlayEl) return state.overlayEl;
    const ov = document.createElement("div");
    ov.className = "corpus-sea-overlay";
    ov.id = "corpus-sea-overlay";
    ov.hidden = true;
    ov.innerHTML =
      '<div class="corpus-sea-sheet" role="dialog" aria-modal="true" aria-labelledby="corpus-sea-title">' +
        '<div class="corpus-sea-head">' +
          '<span class="corpus-sea-title" id="corpus-sea-title">🌊 論文の海</span>' +
          '<div class="corpus-sea-domain-picker" id="corpus-sea-domains"></div>' +
          '<button type="button" class="corpus-sea-close" id="corpus-sea-close" title="閉じる" aria-label="閉じる">×</button>' +
        '</div>' +
        '<div class="corpus-sea-note" id="corpus-sea-note"></div>' +
        '<div class="corpus-sea-body" id="corpus-sea-map-view">' +
          '<div class="corpus-sea-mapcol">' +
            '<div class="corpus-sea-map" id="corpus-sea-map"></div>' +
            '<div class="corpus-sea-edges" id="corpus-sea-edges"></div>' +
          '</div>' +
          '<div class="corpus-sea-side">' +
            '<div class="corpus-sea-papers" id="corpus-sea-papers"></div>' +
            '<div class="corpus-sea-detail" id="corpus-sea-detail"></div>' +
          '</div>' +
        '</div>' +
        '<div class="corpus-sea-discuss" id="corpus-sea-discuss-view" hidden>' +
          '<div class="corpus-sea-discuss-bar" id="corpus-sea-discuss-bar"></div>' +
          '<div class="corpus-sea-opening" id="corpus-sea-opening"></div>' +
          '<div class="corpus-sea-chat" id="corpus-sea-chat"></div>' +
          '<div class="corpus-sea-composer">' +
            '<input type="text" id="corpus-sea-input" placeholder="この論文について考えを書く…（Enterで送信）">' +
            '<button type="button" class="corpus-sea-send-btn" id="corpus-sea-send">送信</button>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(ov);
    state.overlayEl = ov;
    bindShell(ov);
    return ov;
  }

  function bindShell(ov) {
    ov.querySelector("#corpus-sea-close").addEventListener("click", close);
    ov.addEventListener("mousedown", function (e) {
      if (e.target === ov) close(); // シート外クリックで閉じる
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && state.overlayEl && !state.overlayEl.hidden) close();
    });
    const input = ov.querySelector("#corpus-sea-input");
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") submitDiscussInput();
    });
    ov.querySelector("#corpus-sea-send").addEventListener("click", submitDiscussInput);
  }

  function el(id) {
    return state.overlayEl ? state.overlayEl.querySelector("#" + id) : null;
  }

  function setView(view) {
    state.view = view;
    const mapView = el("corpus-sea-map-view");
    const discussView = el("corpus-sea-discuss-view");
    if (mapView) mapView.hidden = view !== "map";
    if (discussView) discussView.hidden = view !== "discuss";
    const picker = el("corpus-sea-domains");
    if (picker) picker.hidden = view !== "map";
  }

  // -------------------------------------------------------------------
  // Phase A: ドメイン選択
  // -------------------------------------------------------------------

  async function loadDomains() {
    const data = await getJson("/learning/corpus/domains");
    if (!data) {
      // fail-closed: 取得できなかったことを「無い」と言い換えない（CR4）。
      // 失敗した事実だけを言い、次に開いたときに取り直せるよう未取得のままにする（IK-1256）。
      state.domains = [];
      state.domainsLoaded = false;
      renderNote(DOMAINS_FAILED_TEXT);
      renderDomains();
      return;
    }
    const list = Array.isArray(data.domains) ? data.domains : [];
    state.domains = list;
    state.domainsLoaded = true;
    if (!list.length) {
      renderNote("いま閲覧できる分野の地図はありません。");
      renderDomains();
      return;
    }
    // 開いた直後に空白だけが見える状態にしない（IK-1256）: 何を押せばよいかを一文で言う。
    // 自動では選ばない（どの分野を見るかは学習者が選ぶ — CR5）。
    renderNote(state.domainKey ? "" : DOMAIN_HINT_TEXT);
    renderDomains();
    // 1件だけなら選ぶ手間を置かない（画面を1操作分短くするだけで、内容は変わらない）。
    if (list.length === 1) await selectDomain(domainKeyOf(list[0]));
  }

  function domainKeyOf(entry) {
    return (entry && (entry.domain_key || "")) || "";
  }

  // 表示名はサーバの返す文字列をそのまま使う（label / domain_name のどちらでも
  // 受けられるようにしておき、無ければ domain_key を出す＝作らない）。
  function domainLabelOf(entry) {
    if (!entry) return "";
    return entry.label || entry.domain_name || entry.domain_key || "";
  }

  // 「閲覧できる論文が配置されているか」の bool。件数ではない（CR3）。
  function domainHasPapers(entry) {
    if (!entry) return false;
    if (typeof entry.has_placements === "boolean") return entry.has_placements;
    if (typeof entry.has_visible_papers === "boolean") return entry.has_visible_papers;
    return false;
  }

  function renderDomains() {
    const box = el("corpus-sea-domains");
    if (!box) return;
    if (!state.domains.length) {
      box.innerHTML = "";
      return;
    }
    let html = "";
    state.domains.forEach(function (d) {
      const key = domainKeyOf(d);
      const active = key === state.domainKey ? " active" : "";
      const papers = domainHasPapers(d)
        ? '<span class="corpus-sea-domain-dot" title="閲覧できる論文が置かれています"></span>'
        : "";
      html += '<button type="button" class="corpus-sea-domain-btn' + active + '" data-corpus-domain="' +
        esc(key) + '">' + esc(domainLabelOf(d)) + papers + "</button>";
    });
    box.innerHTML = html;
    box.querySelectorAll("[data-corpus-domain]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        selectDomain(this.getAttribute("data-corpus-domain"));
      });
    });
  }

  function renderNote(text) {
    const note = el("corpus-sea-note");
    if (!note) return;
    note.textContent = text || "";
    note.hidden = !text;
  }

  async function selectDomain(domainKey) {
    if (!domainKey) return;
    state.domainKey = domainKey;
    state.selectedDocumentId = "";
    state.anchorFilter = null;
    state.landscape = null;
    state.skeleton = null;
    state.documents = [];
    state.documentFacts = [];
    state.loadFailed = { skeleton: false, documents: false };
    state.loading = true;
    renderNote("");
    renderDomains();
    renderMap();
    renderPapers();
    renderDetail();
    renderEdges();

    const q = "?domain_key=" + encodeURIComponent(domainKey);
    const [landscape, skeletonResult, documentsResult] = await Promise.all([
      getJson("/learning/corpus/landscape" + q),
      // 骨格そのものは既存の atlas API から明示カートリッジで取る（座標の二重管理をしない）。
      fetchJsonResult("/atlas?cartridge=" + encodeURIComponent(domainKey)),
      fetchJsonResult("/learning/corpus/documents" + q),
    ]);
    if (state.domainKey !== domainKey) return; // 遅延応答ガード（別分野へ切替済み）
    const skeleton = skeletonResult.data;
    const documents = documentsResult.data;
    state.loading = false;
    // 404（骨格なし）は「無い」、それ以外の失敗は「読み込めなかった」（IK-1256）。
    state.loadFailed = {
      skeleton: skeletonResult.status === "failed",
      documents: documentsResult.status !== "ok",
    };
    state.landscape = landscape;
    state.skeleton = skeleton;
    state.documents = (documents && Array.isArray(documents.documents)) ? documents.documents : [];
    // facts は optional。無い・形が違うときは何も出さない（fail-soft）。
    state.documentFacts = (documents && Array.isArray(documents.facts))
      ? documents.facts.filter(function (f) { return typeof f === "string" && f; })
      : [];
    renderMap();
    renderPapers();
    renderDetail();
    renderEdges();
  }

  // -------------------------------------------------------------------
  // Phase A: 地図（簡易描画）
  // -------------------------------------------------------------------

  function level1() {
    const s = state.skeleton;
    return (s && s.levels && s.levels["1"]) || null;
  }

  // 配置先アンカーの座標を L1 データから解決する（landscape-layer.js と同じ規則。
  // 概念ノードはノード脇、領域は箱の右上寄り）。描かれていない位置は null で省く。
  // 概念ノードが L1 に描かれていない（骨格側で霧の領域の概念は出ない）配置は、
  // 配置の region_id（landscape 応答）の箱の中に並べる（IK-0847。slot は領域内の順番）。
  // 組み直した地図（layoutLevel）では、L1 に無い概念も anchorRegion の箱の中に場所を
  // 持つので、ふつうは posById で引ける。円は概念の点そのものに重ねる（どのラベルの円かを
  // 位置で読めるように — IK-1256）。
  function anchorPoint(nodeId, posById, regionById, density) {
    const node = posById[nodeId];
    if (node) return [node.x, node.y];
    const region = regionById[nodeId];
    if (region) return [region.x + region.w - 16, region.y + 13];
    const home = density && density.anchorRegion ? density.anchorRegion[nodeId] : "";
    const box = home ? regionById[home] : null;
    if (box) {
      const slot = density.anchorSlot[nodeId] || 0;
      const perRow = Math.max(1, Math.floor((box.w - 20) / 28));
      const row = Math.floor(slot / perRow);
      return [box.x + 20 + (slot - row * perRow) * 28, box.y + 40 + row * 28];
    }
    return null;
  }

  function labelWidth(text) {
    let w = 0;
    String(text || "").split("").forEach(function (ch) {
      w += ch.charCodeAt(0) < 0x100 ? LABEL_ASCII_W : LABEL_CJK_W;
    });
    return w;
  }

  // ラベルを幅 maxW に収まる行へ割る（中黒の直後を優先して割る）。
  function wrapLabel(text, maxW) {
    const chars = String(text || "").split("");
    const lines = [];
    let cur = "";
    let w = 0;
    chars.forEach(function (ch) {
      const cw = ch.charCodeAt(0) < 0x100 ? LABEL_ASCII_W : LABEL_CJK_W;
      if (cur && w + cw > maxW) {
        const cut = cur.lastIndexOf("・");
        if (cut > 0 && cut < cur.length - 1) {
          lines.push(cur.slice(0, cut + 1));
          cur = cur.slice(cut + 1);
          w = labelWidth(cur);
        } else {
          lines.push(cur);
          cur = "";
          w = 0;
        }
      }
      cur += ch;
      w += cw;
    });
    if (cur) lines.push(cur);
    return lines.length ? lines : [""];
  }

  // 領域の並びは骨格のまま、領域の中の概念を格子に並べ直す（IK-1256）。
  // 戻り値: { regions: [{id,label,x,y,w,h}], nodes: [{id,region,label,lines,x,y}], viewBox }
  function layoutLevel(lvl, density) {
    const meta = (state.skeleton && state.skeleton.nodes) || {};
    const regions = (lvl.regions || []).map(function (r) { return Object.assign({}, r); });
    const byRegion = {};
    (lvl.nodes || []).forEach(function (n) {
      const key = n.region || "";
      (byRegion[key] = byRegion[key] || []).push({
        id: n.id, label: n.label || (meta[n.id] || {}).label || n.id, x: n.x, y: n.y,
      });
    });
    // L1 に描かれていない概念（骨格側で霧の領域）に置かれた論文も、その領域の箱の中に点を置く。
    Object.keys((density && density.anchorRegion) || {}).forEach(function (id) {
      const key = density.anchorRegion[id];
      (byRegion[key] = byRegion[key] || []).push({
        id: id, label: (meta[id] || {}).label || id, x: 1e9, y: 1e9 + (density.anchorSlot[id] || 0),
      });
    });
    const placers = {};
    regions.forEach(function (r) {
      const list = (byRegion[r.id] || []).slice().sort(function (a, b) {
        return (a.y - b.y) || (a.x - b.x);
      });
      const inner = Math.max(40, r.w - 16);
      let cols = Math.min(MAX_NODE_COLS, Math.max(1, list.length));
      let wrapped = [];
      for (; cols >= 1; cols--) {
        const cw = inner / cols;
        wrapped = list.map(function (n) { return wrapLabel(n.label, cw - 6); });
        if (cols === 1 || wrapped.every(function (l) { return l.length <= MAX_LABEL_LINES; })) break;
      }
      cols = Math.max(1, cols);
      const cellW = inner / cols;
      let maxLines = 1;
      wrapped.forEach(function (l) { if (l.length > maxLines) maxLines = l.length; });
      const rowH = LABEL_FIRST_DY + (maxLines - 1) * LABEL_LINE_H + NODE_ROW_PAD;
      const rows = Math.ceil(list.length / cols);
      r.needH = list.length ? REGION_HEAD_H + rows * rowH : 0;
      placers[r.id] = function (top) {
        return list.map(function (n, i) {
          return {
            id: n.id, region: r.id, label: n.label, lines: wrapped[i] || [n.label],
            x: r.x + 8 + cellW * (i - Math.floor(i / cols) * cols + 0.5),
            y: top + REGION_HEAD_H + Math.floor(i / cols) * rowH + 2,
          };
        });
      };
    });
    // 縦の伸びは「同じ高さで始まる領域の帯」ごとに最大の伸びを取り、下の帯をその分ずらす
    // （列をまたいで上下の並びを保ち、領域どうしを重ねない）。
    const bandGrowth = {};
    regions.forEach(function (r) {
      const g = Math.max(0, (r.needH || 0) - r.h);
      bandGrowth[r.y] = Math.max(bandGrowth[r.y] || 0, g);
    });
    const bands = Object.keys(bandGrowth).map(Number).sort(function (a, b) { return a - b; });
    const nodes = [];
    let maxBottom = 0;
    regions.forEach(function (r) {
      let shift = 0;
      bands.forEach(function (b) { if (b < r.y) shift += bandGrowth[b]; });
      const origY = r.y;
      r.y = origY + shift;
      r.h = r.h + bandGrowth[origY];
      placers[r.id](r.y).forEach(function (n) { nodes.push(n); });
      if (r.y + r.h > maxBottom) maxBottom = r.y + r.h;
    });
    const vb = Array.isArray(lvl.viewBox) ? lvl.viewBox : [680, 370];
    return { regions: regions, nodes: nodes, viewBox: [vb[0], Math.max(vb[1], maxBottom + 12)] };
  }

  function placements() {
    const l = state.landscape;
    return (l && Array.isArray(l.placements)) ? l.placements : [];
  }

  function svgEsc(s) {
    return esc(s);
  }

  // --- 情報密度（段階ビン） ---------------------------------------------
  // 「厚み」の材料は distinct な document の集合。段階に落とす前の数は関数の外へ
  // 出さない（描画・DOM・aria のいずれにも件数を出さない — CR3）。

  // アンカー（概念ノード id / 領域 id）と領域ごとに、置かれた論文の集合を作る。
  // 霧も厚みもこの配置の集合から決める（IK-0847。骨格側の被覆＝ r.kind では決めない —
  // コース側の地図の霧の意味は変えない = CR2）。
  function densityIndex(posById, regionById) {
    const anchors = {};
    const regions = {};
    const anchorRegion = {};
    const anchorSlot = {};
    const slotsUsed = {};
    placements().forEach(function (p) {
      const anchorId = p.anchor_node_id || "";
      const docId = p.document_id || "";
      if (!anchorId || !docId) return;
      (anchors[anchorId] = anchors[anchorId] || {})[docId] = true;
      const node = posById[anchorId];
      // 概念ノードは帰属領域へ、領域そのものへの配置はその領域へ寄せる。L1 に概念ノードが
      // 無ければ配置が持つ region_id へ寄せる。
      const regionId = node
        ? (node.region || "")
        : (regionById[anchorId] ? anchorId : (p.region_id || ""));
      if (!regionId || !regionById[regionId]) return;
      (regions[regionId] = regions[regionId] || {})[docId] = true;
      if (!node && !regionById[anchorId] && !(anchorId in anchorRegion)) {
        anchorRegion[anchorId] = regionId;
        anchorSlot[anchorId] = slotsUsed[regionId] || 0;
        slotsUsed[regionId] = anchorSlot[anchorId] + 1;
      }
    });
    return { anchors: anchors, regions: regions, anchorRegion: anchorRegion, anchorSlot: anchorSlot };
  }

  function countOf(index, key) {
    const bucket = index[key];
    return bucket ? Object.keys(bucket).length : 0;
  }

  // 段階ビン。連続比例（半径や不透明度を件数に比例させる）はしない。
  function regionDensityLevel(count) {
    let level = 0;
    for (let i = 0; i < REGION_DENSITY_THRESHOLDS.length; i++) {
      if (count >= REGION_DENSITY_THRESHOLDS[i]) level = i + 1;
    }
    return level;
  }

  function anchorRadius(count) {
    let r = ANCHOR_RADII[0];
    for (let i = 0; i < ANCHOR_RADIUS_THRESHOLDS.length; i++) {
      if (count >= ANCHOR_RADIUS_THRESHOLDS[i]) r = ANCHOR_RADII[i];
    }
    return r;
  }

  // アンカーの表示名（概念ノード → 骨格ノード辞書 → 領域 → id の順。作らない）。
  // 領域アンカーは領域そのものの名前を先に引く（IK-0941。骨格側の詳細パネル用の辞書は
  // 状態を名前に混ぜていた時期があり、海の塗りと食い違う状態を名乗った）。
  function anchorLabel(anchorId, posById, regionById) {
    const region = regionById[anchorId];
    if (region && region.label) return region.label;
    const node = posById[anchorId];
    if (node && node.label) return node.label;
    const meta = ((state.skeleton && state.skeleton.nodes) || {})[anchorId];
    if (meta && meta.label) return meta.label;
    return anchorId;
  }

  function densityLegendHtml() {
    let html = '<div class="corpus-sea-density-legend">' +
      '<span class="corpus-sea-density-legend-hd">' + esc(DENSITY_LEGEND_TITLE) + "</span>";
    DENSITY_LEGEND_LABELS.forEach(function (label, i) {
      html += '<span class="corpus-sea-density-step">' +
        '<span class="corpus-sea-density-swatch d' + i + '"></span>' +
        '<span class="corpus-sea-density-label">' + esc(label) + "</span></span>";
    });
    return html + "</div>";
  }

  // IK-0942（第 25 周 第 7 波）: 地図の版をほかの面と同じ呼び方（「地図 版 X」）で添える。
  // 文はサーバの skeleton_version_label（label_vocab.atlas_version_label）を素通しで描く。
  function versionLineHtml() {
    const l = state.landscape;
    const label = l && typeof l.skeleton_version_label === "string" ? l.skeleton_version_label : "";
    if (!label) return "";
    return '<div class="corpus-sea-version" style="font-size:11.5px;color:var(--color-text-secondary,#666);margin-top:4px">' +
      esc(label) + "</div>";
  }

  function renderMap() {
    const box = el("corpus-sea-map");
    if (!box) return;
    const lvl = level1();
    if (!lvl) {
      // fail-closed: 骨格が無い / 取得に失敗したら地図領域ごと出さない。
      // 取得に失敗したときは、無いと言い換えず事実を言う（IK-1256）。
      box.innerHTML = state.loading
        ? '<div class="corpus-sea-loading">読み込み中…</div>'
        : (state.loadFailed.skeleton ? loadFailedHtml() : "");
      bindReload(box);
      return;
    }
    const rawPos = {};
    (lvl.nodes || []).forEach(function (n) { rawPos[n.id] = n; });
    const rawRegion = {};
    (lvl.regions || []).forEach(function (r) { rawRegion[r.id] = r; });
    const density = densityIndex(rawPos, rawRegion);
    const laid = layoutLevel(lvl, density);
    const vb = laid.viewBox;
    const posById = {};
    laid.nodes.forEach(function (n) { posById[n.id] = n; });
    const regionById = {};
    laid.regions.forEach(function (r) { regionById[r.id] = r; });
    const selectedAnchor = state.anchorFilter ? state.anchorFilter.anchorId : "";

    let svg = '<svg viewBox="0 0 ' + vb[0] + " " + vb[1] + '" class="corpus-sea-svg" role="img" ' +
      'aria-label="この分野の地図と、閲覧できる論文の位置">';
    // 領域（塗りは「厚み」の段階）。霧は「この海で閲覧できる論文の配置が無い領域」で、
    // 骨格側の被覆（r.kind）では決めない（IK-0847）。
    laid.regions.forEach(function (r) {
      const level = regionDensityLevel(countOf(density.regions, r.id));
      const fog = level === 0;
      const cls = fog
        ? "corpus-sea-region fog"
        : "corpus-sea-region d" + regionDensityLevel(countOf(density.regions, r.id));
      svg += '<g class="' + cls + '">';
      svg += '<rect x="' + r.x + '" y="' + r.y + '" width="' + r.w + '" height="' + r.h +
        '" rx="10"></rect>';
      svg += '<text x="' + (r.x + 10) + '" y="' + (r.y + 16) + '">' + svgEsc(r.label || r.id) + "</text>";
      svg += "</g>";
    });
    // 概念ノード（ラベルは幅に合わせて最大 2 行に折る — 重ねない）
    laid.nodes.forEach(function (n) {
      svg += '<g class="corpus-sea-node">';
      svg += '<circle cx="' + n.x + '" cy="' + n.y + '" r="5"></circle>';
      svg += '<text x="' + n.x + '" y="' + (n.y + LABEL_FIRST_DY) + '" text-anchor="middle">';
      n.lines.forEach(function (line, i) {
        svg += '<tspan x="' + n.x + '" dy="' + (i === 0 ? 0 : LABEL_LINE_H) + '">' + svgEsc(line) + "</tspan>";
      });
      svg += "</text></g>";
    });
    // アンカーごとに円1つ。半径は段階ビン（羅列も「…」も持たない＝数を数えさせない）。
    // 円は概念の点の上に重ね、ホバーで名前が出る（title）。
    Object.keys(density.anchors).forEach(function (anchorId) {
      const point = anchorPoint(anchorId, posById, regionById, density);
      if (!point) return;
      const label = anchorLabel(anchorId, posById, regionById);
      const sel = anchorId === selectedAnchor ? " selected" : "";
      svg += '<g class="corpus-sea-anchor-dot' + sel + '" data-corpus-anchor="' + esc(anchorId) +
        '" tabindex="0" role="button" aria-pressed="' + (sel ? "true" : "false") +
        '" aria-label="' + esc(label + " に置かれている論文を見る") + '">' +
        "<title>" + svgEsc(label) + "</title>" +
        '<circle cx="' + point[0] + '" cy="' + point[1] + '" r="' +
        anchorRadius(countOf(density.anchors, anchorId)) + '"></circle></g>';
    });
    svg += "</svg>";
    box.innerHTML = svg + densityLegendHtml() + versionLineHtml();
    box.querySelectorAll("[data-corpus-anchor]").forEach(function (g) {
      const pick = function () { selectAnchor(g.getAttribute("data-corpus-anchor")); };
      g.addEventListener("click", pick);
      g.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); }
      });
    });
  }

  // 地図のアンカーを押す → 右の論文リストをその場所の論文に絞る。
  // 地図の描画も、端の文言も、詳細パネルも変えない（見え方を増やすのは一覧の範囲だけ）。
  function selectAnchor(anchorId) {
    if (!anchorId) return;
    const lvl = level1();
    const posById = {};
    const regionById = {};
    if (lvl) {
      (lvl.nodes || []).forEach(function (n) { posById[n.id] = n; });
      (lvl.regions || []).forEach(function (r) { regionById[r.id] = r; });
    }
    const docIds = {};
    placements().forEach(function (p) {
      if ((p.anchor_node_id || "") !== anchorId) return;
      if (p.document_id) docIds[p.document_id] = true;
    });
    state.anchorFilter = {
      anchorId: anchorId,
      label: anchorLabel(anchorId, posById, regionById),
      docIds: docIds,
    };
    markSelectedAnchor();
    renderPapers();
  }

  function clearAnchorFilter() {
    state.anchorFilter = null;
    markSelectedAnchor();
    renderPapers();
  }

  // 押した円に印を付けるだけ（地図を描き直さない — 見え方は変えず、どれを選んだかだけを示す。IK-1256）。
  function markSelectedAnchor() {
    const box = el("corpus-sea-map");
    if (!box) return;
    const selected = state.anchorFilter ? state.anchorFilter.anchorId : "";
    box.querySelectorAll("[data-corpus-anchor]").forEach(function (g) {
      const on = g.getAttribute("data-corpus-anchor") === selected;
      g.classList.toggle("selected", on);
      g.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }

  // -------------------------------------------------------------------
  // Phase A: 論文リストと詳細パネル
  // -------------------------------------------------------------------

  // 一覧の下に置くサーバの事実文（この分野の地図に結びついていない閲覧可能な論文の題名）。
  // 文言はサーバが組む（JS で語彙・件数を足さない）。地図の位置には置かない。
  function documentFactsHtml() {
    const facts = state.documentFacts || [];
    if (!facts.length) return "";
    return facts.map(function (f) {
      return '<div class="corpus-sea-doc-fact">' + esc(f) + "</div>";
    }).join("");
  }

  function renderPapers() {
    const box = el("corpus-sea-papers");
    if (!box) return;
    if (state.loading) {
      box.innerHTML = '<div class="corpus-sea-loading">読み込み中…</div>';
      return;
    }
    if (!state.domainKey) {
      box.innerHTML = "";
      return;
    }
    if (state.loadFailed && state.loadFailed.documents) {
      // 取得に失敗したときは「論文が無い」と言わない（IK-1256。サーバが落ちた日に
      // 「この分野は空」と読まれた）。
      box.innerHTML = loadFailedHtml();
      bindReload(box);
      return;
    }
    if (!state.documents.length) {
      box.innerHTML = '<div class="corpus-sea-empty">この分野で閲覧できる論文はまだありません。</div>' +
        documentFactsHtml();
      return;
    }
    const filter = state.anchorFilter;
    const rows = filter
      ? state.documents.filter(function (d) { return !!filter.docIds[d.document_id]; })
      : state.documents;
    let html;
    if (filter) {
      html = '<div class="corpus-sea-filter-hd">' +
        '<span class="corpus-sea-filter-label">「' + esc(filter.label) + '」に置かれている論文</span>' +
        '<button type="button" class="corpus-sea-filter-clear" id="corpus-sea-filter-clear">' +
        "絞り込みを解除</button></div>";
      if (!rows.length) {
        html += '<div class="corpus-sea-empty">この場所に置かれている論文は、いまこの一覧には出せません。</div>';
      }
    } else {
      html = '<div class="corpus-sea-sec-hd">閲覧できる論文（新しい順）</div>';
    }
    rows.forEach(function (d) {
      const active = d.document_id === state.selectedDocumentId ? " active" : "";
      const meta = [];
      if (Array.isArray(d.authors) && d.authors.length) meta.push(d.authors.join(", "));
      if (d.year) meta.push(String(d.year));
      html += '<button type="button" class="corpus-sea-paper' + active + '" data-corpus-doc-row="' +
        esc(d.document_id) + '">';
      html += '<span class="corpus-sea-paper-title">' + esc(d.title || "") + "</span>";
      if (meta.length) html += '<span class="corpus-sea-paper-meta">' + esc(meta.join(" · ")) + "</span>";
      if (d.placed === false) {
        html += '<span class="corpus-sea-paper-note">この論文は、現在の分野の地図には置かれていません。</span>';
      }
      html += "</button>";
    });
    html += documentFactsHtml();
    box.innerHTML = html;
    const clearBtn = box.querySelector("#corpus-sea-filter-clear");
    if (clearBtn) clearBtn.addEventListener("click", clearAnchorFilter);
    box.querySelectorAll("[data-corpus-doc-row]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        selectDocument(this.getAttribute("data-corpus-doc-row"));
      });
    });
  }

  function findDocument(docId) {
    for (let i = 0; i < state.documents.length; i++) {
      if (state.documents[i].document_id === docId) return state.documents[i];
    }
    return null;
  }

  function selectDocument(docId) {
    state.selectedDocumentId = docId || "";
    renderPapers();
    renderDetail();
  }

  function renderDetail() {
    const box = el("corpus-sea-detail");
    if (!box) return;
    const docId = state.selectedDocumentId;
    if (!docId) {
      box.innerHTML = "";
      return;
    }
    const doc = findDocument(docId);
    const mine = placements().filter(function (p) { return p.document_id === docId; });
    const title = (doc && doc.title) || (mine[0] && mine[0].document_title) || "";
    let html = '<div class="corpus-sea-detail-card">';
    html += '<div class="corpus-sea-detail-title">' + esc(title) + "</div>";
    const meta = [];
    if (doc && Array.isArray(doc.authors) && doc.authors.length) meta.push(doc.authors.join(", "));
    if (doc && doc.year) meta.push(String(doc.year));
    if (meta.length) html += '<div class="corpus-sea-detail-meta">' + esc(meta.join(" · ")) + "</div>";
    if (mine.length) {
      html += '<div class="corpus-sea-sec-hd">この論文の位置づけ</div>';
      mine.forEach(function (p) {
        html += '<div class="corpus-sea-placement">';
        html += '<span class="corpus-sea-placement-node">' + esc(p.node_label || p.anchor_node_id || "") + "</span>";
        const persp = p.perspective_label || p.perspective || "";
        if (persp) html += '<span class="corpus-sea-placement-persp">' + esc(persp) + "</span>";
        // 出所ラベルはサーバの文字列をそのまま出す（CR3。ここで作らない・数値にしない）。
        if (p.source_label) {
          html += '<span class="corpus-sea-placement-source">' + esc(p.source_label) + "</span>";
        }
        html += "</div>";
      });
    } else {
      html += '<div class="corpus-sea-detail-fact">この論文は、現在の分野の地図には置かれていません。</div>';
    }
    if (!doc || doc.can_discuss !== false) {
      html += '<button type="button" class="corpus-sea-discuss-btn" id="corpus-sea-open-discuss">この論文と議論する</button>';
    }
    html += "</div>";
    box.innerHTML = html;
    const btn = box.querySelector("#corpus-sea-open-discuss");
    if (btn) {
      btn.addEventListener("click", function () { openDiscuss(docId, title); });
    }
  }

  // -------------------------------------------------------------------
  // Phase C/D: 地図の端（縁・外）と関心タップ
  // -------------------------------------------------------------------

  function interestKey(ring, regionId) {
    return state.domainKey + "|" + ring + "|" + (regionId || "");
  }

  function frontierButtonHtml(ring, regionId) {
    const key = interestKey(ring, regionId);
    const traceId = state.interest[key] || "";
    const label = traceId ? "気になるに追加済み（取り消す）" : "この先を知りたい";
    const fact = traceId ? (state.interestFact[key] || "") : "";
    return '<button type="button" class="corpus-sea-frontier-btn' + (traceId ? " on" : "") +
      '" data-corpus-ring="' + esc(ring) + '" data-corpus-region="' + esc(regionId || "") + '">' +
      esc(label) + "</button>" +
      (fact ? '<div class="corpus-sea-frontier-fact" role="note">' + esc(fact) + "</div>" : "");
  }

  function renderEdges() {
    const box = el("corpus-sea-edges");
    if (!box) return;
    const l = state.landscape;
    if (!l) {
      box.innerHTML = "";
      return;
    }
    const fringe = Array.isArray(l.fringe) ? l.fringe : [];
    const outer = l.outer || null;
    if (!fringe.length && !outer) {
      box.innerHTML = "";
      return;
    }
    let html = "";
    // どこに「この先を知りたい」が出るか（サーバの事実文を素通し — IK-1258 / CR4）。
    if (typeof l.frontier_note === "string" && l.frontier_note) {
      html += '<div class="corpus-sea-frontier-note">' + esc(l.frontier_note) + "</div>";
    }
    fringe.forEach(function (f) {
      html += '<div class="corpus-sea-edge fringe">';
      if (f.region_label || f.region_id) {
        html += '<div class="corpus-sea-edge-region">' + esc(f.region_label || f.region_id) + "</div>";
      }
      // fact_line はサーバが正本（CR4）。ここで文言を作らない・言い換えない。
      html += '<div class="corpus-sea-edge-fact">' + esc(f.fact_line || "") + "</div>";
      const titles = Array.isArray(f.paper_titles) ? f.paper_titles : [];
      if (titles.length) {
        html += '<ul class="corpus-sea-edge-papers">';
        titles.forEach(function (t) { html += "<li>" + esc(t) + "</li>"; });
        html += "</ul>";
      }
      html += frontierButtonHtml("fringe", f.region_id || "");
      html += "</div>";
    });
    if (outer) {
      html += '<div class="corpus-sea-edge outer">';
      html += '<div class="corpus-sea-edge-fact">' + esc(outer.fact_line || "") + "</div>";
      html += frontierButtonHtml("outer", "");
      html += "</div>";
    }
    box.innerHTML = html;
    box.querySelectorAll("[data-corpus-ring]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        toggleFrontierInterest(this.getAttribute("data-corpus-ring"),
          this.getAttribute("data-corpus-region"), this);
      });
    });
  }

  // 明示タップのときだけ記録する（CR6）。押した結果で提示内容は変えない（CR5）—
  // 変わるのはこのボタン自身のラベル（取り消せることを示す）だけ。
  async function toggleFrontierInterest(ring, regionId, btn) {
    if (!state.domainKey || !ring) return;
    const key = interestKey(ring, regionId);
    const traceId = state.interest[key] || "";
    btn.disabled = true;
    try {
      if (traceId) {
        const res = await apiFetch(
          "/learning/corpus/frontier-interest/" + encodeURIComponent(traceId) + "/withdraw",
          { method: "POST" }
        );
        if (res.ok) {
          delete state.interest[key];
          delete state.interestFact[key];
        }
      } else {
        const body = { domain_key: state.domainKey, ring: ring };
        if (regionId) body.region_id = regionId;
        const res = await apiFetch("/learning/corpus/frontier-interest", {
          method: "POST", body: JSON.stringify(body),
        });
        if (res.ok) {
          const data = await res.json();
          if (data && data.trace_id) state.interest[key] = data.trace_id;
          if (data && typeof data.fact === "string") state.interestFact[key] = data.fact;
        }
      }
    } catch (e) {
      // 失敗は静かに元のまま（作り話の成功表示をしない）
    }
    btn.disabled = false;
    renderEdges();
  }

  // -------------------------------------------------------------------
  // Phase B: document 直付け discuss
  // -------------------------------------------------------------------

  function docPath(suffix) {
    return "/learning/documents/" + encodeURIComponent(state.discuss.documentId) + suffix;
  }

  function renderDiscussBar() {
    const bar = el("corpus-sea-discuss-bar");
    if (!bar) return;
    let html = '<button type="button" class="corpus-sea-back" id="corpus-sea-back">← 論文の海へ戻る</button>';
    // モードバー（コース版の .mode-bar.discuss と同じ中立表示。コース外であることを添える）
    html += '<span class="corpus-sea-mode">🗣 論文と議論中（コース外）</span>';
    html += '<span class="corpus-sea-doc-title">' + esc(state.discuss.title || "") + "</span>";
    html += '<span class="corpus-sea-scope-label">範囲:</span>';
    html += '<div class="corpus-sea-scope-toggle">';
    SCOPE_OPTIONS.forEach(function (opt) {
      const active = state.discuss.scope === opt.value ? " active" : "";
      html += '<button type="button" class="corpus-sea-scope-opt' + active +
        '" data-corpus-scope="' + esc(opt.value) + '">' + esc(opt.label) + "</button>";
    });
    html += "</div>";
    bar.innerHTML = html;
    bar.querySelector("#corpus-sea-back").addEventListener("click", backToMap);
    bar.querySelectorAll("[data-corpus-scope]").forEach(function (b) {
      b.addEventListener("click", function () {
        state.discuss.scope = this.getAttribute("data-corpus-scope") || "course_sources";
        renderDiscussBar();
      });
    });
  }

  // 議論ビューを離れる。着地画面・digest はコース文脈だけの機構なので呼ばない
  // （設計 §5.4 の縮退の明示）。discuss.js の document 文脈だけを解除する。
  function leaveDiscussView() {
    const openingEl = el("corpus-sea-opening");
    if (openingEl) openingEl.setAttribute("data-discuss-active", "false");
    if (window.Discuss && window.Discuss.exitDocumentContext) window.Discuss.exitDocumentContext();
  }

  function backToMap() {
    leaveDiscussView();
    setView("map");
  }

  async function openDiscuss(docId, title) {
    if (!docId) return;
    state.discuss = {
      documentId: docId,
      title: title || "",
      scope: "course_sources",
      messages: [],
      sending: false,
      editingMessageId: "",
      historyLoaded: false,
    };
    setView("discuss");
    renderDiscussBar();
    renderChat();
    const openingEl = el("corpus-sea-opening");
    if (openingEl) {
      openingEl.innerHTML = '<div class="corpus-sea-loading">読み込み中…</div>';
      // 議論中であることの合図（discuss.js の遅延応答ガードが読む）。
      openingEl.setAttribute("data-discuss-active", "true");
      // 既存の discuss 開幕画面をそのまま再利用する（設計 §5.3。DTO はコース版と同形）。
      // 第2引数に文脈オブジェクトを渡すと discuss.js が document 直付けの取得口へ切り替える。
      if (window.Discuss && window.Discuss.renderOpening) {
        const target = openingEl;
        window.Discuss.renderOpening(target, {
          documentId: docId,
          onAsk: function (text, anchor) { sendDiscussMessage(text, anchor); },
          onSeed: function (text) { postSeedPrompt(text); },
        }).then(function () {
          if (target.querySelector(".discuss-opening")) return;
          // fail-closed: 開幕素材が無ければ事実文だけを残す（作り話で埋めない）。
          target.innerHTML = '<div class="corpus-sea-empty">' +
            'この論文の開幕素材はまだ用意されていません。そのまま議論を始められます。</div>';
        });
      } else {
        openingEl.innerHTML = "";
      }
    }
    const hist = await getJson(docPath("/discuss/history"));
    if (state.discuss.documentId !== docId) return; // 遅延応答ガード
    state.discuss.messages = (hist && Array.isArray(hist.history)) ? hist.history : [];
    state.discuss.historyLoaded = true;
    renderChat();
    const input = el("corpus-sea-input");
    if (input) input.focus();
  }

  // 開幕の「議論のきっかけ」（立場を求める問い）は LLM を呼ばず、アシスタントの問いとして
  // 会話欄に置いて学習者の応答を待つ（app.js の discussPostSeedPrompt と同型）。
  function postSeedPrompt(text) {
    if (!text || state.discuss.sending) return;
    const msgs = state.discuss.messages;
    const last = msgs.length ? msgs[msgs.length - 1] : null;
    if (last && last.role === "assistant" && last.discuss_prompt) msgs.pop();
    msgs.push({ role: "assistant", content: text, id: genMsgId(), discuss_prompt: true });
    renderChat();
    const input = el("corpus-sea-input");
    if (input) input.focus();
  }

  function genMsgId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "m-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  }

  function groundingBadge(g) {
    const m = GROUNDING_META[g];
    if (!m) return "";
    return '<span class="grounding-badge ' + m.cls + '">' + m.icon + " " + esc(m.label) + "</span>";
  }

  function tierBadge(tier) {
    const m = TIER_META[tier] || TIER_META.out_of_source;
    return '<span class="tier-badge ' + m.cls + '">' + esc(m.label) + "</span>";
  }

  // 学習者自身の発話は素通し（改行のみ <br>）。
  function bodyHtml(text) {
    return esc(text).replace(/\n/g, "<br>");
  }

  // アシスタントの応答は、学習チャットと同じレンダラ（app.js の window.LearnRender =
  // renderAiContent。数式・強調・見出し・問い返しの段落）を通す（IK-1255。ここで別の
  // 描き方を持つと、生の LaTeX / Markdown が残る）。出典チップ・分岐チップはコースの
  // 会話欄の配線なので渡さない（surface="document"・sources は持たせない）。
  // レンダラが無い（読み込み失敗）ときだけ素通しに縮退する。
  function answerHtml(msg) {
    const R = window.LearnRender;
    if (R && typeof R.renderAiContent === "function") {
      try {
        return R.renderAiContent(msg.content || "", {
          surface: "document",
          shape: msg.shape || null,
          discuss_prompt: !!msg.discuss_prompt,
        });
      } catch (e) {
        /* 素通しへ縮退 */
      }
    }
    return bodyHtml(msg.content);
  }

  function renderChat() {
    const box = el("corpus-sea-chat");
    if (!box) return;
    let html = "";
    if (!state.discuss.messages.length && !state.discuss.sending) {
      html += '<div class="corpus-sea-chat-hint">この論文について、あなたの読みを書いてください。' +
        '回答の根拠（教材由来か、AIの一般知識か）は各回答に表示されます。</div>';
    }
    state.discuss.messages.forEach(function (msg) {
      const idAttr = msg.id ? ' id="corpus-msg-' + esc(msg.id) + '"' : "";
      if (msg.role === "user") {
        // 会話バブルはコース版と同じクラス（.mg.usr / .mg.ai）を使い、見た目を揃える。
        html += '<div class="mg usr"' + idAttr + ">" + bodyHtml(msg.content) +
          '<span class="corpus-sea-msg-ops">' +
          '<button type="button" class="corpus-sea-msg-op" data-corpus-edit="' + esc(msg.id || "") + '" title="書き直す">✏️</button>' +
          '<button type="button" class="corpus-sea-msg-op" data-corpus-del="' + esc(msg.id || "") + '" title="ここから削除">🗑</button>' +
          "</span></div>";
        return;
      }
      const seedCls = msg.discuss_prompt ? " discuss-prompt" : "";
      html += '<div class="mg ai' + seedCls + '"' + idAttr + ">" + answerHtml(msg);
      if (msg.discuss_prompt) {
        html += '<div class="discuss-prompt-hint">この問いに、あなたの考えを書いてください。</div>';
      }
      if (msg.content_grounding || msg.overall_tier) {
        html += '<div class="answer-tier-bar">';
        if (msg.content_grounding) html += groundingBadge(msg.content_grounding);
        if (msg.overall_tier) {
          html += '<span class="answer-tier-label">この回答の根拠の格</span>' + tierBadge(msg.overall_tier);
        }
        html += "</div>";
      }
      html += "</div>";
    });
    if (state.discuss.sending) {
      html += '<div class="mg ai"><div class="typing"><span></span><span></span><span></span></div></div>';
    }
    box.innerHTML = html;
    box.querySelectorAll("[data-corpus-edit]").forEach(function (b) {
      b.addEventListener("click", function () { startEdit(this.getAttribute("data-corpus-edit")); });
    });
    box.querySelectorAll("[data-corpus-del]").forEach(function (b) {
      b.addEventListener("click", function () { deleteFrom(this.getAttribute("data-corpus-del")); });
    });
    box.scrollTop = box.scrollHeight;
  }

  function findMessageIndex(msgId) {
    for (let i = 0; i < state.discuss.messages.length; i++) {
      if (state.discuss.messages[i].id === msgId) return i;
    }
    return -1;
  }

  // 書き直し: 本文を入力欄へ戻し、送信でその往復以降を差し替える（コース版と同じ
  // truncate セマンティクス。実体はサーバの replace_message_id）。
  function startEdit(msgId) {
    if (!msgId || state.discuss.sending) return;
    const idx = findMessageIndex(msgId);
    if (idx === -1) return;
    const input = el("corpus-sea-input");
    if (input) {
      input.value = state.discuss.messages[idx].content || "";
      input.focus();
    }
    state.discuss.editingMessageId = msgId;
  }

  async function deleteFrom(msgId) {
    if (!msgId || state.discuss.sending) return;
    if (!confirm("このメッセージ以降のやりとりを削除します。よろしいですか？")) return;
    try {
      const res = await apiFetch(docPath("/discuss/messages/" + encodeURIComponent(msgId)), {
        method: "DELETE",
      });
      if (!res.ok) return;
      let deleted = null;
      try { deleted = await res.json(); } catch (_) { deleted = null; }
      const idx = findMessageIndex(msgId);
      if (idx !== -1) state.discuss.messages = state.discuss.messages.slice(0, idx);
      if (state.discuss.editingMessageId === msgId) state.discuss.editingMessageId = "";
      renderChat();
      // 第 23 波 F2: 取り消しの事実文（文言はサーバ）を会話の末尾に1行添える。
      const area = el("corpus-sea-chat");
      if (area && deleted && typeof deleted.fact === "string") {
        const note = document.createElement("div");
        note.className = "corpus-sea-withdrawn-fact";
        note.style.cssText = "font-size:12px;color:var(--color-text-tertiary,#94a3b8);margin:6px 12px";
        note.textContent = deleted.fact;
        area.appendChild(note);
      }
    } catch (e) {
      /* 失敗時は表示を変えない */
    }
  }

  function submitDiscussInput() {
    const input = el("corpus-sea-input");
    if (!input) return;
    const text = (input.value || "").trim();
    if (!text) return;
    input.value = "";
    sendDiscussMessage(text);
  }

  // anchor（任意）は開幕画面の式チップから押したときの明示アンカー
  // （element_id / element_type / element_label）。問いが押した式に結びつく（IK-1257）。
  async function sendDiscussMessage(text, anchor) {
    if (!text || state.discuss.sending || !state.discuss.documentId) return;
    const replaceId = state.discuss.editingMessageId || "";
    state.discuss.editingMessageId = "";
    if (replaceId) {
      const ri = findMessageIndex(replaceId);
      if (ri !== -1) state.discuss.messages = state.discuss.messages.slice(0, ri);
    }
    const userMsgId = genMsgId();
    state.discuss.messages.push({ role: "user", content: text, id: userMsgId });
    state.discuss.sending = true;
    renderChat();
    const docId = state.discuss.documentId;
    const body = {
      message: text,
      message_id: userMsgId,
      history: state.discuss.messages.slice(0, -1),
      discuss_scope: state.discuss.scope || "course_sources",
    };
    if (replaceId) body.replace_message_id = replaceId;
    if (anchor && anchor.element_id) {
      body.element_id = anchor.element_id;
      body.element_type = anchor.element_type || "concept";
      body.element_label = anchor.element_label || anchor.element_id;
    }
    try {
      const res = await apiFetch(docPath("/discuss/chat"), {
        method: "POST", body: JSON.stringify(body),
      });
      if (state.discuss.documentId !== docId) return; // 別の論文へ移動済み
      if (res.ok) {
        const data = await res.json();
        state.discuss.messages.push({
          role: "assistant",
          content: data.answer,
          id: genMsgId(),
          overall_tier: data.overall_tier || null,
          content_grounding: data.content_grounding || null,
          shape: data.shape || null,
        });
      } else {
        state.discuss.messages.push({
          role: "assistant", id: genMsgId(),
          content: "この論文との議論をいま開けませんでした。もう一度お試しください。",
        });
      }
    } catch (e) {
      state.discuss.messages.push({
        role: "assistant", id: genMsgId(), content: "サーバーに接続できません。",
      });
    }
    state.discuss.sending = false;
    renderChat();
  }

  // -------------------------------------------------------------------
  // 公開 API
  // -------------------------------------------------------------------

  function init(deps) {
    state.deps = deps || {};
  }

  function open() {
    if (!token()) return; // fail-closed: 未ログインでは開かない
    ensureOverlay();
    state.lastFocus = document.activeElement;
    setView("map");
    state.overlayEl.hidden = false;
    if (!state.domainsLoaded) {
      loadDomains();
    } else {
      renderDomains();
    }
  }

  // 紹介の枠（docs/features/reading_path_design.md §6）: 読む順の項目から、その論文との
  // 議論（document 直付け discuss）を開く。prefill は入力欄に入れるだけで送信しない（送信は本人）。
  // 閲覧できるかの判定はサーバ（discuss の can_view）のまま — ここでは広げない。
  async function openDocument(documentId, title, prefill, opts) {
    if (!token() || !documentId) return; // fail-closed: 未ログインでは開かない
    // 開いた元の面（紹介された読む順）へ、閉じたときに 1 回だけ戻る（IK-1441）。
    state.onCloseOnce = opts && typeof opts.onClose === "function" ? opts.onClose : null;
    ensureOverlay();
    state.lastFocus = document.activeElement;
    state.overlayEl.hidden = false;
    await openDiscuss(documentId, title || "");
    if (prefill) {
      const input = el("corpus-sea-input");
      if (input) {
        input.value = String(prefill);
        input.focus();
      }
    }
  }

  function close() {
    if (!state.overlayEl) return;
    if (state.view === "discuss") leaveDiscussView();
    state.overlayEl.hidden = true;
    if (state.lastFocus && typeof state.lastFocus.focus === "function") state.lastFocus.focus();
    const back = state.onCloseOnce;
    state.onCloseOnce = null;
    if (typeof back === "function") back();
  }

  function invalidate() {
    if (state.view === "discuss") leaveDiscussView();
    state.domainsLoaded = false;
    state.domains = [];
    state.domainKey = "";
    state.landscape = null;
    state.skeleton = null;
    state.documents = [];
    state.selectedDocumentId = "";
    state.anchorFilter = null;
    state.loadFailed = { skeleton: false, documents: false };
    state.interest = {};
    state.interestFact = {};
    state.discuss = {
      documentId: "", title: "", scope: "course_sources",
      messages: [], sending: false, editingMessageId: "", historyLoaded: false,
    };
    if (state.overlayEl) state.overlayEl.hidden = true;
  }

  window.CorpusSea = {
    init: init,
    open: open,
    openDocument: openDocument,
    close: close,
    invalidate: invalidate,
  };
})();
