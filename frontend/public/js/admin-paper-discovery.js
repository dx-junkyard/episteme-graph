/**
 * 論文ディスカバリー（arXiv 分野購読）— 教材管理タブの「arXivから探す」モーダル。
 *
 * 正本: docs/features/paper_discovery_design.md（不変条項 PD1〜PD8）。
 *
 *   PD1 発見は自動・取り込みは教員の明示承認のみ（選択 → 確認 → 実行の3段を崩さない）
 *   PD2 取得・解析は既存経路へ完全合流（受理後は handleUploadAccepted へ渡すだけ）
 *   PD3 検索語彙は分野語彙から供給し、出所を明示する（チップのツールチップ）。
 *       外したチップは削除ではなく enabled:false で保持する（打ち消し表示）
 *   PD4 数値スコアを見せない（類似度・一致度の生値を描画しない）
 *   PD5 候補は保存せず読み時導出（このモジュールも候補をキャッシュ・永続化しない）
 *   PD6 閉世界の正直さ（検索条件と closed_world_note を一覧の上に常時出す）
 *   PD8 押し付けない（自動表示・ポーリングをしない。開いたときだけ fetch する）
 *
 * ES5 で書く（開発ルール5。admin.js / admin-release-review.js と同じ流儀）。
 * DI は init(deps)。deps = { apiFetch, escHtml, onUploadAccepted, loadDomainOptions }。
 */
(function () {
  "use strict";

  var deps = null;

  // PD3: 供給元の日本語ラベル（チップの title 属性に出す）。
  // 正本は core/label_vocab.py の KEYPHRASE_SOURCE_LABELS（逐語ミラー）。
  var SOURCE_LABELS = {
    skeleton: "分野の地図の概念から",
    cartridge: "カートリッジ語彙から",
    component: "承認済み理論部品から",
    alias: "教員が確定した別名から",
    concept: "主張の概念から",
    title: "題名から",
    thesis: "論文の中心命題・要旨から",
    manual: "手動"
  };

  // ── 取得する形式（TeX ソース / PDF）──────────────────────────────────
  // 論文レーダー（admin-paper-radar.js）と同型。arXiv の論文ページ「Access Paper」の
  // 選択肢に対応し、既定は TeX ソース（数式・節構造が原稿のまま読める）。
  // 語彙の正本はサーバ（core/paper_discovery/schema.py の SOURCE_FORMATS）で、
  // ここはその値をそのまま送る担体（クライアントで形式を判定・変換しない）。
  var FORMAT_OPTIONS = [
    { value: "tex", label: "TeX ソース" },
    { value: "pdf", label: "PDF" }
  ];
  var DEFAULT_SOURCE_FORMAT = "tex";
  // PD6: 選んだ形式が必ず得られるとは限らない事実を、選ぶ前に言っておく。
  var FORMAT_NOTICE =
    "TeX ソースが公開されていない論文や、TeX ソースとして読めない論文では、PDF を取り込みます。";
  // 生成する言語はキュー登録（6件以上）には載らない事実を、選ぶ前に言っておく。
  var LANGUAGE_NOTICE = "キュー登録（6件以上）の取り込みには適用されません。";
  var GENERATION_LANGUAGES = { ja: true, en: true };

  function selectedLanguage() {
    var node = el("pd-language-select");
    var value = node ? String(node.value || "") : "";
    return GENERATION_LANGUAGES[value] ? value : "";
  }

  // PD1: 取り込み前に必ず出す事実文（何が起きるかを省略しない）。
  var INGEST_NOTICE_TAIL =
    "件の論文を取得し、解析パイプラインを実行します。解析には LLM を使用します。" +
    "解析結果は候補として保存され、公開するまで学習者には表示されません。";
  // UF1 継承: 許可ドメイン未設定は fail-closed の表示（強制はサーバ側）。
  var DOMAIN_BLOCKED_NOTICE =
    "取得先ドメインが許可されていません。システム管理者が「AIモデル」タブで設定できます。";
  var DOMAIN_UNKNOWN_NOTICE =
    "許可ドメインを確認できませんでした。取り込みはサーバ側で拒否される場合があります。";
  // ── arXiv 側のアクセス制限（HTTP 429）────────────────────────────────
  // 論文レーダー（admin-paper-radar.js）と同型。見出しだけがフロントの静的文で、
  // 理由の本文はサーバの事実文（closed_world_note / detail）をそのまま描く。
  // 数字・待ち時間・カウントダウンを出さない。自動再試行もしない（PD8）。
  var ARXIV_BLOCKED_HEAD = "arXiv からのアクセス制限中";
  var ARXIV_UNREACHABLE_HEAD = "arXiv に問い合わせできませんでした";
  var ARXIV_BLOCKED_SEARCH_HINT = "制限中は arXiv へ問い合わせません。";

  // PD6: 空一覧を「この分野に論文が無い」と読ませない。
  var EMPTY_RESULT_NOTICE =
    "この検索条件では候補が見つかりませんでした。条件を変えると別の論文が見つかることがあります。";
  var SOURCE_URL_NOTICE =
    "「取り込み済み」はURL経由で取り込まれた論文のみ判定できます。";
  var KEYPHRASE_NEW_NOTICE_TAIL =
    "件の新しいキーフレーズ候補が分野語彙から供給されました（外れた状態です。使うにはクリックしてください）。";

  // ── Phase 2（バッチ取り込み + 事前見積り）─────────────────────────────
  // 少数（5件以下）は従来どおり同期取り込み、6件以上はサーバのキューへ登録する。
  // 経路が違えば起きることも違うので、確認画面の事実文も切り替える（PD1）。
  var SYNC_INGEST_MAX = 5;
  var BATCH_INGEST_MAX = 50;
  var BATCH_NOTICE_TAIL =
    "件をキューに登録します。サーバが順に取得・解析します（1件ずつ・間隔をあけて実行）。" +
    "進捗はこのモーダルの取り込みキュー欄と教材一覧で確認できます。解析には LLM を使用します。" +
    "解析結果は候補として保存され、公開するまで学習者には表示されません。";
  // 上限はサーバ側でも 422 で強制される。ここでの検査は先回りの案内にすぎない。
  var BATCH_LIMIT_NOTICE_HEAD = "一度にキューへ登録できるのは ";
  var BATCH_LIMIT_NOTICE_TAIL = " 件までです。選択を減らしてください。";
  // 取り込みキューの状態語彙（サーバの status をそのまま日本語ラベルにするだけ）。
  var QUEUE_STATUS_LABELS = {
    queued: "待機中",
    fetching: "取得中",
    accepted: "受理済み",
    failed: "失敗"
  };
  var QUEUE_EMPTY_NOTICE = "キューに項目はありません。";
  var QUEUE_LOAD_ERROR = "取り込みキューを読み込めませんでした。";
  var BATCH_QUEUED_NOTICE_TAIL =
    "件をキューに登録しました。進捗は下の「取り込みキュー」で確認できます。";
  var ESTIMATE_LINE_HEAD = "1論文あたりの解析トークンの目安: ";

  // ── Phase 3（関連度順の並べ替え + 引用グラフからの候補）─────────────────
  // 並び順は検索リクエストのパラメータであって表示の後処理ではない。
  // クライアントで候補を並べ替えない（サーバが返した順をそのまま描く）。
  var ORDER_LABELS = { date: "新着順", relevance: "関連度順" };
  // PD6: 関連度順を頼んだのに使えなかったときは黙って新着順に落とさず事実を書く。
  // サーバが note を返せばそれをそのまま出し、この文は取れなかったときの縮退。
  var RANKING_UNAVAILABLE_NOTICE =
    "関連度順の並べ替えは利用できませんでした。新着順のまま表示しています。";
  // 引用グラフ供給はサーバ設定のオプトイン。UI の無効化は補助（強制はサーバ側）。
  var CITATION_DISABLED_NOTICE =
    "引用グラフによる候補供給は有効化されていません（サーバ設定）。";
  var CITATION_UNKNOWN_NOTICE =
    "引用グラフによる候補供給の利用可否を確認できませんでした。";
  var CITATION_UNAVAILABLE_FALLBACK =
    "引用グラフからの候補を取得できませんでした。";
  // コーパス回遊層 Phase D（docs/features/corpus_roaming_design.md §7）:
  // 地図の端で学習者が「この先を知りたい」を押した記録の k-匿名集約。
  // CR6: 表示は分野・領域・輪ごとの人数レンジだけ（個人・時系列・順位を出さない。
  // 閾値とレンジはサーバの core/privacy.py が正本で、ここでは受け取った
  // range_label をそのまま描く）。CR10: この表示は購読条件・取り込み・地図を
  // 何も自動変更しない（教員が読んで判断するための需要の提示）。
  var INTEREST_HEAD = "学習者の関心: ";
  var INTEREST_RING_LABELS = { fringe: "地図の縁", outer: "地図の外" };
  var INTEREST_NOTE =
    "学習者が地図の端で「この先を知りたい」を押した記録の集計です。人数の範囲だけを表示し、" +
    "個人・時期・順位は表示しません。この表示は購読条件・取り込み・分野の地図を自動で変えません。";

  // PD6: どこから導出した一覧なのかを常時明示する（通常検索と混ぜない）。
  var CITATION_MODE_LABEL = "候補の出所: 引用グラフ";
  var CITATION_SEEDS_HEAD = "シード: ";
  var CITATION_DERIVED_HEAD = "引用元: ";
  // VA層（着地予測）: 取り込む前の目安であって、確定した配置ではない。
  var LANDING_HEAD = "地図上の近い領域: ";
  var CITATION_EMPTY_NOTICE =
    "引用グラフからは候補が見つかりませんでした。取り込み済みの論文が増えると候補が変わることがあります。";

  // ── コーパスを補う論文（docs/features/corpus_complement_design.md, CC1〜CC8）──
  // 「近い論文」ではなく「読むと知見が足される論文」。補完の根拠はコーパスの構造
  // （地図の薄い領域 / 検証記録の無い前提 / 取り込み済み論文の参照リスト）だけで、
  // 学習者の痕跡は入力に混ぜない（CC1）。判定はサーバが決定論的に行う（LLM 0回）。
  // このモジュールは**サーバが付けたキーの有無をそのまま描く**だけで、閾値判定・
  // 並べ替え・件数の表示をしない（CC4 / CC6）。
  var COMPLEMENT_ORDER_NOTE = "並び順: 補完の根拠がある候補を先に（関連度順）";
  var COMPLEMENT_SKELETON_HEAD = "地図の版: ";
  // CC6: 補完の判定は推定であり、その出所を剥がさない（常時表示のタグ）。
  var COMPLEMENT_ESTIMATE_TAG = "〈推定〉";
  var COMPLEMENT_FILLS_HEAD = "地図の薄い領域に着地: ";
  var COMPLEMENT_SKIES_HEAD = "検証記録の無い前提に近い: ";
  var COMPLEMENT_UNAVAILABLE_FALLBACK = "補完の判定は行われませんでした。";
  var COMPLEMENT_SEARCH_PROGRESS = "コーパスを補う候補を探しています...";
  var COMPLEMENT_ERROR_FALLBACK = "コーパスを補う候補を取得できませんでした。";
  var FOUNDATION_MODE_LABEL = "候補の出所: 取り込み済み論文の参照リスト";
  var FOUNDATION_SEEDS_HEAD = "参照を読んだ論文: ";
  var FOUNDATION_PENDING_NOTICE =
    "まだ参照リストを読んでいない取り込み済み論文があります。もう一度押すと続きを読みます。";
  var FOUNDATION_SEARCH_PROGRESS = "取り込み済み論文の参照リストを読んでいます...";
  var FOUNDATION_UNAVAILABLE_FALLBACK = "基盤論文の候補を取得できませんでした。";
  var FOUNDATION_EMPTY_NOTICE =
    "取り込み済みの複数の論文が共通に引用している未取り込みの論文は、読めた範囲では見つかりませんでした。";

  var state = {
    open: false,
    domainKey: "",
    subscriptions: [],
    categories: [],
    keyphrases: [],
    authors: [],
    candidates: [],
    query: "",
    closedWorldNote: "",
    total: null,
    // 網の広さの段階の事実文（サーバの total_note — paper_radar_design.md §28）。
    totalNote: "",
    searched: false,
    selected: {},
    showDismissed: false,
    searching: false,
    saving: false,
    // arXiv 側がこの環境からの問い合わせを制限しているか（サーバの arxiv_blocked）。
    // 解除はサーバが明示的に false を返したときだけ（減る方向の上書きをしない）。
    arxivBlocked: false,
    arxivBlockedNote: "",
    arxivBlockedKind: "",
    // 取得する形式（tex / pdf）。既定は TeX ソース。モーダルを開くたびに既定へ戻す
    // （前回の選択をサーバにもブラウザにも保存しない — 候補と同じ「保存しない」規律）。
    sourceFormat: DEFAULT_SOURCE_FORMAT,
    ingesting: false,
    domainAllowed: null,
    // Phase 2: 取り込みキューは手動更新のみ（PD8。ポーリングしない）。
    queue: [],
    queueLoading: false,
    queueError: "",
    // 事前見積りはモーダルを開いている間 1 回だけ取得してキャッシュする。
    estimate: null,
    estimateRequested: false,
    // Phase 3: 並び順は検索リクエスト時のみ効く（order = 教員の選択、
    // appliedOrder = サーバが実際に適用した並び順）。
    order: "date",
    appliedOrder: "date",
    ranking: null,
    // 一覧の出所（"search" = 通常検索 / "citation" = 引用グラフ /
    // "complement" = コーパスを補う候補 / "foundation" = 基盤論文）。混ぜない。
    mode: "search",
    citationEnabled: null,
    citationNote: "",
    citationSeeds: [],
    citationSearching: false,
    // コーパスを補う論文（CC8: レンズ単位の縮退はサーバの事実文をそのまま出す）。
    complement: null,
    complementSearching: false,
    foundationSeeds: [],
    foundationNote: "",
    foundationPending: false,
    foundationSearching: false,
    // Phase D（コーパス回遊）: 学習者の関心（k-匿名レンジの行のみ）。
    // 取得はモーダルを開いたときと分野を選んだときの各1回だけ（ポーリングしない）。
    interest: []
  };

  // ── 小道具 ────────────────────────────────────────────────────────────
  function esc(text) {
    if (deps && deps.escHtml) return deps.escHtml(text == null ? "" : text);
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function api(path, options) {
    if (deps && deps.apiFetch) return deps.apiFetch(path, options);
    return Promise.reject(new Error("apiFetch is not injected"));
  }

  function el(id) {
    return document.getElementById(id);
  }

  // サーバの detail（事実文）をそのまま見せる。取れないときだけ既定文へ縮退する。
  function detailText(err, fallback) {
    if (!err) return fallback;
    var detail = err.detail;
    if (typeof detail === "string" && detail) return detail;
    if (detail && detail.length && typeof detail[0] === "object" && detail[0].msg) {
      return String(detail[0].msg);
    }
    if (err.message && err.message !== "Unauthorized") return String(err.message);
    return fallback;
  }

  function rejectWithBody(res) {
    return res
      .json()
      .catch(function () {
        return {};
      })
      .then(function (body) {
        var payload = body && typeof body === "object" ? body : {};
        // arXiv へ届かなかった回（502）を 4xx と区別するために状態コードだけ添える。
        // 文言の判定には使わない（日本語の detail を照合しない）。
        payload.http_status = res.status;
        throw payload;
      });
  }

  function setNotice(message, isError) {
    var node = el("pd-notice");
    if (!node) return;
    node.textContent = message || "";
    node.style.color = isError
      ? "var(--color-text-danger, #e53935)"
      : "var(--color-text-secondary)";
  }

  function indexOfText(list, text) {
    for (var i = 0; i < list.length; i++) {
      var entry = list[i];
      var value = typeof entry === "string" ? entry : entry && entry.text;
      if (value === text) return i;
    }
    return -1;
  }

  function enabledKeyphrases() {
    var out = [];
    for (var i = 0; i < state.keyphrases.length; i++) {
      if (state.keyphrases[i] && state.keyphrases[i].enabled) {
        out.push(state.keyphrases[i].text);
      }
    }
    return out;
  }

  // 既存アップロード欄と同じ入力から解析オプションを引き継ぐ（第2の設定 UI を作らない）。
  // ── 解析の分野（cartridge_id）────────────────────────────────────────
  // 取り込んだ論文の解析に使う分野。意味は教材アップロードの「分野」行と同一
  // （「指定しない」= 分野固有の語彙・検証を注入しない分野中立の解析）。
  // 選択肢は admin.js の loadDomainOptions()（教材アップロードと同じ合成の1本）を
  // DI で受け取り、廃止済み（retired）の分野は出さない。値はそのまま送り、語彙外は
  // サーバが 422 で拒否する（フロントの絞り込みを信頼しない）。
  // 既定は選んでいる購読の分野（domain_key が選択肢に実在するときだけ）。
  var INGEST_DOMAIN_NOTICE =
    "「指定しない」は、分野固有の語彙・検証を使わずに解析します。";

  function ingestDomainRowHtml() {
    return (
      '<div id="pd-ingest-domain-row" data-ui-anchor="materials.arxiv-discovery-ingest-domain" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:6px">' +
        '<label for="pd-ingest-domain-select" style="font-size:12px;color:var(--color-text-secondary)">解析の分野</label>' +
        '<select id="pd-ingest-domain-select" style="font-size:12px">' +
          '<option value="" selected>指定しない</option>' +
        "</select>" +
        '<span style="font-size:11.5px;color:var(--color-text-tertiary)">' +
          esc(INGEST_DOMAIN_NOTICE) +
        "</span>" +
      "</div>"
    );
  }

  // 選択肢を読み込み、preferredKey が選択肢に実在すればそれを既定にする
  // （無ければ「指定しない」のまま）。取得失敗時は「指定しない」だけを残す。
  function loadIngestDomainOptions(preferredKey) {
    state.ingestDomainKeys = {};
    state.ingestDomainPreferred = preferredKey || "";
    if (!deps || !deps.loadDomainOptions) return;
    deps.loadDomainOptions()
      .then(function (opts) {
        var node = el("pd-ingest-domain-select");
        if (!node || !state.open) return;
        var keys = (opts && opts.keys) || [];
        var names = (opts && opts.names) || {};
        var lifecycles = (opts && opts.lifecycles) || {};
        for (var i = 0; i < keys.length; i++) {
          var key = keys[i];
          if (!key || lifecycles[key] === "retired") continue;
          var option = document.createElement("option");
          option.value = key;
          option.textContent = names[key] ? names[key] + " (" + key + ")" : key;
          node.appendChild(option);
          state.ingestDomainKeys[key] = true;
        }
        applyIngestDomainDefault(state.ingestDomainPreferred);
      })
      .catch(function () { /* 選択肢が読めなければ「指定しない」のまま */ });
  }

  function applyIngestDomainDefault(preferredKey) {
    state.ingestDomainPreferred = preferredKey || "";
    var node = el("pd-ingest-domain-select");
    if (!node) return;
    var keys = state.ingestDomainKeys || {};
    node.value = preferredKey && keys[preferredKey] ? preferredKey : "";
  }

  // 送る値（「指定しない」は ""）。
  function selectedIngestDomain() {
    var node = el("pd-ingest-domain-select");
    return node ? String(node.value || "") : "";
  }

  function uploadOptions() {
    var checkbox = el("upload-analyze-images");
    var analyzeImages = !!(checkbox && checkbox.checked);
    var payload = { analyze_images: analyzeImages };
    if (window.AdminLlmModels && window.AdminLlmModels.getUploadModels) {
      var models = window.AdminLlmModels.getUploadModels(analyzeImages);
      if (models) payload.models = models;
    }
    return payload;
  }

  // ── モーダルの骨組み ──────────────────────────────────────────────────
  function close() {
    var overlay = el("paper-discovery-modal");
    if (overlay) overlay.remove();
    state.open = false;
  }

  function formatRadiosHtml() {
    var html = "";
    for (var i = 0; i < FORMAT_OPTIONS.length; i++) {
      var option = FORMAT_OPTIONS[i];
      html +=
        '<label style="font-size:12px;color:var(--color-text-primary);display:inline-flex;align-items:center;gap:4px">' +
        '<input type="radio" name="pd-format-choice" class="pd-format-choice" value="' +
        esc(option.value) +
        '"' +
        (option.value === state.sourceFormat ? " checked" : "") +
        ">" +
        esc(option.label) +
        "</label>";
    }
    return html;
  }

  function modalHtml() {
    return (
      // overflow-y:auto は固定区画の合計が 88vh を超える低い画面でのフォールバック
      // （通常は #pd-results の内部スクロールだけが効く）。
      '<div style="background:var(--color-background-primary);border:1px solid var(--color-border);border-radius:8px;padding:22px;min-width:640px;max-width:840px;width:88vw;max-height:88vh;display:flex;flex-direction:column;overflow-y:auto">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">' +
          '<h3 style="margin:0;font-size:16px;color:var(--color-text-primary)">arXivから探す</h3>' +
          '<button type="button" id="pd-close" style="background:none;border:none;color:var(--color-text-secondary);cursor:pointer;font-size:18px;padding:4px">&times;</button>' +
        "</div>" +
        '<div id="pd-notice" style="font-size:12px;color:var(--color-text-secondary);margin-bottom:8px"></div>' +

        // ① 検索・購読パネル
        '<div style="border:1px solid var(--color-border-tertiary);border-radius:6px;padding:10px;margin-bottom:10px">' +
          // arXiv 側のアクセス制限は条件欄の先頭に出す（灰色の事実行に紛れさせない）。
          // 中身は renderArxivBlocked が描く。制限が無いときは領域ごと出さない。
          '<div id="pd-arxiv-blocked" style="display:none;border:1px solid var(--color-text-danger, #e24b4a);' +
            'background:rgba(226,75,74,0.08);border-radius:6px;padding:8px 10px;margin-bottom:8px"></div>' +
          '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">' +
            '<label for="pd-domain" style="font-size:12px;color:var(--color-text-secondary)">分野</label>' +
            '<input type="text" id="pd-domain" list="pd-domain-options" placeholder="astrophysics" ' +
              'style="padding:4px 7px;font-size:12.5px;border:1px solid var(--color-border);border-radius:4px;background:var(--color-background-primary);color:var(--color-text-primary);min-width:200px">' +
            '<datalist id="pd-domain-options"></datalist>' +
            '<span id="pd-domain-meta" style="font-size:11.5px;color:var(--color-text-tertiary)"></span>' +
          "</div>" +

          '<div style="margin-bottom:8px">' +
            '<div style="font-size:12px;color:var(--color-text-secondary);margin-bottom:3px">arXiv カテゴリ</div>' +
            '<div id="pd-categories" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:4px"></div>' +
            '<div style="display:flex;gap:6px">' +
              '<input type="text" id="pd-category-input" placeholder="astro-ph.CO" ' +
                'style="padding:3px 7px;font-size:12px;border:1px solid var(--color-border);border-radius:4px;background:var(--color-background-primary);color:var(--color-text-primary);min-width:170px">' +
              '<button type="button" id="pd-category-add" class="admin-action-btn" style="font-size:11.5px;padding:1px 8px">追加</button>' +
            "</div>" +
          "</div>" +

          '<div style="margin-bottom:8px">' +
            '<div style="font-size:12px;color:var(--color-text-secondary);margin-bottom:3px">キーフレーズ<span style="color:var(--color-text-tertiary);font-size:11px">（クリックで外す/戻す。外したものも条件として保持されます）</span></div>' +
            '<div id="pd-keyphrases" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:4px"></div>' +
            '<div id="pd-keyphrase-note" style="font-size:11.5px;color:var(--color-text-tertiary);margin-bottom:4px"></div>' +
            '<div style="display:flex;gap:6px">' +
              '<input type="text" id="pd-keyphrase-input" placeholder="キーフレーズを追加" ' +
                'style="padding:3px 7px;font-size:12px;border:1px solid var(--color-border);border-radius:4px;background:var(--color-background-primary);color:var(--color-text-primary);min-width:220px">' +
              '<button type="button" id="pd-keyphrase-add" class="admin-action-btn" style="font-size:11.5px;padding:1px 8px">追加</button>' +
            "</div>" +
          "</div>" +

          '<div style="margin-bottom:8px">' +
            '<div style="font-size:12px;color:var(--color-text-secondary);margin-bottom:3px">著者フォロー（任意）</div>' +
            '<div id="pd-authors" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:4px"></div>' +
            '<div style="display:flex;gap:6px">' +
              '<input type="text" id="pd-author-input" placeholder="著者名" ' +
                'style="padding:3px 7px;font-size:12px;border:1px solid var(--color-border);border-radius:4px;background:var(--color-background-primary);color:var(--color-text-primary);min-width:200px">' +
              '<button type="button" id="pd-author-add" class="admin-action-btn" style="font-size:11.5px;padding:1px 8px">追加</button>' +
            "</div>" +
          "</div>" +

          '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:6px">' +
            '<label for="pd-order" style="font-size:12px;color:var(--color-text-secondary)">並び順</label>' +
            '<select id="pd-order" data-ui-anchor="materials.arxiv-discovery-order" ' +
              'style="padding:3px 6px;font-size:12px;border:1px solid var(--color-border);border-radius:4px;background:var(--color-background-primary);color:var(--color-text-primary)">' +
              '<option value="date">' + esc(ORDER_LABELS.date) + "</option>" +
              '<option value="relevance">' + esc(ORDER_LABELS.relevance) + "</option>" +
            "</select>" +
            '<span style="font-size:11.5px;color:var(--color-text-tertiary)">並び順は次の検索から適用されます。</span>' +
          "</div>" +

          '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">' +
            '<button type="button" id="pd-search-btn" data-ui-anchor="materials.arxiv-discovery-search" class="admin-action-btn">この条件で検索</button>' +
            // コーパスを補う候補（CC7: 候補を並べるだけ。取り込みは既存の弁のまま）。
            '<button type="button" id="pd-complement-btn" data-ui-anchor="materials.arxiv-discovery-complement" class="admin-action-btn">コーパスを補う候補を探す</button>' +
            '<button type="button" id="pd-citation-btn" data-ui-anchor="materials.arxiv-discovery-citation-search" class="admin-action-btn" disabled>引用グラフから探す</button>' +
            // 基盤論文（レンズC）は引用グラフ供給と同じオプトインを共有する（強制はサーバ側）。
            '<button type="button" id="pd-foundation-btn" data-ui-anchor="materials.arxiv-discovery-foundation" class="admin-action-btn" disabled>基盤論文を探す</button>' +
            '<button type="button" id="pd-subscribe-btn" data-ui-anchor="materials.arxiv-discovery-subscribe" class="admin-action-btn">この条件を保存</button>' +
            '<span id="pd-subscribe-note" style="font-size:11.5px;color:var(--color-text-tertiary)"></span>' +
            '<span id="pd-search-hint" style="font-size:11.5px;color:var(--color-text-tertiary)"></span>' +
          "</div>" +
          '<div id="pd-citation-note" style="font-size:11.5px;color:var(--color-text-tertiary);margin-top:4px"></div>' +
        "</div>" +

        // ①-b 学習者の関心（コーパス回遊 Phase D）。行が無ければ区画ごと出さない
        // （k-匿名で表示できない状態を「関心なし」と読める形にしない — CR6）。
        '<div id="pd-frontier-interest" data-ui-anchor="materials.arxiv-discovery-interest" ' +
          'style="display:none;border:1px solid var(--color-border-tertiary);border-radius:6px;' +
          'padding:8px 10px;margin-bottom:10px"></div>' +

        // ② 候補一覧（PD6: 検索条件を常に上に出す）
        '<div id="pd-query-note" style="font-size:11.5px;color:var(--color-text-tertiary);padding-bottom:4px"></div>' +
        '<div id="pd-ranking-note" style="font-size:11.5px;color:var(--color-text-secondary);padding-bottom:4px"></div>' +
        // CC8: レンズが1つ成立しなくても検索は成立させ、縮退はレンズごとの事実文で言う。
        '<div id="pd-complement-note" style="font-size:11.5px;color:var(--color-text-secondary);border-bottom:1px solid var(--color-border-tertiary);padding-bottom:6px;margin-bottom:6px"></div>' +
        '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:6px">' +
          '<label style="font-size:11.5px;color:var(--color-text-secondary);display:flex;align-items:center;gap:4px">' +
            '<input type="checkbox" id="pd-show-dismissed">見送り済みを表示' +
          "</label>" +
          '<span style="font-size:11.5px;color:var(--color-text-tertiary)">' + esc(SOURCE_URL_NOTICE) + "</span>" +
        "</div>" +
        '<div id="pd-results" style="overflow-y:auto;flex:1;min-height:160px"></div>' +

        // ④ 取り込みキュー（Phase 2。開いたとき・登録直後・[更新] のときだけ読む）
        '<details id="pd-queue" data-ui-anchor="materials.arxiv-discovery-queue" style="margin-top:8px;border-top:1px solid var(--color-border-tertiary);padding-top:8px">' +
          '<summary style="font-size:12px;color:var(--color-text-secondary);cursor:pointer">取り込みキュー</summary>' +
          '<div style="display:flex;align-items:center;gap:8px;margin:6px 0">' +
            '<button type="button" id="pd-queue-refresh" data-ui-anchor="materials.arxiv-discovery-queue-refresh" class="admin-action-btn" style="font-size:11.5px;padding:1px 8px">更新</button>' +
            '<span style="font-size:11.5px;color:var(--color-text-tertiary)">自動では更新されません。</span>' +
          "</div>" +
          '<div id="pd-queue-list" style="max-height:180px;overflow-y:auto"></div>' +
        "</details>" +

        // ③ 取り込み確認
        '<div style="border-top:1px solid var(--color-border-tertiary);margin-top:10px;padding-top:10px">' +
          // 取得する形式は「選択した論文をどう取り込むか」なので取り込みの区画に置く。
          '<div id="pd-format" data-ui-anchor="materials.arxiv-discovery-format" style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin-bottom:6px">' +
            '<span style="font-size:12px;color:var(--color-text-secondary)">取得する形式</span>' +
            formatRadiosHtml() +
            '<span style="font-size:11.5px;color:var(--color-text-tertiary)">' +
              esc(FORMAT_NOTICE) +
            "</span>" +
          "</div>" +
          // 生成する言語（run options.language）。既定は「指定しない」。同期の取り込み（5件以下）
          // にだけ効く — キュー登録（6件以上）は言語を持たない（migration なしの非スコープ）。
          '<div id="pd-language-row" data-ui-anchor="materials.arxiv-discovery-language" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:6px">' +
            '<label for="pd-language-select" style="font-size:12px;color:var(--color-text-secondary)">生成する言語</label>' +
            '<select id="pd-language-select" style="font-size:12px">' +
              '<option value="" selected>指定しない</option>' +
              '<option value="ja">日本語</option>' +
              '<option value="en">英語</option>' +
            '</select>' +
            '<span style="font-size:11.5px;color:var(--color-text-tertiary)">' +
              esc(LANGUAGE_NOTICE) +
            "</span>" +
          "</div>" +
          // 解析の分野（cartridge_id）。同期・キュー登録の両方に効く（キュー行が運ぶ — migration 090）。
          ingestDomainRowHtml() +
          '<div id="pd-ingest-summary" style="font-size:12px;color:var(--color-text-secondary);margin-bottom:6px"></div>' +
          '<div id="pd-ingest-estimate" style="font-size:11.5px;color:var(--color-text-tertiary);margin-bottom:6px"></div>' +
          '<div id="pd-ingest-result" style="font-size:12px;color:var(--color-text-secondary);margin-bottom:6px"></div>' +
          '<div style="display:flex;justify-content:flex-end;gap:8px">' +
            '<button type="button" id="pd-cancel" class="admin-action-btn" style="background:var(--color-bg-tertiary);color:var(--color-text)">閉じる</button>' +
            '<button type="button" id="pd-ingest-btn" data-ui-anchor="materials.arxiv-discovery-ingest" class="admin-action-btn" disabled>選択した論文を取り込む</button>' +
          "</div>" +
        "</div>" +
      "</div>"
    );
  }

  function openModal() {
    if (!deps) return;
    close();
    state.open = true;
    state.candidates = [];
    state.selected = {};
    state.query = "";
    state.closedWorldNote = "";
    state.total = null;
    state.totalNote = "";
    state.searched = false;
    // 再オープン時は描き直したチェックボックス（未チェック）と状態を一致させる。
    state.showDismissed = false;
    state.searching = false;
    state.saving = false;
    state.arxivBlocked = false;
    state.arxivBlockedNote = "";
    state.arxivBlockedKind = "";
    state.sourceFormat = DEFAULT_SOURCE_FORMAT;
    state.ingesting = false;
    state.domainAllowed = null;
    state.queue = [];
    state.queueLoading = false;
    state.queueError = "";
    state.estimate = null;
    state.estimateRequested = false;
    // 再オープン時は描き直したセレクト（既定＝新着順）と状態を一致させる。
    state.order = "date";
    state.appliedOrder = "date";
    state.ranking = null;
    state.mode = "search";
    state.citationEnabled = null;
    state.citationNote = "";
    state.citationSeeds = [];
    state.citationSearching = false;
    state.complement = null;
    state.complementSearching = false;
    state.foundationSeeds = [];
    state.foundationNote = "";
    state.foundationPending = false;
    state.foundationSearching = false;
    state.interest = [];

    var overlay = document.createElement("div");
    overlay.id = "paper-discovery-modal";
    overlay.setAttribute("data-ui-anchor", "materials.arxiv-discovery-modal");
    overlay.style.cssText =
      "position:fixed;top:0;left:0;width:100%;height:100%;background:rgba(0,0,0,0.5);display:flex;align-items:center;justify-content:center;z-index:9999";
    overlay.innerHTML = modalHtml();
    document.body.appendChild(overlay);
    loadIngestDomainOptions(state.domainKey);

    overlay.addEventListener("click", function (event) {
      if (event.target === overlay) close();
    });
    el("pd-close").addEventListener("click", close);
    el("pd-cancel").addEventListener("click", close);
    el("pd-search-btn").addEventListener("click", runSearch);
    el("pd-complement-btn").addEventListener("click", runComplementSearch);
    el("pd-citation-btn").addEventListener("click", runCitationSearch);
    el("pd-foundation-btn").addEventListener("click", runFoundationSearch);
    el("pd-subscribe-btn").addEventListener("click", saveSubscription);
    // 並び順の変更だけでは検索しない（PD8: 押し付けない・自動 fetch しない）。
    el("pd-order").addEventListener("change", function () {
      state.order = this.value === "relevance" ? "relevance" : "date";
    });
    el("pd-ingest-btn").addEventListener("click", runIngest);
    bindFormatChoices();
    el("pd-category-add").addEventListener("click", addCategoryFromInput);
    el("pd-keyphrase-add").addEventListener("click", addKeyphraseFromInput);
    el("pd-author-add").addEventListener("click", addAuthorFromInput);
    bindEnter("pd-category-input", addCategoryFromInput);
    bindEnter("pd-keyphrase-input", addKeyphraseFromInput);
    bindEnter("pd-author-input", addAuthorFromInput);
    el("pd-domain").addEventListener("change", function () {
      selectDomain(this.value.trim());
    });
    el("pd-show-dismissed").addEventListener("change", function () {
      state.showDismissed = !!this.checked;
      renderCandidates();
    });
    el("pd-queue-refresh").addEventListener("click", function () {
      loadQueue();
    });

    renderChips();
    renderArxivBlocked();
    renderSearchHint();
    renderQueryNote();
    renderRankingNote();
    renderComplementNote();
    renderCitationControl();
    renderCandidates();
    renderIngestSummary();
    renderQueue();
    renderFrontierInterest();

    // PD8: 開いたときだけ取得する（ポーリング・自動更新をしない）。
    loadSubscriptions();
    loadDomainOptions();
    checkAllowedDomains();
    loadQueue();
    loadFrontierInterest();
  }

  function bindEnter(inputId, handler) {
    var input = el(inputId);
    if (!input) return;
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        handler();
      }
    });
  }

  // ── 購読条件のロード ──────────────────────────────────────────────────
  function loadSubscriptions() {
    api("/admin/discovery/subscriptions")
      .then(function (res) {
        return res.ok ? res.json() : { subscriptions: [] };
      })
      .then(function (data) {
        state.subscriptions = (data && data.subscriptions) || [];
        // Phase 3: 引用グラフ供給の可否はサーバが宣言する（キー欠落は無効扱い）。
        state.citationEnabled = !!(data && data.citation_source_enabled);
        renderCitationControl();
        fillDomainDatalist();
        if (!state.domainKey && state.subscriptions.length) {
          var input = el("pd-domain");
          if (input) input.value = state.subscriptions[0].domain_key || "";
          selectDomain(state.subscriptions[0].domain_key || "");
        }
      })
      .catch(function () {
        // 可否を確認できないままボタンを開けない（fail-closed の補助表示）。
        state.citationEnabled = null;
        renderCitationControl();
        setNotice("購読条件を読み込めませんでした。分野を入力して検索できます。");
      });
  }

  // 分野の候補は既存 API から供給する（自由入力は妨げない — fail-soft）。
  function loadDomainOptions() {
    api("/admin/cartridges")
      .then(function (res) {
        return res.ok ? res.json() : [];
      })
      .then(function (items) {
        var list = items || [];
        for (var i = 0; i < list.length; i++) {
          addDomainOption(list[i] && list[i].cartridge_id, list[i] && list[i].name);
        }
        return api("/admin/library/domains");
      })
      .then(function (res) {
        return res && res.ok ? res.json() : { domains: [] };
      })
      .then(function (data) {
        var domains = (data && data.domains) || [];
        for (var i = 0; i < domains.length; i++) {
          addDomainOption(domains[i] && domains[i].domain_key, null);
        }
      })
      .catch(function () {
        /* 候補提示の失敗は致命的ではない（自由入力で検索できる） */
      });
  }

  function fillDomainDatalist() {
    for (var i = 0; i < state.subscriptions.length; i++) {
      addDomainOption(state.subscriptions[i] && state.subscriptions[i].domain_key, null);
    }
  }

  function addDomainOption(key, label) {
    if (!key) return;
    var datalist = el("pd-domain-options");
    if (!datalist) return;
    var existing = datalist.querySelectorAll("option");
    for (var i = 0; i < existing.length; i++) {
      if (existing[i].value === key) return;
    }
    var option = document.createElement("option");
    option.value = key;
    if (label && label !== key) option.label = label + " (" + key + ")";
    datalist.appendChild(option);
  }

  function findSubscription(domainKey) {
    for (var i = 0; i < state.subscriptions.length; i++) {
      if (state.subscriptions[i] && state.subscriptions[i].domain_key === domainKey) {
        return state.subscriptions[i];
      }
    }
    return null;
  }

  function selectDomain(domainKey) {
    state.domainKey = domainKey || "";
    state.candidates = [];
    state.selected = {};
    state.query = "";
    state.closedWorldNote = "";
    state.total = null;
    state.totalNote = "";
    state.searched = false;
    state.mode = "search";
    state.ranking = null;
    state.appliedOrder = "date";
    state.citationNote = "";
    state.citationSeeds = [];
    setNotice("");

    // 取り込みの「解析の分野」の既定は選んだ購読の分野（選択肢に無ければ「指定しない」）。
    applyIngestDomainDefault(state.domainKey);

    var subscription = findSubscription(state.domainKey);
    state.categories = subscription ? (subscription.arxiv_categories || []).slice(0) : [];
    state.keyphrases = [];
    if (subscription) {
      var stored = subscription.keyphrases || [];
      for (var i = 0; i < stored.length; i++) {
        var entry = stored[i] || {};
        state.keyphrases.push({
          text: entry.text || "",
          source: entry.source || "manual",
          enabled: entry.enabled !== false
        });
      }
    }
    state.authors = subscription ? (subscription.followed_authors || []).slice(0) : [];

    var meta = el("pd-domain-meta");
    if (meta) {
      meta.textContent = subscription
        ? subscription.last_checked_at
          ? "前回の検索: " + String(subscription.last_checked_at)
          : "保存済みの購読条件を読み込みました。"
        : "この分野の購読条件はまだ保存されていません。";
    }

    renderChips();
    renderQueryNote();
    renderRankingNote();
    renderComplementNote();
    renderCitationControl();
    renderCandidates();
    renderIngestSummary();
    // 分野を変えたら前の分野の関心行は残さない（別分野の需要と混ぜない）。
    state.interest = [];
    renderFrontierInterest();
    loadFrontierInterest();
    if (state.domainKey) loadKeyphraseCandidates(!subscription);
  }

  // ── 学習者の関心（コーパス回遊 Phase D, §7）────────────────────────────
  // 取得はモーダルを開いたときと分野を選んだときだけ（自動更新・[更新] ボタンなし）。
  // 分野未選択のときは分野を絞らずに読む（全分野の行が並ぶ）。
  function loadFrontierInterest() {
    var key = state.domainKey || "";
    api("/admin/discovery/frontier-interest?domain_key=" + encodeURIComponent(key))
      .then(function (res) {
        return res.ok ? res.json() : { rows: [] };
      })
      .then(function (data) {
        // 遅延応答ガード: 待っている間に分野が変わっていたら捨てる。
        if ((state.domainKey || "") !== key) return;
        state.interest = (data && data.rows) || [];
        renderFrontierInterest();
      })
      .catch(function () {
        // 取れないときは区画ごと出さない（「関心なし」と読める表示を作らない）。
        if ((state.domainKey || "") !== key) return;
        state.interest = [];
        renderFrontierInterest();
      });
  }

  // 1行 = 「学習者の関心: {領域 or 分野} — {地図の縁 / 地図の外} — {レンジ}人」。
  // 数値・順位・時系列は描かない（レンジ文字列はサーバの range_label をそのまま使う）。
  function frontierInterestLine(row) {
    var parts = [];
    var where = (row && (row.region_id || row.domain_key)) || "";
    if (where) parts.push(where);
    var ring = (row && INTEREST_RING_LABELS[row.ring]) || "";
    if (ring) parts.push(ring);
    if (row && row.range_label) parts.push(row.range_label + "人");
    if (!parts.length) return "";
    return INTEREST_HEAD + parts.join(" — ");
  }

  function renderFrontierInterest() {
    var box = el("pd-frontier-interest");
    if (!box) return;
    var rows = state.interest || [];
    var html = "";
    for (var i = 0; i < rows.length; i++) {
      var line = frontierInterestLine(rows[i]);
      if (!line) continue;
      html += '<div style="font-size:12px;color:var(--color-text-secondary);margin-bottom:2px">' +
        esc(line) + "</div>";
    }
    if (!html) {
      // 行が無い（＝k-匿名で表示できる集計が無い）ときは区画ごと非表示。
      box.innerHTML = "";
      box.style.display = "none";
      return;
    }
    box.innerHTML = html +
      '<div style="font-size:11.5px;color:var(--color-text-tertiary);margin-top:4px">' +
      esc(INTEREST_NOTE) + "</div>";
    box.style.display = "";
  }

  // PD3: 分野語彙からの供給。既存の購読条件は書き換えず、新しい候補は
  // 「外れた状態」で足す（教員の操作なしに検索条件が広がらないようにする）。
  function loadKeyphraseCandidates(isNewSubscription) {
    var domainKey = state.domainKey;
    api(
      "/admin/discovery/subscriptions/" +
        encodeURIComponent(domainKey) +
        "/keyphrase-candidates"
    )
      .then(function (res) {
        return res.ok ? res.json() : { candidates: [] };
      })
      .then(function (data) {
        if (state.domainKey !== domainKey) return; // 分野を切り替え済みなら破棄
        var candidates = (data && data.candidates) || [];
        var added = 0;
        for (var i = 0; i < candidates.length; i++) {
          var candidate = candidates[i] || {};
          if (!candidate.text) continue;
          if (indexOfText(state.keyphrases, candidate.text) >= 0) continue;
          state.keyphrases.push({
            text: candidate.text,
            source: candidate.source || "manual",
            enabled: !!isNewSubscription
          });
          added++;
        }
        var note = el("pd-keyphrase-note");
        if (note) {
          if (added && !isNewSubscription) {
            note.textContent = String(added) + KEYPHRASE_NEW_NOTICE_TAIL;
          } else if (added) {
            note.textContent =
              "分野の語彙から " + String(added) + "件のキーフレーズを供給しました。";
          } else {
            note.textContent = "";
          }
          // 英語の検索語が未登録の地図の概念（候補に出していない）をサーバの事実文のまま添える（§27）。
          var missingNote = data && data.missing_english_note;
          if (missingNote) {
            note.textContent = (note.textContent ? note.textContent + " " : "") + String(missingNote);
          }
        }
        renderChips();
      })
      .catch(function () {
        /* 候補供給の失敗は致命的ではない（手動で足せる） */
      });
  }

  // ── チップ描画 ────────────────────────────────────────────────────────
  function chipStyle(enabled) {
    var base =
      "border:1px solid var(--color-border);border-radius:12px;padding:1px 9px;font-size:11.5px;cursor:pointer;background:var(--color-bg-tertiary);color:var(--color-text-primary)";
    if (enabled) return base;
    // PD3: 外したチップは消さず打ち消し表示で残す。
    return base + ";text-decoration:line-through;opacity:0.55";
  }

  function renderChips() {
    renderCategoryChips();
    renderKeyphraseChips();
    renderAuthorChips();
  }

  function renderCategoryChips() {
    var node = el("pd-categories");
    if (!node) return;
    if (!state.categories.length) {
      node.innerHTML =
        '<span style="font-size:11.5px;color:var(--color-text-tertiary)">カテゴリが未指定です。</span>';
      return;
    }
    var html = "";
    for (var i = 0; i < state.categories.length; i++) {
      html +=
        '<span style="' +
        chipStyle(true) +
        ';display:inline-flex;align-items:center;gap:5px;cursor:default">' +
        esc(state.categories[i]) +
        '<button type="button" class="pd-category-remove" data-value="' +
        esc(state.categories[i]) +
        '" style="background:none;border:none;color:var(--color-text-secondary);cursor:pointer;padding:0;font-size:12px">&times;</button>' +
        "</span>";
    }
    node.innerHTML = html;
    bindAll(node, ".pd-category-remove", function (button) {
      var index = indexOfText(state.categories, button.getAttribute("data-value"));
      if (index >= 0) state.categories.splice(index, 1);
      renderCategoryChips();
    });
  }

  function renderKeyphraseChips() {
    var node = el("pd-keyphrases");
    if (!node) return;
    if (!state.keyphrases.length) {
      node.innerHTML =
        '<span style="font-size:11.5px;color:var(--color-text-tertiary)">キーフレーズはまだありません。</span>';
      return;
    }
    var html = "";
    for (var i = 0; i < state.keyphrases.length; i++) {
      var entry = state.keyphrases[i] || {};
      var sourceLabel = SOURCE_LABELS[entry.source] || SOURCE_LABELS.manual;
      html +=
        '<button type="button" class="pd-keyphrase-chip" data-value="' +
        esc(entry.text) +
        '" title="' +
        esc(sourceLabel) +
        '" style="' +
        chipStyle(entry.enabled) +
        '">' +
        esc(entry.text) +
        "</button>";
    }
    node.innerHTML = html;
    bindAll(node, ".pd-keyphrase-chip", function (button) {
      var index = indexOfText(state.keyphrases, button.getAttribute("data-value"));
      if (index >= 0) {
        state.keyphrases[index].enabled = !state.keyphrases[index].enabled;
      }
      renderKeyphraseChips();
    });
  }

  function renderAuthorChips() {
    var node = el("pd-authors");
    if (!node) return;
    if (!state.authors.length) {
      node.innerHTML =
        '<span style="font-size:11.5px;color:var(--color-text-tertiary)">著者フォローは未設定です。</span>';
      return;
    }
    var html = "";
    for (var i = 0; i < state.authors.length; i++) {
      html +=
        '<span style="' +
        chipStyle(true) +
        ';display:inline-flex;align-items:center;gap:5px;cursor:default">' +
        esc(state.authors[i]) +
        '<button type="button" class="pd-author-remove" data-value="' +
        esc(state.authors[i]) +
        '" style="background:none;border:none;color:var(--color-text-secondary);cursor:pointer;padding:0;font-size:12px">&times;</button>' +
        "</span>";
    }
    node.innerHTML = html;
    bindAll(node, ".pd-author-remove", function (button) {
      var index = indexOfText(state.authors, button.getAttribute("data-value"));
      if (index >= 0) state.authors.splice(index, 1);
      renderAuthorChips();
    });
  }

  function bindAll(root, selector, handler) {
    var nodes = root.querySelectorAll(selector);
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].addEventListener("click", function () {
        handler(this);
      });
    }
  }

  function addCategoryFromInput() {
    var input = el("pd-category-input");
    var value = input ? input.value.trim() : "";
    if (!value) return;
    if (indexOfText(state.categories, value) < 0) state.categories.push(value);
    if (input) input.value = "";
    renderCategoryChips();
  }

  function addKeyphraseFromInput() {
    var input = el("pd-keyphrase-input");
    var value = input ? input.value.trim() : "";
    if (!value) return;
    var index = indexOfText(state.keyphrases, value);
    if (index >= 0) {
      state.keyphrases[index].enabled = true;
    } else {
      state.keyphrases.push({ text: value, source: "manual", enabled: true });
    }
    if (input) input.value = "";
    renderKeyphraseChips();
  }

  function addAuthorFromInput() {
    var input = el("pd-author-input");
    var value = input ? input.value.trim() : "";
    if (!value) return;
    if (indexOfText(state.authors, value) < 0) state.authors.push(value);
    if (input) input.value = "";
    renderAuthorChips();
  }

  // ── 許可ドメインの確認（UF1 継承の補助表示）────────────────────────────
  function checkAllowedDomains() {
    api("/admin/url-fetch-domains")
      .then(function (res) {
        if (!res.ok) throw new Error("status " + res.status);
        return res.json();
      })
      .then(function (data) {
        var domains = (data && data.domains) || [];
        var allowed = false;
        for (var i = 0; i < domains.length; i++) {
          var name = String((domains[i] && domains[i].domain) || "").toLowerCase();
          // ドット境界で照合する（"myarxiv.org" を許可扱いにしない）。
          if (
            name === "arxiv.org" ||
            name.lastIndexOf(".arxiv.org") === name.length - ".arxiv.org".length
          ) {
            allowed = true;
          }
        }
        state.domainAllowed = allowed;
        renderIngestSummary();
      })
      .catch(function () {
        state.domainAllowed = null;
        renderIngestSummary();
      });
  }

  // ── arXiv 側のアクセス制限（HTTP 429）の表示 ──────────────────────────
  // 論文レーダーと同型（文言の正本はサーバ、見出しだけがフロントの静的文）。
  // 解除は **サーバが明示的に arxiv_blocked: false を返したとき** だけで、キーの
  // 無いレスポンスでは黙って通常表示へ戻さない（減る方向の上書きをしない）。
  function applyArxivBlocked(flag, note, kind) {
    if (flag === true) {
      state.arxivBlocked = true;
      state.arxivBlockedKind = kind === "unreachable" ? "unreachable" : "blocked";
      if (note) state.arxivBlockedNote = String(note);
    } else if (flag === false) {
      state.arxivBlocked = false;
      state.arxivBlockedKind = "";
      state.arxivBlockedNote = "";
    }
    renderArxivBlocked();
    renderSearchHint();
  }

  // ブロックの本文はサーバの文字列だけから採る（フロントで理由を発明しない）。
  function blockedNoteFrom(data) {
    if (!data) return "";
    if (data.closed_world_note) return String(data.closed_world_note);
    if (data.note) return String(data.note);
    return "";
  }

  // 502 は「arXiv へ届かなかった」回。detail の日本語を照合せず状態コードで扱う。
  function applyRequestFailure(err) {
    if (!err || err.http_status !== 502) return;
    applyArxivBlocked(true, detailText(err, ""), "unreachable");
  }

  function renderArxivBlocked() {
    var node = el("pd-arxiv-blocked");
    if (!node) return;
    if (!state.arxivBlocked) {
      node.style.display = "none";
      node.innerHTML = "";
      return;
    }
    var head =
      state.arxivBlockedKind === "unreachable"
        ? ARXIV_UNREACHABLE_HEAD
        : ARXIV_BLOCKED_HEAD;
    node.style.display = "block";
    node.innerHTML =
      '<div id="pd-arxiv-blocked-head" style="font-size:12.5px;font-weight:600;color:var(--color-text-danger, #e24b4a)">' +
      esc(head) +
      "</div>" +
      (state.arxivBlockedNote
        ? '<div id="pd-arxiv-blocked-note" style="font-size:12px;color:var(--color-text-primary);margin-top:3px">' +
          esc(state.arxivBlockedNote) +
          "</div>"
        : "");
  }

  // 制限中もボタンは押せる（サーバは 200 で事実文を返すだけ・arXiv へは出ない）。
  function renderSearchHint() {
    var node = el("pd-search-hint");
    if (!node) return;
    node.textContent = state.arxivBlocked ? ARXIV_BLOCKED_SEARCH_HINT : "";
  }

  // ── 検索 ──────────────────────────────────────────────────────────────
  function runSearch() {
    if (state.searching) return;
    var input = el("pd-domain");
    var domainKey = input ? input.value.trim() : state.domainKey;
    if (!domainKey) {
      setNotice("分野を入力してください。", true);
      return;
    }
    if (domainKey !== state.domainKey) selectDomain(domainKey);

    state.searching = true;
    setNotice("arXiv を検索しています...");
    var button = el("pd-search-btn");
    if (button) button.disabled = true;

    api("/admin/discovery/search", {
      method: "POST",
      body: JSON.stringify({
        domain_key: state.domainKey,
        categories: state.categories,
        keyphrases: enabledKeyphrases(),
        // 並び順はサーバ側の並べ替えパラメータ（クライアントで再ソートしない）。
        order: state.order
      })
    })
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json();
      })
      .then(function (data) {
        state.searching = false;
        if (button) button.disabled = false;
        // 通常検索の結果は引用グラフ・補完・基盤論文の一覧と混ぜない（出所を上書きする）。
        state.mode = "search";
        state.citationNote = "";
        state.citationSeeds = [];
        clearComplementState();
        state.candidates = (data && data.candidates) || [];
        state.query = (data && data.query) || "";
        state.closedWorldNote = (data && data.closed_world_note) || "";
        state.total = data && typeof data.total === "number" ? data.total : null;
        state.totalNote = (data && data.total_note) || "";
        // サーバが実際に適用した並び順を記録する（要求と食い違ってもそのまま出す）。
        state.appliedOrder =
          data && data.order === "relevance" ? "relevance" : "date";
        state.ranking = (data && data.ranking) || null;
        state.searched = true;
        // 制限中の 200 応答（候補ゼロ + arxiv_blocked）は「該当なし」ではない。
        applyArxivBlocked(
          data ? data.arxiv_blocked : undefined,
          blockedNoteFrom(data),
          "blocked"
        );
        state.selected = {};
        setNotice("");
        renderQueryNote();
        renderRankingNote();
        renderComplementNote();
        renderCandidates();
        renderIngestSummary();
      })
      .catch(function (err) {
        state.searching = false;
        if (button) button.disabled = false;
        applyRequestFailure(err);
        setNotice(detailText(err, "検索に失敗しました。"), true);
        renderCandidates();
      });
  }

  // 引用グラフのシード表示（どの論文から導出したかを名前で言う）。
  function citationSeedTitles() {
    var out = [];
    for (var i = 0; i < state.citationSeeds.length; i++) {
      var seed = state.citationSeeds[i] || {};
      var text = seed.title || seed.arxiv_id || "";
      if (text) out.push(String(text));
    }
    return out;
  }

  // PD6: 何をどう検索した結果なのかを一覧の上に常時出す。
  function renderQueryNote() {
    var node = el("pd-query-note");
    if (!node) return;
    var parts = [];

    // 基盤論文（レンズC）は arXiv 検索ではなく参照リストから来る別の一覧。
    if (state.mode === "foundation") {
      parts.push(FOUNDATION_MODE_LABEL);
      var read = foundationSeedTitles();
      if (read.length) parts.push(FOUNDATION_SEEDS_HEAD + read.join(" ・ "));
      if (state.closedWorldNote) parts.push(state.closedWorldNote);
      if (state.foundationNote) parts.push(state.foundationNote);
      // 読み残しがあることを黙らない（もう一度押せば続きを読む — PD6）。
      if (state.foundationPending) parts.push(FOUNDATION_PENDING_NOTICE);
      node.textContent = parts.join(" ／ ");
      return;
    }

    // 引用グラフ一覧は通常検索と別の出所。条件行ごと切り替えて混同を防ぐ。
    if (state.mode === "citation") {
      parts.push(CITATION_MODE_LABEL);
      var seeds = citationSeedTitles();
      if (seeds.length) parts.push(CITATION_SEEDS_HEAD + seeds.join(" ・ "));
      if (state.closedWorldNote) parts.push(state.closedWorldNote);
      if (state.citationNote) parts.push(state.citationNote);
      node.textContent = parts.join(" ／ ");
      return;
    }

    if (state.query) {
      parts.push("検索条件: " + state.query);
    } else if (state.searched) {
      // 条件ゼロのときサーバは arXiv を呼ばず query="" を返す。空の理由を正直に書く。
      parts.push("検索条件: 指定されていません（カテゴリまたはキーフレーズを指定してください）。");
    } else {
      parts.push("検索条件: まだ検索していません。");
    }
    // 補完モードは並び順が固定（補完の根拠がある候補を先に）。骨格の版を明示して
    // 「この版の地図の中での言明」に留める（CC5 / VA8）。
    if (state.mode === "complement") {
      parts.push(COMPLEMENT_ORDER_NOTE);
      var version = complementSkeletonVersion();
      if (version) parts.push(COMPLEMENT_SKELETON_HEAD + version);
      if (state.closedWorldNote) parts.push(state.closedWorldNote);
      node.textContent = parts.join(" ／ ");
      return;
    }

    if (state.searched) {
      // 実際に適用された並び順を書く（要求した並び順ではなく）。
      parts.push(
        "並び順: " + (ORDER_LABELS[state.appliedOrder] || ORDER_LABELS.date)
      );
    }
    // 該当件数は数字で出さず、網の広さの段階の事実文にする（paper_radar_design.md §28・IK-1392）。
    if (state.totalNote) parts.push(state.totalNote);
    if (state.closedWorldNote) parts.push(state.closedWorldNote);
    node.textContent = parts.join(" ／ ");
  }

  // PD6: 関連度順が使えなかったことを黙らない（サーバの note をそのまま出す）。
  function renderRankingNote() {
    var node = el("pd-ranking-note");
    if (!node) return;
    var ranking = state.ranking;
    if (!ranking) {
      node.textContent = "";
      return;
    }
    if (ranking.available === false) {
      node.textContent = ranking.note
        ? String(ranking.note)
        : RANKING_UNAVAILABLE_NOTICE;
      return;
    }
    node.textContent = ranking.note ? String(ranking.note) : "";
  }

  // ── コーパスを補う論文（CC1〜CC8。PD8: ボタンを押したときだけ実行する）──────
  // 参照リストを読んだ論文（レンズC のシード）を名前で言う。
  function foundationSeedTitles() {
    var out = [];
    for (var i = 0; i < state.foundationSeeds.length; i++) {
      var seed = state.foundationSeeds[i] || {};
      var text = seed.title || seed.arxiv_id || "";
      if (text) out.push(String(text));
    }
    return out;
  }

  // 骨格の版はサーバが返した値をそのまま出す（クライアントで版を推定しない）。
  function complementSkeletonVersion() {
    var complement = state.complement;
    if (!complement || complement.skeleton_version == null) return "";
    return String(complement.skeleton_version);
  }

  // 別の出所の一覧へ移るときに、補完・基盤論文の注記を持ち越さない。
  function clearComplementState() {
    state.complement = null;
    state.foundationSeeds = [];
    state.foundationNote = "";
    state.foundationPending = false;
  }

  // CC8: レンズごとの縮退はサーバの事実文をそのまま出す（検索自体は成立させる）。
  function renderComplementNote() {
    var node = el("pd-complement-note");
    if (!node) return;
    var complement = state.complement;
    if (state.mode !== "complement" || !complement) {
      node.textContent = "";
      return;
    }
    var lines = [];
    var lenses = complement.lenses || {};
    var coverage = lenses.coverage;
    if (coverage && coverage.note) lines.push(String(coverage.note));
    var skies = lenses.skies;
    if (skies && skies.note) lines.push(String(skies.note));
    if (!lines.length && complement.available === false) {
      lines.push(COMPLEMENT_UNAVAILABLE_FALLBACK);
    }
    node.textContent = lines.join(" ／ ");
  }

  function runComplementSearch() {
    if (state.complementSearching || state.searching) return;
    var input = el("pd-domain");
    var domainKey = input ? input.value.trim() : state.domainKey;
    if (!domainKey) {
      setNotice("分野を入力してください。", true);
      return;
    }
    if (domainKey !== state.domainKey) selectDomain(domainKey);

    state.complementSearching = true;
    setNotice(COMPLEMENT_SEARCH_PROGRESS);
    var button = el("pd-complement-btn");
    if (button) button.disabled = true;

    api("/admin/discovery/complement/search", {
      method: "POST",
      body: JSON.stringify({
        // 並び順はこの経路では常に補完優先（order を送らない）。
        domain_key: state.domainKey,
        categories: state.categories,
        keyphrases: enabledKeyphrases()
      })
    })
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json();
      })
      .then(function (data) {
        state.complementSearching = false;
        if (button) button.disabled = false;
        applyComplementResult(data || {});
      })
      .catch(function (err) {
        state.complementSearching = false;
        if (button) button.disabled = false;
        setNotice(detailText(err, COMPLEMENT_ERROR_FALLBACK), true);
      });
  }

  function applyComplementResult(data) {
    state.mode = "complement";
    state.searched = true;
    state.selected = {};
    state.citationNote = "";
    state.citationSeeds = [];
    clearComplementState();
    state.candidates = (data && data.candidates) || [];
    state.query = (data && data.query) || "";
    state.closedWorldNote = (data && data.closed_world_note) || "";
    state.total = data && typeof data.total === "number" ? data.total : null;
        state.totalNote = (data && data.total_note) || "";
    state.appliedOrder =
      data && data.order === "relevance" ? "relevance" : "date";
    state.ranking = (data && data.ranking) || null;
    state.complement = (data && data.complement) || null;

    setNotice("");
    renderQueryNote();
    renderRankingNote();
    renderComplementNote();
    renderCandidates();
    renderIngestSummary();
  }

  function runFoundationSearch() {
    if (state.foundationSearching) return;
    var button = el("pd-foundation-btn");
    if (button && button.disabled) return;
    var input = el("pd-domain");
    var domainKey = input ? input.value.trim() : state.domainKey;
    if (!domainKey) {
      setNotice("分野を入力してください。", true);
      return;
    }
    if (domainKey !== state.domainKey) selectDomain(domainKey);

    state.foundationSearching = true;
    renderCitationControl();
    setNotice(FOUNDATION_SEARCH_PROGRESS);

    api("/admin/discovery/complement/foundation", {
      method: "POST",
      body: JSON.stringify({ domain_key: state.domainKey })
    })
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json();
      })
      .then(function (data) {
        state.foundationSearching = false;
        applyFoundationResult(data || {});
      })
      .catch(function (err) {
        state.foundationSearching = false;
        renderCitationControl();
        // 502（外部 API 不達）等はサーバの事実文をそのまま見せる。
        setNotice(detailText(err, FOUNDATION_UNAVAILABLE_FALLBACK), true);
      });
  }

  function applyFoundationResult(data) {
    state.mode = "foundation";
    state.searched = true;
    state.selected = {};
    // 参照リスト由来の一覧は並べ替えの対象外。前回検索の表示を持ち越さない。
    state.ranking = null;
    state.appliedOrder = "date";
    state.query = "";
    state.total = null;
    state.totalNote = "";
    state.citationNote = "";
    state.citationSeeds = [];
    clearComplementState();
    state.foundationSeeds = (data && data.seeds_read) || [];
    state.foundationPending = !!(data && data.pending_seeds);
    state.closedWorldNote = (data && data.closed_world_note) || "";
    state.foundationNote = data && data.note ? String(data.note) : "";

    if (data.enabled === false || data.available === false) {
      // 供給されていない・使えないときは候補を作らず、サーバの事実文だけを出す。
      state.candidates = [];
      if (!state.foundationNote) {
        state.foundationNote =
          data.enabled === false
            ? CITATION_DISABLED_NOTICE
            : FOUNDATION_UNAVAILABLE_FALLBACK;
      }
      if (data.enabled === false) state.citationEnabled = false;
    } else {
      state.candidates = (data && data.candidates) || [];
    }

    setNotice("");
    renderQueryNote();
    renderRankingNote();
    renderComplementNote();
    renderCitationControl();
    renderCandidates();
    renderIngestSummary();
  }

  // ── 引用グラフからの候補（PD8: ボタンを押したときだけ実行する）──────────
  function renderCitationControl() {
    var button = el("pd-citation-btn");
    var note = el("pd-citation-note");
    if (note) {
      if (state.citationEnabled === false) {
        note.textContent = CITATION_DISABLED_NOTICE;
      } else if (state.citationEnabled === null) {
        note.textContent = CITATION_UNKNOWN_NOTICE;
      } else {
        note.textContent = "";
      }
    }
    // 基盤論文（レンズC）は同じオプトイン（引用グラフ供給）を共有するため、
    // 有効/無効の判定と事実文もここで共有する（第2の判定を作らない）。
    var foundation = el("pd-foundation-btn");
    if (foundation) {
      foundation.disabled =
        state.citationEnabled !== true || state.foundationSearching;
    }
    if (!button) return;
    // 分野未入力の案内は runCitationSearch 側の事実文で出す（検索ボタンと同じ流儀）。
    button.disabled = state.citationEnabled !== true || state.citationSearching;
  }

  function runCitationSearch() {
    if (state.citationSearching) return;
    var button = el("pd-citation-btn");
    if (button && button.disabled) return;
    var input = el("pd-domain");
    var domainKey = input ? input.value.trim() : state.domainKey;
    if (!domainKey) {
      setNotice("分野を入力してください。", true);
      return;
    }
    if (domainKey !== state.domainKey) selectDomain(domainKey);

    state.citationSearching = true;
    renderCitationControl();
    setNotice("引用グラフから候補を探しています...");

    api("/admin/discovery/citation-search", {
      method: "POST",
      body: JSON.stringify({ domain_key: state.domainKey })
    })
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json();
      })
      .then(function (data) {
        state.citationSearching = false;
        applyCitationResult(data || {});
      })
      .catch(function (err) {
        state.citationSearching = false;
        renderCitationControl();
        // 502（外部 API 不達）等はサーバの事実文をそのまま見せる。
        setNotice(detailText(err, "引用グラフからの候補を取得できませんでした。"), true);
      });
  }

  function applyCitationResult(data) {
    state.mode = "citation";
    state.searched = true;
    state.selected = {};
    // 引用グラフ一覧は並べ替えの対象外。前回検索のランキング表示を持ち越さない。
    state.ranking = null;
    state.appliedOrder = "date";
    state.query = "";
    state.total = null;
    state.totalNote = "";
    state.citationSeeds = (data && data.seeds) || [];
    state.closedWorldNote = (data && data.closed_world_note) || "";
    state.citationNote = data && data.note ? String(data.note) : "";

    if (data.enabled === false || data.available === false) {
      // 供給されていない・使えないときは候補を作らず、サーバの事実文だけを出す。
      state.candidates = [];
      if (!state.citationNote) {
        state.citationNote =
          data.enabled === false
            ? CITATION_DISABLED_NOTICE
            : CITATION_UNAVAILABLE_FALLBACK;
      }
      if (data.enabled === false) state.citationEnabled = false;
    } else {
      state.candidates = (data && data.candidates) || [];
    }

    setNotice("");
    renderQueryNote();
    renderRankingNote();
    renderComplementNote();
    renderCitationControl();
    renderCandidates();
    renderIngestSummary();
  }

  // ── 候補一覧 ──────────────────────────────────────────────────────────
  // 補完の根拠行（最大3行）。サーバが付けたキーが無ければ行そのものを作らない
  // （CC4: 件数・点数を出さない。CC5: 閉世界の事実文はサーバの値をそのまま出す）。
  function complementLines(candidate) {
    var lines = [];
    var complement = (candidate && candidate.complement) || null;
    if (complement) {
      var fills = complement.fills || [];
      var fillTexts = [];
      for (var i = 0; i < fills.length; i++) {
        var fill = fills[i] || {};
        if (!fill.node_label) continue;
        fillTexts.push(
          (fill.region_label ? fill.region_label + " / " : "") +
            String(fill.node_label)
        );
      }
      if (fillTexts.length) {
        var version = complementSkeletonVersion();
        lines.push(
          COMPLEMENT_FILLS_HEAD +
            fillTexts.join(" ・ ") +
            (version ? "（骨格 版" + version + "）" : "")
        );
      }
      var skies = complement.skies || [];
      var skyTexts = [];
      var skyNote = "";
      for (var j = 0; j < skies.length; j++) {
        var sky = skies[j] || {};
        if (!sky.statement) continue;
        skyTexts.push(
          "『" +
            String(sky.statement) +
            "』" +
            (sky.document_title ? "（" + String(sky.document_title) + "）" : "")
        );
        if (!skyNote && sky.closed_world_note) {
          skyNote = String(sky.closed_world_note);
        }
      }
      if (skyTexts.length) {
        lines.push(
          COMPLEMENT_SKIES_HEAD +
            skyTexts.join(" ・ ") +
            (skyNote ? " ／ " + skyNote : "")
        );
      }
    }
    // 基盤論文（レンズC）は「どの取り込み済み論文が引用しているか」を名前で言う。
    var citedBy = (candidate && candidate.cited_by) || [];
    var origins = [];
    for (var k = 0; k < citedBy.length; k++) {
      var origin = citedBy[k] || {};
      var originText = origin.title || origin.arxiv_id || "";
      if (originText) origins.push(String(originText));
    }
    if (origins.length) {
      lines.push(CITATION_DERIVED_HEAD + origins.join(" ・ "));
    }
    return lines;
  }

  function candidateCardHtml(candidate) {
    var arxivId = (candidate && candidate.arxiv_id) || "";
    var status = (candidate && candidate.status) || "new";
    var authors = (candidate && candidate.authors) || [];
    var categories = (candidate && candidate.categories) || [];
    var matched = (candidate && candidate.matched_keyphrases) || [];
    var meta = [];
    if (authors.length) meta.push(authors.join(", "));
    if (candidate && candidate.published) meta.push(String(candidate.published));
    if (categories.length) meta.push(categories.join(" / "));

    var html =
      '<div class="pd-candidate" data-arxiv-id="' +
      esc(arxivId) +
      '" style="border-bottom:1px solid var(--color-border-tertiary);padding:8px 0">' +
      '<div style="display:flex;gap:8px;align-items:flex-start">';

    if (status === "new") {
      html +=
        '<input type="checkbox" class="pd-select" data-arxiv-id="' +
        esc(arxivId) +
        '"' +
        (state.selected[arxivId] ? " checked" : "") +
        ' style="margin-top:3px">';
    } else {
      html += '<span style="width:13px"></span>';
    }

    html +=
      '<div style="flex:1;min-width:0">' +
      '<div style="font-size:13px;color:var(--color-text-primary)">' +
      esc((candidate && candidate.title) || arxivId) +
      "</div>";

    // PD4: サーバが確定した段階ラベルをそのまま出す（閾値判定・数値描画をしない）。
    if (candidate && candidate.relevance_label) {
      html +=
        '<span class="pd-relevance-label" style="display:inline-block;margin-top:3px;border:1px solid var(--color-border);border-radius:10px;padding:0 7px;font-size:11px;color:var(--color-text-secondary)">' +
        esc(candidate.relevance_label) +
        "</span>";
    }

    html +=
      '<div style="font-size:11.5px;color:var(--color-text-tertiary);margin-top:2px">' +
      esc(meta.join(" ・ ")) +
      "</div>";

    // 引用グラフ由来の候補は「どの論文から辿ったか」を必ず添える（PD6）。
    var derivedFrom = (candidate && candidate.derived_from) || [];
    if (derivedFrom.length) {
      var origins = [];
      for (var d = 0; d < derivedFrom.length; d++) {
        var origin = derivedFrom[d] || {};
        var originText = origin.title || origin.arxiv_id || "";
        if (originText) origins.push(String(originText));
      }
      if (origins.length) {
        html +=
          '<div class="pd-derived-from" style="font-size:11.5px;color:var(--color-text-secondary);margin-top:2px">' +
          esc(CITATION_DERIVED_HEAD + origins.join(" ・ ")) +
          "</div>";
      }
    }

    // VA層（着地予測, atlas_vector_anchoring_design.md §8）: 取り込むと地図の
    // どのあたりに落ちそうかの目安。サーバが確定した段階ラベルと骨格の版を
    // そのまま出す（閾値判定・数値描画をしない — VA2 / VA8）。表示だけで操作はない。
    var landing = candidate && candidate.landing;
    if (landing && landing.node_label) {
      var landingParts = [];
      if (landing.nearness_label) landingParts.push(String(landing.nearness_label));
      if (landing.skeleton_version) landingParts.push("骨格 版" + landing.skeleton_version);
      html +=
        '<div class="pd-landing" style="font-size:11.5px;color:var(--color-text-secondary);margin-top:2px">' +
        esc(
          LANDING_HEAD +
            (landing.region_label ? landing.region_label + " / " : "") +
            landing.node_label +
            (landingParts.length ? "（" + landingParts.join("・") + "）" : "")
        ) +
        "</div>";
    }

    // コーパスを補う論文（CC4 / CC6）: サーバが付けたキーの有無をそのまま描く。
    // 閾値判定・並べ替え・件数の表示をせず、〈推定〉であることを常時添える。
    var complementRows = complementLines(candidate);
    if (complementRows.length) {
      html +=
        '<div class="pd-complement" style="font-size:11.5px;color:var(--color-text-secondary);margin-top:3px;border-left:2px solid var(--color-border-tertiary);padding-left:6px">' +
        '<span class="pd-complement-tag" style="color:var(--color-text-tertiary)">' +
        esc(COMPLEMENT_ESTIMATE_TAG) +
        "</span>";
      for (var c = 0; c < complementRows.length; c++) {
        html += "<div>" + esc(complementRows[c]) + "</div>";
      }
      html += "</div>";
    }

    if (matched.length) {
      // なぜ候補なのかを1行で言う（ブラックボックスのおすすめにしない・数値は出さない）。
      html +=
        '<div class="pd-matched" style="font-size:11.5px;color:var(--color-text-secondary);margin-top:2px">一致: ' +
        esc(matched.join(" ・ ")) +
        "</div>";
    }

    if (status === "ingested") {
      html +=
        '<div class="pd-status-label" style="font-size:11.5px;color:var(--color-text-secondary);margin-top:3px">取り込み済み</div>';
    } else if (status === "dismissed") {
      html +=
        '<div style="margin-top:4px;display:flex;gap:6px;align-items:center">' +
        '<span style="font-size:11.5px;color:var(--color-text-tertiary)">見送り済み</span>' +
        '<button type="button" class="pd-restore-btn admin-action-btn" data-arxiv-id="' +
        esc(arxivId) +
        '" style="font-size:11px;padding:1px 7px">戻す</button>' +
        "</div>";
    } else {
      html +=
        '<div style="margin-top:4px;display:flex;gap:6px">' +
        '<button type="button" class="pd-dismiss-btn admin-action-btn" data-arxiv-id="' +
        esc(arxivId) +
        '" style="font-size:11px;padding:1px 7px">見送る</button>' +
        (candidate && candidate.abs_url
          ? '<a href="' +
            esc(candidate.abs_url) +
            '" target="_blank" rel="noopener noreferrer" style="font-size:11px;color:var(--color-accent, #2563eb)">arXiv で開く</a>'
          : "") +
        "</div>";
    }

    if (candidate && candidate.summary) {
      html +=
        '<details style="margin-top:4px"><summary style="font-size:11.5px;color:var(--color-text-secondary);cursor:pointer">要旨</summary>' +
        '<div style="font-size:12px;color:var(--color-text-secondary);margin-top:3px;white-space:pre-wrap">' +
        esc(candidate.summary) +
        "</div></details>";
    }

    html += "</div></div></div>";
    return html;
  }

  function visibleCandidates() {
    var out = [];
    for (var i = 0; i < state.candidates.length; i++) {
      var candidate = state.candidates[i] || {};
      if (candidate.status === "dismissed" && !state.showDismissed) continue;
      out.push(candidate);
    }
    return out;
  }

  function renderCandidates() {
    var node = el("pd-results");
    if (!node) return;
    var visible = visibleCandidates();
    if (!visible.length) {
      var emptyText;
      if (state.mode === "citation") {
        // 引用グラフ経路で「見つからない」と「使えない」を取り違えない（PD6）。
        emptyText = state.citationNote || CITATION_EMPTY_NOTICE;
      } else if (state.mode === "foundation") {
        // 参照リスト経路も同じく「読めた範囲では見つからない」と「使えない」を分ける。
        emptyText = state.foundationNote || FOUNDATION_EMPTY_NOTICE;
      } else if (state.arxivBlocked && state.mode === "search") {
        // 制限中の空一覧に「候補が見つかりませんでした」を出さない（arXiv へ問い合わせて
        // いないのだから「該当なし」ではない）。理由はサーバの事実文で言う。
        emptyText = state.arxivBlockedNote || ARXIV_BLOCKED_HEAD;
      } else if (state.searched) {
        emptyText = EMPTY_RESULT_NOTICE;
      } else {
        emptyText = "分野と条件を指定して「この条件で検索」を押してください。";
      }
      node.innerHTML =
        '<div id="pd-empty-note" style="font-size:12.5px;color:var(--color-text-tertiary);padding:8px 0">' +
        esc(emptyText) +
        "</div>";
      return;
    }
    var html = "";
    for (var i = 0; i < visible.length; i++) {
      html += candidateCardHtml(visible[i]);
    }
    node.innerHTML = html;

    bindAll(node, ".pd-select", function (input) {
      var arxivId = input.getAttribute("data-arxiv-id");
      if (input.checked) state.selected[arxivId] = true;
      else delete state.selected[arxivId];
      renderIngestSummary();
    });
    bindAll(node, ".pd-dismiss-btn", function (button) {
      setDismissed(button.getAttribute("data-arxiv-id"), true, button);
    });
    bindAll(node, ".pd-restore-btn", function (button) {
      setDismissed(button.getAttribute("data-arxiv-id"), false, button);
    });
  }

  function findCandidate(arxivId) {
    for (var i = 0; i < state.candidates.length; i++) {
      if (state.candidates[i] && state.candidates[i].arxiv_id === arxivId) {
        return state.candidates[i];
      }
    }
    return null;
  }

  // PD5/P4: 見送りは行削除ではなく状態遷移。復帰も同じ経路で行う。
  function setDismissed(arxivId, dismissed, button) {
    if (!arxivId || !state.domainKey) return;
    if (button) button.disabled = true;
    api(dismissed ? "/admin/discovery/dismiss" : "/admin/discovery/restore", {
      method: "POST",
      body: JSON.stringify({ domain_key: state.domainKey, arxiv_id: arxivId })
    })
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json().catch(function () {
          return {};
        });
      })
      .then(function () {
        var candidate = findCandidate(arxivId);
        if (candidate) candidate.status = dismissed ? "dismissed" : "new";
        if (dismissed) delete state.selected[arxivId];
        setNotice("");
        renderCandidates();
        renderIngestSummary();
      })
      .catch(function (err) {
        if (button) button.disabled = false;
        setNotice(
          detailText(err, dismissed ? "見送りを記録できませんでした。" : "見送りを戻せませんでした。"),
          true
        );
      });
  }

  // ── 購読条件の保存 ────────────────────────────────────────────────────
  function saveSubscription() {
    if (state.saving) return;
    var input = el("pd-domain");
    var domainKey = input ? input.value.trim() : state.domainKey;
    if (!domainKey) {
      setNotice("分野を入力してください。", true);
      return;
    }
    if (domainKey !== state.domainKey) state.domainKey = domainKey;

    state.saving = true;
    var button = el("pd-subscribe-btn");
    if (button) button.disabled = true;
    var note = el("pd-subscribe-note");
    if (note) note.textContent = "保存しています...";

    api("/admin/discovery/subscriptions/" + encodeURIComponent(state.domainKey), {
      method: "PUT",
      body: JSON.stringify({
        arxiv_categories: state.categories,
        keyphrases: state.keyphrases,
        followed_authors: state.authors
      })
    })
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json();
      })
      .then(function (data) {
        state.saving = false;
        if (button) button.disabled = false;
        var saved = data && data.subscription;
        if (saved) {
          var existing = findSubscription(saved.domain_key);
          if (existing) {
            state.subscriptions[
              state.subscriptions.indexOf(existing)
            ] = saved;
          } else {
            state.subscriptions.push(saved);
            addDomainOption(saved.domain_key, null);
          }
        }
        if (note) note.textContent = "この分野の購読条件を保存しました。";
      })
      .catch(function (err) {
        state.saving = false;
        if (button) button.disabled = false;
        if (note) note.textContent = "";
        setNotice(detailText(err, "購読条件を保存できませんでした。"), true);
      });
  }

  // ── 取り込み ──────────────────────────────────────────────────────────
  function selectedIds() {
    var out = [];
    for (var key in state.selected) {
      if (Object.prototype.hasOwnProperty.call(state.selected, key) && state.selected[key]) {
        out.push(key);
      }
    }
    return out;
  }

  // 5件以下は同期取り込み、6件以上はキュー登録（Phase 2）。境界を1箇所に閉じる。
  function usesBatchIngest(count) {
    return count > SYNC_INGEST_MAX;
  }

  // PD1: 選択件数と「何が起きるか」を必ず出してから実行させる。
  // 経路（同期 / キュー）で起きることが違うので事実文も切り替える。
  function renderIngestSummary() {
    var summary = el("pd-ingest-summary");
    var button = el("pd-ingest-btn");
    if (!summary || !button) return;
    var ids = selectedIds();
    var overLimit = ids.length > BATCH_INGEST_MAX;
    var lines = [];
    if (overLimit) {
      lines.push(
        String(ids.length) +
          "件が選択されています。" +
          BATCH_LIMIT_NOTICE_HEAD +
          String(BATCH_INGEST_MAX) +
          BATCH_LIMIT_NOTICE_TAIL
      );
    } else if (usesBatchIngest(ids.length)) {
      lines.push(String(ids.length) + BATCH_NOTICE_TAIL);
    } else if (ids.length) {
      lines.push(String(ids.length) + INGEST_NOTICE_TAIL);
    } else {
      lines.push("取り込む論文を選択してください。");
    }
    if (state.domainAllowed === false) {
      lines.push(DOMAIN_BLOCKED_NOTICE);
    } else if (state.domainAllowed === null) {
      lines.push(DOMAIN_UNKNOWN_NOTICE);
    }
    summary.textContent = lines.join(" ");
    button.disabled =
      state.ingesting || !ids.length || overLimit || state.domainAllowed === false;

    // 見積りは「取り込むつもりがある」ときだけ取りに行く（1回だけ・キャッシュ）。
    if (ids.length) ensureEstimate();
    renderEstimateLine();
  }

  // ── 事前見積り（U層のレンジ表示の流儀。金額なし・reported/estimated 非合算）──
  function ensureEstimate() {
    if (state.estimateRequested) return;
    state.estimateRequested = true;
    api("/admin/discovery/ingest-estimate")
      .then(function (res) {
        if (!res.ok) throw new Error("status " + res.status);
        return res.json();
      })
      .then(function (data) {
        state.estimate = data || null;
        renderEstimateLine();
      })
      .catch(function () {
        // fail-soft: 見積りが取れないときは行ごと出さない（取り込みは止めない）。
        state.estimate = null;
        renderEstimateLine();
      });
  }

  // U1: reported（実測）と estimated（推計）を合算せず、あるものだけ並べる。
  function estimateBucketTexts(perDocument) {
    var buckets = [
      { key: "reported", label: "実測(reported) " },
      { key: "estimated", label: "推計(estimated) " }
    ];
    var out = [];
    for (var i = 0; i < buckets.length; i++) {
      var bucket = perDocument ? perDocument[buckets[i].key] : null;
      var range = bucket && bucket.total_tokens_range;
      if (!range || range.length !== 2 || range[0] == null || range[1] == null) continue;
      out.push(
        buckets[i].label + String(range[0]) + " 〜 " + String(range[1]) + " トークン"
      );
    }
    return out;
  }

  function renderEstimateLine() {
    var node = el("pd-ingest-estimate");
    if (!node) return;
    var count = selectedIds().length;
    var data = state.estimate;
    if (!count || !data) {
      node.textContent = "";
      return;
    }
    if (data.available === false) {
      // 実績がまだ無いことをサーバの事実文のまま出す（推測で埋めない）。
      node.textContent = data.note ? String(data.note) : "";
      return;
    }
    var texts = estimateBucketTexts(data.per_document);
    if (!texts.length) {
      node.textContent = "";
      return;
    }
    var line = ESTIMATE_LINE_HEAD + texts.join(" ／ ") + " × " + String(count) + "件";
    if (data.basis_note) line += "（" + String(data.basis_note) + "）";
    node.textContent = line;
  }

  // 形式の切り替えは取り込み時にだけ効く（検索し直さない — PD8: 押し付けない）。
  function bindFormatChoices() {
    var container = el("pd-format");
    if (!container) return;
    var nodes = container.querySelectorAll(".pd-format-choice");
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].addEventListener("change", function () {
        if (!this.checked) return;
        state.sourceFormat = this.value;
      });
    }
  }

  function runIngest() {
    if (state.ingesting) return;
    var button = el("pd-ingest-btn");
    if (button && button.disabled) return;
    var ids = selectedIds();
    if (!ids.length) return;
    if (ids.length > BATCH_INGEST_MAX) {
      // サーバも 422 で拒否する。ここでは先回りして事実文を出すだけ。
      setNotice(
        BATCH_LIMIT_NOTICE_HEAD + String(BATCH_INGEST_MAX) + BATCH_LIMIT_NOTICE_TAIL,
        true
      );
      return;
    }
    var batch = usesBatchIngest(ids.length);

    var items = [];
    for (var i = 0; i < ids.length; i++) {
      var candidate = findCandidate(ids[i]);
      var entry = { arxiv_id: ids[i] };
      // キュー行の表示に使うタイトルだけ添える（候補は保存しない — PD5）。
      if (batch && candidate && candidate.title) entry.title = candidate.title;
      items.push(entry);
    }
    var payload = uploadOptions();
    payload.items = items;
    // 取得する形式は教員が選んだ値をそのまま送る（サーバが語彙を検証する）。
    payload.source_format = state.sourceFormat;
    // 生成する言語: 選んだときだけ送る（同期の /ingest のみ。キューは言語を持たない）。
    var ingestLanguage = selectedLanguage();
    if (!batch && ingestLanguage) payload.language = ingestLanguage;
    // 解析の分野: 常に送る（「指定しない」は ""）。domain_key は監査の帰属で、解析には効かない。
    payload.cartridge_id = selectedIngestDomain();
    if (batch && state.domainKey) payload.domain_key = state.domainKey;

    state.ingesting = true;
    if (button) button.disabled = true;
    var result = el("pd-ingest-result");
    if (result) result.textContent = batch ? "キューに登録しています..." : "取得しています...";
    setNotice("");

    api(batch ? "/admin/discovery/ingest-batch" : "/admin/discovery/ingest", {
      method: "POST",
      body: JSON.stringify(payload)
    })
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json();
      })
      .then(function (data) {
        state.ingesting = false;
        if (batch) handleBatchResult(data || {});
        else handleIngestResult(data || {});
        renderIngestSummary();
      })
      .catch(function (err) {
        state.ingesting = false;
        if (result) result.textContent = "";
        // 422（件数上限・許可ドメイン未設定）はサーバの事実文をそのまま見せる。
        setNotice(detailText(err, "取り込みに失敗しました。"), true);
        renderIngestSummary();
      });
  }

  function handleIngestResult(data) {
    var accepted = data.accepted || [];
    var failed = data.failed || [];
    var lines = [];

    for (var i = 0; i < accepted.length; i++) {
      var item = accepted[i] || {};
      var arxivId = item.arxiv_id || "";
      // PD2: 受理後は既存アップロードと同じ合流点へ渡す（第2のポーリングを作らない）。
      if (deps && deps.onUploadAccepted) {
        deps.onUploadAccepted(item, item.filename || item.title || arxivId);
      }
      var candidate = findCandidate(arxivId);
      // 直前に取り込んだ事実の反映（サーバ側の判定は次回検索で読み時導出される）。
      if (candidate) candidate.status = "ingested";
      delete state.selected[arxivId];
    }

    if (accepted.length) {
      lines.push(
        String(accepted.length) +
          "件の取り込みを開始しました。進捗は教材一覧で確認できます。"
      );
    }
    for (var j = 0; j < failed.length; j++) {
      var failure = failed[j] || {};
      // サーバの detail を独自文で上書きしない。
      lines.push(
        (failure.arxiv_id || "") + ": " + (failure.detail || "取り込みに失敗しました。")
      );
    }
    if (!lines.length) lines.push("取り込まれた論文はありませんでした。");

    var result = el("pd-ingest-result");
    if (result) result.textContent = lines.join(" ／ ");
    renderCandidates();
  }

  // キュー投入は「取り込み完了」ではない。候補行の status をローカルで
  // "ingested" に書き換えない（PD6: 起きていないことを起きたように見せない）。
  // 二重登録を防ぐためにチェックだけ外す。
  function handleBatchResult(data) {
    var queued = data.queued || [];
    var skipped = data.skipped || [];
    var lines = [];

    for (var i = 0; i < queued.length; i++) {
      var item = queued[i] || {};
      if (item.arxiv_id) delete state.selected[item.arxiv_id];
    }

    if (queued.length) {
      lines.push(String(queued.length) + BATCH_QUEUED_NOTICE_TAIL);
    }
    for (var j = 0; j < skipped.length; j++) {
      var skip = skipped[j] || {};
      // サーバの detail を独自文で上書きしない。
      lines.push(
        (skip.arxiv_id || "") + ": " + (skip.detail || "キューに登録できませんでした。")
      );
    }
    // notice（許可ドメイン未設定など）は存在すれば必ず出す。
    if (data.notice) lines.push(String(data.notice));
    if (!lines.length) lines.push("キューに登録された論文はありませんでした。");

    var result = el("pd-ingest-result");
    if (result) result.textContent = lines.join(" ／ ");
    renderCandidates();

    var details = el("pd-queue");
    if (details) details.open = true;
    loadQueue();
  }

  // ── 取り込みキュー（PD8: 開いたとき・登録直後・[更新] のときだけ読む）─────
  function loadQueue() {
    if (state.queueLoading) return;
    state.queueLoading = true;
    state.queueError = "";
    renderQueue();

    // 分野で絞らない（開いたときと [更新] で中身が変わらないようにする。
    // 行ごとに domain_key を出すので、どの分野の項目かは行で分かる）。
    api("/admin/discovery/ingest-queue")
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json();
      })
      .then(function (data) {
        state.queueLoading = false;
        state.queue = (data && data.items) || [];
        renderQueue();
      })
      .catch(function (err) {
        state.queueLoading = false;
        state.queueError = detailText(err, QUEUE_LOAD_ERROR);
        renderQueue();
      });
  }

  function queueRowHtml(item) {
    var status = (item && item.status) || "";
    var label = QUEUE_STATUS_LABELS[status] || status;
    var title = (item && item.title) || (item && item.arxiv_id) || "";
    var meta = [];
    if (item && item.arxiv_id) meta.push(item.arxiv_id);
    if (item && item.domain_key) meta.push(item.domain_key);
    var html =
      '<div class="pd-queue-row" style="border-bottom:1px solid var(--color-border-tertiary);padding:6px 0">' +
      '<div style="font-size:12.5px;color:var(--color-text-primary)">' +
      esc(title) +
      "</div>" +
      '<div style="font-size:11.5px;color:var(--color-text-tertiary);margin-top:2px">' +
      esc(label) +
      (meta.length ? " ・ " + esc(meta.join(" ・ ")) : "") +
      "</div>";

    if (status === "failed") {
      html +=
        '<div style="font-size:11.5px;color:var(--color-text-secondary);margin-top:3px">' +
        esc((item && item.detail) || "取り込みに失敗しました。") +
        "</div>" +
        '<div style="margin-top:4px">' +
        '<button type="button" class="pd-queue-retry admin-action-btn" data-item-id="' +
        esc((item && item.item_id) || "") +
        '" style="font-size:11px;padding:1px 7px">再試行</button>' +
        "</div>";
    } else if (item && item.detail) {
      html +=
        '<div style="font-size:11.5px;color:var(--color-text-secondary);margin-top:3px">' +
        esc(item.detail) +
        "</div>";
    }

    return html + "</div>";
  }

  function renderQueue() {
    var node = el("pd-queue-list");
    if (!node) return;
    if (state.queueLoading) {
      node.innerHTML =
        '<div style="font-size:11.5px;color:var(--color-text-tertiary)">読み込んでいます...</div>';
      return;
    }
    if (state.queueError) {
      node.innerHTML =
        '<div style="font-size:11.5px;color:var(--color-text-danger, #e53935)">' +
        esc(state.queueError) +
        "</div>";
      return;
    }
    if (!state.queue.length) {
      node.innerHTML =
        '<div id="pd-queue-empty" style="font-size:11.5px;color:var(--color-text-tertiary)">' +
        esc(QUEUE_EMPTY_NOTICE) +
        "</div>";
      return;
    }
    var html = "";
    for (var i = 0; i < state.queue.length; i++) {
      html += queueRowHtml(state.queue[i] || {});
    }
    node.innerHTML = html;
    bindAll(node, ".pd-queue-retry", function (button) {
      retryQueueItem(button.getAttribute("data-item-id"), button);
    });
  }

  // P4/PD1: 失敗行は消さず保持し、リトライは教員の明示操作のみ。
  function retryQueueItem(itemId, button) {
    if (!itemId) return;
    if (button) button.disabled = true;
    api("/admin/discovery/ingest-queue/" + encodeURIComponent(itemId) + "/retry", {
      method: "POST"
    })
      .then(function (res) {
        if (!res.ok) return rejectWithBody(res);
        return res.json();
      })
      .then(function (data) {
        var updated = data && data.item;
        if (updated) {
          for (var i = 0; i < state.queue.length; i++) {
            if (state.queue[i] && state.queue[i].item_id === updated.item_id) {
              state.queue[i] = updated;
            }
          }
        }
        setNotice("");
        renderQueue();
      })
      .catch(function (err) {
        if (button) button.disabled = false;
        // 422（failed 以外）はサーバの事実文をそのまま見せる。
        setNotice(detailText(err, "再試行できませんでした。"), true);
      });
  }

  window.PaperDiscovery = {
    init: function (injected) {
      deps = injected || null;
    },
    openModal: openModal,
    close: close
  };
})();
